# 곡선 착지 척도 시험 — g = P − P_b(T) 의 척도가 T·|dP_b/dT| 항까지 세는지(심은 κ≈124 곡선·되걷기 T 지터), 기울기 없는 곡선은 비트 그대로, «off» 는 비트 그대로 (venus-pocket 등록)
"""venus-pocket registration (artifacts rewrite/venus-pocket): a record curve event's landing scale is the largest of
max|P_b| and |P_b| + T·|dP_b/dT| over the curve as read.

    solver/.venv/bin/python -m unittest solver.tests.test_curve_scale
    NEARSTARS_HEAVY=1 solver/.venv/bin/python -m unittest solver.tests.test_curve_scale   # + «off» bit identity (PC)
"""
import contextlib
import math
import os
import struct
import unittest
from unittest import mock

from solver import context, events, material_assemblage as ma, material_registry as mr, stepper as st
from solver.from_v1 import thaw

#: planted re-step round-off in T_ad [K]: ±(0.5–1)×, deterministic in the step length's bits
JITTER_K = 1.0e-9
HEAVY = os.environ.get("NEARSTARS_HEAVY") == "1"
#: HEAVY-onctl P4: the records' largest curve_p_scale / max|P_b| is 41.17 at 8390fb09 (default_bse's pocket curve,
#: artifacts pc/heavy-onctl/out/kappa.txt); the bound is that plus a 10 % margin. The real-state chatter line, ≈ 50 from
#: PlantedLanding's constants, is not measured, so it is not the bound (68 n2).
MAX_SCALE_RATIO = 45.0
SILICATE = ("silicate_slb_default_bse", "silicate_slb_earth_dmm_wh2005", "silicate_slb_mars_khan2022")
_REG = []


def _reg():
    if not _REG:
        _REG.append(mr.load())
    return _REG[0]


def _view(rid):
    reg = _reg()
    return ma.view(thaw(reg.get(rid)), reg.tables[rid], 1600.0)


def _curves(v):
    return [c for _b, kind, c in v.transitions() if kind != "melting" and c.get("form") == "assemblage_curve"]


def _old_scale(view, curve):
    """curve_p_scale at 35b7a24b: max|P_b| on the 50 K samples, 1e9 where absent."""
    pbs = [abs(pb) for t in events.CURVE_SCALE_TS if (pb := view.boundary_pressure(curve, t)) is not None]
    return max(pbs) if pbs and max(pbs) > 0.0 else 1.0e9


