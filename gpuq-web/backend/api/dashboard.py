from flask import Blueprint, current_app, jsonify
from models import Server, Job, JobStatus, GPUMetric, db
from ssh_manager import ssh_manager
from gpu_attribution import attach_gpuq_attribution

bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@bp.route("", methods=["GET"])
def dashboard():
    """Dashboard summary: servers, GPU status, job counts."""
    inventory = current_app.extensions["resource_inventory"]
    snapshots = inventory.dashboard_samples()
    if not snapshots and not inventory.polling and not inventory.readiness()["generation"]:
        inventory.refresh_all()
        snapshots = inventory.dashboard_samples()
    by_name = {item["server"]: item for item in snapshots}
    servers = Server.query.all()
    server_data = []
    for s in servers:
        snapshot = by_name.get(s.name, {})
        server_data.append({
            "server": {**s.to_dict(), "status": ("offline" if snapshot.get("confirmed_offline") else snapshot.get("status", s.status))},
            "initializing": not bool(snapshot),
            "historical": snapshot.get("historical", True),
            "gpus": snapshot.get("gpus", []),
            "collected_at": snapshot.get("collected_at"),
            "stale": snapshot.get("delayed", False),
        })

    # Job counts
    counts = {}
    for status in JobStatus:
        counts[status.value] = Job.query.filter_by(status=status.value).count()

    recent_jobs = Job.query.order_by(Job.id.desc()).limit(20).all()

    return jsonify({
        "servers": server_data,
        "job_counts": counts,
        "total_jobs": Job.query.count(),
        "recent_jobs": [j.to_dict() for j in recent_jobs],
    })
