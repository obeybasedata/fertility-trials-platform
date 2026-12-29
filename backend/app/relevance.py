"""Is a trial about fertility? Decided by reading the whole record, not only its title.

Stage 1 keyword list (base.FERTILITY_TERMS) is still the core. A trial is relevant when:

1. its title, official title, conditions or keywords contain a Stage 1 keyword, or a term that only
   occurs in fertility treatment (embryo transfer, ovarian stimulation, sperm, ...); or
2. the rest of the record (summary, description, inclusion criteria, arms, outcomes, EU protocol
   fields) clearly describes fertility treatment: a Stage 1 keyword in the inclusion criteria, or a
   Stage 1 keyword plus another fertility term elsewhere in the record.

Text in the exclusion criteria is ignored ("women undergoing IVF are excluded" is not a fertility
trial). A trial whose title or conditions are about contraception, menopause, pregnancy
complications and the like is not relevant unless its title/conditions also name a Stage 1 keyword.
The drug rules (base.has_real_drug, hand exclusions) are applied separately.
"""
from __future__ import annotations

import re
from typing import Any

from app.agents.base import ACRONYM_CLASHES, FERTILITY_TERMS

# Terms that only mean fertility treatment. Used on the title, official title, conditions and keywords.
CONTEXT_TERMS = [
    "embryo transfer", "frozen embryo", "frozen-thawed embryo", "thawed embryo", "FET", "blastocyst", "embryo quality",
    "oocyte", "oocytes", "egg retrieval", "ovum pick-up", "ovarian stimulation", "controlled ovarian", "COS", "COH",
    "ovarian hyperstimulation", "ovarian response", "poor ovarian", "poor ovarian responder", "diminished ovarian reserve",
    "low ovarian reserve", "reduced ovarian reserve", "final oocyte maturation", "ovulation trigger", "triggering of ovulation",
    "luteal phase support", "luteal support", "endometrial preparation", "implantation failure", "implantation rate",
    "assisted reproduction", "assisted reproductive", "fertility preservation", "spermatogenesis",
    "semen parameters", "semen quality", "semen analysis", "sperm quality", "sperm parameters", "sperm DNA", "sperm motility",
    "sperm count", "sperm concentration", "sperm injection", "oligozoospermia", "asthenozoospermia", "asthenospermia",
    "teratozoospermia", "oligoasthenoteratozoospermia", "male factor", "anovulation", "anovulatory", "ovulation rate",
    "ovulation induction", "induction of ovulation", "time to pregnancy", "clinical pregnancy rate", "ongoing pregnancy rate",
    "live birth rate", "infertile", "subfertile", "fertility", "chorionic gonadotropin", "chorionic gonadotrophin",
    "menopausal gonadotropin", "IUI", "ICSI", "IVF", "IVM",
]
# Stricter list for the rest of the record (summary, description, arms, outcomes): generic words such as
# "fertility", "conceive" or "sperm" appear in contraception requirements and are left out.
TEXT_TERMS = [t for t in CONTEXT_TERMS if t not in {"fertility", "infertile", "subfertile", "IUI", "ICSI", "IVF", "IVM", "COS", "COH",
                                                    "FET", "male factor", "chorionic gonadotropin", "chorionic gonadotrophin"}]
