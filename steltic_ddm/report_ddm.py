"""
report_ddm.py -- the DDM System Capacity Report (self-contained HTML) + the `ddm_analysis` block.
"""
import datetime, hashlib, html, json, os
from . import phi_s



def _time_limit_text(o):
    """Stage 2: the sweep time limit as a compute budget -- the limit, and (when recorded) the reference-machine base
    and this machine's speed factor; October outputs carry the limit alone (the owner's PC, factor 1.0)."""
    tl = float(o.get("time_limit") or 0)
    if o.get("speed_factor") is None:
        return "%.0f s" % tl
    cal = (", calibration run %.2f s" % float(o["calibration_s"])) if o.get("calibration_s") is not None else ""
    return ("%.0f CPU seconds (%.0f s on the reference machine x speed factor %g%s; x2, x4 for the smaller-step "
            "retries). The CPU-time budget gives somewhat more compute than October's wall-clock limit (which also "
            "counted time spent waiting for a processor), so a sweep stopped on the limit is not directly comparable "
            "with an October one" % (tl, float(o.get("time_limit_base") or tl), float(o["speed_factor"]), cal))

def _h(s):
    return html.escape(str(s))


def _sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:12]
    except Exception:
        return "n/a"


def curve_svg(hist, lam_u, label, w=460, h=220):
    """lambda vs |control displacement| curve as inline SVG."""
    if not hist:
        return ""
    xs = [abs(d) for _, d in hist]; ys = [l for l, _ in hist]
    xmax = max(xs) * 1.05 or 1.0; ymax = max(ys) * 1.15 or 1.0
    L, R, T, B = 46, 14, 14, 34
    def X(v): return L + v / xmax * (w - L - R)
    def Y(v): return T + (1 - v / ymax) * (h - T - B)
    pts = " ".join("%.1f,%.1f" % (X(x), Y(y)) for x, y in zip(xs, ys))
    yt = "".join('<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="g"/><text x="%d" y="%.1f" class="t" text-anchor="end">%.2f</text>'
                 % (L, w - R, Y(v), Y(v), L - 4, Y(v) + 3, v) for v in _ticks(ymax))
    xt = "".join('<text x="%.1f" y="%d" class="t" text-anchor="middle">%.1f</text>' % (X(v), h - B + 14, v) for v in _ticks(xmax))
    one = '<line x1="%d" x2="%d" y1="%.1f" y2="%.1f" class="one"/>' % (L, w - R, Y(1.0), Y(1.0)) if ymax > 1 else ""
    peak = '<circle cx="%.1f" cy="%.1f" r="4" class="pk"/>' % (X(xs[ys.index(max(ys))]), Y(max(ys)))
    return ('<svg viewBox="0 0 %d %d" class="curve"><title>%s</title>%s%s%s<polyline points="%s" class="c"/>%s'
            '<text x="%d" y="%d" class="t">|control disp| (in)</text><text x="4" y="%d" class="t">λ</text></svg>'
            % (w, h, _h(label), yt, xt, one, pts, peak, w // 2 - 30, h - 4, T + 4))


def _ticks(vmax, n=4):
    import math
    if vmax <= 0:
        return [0]
    raw = vmax / n
    mag = 10 ** math.floor(math.log10(raw))
    step = min([1, 2, 2.5, 5, 10], key=lambda s: abs(s * mag - raw)) * mag
    return [i * step for i in range(int(vmax / step) + 1)]


CSS = """
:root{--bg:#F2F4F6;--ink:#1C232B;--ink2:#4A5563;--rule:#C9D1DA;--acc:#2F5D8A;--gold:#B8860B;--band:#E4EAF0;--ok:#2E7D4F;--bad:#B23A3A;--warn:#8A6D1D}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 "Source Sans 3","Segoe UI",system-ui,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:36px 24px 80px}
h1{font-family:Georgia,"IBM Plex Serif",serif;font-size:32px;line-height:1.15;margin:4px 0 6px}
h2{font-family:Georgia,serif;font-size:22px;margin:40px 0 10px;padding-top:14px;border-top:1px solid var(--rule)}
h3{font-size:17px;margin:22px 0 6px}
.eyebrow{font:12px/1.4 ui-monospace,Menlo,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--acc)}
.meta{font:13px ui-monospace,Menlo,monospace;color:var(--ink2);display:flex;gap:20px;flex-wrap:wrap;margin:8px 0 18px}
.flag{border-left:4px solid var(--gold);background:var(--band);padding:10px 14px;margin:14px 0;font-size:15px}
.verdict{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin:16px 0}
.tile{background:#fff;border:1px solid var(--rule);padding:12px 14px}
.tile .k{font:11px ui-monospace,monospace;letter-spacing:.1em;text-transform:uppercase;color:var(--ink2)}
.tile .v{font-size:26px;font-weight:600;font-variant-numeric:tabular-nums}
.tw{overflow-x:auto;background:#fff;border:1px solid var(--rule);margin:8px 0 16px}
table{border-collapse:collapse;width:100%;font-size:14px}
th,td{padding:7px 9px;border-bottom:1px solid var(--rule);text-align:left;vertical-align:top}
th{font:11px ui-monospace,monospace;letter-spacing:.08em;text-transform:uppercase;background:var(--band);color:var(--ink2)}
td{font-variant-numeric:tabular-nums}
.PASS{color:var(--ok);font-weight:600}.FAIL{color:var(--bad);font-weight:600}.na{color:var(--ink2)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.curve{width:100%;height:auto;background:#fff;border:1px solid var(--rule)}
.curve .g{stroke:var(--rule);stroke-width:1}.curve .one{stroke:var(--gold);stroke-width:1.5;stroke-dasharray:4 3}
.curve .c{fill:none;stroke:var(--acc);stroke-width:2}.curve .pk{fill:var(--gold)}.curve .t{font:10px ui-monospace,monospace;fill:var(--ink2)}
.cap{font-size:13px;color:var(--ink2);margin:4px 0 0}
code,pre{font-family:ui-monospace,Menlo,monospace;font-size:13px}pre{background:var(--band);padding:10px;overflow-x:auto}
ul{padding-left:1.2em}li{margin:3px 0}
"""


def phi_s_provisional(runs):
    """True when any combination checked used a phi_s class the policy flags provisional / extrapolated."""
    return any(r["phi"].get("phi_s") is not None and (r["phi"].get("provisional") or "provisional" in (r["phi"].get("status") or "")) for r in runs)


def phi_s_status_text(runs, as_html=True):
    """One sentence per phi_s class actually used: value, beta_T row, status and where it comes from (phi_s.py TABLE)."""
    seen = {}
    for r in runs:
        ph = r["phi"]
        if ph.get("phi_s") is None or ph["cls"] in seen:
            continue
        seen[ph["cls"]] = ph
    if not seen:
        return "No phi_s class applies to the combinations analysed (seismic-pattern cases on an R > 3 system carry no pass/fail)."
    bits = []
    for k, ph in seen.items():
        bits.append("%s = %.2f at beta_T %.2f [%s]" % (k, ph["phi_s"], ph["beta_T"], (ph["status"] or "").upper()))
    prov = [k for k, ph in seen.items() if ph.get("provisional") or "provisional" in (ph.get("status") or "")]
    tail = (" Classes %s are PROVISIONAL (scaled or abstract-level, not a calibrated value) -- keep the flag in any deliverable." % ", ".join(prov)) if prov \
        else " Every class used is verified from open documents (SSRC 2013 Table 10; Wan 2024 thesis Tables 6.10-6.14 / Eq. 6.9; Arrayago-Rasmussen-Zhang 2022 for the cited HSS/CFS wind values); see docs/PHI_S_SOURCES.md."
    t = "Classes used: " + "; ".join(bits) + "." + tail
    if as_html:
        t = t.replace("beta_T", "β<sub>T</sub>").replace("phi_s", "φ<sub>s</sub>")
    return t


def _unit_banner(cfg):
    try:
        from snl.india_units import report_force_length_labels
        ul = report_force_length_labels(cfg)
        if ul.get("si"):
            return "%s · %s · %s" % (ul["force"], ul["length"], ul["stress"])
        return "kip · in · ksi"
    except Exception:
        return "kip · in · ksi"


def build(out_dir, nm, cfg, gate, runs, sensitivity, options, member_table, notes):
    """runs: list of dict(combo=..., summary=..., res=..., cls=..., phi=...)."""
    name = nm.name
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    prov = {f: _sha(os.path.join(nm.job_dir, f)) for f in ("cfg.py", "model_opensees.py", "design/calc_package.json")}
    strength = [r for r in runs if r["phi"]["phi_s"] is not None]
    worst = min(strength, key=lambda r: r["phi"]["phi_s"] * r["res"]["lambda_u"]) if strength else None
    n_pass = sum(1 for r in strength if r["check"][1] == "PASS")
    R = cfg.get("seis", {}).get("R")

    parts = []
    parts.append('<title>%s DDM Capacity</title><style>%s</style><div class="wrap">' % (_h(name), CSS))
    parts.append('<div class="eyebrow">Direct Design Method · system capacity report</div>')
    parts.append('<h1>%s — system capacity by advanced analysis</h1>' % _h(name))
    parts.append('<div class="meta"><span>%s</span><span>steltic_ddm 0.1</span><span>%s</span><span>openseespy GMNIA</span>'
                 '<span>cfg.py %s · model_opensees.py %s · calc_package.json %s</span></div>' % (now, _unit_banner(cfg), prov["cfg.py"], prov["model_opensees.py"], prov["design/calc_package.json"]))
    statuses = sorted({r["phi"]["status"] for r in runs})
    parts.append('<div class="flag"><b>System resistance factors — status: %s.</b> %s φ<sub>s</sub> is a literature value — it has no '
                 'specification clause.</div>' % (", ".join(statuses), phi_s_status_text(runs)))

    # verdict tiles
    parts.append('<div class="verdict">')
    if worst:
        parts.append('<div class="tile"><div class="k">governing combination</div><div class="v" style="font-size:17px">%s</div></div>' % _h(worst["combo"][0]))
        parts.append('<div class="tile"><div class="k">λ<sub>u</sub> (governing)</div><div class="v">%.2f</div></div>' % worst["res"]["lambda_u"])
        parts.append('<div class="tile"><div class="k">φ<sub>s</sub>·λ<sub>u</sub> (governing)</div><div class="v %s">%.2f</div></div>' % (worst["check"][1], worst["check"][0]))
    parts.append('<div class="tile"><div class="k">DDM checks</div><div class="v">%d / %d pass</div></div>' % (n_pass, len(strength)))
    parts.append('<div class="tile"><div class="k">transfer gate</div><div class="v %s">%s</div></div></div>' % ("PASS" if gate["ok"] else "FAIL", "PASS" if gate["ok"] else "FAIL"))

    # 1 design basis
    parts.append('<h2>1 · Design of record and what was analysed</h2>')
    if "heights" in cfg and "NX" in cfg:
        geo = "%d storeys, %d × %d bays @ %.0f × %.0f in" % (len(cfg["heights"]), cfg["NX"], cfg["NY"], cfg["SX"], cfg["SY"])
    else:
        geo = "portal span %.0f ft, eave %.0f ft, spacing %.0f ft, %s frames" % (
            float(cfg.get("span_ft") or 0), float(cfg.get("eave_ft") or 0), float(cfg.get("spacing_ft") or 0),
            cfg.get("n_frames") or "?")
    parts.append('<p>Source package: <code>%s</code>. Steltic design: <b>%s</b>; system <b>%s</b>; R = %s, C<sub>d</sub> = %s, Ω<sub>0</sub> = %s; '
                 'bases <b>%s</b>, joints <b>%s</b>, gravity framing <b>%s</b>; %s. The DDM agent analysed the '
                 'building exactly as designed — no member was resized.</p>' % (
                     _h(nm.job_dir), _h(cfg.get("arch", "")), _h(cfg.get("system", "")), R, cfg.get("seis", {}).get("Cd"), cfg.get("seis", {}).get("Om0"),
                     cfg.get("model", {}).get("bases") or cfg.get("base"), cfg.get("model", {}).get("joints") or "—", cfg.get("model", {}).get("gravity") or "—",
                     geo))
    secs = sorted({(m.role, m.section) for m in nm.members})
    parts.append('<div class="tw"><table><tr><th>role</th><th>section</th><th>members</th><th>member-based D/C (Steltic)</th><th>governing combo (Steltic)</th></tr>')
    dcmap = {}
    for m in (nm.calc_package or {}).get("members", []):
        if "inputs" in m:
            dcmap[(m["inputs"].get("role"), m["inputs"].get("section", "").upper())] = (m.get("DC"), m["inputs"].get("governing_combo"))
        else:
            role = m.get("role") or m.get("member") or m.get("id")
            sec = (m.get("section") or "").upper()
            dcmap[(role, sec)] = (m.get("DC"), m.get("governing_combo"))
    for role, sec in secs:
        n = sum(1 for m in nm.members if m.role == role and m.section == sec)
        dc, gc = dcmap.get((role, sec.upper()), (None, None))
        parts.append('<tr><td>%s</td><td>%s</td><td>%d</td><td>%s</td><td>%s</td></tr>' % (role, sec, n, "%.3f" % dc if isinstance(dc, (int, float)) else "—", _h(gc or "—")))
    parts.append('</table></div>')

    # 2 transfer gate
    parts.append('<h2>2 · Transfer gate — the GMNIA rebuild is the Steltic building</h2>')
    parts.append('<p>Elastic-to-elastic comparison before any imperfection, residual stress or plasticity is switched on (tolerance ±%.0f %%). '
                 'Steltic model: %d members; GMNIA model: %d elements.</p>' % (100 * gate["tol"], gate["elements_steltic"], gate["elements_gmnia"]))
    parts.append('<div class="tw"><table><tr><th>quantity</th><th>Steltic</th><th>GMNIA (elastic)</th><th>ratio</th><th></th></tr>')
    for r in gate["rows"]:
        parts.append('<tr><td>%s</td><td>%.4f</td><td>%.4f</td><td>%.3f</td><td class="%s">%s</td></tr>' % (
            _h(r["quantity"]), r["steltic"], r["gmnia"], r["ratio"], "PASS" if r["ok"] else "FAIL", "ok" if r["ok"] else "FAIL"))
    parts.append('</table></div>')
    if gate.get("hint"):
        parts.append('<p class="FAIL">%s</p>' % _h(gate["hint"]))

    # 3 model statement
    o = options
    parts.append('<h2>3 · Nominal GMNIA model</h2><ul>')
    parts.append('<li><b>Elements:</b> %s, 3-D Corotational transformation, %d Gauss–Lobatto points; %d / %d / %d sub-elements per column / beam / brace.</li>'
                 % ("dispBeamColumn" if o.get("fast") else "forceBeamColumn", o.get("nip", 5), *o.get("nsub", (2, 2, 4))))
    parts.append('<li><b>Sections:</b> fibre W-shapes from d, t<sub>w</sub>, b<sub>f</sub>, t<sub>f</sub> (India: root-fillet fibres, A and I<sub>x</sub> = IS 808 catalogue, NL-26; USA: fillets ignored, A and I 1–3 %% low); rectangular HSS with A500 design thickness 0.93 t; %s.</li>'
                 % _h(", ".join("%s (%d fibres)" % (l, n) for _, l, _, n, _ in o.get("section_log", [])[:12])))
    parts.append('<li><b>Material:</b> Steel01, F<sub>y</sub> = %.0f ksi (nominal), E = 29 000 ksi, kinematic hardening b = %.3f.</li>' % (o.get("Fy", 50.0), o.get("hardening", 0.002)))
    parts.append('<li><b>Residual stresses:</b> %s (W: Galambos–Ketter linear pattern, σ<sub>rc</sub> = 0.3 F<sub>y</sub> at flange tips, self-equilibrating; HSS: provisional membrane pattern).</li>' % _h(o.get("residual")))
    parts.append('<li><b>Imperfections:</b> whole-building out-of-plumb ψ = 1/%d in the direction of the lateral load (gravity cases: %s); member out-of-straightness L/%d half-sine, weak axis for columns, out-of-plane for braces.</li>'
                 % (round(1 / o.get("psi", 1 / 500)), o.get("gravity_dirs", "+X and +Y"), round(1 / o.get("bow", 1 / 1000))))
    parts.append('<li><b>Joints:</b> as designed — Steltic beam releases become true pins (duplicate node + zeroLength, released rotation carries no stiffness); brace ends pinned in bending, torsion retained; braces do not share a node at the X-crossing (K = 1 on the full diagonal, conservative).</li>')
    parts.append('<li><b>Diaphragms / bases:</b> rigid diaphragms and base fixities exactly as recorded in model_opensees.py.</li>')
    parts.append('<li><b>Loading and solution:</b> each factored ASCE 7-22 combination (regenerated with Steltic\'s <code>design_pipeline.combos</code>) applied proportionally and scaled by λ; gravity as two-way tributary line loads on beams (Steltic <code>apply_gravity</code>), lateral forces and accidental torsion at the diaphragm masters; adaptive displacement control (Newton → KrylovNewton, step halving); λ<sub>u</sub> = the FIRST limit point of the λ–Δ curve (a drop of more than 15 % or an 8-step post-peak budget ends the run — post-buckling redistribution beyond that is not credited), or the onset of a plastic plateau (tangent stiffness below 2 % of elastic — strain-hardening creep beyond a mechanism is not credited).</li></ul>')

    # 4 capacity table
    parts.append('<h2>4 · System capacity by combination</h2>')
    parts.append('<div class="tw"><table><tr><th>combination</th><th>kind</th><th>imperf.</th><th>λ first yield</th><th>λ<sub>u</sub></th><th>φ<sub>s</sub> class</th><th>φ<sub>s</sub></th><th>φ<sub>s</sub>·λ<sub>u</sub></th><th>check</th><th>mechanism at peak</th><th>roof drift at peak</th><th>steps / s</th></tr>')
    for r in runs:
        res, ph = r["res"], r["phi"]
        drift = "—"
        sn = res["snapshot"]
        if sn.get("drifts"):
            disp, dr = sn["drifts"]
            drift = "%.2f in (max storey %.2f %%)" % (disp[-1], 100 * max(abs(x) for x in dr))
        parts.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><b>%.3f</b></td><td>%s</td><td>%s</td><td>%s</td><td class="%s">%s</td><td>%s</td><td>%s</td><td>%d / %.0f</td></tr>' % (
            _h(r["combo"][0]), r["summary"]["kind"], r["imp"], ("%.2f" % res["first_yield"]) if res["first_yield"] else "—", res["lambda_u"],
            ph["cls"], ("%.2f" % ph["phi_s"]) if ph["phi_s"] is not None else "—",
            ("%.3f" % r["check"][0]) if r["check"][0] is not None else "—", r["check"][1], r["check"][1],
            _h(r["cls"]["mechanism"]), drift, res["steps"], res["seconds"]))
    parts.append('</table></div>')
    parts.append('<p class="cap">Design check: φ<sub>s</sub>·λ<sub>u</sub> ≥ 1.0 (Zhang, Shayan, Rasmussen &amp; Ellingwood 2016). λ<sub>u</sub> is the load factor on the WHOLE factored combination at the peak of the load–deformation curve of the nominal (imperfect, residual-stressed) structure. '
                 'Seismic-pattern combinations on an R = %s system: %s.</p>' % (R, "treated as ordinary strength combinations (R ≤ 3, no ductile detailing assumed), φ<sub>s</sub> per the hot-rolled class" if (R is None or R <= 3) else "reported as a seismic supplement without a φ<sub>s</sub> pass/fail (outside the calibrations)"))

    # curves
    parts.append('<h3>Load–deformation curves</h3><div class="grid">')
    for r in runs:
        parts.append('<div>%s<div class="cap">%s — λ<sub>u</sub> = %.3f, control %s dof %d</div></div>' % (
            curve_svg(r["res"]["hist"], r["res"]["lambda_u"], r["combo"][0]), _h(r["combo"][0]), r["res"]["lambda_u"], r["res"]["control"][0], r["res"]["control"][1]))
    parts.append('</div>')

    # 5 member utilisation
    parts.append('<h2>5 · Member state at collapse vs. the member-based design</h2>')
    parts.append('<p>For each role × section group: the highest fibre-strain ratio ε<sub>max</sub>/ε<sub>y</sub> reached at the peak of the governing combination '
                 '(≥ 1.0 = yielded; ≥ 3.0 = plastic hinge), the number of members yielded / at hinge level, brace buckling flags, and the D/C the HR Steel App reported. '
                 'A group with a high member-based D/C but low utilisation at collapse is where the member design left reserve on the table; the reverse is where the system relies on it.</p>')
    parts.append('<div class="tw"><table><tr><th>role</th><th>section</th><th>n</th><th>Steltic D/C</th><th>governing DDM combo</th><th>max ε/ε<sub>y</sub> at peak</th><th>yielded</th><th>hinges</th><th>buckled braces</th></tr>')
    for row in member_table:
        parts.append('<tr><td>%s</td><td>%s</td><td>%d</td><td>%s</td><td>%s</td><td>%.2f</td><td>%d</td><td>%d</td><td>%s</td></tr>' % (
            row["role"], row["section"], row["n"], ("%.3f" % row["DC"]) if isinstance(row["DC"], (int, float)) else "—", _h(row["combo"]), row["ratio"], row["yielded"], row["hinges"], row.get("buckled", "—")))
    parts.append('</table></div>')

    # 6 sensitivity
    parts.append('<h2>6 · Sensitivity</h2>')
    if sensitivity:
        parts.append('<div class="tw"><table><tr><th>case</th><th>combination</th><th>λ<sub>u</sub></th><th>Δ vs nominal</th><th>mechanism</th></tr>')
        for s in sensitivity:
            parts.append('<tr><td>%s</td><td>%s</td><td>%.3f</td><td>%+.1f %%</td><td>%s</td></tr>' % (_h(s["case"]), _h(s["combo"]), s["lambda_u"], 100 * (s["lambda_u"] / s["ref"] - 1), _h(s["mechanism"])))
        parts.append('</table></div>')
    else:
        parts.append('<p class="na">No sensitivity runs requested (use <code>--sensitivity</code>).</p>')

    # 7 basis
    parts.append('<h2>7 · Basis, provisions and literature</h2><ul>')
    for n in notes:
        parts.append('<li>%s</li>' % n)
    parts.append('</ul>')

    # 8 QA
    parts.append('<h2>8 · QA and convergence</h2><div class="tw"><table><tr><th>combination</th><th>steps</th><th>failed steps</th><th>post-peak λ at 1.25 Δ<sub>peak</sub></th><th>solver log</th></tr>')
    for r in runs:
        res = r["res"]
        parts.append('<tr><td>%s</td><td>%d</td><td>%s</td><td>%s</td><td><code>%s</code></td></tr>' % (
            _h(r["combo"][0]), res["steps"], str(res["fails"]) if res.get("fails") is not None else "—", ("%.3f" % res["lam_at_1p25d"]) if res.get("lam_at_1p25d") else "not reached", _h("; ".join(res.get("log", [])[-3:]) or "clean")))
    parts.append('</table></div>')
    parts.append('<h2>9 · Caveats</h2><ul>'
                 '<li>Beam lateral-torsional buckling and local buckling are not represented by fibre beam elements: beams are taken as braced by the composite deck (Steltic L<sub>b</sub> convention) and compact (design of record).</li>'
                 '<li>Rigid diaphragms suppress in-plane beam axial force; collector/drag forces are not part of this model (as in the design of record).</li>'
                 '<li>Connections are rigid or pinned as designed; connection strength is not modelled — the DDM capacity assumes the connections develop the member forces.</li>'
                 '<li>Composite floor action is ignored (bare-steel lower bound, as in the design of record).</li>'
                 '<li>Cold-formed HSS residual stresses use a provisional membrane pattern; the calibrated pattern of Liu, Rasmussen &amp; Zhang (2018) should replace it.</li>'
                 '<li>%s This report does not replace the member-based design, AISC 341 detailing (n/a for R = 3) or connection design.</li></ul>'
                 % ("φ<sub>s</sub> classes flagged PROVISIONAL are used in this report (see banner)." if phi_s_provisional(runs) else "All φ<sub>s</sub> classes used here are verified from open documents (see banner); φ<sub>s</sub> remains a literature value."))
    parts.append('<p class="cap">Not for construction. Produced by an AI agent; must be independently checked by a licensed professional engineer.</p></div>')

    path = os.path.join(out_dir, "ddm_report.html")
    open(path, "w", encoding="utf-8").write("<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'>" + "".join(parts) + "</body></html>")
    return path


