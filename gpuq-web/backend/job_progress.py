"""Bounded parsing for structured job progress and actionable failures."""

import datetime as dt
import json
import re
from typing import Any


EVENT_PREFIX = "GPUQ_EVENT "
ERROR_RE = re.compile(
    r"(traceback|error|exception|failed|fatal|cuda out of memory|\boom\b|no such file|not found)",
    re.IGNORECASE,
)
WARNING_RE = re.compile(r"(warning|nccl|tcpstore|processgroup.*destroy)", re.IGNORECASE)


def _bounded_text(value: object, limit: int = 512) -> str:
    return str(value or "").strip()[-limit:]


def parse_job_progress(log_text: str) -> dict[str, Any]:
    """Extract the latest progress event and one actionable error from a bounded log tail."""
    result: dict[str, Any] = {}
    errors: list[str] = []
    warnings: list[str] = []
    for raw_line in (log_text or "").splitlines()[-240:]:
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(EVENT_PREFIX):
            try:
                event = json.loads(line[len(EVENT_PREFIX):])
            except (TypeError, ValueError):
                continue
            if not isinstance(event, dict):
                continue
            if "stage" in event:
                result["progress_stage"] = _bounded_text(event["stage"], 128)
            for source, target in (("current", "progress_current"), ("total", "progress_total"), ("tool_errors", "tool_error_count")):
                if source in event:
                    try:
                        result[target] = max(0, int(event[source]))
                    except (TypeError, ValueError):
                        pass
            if "mission_report" in event:
                result["mission_report"] = _bounded_text(event["mission_report"], 1024)
            if "flow_complete" in event:
                result["flow_complete"] = bool(event["flow_complete"])
            if event.get("error"):
                result["last_error"] = _bounded_text(event["error"])
                result["failure_stage"] = _bounded_text(event.get("stage"), 128)
            result["last_heartbeat"] = dt.datetime.utcnow()
            continue
        if line == "FLOW_COMPLETE" or "FLOW_COMPLETE=1" in line:
            result["flow_complete"] = True
            result["last_heartbeat"] = dt.datetime.utcnow()
        if ERROR_RE.search(line):
            errors.append(_bounded_text(line))
        if WARNING_RE.search(line):
            warnings.append(_bounded_text(line))

    if not result.get("last_error") and errors:
        result["last_error"] = errors[-1]
        result["failure_stage"] = result.get("progress_stage", "runtime")
    if warnings:
        result["log_warning"] = warnings[-1]
    return result


def apply_job_progress(job, progress: dict[str, Any]) -> bool:
    changed = False
    if "progress_current" in progress and not getattr(job, "progress_observed", False):
        job.progress_observed = True
        changed = True
    for field in (
        "progress_stage", "progress_current", "progress_total", "tool_error_count",
        "last_heartbeat", "mission_report", "flow_complete", "last_error",
        "failure_stage",
    ):
        if field in progress and getattr(job, field, None) != progress[field]:
            setattr(job, field, progress[field])
            changed = True
    return changed
