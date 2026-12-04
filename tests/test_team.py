"""Team workspace: intros, messages, tasks, approvals, reports, the confidential guard, Acme CRM stripping, MCP tools."""
import importlib.util
import json
import sys
import uuid
from pathlib import Path

import pytest

from conftest import auth

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name + "_t", SCRIPTS / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def team(client, owner):
    """Three fresh teammates: (id, auth headers)."""
    out = []
    for name in ("Alex", "Sam", "Jo"):
        mid = name.lower() + "-" + uuid.uuid4().hex[:6]
        token = client.post("/api/v1/members", headers=owner, json={"id": mid, "name": name}).json()["token"]
        out.append((mid, auth(token)))
    return out


def test_intro_and_overview(client, owner, team):
    (a, ah), (b, bh), _ = team
    assert client.put("/api/v1/team/intro", headers=ah, json={
        "role": "Design engineer", "work": "Circuit maps and BOQs", "can_help": "Drawings",
        "access": "Has Acme CRM access and AutoCAD"}).status_code == 200
    ov = client.get("/api/v1/team/overview", headers=bh).json()
    alex = next(m for m in ov["team"] if m["id"] == a)
    assert alex["introduced"] and alex["access"].startswith("Has Acme CRM")
    assert ov["introduced"] is False and ov["you"]["id"] == b
    # Owner reads, never posts.
    assert client.put("/api/v1/team/intro", headers=owner, json={"role": "x", "work": "y"}).status_code == 403


def test_confidential_details_are_refused(client, team):
    (a, ah), (b, _), _ = team
    for body in ("Client is on +91 98765 43210", "Quote total Rs 4,50,000", "see https://acme.example/q/7",
                 "Lead 1234567 is ready", "Quote QT-2024-0012 approved", "mail them at x@y.com"):
        r = client.post("/api/v1/team/messages", headers=ah, json={"to": b, "body": body})
        assert r.status_code == 422 and "general terms" in r.json()["detail"], body
    assert client.post("/api/v1/team/messages", headers=ah,
                       json={"to": b, "body": "Tested the quote flow in Acme CRM, all good"}).status_code == 200
    assert client.put("/api/v1/team/intro", headers=ah, json={
        "role": "Sales", "work": "Leads", "access": "Acme CRM login a@acme.example"}).status_code == 422


def test_confidential_guard_pan_amount_words_and_obfuscated_email(client, team):
    from teamsynq.confidential import problems
    refused = ("PAN ABCDE1234F", "five lakh rupees", "twenty thousand",
               "name at example dot com", "name [at] example [dot] com",
               "name (at) example (dot) com")
    for text in refused:
        assert problems(text), text
    allowed = ("tested in the CRM", "meet at 5", "Room B-12", "RJ-45",
               "at the site", "two rooms", "three tasks done")
    for text in allowed:
        assert problems(text) == [], text


def test_obfuscated_email_separator_spacing():
    from teamsynq.confidential import problems

    allowed = ("Tested at home. Then sent the plan", "Met at site. Next step is wiring",
               "Checked at Villa. Done", "Looked at it. OK")
    refused = ("name at example dot com", "name (at) example (dot) com",
               "name [at] example [dot] in", "name at example.com", "name AT example DOT co")
    for text in allowed:
        assert "an obfuscated email address" not in problems(text), text
    for text in refused:
        assert "an obfuscated email address" in problems(text), text


def test_messages_are_private_to_sender_and_recipient(client, owner, team):
    (a, ah), (b, bh), (c, ch) = team
    client.post("/api/v1/team/messages", headers=ah, json={"to": b, "body": "Can you review the plan?"})
    client.post("/api/v1/team/messages", headers=ah, json={"to": "all", "body": "Morning all"})
    assert client.post("/api/v1/team/messages", headers=ah, json={"to": "nobody", "body": "hi"}).status_code == 404
    unread = client.get("/api/v1/team/messages?unread_only=true", headers=bh).json()
    assert {m["body"] for m in unread} >= {"Can you review the plan?", "Morning all"}
    assert client.get("/api/v1/team/messages?unread_only=true", headers=bh).json() == []  # marked read
    seen_by_c = {m["body"] for m in client.get("/api/v1/team/messages", headers=ch).json()}
    assert "Morning all" in seen_by_c and "Can you review the plan?" not in seen_by_c
    assert any(m["body"] == "Can you review the plan?" for m in client.get("/api/v1/team/messages", headers=owner).json())


