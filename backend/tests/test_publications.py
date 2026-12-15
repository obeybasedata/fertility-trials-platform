import asyncio, json
import httpx
from app import publications as pub

DRUG = {"id": "letrozole", "name": "Letrozole", "trial_ids": ["NCT1"],
        "auto": {"alias": {"value": ["CGS 20267", "Letrozol", "Femara", "FSH"]},
                 "brand_name": {"value": ["Femara", "Letrozole component of kisqali femara co-pack"]}}}


def test_names_and_query():
    assert pub.names_for(DRUG) == ["Letrozole", "CGS 20267", "Letrozol", "Femara"]
    assert pub.query_for(DRUG) == '("Letrozole"[tiab] OR "CGS 20267"[tiab] OR "Letrozol"[tiab] OR "Femara"[tiab])'


def test_run_with_fake_pubmed(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, "PUB_FILE", tmp_path / "publications.json"); monkeypatch.setattr(pub, "PUB_DIR", tmp_path / "publications")
    calls = []

    def handler(req):
        calls.append(req.url.path)
        q = dict(req.url.params)
        if req.url.path.endswith("esearch.fcgi"):
            fert = "Infertility" in q["term"]
            return httpx.Response(200, json={"esearchresult": {"count": "919" if fert else "21000", "idlist": ["111", "222"] if fert else []}})
        return httpx.Response(200, json={"result": {"uids": ["111", "222"],
            "111": {"uid": "111", "title": "Letrozole vs clomiphene  in PCOS.", "authors": [{"name": "Legro RS", "authtype": "Author"}] * 5,
                    "fulljournalname": "N Engl J Med", "pubdate": "2014 Jul 10", "sortpubdate": "2014/07/10 00:00",
                    "articleids": [{"idtype": "doi", "value": "10.1056/x"}], "pubtype": ["Journal Article", "Randomized Controlled Trial"]},
            "222": {"uid": "222", "title": "A review", "authors": [], "source": "Fertil Steril", "pubdate": "2026", "articleids": [], "pubtype": ["Review"]}}})

    out = asyncio.run(pub.run_publications([DRUG, {"id": "fsh", "name": "FSH", "generic": True, "trial_ids": ["x"]}], transport=httpx.MockTransport(handler)))
    e = out["drugs"]["letrozole"]
    assert e["count_all"] == 21000 and e["count_fertility"] == 919
    p = e["papers"][0]
    assert p["title"] == "Letrozole vs clomiphene in PCOS." and p["authors"][-1] == "et al." and p["types"] == ["RCT"] and p["doi"] == "10.1056/x"
    assert "fsh" not in out["drugs"] and len(calls) == 3
    # within a week nothing is asked again
    out2 = asyncio.run(pub.run_publications([DRUG], transport=httpx.MockTransport(handler)))
    assert len(calls) == 3 and out2["drugs"]["letrozole"]["count_fertility"] == 919
    assert "papers" not in json.loads((tmp_path / "publications.json").read_text())["drugs"]["letrozole"]
    assert len(json.loads((tmp_path / "publications" / "letrozole.json").read_text())["papers"]) == 2


def test_pubmed_down_keeps_old_entries(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, "PUB_FILE", tmp_path / "publications.json"); monkeypatch.setattr(pub, "PUB_DIR", tmp_path / "publications")
    (tmp_path / "publications.json").write_text(json.dumps({"drugs": {"letrozole": {"checked": "2000-01-01", "names": [], "count_all": 5, "papers": []}}}))
    monkeypatch.setattr(pub.asyncio, "sleep", lambda s: asyncio.sleep(0))
    out = asyncio.run(pub.run_publications([DRUG], transport=httpx.MockTransport(lambda r: httpx.Response(503))))
    assert out["drugs"]["letrozole"]["count_all"] == 5 and out["run"]["errors"] == 1


def test_abstracts_link_to_drugs_and_trials(tmp_path, monkeypatch):
    from app import abstracts as ab
    src = tmp_path / "a.json"
    src.write_text(json.dumps({"abstracts": [
        {"meeting": "ESHRE 2026", "code": "O-012", "title": "Letrozole versus clomiphene in PCOS (NCT01234567)", "finding": "Higher live birth"},
        {"meeting": "ASRM 2026", "title": "A new gel", "drugs": "PKB171; Unknown drug"}]}))
    monkeypatch.setattr(ab, "SOURCE", src)
    drugs = [{"id": "letrozole", "name": "Letrozole", "auto": {"alias": {"value": ["Femara"]}}}, {"id": "pkb171", "name": "PKB171"}]
    out = ab.build_abstracts(drugs, [{"registry_id": "NCT01234567"}])
    assert out["meetings"] == ["ASRM 2026", "ESHRE 2026"]
    assert out["abstracts"][0]["drug_ids"] == ["letrozole"] and out["abstracts"][0]["trial_ids"] == ["NCT01234567"]
    assert out["abstracts"][1]["drug_ids"] == ["pkb171"] and out["abstracts"][1]["unmatched_drugs"] == ["unknown drug"]


def test_trial_papers_found_by_registry_number(tmp_path, monkeypatch):
    monkeypatch.setattr(pub, "TRIAL_PAPERS_FILE", tmp_path / "trial_papers.json")
    seen = []

    def handler(request):
        term = request.url.params.get("term", "")
        if "esearch" in request.url.path:
            seen.append(term)
            ids = ["111"] if "NCT01234567" in term else []
            return httpx.Response(200, json={"esearchresult": {"count": str(len(ids)), "idlist": ids}})
        return httpx.Response(200, json={"result": {"uids": ["111"], "111": {"uid": "111", "title": "Letrozole trial results", "fulljournalname": "Hum Reprod", "pubdate": "2024", "sortpubdate": "2024/01/01", "articleids": [{"idtype": "doi", "value": "10.1/x"}]}}})

    trials = [{"registry_id": "NCT01234567", "registrations": [{"id": "NCT01234567"}, {"id": "2019-000111-22"}], "is_primary": True},
              {"registry_id": "2019-000111-22", "is_primary": False},
              {"registry_id": "ISRCTN12345678", "is_primary": True}]
    out = asyncio.run(pub.run_trial_papers(trials, transport=httpx.MockTransport(handler)))
    assert seen[0] == '"NCT01234567"[si] OR "2019-000111-22"[si]'
    assert out["trials"]["NCT01234567"]["papers"][0]["title"] == "Letrozole trial results"
    assert out["trials"]["ISRCTN12345678"]["papers"] == [] and "2019-000111-22" not in out["trials"]
