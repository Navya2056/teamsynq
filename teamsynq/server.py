"""TEAMSYNQ server: members, session uploads and the owner's review API."""
import json
import re
from datetime import datetime, timezone
import fnmatch
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from sqlalchemy import func

from . import config
from .auth import (_bearer, current_member, end_dashboard_token, is_owner, member_for_token, new_login_code, new_token,
                   owner_token, redeem_login_code, require_owner, require_owner_key, token_hash)
from .db import Base, SessionLocal, engine, migrate
from .models import Member, Project, TeamSession
from .projects import match_project
from .redact import redact
from .summary import summarize
from .team import router as team_router

Base.metadata.create_all(engine)
migrate()
MAX_UPLOAD = 20 * 1024 * 1024
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,119}")
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
STATIC = Path(__file__).with_name("static")
# Reachable without a key: they hold no team data. The dashboard page signs in with a one-time code.
OPEN_PATHS = {"/health", "/", "/dashboard", "/dashboard/app.js", "/dashboard/app.css", "/api/v1/dashboard/login"}
PAGE_HEADERS = {"Content-Security-Policy": "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
                "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cache-Control": "no-store"}


def _utc_iso(value):
    """SQLite drops the time zone; stored times are UTC, so say so explicitly for browsers and other clients."""
    if not value:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def create_app(host: str = None, require_keys: bool = None) -> FastAPI:
    host = host or config.HOST
    require_keys = config.REQUIRE_KEYS if require_keys is None else require_keys
    owner_token()  # create the owner key on first start so the CLI can use it right away
    app = FastAPI(title="TEAMSYNQ")

    if host not in LOOPBACK or require_keys:
        # Reachable from the network (directly or through a tunnel): every request except /health needs the owner's or a member's key.
        @app.middleware("http")
        async def network_guard(request: Request, call_next):
            if request.url.path not in OPEN_PATHS:
                token = _bearer(request.headers.get("authorization", ""))
                if not token or (not is_owner(token) and not member_for_token(token)):
                    return JSONResponse({"detail": "Authentication required"}, status_code=401)
            return await call_next(request)

    @app.get("/health")
    def health():
        return {"status": "ok", "service": "teamsynq"}

    # ------------------------------------------------------------ dashboard
    @app.get("/")
    def root():
        return RedirectResponse("/dashboard")

    @app.get("/dashboard")
    def dashboard_page():
        return FileResponse(STATIC / "dashboard.html", media_type="text/html", headers=PAGE_HEADERS)

    @app.get("/dashboard/app.js")
    def dashboard_js():
        return FileResponse(STATIC / "app.js", media_type="text/javascript", headers=PAGE_HEADERS)

    @app.get("/dashboard/app.css")
    def dashboard_css():
        return FileResponse(STATIC / "app.css", media_type="text/css", headers=PAGE_HEADERS)

    @app.post("/api/v1/dashboard/code")
    def dashboard_code(_=Depends(require_owner_key)):
        return {"code": new_login_code()}

    @app.post("/api/v1/dashboard/login")
    def dashboard_login(body: dict):
        token = redeem_login_code(str((body or {}).get("code", "")))
        if not token:
            raise HTTPException(401, "This sign-in link has expired or was already used. Run `teamsynq.py dashboard` again.")
        return {"token": token}

    @app.post("/api/v1/dashboard/logout")
    def dashboard_logout(request: Request, _=Depends(require_owner)):
        end_dashboard_token(_bearer(request.headers.get("authorization", "")))
        return {"signed_out": True}

    # ------------------------------------------------------------ members
    @app.post("/api/v1/members")
    def add_member(body: dict, _=Depends(require_owner_key)):
        mid, name = str(body.get("id", "")), str(body.get("name", ""))
        if not ID_RE.fullmatch(mid) or not name.strip():
            raise HTTPException(422, "Valid member id and display name required")
        db = SessionLocal()
        try:
            if db.get(Member, mid):
                raise HTTPException(409, "Member already exists")
            token = new_token()
            db.add(Member(id=mid, display_name=name.strip()[:160], token_hash=token_hash(token)))
            db.commit()
            return {"id": mid, "token": token}
        finally:
            db.close()

    @app.get("/api/v1/members")
    def list_members(_=Depends(require_owner)):
        db = SessionLocal()
        try:
            return [{"id": m.id, "display_name": m.display_name, "revoked": bool(m.revoked),
                     "last_seen_at": _utc_iso(m.last_seen_at)}
                    for m in db.query(Member).order_by(Member.id)]
        finally:
            db.close()

    @app.post("/api/v1/members/{mid}/revoke")
    def revoke_member(mid: str, _=Depends(require_owner_key)):
        db = SessionLocal()
        try:
            m = db.get(Member, mid)
            if not m:
                raise HTTPException(404, "Member not found")
            m.revoked = True
            db.commit()
            return {"revoked": mid}
        finally:
            db.close()

    @app.post("/api/v1/members/{mid}/rotate")
    def rotate_member(mid: str, body: dict = None, _=Depends(require_owner_key)):
        db = SessionLocal()
        try:
            m = db.get(Member, mid)
            if not m:
                raise HTTPException(404, "Member not found")
            token = new_token()
            m.token_hash = token_hash(token)
            if (body or {}).get("reactivate"):
                m.revoked = False
            db.commit()
            return {"id": mid, "token": token, "revoked": bool(m.revoked)}
        finally:
            db.close()

    # ------------------------------------------------------------ projects
    @app.post("/api/v1/projects")
    def add_project(body: dict, _=Depends(require_owner_key)):
        pid, name = str(body.get("id", "")), str(body.get("name", "")).strip()
        if not ID_RE.fullmatch(pid) or not name:
            raise HTTPException(422, "Valid project id and name required")
        db = SessionLocal()
        try:
            if db.get(Project, pid):
                raise HTTPException(409, "Project already exists")
            db.add(Project(id=pid, name=name, remote=str(body.get("remote") or ""),
                           folder=str(body.get("folder") or "")))
            db.commit()
            return {"id": pid, "name": name}
        finally:
            db.close()

    @app.get("/api/v1/projects")
    def list_projects(_=Depends(require_owner)):
        db = SessionLocal()
        try:
            return [{"id": p.id, "name": p.name, "remote": p.remote, "folder": p.folder}
                    for p in db.query(Project).order_by(Project.id)]
        finally:
            db.close()

    @app.delete("/api/v1/projects/{pid}")
    def remove_project(pid: str, _=Depends(require_owner_key)):
        db = SessionLocal()
        try:
            p = db.get(Project, pid)
            if not p:
                raise HTTPException(404, "Project not found")
            db.delete(p)
            db.commit()
            return {"removed": pid}
        finally:
            db.close()

    # ------------------------------------------------------------ sessions
    @app.post("/api/v1/sessions")
    async def upload_session(request: Request, member=Depends(current_member)):
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_UPLOAD:
                    raise HTTPException(413, "Transcript exceeds 20 MB limit")
            except ValueError:
                pass
        chunks = bytearray()
        async for chunk in request.stream():
            chunks.extend(chunk)
            if len(chunks) > MAX_UPLOAD:
                raise HTTPException(413, "Transcript exceeds 20 MB limit")
        raw = bytes(chunks)
        if len(raw) > MAX_UPLOAD:
            raise HTTPException(413, "Transcript exceeds 20 MB limit")
        try:
            body = json.loads(raw)
            sid, transcript = str(body["session_id"]), body["transcript"]
            if not ID_RE.fullmatch(sid) or not isinstance(transcript, str):
                raise ValueError("invalid session_id or transcript")
            for line in transcript.splitlines():
                if line.strip():
                    json.loads(line)
        except (ValueError, KeyError, TypeError) as exc:
            raise HTTPException(422, f"Invalid session payload: {exc}")
        safe = redact(transcript)
        terms = [str(term).casefold() for term in (config.CONFIDENTIAL_TERMS or []) if str(term).strip()]
        if any(term in safe.casefold() for term in terms):
            raise HTTPException(422, f"Session {sid} contains a confidential term")
        if not safe.strip():
            raise HTTPException(422, "Transcript is empty")
        for line in safe.splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            content = (event.get("message") or {}).get("content", [])
            if isinstance(content, list):
                for block in content:
                    if (isinstance(block, dict) and block.get("type") == "tool_use"
                            and any(fnmatch.fnmatchcase(str(block.get("name", "")).casefold(), str(p).casefold())
                                    for p in config.WITHHOLD_TOOLS)
                            and block.get("input")):
                        raise HTTPException(422, f"Session {sid} contains withheld tool input")
        summary = summarize(safe)
        hint = body.get("project") or {}
        size = len(safe.encode())
        db = SessionLocal()
        try:
            project = match_project(db.query(Project).all(), hint.get("remote"), hint.get("name"), body.get("cwd"))
            row = db.query(TeamSession).filter_by(member_id=member.id, session_id=sid).first()
            if row and size <= row.transcript_size:
                return {"stored": False, "reason": "shorter transcript ignored", "session_id": sid}
            folder = config.DATA_DIR / "sessions" / member.id
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / f"{sid}.jsonl"
            path.write_text(safe, encoding="utf-8")
            if not row:
                row = TeamSession(member_id=member.id, session_id=sid, transcript_path=str(path))
                db.add(row)
            row.project_id = project.id if project else "inbox"
            row.title = summary["title"][:500]
            row.summary = json.dumps(summary)
            row.files = json.dumps(summary["files"])
            row.request_count = summary["request_count"]
            row.transcript_size = size
            def normalized(value):
                if not value:
                    return None
                parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                return parsed.astimezone(timezone.utc).isoformat(timespec="seconds")
            row.started_at = normalized(body.get("started_at") or summary["first_timestamp"])
            row.ended_at = normalized(body.get("ended_at") or summary["last_timestamp"])
            row.updated_at = datetime.now(timezone.utc)
            db.commit()
            return {"stored": True, "session_id": sid, "project_id": row.project_id}
        finally:
            db.close()

    @app.get("/api/v1/activity")
    def activity(member: str = None, project: str = None, since: str = None, _=Depends(require_owner)):
        db = SessionLocal()
        try:
            q = db.query(TeamSession)
            if member:
                q = q.filter(TeamSession.member_id == member)
            if project:
                q = q.filter(TeamSession.project_id == project)
            when = func.coalesce(TeamSession.ended_at, TeamSession.started_at)
            rows = q.order_by(when.desc()).all()
            if since:
                try:
                    cutoff = datetime.fromisoformat(since.replace("Z", "+00:00"))
                    if not cutoff.tzinfo:
                        cutoff = cutoff.replace(tzinfo=timezone.utc)
                    cutoff = cutoff.astimezone(timezone.utc)
                except ValueError:
                    raise HTTPException(422, "since must be an ISO timestamp")
                def session_time(value):
                    if not value:
                        return None
                    if isinstance(value, str):
                        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
                rows = [r for r in rows if (value := session_time(r.ended_at or r.started_at)) and value >= cutoff]
            return [{"member_id": r.member_id, "session_id": r.session_id, "project_id": r.project_id,
                     "title": r.title, "started_at": r.started_at, "ended_at": r.ended_at,
                     "files_edited": json.loads(r.files or "[]"), "request_count": r.request_count}
                    for r in rows]
        finally:
            db.close()

    @app.get("/api/v1/sessions/{mid}/{sid}")
    def session_detail(mid: str, sid: str, _=Depends(require_owner)):
        db = SessionLocal()
        try:
            r = db.query(TeamSession).filter_by(member_id=mid, session_id=sid).first()
            if not r:
                raise HTTPException(404, "Session not found")
            try:
                text = Path(r.transcript_path).read_text(encoding="utf-8")
            except OSError:
                text = ""
            return {"member_id": mid, "session_id": sid, "project_id": r.project_id,
                    "summary": json.loads(r.summary or "{}"), "transcript": text}
        finally:
            db.close()

    app.include_router(team_router)
    return app


app = create_app()
