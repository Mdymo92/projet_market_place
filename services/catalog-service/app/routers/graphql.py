"""POST /graphql : resolvers de contracts/graphql/schema.graphql.

Les lectures du catalogue sont publiques (note de l'enseignant : les clients naviguent avant de se connecter). Kong
laisse passer une requête
sans token en "anonymous" ; un token, quand il est envoyé, doit être valide (sinon 401). Chaque resolver vérifie le rôle
(lecture : tout le monde y compris anonymous, écriture : admin, catalog_manager). Visiteurs et clients ne voient que
les produits actifs.
Les erreurs reviennent dans errors[].extensions.code : UNAUTHENTICATED, FORBIDDEN, NOT_FOUND, BAD_USER_INPUT,
DEPENDENCY_UNAVAILABLE (service stock, commandes ou auth tombé pendant une création ou une suppression).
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

# /srv/contracts dans l'image, <dépôt>/contracts quand on lance depuis le dépôt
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
    # pymongo renvoie des datetimes naïfs qui sont en UTC : le dire, sinon un navigateur les lit en heure locale
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()


def _service() -> ProductService:
    return ProductService(ProductRepository(get_database()))


def _check(info, action: str) -> None:
    if not allowed(action, info.context["principal"].roles):
        raise GraphQLError(f"forbidden: role not allowed for {action}", extensions={"code": "FORBIDDEN"})


def _shop_view(info) -> bool:
    """Visiteurs et clients voient la boutique : produits actifs seulement. Le personnel voit aussi les archivés."""
    return set(info.context["principal"].roles) <= {ANONYMOUS, CUSTOMER}


CODES = {"invalid_request": "BAD_USER_INPUT"}  # le nom GraphQL du contrat, sinon le code REST en majuscules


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
    """Compte chaque appel d'une mutation par résultat (catalog_mutations_total) : GraphQL répond 200 même en cas
    d'erreur."""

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
    """Total des unités du produit dans tous les entrepôts ; null quand le service inventory ne peut pas répondre."""
    return await stock_totals().of(obj["productId"])


schema = make_executable_schema(
    load_schema_from_path(str(SCHEMA_PATH)), query, mutation, product, json_scalar, datetime_scalar
)


async def _context(request: Request, _data=None) -> dict:
    # pas d'en-tête Authorization : un visiteur (rôle anonymous, lectures du catalogue seulement)
    # un en-tête qui n'est pas un bearer token valide et non expiré : 401, mêmes règles que les services REST
    header = request.headers.get("authorization")
    if not header:
        return {"request": request, "principal": Principal(subject="anonymous", roles=(ANONYMOUS,))}
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "invalid authorization header")
    principal = current_principal(request, HTTPAuthorizationCredentials(scheme="Bearer", credentials=token))
    return {"request": request, "principal": principal}


# limite de profondeur vérifiée avec la validation standard, avant tout resolver (garde-fou N+1, voir depth_limit.py)
graphql_app = GraphQL(schema, context_value=_context, debug=False, validation_rules=[depth_limit()])
