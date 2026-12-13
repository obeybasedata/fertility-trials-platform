"""News agent: reads the press-release and investor pages of the companies behind our trials and
keeps the articles that are about a trial or drug in our database.

Sources come from backend/data/company_sources.json (built from the "Fertility industries QC"
workbook). For every page the agent

1. lists the articles on it: an RSS/Atom feed when the page offers one, otherwise the links on
   the page that carry a date (or sit under a news-like path);
2. reads each article it has not read before;
3. keeps it only when it names one of our trials (NCT / EudraCT / CTIS number, or the trial's
   acronym in the sponsor's own news) or one of our drugs (name, brand or research code) in a
   fertility context;
4. tags it (results, regulatory, launch, partnership, conference, trial start, business) and pulls
   out forward-looking sentences with a future date ("topline data expected in Q2 2027").

Everything is written to frontend/public/data/news.json, which is also the agent's memory: the
articles already read are listed there, so each night only new ones are fetched. Registry dates
still in the future (estimated primary completion, study completion) are added as "upcoming"
milestones, so the trial and drug pages show what is coming even when a company says nothing.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

BACKEND = Path(__file__).resolve().parents[1]
SOURCES_FILE = BACKEND / "data" / "company_sources.json"
PUBLIC_DATA = BACKEND.parent / "frontend" / "public" / "data"
NEWS_FILE = PUBLIC_DATA / "news.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36 FertilityTrialsNewsAgent/1.0")
TIMEOUT = httpx.Timeout(25.0, connect=15.0)
MAX_NEW_ARTICLES_PER_COMPANY = 30   # articles read per company per night (first run reads the newest)
OLDEST_YEAR = 2015                   # stage-1 scope
MAX_CHECKED = 8000                   # remembered article URLs
TIME_BUDGET_S = 15 * 60              # the whole agent stops reading new articles after this

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE_RE = re.compile(
    r"\b(?:(?P<d1>\d{1,2})(?:st|nd|rd|th)?[\s.\-/]+(?P<m1>" + _MON + r")[\s.\-/,]+(?P<y1>(?:19|20)\d{2})"
    r"|(?P<m2>" + _MON + r")\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y2>(?:19|20)\d{2})"
    r"|(?P<y3>(?:19|20)\d{2})[\-/.](?P<m3>\d{1,2})[\-/.](?P<d3>\d{1,2})"
    r"|(?P<a4>\d{1,2})[/.](?P<b4>\d{1,2})[/.](?P<y4>(?:19|20)\d{2}))\b", re.I)

NCT_RE = re.compile(r"\bNCT\d{8}\b", re.I)
EU_RE = re.compile(r"\b(?:19|20)\d{2}-\d{6}-\d{2}(?:-\d{2})?\b")

FERTILITY_CONTEXT = re.compile(
    r"\b(infertil\w*|fertility|subfertil\w*|ivf|icsi|in vitro fertili[sz]ation|assisted reproduct\w*|"
    r"\bart\b cycles?|embryo\w*|oocyte\w*|egg retrieval|ovarian stimulation|controlled ovarian|ovulation induction|"
    r"luteal phase|live birth\w*|ongoing pregnanc\w*|clinical pregnanc\w*|implantation|frozen embryo|"
    r"poor (?:ovarian )?responders?|diminished ovarian reserve|pcos|polycystic ovar\w*|anovulat\w*|"
    r"intrauterine insemination|iui|reproductive (?:health|medicine)|endometri\w*|recurrent (?:pregnancy|miscarriage)\w*|"
    r"miscarriage|ohss|azoospermi\w*|oligozoospermi\w*|sperm|male infertility|women'?s health)", re.I)

KIND_RULES = [
    ("results", r"\b(topline|top-line|results?|data (?:from|show|presented)|primary endpoint|met (?:its|the) (?:primary )?endpoint|efficacy|readout|positive|negative|publish\w* in)\b"),
    ("regulatory", r"\b(approv\w*|marketing authori[sz]ation|chmp|ema\b|fda\b|nda\b|bla\b|maa\b|pdufa|submission|submit\w*|filing|filed|clearance|regulatory|nmpa|label (?:update|expansion))\b"),
    ("launch", r"\b(launch\w*|commercial availability|now available|introduc\w* in|reimburse\w*)\b"),
    ("trial", r"\b(first patient|enrol\w*|enroll\w*|recruit\w*|initiat\w* (?:a |the )?(?:phase|trial|study)|dosed|randomi[sz]ed|phase (?:1|2|3|i{1,3}|iv)\b)"),
    ("partnership", r"\b(partner\w*|collaborat\w*|licen[cs]\w*|acqui\w*|agreement|merger|joint venture|in-licen\w*)\b"),
    ("conference", r"\b(eshre|asrm|congress|conference|symposium|annual meeting|poster|oral presentation|webinar)\b"),
    ("business", r"\b(financial results|quarter|revenue|earnings|fiscal|annual report|financing|funding|raises|ipo)\b"),
]
KIND_RES = [(k, re.compile(p, re.I)) for k, p in KIND_RULES]

FUTURE_CUE = re.compile(r"\b(expect\w*|anticipat\w*|plan(?:s|ned|ning)?|will|on track|schedul\w*|upcoming|due|intend\w*|aim\w* to|target\w*|forthcoming|projected)\b", re.I)
EVENT_WORDS = re.compile(r"\b(data|results?|topline|top-line|readout|read-out|approv\w*|launch\w*|submission|submit|filing|file|pdufa|decision|enrol\w*|enroll\w*|recruit\w*|initiat\w*|start|complet\w*|phase|trial|study|present\w*|meeting|congress|eshre|asrm|interim|analysis)\b", re.I)
_Y = r"((?:20)\d{2})"
PERIOD_RES = [
    (re.compile(r"\b(?:Q|quarter\s*)([1-4])\s*(?:of\s*)?(?:FY\s*)?" + _Y, re.I), "q"),
    (re.compile(r"\b(first|second|third|fourth)\s+quarter\s+(?:of\s+)?" + _Y, re.I), "qw"),
    (re.compile(r"\b(?:H([12])|([12])H)\s*" + _Y, re.I), "h"),
    (re.compile(r"\b(first|second)\s+half\s+(?:of\s+)?" + _Y, re.I), "hw"),
    (re.compile(r"\b(early|mid|late|end of|end|beginning of|start of)[\s-]+" + _Y, re.I), "part"),
    (re.compile(r"\b" + _MON + r"\s+" + _Y, re.I), "month"),
    (re.compile(r"\b(?:in|by|during|within|before|through)\s+" + _Y + r"\b", re.I), "year"),
]
QWORD = {"first": 1, "second": 2, "third": 3, "fourth": 4}

TITLE_JUNK = re.compile(
    r"\b(latest|read more|learn more|press release|news release|media release|press releases|news|ad hoc|"
    r"corporate news|product news|r&d news|investor news|download|pdf)\b\s*[:|\-–]?", re.I)
NEWSY_PATH = re.compile(r"/(news|press|media|release|releases|newsroom|pressemitteilung|actualit|noticias|"
                        r"investor|stories|story|article|announcement)s?[/\-]|/20\d{2}/|\d{4}-\d{2}-\d{2}", re.I)
SKIP_LINK = re.compile(r"^(mailto:|tel:|javascript:|#)", re.I)
SKIP_PATH = re.compile(r"\.(jpg|jpeg|png|gif|svg|mp4|mp3|zip|xlsx?|docx?|pptx?)(\?|$)|/(tag|tags|category|categories|author|search|login|subscribe|contact|privacy|cookie|terms)/", re.I)


# ----------------------------------------------------------------- small helpers

def parse_date(text: str) -> str | None:
    """First date in text -> ISO yyyy-mm-dd (d/m/y is assumed for ambiguous numeric dates)."""
    for m in DATE_RE.finditer(text or ""):
        try:
            g = m.groupdict()
            if g["y1"]:
                y, mo, d = int(g["y1"]), MONTHS[g["m1"][:3].lower()], int(g["d1"])
            elif g["y2"]:
                y, mo, d = int(g["y2"]), MONTHS[g["m2"][:3].lower()], int(g["d2"])
            elif g["y3"]:
                y, mo, d = int(g["y3"]), int(g["m3"]), int(g["d3"])
            else:
                a, b, y = int(g["a4"]), int(g["b4"]), int(g["y4"])
                d, mo = (a, b) if a > 12 or b <= 12 else (b, a)
            return date(y, mo, d).isoformat()
        except (ValueError, KeyError):
            continue
    return None


def _iso_from_meta(value: str | None) -> str | None:
    if not value:
        return None
    m = re.match(r"((?:19|20)\d{2})-(\d{2})-(\d{2})", value.strip())
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    return parse_date(value)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_title(text: str) -> str:
    t = clean(text)
    t = DATE_RE.sub(" ", t)
    t = TITLE_JUNK.sub(" ", t)
    t = re.sub(r"^\W+|[\s|•·–\-:]+$", "", clean(t))
    return clean(t)


def norm_url(url: str) -> str:
    p = urlparse(url)
    return p._replace(fragment="", query=p.query if "id=" in p.query.lower() else "").geturl().rstrip("/")


def item_id(url: str) -> str:
    return hashlib.sha1(norm_url(url).encode()).hexdigest()[:12]


def period_of(match: re.Match, kind: str) -> tuple[str, str] | None:
    """(label, last day of the period) for a time reference such as 'Q2 2027'."""
    try:
        if kind == "q":
            q, y = int(match[1]), int(match[2])
            return f"Q{q} {y}", date(y, q * 3, 28).isoformat()
        if kind == "qw":
            q, y = QWORD[match[1].lower()], int(match[2])
            return f"Q{q} {y}", date(y, q * 3, 28).isoformat()
        if kind == "h":
            h, y = int(match[1] or match[2]), int(match[3])
            return f"H{h} {y}", date(y, 6 if h == 1 else 12, 28).isoformat()
        if kind == "hw":
            h, y = (1 if match[1].lower() == "first" else 2), int(match[2])
            return f"H{h} {y}", date(y, 6 if h == 1 else 12, 28).isoformat()
        if kind == "part":
            word, y = match[1].lower(), int(match[2])
            end = {"early": 4, "beginning of": 3, "start of": 3, "mid": 8}.get(word, 12)
            label = {"end of": "End", "end": "End", "beginning of": "Early", "start of": "Early"}.get(word, word.capitalize())
            return f"{label} {y}", date(y, end, 28).isoformat()
        if kind == "month":
            mo, y = MONTHS[match[1][:3].lower()], int(match[2])
            return f"{date(y, mo, 1):%b %Y}", date(y, mo, 28).isoformat()
        if kind == "year":
            y = int(match[1])
            return str(y), date(y, 12, 31).isoformat()
    except (ValueError, KeyError):
        return None
    return None


def upcoming_from_text(text: str, published: str | None, terms: list[re.Pattern]) -> list[dict]:
    """Forward-looking sentences with a time reference after the article date."""
    out: list[dict] = []
    ref = published or date.today().isoformat()
    for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", text):
        s = clean(sentence)
        if len(s) < 30 or len(s) > 600 or not FUTURE_CUE.search(s) or not EVENT_WORDS.search(s):
            continue
        if re.search(r"forward-looking statements?|safe harbo[u]?r|undue reliance|risks? and uncertaint", s, re.I):
            continue  # legal boilerplate
        best = None
        for rx, kind in PERIOD_RES:
            for m in rx.finditer(s):
                p = period_of(m, kind)
                if p and p[1] > ref and (best is None or p[1] < best[1]):
                    best = p
            if best:
                break
        if not best:
            continue
        if terms and not any(t.search(s) for t in terms) and not re.search(r"\b(the (?:trial|study)|topline|readout|approval|launch)\b", s, re.I):
            continue
        out.append({"when": best[0], "by": best[1], "text": s[:280] + ("…" if len(s) > 280 else "")})
        if len(out) >= 4:
            break
    return out


BOILERPLATE_RE = re.compile(
    r"\b(About (?:the )?[A-Z][\w&.\-]+|Forward[- ]looking statements?|Cautionary (?:note|statement)|"
    r"Media (?:contacts?|enquiries|inquiries)|Investor (?:contacts?|relations contact)|For further information|References\b|Disclaimer\b)")


def main_body(text: str) -> str:
    """The article without its closing boilerplate (company profile, disclaimers, contacts).

    A company's "About us" paragraph lists all its products, so without this cut every press
    release would look like news about each of them."""
    floor = max(300, len(text) // 4)
    for m in BOILERPLATE_RE.finditer(text):
        if m.start() >= floor:
            return text[:m.start()]
    return text


def classify(title: str, text: str) -> list[str]:
    kinds = [k for k, rx in KIND_RES if rx.search(title)]
    if not kinds:
        kinds = [k for k, rx in KIND_RES if len(rx.findall(text[:4000])) >= 2][:2]
    return kinds[:3] or ["news"]


# ----------------------------------------------------------------- what to look for

def _term_regex(term: str) -> re.Pattern | None:
    t = clean(term)
    if len(t) < 4 or len(t) > 40:
        return None
    if re.fullmatch(r"[\d\W]+", t):
        return None
    parts = re.split(r"[\s\-‐]+", t)
    body = r"[\s\-‐]?".join(re.escape(p) for p in parts if p)
    return re.compile(r"(?<![\w-])" + body + r"(?![\w-])", re.I)


GENERIC_WORDS = {"placebo", "control", "standard", "treatment", "drug", "tablet", "injection", "gel", "oral",
                 "vaginal", "hormone", "hormones", "vitamin", "supplement", "antioxidant", "antioxidants", "saline",
                 # brand names that are also ordinary words
                 "sigma", "amen", "alli", "ella", "iron", "zinc", "combi", "eldon", "folate", "birth", "first",
                 "clear", "delta", "friend", "beyond", "effect", "fashion", "artist", "aura", "clara", "etna",
                 "coco", "certify", "endeavor", "advil", "valium", "xanax", "ativan", "lasix", "reglan", "flagyl"}


def build_matchers(trials: list[dict], drugs: list[dict], companies: list[dict]) -> dict:
    """Trial-number, acronym and drug-name patterns from the published dataset."""
    trial_index: dict[str, dict] = {}
    for t in trials:
        key = t.get("group_id") or t["registry_id"]
        ids = {t["registry_id"]} | {r.get("id") for r in t.get("registrations") or [] if r.get("id")}
        for i in ids:
            trial_index[i.upper()] = {"group": key, "registry_id": t["registry_id"]}
    acronyms: dict[str, list[str]] = {}
    for t in trials:
        ident = ((t.get("raw") or {}).get("protocolSection") or {}).get("identificationModule") or {}
        acr = clean(ident.get("acronym") or "")
        if 4 <= len(acr) <= 20 and not acr.isdigit() and acr.lower() not in GENERIC_WORDS:
            acronyms.setdefault(acr, []).append(t["registry_id"])

    drug_terms: dict[str, list[tuple[re.Pattern, str, bool]]] = {}
    own_only: set[str] = set()  # drugs outside the fertility catalogue: only in their own sponsor's news
    for d in drugs:
        if d.get("generic"):
            continue
        names: set[str] = {d["name"]}
        auto = d.get("auto") or {}
        for field in ("alias", "brand_name"):
            v = (auto.get(field) or {}).get("value")
            names.update(v if isinstance(v, list) else ([v] if v else []))
        rf = ((d.get("research") or {}).get("fields") or {})
        for field in ("brand", "brand_name", "research_code", "codes", "inn"):
            v = rf.get(field)
            if isinstance(v, str):
                names.update(x for x in re.split(r"[;,/]", v) if x.strip())
        for seen in d.get("names_seen") or []:
            s = re.sub(r"\(.*?\)|®|™", " ", seen)
            if len(clean(s)) <= 25 and len(clean(s).split()) <= 3:
                names.add(s)
        pats = []
        for n in names:
            n = clean(re.sub(r"®|™|\(.*?\)", " ", str(n)))
            if not n or n.lower() in GENERIC_WORDS:
                continue
            is_code = bool(re.search(r"[A-Za-z]{1,6}[\s\-]?\d{2,}", n))  # research codes like FE 999049, PKB171
            if not is_code and len(n) < 5:
                continue  # 4-letter words (Iron, Ella) match too much ordinary text
            rx = _term_regex(n)
            if rx:
                pats.append((rx, n, is_code))
        if pats:
            drug_terms[d["id"]] = pats
            if d.get("uncatalogued"):
                own_only.add(d["id"])

    by_company: dict[str, dict] = {}
    sponsor_to_company = {}
    for c in companies:
        for s in c.get("sponsor_names") or []:
            sponsor_to_company[s.lower()] = c["company"]
    for t in trials:
        comp = sponsor_to_company.get((t.get("sponsor") or "").lower())
        for c in companies:
            if t["registry_id"] in (c.get("trial_ids") or []):
                comp = c["company"]
        if not comp:
            continue
        info = by_company.setdefault(comp, {"trials": set(), "drugs": {}})
        info["trials"].add(t["registry_id"])
        for did in t.get("drug_ids") or []:
            info["drugs"].setdefault(did, set()).add(t["registry_id"])
    return {"trial_index": trial_index, "acronyms": acronyms, "drug_terms": drug_terms, "by_company": by_company,
            "own_only": own_only}


def match_article(company: str, title: str, text: str, m: dict) -> dict | None:
    full = f"{title}\n{text}"
    found_trials: dict[str, str] = {}
    for rx in (NCT_RE, EU_RE):
        for hit in rx.findall(full):
            key = hit.upper()
            short = key[:14] if rx is EU_RE else key
            ref = m["trial_index"].get(key) or m["trial_index"].get(short)
            if not ref:  # EudraCT number written without the country suffix, CTIS with it
                ref = next((v for k, v in m["trial_index"].items() if k.startswith(short)), None)
            if ref:
                found_trials[ref["registry_id"]] = "trial number"
    company_info = m["by_company"].get(company) or {"trials": set(), "drugs": {}}
    for acr, ids in m["acronyms"].items():
        own = [i for i in ids if i in company_info["trials"]]
        if own and re.search(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", full):  # case-sensitive on purpose
            for i in own:
                found_trials.setdefault(i, f"trial name {acr}")

    fertility = bool(FERTILITY_CONTEXT.search(full))
    found_drugs: dict[str, str] = {}
    for did, pats in m["drug_terms"].items():
        if did in m.get("own_only", ()) and did not in company_info["drugs"]:
            continue
        for rx, name, is_code in pats:
            if rx.search(full) and (fertility or is_code or found_trials):
                found_drugs[did] = name
                break
    if not found_trials and not found_drugs:
        return None
    # The company's own trials of a named drug (not named by number in the article).
    related = {}
    for did in found_drugs:
        for tid in company_info["drugs"].get(did, ()):
            if tid not in found_trials:
                related[tid] = did
    return {"trials": found_trials, "drugs": found_drugs, "related_trials": related, "fertility": fertility}


# ----------------------------------------------------------------- fetching

async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response:
    r = await client.get(url)
    r.raise_for_status()
    return r


def parse_feed(xml_text: str, base: str) -> list[dict]:
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return []
    items = []
    for node in root.iter():
        tag = node.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        get = {c.tag.split("}")[-1]: c for c in node}
        title = clean("".join(get["title"].itertext())) if "title" in get else ""
        link = ""
        if "link" in get:
            link = get["link"].get("href") or clean(get["link"].text or "")
        when = None
        for k in ("pubDate", "published", "updated", "date"):
            if k in get and get[k].text:
                when = _iso_from_meta(get[k].text) or parse_date(get[k].text)
                if when:
                    break
        summary = ""
        for k in ("description", "summary"):
            if k in get and get[k].text:
                summary = clean(BeautifulSoup(get[k].text, "html.parser").get_text(" "))[:400]
        if title and link:
            items.append({"title": clean_title(title) or title, "url": urljoin(base, link), "date": when, "summary": summary})
    return items


def parse_listing(html: str, base: str) -> tuple[list[dict], list[str]]:
    """Articles on a news page (anchor + nearby date) and any feed links it advertises."""
    soup = BeautifulSoup(html, "html.parser")
    feeds = [urljoin(base, l.get("href")) for l in soup.find_all("link", href=True)
             if "rss" in (l.get("type") or "") or "atom" in (l.get("type") or "")]
    if "wp-content" in html and not feeds:
        feeds.append(urljoin(base, "/feed/"))
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "form"]):
        tag.decompose()
    base_host = urlparse(base).netloc
    items, seen = [], set()
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if SKIP_LINK.match(href) or SKIP_PATH.search(href):
            continue
        text = clean(a.get_text(" "))
        if not text:
            text = clean(a.get("title") or a.get("aria-label") or "")
        url = urljoin(base, href)
        if norm_url(url) == norm_url(base) or url in seen:
            continue
        when, el = None, a
        for _ in range(4):
            if el is None:
                break
            if len(el.find_all("a", href=True)) > 3:  # reached the list container: stop before borrowing a neighbour's date
                break
            when = parse_date(el.get_text(" ")) or next(
                (_iso_from_meta(t.get("datetime")) for t in el.find_all("time") if t.get("datetime")), None)
            if when:
                break
            el = el.parent
        title_source = text
        if len(text) < 25 and el is not None and when:  # e.g. a "Read more" link inside a dated card
            heading = el.find(["h2", "h3", "h4", "h5"])
            title_source = clean(heading.get_text(" ")) if heading else text
        title = clean_title(title_source)
        if len(title) < 25 or len(title) > 300:
            continue
        if not when and not NEWSY_PATH.search(urlparse(url).path):
            continue
        if not when and urlparse(url).netloc != base_host:
            continue
        seen.add(url)
        items.append({"title": title, "url": url, "date": when, "summary": ""})
    return items, feeds


def read_article(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    meta = {}
    for m in soup.find_all("meta"):
        k = (m.get("property") or m.get("name") or m.get("itemprop") or "").lower()
        if k and m.get("content"):
            meta.setdefault(k, m["content"])
    published = None
    for k in ("article:published_time", "datepublished", "date", "dc.date", "publish-date", "pubdate", "og:published_time"):
        published = _iso_from_meta(meta.get(k))
        if published:
            break
    if not published:
        for s in soup.find_all("script", type="application/ld+json"):
            mm = re.search(r'"datePublished"\s*:\s*"([^"]+)"', s.string or "")
            if mm:
                published = _iso_from_meta(mm[1])
                break
    if not published:
        t = soup.find("time", datetime=True)
        published = _iso_from_meta(t["datetime"]) if t else None
    title = clean(meta.get("og:title") or (soup.title.string if soup.title and soup.title.string else ""))
    summary = clean(meta.get("og:description") or meta.get("description") or "")[:400]
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "form", "aside", "svg"]):
        tag.decompose()
    node = soup.find("article") or soup.find("main") or soup.body or soup
    text = clean(node.get_text(" "))
    if len(text) < 400 and soup.body:
        text = clean(soup.body.get_text(" "))
    if not published:
        published = parse_date(text[:600])
    return {"title": title, "summary": summary, "date": published, "text": text[:30000]}


# ----------------------------------------------------------------- registry milestones

def registry_upcoming(trials: list[dict], today: str) -> list[dict]:
    """Future registry dates (estimated completion) for trials still running."""
    out, seen = [], set()
    for t in trials:
        if t.get("is_primary") is False:
            continue
        status = (t.get("status") or "").upper()
        if any(x in status for x in ("COMPLETED", "TERMINATED", "WITHDRAWN", "ENDED", "SUSPENDED")):
            continue
        sm = (((t.get("raw") or {}).get("protocolSection") or {}).get("statusModule") or {})
        events = []
        pc = sm.get("primaryCompletionDateStruct") or {}
        if pc.get("date"):
            events.append(("Primary completion (main results)", pc["date"], pc.get("type") or ""))
        cc = sm.get("completionDateStruct") or {}
        if cc.get("date"):
            events.append(("Study completion", cc["date"], cc.get("type") or ""))
        if not events and t.get("completion_date"):
            events.append(("Study completion", t["completion_date"], "ESTIMATED"))
        for label, when, kind in events:
            iso = when if len(when) == 10 else (when + "-28" if len(when) == 7 else None)
            if not iso or iso < today:
                continue
            key = (t.get("group_id") or t["registry_id"], label)
            if key in seen:
                continue
            seen.add(key)
            out.append({"trial_id": t["registry_id"], "group_id": t.get("group_id") or t["registry_id"],
                        "title": t.get("title"), "sponsor": t.get("sponsor"), "sponsor_type": t.get("sponsor_type"), "drug_ids": t.get("drug_ids") or [],
                        "event": label, "date": when, "estimated": kind.upper() != "ACTUAL",
                        "source": f"{t.get('registry')} record"})
    out.sort(key=lambda e: e["date"])
    return out


# ----------------------------------------------------------------- the agent

def _load_previous() -> dict:
    try:
        return json.loads(NEWS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _own_site(company: dict, url: str) -> bool:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    sites = [company.get("website") or ""] + (company.get("press_pages") or []) + (company.get("investor_pages") or [])
    return any(host and host == urlparse(s).netloc.lower().removeprefix("www.") for s in sites if s)


async def _company_run(client, company: dict, matchers: dict, checked: dict, items: dict,
                       deadline: float, sem: asyncio.Semaphore) -> dict:
    name = company["company"]
    pages = [(u, "press") for u in company.get("press_pages") or []] + [(u, "investor") for u in company.get("investor_pages") or []]
    status = {"company": name, "pages": [], "listed": 0, "read": 0, "matched": 0, "status": "ok", "note": company.get("note")}
    if not pages:
        status["status"] = "no news page"
        return status
    candidates: dict[str, dict] = {}
    for url, kind in pages:
        page = {"url": url, "kind": kind, "method": None, "found": 0, "error": None}
        try:
            async with sem:
                r = await _get(client, url)
            ctype = r.headers.get("content-type", "")
            if "xml" in ctype or r.text.lstrip().startswith("<?xml"):
                listed, feeds, page["method"] = parse_feed(r.text, url), [], "feed"
            else:
                listed, feeds = parse_listing(r.text, str(r.url))
                page["method"] = "page"
                if len(listed) < 3:
                    for f in feeds[:2]:
                        try:
                            async with sem:
                                fr = await _get(client, f)
                            got = parse_feed(fr.text, f)
                            if got:
                                listed, page["method"] = got, "feed"
                                break
                        except Exception:
                            continue
            page["found"] = len(listed)
            if not listed:
                page["error"] = "No articles found on this page (it may be built by JavaScript)"
            for it in listed:
                if it.get("date") and it["date"][:4] < str(OLDEST_YEAR):
                    continue
                candidates.setdefault(norm_url(it["url"]), {**it, "page_kind": kind})
        except httpx.HTTPStatusError as exc:
            page["error"] = f"HTTP {exc.response.status_code}"
        except Exception as exc:
            page["error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
        status["pages"].append(page)
    status["listed"] = len(candidates)
    if not candidates and all(p["error"] for p in status["pages"]):
        status["status"] = "failed"
    elif not candidates:
        status["status"] = "no articles"
    new = [c for k, c in candidates.items() if k not in checked]
    new.sort(key=lambda c: c.get("date") or "0000", reverse=True)

    async def read_one(c: dict) -> None:
        if time.monotonic() > deadline:
            return
        key = norm_url(c["url"])
        try:
            if re.search(r"\.pdf(\?|$)", c["url"], re.I):
                art = {"title": c["title"], "summary": c.get("summary", ""), "date": c.get("date"), "text": c.get("summary", "")}
            else:
                async with sem:
                    r = await _get(client, c["url"])
                art = read_article(r.text, str(r.url))
        except Exception as exc:
            checked[key] = {"d": date.today().isoformat(), "e": type(exc).__name__}
            return
        status["read"] += 1
        title = c["title"] if len(c["title"]) >= 25 else (art["title"] or c["title"])
        when = c.get("date") or art.get("date")
        body = main_body(art["text"])
        hit = match_article(name, title, body, matchers)
        checked[key] = {"d": date.today().isoformat(), "m": bool(hit)}
        if not hit:
            return
        terms = [_term_regex(n) for n in list(hit["drugs"].values()) + list(hit["trials"])]
        existing = items.get(item_id(c["url"]))
        if existing and existing["company"] != name and not _own_site(company, c["url"]):
            return  # the same article listed on two companies' pages stays with its publisher
        items[item_id(c["url"])] = {
            "id": item_id(c["url"]), "company": name, "title": title, "url": c["url"], "date": when,
            "source": c.get("page_kind", "press"), "summary": art.get("summary") or c.get("summary") or "",
            "kinds": classify(title, body),
            "trial_ids": sorted(hit["trials"]), "trial_how": hit["trials"],
            "related_trial_ids": sorted(hit["related_trials"]),
            "drug_ids": sorted(hit["drugs"]), "drug_terms": hit["drugs"],
            "upcoming": upcoming_from_text(body, when, [t for t in terms if t]),
            "found_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        status["matched"] += 1

    await asyncio.gather(*(read_one(c) for c in new[:MAX_NEW_ARTICLES_PER_COMPANY]))
    status["unread"] = max(0, len(new) - MAX_NEW_ARTICLES_PER_COMPANY)
    return status


async def run_news_agent(trials: list[dict], drugs: list[dict], fetch: bool = True, transport=None) -> dict:
    sources = json.loads(SOURCES_FILE.read_text(encoding="utf-8"))
    companies = sources["companies"]
    previous = _load_previous()
    checked: dict = dict(previous.get("checked") or {})
    items: dict = {i["id"]: i for i in previous.get("items") or []}
    matchers = build_matchers(trials, drugs, companies)
    started = datetime.now(timezone.utc)
    statuses: list[dict] = []
    if fetch:
        deadline = time.monotonic() + TIME_BUDGET_S
        sem = asyncio.Semaphore(6)
        headers = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                   "Accept-Language": "en-GB,en;q=0.9"}
        async with httpx.AsyncClient(headers=headers, timeout=TIMEOUT, follow_redirects=True, transport=transport) as client:
            statuses = await asyncio.gather(*(_company_run(client, c, matchers, checked, items, deadline, sem)
                                              for c in companies))
    else:
        statuses = previous.get("companies") or []
    # Re-check every kept article against today's dataset (a trial or drug may have left it).
    valid_trials = {t["registry_id"] for t in trials}
    valid_drugs = {d["id"] for d in drugs}
    today = date.today().isoformat()
    kept = []
    for it in items.values():
        it["trial_ids"] = [t for t in it.get("trial_ids", []) if t in valid_trials]
        it["related_trial_ids"] = [t for t in it.get("related_trial_ids", []) if t in valid_trials]
        it["drug_ids"] = [d for d in it.get("drug_ids", []) if d in valid_drugs]
        if it["trial_ids"] or it["drug_ids"]:
            for u in it.get("upcoming", []):
                u["past"] = u["by"] < today
            kept.append(it)
    kept.sort(key=lambda i: i.get("date") or "0000", reverse=True)
    if len(checked) > MAX_CHECKED:
        checked = dict(sorted(checked.items(), key=lambda kv: kv[1].get("d", ""))[-MAX_CHECKED:])
    finished = datetime.now(timezone.utc)
    run = {"started_at": started.isoformat(), "completed_at": finished.isoformat(),
           "duration_s": round((finished - started).total_seconds(), 1), "fetched": fetch,
           "companies": len(companies), "with_pages": sum(1 for c in companies if c.get("press_pages") or c.get("investor_pages")),
           "ok": sum(1 for s in statuses if s.get("status") == "ok"),
           "failed": sum(1 for s in statuses if s.get("status") == "failed"),
           "listed": sum(s.get("listed", 0) for s in statuses), "read": sum(s.get("read", 0) for s in statuses),
           "new_matches": sum(s.get("matched", 0) for s in statuses) if fetch else 0,
           "items": len(kept)}
    payload = {
        "generated_at": finished.isoformat(timespec="seconds"),
        "run": run, "runs": ([run] + (previous.get("runs") or []))[:60] if fetch else (previous.get("runs") or [run]),
        "companies": sorted(statuses, key=lambda s: s["company"].lower()),
        "items": kept,
        "registry_upcoming": registry_upcoming(trials, today),
        "checked": checked,
    }
    NEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    NEWS_FILE.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"News agent: {run['ok']}/{run['with_pages']} companies read, {run['listed']} articles listed, "
          f"{run['read']} read, {run['new_matches']} new matches, {run['items']} articles kept.")
    return payload


def main() -> None:
    import sys
    trials = json.loads((PUBLIC_DATA / "trials.json").read_text(encoding="utf-8"))
    drugs = json.loads((PUBLIC_DATA / "drugs.json").read_text(encoding="utf-8"))
    asyncio.run(run_news_agent(trials, drugs, fetch="--no-fetch" not in sys.argv))


if __name__ == "__main__":
    main()
