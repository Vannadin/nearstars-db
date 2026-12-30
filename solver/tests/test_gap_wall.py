# 단계 A 틈새 사격·가장 가까운 벽 시험 — 사격은 매 스캔 뒤(F12 가 판정), 틈새 문제의 이름, 공개 기록, 벽 추세는 스캔 점에서·도달 확인
"""prereg-gap-wall (frozen f786704e, 68 CLEAR 08699f14) with post-freeze note 1: G1–G4 (gap shots after every scan,
named, disclosed), W1–W4 (the nearest-wall trend on scan points with a reach check), and review 2's T-02 (the halving
loop's other branches and its bound).

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_gap_wall
"""
import collections
import itertools
import math
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from solver import closure as cl, context, from_v1, material_view as mv, refusals, solve as sv
from solver import stepper as st


def _deep(x, top=43.0):
    return st.Stop("refused", {"p": 3.5e11 * (top / x)})          # too deep: P above a material's top


def _shallow(x, bottom=46.0):
    return st.Stop("refused", {"p": 1.2e10 * (bottom / x)})       # too shallow: P under its bottom


def F_root_and_pair(x):
    """68's probe: a solvable gap at 43–46 between opposite walls, and a solved branch with its own root at 80."""
    if x < 43.0:
        return _deep(x)
    if x <= 46.0:
        return x - 44.0
    if x <= 70.0:
        return _shallow(x)
    return x - 80.0


def _only_when_nothing_solved(saved):
    """The mutant R2-R-S-01 named: shoot the gaps only when no scan point solved."""
    def mutant(F, trials, lo, hi):
        if any(t.F is not None for t in trials if t.kind == "scan"):
            return []
        return saved(F, trials, lo, hi)
    return mutant


class GapShotsAfterEveryScan(unittest.TestCase):
    def test_g1_a_gap_root_beside_a_scan_root_is_two_roots_and_disclosed(self):
        """G1: the scan brackets 80; the gap shot finds 44, so the outcome is two_roots, the gap's entry names 44 as
        its root and the kind without it as root. Control: the «only when nothing solved» mutant gives root [80]."""
        out = cl.solve_scalar(F_root_and_pair, 1.0, 100.0)
        self.assertEqual(out.kind, "two_roots")
        self.assertEqual(sorted(round(r, 9) for r in out.roots), [44.0, 80.0])
        (g,) = out.detail["gaps"]
        self.assertTrue(g["solved"])
        self.assertEqual([round(r, 9) for r in g["roots_from_gap"]], [44.0])
        self.assertEqual((g["outcome_kind"], g["kind_without"]), ("two_roots", "root"))
        self.assertGreater(g["calls"], g["shots"])           # the gap's walls and Brent trials count too
        xs = [t.x for t in out.trials]
        self.assertIn(g["lo"], xs); self.assertIn(g["hi"], xs)   # the bounding scan points are trials …
        self.assertEqual(g["calls"], sum(1 for x in xs if g["lo"] < x < g["hi"]))   # … and not counted (68 on B1)
        with mock.patch.object(cl, "_gap_shots", _only_when_nothing_solved(cl._gap_shots)):
            no = cl.solve_scalar(F_root_and_pair, 1.0, 100.0)
        self.assertEqual((no.kind, [round(r, 9) for r in no.roots]), ("root", [80.0]))

    def test_g1_no_gap_no_entry(self):
        """A scan with no opposite-wall pair shoots nothing and discloses an empty list."""
        out = cl.solve_scalar(lambda x: x - 50.0, 1.0, 100.0)
        self.assertEqual((out.kind, out.detail["gaps"]), ("root", []))

    def test_g2_two_roots_reach_solve_two_roots_with_both(self):
        """G2: G1's outcome, mapped by solve's outcome step, is solve.two_roots with both roots (F12's input), and
        the gap's trace is recorded. F12 itself runs only without fixture views; it keeps its own tests."""
        out = cl.solve_scalar(F_root_and_pair, 1.0, 100.0)
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        rec = []
        orig = context.SolveContext.record
        def spy(self, kind, **data):
            rec.append((kind, data))
            return orig(self, kind, **data)
        with mock.patch.object(cl, "solve_scalar", return_value=out), \
                mock.patch.object(context.SolveContext, "record", spy):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertEqual(got.id, "solve.two_roots")
        self.assertEqual(sorted(round(r, 9) for r in got.evidence["roots"]), [44.0, 80.0])
        gaps = [d for k, d in rec if k == "gap_shots"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["kind_without"], "root")

    def test_g3_a_brent_problem_in_a_gap_is_named(self):
        """G3: a Brent problem whose bracket lies in a shot gap gives NoAnswer unconverged with pass_kind «gap» and x
        inside the gap. Control: with in_gap blinded the tag is absent."""
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        trials = [cl.Trial(42.0, None, _deep(42.0), "scan"), cl.Trial(44.0, 1.0, None, "gap"),
                  cl.Trial(47.0, None, _shallow(47.0), "scan"), cl.Trial(79.0, -1.0, None, "scan"),
                  cl.Trial(81.0, 1.0, None, "scan")]
        out = cl.Outcome("unconverged", roots=[80.0], walls=[], trials=trials,
                         detail={"problems": [("unconverged", 44.5, 0.3)], "lo": 1.0, "hi": 100.0, "n_scan": 17,
                                 "gaps": [{"lo": 42.0, "hi": 47.0, "shots": 1, "solved": True}]})
        with mock.patch.object(cl, "solve_scalar", return_value=out):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertEqual((got.reason, got.evidence.get("pass_kind"), got.evidence.get("x")),
                         ("unconverged", "gap", 44.5))
        with mock.patch.object(cl, "solve_scalar", return_value=out), \
                mock.patch.object(cl, "in_gap", lambda x, gaps: False):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertNotIn("pass_kind", got.evidence)

    def test_r_s_05_a_no_solved_refusal_naming_a_gap_shot_says_gap(self):
        """R2-R-S-05 (68 B1 on 6c42834b): nothing solves and the narrowest opposite-wall pair's lower side is a gap
        shot: the refusal names it with pass_kind «gap». Mutant: always «scan»."""
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        node = {"m": 1.0, "r": 1.0, "P": 3.5e11, "T": 6000.0}
        rec = mv.RecordRefusal("fe_core_planted", 3.5e11, 6000.0, "input.material_out_of_data", "planted")
        def ref(x, p):
            return cl.Trial(x, None, st.Stop("refused", mv.RecordRefusal("fe_core_planted", p, 6000.0, rec.refusal,
                                                                         "planted"), dict(node, P=p)), "scan")
        trials = [ref(1.0, 3.0e11), cl.Trial(2.0, None, st.Stop("refused", rec, node), "gap"), ref(3.5, 1.4e10)]
        out = cl.Outcome("no_solved", walls=[], trials=trials, detail={"gaps": []})
        with mock.patch.object(cl, "solve_scalar", return_value=out):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertEqual((got.evidence["x"], got.evidence["pass_kind"]), (2.0, "gap"))

    def test_g4_gap_is_a_registered_pass_kind(self):
        """G4 (R2-R-S-05): «gap» is a pass kind the registry accepts."""
        self.assertIn("gap", refusals.PASS_KINDS)
        refusals.no_answer("unconverged", "closure", budget_name="CLOSE_ITERS", budget_value=cl.CLOSE_ITERS,
                           last_residual=0.1, x=1.0, pass_kind="gap")


