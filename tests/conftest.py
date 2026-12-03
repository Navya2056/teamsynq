import os
import sys
import tempfile
from pathlib import Path

# Isolate all server data before teamsynq is imported (config is read at import time).
_DATA = Path(tempfile.mkdtemp(prefix="teamsynq-test-"))
os.environ["TEAMSYNQ_DATA_DIR"] = str(_DATA)
os.environ["TEAMSYNQ_HOST"] = "127.0.0.1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def data_dir():
    return _DATA


@pytest.fixture
def client():
    from teamsynq.server import app
    return TestClient(app)


@pytest.fixture
def owner():
    from teamsynq.auth import owner_token
    return {"Authorization": "Bearer " + owner_token()}


def auth(token):
    return {"Authorization": "Bearer " + token}
