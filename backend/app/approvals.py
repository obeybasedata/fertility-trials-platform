"""Regulatory approvals on each drug profile: US (Drugs@FDA) and EU (European Medicines Agency).

EU data comes from EMA's official "Medicine pages" JSON file, published for automated use and updated
twice a day (https://www.ema.europa.eu/en/about-us/about-website/download-website-data-json-data-format).
Every centrally authorised human medicine is matched to our drug catalog by its active substance / INN.
The file is downloaded at most once a week; between downloads the cached copy is used.

drugs.json gets, per drug:
  "approvals": {
    "us": {"date", "application", "holder", "brands", "url"}                       (from Drugs@FDA, when found)
    "eu": [{"name", "holder", "status", "date", "url", "indication", "generic", "biosimilar", "orphan"} …]
  }
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

EMA_MEDICINES = "https://www.ema.europa.eu/en/documents/report/medicines-output-medicines_json-report_en.json"
REFRESH_DAYS = 7
HEADERS = {"User-Agent": "FertilityTrialsResearch/1.0 (+https://obeybasedata.github.io/fertility-trials-platform/)"}


def _date(v: str) -> str | None:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", v or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def load_ema(cache_path: Path, fetch: bool = True) -> list[dict]:
    """EMA human medicines (cached weekly). Returns [] when neither the download nor a cache is available."""
    cached: dict = {}
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cached = {}
    fresh = cached.get("fetched_at") and datetime.fromisoformat(cached["fetched_at"]) > datetime.now(timezone.utc) - timedelta(days=REFRESH_DAYS)
    if fetch and not fresh:
        try:
            r = httpx.get(EMA_MEDICINES, headers=HEADERS, timeout=120, follow_redirects=True)
            r.raise_for_status()
            rows = r.json().get("data") or []
            keep = ("name_of_medicine", "medicine_status", "active_substance", "international_non_proprietary_name_common_name",
                    "marketing_authorisation_developer_applicant_holder", "marketing_authorisation_date", "medicine_url",
                    "therapeutic_indication", "generic", "biosimilar", "orphan_medicine", "atc_code_human", "therapeutic_area_mesh",
                    "withdrawal_expiry_revocation_lapse_of_marketing_authorisation_date", "refusal_of_marketing_authorisation_date")
            human = [{k: r.get(k, "") for k in keep} for r in rows if r.get("category") == "Human"]
            cached = {"fetched_at": datetime.now(timezone.utc).isoformat(), "source": EMA_MEDICINES, "medicines": human}
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
            print(f"EMA medicines: {len(human)} human medicines downloaded")
        except (httpx.HTTPError, ValueError) as exc:
            print(f"EMA medicines could not be downloaded ({type(exc).__name__}); using the cached copy")
    return cached.get("medicines") or []


def eu_approvals(medicines: list[dict]) -> dict[str, list[dict]]:
    """{drug_id: [EU medicine …]} by matching each medicine's active substance to the drug catalog."""
    from app.drugs import match_drugs
    out: dict[str, list[dict]] = {}
    for m in medicines:
        substance = m.get("international_non_proprietary_name_common_name") or m.get("active_substance") or ""
        matches = [e for e in match_drugs(substance) if not e.get("uncatalogued")]
        if not matches:
            continue
        status = m.get("medicine_status") or ""
        entry = {
            "name": m.get("name_of_medicine", ""), "holder": m.get("marketing_authorisation_developer_applicant_holder", ""),
            "status": status, "date": _date(m.get("marketing_authorisation_date", "")),
            "ended": _date(m.get("withdrawal_expiry_revocation_lapse_of_marketing_authorisation_date", "")),
            "url": m.get("medicine_url", ""), "substance": substance,
            "indication": re.sub(r"\s+", " ", m.get("therapeutic_indication", "")).strip()[:400],
            "generic": m.get("generic") == "Yes", "biosimilar": m.get("biosimilar") == "Yes", "orphan": m.get("orphan_medicine") == "Yes",
        }
        for e in matches:
            out.setdefault(e["id"], []).append(entry)
    for lst in out.values():
        lst.sort(key=lambda x: (x["status"] != "Authorised", x["date"] or "9999"))
    return out


