"""Plan work from immutable CSRC announcement records in the research store."""

import json
import re
from collections import defaultdict
from datetime import date
from hashlib import sha256

from app.data_providers.pbcio.base import SourceError
from app.data_providers.pbcio.csrc_eid import request_window
from app.market_time import cn_today

_SOURCE = "csrc_eid"
_PRODUCT_SUMMARIES = {"FA010070", "FA010080"}
REFERENCE_DATASETS = {"fund_profiles", "fund_managers"}


def _is_summary(row: dict) -> bool:
    return row.get("source_report_code") in _PRODUCT_SUMMARIES


def _fingerprint(rows: list[dict]) -> str:
    ordered = sorted(rows, key=lambda row: row["record_id"])
    return sha256(json.dumps(ordered, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def plan_archived_fund_summaries(store, dataset: str, params: dict) -> tuple[list[dict], list[dict]]:
    first, last = request_window(params, "归档公告")
    if (last - first).days > 30:
        raise SourceError(_SOURCE, "input", "归档公告批量补录请每次选择不超过 31 个自然日")
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    manager_changes: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for row in store.rows("fund_filings", source=_SOURCE, start=first.isoformat(), end=last.isoformat(), limit=1000000):
        identity = row["symbol"], row["source_fund_id"]
        if _is_summary(row):
            groups[identity].append(row)
        elif dataset == "fund_managers" and row.get("source_report_code") == "FC100050":
            manager_changes[identity].append(row)
    pending = []
    for symbol, fund_id in sorted(manager_changes.keys() - groups.keys()):
        earlier = [row for row in store.rows("fund_filings", source=_SOURCE, symbol=symbol,
                                             end=last.isoformat(), limit=1000000)
                   if row.get("source_fund_id") == fund_id and _is_summary(row)]
        if not earlier:
            pending.append({"symbol": symbol, "category": "missing_fund_summary",
                            "message": "已归档经理变更公告，请先同步该基金的历史产品概要"})
            continue
        latest = max(row["date"] for row in earlier)
        groups[symbol, fund_id] = [row for row in earlier if row["date"] == latest]
    if len(groups) > 10000:
        raise SourceError(_SOURCE, "coverage", "所选区间的基金产品超过单次队列容量，请分段选择公告日")

    checked_through = cn_today().isoformat()
    jobs = []
    for (symbol, fund_id), rows in sorted(groups.items()):
        dates = [row["date"] for row in rows]
        options = {
            "symbol": symbol, "archived_fund_id": fund_id, "archive_fingerprint": _fingerprint(rows),
            "archived_record_ids": sorted(row["record_id"] for row in rows),
            "start_date": min(dates), "end_date": max(dates),
        }
        if dataset == "fund_managers":
            options["verified_through"] = checked_through
            if changes := manager_changes.get((symbol, fund_id)):
                options["manager_change_fingerprint"] = _fingerprint(changes)
        jobs.append({"source": _SOURCE, "dataset": dataset, "params": options})
    return jobs, pending


def read_archived_fund_summaries(store, params: dict) -> list[dict]:
    ids = params.get("archived_record_ids")
    symbol = str(params.get("symbol") or "")
    fund_id = str(params.get("archived_fund_id") or "")
    if (not isinstance(ids, list) or not ids or any(not re.fullmatch(r"[1-9][0-9]*:[1-9][0-9]*", str(key)) for key in ids)
            or not re.fullmatch(r"\d{6}\.(?:OF|SH|SZ)", symbol) or not re.fullmatch(r"[1-9][0-9]*", fund_id)):
        raise SourceError(_SOURCE, "input", "归档基金任务缺少已登记产品及公告编号")
    first, last = request_window(params, "归档公告")
    requested = set(ids)
    rows = [row for row in store.rows("fund_filings", symbol=symbol, source=_SOURCE,
                                      start=first.isoformat(), end=last.isoformat(), limit=1000000)
            if _is_summary(row) and row.get("source_fund_id") == fund_id and row.get("record_id") in requested]
    if len(rows) != len(ids) or _fingerprint(rows) != params.get("archive_fingerprint"):
        raise SourceError(_SOURCE, "configuration_changed", "归档公告已变更，请重新按公告日期分派批次")
    if params.get("verified_through"):
        try:
            through = date.fromisoformat(params["verified_through"])
        except (TypeError, ValueError) as exc:
            raise SourceError(_SOURCE, "input", "经理变更核对截止日无效") from exc
        if not last <= through <= cn_today():
            raise SourceError(_SOURCE, "input", "经理变更核对截止日不得早于公告或晚于今日")
    return rows
