"""postprocess.py -- turn a recorded pushover into ASCE 41 NSP quantities, FEMA P-695 factors and
component acceptance ratios. Pure numpy; no OpenSees here.

Clause numbers quoted are ASCE 41-17 (7.4.3.x, Eq. 7-27..7-32, Tables 7-4/7-5) -- the Grok Bot must
confirm the ASCE 41-23 numbering through Query file manager before they appear in a stamped report.
"""
from __future__ import annotations
import math
import numpy as np
_trap = getattr(np, 'trapezoid', None) or getattr(np, 'trapz')

G_IN = 386.4


# --------------------------------------------------------------------------- spectra
def spectrum_sa(T, SXS, SX1):
    """ASCE 7 / ASCE 41 general horizontal response spectrum (5% damping, TL ignored -> flagged)."""
    Ts = SX1 / SXS; T0 = 0.2 * Ts
    if T < T0:
        return SXS * (0.4 + 0.6 * T / T0)
    if T <= Ts:
        return SXS
    return SX1 / T


# --------------------------------------------------------------------------- idealisation
def idealize(u, V, u_target):
    """ASCE 41 7.4.3.2.4 bilinear idealisation of the capacity curve up to u_target:
    first segment through the point at 0.6*Vy, second segment through (u_target, V(u_target)),
    Vy iterated so the areas under the actual and idealised curves balance."""
    u = np.asarray(u); V = np.asarray(V)
    ud = min(u_target, u[-1])
    Vd = float(np.interp(ud, u, V))
    mask = u <= ud
    uu, VV = u[mask], V[mask]
    if uu[-1] < ud:
        uu = np.append(uu, ud); VV = np.append(VV, Vd)
    A_actual = _trap(VV, uu)
    Vy = Vd
    for _ in range(60):
        u06 = float(np.interp(0.6 * Vy, VV, uu)) if 0.6 * Vy <= VV.max() else uu[-1]
        Ke = 0.6 * Vy / max(u06, 1e-9)
        uy = Vy / Ke
        if uy >= ud:                                   # curve still elastic at ud
            uy = ud; Vy = Vd; A_ideal = 0.5 * ud * Vd; break
        A_ideal = 0.5 * uy * Vy + 0.5 * (Vy + Vd) * (ud - uy)
        err = (A_ideal - A_actual) / max(A_actual, 1e-9)
        if abs(err) < 1e-4:
            break
        Vy *= (1 - 0.5 * err)
    u06 = float(np.interp(0.6 * Vy, VV, uu)) if 0.6 * Vy <= VV.max() else uu[-1]
    Ke = 0.6 * Vy / max(u06, 1e-9); uy = Vy / Ke
    alpha1 = ((Vd - Vy) / max(ud - uy, 1e-9)) / Ke if ud > uy else 0.0
    return dict(Vy=float(Vy), uy=float(uy), Ke=float(Ke), ud=float(ud), Vd=float(Vd), alpha1=float(alpha1))


KI_STRAIGHT = 0.02          # two segment slopes within 2 %: the curve is straight there
KI_MIN_OF_SECANT = 0.8      # ... and that slope is taken only if it is at least 0.8 x the secant to the first point
KI_TINY_FIRST = 0.1         # a first point at less than 0.1 x the next step is a near-zero point, not a step


