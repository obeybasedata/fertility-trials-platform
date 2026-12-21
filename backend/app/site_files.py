"""Smaller files for the website, written next to trials.json every time it is written.

trials.json keeps each trial's full registry record ("raw", about 90% of the file). The pipeline reads
it back each night, so it stays as it is. The website does not need all of it on every page:

* trials_lite.json: every trial with "raw" cut down to the few values the list pages use
  (participants, start date, age limits, results posted). Every page loads this.
* trial_raw/NN.json: the full records, split into RAW_SHARDS files by a hash of the trial ID. The trial
  page loads only the file that holds its trial. The website's shardOf() uses the same hash (FNV-1a).
"""
from __future__ import annotations

import json
from pathlib import Path

RAW_SHARDS = 64
LITE_FIELDS = ("target_size", "enrolment", "sample_size", "hasResults", "results_posted")
EUDRACT_ENROLMENT = {"F.4.1", "F.4.2.2"}


def shard_of(registry_id: str) -> int:
    h = 0x811C9DC5
    for ch in registry_id.encode("utf-8"):
        h ^= ch
        h = (h * 0x01000193) & 0xFFFFFFFF
    return h % RAW_SHARDS


def lite_raw(raw: dict | None) -> dict:
    """The parts of a registry record that the list pages read."""
    if not isinstance(raw, dict):
        return {}
    out: dict = {}
    ps = raw.get("protocolSection")
    if isinstance(ps, dict):
        small: dict = {}
        enrol = (ps.get("designModule") or {}).get("enrollmentInfo")
        if enrol:
            small["designModule"] = {"enrollmentInfo": enrol}
        start = (ps.get("statusModule") or {}).get("startDateStruct")
        if start:
            small["statusModule"] = {"startDateStruct": start}
        elig = ps.get("eligibilityModule") or {}
        ages = {k: elig[k] for k in ("minimumAge", "maximumAge") if elig.get(k)}
        if ages:
            small["eligibilityModule"] = ages
        if small:
            out["protocolSection"] = small
    overview = raw.get("overview")
    if isinstance(overview, dict) and overview.get("totalNumberEnrolled") is not None:
        out["overview"] = {"totalNumberEnrolled": overview["totalNumberEnrolled"]}
    fields = raw.get("fields")
    if isinstance(fields, list):
        rows = [r for r in fields if isinstance(r, list) and len(r) > 1 and r[1] in EUDRACT_ENROLMENT]
        if rows:
            out["fields"] = rows
    for k in LITE_FIELDS:
        if raw.get(k) not in (None, "", []):
            out[k] = raw[k]
    return out


def write_trial_views(trials: list[dict], public: Path) -> None:
    lite = [{**t, "raw": lite_raw(t.get("raw"))} for t in trials]
    (public / "trials_lite.json").write_text(json.dumps(lite, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    shards: list[dict] = [{} for _ in range(RAW_SHARDS)]
    for t in trials:
        rid = t.get("registry_id")
        if rid:
            shards[shard_of(rid)][rid] = t.get("raw") or {}
    folder = public / "trial_raw"
    folder.mkdir(exist_ok=True)
    for i, shard in enumerate(shards):
        (folder / f"{i:02d}.json").write_text(json.dumps(shard, ensure_ascii=False, separators=(",", ":"), sort_keys=True),
                                              encoding="utf-8")


if __name__ == "__main__":  # the workflow runs this before every website build (the files are not kept in git)
    public = Path(__file__).resolve().parents[2] / "frontend" / "public" / "data"
    if (public / "trials.json").exists():
        write_trial_views(json.loads((public / "trials.json").read_text(encoding="utf-8")), public)
        print("Website trial files written: trials_lite.json and trial_raw/")
