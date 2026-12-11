#!/usr/bin/env python3
"""Stable command-line client used by Codex and humans."""

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request


class Client:
    def __init__(self, base_url: str):
        self.base_url = base_url.rstrip("/")

    def request(self, method: str, path: str, data=None):
        body = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method=method,
            headers={"Content-Type": "application/json"} if body else {},
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            message = exc.read().decode(errors="replace")
            raise RuntimeError(f"HTTP {exc.code}: {message}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise RuntimeError(f"service unavailable: {exc}") from exc

    def get(self, path: str, params=None):
        query = "?" + urllib.parse.urlencode(params, doseq=True) if params else ""
        return self.request("GET", path + query)

    def post(self, path: str, data=None):
        return self.request("POST", path, data or {})

    def put(self, path: str, data=None):
        return self.request("PUT", path, data or {})


def csv_list(value: str):
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def print_json(payload, pretty: bool = False):
    if pretty:
        print(json.dumps(payload, indent=2, ensure_ascii=False))
    else:
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def compact_indices(indices) -> str:
    values = sorted({int(value) for value in indices})
    if not values:
        return "-"
    groups = []
    start = previous = values[0]
    for value in values[1:]:
        if value == previous + 1:
            previous = value
            continue
        groups.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = value
    groups.append(str(start) if start == previous else f"{start}-{previous}")
    return ",".join(groups)


def print_snapshot(payload, as_json=False, detail=False, pretty=False):
    if as_json:
        print_json(payload, pretty)
        return
    servers = payload.get("servers", payload if isinstance(payload, list) else [])
    states = {}
    for server in servers:
        for gpu in server.get("gpus", []):
            state = gpu.get("availability", "unknown")
            states[state] = states.get(state, 0) + 1
    ready = sum(1 for server in servers if server.get("status") == "online" and not server.get("stale"))
    counts = " ".join(f"{key}={states[key]}" for key in sorted(states))
    print(f"fleet ready={ready}/{len(servers)} {counts}".rstrip())
    for server in servers:
        age = server.get("age_seconds", "?")
        available = [gpu["gpu_index"] for gpu in server.get("gpus", []) if gpu.get("availability") == "available"]
        print(f"{server.get('server')} {server.get('status')} available={compact_indices(available)} age={age}s")
        if server.get("error"):
            print(f"  error: {server['error']}")
        if not detail:
            continue
        for gpu in server.get("gpus", []):
            state = gpu.get("availability", "unknown")
            print(
                f"  GPU {gpu['gpu_index']}: {state:<13} util={int(gpu.get('util', 0)):>3}% "
                f"mem={gpu.get('mem_used', 0)}/{gpu.get('mem_total', 0)} MB  {gpu.get('name', '')}"
            )
            for process in gpu.get("processes", [])[:3]:
                owner = process.get("display_user") or process.get("user") or "unknown"
                job = f" job=#{process['job_id']}" if process.get("job_id") else ""
                print(f"    pid={process.get('pid')} user={owner}{job} mem={process.get('used_memory', '?')}MB")


def print_available_gpus(payload, as_json=False, pretty=False):
    if as_json:
        print_json(payload, pretty)
        return
    mode = payload.get("scheduler_mode", "normal")
    total = payload.get("total_available_gpus", 0)
    by_type = payload.get("by_type") or {}
    type_summary = " ".join(f"{name}={count}" for name, count in sorted(by_type.items()))
    print(f"mode={mode} total_available={total} {type_summary}".rstrip())
    gpus = payload.get("gpus") or []
    if not gpus:
        print("(no free schedulable GPUs)")
        return
    for gpu in gpus:
        print(
            f"{gpu['server']}:{gpu['gpu_index']} {gpu.get('name', '')} "
            f"avail={gpu.get('available_memory_mb', 0)}/{gpu.get('mem_total_mb', 0)}MB "
            f"util={int(gpu.get('util', 0))}% streak={gpu.get('idle_streak', 0)}"
        )


def print_scheduler_mode(payload, as_json=False, pretty=False):
    if as_json:
        print_json(payload, pretty)
        return
    mode = payload.get("mode", "unknown")
    pol = payload.get("effective_policy") or {}
    print(
        f"mode={mode} poll={pol.get('resource_poll_interval_s')}s "
        f"sched={pol.get('scheduler_poll_interval_s')}s "
        f"streak={pol.get('admission_idle_streak_required')} "
        f"handoff={pol.get('direct_lease_handoff')} "
        f"offline_backoff={pol.get('offline_backoff_s')}s"
    )


def main():
    parser = argparse.ArgumentParser(prog="gpuq-web")
    parser.add_argument("--api-url", default=os.environ.get("GPUQ_V2_URL", "http://127.0.0.1:5182"))
    sub = parser.add_subparsers(dest="action", required=True)

    snapshot = sub.add_parser("snapshot", aliases=["gpus"])
    snapshot.add_argument("--fresh", action="store_true")
    snapshot.add_argument("--json", action="store_true")
    snapshot.add_argument("--pretty", action="store_true")
    snapshot.add_argument("--detail", action="store_true")

    free_gpus = sub.add_parser("free", aliases=["available-gpus"])
    free_gpus.add_argument("--gpu-type", default="")
    free_gpus.add_argument("--server", default="")
    free_gpus.add_argument("--min-memory-mb", type=int, default=0)
    free_gpus.add_argument("--refresh", action="store_true")
    free_gpus.add_argument("--json", action="store_true")
    free_gpus.add_argument("--pretty", action="store_true")

    sched_mode = sub.add_parser("mode")
    sched_mode.add_argument("target_mode", nargs="?", choices=["normal", "aggressive"])
    sched_mode.add_argument("--json", action="store_true")
    sched_mode.add_argument("--pretty", action="store_true")

    jobs = sub.add_parser("jobs")
    jobs.add_argument("--status", default="running,queued")
    jobs.add_argument("--recent", type=int)
    jobs.add_argument("--limit", type=int, default=50)
    jobs.add_argument("--cursor", type=int)
    jobs.add_argument("--fields", default="id,status,placement_mode,assigned_server,server_name,assigned_gpus,requested_gpus,gpus,gpu_count,cpu_only,name,wait_reason,progress_stage,progress_current,progress_total,last_error")
    jobs.add_argument("--json", action="store_true")
    jobs.add_argument("--pretty", action="store_true")

    job = sub.add_parser("job")
    job.add_argument("id", type=int)
    job.add_argument("--fields", default="")
    job.add_argument("--full", action="store_true")
    job.add_argument("--json", action="store_true")
    job.add_argument("--pretty", action="store_true")

    job_logs = sub.add_parser("logs")
    job_logs.add_argument("id", type=int)
    job_logs.add_argument("--tail", type=int, default=40)
    job_logs.add_argument("--errors", action="store_true")
    job_logs.add_argument("--json", action="store_true")

    servers = sub.add_parser("servers")
    servers.add_argument("--json", action="store_true")

    recommend = sub.add_parser("recommend")
    recommend.add_argument("--gpus", type=int, default=1)
    recommend.add_argument("--type", default="")
    recommend.add_argument("--min-memory-mb", type=int, default=0)
    recommend.add_argument("--allowed-servers", default="")
    recommend.add_argument("--excluded-servers", default="")
    recommend.add_argument("--contiguous", action="store_true")
    recommend.add_argument("--json", action="store_true")

    preflight = sub.add_parser("preflight")
    preflight.add_argument("--cwd", required=True)
    preflight.add_argument("--command", dest="run_command", default="")
    preflight.add_argument("--servers", default="")
    preflight.add_argument("--json", action="store_true")

    audit = sub.add_parser("audit-host-storage")
    audit.add_argument("--server", required=True)
    audit.add_argument("--path", default="/")
    audit.add_argument("--exclude", action="append", default=[])
    audit.add_argument("--max-depth", type=int, default=1)
    audit.add_argument("--limit", type=int, default=20)
    audit.add_argument("--json", action="store_true")
    audit.add_argument("--pretty", action="store_true")

    submit = sub.add_parser("submit")
    submit.add_argument("--name", required=True)
    submit.add_argument("--cwd", required=True)
    submit.add_argument("--command", dest="run_command", required=True)
    mode = submit.add_mutually_exclusive_group(required=True)
    mode.add_argument("--auto", action="store_true")
    mode.add_argument("--server")
    resource = submit.add_mutually_exclusive_group()
    resource.add_argument("--gpus", help="GPU count in auto mode; explicit indices such as 0,1 or 'all' in pinned mode (auto count defaults to 1)")
    resource.add_argument("--cpu-only", action="store_true", help="run without GPU access; requires --server")
    submit.add_argument("--gpu-type", default="")
    submit.add_argument("--min-memory-mb", type=int, default=0)
    submit.add_argument("--allowed-servers", default="")
    submit.add_argument("--excluded-servers", default="")
    submit.add_argument("--contiguous", action="store_true")
    submit.add_argument("--conda-env", default="")
    submit.add_argument("--conda-policy", choices=["none", "existing", "auto_migrate"], default="existing")
    submit.add_argument("--conda-source-server", default="")
    submit.add_argument("--verify-imports", default="")
    submit.add_argument("--json",action="store_true",help="print the server receipt as JSON")
    submit.add_argument("--priority", type=int, default=0)
    submit.add_argument("--queue", default="default")
    submit.add_argument("--launch-hold", type=int, default=0)
    submit.add_argument("--io-resource", default="", help="shared I/O resource tag, e.g. den-dataset")

    migrate = sub.add_parser("migrate-conda")
    migrate.add_argument("--source", required=True)
    migrate.add_argument("--target", required=True)
    migrate.add_argument("--json",action="store_true",help="print the migration receipt as JSON")
    migrate.add_argument("--env", required=True)
    migrate.add_argument("--target-path", default="")
    migrate.add_argument("--verify-imports", default="")

    migration = sub.add_parser("migration")
    migration.add_argument("id", type=int)

    doctor = sub.add_parser("doctor")
    doctor.add_argument("--fleet-only",action="store_true",help="check fleet health without requiring a Codex installation")
    doctor.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME",Path.home() / ".codex")))

    args = parser.parse_args()

    if args.action == "submit":
        if args.cpu_only:
            if args.gpus is not None:
                parser.error("--cpu-only cannot be combined with --gpus")
            if args.auto:
                parser.error("--cpu-only currently requires --server")
        else:
            if not args.auto and args.gpus is None:
                parser.error("pinned placement requires explicit --gpus INDICES or all")
            args.gpus = "1" if args.gpus is None else args.gpus.strip()
            if not args.gpus:
                parser.error("--gpus cannot be empty; use --cpu-only with --server for CPU-only work")
            if args.auto:
                try:
                    if int(args.gpus) < 1:
                        raise ValueError
                except ValueError:
                    parser.error("--auto requires --gpus to be a positive integer")
            elif args.gpus.lower() != "all":
                try:
                    gpu_ids = [int(item.strip()) for item in args.gpus.split(",")]
                except ValueError:
                    parser.error("pinned --gpus must be 'all' or comma-separated non-negative indices")
                if not gpu_ids or any(gpu_id < 0 for gpu_id in gpu_ids):
                    parser.error("pinned --gpus must be 'all' or comma-separated non-negative indices")

    client = Client(args.api_url)
    if args.action in ("snapshot", "gpus"):
        payload = client.get("/api/resources", {"fresh": int(args.fresh)})
        print_snapshot(payload, args.json, args.detail, args.pretty)
    elif args.action in ("free", "available-gpus"):
        params = {}
        if args.gpu_type:
            params["gpu_type"] = args.gpu_type
        if args.server:
            params["server"] = args.server
        if args.min_memory_mb:
            params["min_memory_mb"] = args.min_memory_mb
        if args.refresh:
            params["refresh"] = 1
        payload = client.get("/api/gpus/available", params or None)
        print_available_gpus(payload, args.json, args.pretty)
    elif args.action == "mode":
        if args.target_mode:
            payload = client.put("/api/scheduler/mode", {"mode": args.target_mode})
        else:
            payload = client.get("/api/scheduler/mode")
        print_scheduler_mode(payload, args.json, args.pretty)
    elif args.action == "job":
        default_fields = "id,name,status,assigned_server,server_name,assigned_gpus,gpus,cpu_only,progress_stage,progress_current,progress_total,tool_error_count,last_heartbeat,mission_report,flow_complete,failure_stage,last_error,cleanup_warning,exit_code,activity"
        fields = "" if args.full else (args.fields or default_fields)
        payload = client.get(f"/api/jobs/{args.id}", {"fields": fields} if fields else None)
        if args.json or args.full:
            print_json(payload, args.pretty)
        else:
            server = payload.get("assigned_server") or payload.get("server_name") or "unassigned"
            resource = "cpu-only" if payload.get("cpu_only") else (payload.get("assigned_gpus") or payload.get("gpus") or "pending")
            progress = ""
            if payload.get("progress_total"):
                progress = f" progress={payload.get('progress_current', 0)}/{payload['progress_total']}"
            stage = f" stage={payload['progress_stage']}" if payload.get("progress_stage") else ""
            error = f" error={json.dumps(payload['last_error'], ensure_ascii=False)}" if payload.get("last_error") else ""
            print(f"#{payload['id']} {payload.get('status')} {server}:{resource}{stage}{progress}{error}")
    elif args.action == "logs":
        payload = client.get(f"/api/jobs/{args.id}/logs", {"tail": args.tail, "errors": int(args.errors)})
        if args.json:
            print_json(payload)
        else:
            print(payload.get("logs", ""), end="" if payload.get("logs", "").endswith("\n") else "\n")
    elif args.action == "servers":
        payload = client.get("/api/servers")
        if args.json:
            print_json(payload)
        else:
            for server in payload:
                enabled = "enabled" if server.get("schedule_enabled", True) else "disabled"
                print(f"{server['id']:>2} {server['name']:<14} {server['status']:<7} {enabled:<8} GPUs={server.get('gpu_count', 0)}")
    elif args.action == "jobs":
        params = {"status": args.status, "limit": args.limit, "fields": args.fields, "envelope": 1}
        if args.recent is not None:
            params["recent"] = args.recent
        if args.cursor is not None:
            params["cursor"] = args.cursor
        payload = client.get("/api/jobs", params)
        items = payload.get("items", [])
        if args.json:
            print_json(payload, args.pretty)
        else:
            scope = "all" if args.status == "all" else args.status
            print(f"scope={scope} count={len(items)} next={payload.get('next_cursor') or '-'}")
            for job in items:
                assigned = job.get("assigned_server") or job.get("server_name") or "unassigned"
                requested = job.get("assigned_gpus") or job.get("requested_gpus") or job.get("gpus")
                if job.get("cpu_only"):
                    gpus = "cpu-only"
                elif requested:
                    gpus = requested
                elif job.get("placement_mode") == "auto":
                    gpus = f"{job.get('gpu_count', 1)} auto"
                else:
                    gpus = "all"
                wait = (job.get("wait_reason") or {}).get("message", "")
                print(f"#{job['id']} {job['status']:<9} {assigned}:{gpus} {job['name']} {wait}")
    elif args.action == "audit-host-storage":
        payload = client.get("/api/resources/audit-storage", {
            "server": args.server, "path": args.path, "exclude": args.exclude,
            "max_depth": args.max_depth, "limit": args.limit,
        })
        if args.json:
            print_json(payload, args.pretty)
        else:
            print(f"server={payload['server']} path={payload['path']} entries={len(payload['entries'])}")
            for item in payload["entries"]:
                print(f"{item['bytes']}\t{item['path']}")
    elif args.action == "recommend":
        payload = client.get("/api/resources/recommend", {
            "gpu_count": args.gpus,
            "gpu_type": args.type,
            "min_gpu_memory_mb": args.min_memory_mb,
            "allowed_servers": args.allowed_servers,
            "excluded_servers": args.excluded_servers,
            "require_contiguous": int(args.contiguous),
        })
        if args.json:
            print_json(payload)
        else:
            for candidate in payload["candidates"]:
                print(f"{candidate['server']}: GPUs {candidate['gpus']} ({', '.join(candidate['gpu_names'])})")
    elif args.action == "preflight":
        payload = client.get("/api/resources/preflight", {
            "cwd": args.cwd,
            "command": args.run_command,
            "servers": args.servers,
        })
        if args.json:
            print_json(payload)
        else:
            for server in payload["servers"]:
                state = "ready" if server["cwd_available"] else "blocked"
                command_state = "command mapped" if server["command_changed"] else "command unchanged"
                detail = f" ({server['message']})" if server.get("message") else ""
                print(f"{server['server']}: {state} cwd={server['cwd']} [{command_state}]{detail}")
    elif args.action == "submit":
        auto = bool(args.auto)
        requested_gpus = "" if args.cpu_only else args.gpus
        data = {
            "name": args.name,
            "cwd": args.cwd,
            "command": args.run_command,
            "placement_mode": "auto" if auto else "pinned",
            "server_name": "" if auto else args.server,
            "gpu_count": int(requested_gpus) if auto else 0,
            "gpus": "" if auto else requested_gpus,
            "cpu_only": bool(args.cpu_only),
            "gpu_type": args.gpu_type,
            "min_gpu_memory_mb": args.min_memory_mb,
            "allowed_servers": csv_list(args.allowed_servers),
            "excluded_servers": csv_list(args.excluded_servers),
            "require_contiguous": args.contiguous,
            "conda_env": args.conda_env,
            "conda_policy": args.conda_policy,
            "conda_source_server": args.conda_source_server,
            "verify_imports": args.verify_imports,
            "priority": args.priority,
            "queue": args.queue,
            "launch_hold_s": args.launch_hold,
            "io_resource": args.io_resource,
        }
        payload = client.post("/api/jobs", data)
        if args.json:
            print_json(payload)
            return
        print(f"submitted id={payload['id']} status={payload['status']} placement={payload['placement_mode']}")
    elif args.action == "migrate-conda":
        payload = client.post("/api/conda/migrations", {
            "source_server": args.source,
            "target_server": args.target,
            "env_name": args.env,
            "target_path": args.target_path,
            "verify_imports": args.verify_imports,
        })
        if args.json:
            print_json(payload)
            return
        print(f"Started Conda migration #{payload['id']}: {payload['source_server']} -> {payload['target_server']}")
        print(f"Monitor: gpuq-web migration {payload['id']}")
    elif args.action == "migration":
        print_json(client.get(f"/api/conda/migrations/{args.id}"))
    elif args.action == "doctor":
        problems = []
        offline = set()
        try:
            health = client.get("/health")
            print(f"API: {health.get('status', 'unknown')} ({args.api_url})")
        except Exception as exc:
            problems.append(f"API unavailable: {exc}")
        try:
            servers = client.get("/api/servers")
            offline = {s["name"] for s in servers if s.get("status")=="offline"}
            missing_pack = [server["name"] for server in servers if server.get("schedule_enabled", True) and not server.get("shared_pack_dir")]
            if missing_pack:
                problems.append("Shared Conda archive directory is not configured on: " + ", ".join(missing_pack))
            else:
                print(f"Fleet configuration: {len(servers)} servers with explicit Conda archive paths")
        except Exception as exc:
            problems.append(f"Cannot inspect fleet configuration: {exc}")
        try:
            storage = client.get("/api/conda/storage").get("servers", [])
            blocked_storage = [item for item in storage if not item.get("writable")]
            if blocked_storage:
                for item in blocked_storage:
                    if item["server"] in offline:
                        problems.append(f"Server {item['server']} is offline; archive storage could not be verified")
                        continue
                    problems.append(
                        f"Conda archive storage is not writable on {item['server']}: "
                        f"{item.get('path', '')}: {item.get('message', '')}"
                    )
            else:
                print(f"Conda archive storage: writable on {len(storage)} servers")
        except Exception as exc:
            problems.append(f"Cannot inspect Conda archive storage: {exc}")
        if not args.fleet_only:
            skill = args.codex_home / "skills" / "gpuq-experiments" / "SKILL.md"
            if not skill.exists():
                problems.append(f"Skill missing: {skill}")
        if problems:
            for problem in problems:
                print(f"ERROR: {problem}", file=sys.stderr)
            raise SystemExit(1)
        print("Fleet checks: healthy" if args.fleet_only else "Codex integration: healthy")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
