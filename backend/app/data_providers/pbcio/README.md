# PBCIO 研究数据源契约

平台负责配置、持久化、任务检查点、重试队列和覆盖率。这里的适配器只负责有界只读取数和标准化，不创建调度，不自动购买权益。

```python
from app.data_providers.pbcio import create_provider, provider_specs

source = create_provider("yahoo", {"workers": 2, "timeout": 20, "retries": 1})
result = source.fetch("daily", {
    "symbols": ["EXAMPLE.US"],
    "start_date": "2025-12-01", "end_date": "2026-12-04",
})
# result.rows / result.source / result.metadata
```

`provider_specs()` 返回 `name/display_name/description/datasets/config_fields`。
每个配置字段包含 `name/label/secret/required/default`。凭据可配置为字段值、`字段_env` 或 `字段_keychain_service/字段_keychain_account`。
配置值与真实业务数据不应进入公共仓库。远程 MCP 凭据可只引用已授权私有配置的路径和指定 server，不复制认证头。

## 共用语义

- `symbol` 为平台实体代码，`native_symbol` 保留上游代码。`date` 为源方实际交易日、净值日或观察日，使用 ISO 日期。公告与报告期分开保存。
- 日线字段为 `open/high/low/close/volume/amount/currency/market/price_basis`。源未提供的字段保留 `None`。指数点位不是可交易 ETF 价格，收盘历史不能补造开高低。
- 宏观和曲线字段为 `value/unit/frequency`。曲线再带 `term_years/curve_provider/rating/yield_type`。百分数收益率只在明确标注的源边界除以 100，标准曲线 `unit=ratio`。
- 每行 `source` 与 `source_url` 保留来源。财报、曲线、多次公告等使用 `record_id` 区分报告期、备案、期限、修订，不只按日期去重。
- `FetchResult.metadata` 可含 `earliest_date/observed_until/coverage_count/failed_symbols/partial/symbol_metadata`。空结果不证明指定窗口完整。原始最新日与请求结束日不同必须保留。
- `FetchResult.entity_metadata` 记录发布标的各自的观察范围与来源回执。SEC 批次用它保留所属发行人的三表覆盖和原披露链接。同一批次的失败清单仍在任务回执查询。
- `SourceError.category` 区分网络、限流、缺权、额度、日期、单位、身份、分页等错误。异常不回显认证头、响应正文或含密钥 URL。HTTPX 日志最低为 WARNING，避免 INFO URL 泄漏。
- Yahoo、Alpaca、恒生、TickFlow 日线最多每批 25 个代码。各标的失败分别记录，成功结果保留。分页、请求超时、重试和各源最小请求间隔均有界。应用仍需协调跨进程、跨来源账户的总额度。

## 来源与数据集

