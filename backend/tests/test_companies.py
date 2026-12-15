from app.companies import build_companies, norm_key


def test_norm_key_drops_legal_suffixes():
    assert norm_key("Ferring Pharmaceuticals A/S") == norm_key("Ferring Pharmaceuticals") == "ferring pharmaceuticals"
    assert norm_key("Prokrea BCN, S.L.") == "prokrea bcn"
    assert norm_key("IBSA, Institut Biochimique, S.A.") == "ibsa institut biochimique"


def test_spellings_fold_into_one_company_and_collaborators_count():
    trials = [
        {"registry_id": "NCT1", "sponsor": "Ferring Pharmaceuticals", "sponsor_type": "INDUSTRY", "status": "RECRUITING", "drug_ids": ["follitropin-delta"], "phase": ["PHASE3"]},
        {"registry_id": "NCT2", "sponsor": "Ferring Pharmaceuticals A/S", "sponsor_type": "INDUSTRY", "status": "COMPLETED", "drug_ids": ["menotropins"]},
        {"registry_id": "NCT3", "sponsor": "Cairo University", "sponsor_type": "OTHER", "status": "COMPLETED",
         "raw": {"protocolSection": {"sponsorCollaboratorsModule": {"collaborators": [{"name": "Ferring Pharmaceuticals", "class": "INDUSTRY"}]}}}},
    ]
    drugs = [{"id": "follitropin-delta", "name": "Follitropin delta"}, {"id": "menotropins", "name": "Menotropins"}]
    out = {c["name"]: c for c in build_companies(trials, drugs)}
    f = out["Ferring Pharmaceuticals"]
    assert f["trial_ids"] == ["NCT1", "NCT2"] and f["collab_trial_ids"] == ["NCT3"] and f["industry"] and f["active"] == 1
    assert {d["id"] for d in f["drugs"]} == {"follitropin-delta", "menotropins"}
    assert not out["Cairo University"]["industry"]
    assert trials[1]["company_id"] == f["id"] == "ferring-pharmaceuticals" and trials[2]["company_id"] == "cairo-university"
