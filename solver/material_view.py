# 물질 기록 뷰 — 기록 하나를 솔버 규약(state · dtdp · seams · transitions)으로; 창 밖은 선언된 거절 또는 띠 Note (phase-2 등록 P3)
"""The view of one material record (rewrite/phase2-impl.frozen.md P3; design §I, D-M2; impl notes 1, 4).

`RecordView(record, t_pot)` answers what `LegacyView` answers, from the record's data alone:
- `density(p, t)`, `dtdp(p, t)`, `state(p, t) → (ρ, (dT/dP)_ad, notes) | Stop`, `porosity(p)`;
- `seams()` (phase windows, thermal-set seams, source seams) and `transitions()` (declared boundaries);
- out of a window: the edge's declared refusal as a Stop, or the value with a band Note — never a bare value.

The numerics follow the legacy path the record migrates (engine at 097a8aa3), so that impl P5's stage (a) can hold
within T1: the cold curves are Seager+ 2007 eqs (4)/(5) (2007ApJ...669.1279S p.1281), the density is the same Newton
inversion, K_T the same stencil difference, the reference adiabat the same PCHIP. Each is noted where it is written.

Forms built here: bm2, bme3, vinet. Not yet: table, library (P3 later steps); bme4 is not built (impl P3).
Evaluators: dorogokupets2017_liquid_fe (Sci. Rep. 7, 41863, eqs (1), (2), (9)–(17)), read from the record's params.
"""
from __future__ import annotations

import copy
import functools
import math
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from solver import liquid_join as lj
from solver import iapws95 as _iapws95
from solver import material_checks as mc
from solver import material_library as ml
from solver import material_registry as mr
from solver import stepper as st
from solver.result import RANGE_LEVELS, check_in, freeze

#: range-flag §1.2: the level a note's site sets (a constant at the site; result.RANGE_LEVELS)
IN_DATA, DECLARED_EXTENSION = "in_data", "declared_extension"
from solver import signs as sg                 # NaN is never a sign (pc/ea-f13b/nanbisect/plan.md)

R_GAS = 8.314462618          # J/(mol·K), the value legacy fe_liquid uses (a formula input, not a read source)


