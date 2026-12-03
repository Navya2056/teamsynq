# TEAMSYNQ

Self-hosted, opt-in sharing of Claude Code sessions across a small team.

Each consenting teammate runs a tiny sync script. It uploads their Claude Code sessions, from agreed project folders only, to the team owner's TEAMSYNQ server. When the owner's machine is offline, sessions wait on the teammate's machine and upload once it is back (store-and-forward). The owner can see who worked on what, and when.

**Status:** under construction. The `from_aivora/` folder holds the first version, which was built inside AIVORA. It is being turned into a standalone server here.

## Principles

- **Consent first.** Only sessions inside the folders a teammate agreed to, and only from the setup date onward, are ever read or uploaded.
- **Self-hosted.** Data stays on the owner's machine, reached over a private network such as Tailscale. Nothing goes to third parties.
- **Secrets redacted.** Every transcript is redacted before it is stored.
- **One login per teammate.** Each teammate gets their own key, which the owner can revoke.
