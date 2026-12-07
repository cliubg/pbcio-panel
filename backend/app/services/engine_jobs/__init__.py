"""Workbench ownership and persistence for independent engine jobs."""

# multiprocessing sets this name before importing application modules under spawn.
ENGINE_NODE_PROCESS_NAME = "tsp-engine-node"

_ENGINE_MODULES = frozenset({
    "tivelo_backtest", "tivelo_contracts", "tivelo_data", "tivelo_extensions", "tivelo_market_cn",
})


def missing_engine_dependency(error: ModuleNotFoundError) -> bool:
    return (error.name or "").partition(".")[0] in _ENGINE_MODULES
