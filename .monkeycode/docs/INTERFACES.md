# 接口文档

## 管理 API

基础路径：`http://<admin_host>:8100/api`

### 鉴权

所有 `/api/*` 与 `/admin/api/*` 请求需携带 `X-Admin-Token`，与 `config.json` 的 `admin_token` 一致（恒定时间比较），否则返回 401。令牌为空时仅允许来自 `127.0.0.1` / `::1` 的请求，其余一律 401。自动接口文档 `/docs`、`/redoc`、`/openapi.json` 默认关闭；管理页面 SPA 与静态资源不走该中间件。

### 健康检查

```
GET /health/live
GET /health/ready
```

两个端点无需管理令牌，返回固定字段且不包含配置、路径、账号或外部服务地址。`/health/live` 表示进程可响应，始终返回 200；`/health/ready` 在管理应用完成初始化后返回 200，未就绪时返回 503。健康检查不会访问 115、Emby 或 WebDAV。

### 服务状态

```
GET /api/status
```

返回 115 客户端就绪状态与本地统计。默认不请求 115 用户/存储远程接口，`user_info`、`storage` 固定为 `null`；需要查看用户信息或网盘容量时传 `include_remote=1`，远程结果进程内缓存 30 秒。

**响应示例**：

```json
{
  "client_ready": true,
  "stats": {"total_files": 123},
  "user_info": null,
  "storage": null,
  "config": {"p115": {"cookie": ""}}
}
```

### 选择本地目录

```
GET /api/select-directory
```

弹出系统原生目录选择对话框（Tkinter，独立线程运行并带超时保护），返回所选路径。用于 Web UI 中选择 STRM 输出目录。

**响应示例**：

```json
{"path": "D:/strm/media"}
```

### 浏览 115 目录

```
GET /api/browse?pid=<directory_id>
```

返回指定目录下的子目录列表，供 Web UI 树形选择器使用。

### STRM 同步

路径映射取自当前配置中的 `p115.paths`，请求无需传 body。

```
POST /api/sync/start
```

启动全量 STRM 同步。遍历 115 目录，为媒体文件生成 .strm 文件。返回 `{"status": "started", "message": "同步任务已启动"}`；已有任务在跑时返回 `{"status": "error", "message": "同步正在进行中"}`。

```
POST /api/sync/incremental
```

启动增量同步。对比上次同步 SHA1，处理新增/变更文件；开启「同步后清理残留」时才删除网盘已不存在文件对应的本地 STRM，以及可明确归属到该媒体的 NFO、剧照和字幕。共享图片、节目或剧集 NFO 等无法明确归属的文件会保留。网盘内被移动或重命名的文件会自动迁移本地 STRM，目录级改名时连同字幕、NFO、剧照等侧车文件整体搬移并清理空目录。返回值与全量同步相同。

```
POST /api/sync/reset-baseline
```

清空 STRM 清单和同步历史，下次增量从零开始。返回 `{"success": true}`。

```
POST /api/sync/cancel
```

取消正在进行的同步任务。返回 `{"status": "cancelled"}`。

```
GET /api/sync/progress
```

轮询同步进度。返回：

```json
{
  "running": true,
  "progress": 0.65,
  "current": 650,
  "total": 1000,
  "phase": "idle|scanning|processing|completed|error|cancelled|cancelling"
}
```

```
GET /api/sync/history
```

返回同步历史记录列表。

```
POST /api/sync/history/clear
```

清空同步历史记录。返回 `{"success": true}`。

### STRM 文件列表

```
GET /api/strm/list?page=1&page_size=50
GET /api/strm/count
```

分页查询已生成的 STRM 文件清单及总数。

### 二维码登录

```
GET /api/qrcode
```

获取 115 二维码登录图像（HTML img 可直接显示）。

```
POST /api/qrcode/check
Content-Type: application/json

{"payload": "..."}
```

轮询二维码扫描状态。返回 `{"status": "waiting|scanned|expired|success", "data": {...}}`。

### 签到

```
GET /api/checkin/status
```

返回今日签到状态、下次计划时刻和最近一次结果。

```
POST /api/checkin/run
```

立即执行一次签到。返回 `{"status": "ok"|"error", "message": "..."}`。

```
POST /api/checkin/config
Content-Type: application/json

{"enabled": true, "time_range": "06:00-09:00"}
```

保存签到开关和时间段。返回 `{"status": "ok", "message": "签到配置已保存"}`。

## 管理面板 API

基础路径：`http://<admin_host>:8100/admin/api`

### 配置

```
GET /admin/api/config
POST /admin/api/config
Content-Type: application/json

{
  "admin_host": "127.0.0.1",
  "admin_port": 8100,
  "media_diag": false,
  "emby": {...},
  "p115": {...}
}
```

