"""Compact change history.

Each history entry used to carry two full snapshots of the trial (before and after), which made
history.json grow by tens of MB a night. Now each entry keeps only the readable list of changed
fields ({label, before, after}); the snapshots are dropped when the file is written.
The labels and value formatting match what the website showed before (lib/data.ts computeDiff).
"""
from __future__ import annotations

import json
import re
from typing import Any

MAX_VALUE = 600  # short values; long texts keep up to 3000 characters
_SMALL = {"of", "by", "and", "or", "not", "for", "to", "in"}


def humanize(value: str) -> str:
    if not value:
        return ""
    words = re.sub(r"[_-]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", value)).strip().lower().split()
    return " ".join(w if i and w in _SMALL else (w[0].upper() + w[1:] if i == 0 else w) for i, w in enumerate(words))


def field_label(raw_path: str) -> str:
    parts = [re.sub(r"(Module|Struct|Info)$", "", p) for p in re.sub(r"^source\.", "", raw_path).split(".")
             if p and p != "protocolSection" and not p.isdigit()]
    return " › ".join(humanize(p) for p in parts[-2:]) or "Record"


def _summarize(value: Any) -> str:
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, list):
        if not value:
            return "—"
        return "; ".join(" · ".join(str(x) for x in v.values() if not isinstance(x, (dict, list))) if isinstance(v, dict) else str(v)
                         for v in value)
    if isinstance(value, dict):
        return ", ".join(f"{humanize(k)}: {_summarize(v)}" for k, v in value.items())
    s = str(value)
    return humanize(s) if re.fullmatch(r"[A-Z][A-Z0-9_]+", s) else s


def _leaves(value: Any, prefix: str = "", out: dict[str, str] | None = None) -> dict[str, str]:
    out = {} if out is None else out
    if isinstance(value, dict):
        for k, v in value.items():
            _leaves(v, f"{prefix}.{k}" if prefix else k, out)
    elif prefix:
        out[prefix] = _summarize(value)
    return out


def _clip(s: str) -> str:
    return s if len(s) <= MAX_VALUE else s[:MAX_VALUE] + "…"


# Bookkeeping fields that change on every registry republish without the trial itself changing:
# publication timestamps, "last updated"/"verified" dates and document upload lists.
IGNORED_FIELD = re.compile(r"(^|\.)(publishDate|lastPublicationUpdate|lastUpdate\w*|statusVerifiedDate|documents?|retrievedAt)(\.|$)", re.I)


KEY_FIELDS = [  # normalised fields shown first, in plain words
    ("status", "Status"), ("title", "Title"), ("phase", "Phase"), ("sponsor", "Sponsor"), ("start_date", "Start date"),
    ("completion_date", "Completion date"), ("study_type", "Study type"), ("conditions", "Conditions"),
    ("country_names", "Countries"), ("interventions", "Drugs / interventions"),
]
# Registry fields that only repeat a key field above.
# Matched as whole path parts: "completionDateStruct" must not also hide "primaryCompletionDateStruct"
# (the primary completion date is not one of the key fields, so its changes are listed).
DUPLICATE_RAW = re.compile(r"(^|\.)(overallStatus|startDateStruct|completionDateStruct|briefTitle|"
                           r"conditionsModule\.conditions|designModule\.phases|registry_status|ctStatus|ctPublicStatusCode|trialCountries)(\.|$)", re.I)
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LONG_TEXT = 140


def _fmt_date(v: str) -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", v or "")
    if not m:
        return v
    y, mo, d = m.groups()
    if not 1 <= int(mo) <= 12:
        return v  # registries sometimes hold placeholder dates such as 2019-00: shown as written
    return f"{int(d)} {MONTHS[int(mo) - 1]} {y}" if d else f"{MONTHS[int(mo) - 1]} {y}"


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _item_text(v: Any) -> str:
    if isinstance(v, dict):
        return " · ".join(_norm(str(x)) for x in v.values() if x not in (None, "", [], {}) and not isinstance(x, (dict, list)))
    return _humanize_code(_norm(str(v)))


def _humanize_code(s: str) -> str:
    return humanize(s) if re.fullmatch(r"[A-Z][A-Z0-9_]+", s) else s


def _key_value(field: str, v: Any) -> Any:
    if field in ("start_date", "completion_date"):
        return _fmt_date(str(v or ""))
    if field == "phase":
        nums = re.findall(r"(\d)", " ".join(v or []))
        return ("Phase " + "/".join(nums)) if nums else ("Not applicable" if v else "")
    if field == "interventions":
        return [str(i.get("name", "")) for i in (v or []) if isinstance(i, dict) and i.get("name")]
    if field == "status":
        return humanize(str(v or ""))
    return v


def _change(section: str, label: str, before: Any, after: Any) -> dict | None:
    """One readable change: a list change (items added/removed), a long text or a short value."""
    if isinstance(before, list) or isinstance(after, list):
        b = list(dict.fromkeys(_item_text(x) for x in (before or []) if _item_text(x)))
        a = list(dict.fromkeys(_item_text(x) for x in (after or []) if _item_text(x)))
        added, removed = [x for x in a if x not in b], [x for x in b if x not in a]
        if not added and not removed:
            return None  # same items, other order
        return {"section": section, "label": label, "kind": "list", "added": [_clip(x) for x in added[:30]],
                "removed": [_clip(x) for x in removed[:30]], "before": f"{len(b)} item{'s' if len(b) != 1 else ''}",
                "after": f"{len(a)} item{'s' if len(a) != 1 else ''}"}
    b, a = _norm(_summarize(before)) if before not in (None, "") else "—", _norm(_summarize(after)) if after not in (None, "") else "—"
    b, a = _fmt_date(b), _fmt_date(a)
    if b == a:
        return None
    kind = "text" if max(len(b), len(a)) > LONG_TEXT else "value"
    limit = 3000 if kind == "text" else MAX_VALUE
    return {"section": section, "label": label, "kind": kind, "before": b[:limit], "after": a[:limit]}


