# TEAMSYNQ

Self-hosted, opt-in sharing of Claude Code sessions across a small team.

Each consenting teammate runs a small sync script. It uploads their Claude Code sessions, from agreed project folders only, to the team owner's TEAMSYNQ server. If the owner's machine is off, sessions wait on the teammate's machine and upload once it is back (store-and-forward). The owner can then see who worked on what and when, and read any session in full.

## Principles

- **Consent first.** Only sessions inside the folders a teammate agreed to, and only from the setup date onward, are ever read or uploaded. Helper-agent (subagent) files are never sent.
- **Self-hosted.** Data stays on the owner's machine, reached over a private network such as [NetBird](https://netbird.io) or [Tailscale](https://tailscale.com). Nothing goes to any third party.
- **Secrets redacted.** API keys, tokens, passwords and private keys are replaced with `[REDACTED]` before anything is stored.
- **One key per teammate.** Each teammate gets their own key, which the owner can replace or revoke at any time.

## Quick start (owner)

```bash
pip install -r requirements.txt
python scripts/teamsynq.py up                       # starts the server on 127.0.0.1:8710
python scripts/teamsynq.py project add web --name "Web app" --remote https://github.com/example/web
python scripts/teamsynq.py member kit alex --name "Alex" --server http://<private-network-address>:8710 \
    --home C:/Users/alex --folder C:/Users/alex/Team
```

Send the kit folder it prints to the teammate privately; it contains their key.
To let teammates reach you, set `host` in `~/.teamsynq/server.json` (or `TEAMSYNQ_HOST`) to your private-network IP. Once the server is reachable on a network, every request needs a key.

## Quick start (teammate)

1. Copy the kit folder to `~/.teamsynq-sync`.
2. Run `python teamsynq_sync.py print-hooks` there, and merge the JSON it prints into `~/.claude/settings.json`.
3. Append `TEAM_RULES.md` from the kit to `~/.claude/CLAUDE.md`, so Claude keeps each project's work in its project folder.
4. Set `"cleanupPeriodDays": 365` in the same file, so Claude Code keeps sessions until they're sent.

## Reviewing work (owner)

```bash
python scripts/teamsynq.py dashboard                        # opens the browser dashboard, signed in with a one-time link
python scripts/teamsynq.py activity --since 2026-01-01      # who did what, newest first
python scripts/teamsynq.py show alex <session-id> [--full]  # summary, files edited, full redacted transcript
```

See [docs/SETUP.md](docs/SETUP.md) for the full guide. TEAMSYNQ grew out of the team-sync work in AIVORA and runs fully independently of it.

## License

MIT, see [LICENSE](LICENSE).
