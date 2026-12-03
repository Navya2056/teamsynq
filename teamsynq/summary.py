"""Short summary of a Claude Code transcript (JSONL text)."""
import json

EDIT_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")


def summarize(transcript: str) -> dict:
    requests, files, title, final = [], [], "", ""
    first_ts = last_ts = None
    for line in transcript.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        ts = ev.get("timestamp")
        if ts:
            first_ts = first_ts or ts
            last_ts = ts
        if ev.get("type") == "custom-title":
            title = ev.get("customTitle") or title
        content = (ev.get("message") or {}).get("content", [])
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if not isinstance(content, list):
            continue
        if ev.get("type") == "user" and not ev.get("isMeta"):
            requests += [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        elif ev.get("type") == "assistant":
            for b in content:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    final = b.get("text", "")
                elif b.get("type") == "tool_use" and b.get("name") in EDIT_TOOLS:
                    path = (b.get("input") or {}).get("file_path")
                    if path and path not in files:
                        files.append(path)
    return {"title": title or (requests[0][:200] if requests else ""),
            "first_request": requests[0][:2000] if requests else "",
            "request_count": len(requests), "files": files, "last_message": final[:2000],
            "first_timestamp": first_ts, "last_timestamp": last_ts}
