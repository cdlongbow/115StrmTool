# 115网盘STRM生成与302工具 文档

本文档涵盖 115网盘STRM生成与302工具的架构、接口和开发指南。目标读者为开发者和高级用户。

**快速链接**: [架构](./ARCHITECTURE.md) | [接口](./INTERFACES.md) | [开发者指南](./DEVELOPER_GUIDE.md)

---

## 核心文档

### [架构](./ARCHITECTURE.md)
系统设计、技术栈、组件结构和数据流程。从这里开始了解工具如何运作。

### [接口](./INTERFACES.md)
REST API 端点、配置结构、STRM 文件格式和外部播放器列表。集成或使用此工具的参考。

### [开发者指南](./DEVELOPER_GUIDE.md)
环境搭建、开发工作流、编码规范和常见任务。贡献者必读。

---

## 模块

| 模块 | 描述 | 位置 |
|------|------|------|
| 应用入口与编排 | 服务启动/停止、生命周期管理 | `combined/main.py` |
| Emby 反向代理 | 三态播放模式、PlaybackInfo 拦截、流代理断点续传、诊断日志、JS 修补 | `combined/proxy_app.py` |
| 115 跳转服务 | pickcode 解析、UA 绑定下载、URL 缓存、`refresh=1` 强制重新签发 | `combined/redirect_service.py` |
| STRM 文件生成器 | 目录遍历、STRM 写入、附属元数据下载、残留清理 | `combined/strm_generator.py` |
| 快速整树扫描 | 递归整树端点一次取整棵子树、端点不可用自动回退 | `combined/fast_scan.py` |
| 版本号显示 | 发布号由 CI 按 tag 注入，概览页/启动日志/托盘悬停显示，本地回退 dev | `combined/app_metadata.py` |
| 115 客户端封装 | 加密下载 API、二维码登录、文件浏览 | `combined/p115_client_wrapper.py` |
| 管理 API | STRM 同步、二维码登录、签到 | `combined/api_routes.py` |
| 管理面板 API | 配置读写、服务控制、日志查看、目录节点缓存清理、WebDAV 远端备份恢复 | `combined/admin_api.py` |
| 配置管理 | JSON 配置读写、顶置规则解析、秘密字段加密、WebDAV 备份配置 | `combined/config_manager.py` |
| WebDAV 配置备份 | 配置打包自检（密钥不入档）、远端上传滚动清理、下载与恢复回滚 | `combined/webdav_backup.py` |
| 外部播放器注入 | 14 个播放器的协议 URL 构建与 UI 注入 | `combined/external_players.py` |
| 数据持久化 | SQLite 数据库、文件清单、同步历史 | `combined/database.py` |
| Windows 桌面集成 | 系统托盘 | `combined/windows_tray.py` |
| 签到调度 | 115 每日签到定时与手动触发 | `combined/checkin_scheduler.py` |
| 日志设置 | RotatingFileHandler + 控制台输出 | `combined/logger.py` |
| 通用工具 | 异步缓存/互斥锁/限频、直链与请求头脱敏摘要 | `combined/utils.py` |

---

## 核心概念

| 概念 | 描述 |
|------|------|
| [STRM 文件](./专有概念/STRM文件.md) | Emby 媒体库的占位文件，包含一行跳转 URL |
| [302 跳转服务](./专有概念/302跳转服务.md) | 将 pickcode 解析为 115 CDN 下载地址的服务 |
| [外部播放器注入](./专有概念/外部播放器注入.md) | 在 Emby Web UI 中添加外部播放器按钮的机制 |
| [播放模式与诊断](./专有概念/播放模式与诊断.md) | 三种播放模式的链路差异、续传机制、诊断日志字段与已知 403 观察项 |

---

> `.monkeycode/specs/` 为各特性实施时的设计快照，仅记录当时决策；现行实现以本目录文档与 `CHANGELOG.md` 为准。

## 入门指南

### 项目新人？

按此路径学习：
1. **[架构](./ARCHITECTURE.md)** — 了解全局
2. **[核心概念](#核心概念)** — 学习领域术语
3. **[开发者指南](./DEVELOPER_GUIDE.md)** — 搭建环境
4. **[接口](./INTERFACES.md)** — 探索公开 API

### 首次贡献？

1. **[开发者指南](./DEVELOPER_GUIDE.md)** — 搭建和工作流
2. **[常见任务](./DEVELOPER_GUIDE.md#常见任务)** — 分步指南

---

## 快速参考

```bash
# 开发运行
python combined/main.py --no-tray

# 运行单元测试（628 个用例）
cd combined && python -m pytest -q

# 排查播放问题：先在管理面板「Emby 配置」开启「播放诊断日志」（立即生效），再在 logs/combined.log 检索「签发诊断」「流代理拒绝诊断」「流代理外发请求头诊断」

# 静态检查（规则集见根目录 ruff.toml）
ruff check .

# 构建 exe
cd combined && python build_exe.py

# 校验 vendored wheel 并安装哈希锁定依赖
python scripts/install_local_wheels.py combined/wheels
python -m pip install --require-hashes --find-links combined/wheels -r combined/requirements-dev.lock
python -m pip install --require-hashes --find-links combined/wheels -r combined/requirements-rust.lock

# 真实 SDK 契约与覆盖率门禁
python scripts/smoke_sdk_contract.py
cd combined && python -m pytest --cov=. --cov-config=.coveragerc --cov-report=json:coverage.json && python ../scripts/check_coverage.py coverage.json
```

### 重要文件

| 文件 | 目的 |
|------|------|
| `combined/main.py` | 应用入口 |
| `combined/proxy_app.py` | 反向代理核心 |
| `combined/build_exe.py` | PyInstaller 构建脚本 |
| `combined/app_metadata.py` | 应用版本号（发布构建由 CI 按 tag 注入 `_build_version`，本地回退 dev） |
| `.github/workflows/ci.yml` | 日常 CI（Python 3.12/3.14 矩阵、哈希锁定依赖、真实 SDK 契约、前端行为、覆盖率与逐文件测试） |
| `.github/workflows/release.yml` | CI/CD 发布工作流（版本一致性校验 → 锁定依赖 → 测试 → 打包 → exe 冒烟 → Release） |
| `combined/requirements.txt` | 运行时依赖声明 |
| `combined/requirements.lock` | 跨平台运行时依赖锁（含 SHA-256） |
| `combined/requirements-dev.lock` | 运行时、测试与构建依赖锁（含 SHA-256） |
| `combined/wheels/` | 发版构建锁包快照（53 个，含 cp312/cp314 Rust 轮包与平台专用 wheel，勿整目录安装） |
| `combined/conftest.py` | 测试共享替身工具（sys.modules 重量级依赖集中定义） |
| `scripts/smoke_sdk_contract.py` | 真实 115 SDK 契约冒烟 |
| `scripts/check_coverage.py` | 生产代码覆盖率与关键模块阈值门禁 |
| `renovate.json` | 依赖与 GitHub Actions 自动升级规则 |