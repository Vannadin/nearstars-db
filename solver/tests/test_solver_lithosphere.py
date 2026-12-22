# 자동 암석권 시험 — 누가 덮개를 받는지, 바다 밑 덮개의 이음·합·질량, 핵·지각 한계, 선언과 파생의 일치, 심은 오류 (등록 lid 77b2e963)
"""The automatic lithosphere, end to end on the legacy read (lid registration pc/ea-kernel/lid/registration.frozen.md, blob
77b2e963: A4–A8's shapes; the registered runs themselves are on records and on the PC). The law is test_lid_thickness.py's.

Run from the worktree root:  python -m unittest solver.tests.test_solver_lithosphere
"""
import copy
import dataclasses
import unittest
from unittest import mock

from solver import body as bd, context, crust_ground as cg, lid_thickness as lt, result, rhs, solve as sv
from solver import validate as vd

LEG = context.Options(sensitivity_dt=0.0)                 # the silicate on the legacy read, water on its record
DECL = {"grade": "declared", "source": "test", "note": "test"}


def dry(**inputs):
    return {"name": "dry", "kind": "planet",
            "inputs": {"mass_earth": 1.0, "potential_temperature": 1600.0, "surface_temperature_k": 293.0, **inputs},
            "layers": [{"id": "core", "role": "core", "material": "fe_prem", "extent": {"mass_fraction": 0.325}},
                       {"id": "mantle", "role": "mantle", "material": "silicate"}], "closure": {"kind": "R"}}


def wet(h=0.3, **inputs):
    d = dry(potential_temperature=293.0, **inputs)
    d["name"] = "wet"
    d["layers"][0]["extent"]["mass_fraction"] = 0.325 * (1.0 - h)
    d["layers"][1]["params"] = {"potential_temperature": 1600.0}
    d["layers"].append({"id": "ocean", "role": "ocean", "material": "h2o", "extent": {"mass_fraction": h}})
    return d


def crusted(km=24.4):
    d = dry()
    d["layers"].append({"id": "crust", "role": "crust", "material": "silicate",
                        "extent": {"depth_from_surface": {"value": km, **DECL}}})
    return d


def body(d):
    b = vd.validate(d, "x", vd.production_materials(vd.PRODUCTION))
    assert isinstance(b, bd.Body), b.text
    return b


def refused(d):
    b = vd.validate(d, "x", vd.production_materials(vd.PRODUCTION))
    assert isinstance(b, result.Refusal), type(b)
    return b


SOLVED = {}


def solved(key, make):
    if key not in SOLVED:
        b = body(make())
        SOLVED[key] = (b, sv.solve(b, LEG)[0])
    b, a = SOLVED[key]
    assert isinstance(a, result.Answer), getattr(a, "text", a)
    return b, a


def note(a):
    got = [n for n in a.notes if n.kind == "lithosphere"]
    assert len(got) == 1, got
    return got[0].fields


def q(a, key):
    got = [x.point for x in a.quantities if x.key == key]
    return got[0] if got else None


def one_pass(d, r, opt=LEG):
    b = body(d)
    vs = sv._views(b, r, sv.registry_for(b, opt), False)
    return b, vs, sv.inward(b, vs, r, opt, want_graze=False)


