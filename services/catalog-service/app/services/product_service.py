"""Logique métier du catalogue : lectures, et écritures du responsable catalogue.

create  = vérifier, product_id depuis le compteur, insérer, puis une ligne de stock vide dans chaque entrepôt
          (PUT /v1/inventory/{id} sur le service stock). Service stock tombé : le produit est retiré à nouveau,
          pour qu'une nouvelle tentative ne laisse jamais un produit à moitié créé (DEPENDENCY_UNAVAILABLE, rien de
          créé).
update  = $set des champs qui changent vraiment + un événement product_updated, en une seule mise à jour MongoDB
atomique
          (le lake garde l'historique des prix à partir de ces événements)
archive = mise à jour au statut inactive : caché de la boutique, gardé dans les commandes passées
delete  = demander au service commandes si le produit a déjà été commandé : oui -> archiver, non -> supprimer, une
fois que le
          relais a envoyé les derniers événements du produit (ils vivent dans le document, une suppression les perdrait)

Les appels aux services stock et commandes utilisent le token service_account propre au catalogue : le rôle
catalog_manager
peut modifier les produits, pas le stock ni les commandes (docs/rbac.md).
"""

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import lru_cache

import httpx

from app.clients.auth_client import AuthClient
from app.clients.orders_client import OrdersClient
from app.clients.resilience import CircuitOpen, RetryableStatus
from app.clients.stock_client import StockClient
from app.core.config import get_settings
from app.core.events import new_event
from app.exceptions import DependencyUnavailable, InvalidRequest, NotFound
from app.repositories.product_repository import ProductRepository
from app.schemas.product import to_graphql, to_mongo_fields, to_mongo_filter

log = logging.getLogger("catalog")
DOWN = (CircuitOpen, RetryableStatus, httpx.HTTPError)  # une dépendance tombée, trop lente ou qui refuse


@dataclass
class CatalogClients:
    auth: AuthClient
    stock: StockClient
    orders: OrdersClient


@lru_cache
def default_clients() -> CatalogClients:
    """Un seul jeu par processus : les circuit breakers et le token de service en cache doivent être partagés."""
    return CatalogClients(AuthClient(), StockClient(), OrdersClient())


class StockTotals:
    """Total des unités par produit, additionné à partir des lignes de stock du service inventory.

    Un seul appel pour tout le catalogue, gardé TTL_S secondes et partagé par chaque requête du processus, donc une page
    de 20 produits (ou une rafale de visiteurs) coûte au plus un appel. Service inventory tombé ou qui refuse :
    None, le catalogue répond quand même (le stock est affiché inconnu), et l'essai suivant attend RETRY_S secondes.
    """

    TTL_S, RETRY_S = 5.0, 15.0

    def __init__(self, clients_factory=None, clock=time.monotonic):
        self._clients_factory = clients_factory or default_clients
        self._clock = clock
        self._totals: dict[int, int] | None = None
        self._until = 0.0
        self._lock = asyncio.Lock()

    async def of(self, product_id: int) -> int | None:
        totals = await self._current()
        return None if totals is None else totals.get(product_id, 0)

    async def _current(self) -> dict[int, int] | None:
        if self._clock() < self._until:
            return self._totals
        async with self._lock:  # les 20 produits d'une page se résolvent ensemble : seul le premier appelle
            if self._clock() < self._until:
                return self._totals
            clients = self._clients_factory()
            try:
                lines = await clients.stock.stock_lines(await clients.auth.service_token())
                totals: dict[int, int] = {}
                for line in lines:
                    totals[line["product_id"]] = totals.get(line["product_id"], 0) + line["quantity"]
                self._totals, self._until = totals, self._clock() + self.TTL_S
            except DOWN as exc:
                log.warning("stock totals unavailable (%s), shown as unknown for %.0f s", exc, self.RETRY_S)
                self._totals, self._until = None, self._clock() + self.RETRY_S
            return self._totals


@lru_cache
def stock_totals() -> StockTotals:
    return StockTotals()


def validate(fields: dict) -> None:
    """Règles que les types GraphQL ne peuvent pas exprimer. Lève InvalidRequest (BAD_USER_INPUT)."""
    if "name" in fields and not fields["name"]:
        raise InvalidRequest("name must not be empty")
    if "category" in fields and not fields["category"]:
        raise InvalidRequest("category must not be empty")
    if "price_cents" in fields and fields["price_cents"] < 0:
        raise InvalidRequest("priceCents must be >= 0 (integer cents)")
    if "attributes" in fields and not isinstance(fields["attributes"], dict):
        raise InvalidRequest("attributes must be a JSON object")


def product_updated(product_id: int, changed: list[str], price_cents: int) -> dict:
    """contracts/events/product_updated.json ; le prix courant voyage toujours, pour l'historique des prix du lake."""
    payload = {"product_id": product_id, "changed_fields": sorted(changed), "price_cents": price_cents}
    return new_event("product_updated", "catalog", payload)


