"""NL sweep 1 (2026-12, IS 800:2026 golds Ex1-Ex10): engine fixes found by running every building through pushover, NLRHA
and the DDM."""
import json
import os

import pytest

from nlrha import india_authority as IA
from snl import is800 as ED


@pytest.fixture(autouse=True)
def _reset_edition():
    """Loading a 2026 job sets the process-wide IS 800 edition: put the default back for the tests that follow."""
    ED.set_edition(ED.DEFAULT)
    yield
    ED.set_edition(ED.DEFAULT)


def _snap(tmp_path, **kw):
    (tmp_path / "design").mkdir(parents=True, exist_ok=True)
    (tmp_path / "design" / "cfg_snapshot.json").write_text(json.dumps(kw))
    return str(tmp_path)


def test_a_declared_flexible_diaphragm_is_disclosed_as_modelled_rigid(tmp_path):
    job = _snap(tmp_path, diaphragm="flexible", diaphragm_type="metal_deck",
                diaphragm_7_6_4={"declared": "flexible", "roof": True})
    d = IA.diaphragm_disclosure(job)
    assert d["id"] == "diaphragm_flexible_modelled_rigid" and d["disclosed"]
    assert "7.6.4" in d["note"] and "RIGID" in d["note"] and "metal deck)" in d["note"]
    assert any(r["id"] == "diaphragm_flexible_modelled_rigid" for r in IA.method_disclosures(job))


def test_a_rigid_or_missing_declaration_says_nothing(tmp_path):
    assert IA.diaphragm_disclosure(_snap(tmp_path, diaphragm="rigid", diaphragm_type="braced_roof")) is None
    assert IA.diaphragm_disclosure(str(tmp_path / "nowhere")) is None


# ======================================================== NL-39 per-element member_overrides Ly on rolled columns (Ex10)
class _M:
    def __init__(self, tag, n1, n2, kind="col", role="gravity_col", transf=1, section="NPB400X180X66.31"):
        self.tag, self.n1, self.n2, self.kind, self.role, self.transf = tag, n1, n2, kind, role, transf
        self.section = section


class _NM:
    def __init__(self, members, nodes):
        self.members, self.nodes, self.fixes, self.springs, self.calc_package = members, nodes, {1: 1, 3: 1}, [], {}


def _wall_nm():
    nodes = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, 9500.0), 3: (6000.0, 0.0, 0.0), 4: (6000.0, 0.0, 9500.0)}
    return _NM([_M(3, 1, 2), _M(5, 3, 4)], nodes)


def test_a_column_override_ly_gets_girt_stations_with_torsion_where_the_ltb_length_matches():
    """IN_Ex10 2026-12: the wall gravity columns (K_factors Ky = 1 for the role) were designed on the girts through
    member_overrides e<tag> Ly_mm = 2375 (HR KL/r 68.8); the GMNIA left them free over 9.5 m and every combination
    stopped at ~1.0 (DL + LL) on their minor-axis buckling. e3 carries LLT = Ly too (both flanges): lateral +
    torsional; e5 only Ly: lateral only; an element without an override stays free."""
    from steltic_ddm import peb_restraints as PR
    S = 2375.0
    cfg = dict(jurisdiction="india", K_factors={"gravity_col": {"Kz": 1.0, "Ky": 1.0}},
               member_overrides={"e3": {"Ly_mm": S, "LLT_sag_mm": S, "LLT_hog_mm": S}, "e5": {"Ly_mm": S}})
    src = PR.rolled_source(_wall_nm(), cfg)
    c3, c5 = src["chains"]["C3"], src["chains"]["C5"]
    assert c3["restraints"]["fly_braces_mm"] == [2375.0, 4750.0, 7125.0] and c3["torsional"]
    assert c5["restraints"]["lateral_mm"] == [2375.0, 4750.0, 7125.0] and not c5["torsional"]
    assert "member_overrides e3 Ly_mm" in c3["KyL_source"] and c3["Ky"] == 0.25
    assert src["basis"]["column_elements_member_overrides"] == 2 and src["basis"]["column_elements_torsional"] == 1
    p = PR.plan(_wall_nm(), cfg)
    assert p["counts"]["column_lateral"] == 6 and p["counts"]["column_torsion"] == 3
    assert "member_overrides Ly" in PR.summary(p)
    cfg["member_overrides"] = {}
    assert PR.rolled_source(_wall_nm(), cfg) is None


