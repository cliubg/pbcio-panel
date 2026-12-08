"""tsp.spec 打包不变量 — 运行时动态发现的模块必须随冻结产物发布 (issue #459)。

app/extensions/loader.py 用 importlib.import_module + pkgutil.iter_modules 在
运行时发现 app/custom/*, 两条链路对 PyInstaller 静态分析都不可见; tsp.spec
未声明时冻结产物里扩展静默消失(桌面版 AI 对话助手 405, 且无任何日志)。
锁定双声明契约: 
  - hiddenimports(collect_submodules) 进 PYZ —— 保 import_module 可导入; 
  - datas 落盘到 app/custom —— frozen 下 app.__path__ 解析到 _internal/app, 
    保 pkgutil.iter_modules 可枚举(与 fuyao 插件同一处理方式)。
"""

import json
import re
import runpy
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from xml.etree import ElementTree

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SPEC_TEXT = (REPO_ROOT / "packaging" / "tsp.spec").read_text(encoding="utf-8")
# 只断言代码行, 避免被注释里的字样误判为已声明
SPEC_CODE = "\n".join(
    line for line in SPEC_TEXT.splitlines() if not line.lstrip().startswith("#")
)


def test_spec_declares_custom_extensions():
    """app/custom/* 双声明: PYZ 可导入 + 磁盘可枚举, 缺一冻结后扩展静默消失。"""
    assert 'collect_submodules("app.custom")' in SPEC_CODE
    assert '"app/custom"' in SPEC_CODE


def test_spec_carries_strategy_prompts_as_files():
    assert '(str(ROOT / "backend" / "app" / "strategy" / "prompts"), "app/strategy/prompts")' in SPEC_CODE


def test_spec_declares_builtin_plugin_fuyao():
    """fuyao 插件双声明不被回归 (同类动态发现问题, 见 spec 内注释)。"""
    assert "app.plugins.fuyao.provider" in SPEC_CODE
    assert "app/plugins/fuyao" in SPEC_CODE


def test_spec_declares_builtin_plugin_tdx():
    """tdx 插件双声明不被回归 (与 fuyao 同一处理方式; probe 子进程入口也要可导入)。"""
    assert "app.plugins.tdxquant.provider" in SPEC_CODE
    assert "app.plugins.tdxquant.client" in SPEC_CODE
    assert "app.plugins.tdxquant.probe" in SPEC_CODE
    assert '"plugins" / "tdxquant" / "plugin.yaml"' in SPEC_CODE  # 源路径必须指向现存目录


def test_workbench_packaging_does_not_build_or_include_research_engines(monkeypatch, tmp_path):
    class StopAtAnalysis(Exception):
        pass

    def analyze(*args, **kwargs):
        plan.update(kwargs)
        raise StopAtAnalysis

    def execute(argv, **kwargs):
        if argv[0] == "git":
            return subprocess.CompletedProcess(argv, 0, stdout="test-commit")
        pytest.fail("工作台包不应构建 Tivelo 引擎轮子")

    config = ModuleType("PyInstaller.config")
    config.CONF = {"workpath": str(tmp_path)}
    hooks = ModuleType("PyInstaller.utils.hooks")
    hooks.collect_all = lambda _name: ([], [], [])
    hooks.collect_data_files = lambda *_args, **_kwargs: []
    hooks.collect_submodules = lambda name: [name]
    hooks.copy_metadata = lambda name: [(name, "metadata")]
    monkeypatch.setitem(sys.modules, "PyInstaller", ModuleType("PyInstaller"))
    monkeypatch.setitem(sys.modules, "PyInstaller.config", config)
    monkeypatch.setitem(sys.modules, "PyInstaller.utils", ModuleType("PyInstaller.utils"))
    monkeypatch.setitem(sys.modules, "PyInstaller.utils.hooks", hooks)
    monkeypatch.setenv("PBCIO_BUILD_PROFILE", "workbench")
    monkeypatch.setattr(subprocess, "run", execute)
    plan = {}

    with pytest.raises(StopAtAnalysis):
        runpy.run_path(str(REPO_ROOT / "packaging" / "tsp.spec"),
                       init_globals={"SPECPATH": str(REPO_ROOT / "packaging"), "Analysis": analyze})
    marker = json.loads((tmp_path / "pbcio-build.json").read_text(encoding="utf-8"))
    assert marker["profile"] == "workbench"
    assert not any(name.startswith("tivelo_") for name in plan["hiddenimports"])
    assert not any("tivelo-" in str(item) for item in plan["datas"])
    assert ("tickflow", "metadata") not in plan["datas"]
    assert "tickflow" in plan["excludes"]
    assert {"tivelo_contracts", "tivelo_data", "tivelo_market_cn", "tivelo_backtest", "tivelo_extensions"} <= set(plan["excludes"])
    assert (str(REPO_ROOT / "LICENSE"), "licenses/tsp") in plan["datas"]


