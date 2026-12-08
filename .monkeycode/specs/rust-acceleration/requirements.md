# Requirements Document

## Introduction

本规格描述恢复 `full_strm_sync 0.1.6` Rust 加速的可选集成。Rust 负责对扫描到的媒体文件进行分类并返回结果，Python 继续负责 STRM 写盘、附属文件下载、数据库写入、清理、改名迁移与同步统计，确保加速路径与纯 Python 路径的磁盘和数据库状态一致。

## Glossary

- **System**: 115 网盘 STRM 生成与 302 工具
- **Rust 加速**: 使用 `full_strm_sync.Processor` 对文件批次进行分类的处理方式
- **Processor**: `full_strm_sync 0.1.6` 提供的批次处理器
- **STRM 结果**: `PackedResult.strm_results` 中描述应生成 STRM 的媒体文件
- **附属下载结果**: `PackedResult.download_results` 中描述应下载的附属文件
- **跳过结果**: `PackedResult.skip_results` 中描述按规则跳过的文件
- **失败结果**: `PackedResult.fail_results` 中描述处理失败的文件
- **回填**: Rust 不可用、批处理失败或单文件未成功时，由 Python 执行原有 STRM 生成流程
- **Rust 开关**: `p115.use_rust` 配置项，默认关闭

## Requirements

### Requirement 1: 可选启用

**User Story:** AS 用户, I want 在管理面板选择是否启用 Rust 加速, so that 我可以按机器性能和媒体库规模选择生成方式

#### Acceptance Criteria

1. THE System SHALL 提供默认关闭的 Rust 加速开关
2. WHEN 用户保存 Rust 开关, THE System SHALL 将配置值写入 `p115.use_rust`
3. WHEN 用户启动全量或增量同步, THE System SHALL 将保存的 Rust 开关值传入同步生成器
4. WHEN Rust 开关关闭, THE System SHALL 使用现有纯 Python 生成路径

### Requirement 2: 0.1.6 配置契约

**User Story:** AS 用户, I want Rust 处理器使用完整的 0.1.6 配置, so that 处理器可以正确初始化并执行分类

#### Acceptance Criteria

1. WHEN System 初始化 Rust 处理器, THE System SHALL 提供 `pan_transfer_enabled`、`pan_transfer_paths`、`auto_download_mediainfo`、`rmt_mediaext_set`、`download_mediaext_set`、`strm_generate_blacklist`、`mediainfo_download_whitelist`、`mediainfo_download_blacklist`、`full_sync_min_file_size` 和 `pan_media_dir` 十个字段
2. WHEN 媒体后缀、附属下载后缀或附属下载开关变化, THE System SHALL 重建 Rust 处理器
3. WHEN System 处理多个路径映射, THE System SHALL 保持 Python 路径映射与 containment 校验的最终决定权

### Requirement 3: 批次输入与结果消费

**User Story:** AS 用户, I want Rust 结果正确转换为本地 STRM, so that 启用加速后媒体文件仍能正常生成

#### Acceptance Criteria

1. WHEN System 提交 Rust 批次, THE System SHALL 将文件大小归一化为非负 `u64` 或空值
2. WHEN Rust 返回 STRM 结果, THE System SHALL 按网盘路径映射到本地路径并调用 Python STRM 写盘逻辑
3. WHEN Rust 返回失败、跳过或未覆盖的媒体候选, THE System SHALL 使用 Python 回填该候选
4. WHEN 扫描到附属文件, THE System SHALL 继续使用现有 Python 附属下载逻辑
5. WHEN Rust 结果顺序与输入顺序不同, THE System SHALL 按网盘路径或 pickcode 匹配文件

### Requirement 4: 磁盘与数据库一致性

**User Story:** AS 用户, I want 数据库只记录成功落盘的 STRM, so that 媒体库不会出现指向不存在文件的记录

#### Acceptance Criteria

1. WHEN STRM 写盘成功, THE System SHALL 允许对应媒体记录写入数据库
2. WHEN STRM 写盘失败, THE System SHALL 保留旧数据库记录并累计失败数
3. WHEN 同步被取消, THE System SHALL 保持已处理文件、数据库记录与同步历史终态一致
4. WHEN 全量或增量同步完成, THE System SHALL 使新增、变更、失败与删除统计反映最终写盘结果

### Requirement 5: 失败回退

**User Story:** AS 用户, I want Rust 模块不可用时自动回退, so that 同步功能在缺轮包或版本异常时仍可继续

#### Acceptance Criteria

1. WHEN `full_strm_sync` 模块缺失, THE System SHALL 关闭本轮 Rust 加速并使用 Python 完成同步
2. WHEN Rust 处理器初始化失败, THE System SHALL 记录原因并使用 Python 完成同步
3. WHEN Rust 批处理抛出异常, THE System SHALL 使用 Python 回填全部候选
4. WHEN Python 回填失败, THE System SHALL 将对应路径计入失败并保留数据库一致性

### Requirement 6: 真实轮包验证

**User Story:** AS 开发者, I want CI 使用真实 cp312/cp314 轮包验证契约, so that 二进制接口变化可以在发布前被发现

#### Acceptance Criteria

1. WHEN System 安装 Python 3.14 开发环境, THE System SHALL 从仓库 wheels 安装兼容的 `full_strm_sync 0.1.6`
2. WHEN CI 执行真实 SDK 契约检查, THE System SHALL 校验 Rust 模块版本、十字段配置、批次输入和四类结果
3. WHEN Rust 模块缺失或版本不符, THE System SHALL 使契约检查失败
4. WHEN System 构建 Windows 冻结 exe, THE System SHALL 验证 Rust 模块可导入并完成契约调用