def ddm_block(nm, gate, runs, sensitivity, options, member_table):
    return {
        "method": "Direct Design Method (system-based design by advanced analysis) -- steltic_ddm 0.1",
        "basis": ["Zhang, Shayan, Rasmussen & Ellingwood, JCSR 123 (2016) I & II",
                  "AISC 360-22 Appendix 1 (design by advanced analysis) -- cite via Query file manager"]
                 + [phi_s.SOURCES[k] for k in sorted({src for r in runs if r["phi"]["cls"] in phi_s.TABLE for src in phi_s.TABLE[r["phi"]["cls"]]["sources"]})],
        "phi_s_provisional": phi_s_provisional(runs),
        "phi_s_status": phi_s_status_text(runs, as_html=False),
        "phi_s_classes": {r["phi"]["cls"]: dict(phi_s=r["phi"]["phi_s"], beta_T=r["phi"]["beta_T"], status=r["phi"]["status"]) for r in runs},
        "model": {"elements": "%s / Corotational / %d IP fibre" % ("dispBeamColumn" if options.get("fast") else "forceBeamColumn", options.get("nip", 5)),
                  "nsub": list(options.get("nsub", (2, 2, 4))), "material": "Steel01 Fy=%.0f E=29000 b=%.3f" % (options.get("Fy", 50), options.get("hardening", 0.002)),
                  "residual_stress": options.get("residual"), "out_of_plumb": "1/%d" % round(1 / options.get("psi", 1 / 500)),
                  "out_of_straightness": "L/%d" % round(1 / options.get("bow", 1 / 1000)), "diaphragm": "rigid (as designed)", "joints": "as designed",
                  "transfer_gate": {"pass": gate["ok"], "rows": [{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()} for r in gate["rows"]]}},
        "combinations": [
            {"label": r["combo"][0], "kind": r["summary"]["kind"], "imperfection": r["imp"], "scheme": "proportional",
             "lambda_u": round(r["res"]["lambda_u"], 3), "lambda_first_yield": (round(r["res"]["first_yield"], 3) if r["res"]["first_yield"] else None),
             "phi_s": r["phi"]["phi_s"], "phi_class": r["phi"]["cls"], "phi_source": r["phi"]["source"],
             "check": ("phi_s*lambda_u = %.3f %s" % r["check"]) if r["check"][0] is not None else "n/a",
             "mechanism": r["cls"]["mechanism"], "hinges_by_role": r["cls"]["hinges_by_role"], "buckled_braces": len(r["cls"]["buckled_braces"]),
             "roof_disp_at_peak_in": (round(r["res"]["snapshot"]["drifts"][0][-1], 3) if r["res"]["snapshot"].get("drifts") else None),
             "steps": r["res"]["steps"], "seconds": r["res"]["seconds"]} for r in runs],
        "sensitivity": [{k: v for k, v in s.items()} for s in (sensitivity or [])],
        "member_state_at_collapse": member_table,
        "caveats": ["LTB/local buckling of beams outside the fibre model", "collector axial not in rigid-diaphragm model",
                    "connections not modelled", "composite action ignored"] + (["phi_s provisional for some classes used"] if phi_s_provisional(runs) else []),
    }


