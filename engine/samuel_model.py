# Samuel 방식 층 없는 열진화의 우변 조각 — 판 2 첫 판: 인쇄식만, 결정이 안 난 셋은 이름 대고 거절
"""The no-layer Samuel model's right-hand side, in pieces — plate 2, first cut.

Pre-registration `prereg-thermal-v2.md` (blob `26c605c9`) §2–§5; brief `BRIEF-thermal-plate2.md` (blob
`c18bbe3c`). Inputs come from `samuel_thermal` only; this module holds no number of its own except the
coefficients printed inside an equation.

Every equation is cited with its **year**, because the two papers number differently and overlap
(2019 SI eq. (21) is the lid conduction equation; 2021 eq. (21) is the layer diffusion equation):

* **2019 SI** — Samuel, Lognonné, Panning & Lainey 2019, Nature 569, 523, Supplementary Information
  (`2019Natur.569..523S-si.pdf`). Page numbers are PDF pages, read off a 110 dpi render.
* **2021** — Samuel, Ballmer, Padovan, Tosi, Rivoldini & Plesa 2021, JGR Planets 126, e2020JE006613
  (`2021JGRE..12606613S.pdf`), §4.1, PDF pp. 11–12, read off a render.

Where the two print the same relation differently, the 2021 form is used, because the pre-registration
takes the energy balance from 2021: 2021 writes `ΔT = T_m − T_l + max(T_c − T_b, 0)` and
`ΔT_i = T_m − T_s + max(T_c − T_b, 0)`, where 2019 SI eqs (9) and (12) have no `max`.

The temperature gradient at the base of the lid (2019 SI eq. (21)) is `samuel_lid`'s — a grid, by owner
decision (pre-registration v2-3), with a quasi-steady comparison beside it.

Built from printed sources: `H_pm(t)` (Ruedas 2017, v2-5/v2-6) and its crust–mantle split (2019 SI eq. (22),
v2-4, refusing above its ceiling); the solidus and liquidus (2023 SI eq. (9), v2-6), the local melt fraction
(2021 eq. (9)) and the depletion shift (2019 SI eq. (15), `ΔT_sol` from Morschhauser+ 2011).

⚠ **Our derivations, marked as such** (v2-7 — no paper in the chain prints them): `ϵ_m` as the volume mean
of the linear adiabat over T_m; the melt integrals and the Stefan number over a pressure profile the caller
passes; and the hydrostatic profile `ρ_m g (R_p − r)` of the v2-7 supplement's sensitivity path.

Gravity and pressure are arguments with no default. v2-7 takes them from the engine's present-day Mars
structure; the bottom heat flow must print which gravity it used (acceptance G).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import radiogenic as rg  # noqa: E402
import samuel_thermal as st  # noqa: E402

#: ⓐ2 (prereg-a2-stack-params): calls that fell back to a `samuel_thermal` value because the caller passed none.
#: The layer stack passes every value, so this stays 0 there (A2-기본값); `samuel_run` passes none, by design.
DEFAULT_USES: dict[str, int] = {}


def _default(name: str, value):
    DEFAULT_USES[name] = DEFAULT_USES.get(name, 0) + 1
    return value


class Refused(Exception):
    """A quantity this plate does not build yet. The message names it and says why."""


class CapZero(Refused):
    """δ_b's cap is 0 at this trial (Ra at Ra_c): the bracket scan reads it as «no value here»."""


# ── Viscosity — 2019 SI eq. (1), PDF p1 ────────────────────────────────────────────────────────
def viscosity(t_k: float, p_pa: float, eta0: float, e_star: float, v_star: float,
              t_ref: float, p_ref: float, r_gas: float) -> float:
    """η(T, P) = η₀ exp[(E* + P V*)/(R T) − (E* + P_ref V*)/(R T_ref)]. No melt weakening (refused, see
    the module docstring)."""
    return eta0 * math.exp((e_star + p_pa * v_star) / (r_gas * t_k)
                           - (e_star + p_ref * v_star) / (r_gas * t_ref))


# ── The lid's base — 2019 SI eq. (4), PDF p2 (also 2021 PDF p11) ───────────────────────────────
def lid_base_temperature(t_m: float, e_star: float, a_rh: float, r_gas: float) -> float:
    """T_l = T_m − a_rh R T_m² / E*."""
    return t_m - a_rh * r_gas * t_m * t_m / e_star


