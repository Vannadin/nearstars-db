# S10 시험 — 화성 물질 빌더 비트 일치, 조성 닫힘, 화성 · Dante 답, 민감도 항목 (등록 노트 5 의 3a–3g)
"""S10 acceptance of rewrite/phase1-a1-impl.frozen.md note 5 item 3, each with its control.

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_s10
"""
import dataclasses
import math
import random
import types
import unittest
from unittest import mock

import yaml

from solver import body as b, context, from_v1, legacy_materials as lm, legacy_view as lv, result, solve as sv
from solver import crust_x0, stepper as st

I, eos = lm.interior, lm.eos
MARS_OXIDES = {"SiO2": 46.66, "Al2O3": 3.49, "MgO": 32.81, "CaO": 2.66, "FeO": 13.68, "Na2O": 0.69}
ANCHOR_S = 0.1478125     # the engine's frozen box_ceiling fit, refreshed by the core two-anchor item (was 0.1890625; owner-direction c573d894)


def _pts(n=200):
    rng = random.Random(20261009)
    return [(10 ** rng.uniform(9.5, 11.5), rng.uniform(1500, 3500)) for _ in range(n)]


def _dens(m, p, t):
    """density and (dT/dP)_ad through the adapter's view (the spec's «density and dT/dP», r2 S10)."""
    got = lm.LegacyView(getattr(m, "name", "?"), m, 1600.0).state(p, t)
    if isinstance(got, st.Stop):
        return ("refused", got.record.kind, got.record.message_old)
    return got[:2]


def _crustless(name):
    """crust step 5: engine/bodies/<name>.yaml without its crust keys — the fixture for tests whose subject is not the
    shipped crust (their subject and tolerances are unchanged)."""
    return crust_x0.load_file_without_crust(f"engine/bodies/{name}.yaml")

class Builders(unittest.TestCase):
    """3b/3c: the builders give the same material as the old context managers, bit for bit, without the swap."""

    # test_fe_core_light and test_control_other_s_differs retired with build_fe_core_light (Mars to the record, item 4,
    # D3): the builder they held to the engine's _sulphur_core is gone; test_alloy_mix reads _sulphur_core directly
    # as its legacy reference, and the record's parity with it is A2 (test_alloy_mix) and M1.

    def test_silicate_decl(self):
        new, why = lm.build_silicate_decl(MARS_OXIDES)
        self.assertIsNone(why)
        before = I.MATERIALS["silicate"]
        with I._mantle(MARS_OXIDES):
            ref = [_dens(I.MATERIALS["silicate"], p, t) for p, t in _pts()]
        self.assertEqual([_dens(new, p, t) for p, t in _pts()], ref)
        self.assertIs(I.MATERIALS["silicate"], before)                  # no swap left behind


class Uniform:
    def __init__(self, rho):
        self.rho, self.mat, self.p_floor = rho, None, 0.0

    def state(self, p, t, guess):
        return (self.rho, 0.0, ())

    def served_state(self, p, t):           # 2-38 note 1: a duck view answers the lid rule (one solid phase)
        return "solid"


class XCore(Uniform):
    """A core whose density is a known function of the closure value: ρ(x) = 9000 (1 + x)."""
    def at(self, x):
        return Uniform(9000.0 * (1.0 + x))


class CompositionClosure(unittest.TestCase):
    """3a: the closure value reaches the pass through the closure layer's view, and closes at the known x."""
    M, F_CORE, X_TRUE = 5.0e24, 0.3, 0.3

    def _body(self, layer="core", name="S"):
        rho_c, rho_m = 9000.0 * (1 + self.X_TRUE), 3000.0
        R = (3 / (4 * math.pi) * (self.F_CORE * self.M / rho_c + (1 - self.F_CORE) * self.M / rho_m)) ** (1 / 3)
        layers = (b.Layer("core", "core", "x", b.Extent("mass_fraction", self.F_CORE)), b.Layer("mantle", "mantle", "y"))
        return b.Body("fixture", "planet", b.SurfaceState(self.M, t_pot=None), layers,
                      b.Closure("composition", 0.0, 1.0, layer, name), radius=b.Declared(R, "m"))

    def test_closes_at_known_x(self):
        out, x = sv.solve(self._body(), views={"core": XCore(0.0), "mantle": Uniform(3000.0)})
        self.assertIsInstance(out, result.Answer, getattr(out, "text", out))
        self.assertLess(abs(x - self.X_TRUE), 1e-9)

    def test_control_axis_the_material_lacks_is_refused(self):
        layers = (b.Layer("core", "core", "fe_prem", b.Extent("mass_fraction", 0.3)), b.Layer("mantle", "mantle", "silicate"))
        body = b.Body("fixture", "planet", b.SurfaceState(5.0e24, t_pot=1600.0, t_s=300.0), layers,
                      b.Closure("composition", 0.0, 1.0, "mantle", "Q"), radius=b.Declared(6.0e6, "m"))
        out, _ = sv.solve(body)
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual((out.id, out.evidence["rule"]), ("input.cross_field", "closure_axis"))


class Mars(unittest.TestCase):
    """3e: Mars answers; S against the anchor; the radius events hold; S8's read check runs on Mars (note 5 item 1)."""

    @classmethod
    def setUpClass(cls):
        body = _crustless("mars")                                  # crust step 5: the body file declares the crust; this fixture is its crust-free form (S is the closure under test)
        cls.ans, cls.s = sv.solve(body)

    def test_answers_with_s_near_the_anchor(self):
        self.assertIsInstance(self.ans, result.Answer, getattr(self.ans, "text", self.ans))
        self.assertLess(abs(self.s - ANCHOR_S), 0.001875)          # within 0.1875 wt% (c8, r2)
        q = {x.key: x.point for x in self.ans.quantities}
        self.assertEqual(q["core_radius"], 1695000.0)
        self.assertEqual(q["core_plus_layer_radius_solved_km"], 1845.0)
        self.assertEqual(q["basal_layer_thickness_solved_km"], 150.0)

    def test_read_check_on_mars(self):
        chain = lv.run_chain("engine/bodies/mars.yaml", self.ans)
        self.assertEqual(lv.check_reads(chain), [])
        cmf = next(x.point for x in self.ans.quantities if x.key == "core_mass_fraction")
        self.assertEqual(chain.body.get("core_mass_fraction"), cmf)


class Dante(unittest.TestCase):
    """3d: Dante answers on the porosity closure, with no temperature path."""

    def test_answers_without_temperatures(self):
        body, _ = from_v1.load_v1("engine/bodies/dante_fixture.yaml")
        out, phi0 = sv.solve(body)
        self.assertIsInstance(out, result.Answer, getattr(out, "text", out))
        self.assertTrue(0.0 < phi0 < 0.6)
        keys = {q.key for q in out.quantities}
        self.assertFalse({"core_temperature", "cmb_temperature"} & keys)
        self.assertIn("no_temperature_path", [n.kind for n in out.notes])


