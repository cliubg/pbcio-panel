from datetime import date
from types import SimpleNamespace

import polars as pl
import pytest

from app.custom.pbcio import EXTENSION_ID, setup
from app.custom.pbcio.standard_tables import ResearchRelationCollector
from app.custom.pbcio.store import ResearchStore
from app.extensions import BACKEND_EXTENSION_API_VERSION, BackendExtensionRegistrar
from app.extensions.registry import BackendExtensionRegistry
from app.services.ext_data import ExtConfig, ExtConfigStore, ExtField, PullConfig
from app.services.ext_pull import fetch_and_ingest


@pytest.mark.asyncio
async def test_curve_shadow_through_native_collector_keeps_terms_and_snapshot(tmp_path):
    day = date(2026, 1, 12)
    store = ResearchStore(tmp_path)
    data = [{'symbol': 'CGB.CN', 'date': day.isoformat(), 'term_years': term,
             'unit': 'ratio', 'currency': 'CNY', 'value': rate, 'curve_provider': 'Example'}
            for term, rate in ((1, .021), (10, .023))]
    store.publish('yield_curve', 'example', data)
    collector = ResearchRelationCollector('yield_curve')
    registry = BackendExtensionRegistry()
    registrar = BackendExtensionRegistrar(EXTENSION_ID, api_version=BACKEND_EXTENSION_API_VERSION)
    setup(registrar)
    registry.register(registrar)
    registry.freeze()
    state = SimpleNamespace(extension_registry=registry, repo=None)
    config = ExtConfig('curve_shadow', '曲线影子表', 'timeseries',
                       fields=[ExtField.from_dict(field) for field in collector.default_fields],
                       pull=PullConfig(url='', collector='pbcio.standard.yield_curve',
                                       collector_params={'source': 'example', 'symbol': 'CGB.CN'}))
    with pytest.raises(ValueError, match='专用关系表'):
        await fetch_and_ingest(config, tmp_path, target_date=day, app_state=state)
    config.primary_key = collector.required_primary_key
    ExtConfigStore(tmp_path).create(config)
    stored_config = ExtConfigStore(tmp_path).get(config.id)
    path = tmp_path / 'ext_data' / config.id / 'timeseries' / f'date={day}' / 'part.parquet'
    result = await fetch_and_ingest(stored_config, tmp_path, target_date=day, app_state=state)
    assert result.status == 'success'
    saved = pl.read_parquet(path).sort('term_years')
    assert saved['term_years'].to_list() == [1.0, 10.0]
    assert saved['value'].to_list() == [.021, .023]
    assert saved['unit'].to_list() == ['ratio', 'ratio']
    assert saved['archive_generation'].to_list() == [1, 1]
    assert saved['archive_row_hash'].n_unique() == 2
    missing = await fetch_and_ingest(stored_config, tmp_path, target_date=date(2026, 1, 13), app_state=state)
    assert missing.status == 'skipped'
    assert saved.equals(pl.read_parquet(path).sort('term_years'))