| provider | 数据集 | 核心边界 |
|---|---|---|
| nasdaq | catalog, trading_status, daily | 官方挂牌目录、当前停牌RSS及网站历史报价。日线起止日期须 ISO，最多每批25证券、每证券5000条，核对响应代码及总行数。股票历史复权口径未明时标 source_adjustment_basis_unverified。目录剔除已证实非普通证券，未定型继续保留报告。 |
| sec | catalog, company_profiles, financials, filings | EDGAR submissions 与 companyfacts，US GAAP/IFRS。档案、财报和申报最多每批 25 个代码。每家保留单独的发行人和报表覆盖。访问拒绝或限流时停止剩余标的。catalog 用于定位发行人，市场覆盖以挂牌目录为分母。旧 CIK 候选须经 SEC 当前证券列表核实。 |
| tushare | catalog, daily, fund_profiles, fund_managers, fund_nav, fund_dividends, fund_holdings, fund_assets, adj_factor, futures_contracts, futures_daily, price_limits, yield_curve, series, etf_profiles | 所有接口按现有真实权益查询。官方接口存在不等于账户有权。标准化保留原字段。 |
| csrc_eid | fund_nav, fund_money_yield, fund_filings, fund_profiles, fund_managers | 公告保留送出日、上传日、基金主代码、公告编号与原文。概要逐份额核对代码与送出日。经理任职日期未披露或有后续变更公告时，保留待核实记录。 |
| cffex | futures_daily | 中金所公开日统计。按文件中的实际交易日读取 IF、IH、IC、IM 的真实合约，保留收盘价与结算价。最多一次请求区间 31 个自然日。 |
| alpaca | daily | 现有 Key 的 IEX/SIP 权益，明确 feed、交易所时区和复权设置。 |
| yahoo | catalog, daily, series | 原美股、原指数、ICE DXY。规范版本 `yahoo-daily-v2`，默认 OHLC 已拆股调整；`adjusted` 再含分红调整。保留 `raw_quote_ohlc` 及其口径。firstTradeDate 是源方首交易日元数据，不能单独当官方 IPO 确认。 |
| fred | catalog, series, daily | FRED 原序列，DEXCHUS 为纽约时点美元人民币，不是中间价。Brent 官方 ID 为 DCOILBRENTEU。daily 只接受官方元数据明确 units=Index、frequency_short=D 的指数，保留收盘、开高低留空。Nasdaq 美国基准11行业的回报版本未明时标 index_return_basis_unverified。HXC.US 固定映射同原中国金龙 NASDAQHXC，保留 price_index；不把其他指数替成金龙。 |
| treasury | catalog, yield_curve, series | 美国财政部逐日平价收益率曲线，标准值 ratio，非债券价格或总回报。 |
| chinabond | catalog, yield_curve, series | 中债公开国债、AAA 中票与 AAA 银行普通债到期曲线。旧单日查询保留。起止日期走原历史表，单次请求最多 366 个自然日，超出按不重叠区间分段。回执使用实际观测范围和各曲线日期数。 显式使用 `CHINABOND_CDB.CN` 时取中债列出的国开债到期曲线年度工作簿。保留编制方原期限与 0 日曲线端点，按实际工作簿日期过滤，并列明未取得的年度。旧 `CFETS_CDB.CN` 口径保留。 |
| chinamoney | catalog, yield_curve, series | CFETS 国债、国开、多评级信用曲线，人民币指数、中间价。CFETS 与中债采用不同 symbol，禁止混用编制方。 |
| choice | daily, series, yield_curve, fund_profiles, fund_managers, bond_profiles | 已有 EMQuantAPI SDK 隔离子进程，只读白名单和显式指标映射。ForceLogin=0，不顶掉在用登录。 |
| eastmoney | fund_classifications, fund_holdings, fund_assets, fund_filings | 分类直接读取公布字段，未按名称猜分类；持仓是公开十大股票，规模为源方明确标注亿元的净资产；公告保留原文/PDF。 |
| shenwan | catalog, daily | 申万官网当前一级、二级行业目录和历史，已核 31+124 个指数。量额标准字段待单位核实，原值仍保存。原生 curl 传输继续验证 TLS，不关闭证书校验。 |
| hsi | catalog, daily, series | 恒生官方香港挂牌 PI 指数目录。默认排除总回报指数，公开滚动五年日收盘，标准 OHLC 只有 close。可按 catalog 返回 symbol 或数值 native_symbol 查询。 |
| tickflow_free | catalog, daily | 免 Key 官方历史备源，美股/港股日线，按原标的和当地交易日。默认显式 adjust=none；成交量额未核单位时仅存 source_volume/source_amount，未套 A 股倍率。境内 ETF 目录要求原记录 type=etf，operation_type 来自该明确字段。 |
| ifind | capabilities, daily, bond_profiles, bond_valuation, fund_profiles, fund_nav, series | 已有远程 MCP，初始化与工具发现可独立检查。业务返回 code=1 但正文说额度耗尽时抛 quota；历史参数仍写最新时抛 date_contract。个券来源明确标注的估值日、编制方、计价币种、到期收益率和剩余年限才能用于利差。同券同来源的档案可补入已生效的票息类型和含权状态。原始收益率和来源字段保留。 |
| csi | index_constituents | 中证官方当前成分 XLS，核验文件内部日期、指数身份、交易所、唯一成分和 300/500/1000 实际行数。只证明观察日截面，不推定单券加入生效日。 |
| sina | catalog, daily | LOF 运作类型来自公开分类节点，计数与返回不符明确 partial。美股日线为原价，不施加前后复权；按证券隔离失败，保留原四价和金额原值，金额单位未核则标准amount留空。 |

## 重点调用

### 境内公募

