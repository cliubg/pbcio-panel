"""PBCIO normalized research sources.

The application owns persistence and scheduling. Adapters fetch bounded datasets
and expose source identity, observation dates, original units and partial failures.
"""

from __future__ import annotations

from typing import Any

import httpx

from .base import FetchResult, ResearchProvider, SourceError
from .cffex import CffexProvider
from .chinamoney import ChinamoneyProvider
from .choice import ChoiceProvider
from .csi import CsiProvider
from .csrc_eid import CsrcEidProvider
from .eastmoney import EastmoneyProvider
from .eia import EiaSpotProvider
from .fuyao import FuyaoResearchProvider
from .hsi import HsiProvider
from .ifind import IfindProvider
from .ifind_http import IfindHttpProvider
from .macro import (
    TREASURY_CURVE_SYMBOL,
    ChinabondProvider,
    FederalReserveH10Provider,
    FredProvider,
    TreasuryProvider,
)
from .market import AlpacaProvider, YahooProvider
from .nasdaq import NasdaqProvider
from .sec import SecProvider
from .shenwan import ShenwanProvider
from .shiller import ShillerProvider
from .sina import SinaProvider
from .tickflow_free import TickflowFreeProvider
from .tushare import TushareProvider
from .wind import WindProvider

__all__ = [
    "FetchResult", "ResearchProvider", "SourceError", "create_provider", "provider_specs",
]


def probe_request(name: str, config: dict | None = None) -> dict[str, Any]:
    from datetime import date, timedelta

    window = {'start_date': (date.today() - timedelta(days=14)).isoformat(), 'end_date': date.today().isoformat()}
    definitions = {
        'nasdaq': ('catalog', {'limit': 1}),
        'sec': ('company_profiles', {'symbol': 'AAPL.US'}),
        'tushare': ('catalog', {'market': 'SSE', 'asset_type': 'index', 'limit': 1}),
        'csrc_eid': ('fund_nav', {'symbol': '110022.OF'}),
        'alpaca': ('daily', {'symbol': 'AAPL.US', **window}),
        'yahoo': ('daily', {'symbol': 'AAPL.US', **window}),
        'fred': ('series', {'symbol': 'DGS10', **window}),
        'fed_h10': ('series', {'symbol': 'DEXCHUS', **window}),
        'eia': ('series', {'symbol': 'DCOILWTICO', **window}),
        'treasury': ('yield_curve', {'symbol': TREASURY_CURVE_SYMBOL, **window}),
        'chinabond': ('yield_curve', {'symbol': 'CGB.CN', **window}),
        'chinamoney': ('yield_curve', {'symbol': 'CFETS_CGB.CN', **window}),
        'choice': ('daily', {'symbol': '600519.SH', 'market': 'CN', **window}),
        'eastmoney': ('fund_assets', {'symbol': '000001.OF'}),
        'shenwan': ('catalog', {}), 'hsi': ('catalog', {}),
        'tickflow_free': ('daily', {'symbol': 'AAPL.US', 'market': 'US', **window}),
        'ifind': ('capabilities', {}),
        'wind': ('daily', {'symbol': '000300.SH', 'asset_type': 'index', 'market': 'CN', **window}),
        'fuyao': ('daily', {'symbol': '000300.SH', 'asset_type': 'index', 'market': 'CN', **window}),
        'cffex': ('futures_daily', {'recent': True}),
        'csi': ('index_constituents', {'symbol': '000300.SH'}),
        'shiller': ('index_valuation', {'symbol': 'SPX.US',
                                     'start_date': (date.today() - timedelta(days=730)).isoformat(),
                                     'end_date': date.today().isoformat()}),
        'sina': ('daily', {'symbol': 'AAPL.US', 'market': 'US', **window}),
    }
    if name not in definitions:
        raise SourceError(name, 'unknown_source', '未知数据源')
    dataset, params = definitions[name]
    if name == 'ifind' and (config or {}).get('http_api') is True:
        dataset, params = 'daily', {'symbol': '600000.SH', **window}
    if name == 'sec' and (config or {}).get('bulk_archive_dir'):
        dataset, params = 'financials', {'symbol': 'AAPL.US'}
    return {'source': name, 'dataset': dataset, 'params': params}

