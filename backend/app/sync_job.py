"""Run the scheduled USA + Europe registry sync and refresh GitHub Pages data."""
import asyncio
import sys
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from app import database
from app.agents import AGENTS
from app.agents.base import FERTILITY_TERMS, SourceBlocked
from app.drugs import build_drug_data
from app.linking import build_trial_groups
from app.agents.base import matches_fertility_terms, scope_problem, screening_summary, start_screening
from app.history_diff import compact_entry
from app.agents.probe import probe_all
from app.health import build_health
from app.news_agent import run_news_agent
from app.publications import run_publications
from app.abstracts import build_abstracts
from app.companies import build_companies

# Each registry runs as its own agent so the health page can report on each one.
SYNC_AGENTS = ("clinicaltrials.gov", "ctis", "eudract", "isrctn", "irct", "anzctr", "chictr", "ctri", "jrct")
# Everything a manual sync can be asked for: each registry, the news agent, PubMed papers and drug
# information (FDA labels, EMA, Orange Book). "all" or nothing = the full nightly sync.
SYNC_TARGETS = SYNC_AGENTS + ("news", "papers", "drugs")


def parse_only(argv: list[str]) -> set[str] | None:
    """--only ctis,news (or --only=ctis,news): the agents to run; None = all of them."""
    for i, arg in enumerate(argv):
        if arg == "--only" or arg.startswith("--only="):
            value = arg.split("=", 1)[1] if "=" in arg else (argv[i + 1] if i + 1 < len(argv) else "")
            keys = {k.strip().lower() for k in value.split(",") if k.strip()}
            if not keys or "all" in keys:
                return None
            unknown = keys - set(SYNC_TARGETS)
            if unknown:
                raise SystemExit(f"Unknown agent(s): {', '.join(sorted(unknown))}. Choose from: all, {', '.join(SYNC_TARGETS)}")
            return keys
    return None


def _saved_probes() -> list[dict]:
    """Live-check results from the last published health file."""
    try:
        return [a["probe"] for a in json.loads((PUBLIC_DATA / "health.json").read_text(encoding="utf-8")).get("agents", []) if a.get("probe")]
    except (OSError, ValueError, KeyError):
        return []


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
    if path.name == "trials.json" and isinstance(payload, list):
        from app.site_files import write_trial_views  # the website's small trial files (site_files.py)
        write_trial_views(payload, path.parent)


