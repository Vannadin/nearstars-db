# 전도 덮개 시험 — 계수가 양 끝 온도를 맞추는지, 밀도를 어느 온도에서 읽는지, 단열선 출발, 고정점 수축, 거절 (등록 S6, r2 HOLD)
"""S6 acceptance of rewrite/phase1-a1-impl.frozen.md, rewritten after r2's S6 HOLD (audit-b9-s4fix-s6): each test
pins one piece of physics, and each names the wrong implementation it catches.

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_lid
"""
import inspect
import unittest
from unittest import mock

from solver import lid, rhs, legacy_materials as lm
from solver import stepper as st

M_E, R_E = 5.972e24, 6.371e6
T_S, T_POT, D = 293.0, 1600.0, 135e3
RS = rhs.r_scale_of(M_E, 5514.0)


class Toy:
    """ρ = ρ0 (1 − α (T − 1600)) and a constant adiabatic dT/dP = k. Records the T of every density read."""
    def __init__(self, rho0=3300.0, alpha=3e-5, k=1e-8):
        self.rho0, self.alpha, self.k = rho0, alpha, k
        self.reads = []

    def state(self, p, t, guess):
        self.reads.append((p, t))
        return (self.rho0 * (1.0 - self.alpha * (t - 1600.0)), self.k)

    def served_state(self, p, t):           # 2-38 note 1: a duck view answers the lid rule (one solid phase)
        return "solid"


def _lid(view, **kw):
    return lid.lid_pass(view, M_E, R_E, D, 0.0, T_S, T_POT, RS, **kw)


class Coefficients(unittest.TestCase):
    """Catches wrong coefficients (r2: a T(r_b) 178 K off T_b passed before)."""

    def test_profile_meets_both_ends(self):
        res = _lid(Toy())
        r_b = R_E - D
        self.assertAlmostEqual(res.a / R_E + res.b, T_S, delta=1e-9 * T_S)
        self.assertLess(abs(res.a / r_b + res.b - res.trail[-2]), 1e-9 * res.t_b)     # the T_b this pass used
        self.assertLess(abs(res.t_profile_base - (res.a / r_b + res.b)), 1e-8 * res.t_b)   # stepped = formula
        self.assertLess(abs(res.t_profile_base - res.t_b), 1e-8 * res.t_b)


class AdiabatStart(unittest.TestCase):
    """T_ad starts at T_pot at the surface and follows the adiabat on the lid's own P (R-LITHO-4): with a constant
    k, T_b = T_pot + k·P_b. Catches «T_ad started at T_s» (r2: Earth T_b 309 K passed before)."""

    def test_t_b_on_the_adiabat(self):
        toy = Toy()
        res = _lid(toy)
        self.assertLess(abs(res.t_b - (T_POT + toy.k * res.y[1])), 1e-8 * res.t_b)


class DensityTemperature(unittest.TestCase):
    """The lid's density is read at the conductive T = a/r + b, not at T_ad. Catches «density at T_ad»."""

    def test_reads_at_conductive_temperatures(self):
        toy = Toy()
        res = _lid(toy)
        lid_reads = [t for p, t in toy.reads if 0.0 < p < res.y[1]]
        self.assertTrue(any(t < T_POT - 500.0 for t in lid_reads))    # cold near the surface, far below T_pot
        self.assertTrue(all(T_S - 1e-6 <= t <= res.t_b + 1.0 or t >= T_POT for t in lid_reads))


