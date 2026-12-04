import json
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from conftest import auth


def _member(client, owner, mid=None):
    mid = mid or "m-" + uuid.uuid4().hex[:8]
    r = client.post("/api/v1/members", headers=owner, json={"id": mid, "name": "Example Member"})
    assert r.status_code == 200, r.text
    return mid, r.json()["token"]


def _event(text="hello", ts="2026-01-02T00:00:00Z", cwd="/work/example-repo", **extra):
    return json.dumps({"type": "user", "cwd": cwd, "timestamp": ts,
                       "message": {"content": [{"type": "text", "text": text}]}, **extra})


def _upload(client, token, sid="session-one", transcript=None, project=None, **extra):
    body = {"session_id": sid, "project": project or {"name": "example-repo", "remote": ""},
            "transcript": transcript or _event(), **extra}
    return client.post("/api/v1/sessions", headers=auth(token), json=body)


def test_member_key_cannot_use_owner_endpoints(client, owner):
    _, token = _member(client, owner)
    for method, path in (("GET", "/api/v1/members"), ("GET", "/api/v1/activity"), ("GET", "/api/v1/projects")):
        assert client.request(method, path, headers=auth(token), json={}).status_code == 401
    assert client.post("/api/v1/members", headers=auth(token), json={}).status_code == 403


def test_owner_key_cannot_upload_and_bad_keys_rejected(client, owner):
    assert client.post("/api/v1/sessions", headers=owner, json={}).status_code == 401
    assert _upload(client, "not-a-real-key").status_code == 401
    assert client.get("/api/v1/members").status_code == 401


def test_upload_redacts_and_records_summary(client, owner, data_dir):
    mid, token = _member(client, owner)
    transcript = "\n".join([
        _event("please fix sk-abcdefghijklmnopqrstuvwxyz1234", ts="2026-01-02T00:00:00Z"),
        json.dumps({"type": "assistant", "timestamp": "2026-01-02T00:05:00Z", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "/work/example-repo/app.py"}},
            {"type": "text", "text": "Done."}]}}),
    ])
    r = _upload(client, token, transcript=transcript)
    assert r.status_code == 200 and r.json()["stored"], r.text
    stored = (data_dir / "sessions" / mid / "session-one.jsonl").read_text(encoding="utf-8")
    assert "[REDACTED]" in stored and "sk-abcdef" not in stored
    rows = client.get(f"/api/v1/activity?member={mid}", headers=owner).json()
    assert len(rows) == 1
    row = rows[0]
    assert row["files_edited"] == ["app.py"] and row["request_count"] == 1
    assert row["started_at"] == "2026-01-02T00:00:00+00:00" and row["ended_at"] == "2026-01-02T00:05:00+00:00"
    detail = client.get(f"/api/v1/sessions/{mid}/session-one", headers=owner).json()
    assert detail["summary"]["last_message"] == "Done." and "[REDACTED]" in detail["transcript"]


def test_reupload_replaces_and_shorter_is_ignored(client, owner):
    mid, token = _member(client, owner)
    assert _upload(client, token, transcript=_event("short")).status_code == 200
    longer = _event("short") + "\n" + _event("a much longer follow-up request", ts="2026-01-02T01:00:00Z")
    assert _upload(client, token, transcript=longer).json()["stored"] is True
    again = _upload(client, token, transcript=_event("short"))
    assert again.json()["stored"] is False
    rows = client.get(f"/api/v1/activity?member={mid}", headers=owner).json()
    assert len(rows) == 1 and rows[0]["request_count"] == 2


def test_same_size_reupload_does_not_replace_transcript(client, owner, data_dir):
    mid, token = _member(client, owner)
    original = _event("hello")
    assert _upload(client, token, transcript=original).json()["stored"] is True
    replacement = _event("world")
    assert len(replacement.encode()) == len(original.encode())
    result = _upload(client, token, transcript=replacement)
    assert result.json()["stored"] is False
    stored = (data_dir / "sessions" / mid / "session-one.jsonl").read_text(encoding="utf-8")
    assert stored == original


def test_upload_rejects_oversized_content_length_before_body(client, owner):
    _, token = _member(client, owner)
    response = client.post("/api/v1/sessions", headers={
        **auth(token), "Content-Length": str(20 * 1024 * 1024 + 1)
    }, content=b"{}")
    assert response.status_code == 413