class Sensitivity(unittest.TestCase):
    """3f: the warm T_pot + δ field equals the forward difference of two independent cold solves, within the
    recorded-noise tolerance 3 · 2 · LID_T_TOL · |q| / |Δq|."""

    @classmethod
    def setUpClass(cls):
        e, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        off = context.Options(sensitivity_dt=0.0)
        cls.field = {q.key: q for q in sv.solve(e)[0].quantities}
        cls.a = {q.key: q.point for q in sv.solve(e, off)[0].quantities}
        e2 = dataclasses.replace(e, surface=dataclasses.replace(e.surface, t_pot=e.surface.t_pot + 10.0))
        cls.c = {q.key: q.point for q in sv.solve(e2, off)[0].quantities}

    def _tol(self, key, dt):
        dq = self.c[key] - self.a[key]
        return 3 * 2 * context.Options().lid_t_tol * abs(self.a[key]) / abs(dq), dq / dt

    def test_field_matches_independent_difference(self):
        for key in ("core_temperature", "cmb_temperature", "radius"):
            tol, fd = self._tol(key, 10.0)
            got = self.field[key].sensitivity
            self.assertIsNotNone(got, key)
            self.assertLess(abs(got - fd) / abs(fd), tol, key)

    def test_control_wrong_divisor_fails(self):
        tol, fd = self._tol("cmb_temperature", 5.0)
        self.assertGreater(abs(self.field["cmb_temperature"].sensitivity - fd) / abs(fd), tol)


class BasalBase(unittest.TestCase):
    """r2 S10 B1: the basal layer's thermal side is the declared mantle, as in the old `_mantle` swap."""

    PTS = [(p * 1e9, t) for p in (17.0, 18.5, 19.5, 20.5) for t in (1800.0, 2000.0, 2200.0)]

    def test_basal_state_matches_the_old_swapped_context(self):
        body, _ = from_v1.load_v1("engine/bodies/mars.yaml")
        basal = next(l for l in body.layers if l.id == "basal")
        view, why = sv._view_for(body, basal, None, 0.0)
        self.assertIsNone(why)
        # crust step 3 Part A: the base is still the old swap's declared mantle; the gradient is now that base's own at its
        # own ρ (sv.BasalBaseGradient). So the reference is the old swapped context with the new formula, and the old
        # engine's forwarding (I.BasalConstDensity, the route that keeps the defect) is pinned as differing in dT/dP only
        with I._mantle(MARS_OXIDES):
            new = lm.LegacyView("silicate_basal_const", sv.BasalBaseGradient(4050.0, base=I.MATERIALS["silicate"]), 1600.0, 0.0)
            ref = [new.state(p, t)[:2] for p, t in self.PTS]
            old = lm.LegacyView("silicate_basal_const", I.BasalConstDensity(4050.0), 1600.0, 0.0)
            fwd = [old.state(p, t)[:2] for p, t in self.PTS]
        got = [view.state(p, t)[:2] for p, t in self.PTS]
        self.assertEqual(got, ref)
        self.assertEqual([g[0] for g in got], [f[0] for f in fwd])                       # ρ: the routes agree
        self.assertTrue(all(g[1] != f[1] for g, f in zip(got, fwd)))                     # dT/dP: the old route's defect

    def test_control_plain_silicate_base_differs(self):
        plain = lm.LegacyView("silicate_basal_const", I.BasalConstDensity(4050.0), 1600.0, 0.0)
        with I._mantle(MARS_OXIDES):
            old = lm.LegacyView("silicate_basal_const", I.BasalConstDensity(4050.0), 1600.0, 0.0)
            ref = [old.state(p, t)[:2] for p, t in self.PTS]
        self.assertNotEqual([plain.state(p, t)[:2] for p, t in self.PTS], ref)


class OnsetMat:
    """r2's fixture: onset curve T_on(P) = 1605 K + P / 1 GPa — not reached at T_pot 1600 K, crossed at 1610 K."""
    name = "fx_onset"
    phases = ()
    onset_curve_names = ("fx",)

    def onset_curves(self, p, t):
        return [("fx", 1605.0 + p / 1e9)]


class OnsetMantle:
    def __init__(self):
        self.mat, self.p_floor, self.p_stop = OnsetMat(), 0.0, 0.0

    def state(self, p, t, g):
        return (3000.0 * (0.9 if t > 1605.0 + p / 1e9 else 1.0), 0.0, ())

    def served_state(self, p, t):           # 2-38 note 1: a duck view answers the lid rule (one solid phase)
        return "solid"


class SensitivityAcrossEvents(unittest.TestCase):
    """r2 S10 B2: an onset crossing that appears between T_pot and T_pot + δ makes the sensitivity omitted, noted."""

    def _body(self, t_pot):
        layers = (b.Layer("core", "core", "x", b.Extent("mass_fraction", 0.3)), b.Layer("mantle", "mantle", "y"))
        return b.Body("fx", "planet", b.SurfaceState(5.0e24, t_pot=t_pot), layers, b.Closure("R", 3.0e6, 2.0e7))

    def test_event_set_change_omits(self):
        out, _ = sv.solve(self._body(1600.0), views={"core": Uniform(9000.0), "mantle": OnsetMantle()})
        self.assertIsInstance(out, result.Answer, getattr(out, "text", out))
        self.assertIn("sensitivity_across_boundary_change", [n.kind for n in out.notes])
        self.assertIsNone(next(q for q in out.quantities if q.key == "radius").sensitivity)

    def test_control_no_crossing_keeps_the_field(self):
        out, _ = sv.solve(self._body(1500.0), views={"core": Uniform(9000.0), "mantle": OnsetMantle()})
        self.assertNotIn("sensitivity_across_boundary_change", [n.kind for n in out.notes])
        self.assertIsNotNone(next(q for q in out.quantities if q.key == "radius").sensitivity)


class ReadCheckControls(unittest.TestCase):
    """r2 S10: negative controls for check_reads rules 1 (output outside the set) and 3 (registered output missed)."""

    @classmethod
    def setUpClass(cls):
        e, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        cls.chain = lv.run_chain("engine/bodies/earth.yaml", sv.solve(e, context.Options(sensitivity_dt=0.0))[0])

    def test_rule1_output_outside_the_set(self):
        self.chain.body.lookups.append(("core_state", "nmoi", "derived hit"))
        try:
            self.assertIn("output read outside the registered set", [v[2] for v in lv.check_reads(self.chain)])
        finally:
            self.chain.body.lookups.pop()

    def test_rule3_registered_output_missed(self):
        self.chain.body.lookups.append(("core_state", "core_radius", "derived miss"))
        try:
            self.assertIn("registered output missed", [v[2] for v in lv.check_reads(self.chain)])
        finally:
            self.chain.body.lookups.pop()


