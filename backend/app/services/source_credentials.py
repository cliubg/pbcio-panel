"""Source connection references into TSP's existing native credential store."""
from __future__ import annotations

import uuid
from pathlib import Path

from app import secrets_store

_SECRET_FIELDS = {'token', 'api_key', 'api_secret', 'secret_key', 'password', 'secret', 'authorization'}


class MissingSourceCredentialError(ValueError):
    pass


def secret_fields(spec: dict) -> set[str]:
    return _SECRET_FIELDS | {field['name'] for field in spec.get('config_fields', []) if field.get('secret')}


def prepare_credentials(spec: dict, saved: dict, changes: dict) -> tuple[dict, dict]:
    """Stage immutable keys so a failed config write leaves its old refs valid."""
    config = {**saved.get('config', {}), **{key: value for key, value in changes.items() if value != '********'}}
    refs = dict(saved.get('credential_refs') or {})
    additions = {}
    for field in sorted(secret_fields(spec)):
        if field not in config:
            continue
        value = config.pop(field)
        if value == '********':
            continue
        if value is None or value == '':
            refs.pop(field, None)
            continue
        if not isinstance(value, str):
            raise ValueError('来源凭据字段必须为文本')
        ref = f"source_{spec['name']}_{field}_{uuid.uuid4().hex}"
        refs[field] = ref
        additions[ref] = value
    return {**saved, 'config': config, 'credential_refs': refs}, additions


def resolve_credentials(spec: dict, saved: dict, data_dir: Path) -> dict:
    config = dict(saved.get('config') or {})
    native = spec.get('native_plugin')
    if native:
        config['api_key'] = secrets_store.get_env_backed_secret(
            f'{native}_api_key', spec['native_key_env'], data_dir=data_dir,
        )
        return config
    refs = saved.get('credential_refs') or {}
    if not refs:
        return config
    stored = secrets_store.load(data_dir=data_dir)
    for field in secret_fields(spec):
        if field not in refs:
            continue
        value = stored.get(refs[field])
        if not isinstance(value, str) or not value:
            raise MissingSourceCredentialError('来源本机凭据引用缺失，请重新保存对应凭据')
        config[field] = value
    return config


def credential_view(spec: dict, saved: dict, stored: dict) -> tuple[dict, dict[str, str]]:
    """Return redacted configuration and storage states, without resolving Keychain."""
    config = dict(saved.get('config') or {})
    refs = saved.get('credential_refs') or {}
    declared = {field['name'] for field in spec.get('config_fields', []) if field.get('secret')}
    states = {}
    for field in sorted(secret_fields(spec)):
        if field not in declared and field not in config and field not in refs:
            continue
        if field in refs:
            value = stored.get(refs[field])
            states[field] = 'tsp' if isinstance(value, str) and value else 'missing'
            config[field] = '********' if states[field] == 'tsp' else ''
        elif config.get(field):
            states[field] = 'legacy_config'
            config[field] = '********'
        elif config.get(field + '_env'):
            states[field] = 'environment'
        elif config.get(field + '_keychain_service') and config.get(field + '_keychain_account'):
            states[field] = 'keychain'
        else:
            states[field] = 'unset'
    return config, states
