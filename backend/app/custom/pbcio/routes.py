"""Management and read endpoints for the PBCIO research service."""
from __future__ import annotations

import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.auth import require_management
from app.data_providers.pbcio_demo.schema import DemoSampleError

from .service import get_service
from .store import read_json


@asynccontextmanager
async def research_lifespan(app):
    def version():
        repo = getattr(app.state, "repo", None)
        if repo is None:
            return ""
        service = get_service(repo.store.data_dir, repo)
        config = service.config()
        public = {"routes": config["routes"], "enabled": {key: value.get("enabled") for key, value in config["sources"].items()}}
        fingerprint = hashlib.sha256(json.dumps(public, sort_keys=True).encode()).hexdigest()[:16]
        return str(service.store.manifest()["generation"]) + ":" + fingerprint

    providers = getattr(app.state, "data_version_providers", None)
    if providers is None:
        providers = {}
        app.state.data_version_providers = providers
    providers["research"] = version
    try:
        yield
    finally:
        providers.pop("research", None)
        repo = getattr(app.state, "repo", None)
        if repo is not None:
            await asyncio.to_thread(get_service(repo.store.data_dir, repo).jobs.close)


router = APIRouter(prefix="/api/custom/pbcio", tags=["PBCIO research"], lifespan=research_lifespan)
_MANAGE = [Depends(require_management)]


@router.get("/runtime")
def runtime(request: Request):
    from app.pbcio_runtime import runtime_identity

    return runtime_identity(request.app.state.repo.store.data_dir)


def _service(request: Request):
    repo = request.app.state.repo
    return get_service(repo.store.data_dir, repo)


class SourceConfig(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)
    enabled: bool | None = None


class CredentialMigrationRequest(BaseModel):
    dry_run: bool = True


class SyncRequest(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    dataset: str = Field(min_length=1, max_length=64)
    params: dict[str, Any] = Field(default_factory=dict)
    priority: int = Field(1, ge=0, le=10)


class ScheduleRequest(BaseModel):
    schedules: list[dict] = Field(max_length=100)


class RoutingRequest(BaseModel):
    routes: dict[str, str] = Field(max_length=500)


class RoutePreviewRequest(BaseModel):
    dataset: str = Field(min_length=1, max_length=64)
    source: str = Field(min_length=1, max_length=64)
    symbol: str = Field(default="", max_length=80)
    scope: str = "symbol"


class RouteApplyRequest(RoutePreviewRequest):
    preview_token: str = Field(pattern=r"^[a-f0-9]{64}$")
    acknowledge_changes: bool = False
    update_schedule: bool = True


class RouteRollbackRequest(BaseModel):
    event_id: str = Field(pattern=r"^[a-f0-9]{32}$")


class FavoriteRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=80)
    enabled: bool = True


class ReminderRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=80)
    level: float = Field(gt=0, allow_inf_nan=False)
    direction: str
    reminder_id: str = ""
    enabled: bool = True


class ComparisonRequest(BaseModel):
    symbols: list[str] = Field(min_length=1, max_length=8)
    start_date: date
    end_date: date
    dataset: str = "daily"


@router.get("/catalog")
def catalog(
    request: Request, q: str = Query("", max_length=120), market: str = "", asset_type: str = "",
    category: str = "", operation: str = "", investment: str = "", invest_type: str = Query("", max_length=80), exchange: str = "", security_type: str = "", common_only: bool = False, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=100000),
):
    return _service(request).catalog(q=q, market=market, asset_type=asset_type, category=category, operation=operation, investment=investment, invest_type=invest_type, exchange=exchange, security_type=security_type, common_only=common_only, offset=offset, limit=limit)


@router.get("/index-analysis")
def index_analysis(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=32),
    bond_market: str = Query("CN", pattern="^(CN|US)$"),
):
    return _service(request).index_analysis(symbol, bond_market)


