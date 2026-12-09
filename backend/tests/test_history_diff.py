from app.history_diff import compact_entry, compute_diff


def _rec(**raw):
    return {"raw": raw}


def test_only_real_changes_are_listed():
    prev = _rec(statusModule={"overallStatus": "RECRUITING", "lastUpdatePostDateStruct": {"date": "2026-01-01"}}, publishDate="2026-01-01")
    cur = _rec(statusModule={"overallStatus": "COMPLETED", "lastUpdatePostDateStruct": {"date": "2026-02-01"}}, publishDate="2026-02-01")
    diff = compute_diff(prev, cur)
    assert [d["label"] for d in diff] == ["Status › Overall status"]
    assert diff[0]["before"] == "Recruiting" and diff[0]["after"] == "Completed"


def test_bookkeeping_only_update_has_empty_diff():
    prev = _rec(details={"publishDate": "a", "documents": [{"id": 1}]})
    cur = _rec(details={"publishDate": "b", "documents": [{"id": 1}, {"id": 2}]})
    assert compute_diff(prev, cur) == []


def test_compact_entry_drops_snapshots():
    e = compact_entry({"id": 1, "change_type": "updated", "previous": _rec(a=1), "current": _rec(a=2)})
    assert "previous" not in e and "current" not in e and e["diff"][0]["after"] == "2"
