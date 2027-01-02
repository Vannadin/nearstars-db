# 근 찾기 시험 — 거절 시행은 벽, 벽 위치, 두 근 보고, 벽 찾기 시행의 부호 바뀜 합류(N4) (등록 S3)
"""S3 acceptance of rewrite/phase1-a1-impl.frozen.md, each with its negative control.

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_closure
"""
import types
import unittest
from unittest import mock

from solver import closure
from solver import stepper as st

WALL = 3.0


def refusing_above(f):
    return lambda x: st.Stop("domain", {"x": x}) if x >= WALL else f(x)


def escalating(F, lo, hi):
    """The forbidden policy: the first refusing trial ends the solve."""
    for x in closure.scan_points(lo, hi):
        v = F(x)
        if isinstance(v, st.Stop):
            return closure.Outcome("refused", detail={"stop": v})
    return closure.solve_scalar(F, lo, hi)


def finds_root_beside_wall(solver) -> bool:
    out = solver(refusing_above(lambda x: x - 2.0), 1.0, 10.0)
    return out.kind == "root" and abs(out.roots[0] - 2.0) <= closure.CLOSE_TOL * 2.0 * 10


def _mars_shipped():
    """The shipped mars assemblage record with its table (the engine branch without records has none)."""
    from solver import material_registry as mr
    reg = mr.load()
    if not isinstance(reg, mr.Registry):          # a refused registry is an error by name, never a skip (E24 rule 7)
        raise RuntimeError(f"the registry refused: {reg.id} {dict(reg.evidence)}")
    return "silicate_slb_mars_khan2022" in reg.tables

