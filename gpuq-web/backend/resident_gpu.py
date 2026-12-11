"""Recognize explicitly configured resident allocations without hiding raw telemetry."""
import json
from config import DB_PATH


def load_rules():
    try:
        rows = json.loads(DB_PATH.with_name("resident-gpu-processes.json").read_text())
        return {(r["server"], r["gpu"]): r for r in rows
                if type(r["pid"]) is int and type(r["mib"]) is int and r["mib"] > 0
                and r["user"] and r["cmd"]}
    except (OSError, ValueError, TypeError, KeyError):
        return {}


def annotate(gpu, rule):
    if rule is None:
        return
    processes = gpu.get("processes", [])
    matched = [p for p in processes if not p.get("job_id") and p.get("pid")==rule["pid"]
               and p.get("user")==rule["user"] and p.get("cmd")==rule["cmd"]
               and p.get("used_memory")==rule["mib"]]
    credit = rule["mib"] if len(matched)==1 and not gpu.get("process_error") else 0
    gpu["resident_memory_mb"] = credit
    gpu["admission_mem_used"] = max(0,gpu["mem_used"]-credit)
    gpu["admission_process_blocked"] = (len(processes)!=int(bool(credit))
                                        or bool(gpu.get("process_error")))
