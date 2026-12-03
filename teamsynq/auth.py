import hashlib, secrets
from fastapi import Header, HTTPException
from .config import DATA_DIR
from .db import SessionLocal
from .models import Member

def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()
def new_token(): return secrets.token_urlsafe(32)
def owner_token():
    p = DATA_DIR / "owner.token"
    if not p.exists(): p.write_text(new_token(), encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()
def require_owner(authorization: str = Header(default="")):
    if authorization != "Bearer " + owner_token(): raise HTTPException(401, "Owner authentication required")
def current_member(authorization: str = Header(default="")):
    token = authorization.removeprefix("Bearer ")
    db=SessionLocal()
    try:
        m=next((x for x in db.query(Member).all() if secrets.compare_digest(x.token_hash, token_hash(token))), None)
        if not m or m.revoked: raise HTTPException(401, "Member authentication required")
        return m
    finally: db.close()
