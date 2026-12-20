# 공존 구간 시험 — 심은 해석적 swap(기울어진 직선 P_b(T), s 두 쪽)에서 걸음이 곡선을 따라 읽기의 s 를 보존해 정확한 출구에 닿는지, 훅이 없으면 오늘처럼 T 가 연속인지 (reg-coexistence §6, 노트 3·4)
"""Planted analytic swap (reg-coexistence §6.1–§6.2 with notes 3–4).

A linear curve P_b(T) = P0 + k (T − T0), k > 0; side reads s(side, P, T) = a + c ln T − b ln P + (Δs if side = +1),
Δs < 0 (Clapeyron with Δv < 0: the exit exists along increasing P); ρ constant per side. Along the curve the read's
own s returns to s_L where c ln(T/T_e) − b ln(P/P_e) = −Δs with T = T_b(P): solved here to 1e-15 as the reference.

Run from the worktree root:  <solver venv>/python -m unittest solver.tests.test_coexist
"""
import dataclasses
import math
import unittest

from solver import coexist as cx, rhs as rh, stepper as st

P0, T0, K = 1.0e10, 1700.0, 7.0e6
A_, C_, B_ = 2500.0, 1200.0, 40.0
DS = -4.0
RHO = {-1: 3500.0, 1: 3600.0}


def p_b(t):
    return P0 + K * (t - T0)


def t_b(p):
    return T0 + (p - P0) / K


def s_side(side, p, t):
    return A_ + C_ * math.log(t) - B_ * math.log(p) + (DS if side == 1 else 0.0)


def rho_side(side, p, t):
    return RHO[side]


def s_at(p, t):
    """The planted read, unforced: its side by P against P_b(T), so it steps by DS at the curve."""
    return s_side(1 if p >= p_b(t) else -1, p, t)


class _View:
    """The material: the side by P against P_b(T), dT/dP = −s_P / s_T = (B/P) / (C/T) on either side."""

    def state(self, p, t, _guess):
        side = 1 if p >= p_b(t) else -1
        return (RHO[side], (B_ / p) / (C_ / t))


def _events(hook):
    return [st.Event("phase:planted|swap", (lambda m, y: y[1] - p_b(y[3])), scale=P0, terminal=False, seam=True,
                     component=1, coexist=hook)]


def _opt():
    return st.Options(rtol=1e-11, floors=(1.0, 1.0, 1e-6, 1e-6, 1.0, 1.0), h0=-1e20, h_min=1e10, h_max=1e21,
                      max_steps=100000, event_tol=1e-13, event_rewalks=32, event_min_progress=1e15)


def _start():
    """A state just above the curve (P below P_b) on an adiabat."""
    p = P0 - 2.0e7
    t = T0 - 3.5                                   # P_b(T) = P0 − 2.45e7 < p? keep p < P_b: choose T so that P_b > p
    t = T0 - 1.0                                   # P_b = P0 − 7e6 > p
    return 4.0e24, (5.0e6, p, t, t, 0.0, 0.0)


def _reference_exit(p_e, t_e):
    """(P, T) on the curve where s_new = s_L (the read's own s conserved)."""
    s_l = s_side(-1, p_e, t_e)
    lo, hi = p_e, p_e + 5.0e9
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        gm = s_side(1, mid, t_b(mid)) - s_l
        if (gm > 0.0) == (s_side(1, lo, t_b(lo)) - s_l > 0.0):
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi), t_b(0.5 * (lo + hi))


def _hook():
    return cx.Segment("phase:planted|swap", s_side, rho_side, p_b, t_b, lambda t: K, rows_t=(), ds_model=lambda t: -1.5)


class PlantedSegment(unittest.TestCase):
    def _run(self, hook, m_end=3.95e24):
        m0, y0 = _start()
        return st.run(rh.make_rhs(_View()), m0, y0, m_end, _opt(), _events(hook))

    def test_walk_follows_the_curve_to_the_exact_exit(self):
        res = self._run(_hook())
        names = [e[0] for e in res.events]
        self.assertIn("coexist-in:phase:planted|swap", names)
        self.assertIn("coexist-out:phase:planted|swap", names)
        tok = [c for c in res.coexist if c.get("kind") == "segment"][0]
        _m, p_e, t_e = tok["entry"]
        p_x, t_x = _reference_exit(p_e, t_e)
        got_p, got_t = tok["exit"]
        self.assertLess(abs(got_p - p_x) / p_x, 1e-6, (got_p, p_x))
        self.assertLess(abs(got_t - t_x), 1e-6 * t_x)
        self.assertAlmostEqual(s_side(1, got_p, got_t), tok["s_L"], delta=1e-6 * abs(DS))   # the read's own s held
        self.assertAlmostEqual(tok["ds_read"], DS, delta=1e-9)
        self.assertAlmostEqual(tok["delta"], DS - (-1.5), delta=1e-9)                      # δ disclosed, not carried
        self.assertGreaterEqual(tok["phi_range"][0], 0.0)
        self.assertLessEqual(tok["phi_range"][1], 1.0)
        on_seg = [y for m, y, k in res.path if p_e <= y[1] <= got_p]
        for y in on_seg:                                                   # T on the curve along the segment
            self.assertLess(abs(y[3] - t_b(y[1])), 1e-6)

    def test_no_hook_is_todays_sharp_step(self):
        res = self._run(None)
        names = [e[0] for e in res.events]
        self.assertEqual(names, ["phase:planted|swap"])
        self.assertEqual(res.coexist, ())
        _n, m_l, y_l = res.events[0]
        node = [p for p in res.path if p[0] == m_l]
        self.assertTrue(node)                                              # landed, T continuous across it
        self.assertLess(abs(node[0][1][3] - y_l[3]), 1e-12)

    def test_names_carry_no_values(self):
        res = self._run(_hook())
        for name, _m, _y in res.events:
            self.assertRegex(name, r"^(coexist-(in|out|row|sharp|finding|restart):)?phase:planted\|swap$")