class WhoGetsALid(unittest.TestCase):
    """A6: one row per reason, by name."""

    def test_given(self):
        for name, d, want in (("dry", dry(), ["core", "mantle", "lithosphere"]),
                              ("wet", wet(), ["core", "mantle", "lithosphere", "ocean"]),
                              ("crust", crusted(), ["core", "mantle", "lithosphere", "crust"])):
            with self.subTest(name):
                b = body(d)
                self.assertEqual([l.id for l in b.layers], want)
                l, m = b.layers[2], b.layers[1]
                self.assertEqual((l.role, l.thermal, l.material, l.composition, dict(l.params)),
                                 ("lid", "conductive", m.material, m.composition, dict(m.params)))
                self.assertEqual(l.extent, bd.Extent("derived_thickness", derived=bd.DerivedLid("age_law")))
                self.assertIsNone(b.no_lid)
                self.assertIsNone(sv._not_yet(b))
        self.assertEqual(body(crusted()).layers[-1].thermal, "conductive")

    def test_the_age_and_regime_it_reads(self):
        d = dry(age_gyr=2.0, tectonic_regime={"value": "mobile", **DECL})
        self.assertEqual(body(d).layers[-1].extent.derived, bd.DerivedLid("age_law", 2.0, "mobile"))

    def test_not_given_and_why(self):
        jump = wet()
        del jump["layers"][1]["params"]
        jump["jumps"] = {"mantle/ocean": 1300.0}
        own = wet()
        del own["layers"][1]["params"]
        two = dry()
        two["layers"].insert(1, {"id": "low", "role": "mantle", "material": "silicate", "extent": {"mass_fraction": 0.1}})
        meas = dry(radius_earth={"value": 1.0, "grade": "measured", "source": "t", "counter_evidence_searched": "t"})
        meas["layers"][0].pop("extent")
        meas["closure"] = {"kind": "boundary_mass", "layer": "core"}
        no_ts, no_tp = dry(), dry()
        del no_ts["inputs"]["surface_temperature_k"], no_tp["inputs"]["potential_temperature"]
        for name, d, word in (("none", {**dry(), "lithosphere": {"source": "none"}}, "source none"),
                              ("measured", meas, "the radius is measured"), ("two", two, "more than one mantle"),
                              ("jump", jump, "temperature jump"), ("own", own, "mantle.params.potential_temperature"),
                              ("no T_s", no_ts, "surface_temperature_k"), ("no T_p", no_tp, "potential_temperature"),
                              ("hot surface", dry(surface_temperature_k=1600.0), "not colder"),
                              ("molten", dry(potential_temperature=1990.0), "liquidus"),
                              ("heat pipe", dry(tectonic_regime={"value": "heat_pipe", **DECL}), "heat_pipe")):
            with self.subTest(name):
                b = body(d)
                self.assertFalse(any(l.role == "lid" for l in b.layers))
                self.assertIn(word, b.no_lid)
                self.assertEqual([n for n in [sv.lithosphere_note(b, sv.PassOut(None, 1.0, (), 0.0, None))]][0].fields["why"], b.no_lid)

    def test_a_mantle_that_is_not_silicate(self):
        d = dry()
        d["layers"][1]["material"] = "fe_prem"
        b = vd.validate(d, "x", vd.production_materials(vd.PRODUCTION))
        if isinstance(b, bd.Body):
            self.assertIn("not a silicate mantle", b.no_lid)

    def test_transitional_is_read_as_stagnant_and_says_so(self):
        d = dry(tectonic_regime={"value": "transitional", **DECL})
        b, _vs, out = one_pass(d, 6.39e6)
        f = sv.lithosphere_note(b, out).fields
        self.assertEqual((f["regime"], f["regime_read_as"]), ("transitional", "stagnant"))
        self.assertGreater(f["thickness_m"], 4.0e5)

    def test_an_ice_shell_over_the_ocean_keeps_both_lids(self):
        d = wet()
        d["inputs"].update(surface_temperature_k=100.0, potential_temperature=275.0)
        d["layers"][1]["extent"] = {"mass_fraction": 0.7 - d["layers"][0]["extent"]["mass_fraction"]}
        d["layers"][2].pop("extent")
        d["layers"].append({"id": "ice", "role": "ice", "material": "h2o", "thermal": "conductive",
                            "extent": {"depth_from_surface": {"value": 10.0, **DECL}}})
        b, _vs, out = one_pass(d, 7.6e6)
        self.assertEqual([l.id for l in b.layers], ["core", "mantle", "lithosphere", "ocean", "ice"])
        self.assertIsNone(sv._not_yet(b))
        self.assertIsInstance(out, sv.PassOut, out)
        self.assertEqual(sorted(out.lids), ["ice", "lithosphere"])
        ice = out.lids["ice"]                       # its base would be liquid at 275 K, so it ends at the melting line (2-38)
        self.assertEqual((ice["source"], ice["ended"]["layer_id"]), ("declared", "ice"))
        self.assertTrue(9.0e3 < ice["r_top"] - ice["r_base"] < 1.0e4)
        self.assertEqual(sv.lithosphere_note(b, out).fields["base_boundary"], "mantle/lithosphere")

    def test_a_floor_as_hot_as_the_adiabat(self):
        """No lid in that pass, and the step is there for the solve to refuse by name (solve.start_below_upper)."""
        with mock.patch.object(sv, "_layer_t_pot", lambda b, l: 200.0 if l.id != "ocean" else b.surface.t_pot):
            b, _vs, out = one_pass(wet(), 7.6e6)
        if isinstance(out, sv.PassOut):
            self.assertEqual(out.lids, {})
            self.assertEqual([s[0] for s in out.starts], ["lithosphere"])
            self.assertIn("as hot as", sv.lithosphere_note(b, out).fields["why"])
        else:
            self.assertNotIn(out.kind, ("layer_order", "lid_input"))

    def test_refused_sources(self):
        r = refused({**dry(), "lithosphere": {"source": "history"}})
        self.assertEqual((r.id, r.evidence["source"]), ("input.lid_source_not_built", "history"))
        self.assertEqual(refused({**dry(), "lithosphere": {"source": "guess"}}).id, "input.not_in_vocabulary")
        self.assertEqual(refused({**dry(), "lithosphere": {}}).id, "input.missing_key")
        d = dry()
        d["layers"].append({"id": "lid", "role": "lid", "material": "silicate", "thermal": "conductive",
                            "extent": {"depth_from_surface": {"value": 100.0, **DECL}}})
        self.assertEqual([l.id for l in body(d).layers], ["core", "mantle", "lid"])
        self.assertEqual(refused({**d, "lithosphere": {"source": "none"}}).id, "input.cross_field")

    def test_the_lid_is_not_in_the_mass_accounting(self):
        d = dry()
        d["layers"][1]["extent"] = {"mass_fraction": 0.675}
        self.assertEqual(len(body(d).layers), 3)