def test_task_board_rules(client, team):
    (a, ah), (b, bh), (c, ch) = team
    t = client.post("/api/v1/team/tasks", headers=ah, json={"title": "Draw the floor plan", "assignee": b}).json()
    free = client.post("/api/v1/team/tasks", headers=ah, json={"title": "Write the summary"}).json()
    # Only the assignee updates status; done needs a report.
    assert client.patch(f"/api/v1/team/tasks/{t['id']}", headers=ch, json={"status": "in_progress"}).status_code == 403
    assert client.patch(f"/api/v1/team/tasks/{t['id']}", headers=bh, json={"status": "done"}).status_code == 422
    done = client.patch(f"/api/v1/team/tasks/{t['id']}", headers=bh,
                        json={"status": "done", "report": "Plan drawn, tested in Acme CRM"}).json()
    assert done["status"] == "done" and done["done_at"]
    # Anyone can take an unassigned task; only the creator reassigns.
    assert client.patch(f"/api/v1/team/tasks/{free['id']}", headers=ch, json={"assignee": c}).json()["assignee"] == c
    assert client.patch(f"/api/v1/team/tasks/{free['id']}", headers=bh, json={"assignee": b}).status_code == 403
    assert client.patch(f"/api/v1/team/tasks/{free['id']}", headers=ah, json={"assignee": b}).json()["assignee"] == b
    mine = client.get("/api/v1/team/tasks?assignee=me", headers=bh).json()
    assert {x["id"] for x in mine} >= {t["id"], free["id"]}


def test_approvals_only_the_asked_teammate_decides(client, owner, team):
    (a, ah), (b, bh), (c, ch) = team
    r = client.post("/api/v1/team/requests", headers=ah, json={
        "to": b, "kind": "data", "what": "Use your floor plan drawing", "why": "To price the wiring"}).json()
    assert r["status"] == "pending"
    for h in (ah, ch):
        assert client.post(f"/api/v1/team/requests/{r['id']}/decide", headers=h,
                           json={"decision": "approve"}).status_code == 403
    assert client.post(f"/api/v1/team/requests/{r['id']}/decide", headers=owner,
                       json={"decision": "approve"}).status_code == 403
    assert client.get("/api/v1/team/overview", headers=bh).json()["approvals_waiting_for_me"][0]["id"] == r["id"]
    ok = client.post(f"/api/v1/team/requests/{r['id']}/decide", headers=bh, json={"decision": "approve", "note": "Go ahead"})
    assert ok.json()["status"] == "approved"
    assert client.post(f"/api/v1/team/requests/{r['id']}/decide", headers=bh,
                       json={"decision": "deny"}).status_code == 409
    after = client.get(f"/api/v1/team/requests?box=outbox", headers=ah).json()
    decided = next(item for item in after if item["id"] == r["id"])
    assert [entry["action"] for entry in decided["history"]] == ["asked", "approved"]
    assert client.post("/api/v1/team/requests", headers=ah, json={"to": a, "what": "self"}).status_code == 404
    assert client.post("/api/v1/team/requests", headers=ah, json={"to": b, "kind": "money", "what": "x"}).status_code == 422
    assert all(x["from"] == a or x["to"] == a for x in client.get("/api/v1/team/requests", headers=ah).json())
    assert client.get("/api/v1/team/requests?box=outbox", headers=ch).json() == []


