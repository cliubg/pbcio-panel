from datetime import date

import pytest

from app.data_providers.pbcio.base import SourceError
from app.data_providers.pbcio.eastmoney import eastmoney_index_secid, normalize_eastmoney_index_kline


def test_maps_cn_hk_and_us_index_symbols():
    assert eastmoney_index_secid("000300.SH") == ("1.000300", "CN", "000300")
    assert eastmoney_index_secid("399006.SZ") == ("0.399006", "CN", "399006")
    assert eastmoney_index_secid("HSI.HK") == ("100.HSI", "HK", "HSI")
    assert eastmoney_index_secid("SPX.US") == ("100.SPX", "US", "SPX")


def test_normalizes_eastmoney_index_kline_rows():
    payload = {"rc": 0, "data": {"name": "沪深300", "klines": [
        "2026-12-04,3990.00,4000.00,4010.00,3980.00,100,200.5,1.2",
        "2026-12-07,4000.00,4010.00,4020.00,3990.00,110,220.5,1.1",
    ]}}
    rows = normalize_eastmoney_index_kline("000300.SH", payload, date(2026, 12, 1), date(2026, 12, 7))
    assert [row["date"] for row in rows] == ["2026-12-04", "2026-12-07"]
    assert rows[-1]["close"] == 4010.0 and rows[-1]["currency"] == "CNY"
    assert rows[-1]["price_basis"] == "price_index"


def test_rejects_out_of_range_or_invalid_rows():
    payload = {"rc": 0, "data": {"klines": ["2026-01-01,1,1,1,1,1,1,0"]}}
    with pytest.raises(SourceError):
        normalize_eastmoney_index_kline("SPX.US", payload, date(2026, 12, 1), date(2026, 12, 7))