class Dry(unittest.TestCase):
    def test_the_answer_names_it(self):
        b, a = solved("dry", dry)
        f = note(a)
        self.assertEqual((f["source"], f["base_boundary"], f["top_boundary"]), ("age_law", "mantle/lithosphere", None))
        self.assertEqual(f["thickness_m"], q(a, "lithosphere_thickness"))          # the same float
        base = next(x for x in a.boundaries if x.name == f["base_boundary"])
        self.assertEqual(q(a, "radius") - base.r, f["thickness_m"])
        self.assertIn("assumed", f["age"])
        self.assertIn("stagnant assumed", f["regime"])
        self.assertEqual(f["other_regime"], "mobile")
        self.assertGreater(f["other_regime_thickness_m"], 0.0)
        self.assertGreater(f["rigid_m"], 0.0)

    def test_the_printed_thickness_by_hand_is_the_same_body(self):
        """A4 first line's shape."""
        _b, a = solved("dry", dry)

        def hand():
            d = dry()
            d["layers"].append({"id": "lithosphere", "role": "lid", "material": "silicate", "thermal": "conductive",
                                "extent": {"depth_from_surface": {"value": q(a, "lithosphere_thickness") / 1e3, **DECL}}})
            return d
        _h, c = solved("hand", hand)
        self.assertLess(abs(q(c, "radius") / q(a, "radius") - 1.0), 1e-8)
        self.assertEqual(note(c)["source"], "declared")
        self.assertEqual(set(note(c)), {"source", "thickness_m", "base_boundary", "top_boundary"})

    def test_the_core_keeps_its_mass(self):
        """A6b: the lid's mass is the mantle's."""
        both = dry()
        both["layers"][1]["extent"] = {"mass_fraction": 0.675}
        rest = copy.deepcopy(both)
        del rest["layers"][0]["extent"]
        for d in (both, rest):
            b, _vs, out = one_pass(d, 6.39e6)
            self.assertIsInstance(out, sv.PassOut, out)
            cmb = next(x for x in out.boundaries if x[0] == "core/mantle")
            self.assertLess(abs(cmb[2] / b.mass - 0.325), 1e-9)

    def test_the_seam_takes_another_source(self):
        """A8: a source of its own name, with no edit in solve.py or lid.py."""
        b = body(dry())
        fixed = dataclasses.replace(b.layers[-1], extent=bd.Extent("derived_thickness", derived=bd.DerivedLid("fixed")))
        by_hand = dataclasses.replace(b.layers[-1], extent=bd.Extent("depth_from_surface", 3.0e5))
        r = []
        with mock.patch.object(lt, "SOURCES", {**lt.SOURCES, "fixed": lambda top: lt.Thickness(3.0e5, {})}):
            for l in (fixed, by_hand):
                a = sv.solve(dataclasses.replace(b, layers=(*b.layers[:-1], l)), LEG)[0]
                self.assertIsInstance(a, result.Answer, getattr(a, "text", a))
                r.append(q(a, "radius"))
        self.assertLess(abs(r[0] / r[1] - 1.0), 1e-8)

    def test_a_phase_line_on_the_curve_omits_the_sensitivity(self):
        """A line that the lid's adiabat meets at T_p + 10 K alone moves T_b by its latent heat: no d/dT_p, by name. Without
        the plant the same solve carries all three."""
        opt = dataclasses.replace(LEG, sensitivity_dt=10.0)
        b = body(dry())
        real = sv.rc.ReferenceColumn.start

        def planted(col, p):
            got = real(col, p)
            return got if col.t_pot == 1600.0 else dataclasses.replace(got, crossed=(*got.crossed, "phase:planted"))
        free = sv.solve(b, opt)[0]
        self.assertTrue(all(x.sensitivity is not None for x in free.quantities if x.key in sv.SENSITIVE_KEYS))
        with mock.patch.object(sv.rc.ReferenceColumn, "start", planted):
            a = sv.solve(b, opt)[0]
        self.assertTrue(all(x.sensitivity is None for x in a.quantities))
        n = next(n for n in a.notes if n.kind == "sensitivity_across_boundary_change")
        self.assertEqual(set(n.fields["at_plus"]) - set(n.fields["at"]), {"adiabat:mantle:phase:planted"})
        self.assertEqual(q(a, "radius"), q(free, "radius"))

    def test_a_phase_line_between_the_two_bases_changes_nothing(self):
        """The base moves with T_p. A line in that strip is the lid curve's at one temperature and the mantle's at the
        other: one adiabat crosses it both times. Crossed at one temperature alone, it differs."""
        from types import SimpleNamespace as N

        def got(on_curve, in_mantle):
            return N(boundaries=[("mantle/lithosphere",), ("core/mantle",)], events=[*in_mantle],
                     events_at=[("mantle", n, 0.0, ()) for n in in_mantle],
                     lids={"lithosphere": {"below": "mantle", "base": N(crossed=tuple(on_curve))}}, starts=[])
        self.assertEqual(sv._crossed_names(got(["a", "x"], ["b"])), sv._crossed_names(got(["a"], ["x", "b"])))
        self.assertNotEqual(sv._crossed_names(got(["a", "x"], ["b"])), sv._crossed_names(got(["a"], ["b"])))

    def test_the_same_without_a_lid_under_an_ocean(self):
        """Bulk water D2: the mantle's start temperature carries the latent heat of the curve above the floor."""
        _b, _vs, out = one_pass({**wet(), "lithosphere": {"source": "none"}}, 7.6e6)
        self.assertEqual([s[0] for s in out.starts], ["mantle"])
        base, s = sv._crossed_names(out), out.starts[0]
        more = dataclasses.replace(s[3], crossed=(*s[3].crossed, "phase:planted"))
        self.assertIn("adiabat:mantle:phase:planted", sv._crossed_names(dataclasses.replace(out, starts=[(*s[:3], more)])))
        self.assertNotIn("adiabat:mantle:phase:planted", base)

    def test_a_core_given_by_its_radius(self):
        """The scan tries radii inside the core: each is a named stop, and the solve answers."""
        d = dry()
        d["layers"][0]["extent"] = {"radius_from_centre": 3480.0}
        a = sv.solve(body(d), LEG)[0]
        self.assertIsInstance(a, sv.result.Answer, getattr(a, "text", ""))
        self.assertGreater(note(a)["thickness_m"], 4.0e5)
        _b, _vs, out = one_pass(d, 3.4e6)
        self.assertEqual(out.kind, "layer_order")

    def test_a_far_carried_guess_does_not_decide(self):
        """A3b's plant."""
        b, vs, out = one_pass(dry(), 6.39e6)
        l = b.layers[-1]
        for dp in (1.0, 4.0e10):
            token = sv._COLUMNS.set({("lid_guess", l.id, 1600.0): (6.39e6, 4.6e5, dp)})
            try:
                got = sv.inward(b, vs, 6.39e6, LEG, want_graze=False)
            finally:
                sv._COLUMNS.reset(token)
            self.assertIsInstance(got, sv.PassOut, got)
            self.assertLess(abs(got.lids[l.id]["r_base"] - out.lids[l.id]["r_base"]), 1.0)
            self.assertLess(abs(got.F - out.F), 1e-7)