def initial_stiffness(u, V):
    """Ki of ASCE 41-17 7.4.3.2.5, Eq. 7-27 (Te = Ti sqrt(Ki / Ke)): the ELASTIC lateral stiffness of the building in
    the direction considered, consistent with Ti (T1, the eigen period of the same model under gravity). Review M2:
    read at the START of the curve, from its first recorded points p1, p2, p3 (u > 0):
      * the curve is straight after p1 (slopes p1-p2 and p2-p3 within 2 %) and that slope is at least 0.8 x the
        secant to p1: Ki = that slope -- a base shear the first step carries from gravity (IN_Ex15 Y: about 94 kN,
        slope 0.86 x the secant) does not bias it; a slope far below the secant is a
        straight POST-yield branch (a first step past yield), and the secant is taken (re-check M2);
      * else (a coarse first step after which the curve already softens): the larger of the secant to p1 and the
        slope p1-p2.
    A first point at less than 0.1 x the next step's length (a near-zero point, IN_Ex10 Y) is dropped first.
    It was the secant at 0.3 x the WHOLE-curve Vmax, which falls on a softened part of the curve when the peak lies far
    beyond the target (IN_Ex10 X: 303 against an initial 536 kN/mm; Te 0.166 s against T1 0.220 s)."""
    pts = [(float(a), float(b)) for a, b in zip(u, V) if float(a) > 1e-12]
    while len(pts) >= 3 and pts[0][0] < KI_TINY_FIRST * (pts[1][0] - pts[0][0]):
        pts = pts[1:]                                 # a near-zero first point carries no stiffness information
    if not pts:
        return float("nan")
    s0 = pts[0][1] / pts[0][0]
    if len(pts) < 2:
        return s0
    t1 = (pts[1][1] - pts[0][1]) / (pts[1][0] - pts[0][0])
    if len(pts) >= 3:
        t2 = (pts[2][1] - pts[1][1]) / (pts[2][0] - pts[1][0])
        if t1 > 0 and abs(t1 - t2) <= KI_STRAIGHT * t1 and t1 >= KI_MIN_OF_SECANT * s0:
            return t1
    return max(s0, t1)


# --------------------------------------------------------------------------- NSP target displacement
def india_levels(prm=None):
    """NSP hazard levels for India (D6): IS-DBE = (Z/2)·I·Sa/g, IS-MCE = Z·I·Sa/g (factor 2, not ASCE 1.5)."""
    return {"IS-DBE": "DBE", "IS-MCE": "MCE"}


def _india_sa_fn(basis, level):
    from nlrha import india_hazard as IH
    ind = basis.india or {}
    Z, I, soil = ind.get("Z"), ind.get("I"), ind.get("soil")
    if Z is None or I is None or soil is None:
        raise ValueError("India NSP needs Z, I and soil from seismic_calc/load_plan (got Z=%r I=%r soil=%r)" % (Z, I, soil))
    lv = IH.normalize_level(level)
    return (lambda T: IH.elastic_sa(T, Z=Z, I=I, soil=soil, level=lv)), lv


