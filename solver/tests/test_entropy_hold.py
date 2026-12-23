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
        self.h.step(8.0, y0, y1)
        self.assertIsNone(self.h.s0)
        y2 = self.node(4e9, 1620.0)
        self.h.step(7.0, y1, y2)                               # the first step without one: a new s0 at its end
        self.assertEqual(self.h.s0, float(self.g.state(4e9, 1620.0)["s"]))
        self.assertEqual(self.h.stretches, 2)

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
            self.assertIsNone(self.h.s0, d)
        self.h = eh.EntropyHold(self.g)
        y0 = self.start()
        self.h.saw(2.5e9, 1600.0, dict(self.g.state(2.5e9, 1600.0)), pinned=True)
        self.h.step(8.0, y0, self.node(3e9, 1610.0))
        self.assertIsNone(self.h.s0)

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
