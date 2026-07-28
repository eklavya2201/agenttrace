"""Data access layer on SQLAlchemy. Schema migrations live in backend/alembic/."""
import json
import time

from sqlalchemy import case, delete, func, select

from . import db
from .db import LEGACY_PROJECT, IngestKey, Project, Session, Step, Trace, User


def init() -> None:
    db.migrate()


# --- users & projects ---

def create_user(user_id: str, email: str, pw_hash: str) -> bool:
    """Returns False if the email is already registered."""
    with Session.begin() as s:
        if s.execute(select(User.id).where(User.email == email)).first():
            return False
        s.add(User(id=user_id, email=email, pw_hash=pw_hash, created=time.time()))
    return True


def get_user_by_email(email: str) -> dict | None:
    with Session() as s:
        u = s.execute(select(User).where(User.email == email)).scalar_one_or_none()
        return {"id": u.id, "email": u.email, "pw_hash": u.pw_hash} if u else None


def create_project(project_id: str, user_id: str, name: str,
                   retention_days: int | None = None) -> None:
    with Session.begin() as s:
        s.add(Project(id=project_id, user_id=user_id, name=name,
                      retention_days=retention_days, created=time.time()))


def _project_dict(p: Project) -> dict:
    return {"id": p.id, "name": p.name, "retention_days": p.retention_days,
            "created": p.created, "user_id": p.user_id}


def list_projects(user_id: str) -> list[dict]:
    with Session() as s:
        rows = s.execute(select(Project).where(Project.user_id == user_id)
                         .order_by(Project.created)).scalars()
        return [_project_dict(p) for p in rows]


def get_project(project_id: str) -> dict | None:
    with Session() as s:
        p = s.get(Project, project_id)
        return _project_dict(p) if p else None


def update_project(project_id: str, name: str | None,
                   retention_days: int | None, set_retention: bool) -> None:
    with Session.begin() as s:
        p = s.get(Project, project_id)
        if name is not None:
            p.name = name
        if set_retention:
            p.retention_days = retention_days


# --- ingest keys ---

def add_ingest_key(key_id: str, key_hash: str, label: str = "",
                   project_id: str = LEGACY_PROJECT) -> None:
    with Session.begin() as s:
        s.add(IngestKey(id=key_id, key_hash=key_hash, label=label,
                        created=time.time(), project_id=project_id))


def ingest_key_project(key_hash: str) -> str | None:
    """The project a key ingests into, or None if the key is unknown/revoked."""
    with Session() as s:
        return s.execute(
            select(IngestKey.project_id).where(IngestKey.key_hash == key_hash)
        ).scalar_one_or_none()


def list_keys(project_id: str) -> list[dict]:
    with Session() as s:
        rows = s.execute(select(IngestKey).where(IngestKey.project_id == project_id)
                         .order_by(IngestKey.created)).scalars()
        return [{"id": k.id, "label": k.label, "created": k.created} for k in rows]


def revoke_key(project_id: str, key_id: str) -> bool:
    with Session.begin() as s:
        return s.execute(
            delete(IngestKey).where(IngestKey.id == key_id,
                                    IngestKey.project_id == project_id)
        ).rowcount > 0


# --- traces & steps ---

def create_trace(trace_id: str, name: str, meta: dict | None = None,
                 project_id: str = LEGACY_PROJECT) -> None:
    with Session.begin() as s:
        s.add(Trace(id=trace_id, name=name, status="running", started=time.time(),
                    meta=json.dumps(meta or {}), project_id=project_id))


def upsert_trace(trace_id: str, name: str, status: str, started: float,
                 ended: float | None, meta: dict | None = None,
                 project_id: str = LEGACY_PROJECT) -> None:
    """Create or update a trace from the ingest API (batches arrive incrementally).

    Raises PermissionError if the trace id already belongs to another project.
    """
    with Session.begin() as s:
        t = s.get(Trace, trace_id)
        if t is None:
            s.add(Trace(id=trace_id, name=name, status=status, started=started,
                        ended=ended, meta=json.dumps(meta or {}), project_id=project_id))
            return
        if t.project_id != project_id:
            raise PermissionError("trace belongs to another project")
        t.name = name
        # batches may arrive out of order — a terminal status never regresses to running
        if not (t.status in ("completed", "failed") and status == "running"):
            t.status = status
        if ended is not None:
            t.ended = ended


