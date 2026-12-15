"""Cross-registry linking: the same trial registered on ClinicalTrials.gov, CTIS and EudraCT.

No record is deleted or merged in the database: each registry record keeps its own
history. This step runs on every export and adds to each trial:

  group_id      id of the combined trial (the primary record's registry_id)
  is_primary    True for the one record shown for the group in lists
  registrations every known registration of the trial (also IDs mentioned by a record
                but not in our dataset, e.g. an NCT number of a trial outside our filters)
  link_reasons  why records were grouped (shown on the trial page and the health page)

Rules, strongest first:
  1. id     a record lists another registry's number as its own (CT.gov secondary IDs,
            CTIS NCT number / transitioned EudraCT number, EudraCT field A.5.2 …)
  2. ctis   CTIS numbers that differ only in the last two digits (resubmissions of one trial)
  3. title  identical long titles in different registries (reviewable, flagged as such)
"""
from __future__ import annotations

import re
from typing import Any, Iterable

NCT_RE = re.compile(r"\bNCT\d{8}\b", re.I)
CTIS_RE = re.compile(r"(?<![\d-])(\d{4}-\d{6}-\d{2}-\d{2})(?![\d-])")
EUDRACT_RE = re.compile(r"(?<![\d-])(\d{4}-\d{6}-\d{2})(?![\d-])")  # not followed by "-NN" (that is CTIS)
# National registries (Phase 2): ISRCTN, ANZCTR, IRCT, ChiCTR, CTRI, jRCT
NATIONAL_ID_RES = [
    ("ISRCTN", re.compile(r"\bISRCTN\d{8}\b", re.I)),
    ("ANZCTR", re.compile(r"\bACTRN\d{14}\b", re.I)),
    ("IRCT", re.compile(r"\bIRCT\d{8,}N\d+\b", re.I)),
    ("ChiCTR", re.compile(r"\bChiCTR[-A-Z]*\d{6,}\b", re.I)),
    ("CTRI", re.compile(r"\bCTRI/\d{4}/\d{2,3}/\d{6}\b", re.I)),
    ("jRCT", re.compile(r"\bjRCT[a-z]?\d{9,10}\b")),
]
REGISTRY_ORDER = {"ClinicalTrials.gov": 0, "CTIS": 1, "EudraCT": 2, "ISRCTN": 3, "ANZCTR": 4, "IRCT": 5}  # richest record first
MIN_TITLE_WORDS = 6
URLS = {
    "ClinicalTrials.gov": "https://clinicaltrials.gov/study/{id}",
    "CTIS": "https://euclinicaltrials.eu/ctis-public/view/{id}",
    "EudraCT": "https://www.clinicaltrialsregister.eu/ctr-search/search?query={id}",
    "ISRCTN": "https://www.isrctn.com/{id}",
    "ANZCTR": "https://www.anzctr.org.au/{id}.aspx",
    "IRCT": "https://en.irct.ir/search/result?query={id}",
    "ChiCTR": "https://www.chictr.org.cn/searchprojEN.html?regno={id}",
    "CTRI": "https://ctri.nic.in/Clinicaltrials/advancesearchmain.php",
    "jRCT": "https://jrct.mhlw.go.jp/en-latest-detail/{id}",
}


