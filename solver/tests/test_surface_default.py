# 바다 천체의 표면 압력(설계 노트 10)과 뜨거운 표면의 통과 시험: 기본값·선언값·거절·끈 대조군 (등록 2-34 합격선 7·9, 사후 노트 1)
"""Solve-level lines of pc/ea-kernel/2-34/registration.frozen.md: line 7 (hot surfaces at their saturation pressure) and
line 9 as filled by its post-freeze note 1 (the default surface pressure), with their controls. One pass of a 30 % water
body (R 7600 km) is several seconds, so the class is in the slow tier (NS_SLOW_TESTS)."""
import dataclasses
import os
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest import mock

from solver import body as b
from solver import context
from solver import material_registry as mr
from solver import result
from solver import solve as sv
from solver.tests import test_solve as ts

R = 7.6e6
#: the ocean base at the base tip 62e16333 (today's start, 0 Pa), by repr: the default-off control must give these bits
#: re-pinned at the 2-39 tip on Darwin arm64: the old pin carried the Mac's faulty splev derivatives (2-34 post-freeze note 2)
# 280 K re-pinned by 2-41 (iii) (registration blob 8ef3c0f7, measured in advance in measure.md blob 5fcc3f90: the ocean
# floor of wet(0.3, 280) moves 896.363 -> 896.362 K): was 896.3632686059624, now 896.3622918987963 (-9.767e-4 K,
# -1.09e-6 relative); 300 K and 396 K are bit-equal (no ice VI lead line in those oceans)
# re-pinned 12-28 at 029093b4, Mac: board 2-75 takes other steps; were 896.3622918987963, 969.7491374139654 and
# 1072.2802516649458 (7.2e-13, 3.1e-9 and 2.7e-9 relative)
TODAY = {280.0: 896.3622918994423, 300.0: 969.7491403736801, 396.0: 1072.2802487711863}
#: registration item 1's table (scope-2-34 §5), K
HOT = {510.0: 1211.66, 540.0: 1221.40, 560.0: 1237.69, 580.0: 1303.15}


def wet(f, t_top, p_s=None):
    e = ts.no_lid(ts.earth())
    ls = []
    for lay in e.layers:
        if lay.extent is not None and lay.extent.kind == "mass_fraction":
            lay = dataclasses.replace(lay, extent=b.Extent("mass_fraction", lay.extent.value * (1 - f)))
        elif lay.role == "mantle":
            lay = dataclasses.replace(lay, extent=b.Extent("mass_fraction", 0.675 * (1 - f)))
        ls.append(lay)
    ls = [lay for lay in ls if lay.role in ("core", "mantle")]
    ls[-1] = dataclasses.replace(ls[-1], extent=None)
    ls.append(b.Layer(id="ocean", role="ocean", material="h2o", extent=b.Extent("mass_fraction", f)))
    surface = dataclasses.replace(e.surface, t_pot=t_top)
    if p_s is not None:
        surface = dataclasses.replace(surface, p_s=p_s, p_s_source="declared")
    return dataclasses.replace(e, name=f"wet{f}", layers=tuple(ls), surface=surface,
                               jumps={**(e.jumps or {}), "mantle/ocean": 1600.0 - t_top})


class Wiring(unittest.TestCase):
    """r2 B2 on 6d5f948c: the refusals go through sv.solve itself (quick: they stop before any column)."""

    def test_a_declared_pressure_that_boils_refuses_the_solve(self):
        self.assertEqual(sv.solve(wet(0.3, 450.0, p_s=1.0e5))[0].id, "input.surface_water_boils")

    def test_an_undeclared_surface_above_t_c_refuses_the_solve(self):
        self.assertEqual(sv.solve(wet(0.3, 660.0))[0].id, "input.surface_no_liquid")


