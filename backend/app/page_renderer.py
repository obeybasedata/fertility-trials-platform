"""Opens a page the way a browser does, for news and investor lists that a page draws with JavaScript.

Used only as the last resort for a page that answered normally (HTTP 200) but whose news list is not in
its HTML: the page, its feed, the list it links to, the links in its code and the site's sitemap have all
been tried first. It is never used for a site that refuses automated readers (HTTP 403 and the like):
that refusal is respected, not worked around. The browser identifies itself as it is (headless Chromium).

Needs Playwright and its Chromium (`pip install playwright` and `python -m playwright install --with-deps
chromium`, done by the nightly workflow). Without them every call simply returns None.
"""
from __future__ import annotations

import asyncio

MAX_PAGES_PER_RUN = 40
PAGE_TIMEOUT_MS = 30_000


class PageRenderer:
    def __init__(self) -> None:
        self._pw = None
        self._browser = None
        self._lock = asyncio.Lock()
        self._failed = False
        self.used = 0
        self.rendered: list[str] = []
        self._cache: dict[str, str | None] = {}

    async def html(self, url: str) -> str | None:
        """The page's HTML after its scripts have run, or None (not installed, limit reached, error)."""
        if url in self._cache:  # a page used by both the news and the deck readers is opened once
            return self._cache[url]
        if self._failed or self.used >= MAX_PAGES_PER_RUN:
            return None
        async with self._lock:
            if url in self._cache:
                return self._cache[url]
            try:
                if self._browser is None:
                    from playwright.async_api import async_playwright
                    self._pw = await async_playwright().start()
                    self._browser = await self._pw.chromium.launch(headless=True)
                self.used += 1
                page = await self._browser.new_page()
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
                    try:  # let the list arrive; a page that keeps polling still returns after the timeout
                        await page.wait_for_load_state("networkidle", timeout=12_000)
                    except Exception:
                        pass
                    self.rendered.append(url)
                    self._cache[url] = await page.content()
                    return self._cache[url]
                finally:
                    await page.close()
            except ImportError:
                self._failed = True  # Playwright is not installed here: never try again this run
                return None
            except Exception:
                self._cache[url] = None
                return None

    async def close(self) -> None:
        try:
            if self._browser is not None:
                await self._browser.close()
            if self._pw is not None:
                await self._pw.stop()
        except Exception:
            pass


# Set by the news agent for the length of one run (None outside a run).
RENDERER: PageRenderer | None = None
