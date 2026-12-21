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

    def served_state(self, p, t):           # 2-38 note 1 (8c): the same side of the line as state's read
        return "liquid" if p < (p_line(t) if t >= T0 else math.inf) else "solid"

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
        # registration-vi post-freeze note (directing (ii) 2026-12-17): the stop names the line, P, T and depth
        self.assertEqual((got.kind, got.record["layer_id"]), ("lid_meets_boundary", "lid"))
        self.assertTrue(got.record["curve"].startswith("melt:"), got.record["curve"])
        self.assertTrue(0.0 < got.record["m"] < M0)
        self.assertTrue(0.0 < got.record["depth_m"] < 8.0e5 and got.record["p"] > 1.0e5 and got.record["t"] > 0.0)
        shallow = lid.lid_pass(v, M0, 7.0e6, 4.0e5, 1.0e5, 360.0, 368.0, 7.0e6, events=tuple(events.layer_events(v, t_index=3)))
        self.assertIsInstance(shallow, lid.LidResult)


class _LeadLib:
    """One Gibbs source with closed G, v and s; the solid's s is ds below the liquid's. The liquid is the curve's own
    (one zero, design note 8) unless S_OFF parts them."""
    S_OFF, DS, T_TOP, V6 = 0.0, 1000.0, T0 - 0.6, 1.0 / 1420.0

    def __init__(self, solid=False, ds=None):
        self.solid, self.ds = solid, self.DS if ds is None else ds

    def v(self, p):
        return self.V6 - 1.3e-14 * (p - P0) if self.solid else v_l(p)

    def at(self, p, t):
        q, k = p - P0, 1.3e-14 if self.solid else 2.0e-14
        g = (self.V6 if self.solid else v_l(P0)) * q - 0.5 * k * q * q - CP_L * (t * math.log(t / T0) - (t - T0)) - self.S_OFF * t
        g += self.ds * (t - self.T_TOP) if self.solid else 0.0
        return {"rho": 1.0 / self.v(p), "alpha": AL, "c_p": CP_L, "g": g,
                "s": CP_L * math.log(t / T0) + self.S_OFF - (self.ds if self.solid else 0.0)}


def t_lead(p, ds=_LeadLib.DS):
    q = p - P0
    return _LeadLib.T_TOP - ((_LeadLib.V6 - v_l(P0)) * q - 0.5 * (1.3e-14 - 2.0e-14) * q * q) / ds


class _LeadView(_View):
    """_View with a library leg below the curve's start: liq_low | low, then the joint at P0 and _View's own line."""

    def __init__(self, ds=None, low_p=0.8e9):
        super().__init__()
        self.LOW_P = low_p
        self.ds = _LeadLib.DS if ds is None else ds
        self.phases[0].library = _LeadLib()
        self.phases.append(types.SimpleNamespace(id="low", p_min=0.0, p_max=2.3e9, library=_LeadLib(True, self.ds)))
        self.lead = {"form": "library", "t_min": _const(t_lead(self.LOW_P, self.ds)), "t_max": _const(_LeadLib.T_TOP)}

    def state(self, p, t, guess_rho=None):
        solid = p >= P0 if t < T0 else p >= p_line(t)
        if not solid and t < t_lead(p, self.ds) and p >= self.LOW_P:
            return 1.0 / _LeadLib(True).v(p), 1.0e-4 * t * _LeadLib(True).v(p) / 3500.0, ()
        if solid:
            return 1.0 / v_s(p), 1.0e-4 * t * v_s(p) / 3500.0, ()
        q = _Lib().at(p, t)
        return q["rho"], AL * t / (q["rho"] * CP_L), ()

    def transitions(self):
        return super().transitions() + ((("low", "sol"), "solid_solid", {"form": "flat"}), (("liq_low", "low"), "melting", self.lead))

    def melt_segments(self):
        return ((("liq_low", "liq"), "sol", CURVE, ("liq_low", "low", self.lead)),)

    def boundary_pressure(self, curve, t):                     # the solids' boundary lies 2 MPa under the joint, as h2o's
        return (P0 - 2.0e6 if t < T0 else None) if curve["form"] == "flat" else super().boundary_pressure(curve, t)


