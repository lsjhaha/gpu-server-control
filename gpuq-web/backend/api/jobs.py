import datetime as dt
import json

from flask import Blueprint, current_app, jsonify, request
from sqlalchemy import or_, func
from models import Job, JobStatus, Server, Tag, job_tags, db
from ssh_manager import ssh_manager
from scheduler import admission_policy_from_settings, queued_wait_reason, now
from job_progress import parse_job_progress

bp = Blueprint("jobs", __name__, url_prefix="/api/jobs")


def parse_scheduled_after(value):
    if value is None or (isinstance(value,str) and not value.strip()):
        return None
    error = "scheduled_after must be an ISO datetime or a positive delay such as +10m"
    if not isinstance(value,str):
        raise ValueError(error)
    raw = value.strip()
    if raw.startswith("+") and raw[-1] in "mhd":
        if not raw[1:-1].isdigit():
            raise ValueError(error)
        unit = {"m":"minutes","h":"hours","d":"days"}[raw[-1]]
        try:
            return now()+dt.timedelta(**{unit:int(raw[1:-1])})
        except (ValueError,OverflowError) as exc:
            raise ValueError(error) from exc
    try:
        parsed = dt.datetime.fromisoformat(raw.replace("Z","+00:00"))
        return parsed.astimezone(dt.timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
    except (ValueError,OverflowError) as exc:
        raise ValueError(error) from exc


def append_note(job: Job, note: str):
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] {note}"
    job.notes = f"{job.notes}\n{line}".strip() if job.notes else line


def admission_settings() -> dict:
    return admission_policy_from_settings(current_app)


def serialize_name_list(value) -> str:
    if isinstance(value, list):
        return json.dumps([str(item).strip() for item in value if str(item).strip()])
    return str(value or "")


def project_fields(item: dict, raw_fields: str) -> dict:
    fields = [field.strip() for field in (raw_fields or "").split(",") if field.strip()]
    if not fields:
        return item
    return {field: item.get(field) for field in fields if field in item}


def validate_resource_request(data: dict, placement_mode: str):
    cpu_only = data.get("cpu_only", False)
    if not isinstance(cpu_only, bool):
        return None, "cpu_only must be a boolean"

    raw_gpus = str(data.get("gpus", "") or "").strip()
    if cpu_only:
        if placement_mode != "pinned":
            return None, "cpu_only jobs currently require pinned placement with server_name"
        if raw_gpus:
            return None, "cpu_only cannot be combined with gpus"
        try:
            gpu_count = int(data.get("gpu_count", 0) or 0)
        except (TypeError, ValueError):
            return None, "gpu_count must be an integer"
        if gpu_count != 0:
            return None, "cpu_only requires gpu_count=0"
        return {"cpu_only": True, "gpus": "", "gpu_count": 0}, None

    if placement_mode == "auto":
        try:
            gpu_count = int(data.get("gpu_count", 1))
        except (TypeError, ValueError):
            return None, "gpu_count must be an integer"
        if gpu_count < 1:
            return None, "auto GPU jobs require gpu_count >= 1; use pinned cpu_only for CPU-only work"
        return {"cpu_only": False, "gpus": "", "gpu_count": gpu_count}, None

    if not raw_gpus:
        return None, "pinned GPU jobs require non-empty gpus; use cpu_only=true for CPU-only work"
    if raw_gpus.lower() != "all":
        try:
            gpu_ids = [int(item.strip()) for item in raw_gpus.split(",")]
        except ValueError:
            return None, "gpus must be 'all' or comma-separated non-negative GPU indices"
        if not gpu_ids or any(gpu_id < 0 for gpu_id in gpu_ids):
            return None, "gpus must be 'all' or comma-separated non-negative GPU indices"
        raw_gpus = ",".join(str(gpu_id) for gpu_id in sorted(set(gpu_ids)))
    return {"cpu_only": False, "gpus": raw_gpus, "gpu_count": 0}, None