def test_upload_rejects_oversized_body_without_content_length(client, owner):
    _, token = _member(client, owner)
    response = client.post("/api/v1/sessions", headers=auth(token),
                           content=b"x" * (20 * 1024 * 1024 + 1))
    assert response.status_code == 413


def test_invalid_payloads_rejected(client, owner):
    _, token = _member(client, owner)
    assert _upload(client, token, sid="../escape").status_code == 422
    assert _upload(client, token, transcript="not json").status_code == 422
    assert client.post("/api/v1/sessions", headers=auth(token), json={"session_id": "x"}).status_code == 422


def test_revoked_member_rejected_and_rotation_keeps_revoked(client, owner):
    mid, token = _member(client, owner)
    assert client.post(f"/api/v1/members/{mid}/revoke", headers=owner).status_code == 200
    assert _upload(client, token).status_code == 401
    rotated = client.post(f"/api/v1/members/{mid}/rotate", headers=owner, json={}).json()
    assert rotated["revoked"] is True
    assert _upload(client, rotated["token"]).status_code == 401
    back = client.post(f"/api/v1/members/{mid}/rotate", headers=owner, json={"reactivate": True}).json()
    assert back["revoked"] is False and _upload(client, back["token"]).status_code == 200
    assert _upload(client, rotated["token"]).status_code == 401  # replaced keys stay dead


def test_project_matching_by_remote_then_folder_else_inbox(client, owner):
    pid = "p-" + uuid.uuid4().hex[:6]
    folder = "folder-" + pid
    assert client.post("/api/v1/projects", headers=owner, json={
        "id": pid, "name": "Example", "remote": "git@github.com:Example/Repo-" + pid + ".git",
        "folder": folder}).status_code == 200
    _, token = _member(client, owner)
    by_remote = _upload(client, token, sid="s1", project={"name": "x", "remote": f"https://github.com/example/repo-{pid}"})
    by_folder = _upload(client, token, sid="s2", project={"name": folder.upper(), "remote": ""})
    unknown = _upload(client, token, sid="s3", project={"name": "unknown", "remote": ""})
    # Work in a subfolder of the project folder still counts, on Windows and macOS paths.
    win_sub = _upload(client, token, sid="s4", project={"name": "src", "remote": ""},
                      cwd=f"C:\\Users\\alex\\Team\\{folder}\\src")
    mac_sub = _upload(client, token, sid="s5", project={"name": "notes", "remote": ""},
                      cwd=f"/Users/alex/Team/{folder}/docs/notes")
    assert [r.json()["project_id"] for r in (by_remote, by_folder, unknown, win_sub, mac_sub)] == [
        pid, pid, "inbox", pid, pid]
    assert client.post("/api/v1/projects", headers=owner, json={"id": pid, "name": "dup"}).status_code == 409
    assert client.delete(f"/api/v1/projects/{pid}", headers=owner).status_code == 200


def test_activity_filters(client, owner):
    mid, token = _member(client, owner)
    _upload(client, token, sid="old", transcript=_event(ts="2025-06-01T00:00:00Z"))
    _upload(client, token, sid="new", transcript=_event(ts="2026-06-01T00:00:00Z"))
    rows = client.get(f"/api/v1/activity?member={mid}&since=2026-01-01", headers=owner).json()
    assert [r["session_id"] for r in rows] == ["new"]


def test_activity_since_normalizes_offset_timestamps(client, owner):
    mid, token = _member(client, owner)
    _upload(client, token, sid="z-time", transcript=_event(ts="2026-01-01T00:00:00Z"))
    _upload(client, token, sid="offset-time", transcript=_event(ts="2026-01-01T06:00:00+05:30"))
    rows = client.get(f"/api/v1/activity?member={mid}&since=2026-01-01T00:30:00Z", headers=owner).json()
    assert {r["session_id"] for r in rows} == {"offset-time"}


