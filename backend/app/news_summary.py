"""Short summaries of company news for the website.

Press releases are long and much of them is boilerplate (company profile, forward-looking statements,
media contacts). Instead of showing the article's opening text, each article linked to a tracked trial
or drug gets a summary: one line on what happened and up to three key facts (results, dates, numbers,
the trial and drug involved).

The summary is extractive: it is made of the article's own sentences, chosen and shortened, so it never
says anything the article does not say. It works offline, with no AI service. The full article is one
click away on the website.
"""
from __future__ import annotations

import re

MAX_POINTS = 3
MAX_SENTENCE = 260

# Where the boilerplate starts in a press release: everything after it is dropped.
BOILERPLATE_START = re.compile(
    r"\n\s*(?:about\s+(?:the\s+)?[A-Z][\w&.\- ]{1,60}\n|about\s+[A-Z][\w&.\- ]{1,60}\s*[:\n]|forward[- ]looking statements?|"
    r"cautionary (?:note|statement)|safe harbou?r|media (?:contacts?|enquiries|inquiries)|investor (?:contacts?|relations contact)|"
    r"for (?:further|more) information,? (?:please )?contact|references\s*\n|###)", re.I)
SKIP_SENTENCE = re.compile(
    r"cookie|subscribe|newsletter|all rights reserved|click here|follow us|linkedin|twitter|facebook|forward-looking|"
    r"undertakes no obligation|this press release|for more information|www\.|https?://|e-?mail|tel[.:]|phone", re.I)
EVENT_WORDS = re.compile(
    r"\b(results?|topline|top-line|met (?:its|the) (?:primary )?endpoint|primary endpoint|statistically significant|"
    r"pregnanc\w*|live birth\w*|approv\w*|authori[sz]\w*|chmp|fda|ema|submit\w*|filing|launch\w*|available|"
    r"enrol\w*|enroll\w*|recruit\w*|first patient|dosed|initiat\w*|complet\w*|terminat\w*|discontinu\w*|"
    r"agreement|licen[cs]\w*|acqui\w*|partner\w*|collaborat\w*|financing|raised|funding|presented|published|congress)\b", re.I)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?\s?%|\bp\s?[<=]\s?0[.,]\d+|\b\d{2,}\b|\$\s?\d|€\s?\d|£\s?\d")
WHEN = re.compile(r"\b(?:Q[1-4]|H[12]|first|second|third|fourth|(?:early|mid|late|end of))[- ]?(?:half|quarter)?\s*(?:of\s*)?20\d{2}\b|"
                  r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\s+(?:\d{1,2},?\s+)?20\d{2}\b", re.I)
FLUFF = re.compile(r"\b(milestone|builds? on|pipeline|committed to|mission|we believe|important step|proud|excited|delighted|leader in|"
                   r"innovative|transform\w*|unmet need|potential to)\b", re.I)
QUOTE = re.compile(r"[“\"].{20,}[”\"]|\b(?:said|says|commented|added|stated)\b", re.I)
DATELINE = re.compile(r"^\s*(?:[A-Z][A-Za-z.\- ]{2,40},\s*)*(?:[A-Z][a-z]+\.?\s+\d{1,2},?\s+20\d{2}|\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})\s*[-–—/:]+\s*"
                      r"|^\s*\(?[A-Z][A-Za-z. ]{2,30}\)?\s*[–—]\s*|^\s*\(?[A-Z][A-Za-z. ]{2,30}\)?\s+-\s+")  # "LONDON – ", not "RPN-002"


ANNOUNCED = re.compile(r"\b(?:today|yesterday)\s+(?:announced|reported|said|confirmed|unveiled)\b|\bannounced today\b", re.I)
APPOSITIVE = re.compile(r"^([A-Z][\w&.’'\- ]{1,50}?),\s+(?:a|an|the|one of)\s.{5,260}?,\s+(?=(?:today|yesterday|on\s+\w+|has|have|announced|reported|will|is|was)\b)")


# Full stops that do not end a sentence ("in a U.S. Phase 2 trial", "Ferring Pharmaceuticals Inc. today").
ABBREV = re.compile(r"\b(U\.S|U\.K|E\.U|Inc|Ltd|Co|Corp|Dr|Prof|No|vs|approx|e\.g|i\.e|St|Jr|Sr|Mr|Mrs|Ms)\.(?=\s)")
DOT = "\u2024"  # one-dot leader, put back as "." after splitting


def _sentences(text: str) -> list[str]:
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = ABBREV.sub(lambda m: m.group(1).replace(".", DOT) + DOT, text)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])|\n{1,}", text)
    out = []
    for p in parts:
        s = p.replace(DOT, ".").strip(" -•*·•")
        letters = re.findall(r"[A-Za-z]", s)
        shouting = letters and sum(c.isupper() for c in letters) / len(letters) > 0.6  # headings in capitals
        if 40 <= len(s) and not shouting and not SKIP_SENTENCE.search(s) and len(re.findall(r"[A-Za-z]{3,}", s)) >= 6:
            out.append(s)
    return out


