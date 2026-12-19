import asyncio
import time
from types import SimpleNamespace

import httpx

from app import deck_reader as dr
from app import news_agent as na


def make_pdf(pages: list[list[str]], title: str = "") -> bytes:
    """A small text PDF (one list of lines per slide), written by hand so the tests need no PDF library."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        ops = "BT /F1 12 Tf 40 760 Td 16 TL " + " ".join(
            "(" + l.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*" for l in lines) + " ET"
        objs.append(f"<< /Length {len(ops)} >>\nstream\n{ops}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {content} 0 R "
                    f"/Resources << /Font << /F1 3 0 R >> >> >>")
        kids.append(f"{len(objs)} 0 R")
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(kids)} >>"
    objs.append(f"<< /Title ({title}) /CreationDate (D:20261104120000Z) >>")
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, start=1):
        offsets.append(len(out.encode("latin-1")))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out.encode("latin-1"))
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R /Info {len(objs)} 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


def _matchers():
    trials = [{"registry_id": "NCT01234567", "registry": "ClinicalTrials.gov", "sponsor": "Ferring Pharmaceuticals",
               "drug_ids": ["follitropin-delta"], "status": "RECRUITING", "registrations": [{"id": "NCT01234567"}],
               "raw": {"protocolSection": {"identificationModule": {"acronym": "RAINBOW"}}}}]
    drugs = [{"id": "follitropin-delta", "name": "Follitropin delta", "names_seen": ["REKOVELLE®", "FE 999049"],
              "auto": {"alias": {"value": ["Rekovelle"]}}},
             {"id": "progesterone", "name": "Progesterone", "names_seen": []}]
    companies = [{"company": "Ferring", "sponsor_names": ["Ferring Pharmaceuticals"], "trial_ids": []}]
    return na.build_matchers(trials, drugs, companies)


INVESTOR_PAGE = """<html><body><nav><a href="/investors/presentations/">Presentations</a></nav>
<div class="card"><h3>Corporate presentation November 2026</h3><span>4 November 2026</span>
  <a href="/files/2026/ferring-corporate-presentation-nov-2026.pdf">Download PDF</a></div>
