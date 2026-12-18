"""Circuit breaker en test : une dépendance morte fait ouvrir le breaker, puis les appels échouent tout de suite."""

import asyncio

import httpx
import pytest

from app.clients.resilience import CircuitOpen, ResilientClient


def _client(handler, fail_max=2, reset_timeout_s=30):
    transport = httpx.MockTransport(handler)
    return ResilientClient(
        "payment", "http://payment", fail_max=fail_max, reset_timeout_s=reset_timeout_s, transport=transport
    )


def test_retry_then_success():
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(503 if calls["n"] < 3 else 201, json={})

    resp = asyncio.run(_client(handler).post("/v1/payments"))
    assert resp.status_code == 201
    assert calls["n"] == 3  # deux nouvelles tentatives


def test_breaker_opens_after_repeated_failures():
    def down(request):
        raise httpx.ConnectError("payment is down")

    client = _client(down, fail_max=2)

    async def scenario():
        for _ in range(2):
            with pytest.raises(httpx.ConnectError):
                await client.post("/v1/payments")
        with pytest.raises(CircuitOpen):
            await client.post("/v1/payments")  # échoue tout de suite, aucun appel réseau

    asyncio.run(scenario())


def test_breaker_closes_again_once_the_dependency_is_back():
    state = {"down": True, "calls": 0}

    def handler(request):
        state["calls"] += 1
        if state["down"]:
            raise httpx.ConnectError("payment is down")
        return httpx.Response(201, json={})

    client = _client(handler, fail_max=1, reset_timeout_s=0.2)

    async def scenario():
        with pytest.raises(httpx.ConnectError):
            await client.post("/v1/payments")
        with pytest.raises(CircuitOpen):
            await client.post("/v1/payments")  # encore dans le reset_timeout
        state["down"] = False
        await asyncio.sleep(0.3)
        assert (await client.post("/v1/payments")).status_code == 201  # l'appel d'essai (semi-ouvert) réussit
        assert client.breaker.current_state == "closed"

    asyncio.run(scenario())