class GapHalvingLoop(unittest.TestCase):
    """Review 2 T-02: the planted gap test ends after two shots; the loop's other branches and its bound."""

    @staticmethod
    def _pair():
        return [cl.Trial(10.0, None, _deep(10.0, 10.0), "scan"), cl.Trial(40.0, None, _shallow(40.0, 40.0), "scan")]

    def test_a_shot_refusing_on_the_shallow_side_moves_the_upper_end(self):
        """A shot refusing opposite to the lower end (too shallow) replaces the upper end; the next shot lies between
        the lower end and it."""
        seen = []
        def F(x):
            seen.append(x)
            return _shallow(x, 40.0) if len(seen) == 1 else x - 15.0
        trials = self._pair()
        (g,) = cl._gap_shots(F, trials, 1.0, 100.0)
        self.assertEqual((g["shots"], g["solved"]), (2, True))
        self.assertAlmostEqual(seen[0], 20.0)
        self.assertTrue(10.0 < seen[1] < seen[0])

    def test_a_shot_refusing_on_the_deep_side_moves_the_lower_end(self):
        """The elif: a shot refusing like the lower end (too deep) replaces the lower end."""
        seen = []
        def F(x):
            seen.append(x)
            return _deep(x, 10.0 * 3.0) if len(seen) == 1 else x - 30.0
        (g,) = cl._gap_shots(F, self._pair(), 1.0, 100.0)
        self.assertEqual((g["shots"], g["solved"]), (2, True))
        self.assertTrue(seen[0] < seen[1] < 40.0)

    def test_a_shot_opposite_to_neither_end_stops(self):
        """The else-break: a shot refusing at a P that pairs with neither end (another material) ends the gap."""
        def F(x):
            return st.Stop("refused", {"p": 1.0e11, "material_id": "other"})
        (g,) = cl._gap_shots(F, self._pair(), 1.0, 100.0)
        self.assertEqual((g["shots"], g["solved"]), (1, False))

    def test_the_shot_budget_bounds_a_gap_that_never_solves(self):
        """GAP_SHOTS: a gap whose shots keep refusing on alternating sides stops after GAP_SHOTS shots."""
        n = []
        def F(x):
            n.append(x)
            return _shallow(x, 40.0) if len(n) % 2 else _deep(x, 1.0e3)
        (g,) = cl._gap_shots(F, self._pair(), 1.0, 100.0)
        self.assertEqual((g["shots"], g["solved"], len(n)), (cl.GAP_SHOTS, False, cl.GAP_SHOTS))


def _t(x, F, kind="scan"):
    return cl.Trial(x, F, None if F is not None else st.Stop("refused"), kind)


def _old_nearest_wall(out):
    """The rule before prereg-gap-wall (5c79511f), for W1's and W2's controls: the trend on the wall's nearest solved
    trial and the next one, with no reach check."""
    order = sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x)
    best = None
    for w in out.walls:
        sgn = 1.0 if w.solved_side > w.x else -1.0
        side = sorted((t for t in order if t.F is not None and (t.x - w.x) * sgn > 0.0), key=lambda t: abs(t.x - w.x))
        if not side:
            continue
        a = side[0]
        b = side[1] if len(side) > 1 and not any(min(side[0].x, side[1].x) < t.x < max(side[0].x, side[1].x)
                                                  and t.F is None for t in order) else None
        if b is None or abs(a.F) >= abs(b.F):
            continue
        across = next((t for t in sorted((t for t in order if (t.x - w.x) * sgn < 0.0), key=lambda t: abs(t.x - w.x))
                       if t.F is not None), None)
        if across is not None and across.F * a.F > 0.0:
            continue
        if best is None or abs(a.F) < best[0]:
            best = (abs(a.F), w)
    return None if best is None else best[1]


