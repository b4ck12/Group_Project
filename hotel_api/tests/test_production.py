"""Unit tests for production backend features: thread-local HttpClient, TTLCache, search_with_status, AsyncHotelClient."""
import asyncio
import threading
import time

from hotel_api import AsyncHotelClient, HotelClient, HotelListing, SearchQuery
from hotel_api.cache import TTLCache
from hotel_api.http_client import HttpClient


def test_http_client_creates_isolated_session_per_thread():
    hc = HttpClient()
    sessions = []
    lock = threading.Lock()

    def worker():
        s1 = hc.session
        s2 = hc.session
        assert s1 is s2
        with lock:
            sessions.append((threading.get_ident(), id(s1)))

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({sid for _, sid in sessions}) == 4, "Each thread must have its own curl_cffi Session"
    hc.close()


def test_ttl_cache_hit_expiry_and_eviction():
    cache = TTLCache(default_ttl=0.1, max_size=2)
    cache.set("k1", "v1")
    assert cache.get("k1") == "v1"
    cache.set("k2", "v2")
    cache.set("k3", "v3")  # evicts oldest ("k1")
    assert cache.get("k1") is None
    assert cache.get("k2") == "v2"
    assert cache.get("k3") == "v3"
    time.sleep(0.15)
    assert cache.get("k2") is None


def test_hotel_client_cache_and_search_with_status(monkeypatch):
    calls = {"agoda": 0}

    def fake_agoda(q):
        calls["agoda"] += 1
        return [HotelListing(provider="agoda", hotel_id="1", name="Cached Hotel", price_per_night=500_000)]

    def failing_airbnb(q):
        raise RuntimeError("429 Too Many Requests")

    with HotelClient(cache_ttl=60.0) as client:
        monkeypatch.setattr(client.providers["agoda"], "search", fake_agoda)
        monkeypatch.setattr(client.providers["airbnb"], "search", failing_airbnb)

        q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
        resp1 = client.search_with_status(q, providers=["agoda", "airbnb"])
        assert len(resp1.results) == 1
        assert calls["agoda"] == 1
        st_map = {s.provider: s for s in resp1.statuses}
        assert st_map["agoda"].ok is True
        assert st_map["agoda"].cached is False
        assert st_map["agoda"].count == 1
        assert st_map["airbnb"].ok is False
        assert "429" in (st_map["airbnb"].error or "")

        # Second call hits cache for agoda without calling provider again
        resp2 = client.search_with_status(q, providers=["agoda"])
        assert calls["agoda"] == 1
        assert resp2.statuses[0].cached is True
        assert len(resp2.results) == 1


def test_async_hotel_client_search_and_status(monkeypatch):
    async def _run():
        async with AsyncHotelClient(cache_ttl=60.0) as client:
            monkeypatch.setattr(
                client._sync.providers["agoda"],
                "search",
                lambda q: [HotelListing(provider="agoda", hotel_id="a1", name="Async Hotel", price_per_night=700_000)],
            )
            q = SearchQuery(destination="Da Nang", check_in="2027-01-15", check_out="2027-01-17")
            res = await client.search(q, providers=["agoda"])
            assert len(res) == 1
            assert res[0].name == "Async Hotel"

            resp = await client.search_with_status(q, providers=["agoda"])
            assert resp.statuses[0].cached is True

    asyncio.run(_run())
