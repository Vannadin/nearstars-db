# 적분 걸음 — Dormand–Prince 5(4) 내장 쌍, 적응 걸음, 사건 착지와 사건 폭주 방지 (phase-1 설계 §A1.3 · §A1.8)
"""Embedded Dormand–Prince 5(4) stepper with step control, event location and an event guard.

Frozen design: rewrite/phase1-design.frozen.md §A1.3 (events, landing), §A1.8 (stepper, event guard).
Implementation registration: rewrite/phase1-a1-impl.md, step S1.

The stepper knows nothing about planets. It integrates dy/dx = f(x, y) for a tuple y, in either direction of x,
and stops at the end point, at an event, or with a typed stop record. It never raises for a physical reason:
- `f` may return a `Stop` (e.g. a material refusal from the adapter) instead of a derivative tuple. The step is
  then rejected and h shrinks; if it still refuses at h_min, the run stops with that record (kind "refused").
  One exception (read-view §4.4, C4): a Stop whose record is a dict with `retryable: False` (a read refusal of a
  kind other than extent / past_deepest) stops the run at once, unretried.
  A second one (board 2-87): where the next, shorter step can no longer move an argument of the refused read
  (Options.read_args) and the refusal hangs on that argument, the run stops at once with it (`_stands`). It used to go on
  until the steps ran out.
- Exceptions mean bugs only (design A3).

Coefficients: Dormand & Prince 1980, J. Comput. Appl. Math. 6, 19–26, Table 2 «RK5(4)7M», as carried by
engine/interior.py:161–172 at 097a8aa3 (checked 2026-09-28 against the paper and scipy 1.13.1 RK45; the test
re-checks against scipy). B5 = b̂ (5th order, propagated), B4 = b (4th order, error pair).
"""
from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field, replace
from fractions import Fraction as Fr
from typing import Callable, Sequence

C = (Fr(0), Fr(1, 5), Fr(3, 10), Fr(4, 5), Fr(8, 9), Fr(1), Fr(1))
A = ((),
     (Fr(1, 5),),
     (Fr(3, 40), Fr(9, 40)),
     (Fr(44, 45), Fr(-56, 15), Fr(32, 9)),
     (Fr(19372, 6561), Fr(-25360, 2187), Fr(64448, 6561), Fr(-212, 729)),
     (Fr(9017, 3168), Fr(-355, 33), Fr(46732, 5247), Fr(49, 176), Fr(-5103, 18656)),
     (Fr(35, 384), Fr(0), Fr(500, 1113), Fr(125, 192), Fr(-2187, 6784), Fr(11, 84)))
B5 = (Fr(35, 384), Fr(0), Fr(500, 1113), Fr(125, 192), Fr(-2187, 6784), Fr(11, 84), Fr(0))
B4 = (Fr(5179, 57600), Fr(0), Fr(7571, 16695), Fr(393, 640), Fr(-92097, 339200), Fr(187, 2100), Fr(1, 40))

_C = tuple(float(c) for c in C)
_A = tuple(tuple(float(a) for a in row) for row in A)
_B5 = tuple(float(b) for b in B5)
_E = tuple(float(b5 - b4) for b5, b4 in zip(B5, B4))   # 5th − 4th order weights: err = h Σ E_i k_i

Vec = tuple


class TJumpRefusal(ValueError):
    """A T-jump hook's named refusal (reg-coexistence note 6): the stepper turns it into Stop("tjump_refused"). The
    only exception the stepper catches around a hook's t_jump; anything else propagates (read-view §4.4)."""


@dataclass(frozen=True)
class Stop:
    """A typed reason the integration (or one derivative evaluation) cannot go on. `kind` is a short tag;
    `record` carries the caller's payload (e.g. a refusal from the material adapter)."""
    kind: str
    record: object = None
    state: object = None    # phase-1 note 13 §3: {m, r, P, T} of the last accepted node, set by the pass (solve.inward)
    stands: int | None = None    # board 2-87: the component of y the refusal hangs on, which the shortest step no longer moves


class CoexistToken(dict):
    """A coexistence segment's run-local state (reg-coexistence §3.1; note 4 B2″): the only `enter` result that starts a
    segment. It lives in the run, never in the view, and is returned in Result.coexist."""


@dataclass(frozen=True)
class CoexistRecord:
    """An `enter` result that starts no segment (note 4 B2″): kind «sharp» (no segment in the read), «finding» (a
    non-swap cut's δs, for BA) or «restart» (a curve end's Δs). Its values go to Result.coexist, never into a name."""
    kind: str
    values: dict


@dataclass(frozen=True)
class Event:
    """g(x, y) = 0 is located and landed on. `scale` sets the landing tolerance |g| ≤ tol·scale.
    `terminal` events end the run; others are reported and the run continues on the new side."""
    name: str
    g: Callable[[float, Vec], float]
    scale: float = 1.0
    terminal: bool = True
    seam: bool = False            # a fixed boundary of the integrand (phase, thermal-set seam, a curve's own seam):
                                  # landed first, so a curve whose branch changes there is never read across it
    component: int | None = None  # g = y[component] − s(y), the seam's value s along the other components (a constant
                                  # P_b, or a record curve's P_b(T)): the landing re-steps read their stages on the
                                  # old side, the value taken from g on each call (_old_side; fixed_grid.py, C164 rule)
    coexist: object = None        # coexistence segment (reg-coexistence §3.1, note 4 S1): the view's hook for a cut
                                  # curve — enter(x, y) → CoexistToken | CoexistRecord | None; rhs(token, f), exit_g(token), exit_scale(token), row_events(token),
                                  # project(token, y). None: today's behaviour, bit for bit
    t_index: int = 2              # reg-coexistence note 6 step 1b: the state component T the curve reads (3: a
                                  # conductive layer's own T); a tagged crossing at 3 is the named Stop tjump_in_conductive_T
    tag: object = None            # read-view registration §4.3: {curve, zone, tagged} from a read; None for table events
    move: object = None           # item 3 note 16: a cell edge's hook, t_new(x, y, g0) → T | None and moved(ok); T and T_ad shift
                                  # at the landed node, the event stays in force (a grid line can be crossed again)
    new_side: str = "walk"        # step 3 note 4: how `_new_side_k1` leaves the seam value — "walk" (ulp by ulp, at most
                                  # NUDGE_MAX) or "jump" (one move of OLD_SIDE_MARGIN, a gibbs-form event's g = ΔG/Δv)
    line: bool = False            # a lid piece's grid line (lid.near_lines): of several crossed in one step only those
                                  # that look nearest are landed (_land_seams); one zero per line along a step is assumed
    level: float | None = None    # g = y[component] − level on the stretches where a cell edge lies on this grid line, None
                                  # between them: the last landing follows the line through a gap, and lands only on an edge



