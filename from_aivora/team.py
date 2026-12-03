"""Opt-in team transcript ingestion and owner review."""
import json
import re
import subprocess
from urllib.parse import urlparse
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.auth import current_member, require_owner, new_token, hash_token
from app.config import settings
from app.db import SessionLocal
from app.models import Member, TeamSession, Project

router = APIRouter(prefix="/api/v1/team", tags=["team"])
MAX_UPLOAD = 20 * 1024 * 1024
_REMOTE_CACHE = {}


def normalize_remote(value):
    value = (value or "").strip().rstrip("/")
    if value.startswith("git@"):
        host, _, path = value.partition(":")
        value = host[4:] + "/" + path
    elif "://" in value:
        parsed = urlparse(value)
        value = (parsed.hostname or "").lower() + parsed.path
    return value.lower().removesuffix(".git").strip("/")


def project_remote(project):
    if not project.repo_path:
        return ""
    if project.repo_path not in _REMOTE_CACHE:
        try:
            result = subprocess.run(["git", "-C", project.repo_path, "remote", "get-url", "origin"],
                                    capture_output=True, text=True, timeout=3)
            _REMOTE_CACHE[project.repo_path] = result.stdout.strip() if result.returncode == 0 else ""
        except Exception:
            _REMOTE_CACHE[project.repo_path] = ""
    return _REMOTE_CACHE[project.repo_path]


def match_project(projects, remote, name):
    wanted = normalize_remote(remote)
    if wanted:
        match = next((p for p in projects if normalize_remote(project_remote(p)) == wanted), None)
        if match:
            return match
    return next((p for p in projects if p.repo_path and Path(p.repo_path).name.casefold() == str(name or "").casefold()), None)


@router.post("/members")
def add_member(body: dict, _=Depends(require_owner)):
    member_id, name = str(body.get("id", "")), str(body.get("name", ""))
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", member_id) or not name.strip():
        raise HTTPException(422, "Valid member id and display name required")
    token = new_token("team")
    db = SessionLocal()
    try:
        if db.query(Member).filter_by(id=member_id).first():
            raise HTTPException(409, "Member already exists")
        db.add(Member(id=member_id, display_name=name[:160], token_hash=hash_token(token)))
        db.commit()
    finally: db.close()
    return {"id": member_id, "token": token}


@router.get("/members")
def list_members(_=Depends(require_owner)):
    db = SessionLocal()
    try: return [{"id": m.id, "display_name": m.display_name, "revoked": m.revoked,
                  "created_at": m.created_at.isoformat(), "last_seen_at": m.last_seen_at.isoformat() if m.last_seen_at else None}
                 for m in db.query(Member).order_by(Member.id).all()]
    finally: db.close()


@router.post("/members/{member_id}/revoke")
def revoke_member(member_id: str, _=Depends(require_owner)):
    db = SessionLocal()
    try:
        m = db.query(Member).filter_by(id=member_id).first()
        if not m: raise HTTPException(404, "Member not found")
        m.revoked = True; db.commit()
        return {"revoked": member_id}
    finally: db.close()


@router.post("/members/{member_id}/rotate")
def rotate_member(member_id: str, body: dict, _=Depends(require_owner)):
    db = SessionLocal()
    try:
        m = db.query(Member).filter_by(id=member_id).first()
        if not m:
            raise HTTPException(404, "Member not found")
        token = new_token("team")
        m.token_hash = hash_token(token)
        if body.get("reactivate"):
            m.revoked = False
        db.commit()
        return {"id": member_id, "token": token}
    finally:
        db.close()


