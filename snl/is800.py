"""is800.py -- the IS 800 edition of an India NL job (third revision 2007, fourth revision 2026).

The HR package records the edition its design used: design/calc_package.json `is800_edition` (steltic_india
is800_edition.design_edition), else <job>/is800_basis.json, else `is800_edition` in cfg.py. Packages that predate the
fourth revision carry none and are IS 800:2007 (the historical default, as in steltic_india).

Every analysis (pushover, NLRHA, DDM) and every report follows that edition:
  * job_edition(job) reads it; use_job(job) / set_edition(ed) make it the current edition of this process;
  * cite(key) / clause(key) give the clause of that edition ("IS 800:2026 15.2.1.2" / "15.2.1.2");
  * label() gives "IS 800:2007" or "IS 800:2026", stem() the corpus stem (IS_800_2007 / IS_800_2026).

All three nonlinear analyses are optional under both editions (IS 800:2026 11.1.1 and Annex B permit, never require,
them). Owner ruling (2026-12-08): the Annex B-1.1 scope -- members of compact section with full lateral restraint -- is
reported as information and never limits or blocks a run.
"""
from __future__ import annotations

import contextlib
import json
import os
import re

EDITIONS = ("2007", "2026")
DEFAULT = "2007"
_current = DEFAULT

# clause key -> (IS 800:2007, IS 800:2026). Renumbering of the fourth revision: Section 2 -> 9, 3 -> 10, 4 -> 11,
# 5 -> 12, 6 -> 13, 7 -> 14, 8 -> 15, 9 -> 16, 10 -> 17, 12 -> 18; Annex B keeps its number.
CLAUSES = {
    "methods": ("4.1.1", "11.1.1"),
    "notional": ("4.3.6", "11.3.6"),
    "second_order": ("4.4.2", "11.7"),
    "plastic": ("4.5", "11.5"),
    "E": ("2.2.4.1", "9.2.4.1"),
    "partial_factors": ("Table 4", "Table 4"),
    "gamma_m": ("Table 5", "Table 5"),
    "class_table": ("Table 2", "Table 2"),
    "effective": ("3.7.2(d)", "10.8.2(d)"),
    "tension": ("6.2", "13.2"),
    "tension_section": ("6", "13"),
    "compression": ("7.1.2", "14.1.2"),
    "curve": ("7.1.2.1", "14.1.2.1"),
    "compression_section": ("7", "14"),
    "alpha_table": ("Table 7", "Table 7"),
    "class_buckling_table": ("Table 10", "Table 10"),
    "truss_compression": ("7.2.4", "14.2.4"),
    "angle_one_leg": ("7.5.1.2", "14.5.1.2"),
    "continuous_members": ("7.5.3", "14.5.3"),
    "bending": ("8.2.1.2", "15.2.1.2"),
    "bending_section": ("8", "15"),
    "shear": ("8.4", "15.4"),
    "shear_area": ("8.4.1.1", "15.4.1.1"),
    "combined_section": ("9", "16"),
    "interaction": ("9.3.1.1", "16.3.1.1"),
    "connections_section": ("10", "17"),
    "seismic_section": ("Section 12", "Section 18"),
    "ocbf": ("12.7.1", "18.7.1"),
    "scbf": ("12.8.1", "18.8.1"),
    "ebf": ("12.9", "18.9.1"),
    "omf": ("12.10.1", "18.10.1"),
    "smf": ("12.11.1", "18.11.1"),
    "ndf": (None, "18.3.5 / 18.13"),
    "straightness": ("Table 34", "24.1"),
}

B11_QUOTE = {
    "2007": "IS 800:2007 B-1.1: 'For a frame, comprising members of compact section with full lateral restraint ...'",
    "2026": "IS 800:2026 B-1.1: 'For a frame, comprising members of compact section with full lateral restraint ...'",
}
B11_EQ = {
    "2007": ("IS 800:2007 B-1.1: advanced analysis for earthquake loads takes into account, as appropriate, the response "
             "history, torsional response, pounding against adjacent structures and strain rate effects."),
    "2026": ("IS 800:2026 B-1.1: advanced structural analysis for earthquake loads shall take into account provisions of "
             "IS 1893 (Part 1)."),
}
B12_QUOTE = {
    "2007": ("IS 800:2007 B-1.2: 'For the strength limit state, it shall be sufficient to satisfy the section capacity "
             "requirements of Section 8 ... Section 7 ... Section 9 ... Section 10.'"),
    "2026": ("IS 800:2026 B-1.2: 'For the strength limit state, it shall be sufficient to satisfy the section capacity "
             "requirements given under 15 for the members subjected to bending, under 14 for axial members, under 16 for "
             "combined forces and under 17 for connections.'"),
}
# owner ruling 2026-12-08: the B-1.1 scope is information, the nonlinear analyses are optional
B11_RULING = ("information only: the Annex B-1.1 scope (compact sections, full lateral restraint) does not limit or block "
              "this optional analysis (owner ruling, 2026-12-08)")


