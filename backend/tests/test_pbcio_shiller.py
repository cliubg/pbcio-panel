from datetime import date

import pytest

from app.data_providers.pbcio.base import SourceError
from app.data_providers.pbcio.shiller import parse_shiller_valuation

CSV = """Date,SP500,Dividend,Earnings,Consumer Price Index,Long Interest Rate,Real Price,Real Dividend,Real Earnings,PE10
2026-10-01,6800,80,250,330,4.2,4000,40,150,35
2026-11-01,6900,81,255,331,4.1,4050,41,152,36
"""


def test_computes_monthly_pe_and_keeps_long_rate():
    rows = parse_shiller_valuation(CSV, "SPX.US", date(2026, 1, 1), date(2026, 12, 31))
    assert len(rows) == 2
    assert round(rows[-1]["pe"], 4) == round(6900 / 255, 4)
    assert rows[-1]["long_rate"] == 4.1
    assert rows[-1]["frequency"] == "monthly"


def test_rejects_missing_columns():
    with pytest.raises(SourceError):
        parse_shiller_valuation("Date,SP500\n2026-01-01,1\n", "SPX.US", date(2026, 1, 1), date(2026, 12, 31))
