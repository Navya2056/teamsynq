def cmd_member(args):
    ensure_server()
    if args.action == "add":
        result = api("POST", "/api/v1/team/members", {"id": args.id, "name": args.name})
        print("Member:", result["id"])
        print("Token (shown once):", result["token"])
    elif args.action == "list":
        for m in api("GET", "/api/v1/team/members"):
            print(f"{m['id']}\t{m['display_name']}\t{'revoked' if m['revoked'] else 'active'}\t{m['last_seen_at'] or 'never'}")
    elif args.action == "revoke":
        print(json.dumps(api("POST", f"/api/v1/team/members/{args.id}/revoke", {})))
    else:
        members = {m["id"]: m for m in api("GET", "/api/v1/team/members")}
        if args.id in members:
            if members[args.id]["revoked"] and not args.reactivate:
                raise SystemExit("Member is revoked; pass --reactivate to explicitly reactivate.")
            result = api("POST", f"/api/v1/team/members/{args.id}/rotate", {"reactivate": args.reactivate})
            print("WARNING: existing member key rotated; the previous key no longer works.")
        else:
            result = api("POST", "/api/v1/team/members", {"id": args.id, "name": args.name})
        kit = DATA / "kits" / args.id
        kit.mkdir(parents=True, exist_ok=True)
        shutil.copy2(Path(__file__).with_name("aivora_team_sync.py"), kit / "aivora_team_sync.py")
        folders = [p.strip().rstrip("/\\") for p in args.folder]
        if any(not Path(p).is_absolute() and not __import__("re").match(r"^[A-Za-z]:[\\/]", p) for p in folders):
            raise SystemExit("Kit folders must be absolute paths.")
        config = {"server_url": args.server.rstrip("/"), "token": result["token"],
                  "include_folders": folders,
                  "since": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        (kit / "config.json").write_text(json.dumps(config, indent=2), encoding="utf-8")
        home = args.home.replace("\\", "/").rstrip("/")
        interpreter = "python" if __import__("re").match(r"^[A-Za-z]:", home) else "python3"
        hook_command = f'{interpreter} "{home}/.aivora-team/aivora_team_sync.py" sync --hook --detach'
        (kit / "README.md").write_text(TEAM_KIT_README.format(home=home, hook_command=hook_command), encoding="utf-8")
        print("Kit written to:", kit)
        print("Share this folder privately; its config contains the member token.")


TEAM_KIT_README = r"""# AIVORA team sync kit

1. Install Python 3 if it is not already installed.
2. Copy this entire folder to `{home}/.aivora-team`.
3. Recommended: run `python aivora_team_sync.py print-hooks` from the copied folder and merge the JSON into `~/.claude/settings.json`. It emits the correct absolute path for the current machine. Hooks use `--detach` so they do not delay Claude Code. For reference, this kit was generated for `{home}` and its command is `{hook_command}`.
4. Set `"cleanupPeriodDays": 365` in `~/.claude/settings.json` so offline sessions remain available.

The config selects which project folders and session dates may be uploaded. Review it before enabling hooks. 4xx rejected or oversized sessions are recorded as skipped until changed; server/network failures stop the run. Owners must pass `--reactivate` to create a kit for a revoked member.
"""


def cmd_team(args):
    query = []
    if args.member: query.append("member=" + args.member)
    if args.since: query.append("since=" + args.since)
    rows = api("GET", "/api/v1/team/activity" + ("?" + "&".join(query) if query else ""))
    for r in rows:
        print(f"{r['ended_at'] or ''}\t{r['member_id']}\t{r['project_id']}\t{r['title']}\t{r['request_count']} requests\t{len(r['files_edited'])} files")


def main():
