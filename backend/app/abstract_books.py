"""Conference abstract books (PDF): find the abstracts that name a tracked drug or trial.

ESHRE, ASRM and most other meetings publish all their abstracts as one long PDF (a journal supplement or
a book on the society's site). This module reads such a PDF, splits it into abstracts by their codes
(O-001, P-123, PO-45 …) and keeps only those that name a drug or trial in the database: the meeting, the
code, the title, the page, one sentence of the results, and a link to the PDF at that page. The PDF itself
is never stored or republished.

Two ways in:
  1. backend/data/abstract_books.json lists books that may be read automatically (a public PDF link and
     the meeting). Each new link is read once by the nightly job.
  2. A book the team downloaded under its own access is read on a computer with
         python -m app.abstract_books "ESHRE 2026 abstracts.pdf" --meeting "ESHRE 2026" --link <page where it is published>
     which adds the matches to the same file the website reads (frontend/public/data/abstract_book_extracts.json);
     commit that file, not the PDF.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
BOOKS_FILE = BACKEND / "data" / "abstract_books.json"
EXTRACTS_FILE = BACKEND.parent / "frontend" / "public" / "data" / "abstract_book_extracts.json"
RULES_VERSION = 1
MAX_BOOK_BYTES = 150 * 1024 * 1024
MAX_BOOK_PAGES = 3000
FINDING_MAX = 260

# An abstract starts with its code at the beginning of a line: O-001, P-123, PO-045, OC-12, SO-3, P-1234A …
CODE = re.compile(r"^\s*((?:O|P|PO|OP|SO|SP|OC|FC|EP|PP|IO|OR|PR|SIG)[-–‐]\s?\d{1,4}[A-Z]?)\b\s*[:.\-–]?\s*(.*)$")
AUTHORS = re.compile(r"(?:\b[A-Z]\.\s?(?:[A-Z]\.\s?)?[A-Z][a-zà-ÿ'’-]+\d*[,*]?\s*){2,}|\b[A-Z][a-zà-ÿ]+\s[A-Z]\d")
SECTION = re.compile(r"^\s*(study question|summary answer|what is known already|study design|participants/materials|"
                     r"main results|objective|design|materials and methods?|results?|conclusions?|background|introduction|"
                     r"methods?)\s*[:.]", re.I)
RESULTS = re.compile(r"(?:main results(?: and the role of chance)?|results?|summary answer)\s*[:.]\s*(.+)", re.I | re.S)
TRIAL_ID = re.compile(r"\bNCT\d{8}\b|\b(?:19|20)\d{2}-\d{6}-\d{2}(?:-\d{2})?\b|\bISRCTN\d{8}\b|\bACTRN\d{14}\b|"
                      r"\bIRCT\d{8,}N\d+\b|\bChiCTR[-A-Z]*\d{6,}\b|\bCTRI/\d{4}/\d{2,3}/\d{6}\b", re.I)


def split_abstracts(pages: list[str]) -> list[dict]:
    """[{"code", "title", "page", "text"}] in book order."""
    out: list[dict] = []
    cur = None
    for n, page in enumerate(pages, start=1):
        for line in page.splitlines():
            m = CODE.match(line)
            if m and (m.group(2) or "").strip()[:1].isupper() or (m and not m.group(2)):
                if cur:
                    out.append(cur)
                cur = {"code": m.group(1).replace("–", "-").replace("‐", "-").replace(" ", ""), "page": n,
                       "lines": [m.group(2).strip()] if m.group(2) else []}
            elif cur is not None:
                cur["lines"].append(line.strip())
    if cur:
        out.append(cur)
    result = []
    for a in out:
        lines = [l for l in a.pop("lines") if l]
        title_parts = []
        for l in lines[:4]:
            if SECTION.match(l) or AUTHORS.search(l) or re.match(r"^\d", l):
                break
            title_parts.append(l)
        title = " ".join(title_parts)[:250].strip()
        text = "\n".join(lines)
        if len(title) >= 10 and len(text) >= 200:  # an index entry or a heading is not an abstract
            result.append({**a, "title": title, "text": text})
    return result


def _finding(text: str) -> str:
    m = RESULTS.search(text)
    body = " ".join((m.group(1) if m else text).split())
    sentence = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", body, maxsplit=1)[0]
    return sentence if len(sentence) <= FINDING_MAX else sentence[:FINDING_MAX - 1].rsplit(" ", 1)[0] + "…"


def drug_name_index(drugs: list[dict]) -> dict[str, str]:
    """{lower-case name, brand or research code: drug id} for the profiled (non-generic-class) drugs."""
    from app.abstracts import _names
    out: dict[str, str] = {}
    for d in drugs:
        if d.get("generic") or d.get("uncatalogued") and not d.get("trial_ids"):
            continue
        for n in _names(d) | {x.lower() for x in (d.get("names_seen") or []) if re.search(r"\d", x) and len(x) >= 5}:
            out.setdefault(n, d["id"])
    return out


def match_abstracts(abstracts: list[dict], drugs: list[dict], trials: list[dict], meeting: str, link: str) -> list[dict]:
    names = drug_name_index(drugs)
    pattern = re.compile(r"(?<![\w-])(" + "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True)) + r")(?![\w-])", re.I) if names else None
    trial_ids = {t["registry_id"].upper() for t in trials}
    out = []
    for a in abstracts:
        body = f"{a['title']}\n{a['text']}"
        found = {names[m.group(1).lower()] for m in pattern.finditer(body)} if pattern else set()
        tids = sorted({x.upper() for x in TRIAL_ID.findall(body)} & trial_ids)
        if not found and not tids:
            continue
        by_id = {d["id"]: d["name"] for d in drugs}
        out.append({
            "meeting": meeting, "code": a["code"], "title": a["title"], "page": a["page"],
            "drugs": "; ".join(sorted(by_id.get(i, i) for i in found)), "trial": " ".join(tids),
            "finding": _finding(a["text"]), "url": f"{link}#page={a['page']}" if link else "",
            "source": "abstract book",
        })
    return out


def read_book(data: bytes, drugs: list[dict], trials: list[dict], meeting: str, link: str) -> dict:
    from app.deck_reader import pdf_text
    pages, meta = pdf_text(data, MAX_BOOK_PAGES)
    abstracts = split_abstracts(pages)
    return {"meeting": meeting, "link": link, "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "rules": RULES_VERSION, "pages": meta.get("total_pages", len(pages)), "abstracts_in_book": len(abstracts),
            "abstracts": match_abstracts(abstracts, drugs, trials, meeting, link)}


def load_extracts() -> dict:
    try:
        return json.loads(EXTRACTS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"books": {}}


def save_extracts(ex: dict) -> None:
    EXTRACTS_FILE.write_text(json.dumps(ex, ensure_ascii=False, indent=1), encoding="utf-8")


def read_listed_books(drugs: list[dict], trials: list[dict], fetch: bool) -> dict:
    """Reads each book in abstract_books.json once (and again when the rules change). Never stops the export."""
    ex = load_extracts()
    if not fetch:
        return ex
    try:
        books = json.loads(BOOKS_FILE.read_text(encoding="utf-8")).get("books") or []
    except (OSError, ValueError):
        books = []
    import httpx
    for b in books:
        url, meeting = (b.get("url") or "").strip(), (b.get("meeting") or "").strip()
        done = ex["books"].get(url)
        if not url or not meeting or (done and done.get("rules") == RULES_VERSION and not done.get("error")):
            continue
        try:
            with httpx.stream("GET", url, follow_redirects=True, timeout=180,
                              headers={"User-Agent": "FertilityTrialsPlatform/1.0 (abstract book reader)"}) as r:
                r.raise_for_status()
                chunks, total = [], 0
                for chunk in r.iter_bytes():
                    total += len(chunk)
                    if total > MAX_BOOK_BYTES:
                        raise ValueError("too large")
                    chunks.append(chunk)
            data = b"".join(chunks)
            if not data.lstrip()[:5].startswith(b"%PDF"):
                raise ValueError("not a PDF")
            ex["books"][url] = read_book(data, drugs, trials, meeting, b.get("link") or url)
            print(f"Abstract book {meeting}: {ex['books'][url]['abstracts_in_book']} abstracts, "
                  f"{len(ex['books'][url]['abstracts'])} name a tracked drug or trial")
        except Exception as exc:  # noqa: BLE001 - one book never stops the export
            ex["books"][url] = {"meeting": meeting, "link": url, "error": f"{type(exc).__name__}: {exc}"[:200],
                                "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "abstracts": []}
    save_extracts(ex)
    return ex


def book_rows(ex: dict) -> list[dict]:
    return [a for b in (ex.get("books") or {}).values() for a in b.get("abstracts") or []]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Add the abstracts of a conference abstract book (PDF) that name tracked drugs or trials.")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--meeting", required=True, help='e.g. "ESHRE 2026"')
    ap.add_argument("--link", default="", help="the public page or PDF link where the book is published")
    args = ap.parse_args(argv)
    public = BACKEND.parent / "frontend" / "public" / "data"
    drugs = json.loads((public / "drugs.json").read_text(encoding="utf-8"))
    trials = json.loads((public / "trials.json").read_text(encoding="utf-8"))
    data = args.pdf.read_bytes()
    key = args.link or "file:" + hashlib.sha1(data).hexdigest()[:16]
    ex = load_extracts()
    ex["books"][key] = read_book(data, drugs, trials, args.meeting, args.link)
    save_extracts(ex)
    b = ex["books"][key]
    print(f"{args.meeting}: {b['pages']} pages, {b['abstracts_in_book']} abstracts, {len(b['abstracts'])} name a tracked drug or trial.")
    print(f"Saved to {EXTRACTS_FILE.relative_to(BACKEND.parent)} - commit that file (not the PDF).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
