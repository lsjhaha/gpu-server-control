"""Cached, concurrent inventory of GPU resources across all configured servers."""

import concurrent.futures
import copy
import datetime as dt
import threading
import time
from typing import Any, Callable

from gpu_attribution import attach_gpuq_attribution
from models import ResourceLease, Server, db
from ssh_manager import ssh_manager
from resident_gpu import annotate as annotate_resident, load_rules as resident_rules


def utcnow():
    return dt.datetime.utcnow()


class ResourceInventory:
    def __init__(self, app):
        self.app = app
        self.interval = app.config.get("RESOURCE_POLL_INTERVAL", 15)
        self.stale_after = app.config.get("RESOURCE_STALE_AFTER", 45)
        self._cache: dict[str, dict[str, Any]] = {}
        self._cache_by_id: dict[int, dict[str, Any]] = {}
        self._display: dict[int, dict] = {}
        self._offline_last_poll: dict[int, float] = {}
        self._lock = threading.RLock()
        self._refresh_lock = threading.Lock()
        self._poll_pool = None
        self._pending = {}
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._ready_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._generation = 0
        self._expected_servers = 0
        self._gpu_idle_streaks: dict[tuple[str, int], int] = {}
        self._on_available_callback: Callable[[], None] | None = None

    def set_on_available(self, callback: Callable[[], None] | None):
        self._on_available_callback = callback

    @property
    def polling(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(target=self._run, name="gpuq-resource-inventory", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._wake_event.set()
        if self._thread:
            self._thread.join(timeout=5)
        with self._refresh_lock:
            if self._poll_pool:
                self._poll_pool.shutdown(wait=False, cancel_futures=True)
                self._poll_pool = None
                self._pending.clear()

    def wake(self):
        self._wake_event.set()

    def _run(self):
        while not self._stop_event.is_set():
            self._wake_event.clear()
            try:
                self.refresh_all(background=True)
            except Exception as exc:
                print(f"[inventory] refresh error: {exc}", flush=True)
            poll_interval = self._policy().get("resource_poll_interval_s", self.interval)
            self._wake_event.wait(max(1, int(poll_interval)))

    def _policy(self):
        try:
            from api.settings import effective_scheduler_policy, load_settings
            policy = effective_scheduler_policy(load_settings(), self.app.config)
            return {
                "ignore_util": bool(policy["ignore_gpu_util"]),
                "util": int(policy["util"]),
                "mem": int(policy["mem"]),
                "streak": int(policy["streak"]),
                "resource_poll_interval_s": int(policy["resource_poll_interval_s"]),
                "offline_backoff_s": int(policy["offline_backoff_s"]),
                "scheduler_mode": policy["scheduler_mode"],
            }
        except Exception:
            return {
                "ignore_util": False,
                "util": int(self.app.config.get("SCHEDULER_IDLE_UTIL_THRESHOLD", 5)),
                "mem": int(self.app.config.get("SCHEDULER_IDLE_MEM_THRESHOLD_MB", 2000)),
                "streak": int(self.app.config.get("SCHEDULER_IDLE_STREAK_REQUIRED", 3)),
                "resource_poll_interval_s": int(self.interval),
                "offline_backoff_s": 60,
                "scheduler_mode": "normal",
            }

    def _poll_one(self, server_id: int) -> dict[str, Any]:
        with self.app.app_context():
            server = db.session.get(Server, server_id)
            if not server:
                return {"status": "offline", "error": "server removed", "gpus": []}
            base = {
                "server": server.name,
                "host": server.host,
                "schedule_enabled": bool(server.schedule_enabled),
                "labels": server.labels or "",
                "collected_at": utcnow().isoformat(),

            }
            try:
                metrics = ssh_manager.get_gpu_metrics_with_processes(server)
                rules = resident_rules()
                for gpu in metrics:
                    annotate_resident(gpu,rules.get((server.name,gpu["gpu_index"])))
                metrics = attach_gpuq_attribution(server.name, metrics)
                base.update({"status": "online", "gpus": metrics, "error": ""})
            except Exception as exc:
                base.update({"status": "offline", "gpus": [], "error": str(exc)})
            return base

    def refresh_all(self, force_offline: bool = False, *, background=False) -> list[dict[str, Any]]:
        if not self._refresh_lock.acquire(blocking=False):
            return self.snapshot()
        should_wake_scheduler = False
        try:
            with self.app.app_context():
                server_ids = [row.id for row in Server.query.order_by(Server.name).all()]
            self._expected_servers = len(server_ids)
            if not server_ids:
                with self._lock:
                    self._display.clear()
                    self._cache = {}
                    self._cache_by_id = {}
                    self._offline_last_poll = {}
                    self._generation += 1
                    self._ready_event.set()
                return []

            policy = self._policy()
            backoff_s = max(5, int(policy.get("offline_backoff_s", 60)))
            now_mono = time.monotonic()

            to_poll: list[int] = []
            reused_results: list[tuple[int, dict[str, Any]]] = []
            with self._lock:
                for sid in server_ids:
                    cached_item = self._cache_by_id.get(sid)
                    last_off = self._offline_last_poll.get(sid)
                    if (
                        not force_offline
                        and cached_item is not None
                        and cached_item.get("status") == "offline"
                        and last_off is not None
                        and (now_mono - last_off) < backoff_s
                    ):
                        reused = copy.deepcopy(cached_item)
                        reused["backoff_skipped"] = True
                        reused_results.append((sid, reused))
                    else:
                        to_poll.append(sid)

            if self._poll_pool is None:
                self._poll_pool = concurrent.futures.ThreadPoolExecutor(max_workers=16, thread_name_prefix="gpuq-probe")
            for sid in self._pending.keys() - set(server_ids):
                self._pending.pop(sid).cancel()
            for sid in to_poll:
                if sid not in self._pending:
                    self._pending[sid] = self._poll_pool.submit(self._poll_one, sid)
            futures = {f:sid for sid,f in self._pending.items()}
            done, _ = concurrent.futures.wait(futures, timeout=1 if background else None)
            with self._lock:
                results_by_id = {sid:copy.deepcopy(v) for sid,v in self._cache_by_id.items() if sid in server_ids}
            results_by_id.update(reused_results)
            with self.app.app_context():
                leased = {(l.server_name, l.gpu_index): l.job_id for l in ResourceLease.query.all()}
            fresh = set()
            for future in done:
                sid = futures[future]
                del self._pending[sid]
                item = future.result()
                self._classify(item, leased, policy)
                results_by_id[sid] = item
                fresh.add(sid)
                if item.get("status") == "offline":
                    self._offline_last_poll[sid] = time.monotonic()
                else:
                    self._offline_last_poll.pop(sid, None)
                self._publish_display(sid, item)

            results = list(results_by_id.values())
            with self.app.app_context():
                for sid in fresh:
                    item = results_by_id[sid]
                    server = db.session.get(Server, sid)
                    if server:
                        server.status = item["status"]
                        if item["status"] == "online":
                            server.last_seen = dt.datetime.fromisoformat(item["collected_at"])
                db.session.commit()
            with self._lock:
                for sid in self._display.keys() - set(server_ids):
                    del self._display[sid]
            required_streak = max(1, int(policy.get("streak", 3)))
            with self._lock:
                next_streaks: dict[tuple[str, int], int] = {}
                for sid,item in results_by_id.items():
                    for gpu in item.get("gpus", []):
                        key = (item["server"], int(gpu["gpu_index"]))
                        prev_streak = self._gpu_idle_streaks.get(key, 0)
                        expired = (utcnow()-dt.datetime.fromisoformat(item["collected_at"])).total_seconds() > self.stale_after
                        streak = prev_streak + int(sid in fresh) if gpu.get("schedulable") and not expired else 0
                        next_streaks[key] = streak
                        gpu["idle_streak"] = streak
                        if sid in fresh and streak > 0 and (prev_streak == 0 or streak == required_streak):
                            should_wake_scheduler = True
                self._gpu_idle_streaks = next_streaks
                self._cache = {item["server"]: item for item in results if item.get("server")}
                self._cache_by_id = {sid: copy.deepcopy(results_by_id[sid]) for sid in results_by_id}
                self._generation += 1
                if len(results_by_id) == len(server_ids):
                    self._ready_event.set()
            if should_wake_scheduler and self._on_available_callback:
                try:
                    self._on_available_callback()
                except Exception:
                    pass
            return self.snapshot()
        finally:
            self._refresh_lock.release()

    @staticmethod
    def _classify(item, leased, policy):
        for gpu in item.get("gpus", []):
            key = (item["server"], gpu["gpu_index"])
            lease_job = leased.get(key)
            gpuq_jobs = gpu.get("gpuq_jobs") or []
            blocking_gpuq_jobs = [entry for entry in gpuq_jobs if not entry.get("soft_overlap")]
            over_mem = int(gpu.get("admission_mem_used", gpu.get("mem_used", 0))) > policy["mem"]
            over_util = not policy["ignore_util"] and int(gpu.get("util", 0)) > policy["util"]
            if lease_job is not None:
                state, reason = "reserved", f"reserved by job #{lease_job}"
            elif blocking_gpuq_jobs:
                state, reason = "busy_gpuq", "running gpuq-web job"
            elif over_mem or over_util or gpu.get("process_error") or gpu.get("admission_process_blocked", gpu.get("processes")):
                state, reason = "busy_external", "live process or admission threshold exceeded"
            elif not item.get("schedule_enabled", True):
                state, reason = "disabled", "server disabled for scheduling"
            else:
                state, reason = "available", "available for placement"
            gpu["availability"] = state
            gpu["availability_reason"] = reason
            gpu["available_memory_mb"] = max(0, int(gpu.get("mem_total", 0)) - int(gpu.get("mem_used", 0)))
            gpu["schedulable"] = state == "available"

    def _publish_display(self, sid, item):
        # The scheduler never reads these retained samples.
        with self._lock:
            prior = self._display.get(sid, {})
            good = item.get("status") == "online"
            retain = not good and prior.get("host") == item.get("host") and prior.get("server") == item.get("server")
            same_host = prior.get("host") == item.get("host") and prior.get("server") == item.get("server")
            empty = good and not item.get("gpus") and same_host and bool(prior.get("gpus"))
            retain = retain or empty
            # A repeatedly confirmed empty GPU list is a legitimate topology change.
            if empty and prior.get("empty_reads", 0) >= 1:
                retain = False
            sample = copy.deepcopy(prior if retain else item)
            sample["empty_reads"] = prior.get("empty_reads", 0) + 1 if empty else 0
            sample["retained"] = retain
            sample["failures"] = 0 if good else prior.get("failures", 0) + 1
            sample["probe_status"] = item["status"]
            self._display[sid] = sample

    def dashboard_samples(self):
        with self._lock:
            samples = copy.deepcopy(list(self._display.values()))
        now = utcnow()
        for item in samples:
            age = (now - dt.datetime.fromisoformat(item["collected_at"])).total_seconds()
            item["historical"] = item["retained"] or item["probe_status"] != "online" or age > self.stale_after
            item["confirmed_offline"] = item["probe_status"] == "offline" and (not item["gpus"] or item["failures"] >= 2)
            item["delayed"] = age > self.stale_after
        return samples

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            result = copy.deepcopy(list(self._cache.values()))
        now = utcnow()
        for item in result:
            try:
                age = max(0, int((now - dt.datetime.fromisoformat(item["collected_at"])).total_seconds()))
            except Exception:
                age = self.stale_after + 1
            item["age_seconds"] = age
            item["stale"] = age > self.stale_after
            if item["stale"] and item.get("status") == "online":
                for gpu in item.get("gpus", []):
                    gpu["availability"] = "stale"
                    gpu["availability_reason"] = "resource snapshot is stale"
                    gpu["schedulable"] = False
        return sorted(result, key=lambda item: item.get("server", ""))

    def get_server(self, server_name: str) -> dict[str, Any] | None:
        return next((item for item in self.snapshot() if item.get("server") == server_name), None)

    def idle_streak(self, server_name: str, gpu_ids: list[int]) -> int:
        if not gpu_ids:
            return 0
        with self._lock:
            return min(self._gpu_idle_streaks.get((server_name, int(gpu_id)), 0) for gpu_id in gpu_ids)

    def wait_ready(self, timeout: float | None = None) -> bool:
        return self._ready_event.wait(timeout)

    def readiness(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        return {
            "ready": self._ready_event.is_set(),
            "generation": self._generation,
            "observed_servers": len(snapshot),
            "expected_servers": self._expected_servers,
            "online_servers": sum(1 for item in snapshot if item.get("status") == "online"),
        }

    def recommend(
        self,
        gpu_count: int = 1,
        gpu_type: str = "",
        min_gpu_memory_mb: int = 0,
        allowed_servers: set[str] | None = None,
        excluded_servers: set[str] | None = None,
        require_contiguous: bool = False,
        excluded_gpus: set[tuple[str, int]] | None = None,
    ) -> list[dict[str, Any]]:
        candidates = []
        gpu_count = max(1, int(gpu_count or 1))
        wanted_type = gpu_type.lower().strip()
        for server in self.snapshot():
            name = server.get("server", "")
            if server.get("status") != "online" or server.get("stale") or not server.get("schedule_enabled", True):
                continue
            if allowed_servers and name not in allowed_servers:
                continue
            if excluded_servers and name in excluded_servers:
                continue
            available = [
                gpu for gpu in server.get("gpus", [])
                if gpu.get("schedulable") and (name, int(gpu["gpu_index"])) not in (excluded_gpus or set())
            ]
            if wanted_type:
                available = [gpu for gpu in available if any(t in gpu.get("name", "").lower() for t in wanted_type.split("|"))]
            if min_gpu_memory_mb:
                available = [gpu for gpu in available if int(gpu.get("mem_total", 0))-int(gpu.get("mem_used",0)) >= min_gpu_memory_mb]
            available.sort(key=lambda gpu: gpu["gpu_index"])
            selections = []
            if require_contiguous:
                for start in range(0, len(available) - gpu_count + 1):
                    chunk = available[start:start + gpu_count]
                    ids = [gpu["gpu_index"] for gpu in chunk]
                    if ids == list(range(ids[0], ids[0] + gpu_count)):
                        selections = chunk
                        break
            elif len(available) >= gpu_count:
                selections = available[:gpu_count]
            if len(selections) != gpu_count:
                continue
            remaining = len(available) - gpu_count
            candidates.append({
                "server": name,
                "gpus": [gpu["gpu_index"] for gpu in selections],
                "gpu_names": sorted({gpu.get("name", "") for gpu in selections}),
                "remaining_available_gpus": remaining,
                "score": 1000 - remaining,
                "collected_at": server.get("collected_at"),
            })
        return sorted(candidates, key=lambda item: (-item["score"], item["server"], item["gpus"]))

    def capacity_diagnostics(
        self,
        gpu_count: int = 1,
        gpu_type: str = "",
        min_gpu_memory_mb: int = 0,
        allowed_servers: set[str] | None = None,
        excluded_servers: set[str] | None = None,
        excluded_gpus: set[tuple[str, int]] | None = None,
    ) -> dict[str, int | bool]:
        """Explain whether a request is impossible or temporarily waiting."""
        wanted_type = gpu_type.lower().strip()
        required = max(1, int(gpu_count or 1))
        configured_total = 0
        available_total = 0
        max_configured_on_server = 0
        max_available_on_server = 0
        max_contiguous_on_server = 0
        for server in self.snapshot():
            name = server.get("server", "")
            if not server.get("schedule_enabled", True):
                continue
            if allowed_servers and name not in allowed_servers:
                continue
            if excluded_servers and name in excluded_servers:
                continue
            matching = list(server.get("gpus", []))
            if wanted_type:
                matching = [gpu for gpu in matching if any(t in gpu.get("name", "").lower() for t in wanted_type.split("|"))]
            if min_gpu_memory_mb:
                matching = [gpu for gpu in matching if int(gpu.get("mem_total", 0))-int(gpu.get("resident_memory_mb",0)) >= min_gpu_memory_mb]
            configured_total += len(matching)
            max_configured_on_server = max(max_configured_on_server, len(matching))
            if server.get("status") != "online" or server.get("stale"):
                continue
            available = [
                gpu for gpu in matching
                if gpu.get("schedulable") and (name, int(gpu["gpu_index"])) not in (excluded_gpus or set())
                and int(gpu.get("mem_total", 0))-int(gpu.get("mem_used",0)) >= min_gpu_memory_mb
            ]
            previous = None
            streak = 0
            for index in sorted(int(gpu["gpu_index"]) for gpu in available):
                streak = streak + 1 if previous is not None and index == previous + 1 else 1
                max_contiguous_on_server = max(max_contiguous_on_server, streak)
                previous = index
            available_total += len(available)
            max_available_on_server = max(max_available_on_server, len(available))
        return {
            "required": required,
            "configured_total": configured_total,
            "available_total": available_total,
            "busy_or_unavailable": max(0, configured_total - available_total),
            "max_configured_on_server": max_configured_on_server,
            "max_available_on_server": max_available_on_server,
            "max_contiguous_on_server": max_contiguous_on_server,
            "impossible": max_configured_on_server < required,
        }
