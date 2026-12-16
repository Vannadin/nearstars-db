# 녹는 경계의 숨은열 구간(설계 노트 6, 구현 노트 10)을 간단한 액체·고체 장난감과 실제 물 기록의 적재 규칙으로 시험함
"""2-24 S3. The toy: a liquid and a solid with closed ρ and s, a two-branch Simon–Glatzel line, and the stepper's own run.
The outside check integrates nothing: at every accepted node on the segment it recomputes the mixture's s by itself."""
import copy
import dataclasses
import math
import types
import unittest
from unittest import mock

from solver import coexist as cx, events, fixed_grid as fg, material_registry as mr, material_view as mv, refusals
from solver import rhs as rh, stepper as st

P0, T0, A0, C0 = 2.0e9, 350.0, 1.5e9, 2.5
PK = 5.0e9
TK = T0 * ((PK - P0) / A0 + 1.0) ** (1.0 / C0)
A1, C1 = 3.5e9, 1.4
CP_L, AL = 4000.0, 4.0e-4


def v_l(p):
    return 1.0 / 1300.0 - 2.0e-14 * (p - P0)


def v_s(p):
    return 1.0 / 1500.0 - 1.2e-14 * (p - P0)


class _Lib:
    """ρ = 1/v(P), a constant-c_P entropy with the thermal term left out of v (the toy only needs a smooth s)."""
    def at(self, p, t):
        return {"rho": 1.0 / v_l(p), "alpha": AL, "c_p": CP_L, "s": CP_L * math.log(t / T0) - AL * 7.0e-4 * (p - P0)}


def _const(v):
    return {"value": v}


CURVE = {"form": "simon", "t_min": _const(T0), "t_max": _const(TK * (30.0e9 / A1 + 1.0) ** (1.0 / C1)),
         "branches": [{"p0": _const(P0), "t0": _const(T0), "a": _const(A0), "c": _const(C0)},
                      {"p0": _const(PK), "t0": _const(TK), "a": _const(A1), "c": _const(C1)}]}


def p_line(t):
    return mv.simon_p(CURVE["branches"][0 if t < TK else 1], t)


def t_line(p):
    return T0 * ((p - P0) / A0 + 1.0) ** (1 / C0) if p <= PK else TK * ((p - PK) / A1 + 1.0) ** (1 / C1)


def slope(p):
    t = t_line(p)
    return A0 * C0 / T0 * (t / T0) ** (C0 - 1) if p <= PK else A1 * C1 / TK * (t / TK) ** (C1 - 1)


class _View:
    """Liquid below the line, solid above it; two liquid ids over one library, as h2o's water1 and water2."""
    material_id = "toy"

    def __init__(self):
        mk = lambda i, a, b: types.SimpleNamespace(id=i, p_min=a, p_max=b, library=_Lib())       # noqa: E731
        self.phases = [mk("liq_low", 0.0, 2.3e9), mk("liq", 2.3e9, 1e11), mk("sol", 0.0, 1e11)]

    def state(self, p, t, guess_rho=None):
        if p < (p_line(t) if t >= T0 else math.inf):
            q = _Lib().at(p, t)
            return q["rho"], AL * t / (q["rho"] * CP_L), ()
        return 1.0 / v_s(p), 1.0e-4 * t * v_s(p) / 3500.0, ()

    density = lambda self, p, t, g=None: self.state(p, t)[0]                                        # noqa: E731
    dtdp = lambda self, p, t: self.state(p, t)[1]                                                   # noqa: E731

    def solid_density(self, _i, p, t):
        return 1.0 / v_s(p)

    def solid_cp(self, _i, p, t):
        return 3500.0

    def seams(self):
        return ()

    source_seams = seams

    def transitions(self):
        return ((("liq_low", "sol"), "melting", CURVE), (("liq", "sol"), "melting", CURVE))

    def melt_segments(self):
        return ((("liq_low", "liq"), "sol", CURVE),)

    record = {}

    def boundary_pressure(self, curve, t):
        return None if not curve["t_min"]["value"] <= t <= curve["t_max"]["value"] else p_line(t)


M0 = 5.0e24


def _start(t=368.0, p=1.9e9):
    return M0, (7.0e6, p, t, t, 0.0, 0.0)


def _opt(**k):
    return st.Options(rtol=1e-8, floors=(1.0, 1e5, 1e-3, 1e-3, 1e30, 1e15), h0=1e20, h_min=1e14, h_max=2e22, max_steps=20000,
                      event_rewalks=32, **k)


def _run(t=368.0, m_end=4.0e24, view=None, extra=(), p=1.9e9, evs=None):
    view = view or _View()
    m0, y0 = _start(t, p)
    return st.run(rh.make_rhs(view), m0, y0, m_end, _opt(), list(events.record_events(view) if evs is None else evs) + list(extra))