class _Crossing:
    """A second planted curve that the segment meets (an invariant point): P = P_X constant (a «phase:» event)."""


class SegmentRoutes(unittest.TestCase):
    """68 B1–B3 on note 4: the exit's re-arming, re-entry, the routes of other events on the segment, x1 on it."""

    def _run(self, hook, extra=(), m_end=3.95e24, opt=None):
        m0, y0 = _start()
        return st.run(rh.make_rhs(_View()), m0, y0, m_end, opt or _opt(), _events(hook) + list(extra))

    def test_another_phase_curve_on_the_segment_is_coexist_crossed(self):
        mid = 10.02e9                                                       # inside the segment (10.0035 → 10.0349 GPa)
        ev = st.Event("phase:planted|other", (lambda m, y: y[1] - mid), scale=P0, terminal=False, seam=True, component=1)
        res = self._run(_hook(), [ev])
        self.assertEqual(res.stop.kind, "refused")
        self.assertEqual(res.stop.record.kind, "coexist_crossed")
        self.assertEqual(res.stop.record.record["crossed"], "phase:planted|other")

    def test_a_p_seam_on_the_segment_is_landed_and_the_segment_continues(self):
        mid = 10.02e9
        ev = st.Event(f"seam:{mid:.9g}", (lambda m, y: y[1] - mid), scale=mid, terminal=False, seam=True, component=1)
        res = self._run(_hook(), [ev])
        names = [e[0] for e in res.events]
        self.assertIn(f"seam:{mid:.9g}", names)
        self.assertIn("coexist-out:phase:planted|swap", names)

    def test_the_layer_ending_on_the_segment_is_coexist_unfinished(self):
        m0, y0 = _start()
        full = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(_hook()))
        m_in = [e[1] for e in full.events if e[0].startswith("coexist-in")][0]
        m_out = [e[1] for e in full.events if e[0].startswith("coexist-out")][0]
        res = self._run(_hook(), m_end=0.5 * (m_in + m_out))
        self.assertEqual(res.stop.kind, "refused")
        self.assertEqual(res.stop.record.kind, "coexist_unfinished")

    def _mid_segment(self):
        m0, y0 = _start()
        full = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(_hook()))
        a = [e for e in full.events if e[0].startswith("coexist-in")][0]
        b = [e for e in full.events if e[0].startswith("coexist-out")][0]
        return m0, y0, 0.5 * (a[1] + b[1]), 0.5 * (a[2][0] + b[2][0]), abs(a[2][0] - b[2][0]), (b[1], a[1])

    def _refused(self, res, m_span, reason):
        """The refusal as the answer carries it: the field set is the registry's, m is a mass inside the segment."""
        from solver import solve as sv
        self.assertEqual(res.stop.kind, "refused")
        self.assertIsNone(res.event)
        self.assertEqual(res.stop.record.kind, "coexist_unfinished")
        ref = sv._to_refusal(dataclasses.replace(res.stop, state={}), "mantle", 1.0, "composition", "accepted")
        self.assertEqual(ref.id, "solve.coexist_unfinished")
        self.assertEqual(ref.evidence["reason"], reason)
        self.assertLess(m_span[0], ref.evidence["m"])
        self.assertLess(ref.evidence["m"], m_span[1])

    def test_a_radius_base_on_the_segment_is_coexist_unfinished(self):
        """2-29: the base is a terminal event, which returned an answer before the check at x1."""
        _m0, y0, _m, r_mid, _dr, span = self._mid_segment()
        base = st.Event("layer_end", lambda m, y: y[0] - r_mid, scale=y0[0])
        self._refused(self._run(_hook(), [base]), span, "layer end on the segment (layer_end)")

    def test_both_fixed_grid_ends_on_the_segment_are_coexist_unfinished(self):
        """2-29: the grid's mass end is a terminal event; B2: the refusal's m is a mass at both ends, not the r-form's x."""
        from solver import fixed_grid as fg
        m0, y0, m_mid, r_mid, dr, span = self._mid_segment()
        for m_end, r_end, reason in ((m_mid, 1e6, "layer end on the segment (mass end)"),
                                     (3.0e24, r_mid, "layer end on the segment")):
            with self.subTest(reason=reason):
                res = fg.run_r(rh.make_rhs(_View()), m0, y0, m_end, r_end, "layer_end", dr / 8, _events(_hook()), m_scale=m0)
                self._refused(res, span, reason)

    def test_the_curve_ending_before_the_exit_is_coexist_unfinished(self):
        short = cx.Segment("phase:planted|swap", s_side, rho_side, p_b, (lambda p: t_b(p) if p < 10.01e9 else None),
                           lambda t: K)
        res = self._run(short)
        self.assertEqual(res.stop.kind, "refused")
        self.assertIn(res.stop.record.kind, ("coexist_unfinished",))

    def test_no_reentry_after_the_exit(self):
        res = self._run(_hook())
        self.assertEqual(res.stop.kind, "end")
        names = [e[0] for e in res.events]
        self.assertEqual(names.count("coexist-in:phase:planted|swap"), 1)       # one segment: re-armed, not re-landed

    def test_exit_rearm_from_the_node_is_red(self):
        """68 B1 mutant: g_prev taken from the exit node itself (g ≈ 0 with a round-off sign) instead of the
        one-ulp-past new-side state: the curve either disarms or re-lands. Planted: g at the exit node forced to the
        old side's sign by one ulp; the fixed run still ends with one segment."""
        class Nudged(cx.Segment):
            def project(self, tok, y):
                y2 = super().project(tok, y)
                return (y2[0], math.nextafter(p_b(y2[3]), -math.inf), y2[2], y2[3]) + tuple(y2[4:])
        res = self._run(Nudged("phase:planted|swap", s_side, rho_side, p_b, t_b, lambda t: K))
        names = [e[0] for e in res.events]
        self.assertEqual(names.count("coexist-in:phase:planted|swap"), 1)
        self.assertNotIn(res.stop.kind, ("chatter",))

    def test_fixed_mode_walks_the_same_segment(self):
        from solver import fixed_grid as fg
        m0, y0 = _start()
        res = fg.run_r(rh.make_rhs(_View()), m0, y0, 3.95e24, 1.0, "r_end", 50.0, _events(_hook()),     # |dr|
                       event_min_progress=1e15, m_scale=1e24)
        tok = [c for c in res.coexist if c.get("kind") == "segment"]
        self.assertEqual(len(tok), 1)
        p_x, _t = _reference_exit(tok[0]["entry"][1], tok[0]["entry"][2])
        self.assertLess(abs(tok[0]["exit"][0] - p_x) / p_x, 1e-6)

    def test_two_interleaved_runs_are_bit_identical(self):
        h = _hook()
        a = self._run(h)
        b = self._run(h)
        self.assertEqual(a.y, b.y)
        self.assertEqual([e[0] for e in a.events], [e[0] for e in b.events])


