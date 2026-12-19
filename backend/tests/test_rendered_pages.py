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