- `tushare/fund_profiles` 默认分别查询 E、O 市场；`status=L` 是源方状态。已发现部分记录含未来成立日，保留 `source_reported_status/temporal_status/temporal_as_of`，消费层按 as-of 筛选。
- `market=CN` 表示资产地域，原始登记市场单独保留 `fund_market/source_market=E/O`，不覆盖或推断份额/通道关联。
- `tushare/fund_managers` 保留公告日、开始/结束任职日及未来生效状态。原接口未提供原公告 URL、主基金 ID 或可靠的跨公司同名个人 ID，不推定这些字段。
- `tushare/fund_nav` 支持 `symbol/start_date/end_date`，也支持 `date` 映射 `nav_date` 做全市场日批，`market=E/O` 可分开，自动 2,000 行分页。`net_asset` 原值单位未在官方页面明确，不猜换算。NAV 未有币种列时 `currency=None/unit=source_currency/share`，可传已核实 `currency`。
- 证监会净值同步可选读取本机数据根的 `pbcio/csrc_fund_nav_registrations.json`。核验文件版本为 `schema_version: 1`，`registrations` 逐项保存披露 `fund_id`、场外 `symbol`、已核验时的 `listed_symbol`、估值有效期 `first_date/last_date`、披露 `share_form/share_name` 和发行人证据 `evidence_url`。运维使用经核验的文件准备数据根，日常查询和同步沿用原卡片。正式部署时资产对应关系和取数用途分别核对。
- `tushare/fund_dividends` 以 `date` 查询除息日，或 `symbol` 查询历史后按窗口筛选。窗口查询先在有界分页中取得来源记录、筛选日期，再应用结果的 `offset/limit`，避免旧记录先占满条数而把有效窗口误报为空。`cash_per_share` 等于原 `div_cash`，官方定义是每份基金份额派息元，不能再除以 10。保留 `distribution_status/ex_date/record_date/pay_date/announcement_date`。再投资计算须使用已实施分红与明确币种。
- `tushare/fund_assets` 调用 fund_share，返回真实份额数，`asset_data_kind=fund_shares/unit=shares`，不是 AUM。`eastmoney/fund_assets` 返回净资产 `asset_data_kind=net_asset_value/unit=CNY`，报告期与公告日分开。
- `tushare/adj_factor` 的 fund_adj 已验证场内 ETF/LOF 返回，普通 .OF 样本为空。场内交易价格因子不能直接证明净值总回报口径。fund_nav 的原 adj_nav 已发现个别历史断点，使用前应对比单位净值、分红和折算；不自动修正原值。
- `eastmoney/fund_holdings` 支持 `symbol` 和可选 `period=YYYYMMDD`。标准 `weight_nav_ratio` 是占 NAV 比例；Tushare 的 `weight_stock_assets_ratio` 是占股票资产比例，两者不能替换。东方财富持仓和规模未提供公告日，留空；不能直接用于公告时点回测。
- `eastmoney/fund_filings` 默认 `category=manager`，还支持 all/operation/dividend/report/sales/other，20 行分页、最多 50 页（配置最多 100 页），可带日期和 limit。原文属于基金级公告，未自动断言与某位同名经理一一关联。

### 国内债券、汇率与股指期货

