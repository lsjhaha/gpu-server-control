"""Project the submitted matrix onto two axes without conflating stages or repeats."""
from itertools import product
import math


def axis_names(plan):
    dimensions = list(plan.get("matrix", {}))
    view = plan.get("progress_view", {})
    row = view.get("row", dimensions[0] if dimensions else None)
    column = view.get("column", next((key for key in dimensions if key != row), None))
    return row, column


def validate_progress(plan):
    view = plan.get("progress_view", {})
    if not isinstance(view, dict) or set(view) - {"row", "column"}:
        raise ValueError("progress_view accepts row and column matrix dimensions")
    dims = plan.get("matrix", {})
    if any(not isinstance(key, str) or key not in dims for key in view.values()):
        raise ValueError("unknown progress_view dimension")
    row, column = axis_names(plan)
    if column and row == column:
        raise ValueError("progress_view axes must be distinct")
    for stage in plan["stages"].values():
        rule = stage.get("progress", {})
        if not isinstance(rule, dict) or set(rule) - {"unit","tag","read","total","total_tag"}:
            raise ValueError("invalid stage progress rule")
        for key in ("unit","tag","total_tag"):
            if key in rule and not (isinstance(rule[key],str) and 0 < len(rule[key].strip()) <= 256):
                raise ValueError("expected nonempty progress "+key)
        if rule.get("read","value") not in ("value","step") or ("read" in rule and "tag" not in rule):
            raise ValueError("progress.read requires a tag and value or step")
        if "total" in rule and (type(rule["total"]) not in (int,float) or not math.isfinite(rule["total"]) or rule["total"]<=0 or "total_tag" in rule):
            raise ValueError("choose a positive progress.total or total_tag")


def measurement(stage, job, rule, results=None):
    if results is None:
        results = stage.results or {}
    metrics = results.get("metrics", {})
    current = None
    total = rule.get("total", 100 if rule.get("unit") == "%" else None)
    if "total_tag" in rule:
        total = metrics.get(rule["total_tag"])
    if "tag" in rule:
        tag = rule["tag"]
        points = results.get("series", {}).get(tag, [])
        if rule.get("read") == "step":
            current = points[-1][0] if points else None
        else:
            current = metrics.get(tag, points[-1][1] if points else None)
    elif job:
        if job.progress_observed or job.progress_current:
            current = job.progress_current
        if "total_tag" not in rule and total is None and job.progress_total:
            total = job.progress_total
    return {"current":current, "total":total, "unit":rule.get("unit","")}


def build_grid(plan, stages):
    """Use variant indices, not text labels, to keep repeated seeds distinct."""
    dims = plan.get("matrix", {})
    names = list(dims)
    row_axis, col_axis = axis_names(plan)
    rest = [n for n in names if n not in (row_axis, col_axis)]
    phases = list(plan.get("stages", {})) or list(dict.fromkeys(s["name"] for s in stages))
    coordinates = list(product(*(range(len(dims[n])) for n in names)))
    by_variant = {(s["variant"], s["name"]):s for s in stages}
    sheet_map = {}
    for variant, indices in enumerate(coordinates):
        position = dict(zip(names, indices))
        for phase in phases:
            indices_rest = tuple(position[n] for n in rest)
            key = (phase if col_axis else None, indices_rest)
            if key not in sheet_map:
                columns = dims[col_axis] if col_axis else phases
                rows = dims[row_axis] if row_axis else [plan.get("experiment","")]
                sheet_map[key] = {
                    "stage":key[0], "slice":{n:dims[n][position[n]] for n in rest},
                    "columns":columns, "rows":[{"label":label,"cells":[None]*len(columns),"done":0} for label in rows],
                }
            sheet = sheet_map[key]
            row = sheet["rows"][position[row_axis] if row_axis else 0]
            col = position[col_axis] if col_axis else phases.index(phase)
            stage = by_variant.get((variant, phase))
            if stage is not None:
                row["cells"][col] = stage["id"]
                row["done"] += int(stage["state"] == "completed")
    excluded = {s["id"] for s in stages if s.get("applicable") is False}
    for sheet in sheet_map.values():
        for row in sheet["rows"]:
            row["applicable"] = sum(cell not in excluded for cell in row["cells"])
        sheet["applicable"] = sum(r["applicable"] for r in sheet["rows"])
        sheet["excluded"] = len(sheet["rows"])*len(sheet["columns"])-sheet["applicable"]
        sheet["applicable_rows"] = sum(r["applicable"]>0 for r in sheet["rows"])
        sheet["complete_rows"] = sum(0 < r["applicable"] == r["done"] for r in sheet["rows"])
        sheet["complete_cells"] = sum(r["done"] for r in sheet["rows"])
    return {"row":row_axis or "实验","column":col_axis or "阶段","row_is_dimension":bool(row_axis),"column_is_dimension":bool(col_axis),"sheets":list(sheet_map.values())}
