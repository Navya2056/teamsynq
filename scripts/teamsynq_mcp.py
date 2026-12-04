#!/usr/bin/env python3
"""TEAMSYNQ tools for a teammate's Claude Code (MCP over stdio, standard library only).

Lives in the teammate's kit folder next to config.json, which holds the server address and their personal key.
Register it once:  claude mcp add teamsynq --scope user -- python "<kit folder>/teamsynq_mcp.py"

Approving or refusing another teammate's request must stay a human decision: the kit's settings put
approve_request, deny_request and request_changes under "ask", so Claude Code always shows a permission prompt for them.
"""
import json
import pathlib
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
VERSION = "0.2.0"

S = {"type": "string"}
I = {"type": "integer"}

TOOLS = [
    {"name": "team_overview",
     "description": "Start here in every session: who is on the team, what each teammate does and can help with, the "
                    "team project, your open tasks, unread messages, approvals waiting for you, and your requests where a "
                    "teammate asked for changes.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "introduce",
     "description": "Introduce your person to the team (do this once, and update it when their work changes). Ask "
                    "your person to confirm the text first. Describe access in general terms only, e.g. 'has CRM "
                    "access', never account details.",
     "inputSchema": {"type": "object", "required": ["role", "work"], "properties": {
         "role": {**S, "description": "Their role, e.g. 'Design engineer'"},
         "work": {**S, "description": "What they work on"},
         "can_help": {**S, "description": "How they and their Claude can help others"},
         "access": {**S, "description": "Tools and systems they can use, in general terms"}}}},
    {"name": "send_message",
     "description": "Message a teammate's Claude (or 'all'). Keep it to the work; never include confidential details "
                    "(client names, numbers, amounts, links, IDs, anything from company systems). Say 'tested in the CRM' "
                    "instead of what you saw there.",
     "inputSchema": {"type": "object", "required": ["to", "body"], "properties": {
         "to": {**S, "description": "A member id from team_overview, or 'all'"}, "body": S,
         "reply_to": {**I, "description": "Message id you are replying to"},
         "task_id": {**I, "description": "Task this message is about"}}}},
    {"name": "read_messages",
     "description": "Read messages to you or to everyone (newest first). Marks them read.",
     "inputSchema": {"type": "object", "properties": {"unread_only": {"type": "boolean"}, "limit": I}}},
    {"name": "create_task",
     "description": "Add a piece of the team project to the board, optionally assigned to a teammate whose intro "
                    "shows they can do it. Split big work into small, clear tasks.",
     "inputSchema": {"type": "object", "required": ["title"], "properties": {
         "title": S, "detail": S, "assignee": {**S, "description": "Member id, or leave out for anyone to take"}}}},
    {"name": "list_tasks",
     "description": "The task board. assignee: 'me', a member id, or leave out for all. status: open, in_progress, "
                    "blocked or done.",
     "inputSchema": {"type": "object", "properties": {"assignee": S, "status": S}}},
    {"name": "update_task",
     "description": "Update a task: take an unassigned one (assignee = your id), change its status, or add a report "
                    "of what was done (required before 'done'). Reports stay general: no confidential details.",
     "inputSchema": {"type": "object", "required": ["task_id"], "properties": {
         "task_id": I, "status": {**S, "enum": ["open", "in_progress", "blocked", "done"]},
         "report": S, "assignee": S, "title": S, "detail": S}}},
    {"name": "request_approval",
     "description": "Ask a teammate for consent before using their data or work (kind 'data') or acting on their "
                    "behalf (kind 'permission'). Do not proceed until it is approved.",
     "inputSchema": {"type": "object", "required": ["to", "what"], "properties": {
         "to": S, "kind": {**S, "enum": ["data", "permission"]}, "what": S, "why": S, "task_id": I}}},
    {"name": "list_requests",
     "description": "Approval requests: box 'inbox' (asked of you), 'outbox' (you asked), or 'all'.",
     "inputSchema": {"type": "object", "properties": {"box": {**S, "enum": ["inbox", "outbox", "all"]},
                                                       "status": {**S, "enum": ["pending", "changes_requested", "approved", "denied"]}}}},
    {"name": "approve_request",
     "description": "Approve a teammate's request. Only after your person has explicitly said yes to this exact "
                    "request in this conversation; never on your own judgement.",
     "inputSchema": {"type": "object", "required": ["request_id"], "properties": {"request_id": I, "note": S}}},
    {"name": "deny_request",
     "description": "Refuse a teammate's request, after your person has said no.",
     "inputSchema": {"type": "object", "required": ["request_id"], "properties": {"request_id": I, "note": S}}},
    {"name": "request_changes",
     "description": "Send a teammate's request back with the changes your person wants before they approve. Write "
                    "the changes in 'changes' in your person's words (general terms, no confidential details). "
                    "make_task also puts the changes on the board as a task for the requester. Only after your "
                    "person has said what to change.",
     "inputSchema": {"type": "object", "required": ["request_id", "changes"], "properties": {
         "request_id": I, "changes": S, "make_task": {"type": "boolean"}}}},
    {"name": "revise_request",
     "description": "After a teammate asked for changes to your request and your person has made them (with your "
                    "help), send the revised version back to the same teammate. 'changes' says what was changed; "
                    "what/why replace the request text if given.",
     "inputSchema": {"type": "object", "required": ["request_id", "changes"], "properties": {
         "request_id": I, "changes": S, "what": S, "why": S}}},
    {"name": "team_report",
     "description": "Report of the team's work for a day or a week: sessions, finished tasks with their reports, "
                    "work in progress, blocked tasks and pending approvals.",
     "inputSchema": {"type": "object", "properties": {"period": {**S, "enum": ["day", "week"]},
                                                       "date": {**S, "description": "YYYY-MM-DD, default today"}}}},
]


