# 안정 영역으로 상 고르기 시험 — SeaFreeze 상은 최소 G, 다른 출처 상은 선언 곡선, 경계는 고압 쪽, 없음·겹침은 거절 (phase-2 impl note 6)
"""Impl note 6: branched phase choice by stability field, on a toy H₂O-like record (SeaFreeze water1 and VI as gibbs
phases, a bm2 «VII» as a sourced phase bounded by declared VI–VII and liquid–VII curves).

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_material_field
"""
import copy
import math
import unittest

from solver import material_registry as mr
from solver import material_view as mv
from solver import stepper as st
from solver.tests.test_material_library import lib_record
from solver.tests.test_material_registry import GOOD, const

T = 300.0
P_VI_VII = 2.2e9          # the toy declared VI–VII line at 300 K (a 0 Pa/K Clapeyron line, printed range 250–350 K)


def field_record():
    water = lib_record(submodel="water1")["phases"][0]
    water.update(id="water1")
    water["field"] = {"kind": "gibbs"}
    water["window"] = {"p_min": 1.0e5, "p_max": 2.3e9, "t_min": 250.0, "t_max": 350.0}
    vi = copy.deepcopy(water)
    vi.update(id="VI", state="solid")
    vi["eos"]["library"]["submodel"] = "VI"
    vii = copy.deepcopy(GOOD["phases"][0])
    vii.update(id="VII")
    vii["field"] = {"kind": "sourced", "source": vii["field"]["source"]}
    vii["window"] = {"p_min": 1.0e9, "p_max": 1.0e10, "t_min": 250.0, "t_max": 350.0}
    vii["edges"] = {"t_min": {"refusal": "input.material_out_of_data"}, "t_max": {"refusal": "input.material_out_of_data"}}
    curve = {"form": "clapeyron", "p0": const(P_VI_VII, "Pa"), "t0": const(T, "K"), "slope": const(0.0, "Pa/K"),
             "t_min": const(250.0, "K"), "t_max": const(350.0, "K")}
    d = {"id": "toy_h2o", "label": "toy", "kind": "branched", "choice": "field", "system": "H2O",
         "fit_composition": "H2O", "phases": [water, vi, vii],
         "boundaries": [{"between": ["VI", "VII"], "kind": "solid_solid", "curve": curve},
                        {"between": ["water1", "VII"], "kind": "melting", "curve": copy.deepcopy(curve)}],
         "formula_checks": GOOD["formula_checks"]}
    return d


