"""Asynchronous Conda migration orchestration and scheduler preflight."""

import concurrent.futures
import datetime as dt
import posixpath
import threading
import time

from models import CondaMigration, Job, Server, db


class CondaMigrationManager:
    def __init__(self, app):
        self.app = app
        self._executor = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="gpuq-conda")
        self._futures: dict[int, concurrent.futures.Future] = {}
        self._env_cache: dict[str, tuple[float, list[dict]]] = {}
        self._details_cache: dict[tuple[str, str, str], tuple[float, dict]] = {}
        self._lock = threading.RLock()

    def start(self):
        with self.app.app_context():
            active = CondaMigration.query.filter(CondaMigration.status.in_(["pending", "running"])).all()
            for migration in active:
                migration.status = "pending"
                migration.stage = "pending"
            db.session.commit()
            ids = [migration.id for migration in active]
        for migration_id in ids:
            self.run_async(migration_id)

    def stop(self):
        self._executor.shutdown(wait=False, cancel_futures=False)

    def list_envs(self, server: Server, max_age: int = 60) -> list[dict]:
        with self._lock:
            cached = self._env_cache.get(server.name)
            if cached and time.monotonic() - cached[0] <= max_age:
                return cached[1]
        from api.conda import list_server_envs
        envs = list_server_envs(server)
        with self._lock:
            self._env_cache[server.name] = (time.monotonic(), envs)
        return envs

    def has_env(self, server: Server, env_name: str) -> bool:
        if not env_name:
            return True
        return any(env["name"] == env_name or env["path"] == env_name for env in self.list_envs(server))

    def inspect_env(self, server: Server, env_name: str, max_age: int = 300, verify_imports: str = "") -> dict:
        if env_name.startswith("/"):
            env = {"name": posixpath.basename(env_name), "path": env_name}
        else:
            env = next(
                (item for item in self.list_envs(server) if item["name"] == env_name or item["path"] == env_name),
                None,
            )
        if not env:
            raise RuntimeError(f"Environment {env_name!r} is missing on {server.name}")
        modules = ",".join(sorted({name.strip() for name in verify_imports.split(",") if name.strip()}))
        key = (server.name, env["path"], modules)
        with self._lock:
            cached = self._details_cache.get(key)
            if cached and time.monotonic() - cached[0] <= max_age:
                return cached[1]
        from api.conda import inspect_environment_path
        details = inspect_environment_path(server, env["path"], modules)
        details["name"] = env["name"]
        with self._lock:
            self._details_cache[key] = (time.monotonic(), details)
        return details

    def ensure_job_fingerprint(self, job: Job, preferred: Server | None = None) -> dict:
        if not job.conda_env or (job.conda_policy or "existing") == "none":
            return {}
        if job.conda_fingerprint and job.conda_source_server:
            source = Server.query.filter_by(name=job.conda_source_server).first()
            if not source:
                raise RuntimeError(f"Conda reference server {job.conda_source_server!r} no longer exists")
            details = self.inspect_env(source, job.conda_env)
            if details["fingerprint"] != job.conda_fingerprint:
                raise RuntimeError(
                    f"Conda environment {job.conda_env!r} changed on reference server {source.name}; "
                    "retry after selecting the intended reference environment"
                )
            return details

        if job.conda_source_server:
            source = Server.query.filter_by(name=job.conda_source_server).first()
            if not source:
                raise RuntimeError(f"Conda reference server {job.conda_source_server!r} not found")
            details = self.inspect_env(source, job.conda_env)
        elif preferred:
            source = preferred
            details = self.inspect_env(source, job.conda_env)
        else:
            matches = []
            for server in Server.query.order_by(Server.name).all():
                try:
                    matches.append((server, self.inspect_env(server, job.conda_env)))
                except Exception:
                    continue
            if not matches:
                raise RuntimeError(f"No server contains Conda environment {job.conda_env!r}")
            grouped = {}
            for server, item in matches:
                grouped.setdefault(item["fingerprint"], []).append((server, item))
            if len(grouped) != 1:
                variants = []
                for fingerprint, entries in grouped.items():
                    names = ",".join(server.name for server, _ in entries)
                    sample = entries[0][1]
                    variants.append(
                        f"{names}={fingerprint[:12]} (python {sample.get('python')}, torch {sample.get('torch', 'n/a')})"
                    )
                raise RuntimeError(
                    f"Conda environment {job.conda_env!r} is ambiguous across servers: "
                    + "; ".join(variants)
                    + ". Set conda_source_server explicitly."
                )
            source, details = matches[0]

        job.conda_source_server = source.name
        job.conda_fingerprint = details["fingerprint"]
        db.session.commit()
        return details

    def job_env_matches(self, job: Job, server: Server) -> bool:
        if not job.conda_env or (job.conda_policy or "existing") == "none":
            job.resolved_conda_path = ""
            return True
        self.ensure_job_fingerprint(job, preferred=server)
        candidates = [job.conda_env]
        ready = CondaMigration.query.filter_by(
            target_server=server.name,
            env_name=job.conda_env,
            source_fingerprint=job.conda_fingerprint,
            status="ready",
        ).order_by(CondaMigration.id.desc()).first()
        if ready and ready.target_path:
            candidates.insert(0, ready.target_path)
        import_error = None
        for candidate in candidates:
            try:
                details = self.inspect_env(server, candidate)
            except Exception:
                continue
            if details["fingerprint"] == job.conda_fingerprint:
                if job.verify_imports:
                    try:
                        checked = self.inspect_env(server,details["path"],verify_imports=job.verify_imports)
                        if checked["fingerprint"] != job.conda_fingerprint:
                            continue
                    except RuntimeError as exc:
                        import_error = exc
                        continue
                job.resolved_conda_path = details["path"]
                db.session.commit()
                return True
        if import_error:
            raise import_error
        return False

    def find_source(self, env_name: str, exclude: str = "", fingerprint: str = "", preferred: str = "") -> Server | None:
        servers = Server.query.order_by(Server.name).all()
        servers.sort(key=lambda item: (item.name != preferred, item.name))
        from api.conda import pack_storage_status
        for server in servers:
            if server.name == exclude:
                continue
            try:
                details = self.inspect_env(server, env_name)
                if fingerprint and details["fingerprint"] != fingerprint:
                    continue
                if pack_storage_status(server)["writable"]:
                    return server
            except Exception:
                continue
        return None

    def submit(
        self,
        source_server: str,
        target_server: str,
        env_name: str,
        target_path: str = "",
        verify_imports: str = "",
        requested_by_job_id: int | None = None,
        source_fingerprint: str = "",
    ) -> CondaMigration:
        with self._lock:
            active = CondaMigration.query.filter(
                CondaMigration.target_server == target_server,
                CondaMigration.env_name == env_name,
                CondaMigration.status.in_(["pending", "running"]),
            ).first()
            if active:
                if source_fingerprint and active.source_fingerprint and active.source_fingerprint != source_fingerprint:
                    raise RuntimeError(
                        f"Migration #{active.id} is already preparing a different {env_name!r} environment on {target_server}"
                    )
                requested = {m.strip() for m in verify_imports.split(",") if m.strip()}
                checking = {m.strip() for m in (active.verify_imports or "").split(",") if m.strip()}
                if (target_path and target_path != active.target_path) or not requested.issubset(checking):
                    raise RuntimeError(f"Migration #{active.id} has different target path or import checks")
                return active
            migration = CondaMigration(
                source_server=source_server,
                target_server=target_server,
                env_name=env_name,
                target_path=target_path,
                verify_imports=verify_imports,
                requested_by_job_id=requested_by_job_id,
                source_fingerprint=source_fingerprint,
            )
            db.session.add(migration)
            db.session.commit()
            self.run_async(migration.id)
            return migration

    def run_async(self, migration_id: int):
        with self._lock:
            existing = self._futures.get(migration_id)
            if existing and not existing.done():
                return
            self._futures[migration_id] = self._executor.submit(self._run, migration_id)

    def _update(self, migration_id: int, **values):
        with self.app.app_context():
            migration = db.session.get(CondaMigration, migration_id)
            if not migration:
                return
            for key, value in values.items():
                setattr(migration, key, value)
            db.session.commit()

    def _run(self, migration_id: int):
        from api.conda import pack_environment, unpack_environment
        try:
            with self.app.app_context():
                migration = db.session.get(CondaMigration, migration_id)
                if not migration:
                    return
                source = Server.query.filter_by(name=migration.source_server).first()
                target = Server.query.filter_by(name=migration.target_server).first()
                if not source or not target:
                    raise RuntimeError("source or target server no longer exists")
                env_name = migration.env_name
                target_path = migration.target_path or ""
                verify_imports = migration.verify_imports or ""
                migration.status = "running"
                migration.stage = "packing"
                migration.started_at = dt.datetime.utcnow()
                db.session.commit()

                packed = pack_environment(source, env_name)
                if migration.source_fingerprint and packed["fingerprint"] != migration.source_fingerprint:
                    raise RuntimeError(
                        f"Source environment fingerprint changed: expected {migration.source_fingerprint}, got {packed['fingerprint']}"
                    )
                migration = db.session.get(CondaMigration, migration_id)
                migration.archive = packed["archive"]
                migration.archive_sha256 = packed["sha256"]
                migration.archive_size = packed["archive_size"]
                migration.env_size_kb = packed["env_size_kb"]
                migration.source_fingerprint = packed["fingerprint"]
                migration.environment_manifest = packed["manifest"]
                migration.stage = "unpacking"
                db.session.commit()

                unpacked = unpack_environment(
                    target,
                    packed["archive"],
                    target_path=target_path,
                    env_name=env_name,
                    verify_imports=verify_imports,
                    expected_sha256=packed["sha256"],
                    expected_fingerprint=packed["fingerprint"],
                    archive_size=packed["archive_size"],
                    env_size_kb=packed["env_size_kb"],
                )
                migration = db.session.get(CondaMigration, migration_id)
                migration.target_path = unpacked["target_path"]
                migration.stage = "verified"
                migration.status = "ready"
                migration.message = unpacked["verification"]
                migration.finished_at = dt.datetime.utcnow()
                if migration.requested_by_job_id:
                    job = db.session.get(Job, migration.requested_by_job_id)
                    if job:
                        job.preparation_status = "ready"
                        job.preparation_message = f"Conda environment prepared on {target.name}"
                        job.conda_fingerprint = packed["fingerprint"]
                        job.resolved_conda_path = unpacked["target_path"]
                db.session.commit()
                with self._lock:
                    self._env_cache.pop(target.name, None)
                    for key in [key for key in self._details_cache if key[0] == target.name]:
                        self._details_cache.pop(key, None)
        except Exception as exc:
            self._update(
                migration_id,
                status="failed",
                stage="failed",
                message=str(exc),
                finished_at=dt.datetime.utcnow(),
            )
            with self.app.app_context():
                migration = db.session.get(CondaMigration, migration_id)
                if migration and migration.requested_by_job_id:
                    job = db.session.get(Job, migration.requested_by_job_id)
                    if job:
                        job.preparation_status = "failed"
                        job.preparation_message = str(exc)
                        db.session.commit()

    def ensure_for_job(self, job: Job, target: Server) -> tuple[bool, str]:
        if not job.conda_env or (job.conda_policy or "existing") == "none":
            job.resolved_conda_path = ""
            return True, ""
        if job.preparation_status == "failed":
            return False, job.preparation_message or "Previous Conda migration failed; retry the job to try again"
        try:
            self.ensure_job_fingerprint(job, preferred=target)
            if self.job_env_matches(job, target):
                return True, ""
        except Exception as exc:
            return False, f"Cannot inspect Conda environments on {target.name}: {exc}"

        if (job.conda_policy or "existing") != "auto_migrate":
            return False, f"Conda environment {job.conda_env!r} is missing on {target.name}"

        active = CondaMigration.query.filter(
            CondaMigration.target_server == target.name,
            CondaMigration.env_name == job.conda_env,
            CondaMigration.source_fingerprint == job.conda_fingerprint,
            CondaMigration.status.in_(["pending", "running"]),
        ).first()
        if active:
            job.preparation_status = "migrating"
            job.preparation_message = f"Conda migration #{active.id}: {active.stage}"
            db.session.commit()
            return False, job.preparation_message

        source = self.find_source(
            job.conda_env,
            exclude=target.name,
            fingerprint=job.conda_fingerprint,
            preferred=job.conda_source_server,
        )
        if not source:
            return False, (
                f"No writable migration source contains the required Conda environment {job.conda_env!r} "
                f"with fingerprint {job.conda_fingerprint[:12]}"
            )
        try:
            migration = self.submit(
                source.name,
                target.name,
                job.conda_env,
                verify_imports=job.verify_imports or "",
                requested_by_job_id=job.id,
                source_fingerprint=job.conda_fingerprint,
            )
        except Exception as exc:
            return False, f"Cannot start Conda migration to {target.name}: {exc}"
        job.preparation_status = "migrating"
        job.preparation_message = f"Started Conda migration #{migration.id} from {source.name} to {target.name}"
        db.session.commit()
        return False, job.preparation_message