class CurvePerView(unittest.TestCase):
    def test_a_changed_view_gets_its_own_curve(self):
        """55's plant: on an R closure, whose views never move, a view with dT/dP doubled must not get the old curve. The
        same view does, and a density factor's trials share one."""
        import copy
        b = body(dry())
        v = sv._views(b, 6.38e6, sv.registry_for(b, LEG), False)["mantle"]
        w, real = copy.copy(v), v.state

        def doubled(p, t, ph=None):
            got = real(p, t, ph)
            return got if isinstance(got, sv.st.Stop) else (got[0], 2.0 * got[1], *got[2:])
        w.state = doubled
        m = b.layers[1]
        token = sv._COLUMNS.set({})
        try:
            a, again, c = (sv._column(b, m, x, None, 0.0, LEG) for x in (v, v, w))
            self.assertIs(a, again)
            self.assertIsNot(a, c)
            self.assertGreater(c.start(5.0e9).t - a.start(5.0e9).t, 50.0)
            k = dataclasses.replace(b, closure=dataclasses.replace(b.closure, kind="composition", layer="mantle",
                                                                   name=sv.DENSITY_FACTOR))
            self.assertIs(sv._column(k, m, v, 1.1, 0.0, LEG), c)
        finally:
            sv._COLUMNS.reset(token)


