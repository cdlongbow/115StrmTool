# 用户指令记忆

本文件记录了用户的指令、偏好和教导，用于在未来的交互中提供参考。

## 格式

### 用户指令条目
用户指令条目应遵循以下格式：

[用户指令摘要]
- Date: [YYYY-MM-DD]
- Context: [提及的场景或时间]
- Instructions:
  - [用户教导或指示的内容，逐行描述]

### 项目知识条目
Agent 在任务执行过程中发现的条目应遵循以下格式：

[项目知识摘要]
- Date: [YYYY-MM-DD]
- Context: Agent 在执行 [具体任务描述] 时发现
- Category: [运维部署|构建方法|测试方法|排错调试|工作流协作|环境配置]
- Instructions:
  - [具体的知识点，逐行描述]

## 去重策略
- 添加新条目前，检查是否存在相似或相同的指令
- 若发现重复，跳过新条目或与已有条目合并
- 合并时，更新上下文或日期信息
- 这有助于避免冗余条目，保持记忆文件整洁

## 条目

### 代码改动和提交流程约束
- Date: 2026-08-27（2026-10-15 修订提交推送条款）
- Context: 用户明确指示
- Instructions:
  - 不要擅自改动代码，除非用户明确指示
  - **不要擅自提交和推送**：完成改动后停下等用户明确说提交/推送才执行；提交时直接提交并推送到 main 分支，无需创建功能分支或 PR
  - 经用户确认后的提交推送，自动将本次改动写入 CHANGELOG.md 顶部未发版条目（当天条目存在则追加，不存在则新建日期条目），内容面向用户可感知的变化；仅用户可感知的产品变化（新功能、修复、体验调整）才入 CHANGELOG，纯内部/开发侧改动（TODO 计划、上游巡查记录、.monkeycode 内部文档等）不写 CHANGELOG（2026-11-16 用户纠正）

### 写入后必须回读与异常字符扫描
- Date: 2026-10-15
- Context: 用户明确指示；会话有随机字符注入史（工具回显与模型输出中出现过丢字、全角字符替换等污染）
- Instructions:
  - 任何对文件的写入/编辑完成后，必须用读取或 grep 回读硬验证文件真实状态再信任改动成功，不得只凭工具调用返回"成功"就认定内容正确
  - 写入涉及代码或文档时，提交/交付前对改动文件执行异常字符扫描（如 kana/emoji/U+FFFD/全角符号 `[\x{3040}-\x{30FF}\x{FFFD}\x{FF01}-\x{FF5E}]` 等），发现污染字符先修复再继续
  - 模型自身输出被污染时（如 import 语句出现乱码），以文件真实字节为准，回读确认后修复而非照抄污染回显

### 提交前本地质量门禁
- Date: 2026-10-02
- Context: 讨论 CI 把关方案后用户采纳建议（"听你的"）
- Instructions:
  - 每次代码改动提交前，必须先本地跑通：`ruff check .`（仓库根目录）和 `cd combined && python -m pytest -q`，两者全绿才允许提交推送
  - 日常 CI（.github/workflows/ci.yml，push/PR 触发）已承担同样门禁，但不以此替代本地验证
  - 用例数在四处重复维护：README.md「运行单元测试（N 个用例）」、TODO.md 变异测试条目、.monkeycode/docs/INDEX.md 命令注释、.monkeycode/docs/DEVELOPER_GUIDE.md 工具表；新增或删除测试后用 `python -m pytest --collect-only -q` 取准确数并同步这四处

### 回复语言偏好
- Date: 2026-10-03
- Context: 用户在分析报告后明确要求
- Instructions:
  - 所有回复与推理过程使用简体中文

### 115 SDK 依赖升级约束
- Date: 2026-10-03（2026-11-23 迁移 0.0.9.7.2；2026-12-08 升级 0.0.9.8）
- Context: Agent 在执行上游借鉴分析时发现；2026-12-08 完成 0.0.9.8 升级，Python 3.12/3.14 锁定依赖下真实 SDK、Rust 契约与全量 628 测试通过
- Category: 环境配置
- Instructions:
  - p115client 现钉 `0.0.9.8`（官方 PyPI wheel，SHA-256 `23ff0e55e64e49570c779c83609f50d71c5614034eba46d7e739642be60c78f9`）；`iterdir` 模块已裁减，`iter_files_with_path` 改为 `iter_files(..., with_path=True)`，涉及 `combined/strm_generator.py` 两处（import + 调用）
  - 0.0.9.8 延续 `python-httpfile 0.0.6.3`、`python-http_request 0.1.7.2`、`python-dictattr 0.0.5` 依赖，并新增 aiohttp/magnet2torrent/rich 等传递依赖；旧 p115client wheel 移入 `combined/wheels/_obsolete/`（.gitignore 已忽略），requirements 与两把哈希锁已同步
  - `download_url` 返回的 `P115URL` 携带与直链绑定的 `headers`（UA/Cookie，取决于直链 `f` 参数）；下载必须转发，`strm_generator._download_aux_file` 已修（`_download_headers_of` 提取）
  - p115cipher 放宽至 `>=0.0.6`（0.7.2 要求 `>=0.0.6`，现装 `0.0.6`）；python-concurrenttools 下限为 `>=0.1.9.2`，vendored wheel 与锁文件保持同版
  - 新增依赖 `call_sleep==0.0.1`；`combined/wheels/` 现有 53 个活跃 wheel，旧 p115client/python-concurrenttools 与未锁定的 qrcode-terminal 已移入 `_obsolete/`
  - 钉版必须写进 requirements 显式约束；CI 先由 `scripts/install_local_wheels.py` 校验 `SHA256SUMS` 与哈希锁，再统一按 `requirements-dev.lock`/`requirements-rust.lock` 安装，禁止无哈希预安装
  - 沙箱 Python 3.11 不得 pip install 真实 SDK（setuptools>=77 需 3.12）；测试涉及 p115client 时用 patch.dict / conftest stub_modules 注入假模块；真实 SDK 冒烟改用 uv 3.14 venv，2026-11-25 以 `combined/wheels/` 实际 wheel 装机验证 292 用例全绿、逐文件 standalone 全绿
  - 升级踩坑记录：p115client 0.0.9.7.8.3 的 METADATA 把 `python-http_request` 下限提到 0.1.7.2，不能只换 p115client/httpfile 两个轮包
  - PyInstaller onefile 打包 p115client 0.0.9.8 时，`--collect-submodules` 与 `--copy-metadata` 仍不足以支持其 `util._load_all_sub_modules()`：该函数用 `Path(__file__).parent.iterdir()` 动态发现子模块，编译模块位于 PYZ 时临时解压目录没有真实包目录，会报 `FileNotFoundError: ...\_MEI...\p115client` 并卡住冒烟。`combined/build_exe.py` 必须额外加入 `--add-data <p115client包目录>:p115client`；2026-12-08 已用 Linux onefile 完整冒烟验证

