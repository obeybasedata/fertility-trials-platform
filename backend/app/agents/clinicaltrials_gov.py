from datetime import datetime, timezone
import asyncio
import httpx
from app.agents.base import RegistryAgent, FERTILITY_TERMS
from app.models import TrialRecord

API = "https://clinicaltrials.gov/api/v2/studies"

class ClinicalTrialsGovAgent(RegistryAgent):
    registry_name = "ClinicalTrials.gov"

    async def search(self, keywords: list[str] | None = None, start_year: int = 2015, limit: int = 1000) -> list[TrialRecord]:
        terms = keywords or FERTILITY_TERMS
        # Page through the full result set for each keyword; deduplicate by NCT ID.
        # `limit` is the API page size (up to 1000), not a total-record cap.
        records: dict[str, TrialRecord] = {}
        page_size = min(max(limit, 1), 1000)
        async with httpx.AsyncClient(timeout=60.0, headers={"User-Agent": "FertilityTrialsResearch/0.2"}) as client:
            for term in terms:
                page_token = None
                while True:
                    params = {
                        "query.term": term,
                        "filter.advanced": f"AREA[StudyFirstPostDate]RANGE[{start_year}-01-01, MAX]",
                        "pageSize": page_size,
                        "format": "json",
                    }
                    if page_token:
                        params["pageToken"] = page_token
                    response = await client.get(API, params=params)
                    response.raise_for_status()
                    payload = response.json()
                    for study in payload.get("studies", []):
                        protocol = study.get("protocolSection", {})
                        ident = protocol.get("identificationModule", {})
                        nct_id = ident.get("nctId")
                        if not nct_id:
                            continue
                        # Re-normalize if another keyword returned a richer/latest record.
                        records[nct_id] = self._normalize(study, nct_id)
                    page_token = payload.get("nextPageToken")
                    if not page_token:
                        break
                    await asyncio.sleep(0.12)
        return list(records.values())

    def _normalize(self, study: dict, nct_id: str) -> TrialRecord:
        p = study.get("protocolSection", {})
        ident = p.get("identificationModule", {})
        status = p.get("statusModule", {})
        design = p.get("designModule", {})
        sponsor_mod = p.get("sponsorCollaboratorsModule", {})
        conditions_mod = p.get("conditionsModule", {})
        arms = p.get("armsInterventionsModule", {})
        dates = status.get("studyFirstPostDateStruct", {})
        updated = status.get("studyLastUpdatePostDateStruct", {})
        interventions = []
        for item in arms.get("interventions", []):
            interventions.append({
                "type": item.get("type", ""),
                "name": item.get("name", ""),
                "description": item.get("description", ""),
                "other_names": item.get("otherNames", []),
            })
        locations = p.get("contactsLocationsModule", {}).get("locations", [])
        countries = sorted({loc.get("country", "") for loc in locations if loc.get("country")})
        lead = sponsor_mod.get("leadSponsor", {})
        now = datetime.now(timezone.utc).isoformat()
        return TrialRecord(
            registry="ClinicalTrials.gov",
            registry_id=nct_id,
            title=ident.get("briefTitle", ""),
            status=status.get("overallStatus", ""),
            sponsor=lead.get("name", ""),
            sponsor_type=lead.get("class", "unknown").lower(),
            conditions=conditions_mod.get("conditions", []),
            interventions=interventions,
            phase=design.get("phases", []),
            study_type=design.get("studyType", ""),
            start_date=status.get("studyStartDateStruct", {}).get("date"),
            completion_date=status.get("completionDateStruct", {}).get("date"),
            first_posted=dates.get("date"),
            last_updated=updated.get("date"),
            country_names=countries,
            source_url=f"https://clinicaltrials.gov/study/{nct_id}",
            retrieved_at=now,
            raw=study,
        )