class Field(unittest.TestCase):
    def setUp(self):
        self.v = mv.RecordView(field_record(), T)

    def ph(self, p, t=T):
        got = self.v._phase_at(p, t)
        return got if isinstance(got, st.Stop) else got.id

    def test_min_g_picks_within_seafreeze(self):
        self.assertEqual(self.ph(0.5e9), "water1")
        self.assertEqual(self.ph(1.5e9), "VI")

    def test_declared_curve_bounds_both_phases(self):
        """FB1: between the VI–VII line (2.2 GPa) and VI's window end (2.3 GPa) only VII holds."""
        self.assertEqual(self.ph(2.25e9), "VII")
        self.assertEqual(self.ph(2.15e9), "VI")

    def test_points_on_the_curve_take_the_high_p_side(self):
        """FB2: on the curve and one ulp either side: VII, VII, VI (no overlap)."""
        self.assertEqual(self.ph(P_VI_VII), "VII")
        self.assertEqual(self.ph(math.nextafter(P_VI_VII, math.inf)), "VII")
        self.assertEqual(self.ph(math.nextafter(P_VI_VII, 0.0)), "VI")

    def test_curve_outside_its_t_range_refuses_by_name(self):
        s = self.ph(2.25e9, 349.0)
        self.assertNotIsInstance(s, st.Stop)
        rec = field_record()
        for b in rec["boundaries"]:
            b["curve"]["t_max"] = const(320.0, "K")
        s = mv.RecordView(rec, T)._phase_at(2.25e9, 330.0)
        self.assertIsInstance(s, st.Stop)
        self.assertIn("curve is absent", s.record.why)

    def test_curve_ends_physical_and_data(self):
        """Impl note 7 (r2 NB1): R14-08's liquid–VII line, printed 355–715 K. Below 355 K (physical: the L–VI–VII
        triple point) the curve is inert and VII at 4 GPa / 300 K is VII; above 715 K (data) the boundary goes on
        unprinted, so VII's window does not hand out VII there — it refuses."""
        rec = field_record()
        c = rec["boundaries"][1]["curve"]
        c["t_min"], c["t_max"] = const(355.0, "K"), const(715.0, "K")
        rec["phases"][2]["window"]["t_max"] = 2000.0
        c["t_min_end"] = {"kind": "physical", "reason": "the L–VI–VII triple point", "source": {"formula": "toy"}}
        c["t_max_end"] = {"kind": "data"}
        v = mv.RecordView(rec, T)
        self.assertEqual(v._phase_at(4.0e9, 300.0).id, "VII")
        s = v._phase_at(4.0e9, 800.0)
        self.assertIsInstance(s, st.Stop)
        self.assertIn("curve is absent", s.record.why)
        c.pop("t_min_end")                                 # undeclared: data, so below 355 K it refuses too
        self.assertIsInstance(mv.RecordView(rec, T)._phase_at(4.0e9, 300.0), st.Stop)

    def test_physical_end_must_match_a_triple_point(self):
        from solver import material_registry as mr
        rec = field_record()
        c = rec["boundaries"][1]["curve"]
        c["t_min_end"] = {"kind": "physical", "reason": "toy", "source": {"formula": "toy"}}   # t_min 250 K
        stop = None
        try:
            mr._curve_ends(rec, "toy.yaml")
        except mr._Stop as e:
            stop = e.stop
        self.assertIsNotNone(stop)
        rec["triple_points"] = [{"phases": ["water1", "VI", "VII"], "p": const(2.2e9, "Pa"), "t": const(250.5, "K"),
                                 "tolerance": {"dp": 1e7, "dt": 1.0, "reason": "toy"}}]
        mr._curve_ends(rec, "toy.yaml")                     # now it matches within dt

    def test_no_phase_and_overlap_refuse(self):
        rec = field_record()
        rec["phases"][2]["window"]["p_min"] = 2.25e9        # VII starts above the line: 2.2–2.25 GPa has no phase
        s = mv.RecordView(rec, T)._phase_at(2.22e9, T)
        self.assertIsInstance(s, st.Stop)
        self.assertIn("no phase here", s.record.why)
        rec = field_record()
        rec["boundaries"] = rec["boundaries"][1:]           # VI no longer bounded by VII: 2.25 GPa is claimed by both
        s = mv.RecordView(rec, T)._phase_at(2.25e9, T)
        self.assertIsInstance(s, st.Stop)
        self.assertEqual(s.record.refusal, "material.field_overlap")          # 68 N37: a record defect, own id


