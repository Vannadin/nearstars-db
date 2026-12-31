# 지각 기록 경로 시험 — KView(k 하위 클래스)가 ρ 계열만 바꾸고 k=1 에서 비트 그대로인지, 폐포 밖에 있는지, 기록 경로가 늘 KView 를 짓는지, 지각 뷰·N1·N2 (지각 기록 경로 등록 6508139b + 사후 노트 1)
"""Crust record-route registration (rewrite/layers/crust-rr-prereg.frozen.md, 6508139b) and its post-freeze note 1:
- A.3: kview / crust_view are outside the fall-set closure; the B2 table pin (material_assemblage.py's blob) is unmoved;
- A.4: KView at k = 1.0 is bit-equal to a plain AssemblageView, and at k = 1.01 scales the ρ family once and nothing else;
- A.5: kview's bytes enter solver_code_bytes;
- A.6: every record-route assemblage view that reads its table is a KView; `fresh` carries k; HandOver is shareable; the ρ hand-out sites;
- (a1): the crust view's ρ, dT/dP and transitions; N1 (density_factor_material); N2 (member_axis).
Every record load needs the committed fall sets of the code tip (G7); the view tests are zero-solve."""
import ast
import dataclasses
import importlib.util
import math
import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

from solver import body as bd
from solver import coexist, context, crust_view, fall_sets, from_v1, kview, member, result
from solver import material_assemblage as ma
from solver import material_registry as mr
from solver import read_view as rv
from solver import solve as sv
from solver import stepper as st

HERE = Path(__file__).resolve().parent.parent
RECORDS = ("silicate_slb_default_bse", "silicate_slb_mars_khan2022", "silicate_slb_earth_dmm_wh2005")
PS = (1.0e8, 3.0e9, 1.2e10, 3.0e10, 8.0e10, 1.3e11, 1.5e11, 1.8e11)   # the last two: the taper zone (r2 H1 on note 1)
TS = (1600.0, 2000.0, 2500.0, 3200.0)
K = 1.01
_REG = {}


def _registry():
    """One registry load per process (A6: a test-module memo, never solver state)."""
    if "reg" not in _REG:
        reg = mr.load(only=set(RECORDS) | {"silicate_prem_zeng2016", "silicate_crust_const", "silicate_basal_const"})
        if isinstance(reg, mr.LoadStop):
            raise AssertionError(f"registry STOP: {reg.id} {dict(reg.evidence)}")
        _REG["reg"] = reg
    return _REG["reg"]


def _table_route():
    """The record route with every silicate view on its record's table, as before the records named a read: the KView
    tests' route. The basal and crust views, which read the table on both routes, are as shipped."""
    real = sv._assemblage_view
    return unittest.mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


def _pair(rid, k):
    """(plain AssemblageView, KView at k) of record `rid`, as solve._assemblage_view builds them (with the hand-over)."""
    reg = _registry()
    rec = from_v1.thaw(reg.get(rid))
    table = reg.tables[rid]
    hid = rec["assemblage"].get("handover")
    ho = ma.HandOver(from_v1.thaw(reg.get(hid)), reg.tables[hid], rid, 1.5 * float(rec["assemblage"]["p_dataset"])) \
        if hid and rid in reg.tables.get(hid, {}).get("blocks", {}) else None
    return ma.view(rec, table, 1600.0, 0.0, 0.0, ho), kview.view(rec, table, 1600.0, 0.0, 0.0, ho, k)


