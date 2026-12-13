# 고압 철 합금 기록(fe_alloy_hp)의 평가기 — 51 GPa 이하는 alloy_mix 의 두 앵커 함수를 그대로 불러 2a 와 비트 일치, 그 위는 51·136·329 GPa 마디의 틀과 공용 이음매 잇개로 이은 열, 329 GPa 위는 Ichikawa 2014 EoS (핵 합금 등록 §0–§6)
"""The evaluator of the fe_alloy_hp record (core-alloy registration, artifacts rewrite/core-alloy-hp-registration.frozen.md,
ed. 5 with post-freeze note 1).

At or below the join node (51 GPa) every quantity is alloy_mix's own two-anchor answer, read by calling alloy_mix's
functions unchanged on the record's 19/35 GPa anchors: the operation order is the A1 reference (2a, blob faa2b25c), so
nothing here re-derives it. Above the join node:

- the frame (T_path, α, C_V, the pure-Fe path ln ρ) is a C¹ cubic Hermite per segment over the nodes 51 → 136 → 329 GPa
  (§2); the 51 GPa node is 2a's own answer and P-slope there, read from alloy_mix at p = join_p;
- above 329 GPa pure Fe is the end member's EoS (Ichikawa, Tsuchiya & Tange 2014) on the continued T_path: ρ, and from
  ed. 4 on α and C_V too (§2);
- each light row's column b (and S's a) is joined on 51–136 GPa by the shared seam joiner (solver/seam_join.py) on
  u = column/ρ_path between 2a's value and slope at 51 GPa and the registered node and node slope at 136 GPa (§3.2), is a
  Hermite on 136–329 GPa, and linear above 329 GPa (§2); Si is k·S below 136 GPa (§5.1), Ni is equal-volume (§5.2).

Units above the join node: P in GPa, ρ and the columns in g/cm³ (as the registration and its prototype print them); the
boundary converts to the engine's Pa and kg/m³. Derivatives of the end member's EoS are taken by complex step (the
imaginary part of f(x + ih)/h, h = 1e-30): exact to rounding, with no truncation term, so A3's 1e-9 line is met
analytically at 329 GPa. The EoS's volume at (P, T) is one Newton solve per read on its own isotherm (no phase edge is
located, so no boundary-precision cost: one solve per read above 329 GPa, and one per node at build time).
"""
from __future__ import annotations

import cmath
import math
from dataclasses import dataclass

from solver import alloy_mix as am
from solver.seam_join import SeamJoin

eos = am.eos

_KB = 1.380649e-23
_NA = 6.02214076e23
_H = 1e-30                       # the complex step


def _v(c) -> float:
    return am._v(c)