class RulingsA3A7(unittest.TestCase):
    """Comparator rulings 225888af: A3 core_radius_fraction (all bodies with a CMB) and A7 Dante's bulk_porosity."""

    def test_core_radius_fraction(self):
        e, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        q = {x.key: x.point for x in sv.solve(e, context.Options(sensitivity_dt=0.0))[0].quantities}
        self.assertEqual(q["core_radius_fraction"], q["core_radius"] / q["radius"])

    def test_dante_bulk_porosity_near_the_old(self):
        """The old engine (097a8aa3, interior_layers on dante_fixture, run on the Mac) gave 0.18724686102568214 at its
        own φ₀ 0.39045639; the rewrite's φ₀ is 0.39043. V_p is integrated in the state, at stepper order. Agreement
        within 1e-5 relative (a check of the definition, not the oracle comparison). Control: a body without
        porosity emits no bulk_porosity."""
        d, _ = from_v1.load_v1("engine/bodies/dante_fixture.yaml")
        q = {x.key: x.point for x in sv.solve(d, context.Options(sensitivity_dt=0.0))[0].quantities}
        # with V_p in the state (r2 on 973b89ef) the gap is the φ₀ difference's effect only: measured 1e-6 relative
        self.assertLess(abs(q["bulk_porosity"] - 0.18724686102568214) / 0.18724686102568214, 1e-5)
        e, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        self.assertNotIn("bulk_porosity", {x.key for x in sv.solve(e, context.Options(sensitivity_dt=0.0))[0].quantities})


class ShippedCrustRecordRoute(unittest.TestCase):
    """Crust step 5 note 3 pinned the shipped crusted bodies' refusal on the record route (crust_card_record_route for
    Earth, closure_axis for Mars and Venus). Re-pinned by the crust record-route step (registration 6508139b G2, note
    1): the three build on the record route (the crust record card over the next layer inward; the mantle a ReadView
    since its record names a read, numeric or axis k), and neither rule name occurs. A crusted inversion body loaded for the record route without its
    record-route x₀ block loads (note 4, R-mid) and a strict solve of it refuses crust_x0_route. Control: Pandora (no
    crust) builds."""

    def test_crusted_bodies_build(self):
        from solver import crust_view, read_view
        for stem in ("earth", "mars", "venus"):
            with self.subTest(body=stem):
                body, _ = from_v1.load_v1(f"engine/bodies/{stem}.yaml")
                self.assertTrue(any(l.role == "crust" for l in body.layers))
                reg = sv.registry_for(body, context.Options(silicate_records=True), None)
                self.assertNotIsInstance(reg, result.Refusal)
                got = sv._views(body, registry=reg, silicate=True)
                self.assertIsInstance(got, dict)
                self.assertIsInstance(got["crust"], crust_view.CrustView)
                self.assertIsInstance(got["mantle"], read_view.ReadView)
                self.assertNotIsInstance(sv._views(body, registry=sv.registry_for(body, context.Options(), None)),
                                         result.Refusal)                       # the default route reads the crust

    def test_inversion_body_without_its_record_block_refuses_crust_x0_route(self):
        """On a scratch copy without crust_inversion_x0_records (the shipped files carry the block since 03501f5d); the
        shipped files themselves load for the record route. Note 4 (R-mid): the copy loads, and a strict solve refuses
        crust_x0_route at the solve-entry guard, before any integration."""
        import tempfile, yaml
        from pathlib import Path
        for stem in ("mars", "venus"):
            doc = yaml.safe_load(Path(f"engine/bodies/{stem}.yaml").read_text(encoding="utf-8"))
            doc["inputs"].pop("crust_inversion_x0_records", None)
            doc.get("units", {}).pop("crust_inversion_x0_records", None)
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / f"{stem}.yaml"
                f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
                got, _ = from_v1.load_v1(str(f), silicate_records=True)
            self.assertNotIsInstance(got, result.Refusal, stem)
            from unittest import mock
            with mock.patch.object(sv, "inward", side_effect=AssertionError("integrated")):
                out, _w = sv.solve(got, context.Options(silicate_records=True, x0_strict=True))
            self.assertIsInstance(out, result.Refusal, stem)
            self.assertEqual(out.evidence["rule"], "crust_x0_route")
            self.assertNotIsInstance(from_v1.load_v1(f"engine/bodies/{stem}.yaml", silicate_records=True)[0],
                                     result.Refusal)

    def test_control_crust_free_body_builds(self):
        body, _ = from_v1.load_v1("engine/bodies/pandora.yaml")
        reg = sv.registry_for(body, context.Options(silicate_records=True), None)
        self.assertNotIsInstance(sv._views(body, registry=reg, silicate=True), result.Refusal)


class CrustMemberAndNumericK(unittest.TestCase):
    """Crust step 5 note 3: (i) a numeric params.density_factor is read (it was silently ignored off the closure axis),
    and refused on the record route; (ii) the forward member of a crusted inversion body keeps the crust's depth and
    writes k where it lives (a param), so its forward solve is the declared state. Control: a crust-free body's member
    takes the old branches (mass levels below, the rest layer last, S into the core composition)."""

    def _venus_k(self, k):
        body = _crustless("venus")
        mantle = next(l for l in body.layers if l.id == "mantle")
        m2 = dataclasses.replace(mantle, params={**dict(mantle.params), "density_factor": b.Declared(value=k)})
        return dataclasses.replace(body, layers=tuple(m2 if l.id == "mantle" else l for l in body.layers))

    def test_numeric_k_is_read(self):
        body = self._venus_k(1.001)
        views = sv._views(body, registry=sv.registry_for(body, context.Options(), None))
        self.assertNotIsInstance(views, result.Refusal)
        self.assertIsInstance(views["mantle"].mat, sv.DensityFactor)
        self.assertEqual(views["mantle"].mat.k, 1.001)
        plain = sv._views(_crustless("venus"), registry=None)
        self.assertNotIsInstance(plain["mantle"].mat, sv.DensityFactor)          # control: no k, no wrapper

    def test_numeric_k_on_the_record_route_is_the_views_field(self):
        """Re-pinned by the crust record-route step (registration 6508139b G2, note 1 A): a numeric k builds on the record
        route as the view's own density_factor (it refused closure_axis before)."""
        from solver import read_view
        body = self._venus_k(1.001)
        got = sv._views(body, registry=sv.registry_for(body, context.Options(silicate_records=True), None), silicate=True)
        self.assertIsInstance(got["mantle"], read_view.ReadView)
        self.assertEqual(got["mantle"].density_factor, 1.001)

    @staticmethod
    def _answer(body, masses, radius):
        ids = [l.id for l in body.layers]
        bounds = [types.SimpleNamespace(name=f"{lo}/{up}", m=masses[lo]) for lo, up in zip(ids, ids[1:]) if lo in masses]
        return types.SimpleNamespace(boundaries=bounds, quantities=[types.SimpleNamespace(key="radius", point=radius)])

    def test_member_keeps_the_crust_and_writes_k(self):
        from solver import member as mb
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        ans = self._answer(body, {"core": 0.3 * body.mass, "mantle": 0.995 * body.mass}, 6.05e6)
        fb = mb.forward_member(body, ans, 1.0005)
        lay = {l.id: l for l in fb.layers}
        self.assertEqual((lay["crust"].extent.kind, lay["crust"].extent.value), ("depth_from_surface", 15.0e3))
        self.assertIsNone(lay["mantle"].extent)                                  # the rest layer is the declared one
        self.assertEqual(lay["core"].extent.kind, "mass_fraction")
        self.assertEqual(_param_value(lay["mantle"], "density_factor"), 1.0005)
        self.assertIsNone(lay["mantle"].composition)
        self.assertEqual(fb.closure.kind, "R")

    def test_control_crust_free_member_branches(self):
        from solver import member as mb
        body = _crustless("mars")
        ans = self._answer(body, {"core": 0.2 * body.mass, "basal": 0.25 * body.mass}, 3.39e6)
        fb = mb.forward_member(body, ans, 0.15)
        self.assertEqual([(l.id, None if l.extent is None else l.extent.kind) for l in fb.layers],
                         [("core", "mass_fraction"), ("basal", "mass_fraction"), ("mantle", None)])
        self.assertEqual(dict(fb.layers[0].composition.value)["S"], 0.15)
        venus = _crustless("venus")                    # a boundary_mass core declares no extent either: the rest is the mantle
        fv = mb.forward_member(venus, self._answer(venus, {"core": 0.3 * venus.mass}, 6.05e6), 0.3)
        self.assertEqual([(l.id, None if l.extent is None else l.extent.kind) for l in fv.layers],
                         [("core", "mass_fraction"), ("mantle", None)])