@bp.route("", methods=["GET"])
def list_jobs():
    query = Job.query

    # --- Filters ---
    status = request.args.get("status")
    server_name = request.args.get("server")
    queue = request.args.get("queue")
    tag = request.args.get("tag")
    search = request.args.get("search", "").strip()

    if status and status.lower() != "all":
        # Support comma-separated multi-status: "running,queued"
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        if len(statuses) == 1:
            query = query.filter_by(status=statuses[0])
        elif statuses:
            query = query.filter(Job.status.in_(statuses))

    if server_name:
        query = query.filter_by(server_name=server_name)

    if queue:
        query = query.filter_by(queue=queue)

    if tag:
        query = query.join(job_tags).join(Tag).filter(Tag.name == tag)

    if search:
        like = f"%{search}%"
        query = query.filter(
            or_(
                Job.name.ilike(like),
                Job.command.ilike(like),
                Job.notes.ilike(like),
                Job.description.ilike(like),
                Job.server_name.ilike(like),
            )
        )

    # --- Sorting ---
    recent = request.args.get("recent", type=int)
    sort_field = request.args.get("sort", "id")
    sort_order = request.args.get("order", "asc")
    if recent is not None:
        sort_field = "id"
        sort_order = "desc"

    sort_map = {
        "id": Job.id,
        "name": Job.name,
        "priority": Job.priority,
        "server_name": Job.server_name,
        "status": Job.status,
        "created_at": Job.created_at,
        "started_at": Job.started_at,
        "finished_at": Job.finished_at,
    }
    sort_col = sort_map.get(sort_field, Job.id)
    if sort_order == "desc":
        query = query.order_by(sort_col.desc(), Job.id.desc())
    else:
        query = query.order_by(sort_col.asc(), Job.id.asc())

    cursor = request.args.get("cursor", type=int)
    if cursor is not None:
        query = query.filter(Job.id < cursor if sort_order == "desc" else Job.id > cursor)
    requested_limit = recent if recent is not None else request.args.get("limit", 50, type=int)
    limit = min(200, max(1, int(requested_limit or 50)))
    jobs = query.limit(limit + 1).all()
    has_more = len(jobs) > limit
    jobs = jobs[:limit]

    include_wait = request.args.get("include_wait", "1").lower() not in ("0", "false", "no")
    if not include_wait:
        result = [project_fields(j.to_dict(), request.args.get("fields", "")) for j in jobs]
        if request.args.get("envelope", "0").lower() in ("1", "true", "yes"):
            return jsonify({"items": result, "count": len(result), "next_cursor": jobs[-1].id if has_more and jobs else None})
        return jsonify(result)

    scheduler = current_app.extensions.get("scheduler")
    result = []
    for job in jobs:
        item = job.to_dict()
        if job.status == JobStatus.QUEUED:
            item["wait_reason"] = scheduler.explain_job(job) if scheduler else {
                "status": "waiting", "message": "Scheduler is unavailable", "details": []
            }
        elif job.status == JobStatus.RUNNING and scheduler:
            item["activity"] = scheduler.job_activity(job, probe_remote=False)
        result.append(project_fields(item, request.args.get("fields", "")))
    if request.args.get("envelope", "0").lower() in ("1", "true", "yes"):
        return jsonify({"items": result, "count": len(result), "next_cursor": jobs[-1].id if has_more and jobs else None})
    return jsonify(result)