# Title/condition topics that are reproductive (or mention sperm, semen, ART …) but are not fertility treatment.
OFF_TOPIC = [
    "contracepti", "birth control", "menopaus", "postmenopausal", "hot flash", "hot flush", "preterm", "pre-term",
    "preeclampsia", "pre-eclampsia", "labor induction", "labour induction", "induction of labo", "postpartum", "post-partum",
    "cesarean", "caesarean", "precocious puberty", "puberty", "abortion", "termination of pregnancy", "miscarriage management",
    "ectopic pregnancy", "gestational diabetes", "prostate", "erectile", "gender-affirming", "transgender",
    # procedure comfort around egg collection: anaesthesia, pain, anxiety
    "anesthe", "anaesthe", "analges", "sedation", "sedoanalgesia", "hypoxia", "postoperative pain", "post-operative pain",
    "pain during", "pain control", "pain relief", "anxiety", "hypnosis", "virtual reality", "nociception", "sleep disturbance",
    "respiratory depression", "nerve block", "spermatic cord", "bupivacaine", "opioid", "fentanyl",
    # infections and cancer care that only touch reproduction
    "virus", "viral", "vaccine", "covid", "sars-cov", "hiv", "hepatitis", "fertility-sparing", "fertility sparing",
    "carcinoma", "neoadjuvant", "cervical cancer", "endometrial cancer", "atypical hyperplasia", "sarcoma", "melanoma", "lymphoma", "leukemia", "leukaemia", "stem cell transplant",
    "hematopoietic", "macular",
    # other diseases that turned up only through a fertility word ("IVM" is also ivermectin)
    "traumatic brain injury", "onchocerciasis", "ivermectin", "functional dyspepsia", "dyspepsia", "functional constipation",
    "cell-free fetal dna", "cell free fetal dna", "prenatal screening",
] + list(ACRONYM_CLASHES)

SHORT = {"ivf", "icsi", "iui", "ivm", "fet", "cos", "coh", "hiv"}


def _pattern(terms: list[str]) -> re.Pattern:
    parts = []
    for t in sorted({t.lower() for t in terms}, key=len, reverse=True):
        esc = re.escape(t).replace(r"\ ", r"[\s-]+")
        # Short words and acronyms must stand alone ("FET" not "fetal", "ART cycle" in capitals only via case below).
        parts.append(rf"\b{esc}\b" if t in SHORT or len(t) <= 4 else rf"\b{esc}")
    return re.compile("|".join(parts), re.I)


KEYWORD_RE = _pattern(FERTILITY_TERMS)
CONTEXT_RE = _pattern(CONTEXT_TERMS)
TEXT_RE = _pattern(TEXT_TERMS)
OFF_TOPIC_RE = re.compile("|".join((r"\b" + re.escape(t) + r"\b") if t in SHORT else re.escape(t) for t in OFF_TOPIC), re.I)
# Contraception and sterility requirements ("male partner vasectomised with documented azoospermia",
# "women of childbearing potential must use …", "no plans to use reproductive techniques such as IVF")
# mention fertility words in trials about something else (asthma, COPD, cancer …). Such clauses are cut
# out before the record is read.
CONTRACEPTION_RE = re.compile(
    r"contracept|birth control|steril|vasectom|tubal (ligation|occlusion)|salpingectom|hysterectom|oophorectom|"
    r"childbearing|child-bearing|condom|abstinen|barrier method|intrauterine (device|hormone)|\biud\b|"
    r"no plans to (utili[sz]e|use|undergo)|not (planning|intending) to (become pregnant|conceive)|"
    r"anticoncep|esterili|vasectom|preservativo|abstinenc", re.I)
CLAUSE_SPLIT = re.compile(r"(?<=[.;:!?])\s+|\n+|\s(?=(?:o|-|•|\*|[a-z]\.|\d+\.|\(?[a-z]\))\s)")
LONG_CONDITION = 150  # longer "condition" texts are descriptions (EudraCT E.1.1), not the condition's name


def strip_contraception(text: str) -> str:
    return " ".join(c for c in CLAUSE_SPLIT.split(text or "") if c and not CONTRACEPTION_RE.search(c))


EXCLUSION_SPLIT = re.compile(r"exclusion\s+criteria|non-?inclusion criteria|criteria for exclusion", re.I)


def _strings(value: Any, skip_key=lambda k: False) -> list[str]:
    out: list[str] = []
    if isinstance(value, dict):
        for k, v in value.items():
            if not skip_key(str(k)):
                out += _strings(v, skip_key)
    elif isinstance(value, list):
        for v in value:
            out += _strings(v, skip_key)
    elif isinstance(value, str) and len(value) > 2:
        out.append(value)
    return out