class RefusalRegion(unittest.TestCase):
    """c8 (h2o's VI–VII before Bridgman/Pistorius): a declared refusal region wins over the fields it covers, so an
    unsourced boundary band is a named refusal, not an overlap."""

    def _rec(self):
        rec = field_record()
        rec["boundaries"] = rec["boundaries"][1:]                        # no VI–VII line: VI and VII overlap above
        rec["refusals"] = [{"id": "input.material_out_of_data", "reason": "VI–VII boundary not cached (toy)",
                            "box": {"p_min": 2.14e9, "p_max": 2.3e9, "t_min": 250.0, "t_max": 350.0}}]
        return rec

    def test_region_refuses_by_its_id_and_reason(self):
        s = mv.RecordView(self._rec(), T)._phase_at(2.2e9, T)
        self.assertIsInstance(s, st.Stop)
        self.assertEqual(s.record.refusal, "input.material_out_of_data")
        self.assertIn("not cached", s.record.why)

    def test_without_the_region_it_is_an_overlap(self):
        rec = self._rec()
        rec.pop("refusals")
        self.assertEqual(mv.RecordView(rec, T)._phase_at(2.2e9, T).record.refusal, "material.field_overlap")

    def test_probe_sees_no_overlap_and_the_region_is_not_empty(self):
        from solver.tests.test_materials_generated import empty_refusal_regions, probe_overlaps
        rec = self._rec()
        rec["field_probe"] = {"box": {"p_min": 2.0e9, "p_max": 2.3e9, "t_min": 290.0, "t_max": 310.0},
                              "dp": 0.05e9, "dt": 10.0}
        self.assertEqual(probe_overlaps(rec)[1], [])
        self.assertEqual(empty_refusal_regions(rec), [])
        rec["refusals"][0]["box"].update(p_min=2.31e9, p_max=2.4e9)       # a region off the grid is flagged empty
        self.assertEqual(len(empty_refusal_regions(rec)), 1)
        rec.pop("field_probe")                                           # several boxes, each its own grid (c8)
        rec["field_probes"] = [{"box": {"p_min": 2.0e9, "p_max": 2.2e9, "t_min": 290.0, "t_max": 310.0},
                                "dp": 0.05e9, "dt": 10.0},
                               {"box": {"p_min": 2.3e9, "p_max": 2.4e9, "t_min": 300.0, "t_max": 300.0},
                                "dp": 0.1e9, "dt": 10.0}]
        self.assertEqual(len(empty_refusal_regions(rec)), 0)            # the second box reaches the moved region
        self.assertGreater(probe_overlaps(rec)[0], 0)

    def test_unchecked_triple_point_needs_a_region(self):
        from solver import material_registry as mr
        rec = self._rec()
        rec["triple_points"] = [{"phases": ["water1", "VI", "VII"], "p": const(2.2e9, "Pa"), "t": const(300.0, "K"),
                                 "unchecked": "inside the declared VI–VII refusal band",
                                 "tolerance": {"dp": 0.02e9, "dt": 1.0, "reason": "toy"}}]
        self.assertIsNone(mr.triple_point_misses(rec, "toy.yaml"))
        rec["refusals"] = []
        self.assertEqual(mr.triple_point_misses(rec, "toy.yaml").id, "material.triple_point_miss")


class RecordFunctions(unittest.TestCase):
    """c8: curve() and melt_p() in the C4 grammar, so R14-08's verification values can be formula checks."""

    def test_curve_and_melt_p(self):
        from solver import material_checks as mc
        rec = field_record()
        v = mv.RecordView(rec, T)
        fns = mc.view_record_fns(v)
        got = mc.evaluate("curve(boundaries[0] @ T=300.0)", rec["phases"][0], {}, None, fns)
        self.assertEqual(got, P_VI_VII)
        p = mc.evaluate("melt_p(VI, water1 @ T=300.0)", rec["phases"][0], {}, None, fns)
        self.assertAlmostEqual(p / 1e9, 0.994, places=2)                 # SeaFreeze's water1–VI crossing at 300 K
        for bad in ("curve(boundaries[0] @ T=400.0)", "melt_p(VI, VII @ T=300.0)", "__curve__(0, 300.0)"):
            with self.subTest(expr=bad):
                self.assertIsInstance(mc.evaluate(bad, rec["phases"][0], {}, None, fns), mc.CheckStop)