@router.post("/sessions")
async def upload_session(request: Request, member=Depends(current_member)):
    raw = await request.body()
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, "Transcript exceeds 20 MB limit")
    try:
        body = json.loads(raw)
        session_id = str(body["session_id"])
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", session_id):
            raise ValueError("invalid session_id")
        transcript = body["transcript"]
        if not isinstance(transcript, str):
            raise ValueError("transcript must be JSONL text")
        events = [json.loads(line) for line in transcript.splitlines() if line.strip()]
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(422, f"Invalid session payload: {exc}")
    from app.memory.redact import redact
    safe = redact(transcript)
    if not safe.strip():
        raise HTTPException(422, "Transcript is empty")
    from app.memory.sessions import SessionCapture, summarize
    from app.memory.engine import memory_engine
    requests, files, title = [], [], ""
    for ev in events:
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "custom-title":
            title = ev.get("customTitle") or title
        msg = ev.get("message") or {}
        content = msg.get("content", [])
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if ev.get("type") == "user" and not ev.get("isMeta"):
            requests.extend(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        if ev.get("type") == "assistant":
            for block in content if isinstance(content, list) else []:
                if isinstance(block, dict) and block.get("type") == "tool_use" and block.get("name") in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                    path = (block.get("input") or {}).get("file_path")
                    if path:
                        files.append(path)
    hint = body.get("project") or {}
    db = SessionLocal()
    try:
        projects = db.query(Project).all()
        project = match_project(projects, hint.get("remote"), hint.get("name"))
        project_id = project.id if project else "team-inbox"
    finally:
        db.close()
    capture = SessionCapture(tool="claude-code", session_id=session_id, cwd=body.get("cwd"),
        title=title or (requests[0][:200] if requests else ""), requests=requests, files=files,
        final_message="", started_at=body.get("started_at"), ended_at=body.get("ended_at"))
    summary = summarize(capture)
    folder = settings.data_dir / "team" / member.id
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session_id}.jsonl"
    db = SessionLocal()
    try:
        row = db.query(TeamSession).filter_by(member_id=member.id, session_id=session_id).first()
        if row and len(safe.encode()) < row.transcript_size:
            return {"stored": False, "reason": "shorter transcript ignored", "session_id": session_id}
        path.write_text(safe, encoding="utf-8")
        if not row:
            row = TeamSession(member_id=member.id, session_id=session_id, project_id=project_id, transcript_path=str(path))
            db.add(row)
        row.project_id, row.title = project_id, capture.title
        row.started_at, row.ended_at = capture.started_at, capture.ended_at
        row.files, row.request_count = files, len(requests)
        row.transcript_size = len(safe.encode())
        row.updated_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()
    tag = f"team-session:{member.id}:{session_id}"
    from app.models import Memory
    db = SessionLocal()
    try:
        old = db.query(Memory).filter(Memory.tags.contains([tag]), Memory.superseded_by.is_(None)).first()
        old_id = old.id if old else None
    finally:
        db.close()
    memory_engine.save({"project_id": project_id, "memory_type": "conversation", "subject": capture.title or "Team session",
        "content": summary, "source": member.id, "visibility": "shared", "confidence": .8,
        "tags": ["session", "team-session", tag], "supersedes_id": old_id})
    return {"stored": True, "session_id": session_id, "project_id": project_id}


@router.get("/activity")
def activity(member: str = Query(default=None), project: str = Query(default=None), since: str = Query(default=None),
             _=Depends(require_owner)):
    db = SessionLocal()
    try:
        q = db.query(TeamSession)
        if member: q = q.filter(TeamSession.member_id == member)
        if project: q = q.filter(TeamSession.project_id == project)
        if since: q = q.filter(TeamSession.ended_at >= since)
        return [{"member_id": r.member_id, "session_id": r.session_id, "title": r.title, "project_id": r.project_id,
                 "started_at": r.started_at, "ended_at": r.ended_at, "files_edited": r.files,
                 "request_count": r.request_count} for r in q.order_by(TeamSession.ended_at.desc()).all()]
    finally: db.close()


@router.get("/sessions/{member_id}/{session_id}")
def get_session(member_id: str, session_id: str, _=Depends(require_owner)):
    db = SessionLocal()
    try:
        row = db.query(TeamSession).filter_by(member_id=member_id, session_id=session_id).first()
        if not row: raise HTTPException(404, "Session not found")
        from app.models import Memory
        memory = db.query(Memory).filter(Memory.source == member_id, Memory.tags.contains([f"team-session:{member_id}:{session_id}"])).order_by(Memory.created_at.desc()).first()
        try: transcript = Path(row.transcript_path).read_text(encoding="utf-8")
        except OSError: transcript = ""
        return {"summary": memory.content if memory else "", "transcript": transcript}
    finally: db.close()
