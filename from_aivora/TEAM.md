# AIVORA team session sync

Team sync is opt-in: teammates only upload after they have reviewed the collected data and consented. The client scans Claude Code JSONL transcripts, queues changes locally, and retries when the owner's AIVORA server is reachable. The server stores redacted transcript text and a searchable session summary. Redaction uses AIVORA's shared secret-pattern filter; it is not a guarantee that every sensitive value is removed, so review your policy before enabling this.

## Owner

Install Tailscale on the owner and consenting teammates; use the owner's private Tailscale address only. Set `AIVORA_HOST` to the owner's Tailscale IP before starting AIVORA. The server's default remains `127.0.0.1`. Add each person with `aivora.py member add <id> --name <display name>` and share the one-time token privately. Never put real tokens or addresses in this repository.

## Teammate

The owner creates a private kit with `aivora.py member kit <id> --name <Name> --server http://<TAILSCALE-IP>:8000 --home <teammate-home> --folder <absolute-PATH> [--folder <absolute-PATH>]`, then shares its contents privately. `--home` is the teammate's home path, not the owner's; folder paths are preserved verbatim for evaluation on the teammate's machine. A kit includes the standalone Python client and a one-time token; never commit or publish it. Copy the folder to `<home>/.aivora-team`. Install Python 3 if missing. A revoked member requires explicit `--reactivate`; rotating a token alone does not reactivate it.

The config's `include_folders` and `since` fields are the consent boundary. The client only uploads top-level Claude Code session files whose cwd is within one of the configured folders and whose first event timestamp is at or after `since`. Paths are normalized and compared case-insensitively on Windows. It skips all `subagents` files, uses the filename as the session ID, and never uploads sessions outside this boundary. Review the config before enabling sync.

Run `python aivora_team_sync.py print-hooks` from the copied folder and merge its JSON into `~/.claude/settings.json`. It emits absolute paths and uses `--detach`, so hooks return promptly. 4xx rejection and local payloads over the 20 MB limit are marked skipped until the file changes; `status` lists skipped files and reasons. 5xx and connection failures stop the run. A lock prevents concurrent syncs; locks older than five minutes are treated as stale.

Set `cleanupPeriodDays` to `365` in Claude Code settings. `status` shows pending and skipped sessions plus last attempt/success/error. Sync checks `/health` before file processing.

## Collected data and next steps

Uploads include session transcript JSONL, session ID, working directory, project folder/remote hint, and timestamps. The transcript is passed through the same redactor as memories, and the client retains unsent source files locally. Teammates can stop sync and revoke consent at any time by removing the hooks/config and asking the owner to revoke their member token.

Next steps: PostgreSQL, reviewer/audit agent, dashboard tab, read-only memory cache for teammates, and Claude web chat (requires the Enterprise Compliance API).
