"""snl -- Steltic_nonlinear orchestrator.

    python -m snl collect <job folder>                      # FIRST: read the IS specification values out of the IS corpus
    python -m snl run <package.zip | folder> [--out DIR] [--steltic-engine DIR] [--params hinge_params.json]
                                            [--analyses pushover nlrha ddm] [--only ...] [--skip ...] [--parallel 2] ...
                                            # --analyses: the analyses chosen for the building (each optional)
    python -m snl report <job folder>            # rebuild four_analyses.html + snl_summary.json from existing outputs
    python -m snl inspect <package.zip | folder> # read the design basis (the Pushover Analyst's reader)
    python -m snl review <job folder> [--focus "..."] [--no-standards] [--max-searches N]
                                                 # the model's engineer's review of the run, grounded in the standards (snl/review.py)

One command takes the Steltic output package (the Download .zip or the job folder) and runs the three nonlinear
analyses in sequence -- Pushover (ASCE 41 NSP), NLRHA (ASCE 7-22 Chapter 16) and DDM (GMNIA system capacity) --
each in its own process (openseespy is a process singleton), writes every output the three tools define
(pushover/, nlrha/, ddm_*.{html,json}, the four 3-D viewers and their hub), then the four-analyses comparison
sheet. Steps run independently: a failure in one is logged in snl_run.json and the others still run.
"""
from __future__ import annotations
import argparse, json, os, shutil, subprocess, sys, time, zipfile

STEPS = ("pushover", "nlrha", "ddm")


def _unpack(src, out):
    """Return the job folder: an existing folder as is, or a zip extracted next to it (or into --out)."""
    src = os.path.abspath(src)
    if os.path.isdir(src):
        return src
    if not zipfile.is_zipfile(src):
        sys.exit("input must be a Steltic job folder or its .zip")
    name = os.path.splitext(os.path.basename(src))[0]
    dest = os.path.abspath(out) if out else os.path.join(os.path.dirname(src), name)
    os.makedirs(dest, exist_ok=True)
    with zipfile.ZipFile(src) as z:
        names = z.namelist()
        # a zip that wraps everything in one top folder is flattened so report.html sits in the job root
        tops = {n.split("/")[0] for n in names if "/" in n}
        wrap = len(tops) == 1 and not any(n in ("report.html", "model_opensees.py", "cfg.py") for n in names)
        for n in names:
            rel = n.split("/", 1)[1] if wrap and "/" in n else n
            if not rel or rel.endswith("/"):
                continue
            target = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with z.open(n) as f, open(target, "wb") as g:
                shutil.copyfileobj(f, g)
    for req in ("report.html", "model_opensees.py", "cfg.py"):
        if not os.path.exists(os.path.join(dest, req)):
            sys.exit(f"{req} missing after unpacking {src} -- is this a Steltic output package?")
    return dest


def _run(cmd, log, env=None, cwd=None):
    t0 = time.time()
    print(">>", " ".join(cmd), flush=True)
    with open(log, "a", encoding="utf-8") as lf:
        lf.write("\n$ " + " ".join(cmd) + "\n"); lf.flush()
        p = subprocess.run(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, cwd=cwd)
    return dict(returncode=p.returncode, seconds=round(time.time() - t0), log=log)


