from app.sites import build_sites


def _t(rid, lat, lon, status="RECRUITING", group=None, drugs=()):
    return {"registry_id": rid, "group_id": group or rid, "status": status, "drug_ids": list(drugs),
            "raw": {"protocolSection": {"contactsLocationsModule": {"locations": [
                {"facility": f"Site {rid}", "city": "C", "country": "X", "geoPoint": {"lat": lat, "lon": lon}, "status": status}]}}}}


def test_competing_trials_within_25_km():
    trials = [_t("A", 30.0, 31.0, drugs=["letrozole"]), _t("B", 30.1, 31.1, drugs=["letrozole"]),  # ~15 km apart
              _t("C", 30.0, 31.4),                                    # ~38 km away: not nearby
              _t("D", 30.01, 31.0, status="COMPLETED"),               # finished: not competing
              _t("E", 30.0, 31.0, group="A")]                         # same trial in another registry
    r = build_sites(trials)["trials"]
    assert [n[0] for n in r["A"]["nearby"]] == ["B"]
    assert r["A"]["nearby"][0][3] is True and 13 < r["A"]["nearby"][0][1] < 16
    assert r["D"]["nearby"][0][0] == "A"  # a finished trial still sees active trials around it
