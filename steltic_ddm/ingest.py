"""
ingest.py -- read a finished Steltic (hot-rolled) job folder into a neutral model description.

Sources, in order of authority:
  1. model_opensees.py  -- the flat replay of every ops.* call Steltic issued: nodes, fixities, masses,
                           geomTransf vectors, elasticBeamColumn/Truss elements (with -releasey/-releasez),
                           rigidDiaphragm groups. Parsed line by line; the engine is NOT needed for this.
  2. design/member_schedule.csv -- ele_tag -> section label + member kind (the replay has properties only).
  3. design/calc_package.json   -- section/role groups + the agent's member-based D/C (for comparison).
  4. cfg.py             -- exec'd with the Steltic engine on sys.path to regenerate loads/combos; for a job the
                           PEB sizer designed, with its variant.json constant overrides and cfg_patch and the
                           design's final design/cfg_snapshot.json values (NL-42, load_cfg).

Steltic conventions decoded here (engine3d.add_column / add_beam):
  geomTransf 1 (vecxz 1,0,0) -> column strong axis resists Y ; 2 (0,1,0) -> strong axis resists X ;
  3 (0,0,1) -> beams (local z vertical).  Node tag = k*100000 + i*100 + j ; master = k*100000 + 99999.
  '-releasey' code on a BEAM = major-axis (gravity) moment release ; '-releasez' = minor-axis release.
"""
import ast, csv, json, os, re, sys
from dataclasses import dataclass, field


@dataclass
class Member:
    tag: int
    kind: str            # col | beam | brace
    section: str
    n1: int
    n2: int
    transf: int = 0
    relz: int = 0        # 0 none, 1 I, 2 J, 3 both  (MAJOR release code, Steltic 'relz')
    rely: int = 0
    A: float = 0.0
    role: str = ""       # lateral_col | gravity_col | floor | roof | brace
    dirn: str = ""       # X | Y | Z(column) | D(iagonal)


@dataclass
class NeutralModel:
    job_dir: str
    name: str
    nodes: dict = field(default_factory=dict)        # tag -> (x, y, z)
    fixes: dict = field(default_factory=dict)        # tag -> (6 flags)
    masses: dict = field(default_factory=dict)       # tag -> (6 values)
    transf: dict = field(default_factory=dict)       # tag -> (type, vecxz)
    members: list = field(default_factory=list)
    diaphragms: dict = field(default_factory=dict)   # master -> [slaves]
    springs: list = field(default_factory=list)      # HR zeroLength springs, raw ops args (roof-plane / release springs)
    uni_materials: dict = field(default_factory=dict)  # uniaxialMaterial tag -> raw args (for the springs)
    cfg: dict = None
    calc_package: dict = None
    levels: list = field(default_factory=list)       # z of each level incl. base

    def by_tag(self):
        return {m.tag: m for m in self.members}

    def level_of(self, ntag):
        return ntag // 100000

    def grid_of(self, ntag):
        r = ntag % 100000
        return r // 100, r % 100, ntag // 100000


def decode_tag(t):
    r = t % 100000
    return r // 100, r % 100, t // 100000


_CALL = re.compile(r"^ops\.(\w+)\((.*)\)\s*$")


def _args(s):
    if not s.strip():
        return []
    return list(ast.literal_eval("(" + s + ",)"))


