"""NL sweep 1 (2026-12, IS 800:2026 golds Ex1-Ex10): engine fixes found by running every building through pushover, NLRHA
and the DDM."""
import json

from nlrha import india_authority as IA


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