# ── The adiabat to the bottom of the convecting mantle — 2021 eq. (14), PDF p12 ────────────────
def convecting_thickness(r_p: float, d_l: float, r_c: float, delta_u: float, delta_b: float) -> float:
    """ΔR = R_p − D_l − R_c − δ_u − δ_c (2021 eq. (14)'s definition)."""
    return r_p - d_l - r_c - delta_u - delta_b


def mantle_base_temperature(t_m: float, alpha: float, g: float, c_pm: float, d_r: float) -> float:
    """T_b = T_m + (α g T_m / C_pm) ΔR."""
    return t_m + alpha * g * t_m / c_pm * d_r


# ── Upper boundary layer — 2021 eqs (15)–(16) and (12), PDF pp. 11–12 ──────────────────────────
def upper_layer(t_m: float, t_l: float, t_c: float, t_b: float, eta_m: float, *, rho_m: float,
                alpha: float, g: float, k_m: float, c_pm: float, r_p: float, d_l: float, r_c: float,
                ra_c: float, beta_u: float) -> dict:
    """Ra (2021 eq. (16)), δ_u (eq. (15)), q_m (eq. (12)).

    ⚠ **`Ra < Ra_c` sets `q_m` and `δ_u` to 0** — printed in 2019 SI PDF p4, and v2-2 ②. The branch
    taken is returned, so a run can print it."""
    kappa = k_m / (rho_m * c_pm)
    d_t = t_m - t_l + max(t_c - t_b, 0.0)
    ra = rho_m * alpha * g * d_t * (r_p - d_l - r_c) ** 3 / (eta_m * kappa)
    if ra < ra_c:
        return {"ra": ra, "delta_u": 0.0, "q_m": 0.0, "subcritical": True}
    r_l = r_p - d_l
    delta_u = (r_l - r_c) * (ra_c / ra) ** beta_u
    return {"ra": ra, "delta_u": delta_u, "q_m": k_m * (t_m - t_l) / delta_u, "subcritical": False}


# ── Lower boundary layer — 2021 eq. (17) and (13), PDF pp. 11–12 ───────────────────────────────
def lower_layer(t_m: float, t_c: float, t_b: float, eta_m: float, eta_c: float, *, rho_m: float,
                alpha: float, g: float, k_m: float, c_pm: float, r_p: float, r_c: float,
                t_s: float, delta_b_cap: float | None = None, ra_delta_b: tuple | None = None) -> dict:
    """Ra_i, Ra_δb = 0.28 Ra_i^0.21, δ_b = (κ η_c Ra_δb / (ρ_m α g |T_c − T_b|))^(1/3), q_c = k_m (T_c − T_b)/δ_b.

    `η_c = η((T_b + T_c)/2, P_c)` is the caller's to evaluate — the pressure is an argument there.

    ⚠ **δ_b guard — our derivation** (pre-registration v2-14; no printed rule). As T_b → T_c the printed
    δ_b diverges; it is held to `delta_b_cap` with `min`, and the held value is the δ_c of q_c too. The
    unheld value and whether the guard bit are returned so a run can print them. `delta_b_cap=None`
    applies no guard."""
    kappa = k_m / (rho_m * c_pm)
    d_t_i = t_m - t_s + max(t_c - t_b, 0.0)
    ra_i = rho_m * alpha * g * d_t_i * (r_p - r_c) ** 3 / (eta_m * kappa)
    coeff, expo = ra_delta_b if ra_delta_b is not None else _default(
        "ra_delta_b", (st.RA_DELTA_B_COEFF, st.RA_DELTA_B_EXP))
    ra_db = coeff * ra_i ** expo
    gap = abs(t_c - t_b)
    raw = (kappa * eta_c * ra_db / (rho_m * alpha * g * gap)) ** (1.0 / 3.0) if gap > 0.0 else math.inf
    guarded = delta_b_cap is not None and raw > delta_b_cap
    delta_b = delta_b_cap if guarded else raw
    if delta_b <= 0.0:
        raise CapZero("δ_b cap is 0: the upper layer fills the mantle shell (Ra at Ra_c) — no lower boundary layer to evaluate")
    return {"ra_i": ra_i, "ra_delta_b": ra_db, "delta_b": delta_b, "delta_b_raw": raw, "guarded": guarded,
            "q_c": k_m * (t_c - t_b) / delta_b}