class TriplePoint(unittest.TestCase):
    """Impl note 6 item 4: at a declared mixed triple point the declared curves and the min-G boundary meet within the
    tolerance set before measuring. Toy point: water1–VI–VII at 354 K, 2.2 GPa (SeaFreeze's water1–VI crossing there
    is 2.2049 GPa; the toy VI–VII and liquid–VII lines sit at 2.2 GPa); tolerance 0.02 GPa."""

    def _rec(self, p_tp=2.2e9, vi_vii=P_VI_VII):
        rec = field_record()
        for b in rec["boundaries"]:
            b["curve"]["t_max"] = const(360.0, "K")
        rec["boundaries"][0]["curve"]["p0"] = const(vi_vii, "Pa")
        rec["triple_points"] = [{"phases": ["water1", "VI", "VII"], "p": const(p_tp, "Pa"), "t": const(354.0, "K"),
                                 "tolerance": {"dp": 0.02e9, "dt": 1.0, "reason": "toy: set before measuring"}}]
        return rec

    def test_meets_within_tolerance(self):
        from solver import material_registry as mr
        self.assertIsNone(mr.triple_point_misses(self._rec(), "toy.yaml"))

    def test_shifted_declared_curve_stops(self):
        from solver import material_registry as mr
        got = mr.triple_point_misses(self._rec(vi_vii=2.3e9), "toy.yaml")
        self.assertEqual(got.id, "material.triple_point_miss")
        self.assertIn("('VI', 'VII')", got.evidence["why"])

    def test_bracket_stays_inside_both_windows(self):
        """c8 on 81b42e17: printed 2.216 GPa with dp 56 MPa puts p + 2dp = 2.328 GPa past water1's window (2.3 GPa)
        and its knots; the bracket is clipped, the crossing (2.2049 GPa) lies inside, so the point passes. Windows
        that share no P near the point are a miss by name."""
        from solver import material_registry as mr
        rec = self._rec(p_tp=2.216e9)
        rec["triple_points"][0]["tolerance"]["dp"] = 56.0e6
        self.assertIsNone(mr.triple_point_misses(rec, "toy.yaml"))
        rec["phases"][0]["window"]["p_max"] = 2.0e9
        got = mr.triple_point_misses(rec, "toy.yaml")
        self.assertEqual(got.id, "material.triple_point_miss")
        self.assertIn("share no P", got.evidence["why"])

    def test_printed_point_off_the_min_g_boundary_stops(self):
        """Curves moved with the point, so only the min-G boundary (2.2049 GPa) misses 2.3 GPa."""
        from solver import material_registry as mr
        rec = self._rec(p_tp=2.3e9, vi_vii=2.3e9)
        rec["boundaries"][1]["curve"]["p0"] = const(2.3e9, "Pa")
        got = mr.triple_point_misses(rec, "toy.yaml")
        self.assertEqual(got.id, "material.triple_point_miss")
        self.assertIn("min-G boundary water1–VI", got.evidence["why"])


class SourceSeamRules(unittest.TestCase):
    """Phase-2 design note 5: the load rules of a source seam in T, with the binding SEAM_NIL (r2 SB1)."""

    @staticmethod
    def _rec(**over):
        lo = {"id": "ih_cold", "window": {"p_min": 0.0, "p_max": 2.1e8, "t_min": 0.0, "t_max": 130.0},
              "field": {"kind": "sourced"}}
        hi = {"id": "Ih", "window": {"p_min": 1e5, "p_max": 3e8, "t_min": 130.0, "t_max": 273.16},
              "field": {"kind": "gibbs"}}
        seam = {"between": ["ih_cold", "Ih"], "t": const(130.0, "K"),
                "sampling": {"p_min": 1e5, "p_max": 1.9e8, "dp": 1e7}, "nil": dict(mr.SEAM_NIL, reason="r")}
        seam.update(over)
        return {"phases": [lo, hi], "source_seams": [seam]}

    def test_good_seam_and_each_control(self):
        mr._source_seams(self._rec(), "toy.yaml")
        bad = (("windows don't meet at t", self._rec(t=const(140.0, "K"))),
               ("upper phase first", self._rec(between=["Ih", "ih_cold"])),
               ("unknown id", self._rec(between=["ih_cold", "XI"])),
               ("sampling outside both windows", self._rec(sampling={"p_min": 1e5, "p_max": 2.5e8, "dp": 1e7})),
               ("nil raised by the record", self._rec(nil=dict(mr.SEAM_NIL, rho=1e-3, reason="r"))))
        for name, rec in bad:
            with self.subTest(name), self.assertRaises(mr._Stop) as cm:
                mr._source_seams(rec, "toy.yaml")
            self.assertEqual(cm.exception.stop.id, "material.source_seam")
        rec = self._rec()
        rec["phases"][0]["field"]["kind"] = "gibbs"
        with self.assertRaises(mr._Stop):                      # two gibbs phases of one pin: a min-G boundary
            mr._source_seams(rec, "toy.yaml")


