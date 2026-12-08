"""
model_gmnia.py -- rebuild a Steltic elastic model as a GMNIA model in openseespy.

  * every column / beam / brace -> `forceBeamColumn` (or `dispBeamColumn` with --fast), 3-D
    `Corotational` transform, `Lobatto` integration (5 points), FIBRE section from sections_fiber
    (India, NL-24: horizontal beams inside one rigid diaphragm use `PDelta` -- see deck_beams())
  * members subdivided (default 4 elements/column, 4/beam, 6/brace) so member bows are representable
  * geometric imperfections: whole-building out-of-plumb psi (H/500) in +/-X or +/-Y, member
    out-of-straightness L/1000 (half-sine) in the weak-axis direction of columns and out-of-plane
    for braces (imperfections.py decides directions/magnitudes)
  * Steltic pins (elasticBeamColumn -releasey/-releasez) -> duplicate end node + zeroLength with stiff
    springs on the retained DOFs and NOTHING on the released rotation (true pin, no constraint chains)
  * brace ends: pinned about all three axes (gusset idealisation); braces do NOT share a node at the
    X-crossing (conservative: K = 1 on the full diagonal)
  * rigid diaphragms and master nodes exactly as Steltic recorded them
  * bases: as recorded (fixed / pinned)
  * optional rigid_end_offset on primary beams: stiff elasticBeamColumn stubs
    (~0.05L, ×1000 EI) for continuous FR beam–column continuity (Liu lesson)

Steltic orientation decoding (engine3d):
  transf 1: vecxz (1,0,0) -> column strong axis resists Y (weak-axis bow in X)
  transf 2: vecxz (0,1,0) -> column strong axis resists X (weak-axis bow in Y)
  transf 3: vecxz (0,0,1) -> beams; major release = rotation about local y = global Y for X-beams,
                              global X for Y-beams; minor release = global Z

NL-33 (PEB): the releases are placed by the member's GEOMETRY, not by the grid-decoded direction. A PEB shed has
off-grid nodes (eave / ridge strut nodes 198xxx), so the decoded dirn of an eave strut along X can read "Y"; its
"major" pin then released global rotation 4 -- the strut's own torsion -- at both ends, and the stiffness matrix was
singular. Horizontal axis-aligned beams keep the global pin (bit-identical to before); sloped / skew beams and
released COLUMNS (PEB end-wall posts, interior pinned columns; no earlier gold has one) get a pin spring oriented on
the element's local axes, releasing HR's local rotations exactly (-releasey -> local y, -releasez -> local z).
"""
import math
import os
import openseespy.opensees as ops
from .ingest import decode_tag
from .sections_fiber import FiberSectionBuilder, elastic_props

def _rolled_i(label):
    """NL-38: a rolled (IS 808 / AISC) I-section label -- what sections_fiber.w_shape builds."""
    lab = str(label).upper().replace(" ", "")
    if lab.startswith(("BOX", "WI", "HSS", "CHS", "RHS", "SHS", "MC")):
        return False
    return lab.startswith(("W", "HP", "M", "S", "MB", "HB", "UB", "JB", "SC", "NPB", "WPB", "ISMB"))


SUB_NODE0 = 10_000_000
PIN_NODE0 = 30_000_000
PIN_ELE0 = 40_000_000
SUB_ELE0 = 100_000
K_TRANS = 1.0e9      # kip/in   stiff pin springs
K_ROT = 1.0e10       # kip-in/rad


