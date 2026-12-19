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


# openFDA's Orange Book API (added by FDA in 2026): the same Orange Book as JSON, one record per product, with its
# patents and exclusivities nested. Used first; the monthly data files above are the fallback.
ORANGE_BOOK_API = "https://api.fda.gov/drug/orangebook.json"
OB_TERMS_PER_QUERY = 15
OB_STOP = {"antioxidants", "combined", "gnrh", "growth", "vitamin", "mesenchymal", "intralipid", "gonadotropins", "coenzyme",
           "dhea", "kisspeptin", "platelet", "glp", "csf", "carnitine", "inositol", "acetylcysteine", "melatonin", "human",
           "recombinant", "oral", "low", "high", "dose", "standard", "receptor", "unspecified", "other", "placebo"}


def _api_date(v: str | None) -> str | None:
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", (v or "").strip())
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else _ob_date(v or "")


def orange_book_terms(drugs: list[dict]) -> list[str]:
    """One search word per profiled drug (its generic name's first word), e.g. "letrozole", "estradiol"."""
    terms = set()
    for d in drugs:
        if d.get("uncatalogued"):
            continue
        words = re.findall(r"[a-z]{4,}", (d.get("name") or "").lower())
        if words and words[0] not in OB_STOP:
            terms.add(words[0])
    return sorted(terms)


# Ingredient names that contain a profiled drug's name but are another substance: ethinyl estradiol (in
# contraceptive pills, rings and patches) is not estradiol.
NOT_THE_SAME = {"estradiol": re.compile(r"\bethinyl\s*estradiol\b", re.I)}


def _not_this_drug(ingredient: str, drug_id: str) -> bool:
    rx = NOT_THE_SAME.get(drug_id)
    return bool(rx and rx.search(ingredient) and not re.search(r"(?<!ethinyl )\bestradiol\b", rx.sub("", ingredient), re.I))


def parse_orange_book_api(records: list[dict], generic_counts: dict[str, int] | None = None) -> dict[str, dict]:
    """{drug_id: {"products", "patents", "exclusivity", "generics"}} from openFDA Orange Book records."""
    from app.drugs import match_drugs
    out: dict[str, dict] = {}
    seen: set[tuple] = set()

    def slot(did: str) -> dict:
        return out.setdefault(did, {"products": [], "patents": [], "exclusivity": [], "generics": 0})

    for r in records:
        for p in r.get("products") or []:
            ingredients = p.get("active_ingredients") or []
            ids = sorted({e["id"] for i in ingredients for e in match_drugs(i.get("name") or "")
                          if not e.get("uncatalogued") and not _not_this_drug(i.get("name") or "", e["id"])})
            if not ids:
                continue
            appl = f"{'NDA' if p.get('application_type') == 'N' else 'ANDA'}{p.get('application_number', '')}"
            trade = (p.get("brand_name") or "").title()
            holder = p.get("application_full_name") or p.get("application_name") or ""
            for did in ids:
                slot(did)["products"].append({
                    "brand": trade, "holder": holder, "application": appl, "product_no": r.get("product_number"),
                    "ingredients": "; ".join(f"{(i.get('name') or '').title()} {i.get('strength') or ''}".strip() for i in ingredients),
                    "dosage_form": (p.get("dosage_form") or "").title(), "route": (p.get("route") or "").title(),
                    "status": (p.get("marketing_status") or "").replace("HUMAN ", "").title(),
                    "reference_listed_drug": bool(p.get("reference_listed_drug")),
                    "te_codes": p.get("therapeutic_equivalence_codes") or [],
                    "approved": _api_date(r.get("approval_date")),
                    "url": f"https://www.accessdata.fda.gov/scripts/cder/ob/results_product.cfm?Appl_Type={p.get('application_type', 'N')}&Appl_No={p.get('application_number', '')}"})
                for pt in r.get("patents") or []:
                    number = str(pt.get("patent_number") or "")
                    if not number or (did, appl, number) in seen:
                        continue
                    seen.add((did, appl, number))
                    covers = [x for x, f in (("substance", pt.get("drug_substance_flag")), ("product", pt.get("drug_product_flag"))) if f]
                    slot(did)["patents"].append({
                        "patent": number, "expires": _api_date(pt.get("expiration_date")), "trade_name": trade, "holder": holder,
                        "application": appl, "covers": covers, "use_code": pt.get("patent_use_code") or "",
                        "submitted": _api_date(pt.get("patent_submission_date")),
                        "url": f"https://patents.google.com/patent/US{re.sub(r'[^0-9A-Z]', '', number.upper())}"})
                for x in r.get("exclusivity") or []:
                    code = x.get("exclusivity_code") or ""
                    if not code or (did, appl, "x", code) in seen:
                        continue
                    seen.add((did, appl, "x", code))
                    slot(did)["exclusivity"].append({
                        "code": code, "meaning": EXCLUSIVITY_NAMES.get(code.split("-")[0], "Exclusivity"),
                        "expires": _api_date(x.get("exclusivity_expiration_date")), "trade_name": trade, "application": appl})
    for name, n in (generic_counts or {}).items():
        for e in match_drugs(name):
            if not e.get("uncatalogued") and not _not_this_drug(name, e["id"]):
                slot(e["id"])["generics"] += n
    for v in out.values():
        # one row per product: marketed first, then by brand and strength
        v["products"].sort(key=lambda x: (x["status"] == "Discontinued", not x["reference_listed_drug"], x["brand"], x["ingredients"]))
        v["patents"].sort(key=lambda x: x["expires"] or "")
        v["exclusivity"].sort(key=lambda x: x["expires"] or "")
    return out