@bp.route("", methods=["POST"])
def add_job():
    data = request.json
    if not data:
        return jsonify({"error": "no data"}), 400
    try:
        scheduled = parse_scheduled_after(data.get("scheduled_after"))
    except ValueError as exc:
        return jsonify(error=str(exc)),400
    required = ("name", "cwd", "command")
    missing = [f for f in required if not data.get(f)]
    if missing:
        return jsonify({"error": f"missing fields: {missing}"}), 400

    placement_mode = data.get("placement_mode", "pinned")
    server_name = data.get("server_name", "")
    conda_policy = data.get("conda_policy", "existing")
    if placement_mode not in ("pinned", "auto"):
        return jsonify({"error": "placement_mode must be pinned or auto"}), 400
    if placement_mode == "pinned":
        if not server_name:
            return jsonify({"error": "server_name required for pinned placement"}), 400
        if not Server.query.filter_by(name=server_name).first():
            return jsonify({"error": f"server '{server_name}' not found"}), 404
    resource_request, resource_error = validate_resource_request(data, placement_mode)
    if resource_error:
        return jsonify({"error": resource_error}), 400
    if conda_policy not in ("none", "existing", "auto_migrate"):
        return jsonify({"error": "conda_policy must be none, existing, or auto_migrate"}), 400
    conda_source_server = data.get("conda_source_server", "")
    if conda_source_server and not Server.query.filter_by(name=conda_source_server).first():
        return jsonify({"error": f"Conda source server '{conda_source_server}' not found"}), 404
    if placement_mode == "auto" and data.get("conda_env") and conda_policy != "none" and not conda_source_server:
        return jsonify({"error": "conda_source_server is required for portable jobs that use Conda"}), 400

    job = Job(
        name=data["name"],
        server_name=server_name,
        queue=data.get("queue", "default"),
        priority=int(data.get("priority", 0)),
        cwd=data["cwd"],
        command=data["command"],
        conda_env=data.get("conda_env", ""),
        gpus=resource_request["gpus"],
        launch_hold_s=int(data.get("launch_hold_s", current_app.config.get("SCHEDULER_LAUNCH_HOLD_S", 0))),
        idle_util_threshold=int(data["idle_util_threshold"]) if data.get("idle_util_threshold") is not None else None,
        idle_mem_threshold_mb=int(data["idle_mem_threshold_mb"]) if data.get("idle_mem_threshold_mb") is not None else None,
        idle_streak_required=int(data["idle_streak_required"]) if data.get("idle_streak_required") is not None else None,
        scheduled_after=scheduled,
        notes=data.get("notes", ""),
        description=data.get("description", ""),
        placement_mode=placement_mode,
        requested_server=server_name if placement_mode == "pinned" else data.get("requested_server", ""),
        requested_gpus=resource_request["gpus"] if placement_mode == "pinned" else "",
        gpu_count=resource_request["gpu_count"],
        cpu_only=resource_request["cpu_only"],
        gpu_type=data.get("gpu_type", ""),
        min_gpu_memory_mb=max(0, int(data.get("min_gpu_memory_mb", 0))),
        allowed_servers=serialize_name_list(data.get("allowed_servers", "")),
        excluded_servers=serialize_name_list(data.get("excluded_servers", "")),
        require_contiguous=bool(data.get("require_contiguous", False)),
        conda_policy=conda_policy,
        conda_source_server=conda_source_server,
        verify_imports=data.get("verify_imports", ""),
        preparation_status="ready",
        workspace_profile=data.get("workspace_profile", ""),
        io_resource=str(data.get("io_resource", "")).strip(),
    )

    # Handle tags: list of tag names
    tag_names = data.get("tags", [])
    if tag_names:
        for tname in tag_names:
            tname = tname.strip()
            if not tname:
                continue
            tag = Tag.query.filter_by(name=tname).first()
            if not tag:
                tag = Tag(name=tname)
                db.session.add(tag)
            job.tags.append(tag)

    db.session.add(job)
    db.session.commit()
    scheduler = current_app.extensions.get("scheduler")
    if scheduler:
        scheduler.wake()
    return jsonify(job.to_dict()), 201


@bp.route("/<int:job_id>", methods=["GET"])
def get_job(job_id):
    job = Job.query.get_or_404(job_id)
    scheduler = current_app.extensions.get("scheduler")
    # Polling is read-only. The background scheduler owns progress writes.
    # Explicit refresh remains available for a caller requesting a log probe.
    if scheduler and request.args.get("refresh", "").lower() in {"1", "true", "yes"}:
        scheduler.refresh_job_progress(job)
    item = job.to_dict()
    fields = request.args.get("fields", "")
    if scheduler and (not fields or "activity" in fields.split(",")):
        item["activity"] = scheduler.job_activity(job, probe_remote=True)
    return jsonify(project_fields(item, fields))


