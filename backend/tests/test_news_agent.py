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
    items, feeds, _ = na.parse_listing(FERRING_LIST, "https://www.ferring.com/media/press-releases/")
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
               "<h1>Ferring and Gameto sign partnership to combine Rekovelle with Fertilo</h1><p>" + "Ferring will combine Rekovelle expertise in IVF with Gameto. " * 3 +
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
    assert status["Blocked"]["status"] == "blocked" and "HTTP 403" in status["Blocked"]["pages"][0]["error"]
    assert out["run"]["read"] == 2 and out["registry_upcoming"]
    # Second night: nothing is read again.
    n = len(calls)
    out2 = asyncio.run(na.run_news_agent(trials, drugs, transport=httpx.MockTransport(handler)))
    assert out2["run"]["read"] == 0 and len(out2["items"]) == 1


# ---- shapes seen on the first live run (pages where nothing was found) ----

def test_read_more_card_takes_bold_headline_and_offsite_link():
    html = """<div><div class="wpb_wrapper"><p><strong>BSV, FOGSI partner to increase awareness, access of colposcopy</strong></p>
    <p>June 3, 2024<br> ET Healthworld</p><p>Colposcopy enables early detection.</p>
    <p><a href="https://health.economictimes.indiatimes.com/news/pharma/bsv-fogsi/110665441">READ MORE</a></p></div></div>"""
    items, _, _ = na.parse_listing(html, "https://bsvgroup.com/press-release/")
    assert items == [{"title": "BSV, FOGSI partner to increase awareness, access of colposcopy",
                      "url": "https://health.economictimes.indiatimes.com/news/pharma/bsv-fogsi/110665441", "date": "2024-06-03", "summary": ""}]


def test_whole_card_link_uses_its_heading():
    teaser = "Recently, the CBI2026 Biopharmaceutical Innovation Expo concluded in Suzhou. " * 6
    html = f"""<ul class="myywlist"><li><a href="https://en.genuine-bio.com/2026/453.html"><div class="txt">
    <h4>Exploring Azvudine's Multiple Therapeutic Applications from Antiviral to Antitumor</h4><p>{teaser}</p></div></a></li></ul>"""
    items, _, _ = na.parse_listing(html, "https://en.genuine-bio.com/gsxw.html")
    assert items[0]["title"].startswith("Exploring Azvudine") and items[0]["url"].endswith("/2026/453.html")


def test_overview_page_points_to_its_news_list():
    html = """<nav><a href="/NWS.aspx?name=Eipico2_news">Press Releases</a></nav><p>Investor relations overview.</p>"""
    items, _, follow = na.parse_listing(html, "https://www.eipico.com.eg/HTML.aspx?name=Eipico3_InvestorRelations")
    assert not items and follow == ["https://www.eipico.com.eg/NWS.aspx?name=Eipico2_news"]
    assert na.norm_url(follow[0]) != na.norm_url("https://www.eipico.com.eg/HTML.aspx?name=Eipico3_InvestorRelations")


def test_article_urls_written_into_page_code():
    html = """<script>window.__DATA__={"items":[{"url":"\\/en-us\\/corpnewsroom\\/strategy-and-strength\\/abbott-q3-2026-earnings-call-strong-execution"},
    {"url":"/en-us/corpnewsroom/cancer/what-is-an-mced-test-and-how-is-it-used"},{"url":"/en-us/products/diagnostics"},
    {"url":"https://www.abbott.com/en-us/corpnewsroom/diabetes-care/chef-shares-how-they-tackle-type-2-diabetes"}]}</script>"""
    got = na.embedded_articles(html, "https://www.abbott.com/en-us/corpnewsroom")
    assert len(got) == 3 and all("/corpnewsroom/" in g["url"] for g in got)