def attach_approvals(drugs: list[dict], infos: dict[str, dict], medicines: list[dict]) -> None:
    """Add drug["approvals"] in place, and fold the EU result into the automatic 'approved' field."""
    eu = eu_approvals(medicines)
    for d in drugs:
        fda = ((infos.get(d["id"]) or {}).get("drugsfda")) or {}
        us = None
        if fda.get("first_approval_date"):
            app = fda.get("application", "")
            num = re.sub(r"\D", "", app)
            us = {"date": fda["first_approval_date"], "application": app, "holder": fda.get("originator", ""),
                  "brands": fda.get("brands", [])[:8],
                  "url": f"https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo={num}" if num else ""}
        eu_list = eu.get(d["id"], [])
        if not us and not eu_list:
            continue
        d["approvals"] = {"us": us, "eu": eu_list}
        authorised = [m for m in eu_list if m["status"] == "Authorised"]
        auto = d.setdefault("auto", {})
        if authorised:
            regions = "US & EU" if us else "EU"
            first_eu = min((m["date"] for m in authorised if m["date"]), default=None)
            auto["approved"] = {"value": f"Yes ({regions})", "source": "Drugs@FDA · European Medicines Agency" if us else "European Medicines Agency"}
            if not auto.get("approval_date") and first_eu:
                auto["approval_date"] = {"value": first_eu, "source": f"European Medicines Agency ({authorised[0]['name']})"}


# ---------------------------------------------------------------------------------------------------
# US patents and exclusivities from the FDA Orange Book data files (free, monthly; tilde-separated
# Products.txt, Patent.txt and Exclusivity.txt). The Orange Book covers small-molecule and other NDA
# products; biologics (BLAs) are not in it, so gonadotropins usually show no Orange Book patents.
# ---------------------------------------------------------------------------------------------------
ORANGE_BOOK = "https://www.fda.gov/media/76860/download?attachment"
EXCLUSIVITY_NAMES = {"NCE": "New chemical entity", "ODE": "Orphan drug", "NP": "New product", "NS": "New strength",
                     "PED": "Paediatric", "M": "Method/other", "GAIN": "Antibiotic (GAIN)", "CGT": "Competitive generic"}


def _tilde_rows(text: str) -> list[dict[str, str]]:
    lines = [l for l in text.splitlines() if l.strip()]
    if not lines:
        return []
    head = [h.strip().lower() for h in lines[0].split("~")]
    return [dict(zip(head, (c.strip() for c in l.split("~")))) for l in lines[1:]]


def _col(row: dict, *names: str) -> str:
    for n in names:
        for k, v in row.items():
            if k.replace(" ", "_") == n:
                return v
    return ""


def _ob_date(v: str) -> str | None:
    """Orange Book dates look like 'Mar 3, 2030' or 'Approved Prior to Jan 1, 1982'."""
    m = re.search(r"([A-Z][a-z]{2}) (\d{1,2}), (\d{4})", v or "")
    if not m:
        return None
    month = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split().index(m.group(1)) + 1
    return f"{m.group(3)}-{month:02d}-{int(m.group(2)):02d}"