class PlantedLanding(unittest.TestCase):
    """A curve steep in T (κ = T·|dP_b/dT| / max|P_b| ≈ 124, venus edge275 is 91) and a planted re-step round-off in
    T_ad of ±(0.5–1)·1e-9 K (10× the sd measured at edge275, so the control fails by a margin). Under max|P_b| the g spread
    (|dP_b/dT|·δT, 0.025–0.05 Pa) exceeds tol (6.5e-4 Pa) and the event chatters; under the full scale (tol 0.081 Pa) it lands. Without
    the planted jitter both land, so the jitter is what the scale must cover."""
    M, R, PB0, K, T_LO, T_HI = 5.972e24, 6.371e6, 3.0e8, 5.0e7, 1595.0, 1607.0

    def _pb(self, t):
        return self.PB0 + self.K * (t - 1600.0)

    def _curve(self):
        test = self

        class Curve:
            def boundary_pressure(self, curve, t):
                return test._pb(t) if test.T_LO <= t <= test.T_HI else None

            def curve_slope_points(self, curve):
                return ((test.T_LO, test._pb(test.T_LO), test.K), (test.T_HI, test._pb(test.T_HI), test.K))
        return Curve()

    def _run(self, scale, jitter, h0=1e-3):
        from solver import rhs
        pb = self._pb

        class Flat:
            def state(self, p, t, guess):
                return 3500.0, 9.6e-9
        real = st.step

        def jittered(f, x, y, h, k1, stage_f=None):
            out = real(f, x, y, h, k1, stage_f)
            if isinstance(out, st.Stop):
                return out
            u = struct.unpack("<q", struct.pack("<d", h))[0] * 2654435761 % 2001 / 2000.0       # [0, 1], from h's bits
            d = math.copysign(0.5 + 0.5 * u, u - 0.5) * JITTER_K                           # ±[0.5, 1]·JITTER_K
            y_new = tuple(v + (d if j == 2 else 0.0) for j, v in enumerate(out[0]))
            return (y_new,) + tuple(out[1:])
        rs = rhs.r_scale_of(self.M, 3.0 * self.M / (4.0 * math.pi * self.R ** 3))
        o = st.Options(rtol=1e-10, floors=rhs.floors(self.M, rs), h0=h0 * self.M, h_min=1e-15 * self.M,
                       h_max=self.M / 20.0, max_steps=200000, event_rewalks=32)
        e = st.Event("phase:planted", lambda m, y: y[1] - pb(y[2]),       # read past the scale's range too: a step
                     # that leaves [T_LO, T_HI] would otherwise skip the crossing (None does not cross)
                     scale=scale, terminal=False, seam=True, component=1)
        with mock.patch.object(st, "step", jittered if jitter else real):
            return st.run(rhs.make_rhs(Flat()), self.M, (self.R, 0.0, 1600.0, 1600.0, 0.0, 0.0), 0.5 * self.M, o, [e])

    def test_scale_counts_the_t_term(self):
        c = self._curve()
        self.assertEqual(_old_scale(c, {}), self._pb(1600.0))          # the 50 K samples see 1600 K only
        self.assertEqual(events.curve_p_scale(c, {}), self._pb(self.T_HI) + self.T_HI * self.K)
        self.assertGreater(self.T_HI * self.K / self._pb(self.T_HI), 100.0)

    def test_lands_under_the_full_scale(self):
        full = events.curve_p_scale(self._curve(), {})
        old = max(self._pb(self.T_LO), self._pb(self.T_HI))
        for h0 in (1e-3, 7.3e-4, 1.37e-3):
            self.assertEqual(self._run(full, True, h0).stop.kind, "end", h0)
            self.assertEqual(self._run(old, True, h0).stop.kind, "chatter", h0)   # negative control: the P term alone
            self.assertEqual(self._run(old, False, h0).stop.kind, "end", h0)      # control: no jitter, P suffices


class RecordScales(unittest.TestCase):
    def test_edge275(self):
        """venus's pocket curve: two rows (2250 K, 2300 K), a cut run with true ends, so its upper end's extension sets
        the scale. Silicate post-freeze note 8 §3: the entry is (t1 + Δ_c, P_max, P_max·|σ|), σ = s1 the inside one-sided
        d ln P_b/dT at the end row and P_max = P_e·exp(σ·Δ_c/2); it replaced 1a7's P_b(2400)·(1 + 2400·k) (ln secant k)."""
        v = _view("silicate_slb_default_bse")
        (c,) = [c for b, _k, c in v.transitions() if b[0].startswith("edge") and b[0].endswith(":ol+opx+plg")
                and (v._events[c["id"]].t0, v._events[c["id"]].t1) == (2250.0, 2300.0)]    # by position: edge275 → 252
        cc = v._events[c["id"]]
        rows = cc.rows
        self.assertFalse(cc.interior_hi)
        s1 = (rows[1]["p_b"] - rows[0]["p_b"]) / ((rows[1]["t"] - rows[0]["t"]) * rows[1]["p_b"])
        dc = cc.dc_hi
        self.assertEqual(dc, 50.0)
        pmax = rows[1]["p_b"] * math.exp(max(s1, 0.0) * dc / 2.0)
        want = pmax + (rows[1]["t"] + dc) * pmax * abs(s1)
        self.assertAlmostEqual(events.curve_p_scale(v, c), want, delta=1e-9 * want)
        self.assertGreater(events.curve_p_scale(v, c) / _old_scale(v, c), 10.0)

    def test_no_record_curve_steeper_than_the_bound(self):
        """HEAVY-onctl P4 (68 n1, n2 on 3ddfb48c): the largest curve_p_scale / max|P_b| over the shipped records stays
        under MAX_SCALE_RATIO. A steeper curve is where the slope term starts to matter for real states (the HEAVY
        control's real pair, OffUnchanged.test_on_control, must then be revisited); this catches it without HEAVY."""
        worst = max((events.curve_p_scale(v, c) / _old_scale(v, c), rid, str(c.get("label") or c["id"]))
                    for rid in SILICATE for v in (_view(rid),) for c in _curves(v))
        self.assertLess(worst[0], MAX_SCALE_RATIO, worst)
        self.assertGreater(worst[0], 40.0, worst)                # control: the scan sees the pocket curve (41.17)

    def test_never_smaller_and_flat_curves_bit_identical(self):
        """Every assemblage curve: the scale never falls below 35b7a24b's; a curve with no slope anywhere keeps it bit
        for bit."""
        flat = 0
        for rid in SILICATE:
            v = _view(rid)
            for c in _curves(v):
                new, old = events.curve_p_scale(v, c), _old_scale(v, c)
                self.assertGreaterEqual(new, old, (rid, c))
                if all(s == 0.0 for _t, _p, s in v.curve_slope_points(c)):
                    flat += 1
                    self.assertEqual(new, old, (rid, c))
        self.assertGreater(flat, 0)

    def test_other_forms_give_no_slope_points(self):
        v = _view("silicate_slb_default_bse")
        self.assertEqual(v.curve_slope_points({"form": "clapeyron"}), ())