def restore_static_state() -> None:
    """Merge the last published static dataset/history into the local sync DB.

    The uploaded project can contain a newer public JSON dataset than its local
    SQLite file. Merge missing/newer published records instead of discarding them
    when a sync runs on the developer's PC or in a fresh Actions runner.
    """
    database.init_db()
    trial_file = PUBLIC_DATA / "trials.json"
    if not trial_file.exists():
        return

    trials = json.loads(trial_file.read_text(encoding="utf-8"))
    # Website-only fields are recalculated by build_drug_data() during export.
    for trial in trials:
        for website_field in ("drug_ids", "intervention_drug_ids", "group_id", "is_primary", "registrations", "link_reasons"):
            trial.pop(website_field, None)
        if trial.get("status_registry"):  # the database keeps the registry's own status (STATUS RULE is re-applied on export)
            trial["status"] = trial["status_registry"]
        trial.pop("status_registry", None)
        trial.pop("status_source", None)

    columns = [
        "registry", "registry_id", "title", "status", "sponsor", "sponsor_type",
        "conditions_json", "interventions_json", "phase_json", "study_type",
        "start_date", "completion_date", "first_posted", "last_updated",
        "country_names_json", "source_url", "retrieved_at", "raw_json",
    ]
    placeholders = ",".join("?" for _ in columns)
    with database.db_session() as conn:
        existing_rows = conn.execute("SELECT registry,registry_id,last_updated,retrieved_at FROM trials").fetchall()
        existing = {(r["registry"], r["registry_id"]): (r["last_updated"] or "", r["retrieved_at"] or "")
                    for r in existing_rows}
        for trial in trials:
            key = (trial.get("registry", ""), trial.get("registry_id", ""))
            if not all(key):
                continue
            static_updated = trial.get("last_updated") or ""
            static_retrieved = trial.get("retrieved_at") or ""
            old = existing.get(key)
            if old and (static_updated, static_retrieved) <= old:
                continue
            values = database._normalized_columns(trial)
            conn.execute(
                f"INSERT OR REPLACE INTO trials ({','.join(columns)}) VALUES ({placeholders})",
                values,
            )
            existing[key] = (static_updated, static_retrieved)

    history_file = PUBLIC_DATA / "history.json"
    if not history_file.exists():
        return
    history = json.loads(history_file.read_text(encoding="utf-8"))
    with database.db_session() as conn:
        def history_key(registry, registry_id, change_type, detected_at, changed_fields_json):
            try:
                fields = json.loads(changed_fields_json or "[]")
            except ValueError:
                fields = []
            return (registry, registry_id, change_type, detected_at,
                    json.dumps(fields, ensure_ascii=False, sort_keys=True))

        existing_history = {
            history_key(r["registry"], r["registry_id"], r["change_type"], r["detected_at"], r["changed_fields_json"])
            for r in conn.execute("SELECT registry,registry_id,change_type,detected_at,changed_fields_json FROM trial_history")
        }
        keep_ids = not existing_history
        # Changes that were detected but later lost from the log are added back from a small repair file
        # (after the published entries, so their new ids never clash with the published ones).
        repairs_file = Path(__file__).resolve().parents[1] / "data" / "history_repairs.json"
        repairs = json.loads(repairs_file.read_text(encoding="utf-8")) if repairs_file.exists() else []
        ordered = sorted(history, key=lambda h: (h.get("id") or 0, h.get("detected_at") or ""))
        for item in ordered + [{k: v for k, v in r.items() if k not in ("id", "repair_note")} for r in repairs]:
            changed_fields = item.get("changed_fields", [])
            key = history_key(item.get("registry", ""), item.get("registry_id", ""),
                              item.get("change_type", "updated"), item.get("detected_at", ""),
                              json.dumps(changed_fields, ensure_ascii=False))
            if key in existing_history:
                continue
            # Published entries are compact (a readable diff, no snapshots); older files still carry
            # snapshots, which are turned into a diff here.
            diff = compact_entry(item)["diff"]
            conn.execute("""
                INSERT INTO trial_history
                (id,registry,registry_id,title,sponsor,change_type,changed_fields_json,
                 previous_json,current_json,detected_at,source_last_updated,diff_json)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
            """, (
                item.get("id") if keep_ids and item.get("id") else None,
                item.get("registry", ""), item.get("registry_id", ""), item.get("title", ""),
                item.get("sponsor", ""), item.get("change_type", "updated"),
                json.dumps(changed_fields, ensure_ascii=False), None, "{}", item.get("detected_at", ""),
                item.get("source_last_updated"), json.dumps(diff, ensure_ascii=False),
            ))
            existing_history.add(key)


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


