# 자동 암석권 시험 — 누가 덮개를 받는지, 바다 밑 덮개의 이음·합·질량, 핵·지각 한계, 선언과 파생의 일치, 심은 오류 (등록 lid 77b2e963)
"""The automatic lithosphere, end to end on the legacy read (lid registration pc/ea-kernel/lid/registration.frozen.md, blob
77b2e963: A4–A8's shapes; the registered runs themselves are on records and on the PC). The law is test_lid_thickness.py's.

Run from the worktree root:  python -m unittest solver.tests.test_solver_lithosphere
"""
import copy
import dataclasses
import types
import unittest
from unittest import mock

from solver import body as bd, context, crust_ground as cg, from_v1, legacy_materials as lm, lid, lid_thickness as lt
from solver import reference_column as rc, result, rhs, solve as sv, stepper as st, validate as vd
from solver.tests._mutants import variant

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
    vs = sv._views(b, r, sv.registry_for(b, opt), opt.silicate_records)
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
        """A3b's plant; the last guess lies past the column's end, so only the second try, from the hydrostatic guess, answers."""
        b, vs, out = one_pass(dry(), 6.39e6)
        l = b.layers[-1]
        for dp in (1.0, 4.0e10, 1.0e14):
            used = []
            with mock.patch.object(sv.lid, "weigh", lambda *a: used.append(dp) or dp):
                got = sv.inward(b, vs, 6.39e6, LEG, want_graze=False)
            self.assertEqual(used, [dp])
            self.assertIsInstance(got, sv.PassOut, got)
            self.assertLess(abs(got.lids[l.id]["r_base"] - out.lids[l.id]["r_base"]), 1.0)
            self.assertLess(abs(got.F - out.F), 1e-7)