class NearestWallOnScanPoints(unittest.TestCase):
    wall = cl.Wall(3.0, st.Stop("refused"), 2.99)

    def _out(self, trials, lo=0.5, hi=10.0):
        return NS(kind="no_bracket", trials=trials, walls=[self.wall], roots=[], detail={"lo": lo, "hi": hi})

    def test_w1_the_trend_is_read_on_scan_points_not_on_wall_trials(self):
        """W1: the scan points fall toward the wall while the wall bisection's last two trials rise (noise): the
        wall is named. Reversed: none. Control: the old rule reads the wall trials and answers the other way both
        times."""
        falls = self._out([_t(1.0, 1.0), _t(2.0, 0.5), _t(2.98, 0.30, "wall"), _t(2.99, 0.31, "wall"),
                           _t(3.0, None, "wall"), _t(4.0, None)])
        self.assertIs(sv._nearest_wall(falls), self.wall)
        self.assertIsNone(_old_nearest_wall(falls))
        rises = self._out([_t(1.0, 0.5), _t(2.0, 1.0), _t(2.98, 0.31, "wall"), _t(2.99, 0.30, "wall"),
                           _t(3.0, None, "wall"), _t(4.0, None)])
        self.assertIsNone(sv._nearest_wall(rises))
        self.assertIs(_old_nearest_wall(rises), self.wall)

    def test_w2_the_linear_zero_must_not_land_past_the_refusing_stretch(self):
        """W2: the scan points fall toward the wall, but F's linear zero lies past the next solved trial across the
        wall: none (no_bracket stands), and the wall is logged for W5. With the far end beyond the zero: the wall.
        Control: the old rule names the wall in the first case."""
        far = [_t(1.0, 1.0), _t(2.0, 0.9), _t(3.0, None, "wall"), _t(4.0, None), _t(5.0, -0.2)]
        log = []
        self.assertIsNone(sv._nearest_wall(self._out(far, hi=20.0), log))
        self.assertEqual([round(e["d"], 9) for e in log], [9.0])
        self.assertEqual(log[0]["far_end"], 5.0)
        self.assertIs(_old_nearest_wall(self._out(far, hi=20.0)), self.wall)
        open_end = [_t(1.0, 1.0), _t(2.0, 0.9), _t(3.0, None, "wall"), _t(4.0, None)]
        self.assertIsNone(sv._nearest_wall(self._out(open_end, hi=8.0)))      # range end 8: zero at 11 lies past it
        self.assertIs(sv._nearest_wall(self._out(open_end, hi=20.0)), self.wall)

    def test_w1b_a_solved_trial_past_a_refusing_one_is_not_the_stretchs(self):
        """§2.2 step 1 (68 B1 on 6c42834b; review 2 T-03): the stretch stops at a refusing trial. Here the stretch
        holds one scan point (2.5) and a wall trial (2.0), so the trend is read on them and falls toward the wall.
        Counting the scan point at 1.0, beyond the refusing 1.5, would read 2.5 and 1.0 instead, where |F| rises.
        Mutant: drop the refused-between filter (None)."""
        out = self._out([_t(1.0, 0.2), _t(1.5, None), _t(2.0, 1.0, "wall"), _t(2.5, 0.5), _t(3.0, None, "wall"),
                         _t(4.0, None)])
        self.assertIs(sv._nearest_wall(out), self.wall)

    def test_w2b_a_zero_short_of_the_wall_is_a_minimum_not_a_wall(self):
        """Gap-wall note 2: the scan points fall toward the wall, but F's linear zero lands inside the solved stretch,
        short of the wall (|F| has a minimum there and rises again toward the wall: the ClosureRoundTrip wrong-sign
        control's shape). None; no_bracket stands. Mutant: drop the lower bound (the wall is named)."""
        out = self._out([_t(1.0, 1.0), _t(2.0, 0.4), _t(2.5, 0.05, "wall"), _t(2.9, 0.2, "wall"),
                         _t(3.0, None, "wall"), _t(4.0, None)])
        self.assertIsNone(sv._nearest_wall(out))

    def test_w3_a_short_stretch_reads_its_ends_only_when_wide_enough(self):
        """W3: one scan point and a wall trial far enough apart give the trend; two trials closer than
        NOISE_STOP_MIN_WIDTH·|x| give none."""
        one = self._out([_t(1.0, None), _t(2.0, 0.5), _t(2.9, 0.3, "wall"), _t(3.0, None, "wall"), _t(4.0, None)])
        self.assertIs(sv._nearest_wall(one), self.wall)
        hair = self._out([_t(1.0, None), _t(2.9, 0.31, "wall"), _t(2.9 + 1e-7, 0.30, "wall"),
                          _t(3.0, None, "wall"), _t(4.0, None)])
        self.assertIsNone(sv._nearest_wall(hair))

    def test_w5_solve_records_the_reach_fallback(self):
        """W5's count: a no_bracket outcome whose wall fails the reach alone is recorded as nearest_wall_reach and
        stays solve.no_bracket."""
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        node = {"m": 1.0, "r": 1.0, "P": 1.0e11, "T": 3000.0}
        stop = st.Stop("refused", mv.RecordRefusal("fe_prem_legacy", 1.1e11, 3010.0, "input.material_out_of_data",
                                                   "planted"), node)
        trials = [_t(1.0, 1.0), _t(2.0, 0.9), cl.Trial(3.0, None, stop, "wall"), cl.Trial(4.0, None, stop, "scan")]
        out = cl.Outcome("no_bracket", roots=[], walls=[cl.Wall(3.0, stop, 2.0)], trials=trials,
                         detail={"problems": [], "lo": 0.5, "hi": 8.0, "n_scan": 17})   # zero at 11, past 8
        rec = []
        orig = context.SolveContext.record
        def spy(self, kind, **data):
            rec.append((kind, data))
            return orig(self, kind, **data)
        with mock.patch.object(cl, "solve_scalar", return_value=out), \
                mock.patch.object(context.SolveContext, "record", spy):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertEqual(got.id, "solve.no_bracket")
        self.assertEqual([d["wall"] for k, d in rec if k == "nearest_wall_reach"], [3.0])
        # board 2-89 §3: the refusal also says where the solved radii end, with the wall's own refusal
        self.assertIn("풀리는 반지름은 3 m 에서 끝난다 — solve.material_record", got.text)
        self.assertIn("planted", got.text)

    def test_wall_end_of_a_closure_that_is_not_the_radius(self):
        """Board 2-89 §3: Mars closes on a density factor near 1. Its wall is said as that value, not as a radius in metres."""
        body, _aside = from_v1.load_v1("engine/bodies/mars.yaml")
        self.assertNotEqual(body.closure.kind, "R")
        stop = st.Stop("refused", mv.RecordRefusal("fe_prem_legacy", 1.1e11, 3010.0, "input.material_out_of_data", "planted"),
                       {"m": 1.0, "r": 1.0, "P": 1.0e11, "T": 3000.0})
        out = cl.Outcome("no_bracket", roots=[], walls=[cl.Wall(1.03, stop, 1.02)],
                         trials=[_t(1.0, 1.0), _t(1.02, 0.9), cl.Trial(1.03, None, stop, "wall"), cl.Trial(1.04, None, stop, "scan")],
                         detail={"problems": [], "lo": 0.95, "hi": 1.05, "n_scan": 17})
        with mock.patch.object(cl, "solve_scalar", return_value=out):
            got, _w = sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)
        self.assertEqual((got.id, got.evidence["closure_kind"]), ("solve.no_bracket", body.closure.kind))
        self.assertIn("풀리는 닫힘 값은 1.03 에서 끝난다 — solve.material_record", got.text)
        self.assertNotIn("풀리는 반지름은", got.text)

    def test_wall_end_names_the_wall_beside_the_smallest_f(self):
        """Board 2-89 §3: of two walls the one whose nearest solved trial has the smallest |F|, at a tie the smaller radius; a wall
        without a refusal id says its reason. The id and the evidence stay. No wall: the text as it was."""
        ref = refusals.make("solve.no_bracket", "core", x=None, closure_kind="R", pass_kind="scan", x_lo=1.0, x_hi=9.0, F_lo=None,
                            F_hi=0.5, n_scan=17, walls=[], solved_regions=[])
        a, na = NS(id="wall.a", text="text a"), refusals.no_answer("unconverged", "core", budget_name="WALL_SHOTS", budget_value=1,
                                                                    last_residual=None, x=6.0, pass_kind="wall")
        out = lambda fa, fb: NS(trials=[_t(1.0, None), _t(3.0, fa), _t(5.0, fb), _t(8.0, None)])          # noqa: E731
        ends = [(6.0, na), (2.0, a)]
        for fa, fb, said in ((0.1, 0.2, "2 m 에서 끝난다 — wall.a: text a"), (0.3, -0.2, "6 m 에서 끝난다 — no answer, unconverged: " + na.text),
                             (0.2, -0.2, "2 m 에서 끝난다 — wall.a: text a")):
            got = sv._with_wall_end(ref, ends, out(fa, fb))
            self.assertTrue(got.text.startswith(ref.text) and got.text.endswith(said), got.text)
            self.assertEqual((got.id, got.evidence), (ref.id, ref.evidence))
        self.assertIs(sv._with_wall_end(ref, [], out(0.1, 0.2)), ref)


