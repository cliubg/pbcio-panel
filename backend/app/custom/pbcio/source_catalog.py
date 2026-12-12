"""Publish research source settings in TSP's original data-source catalog."""
from app.data_providers.pbcio.chinabond_cdb import CDB_NAME, CDB_SYMBOL
from app.data_providers.pbcio.macro import CHINABOND_CURVES
from app.extensions import DataSourceCatalog, DataSourceCatalogContext

from .service import get_service

DATA_LABELS = {
    'catalog': '标的名单', 'daily': '日线行情', 'financials': '财报', 'filings': '公司公告',
    'fund_profiles': '基金资料', 'fund_managers': '基金经理', 'fund_nav': '基金净值',
    'fund_dividends': '基金分红', 'fund_classifications': '基金分类', 'fund_holdings': '基金持仓',
    'fund_money_yield': '货币基金收益',
    'fund_assets': '基金规模或份额', 'fund_filings': '基金公告', 'index_constituents': '指数成分',
    'adj_factor': '复权因子', 'trading_status': '停复牌', 'company_profiles': '公司资料',
    'issuer_reference': '公司代码', 'etf_profiles': 'ETF资料', 'price_limits': '涨跌停价',
    'bond_profiles': '债券资料', 'bond_valuation': '债券估值', 'capabilities': '接口连接',
    'futures_contracts': '股指期货合约', 'futures_daily': '股指期货行情',
    'yield_curve': '债券收益率', 'series': '经济与市场指标', 'index_valuation': '指数估值',
}

SOURCE_TITLES = {
    'nasdaq': 'Nasdaq', 'sec': 'SEC', 'tushare': 'Tushare', 'alpaca': 'Alpaca',
    'csrc_eid': '证监会基金电子披露',
    'yahoo': 'Yahoo', 'fred': 'FRED', 'fed_h10': '美联储 H.10', 'eia': '美国能源信息署', 'treasury': '美国财政部', 'chinabond': '中债',
    'chinamoney': '中国货币网', 'choice': 'Choice', 'eastmoney': '东方财富公开数据',
    'shenwan': '申万宏源', 'hsi': '恒生指数', 'tickflow_free': 'TickFlow 美股及港股',
    'ifind': '同花顺 iFinD', 'wind': '万得 Wind API', 'csi': '中证指数', 'shiller': '标普 500 长期估值', 'sina': '新浪财经', 'cffex': '中金所日统计',
}

SOURCE_TERMS = {
    'tushare': ('个人服务协议限非商业用途。机构使用需核对自己的合同和数据范围。', 'https://tushare.pro/document/1?doc_id=405'),
    'csrc_eid': ('读取官方估值日净值、货币基金收益及基金公告。银行内部留存与再分发权限仍需单独核对。', 'https://www.csrc.gov.cn/csrc/c100028/c1000699/content.shtml'),
    'fred': ('通用服务条款涵盖个人非商业用途，各序列还可能有单独规定。', 'https://fred.stlouisfed.org/legal/terms/'),
    'fed_h10': ('使用时请注明数据由美联储理事会发布。', 'https://www.federalreserve.gov/disclaimer.htm'),
    'eia': ('使用时请注明数据由美国能源信息署发布。', 'https://www.eia.gov/about/copyrights_reuse.php'),
    'chinamoney': ('交易中心市场数据的程序化获取、留存和使用须核对书面许可。请按机构获准的数据范围配置。', 'https://www.chinamoney.com.cn/chinese/xxcpjjjsq/'),
    'tickflow_free': ('无密钥接口提供历史日线。银行使用前应核对现有权益是否覆盖所用服务及证券市场。', 'https://docs.tickflow.org/zh-Hans/quickstart'),
    'sec': ('在线取数按 SEC 的访问说明填写应用名和项目联系邮箱。该字段随在线请求发送给 SEC。接口拒绝访问时，可在任务中查看失败环节。', 'https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data'),
    'wind': ('使用已有的 Wind API 配置与数据权益。资料、净值和日线分别核对权限。', 'https://aifinmarket.wind.com.cn/'),
    'ifind': ('按已开通的账户权限选择 HTTP API 或 MCP。两种连接各自测试。', 'https://quantapi.51ifind.com/gwstatic/static/ds_web/quantapi-web/help-center/deploy.html'),
    'fuyao': ('股指期货使用实际合约并与对应现货指数同日核对。', 'https://fuyao.aicubes.cn/docs/api-reference/futures-prices/'),
    'chinabond': ('公开表格按编制方原值返回标准期限。机构使用、留存和演绎范围按中债数据授权核对。', 'https://yield.chinabond.com.cn/cbweb-mn/yield_main?locale=CN'),
    'cffex': ('日统计通常在收盘后发布，使用公开 HTTP 地址。机构用途及数据留存范围须按现有授权核对。', 'http://www.cffex.com.cn/cn/rtj.html'),
    'shiller': ('公开 Shiller 标普 500 月度数据镜像，使用时注明数据来源。', 'https://github.com/datasets/s-and-p-500'),
}
_CHINABOND_CURVE_CHOICES = [
    {'symbol': '', 'label': '全部三条公开曲线'},
    *({'symbol': details[0], 'label': name} for name, details in CHINABOND_CURVES.items()),
    {'symbol': CDB_SYMBOL, 'label': CDB_NAME + '（年度标准期限）'},
]
SOURCE_CHOICES = {
    'fed_h10': {'series': [{'symbol': 'DEXCHUS', 'label': '美元兑人民币（纽约中午）'}]},
    'eia': {'series': [{'symbol': 'DCOILWTICO', 'label': 'WTI 库欣现货'}, {'symbol': 'DCOILBRENTEU', 'label': 'Brent 欧洲现货'}]},
    'tushare': {'series': [{'symbol': 'XAUUSD.FXCM', 'label': '黄金现货买入报价'},
                           {'symbol': 'XAGUSD.FXCM', 'label': '白银现货买入报价'}]},
    'chinabond': {'yield_curve': _CHINABOND_CURVE_CHOICES, 'series': _CHINABOND_CURVE_CHOICES},
}

