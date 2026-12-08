"""Read extension-owned source metadata through the host settings endpoint."""
from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

from app.extensions import BACKEND_EXTENSION_API_VERSION, DataSourceCatalogContext

logger = logging.getLogger(__name__)
_NAME = re.compile(r'^[a-z0-9]+(?:[._-][a-z0-9]+)*$')
_FIELDS = {'name', 'display_name', 'description', 'usage_note', 'terms_url', 'datasets', 'dataset_labels', 'dataset_choices', 'enabled', 'configured', 'native_plugin',
           'config_fields', 'config', 'credential_storage', 'connection_test', 'health', 'coverage', 'issues', 'update_plans', 'routes'}


def list_managed_sources(registry, context: DataSourceCatalogContext) -> tuple[list[dict], list[dict]]:
    if registry is None:
        return [], []
    output, errors = [], []
    for registered in registry.data_source_catalogs():
        try:
            items, seen = [], set()
            for original in registered.implementation.list_sources(context):
                name = original.get('name')
                if not isinstance(name, str) or not _NAME.fullmatch(name) or name in seen:
                    raise ValueError('invalid or duplicate source name')
                seen.add(name)
                item = {key: value for key, value in original.items() if key in _FIELDS}
                if item.get('native_plugin') != name:
                    item.pop('native_plugin', None)
                if 'usage_note' in item and (not isinstance(item['usage_note'], str) or len(item['usage_note']) > 1000):
                    item.pop('usage_note')
                terms_url = item.get('terms_url')
                if terms_url is not None:
                    try:
                        parsed = urlsplit(terms_url) if isinstance(terms_url, str) and len(terms_url) <= 2048 else None
                        valid = parsed and parsed.scheme == 'https' and parsed.hostname and not (parsed.username or parsed.password)
                    except ValueError:
                        valid = False
                    if not valid:
                        item.pop('terms_url', None)
                fields = [dict(field) for field in item.get('config_fields', [])]
                config = dict(item.get('config') or {})
                private = {'api_key', 'api_secret', 'token', 'secret', 'secret_key', 'password', 'authorization'}
                for field in fields:
                    if field.get('secret'):
                        private.add(field['name'])
                        field['default'] = ''
                for key in private & config.keys():
                    if config[key] is not None and config[key] != '':
                        config[key] = '********'
                item.update(name=f'{registered.implementation_id}:{name}', source_name=name,
                            catalog_id=registered.implementation_id, extension_id=registered.extension_id,
                            config_fields=fields, config=config)
                items.append(item)
            output.extend(items)
        except Exception:
            logger.exception('Extension data source catalog failed: %s', registered.implementation_id)
            errors.append({'name': registered.implementation_id, 'errors': ['数据源信息读取失败，请查看运行日志']})
    return output, errors


def source_catalog_context(data_dir, repository=None) -> DataSourceCatalogContext:
    return DataSourceCatalogContext(BACKEND_EXTENSION_API_VERSION, data_dir, repository)
