"""Expand the allowed workbench operations into an executable stage graph."""

from .local_snapshot_models import LOCAL_DAILY_STAGE, LocalDailyPlan


def stages(plan):
    if isinstance(plan, LocalDailyPlan):
        return {LOCAL_DAILY_STAGE: ("snapshot", None, ())}
    output = {}
    final = {
        node.node_id: node.node_id + (".snapshot" if node.capture else ".report")
        for node in plan.request.nodes
    }
    for item in plan.inputs:
        name = item.request.node_id
        parents = tuple(final[parent] for parent in item.request.depends_on)
        if item.preparation is not None:
            published = []
            for index, _ in enumerate(item.preparation.sources):
                source = f"{name}.sync_{index:02d}"
                publication = f"{name}.publish_{index:02d}"
                output[source] = ("sync", item, parents)
                output[publication] = ("publish", item, (source,))
                published.append(publication)
            output[name + ".snapshot"] = ("snapshot", item, tuple(published) or parents)
            if item.request.capture is not None:
                continue
            output[name + ".prepare"] = ("prepare", item, (name + ".snapshot",))
            parents = (name + ".prepare",)
        output[name + ".validate"] = ("validate", item, parents)
        output[name + ".execute"] = ("execute", item, (name + ".validate",))
        output[name + ".report"] = ("report", item, (name + ".execute",))
    return output