### 发版流程与测试环境约束
- Date: 2026-10-05（2026-12-08 补充冻结 exe 排错）
- Context: Agent 在执行 20261003 发版与 CI 加固任务时发现
- Category: 运维部署
- Instructions:
  - 发版动作 = 打日期 tag：`git tag YYYYMMDD && git push origin <tag>`，触发 release workflow 自动构建并上传 GitHub Release，产物 exe 命名 `115.STRM.302.exe`
  - release workflow 首步版本一致性校验：tag 名（去 v/-/_ 归一）必须等于 CHANGELOG 顶部 `## [YYYY-MM-DD]` 日期段日期，否则流水线失败；发版前确认顶部未发布日期段就是目标日期
  - 同日多次发布用序号 tag（`YYYYMMDD-2` 起，序号 1-99 且从 1 开始），校验只比对主日期；同日新改动追加进 CHANGELOG 同一日期节（Release 说明取顶部日期节全文，天然包含累计内容）
  - 发版或推送后应检查失败 job 日志定位根因，勿假定流水线必绿
  - Windows 冻结 exe 冒烟不要用 `subprocess.run(capture_output=True)`：onefile 启动器/子进程可能持有管道导致永久等待。应将 stdout/stderr 重定向到文件，设置 `PYTHONIOENCODING=utf-8` 与 `PYTHONUTF8=1`，用 `Popen.wait(timeout=...)`；超时或服务停止时 Windows 用 `taskkill /PID <pid> /T /F` 清理进程树。调用前把 exe 路径 `resolve()` 为绝对路径，再设置 `cwd=exe.parent`，避免 Linux 下相对路径二次拼接
  - 冻结 exe 的 `--sdk-smoke` 应在版本检查、依赖导入、客户端封装初始化前打印阶段信息并 `flush=True`；超时错误附带 stdout/stderr，可直接定位卡在 p115client 动态导入还是 wrapper 初始化。发布门禁 PowerShell 的 `gh run list` 输出必须先 `ConvertFrom-Json` 后再遍历
  - 本地沙箱为 Python 3.11，p115client 系列依赖要求 setuptools>=77（需 3.12）装不上真实 SDK；测试涉及 p115client 时一律用 patch.dict / conftest 的 stub_modules 注入假模块，不得在沙箱 pip install 真实 SDK
  - 沙箱内只有 `python3`，`python` 命令不存在（2026-11-09 复现 zsh: command not found）；门禁与测试命令一律写 `python3 -m pytest`
  - 新会话沙箱默认没有门禁工具链：`ruff`、`pytest`、`pytest-asyncio`、`httpx`、`fastapi`、`uvicorn`、`websockets`、`qrcode`、`Pillow` 都要先装（`pip install --break-system-packages`），否则 ruff 报 command not found、pytest 收集阶段直接 ModuleNotFoundError；local-only 依赖（p115client、p115cipher、p115pickcode、full_strm_sync）跳过不装
  - 需要在不装真实 SDK 的前提下端到端验证 admin 端点时，可注入 p115client/p115cipher/p115pickcode/full_strm_sync 桩后直接 `create_admin_app()` 起 TestClient 或 uvicorn（`main()` 会写入 admin_token，走 create_admin_app 可保持令牌为空、跳过鉴权）

