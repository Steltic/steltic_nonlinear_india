# NL sweep 1 (2026-12) -- IS 800:2026 golds Ex1-Ex10 through pushover, NLRHA and DDM

Engine test sweep: every 2026 gold building run through all three analyses, one at a time; engine problems fixed and
re-run, no re-design (a building that correctly fails an analysis is reported as failed for sweep 2).

## Ex10 (SCBF big box, flexible roof diaphragm, Indore)

* **NL-39 DDM: per-element column restraints from `member_overrides`.** All 25 GMNIA combinations stopped at the same
  gravity level (~1.0 (DL + LL); 1.5DL+1.5LL at lambda 0.66) whatever the lateral load: the four wall gravity columns
  NPB330X160X57.01 buckled about the minor axis over 9.5 m. The HR design holds them on the girts at 2.375 m through
  `member_overrides['e<tag>']['Ly_mm']` (HR KL/r 68.8; `K_factors['gravity_col']['Ky']` = 1), which the rolled-shed
  restraint plan (NL-38) did not read. `peb_restraints.rolled_source` now takes, per column element, the shorter of
  Ky x L and the element's `Ly_mm` override; where the element's `LLT_sag_mm` and `LLT_hog_mm` are both <= that spacing
  (both flanges held) the stations are lateral + torsional, else lateral only. Ex10: 20 column elements, 60 lateral +
  60 torsional stations at 2.375 / 4.75 / 7.125 m; gravity 1.5DL+1.5LL reaches lambda 1.25 (plateau), every combination
  passes 1.0, B-1.2 satisfied, gate COMPLETE.
* **Flexible diaphragm disclosure.** A design that declares its roof diaphragm flexible (`cfg diaphragm_7_6_4.declared`
  / `diaphragm`) is disclosed in the complete-gate disclosures (`diaphragm_flexible_modelled_rigid`) and in the
  pushover, NLRHA and DDM reports: the nonlinear models tie the roof with a rigid diaphragm.

## Ex9 (gable warehouse SMF + SCBF, snow, Shimla) -- before the run

* **NL-39b: `member_overrides` resolved as the HR engine resolves them.** The 2026 Ex9 cfg declares its out-of-plane
  lengths per role and section (`'gravity_col:NPB400X180X66.31'` Ly_mm 3000, `'roof:WPB360X370X197.66'` LLT_hog_mm
  3000) with `K_factors` Ky = 1 and no cfg `LLT_hog_mm`; NL-39 read only `e<tag>` keys, and the rafter fly-brace
  spacing only from `LLT_hog_mm['roof']` -- the GMNIA would have left the columns free over their height and the
  rafters free over ~49 m. `peb_restraints.member_override` now resolves `<SECTION>` < `column|beam|brace:<SECTION>`
  < `<kind>:<SECTION>` < `<role>:<SECTION>` < `e<tag>` field by field (steltic_india
  `design_pipeline.member_override`); an override Ky wins over `K_factors`; a shed without a roof `LLT_hog_mm` takes
  the rafter fly-brace spacing from the shortest rafter override `LLT_hog_mm`. Ex9: 72 rafter fly braces at 3 m along
  the slope (as the 2026-10 gold), 54 column stations on 29 elements; Ex10 unchanged.

## Ex9 (gable warehouse SMF + SCBF, snow, Shimla) -- first run: gate complete, pushover Y stalled

