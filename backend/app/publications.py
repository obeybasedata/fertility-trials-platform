"""PubMed publications for each drug profile, from NCBI E-utilities.

For every drug the agent counts the papers that name it (or its other names) in the title or
abstract, counts those that are also about fertility, and keeps the newest fertility papers with
their journal, date and DOI. Results go to frontend/public/data/publications.json, which is also
the cache: a drug is looked up again once its entry is a week old, so a normal night only asks
PubMed about a few dozen drugs. NCBI allows 3 requests a second without an API key; the agent
stays under that. Set NCBI_API_KEY to allow 10 a second.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx

BACKEND = Path(__file__).resolve().parents[1]
PUBLIC_DATA = BACKEND.parent / "frontend" / "public" / "data"
PUB_FILE = PUBLIC_DATA / "publications.json"       # counts and queries per drug (small: loaded by every page)
PUB_DIR = PUBLIC_DATA / "publications"              # papers, one file per drug (loaded by that drug's page)
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
REFRESH_DAYS = 7
MAX_DRUGS_PER_RUN = 200
KEEP = 50  # newest fertility papers kept per drug

FERTILITY_CLAUSE = (
    '(infertil*[tiab] OR subfertil*[tiab] OR fertility[tiab] OR IVF[tiab] OR ICSI[tiab] OR "in vitro fertili*"[tiab] '
    'OR "assisted reproduct*"[tiab] OR "ovulation induction"[tiab] OR "ovarian stimulation"[tiab] OR "embryo transfer"[tiab] '
    'OR "intrauterine insemination"[tiab] OR "luteal phase"[tiab] OR "live birth*"[tiab] OR "polycystic ovar*"[tiab] '
    'OR oocyte*[tiab] OR "recurrent miscarriage"[tiab] OR "recurrent implantation"[tiab] OR "Infertility"[mh] '
    'OR "Reproductive Techniques, Assisted"[mh])'
)
GENERIC = {"placebo", "saline", "vitamin", "hormone", "hormones", "oral", "gel", "tablet", "injection", "standard",
           "control", "drug", "treatment", "supplement", "fsh", "lh", "hcg", "art"}


def names_for(drug: dict) -> list[str]:
    """The drug's name plus its distinctive other names, for a PubMed query."""
    names = [drug["name"]]
    auto = drug.get("auto") or {}
    research = ((drug.get("research") or {}).get("fields") or {})
    for v in [research.get("inn"), (auto.get("alias") or {}).get("value"), (auto.get("brand_name") or {}).get("value")]:
        if isinstance(v, list):
            names += v
        elif isinstance(v, str):
            names += re.split(r"[;,]", v)
    out, seen = [], set()
    for n in names:
        n = re.sub(r"\(.*?\)|®|™", " ", str(n))
        n = re.sub(r"\s+", " ", n).strip(" .-")
        key = n.lower()
        if len(n) < 4 or key in seen or key in GENERIC or len(n.split()) > 4 or '"' in n:
            continue
        if re.search(r"\b(component of|co-pack|kit)\b", key):
            continue
        seen.add(key)
        out.append(n)
    return out[:10]


def query_for(drug: dict) -> str:
    return "(" + " OR ".join(f'"{n}"[tiab]' for n in names_for(drug)) + ")"


def _paper(u: dict) -> dict:
    ids = {a.get("idtype"): a.get("value") for a in u.get("articleids") or []}
    authors = [a.get("name") for a in u.get("authors") or [] if a.get("authtype", "Author") == "Author" and a.get("name")]
    types = [t for t in u.get("pubtype") or [] if t not in ("Journal Article",)]
    label = {"Randomized Controlled Trial": "RCT", "Meta-Analysis": "Meta-analysis", "Systematic Review": "Systematic review",
             "Review": "Review", "Case Reports": "Case report", "Clinical Trial": "Clinical trial", "Practice Guideline": "Guideline",
             "Guideline": "Guideline", "Observational Study": "Observational"}
    return {
        "pmid": u.get("uid"),
        "title": re.sub(r"\s+", " ", u.get("title") or "").strip(),
        "authors": authors[:3] + (["et al."] if len(authors) > 3 else []),
        "journal": u.get("fulljournalname") or u.get("source") or "",
        "date": u.get("pubdate") or "",
        "sort": (u.get("sortpubdate") or "")[:10].replace("/", "-"),
        "doi": ids.get("doi"),
        "types": sorted({label[t] for t in types if t in label}),
    }


