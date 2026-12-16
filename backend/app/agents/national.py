"""National trial registries outside the US and EU (Phase 2).

Working collectors (checked by hand in December 2026):
  ISRCTN  (UK)                   official XML API, English
  IRCT    (Iran)                 English site en.irct.ir; robots.txt allows crawling; Persian text is translated
  ANZCTR  (Australia/NZ)         the search form's "Download all trials" Excel export, English

Registries that cannot be collected automatically are kept as status-only agents, so the Agents page
says why instead of showing them as broken:
  ChiCTR  (China)   the site's firewall (Alibaba Cloud WAF) rejects automated requests
  CTRI    (India)   every search needs a captcha; trial pages open only through the search
  jRCT    (Japan)   offline since 4 Dec 2026 after unauthorised access (MHLW notice)
The tracker never works around firewalls or captchas. They are tried again every night (a cheap status
check), so collection can start as soon as a registry gives access.

Every collector translates non-English text into English (app/translate.py) before the fertility and
drug screening reads it, so only English reaches the website.
"""
from __future__ import annotations

import asyncio
import html as html_lib
import io
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from typing import Any
from xml.etree import ElementTree as ET

import httpx

from app.agents.base import FERTILITY_TERMS, RegistryAgent, SourceBlocked, get_with_retry, is_fertility_drug_trial
from app.models import TrialRecord
from app.translate import Translator, english_record

USER_AGENT = "FertilityTrialsResearch/1.0 (+https://obeybasedata.github.io/fertility-trials-platform/; nightly registry check)"
HEADERS = {"User-Agent": USER_AGENT, "Accept-Language": "en"}
# Fewer words than ClinicalTrials.gov: these registries are smaller and their full-text search is broad.
NATIONAL_TERMS = ["infertility", "subfertility", "IVF", "ICSI", "intrauterine insemination", "ovulation induction",
                  "embryo transfer", "ovarian stimulation", "oocyte", "azoospermia", "oligospermia", "luteal phase"]


# ---------------------------------------------------------------------------- shared helpers

def _text(v: Any) -> str:
    return re.sub(r"\s+", " ", html_lib.unescape(str(v or ""))).strip()


def iso_date(v: Any) -> str | None:
    """'2014-09-01T00:00:00Z', '01/09/2014', '2014-09-01, 1393/06/10', Excel serial 41883 → '2014-09-01'."""
    if v is None or v == "":
        return None
    if isinstance(v, (datetime, date)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (int, float)) and 20000 < float(v) < 80000:
        return (date(1899, 12, 30) + timedelta(days=int(float(v)))).isoformat()
    s = str(v).strip()
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        return iso_date(float(s))
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return "-".join(m.groups())
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        d, mo, y = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    m = re.match(r"(\d{4})-(\d{2})$", s)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def phases(text: str) -> list[str]:
    """'Phase II', 'Phase 2 / Phase 3', 'Phase 0', 'N/A' → ['PHASE2'] …"""
    t = (text or "").upper()
    if not t.strip():
        return []
    if re.search(r"\bN/?A\b|NOT APPLICABLE|NOT SPECIFIED", t):
        return ["NA"]
    if re.fullmatch(r"\s*[0-4](\s*[-/,]\s*[0-4])*\s*", t):  # IRCT writes bare numbers: "3", "2-3"
        t = " ".join(f"PHASE {n}" for n in re.findall(r"[0-4]", t))
    roman = {"IV": "4", "III": "3", "II": "2", "I": "1"}
    t = re.sub(r"\b(IV|III|II|I)\b", lambda m: roman[m.group(1)], t)
    out = []
    if re.search(r"PHASE\s*0|EARLY PHASE", t):
        out.append("EARLY_PHASE1")
    for n in re.findall(r"PHASE\s*([1-4])", t) + re.findall(r"/\s*([1-4])\b", t):
        p = f"PHASE{n}"
        if p not in out:
            out.append(p)
    return out


