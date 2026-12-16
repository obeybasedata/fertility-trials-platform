"""Public HTML collector for the legacy EU Clinical Trials Register (EudraCT).

EMA provides no API for the EU CTR, so this agent reads the public search and
protocol pages. Protocol pages use a fixed layout: rows of
<td class="first">CODE</td><td class="second">LABEL</td><td class="third">VALUE</td>,
grouped in blocks such as "D.IMP: 1", with English + national-language text in
nested tables. Fields are read by their protocol code (A.3, B.1.1, E.7.3 …),
which is stable, rather than by guessing from label wording.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any

import httpx

from app.agents.base import RegistryAgent, FERTILITY_TERMS, EUDRACT_SEARCH_TERMS, get_with_retry, is_fertility_drug_trial
from app.models import TrialRecord

BASE = "https://www.clinicaltrialsregister.eu"
SEARCH_URL = f"{BASE}/ctr-search/search"
TRIAL_URL = f"{BASE}/ctr-search/trial/{{eudract}}/{{country}}"
# Country protocol links only: two upper-case letters followed by the end of the path.
# ("/trial/<id>/results" links must not be read as a country code.)
LINK_RE = re.compile(r"/ctr-search/trial/(\d{4}-\d{6}-\d{2})/([A-Z]{2}|3[Rr][Dd])(?=$|[/?#\"'])")
ID_RE = re.compile(r"\b(\d{4}-\d{6}-\d{2})\b")
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; FertilityTrialsResearch/1.0; public registry research)"}
MAX_PAGES_PER_TERM = 25  # 20 results per page
COUNTRIES = {
    "AT": "Austria", "BE": "Belgium", "BG": "Bulgaria", "HR": "Croatia", "CY": "Cyprus",
    "CZ": "Czechia", "DK": "Denmark", "EE": "Estonia", "FI": "Finland", "FR": "France",
    "DE": "Germany", "GR": "Greece", "HU": "Hungary", "IS": "Iceland", "IE": "Ireland",
    "IT": "Italy", "LV": "Latvia", "LI": "Liechtenstein", "LT": "Lithuania", "LU": "Luxembourg",
    "MT": "Malta", "NL": "Netherlands", "NO": "Norway", "PL": "Poland", "PT": "Portugal",
    "RO": "Romania", "SK": "Slovakia", "SI": "Slovenia", "ES": "Spain", "SE": "Sweden",
    "GB": "United Kingdom", "NI": "Northern Ireland", "3RD": "Outside EU/EEA",
}
# EU CTR trial statuses mapped to the ClinicalTrials.gov vocabulary used across the site.
STATUS_MAP = {
    "ongoing": "ONGOING", "restarted": "ONGOING", "completed": "COMPLETED",
    "prematurely ended": "TERMINATED", "temporarily halted": "SUSPENDED", "suspended by ca": "SUSPENDED",
    "prohibited by ca": "WITHDRAWN", "not authorised": "WITHDRAWN", "trial now transitioned": "TRANSITIONED",
}
PHASE_CODES = {"E.7.1": "PHASE1", "E.7.2": "PHASE2", "E.7.3": "PHASE3", "E.7.4": "PHASE4"}


class _ProtocolParser(HTMLParser):
    """Collects (block, code, label, values) rows, the summary table and links."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.fields: list[dict[str, Any]] = []
        self.summary: dict[str, str] = {}
        self.links: list[tuple[str, str]] = []
        self.text_parts: list[str] = []
        self.block = ""
        self._cells: list[dict[str, Any]] = []      # cells of the current outer row
        self._cell_stack: list[dict[str, Any]] = []  # open <td>s (outer and nested)
        self._href: str | None = None
        self._anchor: list[str] = []
        self._saved: list[tuple[list, list]] = []   # outer row state while a nested coded row is parsed
        self._depth = 0                              # current <table> nesting depth

    # The live register pages contain unclosed <td> tags (e.g. in the banner row). Browsers close
    # them implicitly; we do the same: a new <tr>, </tr> or </table> closes any cell still open in
    # the current table. Each cell remembers the table depth it was opened at.
    def _close_cells(self, min_depth: int):
        while self._cell_stack and self._cell_stack[-1]["depth"] >= min_depth:
            cell = self._cell_stack.pop()
            if not self._cell_stack:
                self._cells.append(cell)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._depth += 1
        elif tag == "tr":
            self._close_cells(self._depth)
            if "tricell" in (a.get("class") or "") and self._cell_stack:
                # A coded row nested inside another cell (e.g. MedDRA terms): parse it as its own row.
                self._saved.append((self._cells, self._cell_stack))
                self._cells, self._cell_stack = [], []
            elif not self._cell_stack:
                if self._cells:  # previous row was never closed
                    self._finish_row()
                self._cells = []
        elif tag in ("td", "th"):
            self._close_cells(self._depth)  # an unclosed sibling cell in the same row
            cell = {"tag": tag, "cls": a.get("class", "") or "", "text": [], "nested": [], "depth": self._depth}
            if self._cell_stack:  # a nested cell: its text becomes one "value" of the outer cell
                self._cell_stack[0]["nested"].append([])
            self._cell_stack.append(cell)
        elif tag == "a":
            self._href, self._anchor = a.get("href"), []
        elif tag == "br" and self._cell_stack:
            self._cell_stack[-1]["text"].append("\n")

    def handle_data(self, data):
        text = " ".join(data.split())
        if not text:
            return
        self.text_parts.append(text)
        if self._href is not None:
            self._anchor.append(text)
        if self._cell_stack:
            self._cell_stack[-1]["text"].append(text)
            outer = self._cell_stack[0]
            if len(self._cell_stack) > 1 and outer["nested"]:
                outer["nested"][-1].append(text)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell_stack:
            cell = self._cell_stack.pop()
            if not self._cell_stack:  # finished an outer cell
                self._cells.append(cell)
        elif tag == "tr":
            self._close_cells(self._depth)
            if not self._cell_stack:
                self._finish_row()
                if self._saved:
                    self._cells, self._cell_stack = self._saved.pop()
        elif tag == "table":
            self._close_cells(self._depth)
            self._depth = max(0, self._depth - 1)
        elif tag == "a" and self._href is not None:
            self.links.append((self._href, " ".join(self._anchor)))
            self._href = None

    def _finish_row(self):
        cells = self._cells
        self._cells = []
        if not cells:
            return
        text = lambda c: re.sub(r"\s+", " ", " ".join(c["text"])).strip()
        classes = [c["cls"] for c in cells]
        if len(cells) == 1 and cells[0]["tag"] == "th":  # a new section ("D. IMP Identification" …)
            self.block = ""
            return
        if len(cells) == 1 and "cellBlue" in classes[0]:
            label = text(cells[0])
            if re.match(r"^[A-Z](\.[A-Z0-9]+)*\s*:\s*\d+", label) or label.startswith(("D.IMP", "B.Sponsor")):
                self.block = label
            return
        if len(cells) >= 2 and "cellGrey" in classes[0]:
            self.summary[text(cells[0]).rstrip(":").strip().lower()] = text(cells[1])
            return
        if len(cells) >= 3 and "first" in classes[0]:
            value_cell = cells[2]
            nested = [re.sub(r"\s+", " ", " ".join(n)).strip() for n in value_cell["nested"]]
            values = [v for v in nested if v] or ([text(value_cell)] if text(value_cell) else [])
            self.fields.append({"block": self.block, "code": text(cells[0]), "label": text(cells[1]),
                                "values": values})

    @property
    def text(self) -> str:
        return "\n".join(self.text_parts)


