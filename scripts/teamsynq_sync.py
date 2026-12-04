#!/usr/bin/env python3
"""Opt-in, stdlib-only store-and-forward sync for selected Claude sessions."""
import argparse
import datetime
import fnmatch
import glob
import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.error
import urllib.request

HOME = pathlib.Path.home()
ROOT = HOME / ".teamsynq-sync"
CONFIG, STATE = ROOT / "config.json", ROOT / "state.json"
LOG = ROOT / "sync.log"
DEADLINE = 18
MAX_UPLOAD = 20 * 1024 * 1024
LOCK = ROOT / "sync.lock"


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def log(text):
    ROOT.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + text[:250] + "\n")


def request(url, token, body=None, timeout=4):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Authorization", "Bearer " + token)
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return json.loads(res.read().decode())


def setup(args):
    if not args.folder:
        raise SystemExit("at least one --folder is required")
    cfg = {"server_url": args.server.rstrip("/"), "token": args.token,
           "include_folders": [str(pathlib.Path(x).expanduser().resolve()) for x in args.folder],
           "since": datetime.datetime.now(datetime.timezone.utc).isoformat()}
    request(cfg["server_url"] + "/health", cfg["token"], timeout=3)
    ROOT.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    print("Team sync configured.")


def withhold(text, patterns, label="private tool"):
    """Strip calls to private tools (for example a company system such as a CRM) before anything leaves this PC.

    Each matching tool call keeps only a neutral name ("Used <label>") and loses its inputs; its result is replaced
    with a short note. Patterns are matched against tool names, ignoring case, e.g. "mcp__*crm*".
    """
    pats = [p.lower() for p in patterns]
    hits = set()
    events = []
    for line in text.splitlines():
        try:
            events.append(json.loads(line))
        except ValueError:
            events.append(None)
    for ev in events:
        content = isinstance(ev, dict) and isinstance(ev.get("message"), dict) and ev["message"].get("content")
        if isinstance(content, list):
            for c in content:
                if isinstance(c, dict) and c.get("type") == "tool_use" and \
                        any(fnmatch.fnmatchcase(str(c.get("name", "")).lower(), p) for p in pats):
                    hits.add(c.get("id"))
                    c["name"], c["input"] = "Used " + label, {}
    for ev in events:
        content = isinstance(ev, dict) and isinstance(ev.get("message"), dict) and ev["message"].get("content")
        if isinstance(content, list):
            if pats and isinstance(ev, dict) and ev.get("type") == "assistant":
                ev["message"]["content"] = [c for c in content if not (
                    isinstance(c, dict) and c.get("type") in ("thinking", "redacted_thinking"))]
            content = ev["message"]["content"]
            for c in content:
                if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") in hits:
                    c["content"] = f"[{label} data withheld: it stays on this PC]"
            if isinstance(ev, dict) and ev.get("toolUseResult") is not None and any(
                    isinstance(c, dict) and c.get("tool_use_id") in hits for c in content):
                ev["toolUseResult"] = f"[{label} data withheld]"
    if not hits and pats:
        # No matching tool call, but thinking must still be stripped when withholding is configured.
        pass
    out = [json.dumps(ev) if ev is not None else line for ev, line in zip(events, text.splitlines())]
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def normal(path):
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def inside(path, folders):
    p = normal(path)
    for folder in folders:
        f = normal(folder)
        try:
            if os.path.commonpath([p, f]) == f:
                return True
        except ValueError:
            pass
    return False


def candidates(cfg):
    folders = [str(pathlib.Path(x).expanduser().resolve()) for x in cfg.get("include_folders", [])]
    since = cfg.get("since")
    try:
        cutoff = datetime.datetime.fromisoformat(since.replace("Z", "+00:00")).timestamp()
    except Exception:
        return []
    files = glob.glob(str(HOME / ".claude" / "projects" / "*" / "*.jsonl"))
    result = []
    for name in files:
        p = pathlib.Path(name)
        if "subagents" in p.parts:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
            first = None
            cwd = ""
            eligible = False
            for line in text.splitlines():
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    cwd = ev.get("cwd") or cwd
                    ts = ev.get("timestamp")
                    if ts and first is None:
                        first = ts
                    try:
                        stamp = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
                    except (ValueError, TypeError):
                        stamp = None
                    if cwd and inside(cwd, folders) and (stamp is None or stamp >= cutoff):
                        eligible = True
            if eligible and first:
                result.append((p, text, cwd, first))
        except (OSError, ValueError, TypeError):
            continue
    return result


