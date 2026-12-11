"""WebSocket handlers for real-time log streaming."""

import shlex
from flask import current_app
import threading
import time

from flask_socketio import emit, join_room, leave_room
from models import Job, JobStatus, Server
from ssh_manager import ssh_manager


# Track which jobs are being streamed
_stream_jobs: dict[int, dict] = {}
_lock = threading.Lock()


def register_handlers(socketio):
    @socketio.on("subscribe_job")
    def handle_subscribe(data):
        job_id = data.get("job_id")
        if not job_id:
            return
        room = f"job_{job_id}"
        join_room(room)
        emit("subscribed", {"job_id": job_id})

        # Start streaming if not already
        with _lock:
            if job_id not in _stream_jobs:
                _stream_jobs[job_id] = {"offset": 0, "active": True}
                socketio.start_background_task(
                    target=_stream_in_context,
                    app=current_app._get_current_object(),
                    socketio=socketio,
                    job_id=job_id,
                )

    @socketio.on("unsubscribe_job")
    def handle_unsubscribe(data):
        job_id = data.get("job_id")
        if not job_id:
            return
        room = f"job_{job_id}"
        leave_room(room)
        with _lock:
            if job_id in _stream_jobs:
                _stream_jobs[job_id]["active"] = False


def _stream_in_context(app,socketio,job_id):
    with app.app_context():
        _stream_log(socketio,job_id)


def _stream_log(socketio, job_id):
    """Background task: poll remote log file and push new lines via WebSocket."""
    # Initial offset: start from current end (we already loaded existing logs)
    with _lock:
        state = _stream_jobs.get(job_id)
        if not state:
            return
        state["offset"] = -1  # -1 means "read from end on first poll"

    while True:
        with _lock:
            state = _stream_jobs.get(job_id)
            if not state or not state["active"]:
                _stream_jobs.pop(job_id, None)
                return

        # Get job info
        from app import create_app
        from models import db

        try:
            db.session.remove()
            job = db.session.get(Job,job_id)
            if not job or job.status != JobStatus.RUNNING:
                # Job finished, send final log fetch then stop
                _cleanup_stream(socketio, job_id)
                return

            server = Server.query.filter_by(name=job.server_name).first()
            if not server or not job.log_path:
                _cleanup_stream(socketio, job_id)
                return

            # Read new lines from remote log
            new_lines = _read_new_lines(server, job.log_path, state["offset"])
            if new_lines:
                state["offset"] = new_lines["offset"]
                for line in new_lines["lines"]:
                    socketio.emit("log_line", {"job_id": job_id, "line": line + "\n"}, room=f"job_{job_id}")

            # Check if job finished
            if job.status != JobStatus.RUNNING:
                _cleanup_stream(socketio, job_id)
                return

        except Exception as e:
            pass  # Keep trying

        time.sleep(3)


def _read_new_lines(server, log_path, current_offset):
    """Read new lines from remote log file since current_offset."""
    try:
        if current_offset == -1:
            # First poll: get file size as starting offset
            code, out, _ = ssh_manager.execute(server, f"wc -c < {shlex.quote(log_path)}", timeout=10)
            if code == 0:
                size = int(out.strip())
                return {"offset": size, "lines": []}
            return None

        # Read from current offset
        code, out, _ = ssh_manager.execute(
            server,
            f"tail -c +{current_offset + 1} -- {shlex.quote(log_path)}",
            timeout=10,
        )
        if code != 0:
            return None

        content = out
        if not content:
            return {"offset": current_offset, "lines": []}

        lines = content.splitlines()
        new_offset = current_offset + len(content.encode("utf-8"))

        # Filter out empty trailing line if content doesn't end with newline
        if lines and not content.endswith("\n"):
            # Last line might be incomplete, don't emit it yet
            new_offset -= len(lines[-1].encode("utf-8"))
            lines = lines[:-1]

        return {"offset": new_offset, "lines": lines}
    except Exception:
        return None


def _cleanup_stream(socketio, job_id):
    """Job finished - send final logs then stop streaming."""
    with _lock:
        _stream_jobs.pop(job_id, None)
    socketio.emit("job_finished", {"job_id": job_id}, room=f"job_{job_id}")
