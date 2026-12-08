import httpx
import pytest

from app.data_providers.pbcio import create_provider
from app.data_providers.pbcio.base import SourceError


def history_table(rows):
    header = "<tr><th>曲线名称</th><th>日期</th><th>3月</th><th>3年</th><th>30年</th></tr>"
    contents = "".join("<tr>" + "".join(f"<td>{value}</td>" for value in row) + "</tr>" for row in rows)
    return "<table>" + header + contents + "</table>"


def test_chinabond_windows_use_the_official_history_form_with_actual_date_and_maturity_keys():
    called = []

    def handle(request):
        assert request.method == "GET"
        assert request.url.path.endswith("/pbc/historyQuery")
        fields = dict(request.url.params)
        called.append((fields.pop("startDate"), fields.pop("endDate")))
        assert fields == {"gjqx": "0", "qxId": "ycqx", "locale": "cn_ZH"}
        first, last = called[-1]
        return httpx.Response(200, text=history_table([
            ["中债中短期票据收益率曲线(AAA)", last, "1.32", "1.62", ""],
            ["中债国债收益率曲线", last, "1.10", "1.20", "1.65"],
            ["中债中短期票据收益率曲线(AAA)", first, "1.30", "1.60", ""],
        ]))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        provider = create_provider("chinabond", {"min_interval": 0}, client=client)
        result = provider.fetch("yield_curve", {
            "symbol": "MTN_AAA.CN", "start_date": "2025-12-01", "end_date": "2026-12-08",
        })

    assert called == [("2025-12-01", "2026-12-01"), ("2026-12-02", "2026-12-08")]
    assert [row["date"] for row in result.rows] == [
        "2025-12-01", "2025-12-01", "2026-12-01", "2026-12-01",
        "2026-12-02", "2026-12-02", "2026-12-08", "2026-12-08",
    ]
    assert {row["term_years"] for row in result.rows} == {.25, 3}
    assert len({row["record_id"] for row in result.rows}) == 8
    assert all(row["currency"] == "CNY" and row["unit"] == "ratio"
               and row["curve_provider"] == "ChinaBond" and row["symbol"] == "MTN_AAA.CN"
               for row in result.rows)
    assert result.rows[0]["value"] == pytest.approx(.013)
    assert result.metadata["observed_start"] == "2025-12-01"
    assert result.metadata["observed_end"] == "2026-12-08"
    assert result.metadata["observed_days"] == 4


@pytest.mark.parametrize(("rows", "error"), [
    ([["中债国债收益率曲线", "2026-11-30", "1.1", "1.2", "1.3"]], "date_mismatch"),
    ([["中债国债收益率曲线", "2026-12-02", "1.1", "1.2", "1.3"],
      ["中债国债收益率曲线", "2026-12-02", "1.1", "1.5", "1.3"]], "invalid_data"),
    ([["中债国债收益率曲线", "2026-12-02", "1.1", "NaN", "1.3"]], "invalid_data"),
])
def test_chinabond_history_refuses_repeated_or_unverifiable_observation_rows(rows, error):
    with httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, text=history_table(rows)),
    )) as client:
        provider = create_provider("chinabond", {}, client=client)
        with pytest.raises(SourceError) as exc:
            provider.fetch("yield_curve", {"start_date": "2026-12-01", "end_date": "2026-12-04"})
    assert exc.value.category == error


def test_chinabond_no_published_observations_is_reported_without_inventing_a_business_day():
    with httpx.Client(transport=httpx.MockTransport(
        lambda _: httpx.Response(200, text=history_table([])),
    )) as client:
        provider = create_provider("chinabond", {}, client=client)
        result = provider.fetch("yield_curve", {"start_date": "2026-12-05", "end_date": "2026-12-06"})
    assert result.rows == []
    assert result.metadata["observed_days"] == 0
    assert result.metadata["observed_start"] is None
