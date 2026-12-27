# 엔트로피 규칙(노트 16) 시험 — 장난감 격자에서 실제 스텝 코드로 걸어 s 가 지켜지는지, 구간이 언제 끝나는지, 들어가는 칸이 맞는지, 그리고 변이마다 빨간지
"""python -m unittest solver.tests.test_entropy_hold"""
from __future__ import annotations

import copy
import dataclasses
import math
import unittest
from unittest import mock

import numpy as np

from solver import context, entropy_hold as eh, light_read as L, read_view as rv, reference_column as rc, rhs, solve as sv, stepper as st

M, R = 5.97e24, 6.371e6
P0 = 2.0e9


def grid(status=None, step=30.0, flip=()):
    """Two fields split along a slanted line, so the path meets steps at P columns and at T rows. `step`: the entropy jump."""
    x = np.linspace(math.log(1e9), math.log(2.0e11), 41)
    T = np.linspace(1000.0, 3000.0, 41)
    X, TT = np.meshgrid(x, T)
    key = ((TT - 1000.0) / 50.0 > 6.0 + 0.7 * np.arange(41)[None, :]).astype(int)
    s = 1200.0 * np.log(TT) - 60.0 * (X - x[0]) + step * key
    V = 3.0e-4 * np.exp(-0.05 * (X - x[0])) * (1.0 + 2.0e-5 * TT) * (1.0 + 0.01 * key)
    st_ = np.zeros_like(key)
    kw = {}
    if status is not None:
        st_[status] = L.HELD
        kw = dict(node_dtdp=np.full(key.shape, 5e-9), node_props={k: np.full(key.shape, v) for k, v in
                                                                   {"c_p": 1200.0, "alpha": 2e-5, "K_T": 3e11}.items()})
    return L.GridRead(x, T, key, st_, s, V, band_mode="bilin-sall", field_check=9, frozen_fill="held",
                      labels={0: "lo", 1: "hi"}, **kw)


def view(read):
    return rv.ReadView(read, 0.0, "toy", "stamp")


def walk(read, t0=1600.0, frac=0.75, opt=None, v=None):
    """The layer from the surface to mass `frac`·M, by the engine's own segment."""
    v = v or view(read)
    if v.hold is not None:
        v.reset_pass()
    o = opt or context.Options()
    res = sv._segment(v, M, M, (R, P0, t0, t0, 0.0, 0.0), ("m", frac * M), R, o, None)
    return v, res


def off_s0(read, res, skip=()):
    """max |s − s0|·T/c_p over the nodes strictly inside a cell, s0 the first node's."""
    s0, worst = read.state(res.path[0][1][1], res.path[0][1][2])["s"], 0.0
    for m, y, _k in res.path:
        if min(abs(y[1] / math.exp(a) - 1) for a in read.x) < 1e-9 or min(abs(y[2] - b) for b in read.T) < 1e-9:
            continue
        d = read.state(y[1], y[2])
        worst = max(worst, abs(d["s"] - s0) * y[2] / d["c_p"])
    return worst


class Cell(unittest.TestCase):
    def test_t_of_entropy_inverts_the_cells_own_form_and_leaves_no_count(self):
        g = grid()
        n = dict(g.counts)
        for i in range(0, 40, 3):
            for j in range(0, 40, 3):
                p, t = math.exp(0.3 * g.x[j] + 0.7 * g.x[j + 1]), 0.6 * g.T[i] + 0.4 * g.T[i + 1]
                s, cp = g.cell_entropy(i, j, p, t)
                self.assertEqual(s, float(g.state(p, t)["s"]))
                n = dict(g.counts)
                self.assertAlmostEqual(g.t_of_entropy(i, j, p, s, t + 3.0), t, delta=1e-9)
                self.assertEqual(g.counts, n)

    def test_none_outside_the_cells_range_and_never_on_a_line(self):
        g = grid()
        p = math.exp(0.5 * (g.x[10] + g.x[11]))
        top = g.cell_entropy(10, 10, p, float(g.T[11]))[0]
        self.assertIsNone(g.t_of_entropy(10, 10, p, top + 1e-6, 1520.0))
        got = g.t_of_entropy(10, 10, p, top - 1e-13 * top, 1520.0)
        self.assertTrue(got is None or g.T[10] < got < g.T[11])

    def test_no_entropy_in_a_held_cell(self):
        g = grid(status=(slice(10, 14), slice(10, 14)))
        self.assertIsNone(g.cell_entropy(11, 11, math.exp(g.x[11] + 0.01), float(g.T[11]) + 5.0))
        self.assertIsNone(g.cell_entropy(-1, 5, 1e10, 1500.0))


