# 보드 2-47 시험: 층마다 자기 잠재온도(표면 값 + 위쪽 점프 합)를 뷰가 받는지 — 값·합·짓는 자리마다·메모, 고친 물 천체 한 풀이는 느린 시험
"""pc/ea-kernel/2-47/registration.frozen.md (blob caa11db4) §3. A3 and A4 (bodies and records that must not move) compare
two code trees and run as a job outside this file; A5's solve is in the slow tier (NS_SLOW_TESTS).

Run from the worktree root:  PY -B -m unittest solver.tests.test_layer_t_pot
"""
import dataclasses
import os
import platform
import unittest
from unittest import mock

from solver import alloy_mix, body as bd, context, crust_view, kview, legacy_materials as lm
from solver import material_assemblage as ma, material_registry as mr, material_view as mv, read_view, result
from solver import solve as sv
from solver.tests import test_silicate_routes as tr, test_solve as ts, test_surface_default as tsd

T_REF, T_TOP = 1600.0, 300.0
PTS = ((3.2e10, 2500.0), (1.0e11, 2500.0), (1.5e11, 2500.0))
SHELL = bd.Layer(id="shell", role="ocean", material="h2o", extent=bd.Extent("mass_fraction", 0.01))
#: §5's corrected column (PC return commit 17ba458e, t0002): the base code with both rock views' t_pot set to 1600 K
A5 = {"radius": 7454201.264934484, "cmb_temperature": 2935.770905413378}
A5_P_FLOOR = 28466974951.213634


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


def pair(layers, lid):
    """The same layers twice: under a jump that brings layer `lid` from T_TOP to T_REF, and at T_REF with no jump."""
    e = ts.no_lid(ts.earth())
    i = [l.id for l in layers].index(lid)
    cold = dataclasses.replace(e, layers=tuple(layers), surface=dataclasses.replace(e.surface, t_pot=T_TOP),
                               jumps={f"{lid}/{layers[i + 1].id}": T_REF - T_TOP})
    return cold, dataclasses.replace(cold, surface=dataclasses.replace(e.surface, t_pot=T_REF), jumps={})


def closed_on(b, lid, name, lo, hi):
    return dataclasses.replace(b, closure=dataclasses.replace(b.closure, kind="composition", layer=lid, name=name,
                                                              lo=lo, hi=hi))


def layer_of(b, lid):
    return next(l for l in b.layers if l.id == lid)


class Value(unittest.TestCase):
    def test_a1_the_mantle_under_an_ocean_reads_the_dry_earth_s_density(self):
        dry, _ = sv._view_for(ts.no_lid(ts.earth()), layer_of(ts.earth(), "mantle"), None, 0.0)
        b = tsd.wet(0.3, T_TOP)
        wet, _ = sv._view_for(b, layer_of(b, "mantle"), None, 0.0)
        got = wet.density(1.0e11, 2500.0)
        self.assertEqual(got, dry.density(1.0e11, 2500.0))
        self.assertAlmostEqual(got[0] if isinstance(got, tuple) else got, 5255.5, delta=0.1)

    def test_a2_every_legacy_form(self):
        core, mantle = ts.no_lid(ts.earth()).layers[:2]
        mars = tr.body("mars")
        decl = next(l for l in mars.layers if l.material == "silicate_decl")
        basal = next(l for l in mars.layers if l.material == lm.BASAL_CONST)
        decl = dataclasses.replace(decl, id="mantle", role="mantle", extent=None, params={})
        chond = dataclasses.replace(mantle, material="silicate_chondritic")
        crust = bd.Layer(id="crust", role="crust", material=sv.CRUST_CONST, extent=bd.Extent("mass_fraction", 0.005),
                         params={"density": bd.Declared(2900.0, "kg/m3")})
        # name, layers, the layer read, closure (name, lo, hi, x), density compared
        rows = (("silicate", (core, mantle, SHELL), "mantle", None, True),
                ("silicate_chondritic", (core, chond, SHELL), "mantle", None, True),
                ("silicate_decl", (core, decl, SHELL), "mantle", None, True),
                ("k on silicate", (core, mantle, SHELL), "mantle", (sv.DENSITY_FACTOR, 0.9, 1.1, 1.01), True),
                ("k on silicate_decl", (core, decl, SHELL), "mantle", (sv.DENSITY_FACTOR, 0.9, 1.1, 1.01), True),
                ("phi0", (core, mantle, SHELL), "mantle", ("initial_porosity", 0.0, 0.6, 0.05), True),
                ("silicate_basal_const", (core, basal, mantle, SHELL), basal.id, None, False),
                ("silicate_crust_const", (core, mantle, crust, SHELL), "crust", None, False))
        for name, layers, lid, closure, rho in rows:
            cold, warm = pair(layers, lid)
            x = None
            if closure:
                x = closure[3]
                cold, warm = (closed_on(b, lid, *closure[:3]) for b in (cold, warm))
            (a, why_a), (c, why_c) = (sv._view_for(b, layer_of(b, lid), x, 0.0) for b in (cold, warm))
            with self.subTest(form=name):
                self.assertIsNotNone(a, why_a)
                self.assertIsNotNone(c, why_c)
                self.assertEqual(a.t_pot, T_REF)
                for p, t in PTS:
                    self.assertEqual(repr(a.dtdp(p, t)), repr(c.dtdp(p, t)))
                    if rho:
                        self.assertEqual(repr(a.density(p, t)), repr(c.density(p, t)))
                        self.assertNotIsInstance(a.density(p, t), sv.st.Stop)


