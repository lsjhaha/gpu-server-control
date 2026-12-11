"""Global, resource-aware scheduler for pinned and portable GPU jobs."""

import datetime as dt
import pool_policy
import uuid
import json
import shlex
import textwrap
import threading
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy import inspect as sqlalchemy_inspect

from models import GPUMetric, Job, JobStatus, ResourceLease, Server, db
from portability import resolve_server_command, resolve_server_path
from ssh_manager import ssh_manager
from resident_gpu import annotate as annotate_resident, load_rules as resident_rules
from job_progress import apply_job_progress, parse_job_progress


def now():
    return dt.datetime.utcnow()


def parse_gpu_list(raw: str) -> list[int]:
    if not raw or raw.strip().lower() == "all":
        return []
    return sorted(set(int(g) for g in raw.split(",") if g.strip()))


def parse_name_set(raw: str) -> set[str]:
    if not raw:
        return set()
    try:
        value = json.loads(raw)
        if isinstance(value, list):
            return {str(item).strip() for item in value if str(item).strip()}
    except (TypeError, ValueError):
        pass
    return {item.strip() for item in raw.split(",") if item.strip()}


def gpu_idle_reasons(
    job_gpus: list[int],
    metrics: list[dict],
    util_threshold: int,
    mem_threshold: int,
    ignore_util: bool = False,
) -> list[str]:
    reasons = []
    available = {metric["gpu_index"]: metric for metric in metrics}
    for gpu_id in job_gpus:
        gpu = available.get(gpu_id)
        if not gpu:
            reasons.append(f"GPU {gpu_id} not found")
            continue
        if not ignore_util and int(gpu.get("util", 0)) > util_threshold:
            reasons.append(f"GPU {gpu_id} util={gpu.get('util', 0)}%")
        if gpu.get("admission_process_blocked"):
            reasons.append(f"GPU {gpu_id} has another process or unverified process telemetry")
        if int(gpu.get("admission_mem_used",gpu.get("mem_used",0))) > mem_threshold:
            reasons.append(f"GPU {gpu_id} mem={gpu.get('mem_used', 0)}MB")
    return reasons


def text_flag_enabled(text: str, *names: str) -> bool:
    normalized = text.lower()
    for name in names:
        key = name.lower()
        if f"{key}=1" in normalized or f"{key}=true" in normalized:
            return True
        if f"{key}:1" in normalized or f"{key}: true" in normalized or f"{key}:true" in normalized:
            return True
    return False


def job_allows_gpu_overlap(job: Job) -> bool:
    return text_flag_enabled(f"{job.notes or ''}\n{job.description or ''}", "soft_gpu_overlap", "allow_gpu_overlap")


def job_ignores_running_lock(job: Job) -> bool:
    return text_flag_enabled(f"{job.notes or ''}\n{job.description or ''}", "ignore_running_gpu_lock", "force_start")


def admission_policy_from_settings(app) -> dict[str, Any]:
    try:
        from api.settings import effective_scheduler_policy, load_settings
        return effective_scheduler_policy(load_settings(), app.config)
    except Exception:
        return {
            "scheduler_mode": "normal",
            "resource_poll_interval_s": int(app.config.get("RESOURCE_POLL_INTERVAL", 15)),
            "scheduler_poll_interval_s": int(app.config.get("SCHEDULER_POLL_INTERVAL", 15)),
            "admission_idle_streak_required": int(app.config.get("SCHEDULER_IDLE_STREAK_REQUIRED", 3)),
            "direct_lease_handoff": False,
            "offline_backoff_s": 60,
            "ignore_gpu_util": False,
            "force_overlap": False,
            "util": int(app.config.get("SCHEDULER_IDLE_UTIL_THRESHOLD", 5)),
            "mem": int(app.config.get("SCHEDULER_IDLE_MEM_THRESHOLD_MB", 2000)),
            "streak": int(app.config.get("SCHEDULER_IDLE_STREAK_REQUIRED", 3)),
        }


def queued_wait_reason(
    job: Job,
    server: Server | None,
    metrics: list[dict] | None,
    running_jobs: list[Job],
    global_util: int,
    global_mem: int,
    global_streak: int,
    idle_streak: int = 0,
    ignore_util: bool = False,
    use_job_thresholds: bool = False,
) -> dict[str, Any]:
    """Compatibility helper for older API callers."""
    if job.status != JobStatus.QUEUED:
        return {"status": "not_queued", "message": "", "details": []}
    if job.preparation_status in ("migrating", "failed"):
        return {"status": job.preparation_status, "message": job.preparation_message or "Preparing environment", "details": []}
    if not server:
        return {"status": "blocked", "message": f"Server {job.server_name!r} not found", "details": []}
    if job.cpu_only:
        return {"status": "ready", "message": "Ready for CPU-only placement", "details": []}
    if metrics is None:
        return {"status": "blocked", "message": "GPU metrics unavailable", "details": []}
    requested_gpus = (job.requested_gpus or job.gpus or "").strip()
    if requested_gpus.lower() == "all":
        gpu_ids = [metric["gpu_index"] for metric in metrics]
    else:
        gpu_ids = job.requested_gpu_list()
        if not gpu_ids:
            return {
                "status": "blocked",
                "message": "Pinned GPU request is empty; use cpu_only=true for CPU-only work",
                "details": [],
            }
    reasons = gpu_idle_reasons(gpu_ids, metrics, global_util, global_mem, ignore_util)
    if reasons:
        return {"status": "blocked", "message": reasons[0], "details": reasons}
    return {"status": "ready", "message": "Ready for placement", "details": []}


def wrapper_log_line(label: str, value: object) -> str:
    """Render one wrapper log entry without evaluating user-controlled text."""
    return f"printf '%s\\n' {shlex.quote(f'[gpuq-web] {label}: {value}')}"


def build_wrapper_script(job: dict, conda_path: str, conda_env: str, cuda_devices: str, cpu_only: bool = False) -> str:
    conda_init = ""
    conda_activate = ""
    if conda_path:
        conda_init = (
            f'CONDA_EXE={shlex.quote(conda_path)}\n'
            'CONDA_ROOT="$(dirname "$(dirname "$CONDA_EXE")")"\n'
            'if [ -f "$CONDA_ROOT/etc/profile.d/conda.sh" ]; then\n'
            '  source "$CONDA_ROOT/etc/profile.d/conda.sh"\n'
            'fi\n'
        )
    if conda_env:
        conda_activate = f"conda activate {shlex.quote(conda_env)}\n"
    if cpu_only:
        exports = "export CUDA_VISIBLE_DEVICES=''\n"
    else:
        exports = f"export CUDA_VISIBLE_DEVICES={shlex.quote(cuda_devices)}\n" if cuda_devices else ""
    job_id_log = wrapper_log_line("job_id", job["id"])
    server_log = wrapper_log_line("server", job["server_name"])
    cwd_log = wrapper_log_line("cwd", job["cwd"])
    gpus_log = wrapper_log_line("gpus", cuda_devices)
    command_log = wrapper_log_line("command", job["command"])
    return textwrap.dedent(f"""\
        #!/usr/bin/env bash
        set +u
        printf '[gpuq-web] started_at: %s\\n' "$(date '+%F %T %z')"
        {job_id_log}
        {server_log}
        {cwd_log}
        {gpus_log}
        {command_log}
        cd {shlex.quote(job['cwd'])} || {{ echo "cd failed"; exit 1; }}
        {conda_init}{conda_activate}{exports}bash -lc {shlex.quote(job['command'])}
        rc=$?
        printf '[gpuq-web] finished_at: %s\\n' "$(date '+%F %T %z')"
        printf '[gpuq-web] exit_code: %s\\n' "$rc"
        exit "$rc"
    """)


def persistent_log_path(remote_cwd: str, job_id: int) -> str:
    """Return a log path that survives host reboots and /tmp cleanup.

    Jobs are launched from a shared project directory.  Keeping the log next
    to that directory makes the path readable by the scheduler after a remote
    reboot, while the job's existing ``log_path`` field keeps the API/UI
    contract unchanged.
    """
    cwd = (remote_cwd or "").rstrip("/")
    if not cwd:
        cwd = "/"
    return f"{cwd}/.gpuq/logs/gpuq-job-{int(job_id)}.log"