# ── Crust growth — 2019 SI eqs (16)–(18), PDF p5 ───────────────────────────────────────────────
def crust_reference_thickness(r_p: float, r_c: float, fraction: float | None = None) -> float:
    """D_ref = (0.2/3)(R_p³ − R_c³)/R_p² — 0.2 is 2019 SI eq. (16)'s «20 % melt extraction of the total silicate
    volume», an assumption, so a body may carry its own (`fraction`)."""
    f = fraction if fraction is not None else _default("crust_reference_fraction", 0.2)
    return f / 3.0 * (r_p ** 3 - r_c ** 3) / r_p ** 2


def convective_velocity(ra: float, ra_c: float, u0: float) -> float:
    """u = u₀ (Ra/Ra_c)^(2/3)."""
    return u0 * (ra / ra_c) ** (2.0 / 3.0)


def crust_growth_rate(u: float, m_a: float, v_a: float, r_p: float) -> float:
    """dD_cr/dt = u m_a V_a / (4π R_p³). `m_a` and `V_a` come from the melt model, which is refused."""
    return u * m_a * v_a / (4.0 * math.pi * r_p ** 3)


# ── Energy balance — 2021 eqs (10)–(11), PDF p11 ───────────────────────────────────────────────
def mantle_rate(*, q_m: float, q_c: float, h_m: float, d_cr_rate: float, t_m: float, t_l: float,
                stefan: float, eps_m: float, rho_m: float, c_pm: float, v_m: float, a_m: float, a_c: float,
                rho_cr: float, l_m: float, c_pcr: float) -> float:
    """ρ_m C_pm V_m ϵ_m (St + 1) dT_m/dt = −{q_m + ρ_cr Ḋ_cr [L_m + C_pcr (T_m − T_l)]} A_m + q_c A_c + H_m V_m."""
    rhs = -(q_m + rho_cr * d_cr_rate * (l_m + c_pcr * (t_m - t_l))) * a_m + q_c * a_c + h_m * v_m
    return rhs / (rho_m * c_pm * v_m * eps_m * (stefan + 1.0))


def core_rate(*, q_c: float, rho_c: float, c_pc: float, v_c: float, eps_c: float, a_c: float) -> float:
    """ρ_c C_pc V_c ϵ_c dT_c/dt = −q_c A_c."""
    return -q_c * a_c / (rho_c * c_pc * v_c * eps_c)


# ── Lid growth — 2019 SI eq. (20), PDF p6 ──────────────────────────────────────────────────────
def lid_rate(*, q_m: float, d_cr_rate: float, lid_base_gradient: float, t_m: float, t_l: float,
             t_s: float, rho_m: float, c_m: float, rho_cr: float, l_m: float, k_m: float) -> float:
    """ρ_m C_m (T_m − T_l) dD_l/dt = −{q_m − ρ_cr [L_m + C_m (T_m − T_s)] dD_cr/dt} − k_m ∂T/∂r|_{R_l}.

    ⚠ **The last term is wired `−`: the v2 interpretation.** The render of PDF p6 prints `+`; Samuel+ 2021
    (PDF p11) says that term carries a sign typo and prints no corrected equation (v2 §3, risk 3).
    The braces hold `C_m (T_m − T_s)` as printed — not the `C_cr (T_m − T_l)` of 2019 SI eq. (2)."""
    rhs = -(q_m - rho_cr * (l_m + c_m * (t_m - t_s)) * d_cr_rate) - k_m * lid_base_gradient
    return rhs / (rho_m * c_m * (t_m - t_l))


# ── Heat production split — 2019 SI eq. (22), PDF p7; pre-registration v2-4 ①–③ ────────────────
def crust_enrichment_ceiling(v_cr: float, v_m: float) -> float:
    """Λ ≤ V_sil / V_cr = 1 + V_m / V_cr — the largest Λ that keeps H_m ≥ 0 (v2-4 ③). It falls as the crust
    grows, so a run judges it where its crust is thickest and records that time."""
    return 1.0 + v_m / v_cr


