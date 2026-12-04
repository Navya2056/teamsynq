"""Team workspace used by each teammate's Claude: introductions, messages, the task board, approvals and reports.

Members act as themselves (their own key). The owner can read everything (for the dashboard) but does not post:
the owner joins the team as a member like everyone else. Text that looks confidential is refused (see confidential.py).
"""
import json
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Header, HTTPException

from .auth import _bearer, is_owner, member_for_token, require_owner_key
from . import config
from .confidential import check
from .db import SessionLocal
from .models import Intro, Member, Message, Project, Setting, ShareRequest, Task, TeamSession

router = APIRouter(prefix="/api/v1")
TASK_STATUSES = ("open", "in_progress", "blocked", "done")
KINDS = ("data", "permission")
LIMIT = 4000


class Actor:
    def __init__(self, member=None):
        self.member = member

    @property
    def owner(self) -> bool:
        return self.member is None

    @property
    def id(self) -> str:
        return self.member.id if self.member else "owner"


def actor(authorization: str = Header(default="")) -> Actor:
    token = _bearer(authorization)
    if is_owner(token):
        return Actor()
    m = member_for_token(token)
    if not m:
        raise HTTPException(401, "Authentication required")
    return Actor(m)


def member_only(a: Actor = Depends(actor)) -> Actor:
    if a.owner:
        raise HTTPException(403, "Use a teammate key: the owner reads the team workspace but does not post in it")
    return a


def iso(value):
    if not value:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).isoformat()


def text(body: dict, key: str, required=False, limit=LIMIT) -> str:
    value = str((body or {}).get(key) or "").strip()
    if required and not value:
        raise HTTPException(422, f"'{key}' is required")
    if len(value) > limit:
        raise HTTPException(422, f"'{key}' is too long (max {limit} characters)")
    return value


def active_ids(db) -> set:
    return {m.id for m in db.query(Member).filter(Member.revoked.is_(False))}


def team_project(db):
    s = db.get(Setting, "team_project")
    p = db.get(Project, s.value) if s and s.value else None
    return {"id": p.id, "name": p.name, "folder": p.folder} if p else None


# ------------------------------------------------------------------ rows → dicts
def intro_dict(i, names):
    return {"member_id": i.member_id, "name": names.get(i.member_id, i.member_id), "role": i.role, "work": i.work,
            "can_help": i.can_help, "access": i.access, "updated_at": iso(i.updated_at)}


def message_dict(m, me=None):
    read = json.loads(m.read_by or "[]")
    return {"id": m.id, "from": m.sender, "to": m.recipient, "body": m.body, "reply_to": m.reply_to,
            "task_id": m.task_id, "created_at": iso(m.created_at), **({"read": me in read} if me else {})}


def task_dict(t):
    return {"id": t.id, "title": t.title, "detail": t.detail, "created_by": t.created_by, "assignee": t.assignee,
            "status": t.status, "report": t.report, "created_at": iso(t.created_at), "updated_at": iso(t.updated_at),
            "done_at": iso(t.done_at)}


def request_dict(r):
    return {"id": r.id, "from": r.requester, "to": r.approver, "kind": r.kind, "what": r.what, "why": r.why,
            "task_id": r.task_id, "status": r.status, "note": r.note, "round": r.round or 1,
            "created_at": iso(r.created_at), "decided_at": iso(r.decided_at),
            "history": json.loads(r.history or "[]")}


def add_history(r, by, action, body="", **extra):
    h = json.loads(r.history or "[]")
    h.append({"at": iso(datetime.now(timezone.utc)), "by": by, "action": action, "text": body, **extra})
    r.history = json.dumps(h)