class PubMed:
    def __init__(self, client: httpx.AsyncClient, api_key: str | None = None):
        self.client, self.api_key = client, api_key
        self.gap = 0.12 if api_key else 0.36
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def _get(self, path: str, params: dict) -> dict:
        params = {**params, "retmode": "json", "tool": "fertility-trials-tracker"}
        if self.api_key:
            params["api_key"] = self.api_key
        for attempt in range(3):
            async with self._lock:  # NCBI rate limit: one request at a time, spaced out
                loop = asyncio.get_running_loop()
                wait = self._last + self.gap - loop.time()
                if wait > 0:
                    await asyncio.sleep(wait)
                self._last = loop.time()
                try:
                    r = await self.client.get(f"{EUTILS}/{path}", params=params)
                except httpx.HTTPError:
                    r = None
            if r is not None and r.status_code == 200:
                return r.json()
            await asyncio.sleep(2 * (attempt + 1))  # 429 or a network hiccup: back off and retry
        raise RuntimeError(f"PubMed did not answer ({path})")

    async def search(self, term: str, retmax: int = 0) -> tuple[int, list[str]]:
        j = await self._get("esearch.fcgi", {"db": "pubmed", "term": term, "retmax": retmax, "sort": "pub_date"})
        res = j.get("esearchresult") or {}
        return int(res.get("count") or 0), list(res.get("idlist") or [])

    async def summaries(self, ids: list[str]) -> list[dict]:
        if not ids:
            return []
        j = await self._get("esummary.fcgi", {"db": "pubmed", "id": ",".join(ids)})
        result = j.get("result") or {}
        return [_paper(result[u]) for u in result.get("uids") or [] if u in result]


async def lookup(pm: PubMed, drug: dict) -> dict:
    q = query_for(drug)
    q_fert = f"{q} AND {FERTILITY_CLAUSE}"
    count_all, _ = await pm.search(q)
    count_fert, ids = await pm.search(q_fert, retmax=KEEP)
    papers = await pm.summaries(ids)
    return {"checked": date.today().isoformat(), "names": names_for(drug), "count_all": count_all,
            "count_fertility": count_fert, "query_all": q, "query_fertility": q_fert, "papers": papers}