@pytest.mark.parametrize("location", ["python_archive", "bundled_wheel", "tickflow_module", "tickflow_metadata"])
def test_workbench_audit_rejects_a_mixed_component_even_with_the_correct_marker(monkeypatch, tmp_path, location):
    bundle = tmp_path / "TSP.app"
    resources = bundle / "Contents" / "Resources"
    marker = resources / "app" / "pbcio-build.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"product":"PBCIO","profile":"workbench"}', encoding="utf-8")
    entries = ["app.desktop", "app.tickflow.http_client"]
    message = "含独立引擎文件"
    if location == "python_archive":
        entries.append("tivelo_data.adapters.cn_daily")
    elif location == "tickflow_module":
        entries.append("tickflow._sync")
        message = "含 TickFlow SDK 文件"
    elif location == "tickflow_metadata":
        metadata = resources / "tickflow-0.1.25.dist-info" / "METADATA"
        metadata.parent.mkdir()
        metadata.write_bytes(b"fixture")
        message = "含 TickFlow SDK 文件"
    else:
        wheel = resources / "tivelo-release" / "tivelo_backtest-0.1.0a1-py3-none-any.whl"
        wheel.parent.mkdir()
        wheel.write_bytes(b"fixture")

    class Reader:
        def __init__(self, _filename):
            self.toc = {"PYZ.pyz": None}

        def open_embedded_archive(self, _filename):
            return type("PythonArchive", (), {"toc": dict.fromkeys(entries)})()

    readers = ModuleType("PyInstaller.archive.readers")
    readers.CArchiveReader = Reader
    monkeypatch.setitem(sys.modules, "PyInstaller.archive.readers", readers)
    audit = runpy.run_path(str(REPO_ROOT / "scripts" / "audit_pbcio_workbench_bundle.py"))["audit"]
    with pytest.raises(ValueError, match=message):
        audit(bundle)


def test_installer_launches_desktop_only_once():
    """重复 postinstall 条目会同时拉起两个桌面后端。"""
    text = (REPO_ROOT / "packaging" / "tsp.iss").read_text(encoding="utf-8")
    section = text.split("[Run]", 1)[1].split("[UninstallRun]", 1)[0]
    launches = [
        line for line in section.splitlines()
        if line.startswith("Filename:") and "{#MyAppExeName}" in line
    ]
    assert len(launches) == 1


def test_installer_deploys_dotnet_config_beside_executable():
    """.NET 只读取 EXE 同目录的配置，放进 _internal 无法解除组件来源限制。"""
    installer = REPO_ROOT / "packaging" / "tsp.iss"
    text = installer.read_text(encoding="utf-8")
    exe_name = re.search(r'#define MyAppExeName\s+"([^"]+)"', text)
    assert exe_name is not None
    config_name = f"{exe_name.group(1)}.config"
    section = text.split("[Files]", 1)[1].split("[Icons]", 1)[0]
    entries = [
        line for line in section.splitlines()
        if line.startswith(f'Source: "{config_name}";')
    ]
    assert len(entries) == 1, "Windows 安装包必须显式携带 EXE 配置文件"
    assert 'DestDir: "{app}";' in entries[0]
    assert "ignoreversion" in entries[0]

    config = ElementTree.parse(installer.parent / config_name)
    assert config.getroot().tag == "configuration"
    setting = config.find("./runtime/loadFromRemoteSources")
    assert setting is not None
    assert setting.get("enabled") == "true"