def _swap_points(v, n=3):
    """(curve, p, t) a hair either side of up to n cut swap curves' middle row P_b."""
    out = []
    for c in v._cut:
        if c.kind != "swap":
            continue
        r = c.rows[len(c.rows) // 2]
        out.append((c, r["p_b"], r["t"]))
        if len(out) == n:
            break
    return out


def _melt_point(v):
    """A (P, T) where the melt fraction is 1 (state's liquid-alone return), or None."""
    for p in (1.0e9, 3.0e9, 1.0e10):
        for t in (3000.0, 3500.0, 4000.0, 4500.0, 5000.0):
            if ma._lm().silicate_melt_phi(p, t, v.variant) >= 1.0:
                return p, t
    return None


class Closure(unittest.TestCase):
    """Note 1 A.3: outside every closure, for good (r2 pin 1); the B2 pin unmoved."""

    def test_new_modules_outside_the_fall_set_closure(self):
        got = fall_sets.closure()
        self.assertIn("material_assemblage", got)
        self.assertNotIn("kview", got)
        self.assertNotIn("crust_view", got)

    def test_material_assemblage_blob_is_the_tables_b2_pin(self):
        reg = _registry()
        own = ma.module_blob()
        for rid in RECORDS:
            mono = reg.tables[rid]["closure_terms"]["monotone"]
            self.assertEqual(mono["material_assemblage_blob"], own, rid)


class KViewIdentity(unittest.TestCase):
    """Note 1 A.4 (a): k = 1.0 is bit-equal to the plain view, and takes no branch."""

    def test_k1_bit_equal_over_the_grid(self):
        for rid in RECORDS:
            plain, kv = _pair(rid, 1.0)
            for p in PS:
                for t in TS:
                    with self.subTest(rid=rid, p=p, t=t):
                        a, b = plain.state(p, t), kv.state(p, t)
                        self.assertEqual(repr(a), repr(b))
                        self.assertEqual(repr(plain.density(p, t)), repr(kv.density(p, t)))
                        self.assertEqual(repr(plain.dtdp(p, t)), repr(kv.dtdp(p, t)))
                        self.assertEqual(repr(plain.phase_read(p, t)), repr(kv.phase_read(p, t)))
                        self.assertEqual(repr(plain.s_path(p, t)), repr(kv.s_path(p, t)))
            self.assertEqual(plain.transitions(), kv.transitions())
            for c, p, t in _swap_points(plain):
                ck = next(x for x in kv._cut if x.id == c.id)
                for side in (-1, 1):
                    self.assertEqual(repr(coexist.side_rho(plain, p, t, {c: side})),
                                     repr(coexist.side_rho(kv, p, t, {ck: side})))

    def test_k1_takes_no_branch(self):
        """At 1.0 KView.state hands back the base's own tuple object (no multiply ran)."""
        _plain, kv = _pair(RECORDS[0], 1.0)
        sentinel = (1234.5, 0.25, ())
        with unittest.mock.patch.object(ma.AssemblageView, "state", lambda self, p, t, guess_rho=None: sentinel):
            self.assertIs(kv.state(3.0e10, 2000.0), sentinel)


class KViewScaling(unittest.TestCase):
    """Note 1 A.4 (b): at k = 1.01 the ρ family is ×k exactly once; every other output is bit-equal."""

    def _notes_scaled_once(self, na, nb, seen=None, key=None, view=None):
        """Each note bit-equal apart from its scale's ρ entry, which is exactly k × the k = 1 entry for every term note
        (`_term_notes` / `_taper_term_notes`), the floor regime included: k·max(ρ_s, F_ρ) (frozen §1 (a2) site 3;
        directing's ruling on 68's H2). The closure note's constant 1.0 stays 1.0."""
        self.assertEqual(len(na), len(nb))
        for x, y in zip(na, nb):
            sx, sy = getattr(x, "scale", None), getattr(y, "scale", None)
            if sx is None:
                self.assertEqual(x, y)
                continue
            self.assertEqual(dataclasses.replace(x, scale=None), dataclasses.replace(y, scale=None))
            self.assertEqual(sx[1:], sy[1:])                 # dT/dP and c_P scales unchanged
            if x.edge == ma.CLOSURE_NOTE[0]:
                self.assertEqual(sy[0], sx[0])
                continue
            self.assertEqual(sy[0], K * sx[0], (x.edge, sx, sy))   # exactly ×k, once
            if seen is not None:
                seen.add(key)

    #: (record, P, T) in the floor-crossing regime 68 measured (code note 1 H2): default_bse's k = 1 ρ scale is the
    #: term block's floor F_ρ there, with ρ_s just under it
    FLOOR_PTS = (("silicate_slb_default_bse", 1.418e8, 1894.3), ("silicate_slb_default_bse", 2.7e6, 1778.0),
                 ("silicate_slb_default_bse", 5.0e7, 1943.0))

    def test_rho_family_scaled_once(self):
        seen = set()
        for rid in RECORDS:
            plain, kv = _pair(rid, K)
            extra = [(p, t) for r, p, t in self.FLOOR_PTS if r == rid]
            for p, t in [(p, t) for p in PS for t in TS] + extra:
                a = plain.state(p, t)
                b = kv.state(p, t)
                with self.subTest(rid=rid, p=p, t=t):
                    if isinstance(a, st.Stop):
                        self.assertEqual(repr(a), repr(b))
                        continue
                    self.assertEqual(b[0], K * a[0])
                    self.assertEqual(b[1], a[1])
                    self._notes_scaled_once(a[2], b[2], seen, "taper" if p > plain.p_dataset else "table", plain)
                    self.assertEqual(kv.density(p, t), K * plain.density(p, t))
                    self.assertEqual(kv.dtdp(p, t), plain.dtdp(p, t))
        # sites 3 and 3b are exercised: a BandNote ρ scale scaled by k was seen below and above p_dataset (N9, N9b)
        self.assertEqual(seen, {"table", "taper"})

    def test_floor_regime_is_on_the_grid(self):
        """The floor-crossing points do reach the floor regime: a term note's k = 1 ρ scale equals its block's F_ρ
        (68 H2's crossover), so the exact-×k assertion covers k·max(ρ_s, F_ρ) there."""
        plain, _kv = _pair("silicate_slb_default_bse", K)
        floors = {plain._terms[k][1][0] for k in ma.TERM_NOTES if plain._terms[k][1]}
        hit = [n.scale[0] for r, p, t in self.FLOOR_PTS for n in plain.state(p, t)[2]
               if getattr(n, "scale", None) is not None and n.edge != ma.CLOSURE_NOTE[0] and n.scale[0] in floors]
        self.assertTrue(hit)

    def test_melt_return_scaled_once(self):
        plain, kv = _pair(RECORDS[0], K)
        pt = _melt_point(plain)
        self.assertIsNotNone(pt, "no liquid-alone point found on the probe grid")
        a, b = plain.state(*pt), kv.state(*pt)
        self.assertEqual(b[0], K * a[0])
        self.assertEqual(b[1:], a[1:])

    def test_side_rho_scaled_once(self):
        for rid in RECORDS[:2]:
            plain, kv = _pair(rid, K)
            pts = _swap_points(plain)
            self.assertTrue(pts, rid)
            for c, p, t in pts:
                ck = next(x for x in kv._cut if x.id == c.id)
                for side in (-1, 1):
                    a, b = coexist.side_rho(plain, p, t, {c: side}), coexist.side_rho(kv, p, t, {ck: side})
                    if isinstance(a, st.Stop):
                        self.assertEqual(repr(a), repr(b))
                        continue
                    self.assertEqual(b, K * a)

    def test_entropy_phase_and_handover_unscaled(self):
        """Every field the build-time ∂s/∂T check depends on is the plain view's (directing (2), 68 check 2)."""
        for rid in RECORDS:
            plain, kv = _pair(rid, K)
            for p in PS:
                for t in TS:
                    with self.subTest(rid=rid, p=p, t=t):
                        self.assertEqual(repr(plain.s_path(p, t)), repr(kv.s_path(p, t)))
                        self.assertEqual(repr(plain.phase_read(p, t)), repr(kv.phase_read(p, t)))
            self.assertEqual(plain.transitions(), kv.transitions())
            pts = ma.s_monotone_points(plain)[::97]
            self.assertEqual(ma.s_monotone_check(plain, pts), ma.s_monotone_check(kv, pts))
            if plain.handover is not None:
                self.assertIs(kv.handover, plain.handover)


class Construction(unittest.TestCase):
    """Note 1 A.6: the record route always builds KView; fresh carries k; HandOver is shareable; the ρ sites."""

    def _views(self, name):
        body, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml")
        opt = context.Options(silicate_records=True)
        return body, sv._views(body, registry=sv.registry_for(body, opt), silicate=True)

    def test_record_route_builds_kview(self):
        for name in ("earth", "mars", "venus", "pandora"):
            body, views = self._views(name)
            self.assertIsInstance(views["mantle"], rv.ReadView, name)          # as shipped: the record's read
            with _table_route():
                body, views = self._views(name)
            self.assertIsInstance(views["mantle"], kview.KView, name)
            for lid, v in views.items():
                if isinstance(v, ma.AssemblageView):
                    self.assertIsInstance(v, kview.KView, f"{name}.{lid}")
                if isinstance(v, ma.BasalView):
                    self.assertIsInstance(v.overlying, kview.KView, f"{name}.{lid}")

    def test_fresh_carries_k_and_is_pristine(self):
        _plain, kv = _pair(RECORDS[1], 1.0)
        kv._s1_plan, kv._a4_band = object(), object()
        kv._marks["dropped"].add("x")
        got = kv.fresh(K)
        self.assertIsInstance(got, kview.KView)
        self.assertEqual(got.density_factor, K)
        self.assertFalse(hasattr(got, "_s1_plan") or hasattr(got, "_a4_band"))
        self.assertEqual(got._marks["dropped"], set())
        self.assertIs(got.handover, kv.handover)
        self.assertEqual(got.t_pot, kv.t_pot)

    def test_views_at_rebuilds_fresh_and_refuses_a_bare_view(self):
        body, views = self._views("venus")                                        # as shipped: the read's own fresh view
        views["mantle"]._s1_plan = object()
        got = sv._views_at(body, views, K)
        self.assertIsInstance(got["mantle"], rv.ReadView)
        self.assertFalse(hasattr(got["mantle"], "_s1_plan"))
        self.assertEqual(got["mantle"].density_factor, K)
        self.assertIs(got["crust"], views["crust"])                               # the crust reads the table view, not the trial
        with _table_route():
            body, views = self._views("venus")
        views["mantle"]._s1_plan, views["mantle"]._a4_band = object(), object()   # a used view (N12)
        got = sv._views_at(body, views, K)
        self.assertFalse(hasattr(got["mantle"], "_s1_plan") or hasattr(got["mantle"], "_a4_band"))
        self.assertIsInstance(got["mantle"], kview.KView)
        self.assertEqual(got["mantle"].density_factor, K)
        self.assertIsNot(got["mantle"], views["mantle"])
        self.assertIs(got["crust"].overlying, got["mantle"])
        self.assertIsInstance(got["crust"], crust_view.CrustView)
        bare = dict(views)
        m = views["mantle"]
        bare["mantle"] = ma.view(*m._inputs)
        with self.assertRaisesRegex(RuntimeError, "fits only density_factor, on a KView"):
            sv._views_at(body, bare, K)

    def test_handover_holds_no_state_set_after_init(self):
        """Sharing one HandOver across fresh views is safe: outside __init__ nothing assigns, augments, subscripts into
        or mutates (append/extend/update/insert/pop/clear/setdefault…) an attribute of self (r2 R1 on note 1)."""
        tree = ast.parse((HERE / "material_assemblage.py").read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "HandOver")
        self.assertEqual(_late_self_writes(cls), [])

    def test_late_self_write_detector_bites(self):
        """The detector's own control: each write form planted in a method is found."""
        for line in ("self.x = 1", "self.x += 1", "self.rows[0] = 1", "self.rows.append(1)", "self.d.update({})",
                     "self.d.setdefault(1, 2)", "self.rows.pop()", "self.rows.clear()"):
            cls = ast.parse(f"class H:\n    def __init__(self):\n        pass\n    def m(self):\n        {line}\n").body[0]
            self.assertTrue(_late_self_writes(cls), line)

    def test_fall_set_build_view_is_a_plain_assemblage_view(self):
        """Frozen G7's «the build runs at k = 1.0», restated for (ii) (r2 R4 on note 1): the build's view is not a KView."""
        from solver import rho_fall_build as rfb
        v = rfb._view(RECORDS[0])
        self.assertIs(type(v), ma.AssemblageView)
        self.assertFalse(hasattr(v, "density_factor"))

    def test_material_bytes_equal_at_k1(self):
        """N13 restated (r2 H2 on note 1), on one tree: _material_bytes of a KView at 1.0 equals a plain view's."""
        import hashlib
        import json
        from solver import legacy_materials as lm
        plain, kv = _pair(RECORDS[0], 1.0)
        # the k-free bytes, recomputed by the pre-step algorithm (engine bytes, layer id, record, hand-over record): a
        # KView at 1.0 must add nothing to it (a mutant adding k at 1.0 moves both views' bytes alike, so the plain
        # view alone is not a control)
        h = hashlib.sha256(lm.material_bytes())
        h.update(b"mantle")
        h.update(json.dumps(result.plain(kv.record), sort_keys=True, separators=(",", ":")).encode())
        if kv.handover is not None:
            h.update(b"handover")
            h.update(json.dumps(result.plain(kv.handover.record), sort_keys=True, separators=(",", ":")).encode())
        self.assertEqual(sv._material_bytes({"mantle": kv}), h.digest())
        self.assertEqual(sv._material_bytes({"mantle": plain}), h.digest())
        _p, k2 = _pair(RECORDS[0], K)
        self.assertNotEqual(sv._material_bytes({"mantle": k2}), h.digest())

    def test_rho_scale_sites_are_pinned(self):
        """r2 H1 on note 1: every BandNote built with a scale in material_assemblage.py, by function; _term_notes and
        _taper_term_notes carry ρ (KView overrides both), _closure_note's ρ entry is the constant 1.0."""
        tree = ast.parse((HERE / "material_assemblage.py").read_text(encoding="utf-8"))
        got = []
        for f in ast.walk(tree):
            if isinstance(f, ast.FunctionDef):
                got += [f.name for n in ast.walk(f) if isinstance(n, ast.Call) and getattr(n.func, "attr", None) ==
                        "BandNote" and any(k.arg == "scale" for k in n.keywords)]
        self.assertEqual(sorted(got), ["_closure_note", "_taper_term_notes", "_taper_term_notes", "_term_notes",
                                       "_term_notes"])
        overridden = {n for n in vars(kview.KView) if not n.startswith("__")}
        self.assertTrue({"state", "_term_notes", "_taper_term_notes"} <= overridden)

    def test_rho_hand_out_sites_are_pinned(self):
        """r2 pin 4: a new ρ hand-out site in the base turns this red until it is decided for KView."""
        src = (HERE / "material_assemblage.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        av = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "AssemblageView")
        state = next(f for f in av.body if isinstance(f, ast.FunctionDef) and f.name == "state")
        tuples = [n for n in ast.walk(state) if isinstance(n, ast.Return) and isinstance(n.value, ast.Tuple)]
        self.assertEqual(len(tuples), 2)
        self.assertEqual(_rho_read_callers(), RHO_READ_CALLERS)
        # r2 on note 1 (rule-3): _edge_read's callers are the base's internal repair and fall path, unscaled by design;
        # a new caller outside it turns this red until it is decided for KView
        callers = sorted({f.name for f in av.body if isinstance(f, ast.FunctionDef) for n in ast.walk(f)
                          if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "_edge_read"})
        self.assertEqual(callers, ["_fall_bridge", "_fall_piece", "_row_step_lambdas", "_row_steps_up"])


_MUTATORS = ("append", "extend", "update", "insert", "pop", "popitem", "clear", "setdefault", "remove", "add",
             "discard", "sort", "reverse")


def _late_self_writes(cls) -> list:
    """Writes to self's attributes in methods other than __init__ (assign, augment, subscript-assign, mutating call)."""
    def on_self(t):
        while isinstance(t, (ast.Subscript, ast.Attribute)):
            if isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name) and t.value.id == "self":
                return True
            t = t.value
        return False
    out = []
    for f in cls.body:
        if not isinstance(f, ast.FunctionDef) or f.name == "__init__":
            continue
        for n in ast.walk(f):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(
                n, (ast.AugAssign, ast.AnnAssign)) else []
            out += [f"{f.name}:{ast.unparse(t)}" for t in targets if on_self(t)]
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _MUTATORS \
                    and on_self(n.func.value):
                out.append(f"{f.name}:{ast.unparse(n.func)}()")
    return out


#: the functions that call `_read(…, fields=("rho",))` at the code tip (r2 pin 4), each decided: coexist.side_rho is site
#: 4 (×k); material_assemblage._edge_read is the base's internal ρ-bridge edge read, unscaled by design (§1 (a2): the
#: internal read, the ρ repair and the fall-set intervals see what the sets were built on)
RHO_READ_CALLERS = ["coexist.py:side_rho", "material_assemblage.py:_edge_read"]


def _rho_read_callers():
    out = set()
    for name in ("material_assemblage.py", "coexist.py"):
        tree = ast.parse((HERE / name).read_text(encoding="utf-8"))
        for f in ast.walk(tree):
            if not isinstance(f, ast.FunctionDef):
                continue
            for n in ast.walk(f):
                if isinstance(n, ast.Call) and getattr(n.func, "attr", None) == "_read":
                    for kw in n.keywords:
                        if kw.arg == "fields" and isinstance(kw.value, ast.Tuple) and \
                                [getattr(e, "value", None) for e in kw.value.elts] == ["rho"]:
                            out.add(f"{name}:{f.name}")
    return sorted(out)


class RoutePurity(unittest.TestCase):
    """N2 / N19 (r2 H10): every mantle trial view, on the main closure and on the warm T_pot + δ solve, is of the route's own
    class with the trial k; a KView also has the state's own T_pot (the warm solve's views are unsupplied, so T_pot + δ). A
    ReadView holds no T_pot."""

    def test_main_and_warm_trial_views(self):
        with _table_route():
            self._trial_views(kview.KView)
        self._trial_views(rv.ReadView)

    def _trial_views(self, kind):
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        opt = context.Options(silicate_records=True)
        reg = sv.registry_for(body, opt)
        views = sv._views(body, registry=reg, silicate=True)
        for x in (0.97, 1.02):
            v = sv._views_at(body, views, x)["mantle"]
            self.assertIsInstance(v, kind)
            self.assertEqual(v.density_factor, x)
            if kind is kview.KView:
                self.assertEqual(v.t_pot, body.surface.t_pot)
        seen = []

        def stub(b, vx, xx, o, want_graze=True):
            seen.append((type(vx["mantle"]), vx["mantle"].density_factor, getattr(vx["mantle"], "t_pot", None), xx))
            return st.Stop("planted", None)
        with unittest.mock.patch.object(sv, "inward", stub):
            sv._with_sensitivity(body, views, 1.0, opt, None, (), supplied=False, ctx=None, registry=reg)
        self.assertTrue(seen)
        for cls, k, t_pot, xx in seen:
            self.assertIs(cls, kind)
            self.assertEqual(k, xx)
            self.assertEqual(t_pot, body.surface.t_pot + opt.sensitivity_dt if kind is kview.KView else None)


#: the profile-mass line (post-result note to 6508139b, r2's check): |∫ k·ρ_KView(1) dV / Δm_profile − 1| ≤ PMASS_TOL. The
#: trapezoid residual measured at 3c017d69 is +1.14e-6 (Venus, 940 nodes) and −4.0e-7 (Mars, 498), so 1e-5 is ≥ 9× it;
#: an unscaled fraction f of the mantle shows as ≈ −f·(k − 1)/k, so the line catches f ≥ 2.8 % on Venus, ≥ 0.08 % on Mars
PMASS_TOL = 1.0e-5


@unittest.skipUnless(os.environ.get("NEARSTARS_HEAVY") == "1",
                     "NEARSTARS_HEAVY=1 (a crusted record-route solve per body, minutes)")
class ProfileMass(unittest.TestCase):
    """r2's direct check of k's coverage (post-result note to 6508139b, directing 12-05): on a crusted inversion body on
    the record route, the mantle's mass increment from the Answer's own profile equals ∫ k·ρ_view dV over that profile
    (the view at k = 1, read at the profile's own (P, T)), to PMASS_TOL; at k = 1 instead it misses by ≈ (k − 1)/k (the
    control that the line resolves k)."""

    def _check(self, name):
        import math
        from solver import material_registry as mreg, run_oracle as ro
        reg = mreg.load()
        body = ro.load_body(str(HERE.parent / "engine" / "bodies" / f"{name}.yaml"), reg, True)
        ans, k = sv.solve(body, context.Options(silicate_records=True, sensitivity_dt=0.0), registry=reg)
        self.assertIsInstance(ans, result.Answer, name)
        v1 = sv._views(body, registry=reg, silicate=True)["mantle"].fresh(1.0)
        pr = ans.profiles["mantle"]
        m, r, p, t = pr["m"], pr["r"], pr["P"], pr["T"]
        rho = [float(getattr(g, "v", g)) for g in (v1.density(max(pi, 1e5), ti) for pi, ti in zip(p, t))]
        dm = m[-1] - m[0]
        w = sum(0.5 * (4 * math.pi * r[i] ** 2 * rho[i] + 4 * math.pi * r[i + 1] ** 2 * rho[i + 1]) * (r[i + 1] - r[i])
                for i in range(len(m) - 1))
        self.assertLessEqual(abs(k * w / dm - 1.0), PMASS_TOL, (name, k, k * w / dm - 1.0))
        miss = w / dm - 1.0                                   # k = 1: about −(k − 1)/k
        self.assertGreater(abs(miss), 10 * PMASS_TOL, (name, miss))
        self.assertLessEqual(abs(miss + (k - 1.0) / k), PMASS_TOL, (name, miss, k))

    def test_venus(self):
        self._check("venus")

    def test_mars(self):
        self._check("mars")


class Provenance(unittest.TestCase):
    """Note 1 A.5: kview's bytes enter solver_code_bytes (shown on a throwaway repo, never the gate tree)."""

    def test_kview_byte_moves_solver_code_bytes(self):
        git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
               "-c", "commit.gpgsign=false"]
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        with tempfile.TemporaryDirectory() as repo:
            sdir = Path(repo) / "solver"
            sdir.mkdir()
            for f in ("context.py", "kview.py"):
                shutil.copy(HERE / f, sdir / f)
            for cmd in (["init", "-q"], ["add", "solver"], ["commit", "-q", "-m", "fixture"]):
                subprocess.run(git + ["-C", repo] + cmd, check=True, capture_output=True, env=env)
            spec = importlib.util.spec_from_file_location("ctx_copy", sdir / "context.py")
            ctx = importlib.util.module_from_spec(spec)
            sys.modules["ctx_copy"] = ctx                 # dataclasses resolve their module by name while it executes
            try:
                spec.loader.exec_module(ctx)
                a = ctx.solver_code_bytes()
                with open(sdir / "kview.py", "a", encoding="utf-8") as fh:
                    fh.write("# one byte\n")
                self.assertNotEqual(ctx.solver_code_bytes(), a)
            finally:
                sys.modules.pop("ctx_copy", None)


