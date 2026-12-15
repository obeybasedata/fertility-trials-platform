"""National registries (ISRCTN, IRCT, ANZCTR) and English translation."""
import asyncio
import io
from pathlib import Path
from xml.etree import ElementTree as ET

from openpyxl import Workbook

from app.agents import national as nat
from app.agents.base import screen_trial
from app.linking import build_trial_groups, declared_ids, ids_in_text
from app.translate import Translator, detect_language, english_record

FIX = Path(__file__).parent / "fixtures"


def test_isrctn_record_is_parsed_and_old_trials_are_skipped():
    root = ET.fromstring((FIX / "isrctn_sample.xml").read_bytes())
    recs = [nat.parse_isrctn(f) for f in root.findall("i:fullTrial", nat.NS)]
    t = recs[0]
    assert recs[1] is None  # started 2005
    assert t.registry_id == "ISRCTN95746843" and t.registry == "ISRCTN"
    assert t.status == "COMPLETED" and t.phase == ["PHASE2"] and t.study_type == "INTERVENTIONAL"
    assert t.start_date == "2015-09-01" and t.completion_date == "2016-08-31"
    assert t.interventions[0]["name"] == "Tadalafil" and t.interventions[0]["type"] == "DRUG"
    assert t.sponsor.startswith("Tecnológico de Monterrey") and t.sponsor_type == "other"
    assert t.country_names == ["Mexico"] and t.raw["sites"][0]["city"] == "Monterrey"
    assert t.raw["results_posted"] and "pubmed/27729968" in t.raw["outputs"][0]["url"]
    assert screen_trial(t)[0] == "kept"


def test_irct_page_is_parsed():
    t = nat.parse_irct((FIX / "irct_sample.html").read_text(encoding="utf-8"), "/trial/16861")
    assert t.registry_id == "IRCT2016102118662N3"
    assert t.title.startswith("Comparison of the efficacy of Menotropin")
    assert t.conditions == ["Anovulation infertility", "Male infertility"]
    assert [i["type"] for i in t.interventions] == ["DRUG", "DRUG"]
    assert "Menotropin" in t.interventions[1]["name"] or "menotropin" in t.interventions[1]["name"].lower()
    assert t.sponsor == "Avicenna Infertility Clinic" and t.sponsor_type == "industry"  # private sector
    assert t.status == "ACTIVE_NOT_RECRUITING" or t.status == "COMPLETED"
    assert t.first_posted == "2016-10-30" and t.start_date == "2016-11-21" and t.last_updated == "2017-02-01"
    assert t.raw["sites"][0] == {"name": "Avicenna Infertility Clinic", "city": "Tehran", "country": "Iran"}
    assert t.phase == ["PHASE3"]
    assert t.source_url == "https://en.irct.ir/trial/16861"


def _anzctr_book() -> bytes:
    """A workbook laid out like ANZCTR's download (sheet and column names as published)."""
    wb = Workbook()
    ws = wb.active
    ws.title = "TRIAL"
    cols = ["TRIAL ID", "ACTRN", "SUBMIT DATE", "APPROVAL DATE", "STUDY TITLE", "SCIENTIFIC TITLE", "INTERVENTIONS", "COMPARATOR",
            "STUDY TYPE", "PHASE", "ANTICIPATED START DATE", "ACTUAL START DATE", "ANTICIPATED END DATE", "ACTUAL END DATE",
            "RECRUITMENT STATUS", "RECRUITMENT COUNTRY", "PRIMARY SPONSOR TYPE", "PRIMARY SPONSOR NAME", "BRIEF SUMMARY"]
    ws.append(cols)
    ws.append([371879, "12620000123456", 43900, 43910, "Letrozole versus clomiphene for ovulation induction in PCOS",
               "A randomised trial of letrozole 2.5 mg versus clomiphene citrate", "Letrozole 2.5 mg daily for 5 days", "Clomiphene citrate 50 mg",
               "Interventional", "Phase 3", 43922, None, 44500, None, "Completed", "Australia", "Commercial sector/Industry",
               "Example Pharma Pty Ltd", "Infertility trial"])
    ws.append([12, "12610000000001", 40000, 40010, "Old trial", "", "Letrozole", "", "Interventional", "Phase 2", 40100, None, 40500,
               None, "Completed", "Australia", "Hospital", "Old Hospital", ""])
    for name, header, rows in [("HEALTH CONDITION", ["TRIAL ID", "HEALTH CONDITION"], [[371879, "Infertility"], [371879, "Polycystic ovary syndrome"]]),
                               ("INTERVENTION CODE", ["TRIAL ID", "INTERVENTION CODE"], [[371879, "Treatment: Drugs"]]),
                               ("HOSPITAL", ["TRIAL ID", "HOSPITAL"], [[371879, "Royal Hospital for Women - Randwick"]]),
                               ("COUNTRY OUTSIDE AUSTRALIA", ["TRIAL ID", "COUNTRY", "STATE"], [[371879, "New Zealand", ""]]),
                               ("ADDITIONAL TRIAL IDENTIFIERS", ["TRIAL ID", "ADDITIONAL TRIAL IDENTIFIERS"], [[371879, "NCT04000001"]]),
                               ("STUDY RESULTS", ["TRIAL ID", "TYPE", "IS PEER REVIEWED?", "DOI", "CITATIONS OR OTHER DETAILS"], [[371879, "Study results article", "Yes", "10.1000/x", ""]])]:
        s = wb.create_sheet(name)
        s.append(header)
        for r in rows:
            s.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    import zipfile
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("TrialDetails21.xlsx", buf.getvalue())
    return out.getvalue()


