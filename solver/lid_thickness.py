# 암석권 두께의 출처 — 이름 붙은 출처(지금은 나이 법칙) 하나가 암석 꼭대기 상태에서 두께와 근거를 내준다; 열역사는 나중에 이 자리에 꽂는다
"""The thickness of the automatic lithosphere (registration pc/ea-kernel/lid/registration.frozen.md §2, blob 77b2e963).

The solver asks `thickness(source, state)` on every pass and does not know the law. `SOURCES` maps a source name to a
function of the state at the top of the rock; `RESERVED` names what is not built yet.

`age_law`, with ΔT = T_ad(P_t; T_p) − T_t at the rock's top (radius r_t, gravity g):
- stagnant (declared, assumed, or transitional / episodic with a note): a conducting shell T = A/r + B grows from zero against
  the mantle's flux F (Foley 2018 eq. (3)) up to the body's age. With x = δ/r_t, x₀ = kΔT/(F r_t), κ = k/(ρc):
      κ t / r_t² = ∫₀^x x′ (1/2 − x′/3) x₀ / [(1 − x′)(x₀ − x′ + x′²)] dx′
  In u = −ln(1 − x/x_s) the integrand has no pole at the steady thickness x_s, the smaller root of x₀ = x − x² (x_s = 1 where no
  steady shell exists). There is no time step, and δ never passes the steady thickness.
- mobile: Nimmo+ 2004 eq. 34, with ΔT in place of T_m − T_s.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from types import MappingProxyType

from solver import legacy_materials as lm          # noqa: F401  (puts engine/ on sys.path)

import mantle_budget as mb                          # noqa: E402  (engine/)
import mantle_flux as mf                            # noqa: E402  (engine/)

DEFAULT_AGE_GYR = 4.5
STAGNANT_LIKE = ("stagnant", "transitional", "episodic")
BIAS = ("too thick for a mantle that was hotter, and no heat made in the lid; too thin because the viscosity has no pressure "
        "term. On Mars this law gives 552 km (rigid 492) where published models give about 260–330")

#: 16-point Gauss–Legendre on [−1, 1], positive half (nodes, weights).
_GX = (0.09501250983763744, 0.2816035507792589, 0.45801677765722737, 0.6178762444026438,
       0.755404408355003, 0.8656312023878318, 0.9445750230732326, 0.9894009349916499)
_GW = (0.1894506104550685, 0.18260341504492358, 0.16915651939500254, 0.14959598881657674,
       0.12462897125553388, 0.09515851168249279, 0.062253523938647894, 0.027152459411754096)
PANEL_U = 0.25
#: Past this u the shell is within e⁻³⁶ of its steady thickness, below a double's spacing.
U_MAX = 36.0


@dataclass(frozen=True)
class RockTop:
    """The state a thickness may depend on, at the top of the rock on this pass."""
    r: float                    # m
    g: float                    # m/s²
    t_top: float                # K, the rock's top (the surface, or an ocean's floor)
    t_ad: float                 # K, the mantle's own adiabat at the same pressure
    t_pot: float                # K, the mantle's potential temperature
    age_gyr: float | None = None        # None: not declared
    regime: str | None = None           # None: not declared


@dataclass(frozen=True)
class Thickness:
    m: float
    evidence: dict = field(default_factory=dict)


def _steady(q: float) -> tuple:
    """(x_s, x₂): the roots of 1 = q·x(1 − x), q = 1/x₀; (1, None) where no steady shell exists."""
    if q <= 4.0:
        return 1.0, None
    d = math.sqrt(1.0 - 4.0 / q)
    x2 = 0.5 * (1.0 + d)
    return 1.0 / (q * x2), x2                      # the product of the roots is 1/q: no cancellation for a thin shell


def _panel(q, x_s, x2, u0, u1):
    """∫ dτ/du over one panel, τ = κ t/r²."""
    c, h, s = 0.5 * (u0 + u1), 0.5 * (u1 - u0), 0.0
    for z, w in zip(_GX, _GW):
        for u in (c - h * z, c + h * z):
            x = -x_s * math.expm1(-u)
            top = x * (0.5 - x / 3.0)
            s += w * (top / (1.0 - q * x * (1.0 - x)) if x2 is None else top / ((1.0 - x) * q * (x2 - x)))
    return h * s


def _edges(q):
    """The panels' edges in u. Just above x₀ = 1/4 the integrand has a sharp peak at x = 1/2, of half-width √(1/q − 1/4):
    panels shrink geometrically towards it, so the thickness stays continuous where the steady shell disappears."""
    edges = [PANEL_U * i for i in range(int(U_MAX / PANEL_U) + 1)]
    if 2.0 < q <= 4.0:
        w, u_p, d = math.sqrt(max(1.0 / q - 0.25, 1e-18)), math.log(2.0), PANEL_U
        while d > w:
            edges += [u_p - d, u_p + d]
            d *= 0.5
        edges = sorted({e for e in (*edges, u_p, u_p - d, u_p + d) if e >= 0.0})
    return edges


def grown_shell(r: float, dt: float, flux: float, seconds: float) -> float:
    """The thickness [m] a conducting shell under radius r reaches in `seconds` against the flux from below."""
    k, kappa = mb.K_W_M_K, mb.K_W_M_K / (mb.RHO_KG_M3 * mb.C_P_J_KG_K)
    if not dt > 0.0:
        return 0.0
    q, want = flux * r / (k * dt), kappa * seconds / (r * r)
    x_s, x2 = _steady(q)
    done, edges = 0.0, _edges(q)
    for u0, u1 in zip(edges, edges[1:]):
        got = _panel(q, x_s, x2, u0, u1)
        if done + got >= want:
            lo, hi = u0, u1
            while True:
                mid = 0.5 * (lo + hi)
                if not lo < mid < hi or hi - lo <= 1e-15 * hi:
                    break
                lo, hi = (mid, hi) if done + _panel(q, x_s, x2, u0, mid) < want else (lo, mid)
            return -x_s * math.expm1(-0.5 * (lo + hi)) * r
        done += got
    return x_s * r


def rigid_part(top: RockTop, delta: float) -> float:
    """The part of a stagnant shell colder than its rheological sublayer: T = A/r + B through (r_t, T_t) and (r_t − δ, T_t + ΔT), down
    to the temperature a_rh·R·T_p²/E_v below its base's (Foley 2018 eq. (4))."""
    dt = top.t_ad - top.t_top
    warm = top.t_pot - mb.t_lid_base_k(top.t_pot)
    if not 0.0 < warm < dt or not 0.0 < delta < top.r:
        return 0.0
    r_b = top.r - delta
    return top.r - 1.0 / (1.0 / top.r + (1.0 - warm / dt) * (1.0 / r_b - 1.0 / top.r))