def check(edition) -> str:
    ed = str(edition if edition is not None else DEFAULT).strip()
    if ed not in EDITIONS:
        raise ValueError("is800_edition must be '2007' or '2026', not %r" % (edition,))
    return ed


def set_edition(edition) -> str:
    """Make `edition` the current IS 800 edition of this process (and of the corpus document 'IS800')."""
    global _current
    _current = check(edition)
    try:
        from snl import rag as _rag
        _rag.apply_edition(_current)
    except ImportError:                                          # pragma: no cover - snl always importable
        pass
    return _current


def edition() -> str:
    return _current


def fourth() -> bool:
    return _current == "2026"


@contextlib.contextmanager
def using(edition):
    """Temporarily make `edition` current (tests, re-rendering a stored result)."""
    before = _current
    set_edition(edition)
    try:
        yield _current
    finally:
        set_edition(before)


def label(ed=None) -> str:
    return "IS 800:%s" % check(ed or _current)


def stem(ed=None) -> str:
    return "IS_800_%s" % check(ed or _current)


def clause(key: str, ed=None) -> str | None:
    pair = CLAUSES[key]
    return pair[EDITIONS.index(check(ed or _current))]


def cite(key: str, ed=None) -> str:
    """'IS 800:2026 15.2.1.2' -- the clause of `key` in the current (or given) edition."""
    c = clause(key, ed)
    return "%s %s" % (label(ed), c) if c else label(ed)


def cites(*keys, ed=None) -> str:
    """'IS 800:2026 13.2, 14, 15.2.1.2' -- several clauses of one edition."""
    return "%s %s" % (label(ed), ", ".join(c for c in (clause(k, ed) for k in keys) if c))


def b11_quote(ed=None) -> str:
    return B11_QUOTE[check(ed or _current)]


def b11_eq(ed=None) -> str:
    return B11_EQ[check(ed or _current)]


def b12_quote(ed=None) -> str:
    return B12_QUOTE[check(ed or _current)]


def b12_basis(ed=None) -> str:
    """The clauses of the B-1.2 section-capacity check, as one citation."""
    e = check(ed or _current)
    return "%s Annex B-1.2 -> %s (Tdg), %s (section A·fy/gamma_m0), %s (Zp·fy/gamma_m0%s), %s (Av·fy/(sqrt3·gamma_m0)), " \
           "%s (linear interaction); gamma_m0 = 1.10 (%s)" % (
               label(e), clause("tension", e), clause("compression_section", e), clause("bending", e),
               ", <= 1.5 Ze·fy/gamma_m0" if e == "2026" else "", clause("shear", e), clause("interaction", e),
               clause("gamma_m", e))


# ---------------------------------------------------------------- the edition of a job
def _cfg_edition(path: str):
    try:
        txt = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return None
    m = re.search(r"""\bis800_edition\s*[=:]\s*["']?(2007|2026)\b""", txt)
    if m:
        return m.group(1)
    if re.search(r"\bis800_edition\s*=\s*EDITION\b", txt):           # cfg.py: EDITION = "2026" ... is800_edition=EDITION
        m = re.search(r"""^EDITION\s*=\s*["'](2007|2026)["']""", txt, re.M)
        if m:
            return m.group(1)
    return None


def job_edition(job) -> str:
    """The IS 800 edition of the HR package at `job` (a folder): calc_package.json, is800_basis.json, cfg.py, else
    2007. A nested unit (units/<stem>) falls back to its parent job's record."""
    root = str(job or "")
    roots = [root]
    parent = os.path.dirname(os.path.abspath(root))
    if os.path.basename(parent) == "units":
        roots.append(os.path.dirname(parent))
    for r in roots:
        cp = os.path.join(r, "design", "calc_package.json")
        if os.path.isfile(cp):
            try:
                with open(cp, encoding="utf-8") as f:
                    ed = (json.load(f) or {}).get("is800_edition")
            except (OSError, ValueError):
                ed = None
            if ed:
                return check(ed)
        bp = os.path.join(r, "is800_basis.json")
        if os.path.isfile(bp):
            try:
                with open(bp, encoding="utf-8") as f:
                    ed = (json.load(f) or {}).get("is800_edition")
            except (OSError, ValueError):
                ed = None
            if ed:
                return check(ed)
        ed = _cfg_edition(os.path.join(r, "cfg.py"))
        if ed:
            return check(ed)
    return DEFAULT


def use_job(job) -> str:
    """Make the edition of the HR package at `job` current; returns it."""
    return set_edition(job_edition(job))


