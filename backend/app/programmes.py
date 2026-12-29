"""Company-reported fertility programmes: development work that companies describe in their press releases and
investor decks, whether or not the work is in a trial registry.

Every article and deck that the news agent and the deck reader open is passed here, including the ones that
name no trial or drug in the database (those used to be set aside). A sentence is kept when it is about
fertility and about clinical development (a phase, first patient, enrolment, results, IND/CTA, a planned
start). Each kept sentence is a "mention" of a programme:

* the programme is named by its research code ("RPN-002", "FB301") or a drug in the database; when the
  company names neither, it is "Undisclosed class – <company>";
* a mention that reports clinical results and names no registered trial (no NCT/EU number, no trial name
  in the database) is a non-registered clinical trial result; the drug page shows it under that heading;
* a programme whose drug later appears in a registered trial of the same company is linked to that trial.
"""
from __future__ import annotations

import re
from hashlib import sha1

RULES_VERSION = 1  # raise when the extraction rules change: programmes are then rebuilt from what is read again
MAX_MENTIONS_PER_PROGRAMME = 12
MAX_SENTENCE = 360

# Collected during one run of the news agent (articles) and the deck reader (decks): list of mentions.
COLLECTED: list[dict] = []

FERTILITY = re.compile(
    r"\b(infertil\w*|subfertil\w*|fertility|in vitro fertili[sz]ation|\bivf\b|\bicsi\b|assisted reproduct\w*|embryo transfer|"
    r"frozen embryo|embryo implantation|implantation (?:failure|rate)|ovarian stimulation|controlled ovarian|ovulation induction|"
    r"luteal (?:phase )?support|live birth\w*|clinical pregnancy|pregnancy rate|poor (?:ovarian )?responders?|ovarian reserve|"
    r"premature ovarian insufficiency|\bpoi\b|pcos|polycystic ovary|anovulat\w*|intrauterine insemination|\biui\b|oocyte\w*|"
    r"male infertility|sperm\w*|azoospermi\w*|oligozoospermi\w*|spermatogenesis|hypogonadotropic|recurrent implantation|"
    r"recurrent (?:pregnancy loss|miscarriage)|reproductive health|egg retrieval|uterine contractility|thin endometrium)\b", re.I)
DEVELOPMENT = re.compile(
    r"\b(phase\s*(?:1/2|2/3|1b/2a|2a/b|1b|2a|2b|3b|[123]|i{1,3}|iv)\b|first[- ]in[- ]human|proof[- ]of[- ]concept|pivotal|"
    r"first (?:patient|participant|subject)s?|enrol\w*|enroll\w*|randomi[sz]ed|dosed|topline|top-line|readout|"
    r"clinical (?:trial|study|program\w*)|(?:advanc\w*|progress\w*|enter\w*|mov\w* into) (?:the |its |our )?clinical development|\bIND\b|\bCTA\b|investigational new drug|trial (?:initiat\w*|start\w*)|"
    r"(?:study|trial) (?:met|showed|demonstrated|achieved|completed)|interim analysis|(?:the|this|our|its) (?:\w+ )?(?:study|trial)\b|"
    r"\bscreening (?:finished|complete\w*))", re.I)
NOT_FERTILITY = re.compile(r"\b(contracepti\w*|menopaus(?!al gonadotrop)\w*|hot flash\w*|osteoporosis|oncology|tumou?r|cancer|carcinoma|"
                           r"rheumatoid|psoriasis|hypertension|alzheimer|obesity drug|weight loss)\b", re.I)
# Results reported (past tense, an outcome), not a study that is designed to measure one.
RESULTS = re.compile(
    r"\b(met (?:its|the|both|all) (?:\w+ )?(?:primary|secondary|co-primary)|(?:data|results?|study|trial) (?:showed|show|demonstrated|"
    r"demonstrate|confirmed|confirm|indicated|suggest(?:ed)?|support(?:ed)?)|demonstrated|showed|was (?:safe|well tolerated)|"
    r"were (?:safe|well tolerated)|(?:safe and )?well[- ]tolerated|statistically significant|positive (?:topline |top-line |interim )?"
    r"(?:results|data)|topline results|top-line results|first live birth|(?:first |initial )?pregnancies|achieved)\b", re.I)