class GMNIAModel:
    def __init__(self, nm, cfg, nsub=(4, 4, 6), residual="lehigh", Fy=None, hardening=0.002,
                 elastic=False, fast=False, out_of_plumb=(None, 0.0), bow=1 / 1000.0, bow_sign=+1,
                 brace_bow=1 / 1000.0, nip=5, brace_pins=True, rigid_end_offset=False, fy_fn=None, bow_hollow=None,
                 transf_type="Corotational"):
        self.nm, self.cfg = nm, cfg
        # NL-15: the gravity-transfer gate compares with the HR engine's P-Delta static model -- it builds with
        # "PDelta" so a long axially-restrained beam does not pick up catenary tension (large-displacement
        # Corotational) that the HR model cannot have (IN_Ex10 15 m roof girders: -8 % midspan moment). The DDM
        # sweeps keep Corotational (GMNIA = geometrically nonlinear).
        # NL-43: transf_type "HR" copies the HR model's own transformation per role (model_opensees.py geomTransf:
        # P-Delta columns, LINEAR beams) -- the elastic comparisons with the HR forces (gravity-transfer gate, imposed
        # load reduction). A blanket P-Delta put the rafter thrust x apex sag on every pitched PEB rafter that the HR
        # Linear beams do not have (IN_Ex4 rafters +2.7 to +6.6 %, gate failed at 1.054).
        self.transf_type = transf_type
        # WP4.5 / WP4.9 India: fy per section (IS 2062 Table 3 band, same steel as pushover/NLRHA) and a separate
        # bow for hollow sections (IS 800 Table 34: 0.002L hollow, 0.001L otherwise)
        self.fy_fn = fy_fn
        self.bow_hollow = bow_hollow
        self.nsub_col, self.nsub_beam, self.nsub_brace = nsub
        self.residual = residual
        # Stage C/D: Fy default 250 MPa when analysis N-mm, else 50 ksi
        try:
            from snl import india_units as U
            if U.wants_native_nmm_analysis(cfg) or U.analysis_unit_system(cfg) == "N-mm":
                self._fibre_units = "N-mm"
                self.Fy = Fy if Fy is not None else float(cfg.get("Fy", cfg.get("Fy_MPa", 250.0)))
            else:
                self._fibre_units = "kip-in"
                self.Fy = Fy if Fy is not None else float(cfg.get("Fy", 50.0))
        except Exception:
            self._fibre_units = "kip-in"
            self.Fy = Fy if Fy is not None else float(cfg.get("Fy", 50.0))
        self.hardening = hardening
        self.elastic = elastic
        self.fast = fast
        self.oop_dir, self.psi = out_of_plumb
        self.bow, self.bow_sign, self.brace_bow = bow, bow_sign, brace_bow
        self.nip = nip
        self.brace_pins = brace_pins
        # Liu lesson: continuous FR beam–column continuity via stiff end stubs.
        # False/0 = off; True -> 0.05L; float = fraction of L (clamped 3–12 in).
        self.rigid_end_offset = rigid_end_offset
        self.elems = []          # dict(tag, mtag, kind, role, section, secTag, s, n1, n2, L)
        self.sub_nodes = {}      # mtag -> [node tags along member incl. ends]
        self.secs = {}           # (label, kind, axis) -> secTag
        self.sec_props = {}
        self.pins = []           # zeroLength tags
        self.masters = sorted(t for t in nm.nodes if t % 100000 == 99999)
        self.builder = None
        self.Ecol = {}           # mtag -> transf tag

    # ------------------------------------------------------------------ geometry helpers
    def _coord(self, tag):
        x, y, z = self.nm.nodes[tag]
        if self.oop_dir == "X":
            x += self.psi * z
        elif self.oop_dir == "Y":
            y += self.psi * z
        return x, y, z

    def transf_types(self) -> dict:
        """GMNIA geomTransf tag -> transformation type. `transf_type` on every tag, except "HR": 1 / 2 (columns) the HR
        tags 1 / 2, 3 and 6 (beams) the HR tag 3, 4 / 5 (braces) the HR transformation of the brace members (else of
        the columns). Missing HR tags fall back to P-Delta columns / Linear beams (the HR engine's convention)."""
        if self.transf_type != "HR":
            t = self.transf_type
            return {1: t, 2: t, 3: t, 4: t, 5: t, 6: self.deck_beam_transf()}
        hr = {}
        for k, v in (getattr(self.nm, "transf", None) or {}).items():
            try:
                hr[int(k)] = str(v[0])
            except (TypeError, ValueError, IndexError):
                continue
        col = hr.get(1) or hr.get(2) or "PDelta"
        beam = hr.get(3) or "Linear"
        br = [hr[m.transf] for m in self.nm.members if m.kind == "brace" and m.transf in hr]
        brace = max(set(br), key=br.count) if br else col
        return {1: hr.get(1, col), 2: hr.get(2, col), 3: beam, 4: brace, 5: brace, 6: beam}

    def _transf_for(self, m):
        if m.kind == "col":
            return m.transf if m.transf in (1, 2) else 1
        if m.kind == "beam":
            return 6 if m.tag in getattr(self, "_deck_beams", ()) else 3
        # brace: out-of-plane vector
        i1, j1, _ = decode_tag(m.n1); i2, j2, _ = decode_tag(m.n2)
        return 4 if j1 == j2 else 5        # X-frame brace -> vecxz (0,1,0) ; Y-frame -> (1,0,0)

    def deck_beams(self) -> set:
        """NL-24 (India): tags of the horizontal beams whose two end nodes are slaves of the SAME rigid diaphragm (floor /
        roof beams in the deck plane). The rigid-diaphragm constraint holds their end nodes at a fixed plan distance; with
        the Corotational transformation the sag of a pinned gravity girder then becomes catenary tension -- an axial
        restraint the fin-plate connections do not provide and the HR design model (Linear beams, P-Delta columns) and the
        NL pushover / NLRHA models (the HR transformations) do not have. IN_Ex12 floor NPB700 girders: 1.5 MN tension,
        first yield at lambda 0.95 and a numerical stop at 0.977 (HR elastic D/C 0.983); IN_Ex12 unitC_gym 17 m roof
        girder: +335 kN at lambda 1 -> B-1.2 D/C 1.018 against the HR 0.960. Sloped rafters, beams between two
        diaphragms and every column / brace keep `transf_type` (Corotational). Empty on the USA path."""
        if not self._india():
            return set()
        slave_of = {}
        for master, slaves in (self.nm.diaphragms or {}).items():
            for sl in slaves:
                slave_of[sl] = master
        out = set()
        for m in self.nm.members:
            if m.kind != "beam":
                continue
            ma = slave_of.get(m.n1)
            if ma is None or slave_of.get(m.n2) != ma:
                continue
            if abs(self.nm.nodes[m.n1][2] - self.nm.nodes[m.n2][2]) > 1e-6:
                continue
            out.add(m.tag)
        return out

    def _fillets(self) -> bool:
        """NL-26: GMNIA I-sections with root-fillet fibres on the India path, so A, Ix and Zp equal the IS 808 catalogue
        values the HR design uses (the plate model was 2-6 % low: IN_Ex6 elastic transfer gate roof X 1.053 > 1.05 ->
        1.001). $SNL_DDM_FILLETS=0 switches it off. DDM only: the pushover / NLRHA fibre sections (same builder,
        fillets=False by default) are unchanged."""
        env = os.environ.get("SNL_DDM_FILLETS")
        if env not in (None, ""):
            return env.strip().lower() not in ("0", "off", "false", "no")
        return self._india()

    def deck_beam_transf(self) -> str:
        """Transformation of the deck beams (tag 6): P-Delta on the India path -- second-order and fully plastic (fibres),
        no large-displacement catenary against the diaphragm; `transf_type` otherwise. $SNL_DDM_BEAM_TRANSF overrides
        (e.g. Corotational, for a sensitivity run)."""
        env = os.environ.get("SNL_DDM_BEAM_TRANSF", "").strip()
        if env:
            return env
        return "PDelta" if self._india() else self.transf_type

    def _is_hollow(self, m):
        try:
            from pushover.india_materials import is_tube
            return is_tube(m.section)
        except Exception:
            return str(m.section).upper().startswith(("HSS", "CHS", "RHS", "SHS"))

    def _bow_vector(self, m):
        """Unit vector of the member bow and its magnitude (fraction of L). Hollow sections use bow_hollow when set."""
        if self.bow_hollow is not None and m.kind in ("col", "brace") and self._is_hollow(m):
            v, mag = self._bow_vector_base(m)
            sign = 1.0 if mag >= 0 else -1.0
            return v, sign * self.bow_hollow
        return self._bow_vector_base(m)

    def _bow_vector_base(self, m):
        if m.kind == "col":
            tr = self._transf_for(m)
            v = (0.0, 1.0, 0.0) if tr == 2 else (1.0, 0.0, 0.0)     # weak-axis direction
            return v, self.bow * self.bow_sign
        if m.kind == "brace":
            tr = self._transf_for(m)
            v = (0.0, 1.0, 0.0) if tr == 4 else (1.0, 0.0, 0.0)     # out of the frame plane
            return v, self.brace_bow
        return (0.0, 0.0, 0.0), 0.0

    # ------------------------------------------------------------------ build
    def build(self, with_mass=False):
        nm = self.nm
        self.elems, self.sub_nodes, self.secs, self.sec_props, self.pins = [], {}, {}, {}, []
        self._link_builders, self.links = {}, {}
        ops.wipe(); ops.model("basic", "-ndm", 3, "-ndf", 6)
        for t in nm.nodes:
            ops.node(t, *self._coord(t))
        for t, fl in nm.fixes.items():
            ops.fix(t, *fl)
        for t in self.masters:
            if t not in nm.fixes:
                ops.fix(t, 0, 0, 1, 1, 1, 0)
        self._deck_beams = self.deck_beams()
        tt = self.transf_types()
        ops.geomTransf(tt[1], 1, 1.0, 0.0, 0.0)
        ops.geomTransf(tt[2], 2, 0.0, 1.0, 0.0)
        ops.geomTransf(tt[3], 3, 0.0, 0.0, 1.0)
        ops.geomTransf(tt[4], 4, 0.0, 1.0, 0.0)
        ops.geomTransf(tt[5], 5, 1.0, 0.0, 0.0)
        ops.geomTransf(tt[6], 6, 0.0, 0.0, 1.0)
        ops.uniaxialMaterial("Elastic", 1, K_TRANS)
        ops.uniaxialMaterial("Elastic", 2, K_ROT)
        self.builder = FiberSectionBuilder(ops, Fy=self.Fy, hardening=self.hardening,
                                           residual=self.residual, elastic=self.elastic, mat_tag0=1000,
                                           units=getattr(self, "_fibre_units", "kip-in"), fillets=self._fillets())
        self._builders = {}
        if getattr(nm, "_peb_plan", "unset") == "unset":
            from . import peb_restraints
            nm._peb_plan = peb_restraints.plan(nm, self.cfg if isinstance(self.cfg, dict) else None)
        self.peb = nm._peb_plan
        self._frac_nodes = {}
        for m in nm.members:
            self._add_member(m)
        self._add_springs()
        extra_slaves = self._add_peb_restraints() if self.peb else {}
        for master, slaves in nm.diaphragms.items():
            ops.rigidDiaphragm(3, master, *slaves)
        for master, ties in extra_slaves.items():
            ops.rigidDiaphragm(3, master, *ties)
        if with_mass:
            for t, mm in nm.masses.items():
                ops.mass(t, *mm)
            mmin = min((mm[0] for mm in nm.masses.values() if mm[0] > 0), default=1.0)
            for t in ops.getNodeTags():
                if t not in nm.masses:
                    ops.mass(t, *([1e-8 * mmin] * 6))
        return self

    SPRING_MAT0 = 9_000_000
    SPRING_ELE0 = 45_000_000

    def _add_springs(self):
        """NL-15: the HR zeroLength springs, verbatim (same nodes, same -dir, the HR uniaxialMaterial re-created
        under an offset tag). The package model is N-mm and the GMNIA geometry is the package geometry, so the
        stiffnesses are used as recorded."""
        nm, made = self.nm, set()
        self.springs = []
        for a in getattr(nm, "springs", None) or []:
            a = list(a)
            if "-mat" not in a or "-dir" not in a:
                continue
            i, j = a.index("-mat"), a.index("-dir")
            mats, dirs = a[i + 1:j], []
            for v in a[j + 1:]:
                if isinstance(v, str):
                    break
                dirs.append(v)
            new = []
            for mt in mats:
                raw = (nm.uni_materials or {}).get(mt)
                if raw is None:
                    raise KeyError("zeroLength %s: uniaxialMaterial %s not in model_opensees.py" % (a[1], mt))
                t = self.SPRING_MAT0 + int(mt)
                if t not in made:
                    ops.uniaxialMaterial(raw[0], t, *raw[2:]); made.add(t)
                new.append(t)
            tag = self.SPRING_ELE0 + len(self.springs) + 1      # own tag range (HR tags can clash with sub-elements)
            ops.element("zeroLength", tag, a[2], a[3], "-mat", *new, "-dir", *dirs)
            self.springs.append(dict(tag=tag, hr_tag=a[1], n1=a[2], n2=a[3], dirs=dirs))

    RESTRAINT_NODE0 = 50_000_000
    RESTRAINT_ELE0 = 50_000_000
    STUD_TRANSF = 7
    TORSION_MAT = 3
    K_TORSION = 1.0e12   # N-mm/rad: rigid against G J + pi^2 E Cw / L_t (up to ~5e9 per 1.5 m) -- the fork the L_t term assumes
    STUD_PROPS = (1.0e6, 2.0e5, 7.7e4, 1.0e13, 1.0e13, 1.0e13)   # A E G J Iy Iz (N-mm): rigid next to any PEB column

    def _add_peb_restraints(self):
        """NL-33: the purlin / girt / fly-brace restraints of a PEB shed (peb_restraints.plan). Returns the roof tie
        nodes per diaphragm master (rigidDiaphragm slaves, added by build()). Lateral: rafter -> zeroLength (mat 1,
        K_TRANS) in the out-of-plane direction to a diaphragm slave at the master's elevation (as the HR eave ties);
        column -> zeroLength to a rigid stud (pinned at the column base node position, free only to rotate in the out-of-plane
        direction, tied to the column top -- stiff elastic segments, see below). Torsional: zeroLength on the member
        axis (dir 4, mat 2, K_ROT) to a fixed node."""
        p, nm = self.peb, self.nm
        nxt = [self.RESTRAINT_NODE0]
        etag = [self.RESTRAINT_ELE0]
        bt = {int(m.tag): m for m in nm.members}

        def new_node(xyz):
            nxt[0] += 1
            ops.node(nxt[0], *xyz)
            return nxt[0]

        def zl(n1, n2, mat, d, orient=None):
            etag[0] += 1
            args = ["-mat", mat, "-dir", d] + (["-orient", *orient[0], *orient[1]] if orient else [])
            ops.element("zeroLength", etag[0], n1, n2, *args)
            return etag[0]

        def node_of(st):
            t = st["target"]
            return t[1] if t[0] == "node" else self._frac_nodes.get((t[1], round(t[2], 9)))

        ops.uniaxialMaterial("Elastic", self.TORSION_MAT, self.K_TORSION)
        masters = {}
        for mst, slaves in (nm.diaphragms or {}).items():
            masters[mst] = self._coord(mst)[2]
        ties, made = {}, dict(roof_ties=0, torsion=0, stud_ties=0, studs=0, missing=0)
        st_nodes = []
        for st in p["stations"]:
            n = node_of(st)
            st_nodes.append(n)
            if n is None:
                made["missing"] += 1
                continue
            xyz = ops.nodeCoord(n)
            if "torsion" in st["kinds"]:
                m = bt[st["mtag"]]
                axis, yp = self.local_axes(self._coord(m.n1), self._coord(m.n2), self._transf_for(m))
                g0 = new_node(xyz); ops.fix(g0, 1, 1, 1, 1, 1, 1)
                zl(g0, n, self.TORSION_MAT, 4, orient=(axis, yp)); made["torsion"] += 1
            if "lateral" in st["kinds"] and st["member_kind"] in ("rafter", "truss_top_chord", "truss_bottom_chord"):
                if not masters:
                    made["missing"] += 1
                    continue
                mst = min(masters, key=lambda k: abs(masters[k] - xyz[2]))
                t = new_node((xyz[0], xyz[1], masters[mst]))
                ops.fix(t, 0, 0, 1, 1, 1, 0)
                ties.setdefault(mst, []).append(t)
                zl(t, n, 1, st["dir"]); made["roof_ties"] += 1
        if p["studs"]:
            ops.geomTransf("Linear", self.STUD_TRANSF, 1.0, 0.0, 0.0)
        for stud in p["studs"]:
            # a rigid stud pinned at the column base, tied to the column top: its displacement in direction d is linear
            # in height (the wall's racking line). Stiff elasticBeamColumn segments on nodes free only in d and in the
            # rotation that moves them in d (no rigidLink: SP constraints on a rigidLink's retained node broke the
            # DisplacementControl steps of the sweeps -- Transformation handler, IN_Ex1 2026-10-14).
            d = stud["dir"]
            free = (1, 5) if d == 1 else (2, 4)
            # uz free on every stud node but the base: the stud follows the column's imperfect (tilted, bowed) geometry,
            # and a tilted stiff bar on vertical rollers would resist the building's sway (k ~ EA psi^2 / H)
            fixity = [0 if q in free or q == 3 else 1 for q in range(1, 7)]
            chain = [new_node(self._coord(stud["base"]))]
            links = []
            if stud.get("base_fixed", True):
                ops.fix(chain[0], *[0 if q == free[1] else 1 for q in range(1, 7)])
            else:
                # NL-38: a column element standing on a floor / roof node -- the stud's foot follows that node in d (a
                # zeroLength tie) and rotates freely, held vertically (uz) like the PEB stud's base: without it the stud
                # would be a free vertical mechanism (singular stiffness)
                ops.fix(chain[0], *[0 if q in (d, free[1]) else 1 for q in range(1, 7)])
                links.append((chain[0], stud["base"]))
            for i in stud["stations"]:
                n = st_nodes[i]
                if n is None:
                    continue
                sk = new_node(ops.nodeCoord(n)); ops.fix(sk, *fixity)
                chain.append(sk); links.append((sk, n))
            sT = new_node(self._coord(stud["top"])); ops.fix(sT, *fixity)
            chain.append(sT); links.append((sT, stud["top"]))
            for a, b in zip(chain, chain[1:]):
                etag[0] += 1
                ops.element("elasticBeamColumn", etag[0], a, b, *self.STUD_PROPS, self.STUD_TRANSF)
            for sk, n in links:
                zl(sk, n, 1, d); made["stud_ties"] += 1
            made["studs"] += 1
        self.peb_made = made
        if made["missing"]:
            print("[gmnia] WARNING NL-33: %d PEB restraint station(s) not built (no node / no roof diaphragm)" % made["missing"],
                  flush=True)
        return ties

    def _is_secondary(self, m):
        """Purlins/girts/eave struts — keep elastic (fibre secondaries cause spurious local buckling)."""
        sec = str(m.section).upper().replace(" ", "")
        if ("Z250" in sec) or sec.startswith("800Z") or sec.startswith("600Z"):
            return True
        # Sena/CFS09–10 export labels (not catalog Z sections)
        for tok in ("EAVE_STRUT", "RESTRAINT_PURLIN", "RESTRAINT_GIRT", "PURLIN", "GIRT", "EAVESTRUT"):
            if tok in sec:
                return True
        return False

    def _wl_at(self, m, f):
        """NL-33: the warping length L_t of HR element m at member fraction f (peb_restraints warping_intervals)."""
        ivs = ((getattr(self, "peb", None) or {}).get("warping_intervals") or {}).get(int(m.tag))
        for f0, f1, lt in ivs or ():
            if f0 - 1e-9 <= f <= f1 + 1e-9:
                return lt
        return None

    def _section(self, m, wl=None):
        axis = "y" if m.kind == "col" else "z"
        link = (getattr(m, "role", "") == "link")
        key = (m.section.upper(), "link" if link else m.kind, axis)
        # NL-33: a welded I between torsional restraints carries the warping term in its torsional stiffness
        if wl:
            from pushover import india_sections as _ISEC
            rolled = ((getattr(self, "peb", None) or {}).get("source") == "rolled" and m.kind in ("col", "beam")
                      and _rolled_i(m.section))
            if _ISEC.is_welded_i(m.section) or rolled:          # NL-38: rolled I in a rolled-shed restraint chain
                wl = round(float(wl) / 10.0) * 10.0
                key = key + (wl,)
            else:
                wl = None
        else:
            wl = None
        if key not in self.secs:
            tag = len(self.secs) + 1
            bld, fy = self.builder, self.Fy
            if self.fy_fn is not None:
                fy = float(self.fy_fn(m.section, m.role or m.kind))
                if abs(fy - self.Fy) > 1e-9:
                    if fy not in self._builders:
                        self._builders[fy] = FiberSectionBuilder(ops, Fy=fy, hardening=self.hardening, residual=self.residual,
                                                                 elastic=self.elastic, mat_tag0=100000 + 1000 * len(self._builders),
                                                                 units=getattr(self, "_fibre_units", "kip-in"), fillets=self._fillets())
                    bld = self._builders[fy]
            props = bld.build(tag, m.section, m.kind, axis=axis, warping_length=wl)
            if bld is not self.builder:
                self.builder.log.extend(bld.log[-1:])
            if link:                                  # NL-10 / third wave P1: the shear yielding is the mid-length spring
                fy_mpa = fy if (self.fy_fn is not None or getattr(self, "_fibre_units", "kip-in") == "N-mm") else fy * 6.894757293168361
                props["link_fy_MPa"] = fy_mpa         # (_add_link): the halves carry flexure only
                plan = getattr(self.fy_fn, "plan", None)
                if plan is not None:                  # review L4: V_pL on the web's IS 2062 band, as the pushover
                    from pushover import india_materials as IM
                    props["link_fy_web_MPa"], props["link_fy_web_note"] = IM.link_web_fy(
                        m.section, IM.fy_for_member(m.section, "link", plan))
                self._link_builders[tag] = bld
            ops.beamIntegration("Lobatto", tag, tag, self.nip)
            self.secs[key] = tag
            self.sec_props[tag] = dict(label=m.section, kind=m.kind, Fy=fy, **props)
        return self.secs[key]

    def _pin_mats(self, m, L):
        """NL-41: (mat_trans, mat_rot) for a member's end pin. K_TRANS / K_ROT (1e9 / 1e10) are rigid in kip-in but
        NOT in the India N-mm model: a released COLUMN keeps its strong-axis base fixity through mat 2, and 1e10
        N-mm/rad is a quarter of 4 E I / L of an IN_Ex6 WPB320 column (4.1e10) -- the GMNIA was 35-90 % softer than
        the HR model (T1 1.30 s against 0.96 s; transfer gate failed). In N-mm the rigid DOFs are 1000 x the member's
        own E A / L and 4 E I_max / L (as the EBF link springs); kip-in keeps mats 1 / 2."""
        if getattr(self, "_fibre_units", "kip-in") != "N-mm" or m is None or not L:
            return 1, 2
        try:
            from pushover import india_materials as IM
            sp = IM.section_props_mm(m.section) or {}
            A = float(sp.get("A") or 0.0); I = max(float(sp.get("Ix") or 0.0), float(sp.get("Iy") or 0.0))
        except Exception:                                  # noqa: BLE001 -- unknown section: the model-wide springs
            return 1, 2
        if A <= 0 or I <= 0:
            return 1, 2
        E = float(getattr(self.builder, "E", 200000.0) or 200000.0)
        kt, kr = max(K_TRANS, 1e3 * E * A / L), max(K_ROT, 1e3 * 4.0 * E * I / L)
        bld = self.builder
        mt = bld.next_mat; bld.next_mat += 1; ops.uniaxialMaterial("Elastic", mt, kt)
        mr = bld.next_mat; bld.next_mat += 1; ops.uniaxialMaterial("Elastic", mr, kr)
        return mt, mr

    def _pin(self, grid_node, dup_node, released, axis=None, yp=None, mats=(1, 2)):
        """zeroLength from grid_node to dup_node: stiff on all DOFs except `released` (1..6).
        With `axis` (a unit vector) the spring's local x is aligned with the member so that dir 4 is the
        member's own torsion -- a brace pin releases bending (5, 6) but keeps torsion, otherwise the
        brace would have a free rigid-body twist and a singular stiffness matrix. `yp` (NL-33) sets the spring's
        local y to the element's local y, so dirs 5 / 6 are the element's own local rotations."""
        dirs = [d for d in range(1, 7) if d not in released]
        mats = [mats[0] if d <= 3 else mats[1] for d in dirs]
        tag = PIN_ELE0 + len(self.pins) + 1
        args = ["-mat", *mats, "-dir", *dirs]
        if axis is not None:
            ax, ay, az = axis
            if yp is not None:
                yx, yy, yz = yp
            else:
                # any vector not parallel to the axis for the local y direction
                ref = (0.0, 0.0, 1.0) if abs(az) < 0.9 else (1.0, 0.0, 0.0)
                yx, yy, yz = (ref[1] * az - ref[2] * ay, ref[2] * ax - ref[0] * az, ref[0] * ay - ref[1] * ax)
            args += ["-orient", ax, ay, az, yx, yy, yz]
        ops.element("zeroLength", tag, grid_node, dup_node, *args)
        self.pins.append(tag)
        return tag


    VECXZ = {1: (1.0, 0.0, 0.0), 2: (0.0, 1.0, 0.0), 3: (0.0, 0.0, 1.0), 4: (0.0, 1.0, 0.0), 5: (1.0, 0.0, 0.0),
             6: (0.0, 0.0, 1.0)}                       # the geomTransf vectors build() registers

    @staticmethod
    def geometric_dirn(p1, p2, tol=1e-6):
        """NL-33: "X" / "Y" for a horizontal member along a global axis, "Z" for a vertical one, "" otherwise
        (sloped or skew). From the coordinates, so off-grid node tags cannot misread it."""
        d = [p2[q] - p1[q] for q in range(3)]
        L = math.sqrt(sum(v * v for v in d)) or 1.0
        ax, ay, az = (abs(v) / L for v in d)
        if az > tol:
            return "Z" if ax <= tol and ay <= tol else ""
        if ay <= tol:
            return "X"
        if ax <= tol:
            return "Y"
        return ""

    def local_axes(self, p1, p2, tr):
        """NL-33: the element's local x and local y (OpenSees: y = vecxz cross x) for geomTransf `tr`."""
        d = [p2[q] - p1[q] for q in range(3)]
        L = math.sqrt(sum(v * v for v in d))
        x = tuple(v / L for v in d)
        v = self.VECXZ[tr]
        y = (v[1] * x[2] - v[2] * x[1], v[2] * x[0] - v[0] * x[2], v[0] * x[1] - v[1] * x[0])
        n = math.sqrt(sum(c * c for c in y))
        if n < 1e-9:
            raise ValueError("geomTransf %s vecxz is parallel to the member axis %s" % (tr, x))
        return x, tuple(c / n for c in y)

    def _offset_frac(self):
        """Return rigid-end offset fraction, or 0 if disabled."""
        ro = self.rigid_end_offset
        if ro is True:
            return 0.05
        if ro in (False, None, 0, 0.0):
            return 0.0
        try:
            return float(ro)
        except (TypeError, ValueError):
            return 0.0

    LINK_ELE0 = 96_000_000                       # EBF link shear springs (pushover.fibre_model.LINK_ZL_BASE)

    def _add_link(self, m, tr):
        """Third wave, P1: an EBF link is two flexural fibre halves joined at mid-length by the IS 18168 11.2 shear
        spring (pushover.fibre_model.link_spring) -- the pushover / NLRHA link model. The old single force-based element
        with the shear aggregated on its sections accepted a false state once the link yielded under its gravity load
        (end sections yielding in opposite directions, the link shedding its shear).

        Review L8: no rigid end stubs on a link, whatever rigid_end_offset says. The stubs model the continuity of a
        beam framing into a column (US default 0.05 L); a link frames into the beam and the braces, not a column, and
        the HR models have no rigid end offsets at all (no -jntOffset in any gold model). The India DDM default is off
        (WP4.9), so the stored India EBF sweeps had no link stubs either."""
        from pushover.fibre_model import link_spring
        p1, p2 = self._coord(m.n1), self._coord(m.n2)
        L = math.dist(p1, p2)
        secTag = self._section(m)
        bld = self._link_builders.get(secTag, self.builder)
        fy_mpa = self.sec_props[secTag].get("link_fy_MPa")
        # the spring's "rigid" DOFs: 1000 x the half-link's own axial / flexural stiffness. The model-wide K_TRANS /
        # K_ROT (1e9 / 1e10) are rigid in kip-in but NOT in the India N-mm model (4 E I / (e/2) of a 900 mm
        # WPB400 link is 1e12 N-mm/rad): they made a hinge at mid-link (IN_Ex19 stem gate: link M 0.28 x HR)
        from pushover import india_materials as IM
        sp = IM.section_props_mm(m.section)
        nmm = getattr(self, "_fibre_units", "kip-in") == "N-mm"
        s2, s4 = (1.0, 1.0) if nmm else (25.4 ** 2, 25.4 ** 4)
        I = max(float(sp.get("Ix") or 0.0), float(sp.get("Iy") or 0.0)) / s4
        kt, kr = 1e3 * bld.E * float(sp["A"]) / s2 / (L / 2.0), 1e3 * 4.0 * bld.E * I / (L / 2.0)
        mt_t = bld.next_mat; bld.next_mat += 1; ops.uniaxialMaterial("Elastic", mt_t, kt)
        mt_r = bld.next_mat; bld.next_mat += 1; ops.uniaxialMaterial("Elastic", mt_r, kr)
        zl, rec = link_spring(ops, bld, m.tag, m.n1, m.n2, p1, p2, self.VECXZ[tr], m.section, fy_mpa,
                              RIGID_MAT_T=mt_t, RIGID_MAT_R=mt_r, ele_base=self.LINK_ELE0,
                              fy_web_MPa=self.sec_props[secTag].get("link_fy_web_MPa"),
                              web_note=self.sec_props[secTag].get("link_fy_web_note"))
        etype = "dispBeamColumn" if self.fast else "forceBeamColumn"
        extra = () if self.fast else ("-iter", 20, 1e-8)
        halves = ((m.n1, rec["na"]), (rec["nb"], m.n2))
        for s, (a, b) in enumerate(halves):
            tag = SUB_ELE0 + m.tag * 100 + s
            ops.element(etype, tag, a, b, tr, secTag, *extra)
            self.elems.append(dict(tag=tag, mtag=m.tag, kind=m.kind, role=m.role, section=m.section, secTag=secTag,
                                   s=s, n1=a, n2=b, L=L / 2.0, dirn=m.dirn, span=(s * L / 2.0, (s + 1) * L / 2.0), Lm=L))
        self.sub_nodes[m.tag] = [m.n1, rec["na"], m.n2]
        self.links[m.tag] = rec

    def _add_member(self, m):
        nsub = {"col": self.nsub_col, "beam": self.nsub_beam, "brace": self.nsub_brace}[m.kind]
        tr = self._transf_for(m)
        if getattr(m, "role", "") == "link":
            if m.relz or m.rely:
                # review L7: a released link would become an ordinary member with no shear yielding or flexibility
                raise ValueError("EBF link %d has end releases (relz %s, rely %s): the GMNIA link model (two flexural "
                                 "halves + the mid-length shear spring) needs an unreleased link" % (m.tag, m.relz, m.rely))
            return self._add_link(m, tr)
        p1, p2 = self._coord(m.n1), self._coord(m.n2)
        L = math.dist(p1, p2)
        bv, bmag = self._bow_vector(m)
        # end nodes (with pins if released)
        end1, end2 = m.n1, m.n2
        rel1, rel2 = set(), set()
        axis = yp = None
        gdir = self.geometric_dirn(p1, p2)
        if m.kind == "beam" and gdir in ("X", "Y"):  # horizontal, along a global axis: global pin (as before)
            major = 5 if gdir == "X" else 4
            if m.relz in (1, 3): rel1.add(major)
            if m.relz in (2, 3): rel2.add(major)
            if m.rely in (1, 3): rel1.add(6)
            if m.rely in (2, 3): rel2.add(6)
        elif m.kind in ("beam", "col") and (m.relz or m.rely):   # NL-33: sloped / skew beam, released column
            try:
                axis, yp = self.local_axes(p1, p2, tr)
            except ValueError:                        # vecxz parallel to the member (a vertical "beam"): global pin
                axis = yp = None
                major = 5 if m.dirn == "X" else 4
                if m.relz in (1, 3): rel1.add(major)
                if m.relz in (2, 3): rel2.add(major)
                if m.rely in (1, 3): rel1.add(6)
                if m.rely in (2, 3): rel2.add(6)
        if axis is not None and m.kind in ("beam", "col") and (m.relz or m.rely):
            if m.relz in (1, 3): rel1.add(5)
            if m.relz in (2, 3): rel2.add(5)
            if m.rely in (1, 3): rel1.add(6)
            if m.rely in (2, 3): rel2.add(6)
        if m.kind == "brace" and self.brace_pins:
            rel1, rel2 = {5, 6}, {5, 6}                 # local: release bending, keep torsion (dir 4)
            axis = tuple((p2[q] - p1[q]) / L for q in range(3))
        pm = self._pin_mats(m, L) if (rel1 or rel2) else (1, 2)
        if rel1:
            end1 = PIN_NODE0 + m.tag * 10 + 1
            ops.node(end1, *p1); self._pin(m.n1, end1, rel1, axis, yp, mats=pm)
        if rel2:
            end2 = PIN_NODE0 + m.tag * 10 + 2
            ops.node(end2, *p2); self._pin(m.n2, end2, rel2, axis, yp, mats=pm)
        if self._is_secondary(m):
            from .sections_fiber import cfs_section_props, G_KSI, E_KSI
            pr = cfs_section_props(m.section) or {}
            A = float(pr.get("A") or getattr(m, "A", 0.5) or 0.5)
            Ix = float(pr.get("Ix") or 5.0); Iy = float(pr.get("Iy") or 1.0); J = float(pr.get("J") or 1e-3)
            if tr in (1, 2):
                Iy_el, Iz_el = Iy, Ix
            else:
                Iy_el, Iz_el = Ix, Iy
            et = SUB_ELE0 + m.tag * 100
            ops.element("elasticBeamColumn", et, end1, end2, A, E_KSI, G_KSI, J, Iy_el, Iz_el, tr)
            self.elems.append(dict(tag=et, mtag=m.tag, kind=m.kind, role=m.role, section=m.section,
                                   secTag=0, s=0, n1=end1, n2=end2, L=L))
            self.sub_nodes[m.tag] = [end1, end2]
            return

        # Optional rigid end offsets on primary beams (continuous FR joint continuity).
        off_frac = self._offset_frac() if (m.kind == "beam" and not self._is_secondary(m)) else 0.0
        if off_frac > 0 and getattr(self, "peb", None):
            raise ValueError("rigid end offsets are not supported with the NL-33 PEB restraint system (stations and "
                             "warping lengths would be lost); run the PEB DDM without --rigid-end-offset")
        if off_frac > 0:
            from .sections_fiber import elastic_props, E_KSI, G_KSI, E_MPA, G_MPA, MM_PER_IN
            nmm = getattr(self, "_fibre_units", "kip-in") == "N-mm"
            lo_, hi_ = (3.0 * MM_PER_IN, 12.0 * MM_PER_IN) if nmm else (3.0, 12.0)
            off = max(lo_, min(hi_, off_frac * L))
            if 2 * off >= 0.5 * L:
                off = 0.1 * L
            ux = (p2[0] - p1[0]) / L
            uy = (p2[1] - p1[1]) / L
            uz = (p2[2] - p1[2]) / L
            n_i = SUB_NODE0 + m.tag * 100 + 90
            n_j = SUB_NODE0 + m.tag * 100 + 91
            xi = (p1[0] + ux * off, p1[1] + uy * off, p1[2] + uz * off)
            xj = (p2[0] - ux * off, p2[1] - uy * off, p2[2] - uz * off)
            ops.node(n_i, *xi); ops.node(n_j, *xj)
            A, Ix, Iy, J = elastic_props(m.section)
            A = A or 10.0; Ix = Ix or 100.0; Iy = Iy or 10.0; J = J or 1.0
            E_st, G_st = E_KSI, G_KSI
            if nmm:   # WP4.7-type unit fix: inch CSV props -> mm, MPa moduli for the N-mm DDM
                A *= MM_PER_IN ** 2; Ix *= MM_PER_IN ** 4; Iy *= MM_PER_IN ** 4; J *= MM_PER_IN ** 4
                E_st, G_st = E_MPA, G_MPA
            scale = 1000.0
            # Steltic beam transf 3: strong = local y → Iy_el=Ix, Iz_el=Iy
            Iy_el, Iz_el = Ix * scale, Iy * scale
            et_i = SUB_ELE0 + m.tag * 100 + 80
            et_j = SUB_ELE0 + m.tag * 100 + 81
            ops.element("elasticBeamColumn", et_i, end1, n_i, A * scale, E_st, G_st, J * scale, Iy_el, Iz_el, tr)
            ops.element("elasticBeamColumn", et_j, n_j, end2, A * scale, E_st, G_st, J * scale, Iy_el, Iz_el, tr)
            self.elems.append(dict(tag=et_i, mtag=m.tag, kind=m.kind, role=m.role, section=m.section,
                                   secTag=0, s=-1, n1=end1, n2=n_i, L=off, dirn=m.dirn, rigid_stub=True, span=(0.0, off), Lm=L))
            self.elems.append(dict(tag=et_j, mtag=m.tag, kind=m.kind, role=m.role, section=m.section,
                                   secTag=0, s=nsub, n1=n_j, n2=end2, L=off, dirn=m.dirn, rigid_stub=True, span=(L - off, L), Lm=L))
            secTag = self._section(m)
            L_fib = L - 2 * off
            chain = [n_i]
            for s in range(1, nsub):
                f = s / nsub
                offb = bmag * L * math.sin(math.pi * (off + f * L_fib) / L)
                x = xi[0] + (xj[0] - xi[0]) * f + bv[0] * offb
                y = xi[1] + (xj[1] - xi[1]) * f + bv[1] * offb
                z = xi[2] + (xj[2] - xi[2]) * f + bv[2] * offb
                t = SUB_NODE0 + m.tag * 100 + s
                ops.node(t, x, y, z)
                chain.append(t)
            chain.append(n_j)
            self.sub_nodes[m.tag] = [end1] + chain + [end2]
            etype = "dispBeamColumn" if self.fast else "forceBeamColumn"
            for s in range(nsub):
                tag = SUB_ELE0 + m.tag * 100 + s
                extra = () if self.fast else ("-iter", 20, 1e-8)
                ops.element(etype, tag, chain[s], chain[s + 1], tr, secTag, *extra)
                self.elems.append(dict(tag=tag, mtag=m.tag, kind=m.kind, role=m.role, section=m.section,
                                       secTag=secTag, s=s, n1=chain[s], n2=chain[s + 1],
                                       L=L_fib / nsub, dirn=m.dirn,
                                       span=(off + s * L_fib / nsub, off + (s + 1) * L_fib / nsub), Lm=L))
            return

        fr = self._fractions(m, nsub)
        secTags = [self._section(m, self._wl_at(m, 0.5 * (fr[q] + fr[q + 1]))) for q in range(len(fr) - 1)]
        chain = [end1]
        for s, f in enumerate(fr[1:-1], start=1):
            off = bmag * L * math.sin(math.pi * f)
            x = p1[0] + (p2[0] - p1[0]) * f + bv[0] * off
            y = p1[1] + (p2[1] - p1[1]) * f + bv[1] * off
            z = p1[2] + (p2[2] - p1[2]) * f + bv[2] * off
            t = SUB_NODE0 + m.tag * 100 + s
            ops.node(t, x, y, z)
            chain.append(t)
            self.__dict__.setdefault("_frac_nodes", {})[(int(m.tag), round(f, 9))] = t
        chain.append(end2)
        self.sub_nodes[m.tag] = chain
        etype = "dispBeamColumn" if self.fast else "forceBeamColumn"
        uniform = fr == [0.0] + [s / nsub for s in range(1, nsub)] + [1.0]   # no station: pre-NL-33 arithmetic
        for s in range(len(fr) - 1):
            tag = SUB_ELE0 + m.tag * 100 + s
            extra = () if self.fast else ("-iter", 20, 1e-8)
            ops.element(etype, tag, chain[s], chain[s + 1], tr, secTags[s], *extra)
            Ls, sp = ((L / nsub, (L * s / nsub, L * (s + 1) / nsub)) if uniform else
                      (L * (fr[s + 1] - fr[s]), (L * fr[s], L * fr[s + 1])))
            self.elems.append(dict(tag=tag, mtag=m.tag, kind=m.kind, role=m.role, section=m.section,
                                   secTag=secTags[s], s=s, n1=chain[s], n2=chain[s + 1], L=Ls, dirn=m.dirn,
                                   span=sp, Lm=L))

    def _fractions(self, m, nsub):
        """Sub-element node positions (fractions of the member, 0 and 1 included). Without a station: exactly s / nsub,
        as before. With NL-33 PEB restraint stations inside this HR element: the stations, and every gap longer than
        L / nsub split equally -- no sub-element longer than the uniform one, and no sliver next to a station."""
        base = [s / nsub for s in range(1, nsub)]
        st = list(((getattr(self, "peb", None) or {}).get("member_fracs") or {}).get(int(m.tag), ()))
        if not st:
            return [0.0] + base + [1.0]
        pts = [0.0] + sorted(set(round(f, 9) for f in st if 0.0 < f < 1.0)) + [1.0]
        out = [0.0]
        for a, b in zip(pts, pts[1:]):                # gaps longer than L / nsub get equal intermediate nodes
            k = max(1, math.ceil((b - a) * nsub - 1e-6))
            out += [round(a + (b - a) * q / k, 9) for q in range(1, k)] + [b]
        return out

    # ------------------------------------------------------------------ loads
    def apply_gravity(self, fD, fL, fLr, pres, fS=0.0, meta=None):
        """Gravity for one combination.

        India (NL-14): the HR engine's own gravity (snl.hr_gravity -- static_model.apply_gravity_state states D / L /
        Lr / S, element by element, with member self-weight and nodal dead loads) combined with the factors and replayed
        on the GMNIA sub-elements by span fraction -- the same loads the design used, which the gravity-transfer gate
        then checks. Without the HR engine, and on the USA path: the two-way tributary UDL below (kip/in, local z down)."""
        from .loads import beam_udl
        total = 0.0
        india = self._india()
        if india:
            hr = getattr(self.nm, "_hr_gravity", None)
            if hr is None:
                try:
                    from snl import hr_gravity as HG
                    hr = HG.ensure(self.nm.job_dir) or False
                except Exception as ex:                       # noqa: BLE001
                    if type(ex).__name__ == "GravityRecordFailed":   # review L10: never replaced silently
                        raise
                    print("[gmnia] HR gravity state unavailable (%s) -- own tributary loads" % ex)
                    hr = False
                self.nm._hr_gravity = hr
            if hr:
                from snl import hr_gravity as HG
                facs = HG.factors_for(fD, fL, fLr, meta, fS=fS)   # NL-15: partial snow, crane, vertical EQ
                loads = HG.combine(hr, facs)
                chains = {}
                for e in self.elems:
                    sp, Lm = e.get("span"), e.get("Lm") or e.get("L")
                    if sp and Lm:
                        chains.setdefault(int(e["mtag"]), []).append((e["tag"], sp[0] / Lm, sp[1] / Lm))
                    elif e.get("s") in (0, None):
                        chains.setdefault(int(e["mtag"]), []).append((e["tag"], 0.0, 1.0))
                scale = 1.0 if getattr(self, "_fibre_units", "kip-in") == "N-mm" else None
                if scale is None:
                    from snl.india_units import KIP_TO_N, MM_PER_IN
                    info = HG.apply(ops, loads, chains, force_scale=1.0 / KIP_TO_N, length_scale=1.0 / MM_PER_IN)
                else:
                    info = HG.apply(ops, loads, chains)
                self.gravity_info = dict(info, basis="HR engine gravity states (snl.hr_gravity)")
                tot = 0.0
                for name, f in facs.items():
                    st = (hr.get("states") or {}).get(name)
                    if st and f:
                        tot += f * float(st.get("total_N") or 0.0)
                return tot if scale == 1.0 else tot / 4448.2216152605
        for e in self.elems:
            if e["kind"] != "beam" or (e.get("rigid_stub") and not india):
                continue
            m = self.nm.by_tag()[e["mtag"]] if not hasattr(self, "_bt") else self._bt[e["mtag"]]
            # India: exact sub-element span along the member (stubs loaded too: the offset length was unloaded before), and
            # the two-way triangular tributary integrated with 3-point Gauss point loads (a sub-element UDL at the mid
            # width under-states the midspan moment by ~6 % at 4 sub-elements -- gravity gate, IN_Ex13 roof beams)
            if india and e.get("span") and not e.get("rigid_stub"):
                s0, s1 = e["span"]; h = 0.5 * (s1 - s0)
                for xg, wg in ((-0.7745966692414834, 5 / 9), (0.0, 8 / 9), (0.7745966692414834, 5 / 9)):
                    sp = 0.5 * (s0 + s1) + xg * h
                    wp = beam_udl(self.cfg, self.nm, pres, m, e["s"], self.nsub_beam, fD, fL, fLr, span=(sp, sp))
                    P = wp * wg * h
                    if P:
                        ops.eleLoad("-ele", e["tag"], "-type", "-beamPoint", 0.0, -P, (sp - s0) / (s1 - s0))
                        total += P
                continue
            w = beam_udl(self.cfg, self.nm, pres, m, e["s"], self.nsub_beam, fD, fL, fLr, span=(e.get("span") if india else None))
            if w:
                ops.eleLoad("-ele", e["tag"], "-type", "-beamUniform", 0.0, -w, 0.0)
                total += w * e["L"]
        return total        # no member self-weight: the HR gravity model (static_model.apply_gravity) applies none

    def _india(self):
        plan = self.cfg.get("load_plan") if isinstance(self.cfg, dict) else None
        return bool(plan) and str(plan.get("jurisdiction") or "").lower() == "india"

    def apply_lateral(self, lat):
        for k, (fx, fy, mz) in lat.items():
            # multi-storey: level index -> rigid-diaphragm master
            mt = k * 100000 + 99999
            if mt in self.nm.nodes:
                ops.load(mt, fx, fy, 0.0, 0.0, 0.0, mz)
            elif k in self.nm.nodes:
                # portal / no-diaphragm: keys are real node tags
                ops.load(k, fx, fy, 0.0, 0.0, 0.0, mz)

    def prepare(self):
        self._bt = self.nm.by_tag()
        return self

    # ------------------------------------------------------------------ export
    def export_py(self, path, header=""):
        """Write a standalone replay of this model (same style as Steltic's model_opensees.py)."""
        rec = []
        funcs = ["wipe", "model", "node", "fix", "mass", "geomTransf", "uniaxialMaterial", "section",
                 "fiber", "beamIntegration", "element", "rigidDiaphragm"]
        orig = {f: getattr(ops, f) for f in funcs}
        def shim(fn, real):
            def w(*a):
                rec.append((fn, list(a))); return real(*a)
            return w
        for f, real in orig.items():
            setattr(ops, f, shim(f, real))
        try:
            self.build()
        finally:
            for f, real in orig.items():
                setattr(ops, f, real)
        lines = ['"""GMNIA model exported by steltic_ddm -- %s' % header,
                 'Fibre forceBeamColumn / Corotational / imperfections as recorded. Run: python model_gmnia.py"""',
                 "import openseespy.opensees as ops", ""]
        for cmd, a in rec:
            lines.append("ops.%s(%s)" % (cmd, ", ".join(repr(x) for x in a)))
        lines += ["", 'print("nodes:", len(ops.getNodeTags()), " elements:", len(ops.getEleTags()))']
        open(path, "w").write("\n".join(lines) + "\n")
        return path