def test_changes_requested_then_revised_then_approved(client, owner, team):
    (a, ah), (b, bh), (c, ch) = team
    r = client.post("/api/v1/team/requests", headers=ah, json={
        "to": b, "kind": "data", "what": "Share my room list for your wiring plan", "why": "So the plan matches"}).json()
    url = f"/api/v1/team/requests/{r['id']}"
    # Changes need a note, and only the asked teammate can ask for them.
    assert client.post(url + "/decide", headers=bh, json={"decision": "changes"}).status_code == 422
    assert client.post(url + "/decide", headers=ch, json={"decision": "changes", "note": "x"}).status_code == 403
    # The change note goes through the confidential guard too.
    assert client.post(url + "/decide", headers=bh, json={
        "decision": "changes", "note": "Use quote QT-2024-0012 prices"}).status_code == 422
    ch_r = client.post(url + "/decide", headers=bh, json={
        "decision": "changes", "note": "Add the kitchen and mark the balcony as outdoor", "make_task": True}).json()
    assert ch_r["status"] == "changes_requested" and ch_r["changes_task_id"]
    task = next(t for t in client.get("/api/v1/team/tasks", headers=ah).json() if t["id"] == ch_r["changes_task_id"])
    assert task["assignee"] == a and task["created_by"] == b and "kitchen" in task["detail"]
    # Requester's Claude sees it at the start of a session; the approver can't decide again meanwhile.
    ov = client.get("/api/v1/team/overview", headers=ah).json()
    assert [x["id"] for x in ov["changes_requested_of_me"]] == [r["id"]]
    assert all(x["id"] != r["id"] for x in ov["my_requests_decided_recently"])
    assert client.post(url + "/decide", headers=bh, json={"decision": "approve"}).status_code == 409
    rep = client.get("/api/v1/reports?period=day", headers=owner).json()
    assert any(x["id"] == r["id"] for x in rep["waiting_on_changes"]) and rep["totals"]["approvals_waiting_on_changes"] >= 1
    # Only the requester revises, and only when changes were asked for.
    assert client.post(url + "/revise", headers=bh, json={"changes": "x"}).status_code == 403
    assert client.post(url + "/revise", headers=ah, json={}).status_code == 422
    rev = client.post(url + "/revise", headers=ah, json={
        "changes": "Kitchen added, balcony marked outdoor", "what": "Share my updated room list"}).json()
    assert rev["status"] == "pending" and rev["round"] == 2 and rev["what"] == "Share my updated room list"
    assert rev["note"] == ""
    assert client.post(url + "/revise", headers=ah, json={"changes": "again"}).status_code == 409
    assert client.get("/api/v1/team/overview", headers=bh).json()["approvals_waiting_for_me"][0]["round"] == 2
    done = client.post(url + "/decide", headers=bh, json={"decision": "approve", "note": "Looks right"}).json()
    assert done["status"] == "approved"
    assert [h["action"] for h in done["history"]] == ["asked", "changes_requested", "revised", "approved"]
    assert [h["by"] for h in done["history"]] == [a, b, a, b]
    assert client.post(url + "/revise", headers=ah, json={"changes": "late"}).status_code == 409


def test_old_database_gets_new_request_columns(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    import teamsynq.db as db
    eng = create_engine("sqlite:///" + str(tmp_path / "old.db"))
    with eng.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE share_requests (id INTEGER PRIMARY KEY, requester TEXT, approver TEXT, "
                             "kind TEXT, what TEXT, why TEXT, task_id INTEGER, status TEXT, note TEXT, "
                             "created_at DATETIME, decided_at DATETIME)")
        conn.exec_driver_sql("INSERT INTO share_requests (requester, approver, what, status) VALUES ('a','b','x','pending')")
    monkeypatch.setattr(db, "engine", eng)
    db.migrate()
    db.migrate()  # running twice is harmless
    with eng.begin() as conn:
        cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(share_requests)")}
        row = conn.exec_driver_sql("SELECT round, history FROM share_requests").one()
    assert {"round", "history"} <= cols and tuple(row) == (1, "[]")


def test_day_and_week_reports(client, owner, team):
    (a, ah), (b, bh), _ = team
    t = client.post("/api/v1/team/tasks", headers=ah, json={"title": "Report task", "assignee": a}).json()
    client.patch(f"/api/v1/team/tasks/{t['id']}", headers=ah, json={"status": "done", "report": "Finished the draft"})
    blocked = client.post("/api/v1/team/tasks", headers=bh, json={"title": "Stuck task", "assignee": b}).json()
    client.patch(f"/api/v1/team/tasks/{blocked['id']}", headers=bh, json={"status": "blocked", "report": "Waiting on access"})
    for period in ("day", "week"):
        r = client.get(f"/api/v1/reports?period={period}", headers=owner).json()
        alex = next(p for p in r["people"] if p["member_id"] == a)
        assert any(x["report"] == "Finished the draft" for x in alex["tasks_done"])
        assert any(x["id"] == blocked["id"] for x in r["blocked"])
    assert client.get("/api/v1/reports?period=day", headers=ah).status_code == 200  # Claudes can read reports
    assert client.get("/api/v1/reports?period=month", headers=owner).status_code == 422
    old = client.get("/api/v1/reports?period=day&date=2020-01-01", headers=owner).json()
    assert old["totals"]["tasks_done"] == 0


def test_team_project_set_by_owner_only(client, owner, team):
    (a, ah), _, _ = team
    pid = "p-" + uuid.uuid4().hex[:6]
    client.post("/api/v1/projects", headers=owner, json={"id": pid, "name": "Smart Home", "folder": "Smart Home"})
    assert client.put("/api/v1/team/project", headers=ah, json={"id": pid}).status_code == 403
    assert client.put("/api/v1/team/project", headers=owner, json={"id": "missing"}).status_code == 404
    assert client.put("/api/v1/team/project", headers=owner, json={"id": pid}).json()["team_project"]["name"] == "Smart Home"
    assert client.get("/api/v1/team/overview", headers=ah).json()["team_project"]["id"] == pid
    client.put("/api/v1/team/project", headers=owner, json={"id": ""})


def test_acme_os_calls_are_stripped_before_upload():
    m = _load("teamsynq_sync")
    events = [
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Checking the quote."},
            {"type": "tool_use", "id": "t1", "name": "mcp__abc__quotes_get", "input": {"quote_id": "QT-2024-0012"}},
            {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "plan.md"}}]}},
        {"type": "user", "toolUseResult": {"client": "Secret Client"}, "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "Client: Secret Client, total Rs 9,99,000"}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "t2", "content": "# Plan"}]}},
    ]
    text = "\n".join(json.dumps(e) for e in events) + "\n"
    out = m.withhold(text, ["mcp__*__quotes_*", "*acme*"], "Acme CRM")
    assert "Secret Client" not in out and "QT-2024-0012" not in out and "9,99,000" not in out
    assert "Used Acme CRM" in out and "Acme CRM data withheld" in out
    assert "plan.md" in out and "# Plan" in out and "Checking the quote." in out
    assert m.withhold(text, [], "Acme CRM") == text


