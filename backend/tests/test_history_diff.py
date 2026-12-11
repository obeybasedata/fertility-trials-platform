from app.history_diff import compact_entry, compute_diff


def _rec(**raw):
    return {"raw": raw}


def test_only_real_changes_are_listed():
    prev = _rec(statusModule={"overallStatus": "RECRUITING", "lastUpdatePostDateStruct": {"date": "2026-01-01"}}, publishDate="2026-01-01")
    cur = _rec(statusModule={"overallStatus": "COMPLETED", "lastUpdatePostDateStruct": {"date": "2026-02-01"}}, publishDate="2026-02-01")
    prev["status"], cur["status"] = "RECRUITING", "COMPLETED"
    diff = compute_diff(prev, cur)
    assert [d["label"] for d in diff] == ["Status"]                    # the raw overallStatus only repeats it
    assert diff[0]["before"] == "Recruiting" and diff[0]["after"] == "Completed" and diff[0]["kind"] == "value"


def test_bookkeeping_only_update_has_empty_diff():
    prev = _rec(details={"publishDate": "a", "documents": [{"id": 1}]})
    cur = _rec(details={"publishDate": "b", "documents": [{"id": 1}, {"id": 2}]})
    assert compute_diff(prev, cur) == []


def test_compact_entry_drops_snapshots():
    e = compact_entry({"id": 1, "change_type": "updated", "previous": _rec(a=1), "current": _rec(a=2)})
    assert "previous" not in e and "current" not in e and e["diff"][0]["after"] == "2"


def test_eudract_rows_are_compared_field_by_field():
    row = lambda code, label, vals: ["", code, label, vals]
    prev = {"start_date": "2019-03-01", "raw": {"fields": [row("A.3", "Full title of the trial", ["Long title"]), row("E.8.6", "Countries", ["France"])]}}
    cur = {"start_date": "2019-03-15", "raw": {"fields": [row("A.3", "Full title of the trial", ["Long title"]), row("E.8.6", "Countries", ["France", "Spain"])]}}
    diff = compute_diff(prev, cur)
    assert diff[0] == {"section": "Key details", "label": "Start date", "kind": "value", "before": "1 Mar 2019", "after": "15 Mar 2019"}
    assert diff[1]["label"] == "Countries (E.8.6)" and diff[1]["after"] == "France / Spain"
    assert len(diff) == 2   # the unchanged title is not listed


def test_list_changes_show_added_and_removed_items():
    prev = {"country_names": ["France", "Spain"]}
    cur = {"country_names": ["Spain", "Italy"]}
    d = compute_diff({**prev, "raw": {}}, {**cur, "raw": {}})[0]
    assert d["kind"] == "list" and d["added"] == ["Italy"] and d["removed"] == ["France"]


def test_old_format_entries_without_a_visible_difference_are_dropped():
    old = {"id": 7, "change_type": "updated", "diff": [{"label": "Fields", "before": "['', 'A.1', …", "after": "['', 'A.1', …"}]}
    assert compact_entry(old)["diff"] == []
