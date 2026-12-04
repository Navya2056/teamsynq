"""Owner key (a file in the data folder) and per-member keys (stored only as hashes)."""
import hashlib
import os
import secrets
import time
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
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(p.parent, 0o700)
        except OSError:
            pass
        fd = os.open(p, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as token_file:
            token_file.write(new_token())
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return p.read_text(encoding="utf-8").strip()


def _bearer(authorization: str) -> str:
    return authorization[7:].strip() if (authorization or "").lower().startswith("bearer ") else ""


# Dashboard sign-in, kept in memory only (a server restart signs the browser out):
# the CLI, holding the owner key, asks for a one-time code; the browser swaps it for a short-lived dashboard token.
LOGIN_CODE_SECONDS = 120
DASHBOARD_TOKEN_SECONDS = 12 * 3600
_login_codes: dict = {}
_dashboard_tokens: dict = {}


def _prune(store: dict) -> None:
    now = time.time()
    for k in [k for k, exp in store.items() if exp < now]:
        store.pop(k, None)


def new_login_code() -> str:
    _prune(_login_codes)
    code = secrets.token_urlsafe(24)
    _login_codes[code] = time.time() + LOGIN_CODE_SECONDS
    return code


def redeem_login_code(code: str):
    """Swap a one-time code for a dashboard token; None if the code is unknown, used or expired."""
    _prune(_login_codes)
    if not code or _login_codes.pop(code, None) is None:
        return None
    _prune(_dashboard_tokens)
    token = secrets.token_urlsafe(32)
    _dashboard_tokens[token] = time.time() + DASHBOARD_TOKEN_SECONDS
    return token


def end_dashboard_token(token: str) -> None:
    _dashboard_tokens.pop(token, None)


def is_owner(token: str) -> bool:
    if not token:
        return False
    if secrets.compare_digest(token, owner_token()):
        return True
    exp = _dashboard_tokens.get(token)
    return bool(exp and exp >= time.time())


def require_owner(authorization: str = Header(default="")):
    if not is_owner(_bearer(authorization)):
        raise HTTPException(401, "Owner authentication required")


def require_owner_key(authorization: str = Header(default="")):
    if not secrets.compare_digest(_bearer(authorization), owner_token()):
        raise HTTPException(403, "Owner key required")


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
