"""compare.py -- the four-analyses sheet: Steltic design package + Pushover + NLRHA + DDM outputs of one building, side by side.

Reads what exists in the job folder (report.html, design/calc_package.json, pushover/pushover_package.json,
nlrha/nlrha_package.json, ddm_results.json) and writes <job>/four_analyses.html plus <job>/snl_summary.json. Every
number comes from those files; the "readings" are rule-based sentences. A package that was not run is shown as
'not run', never invented. The SNL bot's engineering narrative supplements this sheet in the chat; it does not
replace the figures here.
"""
from __future__ import annotations
from snl import is800 as _ED
import datetime, html, json, os, re

_HERE = os.path.dirname(os.path.abspath(__file__))
RC_BPON = {"I_II": ("LS", "CP"), "III": ("LS", "CP"), "IV": ("IO", "LS")}     # ASCE 41-23 Table 2-5 structural levels at BSE-1N / BSE-2N
RC_BPON_NOTE = {"I_II": "Life Safety at BSE-1N, Collapse Prevention at BSE-2N", "III": "Damage Control at BSE-1N (read here as LS), Limited Safety at BSE-2N (read here as CP)", "IV": "Immediate Occupancy at BSE-1N, Life Safety at BSE-2N"}


def _load_json(path, default=None):
    if not os.path.exists(path):
        return default
    s = open(path, encoding="utf-8").read()
    try:
        return json.loads(s)
    except json.JSONDecodeError:
        return json.loads(re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', s))


def _text(path):
    if not os.path.exists(path):
        return ""
    h = open(path, encoding="utf-8", errors="replace").read()
    t = re.sub(r"<style.*?</style>|<script.*?</script>", "", h, flags=re.S)
    t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+", " ", t)


def steltic_facts(job):
    """Design drift table (C_d delta_e / I_e per storey), drift limit, design V and W from report.html; D/C from calc_package."""
    t = _text(os.path.join(job, "report.html"))
    out = dict(drift_limit_pct=None, drift_X=None, drift_Y=None, V_kip=None, W_kip=None, Cs=None, wind_X=None, wind_Y=None)
    m = re.search(r"Story δe X % δ X % δe Y % δ Y % ≤([\d.]+)%(.{0,1200})", t)
    if m:
        out["drift_limit_pct"] = float(m.group(1))
        rows = re.findall(r"(\d+) ([\d.]+) ([\d.]+) ([\d.]+) ([\d.]+) (?:OK|NG|FAIL|EXCEEDS)", m.group(2))
        if rows:
            out["drift_X"] = [float(r[2]) for r in rows]; out["drift_Y"] = [float(r[4]) for r in rows]
    m = re.search(r"Design base shear V = C s W = ([\d.]+) × ([\d,]+) = ([\d,]+) kip", t)
    if m:
        out["Cs"] = float(m.group(1)); out["W_kip"] = float(m.group(2).replace(",", "")); out["V_kip"] = float(m.group(3).replace(",", ""))
    m = re.search(r"Wind base shear: X = ([\d,]+) kip, Y = ([\d,]+) kip", t)
    if m:
        out["wind_X"] = float(m.group(1).replace(",", "")); out["wind_Y"] = float(m.group(2).replace(",", ""))
    cp = _load_json(os.path.join(job, "design", "calc_package.json"), {})
    members = [x for x in cp.get("members", []) if isinstance(x.get("DC"), (int, float))]
    out["members"] = members
    out["dc_max"] = max(members, key=lambda x: x["DC"]) if members else None
    out["capacity_design"] = cp.get("capacity_design", {})
    out["connections"] = cp.get("connections", [])
    out["building"] = cp.get("building") or os.path.basename(os.path.abspath(job))
    return out


def stop_reason_mm(s):
    """Pushover stop messages in mm: the India analysis runs in kip-in and the engine wrote 'u=17.27 in'."""
    from pushover.report_india import stop_reason_mm as _f
    return _f(s)


def fmt(x, n=2):
    return "—" if x is None else (f"{x:,.{n}f}" if isinstance(x, (int, float)) else str(x))


def pct(x, n=2):
    return "—" if x is None else f"{100 * x:.{n}f}%"


def pill(cls, txt):
    return f'<span class="pill {cls}">{txt}</span>'


# --------------------------------------------------------------------------------------------- figures
def svg_curves(po, V_design):
    dirs = po["directions"]
    W, H = 560, 270; ml, mr, mt, mb = 54, 16, 16, 34; pw, ph = W - ml - mr, H - mt - mb
    umax = max(max(d["curve_u_in"]) for d in dirs.values()) * 1.05; vmax = max(max(max(d["curve_V_kip"]) for d in dirs.values()), V_design or 0) * 1.12
    X = lambda u: ml + u / umax * pw; Y = lambda v: mt + ph - v / vmax * ph
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;display:block">']
    for i in range(5):
        v = vmax * i / 4; o.append(f'<line x1="{ml}" y1="{Y(v):.1f}" x2="{ml+pw}" y2="{Y(v):.1f}" stroke="var(--grid)"/><text class="ax" x="{ml-6}" y="{Y(v)+4:.1f}" text-anchor="end">{v:,.0f}</text>')
        u = umax * i / 4; o.append(f'<text class="ax" x="{X(u):.1f}" y="{H-14}" text-anchor="middle">{u:.0f}</text>')
    o.append(f'<text class="lab" x="{ml+pw}" y="{H-2}" text-anchor="end">roof displacement (in)</text><text class="lab" x="{ml}" y="{mt-4}">base shear (kip)</text>')
    if V_design:
        o.append(f'<line x1="{ml}" y1="{Y(V_design):.1f}" x2="{ml+pw}" y2="{Y(V_design):.1f}" stroke="var(--muted)" stroke-dasharray="2,4"/><text class="lab" x="{ml+pw-2}" y="{Y(V_design)-4:.1f}" text-anchor="end">design V = {V_design:,.0f} kip (R-reduced)</text>')
    cols = {"X": "var(--hot)", "Y": "var(--steel)"}
    for k, (name, d) in enumerate(dirs.items()):
        col = cols.get(name, "var(--teal)")
        pts = " ".join(f"{X(u):.1f},{Y(v):.1f}" for u, v in zip(d["curve_u_in"], d["curve_V_kip"])); o.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2"/>')
        for lvl, dash in (("BSE-1N", "3,3"), ("BSE-2N", "7,3")):
            if lvl in d["nsp"]:
                dt = d["nsp"][lvl]["target_disp_in"]; o.append(f'<line x1="{X(dt):.1f}" y1="{mt}" x2="{X(dt):.1f}" y2="{mt+ph}" stroke="{col}" stroke-dasharray="{dash}" opacity=".75"/>')
        o.append(f'<text class="lab" x="{ml+10}" y="{mt+16+14*k}" style="fill:{col}">push {name} · V<tspan font-size="9">max</tspan> {d["p695"]["Vmax_kip"]:,.0f} kip · Ω {fmt(d["p695"].get("Omega"),1)}</text>')
    o.append(f'<text class="lab" x="{ml+10}" y="{mt+16+14*len(dirs)}">δ<tspan font-size="9">t</tspan> BSE-1N dotted · BSE-2N dashed</text>')
    o.append("</svg>"); return "".join(o)


def svg_drifts(st_profile, po_profile, nl_mean, nl_max, lim_mean_pct, lim_design_pct, dirn):
    n = max(len(x) for x in (st_profile or [], po_profile or [], nl_mean or [], nl_max or []) if x) if any((st_profile, po_profile, nl_mean, nl_max)) else 0
    if not n:
        return ""
    W, H = 560, 60 + 32 * n; ml, mr, mt, mb = 40, 16, 18, 30; pw, ph = W - ml - mr, H - mt - mb
    allv = [v for x in (st_profile, po_profile, nl_mean, nl_max) if x for v in x] + [lim_mean_pct or 0, lim_design_pct or 0]
    dmax = max(allv) * 1.25; X = lambda v: ml + v / dmax * pw; Y = lambda i: mt + ph - (i + 0.5) / n * ph
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;display:block">']
    for i in range(6):
        v = dmax * i / 5; o.append(f'<line x1="{X(v):.1f}" y1="{mt}" x2="{X(v):.1f}" y2="{mt+ph}" stroke="var(--grid)"/><text class="ax" x="{X(v):.1f}" y="{H-12}" text-anchor="middle">{v:.1f}%</text>')
    for i in range(n): o.append(f'<text class="ax" x="{ml-6}" y="{Y(i)+4:.1f}" text-anchor="end">S{i+1}</text>')
    if lim_mean_pct:
        o.append(f'<line x1="{X(lim_mean_pct):.1f}" y1="{mt}" x2="{X(lim_mean_pct):.1f}" y2="{mt+ph}" stroke="var(--warn)" stroke-dasharray="5,3"/><text class="lab" x="{X(lim_mean_pct)-4:.1f}" y="{mt+10}" text-anchor="end" style="fill:var(--warn)">Ch. 16 mean limit {lim_mean_pct:.2f}%</text>')
    if lim_design_pct:
        o.append(f'<line x1="{X(lim_design_pct):.1f}" y1="{mt}" x2="{X(lim_design_pct):.1f}" y2="{mt+ph}" stroke="var(--steel)" stroke-dasharray="2,3"/><text class="lab" x="{X(lim_design_pct)-4:.1f}" y="{mt+ph-6}" text-anchor="end" style="fill:var(--steel)">ASCE 7 design limit {lim_design_pct:.2f}%</text>')
    o.append(f'<rect x="{ml+pw-196}" y="{mt+18}" width="194" height="62" fill="var(--sheet)" opacity=".92"/>')
    k = [0]
    def line(vals, col, dash, w, lab):
        if not vals: return
        pts = " ".join(f"{X(v):.1f},{Y(i):.1f}" for i, v in enumerate(vals)); o.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="{w}" stroke-dasharray="{dash}"/>')
        o.append(f'<text class="lab" x="{ml+pw-6}" y="{mt+32+14*k[0]}" text-anchor="end" style="fill:{col}">{lab}</text>'); k[0] += 1
    line(st_profile, "var(--steel)", "", 1.6, f"Steltic C<tspan font-size=\"9\">d</tspan>δ<tspan font-size=\"9\">e</tspan>/I<tspan font-size=\"9\">e</tspan>, {dirn}")
    line(po_profile, "var(--hot)", "", 2, f"Pushover at δ<tspan font-size=\"9\">t</tspan> BSE-2N, {dirn}")
    line(nl_mean, "var(--teal)", "", 2.2, f"NLRHA suite mean, {dirn}")
    line(nl_max, "var(--teal)", "4,3", 1.2, f"NLRHA record maximum, {dirn}")
    o.append("</svg>"); return "".join(o)


def svg_lambda(sel):
    W, H = 560, 260; ml, mr, mt, mb = 44, 16, 16, 34; pw, ph = W - ml - mr, H - mt - mb
    xmax = max(max(abs(p[1]) for p in r["hist"]) for r, _, _ in sel) * 1.05; ymax = max(r["lambda_u"] for r, _, _ in sel) * 1.18
    X = lambda x: ml + x / xmax * pw; Y = lambda y: mt + ph - y / ymax * ph
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="max-width:{W}px;display:block">']
    for i in range(5):
        y = ymax * i / 4; o.append(f'<line x1="{ml}" y1="{Y(y):.1f}" x2="{ml+pw}" y2="{Y(y):.1f}" stroke="var(--grid)"/><text class="ax" x="{ml-6}" y="{Y(y)+4:.1f}" text-anchor="end">{y:.1f}</text>')
        x = xmax * i / 4; o.append(f'<text class="ax" x="{X(x):.1f}" y="{H-14}" text-anchor="middle">{x:.0f}</text>')
    o.append(f'<line x1="{ml}" y1="{Y(1):.1f}" x2="{ml+pw}" y2="{Y(1):.1f}" stroke="var(--muted)" stroke-dasharray="2,4"/><text class="lab" x="{ml+pw-2}" y="{Y(1)-4:.1f}" text-anchor="end">λ = 1.0 · factored ASCE 7 loads</text>')
    o.append(f'<text class="lab" x="{ml+pw}" y="{H-2}" text-anchor="end">control displacement |Δ| (in)</text><text class="lab" x="{ml}" y="{mt-4}">λ</text>')
    for k, (r, col, kind) in enumerate(sel):
        pts = " ".join(f"{X(abs(p[1])):.1f},{Y(p[0]):.1f}" for p in r["hist"]); o.append(f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2"/>')
        px, py = max(r["hist"], key=lambda p: p[0]); o.append(f'<circle cx="{X(abs(py)):.1f}" cy="{Y(px):.1f}" r="3.5" fill="{col}"/>')
        o.append(f'<text class="lab" x="{ml+6}" y="{mt+14+14*k}" style="fill:{col}">{html.escape(r["label"])} · λ<tspan font-size="9">u</tspan> {r["lambda_u"]:.2f} ({kind})</text>')
    o.append("</svg>"); return "".join(o)


# --------------------------------------------------------------------------------------------- the sheet
def _is_india_job(job):
    for rel in ("pushover/pushover_package.json", "nlrha/nlrha_package.json"):
        d = _load_json(os.path.join(job, rel), {}) or {}
        if d.get("jurisdiction") == "india":
            return True
    lp = _load_json(os.path.join(job, "load_plan.json"), {}) or {}        # NL-19: a fresh HR package (no NL outputs yet)
    if str(lp.get("jurisdiction") or "").lower() == "india":
        return True
    return os.path.exists(os.path.join(job, "seismic_calc.json"))


def design_basis(job):
    """The linear design's IS 1893 basis for the India four-analyses header: VB per direction, W and R (per direction).
    Read, first found per quantity, from <job>/seismic_calc.json (older packages), load_plan.json seismic_summary
    (every current HR package, PEB included), design/calc_package.json seismic_calc, and the pushover package basis.
    PEB packages have no seismic_calc.json: the header used to print 'design VB — kN, W 0.0 kN, R None'."""
    out = dict(VB_kN=None, VB_x_kN=None, VB_y_kN=None, W_kN=None, R=None, R_x=None, R_y=None, Z=None, I=None, sources=[])

    def take(src, d, keys):
        got = False
        for k_out, k_in in keys:
            v = d.get(k_in)
            if isinstance(v, list):
                v = sum(float(x) for x in v if isinstance(x, (int, float))) if v else None
            if out.get(k_out) is None and isinstance(v, (int, float)) and not isinstance(v, bool) and v:
                out[k_out] = float(v); got = True
        if got:
            out["sources"].append(src)
    sc = _load_json(os.path.join(job, "seismic_calc.json"), {}) or {}
    take("seismic_calc.json", sc, [("VB_kN", "VB_kN"), ("VB_x_kN", "VB_x_kN"), ("VB_y_kN", "VB_y_kN"), ("W_kN", "W_kN"),
                                   ("R", "R"), ("R_x", "R_x"), ("R_y", "R_y"), ("Z", "Z"), ("I", "I")])
    ss = (_load_json(os.path.join(job, "load_plan.json"), {}) or {}).get("seismic_summary") or {}
    take("load_plan.json seismic_summary", ss, [("VB_kN", "VB_kN"), ("VB_x_kN", "VB_x_kN"), ("VB_y_kN", "VB_y_kN"),
                                                ("W_kN", "W_kN"), ("R", "R"), ("R_x", "R_x"), ("R_y", "R_y"), ("Z", "Z"), ("I", "I")])
    cs = (_load_json(os.path.join(job, "design", "calc_package.json"), {}) or {}).get("seismic_calc") or {}
    take("calc_package seismic_calc", cs, [("W_kN", "W_design_kN"), ("W_kN", "W_engine_kN"), ("R", "R"), ("Z", "Z"), ("I", "I")])
    pb = (_load_json(os.path.join(job, "pushover", "pushover_package.json"), {}) or {}).get("basis") or {}
    take("pushover basis", pb, [("VB_kN", "VB_kN"), ("VB_x_kN", "VB_x_kN"), ("VB_y_kN", "VB_y_kN"), ("W_kN", "W_kN"),
                                ("R", "R_design"), ("R_x", "R_x"), ("R_y", "R_y"), ("Z", "Z"), ("I", "I")])
    if out["VB_kN"] is None and (out["VB_x_kN"] or out["VB_y_kN"]):
        out["VB_kN"] = max(v for v in (out["VB_x_kN"], out["VB_y_kN"]) if v)
    return out


def design_header(b):
    """'design VB 145 / 161 kN (X / Y), W 2,419 kN, R 5 / 4.5 (X / Y)' (one value when both directions agree)."""
    def g(v, n):
        if n is None:                                       # R: 5, 4.5
            return "%g" % round(v, 3)
        return "{:,.0f}".format(v) if abs(v) >= 100 else "{:,.1f}".format(v)

    def pair(x, y, one, n, unit=""):
        if x is not None and y is not None:
            if abs(x - y) <= 1e-9 * max(abs(x), abs(y), 1.0):
                return "%s%s" % (g(x, n), unit)
            return "%s / %s%s (X / Y)" % (g(x, n), g(y, n), unit)
        return ("%s%s" % (g(one, n), unit)) if one is not None else "not recorded"
    return "design VB %s, W %s, R %s" % (pair(b.get("VB_x_kN"), b.get("VB_y_kN"), b.get("VB_kN"), 0, " kN"),
                                           ("%s kN" % g(b["W_kN"], 0)) if b.get("W_kN") else "not recorded",
                                           pair(b.get("R_x"), b.get("R_y"), b.get("R"), None))


def vmax_lower_bound(dd):
    """A pushover direction whose curve ended in a numerical stop: its Vmax is a lower bound, not a capacity (the same
    rule as scripts/build_site_index.py)."""
    cap = (dd or {}).get("capacity") or {}
    tail = cap.get("tail_status") or ((dd or {}).get("tail") or {}).get("status")
    return (tail == "lower_bound") or str((dd or {}).get("stop_reason") or "").startswith("solver")


def floor3(x):
    """3 decimals, rounded DOWN: a margin of 0.9997 must never read 1.000 (or 1.00) on a public page."""
    import math as _m
    return None if x is None else _m.floor(float(x) * 1000.0 + 1e-9) / 1000.0


def ceil3(x):
    """3 decimals, rounded UP: a demand ratio of 1.0004 must never read 1.000."""
    import math as _m
    return None if x is None else _m.ceil(float(x) * 1000.0 - 1e-9) / 1000.0


def ddm_headline(ddm):
    """NL-36 / first wave: the DDM figures the summaries and the site index publish -- gravity lambda_u (the headline:
    >= 1 means the collapse load exceeds the IS 800 factored load), the minimum phi_s x lambda_u (US/AU reliability
    calibration, information only), the solver failures (always stated), B-1.2 and the B-1.1 preconditions."""
    runs = ddm.get("runs") or []
    grav = [r for r in runs if r.get("kind") == "gravity"]
    gl = [r for r in grav if r.get("lambda_u") is not None]
    gov = min(gl, key=lambda r: r["lambda_u"]) if gl else None
    phis = [(r.get("check") or [None])[0] for r in runs if (r.get("check") or [None])[0] is not None]
    sf = [r for r in runs if r.get("status") == "SOLVER_FAILURE"]
    b12 = ddm.get("b12_check") or {}
    worst = None
    for c in b12.get("combos") or []:
        for g in c.get("groups") or []:
            if worst is None or (g.get("dc_max") or 0) > worst[0]:
                worst = (g.get("dc_max") or 0, g, c.get("combo"))
    b11 = ddm.get("b11_preconditions") or {}
    grav_nolimit = [r for r in grav if r.get("lambda_u") is None]
    phi_runs = [r for r in runs if (r.get("check") or [None])[0] is not None]
    phi_gov = min(phi_runs, key=lambda r: r["check"][0]) if phi_runs else None
    return dict(
        gravity_lambda_u=(floor3(gov["lambda_u"]) if gov else None), gravity_status=(gov or {}).get("status"),
        gravity_combo=(gov or {}).get("label"),
        gravity_without_limit=[dict(label=r.get("label"), status=r.get("status"), lambda_end=round(float(r.get("lambda_end") or 0), 3))
                               for r in grav_nolimit],
        min_phi_lambda=floor3(min(phis)) if phis else None,
        phi_lambda_note="phi_s x lambda_u: US/AU reliability calibration (not IS 800 / IS 875), information only",
        phi_combo=(phi_gov or {}).get("label"), phi=((phi_gov or {}).get("phi") or None),
        phi_lambda_u=(phi_gov or {}).get("lambda_u"),
        n_runs=len(runs), solver_failures=len(sf),
        runaway_steps=sum(1 for r in sf if r.get("runaway") or r.get("termination") == "runaway"),
        solver_failure_labels=[r.get("label") for r in sf],
        b12_ok=b12.get("ok"), b12_not_evaluated=b12.get("n_not_evaluated") or 0,
        b12_lambda1_not_reached=[c.get("combo") for c in b12.get("combos") or []
                                 if c.get("ok") is False and not c.get("reached_lambda_1")],
        b12_dc=(worst[0] if worst else None),
        b12_member=("%s %s" % (worst[1].get("role"), worst[1].get("section")) if worst else None),
        b12_combo=(worst[2] if worst else None),
        b11_sections_compact=b11.get("ok"),
        b11_lateral_restraint=(str(b11["lateral_restraint"]).replace("EOR statement", "design engineer's statement")
                               if b11.get("lateral_restraint") else None),      # results stored before the first wave
        imposed_load_basis=(ddm.get("options") or {}).get("imposed_load_basis"))


def build_india(job, out_name="four_analyses.html"):
    """India four-analyses sheet (D6/D7): elastic IS targets actually used, informative NL quantities, B-1.2 code
    check, and snl_summary.json recording the sha256 of every package it read (WP4.13 freshness gate)."""
    from snl import is800 as _ED
    _ED.use_job(job)                                  # the IS 800 edition of the HR package
    from nlrha import india_authority as IA
    po = _load_json(os.path.join(job, "pushover", "pushover_package.json"), {}) or {}
    nl = _load_json(os.path.join(job, "nlrha", "nlrha_package.json"), {}) or {}
    ddm = _load_json(os.path.join(job, "ddm_results.json"), {}) or {}
    db = design_basis(job)
    from .shed import shed_basis
    shed = shed_basis(job)
    W_sh = shed.get("W_kN") or db.get("W_kN")
    stmt = "IS 1893 (Part 1):2016 provides no acceptance criteria for nonlinear analysis; results are for information."
    summ = dict(jurisdiction="india", generated=datetime.datetime.now().isoformat(timespec="seconds"), statement=stmt,
                inputs_sha256=IA.summary_inputs(job), design=dict(Z=db["Z"], I=db["I"], R=db["R"], R_x=db["R_x"], R_y=db["R_y"],
                                                                  VB_kN=db["VB_kN"], VB_x_kN=db["VB_x_kN"], VB_y_kN=db["VB_y_kN"],
                                                                  W_kN=db["W_kN"], sources=db["sources"]),
                pushover=None, nlrha=None, ddm=None, verdict=None,
                shed=dict(shed=shed["shed"], basis=shed["basis"], W_kN=shed["W_kN"]))
    rows = []
    notes_rs = []
    notes = []                                            # second wave: sentences under the table (record set, phi_s, shed)
    from pushover import review as _RV
    review = _RV.directions_under_review(job)                # 2026-10 check fixes, finding 4: "under review"
    if po.get("directions"):
        p = {}
        for d, dd in po["directions"].items():
            p[d] = dict(T1=dd.get("T1"), Vmax_kN=(dd.get("capacity") or {}).get("Vmax_kN"),
                        Vmax_over_VB=(dd.get("capacity") or {}).get("Vmax_over_VB"),
                        Vmax_over_W=(dd.get("capacity") or {}).get("Vmax_over_W"),
                        stop=stop_reason_mm(dd.get("stop_reason")),
                        nsp={lv: dict(Sa=n.get("Sa"), Te=n.get("Te"), dt_mm=n.get("target_disp_mm"), reached=n.get("reached_target"))
                             for lv, n in (dd.get("nsp") or {}).items()},
                        response={lv: dict(V_over_VB=r.get("V_over_VB"), max_story_drift=r.get("max_story_drift"), census=r.get("census"))
                                  for lv, r in (dd.get("response") or {}).items()})
            for lv, n in (dd.get("nsp") or {}).items():
                r = (dd.get("response") or {}).get(lv) or {}
                if shed["shed"] and W_sh and r.get("base_shear_kN") is not None:      # second wave: V/W on sheds
                    vr = "V/W = %.3f" % (float(r["base_shear_kN"]) / W_sh)
                else:
                    vr = "V/VB = %s" % fmt(r.get("V_over_VB"))
                resp = "δt = %.1f mm; %s; max storey drift %.3f %%" % (n.get("target_disp_mm") or 0, vr, 100 * (r.get("max_story_drift") or 0))
                if n.get("reached_target") is False:          # check fixes, finding 1: never a curve-end value as a response
                    end = r.get("roof_disp_mm")
                    if end is None and (dd.get("capacity") or {}).get("u_end_in") is not None:
                        end = float(dd["capacity"]["u_end_in"]) * 25.4
                    resp = ("δt = %.1f mm: target NOT reached — the curve ended in a numerical stop %s, so the "
                            "values that follow are at the curve end, not at the target: %s; max storey drift %.3f %%"
                            % (n.get("target_disp_mm") or 0, ("at %.0f mm" % end) if end is not None else "before it", vr,
                               100 * (r.get("max_story_drift") or 0)))
                if d in review:
                    resp = "UNDER REVIEW (see the note below) — " + resp
                rows.append(("Pushover %s %s" % (d, lv), "Sa(Te=%.3f s) = %.3f g (elastic, no R)" % (n.get("Te") or 0, n.get("Sa") or 0),
                             resp))
        caps = [(d, dd.get("capacity") or {}) for d, dd in po["directions"].items()]
        from pushover import vmax_policy as _VP              # third wave, P10 / review M1: the headline up to δt,MCE
        hv = {}
        for d, dd in po["directions"].items():
            h = _VP.vmax_to_target(dd)
            if h is None and (dd.get("capacity") or {}).get("Vmax_kN") is not None:   # no IS-MCE target: whole curve
                c = dd["capacity"]
                h = dict(V_kN=c["Vmax_kN"], V_over_VB=c.get("Vmax_over_VB"), V_over_W=c.get("Vmax_over_W"),
                         lower_bound=vmax_lower_bound(dd), kind="peak", at_target=False, is_strength=True,
                         label="Vmax (whole curve)", qualifier="no IS-MCE target recorded", peak_analysed=None,
                         target_mm=None)
            if h is not None:
                hv[d] = h
                if d in p:
                    p[d]["headline_to_target"] = {k: v for k, v in h.items() if k != "basis"}
        if hv:
            lb = [d for d, h in hv.items() if h.get("lower_bound")]
            ge = lambda d: "≥ " if d in lb else ""             # "≥" only where the curve ended before δt still rising

            def ratios(base, key, fmt):
                vals = [(d, _VP.ratio_label(h, base), ge(d) + fmt % h[key]) for d, h in hv.items() if h.get(key) is not None]
                if not vals:
                    return None
                if len({lab for _, lab, _ in vals}) == 1:
                    return "%s = %s" % (vals[0][1], " / ".join(v for _, _, v in vals))
                return "; ".join("%s (%s) = %s" % (lab, d, v) for d, lab, v in vals)
            vw, vb = ratios("W", "V_over_W", "%.3f"), ratios("VB", "V_over_VB", "%.1f")
            capped = any(h.get("target_mm") is not None for h in hv.values())
            all_peak = all(h.get("kind") == "peak" for h in hv.values())
            label = ("Pushover strength Vmax%s" % (" up to the IS-MCE target" if capped else "")) if all_peak else \
                "Pushover headline up to the IS-MCE target"
            if all_peak:
                kinds = ""
            elif len({h["kind"] for h in hv.values()}) == 1:
                h0 = next(iter(hv.values()))
                kinds = "%s, %s (%s)" % (h0["label"], " / ".join(hv), h0["qualifier"])
            else:
                kinds = "; ".join("%s: %s (%s)" % (d, h["label"], h["qualifier"]) for d, h in hv.items())
            strength_w = all(h.get("is_strength") for h in hv.values())
            rows.append(("%s (%s)" % (label, " / ".join(hv)),
                         " / ".join("%s%.0f kN" % (ge(d), h["V_kN"]) for d, h in hv.items()),
                         "; ".join(x for x in (kinds, (("%s (strength coefficient)" if strength_w else "%s") % vw) if vw else None,
                                               None if shed["shed"] else vb) if x)
                         + ("; ≥ marks a lower bound (%s: the curve ended in a numerical stop before the IS-MCE target "
                            "while still rising, so the strength is at least this)" % ", ".join(lb) if lb else "")
                         + "".join("; %s: UNDER REVIEW (see the note below)" % d for d in hv if d in review)))
            if capped:
                notes.append(_VP.BASIS)
                for d, h in hv.items():
                    pt = _VP.peak_text(d, h) if (d not in review and h.get("peak_analysed")) else None
                    if pt:
                        notes.append("Pushover " + pt + ".")
            if shed["shed"]:
                notes.append("%s: VB, the R-reduced IS 1893 design base shear, is small for a light shed (%s), so V/VB is "
                             "large (%s) and is not a measure of the structure's reserve. V/W (W = %s kN, the IS 1893 "
                             "seismic weight) is shown instead." % (
                                 shed["basis"], "VB = %s kN" % " / ".join("%.1f" % v for v in (db.get("VB_x_kN"), db.get("VB_y_kN"))
                                                                         if v is not None) if (db.get("VB_x_kN") or db.get("VB_y_kN"))
                                 else ("VB = %.1f kN" % db["VB_kN"] if db.get("VB_kN") else "VB not recorded"), vb or "—",
                                 "{:,.0f}".format(W_sh) if W_sh else "?"))
        for d, dd in po["directions"].items():                # third wave, P10 / review M2: Te flags
            tf = _VP.te_flags(dd)
            tn = _VP.te_note(d, tf)
            if tn:
                notes.append(tn)
                if d in p:
                    p[d]["te_below_t1"] = any(f[3] == "below" for f in tf)
                    p[d]["te_far_above_t1"] = any(f[3] == "far_above" for f in tf)
        for d in sorted(review):
            notes.append(_RV.note_text(job, d))
        summ["pushover"] = p
        summ["pushover_review"] = {d: dict(summary=e.get("summary"), date=_RV.load(job).get("date"))
                                   for d, e in review.items()} or None
    if nl.get("levels"):
        summ["nlrha"] = nl["levels"]
        from nlrha import record_set as RSET
        lvp = {}
        for lv, info in nl["levels"].items():
            lp = _load_json(os.path.join(job, "nlrha", info.get("package") or os.path.join(lv, "nlrha_package.json")), {}) or {}
            g = _load_json(os.path.join(job, "nlrha", lv, "gm_scaling.json"), {}) or {}
            if g and not (lp.get("ground_motions") or {}).get("selected"):
                lp = dict(lp, ground_motions=g.get("gm") or {})
            lvp[lv] = lp
        for lv, d in nl["levels"].items():
            sf = d.get("scale_factors") or [0]
            bs = d.get("base_shear") or {}
            if shed["shed"] and W_sh and bs.get("mean_X_kN") is not None:                  # second wave: V/W on sheds
                vr = "mean V/W %.3f / %.3f (X / Y)" % (bs["mean_X_kN"] / W_sh, (bs.get("mean_Y_kN") or 0) / W_sh)
            else:
                vr = "mean V/VB %s" % fmt(bs.get("mean_over_VB"))
            rows.append(("NLRHA %s" % lv, "%s; %d record pairs (two horizontal components each), %d converged, SF %.3f–%.3f" % (
                d.get("target_label"), d.get("n_records") or 0, d.get("n_converged") or 0, min(sf), max(sf)),
                         "max mean drift %s %%; %s" % (fmt(100 * d["max_mean_drift"] if d.get("max_mean_drift") is not None else None, 3), vr)))
        at = RSET.analyses_text(RSET.suite_facts(lvp)) if any(lvp.values()) else None
        if at:
            rows.append(("NLRHA analyses", "record pairs × hazard levels", at))
        fx = RSET.facts_for_index(lvp) if any(lvp.values()) else {}
        if fx.get("record_set_full"):
            rows.append(("NLRHA record set", fx["record_set_full"], fx.get("record_set_note") or ""))
        summ["nlrha_record_set"] = fx or None
        notes_rs = RSET.disclosure(lvp) if any(lvp.values()) else []
    if ddm.get("runs") is not None:
        hd = ddm_headline(ddm)
        summ["ddm"] = dict(gravity_gate=(ddm.get("gravity_gate") or {}).get("summary"), gravity_gate_ok=(ddm.get("gravity_gate") or {}).get("ok"),
                           b12_ok=(ddm.get("b12_check") or {}).get("ok"), headline=hd,
                           runs=[dict(label=r.get("label"), status=r.get("status"), lambda_u=r.get("lambda_u"), lambda_end=r.get("lambda_end"),
                                      runaway=(r.get("runaway") or {}).get("criterion"))
                                 for r in ddm.get("runs") or []])
        rows.append(("DDM gravity λu (headline)", hd["gravity_combo"] or "—",
                     ("λu = %.3f (%s): %s" % (hd["gravity_lambda_u"], hd["gravity_status"],
                                             "the collapse load exceeds the IS 800 factored load" if hd["gravity_lambda_u"] >= 1.0
                                             else "BELOW the IS 800 factored load")) if hd["gravity_lambda_u"] is not None
                     else "no gravity limit point"))
        if hd["min_phi_lambda"] is not None:
            ph = hd.get("phi") or {}
            rows.append(("DDM min φs·λu (information)",
                         "φs = %s (%s): US/AU reliability calibration, not an IS 800 factor" % (
                             ("%.2f" % ph["phi_s"]) if ph.get("phi_s") is not None else "?", ph.get("cls") or "?"),
                         "%.3f (3 decimals, rounded down; %s; information only, no pass/fail)%s" % (
                             hd["min_phi_lambda"], hd.get("phi_combo") or "?",
                             ("" if hd["min_phi_lambda"] >= 1.0 else
                              " — below 1.0 only through φs (λu %.3f ≥ 1.0); see the note below" % floor3(hd["phi_lambda_u"])
                              if (hd.get("phi_lambda_u") or 0) >= 1.0 else " — λu itself is below 1.0; see the DDM rows"))))
            from steltic_ddm import phi_s as _PHI
            pn = _PHI.india_note(ph, hd.get("phi_lambda_u"), hd["min_phi_lambda"], html_=True)
            if pn:
                notes.append(pn)
        rows.append(("DDM solver failures", "sweeps that stopped numerically (not a structural limit)",
                     ("none" if not hd["solver_failures"] else "%d sweep%s%s: %s — not capacities; see the completeness gate above" % (
                         hd["solver_failures"], "" if hd["solver_failures"] == 1 else "s",
                         ((" (a numerical runaway)" if hd["solver_failures"] == 1 else ", %d of them a numerical runaway" % hd["runaway_steps"])
                          if hd["runaway_steps"] else ""),
                         "; ".join(hd["solver_failure_labels"][:6])))))
        if hd.get("imposed_load_basis"):
            rows.append(("DDM imposed-load basis", "IS 875 (Part 2) 3.2.1", hd["imposed_load_basis"]))
        for r in ddm.get("runs") or []:               # check fixes, finding 14: 3 decimals rounded DOWN, as the headline
            ra = (r.get("runaway") or {}).get("criterion")
            rows.append(("DDM %s" % r.get("label"), r.get("status") or "?",
                         ("λu = %.3f" % floor3(r["lambda_u"])) if r.get("lambda_u") is not None else (
                             "SOLVER_FAILURE: numerical runaway (%s); λ reached %.3f, not a capacity" % (
                                 str(ra).replace("lambda ", "λ "), floor3(r.get("lambda_end") or 0)) if ra else
                             "%s (λ reached %.3f%s)" % (r.get("status") or "NO_LIMIT_POINT", floor3(r.get("lambda_end") or 0),
                                                        ", not a capacity" if r.get("status") == "SOLVER_FAILURE" else ""))))
        b12 = ddm.get("b12_check") or {}
        rows.append(("%s B-1.2 section check at λ = 1" % _ED.label(), "code check (members; connections not checked)",
                     "satisfied" if b12.get("ok") else (
                         "not evaluated for %d combination(s) (numerical stop before λ = 1); no evaluated combination fails"
                         % (b12.get("n_not_evaluated") or 0) if b12.get("ok") is None and b12 else
                         ("NOT satisfied: %s %.3f (%s)" % (str(hd["b12_member"]).replace("_", " "), ceil3(hd["b12_dc"] or 0), hd["b12_combo"])
                          if hd["b12_dc"] else "NOT satisfied / not run"))))
        rows.append(("%s B-1.1 scope" % _ED.label(), "compact sections, full lateral restraint (information only: "
                     "never a precondition of the optional DDM -- owner ruling)",
                     "sections %s; full lateral restraint: %s" % (
                         "all plastic / compact" if hd["b11_sections_compact"] else "NOT all plastic / compact (outside B-1.1 scope, information only)",
                         hd["b11_lateral_restraint"] or "not checked")))
    # check fixes, finding 3: the completeness gate and its reason in plain words on the page itself. The gate needs the
    # fresh summary (it checks the package hashes the summary recorded), so the summary is written first, then the gate,
    # then the page.
    summ["notes"] = notes
    json.dump(summ, open(os.path.join(job, "snl_summary.json"), "w"), indent=1, default=str)
    gr = None
    try:
        IA.write_complete_gate(job)
        from .gate_reason import gate_reason
        gr = gate_reason(job)
        summ["gate"] = gr["status"]
        summ["gate_reason"] = dict(label=gr["label"], text=gr["text"])
    except Exception:                                   # noqa: BLE001 -- never lose the sheet over the gate text
        pass
    H = ["<!doctype html><meta charset='utf-8'><title>Four analyses (IS)</title><style>body{font-family:Georgia,serif;max-width:1000px;margin:24px auto;padding:0 16px}"
         "table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #bbb;padding:4px 6px;text-align:left}.s{background:#fff4d6;padding:8px 12px;font-weight:bold}"
         ".g{border-left:5px solid #888;background:#f4f4f4;padding:8px 12px;margin:10px 0}.g.partial,.g.complete_with_capacity_shortfall{border-color:#b3261e}"
         ".g.complete_with_solver_stops{border-color:#b8860b}.g.complete{border-color:#2e7d32}</style>",
         "<h1>%s — linear design + pushover + NLRHA + advanced analysis</h1>" % html.escape(os.path.basename(os.path.abspath(job))),
         "<p>IS 1893 (Part 1):2016 + Amd 1–2 · %s · %s (linear design only)</p>" % (_ED.label(), html.escape(design_header(db))),
         "<div class='s'>%s</div>" % stmt]
    if gr:
        H.append("<div class='g %s' id='completeness'><b>Completeness gate: %s.</b> %s</div>" % (
            html.escape(str(gr["status"] or "")), html.escape(gr["label"]), html.escape(gr["text"])))
    H += ["<p>NL targets used: IS 1893 elastic spectrum — DBE = (Z/2)·I·Sa/g, MCE = Z·I·Sa/g (no R).</p>",
          "<table><tr><th>analysis</th><th>demand</th><th>response (information)</th></tr>"]
    from .public_text import scrub                     # check fixes: stored strings may still carry ticket ids / 'EOR'
    H += ["<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % tuple(html.escape(scrub(str(x))) for x in r) for r in rows]
    H.append("</table>")
    if notes:
        H.append("<h2>Notes</h2><ul>%s</ul>" % "".join("<li>%s</li>" % html.escape(scrub(x)) for x in notes))
    if nl.get("levels") and notes_rs:
        H.append("<h2 id='record-set'>Ground-motion record set (NLRHA)</h2><ul>%s</ul>" % "".join(
            "<li>%s</li>" % html.escape(x) for x in notes_rs))
    # check fixes, finding 5: the package fingerprints stay in snl_summary.json (the gate's freshness check), not on the page
    from .public_text import words_html                # third wave (P10): no role keys or solver tokens on the page
    open(os.path.join(job, out_name), "w", encoding="utf-8").write(words_html("\n".join(H)))
    json.dump(summ, open(os.path.join(job, "snl_summary.json"), "w"), indent=1, default=str)
    return os.path.join(job, out_name)


def build(job, out_name="four_analyses.html", title=None):
    if _is_india_job(job):
        return build_india(job, out_name)
    job = os.path.abspath(job)
    st = steltic_facts(job)
    po = _load_json(os.path.join(job, "pushover", "pushover_package.json"))
    nl = _load_json(os.path.join(job, "nlrha", "nlrha_package.json"))
    dd = _load_json(os.path.join(job, "ddm_results.json"))
    prm = _load_json(os.path.join(job, "pushover", "hinge_params_used.json"), {})
    name = st["building"]
    basis = (po or nl or {}).get("basis", {})
    rc = (nl or {}).get("limits", {}).get("risk_category") or ("IV" if (basis.get("Ie") or 1.0) >= 1.5 else ("III" if (basis.get("Ie") or 1.0) >= 1.25 else "I_II"))
    date = datetime.date.today().isoformat()
    summary = dict(building=name, date=date, risk_category=rc, basis=basis, steltic={}, pushover={}, nlrha={}, ddm={})

    # ---------------- Steltic tile
    if st["dc_max"]:
        dcm = st["dc_max"]; sec = dcm["inputs"].get("section", "")
        st_v = f"D/C {dcm['DC']:.2f}"; st_vl = f"governing member {dcm['id']} ({sec}), {dcm['inputs'].get('governing_combo', '')}"
    else:
        st_v, st_vl = "—", "calc_package.json has no D/C values"
    drift_max_st = max(max(st["drift_X"] or [0]), max(st["drift_Y"] or [0])) if st["drift_X"] else None
    st_foot = []
    if st["V_kip"]: st_foot.append(f"Design base shear V = {st['V_kip']:,.0f} kip (C<sub>s</sub> {st['Cs']:.4f}, W = {st['W_kip']:,.0f} kip)")
    if st["wind_X"]: st_foot.append(f"wind base shear {st['wind_X']:,.0f} / {st['wind_Y']:,.0f} kip")
    if drift_max_st is not None: st_foot.append(f"design drift C<sub>d</sub>δ<sub>e</sub>/I<sub>e</sub> up to {drift_max_st:.2f}% vs the {st['drift_limit_pct']:.2f}% limit")
    if st["members"]: st_foot.append(f"{len(st['members'])} member groups checked, all with cited AISC 360/341 clauses")
    summary["steltic"] = dict(dc_max=st["dc_max"]["DC"] if st["dc_max"] else None, drift_max_pct=drift_max_st, drift_limit_pct=st["drift_limit_pct"], V_kip=st["V_kip"], W_kip=st["W_kip"])

    # ---------------- Pushover
    if po:
        dirs = po["directions"]; lv1, lv2 = RC_BPON[rc]
        def wd(d, lvl, key): return d["acceptance"].get(lvl, {}).get("worst_DC", {}).get(key)
        om = " / ".join(fmt(d["p695"].get("Omega"), 1) for d in dirs.values())
        vmx = " / ".join(f"{d['p695']['Vmax_kip']:,.0f}" for d in dirs.values())
        dt2 = " / ".join(f"{d['nsp']['BSE-2N']['target_disp_in']:.1f}" for d in dirs.values())
        bpon1 = " / ".join(fmt(wd(d, "BSE-1N", lv1)) for d in dirs.values()); bpon2 = " / ".join(fmt(wd(d, "BSE-2N", lv2)) for d in dirs.values())
        bpon_ok = all((wd(d, "BSE-1N", lv1) or 0) <= 1.0 and (wd(d, "BSE-2N", lv2) or 0) <= 1.0 for d in dirs.values())
        nsp_ok = all(n.get("nsp_permitted", True) for d in dirs.values() for n in d["nsp"].values())
        tails = {k: d.get("tail", {}).get("status", "") for k, d in dirs.items()}
        stats = po.get("hinge_stats", {})
        po_v = f"Ω {om}"; po_vl = f"V<sub>max</sub> {vmx} kip vs V = {fmt(po['basis'].get('V_design_kip'), 0)} kip ({' / '.join(dirs)})"
        po_foot = (f"BPON for Risk Category {rc.replace('_', '/')}: {lv1} at BSE-1N D/C {bpon1}; {lv2} at BSE-2N D/C {bpon2} — {'both pass' if bpon_ok else 'NOT satisfied'}. "
                   f"δ<sub>t</sub> BSE-2N {dt2} in. NSP {'permitted' if nsp_ok else 'NOT permitted (μstrength > μmax) — NDP required'}; "
                   f"hinges: {stats.get('col', 0)} column, {stats.get('beam', 0)} beam, {stats.get('brace_nonlinear', 0)} brace; descending branch {', '.join(f'{k} {v}' for k, v in tails.items())}. "
                   f"Component parameters {'verified' if po.get('params_verified') else 'UNVERIFIED placeholders'}.")
        summary["pushover"] = dict(Omega={k: d["p695"].get("Omega") for k, d in dirs.items()}, Vmax={k: d["p695"]["Vmax_kip"] for k, d in dirs.items()},
                                   target_disp_BSE2N={k: d["nsp"]["BSE-2N"]["target_disp_in"] for k, d in dirs.items()}, bpon_levels=[lv1, lv2], bpon_ok=bpon_ok, nsp_permitted=nsp_ok,
                                   max_story_drift_BSE2N={k: d["acceptance"]["BSE-2N"]["max_story_drift"] for k, d in dirs.items()}, tail=tails, params_verified=po.get("params_verified"))
    else:
        po_v, po_vl, po_foot = "not run", "", "pushover/pushover_package.json not found in the job folder."

    # ---------------- NLRHA
    if nl:
        V = nl["verdict"]; L = nl["limits"]; recs = nl["per_record"]; story = nl["story"]
        ok_recs = [r for r in recs if not r["unacceptable"]] or recs
        mean_X = [100 * s["mean_X"] for s in story]; mean_Y = [100 * s["mean_Y"] for s in story]; max_X = [100 * (s["max_X"] or 0) for s in story]; max_Y = [100 * (s["max_Y"] or 0) for s in story]
        roof_mean = [sum(r["peak_roof_in"][i] for r in ok_recs) / len(ok_recs) for i in (0, 1)]
        dg = nl["deformation_groups"]; worst_def = max(dg, key=lambda g: g["DC_CP"]) if dg else None
        fc = nl["force_controlled_columns"]; worst_fc = max(fc, key=lambda c: c["DC"]) if fc else None
        sfs = [r["sf"] for r in nl["ground_motions"]["selected"]]
        nl_verdict = "ACCEPTABLE" if V["overall"] else "NOT ACCEPTABLE"
        nl_v = nl_verdict; nl_vl = f"{V['n_unacceptable']} unacceptable of {V['n_records']} (allowed {V['unacceptable_allowed']}) · mean drift {pct(V['mean_drift_max'])} vs {pct(L['mean_limit'])}"
        damp = nl["ch16"].get("damping", {})
        nl_foot = (f"{V['n_records']} pairs scaled to MCE<sub>R</sub> (SF {min(sfs):.2f}–{max(sfs):.2f}), {damp.get('integrator', 'newmark').upper()} dt {damp.get('dt_s', 0.02)} s, ξ {100*damp.get('xi_used', 0.025):.1f}%. "
                   f"Record peak drifts {100*min(r['peak_drift'] for r in ok_recs):.2f}–{100*max(r['peak_drift'] for r in ok_recs):.2f}%. "
                   + (f"Deformation-controlled CP D/C {worst_def['DC_CP']:.2f} ({worst_def['kind']} {worst_def['section']}); " if worst_def else "")
                   + (f"force-controlled columns D/C {worst_fc['DC']:.2f}. " if worst_fc else "")
                   + f"Risk Category {rc.replace('_', '/')} rules (Table 12.12-1 row {L.get('table_12_12_1', 0.02):.3f}).")
        summary["nlrha"] = dict(verdict=nl_verdict, n_records=V["n_records"], n_unacceptable=V["n_unacceptable"], mean_drift_max=V["mean_drift_max"], mean_limit=L["mean_limit"],
                                roof_mean_in=roof_mean, worst_DC_CP=(worst_def["DC_CP"] if worst_def else None), worst_DC_force_controlled=(worst_fc["DC"] if worst_fc else None), retried=[r["label"] for r in recs if r.get("retry")])
    else:
        nl_v, nl_vl, nl_foot = "not run", "", "nlrha/nlrha_package.json not found in the job folder."
        mean_X = mean_Y = max_X = max_Y = None; roof_mean = None

    # ---------------- DDM
    if dd:
        runs = dd["runs"]; checked = [r for r in runs if r["check"] and r["check"][0] is not None]
        gov = min(checked, key=lambda r: r["check"][0]) if checked else min(runs, key=lambda r: r["lambda_u"])
        n_pass = sum(1 for r in checked if r["check"][1] == "PASS")
        gate = dd.get("gate", {})
        dd_v = f"φ<sub>s</sub>λ<sub>u</sub> {fmt(gov['check'][0])}" if checked else f"λ<sub>u</sub> {gov['lambda_u']:.2f}"
        dd_vl = f"governing: {html.escape(gov['label'])}, λ<sub>u</sub> = {gov['lambda_u']:.2f}" + (f", φ<sub>s</sub> = {fmt(gov['phi'].get('phi_s'))} ({gov['phi'].get('cls')}{', ' + gov['phi']['status'] if gov['phi'].get('status') else ''})" if checked else "")
        seis_na = [r for r in runs if r["check"] and r["check"][1] == "n/a"]
        dd_foot = (f"{n_pass} of {len(checked)} checked combinations pass" + (f"; {len(seis_na)} seismic cases reported without φ<sub>s</sub> (R &gt; 3, outside the calibrations)" if seis_na else "") + ". "
                   + f"Governing mechanism: {html.escape(gov['cls']['mechanism'][:120])}. Transfer gate {'passed' if gate.get('ok') else 'FAILED'} (worst {max(abs(r['ratio']-1) for r in gate.get('rows', [{'ratio': 1}]))*100:.1f}%).")
        summary["ddm"] = dict(governing=gov["label"], lambda_u=gov["lambda_u"], phi_lambda=gov["check"][0] if gov["check"] else None, n_pass=n_pass, n_checked=len(checked), gate_ok=gate.get("ok"))
    else:
        dd_v, dd_vl, dd_foot = "not run", "", "ddm_results.json not found in the job folder."

    # ---------------- quantities table
    def row(q, a, b, c, d, reading): return f'<tr><td>{q}</td><td class="num">{a}</td><td class="num">{b}</td><td class="num">{c}</td><td class="num">{d}</td><td>{reading}</td></tr>'
    Q = []
    T_st = None
    t_rep = _text(os.path.join(job, "report.html")); m = re.search(r"Mode T \(s\) mX % ΣmX % mY % ΣmY % 1 ([\d.]+) [\d.]+ [\d.]+ [\d.]+ [\d.]+ 2 ([\d.]+)", t_rep)
    if m: T_st = f"{float(m.group(2)):.2f} / {float(m.group(1)):.2f} (modes 2 / 1)"
    Q.append(row("Fundamental periods (s)", T_st or "—", (" / ".join(f"{d['T1']:.2f}" for d in po["directions"].values()) if po else "—"), (f"{nl['modal']['T1x']:.2f} / {nl['modal']['T1y']:.2f}" if nl else "—"),
                 (f"gate {'ok' if dd.get('gate', {}).get('ok') else 'FAIL'}" if dd else "—"), "Independent model builds of the same package; the hinge model is the design model with springs added."))
    if st["V_kip"]:
        Q.append(row("Design lateral force (kip)", f"{st['V_kip']:,.0f} seismic" + (f" · {st['wind_X']:,.0f} / {st['wind_Y']:,.0f} wind" if st["wind_X"] else ""),
                     (" / ".join(f"V<sub>y</sub> {d['nsp']['BSE-2N']['Vy']:,.0f}" for d in po["directions"].values()) if po else "—"), "—", "λ = 1.0 on each combination" if dd else "—",
                     ("Effective yield strength is " + " / ".join(f"{d['nsp']['BSE-2N']['Vy']/st['V_kip']:.1f}" for d in po["directions"].values()) + " × the R-reduced design shear.") if po else ""))
    if po:
        Q.append(row("System strength / overstrength", f"Ω<sub>0</sub> = {fmt(po['basis'].get('Om0'), 1)}", f"V<sub>max</sub> {vmx} kip · Ω {om}", "—",
                     (f"λ<sub>u</sub> {min(r['lambda_u'] for r in dd['runs'] if r['kind'] != 'gravity'):.2f}–{max(r['lambda_u'] for r in dd['runs'] if r['kind'] != 'gravity'):.2f} (lateral cases)" if dd and any(r['kind'] != 'gravity' for r in dd['runs']) else "—"),
                     "Ω is measured at the system level without R, Ω<sub>0</sub> or C<sub>d</sub>. The DDM λ<sub>u</sub> of a lateral case scales gravity with the lateral pattern and is not an overstrength."))
        dt_row = " / ".join(f"{d['nsp']['BSE-2N']['target_disp_in']:.1f}" for d in po["directions"].values())
        nl_roof = (f"mean {roof_mean[0]:.1f} / {roof_mean[1]:.1f}" if nl else "—")
        rd = ""
        if nl and len(po["directions"]) == 2:
            devs = [(d["nsp"]["BSE-2N"]["target_disp_in"] - roof_mean[i]) / roof_mean[i] * 100 for i, d in enumerate(po["directions"].values())]
            rd = "The coefficient-method δ<sub>t</sub> sits " + " and ".join(f"{abs(v):.0f}% {'above' if v > 0 else 'below'}" for v in devs) + " the record mean (X, Y); the suite adds the record-to-record scatter."
        Q.append(row("MCE<sub>R</sub>-level roof displacement (in)", "—", f"δ<sub>t</sub> {dt_row}", nl_roof, "—", rd))
    if st["drift_X"] or po or nl:
        Q.append(row("Max storey drift", (f"design {max(st['drift_X']):.2f}% / {max(st['drift_Y']):.2f}% (DE, C<sub>d</sub>δ<sub>e</sub>/I<sub>e</sub>)" if st["drift_X"] else "—"),
                     (" / ".join(f"{100*d['acceptance']['BSE-2N']['max_story_drift']:.2f}%" for d in po["directions"].values()) + " at δ<sub>t</sub> BSE-2N" if po else "—"),
                     (f"mean {max(mean_X):.2f}% / {max(mean_Y):.2f}% (peaks {max(max_X):.2f}% / {max(max_Y):.2f}%)" if nl else "—"), "—",
                     (f"Chapter 16 mean limit {pct(nl['limits']['mean_limit'])} for Risk Category {rc.replace('_','/')}" + (f"; ASCE 7 design limit {st['drift_limit_pct']:.2f}%." if st["drift_limit_pct"] else ".") if nl else "")))
    if nl:
        Q.append(row("Deformation-controlled components", "—", (" / ".join(f"CP D/C {fmt(d['acceptance']['BSE-2N']['worst_DC'].get('CP'))}" for d in po["directions"].values()) if po else "—"),
                     f"mean CP D/C {worst_def['DC_CP']:.2f} · valid-range {worst_def['DC_valid']:.2f}" if worst_def else "—", "—", "Both nonlinear seismic methods use the same hinge and brace backbones; NLRHA checks the mean of the record peaks per group (16.4.2.2)."))
        Q.append(row("Force-controlled columns", (f"D/C ≤ {max(x['DC'] for x in st['members'] if 'col' in x['id']):.2f}" if any('col' in x['id'] for x in st['members']) else "—"), "P<sub>G</sub>/P<sub>ye</sub> screened (> 0.6 → force-controlled)",
                     f"D/C {worst_fc['DC']:.2f} ({worst_fc['section']})" if worst_fc else "—", (f"λ<sub>u</sub> {summary['ddm']['lambda_u']:.2f} ({html.escape(summary['ddm']['governing'])})" if dd else "—"), "Chapter 16 Eq. 16.4-1 with γ = 1.3 on the mean column axial demand; the DDM asks the gravity-system question directly."))
    Q.append(row("Component parameters", "AISC 360/341 cited per member", ("verified · " + html.escape(str(prm.get("source", ""))[:90])) if po and po.get("params_verified") else ("UNVERIFIED placeholders" if po else "—"),
                 ("same file" if nl else "—"), (f"φ<sub>s</sub> {gov['phi'].get('status', '')}" if dd and checked else "—"), "Parameters live with the job outputs (pushover/hinge_params_used.json); the bots query the standards through Query file manager."))

    # ---------------- figures
    figs = []
    if po:
        figs.append(f"<figure>{svg_curves(po, st['V_kip'] or po['basis'].get('V_design_kip'))}<figcaption>Capacity curves with the ASCE 41 target displacements and the R-reduced design base shear.</figcaption></figure>")
    if po or nl or st["drift_X"]:
        # direction with the larger NLRHA mean drift (else pushover, else Y)
        dirn = "Y"
        if nl: dirn = "X" if max(mean_X) > max(mean_Y) else "Y"
        elif po: dirn = max(po["directions"], key=lambda k: po["directions"][k]["acceptance"]["BSE-2N"]["max_story_drift"])
        stp = (st["drift_X"] if dirn == "X" else st["drift_Y"]) if st["drift_X"] else None
        pop = [100 * x["drift_ratio"] for x in po["directions"][dirn]["acceptance"]["BSE-2N"]["story_drifts"]] if po and dirn in po["directions"] else None
        figs.append(f"<figure>{svg_drifts(stp, pop, (mean_X if dirn == 'X' else mean_Y) if nl else None, (max_X if dirn == 'X' else max_Y) if nl else None, 100*nl['limits']['mean_limit'] if nl else None, st['drift_limit_pct'], dirn)}"
                    f"<figcaption>Storey drift profiles, direction {dirn}: design drift, pushover at δ<sub>t</sub> BSE-2N, Chapter 16 suite mean and record maximum, with the ASCE 7 design limit and the Chapter 16 mean limit.</figcaption></figure>")
    if dd:
        grav = [r for r in dd["runs"] if r["kind"] == "gravity"]; lat = [r for r in dd["runs"] if r["kind"] != "gravity"]
        sel = []
        if grav: sel.append((min(grav, key=lambda r: r["lambda_u"]), "var(--gold)", "gravity"))
        for kind, col in (("seismic", "var(--hot)"), ("wind", "var(--steel)")):
            c = [r for r in lat if r["kind"] == kind]
            if c: sel.append((min(c, key=lambda r: r["lambda_u"]), col, kind))
        figs.append(f"<figure>{svg_lambda(sel)}<figcaption>λ–Δ curves of the governing gravity, seismic and wind combinations (peak marked). Proportional λ scales gravity with the lateral pattern.</figcaption></figure>")

    # ---------------- detail tables
    det = []
    if nl:
        det.append(f"<h3>Chapter 16 records (period range {nl['ground_motions']['T_lower']:.2f}–{nl['ground_motions']['T_upper']:.2f} s, suite mean / target ≥ {nl['ground_motions']['min_ratio_in_range']:.3f})</h3><div class=\"tbl\"><table><tr><th>Record</th><th class=\"num\">SF</th><th class=\"num\">peak storey drift</th><th class=\"num\">peak roof X / Y (in)</th><th class=\"num\">residual</th><th>16.4.1.1</th></tr>")
        for r in recs:
            s_ = ("acceptable" if not r["unacceptable"] else pill("warn", "unacceptable") + " " + html.escape("; ".join(r["flags"]))) + (' <span class="k">retried at a finer step</span>' if r.get("retry") else "")
            roofs = (f"{r['peak_roof_in'][0]:.1f} / {r['peak_roof_in'][1]:.1f}") if r["peak_roof_in"] else "—"
            det.append(f'<tr><td>{html.escape(r["label"])}</td><td class="num">{r["sf"]:.2f}</td><td class="num">{pct(r["peak_drift"]) if r["converged"] else "—"}</td><td class="num">{roofs}</td><td class="num">{pct(r["residual"]) if r["residual"] is not None else "—"}</td><td>{s_}</td></tr>')
        det.append("</table></div>")
        det.append('<h3>Element checks (16.4.2) — worst groups</h3><div class="tbl"><table><tr><th>Group</th><th class="num">mean peak deformation</th><th class="num">CP</th><th class="num">D/C CP</th><th class="num">D/C b</th></tr>')
        for g in sorted(dg, key=lambda g: -g["DC_CP"])[:8]:
            if g["kind"] == "brace":
                det.append(f'<tr><td>brace · {g["section"]} · z = {g["z_in"]:.0f} in ({g["n"]})</td><td class="num">{g["Qu_comp_in"]:.3f} / {g["Qu_tens_in"]:.3f} in (c / t)</td><td class="num">{g["CP_comp"]:.3f} / {g["CP_tens"]:.3f}</td><td class="num">{g["DC_CP"]:.2f}</td><td class="num">{g["DC_valid"]:.2f}</td></tr>')
            else:
                det.append(f'<tr><td>{g["kind"]} · {g["section"]} · z = {g["z_in"]:.0f} in ({g["n"]})</td><td class="num">{g["Qu_rad"]:.4f} rad</td><td class="num">{g["CP"]:.4f}</td><td class="num">{g["DC_CP"]:.2f}</td><td class="num">{g["DC_valid"]:.2f}</td></tr>')
        det.append("</table></div>")
    if dd:
        det.append('<h3>DDM sweeps</h3><div class="tbl"><table><tr><th>Combination</th><th>kind</th><th class="num">λ<sub>u</sub></th><th class="num">first yield λ</th><th class="num">φ<sub>s</sub> class</th><th class="num">φ<sub>s</sub>λ<sub>u</sub></th><th>mechanism at the peak</th></tr>')
        for r in dd["runs"]:
            chk = r["check"] or (None, "n/a"); ph = r["phi"]
            det.append(f'<tr><td>{html.escape(r["label"])}</td><td>{r["kind"]}</td><td class="num">{r["lambda_u"]:.2f}</td><td class="num">{fmt(r.get("first_yield"))}</td><td class="num">{ph.get("cls")} · {fmt(ph.get("phi_s"))}</td><td class="num">{fmt(chk[0])} {chk[1]}</td><td>{html.escape(r["cls"]["mechanism"][:95])}</td></tr>')
        det.append("</table></div>")

    # ---------------- disclosures (from the tool outputs)
    disc = []
    if po:
        pcr = (po.get("numerics") or {}).get("post_cap_ratio")
        if pcr and pcr > 0.2: disc.append(f"Pushover / NLRHA hinge backbones: post-capping descent spread over {pcr:.2f}a (tail-protocol rung 3, default 0.15a).")
        for k, v in tails.items():
            if v and v != "captured": disc.append(f"Push {k}: descending branch {v} — δ<sub>u</sub> and μ<sub>T</sub> are lower bounds.")
        if not po.get("params_verified"): disc.append("Pushover / NLRHA component parameters are UNVERIFIED placeholders (red banner in both reports).")
    if nl:
        d_ = nl["ch16"].get("damping", {})
        disc.append(f"Chapter 16 integration: {d_.get('integrator', 'newmark').upper()}, dt {d_.get('dt_s', 0.02)} s, ξ {100*d_.get('xi_used', 0.025):.1f}%; cyclic deterioration Λ = 0 (16.3.1 open item).")
        for r in recs:
            if r.get("retry"): disc.append(f"Record {html.escape(r['label'])}: re-run at a finer time step after non-convergence ({'converged' if r['converged'] else 'still non-converged'}).")
    if dd:
        provs = sorted({r["phi"].get("status", "") for r in dd["runs"] if r["phi"].get("phi_s") is not None})
        disc.append("DDM φ<sub>s</sub> classes used: " + ", ".join(f"{r['phi']['cls']} = {fmt(r['phi']['phi_s'])} ({r['phi'].get('status', '')})" for r in {r['phi']['cls']: r for r in dd['runs'] if r['phi'].get('phi_s') is not None}.values()) + ".")

    css = open(os.path.join(_HERE, "four_analyses.css"), encoding="utf-8").read()
    title = title or f"{name} Four Analyses"
    sys_ = basis.get("system") or (st["capacity_design"].get("system") if isinstance(st["capacity_design"], dict) else "") or ""
    hn = None
    if nl and nl["basis"].get("heights_in"): hn = sum(nl["basis"]["heights_in"]) / 12
    elif po and po.get("gravity"): hn = po["gravity"][-1]["z_in"] / 12
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(title)}</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Condensed:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500&family=Source+Serif+4:ital,opsz,wght@0,8..60,400;0,8..60,600;1,8..60,400&display=swap">
<style>{css}</style></head><body>
<div class="wrap">
<header class="tb">
  <div class="main">
    <div class="eyebrow">Steltic_nonlinear · {html.escape(name)} · four solution packages</div>
    <h1>{html.escape(name)}: the design package and its three nonlinear checks, side by side</h1>
    <p class="lede">The Steltic member design (AISC 360/341 LRFD) and the three SNL analyses run on the same package — the Pushover Analyst (ASCE 41-23 NSP with AISC 342-22 component parameters), the Non Linear Dynamic analysis (ASCE 7-22 Chapter 16) and the DDM system-capacity analysis (GMNIA). Every number on this sheet is read from the package files; the readings are rule-based. The engineering narrative that interprets them is the SNL bot's, delivered with this sheet.</p>
  </div>
  <div class="meta">
    <div>Building</div><div>{html.escape(name)}{f' · h<sub>n</sub> = {hn:.0f} ft' if hn else ''}{f' · W = {basis["W_kip"]:,.0f} kip' if basis.get('W_kip') else ''}</div>
    <div>System</div><div>{html.escape(str(sys_))} · R {fmt(basis.get('R'), 1)} · C<sub>d</sub> {fmt(basis.get('Cd'), 1)} · Ω<sub>0</sub> {fmt(basis.get('Om0'), 1)}</div>
    <div>Site / RC</div><div>S<sub>DS</sub> {fmt(basis.get('SDS'))} g · S<sub>D1</sub> {fmt(basis.get('SD1'))} g · Risk Category {rc.replace('_', '/')} · I<sub>e</sub> {fmt(basis.get('Ie'), 2)}</div>
    <div>Packages</div><div>report.html · pushover/ · nlrha/ · ddm_report.html · steltic_viewer_bundle.html</div>
    <div>Date</div><div>{date} · not for construction</div>
  </div>
</header>

<section class="sheet">
  <div class="sheet-head"><h2>Four verdicts on the same steel</h2><span class="no">SHEET 1</span></div>
  <div class="tiles">
    <div class="tile"><div class="who">Steltic</div><div class="what">AISC 360/341-22 LRFD · ASCE 7-22 Ch. 12</div><div class="v">{st_v}</div><div class="vl">{st_vl}</div><div class="foot">{'. '.join(st_foot)}.</div></div>
    <div class="tile po"><div class="who">Pushover Analyst</div><div class="what">ASCE 41-23 NSP · AISC 342-22</div><div class="v">{po_v}</div><div class="vl">{po_vl}</div><div class="foot">{po_foot}</div></div>
    <div class="tile nl"><div class="who">Non Linear Dynamic</div><div class="what">ASCE 7-22 Chapter 16 NLRHA</div><div class="v">{nl_v}</div><div class="vl">{nl_vl}</div><div class="foot">{nl_foot}</div></div>
    <div class="tile ddm"><div class="who">DDM (GMNIA)</div><div class="what">system capacity · φ<sub>s</sub>λ<sub>u</sub> ≥ 1</div><div class="v">{dd_v}</div><div class="vl">{dd_vl}</div><div class="foot">{dd_foot}</div></div>
  </div>
</section>

<section class="sheet">
  <div class="sheet-head"><h2>What each package answers</h2><span class="no">SHEET 2</span></div>
  <div class="tbl"><table>
    <tr><th></th><th>Steltic {pill('st','design')}</th><th>Pushover {pill('po','NSP')}</th><th>NLRHA {pill('nl','Ch. 16')}</th><th>DDM {pill('ddm','GMNIA')}</th></tr>
    <tr><td>Question</td><td>Does every member and connection have LRFD strength for every ASCE 7 combination, and does the R-reduced, C<sub>d</sub>-amplified drift meet Table 12.12-1?</td><td>Which mechanism forms, how strong is the system, and does the deformation at the ASCE 41 target displacement satisfy the BPON levels for the Risk Category ({RC_BPON_NOTE[rc]})?</td><td>Under ≥ 11 MCE<sub>R</sub> pairs, are mean storey drifts within 2 × Table 12.12-1, are the responses acceptable, and are elements within their deformation / force limits?</td><td>By how much can each factored combination be scaled before the imperfect, residual-stressed structure loses stability?</td></tr>
    <tr><td>Demand</td><td>Elastic P-Δ analysis, R-reduced seismic, factored wind; the full §2.3 combination set</td><td>First-mode push; δ<sub>t</sub> = C<sub>0</sub>C<sub>1</sub>C<sub>2</sub>S<sub>a</sub>T<sub>e</sub>²/4π² (ASCE 41-23 Eq. 7-29); BSE-2N = MCE<sub>R</sub></td><td>Recorded pairs, both components, RotD100-scaled to 1.5 × the design spectrum, ±10% orientation balance</td><td>The same combinations applied proportionally with a load factor λ</td></tr>
    <tr><td>Capacity</td><td>AISC 360 φR<sub>n</sub>; AISC 341 capacity design; AISC 358 connections</td><td>Concentrated hinges (AISC 342-22 Ch. C tables) and phenomenological braces; F<sub>ye</sub> = R<sub>y</sub>F<sub>y</sub></td><td>Same hinge/brace model; CP and valid range b per group; force-controlled columns by Eq. 16.4-1, γ = 1.3</td><td>Fibre sections with residual stresses, L/1000 bows, H/500 out-of-plumb; peak of the λ–Δ curve</td></tr>
    <tr><td>Uses R, Ω<sub>0</sub>, C<sub>d</sub>?</td><td>Yes</td><td>No — reports Ω and μ<sub>T</sub></td><td>No — direct MCE<sub>R</sub> demand</td><td>No — φ<sub>s</sub> by target reliability</td></tr>
    <tr><td>Cannot see</td><td>Mechanism, hinge rotations, real overstrength, MCE<sub>R</sub>-level drift</td><td>Higher modes, cyclic demand, duration, record scatter, dynamic instability</td><td>Gravity-only and wind limit states; anything beyond the records; foundations</td><td>Dynamic response and cyclic degradation; it scales the code load pattern, gravity included</td></tr>
    <tr><td>Spec authority</td><td>AISC 360-22, 341-22, 358-22; ASCE 7-22 Ch. 11–12</td><td>ASCE 41-23 Ch. 7 → AISC 342-22 Ch. C (via ASCE 7 §1.3.1.3)</td><td>ASCE 7-22 Ch. 16; AISC 342-22 for component models</td><td>AISC 360-22 App. 1 §1.3; φ<sub>s</sub> from the Sydney system-reliability calibrations</td></tr>
  </table></div>
</section>

<section class="sheet">
  <div class="sheet-head"><h2>The same quantities, four ways</h2><span class="no">SHEET 3</span></div>
  <div class="tbl"><table><tr><th>Quantity</th><th class="num">Steltic</th><th class="num">Pushover</th><th class="num">NLRHA</th><th class="num">DDM</th><th>Reading</th></tr>{''.join(Q)}</table></div>
  {''.join(figs)}
</section>

<section class="sheet">
  <div class="sheet-head"><h2>Suite and sweeps in full</h2><span class="no">SHEET 4</span></div>
  {''.join(det) if det else '<p class="na">No NLRHA or DDM results in this job folder.</p>'}
</section>

<section class="sheet">
  <div class="sheet-head"><h2>Disclosures read from the outputs</h2><span class="no">SHEET 5</span></div>
  <ul>{''.join(f'<li>{d}</li>' for d in disc) or '<li class="na">none</li>'}</ul>
  <p class="src">Files: report.html · viewer_3d.html · pushover/ (pushover_report.html, pushover_package.json, hinge_params_used.json, pushover_viewer_3d.html) · nlrha/ (nlrha_report.html, nlrha_package.json, gm_scaling.json, nlrha_viewer_3d.html) · ddm_report.html, ddm_results.json, ddm_viewer_3d.html · steltic_viewer_bundle.html · snl_summary.json · this sheet.</p>
  <div class="disc">Prototype analyses produced by analysis engines and AI agents (Steltic_nonlinear). Not for construction. Every result requires review and sealing by a licensed professional engineer; the ASCE 7-22 Chapter 16 procedure additionally requires project-specific design criteria (16.1.4) and independent design review (16.5). φ<sub>s</sub> is a literature value with no specification clause.</div>
</section>
</div></body></html>"""
    out = os.path.join(job, out_name)
    open(out, "w", encoding="utf-8").write(doc)
    json.dump(summary, open(os.path.join(job, "snl_summary.json"), "w"), indent=1, default=str)
    return out
