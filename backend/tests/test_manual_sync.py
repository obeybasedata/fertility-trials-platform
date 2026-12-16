import asyncio

import httpx
import pytest

from app.agents import base
from app.agents.base import SourceBlocked, get_with_retry
from app.agents.national import ANZCTRAgent
from app.sync_job import SYNC_TARGETS, parse_only


def test_parse_only_picks_the_named_agents():
    assert parse_only(["app.sync_job"]) is None
    assert parse_only(["x", "--only", "all"]) is None
    assert parse_only(["x", "--only=CTIS, news"]) == {"ctis", "news"}
    assert parse_only(["x", "--only", "eudract,papers,drugs"]) == {"eudract", "papers", "drugs"}
    assert {"clinicaltrials.gov", "anzctr", "news", "papers", "drugs"} <= set(SYNC_TARGETS)
    with pytest.raises(SystemExit):
        parse_only(["x", "--only", "ctis;rm -rf /"])


def test_get_with_retry_survives_dropped_connections_and_busy_answers(monkeypatch):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.RemoteProtocolError("peer closed connection", request=request)
        if calls["n"] == 2:
            return httpx.Response(503)
        return httpx.Response(200, text="ok")

    async def no_sleep(_):
        return None
    monkeypatch.setattr(base.asyncio, "sleep", no_sleep)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            return await get_with_retry(c, "https://example.org/trial/1", tries=3)
    r = asyncio.run(go())
    assert r.status_code == 200 and calls["n"] == 3


def test_get_with_retry_gives_up_after_the_last_try(monkeypatch):
    async def no_sleep(_):
        return None
    monkeypatch.setattr(base.asyncio, "sleep", no_sleep)

    def handler(request):
        raise httpx.ConnectTimeout("timed out", request=request)

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            await get_with_retry(c, "https://example.org/", tries=2)
    with pytest.raises(httpx.ConnectTimeout):
        asyncio.run(go())


def test_anzctr_bot_protection_is_reported_as_blocked(monkeypatch):
    def handler(request):
        return httpx.Response(403, text="<title>Managed Challenge / I'm Under Attack Mode</title>")
    real = httpx.AsyncClient
    monkeypatch.setattr("app.agents.national.httpx.AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **{k: v for k, v in kw.items() if k != "transport"}))
    with pytest.raises(SourceBlocked) as err:
        asyncio.run(ANZCTRAgent().search(["infertility", "subfertility"]))
    assert "Blocked" in str(err.value) and "403" in str(err.value) and "search page" in str(err.value)


def test_a_registry_that_blocks_us_shows_as_blocked_not_broken():
    from app.health import build_agent_health
    runs = [{"registry": "ANZCTR", "started_at": "2026-12-16T18:30:00+00:00", "completed_at": "2026-12-16T18:31:00+00:00",
             "found": 0, "error": None, "warnings": ["Blocked: ANZCTR's bot protection …"], "unavailable": "Blocked: ANZCTR's bot protection …"}]
    anz = next(a for a in build_agent_health([], runs, []) if a["key"] == "anzctr")
    assert anz["status"] == "blocked" and anz["headline"] == "Blocked by the registry" and anz["notes"][0].startswith("Blocked: ANZCTR")
