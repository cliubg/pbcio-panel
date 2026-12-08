# 许可与数据权益

软件组件和市场数据分别核对权利。PBCIO 保留上游作者署名及各组件随附的许可声明；银行工作使用以通过相应用途核验的正式构建为准。

## 代码与组件

| 范围 | 从哪里核对 |
| :--- | :--- |
| TSP 上游与仓库内按 MIT 提供的材料 | [上游项目](https://github.com/shy3130/tick-stock-panel)和[本仓库根许可](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/LICENSE) |
| Tivelo Data、Contracts、Extensions、Market CN、Backtest | 各包下的 `LICENSE`、`LICENSE-MIT` 和 `NOTICE`。已有 MIT 授权持续适用于其所涵盖的材料。另有采用 [PolyForm Noncommercial 许可](https://spdx.org/licenses/PolyForm-Noncommercial-1.0.0.html) 的实现。 |
| 其他依赖和独立资源 | 各锁定版本、发行物及随附的版权和许可声明。VitePress 文档工具与软件发行依赖分开核对。 |

源码快速开始和 macOS 工作台候选使用隔离的工作台依赖。macOS 构建会检查冻结程序及其随附资源，并保存检查记录。含独立研究引擎的构建另行保留 Tivelo 各包及原许可。银行工作版本仍须完成其余软件许可、数据权益和全部功能核验。见[构建和验证](./development.md#构建和验证)。

macOS 工作台在应用包内的 `Contents/Resources/licenses` 提供 Python 运行时及冻结发行包的许可和署名原文。前端生产构建在 `static/third-party` 附带实际使用的 npm 发行包、字体及构建助手原文。两份清单标明发行包版本、原文件出处和校验摘要。原生库内部使用的组件按各自的来源记录继续核对。

工作台通过 TickFlow 官方 HTTP 接口取数，沿用原数据源卡片、端点和凭据。工作台镜像检查 TickFlow Python SDK 的模块与元数据均未被打包。兼容旧独立引擎的开发环境仍可加载其可选 SDK。数据使用、留存和分享权限按服务权益单独核对。 [TickFlow API 文档](https://docs.tickflow.org/zh-Hans/api-reference/introduction)

主程序和引擎通过 `pbcio-host-core` 共用行情规范化、请求节流、市场时间、仓位策略和日线完整性基础实现。分钟成交判定、截面排名、部分绩效统计及参数优化的网格和打分规则也采用可追溯到原 MIT 版本的实现。组件随附 MIT 文本和逐模块来源说明。其余 Tivelo 组件保留原许可并单独核验。[对应上游源码树和许可](https://github.com/cliubg/pbcio-panel/tree/9975dc6a72a614937ca68e3245e8a77385cda067)

主程序提供普通回测、报告留档和旧过滤数据版本回读。市场过滤所需的交易日历以公开休市公告及本地标准日线记录为依据。已发布且包含原始 A 股日 K 和完整累计复权因子的快照，可以由主程序直接读回并运行前后复权回测。独立引擎任务仍需核对相应组件的许可。[回测证据](https://github.com/cliubg/pbcio-panel/blob/custom/quant-workbench/docs/backtest-evidence.md)

研究任务的旧计划、进度、报告和结果 ZIP 由主程序读取与校验。工作台可独立执行本地日K快照计划，依据标准归档派发、保存快照并保留派发回执。独立引擎的计算、快照处理和当前候选随附组件继续按各自许可核查。

## 数据权益

公开页面可访问、API Key 可用和有权在银行工作中使用，是不同条件。按供应商及数据集核对用途、调用额度、历史留存、衍生使用和分享或再分发范围。使用免费来源时也核对其条款。

TickFlow 服务协议允许在合法合规范围内将所获数据用于商业用途，并要求对外转售取得授权。接口调用遵循所在账号的权限和频率。银行内部留存期限与共享范围按所在机构规则及实际数据权益核对。 [TickFlow 服务协议](https://tickflow.org/legal/terms/)

TickFlow 将无密钥历史服务定位为研究学习，服务协议限制大规模抓取。部署前核对银行使用是否覆盖该服务及所需市场，按已开通的接口范围和频率安排回填。行情和三张财务报表使用不同的接口权限。 [服务模式说明](https://docs.tickflow.org/zh-Hans/quickstart)

中债公开表格可用于核对曲线口径、观测日和标准期限。其使用说明对开发演绎产品等用途要求书面申请。银行内部程序取数、留存和发布范围按具体授权单独核对。 [中债使用说明](https://yield.chinabond.com.cn/cbweb-mn/yield_main?locale=CN)

中国外汇交易中心要求按书面许可使用市场数据。收盘汇率、中间价、人民币指数和债券曲线的取数及留存范围以实际获准产品为准。上海黄金交易所对上海金、上海银等交易信息另有授权安排。 [中国货币网信息产品说明](https://www.chinamoney.com.cn/chinese/xxcpjjjsq/) · [上海黄金交易所行情产品服务](https://www.sge.com.cn/sjzx/rzxxs)

Tushare 的个人服务协议及 FRED 的通用服务条款均有限定个人非商业用途的规定。其连接和取数回执不能作为机构使用依据；如已有机构合同，核对它覆盖的数据和用途。部分政府原始数据可直接从发布方读取。见 [Tushare 服务协议](https://tushare.pro/document/1?doc_id=405)、[FRED 条款](https://fred.stlouisfed.org/legal/terms/)、[美联储数据使用说明](https://www.federalreserve.gov/disclaimer.htm)及 [EIA 数据复用说明](https://www.eia.gov/about/copyrights_reuse.php)。

基金电子披露可通过公开 HTTP 接口查询，无需传送凭据。银行内部自动取数、留存与再分发的权限仍待核实。披露规则见[中国证监会资本市场电子化信息披露平台说明](https://www.csrc.gov.cn/csrc/c100028/c1000699/content.shtml)。

研究页面保留数据的来源和口径；项目仓库与公开站点只使用通用说明、合成或经审查可公开的示例。个人凭据、私有策略源码、模型、真实持仓和工作输出留在本机。
