"""Reconcile late adjustment releases during the workbench's existing schedule."""

import json
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from app.data_providers import custom
from app.market_time import CN_TZ
from app.services import preferences
from app.services.fs_utils import atomic_write_text
from app.tickflow.adjustment_coverage import complete_adjustment_windows, pending_adjustment_rebuild
from app.tickflow.local_daily import recent_archived_daily_scope
from app.tickflow.repository import daily_dirname, enriched_dirname

_RETRY_MINUTES = (30, 30, 60, 90, 120, 120, 120, 120, 120, 120)
_LOOKBACK_DAYS = 15


@dataclass(frozen=True)
class AdjustmentFollowup:
    provider: str
    start: date
    end: date
    symbols: tuple[str, ...]
    fetch_symbols: tuple[str, ...]
    attempt: int
    next_retry: datetime | None
    state_path: Path

    def reserve(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(
            self.state_path,
            json.dumps({
                "version": 1, "provider": self.provider, "date": self.end.isoformat(), "attempt": self.attempt,
                "next_at": self.next_retry.isoformat() if self.next_retry else None,
            }),
            durable=True,
        )

    def result(self, archive: Path) -> dict:
        remaining = len(_unverified(archive, self.provider, self.start, self.end, self.symbols))
        pending = _pending_indicators(archive)
        status = "complete" if not (remaining or pending) else "waiting" if self.next_retry else "retry_limit"
        return {
            "status": status, "target_date": self.end.isoformat(), "remaining_symbols": remaining,
            "pending_indicator_symbols": pending,
            "attempt": self.attempt, "next_retry_at": self.next_retry.isoformat() if status == "waiting" else None,
        }


def _unverified(archive: Path, provider: str, start: date, end: date, symbols: tuple[str, ...]) -> tuple[str, ...]:
    covered = complete_adjustment_windows(archive, list(symbols), start, end)
    return tuple(symbol for symbol in symbols if covered.get(symbol) != provider)


def _pending_indicators(archive: Path) -> int:
    pending = pending_adjustment_rebuild(archive)
    has_indicators = any((archive.parent.parent / enriched_dirname("stock")).glob("date=*/*.parquet"))
    return len(pending.symbols) if pending and has_indicators else 0


def _previous_attempt(path: Path, provider: str, day: date) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(value, dict) or value.get("version") != 1:
        raise ValueError("无法读取除权复核任务回执")
    return value if (value["provider"], value["date"]) == (provider, day.isoformat()) else None


def due_adjustment_followup(data_dir: Path, now: datetime) -> AdjustmentFollowup | None:
    if not preferences.get_pipeline_pull_a_share():
        return None
    provider = preferences.get_adj_factor_provider()
    if provider == "tickflow" or not custom.provider_has_dataset(provider, "adj_factor"):
        return None
    if not callable(getattr(custom.get_provider(provider), "get_adj_factor_batch", None)):
        return None

    now = now.astimezone(CN_TZ)
    if now.weekday() < 5 and time(9, 15) <= now.time() < time(15, 30):
        return None
    due = preferences.get_pipeline_schedule()
    earliest_time = max(time(15, 30), time(due["hour"], due["minute"]))
    cutoff = now.date() if now.time() >= earliest_time else now.date() - timedelta(days=1)
    scope = recent_archived_daily_scope(
        data_dir / daily_dirname("stock"), cutoff - timedelta(days=_LOOKBACK_DAYS - 1), cutoff,
    )
    if scope is None:
        return None
    start, end, symbols = scope
    archive = data_dir / "adj_factor" / "all.parquet"
    state_path = archive.with_name("followup.json")
    previous = _previous_attempt(state_path, provider, end)
    attempt = previous["attempt"] if previous else 0
    if previous and (attempt >= len(_RETRY_MINUTES) or now < datetime.fromisoformat(previous["next_at"])):
        return None

    missing = _unverified(archive, provider, start, end, symbols)
    if not (missing or _pending_indicators(archive)):
        return None
    next_retry = now + timedelta(minutes=_RETRY_MINUTES[attempt]) if attempt + 1 < len(_RETRY_MINUTES) else None
    return AdjustmentFollowup(provider, start, end, symbols, missing, attempt + 1, next_retry, state_path)
