"""Settings API for DingTalk webhook and other config."""

import json
from pathlib import Path

from flask import Blueprint, current_app, jsonify, request

bp = Blueprint("settings", __name__, url_prefix="/api/settings")
mode_bp = Blueprint("scheduler_mode", __name__, url_prefix="/api/scheduler")

from config import DATA_DIR

SETTINGS_FILE = DATA_DIR / "settings.json"

SCHEDULER_MODES = {
    "normal": {
        "resource_poll_interval_s": 15,
        "scheduler_poll_interval_s": 15,
        "admission_idle_streak_required": 3,
        "direct_lease_handoff": False,
        "offline_backoff_s": 60,
        "description": "Normal mode: 15s polling, 3 idle checks (~45-60s), standard lease release.",
    },
    "aggressive": {
        "resource_poll_interval_s": 3,
        "scheduler_poll_interval_s": 3,
        "admission_idle_streak_required": 2,
        "direct_lease_handoff": True,
        "offline_backoff_s": 60,
        "description": "Aggressive mode: 3s online polling, event wakeup, 2 idle checks (~6s), direct <2s lease handoff, 60s offline backoff.",
    },
}

DEFAULT_SETTINGS = {
    "dingtalk_webhook": "",
    "dingtalk_secret": "",
    "notify_on_complete": True,
    "notify_on_failure": True,
    "scheduler_mode": "normal",
    "admission_ignore_gpu_util": False,
    "admission_force_overlap": False,
    "admission_idle_util_threshold": 5,
    "admission_idle_mem_threshold_mb": 2000,
    "admission_idle_streak_required": 3,
    "queue_max_running": {},
    "io_resource_limits": {},
}


def normalize_scheduler_mode(value) -> str:
    mode = str(value or "normal").strip().lower()
    if mode not in SCHEDULER_MODES:
        raise ValueError(f"scheduler_mode must be one of: {', '.join(sorted(SCHEDULER_MODES))}")
    return mode


def effective_scheduler_policy(settings: dict | None = None, app_config: dict | None = None) -> dict:
    cfg = settings if settings is not None else load_settings()
    raw_mode = cfg.get("scheduler_mode", "normal")
    mode = raw_mode if raw_mode in SCHEDULER_MODES else "normal"
    preset = SCHEDULER_MODES[mode]
    streak = preset["admission_idle_streak_required"] if mode == "aggressive" else cfg.get("admission_idle_streak_required", preset["admission_idle_streak_required"])
    fallback_util = int((app_config or {}).get("SCHEDULER_IDLE_UTIL_THRESHOLD", 5))
    fallback_mem = int((app_config or {}).get("SCHEDULER_IDLE_MEM_THRESHOLD_MB", 2000))
    return {
        "scheduler_mode": mode,
        "resource_poll_interval_s": int(preset["resource_poll_interval_s"]),
        "scheduler_poll_interval_s": int(preset["scheduler_poll_interval_s"]),
        "admission_idle_streak_required": max(1, int(streak)),
        "direct_lease_handoff": bool(preset["direct_lease_handoff"]),
        "offline_backoff_s": int(preset["offline_backoff_s"]),
        "ignore_gpu_util": bool(cfg.get("admission_ignore_gpu_util", False)),
        "force_overlap": bool(cfg.get("admission_force_overlap", False)),
        "util": int(cfg.get("admission_idle_util_threshold", fallback_util)),
        "mem": int(cfg.get("admission_idle_mem_threshold_mb", fallback_mem)),
        "streak": max(1, int(streak)),
    }


def _notify_runtime_policy_change():
    try:
        inventory = current_app.extensions.get("resource_inventory")
        if inventory and hasattr(inventory, "wake"):
            inventory.wake()
        scheduler = current_app.extensions.get("scheduler")
        if scheduler and hasattr(scheduler, "wake"):
            scheduler.wake()
    except RuntimeError:
        pass