def _seg(res):
    got = [c for c in res.coexist if c.get("kind") == "segment"]
    assert len(got) == 1, (res.stop, res.coexist)
    return got[0]


def _s_mix(p, t, phi):
    """The mixture's s from the toy's own closed forms, outside the hook."""
    s_l = _Lib().at(p, t)["s"]
    return s_l + phi * (v_s(p) - v_l(p)) * slope(p)


class Walk(unittest.TestCase):
    def test_one_event_for_the_two_pairs_and_it_is_not_terminal(self):
        e = [(x.name, x.terminal) for x in events.record_events(_View())]
        self.assertEqual(e, [("melt:liq_low+liq|sol", False)])
        lid = [(x.name, x.terminal, x.coexist) for x in events.record_events(_View(), 3)]
        self.assertEqual(lid, [("melt:liq_low|sol", True, None), ("melt:liq|sol", True, None)])

    def test_t_rides_the_line_and_the_exit_conserves_the_entropy(self):
        res = _run()
        tok = _seg(res)
        self.assertEqual(res.stop.kind, "end")
        p_in, p_out = tok["entry"][1], tok["exit"][0]
        self.assertGreater(p_out, p_in)
        on = [(p, t) for _m, (_r, p, _a, t, *_), _k in res.path if p_in < p < p_out]
        self.assertGreater(len(on), 5)
        last = 0.0
        for p, t in on:
            self.assertLess(abs(t / t_line(p) - 1.0), 1e-6)
            s_l = _Lib().at(p, t_line(p))["s"]
            phi = (tok["s_L"] - s_l) / ((v_s(p) - v_l(p)) * slope(p))
            self.assertGreaterEqual(phi, last - 1e-9)
            last = phi
        if p_out < PK:
            self.assertLess(abs(_s_mix(p_out, t_line(p_out), 1.0) - tok["s_L"]), 1e-5)

    def test_the_kink_is_landed_with_phi_on_both_sides(self):
        """Over a scan: where the segment passes the kink there is a node at it, and φ steps as the slope does."""
        seen = set()
        for t in range(352, 420, 3):
            res = _run(float(t))
            self.assertEqual(res.stop.kind, "end", (t, res.stop))
            tok = _seg(res)
            if tok["entry"][1] < PK <= tok["exit"][0] * (1 + 1e-12):
                self.assertEqual(len(tok["kinks"]), 1, t)
                k = tok["kinks"][0]
                self.assertIn(True, [abs(y[1] / PK - 1) < 1e-11 for _m, y, _k in res.path])
                s_l = _Lib().at(PK, TK)["s"]
                lo = (tok["s_L"] - s_l) / ((v_s(PK) - v_l(PK)) * A0 * C0 / T0 * (TK / T0) ** (C0 - 1))
                hi = (tok["s_L"] - s_l) / ((v_s(PK) - v_l(PK)) * A1 * C1 / TK)
                self.assertAlmostEqual(k["phi_below"], lo, places=6)
                self.assertAlmostEqual(k["phi_above"], hi, places=6)
                over = hi >= 1.0
                seen.add(over)
                self.assertEqual(k["dt_dropped"] is not None, over)
                if over:
                    self.assertAlmostEqual(tok["exit"][0] / PK, 1.0, places=9)
                    self.assertGreaterEqual(k["dt_dropped"], 0.0)
            else:
                self.assertEqual(tok["kinks"], [], t)
        self.assertEqual(seen, {True, False})

    def test_the_branch_belongs_to_the_segment(self):
        """55 B1: two runs on one event list (one hook) are bit-identical, also where the kink is passed."""
        v = _View()
        evs = events.record_events(v)
        t = next(t for t in range(352, 420, 3) if _seg(_run(float(t)))["kinks"])
        a, b = _run(float(t), view=v, evs=evs), _run(float(t), view=v, evs=evs)
        self.assertEqual((a.y, a.path, a.events), (b.y, b.path, b.events))

    def test_a_branch_read_by_pressure_chatters(self):
        """A reversion of impl note 10 item 7, here on its cause: read by pressure, the exit's g jumps over 0 at the
        kink and never lands."""
        t = next(float(t) for t in range(352, 420, 3) if any(k["phi_above"] > 1 > k["phi_below"]
                                                          for k in _seg(_run(float(t)))["kinks"]))

        def by_p(self, tok):
            i = lambda p: 0 if p < PK else 1                                                        # noqa: E731
            return cx.Segment(self.name, lambda s, p, t_: self.s_side(s, p, t_, i(p)), self.rho_side,
                              lambda t_: self._pb(t_, 0), lambda p: self._tb(p, i(p)), lambda t_: self._slope(t_, 0 if t_ < TK else 1))
        with mock.patch.object(cx.MeltSegment, "_on", by_p), mock.patch.object(cx.MeltSegment, "row_events", lambda *_a: []):
            self.assertEqual(_run(t).stop.kind, "chatter")


