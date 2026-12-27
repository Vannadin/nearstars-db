# 덩어리 조성의 물 → 바다 층 시험: 손으로 쓴 쌍둥이와 같은 Body, 맨틀 시작 온도의 기준 기둥, 거절들 (느린 풀이는 PC 작업)
"""Bulk water registration (artifacts pc/ea-kernel/bulk-water/registration.frozen.md, blob 4a47e740 and notes 1–3). The
closed solves of §3 and §4 (A1's Answers, A2, A4, A5, N10, N11, N12, N14, R1, R2) are in the slow tier or in a PC job.

Run from the worktree root:  PY -B -m unittest solver.tests.test_bulk_water
"""
import contextlib
import copy
import dataclasses
import io
import json
import math
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yaml

from solver import band_walk, body as bd, context, crust_ground as cg, legacy_materials as lm, material_assemblage as ma
from solver import closure as cl, reference_column as rc, refusals, result, solve as sv, stepper as st, validate as vd
from solver.tests import test_bulk_validate as tb, test_surface_default as tsd

TWINS = json.loads((Path(__file__).resolve().parent / "fixtures" / "bulk_water_twins.json").read_text(encoding="utf-8"))
MARS, EARTH = "mars_1pct_measured_radius", "earth_30pct_solved_radius"
REC, LEG = context.Options(sensitivity_dt=0.0, silicate_records=True), context.Options(sensitivity_dt=0.0)
#: Post-freeze notes 2 and 4: the audit seat's own columns: P [GPa] → (records, legacy) T_ad at T_p 1600 K
T_AD = {28.0: (1933.777, 1979.670), 28.3: (1936.431, 1981.927), 28.4264: (1937.547, 1982.876), 28.4670: (1937.905, 1983.180), 30.0: (1951.323, 1994.584),
        32.1047: (1969.425, 2009.952)}


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


def doc(which, form="bulk"):
    return copy.deepcopy(TWINS[which][form])


def body(d):
    b = vd.validate(d, "x", tb.mats())
    assert isinstance(b, bd.Body), b.text
    return b


def differing(a, b):
    return [f.name for f in dataclasses.fields(a) if repr(getattr(a, f.name)) != repr(getattr(b, f.name))]


def a4_body(h=0.3, t_top=300.0, t_p=1600.0):
    """§3 A4: the hand-written water Earth with T_p on the mantle in place of its jump."""
    b = tsd.wet(h, t_top)
    own = {"potential_temperature": bd.Declared(value=t_p, unit="K")}
    return dataclasses.replace(b, jumps={}, layers=tuple(
        dataclasses.replace(l, params={**l.params, **own}) if l.id == "mantle" else l for l in b.layers))


class Pass:
    """The A4 body's views and one inward pass at a fixed radius, per route, built once. The records route reads the
    record's table: the column tests below stand on its curves and its s-read band (the shipped read has its own test)."""
    kept = {}

    @classmethod
    def get(cls, opt):
        if opt.silicate_records not in cls.kept:
            b = a4_body()
            with table_route():
                vs = sv._views(b, registry=sv.registry_for(b, opt), silicate=opt.silicate_records)
                cls.kept[opt.silicate_records] = (b, vs, sv.inward(b, vs, 7.5e6, opt, want_graze=False))
        return cls.kept[opt.silicate_records]


KEPT = {}


def column(opt=REC):
    """The route's column, built once (a full records column is about 3 s)."""
    if opt.silicate_records not in KEPT:
        b, vs, _ = Pass.get(opt)
        KEPT[opt.silicate_records] = sv._column(b, next(l for l in b.layers if l.id == "mantle"), vs["mantle"], None,
                                                1.0e5, opt)
    return KEPT[opt.silicate_records]