def test_sitemap_prefers_articles_under_the_news_list():
    xml = """<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://www.lgchem.com/company/information-center/press-release</loc></url>
    <url><loc>https://www.lgchem.com/company/information-center/press-release/news-detail-8327</loc><lastmod>2025-02-14</lastmod></url>
    <url><loc>https://www.lgchem.com/company/information-center/press-release/news-detail-8457</loc><lastmod>2025-02-14</lastmod></url>
    <url><loc>https://www.lgchem.com/company/information-center/life-in-lgchem/life-in-lgchem-detail-4020</loc></url></urlset>"""
    pages, _ = na.parse_sitemap(xml)
    got = na.pick_from_sitemap(pages, "https://www.lgchem.com/company/information-center/press-release?lang=en_US")
    assert [g["url"][-4:] for g in got] == ["8457", "8327"]
    # a wrong listing URL still finds the site's news articles
    xml2 = """<urlset><url><loc>https://en.qilu-pharma.com/news/117.html</loc></url><url><loc>https://en.qilu-pharma.com/about.html</loc></url></urlset>"""
    got2 = na.pick_from_sitemap(na.parse_sitemap(xml2)[0], "https://en.qilu-pharma.com/news_lsit/1.html")
    assert [g["url"] for g in got2] == ["https://en.qilu-pharma.com/news/117.html"]


def test_chinese_dates():
    assert na.parse_date("发布时间：2025年11月07日") == "2025-11-07"


def test_drug_named_in_passing_is_not_news_about_it():
    _, m = _matchers()
    filler = "Mereo will take part in a fireside chat at the healthcare conference in New York. " * 20
    text = filler + "Its partnered assets include Rekovelle for IVF."
    assert na.match_article("Ferring", "Company to participate in fireside chat", text, m) is None
    assert na.match_article("Ferring", "Rekovelle news", text, m)["drugs"]
    assert na.match_article("Ferring", "Update", "Rekovelle is approved for IVF. " + filler, m)["drugs"]


def test_error_descriptions():
    import httpx
    req = httpx.Request("GET", "https://x.example")
    blocked = httpx.HTTPStatusError("x", request=req, response=httpx.Response(403, request=req))
    assert na.describe_error(blocked)[0] == "blocked"
    assert na.describe_error(httpx.ConnectTimeout("t"))[0] == "unreachable"


def test_fallback_chain_linked_list_then_sitemap():
    import asyncio
    import httpx
    cards = "".join(f'<li><a href="/news/{i}.html">Company news headline number {i} about the business</a><span>0{i} May 2026</span></li>' for i in range(1, 5))

    def handler(request):
        u = str(request.url)
        if u == "https://a.example/ir":
            return httpx.Response(200, text='<a href="/news">Company News</a>', headers={"content-type": "text/html"})
        if u == "https://a.example/news":
            return httpx.Response(200, text=f"<ul>{cards}</ul>", headers={"content-type": "text/html"})
        if u == "https://b.example/media":
            return httpx.Response(200, text="<div id=app></div>", headers={"content-type": "text/html"})
        if u == "https://b.example/robots.txt":
            return httpx.Response(200, text="Sitemap: https://b.example/sm.xml")
        if u == "https://b.example/sm.xml":
            return httpx.Response(200, text='<sitemapindex><sitemap><loc>https://b.example/post-sitemap.xml</loc></sitemap></sitemapindex>')
        if u == "https://b.example/post-sitemap.xml":
            return httpx.Response(200, text='<urlset><url><loc>https://b.example/media/2026/05/new-ivf-data-released</loc><lastmod>2026-05-01</lastmod></url></urlset>')
        return httpx.Response(404)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            sem = asyncio.Semaphore(2)
            return await na._list_page(client, "https://a.example/ir", sem), await na._list_page(client, "https://b.example/media", sem)
    (a, how_a), (b, how_b) = asyncio.run(go())
    assert how_a == "linked page" and len(a) == 4
    assert how_b == "sitemap" and b[0]["url"].endswith("new-ivf-data-released")


