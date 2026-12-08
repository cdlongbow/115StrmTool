# proxy_app

Emby 反向代理核心模块。代理所有 Emby 客户端请求，拦截 PlaybackInfo 强制 DirectPlay，按三态播放模式分发（`disabled` / `redirect` / `stream_proxy`）；流代理模式下由工具取流转发，并在半身后断时换链续传。注入 crossOrigin 拦截脚本、外部播放器按钮与播放诊断日志。

## 结构

```
proxy_app.py（最大模块）
├── create_app()             # FastAPI 应用工厂
├── 路由处理程序
│   ├── _handle_media()              # 媒体路由：/videos/, /audio/, /items/download
│   ├── _playback_info_strm_direct_play()  # PlaybackInfo 拦截
│   ├── _system_info_handler()       # System/Info 端口重写
│   ├── _patch_basehtmlplayer_js()   # JS crossOrigin 修补
│   ├── _patch_plugin_js()           # plugin.js crossOrigin 修补
│   ├── _items_external_player_handler()  # 外部播放器注入
│   ├── _reverse_proxy()             # 通用反向代理
│   └── catch_all()                  # 兜底路由
├── 辅助方法
│   ├── _build_302_redirect()        # 构建 302 重定向到 CDN 直链
│   ├── _resolve_redirect()          # 重定向链解析（单跳跟随，返回 URL + 成功标志）
│   ├── _try_media_response()        # 媒体 URL 解析入口（三级缓存 → 302）
│   └── _build_forward_headers()     # 转发请求头构建
└── 常量
    ├── MEDIA_ROUTES                 # 媒体路由前缀列表
    ├── CACHE_KEY_HEADERS            # 缓存 key 白名单头
    └── HOP_BY_HOP_HEADERS           # 逐跳头排除列表
```

## 关键路径

### 媒体流处理

```
Client → /videos/{id}/stream
  ↓
_handle_media()
  ├─ disabled      → _reverse_proxy()                  # 通用转发 Emby 原响应
  ├─ redirect      → _try_media_response()            # 解析直链 → 302 让客户端直连 CDN
  └─ stream_proxy  → _is_private_source() 网段门禁
                     → _resolve_media_target()
                     → _proxy_stream()                # 工具取流 + 半身后断续传
```

### PlaybackInfo 拦截

```
Client → POST /Items/{id}/PlaybackInfo
  ↓
_playback_info_strm_direct_play()
  1. 代理请求到 Emby 服务器
  2. 检测 MediaSources 是否为 STRM（IsRemote=true, Protocol=Http）
  3. 强制 DirectPlay：SupportsTranscoding=false
  4. 构建 DirectStreamUrl 相对路径
  5. 替换 MediaSources[].Path 为 CDN 直链（兼容使用 Path 播放的客户端）
  6. 缓存 STRM 源 URL 供后续媒体请求使用
  7. 返回修改后的 PlaybackInfo
```

## 播放模式与回退

通过 `emby.playback_mode` 三态配置分发（旧 `redirect_mode` 布尔字段自动迁移，默认 `disabled`）：

- **`redirect`**：`_try_media_response` 解析直链后返回 302，客户端直连 115 CDN，媒体流量不经过工具。
- **`disabled`**：媒体路由回退 `_reverse_proxy` 通用转发，由 Emby 按原响应处理。
- **`stream_proxy`**：先过 `_is_private_source()` 网段门禁（只认连接层 IP），再由 `_proxy_stream()` 向 CDN 取流转发；仅内网来源可用。

三种模式的链路差异见 `.monkeycode/docs/专有概念/播放模式与诊断.md`。

## 手动解析 Location 头

`_resolve_redirect()` 使用 `follow_redirects=False` 发起 HEAD 请求，手动解析响应头中的 `Location` 字段获取 CDN URL，不实际请求 CDN。这避免了 CDN 拒绝 HEAD 请求（405 Method Not Allowed）或返回方法绑定的签名 URL 导致客户端后续 GET Range 请求失败的问题。