@bp.route("/<int:job_id>", methods=["PATCH"])
def update_job(job_id):
    """Update mutable fields of a job."""
    job = Job.query.get_or_404(job_id)
    data = request.json
    if not data:
        return jsonify({"error": "no data"}), 400

    try:
        scheduled = parse_scheduled_after(data.get("scheduled_after"))
    except ValueError as exc:
        return jsonify(error=str(exc)),400
    resource_fields = {"placement_mode", "gpus", "gpu_count", "cpu_only"}
    resource_request = None
    if resource_fields.intersection(data):
        proposed_mode = data.get("placement_mode", job.placement_mode or "pinned")
        proposed = {
            "gpus": data.get("gpus", job.requested_gpus or job.gpus or ""),
            "gpu_count": data.get("gpu_count", job.gpu_count or 0),
            "cpu_only": data.get("cpu_only", bool(job.cpu_only)),
        }
        resource_request, resource_error = validate_resource_request(proposed, proposed_mode)
        if resource_error:
            return jsonify({"error": resource_error}), 400

    if "description" in data:
        job.description = data["description"]
    if "notes" in data:
        job.notes = data["notes"]
    if "name" in data:
        job.name = data["name"]
    if "command" in data:
        job.command = data["command"]
    if "cwd" in data:
        job.cwd = data["cwd"]
    if "conda_env" in data:
        job.conda_env = data["conda_env"]
        job.conda_fingerprint = ""
        job.resolved_conda_path = ""
    if "server_name" in data:
        server = Server.query.filter_by(name=data["server_name"]).first()
        if not server:
            return jsonify({"error": f"server '{data['server_name']}' not found"}), 404
        job.server_name = data["server_name"]
    if "queue" in data:
        job.queue = data["queue"]
    if "launch_hold_s" in data:
        job.launch_hold_s = int(data["launch_hold_s"])
    if "scheduled_after" in data:
        job.scheduled_after = scheduled
    if "priority" in data:
        job.priority = int(data["priority"])
    if "idle_util_threshold" in data:
        job.idle_util_threshold = int(data["idle_util_threshold"]) if data.get("idle_util_threshold") is not None else None
    if "idle_mem_threshold_mb" in data:
        job.idle_mem_threshold_mb = int(data["idle_mem_threshold_mb"]) if data.get("idle_mem_threshold_mb") is not None else None
    if "idle_streak_required" in data:
        job.idle_streak_required = int(data["idle_streak_required"]) if data.get("idle_streak_required") is not None else None
    if "conda_policy" in data and data["conda_policy"] not in ("none", "existing", "auto_migrate"):
        return jsonify({"error": "conda_policy must be none, existing, or auto_migrate"}), 400
    if "conda_source_server" in data:
        source_name = data["conda_source_server"]
        if source_name and not Server.query.filter_by(name=source_name).first():
            return jsonify({"error": f"Conda source server '{source_name}' not found"}), 404
        if source_name != job.conda_source_server:
            job.conda_fingerprint = ""
            job.resolved_conda_path = ""
        job.conda_source_server = source_name
    for field in ("requested_server", "gpu_type", "conda_policy", "verify_imports", "workspace_profile", "io_resource"):
        if field in data:
            setattr(job, field, str(data[field]).strip() if field == "io_resource" else data[field])
    if resource_request is not None:
        job.placement_mode = data.get("placement_mode", job.placement_mode or "pinned")
        job.gpus = resource_request["gpus"]
        job.requested_gpus = resource_request["gpus"] if job.placement_mode == "pinned" else ""
        job.gpu_count = resource_request["gpu_count"]
        job.cpu_only = resource_request["cpu_only"]
    for field in ("min_gpu_memory_mb",):
        if field in data:
            setattr(job, field, max(0, int(data[field])))
    for field in ("allowed_servers", "excluded_servers"):
        if field in data:
            setattr(job, field, serialize_name_list(data[field]))
    if "require_contiguous" in data:
        job.require_contiguous = bool(data["require_contiguous"])

    if "tags" in data:
        # Replace tags: list of tag names
        job.tags.clear()
        for tname in data["tags"]:
            tname = tname.strip()
            if not tname:
                continue
            tag = Tag.query.filter_by(name=tname).first()
            if not tag:
                tag = Tag(name=tname)
                db.session.add(tag)
            job.tags.append(tag)

    db.session.commit()
    return jsonify(job.to_dict())


