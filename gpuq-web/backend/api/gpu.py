import datetime as dt
from flask import Blueprint, current_app, jsonify, request
from models import Server, GPUMetric
from ssh_manager import ssh_manager
from gpu_attribution import attach_gpuq_attribution
from api.settings import effective_scheduler_policy, load_settings

bp = Blueprint("gpu", __name__, url_prefix="/api/gpu")
gpus_bp = Blueprint("gpus", __name__, url_prefix="/api/gpus")


def _parse_server_filter(raw: str) -> set[str]:
    return {item.strip() for item in (raw or "").split(",") if item.strip()}


def build_available_gpus_payload(inventory, app_config, *, gpu_type="", servers_filter=None, min_memory_mb=0, refresh=False):
    snapshot = inventory.refresh_all() if refresh or not inventory.snapshot() else inventory.snapshot()
    policy = effective_scheduler_policy(load_settings(), app_config)
    type_needle = (gpu_type or "").strip().lower()
    allowed = set(servers_filter or set())
    min_mem = max(0, int(min_memory_mb or 0))

    server_rows = []
    flat_gpus = []
    by_type: dict[str, int] = {}

    for item in snapshot:
        sname = item.get("server", "")
        if allowed and sname not in allowed:
            continue
        is_online = item.get("status") == "online" and not item.get("stale") and item.get("schedule_enabled", True)
        age = item.get("age_seconds", 0)
        avail_list = []
        if is_online:
            for gpu in item.get("gpus", []):
                if not gpu.get("schedulable"):
                    continue
                gname = gpu.get("name", "")
                if type_needle and type_needle not in gname.lower():
                    continue
                avail_mem = int(gpu.get("available_memory_mb", max(0, int(gpu.get("mem_total", 0)) - int(gpu.get("mem_used", 0)))))
                if avail_mem < min_mem:
                    continue
                entry = {
                    "server": sname,
                    "gpu_index": int(gpu["gpu_index"]),
                    "name": gname,
                    "mem_used_mb": int(gpu.get("mem_used", 0)),
                    "mem_total_mb": int(gpu.get("mem_total", 0)),
                    "available_memory_mb": avail_mem,
                    "util": int(gpu.get("util", 0)),
                    "idle_streak": int(gpu.get("idle_streak", 0)),
                    "age_seconds": age,
                }
                avail_list.append(entry)
                flat_gpus.append(entry)
                by_type[gname] = by_type.get(gname, 0) + 1
        server_rows.append({
            "server": sname,
            "status": item.get("status", "unknown"),
            "stale": bool(item.get("stale", False)),
            "schedule_enabled": bool(item.get("schedule_enabled", True)),
            "age_seconds": age,
            "available_count": len(avail_list),
            "free_gpu_indices": [g["gpu_index"] for g in avail_list],
            "available_gpus": avail_list,
        })

    return {
        "scheduler_mode": policy["scheduler_mode"],
        "effective_policy": {
            "resource_poll_interval_s": policy["resource_poll_interval_s"],
            "scheduler_poll_interval_s": policy["scheduler_poll_interval_s"],
            "admission_idle_streak_required": policy["admission_idle_streak_required"],
            "direct_lease_handoff": policy["direct_lease_handoff"],
            "offline_backoff_s": policy["offline_backoff_s"],
        },
        "collected_at": dt.datetime.utcnow().isoformat(),
        "total_available_gpus": len(flat_gpus),
        "by_type": by_type,
        "servers": server_rows,
        "gpus": flat_gpus,
    }


@gpus_bp.route("/available", methods=["GET"])
def list_available_gpus():
    """Return every currently free, schedulable GPU across the fleet for agents and automation."""
    inventory = current_app.extensions["resource_inventory"]
    refresh = request.args.get("refresh", "0").lower() in ("1", "true", "yes")
    payload = build_available_gpus_payload(
        inventory,
        current_app.config,
        gpu_type=request.args.get("gpu_type", ""),
        servers_filter=_parse_server_filter(request.args.get("server", "")),
        min_memory_mb=request.args.get("min_memory_mb", 0, type=int),
        refresh=refresh,
    )
    return jsonify(payload)


@bp.route("", methods=["GET"])
def all_gpu_status():
    """Backward-compatible GPU endpoint backed by the shared inventory."""
    inventory = current_app.extensions["resource_inventory"]
    result = inventory.snapshot() or inventory.refresh_all()
    return jsonify(result)


@bp.route("/history/<server_name>", methods=["GET"])
def gpu_history(server_name):
    """Get recent GPU metrics history for a server."""
    metrics = (
        GPUMetric.query
        .filter_by(server_name=server_name)
        .order_by(GPUMetric.timestamp.desc())
        .limit(50)
        .all()
    )
    return jsonify([m.to_dict() for m in metrics])
