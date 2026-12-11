"""Fertility keyword scope: whole-word acronyms and the cardiology meaning of "IVF"."""
import unittest

from app.agents.base import matches_fertility_terms


class ScopeTests(unittest.TestCase):
    def test_fertility_texts_match(self):
        for text in ("ICSI versus IVF in non-male factor infertility", "Letrozole for IUI cycles",
                     "Luteal phase support after in vitro fertilization", "Azoospermia treatment with hCG"):
            self.assertTrue(matches_fertility_terms(text), text)

    def test_cardiology_ivf_is_rejected(self):
        for text in ("The QUEEN-IVF trial: Quinidine versus verapamil in short-coupled idiopathic ventricular fibrillation",
                     "The RIME-IVF study - Investigation of RIsk factors in out-of-hospital cardiac arrest"):
            self.assertFalse(matches_fertility_terms(text), text)

    def test_acronyms_need_whole_words(self):
        self.assertFalse(matches_fertility_terms("Survival after IVFX-ray contrast"))

    def test_fertility_term_wins_over_clash(self):
        self.assertTrue(matches_fertility_terms("Arrhythmia risk in women undergoing IVF for infertility"))


if __name__ == "__main__":
    unittest.main()


def test_procedure_and_no_intervention_studies_are_not_drug_trials():
    from app.agents.base import has_real_drug
    drug = lambda name: [{"type": "DRUG", "name": name}]
    assert not has_real_drug(drug("No Intervention"))                                    # NCT02889380
    assert not has_real_drug(drug("Conventional controlled ovarian stimulation proctol"))  # NCT02801565
    assert not has_real_drug(drug("EmbryoGlue Medium"))
    assert not has_real_drug(drug("Laparoscopy"))
    assert has_real_drug(drug("Clomiphene Citrate protocol"))   # a named drug wins over "protocol"
    assert has_real_drug(drug("Doxycycline before ICSI"))
    assert has_real_drug(drug("HS-10518"))                       # unknown code names still count
    assert has_real_drug([{"type": "DRUG", "name": "Placebo"}, {"type": "DRUG", "name": "LY01021"}])


def test_hand_exclusions_are_applied():
    from app.agents.base import scope_problem
    t = {"registry_id": "2024-513078-23-00", "title": "Risk of infertility ... oocyte cryopreservation", "conditions": ["Infertility"],
         "interventions": [{"type": "DRUG", "name": "Follitropin Beta"}]}
    assert scope_problem(t).startswith("excluded by hand")


def test_history_entries_are_published_as_compact_diffs():
    from app.history_diff import compact_entry, field_label
    prev = {"status": "RECRUITING", "raw": {"protocolSection": {"statusModule": {"overallStatus": "RECRUITING"}}}}
    cur = {"status": "COMPLETED", "raw": {"protocolSection": {"statusModule": {"overallStatus": "COMPLETED"}}}}
    out = compact_entry({"id": 1, "change_type": "updated", "previous": prev, "current": cur})
    assert "previous" not in out and "current" not in out
    assert out["diff"] == [{"section": "Key details", "label": "Status", "kind": "value", "before": "Recruiting", "after": "Completed"}]
    assert out["summary"] == "Status: Recruiting → Completed"
    assert field_label("source.protocolSection.designModule.enrollmentInfo.count") == "Enrollment › Count"


def test_new_sections_from_a_parser_upgrade_are_not_changes():
    from app.history_diff import compute_diff
    prev = {"raw": {"overview": {"status": "Ongoing"}}}
    cur = {"raw": {"overview": {"status": "Ongoing"}, "fields": [["A", "A.1", "x", ["y"]]]}}
    assert compute_diff(prev, cur) == []


def test_screening_log_records_each_decision():
    from app.agents.base import is_fertility_drug_trial, screening_summary, start_screening
    from app.models import TrialRecord
    log = start_screening()
    keep = TrialRecord(registry="ClinicalTrials.gov", registry_id="NCT1", title="Letrozole for ovulation induction",
                       conditions=["Infertility"], interventions=[{"type": "DRUG", "name": "Letrozole"}])
    off = TrialRecord(registry="ClinicalTrials.gov", registry_id="NCT2", title="A new contraceptive pill",
                      conditions=["Contraception"], interventions=[{"type": "DRUG", "name": "Levonorgestrel"}])
    proc = TrialRecord(registry="ClinicalTrials.gov", registry_id="NCT3", title="IVF outcomes", conditions=["Infertility"],
                       interventions=[{"type": "DRUG", "name": "No Intervention"}])
    assert [is_fertility_drug_trial(t) for t in (keep, off, proc)] == [True, False, False]
    s = screening_summary(log)
    assert s["examined"] == 3 and s["kept"] == 1
    assert s["rejected"] == {"not_fertility": 1, "no_real_drug": 1}
    assert s["examples"]["not_fertility"][0][0] == "NCT2"
