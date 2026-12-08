"""Check a fresh container and read back its settings after recreation."""

from __future__ import annotations

import argparse
import json
import os
import re
import time
from hashlib import sha256
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def verify(url: str, commit: str, phase: str, password: str) -> dict:
    version = (ROOT / "PBCIO_VERSION").read_text(encoding="utf-8").strip()
    opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def request(path: str, *, method: str = "GET", payload: dict | None = None) -> bytes:
        if payload is None:
            req = Request(url + path)
        else:
            req = Request(
                url + path, data=json.dumps(payload).encode(), method=method,
                headers={"Content-Type": "application/json", "Origin": url},
            )
        with opener.open(req, timeout=5) as reply:
            return reply.read()

    deadline = time.monotonic() + 75
    while True:
        try:
            auth = json.loads(request("/api/auth/status"))
            break
        except (URLError, ConnectionError, TimeoutError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.5)

    if auth["configured"] != (phase == "reopen"):
        raise ValueError("空卷或重建后的访问密码状态不正确")
    if phase == "initialize":
        request("/api/auth/setup", method="POST", payload={"password": password})
    try:
        request("/api/settings/preferences")
    except HTTPError as exc:
        if exc.code != 401:
            raise
    else:
        raise ValueError("设置访问密码后匿名请求仍能读取设置")
    login = json.loads(request("/api/auth/login", method="POST", payload={"password": password}))
    if login.get("authenticated") is not True:
        raise ValueError("未能使用原设置入口的访问密码登录")

    identity = json.loads(request("/api/custom/pbcio/runtime"))
    expected = {
        "product": "PBCIO", "product_version": version, "profile": "workbench",
        "commit": commit, "data_root_id": sha256(b"/app/data").hexdigest(),
    }
    if any(identity.get(key) != value for key, value in expected.items()):
        raise ValueError("容器的版本、提交或数据根与构建不一致")
    build_id = identity.get("build_id", "")
    if not re.fullmatch(r"[0-9a-f]{64}", build_id):
        raise ValueError("容器缺少构建摘要")

    html = request("/")
    script = re.search(rb'<script[^>]+src="(/_static/[^/"]+/assets/[^"]+\.js)"', html)
    if b"<title>PBCIO" not in html or not script:
        raise ValueError("容器未提供 PBCIO 页面的版本化脚本地址")
    bundle_path = script[1].decode()
    bundle = request(bundle_path)
    if not bundle or bundle.lstrip().startswith(b"<"):
        raise ValueError("版本化地址未返回可加载的 JavaScript")
    catalog = json.loads(request("/api/settings/data-sources"))
    managed = catalog.get("managed", [])
    if not managed or catalog.get("errors"):
        raise ValueError("容器的数据源设置未按原入口加载")

    settings = json.loads(request("/api/settings/preferences"))
    if phase == "initialize":
        if settings["ui_prefs"].get("theme") == "dark":
            raise ValueError("首次运行应使用空数据卷")
        try:
            request("/api/settings/preferences/ui-prefs", method="PUT", payload={"theme": "invalid-theme"})
        except HTTPError as exc:
            if exc.code != 400:
                raise
        else:
            raise ValueError("无效界面偏好未被拒绝")
        saved = json.loads(request(
            "/api/settings/preferences/ui-prefs", method="PUT", payload={"theme": "dark"},
        ))
        if saved["ui_prefs"].get("theme") != "dark":
            raise ValueError("容器未保存本次界面偏好")
    elif settings["ui_prefs"].get("theme") != "dark":
        raise ValueError("重建后未读回同一数据卷中的界面偏好")
    return {
        "phase": phase, "commit": commit, "product_version": version, "build_id": build_id,
        "render_bundle": bundle_path, "source_catalog_size": len(managed),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("commit")
    parser.add_argument("phase", choices=("initialize", "reopen"))
    args = parser.parse_args()
    print(json.dumps(verify(args.url, args.commit, args.phase, os.environ["PBCIO_TEST_PASSWORD"]), ensure_ascii=False))
