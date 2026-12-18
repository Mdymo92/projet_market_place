"""Générateur d'événements réalistes pour Kafka (volet 4) : sessions de navigation, paniers, passages en caisse,
expéditions.

Les événements suivent contracts/events/*.json. Les commandes passées par l'API produisent aussi des événements
(depuis le service commandes) ; ce générateur ajoute le trafic de navigation que l'API ne voit jamais.

Env :
  KAFKA_BOOTSTRAP     kafka:9092
  EVENTS_PER_SECOND   20
  MODE                normal | black_friday  (trafic x10, plus de add_to_cart)
"""

import json
import os
import random
import signal
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

# id produit, prix, marque, connexion et poids du catalogue (généré par scripts/import_mice.py)
CATALOG = json.loads((Path(__file__).resolve().parent / "products.json").read_text(encoding="utf-8"))
PRODUCTS = {p["product_id"]: p["price_cents"] for p in CATALOG}
# probabilité que le prochain produit regardé ressemble au précédent (même marque ou même conception)
SIMILAR_NEXT = 0.6
CLOSE_WEIGHT_G = 12


def neighbours(catalog: list[dict]) -> dict[int, list[int]]:
    """Pour chaque produit, ceux qu'un visiteur qui compare des souris ouvrirait ensuite : même marque, ou même
    connexion
    et un poids à CLOSE_WEIGHT_G grammes près. C'est ce qui donne de vraies vues communes aux "souris similaires" du
    lake."""
    near: dict[int, list[int]] = {}
    for a in catalog:
        near[a["product_id"]] = [
            b["product_id"]
            for b in catalog
            if b["product_id"] != a["product_id"]
            and (
                (a["brand"] and a["brand"] == b["brand"])
                or (
                    a["wireless"] == b["wireless"]
                    and a["weight_g"] is not None
                    and b["weight_g"] is not None
                    and abs(a["weight_g"] - b["weight_g"]) <= CLOSE_WEIGHT_G
                )
            )
        ]
    return near


NEIGHBOURS = neighbours(CATALOG)
WAREHOUSES = [1, 2, 3]
DEVICES = ["mobile", "desktop", "tablet"]


def envelope(event_type: str, payload: dict) -> dict:
    return {
        "event_id": str(uuid.uuid4()),
        "event_type": event_type,
        "occurred_at": datetime.now(UTC).isoformat(),
        "producer": "generator",
        "payload": payload,
    }


class Session:
    """Un visiteur : regarde des pages, ajoute peut-être au panier, passe parfois en caisse, abandonne souvent."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.id = str(uuid.uuid4())
        self.customer_id = rng.randint(1, 25) if rng.random() < 0.6 else None
        self.device = rng.choice(DEVICES)
        self.cart: list[int] = []
        self.last: int | None = None  # dernier produit regardé
        self.done = False

    def pick(self) -> int:
        """Un produit à regarder : souvent un qui ressemble au précédent, sinon n'importe quel produit de la
        boutique."""
        near = NEIGHBOURS.get(self.last, []) if self.last is not None else []
        pid = self.rng.choice(near) if near and self.rng.random() < SIMILAR_NEXT else self.rng.choice(list(PRODUCTS))
        self.last = pid
        return pid

    def next_event(self, mode: str) -> tuple[str, str, dict]:
        """Renvoie (topic, clé, événement)."""
        r = self.rng.random()
        add_prob = 0.35 if mode == "black_friday" else 0.2
        base = {"session_id": self.id, "customer_id": self.customer_id, "device": self.device}
        if self.cart and r < 0.08:
            self.done = True
            return "clicks", self.id, envelope("checkout_started", {**base, "product_id": None, "page": "/checkout"})
        if r < 0.08 + add_prob:
            pid = self.last if self.last is not None and self.rng.random() < 0.7 else self.pick()
            self.cart.append(pid)
            return "clicks", self.id, envelope("add_to_cart", {**base, "product_id": pid, "page": f"/product/{pid}"})
        if r > 0.97:
            self.done = True  # quitte le site : un panier abandonné si self.cart n'est pas vide
        pid = self.pick()
        return "clicks", self.id, envelope("product_view", {**base, "product_id": pid, "page": f"/product/{pid}"})


def shipment_event(rng: random.Random) -> tuple[str, str, dict]:
    wid = rng.choice(WAREHOUSES)
    return (
        "shipments",
        str(wid),
        envelope(
            rng.choice(["shipment_prepared", "shipment_shipped", "shipment_delivered"]),
            {
                "shipment_id": str(uuid.uuid4()),
                "order_id": rng.randint(1, 5000),
                "warehouse_id": wid,
                "units": rng.randint(1, 5),
            },
        ),
    )


def run() -> None:
    from confluent_kafka import Producer

    bootstrap = os.getenv("KAFKA_BOOTSTRAP", "kafka:9092")
    rate = float(os.getenv("EVENTS_PER_SECOND", "20"))
    mode = os.getenv("MODE", "normal")
    if mode == "black_friday":
        rate *= 10

    producer = Producer({"bootstrap.servers": bootstrap, "enable.idempotence": True, "linger.ms": 20})
    rng = random.Random()
    sessions: list[Session] = []
    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"generator: {rate} events/s to {bootstrap}, mode={mode}", flush=True)

    sent = 0
    while running:
        started = time.monotonic()
        while len(sessions) < max(5, int(rate)):
            sessions.append(Session(rng))
        for _ in range(int(rate)):
            if rng.random() < 0.05:
                topic, key, event = shipment_event(rng)
            else:
                s = rng.choice(sessions)
                topic, key, event = s.next_event(mode)
                if s.done:
                    sessions.remove(s)
            producer.produce(topic, key=key, value=json.dumps(event))
            sent += 1
        producer.poll(0)
        if sent % 1000 < rate:
            print(f"generator: {sent} events sent", flush=True)
        time.sleep(max(0.0, 1.0 - (time.monotonic() - started)))
    producer.flush(5)


if __name__ == "__main__":
    run()