class SimonCurve(unittest.TestCase):
    """2-24 S2: the branched Simon–Glatzel melting line's load rules."""

    @staticmethod
    def curve():
        def br(p0, t0, a, c):
            return {"p0": const(p0, "Pa"), "t0": const(t0, "K"), "a": const(a, "Pa"), "c": const(c, "1")}
        kink = mv.simon_p(br(2.0e9, 300.0, 1.5e9, 2.5), 800.0)
        return {"form": "simon", "branches": [br(2.0e9, 300.0, 1.5e9, 2.5), br(kink, 800.0, 2.0e10, 1.3)],
                "t_min": const(300.0, "K"), "t_max": const(1800.0, "K")}

    def test_good_curve_and_each_control(self):
        mr._curves({"boundaries": [{"curve": self.curve()}]}, "toy.yaml")

        def step(c):
            c["branches"][1]["p0"]["value"] *= 1.0 + 1e-6

        def order(c):
            c["branches"].reverse()

        def falling(c):
            c["branches"][0]["a"]["value"] *= -1.0

        def early(c):
            c["t_min"]["value"] = 290.0

        def empty(c):
            c["branches"] = []

        def no_range(c):
            c.pop("t_max")
        for edit in (step, order, falling, early, empty, no_range):
            c = self.curve()
            edit(c)
            with self.subTest(edit.__name__), self.assertRaises(mr._Stop):
                mr._curves({"boundaries": [{"curve": c}]}, "toy.yaml")


class SourceSeamHalfOpen(unittest.TestCase):
    """Phase-2 design note 5: exactly t belongs to the upper side of a source seam; just below, the lower side."""

    def test_t_belongs_to_the_upper_side(self):
        rec = field_record()
        rec["phases"][2]["window"]["t_min"] = 300.0                    # VII: T ≥ 300 K
        lo = copy.deepcopy(rec["phases"][2])
        lo.update(id="VII_cold")
        lo["window"] = dict(lo["window"], t_min=250.0, t_max=300.0)
        rec["phases"].append(lo)
        p = 5.0e9
        v = mv.RecordView(rec, T)
        got = v._field_at(p, 300.0)
        self.assertIsInstance(got, st.Stop)                           # control: without the seam, an overlap at t
        self.assertEqual(got.record.refusal, "material.field_overlap")
        rec["source_seams"] = [{"between": ["VII_cold", "VII"], "t": const(300.0, "K")}]
        v = mv.RecordView(rec, T)
        self.assertEqual(v._field_at(p, 300.0).id, "VII")
        self.assertEqual(v._field_at(p, 299.9999).id, "VII_cold")
        self.assertEqual(v._field_at(p, 300.0001).id, "VII")


class SharedCurveEnd(unittest.TestCase):
    """2-24 A: two liquids on one printed melting line share its physical end (material_registry._curve_ends)."""

    def record(self):
        rec = field_record()
        c = rec["boundaries"][1]["curve"]
        c["t_min_end"] = {"kind": "physical", "reason": "toy", "source": {"formula": "toy"}}
        rec["triple_points"] = [{"phases": ["water1", "VI", "VII"], "p": const(2.2e9, "Pa"), "t": const(250.0, "K"),
                                 "tolerance": {"dp": 1e7, "dt": 1.0, "reason": "toy"}}]
        rec["boundaries"].append({"between": ["water2", "VII"], "kind": "melting", "curve": copy.deepcopy(c)})
        return rec

    def test_the_twin_shares_the_end(self):
        mr._curve_ends(self.record(), "toy.yaml")

    def test_another_curve_or_another_solid_does_not(self):
        def other_curve(r):
            r["boundaries"][2]["curve"]["p0"] = const(2.21e9, "Pa")

        def other_solid(r):
            r["boundaries"][2]["between"] = ["water2", "VIII"]

        def no_triple(r):
            r["triple_points"] = []
        for edit in (other_curve, other_solid, no_triple):
            rec = self.record()
            edit(rec)
            with self.subTest(edit.__name__), self.assertRaises(mr._Stop):
                mr._curve_ends(rec, "toy.yaml")