class TheLead(unittest.TestCase):
    """Design note 7: liquid → a lower solid by one source's G, handed over to the curve at the joint."""

    def test_one_event_over_both_legs_and_the_flat_step(self):
        e = [x for x in events.record_events(_LeadView()) if x.name.startswith("melt")]
        self.assertEqual([(x.name, x.terminal) for x in e], [("melt:liq_low+liq|low+sol", False)])
        line = e[0].coexist.line
        for p in (0.9e9, 1.3e9, 1.99e9):
            self.assertLess(abs(line(t_lead(p)) / p - 1.0), 1e-9)
        self.assertEqual((line(_LeadLib.T_TOP + 0.3), line(T0), line(T0 + 40)), (P0, P0, p_line(T0 + 40)))
        self.assertIsNone(line(t_lead(0.7e9)))                   # below the line's low end

    def test_the_line_depends_on_the_place_alone(self):
        """55 B1: the same P gives the same T whatever was read before, to the stated tolerance."""
        ps = [0.85e9, 1.1e9, 1.7e9, 1.95e9]
        a, b = cx.GibbsLine(*self._two(), t_lead(0.8e9), P0), cx.GibbsLine(*self._two(), t_lead(0.8e9), P0)
        up, down = [a.t_b(p) for p in ps], [b.t_b(p) for p in ps[::-1]][::-1]
        self.assertEqual(up, down)
        for p, t in zip(ps, up):
            self.assertLess(abs(t / t_lead(p) - 1.0), 1e-10)
            self.assertLess(abs(a.slope(t) * (_LeadLib(True).v(p) - v_l(p)) / -_LeadLib.DS - 1.0), 1e-9)

    @staticmethod
    def _two():
        v = _LeadView()
        return v.phases[0], v.phases[-1]

    def walk(self, t=290.0, p=1.0e9, **k):
        v = _LeadView(**k)
        res = _run(t, view=v, p=p, m_end=3.6e24)
        self.assertEqual(res.stop.kind, "end", res.stop)
        return res, _seg(res)

    def test_the_entropy_is_kept_on_both_legs(self):
        res, tok = self.walk()
        self.assertEqual((tok["lead"], tok["solid"]), ("low", "sol"))
        (_m, p_in, t_in), ho = tok["entry"], tok["handover"]
        s0 = _LeadLib().at(p_in, t_in)["s"]
        phi = lambda p: (s0 - _LeadLib().at(p, t_lead(p))["s"]) / -_LeadLib.DS                        # noqa: E731
        on = [(y[1], y[3]) for _m, y, _k in res.path if p_in < y[1] < P0 * (1 - 1e-12)]
        self.assertGreater(len(on), 3)
        for p, t in on:
            self.assertLess(abs(t / t_lead(p) - 1.0), 1e-6)
        self.assertAlmostEqual(ho["phi_below"], phi(P0), places=7)
        # outside the hook: both sides' mixture entropy, counted from each liquid's own at (P0, T0)
        below = _LeadLib().at(P0, _LeadLib.T_TOP)["s"] - _LeadLib().at(P0, T0)["s"] - ho["phi_below"] * _LeadLib.DS
        above = ho["phi_above"] * (v_s(P0) - v_l(P0)) * slope(P0)
        self.assertLess(abs(below - above), 1e-6 * _LeadLib.DS)
        at = [y[3] for _m, y, _k in res.path if abs(y[1] / P0 - 1) < 1e-11]
        self.assertEqual((round(at[0], 5), at[-1]), (round(_LeadLib.T_TOP, 5), T0))
        self.assertGreater(tok["exit"][0], P0)
        self.assertFalse([e for e in res.events if e[0] == "phase:low|sol"])     # quiet while the lead holds its solid

    def test_control_two_zeros_are_seen(self):
        """The hand-over counts on one liquid (design note 8): with another zero of s below the joint the fraction steps."""
        good = self.walk()[1]["handover"]["phi_above"]
        with mock.patch.object(_LeadLib, "S_OFF", 30.6):
            raw = self.walk()[1]["handover"]["phi_above"]
        self.assertAlmostEqual((raw - good) * (v_s(P0) - v_l(P0)) * slope(P0), 30.6, places=6)

    def test_the_line_is_the_joined_surface_s(self):
        """2-41 (iii) (registration-2-41 line 3): the line reads a joined liquid's own G, v and s (g_j). With a zero shift
        (g_j = g, the same rho and s) it is the plain line bit for bit; a joined state without g_j is refused (no mixed
        surface). Replaces «the line is the source's own» (seam §2, voided for the segment's line by 2-41)."""
        a, b = self._two()
        at = a.library.at
        a.library = types.SimpleNamespace(at=lambda p, t: (lambda q: dict(q, g_j=q["g"], v_g=1.0 / q["rho"], s_g=q["s"]))(at(p, t)))
        c, d = cx.GibbsLine(a, b, t_lead(0.8e9), P0), cx.GibbsLine(*self._two(), t_lead(0.8e9), P0)
        for p in (0.9e9, 1.5e9, 1.9e9):
            self.assertEqual(c.t_b(p), d.t_b(p))
            self.assertEqual(c.slope(c.t_b(p)), d.slope(d.t_b(p)))
        a.library = types.SimpleNamespace(at=lambda p, t: (lambda q: dict(q, v_g=1.0 / q["rho"], s_g=q["s"]))(at(p, t)))
        with self.assertRaisesRegex(ValueError, "joined liquid state without g_j"):
            cx.GibbsLine(a, b, t_lead(0.8e9), P0).t_b(1.5e9)

    def test_a_column_between_the_two_ends(self):
        res, tok = self.walk(349.7, 1.9995e9)
        self.assertIsNone(tok["lead"])
        ho = tok["handover"]
        self.assertTrue(_LeadLib.T_TOP < ho["t_below"] < T0)
        want = CP_L * math.log(ho["t_below"] / T0) / ((v_s(P0) - v_l(P0)) * slope(P0))
        self.assertAlmostEqual(ho["phi_above"], want, places=7)

    def test_the_three_entries_meet(self):
        """The fraction at the kink over a scan of starts that goes from the lead through the flat step onto the curve: no jump."""
        kinds, outs = set(), []
        for k in range(22):
            _res, tok = self.walk(348.0 + 0.1 * k, 1.97e9)
            kinds.add("lead" if tok["lead"] else "flat" if tok["handover"] else "curve")
            outs.append(-tok["kinks"][0]["phi_below"])
        self.assertEqual(kinds, {"lead", "flat", "curve"})
        steps = [b - a for a, b in zip(outs, outs[1:])]
        self.assertTrue(min(steps) > 0.0 and max(steps) < 2.0 * min(steps), steps)      # the two latent heats differ

    def test_all_frozen_on_the_lead(self):
        """φ = 1 before the joint: the column leaves as the lower solid and opens no second segment."""
        _res, tok = self.walk(330.0, 1.98e9, ds=40.0, low_p=1.95e9)
        self.assertIsNone(tok["handover"])
        self.assertTrue(tok["entry"][1] < tok["exit"][0] < P0)

    def test_all_frozen_inside_the_strip(self):
        """… between the solids' boundary and the joint: its solid is read by the field from that node on."""
        hit = None
        for k in range(60):
            v = _LeadView(ds=40.0, low_p=1.95e9)
            res = _run(342.0 + 0.1 * k, view=v, p=1.98e9, m_end=3.6e24)
            tok = [c for c in res.coexist if c.get("kind") == "segment"]
            if tok and tok[0]["exit"] and P0 - 2.0e6 < tok[0]["exit"][0] < P0:
                hit = res
                break
        self.assertIsNotNone(hit, "no start of the scan freezes out inside the strip")
        self.assertEqual(hit.stop.kind, "end", hit.stop)

    def test_the_layer_ends_on_the_lead(self):
        _res, tok = self.walk()
        res, _t = self.walk()
        m_in, m_j = tok["entry"][0], next(m for m, y, _k in res.path if abs(y[1] / P0 - 1) < 1e-11)
        cut = _seg(_run(290.0, view=_LeadView(), p=1.0e9, m_end=0.5 * (m_in + m_j)))
        p, t = cut["cut"]
        self.assertTrue(0.0 < cut["phi_end"] < 1.0 and p < P0)
        self.assertLess(abs(t / t_lead(p) - 1.0), 1e-9)
        note = cx.notes_of([dict(cut, layer="ocean")], {})[0][0]
        self.assertEqual((note.fields["lead"], note.fields["handover"]), ("low", None))

    def test_the_grid_walks_both_legs(self):
        m0, y0 = _start(290.0, 1.0e9)
        _res, tok = self.walk()
        got = _seg(fg.run_r(rh.make_rhs(_LeadView()), m0, y0, 3.6e24, 1e6, "layer_end", 5e3, events.record_events(_LeadView()),
                            m_scale=M0))
        self.assertLess(abs(got["handover"]["phi_above"] - tok["handover"]["phi_above"]), 1e-4)
        self.assertLess(abs(got["exit"][0] / tok["exit"][0] - 1), 1e-3)

    def test_a_coarse_grid_step_that_only_seems_to_meet_the_line(self):
        """A fixed step holds T at its start, so its stages can meet a steep line the step's end does not reach: the step
        is re-taken on the liquid's side and accepted. Over a scan of starts every run answers."""
        for k in range(68, 80):                                     # 74 and 75 stopped as «chatter» before
            m0, y0 = _start(290.0 + 0.1 * k, 1.0e9)
            got = fg.run_r(rh.make_rhs(_LeadView()), m0, y0, 3.6e24, 1e6, "layer_end", 4e4, events.record_events(_LeadView()),
                           m_scale=M0)
            self.assertEqual(got.stop.kind, "end", (k, got.stop))
            self.assertEqual(_seg(got)["lead"], "low", k)

    def test_the_slope_is_the_line_s_own(self):
        """A library s that is off its own −∂G/∂T (SeaFreeze's ice VI, by up to 0.2 J/kg/K) does not bend the walk's T."""
        a, b = self._two()
        at = b.library.at
        b.library = types.SimpleNamespace(at=lambda p, t: dict(at(p, t), s=at(p, t)["s"] + 5.0))
        line = cx.GibbsLine(a, b, t_lead(0.8e9), P0)
        for p in (1.0e9, 1.6e9):
            self.assertLess(abs(line.slope(t_lead(p)) * (_LeadLib(True).v(p) - v_l(p)) / -_LeadLib.DS - 1.0), 1e-8)

    def test_below_the_low_end_there_is_no_line(self):
        """55 B4, the liquid given: below its low end the line makes no event; without that end it would."""
        hook = next(x for x in events.record_events(_LeadView()) if x.name.startswith("melt"))
        t = t_lead(0.7e9)
        self.assertIsNone(hook.g(M0, (7e6, 0.75e9, t, t, 0, 0)))
        v = _LeadView()
        v.lead = dict(v.lead, t_min=_const(t_lead(0.5e9)))
        free = next(x for x in events.record_events(v) if x.name.startswith("melt"))
        self.assertGreater(free.g(M0, (7e6, 0.75e9, t, t, 0, 0)), 0.0)

    def test_from_the_ice_side_and_in_the_lid(self):
        ev = next(x for x in events.record_events(_LeadView()) if x.name.startswith("melt"))
        got = ev.coexist.enter_from(M0, (7e6, 1.2e9, t_lead(1.2e9), t_lead(1.2e9), 0, 0), 1.0)
        self.assertEqual(got.kind, "melting_not_in_phase2")
        lid = {x.name: (x.terminal, x.coexist) for x in events.record_events(_LeadView(), 3)}
        self.assertEqual(lid["melt:liq_low|low"], (True, None))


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
        rec["boundaries"].pop()                                     # ice VI's leg: it needs the curve's crossing
        for r, want in ((rec, {"melt:water1|vii_x": True, "melt:water2|vii_x": True}), (self.rec, {"melt:water1+water2|VI+vii_x": False})):
            got = {e.name: e.terminal for e in events.record_events(mv.RecordView(r, 300.0)) if e.name.startswith("melt")}
            self.assertEqual(got, want)

    def test_a_library_crossing_needs_its_joint_and_one_pin(self):
        """Design note 7 on the shipped record: each condition taken away refuses at load."""
        def pin(rec):
            ph = next(p for p in rec["phases"] if p["id"] == "VI")
            ph["eos"]["library"] = dict(ph["eos"]["library"], version="9")

        def joint(rec):
            rec["triple_points"] = rec["triple_points"][1:]

        def upper(rec):
            for b in rec["boundaries"][:2]:
                b.pop("crossing")

        def ends(rec):
            rec["boundaries"][3]["curve"].pop("t_min")
        for edit in (pin, joint, upper, ends):
            rec = copy.deepcopy(self.rec)
            edit(rec)
            with self.subTest(edit.__name__), self.assertRaises(mr._Stop):
                mr._crossings(rec, "h2o.yaml")

    def test_the_line_is_where_seafreeze_s_two_g_are_equal(self):
        """Against a plain bisection on G outside the engine (the joined liquid's G, 2-41 (iii)); its ends are the record's."""
        v = mv.RecordView(self.rec, 300.0)
        hook = next(e for e in events.record_events(v) if e.name.startswith("melt")).coexist
        liq, ice = (next(p.library for p in v.phases if p.id == i) for i in ("water1", "VI"))
        for p in (0.64e9, 1.3e9, 2.1e9):
            lo, hi = 260.0, 360.0
            for _ in range(45):
                mid = 0.5 * (lo + hi)
                lo, hi = (mid, hi) if ice.at(p, mid)["g"] < liq.at(p, mid)["g_j"] else (lo, mid)     # 2-41 (iii): the joined G
            self.assertLess(abs(hook.lead.t_b(p) / lo - 1.0), 1e-9)
            self.assertLess(abs(hook.lead.p_b(lo) / p - 1.0), 1e-8)
        # 2-41 (iii) with directing's ruling (a): the record's t_max is the field's (source-G) line at 2216 MPa; the
        # segment's lead line tops out on the joined G, 0.384 K above it (pc/ea-kernel/2-41/measure.md)
        p, lo, hi = hook.lead.p_top, 340.0, 360.0
        for _ in range(45):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if ice.at(p, mid)["g"] < liq.at(p, mid)["g_j"] else (lo, mid)
        self.assertLess(abs(hook.lead.t_top - lo), 1e-7)
        self.assertAlmostEqual(hook.lead.t_top - self.rec["boundaries"][3]["curve"]["t_max"]["value"], 0.384, delta=0.005)

    def test_no_hole_at_the_joint(self):
        """Board 2-32: each state by the two G and the declared lines, read here; and the planted overlap still refuses."""
        v = mv.RecordView(self.rec, 300.0)
        liq, ice = (next(p.library for p in v.phases if p.id == i) for i in ("water1", "VI"))
        seen = set()
        for i in range(0, 31, 3):
            for k in range(0, 31, 2):
                p, t = 2.2130e9 + 1e5 * i, 353.0 + 0.1 * k
                wet = liq.at(p, t)["g"] < ice.at(p, t)["g"]
                if p >= 2.216e9:
                    want = "vii_x" if t <= 355.0 or p >= v.boundary_pressure(self.rec["boundaries"][0]["curve"], t) else "water1"
                else:
                    want = "water1" if wet else "vii_x" if p >= v.boundary_pressure(self.rec["boundaries"][2]["curve"], t) else "VI"
                got = v._phase_at(p, t)
                self.assertEqual(getattr(got, "id", got), want, (p, t))
                seen.add(want)
        self.assertEqual(seen, {"water1", "VI", "vii_x"})
        self.assertEqual(v._phase_at(2.216e9, 355.0).id, "vii_x")
        rec = copy.deepcopy(self.rec)
        rec["boundaries"][2]["curve"]["x1"]["value"] += 60.0        # the solids' line moved: an overlap 71 MPa off the joint
        got = mv.RecordView(rec, 300.0)._phase_at(2.145e9, 354.0)
        self.assertEqual((got.kind, got.record.refusal), ("refused", "material.field_overlap"))

    def test_refusal_ids_exist(self):
        for i in ("solve.coexist_reentered", "solve.melting_not_in_phase2", "solve.coexist_unfinished"):
            self.assertIn(i, refusals.REGISTRY)


if __name__ == "__main__":
    unittest.main()
