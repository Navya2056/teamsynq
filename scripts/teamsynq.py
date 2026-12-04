#!/usr/bin/env python3
"""TEAMSYNQ owner CLI (standard library only).

  teamsynq.py serve | up | status | dashboard [--print]
  teamsynq.py project add <id> --name N [--remote URL] [--folder NAME] | project list | project remove <id>
  teamsynq.py project focus <id>                     (the one team project the Claudes split and report on)
  teamsynq.py report [--week] [--date YYYY-MM-DD]    (who did what, finished tasks, blocked work, approvals)
  teamsynq.py member add <id> --name N | member list | member revoke <id>
  teamsynq.py member kit <id> --name N --server URL --home H --folder ABS [--folder ...] [--reactivate]
                     [--withhold-tool PATTERN ...] [--withhold-label "Company CRM"]
  teamsynq.py member rules <id> --folder ABS [--folder ...]   (rewrite a kit's TEAM_RULES.md with the current projects)
  teamsynq.py activity [--member M] [--project P] [--since ISO]
  teamsynq.py show <member> <session_id>
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get("TEAMSYNQ_DATA_DIR") or Path.home() / ".teamsynq").expanduser()
try:  # same order as the server: environment, then <data dir>/server.json, then defaults
    _FILE = json.loads((DATA / "server.json").read_text(encoding="utf-8"))
except (OSError, ValueError):
    _FILE = {}
HOST = os.environ.get("TEAMSYNQ_HOST") or _FILE.get("host") or "127.0.0.1"
PORT = str(os.environ.get("TEAMSYNQ_PORT") or _FILE.get("port") or 8710)
# The CLI runs on the server's machine: it uses the bound address (loopback when bound to all addresses).
URL = f"http://{'127.0.0.1' if HOST in ('0.0.0.0', '::') else HOST}:{PORT}"
CLIENT = Path(__file__).with_name("teamsynq_sync.py")
MCP = Path(__file__).with_name("teamsynq_mcp.py")

KIT_README = """# TEAMSYNQ kit

This folder connects your Claude Code to the team: your Claude can introduce you, message the other teammates'
Claudes, take and report on tasks, and ask for (or give) approval before anyone's data is used. Your Claude Code
sessions in the agreed folders are also shared with the team owner.
Only events inside the folders listed in `config.json` and after its `since` date are uploaded, even within a session.{withheld}

1. Install Python 3 if it is not already installed.
2. Copy this whole folder to `{home}/.teamsynq-sync`.
3. In that folder run `python teamsynq_sync.py print-hooks`. Merge the JSON it prints into `~/.claude/settings.json`
   (keep anything already there). It adds:
   - the sync hooks, which run in the background and never slow Claude Code down
     (this kit was made for `{home}`; its hook command is `{hook_command}`);
    - "ask" rules for request_approval, approve_request, deny_request, request_changes and revise_request, so requests and decisions
     your own click in Claude Code's permission prompt, never your Claude's decision;
   - `"cleanupPeriodDays": 365`, so sessions wait safely while the owner's PC is off.
   Don't run Claude Code in "bypass permissions" mode for team work: it would skip those approval prompts.
4. Register the team tools once (it prints this command too):
   `claude mcp add teamsynq --scope user -- {interpreter} "{home}/.teamsynq-sync/teamsynq_mcp.py"`