def test_the_shorter_of_ky_l_and_the_override_governs():
    from steltic_ddm import peb_restraints as PR
    cfg = dict(jurisdiction="india", K_factors={"gravity_col": {"Ky": 0.5}}, member_overrides={"e3": {"Ly_mm": 2000.0}})
    ch = PR.rolled_source(_wall_nm(), cfg)["chains"]
    assert ch["C3"]["KyL_mm"] == 2000.0 and ch["C5"]["KyL_mm"] == 4750.0
    assert ch["C5"]["KyL_source"].startswith("K_factors")


def test_overrides_resolve_like_the_hr_engine_role_section_and_tag():
    """NL-39b (IN_Ex9 2026): girt / fly-brace lengths declared per role and section; e<tag> wins field by field."""
    from steltic_ddm import peb_restraints as PR
    cfg = dict(member_overrides={"NPB400X180X66.31": {"Ly_mm": 9000.0}, "column:NPB400X180X66.31": {"LLT_sag_mm": 1.0},
                                 "gravity_col:NPB400X180X66.31": {"Ly_mm": 3000.0, "LLT_sag_mm": 3000.0, "LLT_hog_mm": 3000.0},
                                 "e3": {"LLT_hog_mm": 2500.0}, "lateral_col:NPB400X180X66.31": {"Ly_mm": 1.0}})
    f, keys = PR.member_override(cfg, _M(3, 1, 2))
    assert f == {"Ly_mm": 3000.0, "LLT_sag_mm": 3000.0, "LLT_hog_mm": 2500.0}
    assert keys == ["NPB400X180X66.31", "column:NPB400X180X66.31", "gravity_col:NPB400X180X66.31", "e3"]
    cfg.update(jurisdiction="india", K_factors={"gravity_col": {"Ky": 1.0}})
    ch = PR.rolled_source(_wall_nm(), cfg)["chains"]
    assert ch["C3"]["KyL_mm"] == 3000.0 and ch["C3"]["torsional"] and ch["C5"]["KyL_mm"] == 3000.0
    assert "gravity_col:NPB400X180X66.31" in ch["C3"]["KyL_source"]


def test_rafter_fly_braces_from_a_role_section_override_when_the_cfg_has_no_roof_llt():
    """IN_Ex9 2026: cfg LLT_hog_mm is None and the roof's bottom-flange length is 'roof:<SECTION>' LLT_hog_mm 3000 --
    the rafters got no fly braces (warping length ~49 m). 24 m span, 6 m rise: fly braces every 3 m along the slope."""
    from steltic_ddm import peb_restraints as PR
    nodes = {1: (0.0, 0.0, 0.0), 2: (0.0, 0.0, 8000.0), 3: (12000.0, 0.0, 11000.0), 4: (24000.0, 0.0, 8000.0),
             5: (24000.0, 0.0, 0.0)}
    nm = _NM([_M(1, 1, 2, role="lateral_col"), _M(2, 2, 3, kind="beam", role="roof", section="NPB600X220X122.45"),
              _M(3, 3, 4, kind="beam", role="roof", section="NPB600X220X122.45"), _M(4, 5, 4, role="lateral_col")], nodes)
    nm.fixes = {1: 1, 5: 1}
    cfg = dict(jurisdiction="india", K_factors={"lateral_col": {"Ky": 1.0}},
               roof_planes=[dict(axis="X", eave_coords_mm=[0.0, 24000.0], ridge_coord_mm=12000.0, eave_z_mm=8000.0,
                                 ridge_z_mm=11000.0)],
               member_overrides={"roof:NPB600X220X122.45": {"LLT_sag_mm": 1500.0, "LLT_hog_mm": 3000.0, "Ly_mm": 3000.0}})
    src = PR.rolled_source(nm, cfg)
    assert src["basis"]["spacings_mm"]["fly"] == 3000.0 and "roof:NPB600X220X122.45" in src["basis"]["sources"]["fly"]
    assert len(src["rafter_abs"][0]["fly"]) == 8                       # 12.37 m slope: 4 per side


