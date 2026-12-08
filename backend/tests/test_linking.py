"""Cross-registry linking tests (record shapes as stored by each agent)."""
import unittest

from app.linking import build_trial_groups, declared_ids


def ctgov(nct, title="A", secondary=(), org="", summary=""):
    return {"registry": "ClinicalTrials.gov", "registry_id": nct, "title": title, "status": "RECRUITING",
            "source_url": f"https://clinicaltrials.gov/study/{nct}",
            "raw": {"protocolSection": {"identificationModule": {
                "orgStudyIdInfo": {"id": org}, "secondaryIdInfos": [{"id": s, "type": "OTHER"} for s in secondary]},
                "descriptionModule": {"briefSummary": summary}}}}


def ctis(number, title="B", eudract="", nct="", status="RECRUITING"):
    return {"registry": "CTIS", "registry_id": number, "title": title, "status": status, "source_url": "",
            "raw": {"details": {"authorizedApplication": {
                "eudraCt": {"eudraCtCode": eudract},
                "authorizedPartI": {"trialDetails": {"clinicalTrialIdentifiers": {
                    "secondaryIdentifyingNumbers": {"nctNumber": {"number": nct}}}}}}}}}


def eudract(number, title="C", nct="", status="ONGOING"):
    fields = [["", "A.3", "Full title of the trial", [title]]]
    if nct:
        fields.append(["", "A.5.2", "US NCT (ClinicalTrials.gov registry) number", [nct]])
    return {"registry": "EudraCT", "registry_id": number, "title": title, "status": status, "source_url": "",
            "raw": {"fields": fields, "summary": {}}}


def group_of(trials, rid):
    t = next(t for t in trials if t["registry_id"] == rid)
    return t["group_id"]


class LinkingTests(unittest.TestCase):
    def test_three_registries_combine_into_one_trial(self):
        trials = [ctgov("NCT04983173", secondary=["2021-000941-42"]),
                  ctis("2024-514322-23-00", eudract="2021-000941-42", nct="NCT04983173"),
                  eudract("2021-000941-42", nct="NCT04983173")]
        summary = build_trial_groups(trials)
        self.assertEqual(summary["groups"], 1)
        self.assertEqual({t["group_id"] for t in trials}, {"NCT04983173"})
        primary = [t for t in trials if t["is_primary"]]
        self.assertEqual([t["registry"] for t in primary], ["ClinicalTrials.gov"])
        self.assertEqual({(r["registry"], r["id"]) for r in primary[0]["registrations"]},
                         {("ClinicalTrials.gov", "NCT04983173"), ("CTIS", "2024-514322-23-00"), ("EudraCT", "2021-000941-42")})

    def test_ctis_and_eudract_formats_are_not_confused(self):
        self.assertEqual(declared_ids(ctgov("NCT00000001", secondary=["2024-514322-23-00"])), {("CTIS", "2024-514322-23-00")})
        self.assertEqual(declared_ids(ctgov("NCT00000001", secondary=["EudraCT 2021-000941-42"])), {("EudraCT", "2021-000941-42")})

    def test_ctis_resubmissions_are_one_trial(self):
        trials = [ctis("2023-504616-15-00", status="NOT_AUTHORISED"), ctis("2023-504616-15-02")]
        build_trial_groups(trials)
        self.assertEqual(group_of(trials, "2023-504616-15-00"), "2023-504616-15-02")  # authorised, newest number

    def test_identical_long_title_links_across_registries(self):
        title = "FITMI - First In Treating Male Infertility with denosumab"
        trials = [ctgov("NCT05212337", title=title), eudract("2021-003451-42", title=title)]
        summary = build_trial_groups(trials)
        self.assertEqual(summary["groups"], 1)
        self.assertEqual(summary["methods"]["title"], 1)

    def test_title_never_merges_records_of_one_registry(self):
        title = "Letrozole versus clomiphene for ovulation induction in women with PCOS"
        trials = [ctgov("NCT00000001", title=title), ctgov("NCT00000002", title=title)]
        self.assertEqual(build_trial_groups(trials)["groups"], 2)

    def test_short_titles_are_not_matched(self):
        trials = [ctgov("NCT00000001", title="Letrozole study"), eudract("2020-000001-11", title="Letrozole study")]
        self.assertEqual(build_trial_groups(trials)["groups"], 2)

    def test_ids_cited_in_free_text_do_not_link(self):
        trials = [ctgov("NCT00000001", summary="This follows our earlier trial 2019-001234-56 (NCT00000002)."),
                  eudract("2019-001234-56"), ctgov("NCT00000002")]
        self.assertEqual(build_trial_groups(trials)["groups"], 3)

    def test_registrations_outside_the_dataset_are_kept(self):
        trials = [ctgov("NCT07000001", secondary=["2024-519644-33-00"])]
        build_trial_groups(trials)
        regs = trials[0]["registrations"]
        self.assertIn({"registry": "CTIS", "id": "2024-519644-33-00", "url": "https://euclinicaltrials.eu/ctis-public/view/2024-519644-33-00",
                       "status": None, "in_dataset": False}, regs)

    def test_status_conflicts_are_reported(self):
        trials = [ctgov("NCT03701490", secondary=["2018-002897-27"]), eudract("2018-002897-27")]
        trials[0]["status"] = "COMPLETED"
        summary = build_trial_groups(trials)
        self.assertEqual(len(summary["conflicts"]), 1)


if __name__ == "__main__":
    unittest.main()