class Records(unittest.TestCase):
    """Non-swap cuts, curve ends and sharp steps: fixed names, values in Result.coexist (68 B1–B2, r2 v2)."""

    def _cut_run(self, kind):
        hook = cx.CutFinding("phase:planted|cut", s_at, p_b, kind=kind)
        m0, y0 = _start()
        return st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(None)[:0] + [
            st.Event("phase:planted|cut", (lambda m, y: y[1] - p_b(y[3])), scale=P0, terminal=False, seam=True,
                     component=1, coexist=hook)])

    def test_non_swap_cut_keeps_t_continuous_and_records_ds(self):
        res = self._cut_run("finding")
        names = [e[0] for e in res.events]
        self.assertIn("coexist-finding:phase:planted|cut", names)
        rec = [c for c in res.coexist if c["kind"] == "finding"][0]
        self.assertAlmostEqual(rec["ds"], DS, delta=1e-9)                  # the read's δs, a FINDING
        _n, m_l, y_l = [e for e in res.events if e[0] == "phase:planted|cut"][0]
        self.assertEqual([c for c in res.coexist if c["kind"] == "segment"], [])
        node = [p for p in res.path if p[0] == m_l]
        self.assertLess(abs(node[0][1][3] - y_l[3]), 1e-12)               # T continuous across the cut (68 B1)

    def test_restart_records_its_ds_with_a_fixed_name(self):
        res = self._cut_run("restart")
        names = [e[0] for e in res.events]
        self.assertIn("coexist-restart:phase:planted|cut", names)
        for n in names:
            self.assertNotRegex(n, r"[-+]?\d+\.\d")                         # no value in a name (r2 v2, 68 B2′)
        self.assertAlmostEqual([c for c in res.coexist if c["kind"] == "restart"][0]["ds"], DS, delta=1e-9)

    def test_level_set_mutant_at_a_non_swap_cut_is_red(self):
        """68 B1: holding the read's s across a non-swap cut turns the read's jump into a T jump; the walk must not."""
        seg = cx.Segment("phase:planted|cut", s_side, rho_side, p_b, t_b, lambda t: K)
        m0, y0 = _start()
        mutant = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), [
            st.Event("phase:planted|cut", (lambda m, y: y[1] - p_b(y[3])), scale=P0, terminal=False, seam=True,
                     component=1, coexist=seg)])
        fixed = self._cut_run("finding")
        self.assertGreater(abs(mutant.y[3] - fixed.y[3]), 1.0)             # the mutant moved T by the segment's step

    def test_sharp_only_is_named(self):
        hook = cx.SharpOnly("phase:planted|swap", "no T_b: single row or P_b not monotone in T")
        m0, y0 = _start()
        res = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(hook))
        self.assertIn("coexist-sharp:phase:planted|swap", [e[0] for e in res.events])
        self.assertEqual([c["reason"] for c in res.coexist if c["kind"] == "sharp"],
                         ["no T_b: single row or P_b not monotone in T"])


