"""SQLite persistence for traces and their steps."""
import json
import os
import sqlite3
import threading
import time
from pathlib import Path

DB_PATH = Path(os.getenv("AGENTTRACE_DB", Path(__file__).resolve().parents[1] / "agenttrace.db"))
_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init() -> None:
    with _conn() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS traces (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                status TEXT NOT NULL,
                started REAL NOT NULL,
                ended REAL,
                meta TEXT NOT NULL DEFAULT '{}'
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ingest_keys (
                id TEXT PRIMARY KEY,
                key_hash TEXT NOT NULL UNIQUE,
                label TEXT NOT NULL DEFAULT '',
                created REAL NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trace_id TEXT NOT NULL,
                idx INTEGER NOT NULL,
                type TEXT NOT NULL,
                name TEXT NOT NULL,
                model TEXT,
                input TEXT,
                output TEXT,
                tokens_in INTEGER NOT NULL DEFAULT 0,
                tokens_out INTEGER NOT NULL DEFAULT 0,
                cost REAL NOT NULL DEFAULT 0,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'ok',
                ts REAL NOT NULL
            )
        """)


def create_trace(trace_id: str, name: str, meta: dict | None = None) -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO traces (id, name, status, started, meta) VALUES (?, ?, 'running', ?, ?)",
            (trace_id, name, time.time(), json.dumps(meta or {})),
        )


def upsert_trace(trace_id: str, name: str, status: str, started: float,
                 ended: float | None, meta: dict | None = None) -> None:
    """Create or update a trace from the ingest API (batches arrive incrementally)."""
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO traces (id, name, status, started, ended, meta)"
            " VALUES (?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(id) DO UPDATE SET"
            "   name = excluded.name,"
            # batches may arrive out of order — a terminal status never regresses to running
            "   status = CASE WHEN traces.status IN ('completed', 'failed')"
            "                  AND excluded.status = 'running'"
            "             THEN traces.status ELSE excluded.status END,"
            "   ended = COALESCE(excluded.ended, traces.ended)",
            (trace_id, name, status, started, ended, json.dumps(meta or {})),
        )


def step_count(trace_id: str) -> int:
    with _conn() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM steps WHERE trace_id = ?", (trace_id,)
        ).fetchone()[0]


def add_ingest_key(key_id: str, key_hash: str, label: str = "") -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO ingest_keys (id, key_hash, label, created) VALUES (?, ?, ?, ?)",
            (key_id, key_hash, label, time.time()),
        )


def ingest_key_valid(key_hash: str) -> bool:
    with _conn() as conn:
        return conn.execute(
            "SELECT 1 FROM ingest_keys WHERE key_hash = ?", (key_hash,)
        ).fetchone() is not None


def finish_trace(trace_id: str, status: str) -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "UPDATE traces SET status = ?, ended = ? WHERE id = ?",
            (status, time.time(), trace_id),
        )


def add_step(trace_id: str, idx: int, **f) -> None:
    with _lock, _conn() as conn:
        conn.execute(
            "INSERT INTO steps (trace_id, idx, type, name, model, input, output,"
            " tokens_in, tokens_out, cost, latency_ms, status, ts)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                trace_id, idx, f["type"], f["name"], f.get("model"),
                f.get("input"), f.get("output"),
                f.get("tokens_in", 0), f.get("tokens_out", 0), f.get("cost", 0.0),
                f.get("latency_ms", 0), f.get("status", "ok"), time.time(),
            ),
        )


_AGG = (
    "SELECT COUNT(*) AS steps, COALESCE(SUM(tokens_in + tokens_out), 0) AS tokens,"
    " COALESCE(SUM(cost), 0) AS cost, COALESCE(SUM(latency_ms), 0) AS latency_ms,"
    " SUM(CASE WHEN status = 'error' THEN 1 ELSE 0 END) AS errors"
    " FROM steps WHERE trace_id = ?"
)


def list_traces(limit: int = 50) -> list[dict]:
    with _conn() as conn:
        traces = conn.execute(
            "SELECT * FROM traces ORDER BY started DESC LIMIT ?", (limit,)
        ).fetchall()
        out = []
        for t in traces:
            agg = conn.execute(_AGG, (t["id"],)).fetchone()
            out.append({**dict(t), "meta": json.loads(t["meta"]), **dict(agg)})
    return out


def get_trace(trace_id: str) -> dict | None:
    with _conn() as conn:
        t = conn.execute("SELECT * FROM traces WHERE id = ?", (trace_id,)).fetchone()
        if not t:
            return None
        agg = conn.execute(_AGG, (trace_id,)).fetchone()
        steps = conn.execute(
            "SELECT * FROM steps WHERE trace_id = ? ORDER BY idx", (trace_id,)
        ).fetchall()
    return {**dict(t), "meta": json.loads(t["meta"]), **dict(agg), "trace_steps": [dict(s) for s in steps]}


def reset() -> None:
    with _lock, _conn() as conn:
        conn.execute("DELETE FROM steps")
        conn.execute("DELETE FROM traces")
