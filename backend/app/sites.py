"""Study sites with coordinates, and competing trials nearby (Phase 2).

ClinicalTrials.gov gives each site a geoPoint (lat/lon). For every trial we list its sites and the other
tracked trials that recruit within RADIUS_KM of any of them, the way site-selection teams look for
"competing studies within 25 km". Trials registered in several registries count once (by group).

Writes sites.json:
  {"radius_km": 25, "generated_at": …,
   "trials": {trial_id: {"sites": [[name, city, country, lat, lon, status], …],
                         "nearby": [[other_trial_id, km, other_site_name, same_drug], …]}}}
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

RADIUS_KM = 25
ACTIVE = {"RECRUITING", "NOT_YET_RECRUITING", "ENROLLING_BY_INVITATION", "ACTIVE_NOT_RECRUITING", "ONGOING"}
MAX_NEARBY = 25
CELL = 0.5  # degrees; a 25 km circle always lies within the 3x3 cells around a point


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def trial_sites(trial: dict) -> list[list[Any]]:
    out = []
    raw = trial.get("raw") or {}
    locs = (((raw.get("protocolSection") or {}).get("contactsLocationsModule") or {}).get("locations")) or []
    for loc in locs:
        geo = loc.get("geoPoint") or {}
        if isinstance(geo.get("lat"), (int, float)) and isinstance(geo.get("lon"), (int, float)):
            out.append([loc.get("facility") or loc.get("city") or "Site", loc.get("city") or "", loc.get("country") or "",
                        round(geo["lat"], 5), round(geo["lon"], 5), loc.get("status") or ""])
    return out


def build_sites(trials: list[dict]) -> dict[str, Any]:
    by_id: dict[str, dict] = {}
    for t in trials:
        sites = trial_sites(t)
        if sites:
            by_id[t["registry_id"]] = {"sites": sites, "nearby": []}
    group = {t["registry_id"]: t.get("group_id") or t["registry_id"] for t in trials}
    drugs = {t["registry_id"]: set(t.get("drug_ids") or []) for t in trials}
    active = {t["registry_id"] for t in trials if t.get("status") in ACTIVE}
    grid: dict[tuple[int, int], list[tuple[str, int]]] = defaultdict(list)
    for rid, entry in by_id.items():
        if rid not in active:
            continue
        for i, s in enumerate(entry["sites"]):
            grid[(int(s[3] // CELL), int(s[4] // CELL))].append((rid, i))
    for rid, entry in by_id.items():
        best: dict[str, tuple[float, str]] = {}
        for s in entry["sites"]:
            cx, cy = int(s[3] // CELL), int(s[4] // CELL)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for other, j in grid.get((cx + dx, cy + dy), []):
                        if group.get(other) == group.get(rid):
                            continue
                        o = by_id[other]["sites"][j]
                        km = _km((s[3], s[4]), (o[3], o[4]))
                        g = group.get(other, other)
                        if km <= RADIUS_KM and (g not in best or km < best[g][0]):
                            best[g] = (km, other, o[0])
        ranked = sorted(best.values(), key=lambda x: x[0])[:MAX_NEARBY]
        entry["nearby"] = [[other, round(km, 1), site, bool(drugs.get(rid, set()) & drugs.get(other, set()))] for km, other, site in ranked]
    return {"radius_km": RADIUS_KM, "generated_at": datetime.now(timezone.utc).isoformat(), "trials": by_id}
