"""EU (EMA) and US (Drugs@FDA) approvals on drug profiles."""
from app.approvals import attach_approvals, eu_approvals

EMA = [  # two real EMA entries (Medicine pages JSON, December 2026), shortened, plus an unrelated one
    {"name_of_medicine": "Puregon", "medicine_status": "Authorised", "active_substance": "follitropin beta",
     "international_non_proprietary_name_common_name": "follitropin beta", "marketing_authorisation_developer_applicant_holder": "Organon N.V.",
     "marketing_authorisation_date": "02/05/1996", "medicine_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/puregon",
     "therapeutic_indication": "In the female: Puregon is indicated for the treatment of female infertility", "generic": "No", "biosimilar": "No", "orphan_medicine": "No"},
    {"name_of_medicine": "Elonva", "medicine_status": "Authorised", "active_substance": "corifollitropin alfa",
     "international_non_proprietary_name_common_name": "corifollitropin alfa", "marketing_authorisation_developer_applicant_holder": "Organon N.V.",
     "marketing_authorisation_date": "25/01/2010", "medicine_url": "https://www.ema.europa.eu/en/medicines/human/EPAR/elonva",
     "therapeutic_indication": "Controlled Ovarian Stimulation (COS)", "generic": "No", "biosimilar": "No", "orphan_medicine": "No"},
    {"name_of_medicine": "Unrelated", "medicine_status": "Authorised", "active_substance": "pembrolizumab",
     "international_non_proprietary_name_common_name": "pembrolizumab", "marketing_authorisation_date": "17/07/2015"},
]


def test_ema_medicines_are_matched_to_drug_profiles():
    eu = eu_approvals(EMA)
    assert [m["name"] for m in eu["follitropin-beta"]] == ["Puregon"]
    assert eu["follitropin-beta"][0]["date"] == "1996-05-02" and eu["follitropin-beta"][0]["holder"] == "Organon N.V."
    assert "corifollitropin-alfa" in eu


def test_approvals_are_attached_with_both_regions():
    drugs = [{"id": "follitropin-beta", "auto": {}}, {"id": "letrozole", "auto": {}}]
    infos = {"follitropin-beta": {"drugsfda": {"first_approval_date": "1997-09-29", "application": "NDA020582", "originator": "Organon"}}}
    attach_approvals(drugs, infos, EMA)
    fb = drugs[0]
    assert fb["approvals"]["us"]["application"] == "NDA020582" and "ApplNo=020582" in fb["approvals"]["us"]["url"]
    assert fb["approvals"]["eu"][0]["name"] == "Puregon"
    assert fb["auto"]["approved"]["value"] == "Yes (US & EU)"
    assert "approvals" not in drugs[1]  # nothing found: profile unchanged


def test_orange_book_patents_and_exclusivity():
    from app.approvals import attach_patents, parse_orange_book
    products = ("Ingredient~DF;Route~Trade_Name~Applicant~Strength~Appl_Type~Appl_No~Product_No~TE_Code~Approval_Date~RLD~RS~Type~Applicant_Full_Name\n"
                "LETROZOLE~TABLET;ORAL~FEMARA~NOVARTIS~2.5MG~N~020726~001~AB~Jul 25, 1997~Yes~Yes~RX~NOVARTIS PHARMACEUTICALS CORP\n"
                "PEMBROLIZUMAB~INJECTABLE;IV~X~MSD~1MG~N~999999~001~~Jan 1, 2015~Yes~Yes~RX~MSD\n")
    patents = ("Appl_Type~Appl_No~Product_No~Patent_No~Patent_Expire_Date_Text~Drug_Substance_Flag~Drug_Product_Flag~Patent_Use_Code~Delist_Flag~Submission_Date\n"
               "N~020726~001~9999999~Mar 3, 2040~Y~~U-1~~Jan 1, 2020\n"
               "N~020726~001~8888888~Jan 1, 2041~~Y~~Y~Jan 1, 2020\n")
    excl = "Appl_Type~Appl_No~Product_No~Exclusivity_Code~Exclusivity_Date\nN~020726~001~NP~Jun 1, 2030\n"
    ob = parse_orange_book(products, patents, excl)
    assert list(ob) == ["letrozole"]
    assert ob["letrozole"]["patents"] == [{"patent": "9999999", "expires": "2040-03-03", "trade_name": "Femara", "holder": "NOVARTIS PHARMACEUTICALS CORP",
                                           "application": "NDA020726", "covers": ["substance"], "use_code": "U-1", "url": "https://patents.google.com/patent/US9999999"}]
    assert ob["letrozole"]["exclusivity"][0] == {"code": "NP", "meaning": "New product", "expires": "2030-06-01", "trade_name": "Femara"}
    drugs = [{"id": "letrozole", "auto": {}}]
    attach_patents(drugs, ob)
    assert drugs[0]["auto"]["patent_expiry"]["value"] == "2040-03-03" and drugs[0]["approvals"]["us_patents"][0]["patent"] == "9999999"
