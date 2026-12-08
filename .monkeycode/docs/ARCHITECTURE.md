# 系统架构

## 概述

115网盘STRM生成与302工具是一个面向 Windows 桌面用户的媒体流代理工具，解决 Emby 媒体服务器播放 115 网盘中视频文件时的转码和跨域问题。用户通过 Emby Web UI 或客户端直接播放 115 网盘中的影片，无需中转下载。

系统将 115 网盘的目录结构映射为本地 Emby 媒体库路径，生成 STRM 占位文件，播放时可选 302 重定向让客户端直连 115 CDN 下载媒体流（默认关闭，回退由 Emby 按原响应处理）。同时提供了管理 Web UI、二维码登录、外部播放器注入等配套能力。

## 技术栈

**语言与运行时**
- Python 3.12+（CI/发版构建与 exe 内嵌运行时为 3.14）
- PyInstaller（单文件 exe 分发）

**框架**
- FastAPI / Starlette — REST API 与反向代理
- Uvicorn — ASGI 服务器
- httpx — 异步 HTTP 客户端（HTTP/2 支持）
- websockets — WebSocket 双向代理

**数据存储**
- SQLite — STRM 文件清单、同步历史
- JSON — 配置文件

**外部依赖（Wheels）**
- p115client — 115 网盘 SDK
- p115cipher — RSA 加密/解密与 115 加解密
- p115pickcode — pickcode 工具
- full_strm_sync — 可选 Rust 媒体分类加速（0.1.6 已适配；Python 负责 STRM 写盘、附属下载与数据库写入，默认关闭，失败自动回退纯 Python）

**可选 Windows 集成**
- pystray — 系统托盘
- Pillow — 托盘图标与二维码渲染
- winreg（标准库）— Windows 注册表（开机自启）

**基础设施**
- Windows 桌面（单机部署）
- GitHub Actions — CI/CD 构建与发布

## 项目结构

```
MoviePilot-Windows/
├── combined/                   # 主应用包
│   ├── main.py                 # 应用入口点与服务编排
│   ├── proxy_app.py            # Emby 反向代理核心
│   ├── redirect_service.py     # 115 CDN URL 跳转服务
│   ├── strm_generator.py       # STRM 文件生成器
│   ├── p115_client_wrapper.py  # 115 网盘 API 客户端封装
│   ├── api_routes.py           # P115 REST API 端点
│   ├── admin_api.py            # 管理面板 REST API
│   ├── external_players.py     # 外部播放器注入系统
│   ├── config_manager.py       # JSON 配置管理
│   ├── database.py             # SQLite 持久化层
│   ├── windows_tray.py         # Windows 系统托盘与原生窗口
│   ├── checkin_scheduler.py    # 115 每日签到调度
│   ├── webdav_backup.py        # 配置 WebDAV 远端备份与恢复
│   ├── fast_scan.py            # 快速整树扫描（递归整树端点 + 逐目录回退）
│   ├── app_metadata.py         # 应用版本号（CI 注入 _build_version，本地回退 dev）
│   ├── exceptions.py           # 统一业务异常定义
│   ├── logger.py               # 日志设置
│   ├── utils.py                # 缓存/锁/限频 + 直链与请求头脱敏摘要
│   ├── build_exe.py            # PyInstaller 构建脚本
│   ├── web/
│   │   └── index.html          # 管理控制面板 SPA
│   ├── requirements.txt        # 依赖清单
│   ├── conftest.py             # 测试共享替身定义
│   └── wheels/                 # 53 个锁包 Wheels（含 cp312/cp314 Rust 轮包，按平台挑选）
├── .github/workflows/
│   └── release.yml             # CI/CD 构建与发布
└── .monkeycode/docs/           # 项目文档
```

**入口点**
- `combined/main.py` — 应用启动入口
- `combined/build_exe.py` — PyInstaller 构建脚本

## 子系统