def test_dashboard_token_is_read_only(client, owner):
    code = client.post("/api/v1/dashboard/code", headers=owner).json()["code"]
    token = client.post("/api/v1/dashboard/login", json={"code": code}).json()["token"]
    dash = auth(token)
    mid, _ = _member(client, owner, "dash-test-member")
    pid = "dash-test-project"
    assert client.post("/api/v1/projects", headers=owner, json={"id": pid, "name": "Example"}).status_code == 200
    mutations = [
        ("POST", "/api/v1/members", {"id": "dash-created", "name": "Example"}),
        ("POST", f"/api/v1/members/{mid}/revoke", {}),
        ("POST", f"/api/v1/members/{mid}/rotate", {}),
        ("POST", "/api/v1/projects", {"id": "dash-project", "name": "Example"}),
        ("DELETE", f"/api/v1/projects/{pid}", {}),
        ("PUT", "/api/v1/team/project", {"id": pid}),
        ("POST", "/api/v1/dashboard/code", {}),
    ]
    for method, path, body in mutations:
        assert client.request(method, path, headers=dash, json=body).status_code == 403, path
    assert client.get("/api/v1/activity", headers=dash).status_code == 200
    assert client.get("/api/v1/reports", headers=dash).status_code == 200


def test_member_ids_require_valid_full_match(client, owner):
    for mid in (".", "..", "-x"):
        assert client.post("/api/v1/members", headers=owner, json={"id": mid, "name": "Example"}).status_code == 422
    for mid in ("alex", "a.b", "x-1"):
        assert client.post("/api/v1/members", headers=owner,
                           json={"id": mid, "name": "Example"}).status_code == 200


def test_upload_rejects_withheld_tool_input(client, owner, monkeypatch):
    from teamsynq import config
    monkeypatch.setattr(config, "WITHHOLD_TOOLS", ["mcp__*crm*"])
    _, token = _member(client, owner)
    event = {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "mcp__acme_crm__get", "input": {"query": "private value"}}]}}
    response = _upload(client, token, sid="withheld-session", transcript=json.dumps(event))
    assert response.status_code == 422 and "withheld-session" in response.text
    assert "private value" not in response.text
    event["message"]["content"][0]["input"] = {}
    assert _upload(client, token, sid="empty-input-session", transcript=json.dumps(event)).status_code == 200


def test_upload_withholds_confidential_summary_fields(client, owner, monkeypatch):
    from teamsynq import config
    monkeypatch.setattr(config, "CONFIDENTIAL_TERMS", [])
    mid, token = _member(client, owner)
    response = _upload(client, token, sid="confidential-session",
                       transcript=_event("Call the client on +91 98765 43210"))
    assert response.status_code == 200
    row = client.get(f"/api/v1/activity?member={mid}", headers=owner).json()[0]
    assert row["title"] == "[withheld: looked confidential]"
    transcript = "\n".join([
        _event("Call the client on +91 98765 43210"),
        json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "C:/Users/sam/clients/x/quote.xlsx"}},
            {"type": "tool_use", "name": "Edit", "input": {
                "file_path": "C:/Users/sam/clients/x/client-ABCDE1234F.xlsx"}}]}}),
    ])
    assert _upload(client, token, sid="paths-session", transcript=transcript).status_code == 200
    rows = client.get(f"/api/v1/activity?member={mid}", headers=owner).json()
    assert rows[1]["files_edited"] == ["quote.xlsx", "[withheld file name]"]
    assert "C:/Users" not in json.dumps(rows)
    detail = client.get(f"/api/v1/sessions/{mid}/confidential-session", headers=owner).json()
    assert detail["summary"]["first_request"] == "[withheld: looked confidential]"


def test_upload_rejects_confidential_terms(client, owner, monkeypatch):
    from teamsynq import config
    monkeypatch.setattr(config, "CONFIDENTIAL_TERMS", ["Acme Villa"])
    _, token = _member(client, owner)
    response = _upload(client, token, sid="villa-session", transcript=_event("Visited Acme Villa"))
    assert response.status_code == 422 and "villa-session" in response.text
    assert "Acme Villa" not in response.text


