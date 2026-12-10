"""沪深300唯一研究对象的只读身份归一（IDX-ALIAS-01）。

权威别名映射只存在于本模块：目录、搜索、读取、比较、横截面、相关性、
宽基环境与 AI 候选在读取/展示/研究对象层共用它。原始数据行、Parquet、
manifest 与历史仓库不做任何改写；未登记的输入原样返回，别名不推广到
其它指数，扩展映射需另立经用户批准的别名表。
"""
from __future__ import annotations

from collections.abc import Iterable

INDEX_SYMBOL_ALIASES: dict[str, str] = {
    "399300.SZ": "000300.SH",
}


def canonical_index_symbol(symbol: str) -> str:
    """把已登记别名换成官方研究对象代码；未登记的输入原样返回。"""
    return INDEX_SYMBOL_ALIASES.get(symbol, symbol)


def normalize_index_symbols(symbols: Iterable[str]) -> list[str]:
    """归一并去重：保持首次出现顺序，最终对象唯一。"""
    seen: dict[str, None] = {}
    for raw in symbols:
        canonical = canonical_index_symbol(str(raw))
        if canonical not in seen:
            seen[canonical] = None
    return list(seen)


def is_index_alias(symbol: str) -> bool:
    """该代码是否只是历史别名（不是可独立研究的对象）。"""
    return symbol in INDEX_SYMBOL_ALIASES
