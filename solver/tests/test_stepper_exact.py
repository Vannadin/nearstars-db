# EXACT 시험 — 걸친 거절 시도를 옛쪽 뿌리 걸음으로 바꾸는지, 거짓 교차(오차만 넘긴 끝값)에서 착지 없이 제어기 h 로 가는지, 진짜 교차는 착지하는지, 받아들인 걸음의 단계가 한쪽에만 있는지(분석·표 구간), 집계가 맞는지, 변형마다 identity 통과·변형 실패 (A1 impl note 9 E1·E6·E7, N1·N2·N4; C2 + 68 HOLD)
"""A1 impl post-freeze note 9 (frozen, artifacts main 21646821a): E1, E6, E7 and the mutants N1, N2, N4 on analytic
rhs and on the legacy silicate table (a table leg that needs no record registry). Every mutant test runs the identity
copy (the function rebuilt from source on the module's globals, solver/tests/_mutants.py) and shows it passes, then the
mutant on the same globals and shows it fails (68 B1 on 1ccbfe91).

Run from the worktree root:  PY -B -m unittest solver.tests.test_stepper_exact
"""
import dataclasses
import math
import unittest
from unittest import mock

from solver import events, legacy_materials as lm, rhs
from solver import stepper as st
from solver.tests._mutants import variant

A, W = 1.0, 3.0
PMAX = 2 * A / W
PC_KINK = 0.5


def sine(x, y):
    return (0.0, A * math.sin(W * x), 0.0, 0.0, 0.0, 0.0)


def kink(x, y):
    return (0.0, 1.0 if y[1] < PC_KINK else 3.0, 0.0, 0.0, 0.0, 0.0)


def opt(h0=3.0, step_check=None):
    return st.Options(rtol=1e-8, floors=(1.0, 1e-9, 1.0, 1.0, 1.0, 1.0), h0=h0, h_min=1e-12, h_max=50.0,
                      max_steps=100000, event_tol=1e-12, event_rewalks=32, event_min_progress=1e-9,
                      step_check=step_check)


def seam_at(pc):
    return st.Event("seam", lambda x, y: y[1] - pc, scale=1.0, terminal=False, seam=True, component=1)


def run(f, pc, h0=3.0, x1=4.0, step_check=None):
    nodes = []
    r = st.run(f, 0.0, (1.0, 0.0, 1.0, 1.0, 0.0, 0.0), x1, opt(h0, step_check), [seam_at(pc)],
               on_accept=lambda x, y: nodes.append((x, y[1])))
    return r, nodes


def c4(c):
    return (c.exact_tried, c.exact_unlanded, c.exact_replaced, c.exact_no_landing)


# ── E6: the false-positive trigger ─────────────────────────────────────────────────────────────────────────────────
class FalsePositive(unittest.TestCase):
    def test_trial_end_overshoots_no_landing(self):
        r, nodes = run(sine, 1.02 * PMAX)
        c = r.counters
        self.assertGreater(c.exact_tried, 0)
        self.assertEqual(len(r.events), 0)
        self.assertTrue(all(p < 1.02 * PMAX for _, p in nodes))
        self.assertEqual(r.stop.kind, "end")
        self.assertEqual(c.exact_tried, c.exact_unlanded + c.exact_failed + c.exact_replaced)
        self.assertEqual(c.exact_no_landing, c.exact_replaced)

    def planted_case(self):
        """_land planted to give a root at 0.2 % of the rejected trial: the replacement is short and passes, nothing
        lands, and the next trial's h is the controller's (≤ 5 × the replacement's), never the rejected h."""
        hs = []
        real_stepper = st._stepper

        def planted_land(f, ev, x, y, k1, h, out, g0, o, cnt):
            return ((x + 0.002 * h, None, None, 0.002 * h), None)

        def logging(o, stage_f=None):
            step = real_stepper(o, stage_f)

            def go(f, x, y, h, k1):
                hs.append(h)
                return step(f, x, y, h, k1)
            return go
        with mock.patch.object(st, "_land", planted_land), mock.patch.object(st, "_stepper", logging):
            r, nodes = run(sine, 1.02 * PMAX)
        self.assertEqual(c4(r.counters)[:1] + c4(r.counters)[2:], (1, 1, 1))
        self.assertEqual(len(r.events), 0)
        self.assertEqual(hs[0], 3.0)
        self.assertAlmostEqual(hs[1], 0.006)
        self.assertLessEqual(hs[2], 5 * 0.006 + 1e-12)
        self.assertNotEqual(hs[2], 3.0)

    def test_replacement_accepted_without_landing_takes_the_controllers_h(self):
        self.planted_case()

    def test_N4_identity_passes_mutant_fails(self):
        """N4: keeping h_restart after a replacement with no landing restarts at the rejected h."""
        with mock.patch.object(st, "run", variant(st.run)):
            self.planted_case()
        mut = variant(st.run, "            cnt.exact_no_landing += 1\n        h_restart = None\n",
                      "            cnt.exact_no_landing += 1\n            h, h_restart = h_restart, None\n")
        with mock.patch.object(st, "run", mut):
            with self.assertRaises(AssertionError):
                self.planted_case()


# ── a root nearer than one ulp of x ────────────────────────────────────────────────────────────────────────────────
class ATryEndsJustShort(unittest.TestCase):
    """One try of the landing ends just short of the seam, within the tolerance: the secant cannot move from there, and the far
    end is only halved down. Planted with a step that starts 5e-6 before the seam and is 4e5 long, as a lid that starts at the
    surface met it on the light read's first pressure line; where the step starts does not matter for it."""
    @staticmethod
    def land(way=1.0, last=True, slope=1.0e-14, ahead=5.005e-6, pc=102531.5, tol=1.0e-7, hole=None):
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-3, h_max=1e9, max_steps=9, event_tol=1e-12, event_rewalks=32)
        f = lambda x, y: (0.0, way * slope, 0.0, 0.0, 0.0, 0.0)
        ev, y0 = st.Event("seam", lambda x, y: y[1] - pc, scale=tol / 1e-12, terminal=False, seam=True, component=1), (1.0, pc - ahead, 1.0, 1.0, 0.0, 0.0)
        if hole:                                                           # a grid line with no edge on it for |x| in `hole`
            ev = dataclasses.replace(ev, g=lambda x, y: None if hole[0] < abs(x) < hole[1] else y[1] - pc, level=pc)
        s, k1, cnt = way * 4.0e5 / slope, f(0.0, y0), st.Counters()
        return st._land(f, ev, 0.0, y0, k1, s, st._stepper(o, None)(f, 0.0, y0, s, k1), y0[1] - pc, o, cnt, last), cnt

    def test_it_lands(self):
        for way in (1.0, -1.0):
            got, cnt = self.land(way)
            self.assertNotIsInstance(got, st.Stop, got)
            self.assertTrue(0.0 <= got[0][1][1] - 102531.5 <= 1.0e-7, got)
            self.assertAlmostEqual(got[0][0] * 1.0e-14, way * 5.005e-6, delta=1.0e-7)
            self.assertEqual(cnt.rewalks, 33)

    def test_without_the_last_one_it_does_not(self):
        got, cnt = self.land(last=False)
        self.assertEqual((got.kind, cnt.rewalks), ("event_unlanded", 32))
        self.assertGreater(got.record["g"], 1.0e-7)

    HOLE, BEFORE = (4.0e8, 6.0e8), (4.0e8, 5.004e8)                        # the line lies at |x| = 5.005e8: in the gap; behind it

    def spent(self, hole):
        """(what the landing gave, for each way): a Stop's kind, or how far past the start it landed, in P."""
        out = []
        for way in (1.0, -1.0):
            got, cnt = self.land(way, hole=hole)
            self.assertEqual(cnt.rewalks, 33)                              # the last one was asked for
            out.append(got.kind if isinstance(got, st.Stop) else round(abs(got[0][0]) * 1.0e-14, 7))
        return out

    def test_the_last_one_passes_a_gap_and_lands_an_edge(self):
        """The last one, too, follows a grid line through a gap: in the gap it passes the line, behind it it lands."""
        self.assertEqual(self.spent(self.HOLE), ["no_edge_here"] * 2)
        self.assertEqual(self.spent(self.BEFORE), self.spent(None))

    def test_mutants_of_the_last_one_are_red(self):
        """Without its look at the landed point the gap is landed on; without the line's plain value there the line is unlanded."""
        no_look = ("if ev.g(x + s, o[0]) is None:", "if False:")
        no_value = ("gs = None if isinstance(o, Stop) else g_at(x + s, o[0])", "gs = None if isinstance(o, Stop) else ev.g(x + s, o[0])")
        landed = self.spent(None)
        for pair, want in ((None, ["no_edge_here"] * 2), (no_look, landed), (no_value, ["event_unlanded"] * 2)):
            with mock.patch.object(st, "_land", variant(st._land, *(pair or ()))):
                self.assertEqual(self.spent(self.HOLE), want, pair)