class NothingInherited(unittest.TestCase):
    """Board 2-73: a pass gives one result whatever ran before it."""

    @staticmethod
    def whole(g):
        return (g.kind, repr(g.record)) if isinstance(g, st.Stop) else (g.F.hex(), repr((g.y, g.profiles, sorted(g.counters.items()))))

    def after_six_histories(self, b, vs, x, opt):
        seen = set()
        for before in ((), (x,), (x, x), (x * (1.0 + 1e-9),), (x * (1.0 - 1e-7),), (x * 1.001,)):
            token = sv._COLUMNS.set({})
            try:
                for z in before:
                    sv.inward(b, vs, z, opt, want_graze=False)
                seen.add(self.whole(sv.inward(b, vs, x, opt, want_graze=False)))
            finally:
                sv._COLUMNS.reset(token)
        return seen

    def test_one_radius_one_result_after_six_histories(self):
        for make, x in ((dry, 6.39e6), (wet, 7.6e6)):
            with self.subTest(make.__name__):
                b, vs, _out = one_pass(make(), x)
                self.assertEqual(len(self.after_six_histories(b, vs, x, LEG)), 1)

    def test_control_either_half_put_back_is_red(self):
        b, vs, _out = one_pass(dry(), 6.39e6)
        real, last = sv.lid.lid_pass, []

        def carried(*a, **k):
            got = real(*a, **k)
            if not isinstance(got, st.Stop):
                last[:] = [got.y[1] - a[4]]
            return got
        with mock.patch.object(sv.lid, "lid_pass", carried), \
                mock.patch.object(sv.lid, "weigh", lambda *a: last[0] if last else None):
            self.assertGreater(len(self.after_six_histories(b, vs, 6.39e6, LEG)), 1)

        def kept(self, p):                                               # every start's run stays, as before the board
            self._from(p, len(self.checks), keep=True)
            return len(self.checks)
        b, vs, _out = one_pass(wet(), 7.6e6)
        with mock.patch.object(rc.ReferenceColumn, "_known", kept):
            self.assertGreater(len(self.after_six_histories(b, vs, 7.6e6, LEG)), 1)

    def test_a_start_depends_on_its_pressure_alone(self):
        """In any order, at a rung, between two and past the deepest one asked for; and past the last one that can be reached."""
        b, vs, _out = one_pass(dry(), 6.39e6)
        make = lambda: rc.plain("mantle", vs["mantle"], 0.0, 1600.0, b.mass, rhs.PassOptions())
        ps = [3.0e8, 1.0e9, 2.4e9, 3.0e9, 1.31e10, 1.3e10, 2.41e10, 1.44e11, 1.7e11, 3.0e12]     # board 2-76: three past the even rungs
        want = {p: make().start(p) for p in ps}                          # each on a column of its own
        for order in (ps, ps[::-1], ps[3:] + ps[:3], ps + ps):
            col = make()
            for p in order:
                self.assertEqual(col.start(p), want[p], (p, order))
        self.assertEqual(col.depths[127:131], [1.27e11, 1.28e11, 1.44e11, 1.62e11])

        def kept(self, p):                                               # control: the walk goes to the pressure asked for
            self._from(p, len(self.checks), keep=True)
            return len(self.checks)
        with mock.patch.object(rc.ReferenceColumn, "_known", kept):
            col = make()
            self.assertTrue([p for p in ps if col.start(p) != want[p] and p > 1.28e11])
        far = make()
        real = far._watched

        def wall(m0, y0, p):                                             # the column cannot be walked past 5.5 GPa
            return (types.SimpleNamespace(stop=st.Stop("planted", {}), event=None, y=y0, path=((m0, y0, None),), events=(),
                                          coexist=()), {}) if p > 5.5e9 else real(m0, y0, p)
        far._watched = wall
        first = far.start(2.0e10)
        self.assertEqual((first.kind, first.record["inner"]), ("reference_column", "planted"))
        self.assertEqual(far.top_rung, 5)
        self.assertEqual((far.start(2.0e10), far.start(5.2e9)), (first, make().start(5.2e9)))

    def test_the_far_rungs_keep_a_direct_law_solve_cheap(self):
        """Board 2-76 (note 3, R1): the search for the radius asks the column at 13,739 GPa. Counted in runs, 551 when written; the
        number follows the search's last digits by a few per cent. Control: even rungs all the way make about 13,900."""
        b, real, n = from_v1.load_v1("engine/bodies/earth.yaml")[0], rc.ReferenceColumn._from, []

        def counted(self, *a, **k):
            n.append(1)
            return real(self, *a, **k)

        def runs():
            n.clear()
            self.assertIsInstance(sv.solve(b, context.Options(sensitivity_dt=0.0))[0], result.Answer)
            return len(n)
        with mock.patch.object(rc.ReferenceColumn, "_from", counted):
            self.assertLessEqual(runs(), 700)
            with mock.patch.object(rc, "EVEN_RUNGS", 10 ** 6):
                self.assertGreater(runs(), 10000)

    def test_the_engines_iteration_starts_are_put_back_before_a_pass(self):
        import fermi
        import water_hot
        b, vs, _out = one_pass(dry(), 6.39e6)
        water_hot._LAST_DENSITY, fermi._LAST_INVERSE = (1.0, 2.0, 3.0), (4.0, 5.0)
        sv.inward(b, vs, 6.39e6, LEG, want_graze=False)
        self.assertEqual((water_hot._LAST_DENSITY, fermi._LAST_INVERSE), ((0.0, 0.0, 0.0), (0.0, 0.0)))
        got = []
        for before in ((), ((2.0e10, 3000.0),), ((2.1e10, 3010.0), (1.9e10, 2990.0))):
            for p, t in before:
                water_hot.density(p, t)
            sv._reset_starts()
            got.append(water_hot.density(2.0e10, 3010.0).hex())
        self.assertEqual(len(set(got)), 1, got)

    def test_the_weighed_guess_is_only_a_guess(self):
        """The repeats end by their own test: a guess 10 % off takes more of them and gives the same base."""
        b, vs, out = one_pass(dry(), 6.39e6)
        l, real, weigh, trails = b.layers[-1], sv.lid.lid_pass, sv.lid.weigh, []

        def kept(*a, **k):
            trails.append(real(*a, **k))
            return trails[-1]
        for guess in (weigh, lambda *a: 1.1 * weigh(*a), lambda *a: 0.9 * weigh(*a), lambda *a: None):
            with mock.patch.object(sv.lid, "weigh", guess), mock.patch.object(sv.lid, "lid_pass", kept):
                sv.inward(b, vs, 6.39e6, LEG, want_graze=False)
        n = [len(r.trail) for r in trails]
        self.assertTrue(all(k > n[0] for k in n[1:]), n)
        for r in trails:
            self.assertLessEqual(abs(r.trail[-1] - r.trail[-2]), LEG.lid_t_tol * r.t_b)
            self.assertLess(abs(r.t_b / trails[0].t_b - 1.0), LEG.lid_t_tol)

    def test_a_density_that_cannot_be_read_gives_no_guess_and_no_refusal(self):
        b, vs, _out = one_pass(dry(), 6.39e6)
        view, seen = vs["mantle"], []

        class Blind:
            def __getattr__(self, k): return getattr(view, k)
            def state(self, *a): seen.append(a); return st.Stop("planted", {})
        weigh = sv.lid.weigh
        with mock.patch.object(sv.lid, "weigh", lambda v, *a: self.assertIsNone(weigh(Blind(), *a))):
            got = sv.inward(b, vs, 6.39e6, LEG, want_graze=False)
        self.assertTrue(seen)
        self.assertIsInstance(got, sv.PassOut, got)