def cmd_run(a):
    job = _unpack(a.package, a.out)
    py = sys.executable
    env = dict(os.environ)
    if a.steltic_engine:
        env["STELTIC_ENGINE_DIR"] = os.path.abspath(a.steltic_engine)
    if getattr(a, "analyses", None):
        # owner 2026-12-08: each analysis is optional -- record the user's choice (the completeness gate judges only
        # these) and run them; --only / --skip still narrow a re-run without changing the choice
        from nlrha.india_authority import write_selected_analyses
        chosen = write_selected_analyses(job, a.analyses)
        print(">> analyses chosen: %s (recorded in nl_analyses.json)" % ", ".join(chosen))
        if not a.only:
            a.only = list(chosen)
    steps = [s for s in STEPS if (not a.only or s in a.only) and s not in (a.skip or [])]
    status = dict(job=job, started=time.strftime("%Y-%m-%dT%H:%M:%S"), steps={})
    log = os.path.join(job, "snl_run.log")
    # The component parameters: the file `snl collect` wrote for THIS project when it exists (the IS
    # specification values read out of the IS corpus; hinge backbones labelled modelling assumptions), else
    # what --params names, else the repository placeholder. Collect first is the point: the analyses then
    # run on cited IS values and the reports need no re-issue.
    from . import collect as _C
    collected = os.path.join(job, _C.OUT_NAME)
    params_path = os.path.abspath(a.params) if a.params else (collected if os.path.exists(collected) else None)
    if params_path:
        print(">> component parameters: %s%s" % (params_path, " (collected from the corpus)" if params_path == collected else ""))
    else:
        print(">> component parameters: repository placeholder -- run `snl collect` first to read the IS values from the corpus")
    params = ["--params", params_path] if params_path else []
    from .compare import _is_india_job
    india = _is_india_job(job)
    # NL-19: the India path uses no ASCE site class (IS soil type from the package) and always fibre plasticity in
    # both analyses -- pass neither the USA site class nor the USA NLRHA default (imk), which the India CLIs ignored.
    site = [] if india else ["--site-class", a.site_class]
    for s in steps:
        if s == "pushover":
            ge = ["--gravity-elastic", a.gravity_elastic] if getattr(a, "gravity_elastic", None) else []
            cmd = [py, "-m", "pushover", "run", job] + site + params + ge + (["--tail", a.tail] if a.tail else []) + (["--post-cap-ratio", str(a.post_cap_ratio)] if a.post_cap_ratio else [])
            plast = a.plasticity if a.plasticity else "fibre"
            nseg = a.member_nseg if a.member_nseg is not None else (4 if plast == "fibre" else 1)
            cmd += ["--plasticity", plast, "--member-nseg", str(nseg)]
        elif s == "nlrha":
            cmd = [py, "-m", "nlrha", "run", job, "--parallel", str(a.parallel), "--dt", str(a.dt), "--integrator", a.integrator, "--n", str(a.n_records)] + site + params
            if a.records_set: cmd += ["--records-set"] + list(a.records_set)
            if getattr(a, "gravity_elastic", None): cmd += ["--gravity-elastic", a.gravity_elastic]
            if getattr(a, "trim", None): cmd += ["--trim", a.trim]
            if a.target: cmd += ["--target", a.target]          # default None: nlrha picks is1893 (elastic, D6) for India
            if getattr(a, "level", None): cmd += ["--level", a.level]
            if a.site_hazard: cmd += ["--site-hazard", os.path.abspath(a.site_hazard)]
            if a.pulse_fraction is not None: cmd += ["--pulse-fraction", str(a.pulse_fraction)]
            if a.sf_bounds: cmd += ["--sf-bounds", a.sf_bounds]
            # Product rule 1: NLRHA starts ModIMK; fibre via mesh-converge ladder
            plast = a.plasticity if a.plasticity else ("fibre" if india else "imk")
            if india and plast not in ("fibre", "fiber"):
                print("!! India: NLRHA plasticity is always fibre (--plasticity %s ignored)" % plast); plast = "fibre"
            nseg = a.member_nseg if a.member_nseg is not None else (4 if plast in ("fibre", "fiber") else 1)
            cmd += ["--plasticity", plast, "--member-nseg", str(nseg)]
            if a.risk_category: cmd += ["--risk-category", a.risk_category]
        else:
            if not env.get("STELTIC_ENGINE_DIR"):
                status["steps"][s] = dict(returncode=None, skipped="STELTIC_ENGINE_DIR / --steltic-engine not set (the DDM regenerates the load combinations with Steltic's design_pipeline)")
                print("!! ddm skipped:", status["steps"][s]["skipped"]); continue
            cmd = [py, "-m", "steltic_ddm", "run", job, "--workers", str(a.parallel)] + (["--no-block"] if a.no_block else [])
            if a.risk_category: cmd += ["--risk-category", a.risk_category]
        status["steps"][s] = _run(cmd, log, env=env)
        print("   %s -> rc %s (%s s)" % (s, status["steps"][s]["returncode"], status["steps"][s]["seconds"]), flush=True)
        # NL-21: an elastic gravity member past first yield is promoted to fibre and the analysis re-run
        if india and s in ("pushover", "nlrha") and not getattr(a, "no_promote", False):
            from pushover import elastic_gravity as EG
            for rnd in range(1, 3):
                fl = flagged_elastic(job, s)
                if not fl or status["steps"][s].get("returncode") not in (0, None):
                    break
                EG.promote(job, fl, why="%s yield check, round %d" % (s, rnd), analysis=s)
                print(">> %s: %d elastic gravity member(s) above first yield -> promoted to fibre, re-running (%s)"
                      % (s, len(fl), ", ".join(str(t) for t in fl[:10])), flush=True)
                status["steps"][s] = _run(cmd, log, env=env)
                status["steps"][s]["promotion_round"] = rnd
                status["steps"][s]["promoted"] = fl
                print("   %s -> rc %s (%s s)" % (s, status["steps"][s]["returncode"], status["steps"][s]["seconds"]), flush=True)
    # comparison sheet + summary (whatever ran)
    from . import compare
    try:
        status["four_analyses"] = compare.build(job)
        print(">> four analyses:", status["four_analyses"])
    except Exception as ex:                                            # noqa: BLE001
        status["four_analyses_error"] = repr(ex); print("!! four_analyses failed:", ex)
    _hub(job)
    # the 16.1.4 design criteria draft, refreshed from whatever the run produced (cheap; no physics)
    if not a.no_criteria:
        try:
            from nlrha import design_criteria as DC
            docx, htmlp = DC.write(job, project=a.project, engineer=a.engineer, reviewer=a.reviewer, params_path=(os.path.abspath(a.params) if a.params else None), risk_category=a.risk_category)
            status["design_criteria"] = [docx, htmlp]; print(">> design criteria (16.1.4):", docx)
        except Exception as ex:                                        # noqa: BLE001
            status["design_criteria_error"] = repr(ex); print("!! design criteria failed:", ex)
    status["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    json.dump(status, open(os.path.join(job, "snl_run.json"), "w"), indent=1)
    bad = [s for s, v in status["steps"].items() if v.get("returncode") not in (0, None)]
    print(">> done.", ("FAILED steps: " + ", ".join(bad) + " (see snl_run.log)") if bad else "all steps completed.", "Outputs in", job)
    return 1 if bad else 0


def flagged_elastic(job, step) -> list:
    """Elastic gravity members above first yield in the packages `step` just wrote (NL-21)."""
    rels = (["pushover/pushover_package.json"] if step == "pushover"
            else ["nlrha/DBE/nlrha_package.json", "nlrha/MCE/nlrha_package.json"])
    out = set()
    for r in rels:
        try:
            d = json.load(open(os.path.join(job, r), encoding="utf-8"))
        except Exception:
            continue
        out |= {int(t) for t in ((d.get("elastic_members") or {}).get("flagged_elastic") or [])}
    return sorted(out)


def _hub(job):
    try:                                                         # NL-32: India pushover viewer (full data, else lite)
        from pushover import viewer3d_india as V3I
        V3I.ensure(job)
    except Exception:
        pass
    try:
        from pushover import viewer_core as VC
        VC.write_hub(job)
    except Exception:
        pass


def cmd_report(a):
    from . import compare
    job = os.path.abspath(a.job)
    print(">> four analyses:", compare.build(job)); _hub(job)
    _refresh_india_reports(job)


def _refresh_india_reports(job):
    """Second wave (report-only): the record-set disclosure and the record-count wording in the stored NLRHA reports
    and viewer, and the shed base-shear note in the stored pushover report -- rewritten from the stored packages, no
    re-analysis, idempotent. Never fails the report."""
    try:
        from .compare import _is_india_job
        if not _is_india_job(job):
            return
        from .shed import shed_basis
        sb = shed_basis(job)
        sb = sb if sb.get("shed") else None
        if os.path.isdir(os.path.join(job, "nlrha")):
            from nlrha import record_set as RSET
            ch = RSET.refresh_reports(os.path.join(job, "nlrha"), shed=sb)
            if ch:
                print(">> NLRHA reports refreshed (record set):", len(ch), "file(s)")
        if os.path.isdir(os.path.join(job, "pushover")):
            from pushover.report_india import refresh_report
            if refresh_report(os.path.join(job, "pushover"), sb):
                print(">> pushover report refreshed (stop messages in mm%s)" % ("; shed: Vmax/W first" if sb else ""))
    except Exception as ex:                                            # noqa: BLE001
        print("   report refresh skipped:", ex)


def cmd_revise(a):
    from . import revise
    revise.run(a.job)


def cmd_collect(a):
    from . import collect
    r = collect.run(a.job, out_name=a.out, emit=collect.Emitter(), prepare=getattr(a, "prepare", False),
                    answers=getattr(a, "answers", None))
    if r.get("prepared"):
        return 3
    return 0 if r["ok"] else 2


def cmd_inspect(a):
    job = _unpack(a.package, a.out)
    subprocess.run([sys.executable, "-m", "pushover", "inspect", job])


def main(argv=None):
    ap = argparse.ArgumentParser(prog="snl", description="Steltic_nonlinear: Pushover + NLRHA + DDM on one Steltic package, then the four-analyses sheet.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run"); r.add_argument("package"); r.add_argument("--out", help="folder to unpack a .zip into (default: next to the zip)")
    r.add_argument("--steltic-engine", help="path to steltic/steel_engine (or set STELTIC_ENGINE_DIR); required by the DDM step")
    r.add_argument("--params", help="component-parameter file (default: <job>/hinge_params_collected.json written by `snl collect`, else the repository India file pushover/hinge_params.json -> the COMPLETE gate refuses: IS values not collected)")
    r.add_argument("--only", nargs="*", choices=STEPS); r.add_argument("--skip", nargs="*", choices=STEPS)
    r.add_argument("--analyses", nargs="+", choices=STEPS, help="the analyses chosen for this building (each is optional: "
                   "IS 800 / IS 1893 require none); recorded in nl_analyses.json so the completeness gate judges only these")
    r.add_argument("--parallel", type=int, default=2); r.add_argument("--dt", type=float, default=0.01); r.add_argument("--integrator", default="hht", choices=["hht", "newmark"])
    r.add_argument("--n-records", type=int, default=11); r.add_argument("--site-class", default="D", help="ASCE site class (USA only; the India path uses the IS soil type of the package)"); r.add_argument("--risk-category", choices=["I", "II", "III", "IV"])
    r.add_argument("--tail", choices=["auto", "fine_step", "arclength", "none"]); r.add_argument("--post-cap-ratio", type=float, help="tail-protocol rung 3 (disclosed modelling change)")
    r.add_argument("--no-block", action="store_true", help="DDM: do not write the ddm_analysis block into calc_package.json")
    r.add_argument("--no-promote", action="store_true", help="India: do not promote elastic gravity members that exceed first yield to fibre and re-run (NL-21)")
    r.add_argument("--gravity-elastic", choices=["on", "off"], help="India: gravity-only members elastic with a yield check (default on; NL-21)")
    r.add_argument("--trim", choices=["arias5-95", "none"], help="India NLRHA record trimming (default arias5-95; NL-21)")
    r.add_argument("--plasticity", default=None, choices=["fibre", "fiber", "imk"], help="override plasticity (USA defaults: NSP fibre, NLRHA imk; India: fibre always)")
    r.add_argument("--member-nseg", type=int, default=None, help="member subdivisions (default 4 fibre / 1 imk)")
    r.add_argument("--records-set", nargs="*", default=None, help="NLRHA record set folder(s): indexed sets and/or user folders of PEER .AT2 / CSV pairs (default: the shipped P-695 far-field set)")
    r.add_argument("--target", default=None, choices=["is1893", "code", "mcer", "cs"], help="NLRHA scaling target (default: is1893 elastic DBE/MCE for India; code for USA scaffolding)")
    r.add_argument("--level", default=None, choices=["DBE", "MCE", "both"], help="India NL hazard level(s) (default both)")
    r.add_argument("--site-hazard", help="site_hazard.json from `nlrha hazard` (default <job>/nlrha/site_hazard.json)")
    r.add_argument("--pulse-fraction", type=float, default=None, help="share of the suite reserved for pulse-type records")
    r.add_argument("--sf-bounds", help="NLRHA: keep records whose shape-fit scale factor lies in lo-hi, e.g. 0.25-4")
    r.add_argument("--no-criteria", action="store_true", help="do not write the 16.1.4 design criteria draft at the end of the run")
    r.add_argument("--project", help="project name for the design criteria document"); r.add_argument("--engineer"); r.add_argument("--reviewer")
    fb = sub.add_parser("feedback", help="the three re-design loops back to HR Steel: plan (and optionally run) one, or promote a verified candidate")
    fb.add_argument("job"); fb.add_argument("--loop", choices=["drift", "resize", "mechanism"], help="which loop to plan / run")
    fb.add_argument("--run", action="store_true", help="send the brief to HR Steel and verify (needs --steltic-url)")
    fb.add_argument("--steltic-url", default=os.environ.get("STELTIC_URL", ""), help="HR Steel server (default $STELTIC_URL)")
    fb.add_argument("--building", help="HR Steel job name of the design of record (default: the job folder name)")
    fb.add_argument("--verify", default="full", choices=["full", "quick", "none"]); fb.add_argument("--parallel", type=int, default=2)
    fb.add_argument("--option", action="append", default=[], help="threshold override key=value (see snl/feedback.py DEFAULTS)")
    fb.add_argument("--promote", help="loop id whose verified candidate becomes the design of record")
    fb.add_argument("--steltic-engine", help="path to steltic/steel_engine for the DDM re-check (or STELTIC_ENGINE_DIR)")
    mc = sub.add_parser("mesh-converge", help="fibre mesh-convergence ladder (NSP/NLRHA/DDM) with JSON scorecard")
    mc.add_argument("package"); mc.add_argument("--analyses", nargs="+", default=["nsp", "nlrha", "ddm"], choices=["nsp", "nlrha", "ddm", "pushover"])
    mc.add_argument("--out"); mc.add_argument("--steltic-engine"); mc.add_argument("--params")
    mc.add_argument("--tol", type=float, default=0.10, help="relative stop band on primary metrics (default 0.10 = 10%%)")
    mc.add_argument("--max-rungs", type=int, default=4); mc.add_argument("--site-class", default="D")
    mc.add_argument("--risk-category", choices=["I", "II", "III", "IV"]); mc.add_argument("--n-records", type=int, default=11)
    mc.add_argument("--parallel", type=int, default=1); mc.add_argument("--dt", type=float, default=0.01)
    mc.add_argument("--dry-run", action="store_true", help="print rung plan + stop-rule only; no OpenSees")
    mc.add_argument("--early-abort-nc", type=int, default=2, help="NLRHA: abandon suite after N NC records (product default 2)")
    mc.add_argument("--rigid-end-offset", type=float, default=None, help="HR DDM rigid end offset fraction")
    mc.add_argument("--no-rigid-end-offset", action="store_true")
    p = sub.add_parser("report"); p.add_argument("job")
    rs = sub.add_parser("revise", help="re-issue the reports with the IS corpus behind them: needs review.md "
                                       "from the Review tab, re-asks IS 1893 / IS 800 through RAG_API_URL (the IS corpus), "
                                       "records every passage and replaces the placeholder wording with the citation")
    rs.add_argument("job")
    co = sub.add_parser("collect", help="read the IS specification values the analyses rely on (IS 2062 fy / fu, IS 18168 Ry / Ru, "
                                        "the IS 800 joint-rotation capacity (Section 12 in 2007, Section 18 in 2026), IS 1893 Z / I / Sa/g / damping) out of the IS "
                                        "corpus (RAG_API_URL) for this building and write hinge_params_collected.json; the hinge "
                                        "backbones stay modelling assumptions. Do this BEFORE `run`.")
    co.add_argument("job"); co.add_argument("--out", default="hinge_params_collected.json", help="file name written into the job folder")
    co.add_argument("--prepare", action="store_true", help="fetch the IS passages (deterministic retrieval) and write "
                    "collect_request.json / .md for a transcriber; nothing is collected (exit 3)")
    co.add_argument("--answers", help="SCRIPTED transcriber: an answers file {group: {field: {value, quote}}} filled from "
                    "collect_request.json; every value is still checked against the fetched passages")
    i = sub.add_parser("inspect"); i.add_argument("package"); i.add_argument("--out")
    rv = sub.add_parser("review", help="the model reads what the run measured, looks the governing clauses up in the standards (RAG_API_URL) and writes review.md / review.html")
    rv.add_argument("job"); rv.add_argument("--focus", default="", help="what the engineer wants the review to concentrate on")
    rv.add_argument("--no-standards", action="store_true", help="do not query the standards server; clauses come from the model's memory, marked UNVERIFIED")
    rv.add_argument("--max-searches", type=int, default=0, help="cap the standards searches the model may make; 0 (the default) is no cap -- it searches as often as the review needs")
    a = ap.parse_args(argv)
    if getattr(a, "job", None) and os.path.isdir(str(a.job)):
        from . import is800 as _ED
        _ED.use_job(a.job)                          # the IS 800 edition of the HR package (2007 / 2026)
    if a.cmd == "mesh-converge":
        from mesh_convergence.driver import main as mc_main
        return mc_main(a)
    if a.cmd == "review":
        from .review import cmd_review
        return cmd_review(a)
    return {"run": cmd_run, "report": cmd_report, "revise": cmd_revise, "collect": cmd_collect,
            "inspect": cmd_inspect, "feedback": cmd_feedback}[a.cmd](a)


def cmd_feedback(a):
    from . import feedback as F, loop as L
    job = os.path.abspath(a.job)
    if a.promote:
        st = L.promote(job, a.promote, a.steltic_url, base_building=a.building, on_log=lambda s_: print(">>", s_))
        print(">> design of record:", st["status"], st.get("archived")); return 0
    opts = {}
    for kv in a.option:
        k, v = kv.split("=", 1); opts[k] = float(v)
    jd = F.read_job(job)
    print(json.dumps(F.status(jd), indent=1))
    kinds = [a.loop] if a.loop else list(F.LOOPS)
    for k in kinds:
        p = F.plan(jd, k, opts)
        print("\n== %s: %s" % (k, "ELIGIBLE" if p["eligible"] else "not eligible -- " + "; ".join(p["reasons"])))
        if k == "drift": print(json.dumps(p["numbers"], indent=None))
        if k == "resize": print("\n".join("  %-24s %-9s %-9s %s" % (r["id"], r["verdict"], r["proposed"] or "", r["reason"][:80]) for r in p["rows"]))
        if k == "mechanism": print("  storeys:", [(s_["level"], s_["col_yielded"]) for s_ in p["storeys"]], " panel zone:", bool(p["panel_zone"]))
        print("\n" + p["brief"])
    if a.run:
        if not a.loop:
            sys.exit("--run needs --loop")
        lp = L.Loop(job, a.loop, options=opts, verify=a.verify, hr_url=a.steltic_url, base_building=a.building, engine_dir=a.steltic_engine,
                    parallel=a.parallel, on_event=lambda ev: print("  [%s] %s" % (ev.get("type"), ev.get("text") or ev.get("status") or (ev.get("step") or {}).get("name", ""))))
        lp.start(); lp.join()
        st = lp.state
        print(">> loop %s: %s (%s)" % (lp.id, st["status"], (st.get("comparison") or {}).get("verdict_text") or st.get("error")))
        return 0 if st.get("passed") else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