def _load() -> dict:
    try:
        data = json.loads(PUB_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    for did, e in (data.get("drugs") or {}).items():
        if "papers" not in e:
            try:
                e["papers"] = json.loads((PUB_DIR / f"{did}.json").read_text(encoding="utf-8")).get("papers", [])
            except (OSError, ValueError):
                e["papers"] = []
    return data


async def run_publications(drugs: list[dict], transport=None) -> dict:
    prev = _load()
    entries: dict = dict(prev.get("drugs") or {})
    stale_before = (date.today() - timedelta(days=REFRESH_DAYS)).isoformat()
    wanted = [d for d in drugs if not d.get("generic") and d.get("trial_ids")]
    # never looked up first, then the oldest look-ups; names that changed count as never looked up
    def due(d):
        e = entries.get(d["id"])
        return e is None or e.get("names") != names_for(d) or e.get("checked", "") < stale_before
    todo = sorted([d for d in wanted if due(d)], key=lambda d: (d["id"] in entries, (entries.get(d["id"]) or {}).get("checked", "")))
    todo = todo[:MAX_DRUGS_PER_RUN]
    started = datetime.now(timezone.utc)
    errors, done = [], 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0), transport=transport,
                                 headers={"User-Agent": "fertility-trials-tracker (GitHub Actions)"}) as client:
        pm = PubMed(client, os.getenv("NCBI_API_KEY") or None)
        for d in todo:
            try:
                entries[d["id"]] = await lookup(pm, d)
                done += 1
            except Exception as exc:  # keep last week's entry when PubMed is unavailable
                errors.append(f"{d['id']}: {exc}")
                if len(errors) >= 5 and done == 0:
                    break  # PubMed is down: stop early, try again tomorrow
    valid = {d["id"] for d in wanted}
    entries = {k: v for k, v in entries.items() if k in valid}
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run": {"started_at": started.isoformat(timespec="seconds"), "looked_up": done, "due": len(todo),
                "errors": len(errors), "first_errors": errors[:5], "drugs": len(entries)},
        "drugs": entries,
    }
    PUB_DIR.mkdir(parents=True, exist_ok=True)
    for did, e in entries.items():
        (PUB_DIR / f"{did}.json").write_text(json.dumps({"drug_id": did, "papers": e.get("papers", [])}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for old in PUB_DIR.glob("*.json"):
        if old.stem not in entries:
            old.unlink()
    index = {**payload, "drugs": {k: {kk: vv for kk, vv in v.items() if kk != "papers"} for k, v in entries.items()}}
    PUB_FILE.write_text(json.dumps(index, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Publications: {done} of {len(todo)} due drugs looked up on PubMed, {len(errors)} errors, {len(entries)} drugs on file.")
    return payload


# ---------------------------------------------------------------------------------------------------
# Papers about each trial. PubMed stores the registry numbers a paper reports (ClinicalTrials.gov,
# ISRCTN, ANZCTR, EudraCT, ChiCTR, CTRI …) in its "secondary source ID" field, searched with [si], so
# a trial's own result papers are found by its numbers, not by guessing from the title.
# ---------------------------------------------------------------------------------------------------
TRIAL_PAPERS_FILE = PUBLIC_DATA / "trial_papers.json"
MAX_TRIALS_PER_RUN = 250
_SI_ID = re.compile(r"^(NCT\d{8}|ISRCTN\d{8}|ACTRN\d{14}|\d{4}-\d{6}-\d{2}|IRCT\d{8,}N\d+|ChiCTR[-A-Z]*\d{6,}|CTRI/\d{4}/\d{2,3}/\d{6})$")


def trial_query(trial: dict) -> str | None:
    """PubMed query for one combined trial: every registry number it is known by, as [si]."""
    ids = [trial.get("registry_id", "")] + [r.get("id", "") for r in trial.get("registrations") or []]
    ids = [i for i in dict.fromkeys(ids) if i and _SI_ID.match(i)]
    return " OR ".join(f'"{i}"[si]' for i in ids) or None


async def run_trial_papers(trials: list[dict], transport=None) -> dict:
    try:
        prev = json.loads(TRIAL_PAPERS_FILE.read_text(encoding="utf-8")).get("trials") or {}
    except (OSError, ValueError):
        prev = {}
    primaries = [t for t in trials if t.get("is_primary") is not False]
    stale_before = (date.today() - timedelta(days=REFRESH_DAYS)).isoformat()
    queries = {t["registry_id"]: q for t in primaries if (q := trial_query(t))}
    todo = [rid for rid, q in queries.items() if rid not in prev or prev[rid].get("query") != q or prev[rid].get("checked", "") < stale_before]
    todo.sort(key=lambda rid: (rid in prev, (prev.get(rid) or {}).get("checked", "")))
    todo = todo[:MAX_TRIALS_PER_RUN]
    errors, done = [], 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(30.0), transport=transport,
                                 headers={"User-Agent": "fertility-trials-tracker (GitHub Actions)"}) as client:
        pm = PubMed(client, os.getenv("NCBI_API_KEY") or None)
        for rid in todo:
            try:
                count, ids = await pm.search(queries[rid], retmax=20)
                prev[rid] = {"checked": date.today().isoformat(), "query": queries[rid], "count": count,
                             "papers": await pm.summaries(ids) if ids else []}
                done += 1
            except Exception as exc:  # noqa: BLE001 - keep the previous entry
                errors.append(f"{rid}: {exc}")
                if len(errors) >= 5 and done == 0:
                    break
    keep = {rid: v for rid, v in prev.items() if rid in queries}
    full = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "run": {"looked_up": done, "due": len(todo), "errors": len(errors)}, "trials": keep}
    TRIAL_PAPERS_FILE.write_text(json.dumps(full, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Trial papers: {done} of {len(todo)} due trials looked up, {sum(1 for v in keep.values() if v.get('papers'))} trials with papers.")
    return full


def main() -> None:
    drugs = json.loads((PUBLIC_DATA / "drugs.json").read_text(encoding="utf-8"))
    asyncio.run(run_publications(drugs))


if __name__ == "__main__":
    main()
