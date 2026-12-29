from app.indications import inclusion_indications


def ctgov(criteria: str, conditions=("Infertility",)) -> dict:
    return {"conditions": list(conditions), "raw": {"protocolSection": {"eligibilityModule": {"eligibilityCriteria": criteria}}}}


def terms(trial):
    return [i["term"] for i in inclusion_indications(trial)]


def test_named_groups_in_inclusion_are_indications():
    t = ctgov("Inclusion Criteria:\n\n* Women with PCOS (Rotterdam criteria)\n* Poor responders by the Bologna criteria\n"
              "Exclusion Criteria:\n\n* Endometriosis stage III-IV\n* Hydrosalpinx")
    assert terms(t) == ["Polycystic ovary syndrome", "Poor ovarian response"]
    assert inclusion_indications(t)[0]["quote"] == "Women with PCOS (Rotterdam criteria)"


def test_negated_and_already_listed_terms_are_left_out():
    t = ctgov("Inclusion Criteria:\n\n* No evidence of endometriosis\n* Normal uterine cavity (e.g. no submucous fibroids)\n"
              "* Diagnosis of PCOS", conditions=("Polycystic Ovary Syndrome",))
    assert terms(t) == []


def test_exclusion_sentence_inside_an_inclusion_paragraph():
    t = {"conditions": ["Female infertility"], "raw": {"sections": [{"title": "General", "rows": [[
        "Inclusion/Exclusion criteria",
        "Inclusion criteria: Infertile women diagnosed with polycystic ovary syndrome are included in the study. "
        "Women with endometriosis, hydrosalpinx, and women with BMI over 35 are excluded from the study."]]}]}}
    assert terms(t) == ["Polycystic ovary syndrome"]


def test_listed_indications_for_ivf():
    t = ctgov("Inclusion Criteria:\n* Indication for IVF (tubal factor, male factor, low ovarian reserve, endometriosis, unexplained infertility)")
    assert set(terms(t)) == {"Tubal factor infertility", "Male factor infertility", "Diminished ovarian reserve", "Endometriosis",
                             "Unexplained infertility"}


def test_safety_check_of_another_disease_is_not_fertility():
    from app.relevance import fertility_relevance
    filgotinib = {"title": "Study to Evaluate the Effect of Filgotinib on Semen Parameters in Adult Males With Active Inflammatory Diseases",
                  "conditions": ["Rheumatoid Arthritis", "Psoriatic Arthritis"], "raw": {}}
    ok, why = fertility_relevance(filgotinib)
    assert not ok and "safety check" in why
    protect = {"title": "Evaluation of Metformin Effect on the Fertility of Women Treated With 131I for Thyroid Cancer",
               "conditions": ["Thyroid Cancer"], "raw": {}}
    assert fertility_relevance(protect)[0]
    ivf_step = {"title": "Controlled Ovarian Stimulation in Newly Diagnosed Breast Cancer Patients", "conditions": ["Breast Neoplasm Malignant Female"], "raw": {}}
    assert fertility_relevance(ivf_step)[0]


def test_ivm_meaning_ivermectin_is_not_fertility():
    from app.relevance import fertility_relevance
    assert not fertility_relevance({"title": "IVM Alone vs ALB + IVM Against Onchocerciasis", "conditions": ["Onchocerciasis"], "raw": {}})[0]