def _shorten(s: str) -> str:
    s = DATELINE.sub("", s, count=1).strip()
    s = re.sub(r"\s*\((?:the\s+)?[\"“][^)]{1,40}[\"”]\)", "", s)  # ("the Company")
    # "ReproNovo, a clinical-stage company committed to …, today announced" → "ReproNovo today announced"
    s = APPOSITIVE.sub(r"\1 ", s, count=1)
    s = re.sub(r"\b(?:[Tt]he )?Company[’']s\b", "its", s)
    s = re.sub(r"\s{2,}", " ", s)
    if len(s) <= MAX_SENTENCE:
        return s
    cut = s[:MAX_SENTENCE]
    stop = max(cut.rfind(", "), cut.rfind("; "), cut.rfind(" – "))
    return (cut[:stop] if stop > 120 else cut.rsplit(" ", 1)[0]).rstrip(",;: ") + "…"


# "Lausanne, Switzerland and Copenhagen, Denmark, July 06, 2026 –": where a press release's news starts
# (page menus, the headline and sub-headlines come before it).
LEAD_DATELINE = re.compile(r"(?:[A-Z][\w.'’ ]{1,40}(?:,| and)\s*)+(?:[A-Z][a-z]+\.?\s+\d{1,2},?\s+20\d{2}|\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})"
                           r"(?:\s*/[A-Za-z ]+/)?\s*[–—-]+\s*")
INLINE_ABOUT = re.compile(r"\b(?:ABOUT [A-Z][A-Z0-9&.\- ]{2,60}|About [A-Z][\w&.\- ]{1,60}):\s|Forward[- ]looking statements?\b|Media contacts?:", re.I)