@bp.route("/<int:job_id>/start", methods=["POST"])
def start_job(job_id):
    """Manually start a queued job if live GPU thresholds pass.

    Body:
      force_overlap: bypass gpuq logical GPU lock, still checking nvidia-smi.
      soft_gpu_overlap: mark this job as not reserving GPUs for later jobs.
      ignore_gpu_util: only use memory threshold for live GPU admission.
    """
    job = Job.query.get_or_404(job_id)
    data = request.json or {}
    if job.status != JobStatus.QUEUED:
        return jsonify({"error": f"cannot start job in status {job.status}"}), 409

    policy = admission_settings()
    if data.get("soft_gpu_overlap"):
        append_note(job, "soft_gpu_overlap=1")
    if data.get("force_overlap", policy["force_overlap"]):
        append_note(job, "force_start=1")
    job.scheduled_after = None
    db.session.commit()

    scheduler = current_app.extensions.get("scheduler")
    idle_util = int(data["idle_util_threshold"]) if data.get("idle_util_threshold") is not None else policy["util"]
    idle_mem = int(data["idle_mem_threshold_mb"]) if data.get("idle_mem_threshold_mb") is not None else policy["mem"]
    ok, message = scheduler.launch_job_now(
        job,
        force_overlap=bool(data.get("force_overlap", policy["force_overlap"])),
        ignore_gpu_util=bool(data.get("ignore_gpu_util", policy["ignore_gpu_util"])),
        idle_util_threshold=idle_util,
        idle_mem_threshold_mb=idle_mem,
    )
    db.session.commit()
    status = 200 if ok else 409
    return jsonify({"ok": ok, "message": message, "job": job.to_dict()}), status


@bp.route("/<int:job_id>/pause", methods=["POST"])
def pause_job(job_id):
    """Pause a queued job by delaying it far into the future."""
    job = Job.query.get_or_404(job_id)
    if job.status != JobStatus.QUEUED:
        return jsonify({"error": f"can only pause queued jobs, got {job.status}"}), 409
    job.scheduled_after = now() + dt.timedelta(days=3650)
    append_note(job, "paused=1")
    db.session.commit()
    return jsonify(job.to_dict())


@bp.route("/<int:job_id>/resume", methods=["POST"])
def resume_job(job_id):
    """Resume a paused queued job."""
    job = Job.query.get_or_404(job_id)
    if job.status != JobStatus.QUEUED:
        return jsonify({"error": f"can only resume queued jobs, got {job.status}"}), 409
    job.scheduled_after = None
    append_note(job, "paused=0")
    db.session.commit()
    scheduler = current_app.extensions.get("scheduler")
    if scheduler:
        scheduler.wake()
    return jsonify(job.to_dict())


@bp.route("/<int:job_id>/stop", methods=["POST"])
def stop_job(job_id):
    """User-facing alias for cancel: stop running job or cancel queued job."""
    return cancel_job(job_id)


@bp.route("/<int:job_id>", methods=["DELETE"])
def delete_job(job_id):
    job = Job.query.get_or_404(job_id)
    if job.status == JobStatus.RUNNING or job.preparation_status=="launching" or job.cleanup_warning:
        return jsonify({"error": "cannot delete running job, cancel first"}), 409
    db.session.delete(job)
    db.session.commit()
    return jsonify({"ok": True})


@bp.route("/<int:job_id>/cancel", methods=["POST"])
def cancel_job(job_id):
    scheduler = current_app.extensions.get("scheduler")
    if scheduler:
        with scheduler._launch_lock:
            return _cancel_job(job_id)
    return _cancel_job(job_id)