def nsp_target(run, basis, prm, hazard_factor, site_class="D"):
    """ASCE 41 Eq. 7-28 form target displacement (the only NSP available; IS has none — informative, D7).

    India (basis.jurisdiction == 'india'): `hazard_factor` is the level 'DBE' | 'MCE' and Sa(Te) comes from the
    IS 1893 ELASTIC spectrum (same function as the NLRHA target, factor 2 between levels, no R).
    USA scaffolding: hazard_factor 1.0 = BSE-1N, 1.5 = BSE-2N on SDS/SD1.
    Iterates because the idealisation depends on the target it produces."""
    u, V = run["rec"]["u"], run["rec"]["V"]
    W = basis.W_kip or sum(m * G_IN for m in run["pattern"]["masses"].values())
    india = getattr(basis, "jurisdiction", None) == "india"
    if india:
        sa_fn, level = _india_sa_fn(basis, hazard_factor)
        SXS = SX1 = None
    else:
        level = None
        SXS, SX1 = basis.SDS * hazard_factor, basis.SD1 * hazard_factor
        sa_fn = lambda T: spectrum_sa(T, SXS, SX1)  # noqa: E731
    T1 = run["pattern"]["T1"]
    Ki = initial_stiffness(u, V)
    phi, mk = run["pattern"]["phi"], run["pattern"]["masses"]
    C0 = sum(mk[k] * phi[k] for k in phi) / sum(mk[k] * phi[k] ** 2 for k in phi) * 1.0     # Gamma1 * phi_roof (=1)
    nst = len(phi)
    Cm_tab = prm["nsp"]
    Cm = Cm_tab["Cm_1_2_stories"] if nst <= 2 else Cm_tab["Cm_steel_MF_3plus_stories"]
    if india:
        # ASCE 41 C1 'a' is keyed to ASCE site classes, which have no IS mapping: EOR input, else the most
        # conservative tabulated value (60) — disclosed in the output.
        a_site = float(Cm_tab.get("C1_a_eor") or 60.0)
        a_basis = "EOR input nsp.C1_a_eor" if Cm_tab.get("C1_a_eor") else "a = 60 (conservative ASCE 41 value; no IS analogue)"
    else:
        a_site = Cm_tab["C1_site_factor_a"].get((site_class or "D").upper(), 60)
        a_basis = "ASCE site class %s" % site_class
    ud = max(u) * 0.5
    out = None
    for it in range(25):
        ide = idealize(u, V, ud)
        Te = T1 * math.sqrt(Ki / ide["Ke"]) if ide["Ke"] > 0 else T1          # Eq. 7-27
        Sa = sa_fn(Te)
        Cm_eff = 1.0 if Te > 1.0 else Cm
        mu_str = Sa * Cm_eff / (ide["Vy"] / W)                                  # Eq. 7-31
        Te_c = max(Te, 0.2)
        C1 = 1.0 if Te > 1.0 else 1.0 + (mu_str - 1.0) / (a_site * Te_c ** 2)   # Eq. 7-29
        C2 = 1.0 if Te > 0.7 else 1.0 + (1.0 / 800.0) * ((mu_str - 1.0) / Te_c) ** 2   # Eq. 7-30
        dt = C0 * C1 * C2 * Sa * (Te ** 2 / (4 * math.pi ** 2)) * G_IN         # Eq. 7-28 (in)
        new_ud = min(dt, u[-1])
        out = dict(hazard_factor=hazard_factor, level=level, spectrum=("IS 1893 elastic %s (no R)" % level) if india else "ASCE SXS/SX1",
                   C1_a=a_site, C1_a_basis=a_basis, SXS=SXS, SX1=SX1, Te=Te, Ki=Ki, Ke=ide["Ke"], Vy=ide["Vy"], uy=ide["uy"],
                   alpha1=ide["alpha1"], Sa=Sa, C0=C0, C1=C1, C2=C2, Cm=Cm_eff, mu_strength=mu_str,
                   target_disp_in=dt, target_over_H=dt / run["H"], reached_150pct=(u[-1] >= 1.5 * dt),
                   reached_target=(u[-1] >= dt), W_kip=W, iterations=it + 1)
        if abs(new_ud - ud) < 1e-3 * max(ud, 1.0):
            break
        ud = new_ud
    # Eq. 7-32 maximum strength ratio (NSP applicability). alpha2 from the post-peak slope if captured,
    # alpha_PDelta approximated by the first-story stability coefficient from the elastic range.
    Vmax_i = int(np.argmax(V))
    alpha2 = 0.0
    if Vmax_i < len(u) - 3:
        slope = (V[-1] - V[Vmax_i]) / max(u[-1] - u[Vmax_i], 1e-9)
        alpha2 = min(0.0, slope / out["Ke"])
    QG = sum(run["gravity_table_QG"]) if run.get("gravity_table_QG") else W
    i_el = max(1, int(np.argmax(np.asarray(V) >= 0.3 * max(V))))
    story1 = run["rec"]["story_u"][i_el][0]
    theta1 = QG * story1 / (V[i_el] * run["heights"][0]) if V[i_el] > 0 else 0.0
    alpha_pd = -theta1
    sx1_eq = (sa_fn(1.0) if india else SX1)
    lam = 0.8 if sx1_eq >= 0.6 else 0.2
    alpha_e = alpha_pd + lam * (alpha2 - alpha_pd)
    h = 1.0 + 0.15 * math.log(max(out["Te"], 0.05))
    mu_max = (out["target_disp_in"] / max(out["uy"], 1e-9)) + (abs(alpha_e) ** (-h)) / 4.0 if alpha_e != 0 else float("inf")
    out.update(alpha2=alpha2, alpha_PDelta=alpha_pd, alpha_e=alpha_e, lambda_nf=lam, mu_max=mu_max,
               nsp_permitted=(out["mu_strength"] <= mu_max), theta_story1_elastic=theta1)
    return out


