# 암석권 두께 법칙 시험 — 55 가 새 코드 밖에서 낸 값(A1), 연속성과 얇은·뜨거운 경우(A2), 독립 적분 대조, 출처 이음매
import math
import unittest
from unittest import mock

from scipy.integrate import quad

from solver import lid_thickness as lt

M_E, R_E, G = 5.972e24, 6.371e6, 6.6743e-11
EARTH = dict(r=R_E, g=9.82, t_top=293.0)
MARS = dict(r=0.5320 * R_E, g=G * 0.1074 * M_E / (0.5320 * R_E) ** 2, t_top=216.0)
VENUS = dict(r=6.0518e6, g=8.87, t_top=737.0)
MOON = dict(r=1.7374e6, g=1.62, t_top=250.0)


def top(b, t_p=1600.0, dt=None, **k):
    t_top = b["t_top"] if dt is None else t_p - dt
    return lt.RockTop(r=b["r"], g=b["g"], t_top=t_top, t_ad=t_p, t_pot=t_p, **k)


def km(b, t_p=1600.0, age=4.54, dt=None):
    return lt.stagnant(top(b, t_p, dt), age) / 1e3


class Numbers(unittest.TestCase):
    """A1: 55's own integral, 2026-12-22. It counts 1 Gyr as 10⁹ Julian years, 3.15576e16 s; the law takes mantle_budget's
    GYR_S, 3.156e16 s. The ages here are 55's in seconds, so the two integrate the same time (15 m on Mars otherwise)."""
    AGE = 4.54 * 3.15576e16 / lt.mb.GYR_S

    def test_three_planets(self):
        for b, want in ((EARTH, 461.806), (MARS, 551.954), (VENUS, 361.381)):
            self.assertAlmostEqual(km(b, age=self.AGE), want, delta=0.01)

    def test_thin(self):
        self.assertAlmostEqual(km(EARTH, 1880.0, age=self.AGE, dt=250.0), 21.606, delta=0.01)

    def test_steady(self):
        for b, want in ((EARTH, 584.0), (MARS, 1201.0), (VENUS, 387.0)):
            self.assertAlmostEqual(km(b, age=1e4), want, delta=2.0)

    def test_without_the_flux(self):
        for b, want in ((EARTH, 746.0), (MARS, 736.0)):
            self.assertAlmostEqual(lt.grown_shell(b["r"], 1600.0 - b["t_top"], 0.0, 4.54 * lt.mb.GYR_S) / 1e3, want, delta=1.0)

    def test_flat_limit(self):
        r, dt, flux, t = 1e12, 1300.0, 0.03, 4.5 * lt.mb.GYR_S
        d0 = lt.mb.K_W_M_K * dt / flux
        x = lt.grown_shell(r, dt, flux, t) / d0
        self.assertAlmostEqual((-x - math.log1p(-x)) / (2.0 * 1e-6 * t / d0 ** 2), 1.0, delta=1e-4)

    def test_mars_rigid_part(self):
        self.assertAlmostEqual(lt.rigid_part(top(MARS), km(MARS) * 1e3) / 1e3, 492.0, delta=1.0)

    def test_independent_quadrature(self):
        """The time a thickness takes, from scipy's integral of the registered form in x, returns the age."""
        for b, dt in ((EARTH, None), (MARS, None), (MOON, 1300.0), (EARTH, 300.0)):
            s = top(b, dt=dt)
            d = s.t_ad - s.t_top
            x0 = lt.mb.K_W_M_K * d / (lt.mb.f_man_w_m2(1600.0, 800.0, g=s.g) * s.r)
            x = lt.stagnant(s, 4.5) / s.r
            got = quad(lambda z: z * (0.5 - z / 3) * x0 / ((1 - z) * (x0 - z + z * z)), 0.0, x, epsabs=0.0, epsrel=1e-11)[0]
            self.assertAlmostEqual(got * s.r ** 2 / 1e-6 / (4.5 * lt.mb.GYR_S), 1.0, delta=1e-8)