def heat_split(h_pm: float, v_cr: float, v_m: float, lam: float) -> tuple[float, float]:
    """(H_m, H_cr) from the primitive-mantle rate H_pm.

    H_m = H_pm (1 + (V_cr/V_m)(1 − Λ)) is 2019 SI eq. (22). ⚠ **Λ is read as the volumetric ratio
    H_cr/H_pm — the v2-4 ② interpretation**, so H_cr = Λ H_pm; eq. (23) as printed is not transcribed
    (v2-4 ①). Above the ceiling this refuses by name and does not clip (v2-4 ③)."""
    ceiling = crust_enrichment_ceiling(v_cr, v_m)
    if lam > ceiling:
        raise Refused(f"crustal enrichment Λ = {lam:g} is above its ceiling V_sil/V_cr = {ceiling:.4g} "
                      "(H_m would be negative) — refused, not clipped")
    return h_pm * (1.0 + v_cr / v_m * (1.0 - lam)), lam * h_pm


# ── Solidus shift by melt extraction — 2019 SI eq. (15), PDF p5 ─────────────────────────────────
def depleted_solidus(t_sol_primitive: float, d_cr: float, d_ref: float, delta_t_sol: float) -> float:
    """T_sol = T_sol,0 + ΔT_sol D_cr / D_ref. ΔT_sol is Morschhauser+ 2011 eq. (18)'s (v2-4 ④); the
    undepleted solidus itself is refused below."""
    return t_sol_primitive + delta_t_sol * d_cr / d_ref


# ── Refused slots ──────────────────────────────────────────────────────────────────────────────
def plate_concentration() -> dict:
    """The plate's bulk-silicate concentrations (v2 §3, Drilleau 2022), as element mass fractions."""
    return {"U": st.U_PPB * 1e-9, "Th": st.TH_PPB * 1e-9, "K": st.K_PPM * 1e-6}


def _concentration(conc: dict | None = None) -> dict:
    return conc if conc is not None else _default("concentration", plate_concentration())


def primitive_heat(t_before_present_my: float, rho_m: float, concentration: dict | None = None) -> float:
    """H_pm, W/m³, at a time before present: ρ_m × `radiogenic.heat_per_kg` (Ruedas 2017, each nuclide
    decaying alone, mass-weighted) with the plate's concentrations (`prereg-radiogenic.md` §2).
    Replacing the plate's own copy moved H_pm by ≤ 1.04×10⁻⁵ relative over 0–4.5 Gyr (R2)."""
    return rho_m * rg.heat_per_kg(_concentration(concentration), -t_before_present_my / 1000.0)


def primitive_heat_th_k(t_before_present_my: float, rho_m: float, concentration: dict | None = None) -> float:
    """The Th and K part of H_pm, W/m³."""
    return rho_m * rg.heat_per_kg(_concentration(concentration), -t_before_present_my / 1000.0, ("Th232", "K40"))


# ── Melting curves — 2023 SI eq. (9), PDF p16 (v2-6 ②); the melt fraction in 2021 eq. (9)'s clamped form ─
# Board 2-81: a curve set holds only up to its own `valid_to_gpa`; past it the engine's silicate curves are read
# (`eos.silicate_solidus` / `silicate_liquidus`, peridotitic: these histories need a core, so the body is differentiated).
JOINT_SCAN_GPA = 0.01                       # the scan for the highest crossing; the crossing itself is bisected
JOINT_TOL_K = 1e-6                          # a sign change that is a jump of either curve is no crossing


class CurveSet(dict):
    """A body's or plate's melting-curve coefficients. It also keeps its own hand-over (`melt_curves`), so that the work
    is done once per set and nothing outlives the set."""
    resolved: tuple | None = None                    # (the coefficients it was worked out from, MeltCurves)


def plate_curves() -> CurveSet:
    """The plate's melting-curve coefficients (2023 SI eq. (9), and Duncan+ 2018's third solidus line) with their range —
    the values `solidus`/`liquidus` fall back to."""
    return CurveSet(seam_gpa=st.SOLIDUS_SEAM_GPA, low=st.SOLIDUS_LOW, high=st.SOLIDUS_HIGH, liquidus=st.LIQUIDUS,
                    top=st.SOLIDUS_TOP, valid_to_gpa=st.CURVES_VALID_TO_GPA)


def _curves(curves: dict | None) -> dict:
    return curves if curves is not None else _default("curves", plate_curves())


def _highest_crossing(f, lo: float, hi: float) -> float | None:
    """The highest P in (lo, hi] where f = 0, by a downward scan and bisection; None without one."""
    b, fb = hi, f(hi)
    if fb == 0.0:
        return b
    while b > lo:
        a = max(lo, b - JOINT_SCAN_GPA)
        fa = f(a)
        if (fa > 0) != (fb > 0):
            x, y = a, b
            for _ in range(80):
                m = 0.5 * (x + y)
                x, y = (m, y) if (f(m) > 0) == (fa > 0) else (x, m)
            if abs(f(x)) < JOINT_TOL_K:
                return x
        b, fb = a, fa
    return None


