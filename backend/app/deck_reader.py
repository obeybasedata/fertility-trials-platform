"""Investor presentations (slide decks): find them, read their text, keep the lines about tracked drugs and trials.

Companies put their pipeline on investor slides long before (or instead of) a press release: the phase a
drug has reached, when data are expected ("Phase 3 readout H2 2027"), the next filing.  Each night this
reader looks on every company's investor pages (and the "Presentations" page they link to) for PDF decks,
downloads the newest few it has not read yet, extracts the text of every slide and keeps only the short
lines that name a drug or trial in the database, with the slide number and a link to the deck.

What is kept is a short extract and a link, never the deck itself: decks are the company's own public
investor material, and the site shows the line, the slide it is on and where to read the rest.

Slides that are pictures (no text layer) cannot be read without OCR; they are counted ("image_pages")
so the gap is visible, and OCR can be added later if a company's decks are mostly images.
"""
from __future__ import annotations

import asyncio
import io
import re
import time
from datetime import date, datetime, timezone
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

DECK_RULES_VERSION = 4           # 4: decks are also read for company-reported programmes (programmes.py); raise when the extraction rules change: decks are then read again
MAX_DECKS_PER_COMPANY = 3        # new decks read per company per night (newest first)
KEEP_DECKS_PER_COMPANY = 6       # decks kept on the site per company (newest)
MAX_PDF_BYTES = 40 * 1024 * 1024  # bigger files are skipped (and the skip is reported)
MAX_PAGES = 120
# Annual and interim reports: long PDFs whose pipeline pages name the drugs and their next steps.
MAX_REPORTS_PER_COMPANY = 1      # new reports read per company per night (newest first)
MAX_REPORT_BYTES = 80 * 1024 * 1024
MAX_REPORT_PAGES = 400
OLDEST_DECK_YEAR = date.today().year - 2   # older decks describe a pipeline that has moved on
MAX_FACTS_PER_DECK = 16
MAX_FACTS_PER_TERM = 4
FACT_MAX_CHARS = 220

# Links that are slide decks (in the link text or the file name) …
DECK_WORD = re.compile(
    r"presentation|\bdeck\b|slides?\b|corporate overview|company overview|investor (?:day|update|overview)|"
    r"r&d day|r ?& ?d update|capital markets? day|cmd\b|jp ?morgan|jpm\b|healthcare conference|pipeline|"
    r"webcast slides|earnings (?:call|slides)|results (?:presentation|slides)", re.I)
# Company reports (annual, interim, quarterly): read too, one a night, for their pipeline pages …
REPORT_WORD = re.compile(
    r"annual report|integrated report|annual review|interim report|half[- ]year(?:ly)? report|semi-annual report|"
    r"quarterly report|q[1-4] report|year[- ]end report|\b10-?k\b|\b20-?f\b|\b10-?q\b|\bar ?20\d{2}\b", re.I)
# … and the PDFs on the same pages that are neither (governance and other documents).
NOT_DECK = re.compile(
    r"sustainability|esg\b|proxy|governance|code of conduct|policy|charter|articles of association|remuneration|"
    r"prospectus|notice of (?:agm|meeting)|minutes|factsheet|fact sheet|dividend|tax|modern slavery|gender pay|"
    r"esef|xbrl|financial statements? only|summary financial", re.I)
# Links to the page that lists the presentations.
PRESENTATIONS_PAGE = re.compile(
    r"^(?:events?\s*(?:and|&)\s*)?presentations?$|^investor presentations?$|^reports?\s*(?:and|&)\s*presentations?$|"
    r"^presentations?\s*(?:and|&)\s*(?:events?|webcasts?|reports?)$|^corporate presentations?$|^webcasts?\s*(?:and|&)\s*presentations?$|"
    r"^(?:annual|financial|quarterly|interim)\s+reports?(?:\s*(?:and|&)\s*\w+)?$|^reports?$|^quarterly results$|^results (?:and|&) reports$", re.I)
PDF_HREF = re.compile(r"\.pdf(?:\?|#|$)|/static-files/|/download/|/files/.*\d{4}", re.I)

