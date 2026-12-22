"""Indications named in a trial's inclusion criteria, beyond the conditions its registry lists.

A registry's condition field is often broad ("Infertility", "Solid tumours"), while the inclusion criteria
say who is actually enrolled ("women with PCOS", "poor responders by the Bologna criteria", "NSCLC, SCLC or
breast cancer"). Those groups are indications too. They are taken only from inclusion criteria (never from
exclusion criteria), a term that is negated in its criterion ("no endometriosis", "without PCOS", "other
than male factor") is left out, and so is anything the registry's conditions already name. Each one keeps
the criterion it came from, so the site can show the evidence.
"""
from __future__ import annotations

import re

from app.relevance import _strings, _walk

# The heading where exclusion criteria start, including variants in translated records ("Exclusive criteria:").
EXCLUSION_HEADING = re.compile(r"exclu\w*\s+criteri|criteri\w*\s+(?:for|of)\s+(?:exclu|non-?entry|not entering)|non-?inclusion criteri|"
                               r"exit (?:criteri|condition)|criteria for leaving|lack of entry|non-?entry", re.I)
# Exclusion wording inside a criterion: the sentence that holds it, and everything after, is left out.
EXCLUSION_CUE = re.compile(r"\b(?:(?:will be |are )?rejected|exclusions?|excluded|exclude|not (?:be )?included|hypersensitivity|allerg(?:y|ic))\b", re.I)

MAX_INDICATIONS = 8

