"""Automatic drug-profile fields from public sources (cached, refreshed monthly).

  ChEMBL    modality, mechanism of action, first approval year, approved indications,
            synonyms (research codes, trade names), ATC code, USAN stem
  Drugs@FDA original US approval (NDA/BLA, not generics): date and company

Together with the FDA label (drugs.py) and the trials themselves these fill the
"Drug profile" field grid. Researched fields (regulatory status, patents …) come
from data/drug_research.json and on-site edits; they are never guessed here.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

CHEMBL = "https://www.ebi.ac.uk/chembl/api/data"
DRUGSFDA = "https://api.fda.gov/drug/drugsfda.json"
REFRESH_DAYS = 30
VERSION = "v2"


def _chembl(client: httpx.Client, names: list[str]) -> dict | None:
    """Exact preferred-name match first; returns {} when ChEMBL has no such molecule, None on network error."""
    try:
        mol = None
        for name in names:
            r = client.get(f"{CHEMBL}/molecule.json", params={"pref_name__iexact": name, "limit": 1})
            r.raise_for_status()
            found = r.json().get("molecules") or []
            if found:
                mol = found[0]
                break
            time.sleep(0.2)
        if not mol:
            return {}
        cid = mol["molecule_chembl_id"]
        mech = client.get(f"{CHEMBL}/mechanism.json", params={"molecule_chembl_id": cid, "limit": 20}).json().get("mechanisms", [])
        ind = client.get(f"{CHEMBL}/drug_indication.json", params={"molecule_chembl_id": cid, "limit": 200}).json().get("drug_indications", [])
        time.sleep(0.2)
    except (httpx.HTTPError, ValueError, KeyError):
        return None
    synonyms = mol.get("molecule_synonyms") or []
    approved_ind = sorted({i["efo_term"] for i in ind if float(i.get("max_phase_for_ind") or 0) >= 4 and i.get("efo_term")})
    studied_ind = sorted({i["efo_term"] for i in ind if 0 < float(i.get("max_phase_for_ind") or 0) < 4 and i.get("efo_term")})
    routes = [r for r, flag in (("Oral", mol.get("oral")), ("Parenteral", mol.get("parenteral")), ("Topical", mol.get("topical"))) if flag]
    return {
        "chembl_id": cid,
        "pref_name": mol.get("pref_name"),
        "modality": mol.get("molecule_type"),
        "max_phase": float(mol["max_phase"]) if mol.get("max_phase") not in (None, "") else None,
        "first_approval": mol.get("first_approval"),
        "atc": mol.get("atc_classifications") or [],
        "usan_stem": mol.get("usan_stem_definition"),
        "black_box_warning": bool(mol.get("black_box_warning")),
        "routes": routes,
        "mechanisms": sorted({m["mechanism_of_action"] for m in mech if m.get("mechanism_of_action")}),
        "trade_names": sorted({s["molecule_synonym"] for s in synonyms if s.get("syn_type") == "TRADE_NAME"})[:15],
        "research_codes": sorted({s["molecule_synonym"] for s in synonyms if s.get("syn_type") == "RESEARCH_CODE"})[:15],
        "approved_indications": approved_ind[:12],
        "studied_indications": studied_ind[:20],
    }


def _drugsfda(client: httpx.Client, generic: str) -> dict | None:
    """Earliest original (ORIG) approval among NDA/BLA applications = first US approval of the medicine."""
    # Exact generic name first: a loose search for "choriogonadotropin alfa" also returns urinary hCG
    # (Pregnyl, 1976), which would give recombinant hCG a wrong first-approval date.
    apps = []
    try:
        for query in (f'openfda.generic_name.exact:"{generic.upper()}"', f'openfda.generic_name:"{generic}"'):
            r = client.get(DRUGSFDA, params={"search": query, "limit": 100})
            time.sleep(0.3)
            if r.status_code == 404:
                continue
            r.raise_for_status()
            apps = r.json().get("results", [])
            if apps:
                break
        if not apps:
            return {}
    except (httpx.HTTPError, ValueError):
        return None
    best = None
    brands: set[str] = set()
    for app in apps:
        number = app.get("application_number", "")
        if not number.startswith(("NDA", "BLA")):
            continue
        for p in app.get("products") or []:
            if p.get("brand_name") and p.get("marketing_status") != "Discontinued":
                brands.add(p["brand_name"].title())
        for s in app.get("submissions") or []:
            if s.get("submission_type") == "ORIG" and s.get("submission_status") == "AP" and s.get("submission_status_date"):
                d = s["submission_status_date"]
                if not best or d < best["date"]:
                    best = {"date": d, "application": number, "sponsor": app.get("sponsor_name", "").title()}
    if not best:
        return {"brands": sorted(brands)} if brands else {}
    d = best["date"]
    return {"first_approval_date": f"{d[:4]}-{d[4:6]}-{d[6:8]}", "application": best["application"],
            "originator": best["sponsor"], "brands": sorted(brands)[:12]}


def fetch_drug_info(drugs: dict[str, dict], cache_path: Path, max_lookups: int = 120) -> dict[str, dict]:
    """Return {drug_id: {"chembl": {...}, "drugsfda": {...}}}; results (also 'not found') cached for REFRESH_DAYS."""
    cache: dict[str, dict] = {}
    if cache_path.exists():
        try:
            cache = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cache = {}
    now = datetime.now(timezone.utc)
    lookups = 0
    with httpx.Client(timeout=30, headers={"User-Agent": "FertilityTrialsResearch/1.0"}) as client:
        for drug_id, d in sorted(drugs.items(), key=lambda kv: -len(kv[1].get("trial_ids", []))):
            if d.get("generic") or not (d.get("fda") or d.get("chembl")):
                continue
            query = f"{VERSION}:{d.get('chembl') or ''}:{d.get('fda') or ''}"
            hit = cache.get(drug_id)
            if hit and hit.get("query") == query and now - datetime.fromisoformat(hit["fetched_at"]) < timedelta(days=REFRESH_DAYS):
                continue
            if lookups >= max_lookups:
                break
            lookups += 1
            names = [n for n in (d.get("chembl"), d.get("fda"), d.get("name")) if n]
            chembl = _chembl(client, list(dict.fromkeys(n.upper() for n in names)))
            fda = _drugsfda(client, d["fda"]) if d.get("fda") else {}
            if chembl is None or fda is None:
                continue  # network trouble: retry next run
            cache[drug_id] = {"query": query, "fetched_at": now.isoformat(), "chembl": chembl, "drugsfda": fda}
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(f"Drug info: {lookups} lookups, {sum(1 for c in cache.values() if c.get('chembl'))} drugs found in ChEMBL")
    return {k: {"chembl": v.get("chembl") or None, "drugsfda": v.get("drugsfda") or None} for k, v in cache.items()}


def load_research(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def build_auto_fields(drug: dict, label: dict | None, info: dict | None, trials: list[dict]) -> dict[str, Any]:
    """Automatic values for the profile field grid; each value carries its source."""
    chembl = (info or {}).get("chembl") or {}
    fda_app = (info or {}).get("drugsfda") or {}
    label = label or {}
    f: dict[str, Any] = {}

    def put(key: str, value: Any, source: str):
        if value not in (None, "", [], {}):
            f[key] = {"value": value, "source": source}

    # Curated catalog spellings/brands (never raw trial text such as "Letrozole 2.5mg tablet") + ChEMBL research codes.
    aliases = [a if not a.islower() else a.title() for a in drug.get("aliases", []) if len(a) > 2]
    put("alias", list(dict.fromkeys(chembl.get("research_codes", []) + aliases))[:20], "ChEMBL research codes · fertility drug catalog")
    put("brand_name", list(dict.fromkeys(label.get("brand_names", []) + fda_app.get("brands", []) + chembl.get("trade_names", [])))[:12],
        "FDA label · Drugs@FDA · ChEMBL")
    industry = [t["sponsor"] for t in trials if str(t.get("sponsor_type", "")).lower() == "industry" and t.get("sponsor")]
    top_industry = max(set(industry), key=industry.count) if industry else None
    put("company", fda_app.get("originator"), "Drugs@FDA (original US approval holder)")
    put("lead_sponsor", top_industry, "Most frequent industry sponsor in the tracked trials")
    put("therapy_class", drug.get("cls"), "Fertility drug catalog")
    put("therapy_subclass", (label.get("pharm_class_epc") or [None])[0] or chembl.get("usan_stem"), "FDA label" if label.get("pharm_class_epc") else "ChEMBL (USAN stem)")
    put("indication", chembl.get("approved_indications"), "ChEMBL (approved indications)")
    put("modality", chembl.get("modality"), "ChEMBL")
    put("moa", chembl.get("mechanisms") or label.get("pharm_class_moa"), "ChEMBL" if chembl.get("mechanisms") else "FDA label")
    put("roa", list(dict.fromkeys(label.get("route", []) + chembl.get("routes", []))), "FDA label · ChEMBL")
    us_approved = bool(fda_app.get("first_approval_date"))
    approved_any = us_approved or (chembl.get("max_phase") or 0) >= 4
    if chembl or fda_app:  # only state approval when a source was actually checked
        put("approved", ("Yes (US)" if us_approved else "Yes (outside the US or not in Drugs@FDA)") if approved_any else "No approved product found",
            "Drugs@FDA" if us_approved else "ChEMBL max phase")
    put("approval_date", fda_app.get("first_approval_date") or chembl.get("first_approval"),
        f"Drugs@FDA {fda_app.get('application', '')}".strip() if fda_app.get("first_approval_date") else "ChEMBL (first approval year)")
    put("atc", chembl.get("atc"), "ChEMBL")
    if chembl.get("chembl_id"):
        f["_links"] = {"chembl": f"https://www.ebi.ac.uk/chembl/compound_report_card/{chembl['chembl_id']}/"}
    return f
