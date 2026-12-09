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

MAX_VALUE = 600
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


def compute_diff(previous: dict | None, current: dict | None) -> list[dict]:
    if not previous or not current:
        return []
    prev_raw, cur_raw = previous.get("raw") or {}, current.get("raw") or {}
    a, b = _leaves(prev_raw), _leaves(cur_raw)
    # A whole section missing from the old record means the tracker started saving it (a parser
    # upgrade), not that the sponsor changed something: those fields are not listed as changes.
    known = {k for k, v in prev_raw.items() if v not in (None, "", {}, [])} if isinstance(prev_raw, dict) else set()
    keys = [k for k in dict.fromkeys([*a, *b]) if not k.startswith("derivedSection") and not IGNORED_FIELD.search(k) and (not known or k.split(".")[0] in known)]
    return [{"label": field_label(k), "before": _clip(a.get(k, "—")), "after": _clip(b.get(k, "—"))}
            for k in keys if a.get(k) != b.get(k)]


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
    out["diff"] = diff
    return out
