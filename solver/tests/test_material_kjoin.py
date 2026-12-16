# (c) 잇기 호출 1(h2o vii_x) 시험 — 등록 G1–G7: W* 계산, 경로 단조·양 끝 연속, 출처 읽는 자리, 심은 실패, T 방향 α, 내주는 α = B 의 α
"""python3 -m unittest solver/tests/test_material_kjoin.py   (seconds; the shipped h2o record, its vii_x k_join)

Registration: artifacts ea-alloy360 rewrite/record-shape-sweep/c-join-registration.frozen.md with post-freeze note 1
(ρ joined; α, c_P, (dT/dP)_S from French & Redmer 2015; G7). G5 (tool note 1's survey) is the artifacts side's."""
import math
import unittest
from unittest import mock

from solver import material_kjoin as mk
from solver import material_registry as mr
from solver import material_view as mv
from solver import stepper as st

GPA = 1e9


def _h2o():
    reg = mr.load()
    rec = reg.records["h2o"]
    ix = next(i for i, ph in enumerate(rec["phases"]) if ph["id"] == "vii_x")
    join = next(j for j in rec["phases"][ix]["joins_within"] if j["kind"] == "k_join")
    return rec, ix, join


REC, IX, JOIN = _h2o()
A, B = JOIN["between"]
T_HI_DERIVED = 716.0         # 2-24: W* and the bounds are those of 295–715 K; the record carries them to t_hi 1300 K
P_LO, W = JOIN["p_lo"] / GPA, JOIN["w_star"] / GPA
TS = [float(t) for t in range(int(JOIN["t_lo"]), int(JOIN["t_hi"]) + 1, 5)]


def view():
    return mv.RecordView(REC, 300.0)


def ln_src(v, sid, p_gpa, t):
    return math.log(v.source_density(IX, sid, p_gpa * GPA, t))


class G1(unittest.TestCase):
    def test_w_star_is_computed_and_the_record_carries_it(self):
        """G1: W*, the bounds and the T domain from the sources equal the record's (written by gen_h2o), and W* is
        23.25 GPa within the 0.25 GPa scan step (the registration's number)."""
        got, info = mk.derive(view(), IX, A, B, JOIN["p_lo"], t_hi=T_HI_DERIVED)
        for k in ("p_lo", "w_star", "k_lo", "k_hi", "t_lo"):
            self.assertEqual(got[k], JOIN[k], k)
        self.assertEqual((got["t_hi"], JOIN["t_hi"], JOIN["above_t_hi"]), (715.0, 1300.0, B))
        self.assertLessEqual(abs(W - 23.25), 0.25)
        self.assertEqual(max(info["w_per_t"].values()), W)


class G2(unittest.TestCase):
    def test_k_monotone_at_every_t(self):
        v = view()
        for t in TS:
            got = mk.theta(v, IX, JOIN, t)
            self.assertNotIsInstance(got, st.Stop, t)
            th, _KA, _KB, K1, K2, _br, _la = got
            ks = [(1 - th) * K1(W * i / 200) + th * K2(W * i / 200) for i in range(201)]
            self.assertTrue(all(b >= a for a, b in zip(ks, ks[1:])), t)

    def test_g2a_ends_continuous(self):
        """G2a: ln ρ within 1e-9 and K within 1e-3 relative at p_lo (against A's tangent) and p_hi (against B)."""
        v = view()
        for t in TS[::4]:
            lo = mk.ln_rho(v, IX, JOIN, P_LO * GPA, t)
            hi = mk.ln_rho(v, IX, JOIN, (P_LO + W) * GPA, t)
            self.assertAlmostEqual(lo, ln_src(v, A, P_LO, t), delta=1e-9)
            self.assertAlmostEqual(hi, ln_src(v, B, P_LO + W, t), delta=1e-9)
            th, KA, KB, K1, K2, _br, _la = mk.theta(v, IX, JOIN, t)
            self.assertLess(abs(((1 - th) * K1(0.0) + th * K2(0.0)) / KA - 1), 1e-3)
            self.assertLess(abs(((1 - th) * K1(W) + th * K2(W)) / KB - 1), 1e-3)

    def test_g2a_plant_theta_off_breaks_the_high_end(self):
        v = view()
        t = 400.0
        real = mk.theta(v, IX, JOIN, t)
        planted = (real[0] + 0.05,) + real[1:]
        with mock.patch.object(mk, "theta", lambda *a, **k: planted):
            hi = mk.ln_rho(v, IX, JOIN, (P_LO + W) * GPA, t)
        self.assertGreater(abs(hi - ln_src(v, B, P_LO + W, t)), 1e-6)