class DenseSup(unittest.TestCase):
    """68 B1 on d8eb7aa7: on every assemblage curve of the three records, curve_p_scale equals max(35b7a24b's scale, the
    dense sup of |P_b| + T·|ΔP_b/ΔT| over the curve as read: every row segment and, for a cut run, each extension out
    to its reach) to 1e-6 relative; and a reach end of a cut run reads None exactly when that end is a reach-0 end.
    Swap-extension notes 1 and 2 (frozen 8402255e; r2 6c6c1e94): on the regenerated records every swap curve's true end,
    and every coincident-edge swap's, takes reach 0, so no P_b exists past it (bse swap277's end at 1800 K: cells_disagree
    at 1850 K, a physical end). curve-scale post-result note 1's «no None» predates that rule (the frozen-rule-vs-old-test
    rule, suites-1020); the other ends still extrapolate and must read."""

    def test_every_curve(self):
        for rid in SILICATE:
            v = _view(rid)
            for _between, kind, c in v.transitions():
                if c.get("form") != "assemblage_curve":
                    continue
                cc = v._events[c["id"]]
                cut = c["id"] < len(v._cut)
                if cut and len(cc.rows) > 1:
                    for t_e, stop in ((cc.t1 + v._reach, cc.stop_hi), (cc.t0 - v._reach, cc.stop_lo)):
                        if stop:                                   # a reach-0 end: no P_b past it
                            self.assertIsNone(cc.p_b_ext(t_e, v._reach), (rid, c["id"], t_e))
                        else:
                            self.assertIsNotNone(cc.p_b_ext(t_e, v._reach), (rid, c["id"], t_e))
                lo, hi = cc.t0 - (v._reach if cut else 0.0), cc.t1 + (v._reach if cut else 0.0)
                knots = sorted({lo, hi, *(r["t"] for r in cc.rows)})
                sup = 0.0
                for a, b in zip(knots, knots[1:]):
                    hh = min(1e-5, (b - a) * 1e-5)    # one-sided at an exponential reach end: k·hh/2 ≈ 2e-7, roundoff below
                    for j in range(65):
                        t = a + (b - a) * j / 64
                        t1, t2 = max(a, t - hh), min(b, t + hh)
                        p1, p2, p0 = (v.boundary_pressure(c, x) for x in (t1, t2, t))
                        if None in (p1, p2, p0):
                            continue
                        sup = max(sup, abs(p0) + t * abs((p2 - p1) / (t2 - t1)))
                want = max(_old_scale(v, c), sup)
                got = events.curve_p_scale(v, c)
                if cut and cc.kind == "edge":                  # note 8 §3: a bound, ≥ the sup and within its looseness
                    loose = max([1.0] + [_looseness(cc, hi, v._reach) for hi in (True, False)])
                    self.assertGreaterEqual(got, want * (1.0 - 1e-6), (rid, c["id"], kind))
                    self.assertLessEqual(got, want * loose * (1.0 + 1e-6), (rid, c["id"], kind, loose))
                else:
                    self.assertLess(abs(got / want - 1.0), 1e-6, (rid, c["id"], kind))