def _iron(x):
    return st.Stop("refused", {"p": 7.4e9, "material_id": "iron"})


def _rock(x):
    return st.Stop("refused", {"p": 1.35e13, "material_id": "rock"})


def F_two_materials(x):
    """2-51's shape: rock refuses below 43, iron above 46, the root at 44 between two refusing scan points."""
    return _rock(x) if x < 43.0 else _iron(x) if x > 46.0 else x - 44.0


def _by_x(x, stop):
    return "low" if x < 44.0 else "high"


class SideShots(unittest.TestCase):
    """2-51: two neighbouring refusals of different materials that point at each other are shot between."""

    def test_the_root_between_two_materials_is_found_and_disclosed(self):
        """B1's shape. Controls: without `side`, and with a budget of 0, the scan ends no_solved."""
        out = cl.solve_scalar(F_two_materials, 1.0, 100.0, side=_by_x)
        self.assertEqual((out.kind, [round(r, 9) for r in out.roots]), ("root", [44.0]))
        (g,) = out.detail["gaps"]
        self.assertEqual((g["by"], g["solved"], g["kind_without"]), ("side", True, "no_solved"))
        self.assertLessEqual(g["shots"], cl.SIDE_SHOTS)
        self.assertEqual(cl.solve_scalar(F_two_materials, 1.0, 100.0).kind, "no_solved")
        with mock.patch.object(cl, "SIDE_SHOTS", 0):
            self.assertEqual(cl.solve_scalar(F_two_materials, 1.0, 100.0, side=_by_x).kind, "no_solved")

    def test_a_scan_with_a_root_never_asks(self):
        """B4 by design: with one root or two, `side` is not called and the trials are the same."""
        for F in (lambda x: x - 50.0, F_root_and_pair, lambda x: _iron(x) if x > 60.0 else x - 20.0):
            asked = []
            got = cl.solve_scalar(F, 1.0, 100.0, side=lambda x, stop: asked.append(x) or "low")
            was = cl.solve_scalar(F, 1.0, 100.0)
            self.assertIn(got.kind, ("root", "two_roots"))
            self.assertEqual(asked, [])
            self.assertEqual([(t.x, t.F, t.kind) for t in got.trials], [(t.x, t.F, t.kind) for t in was.trials])

    def test_a_solved_stretch_without_a_root_still_opens_the_pair(self):
        """no_bracket: a solved stretch with no sign change elsewhere does not hide the pair."""
        def F(x):
            return x if x > 80.0 else F_two_materials(x)
        self.assertEqual(cl.solve_scalar(F, 1.0, 100.0).kind, "no_bracket")
        out = cl.solve_scalar(F, 1.0, 100.0, side=_by_x)
        self.assertEqual((out.kind, [round(r, 9) for r in out.roots]), ("root", [44.0]))
        self.assertEqual([g["kind_without"] for g in out.detail["gaps"]], ["no_bracket"])

    def test_only_low_under_high_opens(self):
        """B3, B5, B9: no side on either end, the same side on both, or the two swapped: nothing is shot."""
        for lo, hi in ((None, "high"), ("low", None), (None, None), ("low", "low"), ("high", "high"), ("high", "low")):
            out = cl.solve_scalar(F_two_materials, 1.0, 100.0, side=lambda x, stop: lo if x < 44.0 else hi)
            self.assertEqual((out.kind, out.detail["gaps"]), ("no_solved", []), (lo, hi))

    def test_the_budget_is_the_pass_s_not_the_pair_s(self):
        """B6: two pairs that never solve share SIDE_SHOTS; a shot without a side ends its pair."""
        def F(x):
            return _rock(x)
        def side(x, stop):
            return "low" if x < 10.0 or 40.0 <= x < 60.0 else "high"
        out = cl.solve_scalar(F, 1.0, 100.0, side=side)
        self.assertEqual(out.kind, "no_solved")
        self.assertEqual(sum(1 for t in out.trials if t.kind == "gap"), cl.SIDE_SHOTS)
        ends = {t.x for t in out.trials if t.kind == "scan"}
        out = cl.solve_scalar(F, 1.0, 100.0, side=lambda x, stop: _by_x(x, stop) if x in ends else None)
        self.assertEqual([g["shots"] for g in out.detail["gaps"]], [1])

    def test_the_ends_move_to_the_shots(self):
        """A «low» shot becomes the lower end and a «high» one the upper: the shots close in on 44."""
        out = cl.solve_scalar(_rock, 1.0, 100.0, side=_by_x)
        shots = [t.x for t in out.trials if t.kind == "gap"]
        gap = [abs(math.log(x / 44.0)) for x in shots]
        self.assertEqual(len(shots), cl.SIDE_SHOTS)
        self.assertLess(gap[-1], math.log(100.0) / 16 / 2 ** (cl.SIDE_SHOTS - 1))