返回值为 `(最终 URL, 是否成功解析)` 元组：

- 解析成功 → 缓存按正常 TTL（90s）写入
- 解析失败（超时、缺 Location 头等）→ 返回原始 URL 并标记失败，仅缓存 5 秒，避免坏结果长期驻留导致后续请求反复 302 到失效地址

## JS 修补

### crossOrigin 拦截脚本

注入到所有 Emby HTML 页面的 `<head>` 中：

- 将 `HTMLMediaElement.prototype.crossOrigin` 的 getter 改为返回 null
- 用 MutationObserver 监听新增的 video/audio 元素，移除 crossorigin 属性

### basehtmlplayer.js 修补

将 `getCrossOriginValue` 的三元表达式替换为 null，阻止浏览器在媒体元素上设置 crossorigin="anonymous"。

### plugin.js 修补

移除 `elem.crossOrigin = value` 的赋值语句。

## 缓存系统

| 缓存 | 作用域 | TTL | 用途 |
|------|--------|-----|------|
| playback_url_cache | 全局 | 90s（解析失败 5s） | 缓存 `(url, resolved)` 元组，保留解析成功标志 |
| strm_source_cache | 全局 | 6h | STRM 源 URL 缓存（覆盖整次播放会话，供续传重新解析） |
| playback_user_cache | 全局 | 300s | 用户关联缓存 |
| playback_log_deduper | 全局 | 30s 固定窗口 | 播放日志去重，最多 4096 键，LRU 淘汰 |

`playback_url_cache` 的写入由 `playback_url_key_lock`（按 `item_id + MediaSourceId + 用户 + 请求头` 隔离的互斥锁）保护，同一媒体源并发播放时仅第一个请求执行 PlaybackInfo 回源与重定向链解析，其余请求复用缓存结果。缓存底层为 `AsyncTtlCache`（OrderedDict 实现的 TTL + LRU 淘汰）。

## WebSocket 代理

`_ws_proxy` 双向转发客户端与 Emby 后端的 WebSocket（`/embywebsocket`）。客户端→后端方向用 `receive()` 统一处理文本与二进制帧；两个转发任务用 `FIRST_COMPLETED` 等待，任一方向断开即取消另一方向并关闭连接，避免协程悬挂在已断开的对端。

## 断点续传与诊断

- 半身后断时 `stream()` 以已交付绝对字节 `seg_next` 为基准，换链后只接受 206 且 `Content-Range` 起点精确匹配的响应。
- 首次解析把 STRM 源地址记入 `request.state.strm_source_url`，续传时即使各级缓存过期也能重新解析；换链给跳转地址加 `refresh=1`，强制 302 服务重新签发。
- 诊断日志（默认关闭，管理面板「播放诊断日志」开关即时生效）覆盖签发、302 下发、上游拒绝（含响应体摘要）与外发请求头名列表；直链签名参数与请求头的值经 `utils.describe_media_url()` / `describe_headers()` 脱敏，不落盘。
- 流代理重试、续传、302 下发与强制 DirectPlay 等高频日志按“事件 + 媒体标识 + 客户端 IP”做 30 秒固定窗口去重；请求跳转服务时附加 `X-STRM-Session-Id` 与 `X-STRM-Client-IP`，CDN 请求头继续使用安全白名单。
- 已知观察项：高密度取流时上游可能返回 `403 / 115 pmt 3-2`，与请求密度强相关，当前按观察处理，详见[播放模式与诊断](../专有概念/播放模式与诊断.md)。

## 依赖

- **external_players** — 外部播放器注入
- **config_manager** — pin_rules 解析
- **utils** — `AsyncTtlCache`、`AsyncKeyLock`、`PlaybackLogDeduper`（缓存击穿与播放日志窗口去重）
- **logger** — 日志