def validate_limit_map(value, field: str) -> dict[str, int]:
    if value in (None, ""):
        return {}
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be a JSON object")
    result = {}
    for raw_name, raw_limit in value.items():
        name = str(raw_name).strip()
        if not name:
            raise ValueError(f"{field} contains an empty resource name")
        if isinstance(raw_limit, bool):
            raise ValueError(f"{field}.{name} must be a positive integer")
        try:
            limit = int(raw_limit)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{field}.{name} must be a positive integer") from exc
        if limit < 1:
            raise ValueError(f"{field}.{name} must be at least 1")
        result[name] = limit
    return result


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        with open(SETTINGS_FILE) as f:
            return {**DEFAULT_SETTINGS, **json.load(f)}
    return DEFAULT_SETTINGS.copy()


def save_settings(settings: dict):
    with open(SETTINGS_FILE, "w") as f:
        json.dump(settings, f, indent=2)


# Secret fields may round-trip through the settings form without exposing their values.
SECRET_FIELDS = ("dingtalk_webhook", "dingtalk_secret")
MASKED = "********"


def public_settings(settings):
    return {**settings, **{k: MASKED if settings.get(k) else "" for k in SECRET_FIELDS}}


@bp.route("", methods=["GET"])
def get_settings():
    return jsonify(public_settings(load_settings()))


@bp.route("", methods=["PUT"])
def update_settings():
    data = request.json
    if not data:
        return jsonify({"error": "no data"}), 400
    settings = load_settings()
    for key in DEFAULT_SETTINGS:
        if key in data and not (key in SECRET_FIELDS and data[key] == MASKED):
            try:
                if key in ("queue_max_running", "io_resource_limits"):
                    settings[key] = validate_limit_map(data[key], key)
                elif key == "scheduler_mode":
                    mode = normalize_scheduler_mode(data[key])
                    settings["scheduler_mode"] = mode
                    settings["admission_idle_streak_required"] = SCHEDULER_MODES[mode]["admission_idle_streak_required"]
                else:
                    settings[key] = data[key]
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400
    save_settings(settings)
    _notify_runtime_policy_change()
    return jsonify(public_settings(settings))


@mode_bp.route("/mode", methods=["GET"])
def get_scheduler_mode():
    settings = load_settings()
    policy = effective_scheduler_policy(settings, current_app.config)
    return jsonify({
        "mode": policy["scheduler_mode"],
        "effective_policy": {
            "resource_poll_interval_s": policy["resource_poll_interval_s"],
            "scheduler_poll_interval_s": policy["scheduler_poll_interval_s"],
            "admission_idle_streak_required": policy["admission_idle_streak_required"],
            "direct_lease_handoff": policy["direct_lease_handoff"],
            "offline_backoff_s": policy["offline_backoff_s"],
        },
        "available_modes": SCHEDULER_MODES,
    })


@mode_bp.route("/mode", methods=["PUT", "POST"])
def set_scheduler_mode():
    data = request.get_json(silent=True) or {}
    if "mode" not in data:
        return jsonify({"error": "mode is required ('normal' or 'aggressive')"}), 400
    try:
        mode = normalize_scheduler_mode(data["mode"])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    settings = load_settings()
    settings["scheduler_mode"] = mode
    settings["admission_idle_streak_required"] = SCHEDULER_MODES[mode]["admission_idle_streak_required"]
    save_settings(settings)
    _notify_runtime_policy_change()
    return get_scheduler_mode()


@bp.route("/test-dingtalk", methods=["POST"])
def test_dingtalk():
    settings = load_settings()
    webhook = settings.get("dingtalk_webhook", "")
    secret = settings.get("dingtalk_secret", "")
    if not webhook:
        return jsonify({"ok": False, "error": "No webhook URL configured"}), 400

    from notify import send_dingtalk
    ok = send_dingtalk(
        webhook,
        "GPUQ Web Test",
        "### ✅ 钉钉通知测试成功\n\n这是一条来自 GPUQ Web 的测试消息。",
        secret,
    )
    if ok:
        return jsonify({"ok": True})
    return jsonify({"ok": False, "error": "Send failed, check webhook URL and secret"})
