"""Human-facing experiment identities; internal keys remain available for lookup."""
from string import Formatter


def stage_identity(plan, params):
    spec = plan.get("identity", {})
    if not isinstance(spec, dict) or set(spec) - {"setting", "config"}:
        raise ValueError("identity accepts setting and config templates")
    used = set()

    def render(value, fields):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("identity templates must be nonempty project names or paths")
        parts = []
        for literal, key, fmt, conversion in Formatter().parse(value):
            parts.append(literal)
            if key is not None:
                if key not in params or fmt or conversion:
                    raise ValueError("identity references an unknown matrix dimension or format")
                fields.add(key)
                parts.append(str(params[key]))
        return "".join(parts)

    name = render(spec["setting"], used) if "setting" in spec else plan["experiment"]
    lineage = (plan.get("snapshot") or {}).get("lineage")
    if lineage:
        key = lineage["axis"]
        name = lineage["settings"][params[key]]["label"]
        used.add(key)
    fields = [f"{key}={value}" for key, value in params.items() if key not in used]
    return {"setting": " · ".join([name, *fields]),
            "config": render(spec["config"], set()) if "config" in spec else ""}
