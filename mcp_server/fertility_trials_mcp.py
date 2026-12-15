"""Fertility Trials Tracker: MCP server (read-only).

Lets an AI assistant that speaks the Model Context Protocol (Claude Desktop, Claude Code, other MCP
clients) query the tracker's published data: trials, drug profiles, companies and upcoming readouts.
It reads the same public JSON files the website uses, so it needs no key and changes nothing.

Run:      pip install "mcp>=1.2" httpx
          python fertility_trials_mcp.py
Claude Desktop (claude_desktop_config.json):
          {"mcpServers": {"fertility-trials": {"command": "python", "args": ["/path/to/fertility_trials_mcp.py"]}}}
Set FTT_DATA_URL to use another copy of the data (default: the live site). A local folder path also works.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx

try:  # mcp 2.x
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

DATA_URL = os.environ.get("FTT_DATA_URL", "https://obeybasedata.github.io/fertility-trials-platform/data").rstrip("/")
SITE = DATA_URL.rsplit("/data", 1)[0]
CACHE_SECONDS = 3600
_cache: dict[str, tuple[float, Any]] = {}

server = _Server("fertility-trials")


def _load(name: str) -> Any:
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    if DATA_URL.startswith("http"):
        r = httpx.get(f"{DATA_URL}/{name}.json", timeout=60, follow_redirects=True)
        r.raise_for_status()
        data = r.json()
    else:
        data = json.loads(Path(DATA_URL, f"{name}.json").read_text(encoding="utf-8"))
    _cache[name] = (time.time(), data)
    return data


def _trial_summary(t: dict) -> dict:
    return {"id": t["registry_id"], "registry": t["registry"], "title": t.get("title"), "status": t.get("status"),
            "phase": t.get("phase"), "sponsor": t.get("sponsor"), "countries": t.get("country_names", [])[:8],
            "drugs": t.get("drug_ids", []), "start": t.get("start_date"), "completion": t.get("completion_date"),
            "other_ids": [r.get("id") for r in t.get("registrations") or [] if r.get("id") != t["registry_id"]],
            "url": f"{SITE}/trial/?id={t['registry_id']}"}


def _drug_id(name: str) -> str | None:
    if not name:
        return None
    n = name.strip().lower()
    for d in _load("drugs"):
        names = [d["id"], d["name"].lower()] + [str(x).lower() for k in ("alias", "brand_name")
                                                 for x in (((d.get("auto") or {}).get(k) or {}).get("value") or [])]
        if n in names:
            return d["id"]
    for d in _load("drugs"):
        if n in d["name"].lower():
            return d["id"]
    return None


def search_trials_impl(text: str = "", drug: str = "", phase: str = "", status: str = "", country: str = "",
                       sponsor: str = "", registry: str = "", limit: int = 25) -> dict:
    trials = [t for t in _load("trials") if t.get("is_primary") is not False]
    did = _drug_id(drug) if drug else None
    if drug and not did:
        return {"error": f"No drug profile called '{drug}'. Use list_drugs to see the names."}
    ph = re.findall(r"\d", phase)
    out = [t for t in trials
           if (not text or text.lower() in f"{t.get('title', '')} {' '.join(t.get('conditions', []))}".lower())
           and (not did or did in (t.get("drug_ids") or []))
           and (not ph or any(any(n in p for n in ph) for p in t.get("phase", [])))
           and (not status or status.upper().replace(" ", "_").replace(",", "") == (t.get("status") or ""))
           and (not country or any(country.lower() == c.lower() for c in t.get("country_names", [])))
           and (not sponsor or sponsor.lower() in (t.get("sponsor") or "").lower())
           and (not registry or any(registry.lower() == r.get("registry", "").lower() for r in t.get("registrations") or [{"registry": t["registry"]}]))]
    return {"total": len(out), "shown": min(len(out), limit), "trials": [_trial_summary(t) for t in out[:max(1, min(limit, 100))]]}


def get_trial_impl(trial_id: str) -> dict:
    t = next((t for t in _load("trials") if t["registry_id"].lower() == trial_id.strip().lower()), None)
    if not t:
        return {"error": f"{trial_id} is not in the tracked dataset."}
    s = _trial_summary(t)
    s.update({"conditions": t.get("conditions"), "interventions": [{"name": i.get("name"), "type": i.get("type")} for i in t.get("interventions", [])],
              "first_posted": t.get("first_posted"), "last_updated": t.get("last_updated"), "registry_url": t.get("source_url")})
    history = [h for h in _load("history") if h.get("registry_id") == t["registry_id"] and h.get("change_type") == "updated"]
    s["recent_changes"] = [{"date": h["detected_at"][:10], "summary": h.get("summary")} for h in history[:10]]
    return s


def get_drug_impl(name: str) -> dict:
    did = _drug_id(name)
    if not did:
        return {"error": f"No drug profile called '{name}'."}
    d = next(x for x in _load("drugs") if x["id"] == did)
    auto = {k: v.get("value") for k, v in (d.get("auto") or {}).items() if isinstance(v, dict)}
    research = ((d.get("research") or {}).get("fields") or {})
    ap = d.get("approvals") or {}
    return {"id": did, "name": d["name"], "class": d.get("cls"), "about": d.get("about"), "trials": len(d.get("trial_ids", [])),
            "profile": {**auto, **research}, "us_approval": ap.get("us"),
            "eu_medicines": [{"name": m["name"], "holder": m["holder"], "status": m["status"], "date": m["date"]} for m in ap.get("eu", [])][:15],
            "url": f"{SITE}/drugs/?id={did}"}


def upcoming_impl(drug: str = "", industry_only: bool = False, months: int = 12) -> dict:
    from datetime import date, timedelta
    until = (date.today() + timedelta(days=30 * months)).isoformat()
    did = _drug_id(drug) if drug else None
    rows = [m for m in _load("news").get("registry_upcoming", [])
            if m["date"] <= until and (not did or did in m.get("drug_ids", [])) and (not industry_only or m.get("sponsor_type") == "industry")]
    rows.sort(key=lambda m: m["date"])
    return {"total": len(rows), "readouts": [{"date": m["date"], "event": m["event"], "trial": m["trial_id"], "title": m["title"],
                                             "sponsor": m["sponsor"], "estimated": m["estimated"]} for m in rows[:60]]}


@server.tool()
def search_trials(text: str = "", drug: str = "", phase: str = "", status: str = "", country: str = "",
                  sponsor: str = "", registry: str = "", limit: int = 25) -> dict:
    """Search tracked fertility drug trials (2015 onward; ClinicalTrials.gov, CTIS, EudraCT, ISRCTN, ANZCTR, IRCT).
    text: words in the title or conditions; drug: drug name (e.g. letrozole); phase: 1-4; status: e.g. recruiting,
    completed; country: e.g. Egypt; sponsor: part of the sponsor name; registry: e.g. ISRCTN. Returns trials with links."""
    return search_trials_impl(text, drug, phase, status, country, sponsor, registry, limit)


@server.tool()
def get_trial(trial_id: str) -> dict:
    """Full details of one trial by registry number (NCT…, EudraCT, CTIS, ISRCTN…, ACTRN…, IRCT…), with recent changes."""
    return get_trial_impl(trial_id)


@server.tool()
def get_drug(name: str) -> dict:
    """Drug profile: class, mechanism, approvals (FDA, EMA), researched facts and number of fertility trials."""
    return get_drug_impl(name)


@server.tool()
def list_drugs() -> list[dict]:
    """All drug profiles with their number of tracked trials."""
    return [{"id": d["id"], "name": d["name"], "class": d.get("cls"), "trials": len(d.get("trial_ids", []))}
            for d in _load("drugs") if not d.get("generic")]


@server.tool()
def upcoming_readouts(drug: str = "", industry_only: bool = False, months: int = 12) -> dict:
    """Expected primary/study completion dates of running trials in the next `months` months."""
    return upcoming_impl(drug, industry_only, months)


@server.tool()
def recent_changes(days: int = 30) -> list[dict]:
    """Registry changes to tracked trials (status, dates, enrolment …) detected in the last `days` days."""
    from datetime import datetime, timedelta, timezone
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return [{"date": h["detected_at"][:10], "trial": h["registry_id"], "title": h.get("title"), "summary": h.get("summary")}
            for h in _load("history") if h.get("change_type") == "updated" and h.get("detected_at", "") >= since][:100]


if __name__ == "__main__":
    server.run()