# --------------------------------------------------------------------------- FEMA P-695 factors
def p695_factors(run, basis, nsp_bse1):
    u = np.asarray(run["rec"]["u"]); V = np.asarray(run["rec"]["V"])
    Vmax = float(V.max()); i_max = int(np.argmax(V))
    Vdes = basis.V_design_kip
    Omega = Vmax / Vdes if Vdes else None
    post = np.where((np.arange(len(V)) > i_max) & (V <= 0.8 * Vmax))[0]
    tail = run.get("tail", {})
    if tail.get("status") == "component_limit" and (not len(post) or tail["u_component_limit"] <= u[post[0]]):
        du = float(tail["u_component_limit"]); du_bound = "at component rotation limit b (non-simulated collapse, P-695 rule)"
    elif len(post):
        du = float(np.interp(0.8 * Vmax, V[post[0] - 1:post[0] + 1][::-1], u[post[0] - 1:post[0] + 1][::-1])); du_bound = "captured"
    else:
        du = float(u[-1]); du_bound = "LOWER BOUND (curve did not lose 20% of Vmax before the run stopped)"
    W = nsp_bse1["W_kip"]; T = max(basis.T_design_s or 0.0, run["pattern"]["T1"])
    dy_eff = nsp_bse1["C0"] * (Vmax / W) * (G_IN / (4 * math.pi ** 2)) * T ** 2
    return dict(Vmax_kip=Vmax, u_at_Vmax_in=float(u[i_max]), V_design_kip=Vdes, Omega=Omega, Omega0_design=basis.Om0,
                delta_u_in=du, delta_u_basis=du_bound, delta_y_eff_in=dy_eff, mu_T=du / dy_eff, T_used_s=T,
                Vmax_over_W=Vmax / W)


# --------------------------------------------------------------------------- component acceptance
def step_at(run, disp):
    u = np.asarray(run["rec"]["u"])
    return int(min(np.searchsorted(u, disp), len(u) - 1))


def interp_state(run, disp):
    """(i0, i1, w): the recorded steps bracketing roof displacement `disp` and the linear weight of i1.
    Acceptance is read AT delta_t by interpolation (WP4.3), not at the first step past it."""
    u = np.asarray(run["rec"]["u"], float)
    if disp <= u[0]:
        return 0, 0, 0.0
    if disp >= u[-1]:
        return len(u) - 1, len(u) - 1, 0.0
    i1 = int(np.searchsorted(u, disp)); i0 = max(0, i1 - 1)
    du = u[i1] - u[i0]
    return i0, i1, (float((disp - u[i0]) / du) if du > 0 else 0.0)


def _lerp(a, b, w):
    return [x + w * (y - x) for x, y in zip(a, b)]


