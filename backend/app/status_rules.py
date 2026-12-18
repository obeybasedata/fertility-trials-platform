"""STATUS RULE (client decision, 18 Dec 2026): a trial that the registry still shows as "Not yet recruiting" is
shown as "Recruiting" once the sponsor's own news says its first patient was enrolled or dosed.

Only clear wording counts: "first patient dosed / enrolled / randomised / treated / recruited", "dosed its first
patient", "first-patient-in". A plan ("expects to dose the first patient in Q2") does not count, nor does
"initiates", "launches" or an authorisation to proceed. The news must name the trial (its number or name),
or the company's own trial drug when that drug is studied in only this one trial.

The registry's value is kept (`status_registry`) and the page says where the new status comes from
(`status_source`: the release, its date and the sentence). When the registry itself moves on (Recruiting,
Completed …), its value is used again.
"""
from __future__ import annotations

import re

NOT_YET = {"NOT_YET_RECRUITING"}
FIRST_PATIENT = re.compile(
    r"\bfirst\s+(?:patients?|participants?|subjects?|wom[ae]n|couples?|cohort)\b[^.;]{0,60}?\b"
    r"(?:dosed|enrol+ed|randomi[sz]ed|treated|recruited|transferred)\b"
    r"|\b(?:dos(?:ed|ing|es)|enrol+(?:ed|ment of|s)|randomi[sz](?:ed|ation of|es)|treat(?:ed|ment of|s)|recruit(?:ed|ment of|s))"
    r"\s+(?:of\s+)?(?:its|the|our)?\s*first\s+(?:patients?|participants?|subjects?|wom[ae]n|couples?)\b"
    r"|\bfirst[- ]patient[- ]in\b|\bFPI\b(?=[^.]{0,40}\b(?:achieved|reached|completed)\b)", re.I)
PLANNED = re.compile(r"\b(expect\w*|anticipat\w*|plan(?:s|ned|ning)?|will|on track|intend\w*|aim\w*|target\w*|"
                     r"upcoming|scheduled|to begin|to start|to dose|to enrol\w*|by (?:the )?end of|in (?:the )?(?:first|second|third|fourth) quarter|"
                     r"in [hq][1-4]|later this year|next year)\b", re.I)


def first_patient_sentence(text: str) -> str | None:
    """The sentence that says the first patient was enrolled/dosed (in the past), or None."""
    for sentence in re.split(r"(?<=[.!?])\s+|\n+", text or ""):
        if FIRST_PATIENT.search(sentence) and not PLANNED.search(sentence):
            s = " ".join(sentence.split())
            return s if len(s) <= 300 else s[:299].rsplit(" ", 1)[0] + "…"
    return None


def news_status_updates(items: list[dict], trials: list[dict]) -> list[dict]:
    """Trials the news shows to be recruiting while the registry says Not yet recruiting."""
    by_id = {t["registry_id"]: t for t in trials}
    out: dict[str, dict] = {}
    for it in sorted(items, key=lambda i: i.get("date") or ""):
        sentence = it.get("first_patient")
        if not sentence:
            continue
        how = it.get("trial_how") or {}
        for tid in it.get("trial_ids") or []:
            trial = by_id.get(tid)
            if not trial or (trial.get("status_registry") or trial.get("status")) not in NOT_YET:
                continue
            h = how.get(tid, "")
            if h.startswith("trial drug"):
                same_drug = [t for t, v in how.items() if v == h]
                posted = (trial.get("first_posted") or "")[:10]
                # a drug named in the news identifies the trial only when it is in no other trial, and the news
                # is not older than the trial's registration (a first patient of an earlier study of the drug)
                if len(same_drug) != 1 or (posted and (it.get("date") or "") and it["date"] < posted):
                    continue
            if tid not in out:  # the earliest release that says so
                out[tid] = {"trial_id": tid, "status": "RECRUITING", "registry_status": trial.get("status_registry") or trial.get("status"),
                            "date": it.get("date"), "url": it.get("url"), "title": it.get("title"),
                            "company": it.get("company"), "sentence": sentence, "news_id": it.get("id")}
    return sorted(out.values(), key=lambda u: u["trial_id"])


def apply_status_updates(trials: list[dict], updates: list[dict]) -> int:
    """Show the news status on the trials; the registry's value is kept. Returns how many trials changed."""
    by_id = {u["trial_id"]: u for u in updates}
    changed = 0
    for t in trials:
        registry = t.get("status_registry") or t.get("status")
        u = by_id.get(t["registry_id"])
        if u and registry in NOT_YET:
            t["status_registry"] = registry
            t["status"] = u["status"]
            t["status_source"] = {k: u[k] for k in ("date", "url", "title", "company", "sentence")} | {"rule": "first patient"}
            changed += 1
        elif "status_registry" in t:  # the registry has moved on, or the news no longer applies
            t["status"] = t.pop("status_registry")
            t.pop("status_source", None)
    return changed