# ================================================ NL-40 side-by-side diaphragm levels: drift chords and the control level
def _leanto_pkg():
    """IN_Ex9-like: a hall column through the lean-to node at 5 m to the hall eave at 8 m, a hall column base -> 8 m,
    a lean-to column base -> 5 m; level 1 = lean-to roof (5 m), level 2 = hall roof (8 m)."""
    from types import SimpleNamespace as NS
    nodes = {1: (12000.0, 0.0, 0.0), 2: (12000.0, 0.0, 5000.0), 3: (12000.0, 0.0, 8000.0), 4: (36000.0, 0.0, 0.0),
             5: (36000.0, 0.0, 8000.0), 6: (0.0, 0.0, 0.0), 7: (0.0, 0.0, 5000.0), 100: (6000.0, 0.0, 5000.0),
             200: (24000.0, 0.0, 8000.0)}
    els = [dict(tag=1, n1=1, n2=2), dict(tag=2, n1=2, n2=3), dict(tag=3, n1=4, n2=5), dict(tag=4, n1=6, n2=7),
           dict(tag=5, n1=7, n2=2)]                                       # 5: the lean-to beam (horizontal)
    model = NS(nodes=nodes, elements=els, diaphragms=[(3, 200, [3, 5]), (3, 100, [2, 7])],
               fixes={1: [1] * 6, 4: [1] * 6, 6: [1] * 6})
    return NS(model=model, schedule={1: {"member": "col"}, 2: {"member": "col"}, 3: {"member": "col"},
                                     4: {"member": "col"}, 5: {"member": "beam"}})


def test_drift_chords_measure_each_level_against_what_it_stands_on():
    from pushover import nonlinear_model as NM
    ch = NM.drift_chords(_leanto_pkg())
    assert ch == [(0, 2, 1, 5000.0), (0, 7, 6, 5000.0), (1, 3, 2, 3000.0), (1, 5, 4, 8000.0)]


def test_chord_drifts_from_node_displacements(monkeypatch):
    """Lean-to at 3 m, hall roof at 12 mm (Ex9 Y at the old stall): level 1 drift 60 %, the hall roof 2.99 / 3 m over
    the hall column above the lean-to node -- not the stacked (12 - 3000) / 3000 = -99.6 % hidden by a signed max."""
    from types import SimpleNamespace as NS
    from pushover import nonlinear_model as NM
    u = {2: 3000.0, 7: 3000.0, 100: 3000.0, 3: 12.0, 5: 12.0, 200: 12.0}
    monkeypatch.setattr(NM, "ops", NS(nodeDisp=lambda n, d: u.get(n, 0.0) if d == 2 else 0.0))
    ch = NM.drift_chords(_leanto_pkg())
    assert NM.chord_drifts(ch, 2, 2) == [0.6, abs(12.0 - 3000.0) / 3000.0]
    assert NM.chord_drifts(ch, 2, 2, signed=True)[1] < 0


def test_a_level_no_column_reaches_keeps_the_stacked_chord():
    from pushover import nonlinear_model as NM
    pkg = _leanto_pkg()
    pkg.model.elements = []
    assert NM.drift_chords(pkg) == [(0, 100, None, 5000.0), (1, 200, 100, 3000.0)]