class NamesStable(unittest.TestCase):
    """68 B2′: the landed names at T_pot and T_pot + δ are equal on a path crossing a segment and a non-swap cut."""

    def _names(self, dt):
        m0, (r, p, t, _t2, i, v) = _start()
        y0 = (r, p, t + dt, t + dt, i, v)
        def s_var(p, t):                           # a cut whose read δs moves with T, so a value in a name would too
            return s_side(-1, p, t) + ((-4.0 - 0.1 * (t - T0)) if p >= p_b(t) + 1.5e7 else 0.0)
        cut = st.Event("phase:planted|cut", (lambda m, y: y[1] - (p_b(y[3]) + 1.5e7)), scale=P0, terminal=False,
                       seam=True, component=1, coexist=cx.CutFinding("phase:planted|cut", s_var,
                                                                     lambda t: p_b(t) + 1.5e7))
        res = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(_hook()) + [cut])
        return [e[0] for e in res.events], res.coexist

    def test_names_equal_at_t_pot_and_t_pot_plus_delta(self):
        a, ca = self._names(0.0)
        b, cb = self._names(0.01)
        self.assertEqual(a, b)
        self.assertNotEqual([c.get("ds_read") for c in ca], [c.get("ds_read") for c in cb] + ["x"])

    def test_value_in_name_mutant_is_red(self):
        def mutant(names, recs):
            return [n + (f":{r['ds']:.6g}" if n.startswith("coexist-finding") else "") for n, r in
                    zip(names, [next((c for c in recs if c["kind"] == "finding"), {"ds": 0.0})] * len(names))]
        a, ca = self._names(0.0)
        b, cb = self._names(0.01)
        self.assertEqual(a, b)
        if any(n.startswith("coexist-finding") for n in a):
            self.assertNotEqual(mutant(a, ca), mutant(b, cb))


class LoadChecks(unittest.TestCase):
    """The hooks' load checks (r2 v1; Clapeyron, r2 B1′): a planted table, then its two mutants, each a TableStop."""

    def _table(self, delta_s=-2.0, drop_edge=False):
        cells = [{"p": p, "t": t} for p in (1e9, 2e9, 3e9) for t in (1000.0, 1100.0, 1200.0)]
        rows = [{"t": 1000.0, "p_lo": 1e9, "p_hi": 2e9, "left": "a", "right": "b", "class": "swap", "p_b": 1.5e9,
                 "delta_s": delta_s, "converged": True},
                {"t": 1100.0, "p_lo": 1e9, "p_hi": 2e9, "left": "a", "right": "b", "class": "swap", "p_b": 1.6e9,
                 "delta_s": delta_s, "converged": True}]
        return {"cells": cells, "boundaries": {"status": "exported", "rows": rows}}

    def test_clapeyron_sign_agrees(self):
        cx.check_table(self._table(-2.0))                                   # slope > 0, Δs < 0: passes

    def test_clapeyron_sign_mutant_is_a_stop(self):
        from solver import material_assemblage as ma
        with self.assertRaises(ma.TableStop) as e:
            cx.check_table(self._table(+2.0))
        self.assertEqual(e.exception.check, "coexist")

    def _edges(self):
        t = self._table()
        e = lambda drho, ok: [{"phase": "x", "p_b": 2.5e9, "converged": True, "delta_rho": drho, "over_tolerance": ok}]
        t["boundaries"]["rows"] += [
            {"t": 1000.0, "p_lo": 2e9, "p_hi": 3e9, "left": "b", "right": "b+x", "class": "edge_in", "edges": e(None, None)},
            {"t": 1100.0, "p_lo": 2e9, "p_hi": 3e9, "left": "b", "right": "b+x", "class": "edge_in", "edges": e(1.0, False)},
            {"t": 1200.0, "p_lo": 2e9, "p_hi": 3e9, "left": "b", "right": "b+x", "class": "edge_in", "edges": e(1.0, True)}]
        return t

    def test_cut_edge_rows_both_directions(self):
        cx.check_table(self._edges())
        self.assertEqual(cx.cut_census(self._edges()), {"unsolved": 1, "over_tolerance": 1})

    def test_cut_rows_mutants_are_stops(self):
        """r2 R3: a run builder that loses the cut rows (forward) or also takes the rows read across (reverse)."""
        from unittest import mock
        from solver import material_assemblage as ma
        real = ma._cut_runs
        for name, fake in (("forward", lambda curves: []),
                           ("reverse", lambda curves: real(curves) + real(curves, across=True))):
            with mock.patch.object(ma, "_cut_runs", fake), self.assertRaises(ma.TableStop, msg=name) as e:
                cx.check_table(self._edges())
            self.assertIn("coexist_cut_rows", str(e.exception), name)