def parse_replay(path):
    """Parse model_opensees.py into dicts. Only the recorded ops.* lines are read."""
    nodes, fixes, masses, transf, elems, diaph = {}, {}, {}, {}, [], {}
    uni = {}
    parse_replay.uni_materials = uni                  # NL-15: read back by load_package (the return shape is fixed)
    with open(path) as f:
        for line in f:
            line = line.strip()
            if '#' in line:
                # keep string literals intact enough for ops replay; comments are export-only
                line = line.split('#', 1)[0].rstrip()
            m = _CALL.match(line)
            if not m:
                continue
            cmd, a = m.group(1), m.group(2)
            try:
                args = _args(a)
            except Exception:
                continue
            if cmd == "wipe":
                # Steltic's export records the probe build AND the real build -> keep the LAST build,
                # but remember geomTransf tags (they are only registered once, in the first build).
                nodes, fixes, masses, elems, diaph = {}, {}, {}, [], {}
            elif cmd == "node":
                nodes[args[0]] = tuple(float(v) for v in args[1:4])
            elif cmd == "fix":
                fixes[args[0]] = tuple(args[1:7])
            elif cmd == "mass":
                masses[args[0]] = tuple(float(v) for v in args[1:7])
            elif cmd == "geomTransf":
                transf[args[1]] = (args[0], tuple(args[2:5]))
            elif cmd == "element":
                elems.append(args)
            elif cmd == "rigidDiaphragm":
                diaph[args[1]] = list(args[2:])
            elif cmd == "uniaxialMaterial":
                uni[args[1]] = list(args)
    return nodes, fixes, masses, transf, elems, diaph


def _release_codes(args):
    relz = rely = 0
    if "-releasey" in args:
        relz = int(args[args.index("-releasey") + 1])     # Steltic: relz (MAJOR) -> element -releasey
    if "-releasez" in args:
        rely = int(args[args.index("-releasez") + 1])
    return relz, rely


def load_package(job_dir, steltic_engine_dir=None):
    """Build the NeutralModel for a Steltic job folder."""
    job_dir = os.path.abspath(job_dir)
    try:                                              # the IS 800 edition of the HR package (2007 / 2026) for this process
        from snl import is800 as _ED
        _ED.use_job(job_dir)
    except ImportError:                               # pragma: no cover - snl always importable in this repo
        pass
    name = os.path.basename(job_dir.rstrip("/\\"))
    nm = NeutralModel(job_dir=job_dir, name=name)

    replay = os.path.join(job_dir, "model_opensees.py")
    if not os.path.exists(replay):
        raise FileNotFoundError("model_opensees.py missing in %s -- ask the HR Steel App to re-run "
                                "pipeline.design_and_report(name, cfg) WITH cfg passed (the export is skipped otherwise)" % job_dir)
    nodes, fixes, masses, transf, elems, diaph = parse_replay(replay)
    try:                                              # NL-4: the package's built-up boxes before any section lookup
        from pushover import india_sections as _ISEC
        _ISEC.register_from_package(job_dir)
    except Exception as ex:                           # noqa: BLE001
        print("[ingest] custom sections not registered:", ex)
    nm.nodes, nm.fixes, nm.masses, nm.transf, nm.diaphragms = nodes, fixes, masses, transf, diaph

    # section labels from member_schedule.csv
    secmap, rolemap = {}, {}
    sched = os.path.join(job_dir, "design", "member_schedule.csv")
    if os.path.exists(sched):
        with open(sched, newline="") as f:
            for r in csv.DictReader(f):
                try:
                    secmap[int(r["ele_tag"])] = (r["member"], r["section"])
                    if (r.get("role") or "").strip():
                        rolemap[int(r["ele_tag"])] = r["role"].strip()     # NL-5: the HR role (lateral_col, link, ...)
                except Exception:
                    pass

    for a in elems:
        et = a[0]; tag = a[1]; n1, n2 = a[2], a[3]
        if et == "elasticBeamColumn":
            A, tr = float(a[4]), int(a[10])
            relz, rely = _release_codes(a)
            kind, sec = secmap.get(tag, ("col" if tr in (1, 2) else "beam", "?"))
            i1, j1, k1 = decode_tag(n1); i2, j2, k2 = decode_tag(n2)
            if k1 != k2 and (i1, j1) == (i2, j2):
                dirn = "Z"
            elif j1 == j2:
                dirn = "X"
            else:
                dirn = "Y"
            nm.members.append(Member(tag, kind, sec, n1, n2, tr, relz, rely, A, dirn=dirn))
        elif et in ("Truss", "corotTruss"):
            A = float(a[4])
            kind, sec = secmap.get(tag, ("brace", "?"))
            nm.members.append(Member(tag, "brace", sec, n1, n2, 0, 3, 3, A, dirn="D"))
        elif et == "ElasticTimoshenkoBeam":
            # NL-10: EBF link (HR engine3d.add_link). eleTag iNode jNode E G A Jx Iy Iz Avy Avz transfTag
            kind, sec = secmap.get(tag, ("beam", "?"))
            i1, j1, k1 = decode_tag(n1); i2, j2, k2 = decode_tag(n2)
            p1, p2 = nodes.get(n1), nodes.get(n2)
            dirn = ("X" if (p1 and p2 and abs(p2[0] - p1[0]) >= abs(p2[1] - p1[1])) else "Y") if (p1 and p2) else ("X" if j1 == j2 else "Y")
            m_ = Member(tag, "beam", sec, n1, n2, int(a[12]), 0, 0, float(a[6]), dirn=dirn)
            m_.role = "link"
            nm.members.append(m_)
        elif et == "zeroLength":
            # NL-15: HR zeroLength springs (IN_Ex9 roof-plane springs 299xxx -> 2xxxxx). Dropping them left the
            # roof plane unconnected and every GMNIA gravity analysis failed; they are rebuilt verbatim (N-mm).
            nm.springs.append(list(a))
    nm.uni_materials = dict(getattr(parse_replay, "uni_materials", {}) or {})

    # levels
    zs = sorted({round(v[2], 6) for v in nodes.values()})
    nm.levels = zs

    # calc_package + roles
    cp = os.path.join(job_dir, "design", "calc_package.json")
    if os.path.exists(cp):
        nm.calc_package = json.load(open(cp))
    _assign_roles(nm)
    for m in nm.members:                              # the HR package's role wins over the geometric inference
        if m.tag in rolemap:
            m.role = rolemap[m.tag]

    # cfg.py (needs the Steltic engine importable for engine3d/openseespy)
    nm.cfg = load_cfg(job_dir, steltic_engine_dir)
    return nm