# ── the end member: Ichikawa, Tsuchiya & Tange 2014, eq (1)-(5), Table 2 (§1.1) ──────────────────────────────────────
@dataclass(frozen=True)
class EndMember:
    """P(V, T) = P_Vinet(V) + γ(V)/V · (E_th(V, T) − E_th(V, T0)), E_th = 3k(T + e0 (V/V0)^g T²), γ = γ0(1 + a((V/V0)^b − 1));
    V in Å³/atom, P in GPa. Its first derivatives are closed form; ∂²P/∂V² is the complex step of the closed-form ∂P/∂V."""
    v0: float                    # Å³/atom
    k0: float                    # GPa
    k0p: float
    gamma0: float
    a: float
    b: float
    e0: float                    # 1/K
    g: float
    t0: float                    # K, the reference isotherm
    molar_mass: float            # kg/mol

    _C = 3.0 * _KB * 1e30 * 1e-9            # 3k [J/K] per Å³ → GPa

    def _gam(self, v):
        r = v / self.v0
        return self.gamma0 * (1.0 + self.a * (r ** self.b - 1.0)), self.gamma0 * self.a * self.b * r ** self.b / v

    def pressure(self, v, t):
        r = v / self.v0
        x = r ** (1.0 / 3.0)
        eta = 1.5 * (self.k0p - 1.0)
        p0 = 3.0 * self.k0 * (1.0 - x) / x ** 2 * cmath.exp(eta * (1.0 - x)).real if not isinstance(v, complex) else \
            3.0 * self.k0 * (1.0 - x) / x ** 2 * cmath.exp(eta * (1.0 - x))
        gam, _ = self._gam(v)
        return p0 + self._C * gam / v * ((t - self.t0) + self.e0 * r ** self.g * (t * t - self.t0 * self.t0))

    def dp_dv(self, v, t):
        r = v / self.v0
        x = r ** (1.0 / 3.0)
        eta = 1.5 * (self.k0p - 1.0)
        ex = cmath.exp(eta * (1.0 - x))
        if not isinstance(v, complex):
            ex = ex.real
        df_dx = ex * (-x ** -2 - 2.0 * (1.0 - x) * x ** -3 - eta * (1.0 - x) * x ** -2)
        dp0 = 3.0 * self.k0 * df_dx * x / (3.0 * v)
        gam, dgam = self._gam(v)
        a_, da = gam / v, dgam / v - gam / v ** 2
        rg = r ** self.g
        return dp0 + self._C * ((t - self.t0) * da + self.e0 * (t * t - self.t0 * self.t0) * (da * rg + a_ * self.g * rg / v))

    def dp_dt(self, v, t):
        gam, _ = self._gam(v)
        return self._C * gam / v * (1.0 + 2.0 * self.e0 * (v / self.v0) ** self.g * t)

    def d2p(self, v, t) -> tuple:
        """(P_VV, P_VT, P_TT): P_VV the complex step of dp_dv; P_VT and P_TT closed form."""
        p_vv = self.dp_dv(v + 1j * _H, t).imag / _H
        r = v / self.v0
        gam, dgam = self._gam(v)
        a_, da = gam / v, dgam / v - gam / v ** 2
        rg = r ** self.g
        p_vt = self._C * (da * (1.0 + 2.0 * self.e0 * rg * t) + a_ * 2.0 * self.e0 * self.g * rg * t / v)
        p_tt = self._C * a_ * 2.0 * self.e0 * rg
        return p_vv, p_vt, p_tt

    def volume(self, p: float, t: float) -> float:
        """V at (P, T): Newton on P(V, T) − P with the closed-form dP/dV (one solve per read; no phase edge is sought)."""
        v = 8.0
        for _ in range(100):
            nxt = v - (self.pressure(v, t) - p) / self.dp_dv(v, t)
            if abs(nxt - v) <= 1e-15 * v:
                return nxt
            v = nxt
        raise ValueError(f"end member: no volume at P {p} GPa, T {t} K")

    def rho(self, v):
        return self.molar_mass / _NA / (v * 1e-30) / 1000.0          # g/cm³

    def state(self, p: float, t: float, dt_dp: float = 0.0) -> dict:
        """At (P, T) [GPa, K]: ρ [g/cm³], K_T [GPa], α [1/K], C_V [J/kg/K], and, along a path with dT/dP = dt_dp, the
        P-slopes of ln ρ, α and C_V (closed form through the implicit V(P, T))."""
        v = self.volume(p, t)
        p_v, p_t = self.dp_dv(v, t), self.dp_dt(v, t)
        p_vv, p_vt, p_tt = self.d2p(v, t)
        k = -v * p_v
        alpha = p_t / k
        cc = 3.0 * _KB * _NA / self.molar_mass
        rg = (v / self.v0) ** self.g
        c_v = cc * (1.0 + 2.0 * self.e0 * rg * t)
        dv_dp = 1.0 / p_v - p_t / p_v * dt_dp                         # (∂V/∂P)_T + (∂V/∂T)_P · dT/dP
        k_v, k_t_ = -p_v - v * p_vv, -v * p_vt
        a_v = (p_vt * k - p_t * k_v) / k ** 2
        a_t = (p_tt * k - p_t * k_t_) / k ** 2
        cv_v, cv_t = cc * 2.0 * self.e0 * self.g * rg * t / v, cc * 2.0 * self.e0 * rg
        return {"v": v, "rho": self.rho(v), "k_t": k, "alpha": alpha, "c_v": c_v,
                "dlnrho": 1.0 / k - alpha * dt_dp,
                "dalpha": a_v * dv_dp + a_t * dt_dp, "dc_v": cv_v * dv_dp + cv_t * dt_dp}