@dataclass(frozen=True)
class Options:
    rtol: float
    floors: tuple                 # per-component absolute floors for the error scale
    h0: float                     # first step (signed by the run direction inside `run`)
    h_min: float                  # |h| below this at a refusing or rejected point is a stop
    h_max: float
    max_steps: int                # accepted + rejected steps per run
    event_tol: float = 1e-12      # landing: |g| ≤ event_tol · scale
    event_rewalks: int = 8        # secant re-steps per event
    event_min_progress: float = 0.0   # same event may not fire again before |x − x_event| ≥ this
    event_restarts_step: int = 4
    event_restarts_run: int = 2000
    fixed: bool = False           # fixed-step classical RK4 (`step_rk4`): h = h0 every step, no error control, a refusing
                                  # stage stops the run (the T2 method term, rewrite/oracle/t2-method-term-registration.md)
    frozen: tuple = ()            # fixed mode: components held at their step-start value through the stages …
    frozen_ref: int = 0           # … and advanced by (k1[j] / k1[ref]) · Δy[ref] (the old engine's T: Euler in P)
    h_cap: object = None          # phase-1 design note 12: (x, y, k1) → the largest |h| allowed from here, or None, where a
                                  # material varies on a scale shorter than the step (a declared fine region)
    step_check: object = None     # phase-1 design notes 13 §1 / 13a / 13b: an object with verdict(x, y, x_new, y_new, k1, k7)
                                  # → "halve" or None (pure: the trial step), and commit(x, y, x_acc, y_acc) → None or a dict
                                  # (state: called with the node actually accepted, a plain step's end or the landing; a dict is
                                  # recorded in Result.band_grazes). Adaptive steps only
    read_args: tuple = ()         # board 2-87: the components of y that f's read of a record depends on (P and the T it reads).
                                  # Empty: no `_stands`. Adaptive steps only


@dataclass
class Counters:
    accepted: int = 0
    rejected: int = 0
    refused_stage: int = 0
    events: int = 0
    band_halved: int = 0          # notes 13 §1 / 13a: steps retried at h/2 by step_check (not error rejections)
    rewalks: int = 0
    # A1 impl note 9 (EXACT) E7: rejected trials whose end shows a live seam's sign change (tried); of them, no root
    # found by _land (unlanded), the old-side replacement refused or above the error test (failed), accepted
    # (replaced); of those, accepted with no event firing on the accurate end (no_landing: the crossing was the error)
    exact_tried: int = 0
    exact_unlanded: int = 0
    exact_failed: int = 0
    exact_replaced: int = 0
    exact_no_landing: int = 0


@dataclass(frozen=True)
class Result:
    x: float
    y: Vec
    stop: Stop                    # kind: "end" | "event" | "refused" | "h_min" | "max_steps" | "chatter"
    event: str | None = None
    h_last: float = 0.0
    path: tuple = ()              # accepted (x, y, f(x, y)) nodes, including the start and the end point
    events: tuple = ()            # non-terminal events landed: (name, x, y)
    counters: Counters = field(default_factory=Counters)
    band_grazes: tuple = ()       # step_check's floor acceptances (notes 13 §1 / 13a)
    coexist: tuple = ()           # note 4: the coexistence segments walked, one token each (entry, exit, Δs, φ, ρ jumps)


def _axpy(y: Vec, h: float, ks: Sequence[Vec], w: Sequence[float]) -> Vec:
    n = len(y)
    # P1R-G1-C-02: math.fsum, correctly rounded, so Python 3.11 (naive sum) and 3.12 (compensated sum) agree
    return tuple(y[j] + h * math.fsum(w[i] * ks[i][j] for i in range(len(w)) if w[i] != 0.0) for j in range(n))


def step(f, x: float, y: Vec, h: float, k1: Vec, stage_f=None):
    """One DP5(4) step from (x, y) with first stage k1 = f(x, y). Returns (y_new, err, k7) or a Stop from f.
    k7 = f(x + h, y_new) (FSAL), reused as the next step's k1. `stage_f` (a landing re-step's old-side reading,
    P1R-G1-R-05) replaces f in stages 2–6, as step_rk4's does in its inner stages; the FSAL stage is f's."""
    ks = [k1]
    for i in range(1, 7):
        yi = _axpy(y, h, ks, _A[i])
        k = (f if stage_f is None or i == 6 else stage_f)(x + _C[i] * h, yi)
        if isinstance(k, Stop):
            return k
        ks.append(k)
    y_new = _axpy(y, h, ks, _B5)            # equals stage 7's argument (row 7 of A = B5)
    err = tuple(h * math.fsum(_E[i] * ks[i][j] for i in range(7)) for j in range(len(y)))   # G1-C-02
    return y_new, err, ks[6]


def step_rk4(f, x: float, y: Vec, h: float, k1: Vec, frozen: tuple = (), ref: int = 0, stage_f=None):
    """One classical RK4 step (Kutta 1901: weights 1/6, 1/3, 1/3, 1/6) from (x, y) with k1 = f(x, y), in the form of
    interior.py's fixed path at 097a8aa3 (`_rk`): components in `frozen` keep their step-start value in every stage and
    are advanced after the step by (k1[j] / k1[ref]) · Δy[ref]. Returns (y_new, zero err, f(x + h, y_new)) or a Stop.
    `stage_f` (a landing re-step's old-side reading) replaces f in stages 2–4 only; the end derivative is f's."""
    fs = f if stage_f is None else stage_f

    def at(w):
        return tuple(y[j] if j in frozen else y[j] + w[j] for j in range(len(y)))
    k2 = fs(x + 0.5 * h, at(tuple(0.5 * h * k for k in k1)))
    if isinstance(k2, Stop):
        return k2
    k3 = fs(x + 0.5 * h, at(tuple(0.5 * h * k for k in k2)))
    if isinstance(k3, Stop):
        return k3
    k4 = fs(x + h, at(tuple(h * k for k in k3)))
    if isinstance(k4, Stop):
        return k4
    inc = [h / 6.0 * (a + 2.0 * b + 2.0 * c + d) for a, b, c, d in zip(k1, k2, k3, k4)]
    for j in frozen:
        inc[j] = k1[j] / k1[ref] * inc[ref] if k1[ref] != 0.0 else h * k1[j]
    y_new = tuple(a + b for a, b in zip(y, inc))
    k_end = f(x + h, y_new)
    if isinstance(k_end, Stop):
        return k_end
    return y_new, tuple(0.0 for _ in y), k_end


#: light-grid formal step 3 §4.2 (frozen 54ac771a): the most ulps `_new_side_k1` moves the seam component off the seam
#: value to reach the new side; 64 ulps is a relative move of about 1.4e-14 in that component. The registered probe at
#: 30e68825 saw 1 ulp on all 735 calls (artifacts pc/ea-kernel/formal/step3-probe/summary.out).
NUDGE_MAX = 64


