import httpx

from app import approvals as ap

# Shape of openFDA's Orange Book API (https://api.fda.gov/drug/orangebook.json), checked 19 Dec 2026.
ORILISSA = {
    "approval_date": "20180723", "product_number": "001",
    "patents": [
        {"patent_number": "7419983", "expiration_date": "20290706", "drug_substance_flag": True, "drug_product_flag": True,
         "patent_use_code": "U-2360", "patent_submission_date": "20180820"},
        {"patent_number": "11542239", "expiration_date": "20390723", "drug_substance_flag": True, "drug_product_flag": True,
         "patent_submission_date": "20230206"}],
    "products": [{"active_ingredients": [{"name": "ELAGOLIX SODIUM", "strength": "EQ 150MG BASE"}], "brand_name": "ORILISSA",
                  "application_name": "ABBVIE", "application_type": "N", "application_number": "210450",
                  "reference_listed_drug": True, "reference_standard": False, "marketing_status": "HUMAN PRESCRIPTION DRUG",
                  "application_full_name": "ABBVIE INC", "dosage_form": "TABLET", "route": "ORAL"}]}
ORILISSA_200 = {**ORILISSA, "product_number": "002",
                "products": [{**ORILISSA["products"][0], "active_ingredients": [{"name": "ELAGOLIX SODIUM", "strength": "EQ 200MG BASE"}]}]}
FEMARA_OLD = {"approval_date": "19970725", "product_number": "001", "exclusivity": [{"exclusivity_code": "NCE", "exclusivity_expiration_date": "20020725"}],
              "products": [{"active_ingredients": [{"name": "LETROZOLE", "strength": "2.5MG"}], "brand_name": "FEMARA",
                            "application_type": "N", "application_number": "020726", "application_full_name": "NOVARTIS PHARMACEUTICALS CORP",
                            "reference_listed_drug": True, "marketing_status": "HUMAN PRESCRIPTION DRUG", "dosage_form": "TABLET",
                            "route": "ORAL", "therapeutic_equivalence_codes": ["AB"]}]}


def test_records_become_products_patents_and_exclusivity_per_drug():
    out = ap.parse_orange_book_api([ORILISSA, ORILISSA_200, FEMARA_OLD], {"LETROZOLE": 31})
    ela = out["elagolix"]
    assert [p["ingredients"] for p in ela["products"]] == ["Elagolix Sodium EQ 150MG BASE", "Elagolix Sodium EQ 200MG BASE"]
    assert ela["products"][0]["application"] == "NDA210450" and ela["products"][0]["approved"] == "2018-07-23"
    assert ela["products"][0]["status"] == "Prescription Drug" and ela["products"][0]["reference_listed_drug"]
    # the same patent listed under two strengths is one row
    assert [p["patent"] for p in ela["patents"]] == ["7419983", "11542239"]
    assert ela["patents"][0]["expires"] == "2029-07-06" and ela["patents"][0]["covers"] == ["substance", "product"]
    assert ela["patents"][0]["use_code"] == "U-2360" and ela["patents"][1]["use_code"] == ""
    let = out["letrozole"]
    assert let["exclusivity"][0]["code"] == "NCE" and let["exclusivity"][0]["meaning"] == "New chemical entity"
    assert let["products"][0]["te_codes"] == ["AB"] and let["generics"] == 31


def test_api_is_queried_for_brand_products_and_generic_counts():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if "count=" in str(request.url):
            return httpx.Response(200, json={"results": [{"term": "LETROZOLE", "count": 31}]})
        return httpx.Response(200, json={"meta": {"results": {"total": 2}}, "results": [ORILISSA, FEMARA_OLD]})

    with httpx.Client(transport=httpx.MockTransport(handler)) as c:
        records, generics = ap.fetch_orange_book_api(["elagolix", "letrozole"], c)
    assert len(records) == 2 and generics == {"LETROZOLE": 31}
    assert "application_type:N" in seen[0] and "(elagolix+letrozole)" in seen[0] and "application_type:A" in seen[1]


def test_terms_skip_non_drug_words():
    drugs = [{"name": "Letrozole"}, {"name": "Vitamin D"}, {"name": "Elagolix sodium"}, {"name": "Teverelix", "uncatalogued": True}]
    assert ap.orange_book_terms(drugs) == ["elagolix", "letrozole"]


def test_api_failure_falls_back_to_cached_data(tmp_path, monkeypatch):
    cache = tmp_path / "orange_book.json"
    cache.write_text('{"fetched_at": "2026-12-15T00:00:00+00:00", "source": "old", "drugs": {"letrozole": {"patents": [], "exclusivity": []}}}')

    def boom(*a, **k):
        raise httpx.ConnectError("down")
    monkeypatch.setattr(ap, "fetch_orange_book_api", boom)
    monkeypatch.setattr(ap.httpx, "get", boom)
    assert ap.load_orange_book(cache, fetch=True, drugs=[{"name": "Letrozole"}]) == {"letrozole": {"patents": [], "exclusivity": []}}


def test_ethinyl_estradiol_is_not_estradiol():
    pill = {"approval_date": "20060316", "product_number": "001",
            "products": [{"active_ingredients": [{"name": "DROSPIRENONE", "strength": "3MG"}, {"name": "ETHINYL ESTRADIOL", "strength": "0.02MG"}],
                          "brand_name": "YAZ", "application_type": "N", "application_number": "021676", "marketing_status": "HUMAN PRESCRIPTION DRUG"}]}
    combo = {"approval_date": "20200529", "product_number": "001",
             "products": [{"active_ingredients": [{"name": "ELAGOLIX SODIUM,ESTRADIOL,NORETHINDRONE ACETATE", "strength": "x"}],
                           "brand_name": "ORIAHNN", "application_type": "N", "application_number": "213388", "marketing_status": "HUMAN PRESCRIPTION DRUG"}]}
    out = ap.parse_orange_book_api([pill, combo])
    assert "estradiol" in out and [p["brand"] for p in out["estradiol"]["products"]] == ["Oriahnn"]


def test_use_code_meanings_from_fda_table_and_stored_copy():
    html = '<table id="example"><tr><td>U-2360</td><td>MANAGEMENT OF MODERATE TO SEVERE PAIN ASSOCIATED WITH ENDOMETRIOSIS</td></tr><tr><td>U-1</td><td>PREVENTION &amp; MORE</td></tr></table>'
    assert ap.parse_use_codes(html) == {"U-2360": "MANAGEMENT OF MODERATE TO SEVERE PAIN ASSOCIATED WITH ENDOMETRIOSIS", "U-1": "PREVENTION & MORE"}
    stored = ap.load_use_codes(fetch=False)
    assert stored["U-2810"].startswith("METHOD OF SUPPORTING EMBRYO IMPLANTATION")
    drugs = [{"id": "elagolix"}]
    ap.attach_patents(drugs, ap.parse_orange_book_api([ORILISSA]), stored)
    pats = drugs[0]["approvals"]["us_patents"]
    assert pats[0]["use_meaning"] == "MANAGEMENT OF MODERATE TO SEVERE PAIN ASSOCIATED WITH ENDOMETRIOSIS"
    assert "use_meaning" not in pats[1]  # a substance patent has no use code
