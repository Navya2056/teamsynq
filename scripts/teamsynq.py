#!/usr/bin/env python3
"""TEAMSYNQ owner CLI (standard library only).

  teamsynq.py serve | up | status | dashboard [--print]
  teamsynq.py project add <id> --name N [--remote URL] [--folder NAME] | project list | project remove <id>
  teamsynq.py member add <id> --name N | member list | member revoke <id>
  teamsynq.py member kit <id> --name N --server URL --home H --folder ABS [--folder ...] [--reactivate]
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

KIT_README = """# TEAMSYNQ sync kit

This folder lets your Claude Code sessions in the agreed project folders be shared with the team owner.
Only sessions inside the folders listed in `config.json` and started after its `since` date are ever read or uploaded.

1. Install Python 3 if it is not already installed.
2. Copy this whole folder to `{home}/.teamsynq-sync`.
3. In that folder run `python teamsynq_sync.py print-hooks` and merge the JSON it prints into `~/.claude/settings.json`.
   The hooks run in the background (`--detach`) so they never slow Claude Code down.
   For reference, this kit was made for `{home}`; its hook command is `{hook_command}`.
4. Set `"cleanupPeriodDays": 365` in `~/.claude/settings.json` so sessions wait safely while the owner's machine is off.
5. Add the team rules for Claude: append the contents of `TEAM_RULES.md` to `~/.claude/CLAUDE.md` (create the file if
   it doesn't exist). Claude Code then keeps every team project's work and files inside its shared project folder.
6. Check it any time with `python teamsynq_sync.py status`.

Keep `config.json` private: it contains your personal key. Sessions the server rejects (for example over 20 MB) are
marked skipped and shown by `status`; if the owner's machine is off, sessions wait and upload later.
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
    else:
        print(json.dumps(api("DELETE", f"/api/v1/projects/{a.id}")))


def kit_folders(folders):
    out = [f.strip().rstrip("/\\") for f in folders]
    for f in out:
        if not (f.startswith("/") or re.match(r"^[A-Za-z]:[\\/]", f) or f.startswith("~/")):
            raise SystemExit(f"Kit folders must be absolute paths on the teammate's machine: {f!r}")
    return out


TEAM_RULES = """# Team rules (TEAMSYNQ)

Work on team projects is shared with the team owner through TEAMSYNQ, but only when it happens inside these
shared folders:

{folders}

{projects}

When the user asks for work on a team project:
- Work inside that project's folder: `<shared folder>/<Project Name>/`. Open or `cd` into it before starting, and use
  the folder name exactly as listed above (same spelling and spaces). If the folder doesn't exist yet, create it there.
- Save every file you create or change for the project (documents, spreadsheets, drawings, code, exports, notes)
  inside that project folder or its subfolders. Never leave project files on the Desktop, in Downloads or in temp folders.
- If it isn't clear which project the work belongs to, ask the user before saving anything.
- Keep one project per session where possible; start a new session when switching projects.
- Personal or non-team work belongs outside the shared folders, so it stays private.
- Never put passwords, API keys or other secrets into project files or chat. TEAMSYNQ redacts common secrets,
  but only as a safety net.
"""


def team_rules(folders, projects) -> str:
    listed = "\n".join(f"- `{f}`" for f in folders)
    if projects:
        names = "\n".join(f"- **{p['name']}**: folder `{p['folder'] or p['id']}`" for p in projects)
        proj = "Team projects (each in its own folder directly inside a shared folder):\n\n" + names
    else:
        proj = "Team projects: none fixed yet. Ask the user which project the work is for and use that as the folder name."
    return TEAM_RULES.format(folders=listed, projects=proj)


def write_kit(member_id, token, server, home, folders, data_dir=None, projects=None):
    """Write the teammate's kit folder; returns its path. Folders are kept exactly as typed."""
    kit = Path(data_dir or DATA) / "kits" / member_id
    kit.mkdir(parents=True, exist_ok=True)
    shutil.copy2(CLIENT, kit / "teamsynq_sync.py")
    config = {"server_url": server.rstrip("/"), "token": token, "include_folders": folders,
              "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    (kit / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
    home = home.replace("\\", "/").rstrip("/")
    interpreter = "python" if re.match(r"^[A-Za-z]:", home) else "python3"
    hook = f'{interpreter} "{home}/.teamsynq-sync/teamsynq_sync.py" sync --hook --detach'
    (kit / "README.md").write_text(KIT_README.format(home=home, hook_command=hook), encoding="utf-8")
    (kit / "TEAM_RULES.md").write_text(team_rules(folders, projects or []), encoding="utf-8")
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
        (kit / "TEAM_RULES.md").write_text(team_rules(kit_folders(a.folder), api("GET", "/api/v1/projects")),
                                           encoding="utf-8")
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
        kit = write_kit(a.id, r["token"], a.server, a.home, folders, projects=api("GET", "/api/v1/projects"))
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
    m = mem.add_parser("rules"); m.add_argument("id")
    m.add_argument("--folder", action="append", required=True, help="absolute shared folder on their machine")
    for sp in mem.choices.values():
        sp.set_defaults(fn=cmd_member)

    act = sub.add_parser("activity"); act.add_argument("--member"); act.add_argument("--project")
    act.add_argument("--since"); act.set_defaults(fn=cmd_activity)
    show = sub.add_parser("show"); show.add_argument("member"); show.add_argument("session_id")
    show.add_argument("--full", action="store_true", help="also print the redacted transcript")
    show.set_defaults(fn=cmd_show)

    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
