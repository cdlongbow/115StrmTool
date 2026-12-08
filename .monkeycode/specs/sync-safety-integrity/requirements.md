# Requirements Document

## Introduction

本规格描述两项同步安全加固：快速整树扫描识别重复页与无进展页，残留清理前复核本地 STRM 的 pickcode 归属。目标是让不完整扫描自动降级，并阻止清理流程删除内容已被替换或不属于数据库记录的 STRM 与附属文件。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **快速扫描**: 使用递归文件列表与递归目录表的一次性整树扫描
- **重复页**: 包含已见 pickcode 或文件 ID 的文件分页
- **无进展页**: 非空分页中没有带来任何新 pickcode 的分页
- **FastScanUnavailable**: 快速扫描不可用异常，调用方捕获后降级为逐目录 DFS
- **残留清理**: 网盘文件确认删除后删除本地 STRM 与合格附属文件的过程
- **归属复核**: 删除前解析 STRM 内容并核对数据库 pickcode 的过程

## Requirements

### Requirement 1: 快速扫描重复检测

**User Story:** AS 用户, I want 快速扫描拒绝重复数据, so that 分页接口异常不会产生重复文件记录

#### Acceptance Criteria

1. WHEN 同一页出现重复 pickcode, THE System SHALL 抛出 FastScanUnavailable
2. WHEN 跨页出现重复 pickcode, THE System SHALL 抛出 FastScanUnavailable
3. WHEN 同一页或跨页出现重复文件 ID, THE System SHALL 抛出 FastScanUnavailable
4. WHEN 快速扫描抛出 FastScanUnavailable, THE System SHALL 沿用现有逐目录 DFS 降级流程

### Requirement 2: 无进展页检测

**User Story:** AS 用户, I want 快速扫描识别分页停滞, so that 接口重复返回旧页时不会无限循环或接受不完整清单

#### Acceptance Criteria

1. WHEN 非空文件页没有带来任何新 pickcode, THE System SHALL 抛出 FastScanUnavailable
2. WHEN 文件页缺少 pickcode, THE System SHALL 抛出 FastScanUnavailable
3. WHEN 文件页包含新 pickcode 且声明总数一致, THE System SHALL 继续合并分页
4. WHEN 快速扫描正常完成, THE System SHALL 保持现有返回结构与路径映射结果

### Requirement 3: 清理前归属复核

**User Story:** AS 用户, I want 残留清理只删除属于目标记录的 STRM, so that 本地文件被替换后不会被误删

#### Acceptance Criteria

1. WHEN 待清理 STRM 存在, THE System SHALL 在删除前解析文件内容并核对数据库 pickcode
2. WHEN STRM 内容指向其他 pickcode 或无法解析, THE System SHALL 保留 STRM、附属文件和活跃数据库记录
3. WHEN STRM 内容归属匹配, THE System SHALL 继续执行现有 STRM 与附属文件清理
4. WHEN STRM 文件已不存在, THE System SHALL 按现有幂等语义继续清理附属文件
5. WHEN 归属复核失败, THE System SHALL 增加本轮失败计数并记录保留原因

### Requirement 4: 兼容现有安全保护

**User Story:** AS 用户, I want 新校验与现有同步保护共存, so that 取消、扫描失败和路径冲突场景保持安全

#### Acceptance Criteria

1. WHEN 清理开关关闭, THE System SHALL 保留 STRM 与附属文件
2. WHEN 源目录扫描失败、超时或取消, THE System SHALL 保持现有跳过清理行为
3. WHEN 路径越界或发生路径冲突, THE System SHALL 保持现有保护行为
4. WHEN 全量或增量同步执行残留清理, THE System SHALL 使用相同的归属复核规则
