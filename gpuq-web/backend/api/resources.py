import shlex
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, current_app, jsonify, request

from models import Server
from portability import resolve_server_command, resolve_server_path
from ssh_manager import ssh_manager


bp = Blueprint("resources", __name__, url_prefix="/api/resources")


def _names(raw: str) -> set[str]:
    return {item.strip() for item in (raw or "").split(",") if item.strip()}


@bp.route("", methods=["GET"])
def list_resources():
    inventory = current_app.extensions["resource_inventory"]
    fresh = request.args.get("fresh", "0").lower() in ("1", "true", "yes")
    snapshot = inventory.refresh_all() if fresh or not inventory.snapshot() else inventory.snapshot()
    return jsonify({"servers": snapshot, "cached": not fresh})


@bp.route("/refresh", methods=["POST"])
def refresh_resources():
    inventory = current_app.extensions["resource_inventory"]
    return jsonify({"servers": inventory.refresh_all(), "cached": False})


@bp.route("/readiness", methods=["GET"])
def resource_readiness():
    inventory = current_app.extensions["resource_inventory"]
    payload = inventory.readiness()
    return jsonify(payload), 200 if payload["ready"] else 202


@bp.route("/recommend", methods=["GET"])
def recommend_resources():
    inventory = current_app.extensions["resource_inventory"]
    if not inventory.snapshot():
        inventory.refresh_all()
    candidates = inventory.recommend(
        gpu_count=max(1, request.args.get("gpu_count", 1, type=int)),
        gpu_type=request.args.get("gpu_type", ""),
        min_gpu_memory_mb=max(0, request.args.get("min_gpu_memory_mb", 0, type=int)),
        allowed_servers=_names(request.args.get("allowed_servers", "")) or None,
        excluded_servers=_names(request.args.get("excluded_servers", "")) or None,
        require_contiguous=request.args.get("require_contiguous", "0").lower() in ("1", "true", "yes"),
    )
    return jsonify({"candidates": candidates, "count": len(candidates)})


@bp.route("/preflight", methods=["GET"])
def preflight_workspace():
    cwd = request.args.get("cwd", "").strip()
    if not cwd or not cwd.startswith("/"):
        return jsonify({"error": "cwd must be an absolute path"}), 400
    command = request.args.get("command", "")
    requested = _names(request.args.get("servers", ""))
    query = Server.query.order_by(Server.name)
    if requested:
        query = query.filter(Server.name.in_(requested))
    servers = query.all()

    def probe(server):
        mapped_cwd = resolve_server_path(server, cwd)
        mapped_command = resolve_server_command(server, command)
        try:
            code, _, err = ssh_manager.execute(server, f"test -d {shlex.quote(mapped_cwd)}", timeout=10)
            available = code == 0
            message = "" if available else (err.strip() or "directory does not exist")
        except Exception as exc:
            available = False
            message = str(exc)
        return {
            "server": server.name,
            "schedule_enabled": bool(server.schedule_enabled),
            "cwd": mapped_cwd,
            "cwd_available": available,
            "command_changed": mapped_command != command,
            "mapped_command": mapped_command,
            "message": message,
        }

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(servers)))) as executor:
        results = list(executor.map(probe, servers))
    return jsonify({"canonical_cwd": cwd, "servers": results})


@bp.route("/audit-storage", methods=["GET"])
def audit_host_storage():
    """Run a fixed, read-only disk-usage audit on one configured host."""
    server_name = request.args.get("server", "").strip()
    server = Server.query.filter_by(name=server_name).first()
    if not server:
        return jsonify({"error": f"server '{server_name}' not found"}), 404
    path = request.args.get("path", "/").strip()
    excludes = request.args.getlist("exclude")
    max_depth = min(3, max(0, request.args.get("max_depth", 1, type=int)))
    limit = min(50, max(1, request.args.get("limit", 20, type=int)))
    if not path.startswith("/") or any(not item.startswith("/") for item in excludes):
        return jsonify({"error": "path and excludes must be absolute paths"}), 400
    if any("\n" in item or "\r" in item for item in [path, *excludes]):
        return jsonify({"error": "paths cannot contain newlines"}), 400

    remote_path = resolve_server_path(server, path)
    remote_excludes = [resolve_server_path(server, item) for item in excludes]
    exclude_args = " ".join(f"--exclude={shlex.quote(item)}" for item in remote_excludes)
    command = (
        f"timeout 45 du -x -B1 --max-depth={max_depth} {exclude_args} "
        f"-- {shlex.quote(remote_path)} 2>/dev/null | sort -nr | head -n {limit}"
    )
    try:
        code, out, err = ssh_manager.execute(server, command, timeout=50)
    except Exception as exc:
        return jsonify({"error": f"storage audit failed: {exc}"}), 502
    if code not in (0, 124) and not out:
        return jsonify({"error": f"storage audit failed: {err.strip() or f'exit {code}'}"}), 502
    entries = []
    for line in out.splitlines():
        size, separator, item_path = line.partition("\t")
        if separator and size.isdigit():
            entries.append({"bytes": int(size), "path": item_path})
    return jsonify({
        "server": server.name,
        "path": remote_path,
        "excluded": remote_excludes,
        "truncated": code == 124,
        "entries": entries,
    })