读写全局配置。`GET` 返回的配置中 `p115.cookie` 以掩码 `********` 显示；`POST` 时回传掩码值表示保持原 Cookie，传空串表示清除，传新值表示更换（更换后自动重建 115 客户端）。`p115.fast_scan`（默认 true）控制同步扫描是否使用递归整树快速模式，不可用时自动逐根降级回逐目录遍历。`media_diag`（默认 false）为播放诊断日志开关，`POST` 传入该布尔值即写入配置并立即生效、无需重启；未传该字段时保持原值。

```
GET /admin/api/config/export
```

导出当前配置（attachment 下载，文件名含时间戳）。Cookie 保持文件中的加密形态而非明文，`admin_token` 字段会被剔除；每次配置写盘另有自动滚动快照（程序目录 `config_backups/`，保留 10 份、一小时内去重）。

### Emby 配置

```
GET /admin/api/emby/config
POST /admin/api/emby/config
Content-Type: application/json

{
  "enabled": true,
  "emby_host": "http://192.168.2.100:8096",
  "proxy_host": "0.0.0.0",
  "proxy_port": 8097,
  "pin_rules": "",
  "playback_mode": "disabled",
  "external_player_url": false,
  "external_player_list": []
}
```

- `playback_mode`: 播放模式三态枚举。`disabled`（默认）回退通用反向代理转发 Emby 原响应；`redirect` 为 302 直链模式（客户端直连 CDN）；`stream_proxy` 为局域网流代理模式（工具向 115 取流转发给播放端，仅响应私有网段来源，115 地址不暴露给播放端）
- 旧配置兼容：历史 JSON/请求体中的 `redirect_mode` 布尔字段自动迁移（`true`→`redirect`，`false`→`disabled`）；更改 `playback_mode` 后 Emby 代理自动重建生效

```
POST /admin/api/emby/restart
```

重启 Emby 代理服务。

### 状态与日志

```
GET /admin/api/status
```

返回组合状态（Emby + P115 是否运行中）。

```
GET /admin/api/p115/status
```

返回 115 客户端就绪状态、本地统计与本地缓存的 p115 服务运行状态。默认不请求 115 用户/存储远程接口，`user_info`、`storage` 固定为 `null`；传 `include_remote=1` 时请求并返回用户/存储信息，远程结果复用 30 秒进程内缓存。

```
POST /admin/api/p115/cache/clear
```

清空 p115client 进程内共享的 115 目录节点缓存（`ID_TO_DIRNODE_CACHE`），逐账号桶原地清空，运行中任务持有的缓存引用同步失效，后续访问时自动重建，无需重启程序。适用于网盘目录改名或移动后仍按旧节点解析导致 STRM 路径异常的场合。

返回 `{"status": "ok", "message": "已清理 N 个账号共 M 条目录节点缓存", "buckets": N, "entries": M}`；缓存为空时 `message` 为「目录节点缓存已是空的」。`entries` 统计失败的桶按 0 计；有桶清理失败时返回 500 并在 `error` 中给出失败桶数；当前 p115client 缺少该符号时返回 400。

```
GET /admin/api/logs?lines=200
```

返回最近 N 行日志文本。

```
DELETE /admin/api/logs
```

清空主日志文件并删除轮转备份。返回 `{"status": "ok", "message": "日志已清空"}`。

### 开机自启

```
GET /admin/api/autostart
POST /admin/api/autostart
Content-Type: application/json

{"enabled": true}
```

读写 Windows 注册表开机自启项（`HKCU\Software\Microsoft\Windows\CurrentVersion\Run`）。

### 配置备份（WebDAV）

```
GET  /admin/api/backup/webdav/config
POST /admin/api/backup/webdav/config
Content-Type: application/json

{"enabled": true, "url": "...", "username": "...", "password": "...", "remote_subdir": "...", "keep_count": 10}

POST /admin/api/backup/webdav/test
GET  /admin/api/backup/status
POST /admin/api/backup/run
GET  /admin/api/backup/remote
GET  /admin/api/backup/remote/download?name=<档案名>
POST /admin/api/backup/restore
Content-Type: application/json

{"name": "115strmtool-backup-20261018-100000.zip"}
```