### 上游借鉴来源与跟踪重点
- Date: 2026-10-14
- Context: Agent 在周期性巡查四仓更新时发现
- Category: 工作流协作
- Instructions:
  - 五个参考上游：DDSRem-Dev/MoviePilot-Plugins（本项目移植来源，README 记载）、zkmydgth/MoviePilot-Plugins（同源活跃 fork）、pancras-loe/115-station、Ponphil/LitePan、hufangchao123/cloudautostrm（2026-12-13 用户指令加入巡查）
  - **P115StrmHelper 参考主线在 DDSRem 本家**：zkmydgth 已于 2026-10-14（`db8ea296`）把该插件归档并从市场下架（package.v3.json 撤条目）；查该插件演进只看 DDSRem
  - 巡查结论收窄：115-station 主线已分化到 NAS 整理/刮削/Emby 对账/订阅，本项目为桌面轻量定位，只关注其 115 端点变动与同步/清理类修复；LitePan 长期无提交
  - 115 响应数字字段类型不可信（115-station `36e654f` 2026-10-17 事故：index_info 容量带小数/科学计数/字符串形态，严格解析整段失败被误报 Cookie 失效）；凡解析 115 返回的 size/count 类数值必须宽容处理（float 化再向零取整、识别失败按 0 或 None 降级，绝不让单字段拖垮整段解析）
  - 2026-10-16 巡查补充：DDSRem 的 P115StrmHelper 已拆 V2/V3 双线（V3 要求 Python>=3.14，worker 队列/decision register/分享上报重架构，v3-decision-register.md 记录决策），V2 侧仍有独立修复；借鉴参考盯 V2 侧修复与 V3 设计走向即可，本仓库无需跟进 V3 架构
  - 巡查方法用 GitHub API（需带 git credential 里的 token 以避开匿名限流），起点接上次巡查末条提交日期；历史巡查：2026-10-18 二巡（当日基线后再巡）：DDSRem `cf48b39c` STRM 空地址防护已借鉴落地本仓库（配置 trim 归一 + 同步入口前置校验 + 写盘兜底报错），另 V2 2.8.79/V3 3.0.2 为发版 chore 无新逻辑；115-station 当日 4 提交均为 RE0/癫影站外分享生态（本项目无此功能面，不借鉴）；zkmydgth 与 LitePan 无新提交；无遗留待评估项
  - 2026-10-31 三巡：DDSRem 基线后仅 2 条新增，`3d8c5160` 是 p115center license 版本号 chore，`ff22d879` 为 P115Client 目录节点缓存清理（遍历 `p115client.const.ID_TO_DIRNODE_CACHE.values()` 原地 clear，先 `tuple()` 物化再清避免 defaultdict 边遍历边增长；原地清空是为了让运行中任务持有的缓存引用同步失效）；本仓库钉版 0.0.9.6.5.1 的 `const.py:263` 确有该符号（`defaultdict(dict)`，值为 `IdToDirnode`，走 MutableMapping MixIn 的 clear），符号可用；本仓库当前无任何缓存清理入口且托盘常驻 + wrapper 重度使用 `fs_dir_getid`，节点缓存只增不减，落地建议是在 admin_api 加一个清理端点
  - 三巡其余收窄结论：115-station 命中口径的只有 `bbd3e960`（手动增量排队被自动轮询抢占时补齐回报，本仓库无自动轮询增量，无对应场景）与 `0f502c34`（Go 写的本机中转播放/连接上限/分段换链，2600+ 行，功能面与桌面轻量定位分叉，暂不借鉴）；`0d5830af` 扫码登录默认改支付宝小程序与本仓库 README 记载一致，已对齐；zkmydgth 基线后 50+ 提交全在 TgOfflineBot/保种空间守护/TgSignin/ConfigBackup/VarietyGuard 等非本仓库功能面；LitePan 无新提交（最新仍为 2026-10-02）
  - 三巡待用户决策项：一是 DDSRem `ff22d879` 的 P115Client 缓存清理是否落地本仓库；二是由 zkmydgth `3d90702b`（ConfigBackup 备份排除 Telegram `.session` 授权文件）触发的自查——本仓库 WebDAV 备份包 `_REQUIRED_MEMBERS` 含 `config.key`（与 config.json 同目录的解密密钥），远端只存密文但密钥同包，等效远端可解出 Cookie，是否改为密钥随包分离需用户定夺
  - 三巡决策结果：缓存清理已落地（`c209eed`，端点 + 面板按钮 + 5 单测，随 `20261031` 发版）；WebDAV 备份密钥分离不改，用户主要传本地 WebDAV
  - 2026-11-03 四巡：DDSRem 与 LitePan 均无新提交；zkmydgth 仅 `3ea551a2`/`500a8e75` SeedSpaceGuard v3.3.0（保种空间面，不借鉴）；115-station 基线后 31 条，命中收窄口径的实质内容有两条 115 端点行为知识——`9c381499` 分享失效不能看 `state`，过期/取消的分享 `/share/snap` 照样 `state=true` 且文件列得出来，要看 `shareinfo.share_state`（1 正常、4 取消、7 过期），取链 `POST proapi /app/share/downurl` 的错误码 4100008 访问码错、4100010 已取消、4100018 已过期、`data=[]`/`url=false` 表示文件不在分享里；`75af5c6b` 分享列举原 300 目录 / 4 层上限会让整库分享一律报「分享太大」，已改为不限目录数与层数，且遇风控整轮停下按退避重试、不能跳过继续列（半份清单会把没列到的误判为分享里没了）。本仓库无任何 115 分享功能面（grep 无 share_code/snap），两条仅作知识记录不落地
  - 四巡待用户决策项：由 zkmydgth `11638b17`（TgSignin v1.2.3 签到互斥）触发的自查——本仓库 `checkin_scheduler` 的定时 `_loop` 与 `manual_checkin` 共用 `run_p115_checkin_once` 但签到动作本身无互斥（`self._lock` 只保护状态文件读写），手动点击与自动触发同时发生会并发签到；上游做法是模块级非阻塞 `threading.Lock`，定时/手动/命令统一 `acquire(blocking=False)`，抢不到就跳过并记来源日志
  - 四巡决策结果：签到互斥已落地（checkin_scheduler 模块级 `_CHECKIN_LOCK`，`_tick` 与 `manual_checkin` 统一 `acquire(blocking=False)`，手动抢不到返回"签到正在执行，请稍后重试"、自动抢不到跳过并记日志且不动状态；5 个用例见 `test_checkin_mutex.py`）；该类测试须 monkeypatch `checkin_scheduler.CHECKIN_STATE_FILE` 到 tmp_path，否则会往 combined 目录写 checkin_state.json
  - 2026-11-07 五巡：DDSRem 与 LitePan 无新提交；zkmydgth 基线后仅 SeedSpaceGuard v3.5.0/v3.6.0 与 ConfigBackup 相关更新（v3.4.0 增加超量自动暂停、用户确认与 24h 提醒，当前本仓库 WebDAV 手动备份无对应场景）；115-station 基线后 `e7627502`/`c5d308be`/`cf3d7e55` 无实质借鉴项，分别是离线配额展示、机器人磁力、订阅自建目录删除后的事件缓存备忘，本仓库走扫描式同步且无订阅/机器人功能面
  - 五巡 Issue 知识：DDSRem #493 暴露 P115Disk 在 115 Cookie 失效让 `usage()` 返回 `None` 后直接解引用崩溃；本仓库 `get_user_info`/`get_storage_info` 已有 `capture_exceptions` 回 `None`，当前 status 调用方只取 `stats`/`client_ready`，暂不受影响；若未来展示网盘容量，失败应降级成明确提示并保留空值，避免把空对象继续当容量解析
  - 五巡待用户决策项：`/admin/api/p115/status` 当前仍调用 `get_user_info`/`get_storage_info` 给状态快照预留字段，概览页只用 `client_ready` 与本地统计；是否后续改成按需获取或移除，需用户确认后再改代码
  - 五巡决策结果：状态接口改为按需获取。`/api/status` 与 `/admin/api/p115/status` 默认 `include_remote=false`，只读本地统计并保留 `user_info`/`storage` 空字段；未来确需展示 115 用户或容量时才传 `include_remote=1` 触达远程接口
  - 2026-11-19 六巡：DDSRem main（V2 参考主线）与 feat/p115strmhelper-v3 分支自 11-07 基线后均无新提交（main 最新仍为 10-18 `3d8c5160`），11-12 的 pushed_at 来自 renovate 依赖自动化分支（sentry-sdk ~=2.75.0、uv v0.13.8），无借鉴价值；zkmydgth 仅 2 条 VarietyGuard v1.2.0/v1.3.0（综艺守护：候选阶段过滤+批次汇总通知、双接缝回落+失效一次性告警），非本仓库功能面；115-station 8 条（11-09~11-16）全在机器人/订阅/找资源生态（订阅改范围、洗版规则排序、mukaku JS 验证 Cookie 页、TG ed2k 高亮截断、TMDB 片名年份去除、挑资源汇总日志），已核对 8 条 commit 文件路径（botsub/subpick/mukaku/tgsearch/transferhub 等），无 115 端点与同步/清理类改动，不借鉴；LitePan 无新提交（最新仍为 2026-10-02）；无待用户决策项
  - 2026-11-19 七巡：DDSRem main 与 V3 分支、zkmydgth、LitePan 相对六巡均无新增提交；115-station 新增 4 条（11-17~11-18）：`cc02b003` 机器人支持批量提交 115 分享/磁力/ED2K 链接（botlinks/offline/sharestrmapi，本仓库无机器人与分享功能面）、`a8070c68` 全量同步支持选择本次同步的媒体库（fullscope/libsyncstat，依赖其多媒体库模型，本仓库为单网盘目录↔本地目录对配置，无对应场景，仅作知识记录）、`646d645a` 机器人单条订阅候选也需确认（botflow，机器人交互面）、`8c5f8b2b` RE0 站浏览器时区/语言/WebRTC 指纹与出口 IP 对齐（cloakgeo/re0web，站外分享风控对抗，与 115 端点无关）；按收窄口径均不借鉴，无待用户决策项
  - 2026-11-25 八巡：DDSRem main 自 11-19 基线后约 40 条（11-24~11-25 集中提交），V2 p115strmhelper 2.8.79→2.8.80、V2 p115disk 0.2.33→0.2.34；`feat/p115strmhelper-v3` 分支无新提交，V3 改动直接进了 main 的 `plugins.v3/`。V2 实质项仅 3 条：
    - `d20046b5` 升级 p115client 0.0.9.7.2→0.0.9.7.8.3 且 python_httpfile 0.0.6.1→0.0.6.3（同日先升后回滚再重升，`5eb564d2` 重打 wheel 修 3.12/3.14 类型-常量循环导入）；兼容审计破坏点：`tool/iterdir.ensure_path` 位置参数改为 `(client, attrs, cid=None)`、`fs_label_set(label=)` 改 `label_id=`、`life_recent_operation_items` 默认 browse_document→browse_image、顶层 `p115client` 不再导出 fs 子包名称、`normalize_attr` 新增 is_q/is_family_share、`iter_files/fs_files_iter` 新增 `app_api_suffix=1`。本仓库命中面：`iter_files(..., with_path=True)`、`fs_dir_getid`、`download_url`、`fs_storage_info`、`user_info`，均不在破坏清单，但升级要同步换 wheels、requirements 与 3.14 实测
    - `ef63a90f` 下载鉴权头保留：`download_url` 返回的 `P115URL` 自带 `headers`（UA/Cookie 与直链 `f=1/3` 绑定），P115Disk 下载、媒体信息/字幕下载、备份恢复必须合并转发这些头；本仓库 `strm_generator._download_aux_file` 只取 URL 丢弃 headers 且 httpx 不发绑定 UA，附属字幕/媒体信息下载存在被 CDN 按 f 参数拒绝的风险；`_try_sdk_download_url` 同样丢 headers，但 302 场景无法向播放端转发，属既有 SDK 降级设计
    - `56f4f848` 适配新客户端（移除 `check_for_relogin`、`fs_index_info(0)` 位置传参、fs.open 不传 headers）本仓库无对应调用不受影响；`1e5ad831` 是 HDHive 站点签到负积分判已完成，不是 115 每日签到，不适用；`7e017720` 分片上传复判秒传、`fa4e127f` DTS 音轨档位命名、`2044053a` python-dictattr、rust 依赖升级均无对应功能面
    - V3-only 的 `cec64c10` 同步删除精确化（视频+外挂字幕、季/剧集、逐级清空目录）、`9cd0ec5a` 目录上传漏传巡检+文件名主干兜底、`d66c1bbd` 离线下载重试、`3beb138b` HIG 前端：本仓库无 Emby 删除回传、目录上传、离线下载功能面，不跟进
  - 2026-11-25 八巡 115-station：新增 3 条（11-23~11-24）。`d4251d00` 媒体库目录单独同步 STRM 命中同步口径：按 fid 识别目录级改名→本地目录连同刮削产物整体搬移（不旁写一份）；搬不了的逐文件写新位置并删旧位置 STRM+集 NFO/剧照、逐级收空目录（守卫：仍有 STRM/台账行不动）；未遍历到的按失效 STRM 标记、用户确认后再删。对照本仓库：`_migrate_strm_file` 只搬 `.strm`，旧目录内 Emby 生成的 nfo/jpg 与空目录会残留；增量对未见到文件是直接 unlink（`cleanup_deleted_strm` 只作用于全量）。`ea68f2a4` 找资源查看链接、`663f2349` 媒体库多选重新整理属订阅/整理面，不借鉴
  - 2026-11-25 八巡其余：zkmydgth 无新提交；LitePan 无新提交（最新仍 2026-10-02）
  - 2026-11-25 八巡待用户决策项：A) 是否跟随升级 p115client 0.0.9.7.8.3（含 python_httpfile 0.0.6.3、换 wheels、3.14 回归）；B) 是否修复附属文件下载未转发 `P115URL.headers`；C) 是否引入目录级改名迁移（侧车文件+空目录清理）与孤儿 STRM 标记确认机制
  - 2026-11-25 八巡决策结果：A、B 已落地——p115client 升级 0.0.9.7.8.3 并同步换 4 个轮包（httpfile 0.0.6.3、http_request 0.1.7.2、dictattr 0.0.5，旧版入 `_obsolete/`）；`_download_aux_file` 改为转发 `P115URL.headers`，新增 `test_aux_download_headers.py` 3 用例；3.11 stub 与 3.14 真实 SDK（实际 wheels）均 292 用例全绿、3.14 逐文件 standalone 全绿
  - 2026-11-25 八巡决策结果（C）：C1/C2a 已落地——增量按 pickcode 识别目录级改名，整目录搬移（含字幕/NFO/剧照等侧车）并清理空父目录；目标已存在、目录内仍有未改名文件、一对多或多对一映射时退回逐文件迁移。增量删除改受 `cleanup_deleted_strm` 控制，关闭时只提示不删除。新增 5 用例，3.11 stub 与 3.14 真实 SDK 全量 297 用例全绿；C2b（失效标记+面板确认）仍暂缓
  - 2026-11-25 决策（2026-12-08 已解除）：full_strm_sync 0.1.6 已按 10 字段配置与四类结果契约完成适配；Rust 仅分类媒体，Python 负责 STRM 写盘、附属下载、数据库写入与失败回填。UI 开关已恢复且默认关闭，模块缺失或处理失败自动回退纯 Python；8 个 cp314 wheel 已入 `combined/wheels/`，3.11 stub 582 通过/2 跳过，3.12/3.14 真实 cp314 全量 584 通过，SDK/Rust 契约与 `--rust-smoke` 通过
  - 2026-11-25 发版前审查修复：C1 整目录搬迁增加守卫——同轮新增文件写在旧目录、扫描失败根不做整目录搬移（仍逐文件迁移已确认改名）、父子改名目标不一致时放弃父目录整搬；另修正过期 p115client pin 提示、wheels 计数 45→46、README/DEVELOPER_GUIDE 开发安装（逐 wheel 容错）、CHANGELOG 表述。新增 3 用例，全量 301（3.11 stub + 3.14 真实 SDK）全绿；附属文件延后列表的内存观察保留，不阻塞发版
  - 2026-11-27 九巡：DDSRem main 与 feat/p115strmhelper-v3 相对八巡均无新增，基线分别为 `8cc17862` 与 `1098d8d5`；zkmydgth 新增 11 条（最新 `20c8300c`），ConfigBackup v3.5.0/v3.5.1 仅 App 表单与详情布局，TgSignin v1.3.1/v1.3.2 仅详情卡片与 App 表单，均未触及备份凭据边界、签到互斥或调度逻辑，其余为豆瓣/综艺/保种/离线机器人/特效字幕等无关功能面；115-station 与 LitePan 无新增，基线分别为 `d4251d00` 与 `e0e29c0e`；DDSRem Issue 面 #510 为 CloudDrive2 整理改名回滚、#481 为 123 file/list 参数、#505 为八巡已记录的离线下载重试，均不命中本仓库功能面；无可借鉴项与待用户决策项
  - 2026-12-08 十巡：DDSRem main `8cc17862` 与 V3 `1098d8d5` 均无新提交；DDSRem #511 暴露同 UA 多端播放复用同一缓存地址、无法触发副本，已于 2026-12-08 落地设备会话键并将副本清理窗口提升到 30 秒；p115client 0.0.9.8 已完成 3.12/3.14 验证并升级。zkmydgth 最新 `dc92d3db`，基线后 13 条均为其他插件更新或 MoviePilot 详情页 Bearer 鉴权加固，P115/115 端点/同步/清理/播放无更新。115-station 最新 `1c55c9fb`，默认分支仅 TG 机器人链接识别；未合并 PR #7 命中空/不完整目录暂缓清理、移动侧车收口、逐条同步日志与播放日志去重，PR #8 与 Issue #6 属挂载/多网盘生态不借鉴。LitePan 最新 `0a5fd497`，基线后 11 条，直接命中快速扫描重复 pickcode/无进展页检测、清理前 STRM 归属复核、大规模清理保护；升级前快速扫描缺重复页检测、清理侧未复核 pickcode，列为 P1；两项 P1 已于 2026-12-08 落地：快速扫描拒绝页内/跨页重复 pickcode 与文件 ID、无进展页和缺失 pickcode，残留清理前复核 STRM pickcode 归属。空根二次确认、同 UA 会话识别与播放日志 30 秒窗口去重已于 2026-12-08 落地
  - 2026-12-08 发版前审查加固：修复重复/重叠映射绕过空根确认、父根清理波及失败子根、清理取消继续删除、STRM 非原子写与未变更归属漏检；副本直链缓存限制在清理窗口内，代理缓存纳入设备会话，内部会话头仅发往配置跳转服务，停止服务补删副本。vendored wheel 增加 SHA256SUMS 与独立 Rust 哈希锁，CI/发版改为先校验后按锁安装，冻结 exe 增加 SDK 冒烟
  - 2026-12-13 新增巡查对象 hufangchao123/cloudautostrm（用户指令「加入巡查」）：Open-Core 一体化云盘影视自动化中心（10 大网盘追剧转存/监控整理/NFO 刮削/STRM 生成/真 302 秒播·8M 代理/只读 WebDAV/可选 8097 透明反代/CAS 多盘秒传灾备/115 磁力离线/TG·企业微信·AI 运维助手），AGPL-3.0，当前 v3.2.1。与本仓库同为「网盘→STRM→Emby/Jellyfin 播放」领域，但功能面更重、含 Go 数据面与编译核心，本仓库为桌面轻量单 115 网盘定位。加入基线（默认分支末条提交）：`fd583cde`（2026-12-13，chore(release): sync open-core shell v3.2.1）；此前 12-12 为 `db2a5c9e` v3.2.0 与作者文档提交。下次巡查从此基线往后比对，关注与 115 端点、STRM 同步/清理、302 播放链路相关的可借鉴改动，其余大盘能力面不跟进
  - 2026-12-13 十一巡（五仓，cloudautostrm 首次纳入）：DDSRem main `8cc17862` 与 V3 `1098d8d5` 均无新增；cloudautostrm 基线即 `fd583cde` 无新增。zkmydgth 基线 `dc92d3db` 后 9 条（12-10~12-12）：特效字幕监控 v1.0.5、SeedSpaceGuard v3.6.3（可乐PT site-deleted 措辞）、VarietyGuard v1.5.0/v1.5.1（通知去重）、DoubanScoreWatch v1.3.5（季标记匹配加标题相关性+TMDB 别名回退），非本仓库功能面。115-station 基线 `1c55c9fb` 后 8 条（12-12 集中），核心 `3205980a`（3183 行同步/删除链路加固）；另 `b969ff20` 外部工具离线按落点自动触发整理/定向同步+10s 快速轮询、`9c6aeb21`/`7f830438` 通知按 7 天路径台账防重推+播放入库日志去重、`a3c49f4e` 海报墙片名季尾巴/NFO 编号回读、`31e1392d` 分类记忆+AI 预设。LitePan 基线 `0a5fd497` 后 15 条（12-07~12-12）：小屏 UI、STRM 刮削详情抽屉/评分补写、任务表单、API 查询接口、tmdbid 命中类型识别、自动联动整理触发、v1.0.0 发布，非本仓库功能面
  - 十一巡 115-station `3205980a` 研判（命中同步/清理口径但无落地场景）：三条主加固均建在 115 生活事件游标消费架构上——①按目录名在台账定位删除+向 115 反向确认（`dirChildCid` 逐级查，「列出来里面没有这个名字」才算真删；读不出来/风控必须当查不到而非已删，否则重演 2026-10-17 同名洗版旧目录误删三部片）；②目录事件早于内容落地（copy_folder/整目录转存到达时目录刚建、深遍历扫 0 视频，实测整部 40 集约 2 分钟），可疑空目录判据 `deep && videos==0 && assets==0 && pages==1`，等 15 分钟（起点落库防重启重置）仍空才按空目录处理并自动补 dirsync 任务兜底；③移动/改名按 file_id 零请求清旧位置与空壳，echo 必须带 `old != now`（否则本地 STRM 删后原样重建被误判移动而跳过刮削），旧壳收口到新旧路径公共前缀。本仓库是按路径映射的全量/增量扫描对账（`strm_generator.incremental_sync` + `fast_scan`），不消费生活事件、无游标，①②无对应面；③的防误删思想已由已落地的「清理前 STRM pickcode 归属复核」与八巡目录级改名整搬覆盖，无需重复落地。两条 115 端点知识备查：目录事件早于内容落地（本仓库扫描式下次扫描自然补上，不受影响）、按名定位删除必须反向确认路径是否还在（与已落地 pickcode 归属复核同源）。十一巡无待用户决策项
  - 2026-12-25 十二巡（五仓，距十一巡 12 天）：DDSRem main `8cc17862` 与 V3 `1098d8d5` 均无新增；LitePan `97cfbe90` 无新增。zkmydgth 基线 `6c8a8c58` 后约 20 条（12-14~12-25，最新 `0d557ade`）：TgSignin/DoubanScoreWatch/VarietyGuard/ConfigBackup/EffectSubtitleWatch/SeedSpaceGuard 通知迁移 MoviePilot 3.3.6 结构化通知、补齐 plugin_icon、SeedSpaceGuard v3.6.7 可见祖先判定，非本仓库功能面。115-station 基线 `7f830438` 后 6 条（12-21~12-22，最新 `5c54706c`）：核心 `f7761dc2` setting.yaml 挂载瞬断防护+高频运行态水位迁 SQLite；`47fcbdb2` 选片绑定 TMDB ID、`2872493b` 栖影资源站、`5c54706c` 订阅预览提示、2 条测试修复。cloudautostrm 基线 `fd583cde` 后大量提交（12-16~12-25，最新 `a2569b4e`，v3.2.1→v3.6.2）：主体为 Pro 授权版转型（v3.5.7）、StrmEdge 边缘节点池/Origin-to-Edge 302 卸载、10 盘分流与防风控工作台、追剧引擎与搜索站生态，与本仓库桌面轻量单 115 定位分叉
  - 十二巡研判：115-station `f7761dc2` 命中配置防护口径——setting.yaml 读改写已知键集守卫（ENOENT/0 字节空文件/已知键减少/存在有效 .bak 但主文件缺失时中止保存，严禁空表覆写）、临时文件+fsync+原子 rename、变更前后滚动 .bak、高频运行态（游标/降级/空目录等待/通知台账等）迁出配置到 SQLite runtime_states 表；对照本仓库 `config_manager._atomic_write_bytes` 已有 0600 临时文件+`os.replace`、`save` 后有滚动快照，但缺 fsync 与「已知键守卫/空文件不覆写」，桌面本地磁盘挂载瞬断风险低，列为可选加固。cloudautostrm v3.5.4 `get_fids` 三态语义（存在/确认不存在/登录失效异常，杜绝异常静默吞成空列表）对照本仓库 `fast_scan` 抛 `FastScanUnavailable` 降级逐目录遍历，语义等价无需落地；其 115 相关条目（v3.6.1 防限速体检识别 IntroSkip/全库高频扫描风险、v3.5.0-beta.6 离线清理强传 `expected_parent_fid`、v3.5.0-beta.5 每日开分享软上限 60+同剧合并分享 25 文件、v3.6.0 115 账号 120 分钟固定节点亲和）均对应本仓库无的离线/分享/多节点功能面，仅作知识记录。十二巡待用户决策项：是否给 `config_manager` 补 fsync 与空配置/已知键守卫（低风险可选加固，建议暂缓）