class Sum(unittest.TestCase):
    """A6: the helper alone."""

    def setUp(self):
        self.b = tsd.wet(0.3, T_TOP)                                  # core, mantle, ocean; mantle/ocean 1300 K

    def nums(self, b):
        return [sv._layer_t_pot(b, l) for l in b.layers]

    def test_rows(self):
        b = self.b
        cmb = next(x.interface for x in b.boundaries if x.name == "core/mantle")
        self.assertEqual(cmb, "cmb")
        for name, jumps, want in (("none", {}, [300.0, 300.0, 300.0]),
                                  ("one", {"mantle/ocean": 1300.0}, [1600.0, 1600.0, 300.0]),
                                  ("two", {"mantle/ocean": 1300.0, "core/mantle": 500.0}, [2100.0, 1600.0, 300.0]),
                                  ("by interface", {"mantle/ocean": 1300.0, "cmb": 500.0}, [2100.0, 1600.0, 300.0])):
            with self.subTest(name):
                self.assertEqual(self.nums(dataclasses.replace(b, jumps=jumps)), want)

    def test_a7_no_shipped_body_has_a_layer_with_its_own_number(self):
        for name in tr.ROSTER:
            b = tr.body(name)
            with self.subTest(name):
                self.assertEqual(set(self.nums(b)), {b.surface.t_pot or 0.0})

    def test_no_surface_t_pot_is_zero(self):
        b = dataclasses.replace(self.b, surface=dataclasses.replace(self.b.surface, t_pot=None))
        self.assertEqual(self.nums(b), [0.0, 0.0, 0.0])

    def test_the_sensitivity_s_shift_moves_every_layer(self):
        b = dataclasses.replace(self.b, surface=dataclasses.replace(self.b.surface, t_pot=T_TOP + 8.0))
        self.assertEqual([x - y for x, y in zip(self.nums(b), self.nums(self.b))], [8.0, 8.0, 8.0])