_PROVIDERS: dict[str, type[ResearchProvider]] = {
    provider.name: provider for provider in (
        NasdaqProvider, SecProvider, TushareProvider, CsrcEidProvider, AlpacaProvider,
        YahooProvider, FredProvider, FederalReserveH10Provider, TreasuryProvider, ChinabondProvider,
        EiaSpotProvider,
        ChinamoneyProvider, ChoiceProvider, EastmoneyProvider, ShenwanProvider, HsiProvider,
        TickflowFreeProvider,
        IfindProvider,
        FuyaoResearchProvider, CffexProvider,
        WindProvider,
        CsiProvider,
        ShillerProvider,
        SinaProvider,
    )
}


def create_provider(
    name: str,
    config: dict[str, Any] | None = None,
    *,
    client: httpx.Client | None = None,
) -> ResearchProvider:
    provider = _PROVIDERS.get(name)
    if provider is None:
        raise SourceError(name, "unknown_source", "未知研究数据源")
    return provider(config, client=client)


def configured_datasets(name: str, config: dict) -> tuple[str, ...]:
    if name == "ifind" and config.get("http_api") is True:
        return IfindHttpProvider.datasets
    return _PROVIDERS[name].datasets


def _field(
    name: str, label: str, *, secret: bool = False, required: bool = False,
    default: Any = "",
) -> dict[str, Any]:
    return {
        "name": name, "label": label, "secret": secret,
        "required": required, "default": default,
    }


