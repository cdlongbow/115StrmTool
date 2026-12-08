# 115网盘STRM生成、签到与Emby 302反代工具

115 网盘 STRM 生成 + 签到 + Emby 反向代理 Windows 桌面工具。让 Emby 直接播放 115 网盘中的视频，无需中转下载。

基于 [DDSRem-Dev/MoviePilot-Plugins](https://github.com/DDSRem-Dev/MoviePilot-Plugins) 的 115 网盘 STRM 助手和 Emby 302 反向代理移植为独立 Windows 桌面工具。

## 功能

- **STRM 文件生成**：全量同步扫描 115 网盘目录，增量同步对比 SHA1 仅处理差异（首次自动降级全量），支持实时进度条显示，可随时取消
- **快速整树扫描**：全量/增量扫描使用 115 递归整树接口一次获取整棵子树，万级文件库的扫描请求数降为个位数；接口不可用时自动回退逐目录遍历（默认开启，可在 P115 配置关闭）
- **Rust 加速（可选）**：P115 同步选项可开启 `full_strm_sync 0.1.6` 媒体分类加速；STRM 写盘、附属下载与数据库一致性仍由内置流程负责，模块缺失或处理失败时自动回退纯 Python（默认关闭）
- **目录节点缓存清理**：P115 配置页可一键清空 SDK 进程内的 115 目录节点缓存，网盘目录改名或移动后仍按旧节点解析时用它刷新，后续访问自动重建、无需重启
- **配置快照与导出**：配置每次写盘自动生成滚动快照（保留最近 10 份），面板可一键导出当前配置文件（Cookie 保持加密形态，导出的文件自动剔除明文管理令牌）
- **WebDAV 配置备份**：面板一键将配置与签到状态打包上传到 WebDAV 远端（解密密钥 `config.key`、本地快照与明文管理令牌不随包上传，换机恢复需单独提供密钥，旧档案仍可恢复），自动完整性自检、按保留份数滚动清理、下载与一键恢复（恢复前严格校验配置和密钥，失败自动回滚，成功后服务自动重建）
- **接口鉴权**：管理界面与全部接口需要访问令牌，托盘打开自动注入；令牌为空时仅允许本机回环访问，校验使用恒定时间比较；自动接口文档（`/docs`、`/openapi.json`）默认关闭，启动日志与导出文件均不含完整令牌；不可恢复操作（重置同步数据需两步确认、清空记录/日志需确认弹窗）
- **Emby 反向代理**：代理 Emby 请求，拦截 PlaybackInfo 强制 DirectPlay；播放模式三选一——关闭（默认，回退 Emby 原响应）/ 302 直链（客户端直连 115 CDN，零中转带宽）/ 流代理（局域网，工具取流转发，暂停续播与拖动进度条不受直链时效影响）
- **多端播放**：按“设备会话 + UA”识别并发，同 UA 的不同设备也会自动复制网盘副本换取独立播放地址，规避 115 单文件并发下载限制；副本至少保留 30 秒再清理（默认关闭，可在 P115 配置页开启）
- **同步后清理残留**：全量/增量同步后自动删除目标目录中已不存在的 STRM 文件，以及可明确归属到该媒体的 NFO、剧照和字幕；共享图片、节目或剧集 NFO 等无法明确归属的文件会保留。整根扫描为空时需连续两次成功空扫描才执行清理（默认关闭，可在 UI 开启；关闭时增量只提示不删除）
- **115 每日签到**：在指定时间段内随机时刻自动签到，支持手动签到，获取连续签到积分
- **外部播放器注入**：支持 PotPlayer、VLC、IINA、Infuse 等 14 款播放器一键调用
- **扫码登录**：支持支付宝小程序/微信小程序扫码，本地生成二维码，Cookie 自动填入（优先选小程序端，网页端易触发 115 的"IP 登录异常"限制）
- **播放诊断日志（默认关闭）**：管理面板「Emby 配置」页一键开关，保存后立即生效、无需重启；记录直链签发、上游拒绝原因、发往 CDN 的请求头名列表与 302 下发信息，直链签名参数与请求头的值不落盘；高频播放日志按 30 秒固定窗口去重，错误与关键终态日志完整保留
- **记录管理**：支持一键清空同步日志，STRM 文件列表支持隐藏，不删除数据库记录和磁盘文件
- **开机自启**：后台托盘运行，Windows 注册表自启
- **系统托盘**：启动后自动隐藏到右下角托盘图标，右键菜单支持全量同步、增量同步、立即签到、打开日志目录

## 架构

```
Emby 客户端 → 反向代理 (:8097) → Emby 服务器 (:8096)
                            ↘ 115 CDN（302 重定向，客户端直连）
```

开启 302 直链后，代理返回 302 跳转让客户端直连 115 CDN，媒体流量不经过代理服务器；关闭时媒体请求回退到通用反向代理，由 Emby 按原响应处理；流代理模式下则由工具取流转发，可在上游断链时换链续传。跨域问题通过注入 crossOrigin 拦截脚本解决。三种模式的链路差异、续传机制与诊断字段见[播放模式与诊断](.monkeycode/docs/专有概念/播放模式与诊断.md)。

详见 [架构文档](.monkeycode/docs/ARCHITECTURE.md)。

## 使用

直接运行 `115网盘STRM生成与302工具.exe`，启动后自动隐藏到系统托盘。

托盘右键菜单：
- **打开管理界面** — 默认浏览器打开管理页面
- **全量同步** — 立即执行 STRM 全量同步
- **增量同步** — 对比上次同步 SHA1，处理新增/变更文件；开启「同步后清理残留」时删除已不存在文件及其关联 NFO、剧照、字幕
- **立即签到** — 手动触发 115 每日签到
- **打开日志目录** — 用资源管理器打开日志文件夹
- **退出** — 停止所有服务并退出

管理界面默认 http://127.0.0.1:8100（默认仅本机访问，可在设置中改为局域网监听）

| 服务 | 端口 | 说明 |
|------|------|------|
| 管理 Web UI | 8100 | 配置、同步、签到、备份、日志（默认绑定 127.0.0.1） |
| Emby 反向代理 | 8097 | 客户端通过此端口访问 Emby |
| 302 跳转服务 | 3333 | STRM 文件中引用的跳转地址 |

## 开发

```bash
# 在仓库根目录校验 vendored wheel 的 SHA-256 与锁文件一致性
python scripts/install_local_wheels.py combined/wheels

# 安装带哈希锁定的运行时、测试与构建依赖
python -m pip install --require-hashes --find-links combined/wheels -r combined/requirements-dev.lock

# 安装带哈希锁定的 Rust 加速轮包
python -m pip install --require-hashes --find-links combined/wheels -r combined/requirements-rust.lock

cd combined
python main.py              # 控制台模式
python main.py --no-tray    # Windows 强制控制台模式（无系统托盘）
```

`combined/wheels/` 是发布构建使用的 53 个锁包快照（含平台专用 wheel，不能整目录直接安装）；`SHA256SUMS` 与哈希锁共同约束内容，发版流水线会先校验再按平台安装。

运行单元测试（628 个用例，需 Python 3.12+ 环境）：

```bash
cd combined
python -m pytest -q
```

## 打包

```bash
cd combined
python build_exe.py
```

生成 `dist/115网盘STRM生成与302工具.exe`。

GitHub Actions 自动构建：推送日期格式 tag（如 `20261003`；当日需要再次发布时加序号，如 `20261003-2`，改动追加到 CHANGELOG 同一日期节内）或手动触发 workflow_dispatch（输入版本号）。发版流水线开头会校验发布号与 CHANGELOG 顶部条目标题一致，不一致直接失败。构建流程先运行全部单元测试，测试通过后才打包 exe 并创建 Release。Release 说明自动取自 CHANGELOG.md 最顶部条目，发版前请先更新它。

## 技术栈

- Python 3.14 + FastAPI + Uvicorn + Pydantic
- httpx（异步 HTTP/2 客户端）
- HTML + JavaScript 单页 Web UI
- pystray + Pillow（系统托盘）
- Tkinter（原生 Windows 目录选择器）
- PyInstaller（单文件 exe，--noconsole）
- p115client 0.0.9.8 + p115cipher（115 网盘 SDK）
- full_strm_sync（可选 Rust 媒体分类加速，0.1.6 已适配；默认关闭，失败自动回退纯 Python）
- SQLite + JSON（文件清单、同步记录、签到状态）
- pytest（单元测试）
- GitHub Actions（CI/CD 发布）

## 详细文档

- [系统架构](.monkeycode/docs/ARCHITECTURE.md)
- [接口文档](.monkeycode/docs/INTERFACES.md)
- [开发者指南](.monkeycode/docs/DEVELOPER_GUIDE.md)
- [STRM 文件机制](.monkeycode/docs/专有概念/STRM文件.md)
- [302 跳转服务](.monkeycode/docs/专有概念/302跳转服务.md)
- [播放模式与诊断](.monkeycode/docs/专有概念/播放模式与诊断.md)
- [外部播放器注入](.monkeycode/docs/专有概念/外部播放器注入.md)