class ProductService:
    # une suppression attend que le relais envoie les derniers événements du produit (il tourne toutes les 0,5 s) : 6
    # x 0,5 s
    DELETE_TRIES, DELETE_WAIT_S = 6, 0.5

    def __init__(self, repository: ProductRepository, clients: CatalogClients | None = None):
        self.repository = repository
        self._clients = clients

    @property
    def clients(self) -> CatalogClients:
        if self._clients is None:  # construit à la première écriture seulement : les lectures n'en ont jamais besoin
            self._clients = default_clients()
        return self._clients

    # ------------------------------------------------------------------ lectures
    def list_products(self, filter: dict | None, limit: int, offset: int, active_only: bool = False) -> dict:
        query = to_mongo_filter(filter)
        if active_only:  # vue boutique : un produit archivé n'est pas en vente
            query["status"] = "active"
        docs = self.repository.find(query, min(limit, 100), offset)
        return {"items": [to_graphql(d) for d in docs], "total": self.repository.count(query)}

    def get_product(self, product_id: int, active_only: bool = False) -> dict | None:
        doc = self.repository.get(product_id)
        if not doc or (active_only and doc["status"] != "active"):
            return None
        return to_graphql(doc)

    def categories(self) -> list[str]:
        return self.repository.categories()

    # ------------------------------------------------------------------ écritures
    async def service_token(self) -> str:
        try:
            return await self.clients.auth.service_token()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):  # auth tourne mais ne connaît pas ce compte de service
                raise DependencyUnavailable(
                    "the auth service refused the catalog-service account: set CATALOG_SERVICE_API_KEY in .env, "
                    "recreate auth-service and catalog-service, then run make seed"
                ) from exc
            raise DependencyUnavailable("auth service unavailable, retry later") from exc
        except DOWN as exc:
            raise DependencyUnavailable("auth service unavailable, retry later") from exc

    async def create_product(self, data: dict) -> dict:
        fields = to_mongo_fields(data)
        fields.setdefault("status", "active")
        fields.setdefault("tags", [])
        validate(fields)
        token = await self.service_token()  # avant l'insertion : auth tombé = rien de créé
        product_id = self.repository.next_product_id()
        doc = {"product_id": product_id, **fields, "indexed_at": datetime.now(UTC)}
        self.repository.insert(doc)
        try:
            for warehouse_id in get_settings().new_product_warehouse_ids:
                resp = await self.clients.stock.set_stock(product_id, warehouse_id, 0, token)
                resp.raise_for_status()
        except DOWN as exc:  # compensation : pas de produit sans ses lignes de stock
            self.repository.delete(product_id)
            log.warning("create product %s: stock service failed (%s), product removed", product_id, exc)
            raise DependencyUnavailable("stock service unavailable, product not created, retry later") from exc
        # l'événement seulement une fois le produit complet (un produit retiré n'atteint jamais le lake)
        created = self.repository.update(product_id, {}, product_updated(product_id, list(fields), doc["price_cents"]))
        log.info("product %s created", product_id, extra={"product_id": product_id})
        return to_graphql(created)

    def update_product(self, product_id: int, data: dict) -> dict:
        doc = self.repository.get(product_id)
        if not doc:
            raise NotFound(f"product {product_id} not found")
        fields = to_mongo_fields(data)
        validate(fields)
        changed = {k: v for k, v in fields.items() if doc.get(k) != v}
        if not changed:  # rien de nouveau : pas d'écriture, pas d'événement
            return to_graphql(doc)
        price = changed.get("price_cents", doc["price_cents"])
        event = product_updated(product_id, list(changed), price)
        updated = self.repository.update(product_id, {**changed, "indexed_at": datetime.now(UTC)}, event)
        if updated is None:  # supprimé entre-temps
            raise NotFound(f"product {product_id} not found")
        log.info("product %s updated: %s", product_id, ",".join(sorted(changed)), extra={"product_id": product_id})
        return to_graphql(updated)

    def archive_product(self, product_id: int) -> dict:
        return self.update_product(product_id, {"status": "inactive"})

    async def delete_product(self, product_id: int) -> dict:
        if not self.repository.get(product_id):
            raise NotFound(f"product {product_id} not found")
        token = await self.service_token()
        try:
            ordered = await self.clients.orders.was_ordered(product_id, token)
        except DOWN as exc:  # ne jamais supprimer à l'aveugle : un produit commandé doit rester lisible
            raise DependencyUnavailable("orders service unavailable, product kept, retry later") from exc
        if ordered:
            archived = self.archive_product(product_id)
            return {"productId": product_id, "deleted": False, "status": archived["status"]}
        for _ in range(self.DELETE_TRIES):
            if self.repository.delete_if_sent(product_id):
                break
            if not self.repository.get(product_id):
                raise NotFound(f"product {product_id} not found")
            await asyncio.sleep(self.DELETE_WAIT_S)  # ses événements sont encore dans le document
        else:  # Kafka tombé : supprimer maintenant perdrait les événements du produit
            raise DependencyUnavailable("events of this product not yet sent to Kafka, product kept, retry later")
        log.info("product %s deleted (never ordered)", product_id, extra={"product_id": product_id})
        # ses lignes de stock vides partent aussi, sinon elles restent dans la liste de stock bas sans nom. Le produit
        # est
        # déjà parti : un refus ou un service stock tombé laisse seulement des lignes à 0, donc c'est loggé, pas levé
        try:
            resp = await self.clients.stock.remove_product(product_id, token)
            resp.raise_for_status()
        except DOWN as exc:
            log.warning("product %s deleted but its stock lines were kept: %s", product_id, exc)
        return {"productId": product_id, "deleted": True, "status": "inactive"}