class WhatEachRunReads(unittest.TestCase):
    """Board 2-87: every run of a pass hands the stepper the components its reads use: the lid P and its own T, the layers and the
    reference column P and T_ad. The search for the lid's base has the lid's own options."""

    def test_the_arguments_by_right_hand_side(self):
        seen, bases, run, end = {}, [], st.run, lid._solid_end

        def spy(f, x0, y0, x1, opt, *a, **k):
            seen.setdefault(f.__qualname__.split(".")[0], set()).add(opt.read_args)
            return run(f, x0, y0, x1, opt, *a, **k)

        def base(view, res, a, b, radius, r_b, r_scale, sopt, *more):
            bases.append(sopt.read_args)
            return end(view, res, a, b, radius, r_b, r_scale, sopt, *more)
        b = body(dry())
        with mock.patch.object(st, "run", spy), mock.patch.object(lid, "_solid_end", base):
            sv.inward(b, sv._views(b, 6.39e6, None, False), 6.39e6, LEG, want_graze=False)
        self.assertEqual(seen, {"_lid_rhs": {rhs.READ_CONDUCTIVE}, "make_rhs": {rhs.READ_ADIABATIC}, "ReferenceColumn": {rhs.READ_ADIABATIC}})
        self.assertTrue(bases and set(bases) == {rhs.READ_CONDUCTIVE}, bases)