def acceptance(run, hinges, disp, level_name):
    """Per-hinge plastic rotation at roof displacement `disp`, D/C against IO/LS/CP, grouped by
    (kind, section, level z). Also the yielded-hinge census that shows the mechanism."""
    i = step_at(run, disp)
    pl = run["rec"]["hinge_pl"][i]
    rows, groups = [], {}
    census = {}
    for j, t in enumerate(run["hinge_tags"]):
        h = hinges[t]; s = h["spec"]
        th = abs(pl[j])
        if h["kind"] == "brace" and pl[j] > 0:                       # elongating brace: tension limits
            lim = dict(IO=s.IO_t, LS=s.LS_t, CP=s.CP_t)
        else:
            lim = dict(IO=s.IO, LS=s.LS, CP=s.CP)
        dc = {k: (th / v if v > 0 else float("nan")) for k, v in lim.items()}
        yielded = (th > 0.5 * s.theta_y) if h["kind"] != "brace" else (th > (s.dc if pl[j] < 0 else s.dT))
        key = (h["kind"], h["section"], round(h["z"]))
        g = groups.setdefault(key, dict(kind=h["kind"], section=h["section"], z_in=round(h["z"]), n=0, n_yielded=0,
                                          theta_pl_max=0.0, IO=s.IO, LS=s.LS, CP=s.CP, DC_IO=0.0, DC_LS=0.0, DC_CP=0.0))
        g["n"] += 1; g["n_yielded"] += int(yielded)
        if th > g["theta_pl_max"]:
            g.update(theta_pl_max=th, DC_IO=dc["IO"], DC_LS=dc["LS"], DC_CP=dc["CP"])
        c = census.setdefault(round(h["z"]), dict(z_in=round(h["z"]), beam_hinges=0, beam_yielded=0, col_hinges=0, col_yielded=0,
                                                 brace_elements=0, brace_buckled=0, brace_yielded_T=0))
        if h["kind"] == "beam":
            c["beam_hinges"] += 1; c["beam_yielded"] += int(yielded)
        elif h["kind"] == "brace":
            c["brace_elements"] += 1
            if pl[j] < 0 and yielded: c["brace_buckled"] += 1
            if pl[j] > 0 and yielded: c["brace_yielded_T"] += 1
        else:
            c["col_hinges"] += 1; c["col_yielded"] += int(yielded)
    table = sorted(groups.values(), key=lambda g: (g["kind"], g["z_in"]))
    worst = {k: max((g["DC_" + k] for g in table), default=0.0) for k in ("IO", "LS", "CP")}
    drifts = _drifts(run, i, i, 0.0)
    colN = run["rec"]["col_N"][i] if run["rec"].get("col_N") else []
    return dict(level=level_name, roof_disp_in=float(run["rec"]["u"][i]), step=i, groups=table, worst_DC=worst,
                census=sorted(census.values(), key=lambda c: c["z_in"]), story_drifts=drifts,
                max_story_drift=max(abs(d["drift_ratio"]) for d in drifts), col_N_max_kip=float(max(colN)) if colN else None)


# --------------------------------------------------------------------------- India (D7): informative response at delta_t
IS_NL_STATEMENT = ("IS 1893 (Part 1):2016 provides no acceptance criteria for nonlinear analysis; "
                   "results are for information.")


def _drifts(run, i0, i1, w):
    """Storey drift ratios between steps i0 and i1 (weight w): the NL-40 column-chord drifts the push recorded
    (rec['story_drift']), else the stacked reading (u_k - u_k-1) / h_k from the level displacements."""
    rec = run["rec"]
    if rec.get("story_drift") and len(rec["story_drift"]) > max(i0, i1):
        dd = _lerp(rec["story_drift"][i0], rec["story_drift"][i1], w)
        return [dict(story=k + 1, drift_ratio=d) for k, d in enumerate(dd)]
    story_u = _lerp(rec["story_u"][i0], rec["story_u"][i1], w)
    drifts, prev = [], 0.0
    for k, (uk, hk) in enumerate(zip(story_u, run["heights"])):
        drifts.append(dict(story=k + 1, drift_ratio=(uk - prev) / hk)); prev = uk
    return drifts