def test_blocked_company_is_read_from_globenewswire_sitemap(monkeypatch):
    import asyncio
    import httpx
    from app.news_agent import alternative_sources, globenewswire_candidates, wire_keys
    company = {"company": "Alphamab (Jilin)", "sponsor_names": [], "trial_ids": [], "press_pages": ["https://www.alphamab.example/news"],
               "investor_pages": [], "alt_sources": ["https://www.prnewswire.com/news/alphamab-oncology/"]}
    # PR Newswire (terms forbid robots), Business Wire (commercial use needs consent) and GlobeNewswire search
    # (robots.txt) are never used, even when named in the sheet
    assert alternative_sources(company) == []
    assert wire_keys({"company": "GlaxoSmithKline (GSK)", "sponsor_names": []}) == ["glaxosmithkline", "gsk"]
    assert "merck" not in wire_keys({"company": "Merck KGaA, Darmstadt (EMD Serono)", "sponsor_names": ["Merck, S.L., Spain"]})
    assert "medicus" in wire_keys({"company": "Antev", "sponsor_names": [], "wire_names": ["Medicus Pharma"]})
    index = ("<sitemapindex><sitemap><loc>https://sitemaps.globenewswire.com/news/en/latest.xml</loc></sitemap>"
             "<sitemap><loc>https://sitemaps.globenewswire.com/news/en/2024-01.xml</loc></sitemap></sitemapindex>")
    month = ("<urlset>"
             "<url><loc>https://www.globenewswire.com/news-release/2024/01/10/1/0/en/alphamab-oncology-announces-phase-3-results.html</loc></url>"
             "<url><loc>https://www.globenewswire.com/news-release/2024/01/11/2/0/en/another-company-launches-something.html</loc></url>"
             "</urlset>")
    latest = ("<urlset><url><loc>https://www.globenewswire.com/news-release/2026/12/14/3/0/en/alphamab-receives-approval.html</loc></url></urlset>")
    asked = []

    def handler(request):
        asked.append(str(request.url))
        if request.url.host == "sitemaps.globenewswire.com":
            body = {"/news-en.xml": index, "/news/en/latest.xml": latest, "/news/en/2024-01.xml": month}.get(request.url.path)
            return httpx.Response(200, text=body) if body else httpx.Response(404)
        return httpx.Response(404)

    async def go(state):
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await globenewswire_candidates(client, [company], state, asyncio.Semaphore(2))
    wire, state = asyncio.run(go({}))
    assert [c["url"].split("/")[-1] for c in wire["Alphamab (Jilin)"]] == ["alphamab-receives-approval.html", "alphamab-oncology-announces-phase-3-results.html"]
    assert wire["Alphamab (Jilin)"][0]["date"] == "2026-12-14" and state["months_done"] == ["2024-01"]
    asked.clear()
    wire2, _ = asyncio.run(go(state))  # second night: the finished month is not downloaded again
    assert not any("2024-01" in u for u in asked) and len(wire2["Alphamab (Jilin)"]) == 2
    assert not any("search" in u or "prnewswire" in u for u in asked)
    assert na.clean_title("Apr 22, 2026, 22:19 ET Alphamab Oncology Announces Result") == "Alphamab Oncology Announces Result"


def test_news_impact_scores_with_reasons():
    from app.news_agent import score_news
    trials = {"NCT1": {"phase": ["PHASE3"]}, "NCT2": {"phase": ["PHASE1"]}}
    assert score_news({"kinds": ["results"], "trial_ids": ["NCT1"], "drug_ids": ["letrozole"]}, trials) == \
        {"impact": "high", "impact_reason": "Results news about trial NCT1 (Phase 3)"}
    assert score_news({"kinds": ["news"], "trial_ids": ["NCT1"]}, trials)["impact"] == "high"
    assert score_news({"kinds": ["partnership"], "drug_ids": ["follitropin-alfa"]}, trials) == \
        {"impact": "medium", "impact_reason": "Deal or partnership involving follitropin alfa"}
    assert score_news({"kinds": ["business"], "drug_ids": []}, trials)["impact"] == "low"


def test_articles_get_a_short_summary():
    from app.news_summary import summarize_article
    text = ("MENU HOME NEWS COMPANY ANNOUNCES TOPLINE RESULTS Geneva, Switzerland, March 12, 2026 – Example Pharma, a company committed to "
            "fertility care, today announced positive topline results from the Phase 3 STAR trial (NCT01234567) of drug X in women undergoing IVF. "
            "The trial met its primary endpoint, with an ongoing pregnancy rate of 31.2% versus 25.0% with placebo. "
            "“We are delighted with these results,” said the Chief Executive Officer. "
            "The study enrolled 600 women at 40 sites in Europe. The company plans to file with the EMA in the second half of 2026. "
            "About Example Pharma: Example Pharma is a leader in innovative women's health medicines with a strong pipeline.")
    r = summarize_article("Example Pharma announces positive results", text, ["NCT01234567", "drug X"])
    assert r["what"].startswith("Example Pharma today announced positive topline results from the Phase 3 STAR trial")
    assert any("31.2%" in p for p in r["points"]) and any("second half of 2026" in p for p in r["points"])
    assert not any("delighted" in p or "leader in" in p for p in [r["what"], *r["points"]])
    assert summarize_article("x", "") == {"what": "", "points": []}


