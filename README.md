# PBCIO 私人银行投研工作台

PBCIO 把市场研究、资产比较、策略检验和数据更新放在同一套本地工作台。它基于 TSP v0.4.3，保留现有 A 股、回测和监控功能，再将股票、债券、外汇、商品和境内公募基金纳入统一的入口。当前交付主线是本地 Web 服务加浏览器使用，后端、数据目录、自选和策略台账由同一本地服务管理。macOS DMG、签名、公证、Gatekeeper 和 PyInstaller 属于后续低优先级桌面包装 backlog。

**当前源码/Web 版本 0.2.39。已有桌面制品属于历史或后续包装范围。** 0.2.39 集成批二与稳定化：样例页提示闪现与指标卡空白修复、商品研究页结构对齐、外汇与商品序列目录回执与默认计划、低频财务与龙虎榜自动排期并退役 kline_ext、样例包来源许可分类、写锁分区并发竞态修复、指数估值与中债美债默认更新计划、港股同步防御修复。0.2.38 的指数覆盖地图新增发布日期新鲜度：相对覆盖基准日把目录格子标成最新、滞后或陈旧，并用“发布新鲜度”指标卡汇总；历史覆盖仍保留实际数量和截止日，来源健康和任务入口继续并列显示。0.2.37 的来源健康层、0.2.36 的区间空态修正、0.2.35 的来源健康回执、0.2.34 的跨市场质量、0.2.33 的来源闭环、0.2.32 的输入状态、0.2.31 的来源状态卡、0.2.30 的六卡总览、0.2.29 的情绪 × 估值联合象限、0.2.28 的区间覆盖诊断、0.2.27 的覆盖兜底、0.2.26 的 PE 估值分位、0.2.25 的成分结构快照、0.2.24 的滚动相关与 Beta、0.2.23 的持有期收益分布、0.2.22 的相关性热力矩阵、0.2.21 的回撤修复、0.2.20 的月度超额、0.2.19 的月度季节性和 0.2.18 的指数区间空态修复继续保留。六套本机策略继续在同一后台跟踪；美股个股仍不在本版，v1.0.0 为后续完整目标。[安装与首次运行](docs/guide/quick-start.md) · [使用指南](docs/guide/navigation.md) · [版本与发布状态](docs/guide/releases.md)

## 你可以在这里做什么

| 工作领域 | 用途 |
| :--- | :--- |
| 总览 | 查看市场环境、异动，以及研究与更新任务的最新状态 |
| 资产研究 | 研究 A 股和美股个股、跨市场指数、股指期货贴水、债券曲线与信用利差、外汇、商品及公募基金 |
| 策略研究 | 保留因子、回测、监控与模拟功能；六套本机策略在同一视图中比较状态、数据截止、信号和风险 |
| 数据管理 | 从原 TSP 数据源面板配置、测试、选择和同步来源，维护增量任务与回执 |

研究页面展示适用的来源、日期、单位和价格口径。AI 助手可基于当前对象和同一数据快照回答问题，适用动作沿用工作台确认设置。覆盖范围和验收状态见[功能与验收范围](docs/guide/scope.md)。

从「设置 → 数据源」可以在证监会基金电子披露卡片里测试连接、同步指定估值日或基金份额，并管理定时更新。任务回执列出披露数量、入库数量和待核记录。见[公募净值同步](docs/guide/funds.md#从电子披露同步净值)。

## 快速开始

当前主线从源码启动本地 Web 服务，并用浏览器访问 `http://127.0.0.1:3018`。需要 Python 3.11 或以上、Node.js 20 或以上、uv 和 pnpm 9。macOS 安装包及桌面签名流程属于后续 backlog；历史制品见[版本与下载](docs/guide/releases.md)。

```bash
git clone https://github.com/cliubg/pbcio-panel.git
cd pbcio-panel/frontend
pnpm install --frozen-lockfile
pnpm build
cd ../backend
uv sync --frozen --no-default-groups
DATA_DIR="$HOME/pbcio-data" uv run --no-sync python -m uvicorn app.main:app --host 127.0.0.1 --port 3018
```

Git 克隆遇到网络错误时，可[下载 `main` 源码 ZIP](https://codeload.github.com/cliubg/pbcio-panel/zip/refs/heads/main)。解压后进入 `frontend`，继续构建和启动步骤。

打开 [本机工作台](http://127.0.0.1:3018)。首次样本研究不需要配置 AI，也不强制先配置 Key；公开历史示例可查看。后端内置的离线样本 API 已接入「数据管理 → 样例数据」入口页，可直接查看样例数据集清单。需要自定义数据时，再从「设置 → 数据源」打开来源卡片，保存配置并测试连接；同步一段历史后，在对应研究页查看结果。端口、首次配置和现有数据说明见[安装与首次运行](docs/guide/quick-start.md)。银行工作使用请先核对[许可与数据权益](docs/guide/licenses.md)。

macOS 候选镜像、DMG、签名、公证和 Gatekeeper 检查属于后续低优先级桌面包装 backlog，可参见[构建工作台候选](docs/guide/development.md#构建和验证)。当前交付主线是源码启动本地 Web 服务并用浏览器访问；Windows、Linux 源码命令仅作为环境说明，不代表桌面打包或多用户产品承诺。

## 文档

| 任务 | 入口 |
| :--- | :--- |
| 找到以前的页面，开始一次研究 | [导航与常用流程](docs/guide/navigation.md) · [功能范围](docs/guide/scope.md) |
| 研究市场和标的 | [股票与财报](docs/guide/stocks.md) · [指数和基差](docs/guide/indices.md) · [债券、汇率与商品](docs/guide/multi-asset.md) · [公募基金](docs/guide/funds.md) |
| 回放、跟踪和使用 AI | [策略研究](docs/guide/strategies.md) · [AI 助手](docs/guide/ai.md) |
| 管理数据和日常更新 | [配置数据源](docs/guide/data-sources.md) · [同步与自动更新](docs/guide/updates.md) · [运行配置](docs/guide/configuration.md) |
| 安装、维护与排查 | [升级、备份与恢复](docs/guide/maintenance.md) · [常见问题](docs/guide/faq.md) · [版本与下载](docs/guide/releases.md) |
| 开发与扩展 | [架构与开发](docs/guide/development.md) · [现行技术契约](docs/README.md) · [贡献指南](CONTRIBUTING.md) |

## 独立说明网站

说明网站由 `docs/guide/` 的同一套文档生成，提供目录和中文搜索。在仓库根目录运行以下命令可本机预览。

```bash
cd docs
pnpm install --frozen-lockfile
pnpm build
pnpm check
pnpm preview
```

打开终端显示的本机地址，路径为 `/pbcio-panel/`。默认预览入口为 [http://127.0.0.1:4173/pbcio-panel/](http://127.0.0.1:4173/pbcio-panel/)。公开说明站随正式版发布，进度见[版本与发布状态](docs/guide/releases.md)。

<a id="license"></a>

## 上游、许可与数据权益

PBCIO 基于 [Tick Stock Panel](https://github.com/shy3130/tick-stock-panel)，保留上游作者署名、版权和许可。根目录 [LICENSE](LICENSE) 以及各组件的 `LICENSE`、`LICENSE-MIT`、`NOTICE` 适用于各自对应范围。Tivelo 含非商业许可组件，候选版的银行工作用途仍待核验。见[许可与数据权益](docs/guide/licenses.md)。

公开仓库提供通用源码、测试和文档。密钥、私有策略、训练模型、真实持仓及研究记录保存在使用者的运行环境。数据源的调用、留存与使用遵循各提供方的授权范围。