<div class="card"><h3>Annual Report 2025</h3><a href="/files/2026/annual-report-2025.pdf">Download PDF</a></div>
<div class="card"><h3>Sustainability Report 2025</h3><a href="/files/2026/sustainability-report-2025.pdf">Download PDF</a></div>
<div class="card"><h3>Investor presentation 2019</h3><span>10 May 2019</span><a href="/files/2019/investor-presentation.pdf">PDF</a></div>
</body></html>"""

PRESENTATIONS_PAGE = """<html><body><ul>
<li><a href="/files/2026/rd-day-slides.pdf">R&amp;D Day slides</a> <time datetime="2026-09-15">15 Sep 2026</time></li>
</ul></body></html>"""

DECK = make_pdf([
    ["Ferring", "Corporate presentation", "November 2026"],
    ["Pipeline", "FE 999049 (follitropin delta)", "Phase 3 RAINBOW", "Topline data expected H2 2027",
     "Progesterone vaginal ring", "Phase 2"],
    ["Our people and culture", "Rekovelle sold in 60 countries"],
    [],  # a slide that is only a picture
], title="Ferring corporate presentation")


def _helpers():
    return SimpleNamespace(get=na._get, parse_date=na.parse_date, describe=na.describe_error,
                           not_allowed=na.NOT_ALLOWED_SOURCE.search, fertility_re=na.FERTILITY_CONTEXT,
                           upcoming_from_text=na.upcoming_from_text)


def test_deck_links_pick_presentations_and_reports_not_other_documents():
    decks, pages = dr.deck_links(INVESTOR_PAGE, "https://ferring.example/investors/", na.parse_date)
    urls = [d["url"] for d in decks]
    assert "https://ferring.example/files/2026/ferring-corporate-presentation-nov-2026.pdf" in urls
    kinds = {d["url"].rsplit("/", 1)[-1]: d["kind"] for d in decks}
    assert kinds["annual-report-2025.pdf"] == "report" and kinds["ferring-corporate-presentation-nov-2026.pdf"] == "presentation"
    assert not any("sustainability" in u for u in urls)
    first = decks[0]
    assert first["date"] == "2026-11-04" and "Corporate presentation" in first["title"] and "PDF" not in first["title"]
    assert pages == ["https://ferring.example/investors/presentations/"]


def test_pdf_text_and_facts_name_phase_and_timing():
    pages, meta = dr.pdf_text(DECK)
    assert meta["total_pages"] == 4 and meta["date"] == "2026-11-04"
    assert "FE 999049" in pages[1]
    facts = dr.deck_facts("Ferring", pages, _matchers(), "2026-11-04", na.FERTILITY_CONTEXT, na.upcoming_from_text)
    pipeline = [f for f in facts if f["page"] == 2]
    assert pipeline, facts
    rek = next(f for f in pipeline if "follitropin-delta" in f["drug_ids"])
    assert rek["phase"] == "Phase 3"
    assert "NCT01234567" in rek["trial_ids"] + rek["related_trial_ids"]
    # A line that only names the brand, with no phase, milestone or date, is not kept.
    assert not any(f["page"] == 3 and f["text"].startswith("Our people") for f in facts)
    # The milestone on the next line is read with the trial name.
    assert any(u["when"].startswith("H2 2027") or "2027" in u["when"] for f in facts for u in f.get("upcoming", [])), facts


def test_company_decks_read_once_and_old_or_large_skipped(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        p = request.url.path
        if p == "/investors/":
            return httpx.Response(200, text=INVESTOR_PAGE)
        if p == "/investors/presentations/":
            return httpx.Response(200, text=PRESENTATIONS_PAGE)
        if p.endswith("ferring-corporate-presentation-nov-2026.pdf"):
            return httpx.Response(200, content=DECK, headers={"content-type": "application/pdf"})
        if p.endswith("rd-day-slides.pdf"):
            return httpx.Response(200, content=b"x" * 10, headers={"content-length": str(dr.MAX_PDF_BYTES + 1)})
        return httpx.Response(404)

    company = {"company": "Ferring", "investor_pages": ["https://ferring.example/investors/"]}
    checked: dict = {}

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dr.read_company_decks(client, company, _matchers(), checked, asyncio.Semaphore(2),
                                               time.monotonic() + 60, _helpers())

    records, status = asyncio.run(go())
    assert status["found"] == 4 and status["read"] == 1  # the annual report link answers 404 here: skipped, tried again later
    assert any("too large" in s["why"] for s in status["skipped"])
    assert not any("2019" in c for c in calls)  # decks older than two years are not downloaded
    deck = records[0]
    assert deck["date"] == "2026-11-04" and deck["pages"] == 4 and deck["image_pages"] == 1
    assert "follitropin-delta" in deck["drug_ids"] and deck["facts"]
    calls.clear()
    records2, _ = asyncio.run(go())
    assert records2 == [] and not any(c.endswith("nov-2026.pdf") for c in calls)  # read once


def test_keep_decks_drops_facts_about_removed_trials_and_drugs():
    deck = {"id": "deck-1", "company": "Ferring", "date": "2026-11-04", "facts": [
        {"page": 2, "text": "FE 999049 Phase 3", "drug_ids": ["follitropin-delta"], "trial_ids": [], "related_trial_ids": ["NCT01234567"]},
        {"page": 3, "text": "Old drug Phase 2", "drug_ids": ["gone"], "trial_ids": [], "related_trial_ids": []}]}
    kept = dr.keep_decks([deck], [], {"NCT01234567"}, {"follitropin-delta"})
    assert len(kept) == 1 and len(kept[0]["facts"]) == 1 and kept[0]["trial_ids"] == ["NCT01234567"]
    assert dr.keep_decks([deck], [], set(), set()) == []


def test_big_company_deck_lines_about_other_diseases_are_not_kept():
    trials = [{"registry_id": "NCT09999999", "registry": "ClinicalTrials.gov", "sponsor": "Ferring Pharmaceuticals",
               "drug_ids": ["follitropin-delta"], "raw": {}}]
    drugs = [{"id": "denosumab", "name": "Denosumab", "names_seen": []}, {"id": "estradiol", "name": "Estradiol", "names_seen": []},
             {"id": "follitropin-delta", "name": "Follitropin delta", "names_seen": []}]
    m = na.build_matchers(trials, drugs, [{"company": "Ferring", "sponsor_names": ["Ferring Pharmaceuticals"], "trial_ids": []}])
    pages = ["Women's health and fertility portfolio\nDenosumab · Musculoskeletal Osteoporosis, Oncology Marketed(Q4 2025)\n"
             "Notes: ER (estrogen receptor), estradiol Phase 3\nEstradiol for luteal phase support · Phase 3 data 2027"]
    facts = dr.deck_facts("Ferring", pages, m, "2026-11-01", na.FERTILITY_CONTEXT, na.upcoming_from_text)
    texts = [f["text"] for f in facts]
    assert not any("Denosumab" in t or t.startswith("Notes") for t in texts), texts
    assert any(t.startswith("Estradiol for luteal phase support") for t in texts), texts


def test_number_in_file_name_is_not_a_date():
    html = '<a href="/app/uploads/1_13_63750920876af_en.pdf">Corporate presentation</a>'
    decks, _ = dr.deck_links(html, "https://x.example/investors/", na.parse_date)
    assert decks[0]["date"] is None


def test_annual_report_is_read_for_pipeline_lines(monkeypatch):
    report = make_pdf([["Annual Report 2025"], ["Chairman's letter", "Revenue grew 8% in 2025"],
                       ["Research and development", "FE 999049 (follitropin delta): Phase 3 RAINBOW results expected 2027"]])
    page = '<a href="/files/2026/annual-report-2025.pdf">Annual Report 2025 (PDF, 6 MB)</a>'

    def handler(request):
        if request.url.path == "/investors/":
            return httpx.Response(200, text=page)
        return httpx.Response(200, content=report)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await dr.read_company_decks(client, {"company": "Ferring", "investor_pages": ["https://ferring.example/investors/"]},
                                               _matchers(), {}, asyncio.Semaphore(2), time.monotonic() + 60, _helpers())
    records, status = asyncio.run(go())
    assert status["read"] == 1 and records[0]["kind"] == "report" and records[0]["title"] == "Annual Report 2025"
    assert [f["page"] for f in records[0]["facts"]] == [3]