def _looseness(c, hi, reach):
    """Note 8 §3's stated looseness of a true edge end's entry: exp(|σ|·Δ_c/2)·(1 + Δ_c/t_e); 1 where the end has no
    entry (a stopped end, or an interior end under note 8 delta 1)."""
    if c.edge_slope_entry(hi, reach) is None:
        return 1.0
    rs = c.rows
    e, o = (rs[-1], rs[-2] if len(rs) > 1 else None) if hi else (rs[0], rs[1] if len(rs) > 1 else None)
    dc = (c.dc_hi if hi else c.dc_lo) or reach / ma.EXT_ROWS
    s1 = 0.0 if o is None or o["p_b"] == e["p_b"] else (e["p_b"] - o["p_b"]) / ((e["t"] - o["t"]) * e["p_b"])
    return math.exp(abs(s1) * dc / 2.0) * (1.0 + dc / e["t"])


class EdgeEntries(unittest.TestCase):
    """Silicate post-freeze note 8 §3's test: on every true edge end of the three tables, a 2000-point Dual scan of
    |P_b_ext| + T·|dP_b_ext/dT| over [0, reach] past the end; the end's entry is ≥ the scan max and within the stated
    looseness. Interior ends have no entry (note 8 delta 1: P_b(t_e) held, slope 0) and the interior Dual scan is
    retired."""

    def test_every_edge_end(self):
        n = {"true": 0, "interior_no_entry": 0}
        for rid in SILICATE:
            v = _view(rid)
            for c in v._cut:
                if c.kind != "edge":
                    continue
                for hi in (True, False):
                    ent = c.edge_slope_entry(hi, v._reach)
                    if c.interior_hi if hi else c.interior_lo:
                        self.assertIsNone(ent)
                        n["interior_no_entry"] += 1
                        continue
                    if ent is None:
                        continue
                    t_e = c.t1 if hi else c.t0
                    top = 0.0
                    for j in range(1, 2001):
                        tau = v._reach * j / 2000
                        t = ma.Dual(t_e + tau if hi else t_e - tau, 0.0, 1.0)
                        pb = c.p_b_ext(t, v._reach)
                        if pb is None:
                            continue
                        pb = pb if isinstance(pb, ma.Dual) else ma.Dual(pb)
                        top = max(top, abs(pb.v) + t.v * abs(pb.dt))
                    bound = ent[1] + ent[0] * ent[2]
                    with self.subTest(rid=rid, curve=c.id, hi=hi):
                        self.assertGreaterEqual(bound, top * (1.0 - 1e-12))
                        self.assertLessEqual(bound, top * _looseness(c, hi, v._reach) * (1.0 + 1e-12))
                    n["true"] += 1
        print(f"  edge ends: {n}")
        self.assertGreater(n["true"], 0)
        self.assertGreater(n["interior_no_entry"], 0)