def write_block(job_dir, block):
    p = os.path.join(job_dir, "design", "calc_package.json")
    if not os.path.exists(p):
        return None
    pkg = json.load(open(p))
    bak = p + ".pre_ddm.bak"
    if not os.path.exists(bak):
        _write_atomic(bak, json.dumps(pkg, indent=1))
    pkg["ddm_analysis"] = block
    _write_atomic(p, json.dumps(pkg, indent=1))           # review L8: never a half-written calc package
    return p


def _write_atomic(path, text):
    tmp = path + ".nl_sync_tmp"
    with open(tmp, "w") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# =====================================================================================================================
# India (WP4.9): IS 800 Annex B basis, units kN / mm / MPa, lambda_u only at limit points, B-1.2 section check,
# gravity transfer gate, no PASS/FAIL on phi_s, no AISC / ASCE / A500 / Risk Category.
# =====================================================================================================================
IS_STATEMENT = ("IS 1893 (Part 1):2016 provides no acceptance criteria for nonlinear analysis; results are for information. "
                "The IS 800:2007 Annex B-1.2 section-capacity check at lambda = 1 is the code check of this report.")


def is_statement() -> str:
    """IS_STATEMENT in the edition of the job (snl/is800.py); the 2026 text adds that the analysis is optional."""
    from snl import is800 as ED
    if not ED.fourth():
        return IS_STATEMENT
    return ("IS 1893 (Part 1):2016 provides no acceptance criteria for nonlinear analysis; results are for information. "
            "IS 800:2026 permits advanced analysis (11.1.1(c), Annex B) and requires none. The IS 800:2026 Annex B-1.2 "
            "section-capacity check at lambda = 1 is the code check of this report.")


