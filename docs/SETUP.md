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
   The owner token file is owner-only on Linux/macOS; on Windows it relies on the user profile folder's permissions.
    Settings come from environment variables, or from `~/.teamsynq/server.json` (for example `{"host": "100.x.y.z", "port": 8710}`), which is easiest for an always-on server. Environment variables win:

    The JSON file also accepts `"withhold_tools": ["mcp__*crm*"]` to reject uploads containing inputs for matching
    tools, and `"confidential_terms": ["Acme Villa"]` to reject uploads containing those terms. These server-side
    checks reject the upload even if a teammate's local kit did not withhold it.

   | Variable | Default | Meaning |
   |---|---|---|
   | `TEAMSYNQ_DATA_DIR` | `~/.teamsynq` | Where the data is stored |
   | `TEAMSYNQ_HOST` | `127.0.0.1` | Address the server listens on. Set it to your private-network IP (for example NetBird or Tailscale) so teammates can reach it |
   | `TEAMSYNQ_PORT` | `8710` | Port the server listens on |
   | `TEAMSYNQ_REQUIRE_KEYS` | off | Demand a key even on localhost, for example when a tunnel forwards traffic to `127.0.0.1` |

   On any address other than localhost, every request except `/health` needs the owner key or a member key.
   Never expose TEAMSYNQ to the public internet. Use a private network such as [NetBird](https://netbird.io) or [Tailscale](https://tailscale.com). With NetBird, teammates can join with a single-use setup key and don't need accounts of their own.
3. **Projects** (optional): `project add <id> --name N --remote <git URL> --folder <folder name>`.
    Uploads for an existing session replace its transcript only when the new transcript is strictly larger; same-size or smaller uploads are accepted as no-ops. Uploads are matched by git remote first, then by folder name: the session's folder or any folder above it, so work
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
   - `--withhold-tool PATTERN` (repeatable) and `--withhold-label NAME` keep a confidential tool private. Calls to
     tools whose name matches the pattern (shell-style, for example `mcp__*crm*` or `mcp__<connector-id>__*`) are
     shared only as "Used NAME", with no input, and their results as "[NAME data withheld]". This happens on the
     teammate's PC, before upload. Claude's own written replies are not stripped; the team rules tell it to stay vague.
   - `member revoke <id>` blocks a member immediately. A revoked member needs `member kit ... --reactivate` to get access back.
5. **Team project:** `project focus <id>` sets the one project the team works on. New kits and `member rules`
   name it in `TEAM_RULES.md`.
6. **Confidential words** (optional): add `"confidential_terms": ["Client name", ...]` to `~/.teamsynq/server.json`.
   Team messages, tasks, intros, reports and approval requests that contain them are refused, as are emails, links,
   phone numbers, amounts, long numbers, IDs and reference numbers such as `QT-2024-0012`. Restart the server after
   changing it.
7. **Review:**
   - `dashboard` opens the browser dashboard: activity with filters, each session's conversation and files edited,
     teammates and projects. It is read-only. The command asks the server for a one-time sign-in code (valid 2 minutes,
     usable once) and opens `/dashboard#code=...`; the page swaps it for a browser sign-in that lasts 12 hours, ends
      when TEAMSYNQ restarts, and can be ended with **Sign out**. Dashboard sign-ins are read-only; changes require
      the owner key, which stays with the CLI.
     Use `dashboard --print` to get the link instead of opening a browser.
     Tabs: **Reports** (day or week: per-person finished tasks with their reports, work in progress, Claude sessions,
     blocked tasks, approvals waiting), **Board** (tasks by status), **Messages**, **Approvals**, **Sessions**,
     **Teammates** (with each one's intro) and **Projects**. The owner reads; only teammates' Claudes post.
    - `report [--week] [--date YYYY-MM-DD]` prints the same report in the terminal. Days and weeks use the
      `timezone` setting in `server.json` (an IANA timezone name; defaults to `UTC`).
   - `status` shows the counts of members, projects and sessions.
   - `activity [--member] [--project] [--since]` lists sessions, newest first.
   - `show <member> <session-id> [--full]` shows one session.

## Teammate

1. Copy the kit folder to `~/.teamsynq-sync` (on Windows: `C:/Users/<you>/.teamsynq-sync`).
2. In that folder, run `python teamsynq_sync.py print-hooks`. Merge the printed JSON into `~/.claude/settings.json`, keeping any hooks you already have.
   - The hooks use full paths and `--detach`, so they return immediately and never slow Claude Code down.
   - A lock file stops two syncs from running at once.
3. Set `"cleanupPeriodDays": 365` in `~/.claude/settings.json`. Otherwise Claude Code can delete old sessions before they're sent.
4. Add the team tools to Claude Code (the kit README has the exact command):
   `claude mcp add teamsynq --scope user -- python "<home>/.teamsynq-sync/teamsynq_mcp.py"`.
   They use only the Python standard library.
5. Append the kit's `TEAM_RULES.md` to `~/.claude/CLAUDE.md` (create it if missing), so Claude Code keeps each team
   project's work and files inside its project folder.
6. Ask Claude "introduce me to the team". It drafts your intro (role, work, how you can help, what access you have)
   and posts it only after you agree.
7. Check progress any time with `python teamsynq_sync.py status`. It shows pending and skipped sessions, plus the last success, last attempt and last error.
   You can also run `python teamsynq_sync.py sync` by hand, or from a scheduled task.

## Team workspace

Each teammate's Claude uses these tools: `team_overview`, `introduce`, `send_message`, `read_messages`, `create_task`,
`list_tasks`, `update_task`, `request_approval`, `list_requests`, `approve_request`, `deny_request`,
`request_changes`, `revise_request`, `team_report`.

- **Tasks:** anyone can create one; only the assignee changes its status or report; a task can't be marked done
  without a report; anyone can take an unassigned task; only its creator reassigns or edits it.
- **Messages:** to one teammate or to everyone. A teammate sees only messages to them, to everyone, or from them.
- **Approvals:** `request_approval` asks one teammate for consent to use their data (`data`) or act for them
  (`permission`). Only that teammate decides: approve, deny, or **ask for changes**. `request_approval`,
  `approve_request`, `deny_request`, `request_changes` and `revise_request` are in the `ask` list of the printed
  settings, so Claude Code asks the person to confirm each request or decision.
- **Changes:** with `request_changes` the teammate writes what to change (required), and can also put it on the
  board as a task for the requester. The requester's Claude sees it in `team_overview`, helps its person make the
  changes, then calls `revise_request` with a short "what changed". The request goes back to the same teammate as the
  next version, and this can repeat until it is approved or denied. Every step is kept in the request's history,
  shown on the dashboard's Approvals tab; reports list requests that are waiting on changes.
- **Confidential guard:** see step 6 of the owner guide.

## What is collected

**Collected:**
- the session transcript (prompts, visible Claude replies, and non-withheld tool calls and results)
- start and end times
- the files edited
- the project's git remote and folder name

**Never collected:**
- events outside the `include_folders` listed in `config.json`, including events in an otherwise shared session
- events before `since`, including earlier events in a session that continues after setup
- subagent files

Secrets are redacted on the server before storage. The redaction is pattern-based, so treat it as a safety net: don't paste secrets into chats.
On the teammate's PC, tool calls and results for configured withheld tools and all thinking blocks are stripped before upload; Claude's visible replies are not. Summary fields that look confidential are withheld, and edited-file folder paths are not stored.

**What gets skipped:**
- A session the server rejects (for example one over 20 MB) is marked skipped. It's tried again only if the file changes.
- A server or network error stops the run. Nothing is lost; it retries next time.

To stop sharing, remove the hooks and delete `~/.teamsynq-sync`. The owner can also revoke the key.

## Next steps

- optionally forwarding session summaries into AIVORA's shared memory
- PostgreSQL support for larger teams