### 管理 API 服务器（端口 8100）
**目的**: 提供 Web 管理控制面板和 REST API
**位置**: `combined/api_routes.py` + `combined/admin_api.py`
**关键文件**: `main.py`（通过 `create_admin_app()` 组装路由）
**依赖**: `config_manager`, `p115_client_wrapper`, `strm_generator`, `database`
**安全**: 全局中间件校验 `X-Admin-Token`（恒定时间比较；令牌为空时仅回环放行；docs/openapi 关闭；日志与导出不含完整令牌）
**被依赖**: 用户浏览器访问管理 UI

### Emby 反向代理（端口 8097）
**目的**: 代理 Emby 请求、拦截 PlaybackInfo 强制 DirectPlay，可开启 302 重定向让客户端直连 115 CDN，或关闭后回退到通用反向代理转发 Emby 原响应
**位置**: `combined/proxy_app.py`
**关键文件**: `proxy_app.py`（最大模块）
**依赖**: `external_players`, `config_manager`, `redirect_service`
**被依赖**: Emby 客户端（浏览器/桌面）
**配置项**: `playback_mode` — 三态枚举：`disabled`（默认）媒体请求回退通用反向代理转发 Emby 原响应；`redirect` 为 302 直链模式（客户端直连 CDN）；`stream_proxy` 为局域网流代理模式（工具经 `_resolve_media_target` 解析 115 直链后由 `_proxy_stream` 取流回传播放端，直链过期自动换新链重试，仅响应私有网段来源）；旧 `redirect_mode` 布尔字段自动迁移

### 115 跳转服务（端口 3333）
**目的**: 为 STRM 文件中的 pickcode 解析 115 CDN 下载地址，支持 UA 绑定的加密下载 API（优先）和 SDK 下载（降级兜底）；开启多端播放后，并发播放同一文件时自动复制网盘副本换取独立播放地址
**位置**: `combined/redirect_service.py` + `p115_client_wrapper.py`
**关键文件**: `redirect_service.py`, `p115_client_wrapper.py`
**依赖**: `p115cipher`, `p115client`, `config_manager`
**被依赖**: `strm_generator`（写入 STRM 时使用此服务地址），`proxy_app`（播放时解析跳转）

### STRM 文件生成器
**目的**: 遍历 115 网盘目录，为媒体文件生成 STRM 占位文件，并在清理开关开启时删除已确认消失的 STRM 与严格关联的 NFO、剧照、字幕
**位置**: `combined/strm_generator.py`
**依赖**: `p115_client_wrapper`, `fast_scan`, `database`, `config_manager`
**被依赖**: 管理 API（用户触发同步）

### 签到调度
**目的**: 在配置的时间段内随机时刻执行 115 每日签到，支持手动触发
**位置**: `combined/checkin_scheduler.py`
**依赖**: `p115_client_wrapper`, `config_manager`
**被依赖**: 管理 API、系统托盘

### WebDAV 配置备份
**目的**: 将 `config.json` 与签到状态打包（含完整性自检）上传 WebDAV 远端，解密密钥 `config.key` 与本地快照不随包上传（旧档案仍可恢复），支持列表/下载/恢复；恢复前保留当前快照、失败自动回滚，成功后由路由层触发服务重建
**位置**: `combined/webdav_backup.py`
**依赖**: `config_manager`, `exceptions`, httpx（WebDAV PROPFIND/PUT/GET/DELETE）
**被依赖**: 管理面板 API（`/admin/api/backup/*` 端点组）

### 持久化层
**目的**: 存储 STRM 清单、同步历史
**位置**: `combined/database.py` + `combined/config_manager.py`
**关键文件**: `database.py`（SQLite，`PRAGMA user_version` 版本号增量迁移）, `config_manager.py`（JSON 配置，写盘后自动滚动快照到 `config_backups/`，保留 10 份）

## 图表

### 系统架构