def end_member_of(block) -> EndMember:
    e = block
    return EndMember(*(_v(e[k]) for k in ("v0", "k0", "k0p", "gamma0", "a", "b", "e0", "g", "t0", "molar_mass")))


def herm(p, x0, x1, y0, y1, m0, m1) -> tuple:
    """the cubic Hermite on [x0, x1] → (value, slope)"""
    h = x1 - x0
    u = (p - x0) / h
    h00, h10, h01, h11 = 2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u, -2 * u ** 3 + 3 * u ** 2, u ** 3 - u ** 2
    d00, d10, d01, d11 = (6 * u ** 2 - 6 * u) / h, 3 * u ** 2 - 4 * u + 1, (-6 * u ** 2 + 6 * u) / h, 3 * u ** 2 - 2 * u
    return h00 * y0 + h10 * h * m0 + h01 * y1 + h11 * h * m1, d00 * y0 + d10 * m0 + d01 * y1 + d11 * m1


# ── the rule above the join node (§0, §2, §3.2, §5) ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class HpRow:
    element: str
    kind: str                    # "quadratic" (S: a and b) or "constant"
    slopes: tuple                # ∂ln ρ/∂X at the nodes (Ichikawa & Tsuchiya 2020 Table 1), or the equal-volume value
    scaled_by: str | None        # Si: the row whose column it scales below the 136 GPa node (§5.1)
    knot_a: float | None         # GPa above the join node, S's a column only
    knot_b: float                # GPa above the join node
    c_max_hp: float              # the sampled end above the join node (§1.2): a whole-alloy mole fraction, or
    end_basis: str               # "mole_fraction", or "ratio_to_fe" (Ni: Ni/(Fe + Ni), post-freeze note 3)


