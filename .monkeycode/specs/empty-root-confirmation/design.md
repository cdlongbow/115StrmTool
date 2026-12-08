# 空根删除二次确认

Feature Name: empty-root-confirmation
Updated: 2026-12-08

## Description

在现有残留清理前增加空根确认状态。首次成功空扫描只记录待确认并保留文件；连续第二次成功空扫描才执行清理。非空扫描、扫描失败、取消、关闭清理开关或重置基线都会清除待确认状态。

确认状态持久化在 SQLite，保证程序重启后仍遵循连续确认规则。

## Architecture

```mermaid
flowchart TD
    A["同步根扫描完成"] --> B{"扫描成功且未取消"}
    B -->|否| C["清除待确认并保留文件"]
    B -->|是| D{"文件数大于 0"}
    D -->|是| E["清除待确认并正常同步"]
    D -->|否| F{"存在活跃媒体记录"}
    F -->|否| G["直接完成清理"]
    F -->|是| H{"已处于待确认"}
    H -->|否| I["记录待确认并保留文件"]
    H -->|是| J["执行残留清理"]
    J --> K["清除待确认"]
```

## Components and Interfaces

### Database

新增 `empty_cleanup_pending` 表：

- `root_path TEXT PRIMARY KEY`
- `first_sync_id INTEGER NOT NULL`
- `first_seen_at TEXT DEFAULT (datetime('now','localtime'))`

接口：

- `mark_empty_cleanup_pending(root_path: str, sync_id: int) -> bool`
  - 不存在记录时插入并返回 `True`
  - 已存在时返回 `False`，表示本轮为第二次确认
- `clear_empty_cleanup_pending(root_path: str) -> None`
- `clear_all_empty_cleanup_pending() -> None`
- `get_empty_cleanup_pending(root_path: str) -> Optional[Dict]`

数据库版本升级到 3，迁移函数幂等创建表。`clear_all_files()` 同步清空待确认表。

### StrmGenerator

- 全量同步维护 `failed_roots`，扫描异常时记录失败根
- 增量同步维护 `failed_roots`，扫描异常时记录失败根
- 清理前对每个成功扫描根调用确认逻辑
- 首次空根写入同步备注并跳过该根清理
- 第二次空根执行现有 `_delete_media_files()` 流程
- 非空根、失败根、取消或关闭清理开关时清除待确认

## Data Models

仅新增确认状态表，不改变 `files`、`sync_history` 或配置结构。`cleanup_deleted_strm` 仍为总开关，默认关闭。

## Correctness Properties

1. 首次空根不会删除 STRM 或侧车
2. 只有连续第二次成功空扫描执行删除
3. 非空扫描、失败、取消、关闭开关和重置基线都会打断确认链
4. 全量与增量同步遵循同一规则
5. 无活跃记录的空根直接清理
6. 程序重启后待确认状态仍有效

## Error Handling

- **数据库写入失败**：记录错误并跳过该根清理，保留本地文件
- **扫描失败或超时**：清除待确认并保留文件
- **取消同步**：清除待确认，保持磁盘与数据库一致
- **清理失败**：沿用现有失败计数与活跃记录保留逻辑

## Test Strategy

- 首次空根保留文件并创建待确认
- 第二次空根执行清理并清除待确认
- 非空根清除待确认
- 扫描失败打断确认
- 取消同步清除待确认
- 清理开关关闭时清除待确认
- 全量与增量同步行为一致
- 重置基线清空待确认
- 数据库迁移与幂等重开

## References

- 当前全量清理：`combined/strm_generator.py:975-1000`
- 当前增量清理：`combined/strm_generator.py:1307-1335`
- 上游参考：115-station PR #7 的空/不完整目录暂缓清理
