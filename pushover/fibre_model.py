"""fibre_model.py -- distributed-plasticity forceBeamColumn + fibre sections for NSP/NLRHA.

Ported from the MC4 fibre mesh-probe fork (proven L1 recipe: nseg=4, nip=5, nf_flange=8,4 / nf_web=16,2).
Braces remain nonlinear corotTruss. Panel zones are rigid on this path (scissors dropped — disclosed).
RBS remesh is N/A (distributed fibre along the full W-shape).

Env knobs (also accepted as kwargs from build_nonlinear):
  SNL_MEMBER_NSEG, SNL_FIBRE_NIP, SNL_FIBRE_NF_FLANGE, SNL_FIBRE_NF_WEB, SNL_FIBRE_RESIDUAL
"""
from __future__ import annotations
import math
import openseespy.opensees as ops
from . import hinge_models as HM
from .nonlinear_model import (
    E_KSI_AL, MAT_BASE, RIGID_T, RIGID_R,
    member_kind, strong_I_slot, strong_rot_dof, _dir_vec, brace_india,
)

SEG_NODE_BASE = 70_000_000
SEG_ELE_BASE = 80_000_000
FIB_SEC_BASE = 90_000_000
FIB_PIN_NODE = 92_000_000
FIB_PIN_ELE = 93_000_000
AXIAL_KINDS = ("brace", "truss")   # third wave (IN_Ex21): truss members (diagonals, verticals, knee braces) as braces
LINK_NODE_BASE = 95_000_000     # EBF link mid nodes: + tag*10 + 1 (end of the first half) | + 2 (start of the second)
LINK_ZL_BASE = 96_000_000       # EBF link shear springs: + tag


def link_axes(p1, p2, vecxz):
    """(local x, local y) of a link with geomTransf vector `vecxz` (OpenSees: y = vecxz x x, z = x x y). For the HR
    links (horizontal, vecxz = global Z) local z is vertical whether the link runs along X or along Y."""
    d = [p2[i] - p1[i] for i in range(3)]
    L = math.sqrt(sum(v * v for v in d))
    x = [v / L for v in d]
    v = vecxz
    y = [v[1] * x[2] - v[2] * x[1], v[2] * x[0] - v[0] * x[2], v[0] * x[1] - v[1] * x[0]]
    n = math.sqrt(sum(c * c for c in y))
    if n < 1e-9:
        raise ValueError("link transformation vector %s is parallel to the link axis %s" % (vecxz, x))
    return x, [c / n for c in y]


LINK_K = {}          # spring tag -> its elastic stiffness K (model units), for the inelastic rotation (review L2)


def link_spring(ops_, bld, tag, n1, n2, p1, p2, vecxz, sec, fy_MPa, RIGID_MAT_T=1, RIGID_MAT_R=2, tiny_mass=None,
                node_base=LINK_NODE_BASE, ele_base=LINK_ZL_BASE, fy_web_MPa=None, web_note=None):
    """Mid-length shear spring of an EBF link (third wave, P1; pushover, NLRHA and DDM): two coincident nodes at the
    middle of n1-n2 (`na` ends the first half, `nb` starts the second) joined by a zeroLength oriented on the link
    (local x along it, local y = the beam's local y), rigid on every DOF except local z, which carries
    FiberSectionBuilder.link_shear_spring (V_pL, K = G A_wL / e). The caller builds the two flexural halves
    n1-na and nb-n2. Returns (spring element tag, record incl. na, nb, e)."""
    L = math.dist(p1, p2)
    pm = [(p1[i] + p2[i]) / 2.0 for i in range(3)]
    na, nb = node_base + tag * 10 + 1, node_base + tag * 10 + 2
    ops_.node(na, *pm); ops_.node(nb, *pm)
    if tiny_mass:
        ops_.mass(na, *([tiny_mass] * 6)); ops_.mass(nb, *([tiny_mass] * 6))
    mt, rec = bld.link_shear_spring(sec, fy_MPa, L, fy_web_MPa=fy_web_MPa, web_note=web_note)
    x, y = link_axes(p1, p2, vecxz)
    zl = ele_base + tag
    ops_.element("zeroLength", zl, na, nb, "-mat", RIGID_MAT_T, RIGID_MAT_T, mt, RIGID_MAT_R, RIGID_MAT_R, RIGID_MAT_R,
                 "-dir", 1, 2, 3, 4, 5, 6, "-orient", *x, *y)
    rec.update(spring=zl, na=na, nb=nb, axis=x, yp=y)
    LINK_K[zl] = rec["K"]
    return zl, rec