def _new_side_k1(f, ev: Event, x: float, y: Vec, k1: Vec, g0: float):
    """After landing a seam (both modes): k1 read on the new side. A landed node may sit exactly on the seam (g = 0),
    where the material reads its old branch; the full fixed step that follows weights that k1 by 1/6, so a density
    jump at the seam would put an O(Δρ/ρ · dr / 6) error into r (Earth 23.83 GPa at 1369 K: −84 m, 3717 vs 4407
    kg/m³). The old engine starts the step after a phase landing on the opposite phase (interior.py «다음 걸음은 판정
    없이 반대 상으로 시작한다»); here the derivative is read one ulp past the seam. The state is not moved.
    Adaptive mode (P1R-G1-C-01): the landed FSAL stage k_e is that same old-branch read, and the error estimate
    weights k1 by E₁ ≈ 0.0012 against 35/384 in the solution, so it went uncontrolled (−0.066 m in r per seam on the
    review's toy, ~1.5e-8 in F); the next step now starts from the new side's k1 here too.
    Light-grid formal step 3 §4: the walk off the seam value is at most NUDGE_MAX ulps. A g of None on the way is
    Stop «seam_side_undefined» (it was read as 0 and the loop went on); no crossing within the bound is Stop
    «seam_side_unreached» (a flipped `toward` used to spin). The caller turns either into a refused run."""
    c = ev.component
    g = ev.g(x, y)
    if g is None or g * g0 < 0.0:
        return k1
    toward = math.inf if g0 < 0.0 else -math.inf
    v = y[c] - g                                    # the seam value
    if ev.new_side == "jump":                       # step 3 note 4: a gibbs-form g = (G_a − G_b)/(v_a − v_b) carries G's
        # rounding over Δv, ~v/|Δv| ulps of P near the seam (91–554 on test_switchover's planted 3717 → 3720 kg/m³), so
        # no ulp bound fits every Δv. One move to the mirror of `_old_side`'s clamp, then one sign check.
        vv = v - math.copysign(OLD_SIDE_MARGIN * abs(v), g0)
        yy = tuple(vv if j == c else w for j, w in enumerate(y))
        moved = round(abs(vv - v) / math.ulp(v)) if v != 0.0 else 0      # the jump in ulps of v, for the refusal
        gy = ev.g(x, yy)
        if gy is None:
            return Stop("seam_side_undefined", {"event": ev.name, "x": x, "nudges": moved, "new_side": "jump"})
        if gy * g0 < 0.0:
            return f(x, yy)
        return Stop("seam_side_unreached", {"event": ev.name, "x": x, "nudges": moved, "g": gy,
                                            "new_side": "jump"})    # note 4 ed. 3: names the bound that applied
    yy = tuple(math.nextafter(v, toward) if j == c else w for j, w in enumerate(y))
    nudges, gy = 1, None                            # light-grid formal step 3 §4: ulps moved off the seam value
    while True:
        if nudges > NUDGE_MAX:                      # at most NUDGE_MAX ulps; past it, a named Stop
            return Stop("seam_side_unreached", {"event": ev.name, "x": x, "nudges": nudges - 1, "g": gy})
        gy = ev.g(x, yy)
        if gy is None:                              # undefined past the seam: a named Stop, never read as 0
            return Stop("seam_side_undefined", {"event": ev.name, "x": x, "nudges": nudges})
        if gy * g0 < 0.0:
            return f(x, yy)
        yy = tuple(math.nextafter(w, toward) if j == c else w for j, w in enumerate(yy))
        nudges += 1


def _stepper(opt, stage_f=None):
    if not opt.fixed:
        return step if stage_f is None else (lambda f, x, y, h, k1: step(f, x, y, h, k1, stage_f))
    return lambda f, x, y, h, k1: step_rk4(f, x, y, h, k1, opt.frozen, opt.frozen_ref, stage_f)


def _distance(ev, x, y):
    """g, or the plain distance to a grid line (Event.level) where the line has no value; None where neither exists."""
    g = ev.g(x, y)
    return y[ev.component] - ev.level if g is None and ev.level is not None else g


#: P1R-G1-C-03: the other events are tested at a re-step this relative fraction short of a landed seam
SEAM_NEAR_FRAC = 1e-9
#: relative margin of the old-side stage clamp (interior.py's p_b(1 + 4e-12) for its outward pass, r2's H5 audit item 12).
#: At exactly the seam value a curve seam (the 20 GPa Monteux join, −1 K) reads its new branch, so a clamp onto the seam
#: itself left P(s) discontinuous and the landing chattered at |g| ≈ 20 Pa (Earth 2067–2131 K, 88 O9 points, fc0edb3a).
OLD_SIDE_MARGIN = 4e-12
#: a landed point lies up to one tolerance past its own line; a second line this many of its tolerances ahead is farther on
LINE_MARGIN = 4.0


def _old_side(f, ev: Event, g0: float):
    """f read with ev's component held on g0's side of the seam (at the seam when a stage crosses it): the old
    engine's landing step (interior.py CUT_STAGE_OLD_SIDE, C164 note 1 blade 1: «the stage density of a phase-boundary
    landing step is bound to the old phase side»). Without it a full fixed step crossing a density jump makes the
    re-step's end state jump in s, and the secant cannot land (Earth's 23.83 GPa seam: |g| stuck at 2.4e6 Pa)."""
    c = ev.component

    def fo(x, y):
        g = ev.g(x, y)
        if g is not None and g * g0 <= 0.0:
            v = y[c] - g                                # the seam value; the stage sits just on the old side of it,
            v += math.copysign(OLD_SIDE_MARGIN * abs(v), g0)    # as the old clamp p_b(1 ± 4e-12): a curve seam's
            y = tuple(v if j == c else w for j, w in enumerate(y))   # own branch at exactly p_b may be the new one
        return f(x, y)
    return fo


def err_norm(err: Vec, y0: Vec, y1: Vec, rtol: float, floors: tuple) -> float:
    return max(abs(e) / (rtol * max(abs(a), abs(b), fl)) for e, a, b, fl in zip(err, y0, y1, floors))


def next_h(h: float, en: float, accepted: bool) -> float:
    """Step-size update of the old engine (R-RK-3's form): accept → h·min(5, 0.9 en^(−1/5)),
    reject → h·max(0.2, 0.9 en^(−1/4))."""
    if en <= 0.0:
        return h * 5.0
    if accepted:
        return h * min(5.0, 0.9 * en ** -0.2)
    return h * max(0.2, 0.9 * en ** -0.25)


def _stands(f, x: float, y: Vec, h: float, h_next: float, k1: Vec, args: tuple):
    """Board 2-87, at a step h whose read refused: the refusal, with the argument it hangs on (Stop.stands), if that argument
    stands still; else None. It stands still where its slope is not zero and a step of h_next, the next to be tried, leaves
    it the same number. The refusal hangs on it if the step's end (first order) refuses, and answers with that argument
    alone set back. Nothing is read unless an argument stands still."""
    still = [j for j in args if k1[j] != 0.0 and y[j] + h_next * k1[j] == y[j]]
    if not still:
        return None
    end = tuple(a + h * b for a, b in zip(y, k1))
    got = f(x + h, end)
    if isinstance(got, Stop):
        for j in still:
            if not isinstance(f(x + h, tuple(y[j] if i == j else v for i, v in enumerate(end))), Stop):
                return replace(got, stands=j)
    return None