def _edition_of(options):
    """Re-render a stored result in the edition it was produced under (`is800_edition` in its options)."""
    from snl import is800 as ED
    if isinstance(options, dict) and options.get("is800_edition"):
        ED.set_edition(options["is800_edition"])
    return ED


def restraint_summary_text(s):
    """The DDM restraint summary stored in ddm_results.json (options.peb_restraints.summary), in public words: no ticket
    ids, no cfg keys; the design ruling with its meaning (2026-10 check fixes, finding 5)."""
    import re
    t = str(s or "")
    t = t.replace("PEB restraints (NL-33, cfg['flange_braces'] as peb_build / D-T1):", PEB_RESTRAINT_HEAD + ":")
    t = re.sub(r"Rolled-section restraints \(NL-38, from the HR cfg(?:, brief spacing for ([^)]*))?\):",
               lambda m: "Rolled-section restraints (from the HR design input%s):" % (
                   ("; %s spacing from the project brief" % m.group(1)) if m.group(1) else ""), t)
    t = t.replace("Ky x L", "Ky·L")
    from snl.public_text import scrub
    return scrub(t)


PEB_RESTRAINT_HEAD = ("PEB restraints (the purlin, girt and fly-brace stations of the HR design, read as the HR design reads "
                      "them: Steltic design ruling D-T1, lateral-torsional buckling checked segment by segment between "
                      "restraints)")
