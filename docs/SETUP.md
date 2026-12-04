# TEAMSYNQ setup guide

## How it works

```
teammate's PC                                      owner's PC (TEAMSYNQ server, port 8710)
Claude Code session ends/starts
  └─ hook runs teamsynq_sync.py --detach  ──HTTP──▶  /api/v1/sessions  (member key)
        reads ~/.claude/projects/*/<id>.jsonl          redacts secrets, stores transcript + summary
        only inside agreed folders, after `since`      matches it to a project
        owner off? stays pending, retried next time    owner reviews: `teamsynq.py activity` / `show`
```

## Owner

1. **Install:** run `pip install -r requirements.txt`. This needs Python 3.10 or later.
2. **Start:** run `python scripts/teamsynq.py up`. The data goes to `~/.teamsynq` (owner key, SQLite database, transcripts, kits).
   Settings come from environment variables, or from `~/.teamsynq/server.json` (for example `{"host": "100.x.y.z", "port": 8710}`), which is easiest for an always-on server. Environment variables win:

   | Variable | Default | Meaning |
   |---|---|---|
   | `TEAMSYNQ_DATA_DIR` | `~/.teamsynq` | Where the data is stored |
   | `TEAMSYNQ_HOST` | `127.0.0.1` | Address the server listens on. Set it to your private-network IP (for example NetBird or Tailscale) so teammates can reach it |
   | `TEAMSYNQ_PORT` | `8710` | Port the server listens on |
   | `TEAMSYNQ_REQUIRE_KEYS` | off | Demand a key even on localhost, for example when a tunnel forwards traffic to `127.0.0.1` |

   On any address other than localhost, every request except `/health` needs the owner key or a member key.
   Never expose TEAMSYNQ to the public internet. Use a private network such as [NetBird](https://netbird.io) or [Tailscale](https://tailscale.com). With NetBird, teammates can join with a single-use setup key and don't need accounts of their own.
3. **Projects** (optional): `project add <id> --name N --remote <git URL> --folder <folder name>`.
   Uploads are matched by git remote first, then by folder name: the session's folder or any folder above it, so work
   in a subfolder of a project folder still counts. Anything unmatched goes to the `inbox` project.

   **Recommended layout:** give every teammate one shared folder (for example `C:/Users/<name>/Team`) with one folder
   per project directly inside it, named exactly as in `project add --folder`. Use that shared folder as the kit's
   `--folder`, so new projects are covered without new kits.
4. **Teammates:** only after they agree, run:
   `member kit <id> --name N --server http://<private-network address>:8710 --home <their home folder> --folder <absolute project folder> [--folder ...]`.
   - Folders are kept exactly as you type them, so Windows and macOS paths both work. Relative folders are refused.
   - Running `member kit` again for an existing member replaces their key; the old key stops working.
   - Each kit includes `TEAM_RULES.md`, instructions for the teammate's Claude Code: work and save every file for a
     team project inside its project folder, ask when the project is unclear, and keep personal work outside the
     shared folders. It lists the projects that exist when the kit is made. After adding projects, run
     `member rules <id> --folder <same folders>` and send the teammate the new `TEAM_RULES.md`.
   - `member revoke <id>` blocks a member immediately. A revoked member needs `member kit ... --reactivate` to get access back.
5. **Review:**
   - `dashboard` opens the browser dashboard: activity with filters, each session's conversation and files edited,
     teammates and projects. It is read-only. The command asks the server for a one-time sign-in code (valid 2 minutes,
     usable once) and opens `/dashboard#code=...`; the page swaps it for a browser sign-in that lasts 12 hours, ends
     when TEAMSYNQ restarts, and can be ended with **Sign out**. The owner key never reaches the browser.
     Use `dashboard --print` to get the link instead of opening a browser.
   - `status` shows the counts of members, projects and sessions.
   - `activity [--member] [--project] [--since]` lists sessions, newest first.
   - `show <member> <session-id> [--full]` shows one session.

## Teammate

1. Copy the kit folder to `~/.teamsynq-sync` (on Windows: `C:/Users/<you>/.teamsynq-sync`).
2. In that folder, run `python teamsynq_sync.py print-hooks`. Merge the printed JSON into `~/.claude/settings.json`, keeping any hooks you already have.
   - The hooks use full paths and `--detach`, so they return immediately and never slow Claude Code down.
   - A lock file stops two syncs from running at once.
3. Set `"cleanupPeriodDays": 365` in `~/.claude/settings.json`. Otherwise Claude Code can delete old sessions before they're sent.
4. Append the kit's `TEAM_RULES.md` to `~/.claude/CLAUDE.md` (create it if missing), so Claude Code keeps each team
   project's work and files inside its project folder.
5. Check progress any time with `python teamsynq_sync.py status`. It shows pending and skipped sessions, plus the last success, last attempt and last error.
   You can also run `python teamsynq_sync.py sync` by hand, or from a scheduled task.

## What is collected

**Collected:**
- the session transcript (prompts, replies, tool calls and their results)
- start and end times
- the files edited
- the project's git remote and folder name

**Never collected:**
- sessions outside the `include_folders` listed in `config.json`
- sessions that started before `since`
- subagent files

Secrets are redacted on the server before storage. The redaction is pattern-based, so treat it as a safety net: don't paste secrets into chats.

**What gets skipped:**
- A session the server rejects (for example one over 20 MB) is marked skipped. It's tried again only if the file changes.
- A server or network error stops the run. Nothing is lost; it retries next time.

To stop sharing, remove the hooks and delete `~/.teamsynq-sync`. The owner can also revoke the key.

## Next steps

- a reviewer agent that writes daily or weekly audits of team activity
- optionally forwarding session summaries into AIVORA's shared memory
- PostgreSQL support for larger teams