class G3(unittest.TestCase):
    def test_a_is_read_only_at_p_lo(self):
        """G3: the join reads A only at p_lo and its tangent step. Above today's taper zone nothing else reads A; inside
        the zone today's taper α reads A as today (PFN2), so the spy runs above the zone."""
        v = view()
        seen = []
        real = v.source_density

        def spy(pi, sid, p, t):
            seen.append((sid, round(p / GPA, 6)))
            return real(pi, sid, p, t)
        with mock.patch.object(v, "source_density", spy):
            for p in (16.0, 20.0, 30.0):
                v.state(p * GPA, 400.0)
        a_ps = {p for sid, p in seen if sid == A}
        self.assertTrue(a_ps <= {round(P_LO, 6), round(P_LO - mk.DP_TANGENT_A, 6)}, a_ps)


class G4(unittest.TestCase):
    """the §3 plants: the just-infeasible width, the rise outside the bounds, and the bound mutants."""

    def test_just_infeasible_width_refuses(self):
        v = view()
        _j, info = mk.derive(v, IX, A, B, JOIN["p_lo"], t_hi=T_HI_DERIVED)
        t, w = max(info["w_per_t"].items(), key=lambda x: x[1])
        ok, why, _ = mk.row_check(v, IX, A, B, P_LO, w - 0.25, t, 0.5, 2.0)
        self.assertFalse(ok, f"{t} {w}")

    def test_bound_mutants_refuse(self):
        v = view()
        for k, f in (("k_lo", 3.0), ("k_hi", 0.4)):
            j = {**JOIN, k: JOIN[k] * f}
            if j["k_lo"] >= j["k_hi"]:
                j = {**JOIN, k: JOIN[k] * (1.5 if k == "k_lo" else 0.7)}
            bad = [t for t in TS if isinstance(mk.theta(v, IX, j, t), st.Stop)]
            self.assertTrue(bad, k)

    def test_outside_the_t_domain_refuses(self):
        v = view()
        self.assertIsInstance(mk.theta(v, IX, JOIN, JOIN["t_hi"] + 5.0, 20e9), st.Stop)


class AboveTHi(unittest.TestCase):
    """2-24 S2: above t_hi the window reads the declared second source alone; without the key it refuses."""
    P, T = 33.0e9, 1340.0                      # inside the window, on the ice side of the melting line

    def test_the_second_source_answers_alone(self):
        v = view()
        rho, dtdp, _n = v.state(self.P, self.T)
        self.assertEqual(rho, v.source_density(IX, B, self.P, self.T))
        self.assertGreater(dtdp, 0.0)
        lo, hi = v.state(self.P, 1300.0), v.state(self.P, math.nextafter(1300.0, 2000.0))
        self.assertLessEqual(abs(hi[0] / lo[0] - 1.0), 1e-3)

    def test_without_the_key_it_refuses(self):
        rec = mv.thaw_plain(REC)
        j = next(x for x in rec["phases"][IX]["joins_within"] if x["kind"] == "k_join")
        j.pop("above_t_hi")
        self.assertIsInstance(mv.RecordView(rec, 300.0).state(self.P, self.T), st.Stop)


class G6(unittest.TestCase):
    def test_alpha_of_the_construction(self):
        """G6 (the construction's T regularity, PFN1 §2): α_join > 0 and its change per 2 K within 2 × B's own."""
        v = view()
        for p in (P_LO + 0.25 * W, P_LO + 0.5 * W, P_LO + 0.75 * W):
            prev = prev_b = None
            jump = jump_b = 0.0
            for t in [300.0 + 2 * k for k in range(int((JOIN["t_hi"] - 302) / 2))]:
                if v.phase_read(p * GPA, t) != "vii_x":
                    prev = prev_b = None
                    continue
                a = -(mk.ln_rho(v, IX, JOIN, p * GPA, t + 0.5) - mk.ln_rho(v, IX, JOIN, p * GPA, t - 0.5))
                b = -(ln_src(v, B, p, t + 0.5) - ln_src(v, B, p, t - 0.5))
                self.assertGreater(a, 0.0, (p, t))
                if prev is not None:
                    jump, jump_b = max(jump, abs(a - prev) / prev), max(jump_b, abs(b - prev_b) / prev_b)
                prev, prev_b = a, b
            self.assertLessEqual(jump, 2.0 * jump_b, p)