class AlongTheLid(unittest.TestCase):
    @staticmethod
    def earths_column():
        from solver import material_registry as mr, run_oracle as ro
        opt, reg = context.Options(sensitivity_dt=0.0, materials="registry", silicate_records=True), mr.load()
        b = ro.load_body("engine/bodies/earth.yaml", reg, True)
        view = sv._views(b, float(b.radius.value), reg, True)["mantle"]
        return sv._column(b, next(l for l in b.layers if l.id == "mantle"), view, None, 1.0e5, opt)

    def test_a_start_at_a_checkpoint_on_the_light_read(self):
        """Bulk water, post-freeze note 8: walked to from its rung, a start gives the checkpoint's T to the column's own error."""
        col = self.earths_column()
        col.start(4.5e9)
        nodes = col.checks[1:]                     # every one: 40 since board 2-75 (170 before, most of them beside edges)
        self.assertGreater(len(nodes), 30)
        for p, _m, y, _n, _k in nodes:
            self.assertAlmostEqual(col.start(p).t, y[3], delta=1e-3)

    def test_the_adiabat_between_the_columns_nodes(self):
        """Board 2-73 rule 5, on the shipped Earth's mantle: in the middle of every cell within 1 mK of the column walked to that
        pressure, and nowhere worse than a line by more than that. Red without the landed nodes (their slope belongs to the
        deeper side only), and with a line. How far off the walk is without them hangs on where its nodes fall, so the control is
        the largest over five walks, their pressure scale moved by up to 3e-10; every other bar holds for each."""
        forgotten = []
        for e in (0.0, 1e-11, -3e-11, 1e-10, -3e-10):
            with self.subTest(moved=e), mock.patch.object(rc, "P_PER_MASS", rc.P_PER_MASS * (1.0 + e)):
                forgotten.append(self.between_the_nodes())
        self.assertEqual(len(forgotten), 5)
        self.assertGreater(max(forgotten), 1e-3, forgotten)

    def between_the_nodes(self):
        """One walk: the bars of rule 5, and how far off it is without the landed nodes (K)."""
        col = self.earths_column()
        base = col.start(4.5e9)
        cells = [(u[1], v[1]) for u, v in zip(base.path, base.path[1:]) if v[1][1] > u[1][1] * (1.0 + 1e-6)]
        now = forgotten = line = 0.0
        for y0, y1 in cells:
            p = 0.5 * (y0[1] + y1[1])
            t = col.start(p).t
            here = abs(lid._along(base)(p) - t)
            straight = abs(0.5 * (y0[3] + y1[3]) - t)
            self.assertLess(here, straight + 1e-3)
            line, now = max(line, straight), max(now, here)
            forgotten = max(forgotten, abs(lid._along(dataclasses.replace(base, landed=()))(p) - t))
        self.assertGreater(len(cells), 50)
        self.assertLess(now, 1e-3)
        self.assertGreater(line, 1e-2)
        return forgotten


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


class RepeatLimit(unittest.TestCase):
    """Lid note 4: a trial radius may repeat its lid 24 times. A lid held back by the 1 % cap needs more than 8."""
    def trial(self, r, mass_earth=0.0002, **options):
        d = ColdTop.rock(100.0, mass_earth=mass_earth, potential_temperature=1600.0)
        d["layers"][0]["extent"]["mass_fraction"] = 0.02
        b, opt = body(d), context.Options(sensitivity_dt=0.0, silicate_records=True, **options)
        return sv.inward(b, sv._views(b, r, sv.registry_for(b, opt), True), r, opt, want_graze=False)

    def test_a_capped_lid_settles_at_the_default_and_not_at_8(self):
        self.assertIsInstance(self.trial(4.4e5), sv.PassOut)               # 16 repeats
        got = self.trial(4.4e5, lid_iters=8)
        self.assertEqual((got.kind, got.record["iters"]), ("lid_unconverged", 8))

    def test_24_is_not_a_guarantee(self):
        """35 to 45 repeats, near where the cap sets in. The body is a little heavier than the others here: at 0.0002 Earth masses
        every radius tried with 25 to 64 repeats meets an edge of the read just above its end, where the last digits decide between
        going on and an h_min stop (board 2-75)."""
        got = self.trial(460695.0, 0.00023)
        self.assertEqual((got.kind, got.record["iters"]), ("lid_unconverged", 24))
        self.assertIsInstance(self.trial(460695.0, 0.00023, lid_iters=64), sv.PassOut)


