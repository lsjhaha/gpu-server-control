"""Small, explicit SQLite migrations for existing gpuq-web deployments."""

from sqlalchemy import inspect, text

from models import db


SERVER_COLUMNS = {
    "jump_host": "VARCHAR(256) DEFAULT ''",
    "jump_port": "INTEGER DEFAULT 22",
    "jump_username": "VARCHAR(128) DEFAULT ''",
    "jump_auth_type": "VARCHAR(32) DEFAULT 'key'",
    "jump_password_enc": "TEXT DEFAULT ''",
    "schedule_enabled": "BOOLEAN DEFAULT 1",
    "labels": "TEXT DEFAULT ''",
    "shared_pack_dir": "VARCHAR(1024) DEFAULT ''",
    "path_mappings": "TEXT DEFAULT '{}'",
}

JOB_COLUMNS = {
    "placement_mode": "VARCHAR(32) DEFAULT 'pinned'",
    "requested_server": "VARCHAR(128) DEFAULT ''",
    "requested_gpus": "VARCHAR(256) DEFAULT ''",
    "gpu_count": "INTEGER DEFAULT 0",
    "cpu_only": "BOOLEAN DEFAULT 0",
    "gpu_type": "VARCHAR(128) DEFAULT ''",
    "min_gpu_memory_mb": "INTEGER DEFAULT 0",
    "allowed_servers": "TEXT DEFAULT ''",
    "excluded_servers": "TEXT DEFAULT ''",
    "require_contiguous": "BOOLEAN DEFAULT 0",
    "assigned_server": "VARCHAR(128) DEFAULT ''",
    "assigned_gpus": "VARCHAR(256) DEFAULT ''",
    "conda_policy": "VARCHAR(32) DEFAULT 'existing'",
    "conda_source_server": "VARCHAR(128) DEFAULT ''",
    "conda_fingerprint": "VARCHAR(128) DEFAULT ''",
    "resolved_conda_path": "VARCHAR(1024) DEFAULT ''",
    "verify_imports": "TEXT DEFAULT ''",
    "preparation_status": "VARCHAR(32) DEFAULT 'ready'",
    "preparation_message": "TEXT DEFAULT ''",
    "workspace_profile": "VARCHAR(128) DEFAULT ''",
    "io_resource": "VARCHAR(128) DEFAULT ''",
    "progress_stage": "VARCHAR(128) DEFAULT ''",
    "progress_observed": "BOOLEAN DEFAULT 0",
    "progress_current": "INTEGER DEFAULT 0",
    "progress_total": "INTEGER DEFAULT 0",
    "tool_error_count": "INTEGER DEFAULT 0",
    "last_heartbeat": "DATETIME",
    "mission_report": "VARCHAR(1024) DEFAULT ''",
    "flow_complete": "BOOLEAN DEFAULT 0",
    "last_error": "VARCHAR(512) DEFAULT ''",
    "failure_stage": "VARCHAR(128) DEFAULT ''",
    "cleanup_warning": "VARCHAR(512) DEFAULT ''",
}

CONDA_MIGRATION_COLUMNS = {
    "archive_sha256": "VARCHAR(64) DEFAULT ''",
    "archive_size": "BIGINT DEFAULT 0",
    "env_size_kb": "BIGINT DEFAULT 0",
    "source_fingerprint": "VARCHAR(128) DEFAULT ''",
    "environment_manifest": "TEXT DEFAULT ''",
}


def _ensure_columns(table: str, columns: dict[str, str]):
    existing = {column["name"] for column in inspect(db.engine).get_columns(table)}
    for name, ddl in columns.items():
        if name not in existing:
            db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))


def ensure_schema():
    _ensure_columns("servers", SERVER_COLUMNS)
    _ensure_columns("jobs", JOB_COLUMNS)
    _ensure_columns("conda_migrations", CONDA_MIGRATION_COLUMNS)
    db.session.execute(text(
        "UPDATE jobs SET placement_mode='pinned' "
        "WHERE placement_mode IS NULL OR placement_mode=''"
    ))
    db.session.execute(text(
        "UPDATE jobs SET requested_server=server_name "
        "WHERE placement_mode='pinned' AND (requested_server IS NULL OR requested_server='')"
    ))
    db.session.execute(text(
        "UPDATE jobs SET requested_gpus=gpus "
        "WHERE placement_mode='pinned' AND (requested_gpus IS NULL OR requested_gpus='')"
    ))
    db.session.commit()
