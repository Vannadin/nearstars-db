# 공유 이음매 잇개 시험 — 원형(c2_smooth_try 7fc4400c, δ 7)과 비트 동일, 양 끝 값·기울기, 창 밖 이행 거절, 두 출처 잇기 꼴(h2o vii_x 같은 모양)의 장난감 호출
"""solver/seam_join.py (core-alloy registration §3b, §3.2).

The identity control's pins are the prototype's own outputs at δ 7 GPa over the 51–136 GPa window, printed by artifacts
rewrite/core-alloy-420/q2-shape/seam_join_identity.py (→ seam_join_identity.out: 3440 of 3440 u values and 10 coefficient
sets bit-equal against the prototype in one process)."""
import math
import unittest

from solver import seam_join as SJ

PJ, P136, L, DELTA = 51.0, 136.0, 85.0, 7.0
#: (key, ends (q0, s0, q1, s1) hex, knot GPa from 51, (q0, s0, c1, c2) hex, u(100.5 GPa) hex): the prototype's values
PINS = (
    (("C", 1), ("-0x1.595e5da1bf441p-2", "-0x1.53cad556265c8p-12", "-0x1.3333333333332p-2", "0x1.6e61ff9b40908p-14"), 12.0,
     ("-0x1.595e5da1bf441p-2", "-0x1.53cad556265c8p-12", "0x1.9dfbc0a79fceap-14", "-0x1.63509fe1468a3p-17"),
     "-0x1.3d3546496469ep-2"),
    (("H", 1), ("-0x1.1e544eca67139p-2", "0x1.7ba4bab425855p-10", "-0x1.eb851eb851eb6p-3", "0x1.162f5ce0aee8ep-12"), 12.0,
     ("-0x1.1e544eca67139p-2", "0x1.7ba4bab425855p-10", "-0x1.4e8d9eb262f6dp-14", "-0x1.9f16425c7b3c5p-19"),
     "-0x1.01664e097ef77p-2"),
    (("Ni", 1), ("0x1.063282276e587p-6", "0x1.18ea20c079c02p-10", "0x1.a1c72f389293fp-5", "0x1.af46227db6f66p-14"), 12.0,
     ("0x1.063282276e587p-6", "0x1.18ea20c079c02p-10", "-0x1.57c304a70b0ebp-15", "-0x1.b68768af4338ep-18"),
     "0x1.6224d1eff7f99p-5"),
    (("O", 1), ("-0x1.a1fd3b5306443p-2", "0x1.91f33ae986eebp-8", "-0x1.5c28f5c28f5c2p-2", "0x1.77357f035e722p-12"), 12.0,
     ("-0x1.a1fd3b5306443p-2", "0x1.91f33ae986eebp-8", "-0x1.f712a00c51621p-12", "-0x1.0c33abe7720e5p-22"),
     "-0x1.69543314c5538p-2"),
    (("S", 0), ("0x1.ef36308fbbce5p-4", "0x1.f85be020fb83dp-7", "0x0.0p+0", "-0x1.7fb2aa082f14ap-12"), 10.0,
     ("0x1.ef36308fbbce5p-4", "0x1.f85be020fb83dp-7", "-0x1.05a242e798c24p-9", "0x1.d622cc2ef20adp-15"),
     "0x1.8bb7a6dd886c0p-5"),
    (("S", 1), ("-0x1.eb653c4192174p-2", "0x1.42e8044b0c850p-8", "-0x1.a3d70a3d70a3cp-2", "0x1.81010fd5d8714p-12"), 10.0,
     ("-0x1.eb653c4192174p-2", "0x1.42e8044b0c850p-8", "-0x1.bc1074c221399p-12", "-0x1.22dcb5fdfc43ep-18"),
     "-0x1.b3fbe32d704f4p-2"),
)
h = float.fromhex


class Identity(unittest.TestCase):
    """the module reproduces the prototype bit for bit (float.hex), coefficients and u"""

    def test_coefficients_and_value(self):
        for key, ends, knot, coeffs, u100 in PINS:
            with self.subTest(key=key):
                got = SJ.solve_ends(tuple(h(x) for x in ends), L, knot, DELTA)
                self.assertEqual([float(c).hex() for c in got[:4]], list(coeffs))
                self.assertEqual(got[4:], (knot, DELTA))
                self.assertEqual(SJ.SeamJoin(PJ, P136, got).value(100.5).hex(), u100)

    def test_between_equals_solve_ends(self):
        key, ends, knot, coeffs, u100 = PINS[-1]
        q = [h(x) for x in ends]
        j = SJ.SeamJoin.between(lambda p: (q[0], q[1]), lambda p: (q[2], q[3]), PJ, P136, PJ + knot, DELTA)
        self.assertEqual([float(c).hex() for c in j.coeffs[:4]], list(coeffs))
        self.assertEqual(j.value(100.5).hex(), u100)

    def test_identity_mutant_is_seen(self):
        """control: one ulp on one end value changes the pinned coefficients, so the pins can fail"""
        key, ends, knot, coeffs, _u = PINS[-1]
        e = [h(x) for x in ends]
        e[2] = math.nextafter(e[2], math.inf)
        got = SJ.solve_ends(tuple(e), L, knot, DELTA)
        self.assertNotEqual([float(c).hex() for c in got[:4]], list(coeffs))


