import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("TEAMSYNQ_DATA_DIR", Path.home() / ".teamsynq")).expanduser()
HOST = os.environ.get("TEAMSYNQ_HOST", "127.0.0.1")
PORT = int(os.environ.get("TEAMSYNQ_PORT", "8710"))