class LayerEnds(unittest.TestCase):
    """Design note 6 item 5: a layer that ends while freezing answers, with φ at the cut, by mass, radius and fixed grid."""

    def setUp(self):
        res = _run()
        self.tok = _seg(res)
        i = next(x for x in res.events if x[0].startswith("coexist-in"))
        o = next(x for x in res.events if x[0].startswith("coexist-out"))
        self.m, self.r = 0.5 * (i[1] + o[1]), 0.5 * (i[2][0] + o[2][0])
        self.dr = (i[2][0] - o[2][0]) / 40

    def check(self, res, kind):
        self.assertEqual(res.stop.kind, kind)
        tok = _seg(res)
        p, t = tok["cut"]
        self.assertIsNone(tok["exit"])
        self.assertTrue(0.0 < tok["phi_end"] < 1.0)
        self.assertEqual((res.y[1], res.y[2], res.y[3]), (p, t, t))
        self.assertLess(abs(_s_mix(p, t_line(p), tok["phi_end"]) - tok["s_L"]), 1e-6)
        note = cx.notes_of([dict(tok, layer="ocean")], {})[0][0]
        self.assertEqual((note.kind, note.fields["phi_max"], note.fields["cut"]), ("coexistence_segment", tok["phi_end"], (p, t)))
        self.assertNotIn("nan", note.text)
        return tok["phi_end"]

    def test_each_end_answers_with_the_same_phi(self):
        a = self.check(_run(m_end=self.m), "end")
        base = st.Event("layer_end", lambda m, y: y[0] - self.r, scale=7e6)
        b = self.check(_run(extra=[base]), "event")
        m0, y0 = _start()
        grid = lambda me, re: fg.run_r(rh.make_rhs(_View()), m0, y0, me, re, "layer_end", self.dr,          # noqa: E731
                                       events.record_events(_View()), m_scale=M0)
        c, d = self.check(grid(self.m, 1e6), "end"), self.check(grid(1e24, self.r), "event")
        self.assertLess(abs(a - c), 5e-3)
        self.assertLess(abs(b - d), 5e-3)

    def test_the_grid_walks_the_whole_segment(self):
        m0, y0 = _start()
        tok = _seg(fg.run_r(rh.make_rhs(_View()), m0, y0, 4.0e24, 1e6, "layer_end", self.dr, events.record_events(_View()),
                            m_scale=M0))
        self.assertLess(abs(tok["exit"][0] / self.tok["exit"][0] - 1), 1e-3)
        self.assertEqual(tok["phi_end"], 1.0)
        self.assertTrue(4.0e24 < tok["exit_m"] < M0)                         # a mass, not the grid's radius


class Refusals(unittest.TestCase):
    def test_from_the_solid_side(self):
        """Ice that meets the line again refuses: the segment is inward freezing only."""
        hook = events.record_events(_View())[0].coexist
        got = hook.enter_from(M0, (7e6, 2.5e9, t_line(2.5e9), t_line(2.5e9), 0, 0), 1.0)
        self.assertEqual((got.kind, got.record["boundary"]), ("melting_not_in_phase2", ("liq", "sol")))

    def test_a_stop_at_the_entry_reaches_the_refusal(self):
        v = _View()
        v.solid_density = lambda _i, p, t: st.Stop("refused", types.SimpleNamespace(why="planted"))
        res = _run(view=v)
        self.assertEqual((res.stop.kind, res.stop.record.kind), ("refused", "melting_not_in_phase2"))
        from solver import solve as sv
        ref = sv._to_refusal(dataclasses.replace(res.stop, state={}), "ocean", 1.0, "R", "accepted")
        self.assertEqual((ref.id, ref.evidence["material_id"]), ("solve.melting_not_in_phase2", "toy"))

    def test_a_read_lost_on_the_segment_is_named(self):
        v = _View()
        v.solid_density = lambda _i, p, t: 1.0 / v_s(p) if p < 2.6e9 else st.Stop("refused", types.SimpleNamespace(why="planted"))
        res = _run(view=v)
        self.assertEqual(res.stop.kind, "refused")
        self.assertIn(res.stop.record.kind, ("coexist_side_read", "coexist_unfinished"))


