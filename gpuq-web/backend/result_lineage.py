"""Native TensorBoard runs for immutable, checkpoint-linked result snapshots."""
from collections import defaultdict
import re


def display_component(label, taken):
    base = re.sub(r"[/\\\x00-\x1f]", "_", label).strip(". ") or "实验"
    while len(base.encode()) > 220:
        base = base[:-1]
    name, ordinal = base, 1
    while name.casefold() in taken:
        ordinal += 1
        name = f"{base} · 同名设置 {ordinal}"
    taken.add(name.casefold())
    return name


def named_series(lineage, matrix, cells):
    if not isinstance(lineage, dict):
        raise ValueError("lineage must be an object")
    axis, settings = lineage.get("axis"), lineage.get("settings")
    if (not isinstance(axis, str) or not isinstance(lineage.get("task_axis"), str) or
            axis not in matrix or lineage.get("task_axis") not in matrix or
            axis == lineage.get("task_axis") or not isinstance(settings, dict) or
            set(settings) != set(matrix[axis])):
        raise ValueError("lineage settings must match the declared setting axis")
    names = {}
    taken = set()
    for key, setting in settings.items():
        if not isinstance(setting, dict) or not isinstance(setting.get("label"), str) or not setting["label"].strip():
            raise ValueError("expected a setting label")
        if not isinstance(setting.get("observations", {}),dict):
            raise ValueError("setting observations must be grouped by task")
        saved = setting.get("saved", {})
        if not isinstance(saved,dict) or not all(isinstance(steps,list) and all(type(step) is int and step>=0 for step in steps) for steps in saved.values()):
            raise ValueError("saved checkpoints must be nonnegative training steps grouped by config")
        if not isinstance(setting.get("configs",{}),dict):
            raise ValueError("expected configs grouped by folder")
        names[key] = setting["label"]

    allocated = {}
    runs = defaultdict(dict)
    owners = {}
    hashes = {}
    task_axis = lineage["task_axis"]
    for params, results in cells:
        key, task = params[axis], params[task_axis]
        # Seed, fold and any other axes stay distinct unless the producer has
        # already resolved them into one setting from checkpoint evidence.
        other = tuple((k,params[k]) for k in matrix if k not in (axis,task_axis))
        identity = key, other
        if identity not in allocated:
            label = " · ".join([names[key], *(f"{k}={v}" for k,v in other)])
            allocated[identity] = display_component(label, taken)
        name = allocated[identity]
        tags = runs[name]
        series = results.get("series", {})
        observations = settings[key].get("observations", {}).get(task, [])
        for point in observations:
            if not isinstance(point, dict) or not isinstance(point.get("step"), (int,float)):
                raise ValueError("checkpoint observations require a numeric step")
            step = point["step"]
            if "score" in point and not any([step,point["score"]] in points for points in series.values()):
                raise ValueError("checkpoint observation score must match a series point at its training step")
            digest = point.get("sha256")
            if digest and hashes.setdefault((name,step), digest) != digest:
                raise ValueError("conflicting checkpoints for one setting and step")
        for tag, points in series.items():
            if owners.setdefault((name,tag),task) != task:
                raise ValueError("tasks sharing a setting must use distinct task-qualified TensorBoard tags")
            dest = tags.setdefault(tag, {})
            for step, value in points:
                if step in dest and dest[step] != value:
                    raise ValueError("conflicting values for a setting, tag and checkpoint step")
                dest[step] = value
    return {name:{tag:sorted(points.items()) for tag,points in tags.items()} for name,tags in runs.items()}
