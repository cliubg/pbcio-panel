"""Research orchestration over registered providers and the existing TSP repository."""
from __future__ import annotations

import math
import re
import threading
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import polars as pl

from app import secrets_store
from app.services.fs_utils import atomic_write_text
from app.services.source_credentials import (
    MissingSourceCredentialError,
    credential_view,
    prepare_credentials,
    resolve_credentials,
)

from .analytics import (
    credit_spread,
    derive_quarter_cashflows,
    financial_comparison,
    financial_snapshot,
    futures_basis,
    holdings_summary,
    observation_summary,
    spread_curve_points,
)
from .bond_reference import bond_reference_rows
from .catalog_metadata import fund_operations, issuer_attributes
from .catalog_query import CatalogQuery
from .fund_archive import (
    REFERENCE_DATASETS,
    plan_archived_fund_summaries,
    read_archived_fund_summaries,
)
from .fund_reference import (
    WIND_SECONDARY_CLASSIFICATION,
    manager_appointments,
    manager_source,
    profile_classification,
    select_classification,
)
from .fund_valuation import VALUATION_DATASETS, valuation_dates_to_check
from .incremental import (
    date_batches,
    scope_watermark_key,
    watermark_after_publish,
)
from .index_identity import canonical_index_symbol, is_index_alias, normalize_index_symbols
from .jobs import ResearchJobs
from .standard_tables import FundHoldingsTable, FundManagerTable, YieldCurveTable
from .store import ResearchStore, is_directory_dataset, now_iso, read_json, write_json

_FUTURES_BENCHMARKS = {"IF": "000300.SH", "IH": "000016.SH", "IC": "000905.SH", "IM": "000852.SH"}
_ACTUAL_FUTURES_CONTRACT = re.compile(r"(IF|IH|IC|IM)\d{4}\.CFX")
_CONTRACT_DATE_CONFLICT = "合约日期在不同来源之间存在冲突，核对后再计算基差。"


def _contract_dates(definitions: list[dict]) -> tuple[str, str, bool]:
    listings = {row.get("list_date") or row.get("date") for row in definitions} - {None, ""}
    expiries = {row.get("last_trade_date") for row in definitions} - {None, ""}
    conflict = len(listings) > 1 or len(expiries) > 1
    listing = next(iter(listings)) if len(listings) == 1 else ""
    expiry = next(iter(expiries)) if len(expiries) == 1 else ""
    return listing, expiry, conflict


def _basis_inputs(future: dict, spot: dict, expiry: date) -> dict:
    if not future.get("date") or future["date"] != spot.get("date"):
        return {}
    if future.get("price_basis") not in (None, "", "raw") or spot.get("price_basis") not in (None, "", "raw", "price_index"):
        return {}
    if any(quote.get("currency") not in (None, "", "CNY") for quote in (future, spot)):
        return {}
    future_close, spot_close = future.get("close"), spot.get("close")
    if not all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in (future_close, spot_close)):
        return {}
    remaining = (expiry - date.fromisoformat(future["date"])).days
    if remaining < 0:
        return {}
    return futures_basis(future_close, spot_close, remaining)


_INDEX_SEEDS = [
    ("SPX.US", "标普500", "US", "^GSPC", "宽基"),
    ("DJI.US", "道琼斯工业指数", "US", "^DJI", "宽基"),
    ("IXIC.US", "纳斯达克综合", "US", "^IXIC", "宽基"),
    ("NDX.US", "纳斯达克100", "US", "^NDX", "宽基"),
    ("RTY.US", "罗素2000", "US", "^RUT", "宽基"),
    ("RUI.US", "罗素1000", "US", "^RUI", "宽基"),
    ("RAY.US", "罗素3000", "US", "^RUA", "宽基"),
    ("SP400.US", "标普400", "US", "^MID", "宽基"),
    ("SP600.US", "标普600", "US", "^SP600", "宽基"),
    ("SOX.US", "费城半导体", "US", "^SOX", "行业"),
    ("HXC.US", "纳斯达克中国金龙", "US", "^HXC", "主题"),
    ("HSI.HK", "恒生指数", "HK", "^HSI", "宽基"),
    ("HSCEI.HK", "恒生中国企业指数", "HK", "^HSCE", "宽基"),
    ("HSTECH.HK", "恒生科技指数", "HK", "HSTECH.HK", "主题"),
]
_BROAD_CN = {
    "000001.SH", "000010.SH", "000016.SH", "000300.SH", "000905.SH", "000852.SH",
    "000680.SH", "000688.SH", "000510.SH", "932000.CSI", "399001.SZ", "399006.SZ", "899050.BJ",
    "399330.SZ",
}
_COMMON_INDICES = _BROAD_CN | {symbol for symbol, _, _, _, _ in _INDEX_SEEDS} | {"HSCI.HK", "HSLI.HK", "HSMI.HK", "HSSI.HK"}
_NATIVE_PIPELINE_DATASETS = ("daily", "index_daily", "instruments", "adj_factor", "enriched")
_INDEX_CATEGORIES = {
    "规模指数": "宽基", "主题指数": "主题", "行业指数": "行业", "策略指数": "策略",
    "综合指数": "宽基", "风格指数": "风格", "其他指数": "其他", "industry": "行业", "theme": "主题",
}

_BROAD_NAME_HINTS = (
    "上证50", "上证180", "上证380", "沪深300", "中证100", "中证500", "中证800", "中证1000",
    "中证2000", "中证A500", "中证全指", "创业板", "深证成指", "深证综指", "中小100", "北证50",
    "巨潮", "科创50", "科创100", "科创综指",
)
_INDUSTRY_NAME_HINTS = (
    "工业", "商业", "地产", "房地产", "公用", "金融", "基建", "资源", "运输", "能源", "材料",
    "可选", "消费", "银行", "证券", "保险", "医药", "医疗", "食品", "饮料", "白酒", "家电",
    "汽车", "军工", "国防", "半导体", "芯片", "计算机", "软件", "通信", "传媒", "电子",
    "有色", "钢铁", "煤炭", "化工", "建材", "建筑", "农业", "养殖", "畜牧", "电力", "交通",
    "物流", "机械", "环保", "纺织", "轻工", "零售", "商贸", "旅游", "酒店", "教育", "非银", "券商",
)
_THEME_NAME_HINTS = (
    "红利", "成长", "价值", "治理", "科技", "新能源", "碳中和", "ESG", "国企", "央企",
    "一带一路", "人工智能", "机器人", "低空", "创新", "龙头", "主题", "大数据", "云计算",
    "数字经济", "5G", "文化", "体育", "养老",
)


def _classify_index_category(name: str) -> str:
    """Infer a display category for index rows the source left uncategorised."""
    text = str(name or "").strip()
    if not text:
        return "待分类"
    if any(hint in text for hint in _BROAD_NAME_HINTS):
        return "宽基"
    if any(hint in text for hint in _INDUSTRY_NAME_HINTS):
        return "行业"
    if any(hint in text for hint in _THEME_NAME_HINTS):
        return "主题"
    return "待分类"


def _with_csrc_plans(schedules: list[dict]) -> list[dict]:
    datasets = {request.get("dataset") for plan in schedules
                if (request := plan.get("request", {})).get("source") == "csrc_eid"}
    defaults = (
        ("fund_nav", "最近两个估值日的基金净值", 1),
        ("fund_money_yield", "最近两个估值日的货币基金收益", 1),
        ("fund_filings", "最近四个公告日的基金资料与经理变更", 3),
        ("fund_profiles", "从近期归档公告更新基金档案", 3),
        ("fund_managers", "从近期归档公告核对基金经理", 3),
    )
    return [*schedules, *({
        "id": "csrc-eid-" + dataset.replace("_", "-"), "label": label,
        "enabled": False, "interval_minutes": 1440, "priority": 0,
        "request": {"source": "csrc_eid", "dataset": dataset, "params": {
            "rolling_days": rolling_days, **({"use_archived_filings": True} if dataset in REFERENCE_DATASETS else {}),
        }},
    } for dataset, label, rolling_days in defaults if dataset not in datasets)]


def _with_continuous_plans(schedules: list[dict], sources: dict) -> list[dict]:
    existing = {
        (request.get("source"), request.get("dataset"))
        for plan in schedules
        if (request := plan.get("request", {}))
    }
    defaults = (
        ("tushare", "fund_profiles", "公募档案每日全量快照", {"status": "L"}),
        ("tushare", "fund_nav", "基金净值最近 7 个估值日", {
            "latest_business_days": 7,
            "overlap_business_days": 1,
        }),
        ("csi", "index_valuation", "中证指数估值每日增量", {"symbol": "000510.SH", "latest_business_days": 1}),
        ("chinabond", "yield_curve", "中债收益率曲线每日增量", {}),
        ("treasury", "yield_curve", "美国国债收益率曲线每日增量", {}),
        ("shiller", "index_valuation", "标普 500 长期估值每日增量", {"symbol": "SPX.US"}),
    )
    return [
        *schedules,
        *(
            {
                "id": f"{source}-{dataset.replace('_', '-')}-continuous",
                "label": label,
                "enabled": bool(sources.get(source, {}).get("enabled")),
                "interval_minutes": 1440,
                "priority": 1,
                "request": {"source": source, "dataset": dataset, "params": dict(params)},
            }
            for source, dataset, label, params in defaults
            if source in sources and (source, dataset) not in existing
        ),
    ]


# CMD-DATA-01: 四条商品现货序列各自的补数入口。计划只复用已有 source/dataset，
# 不新增 Provider、Dataset、凭据或数据根；来源未启用时计划保留但为停用状态。
_COMMODITY_SERIES_PLANS = (
    ("eia", "DCOILWTICO", "WTI 库欣现货日度更新", {}),
    ("eia", "DCOILBRENTEU", "Brent 欧洲现货日度更新", {}),
    ("tushare", "XAUUSD.FXCM", "黄金现货买入报价日度更新", {"rolling_days": 30}),
    ("tushare", "XAGUSD.FXCM", "白银现货买入报价日度更新", {"rolling_days": 30}),
)


def _with_commodity_series_plans(schedules: list[dict], sources: dict) -> list[dict]:
    existing = {
        (request.get("source"), request.get("params", {}).get("symbol"))
        for plan in schedules
        if (request := plan.get("request", {})) and request.get("dataset") == "series"
    }
    return [
        *schedules,
        *(
            {
                "id": f"{source}-series-{symbol}",
                "label": label,
                "enabled": bool(sources.get(source, {}).get("enabled")),
                "interval_minutes": 1440,
                "priority": 2,
                "request": {"source": source, "dataset": "series",
                            "params": {"symbol": symbol, **extra}},
            }
            for source, symbol, label, extra in _COMMODITY_SERIES_PLANS
            if source in sources and (source, symbol) not in existing
        ),
    ]


def _commodity_series_status(entry: dict, receipt: dict | None, symbol: str) -> tuple[str, str | None]:
    """逐序列判定目录状态：只读已发布数据与真实 source-health 回执，不补造。"""
    requested = str((receipt or {}).get("requested_symbol") or "")
    covers = not requested or requested == symbol
    if entry:
        if not receipt:
            return "partial", "已发布数据，但缺少 series 的 source-health 回执；目录不代写回执"
        state = str(receipt.get("status") or "")
        if state == "succeeded" and covers:
            return "ok", None
        if state == "succeeded":
            return "partial", f"series 回执对应 {requested}，该序列尚无自身回执"
        detail = str(receipt.get("error") or receipt.get("reason") or "")
        if state == "partial":
            return "partial", detail or "最近一次 series 回执为 partial"
        return "partial", f"最近一次 series 回执为 {state or '未知'}" + (f"：{detail}" if detail else "")
    if not receipt:
        return "fail", "无已发布数据，也没有 series 的 source-health 回执"
    if requested and requested != symbol:
        return "fail", f"无已发布数据；series 回执对应 {requested}，该序列尚无自身回执"
    state = str(receipt.get("status") or "")
    detail = str(receipt.get("error") or receipt.get("reason") or "")
    if state == "succeeded":
        return "partial", "series 回执成功，但目录没有该序列的已发布数据"
    if state in {"partial", "skipped"}:
        return "partial", detail or f"最近一次 series 回执为 {state}"
    return "fail", f"series 回执为 {state or '未知'}" + (f"：{detail}" if detail else "；未取到数据")


def _health_display_status(
    entry: dict | None,
    *,
    enabled: bool,
    configured: bool,
    connection_test: dict | None,
) -> str:
    if entry:
        status = str(entry.get("status") or "unknown")
        if status == "failed":
            category = str(entry.get("error_category") or "").lower()
            # 只有对端明确拒绝权限/配额/认证才是权限失败; 配置缺失或配置无效
            # 属于「未配置」, 不能伪装成上游已拒绝凭据。
            if category in {"permission", "quota", "auth", "authentication"}:
                return "permission_failed"
            if category in {"credential", "configuration"}:
                return "not_configured"
            # 网络、HTTP、上游拒绝及未分类失败 → 上游失败。
            return "upstream_failed"
        if status == "skipped" and not enabled:
            return "not_enabled"
        return status
    if not configured:
        return "not_configured"
    if not enabled:
        return "not_enabled"
    if connection_test is None:
        return "not_tested"
    return "not_synced"


def _archived_pipeline_receipt(data_dir: Path, job_id: str) -> dict | None:
    """按 job_id 读取管道归档回执 (job_store.fail() 不保留 result 时的取回通道)。"""
    if not job_id:
        return None
    value = read_json(Path(data_dir) / "pipeline_receipt" / f"{job_id}.json", None)
    return value if isinstance(value, dict) else None


