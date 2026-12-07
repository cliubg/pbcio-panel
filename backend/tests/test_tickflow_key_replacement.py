from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import secrets_store
from app.api.settings import router
from app.config import settings
from app.tickflow import policy
from app.tickflow.capabilities import Cap, CapabilitySet


@pytest.fixture
def configured_tickflow(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    original = {
        "tickflow_api_key": "working-example-key",
        "tickflow_base_url": "https://example.test",
        "ai_api_key": "unrelated-example-key",
    }
    secrets_store.save(original)
    active = CapabilitySet()
    active.grant(Cap.KLINE_DAILY_BY_SYMBOL)
    active.grant(Cap.ADJ_FACTOR)
    cache = tmp_path / "capabilities.json"
    policy._persist(active, "Starter")
    app = FastAPI()
    app.include_router(router)
    app.state.capabilities = active
    return TestClient(app), original, active, cache


@pytest.mark.parametrize(
    ("transient", "reason"),
    [(set(), "invalid"), ({Cap.KLINE_DAILY_BY_SYMBOL}, "unavailable")],
)
def test_rejected_tickflow_draft_does_not_replace_a_working_key(configured_tickflow, monkeypatch, transient, reason):
    client, original, active, cache = configured_tickflow
    previous_cache = cache.read_bytes()
    draft_and_active = []

    def refuse(*args, **kwargs):
        draft_and_active.append((kwargs.get("key"), secrets_store.get_tickflow_key()))
        return CapabilitySet(), ["vendor did not validate the draft"], transient

    monkeypatch.setattr(policy, "_probe_real", refuse)
    response = client.post(
        "/api/settings/tickflow-key", json={"api_key": "rejected-example-key"},
    ).json()
    assert response["ok"] is False and response["reason"] == reason
    assert "已保留当前配置" in response["error"]
    assert secrets_store.load() == original
    assert cache.read_bytes() == previous_cache
    assert draft_and_active == [("rejected-example-key", "working-example-key")]
    assert client.app.state.capabilities is active
    assert client.get("/api/settings").json()["current_endpoint"] == original["tickflow_base_url"]


def verified_free(*args, **kwargs):
    capset = CapabilitySet()
    capset.grant(Cap.KLINE_DAILY_BY_SYMBOL)
    return capset, ["one authenticated daily bar"], set()


def test_a_verified_free_key_replaces_the_paid_credentials_and_tier(configured_tickflow, monkeypatch):
    client, original, active, _ = configured_tickflow
    monkeypatch.setattr(policy, "_probe_real", verified_free)
    response = client.post("/api/settings/tickflow-key", json={"api_key": "valid-free-example-key"}).json()

    assert response["ok"] is True and response["mode"] == "free" and response["tier_label"] == "Free"
    assert secrets_store.load() == {
        "tickflow_api_key": "valid-free-example-key", "ai_api_key": original["ai_api_key"],
    }
    assert client.app.state.capabilities is not active
    assert policy.cached_tickflow_capabilities().has(Cap.KLINE_DAILY_BY_SYMBOL)


def test_a_slow_probe_does_not_overwrite_a_new_endpoint(configured_tickflow, monkeypatch):
    client, original, _, _ = configured_tickflow
    probing = Event()
    continue_probe = Event()

    def delayed_probe(*args, **kwargs):
        probing.set()
        assert continue_probe.wait(timeout=5)
        return verified_free()

    monkeypatch.setattr(policy, "_probe_real", delayed_probe)
    with ThreadPoolExecutor(max_workers=1) as worker:
        pending = worker.submit(client.post, "/api/settings/tickflow-key", json={"api_key": "new-example-key"})
        try:
            assert probing.wait(timeout=5)
            changed = client.post("/api/settings/switch_endpoint", json={"url": "https://new.example.test"}).json()
            assert changed["ok"] is True
        finally:
            continue_probe.set()
        response = pending.result(timeout=5).json()

    assert response["ok"] is False and response["reason"] == "changed"
    assert secrets_store.load() == {**original, "tickflow_base_url": "https://new.example.test"}


def test_cached_capabilities_cannot_be_reused_after_a_credential_change(configured_tickflow):
    assert policy.cached_tickflow_capabilities().has(Cap.ADJ_FACTOR)
    secrets_store.save({"tickflow_api_key": "different-example-key"})
    assert policy.cached_tickflow_capabilities() is None
    assert policy.tier_label() == "Unknown"


def test_a_failed_local_write_restores_the_active_capability_cache(configured_tickflow, monkeypatch):
    client, original, active, cache = configured_tickflow
    previous = cache.read_bytes()
    monkeypatch.setattr(policy, "_probe_real", verified_free)

    def fail_to_save(*args, **kwargs):
        raise OSError("synthetic write failure")

    monkeypatch.setattr(secrets_store, "save", fail_to_save)
    response = TestClient(client.app, raise_server_exceptions=False).post(
        "/api/settings/tickflow-key", json={"api_key": "new-example-key"},
    )
    assert response.status_code == 500
    assert secrets_store.load() == original
    assert cache.read_bytes() == previous
    assert client.app.state.capabilities is active


def test_an_old_background_probe_cannot_overwrite_verified_capabilities(configured_tickflow, monkeypatch):
    client, _, _, cache = configured_tickflow
    probing = Event()
    continue_probe = Event()

    def probe(*args, **kwargs):
        if kwargs.get("draft"):
            return verified_free()
        probing.set()
        assert continue_probe.wait(timeout=5)
        return CapabilitySet(), ["rejected old key"], set()

    monkeypatch.setattr(policy, "_probe_real", probe)
    with ThreadPoolExecutor(max_workers=1) as worker:
        pending = worker.submit(policy.detect_capabilities, force=True)
        try:
            assert probing.wait(timeout=5)
            saved = client.post("/api/settings/tickflow-key", json={"api_key": "new-example-key"}).json()
            assert saved["ok"] is True
            verified = cache.read_bytes()
        finally:
            continue_probe.set()
        assert pending.result(timeout=5).has(Cap.KLINE_DAILY_BY_SYMBOL)

    assert cache.read_bytes() == verified
    assert secrets_store.get_tickflow_key() == "new-example-key"
    assert policy.tier_label() == "Free"