def thaw_plain(x):
    """Plain dicts and lists from a record that may be frozen (mappingproxy / tuple) or plain."""
    if isinstance(x, Mapping):
        return {k: thaw_plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [thaw_plain(v) for v in x]
    return x


def _v(c) -> float:
    return float(c["value"])


def simon_p(br, t):
    """One Simon–Glatzel branch: P = p0 + a·((T/t0)^c − 1) [Pa]."""
    return _v(br["p0"]) + _v(br["a"]) * ((t / _v(br["t0"])) ** _v(br["c"]) - 1.0)


def t_of_p_lnsqrt(curve, p) -> float:
    """T_b(P) [K] = x1 + x2·P + x3·ln P + x4·√P with P in Pa (AQUA 2020 eq. (22))."""
    return (_v(curve["x1"]) + _v(curve["x2"]) * p + _v(curve["x3"]) * math.log(p) + _v(curve["x4"]) * math.sqrt(p))


@dataclass(frozen=True)
class RecordRefusal:
    """A declared refusal from a record's edge (D-M2): which record, where, and the registry id it declared."""
    material_id: str
    p: float
    t: float
    refusal: str
    why: str


@dataclass(frozen=True)
class DeclaredNote:
    """A note a record declares for a region of a phase (e.g. a source's own caveat), riding with every answer there."""
    material_id: str
    phase: str
    text: str
    range: str | None = None          # range-flag §1.2: set by the site; None reads as «unplaced» (§1.5)

    def __post_init__(self):
        if self.range is not None:
            check_in("DeclaredNote.range", self.range, RANGE_LEVELS)


#: board 2-80: the one text of the note an accepted node gets when its rest P − P_th is ≤ 0 (material_notes)
EXPANSION_NOTE = ("density read below the reference density: the thermal pressure is at or above the total, so the cold curve "
                  "is followed on its expansion side (grade judgment: the fits' sources do not speak of this side)")

CLAMP_NOTE = "values read at P = {pe:.6g} Pa, not the asked P: {why} (review 2 M-C1a-04)"


@dataclass(frozen=True)
class BandNote:
    """A declared band surfaced with a value (design §I): it never changes the value."""
    material_id: str
    edge: str
    form: str
    error: float | None
    method: str | None
    grade: str
    origin: str
    dtdp_error: float | None = None       # a blend's relative error on (dT/dP)_S from c_P's Maxwell residual (A4 item 3)
    dtdp_origin: str | None = None
    c_p_error: float | None = None        # a relative error on c_P (registration reg-interp-term §4, shared with §7.4)
    c_p_origin: str | None = None
    #: (ρ, dT/dP, c_P): the absolute denominators the relative terms are taken against, so term × scale is the
    #: absolute band (a per-cell term relative to max(|v|, F_f), §1); None: each term is relative to the read's |value|
    scale: tuple | None = None
    range: str | None = None          # range-flag §1.2: set by the site; None reads as «unplaced» (§1.5)

    def __post_init__(self):
        if self.range is not None:
            check_in("BandNote.range", self.range, RANGE_LEVELS)


# ── PCHIP in ln P: the same algorithm as legacy smooth_table at 097a8aa3 (Fritsch–Carlson) ────────────────────────────
def _end_slope(h0, h1, d0, d1):
    s = ((2.0 * h0 + h1) * d0 - h0 * d1) / (h0 + h1)
    if s * d0 <= 0.0:
        return 0.0
    if d0 * d1 < 0.0 and abs(s) > 3.0 * abs(d0):
        return 3.0 * d0
    return s


def _inner_slope(h0, h1, d0, d1):
    if d0 * d1 <= 0.0:
        return 0.0
    w1, w2 = 2.0 * h1 + h0, h1 + 2.0 * h0
    return (w1 + w2) / (w1 / d0 + w2 / d1)


def _pchip(x, xs, ys):
    """Inside the table: monotone cubic Hermite; outside: straight along the end PCHIP slope (C¹)."""
    n = len(xs)
    if x <= xs[0]:
        return ys[0] + _edge_slope(xs, ys, False) * (x - xs[0])
    if x >= xs[-1]:
        return ys[-1] + _edge_slope(xs, ys, True) * (x - xs[-1])
    lo, hi = 0, n - 1
    while hi - lo > 1:                                   # bisect: xs[lo] <= x < xs[hi]
        mid = (lo + hi) // 2
        if xs[mid] <= x:
            lo = mid
        else:
            hi = mid
    i = lo
    x0, x1, y0, y1 = xs[i], xs[i + 1], ys[i], ys[i + 1]
    t = (x - x0) / (x1 - x0)
    if t == 0.0:
        return y0
    h = x1 - x0
    d = (y1 - y0) / h
    if i >= 1:
        hl = x0 - xs[i - 1]
        m0 = _inner_slope(hl, h, (y0 - ys[i - 1]) / hl, d)
    elif i + 2 < n:
        hr = xs[i + 2] - x1
        m0 = _end_slope(h, hr, d, (ys[i + 2] - y1) / hr)
    else:
        m0 = d
    if i + 2 < n:
        hr = xs[i + 2] - x1
        m1 = _inner_slope(h, hr, d, (ys[i + 2] - y1) / hr)
    elif i >= 1:
        hl = x0 - xs[i - 1]
        m1 = _end_slope(h, hl, d, (y0 - ys[i - 1]) / hl)
    else:
        m1 = d
    t2, t3 = t * t, t * t * t
    return ((2.0 * t3 - 3.0 * t2 + 1.0) * y0 + (t3 - 2.0 * t2 + t) * h * m0
            + (-2.0 * t3 + 3.0 * t2) * y1 + (t3 - t2) * h * m1)


def _edge_slope(xs, ys, right):
    if len(xs) < 3:
        return (ys[-1] - ys[-2]) / (xs[-1] - xs[-2]) if right else (ys[1] - ys[0]) / (xs[1] - xs[0])
    if right:
        h0, h1 = xs[-1] - xs[-2], xs[-2] - xs[-3]
        return _end_slope(h0, h1, (ys[-1] - ys[-2]) / h0, (ys[-2] - ys[-3]) / h1)
    h0, h1 = xs[1] - xs[0], xs[2] - xs[1]
    return _end_slope(h0, h1, (ys[1] - ys[0]) / h0, (ys[2] - ys[1]) / h1)


# ── cold curves (Seager+ 2007, 2007ApJ...669.1279S p.1281, eqs (4) and (5)); bm2 is eq. (5) at K0' = 4 ────────────────
def _cold_pressure(form: str, rho0: float, k0: float, k0p: float):
    c = 1.5 * k0
    if form == "bm2":
        return lambda rho: c * ((rho / rho0) ** (7.0 / 3.0) - (rho / rho0) ** (5.0 / 3.0))
    if form == "bme3":
        a = 0.75 * (k0p - 4.0)
        return lambda rho: (c * ((rho / rho0) ** (7.0 / 3.0) - (rho / rho0) ** (5.0 / 3.0))
                            * (1.0 + a * ((rho / rho0) ** (2.0 / 3.0) - 1.0)))
    if form == "vinet":
        def p(rho):
            eta13 = (rho / rho0) ** (-1.0 / 3.0)                  # η^{-1/3}, η = ρ/ρ0
            return 3.0 * k0 * (rho / rho0) ** (2.0 / 3.0) * (1.0 - eta13) * math.exp(1.5 * (k0p - 1.0) * (1.0 - eta13))
        return p
    raise ValueError(f"form {form!r} is not built in this view")


# ── evaluators: printed formulas over the record's params ───────────────────────────────────────────────────────────
class Dorogokupets2017Liquid:
    """Dorogokupets+ 2017 (2017NatSR...741863D) eqs (1), (2), (9)–(17) for one Table 1 column, from the record's params
    (each a constant as read). Supplies (∂P/∂T)_V, c_V and γ at (P, T). Same arithmetic as legacy fe_liquid at 097a8aa3,
    one formula unit per molar mass. The per-view cache is owned by the view (no module state)."""

    NEEDS = mr.EVALUATOR_PARAMS["dorogokupets2017_liquid_fe"]
    CACHE_MAX = 65536

    def __init__(self, params: Mapping):
        missing = [k for k in self.NEEDS if k not in params]
        if missing:
            raise ValueError(f"dorogokupets2017_liquid_fe needs params {missing}")
        g = {k: _v(params[k]) for k in self.NEEDS}
        self.__dict__.update(g)
        self.eta = 1.5 * self.k0p - 1.5
        self.cache: dict = {}

    def _gamma(self, x):
        return self.gamma_inf + (self.gamma0 - self.gamma_inf) * x ** self.beta

    def _theta(self, x):
        return self.theta0 * x ** (-self.gamma_inf) * math.exp((self.gamma0 - self.gamma_inf) / self.beta
                                                               * (1.0 - x ** self.beta))

    def pressure(self, v, t):
        x = v / self.v0
        xb = x ** self.beta
        th = self.theta0 * x ** (-self.gamma_inf) * math.exp((self.gamma0 - self.gamma_inf) / self.beta * (1.0 - xb))
        gam = self.gamma_inf + (self.gamma0 - self.gamma_inf) * xb
        nr = 3.0 * R_GAS
        p_th = nr * gam / v * th * (1.0 / (math.exp(th / t) - 1.0) - 1.0 / (math.exp(th / self.t_ref) - 1.0))
        p_el = self.g_el / v * 1.5 * R_GAS * self.e0 * x ** self.g_el * (t * t - self.t_ref * self.t_ref)
        xx = x ** (1.0 / 3.0)
        p_cold = 3.0 * self.k0 * xx ** -2 * (1.0 - xx) * math.exp(self.eta * (1.0 - xx))
        return p_cold + p_th + p_el

    def volume(self, p, t):
        """The same inversion as legacy: 8 halvings, Newton to 1 Pa inside the window, else 80 halvings."""
        lo, hi = 0.2 * self.v0, 1.5 * self.v0
        for _ in range(8):
            mid = 0.5 * (lo + hi)
            if self.pressure(mid, t) > p:
                lo = mid
            else:
                hi = mid
        v = 0.5 * (lo + hi)
        for _ in range(40):
            f = self.pressure(v, t) - p
            if abs(f) < 1.0:
                return v
            h = v * 1e-6
            dfdv = (self.pressure(v + h, t) - self.pressure(v - h, t)) / (2.0 * h)
            if dfdv == 0.0:
                break
            v_new = v - f / dfdv
            if not (0.2 * self.v0 < v_new < 1.5 * self.v0):
                break
            if abs(f / dfdv) < v * 1e-12:
                return v_new
            v = v_new
        lo, hi = 0.2 * self.v0, 1.5 * self.v0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if self.pressure(mid, t) > p:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def at(self, p, t) -> dict:
        key = (p, t)
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        v = self.volume(p, t)
        x = v / self.v0
        u = self._theta(x) / t
        c_th = 3.0 * R_GAS * u * u * math.exp(u) / (math.exp(u) - 1.0) ** 2
        c_el = 3.0 * R_GAS * self.e0 * x ** self.g_el * t
        dpdt = self._gamma(x) * c_th / v + self.g_el * c_el / v
        out = {"dpdt_v": dpdt, "c_v": (c_th + c_el) / self.molar_mass, "gruneisen": dpdt * v / (c_th + c_el)}
        if len(self.cache) >= self.CACHE_MAX:            # 68 N17: bounded; values are pure, so clearing only costs time
            self.cache.clear()
        self.cache[key] = out
        return out


class FrenchRedmer2015:
    """French & Redmer 2015 (2015PhRvB..91a4308F) ices VII/X: f(ρ,T) = u_e(ρ) + u_n(ρ) + f_t(ρ,T), eqs (6), (9), (11),
    (12), (14), (15), Tables I (HSE), II, III. Coefficients are in the fit's own units as printed (ρ g/cm³, f kJ/g);
    this boundary converts: ρ in kg/m³ → g/cm³, p GPa → Pa, c_V kJ/(g·K) → J/(kg·K). The same arithmetic as legacy
    ice_fr2015: 32-node Gauss–Legendre Debye integral, analytic P, ∂P/∂ρ, ∂P/∂T and c_V (2-25, `derivs`; before 2-25
    both used central differences, ΔT 1e-3·max(1, T/1000) K, Δρ 1e-6·max(1, ρ) g/cm³), the guarded-secant inversion to
    1e-10 relative. The proton entropy s_p (eq. 10) is
    constant in ρ and left out (c8). Per-view state only (nodes, cache)."""

    NEEDS = mr.EVALUATOR_PARAMS["french_redmer2015"]
    CACHE_MAX = 65536

    def __init__(self, params: Mapping):
        missing = [k for k in self.NEEDS if k not in params]
        if missing:
            raise ValueError(f"french_redmer2015 needs params {missing}")
        g = {k: _v(params[k]) for k in self.NEEDS}
        self.ue = tuple(g[f"a{i}"] for i in range(6))
        self.un = tuple(g[f"b{i}"] for i in range(5))
        self.alpha = {(0, -k): g[f"alpha_0_m{k}"] for k in (4, 3, 2)}
        self.gamma = {(j, -k): g[f"gamma_{j}_m{k}"] for j in range(4) for k in (4, 3, 2)}
        self.t_d, self.t_e, self.a_d, self.a_e, self.k0 = g["t_d"], g["t_e"], g["a_d"], g["a_e"], g["k0"]
        self.rho_lo, self.rho_hi = g["rho_search_min"] / 1e3, g["rho_search_max"] / 1e3     # g/cm³
        ext = params.get("rho_search_min_extrapolated")       # 2-24 B: optional; tried only below rho_lo's pressure
        self.rho_ext = None if ext is None else _v(ext) / 1e3
        if self.rho_ext is not None and not 0.0 < self.rho_ext < self.rho_lo:
            raise ValueError("french_redmer2015: rho_search_min_extrapolated must lie in (0, rho_search_min)")
        self.nodes = self._gl_nodes(32)
        self.cache: dict = {}

    @staticmethod
    def _gl_nodes(n):
        out = []
        for k in range(n):
            x = math.cos(math.pi * (k + 0.75) / (n + 0.5))
            for _ in range(60):
                p0, p1 = 1.0, 0.0
                for j in range(n):
                    p0, p1 = ((2 * j + 1) * x * p0 - j * p1) / (j + 1), p0
                dp = n * (x * p0 - p1) / (x * x - 1.0)
                dx = -p0 / dp
                x += dx
                if abs(dx) < 1e-15:
                    break
            out.append((x, 2.0 / ((1.0 - x * x) * dp * dp)))
        return tuple(out)

    def _debye(self, z):
        if z <= 0.0:
            return 1.0
        total = 0.0
        for x, w in self.nodes:
            t = 0.5 * z * (x + 1.0)
            total += 0.5 * z * w * (t ** 3 / math.expm1(t) if t > 0 else 0.0)
        return 3.0 * total / z ** 3

    def f(self, rho, t):                                   # kJ/g at ρ [g/cm³], T [K]
        a0, a1, a2, a3, a4, a5 = self.ue
        ln = math.log(rho)
        ue = a0 + a1 * rho + a2 * rho ** 2 + a3 * rho ** 3 + a4 * ln + a5 * ln ** 2
        b0, b1, b2, b3, b4 = self.un
        un = b0 + b1 * rho + b2 * rho ** 2 + b3 * math.exp(-b4 * rho ** 10)
        ft = 0.0
        for (i, k), a in self.alpha.items():
            ti = self.t_d * self.a_d ** i
            ft += a * t * (3.0 * math.log(-math.expm1(-ti / t)) - self._debye(ti / t)) * rho ** (k / self.k0)
        for (j, k), gm in self.gamma.items():
            tj = self.t_e * self.a_e ** j
            ft += gm * t * math.log(-math.expm1(-tj / t)) * rho ** (k / self.k0)
        return ue + un + ft

    def _dfdrho(self, rho, t):
        """∂f/∂ρ [kJ/g per g/cm³] term by term (the Debye and Einstein factors carry no ρ, only ρ^(k/k0) does).
        The k_join generator reads it (material_kjoin.derive, 2-14 A3), and since 2-25 `derivs` builds the served P
        from it too, in the same arithmetic as legacy ice_fr2015 (P3b's bit-equality holds)."""
        a0, a1, a2, a3, a4, a5 = self.ue
        ln = math.log(rho)
        d = a1 + 2.0 * a2 * rho + 3.0 * a3 * rho ** 2 + (a4 + 2.0 * a5 * ln) / rho
        b0, b1, b2, b3, b4 = self.un
        d += b1 + 2.0 * b2 * rho - 10.0 * b3 * b4 * rho ** 9 * math.exp(-b4 * rho ** 10)
        for (i, k), a in self.alpha.items():
            ti, e = self.t_d * self.a_d ** i, k / self.k0
            d += a * t * (3.0 * math.log(-math.expm1(-ti / t)) - self._debye(ti / t)) * e * rho ** (e - 1.0)
        for (j, k), gm in self.gamma.items():
            tj, e = self.t_e * self.a_e ** j, k / self.k0
            d += gm * t * math.log(-math.expm1(-tj / t)) * e * rho ** (e - 1.0)
        return d

    def _thermal_terms(self, rho, t):
        """The thermal sums with their T derivatives, analytic (2-25): per Debye term A(T) = T·(3L − D), A′ = 3L − 4D,
        A″ = (9z/(e^z − 1) − 12D)/T; per Einstein term B(T) = T·L, B′ = L − z/(e^z − 1), B″ = −z²e^z/(T(e^z − 1)²);
        z = θ/T, L = ln(1 − e^−z), D′(z) = 3/(e^z − 1) − 3D/z. → (Σc·ρ^e, Σc·e·ρ^(e−1), Σc·e(e−1)·ρ^(e−2)) for
        c ∈ {X, X′, X″}: rows ft, ft_T, ft_TT; columns ρ⁰, ∂ρ, ∂ρ²."""
        out = [[0.0, 0.0, 0.0] for _ in range(3)]

        def add(cs, e):
            r0, r1, r2 = rho ** e, e * rho ** (e - 1.0), e * (e - 1.0) * rho ** (e - 2.0)
            for row, c in zip(out, cs):
                row[0] += c * r0
                row[1] += c * r1
                row[2] += c * r2
        for (i, k), a in self.alpha.items():
            z = self.t_d * self.a_d ** i / t
            em1, lg, d = math.expm1(z), math.log(-math.expm1(-z)), self._debye(z)
            add((a * t * (3.0 * lg - d), a * (3.0 * lg - 4.0 * d), a * (9.0 * z / em1 - 12.0 * d) / t), k / self.k0)
        for (j, k), gm in self.gamma.items():
            z = self.t_e * self.a_e ** j / t
            em1, lg = math.expm1(z), math.log(-math.expm1(-z))
            add((gm * t * lg, gm * (lg - z / em1), -gm * z * z * (em1 + 1.0) / (t * em1 * em1)), k / self.k0)
        return out

    def _d_rho(self, rho):
        """(u′, u″) of u_e + u_n in ρ, analytic (2-25)."""
        a0, a1, a2, a3, a4, a5 = self.ue
        ln = math.log(rho)
        d1 = a1 + 2.0 * a2 * rho + 3.0 * a3 * rho ** 2 + (a4 + 2.0 * a5 * ln) / rho
        d2 = 2.0 * a2 + 6.0 * a3 * rho + (2.0 * a5 - a4 - 2.0 * a5 * ln) / rho ** 2
        b0, b1, b2, b3, b4 = self.un
        ex = math.exp(-b4 * rho ** 10)
        d1 += b1 + 2.0 * b2 * rho - 10.0 * b3 * b4 * rho ** 9 * ex
        d2 += 2.0 * b2 - 10.0 * b3 * b4 * (9.0 * rho ** 8 - 10.0 * b4 * rho ** 18) * ex
        return d1, d2

    def derivs(self, rho, t):
        """(P [GPa], ∂P/∂ρ|_T, ∂P/∂T|_V [GPa/K], c_V [kJ/(g·K)]), every one analytic (2-25: the central differences
        sat on roundoff, 1e-3–2e-2 under ±3 ulp of ρ)."""
        u1, u2 = self._d_rho(rho)
        (_f0, f1, f2), (_t0, ft1, _t2), (ftt, _x, _y) = self._thermal_terms(rho, t)
        fr, frr = u1 + f1, u2 + f2
        return rho * rho * fr, 2.0 * rho * fr + rho * rho * frr, rho * rho * ft1, -t * ftt

    def _p(self, rho, t):                                  # GPa, analytic (2-25)
        return self.derivs(rho, t)[0]

    def _rho(self, p_gpa, t):
        lo, hi = self.rho_lo, self.rho_hi
        f_lo, f_hi = self._p(lo, t) - p_gpa, self._p(hi, t) - p_gpa
        if f_lo > 0.0 and self.rho_ext is not None:        # 2-24 B: below the MD grid, a bracket of its own, so a read
            lo, hi, f_hi = self.rho_ext, lo, f_lo          # inside the grid keeps every bit (registration 2-24 §4 B)
            f_lo = self._p(lo, t) - p_gpa
        if f_lo > 0.0 or f_hi < 0.0:
            return None                                    # outside the search bracket: the caller refuses
        a, b, fa = lo, hi, f_lo
        x0, f0, x1, f1 = lo, f_lo, hi, f_hi
        for _ in range(60):
            x2 = x1 - f1 * (x1 - x0) / (f1 - f0) if f1 != f0 else 0.5 * (a + b)
            if not (a < x2 < b):
                x2 = 0.5 * (a + b)
            f2 = self._p(x2, t) - p_gpa
            if f2 != f2:                                   # a NaN probe: the caller refuses, as outside (nanbisect)
                sg.nan_seen("material_view._rho.secant")
                return None
            if (fa < 0.0) != (f2 < 0.0):
                b = x2
            else:
                a, fa = x2, f2
            done = f2 == 0.0 or abs(x2 - x1) <= 1e-10 * abs(x2)
            x0, f0, x1, f1 = x1, f1, x2, f2
            if done:
                break
        return x1

    def at(self, p, t) -> dict:
        key = (p, t)
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        rho = self._rho(p / 1e9, t)
        if rho is None:
            raise ValueError(f"french_redmer2015: {p:g} Pa at {t:g} K is outside the ρ search bracket")
        _p, dpdr, dpdt, cv = self.derivs(rho, t)          # analytic (2-25)
        kt = rho * dpdr
        out = {"dpdt_v": dpdt * 1e9, "c_v": cv * 1e6, "gruneisen": 0.0 if cv <= 0.0 else dpdt / (rho * cv),
               "k_t": kt * 1e9, "density": rho * 1e3}
        if len(self.cache) >= self.CACHE_MAX:
            self.cache.clear()
        self.cache[key] = out
        return out


class Iapws06Ih:
    """IAPWS R10-06 ice Ih: the complex Gibbs function g(T, p) of eq. (1) with Tables 1–2 (c8's readings). The
    derivatives are analytic (the paper's Table 4 relations): with τ = T/T_t, π = p/p_t, Π = π − π0,
    h_k(τ) = (t_k−τ)ln(t_k−τ) + (t_k+τ)ln(t_k+τ) − 2t_k ln t_k − τ²/t_k,
    g_p = g0'(p) + T_t·Re[r2'(p)·h_2], g_pp = g0''(p) + T_t·Re[r2''(p)·h_2],
    g_T = −s0 + Re Σ r_k h_k', g_TT = (1/T_t)·Re Σ r_k h_k'', g_Tp = Re[r2'(p)·h_2'],
    h' = −ln(t−τ) + ln(t+τ) − 2τ/t, h'' = 1/(t−τ) + 1/(t+τ) − 2/t; a p-derivative carries 1/p_t per order.
    ρ = 1/g_p, α = g_Tp/g_p, c_P = −T·g_TT, K_T = −g_p/g_pp. At τ = 0 the T terms vanish (their limit)."""

    NEEDS = mr.EVALUATOR_PARAMS["iapws06_ih"]

    def __init__(self, params: Mapping):
        missing = [k for k in self.NEEDS if k not in params]
        if missing:
            raise ValueError(f"iapws06_ih needs params {missing}")
        g = {k: _v(params[k]) for k in self.NEEDS}
        self.g0 = tuple(g[f"g0{k}"] for k in range(5))
        self.s0 = g["s0"]
        self.t1, self.r1 = complex(g["t1_re"], g["t1_im"]), complex(g["r1_re"], g["r1_im"])
        self.t2 = complex(g["t2_re"], g["t2_im"])
        self.r2 = tuple(complex(g[f"r2{k}_re"], g[f"r2{k}_im"]) for k in range(3))
        self.t_t, self.p_t, self.p0 = g["t_t"], g["p_t"], g["p0"]

    @staticmethod
    def _h(t, tau):
        import cmath
        return (t - tau) * cmath.log(t - tau) + (t + tau) * cmath.log(t + tau) - 2.0 * t * cmath.log(t) - tau * tau / t

    @staticmethod
    def _h1(t, tau):
        import cmath
        return -cmath.log(t - tau) + cmath.log(t + tau) - 2.0 * tau / t

    @staticmethod
    def _h2(t, tau):
        return 1.0 / (t - tau) + 1.0 / (t + tau) - 2.0 / t

    def derivs(self, p, t):
        tau, pi0 = t / self.t_t, self.p0 / self.p_t
        x = p / self.p_t - pi0
        g0p = sum(k * self.g0[k] * x ** (k - 1) for k in range(1, 5)) / self.p_t
        g0pp = sum(k * (k - 1) * self.g0[k] * x ** (k - 2) for k in range(2, 5)) / self.p_t ** 2
        r2p = (self.r2[1] + 2.0 * self.r2[2] * x) / self.p_t
        r2pp = 2.0 * self.r2[2] / self.p_t ** 2
        r2v = self.r2[0] + self.r2[1] * x + self.r2[2] * x * x
        if tau == 0.0:
            h2 = h2_1 = 0.0
        else:
            h2, h2_1 = self._h(self.t2, tau), self._h1(self.t2, tau)
        gp = g0p + self.t_t * (r2p * h2).real
        gpp = g0pp + self.t_t * (r2pp * h2).real
        gtt = (self.r1 * self._h2(self.t1, tau) + r2v * self._h2(self.t2, tau)).real / self.t_t
        gtp = (r2p * h2_1).real
        return gp, gpp, gtt, gtp

    def at(self, p, t) -> dict:
        gp, gpp, gtt, gtp = self.derivs(p, t)
        rho = 1.0 / gp
        alpha = gtp / gp
        cp = -t * gtt
        kt = -gp / gpp
        dpdt = alpha * kt
        cv = cp - t * alpha * alpha * kt / rho
        g, s = self.gibbs(p, t)
        return {"density": rho, "alpha": alpha, "c_p": cp, "k_t": kt, "dpdt_v": dpdt, "c_v": cv,
                "gruneisen": 0.0 if cv <= 0.0 else dpdt / (rho * cv), "g": g, "s": s}

    def gibbs(self, p, t):
        """(g, s) of eq. (1) (2-45: a join side needs the potential itself): g = g0(p) − s0·T_t·τ + T_t·Re Σ r_k h_k,
        s = −g_T = s0 − Re Σ r_k h_k′, with r_2 at p. At τ = 0 the h terms vanish."""
        tau, x = t / self.t_t, p / self.p_t - self.p0 / self.p_t
        g0 = sum(self.g0[k] * x ** k for k in range(5))
        if tau == 0.0:
            return g0, self.s0
        r2v = self.r2[0] + self.r2[1] * x + self.r2[2] * x * x
        g = g0 - self.s0 * self.t_t * tau + self.t_t * (self.r1 * self._h(self.t1, tau) + r2v * self._h(self.t2, tau)).real
        s = self.s0 - (self.r1 * self._h1(self.t1, tau) + r2v * self._h1(self.t2, tau)).real
        return g, s


EVALUATORS = MappingProxyType({"dorogokupets2017_liquid_fe": Dorogokupets2017Liquid,
                               "french_redmer2015": FrenchRedmer2015, "iapws06_ih": Iapws06Ih,
                               "iapws95": _iapws95.Iapws95})


class _TablePhase:
    """A direct (P, T) table (impl note 3 B1, note 4 item 5) behind the library face: ρ, α, c_P, K_T read bilinearly in
    (ln P, T) from their columns, (dT/dP)_S = αT/(ρc_P) from the α and c_P columns (never differentiated across cell
    edges). Outside the grid, LibraryOutOfRange; a quantity without its column is absent from the answer.
    Impl note 9 guarantees α and c_P only; K_T is optional, so any later consumer of K_T (K_S for an event, a
    sensitivity) must require the column itself (r2 on note 9)."""

    def __init__(self, table):
        self.lnp = [math.log(float(x)) for x in table["first"]]
        self.t = [float(x) for x in table["t"]]
        self.cols = {k: [[float(v) for v in row] for row in rows] for k, rows in table["columns"].items()}

    def at(self, p, t):
        import bisect
        if not (p > 0.0 and self.lnp[0] <= math.log(p) <= self.lnp[-1] and self.t[0] <= t <= self.t[-1]):
            raise ml.LibraryOutOfRange(f"table at ({p:g} Pa, {t:g} K): outside its grid "
                                       f"P [{math.exp(self.lnp[0]):g}, {math.exp(self.lnp[-1]):g}] Pa × "
                                       f"T [{self.t[0]:g}, {self.t[-1]:g}] K")
        x = math.log(p)
        i = min(max(bisect.bisect_right(self.lnp, x) - 1, 0), len(self.lnp) - 2)
        j = min(max(bisect.bisect_right(self.t, t) - 1, 0), len(self.t) - 2)
        u = (x - self.lnp[i]) / (self.lnp[i + 1] - self.lnp[i])
        v = (t - self.t[j]) / (self.t[j + 1] - self.t[j])

        def bil(c):
            return ((1 - u) * (1 - v) * c[i][j] + u * (1 - v) * c[i + 1][j] + (1 - u) * v * c[i][j + 1]
                    + u * v * c[i + 1][j + 1])
        out = {"rho": bil(self.cols["rho"]), "g": math.nan}
        for k in ("alpha", "c_p", "k_t"):
            if k in self.cols:
                out[k] = bil(self.cols[k])
        if "alpha" in out and "c_p" in out:
            out["dtdp"] = out["alpha"] * t / (out["rho"] * out["c_p"])
        return out


class _EvaluatorPhase:
    """An evaluator used as a phase's EOS: the same face as the library adapter (ρ, dT/dP), from the evaluator's ρ,
    γ, K_T and (∂P/∂T)_V: (dT/dP)_S = γT/K_S, K_S = K_T + (∂P/∂T)_V·γ·T. A failure is LibraryOutOfRange."""

    def __init__(self, ev):
        self.ev = ev

    def at(self, p, t):
        try:
            x = self.ev.at(p, t)
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            raise ml.LibraryOutOfRange(str(e)) from e
        k_s = x["k_t"] + x["dpdt_v"] * x["gruneisen"] * t
        return {"rho": x["density"], "dtdp": x["gruneisen"] * t / max(k_s, 1.0), "k_t": x["k_t"], "g": math.nan}


# ── the view ────────────────────────────────────────────────────────────────────────────────────────────────────────
@dataclass
class _Set:
    p_min: float
    p_max: float
    edge_limit: float | None
    edge_band: Mapping | None
    edge_refusal: str | None
    alpha_k: float
    alpha_k_dt: float
    c_v: float
    t_ref: float
    t_ref_kind: str
    evaluator: object = None


@dataclass
class _Phase:
    id: str
    p_min: float
    p_max: float
    t_min: float
    t_max: float
    cold: object
    rho0: float
    k0: float
    alpha_k: float
    alpha_k_dt: float
    c_v: float
    ref_kind: str
    t_ref_kind: str
    t_ref: float
    adiabat: tuple | None
    sets: list = field(default_factory=list)
    library: object = None
    gamma_window: tuple = (0.0, math.inf)
    constants_span: tuple | None = None
    edges: Mapping = field(default_factory=dict)


def _num(x) -> float:
    return float(x)


class RecordView:
    """One material record as the integrator sees it (P3). `t_pot` is the body's potential temperature; `p_stop` the
    outermost material's floor, as for LegacyView."""

    # Views whose own __init__ does not run this one (AssemblageView, BasalView and their subclasses KView, CrustView)
    # still inherit the methods that read these two; with no join of two water sources there is nothing to read
    _hot_ids: frozenset = frozenset()                       # 2-34 (01bdf2dd): the joins' hot-source phases
    _joined: Mapping = MappingProxyType({})                 # 2-24 seam (65df35cf): phase id → its joined liquid

    def __init__(self, record: Mapping, t_pot: float, p_stop: float = 0.0):
        self.material_id = record["id"]
        self.t_pot = float(t_pot)
        self.p_stop = float(p_stop)
        self.kind = record["kind"]
        # 68 N27: the view reads only its own frozen copy, so a later change by the caller cannot reach it
        self.record = freeze(copy.deepcopy(thaw_plain(record)))
        self.boundaries = tuple(self.record.get("boundaries", ()))
        self._joined = lj.from_record(self.record)      # phase id → its side of a liquid joined from two sources (note 8)
        self._hot_ids = frozenset(j["hot_source"]["phase"] for j in self.record.get("source_joins", ()) if "hot_source" in j)
        self.phases = [self._phase(ph) for ph in self.record["phases"]]
        self.notes: list = []
        self._band_errors: dict = {}             # (phase index, set index) → the method's value, evaluated once
        self._source_engines: dict = {}          # (phase index, source id) → its library adapter / evaluator
        self._kjoin_cache: dict = {}             # (phase index, join id, T) → the (c) join's θ solve (material_kjoin)

    def _cache(self, name: str) -> dict:
        """2-38 (acceptance 7, by note): one of the view's three caches (_band_errors, _source_engines, _kjoin_cache),
        created empty on first use, so a subclass whose __init__ does not run this one (AssemblageView, BasalView, KView,
        CrustView) still reads a cache of its own instead of an AttributeError."""
        got = self.__dict__.get(name)
        if got is None:
            got = self.__dict__[name] = {}
        return got

    # construction ─────────────────────────────────────────────────────────────────────────────────────────────────
    def _phase(self, ph):
        eos = ph["eos"]
        pr = eos.get("params", {})
        form = eos["form"]
        lib = None
        if form == "library":                       # note 1 §6: the pinned installed library, evaluated at runtime
            lib, cold = self._joined.get(ph["id"]) or ml.phase(eos["library"]), None       # 2-45: by package, not class
        elif form == "evaluator" and ph["id"] in self._joined:     # design note 9: the joined liquid's hot source
            lib, cold = self._joined[ph["id"]], None
        elif form == "evaluator":                   # a potential gives ρ and its derivatives (c8: French & Redmer)
            lib, cold = _EvaluatorPhase(EVALUATORS[eos["evaluator"]["name"]](mr.evaluator_args(eos["evaluator"]))), None
        elif form == "table":                       # impl note 3 B1: a direct table, read as a library is
            lib, cold = _TablePhase(eos["table"]), None
        else:
            k0p = _v(pr["k0p"]) if "k0p" in pr else 4.0
            cold = _cold_pressure(form, _v(pr["rho0"]), _v(pr["k0"]), 4.0 if form == "bm2" else k0p)
        ref = eos["reference"]
        th = ph["thermal"]
        pc = th.get("pressure", {})
        ad = ref.get("adiabat")
        sets = []
        for s in th.get("sets", ()):
            k = s.get("constants") or {}
            ev = s.get("evaluator")
            e = s.get("edge_above")
            sets.append(_Set(p_min=_num(s["window"]["p_min"]), p_max=_num(s["window"]["p_max"]),
                             edge_limit=None if e is None else _num(e["limit"]),
                             edge_band=None if e is None else e["band"],
                             edge_refusal=None if e is None else e.get("refusal"),
                             alpha_k=_v(k["alpha_k"]) if "alpha_k" in k else 0.0,
                             alpha_k_dt=_v(k["alpha_k_dt"]) if "alpha_k_dt" in k else 0.0,
                             c_v=_v(k["c_v"]) if "c_v" in k else 0.0,
                             t_ref=_v(s["t_ref"]) if "t_ref" in s else 0.0,
                             t_ref_kind=s.get("t_ref_kind", "isotherm"),
                             evaluator=None if ev is None else EVALUATORS[ev["name"]](mr.evaluator_args(ev))))
        w = ph["window"]
        gw = th.get("gamma_window") or {"p_min": 0.0, "p_max": math.inf}     # a library phase has none
        return _Phase(id=ph["id"], p_min=_num(w["p_min"]), p_max=_num(w["p_max"]),
                      t_min=_num(w.get("t_min", 0.0)), t_max=_num(w.get("t_max", 0.0)),
                      cold=cold, rho0=_v(pr["rho0"]) if "rho0" in pr else 0.0, k0=_v(pr["k0"]) if "k0" in pr else 0.0,
                      library=lib,
                      alpha_k=_v(pc["alpha_k"]) if "alpha_k" in pc else 0.0,
                      alpha_k_dt=_v(pc["alpha_k_dt"]) if "alpha_k_dt" in pc else 0.0,
                      c_v=_v(pc["c_v"]) if "c_v" in pc else 0.0,
                      ref_kind=ref["kind"], t_ref_kind=ref.get("t_ref_kind", "isotherm"),
                      t_ref=_v(ref["t"]) if "t" in ref else 0.0,
                      adiabat=None if ad is None else (tuple(float(x) for x in ad["lnp"]),
                                                       tuple(float(x) for x in ad["t"])),
                      sets=sets, gamma_window=(_num(gw["p_min"]), _num(gw["p_max"])), edges=ph["edges"],
                      constants_span=None if "phase_constants" not in th else
                      (_num(th["phase_constants"]["p_min"]), _num(th["phase_constants"]["p_max"])))

    # edges (D-M2) ─────────────────────────────────────────────────────────────────────────────────────────────────
    def boundary_pressure(self, curve, t):
        """P_b(T) of a declared boundary curve (D-P1): clapeyron p0 + slope·(T − t0), or a table of printed (T, P) nodes
        read piecewise-linearly in T (no extrapolation: outside the nodes the curve is absent, None). Other forms are
        not built yet (None)."""
        form = curve["form"]
        if form == "ln_sum":                           # IAPWS R14-08 Simon-type melting line, only in its printed range
            if t < _v(curve["t_min"]) or t > _v(curve["t_max"]):
                return None
            th = t / _v(curve["t_star"])
            return _v(curve["p_star"]) * math.exp(sum(_v(x["a"]) * (1.0 - th ** _v(x["b"])) for x in curve["terms"]))
        if form == "simon":                            # 2-24: Simon–Glatzel branches, each from its own t0 up
            if t < _v(curve["t_min"]) or t > _v(curve["t_max"]):
                return None
            return simon_p([b for b in curve["branches"] if _v(b["t0"]) <= t][-1], t)
        if form == "t_of_p_lnsqrt":                    # c8: AQUA 2020 eq. (22), T(P) inverted by bisection
            if t < _v(curve["t_min"]) or t > _v(curve["t_max"]):
                return None
            lo, hi = _v(curve["p_min"]), _v(curve["p_max"])
            f = lambda p: t_of_p_lnsqrt(curve, p) - t                     # noqa: E731
            flo = f(lo)
            if flo == 0.0:
                return lo
            for _ in range(200):
                mid = 0.5 * (lo + hi)
                if mid in (lo, hi):
                    break
                fm = f(mid)
                if fm != fm:                           # a NaN probe: no root taken (nanbisect plan)
                    sg.nan_seen("material_view.t_of_p_lnsqrt.bisect")
                    return None
                if (fm > 0.0) == (flo > 0.0):
                    lo, flo = mid, fm
                else:
                    hi = mid
            return 0.5 * (lo + hi)
        if form == "clapeyron":                        # 68 N32: only inside its printed T range
            if ("t_min" in curve and t < _v(curve["t_min"])) or ("t_max" in curve and t > _v(curve["t_max"])):
                return None
            return _v(curve["p0"]) + _v(curve["slope"]) * (t - _v(curve["t0"]))
        if form == "table":
            nodes = [(float(a), float(b)) for a, b in curve["nodes"]]
            for (t0, p0), (t1, p1) in zip(nodes, nodes[1:]):
                if t0 <= t <= t1:
                    return p0 + (p1 - p0) * (t - t0) / (t1 - t0)
            return None
        return None

    def _branch_at(self, p, t):
        """Branched record (D-P1): the phase on P's side of each declared boundary at T, in the record's phase order
        (lower-P phase first). A boundary whose curve is absent at T refuses (no phase is guessed)."""
        by_id = {ph.id: ph for ph in self.phases}
        cur = self.phases[0]
        for b in self.boundaries:                       # one per adjacent pair, in phase order (registry kind rule)
            lo, hi = b["between"]
            if lo != cur.id:
                break
            pb = self.boundary_pressure(b["curve"], t)
            if pb is None:
                return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                        f"boundary {tuple(b['between'])} has no curve at {t:g} K"))
            if p < pb:
                break
            cur = by_id[hi]
        return cur

    def refusal_region_at(self, p, t):
        """The declared refusal region holding (P, T), or None. Inside its box; at P ≥ every lower curve and P < every
        upper curve (half-open, as fields). A curve absent at T leaves the region not holding there."""
        for r in self.record.get("refusals", ()):
            b = r["box"]
            if not (b["p_min"] <= p <= b["p_max"] and b.get("t_min", -math.inf) <= t <= b.get("t_max", math.inf)):
                continue
            ok = True
            for c in r.get("lower", ()):
                pb = self.boundary_pressure(c, t)
                ok = ok and pb is not None and p >= pb
            for c in r.get("upper", ()):
                pb = self.boundary_pressure(c, t)
                ok = ok and pb is not None and p < pb
            if ok:
                return r
        return None

    def source_engine(self, phase_index, source_id):
        """The source's library adapter or evaluator, built once per view (68 N46: its cache then serves stencils)."""
        key = (phase_index, source_id)
        if key not in self._cache("_source_engines"):
            src = next(s for s in self.record["phases"][phase_index]["sources"] if s["id"] == source_id)
            eos = src["eos"]
            self._cache("_source_engines")[key] = (ml.phase(eos["library"]) if eos["form"] == "library" else
                                         _EvaluatorPhase(EVALUATORS[eos["evaluator"]["name"]](mr.evaluator_args(eos["evaluator"]))))
        return self._cache("_source_engines")[key]

    def source_density(self, phase_index, source_id, p, t):
        """ρ(P, T) [kg/m³] from one declared source of a phase (impl note 3 A8): its own eos (a cold curve with its
        thermal_model, a library, or an evaluator), else the phase's own EOS. A Stop where it cannot answer."""
        ph = self.phases[phase_index]
        src = next((s for s in self.record["phases"][phase_index].get("sources", ()) if s["id"] == source_id), None)
        if src is None:
            raise KeyError(f"{ph.id}: no source {source_id!r}")
        eos = src.get("eos")
        if eos is None:
            return self._phase_density(ph, p, t)
        form = eos["form"]
        try:
            if form in ("library", "evaluator"):
                return self.source_engine(phase_index, source_id).at(p, t)["rho"]
        except ml.LibraryOutOfRange as e:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data", str(e)))
        pr = eos["params"]
        cold = _cold_pressure(form, _v(pr["rho0"]), _v(pr["k0"]), 4.0 if form == "bm2" else _v(pr.get("k0p", {"value": 4.0})))
        rho0, k0 = _v(pr["rho0"]), _v(pr["k0"])
        rho = rho0 * (1.0 + p / k0) ** 0.4                       # the same Newton as a phase's cold inversion
        for _ in range(60):
            f = cold(rho) - p
            if abs(f) <= 1e-9 * max(p, 1.0):
                break
            h = rho * 1e-7
            dfd = (cold(rho + h) - cold(rho - h)) / (2.0 * h)
            if dfd <= 0.0:
                return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                        f"source {source_id}: cold curve does not invert"))
            rho = max(rho - f / dfd, 0.5 * rho0)
        tm = src.get("thermal_model")
        if tm is not None and tm["kind"] == "exp_alpha":          # V = V_cold(P)·exp(α0 (T − T0)) → ρ = ρ_cold·exp(−…)
            rho = rho * math.exp(-_v(tm["alpha0"]) * (t - _v(tm["t0"])))
        return rho

    def _sides_hold(self, ph, p, t):
        """Note 6 FB1: ph lies on its own side of every declared boundary naming it; half-open (FB2): a boundary point
        belongs to the high-P phase (the second id). Returns True, False, or a Stop for a curve absent at T. A curve
        absent at T (impl note 7, r2 NB1): beyond a declared physical end it is inert; beyond a data end (the default)
        the query refuses by name — this phase's window holds here, since only candidates are asked. A curve present
        at T always bounds both phases (FB1)."""
        by_id = {x.id: x for x in self.phases}
        for b in self.boundaries:
            lo, hi = b["between"]
            if ph.id not in (lo, hi) or b["curve"]["form"] == "library":     # a library line is min G itself (design note 7)
                continue
            pb = self.boundary_pressure(b["curve"], t)
            if pb is None:
                if self._curve_end_kind(b["curve"], t) == "physical":
                    continue                               # impl note 7: beyond a physical end the curve is inert
                return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                        f"boundary {lo}–{hi}: its curve is absent at {t:g} K"))
            if (ph.id == hi and p < pb) or (ph.id == lo and p >= pb):
                return False
        return True

    @staticmethod
    def _curve_end_kind(curve, t):
        """Which end of its printed T range a curve is absent beyond at T: the declared kind, default «data»."""
        if curve["form"] == "table":
            lo_t, hi_t = float(curve["nodes"][0][0]), float(curve["nodes"][-1][0])
        else:
            lo_t = _v(curve["t_min"]) if "t_min" in curve else -math.inf
            hi_t = _v(curve["t_max"]) if "t_max" in curve else math.inf
        end = curve.get("t_min_end") if t < lo_t else curve.get("t_max_end") if t > hi_t else None
        return "data" if end is None else end["kind"]

    def _in_window(self, ph, p, t):
        return ph.p_min <= p <= ph.p_max and not (ph.t_max and t > ph.t_max) and not (ph.t_min and t < ph.t_min)

    def water_surface(self, t):
        """Design note 10 (2-34): the start of an ocean column at surface T. None for a record without a join's hot
        source (not water). ("ice", None) when the field at (0 Pa, t) is a solid, or below the triple point;
        ("liquid", p_σ(t)) from the triple point to T_c; ("supercritical", T_c) at or above T_c."""
        if not self._hot_ids:
            return None
        ev = self._joined[next(iter(self._hot_ids))].join.hot[0]
        ph = self._field_at(0.0, t)
        if not isinstance(ph, st.Stop):
            state = next(x["state"] for x in self.record["phases"] if x["id"] == ph.id)
            if state == "solid":
                return ("ice", None)
        if t < ev.t_tp:
            return ("ice", None)
        if t >= ev.t_c:
            return ("supercritical", ev.t_c)
        return ("liquid", ev.p_sigma(t))

    def _field_at(self, p, t):
        """Impl note 6: the phase whose stability field holds (P, T). A gibbs phase also needs the lowest G among the
        record's gibbs phases whose window holds (one source; G never compared across sources); a tie goes to the
        higher-P phase (later in phase order). None → «no phase here»; two or more → overlap; never a guess."""
        hit = self.refusal_region_at(p, t)
        if hit is not None:                                # a declared refusal region wins over every field
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, hit["id"], hit["reason"]))
        kinds = {ph.id: self.record["phases"][i]["field"]["kind"] for i, ph in enumerate(self.phases)}
        gibbs = [ph for ph in self.phases if kinds[ph.id] == "gibbs" and ph.library is not None
                 and self._in_window(ph, p, t)]
        g_win, named = None, None
        if gibbs:
            best = None
            for ph in gibbs:
                try:
                    g = ml.choice_g(ph.library.at(p, t))     # slot 2-b: a solution by its solvent's g_w
                except ml.LibraryOutOfRange as e:
                    if ph.id in self._hot_ids:              # design note 9: the formula names its refusal (boiling, 1273 K, critical box)
                        named = str(e)
                    continue                                # outside the spline: not a candidate
                if best is None or g <= best[0]:            # ≤: a tie goes to the later (higher-P) phase
                    best = (g, ph)
            g_win = None if best is None else best[1]
        # phase-2 design note 5: a source seam is half-open; its t belongs to the upper side, so the lower side's
        # window ends just before it
        seam_low = {sm["between"][0]: _v(sm["t"]) for sm in self.record.get("source_seams", ())}
        hits = []
        for ph in self.phases:
            if not self._in_window(ph, p, t):
                continue
            if ph.id in seam_low and t >= seam_low[ph.id]:
                continue
            if kinds[ph.id] == "gibbs" and ph is not g_win:
                continue
            side = self._sides_hold(ph, p, t)
            if isinstance(side, st.Stop):
                return side
            if side:
                hits.append(ph)
        if len(hits) != 1:
            ph = self._joint_phase(p, t, hits, g_win)
            if ph is not None:
                return ph
        if not hits:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                    named or f"no phase here ({p:g} Pa, {t:g} K)"))
        if len(hits) > 1:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "material.field_overlap",
                                                    f"fields overlap: {[h.id for h in hits]}"))
        return hits[0]

    def _joint_phase(self, p, t, hits, g_win):
        """Design note 7 item 4 (board 2-32): the two legs of one melting meet their triple point at T 0.6 K apart, so
        inside its declared tolerance the liquid and the upper leg's solid both claim a sliver, and neither the point
        itself. Below its P the liquid keeps every state where its G is the lowest; from its P up the solid has it. Any
        other overlap or hole refuses."""
        for tp, liq, _low, up in self._joints:
            if abs(p - _v(tp["p"])) > tp["tolerance"]["dp"] or abs(t - _v(tp["t"])) > tp["tolerance"]["dt"]:
                continue
            if g_win is None or g_win.id != liq or not {h.id for h in hits} <= {liq, up}:
                continue
            if p < _v(tp["p"]):
                return g_win if hits else None
            return next(ph for ph in self.phases if ph.id == up)
        return None

    @functools.cached_property
    def _joints(self) -> tuple:
        """(triple point, liquid id, lower solid id, upper solid id) of each melting whose lower leg is a library line."""
        return tuple(x for x in (melt_joint(self.record, b) for b in self.boundaries) if x is not None)

    def _phase_at(self, p, t):
        """The phase whose window holds p (p_min ≤ p ≤ p_max, as legacy Material.phase_at), or the edge's outcome. A
        branched record picks the phase by its declared boundary curves first, then applies that phase's window."""
        if self.kind == "branched" and self.record.get("choice") == "field":
            ph = self._field_at(p, t)
            if isinstance(ph, st.Stop):
                return ph
            return ph
        if self.kind == "branched" and self.boundaries:
            ph = self._branch_at(p, t)
            if isinstance(ph, st.Stop):
                return ph
            if not ph.p_min <= p <= ph.p_max:
                return self._edge(ph, "p_max" if p > ph.p_max else "p_min", p, t)
            if t > 0.0 and ph.t_max and t > ph.t_max:
                return self._edge(ph, "t_max", p, t)
            if t > 0.0 and ph.t_min and t < ph.t_min:
                return self._edge(ph, "t_min", p, t)
            return ph
        for ph in self.phases:
            if ph.p_min <= p <= ph.p_max:
                if t > 0.0 and ph.t_max and t > ph.t_max:
                    return self._edge(ph, "t_max", p, t)
                if t > 0.0 and ph.t_min and t < ph.t_min:
                    return self._edge(ph, "t_min", p, t)
                return ph
        ph = self.phases[-1] if p > self.phases[-1].p_max else self.phases[0]
        return self._edge(ph, "p_max" if p > ph.p_max else "p_min", p, t)

    def _edge(self, ph, name, p, t):
        e = ph.edges.get(name)
        if e is None or "refusal" in e:
            rid = "input.material_out_of_data" if e is None else e["refusal"]
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, rid, f"{ph.id}: past {name}"))
        # 68 N15: a band edge would give a value with a Note; until bands are evaluated (a later P3 step) it refuses, so no
        # record gets a bare value past its window meanwhile
        return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                f"{ph.id}: band edge {name} (band evaluation not built yet)"))

    # thermal ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def _delta_t(self, ph, t, p):
        """Legacy Phase.delta_t: the phase's own reference (an adiabat table where the record carries one, C148)."""
        if not ph.alpha_k or t is None or t <= 0.0:
            return 0.0
        if ph.t_ref_kind == "adiabat":
            if self.t_pot <= 0.0:
                return 0.0
            if ph.adiabat is not None:
                return t - _pchip(math.log(p), *ph.adiabat)
            return t * (1.0 - ph.t_ref / self.t_pot)
        return t - ph.t_ref

    def _set_delta_t(self, s, t):
        """Legacy _set_delta_t: a set's ΔT runs from its own t_ref; never from the phase's table (68 N4)."""
        if t is None or t <= 0.0:
            return 0.0
        if s.t_ref_kind == "adiabat":
            return 0.0 if self.t_pot <= 0.0 else t * (1.0 - s.t_ref / self.t_pot)
        return t - s.t_ref

    def _thermal_pressure(self, ph, t, p):
        dt = self._delta_t(ph, t, p)
        return ph.alpha_k * dt + 0.5 * ph.alpha_k_dt * dt * dt

    @staticmethod
    def _set_top(s):
        """Where a set's values end: its window, or its declared edge band's limit (G4). The printed-scope edge itself
        is not a seam: the same evaluator continues, with a band Note."""
        return s.p_max if s.edge_limit is None else s.edge_limit

    def _set_at(self, ph, p):
        for s in ph.sets:
            if s.p_min <= p < self._set_top(s):
                return s
        return None

    def _gamma_gap(self, ph, p, t):
        """68 H2: past the γ window with no set covering P, γ is never the phase's constants (P2: no silent fallback).
        The Stop carries the declared edge refusal of the set this P lies past, else input.material_out_of_data."""
        g_lo, g_hi = ph.gamma_window
        # inside the γ window the phase's constants answer only where no sets exist at all, or inside the declared
        # phase_constants span (68 N19); any other uncovered P is a gap and refuses
        if g_lo <= p <= g_hi and (not ph.sets or (ph.constants_span is not None
                                                   and ph.constants_span[0] <= p <= ph.constants_span[1])):
            return None
        rid = "input.material_out_of_data"
        for s in ph.sets:
            if s.edge_limit is not None and p >= s.edge_limit and s.edge_refusal:
                rid = s.edge_refusal
        return st.Stop("refused", RecordRefusal(self.material_id, p, t, rid,
                                                f"{ph.id}: γ asked at {p:g} Pa, outside its window and every set"))

    def _ev(self, s, p, t, key):
        """A set's evaluator at (P, T); a failure is a named Stop, never an exception out of state() (68 N35)."""
        try:
            return s.evaluator.at(p, t)[key]
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                    f"evaluator {type(s.evaluator).__name__}: {e}"))

    def _band_error(self, ph, s):
        """A band's error: as declared, or its method evaluated from the record through the C4 grammar (once per view).
        A method that cannot be evaluated refuses; a band never rides without its number."""
        if s.edge_band.get("error") is not None:
            return float(s.edge_band["error"])
        pi, si = self.phases.index(ph), ph.sets.index(s)
        if (pi, si) not in self._cache("_band_errors"):
            got = mc.evaluate(s.edge_band["method"], self.record["phases"][pi], {}, mc.view_spread(self, pi))
            if isinstance(got, mc.CheckStop):                # 68 N26: the grammar's own id, not the data-gap id
                got = st.Stop("refused", RecordRefusal(self.material_id, s.p_max, 0.0, got.id,
                                                       f"{ph.id}: band method does not evaluate: {got.why}"))
            self._cache("_band_errors")[(pi, si)] = got
        return self._cache("_band_errors")[(pi, si)]

    def _dpdt_v(self, ph, t, p):
        s = self._set_at(ph, p)
        if s is None:
            gap = self._gamma_gap(ph, p, t)
            if gap is not None:
                return gap
            return ph.alpha_k + ph.alpha_k_dt * self._delta_t(ph, t, p)
        if s.evaluator is not None:
            return self._ev(s, p, t, "dpdt_v")
        return s.alpha_k + s.alpha_k_dt * self._set_delta_t(s, t)

    def gruneisen(self, ph, p, rho, t):
        s = self._set_at(ph, p)
        if s is not None:
            if s.edge_limit is not None and p >= s.p_max and s.edge_band is not None:
                err = self._band_error(ph, s)
                if isinstance(err, st.Stop):
                    return err
                # review 2 M-C1a-05: the band is a relative error on γ and (∂P/∂T)_V, i.e. on dT/dP, so it rides in
                # the dT/dP slot; `error` is the ρ term (e_ρ, c9ab28cf / reg-interp-term §4)
                self.notes.append(BandNote(self.material_id, f"{ph.id} γ set past {s.p_max:g} Pa", s.edge_band["form"],
                                           None, s.edge_band.get("method"), s.edge_band["grade"], s.edge_band["origin"],
                                           dtdp_error=err, dtdp_origin=s.edge_band["origin"],
                                           range=DECLARED_EXTENSION))     # range-flag: γ past its printed scope
            if s.evaluator is not None:
                return self._ev(s, p, t, "gruneisen")
            if s.c_v <= 0.0 or rho <= 0.0:
                return 0.0
            return self._dpdt_v(ph, t, p) / (rho * s.c_v)
        gap = self._gamma_gap(ph, p, t)
        if gap is not None:
            return gap
        if not ph.alpha_k or rho <= 0.0:
            return 0.0
        if not ph.c_v > 0.0:                         # the registry STOPs this; never a ZeroDivisionError here
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                    f"{ph.id}: γ from constants needs c_v > 0"))
        return self._dpdt_v(ph, t, p) / (rho * ph.c_v)

    # density ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def _library(self, ph, p, t, key):
        try:
            got = ph.library.at(p, t)
        except ml.LibraryOutOfRange as e:           # 68 N28: a named Stop, never a crash
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data", str(e)))
        floor = self.record.get("refuse_below_density")
        if floor is not None and "rho" in got and got["rho"] < _v(floor):     # 2-44: gas-density water is not served
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, floor["refuses_as"],
                                                    f"{ph.id} at {p:.6g} Pa, {t:.3f} K: ρ {got['rho']:.6g} kg/m³ below "
                                                    f"the critical density ρc {_v(floor):g} kg/m³; the gas-like state is "
                                                    "not served"))
        if key not in got:                          # a table without the columns for this quantity (note 4 item 5)
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                    f"{ph.id}: the table has no columns for {key}"))
        return got[key]

    def _cold_minimum(self, ph):
        """(ρ_s, P_s): the lowest P of a phase's cold curve below ρ0, as legacy Phase._spinodal (R-FLOOR-2): [0.05 ρ0, ρ0]
        scanned in steps of 0.005 ρ0, then a golden section in the two cells beside the lowest. Once per view and phase."""
        got = self._cache("_cold_minima").get(ph.id)
        if got is None:
            ps = [ph.cold((1.0 - 0.005 * i) * ph.rho0) for i in range(191)]
            k = min(range(191), key=ps.__getitem__)
            lo, hi = (1.0 - 0.005 * min(k + 1, 190)) * ph.rho0, (1.0 - 0.005 * max(k - 1, 0)) * ph.rho0
            g = 0.5 * (math.sqrt(5.0) - 1.0)
            for _ in range(200):
                a, b = hi - g * (hi - lo), lo + g * (hi - lo)
                if ph.cold(a) < ph.cold(b):
                    hi = b
                else:
                    lo = a
                if hi - lo <= 1e-12 * ph.rho0:
                    break
            rho_s = 0.5 * (lo + hi)
            got = self._cache("_cold_minima")[ph.id] = (rho_s, ph.cold(rho_s))
        return got

    def _expanded_density(self, ph, p, p_th, t):
        """Board 2-80 (R-FLOOR-1, 3): ρ ≤ ρ0 where the rest P − P_th is ≤ 0, on the same cold curve, by 80 halvings
        between its minimum and ρ0 (the curve rises there). Below the minimum the phase has no density: refused."""
        rest, (lo, p_s) = p - p_th, self._cold_minimum(ph)
        if rest < p_s:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                    f"{ph.id} at {p:.6g} Pa, {t:.3f} K: the thermal pressure leaves "
                                                    f"{rest:.6g} Pa for the cold curve, below its minimum {p_s:.6g} Pa"))
        hi = ph.rho0
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            if ph.cold(mid) < rest:
                lo = mid
            else:
                hi = mid
        return 0.5 * (lo + hi)

    def expansion_read(self, p, t):
        """Board 2-80: what `state(p, t)` read on the expansion side, for the reader's note, or None: the phase, the P it
        read at (max(P, p_stop)), the rest and ρ/ρ0. The rest is this node's own, not one of dT/dP's stencil."""
        if not any(ph.alpha_k and ph.library is None for ph in getattr(self, "phases", ())):
            return None
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        ph = self._phase_at(pe, t)
        if isinstance(ph, st.Stop) or ph.library is not None:
            return None
        p_th = self._thermal_pressure(ph, t, pe)
        rho = self._phase_density(ph, pe, t) if p_th and pe - p_th <= 0.0 else None
        if rho is None or isinstance(rho, st.Stop):
            return None
        return {"phase": ph.id, "p": pe, "t": t, "rest": pe - p_th, "rho_over_rho0": rho / ph.rho0,
                "p_minimum": self._cold_minimum(ph)[1]}

    def _phase_density(self, ph, p, t):
        """Legacy Phase.density: subtract the thermal pressure, invert the cold curve by the same Newton; where nothing is
        left, follow the curve on its expansion side (board 2-80). A library phase reads ρ from the pinned library."""
        if ph.library is not None:
            return self._library(ph, p, t, "rho")
        p_th = self._thermal_pressure(ph, t, p)
        if p_th:
            if p - p_th <= 0.0:
                return self._expanded_density(ph, p, p_th, t)
            p = p - p_th
        if p <= 0.0:
            return ph.rho0
        rho = ph.rho0 * (1.0 + p / ph.k0) ** 0.4
        tol = 1e-9 * max(p, 1.0)
        floor = ph.rho0 * 0.5
        for _ in range(60):
            f = ph.cold(rho) - p
            if abs(f) <= tol:
                return rho
            h = rho * 1e-7
            dfd = (ph.cold(rho + h) - ph.cold(rho - h)) / (2.0 * h)
            if dfd <= 0.0:
                break
            nxt = rho - f / dfd
            if nxt <= floor:
                nxt = 0.5 * (rho + floor)
            if abs(nxt - rho) <= 1e-12 * rho:
                return nxt
            rho = nxt
        return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                f"{ph.id}: density inversion did not converge"))

    def density(self, p: float, t: float):
        ph = self._phase_at(p, t)
        if isinstance(ph, st.Stop):
            return ph
        from solver import material_joins as mj
        if self._taper_join(ph) is not None or mj.preferred_source(self, self.phases.index(ph)) is not None:
            # 68 N44: a joined phase answers from its join everywhere;
            got = self.state(p, t)                         # state() resets self.notes (68 on 2fb7cacf): read notes
                                                           # from state()'s own return, never after density()
            return got if isinstance(got, st.Stop) else got[0]
        return self._phase_density(ph, p, t)

    def _stencil_bounds(self, ph, p):
        """Legacy Material.stencil_bounds: the (lo, hi] interval holding p between phase bounds and set seams."""
        lo, hi = 0.0, math.inf
        bs = [ph.p_min, ph.p_max] + [b for s in ph.sets for b in (s.p_min, self._set_top(s))]
        for b in bs:
            if 0.0 < b < math.inf:
                if b < p:
                    lo = max(lo, b)
                else:
                    hi = min(hi, b)
        return lo, hi

    def dtdp(self, p: float, t: float):
        """Legacy interior._adiabatic_dtdp for a phase with thermal constants: γT/K_S, K_S = K_T + (∂P/∂T)_V·γ·T, K_T the
        stencil difference of the density path inside the phase's (lo, hi] interval (C157)."""
        if t <= 0.0:
            return 0.0
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        ph = self._phase_at(pe, t)
        if isinstance(ph, st.Stop):
            return ph
        from solver import material_joins as mj
        if self._taper_join(ph) is not None or mj.preferred_source(self, self.phases.index(ph)) is not None:   # N44
            got = self.state(p, t)
            return got if isinstance(got, st.Stop) else got[1]
        if ph.library is not None:                 # (dT/dP)_S = αT/(ρc_P) from the library, checked against its Js
            return self._library(ph, pe, t, "dtdp")
        rho = self._phase_density(ph, pe, t)
        if isinstance(rho, st.Stop):
            return rho
        gamma = self.gruneisen(ph, pe, rho, t)
        if isinstance(gamma, st.Stop):
            return gamma
        if gamma <= 0.0:
            return 0.0
        h = pe * 1e-4
        p_lo, p_hi = pe - h, pe + h
        if p_hi > ph.p_max:
            p_hi = ph.p_max
            p_lo = min(p_lo, p_hi - 2.0 * h)
        lo_b, hi_b = self._stencil_bounds(ph, pe)
        lo_b = math.nextafter(lo_b, math.inf) if lo_b > 0.0 else lo_b
        if p_hi > hi_b:
            p_hi = hi_b
            p_lo = max(min(p_lo, p_hi - 2.0 * h), lo_b)
        if p_lo < lo_b:
            p_lo = lo_b
            p_hi = min(max(p_hi, p_lo + 2.0 * h), hi_b)
        d_hi, d_lo = self._phase_density(ph, p_hi, t), self._phase_density(ph, p_lo, t)
        for d in (d_hi, d_lo):
            if isinstance(d, st.Stop):
                return d
        if d_hi <= d_lo:
            return 0.0
        k_t = rho * (p_hi - p_lo) / (d_hi - d_lo)
        dpdt = self._dpdt_v(ph, t, pe)
        if isinstance(dpdt, st.Stop):
            return dpdt
        k_s = k_t + dpdt * gamma * t
        return gamma * t / max(k_s, 1.0)

    def porosity(self, p: float) -> float:
        return 0.0

    def _blend_residual(self, pi, join):
        """A blend's c_P Maxwell bound, computed once per view on the join's grid (material_joins.blend_cp_residual)."""
        key = (pi, id(join))
        if key not in self._cache("_source_engines"):
            from solver import material_joins as mj
            self._cache("_source_engines")[key] = mj.blend_cp_residual(self, pi, join)
        return self._cache("_source_engines")[key]

    def _k_join(self, ph):
        pi = self.phases.index(ph)
        for j in self.record["phases"][pi].get("joins_within", ()):
            if j["kind"] == "k_join":                         # the (c) rule: ρ joined, α and c_P from B (PFN1)
                return pi, j
        return None

    def _taper_join(self, ph):
        pi = self.phases.index(ph)
        for j in self.record["phases"][pi].get("joins_within", ()):
            if j["kind"] in ("taper", "blend"):              # note 3 A4: both are a P-only V-blend
                return pi, j
        return None

    def _k_join_state(self, ph, kj, pe, t):
        """The (c) join's answer at (pe, T) inside its window: the join (ρ) with B's α and c_P, its band as a
        BandNote. Outside the window None: the phase's other join (today's taper, w = 0 below p_lo and 1 above p_hi)
        answers as before, so nothing outside the window changes (PFN1 §2). Above the join's t_hi the source named by
        `above_t_hi`, where declared, answers alone (2-24); without the key the join refuses there."""
        from solver import material_kjoin as mk
        pi, j = kj
        _a, b = j["between"]
        if not mk.in_window(j, pe):
            return None
        if "above_t_hi" in j and t > float(j["t_hi"]):
            from solver import material_joins as mj
            got = mj.source_state(self, pi, j["above_t_hi"], pe, t)
            return got if isinstance(got, st.Stop) else (got[0], got[1], tuple(self.notes))
        tj = self._taper_join(ph)
        got = mk.state(self, pi, j, pe, t, self._cache("_kjoin_cache"), taper=None if tj is None else tj[1])
        if isinstance(got, st.Stop):
            return got
        rho, dtdp, note = got
        self.notes.append(BandNote(self.material_id, f"{ph.id} k_join", "relative", note["band"], None,
                                   note["grade"], f"|ρ_join/ρ_{b} − 1| at the state (c rule, PFN1)", None, None,
                                   range=IN_DATA))          # A is read only at p_lo, B in its data (G3)
        return (rho, dtdp, tuple(self.notes))

    def _declared_notes(self, ph, p, t):
        """Declared notes of a phase whose box holds (P, T) ride with the answer (c8: IAPWS-06 below 100 K)."""
        pi = self.phases.index(ph)
        for n in self.record["phases"][pi].get("notes", ()):
            b = n["box"]
            if b["p_min"] <= p <= b["p_max"] and b.get("t_min", -math.inf) <= t <= b.get("t_max", math.inf):
                self.notes.append(DeclaredNote(self.material_id, ph.id, n["text"], IN_DATA))   # a record's caveat in its box

    def phase_read(self, p: float, t: float):
        """The phase `state(p, t)` reads (its id), or the Stop it meets; the switch-over notes collector's question."""
        ph = self._phase_at(max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop), t)
        return ph if isinstance(ph, st.Stop) else ph.id

    def state(self, p: float, t: float, guess_rho=None):
        self.notes.clear()
        # review 2 M-C1a-04: every read of this state at the P its phase is chosen at, max(P, p_stop) (1 bar at P ≤ 0),
        # as legacy reads ρ and as this view's dtdp already does; a read at P ≤ 0 no longer reaches log(0)
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        return self._state_of(self._phase_at(pe, t), p, t, pe, guess_rho)

    def served_state(self, p: float, t: float):
        """2-38 note 1: the declared `state` of the phase this record's field chooses at (p, t), the phase the density
        read uses; the chooser's Stop where it refuses. A subclass that does not override this is a named error
        (`lid_view_has_no_state`): its record is not a phase field to choose from."""
        from solver import served_state as ss
        if type(self) is not RecordView:
            # AssemblageView and BasalView (material_assemblage.py, whose blob the assemblage tables' build stamp pins, so
            # it takes no edit here) are answered by exact type: their single-phase record's state. Any other subclass
            # without its own override is the named error (note 1, 8b)
            from solver import material_assemblage as ma
            if type(self) in (ma.AssemblageView, ma.BasalView):
                return ss.single(self, self.record)
            return ss.no_state(self, f"{type(self).__name__} does not override served_state")
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        ph = self._phase_at(pe, t)
        if isinstance(ph, st.Stop):
            return ph
        return next(x["state"] for x in self.record["phases"] if x["id"] == ph.id)

    def solid_density(self, phase_id, p, t):
        """ρ of one named phase as this record reads it (its joins included), whatever the field says at (P, T): the solid
        side of a melting segment (impl note 10 item 4). Leaves this view's notes as they were. A Stop where it refuses."""
        ph = next(x for x in self.phases if x.id == phase_id)
        if self._k_join(ph) is None and self._taper_join(ph) is None:      # one source: its own eos
            got = self.phase_props(phase_id, p, t)
            return got if isinstance(got, st.Stop) else got["rho"]
        kept = list(self.notes)
        self.notes.clear()
        try:
            got = self._state_of(ph, p, t, p, None)
        finally:
            self.notes[:] = kept
        return got if isinstance(got, st.Stop) else got[0]

    def solid_cp(self, phase_id, p, t):
        """c_P of one named phase from its own eos at (P, T); a Stop where that cannot give it."""
        got = self.phase_props(phase_id, p, t)
        lib = next(x for x in self.phases if x.id == phase_id).library
        if not isinstance(got, st.Stop) or not isinstance(lib, _EvaluatorPhase):
            return got if isinstance(got, st.Stop) else got["c_p"]
        try:
            x = lib.ev.at(p, t)
        except (ValueError, ZeroDivisionError, OverflowError):
            return got
        return x["c_v"] + t * x["dpdt_v"] ** 2 / (x["density"] * x["k_t"]) if "c_v" in x else got

    def _state_of(self, ph, p, t, pe, guess_rho):
        if not isinstance(ph, st.Stop):
            self._declared_notes(ph, p, t)
            if pe != p:                                    # review 2 C1 (r2 214f37c0): the clamp is said, not silent
                self.notes.append(DeclaredNote(self.material_id, ph.id, CLAMP_NOTE.format(
                    pe=pe, why="the asked P is ≤ 0, read at 1 bar or p_stop" if p <= 0.0 else "the asked P lies below "
                                                                                              "p_stop"),
                                                       DECLARED_EXTENSION))      # range-flag: read at another P
            from solver import material_joins as mj
            pref = mj.preferred_source(self, self.phases.index(ph))
            if pref is not None and self._taper_join(ph) is None:     # values from the cross-check's preferred source
                got = mj.source_state(self, self.phases.index(ph), pref, pe, t)
                if isinstance(got, st.Stop):
                    return got
                return (got[0], got[1], tuple(self.notes))
            kj = self._k_join(ph)
            if kj is not None:
                got = self._k_join_state(ph, kj, pe, t)
                if got is not None:
                    return got
            tj = self._taper_join(ph)
            if tj is not None:                             # impl note 4 item 1: the phase's value comes from its sources
                from solver import material_joins as mj
                got = mj.taper_state(self, tj[0], tj[1], pe, t)
                if isinstance(got, st.Stop):
                    return got
                rho, dtdp, note = got
                if note is not None:
                    parts = []
                    if "blended" in note["grade"]:
                        parts.append("full |Δρ|/ρ across the taper zone (note 4)")
                    if "extrapolated in T" in note["grade"]:
                        parts.append("extrapolation in T beyond the measured data range; error = its difference from "
                                     "the other source at the same state (note 4 item 1.4)")
                    origin = "; ".join(parts)
                    dte = dto = None
                    if tj[1]["kind"] == "blend" and "blended" in note["grade"]:      # 68 on 924e9336: kept out of ρ
                        dte = self._blend_residual(tj[0], tj[1])
                        dto = ("relative error on (dT/dP)_S from c_P's Maxwell residual (impl note 3 A4 item 3), "
                               "bound max|R|·ΔP_overlap/c_P over the join's grid")
                    # range-flag: the T-extrapolation join's read left the measured range; a blend sits inside both
                    self.notes.append(BandNote(self.material_id, f"{ph.id} {tj[1]['kind']}", "relative", note["band"],
                                               None, note["grade"], origin, dte, dto,
                                               range=DECLARED_EXTENSION if "extrapolated" in note["grade"] else IN_DATA))
                return (rho, dtdp, tuple(self.notes))
        rho = self.density(pe, t)
        if isinstance(rho, st.Stop):
            return rho
        g = self.dtdp(p, t)
        if isinstance(g, st.Stop):
            return g
        return (rho, g, tuple(self.notes))

    # boundaries ───────────────────────────────────────────────────────────────────────────────────────────────────
    def seams(self) -> tuple:
        """Pressures where the integrand changes piece: phase windows and thermal-set seams (finite, > 0). A window that
        ends at b and one that opens at the next float (h2o's water1 and water2, 2-24) meet in one seam, kept at the
        upper value: there the read is already the new side's. A joined liquid (design note 8) has no seam inside it: only
        the top of its whole range counts. Ice VI's window ends at the same 2.3 GPa, past its own field (2.216).
        That pressure is dropped for every phase of the record: a solid whose field really changes there needs its seam back."""
        out, top = set(), max((ph.p_max for ph in self.phases if ph.id in self._joined), default=0.0)
        inner = {_v(j["p"]) for j in self.record.get("source_joins", ())}
        for ph in self.phases:
            for b in [x for x in (ph.p_min, ph.p_max) if ph.id not in self._joined or x >= top] + [x for s in ph.sets for x in (s.p_min, self._set_top(s))]:
                if 0.0 < b < math.inf:
                    out.add(b)
        return tuple(b for b in sorted(out - inner) if math.nextafter(b, math.inf) not in out)

    def onset_curves(self, p: float, t: float) -> list:
        """Legacy's signature (eos.Material.onset_curves → [(name, T_on)]) for the graze monitor and onset events
        (switch-over registration §2 item 3; 68 N63). A record declares no onset data today (the schema has no key for
        it, so a record that tried would STOP at load as an unknown key); c8's onset shape lands with the first
        silicate record."""
        return []

    def source_seams(self) -> tuple:
        """Declared source seams in T (phase-2 design note 5): (t, (lower id, upper id)). Never in transitions()."""
        return tuple((_v(sm["t"]), tuple(sm["between"])) for sm in self.record.get("source_seams", ()))

    def phase_props(self, phase_id, p, t):
        """ρ, α, c_P of one named phase's own library or evaluator eos at (P, T), whatever the field says there (a
        source seam compares the two sides at its t). A Stop when that eos cannot give them."""
        ph = next((x for x in self.phases if x.id == phase_id), None)
        lib = None if ph is None else ph.library
        try:
            if isinstance(lib, ml.LibraryPhase):
                x = lib.at(p, t)
                return {"rho": x["rho"], "alpha": x["alpha"], "c_p": x["c_p"]}
            if isinstance(lib, _EvaluatorPhase):
                x = lib.ev.at(p, t)
                if "alpha" in x and "c_p" in x:
                    return {"rho": x["density"], "alpha": x["alpha"], "c_p": x["c_p"]}
        except (ml.LibraryOutOfRange, ValueError, ZeroDivisionError, OverflowError) as e:
            return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data", str(e)))
        return st.Stop("refused", RecordRefusal(self.material_id, p, t, "input.material_out_of_data",
                                                f"{phase_id}: a seam reads a library or evaluator phase giving α and c_P"))

    def transitions(self) -> tuple:
        """Declared univariant boundaries (design §I): (between, kind, curve). Source seams are never listed here."""
        return tuple((tuple(b["between"]), b["kind"], b["curve"]) for b in self.boundaries)

    def melt_segments(self) -> tuple:
        """The melting transitions crossed with their latent heat (`crossing: coexistence`; impl note 10 item 3): one
        (liquid ids in record order, solid id, curve, lead) per curve and solid. `lead`: None, or the library leg below
        that one, (liquid id, solid id, its curve), one melting with it (design note 7)."""
        out, lead = [], {up: (liq, low, b["curve"]) for b in self.boundaries if (j := melt_joint(self.record, b)) is not None
                         for _tp, liq, low, up in (j,)}
        for b in self.boundaries:
            if b.get("crossing") != "coexistence" or b["curve"]["form"] == "library":
                continue
            liq, sol = b["between"]
            hit = next((x for x in out if x[1] == sol and x[2] == b["curve"]), None)
            if hit is None:
                out.append([[liq], sol, b["curve"]])
            else:
                hit[0].append(liq)
        return tuple((tuple(a), s, c, lead.get(s)) for a, s, c in out)


