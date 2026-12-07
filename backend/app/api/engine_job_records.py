"""Read saved engine workbench jobs from the host's own index."""

from datetime import date

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import StrictBool, ValidationError

from app.services.engine_jobs.artifact_records import read_published_report
from app.services.engine_jobs.local_snapshot_models import (
    LOCAL_DAILY_JOB,
    LocalDailyRequest,
    LocalDailyScheduleRequest,
    StockSymbol,
)
from app.services.engine_jobs.record_format import FrozenRecord
from app.services.engine_jobs.result_export import DOWNLOAD_CHUNK, prepare_result_zip
from app.services.engine_jobs.schedule_catalog import ScheduleCatalog
from app.services.engine_jobs.snapshot_query import read_snapshot_daily_bars, read_snapshot_summary
from app.services.engine_jobs.storage import JobError
from app.snapshot_refs import DailySnapshotRef, DataDigest, NodeId, SnapshotPriceBasis

PREFIX = "/api/engine-jobs"
router = APIRouter(prefix=PREFIX, tags=["engine-jobs"])


def unavailable():
    raise HTTPException(503, detail={"code": "UNAVAILABLE", "message": "研究任务执行服务不可用"})


def manager(request):
    value = getattr(request.app.state, "engine_job_manager", None)
    if value is None:
        unavailable()
    return value


def archive_store(request):
    saved = getattr(request.app.state, "engine_job_archive", None)
    return saved if saved is not None else manager(request).store


def invoke(operation):
    try:
        return operation()
    except JobError as exc:
        status = {"NOT_FOUND": 404, "UNAVAILABLE": 503}.get(exc.code, 409)
        raise HTTPException(status, detail={"code": exc.code, "message": str(exc)}) from exc
    except (ValidationError, ValueError, OSError) as exc:
        raise HTTPException(
            400, detail={"code": "INVALID_INPUT", "message": "研究输入不存在或格式不正确"},
        ) from exc


@router.get("")
def list_jobs(request: Request, limit: int = Query(default=50, ge=1, le=100)):
    def read_jobs():
        result = {"items": archive_store(request).list(limit=limit)}
        if getattr(request.app.state, "engine_job_manager", None) is None:
            result["execution_available"] = False
        if getattr(request.app.state, "local_daily_snapshot_manager", None) is not None:
            result["local_daily_snapshot_available"] = True
        return result

    return invoke(read_jobs)


class ScheduleEnabled(FrozenRecord):
    enabled: StrictBool


def _schedule_call(request, operation):
    def run():
        return operation(ScheduleCatalog(
            archive_store(request), getattr(request.app.state, "local_daily_snapshot_manager", None),
            getattr(request.app.state, "engine_job_manager", None),
        ))

    if getattr(request.app.state, "engine_job_manager", None) is not None:
        from app.api.engine_jobs import invoke as engine_invoke

        return engine_invoke(run)
    return invoke(run)


@router.get("/schedules")
def schedules(request: Request, limit: int = Query(default=50, ge=1, le=100)):
    return _schedule_call(request, lambda catalog: {
        "items": catalog.list(limit=limit),
        "local_daily_available": catalog.local_manager is not None,
        "execution_available": catalog.legacy is not None,
        "archive_error": catalog.archive_error,
    })


@router.post("/schedules/local-daily")
def create_local_schedule(request: Request, body: LocalDailyScheduleRequest):
    return invoke(lambda: local_snapshot_manager(request).schedules.create(body))


@router.get("/schedules/{schedule_id}")
def schedule(request: Request, schedule_id: str):
    return _schedule_call(request, lambda catalog: catalog.get(schedule_id))


@router.post("/schedules/{schedule_id}/enabled")
def enable_schedule(request: Request, schedule_id: str, body: ScheduleEnabled):
    return _schedule_call(request, lambda catalog: catalog.set_enabled(schedule_id, body.enabled))


@router.get("/schedules/{schedule_id}/deliveries")
def schedule_deliveries(request: Request, schedule_id: str, limit: int = Query(default=50, ge=1, le=100)):
    return _schedule_call(request, lambda catalog: {"items": catalog.deliveries(schedule_id, limit=limit)})