def from_record(rec, default=None) -> str:
    """The edition a stored NL result was produced under (`is800_edition`), else `default` (else 2007)."""
    ed = (rec or {}).get("is800_edition") if isinstance(rec, dict) else None
    return check(ed or default or DEFAULT)


# ---------------------------------------------------------------- reference deformation capacity of a system
def _part_rotation(s: str, ed: str) -> dict:
    """IS 800 joint-rotation reference of one system (a REFERENCE value, never an acceptance limit -- D7)."""
    rows = []
    if "NDF" in s or "NON DUCTILE" in s or "NONDUCTILE" in s or "NON-DUCTILE" in s:
        if ed == "2026":
            return dict(value=None, system=s, refs=[],
                        note="IS 800:2026 18.3.5 / 18.13: non-ductile frame (R 1.5) -- no deformation capacity is stated; "
                             "the connections carry the full member capacity (18.13.3)")
        return dict(value=None, system=s, refs=[], note="non-ductile frame: not an IS 800:2007 Section 12 frame type")
    if "EBF" in s or "ECCENTRIC" in s:
        rows.append(dict(value=0.08, what="link rotation angle", clause="IS 18168:2023 12.3.3.1",
                         quote="The link rotation angle shall not exceed 0.08 rad."))
        return dict(value=None, system=s, refs=rows,
                    note="%s: EBF 'in accordance with specialist literature'; IS 18168 link value shown" % cite("ebf", ed))
    if "SMF" in s or "SMRF" in s or "SPECIAL MOMENT" in s:
        rows.append(dict(value=0.04, what="joint rotation", clause=cite("smf", ed),
                         quote="withstand inelastic deformation corresponding to a joint rotation of 0.04 radians"))
        rows.append(dict(value=0.04, what="storey drift angle (connections)", clause="IS 18168:2023 12.1.3.2",
                         quote="connections accommodate storey drift angle 0.04 rad"))
        return dict(value=0.04, system=s, refs=rows)
    if "SCBF" in s or "SPECIAL CONC" in s or "SBF" in s:
        rows.append(dict(value=0.04, what="joint rotation", clause=cite("scbf", ed),
                         quote="joint rotation of at least 0.04 radians without degradation"))
        return dict(value=0.04, system=s, refs=rows)
    if "OCBF" in s or "OBF" in s or "ORDINARY CONC" in s:
        rows.append(dict(value=0.02, what="joint rotation", clause=cite("ocbf", ed),
                         quote="joint rotation of at least 0.02 radians without degradation"))
        return dict(value=0.02, system=s, refs=rows)
    if "OMF" in s or "OMRF" in s or "ORDINARY MOMENT" in s or "PORTAL" in s:
        if ed == "2026":
            return dict(value=None, system=s, refs=[],
                        note="IS 800:2026 18.10.1: ordinary moment frames are 'expected to possess limited inelastic "
                             "deformation capacity' -- no joint-rotation value is stated (the 2007 0.02 rad was removed)")
        rows.append(dict(value=0.02, what="joint rotation", clause=cite("omf", ed),
                         quote="joint rotation of 0.02 radians without degradation in strength"))
        return dict(value=0.02, system=s, refs=rows)
    return dict(value=None, system=s, refs=[], note="system not mapped to an %s %s frame type" % (
        label(ed), clause("seismic_section", ed)))


def reference_rotation(system, ed=None) -> dict:
    """IS 800 joint-rotation reference of the SFRS (Section 12 in 2007, Section 18 in 2026). A combined system
    ("SMRF+SCBF", "OMRF+OCBF") gives the refs of every part; `value` is the smallest stated one and `parts` keeps
    each (NL-8). A part with no stated value (2026 OMF, NDF, EBF) shows None."""
    e = check(ed or _current)
    s = str(system or "").upper()
    parts = [x.strip() for x in re.split(r"\s*[+/&]\s*|\s+AND\s+", s) if x.strip()]
    if len(parts) > 1:
        subs = [_part_rotation(x, e) for x in parts]
        refs, seen = [], set()
        for sub in subs:
            for r in sub.get("refs") or []:
                k = (r.get("clause"), r.get("value"))
                if k not in seen:
                    seen.add(k)
                    refs.append(r)
        vals = [x["value"] for x in subs if x.get("value") is not None]
        notes = [x["note"] for x in subs if x.get("note")]
        out = dict(value=(min(vals) if vals else None), system=s, refs=refs,
                   parts={p_: x.get("value") for p_, x in zip(parts, subs)},
                   note="combined system: each part's %s %s reference; value = the smallest stated one" % (
                       label(e), clause("seismic_section", e)))
        if notes:
            out["note"] += "; " + "; ".join(notes)
        return out
    return _part_rotation(s, e)