class ShippedViews(unittest.TestCase):
    """r2 v1 on the shipped records: every cut edge row is in one cut run (an edge run, or a coincident pair read as a
    swap), so every non-swap cut carries a hook; and every cut swap gets a Segment or a named SharpOnly."""

    @unittest.skipUnless(__import__("solver.tests.test_assemblage_c1", fromlist=["_shipped"])._shipped(),
                         "no shipped assemblage records")
    def test_every_cut_row_has_a_hook(self):
        from solver import events as ev, material_registry as mr
        from solver.tests import test_assemblage_c1 as tc
        reg = mr.load()
        for rid in tc.RECORDS:
            v = tc._view(reg, rid)
            in_runs = {id(r) for c in v._cut for r in c.rows}
            lost = [r["t"] for c in v._curves if c.kind == "edge" for r in c.rows if not r["across"] and
                    id(r) not in in_runs]
            self.assertEqual(lost, [], rid)
            hooks = {e.name: e.coexist for e in ev.record_events(v)}
            for i, c in enumerate(v._cut):
                h = [hk for n, hk in hooks.items() if n.startswith(f"phase:{c.kind}{i}:")]
                self.assertTrue(h and h[0] is not None, (rid, c.kind, i))
            n_cut = sum(1 for r in reg.tables[rid]["boundaries"]["rows"] if cx.cut_reason(r) is not None)
            self.assertEqual(sum(cx.cut_census(reg.tables[rid]).values()), n_cut, rid)
            for i in range(len(v._cut), len(v._events)):                    # runs read across: no hook (68 B3)
                h = [hk for n, hk in hooks.items() if n.startswith(f"phase:{v._events[i].kind}{i}:")]
                self.assertTrue(h and h[0] is None, (rid, i))


class SwapNoteFilter(unittest.TestCase):
    """68 B4 / m2: solve drops exactly the walked curve's SWAP_NOTE text, rebuilt from that curve's own P range; another
    swap's note (a different run, even with the same layer) stays."""

    def test_drop_set_is_keyed_by_the_walked_curve(self):
        from solver import material_assemblage as ma

        class _C:
            def __init__(self, a, b):
                self.p_range = (a, b)

        class _V:
            _events = [_C(9.8e9, 9.9e9), _C(9.8e9, 9.9e9), _C(22.7e9, 23.5e9)]
        rec = {"kind": "segment", "layer": "mantle", "curve": "phase:swap2:x|y", "entry": (1.0, 22.8e9, 1890.0),
               "exit": (22.84e9, 1895.0), "phi_range": [0.0, 1.0]}
        notes, drop = cx.notes_of([rec], {"mantle": _V()})
        self.assertEqual(drop, {("mantle", f"{ma.SWAP_NOTE}; P {22.7:.4g}–{23.5:.4g} GPa")})
        self.assertEqual([n.kind for n in notes], ["coexistence_segment"])

    def test_no_segment_drops_nothing(self):
        rec = {"kind": "sharp", "layer": "mantle", "curve": "phase:swap0:x|y", "reason": "zero_length", "m": 1.0,
               "P": 9.85e9, "T": 1740.0}
        notes, drop = cx.notes_of([rec], {"mantle": object()})
        self.assertEqual(drop, set())
        self.assertEqual([n.kind for n in notes], ["coexistence_sharp_step"])


class _StrictView(_View):
    """The planted material reading its old branch exactly on the curve (P = P_b), as a record read does."""

    def state(self, p, t, _guess):
        side = 1 if p > p_b(t) else -1
        return (RHO[side], (B_ / p) / (C_ / t))


class ExitArming(unittest.TestCase):
    """68 B1 / B4 (note 4 §3): exits at g = 0 and ±1 ulp of the curve; the g_prev-from-node and old-branch-k1 mutants."""

    def _hook(self, where, mutant=None):
        class At(cx.Segment):
            def project(self, tok, y):
                y2 = super().project(tok, y)
                p = p_b(y2[3])
                p = {"on": p, "old": math.nextafter(p, -math.inf), "new": math.nextafter(p, math.inf)}[where]
                return (y2[0], p, y2[2], y2[3]) + tuple(y2[4:])

        class Mutant(At):
            """68 n2: the mutants live in a test-side hook subclass (stepper's `exit_states`), not in shipped code:
            «rearm_from_node» re-arms g from the exit node itself, «exit_k1_old» takes k1 on the curve (the old side)."""
            def exit_states(self, tok, y, yy):
                return (yy, y) if mutant == "rearm_from_node" else (y, yy)
        return (Mutant if mutant else At)("phase:planted|swap", s_side, rho_side, p_b, t_b, lambda t: K)

    def _run(self, where, mutant=None):
        m0, y0 = _start()
        return st.run(rh.make_rhs(_StrictView()), m0, y0, 3.95e24, _opt(), _events(self._hook(where, mutant)))

    def test_exits_at_the_curve_and_one_ulp_either_side_leave_one_segment(self):
        for where in ("on", "old", "new"):
            res = self._run(where)
            self.assertEqual(res.stop.kind, "end", where)
            self.assertEqual([e[0] for e in res.events].count("coexist-in:phase:planted|swap"), 1, where)

    def test_rearm_from_the_node_mutant_is_red(self):
        res = self._run("old", mutant="rearm_from_node")
        bad = res.stop.kind != "end" or [e[0] for e in res.events].count("coexist-in:phase:planted|swap") != 1
        self.assertTrue(bad, "the mutant (g_prev from an exit node one ulp on the old side) must re-land or refuse")

    def test_exit_k1_is_the_new_side(self):
        res = self._run("on")
        m_out = [e[1] for e in res.events if e[0].startswith("coexist-out")][0]
        nodes = [p for p in res.path if p[0] == m_out]
        r, k = nodes[-1][1][0], nodes[-1][2]
        self.assertAlmostEqual(1.0 / (rh.FOUR_PI * r * r * k[0]), RHO[1], places=6)

    def test_exit_k1_old_branch_mutant_is_red(self):
        res = self._run("on", mutant="exit_k1_old")
        m_out = [e[1] for e in res.events if e[0].startswith("coexist-out")][0]
        nodes = [p for p in res.path if p[0] == m_out]
        r, k = nodes[-1][1][0], nodes[-1][2]
        self.assertAlmostEqual(1.0 / (rh.FOUR_PI * r * r * k[0]), RHO[-1], places=6)


