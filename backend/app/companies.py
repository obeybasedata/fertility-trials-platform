"""One company per sponsor, however the registries spell it.

Each trial's lead sponsor (and its industry collaborators) is resolved to a company:
1. the spellings listed for the company in data/company_sources.json (the industry sheet),
2. the hand-checked spellings in data/sponsor_aliases.json,
3. otherwise a normalised name (case, punctuation and legal suffixes such as Ltd, Inc, S.A. ignored),
so "Ferring Pharmaceuticals" and "Ferring Pharmaceuticals A/S" become one company page.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
LEGAL = r"(?:inc|incorporated|ltd|limited|llc|l\.?l\.?c|plc|co|company|corp|corporation|gmbh|ag|sa|s\.?a|s\.?a\.?s|sas|spa|s\.?p\.?a|srl|s\.?r\.?l|s\.?l|bv|b\.?v|nv|n\.?v|a/?s|ab|oy|kg|kgaa|pvt|private|pte|pty|sarl|sl|aps)"
ACTIVE = {"RECRUITING", "NOT_YET_RECRUITING", "ACTIVE_NOT_RECRUITING", "ENROLLING_BY_INVITATION", "ONGOING", "AUTHORISED", "AUTHORIZED"}


def norm_key(name: str) -> str:
    s = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"[.,;:'\"&/\\-]+", " ", s)
    words = [w for w in s.split() if w]
    while len(words) > 1 and (re.fullmatch(LEGAL, words[-1]) or len(words[-1]) == 1):
        words.pop()  # "A/S", "S.A.", "Ltd" … (split into single letters above)
    return " ".join(words)


def slug(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:80] or "company"


def _load(name: str) -> dict:
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


class Resolver:
    def __init__(self):
        self.exact: dict[str, tuple[str, str]] = {}
        self.sheet: dict[str, dict] = {}
        types: dict[str, str] = {}
        for spelling, v in (_load("sponsor_aliases.json").get("aliases") or {}).items():
            self.exact[spelling.lower()] = (v["company"], v.get("type") or "")
            types.setdefault(v["company"], v.get("type") or "")
        for c in _load("company_sources.json").get("companies", []):
            self.sheet[c["company"]] = c
            for s in c.get("sponsor_names") or []:
                self.exact[s.lower()] = (c["company"], types.get(c["company"]) or "Pharma / biotech")
        self.by_key = {norm_key(k): v for k, v in self.exact.items()}

    def resolve(self, sponsor: str) -> tuple[str, str] | None:
        if not sponsor or not sponsor.strip():
            return None
        hit = self.exact.get(sponsor.lower()) or self.by_key.get(norm_key(sponsor))
        if hit:
            return hit
        return (re.sub(r"\s+", " ", sponsor).strip(), "")


def _collaborators(t: dict) -> list[str]:
    m = ((t.get("raw") or {}).get("protocolSection") or {}).get("sponsorCollaboratorsModule") or {}
    return [c.get("name", "") for c in m.get("collaborators") or [] if c.get("class") == "INDUSTRY" and c.get("name")]


def build_companies(trials: list[dict], drugs: list[dict]) -> list[dict]:
    """Company records; also sets trial["company_id"] on every trial."""
    res = Resolver()
    drug_names = {d["id"]: d["name"] for d in drugs}
    comp: dict[str, dict] = {}
    key_of_name: dict[str, str] = {}

    def get(name: str, typ: str) -> dict:
        k = key_of_name.get(name) or norm_key(name)
        key_of_name[name] = k
        if k not in comp:
            comp[k] = {"name": name, "type": typ, "spellings": Counter(), "lead": [], "collab": [], "industry_votes": Counter()}
        if typ and not comp[k]["type"]:
            comp[k]["type"] = typ
        return comp[k]

    groups: dict[str, list[dict]] = defaultdict(list)
    for t in trials:
        groups[t.get("group_id") or t["registry_id"]].append(t)
    for gid, recs in groups.items():
        prim = next((r for r in recs if r.get("is_primary")), recs[0])
        hit = res.resolve(prim.get("sponsor") or "")
        if hit:
            c = get(*hit)
            c["lead"].append(prim)
            c["spellings"][prim.get("sponsor")] += 1
            c["industry_votes"][(prim.get("sponsor_type") or "").lower() == "industry"] += 1
            for r in recs:
                r["company_id"] = slug(c["name"])
        for coll in {n for r in recs for n in _collaborators(r)}:
            hit2 = res.resolve(coll)
            if hit2 and (not hit or norm_key(hit2[0]) != norm_key(hit[0])):
                c2 = get(*hit2)
                c2["collab"].append(prim)
                c2["spellings"][coll] += 1
                c2["industry_votes"][True] += 1

    out, used = [], set()
    for k, c in comp.items():
        sid = slug(c["name"])
        while sid in used:
            sid += "-2"
        used.add(sid)
        lead, collab = c["lead"], c["collab"]
        all_t = lead + collab
        industry = c["industry_votes"][True] >= c["industry_votes"][False] and bool(c["industry_votes"][True])
        typ = c["type"] or ("Pharma / biotech" if industry else "Academic / hospital / other")
        sheet = res.sheet.get(c["name"]) or {}
        drug_count = Counter(d for t in all_t for d in (t.get("drug_ids") or []))
        out.append({
            "id": sid, "name": c["name"], "type": typ, "industry": industry,
            "spellings": [s for s, _ in c["spellings"].most_common()],
            "trial_ids": sorted({t["registry_id"] for t in lead}),
            "collab_trial_ids": sorted({t["registry_id"] for t in collab}),
            "active": sum(1 for t in all_t if (t.get("status") or "").upper() in ACTIVE),
            "drugs": [{"id": d, "name": drug_names.get(d, d), "trials": n} for d, n in drug_count.most_common()],
            "phases": dict(Counter("/".join(t.get("phase") or []) or "NA" for t in all_t)),
            "countries": [c_ for c_, _ in Counter(x for t in all_t for x in (t.get("country_names") or [])).most_common(12)],
            "first_year": min((t.get("start_date") or "9999")[:4] for t in all_t) if all_t else None,
            "last_update": max((t.get("last_updated") or "") for t in all_t) if all_t else None,
            "website": sheet.get("website") or "", "press_pages": sheet.get("press_pages") or [],
            "investor_pages": sheet.get("investor_pages") or [], "note": sheet.get("note") or "",
            "in_sheet": bool(sheet),
        })
        for t in lead:
            t["company_id"] = sid
    out.sort(key=lambda c: (-len(c["trial_ids"]) - len(c["collab_trial_ids"]), c["name"].lower()))
    return out
