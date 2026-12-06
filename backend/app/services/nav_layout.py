"""向后兼容的导航布局：最多两层分类与三级页面，ID沿用宿主路由。"""
from __future__ import annotations

import json
import re


def validate_nav_layout(value: dict) -> dict:
    if not isinstance(value, dict) or type(value.get("v")) is not int or value["v"] != 1:
        raise ValueError("不支持的导航布局版本")
    items = value.get("items")
    if not isinstance(items, list) or len(items) > 500:
        raise ValueError("导航布局 items 须为列表，最多 500 项")
    if len(json.dumps(value, ensure_ascii=False)) > 64 * 1024:
        raise ValueError("导航布局不能超过 64KB")
    pages: set[str] = set()
    groups: set[str] = set()

    def page(raw: object, *, child: bool = False) -> dict:
        if not isinstance(raw, dict) or raw.get("type") != "page":
            raise ValueError("菜单节点须为页面或分类")
        path = raw.get("id")
        if (
            not isinstance(path, str) or not path.startswith("/") or path.startswith("//")
            or len(path) > 256 or any(c in path for c in ("?", "#", "\\"))
            or any(ord(c) < 32 for c in path)
        ):
            raise ValueError("菜单 ID 须为站内页面路径")
        if path in pages:
            raise ValueError("同一页面只能出现一次")
        if child and path == "/":
            raise ValueError("看板固定在顶层，不能移入分类")
        pages.add(path)
        return {"type": "page", "id": path}

    def clean_nodes(nodes: list, depth: int = 0) -> list[dict]:
        cleaned = []
        for raw in nodes:
            if isinstance(raw, dict) and raw.get("type") == "group":
                if depth >= 2:
                    raise ValueError("导航最多三级：两层分类及页面")
                group_id, label, children = raw.get("id"), raw.get("label"), raw.get("children")
                if not isinstance(group_id, str) or not re.fullmatch(r"group:[a-zA-Z0-9_-]{1,64}", group_id):
                    raise ValueError("分类 ID 无效")
                if group_id in groups:
                    raise ValueError("分类 ID 不能重复")
                if not isinstance(label, str) or not label.strip() or len(label.strip()) > 32:
                    raise ValueError("分类名称须为 1~32 个字符")
                if not isinstance(children, list) or len(children) > 500:
                    raise ValueError("分类 children 须为列表，最多 500 项")
                groups.add(group_id)
                cleaned.append({"type": "group", "id": group_id, "label": label.strip(), "children": clean_nodes(children, depth + 1)})
            else:
                cleaned.append(page(raw, child=depth > 0))
        return cleaned

    cleaned = clean_nodes(items)
    # 导入旧数据或客户端省略看板时也保留固定入口。
    return {"v": 1, "items": [{"type": "page", "id": "/"}, *[x for x in cleaned if x["id"] != "/"]]}


def flat_nav_order(layout: dict) -> list[str]:
    def paths(nodes: list[dict]) -> list[str]:
        return [path for node in nodes for path in (paths(node["children"]) if node["type"] == "group" else [node["id"]])]
    return paths(layout["items"])
