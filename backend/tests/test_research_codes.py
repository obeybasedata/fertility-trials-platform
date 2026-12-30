from app.drugs import _research_code, match_drugs
from app.news_agent import _one_copy_per_release


def test_research_codes_keep_their_numbers():
    assert _research_code("FB-301")[1] == "fb301"
    assert _research_code("FB301 capsule")[1] == "fb301"
    assert _research_code("RPN-002")[0] == "RPN-002"
    assert [d["id"] for d in match_drugs("FB-301")] == ["x-fb301"]


def test_not_research_codes():
    for text in ["Placebo", "Day 3 embryo transfer", "IL-6", "Arm 2", "Omifin 50", "Four 200"]:
        assert _research_code(text) is None


def test_one_copy_per_release():
    a = {"company": "Freya", "date": "2026-05-01", "title": "Freya announces Phase 1", "trial_ids": ["NCT1"], "drug_ids": []}
    b = {"company": "Freya", "date": "2026-05-01", "title": "FREYA ANNOUNCES PHASE 1", "trial_ids": ["NCT1"], "drug_ids": ["x-fb301"],
         "full": [{"t": "text"}]}
    out = _one_copy_per_release([a, b])
    assert len(out) == 1 and out[0]["full"] and out[0]["drug_ids"] == ["x-fb301"]
