import re

from app.programmes import build, mentions_from_text, unregistered_results


def matchers(trials=()):
    rx = lambda t: re.compile(r"(?<![\w-])" + re.escape(t) + r"(?![\w-])", re.I)
    return {"trial_index": {"NCT06993155": {"registry_id": "NCT06993155"}}, "acronyms": {"NORDIC": {"2025-524896-22-00"}},
            "by_company": {"ReproNovo": {"trials": {"2025-524896-22-00", "NCT06993155"}}},
            "drug_terms": {"nolasiban": [(rx("nolasiban"), "nolasiban", False)], "leflutrozole": [(rx("leflutrozole"), "leflutrozole", False)],
                           "follitropin-alfa": [(rx("follitropin alfa"), "follitropin alfa", False)]},
            "trial_drugs": {"NCT06993155": ["leflutrozole"], "2025-524896-22-00": ["nolasiban"]},
            "trial_programme": {}, "drug_names": {"nolasiban": "Nolasiban", "leflutrozole": "Leflutrozole", "follitropin-alfa": "Follitropin alfa"}}


SRC = {"url": "https://x/1", "title": "ReproNovo announces first participant dosed in NORDIC Phase 2 trial of RPN-002", "date": "2026-07-06"}


def test_codes_trials_and_drugs_are_kept_apart():
    text = ("ReproNovo today announced that the first participant has been dosed in its EU Phase 2 trial of RPN-002 in women undergoing IVF. "
            "RPN-001 (leflutrozole) is being evaluated in a U.S. Phase 2 trial in men with low sperm count (NCT06993155), and "
            "RPN-002 (nolasiban) is being evaluated in an EU Phase 2 trial for embryo implantation.")
    ms = mentions_from_text("ReproNovo", text, SRC, matchers())
    by = {}
    for x in ms:
        by.setdefault(x["programme"], set()).update(x["drug_ids"])
    assert by["RPN-002"] == {"nolasiban"} and by["RPN-001"] == {"leflutrozole"}
    first = next(x for x in ms if x["milestone"] == "First patient dosed")
    assert first["programme"] == "RPN-002" and first["phase"] == "Phase 2"


def test_undisclosed_class_and_unregistered_results():
    src = {"url": "https://x/2", "title": "Acme reports positive Phase 2 data", "date": "2026-05-01"}
    text = ("Acme today reported that its oral fertility candidate met the primary endpoint in a Phase 2 study in women undergoing IVF, "
            "with a higher clinical pregnancy rate than placebo. The company plans a Phase 3 trial in 2027.")
    ms = mentions_from_text("Acme", text, src, matchers())
    assert ms and all(x["programme"] == "Undisclosed class – Acme" for x in ms)
    assert ms[0]["results"] and not ms[0]["trial_ids"]
    assert not ms[1]["results"] and ms[1]["milestone"] == "Planned"
    # results without a trial ID, for a known drug, are listed for the drug page
    text2 = "Phase 2 results showed follitropin alfa achieved a higher ongoing pregnancy rate in poor responders undergoing IVF."
    progs = build([], mentions_from_text("Acme", text2, src, matchers()), trials=[], drugs=[{"id": "follitropin-alfa", "name": "Follitropin alfa"}])
    rows = unregistered_results(progs, "follitropin-alfa")
    assert len(rows) == 1 and rows[0]["company"] == "Acme"


def test_noise_and_other_diseases_are_left_out():
    text = ("“We are thrilled to start this Phase 2 study in IVF patients,” said the CEO. "
            "About Acme: Acme develops fertility medicines in Phase 2 trials. "
            "The Phase 3 trial of our osteoporosis drug enrolled its first patient.")
    assert mentions_from_text("Acme", text, {"url": "u", "title": "t", "date": None}, matchers()) == []


def test_menopausal_gonadotropin_is_not_menopause():
    text = "Granata Bio is celebrating the first live birth in its Phase III study of Human Menopausal Gonadotropin in women undergoing IVF."
    ms = mentions_from_text("Granata Bio", text, {"url": "u", "title": "First live birth", "date": "2026-12-18"}, matchers())
    assert ms and ms[0]["milestone"] == "Results"


def test_slide_lines_stand_alone():
    slide = ("OXO-001 Implantation failure Phase 2 completed, positive topline results Q3 2026\n"
             "Undisclosed oral fertility programme in Phase 1 for IVF patients, first-in-human start planned 2027\n"
             "Ryeqo uterine fibroids / endometriosis Phase 3")
    ms = mentions_from_text("Richter", slide, {"url": "u", "title": "Deck", "date": "2026-11-10", "kind": "presentation", "page": 19}, matchers())
    assert [x["programme"] for x in ms] == ["OXO-001", "Undisclosed class – Richter"]
    assert ms[0]["results"] and ms[1]["milestone"] == "Planned"


def test_drug_only_news_needs_fertility_wording():
    from app.news_agent import _fertility_near_drug
    assert not _fertility_near_drug("Q3 2026 results slides", "Dexamethasone sales grew 4% in the quarter.", ["dexamethasone"])
    assert _fertility_near_drug("Agreement for Ganirelix", "The company, focused on infertility, will promote Ganirelix to fertility clinics.", ["Ganirelix"])
    assert _fertility_near_drug("J.P. Morgan presentation", "Pipeline update.", ["SHR7280"])


def test_guideline_and_literature_articles_are_not_programmes():
    blog = ("Subclinical hypothyroidism and fertility before pregnancy. The study detected no statistically significant difference in live births. "
            "Randomized trials have yet to establish whether starting LT4 before conception improves live birth rates in women with persistent mild SCH. "
            "ASRM Practice Committee. Fertil Steril. 2024;121(5):765-782. Walter et al. Hum Fertil 2026. https://doi.org/10.1177/1050725626")
    assert mentions_from_text("Lo.Li. Pharma", blog, {"url": "u", "title": "Subclinical hypothyroidism and fertility", "date": "2026-12-12"}, matchers()) == []
    # saved mentions from such an article are dropped at the next publish
    saved = [{"id": "p-x", "company": "Lo.Li. Pharma", "name": "Undisclosed class – Lo.Li. Pharma", "undisclosed": True, "mentions": [
        {"text": "The study detected no statistically significant difference in live births.", "url": "u", "drug_ids": [], "trial_ids": [], "results": True},
        {"text": "Randomized trials have yet to establish whether starting LT4 before conception improves live birth rates.", "url": "u", "drug_ids": [], "trial_ids": []}]}]
    assert build(saved, [], trials=[], drugs=[]) == []


def test_unnamed_programme_needs_the_company():
    text = "A Phase 2 trial in women undergoing IVF showed a higher clinical pregnancy rate."
    assert mentions_from_text("Acme", text, {"url": "u", "title": "t", "date": None}, matchers()) == []