def _registry_fields(raw: dict) -> dict[str, Any]:
    """Registry record as {key: value}. EudraCT protocol rows become one entry per field code,
    keyed "fields::<label (code)>"; other keys are dotted paths."""
    out: dict[str, Any] = {}
    for key, value in raw.items():
        if key == "fields" and isinstance(value, list):
            for row in value:
                if isinstance(row, list) and len(row) >= 4:
                    block, code, label, vals = row[0], str(row[1]), str(row[2]), row[3]
                    name = f"{label.strip().rstrip(':')} ({code})" if code and not re.fullmatch(r"[A-Z]\.?", code) else label.strip()
                    if block and str(block).startswith("D.IMP"):
                        name = f"{str(block).replace('D.IMP:', 'Medicine ')} › {name}"
                    name = "fields::" + name
                    joined = " / ".join(_norm(str(v)) for v in (vals or []) if str(v).strip())
                    out[name] = (out[name] + " / " + joined) if name in out and joined else (joined or out.get(name, ""))
        elif isinstance(value, dict):
            for path, leaf in _raw_leaves(value, key).items():
                out[path] = leaf
        else:
            out[key] = value
    return out


def _raw_leaves(value: Any, prefix: str) -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out.update(_raw_leaves(v, f"{prefix}.{k}"))
        return out
    return {prefix: value}


def _with_parser_fixes(previous: dict) -> dict:
    """Fill key fields an older reader left empty from the saved registry record itself, so fixing the
    reader is not logged as a change to every trial (Dec 2026: ClinicalTrials.gov start dates)."""
    if previous.get("registry") == "ClinicalTrials.gov" and not previous.get("start_date"):
        raw = previous.get("raw") or {}
        start = (((raw.get("protocolSection") or {}).get("statusModule") or {}).get("startDateStruct") or {}).get("date")
        if start:
            return {**previous, "start_date": start}
    return previous


def compute_diff(previous: dict | None, current: dict | None) -> list[dict]:
    """Readable changes between two versions of a trial: key details first, then registry fields."""
    if not previous or not current:
        return []
    previous = _with_parser_fixes(previous)
    changes: list[dict] = []
    for field, label in KEY_FIELDS:
        c = _change("Key details", label, _key_value(field, previous.get(field)), _key_value(field, current.get(field)))
        if c:
            changes.append(c)
    prev_raw, cur_raw = previous.get("raw") or {}, current.get("raw") or {}
    if not isinstance(prev_raw, dict) or not isinstance(cur_raw, dict):
        return changes
    a, b = _registry_fields(prev_raw), _registry_fields(cur_raw)
    # A whole section missing from the old record means the tracker started saving it (a parser
    # upgrade), not that the sponsor changed something: those fields are not listed as changes.
    known = {k for k, v in prev_raw.items() if v not in (None, "", {}, [])}
    for key in dict.fromkeys([*a, *b]):
        top = "fields" if key.startswith("fields::") else key.split(".")[0]
        if key.startswith("derivedSection") or IGNORED_FIELD.search(key) or DUPLICATE_RAW.search(key):
            continue
        if top in cur_raw and known and top not in known:
            continue
        label = key[len("fields::"):] if key.startswith("fields::") else field_label(key)
        c = _change("Registry record", label, a.get(key), b.get(key))
        if c:
            changes.append(c)
    return changes


def summarize_changes(diff: list[dict]) -> str:
    """One line for lists: 'Status: Recruiting → Completed · 2 locations added · Start date changed'."""
    parts = []
    for d in diff[:4]:
        if d.get("kind") == "list":
            bits = [f"{len(d['added'])} added" if d.get("added") else "", f"{len(d['removed'])} removed" if d.get("removed") else ""]
            parts.append(f"{d['label']}: " + ", ".join(x for x in bits if x))
        elif d.get("kind") == "value":
            parts.append(f"{d['label']}: {d['before']} → {d['after']}")
        else:
            parts.append(f"{d['label']} edited")
    if len(diff) > 4:
        parts.append(f"+{len(diff) - 4} more")
    return " · ".join(parts)


# Days when the tracker's own reader for a registry was upgraded: every record of that registry then
# "changed" although the sponsor changed nothing. Those entries are not shown as changes.
PARSER_UPGRADES = {("EudraCT", "2026-12-07")}


def compact_entry(item: dict) -> dict:
    """History entry without snapshots: keeps (or computes) the readable diff."""
    out = {k: v for k, v in item.items() if k not in ("previous", "current", "previous_json", "current_json", "diff_json")}
    diff = item.get("diff")
    if diff is None and item.get("diff_json"):
        diff = json.loads(item["diff_json"])
    if diff is None:
        diff = compute_diff(item.get("previous"), item.get("current"))
    if (item.get("registry"), str(item.get("detected_at", ""))[:10]) in PARSER_UPGRADES and item.get("change_type") == "updated":
        diff = []
    # Entries from the older log format whose saved excerpt is identical before and after carry no
    # readable change (the difference was in the part that was cut off): they are dropped.
    diff = [d for d in diff or [] if "kind" in d or d.get("before") != d.get("after")]
    out["diff"] = diff
    out["summary"] = summarize_changes(diff) if diff and isinstance(diff[0], dict) and "kind" in diff[0] else ""
    return out