def pending_count(cfg, state):
    count = 0
    for p, _, _, _ in candidates(cfg):
        st = p.stat()
        prev = state.get(str(p.resolve()), {})
        if prev.get("size") != st.st_size or prev.get("mtime") != st.st_mtime:
            count += 1
    return count


def _sync(hook=False):
    started = time.monotonic()
    state = read_json(STATE, {})
    try:
        cfg = read_json(CONFIG, {})
        if not cfg.get("server_url") or not cfg.get("token"):
            raise RuntimeError("setup required")
        state["last_attempt"] = time.time()
        try:
            request(cfg["server_url"] + "/health", cfg["token"], timeout=3)
        except Exception as e:
            # Server off: record the attempt so `status` shows sync is trying; files stay pending.
            state["last_error"] = ("server unreachable: " + str(e))[:250]
            ROOT.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(state), encoding="utf-8")
            log("sync pending: server unreachable: " + str(e))
            if not hook:
                print("Sync unavailable:", str(e), file=sys.stderr)
            return 0
        try:
            for p, text, cwd, first in candidates(cfg):
                if hook and time.monotonic() - started >= DEADLINE:
                    raise TimeoutError("overall hook deadline exceeded")
                st = p.stat()
                key = str(p.resolve())
                prev = state.get(key, {})
                if prev.get("size") == st.st_size and prev.get("mtime") == st.st_mtime:
                    continue
                remote = ""
                try:
                    result = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"],
                                            capture_output=True, text=True, timeout=2)
                    if result.returncode == 0:
                        remote = result.stdout.strip()
                except Exception:
                    pass
                folders = [str(pathlib.Path(x).expanduser().resolve()) for x in cfg.get("include_folders", [])]
                cutoff = datetime.datetime.fromisoformat(cfg["since"].replace("Z", "+00:00")).timestamp()
                kept, event_times = [], []
                event_cwd = ""
                # Strip private tools over the whole session first, so a result whose call falls outside the
                # shared window is still recognised and withheld.
                text = withhold(text, cfg.get("withhold_tools") or [], cfg.get("withhold_label") or "private tool")
                for line in text.splitlines():
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    event_cwd = event.get("cwd") or event_cwd
                    ts = event.get("timestamp")
                    try:
                        stamp = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() if ts else None
                    except (ValueError, TypeError):
                        stamp = None
                    if (stamp is not None and stamp < cutoff) or not event_cwd or not inside(event_cwd, folders):
                        continue
                    kept.append(json.dumps(event))
                    if ts:
                        event_times.append(ts)
                if not kept:
                    state[key] = {"size": st.st_size, "mtime": st.st_mtime}
                    continue
                text = "\n".join(kept) + ("\n" if text.endswith("\n") else "")
                body = {"session_id": p.stem, "project": {"name": pathlib.Path(cwd).name, "remote": remote},
                        "cwd": cwd, "started_at": event_times[0] if event_times else None,
                        "ended_at": event_times[-1] if event_times else None, "transcript": text}
                payload_size = len(json.dumps(body).encode())
                if payload_size > MAX_UPLOAD:
                    reason = "413 body exceeds 20 MB limit"
                    state[key] = {"size": st.st_size, "mtime": st.st_mtime, "skipped": reason}
                    log(f"skipped {p.name}: {reason}")
                    continue
                timeout = min(3 if hook else 10, max(0.1, DEADLINE - (time.monotonic() - started))) if hook else 10
                try:
                    request(cfg["server_url"] + "/api/v1/sessions", cfg["token"], body, timeout)
                except urllib.error.HTTPError as e:
                    if 400 <= e.code < 500:
                        reason = f"{e.code} {e.reason}"
                        state[key] = {"size": st.st_size, "mtime": st.st_mtime, "skipped": reason}
                        log(f"skipped {p.name}: {reason}")
                        continue
                    raise
                state[key] = {"size": st.st_size, "mtime": st.st_mtime}
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            state["last_error"] = str(e)[:250]
            log("sync stopped: " + str(e))
            ROOT.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(state), encoding="utf-8")
            return 0
        state["last_success"] = time.time()
        state["last_error"] = None
        ROOT.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(state), encoding="utf-8")
        log("sync complete")
        if not hook:
            print("Sync complete.")
        return 0
    except Exception as e:
        log("sync unavailable: " + str(e))
        return 0