[CI 构建运行时升级到 Python 3.14]
- Date: 2026-11-03
- Context: Discovered by Agent while performing Python 3.14 build runtime upgrade
- Category: Build Methods
- Instructions:
  - ci.yml 与 release.yml 的 python-version 已切 `3.14`（20261031 之后生效，下一版 exe 内嵌 CPython 3.14）；沙箱本地仍是 3.11，本地门禁不代表 3.14 行为，最终以 CI 为准
  - `full_strm_sync` 不在 PyPI，`combined/wheels/` 已同时提供 cp312/cp314 ABI；由 `combined/requirements-rust.lock` 单独锁定。`scripts/setup_py314.sh` 会安装开发锁与 Rust 锁、校验全部 wheel，并无条件执行真实 SDK/Rust 契约冒烟
  - 3.14 下 Rust 加速已可用且默认关闭；启用后 Rust 仅做媒体分类，STRM 写盘与数据库一致性仍由 Python 负责，失败自动回退纯 Python
  - 2026-11-07：GitHub Actions storage 看 artifacts/Packages；public repo 的标准 runner 分钟免费，artifact 仍会吃账户 Actions 存储。发布 exe 已由 softprops/action-gh-release 作为 Release Assets 上传，release.yml 不再用 upload-artifact；未来若需要 workflow artifacts，优先短保留或只在调试分支开启