class UnderAnOcean(unittest.TestCase):
    R = 7.6e6

    def setUp(self):
        if not hasattr(UnderAnOcean, "kept"):
            UnderAnOcean.kept = one_pass(wet(), self.R)
        self.b, self.vs, self.out = UnderAnOcean.kept
        self.assertIsInstance(self.out, sv.PassOut, self.out)
        self.lid_id = "lithosphere"
        self.d = self.out.lids[self.lid_id]
        self.floor = next(x for x in self.out.boundaries if x[0] == "lithosphere/ocean")
        self.base = next(x for x in self.out.boundaries if x[0] == "mantle/lithosphere")

    def test_it_joins_the_ocean_in_r_m_p_and_t(self):
        m, y, _k = self.out.profiles[self.lid_id][0]
        me, ye, _k = self.out.profiles["ocean"][-1]
        self.assertEqual((m, y[0], y[1], y[3]), (me, ye[0], ye[1], ye[3]))
        self.assertEqual(self.floor[5], self.floor[6])                 # no step at the floor
        self.assertLess(abs(self.floor[2] / self.b.mass - 0.7), 1e-9)

    def test_its_base_is_on_the_mantles_adiabat(self):
        col = sv._column(self.b, self.b.layers[1], self.vs["mantle"], None, self.out.profiles["ocean"][0][1][1], LEG)
        self.assertLess(abs(col.start(self.base[4]).t - self.base[6]), 1e-3)
        self.assertEqual(self.out.profiles["mantle"][0][1][3], self.base[6])

    def test_the_law_by_hand_at_the_floor(self):
        col = sv._column(self.b, self.b.layers[1], self.vs["mantle"], None, self.out.profiles["ocean"][0][1][1], LEG)
        _n, _k, m, r, p, t, _t = self.floor
        want = lt.stagnant(lt.RockTop(r, rhs.G * m / r ** 2, t, col.start(p).t, 1600.0), lt.DEFAULT_AGE_GYR)
        self.assertLess(abs((r - self.base[3]) / want - 1.0), 1e-6)

    def test_the_sums_run_through(self):
        """The inertia equals the sum over the profiles' own nodes (trapezoid on m)."""
        total = 0.0
        for path in self.out.profiles.values():
            for (m0, y0, _a), (m1, y1, _b) in zip(path, path[1:]):
                total += (m0 - m1) * (2.0 / 3.0) * (y0[0] ** 2 + y1[0] ** 2 + (y0[0] + y1[0]) ** 2) / 6.0
        self.assertLess(abs(self.out.y[4] / total - 1.0), 2e-3)

    def test_plant_the_surfaces_t_pot(self):
        """The mantle's own T_p, not the ocean's: with the ocean's the lid would not exist."""
        with mock.patch.object(sv, "_layer_t_pot", lambda b, l: b.surface.t_pot):
            _b, _v, out = one_pass(wet(), self.R)
        r = None if isinstance(out, sv.st.Stop) else next((x[3] for x in out.boundaries if x[0] == "mantle/lithosphere"), None)
        self.assertTrue(r is None or abs(r - self.base[3]) > 1e4)

    def test_the_note_has_an_ocean_line(self):
        f = sv.lithosphere_note(self.b, self.out).fields
        self.assertEqual((f["top_boundary"], f["base_boundary"]), ("lithosphere/ocean", "mantle/lithosphere"))
        self.assertIn("floor", f["ocean"])
        self.assertEqual(f["thickness_m"], self.floor[3] - self.base[3])


