from app.agents.clinicaltrials_gov import ClinicalTrialsGovAgent

# Add one connector per registry here as each source is implemented.
AGENTS = {
    "clinicaltrials.gov": ClinicalTrialsGovAgent,
    # "chictr": ChiCTRAgent,
    # "chinadrugtrials": ChinaDrugTrialsAgent,
    # "ctis": CTISAgent,
    # "eudract": EudraCTAgent,
}