def _sections(trial: dict) -> tuple[str, str]:
    """(primary text, rest of the record), with exclusion criteria left out."""
    raw = trial.get("raw") or {}
    proto = raw.get("protocolSection") or {}
    ident = proto.get("identificationModule") or {}
    cond = proto.get("conditionsModule") or {}
    conditions = [str(c) for c in trial.get("conditions", [])]
    long_conditions = [c for c in conditions if len(c) > LONG_CONDITION]
    primary = [trial.get("title", ""), ident.get("officialTitle", ""), *[c for c in conditions if len(c) <= LONG_CONDITION],
               *(cond.get("keywords") or [])]
    if proto:  # ClinicalTrials.gov
        desc = proto.get("descriptionModule") or {}
        elig = str((proto.get("eligibilityModule") or {}).get("eligibilityCriteria") or "")
        inclusion = EXCLUSION_SPLIT.split(elig, maxsplit=1)[0]
        rest = [desc.get("briefSummary", ""), desc.get("detailedDescription", ""), inclusion,
                *_strings(proto.get("armsInterventionsModule")), *_strings(proto.get("outcomesModule"))]
        return " \n".join(map(str, primary)) + "[LONG]" + " \n".join(long_conditions), strip_contraception(" \n".join(map(str, rest + long_conditions))) + "\n[INCLUSION]" + strip_contraception(inclusion)
    # CTIS / EudraCT: read every text field except exclusion criteria (EudraCT code E.4).
    fields = raw.get("fields")
    if isinstance(fields, list):
        rest = [" ".join(_strings(row[3] if len(row) > 3 else [])) for row in fields
                if isinstance(row, list) and len(row) > 1 and not str(row[1]).startswith("E.4")]
        inclusion = " ".join(" ".join(_strings(row[3])) for row in fields if isinstance(row, list) and len(row) > 3 and str(row[1]).startswith("E.3"))
    else:
        rest = _strings(raw, skip_key=lambda k: "exclusion" in k.lower())
        inclusion = " ".join(s for k, v in _walk(raw) if "inclusion" in k.lower() for s in _strings(v))
    return " \n".join(map(str, primary)) + "[LONG]" + " \n".join(long_conditions), strip_contraception(" \n".join(rest + long_conditions)) + "\n[INCLUSION]" + strip_contraception(inclusion)


def _walk(value: Any, key: str = ""):
    if isinstance(value, dict):
        for k, v in value.items():
            yield k, v
            yield from _walk(v, k)
    elif isinstance(value, list):
        for v in value:
            yield from _walk(v, key)


def _terms(regex: re.Pattern, text: str) -> set[str]:
    return {m.group(0).lower() for m in regex.finditer(text)}


# A trial of another disease that measures sperm, semen or ovarian reserve only to check a drug's safety
# (filgotinib in arthritis, atrasentan in kidney disease, thalidomide in Crohn's disease) is not a fertility
# trial. It is recognised by conditions with no reproductive word in them and no aim to treat, protect or
# preserve fertility in its title or summary.
REPRODUCTIVE_CONDITION = re.compile(
    r"fertil|sterility|pcos|pco\b|polycystic|ovar|sperm|semen|zoosperm|embryo|oocyte|\begg|implantation|endometri|ovulat|"
    r"hypogonad|luteal|\bivf\b|\bicsi\b|\biui\b|\bfet\b|\bart\b|pregnan|varicocele|uter|adenomyosis|asherman|gonad|\bpoi\b|"
    r"\bpof\b|follic|reproduct|miscarriage|\brif\b|\brpl\b|assisted|ohss|hyperstimulation|testic|androgen|testosterone|"
    r"oligo|astheno|terato|hcg|gonadotrop|menstru|amenorrh|prolactin|azoo|blastocyst|cryopreserv|oocyte don|egg don|"
    r"klinefelter|turner|hysteroscop|hysterosalping|vasectomy|genital|genitourinary|thin endometrium|poor respon", re.I)