def status_code(text: str, end: str | None = None) -> str:
    t = (text or "").lower()
    today = date.today().isoformat()
    rules = [("withdrawn", "WITHDRAWN"), ("suspend", "SUSPENDED"), ("terminat", "TERMINATED"), ("stopped", "TERMINATED"),
             ("not yet", "NOT_YET_RECRUITING"), ("pending", "NOT_YET_RECRUITING"), ("invitation", "ENROLLING_BY_INVITATION"),
             ("follow-up continuing", "ACTIVE_NOT_RECRUITING"), ("active, not", "ACTIVE_NOT_RECRUITING"),
             ("closed", "COMPLETED"), ("complete", "COMPLETED"), ("recruiting", "RECRUITING"), ("open", "RECRUITING")]
    for word, code in rules:
        if word in t:
            if code == "COMPLETED" and "recruitment complete" in t and end and end > today:
                return "ACTIVE_NOT_RECRUITING"
            return code
    return "UNKNOWN"


def status_from_dates(start: str | None, recruit_end: str | None, end: str | None) -> str:
    today = date.today().isoformat()
    if start and today < start:
        return "NOT_YET_RECRUITING"
    if end and today > end:
        return "COMPLETED"
    if recruit_end and today > recruit_end:
        return "ACTIVE_NOT_RECRUITING"
    if start:
        return "RECRUITING"
    return "UNKNOWN"


INTERVENTION_TYPES = [("biolog", "BIOLOGICAL"), ("vaccine", "BIOLOGICAL"), ("drug", "DRUG"), ("supplement", "DIETARY_SUPPLEMENT"),
                      ("nutraceutical", "DIETARY_SUPPLEMENT"), ("device", "DEVICE"), ("procedure", "PROCEDURE"), ("surg", "PROCEDURE"),
                      ("behavio", "BEHAVIORAL"), ("diagnos", "DIAGNOSTIC_TEST"), ("genetic", "GENETIC"), ("radiation", "RADIATION")]


def intervention_type(category: str) -> str:
    c = (category or "").lower()
    return next((code for word, code in INTERVENTION_TYPES if word in c), "OTHER")


def drug_interventions(description: str, typ: str, names: str = "") -> list[dict]:
    """Interventions from a registry's free-text description: one entry per medicine named."""
    from app.drugs import match_drugs  # local import: app.drugs imports the agents' neighbours
    desc = _text(description)
    found = []
    if names:
        found = [n.strip() for n in re.split(r"[,;\n]|\band\b", names) if n.strip()]
    else:
        found = [e["name"] for e in match_drugs(desc) if not e.get("uncatalogued")]
    if not found:
        return [{"type": typ, "name": desc[:160], "description": desc}] if desc else []
    return [{"type": typ, "name": n, "description": desc} for n in dict.fromkeys(found)]


def sponsor_kind(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"commercial|industry|pharma|company|ltd\b|limited|inc\b|gmbh|s\.?a\.?\b|ag\b", t):
        return "industry"
    if re.search(r"government|ministry|national institute|council", t):
        return "other_gov"
    return "other" if t else "unknown"


