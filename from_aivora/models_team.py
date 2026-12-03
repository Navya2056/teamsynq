class Member(Base):
    __tablename__ = "team_members"

    id = Column(String(120), primary_key=True)
    display_name = Column(String(160), nullable=False)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    revoked = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_now)
    last_seen_at = Column(DateTime, nullable=True)


class TeamSession(Base):
    __tablename__ = "team_sessions"

    id = Column(String(36), primary_key=True, default=_uuid)
    member_id = Column(String(120), nullable=False, index=True)
    session_id = Column(String(120), nullable=False)
    project_id = Column(String(120), nullable=False, index=True)
    title = Column(String(500), nullable=False, default="")
    started_at = Column(String(80), nullable=True)
    ended_at = Column(String(80), nullable=True)
    files = Column(JSON, nullable=False, default=list)
    request_count = Column(Integer, nullable=False, default=0)
    transcript_path = Column(Text, nullable=False)
    transcript_size = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime, nullable=False, default=_now)


class Memory(Base):