_SRC_NAMES = {"fly": "fly braces", "purlin": "purlins", "girt": "girts"}


def restraint_sources_text(srcs):
    """Where each restraint spacing came from, without cfg keys."""
    import re
    out = []
    for k, v in (srcs or {}).items():
        v = str(v)
        m = re.match(r"cfg\['secondary_members'\] '([^']+)' spacing_mm$", v)
        if m:
            v = "the spacing of the design's %s" % m.group(1)
        else:
            m = re.match(r"cfg(?:\[[^\]]+\])+ \((.*)\)$", v)
            if m:
                v = m.group(1)
            else:
                m = re.match(r"brief \(cfg declares none\): (.*)$", v)
                v = ("the project brief (the HR design input declares none): %s" % m.group(1)) if m else \
                    re.sub(r"cfg(?:\[[^\]]+\])+", "the HR design input", v)
        out.append("%s: %s" % (_SRC_NAMES.get(k, k), v))
    return "; ".join(out) or "—"


def _floor3(x):
    """2026-10 check fixes (finding 14): load factors and margins to 3 decimals rounded DOWN, as the four-analyses sheet
    and the site index print them (1.0419 is 1.041 everywhere, never 1.042 on one page and 1.041 on another)."""
    import math
    return math.floor(float(x) * 1000.0 + 1e-9) / 1000.0


def _ceil3(x):
    """Demand ratios to 3 decimals rounded UP."""
    import math
    return math.ceil(float(x) * 1000.0 - 1e-9) / 1000.0


def _lam(res):
    lam = res.get("lambda_u")
    if lam is None:
        ra = res.get("runaway") or {}
        if ra:
            return "SOLVER_FAILURE — numerical runaway (%s), step discarded; λ reached %.3f, not a capacity" % (
                str(ra.get("criterion") or "").replace("lambda ", "λ "), _floor3(res.get("lambda_end") or 0))
        return "%s (terminated: %s at λ = %.3f)" % (res.get("status") or "NO_LIMIT_POINT", res.get("termination"),
                                                   _floor3(res.get("lambda_end") or 0))
    return "%.3f [%s]" % (_floor3(lam), res.get("status"))


