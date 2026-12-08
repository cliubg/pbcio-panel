import json
from types import SimpleNamespace

import httpx
import pytest

from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import write_json
from app.data_providers import pbcio

DAY = "2026-12-07"


def notice(identifier, code="100001", *, kind="FA010080", published=DAY, fund=51):
    return {
        "reportName": "测试基金产品资料概要更新" if kind != "FC100050" else "测试基金基金经理变更公告",
        "fundShortName": "测试基金",
        "fundCode": code,
        "fundId": fund,
        "reportCode": kind,
        "uploadInfoId": identifier,
        "uploadInfoDetailId": identifier + 100,
        "reportSendDate": published,
        "uploadDate": "2026-12-04",
        "organName": "测试基金管理有限公司",
        "isShowInfo": 1,
        "correctionsNum": 0,
    }


def fixture(rows, symbols, modify=lambda payload, _args: payload):
    requested = []

    def transport(request):
        assert request.url.host == "eid.csrc.gov.cn"
        assert request.url.path == "/fund/disclose/advanced_search_report.do"
        args = {item["name"]: item["value"] for item in json.loads(request.url.params["aoData"])}
        requested.append(args)
        result = rows[args["reportType"]]
        start, count = args["iDisplayStart"], args["iDisplayLength"]
        return httpx.Response(200, json=modify({
            "iTotalRecords": len(result), "iTotalDisplayRecords": len(result), "sEcho": args["sEcho"],
            "aaData": result[start:start + count],
        }, args))

    return pbcio.create_provider("csrc_eid", {"min_interval": 0, "fund_share_symbols": symbols},
                                 client=httpx.Client(transport=httpx.MockTransport(transport))), requested


def test_reads_market_product_notes_and_manager_changes_across_source_pages():
    main = [notice(i) for i in range(1, 22)]
    main.append(notice(34, "160001", fund=81))
    source, requested = fixture(
        {"FA011": main, "FC100050": [notice(31, kind="FC100050")]},
        {"100001": {"100001.OF"}, "160001": {"160001.OF", "160001.SZ"}},
    )

    data = source.fetch("fund_filings", {"date": DAY})

    assert [(r["reportType"], r["iDisplayStart"], r["iDisplayLength"]) for r in requested] == [
        ("FA011", 0, 20), ("FA011", 20, 20), ("FC100050", 0, 20),
    ]
    assert {(r["startUploadDate"], r["endUploadDate"]) for r in requested} == {(DAY, DAY)}
    assert len(data.rows) == 22
    assert {r["symbol"] for r in data.rows} == {"100001.OF"}
    assert {r["date"] for r in data.rows} == {DAY}
    assert {r["source_uploaded_date"] for r in data.rows} == {"2026-12-04"}
    assert {r["date_role"] for r in data.rows} == {"filing_date"}
    assert {r["source_product_code"] for r in data.rows} == {"100001"}
    assert {r["source_fund_id"] for r in data.rows} == {"51"}
    assert len({r["record_id"] for r in data.rows}) == 22
    manager_change = next(r for r in data.rows if r["source_report_code"] == "FC100050")
    assert manager_change["source_url"].endswith("instanceid=31")
    assert manager_change["announcement_scope"] == "fund_product"
    assert data.metadata["raw_record_count"] == 23
    assert data.metadata["partial"] is True
    assert data.metadata["failed_symbols"][0]["symbol"] == "160001"


def test_fund_filings_refuses_out_of_window_source_dates():
    source, _ = fixture(
        {"FA011": [notice(1, published="2026-12-08")], "FC100050": []},
        {"100001": {"100001.OF"}},
    )
    with pytest.raises(pbcio.SourceError, match="日期"):
        source.fetch("fund_filings", {"date": DAY})


def test_fund_filings_refuses_incomplete_pagination_before_any_publish():
    def break_second_page(payload, args):
        if args["iDisplayStart"] == 20:
            payload["aaData"] = []
        return payload

    source, _ = fixture(
        {"FA011": [notice(i) for i in range(1, 24)], "FC100050": []},
        {"100001": {"100001.OF"}}, break_second_page,
    )
    with pytest.raises(pbcio.SourceError, match="分页"):
        source.fetch("fund_filings", {"date": DAY})


def test_filtered_filing_search_does_not_publish_a_different_product():
    source, _ = fixture(
        {"FA011": [notice(1, "100002")], "FC100050": []},
        {"100001": {"100001.OF"}, "100002": {"100002.OF"}},
    )
    with pytest.raises(pbcio.SourceError, match="主代码"):
        source.fetch("fund_filings", {"symbol": "100001.OF", "date": DAY})


