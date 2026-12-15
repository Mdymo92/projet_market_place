"""POST /graphql: resolvers of contracts/graphql/schema.graphql.

Catalog reads are public (teacher's note: customers browse before logging in). Kong lets a request without a
token through as "anonymous"; a token, when sent, must be valid (else 401). Each resolver checks the role
(read: everyone including anonymous, write: admin, catalog_manager). Visitors and customers see active products only.
Errors come back in errors[].extensions.code: UNAUTHENTICATED, FORBIDDEN, NOT_FOUND, BAD_USER_INPUT,
DEPENDENCY_UNAVAILABLE (stock, orders or auth service down during a create or a delete).
"""

import functools
import inspect
from datetime import UTC
from pathlib import Path

from ariadne import MutationType, ObjectType, QueryType, ScalarType, load_schema_from_path, make_executable_schema
from ariadne.asgi import GraphQL
from fastapi import HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from graphql import GraphQLError

from app.core.metrics import MUTATIONS, outcome
from app.core.mongo import get_database
from app.exceptions import AppError
from app.repositories.product_repository import ProductRepository
from app.routers.depth_limit import depth_limit
from app.security import Principal, current_principal
from app.security.rbac import ANONYMOUS, CUSTOMER, allowed
from app.services.product_service import ProductService, stock_totals

# /srv/contracts in the image, <repo>/contracts when run from the repo
SCHEMA_PATH = next(
    p / "contracts" / "graphql" / "schema.graphql"
    for p in Path(__file__).resolve().parents
    if (p / "contracts" / "graphql" / "schema.graphql").exists()
)

query = QueryType()
mutation = MutationType()
product = ObjectType("Product")
json_scalar = ScalarType("JSON")
datetime_scalar = ScalarType("DateTime")


@datetime_scalar.serializer
def _serialize_dt(value):
    # pymongo gives back naive datetimes that are UTC: say so, or a browser reads them as local time
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def _service() -> ProductService:
    return ProductService(ProductRepository(get_database()))


def _check(info, action: str) -> None:
    if not allowed(action, info.context["principal"].roles):
        raise GraphQLError(f"forbidden: role not allowed for {action}", extensions={"code": "FORBIDDEN"})


def _shop_view(info) -> bool:
    """Visitors and customers see the shop: active products only. Staff also see archived ones."""
    return set(info.context["principal"].roles) <= {ANONYMOUS, CUSTOMER}


CODES = {"invalid_request": "BAD_USER_INPUT"}  # the GraphQL name of the contract, else the REST code in capitals


def _error(exc: AppError) -> GraphQLError:
    return GraphQLError(exc.detail, extensions={"code": CODES.get(exc.code, exc.code.upper())})


def _run(fn, *args):
    try:
        return fn(*args)
    except AppError as exc:
        raise _error(exc) from exc


async def _run_async(fn, *args):
    try:
        return await fn(*args)
    except AppError as exc:
        raise _error(exc) from exc


def counted(name: str):
    """Count each call of a mutation by outcome (catalog_mutations_total): GraphQL answers 200 even on an error."""

    def wrap(fn):
        if inspect.iscoroutinefunction(fn):

            @functools.wraps(fn)
            async def run_async(*args, **kwargs):
                try:
                    result = await fn(*args, **kwargs)
                except Exception as exc:
                    MUTATIONS.labels(name, outcome(exc)).inc()
                    raise
                MUTATIONS.labels(name, "ok").inc()
                return result

            return run_async

        @functools.wraps(fn)
        def run(*args, **kwargs):
            try:
                result = fn(*args, **kwargs)
            except Exception as exc:
                MUTATIONS.labels(name, outcome(exc)).inc()
                raise
            MUTATIONS.labels(name, "ok").inc()
            return result

        return run

    return wrap


@query.field("products")
def resolve_products(_, info, filter=None, limit=20, offset=0):
    _check(info, "catalog:read")
    return _run(_service().list_products, filter, limit, offset, _shop_view(info))


@query.field("product")
def resolve_product(_, info, productId):
    _check(info, "catalog:read")
    return _run(_service().get_product, productId, _shop_view(info))


@query.field("categories")
def resolve_categories(_, info):
    _check(info, "catalog:read")
    return _run(_service().categories)


@mutation.field("createProduct")
@counted("createProduct")
async def resolve_create(_, info, input):
    _check(info, "catalog:write")
    return await _run_async(_service().create_product, input)


@mutation.field("updateProduct")
@counted("updateProduct")
def resolve_update(_, info, productId, input):
    _check(info, "catalog:write")
    return _run(_service().update_product, productId, input)


@mutation.field("archiveProduct")
@counted("archiveProduct")
def resolve_archive(_, info, productId):
    _check(info, "catalog:write")
    return _run(_service().archive_product, productId)


@mutation.field("deleteProduct")
@counted("deleteProduct")
async def resolve_delete(_, info, productId):
    _check(info, "catalog:write")
    return await _run_async(_service().delete_product, productId)


@product.field("stock")
async def resolve_stock(obj, info):
    """Total units of the product in all warehouses; null when the inventory service cannot answer."""
    return await stock_totals().of(obj["productId"])


schema = make_executable_schema(
    load_schema_from_path(str(SCHEMA_PATH)), query, mutation, product, json_scalar, datetime_scalar
)


async def _context(request: Request, _data=None) -> dict:
    # no Authorization header: a visitor (role anonymous, catalog reads only)
    # a header that is not a valid, unexpired bearer token: 401, same rules as the REST services
    header = request.headers.get("authorization")
    if not header:
        return {"request": request, "principal": Principal(subject="anonymous", roles=(ANONYMOUS,))}
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "invalid authorization header")
    principal = current_principal(request, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    return {"request": request, "principal": principal}


# depth limit checked with the standard validation, before any resolver (N+1 guard, see depth_limit.py)
graphql_app = GraphQL(schema, context_value=_context, debug=False, validation_rules=[depth_limit()])
