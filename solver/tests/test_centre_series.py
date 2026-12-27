# 중심 급수 시험 — 핵 온도가 m_ε 끝값이 아닌 참 중심값(T_ε + dT/dP·ΔP)인지, r 바닥 끝은 그대로인지 (stage-A prereg-centre-series, note 1)
"""Stage-A registration prereg-centre-series (frozen a9a2c54a; note 1 77f36a7f): the record's core_pressure already
carries P's centre series; core_temperature now carries T_c = T_ε + (dT/dP)_ε·ΔP at an m_ε end, with ΔP the same term.
On a uniform body with a constant dT/dP = γ, T(P) = T_pot + γ·P is exact along the walk, so the true centre is
T_pot + γ·P_c with P_c the reported core_pressure. Run: solver/.venv/bin/python -m unittest solver.tests.test_centre_series"""
import dataclasses
import math
import unittest
from unittest import mock

from solver import body as b, context, rhs, result, solve as sv
from solver.tests.test_physics import PolytropeN1

M = 5.0e24
GAMMA = 2.0e-8                      # K/Pa


class Uniform:
    def __init__(self, rho, dtdp):
        self.rho, self.dtdp = rho, dtdp
        self.mat = None
        self.p_floor = 0.0

    def state(self, p, t, guess):
        return (self.rho, self.dtdp, ())


def _body(core_rho, t_pot=1600.0, eps=None):
    layers = (b.Layer("core", "core", "x", b.Extent("mass_fraction", 0.5)), b.Layer("mantle", "mantle", "y"))
    body = b.Body("fixture", "planet", b.SurfaceState(M, t_pot=t_pot), layers, b.Closure("R", 1e5, 1e8))
    return body, {"core": Uniform(core_rho, GAMMA), "mantle": Uniform(5000.0, GAMMA)}


def q(ans, key):
    return next(x.point for x in ans.quantities if x.key == key)


class TemperatureSeries(unittest.TestCase):
    def test_the_reported_centre_temperature_is_the_true_centre(self):
        """T_c = T_pot + γ·P_c to the walk's accuracy. Mutant (T_c = T_ε): short by γ·ΔP, ~1e-4 of γ·P_c."""
        body, views = _body(6000.0)
        ans, _ = sv.solve(body, views=views)
        self.assertIsInstance(ans, result.Answer, getattr(ans, "text", None))
        p_c, t_c = q(ans, "core_pressure"), q(ans, "core_temperature")
        want = 1600.0 + GAMMA * p_c
        self.assertLess(abs(t_c - want) / (GAMMA * p_c), 1e-7, (t_c, want))

    def test_an_r_floor_end_keeps_the_end_temperature(self):
        """A pass ended at the r floor (ρ_c/ρ̄ > 10³) keeps T_ε: T_c sits below T_pot + γ·P_c by γ·ΔP (P's shipped
        series still applies there), and the floor note is on the answer."""
        body, views = _body(1.0e7)
        ans, _ = sv.solve(body, views=views)
        self.assertIsInstance(ans, result.Answer, getattr(ans, "text", None))
        self.assertIn("centre_closed_at_floor", [n.kind for n in ans.notes])
        p_c, t_c = q(ans, "core_pressure"), q(ans, "core_temperature")
        self.assertGreater((1600.0 + GAMMA * p_c - t_c) / (GAMMA * p_c), 1e-5)    # γ·ΔP short (1.6e-4 here)


class PressureSeries(unittest.TestCase):
    """Condition 1 (analytic controls) for the shipped P series the T series reuses."""

    def test_uniform_body_reports_the_analytic_centre(self):
        """A uniform body (one density in both layers): |P_c/P0 − 1| ≤ 1e-7 at m_ε 1e-6 and 1e-8, P0 = (2π/3)Gρ²R²."""
        body, _v = _body(6000.0)
        views = {"core": Uniform(6000.0, 0.0), "mantle": Uniform(6000.0, 0.0)}
        for eps in (1e-6, 1e-8):
            ans, _ = sv.solve(body, dataclasses.replace(context.Options(), eps=eps), views=views)
            R = q(ans, "radius")
            p0 = 2.0 * math.pi / 3.0 * rhs.G * 6000.0 ** 2 * R ** 2
            self.assertLess(abs(q(ans, "core_pressure") / p0 - 1.0), 1e-7, eps)

    def test_n1_polytrope_series_to_its_next_order(self):
        """n = 1 (P = Kρ², analytic P_c), rtol 1e-12: the end plus centre_dp is within 2e-8 of P_c at m_ε 1e-6 and
        1e-8. Mutant (no series): −1.5e-4 and −6.9e-6."""
        K, Mp = 4.0e5, 5.0e24
        k = math.sqrt(2 * math.pi * rhs.G / K)
        R = math.pi / k
        rho_c = Mp * k ** 3 / (4 * math.pi ** 2)
        pc = K * rho_c ** 2
        for eps in (1e-6, 1e-8):
            p = rhs.inward_pass(PolytropeN1(K), Mp, R, 1e-8 * pc, 0.0, 3 * Mp / (4 * math.pi * R ** 3),
                                rhs.PassOptions(eps=eps, rtol=1e-12))
            got = p.y[1] + sv.centre_dp(p.rho_end, p.y[0])
            self.assertLess(abs(got / pc - 1.0), 2e-8, eps)
            self.assertGreater(abs(p.y[1] / pc - 1.0), 1e-6)          # control: the end alone is short