class FirstLineOnly(unittest.TestCase):
    """Of several marked lines crossed in one step only those that can be the nearest are landed. The step: P = x^4, T = x, x
    from 0 to 1, so a straight line puts a P line much too near."""
    @staticmethod
    def line(name, c, v, line=True, hole=None):
        g = lambda x, y: None if hole and hole[0] < y[3] < hole[1] else y[c] - v
        return st.Event(name, g, scale=1.0, terminal=False, seam=True, component=c, line=line)

    @staticmethod
    def f(x, y):
        return (0.0, 4.0 * x ** 3, 0.0, 1.0, 0.0, 0.0)

    def land(self, *evs, last=True):
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-3, h_max=1e9, max_steps=9, event_tol=1e-12, event_rewalks=32)
        y0 = (1.0, 0.0, 1.0, 0.0, 0.0, 0.0); k1 = self.f(0.0, y0); out = st._stepper(o, None)(self.f, 0.0, y0, 1.0, k1)
        prev = {e.name: e.g(0.0, y0) for e in evs}
        got = st._land_seams(self.f, evs, 0.0, y0, k1, 1.0, out, prev, o, st.Counters(), last=last)
        for ev, g in got:                                                  # each landing is the one it was
            self.assertEqual(g, st._land(self.f, ev, 0.0, y0, k1, 1.0, out, prev[ev.name], o, st.Counters(), last=last))
        return {ev.name: g if isinstance(g, st.Stop) else g[0][0] for ev, g in got}

    def test_a_wrong_first_guess_is_put_right(self):
        p, t = self.line("p", 1, 0.1), self.line("t", 3, 0.3)              # guesses 0.1 and 0.3, zeros 0.562 and 0.3
        for evs in ((p, t), (t, p)):
            got = self.land(*evs, self.line("far", 3, 0.9))
            self.assertEqual(list(got), [e.name for e in evs])
            self.assertAlmostEqual(got["t"], 0.3, delta=1e-11)
            self.assertAlmostEqual(got["p"], 0.1 ** 0.25, delta=1e-11)

    def test_the_first_alone_when_the_others_lie_beyond(self):
        self.assertEqual(list(self.land(self.line("b", 3, 0.5), self.line("a", 3, 0.2), self.line("c", 3, 0.9))), ["a"])
        self.assertEqual(list(self.land(self.line("b", 3, 0.5, line=False), self.line("a", 3, 0.2, line=False))), ["b", "a"])
        self.assertEqual(list(self.land(self.line("u", 3, 0.5, line=False), self.line("a", 3, 0.2), self.line("c", 3, 0.9))), ["u", "a"])

    def test_a_corner_lands_both(self):
        for d in (0.0, 1.0e-12, 3.0e-12):
            self.assertEqual(set(self.land(self.line("a", 3, 0.3), self.line("b", 3, 0.3 + d))), {"a", "b"}, d)
        self.assertEqual(set(self.land(self.line("a", 3, 0.3), self.line("b", 3, 0.3 + 1.0e-11))), {"a"})

    def test_a_line_without_a_value_there_is_landed(self):
        self.assertEqual(list(self.land(self.line("a", 3, 0.3), self.line("b", 3, 0.6, hole=(0.2, 0.4)))), ["a", "b"])
        got = self.land(self.line("p", 1, 0.1), self.line("t", 3, 0.3, hole=(0.5, 0.6)))       # no value at p's 0.562, and nearer
        self.assertEqual(min(got, key=got.get), "t")
        self.assertAlmostEqual(got["t"], 0.3, delta=1e-11)

    def test_a_first_line_that_fails(self):
        bad, good, far = self.line("bad", 1, 1.0e-3, hole=(0.0005, 0.5)), self.line("good", 3, 0.3), self.line("far", 3, 0.9)
        got = self.land(bad, good, far, last=False)                        # the look ahead goes on with the others
        self.assertEqual((list(got), got["bad"].kind), (["bad", "good"], "event_undefined"))
        self.assertAlmostEqual(got["good"], 0.3, delta=1e-11)
        got = self.land(bad, good, far)                                    # an accepted step stops
        self.assertEqual((list(got), got["bad"].kind), (["bad"], "event_undefined"))

    def test_a_run_is_the_same_with_and_without_the_mark(self):
        def go(line):
            evs = [self.line("p", 1, 0.1, line), self.line("t", 3, 0.3, line), self.line("q", 1, 0.5, line), self.line("u", 3, 0.7, line)]
            o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-9, h_max=1e9, max_steps=99, event_tol=1e-12, event_rewalks=32)
            r = st.run(self.f, 0.0, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0), 1.0, o, evs)
            c = dict(vars(r.counters)); return (r.stop.kind, r.x, r.y, r.path, [e[:2] for e in r.events], {k: v for k, v in c.items() if k != "rewalks"}), c["rewalks"]
        (a, n), (b, m) = go(True), go(False)
        self.assertEqual(a, b)
        self.assertEqual([e[0] for e in a[4]], ["t", "p", "u", "q"])
        self.assertLess(n, m)

    def test_fixed_steps_carry_the_mark(self):
        from solver import fixed_grid
        def go(line):
            f = lambda m, y: (1.0, -1.0, 0.0, 0.0, 0.0, 0.0)               # r falls with m, P rises
            evs = [self.line("b", 1, 0.2, line), self.line("a", 1, 0.1, line), self.line("c", 1, 0.7, line)]
            r = fixed_grid.run_r(f, 1.0, (1.0, 0.0, 1.0, 1.0, 0.0, 0.0), 0.0, 0.05, "r_end", 0.25, evs)
            c = dict(vars(r.counters)); return (r.stop.kind, r.event, r.x, r.y, r.path, r.events, {k: v for k, v in c.items() if k != "rewalks"}), c["rewalks"]
        (a, n), (b, m) = go(True), go(False)
        self.assertEqual(a, b)
        self.assertEqual([e[0] for e in a[5]], ["a", "b", "c"])
        self.assertLess(n, m)



class LineWithGaps(unittest.TestCase):
    """A grid line is an edge on stretches only; between them its event has no value (Event.level says where the line lies). A
    landing follows the line through a gap: it lands on an edge and passes the line anywhere else. The step is FirstLineOnly's:
    P = x^4, T = x, x from 0 to 1; a P line's first try falls much too near."""
    GAP = (0.2, 0.7)                                                       # in T, so in x

    def line(self, name, v, level=True, hole=GAP, c=1, line=False):
        ev = FirstLineOnly.line(name, c, v, line=line, hole=hole)
        return dataclasses.replace(ev, level=v) if level else ev

    def seams(self, *evs, last=True):
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-3, h_max=1e9, max_steps=9, event_tol=1e-12, event_rewalks=32)
        f, y0 = FirstLineOnly.f, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0)
        k1 = f(0.0, y0); out = st._stepper(o, None)(f, 0.0, y0, 1.0, k1)
        got = st._land_seams(f, evs, 0.0, y0, k1, 1.0, out, {e.name: e.g(0.0, y0) for e in evs}, o, st.Counters(), last=last)
        return {ev.name: g.kind if isinstance(g, st.Stop) else g[0][0] for ev, g in got}

    def test_an_edge_behind_the_gap_is_landed(self):
        for line in (False, True):
            got = self.seams(self.line("p", 0.4, line=line))              # x = 0.795
            self.assertAlmostEqual(got["p"], 0.4 ** 0.25, delta=1e-11)

    def test_a_line_crossed_in_its_gap_is_passed(self):
        for line in (False, True):
            self.assertEqual(self.seams(self.line("p", 0.1, line=line)), {})     # x = 0.562

    def test_the_others_of_the_step_are_landed_still(self):
        for line in (False, True):
            got = self.seams(self.line("p", 0.1, line=line), self.line("t", 0.8, hole=None, c=3, line=line))
            self.assertEqual(list(got), ["t"])
            self.assertAlmostEqual(got["t"], 0.8, delta=1e-11)

    def test_a_curve_without_a_value_stops_as_before(self):
        self.assertEqual(self.seams(self.line("p", 0.1, level=False)), {"p": "event_undefined"})

    def test_the_look_ahead_is_as_before(self):
        self.assertEqual(self.seams(self.line("p", 0.1), last=False), {"p": "event_undefined"})

    def go(self, *evs):
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-9, h_max=1e9, max_steps=99, event_tol=1e-12, event_rewalks=32)
        f = lambda x, y: (0.0, 1.0 + 0.5 * x, 0.0, 1.0, 0.0, 0.0)          # smooth enough for one step of length 1
        r = st.run(f, 0.0, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0), 1.0, o, evs)
        return r, (r.stop.kind, r.x, r.y, r.path)

    def test_a_passed_line_leaves_the_run_as_without_it(self):
        """The Stop «no_edge_here» stays inside: no landing is counted, the step stands, and an event later in it still ends the run."""
        bare, passed = self.go(), self.go(self.line("p", 0.5))             # P = x + x²/4: 0.5 at x = 0.449
        self.assertEqual(passed[1], bare[1])
        self.assertEqual((passed[0].stop.kind, passed[0].events, passed[0].counters.events), ("end", (), 0))
        self.assertGreater(passed[0].counters.rewalks, 0)
        end = st.Event("end", lambda x, y: y[3] - 0.9, scale=1.0, component=3)
        r, _ = self.go(self.line("p", 0.5), end)
        self.assertEqual((r.stop.kind, r.event), ("event", "end"))
        self.assertAlmostEqual(r.x, 0.9, delta=1e-11)

    def test_every_place_of_the_line_answers(self):
        """No place of the zero, before, inside or behind the gap, ends the run by «no_edge_here» or «event_undefined»."""
        for v in [0.01 * k for k in range(1, 125)]:
            x = 2.0 * (math.sqrt(1.0 + v) - 1.0)
            if min(abs(x - e) for e in self.GAP) < 1e-9:                    # the gap's own end: either is right
                continue
            r, _ = self.go(self.line("p", v))
            self.assertEqual((r.stop.kind, len(r.events)), ("end", 0 if self.GAP[0] < x < self.GAP[1] else 1), v)

    def test_mutants_are_red(self):
        """Without the line's plain value the gap is a stop again; without the look at the landed point the gap is landed on."""
        near, far, t = self.line("p", 0.1), self.line("q", 0.4), self.line("t", 0.8, hole=None, c=3)
        cases = (([near], []), ([far], ["q"]), ([near, t], ["t"]))         # passed; an edge behind the gap; the nearer one passed
        no_value = ("return y_[ev.component] - ev.level if g is None and last and ev.level is not None else g", "return g")
        no_look = ("if ev.g(x + s_e, y_e) is None:", "if False:")
        for pair, right in ((None, True), (no_value, False)):
            with mock.patch.object(st, "_land", variant(st._land, *(pair or ()))):
                for evs, landed in cases:
                    got = self.seams(*evs)
                    self.assertEqual(list(got) == landed and "event_undefined" not in got.values(), right, (evs[0].name, got))
        for pair, want in ((None, {}), (no_value, {"p": "event_undefined"}), (no_look, {"p": 0.1 ** 0.25})):
            with mock.patch.object(st, "_land", variant(st._land, *(pair or ()))):
                got = self.seams(self.line("p", 0.1))
            self.assertEqual(list(got), list(want))
            if want and not isinstance(want["p"], str):
                self.assertAlmostEqual(got["p"], want["p"], delta=1e-11)
            else:
                self.assertEqual(got, want)


