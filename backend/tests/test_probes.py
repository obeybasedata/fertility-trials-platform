"""Agent probe tests: healthy registries, unreachable registries and silent format changes."""
import asyncio
import sys
import unittest
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).parent))
from test_europe_agents import CTIS_DETAIL, CTIS_ROW  # noqa: E402

from app.agents.probe import probe_ctgov, probe_ctis, probe_eudract  # noqa: E402
from app.health import build_agent_health  # noqa: E402

FIXTURES = Path(__file__).parent / "fixtures"
CTGOV_STUDY = {"protocolSection": {
    "identificationModule": {"nctId": "NCT07946796", "briefTitle": "Semaglutide Effects on Sperm Concentration in Overweight Infertile Men"},
    "statusModule": {"overallStatus": "NOT_YET_RECRUITING"},
    "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Copenhagen University Hospital at Herlev", "class": "OTHER"}},
    "armsInterventionsModule": {"interventions": [{"type": "DRUG", "name": "Semaglutide"}]},
    "conditionsModule": {"conditions": ["Infertility in Overweight Men"]},
}}


def run(probe, handler):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await probe(client)
    return asyncio.run(go())


def healthy(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if "clinicaltrials.gov/api" in url:
        return httpx.Response(200, json={"totalCount": 2400, "studies": [CTGOV_STUDY]})
    if url.endswith("/ctis-public-api/search"):
        return httpx.Response(200, json={"pagination": {"totalRecords": 51}, "data": [CTIS_ROW]})
    if "/ctis-public-api/retrieve/" in url:
        return httpx.Response(200, json=CTIS_DETAIL)
    if "/ctr-search/search" in url:
        return httpx.Response(200, text=(FIXTURES / "eudract_search_page.html").read_text(encoding="utf-8"))
    if "/ctr-search/trial/" in url:
        return httpx.Response(200, text=(FIXTURES / "eudract_trial_2021-000941-42_ES.html").read_text(encoding="utf-8"))
    return httpx.Response(404)


class ProbeTests(unittest.TestCase):
    def test_all_agents_healthy(self):
        for probe in (probe_ctgov, probe_ctis, probe_eudract):
            result = run(probe, healthy)
            self.assertEqual(result["status"], "ok", (probe.__name__, result["steps"]))
            self.assertTrue(all(s["ok"] for s in result["steps"]))

    def test_unreachable_registry(self):
        def down(request):
            raise httpx.ConnectError("connection refused")
        result = run(probe_eudract, down)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["summary"], "Registry could not be reached")
        self.assertEqual(len(result["steps"]), 1)

    def test_http_error_is_reported(self):
        result = run(probe_ctgov, lambda request: httpx.Response(503))
        self.assertEqual(result["status"], "fail")
        self.assertIn("HTTP 503", result["steps"][0]["detail"])

    def test_ctis_format_change_is_detected(self):
        def changed(request):  # 200 OK, but the search rows were renamed
            if str(request.url).endswith("/search"):
                return httpx.Response(200, json={"data": [{"trialNumber": "2025-524327-53-00", "title": "x"}]})
            return healthy(request)
        result = run(probe_ctis, changed)
        self.assertEqual(result["status"], "fail")
        self.assertIn("could not read", result["summary"])
        self.assertIn("ctNumber", result["steps"][1]["detail"])

    def test_eudract_layout_change_is_detected(self):
        def changed(request):  # protocol page served, but without the coded field layout
            if "/ctr-search/trial/" in str(request.url):
                return httpx.Response(200, text="<html><body><h1>Trial</h1><p>New design</p></body></html>")
            return healthy(request)
        result = run(probe_eudract, changed)
        self.assertEqual(result["status"], "fail")
        self.assertIn("A.3", result["steps"][-1]["detail"])


class AgentHealthTests(unittest.TestCase):
    def test_statuses(self):
        probes = [run(probe_ctgov, healthy), run(probe_ctis, lambda r: httpx.Response(500)), run(probe_eudract, healthy)]
        trials = [{"registry": "ClinicalTrials.gov", "title": "t", "sponsor": "s", "status": "RECRUITING", "phase": ["PHASE2"],
                   "conditions": ["Infertility"], "interventions": [{"name": "Letrozole"}], "drug_ids": ["letrozole"],
                   "first_posted": "2024-01-01"}]
        trials += [{"registry": "EudraCT", "title": "t", "sponsor": "", "status": "ONGOING", "phase": ["PHASE4"],
                    "conditions": ["Infertility"], "interventions": [{"name": "Ovaleap"}], "drug_ids": [], "first_posted": "2021-01-01"}]
        runs = [{"registry": "EudraCT", "found": 1, "warnings": ["2 pages failed"]},
                {"registry": "CTIS", "found": 0, "error": None}, {"registry": "ClinicalTrials.gov", "found": 1}]
        agents = {a["key"]: a for a in build_agent_health(trials, runs, probes)}
        self.assertEqual(agents["clinicaltrials.gov"]["status"], "ok")
        self.assertEqual(agents["ctis"]["status"], "fail")          # probe failed
        self.assertEqual(agents["eudract"]["status"], "warn")       # partial run + sponsor 0%
        self.assertIn("Sponsor 0%", " ".join(agents["eudract"]["notes"]))


if __name__ == "__main__":
    unittest.main()