@router.get("/{job_id}")
def get_job(request: Request, job_id: str):
    return invoke(lambda: archive_store(request).get(job_id))


@router.get("/{job_id}/plan")
def get_plan(request: Request, job_id: str):
    return invoke(lambda: archive_store(request).plan_document(job_id))


def local_snapshot_manager(request: Request):
    service = getattr(request.app.state, "local_daily_snapshot_manager", None)
    if service is None:
        unavailable()
    return service


@router.post("/local-daily")
def capture_local_daily(request: Request, body: LocalDailyRequest):
    def submit():
        try:
            return local_snapshot_manager(request).submit(body)
        except ValueError as exc:
            raise HTTPException(400, detail={"code": "INVALID_INPUT", "message": str(exc)}) from exc

    return invoke(submit)


def job_executor(request: Request, job_id: str):
    state = archive_store(request).get(job_id)
    return local_snapshot_manager(request) if state.get("kind") == LOCAL_DAILY_JOB else manager(request)


def cancel_job(request: Request, job_id: str):
    return invoke(lambda: job_executor(request, job_id).cancel(job_id))


def retry_job(request: Request, job_id: str):
    return invoke(lambda: job_executor(request, job_id).retry(job_id))


@router.get("/{job_id}/reports/{node_id}")
def report(request: Request, job_id: str, node_id: str):
    return invoke(lambda: read_published_report(archive_store(request), job_id, node_id).model_dump(mode="json"))


class _ResultDownload(StreamingResponse):
    def __init__(self, stream, size, name):
        self._stream = stream
        super().__init__(
            iter(lambda: stream.read(DOWNLOAD_CHUNK), b""),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{name}"',
                "Content-Length": str(size),
                "Cache-Control": "private, no-store",
            },
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._stream.close()


@router.get("/{job_id}/results/{node_id}.zip", response_class=StreamingResponse)
def result_zip(request: Request, job_id: str, node_id: str):
    def download():
        store = archive_store(request)
        published = read_published_report(store, job_id, node_id)
        stream, size = prepare_result_zip(store, published)
        return _ResultDownload(stream, size, f"tivelo-result-{published.execution.identity}.zip")

    return invoke(download)


def archived_daily_snapshot(request: Request, job_id: str, node_id: str):
    return invoke(lambda: read_snapshot_summary(archive_store(request), job_id, node_id))

@router.get("/{job_id}/snapshots/{node_id}/daily-bars")
def snapshot_daily_bars(
    request: Request, job_id: DataDigest, node_id: NodeId, snapshot_id: DataDigest,
    symbol: StockSymbol, start: date, end: date, price_basis: SnapshotPriceBasis = "qfq",
):
    ref = DailySnapshotRef(job_id=job_id, node_id=node_id, snapshot_id=snapshot_id)
    return invoke(lambda: read_snapshot_daily_bars(
        archive_store(request), ref, symbol, start, end, price_basis,
    ))


def recovery_router() -> APIRouter:
    recovery = APIRouter()
    # Reserve execution routes that otherwise look like job IDs.
    for path in ("/schema", "/inputs", "/price-views", "/schedules/schema", "/schedules/calendar-presets"):
        recovery.add_api_route(PREFIX + path, unavailable, methods=["GET"], include_in_schema=False)
    recovery.include_router(router)
    recovery.add_api_route(PREFIX + "/{job_id}/snapshots/{node_id}", archived_daily_snapshot, methods=["GET"])
    recovery.add_api_route(PREFIX + "/{job_id}/cancel", cancel_job, methods=["POST"])
    recovery.add_api_route(PREFIX + "/{job_id}/retry", retry_job, methods=["POST"])
    recovery.add_api_route(PREFIX, unavailable, methods=["POST"], include_in_schema=False)
    recovery.add_api_route(PREFIX + "/{rest:path}", unavailable, methods=["GET", "POST"], include_in_schema=False)
    return recovery
