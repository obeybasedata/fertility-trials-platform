"""Data health checks, run on every export and published as health.json.

Each check returns {id, group, label, status, value, detail, examples}.
status: "ok" | "warn" | "fail" | "info"
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.agents.base import DRUG_TYPES, FERTILITY_TERMS, has_real_drug, matches_fertility_terms
from app.relevance import fertility_relevance

ACTIVE = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING", "ONGOING"}
GITHUB_FILE_LIMIT_MB = 100


def _check(id: str, group: str, label: str, status: str, value: Any, detail: str, examples: list[str] | None = None) -> dict:
    return {"id": id, "group": group, "label": label, "status": status, "value": value,
            "detail": detail, "examples": (examples or [])[:25]}


def _count_status(n: int, warn_at: int = 1, fail_at: int | None = None) -> str:
    if fail_at is not None and n >= fail_at:
        return "fail"
    return "warn" if n >= warn_at else "ok"


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        parts = [int(p) for p in value.split("-")]
        return date(parts[0], parts[1] if len(parts) > 1 else 1, parts[2] if len(parts) > 2 else 1)
    except (ValueError, IndexError):
        return None


def build_health(trials: list[dict], history: list[dict], drugs: list[dict], runs: list[dict], data_dir: Path,
                 probes: list[dict] | None = None, linking: dict | None = None) -> dict:
    checks: list[dict] = []
    ids = [t.get("registry_id", "") for t in trials]
    n = len(trials)

    # ---- Sync -------------------------------------------------------------
    last = runs[0] if runs else None
    batch = [r for r in runs if last and r.get("batch") and r.get("batch") == last.get("batch")] or ([last] if last else [])
    for r in batch:
        name = r.get("registry", "registry")
        national = name in ("ISRCTN", "IRCT", "ANZCTR", "ChiCTR", "CTRI", "jRCT")
        if r.get("unavailable"):
            status, value, detail = "info", "No access", r["unavailable"]
        elif r.get("error"):
            # A national registry failing is reported, but the US/EU data it never touches stay publishable.
            status, value, detail = ("warn" if national else "fail"), "Error", r["error"]
        elif r.get("warnings"):
            status, value = "warn", "Partial"
            detail = f"Fetched {r.get('found', 0)} trials, but part of the source failed: " + " | ".join(r["warnings"])[:400]
        else:
            status, value, detail = "ok", "OK", f"Fetched {r.get('found', 0)} qualifying trials."
        checks.append(_check(f"last_run_{name}", "Sync", f"Last {name} sync finished without errors", status, value, detail))
        previous = next((p for p in runs if p is not r and p not in batch and p.get("registry") == name
                         and not p.get("error") and p.get("found")), None)
        if previous and not r.get("error"):
            change = (r.get("found", 0) - previous["found"]) / previous["found"]
            st = "fail" if change < -0.10 else "warn" if change < -0.02 else "ok"
            checks.append(_check(f"count_change_{name}", "Sync", f"{name} trial count stable since previous sync", st,
                                 f"{change:+.1%}", f"{previous['found']} → {r.get('found', 0)} trials. A sudden drop usually means the registry changed its website/API or failed part-way."))
    if not batch:
        checks.append(_check("last_run", "Sync", "Last sync finished without errors", "info", "—", "No sync recorded yet."))
    registry_counts: dict[str, int] = {}
    for t in trials:
        registry_counts[t.get("registry", "?")] = registry_counts.get(t.get("registry", "?"), 0) + 1
    checks.append(_check("registries", "Sync", "Trials per registry", "info",
                         " · ".join(f"{k} {v}" for k, v in sorted(registry_counts.items())), "Records stored from each source registry."))

    # ---- Integrity ----------------------------------------------------------
    seen, dupes = set(), []
    for i in ids:
        if i in seen:
            dupes.append(i)
        seen.add(i)
    checks.append(_check("duplicates", "Integrity", "No duplicate trial IDs", _count_status(len(dupes), fail_at=1),
                         len(dupes), "Each registry ID must appear once.", dupes))

    required = {"title": "title", "status": "status", "sponsor": "sponsor", "first_posted": "first-posted date", "interventions": "interventions"}
    missing: dict[str, list[str]] = {k: [] for k in required}
    for t in trials:
        for key in required:
            if not t.get(key):
                missing[key].append(t.get("registry_id", "?"))
    total_missing = sorted({i for v in missing.values() for i in v})
    detail = ", ".join(f"{len(v)} missing {label}" for k, label in required.items() if (v := missing[k])) or "Every trial has a title, status, sponsor, first-posted date and interventions."
    checks.append(_check("required_fields", "Integrity", "Required fields present", _count_status(len(total_missing), fail_at=max(5, n // 20)),
                         len(total_missing), detail, total_missing))

    no_raw = [t["registry_id"] for t in trials if not t.get("raw")]
    checks.append(_check("raw_records", "Integrity", "Full source record stored for every trial", _count_status(len(no_raw)),
                         len(no_raw), "The complete ClinicalTrials.gov record is kept so nothing is lost.", no_raw))

    trial_ids = set(ids)
    with_history = {h.get("registry_id") for h in history}
    no_history = [i for i in ids if i not in with_history]
    orphan = sorted({h.get("registry_id") for h in history if h.get("registry_id") not in trial_ids})
    checks.append(_check("history_links", "Integrity", "Update history matches the trial list",
                         _count_status(len(no_history) + len(orphan)), len(no_history) + len(orphan),
                         f"{len(no_history)} trials without a history entry; {len(orphan)} history entries for trials no longer in the dataset (removed from the search results).",
                         no_history + orphan))

    if linking:
        m = linking["methods"]
        checks.append(_check("cross_registry", "Integrity", "Same trial in several registries combined", "info",
                             f"{linking['records']} records → {linking['groups']} unique trials",
                             f"{linking['linked_groups']} trials are registered in more than one registry and are shown once, with all their IDs. "
                             f"Links: {m['id']} by registry numbers listed in a record, {m['ctis']} by CTIS resubmission number, "
                             f"{m['title']} by identical title only (worth a manual look).", linking["examples"]))
        checks.append(_check("cross_registry_conflicts", "Integrity", "Combined trials whose registries disagree on status", "info",
                             len(linking["conflicts"]),
                             "One registry says active, another says ended. Usually the EU legacy register (EudraCT) was not updated after the trial moved to CTIS; "
                             "the primary record (ClinicalTrials.gov, then CTIS) is shown.", linking["conflicts"]))

    # ---- Scope (Stage 1 rules) ---------------------------------------------
    early = [t["registry_id"] for t in trials if (t.get("first_posted") or "9999") < "2015-01-01"]
    checks.append(_check("date_scope", "Scope", "All trials first posted in 2015 or later", _count_status(len(early)),
                         len(early), "Stage 1 covers trials from 2015 onwards.", early))

    non_drug = [t["registry_id"] for t in trials
                if not any(str(i.get("type", "")).upper() in DRUG_TYPES for i in t.get("interventions", []))]
    checks.append(_check("drug_scope", "Scope", "Every trial includes a drug or biological", _count_status(len(non_drug), fail_at=1),
                         len(non_drug), "Device-only, exercise and therapy-only trials must be excluded.", non_drug))

    device_mix = [t["registry_id"] for t in trials
                  if any(str(i.get("type", "")).upper() in {"DEVICE", "PROCEDURE", "BEHAVIORAL"} for i in t.get("interventions", []))]
    checks.append(_check("device_mix", "Scope", "Trials that also have a device, procedure or behavioural arm", "info",
                         len(device_mix), "Kept because they include a drug. Review if these should be excluded.", device_mix))

    off_topic = [t["registry_id"] for t in trials if not fertility_relevance(t)[0]]
    checks.append(_check("keyword_scope", "Scope", "Every trial is about fertility", _count_status(len(off_topic)),
                         len(off_topic), "Each record is read in full: a Stage 1 keyword or fertility-treatment terms in the title, "
                         "conditions or inclusion criteria; contraception, menopause, anaesthesia and similar topics are left out.", off_topic))

    no_drug = [t["registry_id"] for t in trials if not has_real_drug(t.get("interventions") or [])]
    checks.append(_check("real_drug", "Scope", "Every trial gives an actual drug", _count_status(len(no_drug)), len(no_drug),
                         "Procedure, lab-method and no-intervention studies typed as 'drug' are removed at export.", no_drug))

    industry = sum(1 for t in trials if str(t.get("sponsor_type", "")).upper() == "INDUSTRY")
    checks.append(_check("industry_share", "Scope", "Industry-sponsored trials", "info",
                         f"{industry} ({industry / n:.0%})" if n else "0", "Stage 1 focuses on industry trials; academic trials are kept and can be filtered out."))

    # ---- Quality -----------------------------------------------------------
    no_drug = [t["registry_id"] for t in trials if not t.get("drug_ids")]
    checks.append(_check("drug_matching", "Quality", "Trials linked to a drug profile", "warn" if n and len(no_drug) / n > 0.25 else "ok",
                         f"{n - len(no_drug)} of {n}", f"{len(no_drug)} trials list a drug the catalog does not recognise yet. Add their names to drug_catalog.py.", no_drug))

    unknown = [t["registry_id"] for t in trials if t.get("status") == "UNKNOWN"]
    checks.append(_check("unknown_status", "Quality", "Trials with unknown status", "info", len(unknown),
                         "ClinicalTrials.gov marks a trial 'Unknown' when the sponsor has not confirmed its status for 2+ years.", unknown))

    today = datetime.now(timezone.utc).date()
    stale = []
    for t in trials:
        updated = _parse_date(t.get("last_updated"))
        if t.get("status") in ACTIVE and updated and (today - updated).days > 730:
            stale.append(t["registry_id"])
    checks.append(_check("stale_active", "Quality", "Active trials not updated for 2+ years", "warn" if stale else "ok", len(stale),
                         "The sponsor says these are active, but has not updated the record in over two years.", stale))

    no_label = [d["name"] for d in drugs if not d.get("fda") and not d.get("generic")]
    checks.append(_check("fda_labels", "Quality", "Named drugs with a US FDA label", "info",
                         f"{sum(1 for d in drugs if d.get('fda'))} of {sum(1 for d in drugs if not d.get('generic'))}",
                         "Drugs without a label may be approved only outside the US, supplements or investigational.", no_label))

    # ---- Storage -----------------------------------------------------------
    sizes = {}
    for f in sorted(data_dir.glob("*.json")):
        sizes[f.name] = round(f.stat().st_size / 1_048_576, 2)
    biggest = max(sizes.items(), key=lambda kv: kv[1]) if sizes else ("—", 0)
    status = "fail" if biggest[1] > GITHUB_FILE_LIMIT_MB * 0.9 else "warn" if biggest[1] > GITHUB_FILE_LIMIT_MB * 0.5 else "ok"
    checks.append(_check("file_size", "Storage", "Data files within GitHub's 100 MB file limit", status, f"{biggest[1]} MB",
                         f"Largest file: {biggest[0]}. Split files by registry before any file reaches 100 MB."))

    agents = build_agent_health(trials, runs, probes or [])
    for ag in agents:
        checks.append(_check(f"agent_{ag['key']}", "Agents", f"{ag['name']} agent working properly", ag["status"],
                             ag["headline"], " ".join(ag["notes"]) or "Probe, last run and data quality all passed."))

    order = {"fail": 0, "warn": 1, "ok": 2, "info": 3}
    overall = "fail" if any(c["status"] == "fail" for c in checks) else "warn" if any(c["status"] == "warn" for c in checks) else "ok"
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "overall": overall,
        "summary": {s: sum(1 for c in checks if c["status"] == s) for s in order},
        "counts": {"trials": n, "unique_trials": (linking or {}).get("groups", n), "history": len(history), "drugs": len(drugs),
                   "updates": sum(1 for h in history if h.get("change_type") == "updated")},
        "file_sizes_mb": sizes,
        "checks": checks,
        "agents": agents,
        "runs": runs[:120],  # about 40 nights of three agents: the Agents page charts them
    }


# ---------------------------------------------------------------------------
# Per-agent health
# ---------------------------------------------------------------------------
AGENTS = [  # key, display name, registry value stored on trials, source description
    ("clinicaltrials.gov", "ClinicalTrials.gov", "ClinicalTrials.gov", "USA · official API v2"),
    ("ctis", "CTIS", "CTIS", "EU/EEA · public CTIS API"),
    ("eudract", "EudraCT", "EudraCT", "EU legacy register · public web pages"),
    ("isrctn", "ISRCTN", "ISRCTN", "UK · official ISRCTN API"),
    ("irct", "IRCT", "IRCT", "Iran · English registry pages (Persian text translated)"),
    ("anzctr", "ANZCTR", "ANZCTR", "Australia & New Zealand · registry search download"),
    ("chictr", "ChiCTR", "ChiCTR", "China · blocked for automated reading"),
    ("ctri", "CTRI", "CTRI", "India · captcha on every search"),
    ("jrct", "jRCT", "jRCT", "Japan · registry offline since 4 Dec 2026"),
]
UNAVAILABLE = {"chictr", "ctri", "jrct"}
# Share of an agent's trials expected to have each field; below this the parser has probably broken.
COMPLETENESS_FIELDS = [
    ("title", "Title", lambda t: bool(t.get("title")), 99),
    ("sponsor", "Sponsor", lambda t: bool(t.get("sponsor")), 90),
    ("status", "Known status", lambda t: t.get("status") not in (None, "", "UNKNOWN"), 50),
    ("phase", "Phase", lambda t: bool(t.get("phase")), 60),
    ("conditions", "Conditions", lambda t: bool(t.get("conditions")), 90),
    ("medicine", "Named medicine", lambda t: any(i.get("name") and "not published" not in str(i.get("name")) for i in t.get("interventions", [])), 90),
    ("drug_profile", "Linked drug profile", lambda t: bool(t.get("drug_ids")), 50),
    ("first_posted", "First-posted date", lambda t: bool(t.get("first_posted")), 95),
]


def build_agent_health(trials: list[dict], runs: list[dict], probes: list[dict]) -> list[dict]:
    out = []
    for key, name, registry, source in AGENTS:
        records = [t for t in trials if t.get("registry") == registry]
        probe = next((p for p in probes if p.get("agent") == key), None)
        agent_runs = [r for r in runs if r.get("registry") == registry]
        last_run = agent_runs[0] if agent_runs else None
        prev_ok = next((r for r in agent_runs[1:] if not r.get("error") and r.get("found")), None)
        completeness = []
        for fkey, label, test, expected in COMPLETENESS_FIELDS:
            pct = round(100 * sum(1 for t in records if test(t)) / len(records)) if records else None
            completeness.append({"key": fkey, "label": label, "pct": pct, "expected": expected,
                                 "ok": pct is None or pct >= expected})
        notes, status = [], "ok"
        if key in UNAVAILABLE or (last_run and last_run.get("unavailable") and not last_run.get("error")):
            from app.agents.national import NATIONAL_AGENTS
            reason = NATIONAL_AGENTS[key].unavailable_reason if key in UNAVAILABLE else last_run["unavailable"]
            out.append({"key": key, "name": name, "registry": registry, "source": source, "status": "blocked",
                        "headline": "Offline" if reason.startswith("Offline") else "Blocked by the registry",
                        "notes": [reason], "records": len(records), "probe": probe, "last_run": last_run,
                        "previous_found": None, "completeness": []})
            continue

        def worse(level: str):
            nonlocal status
            order = {"ok": 0, "info": 0, "warn": 1, "fail": 2}
            if order[level] > order[status]:
                status = level

        if probe:
            if probe["status"] != "ok":
                worse("fail")
                failed = next((s for s in probe["steps"] if not s["ok"]), None)
                notes.append(f"Live probe: {probe['summary']}" + (f" ({failed['name']}: {failed['detail']})." if failed else "."))
        else:
            notes.append("No live probe result for this sync.")
        if last_run:
            if last_run.get("error"):
                worse("fail")
                notes.append(f"Last run failed: {last_run['error']}")
            elif last_run.get("warnings"):
                worse("warn")
                notes.append(f"Last run was partial: {len(last_run['warnings'])} source problem(s).")
            if prev_ok and not last_run.get("error") and last_run.get("found", 0) == 0:
                worse("fail")
                notes.append(f"Found 0 trials, previous run found {prev_ok['found']}.")
        weak = [c for c in completeness if not c["ok"]]
        if weak:
            worse("warn")
            notes.append("Low data quality: " + ", ".join(f"{c['label']} {c['pct']}% (expected ≥{c['expected']}%)" for c in weak) + ".")
        if not records and not last_run:
            status = "info" if status == "ok" else status
            notes.append("No data collected yet; this agent runs on the next sync.")
        headline = {"ok": "Working", "warn": "Needs attention", "fail": "Not working", "info": "Not run yet"}[status]
        out.append({
            "key": key, "name": name, "registry": registry, "source": source, "status": status, "headline": headline,
            "notes": notes, "records": len(records), "probe": probe, "last_run": last_run,
            "previous_found": prev_ok.get("found") if prev_ok else None, "completeness": completeness,
        })
    return out