def _assign_roles(nm):
    """lateral_col = column at a node that a brace or a RIGID beam frames into; roof = top-level beam."""
    top = max(nm.levels) if nm.levels else None
    lateral_nodes = set()
    for m in nm.members:
        if m.kind == "brace":
            lateral_nodes.add(m.n1); lateral_nodes.add(m.n2)
        if m.kind == "beam" and m.relz == 0:
            lateral_nodes.add(m.n1); lateral_nodes.add(m.n2)
    # a column line is lateral if any node on that (i,j) line is a lateral node
    lat_lines = {decode_tag(t)[:2] for t in lateral_nodes}
    for m in nm.members:
        if m.kind == "col":
            m.role = "lateral_col" if decode_tag(m.n1)[:2] in lat_lines else "gravity_col"
        elif m.kind == "beam":
            if m.n1 not in nm.nodes:
                m.role = "floor"  # PR/slave endpoint missing from node table — do not crash
            else:
                m.role = "roof" if (top is not None and abs(nm.nodes[m.n1][2] - top) < 1e-6) else "floor"
        else:
            m.role = "brace"


def load_cfg(job_dir, steltic_engine_dir=None):
    """exec cfg.py with the Steltic engine importable; returns the cfg dict (with custom_build)."""
    eng_dir = steltic_engine_dir or os.environ.get("STELTIC_ENGINE_DIR")
    if eng_dir and eng_dir not in sys.path:
        sys.path.insert(0, eng_dir)
    try:
        import engine3d  # noqa: F401
    except ImportError:
        raise ImportError("Steltic's steel_engine is not importable -- pass steltic_engine_dir or set STELTIC_ENGINE_DIR")
    src = open(os.path.join(job_dir, "cfg.py"), encoding="utf-8").read()
    variant = _read_variant(job_dir)
    code = compile(src, "cfg.py", "exec")
    if variant.get("overrides"):                      # NL-42: the sizer's constant overrides (peb_autosize)
        code = compile(_override_source(src, variant["overrides"]), "cfg.py", "exec")
    ns = {"__name__": "steltic_cfg", "__file__": os.path.join(job_dir, "cfg.py")}
    old = os.getcwd()
    jd = os.path.abspath(job_dir)
    added = jd not in sys.path
    if added:                                         # NL-14: job-local helper modules (hrb_build6.py, retrieval_ex6.py)
        sys.path.insert(0, jd)                        # -- the HR app runs cfg.py with the job folder importable
    try:
        os.chdir(job_dir)
        if variant.get("rods"):                       # the sizer's registered rod sections (peb_levers)
            import peb_levers as _PL
            for rl in variant["rods"]:
                _PL.register_rod(rl)
        exec(code, ns)
    finally:
        os.chdir(old)
        if added and jd in sys.path:
            sys.path.remove(jd)
    cfg = ns.get("cfg")
    if not isinstance(cfg, dict):
        raise ValueError("cfg.py does not define a top-level `cfg = dict(...)`")
    apply_design_state(cfg, job_dir, variant)
    return cfg