def test_anzctr_download_is_parsed():
    recs = nat.parse_anzctr(nat.read_anzctr_workbook(_anzctr_book()))
    assert len(recs) == 1  # the 2009 trial is outside the 2015-onward scope
    t = recs[0]
    assert t.registry_id == "ACTRN12620000123456"
    assert t.start_date == "2020-04-01" and t.first_posted == "2020-03-20"
    assert t.status == "COMPLETED" and t.phase == ["PHASE3"] and t.sponsor_type == "industry"
    assert t.conditions == ["Infertility", "Polycystic ovary syndrome"]
    assert t.interventions[0]["name"] == "Letrozole" and t.interventions[0]["type"] == "DRUG"
    assert t.country_names == ["Australia", "New Zealand"]
    assert t.raw["secondary_ids"] == ["NCT04000001"] and t.raw["results_posted"]
    assert screen_trial(t)[0] == "kept"


def test_anzctr_form_fields_skip_buttons():
    page = '<input type="hidden" name="__VIEWSTATE" value="abc&amp;d" /><input type="submit" name="ctl00$body$btnReset" value="RESET" />' \
           '<input type="text" name="ctl00$body$searchTxtBx" value="" />'
    assert nat._form_fields(page) == {"__VIEWSTATE": "abc&d", "ctl00$body$searchTxtBx": ""}


def test_ajax_delta_hidden_fields():
    delta = "13|updatePanel|ctl00_x|<div>ok</div>|9|hiddenField|__VIEWSTATE|abc|d1234|3|hiddenField|__EVENTVALIDATION|xyz|"
    assert nat.ajax_hidden_fields(delta) == {"__VIEWSTATE": "abc|d1234", "__EVENTVALIDATION": "xyz"}


def test_helpers():
    assert nat.phases("Phase II") == ["PHASE2"] and nat.phases("Phase 2 / Phase 3") == ["PHASE2", "PHASE3"]
    assert nat.phases("3") == ["PHASE3"] and nat.phases("2-3") == ["PHASE2", "PHASE3"]
    assert nat.phases("N/A") == ["NA"] and nat.phases("Phase 0") == ["EARLY_PHASE1"]
    assert nat.iso_date("01/09/2014") == "2014-09-01" and nat.iso_date(43922) == "2020-04-01"
    assert nat.iso_date("2016-10-30, 1395/08/09") == "2016-10-30"
    assert nat.status_code("Stopped early") == "TERMINATED" and nat.status_code("Not yet recruiting") == "NOT_YET_RECRUITING"
    assert nat.status_code("Active, not recruiting") == "ACTIVE_NOT_RECRUITING"


def test_unavailable_registries_report_why():
    for cls in (nat.ChiCTRAgent, nat.CTRIAgent, nat.JRCTAgent):
        agent = cls()
        assert asyncio.run(agent.sync()) == []
        assert agent.last_errors and agent.last_errors[0].startswith(("Blocked", "Offline"))


# --- translation -----------------------------------------------------------------------------

def test_language_detection():
    assert detect_language("Infertility trial") is None
    assert detect_language("不孕症患者的来曲唑研究") == "zh"
    assert detect_language("不妊症に対するレトロゾールの試験") == "ja"
    assert detect_language("ناباروری در زنان پیش از درمان") == "fa"


def test_non_english_fields_are_translated_and_originals_kept(tmp_path):
    fake = {"不孕症患者的来曲唑研究": "Letrozole study in infertile patients", "来曲唑": "Letrozole", "不孕症": "Infertility"}
    tr = Translator(engine=lambda code, text: fake[text], cache_file=tmp_path / "cache.json")
    rec = nat.TrialRecord(registry="ChiCTR", registry_id="ChiCTR2600000001", title="不孕症患者的来曲唑研究",
                          conditions=["不孕症"], interventions=[{"type": "DRUG", "name": "来曲唑"}])
    english_record(rec, tr)
    assert rec.title == "Letrozole study in infertile patients"
    assert rec.conditions == ["Infertility"] and rec.interventions[0]["name"] == "Letrozole"
    assert rec.raw["original"]["title"] == "不孕症患者的来曲唑研究" and "title" in rec.raw["translated"]
    tr.save()
    again = Translator(engine=lambda code, text: (_ for _ in ()).throw(AssertionError("cache not used")), cache_file=tmp_path / "cache.json")
    assert again.to_english("来曲唑") == ("Letrozole", True)


def test_missing_model_keeps_text_and_marks_it_pending(tmp_path):
    def broken(code, text):
        raise OSError("model unavailable")
    tr = Translator(engine=broken, cache_file=tmp_path / "c.json")
    rec = nat.TrialRecord(registry="IRCT", registry_id="IRCT1", title="ناباروری در زنان پیش از درمان")
    english_record(rec, tr)
    assert rec.title.startswith("ناباروری") and rec.raw["translation_pending"] == ["title"] and tr.pending == {"fa"}


# --- linking ------------------------------------------------------------------------------------

def test_new_registry_ids_are_recognised_and_linked():
    found = ids_in_text("Also ISRCTN95746843, ACTRN12620000123456, IRCT2016102118662N3, ChiCTR2600136190, CTRI/2020/01/022839, jRCTs031190123")
    regs = {r for r, _ in found}
    assert {"ISRCTN", "ANZCTR", "IRCT", "ChiCTR", "CTRI", "jRCT"} <= regs
    a = {"registry": "ANZCTR", "registry_id": "ACTRN12620000123456", "title": "x", "raw": {"secondary_ids": ["NCT04000001"]}}
    b = {"registry": "ClinicalTrials.gov", "registry_id": "NCT04000001", "title": "y", "raw": {}}
    assert ("ClinicalTrials.gov", "NCT04000001") in declared_ids(a)
    summary = build_trial_groups([a, b])
    assert a["group_id"] == b["group_id"] and summary["linked_groups"] == 1