class Walls(unittest.TestCase):
    def test_root_on_solved_side_and_wall_located(self):
        out = closure.solve_scalar(refusing_above(lambda x: x - 2.0), 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertAlmostEqual(out.roots[0], 2.0, delta=2.0 * closure.CLOSE_TOL * 10)
        self.assertEqual(len(out.walls), 1)
        w = out.walls[0]
        self.assertLessEqual(abs(w.x - WALL), w.tol * WALL)                 # note 15 §1: its own tolerance
        self.assertLess(w.solved_side, WALL)
        self.assertGreaterEqual(w.x, WALL)

    def test_control_escalation_fails(self):
        self.assertTrue(finds_root_beside_wall(closure.solve_scalar))
        self.assertFalse(finds_root_beside_wall(escalating))

    def test_no_bracket_names_walls(self):
        out = closure.solve_scalar(refusing_above(lambda x: x + 1.0), 1.0, 10.0)
        self.assertEqual(out.kind, "no_bracket")
        self.assertEqual(len(out.walls), 1)

    def test_nothing_solves(self):
        out = closure.solve_scalar(lambda x: st.Stop("domain", {}), 1.0, 10.0)
        self.assertEqual(out.kind, "no_solved")


class TwoRoots(unittest.TestCase):
    def test_u_shape_reports_both(self):
        out = closure.solve_scalar(lambda x: (x - 2.0) * (x - 5.0), 1.0, 10.0)
        self.assertEqual(out.kind, "two_roots")
        self.assertEqual(len(out.roots), 2)
        self.assertAlmostEqual(min(out.roots), 2.0, delta=1e-10)
        self.assertAlmostEqual(max(out.roots), 5.0, delta=1e-10)

    def test_control_single_root_is_not_two(self):
        out = closure.solve_scalar(lambda x: x - 2.0, 1.0, 10.0)
        self.assertEqual(out.kind, "root")


class N4(unittest.TestCase):
    """The only sign change lies between a scan point and a wall-location trial: F = 2.92 − x, wall at 3.0.
    The scan (17 log points on [1, 10]) has 2.74 (F > 0) next to 3.16 (wall); no scan pair changes sign."""
    F = staticmethod(refusing_above(lambda x: 2.92 - x))

    def test_wall_trials_join_the_search(self):
        out = closure.solve_scalar(self.F, 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertAlmostEqual(out.roots[0], 2.92, delta=1e-10)

    def test_control_without_wall_trials_misses(self):
        out = closure.solve_scalar(self.F, 1.0, 10.0, use_wall_trials=False)
        self.assertEqual(out.kind, "no_bracket")


class BrentRefusal(unittest.TestCase):
    """A refusal met inside a Brent bracket is a wall: located, split, re-searched (r2 B3)."""

    @staticmethod
    def island(lo, hi, f):
        return lambda x: st.Stop("domain", {"x": x}) if lo < x < hi else f(x)

    def test_island_around_the_only_root(self):
        F = self.island(4.00, 4.05, lambda x: x - 4.02)
        out = closure.solve_scalar(F, 1.0, 10.0)
        self.assertNotEqual(out.kind, "root")          # the root sits inside the refusing island: not solvable
        self.assertEqual(out.roots, [])
        self.assertGreaterEqual(len(out.walls), 2)      # both island edges located
        self.assertTrue(all(w.located for w in out.walls))

    def test_island_beside_a_root_and_a_clean_root(self):
        F = self.island(4.03, 4.06, lambda x: (x - 4.02) * (x - 8.0))
        out = closure.solve_scalar(F, 1.0, 10.0)
        self.assertEqual(out.kind, "two_roots")
        self.assertAlmostEqual(min(out.roots), 4.02, delta=1e-10)
        self.assertAlmostEqual(max(out.roots), 8.0, delta=1e-10)


class NonFinite(unittest.TestCase):
    def test_none_residual_is_a_wall_not_solved(self):
        F = lambda x: None if x >= WALL else x - 2.0
        out = closure.solve_scalar(F, 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        w = out.walls[0]
        self.assertLess(w.solved_side, WALL)
        self.assertGreaterEqual(w.x, WALL)
        self.assertEqual(w.stop.kind, "no_residual")

    def test_wall_shots_exhausted_is_flagged(self):
        import solver.closure as c
        saved = c.WALL_SHOTS
        try:
            c.WALL_SHOTS = 2
            out = c.solve_scalar(refusing_above(lambda x: x - 2.0), 1.0, 10.0)
            self.assertFalse(out.walls[0].located)
        finally:
            c.WALL_SHOTS = saved


class MaterialWall(unittest.TestCase):
    """S3 through the real chain: a material refusing above a pressure, rhs → stepper → closure (r2 N7)."""

    def test_root_found_beside_a_pressure_wall(self):
        import math
        from solver import rhs
        M, rho0 = 5.0e24, 5000.0
        r_true = (3 * M / (4 * math.pi * rho0)) ** (1 / 3)
        p_c = 3 * rhs.G * M ** 2 / (8 * math.pi * r_true ** 4)

        class Capped:
            def state(self, p, t, guess):
                return st.Stop("domain", {"p": p}) if p > 1.5 * p_c else (rho0, 0.0)

        def F(R):
            res = rhs.inward_pass(Capped(), M, R, 0.0, 0.0, rho0)
            return res.F if res.F is not None else res.stop

        out = closure.solve_scalar(F, 0.5 * r_true, 2.0 * r_true)
        self.assertEqual(out.kind, "root")
        self.assertLess(abs(out.roots[0] - r_true) / r_true, 1e-10)
        self.assertGreaterEqual(len(out.walls), 1)
        self.assertEqual(escalating(F, 0.5 * r_true, 2.0 * r_true).kind, "refused")   # control: escalation fails here


class MaxSplits(unittest.TestCase):
    def test_split_budget_gives_unconverged(self):
        import solver.closure as c
        scan = set(c.scan_points(1.0, 10.0))
        # inside (1.5, 3) only the scan points solve: Brent's first probe in the bracket around the root 2.0 refuses
        F = lambda x: x - 2.0 if (x in scan or not 1.5 < x < 3.0) else st.Stop("domain", {})
        saved = c.MAX_SPLITS
        try:
            c.MAX_SPLITS = 0
            out = c.solve_scalar(F, 1.0, 10.0)
            self.assertEqual((out.kind, out.detail.get("budget")), ("unconverged", "MAX_SPLITS"))
            c.MAX_SPLITS = 16                            # control: with budget, the split is walled and searched
            out = c.solve_scalar(F, 1.0, 10.0)
            self.assertEqual((out.kind, out.roots), ("no_bracket", []))    # board 2-83: «not unconverged» passed on any other end
        finally:
            c.MAX_SPLITS = saved

    def test_budget_name_is_registered(self):
        from solver import refusals
        self.assertIn("MAX_SPLITS", refusals.NO_ANSWER_BUDGETS)


class ZeroLowerEnd(unittest.TestCase):
    def test_linear_scan_from_zero(self):
        out = closure.solve_scalar(lambda x: x - 0.39, 0.0, 0.6)
        self.assertEqual(out.kind, "root")
        self.assertAlmostEqual(out.roots[0], 0.39, delta=1e-12)
        pts = closure.scan_points(0.0, 0.6)
        self.assertEqual((pts[0], pts[-1]), (0.0, 0.6))


class IsolatedRefusal(unittest.TestCase):
    """A1 impl note 8 (directing 2026-10-10): a refusal is a wall only when a confirming shot further from the solved
    side also refuses. Plants mirror Earth 2064.76 K: one unlanded event at a single x inside a solved stretch.
    Controls: a genuine wall is still located and still refuses; with CONFIRM_FRAC 0 (no confirming step) the planted
    point becomes a wall again."""

    WALL = 2.0                                    # genuine: every x < 2 refuses
    ROOT = 5.0

    def _F(self, isolated):
        def F(x):
            if x < self.WALL or x == isolated:
                return st.Stop("chatter", {"x": x})
            return x - self.ROOT
        return F

    def test_isolated_scan_point_beside_root(self):
        xs = closure.scan_points(1.0, 10.0)
        iso = min((x for x in xs if x > self.ROOT), key=lambda x: x - self.ROOT)
        out = closure.solve_scalar(self._F(iso), 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertAlmostEqual(out.roots[0], self.ROOT, delta=1e-9)
        self.assertIn("isolated", [t.kind for t in out.trials if t.x == iso])
        self.assertTrue(any(abs(w.x - self.WALL) <= w.tol * self.WALL for w in out.walls))   # control: genuine wall

    def test_isolated_bisection_shot_above_the_wall(self):
        xs = closure.scan_points(1.0, 10.0)
        bad = max(x for x in xs if x < self.WALL)
        ok = min(x for x in xs if x >= self.WALL)
        while True:                               # the first bisection shot that would solve: plant the failure there
            xm = 0.5 * (bad + ok)
            if xm < self.WALL:
                bad = xm
                continue
            iso = xm
            break
        out = closure.solve_scalar(self._F(iso), 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertIn("isolated", [t.kind for t in out.trials if t.x == iso])
        walls = [w for w in out.walls if w.located]
        self.assertTrue(walls and all(abs(w.x - self.WALL) <= w.tol * self.WALL for w in walls), walls)
        orig = closure.CONFIRM_FRAC, closure.CONFIRM_MIN    # control: unconfirmed, the wall lands on the planted point
        closure.CONFIRM_FRAC, closure.CONFIRM_MIN = 0.0, 0.0
        try:
            out0 = closure.solve_scalar(self._F(iso), 1.0, 10.0)
        finally:
            closure.CONFIRM_FRAC, closure.CONFIRM_MIN = orig
        self.assertTrue(any(abs(w.x - iso) <= 1e-5 * iso for w in out0.walls), out0.walls)

    def test_control_without_confirmation_the_point_is_a_wall(self):
        xs = closure.scan_points(1.0, 10.0)
        iso = min((x for x in xs if x > self.ROOT), key=lambda x: x - self.ROOT)
        orig = closure.CONFIRM_FRAC, closure.CONFIRM_MIN
        closure.CONFIRM_FRAC, closure.CONFIRM_MIN = 0.0, 0.0       # the confirming shot is the same x: it refuses
        try:
            out = closure.solve_scalar(self._F(iso), 1.0, 10.0)
        finally:
            closure.CONFIRM_FRAC, closure.CONFIRM_MIN = orig
        self.assertNotIn("isolated", [t.kind for t in out.trials])
        self.assertTrue(any(abs(w.x - iso) <= 1e-5 * iso for w in out.walls))


class _Mat:
    """A stand-in for legacy_materials.MaterialRefusal (kind, material_id)."""
    def __init__(self):
        self.kind, self.material_id = "PhaseGap", "planted"


class ReasonMustMatch(unittest.TestCase):
    """r2 on d031605b: a wall needs a confirming shot refusing for the same reason. A landing failure (chatter) just
    above a genuine material wall (refused, PhaseGap), within δ of it, so that the confirming shot lands in the wall,
    is isolated, and the located wall carries the material reason. Controls: without reason matching the failure is
    the wall again; a genuine chatter-only wall still stands with its chatter reason."""

    def _plant(self):
        """(iso, wall): iso is the first wall-bisection shot that would solve above a wall at 2; the genuine wall is
        then moved just below iso, within the confirming step, so the confirming shot from iso refuses."""
        xs = closure.scan_points(1.0, 10.0)
        bad, ok = max(x for x in xs if x < 2.0), min(x for x in xs if x >= 2.0)
        while True:
            xm = 0.5 * (bad + ok)
            if xm < 2.0:
                bad = xm
                continue
            return xm, xm - 0.1 * closure.CONFIRM_FRAC * (ok - xm)

    def _F(self, iso, wall, below):
        def F(x):
            if x < wall:
                return below
            if x == iso:
                return st.Stop("chatter", {"cap_name": "EVENT_REWALKS"})
            return x - 5.0
        return F

    def test_wall_carries_the_material_reason(self):
        iso, wall = self._plant()
        out = closure.solve_scalar(self._F(iso, wall, st.Stop("refused", _Mat())), 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertIn("isolated", [t.kind for t in out.trials if t.x == iso])
        walls = [w for w in out.walls if w.located]
        self.assertTrue(walls and all(abs(w.x - wall) <= w.tol * wall for w in walls), walls)
        self.assertTrue(all(closure.reason(w.stop)[0] == "refused" for w in walls), [w.stop for w in walls])

    def test_control_without_reason_matching_the_failure_is_the_wall(self):
        iso, wall = self._plant()
        orig = closure.reason
        closure.reason = lambda stop: ()                   # every refusal «matches»: d031605b's behaviour
        try:
            out = closure.solve_scalar(self._F(iso, wall, st.Stop("refused", _Mat())), 1.0, 10.0)
        finally:
            closure.reason = orig
        self.assertTrue(any(w.x == iso and w.stop.kind == "chatter" for w in out.walls), out.walls)

    def test_control_genuine_chatter_wall_stands(self):
        iso, wall = self._plant()
        out = closure.solve_scalar(self._F(iso, wall, st.Stop("chatter", {"cap_name": "EVENT_REWALKS"})), 1.0, 10.0)
        walls = [w for w in out.walls if w.located]
        self.assertTrue(walls and all(closure.reason(w.stop) == ("chatter", "EVENT_REWALKS") for w in walls))
        self.assertEqual(out.kind, "root")


class OneReasonIsOneWall(unittest.TestCase):
    """Board 2-87: two neighbouring passes refused for the same reason are a wall where the first one stands, with one confirming
    shot. A pass just under the wall that ran out of steps instead (the ending before 2-87) moved the wall one shot outward."""
    WALL = 2.0
    ENDS = st.Stop("refused", _Mat())

    def _F(self, creep):
        """Refused below the wall; within `creep` of it from below the pass runs out of steps."""
        def F(x):
            if x >= self.WALL:
                return x - 5.0
            return self.ENDS if self.WALL - x > creep else st.Stop("max_steps", {"budget": 200000})
        return F

    def chain(self, creep):
        trials, x = [], self.WALL - 0.004
        trials.append(closure.Trial(x, None, self._F(creep)(x), "wall"))
        what, at, stop = closure._confirm_chain(self._F(creep), x, trials[0].stop, self.WALL + 0.996, 1.0, 10.0, trials)
        return what, at == x, stop.kind, [t.kind for t in trials]

    def test_the_same_reason_is_a_wall_without_the_outward_shot(self):
        self.assertEqual(self.chain(0.0), ("wall", True, "refused", ["wall", "confirm"]))

    def test_another_reason_moves_it_one_shot_outward(self):
        self.assertEqual(self.chain(0.005), ("wall", False, "refused", ["isolated", "confirm", "confirm"]))

    def test_mutant_no_two_refusals_share_a_reason(self):
        real, n = closure.reason, iter(range(10 ** 6))
        with mock.patch.object(closure, "reason", real):
            self.assertEqual(self.chain(0.0)[:2], ("wall", True))
        with mock.patch.object(closure, "reason", lambda stop: next(n)):
            self.assertEqual(self.chain(0.0)[:2], ("wall", False))

    def test_the_whole_search_finds_the_same_wall_and_root_by_other_radii(self):
        one = closure.solve_scalar(self._F(0.0), 1.0, 10.0)
        shot = next(i for i, t in enumerate(one.trials) if t.kind == "confirm" and any(u.kind == "wall" for u in one.trials[:i]))
        x, out = [t.x for t in one.trials[:shot] if t.kind == "wall" and t.F is None][-1], one.trials[shot].x      # 2-100: the stage's last refusal and its first confirming shot
        two = closure.solve_scalar(self._F(self.WALL - 0.5 * (x + out)), 1.0, 10.0)      # the band ends between the two shots
        self.assertIn("isolated", [t.kind for t in two.trials if t.x == x])
        self.assertNotIn("isolated", [t.kind for t in one.trials])
        self.assertNotEqual([t.x for t in one.trials], [t.x for t in two.trials])
        for o in (one, two):
            self.assertEqual(o.kind, "root")
            self.assertAlmostEqual(o.roots[0], 5.0, delta=1e-9)
            self.assertTrue(o.walls and all(w.located and abs(w.x - self.WALL) <= w.tol * self.WALL for w in o.walls), o.walls)


def mutant(name, old, new):
    """closure's function `name` with one piece of its source replaced."""
    import inspect
    src = inspect.getsource(getattr(closure, name))
    assert src.count(old) == 1, (name, old, src.count(old))
    space = dict(vars(closure))
    exec(src.replace(old, new), space)
    return space[name]


class LateConfirm(unittest.TestCase):
    """Board 2-100: walls confirmed at the end of the stage, and today's search in place of any outcome but one root."""
    LO, HI, R = 318550.0, 191130000.0, 6400000.0
    #: (end, band from, band to): today's search and the two late shots find the root, one shot at the final gap does not
    BANDS = ((6389907.2, 6517076.6, 6517140.6), (6370041.6, 6436301.3, 6436941.3), (6248793.6, 6512187.3, 6518587.3))
    #: today's search finds the root, the late one alone ends without
    LATE_LOSES = (6377021.7, 6396129.3, 6396870.1)
    HOT = st.Stop("chatter", {"cap_name": "EVENT_REWALKS"})

    def _F(self, end, a=1.0, b=0.0, f=None, why=None):
        f = f or (lambda x: (x - self.R) / self.R)
        return lambda x: st.Stop("refused", {"x": 0.0}) if x < end else (why or st.Stop("refused", {"x": 0.0})) if a <= x <= b else f(x)

    def one(self, F, locate, side=None):
        return closure._solve_scalar(F, self.LO, self.HI, closure.N_SCAN, True, side, locate)

    def found(self, out):
        return out.kind == "root" and abs(out.roots[0] / self.R - 1.0) < 1e-6

    def test_a_refused_band_is_not_taken_for_the_end(self):
        late = closure._locate_wall_late
        single = mutant("_locate_wall_late", "(gap, widest) if widest > LATE_SECOND * gap else (gap,)", "(abs(x_bad - x_ok),)")
        for band in self.BANDS:
            with self.subTest(band=band):
                self.assertTrue(self.found(self.one(self._F(*band), late)), "without today's search in its place")
                self.assertTrue(self.found(self.one(self._F(*band), closure._locate_wall)))
                self.assertFalse(self.found(self.one(self._F(*band), single)), "red with one shot at the final gap")

    #: one step of the late way changed → (the piece, its replacement, a band the shipped late search finds the root beside,
    #: the halvings a stage has)
    STEPS = {"the far shot fired after a solved near one": (
                 'if what == "solved":\n                break', 'if what == "solved":\n                continue',
                 (6399690.7, 6401571.7, 6403082.7), 24),
             "refusals a solved shot passed over are kept": (
                 "while len(bads) > 1 and (bads", "while False and (bads", (6399899.1, 6400040.0, 6400058.4), 24),
             "confirming shots counted as halvings": (
                 "            what, xc, _v = _confirm_chain(", "            shots += 1\n            what, xc, _v = _confirm_chain(",
                 (6399899.1, 6400040.0, 6400058.4), 12)}

    def test_each_step_of_the_late_way_is_held_by_a_band(self):
        """Audit 64's three mutants that no test caught (1 Jan)."""
        for name, (old, new, band, shots) in self.STEPS.items():
            with self.subTest(name=name), mock.patch.object(closure, "WALL_SHOTS", shots):
                F = self._F(*band)
                self.assertTrue(self.found(self.one(F, closure._locate_wall_late)))
                self.assertFalse(self.found(self.one(F, mutant("_locate_wall_late", old, new))), "red with the step changed")

    def test_where_the_late_search_finds_no_root_todays_does(self):
        F = self._F(*self.LATE_LOSES)
        self.assertEqual(self.one(F, closure._locate_wall_late).kind, "no_bracket")
        self.assertTrue(self.found(closure.solve_scalar(F, self.LO, self.HI)))
        alone = mutant("solve_scalar", 'if out.kind == "root" and all(w.located for w in out.walls):', "if True:")
        self.assertFalse(self.found(alone(F, self.LO, self.HI)), "red without point 5")

    def test_one_root_with_an_unlocated_end_is_left_to_todays_search(self):
        """Note 4: one root, but the stage's halvings are spent before the end is located."""
        F = self._F(6.3e6)
        with mock.patch.object(closure, "WALL_SHOTS", 3):
            late, today = (self.one(F, way) for way in (closure._locate_wall_late, closure._locate_wall))
            self.assertEqual((late.kind, all(w.located for w in late.walls)), ("root", False))
            self.assertEqual(self.seen(closure.solve_scalar(F, self.LO, self.HI)), self.seen(today))
            without = mutant("solve_scalar", " and all(w.located for w in out.walls)", "")
            self.assertNotEqual(self.seen(without(F, self.LO, self.HI)), self.seen(today), "red without the rule")

    #: (end, band of another reason from, to): the band lies against the end, as on Mars without its crust (note 6)
    TWO_REASONS = ((6273046.0, 6273046.0, 6278349.2), (6382153.9, 6382153.9, 6382160.1),
                   (6444050.935723465, 6444053.280318167, 6444065.578731997))

    def asked(self, search, F):
        """(outcome, the number of radii asked for)"""
        xs = set()
        out = search(lambda x: xs.add(x) or F(x))
        return out, len(xs)

    def test_an_end_of_two_reasons_is_left_at_once(self):
        """Note 6: followed through the change of reason the late search went round until its shots were spent, and a solve
        took three times the passes. Left at the first such shot, it costs at most twelve radii over today's search."""
        whole = lambda F: closure.solve_scalar(F, self.LO, self.HI)
        step = "what, xc, _v = _confirm_chain(F, x_bad, stop_bad, x_bad - d * g, lo, hi, trials, leave_at=1)\n"
        out = '            if what == "solved":\n                break\n'
        followed = mutant("_locate_wall_late", step + out,
                          step.replace(", leave_at=1", "") + out + "            x_bad, stop_bad = xc, _v\n")
        for end, a, b in self.TWO_REASONS:
            root = self.R if end < self.R else 6444646.245662493
            F = self._F(end, a, b, lambda x: x / root - 1.0, self.HOT)
            with self.subTest(end=end):
                with self.assertRaises(closure._ReasonChanged):
                    self.one(F, closure._locate_wall_late)
                today, n = self.asked(lambda G: self.one(G, closure._locate_wall), F)
                got, m = self.asked(whole, F)
                self.assertEqual((today.kind, self.seen(got)), ("root", self.seen(today)))
                self.assertLessEqual(m, n + 12)
                with mock.patch.object(closure, "_locate_wall_late", followed):
                    self.assertGreater(self.asked(whole, F)[1], 1.5 * n, "red when the change of reason is followed")

    def test_a_reason_that_names_the_search_variable_costs_nothing(self):
        """Note 6, the real case: on Mars without its crust x is the core's sulphur, and the refusal names the material with
        its sulphur in it. Every shot is another reason. The late search is left at the scan point's own confirming shot,
        which today's search makes too, so it asks for no radius that today's does not. A chain whose reason changes once and
        then repeats (the 3 Earth-mass bodies of board 2-100) goes on, and keeps the saving."""
        named = lambda x: st.Stop("refused", types.SimpleNamespace(kind="PhaseGap", material_id=f"alloy_{x:.3f}"))
        for side, sign in (("below", 1.0), ("above", -1.0)):
            end = 6.3e6 if side == "below" else 6.45e6
            F = lambda x: sign * (x / self.R - 1.0) if sign * (x - end) >= 0.0 else named(x)
            with self.subTest(side=side):
                today, n = self.asked(lambda G: self.one(G, closure._locate_wall), F)
                got, m = self.asked(lambda G: closure.solve_scalar(G, self.LO, self.HI), F)
                self.assertEqual((today.kind, self.seen(got), m), ("root", self.seen(today), n))
                late = mutant("_solve_scalar", "leave_at=CONFIRM_MAX if locate", "leave_at=0 if locate")
                with mock.patch.object(closure, "_solve_scalar", late):
                    self.assertGreater(self.asked(lambda G: closure.solve_scalar(G, self.LO, self.HI), F)[1], n,
                                       "red when left later")

        xs, end = closure.scan_points(self.LO, self.HI), 6.3e6
        last = max(x for x in xs if x < end)
        F = lambda x: x / self.R - 1.0 if x >= end else named(0.0) if x == last else self.HOT
        today, n = self.asked(lambda G: self.one(G, closure._locate_wall), F)
        got, m = self.asked(lambda G: closure.solve_scalar(G, self.LO, self.HI), F)
        self.assertEqual((today.kind, self.seen(got)[:2]), ("root", self.seen(today)[:2]))
        self.assertLess(m, n)
        early = mutant("_solve_scalar", "leave_at=CONFIRM_MAX if locate", "leave_at=1 if locate")
        with mock.patch.object(closure, "_solve_scalar", early):
            self.assertEqual(self.asked(lambda G: closure.solve_scalar(G, self.LO, self.HI), F)[1], n, "red when left at once")

    def cases(self):
        """name → (F, side, the kind it ends as): every way a search ends without one root, and one only `side` opens."""
        end, flat = 6.3e6, lambda x: 1.0 + (x - self.R) / self.R
        sides = lambda x: st.Stop("refused", {"x": x}) if not 6.35e6 < x < 6.45e6 else (x - self.R) / self.R
        return {"no root": (self._F(end, f=flat), None, "no_bracket"),
                "no root, a band": (self._F(end, 6.9e6, 6.901e6, flat, self.HOT), None, "no_bracket"),
                "an end refused for two reasons": (self._F(end, end, end * (1.0 + 3e-4), flat, self.HOT), None, "no_bracket"),
                "two roots": (self._F(end, f=lambda x: (x - self.R) * (x - 6.301e6) / self.R ** 2), None, "two_roots"),
                "nothing solves": (lambda x: st.Stop("refused", {"x": 0.0}), None, "no_solved"),
                "opened by side": (sides, lambda x, stop: "low" if x < self.R else "high", "root")}

    def seen(self, out):
        return (out.kind, [repr(r) for r in out.roots], repr(out.detail),
                [(repr(w.x), repr(w.solved_side), w.stop.kind, w.located, w.tol) for w in out.walls],
                [(t.kind, repr(t.x), repr(t.F), None if t.stop is None else t.stop.kind) for t in out.trials])

    def differing(self, search):
        bad = []
        for name, (F, side, _) in self.cases().items():
            for shots in (closure.WALL_SHOTS, 3):                  # 3: the ends stay unlocated
                with mock.patch.object(closure, "WALL_SHOTS", shots):
                    try:
                        got = self.seen(search(F, self.LO, self.HI, side=side))
                    except closure._ReasonChanged:
                        got = "left with no search in its place"
                    if got != self.seen(self.one(F, closure._locate_wall, side)):
                        bad.append((name, shots))
        return bad

    def test_any_other_outcome_is_todays_search_called_directly(self):
        for name, (F, side, kind) in self.cases().items():
            self.assertEqual(self.one(F, closure._locate_wall, side).kind, kind, name)
        with mock.patch.object(closure, "WALL_SHOTS", 3):
            self.assertFalse(all(w.located for w in self.one(self.cases()["no root"][0], closure._locate_wall).walls))
        self.assertEqual(self.differing(closure.solve_scalar), [])

    def test_mutants_of_the_fallback_are_red(self):
        for old, new, must in (("side, _locate_wall)", "side, _locate_wall_late)", "no root"),
                               ("side, _locate_wall)", "None, _locate_wall)", "opened by side"),
                               ("_solve_scalar(once, lo, hi, n_scan, use_wall_trials, side,", "_solve_scalar(once, lo, hi, n_scan + 1, use_wall_trials, side,", "two roots")):
            with self.subTest(new=new):
                bad = self.differing(mutant("solve_scalar", old, new))
                self.assertIn(must, [name for name, _ in bad])

    def test_no_radius_is_solved_twice(self):
        for name, (F, side, _) in self.cases().items():
            asked = []
            closure.solve_scalar(lambda x: asked.append(x) or F(x), self.LO, self.HI, side=side)
            self.assertEqual(len(asked), len(set(asked)), name)

    def test_out_of_halvings_the_last_refusal_is_still_confirmed(self):
        """§1 point 4. The only refused radius between the scan point and the root's side is a lone one; with its shots
        spent on the way the end is left unlocated, and the lone radius is not it."""
        F0 = self._F(6.3e6)
        trials = self.one(F0, closure._locate_wall_late).trials
        lone = next(t.x for t in trials if t.kind == "wall" and t.F is not None)
        F = lambda x: self.HOT if x == lone else F0(x)
        ok, bad = (next(t.x for t in sorted(trials, key=lambda t: t.x) if t.kind == "scan" and t.F is not None),
                   max(t.x for t in trials if t.kind == "scan" and t.F is None and t.x < 6.3e6))
        with mock.patch.object(closure, "WALL_SHOTS", 1):
            log = []
            w = closure._locate_wall_late(F, ok, bad, F(bad), log, self.LO, self.HI)
        self.assertEqual([(t.kind, t.F is None) for t in log], [("isolated", True), ("confirm", False)])
        self.assertEqual((w.x, w.solved_side, w.located), (bad, log[1].x, False))


class OneMaterialManyNames(unittest.TestCase):
    """Board 2-102: where the closure looks for a core's sulphur, the core's name carries each trial's own. F tells the
    search the names its searched layer has had (`F.searched`), and two refusals that differ in such a name alone have one
    reason and lie in one material."""
    LO, HI, R = LateConfirm.LO, LateConfirm.HI, LateConfirm.R
    whole = staticmethod(closure.solve_scalar)

    @staticmethod
    def refused(name, p=1.0e11):
        return st.Stop("refused", types.SimpleNamespace(kind="PhaseGap", material_id=name, p=p))

    def told(self, f, varies=True, tells=True):
        """(F, radii asked): f(x, name), name the searched layer's at x; F keeps it as solve.py's F does."""
        asked = []

        def F(x):
            name = f"alloy_{x:.6f}" if varies else "alloy"
            asked.append(x)
            if tells:
                F.searched.add(name)
            return f(x, name)
        F.searched = set()
        return F, asked

    def run_(self, f, search=None, lo=None, hi=None, **kw):
        F, asked = self.told(f, **kw)
        return (search or self.whole)(F, lo or self.LO, hi or self.HI), asked

    def same(self, a, b):
        seen = lambda out: (out.kind, out.roots, [(w.x, w.solved_side, w.located) for w in out.walls], [(t.kind, t.x, t.F) for t in out.trials])
        return seen(a[0]) == seen(b[0]) and a[1] == b[1]

    def test_a_name_for_every_trial_costs_what_one_name_costs(self):
        for side, sign, end in (("below", 1.0, 6.3e6), ("above", -1.0, 6.45e6)):
            f = lambda x, name: sign * (x / self.R - 1.0) if sign * (x - end) >= 0.0 else self.refused(name)
            with self.subTest(side=side):
                one, many, untold = self.run_(f, varies=False), self.run_(f), self.run_(f, tells=False)
                self.assertEqual(one[0].kind, "root")
                self.assertTrue(self.same(one, many))
                self.assertGreater(len(untold[1]), len(many[1]), "red with an empty set")

    def test_two_materials_at_one_end_stay_two_reasons(self):
        """Another layer's refusal in a band against the end (LateConfirm.TWO_REASONS, the two below the root R)."""
        drops = mutant("same_reason", "{a[3], b[3]} <= names", "True")
        for end, a, b in LateConfirm.TWO_REASONS[:2]:
            f = lambda x, name: self.refused(name) if x < end else self.refused("basal") if x <= b else x / self.R - 1.0
            with self.subTest(end=end):
                one = self.run_(f, varies=False)
                self.assertTrue(self.same(one, self.run_(f)))
                with mock.patch.object(closure, "same_reason", drops):
                    self.assertFalse(self.same(one, self.run_(f)), "red when the comparison drops the name altogether")

    def test_same_reason_by_the_set(self):
        F = lambda x: x
        a, b, basal = (self.refused(n) for n in ("alloy_1", "alloy_2", "basal"))
        self.assertFalse(closure.same_reason(F, a, b), "F tells no names")
        F.searched = {"alloy_1"}
        self.assertFalse(closure.same_reason(F, a, b), "one of the two was never the searched layer's")
        F.searched.add("alloy_2")
        self.assertTrue(closure.same_reason(F, a, b))
        self.assertFalse(closure.same_reason(F, a, basal))
        other = st.Stop("refused", types.SimpleNamespace(kind="AboveTop", material_id="alloy_2"))
        self.assertFalse(closure.same_reason(F, a, other), "another kind of refusal")
        self.assertFalse(closure.same_reason(F, a, st.Stop("max_steps", {"budget": 1})))

    def test_a_name_that_is_not_told_counts_as_today(self):
        """Only the names of solved radii are told: the search is the one without any."""
        end = 6.3e6

        def F(x):
            name = f"alloy_{x:.6f}"
            if x >= end:
                F.searched.add(name)
                return x / self.R - 1.0
            return self.refused(name)
        F.searched = set()
        got = self.whole(F, self.LO, self.HI)
        untold, _ = self.run_(lambda x, name: x / self.R - 1.0 if x >= end else self.refused(name), tells=False)
        self.assertTrue(F.searched)
        self.assertTrue(self.same((got, 0), (untold, 0)))

    def gap(self, x, low, high):
        """Too deep below 43, too shallow above 46, as in GapBetweenOppositeWalls: no scan point solves."""
        return self.window(x, low, high, 43.0, 46.0)

    def window(self, x, low, high, a, b):
        return self.refused(low, 3.5e11 * 43.0 / x) if x < a else self.refused(high, 1.2e10 * 46.0 / x) if x > b else x - 0.5 * (a + b)

    def test_a_gap_inside_the_searched_material_is_shot(self):
        whole = dict(lo=1.0, hi=100.0)
        out, _ = self.run_(lambda x, name: self.gap(x, name, name), **whole)
        self.assertEqual(out.kind, "root")
        self.assertLess(abs(out.roots[0] - 44.5), 1e-9)
        for a, b in ((37.0, 38.5), (40.0, 41.5), (41.0, 42.0), (46.0, 47.5)):      # audit 64: found only when a refused shot moves the other end too
            with self.subTest(window=(a, b)):
                f = lambda x, name: self.window(x, name, name, a, b)
                out, _ = self.run_(f, **whole)
                self.assertEqual(out.kind, "root")
                self.assertLess(abs(out.roots[0] - 0.5 * (a + b)), 1e-9)
                with mock.patch.object(closure, "_gap_shots", mutant("_gap_shots", "opposite_walls(v, sb, names)", "opposite_walls(v, sb)")):
                    self.assertEqual(self.run_(f, **whole)[0].kind, "no_solved", "red when the upper end's comparison is not told")
        for what, f, kw in (("no names told", lambda x, name: self.gap(x, name, name), {"tells": False}),
                            ("the lower one another layer's", lambda x, name: self.gap(x, "basal", name), {}),
                            ("the upper one another layer's", lambda x, name: self.gap(x, name, "basal"), {})):
            with self.subTest(what=what):
                out, _ = self.run_(f, **whole, **kw)
                self.assertEqual((out.kind, any(t.kind == "gap" for t in out.trials)), ("no_solved", False))


class CoarseWalls(unittest.TestCase):
    """Phase-1 design note 15 §1: walls located coarse first, refined to WALL_TOL where the outcome reads them or a
    root may hide beside them."""
    WALL = 2.0

    def _F(self, g):
        return lambda x: st.Stop("refused", {"x": x}) if x < self.WALL else g(x)

    def test_a_root_hiding_beside_a_wall_is_still_found(self):
        """A second root 1e-4·|x| from the wall (inside the last coarse interval; at 5e-4 the coarse trials already bracket
        it) is found by the screen; control: K = 0 loses it."""
        r2 = self.WALL * (1.0 + 1e-4)
        F = self._F(lambda x: (x - r2) * (x - 5.0))
        out = closure.solve_scalar(F, 1.0, 10.0)
        self.assertEqual(out.kind, "two_roots", out.roots)
        orig = closure.SCREEN_K
        closure.SCREEN_K = 0.0
        try:
            self.assertEqual(closure.solve_scalar(F, 1.0, 10.0).kind, "root")
        finally:
            closure.SCREEN_K = orig

    def test_a_wall_far_from_any_root_stays_coarse(self):
        out = closure.solve_scalar(self._F(lambda x: x - 5.0), 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertEqual([(w.tol, w.located) for w in out.walls], [(closure.WALL_TOL_COARSE, True)])

    def test_an_outcome_that_reads_its_walls_gets_them_refined(self):
        out = closure.solve_scalar(self._F(lambda x: x + 1.0), 1.0, 10.0)
        self.assertEqual(out.kind, "no_bracket")
        self.assertEqual([w.tol for w in out.walls], [closure.WALL_TOL])
        self.assertLessEqual(abs(out.walls[0].x - self.WALL), closure.WALL_TOL * self.WALL)

    def test_a_wall_out_of_shots_is_unlocated_at_its_own_tolerance(self):
        """r2 H1's control: `located` is judged on the wall's own tol; an exhausted bisection is unlocated."""
        orig = closure.WALL_SHOTS
        closure.WALL_SHOTS = 1
        try:
            out = closure.solve_scalar(self._F(lambda x: x - 5.0), 1.0, 10.0)
        finally:
            closure.WALL_SHOTS = orig
        self.assertEqual([(w.tol, w.located) for w in out.walls], [(closure.WALL_TOL_COARSE, False)])


class Refine(unittest.TestCase):
    """Phase-1 note 15 §2 (note 15a): closure.refine starts from a root already found."""

    def test_brackets_from_the_start_and_names_its_pair(self):
        F = lambda x: 2.0 * (x - 5.01)
        out = closure.refine(F, 5.0, 1.0, 10.0)
        self.assertEqual(out.kind, "root")
        self.assertAlmostEqual(out.roots[0], 5.01, delta=1e-9)
        a, fa, b, fb = out.detail["brackets"][out.roots[0]]["scan"]
        self.assertLess(fa * fb, 0.0)                                   # the sign-change pair
        self.assertEqual({t.kind for t in out.trials}, {"scan", "brent"})
        self.assertLessEqual(len([t for t in out.trials if t.kind == "scan"]), 3)

    def test_a_root_at_the_start_still_has_a_pair(self):
        """r2 on note 15: F(x0) = 0 still gives a pair with a width (x0 and the slope shot)."""
        out = closure.refine(lambda x: x - 5.0, 5.0, 1.0, 10.0)
        a, _fa, b, _fb = out.detail["brackets"][5.0]["scan"]
        self.assertEqual(out.roots, [5.0])
        self.assertGreater(b - a, 0.0)

    def test_a_refusal_falls_back(self):
        F = lambda x: st.Stop("refused", {}) if x > 5.0005 else x - 5.01
        self.assertIsNone(closure.refine(F, 5.0, 1.0, 10.0))


class GapBetweenOppositeWalls(unittest.TestCase):
    """A solvable gap between two adjacent refusing scan points that refused on opposite sides of a range (a trial too
    deep for a material's top, the next too shallow for its bottom) is shot before the scan gives up (mars O9
    2350–2850 K on 68e47ffc: R 3584 km at the core fit's 350 GPa, 3685 km under its 11.93 GPa turning point, every
    answer at 3599–3664 km between them). Mutant: no gap shots (no_solved). Two refusals at the same side (P within
    GAP_RATIO) are not shot."""

    @staticmethod
    def F(x):
        if x < 43.0:
            return st.Stop("refused", {"p": 3.5e11 * (43.0 / x)})     # too deep: P above a top
        if x > 46.0:
            return st.Stop("refused", {"p": 1.2e10 * (46.0 / x)})     # too shallow: P under a bottom
        return x - 44.0

    def test_the_gap_is_shot_and_its_root_found(self):
        pts = closure.scan_points(1.0, 100.0)
        self.assertFalse(any(43.0 <= x <= 46.0 for x in pts))         # the scan alone has no solved point
        out = closure.solve_scalar(self.F, 1.0, 100.0)
        self.assertEqual(out.kind, "root")
        self.assertLess(abs(out.roots[0] - 44.0), 1e-9)
        self.assertTrue(any(t.kind == "gap" and t.F is not None for t in out.trials))
        saved = closure._gap_shots
        closure._gap_shots = lambda *a: None
        try:
            self.assertEqual(closure.solve_scalar(self.F, 1.0, 100.0).kind, "no_solved")
        finally:
            closure._gap_shots = saved

    def test_same_side_refusals_are_not_shot(self):
        def F(x):
            return st.Stop("refused", {"p": 3.5e11 * (1.0 + 1e-3 * x)})
        out = closure.solve_scalar(F, 1.0, 100.0)
        self.assertEqual(out.kind, "no_solved")
        self.assertFalse(any(t.kind == "gap" for t in out.trials))

    def test_two_materials_are_not_opposite_walls(self):
        """Refusing P a factor apart in two materials is one side's (mars 2850 K: the basal layer at 131 GPa, the core
        at 350 GPa, both too deep): no gap shot. Mutant: the material test off."""
        def F(x):
            mat = "basal" if x < 40.0 else "core"
            return st.Stop("refused", {"p": (1.31e11 if mat == "basal" else 3.5e11), "material_id": mat})
        out = closure.solve_scalar(F, 1.0, 100.0)
        self.assertFalse(any(t.kind == "gap" for t in out.trials))
        self.assertTrue(closure.opposite_walls(st.Stop("refused", {"p": 3.5e11, "material_id": "core"}),
                                               st.Stop("refused", {"p": 1.4e10, "material_id": "core"})))

    def test_refusal_p_reads_the_innermost_record(self):
        class Rec:
            p = 2.0e10
        self.assertEqual(closure._refusal_p(st.Stop("refused", {"record": st.Stop("refused", Rec())})), 2.0e10)
        self.assertIsNone(closure._refusal_p(st.Stop("chatter", {"cap_name": "EVENT_REWALKS"})))


class GapOnMars(unittest.TestCase):
    """The real case behind GapBetweenOppositeWalls: mars O9 2450 K with the silicate records on. Its R scan refuses at
    many trial points (deep trials, then the core's two-anchor ceiling at 51 GPa, then under its turning point), and the
    member answers between them.

    Re-pinned to the behaviour, not a value (directing's ruling E12, from r2's reading f6a33da6, 2026-10-20): the 2450 K
    member is F's own smooth zero 6e-4 in S inside the ceiling's refusals, at a hot-end T_pot far above any present Mars
    T_p. A small move of the core EOS, the anchor S or the mantle reads can flip it into the ceiling's named refusal,
    which is equally correct physics. So the member either answers inside the ceiling or refuses by the ceiling's own
    reason, with no third outcome; and the declared state keeps a margin under the ceiling (11.9 GPa at af8408a7: P_c
    39.07 GPa against 51.0 GPa), checked against a stated floor."""

    #: the declared state's margin under the ceiling must stay above this (half of af8408a7's 11.9 GPa: a drop past it
    #: means the declared Mars has moved toward the fit's extrapolation edge, a FINDING for review, not a re-pin)
    MARGIN_FLOOR_GPA = 6.0

    @staticmethod
    def _solve(state):
        from solver import context, material_registry as mr, run_oracle as ro
        return ro._one("engine/bodies/mars.yaml", state, context.Options(materials="registry", silicate_records=True),
                       chain=False, registry=mr.load())

    @staticmethod
    def _mark():
        """The ceiling reason's own fixed words: eos.HUANG_CEILING_REASON before its {max_gpa} field («GPa 는 두 앵커 액체
        핵 규칙의 천장»); refused if the template ever leaves fewer than 8 characters there (r2 R2 on 41923235)."""
        from solver import legacy_materials  # noqa: F401  (puts engine/ on sys.path)
        import eos
        mark = eos.HUANG_CEILING_REASON.split("({max_gpa")[0].split("}")[-1].strip()
        if len(mark) < 8:
            raise AssertionError(f"the ceiling reason's fixed words are {mark!r}: too short to name it")
        return mark

    @staticmethod
    def _names_the_ceiling(node, ceiling, mark):
        """The refusal names the core's ceiling by its own reason text; a p beside that text must be at the ceiling or
        past it (to 1e-9 rel). A p alone never qualifies: the R scan also meets the core fit's 350 GPa top (r2 R1)."""
        if isinstance(node, dict):
            texts = [v for v in node.values() if isinstance(v, str) and mark in v]
            if texts:
                p = node.get("p")
                return not isinstance(p, (int, float)) or p >= ceiling * (1.0 - 1e-9)
            return any(GapOnMars._names_the_ceiling(v, ceiling, mark) for v in node.values())
        if isinstance(node, (list, tuple)):
            return any(GapOnMars._names_the_ceiling(v, ceiling, mark) for v in node)
        return isinstance(node, str) and mark in node

    def test_the_ceiling_matcher(self):
        """Plants (r2 R1, R2): the ceiling's reason names it; another reason with p at the fit's 350 GPa top does not;
        the ceiling's text with a p under the ceiling does not; the mark is the reason's own words."""
        from solver import legacy_materials  # noqa: F401
        import eos
        mark, c = self._mark(), eos.HUANG_P_CEILING
        why = eos.HUANG_CEILING_REASON.format(p_gpa=51.3, max_gpa=51.0)
        self.assertTrue(self._names_the_ceiling({"id": "solve.no_root", "evidence": {"why": why}}, c, mark))
        self.assertTrue(self._names_the_ceiling({"evidence": {"record": {"p": 51.3e9, "reason": why}}}, c, mark))
        self.assertFalse(self._names_the_ceiling({"evidence": {"record": {"p": 3.5e11, "reason": "past the fit's top"}}},
                                                 c, mark))
        self.assertFalse(self._names_the_ceiling({"evidence": {"record": {"p": 4.0e10, "reason": why}}}, c, mark))
        self.assertIn(mark, why)

    @unittest.skipUnless(__import__("os").environ.get("NEARSTARS_HEAVY") == "1",
                         "NEARSTARS_HEAVY=1 (a mars member solve with the records on, minutes)")
    def test_mars_2450_answers_inside_the_ceiling_or_refuses_by_it(self):
        from solver import legacy_materials  # noqa: F401  (puts engine/ on sys.path)
        import eos
        if not _mars_shipped():
            self.skipTest("no shipped mars assemblage record with its table")
        rec = self._solve(2450.0)
        ceiling, mark = eos.HUANG_P_CEILING, self._mark()
        if rec["outcome_kind"] == "answer":
            (pc,) = [q["point"] for q in rec["quantities"] if q["key"] == "core_pressure"]
            self.assertLess(pc, ceiling, "an answer past the core's ceiling")
        else:
            self.assertEqual(rec["outcome_kind"], "refusal", rec["outcome_kind"])
            self.assertTrue(self._names_the_ceiling(rec.get("refusal"), ceiling, mark),
                            f"a refusal that is not the ceiling's own: {rec.get('refusal')}")

    @unittest.skipUnless(__import__("os").environ.get("NEARSTARS_HEAVY") == "1",
                         "NEARSTARS_HEAVY=1 (the mars declared solve with the records on, a minute)")
    def test_declared_state_keeps_its_margin_under_the_ceiling(self):
        from solver import legacy_materials  # noqa: F401
        import eos
        if not _mars_shipped():
            self.skipTest("no shipped mars assemblage record with its table")
        rec = self._solve("declared")
        self.assertEqual(rec["outcome_kind"], "answer", rec.get("refusal"))
        (pc,) = [q["point"] for q in rec["quantities"] if q["key"] == "core_pressure"]
        margin = (eos.HUANG_P_CEILING - pc) / eos.GPA
        self.assertGreater(margin, self.MARGIN_FLOOR_GPA,
                           f"FINDING: Mars's declared P_c {pc / eos.GPA:.3f} GPa leaves {margin:.3f} GPa under the core's "
                           f"ceiling, below the stated floor {self.MARGIN_FLOOR_GPA} GPa")


if __name__ == "__main__":
    unittest.main()
