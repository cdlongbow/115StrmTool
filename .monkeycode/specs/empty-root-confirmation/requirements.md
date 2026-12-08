# Requirements Document

## Introduction

本规格描述空根删除二次确认机制。开启残留清理后，系统对“扫描成功但文件数为 0”的同步根采用连续两次成功空扫描确认，降低 115 复制、转存或临时列表异常导致本地 STRM 与侧车被误删的风险。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **空根**: 已成功扫描、声明文件总数为 0 的网盘同步根
- **待确认**: 首次空扫描后保留本地文件并记录的中间状态
- **连续空扫描**: 中间没有非空扫描、扫描失败或取消的两轮成功空扫描
- **残留清理**: 删除网盘已不存在文件对应的本地 STRM 与附属文件

## Requirements

### Requirement 1: 首次空根暂缓清理

**User Story:** AS 用户, I want 空目录首次出现时保留本地文件, so that 115 临时空窗不会造成误删

#### Acceptance Criteria

1. WHEN 清理开关开启且同步根首次成功扫描为空, THE System SHALL 保留该根下现有 STRM 与附属文件
2. WHEN 系统保留首次空根文件, THE System SHALL 记录该根的待确认状态
3. WHEN 同步根没有活跃媒体记录, THE System SHALL 直接完成清理且不创建待确认状态

### Requirement 2: 连续第二次空根确认

**User Story:** AS 用户, I want 连续两次空扫描才执行删除, so that 真正清空的目录仍能自动清理

#### Acceptance Criteria

1. WHEN 同步根在本轮已处于待确认状态且本轮再次成功扫描为空, THE System SHALL 执行该根的残留清理
2. WHEN 残留清理完成, THE System SHALL 清除该根的待确认状态
3. WHEN 待确认根本轮扫描为非空, THE System SHALL 清除待确认状态并执行正常同步

### Requirement 3: 异常中断确认

**User Story:** AS 用户, I want 扫描失败或取消打断确认链, so that 不完整扫描不会被当作有效确认

#### Acceptance Criteria

1. WHEN 待确认根本轮扫描失败或超时, THE System SHALL 清除该根的待确认状态并保留本地文件
2. WHEN 同步被取消, THE System SHALL 清除本轮涉及的待确认状态并保留尚未处理的文件
3. WHEN 清理开关关闭, THE System SHALL 保留本地文件并清除该根的待确认状态

### Requirement 4: 全量与增量一致性

**User Story:** AS 用户, I want 全量和增量同步使用相同确认规则, so that 两种同步方式行为一致

#### Acceptance Criteria

1. WHEN 全量同步遇到空根, THE System SHALL 应用首次暂缓与二次确认规则
2. WHEN 增量同步遇到空根, THE System SHALL 应用首次暂缓与二次确认规则
3. WHEN 用户重置同步基线, THE System SHALL 清除全部待确认状态