def _land(f, ev: Event, x: float, y: Vec, k1: Vec, s_hi: float, out_hi, g0: float, opt: Options, cnt: Counters, last=False):
    """Locate g = 0 inside a step of signed length s_hi from (x, y), g(x, y) = g0, and land just past it.
    Secant/Illinois on real DP steps of length s (no interpolant), at most `event_rewalks` re-steps; `out_hi` is
    the full step already taken. Convergence is judged on the **true** g of the new-side iterate, never on the
    Illinois-halved value (r2 S5 N). Returns ((x_e, y_e, k_e, s_e), (s_lo, out_lo)) — the landed new-side node with its
    length from x (under a few ulp of x not what x_e − x gives: compare and step with s_e), and the last old-side re-step
    (None if none was taken) — or a Stop: "event_unlanded", or a re-step's refusal.
    `last`: when the re-steps are spent and the old side is within the tolerance already, one more aims at half the
    tolerance past zero. A try that ends just short of the curve otherwise repeats itself while the far end is only halved
    down, wherever the step began. EXACT's look ahead does not ask for it: there an unlanded root is not a stop, and the
    step goes on."""
    lo, g_lo = 0.0, g0
    g_lo_true = g0
    hi = s_hi
    # P1R-G1-R-05: both modes; a landing re-step's stages read the old side, so none straddles the seam (§A1.3)
    stepf = _stepper(opt, _old_side(f, ev, g0) if ev.component is not None and g0 else None)
    g_hi = g_hi_true = ev.g(x + hi, out_hi[0])
    if g_hi is None and last and ev.level is not None:    # a grid line without a value at the step's end: its plain distance
        g_hi = g_hi_true = out_hi[0][ev.component] - ev.level
    best = (hi, out_hi)
    old_side = None
    side = 0
    tol = opt.event_tol * ev.scale

    def g_at(x_, y_):
        g = ev.g(x_, y_)
        return y_[ev.component] - ev.level if g is None and last and ev.level is not None else g
    for it in range(opt.event_rewalks + 1):
        if g_hi_true is not None and abs(g_hi_true) <= tol and g_hi_true * g0 <= 0.0:
            s_e, (y_e, _err, k_e) = best
            if ev.g(x + s_e, y_e) is None:
                return Stop("no_edge_here", {"event": ev.name, "x": x + s_e})
            return (x + s_e, y_e, k_e, s_e), old_side
        if it == opt.event_rewalks:
            if not last or g_hi_true is None or abs(g_lo_true) > tol or g_hi_true * g0 > 0.0:
                break
            s = lo + (math.copysign(0.5 * tol, -g0) - g_lo_true) * (hi - lo) / (g_hi_true - g_lo_true)
            cnt.rewalks += 1
            o = stepf(f, x, y, s, k1)
            gs = None if isinstance(o, Stop) else g_at(x + s, o[0])
            if gs is None or not (gs * g0 <= 0.0 and abs(gs) <= tol):
                break
            if ev.g(x + s, o[0]) is None:
                return Stop("no_edge_here", {"event": ev.name, "x": x + s})
            return (x + s, o[0], o[2], s), old_side
        s = hi - g_hi * (hi - lo) / (g_hi - g_lo)
        if not (min(lo, hi) < s < max(lo, hi)):
            s = 0.5 * (lo + hi)
        cnt.rewalks += 1
        o = stepf(f, x, y, s, k1)
        if isinstance(o, Stop):
            return o
        gs = g_at(x + s, o[0])
        if gs is None:                         # note 17 §6 (G1-R-07): the curve's domain, not the rewalk cap
            return Stop("event_undefined", {"event": ev.name, "x": x + s, "rewalks": it})
        if gs * g0 > 0.0:                     # still on the old side
            lo, g_lo = s, gs
            g_lo_true = gs
            old_side = (s, o)
            if side == -1:
                g_hi *= 0.5                    # Illinois (the secant weight only)
            side = -1
        else:
            hi, g_hi = s, gs
            g_hi_true = gs
            best = (s, o)
            if side == 1:
                g_lo *= 0.5
            side = 1
    return Stop("event_unlanded", {"event": ev.name, "g": g_hi_true, "tol": tol, "rewalks": opt.event_rewalks,
                                   "x": x + hi})


def _land_seams(f, seams, x: float, y: Vec, k1: Vec, h: float, out, g_prev: dict, opt: Options, cnt: Counters, last=False):
    """The landings of the seams one step crossed, as (event, what _land gave), in the order given. Of the marked lines
    (Event.line) first the one is landed that a straight line between the step's ends puts nearest, then, as long as there
    is one, any that at the nearest line's landed point is not clearly on its old side yet (more than LINE_MARGIN
    tolerances; a g without a value there is not clear). A line left out is on its old side where the step lands, so the
    next step meets it. `last`: the step was accepted, and a landing that stops ends the search, as it ends the pass. In
    the look ahead the others are still tried."""
    lines = [ev for ev in seams if ev.line]
    if len(lines) < 2:
        lines = []
    got = {}

    def land(ev):
        res = _land(f, ev, x, y, k1, h, out, g_prev[ev.name], opt, cnt, **({"last": True} if last else {}))
        if isinstance(res, Stop) and res.kind == "no_edge_here":
            return False                              # the path passes the line in a gap: nothing is crossed there
        got[ev.name] = res
        return last and isinstance(res, Stop)

    def done():
        return [(ev, got[ev.name]) for ev in seams if ev.name in got]
    for ev in seams:
        if ev not in lines and land(ev):
            return done()

    def guess(ev):
        g0, g1 = g_prev[ev.name], ev.g(x + h, out[0])
        if g1 is None:                                # a grid line without a value at the step's end: its plain distance
            g1 = out[0][ev.component] - ev.level
        return g0 / (g0 - g1) if g0 != g1 else 0.0
    near, left = None, sorted(lines, key=guess)

    def may_be_nearest(ev):
        if near is None:
            return True
        g0, g = g_prev[ev.name], ev.g(near[0], near[1])
        return g is None or not (g * g0 > 0.0 and abs(g) > LINE_MARGIN * opt.event_tol * ev.scale)
    while (ev := next(filter(may_be_nearest, left), None)) is not None:
        left.remove(ev)
        if land(ev):
            return done()
        if ev.name in got and not isinstance(got[ev.name], Stop) and (near is None or abs(got[ev.name][0][3]) < abs(near[3])):
            near = got[ev.name][0]
    return done()


def _crossed(g0, g1) -> bool:
    """A sign change of g; an event whose g is undefined at either end (None: no curve there) does not cross."""
    if g0 is None or g1 is None:
        return False
    return g0 * g1 < 0.0 or (g1 == 0.0 and g0 != 0.0)


def _edge_on(ev: Event, x0: float, y0: Vec, d0: Vec, x1: float, y1: Vec, d1: Vec) -> bool:
    """Whether an edge lies on the grid line `ev` (Event.level) where the step crosses it. The place is taken from the cubic
    through the step's ends and their derivatives: false position on the one component, the kept end's weight halved."""
    c, level, h = ev.component, ev.level, x1 - x0
    p, q, r, s = y0[c] - level, d0[c], y1[c] - level, d1[c]
    lo, hi, g_lo, g_hi, side = 0.0, 1.0, p, r, 0
    for _ in range(60):
        t = hi - g_hi * (hi - lo) / (g_hi - g_lo) if g_hi != g_lo else 0.5 * (lo + hi)
        if not lo < t < hi:
            break
        g = (1 + 2 * t) * (1 - t) ** 2 * p + h * t * (1 - t) ** 2 * q + t * t * (3 - 2 * t) * r + h * t * t * (t - 1) * s
        if abs(g) <= 1e-13 * level:
            break
        if (g < 0.0) == (p < 0.0):
            lo, g_lo, g_hi, side = t, g, g_hi * 0.5 if side == -1 else g_hi, -1
        else:
            hi, g_hi, g_lo, side = t, g, g_lo * 0.5 if side == 1 else g_lo, 1
    t = min(max(t, 0.0), 1.0)
    w = (1 + 2 * t) * (1 - t) ** 2, h * t * (1 - t) ** 2, t * t * (3 - 2 * t), h * t * t * (t - 1)
    z = tuple(level if j == c else w[0] * a + w[1] * b + w[2] * e + w[3] * d for j, (a, b, e, d) in enumerate(zip(y0, d0, y1, d1)))
    return ev.g(x0 + t * h, z) is not None


def _lines(live) -> list:
    """The grid lines (Event.level) among the events in force, by component: [(component, levels in order, their events)]."""
    by = {}
    for ev in live:
        if ev.level is not None and ev.seam:
            by.setdefault(ev.component, []).append(ev)
    return [(c, [e.level for e in evs], evs) for c, evs in ((c, sorted(evs, key=lambda e: e.level)) for c, evs in by.items())]


def _passed_unseen(lines, g_prev: dict, g_new: dict, x: float, y: Vec, k1: Vec, x_new: float, y_new: Vec, k7: Vec, tol: float) -> dict:
    """The grid lines a step passed that `_crossed` cannot see, since g has no value at one of its ends, and that have an edge
    where the step crosses them: name → the state's plain distance to the line at the step's start. A line within the landing
    tolerance of the start is the one just landed, or as good as landed, and is left out."""
    out = {}
    for c, levels, evs in lines:
        lo, hi = sorted((y[c], y_new[c]))
        for ev in evs[bisect.bisect_left(levels, lo):bisect.bisect_right(levels, hi)]:
            if g_prev[ev.name] is not None and g_new[ev.name] is not None:
                continue
            g0, g1 = y[c] - ev.level, y_new[c] - ev.level
            if abs(g0) > tol * ev.scale and _crossed(g0, g1) and _edge_on(ev, x, y, k1, x_new, y_new, k7):
                out[ev.name] = g0
    return out


