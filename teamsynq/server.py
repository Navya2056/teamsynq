import json, re
from datetime import datetime
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, Request
from .config import DATA_DIR, HOST
from .db import Base, engine, SessionLocal
from .models import Member, Project, TeamSession
from .auth import require_owner, current_member, new_token, token_hash
from .redact import redact
from .summary import summarize
from .projects import match_project

Base.metadata.create_all(engine)
app=FastAPI()
MAX_UPLOAD=20*1024*1024
@app.middleware("http")
async def network_guard(request, call_next):
    if HOST not in ("127.0.0.1","localhost","::1") and request.url.path!="/health":
        from .auth import owner_token
        if request.headers.get("authorization")!="Bearer "+owner_token():
            return __import__("starlette.responses").responses.JSONResponse({"detail":"Authentication required"},status_code=401)
    return await call_next(request)
@app.get("/health")
def health(): return {"status":"ok"}
@app.post("/api/v1/members")
def add_member(body:dict,_=Depends(require_owner)):
    mid,name=str(body.get("id","")),str(body.get("name",""))
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}",mid) or not name.strip(): raise HTTPException(422,"Valid member id and display name required")
    db=SessionLocal()
    try:
        if db.get(Member,mid): raise HTTPException(409,"Member already exists")
        token=new_token(); db.add(Member(id=mid,display_name=name[:160],token_hash=token_hash(token))); db.commit()
        return {"id":mid,"token":token}
    finally: db.close()
@app.get("/api/v1/members")
def list_members(_=Depends(require_owner)):
    db=SessionLocal()
    try: return [{"id":m.id,"display_name":m.display_name,"revoked":m.revoked} for m in db.query(Member).order_by(Member.id)]
    finally: db.close()
@app.post("/api/v1/members/{mid}/revoke")
def revoke(mid,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        m=db.get(Member,mid)
        if not m: raise HTTPException(404,"Member not found")
        m.revoked=True; db.commit(); return {"revoked":mid}
    finally: db.close()
@app.post("/api/v1/members/{mid}/rotate")
def rotate(mid,body:dict,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        m=db.get(Member,mid)
        if not m: raise HTTPException(404,"Member not found")
        t=new_token(); m.token_hash=token_hash(t)
        if body.get("reactivate"): m.revoked=False
        db.commit(); return {"id":mid,"token":t}
    finally: db.close()
@app.post("/api/v1/projects")
def project_add(body:dict,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        if db.get(Project,str(body.get("id",""))): raise HTTPException(409,"Project exists")
        p=Project(id=body["id"],name=body["name"],remote=body.get("remote",""),folder=body.get("folder","")); db.add(p); db.commit()
        return {"id":p.id,"name":p.name}
    finally: db.close()
@app.get("/api/v1/projects")
def project_list(_=Depends(require_owner)):
    db=SessionLocal()
    try: return [{"id":p.id,"name":p.name,"remote":p.remote,"folder":p.folder} for p in db.query(Project)]
    finally: db.close()
@app.delete("/api/v1/projects/{pid}")
def project_remove(pid,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        p=db.get(Project,pid)
        if not p: raise HTTPException(404,"Project not found")
        db.delete(p); db.commit(); return {"removed":pid}
    finally: db.close()
@app.post("/api/v1/sessions")
async def upload(request:Request,member=Depends(current_member)):
    raw=await request.body()
    if len(raw)>MAX_UPLOAD: raise HTTPException(413,"Transcript exceeds 20 MB limit")
    try:
        body=json.loads(raw); sid=str(body["session_id"]); transcript=body["transcript"]
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}",sid) or not isinstance(transcript,str): raise ValueError()
        events=[json.loads(l) for l in transcript.splitlines() if l.strip()]
    except Exception: raise HTTPException(422,"Invalid session payload")
    safe=redact(transcript)
    if not safe.strip(): raise HTTPException(422,"Transcript is empty")
    summary=summarize(safe); hint=body.get("project") or {}; db=SessionLocal()
    try:
        project=match_project(db.query(Project).all(),hint.get("remote"),hint.get("name")); pid=project.id if project else "inbox"
        folder=DATA_DIR/"sessions"/member.id; folder.mkdir(parents=True,exist_ok=True); path=folder/(sid+".jsonl")
        row=db.query(TeamSession).filter_by(member_id=member.id,session_id=sid).first()
        if row and len(safe.encode())<row.transcript_size: return {"stored":False,"reason":"shorter transcript ignored","session_id":sid}
        path.write_text(safe,encoding="utf-8")
        if not row: row=TeamSession(member_id=member.id,session_id=sid,transcript_path=str(path)); db.add(row)
        row.project_id=pid; row.title=summary["title"]; row.summary=json.dumps(summary); row.files=json.dumps(summary["files"]); row.request_count=summary["request_count"]; row.transcript_size=len(safe.encode()); row.started_at=body.get("started_at"); row.ended_at=body.get("ended_at"); row.updated_at=datetime.utcnow(); db.commit()
        return {"stored":True,"session_id":sid,"project_id":pid}
    finally: db.close()
@app.get("/api/v1/activity")
def activity(member:str=None,project:str=None,since:str=None,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        q=db.query(TeamSession)
        if member:q=q.filter_by(member_id=member)
        if project:q=q.filter_by(project_id=project)
        if since:q=q.filter(TeamSession.ended_at>=since)
        return [{"member_id":r.member_id,"session_id":r.session_id,"title":r.title,"project_id":r.project_id,"started_at":r.started_at,"ended_at":r.ended_at,"files_edited":json.loads(r.files or "[]"),"request_count":r.request_count} for r in q.order_by(TeamSession.ended_at.desc())]
    finally: db.close()
@app.get("/api/v1/sessions/{mid}/{sid}")
def detail(mid,sid,_=Depends(require_owner)):
    db=SessionLocal()
    try:
        r=db.query(TeamSession).filter_by(member_id=mid,session_id=sid).first()
        if not r: raise HTTPException(404,"Session not found")
        try: text=Path(r.transcript_path).read_text(encoding="utf-8")
        except OSError: text=""
        return {"summary":r.summary,"transcript":text}
    finally: db.close()