class MeltCurves:
    """One curve set read only where its source holds. `sol(p)` and `liq(p)` in K at P in GPa.

    `at` picks the branch: the pressure whose side of every seam the caller stands on (a piece's midpoint), when `p`
    itself is a seam or lies within rounding of it. Without it a read exactly at a seam takes the shallower line.
    `handover`: per curve, where the engine's curve takes over and the constant added to it (0 where the two cross) —
    a derived value, never typed in. `seams`: the pressures past the first seam where a line changes."""

    def __init__(self, c: dict):
        import eos                                   # here only: the coefficient functions above need no tables
        if c.get("valid_to_gpa") is None:
            raise Refused("the melting curves carry no range (`valid_to_gpa`): a curve is read only where its source holds")
        self.seam, self.end = c["seam_gpa"], c["valid_to_gpa"]
        self.low, self.high, self.liq_c, self.top = c["low"], c["high"], c["liquidus"], c.get("top")
        self._eos_sol, self._eos_liq = eos.silicate_solidus, eos.silicate_liquidus
        self._breaks = tuple(p / 1e9 for p in eos.melt_curve_seams())
        self.p_top = math.inf
        if self.top is not None:
            p = _highest_crossing(lambda x: self._line(x) - self._high(x), self.seam, self.end)
            if p is None:
                raise Refused("the solidus' printed lines do not meet inside its range")
            self.p_top = p
        self.p_sol = self.p_liq = math.inf           # own curves only, while the hand-over is looked for
        self.shift_sol = self.shift_liq = 0.0
        found = {}
        for name, own, wide, lo in (("solidus", self.sol, self._eos_sol, self.seam),
                                    ("liquidus", self.liq, self._eos_liq, 0.0)):
            if wide(self.end * 1e9) is None or not own(self.end) > 0.0:
                raise Refused(f"the {name} cannot be handed over: a curve has no value at {self.end:g} GPa")
            p = _highest_crossing(lambda x: own(x) - wide(x * 1e9), lo, self.end)
            found[name] = (p, 0.0) if p is not None else (self.end, own(self.end) - wide(self.end * 1e9))
        (self.p_sol, self.shift_sol), (self.p_liq, self.shift_liq) = found["solidus"], found["liquidus"]
        self.handover = {n: {"at_gpa": p, "shift_k": k, "grade": "derived",
                             "source": f"the body's {n} and eos.silicate_{n} (peridotitic), "
                                       + ("where they cross" if k == 0.0 else
                                          f"moved by a constant to meet at the end of the body's range, {p:g} GPa"),
                             "counter_evidence_searched": "board 2-81's registration: Duncan+ 2018's two fully molten runs "
                                                          "(23 and 25 GPa, 2573 K) lie below every liquidus used here"}
                         for n, (p, k) in found.items()}
        first = min(self.p_sol, self.p_liq)
        self.seams = tuple(sorted({p for p in (self.p_top, self.p_sol, self.p_liq) if p < math.inf and p <= self.end}
                                  | {b for b in self._breaks if b > first}))

    def _high(self, p: float) -> float:
        a, b, c = self.high
        x = p - self.seam
        return a + b * x + c * x ** 2

    def _line(self, p: float) -> float:
        p0, a, b = self.top
        return a + b * (p - p0)

    def _wide(self, fn, p: float, at: float) -> float:
        """The engine's curve at p on the branch `at` stands on (p is moved by rounding only, onto that side)."""
        if p != at:
            for b in self._breaks:
                if at < b <= p:
                    p = math.nextafter(b, 0.0)
                elif p < b <= at:
                    p = b
        t = fn(p * 1e9)
        if t is None:
            raise Refused(f"no melting curve covers {p:.1f} GPa: the engine's silicate curves end at 500 GPa")
        return t

    def sol(self, p: float, at: float | None = None) -> float:
        """Undepleted solidus, K. P at the seam takes the first line (v2-5 ②)."""
        q = p if at is None else at
        if q <= self.seam:
            a, b, c = self.low
            return a + b * p + c * p ** 2
        if q > self.p_sol:
            return self._wide(self._eos_sol, p, q) + self.shift_sol
        if q > self.p_top:
            return self._line(p)
        a, b, c = self.high
        x = p - self.seam
        return a + b * x + c * x ** 2

    def liq(self, p: float, at: float | None = None) -> float:
        q = p if at is None else at
        if q > self.p_liq:
            return self._wide(self._eos_liq, p, q) + self.shift_liq
        a, b, c, d = self.liq_c
        return a + b * p + c * p ** 2 + d * p ** 3

    def check_to(self, p_gpa: float) -> None:
        """A shifted curve serves only while the liquidus stays above the solidus down to `p_gpa` (the body's core)."""
        if self.shift_sol == self.shift_liq == 0.0:
            return
        n = max(1, math.ceil((p_gpa - self.end) / 0.1))
        for k in range(n + 1):
            p = self.end + (p_gpa - self.end) * k / n
            if p_gpa > self.end and not self.liq(p) > self.sol(p):
                raise Refused(f"the shifted melting curves cross at {p:.1f} GPa: the constant shift (solidus "
                              f"{self.shift_sol:+.1f} K, liquidus {self.shift_liq:+.1f} K) cannot serve this curve set")

    def note(self, p_gpa: float) -> dict | None:
        """What a history says when its mantle reaches past a hand-over: where, onto which curves, with what shift."""
        if p_gpa <= min(self.p_sol, self.p_liq):
            return None
        rock_end = min(b for b in self._breaks if b > 100.0)
        out = {"deepest_gpa": p_gpa, "solidus": self.handover["solidus"], "liquidus": self.handover["liquidus"],
               "beyond": "eos.silicate_solidus / silicate_liquidus: Monteux+ 2016 to 140 GPa, Deng+ 2023 to 500 GPa"}
        if p_gpa > rock_end:
            out["above_140_gpa"] = "the engine's solidus jumps there from rock to pure MgSiO3 (an upper bound for rock)"
        return out


