# TEAMSYNQ

Self-hosted, opt-in sharing of Claude Code sessions across a small team.

Each consenting teammate runs a small sync script. It uploads their Claude Code sessions, from agreed project folders only, to the team owner's TEAMSYNQ server. If the owner's machine is off, sessions wait on the teammate's machine and upload once it is back (store-and-forward). The owner can then see who worked on what and when, and read any session in full.

The teammates' Claudes also share a **team workspace**: they introduce their person (role, how they can help, what access they have), split the one team project into tasks, message each other, ask a teammate for approval before using their data or acting for them (the teammate can approve, deny, or ask for changes, which the requester's Claude helps make and sends back as a new version), and report what they finished. The owner sees it all in day and week reports.

## Principles

- **Consent first.** Only sessions inside the folders a teammate agreed to, and only from the setup date onward, are ever read or uploaded. Helper-agent (subagent) files are never sent.
- **Self-hosted.** Data stays on the owner's machine, reached over a private network such as [NetBird](https://netbird.io) or [Tailscale](https://tailscale.com). Nothing goes to any third party.
- **Secrets redacted.** API keys, tokens, passwords and private keys are replaced with `[REDACTED]` before anything is stored.
- **Approval before sharing.** A Claude must ask a teammate before using their data or acting for them. Only that teammate can approve, and Claude Code asks them to confirm.
- **Confidential tools stay private.** Calls to tools you name (for example a company system) are stripped on the teammate's PC before upload, and team messages, tasks and reports refuse text that looks like client details, amounts, IDs or contact details.
- **One key per teammate.** Each teammate gets their own key, which the owner can replace or revoke at any time.

## Quick start (owner)

```bash
pip install -r requirements.txt
python scripts/teamsynq.py up                       # starts the server on 127.0.0.1:8710
python scripts/teamsynq.py project add web --name "Web app" --remote https://github.com/example/web
python scripts/teamsynq.py member kit alex --name "Alex" --server http://<private-network-address>:8710 \
    --home C:/Users/alex --folder C:/Users/alex/Team --withhold-tool "mcp__*crm*" --withhold-label "CRM"
python scripts/teamsynq.py project focus web        # the one project the team works on
```

Send the kit folder it prints to the teammate privately; it contains their key.
To let teammates reach you, set `host` in `~/.teamsynq/server.json` (or `TEAMSYNQ_HOST`) to your private-network IP. Once the server is reachable on a network, every request needs a key.

## Quick start (teammate)

1. Copy the kit folder to `~/.teamsynq-sync`.
2. Run `python teamsynq_sync.py print-hooks` there, and merge the JSON it prints into `~/.claude/settings.json`.
3. Append `TEAM_RULES.md` from the kit to `~/.claude/CLAUDE.md`, so Claude keeps each project's work in its project folder.
   The printed settings also keep sessions for 365 days and make Claude Code ask before approving or denying a request.
4. Add the team tools: `claude mcp add teamsynq --scope user -- python "<home>/.teamsynq-sync/teamsynq_mcp.py"`.
5. Ask Claude: "introduce me to the team".

## Reviewing work (owner)

```bash
python scripts/teamsynq.py dashboard                        # reports, board, messages, approvals, sessions; one-time sign-in link
python scripts/teamsynq.py report [--week] [--date 2026-12-01]  # day or week report in the terminal
python scripts/teamsynq.py activity --since 2026-01-01      # who did what, newest first
python scripts/teamsynq.py show alex <session-id> [--full]  # summary, files edited, full redacted transcript
```

See [docs/SETUP.md](docs/SETUP.md) for the full guide and [docs/SECURITY.md](docs/SECURITY.md) for the security review. TEAMSYNQ grew out of the team-sync work in AIVORA and runs fully independently of it.

## License

MIT, see [LICENSE](LICENSE).
