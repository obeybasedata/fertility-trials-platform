"""Conference abstracts (ESHRE, ASRM and other meetings) linked to the drug profiles.

Abstract books are published in journal supplements, so there is no open feed to read them from.
They are curated in backend/data/conference_abstracts.json (one entry per abstract, filled from
the import sheet) and published to frontend/public/data/abstracts.json with each abstract linked
to the drugs and trials it names.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SOURCE = BACKEND / "data" / "conference_abstracts.json"
FIELDS = ["meeting", "code", "title", "stage", "trial", "program", "sponsor", "population", "finding", "drugs", "url", "source"]
TRIAL_ID = re.compile(r"\bNCT\d{8}\b|\b(?:19|20)\d{2}-\d{6}-\d{2}(?:-\d{2})?\b|\bISRCTN\d{8}\b|\bACTRN\d{14}\b|"
                      r"\bIRCT\d{8,}N\d+\b|\bChiCTR[-A-Z]*\d{6,}\b|\bCTRI/\d{4}/\d{2,3}/\d{6}\b", re.I)


def _names(d: dict) -> set[str]:
    names = {d["name"].lower()}
    for k in ("alias", "brand_name"):
        v = ((d.get("auto") or {}).get(k) or {}).get("value")
        for n in (v if isinstance(v, list) else [v] if v else []):
            if len(str(n)) >= 4:
                names.add(str(n).lower())
    return names


def build_abstracts(drugs: list[dict], trials: list[dict], fetch: bool = False) -> dict:
    try:
        rows = json.loads(SOURCE.read_text(encoding="utf-8")).get("abstracts", [])
    except (OSError, ValueError):
        rows = []
    try:  # abstracts found in conference abstract books (PDF), see abstract_books.py
        from app.abstract_books import book_rows, read_listed_books
        sheet = {(str(r.get("meeting", "")).lower(), str(r.get("code", "")).upper()) for r in rows}
        rows = rows + [r for r in book_rows(read_listed_books(drugs, trials, fetch))
                       if (r["meeting"].lower(), r["code"].upper()) not in sheet]  # a hand-filled row wins
    except Exception as exc:  # noqa: BLE001 - the books never stop the export
        print(f"Abstract books could not be read: {type(exc).__name__}: {exc}")
    by_name: dict[str, str] = {}
    for d in drugs:
        if d.get("generic"):
            continue
        for n in _names(d):
            by_name.setdefault(n, d["id"])
    trial_ids = {t["registry_id"].upper() for t in trials}
    out = []
    for i, r in enumerate(rows):
        row = {k: str(r.get(k) or "").strip() for k in FIELDS}
        listed = [x.strip().lower() for x in re.split(r"[;,]", row["drugs"]) if x.strip()]
        ids = sorted({by_name[n] for n in listed if n in by_name})
        if not ids:  # no drug column: look for drug names in the title
            text = f" {row['title']} {row['program']} ".lower()
            ids = sorted({did for n, did in by_name.items() if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", text)})
        trials_named = sorted({m.upper() for m in TRIAL_ID.findall(f"{row['trial']} {row['title']}")} & trial_ids)
        out.append({**row, "id": f"a{i}", "drug_ids": ids, "trial_ids": trials_named,
                    "unmatched_drugs": [n for n in listed if n not in by_name]})
    meetings = sorted({r["meeting"] for r in out if r["meeting"]})
    return {"meetings": meetings, "abstracts": out}