# ------------------------------------------------------------------ overview
@router.get("/team/overview")
def overview(a: Actor = Depends(actor)):
    """Everything a Claude needs at the start of a session: who is on the team and what is waiting for it."""
    db = SessionLocal()
    try:
        members = db.query(Member).filter(Member.revoked.is_(False)).order_by(Member.id).all()
        names = {m.id: m.display_name for m in members}
        intros = {i.member_id: intro_dict(i, names) for i in db.query(Intro)}
        out = {"you": None if a.owner else {"id": a.id, "name": a.member.display_name},
               "team_project": team_project(db),
               "team": [{"id": m.id, "name": m.display_name, "introduced": m.id in intros,
                         **({k: intros[m.id][k] for k in ("role", "work", "can_help", "access")} if m.id in intros else {})}
                        for m in members]}
        if not a.owner:
            msgs = db.query(Message).filter(Message.recipient.in_([a.id, "all"]), Message.sender != a.id).all()
            out["unread_messages"] = sum(1 for m in msgs if a.id not in json.loads(m.read_by or "[]"))
            out["my_open_tasks"] = [task_dict(t) for t in db.query(Task).filter(
                Task.assignee == a.id, Task.status != "done").order_by(Task.id)]
            out["unassigned_tasks"] = db.query(Task).filter(Task.assignee.is_(None), Task.status != "done").count()
            out["approvals_waiting_for_me"] = [request_dict(r) for r in db.query(ShareRequest).filter(
                ShareRequest.approver == a.id, ShareRequest.status == "pending").order_by(ShareRequest.id)]
            out["changes_requested_of_me"] = [request_dict(r) for r in db.query(ShareRequest).filter(
                ShareRequest.requester == a.id, ShareRequest.status == "changes_requested").order_by(ShareRequest.id)]
            out["my_requests_decided_recently"] = [request_dict(r) for r in db.query(ShareRequest).filter(
                ShareRequest.requester == a.id, ShareRequest.status.in_(("approved", "denied"))).order_by(
                ShareRequest.decided_at.desc()).limit(10)]
            out["introduced"] = a.id in intros
        return out
    finally:
        db.close()


@router.put("/team/project")
def set_team_project(body: dict, _=Depends(require_owner_key)):
    db = SessionLocal()
    try:
        pid = text(body, "id")
        if pid and not db.get(Project, pid):
            raise HTTPException(404, "Project not found; add it first with `teamsynq.py project add`")
        s = db.get(Setting, "team_project") or Setting(key="team_project")
        s.value = pid
        db.merge(s)
        db.commit()
        return {"team_project": team_project(db)}
    finally:
        db.close()


# ------------------------------------------------------------------ introductions
@router.put("/team/intro")
def introduce(body: dict, a: Actor = Depends(member_only)):
    fields = {k: text(body, k, required=k in ("role", "work"), limit=1500) for k in ("role", "work", "can_help", "access")}
    check(*fields.values())
    db = SessionLocal()
    try:
        i = db.get(Intro, a.id) or Intro(member_id=a.id)
        for k, v in fields.items():
            setattr(i, k, v)
        i.updated_at = datetime.now(timezone.utc)
        db.merge(i)
        db.commit()
        return {"saved": True}
    finally:
        db.close()


@router.get("/team/intros")
def intros(a: Actor = Depends(actor)):
    db = SessionLocal()
    try:
        names = {m.id: m.display_name for m in db.query(Member)}
        return [intro_dict(i, names) for i in db.query(Intro).order_by(Intro.member_id)]
    finally:
        db.close()


# ------------------------------------------------------------------ messages
@router.post("/team/messages")
def send_message(body: dict, a: Actor = Depends(member_only)):
    to, msg = text(body, "to", required=True, limit=120), text(body, "body", required=True)
    check(msg)
    db = SessionLocal()
    try:
        if to != "all" and to not in active_ids(db):
            raise HTTPException(404, f"No active teammate '{to}'. Use a member id from team_overview, or 'all'.")
        m = Message(sender=a.id, recipient=to, body=msg, reply_to=body.get("reply_to"), task_id=body.get("task_id"),
                    read_by=json.dumps([a.id]))
        db.add(m)
        db.commit()
        return {"sent": True, "id": m.id}
    finally:
        db.close()


@router.get("/team/messages")
def read_messages(unread_only: bool = False, mark_read: bool = True, limit: int = 50, a: Actor = Depends(actor)):
    db = SessionLocal()
    try:
        q = db.query(Message)
        if not a.owner:
            q = q.filter((Message.recipient.in_([a.id, "all"])) | (Message.sender == a.id))
        rows = q.order_by(Message.id.desc()).limit(max(1, min(limit, 500))).all()
        if a.owner:
            return [message_dict(m) for m in rows]
        out = [message_dict(m, a.id) for m in rows]
        if unread_only:
            out = [m for m in out if not m["read"]]
        if mark_read:
            for m in rows:
                read = json.loads(m.read_by or "[]")
                if a.id not in read:
                    m.read_by = json.dumps(read + [a.id])
            db.commit()
        return out
    finally:
        db.close()