class Rule:
    """The record's frame and columns above the join node, built once from the record and alloy_mix's own answers at
    the join node (§0: «a join node whose values and P-slopes are 2a's own answer at 51 GPa on 2a's path»)."""

    def __init__(self, alloy: am.Alloy, block):
        self.alloy = alloy
        self._eos_memo = {}
        self.em = end_member_of(block["end_member"])
        self.pj_pa = _v(block["join_p"])
        self.pj = self.pj_pa / 1e9
        nodes = block["nodes"]
        self.pn = tuple(_v(n["p"]) / 1e9 for n in nodes)          # 136, 329 GPa
        self.tn = tuple(_v(n["t"]) for n in nodes)
        self.p_ceiling = _v(block["p_ceiling"])
        self.p_judgment_above = _v(block["p_judgment_above"])
        self.t_domain = (_v(block["t_domain"]["t_min"]), _v(block["t_domain"]["t_max"]))
        self.half_width = _v(block["half_width"]) / 1e9
        self.texts = dict(block["texts"])
        by_el = {r["element"]: r for r in block["rows"]}
        self.rows = tuple(HpRow(r.element, r.kind, tuple(_v(s) for s in by_el[r.element]["slopes"]),
                                by_el[r.element].get("scaled_by"),
                                _v(by_el[r.element]["knot_a"]) / 1e9 if "knot_a" in by_el[r.element] else None,
                                _v(by_el[r.element]["knot_b"]) / 1e9,
                                _v(by_el[r.element].get("c_max_hp") or by_el[r.element]["ratio_to_fe_max_hp"]),
                                "mole_fraction" if "c_max_hp" in by_el[r.element] else "ratio_to_fe")
                          for r in alloy.rows)
        al, pj = alloy, self.pj_pa
        # the join node: alloy_mix's own answer at p = join_p (Pa → GPa slopes ×1e9)
        lp, dlp = am.fe_path(al, pj)
        t51, dt51 = am._line(al, al.t[0], al.t[1], pj)
        a51, da51 = am._line(al, al.alpha[0], al.alpha[1], pj)
        c51, dc51 = am._line(al, al.c_v[0], al.c_v[1], pj)
        p0, p1 = self.pj, self.pn[0]
        p2 = self.pn[1]
        # T_path: node slopes 2a's line, then the chords (§2)
        self.t_nodes = (t51, self.tn[0], self.tn[1])
        self.t_slopes = (dt51 * 1e9, (self.tn[1] - t51) / (p2 - p0), (self.tn[1] - self.tn[0]) / (p2 - p1))
        s136 = self.em.state(p1, self.tn[0], self.t_slopes[1])
        s329 = self.em.state(p2, self.tn[1], self.t_slopes[2])
        self.node_states = (s136, s329)
        # α and C_V: 2a's line slope at 51, the chord 51→329 at 136, the EoS's own slope at 329 (§2, ed. 4)
        self.a_nodes = (a51, s136["alpha"], s329["alpha"])
        self.a_slopes = (da51 * 1e9, (s329["alpha"] - a51) / (p2 - p0), s329["dalpha"])
        self.c_nodes = (c51, s136["c_v"], s329["c_v"])
        self.c_slopes = (dc51 * 1e9, (s329["c_v"] - c51) / (p2 - p0), s329["dc_v"])
        # the pure-Fe path ln ρ [ln kg/m³]: node slopes 1/K_T − α·T_path′ (2a's own d ln ρ_path/dP at 51)
        self.l_nodes = (lp, math.log(s136["rho"] * 1e3), math.log(s329["rho"] * 1e3))
        self.l_slopes = (dlp * 1e9, s136["dlnrho"], s329["dlnrho"])
        # the columns [g/cm³ per mole fraction]
        self.cols = {}
        rho_n = (s136["rho"], s329["rho"])
        for r, row in zip(al.rows, self.rows):
            parts = ("a", "b") if r.kind == "quadratic" else ("b",)
            for part in parts:
                k = parts.index(part)
                v51, s51 = am._line(al, r.drho[0][k], r.drho[1][k], pj)
                s51 *= 1e9
                if part == "a":
                    n136, n329 = 0.0, 0.0
                else:
                    n136, n329 = rho_n[0] * row.slopes[0], rho_n[1] * row.slopes[1]
                m136, m329 = (n329 - v51) / (p2 - p0), (n329 - n136) / (p2 - p1)
                if part == "a":
                    m329 = 0.0
                self.cols[(row.element, part)] = (v51, s51, n136, n329, m136, m329)
        self.joins = {}
        for row in self.rows:
            if row.scaled_by is not None:
                continue
            for part, knot in (("b", row.knot_b), ("a", row.knot_a)):
                if (row.element, part) not in self.cols:
                    continue
                v51, s51, n136, n329, m136, _m329 = self.cols[(row.element, part)]
                self.joins[(row.element, part)] = self._join(v51, s51, n136, m136, knot)
        for row in self.rows:
            if row.scaled_by is not None:
                ref = next(r for r in self.rows if r.element == row.scaled_by)
                k = row.slopes[0] / ref.slopes[0]
                _v51, _s51, b136s, _n329s, m136s, _m329s = self.cols[(ref.element, "b")]
                n329 = rho_n[1] * row.slopes[1]
                n136 = k * b136s
                self.cols[(row.element, "b")] = (None, None, n136, n329, k * m136s, (n329 - rho_n[0] * row.slopes[0]) / (p2 - p1))
                self.joins[(row.element, "b")] = ("scaled", row.scaled_by, k)

    def _join(self, v51, s51, n136, m136, knot):
        p0, p1 = self.pj, self.pn[0]
        l0, d0 = self.path(p0)
        l1, d1 = self.path(p1)
        r0, r1 = math.exp(l0) / 1e3, math.exp(l1) / 1e3
        u0, u1 = v51 / r0, n136 / r1
        left = lambda _p: (u0, s51 / r0 - u0 * d0)          # noqa: E731
        right = lambda _p: (u1, m136 / r1 - u1 * d1)        # noqa: E731
        return SeamJoin.between(left, right, p0, p1, p0 + knot, self.half_width)

    # -- the frame, P in GPa
    def _seg(self, p, nodes, slopes):
        pp = (self.pj,) + self.pn
        i = 0 if p <= pp[1] else 1
        return herm(p, pp[i], pp[i + 1], nodes[i], nodes[i + 1], slopes[i], slopes[i + 1])

    def tpath(self, p):
        if p > self.pn[1]:
            return self.t_nodes[2] + self.t_slopes[2] * (p - self.pn[1]), self.t_slopes[2]
        return self._seg(p, self.t_nodes, self.t_slopes)

    def _eos(self, p):
        """the end member on the path at P > 329 GPa, memoised per P (T_path is fixed, so the state is P's alone)"""
        s = self._eos_memo.get(p)
        if s is None:
            t, dt = self.tpath(p)
            s = self._eos_memo[p] = self.em.state(p, t, dt)
            if len(self._eos_memo) > 100000:
                self._eos_memo.clear()
        return s

    def alpha(self, p):
        if p > self.pn[1]:
            s = self._eos(p)
            return s["alpha"], s["dalpha"]
        return self._seg(p, self.a_nodes, self.a_slopes)

    def c_v(self, p):
        if p > self.pn[1]:
            s = self._eos(p)
            return s["c_v"], s["dc_v"]
        return self._seg(p, self.c_nodes, self.c_slopes)

    def path(self, p):
        """pure Fe on the path: (ln ρ [ln kg/m³], d/dP [1/GPa])"""
        if p > self.pn[1]:
            s = self._eos(p)
            return math.log(s["rho"] * 1e3), s["dlnrho"]
        return self._seg(p, self.l_nodes, self.l_slopes)

    def column(self, element, part, p):
        """(value, slope) of a column at P > join node [g/cm³ per mole fraction, per GPa]"""
        j = self.joins.get((element, part))
        v51, s51, n136, n329, m136, m329 = self.cols[(element, part)]
        if p <= self.pn[0]:
            if isinstance(j, tuple) and j[0] == "scaled":
                b, db = self.column(j[1], "b", p)
                return j[2] * b, j[2] * db
            lp, dlp = self.path(p)
            rp = math.exp(lp) / 1e3
            u, du = j.value(p), j.slope(p)
            return u * rp, (du + u * dlp) * rp
        if p <= self.pn[1]:
            return herm(p, self.pn[0], self.pn[1], n136, n329, m136, m329)
        return n329 + m329 * (p - self.pn[1]), m329

    def drho(self, x, p):
        """Δρ [kg/m³] and its P-slope [per GPa], rows in the record's order (the first row starts the total, as
        alloy_mix.drho)"""
        d = dd = None
        for r, c in zip(self.alloy.rows, x):
            if r.kind == "quadratic":
                a, da = self.column(r.element, "a", p)
                b, db = self.column(r.element, "b", p)
                t, dt = b * c + a * c * c / 2.0, db * c + da * c * c / 2.0
            else:
                v, dv = self.column(r.element, "b", p)
                t, dt = v * c, dv * c
            d, dd = (t, dt) if d is None else (d + t, dd + dt)
        return d * 1e3, dd * 1e3

    def ln_rho(self, x, p, t):
        """(ln ρ [ln kg/m³], (∂ln ρ/∂P)_T [per GPa]) at P [GPa], T [K] (t None or ≤ 0: on the path, the shared
        sentinel)"""
        lp, dlp = self.path(p)
        tp, dtp = self.tpath(p)
        al, dal = self.alpha(p)
        t = tp if t is None or t <= 0.0 else t
        d, dd = self.drho(x, p)
        rp = math.exp(lp)
        br = 1.0 + d / rp
        if not br > 0.0:
            raise eos.PhaseGap("fe_alloy_hp", p * 1e9, self.alloy.text("phase_gap").format(br=br))
        return lp - al * (t - tp) + math.log(br), dlp - dal * (t - tp) + al * dtp + (dd - d * dlp) / rp / br


