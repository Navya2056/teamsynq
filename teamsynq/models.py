from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from .db import Base

class Member(Base):
    __tablename__ = "members"
    id = Column(String, primary_key=True)
    display_name = Column(String, nullable=False)
    token_hash = Column(String, nullable=False)
    revoked = Column(Boolean, default=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
    last_seen_at = Column(DateTime)

class Project(Base):
    __tablename__ = "projects"
    id = Column(String, primary_key=True)
    name = Column(String, nullable=False)
    remote = Column(String, default="")
    folder = Column(String, default="")

class TeamSession(Base):
    __tablename__ = "team_sessions"
    id = Column(Integer, primary_key=True)
    member_id = Column(String, nullable=False)
    session_id = Column(String, nullable=False)
    project_id = Column(String, default="inbox")
    transcript_path = Column(String, nullable=False)
    title = Column(String, default="")
    summary = Column(Text, default="")
    files = Column(Text, default="[]")
    request_count = Column(Integer, default=0)
    transcript_size = Column(Integer, default=0)
    started_at = Column(String)
    ended_at = Column(String)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))
