# FR2015 해석 도함수 시험(2-25) — 기록 경로 평가기와 옛 ice_fr2015 의 P·K_T·∂P/∂T·c_V 를 50 자리 f 의 6차 차분에 대고, 끝자리 안정성과 옛 중앙차분 심기
"""python3 -m unittest solver/tests/test_fr2015_analytic.py   (seconds)

Registration 2-25 (artifacts ea-kernel-fix pc/ea-kernel/2-25/registration.frozen.md, with post-freeze note 1):
§5.1 analytic vs a 6th-order central difference of f, the reference f in 50 digits, line 3·(R + T) with R at ε = 2⁻⁵²
as frozen; §5.2 every field moves ≤ 1e-12 relative under ±3 ulp of ρ; §5.4 the old central difference put back fails
§5.2. The full-grid runs are in the registration's notes; this file is the standing subset, both evaluators."""
import math
import sys
import unittest
from pathlib import Path

import mpmath as M

from solver import legacy_materials  # noqa: F401
from solver import material_view as mv
from solver.tests.test_material_evaluators import legacy_params

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine"))
import ice_fr2015 as L  # noqa: E402

EV = mv.FrenchRedmer2015(legacy_params())
M.mp.dps = 50
NODES = [(M.mpf(x), M.mpf(w)) for x, w in EV.nodes]
UE = [M.mpf(v) for v in EV.ue]
UN = [M.mpf(v) for v in EV.un]
EPS = 2.0 ** -52
C1, D1 = (-1, 9, -45, 0, 45, -9, 1), 60.0
C2, D2 = (2, -27, 270, -490, 270, -27, 2), 180.0
#: the frozen grid's corners and the cells where the float reference had missed (ρ ≥ 4.95, ρ 1.6 at 2000 K), plus a spread
POINTS = [(1.6, 250.0), (1.6, 2000.0), (2.0, 300.0), (2.5, 700.0), (3.4, 450.0), (4.0, 1200.0), (4.95, 400.0),
          (5.3, 900.0), (5.7, 350.0), (5.75, 1050.0), (5.75, 2000.0), (3.0, 1650.0)]


def _debye(z):
    return 3 * sum(z / 2 * w * ((z / 2 * (x + 1)) ** 3 / M.expm1(z / 2 * (x + 1))) for x, w in NODES) / z ** 3


def fm(rho, t):
    """f in 50 digits, the same terms and the same 32-node Debye rule"""
    rho, t = M.mpf(rho), M.mpf(t)
    ln = M.log(rho)
    v = UE[0] + UE[1] * rho + UE[2] * rho ** 2 + UE[3] * rho ** 3 + UE[4] * ln + UE[5] * ln ** 2
    v += UN[0] + UN[1] * rho + UN[2] * rho ** 2 + UN[3] * M.exp(-UN[4] * rho ** 10)
    for (i, k), a in EV.alpha.items():
        z = M.mpf(EV.t_d) * M.mpf(EV.a_d) ** i / t
        v += M.mpf(a) * t * (3 * M.log(-M.expm1(-z)) - _debye(z)) * rho ** (M.mpf(k) / M.mpf(EV.k0))
    for (j, k), g in EV.gamma.items():
        z = M.mpf(EV.t_e) * M.mpf(EV.a_e) ** j / t
        v += M.mpf(g) * t * M.log(-M.expm1(-z)) * rho ** (M.mpf(k) / M.mpf(EV.k0))
    return v


def _fd(g, x, h, c, d, n):
    vals = [g(M.mpf(x) + (k - 3) * M.mpf(h)) for k in range(7)]
    return sum(ci * v for ci, v in zip(c, vals)) / (d * M.mpf(h) ** n), max(abs(float(v)) for v in vals)


def _past(g, x, h, c, d, n, an):
    """|analytic − FD_h| over the frozen line 3·(R + T) (R at ε = 2⁻⁵², T Richardson) → ratio"""
    a, m = _fd(g, x, h, c, d, n)
    b, _ = _fd(g, x, 2 * h, c, d, n)
    line = 3.0 * (EPS * sum(abs(ci) for ci in c) / d * m / h ** n + float(abs(a - b)) / 63.0)
    return float(abs(M.mpf(an) - a)) / line