def test_full_text_kept_only_for_own_press_releases():
    from app.news_agent import _own_site, full_article, read_article
    html = ("<html><body><nav>Menu</nav><article><h1>Example Pharma announces results</h1>"
            "<p>Geneva, March 12, 2026 – Example Pharma today announced positive topline results from the Phase 3 STAR trial of drug X in women undergoing IVF.</p>"
            "<h2>About the STAR trial</h2><ul><li>The study enrolled 600 women at 40 sites in Europe, and the primary endpoint was ongoing pregnancy.</li></ul>"
            "<p>The trial met its primary endpoint, with an ongoing pregnancy rate of 31.2% versus 25.0% with placebo, the company said today.</p>"
            "<p>Forward-looking statements: this release contains statements about the future.</p><p>Media contacts: press@example.com</p>"
            "</article></body></html>")
    art = read_article(html, "https://example.com/news/star")
    full = full_article(art["title"], art["paragraphs"])
    texts = [p["t"] for p in full]
    assert texts[0].startswith("Geneva, March 12, 2026") and {"h": 1, "t": "About the STAR trial"} in full
    assert any(t.startswith("• The study enrolled 600 women") for t in texts)
    assert not any("Forward-looking" in t or "press@example.com" in t for t in texts)
    company = {"website": "https://www.example.com/", "press_pages": ["https://www.example.com/news"]}
    assert _own_site(company, "https://example.com/news/star") and not _own_site(company, "https://www.hindustantimes.com/x")
    assert full_article("t", [{"t": "Too short to be an article."}]) is None


def test_only_product_news_is_captured():
    from app.news_agent import classify, is_product_news
    from app.news_summary import summarize_article
    title = "FIERCE BIOTECH NAMES REPRONOVO A “FIERCE 15” BIOTECH COMPANY OF 2026"
    body = ("Lausanne, Switzerland, October 05, 2026 – ReproNovo today announced that Fierce Biotech has named it as one of 2026’s "
            "Fierce 15 biotechnology companies. The Company’s lead clinical programs include RPN-001 (leflutrozole), an oral aromatase "
            "inhibitor for male infertility, and RPN-002 (nolasiban), an oxytocin receptor antagonist for embryo transfer. "
            "RPN-001 is being evaluated in a U.S. Phase 2 trial in men with low sperm count (NCT06993155). "
            "RPN-002 (nolasiban) is being evaluated in an EU Phase 2 trial for embryo implantation and also for adenomyosis.")
    drugs, trials = ["leflutrozole", "nolasiban"], {"NCT06993155": "trial number"}
    # Out of scope: awards, management changes, financials, investor events (even when they name drugs in the text)
    assert classify(title, body) == ["corporate"] and not is_product_news(title, classify(title, body), drugs, trials)
    for t in ["Ferring appoints new Chief Executive Officer", "ReproNovo named one of the best places to work"]:
        assert not is_product_news(t, classify(t, ""), drugs, trials, "ReproNovo develops nolasiban. " * 3), t  # never
    # Funding and investor events: kept when about a tracked drug or trial, not when only company business
    money = ["ReproNovo raises CHF 65 million Series B financing", "Organon to present at the J.P. Morgan Healthcare Conference",
             "ReproNovo awarded EUR 2 million EU grant", "ReproNovo reports third quarter 2026 financial results"]
    about = "Geneva – ReproNovo today announced the financing. Proceeds will advance nolasiban into Phase 3 in IVF."
    business = "Geneva – ReproNovo today announced the financing. Proceeds are for general corporate purposes and new offices."
    for t in money:
        assert is_product_news(t, classify(t, about), ["nolasiban"], {}, about), t
        assert not is_product_news(t, classify(t, business), ["nolasiban"], {}, business), t
    assert not is_product_news("Notice of Annual General Meeting of Shareholders", ["news"], drugs, {}, "Agenda and voting."), "AGM"
    # In scope: news about a drug, product or trial
    for t in ["ReproNovo announces first participant dosed in EU Phase 2 trial of RPN-002",
              "Positive topline results for nolasiban in IVF", "FDA approves new follitropin delta pen",
              "Ferring and X sign licensing agreement for leflutrozole",
              "ReproNovo raises funding to advance nolasiban into Phase 3",  # the headline names the drug
              "Granata Bio Announces Initial Pregnancies in GRACE Study",  # trial linked by number
              "Granata Bio and Amphastar enter into an agreement for the commercialization of GB-hMG"]:
        assert is_product_news(t, classify(t, ""), drugs, trials), t
    for t in ["How to improve sperm motility: myths and facts", "Rusty Pool speaks with Inside Reproductive Health on embryology",
              "GenSci Showcases Innovation at CPHI Korea 2026", "Bharat Serums and Vaccines will acquire Firstline Pharma"]:
        assert not is_product_news(t, classify(t, ""), drugs, trials), t  # blogs, interviews, trade shows, takeovers
    # Summary fixes found on this article
    s = summarize_article(title, body, ["leflutrozole", "nolasiban", "NCT06993155"])
    assert s["what"].startswith("ReproNovo today announced that Fierce Biotech has named it")
    assert any(p.startswith("RPN-002 (nolasiban)") for p in s["points"])  # not "002 (nolasiban)"
    assert any("U.S. Phase 2 trial" in p for p in s["points"])  # "U.S." does not end the sentence


