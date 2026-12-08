# 同步安全加固

Feature Name: sync-safety-integrity
Updated: 2026-12-08

## Description

本功能包含两项独立但互补的数据一致性保护：

1. 快速整树扫描在分页合并阶段检测重复 pickcode、重复文件 ID 和无进展页，发现异常时抛出 `FastScanUnavailable`，由现有调用方降级到逐目录 DFS。
2. 全量与增量残留清理在删除 STRM 前解析文件内容并核对数据库 pickcode，归属不符时保留 STRM、侧车和活跃记录，并将该项计入失败。

两项改动均复用现有异常、降级、统计与清理开关，不新增配置或数据库字段。

## Architecture

```mermaid
flowchart TD
    A["读取快速扫描文件页"] --> B["校验 count 与页面结构"]
    B --> C["提取 pickcode 与可选文件 ID"]
    C --> D{"存在重复身份"}
    D -->|是| E["抛出 FastScanUnavailable"]
    D -->|否| F{"本页带来新 pickcode"}
    F -->|否| E
    F -->|是| G["合并分页并继续"]
    E --> H["调用方降级逐目录 DFS"]
```

```mermaid
flowchart TD
    A["筛选残留清理候选"] --> B["STRM 文件存在"]
    B -->|否| G["按幂等语义继续清理侧车"]
    B -->|是| C["解析 STRM 并核对 pickcode"]
    C --> D{"归属匹配"}
    D -->|否| E["保留 STRM、侧车与活跃记录"]
    E --> F["累计失败并记录原因"]
    D -->|是| I["删除 STRM 与合格侧车"]
    I --> J["数据库记录标记 deleted"]
    G --> J
```

## Components and Interfaces

### fast_scan

- `_fetch_all_files(...)`
  - 维护 `seen_pickcodes` 与 `seen_file_ids`
  - 每页要求条目包含非空 `pc`
  - 可选读取 `fid` 或 `file_id` 作为文件身份
  - 检测页内与跨页重复
  - 非空页没有新 pickcode 时判定为无进展
  - 所有异常统一抛出 `FastScanUnavailable`

### StrmGenerator

- `_delete_media_files(strm_path: Path, pickcode: str, file_name: str = "") -> bool`
  - STRM 存在时先调用 `_strm_has_pickcode()`
  - 归属不符时保留文件并返回 `False`
  - 文件不存在时保持现有幂等清理语义
  - 归属匹配后继续删除 STRM 与合格附属文件
- 全量同步与增量同步调用点传入数据库记录中的 `pickcode`

### 数据库与统计

- 复用 `files.status`、`mark_file_deleted()` 与现有失败计数
- 归属不符时不调用 `mark_file_deleted()`
- 不新增表、字段或配置项

## Data Models

本功能不改变数据结构。快速扫描身份仅存在于单次分页合并过程；清理归属复核复用 `files.pickcode` 与 STRM 内容中的 `pickcode` 查询参数。

## Correctness Properties

1. 重复 pickcode 或文件 ID 不会进入快速扫描结果
2. 无进展页不会导致无限分页或被当作完整清单
3. 快速扫描异常仍由现有 DFS 降级路径处理
4. STRM 内容与数据库 pickcode 不一致时，文件与数据库记录均保留
5. STRM 缺失时仍可幂等清理附属文件
6. 清理开关、扫描失败、取消、越界与路径冲突保护保持原语义
7. 全量与增量同步使用相同的归属复核规则

## Error Handling

- **重复 pickcode/文件 ID**：抛出 `FastScanUnavailable`，记录明确原因
- **无进展页**：抛出 `FastScanUnavailable`，记录当前偏移与已收数量
- **缺少 pickcode**：抛出 `FastScanUnavailable`
- **STRM 无法解析或归属不符**：保留 STRM 与侧车，记录警告并累计失败
- **STRM 不存在**：视为已删除，继续侧车清理
- **DFS 降级失败**：沿用现有同步失败与跳过清理逻辑

## Test Strategy

### 快速扫描测试

- 页内重复 pickcode
- 跨页重复 pickcode
- 页内与跨页重复文件 ID
- 整页重复旧数据触发无进展
- 缺少 pickcode
- 正常多页合并保持通过
- 异常后 `_iter_root_files` 仍降级 DFS

### 清理归属测试

- 有效 STRM 正常清理
- STRM 指向其他 pickcode 时保留
- STRM 内容无法解析时保留
- STRM 缺失时继续清理侧车
- 全量与增量同步均执行归属复核
- 归属不符时数据库记录保持活跃并累计失败
- 现有扫描失败、取消、路径冲突与清理开关测试保持通过

### 验证命令

```bash
ruff check .
cd combined && python3 -m pytest -q
/tmp/opencode/py314-venv/bin/python -m pytest -q
python3 scripts/check_inline_js.py combined/web/index.html
node scripts/test_frontend.js
```

## References

- 快速扫描现状：`combined/fast_scan.py:128-206`
- STRM 归属校验：`combined/strm_generator.py:248-262`
- 残留清理入口：`combined/strm_generator.py:446-473`
- 上游参考：LitePan `0a5fd497` 的重复页检测与清理前归属复核
