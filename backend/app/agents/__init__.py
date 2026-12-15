from app.agents.clinicaltrials_gov import ClinicalTrialsGovAgent
from app.agents.ctis import CTISAgent
from app.agents.eudract import EudraCTAgent
from app.agents.europe import EuropeAgent
from app.agents.national import NATIONAL_AGENTS

AGENTS = {
    "clinicaltrials.gov": ClinicalTrialsGovAgent,
    "ctis": CTISAgent,
    "eudract": EudraCTAgent,
    "europe": EuropeAgent,
    **NATIONAL_AGENTS,
}