def _parse_page(html: str) -> _ProtocolParser:
    parser = _ProtocolParser()
    parser.feed(html)
    return parser


def _date(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(value[:10], fmt).date().isoformat()
        except ValueError:
            continue
    m = re.search(r"\d{4}-\d{2}-\d{2}", value)
    return m.group(0) if m else None


def _first(fields: list[dict], code: str | None = None, label: str | None = None) -> str:
    for f in fields:
        if (code is None or f["code"] == code) and (label is None or f["label"].lower().startswith(label)):
            if f["values"]:
                return f["values"][0]
    return ""


def _yes(value: str) -> bool:
    return value.strip().lower() == "yes"


def _products(fields: list[dict]) -> list[dict[str, str]]:
    """One entry per IMP block, preferring the INN, then product name, then trade name."""
    blocks: dict[str, dict[str, str]] = {}
    for f in fields:
        if not f["block"].startswith("D.IMP") or not f["values"]:
            continue
        b = blocks.setdefault(f["block"], {})
        label = f["label"].lower()
        if f["code"] == "D.3.8" or label.startswith("inn"):
            b.setdefault("inn", f["values"][0])
        elif f["code"] == "D.3.1" or label.startswith("product name"):
            b.setdefault("product", f["values"][0])
        elif f["code"] == "D.2.1.1.1" or label.startswith("trade name"):
            b.setdefault("trade", f["values"][0])
        elif label.startswith("imp role"):
            b.setdefault("role", f["values"][0])
        elif f["code"] == "D.3.11.4" and _yes(f["values"][0]):
            b["device_combination"] = "yes"
    out, seen = [], set()
    for b in blocks.values():
        name = b.get("inn") or b.get("product") or b.get("trade")
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        other = [x for x in (b.get("product"), b.get("trade")) if x and x != name]
        out.append({"name": name, "other_names": other, "role": b.get("role", ""),
                    "device_combination": b.get("device_combination", "")})
    return out


def normalize_eudract(eudract: str, country: str, search_text: str, detail_html: str, start_year: int = 2015) -> TrialRecord | None:
    p = _parse_page(detail_html)
    fields = p.fields
    title = _first(fields, "A.3") or _first(fields, label="full title")
    if not title:
        return None  # not a protocol page (error page, maintenance page …)
    lay_title = _first(fields, "A.3.1")
    sponsor = _first(fields, "B.1.1") or _first(fields, label="name of sponsor")
    sponsor_status = _first(fields, label="status of the sponsor")
    conditions = [v for v in (_first(fields, "E.1.1"), _first(fields, "E.1.1.1")) if v]
    conditions += [f["values"][0] for f in fields if f["code"] == "E.1.2" and f["label"].lower().startswith("term") and f["values"]]
    conditions = list(dict.fromkeys(conditions))
    phases = [PHASE_CODES[f["code"]] for f in fields if f["code"] in PHASE_CODES and f["values"] and _yes(f["values"][0])]
    status_text = p.summary.get("trial status") or _first(fields, label="end of trial status")
    status = STATUS_MAP.get(status_text.strip().lower(), status_text.upper().replace(" ", "_") or "UNKNOWN")
    first_entered = _date(p.summary.get("date on which this record was first entered in the eudract database"))
    authority_date = _date(_first(fields, label="date of competent authority decision"))
    global_end = _date(_first(fields, label="date of the global end of the trial"))
    first_posted = first_entered or authority_date
    if first_posted and int(first_posted[:4]) < start_year:
        return None
    products = _products(fields)
    interventions = [{"type": "DRUG", "name": pr["name"], "description": f"IMP role: {pr['role']}" if pr["role"] else "",
                      "other_names": pr["other_names"]} for pr in products]
    if not interventions:
        interventions = [{"type": "DRUG", "name": "Investigational medicinal product (name not published)",
                          "description": "", "other_names": []}]
    countries = [COUNTRIES.get(country.upper(), country.upper())] if country else []
    raw = {
        "registry": "EudraCT / EU Clinical Trials Register",
        "eudract_number": eudract,
        "country_detail": country,
        "registry_status": status_text,
        "lay_title": lay_title,
        "summary": p.summary,
        # Only the coded protocol fields: compact, stable between visits, and readable on the site.
        "fields": [[f["block"], f["code"], f["label"], f["values"][:2]] for f in fields if f["values"]][:600],
    }
    return TrialRecord(
        registry="EudraCT", registry_id=eudract, title=title, status=status, sponsor=sponsor,
        sponsor_type="industry" if sponsor_status.strip().lower() == "commercial" else ("other" if sponsor_status else "unknown"),
        conditions=conditions, interventions=interventions, phase=phases, study_type="INTERVENTIONAL",
        start_date=authority_date, completion_date=global_end, first_posted=first_posted, last_updated=None,  # EU CTR publishes no update date
        country_names=countries,
        source_url=TRIAL_URL.format(eudract=eudract, country=country) if country else f"{SEARCH_URL}?query={eudract}",
        retrieved_at=datetime.now(timezone.utc).isoformat(), raw=raw,
    )


class EudraCTAgent(RegistryAgent):
    registry_name = "EudraCT"

    async def search(self, keywords: list[str] | None = None, start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        terms = keywords or EUDRACT_SEARCH_TERMS
        found: dict[str, dict[str, Any]] = {}
        self.last_errors: list[str] = []
        async with httpx.AsyncClient(timeout=40, headers=HEADERS, follow_redirects=True) as client:
            for term in terms:
                for page in range(1, MAX_PAGES_PER_TERM + 1):
                    params = {"query": term, "dateFrom": f"{start_year}-01-01", "page": page}
                    response = await get_with_retry(client, SEARCH_URL, params=params)
                    response.raise_for_status()
                    parser = _parse_page(response.text)
                    links = [(m.group(1), m.group(2).upper()) for href, _ in parser.links if (m := LINK_RE.search(href or ""))]
                    if not links:
                        break
                    for trial_id, country in links:
                        item = found.setdefault(trial_id, {"countries": []})
                        if country not in item["countries"]:
                            item["countries"].append(country)
                    has_next = any(f"page={page + 1}" in (href or "") for href, _ in parser.links)
                    if not has_next:
                        break
                    await asyncio.sleep(0.4)
            sem = asyncio.Semaphore(3)

            async def fetch(trial_id: str, details: dict) -> TrialRecord | None:
                # Prefer an EU member-state protocol over the third-country one.
                codes = sorted(details["countries"], key=lambda c: (c == "3RD", c))
                country = codes[0] if codes else ""
                async with sem:
                    try:
                        url_country = "3rd" if country == "3RD" else country
                        response = await get_with_retry(client, TRIAL_URL.format(eudract=trial_id, country=url_country), tries=2)
                        response.raise_for_status()
                        await asyncio.sleep(0.2)
                    except httpx.HTTPError as exc:
                        self.last_errors.append(f"{trial_id}: {type(exc).__name__}")
                        return None
                record = normalize_eudract(trial_id, country, "", response.text, start_year)
                if record:
                    record.country_names = list(dict.fromkeys(COUNTRIES.get(c, c) for c in codes))
                    record.raw["country_codes"] = codes
                return record if record and is_fertility_drug_trial(record) else None

            records = await asyncio.gather(*(fetch(tid, d) for tid, d in found.items()))
        if len(self.last_errors) > 10:
            self.last_errors = self.last_errors[:10] + [f"… and {len(self.last_errors) - 10} more pages failed"]
        return [r for r in records if r is not None]