- CFETS 主要曲线包括 `CFETS_CGB.CN/CFETS_CDB.CN/CFETS_MTN_AAA.CN/CFETS_MTN_AA_PLUS.CN/CFETS_MTN_AA.CN`，以及银行普通债、企业债对应评级。信用利差必须选择相同编制方、日期、期限、收益率类型。
- CFETS 曲线查询自动拆为 28 日窗口，官方每页最多 50，检查总页数、重复页和完整行数。实测公开历史当前只返回近数月，历史开始日按真实值报告，不能宣称一年完整。
- `CFETS_RMB.CN/CFETS_BIS_RMB.CN/CFETS_SDR_RMB.CN` 是公布频率的人民币指数，常为周频；`CFETS_USDCNY.CN` 是日频中间价。长窗口自动拆分，不能用周频补造每日值。
- `tushare/futures_contracts` 仅取 CFFEX 的 IF/IH/IC/IM 实际合约，保留最后交易/交割日；`futures_daily` 保留收盘、结算、成交量、持仓。连续合约不能替代明确到期合约计算年化贴水。
- 中金所日统计在原数据源清单中默认停用。试拉验证最近已发布文件，正式同步按指定交易日或区间执行。针对同一天的多个合约共用一份日统计。缺失或未返回文件的交易日记录在任务回执中，后续可重试。机构用途和留存范围需核对，原发布地址使用公开 HTTP。[中金所日统计](http://www.cffex.com.cn/cn/rtj.html)
- `tushare/price_limits` 调用 stk_limit，参数 date 为交易日，返回真实 up_limit/down_limit/pre_close，禁止按板块涨跌幅规则估算替代。
- Tushare 日线多代码请求在源内拆为最多25个逐证券请求。指数接口实测不接受逗号拼接；部分失败保留成功结果并返回 failed_symbols，持续调度无需依赖一次性回填脚本。

### 已验证的权益限制

实测限制以私有验收证据为准，不能只凭文档积分表推断。现有 Tushare fund_adj 实测可用，fund_portfolio、sw_daily 实测 40203；后两项分别有东方财富公开持仓、申万官方历史来源。Choice SDK 返回 10001004，官方错误说明为用户 API 权限过期。iFinD MCP 协议连通，当前业务额度耗尽。未新增付费行为。

SEC `financials` 的 `metadata.structured_through` 表示同一期、同一备案和币种中，收入、资产负债、现金流三表均有主要财务字段的最近报告期；股数和每股收益不能单独推进此日期。`structured_table_periods` 分别列各表最近报告期。`latest_annual_filing_period/date/url` 来自官方 submissions 的最新年度备案；若该年度仍缺三表，`financial_gap` 明列报告期、缺表及原件链接。这些覆盖字段在单表/日期筛选前计算。`coverage_scope` 区分 CompanyFacts 与已核验的发行人原件；PDF 解析不会被标为 XBRL。

台积电 PDF 解析是可选、低频的披露补充。SEC 源配置 `issuer_pdf_fallback=false` 为默认值，日常 API 取数不访问发行人站。只有显式开启、CompanyFacts 成功返回而最新年度缺三表，且该年度模板已验收时才触发；它不接替 API 故障恢复，不加入核心日更。当前仅支持已验证的 FY2025；新年度的目录发现和版式兼容尚未完成跨年度验证，须人工核对、维护和重新验收，不能视为全自动财报源。

触发后，适配器从 [台积电官网年报页](https://investor.tsmc.com/english/annual-reports) 的实际链接选择同年度 Form 20-F PDF。每次核对发行人、FY、IASB IFRS 审计意见、审计与 PDF 创建/修改日期、年度和币种列、F 页码与金额精度，并验证资产负债恒等式、损益、现金流量桥及余额共八项勾稽。仅补 CompanyFacts 缺失的最新年度表；已有精确记录不以舍入值覆盖。下载、版式或勾稽失败时保留已有三表，`document_fallback` 记录失败，`financial_gap` 继续待验。

PDF 行保留同份 SEC `accession`、原件链接、PDF 与 F 页码、SHA256。`extraction_method=issuer_20f_pdf_layout`、`data_origin=document_derived` 明示来源；`reported_unit=million TWD`、`source_precision=0.1 million TWD`、`rounding_quantum=100000` 表示原披露精度。金额标准化乘一百万，原始值、各年各币列及逐字段页码仍保存在 provenance。美元列标为便利折算，仅留原值，不作为报告币种。`eps/diluted_eps` 单位为 TWD/普通股，`eps_ads/diluted_eps_ads` 单列 TWD/ADS，精度 0.01，均不乘百万。`companyfacts_structured_through` 保留 API 自身覆盖日期，`document_fallback.validation` 给出以原舍入精度计算的勾稽残差和容限。解析使用已锁定的纯 Python `pypdf`，不依赖系统 PDF 命令。

Nasdaq 目录对官方 ACT 的 `$` 优先股标志、特定第五字符 P 存托优先证券，以及名称明确的 STRATS/CorTS 固定收益另行筛除。名称同时包含 Pfd 和 Ordinary Shares 时保留未定型，避免删除合法普通证券。分类尚未明确的记录继续保留并报告，不用目录总行数代替已定型覆盖率。符号规则参见 [Nasdaq 官方 CQS 约定](https://www.nasdaqtrader.com/trader.aspx?id=CQSsymbolconvention)。

目录交易所代码 `F` 按 [Nasdaq 官方 DTN2026-10](https://www.nasdaqtrader.com/TraderNews.aspx?id=DTN2026-10) 映射为 Texas Stock Exchange（TXSE），保留 `exchange_code` 和定义来源；它与 NYSE Texas、Nasdaq Texas 分属不同交易所。未知代码保留原值。

`trading_status` 支持 `symbol` 或 `symbols`（每批最多一万），一次当前停牌RSS请求后返回每个请求标的的 `halted/status/halt_start_date/halt_time/resumption_date/reason_code/observed_at`。不在当前名单的请求标的返回 `halted=False/status=not_reported_halted`；这不提供确切历史复牌日。持续更新应带上此前跟踪的标的，给已离开名单的标的发布明确状态。CCZ 与原名称 Comcast Holdings ZONES 的组合已由 SEC 原文件确认为可交换次级债，按名称绑定映射排除；Ticker或名称改变后不会沿用此映射。已发布的旧行情对象保留。

## 复核入口

`backend/tests/test_pbcio_sources.py` 使用合成固定响应验证分页、失败隔离、字段单位、身份、日期、财报修订、公告链接和错误脱敏。真实取数证据保存在部署者指定的私有 runtime 目录，不提交到此包。

官方定义参见 [Tushare 公募分红](https://tushare.pro/document/2?doc_id=120)、[SEC XBRL API](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)、[TickFlow SDK](https://github.com/tickflow-org/tickflow)、[中国货币网](https://www.chinamoney.com.cn/)、[恒生指数](https://www.hsi.com.hk/)。