def test_residual_drift_takes_per_level_chord_arrays():
    import numpy as np
    from nlrha import run as RN
    r = RN.residual_drift([np.array([1.0, -4.0, 2.0, 0.0]), np.array([0.5, 0.5])], 2, [9.0, 9.0], True)
    assert list(r) == [2.0, 0.25]


def test_the_report_explains_a_control_level_below_the_top():
    from pushover.report_india import control_note
    assert control_note(dict(control=dict(is_top=True))) == ""
    t = control_note(dict(control=dict(level=1, z=5000.0 / 25.4, is_top=False, phi={1: 1.0, 2: 0.1}),
                          pattern=dict(mode=2)))
    assert "level 1 (z = 5000 mm)" in t and "0.10" in t and "column chord" in t


# ============================================ NL-41 released columns: rigid pin springs in N-mm, minor-axis releases
def test_pin_springs_scale_with_the_member_in_n_mm(monkeypatch):
    """K_ROT 1e10 is rigid in kip-in, not in N-mm: an IN_Ex6 WPB320 column's 4 E I / L is 4.1e10 N-mm/rad."""
    from types import SimpleNamespace as NS
    from steltic_ddm import model_gmnia as MG
    made = []
    monkeypatch.setattr(MG, "ops", NS(uniaxialMaterial=lambda *a: made.append(a)))
    bld = NS(E=200000.0, next_mat=500)
    g = NS(_fibre_units="N-mm", builder=bld)
    m = NS(section="WPB320X300X97.64")
    mt, mr = MG.GMNIAModel._pin_mats(g, m, 4500.0)
    assert (mt, mr) == (500, 501) and made[1][2] >= 1e3 * 4 * 200000.0 * 2.0e8 / 4500.0
    assert MG.GMNIAModel._pin_mats(NS(_fibre_units="kip-in", builder=bld), m, 177.0) == (1, 2)


EX6 = os.environ.get("STELTIC_SWEEP_EX6", "C:/Users/mikea/india/india_ws/runs_2026/nl_s1/"
                                          "IN_Ex6_OMRF_warehouse_mezzanine_Hyderabad")
ENGINE = os.environ.get("STELTIC_ENGINE_DIR")


def test_ex6_gmnia_periods_match_the_hr_model_with_weak_axis_base_pins():
    """IN_Ex6 2026: fixed bases pinned about the column weak axis (-releasey on 20 columns). GMNIA T1 1.30 s
    against HR 0.963 s before NL-41 (transfer gate failed), now within 1 %."""
    import contextlib, io, math
    if not (ENGINE and os.path.isdir(EX6)):
        pytest.skip("IN_Ex6 sweep copy or STELTIC_ENGINE_DIR not available")
    from steltic_ddm import ingest
    from steltic_ddm.model_gmnia import GMNIAModel
    import openseespy.opensees as ops
    with contextlib.redirect_stdout(io.StringIO()):
        nm = ingest.load_package(EX6, ENGINE)
        g = GMNIAModel(nm, nm.cfg, nsub=(2, 2, 2), elastic=True, residual="none", out_of_plumb=(None, 0.0), bow=0.0,
                       brace_bow=0.0)
        g.build(with_mass=True)
        ops.constraints("Transformation"); ops.numberer("RCM"); ops.system("UmfPack")
        w2 = ops.eigen("-genBandArpack", 1)
    assert 2 * math.pi / math.sqrt(w2[0]) == pytest.approx(0.9629, rel=0.01)