class Walk(unittest.TestCase):
    def test_entropy_is_kept_and_without_the_rule_it_is_not(self):
        g = grid()
        v, res = walk(g)
        self.assertEqual(res.stop.kind, "end")
        rep = v.hold.report()
        self.assertGreater(rep["moves"], 5)
        self.assertEqual(rep["stretches"], 1)
        self.assertLess(rep["max_left_K"], 0.02)
        kept = off_s0(g, res)
        with mock.patch.object(eh.EntropyHold, "t_new", lambda *a: None):
            _, plain = walk(g)
        lost = off_s0(g, plain)
        self.assertLessEqual(kept, max(0.02, rep["max_left_open_K"]) + 1e-9)
        self.assertLess(kept, 1e-3)
        self.assertGreater(lost, 0.1)

    def test_a_move_writes_a_second_node_at_the_same_mass_and_shifts_both_t(self):
        _, res = walk(grid())
        twins = [(a, b) for a, b in zip(res.path, res.path[1:]) if a[0] == b[0] and a[1][2] != b[1][2]]
        self.assertGreater(len(twins), 5)
        for a, b in twins:
            self.assertEqual(a[1][:2], b[1][:2])
            self.assertAlmostEqual(b[1][2] - a[1][2], b[1][3] - a[1][3], delta=1e-9)

    def test_no_step_no_move_worth_naming(self):
        g = grid(step=0.0)
        v, _ = walk(g)
        self.assertLess(v.hold.report()["max_move_K"], 0.2)

    def test_fixed_steps_say_the_rule_did_not_run(self):
        v = view(grid())
        rv_ = v.hold
        with mock.patch.object(sv.fixed_grid, "run_r", lambda *a, **k: st.Result(0.0, (0.0,) * 6, st.Stop("end"))):
            walk(grid(), opt=dataclasses.replace(context.Options(), fixed_dr=1000.0), v=v)
        self.assertIsNot(v.hold, rv_)
        self.assertEqual(v.hold.report(), {"off": "fixed steps"})

    def test_fixed_steps_ask_nothing_and_move_nothing(self):
        """The real run_r: it rebuilds the events, so the hook has to be taken off there (64, 12-23)."""
        asked = []
        real = eh.EdgeMove.t_new
        with mock.patch.object(eh.EdgeMove, "t_new", lambda *a: asked.append(a) or real(*a)):
            v, res = walk(grid(), opt=dataclasses.replace(context.Options(), fixed_dr=20000.0))
        self.assertGreater(v.side_events_landed, 5)
        self.assertEqual(asked, [])
        self.assertEqual([(p[1][2], q[1][2]) for p, q in zip(res.path, res.path[1:]) if p[0] == q[0] and p[1][2] != q[1][2]], [])
        self.assertEqual(v.hold.report(), {"off": "fixed steps"})

    def test_a_read_without_cells_has_no_hold(self):
        class Plain:
            T, x, folds = [0.0, 1.0], [0.0, 1.0], []

            def state(self, p, t):
                return {"rho": 1.0, "dtdp": 0.0, "grade": "field"}
        v = view(Plain())
        self.assertIsNone(v.hold)
        self.assertNotIn("entropy_hold", rv.with_counts(st.Stop("x", state={}), {"a": v}).state)

    def test_every_edge_event_asks_the_rule_and_the_lids_set_does_not(self):
        v = view(grid())
        evs = [e for e in v.events() if e.name.startswith("lgside:")]
        self.assertEqual({e.name.split(":")[1][0] for e in evs}, {"c", "r"})
        for e in evs:
            self.assertEqual((e.move.edge[0], e.move.edge[1]), (e.name[7], int(e.name[8:])))
        self.assertTrue(all(e.move is None for e in v.events(t_index=3)))
        self.assertTrue(all(e.move is None for e in v.events(conductive=True)))

    def test_counts_are_per_layer(self):
        v, _ = walk(grid())
        self.assertEqual(set(rv.with_counts(st.Stop("x", state={}), {"mantle": v}).state["entropy_hold"]), {"mantle"})