class EdgeWithNoValueAtAnEnd(unittest.TestCase):
    """A step passes a grid line on a stretch that has an edge, but at the step's start, at its end or at both the line has no
    value: the step goes round the corner of a cell. The run lands on it all the same (board 2-66). One step of length 1:
    P = x + x^2/4, T = x; the line P = 0.5 is crossed at x = 0.449."""
    AT = 2.0 * (math.sqrt(1.5) - 1.0)
    STRETCH = {"end": (-1.0, 0.6), "start": (0.3, 2.0), "both": (0.3, 0.6)}         # in T: where the line is an edge

    @staticmethod
    def line(name, v, edge, c=1, line=False):
        g = lambda x, y: y[c] - v if edge[0] < y[3] < edge[1] else None
        return st.Event(name, g, scale=1.0, terminal=False, seam=True, component=c, line=line, level=v)

    @staticmethod
    def go(*evs, p0=0.0):
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0, h_min=1e-9, h_max=1e9, max_steps=99, event_tol=1e-12, event_rewalks=32)
        r = st.run(lambda x, y: (0.0, 1.0 + 0.5 * x, 0.0, 1.0, 0.0, 0.0), 0.0, (1.0, p0, 1.0, 0.0, 0.0, 0.0), 1.0, o, evs)
        return r, [(e[0], e[1]) for e in r.events]

    def landed(self, *evs, **kw):
        r, got = self.go(*evs, **kw)
        self.assertEqual(r.stop.kind, "end")
        return got

    def test_the_edge_is_landed(self):
        for where, edge in self.STRETCH.items():
            for line in (False, True):
                with self.subTest(where=where, line=line):
                    got = self.landed(self.line("p", 0.5, edge, line=line))
                    self.assertEqual([n for n, _x in got], ["p"])
                    self.assertAlmostEqual(got[0][1], self.AT, delta=1e-11)

    def test_a_corner_between_two_lines(self):
        """The step enters a cell through its P line and leaves it through its T line: neither has a value at both ends."""
        for line in (False, True):
            got = self.landed(self.line("t", 0.6, (0.449, 0.7), c=3, line=line), self.line("p", 0.5, (0.3, 0.6), line=line))
            self.assertEqual([n for n, _x in got], ["p", "t"])
            self.assertAlmostEqual(got[1][1], 0.6, delta=1e-11)

    def test_no_edge_where_it_is_crossed_costs_nothing(self):
        bare, _ = self.go()
        for edge in ((-1.0, 0.3), (0.6, 2.0), (0.1, 0.3)):
            r, got = self.go(self.line("p", 0.5, edge))
            self.assertEqual((got, r.path, r.counters.rewalks), ([], bare.path, 0), edge)

    def test_a_line_at_the_start_is_not_met_again(self):
        """A landing may end a hair short of its line, within the tolerance; the next step then passes the line it stands on."""
        self.assertEqual(self.landed(self.line("p", 0.5, self.STRETCH["end"]), p0=0.5 - 5e-13), [])

    def test_a_curve_without_a_value_is_still_not_seen(self):
        """Only a grid line says where it lies (Event.level); a phase curve that ends between is no crossing."""
        for edge in self.STRETCH.values():
            self.assertEqual(self.landed(dataclasses.replace(self.line("p", 0.5, edge), level=None)), [])

    def test_no_event_without_a_value_or_a_level_reaches_the_landing(self):
        """The landing needs g or the plain distance at the step's end. A line that has neither is never handed to it; the same
        line with its level is."""
        real, given = st._land, []

        def land(f, ev, x, y, k1, s_hi, out_hi, *a, **kw):
            given.append((ev.name, ev.level is not None or ev.g(x + s_hi, out_hi[0]) is not None))
            return real(f, ev, x, y, k1, s_hi, out_hi, *a, **kw)
        with mock.patch.object(st, "_land", land):
            for edge in self.STRETCH.values():
                for line in (False, True):
                    p = self.line("p", 0.5, edge, line=line)
                    for level, want in ((None, set()), (0.5, {("p", True)})):
                        given.clear()
                        self.go(dataclasses.replace(p, level=level))
                        self.assertEqual(set(given), want, (edge, line, level))

    def test_mutants_are_red(self):
        def seen():
            return {w: [n for n, _x in self.go(self.line("p", 0.5, e))[1]] for w, e in self.STRETCH.items()}
        every, look = {w: ["p"] for w in self.STRETCH}, st._passed_unseen
        with mock.patch.object(st, "_passed_unseen", variant(look)):
            self.assertEqual(seen(), every)
        skip = "if g_prev[ev.name] is not None and g_new[ev.name] is not None:"
        for text, missed in (("if g_new[ev.name] is not None:", {"start"}), ("if g_prev[ev.name] is not None:", {"end"}), ("if True:", set(every))):
            with mock.patch.object(st, "_passed_unseen", variant(look, skip, text)):
                self.assertEqual({w for w, got in seen().items() if not got}, missed, text)
        with mock.patch.object(st, "_passed_unseen", variant(look, "abs(g0) > tol * ev.scale and ", "")):
            self.assertEqual([n for n, _x in self.go(self.line("p", 0.5, self.STRETCH["end"]), p0=0.5 - 5e-13)[1]], ["p"])
        with mock.patch.object(st, "_passed_unseen", variant(look, " and _edge_on(ev, x, y, k1, x_new, y_new, k7)", "")):
            r, got = self.go(self.line("p", 0.5, (-1.0, 0.3)))
            self.assertEqual(got, [])                                      # the landing still says there is none ...
            self.assertGreater(r.counters.rewalks, 0)                      # ... at the cost of its re-steps
        value = "g_hi = g_hi_true = out_hi[0][ev.component] - ev.level"
        with mock.patch.object(st, "_land", variant(st._land, value, "pass")):
            with self.assertRaises(TypeError):
                self.go(self.line("p", 0.5, self.STRETCH["end"]))
        two = [self.line(n, v, (-1.0, 0.6), line=True) for n, v in (("p", 0.5), ("q", 0.55))]     # two marked lines: the nearer is guessed
        self.assertEqual([n for n, _x in self.go(*two)[1]], ["p", "q"])
        with mock.patch.object(st, "_land_seams", variant(st._land_seams, "g1 = out[0][ev.component] - ev.level", "pass")):
            with self.assertRaises(TypeError):
                self.go(*two)


class OtherEventBeforeAnAlmostLandedLine(unittest.TestCase):
    """A step ends past a line, but within the landing tolerance of it: the step's own end is the landing. Another event of the
    same step, before the line, is met all the same (board 2-69). One step of length 1; the line lies `over` short of its end,
    the tolerance is 1e-8, the other event is at x = 0.6. P = x + bend x (x - 1). «A secant point»: the search for the line stopped
    once short of it, at x = 0.21157, before it landed at 0.21389; the other event lies between the two."""

    @staticmethod
    def go(over=5e-9, terminal=False, bend=0.0, gap=False, at=0.6, level=None, rtol=1e-3):
        level = 1.0 - over if level is None else level
        g = (lambda x, y: y[1] - level if y[1] >= level else None) if gap else (lambda x, y: y[1] - level)
        line = st.Event("line", g, scale=1e4, terminal=False, seam=True, component=1, level=level)
        other = st.Event("other", lambda x, y: y[3] - at, scale=1.0, terminal=terminal)
        o = st.Options(rtol=rtol, floors=(1.0,) * 6, h0=1.0, h_min=1e-9, h_max=1.0, max_steps=99, event_tol=1e-12, event_rewalks=32)
        r = st.run(lambda x, y: (0.0, 1.0 + bend * (2.0 * x - 1.0), 0.0, 1.0, 0.0, 0.0), 0.0, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0), 1.5, o, [line, other])
        return r, [e[0] for e in r.events]

    SECANT = "a secant point"
    CASES = {"plain": {}, "bent": {"bend": 0.95}, "no value short of the line": {"gap": True},
             SECANT: {"bend": -0.3, "level": 16 / 60 * 0.98 + 0.003, "at": 0.21273, "rtol": 1e6}}

    def seen(self):
        return {n: self.go(**kw)[1] for n, kw in self.CASES.items()}

    def test_the_other_event_is_met_first(self):
        for name, kw in self.CASES.items():
            with self.subTest(name):
                r, got = self.go(**kw)
                self.assertEqual((r.stop.kind, got), ("end", ["other", "line"]))
                self.assertAlmostEqual(r.events[0][1], kw.get("at", 0.6), delta=1e-11)

    def test_a_terminal_event_stops_the_run(self):
        r, _got = self.go(terminal=True)
        self.assertEqual((r.stop.kind, r.event), ("event", "other"))
        self.assertAlmostEqual(r.x, 0.6, delta=1e-11)

    def test_an_event_after_the_line_stays_after_it(self):
        self.assertEqual(self.go(at=1.2)[1], ["line", "other"])

    def test_a_line_landed_as_before_costs_what_it_did(self):
        """Short of the line by less than the sliver, or on it: one re-step, as before."""
        for over in (0.0, 5e-10):
            r, got = self.go(over=over)
            self.assertEqual((got, r.counters.rewalks), (["other", "line"], 4), over)

    @staticmethod
    def near_start():
        """A step of length 3e-9 that starts 2e-9 short of the line, within the tolerance of 1e-8, and ends 1e-9 past it."""
        line = st.Event("line", lambda x, y: y[1] - 2e-9, scale=1e4, terminal=False, seam=True, component=1, level=2e-9)
        o = st.Options(rtol=1e-3, floors=(1.0,) * 6, h0=3e-9, h_min=1e-9, h_max=3e-9, max_steps=99, event_tol=1e-12, event_rewalks=32)
        r = st.run(lambda x, y: (0.0, 1.0, 0.0, 1.0, 0.0, 0.0), 0.0, (1.0, 0.0, 1.0, 0.0, 0.0, 0.0), 3e-9, o, [line])
        return [e[0] for e in r.events], r.counters.rewalks

    def test_a_step_that_starts_within_the_tolerance_is_not_searched(self):
        """Such a step starts on the line as far as the landing can tell: nothing lies before it, and no more is spent on it."""
        self.assertEqual(self.near_start(), (["line"], 1))

    def test_mutants_are_red(self):
        every, run = {n: ["other", "line"] for n in self.CASES}, st.run
        with mock.patch.object(st, "run", variant(run)):
            self.assertEqual(self.seen(), every)
        go_back = "back = max(4.0 * back, 2.0 * over / (abs(g0s) + over))"
        for old, new, lost in ((go_back, "break", set(self.CASES)),
                               ("if abs(g0s) <= opt.event_tol * fs.scale:", "if limit is not None or abs(g0s) <= opt.event_tol * fs.scale:", {self.SECANT}),
                               ("2.0 * over / (abs(g0s) + over)", "0.5 * over / (abs(g0s) + over)", None),
                               ("else _distance(fs, x + s_near, o[0])", "else fs.g(x + s_near, o[0])", {"no value short of the line"})):
            with mock.patch.object(st, "run", variant(run, old, new)):
                if lost is None:                                       # still found, by a second try: only dearer
                    self.assertEqual(self.seen(), every)
                    self.assertGreater(self.go()[0].counters.rewalks, 5)
                else:
                    self.assertEqual({n for n, got in self.seen().items() if got != every[n]}, lost, new)
        with mock.patch.object(st, "run", variant(run, "abs(g0s) <= opt.event_tol * fs.scale:", "not g0s:")):
            self.assertEqual(self.near_start(), (["line"], 2))


