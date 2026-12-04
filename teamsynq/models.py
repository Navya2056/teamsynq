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

def _now():
    return datetime.now(timezone.utc)

class Setting(Base):
    """Small key/value settings, e.g. the team's current project."""
    __tablename__ = "settings"
    key = Column(String, primary_key=True)
    value = Column(Text, default="")

class Intro(Base):
    """What a teammate's Claude says about its person: their work, how they can help, what access they have."""
    __tablename__ = "intros"
    member_id = Column(String, primary_key=True)
    role = Column(Text, default="")
    work = Column(Text, default="")
    can_help = Column(Text, default="")
    access = Column(Text, default="")
    updated_at = Column(DateTime, default=_now)

class Message(Base):
    """A message between teammates' Claudes; recipient is a member id or "all"."""
    __tablename__ = "messages"
    id = Column(Integer, primary_key=True)
    sender = Column(String, nullable=False)
    recipient = Column(String, nullable=False)
    body = Column(Text, nullable=False)
    reply_to = Column(Integer)
    task_id = Column(Integer)
    created_at = Column(DateTime, default=_now)
    read_by = Column(Text, default="[]")

class Task(Base):
    """A piece of the team project, split out by a Claude and reported on when done."""
    __tablename__ = "tasks"
    id = Column(Integer, primary_key=True)
    title = Column(Text, nullable=False)
    detail = Column(Text, default="")
    created_by = Column(String, nullable=False)
    assignee = Column(String)
    status = Column(String, default="open")
    report = Column(Text, default="")
    created_at = Column(DateTime, default=_now)
    updated_at = Column(DateTime, default=_now)
    done_at = Column(DateTime)

class ShareRequest(Base):
    """A request to use another teammate's data or to act with their permission; only that teammate decides."""
    __tablename__ = "share_requests"
    id = Column(Integer, primary_key=True)
    requester = Column(String, nullable=False)
    approver = Column(String, nullable=False)
    kind = Column(String, default="data")
    what = Column(Text, nullable=False)
    why = Column(Text, default="")
    task_id = Column(Integer)
    status = Column(String, default="pending")  # pending, changes_requested, approved, denied
    note = Column(Text, default="")
    created_at = Column(DateTime, default=_now)
    decided_at = Column(DateTime)
    round = Column(Integer, default=1)  # goes up each time the requester sends a revised version
    history = Column(Text, default="[]")  # JSON list of {at, by, action, text}: the whole back-and-forth