def _solver_failure_html(runs):
    """NL-36: the numerical stops, stated in the report (never silent)."""
    sf = [r for r in runs if r["res"].get("status") == "SOLVER_FAILURE"]
    if not sf:
        return ('<p><b>Solver failures: none.</b> Every sweep ended at a structural status. Plausibility bounds of a '
                'converged step: |λ| ≤ 10, a one-step λ change ≤ 1.0, drift from the base ≤ 10 %, max fibre strain '
                '≤ 1 000 ε<sub>y</sub>.</p>')
    rows = "".join('<tr><td>%s</td><td>%s</td><td>%s</td><td>%.3f</td><td>%s</td></tr>' % (
        _h(r["combo"][0]), _h(r.get("imp")), _h(r["res"].get("termination")), _floor3(r["res"].get("lambda_end") or 0),
        _h(str((r["res"].get("runaway") or {}).get("criterion") or "equilibrium iterations failed").replace("lambda ", "λ ")))
        for r in sf)
    return ('<div class="flag"><b>Solver failures: %d sweep%s stopped numerically</b> (%d numerical runaway%s: a converged '
            'step beyond the plausibility bounds |λ| ≤ 10, one-step Δλ ≤ 1.0, drift from the base ≤ 10 %%, max fibre strain '
            '≤ 1 000 ε<sub>y</sub> — the step is discarded). Their λ is <b>not a capacity</b>; their B-1.2 rows are not '
            'evaluated unless λ = 1 was passed before the stop. The completeness gate on the four-analyses page states each '
            'stop and whether it blocks a COMPLETE status.</div>'
            '<div class="tw"><table><tr><th>combination</th><th>imperf.</th><th>termination</th><th>λ reached</th>'
            '<th>reason</th></tr>%s</table></div>' % (
                len(sf), "" if len(sf) == 1 else "s", sum(1 for r in sf if r["res"].get("runaway")),
                "" if sum(1 for r in sf if r["res"].get("runaway")) == 1 else "s", rows))


def _stored_text(s):
    """Basis strings stored in ddm_results.json by earlier code: a literal '%%' (a string that was never %-formatted) and
    'EOR' (second wave: 'design engineer' in report text)."""
    return str(s or "").replace("%%", "%").replace("EOR to confirm", "design engineer to confirm").replace(
        "EOR input", "design engineer's input")


def _phi_s_notes_html(runs):
    """Second wave (review E_NL item 15): where each phi_s used comes from, and that it is not an IS 800 factor; when the
    smallest phi_s x lambda_u is below 1.0, what that does and does not mean."""
    rows = [r for r in runs if (r.get("check") or [None])[0] is not None and (r.get("phi") or {}).get("phi_s") is not None]
    if not rows:
        return ""
    gov = min(rows, key=lambda r: r["check"][0])
    seen, items = set(), []
    for r in sorted(rows, key=lambda r: r["check"][0]):
        cls = r["phi"].get("cls")
        if cls in seen:
            continue
        seen.add(cls)
        items.append(phi_s.india_note(r["phi"], r["res"].get("lambda_u"), r["check"][0] if r is gov else None, html_=True))
    return '<div class="flag"><b>φ<sub>s</sub> is not an IS 800 factor.</b><ul>%s</ul></div>' % "".join(
        "<li>%s</li>" % _h(x) for x in items if x)


def _imposed_basis_by_combo(runs, o):
    """Second wave: which B-1.2 rows actually carry the IS 875-2 3.2.1 reduction. Rows of combinations without earthquake
    that predate the reduction (not re-run or refreshed yet) carry the unreduced imposed load -- said, not hidden."""
    if not (o.get("imposed_load_reduction") or {}).get("applied"):
        return ""
    cand = [r for r in runs if "LL" in r["combo"][0] and "EQ" not in r["combo"][0] and r.get("b12")
            and (r["b12"].get("groups") or [])]
    old = [r["combo"][0] for r in cand if not (r["b12"].get("imposed_reduction") or {}).get("n_columns")]
    if not old:
        return ""
    return (" Not yet in these B-1.2 rows, computed before the reduction was added, with the unreduced imposed load "
            "(conservative): %s." %
            "; ".join(old))


