from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from app.agents import AGENTS
from app.agents.base import FERTILITY_TERMS
from app import database
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta
import asyncio
import csv
import io
import logging
import hmac
import os
import threading

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("fertility-trials")
app = FastAPI(title="Fertility Clinical Trials API", version="0.4.0")
allowed_origins = ["http://localhost:3000", "http://127.0.0.1:3000"]
allowed_origins.extend(
    origin.strip().rstrip("/")
    for origin in os.getenv("FRONTEND_ORIGINS", "").split(",")
    if origin.strip()
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

scheduler = BackgroundScheduler(timezone=ZoneInfo("Asia/Kolkata"))
sync_lock = threading.Lock()


async def _collect_and_save(registry: str, limit: int = 1000, start_year: int = 2015,
                            trigger_type: str = "manual") -> dict:
    agent_type = AGENTS.get(registry.lower())
    if not agent_type:
        raise ValueError(f"Registry agent not implemented: {registry}")
    if not sync_lock.acquire(blocking=False):
        raise RuntimeError("A registry sync is already running. Please wait for it to finish.")
    run_id = database.begin_sync(agent_type.registry_name, trigger_type)
    try:
        agent = agent_type()
        records = await agent.sync(FERTILITY_TERMS, start_year=start_year, limit=limit)
        saved = database.upsert_trials(records)
        database.finish_sync(run_id, found=len(records), saved=saved)
        logger.info("%s sync (%s) completed: found=%s saved=%s", registry, trigger_type, len(records), saved)
        return {"registry": agent.registry_name, "found": len(records), "accepted": len(records),
                "rejected": 0, "saved": saved, "database_total": database.count_trials(), "errors": []}
    except Exception as exc:
        database.finish_sync(run_id, error=str(exc))
        logger.exception("Registry sync failed for %s", registry)
        raise
    finally:
        sync_lock.release()


def daily_ctgov_sync():
    """Runs at 00:00 Asia/Kolkata while the backend process is running."""
    try:
        asyncio.run(_collect_and_save("clinicaltrials.gov", limit=1000, start_year=2015,
                                      trigger_type="scheduled"))
    except Exception as exc:
        logger.error("Scheduled ClinicalTrials.gov sync failed: %s", exc)


def daily_europe_sync():
    """Runs the combined CTIS + legacy EudraCT sync at 00:30 Asia/Kolkata."""
    try:
        asyncio.run(_collect_and_save("europe", limit=1000, start_year=2015,
                                      trigger_type="scheduled"))
    except Exception as exc:
        logger.error("Scheduled Europe registry sync failed: %s", exc)


@app.on_event("startup")
def startup():
    database.init_db()
    if not scheduler.running:
        ist = ZoneInfo("Asia/Kolkata")
        scheduler.add_job(
            daily_ctgov_sync,
            CronTrigger(hour=0, minute=0, timezone=ist),
            id="daily_ctgov_sync", replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=86400,
        )
        scheduler.add_job(
            daily_europe_sync,
            CronTrigger(hour=0, minute=30, timezone=ist),
            id="daily_europe_sync", replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=86400,
        )
        scheduler.start()
        logger.info("ClinicalTrials.gov sync scheduled for 00:00 Asia/Kolkata; Europe for 00:30")
        # Catch up independently for each source group after a laptop/backend was off.
        recent = database.recent_sync_runs(limit=100)
        today_ist = datetime.now(ist).date()

        def completed_today(match) -> bool:
            for row in recent:
                if not match(row.get("registry", "")) or not row.get("completed_at") or row.get("error"):
                    continue
                try:
                    if datetime.fromisoformat(row["completed_at"]).astimezone(ist).date() == today_ist:
                        return True
                except ValueError:
                    continue
            return False

        if not completed_today(lambda name: name == "ClinicalTrials.gov"):
            scheduler.add_job(daily_ctgov_sync,
                DateTrigger(run_date=datetime.now(ist) + timedelta(seconds=15)),
                id="startup_catchup_ctgov", replace_existing=True, max_instances=1)
            logger.info("ClinicalTrials.gov startup catch-up scheduled")
        if not completed_today(lambda name: "CTIS" in name or "EudraCT" in name or "Europe" in name):
            scheduler.add_job(daily_europe_sync,
                DateTrigger(run_date=datetime.now(ist) + timedelta(seconds=60)),
                id="startup_catchup_europe", replace_existing=True, max_instances=1)
            logger.info("Europe registry startup catch-up scheduled")


@app.on_event("shutdown")
def shutdown():
    if scheduler.running:
        scheduler.shutdown(wait=False)


@app.get("/health")
def health():
    return {"status": "ok", "service": "fertility-trials-api"}


@app.get("/api/health/agents")
async def agents_health(agent: str = Query("", description="clinicaltrials.gov, ctis or eudract; empty = all")):
    """Live test of each registry agent: reach the registry and parse one sample trial."""
    from app.agents.probe import PROBES, probe_all
    if agent and agent not in PROBES:
        raise HTTPException(status_code=404, detail=f"Unknown agent '{agent}'. Use one of: {', '.join(PROBES)}")
    results = await probe_all([agent] if agent else None)
    overall = "ok" if all(r["status"] == "ok" for r in results) else "fail"
    return {"overall": overall, "agents": results}


@app.get("/api/health/db")
def database_health():
    """Local database health: SQLite integrity plus the same data checks the website shows."""
    from pathlib import Path
    from app.drugs import build_drug_data
    from app.health import build_health
    from app.sync_job import _all_history, _all_trials
    with database.db_session() as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        journal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    trials, history = _all_trials(), _all_history()
    drugs = build_drug_data(trials, Path("/nonexistent-cache.json"), fetch=False)
    runs = [{**r, "new": None, "updated": None} for r in database.recent_sync_runs(limit=30)]
    report = build_health(trials, history, drugs, runs, database.DB_PATH.parent)
    report["database"] = {"path": str(database.DB_PATH), "integrity_check": integrity, "journal_mode": journal,
                          "size_mb": round(database.DB_PATH.stat().st_size / 1_048_576, 2) if database.DB_PATH.exists() else 0}
    if integrity != "ok":
        report["overall"] = "fail"
    return report


@app.get("/api/scheduler")
def scheduler_status():
    jobs = []
    for job_id, registry, schedule in (
        ("daily_ctgov_sync", "ClinicalTrials.gov", "daily at 00:00"),
        ("daily_europe_sync", "CTIS + EudraCT", "daily at 00:30"),
    ):
        job = scheduler.get_job(job_id)
        jobs.append({"registry": registry, "schedule": schedule,
                     "next_run_time": job.next_run_time.isoformat() if job and job.next_run_time else None})
    return {"enabled": scheduler.running, "timezone": "Asia/Kolkata", "jobs": jobs,
            "note": "The backend must be running and the computer awake for scheduled syncs."}


@app.get("/api/sync-runs")
def sync_runs(limit: int = Query(20, ge=1, le=100)):
    return {"items": database.recent_sync_runs(limit)}


@app.get("/api/registries")
def registries():
    return {"available": list(AGENTS.keys()), "implemented": ["clinicaltrials.gov", "ctis", "eudract", "europe"],
            "planned": ["chictr", "chinadrugtrials"]}


@app.get("/api/keywords")
def keywords():
    return {"keywords": FERTILITY_TERMS}


@app.get("/api/stats")
def stats():
    return {"total_trials": database.count_trials()}


@app.get("/api/sponsors")
def sponsors(registry: str = Query("", max_length=100)):
    return {"items": database.list_sponsors(registry)}


@app.get("/api/trials")
def trials(
    q: str = Query("", max_length=300),
    registry: str = Query("", max_length=100),
    status: str = Query("", max_length=100),
    phase: str = Query("", max_length=100),
    sponsor: str = Query("", max_length=300),
    industry_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    items, total = database.list_trials(q=q, registry=registry, status=status, phase=phase,
                                        sponsor=sponsor, industry_only=industry_only, limit=limit, offset=offset)
    for item in items:
        item.pop("raw", None)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/api/trials/export.csv")
def export_trials(
    q: str = "", registry: str = "", status: str = "", phase: str = "",
    sponsor: str = "", industry_only: bool = False
):
    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=["registry", "registry_id", "title", "status", "sponsor",
        "sponsor_type", "conditions", "interventions", "phase", "study_type", "start_date",
        "completion_date", "first_posted", "last_updated", "country_names", "source_url"])
    writer.writeheader()
    offset = 0
    while True:
        batch, total = database.list_trials(q=q, registry=registry, status=status, phase=phase,
                                            sponsor=sponsor, industry_only=industry_only, limit=200, offset=offset)
        for item in batch:
            row = {k: item.get(k, "") for k in writer.fieldnames}
            for key in ("conditions", "interventions", "phase", "country_names"):
                row[key] = "; ".join(str(x.get("name", x)) if isinstance(x, dict) else str(x) for x in item.get(key, []))
            writer.writerow(row)
        offset += len(batch)
        if not batch or offset >= total:
            break
    output.seek(0)
    return StreamingResponse(iter([output.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=fertility_trials.csv"})


@app.get("/api/history")
def history(
    q: str = Query("", max_length=300),
    sponsor: str = Query("", max_length=300),
    registry: str = Query("", max_length=100),
    change_type: str = Query("", max_length=50),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    items, total = database.list_history(q=q, sponsor=sponsor, registry=registry,
                                         change_type=change_type, limit=limit, offset=offset)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/api/trials/{registry_id}/history")
def trial_history(registry_id: str):
    return {"items": database.get_trial_history(registry_id)}


@app.get("/api/trials/{registry_id}")
def trial_detail(registry_id: str):
    item = database.get_trial(registry_id)
    if not item:
        raise HTTPException(status_code=404, detail="Trial not found. Run the registry agent to collect records first.")
    return item


@app.post("/api/sync/{registry}")
async def sync_registry(registry: str, request: Request, limit: int = Query(1000, ge=1, le=1000),
                        start_year: int = Query(2015, ge=2015, le=2100)):
    sync_key = os.getenv("SYNC_API_KEY", "")
    if sync_key and not hmac.compare_digest(request.headers.get("x-sync-key", ""), sync_key):
        raise HTTPException(status_code=401, detail="A valid sync key is required to run a manual sync.")
    try:
        return await _collect_and_save(registry, limit=limit, start_year=start_year, trigger_type="manual")
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Registry sync failed: {exc}")
