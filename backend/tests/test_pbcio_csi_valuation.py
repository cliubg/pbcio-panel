from datetime import date

import pytest

from app.data_providers.pbcio.base import SourceError
from app.data_providers.pbcio.csi import normalize_csi_index_valuation


def test_normalizes_csindex_pe_rows():
    payload = {"code": "200", "data": [
        {"tradeDate": "20261204", "indexCode": "000300", "indexNameCn": "沪深300", "peg": 13.2},
        {"tradeDate": "20261205", "indexCode": "000300", "indexNameCn": "沪深300", "peg": None},
        {"tradeDate": "20261207", "indexCode": "000300", "indexNameCn": "沪深300", "peg": 13.1},
    ]}
    rows = normalize_csi_index_valuation(payload, "000300.SH", date(2026, 12, 1), date(2026, 12, 7))
    assert [row["date"] for row in rows] == ["2026-12-04", "2026-12-07"]
    assert rows[-1]["pe"] == 13.1 and rows[-1]["source"] == "csi"


@pytest.mark.parametrize("payload", [
    {"code": "500"},
    {"code": "200", "data": [{"tradeDate": "20261207", "peg": None}]},
])
def test_rejects_invalid_valuation_payload(payload):
    with pytest.raises(SourceError):
        normalize_csi_index_valuation(payload, "000300.SH", date(2026, 12, 1), date(2026, 12, 7))