# ------------------------------------------------------------------------------------------- NL-42 design state
# A PEB job the sizer designed (steltic_india peb_autosize) keeps its PRE-SIZING cfg.py: the sized design was run as
# cfg.py with the variant.json constant overrides (COL_T, RIDGE, R_X ...) and cfg_patch (is800_edition, system ...)
# and the result is recorded in design/cfg_snapshot.json and model_opensees.py. Executing cfg.py alone rebuilt the
# gold's sections (Ex1: ridge struts CHS114.3X3.6 where the design has CHS139.7X4.5 -- the HR gravity record carried
# the lighter self-weight and the DDM gravity-transfer gate failed). load_cfg rebuilds the design state instead.
DESIGN_STATE_SKIP = ("present", "load_plan")          # runtime records the engine rebuilds on every run


def _read_variant(job_dir) -> dict:
    p = os.path.join(job_dir, "variant.json")
    if not os.path.exists(p):
        return {}
    try:
        v = json.load(open(p, encoding="utf-8-sig"))
    except Exception as ex:                           # noqa: BLE001
        raise ValueError("variant.json (PEB sizer record) is unreadable: %s" % ex)
    return v if isinstance(v, dict) else {}


def _override_source(src, overrides):
    """cfg.py with the values of its top-level assignments NAME = ... (and NAME in A, B = x, y) replaced by the
    override literals -- the sizer's own rule (peb_autosize.override_source). Every override must be found."""
    tree = ast.parse(src, filename="cfg.py")
    done = set()
    lit = lambda v: ast.parse(repr(v), mode="eval").body
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue
        tg = node.targets[0]
        if isinstance(tg, ast.Name) and tg.id in overrides:
            node.value = lit(overrides[tg.id]); done.add(tg.id)
        elif isinstance(tg, ast.Tuple) and isinstance(node.value, ast.Tuple) and len(tg.elts) == len(node.value.elts):
            for k, el in enumerate(tg.elts):
                if isinstance(el, ast.Name) and el.id in overrides:
                    node.value.elts[k] = lit(overrides[el.id]); done.add(el.id)
    miss = sorted(set(overrides) - done)
    if miss:
        raise ValueError("variant.json overrides %s have no top-level assignment in cfg.py" % miss)
    ast.fix_missing_locations(tree)
    return tree


def _set_path(d, path, val):
    ks = str(path).split("/")
    for k in ks[:-1]:
        d = d.setdefault(k, {})
    d[ks[-1]] = val