def build_india(out_dir, nm, cfg, gate, runs, sensitivity, options, member_table):
    ED = _edition_of(options)
    name = nm.name
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    o = options
    gg = o.get("gravity_gate") or {}
    P = ['<title>%s DDM (IS 800 Annex B)</title><style>%s</style><div class="wrap">' % (_h(name), CSS),
         '<div class="eyebrow">Advanced analysis · %s Annex B · information + B-1.2 code check</div>' % ED.label(),
         '<h1>%s — advanced (GMNIA) analysis</h1>' % _h(name),
         '<div class="meta"><span>%s</span><span>kN · mm · MPa (analysis N-mm, E = 200 000 MPa)</span><span>openseespy GMNIA</span></div>' % now,
         '<div class="flag"><b>%s</b></div>' % _h(is_statement())]
    try:
        from nlrha.india_authority import diaphragm_disclosure
        _dia = diaphragm_disclosure(getattr(nm, "job_dir", None))
    except Exception:                                   # noqa: BLE001
        _dia = None
    if _dia:
        P.append('<p class="note"><b>Diaphragm.</b> %s</p>' % _h(_dia["note"]))
    # 1 gates
    P.append('<h2>1 · Gates</h2><p>Transfer gate (periods, lateral stiffness): <b>%s</b>. Gravity transfer gate (member forces at λ = 1 vs '
             'the HR design\'s member forces, ±%.0f %%): <b>%s</b> — %s.</p>' % ("ok" if gate.get("ok") else "FAIL", 100 * (gg.get("tol") or 0.05),
                                                                    "ok" if gg.get("ok") else "FAIL", _h(gg.get("summary") or "not run")))
    if gg.get("groups"):
        P.append('<div class="tw"><table><tr><th>combination</th><th>role</th><th>section</th><th>quantity</th><th>n</th><th>GMNIA / design</th><th>outside ±5 %</th></tr>')
        for g in sorted(gg["groups"], key=lambda g: (g["combo"], g["role"])):
            P.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%.3f – %.3f</td><td>%d</td></tr>' % (
                _h(g["combo"]), g["role"], g["section"], _h(g["quantity"]), g["n"], g["ratio_min"], g["ratio_max"], g["n_bad"]))
        P.append('</table></div>')
    # 2 model
    P.append('<h2>2 · Model</h2><ul>')
    P.append('<li>forceBeamColumn, 3-D Corotational (columns, braces, sloped / free beams) and P-Delta for the horizontal beams inside '
             'one rigid diaphragm (the diaphragm holds their ends at a fixed plan distance, and a Corotational beam would turn '
             'its sag into catenary tension the connections and the HR design do not have), %d Lobatto points; %d / %d / %d '
             'sub-elements (column / beam / brace). Rolled I-sections carry root-fillet fibres so A, I<sub>x</sub> and Z<sub>p</sub> '
             'equal the IS 808 catalogue values of the HR design.</li>' % (o.get("nip", 5), *o.get("nsub", (2, 2, 4))))
    P.append('<li>Steel01, E = 200 000 MPa, hardening b = %.3f; f<sub>y</sub> per section from IS 2062 (Part 1):2025 Table 3 by thickness band '
             '(expected-strength factor 1.0 unless the design engineer sets one) — the same steel as the pushover and NLRHA models.</li>' % o.get("hardening", 0.002))
    P.append('<li>Residual stress pattern: %s.</li>' % _h(o.get("residual")))
    if o.get("imposed_load_basis"):
        P.append('<li><b>%s</b>%s</li>' % (_h(o["imposed_load_basis"]), _h(_imposed_basis_by_combo(runs, o))))
    pr = o.get("peb_restraints") or {}
    if pr and pr.get("source") == "rolled":
        bs = pr.get("basis") or {}
        srcs = bs.get("sources") or {}
        P.append('<li>Out-of-plane restraints of the rolled-section shed: %s. Sources: %s.%s Rafter fly-brace stations '
                 'hold both flanges (lateral tie to the roof diaphragm + torsional restraint); purlin- and girt-only stations hold '
                 'one flange, which a centroid-line model cannot represent, and are omitted (conservative). Columns: lateral '
                 'restraint at k × K<sub>y</sub>L, the design\'s out-of-plane buckling length, to a rigid stud on the element\'s '
                 'chord; no torsional restraint (the HR column LTB check uses the element length). Rolled I sections in these '
                 'chains carry G J + π² E C<sub>w</sub> / L<sub>t</sub>² as their torsional stiffness (no warping degree of '
                 'freedom in the beam-column; L<sub>t</sub> %s mm).</li>' % (
                     _h(restraint_summary_text(pr.get("summary"))),
                     _h(restraint_sources_text(srcs)),
                     (" <b>The HR design input declares no %s spacing: the brief's is used.</b>" % _h(", ".join(bs.get("brief_fallback"))))
                     if bs.get("brief_fallback") else "",
                     "–".join("%.0f" % v for v in ((pr.get("counts") or {}).get("warping_length_mm") or []))))
    elif pr:
        P.append('<li>PEB shed: welded plate I and web-tapered I members (the tapered ones as the HR stepped prismatic '
                 'segments) as plate fibres, without a residual-stress pattern and without local buckling (slender webs: the '
                 'B-1.2 check uses the ' + ED.cite('effective') + ' effective section, the fibres the gross plates). %s. Lateral restraints '
                 'tie the member to the roof diaphragm (rafters) or to a rigid stud pinned at the column base and tied to its top '
                 '(columns, the wall racking line); torsional restraints act on the member axis. The beam-columns have no warping '
                 'degree of freedom, so the welded I sections carry G J + π² E C<sub>w</sub> / L<sub>t</sub>² as their torsional '
                 'stiffness (L<sub>t</sub> the spacing of the modelled torsional restraints, twice the gap next to a joint without '
                 'one; %s mm).</li>' % (
                     _h(restraint_summary_text(pr.get("summary"))), "–".join("%.0f" % v for v in ((pr.get("counts") or {}).get("warping_length_mm") or []))))
    P.append('<li>Out-of-plumb ψ = 1/%d — %s. Member bow %s (hollow sections 1/%d).</li>' % (
        round(1 / o.get("psi", 1 / 200)), _h(_stored_text(o.get("psi_basis"))), _h(o.get("bow_basis") or ""),
        round(1 / (o.get("bow_hollow") or o.get("bow", 1 / 1000)))))
    P.append('<li>Combinations: %s Table 4 combinations of the HR design\'s load plan (IS 875 / IS 1893), applied proportionally and scaled by λ.</li>' % ED.label())
    P.append('<li>λ<sub>u</sub> is reported only at a detected limit point: LIMIT_POINT (λ falls over ≥ 2 converged steps — negative tangent), '
             'PLASTIC_PLATEAU (tangent < 2 %% of elastic) or DUCTILITY_CAP (max fibre strain = %.0f ε<sub>y</sub>). Runs stopped by the clock '
             'or the step budget are NO_LIMIT_POINT and are not capacities. Solver: displacement control with an algorithm ladder '
             '(KrylovNewton, NewtonLineSearch, ModifiedNewton, then relaxed tolerances), step cuts and an arc-length rescue '
             '(MinUnbalDispNorm) near the limit; a run the equilibrium iterations still stop is SOLVER_FAILURE (a numerical stop, '
             'blocks the gate) unless the tangent there is below 10 %% of elastic (a genuine limit, NO_LIMIT_POINT). '
             'A converged step beyond the plausibility bounds — |λ| &gt; 10, a λ change &gt; 1.0 in one step, drift from the '
             'base &gt; 10 %%, max fibre strain &gt; 1 000 ε<sub>y</sub> — is a numerical runaway: the step is discarded '
             '(not in the curve, the peak or the forces at λ = 1) and the sweep is SOLVER_FAILURE, never a capacity. '
             'Time limit per sweep %s.</li></ul>' % (
                 o.get("strain_cap") or 0, _h(_time_limit_text(o))))
    b11 = o.get("b11") or {}
    if b11:
        P.append('<p>B-1.1 scope (%s): sections %s (%s Table 2); lateral restraint: %s. <i>%s</i> %s</p>' % (
            _h(b11.get("ruling") or ED.B11_RULING),
            "all plastic/compact" if b11.get("ok") else "NOT all plastic/compact: " + ", ".join(
                "%s %s" % (x["section"], x["cls"]) for x in b11.get("sections", []) if x.get("cls") not in ("plastic", "compact")),
            ED.label(), _h(str(b11.get("lateral_restraint") or "").replace("EOR statement", "design engineer's statement")
                           .replace("statement required (not checked)", "statement (not checked)")),
            _h(b11.get("quote")), _h(b11.get("earthquake") or ED.b11_eq())))
    # 3 capacity table
    P.append('<h2>3 · Load factor by combination</h2>' + _solver_failure_html(runs) + '<div class="tw"><table><tr><th>combination</th><th>kind</th><th>imperf.</th>'
             '<th>λ first yield</th><th>λ<sub>u</sub> / status</th><th>φ<sub>s</sub>·λ<sub>u</sub> (literature φ<sub>s</sub>, information)</th>'
             '<th>mechanism</th><th>roof disp at peak (mm)</th><th>steps / s</th></tr>')
    for r in runs:
        res = r["res"]; sn = res.get("snapshot") or {}
        roof = "—"
        if sn.get("drifts"):
            disp, dr = sn["drifts"]
            roof = "%.1f (max storey %.3f %%)" % (disp[-1], 100 * max(abs(x) for x in dr))
        P.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td><td>%d / %.0f</td></tr>' % (
            _h(r["combo"][0]), r["summary"]["kind"], r["imp"], ("%.2f" % res["first_yield"]) if res.get("first_yield") else "—",
            _h(_lam(res)), ("%.3f (φs %.2f)" % (_floor3(r["check"][0]), r["phi"]["phi_s"])) if r["check"][0] is not None else "—",
            _h(r["cls"]["mechanism"]), roof, res["steps"], res["seconds"]))
    P.append('</table></div><p class="cap">φ<sub>s</sub> values are US/AU literature calibrations (not calibrated for ' + ED.label() + ' Table 4 load '
             'factors / IS 875 statistics); shown for information, no pass/fail.</p>')
    P.append(_phi_s_notes_html(runs))
    # 4 B-1.2
    P.append('<h2>4 · %s Annex B-1.2 section-capacity check at λ = 1</h2><p><i>%s</i></p>' % (ED.label(), _h(ED.b12_quote())))
    for r in runs:
        b = r.get("b12")
        if not b:
            continue
        P.append('<h3>%s — %s</h3>' % (_h(r["combo"][0]), "satisfied" if b["ok"] else (
            _h(b.get("note")) if b.get("ok") is None else ("NOT satisfied" if b.get("reached_lambda_1") else _h(b.get("note"))))))
        rf = r.get("b12_refresh") or {}
        if rf.get("replaced"):
            P.append('<p class="cap">B-1.2 refreshed %s (code version %s): the stored governing sweep (imperfection %s, Δλ %s) '
                     'was repeated up to λ = 1 (%d steps, %.0f s); its curve repeats the stored one over %d steps (largest '
                     'difference in λ %.1e), so λ<sub>u</sub> and the curve above stand and only this check was redone.</p>' % (
                         _h(str(rf.get("date") or "")[:10]), _h(rf.get("code_version") or "?"), _h(rf.get("imp")),
                         _h(rf.get("dlam")), rf.get("steps") or 0, rf.get("seconds") or 0, rf.get("curve_steps_compared") or 0,
                         rf.get("max_dlambda") or 0.0))
        elif rf:
            P.append('<p class="cap">B-1.2 refresh attempted %s and NOT applied: %s</p>' % (
                _h(str(rf.get("date") or "")[:10]), _h(rf.get("reason") or "")))
        if b.get("groups"):
            red = b.get("imposed_reduction") or {}
            if red.get("n_columns"):
                P.append('<p class="cap">Column axial forces reduced by IS 875 (Part 2) 3.2.1 as in the HR design (%d columns; '
                         'the reduction r × fL × N<sub>LL</sub> is shown in brackets after N).</p>' % red["n_columns"])
            P.append('<div class="tw"><table><tr><th>role</th><th>section</th><th>n</th><th>N (kN)</th><th>M major (kN·m)</th><th>M minor (kN·m)</th>'
                     '<th>N<sub>d</sub> (kN)</th><th>M<sub>d</sub> (kN·m)</th><th>f<sub>y</sub> (MPa)</th><th>D/C 9.3.1.1</th><th>V/V<sub>d</sub></th></tr>')
            for g in b["groups"]:
                P.append('<tr><td>%s</td><td>%s</td><td>%d</td><td>%s%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><b>%.3f</b></td><td>%.3f</td></tr>' % (
                    g["role"], g["section"], g["n"], g.get("N_kN"),
                    (" (−%s)" % g["N_reduction_kN"]) if g.get("N_reduction_kN") else "", g.get("M_major_kNm"), g.get("M_minor_kNm"),
                    g.get("Nd_kN"), g.get("Md_kNm"), g.get("fy_MPa"), _ceil3(g["dc_max"]), _ceil3(g["dc_shear_max"])))
            P.append('</table></div>')
    # 5 member table
    P.append('<h2>5 · Member state at the end of each governing sweep</h2><div class="tw"><table><tr><th>role</th><th>section</th><th>n</th>'
             '<th>member-based D/C</th><th>combination</th><th>max ε/ε<sub>y</sub></th><th>yielded</th><th>hinges</th><th>buckled</th></tr>')
    for row in member_table:
        P.append('<tr><td>%s</td><td>%s</td><td>%d</td><td>%s</td><td>%s</td><td>%.2f</td><td>%d</td><td>%d</td><td>%s</td></tr>' % (
            row["role"], row["section"], row["n"], ("%.3f" % row["DC"]) if isinstance(row["DC"], (int, float)) else "—", _h(row["combo"]),
            row["ratio"], row["yielded"], row["hinges"], row.get("buckled", "—")))
    P.append('</table></div>')
    # third wave (P10): how each sweep ended, in words -- the solver's own log lines stay in ddm_results.json
    from snl.public_text import status_words, scrub_html
    P.append('<h2>6 · How each sweep ended</h2><div class="tw"><table><tr><th>combination</th><th>imperfection</th><th>result</th>'
             '<th>what ended the sweep</th><th>load steps</th><th>failed steps</th></tr>')
    for r in runs:
        res = r["res"]
        P.append('<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%d</td><td>%s</td></tr>' % (
            _h(r["combo"][0]), _h(r.get("imp") or "—"), _h(status_words(res.get("status")) or "—"),
            _h(status_words(res.get("termination")) or "—"), res["steps"], res.get("fails") if res.get("fails") is not None else "—"))
    P.append('</table></div><p class="cap">Not for construction; to be checked by the design engineer.</p></div>')
    path = os.path.join(out_dir, "ddm_report.html")
    open(path, "w", encoding="utf-8").write(scrub_html("<!doctype html><html><head><meta charset='utf-8'>" + "".join(P) + "</body></html>"))
    return path