@router.get("/index-market-environment")
def index_market_environment(
    request: Request,
    benchmark: Annotated[list[str] | None, Query()] = None,
    bond_market: Annotated[list[str] | None, Query()] = None,
    as_of: date | None = None,
):
    try:
        return _service(request).index_market_environment(
            benchmark or [],
            bond_market or [],
            as_of,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/index-risk-matrix")
def index_risk_matrix(request: Request):
    return _service(request).index_risk_matrix()


@router.get("/index-market-overview")
def index_market_overview(request: Request, days: int = Query(366, ge=30, le=2000)):
    return _service(request).index_market_overview(days)


@router.get("/index-coverage")
def index_coverage(request: Request):
    return _service(request).index_coverage()


@router.get("/index-relative")
def index_relative(
    request: Request,
    symbol: str = Query(..., min_length=1, max_length=32),
    benchmark: str = Query(..., min_length=1, max_length=32),
    start_date: date | None = None,
    end_date: date | None = None,
):
    try:
        return _service(request).index_relative(
            symbol, benchmark,
            start_date.isoformat() if start_date else "",
            end_date.isoformat() if end_date else "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/index-cross-section")
def index_cross_section(
    request: Request,
    market: str = Query("CN", pattern="^(CN|HK|US)$"),
    category: str = Query("宽基", max_length=20),
    days: int = Query(366, ge=30, le=2000),
    limit: int = Query(20, ge=1, le=30),
    offset: int = Query(0, ge=0),
):
    return _service(request).index_cross_section(market, category, days, limit, offset)


@router.get("/sources")
def sources(request: Request):
    return _service(request).sources()


@router.get("/samples")
def samples(request: Request):
    from .sample_service import catalog, error_detail, get_sample_provider

    try:
        return catalog(get_sample_provider(request))
    except DemoSampleError as exc:
        status, detail = error_detail(exc)
        raise HTTPException(status, detail) from exc


@router.get("/samples/{bundle_id}")
def sample_manifest(request: Request, bundle_id: str):
    from .sample_service import error_detail, get_sample_provider, manifest

    try:
        return manifest(get_sample_provider(request), bundle_id)
    except DemoSampleError as exc:
        status, detail = error_detail(exc, bundle_id=bundle_id)
        raise HTTPException(status, detail) from exc


@router.get("/samples/{bundle_id}/health")
def sample_health(request: Request, bundle_id: str):
    from .sample_service import error_detail, get_sample_provider, health

    try:
        return health(get_sample_provider(request), bundle_id)
    except DemoSampleError as exc:
        status, detail = error_detail(exc, bundle_id=bundle_id)
        raise HTTPException(status, detail) from exc


@router.post("/sources/credentials/migrate", dependencies=_MANAGE)
def migrate_credentials(request: Request, body: CredentialMigrationRequest):
    try:
        return _service(request).migrate_source_credentials(dry_run=body.dry_run)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/sources/{name}", dependencies=_MANAGE)
def configure_source(request: Request, name: str, body: SourceConfig):
    try:
        return _service(request).configure_source(name, body.config, body.enabled)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/sources/{name}/test', dependencies=_MANAGE)
def test_source_connection(request: Request, name: str):
    try:
        return _service(request).test_source_connection(name)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/coverage")
def coverage(request: Request):
    service = _service(request)
    return {"datasets": service.store.coverage(), "generation": service.store.manifest()["generation"]}


@router.get("/observations/{dataset}")
def observations(
    request: Request, dataset: str, symbol: str = Query("", max_length=80), source: str = "",
    data_mode: str = Query("published", pattern=r"^(sample|published)$"),
    bundle_id: str = "", asset_type: str = "",
    start_date: date | None = None, end_date: date | None = None, limit: int = Query(5000, ge=1, le=100000),
    table: str = "", period_end: str = "", currency: str = "", accession: str = "", form: str = "",
    term_years: float | None = Query(None, gt=0, le=100),
    manager_as_of: date | None = None, share_class: str = Query("", pattern=r"^[A-Z]?$"),
):
    if data_mode == "sample":
        from .sample_service import error_detail, get_sample_provider, observation

        try:
            return observation(
                get_sample_provider(request),
                bundle_id,
                dataset,
                {
                    "asset_type": asset_type,
                    "symbol": symbol,
                    "start_date": start_date.isoformat() if start_date else "",
                    "end_date": end_date.isoformat() if end_date else "",
                },
                source=source,
            )
        except DemoSampleError as exc:
            status, detail = error_detail(exc, dataset=dataset, bundle_id=bundle_id)
            raise HTTPException(status, detail) from exc
    try:
        return _service(request).observations(
            dataset, symbol, source=source,
            start=start_date.isoformat() if start_date else "", end=end_date.isoformat() if end_date else "", limit=limit,
            filters={"table": table, "period_end": period_end, "currency": currency, "accession": accession, "form": form,
                     "source_share_class": share_class,
                     **({"term_years": term_years} if term_years is not None else {}),
                     **({"manager_as_of": manager_as_of.isoformat()} if manager_as_of else {})},
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/sync", dependencies=_MANAGE)
def sync(request: Request, body: SyncRequest):
    try:
        return _service(request).submit(body.source, body.dataset, body.params, body.priority)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/jobs")
def jobs(request: Request, limit: int = Query(100, ge=1, le=10000), summary: bool = False):
    worker = _service(request).jobs
    return {"jobs": worker.list_summaries(limit) if summary else worker.list(limit)}


@router.get("/jobs/{job_id}")
def job(request: Request, job_id: str):
    try:
        return {"job": _service(request).jobs.get(job_id)}
    except (ValueError, KeyError) as exc:
        raise HTTPException(404, "任务不存在") from exc


@router.post("/jobs/{job_id}/retry", dependencies=_MANAGE)
def retry(request: Request, job_id: str):
    try:
        return {"job": _service(request).jobs.retry(job_id)}
    except (ValueError, KeyError) as exc:
        raise HTTPException(404, "任务不存在") from exc


@router.put("/schedules", dependencies=_MANAGE)
def schedules(request: Request, body: ScheduleRequest):
    try:
        return _service(request).set_schedules(body.schedules)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.put("/routes", dependencies=_MANAGE)
def routing(request: Request, body: RoutingRequest):
    try:
        return _service(request).set_routes(body.routes)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/routes/preview")
def route_preview(request: Request, body: RoutePreviewRequest):
    from .routing import preview

    try:
        return preview(_service(request), **body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/routes/apply", dependencies=_MANAGE)
def route_apply(request: Request, body: RouteApplyRequest):
    from .routing import apply

    try:
        return apply(_service(request), **body.model_dump())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/routes/events")
def route_events(request: Request):
    return {"events": read_json(_service(request).store.root / "route_events.json", [])[-100:]}


@router.post("/routes/rollback", dependencies=_MANAGE)
def route_rollback(request: Request, body: RouteRollbackRequest):
    from .routing import rollback

    try:
        return rollback(_service(request), body.event_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/compare")
def compare(request: Request, body: ComparisonRequest):
    if body.start_date > body.end_date:
        raise HTTPException(400, "起始日应早于或等于截止日")
    if body.dataset not in {"daily", "series"}:
        raise HTTPException(400, "比较数据集无效")
    return _service(request).compare(body.symbols, body.start_date.isoformat(), body.end_date.isoformat(), body.dataset)


@router.get("/credit-spread")
def spread(
    request: Request, credit_symbol: str, benchmark_symbol: str,
    term_years: float = Query(3, gt=0, le=100), start_date: date | None = None, end_date: date | None = None,
    benchmark_term_years: float | None = Query(None, gt=0, le=100),
):
    return _service(request).spread(
        credit_symbol, benchmark_symbol, term_years,
        start_date.isoformat() if start_date else "", end_date.isoformat() if end_date else "",
        benchmark_term_years,
    )


@router.get("/bond-spread")
def bond_spread(
    request: Request, symbol: str = Query(min_length=1, max_length=80),
    benchmark_symbol: str = Query(min_length=1, max_length=80),
    start_date: date | None = None, end_date: date | None = None,
):
    try:
        return _service(request).bond_spread(
            symbol, benchmark_symbol, start_date.isoformat() if start_date else "",
            end_date.isoformat() if end_date else "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/technical")
def technical(request: Request, symbol: str, start_date: date | None = None, end_date: date | None = None):
    return _service(request).technical(
        symbol, start_date.isoformat() if start_date else "",
        end_date.isoformat() if end_date else "",
    )


@router.get("/financial-metrics")
def financial_metrics(request: Request, symbol: str, period: date, currency: str, accession: str = "", period_start: date | None = None):
    return _service(request).financial_metrics(symbol, period.isoformat(), currency, accession, period_start.isoformat() if period_start else "")


@router.get("/fund-performance")
def fund_performance(request: Request, symbol: str, benchmark: str, start_date: date, end_date: date):
    if start_date > end_date:
        raise HTTPException(400, "起始日应早于或等于截止日")
    return _service(request).fund_performance(symbol, benchmark, start_date.isoformat(), end_date.isoformat())


@router.get("/futures-basis")
def basis(
    request: Request, contract: str, spot: str, expiry_date: date,
    start_date: date | None = None, end_date: date | None = None,
):
    try:
        return _service(request).basis(
            contract, spot, expiry_date.isoformat(),
            start_date.isoformat() if start_date else "", end_date.isoformat() if end_date else "",
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/futures-matrix")
def futures_matrix(request: Request, product: str, as_of: date):
    try:
        return _service(request).futures_matrix(product, as_of.isoformat())
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/favorites")
def favorites(request: Request):
    return {"symbols": _service(request).config()["favorites"]}


@router.post("/favorites", dependencies=_MANAGE)
def save_favorite(request: Request, body: FavoriteRequest):
    return _service(request).favorite(body.symbol, body.enabled)


@router.get("/reminders")
def reminders(request: Request):
    return _service(request).reminders()


@router.post("/reminders", dependencies=_MANAGE)
def save_reminder(request: Request, body: ReminderRequest):
    try:
        return _service(request).save_reminder(body.symbol, body.level, body.direction, reminder_id=body.reminder_id, enabled=body.enabled)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