class PlantedMaxima(unittest.TestCase):
    """68 B1: a curve whose maximum of |P_b| + T·|dP_b/dT| sits at a segment's upper end (read across, no extension),
    and a cut curve whose maximum sits at its lower reach end (P_b falling with T, so the ln-P extension grows below)."""

    def _planted(self, rows, cut):
        v = _view("silicate_slb_default_bse")
        c = ma._Curve(0, "edge", "x", [{"t": t, "p_b": p} for t, p in rows])
        v._events, v._cut = [c], ([c] if cut else [])
        return v, {"form": "assemblage_curve", "id": 0}

    def test_segment_upper_end(self):
        v, c = self._planted([(1000.0, 1.0e9), (1050.0, 2.0e9), (1100.0, 2.05e9)], cut=False)
        self.assertEqual(events.curve_p_scale(v, c), 2.0e9 + 1050.0 * 2.0e7)      # not the lower end's 2.1e10

    def test_lower_reach_end(self):
        """A cut edge falling with T: its lower end's extension rises. Note 8 §3: σ = −s1 = 0.01/K, P_max = P_e·e^{σΔ/2},
        entry (t0, P_max, P_max·σ), so the scale is P_max·(1 + t0·σ)."""
        v, c = self._planted([(1000.0, 2.0e9), (1050.0, 1.0e9)], cut=True)
        sig = (2.0e9 - 1.0e9) / ((1050.0 - 1000.0) * 2.0e9)
        pmax = 2.0e9 * math.exp(sig * 25.0)
        want = pmax * (1.0 + 1000.0 * sig)
        self.assertLess(abs(events.curve_p_scale(v, c) / want - 1.0), 1e-12)
        self.assertGreater(want, 2.0e9 + 1000.0 * 2.0e7)                       # beyond every segment end

    def test_lower_reach_end_of_a_swap_keeps_the_ln_secant(self):
        """Swaps keep 1a7's entry (note 8 §1): P_b_ext at the reach end × (1 + T·k), k the ln secant."""
        v, c = self._planted([(1000.0, 2.0e9), (1050.0, 1.0e9)], cut=True)
        v._cut[0].kind = "swap"
        k = math.log(2.0)
        t_e = 1000.0 - v._reach
        pb = 2.0e9 * math.exp((t_e - 1000.0) * (math.log(2.0e9) - math.log(1.0e9)) / (1000.0 - 1050.0))
        want = pb + t_e * pb * k / 50.0
        self.assertLess(abs(events.curve_p_scale(v, c) / want - 1.0), 1e-12)


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    from solver import solve as sv
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