class MassCap(unittest.TestCase):
    """Lid registration §2: with `m_cap` every pass ends at the law's radius or at that mass, whichever comes first, the
    profile takes r_b from where the pass before ended, and r_b converges together with T_b."""
    CAP, DEEP = 0.55 * M_E, 2.5e6

    def run_with(self, fn, seed):
        """(mass left past the cap, relative to M; |profile's T − T_ad| at the base), or None for a stop."""
        got = fn(Toy(alpha=6e-5), M_E, R_E, self.DEEP, 0.0, T_S, T_POT, RS, m_cap=self.CAP, t_b_seed=seed,
                 lid_iters=12, lid_t_tol=1e-7)                       # the solver's own tolerance; far seeds, so more turns
        if isinstance(got, st.Stop):
            return None
        self.assertTrue(got.capped)
        return (got.m - self.CAP) / M_E, abs(got.a / got.y[0] + got.b - got.t_b)

    def mutant(self, *edits):
        src = inspect.getsource(lid.lid_pass)
        for old, new in edits:
            self.assertEqual(src.count(old), 1, old)
            src = src.replace(old, new)
        ns = dict(lid.__dict__)
        exec(compile(src, "<mutant>", "exec"), ns)        # noqa: S102
        return ns["lid_pass"]

    SAME, TOP = 'r_new = res.y[0] if last["capped"] else r_law', "        trail, r_b = [t_b], r_law\n"

    def test_it_ends_at_the_mass_from_either_side(self):
        for fn in (lid.lid_pass, self.mutant((self.SAME, self.SAME))):         # and the identity copy
            for seed in (900.0, 4000.0):
                past, gap = self.run_with(fn, seed)
                self.assertLess(abs(past), 1e-12)
                self.assertLess(gap, 3e-7 * 2000.0)

    def test_not_reached_it_does_nothing(self):
        a, b = (_lid(Toy(), m_cap=c) for c in (None, 0.5 * M_E))
        self.assertEqual((a.y, a.m, b.capped), (b.y, b.m, False))

    def test_plant_the_radius_of_the_first_pass(self):
        fn = self.mutant((self.SAME, 'r_new = (res.y[0] if r_b == r_law else r_b) if last["capped"] else r_law'))
        got = self.run_with(fn, 4000.0)
        self.assertTrue(got is None or got[1] > 1e-2, got)

    def test_plant_the_end_radius_of_the_last_pass(self):
        """The base can then only move outward: from a cold start it stays too shallow."""
        fn = self.mutant((self.TOP, "        nonlocal r_law\n" + self.TOP), (self.SAME, "r_new = r_law = res.y[0]"))
        got = fn(Toy(alpha=6e-5), M_E, R_E, self.DEEP, 0.0, T_S, T_POT, RS, m_cap=self.CAP, t_b_seed=900.0,
                 lid_iters=12, lid_t_tol=1e-7)
        self.assertTrue(isinstance(got, st.Stop) or (got.m - self.CAP) / M_E > 1e-4, got)


class FixedPoint(unittest.TestCase):
    def test_t_sensitive_trail_contracts_over_two_or_more_steps(self):
        with mock.patch.object(lid, "weigh", lambda *a: None):            # from the hydrostatic guess: the weighed one is too good
            res = _lid(Toy(alpha=3e-5))
        d = [abs(b - a) for a, b in zip(res.trail, res.trail[1:])]
        self.assertGreaterEqual(len(d), 2)
        self.assertTrue(all(y < x for x, y in zip(d, d[1:])), d)

    def test_control_far_seed_reaches_the_same_t_b(self):
        """The fixed point corrects an offset seed (it is the map, not the seed, that sets T_b)."""
        ref = _lid(Toy())
        far = _lid(Toy(), t_b_seed=5000.0)
        self.assertEqual(far.trail[0], 5000.0)
        self.assertLess(abs(far.t_b - ref.t_b), 1e-8 * ref.t_b)

    def test_iteration_cap_is_named(self):
        res = _lid(Toy(), t_b_seed=5000.0, lid_iters=1)
        self.assertIsInstance(res, st.Stop)
        self.assertEqual(res.kind, "lid_unconverged")
        self.assertEqual(res.record["layer_id"], "lid")


class EarthLid(unittest.TestCase):
    def test_converges_on_earth_mantle_material(self):
        """Converges, but proves little about the fixed point: the engine silicate's solid density barely moves
        with T at these pressures (r2), so one iteration suffices; the toy tests above carry the physics."""
        mat = lm.interior._stack(0.325, 0.0, "fe_prem")[1][1]
        res = _lid(lm.LegacyView("silicate", mat, T_POT))
        self.assertIsInstance(res, lid.LidResult, getattr(res, "record", None))
        self.assertGreater(res.t_b, T_POT)


class InputRefusals(unittest.TestCase):
    """R-LITHO-6: a named stop, not an unnamed h_min or a TypeError."""

    def test_zero_depth(self):
        res = lid.lid_pass(Toy(), M_E, R_E, 0.0, 0.0, T_S, T_POT, RS)
        self.assertEqual((res.kind, res.record["field"]), ("lid_input", "depth"))

    def test_missing_surface_temperature(self):
        res = lid.lid_pass(Toy(), M_E, R_E, D, 0.0, None, T_POT, RS)
        self.assertEqual((res.kind, res.record["field"]), ("lid_input", "surface_temperature_k"))


if __name__ == "__main__":
    unittest.main()