# (label shown on the site, pattern, words that mean the same thing when found among the conditions)
TERMS: list[tuple[str, str, tuple[str, ...]]] = [
    ("Polycystic ovary syndrome", r"polycystic ovar(?:y|ian) (?:syndrome|disease|morphology)|\bPCOS\b|\bPCOD\b", ("polycystic", "pcos")),
    ("Endometriosis", r"\bendometrio(?:sis|ma|tic)\b", ("endometrio",)),
    ("Adenomyosis", r"\badenomyosis\b", ("adenomyosis",)),
    ("Poor ovarian response", r"poor (?:ovarian )?respon(?:se|ders?)|low (?:ovarian )?respon(?:se|ders?)|bologna criteria|poseidon", ("poor respon", "poor ovarian", "low respon")),
    ("Diminished ovarian reserve", r"diminished ovarian reserve|decreased ovarian reserve|reduced ovarian reserve|low ovarian reserve|\bDOR\b", ("ovarian reserve",)),
    ("High ovarian response / OHSS risk", r"high (?:ovarian )?respon(?:se|ders?)|hyper-?respon(?:se|ders?)|(?:at |high )risk (?:of|for) (?:developing )?(?:OHSS|ovarian hyperstimulation)", ("hyperstimulation", "ohss", "high respon")),
    ("Recurrent implantation failure", r"recurrent implantation failure|repeated implantation failure|\bRIF\b", ("implantation failure",)),
    ("Recurrent pregnancy loss", r"recurrent (?:pregnancy loss|miscarriages?|spontaneous abortions?)|repeated (?:pregnancy loss|miscarriages?)|habitual abortion|\bRPL\b", ("pregnancy loss", "miscarriage", "abortion")),
    ("Unexplained infertility", r"unexplained (?:infertility|subfertility)", ("unexplained",)),
    ("Male factor infertility", r"male[- ]factor|oligo-?(?:astheno-?)?(?:terato-?)?zoospermi|asthenozoospermi|teratozoospermi|azoospermi|\bOAT\b", ("male", "sperm")),
    ("Tubal factor infertility", r"tubal (?:factor|infertility|occlusion|obstruction)|hydrosalpin", ("tubal", "hydrosalpin")),
    ("Anovulation / ovulatory disorder", r"\banovulat|ovulatory (?:dysfunction|disorder)|oligo-?ovulat|oligo-?anovulat|WHO (?:group|type|class) (?:II|2)\b", ("ovulat",)),
    ("Hypogonadotropic hypogonadism", r"hypogonadotrop(?:h)?ic hypogonadism|WHO (?:group|type|class) (?:I|1)\b", ("hypogonadotrop",)),
    ("Premature ovarian insufficiency", r"premature ovarian (?:insufficiency|failure)|primary ovarian insufficiency|\bPOI\b", ("ovarian insufficiency", "ovarian failure")),
    ("Thin endometrium", r"thin endometri|endometrial thickness (?:of )?(?:<|less than|below|≤)", ("thin endometri",)),
    ("Intrauterine adhesions", r"intrauterine adhesions?|asherman", ("adhesion", "asherman")),
    ("Uterine fibroids", r"\b(?:uterine )?(?:fibroids?|leiomyomas?|myomas?)\b", ("fibroid", "leiomyom", "myoma")),
    ("Uterine factor infertility", r"absolute uterine factor|uterine factor infertility|uterine agenesis|MRKH|Mayer-?Rokitansky", ("uterine factor", "uterine")),
    ("Luteal phase deficiency", r"luteal phase (?:defect|deficiency|insufficiency)", ("luteal",)),
    ("Hyperprolactinaemia", r"hyperprolactin", ("prolactin",)),
    ("Thyroid autoimmunity", r"thyroid autoimmunity|anti-?(?:thyroid peroxidase|TPO) antibod|autoimmune thyroid|Hashimoto", ("thyroid",)),
    ("Subclinical hypothyroidism", r"subclinical hypothyroid", ("hypothyroid",)),
    ("Vitamin D deficiency", r"vitamin D (?:deficien|insufficien)|25-?(?:OH|hydroxy) ?(?:vitamin )?D (?:<|less than|below|≤)", ("vitamin d",)),
    ("Obesity", r"\bobes(?:e|ity)\b|BMI\s*(?:≥|>=|>|of at least|above|over)\s*(?:30|35|40)", ("obes",)),
    ("Insulin resistance", r"insulin resistan", ("insulin",)),
    ("Varicocele", r"\bvaricocele", ("varicocele",)),
    ("Klinefelter syndrome", r"klinefelter", ("klinefelter",)),
    ("Turner syndrome", r"turner(?:'s|’s)? syndrome", ("turner",)),
    ("Antiphospholipid syndrome", r"antiphospholipid", ("antiphospholipid",)),
    ("Thrombophilia", r"thrombophilia", ("thrombophilia",)),
    ("Chronic endometritis", r"chronic endometritis", ("endometritis",)),
    # Fertility preservation before cancer treatment: the cancers enrolled are indications too.
    ("Breast cancer", r"breast cancer|breast carcinoma", ("breast",)),
    ("Lymphoma", r"\blymphoma", ("lymphoma",)),
    ("Leukaemia", r"\bleuk(?:a)?emia", ("leuk",)),
    ("Non-small cell lung cancer", r"non-?small[- ]cell lung|\bNSCLC\b", ("lung",)),
    ("Small cell lung cancer", r"(?<!non-)(?<!non )\bsmall[- ]cell lung|\bSCLC\b", ("lung",)),
    ("Ovarian cancer", r"ovarian (?:cancer|carcinoma)", ("ovarian cancer", "ovarian carcinoma")),
    ("Cervical cancer", r"cervical (?:cancer|carcinoma)(?! screening)", ("cervical",)),
    ("Endometrial cancer", r"endometrial (?:cancer|carcinoma)|atypical endometrial hyperplasia", ("endometrial cancer", "endometrial carcinoma", "hyperplasia")),
    ("Testicular cancer", r"testicular (?:cancer|carcinoma|germ cell)", ("testicular",)),
]
COMPILED = [(label, re.compile(rx, re.I), same) for label, rx, same in TERMS]
# Conditions that criteria mostly name to rule out (fibroids, thrombophilia, …): taken only from a short,
# itemised criterion, never from a long paragraph where inclusions and exclusions run together.
COMORBIDITY = {"Uterine fibroids", "Adenomyosis", "Hyperprolactinaemia", "Thyroid autoimmunity", "Subclinical hypothyroidism",
               "Vitamin D deficiency", "Obesity", "Insulin resistance", "Varicocele", "Antiphospholipid syndrome", "Thrombophilia",
               "Chronic endometritis", "Intrauterine adhesions", "Klinefelter syndrome", "Turner syndrome"}
SHORT_CRITERION = 200
NEGATION = re.compile(r"\b(?:no|not|negative|cases of|non|without|absence of|absent|free of|excluding|except|other than|rather than|nor|neither|"
                      r"never|negative for|ruled out|exclusion of|history of no|normal|lack of|corrected|treated|controlled)\b[^;:.]{0,150}$", re.I)
# Exclusion wording inside an inclusion paragraph: what follows it is not an inclusion requirement.
# A sentence saying who is left out ("Women with endometriosis … are excluded") is dropped whole; a
# condition clause ("… and will not be included if there are fibroids") is cut off where it starts.
EXCLUDED_SENTENCE = re.compile(r"\b(?:will not be (?:included|enrolled|eligible)|not be (?:included|enrolled)|(?:are|is|will be|be|were) excluded|"
                               r"exclusion|not eligible|ineligible|contraindicat)", re.I)