class _Toy:
    """A material: density rho(p, t), answering for p_lo ≤ p ≤ p_hi only."""
    def __init__(self, rho, p_lo=0.0, p_hi=math.inf):
        self.rho, self.p_lo, self.p_hi = rho if callable(rho) else (lambda p, t: rho), p_lo, p_hi

    def state(self, p, t, guess):
        return (self.rho(p, t), 0.0, ()) if self.p_lo <= p <= self.p_hi else st.Stop("refused", {"p": p})


def _toy_side(layers, state, views, kind="R", jumps=None, t_pot=None):
    """`layers`: (id, mass fraction or None, thermal[, own potential temperature]) from the centre; the id «lid» has the
    lid's role, and a pair (kind, value) in place of the fraction is that extent."""
    def extent(v):
        if isinstance(v, tuple):
            return NS(kind=v[0], value=v[1])
        return None if v is None else NS(kind="mass_fraction", value=v)
    ls = tuple(NS(id=i, role="lid" if i == "lid" else "mantle", thermal=th, extent=extent(v),
                  params={sv.OWN_T_POT: own[0]} if own else None) for i, v, th, *own in layers)
    body = NS(name="toy", layers=ls, mass=6.0e24, closure=NS(kind=kind, layer=None), jumps=jumps or {}, boundaries=(),
              surface=NS(t_pot=t_pot))
    return sv._trial_side(body, views, 7.0e6, st.Stop("refused", {}, state))


def _node(m, r, p=1.0e10, t=1000.0):
    return {"m": m, "r": r, "P": p, "T": t}


