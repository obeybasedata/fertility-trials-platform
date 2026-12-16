import asyncio
import contextvars
import json
import re
from pathlib import Path
from abc import ABC, abstractmethod

import httpx

from app.models import TrialRecord


class SourceBlocked(RuntimeError):
    """The registry refuses automated access (bot protection, firewall). Reported as "Blocked by the
    registry", not as a broken agent; we never try to get around such protection."""


RETRY_STATUS = {429, 500, 502, 503, 504}


async def get_with_retry(client: httpx.AsyncClient, url: str, *, tries: int = 3, delay: float = 8.0, **kw) -> httpx.Response:
    """GET that tries again after a dropped connection, a timeout or a "busy" answer (429/5xx),
    waiting longer each time (8 s, 24 s …, or what the site's Retry-After asks, up to 2 minutes)."""
    for attempt in range(1, tries + 1):
        try:
            r = await client.get(url, **kw)
            if r.status_code not in RETRY_STATUS or attempt == tries:
                return r
            wait = r.headers.get("retry-after", "")
            pause = min(120.0, float(wait)) if wait.isdigit() else delay * 3 ** (attempt - 1)
        except httpx.TransportError:
            if attempt == tries:
                raise
            pause = delay * 3 ** (attempt - 1)
        await asyncio.sleep(pause)
    raise RuntimeError("unreachable")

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


# ---------------------------------------------------------------------------
# Screening log: while an agent runs, every decision is noted (one per trial ID; the last wins, since
# CTIS screens an overview first and the full record after), so the Agents page can show what each
# agent examined, what it kept and why it left the rest out.
# ---------------------------------------------------------------------------
_SCREENING: contextvars.ContextVar[dict | None] = contextvars.ContextVar("screening", default=None)
REJECT_LABELS = {
    "not_fertility": "Not about fertility",
    "no_drug_type": "No drug or biological intervention",
    "no_real_drug": "Drug entry is a procedure / lab method / no intervention",
    "excluded": "Excluded by hand",
}


def start_screening() -> dict:
    log: dict = {"decisions": {}}
    _SCREENING.set(log)
    return log


def screening_summary(log: dict, examples: int = 6) -> dict:
    decisions = log.get("decisions", {})
    counts: dict[str, int] = {}
    samples: dict[str, list] = {}
    for rid, (reason, title, why) in decisions.items():
        counts[reason] = counts.get(reason, 0) + 1
        if reason != "kept" and len(samples.setdefault(reason, [])) < examples:
            samples[reason].append([rid, title, why])
    return {"examined": len(decisions), "kept": counts.pop("kept", 0),
            "rejected": dict(sorted(counts.items(), key=lambda kv: -kv[1])), "examples": samples}


def screen_trial(trial: TrialRecord) -> tuple[str, str]:
    """('kept' or a rejection reason, a short explanation)."""
    from app.relevance import fertility_relevance  # local import: relevance.py imports this module
    relevant, why = fertility_relevance(trial.model_dump())  # reads the whole record, not only the title
    if not relevant:
        return "not_fertility", why
    types = {str(item.get("type", "")).upper() for item in trial.interventions}
    # Require at least one explicit drug/biological intervention; do not accept device-only or non-drug records.
    if not trial.interventions or not (types & DRUG_TYPES):
        return "no_drug_type", ", ".join(sorted(t.title() for t in types if t)) or "no interventions listed"
    if trial.registry_id in excluded_trials():
        return "excluded", excluded_trials()[trial.registry_id][:120]
    if not has_real_drug(trial.interventions):
        return "no_real_drug", "; ".join(str(i.get("name", "")) for i in trial.interventions)[:120]
    return "kept", why


def is_fertility_drug_trial(trial: TrialRecord) -> bool:
    reason, why = screen_trial(trial)
    log = _SCREENING.get()
    if log is not None and trial.registry_id:
        log["decisions"][trial.registry_id] = (reason, trial.title[:140], why[:160])
    return reason == "kept"
