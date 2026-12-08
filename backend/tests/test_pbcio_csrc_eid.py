import json
from datetime import date

import httpx
import pytest

from app.custom.pbcio.fund_valuation import valuation_dates_to_check
from app.custom.pbcio.service import ResearchService
from app.data_providers import pbcio
from app.data_providers.pbcio.fund_nav_registrations import (
    FUND_NAV_REGISTRATIONS_FILE,
    FundNavRegistrations,
    read_fund_nav_registrations,
)

DAY = "2026-12-04"


def test_csrc_market_history_reuses_archived_dates_and_keeps_weekends(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "fixture", [
        {"symbol": "510300.SH", "market": "CN", "asset_type": "fund"},
    ])
    one_day, calls = provider(monkeypatch, [], {})
    missing, no_value, partial = "2026-12-05", "2026-12-06", "2026-12-07"
    raw = {
        DAY: [disclosure(1, "510300", day=DAY)],
        missing: [],
        no_value: [disclosure(2, "510300", nav="", day=no_value)],
        partial: [disclosure(3, "510300", day=partial), disclosure(4, "000002", day=partial)],
    }

    def provider_for_scope(name, config):
        assert name == "csrc_eid"
        one_day.config.update(config)
        return one_day

    def market_page(_url, params, **_kwargs):
        scope = {item["name"]: item["value"] for item in json.loads(params["aoData"])}
        calls.append(scope)
        rows = raw[scope["startDate"]]
        return {"sEcho": scope["sEcho"], "iTotalRecords": len(rows), "iTotalDisplayRecords": len(rows), "aaData": rows}

    one_day.get_json = market_page
    monkeypatch.setattr(pbcio, "create_provider", provider_for_scope)
    service.configure_source("csrc_eid", {}, True)
    for day in raw:
        job = service.submit("csrc_eid", "fund_nav", {"date": day})["job"]
        result = service.jobs.run_one(job["id"])["result"]
        if day == missing:
            assert result["reason"] == "该估值日接口未返回原始披露"
        if day == no_value:
            assert result["reason"] == "该估值日有原始披露，暂未取得可归档的单位净值"
    assert "__all__" + DAY in service.store.manifest()["datasets"]["fund_nav"]["csrc_eid"]
    assert len(calls) == 4

    reopened = ResearchService(tmp_path)
    plan = reopened.submit("csrc_eid", "fund_nav", {
        "start_date": DAY, "end_date": partial, "only_pending_valuation_dates": True,
    })["job"]
    result = reopened.jobs.run_one(plan["id"])["result"]
    assert result["metadata"]["valuation_dates_published"] == [DAY, partial]
    assert result["metadata"]["valuation_dates_no_disclosures"] == [missing]
    assert result["metadata"]["valuation_dates_queued"] == [no_value]
    assert len(result["child_job_ids"]) == 1
    assert len(calls) == 4

    reopened.store.publish("fund_nav", "csrc_eid", [{
        "symbol": "510300.SH", "date": missing, "unit_nav": 1.25, "date_role": "fund_nav_date",
    }])
    retry = reopened.submit("csrc_eid", "fund_nav", {"date": missing, "only_pending_valuation_dates": True})["job"]
    disputed = reopened.jobs.run_one(retry["id"])["result"]["metadata"]
    assert disputed["valuation_dates_no_disclosures"] == []
    assert disputed["valuation_dates_queued"] == [missing]


def test_csrc_directory_prerequisite_refreshes_once_and_archive_uses_new_codes(tmp_path, monkeypatch):
    from app.custom.pbcio import service as research
    from app.data_providers.pbcio.base import FetchResult

    service = ResearchService(tmp_path)
    service.configure_source("fuyao", {}, True)
    service.configure_source("csrc_eid", {"refresh_fund_catalog": True}, True)
    csrc, _ = provider(monkeypatch, [], {})
    requests = []
    target = "029913.OF"

    class Fuyao:
        def fetch(self, dataset, params):
            requests.append(("fuyao", params.get("asset_type")))
            assert dataset == "catalog"
            return FetchResult([{"symbol": target, "market": "CN", "asset_type": "fund"}], "fuyao",
                               {"scope": {"asset_type": "fund"}, "identity_basis": "fuyao_full_share_directory",
                                "replace_source": True})

    def make_provider(name, config):
        if name == "fuyao":
            return Fuyao()
        csrc.config.update(config)
        return csrc

    def publication(_url, params, **_kwargs):
        scope = {item["name"]: item["value"] for item in json.loads(params["aoData"])}
        requests.append(("csrc_eid", scope["startDate"]))
        assert csrc.config["fund_share_symbols"]["029913"] == {target}
        row = disclosure(5, "029913", day=scope["startDate"])
        return {"sEcho": scope["sEcho"], "iTotalRecords": 1, "iTotalDisplayRecords": 1, "aaData": [row]}

    csrc.get_json = publication
    monkeypatch.setattr(research, "resolve_credentials", lambda _spec, saved, _directory: dict(saved.get("config") or {}))
    monkeypatch.setattr(pbcio, "create_provider", make_provider)
    batch = []
    for day in [DAY, "2026-12-07"]:
        job = service.submit("csrc_eid", "fund_nav", {"date": day})["job"]
        batch.append(service.jobs.run_one(job["id"]))
    assert requests == [("fuyao", "fund"), ("csrc_eid", DAY), ("csrc_eid", "2026-12-07")]
    assert [item["result"]["metadata"]["fund_directory_refresh"]["status"] for item in batch] == ["refreshed", "reused"]
    assert [item["status"] for item in batch] == ["succeeded", "succeeded"]