class ScanAndLidStops(unittest.TestCase):
    """2-51 on this branch's own stops: a scan that a lid stop ends answers with its note or refuses in a true direction, and
    the direction is read from the last good node alone."""

    @staticmethod
    def small(**options):
        d = ColdTop.rock(100.0, mass_earth=0.0002, potential_temperature=1600.0)
        d["layers"][0]["extent"]["mass_fraction"] = 0.01
        return sv.solve(body(d), context.Options(sensitivity_dt=0.0, silicate_records=True, **options))[0]

    def test_a_scan_ended_by_lid_stops(self):
        """Radii solve on both sides of the stretch that the lid refuses, so F gives the direction and no scan_sides is due:
        the refusal is the lid's own, at a radius of the stretch that holds the true one."""
        true, asked, ask = q(self.small(), "radius"), [], sv._trial_side

        def spy(b, views, x, stop):
            asked.append((x, ask(b, views, x, stop)))
            return asked[-1][1]
        with mock.patch.object(sv, "_trial_side", spy):
            got = self.small(lid_iters=8)
        self.assertEqual([a for a in asked if a[1] == ("low" if a[0] > true else "high")], [], true)
        if isinstance(got, result.Answer):
            self.assertAlmostEqual(q(got, "radius") / true, 1.0, delta=1e-6)
            return
        self.assertEqual(got.id, "solve.lid_unconverged", got.text)
        solved = [(row[0], row[1]) for row in got.evidence["scan"] if row[1] is not None]
        lo, hi = max(t for t in solved if t[0] < true), min(t for t in solved if t[0] > true)
        self.assertLess(lo[1] * hi[1], 0.0, (lo, hi))
        self.assertTrue(lo[0] < got.evidence["x"] < hi[0], (lo, got.evidence["x"], hi))
        self.assertNotIn("scan_sides", got.evidence)

    def test_the_direction_reads_the_last_good_node_only(self):
        from solver import stepper
        plant = lambda *a, **k: stepper.Stop("reference_column", {"layer_id": "mantle", "p_floor": 1.0, "p": 1.0, "t": 1.0,
                                                                   "inner": "planted", "why": "planted"})
        cases = []
        d = ColdTop.rock(100.0, mass_earth=0.0002, potential_temperature=1600.0)
        d["layers"][0]["extent"]["mass_fraction"] = 0.02
        cases.append(("lid_unconverged", one_pass(d, 4.4e5, context.Options(sensitivity_dt=0.0, silicate_records=True, lid_iters=8)), 4.4e5))
        d = crusted(790.0)
        d["inputs"]["mass_earth"] = 0.0013
        d["layers"][0]["extent"]["mass_fraction"] = 0.04
        cases.append(("crust_reaches_core", one_pass(d, 8.2e5), 8.2e5))
        with mock.patch.object(rc.ReferenceColumn, "start", plant):
            cases.append(("reference_column", one_pass(wet(), 7.4e6), 7.4e6))
        for kind, (b, vs, stop), r in cases:
            self.assertEqual(stop.kind, kind)
            self.assertEqual(set("mrPT") - set(stop.state or {}), set(), kind)
            other = st.Stop("planted", None, stop.state)
            self.assertEqual(sv._trial_side(b, vs, r, stop), sv._trial_side(b, vs, r, other), kind)
            self.assertIsNone(sv._trial_side(b, vs, r, st.Stop(kind, stop.record)), kind)