class RootWithinAnUlp(unittest.TestCase):
    """x at 2^60 (ulp 256 above it, 128 below) and a seam in y[1] 10 units ahead: the root rounds to x itself, in either
    direction. The replacement has the length the root was found with, so y moves though x cannot (board 2-75)."""
    X, P, AHEAD, SPAN = 2.0 ** 60, 1.0e10, 10.0, 1.0e8
    CASES = [(h_min, after) for h_min in (256.0, 1.0e4) for after in (3.0, 100.0)]

    def go(self, way, h_min, after):
        pc = self.P + self.AHEAD
        f = lambda x, y: (0.0, way * (1.0 if y[1] < pc else after), 0.0, 0.0, 0.0, 0.0)
        o = st.Options(rtol=1e-8, floors=(1.0,) * 6, h0=1.0e6, h_min=h_min, h_max=1.0e9, max_steps=2000, event_tol=1e-12,
                       event_rewalks=32, event_min_progress=0.0)
        ev = st.Event("seam", lambda x, y: y[1] - pc, scale=self.P, terminal=False, seam=True, component=1)
        r = st.run(f, self.X, (1.0, self.P, 1.0, 1.0, 0.0, 0.0), self.X + way * self.SPAN, o, [ev])
        c = r.counters
        self.assertEqual(c.exact_tried, c.exact_unlanded + c.exact_failed + c.exact_replaced)
        return r

    def ends(self, r, way, after):
        """The seam is landed at x itself and the run reaches the end. Each step's x is rounded by up to half an ulp, so P at
        the end is off by at most that times the slope, summed over the steps."""
        self.assertEqual((r.stop.kind, [e[0] for e in r.events], r.x), ("end", ["seam"], self.X + way * self.SPAN))
        self.assertEqual(r.path[1][0], self.X)
        self.assertAlmostEqual(r.path[1][1][1], self.P + self.AHEAD, delta=1e-12 * self.P)
        xs = [n[0] for n in r.path]
        bar = sum(0.5 * math.ulp(max(a, b)) * after for a, b in zip(xs, xs[1:]))
        self.assertLessEqual(abs(r.y[1] - (self.P + self.AHEAD + after * self.SPAN)), bar)
        self.assertLess(r.counters.accepted + r.counters.rejected, 100)

    def test_both_ways(self):
        for way in (1.0, -1.0):
            for h_min, after in self.CASES:
                with self.subTest(way=way, h_min=h_min, after=after):
                    r = self.go(way, h_min, after)
                    self.ends(r, way, after)
                    self.assertEqual(r.counters.exact_failed, 0)

    def test_identity_passes_mutant_fails(self):
        """With the length made again from the two x, 0 here, the runs that h_min does not carry over the seam do not end."""
        with mock.patch.object(st, "run", variant(st.run)):
            for h_min, after in self.CASES:
                self.ends(self.go(1.0, h_min, after), 1.0, after)
        with mock.patch.object(st, "run", variant(st.run, *AGAIN)):
            stop = self.go(1.0, 1.0e4, 100.0).stop                     # it uses up its steps at the seam (board 2-83)
            self.assertEqual((stop.kind, dict(stop.record)), ("max_steps", {"budget": 2000}))

    def test_a_failed_one_does_not_count(self):
        """The first replacement refuses in its stages (once), so it is not taken; the next trial takes its own and the run ends."""
        for h_min, after in self.CASES:
            real, left = st._stepper, [1]

            def stepper(opt, *a):
                if a == (None,) and left[0]:             # run() builds only the replacement's step this way
                    left[0] = 0
                    return lambda *_: st.Stop("planted", {})
                return real(opt, *a)
            with self.subTest(h_min=h_min, after=after), mock.patch.object(st, "_stepper", stepper):
                r = self.go(1.0, h_min, after)
                self.assertEqual((left, r.counters.exact_failed), ([0], 1))
                self.ends(r, 1.0, after)


#: the replacement's length made again from the two rounded x (as before board 2-75), and two found edges compared by them
AGAIN = ("                ev, x_e, s_e = best_l\n", "                ev, x_e, s_e = best_l\n                s_e = x_e - x\n")
BY_X = ("abs(got[0][3]) < abs(best_l[2])", "abs(got[0][0] - x) < abs(best_l[1] - x)")
#: the same in the search for another event before a landed edge: the comparison there, and the re-step just short of the edge
OTHER_BY_X = ("node, _lo = got\n                if best is None or abs(node[3]) < abs(best[1][3]):",
              "node, _lo = got\n                if best is None or abs(node[0] - x) < abs(best[1][0] - x):")
SHORT_BY_X = ("s_near = node_s[3] * (1.0 - back)", "s_near = (node_s[0] - x) * (1.0 - back)")


class EdgeInsideOneDigitOfTheMass(unittest.TestCase):
    """Board 2-75. x is a mass of 3.5e19 kg whose last digit is worth 18 Pa, as deep in a small body; T's slope on P falls at each
    edge. The place of an edge in x is known to 18 Pa, the length of the step to it far better."""
    X, P, T, DP, K = 3.5e19, 1.8e10, 1860.0, -18.0 / 4096, 2e-7

    def go(self, gaps, shift, last_first=False):
        slopes, edges = [self.K, self.K / 5, self.K / 25][:len(gaps) + 2], [1.8442534e10 + shift]
        for q in gaps:
            edges.append(edges[-1] + q)
        f = lambda x, y: (0.0, self.DP, 0.0, slopes[sum(y[1] >= e for e in edges)] * self.DP, 0.0, 0.0)
        evs = [st.Event(f"e{i}", (lambda x, y, e=e: y[1] - e), scale=e, terminal=False, seam=True, component=1) for i, e in enumerate(edges)]
        o = st.Options(rtol=1e-10, floors=(1.0,) * 6, h0=-4e10, h_min=1.194e6, h_max=1e12, max_steps=3000, event_tol=1e-13,
                       event_rewalks=32, event_min_progress=0.0)
        r = st.run(f, self.X, (1.0, self.P, 1.0, self.T, 0.0, 0.0), self.X - 3e11, o, evs[::-1] if last_first else evs)
        t, p = self.T, self.P
        for k, e in zip(slopes, edges):
            t, p = t + k * (e - p), e
        return r.stop.kind == "end" and len(r.events) == len(edges), abs(r.y[3] - t - slopes[len(edges)] * (r.y[1] - p)) / t

    STARTS = [50.0 * i + 0.37 * i * i for i in range(20)]

    def lost(self, gaps, last_first=False):
        """Of the 20 starts, those that stop or miss an edge; the others hold T."""
        got = [self.go(gaps, s, last_first) for s in self.STARTS]
        self.assertLess(max((off for ok, off in got if ok), default=0.0), 1e-14)
        return sum(not ok for ok, _off in got)

    def test_one_edge(self):
        self.assertEqual(self.lost([]), 0)
        with mock.patch.object(st, "run", variant(st.run)):
            self.assertEqual(self.lost([]), 0)
        with mock.patch.object(st, "run", variant(st.run, *AGAIN)):
            self.assertGreater(self.lost([]), 0)

    def test_two_edges_within_one_digit(self):
        for gap in (0.5, 6.0):
            for last_first in (False, True):
                with self.subTest(gap=gap, last_first=last_first):
                    self.assertEqual(self.lost([gap], last_first), 0)
        with mock.patch.object(st, "run", variant(st.run, *BY_X)):
            self.assertGreater(self.lost([0.5], True) + self.lost([6.0], True), 0)

    def unseen(self, gap):
        """Of the 20 starts, those whose run does not stop at a terminal event `gap` Pa before the edge."""
        n = 0
        for shift in self.STARTS:
            edge = 1.8442534e10 + shift
            f = lambda x, y: (0.0, self.DP, 0.0, (self.K if y[1] < edge else self.K / 5) * self.DP, 0.0, 0.0)
            evs = [st.Event("edge", lambda x, y: y[1] - edge, scale=edge, terminal=False, seam=True, component=1),
                   st.Event("end", lambda x, y: y[1] - (edge - gap), scale=edge, terminal=True, seam=False)]
            o = st.Options(rtol=1e-10, floors=(1.0,) * 6, h0=-4e10, h_min=1.194e6, h_max=1e12, max_steps=3000, event_tol=1e-13,
                           event_rewalks=32, event_min_progress=0.0)
            r = st.run(f, self.X, (1.0, self.P, 1.0, self.T, 0.0, 0.0), self.X - 3e11, o, evs)
            n += (r.stop.kind, r.event) != ("event", "end")
        return n

    def test_a_terminal_event_just_before_an_edge_is_met(self):
        for gap in (0.5, 6.0, 15.0):
            self.assertEqual(self.unseen(gap), 0, gap)
        with mock.patch.object(st, "run", variant(st.run)):
            self.assertEqual(self.unseen(0.5), 0)
        for pair in (OTHER_BY_X, SHORT_BY_X):
            with mock.patch.object(st, "run", variant(st.run, *pair)):
                self.assertGreater(self.unseen(0.5), 0, pair[1])