def response_at(run, disp, level_name, meta=None, ref_rot=None, basis=None, V_design_kip=None):
    """India NSP response quantities AT delta_t (linear interpolation between the bracketing steps; the push step is
    <= delta_t/10 near the target). No IO/LS/CP verdict (D7): storey drifts, base shear vs VB, member fibre-strain
    ratios and chord rotations vs the IS 800 (2007 §12 / 2026 §18) REFERENCE rotation, brace ductility, and the yield census."""
    from .member_response import group_summary
    i0, i1, w = interp_state(run, disp)
    u = float(run["rec"]["u"][i0] + w * (run["rec"]["u"][i1] - run["rec"]["u"][i0]))
    V = float(run["rec"]["V"][i0] + w * (run["rec"]["V"][i1] - run["rec"]["V"][i0]))
    drifts = _drifts(run, i0, i1, w)
    mem = None
    if run["rec"].get("members") and meta:
        a, b = run["rec"]["members"][i0], run["rec"]["members"][i1]
        m = {t: tuple(x + w * (y - x) for x, y in zip(a["m"][t], b["m"].get(t, a["m"][t]))) for t in a["m"]}
        bb = {t: (a["b"][t][0] + w * (b["b"].get(t, a["b"][t])[0] - a["b"][t][0]), bool(b["b"].get(t, a["b"][t])[1] if w > 0.5 else a["b"][t][1]))
              for t in a["b"]}
        pk = MR_envelope_single(m, bb)
        if a.get("l"):                                     # EBF links (NL-10)
            pk["l"] = {t: [x + w * (y - x) for x, y in zip(a["l"][t], b.get("l", {}).get(t, a["l"][t]))] for t in a["l"]}
        mem = group_summary([pk], meta, ref_rot)
    Vdes = V_design_kip if V_design_kip is not None else (getattr(basis, "V_design_kip", None) if basis is not None else None)
    census = None
    if mem:
        census = dict(members_yielded=sum(1 for g in mem["member_groups"] if g["yielded"]),
                      member_groups=len(mem["member_groups"]),
                      braces_yielded_tension=sum(1 for g in mem["brace_groups"] if g["yielded_tension"]),
                      braces_buckled=sum(g["n_buckled_max"] for g in mem["brace_groups"]),
                      links_yielded=sum(1 for g in mem.get("link_groups") or [] if g["yielded"]),
                      basis="fibre yielding (strain ratio >= 1) and brace tension yield / buckling at delta_t")
    return dict(level=level_name, roof_disp_in=u, roof_disp_mm=u * 25.4, step_bracket=[i0, i1], weight=w,
                base_shear_kip=V, base_shear_kN=V * 4.4482216152605, V_over_VB=(V / Vdes if Vdes else None),
                VB_design_kN=(Vdes * 4.4482216152605 if Vdes else None),
                story_drifts=drifts, max_story_drift=max(abs(d["drift_ratio"]) for d in drifts),
                members=mem, census=census,
                non_vacuous=bool(mem and (mem["member_groups"] or mem["brace_groups"] or mem.get("link_groups"))),
                statement=IS_NL_STATEMENT)


def MR_envelope_single(m, b):
    return dict(m={t: [v[0], v[1]] for t, v in m.items()},
                b={t: [max(v[0], 0.0), max(-v[0], 0.0), v[1]] for t, v in b.items()})


def capacity_summary(run, basis, nsp_dbe, V_design_kip=None):
    """India: capacity-curve quantities for information -- Vmax, Vmax/VB, Vmax/W, yield displacement from the
    bilinear fit at delta_t(DBE), displacement ductility at each level and at the end of the curve."""
    u = np.asarray(run["rec"]["u"]); V = np.asarray(run["rec"]["V"])
    Vmax = float(V.max()); i_max = int(np.argmax(V))
    W = basis.W_kip
    Vd = V_design_kip if V_design_kip is not None else basis.V_design_kip      # NL-4: V-bar_B of the push direction
    ide = idealize(u, V, float(u[-1]))
    return dict(Vmax_kip=Vmax, Vmax_kN=Vmax * 4.4482216152605, u_at_Vmax_in=float(u[i_max]),
                V_design_kip=Vd, Vmax_over_VB=(Vmax / Vd if Vd else None),
                Vmax_over_W=(Vmax / W if W else None), uy_fit_in=ide["uy"], Vy_fit_kip=ide["Vy"],
                u_end_in=float(u[-1]), mu_end=float(u[-1] / ide["uy"]) if ide["uy"] > 0 else None,
                stop_reason=run.get("stop_reason"), tail_status=(run.get("tail") or {}).get("status"),
                note="bilinear fit over the whole recorded curve (ASCE 41 7.4.3.2.4 form, information)")
