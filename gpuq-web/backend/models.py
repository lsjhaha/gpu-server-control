import datetime as dt
import enum

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Many-to-many association table: jobs <-> tags
job_tags = db.Table(
    "job_tags",
    db.Column("job_id", db.Integer, db.ForeignKey("jobs.id"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("tags.id"), primary_key=True),
)


class JobStatus(str, enum.Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"
    LOST = "lost"
    CANCELED = "canceled"


class ServerStatus(str, enum.Enum):
    ONLINE = "online"
    OFFLINE = "offline"
    UNKNOWN = "unknown"


class Tag(db.Model):
    __tablename__ = "tags"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), unique=True, nullable=False)
    description = db.Column(db.Text, default="")
    color = db.Column(db.String(16), default="#58a6ff")  # hex color for UI
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "color": self.color,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Server(db.Model):
    __tablename__ = "servers"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(128), unique=True, nullable=False)
    host = db.Column(db.String(256), nullable=False)
    port = db.Column(db.Integer, default=22)
    username = db.Column(db.String(128), nullable=False)
    auth_type = db.Column(db.String(32), default="key")  # key | password
    password_enc = db.Column(db.Text, default="")  # base64 encoded
    jump_host = db.Column(db.String(256), default="")
    jump_port = db.Column(db.Integer, default=22)
    jump_username = db.Column(db.String(128), default="")
    jump_auth_type = db.Column(db.String(32), default="key")
    jump_password_enc = db.Column(db.Text, default="")
    conda_path = db.Column(db.String(512), default="")
    gpu_count = db.Column(db.Integer, default=0)
    schedule_enabled = db.Column(db.Boolean, default=True)
    labels = db.Column(db.Text, default="")
    shared_pack_dir = db.Column(db.String(1024), default="")
    path_mappings = db.Column(db.Text, default="{}")
    status = db.Column(db.String(32), default=ServerStatus.UNKNOWN)
    last_seen = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "host": self.host,
            "port": self.port,
            "username": self.username,
            "auth_type": self.auth_type,
            "jump_host": self.jump_host,
            "jump_port": self.jump_port,
            "jump_username": self.jump_username,
            "jump_auth_type": self.jump_auth_type,
            "has_jump_password": bool(self.jump_password_enc),
            "conda_path": self.conda_path,
            "gpu_count": self.gpu_count,
            "schedule_enabled": bool(self.schedule_enabled),
            "labels": self.labels or "",
            "shared_pack_dir": self.shared_pack_dir or "",
            "path_mappings": self.path_mappings or "{}",
            "status": self.status,
            "last_seen": self.last_seen.isoformat() if self.last_seen else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Job(db.Model):
    __tablename__ = "jobs"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(256), nullable=False)
    server_name = db.Column(db.String(128), nullable=False)
    queue = db.Column(db.String(128), default="default")
    priority = db.Column(db.Integer, default=0)
    status = db.Column(db.String(32), default=JobStatus.QUEUED)
    cwd = db.Column(db.String(1024), nullable=False)
    command = db.Column(db.Text, nullable=False)
    conda_env = db.Column(db.String(256), default="")
    gpus = db.Column(db.String(256), default="")  # comma-separated
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)
    screen_session = db.Column(db.String(256), nullable=True)
    log_path = db.Column(db.String(1024), nullable=True)
    exit_code = db.Column(db.Integer, nullable=True)
    launch_hold_s = db.Column(db.Integer, default=0)
    scheduled_after = db.Column(db.DateTime, nullable=True)
    idle_util_threshold = db.Column(db.Integer, nullable=True)  # None = use global
    idle_mem_threshold_mb = db.Column(db.Integer, nullable=True)
    idle_streak_required = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, default="")
    description = db.Column(db.Text, default="")
    placement_mode = db.Column(db.String(32), default="pinned")
    requested_server = db.Column(db.String(128), default="")
    requested_gpus = db.Column(db.String(256), default="")
    gpu_count = db.Column(db.Integer, default=0)
    cpu_only = db.Column(db.Boolean, default=False)
    gpu_type = db.Column(db.String(128), default="")
    min_gpu_memory_mb = db.Column(db.Integer, default=0)
    allowed_servers = db.Column(db.Text, default="")
    excluded_servers = db.Column(db.Text, default="")
    require_contiguous = db.Column(db.Boolean, default=False)
    assigned_server = db.Column(db.String(128), default="")
    assigned_gpus = db.Column(db.String(256), default="")
    conda_policy = db.Column(db.String(32), default="existing")
    conda_source_server = db.Column(db.String(128), default="")
    conda_fingerprint = db.Column(db.String(128), default="")
    resolved_conda_path = db.Column(db.String(1024), default="")
    verify_imports = db.Column(db.Text, default="")
    preparation_status = db.Column(db.String(32), default="ready")
    preparation_message = db.Column(db.Text, default="")
    workspace_profile = db.Column(db.String(128), default="")
    io_resource = db.Column(db.String(128), default="")
    progress_stage = db.Column(db.String(128), default="")
    progress_observed = db.Column(db.Boolean, default=False)
    progress_current = db.Column(db.Integer, default=0)
    progress_total = db.Column(db.Integer, default=0)
    tool_error_count = db.Column(db.Integer, default=0)
    last_heartbeat = db.Column(db.DateTime, nullable=True)
    mission_report = db.Column(db.String(1024), default="")
    flow_complete = db.Column(db.Boolean, default=False)
    last_error = db.Column(db.String(512), default="")
    failure_stage = db.Column(db.String(128), default="")
    cleanup_warning = db.Column(db.String(512), default="")

    # Many-to-many relationship with tags
    tags = db.relationship("Tag", secondary=job_tags, lazy="subquery",
                           backref=db.backref("jobs", lazy=True))

    def gpu_list(self):
        raw = self.assigned_gpus or self.gpus
        if not raw:
            return []
        return [int(g) for g in raw.split(",") if g.strip()]

    def requested_gpu_list(self):
        raw = self.requested_gpus or (self.gpus if self.placement_mode != "auto" else "")
        if not raw:
            return []
        return [int(g) for g in raw.split(",") if g.strip()]

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "server_name": self.server_name,
            "queue": self.queue,
            "priority": self.priority,
            "status": self.status,
            "cwd": self.cwd,
            "command": self.command,
            "conda_env": self.conda_env,
            "gpus": self.gpus,
            "gpu_list": self.gpu_list(),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "screen_session": self.screen_session,
            "log_path": self.log_path,
            "exit_code": self.exit_code,
            "launch_hold_s": self.launch_hold_s,
            "scheduled_after": self.scheduled_after.isoformat() if self.scheduled_after else None,
            "idle_util_threshold": self.idle_util_threshold,
            "idle_mem_threshold_mb": self.idle_mem_threshold_mb,
            "idle_streak_required": self.idle_streak_required,
            "notes": self.notes,
            "description": self.description,
            "placement_mode": self.placement_mode or "pinned",
            "requested_server": self.requested_server or "",
            "requested_gpus": self.requested_gpus or "",
            "requested_gpu_list": self.requested_gpu_list(),
            "gpu_count": self.gpu_count or 0,
            "cpu_only": bool(self.cpu_only),
            "gpu_type": self.gpu_type or "",
            "min_gpu_memory_mb": self.min_gpu_memory_mb or 0,
            "allowed_servers": self.allowed_servers or "",
            "excluded_servers": self.excluded_servers or "",
            "require_contiguous": bool(self.require_contiguous),
            "assigned_server": self.assigned_server or "",
            "assigned_gpus": self.assigned_gpus or "",
            "conda_policy": self.conda_policy or "existing",
            "conda_source_server": self.conda_source_server or "",
            "conda_fingerprint": self.conda_fingerprint or "",
            "resolved_conda_path": self.resolved_conda_path or "",
            "verify_imports": self.verify_imports or "",
            "preparation_status": self.preparation_status or "ready",
            "preparation_message": self.preparation_message or "",
            "workspace_profile": self.workspace_profile or "",
            "io_resource": self.io_resource or "",
            "progress_stage": self.progress_stage or "",
            "progress_current": self.progress_current or 0,
            "progress_total": self.progress_total or 0,
            "tool_error_count": self.tool_error_count or 0,
            "last_heartbeat": self.last_heartbeat.isoformat() if self.last_heartbeat else None,
            "mission_report": self.mission_report or "",
            "flow_complete": bool(self.flow_complete),
            "last_error": self.last_error or "",
            "failure_stage": self.failure_stage or "",
            "cleanup_warning": self.cleanup_warning or "",
            "tags": [t.to_dict() for t in self.tags],
        }