class MultiServerScheduler:
    def __init__(self, app, socketio=None, inventory=None, conda_manager=None):
        self.app = app
        self.socketio = socketio
        self.inventory = inventory
        self.conda_manager = conda_manager
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._idle_streaks: dict[tuple[int, str, tuple[int, ...]], int] = {}
        self._wait_reasons: dict[int, dict[str, Any]] = {}
        self._path_cache: dict[tuple[str, str], tuple[dt.datetime, bool, str]] = {}
        self._launch_lock = threading.RLock()
        self._protected_hosts = {}
        self._reservations = {}

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="gpuq-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _run_loop(self):
        while not self._stop_event.is_set():
            self._wake_event.clear()
            try:
                self._tick()
            except Exception as exc:
                print(f"[scheduler] tick error: {exc}", flush=True)
            poll_s = admission_policy_from_settings(self.app).get(
                "scheduler_poll_interval_s",
                self.app.config.get("SCHEDULER_POLL_INTERVAL", 15),
            )
            self._wake_event.wait(max(1, int(poll_s)))

    def wake(self):
        """Wake the scheduler after a committed queue mutation."""
        self._wake_event.set()

    def _tick(self):
        with self.app.app_context():
            if self.inventory and not self.inventory.snapshot():
                self.inventory.refresh_all()

            for server in Server.query.all():
                if self.inventory:
                    snap = self.inventory.get_server(server.name)
                    if not snap or snap.get("status") != "online":
                        continue
                running = Job.query.filter_by(server_name=server.name, status=JobStatus.RUNNING).all()
                for job in running:
                    self._check_running_job(server, job)

            if "workflow" in self.app.blueprints:
                with self._launch_lock:
                    self._recover_launches()
                from workflow import reconcile
                reconcile()
            queued = self._ordered_queue()
            if self.inventory and "workflow" in self.app.blueprints:
                self._protected_hosts, self._reservations = pool_policy.protect(
                    queued,self.inventory.snapshot(),now(),self._reservations,self._reservation_ready)
            tick_reserved = {
                (lease.server_name, int(lease.gpu_index))
                for lease in ResourceLease.query.all()
            }
            for queue_index, job in enumerate(queued):
                if job.scheduled_after and job.scheduled_after > now():
                    self._set_wait(job, "scheduled", f"Scheduled after {job.scheduled_after.isoformat()}")
                    continue
                concurrency_reason = self._concurrency_wait(job)
                if concurrency_reason:
                    self._set_wait(job, "waiting", concurrency_reason)
                    continue
                hold = max(0, int(job.launch_hold_s or 0))
                age = (now() - job.created_at).total_seconds() if job.created_at else hold
                if age < hold:
                    self._set_wait(job, "waiting", f"Launch hold {int(age)}/{hold}s")
                    continue
                jobs_ahead = sum(1 for earlier in queued[:queue_index] if (earlier.queue or "default") == (job.queue or "default"))
                placement = self._find_placement(job, excluded_gpus=tick_reserved, jobs_ahead=jobs_ahead)
                if not placement:
                    continue
                server, gpu_ids, remote_cwd = placement
                tick_reserved.update((server.name, gpu_id) for gpu_id in gpu_ids)
                streak_key = (job.id, server.name, tuple(gpu_ids))
                if job.cpu_only:
                    streak = 1
                elif self.inventory and hasattr(self.inventory, "idle_streak"):
                    streak = self.inventory.idle_streak(server.name, gpu_ids)
                else:
                    streak = self._idle_streaks.get(streak_key, 0) + 1
                    self._idle_streaks[streak_key] = streak
                required = 1 if job.cpu_only else admission_policy_from_settings(self.app)["streak"]
                if streak < required:
                    self._set_wait(job, "waiting", f"Candidate {server.name}:{gpu_ids} idle streak {streak}/{required}")
                    continue
                with self._launch_lock:
                    db.session.refresh(job)
                    if job.status != JobStatus.QUEUED:
                        continue
                    ok, message = self._revalidate_and_launch(server, job, gpu_ids, remote_cwd)
                    if not ok:
                        self._set_wait(job, "blocked", message)
                self._idle_streaks.pop(streak_key, None)
            db.session.commit()
            self._prune_history()

    def _prepare_launch(self,job,remote_cwd):
        token=uuid.uuid4().hex[:12]
        job.screen_session=f"gpuqv2-{job.id}-{token}"
        job.log_path=f"{remote_cwd.rstrip('/')}/.gpuq-v2/logs/{job.screen_session}.log"
        job.preparation_status="launching"
        job.preparation_message="Launch receipt pending"

    def _recover_launches(self):
        for job in Job.query.filter_by(status=JobStatus.QUEUED,preparation_status="launching").all():
            server=Server.query.filter_by(name=job.assigned_server).first()
            if not server:
                continue
            try:
                alive=ssh_manager.screen_exists(server,job.screen_session)
                log="" if alive else ssh_manager.read_remote_file(server,job.log_path,tail=20)
            except Exception:
                continue
            if alive or "[gpuq-web] exit_code:" in log:
                job.status=JobStatus.RUNNING
                job.started_at=job.started_at or now()
                job.preparation_status="ready"
                job.preparation_message=""
            else:
                self._set_wait(job,"starting","启动回执未知；保留租约，等待远程确认或停止操作")
        db.session.commit()

    def _inputs_available(self,job,server):
        if "workflow" not in self.app.blueprints:
            return True
        from workflow import Stage, Run
        stage=Stage.query.filter_by(job_id=job.id).first()
        if not stage:
            return True
        spec=db.session.get(Run,stage.run_id).plan["stages"][stage.name]
        for ref in spec.get("inputs",{}).values():
            parent,key=ref.split(".")
            upstream=Stage.query.filter_by(run_id=stage.run_id,variant=stage.variant,name=parent).one()
            path=resolve_server_path(server,upstream.artifacts[key]["path"])
            try:
                code,_,_=ssh_manager.execute(server,"test -r "+shlex.quote(path),timeout=10)
            except Exception:
                return False
            if code:
                return False
        return True

    def _ordered_queue(self):
        jobs = [j for j in Job.query.filter_by(status=JobStatus.QUEUED) if j.preparation_status != "launching"]
        if not jobs:
            return []
        instant=now()
        recent=Job.query.filter(Job.started_at.isnot(None),
            (Job.finished_at.is_(None)) | (Job.finished_at > instant-dt.timedelta(days=1))).all()
        return pool_policy.rank(jobs,pool_policy.recent_usage(recent,instant),instant)

    def _reservation_ready(self,job,name):
        server=Server.query.filter_by(name=name).first()
        if self._concurrency_wait(job) or not self._workspace_available(server,resolve_server_path(server,job.cwd))[0]:
            return False
        return not job.conda_env or (self.conda_manager and self.conda_manager.job_env_matches(job,server))

    def _set_wait(self, job: Job, status: str, message: str, details: list[str] | None = None):
        detail = {"status": status, "message": message, "details": details or []}
        if "workflow" in self.app.blueprints and self._wait_reasons.get(job.id) != detail:
            from workflow import PlacementEvent
            db.session.add(PlacementEvent(job_id=job.id, detail=detail))
        self._wait_reasons[job.id] = detail

    def explain_job(self, job: Job) -> dict[str, Any]:
        if job.preparation_status in ("migrating", "failed"):
            return {
                "status": job.preparation_status,
                "message": job.preparation_message or "Preparing Conda environment",
                "details": [],
            }
        return self._wait_reasons.get(job.id, {"status": "waiting", "message": "Waiting for scheduler evaluation", "details": []})

    def _leases_free(self, server_name: str, gpu_ids: list[int]) -> bool:
        return not ResourceLease.query.filter(
            ResourceLease.server_name == server_name,
            ResourceLease.gpu_index.in_(gpu_ids),
        ).first()

    def _concurrency_wait(self, job: Job) -> str:
        try:
            from api.settings import load_settings
            settings = load_settings()
        except Exception:
            settings = {}
        queue_name = job.queue or "default"
        queue_limit = (settings.get("queue_max_running") or {}).get(queue_name)
        if queue_limit:
            running = Job.query.filter_by(status=JobStatus.RUNNING, queue=queue_name).count()
            if running >= int(queue_limit):
                return f"Queue {queue_name!r} is at its running limit ({running}/{int(queue_limit)})"
        io_resource = (job.io_resource or "").strip()
        io_limit = (settings.get("io_resource_limits") or {}).get(io_resource) if io_resource else None
        if io_limit:
            running = Job.query.filter_by(status=JobStatus.RUNNING, io_resource=io_resource).count()
            if running >= int(io_limit):
                return f"I/O resource {io_resource!r} is at its running limit ({running}/{int(io_limit)})"
        return ""

    def _workspace_available(self, server: Server, remote_cwd: str) -> tuple[bool, str]:
        key = (server.name, remote_cwd)
        cached = self._path_cache.get(key)
        ttl = max(1, int(self.app.config.get("SCHEDULER_PATH_PROBE_TTL", 30)))
        if cached and (now() - cached[0]).total_seconds() <= ttl:
            return cached[1], cached[2]
        try:
            code, _, err = ssh_manager.execute(server, f"test -d {shlex.quote(remote_cwd)}", timeout=10)
            available = code == 0
            message = "" if available else (err.strip() or "directory does not exist")
        except Exception as exc:
            available = False
            message = str(exc)
        self._path_cache[key] = (now(), available, message)
        return available, message

    def _find_placement(
        self,
        job: Job,
        excluded_gpus: set[tuple[str, int]] | None = None,
        jobs_ahead: int = 0,
    ) -> tuple[Server, list[int], str] | None:
        effective_excluded = set(excluded_gpus or set())
        effective_excluded.update(
            (lease.server_name, int(lease.gpu_index))
            for lease in ResourceLease.query.all()
        )
        mode = job.placement_mode or "pinned"
        if mode != "auto":
            server_name = job.requested_server or job.server_name
            server = Server.query.filter_by(name=server_name).first()
            if server and not server.schedule_enabled:
                self._set_wait(job,"blocked",f"Scheduling disabled on {server.name}")
                return None
            if not server:
                self._set_wait(job, "blocked", f"Pinned server {server_name!r} not found")
                return None
            if not job.cpu_only and self._protected_hosts.get(server.name,job.id)!=job.id:
                self._set_wait(job,"waiting",f"GPU group protected for job #{self._protected_hosts[server.name]}")
                return None
            snapshot = self.inventory.get_server(server.name) if self.inventory else None
            if not snapshot or snapshot.get("status") != "online" or snapshot.get("stale"):
                self._set_wait(job, "blocked", f"Pinned server {server.name} is offline or stale")
                return None
            requested_gpus = (job.requested_gpus or job.gpus or "").strip()
            if job.cpu_only:
                gpu_ids = []
            elif requested_gpus.lower() == "all":
                gpu_ids = [gpu["gpu_index"] for gpu in snapshot.get("gpus", [])]
            else:
                gpu_ids = job.requested_gpu_list()
                if not gpu_ids:
                    self._set_wait(job, "blocked", "Pinned GPU request is empty; use cpu_only=true for CPU-only work")
                    return None
            if not self._leases_free(server.name, gpu_ids):
                self._set_wait(job, "blocked", f"Pinned GPUs {gpu_ids} are reserved")
                return None
            if any((server.name, gpu_id) in effective_excluded for gpu_id in gpu_ids):
                self._set_wait(job, "waiting", f"Pinned GPUs {gpu_ids} are assigned to an earlier queued job this cycle")
                return None
            if not job.cpu_only:
                policy = admission_policy_from_settings(self.app)
                reasons = gpu_idle_reasons(gpu_ids, snapshot.get("gpus", []), policy["util"], policy["mem"], policy["ignore_gpu_util"])
                if reasons:
                    self._set_wait(job, "blocked", reasons[0], reasons)
                    return None
            remote_cwd = resolve_server_path(server, job.cwd)
            available, message = self._workspace_available(server, remote_cwd)
            if not available:
                self._set_wait(job, "blocked", f"Working directory is unavailable on {server.name}: {remote_cwd}: {message}")
                return None
            ready, message = self.conda_manager.ensure_for_job(job, server) if self.conda_manager else (True, "")
            if not ready:
                self._set_wait(job, "preparing", message)
                return None
            return server, gpu_ids, remote_cwd

        try:
            gpu_count = int(job.gpu_count)
        except (TypeError, ValueError):
            gpu_count = 0
        if job.cpu_only:
            allowed = parse_name_set(job.allowed_servers)
            for name in sorted(allowed - parse_name_set(job.excluded_servers)):
                server = Server.query.filter_by(name=name).first()
                snap = self.inventory.get_server(name) if self.inventory else None
                if not server or not server.schedule_enabled or not snap or snap.get("stale") or snap["status"] != "online":
                    continue
                cwd = resolve_server_path(server, job.cwd)
                if not self._workspace_available(server, cwd)[0] or not self._inputs_available(job,server):
                    continue
                if self.conda_manager and not self.conda_manager.ensure_for_job(job, server)[0]:
                    continue
                return server, [], cwd
            self._set_wait(job, "waiting", "No allowed CPU host has a ready workspace and environment")
            return None
        if gpu_count < 1:
            self._set_wait(job, "blocked", "Auto GPU jobs require gpu_count >= 1; use pinned cpu_only for CPU-only work")
            return None
        allowed = parse_name_set(job.allowed_servers)
        excluded = parse_name_set(job.excluded_servers)
        candidates = self.inventory.recommend(
            gpu_count=gpu_count,
            gpu_type=job.gpu_type or "",
            min_gpu_memory_mb=max(0, int(job.min_gpu_memory_mb or 0)),
            allowed_servers=allowed or None,
            excluded_servers=excluded or None,
            require_contiguous=bool(job.require_contiguous),
            excluded_gpus=effective_excluded,
        ) if self.inventory else []
        # Defense in depth for older/custom inventory implementations that do
        # not yet honor excluded_gpus.
        candidates = [
            item for item in candidates
            if self._leases_free(item["server"], item["gpus"])
            and not any((item["server"], gpu_id) in effective_excluded for gpu_id in item["gpus"])
        ]
        if candidates:
            candidates=[c for c in candidates if self._protected_hosts.get(c["server"],job.id)==job.id]
            if not candidates:
                self._set_wait(job,"waiting","Eligible hosts are protecting a waiting multi-GPU job")
                return None
        if not candidates:
            diagnostics = self.inventory.capacity_diagnostics(
                gpu_count=gpu_count,
                gpu_type=job.gpu_type or "",
                min_gpu_memory_mb=max(0, int(job.min_gpu_memory_mb or 0)),
                allowed_servers=allowed or None,
                excluded_servers=excluded or None,
                excluded_gpus=effective_excluded,
            ) if self.inventory and hasattr(self.inventory, "capacity_diagnostics") else {}
            if diagnostics.get("impossible") and allowed and self.inventory and hasattr(self.inventory,"get_server") and any(
                (self.inventory.get_server(n) or {}).get("status")!="online" for n in allowed):
                self._set_wait(job,"waiting","Allowed host offline; matching capacity is unknown")
            elif diagnostics.get("impossible"):
                message = (
                    f"Configuration cannot satisfy {diagnostics.get('required')} GPU(s) on one server; "
                    f"at most {diagnostics.get('max_configured_on_server', 0)} matching GPU(s) are configured"
                )
                self._set_wait(job, "blocked", message)
            elif diagnostics:
                matching = int(diagnostics.get("configured_total", 0))
                noun = "GPU is" if matching == 1 else "GPUs are"
                ahead = f"; {jobs_ahead} higher-priority or earlier job(s) are ahead in this queue" if jobs_ahead else ""
                available = diagnostics.get("available_total", 0)
                if available:
                    best = diagnostics.get("max_available_on_server", 0)
                    reason = f"{available} matching GPU(s) free across eligible hosts; at most {best} on one host; need {gpu_count} together"
                    if job.require_contiguous:
                        reason += f" (largest contiguous group: {diagnostics.get('max_contiguous_on_server', 0)})"
                else:
                    reason = f"{matching} matching {noun} busy, reserved or unavailable"
                self._set_wait(job, "waiting", f"Waiting: {reason}{ahead}")
            else:
                self._set_wait(job, "waiting", "Waiting for matching GPUs to become available")
            return None

        missing_env = []
        path_failures = []
        for candidate in candidates:
            server = Server.query.filter_by(name=candidate["server"]).first()
            if not server:
                continue
            remote_cwd = resolve_server_path(server, job.cwd)
            available, path_message = self._workspace_available(server, remote_cwd)
            if not available:
                path_failures.append(f"{server.name}: {remote_cwd}: {path_message}")
                continue
            if not self._inputs_available(job,server):
                path_failures.append(f"{server.name}: required input artifact is unreadable")
                continue
            if self.conda_manager:
                try:
                    if job.conda_env and not self.conda_manager.job_env_matches(job, server):
                        missing_env.append(server)
                        continue
                except Exception as exc:
                    path_failures.append(f"{server.name}: environment inspection failed: {exc}")
                    missing_env.append(server)
                    continue
            return server, candidate["gpus"], remote_cwd

        if missing_env and self.conda_manager:
            ready, message = self.conda_manager.ensure_for_job(job, missing_env[0])
            if not ready:
                self._set_wait(job, "preparing", message)
                return None
        if path_failures and not missing_env:
            self._set_wait(job, "blocked", "No candidate server can access the working directory", path_failures)
            return None
        details = path_failures or [server.name for server in missing_env]
        self._set_wait(job, "blocked", f"Conda environment {job.conda_env!r} is unavailable or incompatible on candidate servers", details)
        return None

    def _occupied_by_running_jobs(self, server_name: str) -> set[int]:
        occupied = set()
        for running in Job.query.filter_by(server_name=server_name, status=JobStatus.RUNNING).all():
            if not job_allows_gpu_overlap(running):
                occupied.update(running.gpu_list())
        return occupied

    def _revalidate_and_launch(
        self,
        server: Server,
        job: Job,
        gpu_ids: list[int],
        remote_cwd: str,
        force_overlap: bool = False,
        ignore_gpu_util: bool | None = None,
        idle_util_threshold: int | None = None,
        idle_mem_threshold_mb: int | None = None,
    ) -> tuple[bool, str]:
        if not job.cpu_only:
            rules = resident_rules()
            if "workflow" in self.app.blueprints or any((server.name,idx) in rules for idx in gpu_ids):
                metrics = ssh_manager.get_gpu_metrics_with_processes(server)
                for gpu in metrics:
                    annotate_resident(gpu,rules.get((server.name,gpu["gpu_index"])))
                    if gpu["gpu_index"] in gpu_ids:
                        if gpu.get("process_error") or (not force_overlap and gpu.get("admission_process_blocked", gpu.get("processes"))):
                            return False, "GPU process telemetry changed or another process is active"
                        if gpu["mem_total"]-gpu["mem_used"] < (job.min_gpu_memory_mb or 0):
                            return False, "Insufficient free GPU memory at launch"
                    if (gpu["gpu_index"] in gpu_ids and gpu.get("resident_memory_mb",0)
                            and gpu["mem_total"]-gpu["mem_used"] < (job.min_gpu_memory_mb or 0)):
                        return False, "Insufficient free memory beside the resident allocation"
            else:
                metrics = ssh_manager.get_gpu_metrics(server)
            self._save_gpu_metrics(server.name, metrics)
            policy = admission_policy_from_settings(self.app)
            util_threshold = policy["util"] if idle_util_threshold is None else idle_util_threshold
            mem_threshold = policy["mem"] if idle_mem_threshold_mb is None else idle_mem_threshold_mb
            ignore_util = policy["ignore_gpu_util"] if ignore_gpu_util is None else ignore_gpu_util
            reasons = gpu_idle_reasons(gpu_ids, metrics, util_threshold, mem_threshold, ignore_util)
            if reasons:
                db.session.rollback()
                return False, "; ".join(reasons)
            overlap = set(gpu_ids) & self._occupied_by_running_jobs(server.name)
            if overlap and not force_overlap and not job_ignores_running_lock(job):
                return False, f"GPUs overlap running gpuq jobs: {sorted(overlap)}"
        code, _, err = ssh_manager.execute(server, f"test -d {shlex.quote(remote_cwd)}", timeout=10)
        if code != 0:
            return False, f"Working directory is unavailable on {server.name}: {remote_cwd}: {err}"

        try:
            for gpu_id in gpu_ids:
                db.session.add(ResourceLease(job_id=job.id, server_name=server.name, gpu_index=gpu_id))
            job.assigned_server = server.name
            job.assigned_gpus = ",".join(str(gpu_id) for gpu_id in gpu_ids)
            job.server_name = server.name
            job.gpus = job.assigned_gpus
            self._prepare_launch(job,remote_cwd)
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            return False, "One or more GPUs were reserved by another placement"

        self._launch_job(server, job, remote_cwd)
        db.session.refresh(job)
        if job.status == JobStatus.RUNNING:
            self._wait_reasons.pop(job.id, None)
            resource = "CPU-only" if job.cpu_only else f"GPUs {gpu_ids}"
            return True, f"started on {server.name} {resource}"
        if job.preparation_status != "launching":
            self._release_leases(job.id)
        return False, job.preparation_message or job.notes or "launch failed"

    def launch_job_now(
        self,
        job: Job,
        force_overlap: bool = False,
        ignore_gpu_util: bool = False,
        idle_util_threshold: int | None = None,
        idle_mem_threshold_mb: int | None = None,
    ) -> tuple[bool, str]:
        with self._launch_lock:
            db.session.refresh(job)
            if job.preparation_status == "launching":
                return False, "Launch already in progress"
            if job.status != JobStatus.QUEUED:
                return False, f"job status is {job.status}, expected queued"
            concurrency_reason = self._concurrency_wait(job)
            if concurrency_reason:
                return False, concurrency_reason
            placement = self._find_placement(job)
            if not placement:
                reason = self.explain_job(job)
                return False, reason.get("message", "no placement available")
            server, gpu_ids, remote_cwd = placement
            return self._revalidate_and_launch(
                server,
                job,
                gpu_ids,
                remote_cwd,
                force_overlap=force_overlap,
                ignore_gpu_util=ignore_gpu_util,
                idle_util_threshold=idle_util_threshold,
                idle_mem_threshold_mb=idle_mem_threshold_mb,
            )

    def _launch_job(self, server: Server, job: Job, remote_cwd: str):
        session_name = job.screen_session
        log_path = job.log_path
        cuda_devices = job.assigned_gpus or job.gpus or ""
        conda_activation = "" if (job.conda_policy or "existing") == "none" else (job.resolved_conda_path or job.conda_env or "")
        script = build_wrapper_script(
            {
                "id": job.id,
                "server_name": server.name,
                "cwd": remote_cwd,
                "command": resolve_server_command(server, job.command),
            },
            server.conda_path or "",
            conda_activation,
            cuda_devices,
            cpu_only=bool(job.cpu_only),
        )
        try:
            if not ssh_manager.launch_screen_job(server, session_name, script, log_path):
                raise RuntimeError("Screen session failed to start")
            job.status = JobStatus.RUNNING
            job.started_at = now()
            job.preparation_status = "ready"
            job.preparation_message = ""
            job.screen_session = session_name
            job.log_path = log_path
            db.session.commit()
            if "workflow" in self.app.blueprints:
                from workflow import PlacementEvent
                db.session.add(PlacementEvent(job_id=job.id, detail={"status":"started","server":server.name,"gpus":job.gpu_list()}))
                db.session.commit()
            self._emit("job_updated", job.to_dict())
        except Exception as exc:
            job.preparation_message = f"Unconfirmed remote launch: {exc}"
            db.session.commit()

    def _check_running_job(self, server: Server, job: Job):
        if not job.screen_session:
            return
        try:
            exists = ssh_manager.screen_exists(server, job.screen_session)
        except Exception:
            return
        if exists:
            return
        exit_code = None
        log_content = ""
        if job.log_path:
            try:
                log_content = ssh_manager.read_remote_file(server, job.log_path, tail=240)
                apply_job_progress(job, parse_job_progress(log_content))
                for line in reversed(log_content.splitlines()):
                    if "exit_code:" in line:
                        exit_code = int(line.split("exit_code:")[-1].strip())
                        break
            except Exception:
                pass
        job.exit_code = exit_code if exit_code is not None else -1
        if exit_code == 0:
            job.status = JobStatus.COMPLETED
        elif job.flow_complete:
            job.status = JobStatus.COMPLETED_WITH_WARNINGS
            if not job.cleanup_warning:
                job.cleanup_warning = job.last_error or f"cleanup exited with code {job.exit_code}"
        elif exit_code is None:
            job.status = JobStatus.LOST
            if not job.last_error:
                job.last_error = "process disappeared without a recorded exit code"
                job.failure_stage = job.progress_stage or "runtime"
        else:
            job.status = JobStatus.FAILED
        job.finished_at = now()
        # Remote checks can outlive a concurrent /stop request. Compare against
        # the persisted running state atomically, without flushing stale ORM
        # status first; a cancellation must not become a spurious LOST alert.
        changes = {column.key: getattr(job, column.key)
                   for column in sqlalchemy_inspect(job).mapper.column_attrs
                   if sqlalchemy_inspect(job).attrs[column.key].history.has_changes()}
        with db.session.no_autoflush:
            changed = Job.query.filter_by(id=job.id, status=JobStatus.RUNNING).update(
                changes, synchronize_session=False)
        if changed != 1:
            db.session.rollback()
            return
        db.session.commit()
        db.session.expire(job)
        freed_gpu_ids = sorted(
            int(lease.gpu_index)
            for lease in ResourceLease.query.filter_by(job_id=job.id, server_name=server.name).all()
        )
        policy = admission_policy_from_settings(self.app)
        if freed_gpu_ids and policy.get("direct_lease_handoff") and server.schedule_enabled:
            self._direct_lease_handoff(server, job, freed_gpu_ids, policy)
        else:
            self._release_leases(job.id, commit=False)
            db.session.commit()
        self._emit("job_updated", job.to_dict())
        self._notify(job)

    @staticmethod
    def _select_contiguous(gpu_ids: list[int], count: int) -> list[int] | None:
        ordered = sorted(gpu_ids)
        if len(ordered) < count:
            return None
        for idx in range(len(ordered) - count + 1):
            window = ordered[idx:idx + count]
            if window[-1] - window[0] == count - 1:
                return window
        return None

    def _direct_lease_handoff(self, server: Server, finished_job: Job, freed_gpu_ids: list[int], policy: dict[str, Any]):
        """Immediately transfer freed GPUs to eligible queued jobs without resetting idle streak."""
        with self._launch_lock:
            remaining = sorted(set(freed_gpu_ids))
            try:
                metrics = ssh_manager.get_gpu_metrics_with_processes(server)
                rules = resident_rules()
                for gpu in metrics:
                    annotate_resident(gpu, rules.get((server.name, gpu["gpu_index"])))
            except Exception as exc:
                print(f"[scheduler] direct handoff probe failed on {server.name}: {exc}", flush=True)
                self._release_leases(finished_job.id, commit=False)
                db.session.commit()
                return

            by_index = {int(gpu["gpu_index"]): gpu for gpu in metrics}
            occupied = self._occupied_by_running_jobs(server.name)
            clean_pool: list[int] = []
            for gpu_id in remaining:
                gpu = by_index.get(gpu_id)
                if not gpu or gpu_id in occupied:
                    continue
                if gpu.get("admission_process_blocked", gpu.get("processes")):
                    continue
                reasons = gpu_idle_reasons(
                    [gpu_id], metrics, policy["util"], policy["mem"], policy["ignore_gpu_util"]
                )
                if not reasons:
                    clean_pool.append(gpu_id)

            queued = self._ordered_queue()
            for candidate in queued:
                if not clean_pool:
                    break
                if self._protected_hosts.get(server.name,candidate.id)!=candidate.id:
                    continue
                if candidate.cpu_only:
                    continue
                if candidate.scheduled_after and candidate.scheduled_after > now():
                    continue
                if self._concurrency_wait(candidate):
                    continue
                hold = max(0, int(candidate.launch_hold_s or 0))
                age = (now() - candidate.created_at).total_seconds() if candidate.created_at else hold
                if age < hold:
                    continue
                if candidate.preparation_status in ("migrating", "failed"):
                    continue

                mode = candidate.placement_mode or "pinned"
                chosen: list[int] | None = None
                if mode != "auto":
                    target_server = candidate.requested_server or candidate.server_name
                    if target_server != server.name:
                        continue
                    req_raw = (candidate.requested_gpus or candidate.gpus or "").strip()
                    if req_raw.lower() == "all":
                        req_ids = sorted(by_index.keys())
                    else:
                        req_ids = candidate.requested_gpu_list()
                    if not req_ids or not set(req_ids).issubset(set(clean_pool)):
                        continue
                    chosen = sorted(req_ids)
                else:
                    allowed = parse_name_set(candidate.allowed_servers)
                    excluded = parse_name_set(candidate.excluded_servers)
                    if allowed and server.name not in allowed:
                        continue
                    if excluded and server.name in excluded:
                        continue
                    try:
                        gpu_count = int(candidate.gpu_count)
                    except (TypeError, ValueError):
                        continue
                    if gpu_count < 1 or gpu_count > len(clean_pool):
                        continue
                    type_needle = (candidate.gpu_type or "").strip().lower()
                    min_mem = max(0, int(candidate.min_gpu_memory_mb or 0))
                    matching = []
                    for gid in clean_pool:
                        g = by_index[gid]
                        if type_needle and not any(t in str(g.get("name","")).lower() for t in type_needle.split("|")):
                            continue
                        avail_mem = max(0, int(g.get("mem_total", 0)) - int(g.get("mem_used", 0)))
                        if avail_mem < min_mem:
                            continue
                        matching.append(gid)
                    if len(matching) < gpu_count:
                        continue
                    if candidate.require_contiguous:
                        chosen = self._select_contiguous(matching, gpu_count)
                    else:
                        chosen = matching[:gpu_count]
                    if not chosen:
                        continue

                remote_cwd = resolve_server_path(server, candidate.cwd)
                available, _ = self._workspace_available(server, remote_cwd)
                if not available or not self._inputs_available(candidate,server):
                    continue
                if self.conda_manager:
                    try:
                        if candidate.conda_env and not self.conda_manager.job_env_matches(candidate, server):
                            continue
                    except Exception:
                        continue

                try:
                    ResourceLease.query.filter(
                        ResourceLease.job_id == finished_job.id,
                        ResourceLease.server_name == server.name,
                        ResourceLease.gpu_index.in_(chosen),
                    ).delete(synchronize_session=False)
                    for gid in chosen:
                        db.session.add(ResourceLease(job_id=candidate.id, server_name=server.name, gpu_index=gid))
                    candidate.assigned_server = server.name
                    candidate.assigned_gpus = ",".join(str(gid) for gid in chosen)
                    candidate.server_name = server.name
                    candidate.gpus = candidate.assigned_gpus
                    self._prepare_launch(candidate,remote_cwd)
                    db.session.commit()
                except IntegrityError:
                    db.session.rollback()
                    continue

                self._launch_job(server, candidate, remote_cwd)
                db.session.refresh(candidate)
                if candidate.status == JobStatus.RUNNING:
                    self._wait_reasons.pop(candidate.id, None)
                    clean_pool = [gid for gid in clean_pool if gid not in chosen]
                    print(
                        f"[scheduler] direct handoff #{finished_job.id} -> #{candidate.id} on {server.name}:{chosen}",
                        flush=True,
                    )
                elif candidate.preparation_status != "launching":
                    self._release_leases(candidate.id)

            self._release_leases(finished_job.id, commit=False)
            db.session.commit()

    def _release_leases(self, job_id: int, commit: bool = True):
        ResourceLease.query.filter_by(job_id=job_id).delete(synchronize_session=False)
        if commit:
            db.session.commit()

    def release_job(self, job_id: int):
        self._release_leases(job_id)

    def _save_gpu_metrics(self, server_name: str, metrics: list[dict]):
        old = GPUMetric.query.filter_by(server_name=server_name).order_by(GPUMetric.timestamp.desc()).offset(100).all()
        for metric in old:
            db.session.delete(metric)
        timestamp = now()
        for metric in metrics:
            db.session.add(GPUMetric(
                server_name=server_name,
                gpu_index=metric["gpu_index"],
                name=metric["name"],
                util=metric["util"],
                mem_used=metric["mem_used"],
                mem_total=metric["mem_total"],
                timestamp=timestamp,
            ))

    def _notify(self, job: Job):
        try:
            from api.settings import load_settings
            from notify import notify_job_done
            settings = load_settings()
            webhook = settings.get("dingtalk_webhook", "")
            if not webhook:
                return
            should_notify = (
                (job.status in (JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS) and settings.get("notify_on_complete", True))
                or (job.status in (JobStatus.FAILED, JobStatus.LOST) and settings.get("notify_on_failure", True))
            )
            if should_notify:
                notify_job_done(webhook, job.to_dict(), settings.get("dingtalk_secret", ""), "")
        except Exception as exc:
            print(f"[scheduler] notification error: {exc}", flush=True)

    def _prune_history(self):
        history_limit = int(self.app.config.get("SCHEDULER_HISTORY_LIMIT", 0) or 0)
        if history_limit <= 0:
            return
        for status in (
            JobStatus.COMPLETED, JobStatus.COMPLETED_WITH_WARNINGS,
            JobStatus.FAILED, JobStatus.LOST, JobStatus.CANCELED,
        ):
            jobs = Job.query.filter_by(status=status).order_by(Job.finished_at.desc()).all()
            for job in jobs[history_limit:]:
                db.session.delete(job)
        db.session.commit()

    def job_activity(self, job: Job, probe_remote: bool = False) -> dict[str, Any]:
        reference = job.started_at or job.created_at
        end = job.finished_at or now()
        runtime_seconds = max(0, int((end - reference).total_seconds())) if reference else 0
        activity: dict[str, Any] = {
            "runtime_seconds": runtime_seconds,
            "process_alive": None,
            "gpu_util": None,
            "gpu_mem_used_mb": None,
            "gpu_sample_at": None,
            "log_updated_at": None,
            "log_age_seconds": None,
        }
        server_name = job.assigned_server or job.server_name
        gpu_ids = set(job.gpu_list())
        snapshot = self.inventory.get_server(server_name) if self.inventory and server_name else None
        if snapshot:
            gpus = [gpu for gpu in snapshot.get("gpus", []) if int(gpu.get("gpu_index", -1)) in gpu_ids]
            if gpus:
                activity["gpu_util"] = max(int(gpu.get("util", 0)) for gpu in gpus)
                activity["gpu_mem_used_mb"] = sum(int(gpu.get("mem_used", 0)) for gpu in gpus)
                activity["gpu_sample_at"] = snapshot.get("collected_at")
                attributed = any(
                    any(item.get("job_id") == job.id for item in gpu.get("processes", []))
                    for gpu in gpus
                )
                if attributed:
                    activity["process_alive"] = True
        if probe_remote and job.status == JobStatus.RUNNING and server_name:
            server = Server.query.filter_by(name=server_name).first()
            if server and job.screen_session:
                try:
                    activity["process_alive"] = ssh_manager.screen_exists(server, job.screen_session)
                except Exception:
                    pass
            if server and job.log_path:
                try:
                    code, out, _ = ssh_manager.execute(server, f"stat -c %Y -- {shlex.quote(job.log_path)}", timeout=10)
                    if code == 0:
                        modified = dt.datetime.utcfromtimestamp(int(out.strip()))
                        activity["log_updated_at"] = modified.isoformat()
                        activity["log_age_seconds"] = max(0, int((now() - modified).total_seconds()))
                except Exception:
                    pass
        return activity

    def refresh_job_progress(self, job: Job) -> dict[str, Any]:
        if not job.log_path or not job.server_name:
            return {}
        server = Server.query.filter_by(name=job.server_name).first()
        if not server:
            return {}
        try:
            log_content = ssh_manager.read_remote_file(server, job.log_path, tail=240)
            progress = parse_job_progress(log_content)
            if apply_job_progress(job, progress):
                db.session.commit()
            return progress
        except Exception:
            # A failed flush/commit invalidates this scoped session. Roll it
            # back before the caller serializes or probes the job again.
            db.session.rollback()
            return {}

    def _emit(self, event: str, data: Any):
        if self.socketio:
            self.socketio.emit(event, data, namespace="/")