def parse_orange_book(products: str, patents: str, exclusivity: str) -> dict[str, dict]:
    """{drug_id: {"patents": […], "exclusivity": […]}} for Orange Book products whose ingredient is a profiled drug."""
    from app.drugs import match_drugs
    apps: dict[str, dict] = {}
    for p in _tilde_rows(products):
        appl = _col(p, "appl_no")
        ingredient = _col(p, "ingredient")
        if not appl or not ingredient:
            continue
        ids = [e["id"] for e in match_drugs(ingredient) if not e.get("uncatalogued")]
        if ids:
            entry = apps.setdefault(appl, {"ids": set(), "trade": set(), "applicant": _col(p, "applicant_full_name", "applicant")})
            entry["ids"].update(ids)
            entry["trade"].add(_col(p, "trade_name").title())
    out: dict[str, dict] = {}
    seen: set[tuple] = set()
    for r in _tilde_rows(patents):
        a = apps.get(_col(r, "appl_no"))
        if not a or _col(r, "delist_flag", "patent_delist_request_flag") == "Y":
            continue
        number = _col(r, "patent_no")
        for did in a["ids"]:
            if (did, number) in seen:
                continue
            seen.add((did, number))
            flags = [x for x, f in (("substance", _col(r, "drug_substance_flag")), ("product", _col(r, "drug_product_flag"))) if f == "Y"]
            out.setdefault(did, {"patents": [], "exclusivity": []})["patents"].append({
                "patent": number, "expires": _ob_date(_col(r, "patent_expire_date_text", "patent_expire_date")),
                "trade_name": ", ".join(sorted(a["trade"]))[:80], "holder": a["applicant"], "application": f"NDA{_col(r, 'appl_no')}",
                "covers": flags, "use_code": _col(r, "patent_use_code"),
                "url": f"https://patents.google.com/patent/US{re.sub(r'[^0-9A-Z]', '', number.upper())}"})
    for r in _tilde_rows(exclusivity):
        a = apps.get(_col(r, "appl_no"))
        if not a:
            continue
        code = _col(r, "exclusivity_code")
        for did in a["ids"]:
            key = (did, "x", code, _col(r, "appl_no"))
            if key in seen:
                continue
            seen.add(key)
            out.setdefault(did, {"patents": [], "exclusivity": []})["exclusivity"].append({
                "code": code, "meaning": EXCLUSIVITY_NAMES.get(code.split("-")[0], "Exclusivity"),
                "expires": _ob_date(_col(r, "exclusivity_date")), "trade_name": ", ".join(sorted(a["trade"]))[:80]})
    for v in out.values():
        v["patents"].sort(key=lambda x: x["expires"] or "")
        v["exclusivity"].sort(key=lambda x: x["expires"] or "")
    return out


def load_orange_book(cache_path: Path, fetch: bool = True) -> dict[str, dict]:
    import io
    import zipfile
    cached: dict = {}
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cached = {}
    fresh = cached.get("fetched_at") and datetime.fromisoformat(cached["fetched_at"]) > datetime.now(timezone.utc) - timedelta(days=REFRESH_DAYS)
    if fetch and not fresh:
        try:
            r = httpx.get(ORANGE_BOOK, headers=HEADERS, timeout=120, follow_redirects=True)
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                files = {n.lower().rsplit("/", 1)[-1]: z.read(n).decode("latin-1") for n in z.namelist()}
            drugs = parse_orange_book(files.get("products.txt", ""), files.get("patent.txt", ""), files.get("exclusivity.txt", ""))
            cached = {"fetched_at": datetime.now(timezone.utc).isoformat(), "source": ORANGE_BOOK, "drugs": drugs}
            cache_path.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
            print(f"Orange Book: patents or exclusivity for {len(drugs)} profiled drugs")
        except (httpx.HTTPError, ValueError, zipfile.BadZipFile) as exc:
            print(f"Orange Book could not be downloaded ({type(exc).__name__}); using the cached copy")
    return cached.get("drugs") or {}


def attach_patents(drugs: list[dict], orange: dict[str, dict]) -> None:
    today = datetime.now(timezone.utc).date().isoformat()
    for d in drugs:
        ob = orange.get(d["id"])
        if not ob:
            continue
        ap = d.setdefault("approvals", {"us": None, "eu": []})
        ap["us_patents"] = ob["patents"][:40]
        ap["us_exclusivity"] = ob["exclusivity"][:20]
        live = [p["expires"] for p in ob["patents"] if p.get("expires") and p["expires"] >= today]
        if live:
            d.setdefault("auto", {})["patent_expiry"] = {"value": max(live), "source": "FDA Orange Book (latest listed US patent)"}
