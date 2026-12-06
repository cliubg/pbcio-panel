from datetime import date

import httpx
import pytest

from app.data_providers.pbcio.base import SourceError
from app.data_providers.pbcio.macro import FederalReserveH10Provider, FredProvider


def _transport(cny_for_7jan='6.7150'):
    fred = [
        {'date': '2026-01-05', 'value': '6.7100'},
        {'date': '2026-01-06', 'value': '6.7200'},
        {'date': '2026-01-07', 'value': '6.7150'},
    ]
    h10 = [('5', '6.7100'), ('6', '6.7200'), ('7', cny_for_7jan), ('8', 'ND'), ('9', '6.7300')]
    rows = ''.join(f'<tr><th>{day}-JAN-26</th><td>{value}</td></tr>' for day, value in h10)
    page = ('<div>Release Date: Monday, January 12, 2026</div>'
            '<h5>Historical Rates for the Chinese Renminbi</h5>'
            '<span>(Rates in Chinese yuan per U.S. dollar)</span><table>' + rows + '</table>')

    def handle(request):
        if request.url.host == 'api.stlouisfed.org':
            assert request.url.params.get('series_id') == 'DEXCHUS'
            assert date.fromisoformat(request.url.params['observation_start']) < date(2026, 1, 6)
            return httpx.Response(200, json={'observations': fred})
        assert request.url.host == 'www.federalreserve.gov'
        assert not request.url.query
        return httpx.Response(200, text=page)

    return httpx.MockTransport(handle)


def test_same_h10_series_supplies_only_confirmed_missing_dates():
    with httpx.Client(transport=_transport()) as client:
        provider = FredProvider({'api_key': 'test', 'official_h10_gap_fill': True, 'min_interval': 0}, client=client)
        result = provider.fetch('series', {'symbol': 'DEXCHUS', 'start_date': '2026-01-06', 'end_date': '2026-01-09'})
    assert [row['date'] for row in result.rows] == ['2026-01-06', '2026-01-07', '2026-01-09']
    assert result.rows[0]['source_url'].startswith('https://fred.stlouisfed.org/')
    assert result.rows[-1]['source_url'].startswith('https://www.federalreserve.gov/')
    assert result.rows[-1]['source_release_date'] == '2026-01-12'
    assert result.rows[-1]['board_series_id'] == 'RXI_N.B.CH'
    assert result.rows[-1]['unit'] == 'CNY/USD'


def test_h10_conflict_never_overwrites_a_fred_observation():
    with httpx.Client(transport=_transport(cny_for_7jan='6.8050')) as client:
        provider = FredProvider({'api_key': 'test', 'official_h10_gap_fill': True, 'min_interval': 0}, client=client)
        with pytest.raises(SourceError, match='重叠日期'):
            provider.fetch('series', {'symbol': 'DEXCHUS', 'start_date': '2026-01-06', 'end_date': '2026-01-09'})


def test_board_series_uses_the_original_h10_without_fred_credentials():
    with httpx.Client(transport=_transport()) as client:
        result = FederalReserveH10Provider(client=client).fetch('series', {
            'symbol': 'DEXCHUS', 'start_date': '2026-01-07', 'end_date': '2026-01-09',
        })
    assert [row['date'] for row in result.rows] == ['2026-01-07', '2026-01-09']
    assert all(row['board_series_id'] == 'RXI_N.B.CH' and row['unit'] == 'CNY/USD' for row in result.rows)
