"""IS 800:2026 support (2026-12): the NL tools follow the edition of the HR package -- clause map, corpus collection,
reference rotations, Table 10 / Table 2 / 10.8.2(d) / 15.2.1.2 member rules, the Annex B-1.1 scope as information
only (owner ruling 2026-12-08), and the edition-aware report text. The 2007 behaviour stays the default."""
import json
import math
import os
import types

import pytest

from snl import is800 as ED
from snl import rag


@pytest.fixture(autouse=True)
def _reset_edition():
    ED.set_edition(ED.DEFAULT)
    yield
    ED.set_edition(ED.DEFAULT)


# ------------------------------------------------------------------ edition state and the job record
def test_default_is_2007_and_unknown_editions_are_refused():
    assert ED.edition() == "2007" and not ED.fourth()
    with pytest.raises(ValueError):
        ED.check("2000")


def test_using_restores_the_previous_edition():
    with ED.using("2026"):
        assert ED.fourth() and ED.label() == "IS 800:2026"
    assert ED.edition() == "2007"


def test_job_edition_reads_calc_package_then_basis_then_cfg(tmp_path):
    a = tmp_path / "a"; (a / "design").mkdir(parents=True)
    (a / "design" / "calc_package.json").write_text(json.dumps({"is800_edition": "2026"}))
    b = tmp_path / "b"; b.mkdir()
    (b / "is800_basis.json").write_text(json.dumps({"is800_edition": "2026"}))
    c = tmp_path / "c"; c.mkdir()
    (c / "cfg.py").write_text('EDITION = "2026"\nCFG = dict(is800_edition=EDITION)\n')
    d = tmp_path / "d"; d.mkdir()
    (d / "cfg.py").write_text("CFG = dict(jurisdiction='india')\n")
    unit = a / "units" / "U1"; unit.mkdir(parents=True)
    assert [ED.job_edition(p) for p in (a, b, c, d, unit)] == ["2026", "2026", "2026", "2007", "2026"]
    assert ED.use_job(a) == "2026" and ED.fourth()


def test_from_record_falls_back_to_2007():
    assert ED.from_record({"is800_edition": "2026"}) == "2026"
    assert ED.from_record({}) == "2007" and ED.from_record(None) == "2007"


def test_clause_map_moves_with_the_edition():
    assert ED.clause("scbf", "2007") == "12.8.1" and ED.clause("scbf", "2026") == "18.8.1"
    assert ED.clause("notional", "2026") == "11.3.6" and ED.clause("bending", "2026") == "15.2.1.2"
    assert ED.clause("ndf", "2007") is None and "18.13" in ED.clause("ndf", "2026")
    assert "1.5 Ze" in ED.b12_basis("2026") and "1.5 Ze" not in ED.b12_basis("2007")


# ------------------------------------------------------------------ corpus
def test_rag_points_the_document_at_the_edition_collection():
    assert rag.DOCUMENTS["IS800"][0] == "engineering_standards_IS800_2007" and rag.STEMS["IS800"] == "IS_800_2007"
    ED.set_edition("2026")
    assert rag.DOCUMENTS["IS800"][0] == "engineering_standards_IS800" and rag.STEMS["IS800"] == "IS_800_2026"
    assert rag.TITLES["IS800"] == "IS 800:2026"


def test_collection_map_json_matches_the_module():
    from snl import india_collections as IC
    path = os.path.join(os.path.dirname(IC.__file__), "india_collection_stems.json")
    data = json.load(open(path, encoding="utf-8"))
    blob = json.dumps(data)
    assert "IS_800_2026" in blob and "engineering_standards_IS800_2007" in blob
    assert IC.STEM_TO_COLLECTION["IS_800_2026"] == "engineering_standards_IS800"
    assert IC.STEM_TO_COLLECTION["IS_800_2007"] == "engineering_standards_IS800_2007"


# ------------------------------------------------------------------ reference rotations
def test_2026_omf_and_ndf_state_no_rotation():
    omf = ED.reference_rotation("OMRF", "2026")
    assert omf["value"] is None and "18.10.1" in omf["note"]
    ndf = ED.reference_rotation("NDF", "2026")
    assert ndf["value"] is None and "18.13" in ndf["note"]
    assert ED.reference_rotation("OMRF", "2007")["value"] == 0.02


