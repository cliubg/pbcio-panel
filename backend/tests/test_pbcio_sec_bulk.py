import json
from pathlib import Path
from zipfile import ZipFile

import httpx
import pytest

from app.custom.pbcio.service import ResearchService
from app.data_providers import pbcio

CIK = "0000320193"
ACCESSION = "0000320193-26-000001"


def _never_online(_request):
    pytest.fail("在本地 SEC 归档模式下不应请求网络")


def _sec(folder: Path):
    return pbcio.create_provider("sec", {"bulk_archive_dir": str(folder)},
                                 client=httpx.Client(transport=httpx.MockTransport(_never_online)))


def _write_member(folder: Path, zip_name: str, member: str, value: dict):
    with ZipFile(folder / zip_name, "w") as bundle:
        bundle.writestr(member, json.dumps(value))


def _write_archive(folder: Path):
    accession = {"start": "2025-09-28", "end": "2026-01-03", "filed": "2026-01-30",
                 "accn": ACCESSION, "form": "10-Q", "fy": 2026, "fp": "Q1"}
    facts = {"us-gaap": {
        "Revenues": {"units": {"USD": [{**accession, "val": 1200}]}},
        "Assets": {"units": {"USD": [{**{k: v for k, v in accession.items() if k != "start"}, "val": 5200}]}},
        "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [{**accession, "val": 415}]}},
    }}
    profile = {"cik": "320193", "name": "Test Technologies", "tickers": ["AAPL"], "exchanges": ["Nasdaq"],
               "filings": {"recent": {"form": ["10-Q"], "accessionNumber": [ACCESSION],
                                      "filingDate": ["2026-01-30"], "reportDate": ["2026-01-03"],
                                      "primaryDocument": ["test-20260103.htm"]}, "files": []}}
    _write_member(folder, "submissions.zip", f"CIK{CIK}.json", profile)
    _write_member(folder, "companyfacts.zip", f"CIK{CIK}.json",
                  {"cik": 320193, "entityName": "Test Technologies", "facts": facts})
    (folder / "company_tickers_exchange.json").write_text(json.dumps({
        "fields": ["cik", "name", "ticker", "exchange"],
        "data": [[320193, "Test Technologies", "AAPL", "Nasdaq"]],
    }), encoding="utf-8")


def test_bulk_sec_reuses_original_facts_and_exact_fifty_three_week_period(tmp_path):
    _write_archive(tmp_path)
    provider = _sec(tmp_path)
    result = provider.fetch("financials", {"symbol": "AAPL.US"})

    assert {row["table"] for row in result.rows} == {"income", "balance_sheet", "cash_flow"}
    assert {(row["period_end"], row["filing_date"], row["accession"]) for row in result.rows} == {
        ("2026-01-03", "2026-01-30", ACCESSION),
    }
    assert {row["period_start"] for row in result.rows} == {None, "2025-09-28"}
    assert next(row for row in result.rows if row["table"] == "income")["revenue"] == 1200
    assert result.metadata["structured_through"] == "2026-01-03"
    assert result.metadata["source_transport"] == "sec_local_bulk"
    assert result.metadata["archive_latest_filing_date"] == "2026-01-30"
    assert result.metadata["archive_latest_filing_form"] == "10-Q"
    filing, = provider.fetch("filings", {"symbol": "AAPL.US"}).rows
    assert filing["source_url"].endswith("test-20260103.htm")


def test_bulk_source_skips_against_loaded_window_without_claiming_online_recency(tmp_path, monkeypatch):
    folder = tmp_path / "archives"
    folder.mkdir()
    _write_archive(folder)
    service = ResearchService(tmp_path / "data")
    create = pbcio.create_provider
    monkeypatch.setattr(pbcio, "create_provider", lambda name, config: create(
        name, config, client=httpx.Client(transport=httpx.MockTransport(_never_online)),
    ))
    service.configure_source("sec", {"bulk_archive_dir": str(folder)}, True)
    job = service.submit("sec", "financials", {
        "symbol": "AAPL.US", "filed_since": "2026-04-01", "as_of": "2026-04-03",
    })["job"]
    observed = service.jobs.run_one(job["id"])
    assert observed["status"] == "skipped"
    assert observed["result"]["metadata"]["archive_latest_filing_date"] == "2026-01-30"
    assert "本机 SEC 归档" in observed["result"]["reason"]
    assert not service.store.rows("financials")


def test_missing_bulk_file_is_reported_before_any_online_fallback(tmp_path):
    _write_archive(tmp_path)
    (tmp_path / "companyfacts.zip").unlink()
    with pytest.raises(pbcio.SourceError, match="companyfacts.zip"):
        _sec(tmp_path).fetch("company_profiles", {"symbol": "AAPL.US"})


def test_archive_with_different_accession_keeps_the_valid_rows_and_reports_gap(tmp_path):
    _write_archive(tmp_path)
    member = f"CIK{CIK}.json"
    with ZipFile(tmp_path / "companyfacts.zip") as archive:
        value = json.loads(archive.read(member))
    value["facts"]["us-gaap"]["Assets"]["units"]["USD"][0]["accn"] = "0000320193-26-000002"
    _write_member(tmp_path, "companyfacts.zip", member, value)

    result = _sec(tmp_path).fetch("financials", {"symbol": "AAPL.US"})

    assert {row["table"] for row in result.rows} == {"income", "cash_flow"}
    assert result.metadata["archive_unmatched_financial_rows"] == 1
    assert result.metadata["structured_through"] is None
    assert result.metadata["partial"] is True


def test_archive_replaced_during_read_is_rejected_before_publication(tmp_path, monkeypatch):
    from app.data_providers.pbcio.sec_bulk import SecBulkArchive

    _write_archive(tmp_path)
    original = SecBulkArchive.document

    def replace_after_read(self, path):
        result = original(self, path)
        if path.startswith("api/xbrl/companyfacts/"):
            archive = tmp_path / "companyfacts.zip"
            next_archive = tmp_path / "new.zip"
            next_archive.write_bytes(archive.read_bytes())
            next_archive.replace(archive)
        return result

    monkeypatch.setattr(SecBulkArchive, "document", replace_after_read)
    with pytest.raises(pbcio.SourceError, match="归档已替换") as error:
        _sec(tmp_path).fetch("financials", {"symbol": "AAPL.US"})
    assert error.value.category == "configuration_changed"
