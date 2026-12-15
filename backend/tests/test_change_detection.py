"""Regression tests for the daily change check (December 2026 review)."""
import json
from pathlib import Path

from app import database
from app.agents.clinicaltrials_gov import ClinicalTrialsGovAgent
from app.history_diff import compute_diff


def _ct(primary="2026-12", completion="2027-06", refs=()):
    return {"status": "RECRUITING", "raw": {"protocolSection": {
        "statusModule": {"primaryCompletionDateStruct": {"date": primary, "type": "ESTIMATED"},
                         "completionDateStruct": {"date": completion}},
        "referencesModule": {"references": [{"citation": r} for r in refs]}}}}


def test_primary_completion_date_changes_are_listed():
    diff = compute_diff(_ct(primary="2026-12"), _ct(primary="2027-12"))
    assert [d["label"] for d in diff] == ["Primary completion date › Date"]


def test_completion_date_in_the_record_is_not_listed_twice():
    # The study completion date is a key field ("Completion date"), so the registry copy is skipped.
    assert compute_diff(_ct(completion="2027-06"), _ct(completion="2027-09")) == []


def test_added_reference_is_listed():
    d = compute_diff(_ct(refs=["A"]), _ct(refs=["A", "B"]))
    assert d[0]["kind"] == "list" and d[0]["added"] == ["B"]


def test_placeholder_dates_do_not_crash_the_check():
    prev, cur = {"start_date": "2019-00", "raw": {}}, {"start_date": "2019-05", "raw": {}}
    assert compute_diff(prev, cur)[0]["before"] == "2019-00"


def test_start_date_reader_fix_is_not_logged_as_a_change():
    raw = {"protocolSection": {"statusModule": {"startDateStruct": {"date": "2024-03"}}}}
    old = {"registry": "ClinicalTrials.gov", "start_date": None, "raw": raw}
    assert compute_diff(old, {"registry": "ClinicalTrials.gov", "start_date": "2024-03", "raw": raw}) == []
    moved = {"protocolSection": {"statusModule": {"startDateStruct": {"date": "2024-06"}}}}
    d = compute_diff(old, {"registry": "ClinicalTrials.gov", "start_date": "2024-06", "raw": moved})
    assert d[0]["label"] == "Start date" and d[0]["before"] == "Mar 2024" and d[0]["after"] == "Jun 2024"


def test_clinicaltrials_gov_last_updated_is_read():
    study = {"protocolSection": {
        "identificationModule": {"nctId": "NCT00000001", "briefTitle": "Test"},
        "statusModule": {"overallStatus": "RECRUITING", "lastUpdatePostDateStruct": {"date": "2026-12-08"}, "startDateStruct": {"date": "2025-02"},
                         "studyFirstPostDateStruct": {"date": "2025-01-01"}}}}
    rec = ClinicalTrialsGovAgent()._normalize(study, "NCT00000001")
    assert rec.last_updated == "2026-12-08" and rec.start_date == "2025-02"


def test_repair_entries_are_restored_once(tmp_path, monkeypatch):
    import app.sync_job as sj
    data = tmp_path / "data"
    data.mkdir()
    (data / "trials.json").write_text("[]")
    (data / "history.json").write_text(json.dumps([
        {"id": 1, "registry": "ClinicalTrials.gov", "registry_id": "NCT1", "change_type": "first_seen",
         "detected_at": "2026-12-05", "changed_fields": [], "diff": []}]))
    monkeypatch.setattr(sj, "PUBLIC_DATA", data)
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "db.sqlite")
    repairs = json.loads((Path(sj.__file__).resolve().parents[1] / "data" / "history_repairs.json").read_text())
    sj.restore_static_state()
    sj.restore_static_state()   # a second restore (the next night) must not add them again
    with database.db_session() as conn:
        rows = conn.execute("SELECT registry_id, change_type FROM trial_history ORDER BY id").fetchall()
    assert len(rows) == 1 + len(repairs)
    assert {r["registry_id"] for r in rows if r["change_type"] == "updated"} == {r["registry_id"] for r in repairs}