class MethodParameter(unittest.TestCase):
    """Seam post-freeze note 3 (owner (a) 2026-12-17): method_parameter stands only at source_joins[*].power_p and
    power_t, checked by path (r2 B1), and note 3 does not count it; user_declared keeps its stop."""
    MAT = Path(mr.__file__).parent / "materials"

    def h2o(self):
        import yaml
        return yaml.safe_load((self.MAT / "h2o.yaml").read_text(encoding="utf-8"))

    def load(self, rec):
        import shutil
        import tempfile
        import yaml
        with tempfile.TemporaryDirectory() as tmp:
            shutil.copy(self.MAT / "sources.yaml", tmp)
            Path(tmp, "h2o.yaml").write_text(yaml.safe_dump(rec, sort_keys=False, allow_unicode=True), encoding="utf-8")
            return mr.load(Path(tmp))

    def stop_of(self, rec):
        got = self.load(rec)
        return getattr(got, "id", None) if not isinstance(got, Mapping) else None

    def test_the_shipped_record_names_its_two_powers_and_is_not_stopped(self):
        rec = self.h2o()
        self.assertEqual([n for n, *_ in mr.method_parameters(rec)], ["power_p", "power_t"])
        self.assertFalse(mr.has_user_declared(rec))
        self.assertIsNone(self.stop_of(rec))

    def test_a_material_value_cannot_take_the_kind(self):
        for where in (lambda r: r["source_joins"][0]["s_zero"],                       # same join entry, other path (B1)
                      lambda r: next(p for p in r["phases"] if p["id"] == "water95")["eos"]["evaluator"]["params"]["t_c"]):
            rec = self.h2o()
            where(rec)["source"] = {"method_parameter": "plant"}
            self.assertEqual(self.stop_of(rec), "material.bad_shape")

    def test_user_declared_still_stops(self):
        rec = self.h2o()
        rec["source_joins"][0]["s_zero"]["source"] = {"user_declared": "plant"}
        self.assertTrue(mr.has_user_declared(rec))