class ResearchService:
    def __init__(self, data_dir: Path, repository=None):
        self.data_dir = Path(data_dir)
        self.store = ResearchStore(self.data_dir)
        self.repository = repository
        self.config_path = self.data_dir / "user_data" / "pbcio" / "research.json"
        self._lock = threading.RLock()
        self._catalog_key = None
        self._catalog_rows: list[dict] = []
        self._catalog_view_key = None
        self._catalog_view: CatalogQuery | None = None
        self._catalog_native_refs: tuple = ()
        self.fund_managers = FundManagerTable(self.store)
        self.yield_curves = YieldCurveTable(self.store)
        self.fund_holdings = FundHoldingsTable(self.store)
        self.jobs = ResearchJobs(self.store.root, self.collect, self.effective_schedules, self._maintenance_tick)

    def config(self) -> dict:
        data = self.store.manifest().get("_research_config")
        if data is None:
            data = read_json(self.config_path, {})
        config = {"schema": 1, "sources": {}, "schedules": [], "favorites": [], "reminders": [], **data,
                  "routes": {"fund_assets": "eastmoney", "fund_holdings": "eastmoney", "fund_filings": "eastmoney", **data.get("routes", {})}}
        if "csrc_eid" in config["sources"]:
            config["schedules"] = _with_csrc_plans(config["schedules"])
        return config

    def effective_schedules(self) -> list[dict]:
        config = self.config()
        plans = _with_continuous_plans(config["schedules"], config["sources"])
        return _with_commodity_series_plans(plans, config["sources"])

    def source_specs(self) -> list[dict]:
        from app.data_providers.pbcio import provider_specs

        return provider_specs()

    def sources(self) -> dict:
        from app.data_providers.pbcio import configured_datasets

        config = self.config()
        schedules = self.effective_schedules()
        native_pipeline_health = self._project_native_pipeline_health()
        coverage = self.store.coverage()
        issues = read_json(self.store.root / "source_issues.json", [])
        stored = secrets_store.load(data_dir=self.data_dir)
        items = []
        for spec in self.source_specs():
            name = spec["name"]
            saved = config["sources"].get(name, {})
            values = saved.get("config", {})
            redacted, storage = credential_view(spec, saved, stored)
            connection = read_json(self.store.root / "connection_tests" / f"{name}.json", None)
            if name == "ifind" and connection:
                mode = "http" if values.get("http_api") is True else "mcp"
                if connection.get("transport", "mcp") != mode:
                    connection = None
            configured = bool(values) or not any(f.get("required") for f in spec.get("config_fields", []))
            raw_health = read_json(self.store.root / "source_health" / f"{name}.json", {})
            datasets = list(configured_datasets(name, values))
            health = {}
            for dataset in datasets:
                entry = raw_health.get(dataset)
                health[dataset] = {
                    **(entry or {}),
                    "display_status": _health_display_status(
                        entry,
                        enabled=saved.get("enabled", False),
                        configured=configured,
                        connection_test=connection,
                    ),
                }
            for dataset, entry in raw_health.items():
                if dataset not in health:
                    health[dataset] = {
                        **entry,
                        "display_status": _health_display_status(
                            entry,
                            enabled=saved.get("enabled", False),
                            configured=configured,
                            connection_test=connection,
                        ),
                    }
            items.append({
                **spec, "datasets": datasets,
                "enabled": saved.get("enabled", False), "config": redacted,
                "credential_storage": storage,
                "connection_test": connection,
                "configured": configured,
                "coverage": [row for row in coverage if row["source"] == name],
                "health": health,
                "issues": [issue for issue in issues if issue.get("source") == name],
            })
        manifest = self.store.manifest()
        plan_coverage = {}
        for plan in schedules:
            if not plan.get("id"):
                continue
            request = plan.get("request", {})
            params = request.get("params", {})
            source, dataset = request.get("source"), request.get("dataset")
            symbol = params.get("symbol")
            if symbol and not params.get("all_symbols"):
                entry = manifest["datasets"].get(dataset, {}).get(source, {}).get(symbol, {})
                plan_coverage[plan["id"]] = {
                    "scope": "symbol",
                    "last_date": None if is_directory_dataset(dataset) else entry.get("latest_observed_date") or entry.get("last_date"),
                    "updated_at": entry.get("updated_at"),
                }
            else:
                entry = next((row for row in coverage if row["source"] == source and row["dataset"] == dataset), {})
                plan_coverage[plan["id"]] = {"scope": "source_dataset", "last_date": entry.get("last_date"), "updated_at": entry.get("updated_at")}
        return {
            "sources": items,
            "routes": config["routes"],
            "schedules": schedules,
            "plan_coverage": plan_coverage,
            "native_pipeline_health": native_pipeline_health,
            "generation": manifest["generation"],
            "commodity_series_catalog": self.commodity_series_catalog(),
        }

    def commodity_series_catalog(self) -> dict:
        """CMD-DATA-01: 四条商品现货序列目录。

        单位、报价身份取自 provider 的既有定义；来源、最新观察日、覆盖与状态
        只读已发布 manifest 和真实 source-health 回执，缺数即空态。
        """
        from app.data_providers.pbcio.eia import spot_definitions
        from app.data_providers.pbcio.tushare import fx_spot_definitions

        published = self.store.manifest()["datasets"].get("series", {})
        specs = {spec["name"]: spec for spec in self.source_specs()}
        rows = []
        for definition in [*spot_definitions(), *fx_spot_definitions()]:
            source = str(definition["source"])
            symbol = str(definition["symbol"])
            entry = published.get(source, {}).get(symbol, {})
            receipt = read_json(self.store.root / "source_health" / f"{source}.json", {}).get("series")
            status, reason = _commodity_series_status(entry, receipt, symbol)
            rows.append({
                **definition,
                "source_display_name": specs.get(source, {}).get("display_name", source),
                "latest_observed_date": entry.get("latest_observed_date"),
                "coverage": (
                    {key: entry[key] for key in ("rows", "first_date", "last_date", "updated_at") if key in entry}
                    if entry else {}
                ),
                "status": status,
                "status_reason": reason,
                "receipt": receipt,
            })
        return {"dataset": "series", "scope": "commodity_spot", "series": rows}

    def set_routes(self, routes: dict[str, str]) -> dict:
        specs = {spec["name"]: set(spec.get("datasets", [])) for spec in self.source_specs()}
        for scope, source in routes.items():
            dataset = scope.split(":", 1)[0]
            if len(scope) > 160 or dataset not in specs.get(source, set()):
                raise ValueError("数据读取路由的来源或数据集无效")
        with self._lock:
            config = self.config()
            config["routes"] = routes
            write_json(self.config_path, config, private=True)
        return {"routes": routes}

    def configure_source(self, name: str, values: dict, enabled: bool | None) -> dict:
        from app.data_providers.pbcio import configured_datasets
        from app.services.source_credentials import secret_fields

        specs = {spec["name"]: spec for spec in self.source_specs()}
        if name not in specs:
            raise ValueError("未注册的数据源")
        if specs[name].get("native_plugin") and (values.keys() & secret_fields(specs[name])):
            raise ValueError("请在原数据源卡片管理连接凭据")
        with self._lock:
            config = self.config()
            previous = config["sources"].get(name, {})
            saved, additions = prepare_credentials(specs[name], previous, values) if values else (previous, {})
            if additions:
                secrets_store.save(additions, data_dir=self.data_dir)
            active = bool(previous.get("enabled")) if enabled is None else enabled
            config["sources"][name] = {**saved, "enabled": active}
            supported = configured_datasets(name, saved.get("config", {}))
            if name == "csrc_eid":
                config["schedules"] = _with_csrc_plans(config["schedules"])
            for plan in config["schedules"]:
                request = plan.get("request", {})
                if request.get("source") != name or request.get("params", {}).get("follow_routes"):
                    continue
                if not active or request.get("dataset") not in supported:
                    plan["enabled"] = False
                    plan["paused_with_source"] = True
            write_json(self.config_path, config, private=True)
        return {"saved": True, "source": name, "enabled": active}

    def migrate_source_credentials(self, *, dry_run: bool = True) -> dict:
        with self._lock:
            config = self.config()
            updates, affected = {}, []
            for spec in self.source_specs():
                saved = config["sources"].get(spec["name"], {})
                prepared, additions = prepare_credentials(spec, saved, {})
                if not additions:
                    continue
                fields = [field for field, ref in prepared["credential_refs"].items() if ref in additions]
                affected.append({"source": spec["name"], "fields": sorted(fields)})
                updates.update(additions)
                config["sources"][spec["name"]] = prepared
            result = {"dry_run": dry_run, "sources": affected, "migrated_fields": len(updates), "backup_id": None}
            if dry_run or not updates:
                return result
            backup_id = uuid.uuid4().hex
            backup = self.config_path.parent / "credential_migrations" / f"{backup_id}.json"
            backup.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(backup, self.config_path.read_text(encoding="utf-8"), mode=0o600, durable=True)
            secrets_store.save(updates, data_dir=self.data_dir)
            write_json(self.config_path, config, private=True)
            return {**result, "backup_id": backup_id}

    def test_source_connection(self, name: str) -> dict:
        from app.data_providers.pbcio import SourceError, create_provider, probe_request

        spec = next((item for item in self.source_specs() if item['name'] == name), None)
        if spec is None:
            raise ValueError('未注册的数据源')
        saved = self.config()['sources'].get(name, {})
        request = probe_request(name, saved.get('config'))
        receipt = {'source': name, 'dataset': request['dataset'], 'checked_at': now_iso(), 'published': False}
        if name == 'ifind':
            receipt['transport'] = 'http' if request['dataset'] == 'daily' else 'mcp'
        if name == 'sec' and saved.get('config', {}).get('bulk_archive_dir'):
            receipt['transport'] = 'archive'
        try:
            connection = resolve_credentials(spec, saved, self.data_dir)
            config = {**connection, 'retries': 0}
            if name == 'sec':
                config['cik_hints'] = {str(row.get('native_symbol') or row['symbol'].removesuffix('.US')): str(row['cik'])
                                       for row in self.store.rows('issuer_reference', source='sec', limit=1000000) if row.get('cik')}
            if name == 'csrc_eid':
                # The official sample tests connectivity even in an empty workspace. It is never published.
                config['fund_share_symbols'] = {'110022': {'110022.OF'}}
            result = create_provider(name, config).fetch(request['dataset'], request['params'])
            current = self.config()['sources'].get(name, {})
            if current != saved or resolve_credentials(spec, current, self.data_dir) != connection:
                raise SourceError(name, 'configuration_changed', '配置已改变，请按新配置重新测试')
            if not result.rows:
                raise SourceError(name, 'empty', '接口未返回测试数据，请查看该来源的数据权限或稍后重试')
            receipt.update(status='partial' if result.metadata.get('partial') else 'succeeded', rows_received=len(result.rows),
                           message='接口可连接，但部分测试数据未返回' if result.metadata.get('partial') else '接口可连接，具体数据权限以同步结果为准' if request['dataset'] == 'capabilities' else '测试通过，已获取测试数据')
            if receipt.get('transport') == 'archive':
                receipt['message'] = ('本地归档可读，部分样本备案仍待核对' if result.metadata.get('partial')
                                      else '本地归档读取通过，样本财务事实已核对')
                receipt['archive_latest_filing_date'] = result.metadata.get('archive_latest_filing_date')
        except (SourceError, ValueError, OSError, TypeError) as exc:
            receipt.update(status='failed', error_category=exc.category if isinstance(exc, SourceError) else 'configuration' if isinstance(exc, MissingSourceCredentialError) else 'upstream',
                           message=str(exc) if isinstance(exc, (SourceError, MissingSourceCredentialError)) else '连接测试未成功，请检查配置或运行日志')
        write_json(self.store.root / 'connection_tests' / f'{name}.json', receipt, private=True)
        return receipt

    def set_schedules(self, schedules: list[dict]) -> dict:
        from app.data_providers.pbcio import configured_datasets

        known = {spec["name"]: set(spec.get("datasets", [])) for spec in self.source_specs()}
        for schedule in schedules:
            request = schedule.get("request", {})
            source, dataset = request.get("source"), request.get("dataset")
            if dataset not in known.get(source, set()):
                raise ValueError("调度引用了未注册的来源或数据集")
            if int(schedule.get("interval_minutes", 60)) < 5:
                raise ValueError("研究数据更新间隔至少五分钟")
        with self._lock:
            config = self.config()
            effective = []
            for plan in schedules:
                request = plan["request"]
                saved = config["sources"].get(request["source"], {})
                if (plan.get("enabled") and not request.get("params", {}).get("follow_routes")
                        and (not saved.get("enabled")
                             or request["dataset"] not in configured_datasets(request["source"], saved.get("config", {})))):
                    plan = {**plan, "enabled": False, "paused_with_source": True}
                effective.append(plan)
            config["schedules"] = effective
            write_json(self.config_path, config, private=True)
        return {"schedules": effective}

    def submit(self, source: str, dataset: str, params: dict, priority: int = 1) -> dict:
        saved = self.config()["sources"].get(source, {})
        if params.get("only_pending_valuation_dates") and (source != "csrc_eid" or dataset not in VALUATION_DATASETS or params.get("symbol")):
            raise ValueError("仅补待核估值日适用于证监会全市场净值和货币基金收益")
        if params.get("use_archived_filings") and (source != "csrc_eid" or dataset not in REFERENCE_DATASETS or params.get("symbol")):
            raise ValueError("从归档公告批量补录适用于证监会基金档案和基金经理，请选公告日期")
        if source == "csrc_eid" and (params.get("all_symbols") or params.get("symbols")):
            if dataset == "fund_filings":
                raise ValueError("请填写一个基金主代码，或留空按公告日同步")
            raise ValueError("请选择一个完整基金份额代码，或留空按估值日同步")
        coordinator = bool(params.get("all_symbols") and params.get("follow_routes"))
        if not saved.get("enabled") and not coordinator:
            raise ValueError("请先在数据源中启用该来源")
        if coordinator:
            return {"job": self.jobs.submit({"source": source, "dataset": dataset, "params": params}, priority=priority)}
        if params.get("all_symbols"):
            market = params.get("market", "")
            asset_type = params.get("asset_type", "stock")
            if params.get("catalog_source"):
                catalog = self.store.rows("catalog", source=str(params["catalog_source"]), limit=100000)
                symbols = sorted({row["symbol"] for row in catalog if (not market or row.get("market") == market) and (not asset_type or row.get("asset_type") == asset_type)})
            else:
                symbols = [row["symbol"] for row in self.catalog(market=market, asset_type=asset_type, limit=100000)["items"]]
            if not symbols:
                raise ValueError("标的目录为空，请先同步目录")
            requests = []
            for offset in range(0, len(symbols), 25):
                batch = {key: value for key, value in params.items() if key != "all_symbols"}
                batch["symbols"] = symbols[offset:offset + 25]
                requests.append(self.jobs.submit({"source": source, "dataset": dataset, "params": batch}, priority=priority))
            return {"jobs": requests, "symbols": len(symbols)}
        return {"job": self.jobs.submit({"source": source, "dataset": dataset, "params": params}, priority=priority)}

    def collect(self, request: dict) -> dict:
        from app.data_providers.pbcio import SourceError

        source, dataset = request.get("source", ""), request.get("dataset", "")
        params = request.get("params", {})
        # 非任务路径没有 job_id，缺省不写键，避免回执出现 null 冒充任务回执。
        trace = {"requested_start_date": params.get("start_date"), "requested_end_date": params.get("end_date"), "requested_date": params.get("date"), "requested_symbol": params.get("symbol")}
        if request.get("_job_id"):
            trace["job_id"] = request["_job_id"]
        previous_receipt = None
        if dataset in {"fund_profiles", "fund_nav"}:
            previous_receipt = read_json(
                self.store.root / "source_health" / f"{source}.json", {},
            ).get(dataset)
        try:
            result = self._collect(request)
        except Exception as exc:
            if source in {spec["name"] for spec in self.source_specs()}:
                failure = {
                    "status": "failed",
                    "error_category": exc.category if isinstance(exc, SourceError) else type(exc).__name__,
                    "error": str(exc)[:300] if isinstance(exc, (SourceError, ValueError)) else "取数或发布未成功，保留上次有效数据",
                    **({"details": exc.details} if isinstance(exc, SourceError) and exc.details else {}),
                    **trace,
                }
                if (
                    dataset in {"fund_profiles", "fund_nav"}
                    and previous_receipt
                    and previous_receipt.get("status") in {"succeeded", "partial"}
                ):
                    if "coverage" in previous_receipt:
                        failure["coverage"] = previous_receipt["coverage"]
                    failure["last_success"] = {
                        key: previous_receipt.get(key)
                        for key in (
                            "status", "rows_received", "generation",
                            "coverage", "checked_at", "job_id",
                        )
                        if key in previous_receipt
                    }
                self._source_health(source, dataset, failure)
            raise
        if not isinstance(result, dict):
            raise SourceError(source, "provider", "数据源未返回有效结果，本次未发布")
        if not result.get("queued_jobs"):
            receipt = read_json(self.store.root / "source_health" / f"{source}.json", {}).get(dataset)
            if receipt:
                metadata = result.get("metadata") or {}
                if metadata.get("coverage_scope") == "publisher_observations":
                    receipt.update({key: metadata[key] for key in (
                        "coverage_scope", "observed_start", "observed_end", "observed_days",
                    )})
                    trace.update(requested_start_date=metadata["requested_start"],
                                 requested_end_date=metadata["requested_end"])
                    if metadata.get("unavailable_years"):
                        receipt["unavailable_years"] = metadata["unavailable_years"]
                self._source_health(source, dataset, {**receipt, **trace})
        return result

    def _collect(self, request: dict) -> dict:
        from app.data_providers.pbcio import SourceError, create_provider

        source = request["source"]
        spec = next((item for item in self.source_specs() if item["name"] == source), None)
        if spec is None:
            raise SourceError(source, "unknown_source", "未知研究数据源")
        saved = self.config()["sources"].get(source, {})
        params = dict(request.get("params", {}))
        if params.get("all_symbols") and params.get("follow_routes"):
            config = self.config()
            groups: dict[str, list[str]] = {}
            for row in self.catalog(market=str(params.get("market", "")), asset_type=str(params.get("asset_type", "stock")), limit=100000)["items"]:
                chosen = config["routes"].get(f"{request['dataset']}:{row['symbol']}") or (config["routes"].get("daily:US") if request["dataset"] == "daily" and row.get("market") == "US" and row.get("asset_type") == "stock" else None) or config["routes"].get(request["dataset"]) or source
                groups.setdefault(chosen, []).append(row["symbol"])
            if not groups:
                raise ValueError("当前目录为空，请先更新市场目录")
            queued, disabled = [], []
            for provider, symbols in groups.items():
                if not config["sources"].get(provider, {}).get("enabled"):
                    disabled.append({"source": provider, "symbols": len(symbols)})
                    continue
                batch_size = 10000 if provider == "nasdaq" and request["dataset"] == "trading_status" else 25
                for offset in range(0, len(symbols), batch_size):
                    batch = {key: value for key, value in params.items() if key not in {"all_symbols", "follow_routes"}}
                    batch["symbols"] = symbols[offset:offset + batch_size]
                    queued.append(self.jobs.submit({"source": provider, "dataset": request["dataset"], "params": batch}, priority=int(request.get("priority", 2))))
            return {"queued_jobs": len(queued), "child_job_ids": [job["id"] for job in queued], "source_counts": {key: len(value) for key, value in groups.items()}, "disabled_sources": disabled, "metadata": {"partial": bool(disabled)}}
        if not saved.get("enabled"):
            reason = "数据源已停用，本次未请求接口"
            self._source_health(source, request["dataset"], {"status": "skipped", "rows_received": 0, "error": reason})
            return {"skipped": True, "source": source, "dataset": request["dataset"], "rows_received": 0, "reason": reason}
        latest_days = params.pop("latest_business_days", None)
        if latest_days:
            scope = scope_watermark_key(source, request["dataset"], params)
            path = self.store.root / "watermarks" / (scope.replace(":", "-") + ".json")
            state = read_json(path, {})
            previous = state.get("last_successful_date")
            if not previous:
                entries = self.store.manifest()["datasets"].get(request["dataset"], {}).get(source, {})
                published = [entry.get("latest_observed_date") or entry.get("last_date") for key, entry in entries.items() if key.startswith("__all__")]
                previous = max((day for day in published if day), default=None)
            planner = {**params, "latest_business_days": int(latest_days)}
            if previous:
                planner["backfill_cursor"] = previous
            seen = set()
            unresolved = []
            for job in self.jobs.list(100000):
                old = job.get("request", {})
                old_params = old.get("params", {})
                stamp = old_params.get("date")
                if old.get("source") != source or old.get("dataset") != request["dataset"] or not stamp or stamp in seen:
                    continue
                if scope_watermark_key(source, request["dataset"], old_params) != scope:
                    continue
                seen.add(stamp)
                if job["status"] in {"failed", "partial", "queued", "running"}:
                    unresolved.append(stamp)
            if unresolved and (not previous or min(unresolved) < previous):
                planner["backfill_cursor"] = min(unresolved)
            plan = date_batches(planner, previous, datetime.now(ZoneInfo("Asia/Shanghai")).date())
            jobs = [self.jobs.submit({"source": source, "dataset": request["dataset"], "params": child}, priority=int(request.get("priority", 0))) for child in plan["requests"]]
            return {"queued_jobs": len(jobs), "child_job_ids": [job["id"] for job in jobs], "dates": plan["dates"], "remaining": plan["remaining"], "backfill_cursor": plan["backfill_cursor"], "scope": scope}
        if params.get("all_symbols"):
            queued = self.submit(source, request["dataset"], params, int(request.get("priority", 2)))
            return {"queued_jobs": len(queued.get("jobs", [])), "child_job_ids": [job["id"] for job in queued.get("jobs", [])], "symbols": queued.get("symbols", 0)}
        rolling = params.pop("rolling_days", None)
        if rolling:
            is_sec_financials = source == "sec" and request["dataset"] == "financials"
            today = datetime.now(ZoneInfo("America/New_York" if is_sec_financials else "Asia/Shanghai")).date()
            if source == "csrc_eid" and not params.get("symbol"):
                today -= timedelta(days=1)
            first = today - timedelta(days=int(rolling))
            if request["dataset"] in {"daily", "series", "futures_daily", "yield_curve", "adj_factor"}:
                entries = self.store.manifest()["datasets"].get(request["dataset"], {}).get(source, {})
                wanted = params.get("symbols") or ([params["symbol"]] if params.get("symbol") else [])
                for symbol in wanted:
                    entry = entries.get(symbol)
                    if entry and entry.get("last_date"):
                        first = min(first, date.fromisoformat(entry["last_date"]) - timedelta(days=int(rolling)))
                    elif request["dataset"] == "daily":
                        first = min(first, today - timedelta(days=366))
            if is_sec_financials:
                params.pop("start_date", None)
                params.pop("end_date", None)
                params.update(filed_since=first.isoformat(), as_of=today.isoformat())
            else:
                params.update(start_date=first.isoformat(), end_date=today.isoformat())
        if source == "csrc_eid" and request["dataset"] in REFERENCE_DATASETS and params.get("use_archived_filings"):
            plans, pending = plan_archived_fund_summaries(self.store, request["dataset"], params)
            batch_metadata = {"from_archived_filings": True, "manager_products_without_summary": len(pending),
                              "partial": bool(pending), "failed_symbols": pending}
            if not plans:
                reason = ("已归档经理变更公告，请补入对应基金的历史产品概要"
                          if pending else "所选日期未找到归档概要，请先同步基金公告")
                self._source_health(source, request["dataset"],
                                    {"status": "partial" if pending else "skipped", "rows_received": 0, "error": reason})
                return {"skipped": not pending, "rows_received": 0, "reason": reason, "metadata": batch_metadata}
            priority = int(request.get("priority", 1))
            jobs = self.jobs.submit_many(plans, priority=priority, reuse_succeeded=True)
            return {"queued_jobs": len(jobs), "child_job_ids": [job["id"] for job in jobs], "symbols": len(plans),
                    "metadata": batch_metadata}
        market_csrc = source == "csrc_eid" and not params.get("symbol") and request["dataset"] in VALUATION_DATASETS | {"fund_filings"}
        refresh_directory = market_csrc and saved.get("config", {}).get("refresh_fund_catalog") is True
        catalog_receipt = None
        if market_csrc and request["dataset"] in VALUATION_DATASETS:
            from app.data_providers.pbcio.csrc_eid import request_window

            first, last = request_window(params)
            pending_only = params.pop("only_pending_valuation_dates", False) is True
            if first != last or pending_only:
                plan = valuation_dates_to_check(self.store, self.jobs, request["dataset"], first, last, pending_only=pending_only)
                days = plan["valuation_dates_queued"]
                if not days:
                    reason = "所选估值日已有可复用的归档或原始披露核对回执"
                    self._source_health(source, request["dataset"], {"status": "skipped", "rows_received": 0, "error": reason})
                    return {"skipped": True, "rows_received": 0, "reason": reason, "metadata": plan}
                scope = {key: value for key, value in params.items() if key not in {"start_date", "end_date", "date"}}
                if refresh_directory:
                    plan["fund_directory_refresh"] = self._refresh_csrc_fund_catalog()
                    scope["fund_catalog_checked"] = True
                tasks = [{"source": source, "dataset": request["dataset"], "params": {**scope, "date": day}}
                         for day in days]
                jobs = self.jobs.submit_many(tasks, priority=int(request.get("priority", 1)))
                return {"queued_jobs": len(jobs), "child_job_ids": [job["id"] for job in jobs], "metadata": plan}
            params["date"] = first.isoformat()
        if refresh_directory:
            if request["dataset"] == "fund_filings":
                from app.data_providers.pbcio.csrc_eid import request_window

                first, last = request_window(params, "基金公告")
                if (last - first).days > 30:
                    raise SourceError(source, "input", "全市场基金公告一次最多查询相差 30 天的公告日区间")
            existing = self._fuyao_fund_catalog_snapshot() if params.get("fund_catalog_checked") is True else None
            catalog_receipt = {**existing, "status": "reused"} if existing else self._refresh_csrc_fund_catalog()
        registrations = None
        archived_fund_summaries = None
        try:
            connection_config = resolve_credentials(spec, saved, self.data_dir)
            provider_config = dict(connection_config)
            if source == "sec" and request["dataset"] in {"company_profiles", "financials", "filings"}:
                wanted = {str(value).removesuffix(".US").replace("-", ".").upper()
                          for value in params.get("symbols") or [params.get("symbol") or ""]}
                provider_config["cik_hints"] = {
                    str(row.get("native_symbol") or row["symbol"].removesuffix(".US")).replace("-", ".").upper(): str(row["cik"])
                    for row in self.store.rows("issuer_reference", source="sec", limit=1000000)
                    if row.get("cik") and str(row.get("native_symbol") or row["symbol"].removesuffix(".US")).replace("-", ".").upper() in wanted
                }
            if source == "csrc_eid":
                provider_config["fund_share_symbols"] = self._registered_fund_share_codes()
                if request["dataset"] == "fund_nav":
                    registrations = self._fund_nav_registrations()
                    provider_config["fund_nav_registrations"] = registrations
                if request["dataset"] in REFERENCE_DATASETS and "archived_record_ids" in params:
                    archived_fund_summaries = read_archived_fund_summaries(self.store, params)
                    provider_config["archived_fund_summaries"] = archived_fund_summaries
            provider = create_provider(source, provider_config)
            result = provider.fetch(request["dataset"], params)
            if catalog_receipt:
                result.metadata["fund_directory_refresh"] = catalog_receipt
        except Exception as exc:
            error = SourceError(source, "configuration", str(exc)) if isinstance(exc, MissingSourceCredentialError) else exc
            self._source_health(source, request["dataset"], {
                "status": "failed", "error_category": error.category if isinstance(error, SourceError) else type(error).__name__,
                "error": str(error)[:300] if isinstance(error, SourceError) else "取数未成功，保留上次发布",
            })
            if error is not exc:
                raise error from None
            raise
        current = self.config()["sources"].get(source, {})
        try:
            same_credentials = resolve_credentials(spec, current, self.data_dir) == connection_config
        except MissingSourceCredentialError:
            same_credentials = False
        if current != saved or not same_credentials:
            raise SourceError(source, "configuration_changed", "来源配置在取数期间改变，本次未发布，保留上次有效数据；请按当前配置重试")
        if request["dataset"] == "futures_daily" and params.get("actual_equity_contracts"):
            result.rows = [row for row in result.rows if re.fullmatch(r"(?:IF|IH|IC|IM)\d{4}\.CFX", str(row.get("symbol", "")))]
        failures = [{key: item[key] for key in ("symbol", "category", "message", "retry_after", "access_stage") if key in item}
                    for item in result.metadata.get("failed_symbols", []) if isinstance(item, dict)]
        blocking = [item for item in failures if item.get("category") not in {"empty", "no_data"}]
        if not result.rows and (blocking or (result.metadata.get("partial") and not failures)):
            from app.data_providers.pbcio import SourceError

            categories = {str(item.get("category") or "upstream") for item in blocking}
            category = next(iter(categories)) if len(categories) == 1 else "partial"
            details = {"partial": True, "failed_symbols": failures}
            if source == "csrc_eid" and request["dataset"] == "fund_filings":
                details = {**result.metadata, **details}
            raise SourceError(source, category, f"该批次全部标的未成功（{category}），保留上次有效数据", details=details)
        if not result.rows and (result.metadata.get("no_new_filings") or result.metadata.get("no_new_fund_notices")):
            reason = ("所选日期内暂无基金资料或经理变更公告，保留已发布记录"
                      if result.metadata.get("no_new_fund_notices") else "官方申报目录在所选日期内暂无新财报，保留已发布记录")
            if result.metadata.get("source_transport") == "sec_local_bulk":
                reason = "当前本机 SEC 归档内未见所选日期的新财报，保留已发布记录"
            self._source_health(source, request["dataset"], {"status": "skipped", "rows_received": 0, "filing_window": result.metadata.get("filing_window")})
            return {"skipped": True, "source": source, "dataset": request["dataset"], "rows_received": 0,
                    "reason": reason, "metadata": result.metadata}
        if not result.rows and params.get("date"):
            reason = "该日暂无发布，未改变数据版本"
            if source == "csrc_eid" and request["dataset"] in VALUATION_DATASETS:
                if result.metadata.get("raw_record_count") == 0:
                    reason = "该估值日接口未返回原始披露"
                else:
                    measure = "单位净值" if request["dataset"] == "fund_nav" else "货币基金收益"
                    reason = f"该估值日有原始披露，暂未取得可归档的{measure}"
            self._source_health(source, request["dataset"], {"status": "skipped", "rows_received": 0, "observation_date": params["date"], "error": reason})
            return {"skipped": True, "source": source, "dataset": request["dataset"], "rows_received": 0,
                    "reason": reason, "metadata": result.metadata}
        if not result.rows:
            from app.data_providers.pbcio import SourceError

            raise SourceError(source, "empty", "请求窗口未返回可发布记录，已保留上次有效数据；需核对来源实际最新日期，空结果不证明窗口完整", details={"failed_symbols": failures} if failures else None)
        if request["dataset"] == "daily":
            normal, revision_jobs = self._validate_price_revision(source, params, result.rows, int(request.get("priority", 1)))
            result.rows = normal
            if revision_jobs:
                result.metadata.update(partial=bool(normal), deferred_revisions=revision_jobs)
                if not normal:
                    return {"queued_jobs": len(revision_jobs), "child_job_ids": revision_jobs, "revision_jobs": revision_jobs, "reason": "重叠历史发生变化，等待同源全窗口修订；保留上次有效发布"}
        dataset = request["dataset"]
        if dataset == "catalog" and (result.metadata.get("catalog_role") or result.metadata.get("role")) == "issuer_reference":
            dataset = "issuer_reference"
        if dataset == "catalog" and result.rows and result.rows[0].get("catalog_role") == "issuer_reference":
            dataset = "issuer_reference"
        metadata = dict(result.metadata)
        if params.get("force_full_refresh"):
            metadata["replace_entities"] = True
        if dataset == "catalog" and source == "nasdaq" and not any(params.get(key) for key in ("symbol", "symbols", "limit", "offset")):
            metadata["replace_source"] = True
        if dataset in {"catalog", "issuer_reference"}:
            if any(params.get(key) for key in ("symbol", "symbols", "limit", "offset", "q", "name")):
                metadata["incremental"] = True
            scope = {key: params[key] for key in ("market", "asset_type", "level", "industry_type") if key in params}
            if scope:
                metadata["scope"] = scope
        with self._lock:
            if self.config()["sources"].get(source, {}) != saved:
                raise SourceError(source, "configuration_changed", "来源配置在取数期间改变，本次未发布，保留上次有效数据")
            if registrations is not None and self._fund_nav_registrations() != registrations:
                raise SourceError(source, "configuration_changed", "基金份额登记证据在取数期间改变，请按当前证据重试")
            if archived_fund_summaries is not None:
                read_archived_fund_summaries(self.store, params)
            committed = self.store.publish(dataset, source, result.rows, metadata, entity_metadata=result.entity_metadata)
        issues_path = self.store.root / "source_issues.json"
        with self.store._publish_guard():
            issues = read_json(issues_path, [])
            changed = False
            for issue in issues:
                missing = issue.get("missing_dates", [])
                if issue.get("status") != "open" or issue.get("source") != source or issue.get("dataset") != dataset or not missing:
                    continue
                available = {row["date"] for row in self.store.rows(dataset, source=source, symbol=issue.get("symbol"), start=min(missing), end=max(missing))}
                if set(missing) <= available:
                    from .store import now_iso

                    issue.update(status="resolved", resolved_at=now_iso(), resolved_by_job=request.get("_job_id"))
                    changed = True
            if changed:
                write_json(issues_path, issues, private=True)
        if params.get("date"):
            scope = scope_watermark_key(source, dataset, params)
            path = self.store.root / "watermarks" / (scope.replace(":", "-") + ".json")
            with self.store._publish_guard():
                state = read_json(path, {})
                actual = max((row["date"] for row in result.rows if row.get("date")), default=None)
                success = watermark_after_publish(state.get("last_successful_date"), actual, published=True, rows_received=committed["rows_received"], partial=bool(metadata.get("partial")))
                write_json(path, {"scope": scope, "last_successful_date": success}, private=True)
        if dataset == "daily":
            self.evaluate_reminders({row["symbol"] for row in result.rows})
        health = {
            "status": "partial" if metadata.get("partial") else "succeeded",
            "rows_received": committed["rows_received"],
            "generation": committed["generation"],
        }
        if request.get("_job_id"):
            health["job_id"] = request["_job_id"]
        if request["dataset"] in {"fund_profiles", "fund_nav"}:
            coverage = next(
                (
                    row for row in self.store.coverage()
                    if row["dataset"] == request["dataset"] and row["source"] == source
                ),
                None,
            )
            if coverage is not None:
                health["coverage"] = {
                    key: coverage[key]
                    for key in (
                        "symbols", "rows", "first_date", "last_date",
                        "record_first_date", "record_last_date", "updated_at",
                    )
                    if key in coverage
                }
                # 回执 rows 与 coverage rows 统计已发布分区累计记录，避免两处口径打架。
                health["rows_received"] = coverage["rows"]
                first = coverage.get("first_date") or coverage.get("record_first_date")
                last = coverage.get("last_date") or coverage.get("record_last_date")
                if first:
                    health["first_date"] = first
                if last:
                    health["last_date"] = last
        self._source_health(source, request["dataset"], health)
        return {**committed, "source": source, "dataset": request["dataset"], "metadata": result.metadata}

    def _validate_price_revision(self, source: str, params: dict, rows: list[dict], priority: int) -> tuple[list[dict], list[dict]]:
        """Partial-day updates cannot rewrite adjusted history one short slice at a time."""
        grouped: dict[str, list[dict]] = {}
        for row in rows:
            market = row.get("market") or ("US" if row["symbol"].endswith(".US") else "CN")
            zone = ZoneInfo("America/New_York" if market == "US" else "Asia/Hong_Kong" if market == "HK" else "Asia/Shanghai")
            local = datetime.now(zone)
            cutoff = (16, 15) if market in {"US", "HK"} else (15, 15)
            row["quote_state"] = "future_unverified" if row["date"] > local.date().isoformat() else "provisional" if row["date"] == local.date().isoformat() and (local.hour, local.minute) < cutoff else "final"
            grouped.setdefault(row["symbol"], []).append(row)
        entries = self.store.manifest()["datasets"].get("daily", {}).get(source, {})
        normal, deferred = [], []
        for symbol, incoming in grouped.items():
            entry = entries.get(symbol)
            if params.get("force_full_refresh"):
                if entry and entry.get("first_date") and min(row["date"] for row in incoming) > entry["first_date"]:
                    raise ValueError("同源全窗口重拉未覆盖原始起点，保留旧版并等待补齐")
                normal.extend(incoming)
                continue
            previous = {row["date"]: row for row in self.store.rows("daily", source=source, symbol=symbol, start=min(row["date"] for row in incoming), end=max(row["date"] for row in incoming))} if entry else {}
            changed = False
            for row in incoming:
                old = previous.get(row["date"])
                if not old or row["quote_state"] == "provisional" or old.get("quote_state") == "provisional":
                    continue
                if old.get("price_basis") != row.get("price_basis"):
                    changed = True
                for field in ("open", "high", "low", "close"):
                    a, b = old.get(field), row.get(field)
                    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-5):
                        changed = True
            if changed:
                full = {key: value for key, value in params.items() if key not in {"symbols", "rolling_days", "date"}}
                full.update(symbol=symbol, start_date=entry["first_date"], end_date=params.get("end_date") or datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat(), force_full_refresh=True)
                job = self.jobs.submit({"source": source, "dataset": "daily", "params": full}, priority=priority)
                deferred.append({"symbol": symbol, "job_id": job["id"]})
            else:
                normal.extend(incoming)
        return normal, deferred

    def _source_health(self, source: str, dataset: str, result: dict) -> None:
        from .store import now_iso

        path = self.store.root / "source_health" / f"{source}.json"
        with self.store._publish_guard():
            health = read_json(path, {})
            health[dataset] = {**result, "checked_at": now_iso()}
            write_json(path, health, private=True)

    def _project_native_pipeline_health(self) -> dict:
        from app.services.pipeline_jobs import job_store

        path = self.store.root / "source_health" / "native_pipeline.json"
        existing = read_json(path, {})

        def classify(job: dict) -> str | None:
            """pipeline / repair / other / None(无法确认)。

            识别顺序: receipt.operation → pipeline_mode 日志 → 创建时 init 作业标识。
            repair 永不参与投影; 无任何标识的失败作业无法排除是执行前失败的
            pipeline 作业, 由调用方按「无法确认」处理。
            """
            result = job.get("result") if isinstance(job.get("result"), dict) else {}
            receipt = result.get("pipeline_receipt")
            if isinstance(receipt, dict):
                operation = receipt.get("operation")
                if operation == "pipeline":
                    return "pipeline"
                if operation == "repair":
                    return "repair"
            modes = [
                entry.get("msg")
                for entry in job.get("log", [])
                if isinstance(entry, dict) and entry.get("stage") == "pipeline_mode"
            ]
            if modes:
                if modes[-1] == "pipeline":
                    return "pipeline"
                if modes[-1] == "repair":
                    return "repair"
            kinds = [
                entry.get("msg")
                for entry in job.get("log", [])
                if isinstance(entry, dict) and entry.get("stage") == "init"
            ]
            if kinds:
                return "pipeline" if kinds[-1] == "daily_pipeline" else "other"
            return None

        try:
            snapshot = job_store.recent_snapshot(50)
            terminal = [
                summary for summary in snapshot.get("jobs", [])
                if summary.get("status") in {"succeeded", "failed", "partial"}
            ]
            # 执行前失败的作业 started_at 为空, 快照默认按 started_at 排序会把它们
            # 埋在队尾; 按 finished_at 重排, 保证「最新终态」先被判定。
            terminal.sort(
                key=lambda summary: str(summary.get("finished_at") or summary.get("started_at") or ""),
                reverse=True,
            )
            selected = None
            unconfirmed = None
            for summary in terminal:
                full = job_store.get(summary["id"]) or summary
                kind = classify(full)
                if kind == "pipeline":
                    selected = full
                    break
                if kind in {"repair", "other"}:
                    continue
                if str(full.get("status")) in {"failed", "partial"}:
                    # 无法确认类型且已失败: 不能静默沿用更早的成功回执。
                    unconfirmed = full
                    break
                # 无法确认类型但成功: 成功的 pipeline 作业必然带 receipt, 故非管道作业。
            if unconfirmed is not None:
                return {
                    **existing,
                    "_projection_error": {
                        "status": "projection_error",
                        "error_category": "unconfirmed_failed_job",
                        "error": (
                            f"最近终态失败任务 {unconfirmed.get('id')} 无法确认是否为管道作业, "
                            f"以下回执可能不是最新状态: {unconfirmed.get('error') or ''}"
                        )[:300],
                        "job_id": str(unconfirmed.get("id") or ""),
                        "checked_at": str(unconfirmed.get("finished_at") or ""),
                    },
                }
            if selected is None:
                return existing

            job_id = str(selected.get("id") or "")
            job_status = str(selected.get("status") or "failed")
            result = selected.get("result") if isinstance(selected.get("result"), dict) else {}
            receipt = result.get("pipeline_receipt") if isinstance(result.get("pipeline_receipt"), dict) else None
            if receipt is None and job_status in {"failed", "partial"}:
                # job_store.fail() 不保留 result; 软失败回执由管道按 job_id 归档取回,
                # Dataset 级状态不因 job 聚合失败被改写。
                receipt = _archived_pipeline_receipt(self.data_dir, job_id)
            has_run_started = any(
                isinstance(entry, dict) and entry.get("stage") == "pipeline_mode"
                for entry in selected.get("log", [])
            )
            target_date = str(
                (receipt or {}).get("target_date")
                or str(selected.get("started_at") or selected.get("finished_at") or "")[:10]
            )
            checked_at = str(selected.get("finished_at") or (receipt or {}).get("checked_at") or "")
            base = {
                "job_id": job_id,
                "target_date": target_date,
                "checked_at": checked_at,
                "projection_source": "pipeline_job_receipt",
                "error": selected.get("error"),
            }
            if (
                not receipt
                or receipt.get("operation") != "pipeline"
                or receipt.get("status") != job_status
            ):
                if not receipt:
                    # 已确认是管道作业却拿不到回执: 进入 run_now 前失败与
                    # 执行中崩溃都不得沿用旧成功, 一律显示 projection_error。
                    reason = (
                        "pipeline_failed_before_run"
                        if job_status in {"failed", "partial"} and not has_run_started
                        else "missing_pipeline_receipt"
                    )
                else:
                    reason = "receipt_status_mismatch"
                health = {
                    dataset: {
                        **base,
                        "status": "projection_error",
                        "rows_received": None,
                        "latest_date": None,
                        "error_category": reason,
                    }
                    for dataset in _NATIVE_PIPELINE_DATASETS
                }
            else:
                # receipt 是 Dataset 级事实源: 只复制各 Dataset 自己的 status。
                health = {}
                for dataset in _NATIVE_PIPELINE_DATASETS:
                    entry = receipt.get("datasets", {}).get(dataset)
                    if not isinstance(entry, dict):
                        health[dataset] = {
                            **base,
                            "status": "projection_error",
                            "rows_received": None,
                            "latest_date": None,
                            "error_category": "missing_dataset_receipt",
                        }
                        continue
                    health[dataset] = {
                        **base,
                        "status": str(entry.get("status") or job_status),
                        "rows_received": entry.get("rows_received"),
                        "latest_date": entry.get("latest_date"),
                        "error_category": entry.get("error_category"),
                        "error": entry.get("error"),
                    }
            if health != existing:
                with self.store._publish_guard():
                    write_json(path, health, private=True)
            return health
        except Exception as exc:  # noqa: BLE001
            from .store import now_iso

            return {
                **existing,
                "_projection_error": {
                    "status": "projection_error",
                    "error_category": type(exc).__name__,
                    "error": str(exc)[:300],
                    "checked_at": now_iso(),
                },
            }

    def _native_catalog_frames(self) -> tuple:
        if self.repository is None:
            return ()
        return tuple((asset_type, getattr(self.repository, method)()) for asset_type, method in (
            ("stock", "get_instruments"), ("index", "get_index_instruments"), ("fund", "get_etf_instruments"),
        ))

    def _local_catalog(self, frames: tuple | None = None) -> list[dict]:
        output = []
        for asset_type, frame in self._native_catalog_frames() if frames is None else frames:
            if frame.is_empty():
                continue
            for row in frame.to_dicts():
                if row.get("symbol"):
                    output.append({
                        **row, "asset_type": asset_type, "market": "CN", "currency": "CNY",
                        "source": "tsp", "category": row.get("category") or ("宽基" if row["symbol"] in _BROAD_CN else "待分类" if asset_type == "index" else ""),
                    })
        output.extend({
            "symbol": symbol, "name": name, "market": market, "native_symbol": native,
            "asset_type": "index", "category": category, "currency": "USD" if market == "US" else "HKD",
            "source": "registry", "status": "目录已登记，行情按覆盖记录验收",
        } for symbol, name, market, native, category in _INDEX_SEEDS)
        return output

    def _published_catalog(self) -> list[dict]:
        manifest = self.store.manifest()
        datasets = manifest["datasets"]
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        keys = ("catalog", "fund_profiles", "fund_classifications", "fund_managers", "company_profiles", "bond_profiles")
        routes = {key: value for key, value in self.config()["routes"].items()
                  if key.split(":", 1)[0] in {"fund_classifications", "fund_managers"}}
        identity = (today, tuple((key, source, entity, entry.get("sha256") or entry.get("path"))
                                 for key in keys for source, entries in sorted(datasets.get(key, {}).items())
                                 for entity, entry in sorted(entries.items())), tuple(sorted(routes.items())))
        with self._lock, self.store.read_snapshot(manifest):
            if identity == self._catalog_key:
                return self._catalog_rows
            rows = [(row, "catalog") for row in self.store.rows("catalog", limit=1000000)]
            catalogue_sources = {row["symbol"]: row.get("source", "") for row, _ in rows if row.get("asset_type") == "fund"}
            rows.extend(({**row, "asset_type": "fund", "market": "CN"}, "fund_profiles") for row in self.store.rows("fund_profiles", limit=1000000))
            rows.extend(({**row, "asset_type": "bond"}, "bond_profiles")
                        for row in self.store.rows("bond_profiles", limit=1000000)
                        if not row["date"] or row["date"] <= today)
            published_classifications = self.store.rows("fund_classifications", limit=1000000)
            categories = {row["symbol"]: row for row in published_classifications}
            categories_by_source = {(row["symbol"], row["source"]): row for row in published_classifications}
            classifications_by_fund_code = {row["fund_code"]: row for row in published_classifications
                                            if row.get("source") == "eastmoney" and row.get("fund_code")
                                            and row.get("classification_basis") == "published_directory_field"}
            secondary = {(row["symbol"], row["source"]): projected for row, dataset in rows
                         if dataset == "fund_profiles" and (projected := profile_classification(row))}
            by_manager_source: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
            manager_rows = self.fund_managers.catalog_rows(manifest)
            if manager_rows is None:
                manager_rows = self.store.rows("fund_managers", limit=1000000)
            for row in manager_rows:
                by_manager_source[row["symbol"]][row["source"]].append(row)
            managers = {}
            for symbol, groups in by_manager_source.items():
                chosen, available = manager_source(
                    groups, routes.get(f"fund_managers:{symbol}") or routes.get("fund_managers", ""),
                    catalogue_sources.get(symbol, ""),
                )
                current = [row["name"] for row in manager_appointments(groups.get(chosen, []), today)
                           if row["appointment_state"] == "current"]
                managers[symbol] = ("、".join(dict.fromkeys(current)), chosen, available)
            output = []
            operations = fund_operations(rows)
            issuers = {row["symbol"]: row for row in self.store.rows("company_profiles", source="sec", limit=1000000)}
            for original, dataset in rows:
                row = dict(original)
                if row.get("asset_type") == "fund":
                    if row.get("classification_basis") == WIND_SECONDARY_CLASSIFICATION:
                        row.pop("invest_type", None)
                    if row.get("invest_type"):
                        row["invest_type_provenance"] = {"source": row.get("source"), "dataset": dataset, "field": "invest_type"}
                    symbol = row["symbol"]
                    explicit = routes.get(f"fund_classifications:{symbol}") or routes.get("fund_classifications", "")
                    published = categories_by_source.get((symbol, explicit)) if explicit else categories.get(symbol)
                    if not published and explicit in ("", "eastmoney") and re.fullmatch(r"\d{6}\.(SH|SZ)", symbol):
                        published = classifications_by_fund_code.get(symbol.split(".")[0])
                    projected = (secondary.get((symbol, explicit)) if explicit
                                 else secondary.get((symbol, "wind")) or secondary.get((symbol, "csrc_eid")))
                    classification = select_classification(published, projected, explicit)
                    fine = classification.get("category") or classification.get("fund_type")
                    if fine:
                        row.update(category=fine, classification_source=classification.get("source"),
                                   classification_provider=classification.get("classification_provider"),
                                   classification_status="detailed_published")
                    else:
                        broad = None if row.get("classification_basis") == WIND_SECONDARY_CLASSIFICATION else row.get("category")
                        row.update(category=broad or row.get("fund_type") or "待分类", classification_status="broad_only")
                    if row.get("operation_type"):
                        row["source_reported_operation_type"] = row["operation_type"]
                    row.update(operations.get(row["symbol"], {"operation_type": None, "operation_type_basis": None,
                                                           "operation_type_status": "not_reported", "operation_type_provenance": None}))
                    row["manager"], row["manager_source"], row["manager_available_sources"] = managers.get(symbol, ("", "", []))
                elif row.get("asset_type") == "stock" and row.get("market") == "US":
                    row.update(issuer_attributes(row["symbol"], issuers.get(row["symbol"], {})))
                output.append(row)
            self._catalog_rows, self._catalog_key = output, identity
            return output

    def _registered_fund_share_codes(self) -> dict[str, set[str]]:
        from app.data_providers.pbcio.csrc_eid import FUND_SHARE_CODE

        shares: dict[str, set[str]] = defaultdict(set)
        with self.store.read_snapshot(self.store.manifest()):
            catalog = [row for row in self.store.rows("catalog", limit=1000000)
                       if row.get("market") == "CN" and row.get("asset_type") == "fund"]
            for row in catalog + self.store.rows("fund_profiles", limit=1000000):
                match = FUND_SHARE_CODE.fullmatch(row["symbol"])
                if match:
                    shares[match[1]].add(row["symbol"])
        return shares

    def _fuyao_fund_catalog_snapshot(self) -> dict | None:
        eligible = []
        for entry in self.store.manifest()["datasets"].get("catalog", {}).get("fuyao", {}).values():
            metadata = entry.get("metadata") or {}
            relative = Path(entry.get("path") or "")
            if (metadata.get("identity_basis") != "fuyao_full_share_directory" or metadata.get("partial")
                    or not entry.get("rows") or not relative.parts or relative.parts[0] != "objects"
                    or ".." in relative.parts or not (self.store.root / relative).is_file()):
                continue
            observed = datetime.fromisoformat(entry["updated_at"].replace("Z", "+00:00")).astimezone(ZoneInfo("Asia/Shanghai"))
            eligible.append((observed, entry))
        if not eligible:
            return None
        published, entry = max(eligible, key=lambda item: item[0])
        return {"source": "fuyao", "catalog_date": published.date().isoformat(),
                "published_at": published.isoformat(timespec="seconds"), "rows": entry["rows"]}

    def _refresh_csrc_fund_catalog(self) -> dict:
        from app.data_providers.pbcio import SourceError

        today = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        existing = self._fuyao_fund_catalog_snapshot()
        if existing and existing["catalog_date"] == today:
            return {**existing, "status": "reused"}
        if not self.config()["sources"].get("fuyao", {}).get("enabled"):
            raise SourceError("csrc_eid", "configuration", "请先在扶摇数据源启用公募目录同步，再更新全市场披露")
        dependency = self.jobs.submit({"source": "fuyao", "dataset": "catalog", "params": {"asset_type": "fund"}}, priority=0)
        result = self.jobs.run_one(dependency["id"])
        published = self._fuyao_fund_catalog_snapshot()
        current_date = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        if result["status"] != "succeeded" or not published or published["catalog_date"] != current_date:
            pending_at = result.get("retry_at")
            retry = None
            if pending_at:
                limit = datetime.fromisoformat(pending_at.replace("Z", "+00:00"))
                retry = max(0, (limit - datetime.now(limit.tzinfo)).total_seconds())
            raise SourceError("csrc_eid", result.get("error_category") or "upstream",
                              "扶摇公募目录尚未刷新成功，已延后本次全市场披露，保留已发布数据",
                              retry_after=retry,
                              details={"fund_directory_refresh": {"source": "fuyao", "status": result["status"],
                                                                 "job_id": dependency["id"]}})
        return {**published, "status": "refreshed", "job_id": dependency["id"]}

    def _fund_nav_registrations(self):
        from app.data_providers.pbcio.fund_nav_registrations import read_fund_nav_registrations

        return read_fund_nav_registrations(self.store.root)

    def catalog(self, *, q: str = "", market: str = "", asset_type: str = "", category: str = "", operation: str = "", investment: str = "", invest_type: str = "", exchange: str = "", security_type: str = "", common_only: bool = False, offset: int = 0, limit: int = 50) -> dict:
        frames = self._native_catalog_frames()
        with self._lock:
            published = self._published_catalog()
            key = (self._catalog_key, tuple((asset, id(frame) if not frame.is_empty() else 0) for asset, frame in frames))
            if self._catalog_view is None or key != self._catalog_view_key:
                merged = {row["symbol"]: dict(row) for row in self._local_catalog(frames) + published}
                # IDX-ALIAS-01: 目录层按官方研究对象归一去重；原始行仍保留在 store。
                # 官方行存在时丢弃别名行；只有别名行时不伪造官方对象，登记缺口并阻止其进入候选。
                canonical_rows: dict[str, dict] = {}
                alias_only: list[dict] = []
                for symbol, row in merged.items():
                    if is_index_alias(str(symbol)):
                        if canonical_index_symbol(str(symbol)) in merged:
                            continue
                        alias_only.append(row)
                        continue
                    canonical_rows[str(symbol)] = row
                alias_gaps = [
                    {
                        "alias": str(row.get("symbol") or ""),
                        "canonical": canonical_index_symbol(str(row.get("symbol") or "")),
                        "name": str(row.get("name") or ""),
                        "reason": "官方研究对象暂无目录记录，该历史别名不进入研究候选",
                    }
                    for row in alias_only
                ]
                seed_names = {symbol: name for symbol, name, _, _, _ in _INDEX_SEEDS}
                for row in canonical_rows.values():
                    if row.get("asset_type") == "index":
                        if row["symbol"] in seed_names:
                            row["source_name"] = row.get("name")
                            row["name"] = seed_names[row["symbol"]]
                        native_category = str(row.get("category") or row.get("type") or "")
                        row["source_category"] = native_category
                        row["category"] = _INDEX_CATEGORIES.get(native_category, native_category or "待分类")
                        if row["category"] == "待分类":
                            row["category"] = _classify_index_category(row.get("name"))
                self._catalog_view = CatalogQuery(list(canonical_rows.values()), today=self._catalog_key[0], common_symbols=_COMMON_INDICES)
                self._catalog_view_key, self._catalog_native_refs = key, frames
                self._catalog_alias_gaps = alias_gaps
            view = self._catalog_view
        result = view.query(q=q, market=market, asset_type=asset_type, category=category, operation=operation,
                            investment=investment, invest_type=invest_type, exchange=exchange,
                            security_type=security_type, common_only=common_only, offset=offset, limit=limit)
        result["canonical_gaps"] = list(getattr(self, "_catalog_alias_gaps", []))
        page = result["items"]
        # The selected-security lookup is q-only, so it must receive the same
        # latest-coverage metadata as an explicit index directory request.
        # Otherwise an empty range can be mistaken for a missing series when the
        # separate latest-quote probe has not returned yet.
        if limit <= 100 and any(item.get("asset_type") == "index" for item in page):
            prices = self.store.manifest()["datasets"].get("daily", {})
            routes = self.config()["routes"]
            for item in page:
                if item.get("asset_type") != "index":
                    continue
                available = [provider for provider, entries in prices.items() if item["symbol"] in entries]
                chosen = routes.get("daily:" + item["symbol"]) or (item.get("source") if item.get("source") in available else available[-1] if available else None)
                item["compiler"] = item.get("publisher") or item.get("compiler") or item.get("index_provider")
                if chosen:
                    latest = self.store.latest_daily(source=chosen, symbol=item["symbol"], end=datetime.now(ZoneInfo("America/New_York" if item.get("market") == "US" else "Asia/Shanghai")).date().isoformat(), limit=2)
                    if latest:
                        item["latest_date"] = latest[-1]["date"]
                        item["price_basis"] = latest[-1].get("price_basis")
                        item["day_change_pct"] = (latest[-1]["close"] / latest[-2]["close"] - 1) * 100 if len(latest) > 1 and latest[-2].get("close") else None
            # A 股指数目录来自原 TSP 指数仓库，不一定进入研究发布清单。
            # 目录页仍需显示仓库中的最新有效日期，否则会把“有数据”误呈现成“—”。
            missing_latest = any(item.get("market") == "CN" and not item.get("latest_date") for item in page)
            if missing_latest and self.repository is not None:
                getter = getattr(self.repository, "get_enriched_latest_asset", None)
                if getter is not None:
                    try:
                        latest_frame, _ = getter("index")
                        if latest_frame is not None and not latest_frame.is_empty():
                            latest_by_symbol = {
                                str(row["symbol"]): row
                                for row in latest_frame.to_dicts()
                                if row.get("symbol") and row.get("date")
                            }
                            for item in page:
                                row = latest_by_symbol.get(str(item.get("symbol")))
                                if not row or item.get("latest_date"):
                                    continue
                                item["latest_date"] = str(row["date"])
                                item["price_basis"] = row.get("price_basis") or "price_index"
                                change = row.get("change_pct")
                                if isinstance(change, (int, float)) and math.isfinite(change):
                                    item["day_change_pct"] = change * 100
                    except Exception:  # noqa: BLE001
                        # 目录查询不应因为本地指数缓存尚在预热而失败。
                        pass
            # A selected-security lookup must not depend on the broad enriched
            # cache containing that particular index. Read the local repository
            # for a q-only miss and publish the same coverage metadata.
            if q and self.repository is not None:
                daily_getter = getattr(self.repository, "get_daily_asset", None)
                today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
                for item in page:
                    if item.get("market") != "CN" or item.get("asset_type") != "index" or item.get("latest_date") or daily_getter is None:
                        continue
                    try:
                        frame = daily_getter("index", str(item["symbol"]), today - timedelta(days=45), today)
                        if frame is None or frame.is_empty():
                            continue
                        latest_rows = sorted(
                            (
                                row for row in frame.to_dicts()
                                if row.get("date") and str(row["date"]) <= today.isoformat()
                            ),
                            key=lambda row: str(row["date"]),
                        )
                        if not latest_rows:
                            continue
                        latest = latest_rows[-1]
                        item["latest_date"] = str(latest["date"])
                        item["price_basis"] = latest.get("price_basis") or "price_index"
                        if len(latest_rows) > 1:
                            previous = latest_rows[-2]
                            previous_close = previous.get("close")
                            latest_close = latest.get("close")
                            if (type(previous_close) in (int, float) and math.isfinite(previous_close) and previous_close > 0
                                    and type(latest_close) in (int, float) and math.isfinite(latest_close)):
                                item["day_change_pct"] = (latest_close / previous_close - 1) * 100
                    except Exception:  # noqa: BLE001
                        # Selection still works when the local index cache is warming.
                        continue
        return result

    def _index_latest_map(self, market: str) -> dict[str, str]:
        """Map catalog symbols to their latest published date across history."""
        latest: dict[str, str] = {}
        for entries in self.store.manifest()["datasets"].get("daily", {}).values():
            for symbol, entry in entries.items():
                if symbol.startswith("__all__") or not symbol:
                    continue
                day = str(entry.get("latest_observed_date") or entry.get("last_date") or "")
                if day and day > latest.get(symbol, ""):
                    latest[symbol] = day
        history_loaded = False
        if self.repository is not None:
            execute_all = getattr(self.repository, "execute_all", None)
            if execute_all is not None:
                try:
                    rows = execute_all(
                        "SELECT symbol, max(date) AS latest_date "
                        "FROM kline_index_daily GROUP BY symbol"
                    )
                    history_loaded = True
                    for symbol, day in rows:
                        symbol = str(symbol or "")
                        day = str(day or "")
                        if symbol and day and day > latest.get(symbol, ""):
                            latest[symbol] = day
                except Exception:  # noqa: BLE001
                    history_loaded = False
            if not history_loaded and market == "CN":
                getter = getattr(self.repository, "get_enriched_latest_asset", None)
                if getter is not None:
                    try:
                        frame, _ = getter("index")
                        if frame is not None and not frame.is_empty():
                            for row in frame.to_dicts():
                                symbol = str(row.get("symbol") or "")
                                day = str(row.get("date") or "")
                                if symbol and day and day > latest.get(symbol, ""):
                                    latest[symbol] = day
                    except Exception:  # noqa: BLE001
                        # Coverage is still useful when the native cache is warming.
                        pass
        return latest

    def _index_valuation_latest_map(self) -> dict[str, str]:
        latest: dict[str, str] = {}
        for entries in self.store.manifest()["datasets"].get("index_valuation", {}).values():
            for symbol, entry in entries.items():
                if symbol.startswith("__all__") or not symbol:
                    continue
                day = str(entry.get("latest_observed_date") or entry.get("last_date") or "")
                if day and day > latest.get(symbol, ""):
                    latest[symbol] = day
        return latest

    def _raw_index_catalog_records(self) -> list[dict]:
        """Return index directory rows before IDX-ALIAS-01 research normalization."""
        frames = self._native_catalog_frames()
        published = self._published_catalog()
        if self.repository is None and not any(
            row.get("asset_type") == "index" for row in published
        ):
            return []
        merged: dict[str, dict] = {}
        for row in (*self._local_catalog(frames), *published):
            if row.get("asset_type") == "index" and row.get("symbol"):
                raw = dict(row)
                native_category = str(raw.get("category") or raw.get("type") or "")
                raw["source_category"] = native_category
                raw["category"] = _INDEX_CATEGORIES.get(
                    native_category, native_category or "待分类",
                )
                if raw["category"] == "待分类":
                    raw["category"] = _classify_index_category(raw.get("name"))
                merged[str(raw["symbol"])] = raw
        return list(merged.values())

    def index_coverage(self) -> dict:
        cells = []
        latest_by_market: dict[str, dict[str, str]] = {}
        valuation_latest = self._index_valuation_latest_map()
        raw_index_records = self._raw_index_catalog_records()
        use_raw_catalog = bool(raw_index_records)
        index_catalog = raw_index_records if use_raw_catalog else []
        saved_sources = self.config().get("sources", {})
        valuation_sources = [
            {
                "name": spec["name"],
                "display_name": spec["display_name"],
                "enabled": bool(saved_sources.get(spec["name"], {}).get("enabled", False)),
                "markets": list(spec.get("valuation_markets", [])),
                "categories": list(spec.get("valuation_categories", [])),
            }
            for spec in self.source_specs()
            if "index_valuation" in spec.get("datasets", [])
        ]
        for market in ("CN", "HK", "US"):
            latest_by_market[market] = self._index_latest_map(market)
            for category in ("宽基", "行业", "主题"):
                if use_raw_catalog:
                    items = [
                        item for item in index_catalog
                        if item.get("market") == market and item.get("category") == category
                    ]
                else:
                    catalog = self.catalog(
                        asset_type="index", market=market, category=category, limit=100000,
                    )
                    items = catalog.get("items", [])
                latest = latest_by_market[market]
                dated = [
                    date_value
                    for item in items
                    if (date_value := latest.get(item["symbol"]) or latest.get(canonical_index_symbol(str(item["symbol"]))))
                ]
                valuation_dated = [
                    date_value
                    for item in items
                    if (date_value := valuation_latest.get(item["symbol"]) or valuation_latest.get(canonical_index_symbol(str(item["symbol"]))))
                ]
                total = len(items)
                available = len(dated)
                cells.append({
                    "market": market,
                    "category": category,
                    "total_count": total,
                    "available_count": available,
                    "missing_count": total - available,
                    "coverage_pct": round(available / total * 100.0, 1) if total else None,
                    "latest_date": max(dated, default=None),
                    "valuation_available_count": len(valuation_dated),
                    "valuation_missing_count": total - len(valuation_dated),
                    "valuation_coverage_pct": round(len(valuation_dated) / total * 100.0, 1) if total else None,
                    "valuation_latest_date": max(valuation_dated, default=None),
                    "valuation_sources": [
                        source for source in valuation_sources
                        if market in source["markets"] and category in source["categories"]
                    ],
                })
        if not use_raw_catalog and self._catalog_view is not None:
            index_catalog = [
                item for item in self._catalog_view.records
                if item.get("asset_type") == "index"
            ]
        total = sum(cell["total_count"] for cell in cells)
        available = sum(cell["available_count"] for cell in cells)
        valuation_available = sum(cell["valuation_available_count"] for cell in cells)
        excluded_unclassified = sum(
            1 for item in index_catalog if item.get("category") == "待分类"
        )
        catalog_total = len(index_catalog) if index_catalog else total + excluded_unclassified
        as_of = max(
            (cell["latest_date"] for cell in cells if cell["latest_date"]),
            default=None,
        )
        freshness = {}
        for cell in cells:
            latest_date = cell["latest_date"]
            key = f"{cell['market']}:{cell['category']}"
            if latest_date and as_of:
                stale_days = (date.fromisoformat(as_of) - date.fromisoformat(latest_date)).days
                freshness[key] = {
                    "latest_date": latest_date,
                    "stale": stale_days > 0,
                    "stale_days": stale_days,
                    "freshness_status": "stale" if stale_days > 0 else "current",
                }
            else:
                freshness[key] = {
                    "latest_date": latest_date,
                    "stale": None,
                    "stale_days": None,
                    "freshness_status": "unknown",
                }
        return {
            "available": total > 0,
            "as_of": as_of,
            "cells": cells,
            "freshness": freshness,
            "totals": {
                "total_count": total,
                "available_count": available,
                "missing_count": total - available,
                "coverage_pct": round(available / total * 100.0, 1) if total else None,
                "valuation_available_count": valuation_available,
                "valuation_missing_count": total - valuation_available,
                "valuation_coverage_pct": round(valuation_available / total * 100.0, 1) if total else None,
            },
            "catalog": {
                "total_count": catalog_total,
                "classified_total_count": total,
                "excluded_unclassified_count": excluded_unclassified,
            },
            "note": "行情覆盖按每个目录标的的历史最新发布日计算；估值覆盖表示是否有可用于股债收益差的指数估值。总目录、已分类分母和待分类排除项分别报告。估值缺口入口只列出已注册并声明覆盖该市场的来源；没有来源时明确保留缺口。两者都不等于每个区间都满足完整历史或分析所需长度。",
            "generation": self.store.manifest()["generation"],
        }

    def index_relative(self, symbol: str, benchmark: str, start: str = "", end: str = "") -> dict:
        from .index_analysis import relative_index_analysis

        symbol = canonical_index_symbol(symbol)
        benchmark = canonical_index_symbol(benchmark)
        if not start or not end:
            end = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
            start = (datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=366)).isoformat()
        if start > end:
            raise ValueError("起始日应早于或等于截止日")
        asset = self.observations("daily", symbol, start=start, end=end, limit=100000)
        benchmark_data = self.observations("daily", benchmark, start=start, end=end, limit=100000)
        result = relative_index_analysis(
            asset.get("rows") or [], benchmark_data.get("rows") or [],
            asset_symbol=symbol, benchmark_symbol=benchmark,
        )
        result.update({
            "symbol": symbol,
            "benchmark": benchmark,
            "range": {"start": start, "end": end},
            "sources": {
                "asset": [asset.get("source")] if asset.get("source") else [],
                "benchmark": [benchmark_data.get("source")] if benchmark_data.get("source") else [],
            },
            "generation": self.store.manifest()["generation"],
        })
        return result

    def index_analysis(self, symbol: str, bond_market: str = "CN") -> dict:
        from .index_analysis import BOND_10Y, analyze, observation_input_status

        symbol = canonical_index_symbol(symbol)
        daily = self.observations("daily", symbol, limit=100000)
        valuation = self.observations("index_valuation", symbol, limit=100000)
        bond_symbol = BOND_10Y.get(bond_market, "")
        bond = self.observations("yield_curve", bond_symbol, limit=100000) if bond_symbol else {"rows": []}
        result = analyze(
            daily.get("rows") or [],
            valuation.get("rows") or [],
            bond.get("rows") or [],
            symbol,
            bond_market,
        )
        result["inputs"] = {
            "daily": observation_input_status("daily", daily),
            "valuation": observation_input_status("index_valuation", valuation),
            "bond": observation_input_status("yield_curve", bond),
        }
        return result

    def index_market_environment(
        self,
        benchmarks: list[str] | None = None,
        bond_markets: list[str] | None = None,
        as_of: str | date | None = None,
    ) -> dict:
        from .index_analysis import BOND_10Y, BROAD_BENCHMARKS
        from .market_environment import build_market_environment

        benchmark_market = {
            symbol: market
            for symbol, _, market in BROAD_BENCHMARKS
        }
        raw_benchmarks = benchmarks if benchmarks else [symbol for symbol, _, _ in BROAD_BENCHMARKS]
        raw_benchmarks = [canonical_index_symbol(value) for value in raw_benchmarks]
        if any(not value for value in raw_benchmarks):
            raise ValueError("宽基指数不能为空")
        requested_benchmarks = list(dict.fromkeys(raw_benchmarks))
        if len(requested_benchmarks) > len(BROAD_BENCHMARKS):
            raise ValueError("宽基指数去重后不能超过 7 个")
        unknown = [
            symbol
            for symbol in requested_benchmarks
            if symbol not in benchmark_market
        ]
        if unknown:
            raise ValueError(f"未知或非宽基指数：{', '.join(unknown)}")

        raw_markets = bond_markets if bond_markets else list(BOND_10Y)
        if any(not value for value in raw_markets):
            raise ValueError("债券市场不能为空")
        requested_markets = list(dict.fromkeys(raw_markets))
        if len(requested_markets) > len(BOND_10Y):
            raise ValueError("债券市场去重后不能超过 2 个")
        unknown_markets = [market for market in requested_markets if market not in BOND_10Y]
        if unknown_markets:
            raise ValueError(f"不支持的债券市场：{', '.join(unknown_markets)}")

        if isinstance(as_of, date):
            requested_as_of = as_of.isoformat()
        else:
            requested_as_of = str(as_of or "")
            if requested_as_of:
                try:
                    date.fromisoformat(requested_as_of)
                except ValueError as exc:
                    raise ValueError("as_of 必须是 ISO 日期") from exc

        combinations = [
            (symbol, market)
            for symbol in requested_benchmarks
            for market in requested_markets
        ]
        manifest = self.store.manifest()
        manifest_generation = int(manifest["generation"])
        with self.store.read_snapshot(manifest):
            daily_by_symbol = {
                symbol: self._observations(
                    "daily",
                    symbol,
                    source="",
                    start="",
                    end=requested_as_of,
                    limit=100000,
                    filters=None,
                )
                for symbol in requested_benchmarks
            }
            valuations_by_symbol = {
                symbol: self._observations(
                    "index_valuation",
                    symbol,
                    source="",
                    start="",
                    end=requested_as_of,
                    limit=100000,
                    filters=None,
                )
                for symbol in requested_benchmarks
            }
            bonds_by_market = {
                market: self._observations(
                    "yield_curve",
                    BOND_10Y[market],
                    source="",
                    start="",
                    end=requested_as_of,
                    limit=100000,
                    filters=None,
                )
                for market in requested_markets
            }
        return build_market_environment(
            daily_by_symbol=daily_by_symbol,
            valuations_by_symbol=valuations_by_symbol,
            bonds_by_market=bonds_by_market,
            requested_combinations=combinations,
            generation=manifest_generation,
            requested_as_of=requested_as_of or None,
        )

    def index_risk_matrix(self) -> dict:
        from .index_analysis import BOND_10Y, BROAD_BENCHMARKS, cross_market_erp
        valuations = {
            symbol: self.observations("index_valuation", symbol, limit=100000).get("rows") or []
            for symbol, _, _ in BROAD_BENCHMARKS
        }
        bonds = {
            market: self.observations("yield_curve", symbol, limit=100000).get("rows") or []
            for market, symbol in BOND_10Y.items()
        }
        return {
            **cross_market_erp(valuations, bonds),
            "generation": self.store.manifest()["generation"],
        }

    def index_market_overview(self, days: int = 366) -> dict:
        from .index_analysis import MARKET_BENCHMARKS, cross_market_index_overview
        end = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        start = end - timedelta(days=days)
        rows = {
            symbol: self.observations(
                "daily", symbol, start=start.isoformat(), end=end.isoformat(), limit=100000,
            ).get("rows") or []
            for symbol, _, _ in MARKET_BENCHMARKS
        }
        return {
            **cross_market_index_overview(rows),
            "range": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
            "generation": self.store.manifest()["generation"],
        }

    def index_cross_section(
        self, market: str = "CN", category: str = "宽基", days: int = 366,
        limit: int = 20, offset: int = 0,
    ) -> dict:
        from .index_analysis import index_cross_section
        end = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        start = end - timedelta(days=days)
        catalog = self.catalog(
            asset_type="index", market=market, category=category,
            limit=limit, offset=offset,
        )
        rows_by_symbol = {
            item["symbol"]: self.observations(
                "daily", item["symbol"], start=start.isoformat(), end=end.isoformat(), limit=100000,
            ).get("rows") or []
            for item in catalog.get("items", [])
        }
        result = index_cross_section(
            rows_by_symbol, catalog.get("items", []), market=market, category=category,
        )
        result.update({
            "range": {"start": start.isoformat(), "end": end.isoformat(), "days": days},
            "universe_total": catalog.get("total", len(catalog.get("items", []))),
            "scan_limit": limit,
            "offset": offset,
            "next_offset": offset + len(catalog.get("items", [])),
            "has_more": offset + len(catalog.get("items", [])) < catalog.get("total", 0),
            "generation": self.store.manifest()["generation"],
        })
        return result

    def _observation_source(self, dataset: str, symbol: str, source: str = "") -> tuple[str, list[str]]:
        routes = self.config()["routes"]
        market_route = ""
        if dataset == "daily" and symbol.endswith(".US") and routes.get("daily:US"):
            references = self.store.rows("catalog", symbol=symbol, limit=100)
            if any(row.get("asset_type") == "stock" for row in references):
                market_route = routes["daily:US"]
        selected_source = source or routes.get(f"{dataset}:{symbol}", "") or market_route or routes.get(dataset, "")
        if not selected_source and symbol:
            providers = self.store.manifest()["datasets"].get(dataset, {})
            available = (self.store.fund_timeseries_sources(dataset, symbol) if dataset in {"fund_nav", "fund_money_yield"} else
                         [provider for provider, entities in providers.items() if symbol in entities])
            if len(available) == 1:
                selected_source = available[0]
            elif len(available) > 1:
                references = self.store.rows("catalog", symbol=symbol, limit=100)
                selected_source = next((row["source"] for row in reversed(references) if row.get("source") in available), "")
                if not selected_source:
                    return "", available
        return selected_source, []

    def observations(self, dataset: str, symbol: str, *, source: str = "", start: str = "", end: str = "", limit: int = 5000, filters: dict | None = None) -> dict:
        requested = symbol
        canonical = canonical_index_symbol(symbol)
        with self.store.read_snapshot(self.store.manifest()):
            result = self._observations(dataset, canonical, source=source, start=start, end=end, limit=limit, filters=filters)
        # IDX-ALIAS-01: 官方代码没有已发布序列时，内部回退读取历史别名数据；
        # 响应对象仍是官方研究对象，只在证据字段说明实际读取的代码。
        if requested != canonical and not result.get("rows"):
            with self.store.read_snapshot(self.store.manifest()):
                fallback = self._observations(dataset, requested, source=source, start=start, end=end, limit=limit, filters=filters)
            if fallback.get("rows"):
                fallback["symbol"] = canonical
                fallback["read_symbol"] = requested
                fallback["alias_data_note"] = (
                    f"官方研究对象 {canonical} 暂无已发布序列，本结果读取历史别名 {requested} 的数据；"
                    f"研究对象仍为 {canonical}，别名不作为第二个候选。"
                )
                return fallback
        return result

    def _observations(self, dataset: str, symbol: str, *, source: str, start: str, end: str, limit: int, filters: dict | None) -> dict:
        if symbol and dataset == "fund_managers":
            return self._manager_observations(symbol, source=source, start=start, end=end, limit=limit,
                                              as_of=(filters or {}).get("manager_as_of"))
        if symbol and dataset == "fund_classifications":
            return self._classification_observation(symbol, source=source)
        selected_source, available = self._observation_source(dataset, symbol, source)
        if available:
            return {
                "symbol": symbol, "dataset": dataset, "rows": [], "summary": {},
                "generation": self.store.manifest()["generation"], "available_sources": available,
                "reason": "存在多个来源，请在数据源配置中明确该序列的读取路由",
            }
        filtering = any(value not in (None, "") for value in (filters or {}).values())
        read_end = end
        if dataset == "daily":
            market_today = datetime.now(ZoneInfo("America/New_York" if symbol.endswith(".US") or selected_source == "fred" else "Asia/Shanghai")).date().isoformat()
            read_end = min(end, market_today) if end else market_today
        has_window_summary = bool(symbol) and dataset in {"daily", "series", "yield_curve", "fund_holdings", "fund_nav", "fund_money_yield"}
        rows = self.store.rows(dataset, symbol=symbol or None, source=selected_source or None, start=start, end=read_end, limit=1000000 if filtering or has_window_summary else limit)
        as_of = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        if dataset not in {"catalog", "issuer_reference", "futures_contracts"}:
            rows = [
                row for row in rows
                if (not row.get("date") or row["date"] <= as_of)
                and (not row.get("filing_date") or row["filing_date"] <= as_of)
                and (not row.get("announcement_date") or row["announcement_date"] <= as_of)
                and (row.get("announcement_date") is not None or not row.get("ann_date") or str(row["ann_date"]).replace("-", "") <= as_of.replace("-", ""))
            ]
        if dataset == "financials":
            rows = derive_quarter_cashflows(rows)
        if dataset == "fund_nav":
            rows = [
                {**row, "date_role": "fund_nav_date", "frequency": None}
                if row.get("source") == "fuyao" and row.get("frequency") == "daily" and not row.get("date_role")
                else row
                for row in rows
            ]
        if filters:
            allowed = {"table", "period_end", "period_start", "currency", "accession", "form", "term_years", "source_share_class"}
            for key, value in filters.items():
                if key in allowed and value not in (None, ""):
                    if key == "term_years":
                        rows = [row for row in rows if row.get(key) is not None and float(row[key]) == float(value)]
                    else:
                        rows = [row for row in rows if str(row.get(key, "")) == str(value)]
        if dataset in {"fund_nav", "fund_money_yield"} and selected_source == "csrc_eid" and symbol:
            identities = {row["source_fund_id"] for row in rows if row.get("source_fund_id")}
            if len(identities) > 1:
                return {
                    "symbol": symbol, "dataset": dataset, "source": selected_source, "rows": [], "summary": {},
                    "generation": self.store.manifest()["generation"],
                    "reason": "该区间包含不同的官方披露身份，请缩小日期范围并核对基金份额。",
                }
        if dataset == "daily":
            rows = [row for row in rows if isinstance(row.get("close"), (int, float)) and math.isfinite(row["close"]) and row["close"] > 0 and row.get("quote_state") != "future_unverified"]
        if dataset == "filings":
            rows = [{**row, "filing_date": row.get("filing_date") or row.get("announcement_date") or row.get("date")} for row in rows]
        status = sorted(self.store.rows("trading_status", symbol=symbol, source="nasdaq", limit=100000), key=lambda row: str(row.get("observed_at") or row.get("date") or "")) if dataset == "daily" and symbol.endswith(".US") else []
        isolated = 0
        for state in status:
            if not state.get("halted") or not state.get("halt_start_date"):
                continue
            halt_start = str(state["halt_start_date"])
            last_observed = str(state.get("observed_at") or state.get("date") or "")[:10]
            latest = state is status[-1]
            resume = state.get("resumption_date") or (status[-1].get("resumption_date") if status[-1].get("halt_start_date") == halt_start else None)
            retained = [row for row in rows if row["date"] < halt_start or (resume and row["date"] >= resume) or (not latest and last_observed and row["date"] > last_observed)]
            isolated += len(rows) - len(retained)
            rows = retained
        if not rows and dataset == "daily" and self.repository and symbol and not source:
            catalog = self.catalog(q=symbol, limit=5)["items"]
            hit = next((item for item in catalog if item["symbol"] == symbol and item.get("market") == "CN"), None)
            if hit:
                kind = "etf" if hit["asset_type"] == "fund" else hit["asset_type"]
                frame = self.repository.get_daily_asset(kind, symbol, date.fromisoformat(start or "1900-01-01"), date.fromisoformat(end or date.today().isoformat()))
                price_fields = ("open", "high", "low", "close", "pre_close", "change", "pct_chg", "volume", "amount", "quote_state")
                rows = [{
                    "symbol": symbol,
                    "date": str(row["date"]),
                    **{field: row[field] for field in price_fields if field in row},
                    "source": "tsp", "currency": "CNY", "market": "CN",
                    "price_basis": "price_index" if kind == "index" else "qfq",
                } for row in frame.to_dicts()]
                if rows:
                    selected_source = "tsp"
        summary = observation_summary(rows, "close" if dataset == "daily" else "value", relative=dataset != "yield_curve" and not any(row.get("unit") in {"ratio", "bp", "percent"} for row in rows)) if dataset in {"daily", "series", "yield_curve"} else {}
        if dataset == "fund_holdings":
            verified = self.fund_holdings.summary_rows(self.store.manifest(), rows)
            summary = holdings_summary(rows if verified is None else verified)
        if dataset == "fund_nav" and symbol:
            dates = {row["date"] for row in rows if row.get("unit_nav") is not None and row.get("date")}
            summary = {"count": len(dates), "start_date": min(dates, default=None), "end_date": max(dates, default=None),
                       "date_role": "fund_nav_date"}
            linked_dates = {row["date"] for row in rows if row.get("nav_canonical_symbol")}
            conflict_dates = {row["date"] for row in rows if row.get("nav_registration_conflict")}
            if linked_dates:
                summary["nav_registration_dates"] = len(linked_dates)
            if conflict_dates:
                summary["nav_registration_conflicts"] = len(conflict_dates)
        if dataset == "fund_money_yield" and symbol:
            dates = {row["date"] for row in rows if row.get("date")}
            summary = {"count": len(dates), "start_date": min(dates, default=None), "end_date": max(dates, default=None),
                       "date_role": "fund_yield_date"}
        rows = rows[-limit:]
        metadata = self.store.manifest()["datasets"].get(dataset, {}).get(selected_source, {}).get(symbol, {}).get("metadata", {})
        return {"symbol": symbol, "dataset": dataset, "source": selected_source, "rows": rows, "summary": summary, "generation": self.store.manifest()["generation"],
                "returned_count": len(rows), "summary_scope": "filtered_window_before_row_limit" if has_window_summary else "returned_rows",
                "metadata": metadata,
                **({"trading_status": status[-1], "isolated_rows": isolated, "reason": "交易所停牌区间内的异常报价已隔离，原始对象保留；该区间没有可用的正常交易行情" if not rows else "停牌区间的异常报价已隔离"} if status and any(state.get("halted") for state in status) else {})}

    def _manager_observations(self, symbol: str, *, source: str, start: str, end: str, limit: int, as_of) -> dict:
        today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
        cutoff = date.fromisoformat(str(as_of)) if as_of else today
        if cutoff > today:
            raise ValueError("经理任期的观察日期不能晚于当前日期")
        routes = self.config()["routes"]
        explicit = source or routes.get(f"fund_managers:{symbol}") or routes.get("fund_managers", "")
        gathered = self.store.rows("fund_managers", symbol=symbol, source=explicit or None, limit=1000000)
        groups = defaultdict(list)
        for row in gathered:
            groups[row["source"]].append(row)
        references = self.store.rows("catalog", symbol=symbol, limit=100) if len(groups) > 1 else []
        reference = next((row["source"] for row in reversed(references) if row.get("asset_type") == "fund"), "")
        chosen, available = manager_source(groups, explicit, reference)
        effective = manager_appointments(groups.get(chosen, []), cutoff.isoformat())
        summary = {
            "as_of": cutoff.isoformat(),
            "current_managers": list(dict.fromkeys(row["name"] for row in effective if row["appointment_state"] == "current")),
            "unverified_terms": sum(row["appointment_state"] == "unverified" for row in effective),
            "current_appointments_without_verified_start": sum(
                row["appointment_state"] == "current" and row["appointment_start_status"] == "unverified" for row in effective
            ),
        }
        rows = [row for row in effective if (not start or row["date"] >= start) and (not end or row["date"] <= end)][-limit:]
        return {
            "symbol": symbol, "dataset": "fund_managers", "source": chosen, "rows": rows, "summary": summary,
            "generation": self.store.manifest()["generation"], "returned_count": len(rows),
            **({"available_sources": available, "reason": "存在多个基金经理来源，请为该份额选择读取来源"} if available else {}),
        }

    def _classification_observation(self, symbol: str, *, source: str) -> dict:
        routes = self.config()["routes"]
        explicit = source or routes.get(f"fund_classifications:{symbol}") or routes.get("fund_classifications", "")
        published = self.store.rows("fund_classifications", symbol=symbol, source=explicit or None)
        # The published Eastmoney directory specifies a market-neutral six-digit share code.
        if not published and explicit in ("", "eastmoney") and re.fullmatch(r"\d{6}\.(SH|SZ)", symbol):
            canonical = symbol.split(".")[0]
            published = [
                {**row, "source_symbol": row["symbol"], "symbol": symbol}
                for row in self.store.rows("fund_classifications", symbol=canonical + ".OF", source="eastmoney")
                if row.get("fund_code") == canonical and row.get("classification_basis") == "published_directory_field"
            ]
        projected = None
        if not published:
            for provider in ("wind", "csrc_eid"):
                if explicit and explicit != provider:
                    continue
                profiles = self.store.rows("fund_profiles", symbol=symbol, source=provider, limit=1)
                if profiles and (projected := profile_classification(profiles[-1])):
                    break
        selected = select_classification(published[-1] if published else None, projected, explicit)
        rows = [selected] if selected else []
        return {"symbol": symbol, "dataset": "fund_classifications", "source": selected.get("source", explicit),
                "rows": rows, "summary": {}, "returned_count": len(rows),
                "generation": self.store.manifest()["generation"]}

    def compare(self, symbols: list[str], start: str, end: str, dataset: str = "daily") -> dict:
        if dataset not in {"daily", "series"}:
            raise ValueError("只支持行情与研究时间序列比较")
        # IDX-ALIAS-01: 两个代码同时传入时只输出一个官方序列。
        symbols = normalize_index_symbols(symbols)
        field = "close" if dataset == "daily" else "value"
        series = [self.observations(dataset, symbol, start=start, end=end)["rows"] for symbol in symbols]
        dates = set.intersection(*[{row["date"] for row in rows if isinstance(row.get(field), (int, float)) and math.isfinite(row[field]) and (dataset == "series" or row[field] > 0)} for rows in series]) if series else set()
        if not dates:
            return {"series": [], "reason": "没有共同的有效交易日"}
        ordered = sorted(dates)
        while ordered and any(next(row[field] for row in rows if row["date"] == ordered[0]) == 0 for rows in series):
            ordered.pop(0)
        if not ordered:
            return {"series": [], "reason": "共同有效基期为零，无法做比值归一化"}
        output = []
        for symbol, rows in zip(symbols, series, strict=True):
            values = {row["date"]: row[field] for row in rows if row["date"] in dates}
            base = values[ordered[0]]
            output.append({"symbol": symbol, "source": rows[-1].get("source"), "currency": rows[-1].get("currency"), "unit": rows[-1].get("unit"), "price_basis": rows[-1].get("price_basis"), "points": [{"date": day, "value": values[day] / base * 100} for day in ordered]})
        bases = {row.get("price_basis") for row in output}
        warnings = ["收益版本不同或尚未核实，仅展示原序列变动，不据此直接计算同口径超额收益"] if len(bases) > 1 or any("unverified" in str(basis) for basis in bases) else []
        return {"series": output, "start_date": ordered[0], "end_date": ordered[-1], "basis": 100, "warnings": warnings}

    def fund_performance(self, symbol: str, benchmark: str, start: str, end: str) -> dict:
        nav = self.observations("fund_nav", symbol, start=start, end=end)["rows"]
        prices = self.observations("daily", benchmark, start=start, end=end)["rows"]
        fund = {row["date"]: row for row in nav if isinstance(row.get("adj_nav"), (int, float)) and row["adj_nav"] > 0}
        quality_issues = []
        ordered_nav = sorted(fund.values(), key=lambda row: row["date"])
        for previous, current in pairwise(ordered_nav):
            before, after = previous.get("unit_nav"), current.get("unit_nav")
            if isinstance(before, (int, float)) and isinstance(after, (int, float)) and before > 0 and after > 0:
                raw_change = after / before - 1
                adjusted_change = current["adj_nav"] / previous["adj_nav"] - 1
                if abs(adjusted_change - raw_change) > 0.05 and abs(raw_change) < 0.05:
                    quality_issues.append({"date": current["date"], "unit_change": raw_change, "adjusted_change": adjusted_change})
        if quality_issues:
            return {"series": [], "quality_issues": quality_issues, "reason": "来源复权净值与单位净值存在待核跳变，暂停收益比较；单位净值可继续查看。首个异常日 " + quality_issues[0]["date"]}
        index = {row["date"]: row for row in prices if isinstance(row.get("close"), (int, float)) and row["close"] > 0}
        dates = sorted(fund.keys() & index.keys())
        if not dates:
            return {"series": [], "reason": "所选区间缺少来源复权单位净值或参考指数的共同有效日"}
        series = []
        for identifier, mapping, field in ((symbol, fund, "adj_nav"), (benchmark, index, "close")):
            base = mapping[dates[0]][field]
            series.append({"symbol": identifier, "points": [{"date": day, "value": mapping[day][field] / base * 100} for day in dates]})
        return {
            "series": series, "start_date": dates[0], "end_date": dates[-1], "count": len(dates),
            "fund_summary": observation_summary(series[0]["points"]), "benchmark_summary": observation_summary(series[1]["points"]),
            "benchmark_price_basis": index[dates[-1]].get("price_basis"),
            "comparison_note": "基金采用来源复权单位净值，参考指数沿用原披露口径。价格指数不含分红。区间变动和回撤均按双方共同观测的日期计算。",
            "missing_adjusted_nav": len(nav) - len(fund),
            "basis": "来源复权单位净值及参考指数，首个共同有效日为100，保留各自原币口径",
            "fund_change_ratio": round(fund[dates[-1]]["adj_nav"] / fund[dates[0]]["adj_nav"] - 1, 8),
            "fund_source": fund[dates[-1]].get("source"), "benchmark_source": index[dates[-1]].get("source"),
        }

    def technical(self, symbol: str, start: str, end: str) -> dict:
        from app.indicators.level_series import build_level_series
        from app.indicators.levels import compute_levels, summarize_levels
        from app.indicators.pipeline import compute_indicators

        rows = self.observations("daily", symbol, start=start, end=end)["rows"]
        if not rows:
            return {"symbol": symbol, "levels": {}, "summary": "尚无已发布日线", "rows": []}
        if not all(isinstance(row.get(field), (int, float)) and row[field] > 0 for row in rows for field in ("open", "high", "low", "close")):
            return {"symbol": symbol, "levels": {}, "summary": "原来源提供收盘序列，四价技术图需要完整 OHLC", "series": {}, "dates": []}
        frame = pl.DataFrame(rows).with_columns(pl.col("date").str.to_date())
        frame = frame.sort("date")
        # Published research prices keep their declared basis. Price channels
        # remain calculable when the source has no standardized quantity.
        frame = compute_indicators(frame, needed={"ma20", "ma60", "boll_upper", "boll_lower", "atr_14"})
        levels = compute_levels(frame.tail(250))
        close = float(frame["close"][-1])
        return {
            "symbol": symbol, "levels": levels, "summary": summarize_levels(levels, close),
            "series": build_level_series(frame), "dates": [str(value) for value in frame["date"]],
        }

    def financial_metrics(self, symbol: str, period: str, currency: str, accession: str = "", period_start: str = "") -> dict:
        rows = self.observations("financials", symbol)["rows"]
        selected = [
            row for row in rows
            if str(row.get("period_end") or row["date"]) == period and row.get("currency") == currency
            and (not accession or row.get("accession") == accession)
        ]
        current = []
        for table in ("income", "balance_sheet", "cash_flow"):
            candidates = [row for row in selected if row.get("table") == table]
            if not candidates:
                continue
            if period_start and table != "balance_sheet":
                matched = [row for row in candidates if row.get("period_start") == period_start]
                if matched:
                    candidates = matched
                elif table == "income":
                    continue
            latest = max(str(row.get("filing_date", "")) for row in candidates)
            candidates = [row for row in candidates if str(row.get("filing_date", "")) == latest]
            annual = any(str(row.get("form", "")).split("/")[0] in {"10-K", "20-F", "40-F"} for row in candidates)
            chooser = min if annual else max
            current.append(chooser(candidates, key=lambda row: str(row.get("period_start", ""))))
        comparison = financial_comparison(rows, current)
        return {"symbol": symbol, "period": period, "currency": currency,
                "rows": financial_snapshot(current) + comparison["metrics"],
                "comparison_rows": comparison["comparison_rows"], "current_rows": current}

    def spread(self, credit_symbol: str, benchmark_symbol: str, term_years: float, start: str, end: str, benchmark_term: float | None = None) -> dict:
        benchmark_term = term_years if benchmark_term is None else benchmark_term
        manifest = self.store.manifest()
        result = {"credit_symbol": credit_symbol, "benchmark_symbol": benchmark_symbol, "generation": manifest["generation"]}
        if credit_symbol != benchmark_symbol and term_years != benchmark_term:
            return {**result, "rows": [], "summary": observation_summary([], relative=False),
                    "reason": "两条曲线使用同一到期期限时才能比较信用或等级利差。"}
        with self.store.read_snapshot(manifest):
            credit_source, _ = self._observation_source("yield_curve", credit_symbol)
            benchmark_source, _ = self._observation_source("yield_curve", benchmark_symbol)
            curves = None
            if credit_source and benchmark_source:
                legs = ((credit_symbol, credit_source, term_years), (benchmark_symbol, benchmark_source, benchmark_term))
                curves = self.yield_curves.spread_rows(manifest, legs, start=start, end=end,
                                                       as_of=datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat())
            if curves is None:
                credit = self.observations("yield_curve", credit_symbol, start=start, end=end, limit=1000000,
                                           filters={"term_years": term_years})["rows"]
                benchmark = self.observations("yield_curve", benchmark_symbol, start=start, end=end, limit=1000000,
                                              filters={"term_years": benchmark_term})["rows"]
            else:
                credit, benchmark = curves
        credit_points = spread_curve_points(credit)
        benchmark_points = spread_curve_points(benchmark)
        values = []
        for day in sorted(credit_points.keys() & benchmark_points.keys()):
            basis, credit_value = credit_points[day]
            benchmark_basis, benchmark_value = benchmark_points[day]
            if basis != benchmark_basis:
                continue
            source, compiler, currency, yield_type = basis
            values.append({
                "date": day, "value": credit_spread(credit_value, benchmark_value),
                "credit_yield": credit_value, "benchmark_yield": benchmark_value,
                "source": source, "curve_provider": compiler, "currency": currency, "yield_type": yield_type,
                "unit": "bp", "term_years": term_years, "benchmark_term_years": benchmark_term,
            })
        return {**result, "rows": values, "summary": observation_summary(values, relative=False),
                **({} if values else {"reason": "当前区间没有同日、同来源、同编制方且收益率口径一致的记录。"})}

    def bond_spread(self, symbol: str, benchmark_symbol: str, start: str, end: str) -> dict:
        if start and end and date.fromisoformat(start) > date.fromisoformat(end):
            raise ValueError("起始日应早于或等于截止日")
        manifest = self.store.manifest()
        as_of = datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        identifier = {"symbol": symbol, "benchmark_symbol": benchmark_symbol, "generation": manifest["generation"]}
        with self.store.read_snapshot(manifest):
            valuations = self.observations("bond_valuation", symbol, start=start, end=end, limit=100000)
            if not valuations["rows"]:
                return {**identifier, "rows": [], "gaps": [], "summary": observation_summary([], relative=False),
                        "reason": valuations.get("reason") or "所选区间没有已发布的个券收益率。"}
            profiles = self.observations(
                "bond_profiles", symbol, source=valuations.get("source", ""), limit=10000,
            )["rows"]
            source, unresolved = self._observation_source("yield_curve", benchmark_symbol)
            benchmark = None
            if source:
                benchmark = self.yield_curves.reference_rows(
                    manifest, benchmark_symbol, source, start=start, end=end, as_of=as_of,
                )
            if benchmark is None:
                benchmark = self.observations(
                    "yield_curve", benchmark_symbol, source=source, start=start, end=end, limit=100000,
                )["rows"]

        rows, gaps = bond_reference_rows(valuations["rows"], benchmark, profiles)
        response = {
            **identifier, "rows": rows, "gaps": gaps, "summary": observation_summary(rows, relative=False),
        }
        if unresolved:
            response["reason"] = "所选基准有多个来源，请在数据源设置中选择该曲线的读取来源。"
        elif not rows:
            response["reason"] = "所选区间没有可比的同日估值和曲线，请查看缺失原因。"
        return response

    def futures_matrix(self, product: str, as_of: str) -> dict:
        product = product.strip().upper()
        if product not in _FUTURES_BENCHMARKS:
            raise ValueError("仅支持 IF、IH、IC、IM")
        manifest = self.store.manifest()
        with self.store.read_snapshot(manifest):
            return self._futures_matrix(product, as_of, manifest["generation"])

    def _futures_matrix(self, product: str, as_of: str, generation: int) -> dict:
        spot_symbol = _FUTURES_BENCHMARKS[product]
        spot_rows = self.observations("daily", spot_symbol, end=as_of, limit=1)["rows"]
        spot = spot_rows[-1] if spot_rows else {}
        definitions: dict[str, list[dict]] = {}
        for row in self.store.rows("futures_contracts", limit=100000):
            symbol = row["symbol"]
            if _ACTUAL_FUTURES_CONTRACT.fullmatch(symbol) and symbol.startswith(product):
                definitions.setdefault(symbol, []).append(row)
        contracts = []
        for symbol, rows in definitions.items():
            eligible = [row["last_trade_date"] for row in rows
                        if str(row.get("list_date") or row.get("date") or "") <= as_of
                        <= str(row.get("last_trade_date") or "")]
            if eligible:
                contracts.append((min(eligible), symbol))
        output = []
        for _, symbol in sorted(contracts)[:4]:
            rows = definitions[symbol]
            listing, last_trade_date, conflict = _contract_dates(rows)
            label = {"symbol": symbol, "name": next((row["name"] for row in rows if row.get("name")), None),
                     "spot_symbol": spot_symbol}
            if conflict:
                output.append({**label, "status": _CONTRACT_DATE_CONFLICT})
                continue
            expiry = date.fromisoformat(last_trade_date)
            quotes = self.observations("futures_daily", symbol, start=listing, end=as_of, limit=1)["rows"]
            future = quotes[-1] if quotes else {}
            values = _basis_inputs(future, spot, expiry)
            output.append({
                **label, "expiry_date": expiry.isoformat(),
                "date": future.get("date"), "future_close": future.get("close"), "settlement": future.get("settle"),
                "future_source": future.get("source"), "volume": future.get("volume"), "open_interest": future.get("oi"),
                "spot_date": spot.get("date"), "spot_close": spot.get("close"),
                "spot_source": spot.get("source"), **values,
                "status": "同日收盘已核算" if values else "缺少口径一致的同日收盘",
            })
        return {"rows": output, "requested_date": as_of, "spot_symbol": spot_symbol, "generation": generation}

    def basis(self, contract: str, spot: str, expiry_date: str, start: str, end: str) -> dict:
        contract = contract.strip().upper()
        spot = spot.strip().upper()
        match = _ACTUAL_FUTURES_CONTRACT.fullmatch(contract)
        if not match:
            raise ValueError("请选择 IF、IH、IC 或 IM 的实际到期合约")
        product = match.group(1)
        expected_spot = _FUTURES_BENCHMARKS[product]
        if spot != expected_spot:
            raise ValueError(f"{product} 的现货基准为 {expected_spot}")
        if start and end and start > end:
            raise ValueError("起始日应早于或等于截止日")

        manifest = self.store.manifest()
        result = {"generation": manifest["generation"], "contract": contract, "spot_symbol": spot, "rows": []}
        with self.store.read_snapshot(manifest):
            definitions = self.store.rows("futures_contracts", symbol=contract)
            first_trade, official_expiry, conflict = _contract_dates(definitions)
            if conflict:
                return {**result, "reason": _CONTRACT_DATE_CONFLICT}
            if not official_expiry:
                return {**result, "reason": "缺少该合约的最后交易日，请先同步股指期货合约档案。"}
            if official_expiry != expiry_date:
                raise ValueError("所填到期日与真实合约的最后交易日不一致")
            expiry = date.fromisoformat(official_expiry)
            future = self.observations("futures_daily", contract, start=max(start, first_trade), end=end)["rows"]
            spots = {row["date"]: row for row in self.observations("daily", spot, start=start, end=end)["rows"]}

        for row in future:
            other = spots.get(row["date"], {})
            values = _basis_inputs(row, other, expiry)
            if values:
                result["rows"].append({
                    "date": row["date"], "contract": contract, "spot": spot, **values,
                    "future_close": row["close"], "settlement": row.get("settle"), "future_source": row.get("source"),
                    "spot_close": other["close"], "spot_source": other.get("source"), "expiry_date": expiry.isoformat(),
                })
        if not result["rows"]:
            result["reason"] = "当前区间缺少口径一致的同期现货与期货收盘。"
        return result

    def favorite(self, symbol: str, enabled: bool) -> dict:
        with self._lock:
            config = self.config()
            saved = set(config["favorites"])
            saved.add(symbol) if enabled else saved.discard(symbol)
            config["favorites"] = sorted(saved)
            write_json(self.config_path, config, private=True)
        return {"symbols": config["favorites"]}

    def reminders(self) -> dict:
        return {"reminders": self.config()["reminders"], "events": self.store.rows("reminder_events", limit=500), "health": read_json(self.store.root / "reminder_health.json", {})}

    def _maintenance_tick(self) -> None:
        self._reminder_tick()
        self.fund_managers.refresh()
        self.yield_curves.refresh()
        self.fund_holdings.refresh()

    def _reminder_tick(self) -> None:
        from .store import now_iso

        rules = self.config()["reminders"]
        if not any(rule.get("enabled") for rule in rules):
            return
        try:
            result = self.evaluate_reminders({rule["symbol"] for rule in rules if rule.get("enabled")})
            health = {"status": "succeeded", **result}
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            health = {"status": "failed", "error": type(exc).__name__}
        write_json(self.store.root / "reminder_health.json", {**health, "checked_at": now_iso()}, private=True)

    def save_reminder(self, symbol: str, level: float, direction: str, *, reminder_id: str = "", enabled: bool = True) -> dict:
        if direction not in {"gte", "lte"} or not math.isfinite(level) or level <= 0:
            raise ValueError("提醒须使用有效正价格及向上或向下条件")
        quote = self.observations("daily", symbol, limit=5)["rows"]
        if not quote and not reminder_id:
            raise ValueError("请先同步该标的真实日线后再设置价格提醒")
        with self._lock:
            config = self.config()
            existing = next((row for row in config["reminders"] if row["id"] == reminder_id), None)
            if reminder_id and existing is None:
                raise ValueError("提醒不存在")
            current = quote[-1] if quote else existing or {}
            record = {"id": reminder_id or uuid.uuid4().hex, "symbol": symbol, "level": level, "direction": direction,
                      "enabled": enabled, "price_basis": current.get("price_basis"), "currency": current.get("currency"),
                      "created_quote_date": next((row["date"] for row in reversed(quote) if row.get("quote_state") != "provisional"), ""),
                      "frequency": "已发布日线收盘", "source": current.get("source")}
            config["reminders"] = [row for row in config["reminders"] if row["id"] != record["id"]] + [record]
            write_json(self.config_path, config, private=True)
        return {"reminder": record}

    def evaluate_reminders(self, symbols: set[str]) -> dict:
        events = []
        existing = {row["record_id"] for row in self.store.rows("reminder_events", limit=100000)}
        for rule in self.config()["reminders"]:
            if not rule.get("enabled") or rule["symbol"] not in symbols:
                continue
            quotes = self.observations("daily", rule["symbol"], limit=1)["rows"]
            if not quotes:
                continue
            row = quotes[-1]
            if row.get("quote_state") == "provisional":
                continue
            if rule.get("created_quote_date") and row["date"] <= rule["created_quote_date"]:
                continue
            close = row.get("close")
            if not isinstance(close, (int, float)) or row.get("price_basis") != rule.get("price_basis") or row.get("currency") != rule.get("currency"):
                continue
            triggered = close >= rule["level"] if rule["direction"] == "gte" else close <= rule["level"]
            identity = rule["id"] + "|" + row["date"]
            if triggered and identity not in existing:
                events.append({"record_id": identity, "reminder_id": rule["id"], "symbol": row["symbol"], "date": row["date"],
                               "close": close, "level": rule["level"], "direction": rule["direction"], "currency": row.get("currency"),
                               "price_basis": row.get("price_basis"), "quote_source": row.get("source"), "message": "日线收盘已达到设置价位"})
        if events:
            self.store.publish("reminder_events", "research", events)
        return {"triggered": len(events)}


_SERVICES: dict[str, ResearchService] = {}
_SERVICE_LOCK = threading.Lock()


def get_service(data_dir: Path, repository=None) -> ResearchService:
    key = str(Path(data_dir).resolve())
    with _SERVICE_LOCK:
        if key not in _SERVICES:
            _SERVICES[key] = ResearchService(data_dir, repository)
        elif repository is not None:
            _SERVICES[key].repository = repository
        return _SERVICES[key]