```mermaid
flowchart LR
    subgraph User
        Browser[Emby Web UI]
        Desktop[Emby Desktop 客户端]
    end

    subgraph "Target Machine (192.168.2.100)"
        Emby[Emby Server :8096]
        Tool["115STRM Tool"]
        subgraph Tool["115STRM Tool (Ports 8097/8100/3333)"]
            AdminAPI[管理 API :8100]
            Proxy[Emby 反向代理 :8097]
            Redirect[跳转服务 :3333]
            StrmGen[STRM 生成器]
            DB[(SQLite)]
        end
    end

    subgraph Cloud
        P115["115 网盘 API"]
        CDN["115 CDN"]
        WebDAV["WebDAV 备份服务器"]
    end

    Browser --> Proxy
    Desktop --> Proxy
    Proxy --> Emby
    Proxy --> CDN
    Redirect --> P115
    Redirect --> CDN
    AdminAPI --> StrmGen
    AdminAPI -->|"配置备份/恢复"| WebDAV
    StrmGen --> Redirect
    StrmGen --> DB
```

### 媒体播放请求流程

```mermaid
sequenceDiagram
    participant Client as Emby 客户端
    participant Proxy as 反向代理 :8097
    participant EmbySrv as Emby 服务器 :8096
    participant CDN as 115 CDN

    Client->>Proxy: GET /videos/{id}/stream
    Proxy->>EmbySrv: POST /Items/{id}/PlaybackInfo
    EmbySrv-->>Proxy: MediaSources[].Path = STRM URL
    Proxy->>Proxy: 检测 STRM / 多级缓存查询
    alt playback_mode = redirect
        Proxy->>Proxy: 手动解析 Location 头（不请求 CDN）
        Proxy-->>Client: 302 Location: CDN URL
        Client-->>CDN: GET CDN URL（带 Range/UA）
        CDN-->>Client: 媒体数据
    else playback_mode = stream_proxy
        Proxy->>CDN: GET 直链（带 Range/UA）
        CDN-->>Proxy: 媒体数据
        Proxy-->>Client: 流式回传（断链时换链续传）
    else playback_mode = disabled
        Proxy->>EmbySrv: 回退通用反向代理转发
        EmbySrv-->>Client: 按原响应返回
    end
```

### STRM 生成流程

```mermaid
sequenceDiagram
    participant User as 用户
    participant Admin as 管理 API :8100
    participant StrmGen as STRM 生成器
    participant P115 as 115 网盘 API
    participant DB as SQLite
    participant FS as 本地文件系统

    User->>Admin: POST /api/sync/start（路径映射）
    Admin->>StrmGen: full_sync(path_mappings)
    StrmGen->>P115: iter_files(..., with_path=True)（Android API, proapi.115.com）
    P115-->>StrmGen: 文件列表（含 pickcode）
    loop 每个媒体文件
        StrmGen->>FS: 写入 .strm 文件（含跳转 URL）
        StrmGen->>DB: 记录文件元数据
    end
    StrmGen-->>Admin: 同步完成
    Admin-->>User: 返回同步结果
```

## 设计决策

### 302 重定向 + crossOrigin 拦截
`_try_media_response` 解析 STRM URL 后，按 `playback_mode` 三态分发：`redirect` 返回 302 让客户端直连 115 CDN（媒体流量不经过工具），`stream_proxy` 由工具取流转发并支持断链续传，`disabled` 回退通用反向代理。Web 浏览器跟随跳转直接访问 CDN 可能触发 CORS 拦截，通过注入 `CROSS_ORIGIN_INTERCEPT_SCRIPT` 脚本覆盖 `HTMLMediaElement.prototype.crossOrigin` 为 null，并配合 `basehtmlplayer.js` 和 `plugin.js` 的 crossOrigin 赋值修补来消除跨域问题。

### 手动解析 Location 头（302 模式）
`_resolve_redirect` 使用 `follow_redirects=False` 发起 HEAD 请求，手动解析响应 `Location` 头获取 CDN URL，避免实际请求 CDN。这是为了防止 CDN 拒绝 HEAD 请求（405 Method Not Allowed）或返回方法绑定的签名 URL，导致客户端后续 GET Range 请求失败。解析结果带成功标志：失败时（超时、缺 Location）只缓存 5 秒，防止坏 URL 长期驻留缓存。