def run(f, x0: float, y0: Vec, x1: float, opt: Options, events: Sequence[Event] = (),
        disabled_until: dict | None = None, on_accept: Callable[[float, Vec], None] | None = None,
        m_of: Callable[[float, Vec], float] = lambda x, _y: x) -> Result:
    """Integrate from x0 to x1 (either direction). Stops at x1, at the first terminal event, or with a Stop.
    `on_accept(x, y)` is called at every accepted node, the start included (e.g. the graze monitor, §A1.3).

    Events (r2 B1, B2): of all events that change sign inside an accepted step, the **earliest** crossing is landed
    (each candidate is located, the nearest to x wins) and the integration restarts there; the rest of the step is
    re-taken from the event, so a later crossing is seen again. The event guard stops with kind "chatter" and the
    cap that tripped: EVENT_REWALKS (a crossing not landed to |g| ≤ event_tol·scale within event_rewalks re-steps),
    EVENT_MIN_PROGRESS (an event changes sign again before |x − x_last| ≥ event_min_progress —
    a real crossing is never skipped), EVENT_RESTARTS_STEP (one event landing more than event_restarts_step times
    since the last plain step; note 17 §1), EVENT_RESTARTS_SOLVE (more than event_restarts_run landings in the run).
    After a landing the controller restarts from the event with h = min(|h of the crossing step|, h_max) and no
    error history (the step-size rule has none).

    `m_of(x, y)` is the mass a refusal of this run names as its place: x itself, or y's mass where x is a radius
    (fixed_grid.run_r)."""
    names = [ev.name for ev in events]
    if len(set(names)) != len(names):          # P1R-G1-C-11: event state is keyed by name; two events, one slot
        raise ValueError(f"event names collide: {sorted(n for n in set(names) if names.count(n) > 1)}")
    cnt = Counters()
    stepf = _stepper(opt)
    live = list(events)                             # note 4 S2: the events in force (a segment swaps its curve's out)
    lines, lines_of = [], None                      # the grid lines among them, and the list they were taken from
    seg = None                                      # (curve event, token, material f, exit name, old-side g sign)
    h_restart = None                                # A1 impl note 9: the rejected trial's h, used after the landing
    retired = {}                                    # note 6: name → (event, P_m, band_pa, hook, new-side sign of g)
    for ev in events:                               # note 6 step 5: one stepper run = one mantle pass; no pin carries
        rs_ = getattr(ev.coexist, "run_start", None)
        if rs_ is not None:
            rs_()
    reenter = None                                  # (curve name, x of its exit): a re-fire before min progress refuses
    segs = []                                       # the segments' tokens, for Result.coexist
    direction = 1.0 if x1 >= x0 else -1.0
    x, y = x0, tuple(y0)
    k1 = f(x, y)
    if isinstance(k1, Stop):
        return Result(x, y, Stop("refused", k1), counters=cnt)
    h = direction * min(abs(opt.h0), opt.h_max)
    path = [(x, y, k1)]
    if on_accept is not None:
        on_accept(x, y)
    landed = []
    grazes = []                                     # step_check's floor acceptances
    last_fire = dict(disabled_until or {})          # event name → x of its last landing
    run_events = 0
    # phase-1 design note 17 §1 (G1-R-06): landings per event name since the last plain accepted step; the cap is a
    # chatter guard (one event re-firing), so distinct events landing in a row do not trip it
    in_row: dict = {}
    rejected_in_row = 0
    last_refused = None                             # board 2-87: (the last refused step's Stop, the steps counted then)
    g_prev = {ev.name: ev.g(x, y) for ev in live}

    def stop(kind, record=None):
        return Result(x, y, Stop(kind, record), h_last=h, path=tuple(path), events=tuple(landed), counters=cnt,
                      band_grazes=tuple(grazes), coexist=tuple(segs))

    def check_retired(xa, ya):
        """note 6 step 4, at every accepted node, a landed one included (68 B1 on C3): a retired curve is released
        once the state is on the new side by the curve's own g; another event never releases; g None (the curve
        ended inside the band) stops at once; past 2 × band on the old side stops. Returns the stop, or None."""
        for name in list(retired):
            rev, pm, b_, hk, sg = retired[name]
            gv = rev.g(xa, ya)
            if gv is None:                              # note 7 item 1: a curve end only inside 2 × band
                return stop("refused", Stop("tjump_not_cleared", {"curve": name, "m": xa, "P": ya[1], "T": ya[3],
                                                                  "P_m": pm, "band_pa": b_, "g": None,
                                                                  "reason": "curve_ended"
                                                                  if abs(ya[1] - pm) <= 2.0 * b_ else "not_cleared"}))
            if gv * sg > 0.0:
                del retired[name]
                hk.release()
                if seg is None:
                    live.append(rev)
                    g_prev[name] = gv
            elif abs(ya[1] - pm) > 2.0 * b_:
                return stop("refused", Stop("tjump_not_cleared", {"curve": name, "m": xa, "P": ya[1], "T": ya[3],
                                                                  "P_m": pm, "band_pa": b_, "g": gv,
                                                                  "reason": "not_cleared"}))
        return None

    while True:
        if cnt.accepted + cnt.rejected >= opt.max_steps:
            return stop("max_steps", {"budget": opt.max_steps, **({} if last_refused is None else {"last_refusal": {
                "stop": last_refused[0], "steps_before_end": cnt.accepted + cnt.rejected - last_refused[1]}})})
        if opt.h_cap is not None and not opt.fixed:
            cap = opt.h_cap(x, y, k1)
            if cap is not None and abs(h) > cap:
                h = direction * max(cap, opt.h_min)
        if retired and not opt.fixed and k1[1] != 0.0:   # reg-coexistence note 7 item 1: from a jump to its release
            capj = min(r_[2] for r_ in retired.values()) / abs(k1[1])     # each trial advances |ΔP| ≤ band (the
            if abs(h) > capj:                                               # smallest band), before event location,
                h = direction * max(capj, opt.h_min)                        # EXACT's h_restart included
        if direction * (x + h - x1) > 0.0:
            h = x1 - x
        out = stepf(f, x, y, h, k1)
        if isinstance(out, Stop):
            cnt.refused_stage += 1
            if opt.fixed or abs(h) <= opt.h_min:
                return stop("refused", out)
            if isinstance(out.record, dict) and out.record.get("retryable") is False:
                return stop("refused", out)             # read-view §4.4 (C4): the read said invalid, not unbuilt
            last_refused = (out, cnt.accepted + cnt.rejected)
            h_next = direction * max(abs(h) * 0.25, opt.h_min)
            hung = _stands(f, x, y, h, h_next, k1, opt.read_args) if opt.read_args else None
            if hung is not None:
                return stop("refused", hung)            # board 2-87
            h = h_next
            continue
        y_new, err, k7 = out
        if not (all(map(math.isfinite, y_new)) and all(map(math.isfinite, err))):
            # phase-1 design note 17 §6 (G1-C-07): a non-finite state is a refusing stage, not a value the error
            # norm's max may drop; retried shorter, and at h_min a typed stop
            cnt.refused_stage += 1
            bad = Stop("non_finite", {"m": x + h, "y": tuple(y_new), "err": tuple(err)})
            if opt.fixed or abs(h) <= opt.h_min:
                return stop("refused", bad)
            h = direction * max(abs(h) * 0.25, opt.h_min)
            continue
        en = 0.0 if opt.fixed else err_norm(err, y, y_new, opt.rtol, opt.floors)
        if en > 1.0 and not opt.fixed and seg is None and h_restart is None:
            # A1 impl note 9 (EXACT): a rejected trial whose end shows a live seam's sign change. The seam's root on
            # that trial (the engine's own _land) is the target; the step to it, every stage (k7 included) read on the
            # old side, replaces the trial if it passes the error test, and goes through the ordinary accepted-step
            # path (events, guards, landing, coexist). After a landing the run restarts at the rejected trial's h; a
            # replacement that lands nothing is a plain step, its own error norm feeding the controller (68 n1)
            best_l, tried = None, False
            for ev, got in _land_seams(f, [ev for ev in live if ev.seam and _crossed(g_prev[ev.name], ev.g(x + h, y_new))],
                                       x, y, k1, h, out, g_prev, opt, cnt):
                tried = True
                if not isinstance(got, Stop) and (best_l is None or abs(got[0][3]) < abs(best_l[2])):
                    best_l = (ev, got[0][0], got[0][3])
            if tried:
                cnt.exact_tried += 1
                if best_l is None:
                    cnt.exact_unlanded += 1
            # the length is the one the root was found with, not x_e − x: under a few ulp of x the two differ by as much
            if best_l is not None:
                ev, x_e, s_e = best_l
                g0e = g_prev[ev.name]                   # every stage, k7 included, on the old side (note 9 §1),
                fo = _old_side(f, ev, g0e) if ev.component is not None and g0e else f    # under _land's guard (68 n1)
                o2 = _stepper(opt, None)(fo, x, y, s_e, k1)
                en2 = None if isinstance(o2, Stop) else err_norm(o2[1], y, o2[0], opt.rtol, opt.floors)
                if en2 is None or en2 > 1.0:
                    cnt.exact_failed += 1
                else:
                    cnt.exact_replaced += 1
                    cnt.rejected += 1                   # the replaced trial
                    h_restart = h
                    k7n = f(x_e, o2[0])                 # the FSAL k7 re-read unclamped at the root
                    if isinstance(k7n, Stop):
                        return stop("refused", k7n)
                    h, out = s_e, (o2[0], o2[1], k7n)
                    y_new, err, k7 = out
                    en = en2
        if en > 1.0:
            cnt.rejected += 1
            rejected_in_row += 1
            if abs(h) <= opt.h_min:
                return stop("h_min", {"h": h, "h_min": opt.h_min, "m_at": x, "err_norm": en,
                                      "rejected_in_row": rejected_in_row})
            h = direction * max(abs(next_h(h, en, False)), opt.h_min)
            continue
        rejected_in_row = 0
        x_new = x + h
        chk = opt.step_check if not opt.fixed else None    # notes 13 §1 / 13a: adaptive steps only (r2 H1)
        if chk is not None and chk.verdict(x, y, x_new, y_new, k1, k7) == "halve":
            cnt.band_halved += 1
            h = h * 0.5
            h_restart = None                          # 68 B2 on C2: a halved replacement is abandoned (counted
            continue                                  # replaced and band_halved); the next trial is a plain one
        g_new = {ev.name: ev.g(x_new, y_new) for ev in live}
        if lines_of is not live:
            lines, lines_of = _lines(live), live
        unseen = _passed_unseen(lines, g_prev, g_new, x, y, k1, x_new, y_new, k7, opt.event_tol) if lines else {}
        if unseen:                                    # g has no value at an end: the line's own place stands in for it, and the
            g_prev = {**g_prev, **unseen}             # landing decides, as for any other line, whether an edge is there
        crossing = [ev for ev in live if ev.name in unseen or _crossed(g_prev[ev.name], g_new[ev.name])]
        for ev in [ev for ev in crossing if opt.fixed and ev.seam and ev.component is not None and g_prev[ev.name]]:
            # 2-24, design note 7: a fixed step holds T at its start, so on a curve steep in T its stages may meet the
            # new side where the step's end does not. Re-taken on the old side, as every landing re-step is, the whole
            # step then ends short of the curve: that step is the one accepted, and there is nothing to land (it used to
            # stop as «chatter»)
            o = _stepper(opt, _old_side(f, ev, g_prev[ev.name]))(f, x, y, h, k1)
            ge = None if isinstance(o, Stop) else ev.g(x_new, o[0])
            if ge is not None and ge * g_prev[ev.name] > 0.0:
                cnt.rewalks += 1
                out, (y_new, err, k7) = o, o
                g_new = {e_.name: e_.g(x_new, y_new) for e_ in live}
                crossing = [e_ for e_ in live if _crossed(g_prev[e_.name], g_new[e_.name])]
                break
        landings = _land_seams(f, [ev for ev in crossing if ev.seam], x, y, k1, h, out, g_prev, opt, cnt, last=True) \
            if crossing else []
        if not landings:                              # no seam crossed, or each in a gap of its line
            crossing = [ev for ev in crossing if not ev.seam]
        if crossing:
            # seams first (r2 S5 B2): land the earliest seam crossed in this step; other events are then tested only
            # on the old side of it, so a curve whose branch changes at the seam is never read across it
            limit = None                              # (s_lo, out_lo): the old-side end the other events may use
            best = None
            for ev, got in landings:
                if isinstance(got, Stop):
                    if got.kind == "event_unlanded":
                        return stop("chatter", {**got.record, "count": run_events, "cap_name": "EVENT_REWALKS",
                                                "cap_value": opt.event_rewalks})
                    return stop("refused", got)
                node, lo_side = got
                if best is None or abs(node[3]) < abs(best[1][3]):
                    best, limit = (ev, node), lo_side
            others = [ev for ev in live if not ev.seam]
            if best is not None:
                # P1R-G1-C-03 / G1-R-04: the other events are tested at the old-side end nearest the seam. The
                # secant's last old-side iterate (limit) may be far from it, or absent; a re-step to just short of the
                # landed seam (one old-side re-step, the seam's own stage clamp) closes that sliver
                fs, node_s = best
                g0s, back = g_prev[fs.name], SEAM_NEAR_FRAC
                while back < 1.0:
                    s_near = node_s[3] * (1.0 - back)
                    if s_near == 0.0 or (limit is not None and abs(s_near) <= abs(limit[0])):
                        break
                    cnt.rewalks += 1
                    o = _stepper(opt, _old_side(f, fs, g0s) if fs.component is not None and g0s else None)(
                        f, x, y, s_near, k1)
                    gs = None if isinstance(o, Stop) else _distance(fs, x + s_near, o[0])
                    if gs is not None and gs * g0s > 0.0:
                        limit = (s_near, o)
                        break
                    if abs(g0s) <= opt.event_tol * fs.scale:      # the step starts on the seam: nothing lies before it
                        break
                    # board 2-69: the node lies past the seam, within the landing tolerance, by more than that sliver. Go back
                    # twice as far as it is past, until the re-step ends on the old side or reaches the secant's iterate
                    over = abs(_distance(fs, node_s[0], node_s[1]) or 0.0)
                    back = max(4.0 * back, 2.0 * over / (abs(g0s) + over))
                if limit is None:
                    others = []                       # the seam sits at the step start: nothing lies before it
                else:
                    s_lo, out_lo = limit
                    others = [ev for ev in others if _crossed(g_prev[ev.name], ev.g(x + s_lo, out_lo[0]))]
                    s_end, out_end = s_lo, out_lo
            else:
                others = [ev for ev in crossing]
                s_end, out_end = h, out
            for ev in others:
                got = _land(f, ev, x, y, k1, s_end, out_end, g_prev[ev.name], opt, cnt, last=True)
                if isinstance(got, Stop):
                    if got.kind == "event_unlanded":
                        return stop("chatter", {**got.record, "count": run_events, "cap_name": "EVENT_REWALKS",
                                                "cap_value": opt.event_rewalks})
                    return stop("refused", got)
                node, _lo = got
                if best is None or abs(node[3]) < abs(best[1][3]):
                    best = (ev, node)
            fired, (x_e, y_e, k_e, _s) = best
            g0_fired = g_prev[fired.name]
            if seg is not None and fired.name != seg[3] and not fired.name.startswith("coexist-row:") \
                    and fired.name.startswith("phase:"):     # 68 B3: any transitions() curve; melt stays terminal
                # reg-coexistence §3.2: another phase curve crossed on the segment (an invariant point) is not built
                return stop("refused", Stop("coexist_crossed", {"segment": seg[0].name, "crossed": fired.name, "m": m_of(x_e, y_e),
                                                                "P": y_e[1], "T": y_e[3]}))
            xe = last_fire.get(fired.name)
            if reenter is not None and fired.name == reenter[0].name and abs(x_e - reenter[1]) < opt.event_min_progress:
                return stop("refused", Stop("coexist_reentered", {"curve": fired.name, "m": m_of(x_e, y_e), "P": y_e[1],
                                                                  "T": y_e[3], "exit_m": reenter[3]}))
            if xe is not None and abs(x_e - xe) < opt.event_min_progress:
                return stop("chatter", {"event": fired.name, "count": run_events, "cap_name": "EVENT_MIN_PROGRESS",
                                        "cap_value": opt.event_min_progress})
            run_events += 1
            in_row[fired.name] = in_row.get(fired.name, 0) + 1
            if in_row[fired.name] > opt.event_restarts_step:
                return stop("chatter", {"event": fired.name, "count": in_row[fired.name], "cap_name": "EVENT_RESTARTS_STEP",
                                        "cap_value": opt.event_restarts_step})
            if run_events > opt.event_restarts_run:
                return stop("chatter", {"event": fired.name, "count": run_events,
                                        "cap_name": "EVENT_RESTARTS_SOLVE", "cap_value": opt.event_restarts_run})
            cnt.accepted += 1
            cnt.events += 1
            if chk is not None:                     # 68 H1: the candidates follow the node accepted, the landing
                got = chk.commit(x, y, x_e, y_e)
                if got is not None:
                    grazes.append(got)
            x, y, k1 = x_e, y_e, k_e
            # impl note 10 item 5: a melting curve's kink, landed as a row of its segment; the hook takes the next branch
            # (before k1 is read) and says whether φ passed 1 in the kink's step, which ends the segment at this node
            seg_over = seg is not None and fired.name.startswith("coexist-row:") and hasattr(seg[0].coexist, "row_exit") \
                and seg[0].coexist.row_exit(seg[1], fired.name, x, y)
            if fired.component is not None:          # G1-C-01: both modes; the adaptive FSAL k1 too
                k1 = _new_side_k1(f, fired, x, y, k1, g_prev[fired.name])
                if isinstance(k1, Stop):
                    if k1.kind in ("seam_side_undefined", "seam_side_unreached"):
                        k1 = Stop(k1.kind, dict(k1.record, x=m_of(x, y)))
                    return stop("refused", k1)
            path.append((x, y, k1))
            if on_accept is not None:
                on_accept(x, y)
            last_fire[fired.name] = x
            if retired:                                 # 68 B1 on C3: the landed node too, before a terminal return
                got = check_retired(x, y)
                if got is not None:
                    return got
            if fired.terminal:
                if seg is not None and hasattr(seg[0].coexist, "layer_end"):    # a melting segment cut here answers
                    y = seg[0].coexist.layer_end(seg[1], x, y)
                elif seg is not None and not fired.name.startswith("melt:"):    # 2-29: as at x1 (68 B3); a melting curve
                    return stop("refused", Stop("coexist_unfinished", {         # keeps its own name
                        "curve": seg[0].name, "m": m_of(x, y), "P": y[1], "T": y[3],
                        "reason": f"layer end on the segment ({fired.name})"}))
                return Result(x, y, Stop("event"), event=fired.name, h_last=h, path=tuple(path),
                              events=tuple(landed), counters=cnt, band_grazes=tuple(grazes), coexist=tuple(segs))
            landed.append((fired.name, x, y))
            if seg is not None and fired.name.startswith("coexist-row:") and not seg_over and hasattr(seg[0].coexist, "row_state"):
                moved = seg[0].coexist.row_state(seg[1], fired.name, y)     # design note 7 item 3: the next leg's T
                if moved is not None:
                    y = moved
                    path.append((x, y, k1))             # the second node, same m; k1 already reads the new leg
            if seg is not None and (fired.name == seg[3] or seg_over):
                # note 4 S2 exit: T and T_ad projected onto T_b(P) (recorded in the token), back on the material; the
                # curve re-armed from the one-ulp-past new-side state (68 B1), g0 the entry's old-side g_prev
                cev, tok, f_mat, _name, g0c = seg
                if seg_over:
                    landed.append((f"coexist-out:{cev.name}", x, y))           # after the kink's own entry
                else:
                    landed[-1] = (f"coexist-out:{cev.name}", x, y)
                y = cev.coexist.project(tok, y)
                f = f_mat
                live = [ev for ev in events if ev.name not in retired]     # note 6 step 3: a retired curve stays out
                c = cev.component
                toward = math.inf if g0c < 0.0 else -math.inf
                yy = y
                for _ in range(64):
                    gy = cev.g(x, yy)
                    if gy is not None and gy * g0c < 0.0:
                        break
                    yy = tuple(math.nextafter(w, toward) if j == c else w for j, w in enumerate(yy))
                # the exit's k1 and the curve's re-arming g both read the new side one ulp past the curve (68 B1/B4);
                # a hook may name the two states (`exit_states`; the tests' mutant subclasses do), else both are yy
                ex = getattr(cev.coexist, "exit_states", None)
                y_k1, y_arm = ex(tok, y, yy) if ex is not None else (yy, yy)
                k1 = f(x, y_k1)
                if isinstance(k1, Stop):
                    return stop("refused", k1)
                if hasattr(cev.coexist, "note_exit"):
                    cev.coexist.note_exit(tok, x, y, k1)
                path.append((x, y, k1))               # the exit's second node, same m (s-read note 1's duplicate x)
                g_prev = {ev.name: ev.g(x, y) for ev in live}
                g_prev[cev.name] = cev.g(x, y_arm)
                last_fire[cev.name] = x
                reenter = (cev, x, g0c, m_of(x, y))
                seg = None
                h = direction * min(abs(h), opt.h_max)
                continue
            if fired.move is not None and seg is None:     # item 3 note 16: the light read's entropy kept across a cell edge
                t_to = fired.move.t_new(x, y, g0_fired)
                if t_to is not None:
                    y_to = (*y[:2], t_to, y[3] + (t_to - y[2]), *y[4:])
                    pairs = [(ev.g(x, y), ev.g(x, y_to)) for ev in live if ev.name != fired.name]
                    ok = not any(a is not None and b is not None and (a * b < 0.0 or (b == 0.0 and a != 0.0)) for a, b in pairs)
                    fired.move.moved(ok)               # another curve between the two T would be passed unseen: T stays
                    if ok and t_to != y[2]:
                        y = y_to
                        k1 = f(x, y)
                        if not isinstance(k1, Stop):
                            k1 = _new_side_k1(f, fired, x, y, k1, g0_fired)
                        if isinstance(k1, Stop):
                            return stop("refused", k1)
                        path.append((x, y, k1))        # the second node, same m, as a T jump's
            tj = getattr(fired.coexist, "t_jump", None) if seg is None and fired.coexist is not None else None
            if tj is not None and fired.t_index == 3:  # note 6 step 1b: the conductive T crossing a wedge tip
                return stop("refused", Stop("tjump_in_conductive_T", {"curve": fired.name, "m": x, "P": y[1],
                                                                       "T": y[3]}))
            if tj is not None:                         # note 6 §1: the fourth outcome, before enter: an s-conserving
                try:                                   # T jump at the landed node, no segment, the curve retired
                    jmp = tj(x, y, g0_fired < 0.0)
                except TJumpRefusal as e:              # the hook's named refusals only (q ≥ 0.9, reach short, no fold,
                    # a ReadRefusal the hook classified by kind); any other exception is an engine error (68 B2 on C3)
                    return stop("refused", Stop("tjump_refused", {"curve": fired.name, "m": x, "why": str(e)}))
                b_ = jmp.get("band_pa")
                if not (b_ is not None and math.isfinite(b_)):
                    return stop("refused", Stop("tjump_no_band", {"curve": fired.name, "m": x}))
                d_t, t_old = jmp["dT"], y[3]
                shift = tuple(jmp.get("shift", (2, 3)))    # (2, 3) adiabatic; (2,) a lid «:ad» crossing (step 1b)
                y = tuple(w + d_t if j in shift else w for j, w in enumerate(y))
                retired[fired.name] = (fired, y[1], b_, fired.coexist, 1.0 if g0_fired < 0.0 else -1.0)
                live = [ev for ev in live if ev.name != fired.name]
                landed.append((f"coexist-tjump:{fired.name}", x, y))
                segs.append({"kind": "tjump", "curve": fired.name, "m": x, "P": y[1], "T": t_old,
                             **{k: v for k, v in jmp.items() if k != "shift"}})
                k1 = f(x, y)
                if isinstance(k1, Stop):
                    return stop("refused", k1)
                path.append((x, y, k1))                # the jump's second node, same m (note 6 step 2)
            elif seg is None and fired.coexist is not None:
                side = getattr(fired.coexist, "enter_from", None)       # a melting segment: told the side it comes from
                got = fired.coexist.enter(x, y) if side is None else side(x, y, g0_fired)
                if isinstance(got, Stop):
                    return stop("refused", got)
                if isinstance(got, CoexistToken):
                    tok = got
                    tok["kind"] = "segment"
                    segs.append(tok)
                    exit_name = f"coexist-out:{fired.name}"
                    seg = (fired, tok, f, exit_name, g0_fired)
                    if hasattr(fired.coexist, "note_entry"):
                        fired.coexist.note_entry(tok, x, y, k1)     # the material's own k1 at the landed node
                    if hasattr(fired.coexist, "entry_state"):
                        y = fired.coexist.entry_state(tok, y)       # design note 7 item 3: the line's own T
                    f = fired.coexist.rhs(tok, f)
                    quiet = getattr(fired.coexist, "quiet", ())     # … and the solid boundary its forced phase lies past
                    live = [ev for ev in events if ev.name != fired.name and ev.name not in retired and ev.name not in quiet] + \
                        [Event(exit_name, fired.coexist.exit_g(tok), scale=fired.coexist.exit_scale(tok), terminal=False,
                               seam=True)] + list(fired.coexist.row_events(tok))
                    landed[-1] = (f"coexist-in:{fired.name}", x, y)
                    k1 = f(x, y)                       # 68 B4: the segment's own k1, not _new_side_k1's material read
                    if isinstance(k1, Stop):
                        return stop("refused", k1)
                    path.append((x, y, k1))            # the entry's second node, same m (68 n: material k1 kept first)
                elif isinstance(got, CoexistRecord):  # note 4: a sharp step, a non-swap cut's δs, a curve end
                    landed.append((f"coexist-{got.kind}:{fired.name}", x, y))     # 68 B2: a fixed name; values below
                    segs.append({"kind": got.kind, "curve": fired.name, "m": x, "P": y[1], "T": y[3], **got.values})
            g_prev = {ev.name: ev.g(x, y) for ev in live}
            h = direction * min(abs(h_restart if h_restart is not None else h), opt.h_max)    # A1 impl note 9
            h_restart = None
            continue
        in_row.clear()
        if h_restart is not None:                     # A1 impl note 9: a replacement accepted with nothing landed
            cnt.exact_no_landing += 1
        h_restart = None
        cnt.accepted += 1
        if chk is not None:
            got = chk.commit(x, y, x_new, y_new)
            if got is not None:
                grazes.append(got)
        x, y, k1 = x_new, y_new, k7
        path.append((x, y, k1))
        if on_accept is not None:
            on_accept(x, y)
        g_prev = g_new
        if retired:
            got = check_retired(x, y)
            if got is not None:
                return got
        if reenter is not None:                         # 68 B1: re-entry = the curve's g back on the old side at an
            rc, rx, rg0, r_m = reenter                       # accepted node before |x − x_exit| ≥ event_min_progress
            if abs(x - rx) >= opt.event_min_progress:
                reenter = None
            else:
                gr = g_new.get(rc.name)
                if gr is not None and gr * rg0 > 0.0:
                    return stop("refused", Stop("coexist_reentered", {"curve": rc.name, "m": m_of(x, y), "P": y[1], "T": y[3],
                                                                      "exit_m": r_m}))
        if seg is not None and direction * (x - x1) >= 0.0 and hasattr(seg[0].coexist, "layer_end"):
            y = seg[0].coexist.layer_end(seg[1], x, y)        # design note 6 item 5: a melting segment cut here answers
        elif seg is not None and direction * (x - x1) >= 0.0:   # 68 B3: the layer ends on the segment
            return stop("refused", Stop("coexist_unfinished", {"curve": seg[0].name, "m": m_of(x, y), "P": y[1],
                                                               "T": y[3], "reason": "layer end on the segment"}))
        if direction * (x - x1) >= 0.0:
            return Result(x, y, Stop("end"), h_last=h, path=tuple(path), events=tuple(landed), counters=cnt,
                          band_grazes=tuple(grazes), coexist=tuple(segs))
        h = direction * min(max(abs(next_h(h, en, True)), opt.h_min), opt.h_max)


def dense(path: Sequence[tuple], x: float) -> Vec:
    """Dense output: cubic Hermite through the bracketing accepted nodes (y and f at both ends; 3rd order, local
    error h⁴/384·|y⁗|). **No solver path reads it** (registration note 2): events, internal boundaries and the graze
    record use accepted or landed nodes only. It serves display and tests."""
    lo, hi = path[0][0], path[-1][0]
    if not (min(lo, hi) <= x <= max(lo, hi)):
        raise ValueError(f"dense({x}) outside the path [{lo}, {hi}]")
    for (xa, ya, fa), (xb, yb, fb) in zip(path, path[1:]):
        if min(xa, xb) <= x <= max(xa, xb):
            h = xb - xa
            if h == 0.0:
                return ya
            t = (x - xa) / h
            h00 = (1 + 2 * t) * (1 - t) ** 2
            h10 = t * (1 - t) ** 2
            h01 = t * t * (3 - 2 * t)
            h11 = t * t * (t - 1)
            return tuple(h00 * a + h10 * h * da + h01 * b + h11 * h * db
                         for a, b, da, db in zip(ya, yb, fa, fb))
    return path[-1][1]