class GridRefusalsNameAMass(unittest.TestCase):
    """A fixed-grid run integrates over r; the place its refusals name is a mass all the same (55, 12-16)."""

    def grid(self, view, extra=(), **k):
        m0, y0 = _start()
        return fg.run_r(rh.make_rhs(view), m0, y0, 2.0e24, 1e6, "layer_end", 2e4, events.record_events(view) + list(extra),
                        m_scale=M0, **k)

    def place(self, res, kind, key="m"):
        self.assertEqual((res.stop.kind, getattr(res.stop.record, "kind", None)), ("refused", kind), res.stop)
        self.assertTrue(2.0e24 < res.stop.record.record[key] < M0, res.stop.record.record)
        return res.stop.record.record

    def test_another_curve_on_the_segment(self):
        self.place(self.grid(_View(), [st.Event("phase:a|b", lambda m, y: y[1] - 3.0e9, scale=3e9, terminal=False)]),
                   "coexist_crossed")

    def test_a_return_after_the_exit(self):
        v, get = _View(), _View.state

        def hot_solid(p, t, g=None):
            rho, slope_t, n = get(v, p, t)
            return rho, slope_t * (40.0 if rho > 1.0 / v_l(p) else 1.0), n
        v.state = hot_solid
        rec = self.place(self.grid(v, event_min_progress=1e6), "coexist_reentered")
        self.assertTrue(2.0e24 < rec["exit_m"] < M0)

    def test_a_seam_whose_new_side_is_not_reached(self):
        for g, kind in ((lambda m, y: 0.0 if 0 <= y[1] - 3.0e9 < 1e5 else y[1] - 3.0e9, "seam_side_unreached"),
                        (lambda m, y: None if 0 < y[1] - 3.0e9 < 1e-3 else y[1] - 3.0e9, "seam_side_undefined")):
            ev = st.Event("seam", g, scale=3e9, terminal=False, seam=True, component=1)
            with self.subTest(kind):
                v = _View()
                v.melt_segments = v.transitions = lambda: ()
                self.place(self.grid(v, [ev]), kind, "x")


class InTheLid(unittest.TestCase):
    """No isentrope in a conductive lid, so no segment: the line stays terminal there and the pass refuses (design note 6)."""

    def test_a_crossing_in_the_lid_refuses(self):
        from solver import lid
        v = _View()
        got = lid.lid_pass(v, M0, 7.0e6, 8.0e5, 1.0e5, 360.0, 368.0, 7.0e6, events=tuple(events.layer_events(v, t_index=3)))
        self.assertEqual((got.kind, got.record["layer_id"]), ("lid_base_not_reached", "lid"))
        self.assertTrue(0.0 < got.record["m"] < M0)
        shallow = lid.lid_pass(v, M0, 7.0e6, 4.0e5, 1.0e5, 360.0, 368.0, 7.0e6, events=tuple(events.layer_events(v, t_index=3)))
        self.assertIsInstance(shallow, lid.LidResult)


class LoadRules(unittest.TestCase):
    """Impl note 10 item 2, on the shipped h2o record."""

    @classmethod
    def setUpClass(cls):
        import yaml
        from pathlib import Path
        cls.rec = yaml.safe_load((Path(mr.__file__).parent / "materials" / "h2o.yaml").read_text(encoding="utf-8"))

    def test_shipped_passes_and_each_misuse_is_refused(self):
        mr._crossings(self.rec, "h2o.yaml")

        def value(b):
            b[0]["crossing"] = b[1]["crossing"] = "sharp"

        def one(b):
            b[1].pop("crossing")

        def solid(b):
            b[2]["crossing"] = "coexistence"

        def form(b):
            for x in b[:2]:
                x["curve"] = dict(x["curve"], form="table")
        for edit in (value, one, solid, form):
            rec = copy.deepcopy(self.rec)
            edit(rec["boundaries"])
            with self.subTest(edit.__name__), self.assertRaises(mr._Stop):
                mr._crossings(rec, "h2o.yaml")

    def test_without_the_key_the_line_is_terminal(self):
        rec = copy.deepcopy(self.rec)
        for b in rec["boundaries"][:2]:
            b.pop("crossing")
        for r, want in ((rec, {"melt:water1|vii_x": True, "melt:water2|vii_x": True}), (self.rec, {"melt:water1+water2|vii_x": False})):
            got = {e.name: e.terminal for e in events.record_events(mv.RecordView(r, 300.0)) if e.name.startswith("melt")}
            self.assertEqual(got, want)

    def test_refusal_ids_exist(self):
        for i in ("solve.coexist_reentered", "solve.melting_not_in_phase2", "solve.coexist_unfinished"):
            self.assertIn(i, refusals.REGISTRY)


if __name__ == "__main__":
    unittest.main()
