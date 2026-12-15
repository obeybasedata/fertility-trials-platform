import json
from datetime import datetime, timezone

import httpx
from app import digest as dg

NOW = datetime(2026, 12, 21, 3, 0, tzinfo=timezone.utc)


def _data(tmp_path, monkeypatch):
    d = tmp_path / "data"; d.mkdir()
    trials = [{"registry_id": "NCT1", "registry": "ClinicalTrials.gov", "title": "Letrozole in PCOS", "sponsor": "Cairo University", "sponsor_type": "OTHER",
               "status": "RECRUITING", "phase": ["PHASE3"], "drug_ids": ["letrozole"], "conditions": ["PCOS"], "interventions": [], "company_id": "cairo-university"},
              {"registry_id": "NCT2", "registry": "ClinicalTrials.gov", "title": "Follitropin delta", "sponsor": "Ferring", "sponsor_type": "INDUSTRY",
               "status": "COMPLETED", "phase": ["PHASE3"], "drug_ids": ["follitropin-delta"], "conditions": [], "interventions": [], "company_id": "ferring"}]
    history = [{"registry_id": "NCT1", "change_type": "added", "title": "Letrozole in PCOS", "sponsor": "Cairo University", "detected_at": "2026-12-18T00:00:00Z"},
               {"registry_id": "NCT2", "change_type": "updated", "summary": "Status: Recruiting → Completed", "detected_at": "2026-12-19T00:00:00Z"},
               {"registry_id": "NCT2", "change_type": "updated", "summary": "old change", "detected_at": "2026-11-01T00:00:00Z"}]
    news = {"items": [{"id": "n1", "company": "Ferring", "title": "Ferring news", "url": "https://x", "date": "2026-12-17", "found_at": "2026-12-17T00:00:00Z",
                       "drug_ids": ["follitropin-delta"], "trial_ids": [], "related_trial_ids": ["NCT2"]}]}
    for name, v in (("trials", trials), ("history", history), ("news", news), ("companies", [{"id": "ferring", "name": "Ferring"}]),
                    ("drugs", [{"id": "letrozole", "name": "Letrozole"}])):
        (d / f"{name}.json").write_text(json.dumps(v))
    monkeypatch.setattr(dg, "DATA", d)
    monkeypatch.setattr(dg, "PREVIEW", tmp_path / "preview")
    return dg.Data(NOW)


def test_sections_and_render(tmp_path, monkeypatch):
    data = _data(tmp_path, monkeypatch)
    s_company = data.section({"kind": "company", "target": "ferring", "label": "Ferring"})
    assert len(s_company["changed"]) == 1 and len(s_company["news"]) == 1  # the November change is outside the week
    s_search = data.section({"kind": "search", "target": json.dumps({"query": "letrozole", "phase": "PHASE3"}), "label": "letrozole"})
    assert s_search["trials"] == 1 and len(s_search["added"]) == 1 and s_search["news"] == []
    subject, body, text = dg.render("a@b.c", [s_company, s_search], data)
    assert "1 new, 1 changed, 1 news" in subject and "NCT1" in body and "Status: Recruiting" in text
    assert dg.render("a@b.c", [data.section({"kind": "trial", "target": "NCT9", "label": "x"})], data) is None


def test_main_sends_one_email_per_user(tmp_path, monkeypatch):
    _data(tmp_path, monkeypatch)
    real_data = dg.Data
    monkeypatch.setattr(dg, "Data", lambda: real_data(NOW))
    sent = []

    def handler(req):
        if "rest/v1/follows" in str(req.url):
            return httpx.Response(200, json=[{"email": "a@b.c", "kind": "drug", "target": "follitropin-delta", "label": "Follitropin delta"},
                                             {"email": "z@b.c", "kind": "trial", "target": "NCT9", "label": "quiet"}])
        if "resend" in str(req.url):
            sent.append(json.loads(req.content)); return httpx.Response(200, json={"id": "1"})
        return httpx.Response(200)
    real_client = httpx.Client
    monkeypatch.setattr(dg.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    for k, v in {"SUPABASE_URL": "https://p.supabase.co", "SUPABASE_SERVICE_ROLE_KEY": "k", "RESEND_API_KEY": "r", "DIGEST_FROM": "Digest <d@x.org>"}.items():
        monkeypatch.setenv(k, v)
    assert dg.main() == 0
    assert [m["to"] for m in sent] == [["a@b.c"]] and "Ferring news" in sent[0]["html"]