FUTURE = re.compile(r"\b(will|expected|expects|plans?|planned|anticipat\w*|intends?|aims? to|to (?:start|begin|initiate)|"
                    r"designed to|to evaluate|to assess|is evaluating|are evaluating)\b", re.I)
# Not facts about the programme: quotes, boilerplate, meeting logistics.
# quotations: a quoted passage, or a piece of one (an opening or closing mark left over); not ("ReproNovo")
NOISE = re.compile(r"[“\"][^”\"]{20,}[”\"]|^[^“\"]*[”]|[“][^”]*$|^[^\"]*\"[^\"]*$|\b(?:said|says|shares|shared|explains|explained|notes|noted|adds)\s+(?:Dr|Prof|Mr|Ms|Mrs)\b|\b(said|says|commented|added)\b|^about (?:the |our )?[A-Z]|\bbooth\b|\bwebinar\b|"
                   r"\bforward[- ]looking\b|\bregistered trademark|\bsymposium\b|\bjoin us\b", re.I)
# A literature or guideline article (a company blog reviewing others' studies): its citations give it away.
CITATION = re.compile(r"\bet al\b|doi\.org/|\b(?:19|20)\d{2};\s*\d+\s*(?:\(\d+\))?\s*:\s*\d+|practice committee|\bguidelines?\b|"
                      r"\bmeta-analys[ie]s\b|systematic review|\bcohort study\b|\bretrospective (?:study|analysis)\b", re.I)
REVIEW_ARTICLE_CITES = 2
# Sentences about other people's research, not the company's programme.
OTHERS_RESEARCH = re.compile(r"\b(?:the|this|that|a|one) (?:\w+ )?(?:study|studies|trial|trials|analysis|review|cohort) (?:detected|found|reported|"
                             r"observed|showed|suggest\w*)|\b(?:randomi[sz]ed )?(?:trials|studies) (?:have|has) (?:yet|not|shown|suggested|found)|"
                             r"\bevidence (?:suggests|shows|is)|\bit (?:is|remains) (?:unclear|unknown)|\bguidelines?\b|\bet al\b|doi\.org", re.I)


def _own_work(s: str, company: str) -> bool:
    """The sentence says the work is the company's: its name, "we/our", "the company", "its"."""
    first = re.escape(re.split(r"[\s.,(]", company.strip())[0])
    return bool(re.search(rf"\b(?:{first}|we|our|the company|the company[’']s|its)\b", s, re.I))


# A named product: "for Fertilo, the company's lead program", "Fertilo™", "GB-hMG".
PRODUCT = re.compile(r"\b(?:for|of|with|called|named)\s+([A-Z][\w-]{2,20})(?:™|®)?,?\s+(?:the|a|an|its|our)\s+(?:company[’']s\s+)?"
                     r"(?:lead\s+|investigational\s+|novel\s+|first\s+)?(?:program\w*|product|candidate|therap\w*|drug|asset|compound)|"
                     r"\b([A-Z][a-zA-Z]{2,20})(?:™|®)|\b([A-Z]{1,4}-[a-z]?[A-Z]{1,4}[a-z]?[A-Z]*)\b")
