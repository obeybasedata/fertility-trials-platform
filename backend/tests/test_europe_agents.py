"""Europe agent tests, built on record shapes captured from the live registries (Dec 2026)."""
import asyncio
import unittest
from pathlib import Path
from unittest.mock import patch

from app.agents.base import is_fertility_drug_trial
from app.agents.ctis import CTISAgent, normalize_ctis, normalize_phase
from app.agents.eudract import LINK_RE, _parse_page, normalize_eudract

FIXTURES = Path(__file__).parent / "fixtures"

# A CTIS search row as returned by POST /ctis-public-api/search (fields trimmed).
CTIS_ROW = {
    "ctNumber": "2025-524327-53-00", "ctStatus": 4,
    "ctTitle": "Luteal phase support after letrozole ovulation induction in infertile women undergoing IUI",
    "conditions": "infertility", "trialCountries": ["Denmark:4"], "decisionDateOverall": "09/03/2026",
    "sponsor": "Region Hovedstaden", "sponsorType": "Hospital/Clinic/Other health care facility",
    "trialPhase": "Therapeutic use (Phase IV)", "product": "Lutinus 100 mg vaginal tablets",
    "totalNumberEnrolled": "400", "lastUpdated": "09/03/2026",
}
# The matching part of GET /ctis-public-api/retrieve/{ctNumber}.
CTIS_DETAIL = {
    "ctNumber": "2025-524327-53-00", "ctStatus": "Authorised", "ctPublicStatusCode": 4,
    "publishDate": "2026-03-10T02:31:00.1",
    "authorizedApplication": {"authorizedPartI": {
        "products": [
            {"part1MpRoleTypeCode": "1", "productName": "Lutinus 100 mg vaginal tablets",
             "productDictionaryInfo": {"productSubstances": [{"actSubstName": "PROGESTERONE"}]}},
            {"part1MpRoleTypeCode": "1", "productName": "Lutinus 200 mg vaginal tablets",
             "productDictionaryInfo": {"productSubstances": [{"actSubstName": "PROGESTERONE"}]}},
        ],
        "trialDetails": {"trialInformation": {"trialDuration": {
            "estimatedRecruitmentStartDate": "2026-02-02", "estimatedEndDate": "2029-11-01"}}},
    }},
}


class _FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self.payload


class _FakeCTISClient:
    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, json):
        return _FakeResponse({"pagination": {"totalPages": 1, "nextPage": False}, "data": [CTIS_ROW]})

    async def get(self, url):
        return _FakeResponse(CTIS_DETAIL)


class CTISTests(unittest.TestCase):
    def test_normalizes_real_shaped_record(self):
        trial = normalize_ctis(CTIS_ROW, CTIS_DETAIL)
        self.assertEqual(trial.registry, "CTIS")
        self.assertEqual(trial.status, "RECRUITING")
        self.assertEqual(trial.raw["registry_status"], "Ongoing, recruiting")
        self.assertEqual(trial.phase, ["PHASE4"])
        self.assertEqual(trial.sponsor_type, "other")
        self.assertEqual(trial.country_names, ["Denmark"])
        self.assertEqual(trial.first_posted, "2026-03-10")
        self.assertEqual(trial.start_date, "2026-02-02")
        self.assertEqual(trial.completion_date, "2029-11-01")
        # Two dose strengths of one product collapse into one intervention named by substance.
        self.assertEqual([i["name"] for i in trial.interventions], ["Progesterone"])
        self.assertEqual(len(trial.interventions[0]["other_names"]), 2)
        self.assertTrue(is_fertility_drug_trial(trial))

    def test_phase_text(self):
        self.assertEqual(normalize_phase("Phase II and Phase III (Integrated)"), ["PHASE2", "PHASE3"])
        self.assertEqual(normalize_phase("Human Pharmacology (Phase I)-  Other"), ["PHASE1"])
        self.assertEqual(normalize_phase("Therapeutic confirmatory  (Phase III)"), ["PHASE3"])

    def test_pharma_sponsor_is_industry(self):
        trial = normalize_ctis({**CTIS_ROW, "sponsorType": "Pharmaceutical company"}, CTIS_DETAIL)
        self.assertEqual(trial.sponsor_type, "industry")

    def test_search_fetches_and_filters_records(self):
        with patch("app.agents.ctis.httpx.AsyncClient", _FakeCTISClient):
            records = asyncio.run(CTISAgent().search(["infertility"], start_year=2015, limit=10))
        self.assertEqual([r.registry_id for r in records], ["2025-524327-53-00"])

    def test_no_product_is_not_normalized(self):
        self.assertIsNone(normalize_ctis({"ctNumber": "2024-123456-11-00", "ctTitle": "Infertility trial", "conditions": "Infertility"}))


class EudraCTTests(unittest.TestCase):
    def setUp(self):
        self.html = (FIXTURES / "eudract_trial_2021-000941-42_ES.html").read_text(encoding="utf-8")

    def test_protocol_page_fields(self):
        trial = normalize_eudract("2021-000941-42", "ES", "", self.html, 2015)
        self.assertEqual(trial.title[:40], "The impact of the intensity of ovarian s")
        self.assertEqual(trial.sponsor, "Fundacion Santiago Dexeus Font")
        self.assertEqual(trial.sponsor_type, "other")          # "Non-Commercial"
        self.assertEqual(trial.status, "ONGOING")
        self.assertEqual(trial.phase, ["PHASE4"])               # E.7.4 = Yes, E.7.1-3 = No
        self.assertEqual(trial.first_posted, "2021-06-11")
        self.assertIn("Infertility female", trial.conditions)  # MedDRA terms from nested tables
        names = [i["name"] for i in trial.interventions]
        self.assertEqual(names, ["Ovaleap 900 UI/1,5 ml solucion inyectable", "Orgalutran 0,25 mg/0,5 ml solución inyectable", "CLOMIFENE CITRATE"])
        self.assertNotIn("No", names)                           # Yes/No rows are never product names
        self.assertEqual(trial.country_names, ["Spain"])
        self.assertTrue(is_fertility_drug_trial(trial))

    def test_commercial_sponsor_is_industry(self):
        html = self.html.replace(">Non-Commercial<", ">Commercial<")
        self.assertEqual(normalize_eudract("2021-000941-42", "ES", "", html, 2015).sponsor_type, "industry")

    def test_excludes_records_entered_before_start_year(self):
        html = self.html.replace("2021-06-11", "2012-06-11")
        self.assertIsNone(normalize_eudract("2021-000941-42", "ES", "", html, 2015))

    def test_non_protocol_page_is_ignored(self):
        self.assertIsNone(normalize_eudract("2021-000941-42", "ES", "", "<html><body>Service unavailable</body></html>", 2015))

    def test_search_links_skip_results_pages(self):
        parser = _parse_page((FIXTURES / "eudract_search_page.html").read_text(encoding="utf-8"))
        links = [(m.group(1), m.group(2)) for href, _ in parser.links if (m := LINK_RE.search(href or ""))]
        self.assertEqual(links, [("2015-000655-24", "DK"), ("2016-004302-33", "ES"), ("2016-004302-33", "IT"), ("2016-004302-33", "3rd")])


if __name__ == "__main__":
    unittest.main()
