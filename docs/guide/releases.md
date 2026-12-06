# 版本与下载

PBCIO 产品版本写在仓库根目录的 `PBCIO_VERSION` 中，可在「设置 → 关于」查看正在运行的值。TSP v0.4.3 是上游基线；它与 PBCIO 版本独立。

| 版本线 | 状态与用途 |
| :--- | :--- |
| PBCIO v1.0.0 | 正式交付目标。正式版本、安装包和说明网站随完整验收发布。 |
| PBCIO `0.1.0-rc` | `custom/quant-workbench` 的开发候选，用于隔离验证。 |
| TSP v0.4.3 | 保留来源、技术契约和兼容记录的上游基线。 |

## 如何下载和核对

从 [PBCIO 仓库 Releases](https://github.com/cliubg/pbcio-panel/releases)选择已发布的 PBCIO 版本，核对操作系统、架构、版本、摘要及兼容说明。当前没有已验收发布的 v1.0.0 安装包。开发版请使用[源码运行步骤](./quick-start.md)。

正式发布记录包含交付范围、数据覆盖与已知限制、升级与恢复入口、制品文件名及校验值。换版本前先核对实际数据根并备份，详见[升级、备份与恢复](./maintenance.md)。

## 变化记录

- `0.1.0-rc.24` 开发候选增加原生关系表的多字段主键与类型校验。曲线、基金经理和持仓先进行影子验证。期货合约上市日期与行情日期分开展示。FRED 的 DEXCHUS 可用美联储同一序列的原始发布补齐延迟日期。PBCIO 的应用内更新检查连接本项目发布记录。
- `0.1.0-rc.23` 恢复原数据源卡片和详情操作。在来源卡片中设置连接、测试、套用和同步。相关更新计划与真实结果在原入口查看。

开发分支在保留 TSP 原页面和配置的基础上增加 PBCIO 导航、跨市场研究、数据源统一入口、研究同步计划、量化接入与页面 AI 上下文。细项及当前未完成验收见[功能与验收范围](./scope.md)。逐次变更可查看[开发分支提交记录](https://github.com/cliubg/pbcio-panel/commits/custom/quant-workbench/)；上游发布史仍由 [Tick Stock Panel 项目](https://github.com/shy3130/tick-stock-panel/releases)保留。
