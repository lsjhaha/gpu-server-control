"""Verified Conda environment migration through cross-host shared storage."""

import json
import os
import posixpath
import re
import shlex
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from flask import Blueprint, current_app, jsonify, request
from models import CondaMigration, Server, db
from portability import resolve_server_path
from ssh_manager import ssh_manager

bp = Blueprint("conda", __name__, url_prefix="/api/conda")

from config import DATA_DIR, MODE

PACK_DIR = str(DATA_DIR / "conda-packs")


def _pack_dir_for_server(server):
    """Return the same shared storage path as seen from this server."""
    if getattr(server, "shared_pack_dir", ""):
        return server.shared_pack_dir
    return resolve_server_path(server, PACK_DIR)


def _local_pack_dir():
    """Select a configured shared archive path visible to the API host."""
    local_paths = []
    other_paths = []
    for server in Server.query.order_by(Server.name).all():
        pack_dir = (getattr(server, "shared_pack_dir", "") or "").strip()
        if not pack_dir:
            continue
        if server.name == "localhost" or server.host in ("localhost", "127.0.0.1", "::1"):
            local_paths.append(pack_dir)
        else:
            other_paths.append(pack_dir)

    candidates = list(dict.fromkeys(local_paths + other_paths + [PACK_DIR]))
    return next((path for path in candidates if os.path.isdir(path)), candidates[0])


def _get_server(server_name: str):
    server = Server.query.filter_by(name=server_name).first()
    if not server:
        return None, jsonify({"error": f"Server '{server_name}' not found"}), 404
    return server, None, None


def _find_conda_path(server):
    """Find conda executable path on remote server."""
    conda_path = server.conda_path or ""
    if conda_path:
        # conda_path might be like /opt/conda or /opt/conda/bin/conda
        if conda_path.endswith("/conda") or conda_path.endswith("/conda.sh"):
            return conda_path.replace("/etc/profile.d/conda.sh", "/bin/conda")
        return conda_path.rstrip("/") + "/bin/conda"
    # Auto-detect
    for candidate in [
        "/opt/conda/bin/conda",
        "/usr/local/bin/conda",
    ]:
        code, out, _ = ssh_manager.execute(server, f"test -x {candidate} && echo found", timeout=5)
        if "found" in out:
            return candidate
    return "conda"  # hope it's in PATH


def _list_envs(server, conda_bin):
    cmd = f"{shlex.quote(conda_bin)} env list 2>/dev/null | grep -v '^#' | grep -v '^$'"
    code, out, err = ssh_manager.execute(server, cmd, timeout=15)
    envs = []
    for line in out.strip().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            name = parts[0]
            path = parts[-1]
            envs.append({"name": name, "path": path})
    return envs


def _resolve_env_path(server, conda_bin, env_name):
    envs = _list_envs(server, conda_bin)
    for env in envs:
        if env["name"] == env_name or env["path"] == env_name:
            return env["path"]
    return ""


def _get_conda_pack_launcher(server, conda_bin):
    """Return a working conda-pack launcher from the Conda base environment.

    conda-pack does not need to be installed inside the environment being
    archived. Using the base interpreter also avoids stale entry-point scripts
    in target environments and avoids modifying large, actively used envs.
    """
    quoted_conda = shlex.quote(conda_bin)
    code, out, err = ssh_manager.execute(
        server, f"{quoted_conda} info --base 2>/dev/null", timeout=15
    )
    conda_base = out.strip().splitlines()[-1] if out.strip() else ""
    if code != 0 or not conda_base:
        raise RuntimeError(f"Cannot determine Conda base path: {err or out}")

    pack_executable = f"{conda_base.rstrip('/')}/bin/conda-pack"
    launcher = shlex.quote(pack_executable)
    code, _, _ = ssh_manager.execute(server, f"{launcher} --version", timeout=15)
    if code == 0:
        return launcher

    install_cmd = f"{quoted_conda} install -n base -c conda-forge conda-pack -y"
    code, out, err = ssh_manager.execute(server, install_cmd, timeout=300)
    if code != 0:
        raise RuntimeError(f"Failed to install conda-pack in base: {err or out}")

    code, out, err = ssh_manager.execute(server, f"{launcher} --version", timeout=15)
    if code != 0:
        raise RuntimeError(f"conda-pack is unavailable after installation: {err or out}")
    return launcher


def list_server_envs(server):
    conda_bin = _find_conda_path(server)
    return _list_envs(server, conda_bin)


