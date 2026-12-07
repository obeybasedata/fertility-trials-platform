"""Run the scheduled CT.gov sync and refresh the static GitHub Pages data files."""
import asyncio
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from app import database
from app.agents import AGENTS
from app.agents.base import FERTILITY_TERMS
from app.drugs import build_drug_data
from app.health import build_health


PUBLIC_DATA = Path(__file__).resolve().parents[2] / "frontend" / "public" / "data"


def _all_trials() -> list[dict]:
    items: list[dict] = []
    offset = 0
    while True:
        page, total = database.list_trials(limit=200, offset=offset)
        items.extend(page)
        offset += len(page)
        if not page or offset >= total:
            return items


def _all_history() -> list[dict]:
    items: list[dict] = []
    offset = 0
    while True:
        page, total = database.list_history(limit=200, offset=offset)
        items.extend(page)
        offset += len(page)
        if not page or offset >= total:
            return items


def _write_json(path: Path, payload: object) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def restore_static_state() -> None:
    """Rebuild the ephemeral Actions database from the last published JSON state."""
    database.init_db()
    trial_file = PUBLIC_DATA / "trials.json"
    if database.count_trials() or not trial_file.exists():
        return

    trials = json.loads(trial_file.read_text(encoding="utf-8"))
    for trial in trials:  # website-only fields, rebuilt on every export
        trial.pop("drug_ids", None)
        trial.pop("intervention_drug_ids", None)
    for offset in range(0, len(trials), 200):
        database.upsert_trials(trials[offset:offset + 200])

    history_file = PUBLIC_DATA / "history.json"
    history = json.loads(history_file.read_text(encoding="utf-8")) if history_file.exists() else []
    if history:
        with database.db_session() as conn:
            conn.execute("DELETE FROM trial_history")
            for item in history:
                conn.execute("""
                    INSERT INTO trial_history
                    (id,registry,registry_id,title,sponsor,change_type,changed_fields_json,
                     previous_json,current_json,detected_at,source_last_updated)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?)
                """, (
                    item.get("id"), item.get("registry", ""), item.get("registry_id", ""),
                    item.get("title", ""), item.get("sponsor", ""), item.get("change_type", "updated"),
                    json.dumps(item.get("changed_fields", []), ensure_ascii=False),
                    json.dumps(item.get("previous"), ensure_ascii=False) if item.get("previous") is not None else None,
                    json.dumps(item.get("current", {}), ensure_ascii=False), item.get("detected_at", ""),
                    item.get("source_last_updated"),
                ))


def _previous_runs() -> list[dict]:
    """Run log carried between GitHub Actions runs (each run starts with an empty database)."""
    for name in ("health.json",):
        path = PUBLIC_DATA / name
        if path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8")).get("runs", [])
            except ValueError:
                pass
    return []


def export_static_data(fetch_drug_info: bool = True, run: dict | None = None) -> dict:
    database.init_db()
    PUBLIC_DATA.mkdir(parents=True, exist_ok=True)
    trials = _all_trials()
    drugs = build_drug_data(trials, PUBLIC_DATA / "drug_enrichment.json", fetch=fetch_drug_info)
    history = _all_history()
    runs = ([run] if run else []) + _previous_runs()
    last_success = next((r for r in runs if r.get("completed_at") and not r.get("error")), None)
    _write_json(PUBLIC_DATA / "drugs.json", drugs)
    _write_json(PUBLIC_DATA / "trials.json", trials)
    _write_json(PUBLIC_DATA / "history.json", history)
    _write_json(PUBLIC_DATA / "metadata.json", {
        "trial_count": len(trials),
        "history_count": len(history),
        "drug_count": len(drugs),
        "update_count": sum(1 for h in history if h.get("change_type") == "updated"),
        "added_count": sum(1 for h in history if h.get("change_type") != "updated"),
        "last_sync": last_success,
        "last_run": runs[0] if runs else None,
    })
    health = build_health(trials, history, drugs, runs, PUBLIC_DATA)
    (PUBLIC_DATA / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Health: {health['overall']} {health['summary']}")
    return health


async def sync_and_export() -> None:
    """Sync, then always publish the data and a health report.

    If the registry sync fails, the previous data is republished with the error recorded in
    health.json, and a marker file makes the workflow's last step fail so GitHub notifies the owner.
    """
    restore_static_state()
    agent_type = AGENTS["clinicaltrials.gov"]
    started = datetime.now(timezone.utc)
    run: dict = {"registry": agent_type.registry_name, "trigger_type": os.getenv("SYNC_TRIGGER", "scheduled"),
                 "started_at": started.isoformat(), "completed_at": None, "found": 0, "saved": 0,
                 "new": 0, "updated": 0, "duration_s": 0, "error": None}
    try:
        records = await agent_type().sync(FERTILITY_TERMS, start_year=2015, limit=1000)
        saved = database.upsert_trials(records)
        with database.db_session() as conn:
            counts = dict(conn.execute(
                "SELECT change_type, COUNT(*) FROM trial_history WHERE detected_at >= ? GROUP BY change_type",
                (started.isoformat(),)).fetchall())
        run.update(found=len(records), saved=saved, new=counts.get("first_seen", 0) + counts.get("baseline", 0),
                   updated=counts.get("updated", 0))
        print(f"Sync completed: {len(records)} qualifying records, {run['new']} new, {run['updated']} updated.")
    except Exception as exc:  # keep publishing; report the failure instead
        run["error"] = f"{type(exc).__name__}: {exc}"[:500]
        print(f"Sync FAILED: {run['error']}")
        Path(os.getenv("SYNC_FAILED_MARKER", "/tmp/sync_failed")).write_text(run["error"], encoding="utf-8")
    finished = datetime.now(timezone.utc)
    run["completed_at"] = finished.isoformat()
    run["duration_s"] = round((finished - started).total_seconds(), 1)
    export_static_data(fetch_drug_info=os.getenv("SKIP_DRUG_INFO") != "1", run=run)


if __name__ == "__main__":
    asyncio.run(sync_and_export())
