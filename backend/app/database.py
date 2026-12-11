"""SQLite persistence for trials, version history, and sync runs."""
import json

from app.history_diff import compute_diff
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator
from datetime import datetime, timezone

DB_PATH = Path(os.environ.get(
    "FERTILITY_TRIALS_DB_PATH",
    str(Path(__file__).resolve().parents[1] / "data" / "trials.sqlite3"),
))


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=45)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trials (
                registry TEXT NOT NULL, registry_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT '',
                sponsor TEXT NOT NULL DEFAULT '', sponsor_type TEXT NOT NULL DEFAULT 'unknown',
                conditions_json TEXT NOT NULL DEFAULT '[]', interventions_json TEXT NOT NULL DEFAULT '[]',
                phase_json TEXT NOT NULL DEFAULT '[]', study_type TEXT NOT NULL DEFAULT '',
                start_date TEXT, completion_date TEXT, first_posted TEXT, last_updated TEXT,
                country_names_json TEXT NOT NULL DEFAULT '[]', source_url TEXT NOT NULL DEFAULT '',
                retrieved_at TEXT NOT NULL DEFAULT '', raw_json TEXT NOT NULL DEFAULT '{}',
                PRIMARY KEY (registry, registry_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trials_sponsor ON trials(sponsor)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trials_status ON trials(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_trials_first_posted ON trials(first_posted)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS trial_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                registry TEXT NOT NULL, registry_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '', sponsor TEXT NOT NULL DEFAULT '',
                change_type TEXT NOT NULL, changed_fields_json TEXT NOT NULL DEFAULT '[]',
                previous_json TEXT, current_json TEXT NOT NULL,
                detected_at TEXT NOT NULL, source_last_updated TEXT
            )
        """)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(trial_history)")}
        if "diff_json" not in cols:  # readable list of changed fields; snapshots are no longer published
            conn.execute("ALTER TABLE trial_history ADD COLUMN diff_json TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_trial ON trial_history(registry, registry_id, id DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_history_detected ON trial_history(detected_at DESC)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                registry TEXT NOT NULL, trigger_type TEXT NOT NULL,
                started_at TEXT NOT NULL, completed_at TEXT,
                found INTEGER DEFAULT 0, saved INTEGER DEFAULT 0,
                error TEXT
            )
        """)


def _serialize_trial(t: Any) -> dict[str, Any]:
    d = t.model_dump() if hasattr(t, "model_dump") else dict(t)
    # JSON-safe, stable snapshot of all normalized fields and the complete source payload.
    return json.loads(json.dumps(d, ensure_ascii=False, sort_keys=True, default=str))


def _normalized_columns(d: dict[str, Any]) -> tuple:
    return (
        d.get("registry", ""), d.get("registry_id", ""), d.get("title", ""),
        d.get("status", ""), d.get("sponsor", ""), d.get("sponsor_type", "unknown"),
        json.dumps(d.get("conditions", []), ensure_ascii=False),
        json.dumps(d.get("interventions", []), ensure_ascii=False),
        json.dumps(d.get("phase", []), ensure_ascii=False), d.get("study_type", ""),
        d.get("start_date"), d.get("completion_date"), d.get("first_posted"),
        d.get("last_updated"), json.dumps(d.get("country_names", []), ensure_ascii=False),
        d.get("source_url", ""), d.get("retrieved_at", ""),
        json.dumps(d.get("raw", {}), ensure_ascii=False, sort_keys=True),
    )



def _source_diff_paths(old: Any, new: Any, prefix: str = "") -> list[str]:
    """Return changed JSON paths from the original registry payload."""
    if isinstance(old, dict) and isinstance(new, dict):
        paths = []
        for key in sorted(set(old) | set(new)):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in old or key not in new:
                paths.append(path)
            else:
                paths.extend(_source_diff_paths(old[key], new[key], path))
        return paths
    if old != new:
        return [prefix or "source_record"]
    return []

def upsert_trials(trials: list[Any]) -> int:
    init_db()
    if not trials:
        return 0
    saved = 0
    now = datetime.now(timezone.utc).isoformat()
    with db_session() as conn:
        for t in trials:
            d = _serialize_trial(t)
            registry, registry_id = d.get("registry", ""), d.get("registry_id", "")
            if not registry_id:
                continue
            oldrow = conn.execute(
                "SELECT * FROM trials WHERE registry=? AND registry_id=?",
                (registry, registry_id)
            ).fetchone()
            new_snapshot = json.dumps(d, ensure_ascii=False, sort_keys=True)
            if oldrow:
                old = _decode(oldrow)
                old_snapshot = json.dumps(old, ensure_ascii=False, sort_keys=True)
                # Ignore retrieval timestamp: it changes on every sync but isn't a source update.
                compare_keys = [k for k in d.keys() if k not in {"retrieved_at"}]
                changed = [k for k in compare_keys if k != "raw"
                           and json.dumps(d.get(k), ensure_ascii=False, sort_keys=True, default=str)
                           != json.dumps(old.get(k), ensure_ascii=False, sort_keys=True, default=str)]
                raw_paths = _source_diff_paths(old.get("raw", {}), d.get("raw", {}))
                changed.extend([f"source.{path}" for path in raw_paths])
                old_size = len(json.dumps(old.get("raw") or {}, ensure_ascii=False))
                new_size = len(json.dumps(d.get("raw") or {}, ensure_ascii=False))
                if changed and old_size > 2000 and new_size < 0.6 * old_size:
                    # The registry returned a much smaller record than last time (a page that did not load
                    # fully). Keep the saved version instead of logging a change that would flip back tomorrow.
                    print(f"  {registry_id}: registry returned an incomplete record ({new_size} vs {old_size} bytes); kept the saved version")
                    continue
                if changed and not compute_diff(old, d):
                    changed = []  # only bookkeeping or formatting differs: nothing a reader would call a change
                if changed:
                    conn.execute("""
                        INSERT INTO trial_history
                        (registry,registry_id,title,sponsor,change_type,changed_fields_json,
                         previous_json,current_json,detected_at,source_last_updated)
                        VALUES (?,?,?,?,?,?,?,?,?,?)
                    """, (registry, registry_id, d.get("title", ""), d.get("sponsor", ""),
                          "updated", json.dumps(changed), old_snapshot, new_snapshot, now,
                          d.get("last_updated")))
                else:
                    history_exists = conn.execute(
                        "SELECT 1 FROM trial_history WHERE registry=? AND registry_id=? LIMIT 1",
                        (registry, registry_id)
                    ).fetchone()
                    if not history_exists:
                        conn.execute("""
                            INSERT INTO trial_history
                            (registry,registry_id,title,sponsor,change_type,changed_fields_json,
                             previous_json,current_json,detected_at,source_last_updated)
                            VALUES (?,?,?,?,?,?,?,?,?,?)
                        """, (registry, registry_id, d.get("title", ""), d.get("sponsor", ""),
                              "baseline", "[]", old_snapshot, new_snapshot, now, d.get("last_updated")))
            else:
                changed = [k for k in d.keys() if k not in {"retrieved_at"}]
                conn.execute("""
                    INSERT INTO trial_history
                    (registry,registry_id,title,sponsor,change_type,changed_fields_json,
                     previous_json,current_json,detected_at,source_last_updated)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                """, (registry, registry_id, d.get("title", ""), d.get("sponsor", ""),
                      "first_seen", json.dumps(changed), None, new_snapshot, now,
                      d.get("last_updated")))
            cols = _normalized_columns(d)
            conn.execute("""
                INSERT INTO trials (
                    registry,registry_id,title,status,sponsor,sponsor_type,conditions_json,
                    interventions_json,phase_json,study_type,start_date,completion_date,
                    first_posted,last_updated,country_names_json,source_url,retrieved_at,raw_json
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(registry,registry_id) DO UPDATE SET
                    title=excluded.title,status=excluded.status,sponsor=excluded.sponsor,
                    sponsor_type=excluded.sponsor_type,conditions_json=excluded.conditions_json,
                    interventions_json=excluded.interventions_json,phase_json=excluded.phase_json,
                    study_type=excluded.study_type,start_date=excluded.start_date,
                    completion_date=excluded.completion_date,first_posted=excluded.first_posted,
                    last_updated=excluded.last_updated,country_names_json=excluded.country_names_json,
                    source_url=excluded.source_url,retrieved_at=excluded.retrieved_at,raw_json=excluded.raw_json
            """, cols)
            saved += 1
    return saved


def _decode(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    for column, field in [
        ("conditions_json", "conditions"), ("interventions_json", "interventions"),
        ("phase_json", "phase"), ("country_names_json", "country_names"), ("raw_json", "raw"),
    ]:
        d[field] = json.loads(d.pop(column) or ("{}" if field == "raw" else "[]"))
    return d


def list_trials(q: str = "", registry: str = "", status: str = "", phase: str = "",
                industry_only: bool = False, sponsor: str = "", limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
    init_db()
    clauses, params = [], []
    if registry:
        clauses.append("registry = ?"); params.append(registry)
    if status:
        clauses.append("status = ?"); params.append(status)
    if phase:
        clauses.append("phase_json LIKE ?"); params.append(f"%{phase}%")
    if industry_only:
        clauses.append("UPPER(sponsor_type) = 'INDUSTRY'")
    if sponsor:
        clauses.append("sponsor LIKE ?"); params.append(f"%{sponsor}%")
    if q:
        pattern = f"%{q}%"
        clauses.append("(registry_id LIKE ? OR title LIKE ? OR sponsor LIKE ? OR conditions_json LIKE ? OR interventions_json LIKE ?)")
        params.extend([pattern] * 5)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with db_session() as conn:
        total = conn.execute("SELECT COUNT(*) FROM trials" + where, params).fetchone()[0]
        rows = conn.execute("SELECT * FROM trials" + where + " ORDER BY COALESCE(first_posted,'') DESC, registry_id LIMIT ? OFFSET ?",
                            params + [limit, offset]).fetchall()
    return [_decode(r) for r in rows], total


def get_trial(registry_id: str) -> dict | None:
    init_db()
    with db_session() as conn:
        row = conn.execute("SELECT * FROM trials WHERE registry_id = ? LIMIT 1", (registry_id,)).fetchone()
    return _decode(row) if row else None


def count_trials() -> int:
    init_db()
    with db_session() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM trials").fetchone()[0])


def list_sponsors(registry: str = "") -> list[str]:
    init_db()
    with db_session() as conn:
        if registry:
            rows = conn.execute("SELECT DISTINCT sponsor FROM trials WHERE sponsor<>'' AND registry=? ORDER BY sponsor COLLATE NOCASE", (registry,)).fetchall()
        else:
            rows = conn.execute("SELECT DISTINCT sponsor FROM trials WHERE sponsor<>'' ORDER BY sponsor COLLATE NOCASE").fetchall()
    return [r[0] for r in rows]


def list_history(q: str = "", sponsor: str = "", registry: str = "", change_type: str = "",
                 limit: int = 100, offset: int = 0) -> tuple[list[dict], int]:
    init_db()
    clauses, params = [], []
    if q:
        pat = f"%{q}%"
        clauses.append("(registry_id LIKE ? OR title LIKE ? OR sponsor LIKE ?)")
        params.extend([pat, pat, pat])
    if sponsor:
        clauses.append("sponsor LIKE ?"); params.append(f"%{sponsor}%")
    if registry:
        clauses.append("registry = ?"); params.append(registry)
    if change_type:
        clauses.append("change_type = ?"); params.append(change_type)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with db_session() as conn:
        total = conn.execute("SELECT COUNT(*) FROM trial_history" + where, params).fetchone()[0]
        rows = conn.execute("SELECT * FROM trial_history" + where + " ORDER BY id DESC LIMIT ? OFFSET ?",
                            params + [limit, offset]).fetchall()
    out = []
    for row in rows:
        d = dict(row)
        d["changed_fields"] = json.loads(d.pop("changed_fields_json") or "[]")
        d["previous"] = json.loads(d.pop("previous_json")) if d.get("previous_json") else None
        d["current"] = json.loads(d.pop("current_json") or "{}")
        d["diff"] = json.loads(d.pop("diff_json")) if d.get("diff_json") else None
        out.append(d)
    return out, total


def get_trial_history(registry_id: str, limit: int = 200) -> list[dict]:
    items, _ = list_history(q=registry_id, limit=limit, offset=0)
    return [x for x in items if x["registry_id"] == registry_id]


def begin_sync(registry: str, trigger_type: str) -> int:
    init_db()
    with db_session() as conn:
        cur = conn.execute("INSERT INTO sync_runs(registry,trigger_type,started_at) VALUES (?,?,?)",
                           (registry, trigger_type, datetime.now(timezone.utc).isoformat()))
        return int(cur.lastrowid)


def finish_sync(run_id: int, found: int = 0, saved: int = 0, error: str | None = None) -> None:
    with db_session() as conn:
        conn.execute("UPDATE sync_runs SET completed_at=?,found=?,saved=?,error=? WHERE id=?",
                     (datetime.now(timezone.utc).isoformat(), found, saved, error, run_id))


def recent_sync_runs(limit: int = 20) -> list[dict]:
    init_db()
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]