def rule_of(record) -> Rule:
    ph = record["phases"][0]
    return Rule(am.alloy_of(record), ph["eos"]["alloy_hp"])


LIGHT = ("S", "O", "C", "H", "Si")              # §8 (c): the light rows; Ni is kept in the comparison


def row_terms(phase, p) -> tuple:
    """each row's Δρ term at P [Pa] (b·c, + a·c²/2 for S), in g/cm³: ρ(x) − ρ(x with that row zeroed) has its sign, since
    ρ = ρ_path·exp(−α(T − T_path))·(1 + Δρ/ρ_path) and the other factors are the same (§8 (c), A5b)"""
    al, x = phase.alloy, phase.x
    out = []
    for i, (r, c) in enumerate(zip(al.rows, x)):
        if phase._hp(p):
            k = phase.rule
            b = k.column(r.element, "b", p / 1e9)[0]
            a = k.column(r.element, "a", p / 1e9)[0] if r.kind == "quadratic" else 0.0
        else:
            b = am._line(al, r.drho[0][-1], r.drho[1][-1], p)[0]
            a = am._line(al, r.drho[0][0], r.drho[1][0], p)[0] if r.kind == "quadratic" else 0.0
        out.append((r.element, c, b * c + a * c * c / 2.0))
    return tuple(out)