[2026-11-10 决策与文档同步]
- Date: 2026-11-10
- Context: 代码审查后的安全加固、流代理续传修复、诊断日志与真机排障
- Category: Decisions / Documentation
- Instructions:
  - **推翻三巡「WebDAV 备份密钥分离不改」决策**：`config.key` 与本地 `config_backups/` 快照已不再进入远端档案，`_REQUIRED_MEMBERS` 改为 `config.json` + `manifest.json`；旧档案兼容（仅本机缺密钥时采用档内 key）。原因是 `config.json` 含加密 Cookie 与明文 `admin_token`，与解密密钥同包时远端一旦被获取即可解出全部凭据。
  - 用例数四处维护（README.md、TODO.md、INDEX.md、DEVELOPER_GUIDE.md）已由 261 同步为 278；后续增删测试仍用 `python -m pytest --collect-only -q` 取数。
  - 播放诊断日志只记录直链域名/路径/`t_left` 与请求头名+长度，签名参数与头的值不落盘；关键字与排查顺序见 `.monkeycode/docs/专有概念/播放模式与诊断.md`。
  - 已知观察项：流代理高密度取流时 115 CDN 返回 `403 / 115 pmt 3-2`，与直链有效期、UA、请求头无关，与请求密度强相关；用户决定按观察处理，暂不改播放逻辑。302 模式对照时段工具侧 0 错误，但播放器直连 CDN 的响应不可观测，暂不能据此判定模式差异。

