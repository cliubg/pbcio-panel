import pytest

from app.custom.pbcio.routing import apply, preview, rollback
from app.custom.pbcio.service import ResearchService
from app.custom.pbcio.store import read_json


def configured(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source('yahoo', {}, True)
    service.configure_source('sina', {}, True)
    service.store.publish('catalog', 'nasdaq', [{'symbol': 'AAPL.US', 'market': 'US', 'asset_type': 'stock'}])
    service.store.publish('daily', 'yahoo', [{'symbol': 'AAPL.US', 'date': '2026-01-02', 'close': 100, 'currency': 'USD', 'price_basis': 'split_adjusted'}])
    service.store.publish('daily', 'sina', [{'symbol': 'AAPL.US', 'date': '2026-01-02', 'close': 120, 'currency': 'USD', 'price_basis': 'raw'}])
    service.set_routes({'daily:US': 'yahoo'})
    return service


def test_preview_is_read_only_and_apply_requires_review_of_changed_price_basis(tmp_path):
    service = configured(tmp_path)
    request = {'dataset': 'daily', 'symbol': 'AAPL.US', 'source': 'sina'}
    proposal = preview(service, **request)
    assert proposal['can_apply'] and proposal['requires_acknowledgement']
    assert service.config()['routes']['daily:US'] == 'yahoo'
    assert 'daily:AAPL.US' not in service.config()['routes']
    with pytest.raises(ValueError, match='确认'):
        apply(service, **request, preview_token=proposal['preview_token'])
    saved = apply(service, **request, preview_token=proposal['preview_token'], acknowledge_changes=True)
    assert service.observations('daily', 'AAPL.US')['source'] == 'sina'
    assert saved['created_schedule']['request']['source'] == 'sina'
    assert saved['created_schedule']['enabled']
    events = read_json(service.store.root / 'route_events.json', [])
    assert events[-1]['status'] == 'applied'
    rollback(service, saved['event']['id'])
    assert service.config()['routes']['daily:US'] == 'yahoo'
    assert 'daily:AAPL.US' not in service.config()['routes']
    assert not service.config()['schedules'][-1]['enabled']


def test_preview_blocks_unavailable_history_and_changed_configuration(tmp_path):
    service = configured(tmp_path)
    missing = preview(service, dataset='daily', symbol='MISSING.US', source='sina')
    assert not missing['can_apply']
    proposal = preview(service, dataset='daily', symbol='AAPL.US', source='sina')
    service.set_routes({'daily:US': 'sina'})
    with pytest.raises(ValueError, match='重新预览'):
        apply(service, dataset='daily', symbol='AAPL.US', source='sina', preview_token=proposal['preview_token'], acknowledge_changes=True)


def test_existing_follow_routes_plan_prevents_duplicate_schedule(tmp_path):
    service = configured(tmp_path)
    service.set_schedules([{'id': 'all-us', 'enabled': True, 'interval_minutes': 1440, 'request': {'source': 'yahoo', 'dataset': 'daily', 'params': {'all_symbols': True, 'follow_routes': True, 'market': 'US', 'asset_type': 'stock'}}}])
    request = {'dataset': 'daily', 'symbol': 'AAPL.US', 'source': 'sina'}
    proposal = preview(service, **request)
    apply(service, **request, preview_token=proposal['preview_token'], acknowledge_changes=True)
    assert len(service.config()['schedules']) == 1


def test_rollback_refuses_to_overwrite_a_subsequent_choice(tmp_path):
    service = configured(tmp_path)
    request = {'dataset': 'daily', 'symbol': 'AAPL.US', 'source': 'sina'}
    proposal = preview(service, **request)
    saved = apply(service, **request, preview_token=proposal['preview_token'], acknowledge_changes=True, update_schedule=False)
    service.set_routes({'daily:US': 'yahoo', 'daily:AAPL.US': 'yahoo'})
    with pytest.raises(ValueError, match='再次变更'):
        rollback(service, saved['event']['id'])


def test_stopping_a_source_holds_existing_quotes_and_stops_only_its_updates(tmp_path):
    service = configured(tmp_path)
    service.configure_source('sina', {'timeout': 7, 'api_key': 'fixture-source-key'}, True)
    request = {'dataset': 'daily', 'symbol': 'AAPL.US', 'source': 'sina'}
    selection = preview(service, **request)
    assert selection['can_apply']
    apply(service, **request, preview_token=selection['preview_token'], acknowledge_changes=True)
    job = service.submit('sina', 'daily', {'symbol': 'AAPL.US'})['job']
    original = service.config()['sources']['sina']
    plan = service.config()['schedules'][0]
    service.set_schedules([plan, {
        'id': 'other-source', 'enabled': True, 'interval_minutes': 1440,
        'request': {'source': 'yahoo', 'dataset': 'daily', 'params': {'symbol': 'AAPL.US'}},
    }])
    assert service.configure_source('sina', {}, False)['enabled'] is False
    saved = service.config()
    assert saved['sources']['sina']['credential_refs'] == original['credential_refs']
    assert saved['sources']['sina']['config'] == original['config']
    assert [item['enabled'] for item in saved['schedules']] == [False, True]
    assert service.observations('daily', 'AAPL.US')['rows'][-1]['close'] == 120
    assert not preview(service, **request)['can_apply']
    result = service.jobs.run_one(job['id'])
    assert result['status'] == 'skipped' and result['result']['rows_received'] == 0
    assert '停用' in result['result']['reason']
    stale = service.set_schedules([plan, saved['schedules'][1]])
    assert [item['enabled'] for item in stale['schedules']] == [False, True]
    assert not service.configure_source('sina', {'timeout': 8}, None)['enabled']
    assert service.configure_source('sina', {}, True)['enabled']
    assert [item['enabled'] for item in service.config()['schedules']] == [False, True]
