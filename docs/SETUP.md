# TEAMSYNQ setup

Install Python and dependencies from `requirements.txt`, then run `python scripts/teamsynq.py serve`. The server listens on port 8710 by default and stores SQLite data and transcripts under `~/.teamsynq`. Keep a non-loopback bind behind a private network such as Tailscale.

The owner creates member credentials and shares each privately. Teammates opt in by including only agreed project folders and a start date. The client reads eligible Claude Code JSONL sessions, skips subagents, redacts secrets before upload, and stores offline attempts locally. Use `print-hooks` to configure hooks. Set `cleanupPeriodDays` to 365. Revoke or rotate credentials when access changes.

Collected data includes transcript text, timestamps, session title, initial request, request count and edited paths. Secret-like values are redacted before storage. Clean up `~/.teamsynq` on the teammate device to remove local queue/configuration. Potential next steps: dashboard UI, reviewer/audit agent, optional forwarding of summaries into AIVORA memory, and PostgreSQL support.
