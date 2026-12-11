import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
MODE = os.environ.get("GPUQ_V2_MODE", "sandbox")
if MODE not in {"sandbox", "ssh"}:
    raise ValueError("GPUQ_V2_MODE must be sandbox or ssh")
DATA_DIR = Path(os.getenv("GPUQ_V2_STATE", Path.home() / ".local/state/gpuq-v2")).expanduser() / MODE
DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "gpuq-v2.sqlite3"
if MODE == "ssh" and os.environ.get("GPUQ_V2_DB_PATH"):
    DB_PATH = Path(os.environ["GPUQ_V2_DB_PATH"]).expanduser().resolve()


class Config:
    SECRET_KEY = os.environ.get("GPUQ_SECRET_KEY") or secrets.token_hex(32)
    SQLALCHEMY_DATABASE_URI = f"sqlite:///{DB_PATH}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}
    SCHEDULER_POLL_INTERVAL = int(os.environ.get("GPUQ_POLL_INTERVAL", "15"))
    SCHEDULER_IDLE_UTIL_THRESHOLD = int(os.environ.get("GPUQ_IDLE_UTIL", "5"))
    SCHEDULER_IDLE_MEM_THRESHOLD_MB = int(os.environ.get("GPUQ_IDLE_MEM_MB", "2000"))
    SCHEDULER_IDLE_STREAK_REQUIRED = int(os.environ.get("GPUQ_IDLE_STREAK", "3"))
    SCHEDULER_LAUNCH_HOLD_S = int(os.environ.get("GPUQ_LAUNCH_HOLD", "0"))
    # 0 means permanent retention. Explicit deletion/archive is an operator action.
    SCHEDULER_HISTORY_LIMIT = int(os.environ.get("GPUQ_HISTORY_LIMIT", "0"))
    SCHEDULER_PATH_PROBE_TTL = int(os.environ.get("GPUQ_PATH_PROBE_TTL", "30"))
    RESOURCE_POLL_INTERVAL = int(os.environ.get("GPUQ_RESOURCE_POLL_INTERVAL", "15"))
    RESOURCE_STALE_AFTER = int(os.environ.get("GPUQ_RESOURCE_STALE_AFTER", "45"))
    API_HOST = "127.0.0.1"
    API_PORT = int(os.environ.get("GPUQ_V2_PORT", "5182"))
    DINGTALK_WEBHOOK = os.environ.get("GPUQ_DINGTALK_WEBHOOK", "")
