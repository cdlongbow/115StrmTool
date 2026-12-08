# 附属文件残留清理

Feature Name: sidecar-cleanup
Updated: 2026-12-08

## Description

在现有全量与增量同步的残留清理入口中，删除网盘已确认不存在的本地 STRM 后，继续删除可通过严格命名规则归属到该媒体的 NFO、剧照和字幕。清理复用 `cleanup_deleted_strm` 开关与现有扫描成功、取消、路径冲突保护，不引入新的配置项或数据库表。

本设计采用精确后缀与主干名匹配，避免按目录扩展名批量删除。目录级共享图片、节目或剧集 NFO、符号链接、目录、越界路径以及与其他活跃媒体记录冲突的候选文件均保留。

## Architecture

```mermaid
flowchart TD
    A["全量或增量同步完成根目录扫描"] --> B{"清理开关开启且未取消"}
    B -->|否| C["保留 STRM 与附属文件"]
    B -->|是| D{"媒体文件已从网盘消失"}
    D -->|否| C
    D -->|是| E["删除 STRM"]
    E --> F{"STRM 删除成功"}
    F -->|否| G["保留活跃记录并累计失败"]
    F -->|是| H["生成严格匹配的附属文件候选"]
    H --> I["验证 containment、文件类型与活跃路径冲突"]
    I --> J["删除合格附属文件"]
    J --> K{"全部删除成功"}
    K -->|是| L["媒体记录标记为 deleted"]
    K -->|否| G
```

全量同步与增量同步继续使用各自的删除候选筛选逻辑，统一调用新的媒体清理方法。附属文件清理在数据库标记删除前完成，删除过程保持幂等：文件不存在视为成功，附属文件删除失败时保留活跃媒体记录供下一轮重试；增量同步发现活跃记录对应的 STRM 缺失时会自动补写。

## Components and Interfaces

### StrmGenerator

- `_delete_media_files(strm_path: Path, file_name: str = "") -> bool`
  - 删除 STRM 与合格附属文件
  - 全部成功或文件已不存在时返回 `True`
  - 任一步删除失败时返回 `False`
- `_iter_sidecar_candidates(strm_path: Path, file_name: str = "") -> Iterator[Path]`
  - 按 STRM 主干名和原始媒体文件名生成候选
  - 仅产出同目录下的精确 NFO、剧照与字幕候选
  - 对候选去重并保留大小写安全
- `_is_sidecar_candidate(path: Path, bases: set) -> bool`
  - 校验文件名是否符合允许的主干名与后缀组合
  - 字幕允许语言、强制、默认等标记段
- `_delete_sidecar_file(path: Path) -> bool`
  - 执行 containment、符号链接、普通文件与活跃路径冲突检查
  - 删除文件并返回结果

调用点：

- 全量同步：`combined/strm_generator.py:862-869`
- 增量同步：`combined/strm_generator.py:1189-1196`
- 增量同步未变更分支：检测活跃记录对应的 STRM 缺失并补写，覆盖附属文件清理失败后源文件重新出现的情况

### Database

- `has_active_file_at_path(local_path: str) -> bool`
  - 查询是否存在 `status='active'` 且 `local_strm_path` 完全相同的记录
  - 用于避免把其他活跃媒体文件当作附属文件删除

### 管理面板与文档

- 更新残留清理开关的标签、提示与增量同步说明
- 更新 README、接口文档与 TODO，说明清理范围与保留策略

## Data Models

本功能复用现有 `files` 表，不新增数据库表或配置字段。

- `files.local_strm_path`：参与活跃路径冲突检查
- `files.status`：删除全部成功后标记为 `deleted`
- `cleanup_deleted_strm`：控制 STRM 与附属文件清理，默认 `false`

## Correctness Properties

1. 仅当源媒体根目录扫描成功、清理开关开启且同步未取消时，才执行删除
2. 附属文件候选必须与 STRM 主干名或原始媒体文件名精确对应
3. 目录级共享文件与未知文件保持原样
4. 删除候选必须位于本轮同步根目录内，且为普通文件
5. 符号链接、目录和活跃媒体路径冲突候选保持原样
6. STRM 与附属文件全部删除成功后，媒体记录才标记为 `deleted`
7. 任一删除失败时，媒体记录保持 `active`，下一轮同步可继续重试
8. 文件不存在视为成功，重复执行结果保持一致

## Error Handling

- **路径越界**：跳过候选并记录警告，不删除文件
- **符号链接或目录**：跳过候选并记录调试日志
- **活跃路径冲突**：跳过候选并记录警告
- **文件不存在**：视为成功
- **权限或占用导致删除失败**：返回失败，保留活跃记录并累计失败计数
- **目录扫描失败或超时**：沿用现有根目录保护，跳过该根目录的残留清理
- **同步取消**：停止后续清理，保留尚未处理的文件

## Test Strategy

### 单元测试

- 全量同步删除 STRM 时连带删除同名 NFO
- 增量同步删除 STRM 时连带删除 `-thumb`、`-poster` 等剧照
- 字幕精确匹配与语言标记匹配
- 前缀相似文件保留，例如 `movie.2020.nfo`
- 目录级 `poster.jpg`、`fanart.jpg`、`tvshow.nfo`、`season.nfo` 保留
- 清理开关关闭时 STRM 与附属文件均保留
- 符号链接、目录和越界路径保留
- 活跃媒体路径冲突保留
- STRM 删除失败时附属文件保留
- 附属文件删除失败时媒体记录保持活跃
- 附属文件不存在时清理成功
- 扫描失败、超时和取消场景不执行附属文件清理

### 回归测试

- 目录级改名继续移动侧车文件
- 目标冲突与部分改名回退场景保持原行为
- pickcode 重新出现时记录恢复为活跃
- 全量与增量同步历史计数保持兼容

### 验证命令

```bash
ruff check .
cd combined && python3 -m pytest -q
python3 scripts/check_inline_js.py combined/web/index.html
node scripts/test_frontend.js
```

## References

- DDSRem `b69861b3`：孤立刮削产物清理与共享图片保护
  - https://github.com/DDSRem-Dev/MoviePilot-Plugins/commit/b69861b3
- 115-station `1c0bc940`：删除 STRM 时连带清理集 NFO 与剧照
  - https://github.com/pancras-loe/115-station/commit/1c0bc940
- 115-station `removeStrmCompanions`：精确后缀与网盘镜像冲突保护
  - https://raw.githubusercontent.com/pancras-loe/115-station/1c0bc9408933f4e35e8ad9f50016979e30b14f6c/internal/api/orgstrm.go
- 现有清理入口：`combined/strm_generator.py:421-543`、`combined/strm_generator.py:857-869`、`combined/strm_generator.py:1178-1196`
