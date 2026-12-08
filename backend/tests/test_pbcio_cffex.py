from datetime import date

import httpx
import pytest

from app.custom.pbcio.routing import apply, preview
from app.custom.pbcio.service import ResearchService
from app.data_providers.pbcio import SourceError, create_provider, probe_request


def _row(code, day, close, settlement):
    return (f"<dailydata><instrumentid>{code}</instrumentid><tradingday>{day}</tradingday>"
            f"<closeprice>{close}</closeprice><settlementprice>{settlement}</settlementprice></dailydata>")


def _xml(*rows):
    return httpx.Response(200, headers={"Content-Type": "application/xml"},
                          text="<dailydatas>" + "".join(rows) + "</dailydatas>")


def test_cffex_uses_one_file_for_actual_stock_index_contracts():
    captured = []

    def reply(request):
        captured.append(request)
        return _xml(_row("IF2603", "20260302", 4010.2, 4009.6),
                    _row("IH2603", "20260302", 2799.2, 2798.4),
                    _row("IC2603", "20260302", 6340.4, 6328.6),
                    _row("IM2603", "20260302", 5988, 5987.8),
                    _row("IF2606", "20260302", 3992, 3992.8),
                    _row("IO2603-C-4000", "20260302", 32, 31))

    provider = create_provider('cffex', {'retries': 0, 'min_interval': 0},
                               client=httpx.Client(transport=httpx.MockTransport(reply)))
    result = provider.fetch('futures_daily', {
        'date': '2026-03-02', 'symbols': ['IF2603.CFX', 'IH2603.CFX', 'IC2603.CFX', 'IM2603.CFX'],
    })
    assert len(captured) == 1
    assert captured[0].url.path == '/sj/hqsj/rtj/202603/02/index.xml'
    assert 'authorization' not in captured[0].headers
    rows = {row['symbol']: row for row in result.rows}
    assert set(rows) == {'IF2603.CFX', 'IH2603.CFX', 'IC2603.CFX', 'IM2603.CFX'}
    assert rows['IF2603.CFX']['close'] == 4010.2
    assert rows['IF2603.CFX']['settle'] == 4009.6
    assert rows['IF2603.CFX']['date'] == '2026-03-02'
    assert rows['IF2603.CFX']['price_basis'] == 'raw'


def test_cffex_pending_day_keeps_successful_observations_without_completing_watermark(monkeypatch):
    monkeypatch.setattr('app.data_providers.pbcio.cffex.cn_today', lambda: date(2026, 3, 3))

    def reply(request):
        if request.url.path.endswith('/03/index.xml'):
            return httpx.Response(200, headers={'Content-Type': 'text/html'}, text='<html></html>')
        return _xml(_row('IF2603', '20260302', 4010.2, 4009.6))

    provider = create_provider('cffex', {'retries': 0, 'min_interval': 0},
                               client=httpx.Client(transport=httpx.MockTransport(reply)))
    result = provider.fetch('futures_daily', {
        'symbol': 'IF2603.CFX', 'start_date': '2026-03-02', 'end_date': '2026-03-03',
    })
    assert [row['date'] for row in result.rows] == ['2026-03-02']
    assert result.metadata['partial'] is True
    assert result.metadata['failed_dates'][0]['date'] == '2026-03-03'
    with pytest.raises(SourceError) as err:
        provider.fetch('futures_daily', {'date': '2026-03-03', 'symbol': 'IF2603.CFX'})
    assert err.value.category == 'not_published'


def test_cffex_rejects_wrong_observation_date_and_duplicate_contracts():
    payloads = [
        _xml(_row('IF2603', '20260301', 4010.2, 4009.6)),
        _xml(_row('IF2603', '20260302', 4010.2, 4009.6), _row('IF2603', '20260302', 4010.2, 4009.6)),
    ]
    provider = create_provider('cffex', {'retries': 0, 'min_interval': 0},
                               client=httpx.Client(transport=httpx.MockTransport(lambda request: payloads.pop(0))))
    for expected in ('date_contract', 'identity'):
        with pytest.raises(SourceError) as err:
            provider.fetch('futures_daily', {'date': '2026-03-02'})
        assert err.value.category == expected


def test_cffex_source_defaults_to_disabled_in_the_shared_catalog(tmp_path):
    service = ResearchService(tmp_path)
    source = next(item for item in service.sources()['sources'] if item['name'] == 'cffex')
    assert source['enabled'] is False
    assert source['datasets'] == ['futures_daily']
    assert probe_request('cffex')['dataset'] == 'futures_daily'


def test_cffex_uses_original_connection_sync_routing_and_disable_controls(tmp_path, monkeypatch):
    monkeypatch.setattr('app.data_providers.pbcio.cffex.cn_today', lambda: date(2026, 3, 2))
    requests = []

    def reply(request):
        requests.append(request)
        return _xml(_row('IF2603', '20260302', 4010.2, 4009.6))

    def connection(name, config):
        return create_provider(name, {**config, 'min_interval': 0},
                               client=httpx.Client(transport=httpx.MockTransport(reply)))

    monkeypatch.setattr('app.data_providers.pbcio.create_provider', connection)
    service = ResearchService(tmp_path)
    service.configure_source('cffex', {}, enabled=True)
    receipt = service.test_source_connection('cffex')
    assert receipt['status'] == 'succeeded' and receipt['published'] is False
    assert service.store.rows('futures_daily') == []

    symbol = 'IF2603.CFX'
    day = '2026-03-02'
    service.store.publish('futures_daily', 'fuyao', [
        {'symbol': symbol, 'date': day, 'price_basis': 'raw', 'currency': 'CNY', 'close': 4010.2},
    ])
    service.set_routes({'futures_daily:' + symbol: 'fuyao'})
    request = {'source': 'cffex', 'dataset': 'futures_daily', 'params': {'symbol': symbol, 'date': day}}
    assert service.collect(request)['rows_received'] == 1
    route = {'dataset': 'futures_daily', 'source': 'cffex', 'symbol': symbol}
    confirmation = preview(service, **route)
    assert confirmation['can_apply'] is True
    change = apply(service, preview_token=confirmation['preview_token'], acknowledge_changes=True, **route)
    assert change['created_schedule']['request']['source'] == 'cffex'
    rows = service.observations('futures_daily', symbol)['rows']
    assert len(rows) == 1 and rows[0]['source'] == 'cffex' and rows[0]['settle'] == 4009.6

    service.configure_source('cffex', {}, enabled=False)
    assert service.collect(request)['skipped'] is True
    assert len(requests) == 2
    assert service.observations('futures_daily', symbol)['rows'] == rows
    stored_plan = service.config()['schedules'][0]
    assert stored_plan['enabled'] is False and stored_plan['paused_with_source'] is True