# ── E1 and N1, N2 on the kink (dP/dx 1 → 3 at the seam) ───────────────────────────────────────────────────────────
class Kink(unittest.TestCase):
    def kink_case(self):
        r, nodes = run(kink, PC_KINK, h0=2.0, x1=2.0)
        self.assertEqual([e[0] for e in r.events], ["seam"])
        self.assertGreaterEqual(r.counters.exact_replaced, 1)            # N1's killer (68 on C2)
        self.assertLessEqual(abs(r.events[0][2][1] - PC_KINK), 1e-12)
        self.assertAlmostEqual(r.y[1], PC_KINK + 3.0 * (2.0 - PC_KINK), delta=1e-7)
        return r

    def test_kink_replacement_counted(self):
        self.kink_case()

    def test_N1_identity_passes_mutant_fails(self):
        """N1: the replacement's stages read on the new side (no _old_side). The error test then rejects every
        replacement (68: 29/29/0), so answers and nodes are unchanged; the replacement count is what kills it."""
        with mock.patch.object(st, "run", variant(st.run)):
            self.kink_case()
        mut = variant(st.run, "o2 = _stepper(opt, None)(fo, x, y, s_e, k1)",
                      "o2 = _stepper(opt, None)(f, x, y, s_e, k1)")
        with mock.patch.object(st, "run", mut):
            with self.assertRaises(AssertionError):
                self.kink_case()

    def accepted(self, fn=None):
        with mock.patch.object(st, "run", fn or st.run):
            return run(kink, PC_KINK, h0=2.0, x1=2.0)[0].counters.accepted

    def test_N2_identity_passes_mutant_fails(self):
        """N2: without h_restart the run takes more accepted steps after the landing."""
        base = self.accepted()
        self.assertEqual(self.accepted(variant(st.run)), base)
        mut = variant(st.run, "            h = direction * min(abs(h_restart if h_restart is not None else h), opt.h_max)"
                              "    # A1 impl note 9\n",
                      "            h = direction * min(abs(h), opt.h_max)\n")
        self.assertGreater(self.accepted(mut), base)


# ── 68 B2 on C2: h_restart must not leak through the step_check halve branch ──────────────────────────────────────
class HalveOnce:
    """A step_check that halves once: the first trial whose end sits within 1e-6 of the seam (the replacement)."""

    def __init__(self):
        self.done = False

    def verdict(self, x, y, x_new, y_new, k1, k7):
        if not self.done and abs(y_new[1] - PC_KINK) < 1e-6:
            self.done = True
            return "halve"
        return None

    def commit(self, x, y, x_acc, y_acc):
        return None


class HalveBranch(unittest.TestCase):
    def halve_case(self):
        chk = HalveOnce()
        r, nodes = run(kink, PC_KINK, h0=2.0, x1=2.0, step_check=chk)
        self.assertTrue(chk.done)
        self.assertEqual(r.counters.band_halved, 1)
        self.assertEqual(r.counters.exact_no_landing, 0)    # a halved replacement is not a no-landing replacement
        self.assertEqual([e[0] for e in r.events], ["seam"])
        return r

    def test_halved_replacement_does_not_leak(self):
        self.halve_case()

    def test_mutant_without_the_clear_fails(self):
        with mock.patch.object(st, "run", variant(st.run)):
            self.halve_case()
        mut = variant(st.run, "            h_restart = None                          # 68 B2 on C2: a halved replacement is abandoned (counted\n",
                      "")
        with mock.patch.object(st, "run", mut):
            with self.assertRaises(AssertionError):
                self.halve_case()


# ── E1 on stages: every stage of every accepted step is on one side of each live seam (analytic and table legs) ──────
class StageRecorder:
    """Wraps stepper.step: records, per call, (x, h, the states f was given); `accepted(path)` keeps the calls whose
    (x, x + h) is an accepted interval of the path."""

    def __init__(self):
        self.calls = []
        self.real = st.step

    def step(self, f, x, y, h, k1, stage_f=None):
        seen = []

        def g(xx, yy):
            seen.append(tuple(yy))
            return f(xx, yy)
        out = self.real(g, x, y, h, k1, stage_f) if stage_f is not None else self.real(g, x, y, h, k1)
        self.calls.append((x, h, seen, out))
        return out

    def accepted_stages(self, path):
        ends = {(round(a[0], 15), round(b[0], 15)) for a, b in zip(path, path[1:]) if b[0] != a[0]}
        return [seen for x, h, seen, out in self.calls if (round(x, 15), round(x + h, 15)) in ends]


def one_sided(test, stage_lists, g, tol):
    for seen in stage_lists:
        gs = [g(y) for y in seen]
        gs = [v for v in gs if v is not None and abs(v) > tol]
        test.assertTrue(all(v > 0 for v in gs) or all(v < 0 for v in gs), f"stages on both sides: {gs}")


class StagesOneSided(unittest.TestCase):
    def test_analytic_kink(self):
        rec = StageRecorder()
        with mock.patch.object(st, "step", rec.step):
            r, _ = run(kink, PC_KINK, h0=2.0, x1=2.0)
        stages = rec.accepted_stages(r.path)
        self.assertGreater(len(stages), 0)
        one_sided(self, stages, lambda y: y[1] - PC_KINK, 1e-9)

    def test_table_leg(self):
        """The legacy silicate table (no registry): its own layer events, every accepted step's stages one-sided."""
        mat = lm.interior.MATERIALS["silicate"]
        tp, M = 1800.0, 3.0 * 5.972e24
        R = (3 * M / (4 * math.pi * 4500.0)) ** (1 / 3)
        evs = events.layer_events(mat)
        rec = StageRecorder()
        with mock.patch.object(st, "step", rec.step):
            res = rhs.inward_pass(lm.LegacyView("silicate", mat, tp), M, R, 0.0, tp, 4500.0, events=evs)
        self.assertGreater(len(res.events), 0)
        stages = rec.accepted_stages(res.path)
        self.assertGreater(len(stages), 0)
        for ev in evs:
            if ev.seam:
                one_sided(self, stages, lambda y, ev=ev: ev.g(0.0, y), 1e-9 * ev.scale)


# ── note 9 §1: the replacement's FSAL k7 is re-read unclamped at the root (68 on e0fb28eb) ────────────────────────────
# FsalReread fix registration (ea 12-06, artifacts ea-kernel-fix formal/fsal-fix-registration.md, r2 CLEAR 31e8dfc3): a
# family of legs instead of one leg on a knife edge, the design's new-side reference at g = 0 seam landings computed by the
# test itself, the k7 mutant killed or bit-identical on every leg, and F pinned per platform.
class LandingsOnAndPastTheSeam(unittest.TestCase):
    """What FsalReread's legs no longer show since board 2-75, on a path that lands exactly on some seams and a little past
    others: P' = 1 + 0.3 sin 7x, three times that past the seam, 40 places of the seam; on it the slope reads its old side, as a
    material does. On the seam (g = 0) k1 is read again on the new side, so FsalReread.check needs the new-side reference there
    and nowhere else. Past it (g > 0) the landed node keeps the replacement's k7, so the old-side-k7 mutant is wrong there and
    nowhere else."""
    @staticmethod
    def places(runner):
        """Per place: (the landing's g, k1 off the design reference?, k1 off f(x, y)?)."""
        out = []
        for i in range(40):
            pc = 0.3 + 0.01 * i + 1e-3 * i * i / 7
            seam = seam_at(pc)
            f = lambda x, y: (0.0, (1.0 + 0.3 * math.sin(7.0 * x)) * (1.0 if y[1] <= pc else 3.0), 0.0, 0.0, 0.0, 0.0)
            r = runner(f, 0.0, (1.0, 0.0, 1.0, 1.0, 0.0, 0.0), 2.0, opt(2.0), [seam])
            if (r.stop.kind, len(r.events), r.counters.exact_replaced) != ("end", 1, 1):
                raise AssertionError((pc, r.stop, r.counters))
            out.append((r.events[0][2][1] - pc, *(FsalReread.check(r, f, [seam], design_reference=d)[0] > FsalReread.REL_K1 for d in (True, False))))
        return out

    def test_the_code_is_right_and_the_old_reference_wrong_on_the_seam_only(self):
        for runner in (st.run, variant(st.run)):
            got = self.places(runner)
            self.assertEqual([off for _g, off, _old in got], [False] * 40)
            self.assertEqual([old for _g, _off, old in got], [g == 0.0 for g, _off, _old in got])
            self.assertEqual({old for _g, _off, old in got}, {True, False})            # both kinds of landing occur

    def test_the_old_side_k7_is_wrong_past_the_seam_only(self):
        got = self.places(variant(st.run, FsalReread.K7_OLD, FsalReread.K7_NEW))
        self.assertEqual([off for _g, off, _old in got], [g > 0.0 for g, _off, _old in got])
        self.assertEqual({off for _g, off, _old in got}, {True, False})