def melt_curves(curves: dict | None = None) -> MeltCurves:
    """The curve set with its hand-over. A `CurveSet` keeps it with the **values** it was worked out from, so a changed
    coefficient is worked out again; a plain dict is worked out at every call (board 2-81: no process-wide memo)."""
    c = _curves(curves)
    key = tuple(tuple(v) if isinstance(v, (list, tuple)) else v
                for v in (c["seam_gpa"], c["low"], c["high"], c["liquidus"], c.get("top"), c.get("valid_to_gpa")))
    if not isinstance(c, CurveSet):
        return MeltCurves(c)
    if c.resolved is None or c.resolved[0] != key:
        c.resolved = (key, MeltCurves(c))
    return c.resolved[1]


def solidus(p_gpa: float, curves: dict | None = None) -> float:
    """Undepleted solidus, K. P = 10 GPa takes the first line (v2-5 ②). Past the curve's range: `MeltCurves`."""
    return melt_curves(curves).sol(p_gpa)


def liquidus(p_gpa: float, curves: dict | None = None) -> float:
    return melt_curves(curves).liq(p_gpa)


def melt_fraction(t_k: float, t_sol: float, t_liq: float) -> float:
    """φ = min(max(0, (T − T_sol)/(T_liq − T_sol)), 1) — 2021 eq. (9) (2019 SI writes it without the clamp)."""
    return min(max(0.0, (t_k - t_sol) / (t_liq - t_sol)), 1.0)


# ── Our derivations — pre-registration v2-7 (and its supplement) ─────────────────────────────────
def mantle_mean_ratio(t_m: float, t_b: float, r_top: float, r_bot: float) -> float:
    """ϵ_m — **our derivation** (v2-7 ①): the volume mean of the convecting mantle's temperature over T_m.
    The profile is the model's own adiabat, linear in depth from T_m at `r_top` = R_l − δ_u to T_b at
    `r_bot` = R_c + δ_c (2019 SI eq. (7)'s form), weighted over the spherical shell between them."""
    num = (r_top ** 4 - r_bot ** 4) / 4.0 - r_bot * (r_top ** 3 - r_bot ** 3) / 3.0
    den = (r_top ** 3 - r_bot ** 3) / 3.0
    mean = t_b + (t_m - t_b) * num / den / (r_top - r_bot)
    return mean / t_m


def hydrostatic_pressure(r: float, *, rho_m: float, g: float, r_p: float) -> float:
    """P = ρ_m g (R_p − r) — the sensitivity path of the v2-7 supplement (printed g 3.7, ρ_m 3500)."""
    return rho_m * g * (r_p - r)