def test_csrc_does_not_dispatch_market_history_when_opted_in_directory_is_unavailable(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source("csrc_eid", {"refresh_fund_catalog": True}, True)
    monkeypatch.setattr(pbcio, "create_provider", lambda *_args, **_kwargs: pytest.fail("未确认前置目录时不应请求接口"))
    parent = service.submit("csrc_eid", "fund_nav", {"start_date": DAY, "end_date": "2026-12-07"})["job"]
    failed = service.jobs.run_one(parent["id"])
    assert failed["status"] == "failed" and failed["error_category"] == "configuration"
    assert "扶摇" in failed["error"]
    assert [row["id"] for row in service.jobs.list()] == [parent["id"]]
    assert service.store.rows("fund_nav", source="csrc_eid") == []


def test_csrc_market_history_can_plan_366_calendar_days_without_network(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source("csrc_eid", {}, True)
    monkeypatch.setattr(pbcio, "create_provider", lambda *_args, **_kwargs: pytest.fail("分派估值日不应请求接口"))
    parent = service.submit("csrc_eid", "fund_nav", {
        "start_date": "2025-12-07", "end_date": "2026-12-07", "only_pending_valuation_dates": True,
    }, priority=2)["job"]
    result = service.jobs.run_one(parent["id"])["result"]
    assert len(result["child_job_ids"]) == 366
    assert result["metadata"]["valuation_dates_queued"][0] == "2025-12-07"
    assert result["metadata"]["valuation_dates_queued"][-1] == "2026-12-07"
    reopened = ResearchService(tmp_path)
    assert reopened.jobs.get(parent["id"])["child_progress"]["active"] == 366


def disclosure(record, code, *, fund=17, nav="1.2", accumulated="2.3", day=DAY, bulletin=None, form=None):
    return {
        "idStr": record, "code": code, "valuationDate": day, "fund": {"idStr": fund, "raiseCurrency": ""},
        "shareNetValue": nav, "totalNetValue": accumulated, "gainPerWan": "0.45",
        "uploadInfoDetail": {"idStr": bulletin}, "classification": {"code": form},
    }


def registered_nav(*, listed_symbol="160001.SZ", **overrides):
    fields = {
        "fund_id": "17", "symbol": "160001.OF", "listed_symbol": listed_symbol,
        "first_date": DAY, "last_date": DAY, "share_form": "2030-1010",
        "share_name": "测试基金（LOF）A", "evidence_url": "https://example.com/disclosure",
    }
    return FundNavRegistrations.model_validate({"registrations": [{**fields, **overrides}]})


def provider(monkeypatch, rows, symbols, *, alter=lambda _offset, payload: payload, page_size=4,
             money_rows=None):
    from app.data_providers.pbcio import csrc_eid

    monkeypatch.setattr(csrc_eid, "_PAGE_SIZE", page_size)
    requests = []

    def transport(request):
        args = {item["name"]: item["value"] for item in json.loads(request.url.params["aoData"])}
        assert request.url.host == "eid.csrc.gov.cn"
        assert request.url.path == "/fund/disclose/getPublicFundJZInfoMore.do"
        assert request.headers["X-Requested-With"] == "XMLHttpRequest"
        start, size = args["iDisplayStart"], args["iDisplayLength"]
        requests.append(args)
        selected = money_rows if args["fundType"] and money_rows is not None else rows
        if isinstance(selected, int):
            return httpx.Response(selected)
        return httpx.Response(200, json=alter(start, {
            "iTotalRecords": len(selected), "iTotalDisplayRecords": len(selected),
            "sEcho": str(args["sEcho"]), "aaData": selected[start:start + size],
        }))

    return pbcio.create_provider("csrc_eid", {"min_interval": 0, "fund_share_symbols": symbols},
                                 client=httpx.Client(transport=httpx.MockTransport(transport))), requests


def test_nav_audit_distinguishes_fund_layers_money_and_unresolved_shares(monkeypatch):
    share = disclosure(1, "100011", fund=17, bulletin=71, form="2030-1010")
    parent = disclosure(2, "100010", fund=17, bulletin=71, form="2030-1030", nav="")
    money = disclosure(3, "100020", fund=18, bulletin=72, form="2030-1010", nav="")
    dated_nav = disclosure(4, "100021", fund=18, bulletin=72, form="2030-1020")
    unresolved = disclosure(5, "100030", fund=19, bulletin=71, form="2030-1030", nav="")

    def typed(row):
        return {**row, "fund": {**row["fund"], "fundType": {"code": "6020-6020"}}}

    later_notice = {**unresolved, "uploadInfoDetail": {"idStr": 73}}
    source, requests = provider(
        monkeypatch, [share, parent, money, dated_nav, unresolved],
        {row["code"]: {row["code"] + ".OF"} for row in (share, parent, money, dated_nav, unresolved)},
        money_rows=[typed(money), typed(dated_nav), typed(later_notice)],
    )
    result = source.fetch("fund_nav", {"date": DAY})
    assert [row["symbol"] for row in result.rows] == ["100011.OF", "100021.OF"]
    assert [r["fundType"] for r in requests] == ["", "", "6020-6020"]
    assert result.metadata["missing_unit_nav_rows"] == 3
    assert result.metadata["fund_level_companion_nav_rows"] == 1
    assert result.metadata["money_market_without_unit_nav_rows"] == 1
    assert result.metadata["unresolved_unit_nav_rows"] == 1
    assert result.metadata["partial"] is True
    assert result.metadata["failed_symbols"] == [{
        "symbol": "100030.OF", "category": "missing_unit_nav",
        "message": "原披露未提供可核验的单位净值",
    }]


def test_unavailable_money_filter_preserves_nav_but_does_not_confirm_the_date(monkeypatch):
    source, _ = provider(monkeypatch, [
        disclosure(1, "100011", bulletin=71, form="2030-1010"),
        disclosure(2, "100020", fund=18, bulletin=72, form="2030-1010", nav=""),
    ], {"100011": {"100011.OF"}, "100020": {"100020.OF"}}, money_rows=403)
    result = source.fetch("fund_nav", {"date": DAY})
    assert [row["symbol"] for row in result.rows] == ["100011.OF"]
    assert result.metadata["money_market_disclosure_check"] == "unavailable"
    assert result.metadata["unresolved_unit_nav_rows"] == 1
    assert result.metadata["partial"] is True


def test_pending_nav_plan_keeps_archived_days_with_source_gaps(tmp_path):
    service = ResearchService(tmp_path)
    entry = {"symbol": "100011.OF", "date": DAY, "unit_nav": 1.2, "date_role": "fund_nav_date"}
    metadata = {"market_batch": True, "observation_kind": "fund_nav_date", "valuation_start": DAY,
                "valuation_end": DAY, "raw_record_count": 2, "missing_unit_nav_rows": 1}
    service.store.publish("fund_nav", "csrc_eid", [entry], metadata)
    audited_day = "2026-12-03"
    service.store.publish("fund_nav", "csrc_eid", [{**entry, "date": audited_day}], {
        **metadata, "valuation_start": audited_day, "valuation_end": audited_day,
        "unresolved_unit_nav_rows": 0, "fund_level_companion_nav_rows": 1,
        "money_market_without_unit_nav_rows": 0,
    })
    service.configure_source("csrc_eid", {}, True)
    job = service.submit("csrc_eid", "fund_nav", {"start_date": audited_day, "end_date": DAY,
                                                 "only_pending_valuation_dates": True})["job"]
    result = service.jobs.run_one(job["id"])["result"]
    assert result["metadata"]["valuation_dates_published"] == [audited_day, DAY]
    assert result["metadata"]["valuation_dates_queued"] == []
    assert service.store.rows("fund_nav", source="csrc_eid", symbol="100011.OF",
                              start=DAY, end=DAY)[0]["unit_nav"] == 1.2


def test_pending_nav_plan_retries_a_day_whose_latest_check_failed(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "csrc_eid", [
        {"symbol": "100011.OF", "date": DAY, "unit_nav": 1.2, "date_role": "fund_nav_date"},
    ], {"market_batch": True, "observation_kind": "fund_nav_date", "valuation_start": DAY,
        "valuation_end": DAY, "raw_record_count": 2})

    class Checks:
        def latest_market_date_checks(self, source, dataset, dates):
            return {DAY: ("failed", {})}

    plan = valuation_dates_to_check(service.store, Checks(), "fund_nav", date.fromisoformat(DAY),
                                    date.fromisoformat(DAY), pending_only=True)
    assert plan["valuation_dates_published"] == []
    assert plan["valuation_dates_queued"] == [DAY]


def test_official_market_pages_map_only_unambiguous_registered_fund_shares(monkeypatch):
    rows = [
        disclosure(1, "000001"), disclosure(2, "000001", nav="", accumulated=""),
        disclosure(3, "510300", nav="3.5", accumulated=""),
        disclosure(4, "000002", nav="", accumulated=""),
        disclosure(5, "160001"), disclosure(6, "000099"),
        disclosure(7, "000003"), disclosure(8, "000003", nav="1.3"),
        disclosure(9, "000004"), disclosure(10, "000004", fund=18, nav="", accumulated=""),
        disclosure(11, "000005", nav="invalid"),
    ]
    shares = {
        "000001": {"000001.OF"}, "510300": {"510300.SH"}, "000002": {"000002.OF"},
        "160001": {"160001.OF", "160001.SZ"}, "000003": {"000003.OF"},
        "000004": {"000004.OF"}, "000005": {"000005.OF"},
    }
    source, requests = provider(monkeypatch, rows, shares)
    result = source.fetch("fund_nav", {"date": DAY})

    assert [r["iDisplayStart"] for r in requests] == [0, 4, 8]
    assert {(r["startDate"], r["endDate"], r["fundCode"]) for r in requests} == {(DAY, DAY, "")}
    assert [(r["symbol"], r["unit_nav"], r["accum_nav"]) for r in result.rows] == [
        ("000001.OF", 1.2, 2.3), ("510300.SH", 3.5, None),
    ]
    for row in result.rows:
        assert row["date"] == DAY and row["date_role"] == "fund_nav_date"
        assert row["source_fund_id"] == "17" and row["currency"] is None
        assert "adj_nav" not in row and "announcement_date" not in row
    assert result.metadata["raw_record_count"] == 11
    assert result.metadata["missing_unit_nav_rows"] == 3
    assert result.metadata["unregistered_fund_shares"] == 1
    assert result.metadata["ambiguous_fund_shares"] == 2
    assert result.metadata["conflicting_nav_shares"] == 1
    assert result.metadata["invalid_nav_rows"] == 1
    assert result.metadata["partial"] is True


@pytest.mark.parametrize("params", [{"date": DAY}, {"symbol": "100001.OF", "date": DAY}])
def test_nav_uses_first_share_class_of_the_same_bulletin(params, monkeypatch):
    rows = [
        disclosure(1, "100001", nav="1.25", accumulated="1.5", bulletin=71, form="2030-1030"),
        disclosure(2, "100001", nav="1.27", accumulated="1.52", bulletin=71, form="2030-1010"),
    ]
    source, _ = provider(monkeypatch, rows, {"100001": {"100001.OF"}})
    result = source.fetch("fund_nav", params)
    row, = result.rows
    assert (row["symbol"], row["unit_nav"], row["accum_nav"]) == ("100001.OF", 1.27, 1.52)
    assert row["source_record_id"] == "2"
    assert row["source_disclosure_id"] == "71"
    assert row["source_nav_scope"] == "share_class"
    assert row["source_fund_level_record_ids"] == ["1"]
    assert result.metadata["resolved_fund_level_conflicts"] == 1
    assert result.metadata["conflicting_nav_shares"] == 0
    assert result.metadata["partial"] is False


@pytest.mark.parametrize("bulletin", [72, None])
def test_different_or_unidentified_bulletins_keep_the_nav_conflict(bulletin, monkeypatch):
    rows = [
        disclosure(1, "100001", nav="1.25", bulletin=71, form="2030-1030"),
        disclosure(2, "100001", nav="1.27", bulletin=bulletin, form="2030-1010"),
    ]
    source, _ = provider(monkeypatch, rows, {"100001": {"100001.OF"}})
    result = source.fetch("fund_nav", {"date": DAY})
    assert result.rows == []
    assert result.metadata["conflicting_nav_shares"] == 1
    assert result.metadata["resolved_fund_level_conflicts"] == 0


def test_two_distinct_share_values_remain_a_conflict_within_one_bulletin(monkeypatch):
    rows = [
        disclosure(1, "100001", nav="1.25", bulletin=71, form="2030-1030"),
        disclosure(2, "100001", nav="1.27", bulletin=71, form="2030-1010"),
        disclosure(3, "100001", nav="1.29", bulletin=71, form="2030-1010"),
    ]
    source, _ = provider(monkeypatch, rows, {"100001": {"100001.OF"}})
    result = source.fetch("fund_nav", {"date": DAY})
    assert result.rows == []
    assert result.metadata["conflicting_nav_shares"] == 1
    assert result.metadata["resolved_fund_level_conflicts"] == 0


def test_missing_class_nav_does_not_fall_back_to_same_bulletin_fund_total(monkeypatch):
    rows = [
        disclosure(1, "100001", nav="1.25", bulletin=71, form="2030-1030"),
        disclosure(2, "100001", nav="", bulletin=71, form="2030-1010"),
        disclosure(3, "100002", nav="1.4", bulletin=73, form="2030-1030"),
    ]
    source, _ = provider(monkeypatch, rows, {"100001": {"100001.OF"}, "100002": {"100002.OF"}})
    result = source.fetch("fund_nav", {"date": DAY})
    assert [(row["symbol"], row["unit_nav"]) for row in result.rows] == [("100002.OF", 1.4)]
    assert result.metadata["missing_disclosed_share_nav"] == 1
    assert result.metadata["failed_symbols"][0]["category"] == "missing_share_nav"
    assert result.metadata["partial"] is True


@pytest.mark.parametrize("issue", ["count", "overlap", "short_page", "echo", "wrong_date"])
def test_unstable_or_wrong_page_cannot_publish_a_partial_snapshot(monkeypatch, issue):
    rows = [disclosure(i, f"{i:06d}") for i in range(1, 7)]

    def alter(offset, payload):
        if offset:
            if issue == "count":
                payload["iTotalRecords"] += 1
                payload["iTotalDisplayRecords"] += 1
            elif issue == "overlap":
                payload["aaData"][0] = rows[0]
            elif issue == "short_page":
                payload["aaData"].pop()
            elif issue == "echo":
                payload["sEcho"] = "1"
            else:
                payload["aaData"][0] = disclosure(5, "000005", day="2026-12-03")
        return payload

    source, _ = provider(monkeypatch, rows, {"000001": {"000001.OF"}}, alter=alter)
    with pytest.raises(pbcio.SourceError) as exc:
        source.fetch("fund_nav", {"date": DAY})
    assert exc.value.category == "invalid_data"


def test_single_share_uses_disclosed_history_with_stable_record_selection(monkeypatch):
    rows = [
        disclosure(2, "510300"), disclosure(1, "510300"),
        disclosure(3, "510300", nav="1.3", day="2026-12-07"),
    ]
    source, requests = provider(monkeypatch, rows, {"510300": {"510300.SH"}})
    result = source.fetch("fund_nav", {"symbol": "510300.SH", "start_date": DAY, "end_date": "2026-12-07"})
    assert requests[0]["fundCode"] == "510300"
    assert [(row["date"], row["source_record_id"]) for row in result.rows] == [(DAY, "1"), ("2026-12-07", "3")]
    assert result.metadata["partial"] is False
    with pytest.raises(pbcio.SourceError, match="份额代码"):
        source.fetch("fund_nav", {"symbol": "510300.OF", "date": DAY})
    assert len(requests) == 1


def test_reviewed_nav_registration_keeps_one_fact_for_two_registrations(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    symbols = {"160001.OF", "160001.SZ"}
    service.store.publish("catalog", "fixture", [
        {"symbol": symbol, "market": "CN", "asset_type": "fund"} for symbol in sorted(symbols)
    ])
    (service.store.root / FUND_NAV_REGISTRATIONS_FILE).write_text(registered_nav().model_dump_json(), encoding="utf-8")
    rows = [
        {**disclosure(1, "160001", nav="1.2", bulletin=71, form="2030-1030"), "shortName": "测试基金"},
        {**disclosure(2, "160001", nav="1.3", bulletin=71, form="2030-1010"), "shortName": "测试基金(LOF) A"},
    ]
    source, requests = provider(monkeypatch, rows, {})

    def create_provider(name, config):
        assert name == "csrc_eid"
        source.config.update(config)
        return source

    monkeypatch.setattr(pbcio, "create_provider", create_provider)
    service.configure_source("csrc_eid", {}, True)
    manual = service.submit("csrc_eid", "fund_nav", {"symbol": "160001.SZ", "date": DAY})["job"]
    result = service.jobs.run_one(manual["id"])
    assert result["status"] == "succeeded"
    assert result["result"]["metadata"]["linked_nav_channels"] == 1
    assert requests[0]["fundCode"] == "160001"
    bulk = service.submit("csrc_eid", "fund_nav", {"date": DAY})["job"]
    assert service.jobs.run_one(bulk["id"])["status"] == "succeeded"
    assert requests[-1]["fundCode"] == ""

    reopened = ResearchService(tmp_path)
    rows = reopened.store.rows("fund_nav")
    assert [(row["symbol"], row["unit_nav"]) for row in rows] == [("160001.OF", 1.3)]
    linked = reopened.observations("fund_nav", "160001.SZ")
    assert linked["source"] == "csrc_eid"
    assert linked["summary"]["nav_registration_dates"] == 1
    row, = linked["rows"]
    assert (row["symbol"], row["nav_canonical_symbol"], row["source_record_id"]) == ("160001.SZ", "160001.OF", "2")
    assert row["nav_registration_evidence"]["evidence_url"] == "https://example.com/disclosure"
    assert reopened.observations("daily", "160001.SZ")["rows"] == []

    # An older direct record for the same venue and date can disagree with a verified link.
    reopened.store.publish("fund_nav", "csrc_eid", [
        {"symbol": "160001.SZ", "date": DAY, "unit_nav": 1.5, "source_fund_id": "17"}
    ])
    linked = reopened.observations("fund_nav", "160001.SZ")
    assert linked["summary"]["nav_registration_conflicts"] == 1
    assert [row["unit_nav"] for row in linked["rows"]] == [1.5]


def test_off_exchange_proof_and_exact_share_do_not_create_a_venue_alias(monkeypatch):
    source, _ = provider(monkeypatch, [
        {**disclosure(2, "160001", nav="1.3", form="2030-1010"), "shortName": "测试基金(LOF) A"},
    ], {"160001": {"160001.OF", "160001.SZ"}})
    source.config["fund_nav_registrations"] = registered_nav(listed_symbol=None)
    result = source.fetch("fund_nav", {"date": DAY})
    row, = result.rows
    assert row["symbol"] == "160001.OF"
    assert result.metadata["unverified_nav_channels"] == 1
    assert result.metadata["partial"] is True
    with pytest.raises(pbcio.SourceError, match="份额代码"):
        source.fetch("fund_nav", {"symbol": "160001.SZ", "date": DAY})

    for changed_link in (
        registered_nav(fund_id="19"),
        registered_nav(share_name="测试基金 C"),
        registered_nav(first_date="2026-12-01", last_date="2026-12-03"),
    ):
        source.config["fund_nav_registrations"] = changed_link
        result = source.fetch("fund_nav", {"date": DAY})
        assert not result.rows
        assert result.metadata["ambiguous_fund_shares"] == 1


def test_nav_registration_file_rejects_ambiguous_periods_and_nonmatching_codes(tmp_path):
    assert read_fund_nav_registrations(tmp_path).registrations == ()
    path = tmp_path / FUND_NAV_REGISTRATIONS_FILE
    binding = registered_nav().model_dump(mode="json")["registrations"][0]
    path.write_text(json.dumps({"registrations": [binding, binding]}), encoding="utf-8")
    with pytest.raises(ValueError, match="格式无效"):
        read_fund_nav_registrations(tmp_path)
    path.write_text(json.dumps({"registrations": [{**binding, "listed_symbol": "160002.SZ"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="格式无效"):
        read_fund_nav_registrations(tmp_path)


def test_money_template_keeps_signed_income_and_dimensions_separate(monkeypatch):
    def earning(record, code, income, ratio, percent=None):
        return {**disclosure(record, code, nav="", accumulated=""),
                "gainPer": income, "yearSevenDayYieldRate": ratio, "yearSevenDayYieldRatePercent": percent}

    source, requests = provider(monkeypatch, [
        earning(1, "000001", "-0.0351", "0", "0%"),
        earning(2, "000002", "0.3012", "0.01843", "1.843%"),
        earning(3, "000003", "0.2123", "", ""),
        earning(4, "000004", "0.2000", "0.01843", "1.840%"),
        earning(5, "000005", "0.1100", "0.00843"),
        earning(6, "000005", "0.2100", "0.00643"),
        disclosure(7, "000006"),
        earning(8, "000007", "0.2620（每百份）", "0.01111", "1.111%"),
        earning(9, "000008", "0.3195（每百万份）", "0.01222", "1.222%"),
    ], {f"{number:06d}": {f"{number:06d}.OF"} for number in range(1, 9)})

    data = source.fetch("fund_money_yield", {"date": DAY})
    assert [params["fundType"] for params in requests] == ["6020-6020"] * 3
    assert [(row["symbol"], row["income_per_10000"], row["seven_day_annualized_yield"]) for row in data.rows] == [
        ("000001.OF", -0.0351, 0), ("000002.OF", 0.3012, 0.01843), ("000003.OF", 0.2123, None),
        ("000007.OF", 26.2, 0.01111), ("000008.OF", 0.003195, 0.01222),
    ]
    assert all(row["date_role"] == "fund_yield_date" and row["unit"] == "ratio" and "unit_nav" not in row
               and row["currency"] is None for row in data.rows)
    assert data.metadata["conflicting_yield_shares"] == data.metadata["invalid_yield_shares"] == 1
    assert data.metadata["missing_yield_fields"] == 1
    assert data.metadata["converted_income_rows"] == 2
    assert [(row["source_income_amount"], row["source_income_shares"]) for row in data.rows[-2:]] == [
        (0.262, 100), (0.3195, 1000000),
    ]
    assert data.metadata["partial"] is True
    assert data.metadata["market_batch"] is True


def test_original_fund_source_keeps_daily_yield_partitions_independent_of_nav(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    symbol = "000198.OF"
    service.store.publish("catalog", "fixture", [
        {"symbol": symbol, "market": "CN", "asset_type": "fund", "category": "货币市场型"},
    ])
    source, calls = provider(monkeypatch, [], {})
    row = {**disclosure(1, "000198", nav="", accumulated=""),
           "gainPer": "0.3012", "yearSevenDayYieldRate": "0.019", "yearSevenDayYieldRatePercent": "1.9%"}

    def create_provider(name, config):
        assert name == "csrc_eid"
        source.config.update(config)
        return source

    def fetch_page(_url, params, **_kwargs):
        args = {item["name"]: item["value"] for item in json.loads(params["aoData"])}
        calls.append(args)
        return {"sEcho": args["sEcho"], "iTotalRecords": 1, "iTotalDisplayRecords": 1, "aaData": [row]}

    monkeypatch.setattr(pbcio, "create_provider", create_provider)
    source.get_json = fetch_page
    service.configure_source("csrc_eid", {}, True)
    service.configure_source("csrc_eid", {}, True)
    schedules = service.config()["schedules"]
    assert [x["request"]["dataset"] for x in schedules] == ["fund_nav", "fund_money_yield", "fund_filings", "fund_profiles", "fund_managers"]
    assert all(not plan["enabled"] for plan in schedules)
    assert all(plan["request"]["params"]["use_archived_filings"] for plan in schedules[-2:])
    job = service.submit("csrc_eid", "fund_money_yield", {"date": DAY})["job"]
    assert service.jobs.run_one(job["id"])["status"] == "succeeded"
    assert len(calls) == 1 and calls[0]["fundType"] == "6020-6020"
    assert list(service.store.manifest()["datasets"]["fund_money_yield"]["csrc_eid"]) == ["__all__" + DAY]
    actual = service.observations("fund_money_yield", symbol)
    assert actual["source"] == "csrc_eid"
    assert actual["rows"][0]["income_per_10000"] == 0.3012
    assert actual["summary"]["date_role"] == "fund_yield_date"
    assert service.observations("fund_nav", symbol)["rows"] == []


def test_same_trading_code_keeps_verified_classes_and_revisions_distinct(tmp_path, monkeypatch):
    symbol = "370010.OF"

    def earning(record, name, form, value):
        return {**disclosure(record, "370010", fund=15, nav="", form=form, bulletin=7100),
                "shortName": name, "gainPer": value, "yearSevenDayYieldRate": "0.0200"}

    source, _ = provider(monkeypatch, [
        earning(1, "摩根货币A", "2030-1010", "0.1111"),
        earning(2, "摩根货币B", "2030-1020", "0.2222"),
        earning(3, "未核实份额", "2030-1030", "0.3333"),
    ], {"370010": {symbol}}, page_size=10)
    original = source.fetch("fund_money_yield", {"date": DAY})
    assert original.metadata["shared_code_class_rows"] == 2
    assert original.metadata["unverified_yield_share"] == 1
    assert [(row["source_share_class"], row["income_per_10000"]) for row in original.rows] == [("A", 0.1111), ("B", 0.2222)]
    store = ResearchService(tmp_path)
    store.store.publish("fund_money_yield", "csrc_eid", original.rows, original.metadata)
    updated = {**original.rows[-1], "income_per_10000": 0.2345, "source_record_id": "99"}
    store.store.publish("fund_money_yield", "csrc_eid", [updated], original.metadata)
    reopened = ResearchService(tmp_path)
    observed = reopened.observations("fund_money_yield", symbol)
    assert [(row["source_share_class"], row["income_per_10000"]) for row in observed["rows"]] == [("A", 0.1111), ("B", 0.2345)]
    selected = reopened.observations("fund_money_yield", symbol, filters={"source_share_class": "B"})
    assert selected["rows"] == [observed["rows"][-1]]


def test_market_sync_runs_in_original_queue_reads_catalog_and_preserves_history(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.store.publish("catalog", "fixture", [
        {"symbol": "510300.SH", "market": "CN", "asset_type": "fund"},
        {"symbol": "000001.SH", "market": "CN", "asset_type": "index"},
    ])
    day2 = "2026-12-05"
    source, calls = provider(monkeypatch, [], {})
    source.get_json = lambda _url, params, **_kw: _single_fixture_for_requested_day(params)

    def create_provider(name, config):
        assert name == "csrc_eid"
        source.config.update(config)
        return source

    def _single_fixture_for_requested_day(params):
        args = {item["name"]: item["value"] for item in json.loads(params["aoData"])}
        calls.append(args)
        day = args["startDate"]
        rows = [
            disclosure(10, "510300", nav="3.1" if day == DAY else "3.2", day=day),
            *([disclosure(20, "000001")] if day == DAY else []),
        ]
        return {"sEcho": args["sEcho"], "iTotalRecords": len(rows), "iTotalDisplayRecords": len(rows), "aaData": rows}

    monkeypatch.setattr(pbcio, "create_provider", create_provider)
    service.configure_source("csrc_eid", {}, True)
    assert not service.config()["schedules"][0]["enabled"]
    request = service.submit("csrc_eid", "fund_nav", {"start_date": DAY, "end_date": day2})["job"]
    parent = service.jobs.run_one(request["id"])
    assert parent["status"] == "dispatched"
    ids = parent["result"]["child_job_ids"]
    assert [service.jobs.run_one(item)["status"] for item in ids] == ["partial", "succeeded"]
    assert [r["startDate"] for r in calls] == [DAY, day2]
    service.set_routes({"fund_nav:510300.SH": "csrc_eid"})
    history = service.observations("fund_nav", "510300.SH")
    assert history["source"] == "csrc_eid"
    assert [(row["date"], row["unit_nav"]) for row in history["rows"]] == [(DAY, 3.1), (day2, 3.2)]
    assert service.observations("fund_nav", "510300.SH", limit=1)["summary"] == {
        "count": 2, "start_date": DAY, "end_date": day2, "date_role": "fund_nav_date",
    }
    assert not service.store.rows("fund_nav", symbol="000001.SH")
    retry = service.jobs.retry(ids[1])
    assert service.jobs.run_one(retry["id"])["status"] == "succeeded"
    assert service.observations("fund_nav", "510300.SH")["rows"] == history["rows"]


def test_market_partitions_participate_in_fund_source_selection(tmp_path):
    from app.custom.pbcio.routing import preview

    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "csrc_eid", [
        {"symbol": f"{i:06d}.OF", "date": DAY, "unit_nav": 1.2} for i in range(1, 1002)
    ])
    service.store.publish("fund_nav", "fuyao", [
        {"symbol": f"{i:06d}.OF", "date": DAY, "unit_nav": 1.3} for i in range(1, 1002)
    ])

    result = service.observations("fund_nav", "000001.OF")

    assert set(result["available_sources"]) == {"csrc_eid", "fuyao"}
    assert result["rows"] == []
    assert service.observations("fund_nav", "000001.OF", source="csrc_eid")["rows"][0]["unit_nav"] == 1.2
    service.configure_source("csrc_eid", {}, True)
    change = preview(service, dataset="fund_nav", source="csrc_eid", symbol="000001.OF")
    assert change["first_date"] == change["last_date"] == DAY
    assert change["changes"]["available_fields"]["after"] == ["单位净值"]


def test_fund_history_does_not_join_disclosures_with_different_issuer_fund_ids(tmp_path):
    service = ResearchService(tmp_path)
    service.store.publish("fund_nav", "csrc_eid", [
        {"symbol": "000001.OF", "date": DAY, "unit_nav": 1.2, "source_fund_id": "17"},
        {"symbol": "000001.OF", "date": "2026-12-07", "unit_nav": 1.3, "source_fund_id": "18"},
    ])
    joined = service.observations("fund_nav", "000001.OF")
    assert joined["rows"] == [] and "不同的官方披露身份" in joined["reason"]
    isolated = service.observations("fund_nav", "000001.OF", end=DAY)
    assert isolated["rows"][0]["source_fund_id"] == "17"
