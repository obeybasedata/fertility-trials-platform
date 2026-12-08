from app.drugs import match_intervention


def _trial(arms):
    return {"raw": {"protocolSection": {"armsInterventionsModule": {"armGroups": arms}}}}


def test_gel_named_only_in_arm_label_is_matched():
    # NCT07669584: the intervention is "Intravaginal gel"; the drug is named only in the arm label.
    trial = _trial([
        {"label": "Gel PKB171 200 mg (equivalent to 4% pentoxiphylline)", "type": "EXPERIMENTAL", "interventionNames": ["Drug: Intravaginal gel"]},
        {"label": "Gel PKB171 placebo", "type": "PLACEBO_COMPARATOR", "interventionNames": ["Drug: Vaginal Gel with Applicator"]},
    ])
    active = {"name": "Intravaginal gel", "other_names": ["PKB171 200 mg"], "type": "DRUG"}
    placebo = {"name": "Vaginal Gel with Applicator", "other_names": ["PKB171 placebo"], "type": "DRUG",
               "description": "Intravaginal application of gel PKB171 with a single-use applicator"}
    assert [e["id"] for e in match_intervention(active, trial)] == ["pentoxifylline"]
    assert match_intervention(placebo, trial) == []


def test_form_only_name_uses_description():
    item = {"name": "Vaginal product", "other_names": [], "description": "Intravaginal application of gel PKB171"}
    assert [e["id"] for e in match_intervention(item, _trial([]))] == ["pentoxifylline"]


def test_named_drug_ignores_description():
    # A real drug name wins; comparators mentioned in the description are not added.
    item = {"name": "Letrozole 2.5 mg", "other_names": [], "description": "compared with clomiphene citrate"}
    assert [e["id"] for e in match_intervention(item, _trial([]))] == ["letrozole"]


def test_all_other_names_are_used():
    item = {"name": "Hormonal Therapy Agent", "other_names": ["recombinant human chorionic gonadotropin", "recombinant FSH"]}
    assert {e["id"] for e in match_intervention(item, _trial([]))} == {"hcg", "fsh"}