class FsalReread(unittest.TestCase):
    """On the legacy silicate table leg (shipped leg T_pot 1800 K, M = 3 Earth masses, ρ = 4500 kg/m³) and a family of
    143 legs around it (11 T_pot values, each also with T_pot, M or ρ moved by ±1 and ±2 ulp):

    - structural: every path node's k1 equals the test's reference within REL_K1. The reference is f(x, y), except at a
      landing of a seam event with g == 0.0 exactly where f jumps across the seam: there the design starts the next step
      on the new side (A1 impl §A1.3 «the step restarts on the new side»; P1R-G1-C-01 «k1 re-read one ulp past the
      seam»), so the reference is the test's own read one ulp past the seam (never stepper._new_side_k1 itself);
    - the replacement's old-side-k7 mutant is, on every leg, either killed or bit-identical to the identity copy (same
      counters, every path node, F): «not killed and different» fails by name. On these legs it is bit-identical
      since board 2-75, so its kill is shown in LandingsOnAndPastTheSeam;
    - three mutants of stepper._new_side_k1 (k1 left as landed; read at the seam value; `toward` flipped) each turn the
      family red on at least one leg: the first two by the structural check, the flipped one by its named Stop
      «seam_side_unreached» (light-grid formal step 3 §4, S3-C (b));
    - the bounded loop is bit-identical to the base loop on every leg (S3-C (c)): a copy of _new_side_k1 with the base's
      unbounded loop put back gives the same path, counters and F;
    - F on the shipped leg is pinned per platform at REL_F; a platform with no pin fails by name.
    The nudge loop is bounded at NUDGE_MAX (light-grid formal step 3 §4, frozen 54ac771a), so a flipped `toward` ends in
    a named Stop rather than spinning; FAMILY_WALL_MAX below stays as the family's own wall guard."""
    M, RHO = 3.0 * 5.972e24, 4500.0
    TPS = (1700.0, 1725.0, 1750.0, 1775.0, 1790.0, 1800.0, 1810.0, 1825.0, 1850.0, 1875.0, 1900.0)
    ULPS = (-2, -1, 1, 2)
    F_LEG = 1800.0
    F_PIN = {"Darwin-arm64": 0.0966013118349986,       # identity copy on bc71db0a + C1/C2 (68's figure); Mac at 45a7d396
             "Linux-x86_64": 0.09660131183413949}      # PC tests at 8b86e1b9 (board 2-75 moved the steps), 12-28
    REL_K1, REL_F = 1e-9, 1e-12                         # identity max |k1 − f|/|f| 1.5e-11 (68)
    FAMILY_WALL_MAX = 600.0                             # s; the family takes ≈ 30 s on the Mac
    K7_OLD = "                    h, out = s_e, (o2[0], o2[1], k7n)\n"
    K7_NEW = "                    h, out = s_e, o2\n"
    #: light-grid formal step 3 §4: the flipped-`toward` mutant, and the base's unbounded loop for the identity (S3-C)
    TOWARD = ("    toward = math.inf if g0 < 0.0 else -math.inf\n", "    toward = -math.inf if g0 < 0.0 else math.inf\n")
    BOUNDED_LOOP = (
        "    nudges, gy = 1, None                            # light-grid formal step 3 §4: ulps moved off the seam value\n"
        "    while True:\n"
        "        if nudges > NUDGE_MAX:                      # at most NUDGE_MAX ulps; past it, a named Stop\n"
        "            return Stop(\"seam_side_unreached\", {\"event\": ev.name, \"x\": x, \"nudges\": nudges - 1, \"g\": gy})\n"
        "        gy = ev.g(x, yy)\n"
        "        if gy is None:                              # undefined past the seam: a named Stop, never read as 0\n"
        "            return Stop(\"seam_side_undefined\", {\"event\": ev.name, \"x\": x, \"nudges\": nudges})\n"
        "        if gy * g0 < 0.0:\n"
        "            return f(x, yy)\n"
        "        yy = tuple(math.nextafter(w, toward) if j == c else w for j, w in enumerate(yy))\n"
        "        nudges += 1\n")
    BASE_LOOP = ("    while (ev.g(x, yy) or 0.0) * g0 >= 0.0:\n"
                 "        yy = tuple(math.nextafter(w, toward) if j == c else w for j, w in enumerate(yy))\n"
                 "    return f(x, yy)\n")

    @staticmethod
    def platform_key():
        import platform
        return f"{platform.system()}-{platform.machine()}"

    @staticmethod
    def nudge(v, k):
        for _ in range(abs(k)):
            v = math.nextafter(v, math.inf if k > 0 else -math.inf)
        return v

    @classmethod
    def _leg(cls, tp, M, rho, runner):
        mat = lm.interior.MATERIALS["silicate"]
        R = (3 * M / (4 * math.pi * rho)) ** (1 / 3)
        evs = events.layer_events(mat)
        view = lm.LegacyView("silicate", mat, tp)
        with mock.patch.object(st, "run", runner):
            res = rhs.inward_pass(view, M, R, 0.0, tp, rho, events=evs)
        return res, rhs.make_rhs(view), evs

    @classmethod
    def leg_at(cls, tp):
        """The shipped leg at T_pot `tp` on the real stepper.run (the PC's «measure» run prints its F)."""
        return cls._leg(tp, cls.M, cls.RHO, st.run)[0]

    @classmethod
    def family(cls):
        out = []
        for tp in cls.TPS:
            out.append((tp, cls.M, cls.RHO))
            for which in range(3):
                for k in cls.ULPS:
                    a = [tp, cls.M, cls.RHO]
                    a[which] = cls.nudge(a[which], k)
                    out.append(tuple(a))
        return out

    @staticmethod
    def past(ev, x, y, g0):
        """The design's new-side point: component c set to the seam value, then moved one ulp at a time away from g0's
        side until g changes sign (at most 64 ulp)."""
        c = ev.component
        toward = math.inf if g0 < 0.0 else -math.inf
        v = y[c] - ev.g(x, y)
        yy = tuple(v if j == c else w for j, w in enumerate(y))
        for _ in range(64):
            yy = tuple(math.nextafter(w, toward) if j == c else w for j, w in enumerate(yy))
            g = ev.g(x, yy)
            if g is not None and g * g0 < 0.0:
                return yy
        raise AssertionError(f"no new-side point within 64 ulp of seam {ev.name} at x = {x!r}")

    @classmethod
    def check(cls, res, f, evs, design_reference=True):
        """(worst |k1 − ref|/|ref| over every path node, the number of nodes that took the new-side reference)."""
        seams = {e.name: e for e in evs if e.seam and e.component is not None}
        landed = {}
        for name, x, _y in res.events:
            landed.setdefault(x, []).append(name)
        worst, alt = 0.0, 0
        for i, (x, y, k1) in enumerate(res.path):
            ref = f(x, y)
            if isinstance(ref, st.Stop):
                continue
            for name in landed.get(x, ()):
                ev = seams.get(name)
                if ev is None or i == 0:
                    continue
                g, g0 = ev.g(x, y), ev.g(*res.path[i - 1][:2])
                if g is None or not g0:
                    continue
                if g * g0 > 0.0:                        # _land returns only g·g0 ≤ 0: an old-side landing is a defect
                    raise AssertionError(f"old-side landing on seam {name} at node {i} (g = {g!r}, g0 = {g0!r})")
                if g == 0.0 and design_reference:
                    new = f(x, cls.past(ev, x, y, g0))
                    if max(abs(a - b) / abs(b) if b != 0.0 else 0.0 for a, b in zip(new, ref)) > cls.REL_K1:
                        ref, alt = new, alt + 1
            for a, b in zip(k1, ref):
                worst = max(worst, abs(a - b) / abs(b) if b != 0.0 else (0.0 if a == 0.0 else math.inf))
        return worst, alt

    @staticmethod
    def same(r1, r2):
        c1, c2 = r1.counters, r2.counters
        return (r1.F == r2.F and r1.path == r2.path
                and (c1.accepted, c1.rejected, c1.exact_replaced) == (c2.accepted, c2.rejected, c2.exact_replaced))

    @classmethod
    def classify(cls, worst_mut, r_ident, r_mut):
        if worst_mut > cls.REL_K1:
            return "killed"
        return "inert" if cls.same(r_ident, r_mut) else "live"

    @classmethod
    def setUpClass(cls):
        import time
        t0 = time.time()
        ident, k7 = variant(st.run), variant(st.run, cls.K7_OLD, cls.K7_NEW)

        def nsk_unchanged(f, ev, x, y, k1, g0):
            return k1

        def nsk_at_seam(f, ev, x, y, k1, g0):
            g = ev.g(x, y)
            if g is None or g * g0 < 0.0:
                return k1
            c = ev.component
            v = y[c] - g
            return f(x, tuple(v if j == c else w for j, w in enumerate(y)))

        flipped = variant(st._new_side_k1, *cls.TOWARD)
        base_loop = variant(st._new_side_k1, cls.BOUNDED_LOOP, cls.BASE_LOOP)

        def unreached(res):
            rec = res.stop.record if res.stop.kind == "refused" else None
            return isinstance(rec, st.Stop) and rec.kind == "seam_side_unreached"

        cls.rows = []
        for a in cls.family():
            ri, f, evs = cls._leg(*a, ident)
            wi, alt = cls.check(ri, f, evs)
            w_old, _ = cls.check(ri, f, evs, design_reference=False)
            rm, fm, evm = cls._leg(*a, k7)
            wm, _ = cls.check(rm, fm, evm)
            red = {}
            for name, fn in (("unchanged", nsk_unchanged), ("at_seam", nsk_at_seam), ("toward_flipped", flipped)):
                with mock.patch.object(st, "_new_side_k1", fn):
                    rx, fx, evx = cls._leg(*a, ident)
                red[name] = unreached(rx) if name == "toward_flipped" else cls.check(rx, fx, evx)[0] > cls.REL_K1
            with mock.patch.object(st, "_new_side_k1", base_loop):
                rb, _fb, _eb = cls._leg(*a, ident)
            cls.rows.append({"leg": a, "ident": ri, "worst": wi, "alt": alt, "worst_old_ref": w_old,
                             "k7": cls.classify(wm, ri, rm), "replaced": ri.counters.exact_replaced, "nsk": red,
                             "base_loop_same": cls.same(ri, rb)})
        cls.wall = time.time() - t0
        kinds = {}
        for r in cls.rows:
            kinds.setdefault(r["replaced"], {"killed": 0, "inert": 0, "live": 0})[r["k7"]] += 1
        print(f"\nFsalReread family on {cls.platform_key()}: {len(cls.rows)} legs in {cls.wall:.0f} s; identity worst "
              f"{max(r['worst'] for r in cls.rows):.3g}; new-side reference nodes "
              f"{sum(r['alt'] for r in cls.rows)} on {sum(1 for r in cls.rows if r['alt'])} legs; k7 mutant by "
              f"exact_replaced {dict(sorted(kinds.items()))}; _new_side_k1 mutants red on "
              f"{sum(r['nsk']['unchanged'] for r in cls.rows)} / {sum(r['nsk']['at_seam'] for r in cls.rows)} / "
              f"{sum(r['nsk']['toward_flipped'] for r in cls.rows)} legs (unchanged / at_seam / toward_flipped); "
              f"base loop identical on {sum(r['base_loop_same'] for r in cls.rows)} legs")

    def test_family_wall(self):
        self.assertLessEqual(self.wall, self.FAMILY_WALL_MAX, "the FsalReread family ran past its wall guard")

    def test_structural_on_every_leg(self):
        bad = [(r["leg"], r["worst"]) for r in self.rows if r["worst"] > self.REL_K1]
        self.assertEqual(bad, [], "identity k1 off the design reference")
        self.assertGreaterEqual(sum(r["alt"] for r in self.rows), 1, "no g = 0 seam landing in the family: the "
                                                                      "new-side reference is never exercised")

    def test_reference_rule_mutant_is_red(self):
        """Negative control: f(x, y) at every node (the old branch at g = 0) turns the identity red exactly on the legs
        that took the new-side reference. Since board 2-75 every leg does; that it stays green elsewhere is shown in
        LandingsOnAndPastTheSeam."""
        red = {r["leg"] for r in self.rows if r["worst_old_ref"] > self.REL_K1}
        self.assertEqual(red, {r["leg"] for r in self.rows if r["alt"]})
        self.assertTrue(red)

    def test_k7_mutant_killed_or_inert_on_every_leg(self):
        live = [r["leg"] for r in self.rows if r["k7"] == "live"]
        self.assertEqual(live, [], "the old-side-k7 mutant is neither killed nor bit-identical on these legs")

    def test_classify_names_a_live_mutant(self):
        """Planted: a mutant result identical but for F × (1 + 1e-12) on an inert leg is «live», not «inert»."""
        import dataclasses
        r = next(r for r in self.rows if r["k7"] == "inert")["ident"]
        moved = dataclasses.replace(r, F=r.F * (1.0 + 1e-12))
        self.assertEqual(self.classify(0.0, r, r), "inert")
        self.assertEqual(self.classify(0.0, r, moved), "live")

    def test_new_side_k1_mutants_are_red(self):
        for name in ("unchanged", "at_seam", "toward_flipped"):
            with self.subTest(mutant=name):
                self.assertGreaterEqual(sum(r["nsk"][name] for r in self.rows), 1)

    def test_bounded_loop_is_the_base_loop_on_every_leg(self):
        """S3-C (c): the base's unbounded loop, put back into a copy of _new_side_k1, gives the same path, counters
        and F as the bounded one on every leg (light-grid formal step 3 §4.2: bit identity checked, not assumed)."""
        self.assertEqual([r["leg"] for r in self.rows if not r["base_loop_same"]], [])

    def test_f_pinned_per_platform(self):
        key = self.platform_key()
        if key not in self.F_PIN:
            self.fail(f"no F pin for platform {key}: measure it on that machine and register it")
        F = self.leg_at(self.F_LEG).F
        self.assertLessEqual(abs(F - self.F_PIN[key]), self.REL_F * abs(self.F_PIN[key]), f"F on {key}: {F!r}")

    def test_unknown_platform_fails_by_name(self):
        with mock.patch.object(FsalReread, "platform_key", staticmethod(lambda: "Plan9-mips")):
            with self.assertRaises(AssertionError) as cm:
                self.test_f_pinned_per_platform()
        self.assertIn("no F pin for platform Plan9-mips", str(cm.exception))