def fetch_orange_book_api(terms: list[str], client: httpx.Client | None = None) -> tuple[list[dict], dict[str, int]]:
    """Brand (NDA) products for the terms, and how many generic (ANDA) products each ingredient has."""
    own = client is None
    client = client or httpx.Client(headers=HEADERS, timeout=60, follow_redirects=True)
    records: list[dict] = []
    generics: dict[str, int] = {}
    try:
        for i in range(0, len(terms), OB_TERMS_PER_QUERY):
            names = "+".join(terms[i:i + OB_TERMS_PER_QUERY])
            skip = 0
            while True:
                url = (f"{ORANGE_BOOK_API}?search=products.application_type:N+AND+products.active_ingredients.name:({names})"
                       f"&limit=1000&skip={skip}")
                r = client.get(url)
                if r.status_code == 404:  # openFDA: no matches
                    break
                r.raise_for_status()
                data = r.json()
                records.extend(data.get("results") or [])
                total = ((data.get("meta") or {}).get("results") or {}).get("total", 0)
                skip += 1000
                if skip >= total or skip > 24000:
                    break
            r = client.get(f"{ORANGE_BOOK_API}?search=products.application_type:A+AND+products.active_ingredients.name:({names})"
                           f"&count=products.active_ingredients.name.exact&limit=1000")
            if r.status_code != 404:
                r.raise_for_status()
                for row in r.json().get("results") or []:
                    generics[row["term"]] = generics.get(row["term"], 0) + int(row["count"])
    finally:
        if own:
            client.close()
    return records, generics


def load_orange_book(cache_path: Path, fetch: bool = True, drugs: list[dict] | None = None) -> dict[str, dict]:
    import io
    import zipfile
    cached: dict = {}
    if cache_path.exists():
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except ValueError:
            cached = {}
    fresh = cached.get("fetched_at") and datetime.fromisoformat(cached["fetched_at"]) > datetime.now(timezone.utc) - timedelta(days=REFRESH_DAYS)
    terms = orange_book_terms(drugs or [])
    if fetch and terms and (not fresh or cached.get("source") != ORANGE_BOOK_API or cached.get("terms") != terms):
        try:
            records, generics = fetch_orange_book_api(terms)
            found = parse_orange_book_api(records, generics)
            cached = {"fetched_at": datetime.now(timezone.utc).isoformat(), "source": ORANGE_BOOK_API, "terms": terms,
                      "records": len(records), "drugs": found}
            cache_path.write_text(json.dumps(cached, ensure_ascii=False), encoding="utf-8")
            print(f"Orange Book (openFDA API): {len(records)} brand products, details for {len(found)} profiled drugs")
            return found
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            print(f"Orange Book API could not be read ({type(exc).__name__}: {exc}); trying the data files")
            fresh = False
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


USE_CODES_FILE = Path(__file__).resolve().parents[1] / "data" / "patent_use_codes.json"
USE_CODES_PAGE = "https://www.accessdata.fda.gov/scripts/cder/ob/results_patent.cfm"


def parse_use_codes(html: str) -> dict[str, str]:
    """FDA's "Patent Use Codes and Definitions" table: {"U-2360": "MANAGEMENT OF MODERATE TO SEVERE PAIN …"}."""
    out = {}
    for code, text in re.findall(r"<td[^>]*>\s*(U-\d+)\s*</td>\s*<td[^>]*>(.*?)</td>", html, re.S | re.I):
        text = " ".join(re.sub(r"<[^>]+>", " ", text).split())
        text = text.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&#39;", "'").replace("&quot;", '"')
        if text:
            out[code.upper()] = text
    return out


def load_use_codes(fetch: bool = False) -> dict[str, str]:
    """Use-code meanings: the stored copy (backend/data/patent_use_codes.json), refreshed from FDA's page when it can be read."""
    try:
        codes = json.loads(USE_CODES_FILE.read_text(encoding="utf-8")).get("codes") or {}
    except (OSError, ValueError):
        codes = {}
    if fetch:
        try:
            r = httpx.get(USE_CODES_PAGE, headers=HEADERS, timeout=60, follow_redirects=True)
            r.raise_for_status()
            fresh = parse_use_codes(r.text)
            if len(fresh) > 1000:  # the whole table came back (about 4,700 codes), not an error page
                codes = {**codes, **fresh}
        except httpx.HTTPError as exc:
            print(f"Patent use codes page could not be read ({type(exc).__name__}); using the stored copy")
    return codes


def attach_patents(drugs: list[dict], orange: dict[str, dict], use_codes: dict[str, str] | None = None) -> None:
    today = datetime.now(timezone.utc).date().isoformat()
    for d in drugs:
        ob = orange.get(d["id"])
        if not ob:
            continue
        ap = d.setdefault("approvals", {"us": None, "eu": []})
        ap["us_patents"] = [{**p, "use_meaning": (use_codes or {}).get(p.get("use_code") or "", "")} if p.get("use_code") else p
                            for p in ob["patents"][:40]]
        ap["us_exclusivity"] = ob["exclusivity"][:20]
        if ob.get("products"):
            ap["us_products"] = ob["products"][:40]
            ap["us_products_total"] = len(ob["products"])
        if ob.get("generics"):
            ap["us_generics"] = ob["generics"]
        live = [p["expires"] for p in ob["patents"] if p.get("expires") and p["expires"] >= today]
        if live:
            d.setdefault("auto", {})["patent_expiry"] = {"value": max(live), "source": "FDA Orange Book (latest listed US patent)"}