@dataclass(frozen=True)
class HpPhase(am.AlloyMixPhase):
    """alloy_mix's phase at or below the join node (every method delegates there), the Rule above it, and the
    run-time class-(c) checks at the answer's own (x, P, T) (§8 (c), A5b) on every read of ln ρ."""
    rule: Rule = None

    def _hp(self, p) -> bool:
        return p > self.rule.pj_pa

    def _refuse(self, p, key, **kw):
        raise eos.PhaseGap(self.name, p, self.rule.texts[key].format(**kw))

    def ln_rho(self, p, t):
        """t None or 0.0: the shared «on the path» sentinel (T_path); t < 0: refused (§8 (c), directing 12-12 Q1).
        The end member is only ever evaluated on T_path, so no T ≤ 0 reaches it."""
        self._t_checks(p, t)
        if not self._hp(p):
            v, s = super().ln_rho(p, t)
        else:
            v, s = self.rule.ln_rho(self.x, p / 1e9, t)
            s *= 1e-9
        self._c_checks(p, s)
        return v, s

    def _c_checks(self, p, dlnrho):
        if not dlnrho > 0.0:
            self._refuse(p, "c_kt")
        if not self.alpha_at(p) > 0.0:
            self._refuse(p, "c_alpha")
        if not self.c_v_at(p) > 0.0:
            self._refuse(p, "c_cv")
        terms = row_terms(self, p)
        light = [(e, c, t) for e, c, t in terms if e in LIGHT and c > 0.0]
        if light and not sum(t for _e, _c, t in light) < 0.0:
            self._refuse(p, "c_light")
        for e, _c, t in light:
            if not t < 0.0:
                self._refuse(p, "c_light_row", element=e)

    def density_reach(self, p):
        """the legacy two-value label, its reason naming the §9 zone and each row past its sampled end for that zone
        (directing 12-12 Q2: texts, no grade field, no floor). At or below the join node 2a's own reasons, with the
        0–19 GPa zone named (2a reports the 35–51 GPa zone through its graded_reason)."""
        k, tx = self.rule, self.rule.texts
        if not self._hp(p):
            label, why = super().density_reach(p)
            parts = [why] if why else []
            if p < self.alloy.p[0]:
                parts.insert(0, tx["zone_0_19"])
            return ("graded-extrapolation", " · ".join(parts)) if parts else ("ok", "")
        pg = p / 1e9
        why = []
        if pg <= k.pn[0]:
            why.append(tx["zone_51_136"])
        elif pg > k.p_judgment_above / 1e9:
            why.append(tx["zone_420_500"])
        elif pg > k.pn[1]:
            why.append(tx["zone_329_420"])
        for r, c in zip(k.rows, self.x):
            if c <= 0.0:
                continue
            if r.element == "Ni":
                why.append(tx["ni_above"])
            if r.scaled_by is not None and pg <= k.pn[0]:
                why.append(self.alloy.rows[[q.element for q in self.alloy.rows].index(r.element)].beyond)
            if r.end_basis == "ratio_to_fe":                   # Ni/(Fe + Ni) = c / (1 − Σ of the other rows)
                fe_plus = 1.0 - sum(q for e, q in zip(self.alloy.elements, self.x) if e != r.element)
                ratio = c / fe_plus
                if ratio > r.c_max_hp:
                    why.append(tx["beyond_hp_ratio"].format(element=r.element, ratio=ratio, r_max=r.c_max_hp))
            elif c > r.c_max_hp:
                why.append(tx["beyond_hp"].format(element=r.element, c=c, c_max=r.c_max_hp))
        if why:
            eos.DENSITY_REACH["graded"] += 1
        return ("graded-extrapolation", " · ".join(why)) if why else ("ok", "")

    def check(self, p, t):
        """the hp check entry for an explicit (P, T): T ≤ 0 is refused here (0.0 included: an explicit temperature is
        not the sentinel), then every (c) check of ln_rho at that T (directing 12-12 Q1)"""
        if t is None:
            self._refuse(p, "c_t_missing")
        if not math.isfinite(t):
            self._refuse(p, "c_t_nonfinite")
        if not t > 0.0:
            self._refuse(p, "c_t")
        return self.ln_rho(p, t)

    def alpha_at(self, p):
        return super().alpha_at(p) if not self._hp(p) else self.rule.alpha(p / 1e9)[0]

    def _t_checks(self, p, t):
        """the reader's T checks, shared by every read that takes T (ln_rho, c_v_at): None and 0.0 are the path
        sentinel; NaN or ±inf and a negative T are refused by name at every P (post-freeze note 2)"""
        if t is not None and not math.isfinite(t):
            self._refuse(p, "c_t_nonfinite")
        if t is not None and t < 0.0:
            self._refuse(p, "c_t")

    def c_v_at(self, p=None, t=None):
        if p is not None:
            self._t_checks(p, t)
        if p is None or not self._hp(p):
            return super().c_v_at(p, t)
        return self.rule.c_v(p / 1e9)[0]