class NudgeBound(unittest.TestCase):
    """Light-grid formal step 3 §4 (frozen 54ac771a), S3-C (a) and the negative control of (c): the walk off a seam value
    is bounded and names its end."""

    @staticmethod
    def seam(g_of_p):
        return st.Event("planted_seam", lambda x, y: g_of_p(y[1]), seam=True, component=1)

    @staticmethod
    def f(x, y):
        return (0.0, 1.0, 0.0, 0.0, 0.0, 0.0)

    def alarm(self, seconds=10):
        import signal

        def fire(*_a):
            raise AssertionError(f"_new_side_k1 did not return within {seconds} s (an unbounded loop)")
        old = signal.signal(signal.SIGALRM, fire)
        signal.alarm(seconds)
        self.addCleanup(signal.signal, signal.SIGALRM, old)
        self.addCleanup(signal.alarm, 0)

    def test_g_none_past_the_seam_is_named(self):
        """(a) g is None one ulp past the seam: Stop «seam_side_undefined» (the base read it as 0 and never ended)."""
        self.alarm()
        p_b = 5.0e9
        ev = self.seam(lambda p: p - p_b if p <= p_b else None)
        y = (0.0, p_b, 1600.0, 1600.0, 0.0, 0.0)
        got = st._new_side_k1(self.f, ev, 0.0, y, self.f(0.0, y), -1.0)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual((got.kind, got.record["nudges"]), ("seam_side_undefined", 1))

    def test_no_crossing_is_named_at_the_bound(self):
        """A g that never changes sign: Stop «seam_side_unreached» after exactly NUDGE_MAX ulps."""
        self.alarm()
        ev = self.seam(lambda p: -1.0 if p > 0.0 else 0.0)
        y = (0.0, 5.0e9, 1600.0, 1600.0, 0.0, 0.0)
        got = st._new_side_k1(self.f, ev, 0.0, y, self.f(0.0, y), -1.0)
        self.assertEqual((got.kind, got.record["nudges"]), ("seam_side_unreached", st.NUDGE_MAX))

    def test_the_solve_refuses_by_name(self):
        """(a): the stepper's wrapped Stop maps to the solve refusal of the same name."""
        from solver import refusals, solve as sv     # the pass sets `state` (note 13 §3); the vocabularies are real
        for kind, rec in (("seam_side_undefined", {"event": "e", "x": 1.0, "nudges": 1}),
                          ("seam_side_unreached", {"event": "e", "x": 1.0, "nudges": 64, "g": -1.0})):
            with self.subTest(kind=kind):
                stop = st.Stop("refused", st.Stop(kind, rec), state={"m": 1.0, "r": 3.0e6, "P": 5.0e9, "T": 1900.0})
                ref = sv._to_refusal(stop, "mantle", 1.0, sorted(refusals.CLOSURE_KINDS)[0], "accepted")
                self.assertEqual(ref.id, f"solve.{kind}")

    def test_nudge_max_zero_refuses_every_landing(self):
        """Negative control of (c): with NUDGE_MAX 0 the shipped leg's first seam landing refuses, so (c)'s identity
        check can see the bound."""
        with mock.patch.object(st, "NUDGE_MAX", 0):
            res = FsalReread.leg_at(FsalReread.F_LEG)
        self.assertEqual(res.stop.kind, "refused")
        self.assertEqual(res.stop.record.kind, "seam_side_unreached")


# ---- light-grid formal step 3, note 4: _new_side_k1 per event kind (moved here from a new file so it runs wired;
#      no registry load at import, so stale fall sets cannot hide it) ----
from types import SimpleNamespace  # noqa: E402

_NS_PB, _NS_K = 23.83e9, 9.4e6
_NS_VA, _NS_VB = 1.0 / 3717.0, 1.0 / 3720.0


class _NsLib:                                     # test_switchover's planted linear-G pair (ρ 3717 → 3720 at 23.83 GPa)
    def __init__(self, a):
        self.a = a

    def at(self, p, t):
        if self.a:
            dv = _NS_VA - _NS_VB
            return {"rho": 1.0 / _NS_VA, "g": _NS_VA * p - dv * _NS_K * t + dv * (_NS_K * 1600.0 - _NS_PB)}
        return {"rho": 1.0 / _NS_VB, "g": _NS_VB * p}


def _ns_view(transitions=(), seams=(), source_seams=(), boundary_pressure=None, phases=()):
    return SimpleNamespace(phases=phases, seams=lambda: seams, source_seams=lambda: source_seams,
                           transitions=lambda: transitions, boundary_pressure=boundary_pressure)


def _ns_kinds():
    """(label, Event, landed y): one event per kind. seam, curve, gibbs, source_seam and nh3_isotherm come from their own
    constructors (record_events on a planted view, ammonia_events on a planted Ammonia); coexist_row and lgside_c/r are
    hand-built with their constructors' g form (coexist.py, light_read.py), so a change to those two constructors is not
    caught here. Every non-library curve form takes record_events' one `else` branch, so «curve» stands for all of them;
    onset events carry component None and never reach _new_side_k1. A melting curve is terminal but held (2-24 part E), so
    it does reach it."""
    out = []
    (ev,) = events.record_events(_ns_view(seams=(_NS_PB,)))
    out.append(("seam", ev, (0.0, _NS_PB, 1600.0, 1600.0, 0.0, 0.0)))
    curve = {"form": "clapeyron"}                                     # any non-library form: P_b(T) from the view
    (ev,) = events.record_events(_ns_view(transitions=((("a", "b"), "solid_solid", curve),),
                                       boundary_pressure=lambda c, t: _NS_PB + _NS_K * (t - 1600.0),
                                       phases=(SimpleNamespace(id="a"), SimpleNamespace(id="b"))))
    out.append(("curve", ev, (0.0, _NS_PB + _NS_K * 10.0, 1610.0, 1610.0, 0.0, 0.0)))
    (ev,) = events.record_events(_ns_view(transitions=((("a", "b"), "melting", curve),),
                                       boundary_pressure=lambda c, t: _NS_PB + _NS_K * (t - 1600.0),
                                       phases=(SimpleNamespace(id="a"), SimpleNamespace(id="b"))))
    out.append(("melting", ev, (0.0, _NS_PB + _NS_K * 10.0, 1610.0, 1610.0, 0.0, 0.0)))
    (ev,) = events.record_events(_ns_view(transitions=((("a", "b"), "solid_solid", {"form": "library"}),),
                                       phases=(SimpleNamespace(id="a", library=_NsLib(True)),
                                               SimpleNamespace(id="b", library=_NsLib(False)))))
    out.append(("gibbs", ev, (0.0, _NS_PB, 1600.0, 1600.0, 0.0, 0.0)))
    (ev,) = events.record_events(_ns_view(source_seams=((273.15, ("ih_cold", "Ih")),)))
    out.append(("source_seam", ev, (0.0, 1.0e6, 273.15, 273.15, 0.0, 0.0)))
    ev = events.ammonia_events(type("Ammonia", (), {})())[0]               # its own constructor, a planted Ammonia
    t_k = float(ev.name.split(":", 1)[1])
    out.append(("nh3_isotherm", ev, (0.0, 1.0e8, t_k, t_k, 0.0, 0.0)))
    out.append(("coexist_row", st.Event("coexist-row:c:0", (lambda m, y: y[1] - 1.3e10), scale=1.3e10,
                                        terminal=False, seam=True, component=1), (0.0, 1.3e10, 2000.0, 2000.0, 0.0, 0.0)))
    out.append(("lgside_c", st.Event("lgside:c3", (lambda m, y: y[1] - 4.0e10), scale=4.0e10, terminal=False,
                                     seam=True, component=1, tag={"side": True}), (0.0, 4.0e10, 2500.0, 2500.0, 0.0, 0.0)))
    out.append(("lgside_r", st.Event("lgside:r2", (lambda m, y: y[2] - 2400.0), scale=2400.0, terminal=False,
                                     seam=True, component=2, tag={"side": True}), (0.0, 4.1e10, 2400.0, 2400.0, 0.0, 0.0)))
    return out