class Builders(unittest.TestCase):
    """A8: every builder hands its layer's own number to the view it builds. ReadView keeps none (it is not listed in the
    rows): it reads P and T only."""

    @classmethod
    def setUpClass(cls):
        cls.reg = mr.load()
        assert isinstance(cls.reg, mr.Registry), cls.reg

    def check(self, b, views, kinds):
        for lid, cls_ in kinds.items():
            with self.subTest(layer=lid, view=cls_.__name__):
                self.assertIsInstance(views[lid], cls_)
                want = sv._layer_t_pot(b, layer_of(b, lid))
                self.assertGreater(want, T_TOP)
                self.assertEqual(views[lid].t_pot, want)

    def under_ocean(self, name="earth", **over):
        """A shipped body's rock under a 1 % ocean, with a jump at the ocean floor and another at the core."""
        b = tr.body(name)
        ls = tuple(dataclasses.replace(l, thermal="adiabatic") for l in b.layers if l.thermal != "conductive")
        return dataclasses.replace(b, layers=ls + (SHELL,), surface=dataclasses.replace(b.surface, t_pot=T_TOP),
                                   jumps={f"{ls[-1].id}/shell": 1300.0, f"{ls[0].id}/{ls[1].id}": 200.0}, **over)

    def on_both_routes(self, b, make, kinds):
        """The mantle's KView on the record's table takes the number; the shipped ReadView in its place keeps none."""
        with table_route():
            self.check(b, make(), {"mantle": kview.KView, **kinds})
        views = make()
        self.assertIsInstance(views["mantle"], read_view.ReadView)
        self.check(b, views, kinds)

    def test_legacy_and_record_and_kview(self):
        b = self.under_ocean()
        off = sv._views(b, 6.4e6, self.reg, False)
        self.check(b, off, {"mantle": lm.LegacyView, "core": mv.RecordView})
        self.on_both_routes(b, lambda: sv._views(b, 6.4e6, self.reg, True), {"core": mv.RecordView})

    def test_basal_and_alloy_and_their_rebuilds(self):
        b = self.under_ocean("mars")
        basal = next(l.id for l in b.layers if l.material == lm.BASAL_CONST)
        kinds = {basal: ma.BasalView, "core": alloy_mix.AlloyMixView}
        views = lambda: sv._views(b, b.closure.lo, self.reg, True)
        self.assertIsInstance(views(), dict, views())
        self.on_both_routes(b, views, kinds)
        self.on_both_routes(b, lambda: sv._views_at(b, views(), 0.5 * (b.closure.lo + b.closure.hi)), kinds)     # the core's S rebuilt
        core = layer_of(b, "core")
        core = dataclasses.replace(core, composition=dataclasses.replace(
            core.composition, value={**dict(core.composition.value), "S": 0.15}))
        k = closed_on(dataclasses.replace(b, layers=tuple(core if l.id == "core" else l for l in b.layers)), "mantle",
                      sv.DENSITY_FACTOR, 0.9, 1.1)
        self.on_both_routes(k, lambda: sv._views_at(k, sv._views(k, 0.9, self.reg, True), 1.01), kinds)          # the mantle's k rebuilt

    def test_crust_card(self):
        b = self.under_ocean()
        crust = bd.Layer(id="crust", role="crust", material=sv.CRUST_CONST, extent=bd.Extent("mass_fraction", 0.005),
                         params={"density": bd.Declared(2900.0, "kg/m3")})
        b = dataclasses.replace(b, layers=(*b.layers[:-1], crust, b.layers[-1]), jumps={"crust/shell": 1300.0})
        self.check(b, sv._views(b, 6.4e6, self.reg, False), {"crust": lm.LegacyView, "mantle": lm.LegacyView})
        self.on_both_routes(b, lambda: sv._views(b, 6.4e6, self.reg, True), {"crust": crust_view.CrustView})


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS"), "one 30 % water solve, about 4 minutes (NS_SLOW_TESTS)")
class Solved(unittest.TestCase):
    def test_a5_a7_the_corrected_water_body(self):
        ans = sv.solve(tsd.wet(0.3, T_TOP), context.Options(sensitivity_dt=0.0))[0]
        self.assertIsInstance(ans, result.Answer, ans)
        q = {x.key: x.point for x in ans.quantities}
        floor = next(x for x in ans.boundaries if x.name == "mantle/ocean")
        # A5's numbers were made on the PC (Linux x86_64): there the line is 1e-9. Another machine moves the last digits
        # (the Mac gives +1.18e-9 on T_CMB): there 1e-8 relative (2-47 note 2; owner 12-14, «machine differences pass»)
        home = platform.system() == "Linux" and platform.machine() == "x86_64"
        rel = {key: q[key] / want - 1.0 for key, want in A5.items()}
        rel["mantle/ocean P"] = floor.p / A5_P_FLOOR - 1.0
        if not home:
            print(f"\n  [2-47 A5] {platform.system()} {platform.machine()}: "
                  + ", ".join(f"{k} {v:+.2e}" for k, v in rel.items()), flush=True)
        for key, d in rel.items():
            self.assertLess(abs(d), 1e-9 if home else 1e-8, key)
        note = [n for n in ans.notes if n.kind == "layer_potential_temperature"]
        self.assertEqual(len(note), 1)
        self.assertEqual(dict(note[0].fields["layers"]), {"core": 1600.0, "mantle": 1600.0})


if __name__ == "__main__":
    unittest.main()