def _param_value(layer, name):
    v = (layer.params or {}).get(name)
    return getattr(v, "value", v)


class CrustCard(unittest.TestCase):
    """Crust step 1 (rewrite/layers/crust-s1-prereg.frozen.md §1–§3): the crust card's view and its solve-time refusals."""

    PTS = [(p * 1e6, t) for p in (0.0, 100.0, 300.0, 450.0) for t in (300.0, 800.0, 1600.0)]
    DENS = {"value": 2900.0, "grade": "declared", "source": "test", "counter_evidence_searched": "none"}

    def _mars_with_crust(self, thermal=None):
        body = _crustless("mars")                                  # crust step 5: the body file declares the crust; this fixture is its crust-free form
        crust = b.Layer(id="crust", role="crust", material=sv.CRUST_CONST, extent=b.Extent("depth_from_surface", 45190.0),
                        thermal=thermal or "adiabatic", params={"density": b.Declared(value=2900.0)})
        return dataclasses.replace(body, layers=body.layers + (crust,))

    def test_card_base_is_the_next_inward_layer(self):
        body = self._mars_with_crust()
        view, why = sv._view_for(body, body.layers[-1], None, 0.0)
        self.assertIsNone(why)
        mantle = body.layers[-2]
        base, _ = lm.build_silicate_decl(sv._comp(mantle))
        ref = lm.LegacyView(sv.CRUST_CONST, sv.CrustConstDensity(2900.0, base=base), 1600.0, 0.0)
        got = [view.state(p, t)[:2] for p, t in self.PTS]
        self.assertEqual(got, [ref.state(p, t)[:2] for p, t in self.PTS])
        self.assertTrue(all(r == 2900.0 for r, _ in got))
        self.assertEqual(view.mat.name, sv.CRUST_CONST)

    PTS_G3 = [(p * 1e6, t) for p in (0.0, 50.0, 150.0, 300.0, 450.0, 600.0) for t in (250.0, 500.0, 1000.0, 1600.0, 1900.0)]

    def test_g3_card_equals_the_basal_stand_in(self):              # G3 below the step-1 refusal (post-clear note 1)
        # ρ only since the card's gradient became the base's (directing 12-03); the gradient is pinned on the base below
        body = self._mars_with_crust()
        card, why = sv._view_for(body, body.layers[-1], None, 0.0)
        self.assertIsNone(why)
        stand_in = dataclasses.replace(body.layers[-1], material=lm.BASAL_CONST)      # the trial's construction
        sb = dataclasses.replace(body, layers=body.layers[:-1] + (stand_in,))
        basal, why = sv._view_for(sb, stand_in, None, 0.0)
        self.assertIsNone(why)
        self.assertEqual([card.state(p, t)[0] for p, t in self.PTS_G3], [basal.state(p, t)[0] for p, t in self.PTS_G3])

    def test_card_gradient_is_the_base_gradient(self):             # 68 H1 / directing 12-03: card dT/dP == base dT/dP
        body = self._mars_with_crust()
        card, why = sv._view_for(body, body.layers[-1], None, 0.0)
        self.assertIsNone(why)
        mantle, why = sv._view_for(body, body.layers[-2], None, 0.0)      # the next layer inward, as the engine reads it
        self.assertIsNone(why)
        got, ref = [card.state(p, t) for p, t in self.PTS_G3], [mantle.state(p, t) for p, t in self.PTS_G3]
        self.assertEqual([g[1] for g in got], [r[1] for r in ref])
        self.assertTrue(all(g[0] == 2900.0 for g in got))
        self.assertTrue(any(g[1] > 0.0 for g in got))
        # control: the pre-fix forwarding gradient (the base's γ and K_T read at the card's ρ) differs. Since crust step 3
        # Part A the basal stand-in reads the base's gradient too, so the forwarding is built here explicitly
        mat = card.mat

        class Forwarding:                          # BasalConstDensity before Part A: ρ the card's, every other method the base's
            def density(s_, p, t=0.0, t_pot=0.0): return mat.density(p, t, t_pot)
            def __getattr__(s_, k):
                if k == "dtdp_adiabat":
                    raise AttributeError(k)
                return getattr(mat._base, k)
        fwd = [lm.interior._adiabatic_dtdp(Forwarding(), p, 2900.0, t, 1600.0) for p, t in self.PTS_G3]
        self.assertNotEqual([g[1] for g in got], fwd)

    def test_control_plain_silicate_base_differs(self):            # N1's class: the base is not MATERIALS["silicate"]
        view, _ = sv._view_for(self._mars_with_crust(), self._mars_with_crust().layers[-1], None, 0.0)
        plain = lm.LegacyView(sv.CRUST_CONST, sv.CrustConstDensity(2900.0, base=I.MATERIALS["silicate"]), 1600.0, 0.0)
        self.assertNotEqual([view.state(p, t)[:2] for p, t in self.PTS], [plain.state(p, t)[:2] for p, t in self.PTS])

    def test_record_route_single_layer_call_refuses(self):
        """Re-pinned by the crust record-route step (6508139b §1 (a1)): with the switch on the crust record card is built
        by _views after its inward neighbour, so a single-layer _view_for call refuses record_context (it was
        crust_card_record_route, the rule this step removes)."""
        body = self._mars_with_crust()
        view, why = sv._view_for(body, body.layers[-1], None, 0.0, registry=object(), silicate=True)
        self.assertIsNone(view)
        self.assertEqual(why[0], "record_context")

    def test_base_refusals(self):
        body = self._mars_with_crust()
        core = body.layers[0]                                      # fe_alloy_2a with a composition: no legacy material
        on_core = dataclasses.replace(body, layers=(core, body.layers[-1]))
        self.assertEqual(sv._view_for(on_core, on_core.layers[-1], None, 0.0)[1][0], "crust_base")
        ice = b.Layer(id="ice", role="ice", material="h2o", extent=b.Extent("depth_from_surface", 100e3))
        on_ice = dataclasses.replace(body, layers=body.layers[:-1] + (ice, body.layers[-1]))
        self.assertEqual(sv._view_for(on_ice, on_ice.layers[-1], None, 0.0)[1][0], "crust_base")
        comp = dataclasses.replace(body.layers[-1], system="silicate", composition=body.layers[-2].composition)
        with_comp = dataclasses.replace(body, layers=body.layers[:-1] + (comp,))
        self.assertEqual(sv._view_for(with_comp, comp, None, 0.0)[1][0], "composition_not_consumed")

    def test_conductive_crust_rules(self):
        lone = self._mars_with_crust(thermal="conductive")
        self.assertEqual(sv._not_yet(lone)[0], "crust_conductive_without_lid")
        lid = b.Layer(id="lithosphere", role="lid", material="silicate", thermal="conductive",
                      extent=b.Extent("depth_from_surface", 100e3))
        over_lid = dataclasses.replace(lone, layers=lone.layers[:-1] + (lid, lone.layers[-1]))
        self.assertEqual(sv._not_yet(over_lid)[0], "crust_on_inversion")      # step 2 admits the pair; Mars is an inversion (G2)
        self.assertEqual(sv._not_yet(self._mars_with_crust())[0], "crust_on_inversion")    # adiabatic on Mars: step 3

    def test_crust_on_inversion_is_keyed_on_the_role(self):    # directing 12-03: role crust, whatever the material
        body = self._mars_with_crust()
        for mat in (lm.BASAL_CONST, "silicate"):
            crust = dataclasses.replace(body.layers[-1], material=mat)
            other = dataclasses.replace(body, layers=body.layers[:-1] + (crust,))
            got = sv._not_yet(other)
            self.assertEqual(got[0], "crust_on_inversion", mat)
            self.assertIn(repr(mat), got[1])
        out = sv.solve(dataclasses.replace(body, layers=body.layers[:-1] + (
            dataclasses.replace(body.layers[-1], material=lm.BASAL_CONST),)), context.Options())
        out = out[0] if isinstance(out, tuple) else out
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], "crust_on_inversion")
        mantle_role = dataclasses.replace(body.layers[-1], role="mantle", material=lm.BASAL_CONST)
        self.assertIsNone(sv._not_yet(dataclasses.replace(body, layers=body.layers[:-1] + (mantle_role,))))

    def test_khan_pair_is_a_named_refusal(self):                # G4: refused as an inversion-body crust (until step 3)
        body = self._mars_with_crust()
        crust = dataclasses.replace(body.layers[-1], params={"density": b.Declared(value=2292.0)})
        body = dataclasses.replace(body, layers=body.layers[:-1] + (crust,))
        out = sv.solve(body, context.Options())
        out = out[0] if isinstance(out, tuple) else out
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.id, "input.cross_field")
        self.assertEqual(out.evidence["rule"], "crust_on_inversion")


