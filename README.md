# TEAMSYNQ

Self-hosted, opt-in sharing of Claude Code sessions across a small team.

Each consenting teammate runs a tiny sync script. It uploads their Claude Code sessions, from agreed project folders only, to the team owner's TEAMSYNQ server. When the owner's machine is offline, sessions wait on the teammate's machine and upload once it is back (store-and-forward). The owner can see who worked on what, and when.

Standalone self-hosted Python server and opt-in teammate sync client. The default server port is 8710.

## Principles

- **Consent first.** Only sessions inside the folders a teammate agreed to, and only from the setup date onward, are ever read or uploaded.
- **Self-hosted.** Data stays on the owner's machine, reached over a private network such as Tailscale. Nothing goes to third parties.
- **Secrets redacted.** Every transcript is redacted before it is stored.
- **One login per teammate.** Each teammate gets their own key, which the owner can revoke.

## Quick start

Install dependencies with `pip install -r requirements.txt`. Run `python scripts/teamsynq.py serve`; the server uses `~/.teamsynq` by default. Reach remote hosts only through a private network such as Tailscale. See [docs/SETUP.md](docs/SETUP.md) for owner and teammate setup.