@pytest.mark.parametrize("wanted, manager, began, kind", [
    ("100001.OF", "李甲", "2021-06-01", "股票型"),
    ("100002.OF", "王乙", None, "股票型"),
])
def test_product_summary_uses_the_share_printed_in_the_source_pdf(monkeypatch, wanted, manager, began, kind):
    import pypdf

    common = "基金产品资料概要更新\n编制日期：2026 年12月4日\n送出日期：2026 年12月7日\n一、 产品概况\n"
    common += "基金简称    测试基金       基金代码    100001\n"
    after = "基金类型     股票型     交易币种     人民币\n二、 基金投资与净值表现\n"
    texts = {
        b"%PDF-1": common + "下属基金简称    测试基金A    下属基金代码    100001\n"
        + "基金经理    开始担任本基金基金经理的日期    证券从业日期\n"
        + "李甲      2021年6月1日          2010年2月1日\n" + after,
        b"%PDF-2": common + "下属基金简称    测试基金T    下属基金代码    100002\n"
        + "                    开始担任本基金    -\n"
        + "基金经理    王乙        基金经理的日期\n" + after,
        b"%PDF-3": "基金经理变更公告\n公告送出日期：2026年12月4日\n1.公告基本信息\n"
        + "基金主代码    100001\n离任基金经理姓名    王丙\n"
        + "2.离任基金经理的相关信息\n离任基金经理姓名    王丙\n离任日期    2026年12月2日\n",
    }

    def read_pdf(stream):
        return SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda **_: texts[stream.read()])])

    def transport(request):
        path = request.url.path
        if path.endswith("validate_fund.do"):
            return httpx.Response(200, json={"isSuccess": True, "fundId": 51})
        if path.endswith("fund_detail.do"):
            return httpx.Response(200, text='<td id="sp_fundCode" value="100001">100001</td>')
        if path.endswith("instance_show_pdf_id.do"):
            return httpx.Response(200, content=("%PDF-" + request.url.params["instanceid"]).encode())
        args = {item["name"]: item["value"] for item in json.loads(request.url.params["aoData"])}
        rows = [notice(1), notice(2)] if args["fundCode"] == "100001" and args["reportType"] == "FA011" else []
        if wanted == "100001.OF" and args["fundCode"] == "100001" and args["reportType"] == "FC100050":
            rows = [notice(3, kind="FC100050", published="2026-12-04")]
        return httpx.Response(200, json={
            "iTotalRecords": len(rows), "iTotalDisplayRecords": len(rows), "sEcho": args["sEcho"], "aaData": rows,
        })

    monkeypatch.setattr(pypdf, "PdfReader", read_pdf)
    config = {"min_interval": 0, "fund_share_symbols": {"100001": {"100001.OF"}, "100002": {"100002.OF"}}}
    source = pbcio.create_provider("csrc_eid", config, client=httpx.Client(transport=httpx.MockTransport(transport)))
    params = {"symbol": wanted, "date": DAY}

    profile, = source.fetch("fund_profiles", params).rows
    managers = source.fetch("fund_managers", params)
    appointment, = [row for row in managers.rows if row["manager_name"] == manager]

    assert (profile["symbol"], profile["source_product_code"], profile["fund_type"]) == (wanted, "100001", kind)
    assert profile["announcement_date"] == DAY and profile["document_compiled_date"] == "2026-12-04"
    assert profile["source_document_id"] == ("1" if wanted == "100001.OF" else "2")
    assert (appointment["symbol"], appointment["manager_name"], appointment["begin_date"]) == (wanted, manager, began)
    assert appointment["temporal_status"] == ("current" if began else "unverified")
    assert appointment["source_url"] == profile["source_url"]
    if wanted == "100001.OF":
        departed, = [row for row in managers.rows if row["manager_name"] == "王丙"]
        assert (departed["begin_date"], departed["end_date"]) == (None, "2026-12-02")
        assert departed["announcement_date"] == "2026-12-04" and departed["source_document_id"] == "3"
        assert not managers.metadata.get("partial")


def test_older_summary_cannot_replace_reviewed_subtype_and_future_change_does_not_leak(tmp_path):
    service = ResearchService(tmp_path)
    symbol = "100001.OF"
    profile = {"symbol": symbol, "date": "2026-12-06", "fund_type": "混合型", "source_fund_subtype": "偏股混合型"}
    service.store.publish("fund_profiles", "csrc_eid", [profile])
    service.store.publish("fund_profiles", "csrc_eid", [{**profile, "date": "2026-07-01", "source_fund_subtype": "偏债混合型"}])
    classified, = service.observations("fund_classifications", symbol)["rows"]
    assert (classified["category"], classified["source"]) == ("偏股混合型", "csrc_eid")

    service.store.publish("fund_managers", "csrc_eid", [{
        "symbol": symbol, "date": "2026-12-06", "announcement_date": "2026-12-06", "manager_name": "李甲",
        "temporal_status": "current", "begin_date": "2026-01-01", "verification_pending_date": DAY,
    }])
    before, = service.observations("fund_managers", symbol, filters={"manager_as_of": "2026-12-06"})["rows"]
    after, = service.observations("fund_managers", symbol, filters={"manager_as_of": DAY})["rows"]
    assert before["appointment_state"] == "current"
    assert after["appointment_state"] == "unverified"


def test_existing_source_settings_reveal_inactive_announcements_plan_without_replacing_old_plan(tmp_path):
    service = ResearchService(tmp_path)
    previous = {"id": "keep-existing-id", "enabled": True,
                "request": {"source": "csrc_eid", "dataset": "fund_nav", "params": {"rolling_days": 1}}}
    write_json(service.config_path, {"sources": {"csrc_eid": {"enabled": True}}, "schedules": [previous]}, private=True)
    plans = service.sources()["schedules"]
    assert plans[0] == previous
    announcements, = [plan for plan in plans if plan["request"]["dataset"] == "fund_filings"]
    assert announcements["enabled"] is False
    assert announcements["request"]["params"]["rolling_days"] == 3
    assert len(service.sources()["schedules"]) == len(plans)