# Fertility words that must be on the same slide line for a drug that is not a research code: big-company decks
# name estradiol, heparin, semaglutide … for other diseases ("women's health" alone is not enough).
STRICT_FERTILITY = re.compile(
    r"\b(infertil\w*|fertility|subfertil\w*|ivf|icsi|in vitro fertili[sz]ation|assisted reproduct\w*|embryo\w*|oocyte\w*|"
    r"ovarian stimulation|controlled ovarian|ovulation induction|luteal phase|live birth\w*|implantation|frozen embryo|"
    r"poor responders?|ovarian reserve|pcos|polycystic|anovulat\w*|intrauterine insemination|\biui\b|endometrio\w*|"
    r"recurrent (?:pregnancy loss|miscarriage)|miscarriage|ohss|azoospermi\w*|oligozoospermi\w*|sperm\w*|"
    r"male infertility|reproductive medicine|preterm|pre-?eclampsia|uterine fibroids?|adenomyosis)\b", re.I)
PHASE_RE = re.compile(r"\b(?:phase|ph\.?)\s*(1/2|2/3|1b/2a|2a/b|1b|2a|2b|3b|[123]|i{1,3}(?:/i{1,3})?|iv)\b", re.I)
STAGE_RE = re.compile(r"\b(pre-?clinical|discovery|ind[- ]enabling|registration(?:al)?|pivotal|approved|marketed|launch\w*|"
                      r"nda|bla|maa|filing|filed|submission|pdufa|topline|top-line|readout|read-out|data|results|"
                      r"enrol\w*|enroll\w*|recruit\w*|first patient|last patient|fpi|lpi|initiat\w*|start\w*)\b", re.I)
TIMING_RE = re.compile(r"\b(?:[hq][1-4]|1h|2h|[1-4]q|mid|early|late|end|year[- ]end|ye)\s*[-'’]?\s*(?:20)?\d{2}\b|\b20\d{2}\b", re.I)
ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "i/ii": "1/2", "ii/iii": "2/3"}


def _host(url: str) -> str:
    return urlparse(url).netloc.lower().removeprefix("www.")


JUNK = re.compile(r"\b(?:download(?: the)?|pdf|view|open|opens in a new (?:tab|window)|click here|read more|here|file|"
                  r"\d+(?:\.\d+)?\s*[km]b)\b|[()\[\]]", re.I)


def _strip_junk(text: str) -> str:
    """Link text without "Download", "PDF", file sizes … (often all a deck's link says)."""
    return " ".join(JUNK.sub(" ", text).split()).strip(" -–|:,")


