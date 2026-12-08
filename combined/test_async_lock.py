"""
按 key 异步互斥锁与 TTL 缓存单元测试
"""
import asyncio

from utils import (
    AsyncKeyLock,
    AsyncTtlCache,
    PlaybackLogDeduper,
    get_internal_service_token,
    is_internal_service_token_valid,
)


def test_key_lock_serializes_same_key():
    async def _run():
        lock = AsyncKeyLock()
        in_flight = 0
        peak = 0
        order = []

        async def worker(i):
            nonlocal in_flight, peak
            async with lock.acquire("k"):
                in_flight += 1
                peak = max(peak, in_flight)
                order.append(i)
                await asyncio.sleep(0.01)
                in_flight -= 1

        await asyncio.gather(*(worker(i) for i in range(5)))
        return peak, order

    peak, order = asyncio.run(_run())
    assert peak == 1, "同一 key 的并发段应串行执行"
    assert order == [0, 1, 2, 3, 4]


def test_key_lock_independent_keys_parallel():
    async def _run():
        lock = AsyncKeyLock()
        in_flight = 0
        peak = 0

        async def worker(k):
            nonlocal in_flight, peak
            async with lock.acquire(k):
                in_flight += 1
                peak = max(peak, in_flight)
                await asyncio.sleep(0.05)
                in_flight -= 1

        await asyncio.gather(*(worker(f"k{i}") for i in range(5)))
        return peak

    peak = asyncio.run(_run())
    assert peak == 5, "不同 key 的并发段应并行执行"


def test_key_lock_cleanup_empty():
    async def _run():
        lock = AsyncKeyLock()
        async with lock.acquire("a"):
            pass
        async with lock.acquire("b"):
            pass
        return len(lock._locks)

    assert asyncio.run(_run()) == 0, "无使用者后锁应被清理"


def test_internal_service_token_validation():
    token = get_internal_service_token()
    assert token
    assert is_internal_service_token_valid(token) is True
    assert is_internal_service_token_valid("") is False
    assert is_internal_service_token_valid(token + "x") is False
    assert is_internal_service_token_valid("非 ASCII token") is False


def test_playback_log_deduper_window(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("utils.monotonic", lambda: clock[0])
    deduper = PlaybackLogDeduper(ttl=30.0)

    async def _run():
        assert await deduper.allow("key") is True
        assert await deduper.allow("key") is False
        clock[0] = 29.999
        assert await deduper.allow("key") is False
        clock[0] = 30.0
        assert await deduper.allow("key") is True

    asyncio.run(_run())


def test_playback_log_deduper_fixed_window(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("utils.monotonic", lambda: clock[0])
    deduper = PlaybackLogDeduper(ttl=30.0)

    async def _run():
        assert await deduper.allow("key") is True
        for now in (5, 10, 15, 20, 25):
            clock[0] = now
            assert await deduper.allow("key") is False
        clock[0] = 30.0
        assert await deduper.allow("key") is True

    asyncio.run(_run())


def test_playback_log_deduper_key_isolation():
    deduper = PlaybackLogDeduper()

    async def _run():
        assert await deduper.allow("a") is True
        assert await deduper.allow("b") is True
        assert await deduper.allow("a") is False

    asyncio.run(_run())


def test_playback_log_deduper_concurrent_single_output():
    deduper = PlaybackLogDeduper()

    async def _run():
        results = await asyncio.gather(*(deduper.allow("key") for _ in range(100)))
        return results

    assert sum(asyncio.run(_run())) == 1


def test_playback_log_deduper_lru_and_clear():
    deduper = PlaybackLogDeduper(max_size=2)

    async def _run():
        assert await deduper.allow("a") is True
        assert await deduper.allow("b") is True
        assert await deduper.allow("a") is False
        assert await deduper.allow("c") is True
        assert await deduper.allow("b") is True
        deduper.clear()
        assert await deduper.allow("a") is True

    asyncio.run(_run())


def test_cache_put_per_entry_ttl():
    cache = AsyncTtlCache(ttl=90)

    async def _run():
        async with cache.lock:
            cache.put("short", 1, ttl=0.1)
            cache.put("long", 2, ttl=5)
        await asyncio.sleep(0.15)
        async with cache.lock:
            assert cache.get("short") is None, "短 ttl 条目应已过期"
            assert cache.get("long") == 2, "长 ttl 条目应仍有效"
            assert cache.get("missing") is None

    asyncio.run(_run())
