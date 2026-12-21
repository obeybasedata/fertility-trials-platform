from app.site_files import lite_raw, shard_of


def test_shard_matches_the_website():
    # The website's rawShardOf('NCT07216742') (frontend/app/lib/data.ts) gives 23.
    assert shard_of("NCT07216742") == 23


def test_lite_raw_keeps_what_the_list_pages_read():
    raw = {"protocolSection": {"designModule": {"enrollmentInfo": {"count": 120}, "phases": ["PHASE2"]},
                               "statusModule": {"startDateStruct": {"date": "2026-01"}, "overallStatus": "RECRUITING"},
                               "eligibilityModule": {"minimumAge": "18 Years", "maximumAge": "42 Years", "eligibilityCriteria": "x" * 5000}},
           "hasResults": True, "fields": [["a", "F.4.1", "b", ["30"]], ["a", "E.1", "b", ["long"]]]}
    assert lite_raw(raw) == {"protocolSection": {"designModule": {"enrollmentInfo": {"count": 120}},
                                                 "statusModule": {"startDateStruct": {"date": "2026-01"}},
                                                 "eligibilityModule": {"minimumAge": "18 Years", "maximumAge": "42 Years"}},
                             "fields": [["a", "F.4.1", "b", ["30"]]], "hasResults": True}