# ------------------------------------------------------------------ tasks
@router.post("/team/tasks")
def create_task(body: dict, a: Actor = Depends(member_only)):
    title, detail = text(body, "title", required=True, limit=300), text(body, "detail")
    assignee = text(body, "assignee", limit=120) or None
    check(title, detail)
    db = SessionLocal()
    try:
        if assignee and assignee not in active_ids(db):
            raise HTTPException(404, f"No active teammate '{assignee}'")
        t = Task(title=title, detail=detail, created_by=a.id, assignee=assignee)
        db.add(t)
        db.commit()
        return task_dict(t)
    finally:
        db.close()


@router.get("/team/tasks")
def list_tasks(assignee: str = None, status: str = None, a: Actor = Depends(actor)):
    db = SessionLocal()
    try:
        q = db.query(Task)
        if assignee:
            q = q.filter(Task.assignee == (a.id if assignee == "me" else assignee))
        if status:
            q = q.filter(Task.status == status)
        return [task_dict(t) for t in q.order_by(Task.id)]
    finally:
        db.close()


@router.patch("/team/tasks/{task_id}")
def update_task(task_id: int, body: dict, a: Actor = Depends(member_only)):
    db = SessionLocal()
    try:
        t = db.get(Task, task_id)
        if not t:
            raise HTTPException(404, "Task not found")
        status, report = text(body, "status", limit=20), text(body, "report")
        assignee = body.get("assignee", "__keep__")
        title, detail = text(body, "title", limit=300), text(body, "detail")
        check(report, title, detail)
        mine, made = t.assignee == a.id, t.created_by == a.id
        if assignee != "__keep__":
            assignee = (str(assignee).strip() or None) if assignee is not None else None
            take = assignee == a.id and t.assignee is None
            if not (made or take or (mine and assignee is None)):
                raise HTTPException(403, "Only the task's creator can reassign it; anyone can take an unassigned task")
            if assignee and assignee not in active_ids(db):
                raise HTTPException(404, f"No active teammate '{assignee}'")
            t.assignee = assignee
            mine = t.assignee == a.id
        if (status or report) and not mine:
            raise HTTPException(403, "Only the person the task is assigned to can update its status or report")
        if (title or detail) and not made:
            raise HTTPException(403, "Only the task's creator can change its title or detail")
        if status:
            if status not in TASK_STATUSES:
                raise HTTPException(422, "status must be one of " + ", ".join(TASK_STATUSES))
            if status == "done" and not (report or t.report):
                raise HTTPException(422, "Add a short report of what was done before marking the task done")
            t.status = status
            t.done_at = datetime.now(timezone.utc) if status == "done" else None
        if report:
            t.report = report
        if title:
            t.title = title
        if detail:
            t.detail = detail
        t.updated_at = datetime.now(timezone.utc)
        db.commit()
        return task_dict(t)
    finally:
        db.close()


# ------------------------------------------------------------------ approvals
@router.post("/team/requests")
def request_approval(body: dict, a: Actor = Depends(member_only)):
    to, kind = text(body, "to", required=True, limit=120), text(body, "kind", limit=20) or "data"
    what, why = text(body, "what", required=True, limit=1500), text(body, "why", limit=1500)
    if kind not in KINDS:
        raise HTTPException(422, "kind must be 'data' (use their work or files) or 'permission' (act for them)")
    check(what, why)
    db = SessionLocal()
    try:
        if to == a.id or to not in active_ids(db):
            raise HTTPException(404, f"No other active teammate '{to}'")
        r = ShareRequest(requester=a.id, approver=to, kind=kind, what=what, why=why, task_id=body.get("task_id"),
                         round=1, history="[]")
        add_history(r, a.id, "asked", what, why=why)
        db.add(r)
        db.commit()
        return request_dict(r)
    finally:
        db.close()