class Ends(unittest.TestCase):
    """value and slope meet both sources at the window's ends; q″ moves between its two constants"""

    def test_ends_meet(self):
        for key, ends, knot, _c, _u in PINS:
            e = [h(x) for x in ends]
            j = SJ.SeamJoin(PJ, P136, SJ.solve_ends(tuple(e), L, knot, DELTA))
            with self.subTest(key=key):
                self.assertEqual(j.value(PJ), e[0])
                self.assertEqual(j.slope(PJ), e[1])
                self.assertAlmostEqual(j.value(P136), e[2], delta=1e-12 * (1 + abs(e[2])))
                self.assertAlmostEqual(j.slope(P136), e[3], delta=1e-12 * (1 + abs(e[3])))
                c1, c2 = j.coeffs[2], j.coeffs[3]
                tol = 1e-14 * (abs(c1) + abs(c2))                # c1 + (c2 − c1)·1 is c2 only to rounding
                self.assertEqual(j.curvature(PJ + knot - DELTA - 0.5), c1)
                self.assertAlmostEqual(j.curvature(PJ + knot + DELTA + 0.5), c2, delta=tol)
                self.assertAlmostEqual(j.curvature(PJ + knot), (c1 + c2) / 2, delta=1e-15 + 1e-12 * abs(c1 - c2))

    def test_slope_is_value_derivative(self):
        key, ends, knot, _c, _u = PINS[-1]
        j = SJ.SeamJoin(PJ, P136, SJ.solve_ends(tuple(h(x) for x in ends), L, knot, DELTA))
        for p in (52.0, PJ + knot - DELTA / 2, PJ + knot, PJ + knot + DELTA / 2, 120.0):
            d = (j.value(p + 1e-4) - j.value(p - 1e-4)) / 2e-4
            self.assertAlmostEqual(j.slope(p), d, delta=1e-9)

    def test_reads_outside_the_window_refuse(self):
        """value, slope and curvature are defined on [p_lo, p_hi] only (r2 n3): just outside either end refuses"""
        key, ends, knot, _c, _u = PINS[-1]
        j = SJ.SeamJoin(PJ, P136, SJ.solve_ends(tuple(h(x) for x in ends), L, knot, DELTA))
        for p in (math.nextafter(PJ, -math.inf), math.nextafter(P136, math.inf), 0.0, 500.0):
            for f in (j.value, j.slope, j.curvature):
                with self.subTest(p=p, f=f.__name__), self.assertRaises(ValueError):
                    f(p)
        self.assertEqual(j.value(PJ), h(ends[0]))

    def test_transition_outside_the_window_refuses(self):
        for knot, d in ((5.0, 7.0), (80.0, 7.0), (0.0, 1.0)):
            with self.subTest(knot=knot, d=d), self.assertRaises(ValueError):
                SJ.solve_ends((0.0, 0.0, 1.0, 0.0), L, knot, d)


class TwoSourceTaper(unittest.TestCase):
    """the second caller's shape: a phase's taper between two sources of ln ρ at fixed T over a P window (h2o vii_x's
    bezacier_vii → fr2015 window, 10.11–15.165 GPa, the second source 2.8 % lighter). Only the API is tested here: the
    join is C¹ to each source at its end and closed form. No K assertion: with a level offset between the sources no join of
    today's window is shape-clean (mean K over the window ≈ ΔP / (Δln ρ_source − offset)). Interim: a named consequence;
    owner 12-11 chose widening the window from the offset («비례해서 구간을 넓혀야지 뭐»), registration pending."""

    K0, KP = 23.9, 4.2

    def lnA(self, p):
        return math.log(1.4) + math.log(1 + self.KP * p / self.K0) / self.KP

    def lnB(self, p):
        return self.lnA(p) + math.log(0.972)

    def test_join_meets_both_sources(self):
        lo, hi = 10.11, 15.165
        dq = lambda p: 1 / (self.K0 + self.KP * p)                       # noqa: E731
        j = SJ.SeamJoin.between(lambda p: (self.lnA(p), dq(p)), lambda p: (self.lnB(p), dq(p)), lo, hi,
                                (lo + hi) / 2, 0.45 * (hi - lo))
        self.assertTrue(j.holds(12.0) and not j.holds(16.0))
        self.assertEqual(j.value(lo), self.lnA(lo))
        self.assertEqual(j.slope(lo), dq(lo))
        self.assertAlmostEqual(j.value(hi), self.lnB(hi), delta=1e-13)
        self.assertAlmostEqual(j.slope(hi), dq(hi), delta=1e-13)


if __name__ == "__main__":
    unittest.main()
