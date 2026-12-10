# 공유 이음매 잇개 — 두 출처를 한 P 창에서 잇되, 잇는 양의 곡률을 두 상수 사이로 매끈하게(C¹ smoothstep) 옮겨 양 끝의 값·기울기를 지킴 (핵 합금 등록 §3b, §3.2; c2_smooth_try 7fc4400c 의 엔진판)
"""The shared seam joiner (core-alloy registration, frozen de9bcfc35, §3b and §3.2).

A quantity q(P) is joined across a window [p_lo, p_hi] between two sources: the left source gives q and dq/dP at p_lo,
the right source gives them at p_hi. Inside the window

    q″(x) = q1 + (q2 − q1)·S((x − ξ)/δ),   x = P − p_lo,

where S is the C¹ smoothstep on [−1, 1] (0 before, 1 after), ξ the knot measured from p_lo and δ the half-width. q1 and q2
are solved so that q and q′ meet the right end, so q is C¹ at both ends of the window and C³ inside it. q, q′ and q″ are
closed form (no tabulation).

The joiner knows nothing about what q is. fe_alloy_hp joins u = column/ρ_path between 2a's value and slope at 51 GPa and
the 136 GPa node (§3.2); a phase's taper join can join ln ρ at fixed T between its two sources' ends. The caller chooses
the quantity, the window, the knot and the half-width, and declares them in its record.

`solve_ends` and `_G` reproduce the prototype (artifacts rewrite/core-alloy-420/q2-shape/c2_smooth_try.py, blob 7fc4400c)
bit for bit: the same operations in the same order (the identity control is solver/tests/test_seam_join.py)."""
from dataclasses import dataclass


def smoothstep(t: float) -> float:
    """the C¹ smoothstep on [−1, 1] → [0, 1]; its derivative is continuous"""
    if t <= -1:
        return 0.0
    if t >= 1:
        return 1.0
    x = (t + 1) / 2
    return x * x * (3 - 2 * x)


def _G(x: float, xi: float, d: float) -> tuple:
    """∫₀ˣ S and ∫₀ˣ∫₀ S for S((y − ξ)/δ) on [ξ − δ, ξ + δ] (0 before, 1 after), in closed form"""
    a, b, w = xi - d, xi + d, 2 * d
    if x <= a:
        return 0.0, 0.0
    if x <= b:
        z = (x - a) / w
        return w * (z ** 3 - z ** 4 / 2), w * w * (z ** 4 / 4 - z ** 5 / 10)
    t = x - b
    return w / 2 + t, w * w * (1 / 4 - 1 / 10) + (w / 2) * t + t * t / 2


def solve_ends(ends: tuple, length: float, xi: float, d: float) -> tuple:
    """ends = (q0, s0, q1_end, s1_end): q and dq/dP at the window's left end and right end; → (q0, s0, c1, c2, ξ, δ)
    with q″ = c1 + (c2 − c1)·S. The transition must lie inside the window."""
    u0, s0, u1, s1 = ends
    if not (xi - d > 0 and xi + d < length):
        raise ValueError(f"the transition [{xi - d:g}, {xi + d:g}] must lie inside the window (0, {length:g})")
    G0L, G1L = _G(length, xi, d)
    a11, a12, b1 = length - G0L, G0L, s1 - s0
    a21, a22, b2 = length * length / 2 - G1L, G1L, u1 - u0 - s0 * length
    det = a11 * a22 - a12 * a21
    q1 = (b1 * a22 - a12 * b2) / det
    q2 = (a11 * b2 - b1 * a21) / det
    return (u0, s0, q1, q2, xi, d)


@dataclass(frozen=True)
class SeamJoin:
    """One join: the window [p_lo, p_hi] in the caller's P unit, and the solved coefficients."""
    p_lo: float
    p_hi: float
    coeffs: tuple

    @classmethod
    def between(cls, left, right, p_lo: float, p_hi: float, knot: float, half_width: float) -> "SeamJoin":
        """left(p) and right(p) → (q, dq/dP) of each source; left is read at p_lo, right at p_hi only. `knot` is the
        transition's centre as a P (not an offset), `half_width` its half-width, in the same unit."""
        q0, s0 = left(p_lo)
        q1, s1 = right(p_hi)
        return cls(p_lo, p_hi, solve_ends((q0, s0, q1, s1), p_hi - p_lo, knot - p_lo, half_width))

    def holds(self, p: float) -> bool:
        return self.p_lo <= p <= self.p_hi

    def _inside(self, p: float) -> None:
        """the join is defined on its window only: outside it, the window's polynomial is not a value (r2 n3)"""
        if not self.holds(p):
            raise ValueError(f"P {p:g} is outside the join's window [{self.p_lo:g}, {self.p_hi:g}]")

    def value(self, p: float) -> float:
        self._inside(p)
        u0, s0, q1, q2, xi, d = self.coeffs
        x = p - self.p_lo
        _g0, g1 = _G(x, xi, d)
        return u0 + s0 * x + q1 * x * x / 2 + (q2 - q1) * g1

    def slope(self, p: float) -> float:
        self._inside(p)
        u0, s0, q1, q2, xi, d = self.coeffs
        x = p - self.p_lo
        g0, _g1 = _G(x, xi, d)
        return s0 + q1 * x + (q2 - q1) * g0

    def curvature(self, p: float) -> float:
        self._inside(p)
        _u0, _s0, q1, q2, xi, d = self.coeffs
        return q1 + (q2 - q1) * smoothstep((p - self.p_lo - xi) / d)
