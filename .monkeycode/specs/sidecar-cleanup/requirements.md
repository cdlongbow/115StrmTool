# Requirements Document

## Introduction

本规格描述同步残留清理能力的扩展：网盘源媒体文件确认删除后，在现有 STRM 清理流程中一并清理可明确归属到该媒体的附属文件，减少 NFO、剧照和字幕残留，同时保留共享文件与用户文件。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **STRM**: 指向 115 网盘媒体文件的本地占位文件
- **源媒体文件**: 网盘中生成 STRM 的视频或其他媒体文件
- **附属文件**: 与源媒体文件同目录、可通过严格命名规则关联的 NFO、剧照或字幕文件
- **残留清理**: 全量或增量同步确认网盘文件删除后，删除本地对应 STRM 与合格附属文件的过程
- **清理开关**: `cleanup_deleted_strm` 配置项，默认关闭
- **活跃记录**: 数据库中 `status='active'` 的媒体文件记录
- **共享文件**: 目录级海报、节目 NFO 等无法唯一归属到单个媒体文件的附属文件

## Requirements

### Requirement 1: 清理范围

**User Story:** AS 用户, I want 在网盘媒体文件删除后同步清理其附属文件, so that 本地媒体库不会积累孤立的 NFO、剧照和字幕

#### Acceptance Criteria

1. WHEN 清理开关开启且源媒体文件所在根目录完成扫描, THE System SHALL 在确认该媒体文件已从网盘删除后删除对应 STRM 与合格附属文件
2. WHEN 清理开关关闭, THE System SHALL 保留对应 STRM 与全部附属文件
3. WHEN 附属文件已不存在, THE System SHALL 将该附属文件视为清理成功
4. WHEN 源媒体文件仍存在于网盘, THE System SHALL 保留对应 STRM 与全部附属文件

### Requirement 2: 附属文件识别

**User Story:** AS 用户, I want 系统只清理能明确归属到已删除媒体的文件, so that 共享元数据和用户文件不会被误删

#### Acceptance Criteria

1. WHEN 附属文件与 STRM 主干名完全对应且扩展名为 `.nfo`, THE System SHALL 将其列为清理候选
2. WHEN 附属文件使用 `-thumb`、`-poster`、`-fanart`、`-landscape` 或 `-clearlogo` 后缀且与 STRM 主干名完全对应, THE System SHALL 将其列为清理候选
3. WHEN 字幕文件与 STRM 主干名完全对应或仅增加语言、强制、默认等标记, THE System SHALL 将其列为清理候选
4. WHEN 文件为 `poster.jpg`、`fanart.jpg`、`tvshow.nfo`、`season.nfo` 等目录级共享文件, THE System SHALL 保留该文件
5. WHEN 文件名仅与媒体主干名前缀相似但存在额外片名、年份或其他语义, THE System SHALL 保留该文件

### Requirement 3: 安全保护

**User Story:** AS 用户, I want 清理过程持续验证路径与文件类型, so that 越界路径、链接和其他活跃媒体文件不会受到影响

#### Acceptance Criteria

1. WHEN 清理候选为本轮同步根目录之外的文件, THE System SHALL 保留该候选并记录警告
2. WHEN 清理候选为符号链接或目录, THE System SHALL 保留该候选
3. WHEN 清理候选路径与任一活跃媒体记录路径相同, THE System SHALL 保留该候选
4. WHEN 源媒体根目录扫描失败、超时或未完成, THE System SHALL 保留该根目录下的 STRM 与附属文件
5. WHEN 同步已取消, THE System SHALL 停止后续残留清理

### Requirement 4: 失败与重试

**User Story:** AS 用户, I want 附属文件删除失败时保留重试能力, so that 临时文件占用或权限异常不会造成台账与磁盘状态长期不一致

#### Acceptance Criteria

1. WHEN STRM 删除成功但任一合格附属文件删除失败, THE System SHALL 保留对应媒体记录为活跃状态并在下轮同步重试
2. WHEN 附属文件删除失败, THE System SHALL 增加本轮失败计数并记录失败路径
3. WHEN STRM 删除失败, THE System SHALL 保留对应媒体记录与全部附属文件
4. WHEN 媒体记录重新出现在网盘, THE System SHALL 恢复该记录为活跃状态并保留现有本地文件
5. WHEN 附属文件清理失败后源媒体文件重新出现且本地 STRM 缺失, THE System SHALL 补写缺失的 STRM 并保留现有附属文件

### Requirement 5: 兼容现有迁移

**User Story:** AS 用户, I want 附属文件清理与现有目录迁移共存, so that 改名和移动场景不会出现新的残留或误删

#### Acceptance Criteria

1. WHEN 目录级改名触发整目录迁移, THE System SHALL 继续随目录移动附属文件
2. WHEN 文件级改名未触发整目录迁移, THE System SHALL 保留现有附属文件位置与内容
3. WHEN 迁移目标冲突或迁移失败, THE System SHALL 保留源目录中的附属文件
4. WHEN 清理开关关闭, THE System SHALL 保持现有改名迁移行为

### Requirement 6: 用户说明

**User Story:** AS 用户, I want 管理面板和项目文档说明实际清理范围, so that 我能理解开启开关后的文件删除行为

#### Acceptance Criteria

1. WHEN 用户查看残留清理开关, THE System SHALL 展示该开关会清理 STRM 与可明确归属的 NFO、剧照和字幕
2. WHEN 用户查看增量同步说明, THE System SHALL 说明关闭开关时保留 STRM 与附属文件
3. WHEN 用户查看项目文档, THE System SHALL 说明共享文件和无法明确归属的文件会保留
