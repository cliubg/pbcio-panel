# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置 — 桌面客户端 (onedir 模式)。

为什么 onedir 而非 onefile:
  - onefile 每次启动都解压到临时 _MEIxxxxx, 与 APScheduler/多线程冲突
  - onedir 启动更快, 调试更方便 (可看到目录结构), 原生库直接在目录里
  - 体积差异通过压缩安装包弥补 (CI 里 zip 打包)

入口: backend/app/desktop.py (桌面版入口, 含 uvicorn + pywebview)

构建 (在项目根目录):
  cd frontend && pnpm build                     # 先构建前端到 frontend/dist
  pyinstaller packaging/tsp.spec                # 产物在 dist/TSP/
"""
import json
import hashlib
import os
import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path
from PyInstaller.config import CONF

from PyInstaller.utils.hooks import (
    collect_all,
    collect_submodules,
    collect_data_files,
    copy_metadata,
)

_IS_MACOS = sys.platform == "darwin"
BUILD_PROFILE = os.environ.get("PBCIO_BUILD_PROFILE", "engine-inclusive")
if BUILD_PROFILE not in {"workbench", "engine-inclusive"}:
    raise ValueError(f"未知 PBCIO 构建类型：{BUILD_PROFILE}")
WITH_ENGINES = BUILD_PROFILE == "engine-inclusive"
ENGINE_MODULES = (
    "tivelo_contracts", "tivelo_data", "tivelo_market_cn", "tivelo_backtest", "tivelo_extensions",
)

block_cipher = None

# ── 资源路径基准: 项目根 (spec 文件在 packaging/ 下) ──────────────────
ROOT = Path(SPECPATH).parent
FRONTEND_DIST = str(ROOT / "frontend" / "dist")
TIERS_YAML = str(ROOT / "tiers.yaml")
RESEARCH_TEMPLATE = str(ROOT / "backend" / "app" / "strategy" / "research")
# 内置策略种子目录 (strategy_seeds 按路径读文本, frozen 下需落盘, 同 research)
# 图标按平台选: Windows 用 brand/icon.ico, macOS 用 brand/icon.icns —
# 两者均由 brand/png/logo-tile-light-512.png 派生 (浅色圆角卡版, 品牌资产唯一来源,
# 见 brand/README 接入指引), 无需 CI 现场生成。
APP_ICON = str((ROOT / "brand" / "icon.icns") if _IS_MACOS else (ROOT / "brand" / "icon.ico"))
# macOS 使用 PBCIO 作为可执行文件名；Windows/Linux 保持 TSP 以兼容现有安装脚本。
APP_EXE_NAME = "PBCIO" if _IS_MACOS else "TSP"

# ── 收集带原生库的依赖 (.libs/ 目录必须完整, 否则启动崩) ─────────────
# polars / pyarrow / duckdb / fastexcel 都自带共享库子目录
datas = []
if (pbcio_version_file := ROOT / "PBCIO_VERSION").is_file():
    demo_bundle_root = ROOT / "packaging" / "pbcio_demo_bundles"
    demo_index_path = demo_bundle_root / "index.json"
    if not demo_index_path.is_file():
        raise ValueError("PBCIO sample bundle index is missing")
    demo_index = json.loads(demo_index_path.read_text(encoding="utf-8"))
    demo_entries = demo_index.get("bundles") if isinstance(demo_index, dict) else None
    if not isinstance(demo_entries, list) or len(demo_entries) != 1:
        raise ValueError("PBCIO sample bundle index must contain one active bundle")
    demo_bundle_path = demo_bundle_root / str(demo_entries[0].get("path") or "")
    if not demo_bundle_path.is_dir() or demo_bundle_path.is_symlink():
        raise ValueError("PBCIO active sample bundle is missing")
    source_id = hashlib.sha256()
    source_id.update(pbcio_version_file.read_bytes())
    source_id.update(BUILD_PROFILE.encode("utf-8"))
    for source_file in sorted((ROOT / "backend" / "app").rglob("*.py")):
        source_id.update(source_file.relative_to(ROOT).as_posix().encode())
        source_id.update(source_file.read_bytes())
    for source_file in sorted((ROOT / "frontend" / "dist").rglob("*")):
        if source_file.is_file():
            source_id.update(source_file.relative_to(ROOT).as_posix().encode())
            source_id.update(source_file.read_bytes())
    for source_file in sorted(demo_bundle_root.rglob("*")):
        if source_file.is_file():
            source_id.update(source_file.relative_to(ROOT).as_posix().encode())
            source_id.update(source_file.read_bytes())
    runtime_files = [ROOT / "backend" / "uv.lock", ROOT / "packaging" / "tsp.spec"]
    if not WITH_ENGINES:
        runtime_files.append(ROOT / "packaging" / "pbcio_workbench_notices.py")
        runtime_files.extend(sorted((ROOT / "packaging" / "third-party-notices").iterdir()))
    for package in sorted((ROOT / "packages").iterdir()):
        if not WITH_ENGINES and package.name != "pbcio-host-core":
            continue
        if not (package / "src").is_dir():
            continue
        runtime_files.append(package / "pyproject.toml")
        runtime_files.extend(sorted(path for path in (package / "src").rglob("*")
                                    if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"))
    for source_file in runtime_files:
        source_id.update(source_file.relative_to(ROOT).as_posix().encode())
        source_id.update(source_file.read_bytes())
    commit = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False,
    ).stdout.strip() or "source-archive"
    pbcio_marker = Path(CONF["workpath"]) / "pbcio-build.json"
    pbcio_marker.parent.mkdir(parents=True, exist_ok=True)
    pbcio_marker.write_text(json.dumps({
        "product": "PBCIO", "product_version": pbcio_version_file.read_text().strip(),
        "upstream_version": "0.4.3", "commit": commit, "build_id": source_id.hexdigest(),
        "profile": BUILD_PROFILE,
        "demo_bundle_ids": [entry["bundle_id"] for entry in demo_entries],
        "demo_bundle_sha256": {
            entry["bundle_id"]: entry["bundle_sha256"] for entry in demo_entries
        },
    }), encoding="utf-8")
    datas.append((str(pbcio_marker), "app"))
    datas.append((str(demo_index_path), "app/pbcio_demo"))
    datas.append((str(demo_bundle_path), f"app/pbcio_demo/{demo_bundle_path.name}"))
    datas.append((str(ROOT / "LICENSE"), "licenses/tsp"))
    host_core = ROOT / "packages" / "pbcio-host-core"
    if host_core.is_dir():
        for filename in ("LICENSE", "NOTICE"):
            datas.append((str(host_core / filename), "licenses/pbcio-host-core"))
binaries = []
hiddenimports = []

for pkg in ("polars", "pyarrow", "duckdb", "fastexcel"):
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hiddenimports += h

# TdxQuant 懒导入 Python SDK，运行时按平台选取原生库并物化配置。
# 工作台 Mac 镜像只收录该平台使用的原生库和配置模板。
if (spec_tdx := find_spec("tdxaidata")) is not None and spec_tdx.origin:
    _tdx_library_dir = Path(spec_tdx.origin).parent / "lib"
    if _IS_MACOS and not WITH_ENGINES:
        datas += [(str(_tdx_library_dir / filename), "tdxaidata/lib")
                  for filename in ("libTdxAiData.dylib", "TdxAiData.ini")]
    else:
        datas.append((str(_tdx_library_dir), "tdxaidata/lib"))
    hiddenimports += ["tdxaidata", "tdxaidata.tdxaidata"]

# Polars 的发行包名为 polars-runtime-32 / polars-runtime-compat, 但实际
# Python 导入包带前导下划线。release.yml 安装 legacy-cpu 后必须收集二者，
# 否则 onedir 产物无法在没有 AVX2/FMA 的旧 CPU 上加载兼容内核。
for pkg in ("_polars_runtime_32", "_polars_runtime_compat"):
    if find_spec(pkg) is not None:
        rt_d, rt_b, rt_h = collect_all(pkg)
        datas += rt_d
        binaries += rt_b
        hiddenimports += rt_h

# Polars 新 ABI 运行时由加载器选择，需显式收集子模块。
hiddenimports += collect_submodules("polars")

# ── 内置可选插件 (app/plugins/*) ─────────────────────────────────────
# loader._load_builtin_plugins() 在文件系统扫 <_internal>/app/plugins/*/plugin.yaml,
# entry 又是 importlib 字符串动态导入 — 两条链路静态分析都看不见, 必须双声明:
# datas 把清单 yaml 落盘 (frozen 下 plugins_dir() 恰好解析到 _internal/app/plugins),
# hiddenimports 把 provider/client 塞进 PYZ。
# 注: 其他内置插件如需进桌面包, 仿照 fuyao 双声明添加。
datas += [
    (str(ROOT / "backend" / "app" / "plugins" / "fuyao" / "plugin.yaml"), "app/plugins/fuyao"),
    (str(ROOT / "backend" / "app" / "plugins" / "tdxquant" / "plugin.yaml"), "app/plugins/tdxquant"),
]
hiddenimports += [
    "app.plugins.fuyao.provider",
    "app.plugins.fuyao.client",
    "app.plugins.tdxquant.provider",
    "app.plugins.tdxquant.client",
    "app.plugins.tdxquant.probe",
    "app.data_providers.pbcio_demo.provider",
]

# ── 后端源码扩展 (app/custom/*) ──────────────────────────────────────
# extensions/loader.py 运行时用 importlib.import_module + pkgutil.iter_modules
# 发现 app/custom/* — 与插件同样对静态分析不可见, 必须双声明 (issue #459:
# 未声明时冻结包里扩展静默消失, 助手路由未注册 → 请求落到 GET-only SPA 兜底
# 返回 405):
#   datas 落盘到 _internal/app/custom — frozen 下 app.__path__ 解析到
#     _internal/app, 保 pkgutil 枚举与磁盘可见性;
#   hiddenimports 进 PYZ — 保 importlib.import_module 可导入。
datas += [(str(ROOT / "backend" / "app" / "custom"), "app/custom")]
hiddenimports += collect_submodules("app.custom")

# ── pywebview 平台后端 (动态导入, PyInstaller 默认抓不到) ────────────
hiddenimports += collect_submodules("webview")
hiddenimports += collect_submodules("webview.platforms")
# pywebview 运行时依赖链 (webview/__init__ 顶层 import proxy_tools, Windows 端
# 还要 bottle/clr_loader/pythonnet)。显式声明为金丝雀: 构建环境缺这些包时
# PyInstaller 直接报错, 而不是静默产出启动即崩的包 (曾因 venv 缺 proxy_tools
# 发布过启动崩溃版本)。
hiddenimports += ["proxy_tools", "bottle", "clr_loader", "pythonnet"]

# ── 系统通知后端 (winotify/plyer 按平台动态导入) ─────────────────────
if sys.platform == "win32":
    hiddenimports += collect_submodules("winotify")
hiddenimports += collect_submodules("plyer")
hiddenimports += collect_submodules("plyer.platforms")

# ── uvicorn 动态导入的模块 (loop/protocol/logging 按字符串加载) ──────
hiddenimports += [
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

# ── fastapi / pydantic 元数据 (版本检测用) ───────────────────────────
# 注意: 任何用 importlib.metadata.version() 读版本的包, 都必须 copy_metadata,
# 否则 frozen 后报 PackageNotFoundError。
# 用容错写法: 不存在的包跳过, 避免不同环境 (有无装某依赖) 导致构建失败。
def _safe_metadata(pkg):
    """收集包元数据, 包不存在时静默跳过。"""
    try:
        return copy_metadata(pkg)
    except Exception:
        return []

for pkg in (
    "fastapi", "pydantic", "pydantic_settings", "starlette", "anyio",
    "uvicorn", "polars", "duckdb", "pyarrow", "httpx", "numpy", "pandas",
    "openai", "platformdirs", "winotify", "plyer", "apscheduler",
    "python-dotenv", "fastexcel", "tdxaidata",
    "pbcio-host-core", "tzdata",
):
    datas += _safe_metadata(pkg)

if WITH_ENGINES:
    # A frozen host cannot recover dependency metadata from the build machine.
    release_dir = Path(CONF["workpath"]) / "tivelo-release"
    subprocess.run([sys.executable, str(ROOT / "packaging/build_tivelo_bundle.py"), str(release_dir)], check=True)
    lock_file = release_dir / "compatibility-lock.json"
    engine_lock = json.loads(lock_file.read_text(encoding="utf-8"))
    for pkg in engine_lock["dependencies"]:
        datas += copy_metadata(pkg)
    datas += _safe_metadata("tickflow")
    for module in ENGINE_MODULES:
        datas += _safe_metadata(module.replace("_", "-"))
        hiddenimports += collect_submodules(module)
    datas += [(str(lock_file), "tivelo-release")]
    datas += [(str(release_dir / wheel["filename"]), "tivelo-release") for wheel in engine_lock["wheels"]]
    datas += [(str(ROOT / "packaging/tivelo-conformance.json"), "tivelo-release")]
    schema = Path(find_spec("tivelo_contracts").origin).parent / "wire" / "contracts-v2.schema.json"
    if not schema.is_file():  # Editable development builds keep the schema beside pyproject.toml.
        schema = ROOT / "packages/tivelo-contracts/schemas/contracts-v2.schema.json"
    datas += [(str(schema), "tivelo_contracts/wire")]
    # Supplier plans use the same source-byte identity in editable, wheel and frozen installs.
    datas += collect_data_files("tivelo_data", include_py_files=True, includes=[
        "fuyao_daily.py", "fuyao_factors.py", "_http_request.py",
        "tdx_daily.py", "tdx_connection.py", "tdx_factors.py", "_source_process.py",
        "adapters/stock_history.py", "adapters/cn_daily.py", "adapters/cn_observation.py", "adapters/v1.py",
        "adapters/cn_ex_rights.py", "adapters/cn_factor_observation.py", "adapters/cn_factors.py",
        "legacy/fuyao_history.py", "legacy/tdx_runtime.py", "legacy/frame.py", "legacy/pacing.py",
    ])
    datas += collect_data_files("tivelo_market_cn", includes=[
        "calendar_presets/*.json", "quantity_presets/*.json", "fee_presets/*.json", "price_presets/*.json",
    ])
datas += collect_data_files("pbcio_host_core", include_py_files=True, includes=[
    "fuyao_history.py", "tdx_runtime.py", "custom_http/transport.py",
])
datas += collect_data_files("tzdata")

# ── 随包资源 (只读, 放进 _MEIPASS) ────────────────────────────────────
# 前端 dist → static/ (config.py frozen 模式读 _MEIPASS/static)
datas += [(FRONTEND_DIST, "static")]
# Choice is run by the user's SDK interpreter, which cannot import the frozen PYZ.
datas.append((str(ROOT / "backend" / "app" / "data_providers" / "pbcio" / "choice_worker.py"), "pbcio-workers"))
# tiers.yaml → 包根 (config.py frozen 模式读 _MEIPASS/tiers.yaml)
datas += [(TIERS_YAML, ".")]
# frontend/package.json → 包根 (app/__init__.py frozen 模式读 _MEIPASS/package.json,
# __version__ 与安装包 AppVersion / 页面显示同源, 版本号只改 package.json 一处)
datas += [(str(ROOT / "frontend" / "package.json"), ".")]
# 研究模板 → app/strategy/research/ (importlib 动态加载, 不能进 PYZ; 挖掘功能依赖)
datas += [(RESEARCH_TEMPLATE, "app/strategy/research")]
# 策略种子 → app/strategy/seeds/ (启动时按路径读取种入 custom, 不进 PYZ)
datas += [(str(ROOT / "backend" / "app" / "strategy" / "seeds"), "app/strategy/seeds")]
# AI 指南由 Path(__file__) 读取，必须作为数据文件落盘。
datas += [(str(ROOT / "backend" / "app" / "strategy" / "prompts"), "app/strategy/prompts")]

# ── 排除桌面运行不需要的分析与开发依赖 ──────────────────
excludes = [
    "numba",
    "llvmlite",
    "matplotlib",
    "plotly",
    "ipywidgets",
    "nbformat",
    "nbconvert",
    "jupyter",
    "IPython",
    "pytest",
    "pytest_asyncio",
    "ruff",
    "mypy",
]
if not WITH_ENGINES:
    excludes += [*ENGINE_MODULES, "tickflow"]

a = Analysis(
    [str(ROOT / "backend" / "app" / "desktop.py")],
    pathex=[str(ROOT / "backend")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Installer bookkeeping can contain absolute paths to the release machine.
a.datas = [entry for entry in a.datas if not (
    "__pycache__" in Path(entry[0]).parts or Path(entry[0]).suffix == ".pyc" or
    (".dist-info/" in entry[0].replace("\\", "/") and
     Path(entry[0]).name in {"direct_url.json", "uv_build.json", "uv_cache.json"})
)]

if not WITH_ENGINES:
    sys.path.insert(0, SPECPATH)
    from pbcio_workbench_notices import collect_runtime_notices

    a.datas.extend(collect_runtime_notices(
        (a.pure, a.binaries, a.datas, a.scripts), ROOT.resolve(), Path(CONF["workpath"]).resolve(),
    ))

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_EXE_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,           # UPX 压缩原生库常导致崩溃, 关闭
    console=False,       # 桌面应用: 不显示控制台窗口 (_guard_streams 守护 stdout/stderr)
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=APP_ICON,      # 应用图标 (与 favicon/logo 一致)
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=APP_EXE_NAME,
)

# ── macOS: 封装成 .app 包 ────────────────────────────────────────────
# Windows/Linux: 上面 COLLECT 产出的 onedir 目录即是最终产物。
# macOS: 额外加 BUNDLE, 把目录包装成标准 .app (Contents/MacOS/...),
# 这样 Dock/Finder 能识别, 用户可双击启动, 并显示自定义 .icns 图标。
# BUNDLE 必须引用上面的 COLLECT (coll), 它会把 coll 的产物搬进 .app。
#
# PyInstaller 6 BUNDLE 关键参数 (见 building/osx.py):
#   - version:            → CFBundleShortVersionString (默认 0.0.0, 必须显式传)
#   - info_plist (单数!):  用户自定义键, update 合并进默认 plist, 可覆盖任意字段
if _IS_MACOS:
    import json

    # 版本号从 frontend/package.json 读, 与 Release tag 对齐
    _pkg_json = json.loads((ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    APP_VERSION = pbcio_version_file.read_text().strip().split("-", 1)[0] if pbcio_version_file.is_file() else _pkg_json["version"]

    app = BUNDLE(
        coll,
        name="PBCIO.app",
        icon=APP_ICON,
        bundle_identifier="com.pbcio.workbench",
        version=APP_VERSION,   # → CFBundleShortVersionString / CFBundleVersion
        info_plist={
            "CFBundleName": "PBCIO" if pbcio_version_file.is_file() else "Tick Stock Panel",
            "CFBundleDisplayName": "PBCIO" if pbcio_version_file.is_file() else "TSP",
            "CFBundleVersion": APP_VERSION,
            "NSHighResolutionCapable": True,
            "LSMinimumSystemVersion": "10.13",
        },
    )
