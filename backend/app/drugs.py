"""Drug normalisation, enrichment and profile export.

1. match_drugs(name)   maps a free-text intervention name to catalog drug ids.
2. enrich(drugs)       fetches FDA label facts from openFDA (cached, refreshed monthly).
3. build_drug_data()   adds drug ids to each trial and builds drugs.json for the website.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from app.drug_info import build_auto_fields, fetch_drug_info, load_research
from app.drug_catalog import CATALOG, EXCLUDE_PATTERNS, FALLBACK_JUNK, FORM_WORDS

DRUG_TYPES = {"DRUG", "BIOLOGICAL", "COMBINATION_PRODUCT", "DIETARY_SUPPLEMENT", "GENETIC"}
OPENFDA = "https://api.fda.gov/drug/label.json"
REFRESH_DAYS = 30


def normalize(text: str) -> str:
    t = text.lower()
    t = t.replace("®", " ").replace("™", " ").replace("α", "alfa").replace("β", "beta").replace("µ", "u").replace("μ", "u")
    t = re.sub(r"\balpha\b", "alfa", t)
    t = re.sub(r"[-_/,;:+().\[\]]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _compile() -> list[tuple[dict, re.Pattern]]:
    compiled = []
    for entry in CATALOG:
        phrases = sorted({normalize(a) for a in entry["aliases"]}, key=len, reverse=True)
        pattern = re.compile(r"(?<![a-z0-9])(" + "|".join(re.escape(p) for p in phrases) + r")(?![a-z0-9])")
        compiled.append((entry, pattern))
    return compiled


_COMPILED = _compile()
_BY_ID = {e["id"]: e for e in CATALOG}
_EXCLUDE = [re.compile(p) for p in EXCLUDE_PATTERNS]
# A generic entry is dropped when a specific entry of a related family also matched.
_GENERIC_SUPPRESSORS = {"gonadotropin": {"fsh", "hmg", "lh", "hcg", "gnrh-agonist", "gnrh-antagonist"}}


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def _fallback_name(raw: str) -> str | None:
    """Clean an unmatched name into a drug name, or None when it looks like an arm label."""
    t = re.sub(r"\(.*?\)", " ", raw.lower())
    t = re.sub(r"\d+(\.\d+)?\s*(mg|mcg|ug|µg|μg|g|iu|ml|%|units?)\b", " ", t)
    t = normalize(t)
    t = re.sub(r"\b\d+(\.\d+)?\b", " ", t)
    words = [w for w in t.split() if w not in FORM_WORDS]
    t = " ".join(words).strip()
    if len(t) < 3 or not re.search(r"[a-z]{3}", t) or len(words) > 4:
        return None
    if any(re.search(rf"\b{re.escape(j)}\b", t) for j in FALLBACK_JUNK):
        return None
    return t


RESEARCH_CODE = re.compile(r"^\s*([A-Za-z]{1,6})[\s-]?(\d{2,6})([A-Za-z]?)\b(.*)$")
CODE_NOT_DRUG = re.compile(r"^(?:covid|sars|hiv|hpv|il|cd|cyp|day|week|visit|arm|group|cohort|phase|dose|level|step|part|stage|v|n|p|t|"
                           r"one|two|three|four|five|six|seven|eight|nine|ten|twice|once)$", re.I)


def _research_code(part: str):
    """(display name, id key) when an intervention name is a research code, with at most form words after it."""
    m = RESEARCH_CODE.match(part.strip())
    if not m or CODE_NOT_DRUG.match(m.group(1)):
        return None
    rest = [w for w in normalize(m.group(4)).split() if w not in FORM_WORDS and not re.fullmatch(r"\d+(\.\d+)?|mg|mcg|ug|g|iu|ml", w)]
    if len(rest) > 2:
        return None  # "AB 12 weeks of treatment …": not a code
    if not (m.group(1).isupper() or len(m.group(2)) >= 4):
        return None  # "Omifin 50" is a brand and a dose; codes are written in capitals (FB-301) or have long numbers
    letters, digits, suffix = m.group(1).upper(), m.group(2), m.group(3).upper()
    sep = "-" if re.search(r"[A-Za-z][\s-]\d", m.group(0)) else ""
    return f"{letters}{sep}{digits}{suffix}", f"{letters}{digits}{suffix}".lower()


def match_drugs(name: str) -> list[dict]:
    """Return [{id, name, cls, ...}] for every drug mentioned in an intervention name."""
    norm = normalize(name)
    if not norm:
        return []
    matched = [entry for entry, pattern in _COMPILED if pattern.search(norm)]
    if matched:
        specific_families = {e["family"] for e in matched if not e.get("generic")}
        kept = []
        for e in matched:
            if e.get("generic"):
                if e["family"] in specific_families:
                    continue
                other_families = {o["family"] for o in matched if o is not e}
                if _GENERIC_SUPPRESSORS.get(e["family"], set()) & other_families:
                    continue
            kept.append(e)
        return kept
    if any(p.search(norm) for p in _EXCLUDE):
        return []
    results = []
    for part in re.split(r"\s\+\s|\+|;|\bplus\b|\bversus\b|\bvs\b", name, flags=re.I):
        code = _research_code(part)
        if code:  # "FB-301", "FB 301 capsule", "RPN-002", "LY01005": one drug per code, however it is written
            results.append({"id": "x-" + code[1], "name": code[0], "cls": "", "family": "other", "aliases": [code[0], code[1]],
                            "fda": code[0], "about": "", "uncatalogued": True, "research_code": True})
            continue
        cleaned = _fallback_name(part)
        if cleaned:
            results.append({"id": "x-" + slugify(cleaned), "name": cleaned.title() if cleaned.islower() else cleaned,
                            "cls": "", "family": "other", "aliases": [cleaned], "fda": cleaned, "about": "", "uncatalogued": True})
    return results


_PLACEBO = re.compile(r"\b(placebo|sham|vehicle|dummy)\b", re.I)


def _arm_texts(item: dict, trial: dict) -> list[str]:
    """Labels and descriptions of the trial arms that give this intervention (ClinicalTrials.gov), skipping placebo arms."""
    arms = (((trial.get("raw") or {}).get("protocolSection") or {}).get("armsInterventionsModule") or {}).get("armGroups") or []
    name = str(item.get("name", "")).strip().lower()
    out = []
    for arm in arms:
        refs = [str(r).split(":", 1)[-1].strip().lower() for r in arm.get("interventionNames") or []]
        if name and name in refs and str(arm.get("type", "")).upper() not in ("PLACEBO_COMPARATOR", "SHAM_COMPARATOR", "NO_INTERVENTION"):
            out += [str(arm.get("label") or ""), str(arm.get("description") or "")]
    return [t for t in out if t]


def _form_only(name: str) -> bool:
    """True when a name only describes a dosage form, e.g. "Intravaginal gel", "Vaginal product", "Study drug 4%"."""
    t = normalize(re.sub(r"\d+(\.\d+)?\s*(mg|mcg|ug|g|iu|ml|%)?", " ", name.lower()))
    return not [w for w in t.split() if w not in FORM_WORDS and w not in ("test", "active", "experimental", "n", "a", "na", "the", "of", "for")]


def match_intervention(item: dict, trial: dict) -> list[dict]:
    """Drugs given by one intervention.

    Catalogued names come first, looked for in the intervention name, then its other names. When the
    name only describes a dosage form ("Intravaginal gel", "Vaginal product") the drug is often named only
    in the description or the arm label ("Gel PKB171 200 mg (equivalent to 4% pentoxifylline)"), so those
    are searched too, never for placebo interventions. Unknown names fall back to an uncatalogued profile.
    """
    name = str(item.get("name", ""))
    others = [str(n) for n in item.get("other_names", []) or []]
    # A short name such as "Gel PKB171 placebo" or "Letrozole placebo" is a dummy, not the drug. Longer names
    # ("Clomiphene tablets and decoction placebo") still name a real drug, so they are kept.
    dummy = lambda text: bool(_PLACEBO.search(text)) and len(normalize(text).split()) <= 4
    is_placebo = any(_PLACEBO.search(t) for t in [name, *others])
    name = "" if dummy(name) else name
    others = [o for o in others if not dummy(o)]
    catalogued = lambda text: [e for e in match_drugs(text) if not e.get("uncatalogued")]
    for text in [name, " ; ".join(others)]:  # all other names together: "recombinant hCG", "recombinant FSH" → both
        found = catalogued(text)
        if found:
            return found
    if not is_placebo and _form_only(name):
        for text in [str(item.get("description") or ""), *_arm_texts(item, trial)]:
            found = catalogued(text)
            if found:
                return found
    for text in [name, *others]:
        found = match_drugs(text)
        if found:
            return found
    return []


# ---------------------------------------------------------------------------
# openFDA enrichment
# ---------------------------------------------------------------------------
def _first(values: Any, limit: int = 0) -> str:
    text = values[0] if isinstance(values, list) and values else (values or "")
    text = re.sub(r"\s+", " ", str(text)).strip()
    text = re.sub(r"^\d+(\.\d+)?\s+(INDICATIONS (AND|&) USAGE|MECHANISM OF ACTION|Mechanism of Action)\s*", "", text, flags=re.I)
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


QUERY_VERSION = "v2"  # bump to re-fetch every cached label after changing the lookup rules


def _label_queries(generic: str) -> list[str]:
    """Most specific first: exact single-ingredient prescription label, then looser matches."""
    exact = f'openfda.generic_name.exact:"{generic.upper()}"'
    loose = f'openfda.generic_name:"{generic}"'
    rx = 'openfda.product_type:"HUMAN PRESCRIPTION DRUG"'
    return [f"{exact} AND {rx}", exact, f"{loose} AND {rx}", loose]


def _fetch_label(client: httpx.Client, generic: str) -> dict | None:
    try:
        label, query = None, None
        for q in _label_queries(generic):
            resp = client.get(OPENFDA, params={"search": q, "limit": 1})
            time.sleep(0.3)
            if resp.status_code == 404:
                continue
            resp.raise_for_status()
            label, query = resp.json()["results"][0], q
            break
        if label is None:
            return {}
        brands = client.get(OPENFDA, params={"search": query, "count": "openfda.brand_name.exact", "limit": 15})
        brand_names = [b["term"] for b in brands.json().get("results", [])] if brands.status_code == 200 else []
        time.sleep(0.3)
    except (httpx.HTTPError, KeyError, IndexError, ValueError):
        return None  # network / API problem: try again next run
    o = label.get("openfda", {})
    generic_lower = generic.lower()
    return {
        "generic_name": _first(o.get("generic_name")),
        "brand_names": sorted({b.title() if b.isupper() else b for b in brand_names
                               if generic_lower.split()[0] not in b.lower() and len(b) <= 40})[:12],
        "manufacturers": sorted(set(o.get("manufacturer_name", [])))[:8],
        "pharm_class_epc": [c.replace(" [EPC]", "") for c in o.get("pharm_class_epc", [])],
        "pharm_class_moa": [c.replace(" [MoA]", "") for c in o.get("pharm_class_moa", [])],
        "route": [r.title() for r in o.get("route", [])],
        "rxcui": (o.get("rxcui") or [None])[0],
        "unii": (o.get("unii") or [None])[0],
        "set_id": label.get("set_id"),
        "exact_match": query.startswith("openfda.generic_name.exact"),
        "indications": _first(label.get("indications_and_usage"), 1200),
        "mechanism": _first(label.get("mechanism_of_action"), 900),
        "boxed_warning": _first(label.get("boxed_warning"), 600),
    }


def enrich(drugs: dict[str, dict], cache_path: Path, max_lookups: int = 250) -> dict[str, dict]:
    """Return {drug_id: fda_info}. Results (including 'not found') are cached for REFRESH_DAYS."""
    cache: dict[str, dict] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    now = datetime.now(timezone.utc)
    lookups = 0
    with httpx.Client(timeout=30, headers={"User-Agent": "FertilityTrialsResearch/0.4"}) as client:
        for drug_id, drug in sorted(drugs.items(), key=lambda kv: -len(kv[1]["trial_ids"])):
            generic = drug.get("fda")
            if not generic:
                continue
            cached = cache.get(drug_id)
            if cached and cached.get("query") == f"{QUERY_VERSION}:{generic}":
                fetched = datetime.fromisoformat(cached["fetched_at"])
                if now - fetched < timedelta(days=REFRESH_DAYS):
                    continue
            if lookups >= max_lookups:
                break
            lookups += 1
            info = _fetch_label(client, generic)
            if info is None:
                continue
            cache[drug_id] = {"query": f"{QUERY_VERSION}:{generic}", "fetched_at": now.isoformat(), "label": info or None}
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(f"openFDA: {lookups} lookups, {sum(1 for c in cache.values() if c.get('label'))} drugs with label data")
    return {k: v["label"] for k, v in cache.items() if v.get("label")}


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------
def build_drug_data(trials: list[dict], cache_path: Path, fetch: bool = True) -> list[dict]:
    """Annotate trials in place with drug ids and return the drug list for drugs.json."""
    drugs: dict[str, dict] = {}
    for trial in trials:
        per_intervention: list[list[str]] = []
        ids: list[str] = []
        for item in trial.get("interventions", []):
            found: list[str] = []
            if str(item.get("type", "")).upper() in DRUG_TYPES:
                names = [str(item.get("name", ""))]
                for entry in match_intervention(item, trial):
                    d = drugs.setdefault(entry["id"], {
                        "id": entry["id"], "name": entry["name"], "cls": entry.get("cls", ""),
                        "about": entry.get("about", ""), "generic": bool(entry.get("generic")),
                        "uncatalogued": bool(entry.get("uncatalogued")), "fda": entry.get("fda"), "chembl": entry.get("chembl"),
                        "research_code": bool(entry.get("research_code")),
                        "aliases": [a for a in entry.get("aliases", []) if a.lower() != entry["name"].lower()],
                        "names_seen": {}, "trial_ids": [],
                    })
                    d["names_seen"][names[0].strip()] = d["names_seen"].get(names[0].strip(), 0) + 1
                    if trial["registry_id"] not in d["trial_ids"]:
                        d["trial_ids"].append(trial["registry_id"])
                    if entry["id"] not in found:
                        found.append(entry["id"])
            per_intervention.append(found)
            ids.extend(i for i in found if i not in ids)
        trial["drug_ids"] = ids
        trial["intervention_drug_ids"] = per_intervention

    if fetch:
        labels = enrich(drugs, cache_path)
    else:  # offline: use cached FDA labels
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
        except ValueError:
            cached = {}
        labels = {k: v["label"] for k, v in cached.items() if isinstance(v, dict) and v.get("label")}
    info_path = cache_path.parent / "drug_info.json"
    if fetch:
        infos = fetch_drug_info(drugs, info_path)
    else:  # offline: use whatever is cached
        try:
            infos = {k: v for k, v in json.loads(info_path.read_text(encoding="utf-8")).items()} if info_path.exists() else {}
        except ValueError:
            infos = {}
    research = load_research(Path(__file__).resolve().parent.parent / "data" / "drug_research.json")
    trials_by_id = {t["registry_id"]: t for t in trials}
    out = []
    for drug_id, d in drugs.items():
        label = labels.get(drug_id)
        # Uncatalogued names only become profiles when openFDA recognises them or they recur. A research code
        # (FB-301, RPN-002) names one investigational drug, so a single trial is enough.
        if d["uncatalogued"] and not label and len(d["trial_ids"]) < 2 and not d.get("research_code"):
            for trial in trials:
                if drug_id in trial.get("drug_ids", []):
                    trial["drug_ids"].remove(drug_id)
                    trial["intervention_drug_ids"] = [[x for x in grp if x != drug_id] for grp in trial["intervention_drug_ids"]]
            continue
        if d["uncatalogued"] and label and label.get("pharm_class_epc"):
            d["cls"] = label["pharm_class_epc"][0]
        names = sorted(d["names_seen"].items(), key=lambda kv: -kv[1])
        out.append({
            "id": drug_id, "name": d["name"], "cls": d["cls"], "about": d["about"],
            "generic": d["generic"], "uncatalogued": d["uncatalogued"],
            "names_seen": [n for n, _ in names[:15]], "trial_ids": d["trial_ids"], "fda": label,
            "auto": build_auto_fields(d, label, infos.get(drug_id), [trials_by_id[i] for i in d["trial_ids"] if i in trials_by_id]),
            "research": research.get(drug_id),
        })
    out.sort(key=lambda x: (-len(x["trial_ids"]), x["name"]))
    try:  # US and EU approvals (Drugs@FDA + EMA); never blocks the export
        from app.approvals import attach_approvals, load_ema
        attach_approvals(out, infos, load_ema(cache_path.parent / "ema_medicines.json", fetch=fetch))
        from app.approvals import attach_patents, load_orange_book, load_use_codes
        attach_patents(out, load_orange_book(cache_path.parent / "orange_book.json", fetch=fetch, drugs=out), load_use_codes(fetch=fetch))
    except Exception as exc:  # noqa: BLE001
        print(f"Approvals could not be added: {type(exc).__name__}: {exc}")
    return out
