"""Minute-price marker and anchor bounds from the MIT-licensed TSP host."""

from pathlib import Path

_MARKER_NAME = ".raw_basis"
MIN_ANCHOR_RATIO = 0.2
MAX_ANCHOR_RATIO = 5.0

def minute_dir(data_dir: Path | str) -> Path:
    return Path(data_dir) / "kline_minute"


def marker_path(data_dir: Path | str) -> Path:
    return minute_dir(data_dir) / _MARKER_NAME


def minute_basis_is_raw(data_dir: Path | str) -> bool:
    """分区数据是否已迁移为原始口径 (标记文件存在)。"""
    return marker_path(data_dir).exists()