MILESTONES: list[tuple[str, re.Pattern]] = [
    ("IND / CTA", re.compile(r"\b(\bIND\b|\bCTA\b|investigational new drug|clinical trial (?:application|approval))\b", re.I)),
    ("Approval", re.compile(r"\b(?:approved (?:by|in|for)|marketing authori[sz]ation|approval (?:of|from|by))\b", re.I)),
    ("Results", re.compile(r"\b(topline|top-line|results?|data|met (?:its|the) primary|demonstrated|showed|first live birth|first pregnanc\w*|initial pregnanc\w*)\b", re.I)),
    ("Trial completed", re.compile(r"\b(?:completion of (?:its|the) (?:\w+ ){0,4}(?:trial|study)|(?:trial|study) (?:was |has been )?completed|completes? (?:its |the )?(?:\w+ ){0,3}(?:trial|study))\b", re.I)),
    ("First patient dosed", re.compile(r"\bfirst (?:patient|participant|subject)s? (?:has been |have been |was |were )?(?:dosed|enrolled|randomi[sz]ed|treated)\b", re.I)),
    ("Enrolment complete", re.compile(r"\b(?:completion of (?:enrol\w*|enroll\w*|screening|recruitment)|(?:enrol\w*|enroll\w*|recruitment) (?:is |was |has been )?complet\w*)\b", re.I)),
    ("Started", re.compile(r"\b(initiat\w*|started|commenced|launched|began)\b", re.I)),
    ("Planned", re.compile(r"\b(plan(?:s|ned)? to|plans? (?:a|an|the)\b|planned (?:for )?(?:[hq][1-4] )?20\d\d|expect(?:s|ed)? to|will (?:start|begin|initiate)|anticipat\w*)\b", re.I)),
]
PHASE = re.compile(r"\b(?:phase|ph\.?)\s*(1/2|2/3|1b/2a|2a/b|1b|2a|2b|3b|[123]|i{1,3}(?:/i{1,3})?|iv)\b", re.I)
ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "i/ii": "1/2", "ii/iii": "2/3"}
# Research codes: letters and digits ("RPN-002", "FB301", "SHR7280", "LY01005", "OXO-001").
CODE = re.compile(r"(?<![\w-])([A-Z]{1,6}-?\d{2,6}[A-Z]?)(?![\w-])")
CODE_STOP = re.compile(r"^(?:NCT|COVID|SARS|ISO|ICH|GCP|CE|EU|US|FY|Q|H|HY|IVF|ICSI|MII|ESHRE|ASRM|ESMO|JPM|WHO|AMH|FSH|LH|HCG|BMI|PGT|"
                       r"CYP|IL|CD|TNF|HER|PD|EGFR|BRCA|ORR|OS|PFS|HR|CI|SD|IQR|N|P|V|R|T|M|D|A|B|C|E|F|G|K|L|S|W|X|Y|Z)-?\d", re.I)
TRIAL_ID = re.compile(r"\bNCT\d{8}\b|\b(?:19|20)\d{2}-\d{6}-\d{2}(?:-\d{2})?\b|\bISRCTN\d{8}\b|\bIRCT\d{8,}N\d+\b|\bACTRN\d{14}\b", re.I)
INDICATION = [
    ("IVF / assisted reproduction", re.compile(r"\b(ivf|icsi|in vitro fertili[sz]ation|assisted reproduct\w*|embryo transfer|ovarian stimulation|controlled ovarian|egg retrieval)\b", re.I)),
    ("Male infertility", re.compile(r"\b(male infertility|sperm\w*|azoospermi\w*|oligozoospermi\w*|spermatogenesis|men with low)\b", re.I)),
    ("Recurrent implantation failure", re.compile(r"\b(recurrent implantation|implantation failure)\b", re.I)),
    ("Recurrent pregnancy loss", re.compile(r"\b(recurrent (?:pregnancy loss|miscarriage))\b", re.I)),
    ("Polycystic ovary syndrome", re.compile(r"\b(pcos|polycystic ovary)\b", re.I)),
    ("Premature ovarian insufficiency", re.compile(r"\b(premature ovarian insufficiency|\bpoi\b)\b", re.I)),
    ("Poor ovarian response", re.compile(r"\b(poor (?:ovarian )?responders?|ovarian reserve)\b", re.I)),
    ("Ovulation induction", re.compile(r"\b(ovulation induction|anovulat\w*)\b", re.I)),
    ("Embryo implantation", re.compile(r"\b(uterine contractility|embryo implantation|implantation rate)\b", re.I)),
    ("Female infertility", re.compile(r"\b(infertil\w*|subfertil\w*|fertility)\b", re.I)),
]


def _phase(text: str) -> str | None:
    m = PHASE.search(text)
    if not m:
        return None
    v = m.group(1).lower()
    return f"Phase {ROMAN.get(v, v)}"


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\b(e\.g|i\.e|vs|approx|inc|ltd|corp|co|no|dr|mr|ms|al|u\.s|u\.k|u\.s\.a|st)\.", lambda m: m.group(0).replace(".", "∯"), text, flags=re.I)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z“\"(])|\n+|\s·\s", text)
    return [re.sub(r"\s+", " ", p.replace("∯", ".")).strip() for p in parts if len(p.strip()) > 30]


def _milestone(s: str) -> str | None:
    for label, rx in MILESTONES:
        if rx.search(s):
            if label == "Results" and FUTURE.search(s):
                continue  # "results are expected in 2027" is a plan, not results
            return label
    return None