class TrialSide(unittest.TestCase):
    """2-51: the direction is read from the state a refused pass had reached, for any order of layers."""
    ONE = (("a", None, "adiabatic"),)
    TWO = (("core", 0.5, "adiabatic"), ("top", None, "adiabatic"))

    @staticmethod
    def _m(rho, r):
        return 4.0 / 3.0 * math.pi * rho * r ** 3

    def test_too_large_and_too_small(self):
        v = {"a": _Toy(4000.0, p_hi=1.0e12)}
        self.assertEqual(_toy_side(self.ONE, _node(self._m(1000.0, 6.0e6), 6.0e6), v), "high")
        self.assertIsNone(_toy_side(self.ONE, _node(self._m(3000.0, 6.0e6), 6.0e6), v))
        self.assertEqual(_toy_side(self.ONE, _node(6.0e24, 2.0e6), v), "low")       # P_c at least 6e12 Pa
        self.assertIsNone(_toy_side(self.ONE, _node(6.0e24, 2.0e6), {"a": _Toy(4000.0)}))  # no top: no «too small»

    def test_a_material_that_never_answers_gives_no_side(self):
        """An innermost material out of its T range everywhere is no ceiling in P."""
        v = {"a": _Toy(4000.0, p_lo=2.0, p_hi=1.0)}
        self.assertIsNone(_toy_side(self.ONE, _node(6.0e24, 2.0e6), v))
        self.assertIsNone(_toy_side(self.ONE, _node(self._m(1000.0, 6.0e6), 6.0e6), v))

    def test_a_dense_shell_over_a_light_layer_is_not_called_too_large(self):
        """B7: 8000 kg/m³ over 3000 at the right radius, the node in the shell. Ed. 1's test read the node's own density."""
        r1, r0 = 6.0e6, 5.8e6
        shell = 4.0 / 3.0 * math.pi * 8000.0 * (r1 ** 3 - r0 ** 3)
        m = self._m(3000.0, r0) + shell
        layers = (("core", self._m(3000.0, r0) / 6.0e24, "adiabatic"), ("top", None, "adiabatic"))
        v = {"core": _Toy(3000.0), "top": _Toy(8000.0)}
        self.assertLess(3.0 * m / (4.0 * math.pi * r1 ** 3), sv.SIDE_MARGIN * 8000.0)     # the margin alone would not save it
        self.assertIsNone(_toy_side(layers, _node(m, r1), v))

    def test_a_layer_already_passed_does_not_count(self):
        """Below its base a light top layer is no longer ahead, so the core alone is asked."""
        v = {"core": _Toy(8000.0), "top": _Toy(1000.0)}
        r = 6.0e6
        self.assertEqual(_toy_side(self.TWO, _node(0.49 * 6.0e24, 1.2 * r), v), "high")
        self.assertIsNone(_toy_side(self.TWO, _node(0.6 * 6.0e24, 1.2 * r), v))

    def test_a_buried_layer_that_thins_when_hot_gives_no_side(self):
        """Directing 12-23: water under another layer may be far hotter than the node, and thinner than the margin allows."""
        thin = _Toy(lambda p, t: 1000.0 if t <= 1000.0 else 300.0)
        thick = _Toy(lambda p, t: 1000.0 if t <= 1000.0 else 600.0)
        state = _node(0.6 * 6.0e24, 2.0e7)
        self.assertIsNone(_toy_side(self.TWO, state, {"core": thin, "top": _Toy(4000.0)}))
        self.assertEqual(_toy_side(self.TWO, state, {"core": thick, "top": _Toy(4000.0)}), "high")
        self.assertEqual(_toy_side(self.ONE, state, {"a": thin}), "high")     # its own layer: along its own adiabat

    def test_a_material_that_refuses_at_the_node_is_asked_deeper(self):
        """The fe_prem case: no density at 7.4 GPa, 7200 kg/m³ from the first pressure it answers at."""
        v = {"a": _Toy(7200.0, p_lo=5.0e10, p_hi=1.2e13)}
        self.assertEqual(_toy_side(self.ONE, _node(9.7e23, 9.58e6, 7.39e9, 2747.0), v), "high")

    # ── a lid carved out of its mantle, and a layer on its own adiabat (2-51 note 3) ─────────────────────────────────
    LID = ("lid", ("derived_thickness", None), "conductive")
    ROCK = (("core", 0.3, "adiabatic"), ("mantle", None, "adiabatic"))

    def test_a_carved_lid_is_ahead_at_its_top_and_behind_below_it(self):
        """The lid's mass is the mantle's: a dry body, one under an ocean, and one under a crust given by its depth."""
        v = {k: _Toy(8000.0) for k in ("core", "mantle", "lid", "water", "crust")}
        M, big = 6.0e24, 2.0e7
        wet = (("core", 0.3, "adiabatic"), ("mantle", 0.5, "adiabatic"), self.LID, ("water", None, "adiabatic"))
        for name, layers, top in (("dry", (*self.ROCK, self.LID), M), ("wet", wet, 0.8 * M)):
            with self.subTest(name):
                self.assertIsNone(_toy_side(layers, _node(top, big), v))
                self.assertIsNone(_toy_side(layers, _node(top * (1.0 - 1e-14), big), v))      # a landed mass, rounded
                self.assertEqual(_toy_side(layers, _node(top * (1.0 - 1e-7), big), v), "high")
        crust = (*self.ROCK, self.LID, ("crust", ("depth_from_surface", 1.0e5), "conductive"))
        self.assertIsNone(_toy_side(crust, _node(0.9 * M, 6.9e6), v))                          # x is 7000 km: at the Moho
        self.assertEqual(_toy_side(crust, _node(4.0e24, 6.8e6), v), "high")                    # below it, still in the mantle

    def test_a_declared_lid_and_a_derived_one_are_read_alike(self):
        v = {k: _Toy(8000.0) for k in ("core", "mantle", "lid")}
        for lid in (self.LID, ("lid", ("depth_from_surface", 1.0e5), "conductive")):
            self.assertIsNone(_toy_side((*self.ROCK, lid), _node(6.0e24, 2.0e7), v))
            self.assertEqual(_toy_side((*self.ROCK, lid), _node(5.0e24, 2.0e7), v), "high")

    def test_a_layer_on_its_own_adiabat_is_asked_at_its_own_temperature(self):
        """A mantle under a cold ocean: at four times the ocean's 280 K it is dense, at its own 1600 K it is not."""
        v = {"core": _Toy(9000.0), "mantle": _Toy(lambda p, t: 4000.0 if t < 1500.0 else 300.0), "water": _Toy(1000.0)}
        state = _node(6.0e24 * 0.95, 1.5e7, t=280.0)             # mean density 403: under half of 1000 and of 4000
        def layers(*own):
            return (("core", 0.3, "adiabatic"), ("mantle", 0.5, "adiabatic", *own), ("water", None, "adiabatic"))
        self.assertEqual(_toy_side(layers(), state, v, t_pot=280.0), "high")
        self.assertIsNone(_toy_side(layers(1600.0), state, v, t_pot=280.0))
        self.assertIsNone(_toy_side(layers(), state, v, t_pot=280.0, jumps={"mantle/water": 1320.0}))    # as before

    def test_the_mantle_at_the_oceans_floor_is_asked_at_its_own_temperature(self):
        """A mantle whose start is refused leaves the floor's mass with the ocean's T: the mantle is the outermost ahead."""
        v = {"core": _Toy(9000.0), "mantle": _Toy(lambda p, t: 4000.0 if t < 1500.0 else 300.0), "water": _Toy(1000.0)}
        floor, r = 6.0e24 * 0.8, 1.5e7                           # mean density 340 at the floor
        def side(m, *own):
            return _toy_side((("core", 0.3, "adiabatic"), ("mantle", 0.5, "adiabatic", *own), ("water", None, "adiabatic")),
                             _node(m, r, t=280.0), v, t_pot=280.0)
        for m in (floor * (1.0 + 1e-6), floor, floor * (1.0 - 1e-6)):
            with self.subTest(m / floor):
                self.assertEqual(side(m), "high")
                self.assertIsNone(side(m, 1600.0))

    def test_too_small_asks_the_innermost_at_its_own_temperature_too(self):
        """The core answers everywhere from 1500 K up and only below 0.1 TPa when colder; the node is the ocean's."""
        class Core(_Toy):
            def state(self, p, t, guess):
                return st.Stop("refused", {"p": p}) if t < 1500.0 and p > 1.0e11 else super().state(p, t, guess)
        v = {"core": Core(9000.0), "mantle": _Toy(4000.0), "water": _Toy(1000.0)}
        state = _node(6.0e24 * 0.95, 4.0e6, t=280.0)             # the centre pressure is at least 3.4e11 Pa
        def layers(*own):
            return (("core", 0.3, "adiabatic"), ("mantle", 0.5, "adiabatic", *own), ("water", None, "adiabatic"))
        self.assertEqual(_toy_side(layers(), state, v, t_pot=280.0), "low")
        self.assertIsNone(_toy_side(layers(1600.0), state, v, t_pot=280.0))

    def test_too_small_asks_the_innermost_at_the_nodes_temperature_too(self):
        """The other way round: the core answers everywhere when colder than 1500 K and only below 0.1 TPa when hotter."""
        class Core(_Toy):
            def state(self, p, t, guess):
                return st.Stop("refused", {"p": p}) if t >= 1500.0 and p > 1.0e11 else super().state(p, t, guess)
        v = {"core": Core(9000.0), "mantle": _Toy(4000.0), "water": _Toy(1000.0)}
        layers = (("core", 0.3, "adiabatic"), ("mantle", 0.5, "adiabatic", 1600.0), ("water", None, "adiabatic"))
        self.assertIsNone(_toy_side(layers, _node(6.0e24 * 0.95, 4.0e6, t=280.0), v, t_pot=280.0))
        self.assertEqual(_toy_side(layers, _node(6.0e24 * 0.95, 4.0e6, t=1600.0), v, t_pot=280.0), "low")

    def test_a_declared_jump_adds_to_the_nodes_temperature_and_never_cools(self):
        """The node at 2000 K, far under the surface's 280 K: the jump is added to the node's T, not to the surface's."""
        layers = (("core", 0.3, "adiabatic"), ("mantle", None, "adiabatic"))
        state = _node(6.0e24 * 0.95, 1.5e7, t=2000.0)
        def side(thin_from, **jumps):
            v = {"core": _Toy(lambda p, t: 9000.0 if t < thin_from else 300.0), "mantle": _Toy(4000.0)}
            return _toy_side(layers, state, v, t_pot=280.0, jumps={"core/mantle": j for j in jumps.values()})
        self.assertEqual(side(1.0e4), "high")                     # asked up to 4 × 2000 K
        self.assertIsNone(side(1.0e4, jump=1000.0))               # up to 4 × 3000 K; from the surface only 4 × 2000 K
        self.assertIsNone(side(6.0e3, jump=-1000.0))              # a colder inner side is asked at the node's T, as before

    def test_no_side_without_a_state_or_for_another_closure(self):
        v = {"a": _Toy(4000.0)}
        light = _node(self._m(1000.0, 6.0e6), 6.0e6)
        self.assertEqual(_toy_side(self.ONE, light, v), "high")
        self.assertIsNone(_toy_side(self.ONE, None, v))
        self.assertIsNone(_toy_side(self.ONE, dict(light, T=None), v))
        self.assertIsNone(_toy_side(self.ONE, light, v, kind="composition"))
        self.assertIsNone(_toy_side((("a", None, "conductive"),), light, v))


