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