def test_2026_braced_and_special_frames_keep_their_values_with_new_clauses():
    assert ED.reference_rotation("SCBF", "2026")["refs"][0]["clause"].endswith("18.8.1")
    assert ED.reference_rotation("OCBF", "2026")["value"] == 0.02
    assert ED.reference_rotation("SMF", "2026")["value"] == 0.04
    combo = ED.reference_rotation("OMRF+OCBF", "2026")
    assert combo["value"] == 0.02 and combo["parts"] == {"OMRF": None, "OCBF": 0.02} and "18.10.1" in combo["note"]


# ------------------------------------------------------------------ member rules (pushover / NLRHA / DDM)
def test_table10_a0_curve_and_cold_formed_tubes():
    from pushover import india_materials as IM
    ED.set_edition("2026")
    tube = {"tube": True, "type": "CHS"}
    assert IM.buckling_classes(tube, "hot_rolled", 250.0)["zz"] == "a"
    assert IM.buckling_classes(tube, "hot_rolled", 450.0)["zz"] == "a0"
    assert IM.buckling_classes(tube, "cold_formed", 250.0)["zz"] == "c"
    assert IM.buckling_classes({"type": "ISA"}, "hot_rolled", 250.0)["zz"] == "b"
    assert IM.ALPHA["a0"] == 0.13


def test_printed_radical_is_the_design_basis_and_table8_the_model_basis():
    from pushover import india_materials as IM
    lam = 1.0
    ED.set_edition("2026")
    design, model = IM.chi(lam, "b"), IM.chi(lam, "b", basis="model")
    phi = 0.5 * (1 + 0.34 * (lam - 0.2) + lam * lam)
    assert design == pytest.approx(1.0 / (phi + math.sqrt(phi * phi + lam * lam)))
    assert model == pytest.approx(1.0 / (phi + math.sqrt(phi * phi - lam * lam)))
    assert design < model
    ED.set_edition("2007")
    assert IM.chi(lam, "b") == pytest.approx(model)


def test_welded_i_class_limits_follow_the_edition():
    from pushover import india_materials as IM
    sec = "WI400X200X16X12"
    assert IM.welded_i_class(sec, 250.0)["limits"]["web"][0] == pytest.approx(84.0)
    ED.set_edition("2026")
    r = IM.welded_i_class(sec, 250.0)
    assert r["limits"]["web"] == pytest.approx((70.0, 80.0, 117.0)) and r["limits"]["flange"][0] == pytest.approx(8.7)


def test_2026_effective_section_and_plastic_modulus_cap():
    from pushover import india_materials as IM
    sec, fy = "WI1000X250X14X6", 345.0
    ED.set_edition("2026")
    e = IM.welded_i_effective(sec, fy)
    assert e["A_eff_mm2"] < e["A_gross_mm2"] and e["Ze_eff_mm3"] <= e["Ze_gross_mm3"] and e["web_deducted_mm"] > 0
    sec = "NPB400X180X57.38"                                   # rolled I: minor-axis Zp/Ze > 1.5
    sp = IM.section_props_mm(sec)
    assert sp["Zy"] > 1.5 * sp["Sy"]
    cap = IM.section_capacity(sec, 250.0)
    assert cap["is800_edition"] == "2026" and "1.5 Ze" in cap["cite"]
    assert cap["Mdy_Nmm"] == pytest.approx(1.5 * sp["Sy"] * 250.0 / 1.10)
    ED.set_edition("2007")
    assert IM.section_capacity(sec, 250.0)["Mdy_Nmm"] == pytest.approx(sp["Zy"] * 250.0 / 1.10)


# ------------------------------------------------------------------ DDM: B-1.1 information only, report text
def test_b11_scope_is_information_and_never_enforced(tmp_path):
    from steltic_ddm import india_checks as IC
    nm = types.SimpleNamespace(job_dir=str(tmp_path), members=[
        types.SimpleNamespace(section="WI1000X250X14X6", role="col", kind="col")])
    for ed in ("2007", "2026"):
        ED.set_edition(ed)
        r = IC.b11_preconditions(nm, lambda s, k: 345.0)
        assert r["enforced"] is False and r["met"] is False and "information only" in r["ruling"]
        assert r["is800_edition"] == ed and "not checked" in r["lateral_restraint"]
    assert "1893" in r["earthquake"]


