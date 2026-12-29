import asyncio

from app import news_agent as na
from app import page_renderer

LUYE = """<div class=list>
<div class="item" style="cursor:pointer;" onclick="location.href='view.php?id=2444';"><div>15</div><div>2026-11</div>
<div>Luye Pharma Announces Results of Phase 3 Trial of LY01005 in China</div></div>
<div class="item" onclick="location.href='view.php?id=2436';"><div>31</div><div>2026-08</div>
<div>Luye Pharma Announces 2026 Interim Results and Business Highlights</div></div>
<div class="item" onclick="window.open('view.php?id=2430')"><div>05</div><div>2026-08</div>
<div>Luye Pharma Announces Submission of New Drug Application in Japan</div></div></div>"""

DRAWN = """<html><body><div class=row><span>2026-11-15</span>
<a href="/news/first-patient/abc-123">Company Announces First Patient Dosed in Phase 2 Endometriosis Trial</a></div>
<div class=row><span>2026-10-02</span><a href="/news/q3/def-456">Company Reports Third Quarter 2026 Financial Results Today</a></div>
<div class=row><span>2026-09-01</span><a href="/news/eshre/ghi-789">Company Presents New Data at the ESHRE Annual Meeting in Paris</a></div>
</body></html>"""


def test_clickable_boxes_are_read_as_links_with_their_dates():
    items = na.parse_listing(LUYE, "https://www.luye.cn/lvye_en/news.php")[0]
    assert [i["url"].rsplit("=", 1)[1] for i in items] == ["2444", "2436", "2430"]
    assert items[0]["title"] == "Luye Pharma Announces Results of Phase 3 Trial of LY01005 in China"
    assert [i["date"] for i in items] == ["2026-11-15", "2026-08-31", "2026-08-05"]


class FakeRenderer:
    def __init__(self, html):
        self.html_text, self.asked = html, []

    async def html(self, url):
        self.asked.append(url)
        return self.html_text


def test_rendered_list_is_used_only_when_a_renderer_exists():
    page_renderer.RENDERER = None
    assert asyncio.run(na._rendered_list("https://example.com/news")) == []
    fake = FakeRenderer(DRAWN)
    page_renderer.RENDERER = fake
    try:
        got = asyncio.run(na._rendered_list("https://example.com/news"))
    finally:
        page_renderer.RENDERER = None
    assert fake.asked == ["https://example.com/news"]
    assert len(got) == 3 and got[0]["date"] == "2026-11-15"


