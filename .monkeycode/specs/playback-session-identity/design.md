# 多端播放会话识别

Feature Name: playback-session-identity
Updated: 2026-12-08

## Description

将跳转服务的缓存键、并发键和多端副本触发条件从 UA 维度升级为“设备会话 + UA”维度。302 直链模式直接从请求头识别设备；流代理模式由代理生成 `X-STRM-Session-Id`，仅附加到跳转服务请求，不进入 CDN 请求头白名单。

副本清理窗口由 5 秒提升到 30 秒，降低第二端尚未开始拉流时副本已被删除的概率。

## Architecture

```mermaid
flowchart TD
    A["播放请求进入跳转服务"] --> B["读取 X-STRM-Session-Id 或设备 ID"]
    B --> C{"设备标识存在"}
    C -->|是| D["使用设备标识"]
    C -->|否| E["回退客户端 IP"]
    D --> F["组合 UA 生成会话键"]
    E --> F
    F --> G["会话级缓存与并发判断"]
    G --> H{"存在其他会话"}
    H -->|是| I["创建 115 副本"]
    H -->|否| J["复用或回源原文件"]
```

流代理模式在 `_resolve_media_target()` 中附加 `X-STRM-Session-Id`，该头只发给本地 302 跳转服务；CDN 取流继续使用 `MEDIA_UPSTREAM_REQUEST_HEADERS` 白名单。

## Components and Interfaces

### RedirectService

- `_session_key(request, user_agent) -> str`
  - 优先 `X-STRM-Session-Id`
  - 其次 `X-Emby-Device-Id`、`X-Device-ID`
  - 回退 `_real_client_ip()`
  - 与会话 UA 组合后哈希
- `_do_redirect()` 使用会话键维护 inflight 并发计数
- `_do_redirect_registered()` 使用会话键构造缓存键
- `COPY_CLEANUP_DELAY` 调整为 30 秒

### proxy_app

- `_playback_session_id(request) -> str`
  - 优先设备 ID，回退真实客户端 IP
  - 返回稳定摘要
- `_resolve_media_target()` 在跳转服务请求头中加入 `X-STRM-Session-Id`
- CDN 请求头白名单保持现有集合

### 管理面板

- 多端播放说明补充“同 UA 不同设备按设备会话识别”

## Data Models

不新增数据库表或配置字段，复用 `p115.same_playback` 与 `same_playback_dir`。

## Correctness Properties

1. 同一设备会话与 UA 复用缓存
2. 不同设备会话即使 UA 相同也独立回源
3. 流代理的设备会话头只到达跳转服务
4. CDN 请求头继续排除 Emby 凭据与设备标识
5. 副本至少保留 30 秒
6. 多端播放关闭时行为保持一致

## Error Handling

- **设备头缺失**：回退客户端 IP
- **IP 缺失**：使用固定 `unknown` 会话，保持单会话降级
- **复制失败**：沿用原文件回退
- **清理失败**：记录警告并释放调度引用

## Test Strategy

- 同 UA 同设备 ID 复用缓存
- 同 UA 不同设备 ID 创建副本
- 不同 UA 保持原有多端行为
- 同 UA 并发请求按会话识别
- 流代理生成并传递 `X-STRM-Session-Id`
- CDN 白名单不包含设备会话头
- 副本清理延迟不少于 30 秒
- 多端播放关闭时不复制

## References

- 当前缓存与并发：`combined/redirect_service.py:147-181`
- 当前副本触发：`combined/redirect_service.py:203-251`
- 当前代理请求头：`combined/proxy_app.py:85-126`、`combined/proxy_app.py:655-666`
- 上游问题：DDSRem #511
