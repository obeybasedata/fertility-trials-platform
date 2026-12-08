import re
from abc import ABC, abstractmethod
from app.models import TrialRecord

class RegistryAgent(ABC):
    registry_name: str

    @abstractmethod
    async def search(self, keywords: list[str], start_year: int = 2015, limit: int = 100) -> list[TrialRecord]:
        """Search source and return normalized candidate records."""

    async def sync(self, keywords: list[str], start_year: int = 2015, limit: int = 100) -> list[TrialRecord]:
        candidates = await self.search(keywords, start_year, limit)
        return [trial for trial in candidates if is_fertility_drug_trial(trial)]

FERTILITY_TERMS = [
    "infertility", "female infertility", "male infertility", "primary infertility",
    "secondary infertility", "unexplained infertility", "subfertility", "ovarian infertility",
    "tubal infertility", "male factor infertility", "azoospermia", "oligospermia",
    "assisted reproductive technology", "in vitro fertilization", "IVF", "ICSI", "IUI",
    "intrauterine insemination", "ovulation induction", "fertility treatment",
]

EXCLUDED_INTERVENTION_TERMS = [
    "device", "physical therapy", "exercise", "training", "lifestyle intervention",
]
DRUG_TYPES = {"DRUG", "BIOLOGICAL", "BIOLOGICAL_RESPONSE_MODIFIER"}


# Short keywords are matched as whole words, and "IVF" is also the cardiology abbreviation for
# idiopathic ventricular fibrillation (e.g. "The QUEEN-IVF trial"): an acronym-only match is
# rejected when the text is clearly about the heart.
ACRONYM_TERMS = {"ivf", "icsi", "iui"}
ACRONYM_CLASHES = ("ventricular fibrillation", "cardiac arrest", "arrhythmia", "out-of-hospital")


def matches_fertility_terms(text: str) -> bool:
    text = text.lower()
    long_terms = [t.lower() for t in FERTILITY_TERMS if t.lower() not in ACRONYM_TERMS]
    if any(term in text for term in long_terms):
        return True
    if any(re.search(rf"\b{a}\b", text) for a in ACRONYM_TERMS):
        return not any(clash in text for clash in ACRONYM_CLASHES)
    return False


def is_fertility_drug_trial(trial: TrialRecord) -> bool:
    text = " ".join([trial.title, *trial.conditions])
    if not matches_fertility_terms(text):
        return False
    if not trial.interventions:
        return False
    types = {str(item.get("type", "")).upper() for item in trial.interventions}
    names = " ".join(str(item.get("name", "")) for item in trial.interventions).lower()
    # Require at least one explicit drug/biological intervention; do not accept device-only or non-drug records.
    if not (types & DRUG_TYPES):
        return False
    if any(term in names for term in EXCLUDED_INTERVENTION_TERMS) and not (types & DRUG_TYPES):
        return False
    return True