def step_count(trace_id: str) -> int:
    with Session() as s:
        return s.execute(select(func.count(Step.id))
                         .where(Step.trace_id == trace_id)).scalar_one()


def finish_trace(trace_id: str, status: str) -> None:
    with Session.begin() as s:
        t = s.get(Trace, trace_id)
        t.status = status
        t.ended = time.time()


def add_step(trace_id: str, idx: int, **f) -> None:
    with Session.begin() as s:
        s.add(Step(
            trace_id=trace_id, idx=idx, type=f["type"], name=f["name"],
            model=f.get("model"), input=f.get("input"), output=f.get("output"),
            tokens_in=f.get("tokens_in", 0), tokens_out=f.get("tokens_out", 0),
            cost=f.get("cost", 0.0), latency_ms=f.get("latency_ms", 0),
            status=f.get("status", "ok"), ts=time.time(),
        ))


_AGG = select(
    func.count(Step.id).label("steps"),
    func.coalesce(func.sum(Step.tokens_in + Step.tokens_out), 0).label("tokens"),
    func.coalesce(func.sum(Step.cost), 0.0).label("cost"),
    func.coalesce(func.sum(Step.latency_ms), 0).label("latency_ms"),
    func.coalesce(func.sum(case((Step.status == "error", 1), else_=0)), 0).label("errors"),
)


def _trace_dict(s, t: Trace) -> dict:
    agg = s.execute(_AGG.where(Step.trace_id == t.id)).one()
    return {
        "id": t.id, "name": t.name, "status": t.status, "started": t.started,
        "ended": t.ended, "meta": json.loads(t.meta), "project_id": t.project_id,
        **agg._mapping,
    }


def prune_expired(project_id: str) -> None:
    """Enforce the project's retention policy (no-op when retention is unset)."""
    with Session.begin() as s:
        p = s.get(Project, project_id)
        if not p or not p.retention_days:
            return
        cutoff = time.time() - p.retention_days * 86400
        expired = s.execute(select(Trace.id).where(
            Trace.project_id == project_id, Trace.started < cutoff)).scalars().all()
        if expired:
            s.execute(delete(Step).where(Step.trace_id.in_(expired)))
            s.execute(delete(Trace).where(Trace.id.in_(expired)))


def list_traces(project_id: str = LEGACY_PROJECT, limit: int = 50) -> list[dict]:
    prune_expired(project_id)
    with Session() as s:
        traces = s.execute(select(Trace).where(Trace.project_id == project_id)
                           .order_by(Trace.started.desc()).limit(limit)).scalars()
        return [_trace_dict(s, t) for t in traces]


def get_trace(trace_id: str) -> dict | None:
    with Session() as s:
        t = s.get(Trace, trace_id)
        if not t:
            return None
        steps = s.execute(select(Step).where(Step.trace_id == trace_id)
                          .order_by(Step.idx)).scalars()
        return {
            **_trace_dict(s, t),
            "trace_steps": [{c.name: getattr(st, c.name) for c in Step.__table__.columns}
                            for st in steps],
        }


def reset_project(project_id: str) -> None:
    with Session.begin() as s:
        ids = select(Trace.id).where(Trace.project_id == project_id)
        s.execute(delete(Step).where(Step.trace_id.in_(ids)))
        s.execute(delete(Trace).where(Trace.project_id == project_id))


def reset() -> None:
    """Clear the public demo data (legacy project only)."""
    reset_project(LEGACY_PROJECT)


def wipe() -> None:
    """Test helper: empty every table except the migration-created legacy project."""
    with Session.begin() as s:
        s.execute(delete(Step))
        s.execute(delete(Trace))
        s.execute(delete(IngestKey))
        s.execute(delete(Project).where(Project.id != LEGACY_PROJECT))
        s.execute(delete(User))
