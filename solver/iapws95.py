# 물의 IAPWS-95 공식(R6-95(2018)) 평가기 — 0.1 GPa 아래·500 K 위의 뜨거운 얕은 물, 끓는 압력 표와 그 아래 거절 (설계 노트 9, 보드 2-34)
"""IAPWS-95 (IAPWS R6-95(2018); Wagner & Pruss 2002) as an evaluator (phase-2 design note 9; board 2-34).

The dimensionless Helmholtz energy φ(δ, τ) = φ°(δ, τ) + φʳ(δ, τ), δ = ρ/ρ_c, τ = T_c/T (release Eqs. (4)–(6)), with
its first and second derivatives in closed form (the release's Tables 4 and 5). Every coefficient comes from the record
(params), which gen_h2o writes by machine from Brown 2018's IAPWS95.m; R, T_c and ρ_c are the release's. Properties
(release Table 3): p = ρRT(1 + δφʳ_δ), s/R = τ(φ°_τ + φʳ_τ) − φ° − φʳ, c_v/R = −τ²(φ°_ττ + φʳ_ττ),
c_P/R = c_v/R + (1 + δφʳ_δ − δτφʳ_δτ)²/(1 + 2δφʳ_δ + δ²φʳ_δδ), g/(RT) = 1 + φ° + φʳ + δφʳ_δ.

ρ at (P, T) is found on the liquid branch only, by a bracketed Newton solve on p(ρ). Below T_c the branch starts at
the saturated liquid ρ′(T) and the state must lie at or above the saturation pressure p_σ(T): both are tables baked by
the generator from the formula's own equal-P, equal-G solve (note 9 item 4), read as a cubic in 1/T (ln p_σ) and in T
(ρ′). A state below p_σ is refused by name, as is one past the validated 1273 K and one inside the release's
unphysical critical box (T_c to T_c + 5 K, ρ within 0.5 % of ρ_c; R6-95 §6, p. 5). A refusal is a ValueError, which
the view turns into a named Stop."""
from __future__ import annotations

import bisect
import math
from collections.abc import Mapping

import numpy as np

CRIT_DT = 5.0           # K: the release's unphysical box runs from T_c to T_c + 5 K (R6-95(2018) p. 5)
CRIT_DRHO = 0.005       # its half-width in ρ/ρ_c


def _cubic_through(x, y):
    """The C² natural cubic through (x, y), as (x, y, second derivatives); x increasing."""
    n = len(x)
    h = [x[i + 1] - x[i] for i in range(n - 1)]
    a = np.zeros((n, n))
    b = np.zeros(n)
    a[0, 0] = a[-1, -1] = 1.0
    for i in range(1, n - 1):
        a[i, i - 1], a[i, i], a[i, i + 1] = h[i - 1], 2.0 * (h[i - 1] + h[i]), h[i]
        b[i] = 6.0 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])
    return list(x), list(y), np.linalg.solve(a, b).tolist()


def _cubic_at(c, v):
    x, y, m = c
    i = min(max(bisect.bisect_right(x, v) - 1, 0), len(x) - 2)
    h = x[i + 1] - x[i]
    a, b = (x[i + 1] - v) / h, (v - x[i]) / h
    return a * y[i] + b * y[i + 1] + ((a ** 3 - a) * m[i] + (b ** 3 - b) * m[i + 1]) * h * h / 6.0