def _reports_results(s: str) -> bool:
    return bool(RESULTS.search(s)) and not FUTURE.search(s)


def _products(s: str) -> list[str]:
    out = []
    for m in PRODUCT.finditer(s):
        name = next(g for g in m.groups() if g)
        if name.lower() in {"the", "phase", "company", "study", "trial", "this", "our"} or CODE_STOP.match(name):
            continue
        if name not in out:
            out.append(name)
    return out


def _codes(s: str) -> list[str]:
    out = []
    for c in CODE.findall(s):
        if CODE_STOP.match(c) or re.fullmatch(r"(?:19|20)\d{2}", c[-4:]) and not re.search(r"[A-Z]{2,}", c[:-4]):
            continue
        if c not in out:
            out.append(c)
    return out


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())  # FB-301 = FB301 = FB 301


def programme_id(company: str, name: str) -> str:
    return "p-" + sha1(f"{company.lower()}|{_norm(name)}".encode()).hexdigest()[:12]


BROAD_DRUG = re.compile(r"/|\b(?:cells?|exosomes?|plasma|platelet|probiotic\w*|vitamin|supplement\w*|extract|herbal|"
                        r"granules?|decoction|antioxidant\w*|omega|inositol)\b", re.I)
CODED_NAME = re.compile(r"^(?:[A-Z]{1,6}-?\d{2,6}[A-Z]?|[A-Z]{1,4}-[a-z]?[A-Z]{1,4}[a-z]?[A-Z]*)$")