def ids_in_text(text: str) -> set[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for m in NCT_RE.finditer(text or ""):
        found.add(("ClinicalTrials.gov", m.group(0).upper()))
    for m in CTIS_RE.finditer(text or ""):
        found.add(("CTIS", m.group(1)))
    for m in EUDRACT_RE.finditer(text or ""):
        found.add(("EudraCT", m.group(1)))
    for registry, pattern in NATIONAL_ID_RES:
        for m in pattern.finditer(text or ""):
            value = m.group(0)
            found.add((registry, value.upper() if registry in ("ISRCTN", "ANZCTR", "IRCT", "CTRI") else value))
    return found


def _get(o: Any, *path: str) -> Any:
    for p in path:
        o = o.get(p) if isinstance(o, dict) else None
    return o


def declared_ids(trial: dict) -> set[tuple[str, str]]:
    """Registry numbers a record declares as its own registrations (identifier fields only,
    never free text such as descriptions, which may cite other trials)."""
    raw = trial.get("raw") or {}
    texts: list[str] = []
    registry = trial.get("registry")
    if registry == "ClinicalTrials.gov":
        ident = _get(raw, "protocolSection", "identificationModule") or {}
        texts.append(str(_get(ident, "orgStudyIdInfo", "id") or ""))
        texts += [str(s.get("id", "")) for s in ident.get("secondaryIdInfos") or [] if isinstance(s, dict)]
    elif registry == "CTIS":
        app = _get(raw, "details", "authorizedApplication") or {}
        texts.append(str(_get(app, "eudraCt", "eudraCtCode") or ""))
        ids = _get(app, "authorizedPartI", "trialDetails", "clinicalTrialIdentifiers") or {}
        secondary = ids.get("secondaryIdentifyingNumbers") or {}
        if isinstance(secondary, dict):
            for value in secondary.values():
                texts.append(str(value.get("number", "") if isinstance(value, dict) else value))
    elif registry == "EudraCT":
        for row in raw.get("fields") or []:
            if len(row) >= 4 and str(row[1]).startswith("A.5"):  # A.5.x: other registry identifiers
                texts += [str(v) for v in row[3]]
        texts.append(str((raw.get("summary") or {}).get("sponsor's protocol code number", "")))
    else:  # national registries keep their other registrations in raw["secondary_ids"]
        texts += [str(x) for x in raw.get("secondary_ids") or []]
    found = set()
    for text in texts:
        found |= ids_in_text(text)
    found.discard((registry, trial.get("registry_id")))
    return found


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


class _UnionFind:
    def __init__(self, keys: Iterable[str]):
        self.parent = {k: k for k in keys}

    def find(self, k: str) -> str:
        while self.parent[k] != k:
            self.parent[k] = self.parent[self.parent[k]]
            k = self.parent[k]
        return k

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def build_trial_groups(trials: list[dict]) -> dict[str, Any]:
    """Annotate trials in place with group fields and return a summary for the health report."""
    key = lambda t: f"{t['registry']}|{t['registry_id']}"
    by_key = {key(t): t for t in trials}
    by_id = {(t["registry"], t["registry_id"]): key(t) for t in trials}
    uf = _UnionFind(by_key)
    reasons: dict[str, list[dict]] = {k: [] for k in by_key}
    external: dict[str, set[tuple[str, str]]] = {k: set() for k in by_key}

    def link(a: str, b: str, method: str, detail: str):
        if method == "title" and uf.find(a) == uf.find(b):
            return  # already linked by registry numbers; the title adds nothing
        uf.union(a, b)
        item = {"method": method, "records": [by_key[a]["registry_id"], by_key[b]["registry_id"]], "detail": detail}
        reasons[a].append(item)

    # 1. Declared registry numbers
    for k, t in by_key.items():
        for reg, rid in declared_ids(t):
            other = by_id.get((reg, rid))
            if other:
                link(k, other, "id", f"{t['registry']} record {t['registry_id']} lists {reg} number {rid}")
            else:
                external[k].add((reg, rid))
    # 2. CTIS resubmissions (same number apart from the last two digits)
    ctis_base: dict[str, list[str]] = {}
    for k, t in by_key.items():
        if t["registry"] == "CTIS" and CTIS_RE.fullmatch(t["registry_id"]):
            ctis_base.setdefault(t["registry_id"][:14], []).append(k)
    for keys in ctis_base.values():
        for other in keys[1:]:
            link(keys[0], other, "ctis", f"CTIS numbers {by_key[keys[0]]['registry_id']} and {by_key[other]['registry_id']} are the same trial (resubmission)")
    # 3. Identical long titles across different registries
    by_title: dict[str, list[str]] = {}
    for k, t in by_key.items():
        nt = _norm_title(t.get("title", ""))
        if len(nt.split()) >= MIN_TITLE_WORDS:
            by_title.setdefault(nt, []).append(k)
    for keys in by_title.values():
        regs = {by_key[k]["registry"] for k in keys}
        if len(keys) < 2 or len(regs) < 2:
            continue
        for other in keys[1:]:
            if by_key[other]["registry"] == by_key[keys[0]]["registry"]:
                continue  # two records in one registry are never merged on title alone
            # Do not join two different ClinicalTrials.gov trials through a title match.
            members = lambda r: {by_key[x]["registry_id"] for x in by_key if uf.find(x) == uf.find(r) and by_key[x]["registry"] == "ClinicalTrials.gov"}
            a_nct, b_nct = members(keys[0]), members(other)
            if a_nct and b_nct and a_nct != b_nct:
                continue
            link(keys[0], other, "title", f"Identical title in {by_key[keys[0]]['registry']} and {by_key[other]['registry']}")

    # Build groups
    groups: dict[str, list[str]] = {}
    for k in by_key:
        groups.setdefault(uf.find(k), []).append(k)
    summary = {"records": len(trials), "groups": len(groups), "linked_groups": 0, "methods": {"id": 0, "ctis": 0, "title": 0},
               "examples": [], "conflicts": []}
    for members in groups.values():
        records = [by_key[k] for k in members]
        # Primary: richest registry first; among CTIS resubmissions an authorised, newest number.
        records.sort(key=lambda t: (REGISTRY_ORDER.get(t["registry"], 9),
                                    t.get("status") == "NOT_AUTHORISED",
                                    -int(t["registry_id"][-2:]) if t["registry"] == "CTIS" else 0))
        primary = records[0]
        group_reasons = [r for k in members for r in reasons[k]]
        regs = [{"registry": t["registry"], "id": t["registry_id"], "url": t.get("source_url") or URLS[t["registry"]].format(id=t["registry_id"]),
                 "status": t.get("status"), "in_dataset": True} for t in records]
        seen = {(r["registry"], r["id"]) for r in regs}
        for k in members:
            for reg, rid in sorted(external[k]):
                if (reg, rid) not in seen:
                    seen.add((reg, rid))
                    regs.append({"registry": reg, "id": rid, "url": URLS[reg].format(id=rid), "status": None, "in_dataset": False})
        for t in records:
            t["group_id"] = primary["registry_id"]
            t["is_primary"] = t is primary
            t["registrations"] = regs
            t["link_reasons"] = group_reasons
        if len(records) > 1:
            summary["linked_groups"] += 1
            for r in group_reasons:
                summary["methods"][r["method"]] += 1
            label = " = ".join(f"{t['registry_id']}" for t in records)
            summary["examples"].append(label)
            active = {"RECRUITING", "NOT_YET_RECRUITING", "ACTIVE_NOT_RECRUITING", "ONGOING", "ENROLLING_BY_INVITATION"}
            states = {t["registry"]: ("active" if t.get("status") in active else "ended" if t.get("status") in {"COMPLETED", "TERMINATED", "WITHDRAWN"} else "other") for t in records}
            if "active" in states.values() and "ended" in states.values():
                summary["conflicts"].append(label + "  (" + ", ".join(f"{r}: {s}" for r, s in states.items()) + ")")
    return summary