class CrustCard(unittest.TestCase):
    """§1 (a1): the crust view reads ρ declared and dT/dP from the next layer inward, from its record's table view when that
    layer is served by a read (light-grid formal step 2, §1.3 (c)); no solid–solid transition."""

    def _crust(self, name):
        body, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml")
        views = sv._views(body, registry=sv.registry_for(body, context.Options(silicate_records=True)), silicate=True)
        return body, views

    def test_rho_declared_and_dtdp_the_inward_views(self):
        for name, inward in (("earth", "lithosphere"), ("mars", "mantle"), ("venus", "mantle")):
            body, views = self._crust(name)
            cv, iv = views["crust"], views[inward]
            self.assertIsInstance(cv, crust_view.CrustView)
            self.assertIsInstance(iv, rv.ReadView)
            iv = cv.overlying
            self.assertIsInstance(iv, kview.KView)
            self.assertEqual((iv.material_id, iv.density_factor), (views[inward].material_id, 1.0))
            rho = sv._param(next(l for l in body.layers if l.id == "crust"), "density")
            for p in (1.0e7, 1.0e8, 3.0e8):
                for t in (300.0, 1000.0, 1600.0):
                    a, b = cv.state(p, t), iv.state(p, t)
                    if isinstance(b, st.Stop):
                        self.assertIsInstance(a, st.Stop)
                        continue
                    self.assertEqual(a[0], float(rho))
                    self.assertEqual(a[1], b[1])

    def test_no_solid_solid_transition(self):
        for name in ("mars", "venus"):
            _body, views = self._crust(name)
            self.assertTrue(any(c[1] == "solid_solid" for c in views["crust"].overlying.transitions()), name)
            self.assertEqual(views["crust"].transitions(), ())

    def test_formula_check_identity(self):
        """The crust record's one formula check (ρ = the layer's declared density, tolerance 0), run here because P4
        lists the record as a context record (as test_silicate_routes runs the basal record's; N17)."""
        _body, views = self._crust("venus")
        rec = result.plain(_registry().records["silicate_crust_const"])
        fc = rec["formula_checks"][0]
        cv = crust_view.CrustView(rec, fc["state"]["layer_density"], views["mantle"], 1600.0)
        got = cv.state(fc["state"]["p"], fc["state"]["t"])[0]
        self.assertLessEqual(abs(got - fc["expected"]), fc["tolerance"])

    def test_crust_record_reading_the_layer_above_refuses(self):
        """N16: a crust record declaring from_layer overlying_assemblage refuses by name."""
        body, views = self._crust("venus")
        layer = next(l for l in body.layers if l.id == "crust")
        reg = _registry()
        rec = from_v1.thaw(reg.get("silicate_crust_const"))
        rec["phases"][0]["thermal"]["from_layer"] = "overlying_assemblage"
        fake = types.SimpleNamespace(get=lambda rid: rec if rid == "silicate_crust_const" else reg.get(rid))
        got = sv._crust_record_view(body, layer, views, fake, 0.0)
        self.assertEqual(got[1][0], "crust_record_from_layer")

    def test_record_card_equals_route_only_card(self):
        """G8 (zero-solve): the D2-b record card's view is bit-equal to a route-only card (D2-a: the same CrustView over
        the same inward view, built from a minimal record with no registry entry) over a (P, T) grid: ρ, dT/dP and the
        notes; only the record mapping differs."""
        for name in ("earth", "mars", "venus"):
            body, views = self._crust(name)
            card = views["crust"]
            bare = {"id": card.material_id, "kind": "single",
                    "phases": [{"id": "crust", "eos": {"form": "layer_density", "layer_param": "density"},
                                "thermal": {"from_layer": "underlying_layer"}}]}
            route_only = crust_view.CrustView(bare, card.density_declared, card.overlying, card.t_pot, card.p_stop)
            for p in (1.0e6, 1.0e8, 4.0e8):
                for t in (300.0, 600.0, 1600.0):
                    with self.subTest(body=name, p=p, t=t):
                        self.assertEqual(repr(card.state(p, t)), repr(route_only.state(p, t)))
            self.assertEqual(card.transitions(), route_only.transitions())

    def test_crust_base_refuses_without_an_inward_assemblage_view(self):
        body, views = self._crust("venus")
        rec_layer = next(l for l in body.layers if l.id == "crust")
        got = sv._crust_record_view(body, rec_layer, {**views, "mantle": object()}, _registry(), 0.0)
        self.assertEqual(got[1][0], "crust_base")