# ------------------------------------------------------------------------------------------- NL-42 design state
def test_sizer_overrides_replace_cfg_constants_and_a_missing_name_fails():
    import ast as _ast
    from steltic_ddm import ingest
    src = "RIDGE = 'CHS114.3X3.6'\nA, B = 1, 2\ncfg = dict(r=RIDGE, a=A, b=B)\n"
    ns = {}
    exec(compile(ingest._override_source(src, {"RIDGE": "CHS139.7X4.5", "B": 5}), "cfg.py", "exec"), ns)
    assert ns["cfg"] == {"r": "CHS139.7X4.5", "a": 1, "b": 5}
    with pytest.raises(ValueError, match="NOPE"):
        ingest._override_source(src, {"NOPE": 1})
    assert isinstance(ingest._override_source(src, {}), _ast.Module)


def test_snapshot_values_keep_the_cfg_python_shapes():
    from steltic_ddm import ingest
    assert ingest._like({1: 3.0, 2: 4.0}, {"1": 5.0, "3": 6.0}) == {1: 5.0, 3: 6.0}
    assert ingest._like({0: {(1, 2)}}, {"0": [[3, 4]]}) == {0: {(3, 4)}}
    assert ingest._like((1, 2), [3, 4]) == (3, 4)
    assert ingest._like({"a": [1]}, {"a": [2, 3], "b": "x"}) == {"a": [2, 3], "b": "x"}


def test_design_state_applies_cfg_patch_then_the_snapshot(tmp_path):
    from steltic_ddm import ingest
    (tmp_path / "design").mkdir()
    (tmp_path / "design" / "cfg_snapshot.json").write_text(json.dumps(
        {"system": "NDF", "seis": {"R": 1.5}, "present": {"0": [[0, 0]]}, "_sw_by_level": {"1": 9.0},
         "custom_build": "x", "snap_only": 1, "same": [1, 2]}))
    build = lambda cfg, transf="PDelta": None
    cfg = dict(system="OMRF", seis={"R": 3.0}, present={0: {(0, 0), (1, 0)}}, _sw_by_level={1: 8.0},
               custom_build=build, same=(1, 2))
    rec = ingest.apply_design_state(cfg, str(tmp_path), {"overrides": {"RIDGE": "X"},
                                                          "cfg_patch": {"is800_edition": "2026", "load_plan/s/system": "NDF"}})
    assert cfg["is800_edition"] == "2026" and cfg["load_plan"] == {"s": {"system": "NDF"}}
    assert cfg["system"] == "NDF" and cfg["seis"] == {"R": 1.5}
    assert cfg["present"] == {0: {(0, 0), (1, 0)}} and cfg["_sw_by_level"] == {1: 8.0}   # runtime records kept
    assert cfg["custom_build"] is build and "snap_only" not in cfg and cfg["same"] == (1, 2)
    assert rec["snapshot"] == ["system", "seis"] and "variant.json overrides (1 constants)" in rec["basis"]
    assert cfg["_nl_design_state"] is rec


def test_a_job_without_a_sizer_record_is_unchanged(tmp_path):
    from steltic_ddm import ingest
    cfg = dict(system="OMRF")
    rec = ingest.apply_design_state(cfg, str(tmp_path))
    assert cfg["system"] == "OMRF" and rec["variant"] is False and "basis" not in rec


EX1 = os.environ.get("STELTIC_SWEEP_EX1", "C:/Users/mikea/india/india_ws/runs_2026/nl_s1/"
                                          "IN_Ex1_PEB_factory_shed_tapered_Bengaluru")


def test_ex1_cfg_is_the_sized_design_not_the_gold():
    """IN_Ex1 2026: cfg.py is the pre-sizing gold (ridge CHS114.3X3.6, OMRF+OCBF R 4/3); the design ran it with the
    sizer's variant.json overrides (ridge CHS139.7X4.5, NDF R 1.5). The HR gravity record carried the gold ridge
    self-weight and the DDM gravity gate failed on the ridge struts (M ratio 0.655)."""
    import contextlib, io
    if not (ENGINE and os.path.isdir(EX1)):
        pytest.skip("IN_Ex1 sweep copy or STELTIC_ENGINE_DIR not available")
    from steltic_ddm import ingest
    with contextlib.redirect_stdout(io.StringIO()):
        cfg = ingest.load_cfg(EX1, ENGINE)
    assert cfg["roof_planes"][0]["ridge_sec"] == "CHS139.7X4.5"
    assert cfg["system"] == "NDF" and cfg["seis"]["R"] == 1.5 and cfg["is800_edition"] == "2026"
    assert "TI375-1025X260X14X6" in cfg["custom_sections"]