### UA 绑定的加密下载 API
115 CDN 的下载 URL 与请求时的 User-Agent 绑定。使用 `p115cipher` 加密 `pick_code`，通过 `proapi.115.com/android/2.0/ufile/download` 接口获取 URL，确保 URL 与客户端 UA 一致。

### 多端播放副本（same_playback）
115 对单个文件的并发下载有限制，多台设备同时播放同一文件时，后来者获取播放地址会失败。开启多端播放后，跳转服务以“设备会话 + UA”构造缓存与并发键，优先使用 `X-STRM-Session-Id`、`X-Emby-Device-Id`、`X-Device-ID`，缺少设备标识时回退客户端 IP；检测到其他会话时通过 `fs_copy`（405 时降级 `fs_copy_app`）把文件复制到网盘副本目录（默认 `/多端播放`，缺失时自动创建），用副本 pickcode 换取独立播放地址，取址结束后至少保留 30 秒再删除副本。复制失败或目录解析失败时静默回退原文件，保证播放可用优先。

### API 限速与异常收口
115 各 API 端点按 `DEFAULT_ENDPOINT_COOLDOWNS` 配置最小调用间隔，`utils.RateLimiter` 按固定间隔串行化同一端点的并发调用；客户端封装层的业务方法统一使用 `utils.capture_exceptions` 装饰器收口异常（记录日志并返回默认值），避免失败路径散落 try/except。Web API 返回 405（风控）时，目录创建/复制/删除等操作通过 `_call_with_405_fallback` 自动切换到对应的 App API。

### PlaybackInfo 强制 DirectPlay
Emby 默认可能对远程媒体源启用转码（HLS），导致 302 直链失效。代理拦截 `/Items/{item_id}/PlaybackInfo`，检测 STRM 媒体源后将 `SupportsTranscoding` 设为 false，强制 DirectPlay。同时替换 `MediaSources[].Path` 为 CDN 直链，兼容使用 `Path` 而非 `DirectStreamUrl` 播放的客户端（如王二小放牛娃）。

### JS 修补与 crossOrigin 拦截
代理注入两个脚本到 Emby Web UI：
1. `crossOrigin` 拦截器——覆盖 `HTMLMediaElement.prototype.crossOrigin` 为 null
2. 修补 `basehtmlplayer.js` 和 `plugin.js`——移除 crossOrigin 赋值语句

### 流代理断点续传
半身后断后在同一响应内按已交付绝对字节偏移换链补传。为避免长时间播放后各级缓存过期导致「找不到源地址」，首次解析时把 STRM 源地址记在 `request.state.strm_source_url`，并把 STRM 源缓存延长到 6 小时；换链时给跳转地址加 `refresh=1`，强制 302 服务跳过旧直链缓存重新签发。

### 诊断日志与脱敏
**默认关闭**：管理面板「Emby 配置」页的「播放诊断日志」开关可即时开启/关闭，无需重启；状态存于 `config.json` 的 `media_diag`，由 `utils.media_diag_enabled()` 每次读取进程内配置单例（管理面板 / Emby 代理 / 302 服务同进程共享）。环境变量 `STRM_MEDIA_DIAG` 保留为紧急覆盖。

`utils.describe_media_url()` / `utils.describe_headers()` 保证直链签名参数与请求头的值不落盘；日志覆盖签发、302 下发、上游拒绝与外发请求头名列表，字段含义与排查顺序见 `.monkeycode/docs/专有概念/播放模式与诊断.md`。

### 鉴权失败关闭
管理令牌缺失或配置损坏回落默认值时，不允许局域网请求绕过鉴权：空令牌仅放行本机回环，其余一律 401；同时关闭无需令牌即可访问的自动接口文档，避免接口结构与令牌从日志/导出文件外泄。