def provider_specs() -> list[dict[str, Any]]:
    definitions = {
        "nasdaq": (
            "Nasdaq 官方目录", "全美全国性交易所挂牌普通股、ADR、REIT 目录及原证券名称",
            [],
        ),
        "sec": (
            "SEC EDGAR", "美国上市公司申报目录及 US GAAP、IFRS 已披露财务字段",
            [
                _field("user_agent", "应用名与联系邮箱（SEC 请求标识）", default="PBCIO research data client"),
                _field("bulk_archive_dir", "本地 SEC 归档文件夹"),
                _field("allow_identifier_mirror", "主目录不可用时使用候选映射并向 SEC 核验", default=True),
                _field("issuer_pdf_fallback", "可选低频补充：核验台积电 FY2025 官网同份 20-F PDF", default=False),
                _field("cik_map", "已核实的发行人代码映射", default={}),
            ],
        ),
        "tushare": (
            "Tushare", "境内基金、经理、净值、股票指数和股指期货，按现有权限调用",
            [
                _field("token", "API Token", secret=True),
                _field("token_env", "Token 环境变量"),
                _field("token_keychain_service", "Token 钥匙串服务"),
                _field("token_keychain_account", "Token 钥匙串账户"),
                _field("endpoint", "官方 API 地址", default="https://api.tushare.pro"),
            ],
        ),
        "csrc_eid": (
            "证监会基金电子披露", "同步公募净值、货币基金收益、基金公告和原概要披露的档案与基金经理",
            [_field("refresh_fund_catalog", "全市场同步前更新扶摇公募目录", default=False)],
        ),
        "alpaca": (
            "Alpaca 美股日线", "全市场历史 SIP 或 IEX 数据，口径由配置和订阅权益决定",
            [
                _field("api_key", "API Key", secret=True),
                _field("api_secret", "API Secret", secret=True),
                _field("api_key_env", "API Key 环境变量"),
                _field("api_secret_env", "API Secret 环境变量"),
                _field("feed", "行情口径", default="sip"),
            ],
        ),
        "yahoo": (
            "Yahoo 价格历史", "原标的价格与调整收盘、原指数和 ICE DXY，保留交易所日期",
            [_field("workers", "每批并发", default=2)],
        ),
        "fred": (
            "FRED 官方时序", "美国利率、纽约时点 USD/CNY、EIA 原油现货等独立序列",
            [
                _field("api_key", "API Key", secret=True),
                _field("official_h10_gap_fill", "允许用美联储 H.10 补齐其已公布的人民币汇率", default=False),
                _field("api_key_env", "API Key 环境变量"),
                _field("api_key_keychain_service", "API Key 钥匙串服务"),
                _field("api_key_keychain_account", "API Key 钥匙串账户"),
            ],
        ),
        "fed_h10": (
            "美联储 H.10", "美联储理事会直接发布的纽约中午美元兑人民币汇率，无需 API Key",
            [],
        ),
        "eia": (
            "美国能源信息署", "EIA 原始发布的 WTI 库欣和 Brent 欧洲日度现货，无需 API Key",
            [],
        ),
        "treasury": (
            "美国财政部", "官方每日国债平价收益率曲线，按年月查询历史",
            [],
        ),
        "chinabond": (
            "中债公开曲线", "国债、AAA 中短期票据及 AAA 商业银行普通债同日到期收益率",
            [],
        ),
        "chinamoney": (
            "中国货币网 CFETS", "CFETS 国债、国开及多评级信用曲线，人民币指数和中间价",
            [],
        ),
        "choice": (
            "Choice EMQuantAPI", "已有 Choice 账号的只读日线、指标及档案，SDK 隔离运行",
            [
                _field("sdk_path", "本机 Python SDK 路径", required=True),
                _field("python_executable", "SDK Python 解释器"),
                _field("api_key", "Choice API Key", secret=True),
                _field("username", "登录账号", secret=True),
                _field("password", "登录密码", secret=True),
                _field("username_keychain_service", "账号钥匙串服务"),
                _field("username_keychain_account", "账号钥匙串账户"),
                _field("password_keychain_service", "密码钥匙串服务"),
                _field("password_keychain_account", "密码钥匙串账户"),
                _field("dataset_mappings", "已核实的数据集指标映射", default={}),
            ],
        ),
        "wind": (
            "万得 Wind API", "已有 Wind API 权益下的结构化日线、公募基金档案、经理和净值",
            [
                _field("api_key", "Wind API Key", secret=True),
                _field("credential_file", "已有 Wind API 凭据文件"),
            ],
        ),
        "fuyao": (
            "Fuyao 指数、期货与基金", "共用现有 Fuyao Key。提供实际股指期货合约、对应现货指数、公募目录、档案、经理和净值。",
            [],
        ),
        "cffex": (
            "中金所日统计", "按交易日读取 IF、IH、IC、IM 实际合约的收盘价及结算价。",
            [],
        ),
        "eastmoney": (
            "东方财富公开指数与公募数据", "A股、港股、美股指数日线，以及公募真实细分类、披露规模与公开十大股票持仓",
            [],
        ),
        "shenwan": (
            "申万宏源研究指数", "申万官网一级与二级行业目录、正式指数日线历史",
            [],
        ),
        "hsi": (
            "恒生指数官方公开数据", "恒生综合、大小盘、行业与主题原指数目录及日收盘历史",
            [],
        ),
        "tickflow_free": (
            "TickFlow 免费历史备源", "按市场分批同步美股和港股日线，成交量和成交额单位待核",
            [],
        ),
        "ifind": (
            "同花顺 iFinD", "使用已有 HTTP API 权益或远程 MCP 配置，只读查询并核验日期与证券身份",
            [
                _field("http_api", "使用 HTTP 数据接口", default=False),
                _field("refresh_token", "HTTP Refresh Token", secret=True),
                _field("refresh_token_env", "HTTP 凭据环境变量"),
                _field("mcp_config_path", "已有私有 MCP 配置文件路径"),
                _field("server", "连接检查服务名", default="hexin-ifind-ds-index-mcp"),
                _field("server_mapping", "数据领域与已授权服务名", default={}),
                _field("mcp_url", "MCP 服务地址", secret=True),
                _field("authorization", "Authorization 请求头", secret=True),
                _field("authorization_env", "授权头环境变量"),
                _field("authorization_keychain_service", "授权头钥匙串服务"),
                _field("authorization_keychain_account", "授权头钥匙串账户"),
            ],
        ),
        "csi": (
            "中证指数官方成分与估值", "官方成分截面与指数市盈率日线（index-perf peg 字段），不推定单券加入生效日",
            [],
        ),
        "shiller": (
            "标普 500 长期估值", "公开 Shiller 月度数据镜像：标普 500 点位、盈利与长期国债利率，用于美股股债收益差",
            [],
        ),
        "sina": (
            "新浪公开市场数据", "LOF 明确运作目录及美股原价历史，按标的隔离失败并保留价格口径",
            [],
        ),
    }
    return [{
        "name": name, "display_name": details[0],
        "description": details[1], "datasets": list(_PROVIDERS[name].datasets),
        "valuation_markets": list(_PROVIDERS[name].valuation_markets),
        "valuation_categories": list(_PROVIDERS[name].valuation_categories),
        **({"native_plugin": "fuyao", "native_key_env": "FUYAO_API_KEY"} if name == "fuyao" else {}),
        "config_fields": [
            *details[2], _field("timeout", "请求超时（秒）", default=20),
            _field("retries", "请求重试次数", default=1),
            _field("min_interval", "最小请求间隔（秒）", default=_PROVIDERS[name].minimum_interval),
        ],
    } for name, details in definitions.items()]
