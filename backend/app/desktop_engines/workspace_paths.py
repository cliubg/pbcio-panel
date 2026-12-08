"""Identify the shared data root from ordinary and versioned workspaces."""

from pathlib import Path


def logical_root(directory):
    path = Path(directory).resolve()
    if (
        path.name == "data"
        and path.parent.parent.name == "workspaces"
        and path.parent.parent.parent.name == "tivelo-desktop"
    ):
        return path.parents[3]
    return path
