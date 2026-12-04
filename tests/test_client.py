"""Teammate sync client (scripts/teamsynq_sync.py) and owner kit tests."""
import importlib.util
import json
import os
import sys
import time
import urllib.error
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _client():
    spec = importlib.util.spec_from_file_location("teamsynq_sync_test", SCRIPTS / "teamsynq_sync.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _isolated(m, tmp_path, cfg=None):
    m.ROOT = tmp_path / "root"
    m.CONFIG, m.STATE, m.LOG = m.ROOT / "config.json", m.ROOT / "state.json", m.ROOT / "sync.log"
    m.LOCK = m.ROOT / "sync.lock"
    m.ROOT.mkdir(parents=True, exist_ok=True)
    m.CONFIG.write_text(json.dumps(cfg or {"server_url": "http://unit.invalid", "token": "placeholder",
                                           "include_folders": [str(tmp_path)], "since": "2025-01-01T00:00:00Z"}), encoding="utf-8")


def _fake_files(m, tmp_path, names):
    files = [tmp_path / n for n in names]
    for f in files:
        f.write_text("{}", encoding="utf-8")
    transcript = json.dumps({"cwd": str(tmp_path), "timestamp": "2026-01-01T00:00:00Z",
                             "type": "user", "message": {"content": []}})
    m.candidates = lambda cfg: [(p, transcript, str(tmp_path), "2026-01-01T00:00:00Z") for p in files]
    return files


def test_scope_skips_subagents_outside_folders_and_old_sessions(tmp_path):
    m = _client()
    m.HOME = tmp_path / "home"
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    proj = m.HOME / ".claude" / "projects" / "p"
    (proj / "sess" / "subagents").mkdir(parents=True)

    def ev(cwd, ts, sid="parent"):
        return json.dumps({"cwd": str(cwd), "timestamp": ts, "sessionId": sid}) + "\n"

    (proj / "main-id.jsonl").write_text(ev(allowed / "sub", "2026-04-01T00:00:00Z", "wrong-parent"), encoding="utf-8")
    (proj / "outside.jsonl").write_text(ev(tmp_path / "elsewhere", "2026-04-01T00:00:00Z"), encoding="utf-8")
    (proj / "old.jsonl").write_text(ev(allowed, "2020-04-01T00:00:00Z"), encoding="utf-8")
    (proj / "sess" / "subagents" / "agent-a.jsonl").write_text(ev(allowed, "2026-04-01T00:00:00Z"), encoding="utf-8")
    found = m.candidates({"include_folders": [str(allowed)], "since": "2025-01-01T00:00:00Z"})
    assert [p.stem for p, *_ in found] == ["main-id"]  # session id comes from the file name


def test_server_off_records_attempt_without_success(tmp_path, monkeypatch):
    m = _client()
    _isolated(m, tmp_path)
    monkeypatch.setattr(m, "request", lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    assert m.sync() == 0
    state = json.loads(m.STATE.read_text(encoding="utf-8"))
    assert state["last_attempt"] and "unreachable" in state["last_error"] and "last_success" not in state
    assert "server unreachable" in m.LOG.read_text(encoding="utf-8")


def test_withhold_removes_thinking_only_when_patterns_configured():
    m = _client()
    text = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "thinking", "thinking": "Acme secret"},
        {"type": "redacted_thinking", "data": "private"},
        {"type": "text", "text": "Visible reply"}]}})
    stripped = json.loads(m.withhold(text, ["mcp__*crm*"]))
    assert [b["type"] for b in stripped["message"]["content"]] == ["text"]
    retained = json.loads(m.withhold(text, []))
    assert [b["type"] for b in retained["message"]["content"]] == ["thinking", "redacted_thinking", "text"]


def test_withhold_blanks_tool_use_result_for_matched_result():
    m = _client()
    text = json.dumps({"type": "assistant", "toolUseResult": "private output", "message": {"content": [
        {"type": "tool_use", "id": "call-1", "name": "mcp__crm__get", "input": {"x": "private"}},
        {"type": "tool_result", "tool_use_id": "call-1", "content": "private"}]}})
    event = json.loads(m.withhold(text, ["mcp__*crm*"]))
    assert event["toolUseResult"] == "[private tool data withheld]"
    assert event["message"]["content"][1]["content"] == "[private tool data withheld: it stays on this PC]"


def test_json_escaped_private_key_redacted():
    from teamsynq.redact import redact
    transcript_line = json.dumps({"text": "-----BEGIN PRIVATE KEY-----\nFAKEKEY\n-----END PRIVATE KEY-----"})
    assert "[REDACTED]" in redact(transcript_line)
    assert "FAKEKEY" not in redact(transcript_line)


