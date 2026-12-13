from datetime import date

from app import news_agent as na

# Shaped like ferring.com/media/press-releases/ (attributes stripped).
FERRING_LIST = """<html><head></head><body><nav><a href="/media/about-us-and-our-long-history/">About us and our long history of science</a></nav>
<ul><li><div><div><div><div><a href="https://www.ferring.com/category/press-release-2026/">PRESS RELEASE 2026</a></div>
<h3><a href="https://www.ferring.com/ferring-pharmaceuticals-and-gameto-sign-agreement-for-proposed-acquisition/">Ferring Pharmaceuticals and Gameto sign agreement for proposed acquisition</a></h3>
<div><time datetime="2026-10-27">27 October 2026</time> - <span>by celia</span></div></div></div></div></li>
<li><div><div><div><div><a href="https://www.ferring.com/category/statement-2026/">STATEMENT 2026</a></div>
<h3><a href="https://www.ferring.com/ferring-and-redhill-biopharma-enter-strategic-partnership/">Ferring and RedHill Biopharma enter strategic partnership for Rebyota and Clenpiq</a></h3>
<div><time datetime="2026-09-01">01 September 2026</time></div></div></div></div></li></ul></body></html>"""

FEED = """<?xml version="1.0"?><rss version="2.0"><channel><title>News</title>
<item><title>Prokrea presents new data at ESHRE</title><link>https://prokrea.com/en/news/eshre-data/</link>
<pubDate>Tue, 01 Jul 2025 08:00:00 +0000</pubDate><description>&lt;p&gt;Short text&lt;/p&gt;</description></item>
</channel></rss>"""


def test_parse_date_formats():
    assert na.parse_date("27 October 2026") == "2026-10-27"
    assert na.parse_date("October 27, 2026") == "2026-10-27"
    assert na.parse_date("2026-11-07 Hengrui Pharma") == "2026-11-07"
    assert na.parse_date("13/02/2025") == "2025-02-13"
    assert na.parse_date("no date here") is None


def test_listing_takes_dated_articles_not_navigation_or_categories():
    items, feeds = na.parse_listing(FERRING_LIST, "https://www.ferring.com/media/press-releases/")
    assert [i["date"] for i in items] == ["2026-10-27", "2026-09-01"]
    assert items[0]["title"] == "Ferring Pharmaceuticals and Gameto sign agreement for proposed acquisition"
    assert all("/category/" not in i["url"] for i in items)


def test_title_cleanup_removes_date_and_labels():
    assert na.clean_title("Latest News 2026-11-07 Hengrui Pharma and Braveheart Bio Present Data") == \
        "Hengrui Pharma and Braveheart Bio Present Data"


def test_feed_parsing():
    items = na.parse_feed(FEED, "https://prokrea.com/en/feed/")
    assert items[0]["date"] == "2025-07-01" and items[0]["url"].endswith("/eshre-data/")


def _matchers():
    trials = [{"registry_id": "NCT01234567", "registry": "ClinicalTrials.gov", "sponsor": "Ferring Pharmaceuticals",
               "drug_ids": ["follitropin-delta"], "status": "RECRUITING",
               "registrations": [{"id": "NCT01234567"}, {"id": "2020-001069-35"}],
               "raw": {"protocolSection": {"identificationModule": {"acronym": "RAINBOW"},
                                           "statusModule": {"primaryCompletionDateStruct": {"date": "2099-03-31", "type": "ESTIMATED"}}}}},
              {"registry_id": "NCT07654321", "registry": "ClinicalTrials.gov", "sponsor": "Other Co",
               "drug_ids": ["progesterone"], "status": "COMPLETED", "raw": {}}]
    drugs = [{"id": "follitropin-delta", "name": "Follitropin delta", "names_seen": ["REKOVELLE®", "FE 999049"],
              "auto": {"alias": {"value": ["Rekovelle"]}}},
             {"id": "progesterone", "name": "Progesterone", "names_seen": []},
             {"id": "fsh", "name": "FSH (unspecified)", "generic": True}]
    companies = [{"company": "Ferring", "sponsor_names": ["Ferring Pharmaceuticals"], "trial_ids": []}]
    return trials, na.build_matchers(trials, drugs, companies)


def test_match_by_trial_number_acronym_and_drug():
    _, m = _matchers()
    hit = na.match_article("Ferring", "Update", "Results of trial NCT01234567 in IVF patients.", m)
    assert hit["trials"] == {"NCT01234567": "trial number"}
    hit = na.match_article("Ferring", "RAINBOW trial completes enrolment", "The study of women undergoing IVF.", m)
    assert "NCT01234567" in hit["trials"]
    hit = na.match_article("Ferring", "Rekovelle approved in China", "For ovarian stimulation in ART.", m)
    assert hit["drugs"]["follitropin-delta"].lower() == "rekovelle" and hit["related_trials"] == {"NCT01234567": "follitropin-delta"}
    # EudraCT number without the country suffix
    assert na.match_article("Ferring", "x", "EudraCT 2020-001069-35 study", m)["trials"]