def stagnant(top: RockTop, age_gyr: float) -> float:
    flux = mb.f_man_w_m2(top.t_pot, 0.5 * top.t_pot, g=top.g)          # independent of T_s and of the mantle's depth
    return grown_shell(top.r, top.t_ad - top.t_top, flux, age_gyr * mb.GYR_S)


def mobile(top: RockTop) -> float:
    dt = top.t_ad - top.t_top
    return 0.0 if not dt > 0.0 else mf.implied_flux(top.t_pot, top.g, top.r, t_s=top.t_pot - dt)["delta_t_m"]


def age_law(top: RockTop) -> Thickness:
    age = DEFAULT_AGE_GYR if top.age_gyr is None else top.age_gyr
    still, moving = stagnant(top, age), mobile(top)
    is_mobile = top.regime == "mobile"
    m = moving if is_mobile else still
    ev = {"age_gyr": age, "age": "declared" if top.age_gyr is not None else f"{DEFAULT_AGE_GYR} Gyr assumed",
          "regime": top.regime if top.regime is not None else "not declared: stagnant assumed; heat pipe not tested",
          "other_regime": "stagnant" if is_mobile else "mobile", "other_regime_thickness_m": still if is_mobile else moving,
          "bias": BIAS}
    if not is_mobile:
        ev["rigid_m"] = rigid_part(top, still)
    if top.regime in ("transitional", "episodic"):
        ev["regime_read_as"] = "stagnant"
    return Thickness(m, ev)


#: source name → function of RockTop. The thermal history plugs in here (owner 2026-12-22: «그때 교체»).
SOURCES = MappingProxyType({"age_law": age_law})
RESERVED = ("history",)


def thickness(source: str, top: RockTop) -> Thickness:
    """The thickness the named source gives; an unknown name is a KeyError (validate has already refused it by name)."""
    return SOURCES[source](top)