def g7_worst(v):
    """G7 as PFN2 restates it: the served α (from the served (dT/dP)_S, ρ and B's c_P) against today's taper α in
    the taper zone and B's above it; worst relative over the grid"""
    from solver import material_joins as mj
    taper = next(j for j in REC["phases"][IX]["joins_within"] if j["kind"] == "taper")
    zone_hi = mj.taper_zone(taper, None)[1]
    worst = (0.0, None)
    for t in [JOIN["t_lo"] + 5 * k for k in range(85)]:        # PFN1 ed. 2's grid: 85 T × 41 P (55 H1)
        for i in range(41):
            p = (P_LO + W * i / 40) * GPA
            if v.phase_read(p, t) != "vii_x":
                continue
            got = v.state(p, t)
            if isinstance(got, st.Stop):
                continue
            rho, dtdp = got[0], got[1]
            cp = mj.source_cp(v, IX, B, p, t)
            served = dtdp * rho * cp / t
            if p <= zone_hi:
                rt, dt, _n = mj.taper_state(v, IX, taper, p, t)
                ab = dt * rt * cp / t
            else:
                ab = -(math.log(v.source_density(IX, B, p, t + 0.5)) - math.log(v.source_density(IX, B, p, t - 0.5)))
            r = abs(served / ab - 1)
            if r > worst[0]:
                worst = (r, (p / GPA, t))
    return worst


class G7(unittest.TestCase):
    def test_served_alpha_is_todays_taper_then_bs(self):
        r, at = g7_worst(view())
        self.assertLess(r, 1e-12, at)

    def test_plant_the_joins_own_alpha_is_red(self):
        """PFN1's plant: serve −∂ln ρ_join/∂T instead of B's α → G7 red at the worst point (17.67 GPa, 295 K: 57 %)."""
        real = mk.state

        def planted(v, pi, join, p, t, cache=None, taper=None):
            rho, dtdp, note = real(v, pi, join, p, t, cache, taper)
            lo_t, hi_t = max(t - 0.5, float(join["t_lo"])), min(t + 0.5, float(join["t_hi"]))   # one-sided at the edges
            aj = -(mk.ln_rho(v, pi, join, p, hi_t, cache) - mk.ln_rho(v, pi, join, p, lo_t, cache)) / (hi_t - lo_t)
            return rho, aj * t / (rho * note["c_p"]), note
        with mock.patch.object(mk, "state", planted):
            r, at = g7_worst(view())
        print(f"\nG7 plant (join's own α): worst {r:.1%} at {at[0]:.4f} GPa, {at[1]:g} K")
        self.assertGreater(r, 0.3, at)


    def test_plant_bs_alpha_in_the_zone_is_red_in_the_zone(self):
        """G3/G7 inside the zone (55 rule-3): serve B's α in the taper zone too (taper ignored) → G7 red there."""
        real = mk.state

        def planted(v, pi, join, p, t, cache=None, taper=None):
            return real(v, pi, join, p, t, cache, None)
        with mock.patch.object(mk, "state", planted):
            r, at = g7_worst(view())
        print(f"\nzone plant (B's α in the zone): worst {r:.1%} at {at[0]:.4f} GPa, {at[1]:g} K")
        self.assertGreater(r, 0.3, at)
        self.assertLessEqual(at[0], 1.5 * P_LO + 1e-9, at)


class Outside(unittest.TestCase):
    def test_outside_the_window_reads_as_before(self):
        """Below p_lo and above p_lo + W* the taper answers as today: the k_join removed gives the same bytes."""
        v, v0 = view(), view()
        v0._k_join = lambda ph: None                        # the same record read with the k_join route off
        for p in (5.0, 9.0, 10.0, 34.0, 50.0):
            for t in (300.0, 400.0, 600.0):
                a, b = v.state(p * GPA, t), v0.state(p * GPA, t)
                if isinstance(a, st.Stop) or isinstance(b, st.Stop):
                    self.assertEqual(type(a), type(b), (p, t))
                    continue
                self.assertEqual(a[:2], b[:2], (p, t))