# CMD-DATA-01: 商品现货目录回执字段。来源显示名以 source-health 真实回执所属
# provider 为准，最新观察日与覆盖只来自已发布 manifest。
_SERIES_CATALOG_FIELDS = (
    'source', 'source_display_name', 'unit', 'quote_identity', 'price_basis',
    'frequency', 'latest_observed_date', 'coverage', 'status', 'status_reason',
)


def _series_catalog_choices(choices: dict, directory: dict[str, dict]) -> dict:
    output = {}
    for dataset, entries in choices.items():
        enriched = []
        for choice in entries:
            row = directory.get(str(choice.get("symbol") or "")) if dataset == "series" else None
            enriched.append(
                {**choice, **{key: row[key] for key in _SERIES_CATALOG_FIELDS if key in row}} if row else choice
            )
        output[dataset] = enriched
    return output


class ResearchSourceCatalog(DataSourceCatalog):
    def list_sources(self, context: DataSourceCatalogContext) -> tuple[dict, ...]:
        state = get_service(context.data_dir, context.repository).sources()
        output = []
        for source in state['sources']:
            name = source['name']
            labels = {dataset: DATA_LABELS.get(dataset, dataset) for dataset in source['datasets']}
            if name == 'tushare':
                labels['fund_assets'] = '基金份额'
                labels['daily'] = '境内日线行情'
            elif name == 'eastmoney':
                labels['fund_assets'] = '基金规模'
                labels['daily'] = '指数日线'
            elif name == 'csi':
                labels['index_valuation'] = '指数市盈率'
            elif name == 'shiller':
                labels['index_valuation'] = '标普500市盈率'
            elif name in {'yahoo', 'nasdaq', 'alpaca', 'sina'}:
                labels['daily'] = '美股日线'
            elif name in {'hsi', 'shenwan'}:
                labels['daily'] = '指数日线'
            elif name == 'fuyao':
                labels['daily'] = '现货基准指数日线'
                labels['catalog'] = '境内公募目录'
            terms = SOURCE_TERMS.get(name)
            choices = SOURCE_CHOICES.get(name)
            if choices:
                directory = {
                    str(row.get("symbol") or ""): row
                    for row in state.get("commodity_series_catalog", {}).get("series", [])
                }
                choices = _series_catalog_choices(choices, directory)
            output.append({**source, 'display_name': SOURCE_TITLES.get(name, source['display_name']),
                           **({'usage_note': terms[0], 'terms_url': terms[1]} if terms else {}),
                           **({'dataset_choices': choices} if choices else {}),
                           'dataset_labels': labels, 'routes': state['routes'],
                           'update_plans': [plan for plan in state['schedules'] if plan.get('request', {}).get('source') == name]})
        return tuple(output)