class Limits(unittest.TestCase):
    def small(self, t_p=1200.0):
        """A cold rock of about 800 km with a small core: the law's lid is as deep as the mantle (A6a)."""
        d = dry(mass_earth=0.0013, potential_temperature=t_p, surface_temperature_k=100.0)
        d["layers"][0]["extent"]["mass_fraction"] = 0.04
        return d

    def test_one_per_cent_of_the_mantle_is_left(self):
        b, _vs, out = one_pass(self.small(), 8.2e5)
        self.assertIsInstance(out, sv.PassOut, out)
        d = out.lids["lithosphere"]
        self.assertTrue(d["capped"])
        f = sv.lithosphere_note(b, out).fields
        self.assertNotIn("rigid_m", f)                  # the law's rigid part is thicker than this lid
        self.assertIn("mantle's mass", f["limited_by"])
        base = next(x for x in out.boundaries if x[0] == "mantle/lithosphere")
        core = next(x for x in out.boundaries if x[0] == "core/mantle")
        self.assertLess(abs(core[2] / b.mass - 0.04), 1e-9)
        self.assertLess(abs((base[2] - core[2]) / (b.mass - core[2]) - 0.01), 1e-4)
        f = sv.lithosphere_note(b, out).fields
        self.assertIn("reaches the core", f["limited_by"])
        self.assertGreater(f["law_thickness_m"], f["thickness_m"])

    def left(self):
        b, _vs, out = one_pass(self.small(), 8.2e5)
        self.assertIsInstance(out, sv.PassOut, out)
        core, base = (next(x for x in out.boundaries if x[0] == n) for n in ("core/mantle", "mantle/lithosphere"))
        gap = out.profiles["lithosphere"][-1][1][3] - out.profiles["mantle"][0][1][3]
        return (base[2] - core[2]) / (b.mass - core[2]), abs(gap)

    def test_the_cap_closes_in_mass_and_temperature(self):
        """The conductive profile meets T_b at the radius the pass ended at, so r_b converged with T_b: within three times the
        fixed point's own tolerance, lid_t_tol · T_b."""
        frac, gap = self.left()
        self.assertLess(abs(frac - 0.01), 1e-6)
        self.assertLess(gap, 3.0 * LEG.lid_t_tol * 1700.0)

    def test_crust_ground_refuses_a_derived_lid(self):
        with self.assertRaises(cg.Refused) as e:
            cg.refuse_derived_lid(body(crusted()))
        self.assertEqual(e.exception.rid, "crust_ground.derived_lid")
        cg.refuse_derived_lid(body({**crusted(), "lithosphere": {"source": "none"}}))

    def test_a_crust_thicker_than_the_lid(self):
        d = crusted(80.0)
        d["inputs"]["tectonic_regime"] = {"value": "mobile", **DECL}
        b, _vs, out = one_pass(d, 6.39e6)
        self.assertIsInstance(out, sv.PassOut, out)
        f = sv.lithosphere_note(b, out).fields
        self.assertLess(abs(f["thickness_m"] - 1.01 * 8.0e4), 1e-3)
        self.assertIn("the crust", f["limited_by"])
        self.assertLess(f["law_thickness_m"], 8.0e4)

    def test_a_crust_that_reaches_the_core_refuses_by_name(self):
        d = crusted(790.0)
        d["inputs"]["mass_earth"] = 0.0013
        d["layers"][0]["extent"]["mass_fraction"] = 0.04
        _b, _vs, out = one_pass(d, 8.2e5)
        self.assertIsInstance(out, sv.st.Stop)
        self.assertEqual(out.kind, "crust_reaches_core")
        self.assertEqual(sv._to_refusal(out, "x", 8.2e5, "R", "accepted").id, "solve.crust_reaches_core")


if __name__ == "__main__":
    unittest.main()