class MeltOnTheColumn(unittest.TestCase):
    """Lid note 5: melt read on the reference column is stated, and the near-miss check starts at the rock's top."""
    VIEW = types.SimpleNamespace(melt_variant="peridotitic", p_stop=0.0,
                                 onset_curves=lambda p, t: lm.silicate_solidus_onset(p, t, "peridotitic"))

    def path(self, off):
        """An adiabat of 1773 K at the surface that lands on the solidus at 2 GPa, `off` (relative) beside it."""
        sol = lambda p: lm.silicate_solidus_onset(p, 1.0, "peridotitic")[0][1]
        ts = [(0.0, 1773.0), (1.0e9, sol(1.0e9) + 30.0), (2.0e9, sol(2.0e9) * (1.0 + off)), (3.0e9, sol(3.0e9) - 60.0)]
        return [(0.0, (1.0, p, t, t, 0.0, 0.0), None) for p, t in ts]

    def test_the_range_ends_on_the_landed_onset_whichever_side_it_fell(self):
        for off in (-1e-13, 0.0, 1e-13):
            got = rc.melt(self.VIEW, self.path(off), 3.0e9)
            self.assertEqual(got["intervals"], ((0.0, 2.0e9),), off)      # P = 0 counts: the curve is read at 1 bar there
            self.assertTrue(0.0 < got["phi_max"] < 1.0 and got["above_solidus_k"] > 100.0, got)
        with mock.patch.object(rc, "ON_CURVE", 0.0):                       # plant: the bare sign test
            self.assertEqual(rc.melt(self.VIEW, self.path(-1e-13), 3.0e9)["intervals"], ((0.0, 1.0e9),))

    def test_a_range_begins_on_the_landed_onset_too(self):
        sol = lambda p: lm.silicate_solidus_onset(p, 1.0, "peridotitic")[0][1]
        for off in (-1e-13, 0.0, 1e-13):
            ts = [(1.0e9, sol(1.0e9) - 40.0), (2.0e9, sol(2.0e9) * (1.0 + off)), (3.0e9, sol(3.0e9) + 20.0), (4.0e9, sol(4.0e9) + 5.0)]
            path = [(0.0, (1.0, p, t, t, 0.0, 0.0), None) for p, t in ts]
            self.assertEqual(rc.melt(self.VIEW, path, 4.0e9)["intervals"], ((2.0e9, 4.0e9),), off)

    def test_a_legacy_mixture_names_its_silicate_part(self):
        water = types.SimpleNamespace(phase_at=lambda p: types.SimpleNamespace(melt="water"))
        rock = types.SimpleNamespace(phase_at=lambda p: types.SimpleNamespace(melt="silicate", melt_variant="chondritic"))
        mix = types.SimpleNamespace(parts=((water, 0.2), (rock, 0.8)),
                                    onset_curves=lambda p, t: lm.silicate_solidus_onset(p, t, "chondritic"))
        g, phi = rc._melt_at(types.SimpleNamespace(mat=mix), 1.0e9, 2000.0)
        self.assertGreater(g, 0.0)
        self.assertEqual(phi, lm.silicate_melt_phi(1.0e9, 2000.0, "chondritic"))

    def test_it_is_cut_at_the_layers_start(self):
        self.assertEqual(rc.melt(self.VIEW, self.path(0.0), 1.5e9)["intervals"], ((0.0, 1.5e9),))

    def test_a_touch_or_another_curve_is_none(self):
        self.assertIsNone(rc.melt(self.VIEW, self.path(0.0)[2:], 3.0e9))
        other = types.SimpleNamespace(onset_curves=lambda p, t: [("fluid-ice", 300.0)], p_stop=0.0)
        self.assertIsNone(rc.melt(other, self.path(0.0), 3.0e9))
        self.assertIsNone(rc.melt(types.SimpleNamespace(), self.path(0.0), 3.0e9))

    def test_a_warm_mantle_says_so_and_a_cool_one_does_not(self):
        for d, layer in ((dry(potential_temperature=1773.0), "lithosphere"), (dry(), None),
                         ({**wet(), "lithosphere": {"source": "none"}}, None)):
            if d["name"] == "wet":
                d["layers"][1]["params"]["potential_temperature"], layer = 1773.0, "mantle"
            _b, vs, out = one_pass(d, 6.45e6 if d["name"] == "dry" else 7.6e6)
            self.assertIsInstance(out, sv.PassOut, out)
            got = sv.column_melt_notes(out, vs)
            self.assertEqual([n.fields["layer"] for n in got], [] if layer is None else [layer])
            for n in got:
                (lo, hi), = n.fields["intervals"]
                self.assertEqual(lo, 2317.669544124445 if d["name"] == "wet" else 0.0)      # the surface pressure: water's own
                self.assertTrue(0.0 < hi <= n.fields["p_start"], n.fields)

    def nodes(self, lid_pass):
        """The pressures the graze monitor sees in one pass of the ocean body, and the rock's top."""
        seen, wiring = [], sv._lid_wiring

        def wired(*a, **k):
            return {**wiring(*a, **k), "monitor": lambda: _Seen(seen)}
        b = body(wet())
        vs = sv._views(b, 7.6e6, sv.registry_for(b, LEG), False)
        with mock.patch.object(sv, "_lid_wiring", wired), mock.patch.object(lid, "lid_pass", lid_pass):
            out = sv.inward(b, vs, 7.6e6, LEG)
        self.assertIsInstance(out, sv.PassOut, out)
        return seen, out.lids["lithosphere"]

    def test_the_near_miss_check_starts_at_the_rocks_top(self):
        seen, d = self.nodes(variant(lid.lid_pass))
        self.assertGreater(d["p_top"], 1.0e10)
        self.assertTrue(seen and min(seen) >= d["p_top"] and max(seen) <= d["p_base"] * (1.0 + 1e-9), (d["p_top"], seen[:3]))
        seen, d = self.nodes(variant(lid.lid_pass, "if p_s <= y[1] <= y_b[1]:", "if y[1] <= y_b[1]:"))
        self.assertLess(min(seen), d["p_top"])                             # the plant: water pressures