class ClosureLeftOver(unittest.TestCase):
    """Board 2-73 note 2: the closure's residual F is taken out of the central pressure (C2), stays visible on the answer (C5),
    and the term goes only to an accepted pass that met the check (C6)."""

    def setUp(self):
        self.body, _v = _body(6000.0)
        self.views = {"core": Uniform(6000.0, GAMMA), "mantle": Uniform(6000.0, GAMMA)}
        self.ans, self.x = sv.solve(self.body, views=self.views)
        self.assertIsInstance(self.ans, result.Answer, getattr(self.ans, "text", None))

    def off_root(self, by=1e-8):
        p = sv.inward(self.body, self.views, self.x * (1.0 + by), context.Options())
        self.assertGreater(abs(p.F), 1e-8)
        return p

    def values(self, p):
        return {k.key: k.point for k in sv._quantities(self.body, p, "", self.x)}

    def test_the_left_over_of_the_search_is_out_of_the_centre(self):
        """C2, with its control: the same pass without the mark of the check is off by more than 2e-6."""
        p = self.off_root()
        self.assertIsNone(p.tol_F)
        p0 = 2.0 * math.pi / 3.0 * rhs.G * 6000.0 ** 2 * p.R ** 2
        self.assertGreater(abs(self.values(p)["core_pressure"] / p0 - 1.0), 2e-6)
        got = self.values(dataclasses.replace(p, tol_F=1.0))
        self.assertLess(abs(got["core_pressure"] / p0 - 1.0), 2e-7)
        self.assertLess(abs(got["core_temperature"] - 1600.0 - GAMMA * got["core_pressure"]) / (GAMMA * p0), 1e-7)

    def test_no_term_at_the_radius_floor(self):
        p = dataclasses.replace(self.off_root(), tol_F=1.0)
        self.assertNotEqual(sv.centre_left_over(p), 0.0)
        self.assertEqual(sv.centre_left_over(dataclasses.replace(p, floor_end=True)), 0.0)

    def passes(self, options, body=None):
        """The solve's own calls of _quantities: (the pass handed over, its left-over)."""
        seen, real = [], sv._quantities

        def spy(b_, p, *a, **k):
            seen.append((p, sv.centre_left_over(p)))
            return real(b_, p, *a, **k)
        with mock.patch.object(sv, "_quantities", spy):
            ans, _x = sv.solve(body or self.body, options, views=self.views)
        self.assertIsInstance(ans, result.Answer, getattr(ans, "text", None))
        return ans, seen

    def test_the_answer_shows_the_residual_of_the_accepted_pass(self):
        """C5: F and tol_F of the pass the values come from."""
        ans, seen = self.passes(context.Options())
        p = seen[0][0]
        self.assertEqual(dict(ans.closure_residual), {"F": p.F, "tol_F": p.tol_F})
        self.assertLessEqual(abs(p.F), p.tol_F)

    def test_a_fixed_grid_has_no_check_and_no_term(self):
        r = q(self.ans, "radius")
        ans, seen = self.passes(dataclasses.replace(context.Options(), fixed_dr=r / 200.0, sensitivity_dt=0.0))
        self.assertIsNone(ans.closure_residual)
        self.assertEqual([(p.tol_F, t) for p, t in seen], [(None, 0.0)])

    def test_a_solve_without_the_check_has_no_term(self):
        """The closure hands over no bracket, as at a solved point with F = 0. Its accepted pass is put off the root, so that
        a term would show."""
        real = sv.cl.solve_scalar

        def no_bracket(*a, **k):
            out = real(*a, **k)
            out.detail.pop("brackets", None)
            out.roots[:] = [r * (1.0 + 1e-8) for r in out.roots]
            return out
        with mock.patch.object(sv.cl, "solve_scalar", no_bracket):
            ans, seen = self.passes(dataclasses.replace(context.Options(), sensitivity_dt=0.0))
        self.assertIn("closure_guard_skipped", [n.kind for n in ans.notes])
        self.assertGreater(abs(seen[0][0].F), 1e-8)
        self.assertIsNone(ans.closure_residual)
        self.assertEqual(seen[0][1], 0.0)

    def test_the_sensitivitys_probe_pass_has_no_term(self):
        """Three calls: the answer's pass and the T_pot + δ pass carry the term, the probe beside the second root does not."""
        _ans, seen = self.passes(context.Options())
        self.assertEqual([p.tol_F is not None for p, _t in seen], [True, True, False])
        self.assertGreater(abs(seen[2][0].F), abs(seen[1][0].F))
        self.assertEqual(seen[2][1], 0.0)

    def test_the_sensitivity_takes_the_term_in_both_or_in_neither(self):
        """With only one of its two passes checked, the difference is worked out without the term in either."""
        real = sv.cl.refine

        def no_bracket(*a, **k):
            out = real(*a, **k)
            if out is not None:
                out.detail.pop("brackets", None)
            return out
        with mock.patch.object(sv.cl, "refine", no_bracket):
            ans, seen = self.passes(context.Options())
        self.assertIsNotNone(seen[0][0].tol_F)
        self.assertEqual([p.tol_F for p, _t in seen[1:]], [None, None])
        a, b_ = (self.values(p)["core_temperature"] for p, _t in seen[1:])
        got = next(x for x in ans.quantities if x.key == "core_temperature")
        self.assertEqual(got.sensitivity, (b_ - a) / context.Options().sensitivity_dt)


if __name__ == "__main__":
    unittest.main()