class CrustLidBlock(unittest.TestCase):
    """Crust step 2 (rewrite/layers/crust-s2-prereg.frozen.md §1–§3): the crust over the lid as one conductive block in two
    pieces — the shared predicate, the placement refusals (G2), the split's identity (G3) and the block's adiabat (G5)."""

    D_C, D_LID, R, M, T_S, T_POT = 24.4e3, 135e3, 6390094.818, 5.972e24, 293.0, 1600.0

    def _earth(self, *top, lid_role="lid", lid_thermal="conductive"):
        body = _crustless("earth")                                 # crust step 5: the body file declares the crust; this fixture is its crust-free form
        lid_ = dataclasses.replace(body.layers[-1], role=lid_role, thermal=lid_thermal)
        return dataclasses.replace(body, layers=body.layers[:-1] + (lid_,) + tuple(top))

    def _crust(self, card=True, thermal="conductive", role="crust", depth=None):
        if card:
            return b.Layer(id="crust", role=role, material=sv.CRUST_CONST, thermal=thermal,
                           extent=b.Extent("depth_from_surface", depth or self.D_C),
                           params={"density": b.Declared(value=2715.30)})
        return b.Layer(id="crust", role=role, material="silicate", thermal=thermal,
                       extent=b.Extent("depth_from_surface", depth or self.D_C))

    # ── G2: the predicate and the placement refusals ──────────────────────────────────────────────────────────────
    def test_accepted_pairs(self):
        for card in (True, False):
            body = self._earth(self._crust(card=card))
            self.assertTrue(sv._crust_lid_pair(body))
            self.assertIsNone(sv._not_yet(body), card)

    def test_refusals(self):
        def rule(body):
            got = sv._not_yet(body)
            return None if got is None else (got[0], got[1].split("'")[1] if "'" in got[1] else got[1])
        # a conductive layer of another role (mantle) over a conductive lid
        self.assertEqual(rule(self._earth(self._crust(card=False, role="mantle"))), ("conductive_not_top", "lithosphere"))
        # an adiabatic crust over a conductive lid, as the card and as a plain role-crust layer (68 H3)
        for card in (True, False):
            self.assertEqual(rule(self._earth(self._crust(card=card, thermal="adiabatic"))),
                             ("conductive_not_top", "lithosphere"), card)
        # a conductive plain role-crust layer over a conductive role-mantle layer (68 H3)
        self.assertEqual(rule(self._earth(self._crust(card=False), lid_role="mantle")), ("conductive_not_top", "lithosphere"))
        # three conductive layers: crust over lid over a conductive third
        body = self._earth(self._crust())
        third = dataclasses.replace(body.layers[-3], thermal="conductive")
        body = dataclasses.replace(body, layers=body.layers[:-3] + (third,) + body.layers[-2:])
        self.assertEqual(rule(body), ("conductive_not_top", third.id))
        # a conductive crust card over an adiabatic lid-role layer (step 1's rule)
        self.assertEqual(rule(self._earth(self._crust(), lid_thermal="adiabatic"))[0], "crust_conductive_without_lid")
        # a conductive crust over a conductive lid on a Mars-closure body
        mars = _crustless("mars")                                  # crust step 5: the body file declares the crust; this fixture is its crust-free form
        lid_ = b.Layer(id="lithosphere", role="lid", material="silicate", thermal="conductive",
                       extent=b.Extent("depth_from_surface", 100e3))
        mars = dataclasses.replace(mars, layers=mars.layers + (lid_, self._crust(card=False)))
        self.assertEqual(rule(mars)[0], "crust_on_inversion")

    def test_predicate_c4_guard(self):
        # post-freeze note 2 (directing on 68 F3): a lone conductive crust is refused by role, whatever the material, so
        # a conductive plain role-crust layer over an adiabatic role-lid layer is refused; (c4) stays a guard of its own
        body = self._earth(self._crust(card=False), lid_thermal="adiabatic")
        self.assertFalse(sv._crust_lid_pair(body))
        self.assertEqual(sv._not_yet(body)[0], "crust_conductive_without_lid")

    def test_crust_piece_events_tagged_by_piece(self):       # 68 F1: an event landing above the Moho is the crust's
        body = self._earth(self._crust(card=False, depth=125e3))
        body = dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=1800.0))
        views = sv._views(body)
        # the lid registration leaves a lid only its own T's events (T_ad's onset, which landed here, is the reference
        # column's), and this block has none: one is planted in each piece, at 1 and 4.2 GPa
        real = sv._lid_wiring

        def wiring(view, want_graze=True, t_top=None):
            w = real(view, want_graze, t_top)
            plant = tuple(st.Event(f"planted:{p:g}", lambda m, y, p=p: y[1] - p, scale=p, terminal=False) for p in (1.0e9, 4.2e9))
            return {**w, "events": (*w["events"], *plant)}
        with mock.patch.object(sv, "_lid_wiring", wiring):
            out = sv.inward(body, views, 6408000.0, context.Options())   # near this body's root R 6407.566 km (solved at the fix)
        self.assertNotIsInstance(out, st.Stop)
        m_moho = next(b_[2] for b_ in out.boundaries if b_[0] == "lithosphere/crust")
        crust = [e for e in out.events_at if e[0] == "crust"]
        self.assertTrue(crust, f"no event landed in the crust piece: {[(e[0], e[1]) for e in out.events_at][:6]}")
        self.assertTrue(all(e[2] >= m_moho for e in crust), crust)
        self.assertTrue(all(e[2] <= m_moho for e in out.events_at if e[0] == "lithosphere"))
        self.assertEqual([e[1] for e in crust], ["planted:1e+09"])
        self.assertEqual([e[1] for e in out.events_at if e[0] == "lithosphere"], ["planted:4.2e+09"])
        self.assertEqual(out.events[:len(crust)], [e[1] for e in crust])       # the crust's events come first

    def test_one_monitor_walks_the_whole_block(self):
        """68 F2, moved by the lid registration (§2): T_ad is the lid material's one curve through both pieces, so one graze
        monitor walks it from the surface to the lid's base, whatever the crust is made of."""
        from solver import events as ev, lid, rhs
        rs = rhs.r_scale_of(self.M, 3.0 * self.M / (4.0 * math.pi * self.R ** 3))
        for card in (False, True):
            lv_, cv = self._views(card=card)
            made, ps = [], []

            class Mon(ev.GrazeMonitor):
                def __call__(self, m, y):
                    ps.append(y[1])
                    super().__call__(m, y)

            def make():
                made.append(Mon(getattr(lv_, "mat", None) or lv_, 0.0))
                return made[-1]
            got = lid.lid_pass(lv_, self.M, self.R, self.D_LID, 0.0, self.T_S, self.T_POT, rs, rhs.PassOptions(),
                               upper=lid.Upper(cv, self.D_C, "crust"), monitor=make)
            self.assertNotIsInstance(got, st.Stop)
            self.assertEqual(len(made), 1, card)
            self.assertIs(got.monitor, made[0])
            self.assertLess(min(ps), got.moho[1][1])
            self.assertGreater(max(ps), got.moho[1][1])

    def test_moho_depth_guard(self):                            # 68 N1: an unvalidated crust depth ≥ the lid's stops by name
        from solver import lid, rhs
        lv_, _ = self._views()
        rs = rhs.r_scale_of(self.M, 3.0 * self.M / (4.0 * math.pi * self.R ** 3))
        for d in (self.D_LID, self.D_LID + 1e3, 0.0):
            got = lid.lid_pass(lv_, self.M, self.R, self.D_LID, 0.0, self.T_S, self.T_POT, rs, rhs.PassOptions(),
                               upper=lid.Upper(lv_, d, "crust"))
            self.assertIsInstance(got, st.Stop, d)
            self.assertEqual((got.kind, got.record["layer_id"], got.record["field"], got.record["lid_depth"]),
                             ("lid_input", "crust", "moho_depth", self.D_LID))
        # 68 R1: the mapped refusal names the crust's bound, not the lid's (0, R): a solve on an unvalidated body
        body = self._earth(self._crust(card=False, depth=140e3))
        out = sv.solve(body, context.Options())
        ref = out[0] if isinstance(out, tuple) else out
        self.assertIsInstance(ref, result.Refusal)
        self.assertEqual((ref.id, ref.evidence["layer_id"]), ("input.extent_invalid", "crust"))
        self.assertIn("the crust depth 140000.0 must lie in (0, lid depth 135000.0)", ref.evidence["why"])
        self.assertNotIn("(0, R)", ref.evidence["why"])

    # ── G3 / G5: lid_pass at Earth-like inputs ────────────────────────────────────────────────────────────────────
    def _views(self, card=True):
        body = self._earth(self._crust(card=card))
        lv_, why = sv._view_for(body, body.layers[-2], None, 0.0)
        self.assertIsNone(why)
        cv, why = sv._view_for(body, body.layers[-1], None, 0.0)
        self.assertIsNone(why)
        return lv_, cv

    def _pass(self, view, upper=None, fixed_dr=0.0, lid_t_tol=1e-9):
        from solver import lid, rhs
        rs = rhs.r_scale_of(self.M, 3.0 * self.M / (4.0 * math.pi * self.R ** 3))
        got = lid.lid_pass(view, self.M, self.R, self.D_LID, 0.0, self.T_S, self.T_POT, rs,
                           rhs.PassOptions(rtol=1e-10, fixed_dr=fixed_dr), lid_t_tol=lid_t_tol, upper=upper)
        self.assertNotIsInstance(got, st.Stop, getattr(got, "record", None))
        return got

    def _upper(self, view, d_c=None):
        from solver import lid
        return lid.Upper(view, d_c or self.D_C, "crust")

    @staticmethod
    def _q(res):
        return tuple(res.y) + (res.t_b,)

    def test_g3_split_adds_nothing_adaptive(self):
        lv_, _ = self._views()
        one, two = self._pass(lv_), self._pass(lv_, self._upper(lv_))
        self.assertIsNotNone(two.moho)                                  # the moho event landed: not vacuous
        self.assertLess(two.moho[1][0], self.R)
        self.assertAlmostEqual(two.moho[1][0], self.R - self.D_C, delta=1e-6 * self.R)
        bound = 1e-9 + (one.counters["accepted"] + two.counters["accepted"]) * 1e-10
        for i, (a, b_) in enumerate(zip(self._q(one), self._q(two))):
            if a == 0.0 and b_ == 0.0:
                continue
            self.assertLessEqual(abs(a - b_), bound * abs(a), f"component {i}: {a!r} vs {b_!r}, bound {bound:.3g}")

    def test_g3_split_adds_nothing_fixed_grid(self):
        lv_, _ = self._views()
        dr = 3200.0
        one, half = self._pass(lv_, fixed_dr=dr), self._pass(lv_, fixed_dr=dr / 2.0)
        two = self._pass(lv_, self._upper(lv_), fixed_dr=dr)
        self.assertIsNotNone(two.moho)
        n_dr = len(one.path)
        for i, (a, h, b_) in enumerate(zip(self._q(one), self._q(half), self._q(two))):
            if a == 0.0 and b_ == 0.0:
                continue
            bound = 2.0 * abs(a - h) + n_dr * 1e-10 * abs(a)
            self.assertLessEqual(abs(b_ - a), bound, f"component {i}: split {b_!r} one {a!r} half {h!r}")
        al = self._pass(lv_, self._upper(lv_, d_c=25.6e3), fixed_dr=dr)   # aligned, d_c = 8 dr: reported, not gated
        print(f"\n  G3 fixed grid aligned d_c 25.6 km: T_b {al.t_b!r} vs one {one.t_b!r} "
              f"(rel {abs(al.t_b - one.t_b) / one.t_b:.3e})")

    def test_g5_block_adiabat_is_the_lid_material(self):
        # G5 as replaced by post-freeze note 1 (68's ruling on the frozen bound): (i) the gradient, exact, at every call;
        # (ii) the integration, in G3 R1's self-convergence form against an independent integrator
        from scipy.integrate import solve_ivp
        from solver import lid
        lv_, cv = self._views(card=True)
        self.assertEqual(cv.state(0.0, 300.0)[0], 2715.30)
        calls = []

        class Spy:                                   # (i): every state() call the upper piece makes, compared by ==
            def __init__(s, v): s.v = v
            def __getattr__(s, k): return getattr(s.v, k)
            def state(s, p, t, *a):
                got = s.v.state(p, t, *a)
                calls.append(got[1] == lv_.state(p, t, *a)[1])
                return got
        two = self._pass(lv_, lid.Upper(Spy(cv), self.D_C, "crust"))
        self.assertGreater(len(calls), 0)
        self.assertTrue(all(calls), f"card dT/dP != lid dT/dP at {calls.count(False)} of {len(calls)} calls")
        print(f"\n  G5 (i): {len(calls)} card state() calls, dT/dP == the lid view's at every one")
        # (ii): |T_ad,Moho(rtol) − ref| ≤ 2·|T_ad(rtol) − T_ad(rtol/100)| + N_up·rtol·T_ad, the rtol/100 run taking more steps
        from solver import rhs
        rs = rhs.r_scale_of(self.M, 3.0 * self.M / (4.0 * math.pi * self.R ** 3))
        def at(rtol):
            got = lid.lid_pass(lv_, self.M, self.R, self.D_LID, 0.0, self.T_S, self.T_POT, rs, rhs.PassOptions(rtol=rtol),
                               lid_t_tol=1e-9, upper=lid.Upper(cv, self.D_C, "crust"))
            self.assertNotIsInstance(got, st.Stop)
            return got.moho[1][1], got.moho[1][2], len(got.upper_path) - 1
        p_m, t_ad, n_up = at(1e-10)
        _, t_fine, n_fine = at(1e-12)
        self.assertGreater(n_fine, n_up, "the rtol/100 run must take more upper-piece steps (precondition)")
        ref = solve_ivp(lambda p, t: [lv_.state(p, t[0])[1]], (0.0, p_m), [self.T_POT], method="DOP853",
                        rtol=1e-13, atol=0.0)
        self.assertTrue(ref.success, ref.message)
        bound = 2.0 * abs(t_ad - t_fine) + n_up * 1e-10 * t_ad
        err = abs(t_ad - ref.y[0][-1])
        print(f"  G5 (ii): |T_ad − ref| {err:.3e} K ≤ {bound:.3e} K (steps {n_up} → {n_fine}; ratio {err / bound:.3f})")
        self.assertLessEqual(err, bound)