@pytest.mark.parametrize("code", [413, 422])
def test_rejected_upload_is_skipped_and_next_file_uploads(tmp_path, monkeypatch, code):
    m = _client()
    _isolated(m, tmp_path)
    files = _fake_files(m, tmp_path, ["one.jsonl", "two.jsonl"])
    calls = []

    def req(url, token, body=None, timeout=4):
        calls.append(url)
        if len(calls) == 2:  # health, then the first upload fails
            raise urllib.error.HTTPError(url, code, "rejected", {}, None)
        return {}

    monkeypatch.setattr(m, "request", req)
    m.sync()
    state = json.loads(m.STATE.read_text())
    assert str(code) in state[str(files[0].resolve())]["skipped"]
    assert "skipped" not in state[str(files[1].resolve())]
    assert state["last_success"]
    assert all("/api/v1/sessions" in u for u in calls[1:])


def test_server_error_stops_run_without_success(tmp_path, monkeypatch):
    m = _client()
    _isolated(m, tmp_path)
    _fake_files(m, tmp_path, ["one.jsonl", "two.jsonl"])
    calls = []

    def req(url, *a, **k):
        calls.append(url)
        if len(calls) > 1:
            raise urllib.error.HTTPError(url, 503, "unavailable", {}, None)
        return {}

    monkeypatch.setattr(m, "request", req)
    m.sync()
    assert "last_success" not in json.loads(m.STATE.read_text())
    assert len(calls) == 2  # stopped after the first failure


def test_oversized_session_skipped_without_sending(tmp_path, monkeypatch):
    m = _client()
    _isolated(m, tmp_path)
    p = tmp_path / "large.jsonl"
    p.write_text("x", encoding="utf-8")
    huge = json.dumps({"cwd": str(tmp_path), "timestamp": "2026-01-01T00:00:00Z",
                       "type": "user", "message": {"content": [{"type": "text", "text": "x" * m.MAX_UPLOAD}]}})
    m.candidates = lambda cfg: [(p, huge, str(tmp_path), "2026-01-01T00:00:00Z")]

    def req(url, token, body=None, timeout=4):
        assert body is None, "oversized session must not be uploaded"
        return {}

    monkeypatch.setattr(m, "request", req)
    m.sync()
    assert "skipped" in json.loads(m.STATE.read_text())[str(p.resolve())]


def test_unchanged_files_not_reuploaded(tmp_path, monkeypatch):
    m = _client()
    _isolated(m, tmp_path)
    _fake_files(m, tmp_path, ["one.jsonl"])
    uploads = []
    monkeypatch.setattr(m, "request", lambda url, token, body=None, timeout=4: uploads.append(body) or {})
    m.sync()
    m.sync()
    assert len([b for b in uploads if b]) == 1


def test_sync_filters_events_by_since_and_folders(tmp_path, monkeypatch):
    m = _client()
    allowed, outside = tmp_path / "allowed", tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()
    _isolated(m, tmp_path, {"server_url": "http://unit.invalid", "token": "placeholder",
                           "include_folders": [str(allowed)], "since": "2026-01-02T00:00:00Z"})

    def event(ts, cwd=None, text="event"):
        obj = {"timestamp": ts, "type": "user", "message": {"content": [{"type": "text", "text": text}]}}
        if cwd is not None:
            obj["cwd"] = str(cwd)
        return json.dumps(obj)

    sessions = [
        ("continues", [event("2026-01-01T23:00:00Z", allowed, "old"),
                       event("2026-01-02T01:00:00Z", None, "new")]),
        ("moves", [event("2026-01-02T01:00:00Z", allowed, "kept"),
                   event("2026-01-02T02:00:00Z", outside, "private"),
                   event("2026-01-02T03:00:00Z", allowed, "also kept")]),
        ("expired", [event("2026-01-01T20:00:00Z", allowed, "old only")]),
    ]
    paths = []
    for sid, events in sessions:
        p = tmp_path / f"{sid}.jsonl"
        p.write_text("\n".join(events), encoding="utf-8")
        paths.append(p)
    m.candidates = lambda cfg: [(p, p.read_text(encoding="utf-8"), str(allowed),
                                  "2026-01-01T23:00:00Z") for p in paths]
    uploads = []
    monkeypatch.setattr(m, "request", lambda url, token, body=None, timeout=4: uploads.append(body) or {})
    m.sync()
    by_id = {b["session_id"]: b for b in uploads if b}
    assert set(by_id) == {"continues", "moves"}
    assert "old" not in by_id["continues"]["transcript"] and "new" in by_id["continues"]["transcript"]
    assert by_id["continues"]["started_at"] == by_id["continues"]["ended_at"] == "2026-01-02T01:00:00Z"
    assert "private" not in by_id["moves"]["transcript"]
    assert "kept" in by_id["moves"]["transcript"] and "also kept" in by_id["moves"]["transcript"]
    assert by_id["moves"]["started_at"] == "2026-01-02T01:00:00Z"
    assert by_id["moves"]["ended_at"] == "2026-01-02T03:00:00Z"