def test_renderer_without_playwright_returns_none(monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_playwright(name, *a, **k):
        if name.startswith("playwright"):
            raise ImportError(name)
        return real_import(name, *a, **k)

    monkeypatch.setattr(builtins, "__import__", no_playwright)
    r = page_renderer.PageRenderer()
    assert asyncio.run(r.html("https://example.com/")) is None
    assert asyncio.run(r.html("https://example.com/other")) is None  # gives up for the run after the first try


EIPICO = """<div><a href="NWSDetails.aspx?id=267"><img src=x.jpg></a>
<a href="NWSDetails.aspx?id=267">EIPICO has been selected as one of 34 international pharmaceutical companies</a></div>
<div><a href="NWSDetails.aspx?id=266">EIPICO opens its new production line for sterile products this year</a></div>
<div><a href="NWSDetails.aspx?id=265">EIPICO receives approval from the Egyptian Drug Authority for a medicine</a></div>
<a href="HTML.aspx?name=about">About EIPICO and its long history in the Egyptian market</a>"""


def test_undated_links_sharing_one_pattern_are_a_list():
    items = na.parse_listing(EIPICO, "https://www.eipico.com.eg/NWS.aspx?name=Eipico2_news")[0]
    assert [i["url"].rsplit("=", 1)[1] for i in items] == ["267", "266", "265"]


def test_spaced_and_chinese_dates():
    assert na.parse_date("18 12 2026 康宁杰瑞") == "2026-12-18"
    assert na.parse_date("发布于2026年3月5日") == "2026-03-05"
    assert na.parse_date("12 18 2026") is None


def test_foreign_text_is_translated_or_held(monkeypatch):
    from app import translate
    monkeypatch.setattr(na, "NEWS_TRANSLATOR", None)
    assert na._to_english("康宁杰瑞新闻", "正文", [])[3] is False
    monkeypatch.setattr(na, "NEWS_TRANSLATOR", translate.Translator(engine=lambda code, t: "EN:" + str(len(t)), cache_file=None))
    title, body, paras, ok = na._to_english("康宁杰瑞新闻", "", [{"t": "第一段"}, {"t": "KN046 phase 2"}])
    assert ok and title == "EN:6" and paras[0]["t"] == "EN:3" and paras[1]["t"] == "KN046 phase 2"


def test_deck_pages_count_as_read():
    st = {"status": "no articles", "pages": [{"url": "u1", "kind": "investor", "status": "empty", "error": "x", "found": 0}]}
    na._credit_deck_pages(st, {"pages": [{"url": "u1", "decks": 12}]})
    assert st["status"] == "ok" and st["pages"][0]["method"] == "slide decks" and st["pages"][0]["error"] is None


def test_summary_clean_up():
    from app.news_summary import clean_brief
    title = "Granata Bio Announces Strategic Investment and Collaboration with Gedeon Richter"
    b = clean_brief(title, {"what": f"Skip to content Back {title} May 15 Written by Sarah Faranda BOSTON, May 13, 2025 -- Granata Bio today announced a strategic partnership with Gedeon Richter.",
                            "points": ["Frattarelli, M.D., HCLD, Medical, Practice and Laboratory Director at the Fertility Institute.",
                                       "Use of Trademarks Prolia ® and Xgeva ® are registered trademarks of Amgen, Inc.",
                                       "denosumab, comprising two biosimilar products referencing Prolia® and Xgeva®, in the United",
                                       "The agreement includes an equity stake and a seat on the board of directors."]})
    assert b["what"] == "Granata Bio today announced a strategic partnership with Gedeon Richter."
    assert b["points"] == ["The agreement includes an equity stake and a seat on the board of directors."]


def test_summary_keeps_the_news_of_the_headline():
    from app.news_summary import summarize_article
    title = "Granata Bio Celebrates First Live Birth in Pivotal Phase III GRACE Study of GB-hMG"
    text = ("BOSTON, Dec.18, 2026 — Granata Bio is celebrating the first live birth in its pivotal Phase III GRACE study of "
            "investigational Granata Bio Human Menopausal Gonadotropin (GB-hMG) in women undergoing in vitro fertilization (IVF). "
            "The milestone comes after screening finished in October, when the study moved into treatment, embryo transfer, and pregnancy follow-up.\n"
            "GRACE was designed to measure cumulative live birth. Each participant is followed through every available embryo transfer "
            "from a single stimulation cycle, which makes this first birth a meaningful moment for the study and for the family at its center.\n"
            "“Every IVF journey begins with the hope of bringing a baby home,” said John L. Frattarelli, M.D., a GRACE Study Investigator.")
    b = summarize_article(title, text, ["GB-hMG"])
    assert b["what"].startswith("Granata Bio is celebrating the first live birth in its pivotal Phase III GRACE study")
    assert b["points"][0].startswith("The milestone comes after screening finished in October")
    assert not any("said" in p for p in b["points"])


def test_long_datelines_are_removed():
    from app.news_summary import clean_brief
    for line in ["PARSIPPANY, N.J., Dec. 15, 2026 (GLOBE NEWSWIRE) -- Teva today announced the launch of two biosimilar products in the U.S.",
                 "Saint-Prex, Switzerland – 10 March 2026 – Ferring today published its 2025 Annual Report and Sustainability Report."]:
        assert clean_brief("x", {"what": line, "points": []})["what"].split()[0] in ("Teva", "Ferring")