FERTILITY_AIM = re.compile(
    r"\b(?:preserv\w*|protect\w*|restor\w*|improv\w*|enhanc\w*|increas\w*|boost\w*|optimi[sz]\w*|rescue|treat(?:ment|ing)?|"
    r"therap\w*|promot\w*|prevent\w*|reduc\w*|support\w*|stimulat\w*|induc\w*|trigger\w*|achiev\w*)\b[^.]{0,60}"
    r"\b(?:fertility|infertil\w*|subfertil\w*|pregnan\w*|ovarian (?:reserve|function|response)|sperm\w*|semen|spermatogenesis|"
    r"ovulation|live birth|conception|oocyte\w*|embryo\w*|gonad\w*)", re.I)


FERTILITY_STEP = re.compile(r"embryo|\bFET\b|\bIVF\b|\bICSI\b|oocyte|egg retrieval|ovum pick|ovarian stimulation|controlled ovarian|"
                            r"blastocyst|euploid|h[iy]s?t\w{0,4}roscop|hysterosalping|insemination|\bIUI\b|luteal", re.I)
CANCER_PROTECTION = re.compile(r"\b(?:treated with|undergoing|receiving|after|before|during)\s+(?:\w+\s+){0,2}"
                               r"(?:131I|I-131|radio-?iodine|radioactive iodine|chemotherap\w*|radiotherap\w*|gonadotoxic)", re.I)


def _safety_check_only(trial: dict) -> bool:
    conditions = " | ".join(str(c) for c in trial.get("conditions") or [])
    if not conditions.strip() or REPRODUCTIVE_CONDITION.search(conditions):
        return False
    title = str(trial.get("title") or "")
    if FERTILITY_STEP.search(title) or CANCER_PROTECTION.search(title):
        return False  # an IVF step, or a drug given to protect fertility during cancer treatment
    if re.search(r"obes|overweight", conditions, re.I) and re.search(r"fertil|pregnan|concei", title, re.I):
        return False  # weight-related treatment aimed at conceiving
    desc = ((trial.get("raw") or {}).get("protocolSection") or {}).get("descriptionModule") or {}
    text = f"{trial.get('title') or ''}. {desc.get('briefSummary') or ''}"
    return not FERTILITY_AIM.search(text)


def fertility_relevance(trial: dict) -> tuple[bool, str]:
    primary, rest = _sections(trial)
    rest_body, _, inclusion = rest.partition("[INCLUSION]")
    primary, _, long_conditions = primary.partition("[LONG]")
    p_kw = _terms(KEYWORD_RE, primary)
    # Long condition descriptions count for fertility-treatment terms (sperm DNA, assisted reproduction …),
    # not for a passing "may contribute to infertility" in a description of another disease.
    p_ctx = _terms(CONTEXT_RE, primary) | _terms(TEXT_RE, strip_contraception(long_conditions))
    off = sorted({m.group(0).lower() for m in OFF_TOPIC_RE.finditer(primary)})
    if p_kw:
        if any(c in primary.lower() for c in ACRONYM_CLASHES) and p_kw <= {"ivf", "icsi", "iui"}:
            return False, "IVF here means a heart condition"
        return True, f"title/conditions name {sorted(p_kw)[0]}"
    if off:
        return False, f"about {off[0]}, not fertility treatment"
    if p_ctx:
        if _safety_check_only(trial):
            return False, f"{sorted(p_ctx)[0]} is measured only as a safety check in another disease"
        return True, f"title/conditions are about {sorted(p_ctx)[0]}"
    r_ctx = _terms(TEXT_RE, rest_body)
    i_kw = _terms(KEYWORD_RE, inclusion)
    if i_kw and r_ctx:
        return True, f"inclusion criteria require {sorted(i_kw)[0]} ({sorted(r_ctx)[0]})"
    r_kw = _terms(KEYWORD_RE, rest_body)
    if r_kw and len(r_ctx) >= 2:
        return True, f"record describes {sorted(r_kw)[0]} with {', '.join(sorted(r_ctx)[:2])}"
    return False, "no fertility treatment in the record"