def test_withheld_result_is_stripped_even_when_its_call_is_before_since(tmp_path, monkeypatch):
    m = _client()
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    _isolated(m, tmp_path, {"server_url": "http://unit.invalid", "token": "placeholder",
                           "include_folders": [str(allowed)], "since": "2026-01-02T00:00:00Z",
                           "withhold_tools": ["mcp__*crm*"], "withhold_label": "CRM"})
    events = [
        {"timestamp": "2026-01-01T23:59:59Z", "cwd": str(allowed), "type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "mcp__acme_crm__quote", "input": {"q": "secret quote"}}]}},
        {"timestamp": "2026-01-02T00:00:01Z", "cwd": str(allowed), "type": "user",
         "toolUseResult": "Client total 999", "message": {"content": [
             {"type": "tool_result", "tool_use_id": "t1", "content": "Client total 999"}]}},
    ]
    p = tmp_path / "boundary.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
    m.candidates = lambda cfg: [(p, p.read_text(encoding="utf-8"), str(allowed), "2026-01-01T23:59:59Z")]
    uploads = []
    monkeypatch.setattr(m, "request", lambda url, token, body=None, timeout=4: uploads.append(body) or {})
    m.sync()
    body = next(b for b in uploads if b)
    assert "Client total 999" not in body["transcript"] and "secret quote" not in body["transcript"]
    assert "CRM data withheld" in body["transcript"]


def test_print_hooks_uses_absolute_path_and_detach(tmp_path, monkeypatch, capsys):
    m = _client()
    monkeypatch.setattr(m.pathlib.Path, "resolve", lambda self: tmp_path / "teamsynq_sync.py")
    m.print_hooks()
    hooks = json.loads(capsys.readouterr().out)["hooks"]
    cmd = hooks["SessionEnd"][0]["hooks"][0]["command"]
    assert str(tmp_path).replace("\\", "/") in cmd and "--detach" in cmd and "%" not in cmd
    assert set(hooks) == {"SessionStart", "SessionEnd"}


def test_detach_spawns_and_returns(monkeypatch):
    m = _client()
    spawned = []
    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **k: spawned.append(k))
    monkeypatch.setattr(m, "_locked_sync", lambda *a: (_ for _ in ()).throw(AssertionError("ran inline")))
    assert m.sync(hook=True, detach=True) == 0
    assert spawned and ("creationflags" in spawned[0] or spawned[0].get("start_new_session"))


def test_lock_blocks_second_sync_and_stale_lock_is_cleared(tmp_path, monkeypatch):
    m = _client()
    _isolated(m, tmp_path)
    lock = m.ROOT / "sync.lock"
    lock.write_text("123", encoding="utf-8")
    monkeypatch.setattr(m, "_sync", lambda *a: 7)
    assert m._locked_sync() == 0 and lock.exists()
    os.utime(lock, (time.time() - 301, time.time() - 301))
    assert m._locked_sync() == 7 and not lock.exists()


def test_status_shows_skipped_and_errors(tmp_path, monkeypatch, capsys):
    m = _client()
    _isolated(m, tmp_path)
    m.STATE.write_text(json.dumps({"C:/example/a.jsonl": {"size": 1, "mtime": 1, "skipped": "413 too large"},
                                   "last_error": "server unreachable: example"}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["teamsynq_sync.py", "status"])
    m.main()
    out = capsys.readouterr().out
    assert "Skipped: 1" in out and "413 too large" in out and "server unreachable" in out


# ---------------------------------------------------------------- owner kit
def test_kit_keeps_folders_verbatim_and_rejects_relative():
    cli = _cli()
    assert cli.kit_folders(["C:/Users/example/Project/", "/Users/example/repo/", "~/code/x"]) == [
        "C:/Users/example/Project", "/Users/example/repo", "~/code/x"]
    with pytest.raises(SystemExit):
        cli.kit_folders(["relative/path"])


def test_write_kit_contents(tmp_path):
    cli = _cli()
    kit = cli.write_kit("example", "placeholder-key", "http://unit.invalid:8710/", "/Users/example",
                        ["/Users/example/repo"], data_dir=tmp_path)
    cfg = json.loads((kit / "config.json").read_text(encoding="utf-8"))
    assert cfg["server_url"] == "http://unit.invalid:8710" and cfg["include_folders"] == ["/Users/example/repo"]
    assert cfg["token"] == "placeholder-key" and cfg["since"].endswith("Z")
    assert (kit / "teamsynq_sync.py").exists()
    readme = (kit / "README.md").read_text(encoding="utf-8")
    assert 'python3 "/Users/example/.teamsynq-sync/teamsynq_sync.py" sync --hook --detach' in readme
    win = cli.write_kit("example2", "k", "http://unit.invalid:8710", "C:\\Users\\example", ["C:/x"], data_dir=tmp_path)
    assert 'python "C:/Users/example/.teamsynq-sync/teamsynq_sync.py"' in (win / "README.md").read_text(encoding="utf-8")


def _cli():
    spec = importlib.util.spec_from_file_location("teamsynq_cli_test", SCRIPTS / "teamsynq.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m