class Document(unittest.TestCase):
    def refused(self, d, rid):
        got = vd.validate(d, "x", tb.mats())
        self.assertIsInstance(got, result.Refusal, f"expected {rid}")
        self.assertEqual(got.id, rid, got.text)
        return got

    def test_a1_the_bulk_document_is_its_hand_written_twin(self):
        for which in (MARS, EARTH):
            with self.subTest(which):
                self.assertEqual(differing(body(doc(which)), body(doc(which, "twin"))), [])

    def test_a1_plant_the_last_bit_of_h_is_seen(self):
        d = doc(EARTH, "twin")
        d["layers"][-1]["extent"]["mass_fraction"] *= 1 + 1e-15
        self.assertEqual(differing(body(doc(EARTH)), body(d)), ["layers"])

    def test_n9_a_twin_with_one_other_input_names_that_field(self):
        d = doc(EARTH, "twin")
        d["inputs"]["age_gyr"] = 4.0
        self.assertEqual(differing(body(doc(EARTH)), body(d)), ["layers", "declarations"])     # the derived lid reads the age
        d["lithosphere"] = {"source": "none"}
        self.assertEqual(differing(body({**doc(EARTH), "lithosphere": {"source": "none"}}), body(d)), ["declarations"])

    def test_n2_the_threshold(self):
        d = doc(MARS)                                  # a composition with a table: the solver is reached
        el = d["bulk"]["elements"]
        el["H2O"] = 0.0
        for k, v in el.items():
            el[k] = v / 0.99
        self.assertEqual([l.id for l in body(d).layers], ["core", "mantle"])
        el["H2O"] = 5e-324
        b = body(d)
        self.assertEqual(b.layers[-1].extent.value, 5e-324)
        got = sv.solve(b, REC)[0]
        self.assertEqual((got.id, got.evidence["layer_id"], got.evidence["rule"]),
                         ("solve.layer_order", "ocean", "mass_fraction"))

    def test_n3_both_temperatures_are_needed_with_water_only(self):
        for k in ("surface_temperature_k", "potential_temperature"):
            d = doc(EARTH)
            del d["inputs"][k]
            self.assertEqual(self.refused(d, "input.bulk_water_needs_temperatures").evidence["key"], f"inputs.{k}")
        self.assertEqual(len(body(tb.earth_doc()).layers), 2)

    def test_n4_n5_placement_and_closure(self):
        for which, closure in ((MARS, "boundary_mass"), (EARTH, "R")):
            d, b = doc(which), body(doc(which))
            core, mantle, *lids, ocean = b.layers
            self.assertEqual([l.role for l in lids], ["lid"] if closure == "R" else [])
            entry = d["inputs"]["potential_temperature"]
            self.assertEqual(mantle.params["potential_temperature"].value, getattr(entry, "get", lambda _k: entry)("value"))
            self.assertEqual((b.surface.t_pot, b.surface.t_s, dict(b.jumps)),
                             (d["inputs"]["surface_temperature_k"],) * 2 + ({},))
            self.assertEqual((b.closure.kind, core.extent is None), (closure, closure != "R"))
        d = doc(MARS)
        d["inputs"]["radius_earth"]["grade"] = "literature"
        b = body(d)
        self.assertEqual(b.closure.kind, "R")
        self.assertEqual(b.layers[0].extent.value, b.layers[1].composition.extra["bulk_plan"]["core_mass_fraction"])

    def test_n6_a_rock_lid_under_the_ocean_needs_a_solved_radius(self):
        """N6 as the lid registration replaces it (§2): built below the ocean's floor on a solved radius, refused on a measured one."""
        d = doc(EARTH)
        d["bulk"]["lithosphere_thickness_km"] = 100.0
        b = body(d)
        self.assertEqual([l.id for l in b.layers], ["core", "mantle", "lithosphere", "ocean"])
        self.assertEqual((b.layers[2].extent.kind, b.layers[2].extent.value), ("depth_from_surface", 1.0e5))
        self.assertEqual({sv._layer_t_pot(b, l) for l in b.layers[:3]}, {1600.0})
        self.assertIsNone(sv._not_yet(b))
        d = doc(MARS)
        d["bulk"]["lithosphere_thickness_km"] = 100.0
        self.assertIn("lithosphere_thickness_km", self.refused(d, "input.cross_field").evidence["detail"])

    def test_n7_the_ocean_s_own_refusals(self):
        for t, p, rid in ((450.0, 1e5, "input.surface_water_boils"), (660.0, None, "input.surface_no_liquid")):
            d = doc(MARS)
            d["inputs"]["surface_temperature_k"] = t
            if p is not None:
                d["inputs"]["surface_pressure_pa"] = p
            self.assertEqual(sv.solve(body(d), REC)[0].id, rid)

    def test_n8_disclosure_only_with_water(self):
        plan = body(doc(MARS)).layers[1].composition.extra["bulk_plan"]
        self.assertEqual(plan["volatile"]["potential_temperature_declared"]["value"], 1600.0)
        self.assertNotIn("volatile", body(tb.mars_doc()).layers[1].composition.extra["bulk_plan"])

    def test_the_parameter_s_rules(self):
        base = doc(EARTH, "twin")

        def with_(f):
            d = copy.deepcopy(base)
            f(d)
            return d
        self.refused(with_(lambda d: d.update(jumps={"mantle/ocean": 100.0})), "input.cross_field")
        self.refused(with_(lambda d: d["layers"].pop()), "input.cross_field")                     # the top layer
        self.refused(with_(lambda d: d["inputs"].pop("potential_temperature")), "input.cross_field")
        self.refused(with_(lambda d: d["layers"][-1].update(thermal="conductive", role="lid", material="silicate", extent={
            "depth_from_surface": 100.0})), "input.cross_field")
        self.refused(with_(lambda d: d["layers"][0].update(params={"potential_temperature": 1600.0})),
                     "input.param_not_for_material")
        self.refused(with_(lambda d: d["layers"][1]["params"].update(potential_temperature={"value": 1600.0})),
                     "input.missing_provenance" if "input.missing_provenance" in __import__(
                         "solver.refusals", fromlist=["REGISTRY"]).REGISTRY else "input.provenance_missing")

    def test_n13_crust_ground_refuses_an_ocean_on_top(self):
        """N13, first run (note 4): the tool's own command on a file with Mars's crust declaration. Its loader takes v1
        files only, so it is the one double: it hands over the Body `validate` makes of the bulk document."""
        mars = yaml.safe_load((cg.TREE / "engine" / "bodies" / "mars.yaml").read_text(encoding="utf-8"))["inputs"]
        keep = {k: mars[k] for k in ("crust_thickness_km", "crust_density", "crust_grounding")}
        with tempfile.TemporaryDirectory() as t, mock.patch.object(cg, "walk_rho_m") as walk, \
                mock.patch.object(cg.sv, "solve") as solve, \
                mock.patch.object(cg.from_v1, "load_v1", lambda *_a, **_k: (body(doc(MARS)), ())):
            p = Path(t) / "wet_mars.yaml"
            p.write_text(yaml.safe_dump({"inputs": keep}), encoding="utf-8")
            said = io.StringIO()
            with contextlib.redirect_stdout(said):
                self.assertEqual(cg.main([str(p)]), 2)
            self.assertIn("REFUSED crust_ground.ocean_top", said.getvalue())
            self.assertEqual((walk.call_count, solve.call_count), (0, 0))
        with self.assertRaises(cg.Refused) as e:                         # the card's own check, called directly
            cg.refuse_ocean_top(body(doc(MARS)))
        self.assertEqual(e.exception.rid, "crust_ground.ocean_top")

    def test_n13_the_same_document_without_water_walks_as_at_the_base(self):
        """N13, second run (note 4): the real walk on the dry bulk document's Body, against its output at 68886e15 (the
        2-47 commit, before this code), on both routes (the records' on the record's table, which that commit read)."""
        d = tb.mars_doc()
        d["inputs"]["potential_temperature"] = 1600.0
        b = body(d)
        cg.refuse_ocean_top(b)
        for opt, want in ((REC, (3198.0967053332647, 602289486.1444235, 1608.8658561551244)),
                          (LEG, (3215.253779468172, 605497684.0783277, 1614.9085570767845))):
            with mock.patch("solver.crust_x0.load_without_crust", lambda *_a: b), table_route():
                got = cg.walk_rho_m({}, 3.39e6, b.mass, 5.0e4, 280.0, None, None, b.surface.t_pot, opt)
            self.assertEqual((got["layer"], got["thermal"], got["steps"]), ("mantle", "adiabatic", cg.WALK_STEPS))
            for key, w in zip(("rho_m", "p_at_h_pa", "t_at_h_k"), want):
                self.assertLess(abs(got[key] / w - 1.0), 1e-12, key)