class _Seen:
    """A graze monitor that only writes down the pressures it is given."""
    best, mat, t_index = None, None, 3

    def __init__(self, seen):
        self.seen = seen

    def __call__(self, m, y):
        self.seen.append(y[1])


class ColdTop(unittest.TestCase):
    """Post-freeze note 3 (board 2-52): a conductive layer colder than its record's first T row is read at that row, and the
    result says where. Single passes of a rock of about 860 km on the records tables."""

    @staticmethod
    def rock(t_s, *more, **inputs):
        d = dry(**{"mass_earth": 0.0015, "potential_temperature": 1400.0, "surface_temperature_k": t_s, **inputs})
        d["layers"][0]["extent"]["mass_fraction"] = 0.04
        d["layers"] += more
        return d

    def go(self, d, records=True):
        b, _vs, out = one_pass(d, 8.62e5, context.Options(sensitivity_dt=0.0, silicate_records=records))
        return b, out

    @staticmethod
    def uncovered(out):
        """The accepted nodes of the rock's conductive layers that were read at the floor and that no note covers."""
        said = [(c["layer"], c["r_from"], c["r_to"]) for d in out.lids.values() for c in d["cold_top"]]
        return [(i, y[0], y[3]) for i, path in out.profiles.items() for _m, y, _f in path
                if i == "lithosphere" and y[3] < 200.0 - 1e-6
                and not any(i == j and lo - 1.0 <= y[0] <= hi + 1.0 for j, hi, lo in said)]

    def test_a_cold_top_answers_and_says_so(self):
        b, out = self.go(self.rock(100.0))
        self.assertIsInstance(out, sv.PassOut, out)
        (c,) = out.lids["lithosphere"]["cold_top"]
        self.assertEqual((c["layer"], c["t_floor_k"], c["t_top_k"]), ("lithosphere", 200.0, 100.0))
        path = out.profiles["lithosphere"]
        warm = next(y[0] for _m, y, _f in path if y[3] >= 200.0)
        cold = [y[0] for _m, y, _f in path if y[3] < 200.0][-1]
        self.assertTrue(warm <= c["r_to"] <= cold, (warm, c["r_to"], cold))
        self.assertTrue(1e-4 < c["density_low_by_at_most"] < 3e-3, c)
        self.assertEqual(self.uncovered(out), [])
        note = sv.cold_top_note(out.lids["lithosphere"]["r_top"], c)
        self.assertEqual((note.kind, note.fields["from_depth_m"]), ("read_at_t_floor", 0.0))
        self.assertIn("no rows below 200 K", note.fields["why"])
        # the law keeps the true surface temperature
        self.assertEqual(out.profiles["lithosphere"][0][1][3], 100.0)

    def test_plant_a_silent_substitute_is_seen(self):
        with mock.patch.object(lid, "_cold_top", lambda *a: None):
            _b, out = self.go(self.rock(100.0))
        self.assertTrue(self.uncovered(out))

    def test_no_jump_and_no_note_from_the_floor_up(self):
        base = {}
        for t in (198.0, 199.0, 200.0, 201.0, 202.0):
            _b, out = self.go(self.rock(t))
            self.assertEqual(bool(out.lids["lithosphere"]["cold_top"]), t < 200.0, t)
            base[t] = out.profiles["mantle"][0][1][1]                    # the pressure at the lid's base
        slope = base[199.0] - base[198.0], base[200.0] - base[199.0], base[201.0] - base[200.0], base[202.0] - base[201.0]
        self.assertLess(max(slope) - min(slope), 0.05 * abs(slope[0]), slope)

    def test_at_the_floor_or_above_nothing_is_wrapped(self):
        _b, vs, _out = one_pass(self.rock(200.0), 8.62e5, context.Options(sensitivity_dt=0.0, silicate_records=True))
        view = vs["lithosphere"]
        self.assertEqual(lid.t_floor(view), 200.0)
        plain, at = sv._lid_wiring(view)["events"], sv._lid_wiring(view, True, 200.0)["events"]
        names = [[(e.name, e.g.__qualname__) for e in evs] for evs in (plain, at)]
        self.assertEqual(names[0], names[1])
        self.assertTrue(all(e.g.__qualname__.startswith("floored") for e in sv._lid_wiring(view, True, 199.0)["events"]))
        for t in (200.0, 200.5, 1600.0, 0.0, -1.0):
            self.assertEqual(lid.read_t(200.0, t), t)
        self.assertEqual((lid.read_t(200.0, 90.0), lid.read_t(None, 90.0)), (200.0, 90.0))

    def test_an_adiabat_below_the_floor_is_refused_as_before(self):
        """Only a conductive layer's own T is read at the floor; a mantle whose adiabat is colder has no substitute."""
        for d in (self.rock(100.0, potential_temperature=150.0), self.rock(None, potential_temperature=150.0)):
            if d["inputs"]["surface_temperature_k"] is None:
                del d["inputs"]["surface_temperature_k"]
            _b, out = self.go(d)
            self.assertIsInstance(out, st.Stop)
            self.assertIn("200 K floor", repr(out))

    def test_legacy_reads_no_temperature_and_has_no_floor(self):
        _b, out = self.go(self.rock(100.0), records=False)
        self.assertIsInstance(out, sv.PassOut, out)
        self.assertEqual(out.lids["lithosphere"]["cold_top"], ())

    def test_a_crust_over_a_cold_lid(self):
        """A crust that reads the silicate record has a part of its own; the two meet at the Moho."""
        crust = {"id": "crust", "role": "crust", "material": "silicate", "extent": {"depth_from_surface": {"value": 24.4, **DECL}}}
        _b, out = self.go(self.rock(100.0, crust))
        self.assertIsInstance(out, sv.PassOut, out)
        d = next(iter(out.lids.values()))
        self.assertEqual([c["layer"] for c in d["cold_top"]], ["crust", "lithosphere"])
        up, low = d["cold_top"]
        self.assertAlmostEqual(d["r_top"] - up["r_to"], 24.4e3, delta=1.0)
        self.assertEqual(up["r_to"], low["r_from"])
        self.assertGreater(low["t_top_k"], up["t_top_k"])


if __name__ == "__main__":
    unittest.main()