class Guards(unittest.TestCase):
    """68's N1 (density_factor_material) and N2 (member_axis), each by name."""

    def test_n1_numeric_k_on_an_iron_layer_refuses(self):
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        core = next(l for l in body.layers if l.id == "core")
        core2 = dataclasses.replace(core, params={**dict(core.params), "density_factor": bd.Declared(value=1.0)})
        b2 = dataclasses.replace(body, layers=tuple(core2 if l.id == "core" else l for l in body.layers))
        v, why = sv._view_for(b2, core2, None, 0.0)
        self.assertIsNone(v)
        self.assertEqual(why[0], "density_factor_material")

    def test_n2_axis_nowhere_refuses_member_axis(self):
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        mantle = next(l for l in body.layers if l.id == "mantle")
        m2 = dataclasses.replace(mantle, params={k: v for k, v in mantle.params.items() if k != "density_factor"},
                                 composition=None)
        b2 = dataclasses.replace(body, layers=tuple(m2 if l.id == "mantle" else l for l in body.layers))
        fake = types.SimpleNamespace(boundaries=[types.SimpleNamespace(name="core/mantle", m=1.0e24)],
                                     quantities=[types.SimpleNamespace(key="radius", point=6.05e6)])
        got = member.forward_member(b2, fake, 1.0)
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.evidence["rule"], "member_axis")