def inspect_environment_path(server, env_path: str, verify_imports: str = "") -> dict:
    imports = [item.strip() for item in verify_imports.split(",") if item.strip()]
    invalid = [item for item in imports if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", item)]
    if invalid:
        raise RuntimeError(f"Invalid import names: {invalid}")
    probe = """
import hashlib, importlib.metadata as md, json, platform
packages = sorted((d.metadata.get("Name", "").lower(), d.version) for d in md.distributions())
payload = {
    "python": platform.python_version(),
    "architecture": platform.machine(),
    "libc": platform.libc_ver(),
    "packages": packages,
}
fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
summary = {
    "fingerprint": fingerprint,
    "python": payload["python"],
    "architecture": payload["architecture"],
    "libc": payload["libc"],
    "package_count": len(packages),
}
try:
    import torch
    summary.update(torch=torch.__version__, torch_cuda=torch.version.cuda, cudnn=torch.backends.cudnn.version())
except Exception as exc:
    summary["torch_error"] = type(exc).__name__ + ": " + str(exc)
print(json.dumps(summary, sort_keys=True))
"""
    if imports:
        probe += "\n" + "\n".join(f"import {item}" for item in imports)
    python_bin = f"{env_path.rstrip('/')}/bin/python"
    command = f"test -x {shlex.quote(python_bin)} && {shlex.quote(python_bin)} -c {shlex.quote(probe)}"
    code, out, err = ssh_manager.execute(server, command, timeout=180)
    if code != 0:
        raise RuntimeError(f"Environment verification failed on {server.name}: {err or out}")
    lines = [line for line in out.splitlines() if line.strip()]
    try:
        details = json.loads(lines[0])
    except (IndexError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid environment probe output on {server.name}: {out or err}") from exc
    details["path"] = env_path
    details["verification"] = "\n".join(lines)
    return details


def inspect_environment(server, env_name: str, verify_imports: str = "") -> dict:
    conda_bin = _find_conda_path(server)
    env_path = _resolve_env_path(server, conda_bin, env_name)
    if not env_path:
        raise RuntimeError(f"Environment '{env_name}' not found on {server.name}")
    details = inspect_environment_path(server, env_path, verify_imports=verify_imports)
    details["name"] = env_name
    return details


def pack_storage_status(server) -> dict:
    pack_dir = _pack_dir_for_server(server)
    command = (
        f"test -d {shlex.quote(pack_dir)} && "
        f"test -r {shlex.quote(pack_dir)} && "
        f"test -w {shlex.quote(pack_dir)} && "
        f"df -Pk {shlex.quote(pack_dir)} | tail -1 | awk '{{print $4}}'"
    )
    code, out, err = ssh_manager.execute(server, command, timeout=15)
    free_kb = int(out.strip().splitlines()[-1]) if code == 0 and out.strip().splitlines()[-1].isdigit() else 0
    return {
        "path": pack_dir,
        "readable": code == 0,
        "writable": code == 0,
        "free_kb": free_kb,
        "message": "" if code == 0 else (err.strip() or "archive directory is not readable and writable"),
    }


def pack_environment(server, env_name: str) -> dict:
    conda_bin = _find_conda_path(server)
    env_path = _resolve_env_path(server, conda_bin, env_name)
    if not env_path:
        raise RuntimeError(f"Environment '{env_name}' not found on {server.name}")
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    safe_name = re.sub(r"[^a-zA-Z0-9_-]", "_", env_name)
    archive_name = f"{safe_name}_{server.name}_{timestamp}_{uuid.uuid4().hex[:10]}.tar.gz"
    pack_dir = _pack_dir_for_server(server)
    archive_path = f"{pack_dir}/{archive_name}"
    partial_path = f"{archive_path}.partial"
    code, out, err = ssh_manager.execute(
        server,
        f"mkdir -p {shlex.quote(pack_dir)} && test -w {shlex.quote(pack_dir)} && "
        f"du -sk {shlex.quote(env_path)} | awk '{{print $1}}' && "
        f"df -Pk {shlex.quote(pack_dir)} | tail -1 | awk '{{print $4}}'",
        timeout=120,
    )
    values = [int(line) for line in out.splitlines() if line.strip().isdigit()]
    if code != 0 or len(values) < 2:
        raise RuntimeError(f"Conda archive directory is not writable on {server.name}: {pack_dir}: {err or out}")
    env_size_kb, free_kb = values[-2], values[-1]
    required_kb = env_size_kb + 1024 * 1024
    if free_kb < required_kb:
        raise RuntimeError(
            f"Insufficient archive storage on {server.name}: need {required_kb} KB, have {free_kb} KB"
        )
    details = inspect_environment_path(server, env_path)
    pack_launcher = _get_conda_pack_launcher(server, conda_bin)
    pack_cmd = (
        f"TMPDIR={shlex.quote(pack_dir)} {pack_launcher} -p {shlex.quote(env_path)} "
        # Atomic staging uses a .partial suffix, so conda-pack cannot infer
        # compression from the filename. Keep format explicit.
        f"-o {shlex.quote(partial_path)} --format tar.gz --compress-level 1"
    )
    code, out, err = ssh_manager.execute(server, pack_cmd, timeout=3600)
    if code != 0:
        ssh_manager.execute(server, f"rm -f -- {shlex.quote(partial_path)}", timeout=30)
        raise RuntimeError(f"conda pack failed: {err or out}")
    finalize = (
        f"set -e; sha256sum {shlex.quote(partial_path)} | awk '{{print $1}}'; "
        f"stat -Lc '%s' {shlex.quote(partial_path)}; "
        # Source/target SSH users differ (root on A100, research user on A40).
        # The configured shared archive directory controls access; publish a
        # readable package so the target can verify and unpack it.
        f"chmod a+r {shlex.quote(partial_path)}; "
        f"mv {shlex.quote(partial_path)} {shlex.quote(archive_path)}"
    )
    code, out, err = ssh_manager.execute(server, finalize, timeout=3600)
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if code != 0 or len(lines) < 2 or not re.fullmatch(r"[0-9a-f]{64}", lines[0]):
        ssh_manager.execute(server, f"rm -f -- {shlex.quote(partial_path)}", timeout=30)
        raise RuntimeError(f"Failed to finalize Conda archive: {err or out}")
    return {
        "archive": archive_name,
        "path": archive_path,
        "env_path": env_path,
        "fingerprint": details["fingerprint"],
        "manifest": json.dumps(details, sort_keys=True),
        "sha256": lines[0],
        "archive_size": int(lines[1]),
        "env_size_kb": env_size_kb,
    }


def unpack_environment(
    server,
    archive_name: str,
    target_path: str = "",
    env_name: str = "",
    verify_imports: str = "",
    expected_sha256: str = "",
    expected_fingerprint: str = "",
    archive_size: int = 0,
    env_size_kb: int = 0,
) -> dict:
    if posixpath.basename(archive_name) != archive_name or not re.fullmatch(r"[A-Za-z0-9_.-]+\.tar\.gz", archive_name):
        raise RuntimeError("Invalid archive name")
    archive_path = f"{_pack_dir_for_server(server)}/{archive_name}"
    conda_bin = _find_conda_path(server)
    if not target_path:
        code, out, err = ssh_manager.execute(
            server, f"{shlex.quote(conda_bin)} info --base 2>/dev/null", timeout=10
        )
        conda_base = out.strip().splitlines()[-1] if out.strip() else ""
        if code != 0 or not conda_base:
            raise RuntimeError(f"Cannot determine conda base path: {err or out}")
        safe_env = re.sub(r"[^a-zA-Z0-9_-]", "_", env_name or archive_name.removesuffix(".tar.gz"))
        suffix = f"-{expected_fingerprint[:12]}" if expected_fingerprint else ""
        target_path = f"{conda_base}/envs/gpuq-{safe_env}{suffix}"

    quoted_target = shlex.quote(target_path)
    quoted_archive = shlex.quote(archive_path)
    check_cmd = (
        f"set -e; test -r {quoted_archive}; "
        f"stat -Lc '%s' {quoted_archive}; sha256sum {quoted_archive} | awk '{{print $1}}'"
    )
    code, out, err = ssh_manager.execute(server, check_cmd, timeout=3600)
    lines = [line.strip() for line in out.splitlines() if line.strip()]
    if code != 0 or len(lines) < 2:
        raise RuntimeError(f"Archive is unavailable on {server.name}: {err or out}")
    actual_size, actual_sha256 = int(lines[0]), lines[1]
    if archive_size and actual_size != int(archive_size):
        raise RuntimeError(f"Archive size mismatch: expected {archive_size}, got {actual_size}")
    if expected_sha256 and actual_sha256 != expected_sha256:
        raise RuntimeError(f"Archive checksum mismatch: expected {expected_sha256}, got {actual_sha256}")

    try:
        existing = inspect_environment_path(server, target_path, verify_imports=verify_imports)
    except RuntimeError:
        existing = None
    if existing:
        if not expected_fingerprint:
            raise RuntimeError(f"Target environment already exists and no expected fingerprint was provided: {target_path}")
        if expected_fingerprint and existing["fingerprint"] != expected_fingerprint:
            raise RuntimeError(f"Target environment already exists with a different fingerprint: {target_path}")
        return {"target_path": target_path, "verification": existing["verification"], "fingerprint": existing["fingerprint"], "reused": True}

    parent = posixpath.dirname(target_path)
    temp_path = f"{parent}/.gpuq-tmp-{uuid.uuid4().hex}"
    quoted_parent = shlex.quote(parent)
    quoted_temp = shlex.quote(temp_path)
    required_kb = max(int(env_size_kb or 0), int(actual_size / 1024) * 3) + 1024 * 1024
    preflight = (
        f"set -e; mkdir -p {quoted_parent}; test -w {quoted_parent}; "
        f"test ! -e {quoted_target}; test ! -e {quoted_temp}; "
        f"df -Pk {quoted_parent} | tail -1 | awk '{{print $4}}'"
    )
    code, out, err = ssh_manager.execute(server, preflight, timeout=30)
    free_lines = [int(line) for line in out.splitlines() if line.strip().isdigit()]
    if code != 0 or not free_lines:
        raise RuntimeError(f"Target directory is unavailable or not writable: {target_path}: {err or out}")
    if free_lines[-1] < required_kb:
        raise RuntimeError(f"Insufficient target storage on {server.name}: need {required_kb} KB, have {free_lines[-1]} KB")

    published = False
    try:
        conda_unpack_temp = shlex.quote(f"{temp_path}/bin/conda-unpack")
        unpack_cmd = (
            f"set -e; mkdir -m 700 {quoted_temp}; "
            f"tar -tzf {quoted_archive} | awk '$0 ~ /^\\// || $0 ~ /(^|\\/)\\.\\.(\\/|$)/ {{bad=1}} END {{exit bad}}'; "
            f"tar --no-same-owner -xzf {quoted_archive} -C {quoted_temp}; "
            f"test -x {conda_unpack_temp}"
        )
        code, out, err = ssh_manager.execute(server, unpack_cmd, timeout=3600)
        if code != 0:
            raise RuntimeError(f"Unpack failed: {err or out}")
        code, out, err = ssh_manager.execute(
            server,
            f"set -e; test ! -e {quoted_target}; mv {quoted_temp} {quoted_target}",
            timeout=120,
        )
        if code != 0:
            raise RuntimeError(f"Failed to publish environment atomically: {err or out}")
        published = True
        conda_unpack_target = shlex.quote(f"{target_path}/bin/conda-unpack")
        target_python = shlex.quote(f"{target_path}/bin/python")
        code, out, err = ssh_manager.execute(
            server,
            f"set -e; test -x {conda_unpack_target}; {target_python} {conda_unpack_target}",
            timeout=300,
        )
        if code != 0:
            raise RuntimeError(f"conda-unpack failed in final environment path: {err or out}")
        verified = inspect_environment_path(server, target_path, verify_imports=verify_imports)
        if expected_fingerprint and verified["fingerprint"] != expected_fingerprint:
            raise RuntimeError(
                f"Environment fingerprint mismatch after unpack: expected {expected_fingerprint}, got {verified['fingerprint']}"
            )
    except Exception:
        cleanup_path = quoted_target if published else quoted_temp
        ssh_manager.execute(server, f"rm -rf -- {cleanup_path}", timeout=120)
        raise
    return {
        "target_path": target_path,
        "verification": verified["verification"],
        "fingerprint": verified["fingerprint"],
        "reused": False,
    }


@bp.route("/list", methods=["GET"])
def list_envs():
    """List conda environments on a server."""
    server_name = request.args.get("server")
    if not server_name:
        return jsonify({"error": "server parameter required"}), 400

    server, err, code = _get_server(server_name)
    if err:
        return err, code

    envs = list_server_envs(server)

    return jsonify({"server": server_name, "envs": envs})


@bp.route("/pack", methods=["POST"])
def pack_env():
    """Pack a conda environment from a server to shared storage.

    Body: { "server": "gpu-a", "env_name": "myenv" }
    """
    data = request.json
    if not data or not data.get("server") or not data.get("env_name"):
        return jsonify({"error": "server and env_name required"}), 400

    server_name = data["server"]
    env_name = data["env_name"]

    server, err, code = _get_server(server_name)
    if err:
        return err, code

    try:
        result = pack_environment(server, env_name)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500

    return jsonify({
        "ok": True,
        "archive": result["archive"],
        "path": result["path"],
        "sha256": result["sha256"],
        "archive_size": result["archive_size"],
        "env_size_kb": result["env_size_kb"],
        "fingerprint": result["fingerprint"],
        "server": server_name,
        "env_name": env_name,
    })


@bp.route("/unpack", methods=["POST"])
def unpack_env():
    """Unpack a conda environment on a target server.

    Body: { "server": "gpu-b", "archive": "myenv_gpu-a.tar.gz", "target_path": "/opt/conda/envs/myenv" }
    """
    data = request.json
    if not data or not data.get("server") or not data.get("archive"):
        return jsonify({"error": "server and archive required"}), 400

    server_name = data["server"]
    archive_name = data["archive"]
    target_path = data.get("target_path", "")

    server, err, code = _get_server(server_name)
    if err:
        return err, code

    try:
        result = unpack_environment(
            server,
            archive_name,
            target_path=target_path,
            env_name=data.get("env_name", ""),
            verify_imports=data.get("verify_imports", ""),
            expected_sha256=data.get("expected_sha256", ""),
            expected_fingerprint=data.get("expected_fingerprint", ""),
            archive_size=int(data.get("archive_size", 0) or 0),
            env_size_kb=int(data.get("env_size_kb", 0) or 0),
        )
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 500

    return jsonify({
        "ok": True,
        "server": server_name,
        "target_path": result["target_path"],
        "archive": archive_name,
    })


@bp.route("/archives", methods=["GET"])
def list_archives():
    """List available conda pack archives in shared storage."""
    pack_dir = _local_pack_dir()
    archives = []
    if os.path.isdir(pack_dir):
        for f in sorted(os.listdir(pack_dir)):
            if f.endswith(".tar.gz"):
                path = os.path.join(pack_dir, f)
                stat = os.stat(path)
                archives.append({
                    "name": f,
                    "size_mb": round(stat.st_size / 1024 / 1024, 1),
                    "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(stat.st_mtime)),
                })
    if request.args.get("include_path", "").lower() in ("1", "true", "yes"):
        return jsonify({"path": pack_dir, "archives": archives})
    return jsonify(archives)


@bp.route("/storage", methods=["GET"])
def storage_status():
    servers = Server.query.order_by(Server.name).all()

    def probe(server):
        try:
            status = pack_storage_status(server)
        except Exception as exc:
            status = {
                "path": _pack_dir_for_server(server),
                "readable": False,
                "writable": False,
                "free_kb": 0,
                "message": str(exc),
            }
        status["server"] = server.name
        return status

    with ThreadPoolExecutor(max_workers=min(8, max(1, len(servers)))) as executor:
        results = list(executor.map(probe, servers))
    return jsonify({"servers": results})


@bp.route("/migrations", methods=["GET"])
def list_migrations():
    limit = min(200, max(1, request.args.get("limit", 50, type=int)))
    migrations = CondaMigration.query.order_by(CondaMigration.id.desc()).limit(limit).all()
    return jsonify([migration.to_dict() for migration in migrations])


@bp.route("/migrations/<int:migration_id>", methods=["GET"])
def get_migration(migration_id):
    return jsonify(CondaMigration.query.get_or_404(migration_id).to_dict())


@bp.route("/migrations", methods=["POST"])
def create_migration():
    data = request.json or {}
    target_name = data.get("target_server", "")
    env_name = data.get("env_name", "")
    if not target_name or not env_name:
        return jsonify({"error": "target_server and env_name required"}), 400
    target = Server.query.filter_by(name=target_name).first()
    if not target:
        return jsonify({"error": f"Target server {target_name!r} not found"}), 404

    manager = current_app.extensions["conda_manager"]
    source_name = data.get("source_server", "")
    if not source_name:
        return jsonify({"error": "source_server is required so the environment identity is explicit"}), 400
    source = Server.query.filter_by(name=source_name).first()
    if not source:
        return jsonify({"error": f"Source server {source_name!r} not found"}), 404
    try:
        source_details = manager.inspect_env(source, env_name, max_age=0)
        storage = pack_storage_status(source)
        if not storage["writable"]:
            return jsonify({"error": f"Source archive directory is not writable: {storage['path']}: {storage['message']}"}), 409
        migration = manager.submit(
            source.name,
            target.name,
            env_name,
            target_path=data.get("target_path", ""),
            verify_imports=data.get("verify_imports", ""),
            source_fingerprint=source_details["fingerprint"],
        )
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(migration.to_dict()), 202