class OwnPotentialTemperature(unittest.TestCase):
    def stack(self, own=1600.0):
        """core / basal / mantle (the parameter) / ocean, a jump below the mantle and one above it."""
        b = a4_body(t_p=own)
        core, mantle, ocean = b.layers
        basal = bd.Layer(id="basal", role="mantle", material=lm.BASAL_CONST, extent=bd.Extent("mass_fraction", 0.01),
                         params={"density": bd.Declared(value=5000.0)})
        return dataclasses.replace(b, layers=(core, basal, mantle, ocean),
                                   jumps={"basal/mantle": bd.Declared(value=200.0), "mantle/ocean": bd.Declared(value=77.0)})

    def test_note3_the_sum_restarts_at_the_layer(self):
        b = self.stack()
        self.assertEqual({l.id: sv._layer_t_pot(b, l) for l in b.layers},
                         {"core": 1800.0, "basal": 1800.0, "mantle": 1600.0, "ocean": 300.0})

    def test_note3_the_legacy_basal_layer_reads_it(self):
        b = dataclasses.replace(self.stack(), jumps={})
        dry = dataclasses.replace(b, layers=b.layers[:3], surface=dataclasses.replace(b.surface, t_pot=1600.0))
        cold = dataclasses.replace(dry, surface=dataclasses.replace(b.surface, t_pot=300.0), layers=tuple(
            dataclasses.replace(l, params={k: v for k, v in l.params.items() if k != "potential_temperature"})
            for l in dry.layers))
        got, want, plant = (sv._view_for(x, x.layers[1], None, 0.0)[0].state(1.5e10, 2200.0, None)[1] for x in (b, dry, cold))
        self.assertEqual(got, want)
        self.assertGreater(abs(plant / want - 1.0), 0.05)

    def test_n14_the_shift_moves_the_mantle_and_not_the_ocean(self):
        b = sv._with_t_pot(a4_body(), 1610.0)
        self.assertEqual((sv._reference_t_pot(b), b.surface.t_pot, sv._layer_t_pot(b, b.layers[0])), (1610.0, 300.0, 1610.0))
        w = tsd.wet(0.3, 300.0)
        self.assertEqual(sv._with_t_pot(w, 310.0), dataclasses.replace(w, surface=dataclasses.replace(w.surface, t_pot=310.0)))