CONDITION_CLAUSE = re.compile(r"\b(?:in case of|if there (?:is|are|was|were)|unless|except)\b", re.I)
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
NEGATED_AFTER = re.compile(r"^[^;:.]{0,120}?\b(?:(?:were|was|are|is|be|been)(?: all)? (?:rull?ed out|excluded|rejected|removed|eliminated|absent|not present)|rull?ed out|not allowed)\b", re.I)
NEGATIVE_START = re.compile(r"^\W*(?:no|not|none|absence|absent|without|lack|free of|normal|cases of)\b", re.I)
CRITERION_SPLIT = re.compile(r"\n+|(?:^|\s)(?:\d{1,2}[.)]|[a-z][.)]|[•·▪◦*-])\s+|;\s+")


def inclusion_text(trial: dict) -> str:
    """The trial's inclusion criteria, as its registry publishes them (never its exclusion criteria)."""
    raw = trial.get("raw") or {}
    proto = raw.get("protocolSection") or {}
    if proto:  # ClinicalTrials.gov: one text, inclusion first
        elig = str((proto.get("eligibilityModule") or {}).get("eligibilityCriteria") or "")
        return EXCLUSION_HEADING.split(elig, maxsplit=1)[0]
    fields = raw.get("fields")
    if isinstance(fields, list):  # EudraCT / CTIS: field E.3 is the inclusion criteria
        return "\n".join(" ".join(_strings(row[3])) for row in fields
                         if isinstance(row, list) and len(row) > 3 and str(row[1]).startswith("E.3"))
    parts = [s for k, v in _walk(raw) if "inclusion" in k.lower() and "exclusion" not in k.lower() for s in _strings(v)]
    # National registries (IRCT, …): rows of [label, text], often one "Inclusion/Exclusion criteria" row.
    for sec in raw.get("sections") or []:
        for row in (sec or {}).get("rows") or [] if isinstance(sec, dict) else []:
            if isinstance(row, list) and len(row) > 1 and "inclusion" in str(row[0]).lower():
                parts.append(re.sub(r"^\s*inclusion criteria\s*:?", "", str(row[1]), flags=re.I))
    return "\n\n".join(EXCLUSION_HEADING.split(p, maxsplit=1)[0] for p in parts)


LIST_MARK = re.compile(r"^\s*(?:\d{1,2}[.)-]|[a-z][.)]|[•·▪◦*\\-])\s*")


def _criteria(text: str) -> list[str]:
    text = re.sub(r"\b(e\.g|i\.e|vs|approx|incl)\.", r"\1", text, flags=re.I)  # abbreviations do not end a sentence
    out = []
    for c in CRITERION_SPLIT.split(text):
        c = LIST_MARK.sub("", c or "").strip(" \t-–—:")
        m = EXCLUSION_CUE.search(c)
        if m:  # keep only the sentences before the one that names who is left out
            head = c[:m.start()]
            cut = max(head.rfind(". "), head.rfind("؛"))
            # "… are included in the study. Cases of fibroids, … are excluded": the sentence is cut away
            c = head[:cut + 1] if cut >= 0 else ""
        if len(c) > 3:
            out.append(c)
    return out


def _already_listed(same: tuple[str, ...], label: str, conditions: str) -> bool:
    return label.lower() in conditions or any(w in conditions for w in same)


def inclusion_indications(trial: dict) -> list[dict]:
    """[{"term": label, "quote": the inclusion criterion that names it}], at most MAX_INDICATIONS."""
    text = inclusion_text(trial)
    if not text.strip():
        return []
    conditions = " | ".join(str(c) for c in trial.get("conditions") or []).lower()
    found: list[dict] = []
    seen: set[str] = set()
    for crit in _criteria(text):
        kept = []
        for sentence in SENTENCE_SPLIT.split(crit):
            if EXCLUDED_SENTENCE.search(sentence):
                continue  # a sentence that names who is excluded is left out whole
            kept.append(CONDITION_CLAUSE.split(sentence, maxsplit=1)[0])
        crit = " ".join(kept).strip()
        if len(crit) < 4 or NEGATIVE_START.match(crit):
            continue
        for label, rx, same in COMPILED:
            if label in seen or (label in COMORBIDITY and len(crit) > SHORT_CRITERION):
                continue
            for m in rx.finditer(crit):
                if NEGATION.search(crit[:m.start()]) or NEGATED_AFTER.match(crit[m.end():]):
                    break  # negated where first named: later mentions in the criterion share that context
                seen.add(label)
                if not _already_listed(same, label, conditions):
                    quote = crit if len(crit) <= 220 else crit[:217].rsplit(" ", 1)[0] + "…"
                    found.append({"term": label, "quote": quote})
                break
    return found[:MAX_INDICATIONS]
