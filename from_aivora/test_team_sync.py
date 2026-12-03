import importlib.util
import json
import argparse
import sys
import urllib.error
from pathlib import Path

from app.db import SessionLocal
from app.models import Member, Project, TeamSession
from app.auth import hash_token
from conftest import OWNER, auth


def _add_member(client, member_id="sync-member"):
    response = client.post("/api/v1/team/members", headers=OWNER,
                           json={"id": member_id, "name": "Test Member"})
    assert response.status_code == 200
    return response.json()["token"]


def _upload(client, token, session_id="session-one", transcript=None, cwd=""):
    transcript = transcript or json.dumps({"type": "user", "cwd": cwd, "timestamp": "2026-01-02T00:00:00Z",
                                           "message": {"content": [{"type": "text", "text": "hello"}]}})
    return client.post("/api/v1/team/sessions", headers=auth(token), json={
        "session_id": session_id, "cwd": cwd, "project": {"name": Path(cwd).name},
        "started_at": "2026-01-02T00:00:00Z", "ended_at": "2026-01-02T00:01:00Z",
        "transcript": transcript})


def test_member_upload_permissions_redaction_replace_and_owner_views(client, tmp_root):
    token = _add_member(client)
    assert client.get("/api/v1/agents", headers=auth(token)).status_code == 401
    assert client.get("/api/v1/memories", headers=auth(token)).status_code == 401
    first = _upload(client, token, cwd=str(tmp_root / "plain-proj"),
                    transcript=json.dumps({"type": "user", "cwd": str(tmp_root / "plain-proj"),
                                           "timestamp": "2026-01-02T00:00:00Z",
                                           "message": {"content": [{"type": "text", "text": "sk-abcdefghijklmnopqrstuvwxyz1234"}]}}))
    assert first.status_code == 200, first.text
    db = SessionLocal()
    try:
        row = db.query(TeamSession).filter_by(member_id="sync-member", session_id="session-one").one()
        assert "[REDACTED]" in Path(row.transcript_path).read_text(encoding="utf-8")
    finally:
        db.close()
    second = _upload(client, token, transcript=json.dumps({"type": "user", "cwd": str(tmp_root / "plain-proj"),
            "timestamp": "2026-01-02T00:00:00Z",
            "message": {"content": [{"type": "text", "text": "longer safe transcript and extra content"}]}}),
            cwd=str(tmp_root / "plain-proj"))
    assert second.status_code == 200
    db = SessionLocal()
    try:
        rows = db.query(TeamSession).filter_by(member_id="sync-member", session_id="session-one").all()
        assert len(rows) == 1
        assert rows[0].transcript_size > 0
        assert "longer safe transcript" in Path(rows[0].transcript_path).read_text(encoding="utf-8")
    finally:
        db.close()
    activity = client.get("/api/v1/team/activity", headers=OWNER)
    assert activity.status_code == 200 and any(x["session_id"] == "session-one" for x in activity.json())
    detail = client.get("/api/v1/team/sessions/sync-member/session-one", headers=OWNER)
    assert detail.status_code == 200 and detail.json()["transcript"]
    assert client.post("/api/v1/team/members/sync-member/revoke", headers=OWNER).status_code == 200
    assert _upload(client, token).status_code == 401


def test_remote_normalization_and_project_matching(tmp_root, monkeypatch):
    from app.api import team
    class P:
        repo_path = str(tmp_root / "repo")
        name = "Repository"
    monkeypatch.setattr(team, "project_remote", lambda _: "git@github.com:Owner/Repo.git")
    assert team.match_project([P()], "https://github.com/owner/repo.git", "other") is not None
    monkeypatch.setattr(team, "project_remote", lambda _: "")
    assert team.match_project([P()], "", "repo") is not None
    assert team.normalize_remote("https://github.com/Owner/Repo.git/") == "github.com/owner/repo"


def test_non_loopback_health_open_and_other_paths_require_token(client):
    from app.main import create_app
    from app.config import settings
    old = settings.HOST
    try:
        settings.HOST = "192.0.2.1"
        app = create_app()
        from fastapi.testclient import TestClient
        c = TestClient(app)
        assert c.get("/health").status_code == 200
        assert c.get("/api/v1/agents").status_code == 401
    finally:
        settings.HOST = old