- 读写 WebDAV 备份配置，密码加密落盘、读写均脱敏；提交掩码值表示保留旧密码
- `test`：建目录→写探针→删探针→列表 四步连通性检查，返回 `{"ok", "message"}`
- `status`：返回 `{"enabled", "last"}`，`last` 为最近一次备份/恢复结果摘要
- `run`：打包 config.json + 签到状态（**不含** `config.key`、本地 `config_backups/` 快照与 `admin_token`）→ 自检 → 上传 → SHA-256 核对 → 按保留份数滚动清理；返回 `{ok, name, size, pruned}`，忙时 409
- `remote`：返回 `{"archives": [{name, size, modified}]}`；`download` 以附件流返回指定档案
- `restore`：档案名白名单、ZIP/摘要、配置 schema 与秘密字段可解密性校验通过后覆盖当前配置（保留前自动保存恢复前快照，失败自动回滚），成功后自动重建 p115/Emby 服务使配置即时生效；旧档案若含 `config.key`，仅在本机缺密钥时采用，否则保留本机密钥；恢复保留本机当前 `admin_token`

## 302 跳转服务

基础路径：`http://<redirect_host>:3333`

### 获取下载重定向

```
GET|POST /api/v1/plugin/P115StrmHelper/redirect_url?pickcode=<17位字母数字>[&refresh=1]
```

`refresh=1` 为流代理换链/续传专用：跳过缓存直接向 115 重新签发直链，并用新链覆盖缓存；普通请求仍走 `pickcode:UA` 缓存。

返回：

- **成功**: HTTP 302，`Location` 头指向 115 CDN 下载 URL
- **失败**: HTTP 502，JSON `{"code": -1, "msg": "Failed to resolve download URL"}`
- **参数错误**: HTTP 400，JSON `{"code": -1, "msg": "Missing or invalid pickcode"}`

### 兜底路由

```
GET /<pickcode>
```

从路径直接提取 pickcode，相同逻辑。

## STRM 文件格式

生成的 `.strm` 文件内容为一行 URL：

```
http://<redirect_host>:3333/api/v1/plugin/P115StrmHelper/redirect_url?pickcode=<17位字母数字>
```

Emby 扫描到 `.strm` 文件后，读取此 URL 作为媒体源的 Path。

## 外部播放器

### 支持的播放器

| 标识符 | 名称 | 平台 |
|---------|------|------|
| PotPlayer | PotPlayer | Windows |
| VLC | VLC | 全平台 |
| IINA | IINA | macOS |
| Infuse | Infuse | iOS/tvOS |
| MPV | MPV | 全平台 |
| nPlayer | nPlayer | iOS |
| OmniPlayer | OmniPlayer | macOS |
| FigPlayer | Fig Player | iOS |
| SenPlayer | SenPlayer | iOS |
| Fileball | Fileball | iOS |
| StellarPlayer | StellarPlayer | Windows |
| MX Player | MX Player | Android |
| MX Player Pro | MX Player Pro | Android |
| 弹弹Play | 弹弹Play | Android |

### 注入方式

代理拦截 `/Users/{user_id}/Items/{item_id}` 响应，在响应顶层 `ExternalUrls` 数组中注入外部播放器条目。每个 MediaSource 为每个播放器生成一个 `{Name, Url, Description}` 条目，多版本影片会显示多个带版本名的按钮；URL 统一经 `/redirect2external?link=<base64>` 中转后 302 到自定义协议地址（如 `potplayer://...`、`vlc://...`）。

## 配置结构

```json
{
  "admin_host": "127.0.0.1",
  "admin_port": 8100,
  "emby": {
    "enabled": false,
    "emby_host": "http://192.168.2.100:8096",
    "proxy_host": "0.0.0.0",
    "proxy_port": 8097,
    "pin_rules": "",
    "external_player_url": false,
    "external_player_list": [],
    "playback_mode": "disabled"
  },
  "p115": {
    "enabled": false,
    "cookie": "",
    "redirect_host": "0.0.0.0",
    "redirect_port": 3333,
    "strm_url_prefix": "http://192.168.2.100:3333",
    "rmt_mediaext": "mp4,mkv,ts,iso,rmvb,avi,mov,mpeg,mpg,wmv,3gp,asf,m4v,flv,m2ts,tp,f4v,webm",
    "download_mediaext": "srt,ssa,ass,sup,pgs,sub,idx",
    "auto_download_mediainfo": false,
    "overwrite_mode": "never",
    "cleanup_deleted_strm": false,
    "use_rust": false,
    "same_playback": false,
    "same_playback_dir": "/多端播放",
    "paths": []
  },
  "checkin": {
    "enabled": false,
    "time_range": "06:00-09:00"
  }
}
```

`use_rust` 控制可选的 `full_strm_sync 0.1.6` 媒体分类加速，默认 `false`。开启后 Rust 返回分类结果，STRM 写盘、附属下载、数据库写入、清理与改名迁移仍由内置 Python 流程完成；模块缺失、初始化失败或批处理异常时自动回退纯 Python。