def _locked_sync(hook=False):
    lock = ROOT / "sync.lock"
    ROOT.mkdir(parents=True, exist_ok=True)
    try:
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if time.time() - lock.stat().st_mtime < 300:
                log("sync skipped: another sync holds the lock")
                return 0
            lock.unlink()
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
    except OSError:
        return 0
    try:
        return _sync(hook)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass


def sync(hook=False, detach=False):
    if detach and hook:
        command = [sys.executable, str(pathlib.Path(__file__).resolve()), "sync", "--hook"]
        kwargs = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
        if os.name == "nt":
            executable = pathlib.Path(sys.executable)
            pythonw = executable.with_name("pythonw.exe")
            if pythonw.exists():
                command[0] = str(pythonw)
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(command, **kwargs)
        return 0
    return _locked_sync(hook)


APPROVAL_TOOLS = ["mcp__teamsynq__approve_request", "mcp__teamsynq__deny_request",
                  "mcp__teamsynq__request_changes", "mcp__teamsynq__revise_request",
                  "mcp__teamsynq__request_approval"]


def print_hooks():
    """Settings to merge into ~/.claude/settings.json: sync hooks, approvals always asked, sessions kept a year."""
    path = str(pathlib.Path(__file__).resolve()).replace("\\", "/")
    interpreter = "python" if os.name == "nt" else "python3"
    command = f'{interpreter} "{path}" sync --hook --detach'
    print(json.dumps({"hooks": {name: [{"hooks": [{"type": "command", "command": command}]}]
                                for name in ("SessionStart", "SessionEnd")},
                      "permissions": {"ask": APPROVAL_TOOLS},
                      "cleanupPeriodDays": 365}, indent=2))
    mcp = str(pathlib.Path(__file__).resolve().with_name("teamsynq_mcp.py")).replace("\\", "/")
    print(f'\nThen register the team tools once:\n  claude mcp add teamsynq --scope user -- {interpreter} "{mcp}"',
          file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("setup")
    s.add_argument("--server", required=True)
    s.add_argument("--token", required=True)
    s.add_argument("--folder", action="append", required=True)
    s = sp.add_parser("sync")
    s.add_argument("--hook", action="store_true")
    s.add_argument("--detach", action="store_true")
    sp.add_parser("status")
    sp.add_parser("print-hooks")
    a = ap.parse_args()
    if a.cmd == "setup":
        setup(a)
    elif a.cmd == "sync":
        return sync(a.hook, a.detach)
    elif a.cmd == "print-hooks":
        print_hooks()
    else:
        cfg, state = read_json(CONFIG, {}), read_json(STATE, {})
        try:
            pending = pending_count(cfg, state)
        except Exception:
            pending = 0
        fmt = lambda v: time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v)) if v else "never"
        skipped = {k: v.get("skipped") for k, v in state.items() if isinstance(v, dict) and v.get("skipped")}
        print("Pending:", pending, "Skipped:", len(skipped), "Last success:", fmt(state.get("last_success")),
               "Last attempt:", fmt(state.get("last_attempt")), "Last error:", state.get("last_error") or "none")
        for key, reason in skipped.items():
            print("Skipped:", pathlib.Path(key).name, "-", reason)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