def test_common_drug_needs_fertility_context_and_codes_do_not():
    _, m = _matchers()
    assert na.match_article("Other", "Progesterone for preterm birth?", "A cardiology update about progesterone.", m) is None
    assert na.match_article("Other", "Progesterone in frozen embryo transfer", "Luteal phase support.", m)["drugs"]
    assert na.match_article("Ferring", "FE 999049 data", "New data.", m)["drugs"] == {"follitropin-delta": "FE 999049"}
    assert na.match_article("Ferring", "Annual report", "Revenue grew.", m) is None


def test_about_section_is_not_news_about_every_product():
    body = "Ferring opens a new site in India to make medicines. " * 20 + \
           "About Ferring Pharmaceuticals Ferring markets REKOVELLE for IVF and many others."
    cut = na.main_body(body)
    assert "REKOVELLE" not in cut
    _, m = _matchers()
    assert na.match_article("Ferring", "New site", cut, m) is None


def test_upcoming_sentences():
    text = ("The company reported strong sales. Topline data from the Phase 3 trial of Rekovelle are expected in Q2 2027. "
            "Forward-looking statements: we will file in 2028 and results may differ.")
    up = na.upcoming_from_text(text, "2026-10-01", [na._term_regex("Rekovelle")])
    assert len(up) == 1 and up[0]["when"] == "Q2 2027" and up[0]["by"] == "2027-06-28"
    assert na.upcoming_from_text("Results expected in H1 2025.", "2026-01-01", []) == []  # already past at publication


def test_registry_upcoming_only_future_and_running():
    trials, _ = _matchers()
    up = na.registry_upcoming(trials, date(2026, 12, 13).isoformat())
    assert [(u["trial_id"], u["event"]) for u in up] == [("NCT01234567", "Primary completion (main results)")]


def test_classify():
    assert "regulatory" in na.classify("Rekovelle approved by the NMPA", "")
    assert na.classify("Hello", "") == ["news"]


def test_full_run_with_fake_sites(tmp_path, monkeypatch):
    import asyncio, json
    import httpx
    trials, _ = _matchers()
    drugs = [{"id": "follitropin-delta", "name": "Follitropin delta", "names_seen": [], "auto": {"alias": {"value": ["Rekovelle"]}}}]
    src = tmp_path / "sources.json"
    src.write_text(json.dumps({"companies": [
        {"company": "Ferring", "sponsor_names": ["Ferring Pharmaceuticals"], "trial_ids": [],
         "press_pages": ["https://www.ferring.com/media/press-releases/"], "investor_pages": []},
        {"company": "Blocked", "sponsor_names": [], "trial_ids": [], "press_pages": ["https://blocked.example/news"], "investor_pages": []}]}))
    monkeypatch.setattr(na, "SOURCES_FILE", src)
    monkeypatch.setattr(na, "NEWS_FILE", tmp_path / "news.json")
    article = ("<html><head><meta property='article:published_time' content='2026-10-27T12:00:00+00:00'></head><body><article>"
               "<h1>Gameto deal</h1><p>" + "Ferring will combine Rekovelle expertise in IVF with Gameto. " * 3 +
               "Topline results from the Rekovelle study are expected in H2 2027.</p></article></body></html>")
    calls = []

    def handler(request):
        calls.append(str(request.url))
        if "blocked" in request.url.host:
            return httpx.Response(403)
        if request.url.path == "/media/press-releases/":
            return httpx.Response(200, text=FERRING_LIST, headers={"content-type": "text/html"})
        if "gameto" in request.url.path:
            return httpx.Response(200, text=article, headers={"content-type": "text/html"})
        return httpx.Response(200, text="<html><body><p>Partnership in gastroenterology.</p></body></html>")

    out = asyncio.run(na.run_news_agent(trials, drugs, transport=httpx.MockTransport(handler)))
    assert len(out["items"]) == 1
    item = out["items"][0]
    assert item["drug_ids"] == ["follitropin-delta"] and item["related_trial_ids"] == ["NCT01234567"]
    assert item["upcoming"][0]["when"] == "H2 2027" and "partnership" in item["kinds"]
    status = {s["company"]: s for s in out["companies"]}
    assert status["Blocked"]["status"] == "failed" and status["Blocked"]["pages"][0]["error"] == "HTTP 403"
    assert out["run"]["read"] == 2 and out["registry_upcoming"]
    # Second night: nothing is read again.
    n = len(calls)
    out2 = asyncio.run(na.run_news_agent(trials, drugs, transport=httpx.MockTransport(handler)))
    assert len(calls) - n == 2 and out2["run"]["read"] == 0 and len(out2["items"]) == 1
