"""Owner key (a file in the data folder) and per-member keys (stored only as hashes)."""
import hashlib
import secrets
from datetime import datetime, timezone

from fastapi import Header, HTTPException

from . import config
from .db import SessionLocal
from .models import Member


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


def owner_token() -> str:
    p = config.DATA_DIR / "owner.token"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(new_token(), encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


def _bearer(authorization: str) -> str:
    return authorization[7:].strip() if (authorization or "").lower().startswith("bearer ") else ""


def require_owner(authorization: str = Header(default="")):
    token = _bearer(authorization)
    if not token or not secrets.compare_digest(token, owner_token()):
        raise HTTPException(401, "Owner authentication required")


def member_for_token(token: str):
    """Active member for a key, or None. Revoked members never match."""
    if not token:
        return None
    db = SessionLocal()
    try:
        m = db.query(Member).filter(Member.token_hash == token_hash(token), Member.revoked.is_(False)).first()
        if m:
            m.last_seen_at = datetime.now(timezone.utc)
            db.commit()
            db.refresh(m)
            db.expunge(m)
        return m
    finally:
        db.close()


def current_member(authorization: str = Header(default="")):
    m = member_for_token(_bearer(authorization))
    if not m:
        raise HTTPException(401, "Member authentication required")
    return m
