# 播放日志 30 秒窗口去重

Feature Name: playback-log-dedup
Updated: 2026-12-08

## Description

为跳转服务与 Emby 代理分别引入实例级播放日志去重器。去重键由链路、事件类型、媒体标识和客户端 IP 组成，使用 30 秒固定窗口与 4096 条 LRU 容量。WARNING/ERROR 和关键终态日志继续完整输出。

流代理向跳转服务附加 `X-STRM-Client-IP`，跳转服务仅在接受来自回环连接的内部头时使用该地址，避免代理本机 IP 合并不同客户端。

## Architecture

```mermaid
flowchart TD
    A["播放事件发生"] --> B{"级别为 WARNING 或 ERROR"}
    B -->|是| C["直接输出日志"]
    B -->|否| D["构造链路+事件+媒体标识+客户端 IP 键"]
    D --> E{"30 秒窗口内已输出"}
    E -->|是| F["抑制重复日志"]
    E -->|否| G["输出日志并记录窗口"]
```

跳转服务与代理服务运行在不同事件循环，分别持有独立的 `PlaybackLogDeduper`，通过 `AsyncTtlCache` 的锁保证同一窗口内并发只放行一次。

## Components and Interfaces

### utils

- `PlaybackLogDeduper`
  - `__init__(ttl: float = 30.0, max_size: int = 4096)`
  - `async allow(key: str) -> bool`
  - `clear() -> None`

`allow()` 在同一个缓存锁内完成检查与写入，命中时不刷新 TTL，保证固定窗口语义。

### RedirectService

- 持有 `self._playback_log_deduper`
- `_playback_log_allowed(event, pickcode, client_ip) -> bool`
- 对签发诊断、缓存命中、强制刷新与取址成功等高频日志应用去重
- `_real_client_ip()` 优先接受回环连接上的 `X-STRM-Client-IP`

### proxy_app

- `app.state.playback_log_deduper` 在 lifespan 中创建，关闭时清空
- `_playback_log_allowed(request, event, identifier) -> bool`
- 对流代理重试、续传、302 直连下发与强制 DirectPlay 等高频 INFO 日志应用去重
- `_resolve_media_target()` 向跳转服务请求头加入 `X-STRM-Client-IP`
- CDN 请求头白名单保持不变

## Data Models

不新增数据库表或配置字段。去重状态仅存在于服务进程内，重启后重新计数。

## Correctness Properties

1. 同一键首次必输出
2. 同一键 30 秒内只输出一次
3. 持续触发时每个固定窗口仍可输出一次
4. 不同媒体、客户端或事件互不抑制
5. WARNING/ERROR 与关键终态日志完整保留
6. 代理内部客户端 IP 头只影响日志与缓存口径
7. CDN 请求头继续排除设备标识与客户端 IP 头
8. 去重缓存容量有界并按 LRU 淘汰

## Error Handling

- **缓存锁竞争**：异步等待，保证并发只放行一次
- **服务缺少去重器**：代理辅助函数回退为允许输出
- **客户端 IP 缺失**：使用空字符串，保持单会话降级
- **内部 IP 头来自非回环地址**：忽略该头，沿用现有 XFF/连接层口径
- **服务关闭**：清空缓存，释放引用

## Test Strategy

- 首次放行、窗口内抑制、窗口到期放行
- 固定窗口不因重复触发而延长
- 不同媒体、IP、事件键隔离
- 并发同一键只放行一次
- LRU 容量与清理
- 跳转服务缓存命中诊断按窗口去重
- 代理内部客户端 IP 头优先级与回环限制
- CDN 请求头白名单保持安全
- WARNING/ERROR 日志保留

## References

- 当前跳转日志：`combined/redirect_service.py:185-311`
- 当前代理日志：`combined/proxy_app.py:1056`、`:1357-1666`、`:2011-2033`
- 通用缓存：`combined/utils.py:17-99`
- 上游参考：115-station PR #7 播放日志窗口去重
