"""
302 跳转服务缓存 TTL 语义测试

缓存 TTL 不得超过下载地址的剩余有效期（expires_time 已含 300 秒过期余量），
也不得超过默认上限；即将/已经过期的地址不进入缓存，
避免客户端拿到过期 URL 导致播放失败
"""
import asyncio
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx

from conftest import REDIRECT_HEAVY_DEPS, stub_modules

API_PATH = "/api/v1/plugin/P115StrmHelper/redirect_url"
PICKCODE = "2" * 17
UA = "ttl-test-ua"


def _build_service(expires_time: int):
    wrapper = MagicMock()
    wrapper.get_download_url_with_ua.return_value = (
        "https://cdn.115.com/file/movie.mp4?t=1800000000",
        "movie.mp4",
        expires_time,
    )
    with patch.dict("sys.modules", stub_modules(REDIRECT_HEAVY_DEPS)):
        from redirect_service import RedirectService
        svc = RedirectService(wrapper)
    return svc


def _async_client(svc):
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=svc.create_app()),
        base_url="http://test",
        headers={"user-agent": UA},
    )


def _request_twice(svc):
    async def _run():
        async with _async_client(svc) as client:
            r1 = await client.get(API_PATH, params={"pickcode": PICKCODE})
            r2 = await client.get(API_PATH, params={"pickcode": PICKCODE})
            return r1, r2

    return asyncio.run(_run())


def test_valid_url_cached():
    svc = _build_service(int(time.time()) + 3600)
    wrapper = svc._client
    wrapper.get_download_url_with_ua.reset_mock()
    r1, r2 = _request_twice(svc)
    assert r1.status_code == 302 and r2.status_code == 302
    assert wrapper.get_download_url_with_ua.call_count == 1, (
        "有效期内第二次请求应命中缓存"
    )


def test_refresh_forces_new_download_link():
    """流代理换链带 refresh=1 时必须跳过缓存重新向 115 签发"""
    svc = _build_service(int(time.time()) + 3600)
    wrapper = svc._client
    wrapper.get_download_url_with_ua.reset_mock()

    async def _run():
        async with _async_client(svc) as client:
            r1 = await client.get(API_PATH, params={"pickcode": PICKCODE})
            r2 = await client.get(
                API_PATH, params={"pickcode": PICKCODE, "refresh": "1"}
            )
            return r1, r2

    r1, r2 = asyncio.run(_run())
    assert r1.status_code == 302 and r2.status_code == 302
    assert wrapper.get_download_url_with_ua.call_count == 2


def test_expired_url_not_cached():
    svc = _build_service(int(time.time()) - 5)
    wrapper = svc._client
    wrapper.get_download_url_with_ua.reset_mock()
    r1, r2 = _request_twice(svc)
    assert r1.status_code == 302 and r2.status_code == 302
    assert wrapper.get_download_url_with_ua.call_count == 2, (
        "已过期地址不得进入缓存，第二次请求应重新回源"
    )


def test_cache_hit_diag_uses_30_second_window(monkeypatch):
    svc = _build_service(int(time.time()) + 3600)
    module_globals = svc._playback_log_allowed.__globals__
    monkeypatch.setitem(module_globals, "media_diag_enabled", lambda: True)

    async def _run():
        async with _async_client(svc) as client:
            return [
                await client.get(API_PATH, params={"pickcode": PICKCODE})
                for _ in range(3)
            ]

    with patch.object(module_globals["logger"], "info") as info_log:
        responses = asyncio.run(_run())

    assert [response.status_code for response in responses] == [302, 302, 302]
    messages = [call.args[0] for call in info_log.call_args_list]
    assert sum("签发诊断: 新签发" in message for message in messages) == 1
    assert sum("签发诊断: 缓存命中" in message for message in messages) == 1


def test_internal_client_ip_header_requires_loopback_peer():
    from redirect_service import RedirectService

    request = SimpleNamespace(
        headers={"x-strm-client-ip": "192.168.1.50"},
        client=SimpleNamespace(host="127.0.0.1"),
    )
    assert RedirectService._real_client_ip(request) == "192.168.1.50"

    request.client.host = "192.168.1.10"
    request.headers["x-forwarded-for"] = "192.168.1.60"
    assert RedirectService._real_client_ip(request) == "192.168.1.60"


def test_internal_client_ip_header_accepts_shared_service_token():
    from redirect_service import RedirectService
    from utils import get_internal_service_token

    request = SimpleNamespace(
        headers={
            "x-strm-client-ip": "192.168.1.50",
            "x-strm-internal-token": get_internal_service_token(),
        },
        client=SimpleNamespace(host="192.168.1.10"),
    )
    assert RedirectService._real_client_ip(request) == "192.168.1.50"

    request.headers["x-strm-internal-token"] = "wrong-token"
    request.headers["x-forwarded-for"] = "192.168.1.60"
    assert RedirectService._real_client_ip(request) == "192.168.1.60"


def test_ttl_capped_at_default():
    svc = _build_service(int(time.time()) + 86400)
    r1, _ = _request_twice(svc)
    assert r1.status_code == 302
    entries = [
        entry
        for key, entry in svc._cache._data.items()
        if key.startswith(PICKCODE + ":")
    ]
    assert len(entries) == 1, "长有效期地址应进入缓存"
    entry = entries[0]
    _, expiry = entry
    remaining = expiry - time.monotonic()

    # expiry 由单调时钟加浮点 ttl 求得，回读会有 ulp 级舍入，断言需容忍浮点误差
    assert remaining <= 90 + 1e-6, f"TTL 不得超过默认上限 90 秒，实际 {remaining}"
    assert remaining > 0