def _plain(v):
    """The JSON form of a cfg value (as design_pipeline.cfg_snapshot writes it)."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items() if not callable(x)}
    if isinstance(v, (list, tuple, set, frozenset)):
        return [_plain(x) for x in v]
    if isinstance(v, (int, float, str, bool)) or v is None:
        return v
    try:
        import numpy as _np
        if isinstance(v, _np.ndarray):
            return v.tolist()
        if isinstance(v, _np.generic):
            return v.item()
    except Exception:                                 # noqa: BLE001
        pass
    return None


def _like(tmpl, val):
    """The snapshot value `val` in the Python shape of the cfg.py value `tmpl` (int dict keys, tuples, sets)."""
    if isinstance(tmpl, dict) and isinstance(val, dict):
        by_str = {str(k): k for k in tmpl}
        ints = bool(tmpl) and all(isinstance(k, int) for k in tmpl)
        out = {}
        for k, x in val.items():
            tk = by_str.get(k)
            if tk is None and ints:
                try:
                    tk = int(k)
                except ValueError:
                    tk = k
            out[k if tk is None else tk] = _like(tmpl.get(tk), x) if tk in tmpl else x
        return out
    if isinstance(tmpl, (tuple, set, frozenset)) and isinstance(val, list):
        seq = list(tmpl)
        items = [_like(seq[i] if i < len(seq) else (seq[0] if seq else None), x) for i, x in enumerate(val)]
        if isinstance(tmpl, tuple):
            return tuple(items)
        return type(tmpl)(tuple(x) if isinstance(x, list) else x for x in items)
    if isinstance(tmpl, list) and isinstance(val, list):
        return [_like(tmpl[i] if i < len(tmpl) else (tmpl[0] if tmpl else None), x) for i, x in enumerate(val)]
    return val


def apply_design_state(cfg, job_dir, variant=None) -> dict:
    """Bring an exec'd cfg.py to the design's final state: the sizer's cfg_patch (variant.json), then every value of
    design/cfg_snapshot.json that cfg.py also defines but with another value (callables and the runtime records
    DESIGN_STATE_SKIP kept). Records what it did in cfg['_nl_design_state']."""
    variant = _read_variant(job_dir) if variant is None else variant
    rec = {"variant": bool(variant), "overrides": sorted((variant.get("overrides") or {})),
           "cfg_patch": sorted((variant.get("cfg_patch") or {})), "snapshot": []}
    for k, val in (variant.get("cfg_patch") or {}).items():
        _set_path(cfg, k, val)
    sp = os.path.join(job_dir, "design", "cfg_snapshot.json")
    snap = {}
    if os.path.exists(sp):
        try:
            snap = json.load(open(sp, encoding="utf-8-sig"))
        except Exception:                             # noqa: BLE001
            snap = {}
    for k, sv in (snap or {}).items():
        if k not in cfg or k in DESIGN_STATE_SKIP or str(k).startswith("_") or callable(cfg[k]):
            continue
        if _plain(cfg[k]) != sv:
            cfg[k] = _like(cfg[k], sv)
            rec["snapshot"].append(k)
    if variant or rec["snapshot"]:
        rec["basis"] = ("cfg.py%s%s%s" % (" + variant.json overrides (%d constants)" % len(rec["overrides"])
                                          if rec["overrides"] else "",
                                          " + cfg_patch" if rec["cfg_patch"] else "",
                                          " + design/cfg_snapshot.json (%s)" % ", ".join(rec["snapshot"])
                                          if rec["snapshot"] else ""))
    cfg["_nl_design_state"] = rec
    return rec


def summary(nm):
    kinds = {}
    for m in nm.members:
        kinds[m.kind] = kinds.get(m.kind, 0) + 1
    secs = sorted({(m.kind, m.section) for m in nm.members})
    return dict(name=nm.name, nodes=len(nm.nodes), members=kinds, levels=len(nm.levels) - 1,
                diaphragms=len(nm.diaphragms), sections=secs,
                bases={t: f for t, f in nm.fixes.items() if t < 100000})