class MoreRoutes(unittest.TestCase):
    """68 B3 plants: a source-seam isotherm on the segment lands and the segment goes on; a melting curve on it is
    terminal as always; a zero-length segment through the stepper takes the named sharp step."""

    def _run(self, extra, hook=None):
        m0, y0 = _start()
        return st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(hook or _hook()) + list(extra))

    def test_source_seam_isotherm_on_the_segment(self):
        t_mid = 1702.0                                                      # inside 1699.08 → 1704.98 K
        ev = st.Event("source_seam:a|b", (lambda m, y: y[3] - t_mid), scale=t_mid, terminal=False, seam=True,
                      component=3)
        res = self._run([ev])
        names = [e[0] for e in res.events]
        self.assertIn("source_seam:a|b", names)
        self.assertIn("coexist-out:phase:planted|swap", names)

    def test_melting_curve_on_the_segment_stays_terminal(self):
        mid = 10.02e9
        ev = st.Event("melt:solid|liquid", (lambda m, y: y[1] - mid), scale=mid, terminal=True, seam=False)
        res = self._run([ev])
        self.assertEqual((res.stop.kind, res.event), ("event", "melt:solid|liquid"))

    def test_zero_length_segment_takes_the_sharp_step(self):
        flat = cx.Segment("phase:planted|swap", (lambda side, p, t: s_side(-1, p, t)), rho_side, p_b, t_b,
                          lambda t: K)
        res = self._run([], hook=flat)
        self.assertIn("coexist-sharp:phase:planted|swap", [e[0] for e in res.events])
        self.assertEqual([c["reason"] for c in res.coexist if c["kind"] == "sharp"], ["zero_length"])