[CPython 3.14 下反复重装导入链导致 GC 段错误]
- Date: 2026-11-03
- Context: Discovered by Agent while fixing CI failure after Python 3.14 upgrade
- Category: Troubleshooting & Debugging
- Instructions:
  - CPython 3.14 下，夹具按用例反复"装桩导入项目模块 → patch.dict 退出把 fastapi/starlette/opentelemetry 等传递模块一并从 sys.modules 删除"，旧模块对象仅剩悬空引用，后续某次导入触发 GC 时段错误（全量单进程跑可能不触发，standalone-per-file 先暴露，日志特征是进度点打满后 exit 139 无 traceback——faulthandler 需 `PYTHONFAULTHANDLER=1` 重跑才给栈，崩点在 GC/abc 注册处）
  - 修复模式：夹具内用模块级缓存只带桩导入一次、复用模块对象；桩（如 tkinter）由被测函数运行时再查 sys.modules，隔离语义不变。超时用例顺带保留 `threading.Event` 取代 sleep 并按线程名 join 的收口写法
  - 本地复现 3.14 行为的方法：`uv venv` 用 uv 托管的 3.14 运行时 + `uv pip install --python <venv的python>` 装 requirements（uv venv 不带 pip），本地装不上的平台 wheel 直接跳过；standalone 循环用 `timeout 90 <venv-python> -m pytest "$f" -q`，沙箱 3.11 门禁不能替代 3.14 验证

