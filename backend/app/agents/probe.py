"""Agent health probes: a small live test of each registry agent.

A probe answers two questions separately:
  1. Can we reach the registry?            (network / HTTP status)
  2. Can the agent still read what it gets? (response format + parsing a sample trial)

Question 2 is what catches silent breakage: a registry that changes its page layout
or API fields still answers "200 OK", but the agent would quietly collect nothing or
collect empty fields. Probes never raise; every step is reported.
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from app.agents import ctis as ctis_mod
from app.agents import eudract as eudract_mod
from app.agents.clinicaltrials_gov import API as CTGOV_API, ClinicalTrialsGovAgent

TIMEOUT = 30
PROBE_TERM = "infertility"


class _Steps:
    def __init__(self):
        self.items: list[dict[str, Any]] = []

    async def run(self, name: str, kind: str, fn: Callable[[], Awaitable[str]]) -> bool:
        """kind: 'reach' (network) or 'parse' (format/parsing). Returns True when the step passed."""
        start = time.perf_counter()
        try:
            detail = await fn()
            ok = True
        except AssertionError as exc:
            ok, detail = False, str(exc) or "Unexpected response"
        except httpx.HTTPStatusError as exc:
            ok, detail = False, f"HTTP {exc.response.status_code}"
        except (httpx.HTTPError, OSError) as exc:
            ok, detail = False, f"{type(exc).__name__}: {exc}"[:200] or type(exc).__name__
        except Exception as exc:  # parsing code raised: the format changed
            ok, detail = False, f"{type(exc).__name__}: {exc}"[:200]
        self.items.append({"name": name, "kind": kind, "ok": ok, "detail": detail,
                           "ms": round((time.perf_counter() - start) * 1000)})
        return ok

    def result(self, agent: str, registry: str) -> dict[str, Any]:
        reach_failed = any(not s["ok"] and s["kind"] == "reach" for s in self.items)
        parse_failed = any(not s["ok"] and s["kind"] == "parse" for s in self.items)
        status = "fail" if reach_failed or parse_failed else "ok"
        if reach_failed:
            summary = "Registry could not be reached"
        elif parse_failed:
            summary = "Registry reachable, but the agent could not read the response (format may have changed)"
        else:
            summary = "Reachable and parsing correctly"
        return {"agent": agent, "registry": registry, "status": status, "summary": summary,
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "duration_ms": sum(s["ms"] for s in self.items), "steps": self.items}


async def probe_ctgov(client: httpx.AsyncClient) -> dict[str, Any]:
    steps, state = _Steps(), {}

    async def reach():
        r = await client.get(CTGOV_API, params={"query.term": PROBE_TERM, "pageSize": 1, "countTotal": "true", "format": "json"})
        r.raise_for_status()
        state["payload"] = r.json()
        return f"HTTP {r.status_code}, {state['payload'].get('totalCount', '?')} matching studies"

    async def fmt():
        studies = state["payload"].get("studies")
        assert isinstance(studies, list) and studies, "No 'studies' list in the API response"
        nct = studies[0].get("protocolSection", {}).get("identificationModule", {}).get("nctId")
        assert nct, "Study record has no protocolSection.identificationModule.nctId"
        state["study"], state["nct"] = studies[0], nct
        return f"API v2 format OK (sample {nct})"

    async def parse():
        t = ClinicalTrialsGovAgent()._normalize(state["study"], state["nct"])
        missing = [f for f in ("title", "status", "sponsor") if not getattr(t, f)]
        assert not missing, f"Sample trial parsed without: {', '.join(missing)}"
        return f"Parsed '{t.title[:60]}'"

    if await steps.run("Reach ClinicalTrials.gov API", "reach", reach):
        if await steps.run("Response format", "parse", fmt):
            await steps.run("Parse a sample trial", "parse", parse)
    return steps.result("clinicaltrials.gov", "ClinicalTrials.gov")


async def probe_ctis(client: httpx.AsyncClient) -> dict[str, Any]:
    steps, state = _Steps(), {}

    async def reach():
        payload = {"pagination": {"page": 1, "size": 5}, "sort": {"property": "decisionDate", "direction": "DESC"},
                   "searchCriteria": {"containAny": PROBE_TERM}}
        r = await client.post(ctis_mod.SEARCH_URL, json=payload, headers=ctis_mod.HEADERS)
        r.raise_for_status()
        state["search"] = r.json()
        total = state["search"].get("pagination", {}).get("totalRecords", "?")
        return f"HTTP {r.status_code}, {total} matching trials"

    async def fmt():
        rows = state["search"].get("data")
        assert isinstance(rows, list) and rows, "No 'data' rows in the search response"
        missing = [k for k in ("ctNumber", "ctTitle", "trialPhase", "sponsor") if k not in rows[0]]
        assert not missing, f"Search rows no longer have: {', '.join(missing)}"
        state["row"] = rows[0]
        return f"Search format OK (sample {rows[0]['ctNumber']})"

    async def detail():
        r = await client.get(ctis_mod.DETAIL_URL.format(ct_number=state["row"]["ctNumber"]), headers=ctis_mod.HEADERS)
        r.raise_for_status()
        state["detail"] = r.json()
        assert isinstance(state["detail"], dict) and "authorizedApplication" in state["detail"], \
            "Trial record has no 'authorizedApplication' section"
        return f"Trial record retrieved ({round(len(r.content) / 1024)} KB)"

    async def parse():
        t = ctis_mod.normalize_ctis(state["row"], state["detail"])
        assert t is not None, "Sample trial produced no record (no medicinal product found)"
        missing = [label for label, ok in (("title", t.title), ("sponsor", t.sponsor), ("phase", t.phase),
                                           ("medicines", t.interventions), ("status", t.status != "UNKNOWN")) if not ok]
        assert not missing, f"Sample trial parsed without: {', '.join(missing)}"
        return f"Parsed '{t.title[:50]}' — {t.interventions[0]['name']}, {t.raw.get('registry_status')}"

    if await steps.run("Reach CTIS search API", "reach", reach):
        if await steps.run("Search response format", "parse", fmt):
            if await steps.run("Retrieve a trial record", "parse", detail):
                await steps.run("Parse a sample trial", "parse", parse)
    return steps.result("ctis", "CTIS")


async def probe_eudract(client: httpx.AsyncClient) -> dict[str, Any]:
    steps, state = _Steps(), {}

    async def reach():
        r = await client.get(eudract_mod.SEARCH_URL, params={"query": PROBE_TERM, "dateFrom": "2015-01-01"},
                             headers=eudract_mod.HEADERS)
        r.raise_for_status()
        state["html"] = r.text
        return f"HTTP {r.status_code}"

    async def fmt():
        parser = eudract_mod._parse_page(state["html"])
        links = [(m.group(1), m.group(2)) for href, _ in parser.links if (m := eudract_mod.LINK_RE.search(href or ""))]
        assert links, "No trial protocol links found on the search page (page layout may have changed)"
        state["link"] = next((link for link in links if link[1].upper() != "3RD"), links[0])
        return f"Search page OK ({len({l[0] for l in links})} trials on page 1)"

    async def page():
        trial_id, country = state["link"]
        r = await client.get(eudract_mod.TRIAL_URL.format(eudract=trial_id, country=country), headers=eudract_mod.HEADERS)
        r.raise_for_status()
        state["page"], state["id"], state["country"] = r.text, trial_id, country.upper()
        return f"Protocol page retrieved ({trial_id}/{country})"

    async def parse():
        t = eudract_mod.normalize_eudract(state["id"], state["country"], "", state["page"], 2000)
        assert t is not None, "Protocol page has no full title (A.3): page layout may have changed"
        named = [i for i in t.interventions if "not published" not in i["name"]]
        missing = [label for label, ok in (("sponsor", t.sponsor), ("phase", t.phase), ("medicine names", named),
                                           ("status", t.status != "UNKNOWN")) if not ok]
        assert not missing, f"Sample trial parsed without: {', '.join(missing)}"
        return f"Parsed '{t.title[:50]}' — {t.sponsor}, {', '.join(t.phase)}"

    if await steps.run("Reach EU Clinical Trials Register", "reach", reach):
        if await steps.run("Search page format", "parse", fmt):
            if await steps.run("Open a protocol page", "parse", page):
                await steps.run("Parse a sample trial", "parse", parse)
    return steps.result("eudract", "EudraCT")


PROBES = {"clinicaltrials.gov": probe_ctgov, "ctis": probe_ctis, "eudract": probe_eudract}


async def probe_all(only: list[str] | None = None) -> list[dict[str, Any]]:
    keys = only or list(PROBES)
    async with httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=True,
                                 headers={"User-Agent": "FertilityTrialsResearch/1.0 (health probe)"}) as client:
        return list(await asyncio.gather(*(PROBES[k](client) for k in keys)))


if __name__ == "__main__":
    import json
    print(json.dumps(asyncio.run(probe_all()), indent=2))