class CrustInversion(unittest.TestCase):
    """Crust step 3 Part B (rewrite/layers/crust-s3-prereg.frozen.md): x₀ declared once fixes the core, the mantle's
    density_factor k closes; the loader mapping, the refusals, the wrapper and x₀'s binding."""

    TRIO = staticmethod(lambda v, src: {"value": v, "grade": "literature", "source": src,
                                        "counter_evidence_searched": "crust-s3 unit test"})

    def _doc(self, name="mars", crust=True, x0=None):
        import yaml
        from pathlib import Path
        doc = yaml.safe_load(Path(f"engine/bodies/{name}.yaml").read_text(encoding="utf-8"))
        for k in crust_x0.CRUST_KEYS:                              # crust step 5: the body file declares the crust; this fixture is its crust-free form
            doc["inputs"].pop(k, None)
            doc.get("units", {}).pop(k, None)
        if crust:
            doc["inputs"]["crust_thickness_km"] = self.TRIO(45.19, "test pair")
            doc["inputs"]["crust_density"] = self.TRIO(2292.0, "test pair")
            doc.setdefault("units", {}).update({"crust_thickness_km": "km", "crust_density": "kg/m3"})
        if x0 is not None:
            doc["inputs"]["crust_inversion_x0"] = {"value": x0, "grade": "derived", "source": "unit",
                                                   "counter_evidence_searched": "none"}
            doc.setdefault("units", {})["crust_inversion_x0"] = "1"
        return doc

    def _load(self, doc, stem="mars"):
        import tempfile, yaml
        from pathlib import Path
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / f"{stem}.yaml"
            f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
            got = from_v1.load_v1(str(f))
        return got[0] if isinstance(got, tuple) else got

    def test_mars_mapping(self):
        b_ = self._load(self._doc(x0=0.1473))
        self.assertEqual((b_.closure.kind, b_.closure.layer, b_.closure.name, b_.closure.lo, b_.closure.hi),
                         ("composition", "mantle", "density_factor", 0.95, 1.05))
        self.assertEqual(sv._comp(b_.layers[0]).get("S"), 0.1473)
        mantle = next(l for l in b_.layers if l.id == "mantle")
        self.assertEqual(mantle.params["density_factor"].value, "fit")
        self.assertIsNone(sv._not_yet(b_))

    def test_venus_mapping(self):
        b_ = self._load(self._doc("venus", x0=0.31), "venus")
        self.assertEqual((b_.closure.kind, b_.closure.layer, b_.closure.name), ("composition", "mantle", "density_factor"))
        self.assertEqual(b_.layers[0].extent.kind, "mass_fraction")
        self.assertEqual(b_.layers[0].extent.value, 0.31)
        self.assertIsNone(sv._not_yet(b_))

    def test_refusals(self):
        got = sv._not_yet(self._load(self._doc()))                       # a crust on Mars without x₀: names the tool
        self.assertEqual(got[0], "crust_on_inversion")
        self.assertIn("solver/crust_x0.py", got[1])
        for doc, stem in ((self._doc(crust=False, x0=0.1473), "mars"), (self._doc("earth", x0=0.33), "earth")):
            r = self._load(doc, stem)                                    # x₀ without a crust; x₀ on an R-closure body
            self.assertIsInstance(r, result.Refusal, stem)
            self.assertEqual(r.id, "input.cross_field", r.text)

    def test_wrapper_scales_rho_only(self):
        b_ = self._load(self._doc(x0=0.1473))
        mantle = next(l for l in b_.layers if l.id == "mantle")
        v1, _ = sv._view_for(b_, mantle, 1.0, 0.0)
        for k in (0.97, 1.03):
            vk, why = sv._view_for(b_, mantle, k, 0.0)
            self.assertIsNone(why)
            for p, t in ((5e9, 1500.0), (15e9, 1900.0), (18e9, 2000.0)):
                a, c = v1.state(p, t), vk.state(p, t)
                self.assertEqual(c[0], k * a[0])
                self.assertEqual(c[1], a[1])                              # dT/dP untouched

    def test_record_route_takes_the_k_axis(self):
        """Re-pinned by the crust record-route step (6508139b G2): the closure-axis k builds on the record route, at the
        closure value passed (closure.lo before the closure), instead of refusing closure_axis."""
        from solver import read_view
        from solver.tests import test_crust_rr as T
        b_ = self._load(self._doc(x0=0.1473))
        mantle = next(l for l in b_.layers if l.id == "mantle")
        v, why = sv._silicate_route(b_, mantle, True, 0.0, T._registry(), 0.99)
        self.assertIsNone(why)
        self.assertIsInstance(v, read_view.ReadView)
        self.assertEqual(v.density_factor, 0.99)
        v, why = sv._silicate_route(b_, mantle, True, 0.0, T._registry())
        self.assertEqual(v.density_factor, b_.closure.lo)

    def test_x0_binds_the_solve_id(self):                                # G7 (unit): x₀'s last digit moves the identity
        a = sv._canonical(self._load(self._doc(x0=0.1473127111806394)))
        b2 = sv._canonical(self._load(self._doc(x0=0.1473127111806395)))
        self.assertNotEqual(a, b2)