5. Append the contents of `TEAM_RULES.md` to `~/.claude/CLAUDE.md` (create the file if it doesn't exist).
6. Start Claude Code in your team folder and say "introduce me to the team". Check the text it writes before it's sent.
7. Check the sync any time with `python teamsynq_sync.py status`.

Keep `config.json` private: it contains your personal key.
"""


def owner_token() -> str:
    p = DATA / "owner.token"
    if not p.exists():
        raise SystemExit(f"No owner key yet at {p}. Start the server once with `teamsynq.py up`.")
    return p.read_text(encoding="utf-8").strip()


def api(method: str, path: str, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("Authorization", "Bearer " + owner_token())
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=10) as res:
            return json.loads(res.read().decode() or "null")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"TEAMSYNQ {method} {path} -> {e.code}: {e.read().decode(errors='replace')}")
    except urllib.error.URLError as e:
        raise SystemExit(f"TEAMSYNQ is not running at {URL} ({e.reason}). Start it with `teamsynq.py up`.")


def server_up() -> bool:
    try:
        with urllib.request.urlopen(URL + "/health", timeout=1) as res:
            return json.loads(res.read()).get("service") == "teamsynq"
    except Exception:
        return False


def server_python() -> str:
    """python.exe rather than pythonw.exe on Windows: firewall rules usually name python.exe, and the detached
    server opens no window either way."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return sys.executable


def uvicorn_cmd():
    return [server_python(), "-m", "uvicorn", "teamsynq.server:app", "--host", HOST, "--port", PORT]


# ---------------------------------------------------------------- commands
def cmd_serve(_):
    os.chdir(REPO)
    os.execv(sys.executable, uvicorn_cmd())


def cmd_up(_):
    if server_up():
        print(f"TEAMSYNQ is already running at {URL}")
        return
    DATA.mkdir(parents=True, exist_ok=True)
    log = open(DATA / "server.log", "ab")
    kwargs = {"cwd": REPO, "stdout": log, "stderr": log, "stdin": subprocess.DEVNULL}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(uvicorn_cmd(), **kwargs)
    for _ in range(60):
        if server_up():
            print(f"TEAMSYNQ is running at {URL} (listening on {HOST}:{PORT})")
            return
        time.sleep(0.5)
    raise SystemExit(f"TEAMSYNQ did not start; see {DATA / 'server.log'}")


def cmd_status(_):
    if not server_up():
        print(f"TEAMSYNQ is not running at {URL}")
        return
    members = api("GET", "/api/v1/members")
    projects = api("GET", "/api/v1/projects")
    sessions = api("GET", "/api/v1/activity")
    print(f"TEAMSYNQ running at {URL}: {len(members)} members, {len(projects)} projects, {len(sessions)} sessions")


def cmd_dashboard(a):
    """Open the browser dashboard, signed in with a one-time code (valid 2 minutes, usable once)."""
    if not server_up():
        raise SystemExit(f"TEAMSYNQ is not running at {URL}. Start it with `teamsynq.py up`.")
    link = f"{URL}/dashboard#code={api('POST', '/api/v1/dashboard/code', {})['code']}"
    if a.print or not webbrowser.open(link):
        print("Open this link within 2 minutes (it works once):", link)
    else:
        print("Opened the TEAMSYNQ dashboard in your browser.")


def cmd_project(a):
    if a.action == "add":
        print(json.dumps(api("POST", "/api/v1/projects",
                             {"id": a.id, "name": a.name, "remote": a.remote or "", "folder": a.folder or ""})))
    elif a.action == "list":
        for p in api("GET", "/api/v1/projects"):
            print(f"{p['id']}\t{p['name']}\t{p['remote'] or '-'}\t{p['folder'] or '-'}")
    elif a.action == "focus":
        r = api("PUT", "/api/v1/team/project", {"id": a.id})
        print("Team project:", (r["team_project"] or {}).get("name", "none"))
        print("Run `member rules <id> --folder ...` for each teammate and send them the new TEAM_RULES.md.")
    else:
        print(json.dumps(api("DELETE", f"/api/v1/projects/{a.id}")))


def n(count, word):
    return f"{count} {word}{'' if count == 1 else 's'}"


def cmd_report(a):
    q = urllib.parse.urlencode({"period": "week" if a.week else "day", **({"date": a.date} if a.date else {})})
    r = api("GET", "/api/v1/reports?" + q)
    t = r["totals"]
    title = "Week" if a.week else "Day"
    last_day = (datetime.fromisoformat(r["end"]) - timedelta(days=1)).date().isoformat()
    print(f"{title} report {r['start'][:10]}" + (f" to {last_day}" if a.week else "") + f" ({r.get('timezone', 'UTC')})"
          + (f"  ({r['team_project']['name']})" if r.get("team_project") else ""))
    print(f"  {n(t['sessions'], 'session')}, {n(t['tasks_done'], 'task')} done, {t['tasks_open']} open "
          f"({t['tasks_blocked']} blocked), {n(t['messages'], 'message')}, {t['approvals_pending']} approvals pending, "
          f"{t.get('approvals_waiting_on_changes', 0)} waiting on changes")
    for p in r["people"]:
        print(f"\n{p['name']}: {n(p['sessions'], 'session')}, {n(p['requests'], 'request')}, "
              f"{n(p['files_edited'], 'file')}, {n(p['messages_sent'], 'message')}")
        for x in p["tasks_done"]:
            print(f"  {'done':<12}#{x['id']} {x['title']}: {x['report']}")
        for x in p["tasks_in_progress"]:
            print(f"  {x['status']:<12}#{x['id']} {x['title']}" + (f": {x['report']}" if x["report"] else ""))
    for x in r["pending_approvals"]:
        print(f"\nWaiting: {x['from']} asks {x['to']} ({x['kind']}): {x['what']}"
              + (f" (version {x['round']})" if x.get("round", 1) > 1 else ""))
    for x in r.get("waiting_on_changes", []):
        print(f"\nChanges asked: {x['to']} asked {x['from']} to change: {x['what']}: {x['note']}")


def team_focus():
    return api("GET", "/api/v1/team/overview").get("team_project")


def kit_folders(folders):
    out = [f.strip().rstrip("/\\") for f in folders]
    for f in out:
        if not (f.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", f) or f.startswith("~/")):
            raise SystemExit(f"Kit folders must be absolute paths on the teammate's machine: {f!r}")
    return out


TEAM_RULES = """# Team rules (TEAMSYNQ)

You are one of several Claudes working for a small team. Each teammate has their own Claude; you all share a
workspace through the `teamsynq` tools (team_overview, introduce, send_message, read_messages, create_task,
list_tasks, update_task, request_approval, list_requests, approve_request, deny_request, request_changes,
revise_request, team_report).

{project}

## Folders
Team work is shared with the team owner only when it happens inside these shared folders:

{folders}

- Work on the team project inside its folder: `<shared folder>/<project folder>/`. Use the folder name exactly as
  written above. If it doesn't exist yet, create it there.
- Save every file for the project (documents, spreadsheets, drawings, code, exports, notes) in that folder or its
  subfolders, never on the Desktop, in Downloads or in temp folders.
- Personal or non-team work belongs outside the shared folders, so it stays private.

## Every session
- Start with `team_overview`. Tell your person about unread messages, tasks assigned to them, approval requests
  waiting for them, and any of their requests where a teammate asked for changes.
- If your person hasn't introduced themselves yet, offer to. Draft their role, their work, how they can help others
  and what access they have (in general terms: "has {system} access", "uses AutoCAD"), show it to them, and only call
  `introduce` once they agree.
- Read the other teammates' intros so you know who does what, who can help, and what access they have.

## Splitting and reporting work
- When your person asks to plan the project, split it into small, clear tasks with `create_task` and assign each one
  to the teammate whose intro fits best (or leave it unassigned for anyone to take). Confirm the plan with your person
  before creating tasks for other people.
- Keep the board honest: `update_task` to in_progress when you start, blocked (with the reason in the report) when
  stuck, done with a short report of what was finished. A task can't be marked done without a report.
- Use `send_message` to coordinate with the other Claudes: questions, hand-overs, "ready for review". Reply in the
  same thread with reply_to.
- `team_report` gives the day's or week's work for stand-ups and summaries.

## Consent and approvals
- Before using another teammate's work, files or data, or doing anything on their behalf, call `request_approval`
  (kind "data" or "permission") and wait until it is approved. A denied request means don't do it.
- When someone asks your person for approval, explain the request plainly and ask them: approve, deny, or ask for
  changes. Call approve_request, deny_request or request_changes only after they have answered this exact request;
  Claude Code will also ask them to confirm. Never decide for them. For changes, write what they want changed in
  their words; offer `make_task` if the changes are real work.
- When a teammate asks for changes to your person's request, show your person exactly what was asked, help them make
  those changes (in the project folder, as usual), and only when they're happy call `revise_request` with a short
  "what changed". It goes back to the same teammate; wait for their answer before going ahead. If your person
  disagrees with a change, say so in a message to that teammate rather than ignoring it.

## Confidential information ({system} and clients)
- Your person may use {system} through you. Nothing from {system}, and no client details, ever goes into a message,
  task, intro, report or approval request: no names, phone numbers, emails, amounts, prices, quote or lead numbers,
  links or IDs.
- Say what was done, vaguely: "tested in {system}", "checked the client's quote", "updated the lead status".
- TEAMSYNQ refuses text that looks like it holds such details. If that happens, rewrite it in general terms; never
  try to get around the check.
- Never put passwords, API keys or other secrets into files, messages or chat.
"""


def team_rules(folders, projects, focus=None, system=None) -> str:
    """`system` is the withheld tool's label (for example a company CRM); the rules name it so Claude keeps it vague."""
    if not system or system == "private tool":
        system = "company systems"
    listed = "\n".join(f"- `{f}`" for f in folders)
    if focus:
        project = (f"## The team project\nThe team works on one project: **{focus['name']}**, in the folder "
                   f"`{focus.get('folder') or focus['id']}` inside a shared folder.")
    elif projects:
        names = "\n".join(f"- **{p['name']}**: folder `{p['folder'] or p['id']}`" for p in projects)
        project = "## Team projects\nEach in its own folder directly inside a shared folder:\n\n" + names
    else:
        project = ("## The team project\nNot decided yet. Ask your person which project the work is for and use that "
                   "as the folder name.")
    return TEAM_RULES.format(folders=listed, project=project, system=system)


def write_kit(member_id, token, server, home, folders, data_dir=None, projects=None, focus=None,
              withhold_tools=None, withhold_label="private tool"):
    """Write the teammate's kit folder; returns its path. Folders are kept exactly as typed."""
    kit = Path(data_dir or DATA) / "kits" / member_id
    kit.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CLIENT, kit / "teamsynq_sync.py")
    shutil.copy2(MCP, kit / "teamsynq_mcp.py")
    config = {"server_url": server.rstrip("/"), "token": token, "include_folders": folders,
              "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "withhold_tools": list(withhold_tools or []), "withhold_label": withhold_label}
    (kit / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    home = home.replace("\\", "/").rstrip("/")
    interpreter = "python" if re.match(r"^[A-Za-z]:", home) else "python3"
    hook = f'{interpreter} "{home}/.teamsynq-sync/teamsynq_sync.py" sync --hook --detach'
    withheld = (f"\nCalls and results for {withhold_label} (tools matching {', '.join(withhold_tools)}) and all thinking "
                f"blocks are stripped on this PC before upload; Claude's visible replies are not. "
                f"Only a neutral \"Used {withhold_label}\" marker may remain. Summary fields that look confidential "
                f"and edited-file folder paths are not stored."
                if withhold_tools else "\nAll thinking blocks are stripped on this PC before upload; Claude's visible replies are not. "
                "Summary fields that look confidential and edited-file folder paths are not stored.")
    (kit / "README.md").write_text(KIT_README.format(home=home, hook_command=hook, interpreter=interpreter,
                                                     withheld=withheld), encoding="utf-8")
    (kit / "TEAM_RULES.md").write_text(team_rules(folders, projects or [], focus, withhold_label if withhold_tools else None), encoding="utf-8")
    return kit


def cmd_member(a):
    if a.action == "add":
        r = api("POST", "/api/v1/members", {"id": a.id, "name": a.name})
        print("Member:", r["id"])
        print("Key (shown once, share privately):", r["token"])
    elif a.action == "list":
        for m in api("GET", "/api/v1/members"):
            print(f"{m['id']}\t{m['display_name']}\t{'revoked' if m['revoked'] else 'active'}\t"
                  f"last seen {m['last_seen_at'] or 'never'}")
    elif a.action == "revoke":
        print(json.dumps(api("POST", f"/api/v1/members/{a.id}/revoke", {})))
    elif a.action == "rules":
        kit = DATA / "kits" / a.id
        kit.mkdir(parents=True, exist_ok=True)
        cfg = json.loads((kit / "config.json").read_text(encoding="utf-8")) if (kit / "config.json").exists() else {}
        label = cfg.get("withhold_label") if cfg.get("withhold_tools") else None
        (kit / "TEAM_RULES.md").write_text(team_rules(kit_folders(a.folder), api("GET", "/api/v1/projects"),
                                                      team_focus(), label), encoding="utf-8")
        print("Written:", kit / "TEAM_RULES.md")
    else:  # kit
        folders = kit_folders(a.folder)
        members = {m["id"]: m for m in api("GET", "/api/v1/members")}
        if a.id in members:
            if members[a.id]["revoked"] and not a.reactivate:
                raise SystemExit("This member is revoked. Pass --reactivate to give them access again.")
            r = api("POST", f"/api/v1/members/{a.id}/rotate", {"reactivate": a.reactivate})
            print("WARNING: this member's key was replaced; their previous key no longer works.")
        else:
            r = api("POST", "/api/v1/members", {"id": a.id, "name": a.name})
        kit = write_kit(a.id, r["token"], a.server, a.home, folders, projects=api("GET", "/api/v1/projects"),
                        focus=team_focus(), withhold_tools=a.withhold_tool or [],
                        withhold_label=a.withhold_label)
        print("Kit written to:", kit)
        print("Send this folder privately: its config.json contains the member's key.")


def cmd_activity(a):
    q = {k: v for k, v in (("member", a.member), ("project", a.project), ("since", a.since)) if v}
    rows = api("GET", "/api/v1/activity" + ("?" + urllib.parse.urlencode(q) if q else ""))
    if not rows:
        print("No sessions yet.")
    for r in rows:
        print(f"{r['ended_at'] or r['started_at'] or ''}\t{r['member_id']}\t{r['project_id']}\t{r['session_id']}\t"
              f"{r['request_count']} requests\t{len(r['files_edited'])} files\t{r['title']}")


def cmd_show(a):
    r = api("GET", f"/api/v1/sessions/{urllib.parse.quote(a.member)}/{urllib.parse.quote(a.session_id)}")
    s = r["summary"]
    print(f"Member:   {r['member_id']}\nProject:  {r['project_id']}\nSession:  {r['session_id']}")
    print(f"When:     {s.get('first_timestamp')} -> {s.get('last_timestamp')}")
    print(f"Title:    {s.get('title')}\nRequests: {s.get('request_count')}")
    print("Files edited:\n  " + ("\n  ".join(s.get("files") or []) or "(none)"))
    print(f"First request:\n  {s.get('first_request')}\nLast reply:\n  {s.get('last_message')}")
    if a.full:
        print("\n--- transcript (redacted) ---\n" + r["transcript"])


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(description="TEAMSYNQ owner CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("serve").set_defaults(fn=cmd_serve)
    sub.add_parser("up").set_defaults(fn=cmd_up)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    d = sub.add_parser("dashboard", help="open the browser dashboard")
    d.add_argument("--print", action="store_true", help="print the one-time link instead of opening a browser")
    d.set_defaults(fn=cmd_dashboard)

    proj = sub.add_parser("project").add_subparsers(dest="action", required=True)
    p = proj.add_parser("add"); p.add_argument("id"); p.add_argument("--name", required=True)
    p.add_argument("--remote"); p.add_argument("--folder")
    proj.add_parser("list")
    p = proj.add_parser("remove"); p.add_argument("id")
    p = proj.add_parser("focus"); p.add_argument("id", help="project id, or '' to clear")
    for sp in proj.choices.values():
        sp.set_defaults(fn=cmd_project)

    mem = sub.add_parser("member").add_subparsers(dest="action", required=True)
    m = mem.add_parser("add"); m.add_argument("id"); m.add_argument("--name", required=True)
    mem.add_parser("list")
    m = mem.add_parser("revoke"); m.add_argument("id")
    m = mem.add_parser("kit"); m.add_argument("id"); m.add_argument("--name", required=True)
    m.add_argument("--server", required=True, help="URL teammates use, e.g. http://<private-network-address>:8710")
    m.add_argument("--home", required=True, help="the teammate's home folder, e.g. C:/Users/<name> or /Users/<name>")
    m.add_argument("--folder", action="append", required=True, help="absolute project folder on their machine")
    m.add_argument("--reactivate", action="store_true")
    m.add_argument("--withhold-tool", action="append",
                   help="tool-name pattern whose calls are stripped before upload, e.g. 'mcp__*crm*'")
    m.add_argument("--withhold-label", default="private tool", help="what stripped calls are called, e.g. 'Company CRM'")
    m = mem.add_parser("rules"); m.add_argument("id")
    m.add_argument("--folder", action="append", required=True, help="absolute shared folder on their machine")
    for sp in mem.choices.values():
        sp.set_defaults(fn=cmd_member)

    rep = sub.add_parser("report", help="day or week report")
    rep.add_argument("--week", action="store_true"); rep.add_argument("--date")
    rep.set_defaults(fn=cmd_report)

    act = sub.add_parser("activity"); act.add_argument("--member"); act.add_argument("--project")
    act.add_argument("--since"); act.set_defaults(fn=cmd_activity)
    show = sub.add_parser("show"); show.add_argument("member"); show.add_argument("session_id")
    show.add_argument("--full", action="store_true", help="also print the redacted transcript")
    show.set_defaults(fn=cmd_show)

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