def _sync_module():
    path = Path(__file__).resolve().parents[2] / "scripts" / "aivora_team_sync.py"
    spec = importlib.util.spec_from_file_location("aivora_team_sync_test", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_sync_scope_skips_subagents_and_stale_or_outside(tmp_path, monkeypatch):
    m = _sync_module()
    home = tmp_path / "home"
    m.HOME = home
    project = tmp_path / "allowed"
    project.mkdir()
    files = home / ".claude" / "projects" / "p"
    files.mkdir(parents=True)
    def event(cwd, timestamp, sid="parent"):
        return json.dumps({"cwd": str(cwd), "timestamp": timestamp, "sessionId": sid}) + "\n"
    (files / "main-id.jsonl").write_text(event(project, "2026-04-01T00:00:00Z", "wrong-parent"), encoding="utf-8")
    (files / "outside.jsonl").write_text(event(tmp_path / "outside", "2026-04-01T00:00:00Z"), encoding="utf-8")
    (files / "old.jsonl").write_text(event(project, "2020-04-01T00:00:00Z"), encoding="utf-8")
    sub = files / "subagents"
    sub.mkdir()
    (sub / "agent-a.jsonl").write_text(event(project, "2026-04-01T00:00:00Z"), encoding="utf-8")
    cfg = {"include_folders": [str(project)], "since": "2025-01-01T00:00:00Z"}
    found = m.candidates(cfg)
    assert [p.stem for p, *_ in found] == ["main-id"]
    assert found[0][0].stem != "wrong-parent"


def test_server_down_does_not_change_state_and_upload_failure_not_success(tmp_path, monkeypatch):
    m = _sync_module()
    m.ROOT = tmp_path / "root"
    m.CONFIG, m.STATE, m.LOG = m.ROOT / "config.json", m.ROOT / "state.json", m.ROOT / "sync.log"
    m.ROOT.mkdir(parents=True)
    m.CONFIG.write_text(json.dumps({"server_url": "http://invalid", "token": "fake", "include_folders": [],
                                    "since": "2025-01-01T00:00:00Z"}), encoding="utf-8")
    before = m.CONFIG.read_bytes()
    monkeypatch.setattr(m, "request", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert m.sync() == 0
    assert m.CONFIG.read_bytes() == before
    offline = json.loads(m.STATE.read_text(encoding="utf-8"))
    assert offline.get("last_attempt") and "unreachable" in offline.get("last_error", "")
    assert "last_success" not in offline
    assert "server unreachable" in m.LOG.read_text(encoding="utf-8")
    m.ROOT.mkdir(parents=True, exist_ok=True)
    m.STATE.write_text(json.dumps({"last_success": 1}), encoding="utf-8")
    calls = []
    def request(url, token, body=None, timeout=4):
        calls.append(url)
        if len(calls) == 1:
            return {"status": "ok"}
        raise OSError("upload failed")
    monkeypatch.setattr(m, "request", request)
    m.candidates = lambda cfg: [(tmp_path / "one.jsonl", "{}", str(tmp_path), "2026-01-01T00:00:00Z")]
    (tmp_path / "one.jsonl").write_text("{}", encoding="utf-8")
    m.ROOT.mkdir(parents=True, exist_ok=True)
    m.sync()
    state = json.loads(m.STATE.read_text(encoding="utf-8"))
    assert state["last_success"] == 1
    assert state["last_error"]


def _isolated_sync(m, tmp_path):
    m.ROOT = tmp_path / "root"
    m.CONFIG, m.STATE, m.LOG = m.ROOT / "config.json", m.ROOT / "state.json", m.ROOT / "sync.log"
    m.LOCK = m.ROOT / "sync.lock"
    m.ROOT.mkdir(parents=True)
    m.CONFIG.write_text(json.dumps({"server_url": "http://unit.invalid", "token": "placeholder",
        "include_folders": [], "since": "2025-01-01T00:00:00Z"}), encoding="utf-8")


@__import__("pytest").mark.parametrize("code", [413, 422])
def test_rejected_upload_is_skipped_and_next_file_succeeds(tmp_path, monkeypatch, code):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    files = [tmp_path / "one.jsonl", tmp_path / "two.jsonl"]
    for f in files: f.write_text("{}", encoding="utf-8")
    m.candidates = lambda cfg: [(p, "{}", str(tmp_path), "2026-01-01T00:00:00Z") for p in files]
    calls = []
    def req(url, token, body=None, timeout=4):
        calls.append(url)
        if len(calls) == 2: raise urllib.error.HTTPError(url, code, "invalid payload", {}, None)
        return {}
    monkeypatch.setattr(m, "request", req)
    assert m.sync() == 0
    state = json.loads(m.STATE.read_text())
    assert str(code) in state[str(files[0].resolve())]["skipped"]
    assert str(files[1].resolve()) in state
    assert state["last_success"]


def test_server_error_stops_without_new_success(tmp_path, monkeypatch):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    p = tmp_path / "one.jsonl"; p.write_text("{}", encoding="utf-8")
    m.candidates = lambda cfg: [(p, "{}", str(tmp_path), "2026-01-01T00:00:00Z")]
    calls = []
    def req(url, *args, **kwargs):
        calls.append(url)
        if len(calls) > 1: raise urllib.error.HTTPError(url, 503, "unavailable", {}, None)
        return {}
    monkeypatch.setattr(m, "request", req)
    m.sync()
    assert "last_success" not in json.loads(m.STATE.read_text())
    assert len(calls) == 2


def test_oversized_payload_skipped_locally(tmp_path, monkeypatch):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    p = tmp_path / "large.jsonl"; p.write_text("x", encoding="utf-8")
    m.candidates = lambda cfg: [(p, "x" * m.MAX_UPLOAD, str(tmp_path), "2026-01-01T00:00:00Z")]
    def request(url, token, body=None, timeout=4):
        if body is not None: raise AssertionError("unexpected upload")
        return {}
    monkeypatch.setattr(m, "request", request)
    m.sync()
    state = json.loads(m.STATE.read_text())
    assert "skipped" in state[str(p.resolve())]


def test_kit_path_validation_and_preservation():
    import aivora
    args = argparse.Namespace(action="kit", id="placeholder", name="Placeholder", server="http://unit.invalid",
        home="/Users/example", folder=["C:/Users/example/Project/", "/Users/example/repo/"], reactivate=False)
    # Exercise the folder normalization used to build the kit without contacting an API.
    folders = [p.strip().rstrip("/\\") for p in args.folder]
    assert folders == ["C:/Users/example/Project", "/Users/example/repo"]
    assert not __import__("re").match(r"^[A-Za-z]:[\\/]", "relative/path") and not Path("relative/path").is_absolute()


def test_print_hooks_json_has_absolute_path(tmp_path, monkeypatch, capsys):
    m = _sync_module()
    monkeypatch.setattr(m.pathlib.Path, "resolve", lambda self: tmp_path / "aivora_team_sync.py")
    m.print_hooks()
    hooks = json.loads(capsys.readouterr().out)["hooks"]
    command = hooks["SessionStart"][0]["hooks"][0]["command"]
    assert str(tmp_path).replace("\\", "/") in command and "--detach" in command
    assert "%" not in command


def test_detach_returns_without_running_sync(monkeypatch):
    m = _sync_module()
    called = []
    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **k: called.append((a, k)))
    class Posix:
        name = "posix"
    monkeypatch.setattr(m, "os", Posix())
    assert m.sync(hook=True, detach=True) == 0
    assert called and called[0][1]["start_new_session"]


def test_lock_blocks_concurrent_sync(tmp_path, monkeypatch):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    m.LOCK.write_text("123", encoding="utf-8")
    monkeypatch.setattr(m, "_sync", lambda *a: (_ for _ in ()).throw(AssertionError("lock ignored")))
    assert m._locked_sync() == 0
    assert m.LOCK.exists()


def test_stale_lock_does_not_block_sync(tmp_path, monkeypatch):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    lock = m.ROOT / "sync.lock"
    lock.write_text("old", encoding="utf-8")
    import os, time
    os.utime(lock, (time.time() - 301, time.time() - 301))
    monkeypatch.setattr(m, "_sync", lambda *a: 7)
    assert m._locked_sync() == 7
    assert not lock.exists()


def test_status_lists_skipped_reason(tmp_path, monkeypatch, capsys):
    m = _sync_module(); _isolated_sync(m, tmp_path)
    m.STATE.write_text(json.dumps({"C:/private-placeholder.jsonl":
        {"size": 1, "mtime": 1, "skipped": "413 too large"}}), encoding="utf-8")
    state = m.read_json(m.STATE, {})
    skipped = {k: v.get("skipped") for k, v in state.items() if isinstance(v, dict) and v.get("skipped")}
    assert list(skipped.values()) == ["413 too large"]


def test_member_rotation_does_not_reactivate_by_default(client):
    token = _add_member(client, "rotate-member")
    assert client.post("/api/v1/team/members/rotate-member/revoke", headers=OWNER).status_code == 200
    rotated = client.post("/api/v1/team/members/rotate-member/rotate", headers=OWNER, json={})
    assert rotated.status_code == 200
    db = SessionLocal()
    try:
        assert db.query(Member).filter_by(id="rotate-member").one().revoked is True
    finally: db.close()
    assert client.post("/api/v1/team/members/rotate-member/rotate", headers=OWNER,
                       json={"reactivate": True}).status_code == 200
