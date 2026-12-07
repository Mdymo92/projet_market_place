"""Two outbox relays on one table (two orders-service instances): each event is sent once, in order.

Needs a real PostgreSQL (the advisory lock is the point): set OUTBOX_TEST_DATABASE_URL to a role whose
search_path has an `outbox` table (CI job database-scripts uses orders_svc after the migrations).
Skipped otherwise. Checked against the relay without its lock: every event went out twice, out of order.
"""

import asyncio
import json
import os
import uuid

import pytest

URL = os.environ.get("OUTBOX_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="needs OUTBOX_TEST_DATABASE_URL (real PostgreSQL)")
TOPIC = "relay-test"


class FakeProducer:
    """Collects what would go to Kafka; can fail after a number of sends (Kafka or the instance dying)."""

    def __init__(self, sent: list, fail_after: int | None = None):
        self.sent, self.fail_after = sent, fail_after

    async def send(self, topic, value, key):
        await asyncio.sleep(0)  # let the other relay run in between
        if self.fail_after is not None and self.fail_after <= 0:
            raise ConnectionError("broker gone")
        if self.fail_after is not None:
            self.fail_after -= 1
        if topic == TOPIC:
            self.sent.append(json.loads(value)["n"])
        future = asyncio.get_running_loop().create_future()
        future.set_result(None)
        return future

    async def stop(self):
        pass


@pytest.fixture
def engine():
    from sqlalchemy import create_engine, text

    eng = create_engine(URL, pool_size=4)
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM outbox WHERE topic = :t"), {"t": TOPIC})
        for n in range(1, 1201):
            event = {"event_id": str(uuid.uuid4()), "n": n}
            conn.execute(
                text("INSERT INTO outbox (event_id, topic, key, value) VALUES (:id, :t, :k, CAST(:v AS jsonb))"),
                {"id": event["event_id"], "t": TOPIC, "k": str(n % 40), "v": json.dumps(event)},
            )
    yield eng
    with eng.begin() as conn:
        conn.execute(text("DELETE FROM outbox WHERE topic = :t"), {"t": TOPIC})
    eng.dispose()


def left(engine) -> int:
    from sqlalchemy import text

    with engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM outbox WHERE published_at IS NULL")).scalar()


async def drain(engine, relays):
    async def loop(relay):
        while left(engine):
            try:
                await relay.publish_once()
            except ConnectionError:
                return  # this relay's instance is gone
            await asyncio.sleep(0.001)

    await asyncio.wait_for(asyncio.gather(*(loop(r) for r in relays)), timeout=60)


def make_relay(engine, producer):
    from app.core.events import OutboxRelay

    relay = OutboxRelay(lambda: engine, "unused", batch_size=100)
    relay.producer = producer
    return relay


def test_two_relays_send_each_event_once_and_in_order(engine):
    sent: list[int] = []
    asyncio.run(drain(engine, [make_relay(engine, FakeProducer(sent)), make_relay(engine, FakeProducer(sent))]))
    assert len(sent) == 1200
    assert sent == sorted(sent)  # oldest first, so the events of one order stay in order


def test_the_other_relay_takes_over_when_one_dies_mid_batch(engine):
    sent: list[int] = []
    dying = make_relay(engine, FakeProducer(sent, fail_after=150))  # dies in its second batch
    asyncio.run(drain(engine, [dying, make_relay(engine, FakeProducer(sent))]))
    assert left(engine) == 0
    assert set(sent) == set(range(1, 1201))  # nothing lost
    assert len(sent) - len(set(sent)) <= 100  # at most the dead batch again (at least once, deduplicated on event_id)