def test_summary_withholds_confidential_metadata_and_paths(client, owner, monkeypatch):
    from teamsynq import config
    monkeypatch.setattr(config, "CONFIDENTIAL_TERMS", [])
    mid, token = _member(client, owner)
    transcript = "\n".join([
        json.dumps({"type": "user", "message": {"content": [
            {"type": "text", "text": "Call the client on +91 98765 43210"}]}}),
        json.dumps({"type": "assistant", "type2": "unused", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "C:/Users/sam/clients/x/quote.xlsx"}},
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "client-ABCDE1234F.xlsx"}}]}}),
    ])
    transcript = json.dumps({"type": "user", "message": {"content": [
        {"type": "text", "text": "Call the client on +91 98765 43210"}]}})
    transcript += "\n" + json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Edit", "input": {"file_path": "C:/Users/sam/clients/x/quote.xlsx"}},
        {"type": "tool_use", "name": "Edit", "input": {"file_path": "client-ABCDE1234F.xlsx"}}]}})
    assert _upload(client, token, transcript=transcript).status_code == 200
    rows = client.get(f"/api/v1/activity?member={mid}", headers=owner).json()
    assert rows[0]["title"] == "[withheld: looked confidential]"
    assert rows[0]["files_edited"] == ["quote.xlsx", "[withheld file name]"]
    assert "C:/Users/sam/clients/x" not in json.dumps(rows)


def test_network_bind_requires_a_key_except_health(owner):
    from teamsynq.server import create_app
    c = TestClient(create_app(host="192.0.2.10"))
    assert c.get("/health").status_code == 200
    assert c.get("/api/v1/activity").status_code == 401
    assert c.get("/api/v1/activity", headers=owner).status_code == 200
    _, token = _member(c, owner)
    # A member must still be able to upload when the server is on the network.
    assert _upload(c, token).status_code == 200


def test_loopback_behind_a_tunnel_still_requires_a_key(owner):
    from teamsynq.server import create_app
    c = TestClient(create_app(host="127.0.0.1", require_keys=True))
    assert c.get("/health").status_code == 200
    assert c.get("/api/v1/activity").status_code == 401
    assert c.get("/api/v1/activity", headers=owner).status_code == 200


def test_owner_key_file_created_and_not_logged(data_dir, caplog):
    from teamsynq.auth import owner_token
    token = owner_token()
    token_path = data_dir / "owner.token"
    assert token_path.read_text(encoding="utf-8").strip() == token
    assert token not in caplog.text
    import os
    if os.name != "nt":
        assert token_path.stat().st_mode & 0o777 == 0o600
        assert data_dir.stat().st_mode & 0o777 == 0o700


def test_dashboard_one_time_sign_in(owner):
    from teamsynq.server import create_app
    c = TestClient(create_app(host="192.0.2.10"))
    # The page and its files hold no data and load without a key; the data API does not.
    for path in ("/dashboard", "/dashboard/app.js", "/dashboard/app.css"):
        r = c.get(path)
        assert r.status_code == 200 and "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert c.get("/api/v1/activity").status_code == 401
    assert c.post("/api/v1/dashboard/code").status_code == 401
    code = c.post("/api/v1/dashboard/code", headers=owner).json()["code"]
    token = c.post("/api/v1/dashboard/login", json={"code": code}).json()["token"]
    assert c.get("/api/v1/activity", headers=auth(token)).status_code == 200
    # Codes work once; wrong codes never.
    assert c.post("/api/v1/dashboard/login", json={"code": code}).status_code == 401
    assert c.post("/api/v1/dashboard/login", json={"code": "guess"}).status_code == 401
    # Signing out ends the dashboard token, not the owner key.
    assert c.post("/api/v1/dashboard/logout", headers=auth(token)).status_code == 200
    assert c.get("/api/v1/activity", headers=auth(token)).status_code == 401
    assert c.get("/api/v1/activity", headers=owner).status_code == 200


def test_dashboard_code_expires(owner, monkeypatch):
    import teamsynq.auth as a
    code = a.new_login_code()
    monkeypatch.setattr(a.time, "time", lambda: 10**12)
    assert a.redeem_login_code(code) is None


def test_dashboard_token_cannot_upload_as_member(client, owner):
    code = client.post("/api/v1/dashboard/code", headers=owner).json()["code"]
    token = client.post("/api/v1/dashboard/login", json={"code": code}).json()["token"]
    assert _upload(client, token).status_code == 401


def test_member_last_seen_is_marked_utc(client, owner):
    mid, token = _member(client, owner)
    _upload(client, token)
    seen = next(m for m in client.get("/api/v1/members", headers=owner).json() if m["id"] == mid)["last_seen_at"]
    assert seen.endswith("+00:00")
