"""Resolve the edition recorded in a design configuration or calculation package."""
import re

import math
import json
from pathlib import Path


def design_edition(cfg):
    # Saved models predating the fourth revision did not store an edition.
    edition = str((cfg or {}).get("is800_edition", "2007")).strip()
    if edition not in ("2007", "2026"):
        raise ValueError("is800_edition must be '2007' or '2026'")
    return edition


def apply_job_edition(cfg, job_dir):
    """Use the model, the unit or parent job record, then the historical default."""
    root = Path(job_dir)
    path = root / "is800_basis.json"
    if not path.exists() and root.parent.name == "units":
        path = root.parent.parent / "is800_basis.json"
    if "is800_edition" not in cfg and path.is_file():
        with path.open(encoding="utf-8") as source:
            saved = json.load(source)
        if not isinstance(saved, dict) or "is800_edition" not in saved:
            raise ValueError("is800_basis.json must identify the job's IS 800 edition.")
        cfg["is800_edition"] = design_edition(saved)
    return design_edition(cfg)


def corrugated_web(spec):
    return bool(spec.get("corrugated_web") or
                any("corrugat" in str(spec.get(key, "")).lower() for key in ("type", "web_type", "web_profile")))


MEMBER_CLAUSE = "IS 800:2026 10.8–10.9, 13–16"
REVIEW = ("Fourth-revision review is open for the frame analysis under 11.7, connection limit states outside "
          "the implemented base and seismic checks, and applicable fire, temperature and fabrication provisions. "
          "Calculations labelled IS 800:2007 are reference calculations for that edition.")


def second_order_method(lambda_cr, lambda_p, *, clad, includes_cladding_stiffness):
    """Required treatment for one loading case, using the two frame groups of 11.7.1."""
    if (not isinstance(clad, bool) or not isinstance(includes_cladding_stiffness, bool)
            or not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in (lambda_cr, lambda_p))):
        return {"found": False, "cite": "IS 800:2026 11.6–11.7",
                "reason": "Declare cladding, stiffness assumptions, and both positive load factors."}
    simple, amplified = (10, 4.6) if clad and not includes_cladding_stiffness else (20, 5.75)
    ratio = lambda_cr/lambda_p
    if ratio >= simple:
        method = "first-order permitted"
    elif ratio >= amplified:
        method = "amplification or second-order analysis"
    else:
        method = "second-order analysis required"
    return dict(found=True, ratio=ratio, method=method, cite="IS 800:2026 11.7.1–11.7.3")


def analysis_review(cfg, combinations):
    """Expose per-combination stability evidence independently of the OpenSees transformation label."""
    basis = cfg.get("is800_second_order") or {}
    factors = basis.get("load_factors_by_combo") or {}
    missing = []
    rows = {}
    for case in combinations:
        label = case.get("label") if isinstance(case, dict) else case[0]
        item = factors.get(label) or {}
        row = second_order_method(item.get("lambda_cr"), item.get("lambda_p"), clad=basis.get("clad"),
                                  includes_cladding_stiffness=basis.get("includes_cladding_stiffness"))
        if row["found"]:
            rows[label] = row
        else:
            missing.append(label)
    return {"stability": {"cite": "IS 800:2026 11.7", "by_combination": rows, "missing": missing},
            "fire": {"cite": "IS 800:2026 10.3, Table 4 and 22",
                     "imposed_factor_storage": 1.0, "imposed_factor_other": 0.5,
                     "status": "Check restrained expansion and temperature-dependent material strength/stiffness."},
            "temperature": {"cite": "IS 800:2026 10.5", "status": "Check site temperature range, restraint and differential exposure."}}