class ResourceLease(db.Model):
    __tablename__ = "resource_leases"
    __table_args__ = (db.UniqueConstraint("server_name", "gpu_index", name="uq_active_gpu_lease"),)

    id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey("jobs.id"), nullable=False, index=True)
    server_name = db.Column(db.String(128), nullable=False)
    gpu_index = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "job_id": self.job_id,
            "server_name": self.server_name,
            "gpu_index": self.gpu_index,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
        }


class CondaMigration(db.Model):
    __tablename__ = "conda_migrations"

    id = db.Column(db.Integer, primary_key=True)
    source_server = db.Column(db.String(128), nullable=False)
    target_server = db.Column(db.String(128), nullable=False)
    env_name = db.Column(db.String(256), nullable=False)
    target_path = db.Column(db.String(1024), default="")
    verify_imports = db.Column(db.Text, default="")
    status = db.Column(db.String(32), default="pending")
    stage = db.Column(db.String(32), default="pending")
    message = db.Column(db.Text, default="")
    archive = db.Column(db.String(1024), default="")
    archive_sha256 = db.Column(db.String(64), default="")
    archive_size = db.Column(db.BigInteger, default=0)
    env_size_kb = db.Column(db.BigInteger, default=0)
    source_fingerprint = db.Column(db.String(128), default="")
    environment_manifest = db.Column(db.Text, default="")
    requested_by_job_id = db.Column(db.Integer, db.ForeignKey("jobs.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=dt.datetime.utcnow)
    started_at = db.Column(db.DateTime, nullable=True)
    finished_at = db.Column(db.DateTime, nullable=True)

    def to_dict(self):
        return {
            "id": self.id,
            "source_server": self.source_server,
            "target_server": self.target_server,
            "env_name": self.env_name,
            "target_path": self.target_path or "",
            "verify_imports": self.verify_imports or "",
            "status": self.status,
            "stage": self.stage,
            "message": self.message or "",
            "archive": self.archive or "",
            "archive_sha256": self.archive_sha256 or "",
            "archive_size": self.archive_size or 0,
            "env_size_kb": self.env_size_kb or 0,
            "source_fingerprint": self.source_fingerprint or "",
            "environment_manifest": self.environment_manifest or "",
            "requested_by_job_id": self.requested_by_job_id,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }


class GPUMetric(db.Model):
    __tablename__ = "gpu_metrics"

    id = db.Column(db.Integer, primary_key=True)
    server_name = db.Column(db.String(128), nullable=False)
    gpu_index = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(256), default="")
    util = db.Column(db.Integer, default=0)
    mem_used = db.Column(db.Integer, default=0)
    mem_total = db.Column(db.Integer, default=0)
    timestamp = db.Column(db.DateTime, default=dt.datetime.utcnow)

    def to_dict(self):
        return {
            "server_name": self.server_name,
            "gpu_index": self.gpu_index,
            "name": self.name,
            "util": self.util,
            "mem_used": self.mem_used,
            "mem_total": self.mem_total,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }
