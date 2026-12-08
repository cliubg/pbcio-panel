"""HTTP mapping for local strategy research tasks."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.auth import require_management

from .service import QuantService

logger = logging.getLogger(__name__)


class RunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    strategy_id: str = Field(min_length=1, max_length=32)
    mode: Literal["infer", "replay", "train", "refresh"] = "infer"
    date: str | None = None
    start_date: str | None = None
    end_date: str | None = None


class ScheduleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    hour: int = Field(default=18, ge=0, le=23)
    minute: int = Field(default=45, ge=0, le=59)


class ModelActivationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[a-f0-9]{24}$")


class TrainingScheduleRequest(ScheduleRequest):
    day: int = Field(default=1, ge=1, le=31)
    rule: Literal["first_saturday", "day_of_month"] | None = None


class AcknowledgementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(pattern=r"^[a-f0-9]{24}$")
    decision: Literal["confirm", "reject", "defer"]
    selected_symbols: list[str] = Field(default_factory=list, max_length=100)
    note: str = Field(default="", max_length=4000)
    test_only: bool = False
    client_request_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{8,80}$")


def build_router() -> APIRouter:
    service: QuantService | None = None

    @asynccontextmanager
    async def lifespan(app):
        nonlocal service
        try:
            repo = app.state.repo
            service = QuantService(Path(repo.store.data_dir))
            if not service.start():
                logger.warning("量化写入器已在其他进程中运行，本实例只提供查询")
        except Exception:
            logger.exception("量化研究扩展初始化失败")
            service = None
        try:
            yield
        finally:
            if service:
                service.stop()

    router = APIRouter(
        prefix="/api/custom/pbcio-quant",
        tags=["pbcio-quant"],
        lifespan=lifespan,
    )

    def current(request: Request) -> QuantService:
        if service is not None:
            return service
        raise HTTPException(503, "量化研究数据仓库未就绪，请检查启动日志")

    def call(function, *args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        except (OSError, TypeError):
            raise HTTPException(409, "量化配置或任务状态暂不可读") from None

    @router.get("/strategies")
    def strategies(request: Request, summary: bool = False):
        return {"strategies": call(current(request).list_strategies, summary=summary)}

    @router.get("/dashboard")
    def dashboard(request: Request):
        return call(current(request).dashboard)

    @router.get("/strategies/{strategy_id}")
    def strategy(strategy_id: str, request: Request):
        value = call(current(request).get_strategy, strategy_id)
        if not value:
            raise HTTPException(404, "量化策略不存在")
        return value

    @router.get("/accounts")
    def accounts(request: Request, strategy_id: str | None = None):
        return call(current(request).list_accounts, strategy_id)

    @router.get("/accounts/{identifier}")
    def account(identifier: str, request: Request):
        return {"account": call(current(request).get_account, identifier)}

    @router.post("/strategies/{strategy_id}/schedule", dependencies=[Depends(require_management)])
    def schedule(strategy_id: str, body: ScheduleRequest, request: Request):
        return call(current(request).set_schedule, strategy_id, body.enabled, body.hour, body.minute)

    @router.post("/strategies/{strategy_id}/training/schedule", dependencies=[Depends(require_management)])
    def training_schedule(strategy_id: str, body: TrainingScheduleRequest, request: Request):
        return call(
            current(request).set_training_schedule, strategy_id, body.enabled, body.day, body.hour, body.minute, body.rule
        )

    @router.get("/runs")
    def runs(request: Request, strategy_id: str | None = None, limit: int = Query(50, ge=1, le=200)):
        return {"runs": call(current(request).list_runs, strategy_id, limit)}

    @router.post("/runs", dependencies=[Depends(require_management)])
    def submit(body: RunRequest, request: Request):
        return {"run": call(current(request).submit, body.model_dump(exclude_none=True))}

    @router.get("/runs/{run_id}")
    def run(run_id: str, request: Request):
        return {"run": call(current(request).get_run, run_id)}

    @router.get("/runs/{run_id}/history")
    def history(
        run_id: str, request: Request, kind: Literal["signals", "trades", "nav"] = "signals",
        start: str = "", end: str = "", symbol: str = Query("", max_length=32),
        offset: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=1000),
    ):
        return call(current(request).history, run_id, kind, start, end, symbol, offset, limit)

    @router.post("/runs/{run_id}/retry", dependencies=[Depends(require_management)])
    def retry(run_id: str, request: Request):
        return {"run": call(current(request).retry, run_id)}

    @router.post("/strategies/{strategy_id}/models/activate", dependencies=[Depends(require_management)])
    def activate(strategy_id: str, body: ModelActivationRequest, request: Request):
        return {"run": call(current(request).activate_model, strategy_id, body.run_id)}

    @router.post("/strategies/{strategy_id}/models/rollback", dependencies=[Depends(require_management)])
    def rollback(strategy_id: str, request: Request):
        return {"run": call(current(request).submit, {"strategy_id": strategy_id, "mode": "rollback"})}

    @router.post("/strategies/{strategy_id}/acknowledgements", dependencies=[Depends(require_management)])
    def acknowledge(strategy_id: str, body: AcknowledgementRequest, request: Request):
        return {"acknowledgement": call(current(request).acknowledge, strategy_id, body.model_dump(exclude_none=True))}

    @router.get("/strategies/{strategy_id}/acknowledgements", dependencies=[Depends(require_management)])
    def acknowledgements(strategy_id: str, request: Request, run_id: str | None = None, limit: int = Query(50, ge=1, le=200)):
        return call(current(request).list_acknowledgements, strategy_id, run_id, limit)

    @router.get("/acknowledgements/{identifier}", dependencies=[Depends(require_management)])
    def acknowledgement(identifier: str, request: Request):
        return {"acknowledgement": call(current(request).get_acknowledgement, identifier)}

    return router