def summarize_article(title: str, text: str, terms: list[str] | None = None) -> dict:
    """{"what": one sentence, "points": [up to 3 key facts]} from the article's own sentences."""
    body = text or ""
    lead = LEAD_DATELINE.search(body[:3000])
    if lead:
        body = body[lead.start():]
    m = BOILERPLATE_START.search(body) or INLINE_ABOUT.search(body)
    if m and m.start() > 300:
        body = body[:m.start()]
    sentences = _sentences(body)[:60]
    if not sentences:
        return {"what": "", "points": []}
    term_res = [re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", re.I) for t in (terms or []) if t and len(t) >= 3]
    title_words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", title or "")}

    def score(i: int, s: str) -> float:
        sc = 0.0
        sc += 3 * sum(1 for rx in term_res if rx.search(s))
        sc += 2 * min(3, len(EVENT_WORDS.findall(s)))
        sc += 2 * min(2, len(NUMBER.findall(s)))
        sc -= 2.5 * min(2, len(FLUFF.findall(s)))  # marketing language carries no news
        sc += 1.5 if WHEN.search(s) else 0
        sc += 0.4 * min(3, len(title_words & {w.lower() for w in re.findall(r"[A-Za-z]{4,}", s)}))
        sc += 4 if ANNOUNCED.search(s) else 0  # "X today announced …" states the news itself
        sc += max(0.0, 3 - i * 0.5)  # press releases put the news first
        sc -= 2 if QUOTE.search(s) else 0  # executive quotes repeat the news in softer words
        return sc

    ranked = sorted(range(len(sentences)), key=lambda i: -score(i, sentences[i]))
    # "What happened": the lead sentence when it is informative, otherwise the best one.
    lead = 0 if score(0, sentences[0]) >= score(ranked[0], sentences[ranked[0]]) - 3 else ranked[0]
    # Meaning check: the main line must say what the headline says ("first live birth … GRACE"). If it
    # shares too little with the headline, the opening sentence that shares most is used instead.
    key = _headline_words(title)
    if key and _shares(sentences[lead], key) < min(2, len(key)):
        best = max(range(min(4, len(sentences))), key=lambda i: (_shares(sentences[i], key), -i))
        if _shares(sentences[best], key) > _shares(sentences[lead], key):
            lead = best
    what = _shorten(sentences[lead])
    picked, seen = [], {what.lower()[:80]}
    # The sentence right after the lead belongs to the same news (what led to it, what comes next).
    nxt = lead + 1
    if nxt < len(sentences) and not QUOTE.search(sentences[nxt]) and len(FLUFF.findall(sentences[nxt])) <= 1 \
            and not BOILERPLATE_START.search(sentences[nxt]) and _overlap(sentences[nxt], what) <= 0.6:
        s0 = _shorten(sentences[nxt])
        seen.add(s0.lower()[:80])
        picked.append((nxt, s0))
    for i in ranked:
        if i == lead or len(picked) >= MAX_POINTS or score(i, sentences[i]) < 3:
            continue
        s = _shorten(sentences[i])
        key = s.lower()[:80]
        if key in seen or _overlap(s, what) > 0.6 or any(_overlap(s, p) > 0.6 for _, p in picked):
            continue
        seen.add(key)
        picked.append((i, s))
    return clean_brief(title, {"what": what, "points": [s for _, s in sorted(picked)]})


HEADLINE_STOP = {"announces", "announced", "celebrates", "reports", "provides", "update", "updates", "today", "with", "from",
                 "into", "that", "this", "their", "after", "first", "pivotal", "study", "trial", "phase", "inc", "corp", "ltd"}


def _headline_words(title: str) -> set[str]:
    """The headline's meaningful words: names, codes and the event ("live", "birth", "grace", "gb-hmg")."""
    words = {w.lower() for w in re.findall(r"[A-Za-z][\w-]{2,}", title or "")}
    return {w for w in words if w not in HEADLINE_STOP and len(w) >= 4}


def _shares(sentence: str, key: set[str]) -> int:
    return len(key & {w.lower() for w in re.findall(r"[A-Za-z][\w-]{2,}", sentence)})


def _overlap(a: str, b: str) -> float:
    wa = set(re.findall(r"[a-z]{4,}", a.lower()))
    wb = set(re.findall(r"[a-z]{4,}", b.lower()))
    return len(wa & wb) / max(1, min(len(wa), len(wb)))


# ---------- Clean-up of finished summaries (also applied to articles saved earlier) ----------
# Website furniture picked up with the text of some pages.
CHROME = re.compile(
    r"^(?:\s*(?:skip to (?:main )?content|delay time \d+ minutes|country|back|menu|home|share|print|"
    r"newsroom|press releases?|news|previous|next|\d+ shares|›|»|\||[-–—•·]))+\s*", re.I)
NAV_RUN = re.compile(r"\bPrevious Previous\b.*?\bNext Next\b\s*\S.*?(?=$)|\bPrevious Previous\b|\bNext Next\b", re.I)
BYLINE = re.compile(
    r"^(?:(?:[A-Z][a-z]{2,8}\.?\s+\d{1,2}|\d{1,2}\s+[A-Z][a-z]{2,8}(?:\s+20\d{2})?)\s+)?(?:Written\s+)?by\s+"
    r"[A-Z][\w.’'-]*(?:\s+[A-Z][a-z][\w.’'-]*)?(?:\s+\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})?(?:\s+\d+\s+Shares)?\s*", re.I)
SHORT_DATELINE = re.compile(
    r"^[A-Z][A-Za-z.\- ]{1,30}(?:,\s*[A-Z][A-Za-z.]{1,12})?,\s*(?:[A-Z][a-z]{2,8}\.?\s*\d{1,2}(?:,?\s*20\d{2})?|"
    r"\d{1,2}\s+[A-Z][a-z]{2,8}(?:\s+20\d{2})?)\s*(?:[-–—:]+\s*|…$|$)")
# "PARSIPPANY, N.J., Dec. 15, 2026 (GLOBE NEWSWIRE) --", "Saint-Prex, Switzerland – 10 March 2026 –"
LONG_DATELINE = re.compile(r"^[A-Z][^!?]{0,60}?,[^!?]{0,40}?\b(?:19|20)\d{2}\b\s*(?:\([^)]{2,40}\))?\s*(?:[-–—]{1,2}|/|:)\s*")
PURE_DATE = re.compile(r"^(?:[A-Z][a-z]{2,8}\.?\s*\d{1,2},?\s*20\d{2}|\d{1,2}\s+[A-Z][a-z]+\s+20\d{2})\s*[-–—:]+\s*")
NOT_A_FACT = re.compile(
    r"use of trademarks|registered trademarks? of|important safety information|^\W*warning\b|this document is (?:prepared|for)|"
    r"no reliance should|forward[- ]looking|skip to (?:main )?content|written by|previous previous|next next|all rights reserved", re.I)
PERSON_LINE = re.compile(
    r"^[A-Z][\w’'-]+(?:\s+[A-Z][\w’'.-]+){0,3},?\s+(?:M\.?D\.?|Ph\.?D\.?|HCLD|MBA|EVP|SVP|CEO|CFO|COO|Chief\b|President\b|"
    r"Representative Director|Director\b|Head of\b)")


def _strip_lead(text: str, title: str) -> str:
    s = (text or "").strip()
    for _ in range(4):
        before = s
        s = CHROME.sub("", s)
        s = NAV_RUN.sub("", s).strip()
        t = re.sub(r"\s+", " ", title or "").strip()
        if t and len(t) > 15:
            i = re.sub(r"\s+", " ", s).lower().find(t.lower())
            if 0 <= i <= 300:  # the headline repeated at the top (after menus or a date)
                flat = re.sub(r"\s+", " ", s)
                s = flat[i + len(t):].lstrip(" ™®:-–—")
        s = BYLINE.sub("", s).strip()
        s = SHORT_DATELINE.sub("", s).strip()
        s = PURE_DATE.sub("", s).strip()
        s = LONG_DATELINE.sub("", s).strip()
        s = re.sub(r"^[-–—:,.\s]+", "", s)
        if s == before:
            break
    return s


def _usable(s: str) -> bool:
    words = s.split()
    if len(words) < 6 or NOT_A_FACT.search(s):
        return False
    if re.match(r"^About (?:the |our )?[A-Z0-9]", s):  # the "About the company / product" boilerplate
        return False
    if s[0].islower():  # a line cut out of the middle of a sentence (slides, transcripts)
        return False
    if not re.search(r"[.!?…)\]”\"'’]\s*$", s):  # a slide line that stops mid-sentence
        return False
    if PERSON_LINE.match(s) and len(words) < 25:  # a name with titles, not a fact
        return False
    return True


def clean_brief(title: str, brief: dict | None) -> dict:
    """The summary without page menus, the repeated headline, bylines, datelines, name lines and legal text."""
    brief = brief or {}
    lines = [_strip_lead(x, title) for x in [brief.get("what") or ""] + list(brief.get("points") or [])]
    lines = [x for x in lines if x and _usable(x)]
    out: list[str] = []
    for x in lines:
        if not any(_overlap(x, y) > 0.7 for y in out):
            out.append(x)
    if not out:
        return {"what": "", "points": []}
    return {"what": out[0], "points": out[1:1 + MAX_POINTS]}
