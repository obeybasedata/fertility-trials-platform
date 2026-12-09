import json
import re
from pathlib import Path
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

# Extra search words: trials about fertility treatment whose titles use none of the Stage 1 keywords
# (e.g. "Natural Versus Artificial Cycle for Frozen-Thawed Embryo Transfer"). The registries are searched
# with these too; every result is then read in full (app/relevance.py) before it is kept.
SEARCH_EXTRA_TERMS = [
    "embryo transfer", "frozen embryo", "oocyte", "ovarian stimulation", "controlled ovarian", "poor responders",
    "luteal phase support", "implantation failure", "assisted reproduction", "sperm", "semen", "spermatogenesis",
    "anovulation", "ovulation", "fertility preservation", "blastocyst",
]
SEARCH_TERMS = FERTILITY_TERMS + SEARCH_EXTRA_TERMS
# EudraCT pages are slow to read: only the most productive extra words are used there.
EUDRACT_SEARCH_TERMS = FERTILITY_TERMS + ["embryo transfer", "oocyte", "ovarian stimulation", "sperm"]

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


# ---------------------------------------------------------------------------
# "Is there really a drug?" Registries often type a procedure, a lab method or "No Intervention"
# as a DRUG. Those trials (IVF protocol comparisons, culture media, HSG, observational record
# reviews …) are not drug trials and are left out.
# ---------------------------------------------------------------------------
NON_DRUG_NAME = re.compile(
    r"no\s+(intervention|treatment|drug|medication)|^\W*(none|nil|n/?a|not applicable)\W*$|observational|\bobservation\b|retrospective|"
    r"data collection|protocol|proctol|stimulation|stimuation|hormone replacement|\bhrt\b|artificial cycle|exposure|analysis|sampling|"
    r"\bsample|collection|assay|\btest\b|laparoscop|hysteroscop|hysterosalping|\bhsg\b|surgery|surgical|aspiration|biopsy|"
    r"endometrial (injury|scratch)|timing of|freeze-all|embryo transfer|in vitro fertili[sz]ation|\bivf\b|\bicsi\b|intracytoplasmic|"
    r"in vitro maturation|\bivm\b|culture medi|\bmedium\b|\bmedia\b|embryoglue|ionophore|a23187|ionomycin|oocyte activation|"
    r"sperm (selection|collection|preparation)|hyaluronan binding|follicle activation|fetal reduction|treatment of infertility with art|"
    r"lh suppression|contamination|microbiota|acupuncture|auricular|environmental", re.I)
VEHICLE_NAME = re.compile(r"placebo|\bsham\b|vehicle|dummy|\bcontrol\b|standard (therapy|care|treatment)|conventional|usual care|"
                          r"saline|sodium chloride|\bnacl\b|ringer|\bbuffer\b", re.I)
# Words that show a real product is meant even when a procedure word is present ("Doxycycline before ICSI", "MSC and HRT").
REAL_PRODUCT = re.compile(r"\bdrug\b|tablet|capsule|injection|\bmg\b|µg|\bmcg\b|\biu\b|pill|granule|\b(before|after|prior to)\b|"
                          r"\bmsc|stem cell|\bcells?\b|platelet|plasma", re.I)
EXCLUDED_FILE = Path(__file__).resolve().parents[2] / "data" / "excluded_trials.json"


def is_real_drug(item: dict) -> bool:
    from app.drugs import match_drugs  # local import: app.drugs imports this module's neighbours
    name = str(item.get("name", ""))
    others = [str(o) for o in item.get("other_names") or []]
    if any(not e.get("uncatalogued") for text in [name, *others] for e in match_drugs(text)):
        return True
    if REAL_PRODUCT.search(name):
        return True
    return not (VEHICLE_NAME.search(name) or NON_DRUG_NAME.search(name))


def has_real_drug(interventions: list[dict]) -> bool:
    return any(is_real_drug(i) for i in interventions if str(i.get("type", "")).upper() in DRUG_TYPES)


def excluded_trials() -> dict[str, str]:
    """Trials removed by hand: {registry ID: reason}, from backend/data/excluded_trials.json."""
    try:
        return {k: v for k, v in json.loads(EXCLUDED_FILE.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    except (OSError, ValueError):
        return {}


def scope_problem(trial: dict) -> str | None:
    """Why a stored trial is outside the Stage 1 scope, or None when it belongs."""
    from app.relevance import fertility_relevance  # local import: relevance.py imports this module
    relevant, why = fertility_relevance(trial)
    if not relevant:
        return f"not about fertility ({why})"
    reason = excluded_trials().get(trial.get("registry_id", ""))
    if reason:
        return f"excluded by hand: {reason}"
    if not has_real_drug(trial.get("interventions") or []):
        return "no actual drug (procedure, lab method or no intervention)"
    return None


def is_fertility_drug_trial(trial: TrialRecord) -> bool:
    from app.relevance import fertility_relevance
    if not fertility_relevance(trial.model_dump())[0]:  # reads the whole record, not only the title
        return False
    if not trial.interventions:
        return False
    types = {str(item.get("type", "")).upper() for item in trial.interventions}
    # Require at least one explicit drug/biological intervention; do not accept device-only or non-drug records.
    if not (types & DRUG_TYPES):
        return False
    if trial.registry_id in excluded_trials():
        return False
    return has_real_drug(trial.interventions)