# ---------------------------------------------------------------------------------------------- clause labels (S13)
# IS 800:2007 clause numbers whose 2026 text was compared and found to carry the same rule, renumbered (Dec 2026,
# phase 3 of the IS 800:2026 fix; corpus IS_800_2026 sections index).  A 2007 label is translated only when every
# clause number in it maps; anything else keeps its 2007 label and stays in the fourth-revision review.
CLAUSE_2007_TO_2026 = {
    "10": "17", "12.7": "18.7", "12.8": "18.8",
    "6.2": "13.2", "6.3": "13.3", "6.4": "13.4", "6.4.1": "13.4.1", "6.4.2": "13.4.2",
    "7.3.4.1": "14.3.4.1",
    "8.4.2": "15.4.2", "8.4.2.2": "15.4.2.2",
    "9.3.1.2": "16.3.1.2",
    "10.6": "17.6", "10.7": "17.7",
    "10.5.7": "17.5.7", "10.5.7.1": "17.5.7.1", "10.5.7.1.1": "17.5.7.1", "10.5.7.1.2": "17.5.7.1",
    "10.5.7.2": "17.5.7.2", "10.5.10": "17.5.10", "10.5.10.1": "17.5.10.1", "10.5.10.2": "17.5.10.2",
    "12.2.3": "18.2.3", "12.4.1": "18.4.1", "12.4.2": "18.4.2", "12.4.3": "18.4.3",
    "12.5.2": "18.5.2", "12.5.2.1": "18.5.2.1", "12.5.2.2": "18.5.2.2",
    "12.7.2.3": "18.7.2.3", "12.7.2.5": "18.7.2.5",
    "12.7.3": "18.7.3", "12.7.3.1": "18.7.3.1", "12.7.3.2": "18.7.3.2", "12.7.3.3": "18.7.3.3", "12.7.3.4": "18.7.3.4",
    "12.8.2.4": "18.8.2.4",
    "12.10.2.1": "18.10.4.1(a)", "12.10.2.2": "18.10.4.1(b)", "12.10.2.3": "18.10.4.1(c)",
    "12.10.2.4": "18.10.4.1(d)", "12.10.2.5": "18.10.4.1(e)",
    "12.11.2.3": "18.11.2.3", "12.11.2.4": "18.11.2.4",
}
# whole sub-clause families with the same numbering in both editions (tension members, fastener layout, bearing and
# friction grip bolts)
CLAUSE_FAMILIES_2007_TO_2026 = (("6.2", "13.2"), ("6.3", "13.3"), ("6.4", "13.4"),
                                ("10.2", "17.2"), ("10.3", "17.3"), ("10.4", "17.4"))
# IS 800:2026 has no 18.8.3: SCBF connections are designed to IS 18168:2023 10.4 (owner ruling S13)
SCBF_CONNECTION_2026 = {"12.8.3": "10.4", "12.8.3.1": "10.4.1", "12.8.3.2": "10.4.1",
                        "12.8.3.3": "10.4.3(a)", "12.8.3.4": "10.4.2 / 10.4.4"}

_NUM = r"\d+(?:\.\d+)*"
_TAG = r"(?:\s*\([^)]*\))?"                 # a parenthetical tag after a number, e.g. '(D-T10)', kept as written
_CLAUSE_RE = re.compile(r"IS 800:2007 (%s%s(?:\s*(?:/|,|and|&|at|\+)\s*%s%s)*)" % (_NUM, _TAG, _NUM, _TAG))
_TOKEN = re.compile(r"\([^)]*\)|%s" % _NUM)


def _map_clause(num):
    if num in CLAUSE_2007_TO_2026:
        return CLAUSE_2007_TO_2026[num]
    for old, new in CLAUSE_FAMILIES_2007_TO_2026:
        if num == old or num.startswith(old + "."):
            return new + num[len(old):]
    return None


def translate_clause(text):
    """'IS 800:2007 12.7.3.2 / 6.4.1' -> 'IS 800:2026 18.7.3.2 / 13.4.1'.  SCBF 12.8.3.x numbers become IS 18168:2023
    10.4.x (no 18.8.3 in 2026).  A label with any clause number that does not map is returned unchanged."""
    if not isinstance(text, str) or "IS 800:2007" not in text:
        return text

    def sub(m):
        body = m.group(1)
        toks = [t for t in _TOKEN.finditer(body) if not t.group().startswith("(")]
        nums = [t.group() for t in toks]
        if any(n not in SCBF_CONNECTION_2026 and _map_clause(n) is None for n in nums):
            return m.group(0)
        out, pos, std = [], 0, None
        for n in toks:
            out.append(body[pos:n.start()])
            new_std, num = (("IS 18168:2023", SCBF_CONNECTION_2026[n.group()]) if n.group() in SCBF_CONNECTION_2026
                            else ("IS 800:2026", _map_clause(n.group())))
            out.append(num if new_std == std else new_std + " " + num)
            std, pos = new_std, n.end()
        out.append(body[pos:])
        return "".join(out)
    return _CLAUSE_RE.sub(sub, text)


def translate_clauses(obj, keys=("clause", "limit_state", "cited")):
    """Translate the clause labels of a 2026 result in place (dicts and lists, recursively).  Only the label keys are
    touched; free text (cites, notes, reasons) is left as written."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, str):
                obj[k] = translate_clause(v)
            elif isinstance(v, (dict, list)):
                translate_clauses(v, keys)
    elif isinstance(obj, list):
        for v in obj:
            translate_clauses(v, keys)
    return obj