class Column(unittest.TestCase):
    def test_the_audit_s_values_on_both_routes(self):
        for i, opt in enumerate((REC, LEG)):
            for p, want in T_AD.items():
                self.assertAlmostEqual(column(opt).start(p * 1e9).t, want[i], delta=0.01)

    def test_the_shipped_read_s_column(self):
        """The column on the shipped ReadView: it ends on pressure, a second start agrees to 1e-6 K, and it lies within 0.5 K of the
        table's (measured 0.08 K at 28 GPa)."""
        b = a4_body()
        v = sv._views(b, registry=sv.registry_for(b, REC), silicate=True)["mantle"]
        self.assertEqual(type(v).__name__, "ReadView")
        c = sv._column(b, next(l for l in b.layers if l.id == "mantle"), v, None, 1.0e5, REC)
        for p, want in T_AD.items():
            got = c.start(p * 1e9)
            self.assertIsInstance(got, rc.Start)
            self.assertLessEqual(abs(got.path[-1][1][1] - p * 1e9), 1e-12 * p * 1e9)
            self.assertAlmostEqual(got.t, c.start(p * 1e9).t, delta=1e-6)     # the second start leaves from a kept checkpoint
            self.assertLess(abs(got.t - want[0]), 0.5)

    def test_one_pass_starts_the_mantle_there(self):
        """A4's rule on one pass: the mantle's first node is T_ad at the floor the pass reached; the old rule (a jump
        T_p − T_s at the ocean's bottom) and a start at T_p are hundreds of kelvin away (N15)."""
        for opt in (REC, LEG):
            _b, _vs, out = Pass.get(opt)
            name, _k, _m, _r, p, t_up, t_low = next(x for x in out.boundaries if x[0] == "mantle/ocean")
            self.assertEqual(out.profiles["mantle"][0][1][3], t_low)
            self.assertAlmostEqual(t_low, column(opt).start(p).t, delta=0.01)   # two step layouts
            self.assertGreater(abs(t_up + 1300.0 - t_low), 100.0)
            self.assertGreater(t_low - 1600.0, 100.0)

    def test_n17a_it_ends_on_pressure(self):
        c = column()
        for p in (12.3e9, 32.1047e9):
            self.assertLessEqual(abs(c.start(p).path[-1][1][1] - p), 1e-12 * p)

    def test_n17b_a_stop_inside_it_has_its_own_name(self):
        c = column()
        real = c.view.state
        with mock.patch.object(c.view, "state", lambda p, t, ph=None: real(p, t, ph) if p < 3.3e10 else st.Stop("planted", {})):
            got = c.start(4.0e10)
        self.assertEqual((got.kind, got.record["inner"], got.record["layer_id"]), ("reference_column", "planted", "mantle"))
        ref = sv._to_refusal(got, "x", 7e6, "R", "accepted")
        self.assertEqual((ref.id, ref.evidence["inner"]), ("solve.reference_column", "planted"))
        self.assertAlmostEqual(c.start(4.0e10).t, column(REC).start(4.0e10).t, delta=1e-3)       # the wall is not kept

    def test_n17c_it_leaves_no_trace_on_the_layer(self):
        b, vs, out = Pass.get(REC)
        v = vs["mantle"]
        evs, cap = sv._plan(v)
        seen = []
        hit = st.Event("planted", lambda m, y: y[1] - 5.0e9, scale=5e9, terminal=False)

        def state(p, t, ph=None, real=v.state):
            seen.append(p)
            v.notes.append("planted")
            return real(p, t, ph)
        before = {f: copy.deepcopy(getattr(v, f)) for f in ("s_counts", "cut_counts", "notes") if hasattr(v, f)}
        with mock.patch.object(v, "state", state):
            got = rc.ReferenceColumn("mantle", v, 1e5, 1600.0, b.mass, REC, (*evs, hit), cap, sv._band(v)).start(1.2e10)
        self.assertIsInstance(got, rc.Start)
        self.assertTrue(seen)
        self.assertEqual({f: getattr(v, f) for f in before}, before)
        self.assertNotIn("planted", out.events)
        self.assertFalse([e for e in out.events_at if e[2:] and e[0] == "mantle" and e[3][1] < 2.0e10])

    def test_n17d_a_trapping_band_in_it_is_caught(self):
        b, vs, out = Pass.get(REC)
        v = vs["mantle"]
        self.assertEqual(sv._band_trap(b, vs, out), (None, ()))
        self.assertTrue(getattr(v, "s_read", False))
        real = v.state

        def state(p, t, ph=None):
            got = real(p, t, ph)
            if isinstance(got, st.Stop) or p > 2.0e9:
                return got
            return (*got[:2], (*got[2], ma.BandTrap(v.material_id, p, t, 0.5, 1.0, -1.0)))
        with mock.patch.object(v, "state", state), mock.patch.object(band_walk, "hottest", lambda _v: math.inf):
            _ev, notes = sv._band_trap(b, vs, out)
        (n,) = notes                                         # s-read note 7: a crossing below one row is a note
        self.assertEqual(n.fields["layer"], "mantle")
        self.assertLess(n.fields["zones"][0]["p_from"], 2.0e9)

    def test_n17e_one_full_column_and_restarts(self):
        b, vs, _ = Pass.get(LEG)
        made = []
        real = rc.ReferenceColumn

        def count(*a, **k):
            made.append(real(*a, **k))
            return made[-1]
        with mock.patch.object(rc, "ReferenceColumn", count):
            token = sv._COLUMNS.set({})
            try:
                for r in (7.50e6, 7.49e6, 7.51e6):
                    sv.inward(b, vs, r, LEG, want_graze=False)
            finally:
                sv._COLUMNS.reset(token)
        self.assertEqual([(c.full_runs, c.restarts) for c in made], [(1, 3)])  # one walk from the surface; every start restarts at a rung

    def counted(self):
        """Every column made while the patch is on, in order."""
        made, real = [], rc.ReferenceColumn

        def count(*a, **k):
            made.append(real(*a, **k))
            return made[-1]
        return made, mock.patch.object(rc, "ReferenceColumn", count)

    def test_n17e_one_more_column_for_the_sensitivity_solve(self):
        """The real `_with_sensitivity`; only the root search is a double (it tries the root twice)."""
        b, vs, _ = Pass.get(LEG)
        x, opt = 7.5e6, dataclasses.replace(LEG, sensitivity_dt=10.0)

        def refine(F, x0, lo, hi):
            F(x0), F(x0)
            return cl.Outcome("root", roots=[x0])
        made, patch = self.counted()
        with patch, mock.patch.object(cl, "refine", refine):
            token = sv._COLUMNS.set({})
            try:
                acc = sv.inward(b, vs, x, opt)
                qs, note = sv._with_sensitivity(b, vs, x, opt, acc, sv._quantities(b, acc, "", x), supplied=True)
            finally:
                sv._COLUMNS.reset(token)
        self.assertIsNone(note)
        self.assertTrue([q for q in qs if q.sensitivity is not None])
        self.assertEqual([(c.t_pot, c.full_runs, c.restarts) for c in made], [(1600.0, 1, 1), (1610.0, 1, 3)])

    def test_n17e_one_column_per_step_of_a_warm_sweep(self):
        """The real `_warm_root` and `_solve`; the closure solve inside is a double that makes two real passes."""
        b, vs, _ = Pass.get(LEG)
        roots = [7.45e6, 7.55e6]
        two = refusals.make("solve.two_roots", "fixture", x=None, closure_kind="R", pass_kind="scan", roots=roots,
                            F_scan=[], n_scan=17)

        def closure(body, options, *_a, **_k):
            for r in (7.50e6, 7.49e6):
                sv.inward(body, vs, r, options, want_graze=False)
            warm = sv._reference_t_pot(body) >= 1620.0 or body.closure.hi < roots[1]
            return (result.Answer((), (), {}, (), ()), roots[0]) if warm else (two, None)
        made, patch = self.counted()
        with patch, mock.patch.object(sv, "_solve_closure", closure):
            ans, root = sv._warm_root(b, dataclasses.replace(LEG, sensitivity_dt=10.0), None, two)
        self.assertIsInstance(ans, result.Answer)
        self.assertEqual(root, roots[0])
        self.assertEqual([(c.t_pot, c.full_runs, c.restarts) for c in made],
                         [(1610.0, 1, 2), (1620.0, 1, 2), (1600.0, 1, 2)])

    def test_n17f_what_may_be_a_checkpoint(self):
        c = column()
        c.start(3.3e10)
        res, _ = c._run(*c.checks[0][1:3], 2.1e10)
        ok = [res.path[i] for i in c.allowed(res)]
        ps = [n[1][1] for n in ok]
        tok = next(t for t in res.coexist if t.get("kind") == "segment")
        a, z = tok["entry"][1], tok["exit"][0]
        self.assertFalse([p for p in ps if a <= p <= z])
        landed = {e[1] for e in res.events}
        ms = [n[0] for n in res.path]
        self.assertFalse([n for n in ok if n[0] in landed or ms.count(n[0]) > 1 or n[0] == ms[-1]])
        self.assertGreater(len(ok), 100)
        ev = next(e for e in c.events if e.name == tok["curve"])         # past the exit: none within MARGIN_K
        near = (1.0, z + 5.0e4, ev.coexist.t_b(z + 5.0e4) + 5e-3)
        node = (near[0], (c.r0, near[1], near[2], near[2], 0.0, 0.0), None)
        at = next(i for i, n in enumerate(res.path) if n[1][1] > z)
        planted = SimpleNamespace(path=(*res.path[:at], node, *res.path[at:]), events=res.events, coexist=res.coexist)
        self.assertNotIn(at, c.allowed(planted))
        entry = next(n for n in res.path if n[1][1] == a)               # the plant: a restart from the entry node
        bad, _ = c._run(entry[0], entry[1], 1.2e10)
        self.assertGreater(abs(bad.y[3] - c.start(1.2e10).t), 1.0)

    def leg(self, c, p, t, to=1.2e10):
        """The adiabat from (P, T) to 12 GPa on the layer's own events: what the mantle does with its start."""
        r0, m0 = c.r0, rc.LABEL_M * c.mass
        return c._run(m0, (r0, p, t, t, 0.0, 0.0), to)[0].y[3]

    def test_n17g_across_the_segment(self):
        c = column()
        free, last = c.start(1.2e10).t, None
        for p in (10.05, 10.078, 10.082, 10.084, 10.086, 10.088, 10.100, 10.113, 10.15):
            got = c.start(p * 1e9)
            off = self.leg(c, p * 1e9, got.t) - free
            with self.subTest(p):
                if got.inside is None:
                    self.assertLess(abs(off), 1e-3)
                    continue
                self.assertLessEqual(off, 0.0)
                self.assertTrue(last is None or off > last)
                last = off
                self.assertAlmostEqual(c.unreleased(got), -off, delta=0.1)
                for d in (1e-6, -1e-6):
                    self.assertLess(abs(self.leg(c, p * 1e9, got.t + d) - free - off), 1e-3)
        self.assertIsNotNone(last)

    def test_the_unreleased_heat_does_not_depend_on_earlier_starts(self):
        """Board 2-73: the same number, from a run begun at the same node, on a new column and on one walked past the segment
        before. The rungs are 3 GPa apart here, so that the walk leaves checkpoints between the last rung and the segment
        (10.08 GPa). The node is compared too: on this grid a restart repeats its run bit for bit, so the number alone hides it."""
        c, got = column(), []
        with mock.patch.object(rc, "RUNG_PA", 3.0e9):
            for before in ((), (1.3e10,), (3.0e10, 1.0085e10)):
                new = rc.ReferenceColumn(c.layer_id, c.view, c.p_s, c.t_pot, c.mass, c.opt, c.events, c.h_cap, c.band)
                for p in before:
                    new.start(p)
                at = new.start(1.0084e10)
                self.assertIsNotNone(at.inside)
                run, begun = new._run, []
                new._run = lambda m0, y0, p: begun.append((m0, y0)) or run(m0, y0, p)
                got.append((new.unreleased(at).hex(), begun[-1]))
        self.assertEqual(len(set(got)), 1, got)

    def exit(self, c):
        res, _ = c._run(*c.checks[0][1:3], 1.05e10)
        tok = next(t for t in res.coexist if t.get("kind") == "segment")
        return tok["entry"][1], tok["exit"][0]

    def test_n17g_the_exit_is_continuous(self):
        """Note 3 item 3: T_start is set off the curve, so it is continuous at the exit and where the gap reaches the
        margin; a start 0.8 mK too hot just past the exit stays on the far side."""
        c = column()
        _a, z = self.exit(c)
        self.assertAlmostEqual(c.start(z - 50.0).t, c.start(z + 50.0).t, delta=1e-4)
        free = c.start(1.2e10).t
        for d in (100.0, 1000.0):
            self.assertLess(abs(self.leg(c, z + d, c.start(z + d).t + 8e-4) - free), 0.02)
        ev = next(e for e in c.events if e.name.startswith("phase:swap290"))
        lo, hi = z, z + 5.0e6                                             # where the free adiabat is MARGIN_K off the curve
        with mock.patch.object(rc, "MARGIN_K", 0.0):
            gap = lambda p: abs(c.start(p).t - ev.coexist.t_b(p)) - 0.01
            self.assertGreater(gap(hi), 0.0)
            for _ in range(40):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if gap(mid) < 0.0 else (lo, mid)
        self.assertAlmostEqual(c.start(lo - 50.0).t, c.start(hi + 50.0).t, delta=1e-4)

    def test_n17g_plant_no_margin(self):
        c = column()
        p = 1.0086e10
        t = c.start(p).inside["t_curve"]                # a start on the curve itself: the last bits choose the side
        a, b = (self.leg(c, p, t + d) for d in (1e-6, -1e-6))
        self.assertGreater(abs(a - b), 1.0)

    def test_a_curve_without_a_far_side_is_a_named_stop(self):
        c = copy.copy(column())
        c.checks, c.path = c.checks[:1], c.path[:1]
        blind = lambda e: dataclasses.replace(e, g=lambda m, y: None if m == 0.0 else e.g(m, y))    # `_side` asks at m = 0
        c.events = tuple(blind(e) if e.name.startswith("phase:swap290") else e for e in c.events)
        got = c.start(1.0084e10)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual((got.kind, got.record["inner"]), ("reference_column", "no_far_side"))

    def test_note3_a_seam_or_a_checkpoint_at_the_floor(self):
        c = column()
        a, mid, b = (c.start(p).t for p in (19.999e9, 20.0e9, 20.001e9))
        self.assertAlmostEqual(mid, 0.5 * (a + b), delta=1e-3)
        res, _ = c._run(*c.checks[0][1:3], 2.1e10)                        # note 1 (h): a crossing without a latent step
        landed = {e[1] for e in res.events if "edge257" in e[0]}
        p = next(y[1] for m, y, _k in res.path if m in landed)
        self.assertAlmostEqual(p / 1e9, 20.614167828, delta=1e-5)   # to the landing tolerance
        a, mid, b = (c.start(q).t for q in (p - 1e6, p, p + 1e6))
        self.assertAlmostEqual(mid, 0.5 * (a + b), delta=1e-3)
        ck = c.checks[len(c.checks) // 2]
        got, _crossed = c._from(ck[0], len(c.checks))
        self.assertEqual((got.t, got.accepted), (ck[2][3], ck[3]))
        # board 2-73: asked for, it is walked to from its rung, so it agrees to the column's own error, a few mK on these tables;
        # MARGIN_K is how far a start is moved off a curve anyway (bulk water, post-freeze note 8). On the light read: AlongTheLid
        self.assertAlmostEqual(c.start(ck[0]).t, ck[2][3], delta=rc.MARGIN_K)


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS"), "closed solves of 30 % water bodies, minutes each (NS_SLOW_TESTS)")
class Solved(unittest.TestCase):
    def expected(self, p, i):
        rows = sorted(T_AD.items())
        self.assertTrue(rows[0][0] <= p <= rows[-1][0], f"P_floor {p} GPa is outside the notes' table: ask the audit seat")
        (p0, a), (p1, b) = next(((r, s) for r, s in zip(rows, rows[1:]) if r[0] <= p <= s[0]))
        return a[i] + (b[i] - a[i]) * (p - p0) / (p1 - p0)

    def test_a4_the_start_temperature(self):
        for i, opt in enumerate((REC, LEG)):
            ans = sv.solve(a4_body(), opt)[0]
            self.assertIsInstance(ans, result.Answer, getattr(ans, "text", ""))
            p = next(b for b in ans.boundaries if b.name == "mantle/ocean").p
            self.assertAlmostEqual(ans.profiles["mantle"]["T"][0], self.expected(p / 1e9, i), delta=1.0)

    def test_n11_a_mantle_colder_than_the_ocean_floor(self):
        got = sv.solve(a4_body(t_p=300.0), REC)[0]
        self.assertEqual(got.id, "solve.start_below_upper", got.text)


if __name__ == "__main__":
    unittest.main()
