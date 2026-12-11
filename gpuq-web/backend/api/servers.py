import base64

from flask import Blueprint, jsonify, request
from models import Server, db
from ssh_manager import ssh_manager
from gpu_attribution import attach_gpuq_attribution
from portability import serialize_path_mappings

bp = Blueprint("servers", __name__, url_prefix="/api/servers")


@bp.route("", methods=["GET"])
def list_servers():
    servers = Server.query.order_by(Server.name).all()
    return jsonify([s.to_dict() for s in servers])


@bp.route("", methods=["POST"])
def add_server():
    data = request.json
    if not data or not data.get("name") or not data.get("host") or not data.get("username"):
        return jsonify({"error": "name, host, username required"}), 400

    if Server.query.filter_by(name=data["name"]).first():
        return jsonify({"error": f"Server '{data['name']}' already exists"}), 409

    password_enc = ""
    if data.get("password"):
        password_enc = base64.b64encode(data["password"].encode()).decode()
    jump_password_enc = ""
    if data.get("jump_password"):
        jump_password_enc = base64.b64encode(data["jump_password"].encode()).decode()

    try:
        path_mappings = serialize_path_mappings(data.get("path_mappings", "{}"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    server = Server(
        name=data["name"],
        host=data["host"],
        port=data.get("port", 22),
        username=data["username"],
        auth_type=data.get("auth_type", "key"),
        password_enc=password_enc,
        jump_host=data.get("jump_host", ""),
        jump_port=data.get("jump_port", 22),
        jump_username=data.get("jump_username", ""),
        jump_auth_type=data.get("jump_auth_type", "key"),
        jump_password_enc=jump_password_enc,
        conda_path=data.get("conda_path", ""),
        gpu_count=data.get("gpu_count", 0),
        schedule_enabled=bool(data.get("schedule_enabled", True)),
        labels=data.get("labels", ""),
        shared_pack_dir=data.get("shared_pack_dir", ""),
        path_mappings=path_mappings,
    )
    db.session.add(server)
    db.session.commit()
    return jsonify(server.to_dict()), 201


@bp.route("/<int:server_id>", methods=["PUT"])
def update_server(server_id):
    server = Server.query.get_or_404(server_id)
    data = request.json
    if not data:
        return jsonify({"error": "no data"}), 400

    old_name=server.name
    connection_fields={"name","host","port","username","auth_type","jump_host","jump_port","jump_username","jump_auth_type"}
    reconnect=any(k in data and data[k]!=getattr(server,k) for k in connection_fields) or bool({"password","jump_password"} & data.keys())
    if "path_mappings" in data:
        try:
            data["path_mappings"] = serialize_path_mappings(data["path_mappings"])
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    for field in (
        "name", "host", "port", "username", "auth_type", "conda_path", "gpu_count",
        "jump_host", "jump_port", "jump_username", "jump_auth_type",
        "schedule_enabled", "labels", "shared_pack_dir", "path_mappings",
    ):
        if field in data:
            setattr(server, field, data[field])

    if "password" in data:
        server.password_enc = base64.b64encode(data["password"].encode()).decode() if data["password"] else ""
    if "jump_password" in data:
        server.jump_password_enc = base64.b64encode(data["jump_password"].encode()).decode() if data["jump_password"] else ""

    db.session.commit()
    if reconnect:
        ssh_manager.invalidate(old_name)
    return jsonify(server.to_dict())


@bp.route("/<int:server_id>", methods=["DELETE"])
def delete_server(server_id):
    server = Server.query.get_or_404(server_id)
    name = server.name
    db.session.delete(server)
    db.session.commit()
    ssh_manager.invalidate(name)
    return jsonify({"ok": True})


@bp.route("/<int:server_id>/test", methods=["POST"])
def test_connection(server_id):
    server = Server.query.get_or_404(server_id)
    ok, msg = ssh_manager.test_connection(server)
    if ok:
        server.status = "online"
        server.last_seen = db.func.now()
    else:
        server.status = "offline"
    db.session.commit()
    return jsonify({"ok": ok, "message": msg})


@bp.route("/<int:server_id>/gpu", methods=["GET"])
def get_gpu(server_id):
    server = Server.query.get_or_404(server_id)
    try:
        metrics = attach_gpuq_attribution(server.name, ssh_manager.get_gpu_metrics_with_processes(server))
        server.status = "online"
        server.last_seen = db.func.now()
        db.session.commit()
        return jsonify(metrics)
    except Exception as e:
        server.status = "offline"
        db.session.commit()
        return jsonify({"error": str(e)}), 502
