# Requirements Document

## Introduction

本规格描述播放日志的 30 秒固定窗口去重。系统对同一播放链路、同一事件、同一媒体标识和同一客户端 IP 的高频 INFO/DEBUG 日志限频输出，保留 WARNING/ERROR、限频、安全门禁与终态失败日志。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **播放日志**: 跳转签发、缓存命中、直连下发、流代理重试与续传等运行日志
- **固定窗口**: 从首次输出开始计时 30 秒，窗口内重复事件被抑制
- **媒体标识**: 跳转链路使用 pickcode，代理链路优先使用 pickcode，缺失时回退 item_id
- **客户端 IP**: 日志与缓存用途的客户端地址，支持代理内部头传播

## Requirements

### Requirement 1: 固定窗口去重

**User Story:** AS 用户, I want 高频播放日志按 30 秒窗口合并, so that 起播探测和 Range 重连不会刷屏

#### Acceptance Criteria

1. WHEN 同一播放事件键首次出现, THE System SHALL 输出该日志
2. WHEN 同一播放事件键在 30 秒内重复出现, THE System SHALL 抑制重复日志
3. WHEN 同一播放事件键在 30 秒后再次出现, THE System SHALL 再次输出该日志
4. WHEN 同一键持续触发, THE System SHALL 每个固定窗口最多输出一次

### Requirement 2: 键隔离

**User Story:** AS 用户, I want 不同媒体、客户端和事件分别统计, so that 去重不会掩盖真实播放行为

#### Acceptance Criteria

1. WHEN 媒体标识不同, THE System SHALL 分别输出日志
2. WHEN 客户端 IP 不同, THE System SHALL 分别输出日志
3. WHEN 事件类型不同, THE System SHALL 分别输出日志
4. WHEN 代理链路缺少 pickcode, THE System SHALL 使用 item_id 作为媒体标识

### Requirement 3: 日志保留策略

**User Story:** AS 用户, I want 错误和关键状态日志完整保留, so that 排障信息不会因去重而丢失

#### Acceptance Criteria

1. WHEN 日志级别为 WARNING 或 ERROR, THE System SHALL 保留该日志
2. WHEN 发生限频、安全门禁拒绝、重连耗尽或续传失败, THE System SHALL 保留该日志
3. WHEN 播放诊断开关关闭, THE System SHALL 保持现有诊断日志关闭行为
4. WHEN 播放诊断开关开启, THE System SHALL 对高频诊断日志应用窗口去重

### Requirement 4: 代理链路标识

**User Story:** AS 用户, I want 流代理将客户端 IP 传给跳转服务, so that 跳转服务按真实客户端维度去重

#### Acceptance Criteria

1. WHEN 流代理请求跳转服务, THE System SHALL 附加 `X-STRM-Client-IP`
2. WHEN 跳转服务收到来自回环地址的 `X-STRM-Client-IP`, THE System SHALL 优先使用该地址作为日志客户端 IP
3. WHEN System 向 115 CDN 发起取流请求, THE System SHALL 保持现有安全请求头白名单

### Requirement 5: 资源边界

**User Story:** AS 用户, I want 去重状态有界且随服务释放, so that 长时间运行不会持续占用内存

#### Acceptance Criteria

1. THE System SHALL 为每条播放链路维护最多 4096 个去重键
2. WHEN 去重键超过容量上限, THE System SHALL 按 LRU 淘汰最久未使用项
3. WHEN 服务关闭, THE System SHALL 清空对应去重状态