class CrustX0Tool(unittest.TestCase):
    """Crust step 5 G6 (crust-s5-prereg.frozen.md, r2 H1): solver/crust_x0.py's platform binding. solve (i) is stubbed, so
    these test the tool's logic; the run on the declaring machine is G6's control. There the line is 1e-7 (crust step 5's
    post-freeze note 5, board 2-102)."""

    X0 = 0.1473127111806394

    def _doc(self, source):
        import yaml
        from pathlib import Path
        doc = yaml.safe_load(Path("engine/bodies/mars.yaml").read_text(encoding="utf-8"))
        doc["inputs"]["crust_inversion_x0"] = {"value": self.X0, "grade": "derived", "source": source,
                                               "counter_evidence_searched": "none"}
        return doc

    def _run(self, doc, solved=None):
        import contextlib, io, tempfile, yaml
        from pathlib import Path
        from solver import crust_x0 as cx
        calls = []

        def fake(d, where="x", route="legacy"):
            calls.append(where)
            return (self.X0 if solved is None else solved), None
        orig, cx.solve_i = cx.solve_i, fake
        try:
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / "mars.yaml"
                f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = cx.main(["--check", str(f)])
        finally:
            cx.solve_i = orig
        return rc, out.getvalue(), calls

    def test_block_carries_the_platform(self):
        from types import SimpleNamespace
        from solver import crust_x0 as cx
        q = SimpleNamespace(provenance=SimpleNamespace(solver=SimpleNamespace(solve_id="abc")))
        txt = cx.block(self.X0, SimpleNamespace(quantities=[q]))
        self.assertIn(f"· platform {cx.this_platform()}", txt)
        self.assertTrue(cx.PLATFORM_RE.search(txt))

    def test_same_platform_ok_moved_differ(self):
        """Note 5: the same bits OK; the last digit, MOVED, rc 0, both values printed; twice the line, DIFFER, rc 1."""
        from solver import crust_x0 as cx
        src = f"crust_x0 solve (i) · platform {cx.this_platform()}"
        rc, out, _ = self._run(self._doc(src))
        self.assertEqual((rc, out.startswith("OK: ")), (0, True), out)
        rc, out, _ = self._run(self._doc(src), solved=0.1473127111806395)       # the last digit differs
        self.assertEqual((rc, out.startswith("MOVED: ")), (0, True), out)
        for said in ("0.1473127111806394", "0.1473127111806395", "line 1e-07"):
            self.assertIn(said, out)
        rc, out, _ = self._run(self._doc(src), solved=self.X0 * (1 + 2 * cx.X0_LINE))
        self.assertEqual((rc, out.startswith("DIFFER: ")), (1, True), out)

    def test_other_platform_solves_and_reports_drift(self):
        """2-43 (registration pc/2-43 b9a003bb; was the platform SKIP): off the declaring platform solve (i) runs (the
        counted solve_i double) and x0's move is a DRIFT line. A2: equal x0, r = 0, rc 0. N3: r = B/10, DRIFT rc 0. N2:
        r = 10*B, DRIFT «above provisional B» rc 0 while B is provisional, DIFFER rc 1 once B is set (the mechanism only;
        B is a placeholder)."""
        from unittest import mock
        from solver import crust_x0 as cx
        # PC block 1 (artifacts 1dc71ec5): «Linux-x86_64» was the other platform only off Linux; on the PC it is this one
        other = "Darwin-arm64" if cx.this_platform() == "Linux-x86_64" else "Linux-x86_64"
        doc = self._doc(f"crust_x0 solve (i) · platform {other}")
        rc, out, calls = self._run(doc)
        self.assertEqual((rc, len(calls)), (0, 1))
        self.assertIn("DRIFT:", out)
        self.assertIn("|Δ|/x0 = 0.000e+00", out)
        rc, out, _ = self._run(doc, solved=self.X0 * (1 + cx.B_X0 / 10))
        self.assertEqual(rc, 0)
        self.assertNotIn("above", out)
        far = self.X0 * (1 + 10 * cx.B_X0)
        with mock.patch.object(cx, "B_X0_SET", False):
            rc, out, _ = self._run(doc, solved=far)
        self.assertEqual(rc, 0)
        self.assertIn("above provisional B", out)
        self.assertTrue(cx.B_X0_SET)                 # the B note set B (2-43): the shipped state is «set»
        rc, out, _ = self._run(doc, solved=far)
        self.assertEqual(rc, 1)
        self.assertIn("DIFFER:", out)

    def test_machine_verdict_same_platform_by_its_own_line(self):
        """Note 5 in place of 2-43 N1: on the declaring platform one ulp and half the line are MOVED rc 0, twice the line and a
        nan DIFFER rc 1, and a B of 1.0 does not loosen it."""
        import math
        from solver import crust_x0 as cx
        for got, word in ((self.X0, "OK"), (math.nextafter(self.X0, 1.0), "MOVED"), (self.X0 * (1 + 0.5e-7), "MOVED"),
                          (self.X0 * (1 - 0.5e-7), "MOVED"), (self.X0 * (1 + 2e-7), "DIFFER"), (self.X0 * (1 - 2e-7), "DIFFER"),
                          (math.nan, "DIFFER"), (math.inf, "DIFFER")):
            with self.subTest(got=got):
                rc, line = cx.machine_verdict(self.X0, got, "P", "P", bound=1.0, bound_set=True)
                self.assertEqual((rc, line.split(":")[0]), (int(word == "DIFFER"), word), line)

    def test_source_without_platform_is_refused(self):
        """2-43 N5: rc 2 with no solve, whatever this platform is."""
        from unittest import mock
        from solver import crust_x0 as cx
        for plat in ("Darwin-arm64", "Linux-x86_64"):
            with mock.patch.object(cx, "this_platform", return_value=plat):
                rc, out, calls = self._run(self._doc("crust_x0 solve (i) · tree x"))
            self.assertEqual(rc, 2)
            self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