@router.get("/team/requests")
def list_requests(box: str = "all", status: str = None, a: Actor = Depends(actor)):
    db = SessionLocal()
    try:
        q = db.query(ShareRequest)
        if not a.owner:
            if box == "inbox":
                q = q.filter(ShareRequest.approver == a.id)
            elif box == "outbox":
                q = q.filter(ShareRequest.requester == a.id)
            else:
                q = q.filter((ShareRequest.approver == a.id) | (ShareRequest.requester == a.id))
        if status:
            q = q.filter(ShareRequest.status == status)
        return [request_dict(r) for r in q.order_by(ShareRequest.id.desc())]
    finally:
        db.close()


DECISIONS = {"approve": "approved", "deny": "denied", "changes": "changes_requested"}


@router.post("/team/requests/{request_id}/decide")
def decide(request_id: int, body: dict, a: Actor = Depends(member_only)):
    """The asked teammate approves, denies, or asks for changes (note = what to change). Only they can decide."""
    decision, note = text(body, "decision", required=True, limit=20), text(body, "note", limit=1500)
    if decision not in DECISIONS:
        raise HTTPException(422, "decision must be 'approve', 'deny' or 'changes'")
    if decision == "changes" and not note:
        raise HTTPException(422, "Say what needs to change in 'note'")
    check(note)
    db = SessionLocal()
    try:
        r = db.get(ShareRequest, request_id)
        if not r:
            raise HTTPException(404, "Request not found")
        if r.approver != a.id:
            raise HTTPException(403, "Only the teammate who was asked can decide this request")
        if r.status != "pending":
            raise HTTPException(409, "Waiting for the requester's changes" if r.status == "changes_requested"
                                else f"Already {r.status}")
        expected_status = r.status
        changed = db.query(ShareRequest).filter(
            ShareRequest.id == request_id, ShareRequest.status == expected_status
        ).update({"status": DECISIONS[decision], "note": note, "decided_at": datetime.now(timezone.utc)},
                 synchronize_session=False)
        if not changed:
            db.rollback()
            raise HTTPException(409, "Waiting for the requester's changes" if expected_status == "changes_requested"
                                else f"Already {expected_status}")
        r.status, r.note, r.decided_at = DECISIONS[decision], note, datetime.now(timezone.utc)
        extra = {}
        if decision == "changes" and body.get("make_task"):
            t = Task(title=f"Changes asked for request #{r.id}", detail=note, created_by=a.id,
                     assignee=r.requester, status="open")
            db.add(t)
            db.flush()
            extra["task_id"] = t.id
            r.task_id = r.task_id or t.id
        add_history(r, a.id, DECISIONS[decision], note, **extra)
        db.commit()
        return {**request_dict(r), **({"changes_task_id": extra["task_id"]} if extra else {})}
    finally:
        db.close()


@router.post("/team/requests/{request_id}/revise")
def revise(request_id: int, body: dict, a: Actor = Depends(member_only)):
    """The requester sends a revised version after changes were asked for; it goes back to the same teammate."""
    changes = text(body, "changes", required=True, limit=1500)
    what, why = text(body, "what", limit=1500), text(body, "why", limit=1500)
    check(changes, what, why)
    db = SessionLocal()
    try:
        r = db.get(ShareRequest, request_id)
        if not r:
            raise HTTPException(404, "Request not found")
        if r.requester != a.id:
            raise HTTPException(403, "Only the teammate who asked can revise this request")
        if r.status != "changes_requested":
            raise HTTPException(409, "No changes were asked for" if r.status == "pending" else f"Already {r.status}")
        expected_status = r.status
        new_what, new_why = what or r.what, why or r.why
        new_round = (r.round or 1) + 1
        changed = db.query(ShareRequest).filter(
            ShareRequest.id == request_id, ShareRequest.status == expected_status
        ).update({"what": new_what, "why": new_why, "status": "pending", "note": "",
                  "decided_at": None, "round": new_round}, synchronize_session=False)
        if not changed:
            db.rollback()
            raise HTTPException(409, "No changes were asked for" if expected_status == "pending"
                                else f"Already {expected_status}")
        r.what, r.why = new_what, new_why
        r.status, r.note, r.decided_at, r.round = "pending", "", None, new_round
        add_history(r, a.id, "revised", changes, what=r.what, round=r.round)
        db.commit()
        return request_dict(r)
    finally:
        db.close()


