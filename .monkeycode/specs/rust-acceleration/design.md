# 恢复 Rust 加速

Feature Name: rust-acceleration
Updated: 2026-12-08

## Description

恢复可选的 `full_strm_sync 0.1.6` 媒体分类加速。Rust 接收 Python 已筛选的媒体候选并返回 `strm_results`、`download_results`、`skip_results`、`fail_results`；Python 继续负责 STRM 写盘、附属文件下载、数据库写入、清理、改名迁移和统计。

当前阶段仅向 Rust 提交媒体文件，附属文件继续使用现有 Python 下载链路。Rust 的 `pan_media_dir` 使用空字符串关闭前缀过滤，路径映射、Windows 文件名净化与 containment 仍由 Python 决定。

## Architecture

```mermaid
flowchart LR
    A["扫描网盘文件"] --> B["Python 筛选媒体候选"]
    B --> C{"Rust 开关开启"}
    C -->|否| D["Python 直接写 STRM"]
    C -->|是| E["构造 0.1.6 Processor"]
    E --> F["提交媒体批次"]
    F --> G["Rust 返回四类结果"]
    G --> H["Python 消费 strm_results 写盘"]
    G --> I["失败、跳过与遗漏项 Python 回填"]
    H --> J["收集成功媒体记录"]
    I --> J
    D --> J
    J --> K["写入数据库与同步历史"]
```

Rust 结果顺序由 Rayon 并行处理决定，Python 始终按 `path_in_pan` 映射回原始候选。数据库只接收 STRM 已成功落盘的记录。

## Components and Interfaces

### StrmGenerator

- `_get_rust_processor() -> Optional[Any]`
  - 使用完整十字段配置初始化 `Processor`
  - 以媒体后缀、附属下载后缀和附属下载开关组成配置指纹，配置变化时重建
  - 模块缺失或初始化失败时关闭本轮 Rust 加速
- `_build_rust_item(name, path, size, pickcode, sha1) -> Dict[str, Any]`
  - 构造 0.1.6 `FileInput`
  - 将大小归一化为非负 `u64` 或 `None`
- `_process_rust_batch(rust_items, files_by_pan_path) -> set[str]`
  - 调用 Rust 并消费 `strm_results`
  - 对 `fail_results`、`skip_results` 和未覆盖候选执行 Python 回填
  - 返回最终写盘失败的网盘路径集合
- `_backfill_strm_files(files_by_pan_path) -> set[str]`
  - 使用现有 `_ensure_strm_file()` 回填
  - 返回回填失败的网盘路径集合

### 配置契约

```json
{
  "pan_transfer_enabled": false,
  "pan_transfer_paths": [],
  "auto_download_mediainfo": false,
  "rmt_mediaext_set": [".mkv"],
  "download_mediaext_set": [".srt"],
  "strm_generate_blacklist": [],
  "mediainfo_download_whitelist": [],
  "mediainfo_download_blacklist": [],
  "full_sync_min_file_size": 0,
  "pan_media_dir": ""
}
```

### 全量同步

- 扫描阶段保留候选记录
- Rust 批处理后按失败路径过滤 `all_files`
- `db.batch_add_files()` 仅接收成功写盘记录
- `total_new` 按最终数据库记录数计算

### 增量同步

- 新增与 SHA1 变更文件进入 Rust 批次
- 改名、缺失修复、附属下载与残留清理保持 Python 行为
- Rust 批处理在数据库写入前执行，取消状态下也完成已扫描候选的写盘或回填
- 按失败路径过滤 `all_new_files` 并相应调整新增、变更和失败计数

### API 与管理面板

- `_launch_sync()` 传递 `p115.use_rust` 配置值
- P115 同步选项恢复 Rust 开关，默认关闭
- 面板加载和保存均读写 `use_rust`
- 开关说明明确模块不可用时自动回退纯 Python

### 构建与真实契约检查

- 新增 8 个上游 cp314 wheel，来源提交 `8cc178621d4be638e46f9b78d574ec9fbf0bd3a7`
- `scripts/setup_py314.sh` 显式安装 `full_strm_sync==0.1.6`
- `scripts/smoke_sdk_contract.py` 增加真实 Rust 契约检查
- `combined/build_exe.py` 使用 `--collect-all full_strm_sync`
- `combined/main.py` 增加 `--rust-smoke`，冻结 exe 冒烟调用该参数验证原生模块

## Data Models

本功能复用现有 `files`、`sync_history` 与配置结构，不新增数据库表或配置字段。`p115.use_rust` 恢复为实际生效的布尔配置，默认 `false`。

## Correctness Properties

1. Rust 关闭时，生成路径与现有纯 Python 行为一致
2. Rust 开启时，STRM 内容、覆盖模式、路径安全与侧车清理仍由 Python 逻辑决定
3. 只有 STRM 成功写盘的媒体记录进入数据库
4. Rust 失败、跳过、遗漏或批处理异常时，Python 回填结果决定最终统计
5. 取消同步后，数据库记录与已完成磁盘操作保持一致
6. 配置变化后 Processor 使用最新配置
7. 真实 cp312/cp314 轮包缺失或版本不符时，契约检查失败
8. 附属文件下载继续复用现有 headers、`.part` 与失败清理逻辑

## Error Handling

- **模块缺失**：记录警告，关闭 Rust，Python 完成同步
- **初始化失败**：记录错误，关闭 Rust，Python 完成同步
- **批处理异常**：记录错误，Python 回填全部候选
- **单文件 fail/skip/遗漏**：记录原因，Python 回填对应候选
- **Python 写盘失败**：计入失败，过滤数据库记录，保留旧记录
- **取消同步**：完成已扫描候选的写盘或回填后写入 cancelled 终态
- **真实轮包契约失败**：CI 立即失败，阻止发布

## Test Strategy

### 单元测试

- 十字段配置 JSON 与缓存指纹
- 文件大小类型归一化
- `strm_results` 驱动 Python 写盘
- fail、skip、遗漏项 Python 回填
- 批处理异常全部回填
- 写盘失败过滤数据库记录
- 全量 Rust 成功、部分失败、异常回退
- 增量新增、SHA1 变更、取消一致性
- API 传递 `use_rust` 配置
- 面板开关加载与保存

### 真实轮包契约

- Python 3.12 cp312 wheel
- Python 3.14 cp314 wheel
- 合法媒体与附属文件分类
- 非法配置与非法批次异常
- 冻结 exe `--rust-smoke`

### 验证命令

```bash
ruff check .
cd combined && python3 -m pytest -q
python3 scripts/smoke_sdk_contract.py
python3 scripts/check_inline_js.py combined/web/index.html
node scripts/test_frontend.js
bash scripts/setup_py314.sh /tmp/opencode/py314-venv --test
```

## References

- `full_strm_sync 0.1.6` 上游轮包与源码
  - https://github.com/DDSRem-Dev/MoviePilot-Plugins/tree/8cc178621d4be638e46f9b78d574ec9fbf0bd3a7/plugins.v2/p115strmhelper/rust_utils/full_strm_sync
- 上游全量同步集成
  - https://github.com/DDSRem-Dev/MoviePilot-Plugins/blob/8cc178621d4be638e46f9b78d574ec9fbf0bd3a7/plugins.v2/p115strmhelper/helper/strm/full/__init__.py
- Rust 适配实现：`combined/strm_generator.py:613-782`、`combined/strm_generator.py:950-959`、`combined/strm_generator.py:1345-1363`
- 配置传递与面板开关：`combined/api_routes.py:304-312`、`combined/web/index.html:332-334`、`combined/web/index.html:634`、`combined/web/index.html:821`