def test_section_class_2026_for_chs_and_angles():
    from steltic_ddm import india_checks as IC
    ED.set_edition("2026")
    sp = {"tube": True, "type": "CHS", "D": 100.0, "t": 2.0, "label": "CHS100X2"}
    assert IC._section_class_2026(sp, 1.0)["cls"] == "compact"            # D/t 50: 48 < 50 <= 68
    ang = {"type": "ISA", "bf": 100.0, "d": 100.0, "t_mm": 10.0, "label": "ISA100X100X10"}
    assert IC._section_class_2026(ang, 1.0)["cls"] == "semi-compact"      # b/t 10: 9.7 < 10 <= 14.5
    ang["t_mm"] = 12.0
    assert IC._section_class_2026(ang, 1.0)["cls"] == "plastic"           # b/t 8.3 <= 8.7


def test_ddm_report_statement_follows_the_stored_edition():
    from steltic_ddm import report_ddm as R
    R._edition_of({"is800_edition": "2026"})
    s = R.is_statement()
    assert "IS 800:2026" in s and "requires none" in s
    R._edition_of({"is800_edition": "2007"})
    assert R.is_statement() == R.IS_STATEMENT


def test_nlrha_criteria_name_the_2026_clauses():
    from nlrha import design_criteria as DC
    ED.set_edition("2026")
    line = DC.is800_doc_line()
    assert line.startswith("IS 800:2026") and "18" in line and "11.1.1" in line


# ------------------------------------------------------------------ the user chooses the analyses (each optional)
def _ddm_only_job(tmp_path):
    (tmp_path / "ddm_results.json").write_text(json.dumps(dict(
        runs=[dict(label="1.5DL+1.5LL", kind="gravity", status="LIMIT_POINT", lambda_end=1.4)],
        gravity_gate=dict(ok=True), b12_check=dict(ok=True))))
    return str(tmp_path)


def test_no_selection_file_means_all_three_are_judged(tmp_path):
    from nlrha import india_authority as IA
    job = _ddm_only_job(tmp_path)
    assert IA.selected_analyses(job) == ("pushover", "nlrha", "ddm")
    r = IA.artefact_gate(job)["reasons"]
    assert "pushover/pushover_package.json missing" in r and "nlrha/nlrha_package.json missing" in r


def test_a_ddm_only_choice_is_judged_on_the_ddm_alone(tmp_path):
    from nlrha import india_authority as IA
    job = _ddm_only_job(tmp_path)
    assert IA.write_selected_analyses(job, ["ddm"]) == ("ddm",)
    g = IA.artefact_gate(job)
    assert g["checks"]["analyses"] == ["ddm"]
    assert not any("pushover" in x or "nlrha" in x.lower() or "nl_plan" in x for x in g["reasons"])
    ok, reasons = IA.complete_allowed(job, job_dir=job, evidence={"from_artifact": True})
    assert not any("fibre not used" in x for x in reasons)


def test_a_chosen_analysis_that_is_missing_still_blocks(tmp_path):
    from nlrha import india_authority as IA
    job = _ddm_only_job(tmp_path)
    IA.write_selected_analyses(job, ["pushover", "ddm"])
    r = IA.artefact_gate(job)["reasons"]
    assert "pushover/pushover_package.json missing" in r and "nlrha/nlrha_package.json missing" not in r


def test_gate_text_names_the_chosen_analyses():
    from snl import gate_reason as GR
    assert GR._scope({"checks": {"analyses": ["ddm"]}}) == "The analyses chosen for this building (the DDM) are"
    assert GR._scope({"checks": {"analyses": ["pushover", "nlrha", "ddm"]}}) == "All four analyses are"
    assert GR._scope({}) == "All four analyses are"


def test_corpus_queries_pin_the_edition_stem(monkeypatch):
    sent = []
    monkeypatch.setenv("RAG_API_URL", "http://127.0.0.1:1/query")
    monkeypatch.setattr(rag, "status", lambda *a, **k: {})
    monkeypatch.setattr(rag, "_post", lambda payload, timeout: (sent.append(dict(payload)) or
                                                               {"results": [{"text": "x", "source": payload.get("stem")}]}, None))
    for ed, stem in (("2007", "IS_800_2007"), ("2026", "IS_800_2026")):
        ED.set_edition(ed)
        sent.clear()
        rag.search("joint rotation", "IS800", top_k=1)
        assert sent and sent[0]["stem"] == stem and sent[0]["collection"] == rag.IS800_BY_EDITION[ed][0]
    sent.clear()
    rag.search("Sa/g", "IS1893", top_k=1)
    assert sent and "stem" not in sent[0]