# ------------------------------------------------------------------------------------------- NL-43 HR transformations
def _tf_nm(transf, brace_tags=()):
    from types import SimpleNamespace as NS
    members = [NS(kind="col", transf=1, tag=1), NS(kind="beam", transf=3, tag=2)]
    members += [NS(kind="brace", transf=t, tag=10 + i) for i, t in enumerate(brace_tags)]
    return NS(transf=transf, members=members, diaphragms={}, nodes={})


def test_hr_mode_copies_the_hr_transformations_linear_beams_pdelta_columns():
    from steltic_ddm.model_gmnia import GMNIAModel
    g = GMNIAModel.__new__(GMNIAModel)
    g.transf_type = "HR"
    g.nm = _tf_nm({1: ("PDelta", (1, 0, 0)), 2: ("PDelta", (0, 1, 0)), 3: ("Linear", (0, 0, 1))})
    assert g.transf_types() == {1: "PDelta", 2: "PDelta", 3: "Linear", 4: "PDelta", 5: "PDelta", 6: "Linear"}
    g.nm = _tf_nm({"1": ("PDelta",), 3: ("Linear",), 7: ("Corotational",)}, brace_tags=(7, 7))
    assert g.transf_types()[4] == "Corotational" and g.transf_types()[2] == "PDelta"
    g.nm = _tf_nm({})                                   # no replay transforms: the HR convention
    assert g.transf_types() == {1: "PDelta", 2: "PDelta", 3: "Linear", 4: "PDelta", 5: "PDelta", 6: "Linear"}


def test_other_modes_keep_one_transformation_and_the_deck_beam_rule(monkeypatch):
    from steltic_ddm.model_gmnia import GMNIAModel
    g = GMNIAModel.__new__(GMNIAModel)
    g.transf_type = "Corotational"
    g.nm = _tf_nm({3: ("Linear",)})
    monkeypatch.setattr(GMNIAModel, "deck_beam_transf", lambda self: "PDelta")
    assert g.transf_types() == {1: "Corotational", 2: "Corotational", 3: "Corotational", 4: "Corotational",
                                5: "Corotational", 6: "PDelta"}


def test_the_gravity_comparisons_use_the_hr_transformations():
    import inspect
    from steltic_ddm import imposed_reduction, india_checks
    assert 'transf_type="HR"' in inspect.getsource(india_checks.gravity_gate)
    assert 'transf_type="PDelta"' not in inspect.getsource(india_checks.gravity_gate)
    assert 'transf_type="HR"' in inspect.getsource(imposed_reduction.build_plan)


# ------------------------------------------------------------------------------------------- NL-44 recovered tails
def test_a_solver_stop_whose_tail_was_recovered_is_not_a_lower_bound():
    from pushover.vmax_policy import full_lower_bound
    from pushover import report_india
    from snl import compare
    rec = dict(stop_reason="solver non-convergence at roof u=6.38 in (after 9 step halvings); descending branch "
                           "recovered by fine_step to u=15.92 in (V = 78% of Vmax)", tail=dict(status="captured"))
    open_ = dict(stop_reason="solver non-convergence at roof u=24.5 in (after 9 step halvings)",
                 capacity=dict(tail_status="lower_bound"))
    bare = dict(stop_reason="solver non-convergence at roof u=1.0 in")
    for f in (full_lower_bound, report_india._lower_bound, compare.vmax_lower_bound):
        assert f(rec) is False and f(open_) is True and f(bare) is True
        assert f(dict(stop_reason="reached max roof drift 10.0% of H", tail=dict(status="max_drift"))) is False
    assert report_india.stop_reason_mm(rec["stop_reason"]).endswith("to u = 404 mm (V = 78% of Vmax)")