def test_kit_has_tools_rules_and_withhold_settings(tmp_path):
    cli = _load("teamsynq")
    kit = cli.write_kit("alex", "tok", "http://server:8710", "C:/Users/alex", ["C:/Users/alex/Team"],
                        data_dir=tmp_path, focus={"id": "home", "name": "Smart Home", "folder": "Smart Home"},
                        withhold_tools=["mcp__*acme*"], withhold_label="Acme CRM")
    assert (kit / "teamsynq_mcp.py").exists()
    cfg = json.loads((kit / "config.json").read_text(encoding="utf-8"))
    assert cfg["withhold_tools"] == ["mcp__*acme*"] and cfg["withhold_label"] == "Acme CRM"
    rules = (kit / "TEAM_RULES.md").read_text(encoding="utf-8")
    assert "**Smart Home**" in rules and "request_approval" in rules and "tested in Acme CRM" in rules
    readme = (kit / "README.md").read_text(encoding="utf-8")
    assert "claude mcp add teamsynq" in readme and "Used Acme CRM" in readme


def test_print_hooks_asks_before_approvals(capsys):
    m = _load("teamsynq_sync")
    m.print_hooks()
    out = capsys.readouterr()
    settings = json.loads(out.out)
    assert settings["permissions"]["ask"] == ["mcp__teamsynq__approve_request", "mcp__teamsynq__deny_request",
                                              "mcp__teamsynq__request_changes", "mcp__teamsynq__revise_request",
                                              "mcp__teamsynq__request_approval"]
    assert settings["cleanupPeriodDays"] == 365 and "claude mcp add teamsynq" in out.err


def test_mcp_server_protocol(monkeypatch):
    m = _load("teamsynq_mcp")
    init = m.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["serverInfo"]["name"] == "teamsynq" and init["result"]["protocolVersion"] == "2025-06-18"
    assert m.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    names = {t["name"] for t in m.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
    assert {"team_overview", "introduce", "send_message", "create_task", "update_task", "request_approval",
            "approve_request", "deny_request", "request_changes", "revise_request", "team_report"} <= names
    calls = []
    monkeypatch.setattr(m, "call", lambda method, path, body=None: calls.append((method, path, body)) or {"ok": True})
    r = m.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                  "params": {"name": "approve_request", "arguments": {"request_id": 7, "note": "yes"}}})
    assert json.loads(r["result"]["content"][0]["text"]) == {"ok": True}
    assert calls[-1] == ("POST", "/api/v1/team/requests/7/decide", {"decision": "approve", "note": "yes"})
    m.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "request_changes", "arguments": {
        "request_id": 7, "changes": "Add the kitchen", "make_task": True}}})
    assert calls[-1] == ("POST", "/api/v1/team/requests/7/decide",
                         {"decision": "changes", "note": "Add the kitchen", "make_task": True})
    m.handle({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "revise_request", "arguments": {
        "request_id": 7, "changes": "Kitchen added"}}})
    assert calls[-1] == ("POST", "/api/v1/team/requests/7/revise", {"changes": "Kitchen added"})
    m.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
              "params": {"name": "team_report", "arguments": {"period": "week"}}})
    assert calls[-1][1] == "/api/v1/reports?period=week"

    def refuse(*_a, **_k):
        raise RuntimeError("TEAMSYNQ said no (422): looks confidential")
    monkeypatch.setattr(m, "call", refuse)
    err = m.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                    "params": {"name": "send_message", "arguments": {"to": "all", "body": "x"}}})
    assert err["result"]["isError"] and "confidential" in err["result"]["content"][0]["text"]