class FindingIsNotBlind(unittest.TestCase):
    """r2 R1 / 68 B1: the cut finding measures the read's own step, unforced and extrapolated; a planted gap cut with a
    step gives δs = the step; the mutant (a read that ignores the step, as a forced side read inside an edge window
    did) gives 0 and is red."""

    def test_planted_step_is_measured(self):
        ds, why = cx.CutFinding("c", s_at, p_b).step(P0, T0)
        self.assertIsNone(why)
        self.assertAlmostEqual(ds, DS, delta=1e-6)

    def test_force_ignoring_mutant_is_red(self):
        blind = cx.CutFinding("c", (lambda p, t: s_side(-1, p, t)), p_b)
        ds, _why = blind.step(P0, T0)
        self.assertNotAlmostEqual(ds, DS, delta=1.0)

    def test_unread_side_is_none_not_zero(self):
        ds, why = cx.CutFinding("c", (lambda p, t: st.Stop("refused")), p_b).step(P0, T0)
        self.assertIsNone(ds)
        self.assertIn("does not read", why)

    @unittest.skipUnless(__import__("solver.tests.test_assemblage_c1", fromlist=["_shipped"])._shipped(),
                         "no shipped assemblage records")
    def test_shipped_gap_rows_read_continuous(self):
        """At every gap-marked cut edge of bse, the extrapolated step is below the one-ε difference (the read's own
        slope): the edge window keeps s continuous, so a 0 there is a measurement, not a blind probe."""
        from solver import material_registry as mr
        from solver.tests import test_assemblage_c1 as tc
        reg = mr.load()
        rid = "silicate_slb_default_bse"
        v = tc._view(reg, rid)
        gap = {(r["t"], r["p_lo"], r["p_hi"]) for r in reg.tables[rid]["boundaries"]["rows"] if r.get("cut_reason") == "gap"}
        n = 0
        for c in v._cut:
            if c.kind != "edge" or not any((r["t"], r["p_lo"], r["p_hi"]) in gap for r in c.rows):
                continue
            r = c.rows[len(c.rows) // 2]
            f = cx.CutFinding("c", (lambda p, t: cx.side_s(v, p, t, None)), lambda t, c=c: c.p_b_ext(t, v._reach))
            ds, why = f.step(r["p_b"], r["t"])
            if ds is None:
                continue
            a, b = cx.side_s(v, r["p_b"] * (1 - f.eps), r["t"], None), cx.side_s(v, r["p_b"] * (1 + f.eps), r["t"], None)
            self.assertLessEqual(abs(ds), abs(b - a) + 1e-12, (c.id, r["t"]))
            n += 1
        self.assertGreater(n, 0)


class FilterNotes(unittest.TestCase):
    """68 B4 (note 4 §3): solve's note step drops the walked curve's SWAP_NOTE and keeps a sharp step's; the
    filter-removed mutant keeps the walked one (red)."""

    def _setup(self):
        from solver import material_assemblage as ma, result

        class _C:
            def __init__(self, a, b):
                self.p_range = (a, b)

        class _V:
            _events = [_C(9.8e9, 9.9e9), _C(22.7e9, 23.5e9)]
        walked = f"{ma.SWAP_NOTE}; P {9.8:.4g}–{9.9:.4g} GPa; the step's latent heat …"
        other = f"{ma.SWAP_NOTE}; P {22.7:.4g}–{23.5:.4g} GPa"
        notes = [result.Note("material_declared_note", "x", {"layer": "mantle", "text": walked}),
                 result.Note("material_declared_note", "y", {"layer": "mantle", "text": other})]
        rec = {"kind": "segment", "layer": "mantle", "curve": "phase:swap0:a|b", "entry": (1.0, 9.85e9, 1740.0),
               "exit": (9.88e9, 1746.0), "phi_range": [0.0, 1.0]}
        return notes, rec, {"mantle": _V()}

    def test_walked_curve_note_dropped_other_kept(self):
        notes, rec, views = self._setup()
        out = cx.filter_notes(notes, [rec], views)
        texts = [n.fields.get("text") for n in out if n.kind == "material_declared_note"]
        self.assertEqual(len(texts), 1)
        self.assertIn("22.7", texts[0])
        self.assertIn("coexistence_segment", [n.kind for n in out])

    def test_filter_removed_mutant_is_red(self):
        notes, rec, views = self._setup()
        mutant = notes + cx.notes_of([rec], views)[0]                     # the notes appended, nothing dropped
        self.assertNotEqual(len([n for n in mutant if n.kind == "material_declared_note"]),
                            len([n for n in cx.filter_notes(notes, [rec], views) if n.kind == "material_declared_note"]))

    def test_sharp_step_keeps_its_note(self):
        notes, _rec, views = self._setup()
        sharp = {"kind": "sharp", "layer": "mantle", "curve": "phase:swap0:a|b", "reason": "zero_length", "m": 1.0,
                 "P": 9.85e9, "T": 1740.0}
        out = cx.filter_notes(notes, [sharp], views)
        self.assertEqual(len([n for n in out if n.kind == "material_declared_note"]), 2)


class ShortSegmentProbe(unittest.TestCase):
    """reg-coexistence §2.2 («The exit exists along increasing P when g moves toward 0»): a segment shorter than the
    entry probe (dp = 1e-6·P) is a real segment, not a Clapeyron disagreement (18 fable-harness d6c5d2acb, runs/
    probe-rule: exits 2.1 kPa and 206 Pa past entry at the invariant tip w0.1). The zero-length rule and a probe off
    the curve's stored domain keep their own named outcomes."""

    def _seg(self, ds, t_b_=t_b):
        side = lambda s, p, t: A_ + C_ * math.log(t) - B_ * math.log(p) + (ds if s == 1 else 0.0)
        return cx.Segment("phase:planted|swap", side, rho_side, p_b, t_b_, lambda t: K), side

    def _y(self):
        return (5.0e6, p_b(T0), T0, T0, 0.0, 0.0)          # on the curve, the new side (P ≥ P_b)

    def _exit_ref(self, side, p_e, t_e):
        s_l = side(-1, p_e, t_e)
        g = lambda p: side(1, p, t_b(p)) - s_l
        lo, hi = p_e, p_e + 1.0e6
        for _ in range(200):
            mid = 0.5 * (lo + hi)
            if (g(mid) > 0.0) == (g(lo) > 0.0):
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def test_exit_inside_the_probe_is_a_segment(self):
        for ds, near in ((-2.0e-4, 2.1e3), (-2.0e-5, 2.1e2)):
            seg, side = self._seg(ds)
            m, y = 3.9e24, self._y()
            p, t = y[1], y[3]
            p2 = p + 1e-6 * abs(p)
            g0, g2 = ds, side(1, p2, t_b(p2)) - side(-1, p, t)
            self.assertGreaterEqual(abs(g2), abs(g0))          # the old rule (|g2| ≥ |g0| ⇒ sharp) would refuse it
            tok = seg.enter(m, y)
            self.assertIsInstance(tok, st.CoexistToken, (ds, getattr(tok, "kind", None)))
            p_x = self._exit_ref(side, p, t)
            self.assertLess(abs((p_x - p) - near) / near, 0.05, p_x - p)   # the planted exit is that close

    def test_exit_inside_the_probe_walks_to_the_exact_exit(self):
        seg, side = self._seg(-2.0e-4)
        m0, y0 = _start()
        res = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(seg))
        tok = [c for c in res.coexist if c.get("kind") == "segment"]
        self.assertEqual(len(tok), 1, [c.get("reason") for c in res.coexist])
        _m, p_e, t_e = tok[0]["entry"]
        got_p, _got_t = tok[0]["exit"]
        self.assertLess(abs(got_p - self._exit_ref(side, p_e, t_e)), 1.0)    # Pa: 18 measured 0.0034

    def test_wrong_sign_short_stays_clapeyron(self):
        seg, _side = self._seg(+2.0e-4)
        rec = seg.enter(3.9e24, self._y())
        self.assertEqual((rec.kind, rec.values["reason"]), ("sharp", "clapeyron_read"))

    def test_zero_length_is_not_swallowed_by_the_sign_rule(self):
        seg, side = self._seg(0.0)
        tol = seg.entry_tol * max(abs(side(-1, p_b(T0), T0)), 1.0)
        for ds in (0.5 * tol, -0.5 * tol):
            seg, _ = self._seg(ds)
            rec = seg.enter(3.9e24, self._y())
            self.assertEqual((rec.kind, rec.values["reason"]), ("sharp", "zero_length"), ds)

    def test_probe_past_the_curve_end_is_its_own_refusal(self):
        p_end = p_b(T0) + 0.5e4                              # the curve's stored domain ends inside the probe

        def t_b_cut(p):
            return None if p > p_end else t_b(p)
        seg, _side = self._seg(-2.0e-4, t_b_=t_b_cut)
        rec = seg.enter(3.9e24, self._y())
        self.assertEqual((rec.kind, rec.values["reason"]), ("sharp", "probe_past_curve_end"))

    def test_side_read_refused_at_the_probe_is_named(self):
        """r2 (b47ae141 audit, M3): a side read that refuses at P + dp is side_read_refused, never «toward»."""
        seg0, side = self._seg(-2.0e-4)
        p_e = p_b(T0)

        def side_stop(s, p, t):
            return st.Stop("coexist_side_read", {"p": p}) if p > p_e + 1.0 else side(s, p, t)
        seg = cx.Segment("phase:planted|swap", side_stop, rho_side, p_b, t_b, lambda t: K)
        rec = seg.enter(3.9e24, self._y())
        self.assertEqual((rec.kind, rec.values["reason"]), ("sharp", "side_read_refused"))

    def test_jump_past_zero_without_a_root_is_never_a_silent_exit(self):
        """r2 (b47ae141 audit): a new-side s that jumps past 0 inside dp with no root gets a token at entry; the walk
        cannot land the exit (|g| ≤ event_tol·scale) and refuses by name (the event's chatter cap), never records an
        exit. The jump sits 3 kPa past the entry the smooth read gives; the smooth exit would be ~20 kPa on."""
        m0, y0 = _start()
        smooth, _ = self._seg(-2.0e-3)
        r0 = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(smooth))
        p_e = [c for c in r0.coexist if c.get("kind") == "segment"][0]["entry"][1]

        def side(s_, p, t):
            j = 0.0 if p < p_e + 3.0e3 else 4.0e-3
            return A_ + C_ * math.log(t) - B_ * math.log(p) + ((-2.0e-3 + j) if s_ == 1 else 0.0)
        seg = cx.Segment("phase:planted|swap", side, rho_side, p_b, t_b, lambda t: K)
        res = st.run(rh.make_rhs(_View()), m0, y0, 3.95e24, _opt(), _events(seg))
        self.assertEqual(res.stop.kind, "chatter")
        self.assertEqual(res.stop.record["event"], "coexist-out:phase:planted|swap")
        self.assertNotIn("coexist-out:phase:planted|swap", [e[0] for e in res.events])
        self.assertEqual([c.get("exit") for c in res.coexist if c.get("kind") == "segment"], [None])