def link_rotation(spring_tag, e, inelastic=True):
    """Link rotation (rad) now in OpenSees. IS 18168:2023 12.3.3.1 defines the link rotation angle as the INELASTIC
    angle between the link and the beam outside it (review L2): the shear spring's deformation across the link less its
    elastic part V / K, over e. `inelastic=False` gives the total shear rotation (deformation / e). The flexural
    rotation at the ends of the halves is not in it: for a short link (e < 1.6 M_pL / V_pL, IS 18168 11.3, checked when
    the spring is built) the ends stay below M_pL."""
    try:
        d = ops.eleResponse(int(spring_tag), "deformation")
    except Exception:
        return 0.0
    if not (d and len(d) >= 3 and e):
        return 0.0
    if not inelastic or int(spring_tag) not in LINK_K:
        return d[2] / e
    try:
        V = ops.eleResponse(int(spring_tag), "basicForce")[2]
    except Exception:
        return d[2] / e
    return (d[2] - V / LINK_K[int(spring_tag)]) / e


def build_fibre(pkg, prm, PG, verbose=True, nseg=4, nip=5, nf_flange=(8, 4), nf_web=(16, 2), residual="none"):
    """Distributed-plasticity NLRHA probe: forceBeamColumn + fibre W/HSS sections; no IMK end springs.

    Braces remain nonlinear corotTruss (same as IMK path). Released major-axis beam/col ends use
    rigid zeroLength pins (GMNIA-style). Plasticity is along the member via fibres + Lobatto IP.
    """
    from steltic_ddm.sections_fiber import FiberSectionBuilder
    m = pkg.model
    LINK_K.clear()                                     # re-check L2: the springs of THIS model (tags are reused)
    ops.wipe(); ops.model("basic", "-ndm", m.ndm, "-ndf", m.ndf)
    for t, xyz in m.nodes.items():
        ops.node(t, *xyz)
    for t, fl in m.fixes.items():
        ops.fix(t, *fl)
    tiny = 1e-8 * min(v[0] for v in m.masses.values())
    for t in m.nodes:
        ops.mass(t, *([tiny] * 6))
    for t, mv in m.masses.items():
        ops.mass(t, *[mv[i] + tiny for i in range(6)])
    for t, (ty, vx, vy, vz) in m.transfs.items():
        ops.geomTransf(ty, t, vx, vy, vz)
    for t, a in m.materials.items():
        if t not in (1, 2):
            ops.uniaxialMaterial(*a)
    ops.uniaxialMaterial("Elastic", 1, RIGID_T)
    ops.uniaxialMaterial("Elastic", 2, RIGID_R)
    mt = (prm.get("material") or {})
    # Stage C: analysis units from package calc / prm → SI fibre E/Fy/areas when N-mm
    cfg_u = {}
    if isinstance(getattr(pkg, "calc", None), dict):
        cfg_u.update(pkg.calc)
    if isinstance(prm, dict):
        cfg_u.update({k: prm[k] for k in ("units", "_nl_analysis_units", "analysis_units",
                                          "analysis_si", "native_nmm", "force_kip_in") if k in prm})
    try:
        from snl import india_units as U
        anal = U.analysis_unit_system(cfg_u) if cfg_u else U.ANALYSIS_UNITS
        if anal == "N-mm" or U.wants_native_nmm_analysis(cfg_u):
            units = "N-mm"
            Fy = float(mt.get("Fy_MPa", mt.get("Fy", U.steel_Fy_default(cfg_u))))
            Fy *= float(mt.get("Ry_expected", 1.0))
            E = float(mt.get("E_MPa", U.steel_E({"_nl_analysis_units": "N-mm"})))
        else:
            units = "kip-in"
            Fy = float(mt.get("Fy_ksi", 50.0)) * float(mt.get("Ry_expected", 1.0))
            E = None
    except Exception:
        units = "kip-in"
        Fy = float(mt.get("Fy_ksi", 50.0)) * float(mt.get("Ry_expected", 1.0))
        E = None
    india = getattr(pkg.basis, "jurisdiction", None) == "india"
    if india:
        units = "kip-in"      # Stage B is forced for India (WP4.7); fy comes per section from IS 2062 (WP4.5)
        E = None
    builder = FiberSectionBuilder(ops, Fy=Fy, E=E, hardening=0.01, residual=residual,
                                  elastic=False, mat_tag0=1000, units=units)
    builders = {}           # India: one builder per distinct fye (distinct material tags)

    def _builder_for(sec, kind, tag=None):
        if not india:
            return builder
        from . import india_model as IMD
        from snl.india_units import MPA_TO_KSI
        f = IMD.fy_section(pkg, sec, kind, tag=tag)
        fk = round(f["fye_MPa"] * MPA_TO_KSI, 6)
        if fk not in builders:
            builders[fk] = FiberSectionBuilder(ops, Fy=fk, E=None, hardening=0.01, residual=residual, elastic=False,
                                               mat_tag0=100000 + 1000 * len(builders), units="kip-in")
        return builders[fk]
    # denser fibre grid than default GMNIA (8,2)/(12,1) — probe "finer mesh for plasticity"
    builder_nf = dict(nf_flange=nf_flange, nf_web=nf_web)
    hinges = {}
    mat = MAT_BASE
    stats = dict(col=0, beam=0, brace=0, brace_nonlinear=0, force_controlled=0, released_ends=0,
                 panel_zones=0, panel_zone_mode="rigid", plasticity="fibre", member_nseg=nseg,
                 fibre_eles=[], fibre_secs=0, fibre_units=units, fibre_nip=nip)
    sec_cache = {}  # (section, kind) -> secTag
    cover = stats.setdefault("_dof_cover", {})
    # NL-21: gravity-only members elastic (pushover.elastic_gravity); registry of the model now in OpenSees
    from . import elastic_gravity as EG
    EG.reset()
    eg_set = EG.classify(pkg, prm)
    stats["elastic_members"] = {int(t): r for t, r in eg_set.items()}
    stats["elastic_gravity_eles"] = []
    stats["gravity_elastic"] = EG.enabled(pkg, prm)

    def _cov(n, dofs):
        cover.setdefault(n, set()).update(dofs)
    nseg = max(1, int(nseg))
    pin_count = 0

    def _fibre_sec(sec, kind, etag=None):
        role = (pkg.schedule.get(etag) or {}).get("role") if etag is not None else None
        key = (str(sec).upper(), kind, role or "")
        if key in sec_cache:
            return sec_cache[key]
        tag = FIB_SEC_BASE + len(sec_cache) + 1
        axis = "y" if kind == "col" else "z"
        lab = str(sec)
        bld = _builder_for(sec, kind, etag)
        from . import india_materials as IMAT
        try:
            from . import india_sections as _ISEC
            if _ISEC.is_box(lab):
                bld.box_plates(tag, lab, axis=axis)
            elif _ISEC.is_double_angle(lab):                 # third wave: IN_Ex21 double-angle truss chords
                bld.double_angle(tag, lab, axis=axis)
            elif _ISEC.is_welded_i(lab):                      # NL-33: welded plate I / tapered-I segment
                bld.welded_i_plates(tag, lab, axis=axis, nf_flange=nf_flange, nf_web=nf_web)
            elif IMAT.is_tube(lab):
                typ = str((IMAT.section_props_mm(lab) if india else {}).get("type") or "").upper()
                if typ == "CHS" or lab.upper().startswith("CHS"):
                    bld.hss_round(tag, lab, residual=residual)
                else:
                    bld.hss_rect(tag, lab, t_design_factor=(1.0 if india else 0.93),
                                 n_per_side=max(8, nf_web[0] // 2), n_thick=2, residual=residual)
            else:
                bld.w_shape(tag, lab, axis=axis, nf_flange=nf_flange, nf_web=nf_web, residual=residual)
        except Exception as ex:
            # fallback elastic properties from element if shape missing
            raise RuntimeError("fibre section %s (%s): %s" % (lab, kind, ex))
        ops.beamIntegration("Lobatto", tag, tag, nip)
        sec_cache[key] = tag
        stats["fibre_secs"] += 1
        return tag

    def _pin(grid, dup, released_dofs):
        nonlocal pin_count
        pin_count += 1
        dirs = [d for d in range(1, 7) if d not in released_dofs]
        mats = [1 if d <= 3 else 2 for d in dirs]
        zl = FIB_PIN_ELE + pin_count
        ops.element("zeroLength", zl, grid, dup, "-mat", *mats, "-dir", *dirs)
        _cov(grid, dirs); _cov(dup, dirs)
        return zl

    link_recs = {}

    def _link(e, sec):
        """EBF link (NL-10; third wave P1): the HR model's ElasticTimoshenkoBeam becomes two force-based fibre halves
        (flexure, same transformation) joined at mid-length by one zeroLength shear spring carrying the IS 18168 11.2
        shear yielding on the beam's local z (link_spring). The halves keep the parent tag and
        SEG_ELE_BASE + tag*100 + 1, so the HR gravity replay finds them as the parent's chain."""
        raw = e["raw"]; transf = int(raw[12])
        fib = _fibre_sec(sec, "beam", e["tag"])
        bld = _builder_for(sec, "beam", e["tag"])
        fy_web = note = None
        if india:
            from . import india_model as IMD_, india_materials as IM_
            mrec = IMD_.fy_section(pkg, sec, "beam", tag=e["tag"])
            fy = mrec["fye_MPa"]
            fy_web, note = IM_.link_web_fy(sec, mrec)         # review L4: V_pL on the web's IS 2062 band
        else:
            fy = float(Fy) * 6.894757293168361
        p1, p2 = m.nodes[e["n1"]], m.nodes[e["n2"]]
        L = math.dist(p1, p2)
        tr = m.transfs.get(transf) or ("Linear", 0.0, 0.0, 1.0)
        zl, recd = link_spring(ops, bld, e["tag"], e["n1"], e["n2"], p1, p2, (tr[1], tr[2], tr[3]), sec, fy,
                               RIGID_MAT_T=1, RIGID_MAT_R=2, tiny_mass=tiny, fy_web_MPa=fy_web, web_note=note)
        h2 = SEG_ELE_BASE + e["tag"] * 100 + 1
        ops.element("forceBeamColumn", e["tag"], e["n1"], recd["na"], transf, fib, "-iter", 30, 1e-8)
        ops.element("forceBeamColumn", h2, recd["nb"], e["n2"], transf, fib, "-iter", 30, 1e-8)
        for n_ in (e["n1"], e["n2"], recd["na"], recd["nb"]):
            _cov(n_, range(1, 7))
        link_recs[e["tag"]] = dict(recd, ele=e["tag"], halves=[e["tag"], h2], n1=e["n1"], n2=e["n2"], L_in=L,
                                   z=max(p1[2], p2[2]), nip=nip)
        stats["fibre_eles"] += [e["tag"], h2]
        stats["links"] = stats.get("links", 0) + 1

    def IMD_fy(sec, tag):
        from . import india_model as IMD
        return IMD.fy_section(pkg, sec, "beam", tag=tag)["fye_MPa"]

    for e in m.elements:
        if "etype" in e:
            kind = member_kind(pkg, e); sec = pkg.schedule.get(e["tag"], {}).get("section")
            if sec and (pkg.schedule.get(e["tag"]) or {}).get("role") == "link":
                if e["etype"] != "ElasticTimoshenkoBeam" or e.get("release"):
                    # review L7: the link model (two flexural halves + the mid-length shear spring) is built from the
                    # HR model's unreleased Timoshenko link; any other element would lose its shear yielding silently
                    raise ValueError("EBF link %d is a %s%s in the HR model: the NL link model needs an unreleased "
                                     "ElasticTimoshenkoBeam (every gold link is one)" % (
                                         e["tag"], e["etype"], " with end releases" if e.get("release") else ""))
                _link(e, sec)
                continue
            if e["etype"] in ("Truss", "truss", "corotTruss") and kind in AXIAL_KINDS and sec and str(sec).upper() != "GHOST":
                p1, p2 = m.nodes[e["n1"]], m.nodes[e["n2"]]; _, L = _dir_vec(p1, p2)
                spec = HM.brace_spec(sec, L, prm, india=brace_india(pkg, sec, e["tag"]))
                mat += 1; HM.make_brace_material(mat, spec, prm)
                ops.element("corotTruss", e["tag"], e["n1"], e["n2"], spec.A, mat)
                _cov(e["n1"], (1, 2, 3)); _cov(e["n2"], (1, 2, 3))
                hinges[e["tag"]] = dict(ele=e["tag"], end=0, kind="brace", section=sec, dof=0, K0=E_KSI_AL(spec), mat=mat,
                                        node=e["n1"], z=max(p1[2], p2[2]), spec=spec)
                stats["brace_nonlinear"] += 1
            else:
                ops.element(*e["raw"])
                rawt = str(e["etype"]).lower()
                d_ = (1, 2, 3) if "truss" in rawt else (1, 2, 3, 4, 5, 6)
                _cov(e["n1"], d_); _cov(e["n2"], d_)
            stats["brace"] += 1; continue
        kind = member_kind(pkg, e)
        sec = pkg.schedule.get(e["tag"], {}).get("section")
        if (pkg.schedule.get(e["tag"]) or {}).get("role") == "link":
            # re-check L7: a link given as a parsed elasticBeamColumn (not a raw element) would become an ordinary beam
            # with no shear yielding
            raise ValueError("EBF link %d is an elasticBeamColumn%s in the HR model: the NL link model needs an "
                             "unreleased ElasticTimoshenkoBeam (every gold link is one)"
                             % (e["tag"], " with end releases" if e.get("release") else ""))
        p1, p2 = m.nodes[e["n1"]], m.nodes[e["n2"]]
        d, L = _dir_vec(p1, p2)
        if kind in AXIAL_KINDS and sec:
            spec = HM.brace_spec(sec, L, prm, india=brace_india(pkg, sec, e["tag"]))
            mat += 1; HM.make_brace_material(mat, spec, prm)
            ops.element("corotTruss", e["tag"], e["n1"], e["n2"], spec.A, mat)
            _cov(e["n1"], (1, 2, 3)); _cov(e["n2"], (1, 2, 3))
            hinges[e["tag"]] = dict(ele=e["tag"], end=0, kind="brace", section=sec, dof=0, K0=E_KSI_AL(spec), mat=mat,
                                    node=e["n1"], z=max(p1[2], p2[2]), spec=spec)
            stats["brace"] += 1; stats["brace_nonlinear"] += 1
            continue
        if e["tag"] in eg_set:
            # NL-21: two elasticBeamColumn sub-elements with the HR properties and end releases (mid node: mass only)
            mid = SEG_NODE_BASE + e["tag"] * 100 + 1
            ops.node(mid, *[(p1[k] + p2[k]) / 2.0 for k in range(3)]); ops.mass(mid, *([tiny] * 6))
            ra, rb = EG.split_releases(e["release"])
            base = [e["A"], e["E"], e["G"], e["J"], e["Iy"], e["Iz"], e["transf"]]
            sub2 = SEG_ELE_BASE + e["tag"] * 100 + 1
            ops.element("elasticBeamColumn", e["tag"], e["n1"], mid, *(base + ra))
            ops.element("elasticBeamColumn", sub2, mid, e["n2"], *(base + rb))
            for n_ in (e["n1"], mid, e["n2"]):
                _cov(n_, range(1, 7))
            EG.register(e["tag"], (e["tag"], sub2), kind, sec, EG.capacities(pkg, e, kind, sec), eg_set[e["tag"]])
            stats["elastic_gravity_eles"] += [e["tag"], sub2]
            stats["elastic_gravity"] = stats.get("elastic_gravity", 0) + 1
            stats[kind] += 1
            continue
        if sec is None or kind not in ("col", "beam"):
            args = [e["A"], e["E"], e["G"], e["J"], e["Iy"], e["Iz"], e["transf"]] + (e["release"] or [])
            ops.element("elasticBeamColumn", e["tag"], e["n1"], e["n2"], *args); stats["brace"] += 1
            _cov(e["n1"], range(1, 7)); _cov(e["n2"], range(1, 7))
            continue
        slot = strong_I_slot(pkg, e, kind)
        rel = e["release"] or []
        flag = "-releasey" if slot == "Iy" else "-releasez"
        relz = int(rel[rel.index(flag) + 1]) if flag in rel else 0
        mflag = "-releasez" if slot == "Iy" else "-releasey"
        rely = int(rel[rel.index(mflag) + 1]) if mflag in rel else 0      # NL-41: minor-axis release
        # force-controlled columns: still fibre (distributed) but note them
        if kind == "col":
            prm_c = prm
            if india:                                   # NL-6: the flag uses the member's own fy, not a file default
                from . import india_model as IMD
                from snl.india_units import MPA_TO_KSI
                prm_c = dict(prm, material=dict(prm.get("material") or {}, Ry_expected=1.0,
                                                Fy_ksi=IMD.fy_section(pkg, sec, kind, tag=e["tag"])["fye_MPa"] * MPA_TO_KSI))
            if HM.column_hinge(sec, L, PG.get(e["tag"], 0.0), prm_c).force_controlled:
                stats["force_controlled"] += 1
        end1, end2 = e["n1"], e["n2"]
        # releases -> pin on the released rotation(s); unreleased -> continuous fibre. NL-41: the MINOR-axis release
        # too (a column's -releasey: IN_Ex6 2026 fixed bases pinned about the weak axis -- the push and NLRHA models
        # had every base fixed both ways, T1x 0.84 s against the HR 0.96 s); weak rotation = the column's other
        # horizontal axis, a beam's vertical axis (global Z)
        sdof = strong_rot_dof(pkg, e, kind)
        wdof = (9 - sdof) if kind == "col" else 6
        rr1 = ({sdof} if relz in (1, 3) else set()) | ({wdof} if rely in (1, 3) else set())
        rr2 = ({sdof} if relz in (2, 3) else set()) | ({wdof} if rely in (2, 3) else set())
        if rr1:
            end1 = FIB_PIN_NODE + e["tag"] * 10 + 1; ops.node(end1, *p1); ops.mass(end1, *([tiny] * 6))
            _pin(e["n1"], end1, rr1); stats["released_ends"] += 1
        if rr2:
            end2 = FIB_PIN_NODE + e["tag"] * 10 + 2; ops.node(end2, *p2); ops.mass(end2, *([tiny] * 6))
            _pin(e["n2"], end2, rr2); stats["released_ends"] += 1
        secTag = _fibre_sec(sec, kind, e["tag"])
        chain = [end1]
        for si in range(1, nseg):
            f = si / float(nseg)
            xyz = [p1[k] + (p2[k] - p1[k]) * f for k in range(3)]
            mid = SEG_NODE_BASE + e["tag"] * 100 + si
            ops.node(mid, *xyz); ops.mass(mid, *([tiny] * 6))
            chain.append(mid)
        chain.append(end2)
        for si in range(nseg):
            etag = e["tag"] if si == 0 else (SEG_ELE_BASE + e["tag"] * 100 + si)
            ops.element("forceBeamColumn", etag, chain[si], chain[si + 1], e["transf"], secTag, "-iter", 20, 1e-8)
            _cov(chain[si], range(1, 7)); _cov(chain[si + 1], range(1, 7))
            stats["fibre_eles"].append(etag)
        stats[kind] += 1
    stats["link_registry"] = link_recs
    stats["panel_zone_registry"] = {}
    for perp, master, slaves in m.diaphragms:
        ops.rigidDiaphragm(perp, master, *slaves)
        for n in slaves:
            _cov(n, (1, 2, 6))
        _cov(master, (1, 2, 6))
    stats["fibre_fy_ksi"] = sorted(builders) if india else [Fy]
    stats["fibre_units"] = units
    if india:
        from . import india_model as IMD
        stats["material_india"] = IMD.material_report(pkg)
    # WP4.12: restrain DOFs that no element stiffens (released/pinned framing, truss-only nodes)
    stats["restrained_zero_stiffness_dofs"] = restrain_zero_stiffness_dofs(pkg, stats.get("_dof_cover", {}))
    stats.pop("_dof_cover", None)
    if verbose:
        allb = [builder] + list(builders.values())
        nfib = sum(x[3] for b in allb for x in (b.log or []))
        print("[nonlinear_model] FIBRE plasticity: cols %d beams %d braces %d (nl %d) nseg=%d nip=%d secs=%d fibres~%d released_ends=%d"
              " elastic gravity members %d"
              % (stats["col"], stats["beam"], stats["brace"], stats["brace_nonlinear"], nseg, nip,
                 stats["fibre_secs"], nfib, stats["released_ends"], stats.get("elastic_gravity", 0)))
    return hinges, stats




def restrain_zero_stiffness_dofs(pkg, cover: dict) -> dict:
    """WP4.12 model hygiene: fix ROTATIONAL DOFs that no element stiffens (e.g. a node where every framing member is
    pinned about that axis, or a truss-only node). Those DOFs carry only the 1e-8 'tiny' mass and produce the
    spurious 10-500 s modes. Unstiffened TRANSLATIONAL DOFs indicate a mechanism: they are reported, not hidden."""
    fixed = {t: list(fl) for t, fl in pkg.model.fixes.items()}
    rot_fixed, trans_free = [], []
    for n in ops.getNodeTags():
        cov = cover.get(n)
        if cov is None:
            continue
        fl = fixed.get(n, [0] * 6)
        add = [0] * 6
        for d in (4, 5, 6):
            if d not in cov and not fl[d - 1]:
                add[d - 1] = 1
        for d in (1, 2, 3):
            if d not in cov and not fl[d - 1]:
                trans_free.append((n, d))
        if any(add):
            ops.fix(n, *add)
            rot_fixed.append((n, [i + 1 for i, v in enumerate(add) if v]))
    return dict(n_rotational_fixed=len(rot_fixed), rotational_fixed=rot_fixed[:50],
                n_translational_unstiffened=len(trans_free), translational_unstiffened=trans_free[:50])