class Edge(unittest.TestCase):
    """The hold alone, on edges whose sides differ."""

    def setUp(self):
        self.g = grid()
        c = [(i, j) for i in range(8, 30) for j in range(2, 38) if self.g.fid[i, j] != self.g.fid[i + 1, j]]
        self.i, self.j = c[len(c) // 2]
        self.p = math.exp(0.5 * (self.g.x[self.j] + self.g.x[self.j + 1]))
        self.t = float(self.g.T[self.i])

    def hold(self, s0):
        h = eh.EntropyHold(self.g)
        h.s0, h._began = s0, -1.0
        return h

    def test_the_entered_cell_is_taken_from_the_direction(self):
        lower = self.g.cell_entropy(self.i - 1, self.j, self.p, self.t - 4.0)[0]
        got = self.hold(lower).t_new(1.0, (R, self.p, self.t, self.t), ("r", self.i), +1.0)      # T falls through the line
        self.assertAlmostEqual(got, self.t - 4.0, delta=1e-9)
        upper = self.g.cell_entropy(self.i, self.j, self.p, self.t + 4.0)[0]
        got = self.hold(upper).t_new(1.0, (R, self.p, self.t, self.t), ("r", self.i), -1.0)
        self.assertAlmostEqual(got, self.t + 4.0, delta=1e-9)

    def test_none_leaves_t_keeps_s0_and_counts_what_is_open(self):
        s = self.g.cell_entropy(self.i, self.j, self.p, self.t)[0]
        h = self.hold(s - 5.0)                                    # below everything the upper cell holds
        self.assertIsNone(h.t_new(1.0, (R, self.p, self.t, self.t), ("r", self.i), -1.0))
        self.assertEqual((h.s0, h.no_solution, h._open), (s - 5.0, 1, True))
        self.assertGreater(h._node[1], 1.0)
        t = h.t_new(2.0, (R, math.exp(self.g.x[self.j + 1]), self.t + 20.0, self.t + 20.0), ("c", self.j + 1), -1.0)
        if t is not None:
            h.moved(True)
            self.assertFalse(h._open)

    def test_a_blocked_move_stays_and_is_open(self):
        s = self.g.cell_entropy(self.i, self.j, self.p, self.t + 4.0)[0]
        h = self.hold(s)
        self.assertIsNotNone(h.t_new(1.0, (R, self.p, self.t, self.t), ("r", self.i), -1.0))
        h.moved(False)
        self.assertEqual((h.blocked, h.moves, h._open), (1, 0, True))


class Stretch(unittest.TestCase):
    """When a stretch ends and where the next one starts."""

    def setUp(self):
        self.g = grid()
        self.h = eh.EntropyHold(self.g)

    def node(self, p, t):
        d = dict(self.g.state(p, t))
        self.h.saw(p, t, d)
        return (R, p, t, t)

    def bad(self, p, t=1600.0, **d):
        self.h.saw(p, t, {"grade": "frozen", "s": 1.0, "c_p": 1.0, "dtdp": 1.0, **d})

    def start(self):
        y = self.node(P0, 1600.0)
        self.h.first(9.0, y)
        self.assertIsNotNone(self.h.s0)
        return y

    def test_an_inner_stage_ends_it_though_both_nodes_are_ordinary(self):
        y0 = self.start()
        self.bad(2.5e9)
        y1 = self.node(3e9, 1610.0)
        self.h.step(8.0, y0, y1)                               # ended, and begun again at once: a new s0 at this very node
        s1 = float(self.g.state(3e9, 1610.0)["s"])
        self.assertEqual((self.h.s0, self.h.stretches), (s1, 2))
        self.h.step(7.0, y1, self.node(4e9, 1620.0))
        self.assertEqual((self.h.s0, self.h.stretches), (s1, 2))

    def test_a_node_that_is_itself_no_isentrope_begins_nothing(self):
        y0 = self.start()
        self.bad(3e9, 1610.0)
        self.h.step(8.0, y0, (R, 3e9, 1610.0, 1610.0))
        self.assertIsNone(self.h.s0)
        self.h.saw(3e9 * (1 + 4e-16), 1610.0, dict(self.g.state(3e9, 1610.0)))      # a landed node's new side, an ulp past it
        self.h.step(7.0, y0, (R, 3e9, 1610.0, 1610.0))
        self.assertIsNotNone(self.h.s0)

    def test_a_rejected_trials_reads_beyond_the_step_do_not_end_it(self):
        y0 = self.start()
        s0 = self.h.s0
        self.bad(3.6e9)                                          # the trial that reached further and was rejected
        y1 = self.node(3e9, 1610.0)
        self.h.step(8.0, y0, y1)
        self.assertEqual(self.h.s0, s0)
        y2 = self.node(4e9, 1620.0)                              # nor is it kept for the step that does pass there
        self.h.step(7.0, y1, y2)
        self.assertEqual(self.h.s0, s0)

    def test_every_kind_of_read_that_is_no_isentrope(self):
        for d in ({"grade": "frozen"}, {"grade": "delegated"}, {"grade": "fallback"}, {"grade": "handover"}, {"grade": "liquid"},
                  {"grade": "field", "phi": 0.02}, {"grade": "field", "taper_w": 0.1}):
            self.h = eh.EntropyHold(self.g)
            y0 = self.start()
            self.bad(2.5e9, **d)
            self.h.step(8.0, y0, self.node(3e9, 1610.0))
            self.assertEqual((self.h.s0, self.h.stretches), (float(self.g.state(3e9, 1610.0)["s"]), 2), d)
        self.h = eh.EntropyHold(self.g)
        y0 = self.start()
        self.h.saw(2.5e9, 1600.0, dict(self.g.state(2.5e9, 1600.0)), pinned=True)
        self.h.step(8.0, y0, self.node(3e9, 1610.0))
        self.assertEqual(self.h.stretches, 2)

    def test_a_read_just_past_the_steps_end_belongs_to_the_next_step(self):
        """The landing trials of an edge read a hair past it. Melt that begins there must not end the stretch at the edge."""
        for far in (1e-9, 1e-7, 1e-5):
            self.h = eh.EntropyHold(self.g)
            y0 = self.start()
            s0 = self.h.s0
            self.bad(3e9 * (1.0 + far), phi=0.02, grade="field")
            self.h.step(8.0, y0, self.node(3e9, 1610.0))
            self.assertEqual((self.h.s0, self.h.stretches), (s0, 1), far)

    def test_a_refusal_served_nothing(self):
        y0 = self.start()
        self.h.saw(2.5e9, 1600.0, st.Stop("read_refusal"))
        self.h.step(8.0, y0, self.node(3e9, 1610.0))
        self.assertIsNotNone(self.h.s0)

    def test_carry_is_used_once_and_a_melted_first_node_starts_nothing(self):
        self.h.carry = 123.0
        self.h.first(9.0, self.node(P0, 1600.0))
        self.assertEqual((self.h.s0, self.h.carry), (123.0, None))
        self.bad(P0)
        self.h.first(9.0, (R, P0, 1600.0, 1600.0))
        self.assertIsNone(self.h.s0)


class Held(unittest.TestCase):
    def test_a_path_through_a_held_block_starts_anew_behind_it(self):
        g = grid(status=(slice(0, 41), slice(18, 21)))
        v, res = walk(g)
        self.assertEqual(res.stop.kind, "end")
        rep = v.hold.report()
        self.assertEqual(rep["stretches"], 2)
        self.assertLess(rep["max_left_K"], 0.02)


MELT = {"record": {"assemblage": {"melt_variant": "peridotitic"}}}


def upright(col, step=30.0):
    """Two fields split along the pressure columns col and col + 1: col is an edge, met at one pressure whatever T is."""
    x, T = np.linspace(math.log(1e9), math.log(2.0e11), 41), np.linspace(1000.0, 3000.0, 41)
    X, TT = np.meshgrid(x, T)
    key = np.broadcast_to((np.arange(41) > col).astype(int), TT.shape).copy()
    return L.GridRead(x, T, key, np.zeros_like(key), 1200.0 * np.log(TT) - 60.0 * (X - x[0]) + step * key,
                      3.0e-4 * np.exp(-0.05 * (X - x[0])) * (1.0 + 2.0e-5 * TT) * (1.0 - 0.01 * key), band_mode="bilin-sall",
                      field_check=9, frozen_fill="held", labels={0: "lo", 1: "hi"})


class Interrupted(unittest.TestCase):
    """A path that leaves or meets melt close to a cell edge, by the record's own solidus and the engine's own steps. T at the end is a
    continuous function of the start: nothing hangs on where a step happens to end. Red at 225b4605, by the edge's 0.15 K."""

    def setUp(self):
        self.g, self.edge = upright(13), math.exp(upright(13).x[13])

    def go(self, t0):
        v, res = walk(self.g, t0=t0, frac=0.9, v=rv.ReadView(self.g, 0.0, "toy", "stamp", **MELT))
        self.assertEqual(res.stop.kind, "end")
        return v, res

    def test_melt_that_ends_just_before_an_edge(self):
        t0, out = np.arange(1921.413, 1921.713, 0.02), []
        for t in t0:
            v, res = self.go(t)
            left = [y[1] for n, _x, y in res.events if n.startswith("onset")]
            self.assertEqual((len(left), v.hold.stretches), (1, 1))
            self.assertTrue(0.0 < self.edge - left[0] < 3.2e7)                  # the melt ends less than 32 MPa above the edge
            out.append(res.y[2])
        d = np.diff(out)
        self.assertLess(np.abs(d - np.median(d)).max(), 1e-3)                   # K; the edge is worth 0.15 K

    def test_melt_that_begins_just_behind_an_edge(self):
        for eps in (1e-10, 1e-9, 1e-8, 1e-6, 1e-4):
            with mock.patch.object(rv.ReadView, "melt_phi", lambda _v, p, t: (0.02 if self.edge * (1.0 + eps) < p < 1.2 * self.edge else 0.0, p)):
                for t in np.arange(1500.0, 1505.0, 1.0):
                    v, res = self.go(t)
                    here = [y[2] for _m, y, _k in res.path if abs(y[1] / self.edge - 1.0) < 1e-12]
                    self.assertEqual(len(here), 2, (eps, t))                    # the edge's own move: a second node at its pressure
                    self.assertGreater(abs(here[1] - here[0]), 0.1)

    def test_a_step_that_ends_on_the_edge_or_short_of_it_gives_one_s0(self):
        p, t = self.edge, 1810.0
        (i, j), h = self.g.cell_of(p, t), eh.EntropyHold(self.g)
        near, far = self.g.cell_entropy(i, j - 1, p, t), self.g.cell_entropy(i, j, p, t)
        self.assertGreater(abs(near[0] - far[0]) * t / far[1], 0.1)
        for g0, want in ((-1.0, near), (1.0, far)):                              # going down, and up
            h = eh.EntropyHold(self.g)
            h.first(9.0, (R, 0.9 * p, t, t))
            h.saw(0.95 * p, t, {"grade": "frozen"})
            h.saw(p, t, dict(self.g.state(p, t)))
            h.step(8.0, (R, 0.9 * p, t, t), (R, p, t, t))
            h.t_new(8.0, (R, p, t, t), ("c", 13), g0)
            self.assertEqual(h.s0, want[0])


class Column(unittest.TestCase):
    """The lid's reference column walks the same view, and so the same edge events, without the rule (note 16 §3)."""

    def test_the_passs_hold_comes_back_untouched_and_the_column_moves_nothing(self):
        v = view(grid())
        self.assertIn("hold", rv.ReadView.pass_state())
        v.props(P0, 1600.0)
        v.hold.first(9.0, (R, P0, 1600.0, 1600.0))
        hold, was = v.hold, {k: copy.copy(x) for k, x in vars(v.hold).items()}
        self.assertIsNotNone(hold.s0)
        col = rc.plain("mantle", v, P0, 1600.0, M, rhs.PassOptions())
        got = col.start(6.0e10)
        self.assertTrue(any(n.startswith("lgside:") for n in got.crossed))
        self.assertIs(v.hold, hold)
        self.assertEqual(vars(v.hold), was)
        with mock.patch.object(eh.EdgeMove, "t_new", lambda *a: None):
            self.assertEqual(rc.plain("mantle", v, P0, 1600.0, M, rhs.PassOptions()).start(6.0e10).t, got.t)


def column(read, p, t0=1600.0, col=None, v=None):
    """(the column, its Start at p) for a toy read, from P0."""
    col = col or rc.plain("mantle", v or view(read), P0, t0, M, rhs.PassOptions())
    return col, col.start(p)


def below(read, got, plant=0.0, opt=None, above=None, v=None):
    """(the layer's view, the state it starts at) under a column that ended at `got`, with `plant` K added to the column's T."""
    v = v or view(read)
    v.reset_pass()
    got = dataclasses.replace(got, t=got.t + plant)
    p = got.path[-1][1][1]
    return v, sv._start_entropy(above or v, v, got, M, (R, p, got.t, got.t, 0.0, 0.0), opt or context.Options())


class FromColumn(unittest.TestCase):
    """Note 20: the reference column keeps count of its s0 and moves nothing; the layer that starts at its T takes it."""

    def test_c1_the_column_is_the_same_with_the_watch_and_without(self):
        def plain(self, m0, y0, p):
            with rc.quiet(self.view):
                return self._walk(m0, y0, p), {}
        for g in (grid(), grid(step=3.0), grid(status=(slice(10, 20), slice(14, 18)))):
            a, b = rc.plain("m", view(g), P0, 1600.0, M, rhs.PassOptions()), rc.plain("m", view(g), P0, 1600.0, M, rhs.PassOptions())
            for p in (1.0e10, 6.0e10, 2.5e10):
                x = a.start(p)
                with mock.patch.object(rc.ReferenceColumn, "_watched", plain):
                    y = b.start(p)
                self.assertEqual((x.t, x.path, x.accepted, x.crossed, x.inside), (y.t, y.path, y.accepted, y.crossed, y.inside))
                self.assertIsNone(y.s0)
            self.assertEqual((a.checks, a.path, a.landed, a.full_runs, a.restarts), (b.checks, b.path, b.landed, b.full_runs, b.restarts))

    def test_c2_the_layer_holds_the_columns_entropy_from_its_first_node(self):
        g = grid()
        top = float(g.state(P0, 1600.0)["s"])
        for p in (8.0e9, 1.6e10, 2.4e10, 3.0e10):
            _c, got = column(g, p)
            self.assertEqual(got.s0, top)
            for plant in (0.0, 3.0):
                v, y = below(g, got, plant)
                d = g.state(p, y[2])
                self.assertLess(abs(d["s"] - top) * y[2] / d["c_p"], 1e-9)
                self.assertEqual(y[2], y[3])
                res = sv._segment(v, M, M, y, ("m", 0.8 * M), R, context.Options(), None)
                rep = v.hold.report()
                self.assertEqual(v.hold.s0, top)
                self.assertLess(rep["max_left_K"], 2e-2)
                self.assertEqual((rep["stretches"], rep["start"]["left_open_K"]), (1, 0.0))
                self.assertAlmostEqual(rep["start"]["moved_K"], y[2] - got.t - plant, places=9)
                d = g.state(res.y[1], res.y[2])
                self.assertLess(abs(d["s"] - top) * res.y[2] / d["c_p"], 2e-2)

    def test_c4_without_the_handover_the_error_stays(self):
        g = grid()
        _c, got = column(g, 2.4e10)
        v = view(g)
        v.reset_pass()
        res = sv._segment(v, M, M, (R, 2.4e10, got.t + 3.0, got.t + 3.0, 0.0, 0.0), ("m", 0.8 * M), R, context.Options(), None)
        d = g.state(res.y[1], res.y[2])
        self.assertGreater(abs(d["s"] - got.s0) * res.y[2] / d["c_p"], 0.5)

    def test_c5_whole_or_restarted(self):
        """C5a: a stretch begun at the surface, or at or before the node restarted from: the same number, bit for bit. C5b: begun anew
        behind that node, or on another walk (board 2-73: the rungs are landed on): within 1e-3 K (1e-5 K where the stretch goes on past the block). Each column makes one whole run, and each of its two starts restarts at a rung (board 2-73)."""
        seen = {"surface": 0, "past the block": 0, "before the block": 0}
        for g, starts in ((grid(), (3.0e9, 8.0e9, 3.0e10)), (grid(status=(slice(10, 20), slice(14, 18))), (3.0e9, 5.0e9, 3.0e10))):
            top = float(g.state(P0, 1600.0)["s"])
            for p1 in starts:
                for p in (1.09e10, 3.3e10, 8.0e10):
                    col, _got = column(g, p1)
                    at = max(c for c in col.checks[:col._known(p)] if c[0] <= p)
                    col, a = column(g, p, col=col)
                    self.assertEqual((col.full_runs, col.restarts), (1, 2))
                    with mock.patch.object(rc.ReferenceColumn, "_known", lambda self, _p: 1):
                        b = column(g, p)[1]                              # one run from the surface, no rungs
                    if b.s0 == top:
                        kind = "surface"
                    else:
                        kind = "past the block" if col.s0_at.get(at[1], top) not in (None, top) else "before the block"
                    seen[kind] += 1
                    if kind != "surface":
                        self.assertLess(abs(a.s0 - b.s0) * a.t / g.state(p, a.t)["c_p"], 1e-5 if kind == "past the block" else 1e-3)
                    else:
                        self.assertEqual(a.s0, b.s0, (kind, p1, p))
                    if kind == "past the block":                         # the stretch goes on: the checkpoint's own number
                        self.assertEqual(a.s0, col.s0_at[at[1]], (kind, p1, p))
        self.assertTrue(all(seen.values()), seen)

    def test_c5_a_stored_node_inside_a_held_block_restarts_without_a_stretch(self):
        g = grid(status=(slice(10, 20), slice(14, 18)))
        col, _got = column(g, 8.0e10)
        none = [c for c in col.checks[1:] if col.s0_at[c[1]] is None]
        self.assertTrue(none)
        _res, s0s = col._watched(*none[0][1:3], 8.0e10)
        self.assertIsNone(s0s[none[0][1]])

    def test_c5_a_stretch_begun_on_an_edge_takes_the_entered_cells_s0(self):
        g = grid()
        j = 20
        p = math.exp(g.x[j])
        t = next(t for t in np.arange(1410.0, 2900.0, 50.0)            # the two cells beside the line differ here
                 if None not in (g.cell_entropy(*g.cell_of(p, t)[:1], j - 1, p, t), g.cell_entropy(*g.cell_of(p, t)[:1], j, p, t))
                 and abs(g.cell_entropy(g.cell_of(p, t)[0], j - 1, p, t)[0] - g.cell_entropy(g.cell_of(p, t)[0], j, p, t)[0]) > 1e-3)
        i = g.cell_of(p, t)[0]
        w, y = eh.Watch(g), (R, p, t, t)
        w.saw(p, t, {**g.state(p, t), "s": g.cell_entropy(i, j - 1, p, t)[0], "grade": "field"})      # as read on the side it came from
        w.node(5.0, y)
        self.assertEqual(w.at[5.0], g.cell_entropy(i, j - 1, p, t)[0])
        self.assertIsNone(w.t_new(5.0, y, ("c", j), -1.0))
        self.assertEqual((w.s0, w.at[5.0]), (g.cell_entropy(i, j, p, t)[0],) * 2)
        self.assertIsNone(w.t_new(4.0, y, ("c", j + 1), -1.0))                                            # a later edge changes nothing
        self.assertEqual((w.s0, list(w.at)), (g.cell_entropy(i, j, p, t)[0], [5.0]))

    def test_c6_none_where_none_is_due(self):
        held = grid(status=(slice(10, 20), slice(14, 18)))
        col, _got = column(held, 8.0e10)
        p = next(c[0] for c in col.checks[1:] if col.s0_at[c[1]] is None)
        self.assertIsNone(column(held, p * 1.0001)[1].s0)                # a held cell at the start
        g = grid()
        _c, got = column(g, 2.4e10)
        real = L.GridRead.state
        with mock.patch.object(L.GridRead, "state", lambda self, p, t, **k: {**real(self, p, t, **k), "phi": 0.01}):
            self.assertIsNone(column(g, 2.4e10)[1].s0)                   # melt along the column, the start included
        self.assertIsNotNone(got.s0)
        tok = {"curve": "x", "entry": (0.0, 2.3e10, 1.0), "exit": (2.39e10, 1.0)}
        ev = st.Event("x", lambda m, y: y[2] - got.t + 0.001, coexist=mock.Mock(t_b=lambda p: got.t - 0.001))
        col = rc.ReferenceColumn("m", view(g), P0, 1600.0, M, None, (ev,), None, None)
        run = ((0.0, (R, 2.0e10, got.t - 5.0, got.t - 5.0)), (0.0, (R, 2.4e10, got.t, got.t)))
        for segs in ((tok, tok, run), (None, tok, run)):                   # inside a segment; set off its curve
            out = col._judge(2.4e10, got.t, segs, (), 1, s0=got.s0)
            self.assertNotEqual(out.t, got.t)
            self.assertIsNone(out.s0)

        def other(**k):
            return rv.ReadView(grid(), 0.0, k.pop("rid", "toy"), k.pop("stamp", "stamp"))
        for name, kw in (("another record", {"above": other(rid="else")}), ("another read", {"above": other(stamp="another")}),
                         ("fixed steps", {"opt": context.Options(fixed_dr=20000.0)})):
            v, y = below(g, got, 3.0, **kw)
            self.assertEqual((y[2], v.hold.carry, v.hold.start), (got.t + 3.0, None, None), name)
        v, y = below(g, got, 3.0, above=other())                           # the same read, loaded a second time: handed over
        self.assertIsNotNone(v.hold.start)
        v = view(g)
        v.reset_pass()
        y = (R, 2.4e10, got.t + 1e-9, got.t + 1e-9, 0.0, 0.0)
        self.assertIs(sv._start_entropy(v, v, got, M, y, context.Options()), y)      # a T that is not the column's
        self.assertIsNone(v.hold.carry)

    def test_a_start_without_a_solution_keeps_its_t_and_says_what_is_open(self):
        g = grid()
        _c, got = column(g, 2.4e10)
        for name, hit in (("none", mock.patch.object(L.GridRead, "t_of_entropy", lambda *a: None)),
                          ("blocked", mock.patch.object(eh, "crosses", lambda *a: True))):
            with self.subTest(name):
                with hit:
                    v, y = below(g, got, 3.0)
                self.assertEqual((y[2], v.hold.carry), (got.t + 3.0, got.s0))
                sv._segment(v, M, M, y, ("m", 0.8 * M), R, context.Options(), None)
                rep = v.hold.report()
                self.assertEqual(rep["start"]["moved_K"], 0.0)
                d = g.state(2.4e10, got.t)                     # what is open: the plant and the column's own error
                self.assertAlmostEqual(rep["start"]["left_open_K"], abs(3.0 + (d["s"] - got.s0) * got.t / d["c_p"]), delta=0.05)
                self.assertGreaterEqual(rep["max_left_open_K"], rep["start"]["left_open_K"] * 0.99)
                self.assertLess(rep["max_left_K"], 2e-2)
                self.assertEqual(v.hold.s0, got.s0)

    def test_another_live_curve_between_the_two_t(self):
        y, to = (0.0, 1.0, 100.0, 100.0), (0.0, 1.0, 110.0, 110.0)
        for t, want in ((105.0, True), (110.0, True), (100.0, False), (120.0, False)):
            self.assertIs(eh.crosses((st.Event("x", lambda m, y_: y_[2] - t),), 0.0, y, to), want, t)
        self.assertFalse(eh.crosses((st.Event("x", lambda m, y_: None),), 0.0, y, to))

    def test_c7_the_carry_waits_for_the_first_node_with_a_read_of_its_own(self):
        g = grid()
        for drop in (False, True):
            h = eh.EntropyHold(g)
            h.carry = 8800.0
            h.saw(2.0e9, 1600.0, g.state(2.0e9, 1600.0))
            h.first(9.0, (R, 2.1e9, 1601.0))                           # the node itself was not read
            self.assertEqual((h.s0, h.carry), (None, 8800.0))
            h.saw(2.2e9, 1602.0, {"grade": "frozen"} if drop else g.state(2.2e9, 1602.0))
            h.saw(2.3e9, 1603.0, g.state(2.3e9, 1603.0))
            h.step(8.0, (R, 2.1e9, 1601.0), (R, 2.3e9, 1603.0))
            self.assertEqual((h.s0, h.carry), (float(g.state(2.3e9, 1603.0)["s"]) if drop else 8800.0, None))      # dropped: the node's own

    def test_c9_no_jump_where_the_start_passes_a_column_line(self):
        g = grid()
        top, cols, real = float(g.state(P0, 1600.0)["s"]), [], eh.EntropyHold.t_new

        def spy(self, m, y, edge, g0):
            t = real(self, m, y, edge, g0)
            if edge[0] == "c" and t is not None:
                cols.append((y[1], y[2]))
            return t
        with mock.patch.object(eh.EntropyHold, "t_new", spy):
            walk(g)

        def jump(p, t, handed):
            def thick(f):
                got = rc.Start(t + 3.0, None, ((0.0, (R, p * (1 + f), t + 3.0, t + 3.0), None),), 1, s0=top)
                v, y = below(g, got)
                if not handed:                                         # ed. 1's form: s0 on, the first T not set
                    y = (*y[:2], got.t, got.t, *y[4:])
                    v.hold.carry = top
                return R - sv._segment(v, M, M, y, ("m", 0.2 * M), R, context.Options(), None, (
                    st.Event("pe", lambda m, y_: y_[1] - 1.9 * p, scale=p),)).y[0]
            a, b, c, d = map(thick, (-3e-6, -1e-6, 1e-6, 3e-6))
            return abs(c - b - (b - a + d - c) / 2)
        self.assertGreaterEqual(len(cols), 4)
        for p, t in cols[:2]:
            self.assertLess(jump(p, t, True), 1e-3)
            self.assertGreater(jump(p, t, False), 1.0)


class Pass(unittest.TestCase):
    """Note 20 through solve.inward itself: a mantle under a lid, under a lid that ends early, and on an ocean's floor."""

    @staticmethod
    def read():
        """A toy whose isentrope is gentle at the surface pressure, so the start in the first cells costs no kelvin."""
        x, T = np.linspace(math.log(1e5), math.log(2.0e11), 59), np.linspace(1000.0, 3000.0, 41)
        X, TT = np.meshgrid(x, T)
        key = ((TT - 1000.0) / 50.0 > -12.0 + 0.9 * np.arange(59)[None, :]).astype(int)
        s = 1200.0 * np.log(TT) - 60.0 * np.log1p(np.exp(X) / 1e9) + 3.0 * key
        V = 3.0e-4 * (1.0 + np.exp(X) / 2e11) ** -0.3 * (1.0 + 2.0e-5 * TT) * (1.0 + 0.01 * key)
        return L.GridRead(x, T, key, np.zeros_like(key), s, V, band_mode="bilin-sall", field_check=9, frozen_fill="held",
                          labels={0: "lo", 1: "hi"})

    def go(self, wet, r, state=lambda p, t: "solid", opt=None):
        from solver import validate as vd
        g, opt = self.read(), opt or context.Options(sensitivity_dt=0.0)
        doc = {"name": "toy", "kind": "planet", "closure": {"kind": "R"},
               "inputs": {"mass_earth": 0.5, "potential_temperature": 293.0 if wet else 1600.0,
                          "surface_temperature_k": 293.0 if wet else 1100.0},
               "layers": [{"id": "core", "role": "core", "material": "fe_prem", "extent": {"mass_fraction": 0.3}},
                          {"id": "mantle", "role": "mantle", "material": "silicate"}]}
        if wet:
            doc["layers"][1]["params"] = {"potential_temperature": 1600.0}
            doc["layers"].append({"id": "ocean", "role": "ocean", "material": "h2o", "extent": {"mass_fraction": 0.3}})
        b = vd.validate(doc, "x", vd.production_materials(vd.PRODUCTION))
        if wet:                                                       # the toy read has no cold rock, so no lid under the water
            b = dataclasses.replace(b, layers=tuple(l for l in b.layers if l.role != "lid"))
        vs = sv._views(b, r, sv.registry_for(b, opt), opt.silicate_records)
        for k in {"mantle", "lithosphere"} & set(vs):
            vs[k] = view(self.read())                                  # each layer its own load of the read, as the engine builds them
            vs[k].served_state = state
        out = sv.inward(b, vs, r, opt, want_graze=False)
        self.assertIsInstance(out, sv.PassOut, out)
        return g, out

    def held(self, g, out, start):
        row = out.read_counts["entropy_hold"]["mantle"]
        bound = next(b for b in out.boundaries if b[0].startswith("mantle/"))
        node = out.profiles["mantle"][0][1]
        self.assertGreater(abs(row["start"]["moved_K"]), 0.01)
        self.assertEqual(row["start"]["left_open_K"], 0.0)
        self.assertEqual((node[2], node[3], node[2]), (bound[6], bound[6], start.t + row["start"]["moved_K"]))
        for y in (node, out.profiles["mantle"][-1][1]):
            d = g.state(y[1], y[2])
            self.assertLess(abs(d["s"] - start.s0) * y[2] / d["c_p"], 1e-5)
        return bound

    def test_under_a_lid(self):
        g, out = self.go(False, 6.0e6)
        base = out.lids["lithosphere"]["base"]
        self.assertEqual(self.held(g, out, base)[5], base.t)               # the lid's own base keeps the column's T

    def test_reads_compared_as_objects_hand_nothing_over(self):
        """The form of d7ad657f (64, 12-23): two loads of one read are two objects, and the mantle under a lid started anew, silently."""
        with mock.patch.object(sv, "_same_read", lambda a, b: a.material_id == b.material_id and a.read == b.read):
            _g, out = self.go(False, 6.0e6)
        self.assertNotIn("start", out.read_counts["entropy_hold"]["mantle"])

    def test_the_carry_between_two_layers_of_one_read(self):
        a, b, c = view(self.read()), view(self.read()), rv.ReadView(self.read(), 0.0, "toy", "another")
        for v in (a, b, c):
            v.reset_pass()
        a.hold.s0 = 8800.0
        sv._carry_entropy(a, b)
        sv._carry_entropy(a, c)
        self.assertEqual((b.hold.carry, c.hold.carry), (8800.0, None))
        n = rv.ReadView(self.read(), 0.0, "toy")                            # no stamp: the same only as itself
        self.assertEqual((sv._same_read(n, n), sv._same_read(n, rv.ReadView(n.read, 0.0, "toy"))), (True, False))

    def test_under_a_lid_that_ends_early(self):
        g, out = self.go(False, 6.0e6, lambda p, t: "solid" if p < 2.5e9 else "liquid")
        lid_ = out.lids["lithosphere"]
        self.assertIsNotNone(lid_["ended"])
        self.assertNotEqual(lid_["p_base"], lid_["base"].path[-1][1][1])
        self.held(g, out, dataclasses.replace(lid_["base"], t=lid_["ended"]["t_ad"]))

    def test_on_an_oceans_floor(self):
        g, out = self.go(True, 6.8e6)
        self.held(g, out, out.starts[0][3])

    def test_fixed_steps_move_nothing(self):
        _g, out = self.go(False, 6.0e6, opt=context.Options(sensitivity_dt=0.0, fixed_dr=20000.0))
        self.assertEqual(out.read_counts["entropy_hold"], {"mantle": {"off": "fixed steps"}})
        self.assertEqual(out.profiles["mantle"][0][1][2], out.lids["lithosphere"]["base"].t)


class Block(unittest.TestCase):
    """stepper.run: a move that would carry T across another live curve is refused, and that curve is landed on afterwards."""

    def go(self, curve_t):
        asked = []

        class Mv:
            def t_new(self, x, y, g0):
                return y[2] + 10.0

            def moved(self, ok):
                asked.append(ok)
        f = lambda x, y: (1.0, 1.0, 1.0, 1.0)
        evs = [st.Event("lgside:c1", lambda x, y: y[1] - 2.0, terminal=False, seam=True, component=1, move=Mv()),
               st.Event("melt:x", lambda x, y: y[2] - curve_t, terminal=False)]
        o = st.Options(rtol=1e-9, floors=(1.0,) * 4, h0=0.3, h_min=1e-12, h_max=1.0, max_steps=1000)
        return asked, st.run(f, 0.0, (0.0, 0.0, 100.0, 50.0), 20.0, o, evs)

    def test_refused_and_landed_later(self):
        asked, res = self.go(105.0)
        self.assertEqual(asked, [False])
        self.assertEqual([e[0] for e in res.events], ["lgside:c1", "melt:x"])
        self.assertAlmostEqual(res.y[2], 120.0, delta=1e-6)

    def test_taken_when_nothing_lies_between(self):
        asked, res = self.go(125.0)
        self.assertEqual(asked, [True])
        self.assertAlmostEqual(res.y[2], 130.0, delta=1e-6)
        self.assertAlmostEqual(res.y[3], 80.0, delta=1e-6)


if __name__ == "__main__":
    unittest.main()
