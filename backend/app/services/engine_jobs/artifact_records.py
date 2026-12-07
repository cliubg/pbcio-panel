"""Host-owned published artifact records and their read-time integrity checks."""

from typing import Any, Literal

from app.snapshot_refs import DataDigest

from .record_format import FrozenRecord, JobRelativePath, record_fingerprint
from .storage import JobError


class ArtifactReference(FrozenRecord):
    kind: Literal[
        "validation", "result", "study", "report", "pipeline", "source", "dataset", "snapshot", "preparation",
    ]
    identity: DataDigest
    path: JobRelativePath


class ResearchReport(FrozenRecord):
    format: Literal["tsp-engine-report"] = "tsp-engine-report"
    version: Literal["1.0"] = "1.0"
    plan_id: DataDigest
    node_id: str
    execution: ArtifactReference
    summary: dict[str, Any]


class PipelineManifest(FrozenRecord):
    format: Literal["tsp-engine-pipeline"] = "tsp-engine-pipeline"
    version: Literal["1.0"] = "1.0"
    plan_id: DataDigest
    artifacts: dict[str, ArtifactReference]


def read_document(path, limit=16 * 1024**2):
    if path.stat().st_size > limit:
        raise JobError("RESOURCE_LIMIT", "任务制品文档超过大小限制")
    with path.open("rb") as source:
        content = source.read(limit + 1)
    if len(content) > limit:
        raise JobError("RESOURCE_LIMIT", "任务制品文档超过大小限制")
    return content


def checked_report(store, path, plan_id, stage, execution):
    report = ResearchReport.model_validate_json(read_document(path))
    if report.plan_id != plan_id or report.node_id != stage or report.execution.model_dump(mode="json") != execution:
        raise JobError("DATA_CONFLICT", "报告引用与执行结果不一致")
    reference = ArtifactReference(
        kind="report", identity=record_fingerprint(report), path=path.relative_to(store.root).as_posix(),
    )
    return report, reference


def read_published_report(store, job_id, node_id):
    plan = store.plan_document(job_id)
    try:
        report_nodes = {
            item["request"]["node_id"] for item in plan["inputs"] if not item["request"].get("capture")
        }
    except (AttributeError, KeyError, TypeError) as exc:
        raise JobError("ARTIFACT_CORRUPT", "研究计划无法读取报告节点") from exc
    if node_id not in report_nodes:
        raise JobError("NOT_FOUND", "研究节点不存在")
    stage = node_id + ".report"
    nodes = store.get(job_id)["nodes"]
    node = nodes.get(stage, {})
    if node.get("status") != "succeeded" or not node.get("attempts"):
        raise JobError("STATE_CONFLICT", "上游节点未完成")
    number = node["attempts"][-1].get("number")
    if type(number) is not int or not 1 <= number <= 10:
        raise JobError("STATE_CONFLICT", "无效的任务尝试")
    execution = nodes.get(node_id + ".execute", {}).get("artifact")
    path = store.path(f"jobs/{job_id}/{stage}/{number}/report.json")
    report, actual = checked_report(store, path, job_id, stage, execution)
    if actual.model_dump(mode="json") != node.get("artifact"):
        raise JobError("ARTIFACT_CORRUPT", "已发布的研究报告已改变")
    return report