def deck_links(html: str, base: str, parse_date) -> tuple[list[dict], list[str]]:
    """PDF decks linked from an investor page, and links to its presentations page(s)."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    decks, pages, seen = [], [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urljoin(base, href)
        text = " ".join((a.get_text(" ") or a.get("title") or a.get("aria-label") or "").split())
        if PRESENTATIONS_PAGE.match(text) and _host(url) == _host(base) and not PDF_HREF.search(url):
            if url.split("#")[0] != base.split("#")[0] and url not in pages:
                pages.append(url)
            continue
        if not PDF_HREF.search(url):
            continue
        # The link text is often just "PDF" or "Download": use the card around it for the name and date.
        context, el = _strip_junk(text), a
        when = None
        for _ in range(4):
            if el is None:
                break
            if el is not a and len(el.find_all("a", href=True)) > 4:
                break
            block = " ".join(el.get_text(" ").split())
            when = when or parse_date(block) or next(
                (t.get("datetime")[:10] for t in el.find_all("time") if t.get("datetime")), None)
            if len(context) < 12:
                head = el.find(["h2", "h3", "h4", "h5", "strong", "b"]) if el is not a else None
                head_text = _strip_junk(head.get_text(" ")) if head is not None else ""
                if len(head_text) >= 8:
                    context = head_text
                elif 12 <= len(_strip_junk(block)) <= 300:
                    context = _strip_junk(block)
            if when and len(context) >= 12:
                break
            el = el.parent
        name = f"{context} {urlparse(url).path.rsplit('/', 1)[-1]}"
        kind = "report" if REPORT_WORD.search(name) else "presentation" if DECK_WORD.search(name) else None
        if not kind or NOT_DECK.search(name):
            continue
        if url in seen:
            continue
        seen.add(url)
        if not when:
            m = re.search(r"(?<!\d)(20\d{2})(?:[-_/]?([01]\d))?(?!\d)", urlparse(url).path)
            if m and int(m.group(1)) <= date.today().year + 1:
                mo = m.group(2) if m.group(2) and 1 <= int(m.group(2)) <= 12 else None
                when = f"{m.group(1)}-{mo}-01" if mo else f"{m.group(1)}"  # a year alone: the PDF's own date is preferred
        title = re.sub(r"\s+", " ", context).strip(" -–|:")
        if title[:1].islower():  # a sentence fragment from the page, not a name: the PDF's own title is used later
            title = ""
        decks.append({"url": url, "title": title or ("Company report" if kind == "report" else "Investor presentation"),
                      "date": when, "kind": kind})
    return decks, pages[:2]


def pdf_text(data: bytes, max_pages: int = MAX_PAGES) -> tuple[list[str], dict]:
    """Text of each page (slide) and the file's own metadata (title, creation date)."""
    from pypdf import PdfReader  # imported here so the rest of the site never needs it
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for page in reader.pages[:max_pages]:
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            pages.append("")
    meta = {}
    try:
        info = reader.metadata or {}
        meta["title"] = str(info.get("/Title") or "").strip()
        m = re.match(r"D:(\d{4})(\d{2})(\d{2})", str(info.get("/CreationDate") or ""))
        if m:
            meta["date"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    except Exception:
        pass
    meta["total_pages"] = len(reader.pages)
    return pages, meta


def _phase(text: str) -> str | None:
    m = PHASE_RE.search(text)
    if not m:
        return None
    p = m.group(1).lower()
    return "Phase " + ROMAN.get(p, p).upper().replace("A", "a").replace("B", "b")


def _lines(page: str) -> list[str]:
    return [" ".join(l.split()) for l in page.splitlines() if l.strip()]


def deck_facts(company: str, pages: list[str], m: dict, deck_date: str | None, fertility_re, upcoming_from_text) -> list[dict]:
    """Short lines from the slides that name a tracked drug or trial, with what they say about it."""
    info = m["by_company"].get(company) or {"trials": set(), "drugs": {}}
    whole = "\n".join(pages)
    fertile = bool(fertility_re.search(whole))
    facts, seen, per_term = [], set(), {}
    for n, page in enumerate(pages, start=1):
        lines = _lines(page)
        if not lines:
            continue
        hits: list[tuple[re.Pattern, str, str]] = []  # (pattern, kind, id)
        for rx_name in ("NCT", "EU"):
            rx = re.compile(r"\bNCT\d{8}\b", re.I) if rx_name == "NCT" else re.compile(r"\b(?:19|20)\d{2}-\d{6}-\d{2}\b")
            for hit in set(rx.findall(page)):
                ref = m["trial_index"].get(hit.upper())
                if ref:
                    hits.append((re.compile(re.escape(hit), re.I), "trial", ref["registry_id"]))
        for acr, ids in m["acronyms"].items():
            for tid in ids:
                if tid in info["trials"] and re.search(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", page):
                    hits.append((re.compile(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])"), "trial", tid))
        for did, pats in m["drug_terms"].items():
            if did in m.get("own_only", ()) and did not in info["drugs"]:
                continue
            for rx, name, is_code in pats:
                # A research code identifies the drug anywhere; a drug name only with a fertility word on the
                # same line (checked below), and on a slide of a fertility company's deck or one of its own trial drugs.
                if rx.search(page) and (is_code or (fertile and STRICT_FERTILITY.search(page)) or did in info["drugs"]):
                    # the company's own trial drug in its own fertility deck needs no fertility word on the line
                    own = did in info["drugs"] and fertile
                    hits.append((rx, "drug" if is_code or own else "drug-name", did))
                    # every name and code is checked (no early stop): which one comes first must not decide the result
        for rx, kind, ident in hits:
            strict = kind == "drug-name"
            kind = "drug" if strict else kind
            for i, line in enumerate(lines):
                if not rx.search(line):
                    continue
                if re.match(r"\s*(?:notes?|source|footnote|\*|\d\))\b", line, re.I):
                    continue  # footnotes and sources
                # Pipeline tables put the phase or the next milestone in the next cell: read up to two more lines.
                window = line
                for extra in lines[i + 1:i + 3]:
                    # only cells of the same row (a phase, a milestone, a date), not the next product's name
                    if len(window) + len(extra) > FACT_MAX_CHARS or rx.search(extra) or re.match(r"\s*(?:notes?|source)\b", extra, re.I) or not (
                            PHASE_RE.search(extra) or STAGE_RE.search(extra) or TIMING_RE.search(extra)):
                        break
                    window += " · " + extra
                if not (PHASE_RE.search(window) or STAGE_RE.search(window) or TIMING_RE.search(window)):
                    continue
                if strict and not STRICT_FERTILITY.search(line):
                    continue
                if len(window) > FACT_MAX_CHARS:
                    window = window[:FACT_MAX_CHARS - 1].rsplit(" ", 1)[0] + "…"
                key = (n, window.lower())
                if key in seen or per_term.get(ident, 0) >= MAX_FACTS_PER_TERM:
                    continue
                seen.add(key)
                per_term[ident] = per_term.get(ident, 0) + 1
                fact = {"page": n, "text": window, "drug_ids": [], "trial_ids": [], "related_trial_ids": []}
                (fact["drug_ids"] if kind == "drug" else fact["trial_ids"]).append(ident)
                if kind == "drug":
                    fact["related_trial_ids"] = sorted(info["drugs"].get(ident, ()))
                ph = _phase(window)
                if ph:
                    fact["phase"] = ph
                ahead = upcoming_from_text(window.replace(" · ", " "), deck_date, [rx])
                if ahead:
                    fact["upcoming"] = ahead[:2]
                facts.append(fact)
    # Merge facts that are the same line on the same slide found for two terms (drug name + trial acronym).
    # (also when one line is part of the other: keep the longer one, with both sets of ids)
    out: list[dict] = []
    for f in sorted(facts, key=lambda f: (f["page"], -len(f["text"]))):
        same = next((g for g in out if g["page"] == f["page"] and f["text"].lower() in g["text"].lower()), None)
        if same:
            for fld in ("drug_ids", "trial_ids", "related_trial_ids"):
                same[fld] = sorted(set(same[fld]) | set(f[fld]))
            same["related_trial_ids"] = [t for t in same["related_trial_ids"] if t not in same["trial_ids"]]
        else:
            out.append(f)
    out.sort(key=lambda f: f["page"])
    # Lines with a phase or a date first, when there are too many.
    if len(out) > MAX_FACTS_PER_DECK:
        best = sorted(out, key=lambda f: (not f.get("upcoming"), not f.get("phase"), f["page"]))[:MAX_FACTS_PER_DECK]
        out = sorted(best, key=lambda f: f["page"])
    return out


async def _download(client: httpx.AsyncClient, url: str, sem: asyncio.Semaphore, limit: int = MAX_PDF_BYTES) -> bytes:
    async with sem:
        async with client.stream("GET", url, timeout=httpx.Timeout(90.0, connect=20.0)) as r:
            r.raise_for_status()
            size = int(r.headers.get("content-length") or 0)
            if size > limit:
                raise ValueError(f"too large ({size // 1048576} MB)")
            chunks, total = [], 0
            async for chunk in r.aiter_bytes():
                total += len(chunk)
                if total > limit:
                    raise ValueError(f"too large (over {limit // 1048576} MB)")
                chunks.append(chunk)
    data = b"".join(chunks)
    if not data.lstrip()[:5].startswith(b"%PDF"):
        raise ValueError("not a PDF")
    return data


def deck_id(url: str) -> str:
    import hashlib
    return "deck-" + hashlib.sha1(url.split("#")[0].encode()).hexdigest()[:12]


async def read_company_decks(client, company: dict, m: dict, checked: dict, sem, deadline: float, h) -> tuple[list[dict], dict]:
    """New decks of one company. `h` holds the news agent's helpers (get, parse_date, … ) to avoid an import cycle."""
    name = company["company"]
    status = {"found": 0, "read": 0, "facts": 0, "skipped": [], "pages": []}
    sources = [u for u in company.get("investor_pages") or [] if not h.not_allowed(u)]
    if not sources:
        return [], status
    candidates: dict[str, dict] = {}
    queue, visited = list(sources), set()
    while queue and len(visited) < 4:
        url = queue.pop(0)
        if url in visited:
            continue
        visited.add(url)
        try:
            async with sem:
                r = await h.get(client, url)
            found, more = deck_links(r.text, str(r.url), h.parse_date)
            how = None
            if not found and url in sources:  # the page answered but draws its list with JavaScript
                from . import page_renderer
                html = await page_renderer.RENDERER.html(str(r.url)) if page_renderer.RENDERER else None
                if html:
                    found, more2 = deck_links(html, str(r.url), h.parse_date)
                    more = more or more2
                    how = "rendered page" if found else None
            status["pages"].append({"url": url, "decks": len(found), **({"method": how} if how else {})})
            for d in found:
                candidates.setdefault(d["url"].split("#")[0], d)
            queue.extend(u for u in more if u not in visited)
        except Exception as exc:
            status["pages"].append({"url": url, "decks": 0, "error": h.describe(exc)[1]})
    status["found"] = len(candidates)
    fresh = [d for u, d in candidates.items()
             if (not d.get("date") or d["date"][:4] >= str(OLDEST_DECK_YEAR))
             and (u not in checked or ("e" in checked[u] and checked[u].get("n", 1) < 3))]
    fresh.sort(key=lambda d: d.get("date") or "0000", reverse=True)
    todo = [d for d in fresh if d.get("kind") != "report"][:MAX_DECKS_PER_COMPANY] + \
        [d for d in fresh if d.get("kind") == "report"][:MAX_REPORTS_PER_COMPANY]
    records = []
    for d in todo:
        if time.monotonic() > deadline:
            break
        url = d["url"].split("#")[0]
        report = d.get("kind") == "report"
        try:
            data = await _download(client, url, sem, MAX_REPORT_BYTES if report else MAX_PDF_BYTES)
            pages, meta = await asyncio.to_thread(pdf_text, data, MAX_REPORT_PAGES if report else MAX_PAGES)
        except Exception as exc:
            tries = (checked.get(url) or {}).get("n", 0) + 1
            checked[url] = {"d": date.today().isoformat(), "e": str(exc)[:80] or type(exc).__name__, "n": tries}
            status["skipped"].append({"url": url, "why": str(exc)[:80] or type(exc).__name__})
            continue
        when = d.get("date") if d.get("date") and len(d["date"]) == 10 else (meta.get("date") or d.get("date"))
        if when and len(when) == 4:
            when = f"{when}-01-01"
        if when and when > (date.today().replace(year=date.today().year + 1)).isoformat():
            when = meta.get("date")  # a number in the file name, not a date
        if when and when[:4] < str(OLDEST_DECK_YEAR):
            checked[url] = {"d": date.today().isoformat(), "f": 0, "old": True}
            continue
        facts = deck_facts(name, pages, m, when, h.fertility_re, h.upcoming_from_text)
        from app import programmes  # company-reported programmes: every slide is read, matched or not
        for n_page, page_text in enumerate(pages, start=1):
            programmes.collect(name, page_text, {"url": url, "title": d.get("title") or meta.get("title") or "", "date": when,
                                                 "kind": "report" if report else "presentation", "page": n_page}, m)
        status["read"] += 1
        status["facts"] += len(facts)
        checked[url] = {"d": date.today().isoformat(), "f": len(facts)}
        title = d.get("title") or ""
        if len(title) < 8 and len(meta.get("title") or "") >= 8:
            title = meta["title"]
        records.append({
            "id": deck_id(url), "company": name, "title": title or ("Company report" if report else "Investor presentation"),
            "kind": "report" if report else "presentation", "url": url, "date": when,
            "pages": meta.get("total_pages", len(pages)),
            "image_pages": sum(1 for p in pages if len(p.strip()) < 15),  # slides with no text layer (pictures)
            "drug_ids": sorted({x for f in facts for x in f["drug_ids"]}),
            "trial_ids": sorted({x for f in facts for x in f["trial_ids"] + f["related_trial_ids"]}),
            "facts": facts,
            "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })
    return records, status


def keep_decks(previous: list[dict], new: list[dict], valid_trials: set, valid_drugs: set, reread: set | None = None) -> list[dict]:
    """Tonight's decks plus earlier ones, re-checked against today's dataset, newest few per company.
    `reread`: deck ids read again tonight; their earlier lines are replaced (or dropped when none are kept now)."""
    by_id = {d["id"]: d for d in previous if d["id"] not in (reread or set())}
    by_id.update({d["id"]: d for d in new})
    kept: dict[str, list[dict]] = {}
    for d in by_id.values():
        facts = []
        for f in d.get("facts") or []:
            f = {**f, "drug_ids": [x for x in f.get("drug_ids", []) if x in valid_drugs],
                 "trial_ids": [x for x in f.get("trial_ids", []) if x in valid_trials],
                 "related_trial_ids": [x for x in f.get("related_trial_ids", []) if x in valid_trials]}
            if f["drug_ids"] or f["trial_ids"]:
                facts.append(f)
        if not facts:
            continue
        d = {**d, "facts": facts,
             "drug_ids": sorted({x for f in facts for x in f["drug_ids"]}),
             "trial_ids": sorted({x for f in facts for x in f["trial_ids"] + f["related_trial_ids"]})}
        kept.setdefault(d["company"], []).append(d)
    out = []
    for decks in kept.values():
        decks.sort(key=lambda d: d.get("date") or "0000", reverse=True)
        out.extend(decks[:KEEP_DECKS_PER_COMPANY])
    out.sort(key=lambda d: d.get("date") or "0000", reverse=True)
    return out