class Iapws95:
    """The formula from the record's params and arrays (material_registry.EVALUATOR_PARAMS / EVALUATOR_ARRAYS["iapws95"])."""

    def __init__(self, params):
        from solver import material_registry as mr
        names = mr.EVALUATOR_PARAMS["iapws95"] + mr.EVALUATOR_ARRAYS["iapws95"]
        missing = [k for k in names if k not in params]
        if missing:
            raise ValueError(f"iapws95 needs params and arrays {missing}")
        p = {k: params[k] for k in names}
        num = (lambda k: float(p[k]["value"]) if isinstance(p[k], Mapping) else float(p[k]))
        arr = (lambda k: np.array([float(x) for x in p[k]]))
        self.r, self.t_c, self.rho_c, self.t_max = num("r"), num("t_c"), num("rho_c"), num("t_max")
        self.n, self.d, self.t, self.c = arr("n"), arr("d"), arr("t"), arr("c")
        self.gn, self.gd, self.gt = arr("gauss_n"), arr("gauss_d"), arr("gauss_t")
        self.ga, self.gb, self.gg, self.ge = arr("gauss_alpha"), arr("gauss_beta"), arr("gauss_gamma"), arr("gauss_eps")
        self.na = [tuple(float(p[k][i]) for k in ("na_n", "na_a", "na_b", "na_bb", "na_c", "na_d", "na_aa", "na_beta"))
                   for i in range(len(p["na_n"]))]
        self.n0, self.g0 = [float(x) for x in p["n0"]], [float(x) for x in p["gamma0"]]
        ts = [float(x) for x in p["sat_t"]]
        self.t_tp = num("t_triple")                       # the table starts below it, so its end condition stays out of use
        self._lnp = _cubic_through([1.0 / x for x in reversed(ts)], [float(x) for x in reversed(p["sat_lnp"])])
        self._rho_l = _cubic_through(ts, [float(x) for x in p["sat_rho_liquid"]])

    # φ and its derivatives ───────────────────────────────────────────────────────────────────────────────────────
    def phi_r(self, dl, tau):
        """(φʳ, φʳ_δ, φʳ_δδ, φʳ_τ, φʳ_ττ, φʳ_δτ) at (δ, τ): release Table 5."""
        n, d, t, c = self.n, self.d, self.t, self.c
        dc = np.where(c > 0, dl ** c, 0.0)
        e = np.where(c > 0, np.exp(-dc), 1.0)
        base = n * dl ** d * tau ** t * e
        k1 = d - c * dc                                   # δ·∂/∂δ of ln(term), the exponential terms included
        f = base.sum()
        fd = (base * k1).sum() / dl
        fdd = (base * (k1 * (k1 - 1.0) - c * c * dc)).sum() / dl ** 2
        ft = (base * t).sum() / tau
        ftt = (base * t * (t - 1.0)).sum() / tau ** 2
        fdt = (base * k1 * t).sum() / (dl * tau)
        # Gaussian bell terms 52–54
        gx = self.gn * dl ** self.gd * tau ** self.gt * np.exp(-self.ga * (dl - self.ge) ** 2 - self.gb * (tau - self.gg) ** 2)
        ud = self.gd / dl - 2.0 * self.ga * (dl - self.ge)
        ut = self.gt / tau - 2.0 * self.gb * (tau - self.gg)
        f += gx.sum()
        fd += (gx * ud).sum()
        fdd += (gx * (ud * ud - self.gd / dl ** 2 - 2.0 * self.ga)).sum()
        ft += (gx * ut).sum()
        ftt += (gx * (ut * ut - self.gt / tau ** 2 - 2.0 * self.gb)).sum()
        fdt += (gx * ud * ut).sum()
        # non-analytic terms 55–56 (release Table 5, the Δ^b and ψ derivatives)
        for nn, a, b, bb, cc, dd, aa, beta in self.na:
            q = (dl - 1.0) ** 2
            psi = math.exp(-cc * q - dd * (tau - 1.0) ** 2)
            psi_d = -2.0 * cc * (dl - 1.0) * psi
            psi_dd = (2.0 * cc * q - 1.0) * 2.0 * cc * psi
            psi_t = -2.0 * dd * (tau - 1.0) * psi
            psi_tt = (2.0 * dd * (tau - 1.0) ** 2 - 1.0) * 2.0 * dd * psi
            psi_dt = 4.0 * cc * dd * (dl - 1.0) * (tau - 1.0) * psi
            if q == 0.0:
                q = 1e-300                                # the release's terms are finite at δ = 1; their limit
            theta = (1.0 - tau) + aa * q ** (1.0 / (2.0 * beta))
            big = theta * theta + bb * q ** a
            dm1 = dl - 1.0
            inner = aa * theta * 2.0 / beta * q ** (1.0 / (2.0 * beta) - 1.0) + 2.0 * bb * a * q ** (a - 1.0)
            big_d = dm1 * inner                            # Δ_δ = (δ − 1)·inner, so Δ_δ/(δ − 1) = inner, finite at δ = 1
            big_dd = (inner + dm1 ** 2 * (4.0 * bb * a * (a - 1.0) * q ** (a - 2.0)
                      + 2.0 * aa * aa * (1.0 / beta) ** 2 * (q ** (1.0 / (2.0 * beta) - 1.0)) ** 2
                      + aa * theta * 4.0 / beta * (1.0 / (2.0 * beta) - 1.0) * q ** (1.0 / (2.0 * beta) - 2.0)))
            db = big ** b
            db_d = b * big ** (b - 1.0) * big_d
            db_dd = b * (big ** (b - 1.0) * big_dd + (b - 1.0) * big ** (b - 2.0) * big_d ** 2)
            db_t = -2.0 * theta * b * big ** (b - 1.0)
            db_tt = 2.0 * b * big ** (b - 1.0) + 4.0 * theta * theta * b * (b - 1.0) * big ** (b - 2.0)
            db_dt = -aa * b * 2.0 / beta * big ** (b - 1.0) * dm1 * q ** (1.0 / (2.0 * beta) - 1.0) \
                - 2.0 * theta * b * (b - 1.0) * big ** (b - 2.0) * big_d
            f += nn * db * dl * psi
            fd += nn * (db * (psi + dl * psi_d) + db_d * dl * psi)
            fdd += nn * (db * (2.0 * psi_d + dl * psi_dd) + 2.0 * db_d * (psi + dl * psi_d) + db_dd * dl * psi)
            ft += nn * dl * (db_t * psi + db * psi_t)
            ftt += nn * dl * (db_tt * psi + 2.0 * db_t * psi_t + db * psi_tt)
            fdt += nn * (db * (psi_t + dl * psi_dt) + dl * db_d * psi_t + db_t * (psi + dl * psi_d) + db_dt * dl * psi)
        return float(f), float(fd), float(fdd), float(ft), float(ftt), float(fdt)

    def phi_0(self, dl, tau):
        """(φ°, φ°_τ, φ°_ττ): release Table 4 (φ°_δ = 1/δ, φ°_δδ = −1/δ², φ°_δτ = 0 enter the properties as 1)."""
        n, g = self.n0, self.g0
        f = math.log(dl) + n[0] + n[1] * tau + n[2] * math.log(tau)
        ft = n[1] + n[2] / tau
        ftt = -n[2] / tau ** 2
        for a, gi in zip(n[3:], g):
            e = math.exp(-gi * tau)
            f += a * math.log(1.0 - e)
            ft += a * gi * (1.0 / (1.0 - e) - 1.0)
            ftt -= a * gi * gi * e / (1.0 - e) ** 2
        return f, ft, ftt

    def at_rho(self, rho, t):
        """Every property at (ρ, T): release Table 3. Units SI (Pa, J/kg/K)."""
        dl, tau = rho / self.rho_c, self.t_c / t
        f, fd, fdd, ft, ftt, fdt = self.phi_r(dl, tau)
        f0, f0t, f0tt = self.phi_0(dl, tau)
        a = 1.0 + dl * fd
        b = 1.0 + 2.0 * dl * fd + dl * dl * fdd
        c = 1.0 + dl * fd - dl * tau * fdt
        cv = -tau * tau * (f0tt + ftt) * self.r
        cp = cv + self.r * c * c / b
        kt = rho * self.r * t * b
        alpha = c / (t * b)
        return {"p": rho * self.r * t * a, "rho": rho, "s": self.r * (tau * (f0t + ft) - f0 - f), "c_v": cv, "c_p": cp,
                "alpha": alpha, "k_t": kt, "g": self.r * t * (1.0 + f0 + f + dl * fd), "dpdr": self.r * t * b}

    # saturation and the liquid branch ────────────────────────────────────────────────────────────────────────────
    def p_sigma(self, t):
        """The saturation pressure from the record's table (cubic ln p_σ in 1/T); T_t ≤ T ≤ T_c."""
        return math.exp(_cubic_at(self._lnp, 1.0 / t))

    def rho_liquid_sat(self, t):
        return _cubic_at(self._rho_l, t)

    def state(self, p, t):
        """The liquid (or supercritical) state at (P, T); a ValueError names the refusal."""
        if not t <= self.t_max:
            raise ValueError(f"water at {t:.2f} K: past IAPWS-95's validated range ({self.t_max:g} K below 0.1 GPa; "
                             "R6-95(2018) §5)")
        if t < self.t_c:
            if t < self.t_tp:
                raise ValueError(f"water at {t:.2f} K: below the triple point, no liquid saturation line")
            ps = self.p_sigma(t)
            if p < ps:
                raise ValueError(f"water below its boiling pressure at this T (IAPWS-95): {p:.6g} Pa < p_σ "
                                 f"{ps:.6g} Pa at {t:.3f} K; the vapour is not served")
            lo = self.rho_liquid_sat(t) * (1.0 - 1e-6)
            while self.at_rho(lo, t)["p"] > p:              # the table's ρ′ is a cubic; step down onto the branch
                lo *= 1.0 - 1e-5
        else:
            lo = 1e-6
        hi = 1400.0
        if self.at_rho(hi, t)["p"] < p:
            raise ValueError(f"water at {p:.6g} Pa, {t:.2f} K: above the solve's density bracket")
        r = lo if t < self.t_c else min(max(p / (self.r * t), lo), hi)
        for _ in range(200):
            o = self.at_rho(r, t)
            err = o["p"] - p
            if err > 0.0:
                hi = min(hi, r)
            else:
                lo = max(lo, r)
            step = -err / o["dpdr"] if o["dpdr"] > 0.0 else math.inf
            nr = r + step
            if not lo < nr < hi:
                nr = 0.5 * (lo + hi)
            if abs(nr - r) <= 1e-13 * r:
                r = nr
                break
            r = nr
        o = self.at_rho(r, t)
        if self.t_c <= t <= self.t_c + CRIT_DT and abs(r / self.rho_c - 1.0) <= CRIT_DRHO:
            raise ValueError(f"water at {p:.6g} Pa, {t:.3f} K (ρ {r:.2f} kg/m³): inside IAPWS-95's unphysical critical "
                             "box, T_c to T_c + 5 K with ρ within 0.5 % of ρ_c (R6-95(2018) p. 5)")
        return o

    def at(self, p, t) -> dict:
        """The evaluator face (material_view._EvaluatorPhase)."""
        o = self.state(p, t)
        dpdt = o["alpha"] * o["k_t"]
        return {"density": o["rho"], "alpha": o["alpha"], "c_p": o["c_p"], "k_t": o["k_t"], "dpdt_v": dpdt,
                "c_v": o["c_v"], "gruneisen": dpdt / (o["rho"] * o["c_v"]), "g": o["g"], "s": o["s"]}
