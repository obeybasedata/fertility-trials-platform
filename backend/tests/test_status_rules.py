from app import status_rules as sr


def test_first_patient_wording():
    yes = ["Medicus Pharma announces first patient dosed in PRECISION-E2 Phase 2a study of teverelix.",
           "The company has enrolled its first patient in the RAINBOW trial.",
           "First participants randomized in Phase 3 study of nolasiban.",
           "Gameto achieves first-patient-in for its Fertilo study."]
    no = ["Medicus Pharma initiates groundbreaking PRECISION-E2 Phase 2a study of teverelix.",
          "The company expects to dose the first patient in the second quarter of 2027.",
          "First patient is planned to be enrolled by the end of 2026.",
          "Medicus Pharma receives authorization to proceed with the PRECISION-E2 study."]
    assert all(sr.first_patient_sentence(t) for t in yes), [t for t in yes if not sr.first_patient_sentence(t)]
    assert not any(sr.first_patient_sentence(t) for t in no), [t for t in no if sr.first_patient_sentence(t)]


def _trial(status="NOT_YET_RECRUITING", posted="2026-11-03"):
    return {"registry_id": "NCT07914062", "status": status, "first_posted": posted}


def _item(how="trial name PRECISION-E2", date="2027-01-15"):
    return {"id": "n1", "company": "Antev", "title": "First patient dosed in PRECISION-E2", "url": "https://example.com/r",
            "date": date, "trial_ids": ["NCT07914062"], "trial_how": {"NCT07914062": how},
            "first_patient": "Medicus Pharma announces first patient dosed in PRECISION-E2."}


def test_not_yet_recruiting_becomes_recruiting_and_registry_value_is_kept():
    trials = [_trial()]
    updates = sr.news_status_updates([_item()], trials)
    assert updates[0]["status"] == "RECRUITING" and updates[0]["registry_status"] == "NOT_YET_RECRUITING"
    assert sr.apply_status_updates(trials, updates) == 1
    t = trials[0]
    assert t["status"] == "RECRUITING" and t["status_registry"] == "NOT_YET_RECRUITING"
    assert t["status_source"]["url"] == "https://example.com/r" and t["status_source"]["rule"] == "first patient"
    # applying again (news re-checked) changes nothing and still knows the registry value
    assert sr.news_status_updates([_item()], trials)[0]["registry_status"] == "NOT_YET_RECRUITING"


def test_registry_moving_on_wins_and_other_statuses_are_untouched():
    trials = [_trial()]
    sr.apply_status_updates(trials, sr.news_status_updates([_item()], trials))
    trials[0]["status_registry"] = "COMPLETED"  # next export: the registry says Completed
    trials[0]["status"] = "COMPLETED"; trials[0].pop("status_registry")
    assert sr.news_status_updates([_item()], trials) == []
    assert sr.apply_status_updates(trials, []) == 0 and trials[0]["status"] == "COMPLETED"
    assert sr.news_status_updates([_item()], [_trial("RECRUITING")]) == []


def test_news_withdrawn_restores_registry_status():
    trials = [_trial()]
    sr.apply_status_updates(trials, sr.news_status_updates([_item()], trials))
    sr.apply_status_updates(trials, [])
    assert trials[0]["status"] == "NOT_YET_RECRUITING" and "status_source" not in trials[0]


def test_drug_name_only_counts_for_news_after_the_trial_was_registered():
    assert sr.news_status_updates([_item(how="trial drug Teverelix", date="2025-03-01")], [_trial()]) == []
    assert sr.news_status_updates([_item(how="trial drug Teverelix", date="2027-01-15")], [_trial()])