def _antev():
    trials = [{"registry_id": "NCT07914062", "registry": "ClinicalTrials.gov", "sponsor": "Antev Ltd.", "drug_ids": [],
               "title": "PRECISION-E2: Teverelix in Women With Endometriosis - Pharmacodynamics, Safety and Precision Medicine Correlates",
               "interventions": [{"name": "Teverelix DP"}, {"name": "Teverelix DP Placebo"}], "raw": {}}]
    companies = [{"company": "Antev", "sponsor_names": ["Antev Ltd."], "trial_ids": ["NCT07914062"]}]
    return na.build_matchers(trials, [], companies)


def test_own_uncatalogued_trial_drug_and_trial_name_from_title():
    assert na.own_drug_terms("Teverelix DP") == ["Teverelix"]
    assert na.own_drug_terms("Epelsiban (GSK557296)") == ["Epelsiban", "GSK557296"]
    assert na.own_drug_terms("Investigational product") == [] and na.own_drug_terms("Teverelix DP Placebo") == []
    m = _antev()
    assert m["acronyms"] == {"PRECISION-E2": ["NCT07914062"]}
    hit = na.match_article("Antev", "Medicus Pharma Initiates PRECISION-E2 Phase 2a Study of Teverelix in Endometriosis", "", m)
    assert hit["trials"]["NCT07914062"] == "trial name PRECISION-E2"
    hit = na.match_article("Antev", "Medicus Pharma doses first woman with endometriosis with teverelix", "", m)
    assert hit["trials"]["NCT07914062"] == "trial drug Teverelix"
    # the same drug in prostate cancer news is not news about the endometriosis trial
    assert na.match_article("Antev", "Medicus Pharma submits teverelix protocol in advanced prostate cancer", "", m) is None
    # only in this company's own news
    assert na.match_article("Other Co", "Teverelix study in endometriosis", "", m) is None
    # a headline rebuilt from the URL (lower case, no hyphen) still names the trial
    slug = "Medicus pharma initiates groundbreaking precision e2 phase 2a study of teverelix in endometriosis"
    assert na.match_article("Antev", slug, "", m, loose_title=True)["trials"]["NCT07914062"] == "trial name PRECISION-E2"


def test_globenewswire_release_refused_is_kept_on_its_headline(tmp_path, monkeypatch):
    import asyncio
    import json as _json
    import httpx
    url = ("https://www.globenewswire.com/news-release/2026/06/11/3310354/0/en/"
           "medicus-pharma-initiates-groundbreaking-precision-e2-phase-2a-study-of-teverelix-in-endometriosis.html")
    company = {"company": "Antev", "sponsor_names": ["Antev Ltd."], "trial_ids": ["NCT07914062"], "press_pages": [], "investor_pages": []}
    wire = [{"url": url, "title": "Medicus pharma initiates groundbreaking precision e2 phase 2a study of teverelix in endometriosis",
             "date": "2026-06-11", "page_kind": "newswire"}]
    checked, items = {}, {}

    def handler(request):
        return httpx.Response(403)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await na._company_run(client, company, _antev(), checked, items, 1e12, asyncio.Semaphore(2), wire)
    status = asyncio.run(go())
    item = next(iter(items.values()))
    assert item["trial_ids"] == ["NCT07914062"] and item["headline_only"] == "HTTP 403" and item["full"] is None
    assert status["headline_only"] == 1
    key = na.norm_url(url)
    assert checked[key]["e"] == "HTTP 403" and checked[key]["n"] == 1  # the page is tried again next night
