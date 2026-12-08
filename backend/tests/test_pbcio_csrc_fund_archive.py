from types import SimpleNamespace

import httpx
import pytest

from app.custom.pbcio.service import ResearchService
from app.data_providers import pbcio

DAY = "2026-12-07"


def summary(code: str, detail: str, *, title="测试基金资料概要") -> dict:
    return {
        "symbol": code + ".OF", "native_symbol": code, "source_product_code": code, "source_fund_id": "61",
        "source_document_id": detail, "source_document_detail_id": str(int(detail) + 100),
        "source_report_code": "FA010080", "date": DAY, "announcement_date": DAY,
        "record_id": f"{detail}:{int(detail) + 100}", "title": title,
        "source_url": f"http://eid.csrc.gov.cn/fund/disclose/instance_show_pdf_id.do?instanceid={detail}",
    }


@pytest.mark.parametrize("dataset", ["fund_profiles", "fund_managers"])
def test_archived_fund_job_parses_file_once_for_both_verified_shares_and_reopens(tmp_path, monkeypatch, dataset):
    import pypdf

    service = ResearchService(tmp_path)
    service.store.publish("catalog", "fixture", [
        {"symbol": code + ".OF", "market": "CN", "asset_type": "fund"}
        for code in ("100001", "100002")
    ])
    service.store.publish("fund_filings", "csrc_eid", [summary("100001", "1")])
    service.configure_source("csrc_eid", {}, True)
    text = (
        "基金产品资料概要更新\n编制日期：2026年12月7日\n送出日期：2026年12月7日\n一、产品概况\n"
        "基金简称    测试基金       基金代码    100001\n"
        "基金简称A    测试基金    基金代码A    100001\n"
        "              A\n"
        "基金简称C    测试基金C    基金代码C    100002\n"
        "基金类型    混合型        交易币种    人民币\n"
        "                    开始担任本基金基    2021年06月01日\n"
        "基金经理    李甲        金经理的日期\n"
        "                    证券从业日期      2010年01月01日\n二、基金投资与净值表现\n"
    )
    calls = []

    def transport(request):
        calls.append(request.url.path)
        assert request.url.host == "eid.csrc.gov.cn"
        if request.url.path.endswith("instance_show_pdf_id.do"):
            return httpx.Response(200, content=b"%PDF-synthetic")
        assert dataset == "fund_managers" and request.url.path.endswith("advanced_search_report.do")
        return httpx.Response(200, json={"sEcho": 1, "iTotalRecords": 0, "iTotalDisplayRecords": 0, "aaData": []})

    create_provider = pbcio.create_provider
    monkeypatch.setattr(pbcio, "create_provider", lambda name, config: create_provider(
        name, {**config, "min_interval": 0}, client=httpx.Client(transport=httpx.MockTransport(transport)),
    ))
    monkeypatch.setattr(pypdf, "PdfReader", lambda _: SimpleNamespace(
        pages=[SimpleNamespace(extract_text=lambda **_: text)],
    ))

    parent = service.submit("csrc_eid", dataset, {"use_archived_filings": True, "date": DAY})["job"]
    assigned = service.jobs.run_one(parent["id"])
    assert assigned["status"] == "dispatched"
    assert assigned["result"]["queued_jobs"] == 1
    child, = assigned["result"]["child_job_ids"]
    reopened = ResearchService(tmp_path)
    receipt = reopened.jobs.run_one(child)
    assert receipt["status"] == "succeeded", receipt
    assert receipt["result"]["rows_received"] == 2
    assert calls.count("/fund/disclose/instance_show_pdf_id.do") == 1
    for code in ("100001", "100002"):
        actual, = reopened.observations(dataset, code + ".OF", source="csrc_eid")["rows"]
        assert actual["native_symbol"] == code and actual["source_document_id"] == "1"
        if dataset == "fund_managers":
            assert actual["begin_date"] == "2021-06-01"
        else:
            assert actual["name"] == "测试基金" + ("A" if code == "100001" else "C")
    again = reopened.submit("csrc_eid", dataset, {"use_archived_filings": True, "date": DAY})["job"]
    repeated = reopened.jobs.run_one(again["id"])
    assert repeated["result"]["child_job_ids"] == [child]
    assert calls.count("/fund/disclose/instance_show_pdf_id.do") == 1