def ddm_block_india(nm, gate, runs, sensitivity, options, member_table):
    ED = _edition_of(options)
    return {
        "method": "Advanced analysis (GMNIA) per %s Annex B -- information; B-1.2 section-capacity check at lambda = 1" % ED.label(),
        "is800_edition": ED.edition(),
        "statement": is_statement(),
        "basis": ["%s %s, %s, %s, Annex B-1.1 / B-1.2" % (ED.label(), ED.clause("methods"), ED.clause("notional"),
                                                         ED.clause("straightness")),
                  "IS 2062 (Part 1):2025 Table 3",
                  "phi_s: literature (Zhang, Shayan, Rasmussen & Ellingwood 2016) -- information only, not calibrated for %s Table 4" % ED.label()],
        "model": {"material": "Steel01 fy per section (IS 2062 Table 3) E=200000 MPa b=%.3f" % options.get("hardening", 0.002),
                  "out_of_plumb": "1/%d (%s)" % (round(1 / options.get("psi", 1 / 200)), _stored_text(options.get("psi_basis"))),
                  "out_of_straightness": options.get("bow_basis"), "units": "N, mm, MPa",
                  **({"peb_restraints": options["peb_restraints"].get("summary")} if options.get("peb_restraints") else {}),
                  **({"imposed_load": options["imposed_load_basis"]} if options.get("imposed_load_basis") else {})},
        "gravity_gate": {k: v for k, v in (options.get("gravity_gate") or {}).items() if k in ("ok", "summary", "tol", "n_compared", "n_bad")},
        "combinations": [
            {"label": r["combo"][0], "kind": r["summary"]["kind"], "imperfection": r["imp"],
             "lambda_u": (round(r["res"]["lambda_u"], 3) if r["res"].get("lambda_u") is not None else None),
             "status": r["res"].get("status"), "termination": r["res"].get("termination"),
             "runaway": (r["res"].get("runaway") or {}).get("criterion"),
             "lambda_end": round(r["res"].get("lambda_end") or 0, 3),
             "phi_s_lambda_u_information": r["check"][0], "b12_ok": (r.get("b12") or {}).get("ok"),
             "mechanism": r["cls"]["mechanism"]} for r in runs],
        "member_state": member_table,
    }
