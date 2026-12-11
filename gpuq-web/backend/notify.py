"""DingTalk webhook notification with signature support."""

import base64
import hashlib
import hmac
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Any


def _sign(secret: str, timestamp: str) -> str:
    """Compute DingTalk signature: HmacSHA256(timestamp + secret) then base64 + urlEncode."""
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code).decode("utf-8"))
    return sign


def build_webhook_url(base_url: str, secret: str = "") -> str:
    """Build full webhook URL with timestamp and sign if secret is provided."""
    if not secret:
        return base_url
    timestamp = str(round(time.time() * 1000))
    sign = _sign(secret, timestamp)
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}timestamp={timestamp}&sign={sign}"


def send_dingtalk(webhook_url: str, title: str, text: str, secret: str = "") -> bool:
    """Send DingTalk webhook notification.

    Args:
        webhook_url: DingTalk robot webhook base URL (without timestamp/sign)
        title: Message title
        text: Message body (supports markdown)
        secret: Secret key for signing (SECxxx...). Empty = no signing.
    """
    from config import MODE
    if MODE == "sandbox" or not webhook_url:
        return False

    url = build_webhook_url(webhook_url, secret)

    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": title,
            "text": text,
        },
    }

    try:
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            result = json.loads(resp.read())
            if result.get("errcode") == 0:
                return True
            print(f"[notify] DingTalk error: {result}")
            return False
    except Exception as e:
        print(f"[notify] DingTalk send failed: {e}")
        return False


def notify_job_done(webhook_url: str, job: dict[str, Any], secret: str = "", log_tail: str = ""):
    """Send notification when a job completes or fails."""
    from config import MODE
    if MODE == "sandbox" or not webhook_url:
        return

    status = job.get("status", "unknown")
    name = job.get("name", "unknown")
    server = job.get("server_name", "unknown")
    job_id = job.get("id", "?")
    exit_code = job.get("exit_code", "?")

    if status == "completed":
        icon = "✅"
        title = f"实验完成: {name}"
    elif status == "completed_with_warnings":
        icon = "⚠️"
        title = f"主流程完成（清理警告）: {name}"
    elif status in ("failed", "lost"):
        icon = "❌"
        title = f"实验失败: {name}" if status == "failed" else f"实验进程丢失: {name}"
    else:
        return

    started = job.get("started_at", "-")
    finished = job.get("finished_at", "-")

    text = (
        f"### {icon} {title}\n\n"
        f"- **Job ID**: {job_id}\n"
        f"- **Server**: {server}\n"
        f"- **GPUs**: {job.get('gpus', 'all')}\n"
        f"- **Exit Code**: {exit_code}\n"
        f"- **Started**: {started}\n"
        f"- **Finished**: {finished}\n"
        f"- **Command**: `{job.get('command', '')[:200]}`\n"
    )
    if job.get("failure_stage") or job.get("progress_stage"):
        text += f"- **Stage**: {job.get('failure_stage') or job.get('progress_stage')}\n"
    if job.get("last_error"):
        text += f"- **Actionable error**: `{job['last_error'][:500]}`\n"
    if job.get("cleanup_warning"):
        text += f"- **Cleanup warning**: `{job['cleanup_warning'][:500]}`\n"
    if job.get("mission_report"):
        text += f"- **Mission report**: `{job['mission_report'][:500]}`\n"

    summary = summarize_log_tail(log_tail, status)
    if summary:
        text += f"\n**结果/日志摘要**\n{summary}\n"

    send_dingtalk(webhook_url, title, text, secret)


def summarize_log_tail(log_text: str, status: str) -> str:
    """Extract a compact human-readable result/error summary from log tail."""
    if not log_text:
        return ""
    lines = [line.strip() for line in log_text.splitlines() if line.strip()]
    if not lines:
        return ""

    json_candidates = []
    path_candidates = []
    error_candidates = []
    metric_keys = ("f1", "accuracy", "acc", "iou", "miou", "loss", "auc", "precision", "recall")
    for line in lines[-120:]:
        if re.search(r"(summary|result|metrics).*\.(json|jsonl)", line, re.I):
            path_candidates.append(line[-220:])
        if status == "failed" and re.search(r"(error|exception|traceback|failed|exit code|cuda out of memory|oom)", line, re.I):
            error_candidates.append(line[-220:])
        if "{" in line and "}" in line:
            snippet = line[line.find("{"): line.rfind("}") + 1]
            if any(f'"{k}"' in snippet.lower() for k in metric_keys):
                json_candidates.append(snippet)

    summaries = []
    for snippet in json_candidates[-3:]:
        try:
            obj = json.loads(snippet)
        except Exception:
            continue
        picked = []
        for key, value in obj.items():
            if key.lower() in metric_keys or key.lower().endswith(("_f1", "_acc", "_accuracy", "_loss")):
                picked.append(f"{key}={value}")
        if picked:
            summaries.append(", ".join(picked[:8]))

    if summaries:
        return "\n".join(f"- {s}" for s in summaries[-3:])
    if path_candidates:
        return "\n".join(f"- {p}" for p in path_candidates[-3:])
    if error_candidates:
        return "\n".join(f"- {e}" for e in error_candidates[-5:])
    if status == "failed":
        return "\n".join(f"- {line[-220:]}" for line in lines[-5:])
    return ""
