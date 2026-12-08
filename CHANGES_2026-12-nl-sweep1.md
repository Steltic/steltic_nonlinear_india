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