class Continuity(unittest.TestCase):
    def test_mars_sweep(self):
        d = [km(MARS, 1400.0 + 2.0 * i) for i in range(201)]
        s = [a - b for a, b in zip(d, d[1:])]
        self.assertGreater(min(s), 0.0)
        for a, b, c in zip(s, s[1:], s[2:]):
            self.assertLessEqual(b, 1.5 * 0.5 * (a + c))

    def test_hot_and_thin(self):
        n = 0
        for b in (EARTH, MARS, VENUS, MOON):
            for i in range(41):
                t_p, last = 1400.0 + 20.0 * i, 0.0
                flux = lt.mb.f_man_w_m2(t_p, 0.5 * t_p, g=b["g"])
                for dt in (0.1, 1.0, 3.0, 10.0, 30.0, 100.0, 250.0, 500.0, 800.0, 1000.0, 1300.0):
                    d = lt.grown_shell(b["r"], dt, flux, 4.5 * lt.mb.GYR_S)
                    steady = lt._steady(flux * b["r"] / (lt.mb.K_W_M_K * dt))[0] * b["r"]
                    self.assertTrue(last < d <= steady, (b["r"], t_p, dt, last, d, steady))
                    last, n = d, n + 1
        self.assertEqual(n, 1804)

    def test_named_values(self):
        mars = dict(r=3.3895e6, g=3.72, t_top=216.0)           # the inputs these two figures were made with
        for b, dt, want, tol in ((EARTH, 300.0, 124.1, 0.1), (EARTH, 10.0, 4.06, 0.01), (mars, 300.0, 177.5, 0.1),
                                 (mars, 10.0, 5.62, 0.01)):
            self.assertAlmostEqual(km(b, age=4.54, dt=dt), want, delta=tol)

    def test_across_the_loss_of_the_steady_shell(self):
        """x₀ = 1/4, where the steady shell disappears: at a late age the thickness neither jumps nor falls with ΔT."""
        r, dt = 8.0e5, 1000.0
        for late in (0.3, 3.0):
            last = 0.0
            for e in (-1e-2, -1e-4, -1e-6, -1e-9, 0.0, 1e-9, 1e-6, 1e-4, 1e-2):
                flux = 4.0 * lt.mb.K_W_M_K * dt / r / (1.0 + e)
                x = lt.grown_shell(r, dt, flux, late * r * r / 1e-6) / r
                self.assertGreaterEqual(x, last - 1e-9, (late, e))
                last = x


class Source(unittest.TestCase):
    def test_evidence(self):
        got = lt.thickness("age_law", top(MARS))
        ev = got.evidence
        self.assertEqual((ev["age_gyr"], ev["age"], ev["other_regime"]), (4.5, "4.5 Gyr assumed", "mobile"))
        self.assertIn("stagnant assumed", ev["regime"])
        self.assertGreater(got.m, ev["rigid_m"])
        self.assertAlmostEqual(ev["other_regime_thickness_m"], lt.mobile(top(MARS)))
        moving = lt.thickness("age_law", top(MARS, regime="mobile", age_gyr=4.5))
        self.assertEqual((moving.m, moving.evidence["other_regime_thickness_m"]), (ev["other_regime_thickness_m"], got.m))
        self.assertNotIn("rigid_m", moving.evidence)
        self.assertEqual(lt.thickness("age_law", top(MARS, regime="episodic")).evidence["regime_read_as"], "stagnant")

    def test_mobile_is_nimmo_eq_34(self):
        s = top(EARTH, regime="mobile")
        self.assertAlmostEqual(lt.mobile(s), lt.mf.implied_flux(1600.0, s.g, s.r, t_s=293.0)["delta_t_m"], delta=1e-6)

    def test_no_contrast_no_lid(self):
        s = top(EARTH, dt=0.0)
        self.assertEqual((lt.stagnant(s, 4.5), lt.mobile(s)), (0.0, 0.0))

    def test_a_new_source_plugs_in(self):
        self.assertIn("history", lt.RESERVED)
        self.assertNotIn("history", lt.SOURCES)
        with mock.patch.object(lt, "SOURCES", {**lt.SOURCES, "fixed": lambda s: lt.Thickness(3.0e5)}):
            self.assertEqual(lt.thickness("fixed", top(EARTH)).m, 3.0e5)


if __name__ == "__main__":
    unittest.main()
