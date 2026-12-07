"""Run the scheduled CT.gov sync and refresh the static GitHub Pages data files."""
import asyncio
import json
from pathlib import Path

from app import database
from app.agents import AGENTS
from app.agents.base import FERTILITY_TERMS
from app.drugs import build_drug_data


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


def export_static_data(fetch_drug_info: bool = True) -> None:
    database.init_db()
    PUBLIC_DATA.mkdir(parents=True, exist_ok=True)
    trials = _all_trials()
    drugs = build_drug_data(trials, PUBLIC_DATA / "drug_enrichment.json", fetch=fetch_drug_info)
    _write_json(PUBLIC_DATA / "drugs.json", drugs)
    history = _all_history()
    runs = database.recent_sync_runs(limit=100)
    last_success = next((run for run in runs if run.get("completed_at") and not run.get("error")), None)
    _write_json(PUBLIC_DATA / "trials.json", trials)
    _write_json(PUBLIC_DATA / "history.json", history)
    _write_json(PUBLIC_DATA / "metadata.json", {
        "trial_count": len(trials),
        "history_count": len(history),
        "drug_count": len(drugs),
        "update_count": sum(1 for h in history if h.get("change_type") == "updated"),
        "added_count": sum(1 for h in history if h.get("change_type") != "updated"),
        "last_sync": last_success,
    })


async def sync_and_export() -> None:
    restore_static_state()
    agent_type = AGENTS["clinicaltrials.gov"]
    run_id = database.begin_sync(agent_type.registry_name, "scheduled")
    try:
        records = await agent_type().sync(FERTILITY_TERMS, start_year=2015, limit=1000)
        saved = database.upsert_trials(records)
        database.finish_sync(run_id, found=len(records), saved=saved)
        export_static_data()
        # Ensure all SQLite pages are back in the main database file before CI commits it.
        with database.db_session() as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        print(f"Sync completed: {len(records)} qualifying records, {saved} saved/updated.")
    except Exception as exc:
        database.finish_sync(run_id, error=str(exc))
        raise


if __name__ == "__main__":
    asyncio.run(sync_and_export())
