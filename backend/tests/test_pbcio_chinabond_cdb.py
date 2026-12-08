import httpx
import pytest

from app.data_providers.pbcio import create_provider
from app.data_providers.pbcio.base import SourceError

CDB = "CHINABOND_CDB.CN"
CURVE_ID = "8a8b2ca037a7ca910137bfaa94fa5057"
HEADER = ("日期", "标准期限说明", "标准期限(年)", "收益率(%)")


def listing(*years):
    links = "".join(
        f'<a href="/cbweb-mn/yc/downYearBzqx?year={year}&amp;zblx=txy&amp;ycDefId={CURVE_ID}&amp;wrjxCBFlag=0">标准期限</a>'
        for year in years
    )
    return "<h4>中债国开债收益率曲线(到期)</h4>" + links


def test_cdb_uses_only_advertised_annual_files_and_reports_missing_years(monkeypatch):
    from app.data_providers.pbcio import chinabond_cdb

    dates = []
    request_paths = []

    def handle(request):
        request_paths.append(request.url.path)
        assert request.url.params["ycDefId"] == CURVE_ID
        assert request.url.params["zblx"] == "txy"
        if request.url.path.endswith("downYearBzqxList"):
            return httpx.Response(200, text=listing(2026))
        dates.append(request.url.params["year"])
        return httpx.Response(200, content=b"announced-workbook")

    monkeypatch.setattr(chinabond_cdb, "_workbook_rows", lambda body: [
        HEADER, ("2026/01/04", "0d", "0", "1.08"), ("2026/01/04", "3y", "3", "1.42"),
        ("2026/01/05", "3y", "3", "1.43"),
    ])
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = create_provider("chinabond", {"min_interval": 0}, client=client)
        result = provider.fetch("yield_curve", {
            "symbol": CDB, "start_date": "2025-12-25", "end_date": "2026-01-04",
        })

    assert dates == ["2026"]
    assert request_paths == ["/cbweb-mn/yc/downYearBzqxList", "/cbweb-mn/yc/downYearBzqx"]
    assert result.metadata["partial"] is True
    assert result.metadata["unavailable_years"] == [2025]
    assert result.metadata["observed_start"] == result.metadata["observed_end"] == "2026-01-04"
    assert [row["term_years"] for row in result.rows] == [0, 3]
    assert [row["value"] for row in result.rows] == pytest.approx([.0108, .0142])
    assert all(row["symbol"] == CDB and row["curve_provider"] == "ChinaBond" and row["yield_type"] == "ytm"
               and row["source"] == "chinabond" and row["unit"] == "ratio" for row in result.rows)
    assert result.rows[0]["tenor"] == "0d"
    assert result.rows[-1]["record_id"] == CDB + "|2026-01-04|3"


def test_cdb_does_not_guess_an_unadvertised_older_year():
    calls = []

    def handle(request):
        calls.append(request.url.path)
        return httpx.Response(200, text=listing(2026))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = create_provider("chinabond", {"min_interval": 0}, client=client)
        with pytest.raises(SourceError) as error:
            provider.fetch("yield_curve", {"symbol": CDB, "date": "2025-12-02"})

    assert error.value.category == "history_unavailable"
    assert error.value.details["unavailable_years"] == [2025]
    assert calls == ["/cbweb-mn/yc/downYearBzqxList"]


def test_cdb_rejects_nonmatching_source_table_or_duplicate_points():
    from app.data_providers.pbcio.chinabond_cdb import _annual_rows

    with pytest.raises(SourceError, match="年度"):
        _annual_rows([HEADER, ("2025/12/31", "3y", "3", "1.42")], 2026)
    with pytest.raises(SourceError, match="重复"):
        _annual_rows([HEADER, ("2026/01/04", "3y", "3", "1.42"),
                      ("2026/01/04", "3y", "3", "1.45")], 2026)