class DeepWater(unittest.TestCase):
    """2-24 S1 and S2 on the shipped h2o record, read directly (board 2-24 registrations)."""

    @classmethod
    def setUpClass(cls):
        from pathlib import Path

        import yaml
        f = Path(mr.__file__).parent / "materials" / "h2o.yaml"
        cls.rec = yaml.safe_load(f.read_text(encoding="utf-8"))
        cls.v = mv.RecordView(cls.rec, T)

    def ph(self, p, t):
        got = self.v._phase_at(p, t)
        return got.record.refusal if isinstance(got, st.Stop) else got.id

    def test_phases_where_the_record_refused(self):
        for p, t, want in ((2.35e9, 380.0, "water2"), (4.3e9, 499.0, "water2"), (4.5e9, 499.0, "vii_x"), (2.3e9, 380.0, "water1"),
                           (2.35e9, 356.0, "vii_x"), (2.26e9, 356.0, "vii_x"), (2.25e9, 300.0, "vii_x"),
                           (3.0e9, 501.0, "water2"), (1.0e10, 720.0, "water2"), (1.2e10, 700.0, "vii_x"),
                           (2.0e9, 500.0, "water1"), (2.0e9, 500.1, "water2_hot"), (2.3e9, 1800.0, "water2_hot"),
                           (1.0e8, 1800.0, "water2_hot"), (9.99e7, 500.1, "water95"), (9.99e7, 508.9, "water95"), (1.0e8, 500.1, "water2_hot"),
                           (9.0e7, 600.0, "water95"), (9.0e7, 1300.0, "input.material_out_of_data"), (1.0e9, 1900.0, "input.material_out_of_data"),
                           (1.0e10, 1900.0, "input.material_out_of_data"), (5.0e10, 1500.0, "vii_x")):
            with self.subTest(p=p, t=t):
                self.assertEqual(self.ph(p, t), want)

    def test_ice_vii_below_the_grid_answers_and_says_so(self):
        for t in (300.0, 354.0):
            rho, dtdp, notes = self.v.state(2.3e9, t)
            self.assertTrue(1500.0 < rho < 1700.0 and dtdp > 0.0)
            self.assertTrue(any("1530" in getattr(n, "text", "") for n in notes))
        self.assertFalse(any("1530" in getattr(n, "text", "") for n in self.v.state(6.0e9, 300.0)[2]))

    def test_the_two_liquids_meet_without_an_event(self):
        """Design note 8: nothing is left to land at 2.30 GPa, at 500 K or at the hot liquid's floor."""
        from solver import events
        self.assertFalse([p for p in self.v.seams() if abs(p - 2.3e9) < 1.0 or p in (1.0e8, 3.0e6)])
        self.assertEqual([b for _t, b in self.v.source_seams()], [("ih_cold", "Ih")])
        self.assertEqual(self.ph(math.nextafter(2.3e9, math.inf), 400.0), "water2")
        names = [e.name for e in events.record_events(self.v)]
        self.assertEqual(len(names), len(set(names)))

    def test_the_melting_line_is_the_declared_one(self):
        """Its anchor, its kink and its end: R14-08's triple point, 14.6 GPa on the lower branch, 54 GPa."""
        c = self.rec["boundaries"][0]["curve"]
        pb = lambda t: self.v.boundary_pressure(c, t)                                      # noqa: E731
        self.assertEqual(pb(355.0), 2.216e9)
        self.assertAlmostEqual(pb(837.02) / 1e9, 14.6, places=3)
        self.assertAlmostEqual(pb(1863.0) / 1e9, 53.98, places=2)
        self.assertIsNone(pb(1864.0))
        self.assertEqual(c, self.rec["boundaries"][1]["curve"])

    def test_the_two_liquids_share_one_event_at_ice_vii(self):
        """Design notes 6 and 7: the crossing carries the latent heat, one event for both pairs and ice VI's leg; in the lid each stays terminal."""
        from solver import events
        got = {e.name: e.terminal for e in events.record_events(self.v) if e.name.endswith("vii_x")}
        self.assertEqual(got, {"melt:water1+water2|VI+vii_x": False, "phase:VI|vii_x": False})


if __name__ == "__main__":
    unittest.main()
