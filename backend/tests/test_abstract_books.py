from app import abstract_books as ab
from app import deck_reader as dr
from tests.test_deck_reader import make_pdf

DRUGS = [{"id": "follitropin-delta", "name": "Follitropin delta", "names_seen": ["FE 999049", "REKOVELLE"],
          "auto": {"brand_name": {"value": ["Rekovelle"]}}, "trial_ids": ["NCT01234567"]},
         {"id": "letrozole", "name": "Letrozole", "names_seen": [], "trial_ids": ["NCT07654321"]},
         {"id": "x-placebo", "name": "Placebo", "generic": True}]
TRIALS = [{"registry_id": "NCT01234567"}, {"registry_id": "NCT07654321"}]

BOOK = make_pdf([
    ["Human Reproduction, Volume 41, Supplement 1", "Contents", "O-001 Opening lecture ..... 3"],
    ["O-001 Individualised dosing with follitropin delta in poor responders",
     "A. Smith1, B. Jones2", "1University Hospital",
     "Study question: Does individualised follitropin delta dosing improve oocyte yield in poor responders?",
     "Main results and the role of chance: Mean oocytes retrieved were 6.1 vs 4.8 (p=0.02) in 412 women.",
     "Other results follow here with more detail about the cohort and the outcomes measured over time."],
    ["P-123 Endometrial scratching before IVF",
     "C. Brown1", "Study question: Does scratching help?",
     "Main results and the role of chance: No difference in live birth rate between groups in 300 couples.",
     "A second sentence that adds some more detail to make this a full abstract of normal length for a book."],
    ["P-124 Letrozole ovulation induction in PCOS (NCT07654321)",
     "D. Green1, E. White2", "Objective: To compare letrozole and clomiphene.",
     "Results: Ovulation occurred in 78% with letrozole versus 61% with clomiphene. Live births were higher.",
     "Further text describing secondary outcomes and safety in sufficient length for the abstract body."],
])


def test_book_is_split_into_abstracts_and_only_matching_ones_kept():
    pages, _ = dr.pdf_text(BOOK)
    abstracts = ab.split_abstracts(pages)
    assert [a["code"] for a in abstracts] == ["O-001", "P-123", "P-124"]  # the contents line is not an abstract
    assert abstracts[0]["title"] == "Individualised dosing with follitropin delta in poor responders" and abstracts[0]["page"] == 2
    rows = ab.match_abstracts(abstracts, DRUGS, TRIALS, "ESHRE 2026", "https://example.org/book.pdf")
    assert [r["code"] for r in rows] == ["O-001", "P-124"]
    first, second = rows
    assert first["drugs"] == "Follitropin delta" and first["url"] == "https://example.org/book.pdf#page=2"
    assert first["finding"].startswith("Mean oocytes retrieved were 6.1 vs 4.8") and len(first["finding"]) <= ab.FINDING_MAX
    assert second["trial"] == "NCT07654321" and second["drugs"] == "Letrozole"
    assert second["finding"].startswith("Ovulation occurred in 78%")


def test_book_rows_reach_the_abstracts_export(tmp_path, monkeypatch):
    from app import abstracts
    monkeypatch.setattr(ab, "EXTRACTS_FILE", tmp_path / "extracts.json")
    monkeypatch.setattr(abstracts, "SOURCE", tmp_path / "none.json")
    ex = {"books": {"u": ab.read_book(BOOK, DRUGS, TRIALS, "ESHRE 2026", "https://example.org/book.pdf")}}
    ab.save_extracts(ex)
    out = abstracts.build_abstracts(DRUGS, TRIALS, fetch=False)
    assert out["meetings"] == ["ESHRE 2026"]
    rows = {r["code"]: r for r in out["abstracts"]}
    assert rows["O-001"]["drug_ids"] == ["follitropin-delta"] and rows["O-001"]["source"] == "abstract book"
    assert rows["P-124"]["trial_ids"] == ["NCT07654321"]