class ProductEntry(unittest.TestCase):
    """The landing's product-entry claim (directing 12-17, r2): an ocean body through sv.solve is not stopped by
    switch-over note 3. Quick: the guard's own condition on the real views; its control puts one source back."""

    def ocean_views(self):
        bd = wet(0.3, 300.0)
        got = sv._views(bd, R, registry=mr.load())
        return got[0] if isinstance(got, tuple) else got

    def test_no_layer_of_an_ocean_body_carries_a_user_declared_value(self):
        v = self.ocean_views()
        self.assertEqual([k for k, x in v.items() if hasattr(x, "record") and mr.has_user_declared(x.record)], [])

    def test_control_one_source_put_back_stops_it(self):
        import yaml
        rec = yaml.safe_load((Path(mr.__file__).parent / "materials" / "h2o.yaml").read_text(encoding="utf-8"))
        self.assertFalse(mr.has_user_declared({k: v for k, v in rec.items() if k != "source_joins"}))
        rec["source_joins"][0]["s_zero"]["source"] = {"user_declared": "control"}
        self.assertTrue(mr.has_user_declared(rec))


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS") == "1", "slow tier: one pass of a wet body is seconds")
class Surface(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = mr.load()

    def views(self, bd):
        got = sv._views(bd, R, registry=self.reg)
        return got[0] if isinstance(got, tuple) else got

    def start(self, bd):
        return sv.surface_start(bd, self.views(bd)["ocean"])

    def base(self, bd):
        o = sv.inward(bd, self.views(bd), R, context.Options())
        return next(x for x in o.boundaries if x[0] == "mantle/ocean")[5]

    @staticmethod
    def heavy_core(bd):
        """`bd` with half as much core again: a pass at R then reaches the centre. Since board 2-47 these bodies' own
        radii lie above R = 7600 km, and a pass below its root can stop in the core. The ocean's floor is integrated
        before the mantle, so it does not see the core (checked below)."""
        return dataclasses.replace(bd, layers=tuple(dataclasses.replace(
            l, extent=b.Extent("mass_fraction", 1.5 * l.extent.value)) if l.role == "core" else l for l in bd.layers))

    def test_line_7_hot_surfaces_answer(self):
        for t, want in HOT.items():
            with self.subTest(t=t):
                self.assertLess(abs(self.base(self.heavy_core(wet(0.3, t))) - want), 0.05)
        self.assertEqual(self.base(self.heavy_core(wet(0.3, 300.0))), self.base(wet(0.3, 300.0)))
        self.assertGreater(self.base(wet(0.01, 645.0)), 645.0)

    def test_line_9_the_default_and_its_note(self):
        for t in (280.0, 300.0, 396.0, 480.0):
            bd = wet(0.3, t)
            p_s, note = self.start(bd)
            ev = self.views(bd)["ocean"]._joined["water95"].join.hot[0]
            self.assertEqual(p_s, ev.p_sigma(t))
            self.assertEqual(note.kind, "surface_pressure_assumed")
            self.assertIn(f"{p_s:.6g} Pa", note.text)
            if t in TODAY:
                self.assertLess(abs(self.base(bd) / TODAY[t] - 1.0), 2e-4)

    def test_line_9_declared_refused_and_ice(self):
        self.assertEqual(self.start(wet(0.3, 480.0, p_s=2.5e7)), (2.5e7, None))       # used as given
        got = self.start(wet(0.3, 450.0, p_s=1.0e5))                                    # a declared 1 bar boils
        self.assertEqual(got.id, "input.surface_water_boils")
        got = self.start(wet(0.3, 660.0))                                                # no liquid surface above T_c
        self.assertEqual(got.id, "input.surface_no_liquid")
        self.assertEqual(self.start(wet(0.3, 660.0, p_s=2.5e7)), (2.5e7, None))
        self.assertEqual(self.start(wet(0.3, 260.0)), (0.0, None))                        # an ice surface keeps its floor

    def test_line_9_the_answer_carries_the_note(self):
        """A double, by name: h2o's own user-declared values stop every ocean solve at input.declared_grade_not_wired
        until the grade rewrite lands (switch-over note 3), so that stop alone is lifted for h2o here."""
        real = mr.has_user_declared
        with mock.patch.object(mr, "has_user_declared", lambda rec: False if rec.get("id") == "h2o" else real(rec)):
            got = sv.solve(wet(0.3, 300.0), registry=self.reg)[0]
        self.assertIsInstance(got, result.Answer)
        self.assertEqual([n.kind for n in got.notes].count("surface_pressure_assumed"), 1)

    def test_product_entry_an_ocean_body_answers(self):
        """No double: sv.solve of the 300 K, 30 % body gives an Answer carrying the default's note."""
        got = sv.solve(wet(0.3, 300.0), registry=self.reg)[0]
        self.assertIsInstance(got, result.Answer, getattr(got, "id", None))
        self.assertIn("surface_pressure_assumed", [n.kind for n in got.notes])

    def test_line_9_control_the_default_off_gives_todays_bits(self):
        real = sv.surface_start
        try:
            sv.surface_start = lambda body, top: (sv.surface_floor(body, top), None)
            # TODAY was made on the Mac (arm64 Darwin): there the line is exact, as registered (2-34 line 9). Another
            # machine moves the last digits (the PC gave 5.1e-9 at 280 K): there a stated bound, 1e-8 relative
            # (owner 12-14, «machine differences pass»), r2 B1 on a7d9d740
            import platform
            home = platform.system() == "Darwin" and platform.machine() == "arm64"
            for t, want in TODAY.items():
                got = self.base(wet(0.3, t))
                if home:
                    self.assertEqual(got, want)
                else:
                    self.assertLessEqual(abs(got / want - 1.0), 1e-8, (t, got, want))
        finally:
            sv.surface_start = real

    def test_line_9_control_an_invented_default_above_t_c(self):
        view = self.views(wet(0.3, 660.0))["ocean"]
        real = type(view).water_surface
        try:
            type(view).water_surface = lambda v, t: ("liquid", 22.064e6)
            self.assertNotIsInstance(self.start(wet(0.3, 660.0)), result.Refusal)
        finally:
            type(view).water_surface = real


class EveryViewClass(unittest.TestCase):
    """2-34 (01bdf2dd) set _hot_ids, and the 2-24 seam (65df35cf) _joined, only in RecordView.__init__, which
    AssemblageView and BasalView (and KView, CrustView under them) never run; the inherited lookups raised
    AttributeError on every silicate and crust solve. The control: drop the two class defaults, and both tests go red."""

    def test_every_recordview_subclass_has_the_defaults(self):
        import importlib
        import pkgutil
        import solver
        from solver import material_view as mv
        for m in pkgutil.iter_modules(solver.__path__):
            if not m.name.startswith("test"):
                importlib.import_module("solver." + m.name)

        def subs(c):
            for s in c.__subclasses__():
                yield s
                yield from subs(s)
        got = list(subs(mv.RecordView))
        self.assertGreaterEqual({c.__name__ for c in got}, {"AssemblageView", "BasalView", "KView", "CrustView"})
        for c in got:
            self.assertIsInstance(getattr(c, "_hot_ids", None), frozenset, c.__qualname__)
            self.assertIsInstance(getattr(c, "_joined", None), Mapping, c.__qualname__)

    def test_surface_start_and_field_lookup_on_the_record_route_views(self):
        from solver import from_v1
        from solver import material_view as mv, read_view
        seen = set()
        for name in ("earth", "venus"):
            body, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml")
            opt = context.Options(silicate_records=True)
            views = sv._views(body, registry=sv.registry_for(body, opt), silicate=True)
            for lid, v in views.items():
                if not isinstance(v, (mv.RecordView, read_view.ReadView)):
                    continue
                seen.add(type(v).__name__)
                got = sv.surface_start(body, v)                 # raised AttributeError before the fix
                self.assertIsNone(getattr(v, "water_surface", lambda _t: None)(body.surface.t_pot or 288.0), (name, lid))     # not water: no join
                want = body.surface.p_s if body.surface.p_s is not None else sv.surface_floor(body, v)
                self.assertEqual(got, (want, None), (name, lid))  # r2 B1: what it returns, not only that it returns
                if getattr(type(v), "_field_at", None) is mv.RecordView._field_at:
                    try:
                        v._field_at(1.0e9, 2000.0)
                    except AttributeError:
                        raise
                    except Exception:                       # a refusal or out-of-range is not this test's subject
                        pass
        self.assertGreaterEqual(seen, {"ReadView", "CrustView"})


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS") == "1", "slow tier: two passes of a lidded wet body")
class LidMeetsBoundary(unittest.TestCase):
    """registration-vi post-freeze note (directing (ii) 2026-12-17): a conductive ice lid whose own column meets a
    melting line ends with a stop that names it (curve, P, T, depth), not the generic «lid base not reached»; a thin
    lid still answers. Control: the mapping removed, the thick lid gives the generic stop again."""

    @staticmethod
    def lidded(depth_km):
        bd = wet(0.3, 280.0)
        ls = list(bd.layers)
        im = next(i for i, x in enumerate(ls) if x.role == "mantle")
        io = next(i for i, x in enumerate(ls) if x.role == "ocean")
        ls[im] = dataclasses.replace(ls[im], extent=b.Extent("mass_fraction", 0.675 * 0.7))
        ls[io] = dataclasses.replace(ls[io], extent=None)
        lid = b.Layer(id="ice", role="ice", material="h2o", thermal="conductive",
                      extent=b.Extent("depth_from_surface", depth_km * 1e3))
        sf = dataclasses.replace(bd.surface, t_s=250.0, t_pot=280.0)
        return dataclasses.replace(bd, layers=tuple(ls) + (lid,), surface=sf)

    def column(self, depth_km):
        bd = self.lidded(depth_km)
        got = sv._views(bd, R, registry=mr.load())
        views = got[0] if isinstance(got, tuple) else got
        return sv.inward(bd, views, R, context.Options())

    def test_a_thick_lid_meeting_vi_is_named_and_a_thin_one_answers(self):
        o = self.column(230.0)
        self.assertEqual(getattr(o, "kind", None), "lid_meets_boundary", repr(o)[:300])
        rec = o.record
        self.assertEqual((rec["layer_id"], rec["curve"]), ("ice", "melt:water1|VI"))
        self.assertAlmostEqual(rec["p"] / 1e9, 1.256, delta=0.01)
        self.assertAlmostEqual(rec["t"], 315.1, delta=0.5)
        self.assertTrue(0.0 < rec["depth_m"] < 230.0e3)
        ref = sv._to_refusal(o, "fixture.solve", None, "R", "wall")
        self.assertEqual(ref.id, "solve.lid_meets_boundary")
        thin = self.column(5.0)
        self.assertTrue(getattr(thin, "boundaries", None), repr(thin)[:300])     # no physics change: it still answers

    def test_the_first_guess_decides_neither_an_answer_nor_a_stop(self):
        """Board 2-53: a pass on a wrong first T_b that stops at a line is no answer. At 140 to 160 km the lid whose T_b is
        its own column's never meets water–VI; at 230 km it does, at one place, whatever density the first guess had."""
        from solver import lid, stepper as st
        real, got, stops = lid.lid_pass, [], []

        def kept(*a, **k):                               # the lid alone: the pass below it is not this test's
            got.append(real(*a, **k))
            return st.Stop("lid_only", {})
        for depth, t_b, guesses in ((140.0, 310.0618, (920.0, 3400.0)), (150.0, 312.5614, (920.0, 1100.0, 3400.0, 6000.0)),
                                    (160.0, 316.5482, (920.0, 3400.0)), (230.0, None, (920.0, 6000.0))):
            for guess in guesses:
                with self.subTest(depth=depth, guess=guess), mock.patch.object(lid, "RHO_GUESS", guess), \
                        mock.patch.object(lid, "weigh", lambda *a: None), mock.patch.object(lid, "lid_pass", kept):
                    self.column(depth)
                    if t_b is not None:
                        self.assertIsInstance(got[-1], lid.LidResult, repr(got[-1])[:300])
                        self.assertAlmostEqual(got[-1].trail[-1], t_b, delta=2e-4)
                        continue
                    self.assertEqual(getattr(got[-1], "kind", None), "lid_meets_boundary", repr(got[-1])[:300])
                    stops.append(got[-1].record["p"])
        self.assertLess(max(stops) / min(stops) - 1.0, 1e-3, stops)

    def test_control_without_the_mapping_the_stop_is_generic(self):
        from solver import lid, stepper as st
        generic = lambda res, layer_id, radius: st.Stop("lid_base_not_reached", {"layer_id": layer_id, "m": res.x})
        with mock.patch.object(lid, "_early_end", generic):
            o = self.column(230.0)
        self.assertEqual(getattr(o, "kind", None), "lid_base_not_reached", repr(o)[:300])


if __name__ == "__main__":
    unittest.main()
