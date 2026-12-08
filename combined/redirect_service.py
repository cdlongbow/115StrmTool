from contextlib import asynccontextmanager
from hashlib import sha256
from ipaddress import ip_address
from json import dumps as json_dumps
from time import time
from typing import AsyncIterator, Dict, Optional, Set, Tuple
from urllib.parse import quote, unquote, urlsplit

import asyncio

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from config_manager import config_manager
from logger import logger
from p115_client_wrapper import P115ClientWrapper
from utils import (
    AsyncKeyLock,
    AsyncTtlCache,
    PlaybackLogDeduper,
    describe_media_url,
    is_internal_service_token_valid,
    media_diag_enabled,
)

CACHE_TTL_DEFAULT = 90
DOWNLOAD_API_PATH = "/api/v1/plugin/P115StrmHelper/redirect_url"
COPY_CLEANUP_DELAY = 30.0
COPY_DIR_DEFAULT = "/多端播放"


class RedirectService:
    def __init__(
        self,
        client: P115ClientWrapper,
        same_playback: Optional[bool] = None,
        same_playback_dir: Optional[str] = None,
    ):
        self._client = client
        self._cache = AsyncTtlCache(ttl=CACHE_TTL_DEFAULT, max_size=1000)
        self._key_lock = AsyncKeyLock()
        self._same_playback_override = same_playback
        self._same_playback_dir_override = same_playback_dir
        self._copy_dir_pids: Dict[str, int] = {}
        self._pending_cleanup: Set[str] = set()
        self._cleanup_tasks: Set[asyncio.Task] = set()
        self._deleting_copies: Set[str] = set()
        self._inflight_sessions: Dict[str, Dict[str, int]] = {}
        self._playback_log_deduper = PlaybackLogDeduper()

    def _get_same_playback(self) -> Tuple[bool, str]:
        """
        读取多端播放配置

        :return Tuple: (是否开启多端播放, 副本目录)
        """
        if self._same_playback_override is not None:
            return (
                self._same_playback_override,
                self._same_playback_dir_override or COPY_DIR_DEFAULT,
            )
        cfg = config_manager.get().get("p115", {})
        return (
            bool(cfg.get("same_playback", False)),
            cfg.get("same_playback_dir") or COPY_DIR_DEFAULT,
        )

    async def _resolve_copy_dir_pid(self, copy_dir: str) -> Optional[int]:
        """
        解析副本目录 ID，按目录路径分别缓存，目录配置切换后互不影响

        :param copy_dir (str): 副本目录网盘路径

        :return int: 目录 ID，失败返回 None
        """
        cached = self._copy_dir_pids.get(copy_dir)
        if cached is not None:
            return cached
        pid = await asyncio.to_thread(self._client.ensure_folder, copy_dir)
        if pid:
            self._copy_dir_pids[copy_dir] = pid
        return pid

    async def _create_copy(self, pickcode: str, copy_dir: str) -> Optional[str]:
        """
        为多端播放创建文件副本

        :param pickcode (str): 源文件 pickcode
        :param copy_dir (str): 副本目录网盘路径

        :return str: 副本 pickcode，失败返回 None
        """
        pid = await self._resolve_copy_dir_pid(copy_dir)
        if not pid:
            logger.warning("【302跳转服务】无法解析多端播放目录: %s", copy_dir)
            return None
        copied = await asyncio.to_thread(self._client.copy_pickcode, pickcode, pid)
        if copied == pickcode:
            logger.warning(
                "【302跳转服务】复制返回了源文件 pickcode，按失败处理避免误删原文件: pickcode=%s",
                pickcode,
            )
            return None
        return copied

    def _copy_cache_ttl(self) -> float:
        """
        计算副本直链允许的最大缓存时间，为清理任务预留一秒安全余量

        :return float: 副本直链缓存秒数，清理窗口不足一秒时不缓存
        """
        return max(0.0, COPY_CLEANUP_DELAY - 1.0)

    async def _delete_copy(self, pickcode: str) -> None:
        """
        删除单个多端播放副本并释放清理引用

        :param pickcode (str): 副本 pickcode
        """
        self._deleting_copies.add(pickcode)
        try:
            await asyncio.to_thread(self._client.delete_file, pickcode)
        except Exception:
            logger.warning(
                "【302跳转服务】清理多端播放副本失败: %s",
                pickcode,
                exc_info=True,
            )
        finally:
            self._deleting_copies.discard(pickcode)
            self._pending_cleanup.discard(pickcode)

    def _on_cleanup_done(self, task: asyncio.Task) -> None:
        """
        回收已完成的副本清理任务并记录异常

        :param task (asyncio.Task): 已完成的清理任务
        """
        self._cleanup_tasks.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is not None:
            logger.warning("【302跳转服务】副本清理任务异常", exc_info=exc)

    def _schedule_copy_cleanup(self, pickcode: str) -> None:
        """
        延迟清理多端播放副本，避免长期占用网盘空间；同一副本在清理完成前只调度一次

        :param pickcode (str): 副本 pickcode
        """
        if pickcode in self._pending_cleanup:
            return
        self._pending_cleanup.add(pickcode)

        async def _cleanup() -> None:
            await asyncio.sleep(COPY_CLEANUP_DELAY)
            await self._delete_copy(pickcode)

        try:
            task = asyncio.create_task(_cleanup())
        except RuntimeError:
            self._pending_cleanup.discard(pickcode)
            logger.warning("【302跳转服务】无法调度副本清理: %s", pickcode)
            return
        self._cleanup_tasks.add(task)
        task.add_done_callback(self._on_cleanup_done)

    async def aclose(self) -> None:
        """
        取消并等待副本清理任务，补删尚未清理的副本后释放去重状态
        """
        pending = set(self._pending_cleanup)
        tasks = [task for task in self._cleanup_tasks if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for pickcode in pending:
            if pickcode in self._pending_cleanup and pickcode not in self._deleting_copies:
                await self._delete_copy(pickcode)
        self._cleanup_tasks.clear()
        self._playback_log_deduper.clear()

    def close(self) -> None:
        """
        同步兜底关闭：取消已知任务并补删副本，释放播放日志去重状态
        """
        for task in list(self._cleanup_tasks):
            task.cancel()
        for pickcode in list(self._pending_cleanup):
            if pickcode in self._deleting_copies:
                continue
            try:
                self._client.delete_file(pickcode)
            except Exception:
                logger.warning(
                    "【302跳转服务】关闭时清理多端播放副本失败: %s",
                    pickcode,
                    exc_info=True,
                )
            else:
                self._pending_cleanup.discard(pickcode)
        self._cleanup_tasks.clear()
        self._playback_log_deduper.clear()

    def create_app(self) -> FastAPI:
        @asynccontextmanager
        async def lifespan(app: FastAPI) -> AsyncIterator[None]:
            """
            跳转服务关闭时取消并等待清理任务，补删残留副本

            :param app (FastAPI): 当前跳转服务应用

            :yields None: 服务运行上下文
            """
            try:
                yield
            finally:
                await self.aclose()

        app = FastAPI(title="115 STRM 302 跳转服务", lifespan=lifespan)

        @app.api_route(DOWNLOAD_API_PATH, methods=["GET", "HEAD", "POST"])
        async def redirect_url_endpoint(request: Request):
            pickcode = request.query_params.get("pickcode") or ""
            return await self._do_redirect(pickcode, request)

        @app.api_route(DOWNLOAD_API_PATH + "/{file_id}", methods=["GET", "HEAD", "POST"])
        async def redirect_url_with_id(request: Request, file_id: str):
            pickcode = request.query_params.get("pickcode") or file_id
            return await self._do_redirect(pickcode, request)

        @app.api_route("/redirect_url", methods=["GET", "HEAD", "POST"])
        async def redirect_url_short(request: Request):
            pickcode = request.query_params.get("pickcode") or ""
            return await self._do_redirect(pickcode, request)

        @app.api_route("/{path:path}", methods=["GET", "HEAD"])
        async def fallback_redirect(request: Request, path: str):
            pickcode = self._extract_pickcode_from_path(path, request)
            return await self._do_redirect(pickcode, request)

        return app

    @staticmethod
    def _ua_hash(user_agent: str) -> str:
        return sha256(user_agent.encode("utf-8")).hexdigest()[:16]

    def _cache_key(self, pickcode: str, session_key: str) -> str:
        return f"{pickcode}:{session_key}"

    def _session_key(
        self, request: Request, user_agent: str, same_playback: bool = True
    ) -> str:
        """
        构造缓存会话键；多端播放开启时纳入设备会话，关闭时保持 pickcode + UA 行为

        :param request (Request): 当前跳转请求
        :param user_agent (str): 请求 UA
        :param same_playback (bool): 是否按设备会话隔离

        :return str: 会话摘要
        """
        session_id = "single"
        if same_playback:
            session_id = (
                request.headers.get("x-strm-session-id")
                or request.headers.get("x-emby-device-id")
                or request.headers.get("x-device-id")
                or self._real_client_ip(request)
                or "unknown"
            )
        return self._ua_hash(f"{session_id.strip()}\n{user_agent}")

    async def _playback_log_allowed(
        self, event: str, pickcode: str, client_ip: str
    ) -> bool:
        """
        判断播放日志是否应在当前 30 秒窗口输出

        :param event (str): 播放事件类型
        :param pickcode (str): 媒体 pickcode
        :param client_ip (str): 客户端 IP

        :return bool: 当前窗口首次出现返回 True
        """
        return await self._playback_log_deduper.allow(
            f"redirect:{event}:{pickcode}:{client_ip}"
        )

    @staticmethod
    def _real_client_ip(request: Request) -> str:
        peer = request.client.host if request.client else ""
        internal_ip = request.headers.get("x-strm-client-ip")
        if internal_ip:
            if is_internal_service_token_valid(
                request.headers.get("x-strm-internal-token") or ""
            ):
                return internal_ip.strip()
            try:
                if ip_address(peer).is_loopback:
                    return internal_ip.strip()
            except ValueError:
                pass
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",", 1)[0].strip()
        xri = request.headers.get("x-real-ip")
        if xri:
            return xri.strip()
        return peer

    @staticmethod
    def _extract_file_name(url: str) -> str:
        return unquote(urlsplit(url).path.rpartition("/")[-1])

    async def _do_redirect(self, pickcode: str, request: Request) -> Response:
        client_ip = self._real_client_ip(request)
        user_agent = (request.headers.get("user-agent") or "")[:256]
        if await self._playback_log_allowed("request_ua", pickcode, client_ip):
            logger.debug("【302跳转服务】UA: %s", user_agent[:64])

        if not pickcode or len(pickcode) != 17 or not pickcode.isalnum():
            logger.debug("【302跳转服务】无效 pickcode: %s", pickcode)
            return JSONResponse(
                status_code=400,
                content={"code": -1, "msg": "Missing or invalid pickcode", "data": None},
            )

        same_playback, _ = self._get_same_playback()
        session_key = self._session_key(
            request, user_agent, same_playback=same_playback
        )
        inflight = self._inflight_sessions.setdefault(pickcode, {})
        concurrent_other_session = any(
            key != session_key and count > 0 for key, count in inflight.items()
        )
        inflight[session_key] = inflight.get(session_key, 0) + 1
        try:
            return await self._do_redirect_registered(
                pickcode,
                request,
                client_ip,
                user_agent,
                session_key,
                concurrent_other_session,
            )
        finally:
            remaining = inflight.get(session_key, 0) - 1
            if remaining > 0:
                inflight[session_key] = remaining
            else:
                inflight.pop(session_key, None)
            if not inflight:
                self._inflight_sessions.pop(pickcode, None)

    async def _do_redirect_registered(
        self,
        pickcode: str,
        request: Request,
        client_ip: str,
        user_agent: str,
        session_key: str,
        concurrent_other_session: bool,
    ) -> Response:
        ckey = self._cache_key(pickcode, session_key)
        # 流代理换链/续传带 refresh=1：直链过期时不能继续复用缓存里的旧地址
        force_refresh = request.query_params.get("refresh") in ("1", "true", "yes")
        if force_refresh and await self._playback_log_allowed(
            "force_refresh", pickcode, client_ip
        ):
            logger.debug("【302跳转服务】强制刷新直链: pickcode=%s", pickcode)
        # 缓存击穿防护：同一 pickcode+UA 并发回源只执行一次，
        # 其余请求在锁内二次检查缓存后直接复用结果
        async with self._key_lock.acquire(ckey):
            async with self._cache.lock:
                cached = None if force_refresh else self._cache.get(ckey)
            if cached:
                if len(cached) == 3:
                    cached_url, cached_fname, cached_copy_ttl = cached
                else:
                    cached_url, cached_fname = cached
                    cached_copy_ttl = None
                if await self._playback_log_allowed(
                    "cache_hit_debug", pickcode, client_ip
                ):
                    logger.debug(
                        "【302跳转服务】缓存命中: pickcode=%s file_name=%s ip=%s",
                        pickcode, cached_fname, client_ip,
                    )
                if media_diag_enabled():
                    if await self._playback_log_allowed(
                        "cache_hit_diag", pickcode, client_ip
                    ):
                        logger.info(
                            "【302跳转服务】签发诊断: 缓存命中 pickcode=%s url=%s ua=%s",
                            pickcode, describe_media_url(cached_url), user_agent[:60],
                        )
                return self._build_302(
                    cached_url,
                    pickcode,
                    cached_fname,
                    copy_cache_ttl=cached_copy_ttl,
                )

            post_pickcode = pickcode
            copy_cache_ttl: Optional[float] = None
            same_playback, copy_dir = self._get_same_playback()
            if same_playback:
                async with self._cache.lock:
                    other_sessions = self._cache.count_prefix(f"{pickcode}:")
                if concurrent_other_session or other_sessions > 0:
                    copied = await self._create_copy(pickcode, copy_dir)
                    if copied:
                        post_pickcode = copied
                        copy_cache_ttl = self._copy_cache_ttl()
                        logger.info(
                            "【302跳转服务】多端播放创建副本: pickcode=%s copy=%s ip=%s",
                            pickcode, copied, client_ip,
                        )
                    else:
                        logger.warning(
                            "【302跳转服务】多端播放复制失败，回退原文件: pickcode=%s",
                            pickcode,
                        )

            try:
                result = await asyncio.to_thread(
                    self._client.get_download_url_with_ua, post_pickcode, user_agent
                )
            finally:
                if post_pickcode != pickcode:
                    self._schedule_copy_cleanup(post_pickcode)
            if not result:
                logger.error(
                    "【302跳转服务】获取 115 下载地址失败: pickcode=%s ip=%s ua=%s refresh=%s",
                    pickcode, client_ip, user_agent[:60], force_refresh,
                )
                return JSONResponse(
                    status_code=502,
                    content={"code": -1, "msg": "Failed to resolve download URL", "data": None},
                )

            download_url, file_name, expires_time = result
            # expires_time 已预留 300 秒过期余量；缓存时间不超过剩余有效期，
            # 也不超过默认上限，避免把即将/已经过期的 URL 继续分发给客户端
            # expires_time 无效（如直链缺少 t 参数时 SDK 回退为 -300）时按默认 TTL 缓存，
            # 否则会算出巨大负值导致每次播放都回源 115，容易撞限频
            remaining = (
                expires_time - int(time())
                if expires_time and expires_time > 0
                else CACHE_TTL_DEFAULT
            )
            ttl = min(CACHE_TTL_DEFAULT, remaining)
            if copy_cache_ttl is not None:
                ttl = min(ttl, copy_cache_ttl)
            if ttl > 0:
                async with self._cache.lock:
                    self._cache.put(
                        ckey,
                        (download_url, file_name, copy_cache_ttl),
                        ttl=ttl,
                    )
            else:
                logger.warning(
                    "【302跳转服务】下载地址剩余有效期过短（可能已过期），仍按原样返回且不缓存: "
                    "pickcode=%s expires_in=%ss",
                    pickcode, remaining,
                )
            if await self._playback_log_allowed(
                "fetch_success", pickcode, client_ip
            ):
                logger.debug(
                    "【302跳转服务】获取 115 下载地址成功: pickcode=%s file_name=%s ttl=%ss ip=%s",
                    pickcode, file_name, ttl, client_ip,
                )
            if media_diag_enabled():
                if await self._playback_log_allowed(
                    "new_issue_diag", pickcode, client_ip
                ):
                    logger.info(
                        "【302跳转服务】签发诊断: 新签发 pickcode=%s url=%s ttl=%ss ua=%s refresh=%s",
                        pickcode, describe_media_url(download_url), ttl,
                        user_agent[:60], force_refresh,
                    )
            return self._build_302(
                download_url,
                pickcode,
                file_name,
                copy_cache_ttl=copy_cache_ttl,
            )

    def _build_302(
        self,
        url: str,
        pickcode: str,
        file_name: str = "",
        copy_cache_ttl: Optional[float] = None,
    ) -> Response:
        if not file_name:
            file_name = pickcode
        file_name = file_name.replace('"', "").replace("\r", "").replace("\n", "")
        try:
            file_name.encode("ascii")
            content_disposition = f'attachment; filename="{file_name}"'
        except UnicodeEncodeError:
            encoded_filename = quote(file_name, safe="")
            content_disposition = f"attachment; filename*=UTF-8''{encoded_filename}"
        headers = {
            "Location": url,
            "Content-Disposition": content_disposition,
        }
        if copy_cache_ttl is not None:
            headers["X-STRM-Copy-Cache-TTL"] = str(copy_cache_ttl)
        return Response(
            status_code=302,
            headers=headers,
            media_type="application/json; charset=utf-8",
            content=json_dumps({"status": "redirecting", "url": url}),
        )


    def _extract_pickcode_from_path(self, path: str, request: Request) -> Optional[str]:
        pickcode = request.query_params.get("pickcode")
        if pickcode:
            return pickcode
        path = path.lstrip("/").split("/")[-1]
        if path and len(path) == 17 and path.isalnum():
            return path
        return None
