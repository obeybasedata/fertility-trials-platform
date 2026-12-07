from app.agents.clinicaltrials_gov import ClinicalTrialsGovAgent
from app.agents.ctis import CTISAgent
from app.agents.eudract import EudraCTAgent
from app.agents.europe import EuropeAgent

AGENTS = {
    "clinicaltrials.gov": ClinicalTrialsGovAgent,
    "ctis": CTISAgent,
    "eudract": EudraCTAgent,
    "europe": EuropeAgent,
}