def _rows(derivs, rho, t):
    p, dpr, dpt, cv = derivs(rho, t)
    fr = p / rho ** 2
    pm = lambda y: M.mpf(rho) ** 2 * M.diff(lambda r: fm(r, y), M.mpf(rho))   # noqa: E731
    return (("P", lambda x: fm(x, t), rho, 1e-3, C1, D1, 1, fr),
            ("f_ρρ", lambda x: fm(x, t), rho, 1e-2, C2, D2, 2, (dpr - 2.0 * rho * fr) / rho ** 2),
            ("∂P/∂T", pm, t, 1.0, C1, D1, 1, dpt),
            ("c_v", lambda y: fm(rho, y), t, 5.0, C2, D2, 2, -cv / t))


def _fields(derivs, rho, t):
    p, dpr, dpt, cv = derivs(rho, t)
    g = dpt / (rho * cv)
    return {"P": p, "k_t": rho * dpr, "dpdt_v": dpt, "c_v": cv, "gamma": g, "dtdp_s": g * t / (rho * dpr + dpt * g * t)}


def _spread(derivs, rho, t):
    vs = [_fields(derivs, rho + k * math.ulp(rho), t) for k in range(-3, 4)]
    return {q: (max(v[q] for v in vs) - min(v[q] for v in vs)) / abs(vs[3][q]) for q in vs[3]}


EVALUATORS = (("record route", EV.derivs), ("legacy ice_fr2015", lambda r, t: L.derivs(r, t)))


class AgainstFiftyDigits(unittest.TestCase):
    def test_every_derivative_under_the_frozen_line(self):
        for name, d in EVALUATORS:
            for rho, t in POINTS:
                for q, g, x, h, c, dd, n, an in _rows(d, rho, t):
                    with self.subTest(evaluator=name, field=q, rho=rho, t=t):
                        self.assertLessEqual(_past(g, x, h, c, dd, n, an), 1.0)

    def test_the_two_evaluators_are_bit_identical(self):
        """P3b for the derivatives themselves: the legacy module's arithmetic is the record route's"""
        for rho, t in POINTS:
            self.assertEqual(EV.derivs(rho, t), L.derivs(rho, t))


class LastBit(unittest.TestCase):
    def test_stable_under_three_ulp(self):
        for name, d in EVALUATORS:
            for rho, t in POINTS:
                for q, s in _spread(d, rho, t).items():
                    with self.subTest(evaluator=name, field=q, rho=rho, t=t):
                        self.assertLessEqual(s, 1e-12)

    def test_plant_old_central_difference_fails_each_field(self):
        """§5.4: the old FD, one field at a time, must break the 1e-12 line"""
        def old(rho, t):
            ht, hr = 1e-3 * max(1.0, t * 1e-3), 1e-6 * max(1.0, rho)
            pfd = lambda r, tt: r ** 2 * (EV.f(r + hr, tt) - EV.f(r - hr, tt)) / (2.0 * hr)   # noqa: E731
            return {"P": pfd(rho, t), "k_t": (pfd(rho + hr, t) - pfd(rho - hr, t)) / (2.0 * hr),
                    "dpdt_v": (pfd(rho, t + ht) - pfd(rho, t - ht)) / (2.0 * ht),
                    "c_v": -t * (EV.f(rho, t + ht) - 2.0 * EV.f(rho, t) + EV.f(rho, t - ht)) / ht ** 2}
        for k, own in (("P", "P"), ("k_t", "k_t"), ("dpdt_v", "dpdt_v"), ("c_v", "c_v")):
            def planted(rho, t, k=k):
                d = list(EV.derivs(rho, t))
                d[{"P": 0, "k_t": 1, "dpdt_v": 2, "c_v": 3}[k]] = old(rho, t)[k]
                return tuple(d)
            with self.subTest(plant=k):
                self.assertGreater(max(_spread(planted, rho, t)[own] for rho, t in POINTS), 1e-12)


if __name__ == "__main__":
    unittest.main()
