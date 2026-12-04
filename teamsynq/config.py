"""Settings: environment variables win, then <data dir>/server.json, then defaults."""
import json
import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("TEAMSYNQ_DATA_DIR") or Path.home() / ".teamsynq").expanduser()


def _file_settings() -> dict:
    try:
        return json.loads((DATA_DIR / "server.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_FILE = _file_settings()
HOST = os.environ.get("TEAMSYNQ_HOST") or _FILE.get("host") or "127.0.0.1"
PORT = int(os.environ.get("TEAMSYNQ_PORT") or _FILE.get("port") or 8710)
# Demand a key on every request even on loopback, e.g. when a tunnel (cloudflared) forwards network traffic to 127.0.0.1.
REQUIRE_KEYS = str(os.environ.get("TEAMSYNQ_REQUIRE_KEYS") or _FILE.get("require_keys") or "").lower() in ("1", "true", "yes")
# Words that must never appear in team messages, tasks, intros or reports (for example client names).
CONFIDENTIAL_TERMS = list(_FILE.get("confidential_terms") or [])
WITHHOLD_TOOLS = list(_FILE.get("withhold_tools") or [])
TIMEZONE = os.environ.get("TEAMSYNQ_TIMEZONE") or _FILE.get("timezone") or "UTC"