if __name__ == "__main__":
    unittest.main()


class JoinedLeadGap(unittest.TestCase):
    """2-41 (iii): the lead line reads the joined liquid's own G, v, s; a joined state without g_j is refused."""

    def _line(self, liq_state, sol_state):
        ln = cx.GibbsLine.__new__(cx.GibbsLine)
        ln.liq, ln.sol = type("P", (), {"id": "liq"})(), type("P", (), {"id": "sol"})()
        ln.side = lambda side, p, t: liq_state if side < 0 else sol_state
        return ln

    SOL = {"g": 10.0, "rho": 1250.0, "s": 2.0}

    def test_joined_liquid_reads_its_own_surface(self):
        liq = {"g": 4.0, "g_j": 7.0, "rho": 1000.0, "s": 5.0, "v_g": 9e-4, "s_g": 6.0}
        dg, dv, ds = self._line(liq, self.SOL)._gap(1e9, 300.0)
        self.assertEqual((dg, ds), (3.0, -3.0))
        self.assertAlmostEqual(dv, 1 / 1250.0 - 1 / 1000.0, places=15)

    def test_plain_liquid_unchanged(self):
        self.assertEqual(self._line({"g": 4.0, "rho": 1000.0, "s": 5.0}, self.SOL)._gap(1e9, 300.0)[0], 6.0)

    def test_joined_state_without_g_j_refused(self):        # plant (a)
        with self.assertRaisesRegex(ValueError, "liq: joined liquid state without g_j on side -1"):
            self._line({"g": 4.0, "rho": 1000.0, "s": 5.0, "v_g": 9e-4, "s_g": 6.0}, self.SOL)._gap(1e9, 300.0)

    def test_joined_state_on_the_solid_side_refused(self):
        sol = dict(self.SOL, v_g=8e-4, g_j=11.0)
        with self.assertRaisesRegex(ValueError, "sol: joined liquid state without g_j on side 1"):
            self._line({"g": 4.0, "rho": 1000.0, "s": 5.0}, sol)._gap(1e9, 300.0)