# ------------------------------------------------------------------------------------------- NL-45 lambda ceiling
def test_a_plausible_step_across_lambda_10_is_a_ceiling_not_a_runaway():
    from steltic_ddm.solver import runaway_check, lambda_runaway, limit_status, LAMBDA_CEILING_TERM
    assert runaway_check(10.0041, 9.9955, drift=0.0131, strain=40.0) is None        # IN_Ex8 0.9DL+1.5EQ_X step 917
    assert lambda_runaway(10.0041, 9.9955) is False
    assert lambda_runaway(10.2, 10.1) is True                                         # already beyond the ceiling
    assert lambda_runaway(5576.2, 0.71) is True and lambda_runaway(float("inf"), 1.0) is True
    rising = [(0.05 * i, 0.5 * i) for i in range(1, 201)]
    assert limit_status(rising, 199, 10.0, termination=LAMBDA_CEILING_TERM)[0] == "NO_LIMIT_POINT"


def test_a_stored_ceiling_run_is_not_reclassified_as_a_runaway():
    from steltic_ddm import cli, solver
    hist = [[0.05 * i, 0.52 * i] for i in range(1, 200)] + [[9.9955, 104.97], [10.0041, 105.08]]
    assert cli._stored_runaway_index(hist) is None
    r = dict(hist=hist, status="NO_LIMIT_POINT", lambda_u=None, lambda_end=10.0041,
             termination=solver.LAMBDA_CEILING_TERM, snapshot={}, state={})
    assert cli.reclassify_stored_run(r) is None and r["status"] == "NO_LIMIT_POINT"
    old = dict(r, termination="max_steps")                 # a stored run past 10 without the ceiling record: runaway
    assert cli.reclassify_stored_run(old) is not None
    assert cli._stored_runaway_index([[0.7, 1.0], [5576.2, 9.0]]) == 1


def test_the_ceiling_termination_has_public_words():
    from snl import public_text
    assert "ceiling" in public_text.TERM_WORDS["lambda_ceiling"]


# ------------------------------------------------------------------------------------------- NL-46 interior moments
def test_interior_peaks_reproduce_the_beam_formulas():
    from steltic_ddm.india_checks import interior_peaks
    L, w = 6000.0, 2.0
    z = [0.0] * 12
    ss_z = list(z); ss_z[2] = ss_z[8] = w * L / 2                       # simply supported, load along local z
    assert interior_peaks(ss_z, L)[0] == pytest.approx(w * L * L / 8)
    ff_z = list(z); ff_z[2] = ff_z[8] = w * L / 2; ff_z[4], ff_z[10] = -w * L * L / 12, w * L * L / 12
    assert interior_peaks(ff_z, L)[0] == pytest.approx(w * L * L / 24)
    pr_y = list(z); pr_y[1], pr_y[7], pr_y[5] = 5 * w * L / 8, 3 * w * L / 8, w * L * L / 8   # propped, local y
    assert interior_peaks(pr_y, L)[1] == pytest.approx(9 * w * L * L / 128)
    col = list(z); col[1], col[7], col[5], col[11] = 1000.0, -1000.0, 2e6, 4e6                # no span load
    assert interior_peaks(col, L) == (0.0, 0.0)
    assert interior_peaks(ss_z, 0.0) == (0.0, 0.0)


def test_the_batch_refreshes_ddm_results_of_this_sweep():
    import re
    src = open(os.path.join(os.path.dirname(__file__), "..", "scripts", "run_gold_batch.sh"), encoding="utf-8").read()
    assert re.search(r'^DDM_CODE="NL-46"', src, re.M)