def export_static_data(fetch_drug_info: bool = True, run: dict | list[dict] | None = None,
                       probes: list[dict] | None = None) -> dict:
    database.init_db()
    PUBLIC_DATA.mkdir(parents=True, exist_ok=True)
    trials = _all_trials()
    history = _all_history()
    # Re-apply the scope rule to every stored record, so a record collected under an older,
    # looser rule (e.g. "IVF" = idiopathic ventricular fibrillation) leaves the dataset.
    problems = {(t["registry"], t["registry_id"]): scope_problem(t) for t in trials}
    out_of_scope = {key for key, why in problems.items() if why}
    if out_of_scope:
        print(f"Removing {len(out_of_scope)} records outside the scope:")
        for key in sorted(out_of_scope):
            print(f"  {key[1]}: {problems[key]}")
        trials = [t for t in trials if (t["registry"], t["registry_id"]) not in out_of_scope]
        history = [h for h in history if (h.get("registry"), h.get("registry_id")) not in out_of_scope]
        with database.db_session() as conn:
            for reg, rid in out_of_scope:
                conn.execute("DELETE FROM trials WHERE registry=? AND registry_id=?", (reg, rid))
                conn.execute("DELETE FROM trial_history WHERE registry=? AND registry_id=?", (reg, rid))
    drugs = build_drug_data(trials, PUBLIC_DATA / "drug_enrichment.json", fetch=fetch_drug_info)
    linking = build_trial_groups(trials)  # same trial in several registries -> one combined trial
    print(f"Cross-registry linking: {linking['records']} records -> {linking['groups']} unique trials "
          f"({linking['linked_groups']} registered in more than one registry)")
    current_runs = run if isinstance(run, list) else ([run] if run else [])
    removed_by_registry: dict[str, int] = {}
    for reg, _ in out_of_scope:
        removed_by_registry[reg] = removed_by_registry.get(reg, 0) + 1
    for r in current_runs:
        r["removed"] = removed_by_registry.get(r.get("registry", ""), 0)  # stored records dropped by the current rules
    # Older runs keep their numbers but not their example lists (keeps health.json small).
    older = [{**r, "screening": {k: v for k, v in (r.get("screening") or {}).items() if k != "examples"}} if r.get("screening") else r
             for r in _previous_runs()]
    runs = current_runs + older
    last_success = next((r for r in runs if r.get("completed_at") and not r.get("error")), None)
    companies = build_companies(trials, drugs)  # also sets trial["company_id"]
    _write_json(PUBLIC_DATA / "companies.json", companies)
    _write_json(PUBLIC_DATA / "drugs.json", drugs)
    try:  # study sites with coordinates and competing trials within 25 km
        from app.sites import build_sites
        _write_json(PUBLIC_DATA / "sites.json", build_sites(trials))
    except Exception as exc:  # noqa: BLE001
        print(f"Sites could not be built: {type(exc).__name__}: {exc}")
    _write_json(PUBLIC_DATA / "abstracts.json", build_abstracts(drugs, trials, fetch=fetch_drug_info))
    _apply_news_status(trials)
    from app.indications import inclusion_indications
    for trial in trials:  # indications named in the inclusion criteria, beyond the registry's conditions
        trial["inclusion_indications"] = inclusion_indications(trial)
    _write_json(PUBLIC_DATA / "trials.json", trials)
    # Drop before/after snapshots (keeps the file small) and nightly "updates" in which nothing a reader
    # cares about changed: only real modifications are published.
    history = [e for e in (compact_entry(h) for h in history) if e.get("change_type") != "updated" or e.get("diff")]
    _write_json(PUBLIC_DATA / "history.json", history)
    registry_counts: dict[str, int] = {}
    for trial in trials:
        key = trial.get("registry", "Unknown")
        registry_counts[key] = registry_counts.get(key, 0) + 1
    _write_json(PUBLIC_DATA / "metadata.json", {
        "trial_count": len(trials),
        "unique_trial_count": linking["groups"],
        "linked_trial_count": linking["linked_groups"],
        "registry_counts": registry_counts,
        "history_count": len(history),
        "drug_count": len(drugs),
        "update_count": sum(1 for h in history if h.get("change_type") == "updated"),
        "added_count": sum(1 for h in history if h.get("change_type") != "updated"),
        "last_sync": last_success,
        "last_run": runs[0] if runs else None,
    })
    health = build_health(trials, history, drugs, runs, PUBLIC_DATA, probes=probes, linking=linking)
    (PUBLIC_DATA / "health.json").write_text(json.dumps(health, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Health: {health['overall']} {health['summary']}")
    return health


async def sync_and_export(only: set[str] | None = None) -> None:
    """Probe each agent, sync the registries one by one, then publish. `only` limits a manual sync to
    some agents (see SYNC_TARGETS); the others keep their saved data and last results."""
    restore_static_state()
    current_runs: list[dict] = []
    batch = datetime.now(timezone.utc).isoformat()
    registries = [k for k in SYNC_AGENTS if only is None or k in only]
    if only is not None:
        print("Manual sync of: " + ", ".join(sorted(only)))
    try:
        probes = await probe_all(registries) if registries else []
    except Exception as exc:  # a probe bug must never stop the sync
        probes = []
        print(f"Agent probes could not run: {exc}")
    for p in probes:
        print(f"Probe {p['registry']}: {p['status']} - {p['summary']}")
    if only is not None:  # keep the last live checks of the agents not run now
        probes = probes + [p for p in _saved_probes() if p.get("agent") not in registries]
    for agent_key in registries:
        agent_type = AGENTS[agent_key]
        agent = agent_type()
        started = datetime.now(timezone.utc)
        run: dict = {
            "registry": agent_type.registry_name,
            "trigger_type": os.getenv("SYNC_TRIGGER", "scheduled"),
            "started_at": started.isoformat(), "completed_at": None,
            "found": 0, "saved": 0, "new": 0, "updated": 0,
            "duration_s": 0, "error": None, "warnings": [], "batch": batch,
        }
        screening = start_screening()
        try:
            records = await agent.sync(None, start_year=2015, limit=1000)  # each agent uses its own search words
            fetched_at = datetime.now(timezone.utc)
            run["search_s"] = round((fetched_at - started).total_seconds(), 1)
            saved = database.upsert_trials(records)
            with database.db_session() as conn:
                counts = dict(conn.execute(
                    "SELECT change_type, COUNT(*) FROM trial_history WHERE detected_at >= ? AND registry = ? GROUP BY change_type",
                    (fetched_at.isoformat(), agent_type.registry_name)).fetchall())
            run.update(found=len(records), saved=saved,
                       new=counts.get("first_seen", 0),
                       updated=counts.get("updated", 0))  # real changes only (see database.upsert_trials)
            run["unchanged"] = max(0, len(records) - run["new"] - run["updated"])
            run["warnings"] = list(getattr(agent, "last_errors", []) or [])
            print(f"{agent_type.registry_name} sync completed: {len(records)} qualifying records, "
                  f"{run['new']} new, {run['updated']} updated.")
            if run["warnings"]:
                print("Partial source warnings: " + " | ".join(run["warnings"]))
        except SourceBlocked as exc:  # the registry refuses automated access: reported as blocked, records kept
            run["unavailable"] = str(exc)
            run["warnings"] = [str(exc)]
            print(f"{agent_type.registry_name} BLOCKED: {exc}")
        except Exception as exc:  # retain last published state and report source failure
            run["error"] = f"{type(exc).__name__}: {exc}"[:500]
            print(f"{agent_type.registry_name} sync FAILED: {run['error']}")
            if not getattr(agent_type, "critical", True):
                # National registries: a blocked or slow site is reported on the Agents page but never
                # marks the whole nightly sync as failed (the US and EU data are still published).
                run["screening"] = screening_summary(screening)
                finished = datetime.now(timezone.utc)
                run["completed_at"] = finished.isoformat()
                run["duration_s"] = round((finished - started).total_seconds(), 1)
                current_runs.append(run)
                continue
            marker = Path(os.getenv("SYNC_FAILED_MARKER", str(Path(tempfile.gettempdir()) / "fertility_trials_sync_failed")))
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text(run["error"], encoding="utf-8")
        if not getattr(agent_type, "available", True):
            run["unavailable"] = getattr(agent_type, "unavailable_reason", "")
        run["screening"] = screening_summary(screening)
        finished = datetime.now(timezone.utc)
        run["completed_at"] = finished.isoformat()
        run["duration_s"] = round((finished - started).total_seconds(), 1)
        current_runs.append(run)
    wanted = lambda key: only is None or key in only  # noqa: E731
    export_static_data(fetch_drug_info=os.getenv("SKIP_DRUG_INFO") != "1" and wanted("drugs"),
                       run=list(reversed(current_runs)), probes=probes)
    # News not asked for is still re-checked against the new data (no sites contacted).
    await run_news(fetch=os.getenv("SKIP_NEWS") != "1" and wanted("news"))
    if wanted("papers"):
        await run_pubs()


async def run_pubs() -> None:
    """PubMed papers per drug (weekly per drug). A failure never stops the publish."""
    if os.getenv("SKIP_PUBMED") == "1":
        return
    try:
        drugs = json.loads((PUBLIC_DATA / "drugs.json").read_text(encoding="utf-8"))
        await run_publications(drugs)
        from app.publications import run_trial_papers
        await run_trial_papers(json.loads((PUBLIC_DATA / "trials.json").read_text(encoding="utf-8")))
    except Exception as exc:
        print(f"Publications agent could not run: {type(exc).__name__}: {exc}")


async def run_news(fetch: bool) -> None:
    """Company news for the published trials and drugs. A news failure never stops the publish."""
    try:
        trials = json.loads((PUBLIC_DATA / "trials.json").read_text(encoding="utf-8"))
        drugs = json.loads((PUBLIC_DATA / "drugs.json").read_text(encoding="utf-8"))
        await run_news_agent(trials, drugs, fetch=fetch)
        if _apply_news_status(trials):  # tonight's news may change a trial's status (STATUS RULE)
            _write_json(PUBLIC_DATA / "trials.json", trials)
    except Exception as exc:
        print(f"News agent could not run: {type(exc).__name__}: {exc}")


def _apply_news_status(trials: list[dict]) -> bool:
    """STATUS RULE (status_rules.py): "Not yet recruiting" in the registry, first patient dosed/enrolled in the
    sponsor's news → shown as Recruiting, with the registry's value and the release kept on the trial."""
    from app.status_rules import apply_status_updates
    try:
        updates = json.loads((PUBLIC_DATA / "news.json").read_text(encoding="utf-8")).get("status_updates") or []
    except (OSError, ValueError):
        updates = []
    before = [(t.get("status"), t.get("status_source")) for t in trials]
    n = apply_status_updates(trials, updates)
    if n:
        print(f"Status rule: {n} trial(s) shown as Recruiting from the sponsor's news (first patient dosed/enrolled).")
    return before != [(t.get("status"), t.get("status_source")) for t in trials]


def export_only() -> None:
    """Re-publish the saved data with the current rules, without contacting the registries.

    Used when code is pushed on a day the registries were already synced: new scope rules, drug
    profiles and pages are applied in a couple of minutes instead of a full 15-minute sync."""
    restore_static_state()
    probes: list[dict] = []
    health_path = PUBLIC_DATA / "health.json"
    if health_path.exists():
        try:
            probes = [a["probe"] for a in json.loads(health_path.read_text(encoding="utf-8")).get("agents", []) if a.get("probe")]
        except (ValueError, KeyError):
            probes = []
    export_static_data(fetch_drug_info=False, run=None, probes=probes)
    # Re-check saved news against the current data (no sites are contacted), or read the news
    # pages too when asked (python -m app.sync_job --export-only --news) or when there is no news file yet.
    asyncio.run(run_news(fetch="--news" in sys.argv or _news_rules_changed()))
    if "--pubmed" in sys.argv or not (PUBLIC_DATA / "publications.json").exists():
        asyncio.run(run_pubs())


def _news_rules_changed() -> bool:
    """True when there is no news file yet, or it was made under older matching rules."""
    from app.news_agent import RULES_VERSION
    try:
        return json.loads((PUBLIC_DATA / "news.json").read_text(encoding="utf-8")).get("rules_version") != RULES_VERSION
    except (OSError, ValueError):
        return True


if __name__ == "__main__":
    if "--export-only" in sys.argv:
        export_only()
    else:
        asyncio.run(sync_and_export(parse_only(sys.argv)))
