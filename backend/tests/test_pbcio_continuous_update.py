import json

from app.custom.pbcio.service import ResearchService, _health_display_status


def test_continuous_plans_are_enabled_for_enabled_sources(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    service.configure_source("csi", {}, True)

    plans = service.effective_schedules()
    keyed = {
        (plan["request"]["source"], plan["request"]["dataset"]): plan
        for plan in plans
    }

    assert keyed[("tushare", "fund_profiles")]["enabled"] is True
    assert keyed[("tushare", "fund_profiles")]["label"] == "公募档案每日全量快照"
    assert keyed[("tushare", "fund_profiles")]["request"]["params"] == {"status": "L"}
    assert keyed[("tushare", "fund_nav")]["enabled"] is True
    assert keyed[("tushare", "fund_nav")]["request"]["params"] == {
        "latest_business_days": 7,
        "overlap_business_days": 1,
    }
    assert keyed[("csi", "index_valuation")]["enabled"] is True
    assert keyed[("csi", "index_valuation")]["request"]["params"]["symbol"] == "000510.SH"


def test_disabled_source_keeps_continuous_plan_but_paused(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("tushare", {}, False)

    plans = {
        (plan["request"]["source"], plan["request"]["dataset"]): plan
        for plan in service.effective_schedules()
    }

    assert plans[("tushare", "fund_profiles")]["enabled"] is False
    assert plans[("tushare", "fund_nav")]["enabled"] is False


def test_source_health_distinguishes_missing_permission_and_upstream_states(tmp_path):
    service = ResearchService(tmp_path)
    service.configure_source("tushare", {}, True)
    service.configure_source("csrc_eid", {}, False)
    health_dir = service.store.root / "source_health"
    health_dir.mkdir(parents=True, exist_ok=True)
    (health_dir / "tushare.json").write_text(
        '{"daily": {"status": "failed", "error_category": "permission", "error": "denied"}}',
        encoding="utf-8",
    )

    sources = {item["name"]: item for item in service.sources()["sources"]}

    assert sources["tushare"]["health"]["daily"]["display_status"] == "permission_failed"
    assert sources["tushare"]["health"]["fund_nav"]["display_status"] == "not_tested"
    assert sources["csrc_eid"]["health"]["fund_nav"]["display_status"] == "not_enabled"
    assert _health_display_status(
        None, enabled=False, configured=False, connection_test=None,
    ) == "not_configured"

    (health_dir / "tushare.json").write_text(
        '{"daily": {"status": "failed", "error_category": "http", "error": "500"}}',
        encoding="utf-8",
    )
    sources = {item["name"]: item for item in service.sources()["sources"]}
    assert sources["tushare"]["health"]["daily"]["display_status"] == "upstream_failed"

    # 配置缺失/配置无效 ≠ 上游拒绝凭据: 归入未配置, 不再伪装成权限失败。
    for category in ("credential", "configuration"):
        (health_dir / "tushare.json").write_text(
            f'{{"daily": {{"status": "failed", "error_category": "{category}", "error": "bad config"}}}}',
            encoding="utf-8",
        )
        sources = {item["name"]: item for item in service.sources()["sources"]}
        assert sources["tushare"]["health"]["daily"]["display_status"] == "not_configured"

    # 网络类失败归上游失败, 不是权限失败也不是未配置。
    for category in ("network", "timeout"):
        (health_dir / "tushare.json").write_text(
            f'{{"daily": {{"status": "failed", "error_category": "{category}", "error": "connect error"}}}}',
            encoding="utf-8",
        )
        sources = {item["name"]: item for item in service.sources()["sources"]}
        assert sources["tushare"]["health"]["daily"]["display_status"] == "upstream_failed"

    (health_dir / "tushare.json").write_text(
        '{"daily": {"status": "partial", "rows_received": 1}}',
        encoding="utf-8",
    )
    sources = {item["name"]: item for item in service.sources()["sources"]}
    assert sources["tushare"]["health"]["daily"]["display_status"] == "partial"


def test_health_display_status_separates_three_failure_classes():
    """三类正反测试: 权限 / 未配置 / 上游, 互不串档。"""
    def display(category: str) -> str:
        return _health_display_status(
            {"status": "failed", "error_category": category},
            enabled=True, configured=True, connection_test=None,
        )

    # 正例: 只有对端明确拒绝权限/配额/认证 → permission_failed
    for category in ("permission", "quota", "auth", "authentication"):
        assert display(category) == "permission_failed", category
    # 正例: 配置缺失/配置无效 → not_configured
    for category in ("credential", "configuration"):
        assert display(category) == "not_configured", category
    # 正例: 网络/HTTP/上游拒绝/未分类 → upstream_failed
    for category in ("network", "http", "upstream", "5xx", ""):
        assert display(category) == "upstream_failed", category
    # 反例: 三类互不串档
    assert display("permission") != display("credential")
    assert display("credential") != display("network")
    assert display("network") != display("permission")


def test_default_plans_cover_four_sources_and_keep_batch_two(tmp_path):
    """DATA-PLAN-01: chinabond/treasury/shiller 默认计划入列, csi 既有, 批二不丢。"""
    service = ResearchService(tmp_path)
    for name in ("tushare", "csi", "chinabond", "treasury", "shiller"):
        service.configure_source(name, {}, True)

    plans = service.effective_schedules()
    keyed = {}
    seen_full = set()
    for plan in plans:
        req = plan["request"]
        # 判重按完整请求：CMD-DATA-01 按 symbol 注册多条同 (source,dataset) 计划属设计内。
        full = (req["source"], req["dataset"], json.dumps(req.get("params", {}), sort_keys=True, ensure_ascii=False))
        assert full not in seen_full, f"重复计划: {full}"
        seen_full.add(full)
        keyed[(req["source"], req["dataset"])] = plan
    ids = [plan["id"] for plan in plans]
    assert len(ids) == len(set(ids)), "计划 id 冲突"

    # csi 既有计划保持在列且启用
    assert keyed[("csi", "index_valuation")]["enabled"] is True
    assert keyed[("csi", "index_valuation")]["request"]["params"] == {
        "symbol": "000510.SH", "latest_business_days": 1,
    }
    # 三新源默认计划在列, 间隔跟随既有 1440min 模式, dataset 映射正确
    expected = {
        ("chinabond", "yield_curve"): "中债收益率曲线每日增量",
        ("treasury", "yield_curve"): "美国国债收益率曲线每日增量",
        ("shiller", "index_valuation"): "标普 500 长期估值每日增量",
    }
    for key, label in expected.items():
        plan = keyed[key]
        assert plan["enabled"] is True, key
        assert plan["interval_minutes"] == 1440, key
        assert plan["label"] == label, key

    # 批二计划不丢
    assert keyed[("tushare", "fund_profiles")]["enabled"] is True
    assert keyed[("tushare", "fund_profiles")]["request"]["params"] == {"status": "L"}
    assert keyed[("tushare", "fund_nav")]["enabled"] is True
    assert keyed[("tushare", "fund_nav")]["request"]["params"] == {
        "latest_business_days": 7, "overlap_business_days": 1,
    }


def test_existing_source_schedule_wins_without_id_collision(tmp_path):
    """request 已存在的 (source, dataset) 不再追加默认计划, id 不撞。"""
    service = ResearchService(tmp_path)
    service.configure_source("chinabond", {}, True)
    service.configure_source("treasury", {}, True)
    service.configure_source("csi", {}, True)
    service.set_schedules([{
        "id": "custom-chinabond-curve",
        "label": "手动中债计划",
        "enabled": True,
        "interval_minutes": 720,
        "priority": 0,
        "request": {"source": "chinabond", "dataset": "yield_curve",
                    "params": {"symbol": "CGB.CN"}},
    }])

    plans = service.effective_schedules()
    chinabond = [plan for plan in plans if plan["request"].get("source") == "chinabond"]
    assert len(chinabond) == 1
    assert chinabond[0]["id"] == "custom-chinabond-curve"
    ids = [plan["id"] for plan in plans]
    assert len(ids) == len(set(ids)), "计划 id 冲突"
    keys = {(plan["request"]["source"], plan["request"]["dataset"]) for plan in plans}
    assert ("treasury", "yield_curve") in keys
    assert ("csi", "index_valuation") in keys