# ------------------------------------------------------------------ reports
def _report_timezone():
    try:
        ZoneInfo(config.TIMEZONE)
        return config.TIMEZONE
    except (ZoneInfoNotFoundError, TypeError):
        return "UTC"


def _window(period: str, date: str = None):
    try:
        zone = ZoneInfo(_report_timezone())
    except ZoneInfoNotFoundError:
        zone = ZoneInfo("UTC")
    try:
        day = datetime.fromisoformat(date).date() if date else datetime.now(zone).date()
    except ValueError:
        raise HTTPException(422, "date must look like 2026-12-04")
    if period == "day":
        start = datetime(day.year, day.month, day.day, tzinfo=zone)
        return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)
    if period == "week":
        monday = day - timedelta(days=day.weekday())
        start = datetime(monday.year, monday.month, monday.day, tzinfo=zone)
        return start.astimezone(timezone.utc), (start + timedelta(days=7)).astimezone(timezone.utc)
    raise HTTPException(422, "period must be 'day' or 'week'")


def _in(value, start, end) -> bool:
    if not value:
        return False
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return False
    if not value.tzinfo:
        value = value.replace(tzinfo=timezone.utc)
    return start <= value < end


@router.get("/reports")
def report(period: str = "day", date: str = None, a: Actor = Depends(actor)):
    """Who did what in a day or week (UTC): sessions, tasks finished with their reports, messages and approvals."""
    start, end = _window(period, date)
    db = SessionLocal()
    try:
        members = db.query(Member).order_by(Member.id).all()
        sessions = [s for s in db.query(TeamSession) if _in(s.ended_at or s.started_at, start, end)]
        tasks = db.query(Task).all()
        msgs = [m for m in db.query(Message) if _in(m.created_at, start, end)]
        reqs = db.query(ShareRequest).all()
        people = []
        for m in members:
            mine = [s for s in sessions if s.member_id == m.id]
            done = [t for t in tasks if t.assignee == m.id and t.status == "done" and _in(t.done_at, start, end)]
            doing = [t for t in tasks if t.assignee == m.id and t.status in ("in_progress", "blocked")]
            sent = [x for x in msgs if x.sender == m.id]
            if not (mine or done or doing or sent) and m.revoked:
                continue
            people.append({
                "member_id": m.id, "name": m.display_name, "sessions": len(mine),
                "requests": sum(s.request_count or 0 for s in mine),
                "files_edited": len({f for s in mine for f in json.loads(s.files or "[]")}),
                "session_titles": [s.title for s in mine][:10],
                "tasks_done": [{"id": t.id, "title": t.title, "report": t.report} for t in done],
                "tasks_in_progress": [{"id": t.id, "title": t.title, "status": t.status, "report": t.report} for t in doing],
                "messages_sent": len(sent)})
        return {
            "period": period, "start": start.isoformat(), "end": end.isoformat(),
            "timezone": _report_timezone(),
            "team_project": team_project(db),
            "totals": {
                "sessions": len(sessions), "messages": len(msgs),
                "tasks_created": sum(1 for t in tasks if _in(t.created_at, start, end)),
                "tasks_done": sum(1 for t in tasks if t.status == "done" and _in(t.done_at, start, end)),
                "tasks_open": sum(1 for t in tasks if t.status != "done"),
                "tasks_blocked": sum(1 for t in tasks if t.status == "blocked"),
                "approvals_requested": sum(1 for r in reqs if _in(r.created_at, start, end)),
                "approvals_decided": sum(1 for r in reqs if _in(r.decided_at, start, end)),
                "approvals_pending": sum(1 for r in reqs if r.status == "pending"),
                "approvals_waiting_on_changes": sum(1 for r in reqs if r.status == "changes_requested")},
            "people": people,
            "blocked": [task_dict(t) for t in tasks if t.status == "blocked"],
            "pending_approvals": [request_dict(r) for r in reqs if r.status == "pending"],
            "waiting_on_changes": [request_dict(r) for r in reqs if r.status == "changes_requested"]}
    finally:
        db.close()