def melt_integrals(t_m: float, t_b: float, r_top: float, r_bot: float, pressure_pa, *, d_cr: float,
                   d_ref: float, delta_t_sol: float, extraction_below_pa: float, shells: int,
                   curves: dict | None = None) -> dict:
    """∫ φ dV over the convecting mantle on the linear adiabat, split at the extraction pressure.

    `pressure_pa(r)` is the profile the caller chose (v2-7 ③④, or the hydrostatic path). The shallow part
    (P < extraction) is 2019 SI eq. (14)'s melt zone: its solidus carries the depletion shift of eq. (15),
    as eq. (14) prints. The deep part uses the undepleted solidus — **our reading** of 2019 SI PDF p6,
    which shifts the solidus only "in Eq. (14)". ⚠ PDF p6 prints the deep melt fraction as
    (T_sol − T)/(T_liq − T_sol); **v2-8 interpretation: a sign typo**, and both parts use (T − T_sol). Midpoint rule on `shells` equal radial shells."""
    dr = (r_top - r_bot) / shells
    mc = melt_curves(curves)
    out = {"shallow_phi_v": 0.0, "shallow_v": 0.0, "deep_phi_v": 0.0, "deep_v": 0.0}
    for k in range(shells):
        r = r_bot + (k + 0.5) * dr
        t = t_b + (t_m - t_b) * (r - r_bot) / (r_top - r_bot)
        p_gpa = pressure_pa(r) / 1e9
        dv = 4.0 * math.pi * r * r * dr
        shallow = p_gpa * 1e9 < extraction_below_pa
        t_sol = mc.sol(p_gpa)
        if shallow:
            t_sol = depleted_solidus(t_sol, d_cr, d_ref, delta_t_sol)
        phi = melt_fraction(t, t_sol, mc.liq(p_gpa))
        if phi > 0.0:
            key = "shallow" if shallow else "deep"
            out[key + "_phi_v"] += phi * dv
            out[key + "_v"] += dv
    return out


def stefan_number(t_m: float, t_b: float, r_top: float, r_bot: float, pressure_pa, *, v_m: float,
                  l_m: float, c_m: float, dt_k: float, melt_fn=None, **melt_kw) -> float:
    """St = (L_m V_melt / (C_m V_m)) dm_melt/dT_m — the form 2019 SI PDF p6 prints for deep melting, used
    for all melting (pre-registration v2-8): V_melt is the melting volume at T_m, and m_melt its mean φ,
    differentiated centrally while the whole adiabat moves with T_m (T_b ∝ T_m in 2021 eq. (14)).
    `melt_fn` replaces this module's melt_integrals (the ALE mode's exact rule, D2 §7.5); None keeps it."""
    mf = melt_integrals if melt_fn is None else melt_fn

    def mean_phi(tm):
        mi = mf(tm, t_b * tm / t_m, r_top, r_bot, pressure_pa, **melt_kw)
        v = mi["shallow_v"] + mi["deep_v"]
        return (mi["shallow_phi_v"] + mi["deep_phi_v"]) / v if v > 0 else 0.0
    here = mf(t_m, t_b, r_top, r_bot, pressure_pa, **melt_kw)
    v_melt = here["shallow_v"] + here["deep_v"]
    if v_melt == 0.0:
        return 0.0
    return l_m * v_melt / (c_m * v_m) * (mean_phi(t_m + dt_k) - mean_phi(t_m - dt_k)) / (2.0 * dt_k)


def stefan_number_total(t_m: float, t_b: float, r_top: float, r_bot: float, pressure_pa, *, v_m: float,
                        l_m: float, c_m: float, dt_k: float, melt_fn=None, **melt_kw) -> float:
    """Comparison path, reported beside the main one (v2-8): (L_m / (C_m V_m)) d(∫ φ dV)/dT_m, the total
    derivative — it also counts the melting volume's own growth, which the printed form holds fixed.
    `melt_fn` as in stefan_number."""
    mf = melt_integrals if melt_fn is None else melt_fn

    def total(tm):
        mi = mf(tm, t_b * tm / t_m, r_top, r_bot, pressure_pa, **melt_kw)
        return mi["shallow_phi_v"] + mi["deep_phi_v"]
    return l_m / (c_m * v_m) * (total(t_m + dt_k) - total(t_m - dt_k)) / (2.0 * dt_k)
