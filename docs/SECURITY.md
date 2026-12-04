# Security review

TEAMSYNQ was reviewed in December 2026 by two independent audits: a full read of the server, the teammate
sync client, the MCP tools and the dashboard, plus live checks against a throwaway instance. This page lists what
they found and what was done. Report new issues privately to the maintainer rather than in a public issue.

## Fixed

| Area | Finding | Fix |
|---|---|---|
| Dashboard | A browser sign-in could do everything the owner key can (add members, rotate keys) and could mint new sign-in codes, so one token meant permanent control. | Dashboard sign-ins are read-only. Every change, including minting sign-in codes, needs the owner key (the CLI). |
| Privacy | Session titles, first and last messages and edited-file paths reached the dashboard and reports without the confidential check, and full paths could reveal client folders. | Those fields go through the confidential check and are withheld if they fail; only file names are stored, never folders. |
| Privacy | Withholding private tools happened only on the teammate's PC; the server accepted anything. | The server refuses uploads that contain inputs to withheld tools (`withhold_tools`) or any listed `confidential_terms`. |
| Privacy | Claude's thinking blocks were uploaded and can narrate private details. | When withholding is configured, thinking blocks are removed on the teammate's PC. |
| Privacy | Withheld tool results could slip through when the call and its result fell on different sides of the sharing cut-off. | Tools are stripped over the whole session before any filtering. |
| Consent | Sessions were chosen by where and when they started, then uploaded whole: work before the setup date or outside the shared folders could be sent. | Each event is filtered: only events after the setup date and inside the shared folders are sent. |
| Consent | Revising a request and asking for approval didn't trigger Claude Code's permission prompt. | `request_approval` and `revise_request` are in the prompted tools list, with approve, deny and request changes. |
| Redaction | Private keys inside transcripts weren't redacted because their line breaks are JSON-escaped. | The key pattern matches the escaped form. |
| Confidential guard | Missed PAN-style IDs, amounts in words and disguised emails ("name at example dot com"). | Added, with tests that ordinary sentences still pass. |
| Reports | Days and weeks were always UTC. | A `timezone` setting (IANA name) in `server.json`. |
| Data | Session times were compared as text, so mixed formats sorted wrongly. | Times are normalised to UTC on upload. |
| Approvals | A decision and a revision arriving at the same moment could both apply. | State changes are conditional on the expected current state. |
| Uploads | Large uploads were read fully into memory before the size check; a same-size upload could replace a stored session. | Size is enforced while streaming; a stored session is replaced only by a larger one. |
| IDs | Member IDs made only of dots were accepted. | IDs must start with a letter or digit. |
| Owner key | The owner key file used default permissions. | Owner-only on Linux and macOS; on Windows it relies on the user profile's permissions. |

## Known limits

- The confidential guard is pattern-based: a safety net, not a guarantee. Add client and project names to
  `confidential_terms`.
- Claude's visible replies in transcripts are not stripped; the team rules tell Claude to keep them general.
- `confidential_terms` and other `server.json` settings load at start-up: restart the server after changing them.
- There is no rate limiting or logging of failed sign-ins, no audit log of who viewed what, and no command yet to
  purge a former member's data or preview what will be shared.
- A session over 20 MB is skipped (shown by `teamsynq_sync.py status`).
- Traffic is not encrypted by TEAMSYNQ itself: run it only inside a private network such as NetBird or Tailscale,
  never on the public internet.
- Tested on Windows; macOS and Linux teammate setups have not been run end to end.
