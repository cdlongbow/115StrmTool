"""
多端播放（same_playback）流程测试

同一文件已有其他 UA 的回源缓存时，应复制副本换取独立下载地址，
并在取地址完成后调度延迟清理；无并发或复制失败时回退原文件
"""
import asyncio
import time
from unittest.mock import MagicMock, patch

import httpx

from conftest import P115_NATIVE_MODULES, REDIRECT_HEAVY_DEPS, stub_missing, stub_modules

# patch 目标解析会重新导入 redirect_service，链式依赖真实 p115 底层库，需模块级兜底保证独立可跑
stub_missing(P115_NATIVE_MODULES)

API_PATH = "/api/v1/plugin/P115StrmHelper/redirect_url"
PICKCODE = "3" * 17
COPY_PC = "9" * 17
UA_FIRST = "Emby/iOS"
UA_SECOND = "Emby/Android"


def _build_service(same_playback):
    wrapper = MagicMock()
    wrapper.get_download_url_with_ua.return_value = (
        "https://cdn.115.com/file/movie.mp4?t=1800000000",
        "movie.mp4",
        int(time.time()) + 3600,
    )
    wrapper.copy_pickcode.return_value = COPY_PC
    with patch.dict("sys.modules", stub_modules(REDIRECT_HEAVY_DEPS)):
        from redirect_service import RedirectService
        svc = RedirectService(
            wrapper,
            same_playback=same_playback,
            same_playback_dir="/多端播放",
        )
    svc._copy_dir_pids["/多端播放"] = 123
    return svc


def _request_seq(svc, user_agents, settle=0.0):
    """
    在同一事件循环内依序发起多个不同 UA 的跳转请求

    :param svc: 被测服务
    :param user_agents: 依序使用的 UA 列表
    :param settle: 最后一次响应后额外等待的秒数，用于等待清理任务落地

    :return List: 各请求的响应对象列表
    """
    async def _run():
        with patch("redirect_service.COPY_CLEANUP_DELAY", 0.01):
            transport = httpx.ASGITransport(app=svc.create_app())
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test",
            ) as client:
                responses = []
                for ua in user_agents:
                    responses.append(
                        await client.get(
                            API_PATH,
                            params={"pickcode": PICKCODE},
                            headers={"user-agent": ua},
                        )
                    )
                if settle > 0:
                    await asyncio.sleep(settle)
                return responses

    return asyncio.run(_run())


def _request_header_seq(svc, headers_list):
    async def _run():
        with patch("redirect_service.COPY_CLEANUP_DELAY", 0.01):
            transport = httpx.ASGITransport(app=svc.create_app())
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test",
            ) as client:
                return [
                    await client.get(
                        API_PATH,
                        params={"pickcode": PICKCODE},
                        headers=headers,
                    )
                    for headers in headers_list
                ]

    return asyncio.run(_run())


def test_copy_cleanup_delay_at_least_thirty_seconds():
    from redirect_service import COPY_CLEANUP_DELAY
    assert COPY_CLEANUP_DELAY >= 30.0


def test_first_ua_no_copy():
    svc = _build_service(True)
    r1 = _request_seq(svc, [UA_FIRST])[0]
    assert r1.status_code == 302
    svc._client.copy_pickcode.assert_not_called()


def test_second_ua_uses_copy_and_cleans_up():
    svc = _build_service(True)
    r1, r2 = _request_seq(svc, [UA_FIRST, UA_SECOND], settle=0.1)
    assert (r1.status_code, r2.status_code) == (302, 302)
    svc._client.copy_pickcode.assert_called_once()
    fetch_pc = svc._client.get_download_url_with_ua.call_args_list[-1].args[0]
    assert fetch_pc == COPY_PC, "第二个 UA 应以副本 pickcode 请求下载地址"
    cleanup_pcs = [c.args[0] for c in svc._client.delete_file.call_args_list]
    assert COPY_PC in cleanup_pcs, "副本应在取址后被调度删除"


def test_same_ua_different_device_uses_copy():
    svc = _build_service(True)
    responses = _request_header_seq(svc, [
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-a"},
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-b"},
    ])
    assert [response.status_code for response in responses] == [302, 302]
    svc._client.copy_pickcode.assert_called_once()
    fetched = [
        call.args[0]
        for call in svc._client.get_download_url_with_ua.call_args_list
    ]
    assert fetched == [PICKCODE, COPY_PC]