def mentions_from_text(company: str, text: str, source: dict, m: dict) -> list[dict]:
    """The development sentences of one article or deck; `source`: {url, title, date, kind, page?}.
    `m` is the news agent's matchers (drug name patterns, trial index, trial names)."""
    from app.news_summary import _strip_lead  # datelines and bylines at the start of a sentence
    if source.get("kind") not in ("presentation", "report") and len(CITATION.findall(text or "")) >= REVIEW_ARTICLE_CITES:
        return []  # a review of guidelines and published studies, not news of the company's own programmes
    found: list[dict] = []
    seen: set[str] = set()
    sentences = [_strip_lead(x, "") for x in _sentences(text or "")]  # datelines and bylines only (the headline stays)
    # The article's main programme: named in its headline or first sentences. A sentence that names no
    # programme of its own ("The study continues to enrol …") is about it.
    head = " ".join([source.get("title") or ""] + sentences[:3])
    lead = (_codes(head) or _products(head) or [None])[0]
    lead_drugs: list[str] = []
    own_trials = ((m.get("by_company") or {}).get(company) or {}).get("trials") or set()
    head_trials = [[t for t in ids if t in own_trials] for acr, ids in (m.get("acronyms") or {}).items()
                   if re.search(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", head)]  # trial names: the company's own trials
    for ids in head_trials:
        for t in ids:
            lead_drugs += (m.get("trial_drugs") or {}).get(t, [])
            lead = lead or next((n for n in (m.get("trial_programme") or {}).get(t, []) if CODED_NAME.match(n)), None)
    # Codes the article ties to a drug: "RPN-002 (nolasiban)", "leflutrozole (RPN-001)".
    code_drug: dict[str, str] = {}
    whole = " ".join(sentences)
    for did, pats in (m.get("drug_terms") or {}).items():
        for rx, _n, is_code in pats:
            if is_code:
                continue
            for hit in rx.finditer(whole):
                around = whole[max(0, hit.start() - 25):hit.end() + 25]
                for c in _codes(around):
                    if re.search(re.escape(c) + r"\s*\(\s*" + re.escape(hit.group(0)) + r"|" + re.escape(hit.group(0)) + r"\s*\(\s*" + re.escape(c), around):
                        code_drug.setdefault(_norm(c), did)
    if lead:  # the drug a coded lead belongs to (RPN-002 is nolasiban)
        if _norm(lead) in code_drug:
            lead_drugs.append(code_drug[_norm(lead)])
        for did, pats in (m.get("drug_terms") or {}).items():
            if any(is_code and rx.search(lead) for rx, _n, is_code in pats):
                lead_drugs.append(did)
    if not lead and lead_drugs:
        lead = (m.get("drug_names") or {}).get(lead_drugs[0], lead_drugs[0])
    if not lead:
        for did, pats in (m.get("drug_terms") or {}).items():
            if any(is_code and rx.search(head) for rx, _n, is_code in pats):
                lead = next(n for rx, n, is_code in pats if is_code and rx.search(head))
                break
    slides = source.get("kind") in ("presentation", "report")  # slide lines stand alone: nothing is carried over
    if slides:
        lead, lead_drugs = None, []
    last_kept = -9
    named: list[str] = []  # programmes this article has named so far
    for i, s in enumerate(sentences):
        # A development sentence right after a kept one continues it ("The company plans a Phase 3 trial in 2027.")
        follows = i == last_kept + 1 and not slides
        if not s or len(s) > 900 or not (FERTILITY.search(s) or follows) or not DEVELOPMENT.search(s) or NOT_FERTILITY.search(s) or NOISE.search(s) \
                or OTHERS_RESEARCH.search(s):
            continue
        last_kept = i
        key = s.lower()[:100]
        if key in seen:
            continue
        seen.add(key)
        trial_ids = []
        for hit in TRIAL_ID.findall(s):
            ref = m.get("trial_index", {}).get(hit.upper())
            trial_ids.append(ref["registry_id"] if ref else hit.upper())
        for acr, ids in (m.get("acronyms") or {}).items():
            if re.search(r"(?<![\w-])" + re.escape(acr) + r"(?![\w-])", s):
                info = (m.get("by_company") or {}).get(company) or {}
                trial_ids += [t for t in ids if t in (info.get("trials") or set())]
        trial_drugs = sorted({d for t in trial_ids for d in (m.get("trial_drugs") or {}).get(t, [])})
        drug_ids = list(trial_drugs)
        if not drug_ids:  # a drug named in the sentence (a code anywhere; a drug name only as the subject of the work)
            for did, pats in (m.get("drug_terms") or {}).items():
                for rx, _name, is_code in pats:
                    hit = rx.search(s)
                    if hit and not is_code and BROAD_DRUG.search((m.get("drug_names") or {}).get(did, did)):
                        continue  # "stem cells", "probiotics", "vitamin D": a class, not the programme's drug
                    if hit and (is_code or not re.search(r"\b(?:low|high|serum|levels? of|deficien\w*)\s+$", s[:hit.start()], re.I)):
                        drug_ids.append(did)
                        break
        codes = _codes(s)
        drug_ids += [code_drug[_norm(c)] for c in codes if _norm(c) in code_drug and code_drug[_norm(c)] not in drug_ids]
        products = _products(s)
        code_of_drug = next((n for did in drug_ids for _rx, n, is_code in m["drug_terms"].get(did, []) if is_code and re.search(re.escape(n), s, re.I)), None)
        trial_name = next((n for t in trial_ids for n in (m.get("trial_programme") or {}).get(t, []) if CODED_NAME.match(n)), None)
        lead_here = lead if not trial_drugs or set(trial_drugs) & set(lead_drugs) or not lead_drugs else None
        # A programme named earlier in the article, mentioned again by name or as "the trial" / "the study"
        again = None if slides else next((n for n in named if re.search(r"(?<![\w-])" + re.escape(n) + r"(?![\w-])", s)), None)
        if not again and named and not slides and re.match(r"^(?:the|this) (?:\w+ )?(?:trial|study|program\w*|therapy|candidate)\b", s, re.I):
            again = named[-1]
        lead_here = again or lead_here
        if trial_drugs and not trial_name and not lead_here:
            trial_name = (m.get("drug_names") or {}).get(trial_drugs[0], trial_drugs[0])
        name = (codes[0] if codes else None) or code_of_drug or (products[0] if products else None) or trial_name or lead_here \
            or ((m.get("drug_names") or {}).get(drug_ids[0], drug_ids[0]) if drug_ids else None) or f"Undisclosed class – {company}"
        if name == lead_here and not drug_ids:
            drug_ids = sorted(set(lead_drugs))
        own = code_drug.get(_norm(name)) or (sorted(set(lead_drugs))[0] if name == lead_here and len(set(lead_drugs)) == 1 else None)
        if name.startswith("Undisclosed") and not (_own_work(s, company) or follows or slides):  # a deck is the company's own
            continue  # an unnamed programme counts only when the sentence says it is the company's own work
        if not name.startswith("Undisclosed") and name not in named:
            named.append(name)
        if own:  # the programme's own drug, and only the trials that test it
            drug_ids = [own]
            trial_ids = [t for t in trial_ids if not (m.get("trial_drugs") or {}).get(t) or own in m["trial_drugs"][t]]
        phase = _phase(s)
        # A sentence naming several programmes ("RPN-001 (leflutrozole) … RPN-002 (nolasiban) …") counts for
        # each, with the drug and trials of that programme only.
        tdrugs = m.get("trial_drugs") or {}
        split = [(c, [code_drug[_norm(c)]] if _norm(c) in code_drug else []) for c in codes] if len(codes) > 1 else \
            [(name, sorted(set(drug_ids)))]
        for k, (pname, pdrugs) in enumerate(split):
            ptrials = sorted(set(trial_ids)) if len(split) == 1 else sorted(t for t in set(trial_ids) if set(tdrugs.get(t, [])) & set(pdrugs))
            part = s  # with several programmes, each takes its indication from its own part of the sentence
            if len(split) > 1:
                start = s.find(pname)
                nxt = s.find(split[k + 1][0], start + 1) if k + 1 < len(split) else -1
                part = s[start:nxt if nxt > start else len(s)] if start >= 0 else s
            found.append(_mention(company, pname, pdrugs, codes, ptrials, _phase(part) or phase, s, source, part))
    return found


def _mention(company, name, drug_ids, codes, trial_ids, phase, s, source, part=None) -> dict:
    return {
            "company": company, "programme": name, "undisclosed": name.startswith("Undisclosed class"),
            "drug_ids": drug_ids, "codes": codes, "trial_ids": trial_ids,
            "phase": phase, "milestone": _milestone(s), "results": _reports_results(s),
            "indications": [lab for lab, rx in INDICATION if rx.search(part or s)][:2],
            "text": s if len(s) <= MAX_SENTENCE else s[:MAX_SENTENCE - 1].rsplit(" ", 1)[0] + "…",
            "url": source.get("url"), "title": source.get("title"), "date": source.get("date"),
            "kind": source.get("kind", "press"), **({"page": source["page"]} if source.get("page") else {}),
    }


def collect(company: str, text: str, source: dict, m: dict) -> None:
    try:
        COLLECTED.extend(mentions_from_text(company, text, source, m))
    except Exception:  # never let this stop the news agent
        pass


def build(previous: list[dict], mentions: list[dict], trials: list[dict], drugs: list[dict]) -> list[dict]:
    """All programmes: earlier ones with tonight's mentions added, re-checked against today's dataset."""
    valid_trials = {t["registry_id"] for t in trials}
    alias = {}
    for t in trials:
        for r in t.get("registrations") or []:
            alias[r["id"]] = t["registry_id"]
    valid_drugs = {d["id"]: d["name"] for d in drugs}
    progs: dict[str, dict] = {}
    for p in previous or []:
        progs[p["id"]] = {**p, "mentions": list(p.get("mentions") or [])}
    for mn in mentions:
        pid = programme_id(mn["company"], mn["programme"])
        p = progs.setdefault(pid, {"id": pid, "company": mn["company"], "name": mn["programme"], "undisclosed": mn["undisclosed"],
                                   "mentions": []})
        if not any(x["url"] == mn["url"] and x["text"][:80] == mn["text"][:80] for x in p["mentions"]):
            p["mentions"].append({k: v for k, v in mn.items() if k not in ("company", "programme", "undisclosed")})
    # One programme under several names (its code, its drug's name, "Undisclosed …" from an article that
    # named only the trial): programmes of one company that share a drug are merged, under the coded name.
    def drugs_of(p):
        return {d for x in p["mentions"] for d in x.get("drug_ids", []) if d in valid_drugs}
    by_company: dict[str, list[dict]] = {}
    for p in progs.values():
        by_company.setdefault(p["company"], []).append(p)
    for plist in by_company.values():
        plist.sort(key=lambda p: (not CODED_NAME.match(p["name"]), p["name"].startswith("Undisclosed"), -len(p["mentions"])))
        for i, small in enumerate(plist):
            if small["id"] not in progs or CODED_NAME.match(small["name"]):
                continue  # two coded programmes (RPN-001, RPN-002) are never merged
            ds = drugs_of(small)
            for big in plist[:i]:
                if big["id"] in progs and ds and ds <= drugs_of(big) | ds and ds & drugs_of(big):
                    for x in small["mentions"]:
                        if not any(y["url"] == x["url"] and y["text"][:80] == x["text"][:80] for y in big["mentions"]):
                            big["mentions"].append(x)
                    del progs[small["id"]]
                    break
    # An "Undisclosed" mention that names one of the company's named programmes belongs to it.
    for p in list(progs.values()):
        if not p["name"].startswith("Undisclosed"):
            continue
        named_progs = [q for q in progs.values() if q["company"] == p["company"] and not q["name"].startswith("Undisclosed")]
        keep = []
        for x in p["mentions"]:
            home = next((q for q in named_progs if re.search(r"(?<![\w-])" + re.escape(q["name"]) + r"(?![\w-])", x.get("text") or "", re.I)), None)
            if not home and len(named_progs) == 1 and x.get("phase"):  # the company's only named programme, in the same phase
                if any(y.get("phase") == x["phase"] for y in named_progs[0]["mentions"]):
                    home = named_progs[0]
            (home["mentions"] if home else keep).append(x)
        p["mentions"] = keep
    out = []
    for p in progs.values():
        ms = []
        for x in p["mentions"]:
            if OTHERS_RESEARCH.search(x.get("text") or "") or CITATION.search(x.get("text") or "") or NOISE.search(x.get("text") or "") \
                    or not DEVELOPMENT.search(x.get("text") or ""):
                continue  # saved under older rules: someone else's study or a guideline, not the company's programme
            if p["name"].startswith("Undisclosed") and x.get("kind") not in ("presentation", "report") \
                    and not _own_work(x.get("text") or "", p["company"]):
                continue
            x = {**x, "drug_ids": [d for d in x.get("drug_ids", []) if d in valid_drugs],
                 "trial_ids": sorted({alias.get(t, t) for t in x.get("trial_ids", []) if alias.get(t, t) in valid_trials})}
            ms.append(x)
        ms.sort(key=lambda x: x.get("date") or "0000", reverse=True)
        ms = ms[:MAX_MENTIONS_PER_PROGRAMME]
        if not ms:
            continue
        drug_ids = sorted({d for x in ms for d in x["drug_ids"]})
        named_trials = sorted({t for x in ms for t in x["trial_ids"]})
        # Registered later: a trial of the same company that tests the programme's drug.
        company_trials = sorted({t["registry_id"] for t in trials if drug_ids and set(t.get("drug_ids") or []) & set(drug_ids)
                                 and p["company"].lower()[:12] in (t.get("sponsor") or "").lower()})
        latest = ms[0]
        out.append({
            "id": p["id"], "company": p["company"], "name": p["name"], "undisclosed": p["name"].startswith("Undisclosed class"),
            "drug_ids": drug_ids, "drug_names": [valid_drugs[d] for d in drug_ids],
            "registered_trial_ids": sorted(set(named_trials) | set(company_trials)),
            "phase": next((x["phase"] for x in ms if x.get("phase")), None),
            "indications": sorted({i for x in ms for i in x.get("indications") or []} - ({"Female infertility"} if any(
                i != "Female infertility" for x in ms for i in x.get("indications") or []) else set())),
            "latest": {k: latest.get(k) for k in ("date", "milestone", "text", "url", "title", "kind")},
            # the newest mention that states a milestone (first patient dosed, results …)
            "milestone": next(({k: x.get(k) for k in ("date", "milestone", "url", "title")} for x in ms if x.get("milestone")), None),
            "unregistered_results": sum(1 for x in ms if x.get("results") and not x.get("trial_ids")),
            "mentions": ms,
        })
    out.sort(key=lambda p: p["latest"].get("date") or "0000", reverse=True)
    return out


def unregistered_results(programmes: list[dict], drug_id: str) -> list[dict]:
    """A drug's clinical results that companies reported without naming a registered trial."""
    rows = []
    for p in programmes:
        for x in p["mentions"]:
            if drug_id in x.get("drug_ids", []) and x.get("results") and not x.get("trial_ids"):
                rows.append({**x, "company": p["company"], "programme": p["name"]})
    return rows