@unittest.skipUnless(HEAVY, "NEARSTARS_HEAVY=1 (PC job)")
class OffUnchanged(unittest.TestCase):
    """Records «off» read no assemblage curve: every off solve here is bit-identical with the slope term removed
    (curve_slope_points → ()), at the declared state and one hot T_pot per body. Control (HEAVY-onctl, re-derived): at
    venus 2284.29 «on» the real solve gives the same outcome with and without the term; with PlantedLanding's round-off
    planted in the solve, it refuses solve.event_chatter on the pocket curve without the term and answers with it.
    Until 8bfb1c15 (silicate note 8: an edge's tail past a true end is C¹ and flat) the real solve chattered without the
    term in the pocket curve's ln-linear extension (2384.85 K, 3.2 GPa); today no record curve's scale ratio exceeds 41
    (the pocket curve's), under the ≈ 50 real round-off needs, so the term is a guard on today's records."""

    def _solve(self, stem, t_pot, on, term, path=None):
        """run_oracle's record of (body, state): a T_pot state is solved on the body's member, as the rounds do. `path`:
        a body file other than engine/bodies/<stem>.yaml (the crust-free Venus of test_on_control)."""
        from solver import run_oracle as ro
        opt = context.Options(sensitivity_dt=0.0, materials="registry", silicate_records=on)
        patch = (contextlib.nullcontext() if term
                 else mock.patch.object(ma.AssemblageView, "curve_slope_points", lambda self, c: ()))
        with patch:
            return ro.one(path or f"engine/bodies/{stem}.yaml", "declared" if t_pot is None else t_pot, opt, False, None,
                          _reg())

    def test_off_bit_identical(self):
        for stem, t in (("earth", None), ("earth", 2083.0), ("venus", None), ("venus", 2284.29), ("mars", None),
                        ("mars", 2075.0)):
            a, b = self._solve(stem, t, False, True), self._solve(stem, t, False, False)
            self.assertEqual(a["outcome_kind"], "answer", (stem, t, a.get("refusal")))   # equal refusals are no identity
            self.assertEqual(a, b, (stem, t))

    def _solve_planted(self, stem, t_pot, on, term, path=None):
        """_solve with PlantedLanding's re-step round-off in T_ad (±(0.5–1)·JITTER_K, from the step length's bits)."""
        real = st.step

        def jittered(f, x, y, h, k1, stage_f=None):
            out = real(f, x, y, h, k1, stage_f)
            if isinstance(out, st.Stop):
                return out
            u = struct.unpack("<q", struct.pack("<d", h))[0] * 2654435761 % 2001 / 2000.0
            d = math.copysign(0.5 + 0.5 * u, u - 0.5) * JITTER_K
            return (tuple(v + (d if j == 2 else 0.0) for j, v in enumerate(out[0])),) + tuple(out[1:])
        with mock.patch.object(st, "step", jittered):
            return self._solve(stem, t_pot, on, term, path)

    def test_crusted_venus_puts_the_pocket_curve_in_the_crust(self):
        """Why test_on_control runs on the crust-free Venus (crust record-route step, 12-05; zero-solve): at T_pot
        2284.29 K the pocket curve ol+opx+plg|plg+ol+opx+cpx lands at 0.063 GPa, inside the shipped Venus crust's
        0–0.40 GPa, which the record-route crust card covers and whose solid–solid curves it does not export (§1 (a1)).
        So the crusted member has no such event, and the planted chatter there has no subject. The curve is the record's
        table's; the shipped light read has no curves (item 3), and its crust exports none either."""
        from solver import from_v1, solve as sv
        reg = mr.load()
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml", registry=reg, silicate_records=True)
        shipped = sv._views(body, registry=reg, silicate=True)
        self.assertEqual((type(shipped["mantle"]).__name__, shipped["crust"].transitions()), ("ReadView", ()))
        with table_route():
            views = sv._views(body, registry=reg, silicate=True)
        pocket = [c for c in views["mantle"]._events
                  if f"{c.rows[0]['left_label']}|{c.rows[0]['right_label']}" == "ol+opx+plg|plg+ol+opx+cpx"
                  and c.t0 <= 2284.29 <= c.t1]
        self.assertTrue(pocket)
        self.assertTrue(all(0.0 < c.p_b(2284.29) < 0.40e9 for c in pocket), [c.p_b(2284.29) for c in pocket])
        self.assertEqual(views["crust"].transitions(), ())

    def test_on_control(self):
        """On the crust-free Venus (the crusted member covers the pocket curve with its crust card, see the test above):
        the subject is the term against planted round-off at the pocket curve, unchanged. The curve and its slope are the
        record's table's, so the solves run on the table; the light read's counterpart is the next test."""
        import tempfile
        import yaml
        from pathlib import Path
        from solver import crust_x0
        doc = yaml.safe_load(Path("engine/bodies/venus.yaml").read_text(encoding="utf-8"))
        for k in crust_x0.CRUST_KEYS:
            doc["inputs"].pop(k, None)
            (doc.get("units") or {}).pop(k, None)
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        venus = str(Path(td.name) / "venus.yaml")
        Path(venus).write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        with table_route():
            old, new = self._solve("venus", 2284.29, True, False, venus), self._solve("venus", 2284.29, True, True, venus)
        self.assertEqual([(r["outcome_kind"], (r["refusal"] or {}).get("id")) for r in (old, new)], [("answer", None)] * 2)
        with table_route():
            old, new = (self._solve_planted("venus", 2284.29, True, False, venus),
                        self._solve_planted("venus", 2284.29, True, True, venus))
        self.assertEqual((old["outcome_kind"], old["refusal"]["id"]), ("refusal", "solve.event_chatter"))
        self.assertIn("ol+opx+plg|plg+ol+opx+cpx", old["refusal"]["evidence"]["event_name"])   # by labels (ids renumber)
        self.assertEqual(new["outcome_kind"], "answer")

    def test_light_read_lands_under_the_planted_round_off(self):
        """The light read's counterpart of test_on_control (item 3): its lines lie at one P or one T, so there is no
        slope to count, but a landing on them must survive the same planted round-off in T_ad. Venus's own body on the
        light read answers with it. The view is the light read's and its lines are landed on, else the run proves nothing."""
        from solver import solve as sv
        seen, real = [], sv._drop_side_events

        def drop(view, res):
            if type(view).__name__ == "ReadView":
                seen.append(sum(str(e[0]).startswith("lgside:") for e in res.events))
            return real(view, res)
        with mock.patch.object(sv, "_drop_side_events", drop):
            got = self._solve_planted("venus", None, True, True)
        self.assertEqual((got["outcome_kind"], (got["refusal"] or {}).get("id")), ("answer", None))
        self.assertGreater(sum(seen), 0)


if __name__ == "__main__":
    unittest.main()
