"""Thin workbench routes for content-locked research DAGs."""

from fastapi import APIRouter, HTTPException, Query, Request
from tivelo_contracts.errors import TiveloError

from app.api import engine_job_records
from app.api.engine_job_records import manager
from app.services.engine_jobs.local_snapshot_models import LOCAL_DAILY_JOB
from app.services.engine_jobs.models import JobRequest
from app.services.engine_jobs.price_variants import SavePriceVariant, save_price_variant
from app.services.engine_jobs.schedule_models import ScheduleControl, ScheduleRequest
from app.snapshot_refs import DataDigest

execution_router = APIRouter(prefix=engine_job_records.PREFIX, tags=["engine-jobs"])


def invoke(operation):
    try:
        return engine_job_records.invoke(operation)
    except TiveloError as exc:
        raise HTTPException(
            409, detail={"code": str(exc.code), "message": "引擎制品校验失败"}
        ) from exc


@execution_router.get("/schema")
def schema():
    return JobRequest.model_json_schema()


@execution_router.get("/inputs")
def inputs(request: Request):
    from app.services.engine_jobs.catalog import input_catalog

    return invoke(lambda: input_catalog(manager(request).store))


@execution_router.get("/price-views")
def price_views(request: Request):
    from tivelo_extensions.store import EnginePackageStore

    from app.backtest.dynamic_daily import PRO_PROVIDER, supports_ordinary_replay

    def choices():
        views = EnginePackageStore(manager(request).store.data_dir).price_choices()
        for choice in views:
            if choice["provider_id"] == PRO_PROVIDER:
                choice["ordinary_backtest"] = supports_ordinary_replay(choice.get("version"))
        return views

    return invoke(choices)


@execution_router.post("/inputs/price-variants")
def save_variant(request: Request, body: SavePriceVariant):
    return invoke(lambda: save_price_variant(manager(request).store, body))


@execution_router.get("/schedules/schema")
def schedule_schema():
    return ScheduleRequest.model_json_schema()


@execution_router.get("/schedules/calendar-presets")
def schedule_calendar_presets():
    from app.services.engine_jobs.schedule_calendar import calendar_choices

    return invoke(lambda: {"items": calendar_choices()})


@execution_router.post("/schedules")
def create_schedule(request: Request, body: ScheduleRequest):
    return invoke(lambda: manager(request).create_schedule(body))


@execution_router.get("/schedules")
def list_schedules(request: Request, limit: int = Query(default=50, ge=1, le=100)):
    return invoke(lambda: {"items": manager(request).schedule_store().list(limit=limit)})


@execution_router.get("/schedules/{schedule_id}")
def get_schedule(request: Request, schedule_id: str):
    return invoke(lambda: manager(request).schedule_store().get(schedule_id))


@execution_router.post("/schedules/{schedule_id}/enabled")
def enable_schedule(request: Request, schedule_id: str, body: ScheduleControl):
    return invoke(lambda: manager(request).set_schedule_enabled(schedule_id, body.enabled))


@execution_router.get("/schedules/{schedule_id}/deliveries")
def schedule_deliveries(
    request: Request, schedule_id: str, limit: int = Query(default=50, ge=1, le=100)
):
    return invoke(
        lambda: {"items": manager(request).schedule_store().deliveries(schedule_id, limit=limit)}
    )


@execution_router.get("/schedules/{schedule_id}/calendar")
def schedule_calendar(request: Request, schedule_id: str):
    return invoke(lambda: manager(request).schedule_store().calendar(schedule_id).model_dump(mode="json"))


@execution_router.post("/preview")
def preview(request: Request, body: JobRequest):
    return invoke(lambda: manager(request).preview(body))


@execution_router.post("")
def submit(request: Request, body: JobRequest, expected_plan_id: DataDigest | None = None):
    service = manager(request)
    return invoke(lambda: service.submit(body, expected_plan_id=expected_plan_id))


@execution_router.post("/{job_id}/cancel")
def cancel(request: Request, job_id: str):
    return invoke(lambda: engine_job_records.job_executor(request, job_id).cancel(job_id))


@execution_router.post("/{job_id}/retry")
def retry(request: Request, job_id: str):
    return invoke(lambda: engine_job_records.job_executor(request, job_id).retry(job_id))


@execution_router.get("/{job_id}/snapshots/{node_id}")
def snapshot(request: Request, job_id: str, node_id: str):
    if getattr(request.app.state, "engine_job_manager", None) is None:
        return engine_job_records.archived_daily_snapshot(request, job_id, node_id)
    if invoke(lambda: manager(request).store.get(job_id)).get("kind") == LOCAL_DAILY_JOB:
        return engine_job_records.archived_daily_snapshot(request, job_id, node_id)

    def read():
        from app.services.engine_jobs.daily_snapshot import (
            daily_snapshot_scope,
            read_published_snapshot,
        )

        store = manager(request).store
        artifact, bundle, locked = read_published_snapshot(store, job_id, node_id)
        scope = daily_snapshot_scope(locked, bundle)
        return {
            "snapshot_id": bundle.snapshot.snapshot_id,
            "bundle_id": artifact.identity,
            "path": artifact.path,
            "backtest": {
                "symbols": sorted(scope.symbols.values()),
                "start": scope.start,
                "end": scope.end,
            } if scope else None,
            "datasets": [
                {
                    "version_id": version.version_id,
                    **version.contents.model_dump(
                        mode="json",
                        include={
                            "dataset_id",
                            "record_type",
                            "knowledge_basis",
                            "source_ids",
                            "price_basis",
                            "scope",
                            "coverage",
                        },
                    ),
                }
                for version in bundle.datasets
            ],
        }

    return invoke(read)


router = APIRouter()
router.include_router(execution_router)
router.include_router(engine_job_records.router)