def phase(record, x) -> HpPhase:
    """alloy_mix.phase's fields as they are (its probe at 19 GPa reads the delegated branch), with the Rule. A
    composition outside the simplex (Σx ≥ 1 or any x < 0) is refused here (§8 (c))."""
    import dataclasses
    alloy = am.alloy_of(record)
    if any(not c >= 0.0 for c in x) or not sum(x) < 1.0:
        raise eos.PhaseGap(am.phase_name(alloy, tuple(max(c, 0.0) for c in x)), 0.0,
                           dict(record["phases"][0]["eos"]["alloy_hp"]["texts"])["c_composition"])
    base = am.phase(alloy, x)
    return HpPhase(**{f.name: getattr(base, f.name) for f in dataclasses.fields(base)}, rule=_rule_cached(record))


def _rule_cached(record):
    """the record's Rule, built afresh on every phase (no module cache: test_a6_state forbids module-level state, and an
    id key could match a freed record's reused id). Cost: rule_of 0.06 ms per build (directing 12-12, read-cost line)"""
    return rule_of(record)


def material(record, weights):
    """the core material at these mass fractions, as alloy_mix.material builds 2a's: the hp phase in an eos.Material
    with the record's refusal texts (its p_max is the record's ceiling, 500 GPa: above it the Material refuses by name)"""
    alloy = am.alloy_of(record)
    x = am.mole_fractions(alloy, weights)
    ph = phase(record, x)
    name = am.material_name(alloy, weights)
    return eos.Material(
        name, f"{name} · {ph.name}", (ph,),
        fit_composition="-".join([alloy.text("fit_composition_base")]
                                 + [r.element for r, c in zip(alloy.rows, x) if c > 0.0]), role="core",
        gap_reason=alloy.text("gap_reason"), under_reason=alloy.text("under_reason"),
        floor_source=alloy.text("floor_source"), over_reason=alloy.text("over_reason"))