def test_missing_archive_is_explained_without_network_or_empty_publication(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("csrc_eid", {}, True)
    job = service.submit("csrc_eid", "fund_profiles", {"use_archived_filings": True, "date": DAY})["job"]
    result = service.jobs.run_one(job["id"])
    assert result["status"] == "skipped"
    assert "先同步基金公告" in result["result"]["reason"]
    assert service.store.rows("fund_profiles", source="csrc_eid") == []


def test_fund_manager_shadow_matches_archive_when_recent_announcement_is_pending(tmp_path):
    service = ResearchService(tmp_path)
    symbol = "100001.OF"
    service.store.publish("catalog", "csrc_eid", [{"symbol": symbol, "market": "CN", "asset_type": "fund"}])
    service.store.publish("fund_managers", "csrc_eid", [{
        "symbol": symbol, "source": "csrc_eid", "date": "2026-12-07", "manager_snapshot_date": "2026-12-07",
        "announcement_date": "2026-12-05", "begin_date": "2022-02-01", "verification_pending_date": "2026-12-07",
        "manager_name": "李甲", "name": "李甲", "temporal_status": "current", "record_id": "appointment",
    }])
    service.fund_managers.refresh()
    shadow = service.fund_managers.catalog_rows(service.store.manifest())
    assert shadow is not None and shadow[0]["manager_snapshot_date"] == "2026-12-07"
    assert shadow[0]["verification_pending_date"] == "2026-12-07"
    catalog, = service.catalog(market="CN", asset_type="fund", limit=5)["items"]
    assert catalog["manager"] == ""


def test_legacy_fund_directory_and_new_partitions_resolve_newest_profile_once(tmp_path, monkeypatch):
    from app.custom.pbcio import store

    published = store.ResearchStore(tmp_path)
    lead = {"symbol": "100001.OF", "date": "2026-10-08", "name": "旧档案"}
    other = {**lead, "symbol": "200001.OF", "name": "另一份额"}
    with monkeypatch.context() as legacy:
        legacy.setattr(store, "_FUND_REFERENCE_DATASETS", set())
        published.publish("fund_profiles", "csrc_eid", [lead, other])
    published.publish("fund_profiles", "csrc_eid", [{**lead, "date": DAY, "name": "新公告档案"}])
    reopened = store.ResearchStore(tmp_path)
    assert {row["symbol"]: row["name"] for row in reopened.rows("fund_profiles", source="csrc_eid")} == {
        "100001.OF": "新公告档案", "200001.OF": "另一份额",
    }
    assert reopened.rows("fund_profiles", source="csrc_eid", symbol="100001.OF")[0]["name"] == "新公告档案"


def test_product_job_cannot_retrieve_a_changed_archived_filing(tmp_path, monkeypatch):
    service = ResearchService(tmp_path)
    service.configure_source("csrc_eid", {}, True)
    original = summary("100001", "1")
    service.store.publish("fund_filings", "csrc_eid", [original])
    job = service.submit("csrc_eid", "fund_profiles", {"use_archived_filings": True, "date": DAY})["job"]
    child, = service.jobs.run_one(job["id"])["result"]["child_job_ids"]
    service.store.publish("fund_filings", "csrc_eid", [{**original, "title": "更正后的概要"}])

    def unexpected(*_args, **_kwargs):
        raise AssertionError("更正后的记录不应借旧任务请求外部资料")

    monkeypatch.setattr(pbcio, "create_provider", unexpected)
    result = service.jobs.run_one(child)
    assert result["error_category"] == "configuration_changed"
    assert service.store.rows("fund_profiles", source="csrc_eid") == []


def test_manager_change_without_recent_summary_uses_older_archived_baseline(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("csrc_eid", {}, True)
    change = {**summary("100001", "2"), "source_report_code": "FC100050"}
    service.store.publish("fund_filings", "csrc_eid", [change])
    first = service.submit("csrc_eid", "fund_managers", {"use_archived_filings": True, "date": DAY})["job"]
    pending = service.jobs.run_one(first["id"])
    assert pending["status"] == "partial"
    assert pending["result"]["metadata"]["manager_products_without_summary"] == 1

    date = "2026-06-30"
    baseline = {**summary("100001", "1"), "date": date, "announcement_date": date}
    service.store.publish("fund_filings", "csrc_eid", [baseline])
    second = service.submit("csrc_eid", "fund_managers", {"use_archived_filings": True, "date": DAY})["job"]
    dispatched = service.jobs.run_one(second["id"])
    child, = [service.jobs.get(key) for key in dispatched["result"]["child_job_ids"]]
    assert child["request"]["params"]["start_date"] == date
    assert child["request"]["params"]["archived_record_ids"] == [baseline["record_id"]]
    assert dispatched["result"]["metadata"]["manager_products_without_summary"] == 0
