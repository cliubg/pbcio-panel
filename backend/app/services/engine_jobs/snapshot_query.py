"""Published snapshot summaries shared by the workbench and its assistant."""

from app.backtest.native_daily_snapshot import daily_snapshot_summary

from .local_snapshot_models import LOCAL_DAILY_JOB


def read_snapshot_summary(store, job_id, node_id, *, engine_available=False):
    if not engine_available or store.get(job_id).get("kind") == LOCAL_DAILY_JOB:
        return daily_snapshot_summary(store, job_id, node_id)

    from .daily_snapshot import daily_snapshot_scope, read_published_snapshot

    artifact, bundle, locked = read_published_snapshot(store, job_id, node_id)
    scope = daily_snapshot_scope(locked, bundle)
    return {
        "snapshot_id": bundle.snapshot.snapshot_id,
        "bundle_id": artifact.identity,
        "path": artifact.path,
        "backtest": {"symbols": sorted(scope.symbols.values()), "start": scope.start, "end": scope.end} if scope else None,
        "datasets": [
            {
                "version_id": version.version_id,
                **version.contents.model_dump(
                    mode="json",
                    include={"dataset_id", "record_type", "knowledge_basis", "source_ids", "price_basis", "scope", "coverage"},
                ),
            }
            for version in bundle.datasets
        ],
    }