[沙箱重建后的 Python 环境重建配方]
- Date: 2026-11-03
- Context: Discovered by Agent while discussing sandbox lifetime with the user
- Category: Environment Configuration
- Instructions:
  - 沙箱重开不会自动装新版 Python：系统 `python3` 只读基础镜像且随重建漂移（已观察到 3.11 与 3.12 两种），会话内自装的 conda/uv 运行时、venv、`pip --break-system-packages` 包在重开后全部丢失，按下方步骤重装即可
  - 快速就绪（对齐 CI 3.14，含真实 SDK、Rust 轮包与门禁工具）：直接运行 `bash scripts/setup_py314.sh <venv目录> [--test]`；脚本会安装 uv/CPython 3.14、开发锁与 Rust 锁，校验 wheel 并执行真实契约冒烟。uv venv 不含 pip，uv 托管解释器拒绝被直接修改，一律走 `uv pip install --python`
  - **uv venv 目录内没有 `uv` 与 `pip` 二进制**：后续安装必须调用系统 PATH 里的 `uv` 命令并带 `--python <venv>/bin/python`，调用 `<venv>/bin/uv` 会报 not found（2026-11-23 实测踩坑）
  - **配方已固化为一键脚本 `scripts/setup_py314.sh`**：`bash scripts/setup_py314.sh [venv目录] [--test]`，默认 venv `/tmp/opencode/py314-venv`，`--test` 追加全量 pytest；内部对 `uv venv` 加 `--clear` 保证可重复执行（否则已存在 venv 时报错退出）；2026-11-23 实测通过
  - 2026-11-23 实测：沙箱内按此配方完整复现成功——`uv python install 3.14` 下载 cpython 3.14.10 约 14 秒装好，81 个包（含真实 p115client==0.0.9.7.2 / p115cipher==0.0.6 / python-concurrenttools==0.1.9 / call_sleep==0.0.1）安装顺畅，真实 SDK 全量 289 用例全绿；沙箱重置后可直接照此重建 3.14 环境
  - 轻量就绪（仅跑门禁，容忍装不上真实 SDK 时）：照 2026-10-09 条目直接 pip 装 ruff/pytest 等纯 Python 工具即可
  - 会话善后：用户准备重启 Agent 或清空上下文前，`unset GH_TOKEN` 等会话内临时凭据变量；凭据值只在命令管道中传递，回复、日志、提交与文档必须保持空值或占位符