class HpView(am.AlloyMixView):
    """fe_alloy_hp's core view: AlloyMixView's reading path over the hp material, and the record's declared notes as
    typed notes (§6's thermal note above 51 GPa; T off the end member's 4000–7000 K above 51 GPa; C's joiner note in
    51–177 GPa; the Fe–O note below 44 GPa; γ outside 2a's [1.0, 3.5]). The phase's `notes` box (2a's inflection note,
    A1n) is not emitted here, as AlloyMixView emits none for 2a (directing 12-12 Q3 (a); (b) is a follow-up)."""

    def __init__(self, record, weights, t_pot: float, p_stop: float = 0.0):
        """the engine's entry for fe_alloy_hp on a solve (material_view.alloy_view): a negative or non-finite t_pot is
        refused here by name (ValueError, which solve._alloy_view reports); 0.0 is «no declared temperature», the
        reader's path sentinel (post-freeze note 2)"""
        texts = dict(record["phases"][0]["eos"]["alloy_hp"]["texts"])
        if t_pot is None or not math.isfinite(t_pot):
            raise ValueError(texts["c_t_nonfinite"] + f" (t_pot {t_pot!r})")
        if t_pot < 0.0:
            raise ValueError(texts["c_t"] + f" (t_pot {t_pot!r})")
        alloy = am.alloy_of(record)
        mat = material(record, weights)
        am.lm.LegacyView.__init__(self, mat.name, mat, t_pot, p_stop)
        self.record = record
        self.arithmetic = "legacy_core_path"
        self.alloy = alloy
        self.x = mat.phases[0].x

    def typed_notes(self, p: float, t: float) -> tuple:
        from solver import material_view as mv
        notes = list(super().typed_notes(p, t))
        ph = self.mat.phases[0]
        k, tx = ph.rule, ph.rule.texts
        comp = dict(zip(self.alloy.elements, self.x))
        pg = p / 1e9

        def add(text, level=mv.IN_DATA):
            notes.append(mv.DeclaredNote(self.material_id, ph.name, text, level))
        if pg > k.pj and any(c > 0.0 for c in self.x):
            add(tx["thermal_note"])
        if pg > k.pj and t > 0.0 and not k.t_domain[0] <= t <= k.t_domain[1]:
            add(tx["t_off_domain"].format(t=t), mv.DECLARED_EXTENSION)   # range-flag: T outside the end member's domain
        if comp.get("C", 0.0) > 0.0 and 51.0 < pg < 177.0:
            add(tx["c_note"])
        if comp.get("O", 0.0) > 0.0 and pg < 44.0:
            add(tx["fe_o_note"])
        try:
            g = ph.gruneisen(ph.density(p, t), t, 0.0, p)
        except Exception:                                # noqa: BLE001 — a refusal is reported by the reader itself
            g = None
        if g is not None and not 1.0 <= g <= 3.5:
            add(tx["gamma_band"].format(gamma=g), mv.DECLARED_EXTENSION)   # range-flag: γ outside 2a's band
        return tuple(notes)