class X0Route(unittest.TestCase):
    """D1-a as amended by note 1 B: from_v1 picks the block by route; the solve-entry guard (crust_x0_route,
    crust_x0_stale) refuses with zero solves; crust_x0's record route prints and checks its block."""

    BODIES = sorted(p.name for p in (HERE.parent / "engine" / "bodies").glob("*.yaml"))

    def _doc(self, name):
        import yaml
        return yaml.safe_load((HERE.parent / "engine" / "bodies" / f"{name}.yaml").read_text(encoding="utf-8"))

    def _load_doc(self, doc, silicate_records):
        import yaml
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "scratch.yaml"
            f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            got = from_v1.load_v1(str(f), silicate_records=silicate_records)
        return got[0]

    def _no_solve(self):
        def boom(*a, **k):
            raise AssertionError("an integration or closure call ran")
        return unittest.mock.patch.multiple(sv, inward=boom), unittest.mock.patch("solver.closure.solve_scalar", boom)

    def test_keyword_is_a_noop_off_the_crusted_inversion_bodies(self):
        """r2 pin 2: every shipped body without crust_inversion_x0 loads byte-identical with the keyword on."""
        for name in self.BODIES:
            doc = self._doc(name[:-5])
            if "crust_inversion_x0" in (doc.get("inputs") or {}):
                continue
            with self.subTest(body=name):
                a, _ = from_v1.load_v1(f"engine/bodies/{name}")
                b, _ = from_v1.load_v1(f"engine/bodies/{name}", silicate_records=True)
                self.assertEqual(repr(a), repr(b))
                if isinstance(a, bd.Body):
                    self.assertEqual(sv._canonical(a), sv._canonical(b))

    def _without_records_block(self, name):
        """The shipped body document with its record-route x₀ block removed (mars.yaml and venus.yaml carry one since
        03501f5d), so a block-absent case is tested on a scratch copy, not on the shipped file."""
        doc = self._doc(name)
        doc["inputs"].pop("crust_inversion_x0_records", None)
        doc.get("units", {}).pop("crust_inversion_x0_records", None)
        return doc

    def test_record_load_without_its_block_loads_and_strict_refuses_crust_x0_route(self):
        """Note 4 (R-mid) re-pins the block-absent case (72883d3e): the load succeeds, the marker has no x0_views and
        the core holds the legacy x₀ as a named placeholder; a strict solve refuses crust_x0_route with zero solves."""
        for name in ("mars", "venus"):
            got = self._load_doc(self._without_records_block(name), True)
            self.assertIsInstance(got, bd.Body, name)
            extra = dict(got.layers[[l.id for l in got.layers].index("mantle")].params["density_factor"].extra)
            self.assertNotIn("x0_views", extra)
            self.assertEqual(extra["x0_route"], "records")
            note = next(n for n in got.notes if n.kind == "v1_crust_x0")
            self.assertIs(note.fields.get("placeholder"), True)
            self.assertEqual(note.fields["x0"], self._doc(name)["inputs"]["crust_inversion_x0"]["value"])
            p1, p2 = self._no_solve()
            with p1, p2:
                out, _w = sv.solve(got, context.Options(silicate_records=True, x0_strict=True))
            self.assertIsInstance(out, result.Refusal, name)
            self.assertEqual(out.evidence["rule"], "crust_x0_route")
            self.assertIsInstance(from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=True)[0], bd.Body)

    def test_legacy_loaded_body_on_the_record_route_refuses_with_zero_solves(self):
        """r2 pin 1, direction 1: no marker counts as legacy; on silicate_records it refuses crust_x0_route."""
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        p1, p2 = self._no_solve()
        with p1, p2:
            out, _w = sv.solve(body, context.Options(silicate_records=True))
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], "crust_x0_route")

    def _records_doc(self, name, views):
        doc = self._doc(name)
        doc["inputs"]["crust_inversion_x0_records"] = {"value": doc["inputs"]["crust_inversion_x0"]["value"],
                                                       "grade": "derived", "source": "test", "views": views}
        return doc

    def test_records_marked_body_on_the_legacy_route_refuses(self):
        """r2 pin 1, direction 2."""
        body = self._load_doc(self._records_doc("venus", {"mantle": "x@0"}), True)
        self.assertIsInstance(body, bd.Body)
        p1, p2 = self._no_solve()
        with p1, p2:
            out, _w = sv.solve(body, context.Options())
        self.assertEqual(out.evidence["rule"], "crust_x0_route")

    def test_stale_stamp_refuses_with_zero_solves(self):
        """N7 / r2 pin 6: one stamp digit changed → crust_x0_stale, and no integration or closure call ran."""
        from solver import crust_x0
        views = crust_x0.views_of(self._doc("venus"))
        self.assertIn("mantle", views)
        good = self._load_doc(self._records_doc("venus", views), True)
        mantle = good.layers[[l.id for l in good.layers].index("mantle")]
        self.assertEqual(dict(mantle.params["density_factor"].extra["x0_views"]), views)
        bad_views = dict(views)
        s0 = bad_views["mantle"]
        i = s0.index("@") + 1
        bad_views["mantle"] = s0[:i] + ("0" if s0[i] != "0" else "1") + s0[i + 1:]
        bad = self._load_doc(self._records_doc("venus", bad_views), True)
        p1, p2 = self._no_solve()
        with p1, p2:                                   # strict: note 4 inverts N7 (ordinary recomputes, RMid below)
            out, _w = sv.solve(bad, context.Options(silicate_records=True, x0_strict=True))
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], "crust_x0_stale")
        reg = sv.registry_for(good, context.Options(silicate_records=True))
        self.assertIsNone(sv._x0_route_guard(good, context.Options(silicate_records=True),
                                             sv._views(good, registry=reg, silicate=True)))

    def test_stamp_parts_are_pinned(self):
        """68 H1 on code note 1: the stamp names every record-family view solve (i) reads, with the hand-over part:
        Venus {core: fe_prem@sha256(record), mantle: default_bse@table sha + hand-over}; Mars {basal, core, mantle +
        hand-over} — Mars's core is the record fe_alloy_2a since Mars to the record (item 2: the stamp gains core)."""
        import hashlib
        import json
        from solver import crust_x0
        reg = mr.load()
        for name, keys in (("venus", {"core", "mantle"}), ("mars", {"basal", "core", "mantle"})):
            views = crust_x0.views_of(self._doc(name))
            self.assertEqual(set(views), keys, name)
            above = hashlib.sha256(json.dumps(result.plain(reg.get("silicate_ppv_sakai2016")), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
            asm = reg.get("silicate_slb_default_bse" if name == "venus" else "silicate_slb_mars_khan2022")["assemblage"]
            self.assertRegex(views["mantle"], rf"^silicate_slb_\w+@{asm['sha256']}\+values@[0-9a-f]{{64}}"
                                              rf"\+silicate_ppv_sakai2016@{above}\+read@{asm['read']['stamp']}$", name)
            other = "core" if name == "venus" else "basal"
            rid = "fe_prem" if name == "venus" else "silicate_basal_const"
            canon = json.dumps(result.plain(reg.get(rid)), sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(views[other], f"{rid}@{hashlib.sha256(canon).hexdigest()}", name)
            if name == "mars":                          # Mars to the record (item 2): the core part, the record's own digest
                canon = json.dumps(result.plain(reg.get("fe_alloy_2a")), sort_keys=True, separators=(",", ":")).encode()
                self.assertEqual(views["core"], f"fe_alloy_2a@{hashlib.sha256(canon).hexdigest()}", name)

    def test_each_stamp_part_is_guarded(self):
        """68 H1: one digit changed in the hand-over, value-key or read part, and in the core (Venus) / basal and core (Mars)
        part, each refuses crust_x0_stale with zero solves. Mars's core part since Mars to the record (item 2)."""
        from solver import crust_x0
        inside = {"handover": "+silicate_ppv_sakai2016@", "values": "+values@", "read": "+read@"}
        for name, part in (("venus", "core"), ("mars", "basal"), ("mars", "core"),
                           *((n, x) for n in ("venus", "mars") for x in inside)):
            views = crust_x0.views_of(self._doc(name))
            bad = dict(views)
            if part in inside:
                s0 = bad["mantle"]
                i = s0.index(inside[part]) + len(inside[part])
            else:
                s0 = bad[part]
                i = s0.index("@") + 1
            changed = s0[:i] + ("0" if s0[i] != "0" else "1") + s0[i + 1:]
            bad["mantle" if part in inside else part] = changed
            body = self._load_doc(self._records_doc(name, bad), True)
            p1, p2 = self._no_solve()
            with p1, p2, self.subTest(body=name, part=part):
                out, _w = sv.solve(body, context.Options(silicate_records=True, x0_strict=True))
                self.assertIsInstance(out, result.Refusal)
                self.assertEqual(out.evidence["rule"], "crust_x0_stale")

    def test_a_change_of_read_is_stale(self):
        """Board 2-49: an x₀ block solved on the record's table refuses crust_x0_stale once the mantle is served by a
        named read of the same table, the other way round too, and between two reads; the same read passes. The real
        guard on the real views; only the read behind the view is a stand-in, and nothing is solved."""
        opt = context.Options(silicate_records=True)

        def serve(views, stamp):
            m = views["mantle"]
            return {**views, "mantle": rv.ReadView(object(), 0.0, m.material_id, stamp, handover=m.handover,
                                                   p_dataset=m.p_dataset, record=m.record)}

        for name in ("venus", "mars"):
            base = self._load_doc(self._doc(name), True)
            shipped = sv._views(base, registry=sv.registry_for(base, opt), silicate=True)
            with _table_route():
                table = sv._views(base, registry=sv.registry_for(base, opt), silicate=True)
            self.assertNotIsInstance(table["mantle"], rv.ReadView)
            served = {"table": table, "shipped": shipped, "read a": serve(table, "a" * 64), "read b": serve(table, "b" * 64)}
            stamps = {k: sv.views_stamp(v) for k, v in served.items()}
            self.assertEqual(stamps["shipped"], self._doc(name)["inputs"]["crust_inversion_x0_records"]["views"])
            for solved in served:
                body = self._load_doc(self._records_doc(name, stamps[solved]), True)
                for now in served:
                    with self.subTest(body=name, solved_on=solved, now=now):
                        case, stop = sv._x0_guard(body, opt, served[now])
                        if solved == now:
                            self.assertEqual((case, stop), (None, None))
                        else:
                            self.assertEqual((case, stop and stop.evidence["rule"]), ("stale", "crust_x0_stale"))

    def test_marker_must_be_exact(self):
        """r2 R1 on code note 1: a marker whose route is not «records», or whose views are empty or not str → str,
        refuses crust_x0_marker at validation."""
        doc = self._records_doc("venus", {"mantle": "x@0"})
        raw = from_v1.from_v1(doc, "venus.yaml", True)
        self.assertNotIsInstance(raw, result.Refusal)
        from solver import validate as vd
        for bad in ({"x0_route": "legacy"}, {"x0_views": {}}, {"x0_views": {"mantle": 1}}, {"extra": 1},
                    {"x0_axis": {"kind": "boundary_mass", "layer": "core", "name": "S"}},   # note 4: axis exact
                    {"x0_axis": {"kind": "R", "layer": "core"}}, {"x0_axis": {"kind": "boundary_mass", "layer": 1}},
                    {"x0_axis_range": [0.001, 0.5]}, {"x0_axis_range": None}):
            r = dict(raw[0])
            layers = [dict(l) for l in r["layers"]]
            m = next(l for l in layers if l["id"] == "mantle")
            m["params"] = {**m["params"], "density_factor": {**m["params"]["density_factor"], **bad}}
            r["layers"] = layers
            got = vd.validate(r, "venus.yaml", vd.production_materials(vd.PRODUCTION, None))
            with self.subTest(bad=bad):
                self.assertIsInstance(got, result.Refusal)
                self.assertEqual(got.evidence["rule"], "crust_x0_marker")

    def test_drivers_load_for_the_record_route(self):
        """r2 H1 on code note 1: run_oracle and method_term load the body for the run's route, so a crusted inversion
        body with its record block passes the guard on silicate_records (reaching the integration, stubbed here)."""
        import yaml
        from solver import crust_x0, method_term as mt, run_oracle as ro
        doc = self._records_doc("venus", crust_x0.views_of(self._doc("venus")))

        class Reached(Exception):
            pass

        def reached(*a, **k):
            raise Reached()
        reg = mr.load()      # the full registry, as the drivers load it (a subset without fe_prem builds a legacy core,
        with tempfile.TemporaryDirectory() as td:            # and then the stamp differs: crust_x0_stale, correctly)
            f = Path(td) / "venus.yaml"
            f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            body = ro.load_body(str(f), reg, True)
            d = body.layers[[l.id for l in body.layers].index("mantle")].params["density_factor"]
            self.assertEqual(d.extra.get("x0_route"), "records")      # .get: a red names the cause (r2 on ed. 2)
            with unittest.mock.patch.object(sv, "inward", reached):
                with self.assertRaises(Reached):
                    ro._one(str(f), "declared", context.Options(silicate_records=True), False, None, reg)
                with self.assertRaises(Reached):
                    mt.one_state(str(f), "declared", "O1", registry=reg, silicate_records=True)

    def test_marker_is_structured_and_exact(self):
        """r2 pin 3: the marker is Declared.extra; a hand-edited marker shape is not read as a marker."""
        body = self._load_doc(self._records_doc("venus", {"mantle": "x@0"}), True)
        d = body.layers[[l.id for l in body.layers].index("mantle")].params["density_factor"]
        self.assertEqual(d.value, "fit")
        self.assertEqual(dict(d.extra), {"x0_route": "records", "x0_views": {"mantle": "x@0"},
                                         "x0_axis": {"kind": "boundary_mass", "layer": "core"},
                                         "x0_axis_range": (0.001, 0.999)})
        # note 4: no records block loads without x0_views (the guard refuses it strict, recomputes it ordinary)
        raw = from_v1.from_v1(self._without_records_block("venus"), "venus.yaml", True)
        self.assertNotIsInstance(raw, result.Refusal)
        m = next(l for l in raw[0]["layers"] if l["id"] == "mantle")["params"]["density_factor"]
        self.assertEqual(set(m), {"value", "x0_route", "x0_axis", "x0_axis_range"})
        raw = from_v1.from_v1(self._records_doc("venus", {"mantle": 5}), "venus.yaml", True)
        self.assertIsInstance(raw, result.Refusal)            # a stamp that is there but malformed still refuses
        self.assertEqual(raw.evidence["rule"], "crust_x0_route")

    def test_crust_x0_first_print_load_does_not_trip_the_guard(self):
        """r2 pin 7: the crust-free load drops both blocks, so solve (i) has no crust-k closure."""
        from solver import crust_x0
        body = crust_x0.load_without_crust(self._records_doc("venus", {"mantle": "x@0"}))
        self.assertIsInstance(body, bd.Body)
        self.assertNotEqual(body.closure.name, sv.DENSITY_FACTOR)
        self.assertIsNone(sv._x0_route_guard(body, context.Options(silicate_records=True), {}))

    def test_crust_x0_check_reports_differ_on_a_stale_stamp(self):
        """r2 pin 7: --check --route records on a stale stamp is DIFFER rc 1, not a crash on crust_x0_stale."""
        import io
        import contextlib
        import yaml
        from solver import crust_x0
        doc = self._records_doc("venus", {"mantle": "stale@0"})
        doc["inputs"]["crust_inversion_x0_records"]["source"] = f"test · platform {crust_x0.this_platform()}"
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "venus.yaml"
            f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            x0 = doc["inputs"]["crust_inversion_x0_records"]["value"]
            buf = io.StringIO()
            def no_solve(d, w, r):
                raise AssertionError("solve (i) ran before the stamp was compared")
            with unittest.mock.patch.object(crust_x0, "solve_i", no_solve), \
                    unittest.mock.patch.object(crust_x0, "views_of", lambda d, w: {"mantle": "fresh@1"}), \
                    contextlib.redirect_stdout(buf):
                rc = crust_x0.main(["--check", "--route", "records", str(f)])
        self.assertEqual(rc, 1)
        self.assertIn("DIFFER: declared views", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
