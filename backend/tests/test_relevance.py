from app.relevance import fertility_relevance


def ct(title, conditions=(), summary="", eligibility="", official="", keywords=()):
    return {"title": title, "conditions": list(conditions), "raw": {"protocolSection": {
        "identificationModule": {"briefTitle": title, "officialTitle": official},
        "conditionsModule": {"conditions": list(conditions), "keywords": list(keywords)},
        "descriptionModule": {"briefSummary": summary},
        "eligibilityModule": {"eligibilityCriteria": eligibility}}}}


def test_stage1_keyword_in_title():
    assert fertility_relevance(ct("Letrozole for ovulation induction in PCOS"))[0]


def test_fertility_topic_without_keyword_nct03642665():
    t = ct("Natural Versus Artificial Cycle for Frozen-Thawed Embryo Transfer", ["Embryo Transfer"],
           eligibility="Inclusion Criteria:\n* Women undergoing FET after IVF/ICSI\nExclusion Criteria:\n* donor gametes")
    ok, why = fertility_relevance(t)
    assert ok and "embryo" in why


def test_keyword_only_in_inclusion_criteria_with_fertility_context():
    t = ct("Vitamin D in clomiphene-resistant women", ["Polycystic Ovary Syndrome"],
           summary="Primary outcome: ovulation rate.", eligibility="Inclusion Criteria:\n* Infertility for more than 1 year\nExclusion Criteria:\n* none")
    assert fertility_relevance(t)[0]


def test_keyword_only_in_exclusion_criteria_is_ignored():
    t = ct("Psilocybin with psychotherapy for depression", ["Depression"],
           eligibility="Inclusion Criteria:\n* Adults with depression\nExclusion Criteria:\n* Currently undergoing IVF")
    assert not fertility_relevance(t)[0]


def test_off_topic_titles_are_rejected():
    assert not fertility_relevance(ct("Rectal acetaminophen during oocyte retrieval to reduce postoperative pain"))[0]
    assert not fertility_relevance(ct("Ovulation inhibition with a new contraceptive pill", ["Contraception"]))[0]
    assert not fertility_relevance(ct("Favipiravir and Ebola virus persistence in semen"))[0]
    assert not fertility_relevance(ct("Metformin in poor responders with bone sarcoma"))[0]


def test_ivf_meaning_heart_condition_is_rejected():
    assert not fertility_relevance(ct("The QUEEN-IVF trial", ["Ventricular Fibrillation"]))[0]


def test_contraception_rules_do_not_make_a_trial_about_fertility():
    from app.relevance import fertility_relevance, strip_contraception
    # Wording from real EudraCT records (COPD and asthma trials, December 2026 QC review)
    copd = "o Intrauterine device or intrauterine hormone-releasing system o Male partner sterilization/vasectomy with documentation of azoospermia prior to the female participant's entry into the study"
    assert "azoospermia" not in strip_contraception(copd)
    trial = {"registry": "EudraCT", "title": "A randomized study of an inhaled medicine in COPD", "conditions": ["COPD"],
             "raw": {"fields": [["", "E.3", "Principal inclusion criteria", ["Male participants: a. Vasectomy with documentation of azoospermia. b. Male condom plus partner use of contraception until a cycle of spermatogenesis."]],
                                ["", "E.1.1", "Medical condition", ["COPD"]]]}}
    assert fertility_relevance(trial)[0] is False


def test_long_condition_descriptions_do_not_count_as_naming_infertility():
    from app.relevance import fertility_relevance
    cah = {"registry": "EudraCT", "title": "Phase III study of Chronocort in congenital adrenal hyperplasia",
           "conditions": ["Congenital adrenal hyperplasia (CAH); a disease of the adrenal cortex characterised by cortisol deficiency, "
                          "with clinical manifestations such as obesity, insulin resistance and polycystic ovaries, which may contribute to infertility"],
           "raw": {"fields": []}}
    assert fertility_relevance(cah)[0] is False
    art = {"registry": "EudraCT", "title": "Influence of plasma rich in growth factors instilled in the endometrial cavity",
           "conditions": ["Women in assisted reproduction treatment who receive own or donated embryos and present an endometrial development less than 5 mm despite treatment"],
           "raw": {"fields": []}}
    assert fertility_relevance(art)[0] is True