class NationalAgent(RegistryAgent):
    """Base: search → translate to English → screen. `available` False means a status-only agent."""
    available = True
    critical = False  # a failure here never marks the whole nightly sync as failed
    unavailable_reason = ""
    home_url = ""

    def __init__(self):
        self.last_errors: list[str] = []
        self.translator = Translator()

    async def sync(self, keywords: list[str] | None = None, start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        if not self.available:
            self.last_errors = [self.unavailable_reason]
            return []
        candidates = await self.search(keywords or NATIONAL_TERMS, start_year, limit)
        records = [english_record(t, self.translator) for t in candidates]
        self.translator.save()
        if self.translator.pending:
            self.last_errors.append("Translation model unavailable for: " + ", ".join(sorted(self.translator.pending)))
        kept = [t for t in records if is_fertility_drug_trial(t)]
        return kept


# ---------------------------------------------------------------------------- ISRCTN (UK)

ISRCTN_API = "https://www.isrctn.com/api/query/format/default"
NS = {"i": "http://www.67bricks.com/isrctn"}


def _x(el: ET.Element | None, path: str) -> str:
    if el is None:
        return ""
    found = el.find(path, NS)
    return _text(found.text) if found is not None and found.text else ""


def _xs(el: ET.Element | None, path: str) -> list[str]:
    return [_text(e.text) for e in (el.findall(path, NS) if el is not None else []) if e.text and e.text.strip()]


def parse_isrctn(full: ET.Element, start_year: int = 2015) -> TrialRecord | None:
    trial = full.find("i:trial", NS)
    if trial is None:
        return None
    number = _x(trial, "i:isrctn")
    if not number:
        return None
    rid = f"ISRCTN{number}"
    desc, design, parts = trial.find("i:trialDescription", NS), trial.find("i:trialDesign", NS), trial.find("i:participants", NS)
    start = iso_date(_x(design, "i:overallStartDate") or _x(parts, "i:recruitmentStart"))
    if start and int(start[:4]) < start_year:
        return None
    end = iso_date(_x(design, "i:overallEndDate"))
    recruit_end = iso_date(_x(parts, "i:recruitmentEnd"))
    override = _x(parts, "i:recruitmentStatusOverride")
    status = status_code(override, end) if override else status_from_dates(iso_date(_x(parts, "i:recruitmentStart")), recruit_end, end)
    interventions: list[dict] = []
    phase_list: list[str] = []
    for iv in trial.findall("i:interventions/i:intervention", NS):
        typ = intervention_type(_x(iv, "i:interventionType"))
        interventions += drug_interventions(_x(iv, "i:description"), typ, _x(iv, "i:drugNames"))
        for p in phases(_x(iv, "i:phase")):
            if p not in phase_list:
                phase_list.append(p)
    sponsor_el = full.find("i:sponsor", NS)
    sponsor = _x(sponsor_el, "i:organisation")
    commercial = _x(sponsor_el, "i:commercialStatus")
    countries = list(dict.fromkeys(_xs(parts, "i:recruitmentCountries/i:country")))
    centres = [{"name": _x(c, "i:name"), "city": _x(c, "i:city"), "country": _x(c, "i:country")}
               for c in trial.findall("i:participants/i:trialCentres/i:trialCentre", NS)]
    refs = trial.find("i:externalRefs", NS)
    secondary = [x for x in [_x(refs, "i:clinicalTrialsGovNumber"), _x(refs, "i:eudraCTNumber"), _x(refs, "i:irasNumber")] if x]
    secondary += _xs(refs, "i:secondaryNumbers/i:secondaryNumber")
    outputs = [{"type": o.get("outputType", ""), "url": (o.find("i:externalLink", NS).get("url") if o.find("i:externalLink", NS) is not None else ""),
                "date": iso_date(o.get("dateCreated")), "description": _x(o, "i:description")}
               for o in trial.findall("i:outputs/i:output", NS)]
    conditions = _xs(trial, "i:conditions/i:condition/i:description")
    sections = [
        {"title": "Study", "rows": [["Scientific title", _x(desc, "i:scientificTitle")], ["Acronym", _x(desc, "i:acronym")],
                                     ["Hypothesis", _x(desc, "i:studyHypothesis")], ["Design", _x(design, "i:studyDesign")],
                                     ["Primary design", _x(design, "i:primaryStudyDesign")], ["Secondary design", _x(design, "i:secondaryStudyDesign")]]},
        {"title": "Participants", "rows": [["Inclusion", _x(parts, "i:inclusion")], ["Exclusion", _x(parts, "i:exclusion")],
                                            ["Gender", _x(parts, "i:gender")], ["Target enrolment", _x(parts, "i:targetEnrolment")],
                                            ["Final enrolment", _x(parts, "i:totalFinalEnrolment")],
                                            ["Recruitment", f"{iso_date(_x(parts, 'i:recruitmentStart')) or '—'} to {recruit_end or '—'}"]]},
        {"title": "Outcomes", "rows": [["Primary outcome", _x(desc, "i:primaryOutcome") or "; ".join(_xs(desc, "i:primaryOutcomes/i:outcomeMeasure/i:variable"))],
                                        ["Secondary outcome", _x(desc, "i:secondaryOutcome") or "; ".join(_xs(desc, "i:secondaryOutcomes/i:outcomeMeasure/i:variable"))]]},
        {"title": "Results", "rows": [["Publication stage", _x(trial, "i:results/i:publicationStage")],
                                       ["Publication details", _x(trial, "i:results/i:publicationDetails")]]},
        {"title": "Summary", "rows": [["Plain English summary", _x(desc, "i:plainEnglishSummary")]]},
    ]
    return TrialRecord(
        registry="ISRCTN", registry_id=rid, title=_x(desc, "i:title") or _x(desc, "i:scientificTitle"), status=status,
        sponsor=sponsor, sponsor_type="industry" if commercial.lower() == "commercial" else sponsor_kind(_x(sponsor_el, "i:sponsorType")),
        conditions=conditions, interventions=interventions, phase=phase_list,
        study_type=(_x(design, "i:primaryStudyDesign") or "").upper() or "INTERVENTIONAL",
        start_date=start, completion_date=end, first_posted=iso_date((trial.find("i:isrctn", NS).get("dateAssigned") if trial.find("i:isrctn", NS) is not None else None)),
        last_updated=iso_date(trial.get("lastUpdated")), country_names=countries,
        source_url=f"https://www.isrctn.com/{rid}", retrieved_at=datetime.now(timezone.utc).isoformat(),
        raw={"registry": "ISRCTN", "secondary_ids": secondary, "sites": centres, "outputs": outputs, "sections": sections,
             "sponsor_class": _x(sponsor_el, "i:sponsorType"), "funders": _xs(full, "i:funder/i:name"),
             "results_posted": bool(outputs) or _x(trial, "i:results/i:publicationStage") == "Results"},
    )


class ISRCTNAgent(NationalAgent):
    registry_name = "ISRCTN"
    home_url = "https://www.isrctn.com/"

    async def search(self, keywords: list[str], start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        found: dict[str, TrialRecord] = {}
        async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as client:
            for term in keywords:
                query = f'"{term}"' if " " in term else term
                try:
                    r = await get_with_retry(client, ISRCTN_API, params={"q": query, "limit": limit})
                    r.raise_for_status()
                    root = ET.fromstring(r.content)
                except (httpx.HTTPError, ET.ParseError) as exc:
                    self.last_errors.append(f"{term}: {type(exc).__name__}")
                    continue
                for full in root.findall("i:fullTrial", NS):
                    rec = parse_isrctn(full, start_year)
                    if rec:
                        found[rec.registry_id] = rec
                await asyncio.sleep(0.5)
        if not found and self.last_errors:
            raise RuntimeError("ISRCTN could not be read: " + "; ".join(self.last_errors[:3]))
        return list(found.values())


# ---------------------------------------------------------------------------- IRCT (Iran)

IRCT_BASE = "https://en.irct.ir"


def _clean_html(s: str) -> str:
    s = re.sub(r"<(script|style)[\s\S]*?</\1>", " ", s)
    s = re.sub(r"<br\s*/?>|</(p|div|li)>", "\n", s)
    return _text(re.sub(r"<[^>]+>", " ", s))


def _irct_sections(page: str) -> dict[str, list[dict[str, str]]]:
    """{section title: [ {label: value}, … one dict per numbered subsection ]} from the dl/dt/dd layout."""
    out: dict[str, list[dict[str, str]]] = {}
    for m in re.finditer(r'<h3[^>]*>(.*?)</h3>([\s\S]*?)(?=<h3[^>]*>|<footer|$)', page):
        title = _clean_html(m.group(1))
        body = m.group(2)
        subs = re.split(r'<h4[^>]*class="subsection-label"[^>]*>.*?</h4>', body) if 'subsection-label' in body else [body]
        items = []
        for sub in subs:
            row: dict[str, str] = {}
            for dt, dd in re.findall(r"<dt[^>]*>([\s\S]*?)</dt>\s*<dd[^>]*>([\s\S]*?)</dd>", sub):
                label = _clean_html(dt)
                cards = re.findall(r'contact-field[^>]*>([\s\S]*?)</div>\s*<div[^>]*contact-value[^>]*>([\s\S]*?)</div>', dd)
                if cards:
                    for k, v in cards:
                        row[f"{label} › {_clean_html(k)}"] = _clean_html(v)
                value = _clean_html(dd)
                row[label] = "" if value.lower() == "empty" else value
            if row:
                items.append(row)
        out[title] = items
    return out


def parse_irct(page: str, trial_path: str, start_year: int = 2015) -> TrialRecord | None:
    sec = _irct_sections(page)
    gen = {k: v for item in sec.get("General information", []) for k, v in item.items()}
    reg = gen.get("IRCT registration information", "")
    m = re.search(r"IRCT\d{8,}N\d+", reg) or re.search(r"IRCT\d{8,}N\d+", page)
    if not m:
        return None
    rid = m.group(0)
    title_m = re.search(r"<h1[^>]*>([\s\S]*?)</h1>", page)
    title = gen.get("Public title") or (_clean_html(title_m.group(1)) if title_m else "")
    start = iso_date(gen.get("Actual recruitment start date") or gen.get("Expected recruitment start date"))
    if start and int(start[:4]) < start_year:
        return None
    end = iso_date(gen.get("Trial completion date") or gen.get("Actual recruitment end date") or gen.get("Expected recruitment end date"))
    interventions: list[dict] = []
    for item in sec.get("Intervention groups", []):
        interventions += drug_interventions(item.get("Description", ""), intervention_type(item.get("Category", "")))
    conditions = [i.get("Description of health condition studied", "") for i in sec.get("Health conditions studied", [])]
    sponsors = [i.get("Sponsor › Name of organization / entity", "") for i in sec.get("Sponsors / Funding sources", [])]
    sites = [{"name": i.get("Recruitment center › Name of recruitment center", ""), "city": i.get("Recruitment center › City", ""),
              "country": "Iran"} for i in sec.get("Recruitment centers", [])]
    public_private = " ".join(i.get("Public or private sector", "") for i in sec.get("Sponsors / Funding sources", []))
    secondary = [v for i in sec.get("Secondary Ids", []) for k, v in i.items() if "id" in k.lower() or "number" in k.lower()]
    rows = lambda title: [[k, v] for item in sec.get(title, []) for k, v in item.items() if v and "›" not in k]
    last_update = re.search(r"Last update:</span>\s*<strong>([^<]*)</strong>", page)
    return TrialRecord(
        registry="IRCT", registry_id=rid, title=title, status=status_code(gen.get("Recruitment status", ""), end),
        sponsor=next((s for s in sponsors if s), gen.get("Registrant information › Name of organization / entity", "")),
        sponsor_type="industry" if "private" in public_private.lower() else sponsor_kind(sponsors[0] if sponsors else ""),
        conditions=[c for c in conditions if c], interventions=interventions, phase=phases(gen.get("Phase", "")),
        study_type="INTERVENTIONAL", start_date=start, completion_date=end,
        first_posted=iso_date(gen.get("Registration date")), last_updated=iso_date(last_update.group(1)) if last_update else None,
        country_names=["Iran"], source_url=f"{IRCT_BASE}{trial_path}", retrieved_at=datetime.now(timezone.utc).isoformat(),
        raw={"registry": "IRCT", "secondary_ids": secondary, "sites": sites,
             "sections": [{"title": t, "rows": rows(t)} for t in ("Protocol summary", "General information", "Primary outcomes", "Secondary outcomes", "Intervention groups") if rows(t)]},
    )


class IRCTAgent(NationalAgent):
    registry_name = "IRCT"
    home_url = IRCT_BASE
    max_pages = 40  # 25 results a page

    async def search(self, keywords: list[str], start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        paths: dict[str, None] = {}
        async with httpx.AsyncClient(timeout=60, headers=HEADERS, follow_redirects=True) as client:
            for term in keywords:
                for page in range(1, self.max_pages + 1):
                    try:
                        r = await get_with_retry(client, f"{IRCT_BASE}/search/result", params={"query": term, "page": page})
                        r.raise_for_status()
                    except httpx.HTTPError as exc:
                        self.last_errors.append(f"search '{term}' page {page}: {type(exc).__name__}")
                        break
                    # result rows only (the page also links "similar trials")
                    found = re.findall(r'<a[^>]+href="(/trial/\d+)"[^>]*>\s*[^<]{10,}', r.text)
                    new = [p for p in found if p not in paths]
                    paths.update(dict.fromkeys(found))
                    if not found or not new or f"page={page + 1}" not in r.text:
                        break
                    await asyncio.sleep(0.4)
                    if len(paths) >= limit * 3:
                        break
            sem = asyncio.Semaphore(3)

            async def fetch(path: str) -> TrialRecord | None:
                async with sem:
                    try:
                        r = await get_with_retry(client, f"{IRCT_BASE}{path}", tries=3, delay=5)
                        r.raise_for_status()
                        await asyncio.sleep(0.3)
                    except httpx.HTTPError as exc:
                        self.last_errors.append(f"{path}: {type(exc).__name__}")
                        return None
                return parse_irct(r.text, path, start_year)

            records = await asyncio.gather(*(fetch(p) for p in paths))
        if not paths and self.last_errors:
            raise RuntimeError("IRCT could not be read: " + "; ".join(self.last_errors[:3]))
        if len(self.last_errors) > 10:
            self.last_errors = self.last_errors[:10] + [f"… and {len(self.last_errors) - 10} more"]
        return [r for r in records if r]


# ---------------------------------------------------------------------------- ANZCTR (Australia / New Zealand)

ANZCTR_SEARCH = "https://www.anzctr.org.au/TrialSearch.aspx"
_INPUT = re.compile(r"<input[^>]*>", re.I)


def _form_fields(page: str) -> dict[str, str]:
    """Hidden/state fields of the ASP.NET search form (viewstate etc.), as the browser would send them."""
    fields: dict[str, str] = {}
    for tag in _INPUT.findall(page):
        name = re.search(r'name="([^"]+)"', tag)
        typ = (re.search(r'type="([^"]+)"', tag) or [None, "text"])[1].lower()
        if not name or typ in ("submit", "button", "image", "checkbox", "radio"):
            continue
        value = re.search(r'value="([^"]*)"', tag)
        fields[html_lib.unescape(name.group(1))] = html_lib.unescape(value.group(1)) if value else ""
    return fields


def ajax_hidden_fields(delta: str) -> dict[str, str]:
    """ASP.NET AJAX answers in 'length|type|id|content|' segments; returns the updated hidden fields
    (__VIEWSTATE, __EVENTVALIDATION …)."""
    out: dict[str, str] = {}
    i = 0
    while i < len(delta):
        a = delta.find("|", i)
        if a < 0 or not delta[i:a].isdigit():
            break
        length = int(delta[i:a])
        b = delta.find("|", a + 1)
        c = delta.find("|", b + 1)
        if b < 0 or c < 0:
            break
        kind, ident, content = delta[a + 1:b], delta[b + 1:c], delta[c + 1:c + 1 + length]
        if kind == "hiddenField":
            out[ident] = content
        i = c + 1 + length + 1
    return out


def read_anzctr_workbook(blob: bytes) -> dict[str, list[dict[str, Any]]]:
    """The download is a zip holding one .xlsx with a sheet per section. Returns {sheet: [row dicts]}."""
    from openpyxl import load_workbook
    data = blob
    if blob[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            inner = [n for n in z.namelist() if n.lower().endswith(".xlsx")]
            if inner:
                data = z.read(inner[0])
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    out: dict[str, list[dict[str, Any]]] = {}
    for ws in wb.worksheets:
        rows = ws.iter_rows(values_only=True)
        header = next(rows, None)
        if not header:
            continue
        keys = [str(h or "").strip().upper() for h in header]
        out[ws.title.strip().upper()] = [dict(zip(keys, r)) for r in rows if any(c not in (None, "") for c in r)]
    return out


def parse_anzctr(book: dict[str, list[dict[str, Any]]], start_year: int = 2015) -> list[TrialRecord]:
    by_trial: dict[Any, dict[str, list[dict]]] = {}
    for sheet, rows in book.items():
        if sheet == "TRIAL":
            continue
        for r in rows:
            by_trial.setdefault(r.get("TRIAL ID"), {}).setdefault(sheet, []).append(r)
    out = []
    for t in book.get("TRIAL", []):
        actrn = str(t.get("ACTRN") or "").strip()
        if not actrn:
            continue
        rid = actrn if actrn.upper().startswith("ACTRN") else f"ACTRN{actrn}"
        extra = by_trial.get(t.get("TRIAL ID"), {})
        start = iso_date(t.get("ACTUAL START DATE") or t.get("ANTICIPATED START DATE"))
        if start and int(start[:4]) < start_year:
            continue
        end = iso_date(t.get("ACTUAL END DATE") or t.get("ANTICIPATED END DATE"))
        codes = [str(r.get("INTERVENTION CODE") or "") for r in extra.get("INTERVENTION CODE", [])]
        typ = "DRUG" if any("drug" in c.lower() for c in codes) else intervention_type(" ".join(codes))
        interventions = drug_interventions(_text(t.get("INTERVENTIONS")), typ)
        countries = ["Australia"] if t.get("RECRUITMENT STATE") or extra.get("HOSPITAL") or extra.get("POSTCODE") else []
        countries += [str(r.get("COUNTRY")) for r in extra.get("COUNTRY OUTSIDE AUSTRALIA", []) if r.get("COUNTRY")]
        rc = _text(t.get("RECRUITMENT COUNTRY"))
        if rc and rc not in countries:
            countries.insert(0, rc)
        secondary = [_text(r.get("ADDITIONAL TRIAL IDENTIFIERS")) for r in extra.get("ADDITIONAL TRIAL IDENTIFIERS", [])]
        sponsor_type_text = _text(t.get("PRIMARY SPONSOR TYPE"))
        results = [{"type": _text(r.get("TYPE")), "doi": _text(r.get("DOI")), "details": _text(r.get("CITATIONS OR OTHER DETAILS"))}
                   for r in extra.get("STUDY RESULTS", [])]
        pubs = [{"title": _text(r.get("TITLE")), "year": _text(r.get("YEAR OF PUBLICATION")), "doi": _text(r.get("DOI"))}
                for r in extra.get("EXTERNAL PUBLICATIONS", [])]
        field = lambda k: _text(t.get(k))
        out.append(TrialRecord(
            registry="ANZCTR", registry_id=rid, title=field("STUDY TITLE") or field("SCIENTIFIC TITLE"),
            status=status_code(field("RECRUITMENT STATUS"), end), sponsor=field("PRIMARY SPONSOR NAME"),
            sponsor_type="industry" if "commercial" in sponsor_type_text.lower() or "industry" in sponsor_type_text.lower() else sponsor_kind(sponsor_type_text),
            conditions=[_text(r.get("HEALTH CONDITION")) for r in extra.get("HEALTH CONDITION", []) if r.get("HEALTH CONDITION")],
            interventions=interventions, phase=phases(field("PHASE")), study_type=(field("STUDY TYPE") or "Interventional").upper(),
            start_date=start, completion_date=end, first_posted=iso_date(t.get("APPROVAL DATE") or t.get("SUBMIT DATE")),
            last_updated=None, country_names=list(dict.fromkeys(c for c in countries if c)),
            source_url=f"https://www.anzctr.org.au/{rid}.aspx", retrieved_at=datetime.now(timezone.utc).isoformat(),
            raw={"registry": "ANZCTR", "secondary_ids": [s for s in secondary if s and s.lower() != "nil"],
                 "sites": [{"name": _text(r.get("HOSPITAL")), "country": "Australia"} for r in extra.get("HOSPITAL", [])],
                 "funders": [_text(r.get("FUNDING SOURCE NAME")) for r in extra.get("FUNDING SOURCE", [])],
                 "results": results, "publications": pubs, "results_posted": bool(results),
                 "sections": [
                     {"title": "Study", "rows": [["Scientific title", field("SCIENTIFIC TITLE")], ["Acronym", field("TRIAL ACRONYM")],
                                                  ["Brief summary", field("BRIEF SUMMARY")], ["Purpose", field("PURPOSE")],
                                                  ["Allocation", field("ALLOCATION")], ["Masking", field("MASKING")]]},
                     {"title": "Interventions", "rows": [["Intervention", field("INTERVENTIONS")], ["Comparator", field("COMPARATOR")],
                                                          ["Intervention codes", ", ".join(codes)]]},
                     {"title": "Participants", "rows": [["Inclusion", field("INCLUSIVE CRITERIA")], ["Exclusion", field("EXCLUSIVE CRITERIA")],
                                                         ["Gender", field("INCLUSIVE GENDER")], ["Target sample size", field("TARGET SAMPLE SIZE")],
                                                         ["Final sample size", field("FINAL SAMPLE SIZE")]]},
                 ]},
        ))
    return out


class ANZCTRAgent(NationalAgent):
    registry_name = "ANZCTR"
    home_url = "https://www.anzctr.org.au/"

    @staticmethod
    def _check_blocked(r: httpx.Response, step: str = "search") -> None:
        """ANZCTR refuses our automated reader: since December 2026 its search answers requests from the
        nightly agent with its own error page and HTTP 403, while the identical request from a browser works
        (checked 16 Dec 2026, also without cookies or referrer). That is a rule against automated or cloud
        visitors, so it is reported as blocked; we do not disguise the agent as a browser."""
        if r.status_code == 403:
            raise SourceBlocked(f"Blocked: ANZCTR refuses automated requests (HTTP 403 at the {step} step, from its own "
                                "error page). The same search works in a browser, so the registry is turning away "
                                "automated visitors. Checked again every night; ANZCTR (info@anzctr.org.au) can supply data on request.")

    async def _export(self, client: httpx.AsyncClient, term: str) -> bytes:
        """Search with the public form (the page's own AJAX request), then press its Download button.
        The server keeps the search in the visitor's session, so the download holds only the matching
        trials. Checked in a browser in December 2026: about 0.4 MB per search word."""
        r = await get_with_retry(client, ANZCTR_SEARCH)
        self._check_blocked(r, "search page")
        r.raise_for_status()
        form = _form_fields(r.text)
        if "__VIEWSTATE" not in form:
            raise RuntimeError("search form not found (the site may be checking for automated visitors)")
        form.update({"ctl00$body$tsmAJAXScriptManager": "ctl00$body$tsmAJAXScriptManager|ctl00$body$SearchSubmit",
                     "ctl00$body$searchTxtBx": term, "__ASYNCPOST": "true", "ctl00$body$SearchSubmit": "SEARCH"})
        r = await client.post(ANZCTR_SEARCH, data=form, headers={"X-MicrosoftAjax": "Delta=true", "X-Requested-With": "XMLHttpRequest"})
        self._check_blocked(r, "search")
        r.raise_for_status()
        form.update(ajax_hidden_fields(r.text))
        for k in ("__ASYNCPOST", "ctl00$body$SearchSubmit", "ctl00$body$tsmAJAXScriptManager"):
            form.pop(k, None)
        form.update({"ctl00$body$drpDwnLstDownload": "all.xls", "ctl00$body$btnDownload": "DOWNLOAD"})
        r = await client.post(ANZCTR_SEARCH, data=form)
        self._check_blocked(r, "download")
        r.raise_for_status()
        if not r.content.startswith(b"PK"):
            raise RuntimeError("the download returned a web page, not the trial file")
        if len(r.content) > 30_000_000:
            raise RuntimeError("the download held the whole registry instead of the search results; skipped")
        return r.content

    async def search(self, keywords: list[str], start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        found: dict[str, TrialRecord] = {}
        async with httpx.AsyncClient(timeout=300, headers=HEADERS, follow_redirects=True) as client:
            for term in keywords:
                try:
                    blob = await self._export(client, term)
                    for rec in parse_anzctr(read_anzctr_workbook(blob), start_year):
                        found.setdefault(rec.registry_id, rec)
                except SourceBlocked:
                    raise  # no point trying the other search words
                except Exception as exc:  # noqa: BLE001
                    self.last_errors.append(f"'{term}': {type(exc).__name__}: {str(exc)[:120]}")
                await asyncio.sleep(1)
        if not found and self.last_errors:
            raise RuntimeError("ANZCTR could not be read: " + "; ".join(self.last_errors[:2]))
        return list(found.values())


# ---------------------------------------------------------------------------- status-only registries

class _Unavailable(NationalAgent):
    available = False

    async def search(self, keywords: list[str], start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        return []


class ChiCTRAgent(_Unavailable):
    registry_name = "ChiCTR"
    home_url = "https://www.chictr.org.cn/searchprojEN.html"
    unavailable_reason = ("Blocked: ChiCTR's firewall (Alibaba Cloud WAF) rejects automated requests. "
                          "Collection starts once ChiCTR grants data access.")


class CTRIAgent(_Unavailable):
    registry_name = "CTRI"
    home_url = "https://ctri.nic.in/Clinicaltrials/advancesearchmain.php"
    unavailable_reason = ("Blocked: every CTRI search needs a captcha, and trial pages open only from a search. "
                          "Collection starts once ICMR/CTRI grants data access.")


class JRCTAgent(_Unavailable):
    registry_name = "jRCT"
    home_url = "https://jrct.mhlw.go.jp/"
    unavailable_reason = ("Offline: Japan's ministry shut jRCT down on 4 Dec 2026 after unauthorised access. "
                          "Checked again every night.")


NATIONAL_AGENTS = {"isrctn": ISRCTNAgent, "irct": IRCTAgent, "anzctr": ANZCTRAgent,
                   "chictr": ChiCTRAgent, "ctri": CTRIAgent, "jrct": JRCTAgent}