* **NL-40: side-by-side diaphragm levels (a lean-to beside the hall).** Pushover Y stopped on non-convergence at
  roof u = 12 mm (peak 2821 kN reported as a lower bound) with the lean-to roof (level 1, 5 m) at 3 m: the governing
  Y mode (mode 2, 42 % mass) is the lean-to's sway (hall-roof ordinate 0.09 of the lean-to's); pushing the hall roof
  could not follow the lean-to's single SCBF bay past its peak.
  * `nonlinear_model.modal_pattern` normalises the mode at the CONTROL level -- the level with the largest ordinate
    (the top level unless another moves >= 5 % more); `pushover()` pushes that level's master, the max drift is a
    fraction of its height, and the run records `control` (level, z, is_top, ordinates). The report states it
    ("Control node" note; the response table's column becomes "control level (mm)").
    Ex9 Y re-run: 185 steps to 10 % of the lean-to height without a halving (20 s); Vmax 2834 kN (15.9 VB), plateau;
    IS-MCE δt 12.6 mm, 4 braces buckled, max drift 0.38 %.
  * Storey drift per COLUMN CHORD (`drift_chords` / `chord_drifts`): per level, max |u_top - u_bottom| / dz over the
    columns from that level down to the next diaphragm level or a support (edge columns included); a level no column
    reaches keeps the stacked chord. Pushover (`rec['story_drift']`, `postprocess._drifts`, viewer frames `dr`) and
    NLRHA (peak and residual drifts) use it. The stacked reading (u_k - u_k-1) / h_k measured the hall roof against
    the lean-to beside it, and the pushover's signed `max` hid a negative drift.

## Ex6 (OMF warehouse with mezzanine, Hyderabad) -- first run: DDM stopped at the transfer gate

* **NL-41: released columns (fixed bases pinned about the weak axis, `-releasey` on 20 columns).**
  * DDM: the GMNIA was 35-90 % softer than the HR model (T1 1.30 s against 0.963 s; ELF roof displacement 1.6-1.9 x)
    and the transfer gate stopped the run. A released column keeps its strong-axis base fixity through the end-pin
    zeroLength, whose rotational spring K_ROT = 1e10 is rigid in kip-in but is a quarter of 4 E I / L of a WPB320
    column in the India N-mm model. `GMNIAModel._pin_mats`: in N-mm the pin's rigid DOFs are 1000 x the member's own
    E A / L and 4 E I_max / L (as the EBF link springs); kip-in unchanged. Ex6 GMNIA periods now 0.964 / 0.595 /
    0.557 s against the HR 0.963 / 0.595 / 0.556 s.
  * Pushover and NLRHA: the fibre model read only the MAJOR-axis release, so every Ex6 base was fixed both ways
    (`released_ends=0`; T1x 0.84-0.86 s against the HR 0.96 s). `fibre_model` now pins the minor-axis rotation too
    (a column's other horizontal axis, a beam's vertical axis). Ex6 pushover: 20 released ends, T1 1.007 / 0.612 s.

## NL-42 -- Ex1: the NL tools rebuild the sized design, not the PEB gold (PR #29)

* The PEB jobs the sizer designed (Ex1-Ex5) keep the PRE-SIZING `cfg.py`; the design ran it with the sizer's
  `variant.json` constant overrides (sections, R) and `cfg_patch` (edition, NDF system), and recorded the result in
  `design/cfg_snapshot.json` and `model_opensees.py`. `ingest.load_cfg` executed `cfg.py` alone, so the HR gravity
  record (`nl_hr_gravity.json`) and the DDM's restraint reading used the gold: Ex1's ridge struts carried the
  CHS114.3X3.6 self-weight (0.096 N/mm) where the design has CHS139.7X4.5 (0.147 N/mm), and the DDM gravity-transfer
  gate failed on them (M ratio 0.655).
* `load_cfg` now applies the overrides to `cfg.py` (the sizer's own AST rule; a missing name fails), registers any
  sizer rods, applies `cfg_patch`, then takes every `cfg_snapshot.json` value `cfg.py` also defines with another value
  (callables and the runtime records `present` / `load_plan` / `_*` kept, Python shapes restored). What it did is in
  `cfg['_nl_design_state']` and in the HR gravity record's `design_state`. `variant.json` is part of the record's
  input hash. Jobs without a sizer record are unchanged (Ex6-Ex10: no snapshot value differs except `present`).

## NL-43 -- Ex4: the gravity-transfer gate copies the HR transformations (PR #30)

* The gate (and the imposed-load-reduction plan) built the elastic GMNIA with P-Delta on EVERY member. The HR static
  model it is compared with (`static_model.build_static`, `model_opensees.py`) has P-Delta columns and LINEAR beams.
  On a pitched PEB rafter the P-Delta beams add rafter thrust x apex sag: every PEB rafter ran 1-7 % above the HR
  moments, rising along the taper towards the inflection point (Ex1 1.013-1.028, Ex3 1.018-1.053 -- passed only on
  the noise floor, Ex4 1.027-1.066 -- 22 WI492 segments at 1.052-1.054, gate failed).
* `GMNIAModel(transf_type="HR")` takes each geomTransf tag's type from the HR replay (columns tags 1/2, beams tag 3
  for the GMNIA beams and deck beams, braces from the HR brace members; HR convention P-Delta / Linear when the replay
  has none). `gravity_gate` and `imposed_reduction.build_plan` use it. The DDM sweeps keep Corotational; the transfer
  gate (small-load elastic) is unchanged. NL-15's reason for leaving Corotational (no deck-beam catenary) still holds.

## NL-44 -- a recovered descending branch is not a lower bound (PR #30)

* Four copies of the "lower bound" rule (pushover report, 3-D viewer via the report, `snl.compare`,
  `scripts/build_site_index.py`) flagged every stop reason starting with "solver" -- also when the tail ladder then
  captured the descending branch (tail status `captured`). IN_Ex2 X (solver stop at 162 mm, fine_step on to 404 mm,
  V = 78 % of Vmax) was reported "a lower bound ... the peak is not established". One rule now
  (`vmax_policy.full_lower_bound`): tail `lower_bound` -> yes; captured / component_limit / max_drift / not_needed ->
  no; no tail status -> a solver stop is. The recovered stop reason names where the tail ended
  ("... recovered by fine_step to u = 404 mm (V = 78% of Vmax)").

## NL-45 -- Ex8: a plausible step across lambda = 10 is the sweep ceiling, not a runaway (PR #31)

* IN_Ex8 (SMF portal, wind-governed, Chennai): 0.9DL +/- 1.5EQ_X climbed smoothly to lambda 9.9955 at 1.3 % drift
  (917 converged steps after the NL-30 retry, no failed step); the next step (10.004) broke the NL-36 bound
  `|lambda| > 10` and was discarded as a numerical runaway -> SOLVER_FAILURE, gate partial. The bound's premise ("no
  factored combination is carried 10 times over") does not hold for a small seismic load on a wind-designed portal
  (pushover Vmax 30 x VB).
* `solver.lambda_runaway`: beyond the ceiling is a runaway only with a one-step jump or after a step already beyond it
  (IN_Ex9's 0.71 -> 5 576 and -78 892 still are). A plausible step that crosses it is recorded as the peak and the
  sweep stops with termination `lambda_ceiling` -> NO_LIMIT_POINT ("the structure carries more than 10 x this
  combination"). The stored-results re-check (`cli._stored_runaway_index` / `reclassify_stored_run`) uses the same
  rule. Ex8: both runs NO_LIMIT_POINT at lambda 10.03, no solver failures, gate complete.

## NL-46 -- interior member moments; DDM_CODE bumped (PR #32)

* Final pass, IN_Ex9: the gravity gate failed on roof rafter 64 (WPB360X370X197.66, 1.5DL+1.5LL+1.5SL) at 0.940.
  `member_forces` took each member's moment at its sub-element ENDS only; with the DDM's 2 beam sub-elements an
  interior sagging peak was missed (309.8 against the HR 329.5 kN-m; the HR samples 11 stations, nseg = 10). The
  blanket P-Delta of the gate before NL-43 (+2 %) had hidden it. `interior_peaks` adds each sub-element's interior
  extremum under its uniform load (the parabola through the end forces, x* = -V_i / w; exact for simply supported,
  fixed-fixed and propped spans). Gates with nsub (2,2,4): Ex9 worst 1.019, Ex4 0.995, Ex1 1.009, Ex10 1.000. The
  same forces feed the B-1.2 check at lambda = 1, which could read low the same way (unconservative).
* `scripts/run_gold_batch.sh` DDM_CODE "NL-26" -> "NL-46": PRs #25-#31 changed DDM results without bumping it, so the
  final pass kept every earlier DDM (Ex2 "ddm already done", no refresh queued).