_NS_SIGNS = (1.0, -1.0)                           # the old side's sign g0: _new_side_k1 moves against it, so each kind
#   runs at both (r2 HOLD on note 4, H1: at one sign a jump that drops copysign(·, g0) went unseen here)


def _ns_landed(ev, y, g0):
    """y on the old side of sign g0 (g·g0 ≥ 0), as `_new_side_k1` requires. Every state `_ns_kinds` builds has g = 0
    (gibbs too: the planted G pair meets exactly at 23.83 GPa, 1600 K), so both signs share it; a state with g on the
    other side would step off the seam toward g0 by doubling ulps (g rises with the component for every kind here)."""
    c, step = ev.component, math.ulp(y[ev.component])
    w = y
    for _ in range(64):
        if ev.g(0.0, w) * g0 >= 0.0:
            return w
        w = tuple(u + g0 * step if j == c else u for j, u in enumerate(y))
        step *= 2.0
    raise AssertionError(f"{ev.name}: no landed state with g·g0 ≥ 0 at g0 = {g0}")


def _ns_cases():
    """(label, Event, landed y, g0): every kind at each old-side sign."""
    return [(label, ev, _ns_landed(ev, y, g0), g0) for label, ev, y in _ns_kinds() for g0 in _NS_SIGNS]


def _ns_dead_band(ev, y, g0, width):
    """ev with g held on the old side (sign g0) within `width` of the seam value in its component."""
    c, v = ev.component, y[ev.component] - ev.g(0.0, y)

    def g(m, w):
        got = ev.g(m, w)
        if got is not None and abs(w[c] - v) <= width:
            return g0 * 1e-300
        return got
    return st.Event(ev.name, g, scale=ev.scale, terminal=ev.terminal, seam=ev.seam, component=c, tag=ev.tag,
                    new_side=ev.new_side)


def _ns_undefined_past(ev, y, g0):
    def g(m, w):
        got = ev.g(m, w)
        return None if got is not None and got * g0 < 0.0 else got
    return st.Event(ev.name, g, scale=ev.scale, terminal=ev.terminal, seam=ev.seam, component=ev.component,
                    tag=ev.tag, new_side=ev.new_side)


def _ns_reach(label, ev, y):
    """The kind's reach in the component: NUDGE_MAX ulps for a walk kind, OLD_SIDE_MARGIN·|v| for gibbs."""
    v = y[ev.component] - ev.g(0.0, y)
    return st.NUDGE_MAX * math.ulp(v) if label != "gibbs" else st.OLD_SIDE_MARGIN * abs(v)


def _ns_bound_field(stop):
    """Which bound a seam refusal names (note 4 ed. 3): "jump" for a gibbs-form event, «absent» for a walk kind, whose
    record is step 3's own, key for key."""
    return stop.record["new_side"] if "new_side" in stop.record else "absent"


class NewSideByKind(unittest.TestCase):
    """Light-grid formal step 3, note 4: each event kind at a landed state. (a) the read crosses: walk kinds one ulp past
    the seam value, bit for bit as before step 3, gibbs by one jump to the mirror of _old_side's clamp; (b) a dead band
    holding g on the old side within half the kind's reach crosses, within twice it refuses «seam_side_unreached» (walk:
    NUDGE_MAX ulps; gibbs: OLD_SIDE_MARGIN·|v|); (c) a g that is None past the seam refuses «seam_side_undefined». Every case runs at both old-side signs g0 = ±1."""

    def test_form_by_kind(self):
        """Only the gibbs boundary jumps; every other kind walks, as before step 3."""
        got = {label: ev.new_side for label, ev, _ in _ns_kinds()}
        self.assertEqual(got, {k: ("jump" if k == "gibbs" else "walk") for k in got})

    def test_a_crosses_and_walk_kinds_move_one_ulp(self):
        for label, ev, y, g0 in _ns_cases():
            with self.subTest(kind=label, g0=g0):
                yy = st._new_side_k1(lambda x, w: w, ev, 0.0, y, None, g0)
                self.assertNotIsInstance(yy, st.Stop)
                self.assertLess(ev.g(0.0, yy) * g0, 0.0)
                c, v = ev.component, y[ev.component] - ev.g(0.0, y)
                if label != "gibbs":                         # bit for bit: one ulp off the seam value (by kind, not by
                    #   the event's own new_side, so a mutant that makes every event jump goes red here)
                    self.assertEqual(yy[c], math.nextafter(v, math.inf if g0 < 0.0 else -math.inf))
                else:                                         # the mirror of _old_side's clamp
                    self.assertEqual(yy[c], v - math.copysign(st.OLD_SIDE_MARGIN * abs(v), g0))
                self.assertEqual([w for j, w in enumerate(yy) if j != c], [w for j, w in enumerate(y) if j != c])

    def test_b_dead_band_inside_crosses_outside_refuses(self):
        for label, ev, y, g0 in _ns_cases():
            reach = _ns_reach(label, ev, y)
            with self.subTest(kind=label, g0=g0, band="inside"):
                yy = st._new_side_k1(lambda x, w: w, _ns_dead_band(ev, y, g0, 0.5 * reach), 0.0, y, None, g0)
                self.assertNotIsInstance(yy, st.Stop)
            with self.subTest(kind=label, g0=g0, band="outside"):
                got = st._new_side_k1(lambda x, w: w, _ns_dead_band(ev, y, g0, 2.0 * reach), 0.0, y, None, g0)
                self.assertIsInstance(got, st.Stop)
                self.assertEqual(got.kind, "seam_side_unreached")
                self.assertEqual(_ns_bound_field(got), "jump" if label == "gibbs" else "absent")

    def test_c_undefined_past_the_seam_refuses(self):
        for label, ev, y, g0 in _ns_cases():
            with self.subTest(kind=label, g0=g0):
                got = st._new_side_k1(lambda x, w: w, _ns_undefined_past(ev, y, g0), 0.0, y, None, g0)
                self.assertIsInstance(got, st.Stop)
                self.assertEqual(got.kind, "seam_side_undefined")
                self.assertEqual(_ns_bound_field(got), "jump" if label == "gibbs" else "absent")

    def test_the_refusal_names_the_bound(self):
        """Note 4 ed. 3 (directing 12-09: the refusal must show which bound applied; a gibbs and a curve event share the
        name «phase:a|b»): solve's mapping carries the jump's `new_side` into both refusals' evidence, bare or wrapped in
        a refused stage, and a walk kind's evidence has no such key. solve is imported here, not at module import."""
        from solver import solve as sv
        for label, ev, y, g0 in _ns_cases():
            for kind, plant in (("seam_side_unreached", lambda: _ns_dead_band(ev, y, g0, 2.0 * _ns_reach(label, ev, y))),
                                ("seam_side_undefined", lambda: _ns_undefined_past(ev, y, g0))):
                got = st._new_side_k1(lambda x, w: w, plant(), 0.0, y, None, g0)
                for wrap in ("bare", "refused"):
                    with self.subTest(kind=label, g0=g0, refusal=kind, wrap=wrap):
                        self.assertEqual(got.kind, kind)
                        node = {"m": 1.5, "r": 2.5, "P": 3.5e9, "T": 4500.0}        # both ids require a reached state
                        stop = st.Stop(got.kind, got.record, node) if wrap == "bare" else st.Stop("refused", got, node)
                        evd = sv._to_refusal(stop, "fixture.solve", 1.0, "R", "wall").evidence
                        self.assertEqual(evd.get("new_side", "absent"), "jump" if label == "gibbs" else "absent")
                        self.assertEqual(evd["event_name"], ev.name)

    def test_gibbs_worst_planted_case_554_ulps_and_the_jump_covers_it(self):
        """test_switchover's worst walk met its first sign change at 554 ulps (ea nudge_count, r2 reproduced at 9b02b70a);
        the jump is OLD_SIDE_MARGIN·|v| ≈ 2.5e4 ulps at 23.83 GPa, and a 554-ulp dead band crosses under it."""
        for label, ev, y, g0 in _ns_cases():
            if label != "gibbs":
                continue
            with self.subTest(g0=g0):
                v = y[1] - ev.g(0.0, y)
                self.assertGreater(st.OLD_SIDE_MARGIN * abs(v) / math.ulp(v), 4 * 554)
                yy = st._new_side_k1(lambda x, w: w, _ns_dead_band(ev, y, g0, 554 * math.ulp(v)), 0.0, y, None, g0)
                self.assertNotIsInstance(yy, st.Stop)
                self.assertLess(ev.g(0.0, yy) * g0, 0.0)


if __name__ == "__main__":
    unittest.main()