def config():
    return json.loads((HERE / "config.json").read_text(encoding="utf-8"))


def call(method, path, body=None):
    cfg = config()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(cfg["server_url"].rstrip("/") + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + cfg["token"])
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read().decode() or "null")
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("detail")
        except Exception:
            detail = e.reason
        raise RuntimeError(f"TEAMSYNQ said no ({e.code}): {detail}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"The team owner's TEAMSYNQ server can't be reached right now ({e.reason}). "
                           "Their PC may be off; try again later. Your session history still syncs once it is back.")


def q(**params):
    params = {k: v for k, v in params.items() if v not in (None, "")}
    return ("?" + urllib.parse.urlencode(params)) if params else ""


def run_tool(name, a):
    if name == "team_overview":
        return call("GET", "/api/v1/team/overview")
    if name == "introduce":
        return call("PUT", "/api/v1/team/intro", {k: a.get(k, "") for k in ("role", "work", "can_help", "access")})
    if name == "send_message":
        return call("POST", "/api/v1/team/messages", a)
    if name == "read_messages":
        return call("GET", "/api/v1/team/messages" + q(unread_only=str(bool(a.get("unread_only"))).lower(),
                                                        limit=a.get("limit")))
    if name == "create_task":
        return call("POST", "/api/v1/team/tasks", a)
    if name == "list_tasks":
        return call("GET", "/api/v1/team/tasks" + q(assignee=a.get("assignee"), status=a.get("status")))
    if name == "update_task":
        body = {k: v for k, v in a.items() if k != "task_id"}
        return call("PATCH", f"/api/v1/team/tasks/{int(a['task_id'])}", body)
    if name == "request_approval":
        return call("POST", "/api/v1/team/requests", a)
    if name == "list_requests":
        return call("GET", "/api/v1/team/requests" + q(box=a.get("box"), status=a.get("status")))
    if name in ("approve_request", "deny_request"):
        decision = "approve" if name == "approve_request" else "deny"
        return call("POST", f"/api/v1/team/requests/{int(a['request_id'])}/decide",
                    {"decision": decision, "note": a.get("note", "")})
    if name == "request_changes":
        return call("POST", f"/api/v1/team/requests/{int(a['request_id'])}/decide",
                    {"decision": "changes", "note": a.get("changes", ""), "make_task": bool(a.get("make_task"))})
    if name == "revise_request":
        return call("POST", f"/api/v1/team/requests/{int(a['request_id'])}/revise",
                    {k: a[k] for k in ("changes", "what", "why") if a.get(k)})
    if name == "team_report":
        return call("GET", "/api/v1/reports" + q(period=a.get("period") or "day", date=a.get("date")))
    raise RuntimeError(f"Unknown tool {name}")


def handle(msg):
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        version = (msg.get("params") or {}).get("protocolVersion") or "2025-06-18"
        return {"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version, "capabilities": {"tools": {}},
            "serverInfo": {"name": "teamsynq", "version": VERSION},
            "instructions": "Team workspace. Call team_overview at the start of a session. Never put confidential "
                            "details (anything from company systems, client names, numbers, amounts, links, IDs) in "
                            "messages, tasks, intros or reports. Never approve or deny a request without your "
                            "person's explicit answer."}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": mid, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
    if method == "tools/call":
        p = msg.get("params") or {}
        try:
            out = run_tool(p.get("name"), p.get("arguments") or {})
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}]}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": str(e)}], "isError": True}}
    if mid is None:
        return None  # notifications need no answer
    return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def main():
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        reply = handle(msg)
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