class SidesInTheOutcome(unittest.TestCase):
    """2-51: a scan without a root names the pair where the refusals turn; a root from the pair says so."""

    @staticmethod
    def _stop(mid, p):
        return st.Stop("refused", mv.RecordRefusal(mid, p, 2000.0, "input.material_out_of_data", "planted"),
                       _node(5.0e24, 6.0e6, p, 2000.0))

    @staticmethod
    def _input_stop():
        """A stop that maps to an input refusal, whose id takes no `scan_sides`."""
        return st.Stop("lid_input", {"layer_id": "lid", "field": "depth", "value": 7.0e6}, _node(5.0e24, 6.0e6, 1.0e10, 2000.0))

    def _solve(self, sides, gaps=(), mids=("rock", "rock", "iron"), xs=(5.0e6, 7.8e6, 11.6e6)):
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        trials = [cl.Trial(x, None, self._input_stop() if mid == "input" else self._stop(mid, 1.0e10), "scan") for x, mid in zip(xs, mids)]
        out = cl.Outcome("no_solved", walls=[], trials=trials, detail={"gaps": list(gaps)})
        with mock.patch.object(cl, "solve_scalar", return_value=out), \
                mock.patch.object(sv, "_trial_side", lambda b, v, x, stop: sides[xs.index(x)]):
            return sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)[0]

    def test_the_refusal_names_the_pair(self):
        got = self._solve((None, None, "high"))
        s = got.evidence["scan_sides"]
        self.assertEqual((s["lo"], s["hi"], s["lo_side"], s["hi_side"], s["shots"]), (7.8e6, 11.6e6, None, "high", 0))
        self.assertEqual((got.evidence["x"], got.evidence["material_id"]), (7.8e6, "rock"))   # not the lowest radius
        self.assertIn("7800.0 km", got.text); self.assertIn("시험하지 않았다", got.text)
        got = self._solve(("low", "low", "high"), [{"lo": 7.8e6, "hi": 11.6e6, "shots": 6, "solved": False}])
        self.assertEqual(got.evidence["scan_sides"]["shots"], 6)
        self.assertIn("6 번 더 시험했으나", got.text)

    def test_one_shared_reason_is_said(self):
        got = self._solve((None, None, None), mids=("rock",) * 3)
        self.assertEqual(dict(got.evidence["scan_sides"]), {"one_refusal": "solve.material_record"})
        self.assertIn("전부 같은 이유", got.text)

    def test_the_advice_points_where_an_answer_can_be(self):
        """Every combination of the three radii's verdicts: the advice lies below the lowest «too large» and above the
        highest «too small», and none is given without a verdict (64's hold: high, none, high named a pair above)."""
        xs, told = (5.0e6, 7.8e6, 11.6e6), collections.Counter()
        for sides in itertools.product(("low", None, "high"), repeat=3):
            got = self._solve(sides); s = got.evidence["scan_sides"]
            top = min((x for x, d in zip(xs, sides) if d == "high"), default=None)       # an answer is below this
            low = max((x for x, d in zip(xs, sides) if d == "low" and (top is None or x < top)), default=None)
            with self.subTest(sides=sides):
                if top == xs[0]:
                    told["below"] += 1
                    self.assertEqual((s["too_large_from"], got.evidence["x"]), (top, xs[0]))
                    self.assertIn("아래 끝을 낮춰", got.text)
                elif top is not None:
                    self.assertEqual((s["hi"], got.evidence["x"]), (top, s["lo"]))
                    self.assertEqual(xs.index(s["lo"]) + 1, xs.index(top))
                    between = s["lo"] == low
                    told["between" if between else "under"] += 1
                    self.assertEqual("이 사이로 좁혀" in got.text, between)
                    self.assertEqual("위 끝을 그 아래로 낮춰" in got.text, not between)
                elif low == xs[-1]:
                    told["above"] += 1
                    self.assertEqual((s["too_small_to"], got.evidence["x"]), (low, xs[0]))
                    self.assertIn("위 끝을 높여", got.text)
                elif low is not None:
                    told["beyond"] += 1
                    nxt = xs[xs.index(low) + 1]
                    self.assertEqual((s["too_small_below"], s["next"], got.evidence["x"]), (low, nxt, nxt))
                    for x in (low, nxt):
                        self.assertIn(f"{x / 1e3:.1f} km", got.text)
                    self.assertIn("그 사이는 시험하지 않았다", got.text); self.assertIn(f"아래 끝이 {low / 1e3:.1f} km 보다 낮으면 그 값으로 올려", got.text)
                    self.assertIn("위 끝보다 위에 있을 수도 있다. 위 끝을 높이거나", got.text)          # nothing was «too large»: the answer can lie above the range
                    self.assertNotIn("이 사이로 좁혀", got.text)
                else:
                    told["none"] += 1
                    self.assertEqual(dict(s), {"one_refusal": "solve.material_record"})
        self.assertEqual(told, {"below": 9, "between": 5, "under": 5, "above": 4, "beyond": 3, "none": 1})

    def test_too_small_up_to_here_survives_an_input_refusal(self):
        """2-60: the next radius names the refusal only if its id takes the evidence; else the «too small» one does; with
        neither, the refusal is today's, untouched."""
        got = self._solve(("low", "low", None), mids=("rock", "rock", "input"))
        s = got.evidence["scan_sides"]
        self.assertEqual((got.id, got.evidence["x"], s["too_small_below"], s["next"]), ("solve.material_record", 7.8e6, 7.8e6, 11.6e6))
        self.assertEqual(s["next_refusal"], "input.extent_invalid")
        got = self._solve(("low", None, None), mids=("input", "rock", "rock"))
        self.assertEqual((got.id, got.evidence["x"]), ("solve.material_record", 7.8e6))
        got = self._solve(("low", None, None), mids=("input", "input", "rock"))
        self.assertEqual(got.id, "input.extent_invalid"); self.assertNotIn("scan_sides", got.evidence)

    def _no_bracket(self, solved_at, sides):
        """Four radii, one of them solved, with the refused ones' walls in the evidence."""
        body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
        xs, stop = (5.0e6, 7.8e6, 11.6e6, 1.5e7), self._stop("rock", 1.0e10)
        trials = [cl.Trial(x, 1.0, None, "scan") if x == solved_at else cl.Trial(x, None, stop, "scan") for x in xs]
        out = cl.Outcome("no_bracket", walls=[cl.Wall(7.8e6, stop, solved_at)], trials=trials, detail={"gaps": []})
        with mock.patch.object(cl, "solve_scalar", return_value=out), mock.patch.object(sv, "_straddled_wall", return_value=None), \
                mock.patch.object(sv, "_nearest_wall", return_value=None), \
                mock.patch.object(sv, "_trial_side", lambda b, v, x, stop: sides[xs.index(x)]):
            return sv._solve(body, context.Options(sensitivity_dt=0.0), None, None, None)[0]

    def test_a_scan_with_walls_carries_the_pair(self):
        """The walls in the evidence are frozen by then; making the refusal again from them raised."""
        got = self._no_bracket(1.5e7, (None, "low", "high", None))
        self.assertEqual((got.id, got.evidence["scan_sides"]["lo"], got.evidence["scan_sides"]["hi"]), ("solve.no_bracket", 7.8e6, 11.6e6))
        self.assertEqual(got.evidence["walls"][0]["x"], 7.8e6)
        self.assertIn("이 사이로 좁혀", got.text)

    def test_a_solved_radius_speaks_for_itself_at_the_ends(self):
        for solved_at, sides in ((1.5e7, ("high", None, "high", None)), (5.0e6, (None, None, None, "low")),
                                (1.5e7, ("low", "low", None, None))):
            got = self._no_bracket(solved_at, sides)
            self.assertEqual(got.id, "solve.no_bracket"); self.assertNotIn("scan_sides", got.evidence)

    def test_a_refusal_that_carries_no_scan_is_left_as_it_is(self):
        """Every registered id either takes `scan_sides` or passes through untouched (an input refusal: test_s10's
        crust deeper than the lid raised here before)."""
        sides, plain = {"one_refusal": "input.extent_invalid"}, 0
        for id, e in refusals.REGISTRY.items():
            if "scan_sides" not in e.optional:
                ref = NS(id=id, evidence={})
                self.assertIs(sv._with_sides(ref, sides), ref, id)
                plain += 1
            else:
                self.assertTrue(id.startswith("solve."), id)
        self.assertGreater(plain, 10)

    def test_a_root_from_the_pair_carries_a_note(self):
        x = (7.8e6, 11.6e6)
        out = cl.Outcome("root", roots=[8.07e6], trials=[cl.Trial(q, None, self._stop("rock", 1.0e10), "scan") for q in x],
                         detail={"gaps": [{"lo": x[0], "hi": x[1], "shots": 1, "solved": True, "by": "side",
                                           "kind_without": "no_solved", "roots_from_gap": [8.07e6]}]})
        (n,) = sv._side_gap_notes(out, "b", "R")
        self.assertEqual((n.kind, n.fields["lo"], n.fields["hi"], n.fields["shots"], n.fields["kind_without"]),
                         ("radius_scan_gap", *x, 1, "no_solved"))
        self.assertIn("not proven", n.text)
        out.detail["gaps"][0].pop("by")
        self.assertEqual(sv._side_gap_notes(out, "b", "R"), [])


if __name__ == "__main__":
    unittest.main()
