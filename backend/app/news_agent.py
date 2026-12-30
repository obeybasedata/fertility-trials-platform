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
import os
import hashlib
import json
import re
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

BACKEND = Path(__file__).resolve().parents[1]
SOURCES_FILE = BACKEND / "data" / "company_sources.json"
PUBLIC_DATA = BACKEND.parent / "frontend" / "public" / "data"
NEWS_FILE = PUBLIC_DATA / "news.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36 FertilityTrialsNewsAgent/1.0")
RULES_VERSION = 8  # 8: every article is also read for company-reported programmes (programmes.py); a drug-only match needs fertility wording near the drug; 7: 7: companies' own uncatalogued trial drugs and trial names from titles; GlobeNewswire headline when its page is refused; PDF releases read; 6: only product news (no awards, appointments, financials: SCOPE RULE), summary fixes; 5: companies' own press releases keep their full text; 4: articles get a short summary (news_summary.py); raise when matching rules change: saved articles are then read again under the new rules
TIMEOUT = httpx.Timeout(25.0, connect=15.0)
MAX_NEW_ARTICLES_PER_COMPANY = 30   # articles read per company per night (first run reads the newest)
OLDEST_YEAR = 2015                   # stage-1 scope
MAX_CHECKED = 8000                   # remembered article URLs
TIME_BUDGET_S = 15 * 60              # the whole agent stops reading new articles after this
DECK_TIME_BUDGET_S = 8 * 60          # then investor decks (deck_reader.py) get this long

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
DATE_RE = re.compile(
    r"\b(?:(?P<d1>\d{1,2})(?:st|nd|rd|th)?[\s.\-/]+(?P<m1>" + _MON + r")[\s.\-/,]+(?P<y1>(?:19|20)\d{2})"
    r"|(?P<m2>" + _MON + r")\s+(?P<d2>\d{1,2})(?:st|nd|rd|th)?,?\s+(?P<y2>(?:19|20)\d{2})"
    r"|(?P<y3>(?:19|20)\d{2})[\-/.](?P<m3>\d{1,2})[\-/.](?P<d3>\d{1,2})"
    r"|(?P<a4>\d{1,2})[/.](?P<b4>\d{1,2})[/.](?P<y4>(?:19|20)\d{2})"
    r"|(?P<y5>(?:19|20)\d{2})\s*年\s*(?P<m5>\d{1,2})\s*月\s*(?P<d5>\d{1,2})\s*日?)(?!\d)", re.I)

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
# Awards, rankings, appointments and similar company news. When the headline is one of these (and names no
# result, approval, launch, trial step or deal), the article is about the company, not a trial: trials it
# mentions in passing are kept as "related", not filed under the trial.
CORPORATE_TITLE = re.compile(r"\b(names?|named|awards?|awarded|recogni[sz]\w*|honou?r\w*|ranked|ranking|wins?|winner|finalist|"
                             r"fierce 15|top \d+|list of|appoint\w*|joins?|board of directors|chief \w+ officer|ceo|cfo|cmo|"
                             r"anniversary|new (?:headquarters|office|website)|rebrand\w*)\b", re.I)

# ---------------------------------------------------------------------------------------------------
# Impact score: how much an article matters to someone watching these fertility drugs and trials.
# high   = results or a regulatory step for a tracked trial or drug, or news about a Phase 3/4 trial we track
# medium = trial progress, launch, partnership or conference news linked to a tracked trial or drug;
#          results/regulatory news that names no tracked drug
# low    = company or business news only loosely linked
# The reason is shown beside the score, so a reader can check it.
# ---------------------------------------------------------------------------------------------------
def _top_phase(trial: dict) -> int:
    nums = [int(m) for p in trial.get("phase") or [] for m in re.findall(r"(\d)", str(p))]
    return max(nums) if nums else 0


def score_news(item: dict, trials_by_id: dict[str, dict]) -> dict:
    kinds = set(item.get("kinds") or [])
    trial_ids = [t for t in item.get("trial_ids") or [] if t in trials_by_id]
    drugs = item.get("drug_ids") or []
    phase = max((_top_phase(trials_by_id[t]) for t in trial_ids), default=0)
    late = phase >= 3
    names = ", ".join(trial_ids[:2]) + ("…" if len(trial_ids) > 2 else "")
    drug_txt = ", ".join(d.replace("-", " ") for d in drugs[:2])
    if kinds & {"results", "regulatory"} and (trial_ids or drugs):
        what = "Results" if "results" in kinds else "Regulatory"
        about = f"trial {names}" + (f" (Phase {phase})" if phase else "") if trial_ids else drug_txt
        return {"impact": "high", "impact_reason": f"{what} news about {about}"}
    if trial_ids and late:
        return {"impact": "high", "impact_reason": f"Names Phase {phase} trial {names}"}
    if "business" in kinds and (trial_ids or drugs):
        return {"impact": "medium", "impact_reason": f"Funding or investor news about {('trial ' + names) if trial_ids else drug_txt}"}
    if kinds & {"trial", "launch", "partnership", "conference"} and (trial_ids or drugs):
        k = next(k for k in ("launch", "partnership", "trial", "conference") if k in kinds)
        label = {"launch": "Launch", "partnership": "Deal or partnership", "trial": "Trial progress", "conference": "Conference data"}[k]
        return {"impact": "medium", "impact_reason": f"{label} involving {('trial ' + names) if trial_ids else drug_txt}"}
    if trial_ids:
        return {"impact": "medium", "impact_reason": f"Names tracked trial {names}"}
    if kinds & {"results", "regulatory"}:
        return {"impact": "medium", "impact_reason": "Results or regulatory news; no tracked drug named"}
    return {"impact": "low", "impact_reason": "Company news" + (f" mentioning {drug_txt}" if drugs else "")}


from app.news_summary import clean_brief, summarize_article  # noqa: E402
from app import deck_reader  # noqa: E402
from app import status_rules  # noqa: E402
from app import translate  # noqa: E402
from app import programmes  # noqa: E402

# Releases in Chinese, Japanese, … are translated to English before they are matched (the registry
# agents' offline models). Set for the length of a run; None means foreign-language releases wait.
NEWS_TRANSLATOR: "translate.Translator | None" = None


def _to_english(title: str, body: str, paragraphs: list) -> tuple[str, str, list, bool]:
    """English title, body and paragraphs; the last value is False when a model was not available."""
    tr = NEWS_TRANSLATOR
    if tr is None:
        return title, body, paragraphs, False
    ok_all = True

    def en(text: str) -> str:
        nonlocal ok_all
        if not text or not translate.needs_translation(text):
            return text
        out, ok = tr.to_english(text)
        ok_all = ok_all and ok
        return out
    new_title = en(title)
    if paragraphs:
        new_paras = [{**p, "t": en(p.get("t", ""))} if isinstance(p, dict) else en(p) for p in paragraphs[:60]]
        texts = [p.get("t", "") if isinstance(p, dict) else p for p in new_paras]
        new_body = "\n".join(texts) if body else body
    else:
        new_paras, new_body = paragraphs, "\n".join(en(x) for x in (body or "").split("\n"))
    return new_title, new_body, new_paras, ok_all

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
            elif g["y5"]:
                y, mo, d = int(g["y5"]), int(g["m5"]), int(g["d5"])
            elif g["y3"]:
                y, mo, d = int(g["y3"]), int(g["m3"]), int(g["d3"])
            else:
                a, b, y = int(g["a4"]), int(g["b4"]), int(g["y4"])
                d, mo = (a, b) if a > 12 or b <= 12 else (b, a)
            return date(y, mo, d).isoformat()
        except (ValueError, KeyError):
            continue
    for rx, order in ((CJK_DATE, "ymd"), (SPACED_DATE, "dmy")):
        for m in rx.finditer(text or ""):
            try:
                y, mo, d = (int(m[1]), int(m[2]), int(m[3])) if order == "ymd" else (int(m[3]), int(m[2]), int(m[1]))
                return date(y, mo, d).isoformat()
            except ValueError:
                continue
    return None


