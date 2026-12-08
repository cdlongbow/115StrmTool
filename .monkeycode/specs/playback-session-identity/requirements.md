# Requirements Document

## Introduction

本规格描述多端播放的会话识别升级。系统在现有 `pickcode + UA` 缓存与并发判断基础上引入稳定设备会话标识，使同一 UA 的不同设备能够触发独立副本，同时让同一设备的重连与续取继续复用缓存。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **UA**: 播放器或 Emby 服务的 User-Agent
- **设备会话**: 由设备 ID 或客户端 IP 标识的播放端
- **会话键**: 设备会话与 UA 组合形成的缓存和并发隔离键
- **多端播放**: 同一文件被多个播放会话同时访问时创建 115 副本

## Requirements

### Requirement 1: 设备会话识别

**User Story:** AS 用户, I want 同 UA 的不同设备被识别为不同会话, so that 多端播放能够正确创建副本

#### Acceptance Criteria

1. WHEN 请求包含 `X-Emby-Device-Id` 或 `X-Device-ID`, THE System SHALL 使用该值作为设备会话标识
2. WHEN 请求包含代理注入的 `X-STRM-Session-Id`, THE System SHALL 优先使用该值作为设备会话标识
3. WHEN 请求缺少设备标识, THE System SHALL 使用客户端 IP 作为回退标识
4. WHEN System 构造会话键, THE System SHALL 同时包含设备会话标识与 UA

### Requirement 2: 缓存与并发行为

**User Story:** AS 用户, I want 同一设备复用缓存且不同设备独立回源, so that 重连保持稳定并支持同 UA 多端播放

#### Acceptance Criteria

1. WHEN 同一设备会话与 UA 再次请求同一 pickcode, THE System SHALL 复用已有直链缓存
2. WHEN 不同设备会话使用相同 UA 请求同一 pickcode, THE System SHALL 为该会话创建独立副本
3. WHEN 不同设备会话并发请求同一 pickcode, THE System SHALL 将并发识别从 UA 维度升级为会话维度
4. WHEN 多端播放开关关闭, THE System SHALL 保持原有单会话行为

### Requirement 3: 流代理集成

**User Story:** AS 用户, I want 流代理模式将设备会话传给跳转服务, so that 代理链路与 302 直链使用一致识别规则

#### Acceptance Criteria

1. WHEN 流代理解析 STRM 跳转地址, THE System SHALL 生成 `X-STRM-Session-Id` 并附加到跳转服务请求
2. WHEN System 向 115 CDN 发起取流请求, THE System SHALL 保持现有安全请求头白名单
3. WHEN System 记录播放诊断, THE System SHALL 使用会话摘要并保留直链脱敏

### Requirement 4: 副本清理窗口

**User Story:** AS 用户, I want 副本在播放端开始拉流后仍保持可用, so that 短清理窗口不会造成第二端间歇性失败

#### Acceptance Criteria

1. WHEN 多端播放副本取址完成, THE System SHALL 至少保留 30 秒再清理
2. WHEN 同一副本在清理完成前再次被调度, THE System SHALL 保持仅一个清理任务
3. WHEN 副本清理失败, THE System SHALL 记录警告并保持现有容错行为
