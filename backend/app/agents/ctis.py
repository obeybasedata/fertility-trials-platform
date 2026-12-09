"""CTIS public registry agent (EU/EEA, Regulation 536/2014)."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from typing import Any

import httpx

from app.agents.base import RegistryAgent, FERTILITY_TERMS, SEARCH_TERMS, is_fertility_drug_trial
from app.models import TrialRecord

BASE = "https://euclinicaltrials.eu/ctis-public-api"
SEARCH_URL = f"{BASE}/search"
DETAIL_URL = f"{BASE}/retrieve/{{ct_number}}"
PORTAL_URL = "https://euclinicaltrials.eu/search-for-clinical-trials/?lang=en&EUCT={}" 
HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "Mozilla/5.0 (compatible; FertilityTrialsResearch/1.0)",
}


def _string(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(x for x in (_string(v) for v in value) if x)
    if isinstance(value, dict):
        for key in ("value", "name", "label", "text", "english", "en"):
            if key in value:
                candidate = _string(value[key])
                if candidate:
                    return candidate
        return "; ".join(x for x in (_string(v) for v in value.values()) if x)
    return str(value)


def _date(value: Any) -> str | None:
    text = _string(value)
    if not text:
        return None
    # CTIS search rows use DD/MM/YYYY; detail records commonly use ISO timestamps.
    try:
        return datetime.strptime(text[:10], "%d/%m/%Y").date().isoformat()
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return text[:10] if len(text) >= 10 else text


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _products(detail: dict[str, Any], overview: dict[str, Any]) -> list[dict[str, Any]]:
    """One entry per active substance (dose strengths of one product collapse into one)."""
    by_name: dict[str, dict[str, Any]] = {}
    for node in _walk(detail):
        if "productName" not in node and "productDictionaryInfo" not in node:
            continue
        info = node.get("productDictionaryInfo") or {}
        substances = [_string(x.get("actSubstName")) for x in info.get("productSubstances", []) if isinstance(x, dict)] if isinstance(info, dict) else []
        substances = [x for x in substances if x] or [_string(info.get("activeSubstanceName"))] if isinstance(info, dict) else []
        product = _string(node.get("productName")) or (_string(info.get("prodName")) if isinstance(info, dict) else "")
        names = [x for x in substances if x] or ([product] if product else [])
        for name in names:
            entry = by_name.setdefault(name.lower(), {"name": name, "other_names": [], "role_codes": []})
            if product and product.lower() != name.lower() and product not in entry["other_names"]:
                entry["other_names"].append(product)
            role = _string(node.get("part1MpRoleTypeCode"))
            if role and role not in entry["role_codes"]:
                entry["role_codes"].append(role)
    if not by_name:  # search row only (no dossier yet): keep the product text for pre-screening
        raw = _string(overview.get("product"))
        if raw:
            return [{"name": raw[:300], "other_names": [], "role_codes": []}]
    return list(by_name.values())[:30]


def _conditions(detail: dict[str, Any], overview: dict[str, Any]) -> list[str]:
    raw = overview.get("conditions")
    values: list[str] = []
    if isinstance(raw, list):
        values.extend(_string(x) for x in raw)
    elif raw:
        values.extend(x.strip() for x in str(raw).split(";") if x.strip())
    if not values:
        for node in _walk(detail):
            for key in ("medicalCondition", "conditionName", "conditions", "condition"):
                val = node.get(key)
                if isinstance(val, str) and val.strip():
                    values.extend(x.strip() for x in val.split(";") if x.strip())
                elif isinstance(val, list):
                    values.extend(_string(x) for x in val if _string(x))
    return list(dict.fromkeys(x for x in values if x))[:100]


def _sponsor(detail: dict[str, Any], overview: dict[str, Any]) -> str:
    if overview.get("sponsor"):
        return _string(overview["sponsor"])
    for node in _walk(detail):
        if "sponsors" in node and isinstance(node["sponsors"], list):
            names = []
            for sponsor in node["sponsors"]:
                org = sponsor.get("organisation", {}) if isinstance(sponsor, dict) else {}
                name = _string(org.get("name") if isinstance(org, dict) else org)
                if name:
                    names.append(name)
            if names:
                return "; ".join(dict.fromkeys(names))
        if "sponsor" in node and isinstance(node["sponsor"], dict):
            name = _string(node["sponsor"].get("name"))
            if name:
                return name
    return ""


def _sponsor_type(value: Any) -> str:
    text = _string(value).lower()
    if any(x in text for x in ("industry", "pharmaceutical company", "commercial", "company")):
        return "industry"
    if any(x in text for x in ("government", "ministry", "public authority")):
        return "other_gov"
    if text:
        return "other"
    return "unknown"


ROMAN = {"I": "1", "II": "2", "III": "3", "IV": "4"}
# ctPublicStatusCode -> (label shown on the CTIS portal, ClinicalTrials.gov-style status).
# Only codes confirmed against portal pages (Dec 2026); other codes fall back to the record's ctStatus text.
PUBLIC_STATUS = {
    "4": ("Ongoing, recruiting", "RECRUITING"),
    "5": ("Ongoing, recruitment ended", "ACTIVE_NOT_RECRUITING"),
    "8": ("Ended", "COMPLETED"),
    "11": ("Not authorised", "NOT_AUTHORISED"),
}
STATUS_TEXT = {
    "authorised": "NOT_YET_RECRUITING", "under evaluation": "NOT_YET_RECRUITING", "ended": "COMPLETED",
    "temporarily halted": "SUSPENDED", "suspended": "SUSPENDED", "halted": "SUSPENDED", "revoked": "TERMINATED",
    "expired": "TERMINATED", "not authorised": "NOT_AUTHORISED", "cancelled": "WITHDRAWN", "withdrawn": "WITHDRAWN",
}


def normalize_phase(text: str) -> list[str]:
    """'Therapeutic confirmatory  (Phase III)' -> ['PHASE3']; 'Phase II and Phase III (Integrated)' -> ['PHASE2', 'PHASE3']."""
    found = re.findall(r"phase\s+(IV|III|II|I)\b", text or "", flags=re.I)
    phases = [f"PHASE{ROMAN[x.upper()]}" for x in found]
    return list(dict.fromkeys(phases))


def _find_key(detail: dict[str, Any], key: str) -> Any:
    for node in _walk(detail):
        if key in node and node[key] not in (None, ""):
            return node[key]
    return None


def normalize_ctis(overview: dict[str, Any], detail: dict[str, Any] | None = None) -> TrialRecord | None:
    detail = detail or {}
    ct_number = _string(overview.get("ctNumber") or detail.get("ctNumber"))
    if not ct_number:
        return None
    # CTIS is the EU/EEA medicinal-product trial system: every listed product is a medicine.
    interventions = [{"type": "DRUG", "name": pr["name"].title() if pr["name"].isupper() else pr["name"],
                      "other_names": pr["other_names"][:8], "description": ""} for pr in _products(detail, overview)]
    if not interventions:
        return None
    countries = []
    country_rows = overview.get("trialCountries") or []
    if isinstance(country_rows, str):
        country_rows = [country_rows]
    for row in country_rows:
        name = _string(row).split(":", 1)[0].strip()
        if name:
            countries.append(name)
    phase_text = _string(overview.get("trialPhase"))
    phase = normalize_phase(phase_text)
    title = _string(overview.get("ctTitle"))
    conditions = _conditions(detail, overview)
    sponsor = _sponsor(detail, overview)
    sponsor_type = _sponsor_type(overview.get("sponsorType"))
    start_date = _date(_find_key(detail, "estimatedRecruitmentStartDate") or detail.get("startDateEU") or overview.get("startDateEU"))
    completion_date = _date(_find_key(detail, "estimatedEndDate") or detail.get("endDateEU") or overview.get("endDateEU"))
    first_posted = _date(detail.get("publishDate") or overview.get("decisionDateOverall"))
    last_updated = _date(overview.get("lastUpdated") or detail.get("publishDate"))
    code = _string(detail.get("ctPublicStatusCode") or overview.get("ctStatus"))
    if code in PUBLIC_STATUS:
        status_label, status = PUBLIC_STATUS[code]
    else:
        status_label = _string(detail.get("ctStatus")) or (f"Status code {code}" if code else "Unknown")
        status = STATUS_TEXT.get(status_label.lower(), "UNKNOWN")
    raw = {"overview": overview, "details": detail} if detail else {"overview": overview}
    raw["registry_status"] = status_label
    record = TrialRecord(
        registry="CTIS", registry_id=ct_number, title=title, status=status,
        sponsor=sponsor, sponsor_type=sponsor_type, conditions=conditions,
        interventions=interventions, phase=phase, study_type="INTERVENTIONAL",
        start_date=start_date, completion_date=completion_date,
        first_posted=first_posted, last_updated=last_updated,
        country_names=list(dict.fromkeys(countries)), source_url=PORTAL_URL.format(ct_number),
        retrieved_at=datetime.now(timezone.utc).isoformat(), raw=raw,
    )
    return record


class CTISAgent(RegistryAgent):
    registry_name = "CTIS"

    async def search(self, keywords: list[str] | None = None, start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        terms = keywords or SEARCH_TERMS
        max_records = max(1, min(int(limit), 250))
        page_size = 100
        overviews: dict[str, dict[str, Any]] = {}
        async with httpx.AsyncClient(timeout=45, headers=HEADERS, follow_redirects=True) as client:
            for term in terms:
                page = 1
                while len(overviews) < max_records * 5:
                    payload = {
                        "pagination": {"page": page, "size": page_size},
                        "sort": {"property": "decisionDate", "direction": "DESC"},
                        "searchCriteria": {"containAny": term},
                    }
                    response = await client.post(SEARCH_URL, json=payload)
                    response.raise_for_status()
                    data = response.json()
                    rows = data.get("data", [])
                    if not isinstance(rows, list) or not rows:
                        break
                    for row in rows:
                        ct_number = _string(row.get("ctNumber"))
                        if ct_number:
                            overviews.setdefault(ct_number, row)
                    pagination = data.get("pagination", {})
                    total_pages = int(pagination.get("totalPages") or page)
                    next_page = pagination.get("nextPage")
                    # Keep each keyword query bounded; subsequent fertility terms broaden coverage.
                    if next_page is False or page >= total_pages or page >= 5:
                        break
                    page += 1
                    await asyncio.sleep(0.08)
                if len(overviews) >= max_records * 5:
                    break
            # Pre-screen using overview title and condition before retrieving large dossiers.
            candidates = []
            for row in overviews.values():
                record = normalize_ctis(row)
                if record and is_fertility_drug_trial(record):
                    candidates.append((row, record))
            candidates = candidates[:max_records]
            sem = asyncio.Semaphore(5)

            async def fetch(row: dict[str, Any], fallback: TrialRecord) -> TrialRecord:
                ct_number = _string(row.get("ctNumber"))
                async with sem:
                    try:
                        response = await client.get(DETAIL_URL.format(ct_number=ct_number))
                        response.raise_for_status()
                        detail = response.json()
                        if not isinstance(detail, dict) or not detail:
                            return fallback
                        record = normalize_ctis(row, detail)
                        return record or fallback
                    except (httpx.HTTPError, ValueError):
                        return fallback

            results = await asyncio.gather(*(fetch(row, rec) for row, rec in candidates))
            return [r for r in results if is_fertility_drug_trial(r)]