class A3MachineDifference(unittest.TestCase):
    """2-14 A3 (PC block A): k_lo was 1.4e-6 apart between the Mac and the PC, because K′_B differenced a density
    inverted on a central-difference P. The generator now reads B on the analytic P (material_kjoin._ln_exact)."""

    def test_dfdrho_against_a_sixth_order_difference_of_f(self):
        """The analytic ∂f/∂ρ is the physics, not a copy: against a 6th-order central difference of f (h 1e-3 g/cm³,
        truncation ~h⁶) over ρ 1.6–5.7 g/cm³ × 4 T. Measured max 1.8e-11; the line 1e-10 is that with a margin of 5."""
        ev = view().source_engine(IX, B).ev
        worst = 0.0
        for k in range(83):
            rho = 1.6 + 0.05 * k
            for t in (300.0, 700.0, 1200.0, 1600.0):
                h = 1e-3
                fd = (-ev.f(rho - 3 * h, t) + 9 * ev.f(rho - 2 * h, t) - 45 * ev.f(rho - h, t)
                      + 45 * ev.f(rho + h, t) - 9 * ev.f(rho + 2 * h, t) + ev.f(rho + 3 * h, t)) / (60 * h)
                worst = max(worst, abs(ev._dfdrho(rho, t) / fd - 1.0))
        self.assertLess(worst, 1e-10)

    def test_k_lo_survives_last_bit_noise(self):
        """The machine difference simulated on one machine: ±4 ulp of noise on f and on ∂f/∂ρ (seeded) leaves the
        derived k_lo within 1e-9 of the record's. Control: with the generator's B read switched back to the served
        read and the served _p put back to its pre-2-25 central difference, the same noise moves k_lo past 1e-9 (the A3 defect, measured ~2.6e-6)."""
        import random

        def noisy(seed):
            F, D = mv.FrenchRedmer2015.f, mv.FrenchRedmer2015._dfdrho

            def nz(v, key):
                return v + random.Random(hash((key, seed))).randint(-4, 4) * math.ulp(v)
            return (mock.patch.object(mv.FrenchRedmer2015, "f", lambda s, r, t: nz(F(s, r, t), (r, t, 0))),
                    mock.patch.object(mv.FrenchRedmer2015, "_dfdrho", lambda s, r, t: nz(D(s, r, t), (r, t, 1))))
        for seed in (1, 2):
            pf, pd = noisy(seed)
            with pf, pd:
                got, _ = mk.derive(view(), IX, A, B, JOIN["p_lo"], t_hi=T_HI_DERIVED)
            self.assertLessEqual(abs(got["k_lo"] / JOIN["k_lo"] - 1.0), 1e-9, seed)
        def old_fd_p(s, rho, t):                            # the pre-2-25 served _p, put back explicitly (55 H1 on 1687c321)
            h = 1e-6 * max(1.0, rho)
            return rho ** 2 * (s.f(rho + h, t) - s.f(rho - h, t)) / (2.0 * h)
        pf, pd = noisy(1)
        with pf, pd, mock.patch.object(mk, "_ln_exact", mk._ln), \
                mock.patch.object(mv.FrenchRedmer2015, "_p", old_fd_p):
            got, _ = mk.derive(view(), IX, A, B, JOIN["p_lo"], t_hi=T_HI_DERIVED)
        self.assertGreater(abs(got["k_lo"] / JOIN["k_lo"] - 1.0), 1e-9)

    def test_no_silent_fallback_to_the_served_read(self):
        """55 H1 on c21a7bb0: a B without an analytic ∂f/∂ρ, or a P outside its bracket, makes derive refuse (a
        ValueError naming it). It never falls back to the central-difference read that split k_lo between machines."""
        d = mv.FrenchRedmer2015._dfdrho
        del mv.FrenchRedmer2015._dfdrho                       # a B whose potential has no analytic ∂f/∂ρ
        try:
            with self.assertRaisesRegex(ValueError, "analytic ∂f/∂ρ"):
                mk.derive(view(), IX, A, B, JOIN["p_lo"], t_hi=T_HI_DERIVED)
        finally:
            mv.FrenchRedmer2015._dfdrho = d
        v = view()
        with self.assertRaisesRegex(ValueError, "outside the analytic-P bracket"):
            mk._ln_exact(v, IX, B, 1e4, 500.0)


if __name__ == "__main__":
    unittest.main()