def test_same_ua_same_device_reuses_cache():
    svc = _build_service(True)
    responses = _request_header_seq(svc, [
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-a"},
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-a"},
    ])
    assert [response.status_code for response in responses] == [302, 302]
    svc._client.copy_pickcode.assert_not_called()
    assert svc._client.get_download_url_with_ua.call_count == 1


def test_copy_failure_falls_back_to_original():
    svc = _build_service(True)
    svc._client.copy_pickcode.return_value = None
    _, r2 = _request_seq(svc, [UA_FIRST, UA_SECOND])
    assert r2.status_code == 302
    fetch_pc = svc._client.get_download_url_with_ua.call_args_list[-1].args[0]
    assert fetch_pc == PICKCODE, "复制失败应回退到原文件"
    svc._client.delete_file.assert_not_called()


def test_disabled_same_playback_never_copies():
    svc = _build_service(False)
    _request_seq(svc, [UA_FIRST, UA_SECOND])
    svc._client.copy_pickcode.assert_not_called()
    fetch_pc = svc._client.get_download_url_with_ua.call_args_list[-1].args[0]
    assert fetch_pc == PICKCODE


def test_disabled_same_playback_ignores_device_sessions():
    svc = _build_service(False)
    responses = _request_header_seq(svc, [
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-a"},
        {"user-agent": UA_FIRST, "x-emby-device-id": "device-b"},
    ])
    assert [response.status_code for response in responses] == [302, 302]
    svc._client.copy_pickcode.assert_not_called()
    assert svc._client.get_download_url_with_ua.call_count == 1


def test_copy_url_cache_ttl_does_not_outlive_cleanup():
    svc = _build_service(True)

    async def _run():
        with patch("redirect_service.COPY_CLEANUP_DELAY", 30.0):
            transport = httpx.ASGITransport(app=svc.create_app())
            async with httpx.AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                try:
                    await client.get(
                        API_PATH,
                        params={"pickcode": PICKCODE},
                        headers={"user-agent": UA_FIRST},
                    )
                    second = await client.get(
                        API_PATH,
                        params={"pickcode": PICKCODE},
                        headers={"user-agent": UA_SECOND},
                    )
                    cached_second = await client.get(
                        API_PATH,
                        params={"pickcode": PICKCODE},
                        headers={"user-agent": UA_SECOND},
                    )
                    entries = [
                        entry
                        for key, entry in svc._cache._data.items()
                        if key.startswith(PICKCODE + ":")
                    ]
                    copy_entry = next(
                        entry for entry in entries if entry[0][2] is not None
                    )
                    remaining = copy_entry[1] - time.monotonic()
                    assert 0 < remaining <= 30.0
                    assert second.headers["x-strm-copy-cache-ttl"] == "29.0"
                    assert cached_second.headers["x-strm-copy-cache-ttl"] == "29.0"
                    assert svc._client.get_download_url_with_ua.call_count == 2
                finally:
                    await svc.aclose()

    asyncio.run(_run())


def test_lifespan_close_cancels_waits_and_deletes_pending_copy():
    svc = _build_service(True)

    async def _run():
        svc._schedule_copy_cleanup(COPY_PC)
        task = next(iter(svc._cleanup_tasks))
        app = svc.create_app()
        async with app.router.lifespan_context(app):
            assert not task.done()
        assert task.cancelled()
        assert svc._cleanup_tasks == set()
        assert svc._pending_cleanup == set()

    asyncio.run(_run())
    svc._client.delete_file.assert_called_once_with(COPY_PC)


def test_copy_uses_stable_dir_pid():
    svc = _build_service(True)
    svc._copy_dir_pids = {}
    svc._client.ensure_folder.return_value = 777
    _, r2 = _request_seq(svc, [UA_FIRST, UA_SECOND])
    assert r2.status_code == 302
    pid = svc._client.copy_pickcode.call_args.args[1]
    assert pid == 777
    assert svc._copy_dir_pids["/多端播放"] == 777, "目录 ID 应按目录缓存复用"