CJK_DATE = re.compile(r"((?:19|20)\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
SPACED_DATE = re.compile(r"(?<![\d.,])(\d{1,2})\s+(\d{1,2})\s+(20\d{2})(?![\d.,])")  # "18 12 2026" (day month year)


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
    t = re.sub(r"^[\s,]*\d{1,2}:\d{2}\s*(ET|GMT|UTC|CET|CEST|IST)?\b", " ", t)
    t = TITLE_JUNK.sub(" ", t)
    t = re.sub(r"^\W+|[\s|•·–\-:]+$", "", clean(t))
    return clean(t)


def norm_url(url: str) -> str:
    p = urlparse(url)
    query = "&".join(q for q in p.query.split("&") if q and not re.match(r"(utm_|fbclid|gclid|lang=)", q, re.I))
    return p._replace(fragment="", query=query, scheme="https", netloc=p.netloc.lower().removeprefix("www.")).geturl().rstrip("/")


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


# ---------------------------------------------------------------------------------------------------
# SCOPE RULE (client, 16 Dec 2026): capture only product news, i.e. press releases about a drug,
# product or trial. An article is kept when its headline names a tracked drug or trial, or reports a
# product / trial event (results, approval or filing, launch, trial step, conference data, a licensing or
# commercialisation deal). Funding, investor events and financial results are captured when they are
# about a tracked drug or trial (named in the headline, near the top, or more than once), not otherwise.
# NOT captured, even when a drug or trial is mentioned in the text: awards and rankings, CEO / board /
# management changes, blog posts and patient education, interviews and opinion pieces, trade-show visits,
# company takeovers.
# ---------------------------------------------------------------------------------------------------
NOT_PRODUCT_TITLE = re.compile(
    r"\b(financial results|(?:quarter|half[- ]year|full[- ]year|annual)(?:ly)? (?:results|report)|results for the (?:quarter|year|period)|"
    r"earnings|interim report|annual report|general meeting|agm\b|shareholders?|dividend|share (?:buyback|repurchase)|"
    r"financing|funding|funded|series [a-e]\b|raises|raised|private placement|ipo\b|capital increase|grants?\b|investment\b|secures?\b|"
    r"investor (?:conference|day|update|presentation)|corporate presentation|r&d day|webcast|fireside chat|conference call|"
    r"to (?:present|participate) at (?:the )?[\w&.'’ -]{0,60}(?:investor|healthcare|securities|capital|bank|equity))", re.I)


PRODUCT_DEAL = re.compile(r"\b(licen[cs]\w*|commerciali[sz]\w*|distribut\w*|co-?develop\w*|rights|supply|marketing|collaborat\w*|partnership for|to develop)\b", re.I)


def _about_product(text: str, drug_names: list[str], trial_how: dict[str, str]) -> bool:
    """Is the article really about a tracked drug or trial (not just a mention in passing)?
    Yes when a trial is named by number or name, or a drug is named near the top or more than once."""
    if any(how == "trial number" or how.startswith("trial name ") for how in trial_how.values()):
        return True
    lead = (text or "")[:1500]
    for n in drug_names:
        if not n or len(n) < 3:
            continue
        rx = re.compile(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", re.I)
        if rx.search(lead) or len(rx.findall(text or "")) >= 2:
            return True
    return False


def is_product_news(title: str, kinds: list[str], drug_names: list[str], trial_how: dict[str, str], text: str = "") -> bool:
    """The scope rule above: True for news about a drug, product or trial."""
    t = title or ""
    if any(re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", t, re.I) for n in drug_names if n and len(n) >= 3):
        return True  # the headline names a tracked drug or product
    if any(tid.upper()[:14] in t.upper() or (how.startswith("trial name ") and how[11:] in t) for tid, how in trial_how.items()):
        return True  # the headline names a tracked trial
    money_or_investor = "business" in kinds or bool(NOT_PRODUCT_TITLE.search(t))
    if trial_how and re.search(r"\b(trials?|stud(?:y|ies))\b", t, re.I) and not money_or_investor:
        return True  # "… Initial Pregnancies in GRACE Study": about a trial the article is linked to
    if money_or_investor:
        # Funding (also grants), investor events, financial results: kept when they are about a tracked drug
        # or trial ("proceeds will advance RPN-002 into Phase 3"), left out when they are only company business.
        return _about_product(text, drug_names, trial_how)
    if kinds == ["corporate"]:
        return False  # awards, rankings, appointments: out of scope unless the headline names the drug or trial
    # Otherwise the headline must report a product or trial event. Blog posts, patient education,
    # interviews, opinion pieces, trade-show visits and company takeovers are left out.
    if set(kinds) & {"results", "regulatory", "launch", "trial", "conference"}:
        return True
    if "partnership" in kinds:  # a deal about a product, not buying a company
        return bool(PRODUCT_DEAL.search(t))
    return False


def classify(title: str, text: str) -> list[str]:
    kinds = [k for k, rx in KIND_RES if rx.search(title)]
    if not kinds and CORPORATE_TITLE.search(title):
        return ["corporate"]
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
        if not acr:  # no acronym field, but a title such as "PRECISION-E2: Teverelix in Women With Endometriosis"
            m_t = re.match(r"^\s*([A-Z][A-Z0-9]*(?:[-‐][A-Z0-9]+)+|[A-Z]{2,}[0-9]*)\s*:\s", t.get("title") or ident.get("briefTitle") or "")
            acr = m_t.group(1) if m_t else ""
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
    # The company's own trial drugs that are not in the drug catalogue (a research code such as FB-301 or a
    # new name such as Teverelix, studied in one trial): matched only in that company's news, as news about
    # the trial that studies it.
    known = [rx for pats in drug_terms.values() for rx, _, _ in pats]
    for t in trials:
        comp = next((c["company"] for c in companies if t["registry_id"] in (c.get("trial_ids") or [])), None) \
            or sponsor_to_company.get((t.get("sponsor") or "").lower())
        if not comp:
            continue
        info = by_company.setdefault(comp, {"trials": set(), "drugs": {}})
        terms = info.setdefault("trial_drugs", {})
        for iv in t.get("interventions") or []:
            names = [iv.get("name"), *(iv.get("other_names") or [])] if isinstance(iv, dict) else [iv]
            for n in names:
                for term in own_drug_terms(str(n or "")):
                    if not any(rx.search(term) for rx in known):
                        terms.setdefault(term, set()).add(t["registry_id"])
    # For company-reported programmes (programmes.py): each trial's drugs, and the code/name it gives them.
    trial_drugs = {t["registry_id"]: list(t.get("drug_ids") or []) for t in trials}
    trial_programme: dict[str, list[str]] = {}
    for t in trials:
        names = [str(iv.get("name") or "") for iv in (t.get("interventions") or []) if isinstance(iv, dict)]
        names += [str(n) for iv in (t.get("interventions") or []) if isinstance(iv, dict) for n in (iv.get("other_names") or iv.get("otherNames") or [])]
        coded = [n for n in names if re.search(r"[A-Za-z]-?[A-Za-z]*\d|[A-Z]{1,4}-[a-z]?[A-Z]", n) and len(n) <= 20 and "placebo" not in n.lower()]
        trial_programme[t["registry_id"]] = coded[:1] or [n for n in names if n and "placebo" not in n.lower()][:1]
    return {"trial_index": trial_index, "acronyms": acronyms, "drug_terms": drug_terms, "by_company": by_company,
            "own_only": own_only, "trial_drugs": trial_drugs, "trial_programme": trial_programme,
            "drug_names": {d["id"]: d["name"] for d in drugs}}


NOT_A_DRUG = re.compile(r"placebo|sham|control|saline|buffer|vehicle|not established|no inn|not assigned|test[- ]reference|"
                        r"reference drug|cleanse|standard|usual care|no treatment|procedure|protocol|\bivm\b|culture|medium|"
                        r"^(?:the )?products?$|antagonist|agonist|intrauterine|biosimilar|generic|"
                        # hormones and supplements the catalogue already knows under their own names
                        r"fsh|\blh\b|hcg|progester|dydrogester|estradiol|oestradiol|cysteine|inositol|hexol|coenzyme", re.I)
DOSE_WORDS = re.compile(r"\b(dp|er|xr|sr|tablets?|capsules?|oral|liquid|solution|injection|injectable|gel|cream|vaginal|"
                        r"intravaginal|suppositor\w*|pessar\w*|ring|patch|spray|mg|µg|mcg|iu|ml|\d+(?:\.\d+)?\s*(?:mg|%))\b", re.I)


def own_drug_terms(name: str) -> list[str]:
    """Terms for an uncatalogued trial drug: "Teverelix DP" → Teverelix; "Epelsiban (GSK557296)" → Epelsiban, GSK557296."""
    if not name or NOT_A_DRUG.search(name):
        return []
    parts = [re.sub(r"\(.*?\)|\[.*?\]|®|™", " ", name)] + re.findall(r"\(([^)]*)\)", name)
    out = []
    for part in parts:
        part = clean(DOSE_WORDS.sub(" ", part)).strip(" +-,;")
        if not part or NOT_A_DRUG.search(part) or part.lower() in {"drug", "investigational", "study drug", "medication"}:
            continue
        is_code = bool(re.fullmatch(r"[A-Za-z]{1,6}[\s-]?[A-Za-z]{0,3}-?\d{2,}[A-Za-z]?", part))
        words = part.split()
        if is_code or (len(words) == 1 and len(part) >= 6 and part.lower() not in GENERIC_WORDS):
            out.append(part)
    return out


CLASS_WORDS = {"estrogen", "estrogens", "oestrogen", "stem cell", "stem cells", "growth hormone", "vitamin d",
               "gonadotropin", "gonadotropins", "gonadotrophins", "hormone therapy", "antioxidant", "antioxidants",
               "corticosteroids", "steroids", "heparin", "insulin", "omega-3", "probiotics", "probiotic"}


def match_article(company: str, title: str, text: str, m: dict, loose_title: bool = False) -> dict | None:
    """loose_title: the headline was rebuilt from a URL (lower case, hyphens lost), so a distinctive trial name
    such as PRECISION-E2 is also recognised as "precision e2"."""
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
        hit_acr = own and re.search(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", full)  # case-sensitive on purpose
        if own and not hit_acr and loose_title and re.search(r"[-\d]", acr):
            loose = r"[-\s]?".join(re.escape(p) for p in re.split(r"[-‐]", acr))
            hit_acr = re.search(r"(?<![\w-])" + loose + r"(?![\w-])", title, re.I)
        if hit_acr:
            for i in own:
                found_trials.setdefault(i, f"trial name {acr}")

    fertility = bool(FERTILITY_CONTEXT.search(full))
    lead = text[:1200]
    found_drugs: dict[str, str] = {}
    for did, pats in m["drug_terms"].items():
        if did in m.get("own_only", ()) and did not in company_info["drugs"]:
            continue
        for rx, name, is_code in pats:
            hits = len(rx.findall(full))
            if not hits or not (fertility or is_code or found_trials):
                continue
            in_title = bool(rx.search(title))
            if name.lower() in CLASS_WORDS:
                strong = in_title  # "estrogen", "stem cells": only when the headline is about it
            else:
                # a drug named in passing (a list of partnered assets, an interview aside) is not news about it
                strong = is_code or in_title or bool(rx.search(lead)) or hits >= 2
            if strong:
                found_drugs[did] = name
                break
    # The company's own uncatalogued trial drugs (Teverelix, FB-301 …): news about the trial that studies it.
    for term, tids in (company_info.get("trial_drugs") or {}).items():
        rx = _term_regex(term)
        if not rx:
            continue
        hits = len(rx.findall(full))
        is_code = bool(re.search(r"\d", term))
        if hits and (fertility or is_code) and (rx.search(title) or rx.search(lead) or hits >= 2):
            for tid in tids:
                found_trials.setdefault(tid, f"trial drug {term}")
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
    """GET with one retry (and a longer wait) when a slow or distant server does not answer in time."""
    try:
        r = await client.get(url)
    except (httpx.TimeoutException, httpx.ConnectError, httpx.RemoteProtocolError):
        await asyncio.sleep(2)
        try:
            r = await client.get(url, timeout=httpx.Timeout(60.0, connect=30.0))
        except httpx.ConnectError:
            # some servers answer only on the other host name (with or without "www.")
            p = urlparse(url)
            other = p.netloc[4:] if p.netloc.startswith("www.") else "www." + p.netloc
            r = await client.get(p._replace(netloc=other).geturl(), timeout=httpx.Timeout(60.0, connect=30.0))
    r.raise_for_status()
    return r


def describe_error(exc: Exception) -> tuple[str, str]:
    """(status, plain-words reason) for a page that could not be read."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code in (401, 403, 429):
            return "blocked", f"The site refuses automated readers (HTTP {code})"
        if code == 404:
            return "failed", "Page not found (HTTP 404): the link in the sheet may be out of date"
        return "failed", f"The site answered with an error (HTTP {code})"
    if isinstance(exc, httpx.TimeoutException):
        return "unreachable", "The site did not answer in time (tried twice)"
    if isinstance(exc, httpx.ConnectError):
        return "unreachable", "The site could not be reached (tried twice)"
    return "failed", f"{type(exc).__name__}: {str(exc)[:120]}"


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


LIST_LINK_TEXT = re.compile(r"^(press releases?|news releases?|newsroom|news room|company news|corporate news|"
                            r"latest news|all news|news|media releases?|announcements?)$", re.I)


def _title_in(node) -> str:
    """The headline inside a card: a heading, bold line, or the first longer line of text."""
    for tag in node.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "strong", "b"]):
        t = clean(tag.get_text(" "))
        if 20 <= len(t) <= 300:
            return t
    for line in node.get_text("\n").split("\n"):
        t = clean(line)
        if 25 <= len(t) <= 300 and not DATE_RE.fullmatch(t):
            return t
    return ""


def parse_listing(html: str, base: str) -> tuple[list[dict], list[str], list[str]]:
    """Articles on a news page (anchor + nearby date), the feeds it advertises and links that look
    like the real news list (for pages such as an investor overview that only link to it)."""
    soup = BeautifulSoup(html, "html.parser")
    feeds = [urljoin(base, l.get("href")) for l in soup.find_all("link", href=True)
             if ("rss" in (l.get("type") or "") or "atom" in (l.get("type") or "")) and "comments" not in l.get("href", "")]
    if "wp-content" in html and not feeds:
        feeds.append(urljoin(base, "/feed/"))
    base_host = urlparse(base).netloc.lower().removeprefix("www.")
    list_links = []
    for a in soup.find_all("a", href=True):
        if LIST_LINK_TEXT.match(clean(a.get_text(" "))):
            u = urljoin(base, a["href"].strip())
            if urlparse(u).netloc.lower().removeprefix("www.") == base_host and norm_url(u) != norm_url(base) \
                    and not SKIP_LINK.match(a["href"].strip()):
                list_links.append(u)
    frames = [urljoin(base, f["src"]) for f in soup.find_all(["frame", "iframe"], src=True)
              if urlparse(urljoin(base, f["src"])).netloc.lower().removeprefix("www.") == base_host]
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "form"]):
        tag.decompose()
    # Lists whose items are clickable boxes, not links: <div onclick="location.href='view.php?id=2444'"> (Luye)
    for tag in soup.find_all(attrs={"onclick": ONCLICK_URL}):
        if tag.name != "a" and not tag.find("a", href=True):
            m = ONCLICK_URL.search(tag["onclick"])
            tag.name, tag["href"] = "a", m.group(1)
    items, seen = [], set()
    undated: dict[str, list[dict]] = {}  # undated links on the site, by address pattern (see below)
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if SKIP_LINK.match(href) or SKIP_PATH.search(href):
            continue
        text = clean(a.get_text(" "))
        if not text:
            text = clean(a.get("title") or a.get("aria-label") or "")
        dm = DAY_THEN_MONTH.match(text)  # "15 2026-11 Luye Pharma Announces …": the date first, then the headline
        if dm:
            text = text[dm.end():].strip()
        url = urljoin(base, href)
        if norm_url(url) == norm_url(base) or norm_url(url) in seen:
            continue
        when, el = None, a
        for _ in range(4):
            if el is None:
                break
            if el is not a and len(el.find_all("a", href=True)) > 3:  # reached the list container: stop before borrowing a neighbour's date
                break
            when = (f"{dm.group(2)}-{dm.group(3)}-{int(dm.group(1)):02d}" if dm and el is a else None) or parse_date(el.get_text(" ")) or next(
                (_iso_from_meta(t.get("datetime")) for t in el.find_all("time") if t.get("datetime")), None)
            if when:
                break
            el = el.parent
        title_source = text
        if len(text) > 300:  # the whole card is the link: headline + teaser
            title_source = _title_in(a) or text[:200]
        elif len(text) < 25:  # e.g. a "Read more" link inside a card
            card = el if (el is not None and when) else a.parent
            if card is not None and len(card.find_all("a", href=True)) <= 3:
                title_source = _title_in(card) or text
        title = clean_title(title_source)
        if len(title) < 25 or len(title) > 300:
            continue
        host = urlparse(url).netloc.lower().removeprefix("www.")
        if not when and not NEWSY_PATH.search(urlparse(url).path):
            if host == base_host:
                undated.setdefault(_url_pattern(url), []).append({"title": title, "url": url, "date": None, "summary": ""})
            continue
        if not when and host != base_host:
            continue
        seen.add(norm_url(url))
        items.append({"title": title, "url": url, "date": when, "summary": ""})
    # Undated lists whose addresses say nothing about news (EIPICO: NWSDetails.aspx?id=267, 266, …):
    # three or more headlines whose links differ only by a number are the page's article list.
    if len(items) < 3:
        for group in undated.values():
            fresh = [g for g in group if norm_url(g["url"]) not in seen]
            if len({norm_url(g["url"]) for g in fresh}) >= 3:
                for g in fresh:
                    if norm_url(g["url"]) not in seen:
                        seen.add(norm_url(g["url"]))
                        items.append(g)
    return items, feeds, list_links[:2] + frames[:3]


def _url_pattern(url: str) -> str:
    """The address with its numbers blanked: links to articles of one list share it."""
    u = urlparse(url)
    return re.sub(r"\d+", "#", u.path.lower()) + "?" + re.sub(r"\d+", "#", u.query.lower())


ONCLICK_URL = re.compile(r"""(?:location(?:\.href)?|window\.open)\s*(?:=|\()\s*['"]([^'"]+)['"]""")
DAY_THEN_MONTH = re.compile(r"^(\d{1,2})\s+(20\d{2})-(\d{2})\s+")


EMBEDDED_URL = re.compile(r"""(?:https?://[\w.\-]+)?/[\w\-/.%]+""")
ASSET = re.compile(r"\.(js|css|png|jpe?g|svg|woff2?|ico|gif|webp|mp4|json|xml|txt)(\?|$)", re.I)


def _article_like(path: str) -> bool:
    last = path.rstrip("/").rsplit("/", 1)[-1]
    last = re.sub(r"\.(html?|aspx?|php)$", "", last)
    return bool(re.search(r"\d{2,}", last)) or (last.count("-") >= 3 and len(last) >= 20)


def _id_key(url: str) -> tuple:
    nums = re.findall(r"\d+", urlparse(url).path)
    return (int(nums[-1]) if nums else -1, url)


def embedded_articles(html: str, base: str) -> list[dict]:
    """Article URLs written into the page's code (pages that draw their list with JavaScript)."""
    prefix = re.sub(r"/[^/]*\.(html?|aspx?|php)$", "", urlparse(base).path).rstrip("/")
    if len(prefix) < 3:
        return []
    base_host = urlparse(base).netloc.lower().removeprefix("www.")
    found = {}
    for raw in EMBEDDED_URL.findall(html.replace("\\/", "/")):
        if ASSET.search(raw):
            continue
        u = urljoin(base, raw)
        p = urlparse(u)
        if p.netloc.lower().removeprefix("www.") != base_host or not p.path.startswith(prefix + "/"):
            continue
        if len(p.path) - len(prefix) < 12 or not _article_like(p.path):
            continue
        found.setdefault(norm_url(u), u)
    return [{"title": "", "url": u, "date": None, "summary": ""} for u in found.values()]


def parse_sitemap(xml_text: str) -> tuple[list[tuple[str, str | None]], list[str]]:
    """(page url, lastmod) pairs and child sitemaps."""
    try:
        root = ET.fromstring(xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text)
    except ET.ParseError:
        return [], []
    pages, children = [], []
    for node in root:
        tag = node.tag.split("}")[-1]
        loc = next((clean(c.text or "") for c in node if c.tag.split("}")[-1] == "loc"), "")
        mod = next((_iso_from_meta(c.text) for c in node if c.tag.split("}")[-1] == "lastmod" and c.text), None)
        if not loc:
            continue
        (children if tag == "sitemap" else pages).append((loc, mod) if tag != "sitemap" else loc)
    return pages, children


def pick_from_sitemap(pages: list[tuple[str, str | None]], listing: str) -> list[dict]:
    prefix = re.sub(r"/[^/]*\.(html?|aspx?|php)$", "", urlparse(listing).path).rstrip("/")
    under = [(u, m) for u, m in pages if prefix and len(prefix) > 2 and urlparse(u).path.startswith(prefix + "/")
             and _article_like(urlparse(u).path)]
    pool = under or [(u, m) for u, m in pages if NEWSY_PATH.search(urlparse(u).path) and _article_like(urlparse(u).path)]
    pool = [(u, m) for u, m in pool if not m or m[:4] >= str(OLDEST_YEAR)]
    pool.sort(key=lambda um: (um[1] or "", _id_key(um[0])), reverse=True)
    return [{"title": "", "url": u, "date": None, "summary": ""} for u, _ in pool[:60]]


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
    h1 = soup.find("h1")
    title = clean(meta.get("og:title") or (h1.get_text(" ") if h1 else "") or (soup.title.string if soup.title and soup.title.string else ""))
    parts = re.split(r"\s+[|–—]\s+|\s+-\s+(?=[A-Z][\w&. ]{1,40}$)", title)
    if len(parts) > 1 and len(parts[0]) >= 20:
        title = parts[0]  # drop " | Company" / " - Company" endings
    summary = clean(meta.get("og:description") or meta.get("description") or "")[:400]
    for tag in soup(["script", "style", "noscript", "header", "footer", "nav", "form", "aside", "svg"]):
        tag.decompose()
    node = soup.find("article") or soup.find("main") or soup.body or soup
    paragraphs = article_paragraphs(node)
    text = clean(node.get_text(" "))
    if len(text) < 400 and soup.body:
        text = clean(soup.body.get_text(" "))
    if not published:
        published = parse_date(text[:600])
    return {"title": title, "summary": summary, "date": published, "text": text[:30000], "paragraphs": paragraphs}


BLOCK_TAGS = ["h2", "h3", "h4", "p", "li", "blockquote"]
FULL_TEXT_END = re.compile(r"^(Forward[- ]looking statements?|Cautionary (?:note|statement)|Safe harbou?r|Media (?:contacts?|enquiries|inquiries)|"
                           r"Investor (?:contacts?|relations contact)|Press contacts?|Contacts?:|For (?:further|more) information|Disclaimer\b|References\b|#{3})", re.I)
FULL_TEXT_MAX = 15000


def article_paragraphs(node) -> list[dict]:
    """The article's paragraphs and sub-headings, in order: [{"t": text}, {"h": 1, "t": heading}, …]."""
    out: list[dict] = []
    seen: set[str] = set()
    for el in node.find_all(BLOCK_TAGS):
        if el.find(BLOCK_TAGS):
            continue  # a block holding other blocks (a list item with paragraphs) is read through them
        t = clean(el.get_text(" "))
        heading = el.name in ("h2", "h3", "h4")
        if not t or t in seen or (len(t) < 25 and not heading) or len(t) > 4000:
            continue
        seen.add(t)
        out.append({"h": 1, "t": t} if heading else {"t": ("• " + t) if el.name == "li" else t})
    return out


def full_article(title: str, paragraphs: list[dict]) -> list[dict] | None:
    """Readable full text of a press release: its paragraphs up to the disclaimers and media contacts."""
    out, size = [], 0
    for p in paragraphs:
        t = p["t"]
        if FULL_TEXT_END.match(t.lstrip("• ")):
            break
        if not out and clean(t).lower() == clean(title).lower():
            continue  # the headline repeated as the first block
        out.append(p)
        size += len(t)
        if size > FULL_TEXT_MAX:
            out.append({"t": "…"})
            break
    while out and out[-1].get("h"):
        out.pop()  # no heading left dangling at the end
    return out if sum(len(p["t"]) for p in out if not p.get("h")) >= 300 else None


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


SITEMAP_HINT = re.compile(r"news|press|post|article|media|release|blog", re.I)


async def _sitemap_articles(client, url: str, sem) -> list[dict]:
    """Articles listed in the site's sitemap (robots.txt Sitemap lines, else /sitemap.xml)."""
    origin = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    maps: list[str] = []
    try:
        async with sem:
            rb = await _get(client, origin + "/robots.txt")
        maps = re.findall(r"(?im)^\s*sitemap:\s*(\S+)", rb.text)
    except Exception:
        pass
    maps = maps or [origin + "/sitemap.xml"]
    pages: list[tuple[str, str | None]] = []
    queue, seen = list(dict.fromkeys(maps))[:4], set()
    while queue and len(seen) < 8:
        m = queue.pop(0)
        if m in seen:
            continue
        seen.add(m)
        try:
            async with sem:
                r = await _get(client, m)
        except Exception:
            continue
        got, children = parse_sitemap(r.text)
        pages += got
        # follow child sitemaps that look like news or posts first
        children.sort(key=lambda c: (not SITEMAP_HINT.search(c), c))
        queue += children[:6]
    return pick_from_sitemap(pages, url)


def company_key(company: dict) -> str:
    """The distinctive word of a company name ("Alphamab Oncology" -> "Alphamab", "Merck KGaA, Darmstadt" -> "Merck")."""
    name = re.sub(r"\(.*?\)", " ", company["company"])
    for w in re.findall(r"[A-Za-z][\w.&-]+", name):
        if w.lower() not in {"the", "pharma", "pharmaceutical", "pharmaceuticals", "biotech", "biotechnology", "bio",
                             "laboratories", "laboratorio", "group", "inc", "ltd", "co", "ag", "sa", "nv", "ab", "plc", "gmbh"}:
            return w
    return ""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ---------------------------------------------------------------------------------------------------
# Newswires (checked 16 Dec 2026)
# - GlobeNewswire: read through its public news sitemaps, which its robots.txt lists, and the release
#   pages (/news-release/, allowed). Its /search pages are disallowed by robots.txt and are not used.
# - PR Newswire: its terms of use forbid robots and data mining and commercial use: not read.
# - Business Wire: its terms allow reading and RSS but forbid commercial use without written consent:
#   not read until Business Wire agrees.
# ---------------------------------------------------------------------------------------------------
NOT_ALLOWED_SOURCE = re.compile(r"prnewswire\.com|businesswire\.com|globenewswire\.com/(?:\w{2}/)?search", re.I)
GNW_INDEX = "https://sitemaps.globenewswire.com/news-en.xml"
GNW_RELEASE = re.compile(r"^https://www\.globenewswire\.com/news-release/(\d{4})/(\d{2})/(\d{2})/\d+/\d+/en/([a-z0-9-]+)\.html$")
GNW_BACKFILL_PER_NIGHT = 12          # past monthly sitemaps read per night until all are done
LEGAL_WORDS = (r"inc|ltd|limited|gmbh|ag|sa|s\.a|nv|n\.v|ab|aps|a/s|s\.l|sl|llc|plc|co|corp|corporation|coporation|srl|s\.r\.l|"
               r"ltda|pvt|pt|kg|group|holdings?|international|pharmaceuticals?|pharma|the")
AMBIGUOUS_KEYS = {"merck", "bio", "genuine", "pharmevo-pvt"}  # "Merck" alone is also Merck & Co (MSD), a different company


def wire_keys(company: dict) -> list[str]:
    """Headline slugs that mean this company on a newswire: "ferring", "emd-serono", "granata-bio" …"""
    # wire_names in the sheet: names the company publishes under on newswires (e.g. a parent company)
    names = [company["company"], *(company.get("sponsor_names") or []), *(company.get("wire_names") or [])]
    acronyms: list[str] = []
    for n in list(names):  # names in brackets: "Changchun GeneScience Pharmaceutical (GenSci)" -> "GenSci"
        for inner in re.findall(r"\((.*?)\)", n):
            inner = re.sub(r"(?i)^(incl\.?|including|rebranded as|formerly)\s+", "", inner.strip())
            if re.fullmatch(r"[A-Z]{3}", inner):
                acronyms.append(inner.lower())  # "GSK"
            elif not re.fullmatch(r"(?i)beijing|shanghai|jilin|johnson & johnson", inner):
                names.append(inner)
    keys: list[str] = []
    for n in names:
        n = re.sub(r"\(.*?\)", " ", n).split(",")[0]
        stripped = _slug(re.sub(rf"(?i)\b(?:{LEGAL_WORDS})\b\.?", " ", n.replace("&", " ")))
        key = stripped if len(stripped) >= 4 else _slug(n)
        if len(key) >= 4 and key not in AMBIGUOUS_KEYS and key not in keys:
            keys.append(key)
    return keys + [a for a in acronyms if a not in keys]


async def globenewswire_candidates(client, companies: list[dict], state: dict, sem) -> tuple[dict[str, list[dict]], dict]:
    """GlobeNewswire releases whose headline names one of the companies, from the monthly news sitemaps.
    The release pages are then read like any other article. `state` remembers finished months."""
    async with sem:
        r = await _get(client, GNW_INDEX)
    children = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", r.text)
    this_month = date.today().strftime("%Y-%m")
    done = set(state.get("months_done") or [])
    month_of = lambda u: (re.search(r"/(\d{4}-\d{2})\.xml$", u) or [None, None])[1]  # noqa: E731
    current = [u for u in children if u.endswith("/latest.xml") or month_of(u) == this_month]
    backfill = sorted((u for u in children if month_of(u) and month_of(u) < this_month and month_of(u) not in done),
                      key=month_of, reverse=True)[:GNW_BACKFILL_PER_NIGHT]
    keys = {c["company"]: wire_keys(c) for c in companies}
    matched: dict[str, list[dict]] = {k: list(v) for k, v in (state.get("matched") or {}).items()}
    seen = {norm_url(c["url"]) for v in matched.values() for c in v}
    urls_scanned = 0
    for m in current + backfill:
        async with sem:
            sm = await _get(client, m)
        for u in re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", sm.text):
            hit = GNW_RELEASE.match(u)
            if not hit:
                continue
            urls_scanned += 1
            y, mo, d, slug = hit.groups()
            if int(y) < OLDEST_YEAR or norm_url(u) in seen:
                continue
            bounded = f"-{slug}-"
            for name, ks in keys.items():
                if any(f"-{k}-" in bounded for k in ks):
                    matched.setdefault(name, []).append({"url": u, "title": slug.replace("-", " ").capitalize(),
                                                         "date": f"{y}-{mo}-{d}", "page_kind": "newswire"})
                    seen.add(norm_url(u))
                    break
        if month_of(m) and month_of(m) < this_month:
            done.add(month_of(m))
    for name in matched:  # newest first, at most 200 remembered per company
        matched[name] = sorted(matched[name], key=lambda c: c["date"], reverse=True)[:200]
    new_state = {"months_done": sorted(done), "matched": matched, "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "scanned": urls_scanned, "error": None}
    return matched, new_state


def alternative_sources(company: dict) -> list[tuple[str, str, bool]]:
    """(url, kind, automatic?) to try when the company's own pages give nothing: the sources named in the
    sheet, except newswire pages the newswire does not allow automated readers to use (see above)."""
    return [(u, "alternative", False) for u in company.get("alt_sources") or [] if not NOT_ALLOWED_SOURCE.search(u)]


async def _list_page(client, url: str, sem, use_sitemap: bool = True) -> tuple[list[dict], str]:
    """The articles on one news page, trying in turn: the page, its feed, the news list it links to
    (or its frames), article links inside the page's code, and the site's sitemap."""
    async with sem:
        r = await _get(client, url)
    ctype = r.headers.get("content-type", "")
    if "xml" in ctype or r.text.lstrip().startswith("<?xml"):
        got = parse_feed(r.text, url)
        return got, "feed"
    listed, feeds, follow = parse_listing(r.text, str(r.url))
    if len(listed) >= 3:
        return listed, "page"
    for f in feeds[:2]:
        try:
            async with sem:
                fr = await _get(client, f)
            got = parse_feed(fr.text, f)
            if got:
                return got, "feed"
        except Exception:
            continue
    for link in follow:
        try:
            async with sem:
                lr = await _get(client, link)
            got, _, _ = parse_listing(lr.text, str(lr.url))
            if len(got) >= 3:
                return got, "linked page"
        except Exception:
            continue
    embedded = embedded_articles(r.text, str(r.url))
    if len(embedded) >= 3:
        return embedded, "page code"
    if not use_sitemap:
        return listed or embedded, "page"
    try:
        from_map = await _sitemap_articles(client, str(r.url), sem)
    except Exception:
        from_map = []
    if from_map:
        return from_map, "sitemap"
    if not (listed or embedded):
        got = await _rendered_list(str(r.url))
        if got:
            return got, "rendered page"
    return listed or embedded, "page"


def _with_current_pages(statuses: list[dict], companies: list[dict]) -> list[dict]:
    """Last read's results shown against today's page list (a run that does not read the sites): pages
    taken out of company_sources.json disappear, new ones show as waiting for the next read."""
    by_name = {st["company"]: st for st in statuses}
    out = []
    for c in companies:
        old = by_name.get(c["company"]) or {"company": c["company"], "pages": [], "listed": 0, "read": 0, "matched": 0}
        current = [(u, "press") for u in c.get("press_pages") or [] if not NOT_ALLOWED_SOURCE.search(u)] + \
                  [(u, "investor") for u in c.get("investor_pages") or [] if not NOT_ALLOWED_SOURCE.search(u)]
        urls = {u for u, _ in current}
        pages = [p for p in old.get("pages") or [] if p.get("alternative") or p.get("kind") == "newswire" or p["url"] in urls]
        known = {p["url"] for p in pages}
        pages += [{"url": u, "kind": k, "method": None, "found": 0, "status": "pending",
                   "error": None, "note": "Added – read on the next run"} for u, k in current if u not in known]
        st = {**old, "pages": pages, "note": c.get("note")}
        own = [p for p in pages if not p.get("alternative") and p.get("kind") != "newswire"]
        if not current and not any(p.get("kind") == "newswire" for p in pages):
            st["status"] = "no news page"
        elif st.get("status") != "ok" and own and all(p["status"] in ("ok", "pending") for p in own):
            st["status"] = "pending" if any(p["status"] == "pending" for p in own) else "ok"
        out.append(st)
    return out


def _credit_deck_pages(st: dict, decks: dict) -> None:
    """An investor page that lists slide decks or reports (not news) was read: it is not an empty page."""
    by_url = {p["url"]: p for p in decks.get("pages") or []}
    for p in st["pages"]:
        d = by_url.get(p["url"])
        if p.get("kind") == "investor" and p.get("status") == "empty" and d and d.get("decks"):
            p.update(status="ok", error=None, method="slide decks", found=d["decks"])
    if st.get("status") == "no articles" and not any(p.get("status") == "empty" for p in st["pages"]):
        st["status"] = "ok"


def _one_copy_per_release(items: list[dict]) -> list[dict]:
    """The same release found on the company's site and on a newswire is kept once: the copy with the full
    text (or the company's own page), with the trial and drug links of both."""
    def key(it):
        return (it.get("company"), it.get("date"), re.sub(r"[^a-z0-9]", "", (it.get("title") or "").lower())[:70])
    best: dict[tuple, dict] = {}
    order: list[tuple] = []
    for it in items:
        k = key(it)
        if k not in best:
            best[k] = it
            order.append(k)
            continue
        a, b = best[k], it
        rank = lambda x: (bool(x.get("full")), not x.get("headline_only"), x.get("source") != "newswire")
        keep, other = (a, b) if rank(a) >= rank(b) else (b, a)
        for f in ("trial_ids", "related_trial_ids", "drug_ids"):
            keep[f] = keep.get(f, []) + [x for x in other.get(f, []) if x not in keep.get(f, [])]
        best[k] = keep
    return [best[k] for k in order]


def _fertility_near_drug(title: str, body: str, terms: list[str]) -> bool:
    """A drug named without a trial counts only with fertility wording in the headline or in a sentence that
    names the drug."""
    if deck_reader.STRICT_FERTILITY.search(title or ""):
        return True
    if any(re.fullmatch(r"[A-Za-z]{1,6}[\s-]?\d{2,6}[A-Za-z]?", t or "") for t in terms):
        return True  # a research code (SHR7280) names one drug: no fertility word needed
    rxs = [re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", re.I) for t in terms if t]
    for sent in re.split(r"(?<=[.!?])\s+|\n+", body or ""):
        if any(rx.search(sent) for rx in rxs) and deck_reader.STRICT_FERTILITY.search(sent):
            return True
    return False


async def _rendered_list(url: str) -> list[dict]:
    """Last resort for a page that answered normally but draws its list with JavaScript: open it in a
    headless browser (when the run has one) and read the list it shows."""
    from . import page_renderer
    if page_renderer.RENDERER is None:
        return []
    html = await page_renderer.RENDERER.html(url)
    if not html:
        return []
    got, _, _ = parse_listing(html, url)
    return got if got else embedded_articles(html, url)


async def _company_run(client, company: dict, matchers: dict, checked: dict, items: dict,
                       deadline: float, sem: asyncio.Semaphore, wire: list[dict] | None = None) -> dict:
    name = company["company"]
    pages = [(u, "press") for u in company.get("press_pages") or [] if not NOT_ALLOWED_SOURCE.search(u)] + \
            [(u, "investor") for u in company.get("investor_pages") or [] if not NOT_ALLOWED_SOURCE.search(u)]
    status = {"company": name, "pages": [], "listed": 0, "read": 0, "matched": 0, "status": "ok", "note": company.get("note")}
    wire = wire or []
    if not pages and not wire:
        status["status"] = "no news page"
        return status
    candidates: dict[str, dict] = {}
    if wire:  # releases on GlobeNewswire whose headline names the company
        status["pages"].append({"url": "https://www.globenewswire.com/", "kind": "newswire", "method": "news sitemap",
                                "found": len(wire), "error": None, "status": "ok"})
        for it in wire:
            candidates.setdefault(norm_url(it["url"]), dict(it))
    for url, kind in pages:
        page = {"url": url, "kind": kind, "method": None, "found": 0, "error": None, "status": "ok"}
        try:
            listed, method = await _list_page(client, url, sem)
            page["method"], page["found"] = method, len(listed)
            if not listed:
                page["status"] = "empty"
                page["error"] = ("No article links found: the list is drawn by JavaScript or the page has no news. "
                                 "Put the company's news feed or press-release list in the sheet.")
            for it in listed:
                if it.get("date") and it["date"][:4] < str(OLDEST_YEAR):
                    continue
                candidates.setdefault(norm_url(it["url"]), {**it, "page_kind": kind})
        except Exception as exc:
            page["status"], page["error"] = describe_error(exc)
        status["pages"].append(page)
    own_found = len(candidates)
    if own_found < 3 and pages:
        # The company's own pages are blocked, unreachable or empty: read its releases where it also
        # publishes them (sources named in the sheet, then the PR Newswire / GlobeNewswire company pages).
        for url, kind, auto in alternative_sources(company):
            page = {"url": url, "kind": kind, "method": None, "found": 0, "error": None, "status": "ok", "alternative": True}
            try:
                listed, method = await _list_page(client, url, sem, use_sitemap=not auto)
                if auto:  # a search page: keep only releases that name the company
                    key = company_key(company)
                    listed = [it for it in listed if key and re.search(r"\b" + re.escape(key) + r"\b", it.get("title", ""), re.I)]
                page["method"], page["found"] = method, len(listed)
                if not listed:
                    page["status"] = "empty"
                    page["error"] = "No releases from this company found here"
                for it in listed:
                    if it.get("date") and it["date"][:4] < str(OLDEST_YEAR):
                        continue
                    candidates.setdefault(norm_url(it["url"]), {**it, "page_kind": "newswire" if "newswire" in url else kind})
            except Exception as exc:
                page["status"], page["error"] = describe_error(exc)
            if auto and page["status"] != "ok":
                continue  # an automatic guess that found nothing is not worth listing
            status["pages"].append(page)
            if len(candidates) >= 3:
                break
        if len(candidates) > own_found:
            status["via"] = "alternative"
    status["listed"] = len(candidates)
    if not candidates:
        kinds = {p["status"] for p in status["pages"] if not p.get("alternative")}
        status["status"] = ("no articles" if "empty" in kinds else "blocked" if kinds == {"blocked"}
                            else "unreachable" if kinds <= {"unreachable", "blocked"} and "unreachable" in kinds else "failed")
    # unread articles, plus ones that failed to load fewer than 3 times
    new = [c for k, c in candidates.items() if k not in checked or ("e" in checked[k] and checked[k].get("n", 1) < 3)]
    new.sort(key=lambda c: c.get("date") or "0000", reverse=True)

    async def read_one(c: dict) -> None:
        if time.monotonic() > deadline:
            return
        key = norm_url(c["url"])
        headline_only = None
        try:
            if re.search(r"\.pdf(\?|$)", c["url"], re.I):
                # A release published as a PDF: read its text (deck_reader's PDF reader), else its listed title.
                art = {"title": c["title"], "summary": c.get("summary", ""), "date": c.get("date"), "text": c.get("summary", "")}
                try:
                    pages, _meta = await asyncio.to_thread(deck_reader.pdf_text, await deck_reader._download(client, c["url"], sem))
                    art["text"] = "\n".join(pages) or art["text"]
                except Exception:
                    pass
            else:
                async with sem:
                    r = await _get(client, c["url"])
                art = read_article(r.text, str(r.url))
        except Exception as exc:
            tries = (checked.get(key) or {}).get("n", 0) + 1
            err = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
            checked[key] = {"d": date.today().isoformat(), "e": err, "n": tries}
            if not GNW_RELEASE.match(c["url"]):
                return
            # GlobeNewswire's release pages can refuse the nightly runner while its sitemap (with the headline)
            # is readable: judge the release on its headline and link to it; the page is tried again next night.
            headline_only = err
            art = {"title": c["title"], "summary": "", "date": c.get("date"), "text": ""}
            status["headline_only"] = status.get("headline_only", 0) + 1
        status["read"] += 1
        title = art["title"] if len(art["title"]) >= 20 else c["title"]  # the article's own headline beats the list's text
        when = c.get("date") or art.get("date")
        if not title or (when and when[:4] < str(OLDEST_YEAR)):
            checked[key] = {"d": date.today().isoformat(), "m": False}
            return
        body = main_body(art["text"])
        translated = False
        if translate.needs_translation(title) or translate.needs_translation(body[:800]):
            title, body, paras, ok = await asyncio.to_thread(_to_english, title, body, art.get("paragraphs") or [])
            if not ok:  # no translation model tonight: leave the release for a later night (up to 3 tries)
                tries = (checked.get(key) or {}).get("n", 0) + 1
                checked[key] = {"d": date.today().isoformat(), "e": "not translated yet", "n": tries}
                return
            art = {**art, "paragraphs": paras}
            translated = True
        # Company-reported programmes (programmes.py): read from every article, matched or not.
        if not headline_only:
            programmes.collect(name, f"{title}.\n{body}", {"url": c["url"], "title": title, "date": when,
                                                            "kind": c.get("page_kind", "press")}, matchers)
        hit = match_article(name, title, body, matchers, loose_title=bool(headline_only))
        if hit and not hit["trials"] and not _fertility_near_drug(title, body, list(hit["drugs"].values())):
            hit = None  # a common drug named in other news (dexamethasone in results slides, denosumab launches)
        if headline_only:
            checked[key]["m"] = bool(hit)  # keeps "e": the full page is tried again (up to 3 nights)
        else:
            checked[key] = {"d": date.today().isoformat(), "m": bool(hit)}
        if not hit:
            return
        terms = [_term_regex(n) for n in list(hit["drugs"].values()) + list(hit["trials"])]
        existing = items.get(item_id(c["url"]))
        if existing and existing["company"] != name and not _own_site(company, c["url"]):
            return  # the same article listed on two companies' pages stays with its publisher
        kinds = classify(title, body)
        if not is_product_news(title, kinds, list(hit["drugs"].values()), hit["trials"], body):
            checked[key] = {**(checked[key] if headline_only else {}), "d": date.today().isoformat(), "m": False, "x": "not product news"}
            status["not_product"] = status.get("not_product", 0) + 1
            return  # awards, appointments, financials …: out of scope (see SCOPE RULE)
        items[item_id(c["url"])] = {
            "id": item_id(c["url"]), "company": name, "title": title, "url": c["url"], "date": when,
            "source": c.get("page_kind", "press"), "summary": "" if translated else (art.get("summary") or c.get("summary") or ""),
            "kinds": kinds,
            "trial_ids": sorted(hit["trials"]), "trial_how": hit["trials"],
            "related_trial_ids": sorted(hit["related_trials"]),
            "drug_ids": sorted(hit["drugs"]), "drug_terms": hit["drugs"],
            "upcoming": upcoming_from_text(body, when, [t for t in terms if t]),
            # Short summary for readers: what happened + key facts, from the article's own sentences.
            "brief": summarize_article(title, body, list(hit["drugs"].values()) + list(hit["trials"])
                                       + [h.split("trial name ", 1)[1] for h in hit["trials"].values() if h.startswith("trial name ")]),
            # The full text is kept only for the company's own press releases; other publishers' articles are linked.
            # (and for its releases on GlobeNewswire, the same press release distributed by the wire)
            "full": full_article(title, art.get("paragraphs") or []) if _own_site(company, c["url"]) or GNW_RELEASE.match(c["url"]) else None,
            "found_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            # STATUS RULE: the sentence saying the first patient was enrolled/dosed (status_rules.py)
            "first_patient": status_rules.first_patient_sentence(f"{title}.\n{body}"),
            # The release page could not be read (e.g. "HTTP 403"): headline and link only, no summary yet.
            **({"headline_only": headline_only} if headline_only else {}),
            **({"translated": True, "original_title": c["title"]} if translated else {}),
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
    carried: dict = {}
    if fetch and previous.get("rules_version") != RULES_VERSION:
        carried, checked, items = items, {}, {}  # re-read everything under the new rules
    matchers = build_matchers(trials, drugs, companies)
    programmes.COLLECTED.clear()
    gnw_state: dict = dict(previous.get("globenewswire") or {})
    # Investor decks (deck_reader.py): decks already read are not downloaded again.
    deck_checked: dict = dict(previous.get("deck_checked") or {})
    if fetch and previous.get("deck_rules_version") != deck_reader.DECK_RULES_VERSION:
        deck_checked = {}
    new_decks: list[dict] = []
    started = datetime.now(timezone.utc)
    statuses: list[dict] = []
    if fetch:
        deadline = time.monotonic() + TIME_BUDGET_S
        sem = asyncio.Semaphore(6)
        headers = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                   "Accept-Language": "en-GB,en;q=0.9"}
        from . import page_renderer
        # Pages drawn with JavaScript are opened in a headless browser, as a last resort (real runs only).
        page_renderer.RENDERER = page_renderer.PageRenderer() if transport is None and os.environ.get("NEWS_RENDER", "1") != "0" else None
        global NEWS_TRANSLATOR
        if transport is None and NEWS_TRANSLATOR is None:
            NEWS_TRANSLATOR = translate.Translator(cache_file=None)  # articles are read once: no cache file
        async with httpx.AsyncClient(headers=headers, timeout=TIMEOUT, follow_redirects=True, transport=transport) as client:
          try:
            try:
                wire, gnw_state = await globenewswire_candidates(client, companies, gnw_state, sem)
            except Exception as exc:  # the wire is extra: a bad night keeps last night's list
                wire = {k: list(v) for k, v in (gnw_state.get("matched") or {}).items()}
                gnw_state = {**gnw_state, "error": describe_error(exc)[1]}
            statuses = await asyncio.gather(*(_company_run(client, c, matchers, checked, items, deadline, sem, wire.get(c["company"]))
                                              for c in companies))
            deck_deadline = time.monotonic() + DECK_TIME_BUDGET_S
            helpers = SimpleNamespace(get=_get, parse_date=parse_date, describe=describe_error, not_allowed=NOT_ALLOWED_SOURCE.search,
                                      fertility_re=FERTILITY_CONTEXT, upcoming_from_text=upcoming_from_text)
            results = await asyncio.gather(*(deck_reader.read_company_decks(client, c, matchers, deck_checked, sem, deck_deadline, helpers)
                                             for c in companies), return_exceptions=True)
            deck_status = {}
            for c, res in zip(companies, results):
                if isinstance(res, Exception):  # decks are extra: one company's bad deck never stops the news
                    deck_status[c["company"]] = {"found": 0, "read": 0, "facts": 0, "error": describe_error(res)[1]}
                    continue
                new_decks.extend(res[0])
                deck_status[c["company"]] = res[1]
            for st in statuses:
                if deck_status.get(st["company"], {}).get("found") or deck_status.get(st["company"], {}).get("error"):
                    st["decks"] = deck_status[st["company"]]
                _credit_deck_pages(st, deck_status.get(st["company"]) or {})
          finally:
            if page_renderer.RENDERER is not None:
                await page_renderer.RENDERER.close()
                page_renderer.RENDERER = None
    else:
        statuses = _with_current_pages(previous.get("companies") or [], companies)
    # Articles saved before a rules change whose page could not be read again tonight (site down or
    # time budget used up) are kept as they were, so news never disappears because of a bad night.
    for iid, it in carried.items():
        seen = checked.get(norm_url(it.get("url", ""))) or {}
        if iid not in items and (not seen or "e" in seen):
            items[iid] = it
    # Re-check every kept article against today's dataset (a trial or drug may have left it).
    valid_trials = {t["registry_id"] for t in trials}
    valid_drugs = {d["id"] for d in drugs}
    trial_drug_ids = {t["registry_id"]: list(t.get("drug_ids") or []) for t in trials}
    today = date.today().isoformat()
    kept = []
    for it in items.values():
        # Saved articles follow the scope rule too (e.g. carried over from a night when the site was down).
        kept_text = " ".join([p.get("t", "") for p in it.get("full") or []] + [it.get("summary") or "", (it.get("brief") or {}).get("what") or ""]
                             + list((it.get("brief") or {}).get("points") or []))
        if not is_product_news(it.get("title", ""), classify(it.get("title", ""), ""),  # headline decides, as for new articles
                               list((it.get("drug_terms") or {}).values()), it.get("trial_how") or {}, kept_text):
            continue
        full = "\n".join(p.get("t", "") if isinstance(p, dict) else str(p) for p in it.get("full") or [])
        if full.strip():  # summaries are made again from the saved article text, under today's rules
            it["brief"] = summarize_article(it.get("title", ""), full, it.get("drug_terms") or [])
        elif it.get("brief"):  # no saved text: the old summary is tidied (news_summary.clean_brief)
            it["brief"] = clean_brief(it.get("title", ""), it["brief"])
        it["trial_ids"] = [t for t in it.get("trial_ids", []) if t in valid_trials]
        it["related_trial_ids"] = [t for t in it.get("related_trial_ids", []) if t in valid_trials]
        it["drug_ids"] = [d for d in it.get("drug_ids", []) if d in valid_drugs]
        for t in it["trial_ids"]:  # the named trial's own drugs (e.g. a research code that has a profile now)
            it["drug_ids"] += [d for d in trial_drug_ids.get(t, []) if d in valid_drugs and d not in it["drug_ids"]]
        if "first_patient" not in it:  # saved before the status rule
            it["first_patient"] = status_rules.first_patient_sentence(f"{it.get('title', '')}.\n{kept_text}")
        if it["trial_ids"] or it["drug_ids"]:
            for u in it.get("upcoming", []):
                u["past"] = u["by"] < today
            kept.append(it)
    kept.sort(key=lambda i: i.get("date") or "0000", reverse=True)
    kept = _one_copy_per_release(kept)
    # decks read again tonight (new rules) replace their earlier lines, or are dropped when nothing is kept now
    reread = {deck_reader.deck_id(u) for u, v in deck_checked.items() if v.get("d") == date.today().isoformat()}
    old_decks = [] if previous.get("deck_rules_version") != deck_reader.DECK_RULES_VERSION and fetch else (previous.get("decks") or [])
    decks = deck_reader.keep_decks(old_decks, new_decks, valid_trials, valid_drugs, reread)
    if len(deck_checked) > 2000:
        deck_checked = dict(sorted(deck_checked.items(), key=lambda kv: kv[1].get("d", ""))[-2000:])
    trials_by_id = {t["registry_id"]: t for t in trials}
    for item in kept:
        item.update(score_news(item, trials_by_id))
    if len(checked) > MAX_CHECKED:
        checked = dict(sorted(checked.items(), key=lambda kv: kv[1].get("d", ""))[-MAX_CHECKED:])
    finished = datetime.now(timezone.utc)
    run = {"started_at": started.isoformat(), "completed_at": finished.isoformat(),
           "duration_s": round((finished - started).total_seconds(), 1), "fetched": fetch,
           # A re-check (code pushed, sites not contacted) keeps showing when the sites were last read.
           "sites_read_at": finished.isoformat() if fetch else ((previous.get("run") or {}).get("sites_read_at")
                                                                 or ((previous.get("run") or {}).get("completed_at") if (previous.get("run") or {}).get("fetched") else None)),
           "companies": len(companies), "with_pages": sum(1 for c in companies if c.get("press_pages") or c.get("investor_pages")),
           "ok": sum(1 for s in statuses if s.get("status") == "ok"),
           "failed": sum(1 for s in statuses if s.get("status") in ("failed", "blocked", "unreachable")),
           "no_articles": sum(1 for s in statuses if s.get("status") == "no articles"),
           "listed": sum(s.get("listed", 0) for s in statuses), "read": sum(s.get("read", 0) for s in statuses),
           "new_matches": sum(s.get("matched", 0) for s in statuses) if fetch else 0,
           "items": len(kept),
           "decks_read": len(new_decks), "decks": len(decks), "deck_facts": sum(len(d["facts"]) for d in decks)}
    payload = {
        "generated_at": finished.isoformat(timespec="seconds"),
        "rules_version": RULES_VERSION if fetch else previous.get("rules_version"),
        "run": run, "runs": ([run] + (previous.get("runs") or []))[:60] if fetch else (previous.get("runs") or [run]),
        "companies": sorted(statuses, key=lambda s: s["company"].lower()),
        "items": kept,
        "registry_upcoming": registry_upcoming(trials, today),
        # STATUS RULE: trials shown as Recruiting because the sponsor's news says the first patient was dosed/enrolled
        "status_updates": status_rules.news_status_updates(kept, trials),
        "checked": checked,
        # GlobeNewswire: months already scanned and the releases matched to each company (see wire_keys)
        "globenewswire": gnw_state,
        # Investor presentations: short lines about tracked drugs and trials, with the slide number and the deck's link.
        "decks": decks,
        # Company-reported programmes, registered or not (programmes.py), and when the rules were last raised.
        "programmes": programmes.build([] if fetch and previous.get("programme_rules_version") != programmes.RULES_VERSION
                                       else previous.get("programmes") or [], programmes.COLLECTED, trials, drugs),
        "programme_rules_version": programmes.RULES_VERSION if fetch else previous.get("programme_rules_version"),
        "deck_checked": deck_checked,
        "deck_rules_version": deck_reader.DECK_RULES_VERSION if fetch else previous.get("deck_rules_version"),
    }
    NEWS_FILE.parent.mkdir(parents=True, exist_ok=True)
    NEWS_FILE.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"News agent: {run['ok']}/{run['with_pages']} companies read, {run['listed']} articles listed, "
          f"{run['read']} read, {run['new_matches']} new matches, {run['items']} articles kept; "
          f"{run['decks_read']} investor decks read, {run['decks']} kept ({run['deck_facts']} lines).")
    return payload


def main() -> None:
    import sys
    trials = json.loads((PUBLIC_DATA / "trials.json").read_text(encoding="utf-8"))
    drugs = json.loads((PUBLIC_DATA / "drugs.json").read_text(encoding="utf-8"))
    asyncio.run(run_news_agent(trials, drugs, fetch="--no-fetch" not in sys.argv))


if __name__ == "__main__":
    main()