def melt_joint(rec, b):
    """Design note 7: where the library crossing `b` hands over to a simon crossing of the same liquid: (the declared
    triple point of the three, liquid id, b's solid, the simon one's solid); None when b is no such leg or meets none."""
    if b.get("crossing") != "coexistence" or b["curve"]["form"] != "library":
        return None
    liq, low = b["between"]
    for x in rec["boundaries"]:
        if x.get("crossing") != "coexistence" or x["curve"]["form"] != "simon" or x["between"][0] != liq:
            continue
        up, first = x["between"][1], x["curve"]["branches"][0]
        for tp in rec.get("triple_points", ()):
            if set(tp["phases"]) == {liq, low, up} and _v(tp["p"]) == _v(first["p0"]) and _v(tp["t"]) == _v(first["t0"]) \
                    and abs(_v(b["curve"]["t_max"]) - _v(tp["t"])) <= tp["tolerance"]["dt"]:
                return tp, liq, low, up
    return None


def alloy_view(record, weights, t_pot: float, p_stop: float = 0.0):
    """The view of an alloy_mix record (iron-alloy record post-freeze note 2 §5): built from the registry record and the
    layer's mass fractions by solver/alloy_mix.py, read through the legacy core path (A3's bit parity); a record whose
    phase declares an alloy_hp block is built by solver/alloy_hp.py's HpView instead (core-alloy registration). Not a RecordView:
    RecordView re-implements the legacy formulas over its own `_Phase`, and its bits are not the legacy core's."""
    from solver import alloy_mix
    if any("alloy_hp" in ph["eos"] for ph in record["phases"]):     # core-alloy registration: keyed on the declared block
        from solver import alloy_hp
        return alloy_hp.HpView(record, weights, t_pot, p_stop)
    return alloy_mix.AlloyMixView(record, weights, t_pot, p_stop)