[GitHub Actions 存储配额排障与凭据边界]
- Date: 2026-11-08
- Context: Discovered by Agent while diagnosing account Actions storage 100% alert
- Category: Troubleshooting & Debugging
- Instructions:
  - 账户级去向排查：`/installation/repositories?per_page=100&page=N` 分页（可达数百仓库，本账户 191 个）；`/repos/{o}/{r}/actions/artifacts` 与 `/actions/runs?per_page=1` 取 total_count；按 artifacts 的 size_in_bytes 排序定位大户
  - 本账户配额真实大头是**他人项目 fork**（javinizer-go/MovieClaw/amane 等），同步上游后其 CI 在本账户跑构建并堆产物；own 仓库正式产物走 Release Assets，失败诊断包原会上传整个 `combined/dist/`（含约 45.5 MB exe，2026-12-08 实测），2026-12-08 已改为仅日志、构建警告、依赖清单并保留 3 天，排障完成后仍应及时清理
  - git credential 提供的是 **GitHub App installation token**，只覆盖已装 App 的仓库与 repo 类权限；`/actions/permissions`、账单、`/user/repos` 一律 403 `Resource not accessible by integration`。验证「Actions 是否禁用」改用 runs 计数基线快照，能读 `actions/permissions` 的必须由用户 UI 操作
  - 该 token 有效范围约 50-190 个仓库（分页可达），逐仓库 DELETE artifact（204 成功 / 410 已删可忽略）是唯一可行清理路径；批量循环用 `subprocess.run(["curl","-H",AUTH,...])` 传头，避免命令拼接泄漏 token
  - 沙箱内 python `urllib` 走后台终端时 TLS 易断（`TLS connection has been closed`）、`asyncio` 嵌套易崩；批量 API 一律 foreground + `curl` 子进程，后台仅用于长跑循环
  - 会话善后补强：临时 token 落盘只放 `/tmp/opencode/` 且 chmod 600，任务完成立刻 `shred -u` 或 `rm -f`；重启前逐项核验 `git status --short` 干净、令牌文件不存在、`env | grep -i token` 无输出