def _cancel_job(job_id):
    job = Job.query.get_or_404(job_id)
    pending_cleanup = job.status == JobStatus.CANCELED and bool(job.cleanup_warning)
    if job.status not in (JobStatus.QUEUED, JobStatus.RUNNING) and not pending_cleanup:
        return jsonify({"error": f"cannot cancel job in status {job.status}"}), 409
    needs_stop = (job.status == JobStatus.RUNNING or pending_cleanup or job.preparation_status=="launching") and bool(job.screen_session)
    # Publish cancellation before terminating the process. The running-job
    # watcher uses an atomic status guard and will preserve this user intent.
    job.status = JobStatus.CANCELED
    job.finished_at = now()
    if needs_stop:
        job.cleanup_warning = "stop requested; process termination not yet confirmed"
    db.session.commit()
    if needs_stop:
        server = Server.query.filter_by(name=job.server_name).first()
        try:
            if server is None:
                raise RuntimeError("stop server unavailable")
            ssh_manager.kill_screen(server, job.screen_session)
            if ssh_manager.screen_exists(server, job.screen_session):
                raise RuntimeError("screen still alive after stop request")
        except Exception as exc:
            job.cleanup_warning = "process termination unconfirmed: " + type(exc).__name__
            db.session.commit()
            # Keep leases until a confirmed stop; retry /stop to finish cleanup.
            return jsonify({**job.to_dict(), "error": job.cleanup_warning}), 502
    job.cleanup_warning = ""
    scheduler = current_app.extensions.get("scheduler")
    if scheduler:
        scheduler.release_job(job.id)
    db.session.commit()
    return jsonify(job.to_dict())


@bp.route("/<int:job_id>/retry", methods=["POST"])
def retry_job(job_id):
    job = Job.query.get_or_404(job_id)
    if job.cleanup_warning and job.status==JobStatus.CANCELED:
        return jsonify(error="Confirm stop before retrying"),409
    from workflow import Stage
    managed=Stage.query.filter_by(job_id=job.id).first()
    if managed:
        return jsonify(error="Use experiment-stage retry to retain attempt history",stage_id=managed.id),409
    if job.status not in (
        JobStatus.FAILED, JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS,
        JobStatus.LOST, JobStatus.CANCELED,
    ):
        return jsonify({"error": f"cannot retry job in status {job.status}"}), 409

    job.status = JobStatus.QUEUED
    job.started_at = None
    job.finished_at = None
    job.screen_session = None
    job.log_path = None
    job.exit_code = None
    job.scheduled_after = None
    job.preparation_status = "ready"
    job.preparation_message = ""
    job.conda_fingerprint = ""
    job.resolved_conda_path = ""
    job.assigned_server = ""
    job.assigned_gpus = ""
    job.progress_stage = ""
    job.progress_current = 0
    job.progress_total = 0
    job.tool_error_count = 0
    job.last_heartbeat = None
    job.mission_report = ""
    job.flow_complete = False
    job.last_error = ""
    job.failure_stage = ""
    job.cleanup_warning = ""
    if (job.placement_mode or "pinned") == "auto":
        job.server_name = ""
        job.gpus = ""
    scheduler = current_app.extensions.get("scheduler")
    if scheduler:
        scheduler.release_job(job.id)
    db.session.commit()
    if scheduler:
        scheduler.wake()
    return jsonify(job.to_dict())


@bp.route("/<int:job_id>/logs", methods=["GET"])
def get_logs(job_id):
    job = Job.query.get_or_404(job_id)
    if not job.log_path:
        return jsonify({"logs": ""})

    server = Server.query.filter_by(name=job.server_name).first()
    if not server:
        return jsonify({"logs": "[server not found]"})

    tail = min(2000, max(1, int(request.args.get("tail", 40))))
    try:
        content = ssh_manager.read_remote_file(server, job.log_path, tail=tail)
        if request.args.get("errors", "0").lower() in ("1", "true", "yes"):
            content = parse_job_progress(content).get("last_error") or ""
        return jsonify({"logs": content})
    except Exception as e:
        return jsonify({"logs": f"[error reading log: {e}]"})
