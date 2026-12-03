def current_member(authorization: Optional[str] = Header(default=None)):
    token = _bearer(authorization)
    if not token:
        raise HTTPException(status_code=401, detail="Member bearer token required")
    from app.db import SessionLocal
    from app.models import Member
    db = SessionLocal()
    try:
        member = db.query(Member).filter(Member.token_hash == hash_token(token), Member.revoked.is_(False)).first()
        if not member:
            raise HTTPException(status_code=401, detail="Invalid member token")
        member.last_seen_at = __import__("datetime").datetime.utcnow()
        db.commit()
        return member
    finally:
        db.close()


def require_project(p: Principal, project_id: str) -> None:
