# 열진화를 층 목록으로 — 층(핵 · 기저층 · 맨틀 · 뚜껑 · 지각)을 자료로 받아 하나의 적분기로 민다 (T2 사전등록)
"""The thermal evolution over a list of layers (pre-registration `prereg-T2-layer-list.md`).

A `Stack` is a list of `Layer`s from the centre out. Each layer names its `kind` — `lumped` (one
temperature: the core), `convective` (one mean temperature with a thermal boundary layer at each side:
the mantle), `conductive` (a temperature grid: the basal layer, the lid) — its radii, its properties and
the rule at its lower boundary. The integrator reads the stack; it does not know which paper built it.

T2 is a reproduction plate: `samuel_stack(...)` builds the stacks of plates 2 and 4 (and 2P, 4P) and this
integrator must give `samuel_run`'s numbers **bit for bit** (T2 §7 R2 · R2P · R4 · R4P). So the arithmetic
here keeps `samuel_run`'s order, and `samuel_run` stays frozen beside it as the comparison.

⚠ **The mantle layer carries the meaning of `V` in eq. (10)/(18) as a field** (T2 §3):
`volume="silicate"` is plate 2's whole-silicate volume (lid and crust included — never registered,
C113, v2-31), `volume="convective"` is plate 4's `V_conv′` as the source prints it.

⚠ **The lid's heat in a layered run** is split as in the run without a layer (`samuel_run.run` calls
`heat_split` on the whole silicate for the lid grid even when a basal layer holds `Λ_d` of the heat). T2
reproduces that; it is reported, not changed here.

Inner core: the core layer has an `inner_core` slot (Nimmo+ 2004 latent and gravitational terms, T2 §6).
It is off in every reproduction stack and nothing here fills it yet — the slot being empty is B1′.
"""
from __future__ import annotations

import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cold_core                       # noqa: E402
import fold_track as ft                # noqa: E402
import melt_exact                      # noqa: E402
import samuel_layer as lay             # noqa: E402
import samuel_lid as sl                # noqa: E402
import samuel_model as sm              # noqa: E402

GYR_S = 3.15576e16
D_CR_0_M = 1.0                         # 2021 PDF p12: "small values for D_cr = 1 m and D_l = 10 m"
D_L_0_M = 10.0
BISECT_ITERS = 50                      # v2-17 supplement: bracket solves
INNER_SCAN = 48
OUTER_SCAN = 32
ROOT_JUMP_M = 5e3
ROOT_RESIDUAL_TOL = 1e-9               # Z defect §2.2: a δ_u root's own residual over the shell; max(1e-9, 100 × r_max), r_max ~1e-15
LID_SLOPE_STEP = 1e-3                  # board 2-101: the share of D_l by which the lid is thinned to measure its push-back
STEP_FRACTION = 0.05                   # O8 (owner 10-30): h/2 with the callers' cap 5 Myr meets the band, h/1 did not (idx-55 note 2); was 0.1, core_history's Brief 157


def _shell(r_out: float, r_in: float) -> float:
    return 4.0 / 3.0 * math.pi * (r_out ** 3 - r_in ** 3)


@dataclass
class Layer:
    """One layer. `r_bot`/`r_top` are fixed radii, or None where the state or a neighbour sets them."""
    role: str                          # core · basal · mantle · lid (the crust grows inside the lid)
    kind: str                          # lumped · convective · conductive
    r_bot: float | None
    r_top: float | None
    params: dict = field(default_factory=dict)


class Stack:
    """A list of layers plus the run's options and the state a run carries (root tracking, grids)."""

    def __init__(self, layers: list, *, profile, g: float, options: dict, body: dict):
        self.layers = layers
        self.profile, self.g = profile, g
        self.opt = options
        #: whole-body values (ⓐ2, prereg-a2-stack-params): surface temperature, age, start time, radiogenic
        #: concentrations, melting curves, melt-extraction depth, solidus depletion, crust reference fraction
        self.body = body
        self.core = self._one("core")
        self.mantle = self._one("mantle")
        self.lid = self._one("lid")
        self.basal = self._maybe("basal")
        self.r_p = self.lid.r_top
        self.r_c = self.core.r_top
        self.r_base = self.r_c if self.basal is None else self.basal.r_top
        m = self.mantle.params
        self.eta0, self.e_star, self.v_star = m["eta0"], m["e_star"], m["v_star"]
        self.lam = self.lid.params["crust_lambda"]
        #: board 2-74: True from the first `state_terms` call on (answered or refused); both engines' `run` refuse it
        self.used = False
        #: board 2-103: what the body declares, bears on heat and its reader does not read; `span_labels` puts it in every answer
        self.left_out: list = []
        # run state (as `samuel_run.Setup` carries it)
        self.eps_frozen = None
        self.guard_stage_hits: list = []
        self.guard_iter_hits: list = []
        self.fixed_point_limit_hits: list = []
        self.fixed_point_start: tuple | None = None
        #: C145 — the continuation state from the last accepted state (main "nearest" branch only)
        self.track: ft.Track | None = None
        self.fold_events: list = []
        self.fold_rejected: list = []            # c1 4b26cbcd (4): (t, equation, root, neighbour) of a refused fold
        self.carries: list = []                  # r2 5cee6df2 B1: every carried inner root (ft.carried_root's log)
        self.multi_root_evals = 0
        self.root_jumps: list = []
        self.root_notes: list = []
        self.last_root_count = None
        self.path_checks: list = []
        self.jump_brackets = 0                   # Z defect: the last scan's sign changes dropped as the Ra = Ra_c jump
        self.eval_count = 0
        self.layer_grid = None
        self.layer_q = None
        self.layer_t_i = None
        #: board 2-86 — the still layer above a core colder than the adiabat: its grid, the height where the stirred mantle
        #: begins (None: no layer, eq. 17 holds), the heat flow out of the core and the rate of the layer's own store, both
        #: W per m² of core, and the hand-overs between the two
        self.cold_layer: cold_core.CoreLayer | None = None
        self.cold_db: float | None = None
        self.cold_q, self.cold_rate = 0.0, 0.0
        self.cold_handovers: list = []
        self.lid_slope_missed = 0                # board 2-101: accepted states whose push-back could not be measured

    def _one(self, role: str) -> Layer:
        got = [x for x in self.layers if x.role == role]
        if len(got) != 1:
            raise ValueError(f"a stack needs exactly one «{role}» layer, got {len(got)}")
        return got[0]

    def _maybe(self, role: str):
        got = [x for x in self.layers if x.role == role]
        return got[0] if got else None

    def eta(self, t: float, p: float) -> float:
        o = self.opt
        return sm.viscosity(t, p, self.eta0, self.e_star, self.v_star, o["t_ref"], o["p_ref"], o["r_gas"])

    def pressure(self, r: float) -> float:
        return self.profile.pressure(r)

    def melt_p(self, r: float) -> float:
        if self.opt["melt_pressure"] == "hydrostatic":
            # the printed form's own ρ and g (2021 (13)(14): «3500 · 3.7»), not the engine's `self.g`
            return sm.hydrostatic_pressure(r, rho_m=self.opt["hydrostatic_rho"], g=self.opt["hydrostatic_g"],
                                           r_p=self.r_p)
        return self.profile.pressure(r)


def refuse_used(s: Stack, engine: str) -> None:
    """Board 2-74: a run starts from a stack nothing was evaluated on. The roots, the layer grid and the logs a stack
    carries are never reset, so a second run on it would start from the first one's and answer other numbers. A caller's
    mistake, not a state of the planet: `ValueError`, not `sm.Refused`."""
    if s.used:
        raise ValueError(f"{engine}.run: this stack was already used: its roots and layer grid belong to that use. "
                         "Build a new stack for each run.")


def refuse_molten_start(s: Stack, t_m: float, d_l: float) -> None:
    """Board 2-85: a start with rock above its liquidus is refused at step zero. The start's straight adiabat, from the
    lid's base to the base of the convecting mantle, is compared with the liquidus on the melt grid's equal shells; one
    shell above it is enough, since rock without solid does not creep and the flow law has no meaning there. Not seen:
    rock mostly molten but below the liquidus, the thin layer a hotter core heats from below, later states."""
    curves, n = sm.melt_curves(s.body["curves"]), s.opt["melt_shells"]
    r_top, r_bot = s.r_p - d_l, s.r_base
    t_b = sm.mantle_base_temperature(t_m, s.mantle.params["alpha"], s.g, s.mantle.params["cp"], r_top - r_bot)
    whole = hot = 0.0
    at = None
    for k in range(n):
        x = (k + 0.5) / n
        r = r_bot + x * (r_top - r_bot)
        p, t = s.melt_p(r) / 1e9, t_b + x * (t_m - t_b)
        whole += r * r
        if t > curves.liq(p):
            hot += r * r
            at = (p, t, curves.liq(p))                # the last one kept is the shallowest
    if at is not None:
        raise sm.Refused(f"molten start: at {at[0]:.2f} GPa the start's mantle is at {at[1]:.1f} K, above its liquidus of "
                         f"{at[2]:.1f} K, and {100.0 * hot / whole:.2f} % of the convecting mantle's volume is above it; "
                         "the flow law describes creeping rock, not a magma ocean")


def samuel_stack(**kw) -> "Stack":
    """The Samuel plates' stacks — built in `samuel_stack.py`, the one module that reads `samuel_thermal` (ⓐ2)."""
    import samuel_stack as ss
    return ss.samuel_stack(**kw)


def layer_contrast(s: Stack, t_m: float) -> float:
    """ΔT′_b = T_i − T′_b = 1.43 R T_m² / E* (2021 PDF p. 13, Deschamps & Sotin 2000) — the `jump` rule."""
    return 1.43 * s.opt["r_gas"] * t_m * t_m / s.e_star


def printed_t_b(s: Stack, t_m: float, d_l: float, d_u: float, d_b: float) -> float:
    """T′_b as printed — compared, never used (v2-22 ①)."""
    return t_m + s.mantle.params["alpha"] * s.g * t_m * (s.r_base - d_l - d_u - d_b) / s.mantle.params["cp"]


def _layers_fn(s: Stack, t_c: float, t_m: float, d_l: float, t_l: float):
    """`layers(δ_u, δ_b)` at one state — the closure the bracket solve and the continuation (C145) both use."""
    r_p, r_c, g = s.r_p, s.r_base, s.g
    r_l = r_p - d_l
    jump = s.mantle.params["bottom"] == "grid_flux+jump"
    cap_frac, p_m_mode = s.opt["delta_b_cap_fraction"], s.opt["p_m_mode"]

    def layers(du, db):
        d_r = sm.convecting_thickness(r_p, d_l, r_c, du, db)
        t_b_ = sm.mantle_base_temperature(t_m, s.mantle.params["alpha"], g, s.mantle.params["cp"], d_r)
        t_bot = t_c if not jump else t_b_ + layer_contrast(s, t_m)
        rt, rb = r_l - du, r_c + db
        p_m_ = {"mid": s.pressure(0.5 * (rt + rb)), "top": s.pressure(rt), "bottom": s.pressure(rb)}[p_m_mode]
        eta_m_ = s.eta(t_m, p_m_)
        # eq. 16's T_c − T_b is the drive of what rises off a hot core: none through a still layer (board 2-86)
        t_hot = t_bot if s.cold_db is None else t_b_
        up_ = sm.upper_layer(t_m, t_l, t_hot, t_b_, eta_m_, rho_m=s.mantle.params["rho"], alpha=s.mantle.params["alpha"],
                             g=g, k_m=s.mantle.params["k"], c_pm=s.mantle.params["cp"], r_p=r_p, d_l=d_l,
                             r_c=r_c, ra_c=s.opt["ra_critical"], beta_u=s.opt["beta_u"])
        eta_c_ = s.eta(0.5 * (t_b_ + t_bot), s.pressure(r_c))
        cap_ = cap_frac * (r_l - up_["delta_u"] - r_c)
        lo_ = sm.lower_layer(t_m, t_bot, t_b_, eta_m_, eta_c_, rho_m=s.mantle.params["rho"], alpha=s.mantle.params["alpha"],
                             g=g, k_m=s.mantle.params["k"], c_pm=s.mantle.params["cp"], r_p=r_p, r_c=r_c,
                             t_s=s.body["t_surface"], delta_b_cap=cap_,
                             ra_delta_b=s.opt["ra_delta_b"])
        if s.cold_db is not None:                    # board 2-86: the still layer's own height and heat flow in place of eq. 17's
            lo_.update(delta_b=s.cold_db, guarded=False, q_c=s.cold_q)
        return up_, lo_, t_b_, p_m_, eta_m_

    return layers


def _continued(s: Stack, layers, r_l: float, r_c: float, tr: ft.Track):
    """C145 §2.1: δ_u and δ_b by continuation from the last accepted state — the outer root in its local bracket,
    the inner one in its own at every trial δ_u. Raises `ft.Lost` (fold or left the bracket) — never rescans."""
    def hb(du):
        return lambda db: layers(du, db)[1]["delta_b"] - db

    def inner(du):                                   # c1 4b26cbcd (1): carried, not NaN once it leaves ±w_b
        return ft.carried_root(hb(du), tr.b, 0.0, max(r_l - du - r_c, 1.0), log=s.carries)

    def outer(du):
        db = inner(du)
        return math.nan if db is None else layers(du, db)[0]["delta_u"] - du

    d_u = ft.local_root(outer, tr.u, 0.0, r_l - r_c)
    if d_u is None:
        if inner(tr.u.x) is None:
            raise ft.lost(hb(tr.u.x), tr.b, "δ_b")
        raise ft.lost(outer, tr.u, "δ_u")
    d_b = inner(d_u)
    if d_b is None:
        raise ft.lost(hb(d_u), tr.b, "δ_b")
    return d_u, d_b


def _continued_cold(s: Stack, layers, r_l: float, r_c: float, tr: ft.Track):
    """`_continued` while the still layer holds (board 2-86): δ_b is given, so δ_u alone is carried."""
    outer = lambda du: layers(du, s.cold_db)[0]["delta_u"] - du  # noqa: E731
    d_u = ft.local_root(outer, tr.u, 0.0, r_l - r_c)
    if d_u is None:
        raise ft.lost(outer, tr.u, "δ_u")
    return d_u, s.cold_db


def track_at(s: Stack, t_c: float, t_m: float, d_l: float, t_l: float, prev: ft.Track | None,
             d_u: float, d_b: float) -> ft.Track:
    """C145: the track at an accepted state — both roots with their neighbours carried from `prev` (None: a cold
    start or an event, searched afresh) and the hump signs toward the neighbours ahead."""
    layers = _layers_fn(s, t_c, t_m, d_l, t_l)
    r_l, r_c = s.r_p - d_l, s.r_base
    if s.cold_db is not None:                        # board 2-86: a given δ_b has no neighbours to look for
        u = ft.accept(lambda du: layers(du, s.cold_db)[0]["delta_u"] - du, None if prev is None else prev.u, d_u, 0.0, r_l - r_c,
                      reach=ft.OUTER_NEIGHBOUR_CELLS)
        return ft.Track(u, ft.Root(d_b))
    hb = lambda db: layers(d_u, db)[1]["delta_b"] - db  # noqa: E731
    b = ft.accept(hb, None if prev is None else prev.b, d_b, 0.0, max(r_l - d_u - r_c, 1.0))

    def outer(du):
        db = ft.carried_root(lambda x: layers(du, x)[1]["delta_b"] - x, b, 0.0, max(r_l - du - r_c, 1.0),
                             log=s.carries)
        return math.nan if db is None else layers(du, db)[0]["delta_u"] - du
    u = ft.accept(outer, None if prev is None else prev.u, d_u, 0.0, r_l - r_c, reach=ft.OUTER_NEIGHBOUR_CELLS)
    return ft.Track(u, b)


def solve_boundary_layers(s: Stack, t_c: float, t_m: float, d_l: float, t_l: float, prev, branch: str,
                          scan: int = INNER_SCAN, dead: tuple | None = None, dead_u: tuple | None = None):
    """The convective layer's two TBLs and base temperature (2021 (14)–(17)), by brackets (v2-17).
    With a basal layer below, its bottom rule is `grid_flux+jump`: T_i = T′_b + ΔT′_b stands for T_c and
    R_c + D_d for R_c (v2-24 ②).

    C145: on the main branch with a track (`prev` a `ft.Track`), δ_u and δ_b come by continuation and may raise
    `ft.Lost`. Otherwise the bracket scan below: a cold start (`prev` None), or an event's full scan (`prev` the
    (δ_u, δ*) pair, `scan` ≥ `ft.FULL_SCAN`, `dead` the vanished pair's interval) — nearest δ*, larger on a tie."""
    r_p, r_c = s.r_p, s.r_base
    r_l = r_p - d_l
    layers = _layers_fn(s, t_c, t_m, d_l, t_l)
    if isinstance(prev, ft.Track) and branch == "nearest":
        try:
            d_u, d_b = (_continued if s.cold_db is None else _continued_cold)(s, layers, r_l, r_c, prev)
            up, lo, t_b, p_m, eta_m = layers(d_u, d_b)
        except sm.CapZero:                           # Ra at Ra_c on a tracked trial: the root is lost, the step is halved (55 B2)
            raise ft.Lost("δ_u", False) from None
        if not abs(up["delta_u"] - d_u) <= ROOT_RESIDUAL_TOL * (r_l - r_c):
            raise ft.Lost("δ_u", False)
        rts = [x for x in (prev.b.lo, d_b, prev.b.hi) if x is not None]
        return d_u, d_b, rts, up, lo, t_b, p_m, eta_m, ""

    def bisect(f, a, b, fa):
        # None on a NaN probe (directing / c8 7335778d: NaN > 0 is False, so this loop moved b onto every NaN midpoint
        # and converged onto the finite↔NaN edge — outer() is NaN where no inner root exists); fixed in place (68 c3)
        fa0, fb_ = fa, None
        for _ in range(BISECT_ITERS):
            m = 0.5 * (a + b)
            fm = f(m)
            if fm != fm:
                ft.rf.nan_seen("thermal_stack.bisect")
                return None
            if (fm > 0) == (fa > 0):
                a, fa = m, fm
            else:
                b, fb_ = m, fm
        ft.rf.residual("thermal_stack.bisect", max(abs(fa), abs(fb_)) if fb_ is not None else abs(fa), fa0)
        return 0.5 * (a + b)

    def inner_roots(du):
        if s.cold_db is not None:                    # board 2-86: δ_b is the still layer's
            return [s.cold_db]
        top = max(r_l - du - r_c, 1.0)
        h = lambda db: layers(du, db)[1]["delta_b"] - db
        roots, a, fa = [], 0.0, h(0.0)
        for k in range(1, scan + 1):
            b = top * k / scan
            fb = h(b)
            if ft.changes_sign(fa, fb) and (x := bisect(h, a, b, fa)) is not None:
                roots.append(x)
            a, fa = b, fb
        return roots

    ref_b = prev[1] if prev is not None else None
    note = []

    def choose(du, rts, record=False):
        if not rts:
            return None
        if branch == "smallest":
            return min(rts)
        if branch == "largest":
            return max(rts)
        if branch == "middle" and len(rts) == 3:
            return sorted(rts)[1]
        if ref_b is not None:
            return ft.pick_after(rts, ref_b, dead)
        stable = []
        for x in rts:
            e = max(1.0, 1e-6 * x)
            slope = (layers(du, x + e)[1]["delta_b"] - layers(du, x - e)[1]["delta_b"]) / (2 * e)
            if abs(slope) < 1.0:
                stable.append(x)
        pick = min(stable) if stable else min(rts)
        if record:
            note.append(f"첫 평가 근 {len(rts)} · 안정한 근 {len(stable)}"
                        + (" — 임의 선택(작은 쪽)" if len(stable) > 1 else "")
                        + ("" if stable else " — 안정한 근 없음, 가장 작은 근"))
        return pick

    def outer(du):
        try:
            db = choose(du, inner_roots(du))
            if db is None:
                return math.nan
            up_ = layers(du, db)[0]
        except sm.CapZero:                           # Ra at Ra_c on this trial: no value here, not the whole solve's end
            return math.nan
        side[0] = up_["subcritical"]
        return up_["delta_u"] - du

    side = [None]
    top_u = r_l - r_c
    grid = [top_u * k / OUTER_SCAN for k in range(OUTER_SCAN + 1)]
    vals, sides = [], []
    for x in grid:
        side[0] = None
        vals.append(outer(x))
        sides.append(side[0])
    brackets = [(grid[k], grid[k + 1], vals[k]) for k in range(OUTER_SCAN)
                if not (math.isnan(vals[k]) or math.isnan(vals[k + 1])) and (vals[k] > 0) != (vals[k + 1] > 0)
                and not (dead_u is not None and grid[k + 1] >= dead_u[0] and grid[k] <= dead_u[1])]
    # Z defect: across Ra = Ra_c the layer jumps (δ_u = 0 ↔ the whole shell), so a sign change there is no root
    n_all = len(brackets)
    flat = {grid[k] for k in range(OUTER_SCAN) if sides[k] == sides[k + 1]}
    brackets = [b for b in brackets if b[0] in flat]
    s.jump_brackets = n_all - len(brackets)
    if not brackets:
        return None
    ref_u = prev[0] if prev is not None else None
    if ref_u is not None:
        brackets.sort(key=lambda br: abs(0.5 * (br[0] + br[1]) - ref_u))
    failed = []                                      # residuals of the brackets that held a jump, not a root
    for a, b, fa in brackets:
        note.clear()
        d_u = bisect(outer, a, b, fa)
        if d_u is None:                              # a NaN probe: no root in this bracket; the next one is tried (55 B1)
            continue
        try:
            rts = inner_roots(d_u)
            d_b = choose(d_u, rts, record=prev is None)
            if d_b is None:
                continue
            up, lo, t_b, p_m, eta_m = layers(d_u, d_b)
        except sm.CapZero:                           # the bisection ended on a cap of 0: a failed bracket (55 B1)
            continue
        if abs(up["delta_u"] - d_u) <= ROOT_RESIDUAL_TOL * (r_l - r_c):
            return d_u, d_b, rts, up, lo, t_b, p_m, eta_m, "; ".join(note)
        failed.append(abs(up["delta_u"] - d_u))
    if not failed:
        return None
    raise sm.Refused(f"no δ_u root: {len(failed)} brackets held jumps, not roots (largest residual {max(failed):.3g} m)")


def _heat(s: Stack, h_pm: float, v_sil: float, v_cr: float):
    """(H_m, H_cr, layer terms). No basal layer: the crust share from the whole silicate (2019 SI (22)).
    With one: eq. (1) first on the whole silicate, then the crust share from V_sil′ (v2-22 ② · our reading)."""
    if s.basal is None:
        h_m, h_cr = sm.heat_split(h_pm, v_cr, v_sil - v_cr, s.lam)
        return h_m, h_cr, None
    lam_d = s.basal.params["lambda_d"]
    v_d = _shell(s.r_base, s.r_c)
    v_sil_p = v_sil - v_d
    h_mp = h_pm * (1.0 - v_d / v_sil_p * (lam_d - 1.0))
    h_m, h_cr = sm.heat_split(h_mp, v_cr, v_sil_p - v_cr, s.lam)
    return h_m, h_cr, {"h_d": lam_d * h_pm, "h_m_prime": h_mp, "h_m": h_m, "h_cr": h_cr, "v_d": v_d,
                       "v_sil_p": v_sil_p}


def lid_heat(s: Stack, h_pm: float, v_sil: float, v_cr: float) -> tuple:
    """(H_m, H_cr) the lid grid receives each step — the one place `run` takes them from."""
    if s.basal is not None and s.lid.params["source_heat"]:
        h_m, h_cr, _ = _heat(s, h_pm, v_sil, v_cr)     # C114 source form: the mantle's split
        return h_m, h_cr
    # ⚠ the lid grid's heat is split without the basal layer even when there is one (module note, C114)
    return sm.heat_split(h_pm, v_cr, v_sil - v_cr, s.lam)


def _start_basal(s: Stack, t_c: float, t_i: float) -> None:
    L = s.basal.params
    melting = L["melting"]
    s.layer_grid = lay.LayerGrid(L["nodes"], r_c=s.r_c, d_d=L["d_d"], c_p=s.mantle.params["cp"], k_d=L["k_d"],
                                 fe_mean=L["fe_mean"], fe_top=L["fe_top"],
                                 latent=s.mantle.params["latent"] if melting else None,
                                 pressure_gpa=(lambda r: s.pressure(r) / 1e9) if melting else None,
                                 iron_shift=L.get("iron_shift", True), record=L.get("record", False),
                                 rho_d=L["rho_d"], fe_m=L["fe_m"], shift_k=L["shift_k"], curves=s.body["curves"])
    s.layer_grid.start(t_c, t_i)
    s.layer_q = s.layer_grid.fluxes()


def state_terms(s: Stack, t_c: float, t_m: float, d_l: float, d_cr: float, t_gyr: float,
                lid_gradient: float, mode: str = "stage") -> dict:
    """Every layer's rate at one state. Raises `sm.Refused` above the Λ ceiling or without a bracket.

    C145: on the main branch ("nearest") once a track exists, δ_u and δ_b come by continuation from the last
    accepted state (`s.track`) and a lost root raises `ft.Lost`. `mode="accept"` marks an accepted state: the
    track moves here. Stages leave it alone, so one branch holds for the whole RK4 step."""
    s.used = True                                # board 2-74: first, so a refused evaluation marks the stack too
    r_p, r_c, g = s.r_p, s.r_c, s.g
    r_l = r_p - d_l
    t_l = sm.lid_base_temperature(t_m, s.e_star, s.opt["a_rh"], s.opt["r_gas"])
    guard_gap = None
    tracked = s.opt["root_branch"] == "nearest" and s.track is not None
    prev = s.track if tracked else s.fixed_point_start
    sol = solve_boundary_layers(s, t_c, t_m, d_l, t_l, prev, s.opt["root_branch"])
    if sol is None:
        s.fixed_point_limit_hits.append((t_gyr, math.nan, math.nan))
        raise sm.Refused(f"no bracket for δ_u at t = {t_gyr:.4f} Gyr (v2-17 supplement)"
                         + (f" ({s.jump_brackets} jump brackets dropped)" if s.jump_brackets else ""))
    d_u, d_b, rts, up, lo, t_b, p_m, eta_m, note = sol
    if note:
        s.root_notes.append(f"{t_gyr:.4f} Gyr: {note}")
    if len(rts) > 1:
        s.multi_root_evals += 1
    if not tracked and prev is not None and s.last_root_count is not None and len(rts) < s.last_root_count \
            and abs(d_b - prev[1]) > ROOT_JUMP_M:
        s.root_jumps.append((t_gyr, prev[1], d_b, t_c - t_b))
    if mode == "accept" and s.opt["root_branch"] == "nearest":
        s.track = track_at(s, t_c, t_m, d_l, t_l, s.track, d_u, d_b)
    s.last_root_count = len(rts)
    pce = s.opt["path_check_every"]
    if pce and s.eval_count % pce == 0 and len(s.path_checks) < 20:
        try:
            cold = solve_boundary_layers(s, t_c, t_m, d_l, t_l, None, s.opt["root_branch"])
        except sm.Refused:                           # a record only: its refusal is no reason to end the run (55 H1)
            cold = None
        s.path_checks.append((t_gyr, len(rts), d_u, d_b, cold[0] if cold else math.nan,
                              cold[1] if cold else math.nan, [x for x in rts], t_c - t_b))
    s.eval_count += 1
    if lo["guarded"]:
        guard_gap = abs(t_c - t_b)
        s.guard_iter_hits.append((t_gyr, guard_gap))
    s.fixed_point_start = (d_u, d_b)
    r_top, r_bot = r_l - d_u, s.r_base + d_b
    if guard_gap is not None:
        s.guard_stage_hits.append((t_gyr, guard_gap))
    eps = sm.mantle_mean_ratio(t_m, t_b, r_top, r_bot)
    if s.opt["eps_mode"] == "one":
        eps = 1.0
    elif s.opt["eps_mode"] == "frozen":
        if s.eps_frozen is None:
            s.eps_frozen = eps
        eps = s.eps_frozen
    v_sil = _shell(r_p, r_c)
    v_cr = _shell(r_p, r_p - d_cr)
    h_pm = sm.primitive_heat((s.body["age_gyr"] - t_gyr) * 1000.0, s.mantle.params["rho"], s.body["concentration"])
    h_m, h_cr, lay_terms = _heat(s, h_pm, v_sil, v_cr)
    d_ref = sm.crust_reference_thickness(r_p, r_c, s.body["crust_reference_fraction"])
    mkw = dict(d_cr=d_cr, d_ref=d_ref, delta_t_sol=s.body["delta_t_sol"],
               extraction_below_pa=s.body["melt_extraction_below_pa"], shells=s.opt["melt_shells"],
               curves=s.body["curves"])
    rule = s.opt.get("melt_rule", "midpoint")      # D2 §7.5: the ALE mode sets "exact"; T2's default path is unchanged
    if rule == "midpoint":
        mi = sm.melt_integrals(t_m, t_b, r_top, r_bot, s.melt_p, **mkw)
    elif rule == "exact":
        mi = melt_exact.melt_integrals(t_m, t_b, r_top, r_bot, s.melt_p, **mkw)
        mkw["melt_fn"] = melt_exact.melt_integrals
    else:
        raise ValueError(f"unknown melt_rule {rule!r}")
    v_conv = _shell(r_top, r_bot)
    sfn = sm.stefan_number if s.opt["stefan_mode"] == "printed" else sm.stefan_number_total
    stefan = sfn(t_m, t_b, r_top, r_bot, s.melt_p, v_m=v_conv, l_m=s.mantle.params["latent"],
                 c_m=s.mantle.params["cp"], dt_k=1.0, **mkw)
    if up["subcritical"] or mi["shallow_v"] == 0.0:
        d_cr_rate = 0.0
    else:
        u = sm.convective_velocity(up["ra"], s.opt["ra_critical"], s.opt["u0"])
        d_cr_rate = sm.crust_growth_rate(u, mi["shallow_phi_v"] / mi["shallow_v"], mi["shallow_v"], r_p)
    a_m, a_c = 4 * math.pi * r_l ** 2, 4 * math.pi * r_c ** 2
    # the mantle's lower boundary: `tbl` takes the core's q_c; `grid_flux+jump` the basal grid's q_d
    q_c_core, q_base, a_base = lo["q_c"], lo["q_c"], a_c
    if s.mantle.params["bottom"] == "grid_flux+jump":
        t_i = t_b + layer_contrast(s, t_m)
        s.layer_t_i = t_i
        if s.layer_grid is None:
            _start_basal(s, t_c, t_i)
        q_c_core, q_base = s.layer_q
        a_base = 4 * math.pi * s.r_base ** 2
    if s.cold_db is not None:                        # board 2-86: what the still layer itself takes up is not the stirred mantle's
        q_base = q_base - s.cold_rate
    # the mantle's volume — the layer names its meaning (T2 §3; C113)
    v_bal = v_sil if s.mantle.params["volume"] == "silicate" else _shell(r_l, s.r_base)
    if lay_terms is not None:
        lay_terms["v_conv_p"] = v_bal
        lay_terms.update(t_i=s.layer_t_i, q_d=q_base, q_c_layer=q_c_core,
                         t_b_printed=printed_t_b(s, t_m, d_l, d_u, d_b))
    dtm = sm.mantle_rate(q_m=up["q_m"], q_c=q_base, h_m=h_m, d_cr_rate=d_cr_rate, t_m=t_m, t_l=t_l,
                         stefan=stefan, eps_m=eps, rho_m=s.mantle.params["rho"], c_pm=s.mantle.params["cp"],
                         v_m=v_bal, a_m=a_m, a_c=a_base, rho_cr=s.lid.params["rho_crust"], l_m=s.mantle.params["latent"],
                         c_pcr=s.lid.params["cp_crust"])
    dtc = sm.core_rate(q_c=q_c_core, rho_c=s.core.params["rho"], c_pc=s.core.params["cp"],
                       v_c=4 / 3 * math.pi * r_c ** 3, eps_c=s.core.params["epsilon"], a_c=a_c)
    if s.core.params["inner_core"] is not None:
        raise NotImplementedError("the inner-core term is a slot in T2 (§6) — off in every reproduction stack")
    if s.opt["lid_mode"] == "quasi_steady":
        lid_gradient = sl.quasi_steady_gradient(r_p=r_p, d_l=d_l, d_cr=d_cr, t_l=t_l, t_s=s.body["t_surface"],
                                                k_m=s.mantle.params["k"], k_cr=s.lid.params["k_crust"],
                                                h_m=h_m, h_cr=h_cr)
        if d_cr >= d_l and lid_base_cells(s):                 # the exact gradient is then one in crust
            lid_gradient *= s.lid.params["k_crust"] / s.mantle.params["k"]
    ddl = sm.lid_rate(q_m=up["q_m"], d_cr_rate=d_cr_rate, lid_base_gradient=lid_gradient, t_m=t_m, t_l=t_l,
                      t_s=s.body["t_surface"], rho_m=s.mantle.params["rho"], c_m=s.mantle.params["cp"],
                      rho_cr=s.lid.params["rho_crust"], l_m=s.mantle.params["latent"], k_m=s.mantle.params["k"])
    if s.lid.params["fixed_m"] is not None:
        ddl = 0.0
    return {"dtc": dtc, "dtm": dtm, "ddl": ddl, "ddcr": d_cr_rate, "t_l": t_l, "t_b": t_b, "delta_u": d_u,
            "delta_b": d_b, "q_m": up["q_m"], "q_c": lo["q_c"], "ra": up["ra"], "subcritical": up["subcritical"],
            "guarded": guard_gap is not None, "guard_gap": guard_gap, "delta_b_raw_over_shell": lo["delta_b_raw"] / (r_l - d_u - r_c),
            "tc_tb_gap": abs(t_c - t_b),
            "eps_m": eps, "stefan": stefan, "h_m": h_m, "h_cr": h_cr, "p_m": p_m,
            "ceiling": sm.crust_enrichment_ceiling(v_cr, v_sil - v_cr), "lid_gradient": lid_gradient,
            "layer": lay_terms}


def switch_branch(s: Stack, y: list, t_gyr: float, ev: ft.Lost) -> None:
    """C145 §2.4: at a located fold, the new branch is the root nearest δ* (the adopted root here, at the end of
    the located step) by a full scan of `ft.FULL_SCAN` cells, the larger on a tie. The vanished pair's interval
    (widened by one cell) is excluded — at t* the pair is closer than the tolerance, and a sign change the scan
    still sees there is the dying pair, not a branch. The event is recorded and the track restarts from it."""
    t_c, t_m, d_l = y[0], y[1], y[2]
    t_l = sm.lid_base_temperature(t_m, s.e_star, s.opt["a_rh"], s.opt["r_gas"])
    r_l, r_c = s.r_p - d_l, s.r_base
    layers = _layers_fn(s, t_c, t_m, d_l, t_l)
    tr = s.track
    d_u0, d_b0 = (_continued if s.cold_db is None else _continued_cold)(s, layers, r_l, r_c, tr)
    dead = dead_u = None
    root = tr.b if ev.equation == "δ_b" else tr.u
    if not ft.pair_closing(root):
        # c1 4b26cbcd (4): the neighbour ahead is not a closing partner, so the continuation still holds the root:
        # no interval is excluded (the scan keeps the branch) and the rejected fold is recorded, not as a fold
        s.fold_rejected.append((t_gyr, ev.equation, root.x, root.ahead()))
    elif ev.equation == "δ_b":
        nb, cell = tr.b.ahead(), max(r_l - d_u0 - r_c, 1.0) / ft.FULL_SCAN
        dead = (min(d_b0, nb) - cell, max(d_b0, nb) + cell)
    else:
        nb, cell = tr.u.ahead(), (r_l - r_c) / ft.FULL_SCAN
        dead_u = (min(d_u0, nb) - cell, max(d_u0, nb) + cell)
    sol = solve_boundary_layers(s, t_c, t_m, d_l, t_l, (d_u0, d_b0), "nearest", scan=ft.FULL_SCAN,
                                dead=dead, dead_u=dead_u)
    if sol is None or sol[1] is None:
        raise sm.Refused(f"no branch after the fold of {ev.equation} at t = {t_gyr:.6f} Gyr (C145 §2.4)")
    d_u1, d_b1, t_b1 = sol[0], sol[1], sol[5]
    if dead is None and dead_u is None:
        # r2 5cee6df2 B2: a rejected fold keeps the branch only if the scan's root is the continued one, within each
        # root's own bracket scale; else the fold was real (its partner located coarsely) and the scan found another
        # branch, which is never taken silently
        if (abs(d_u1 - d_u0) > max(ft.K_BRACKET * abs(tr.u.dx), ft.FLOOR_M)
                or abs(d_b1 - d_b0) > max(ft.K_BRACKET * abs(tr.b.dx), ft.FLOOR_M)):
            raise sm.Refused(f"fold rejected, but the continued root is gone at t = {t_gyr:.6f} Gyr (C145 §2.4, "
                             f"r2 5cee6df2 B2): continued ({d_u0:.1f}, {d_b0:.1f}) m, scan ({d_u1:.1f}, {d_b1:.1f}) m")
    before, after = (d_b0, d_b1) if ev.equation == "δ_b" else (d_u0, d_u1)
    if dead is not None or dead_u is not None:
        s.fold_events.append((t_gyr, ev.equation, before, after, ev.tol_s / GYR_S, t_c - t_b1))
    s.track = track_at(s, t_c, t_m, d_l, t_l, None, d_u1, d_b1)


def tc_tb_sign(rows: list) -> dict:
    """The sign of T_c − T_b over the accepted rows (directing 10-19, the gain-cap decision: a cap is needed only if
    it changes): the count of sign changes between consecutive rows, the least |T_c − T_b| and its time, the rows."""
    gaps = [(r["t"], r["t_c"] - r["t_b"]) for r in rows if r.get("t_b") is not None]
    changes = sum(1 for (_, a), (_, b) in zip(gaps, gaps[1:]) if ft.changes_sign(a, b))   # a NaN is no sign
    t_min, g_min = min(gaps, key=lambda z: abs(z[1])) if gaps else (None, None)
    return {"rows": len(gaps), "sign_changes": changes, "min_abs_k": None if g_min is None else abs(g_min),
            "min_at_gyr": t_min}


def pole_check(rows: list) -> None:
    """Refuses by name when T_c − T_b changes sign between the last two accepted rows (directing 10-20): the printed
    closure's pole (r2 5c663b57 §4), across which the inner δ_b branch changes side silently. Called on the printed
    bottom only (r2 2dc5bff3 P1): with a basal layer the lower boundary is T_i − T′_b = 1.43·R·T_m²/E*, which does not
    move with δ_b, so a sign change of T_c − T_b there is no pole. The gain cap that was
    to handle it is not landed (dropped on R2's 0 sign changes over 556 rows), so a body that reaches the pole fails
    loudly here instead of returning a result."""
    gaps = [(r["t"], r["t_c"] - r["t_b"]) for r in rows[-2:] if r.get("t_b") is not None]
    if gaps and math.isnan(gaps[-1][1]):                         # board 2-63: a NaN is no sign, so it has its own name
        raise sm.Refused(f"T_c − T_b is not a number at t = {gaps[-1][0]:.6f} Gyr")
    if len(gaps) == 2 and (gaps[0][1] > 0) != (gaps[1][1] > 0):
        (t0, g0), (t1, g1) = gaps
        raise sm.Refused(f"T_c − T_b changed sign between t = {t0:.6f} and {t1:.6f} Gyr ({g0:+.3f} → {g1:+.3f} K): "
                         f"the printed closure's pole, which no landed rule handles (r2 5c663b57 §4)")


#: the label a run on the printed bottom alone with T_c < T_b carries (board 2-63): the printed δ_b does not describe that
#: layer, and this is the error size its source gives against 2-D runs
CORE_COLDER_SOURCE = ("T_c < T_b: the printed bottom layer (Samuel+ 2021 eq. 17) does not describe a core heated by the "
                      "mantle; average errors ~40 K in CMB temperature and ~6 mW/m² in heat flux "
                      "(Thiriet 2018, thesis, PDF pp. 106–107)")


def cold_core_source(s) -> str:
    """The label of a span in which the still layer held (board 2-86): what the rule was compared with, beside this body's
    size. Every such answer carries it; no size is singled out by a chosen number."""
    return (f"the core was colder than the mantle's adiabat, and the still rock above it was solved on its own grid (board 2-86). "
            f"Compared with one 2-D run of such a core, planet and core radius 3400 and 1700 km (Thiriet 2018, thesis, Adiab): "
            f"the core's temperature within 8 K at the best reading of its figure and 15 K at the hot end of that reading, with the mantle's history given. This body: {s.r_p / 1e3:.0f} and {s.r_c / 1e3:.0f} km. No 2-D "
            f"run of such a core at another size is known: those at 1, 5 and 10 Earth masses (Stamenković+ 2012, Table 5) start "
            f"with a core hotter than the mantle and have no adiabatic gradient, so they do not test when the layer begins")


def engine_rules(s) -> bool:
    """`rules`: "engine" is the engine's own — the still layer above a core colder than the adiabat (board 2-86) and the lid's
    push-back taken exactly in the step (board 2-101). "printed" is `samuel_run`'s: eq. 17 there too, whose sign change
    `pole_check` refuses, and RK4 on every variable; for comparison with it only, no body file reaches it."""
    how = s.opt.get("rules", "engine")
    if how not in ("engine", "printed"):
        raise ValueError(f"rules is «engine» or «printed», not {how!r}")
    return how == "engine"


def cold_core_grid(s) -> bool:
    """Whether the still layer can form: with a basal layer the mantle's base is not the core's, and there is no such state."""
    return engine_rules(s) and s.mantle.params["bottom"] == "tbl"


def lid_base_cells(s) -> bool:
    """`lid_base_flux`: "cells" reads the heat flow at the lid base through the lid's first two grid cells (board 2-79);
    "gradient" (a stack without the option) is the printed k_m ∂T/∂r, which is wrong once crust reaches the base."""
    how = s.opt.get("lid_base_flux", "gradient")
    if how not in ("cells", "gradient"):
        raise ValueError(f"lid_base_flux is «cells» or «gradient», not {how!r}")
    return how == "cells"


def lid_base_weights(s, d_l: float, d_cr: float, dr: float) -> tuple:
    """(w0, w1, w2) with Σ w_i T_i = q/k_m on the lid's three lowest nodes: q = 1.5 q_1 − 0.5 q_2, the conductive flows
    k ∂T/∂r of the two lowest cells, each with the series conductivity of the rock lying in it (LidGrid.step's own rule).
    Heat flow is continuous where the rock changes and the gradient is not. Divided by k_m, it takes the place of
    `lid_gradient`, so that field times k_m is the heat flow in both readings. A NaN D_cr stays NaN (max's order)."""
    k_m, k_cr = s.mantle.params["k"], s.lid.params["k_crust"]
    r0, r_crust = s.r_p - d_l, s.r_p - d_cr

    def over_km(lo: float, hi: float) -> float:
        crust = max(hi - max(r_crust, lo), 0.0)
        return dr / (crust / k_cr + (dr - crust) / k_m) / k_m
    a, b = 1.5 * over_km(r0, r0 + dr) / dr, 0.5 * over_km(r0 + dr, r0 + 2 * dr) / dr
    return -a, a + b, -b


def lid_base_reading(s, t: list, d_l: float, d_cr: float) -> float:
    """q/k_m at the lid base from the lid's node temperatures `t` («cells» only)."""
    w = lid_base_weights(s, d_l, d_cr, d_l / (len(t) - 1))
    return w[0] * t[0] + w[1] * t[1] + w[2] * t[2]


def crust_cap(s, y: list) -> list:
    """A state with the crust below the lid returned to the mantle: D_cr = min(D_cr, D_l), Morschhauser+ 2011 eq. (23)
    without its numerical 100 m offset (board 2-62). Both engines' `step` applies it to every state it evaluates and to
    the one it returns: the Λ ceiling is judged on each of them, and an uncapped one refused a run that should go on
    (board 2-82). A stack without `crust_recycling` keeps its state."""
    return [*y[:3], min(y[3], y[2])] if s.opt.get("crust_recycling", False) else y


def _cold_span(s, rows: list) -> dict | None:
    if cold_core_grid(s):
        if not s.cold_handovers:
            return None
        ho = [dict(h) for h in s.cold_handovers]
        return {"from_gyr": ho[0]["t_gyr"], "to_gyr": ho[-1]["t_gyr"] if ho[-1]["to"] == "eq. 17" else rows[-1]["t"],
                "handovers": ho, "source": cold_core_source(s)}
    cold = [r["t"] for r in rows if r["t_c"] < r["t_b"]] if s.mantle.params["bottom"] == "tbl" else []
    return {"from_gyr": cold[0], "to_gyr": cold[-1], "source": CORE_COLDER_SOURCE} if cold else None


#: board 2-103: said by every history whose core has no inner core
NO_INNER_CORE = {"what": "inner core", "declared": [],
                 "why": "this history has no inner core: once the core would freeze, the heat of freezing is missing and the core cools "
                        "too fast. Its core temperature is carried only: it is compared with nothing and nothing may be fitted to it"}


def span_labels(s, rows: list) -> dict:
    """The two spans a result names, read from the accepted rows only (a trial `step` threw away leaves no mark).
    `core_colder_span`: where the still layer held, with its hand-overs; on the printed bottom alone, where T_c < T_b.
    Each with its source. `crust_capped_span`: D_cr held at D_l. `left_out`: what the history does not have, in words."""
    held = [r["t"] for r in rows if r["d_cr"] == r["d_l"]] if s.opt.get("crust_recycling", False) else []
    note = s.body.get("core_start_note")                 # of the start the reader derived; a start written over it has none
    return {"left_out": [*([NO_INNER_CORE] if s.core.params["inner_core"] is None else []), *s.left_out],
            "core_colder_span": _cold_span(s, rows),
            "crust_capped_span": {"from_gyr": held[0], "to_gyr": held[-1]} if held else None,
            "melting_curves_note": melting_curves_note(s),
            "core_start_note": note if note and note["value"] == s.core.params["t0"] else None}


def melting_curves_note(s) -> dict | None:
    """Board 2-81: when the silicate reaches past the pressure where its melting curves are handed over to the engine's,
    the result says where, onto which curves and with what shift. None while the body's own curves cover it all."""
    r = s.r_c if s.basal is not None and s.basal.params.get("melting") else s.r_base
    return sm.melt_curves(s.body["curves"]).note(s.melt_p(r) / 1e9)


def _refused_fields(s) -> dict:
    """A refused run's events, read from the stack as a finished run reports them (r2 on the gain-cap PC run: a
    refused result carried none). cap_events / cap_straddles where the stack keeps them."""
    out = {"fold_events": list(s.fold_events), "fold_rejected": list(s.fold_rejected),
           "carries": ft.carry_summary(s.carries)}
    rows = getattr(s, "_rows", None)
    if rows is not None:
        out["tc_tb_sign"] = tc_tb_sign(rows)
        out.update(span_labels(s, rows))
    for k in ("cap_events", "cap_straddles"):
        if hasattr(s, k):
            out[k] = list(getattr(s, k))
    return out


def _tau_s(y: list, f: dict) -> float:
    taus = []
    for val, rate in ((y[0], f["dtc"]), (y[1], f["dtm"]), (y[2], f["ddl"])):
        if rate:
            taus.append(abs(val / rate))
    if y[3] > 1e3 and f["ddcr"]:
        taus.append(abs(y[3] / f["ddcr"]))
    return min(taus) if taus else float("inf")


def _rates(f: dict) -> list:
    return [f["dtc"], f["dtm"], f["ddl"], f["ddcr"]]


def lid_push_back(s: Stack, y: list, t: float, grad: float, f1: dict) -> float:
    """∂(dD_l/dt)/∂D_l at the accepted state `y` with its terms `f1`, 1/s, where it is negative; else 0 (board 2-101). A thinner
    lid melts more, and the new crust thickens it again: 280 to 380 per Gyr on the made-up Earth, for which RK4 is stable up
    to 7 to 10 Myr. From one evaluation with the lid LID_SLOPE_STEP thinner; where that state is refused, 0, and counted."""
    if s.lid.params["fixed_m"] is not None:
        return 0.0
    d = LID_SLOPE_STEP * y[2]
    try:
        thin = state_terms(s, *crust_cap(s, [y[0], y[1], y[2] - d, y[3]]), t, grad)["ddl"]
    except (sm.Refused, ft.Lost):
        s.lid_slope_missed += 1
        return 0.0
    return min(0.0, (f1["ddl"] - thin) / d)


def _phi(x: float) -> tuple:
    """φ₁, φ₂, φ₃ of the exponential step: φ₁ = (eˣ − 1)/x, φ₂ = (φ₁ − 1)/x, φ₃ = (φ₂ − ½)/x; by series near 0."""
    if abs(x) >= 0.5:
        p1 = math.expm1(x) / x
        p2 = (p1 - 1.0) / x
        return p1, p2, (p2 - 0.5) / x
    return tuple(math.fsum(x ** n / math.factorial(n + k) for n in range(16)) for k in (1, 2, 3))


def _lid_exact_step(s: Stack, y0: list, t0: float, hh: float, k1: list, lam: float, grad: float) -> list:
    """RK4 on T_c, T_m and D_cr, with the lid's push-back `lam` (1/s) solved exactly: on D_l the fourth-order exponential
    Runge–Kutta step of Cox & Matthews 2002 (ETDRK4), which is RK4 at lam = 0 (board 2-101)."""
    dt, z, d0 = hh / GYR_S, lam * hh, y0[2]
    half, whole, p_half, (p1, p2, p3) = math.exp(0.5 * z), math.exp(z), _phi(0.5 * z)[0], _phi(z)

    def at(frac: float, k: list, d_l: float) -> tuple:
        # (the state frac·hh on with the rates k and the lid d_l; its rates; what the push-back leaves of the lid's rate)
        y = crust_cap(s, [y0[0] + frac * hh * k[0], y0[1] + frac * hh * k[1], d_l, y0[3] + frac * hh * k[3]])      # board 2-82
        q = _rates(state_terms(s, *y, t0 + frac * dt, grad))
        return q, q[2] - lam * y[2]
    n1 = k1[2] - lam * d0
    d_a = half * d0 + 0.5 * hh * p_half * n1
    k2, n2 = at(0.5, k1, d_a)
    k3, n3 = at(0.5, k2, half * d0 + 0.5 * hh * p_half * n2)
    k4, n4 = at(1.0, k3, half * d_a + 0.5 * hh * p_half * (2.0 * n3 - n1))
    y = [a + hh * (b + 2 * c + 2 * d + e) / 6.0 for a, b, c, d, e in zip(y0, k1, k2, k3, k4)]
    y[2] = whole * d0 + hh * ((p1 - 3 * p2 + 4 * p3) * n1 + (2 * p2 - 4 * p3) * (n2 + n3) + (4 * p3 - p2) * n4)
    return crust_cap(s, y)


def _adiabat_at_core(s: Stack, y: list, d_u: float) -> tuple:
    """(the mantle's adiabat carried down to the core, its fall per metre upwards) at a state (board 2-86)."""
    m = s.mantle.params
    slope = y[1] * m["alpha"] * s.g / m["cp"]
    return y[1] + slope * (s.r_p - y[2] - d_u - s.r_base), slope


def cold_step(s: Stack, y: list, f: dict, hh: float) -> None:
    """The still layer on trial over `hh` s from the accepted state `y` with its terms `f`: its mean heat flow over the step is
    what every stage reads (board 2-86)."""
    base, slope = _adiabat_at_core(s, y, f["delta_u"])
    shell, m = s.r_p - y[2] - f["delta_u"] - s.r_c, s.mantle.params
    if s.cold_layer is None:
        s.cold_layer = cold_core.CoreLayer(r_c=s.r_c, k=m["k"], rho=m["rho"], cp=m["cp"], depth=shell, first_step_s=hh)
    s.cold_q, s.cold_db, s.cold_rate = s.cold_layer.preview(hh, y[0], base, slope, f["h_m"])
    if not (s.cold_db > 0.0 and math.isfinite(s.cold_q)):       # a NaN too
        raise sm.Refused(f"the still layer above the core has no height or heat flow ({s.cold_db:.6g} m, {s.cold_q:.6g} W/m²) with "
                         f"T_c {y[0]:.3f} K and the adiabat at {base:.3f} K (board 2-86)")
    if s.cold_db >= min(shell, s.cold_layer.reach):
        raise sm.Refused(f"the still layer above the core fills the convecting mantle ({shell / 1e3:.1f} km; board 2-86)")


def cold_state(s: Stack, y: list, t: float, grad: float, f1: dict, cap: float, terms=None) -> dict:
    """Which rule holds at an accepted state: the still layer, or eq. 17 (board 2-86). The layer holds only while T_c is below
    the adiabat taken with the layer's own δ_u; above it the rock on the core would rise, and the layer is left. δ_u steps at
    a hand-over, so eq. 17's adiabat differs by about 1 K or less. The layer is entered only when T_c is below both, or a
    state between them would change sides at every step. At a change the track starts afresh and the state is evaluated
    again; at the layer's birth its flow is that of the coming step. `terms`: the caller's `state_terms`."""
    terms = state_terms if terms is None else terms
    cold = y[0] < _adiabat_at_core(s, y, f1["delta_u"])[0]
    if cold == (s.cold_db is not None):
        return f1
    before, left = f1, None
    if cold:
        kept = s.track, s.fixed_point_start, s.last_root_count, s.cold_layer
        for _ in range(2):                           # the second pass with the layer's own δ_u
            cold_step(s, y, f1, min(cap, STEP_FRACTION * _tau_s(y, before)))
            s.track, s.fixed_point_start = None, None
            f1 = terms(s, *y, t, grad, mode="accept")
            if not y[0] < _adiabat_at_core(s, y, f1["delta_u"])[0]:      # between the two: eq. 17 stays
                s.cold_db, s.cold_q, s.cold_rate = None, 0.0, 0.0
                s.track, s.fixed_point_start, s.last_root_count, s.cold_layer = kept
                return before
    else:
        s.cold_db, s.cold_q, s.cold_rate, left = None, 0.0, 0.0, s.cold_layer.empty()
        s.track, s.fixed_point_start = None, None
        f1 = terms(s, *y, t, grad, mode="accept")
    s.cold_handovers.append({"t_gyr": t, "to": "still layer" if cold else "eq. 17", "q_m": [before["q_m"], f1["q_m"]],
                             "q_c": [before["q_c"], f1["q_c"]], "delta_b": [before["delta_b"], f1["delta_b"]],
                             "heat_missing_j_m2": left})
    return f1


def run(s: Stack, cap_myr: float) -> dict:
    """RK4 over the lumped and convective layers' temperatures and the growing lid and crust; the
    conductive grids advance once per accepted step (lid, then basal layer) — `samuel_run.run`'s order.
    A used stack is refused (`refuse_used`)."""
    refuse_used(s, "thermal_stack")
    t0 = s.body["t_initial_gyr"]
    cap = cap_myr * 1e-3 * GYR_S
    fixed = s.lid.params["fixed_m"]
    y = [s.core.params["t0"], s.mantle.params["t0"], D_L_0_M if fixed is None else fixed, D_CR_0_M]
    lid = sl.LidGrid(s.lid.params["nodes"], r_p=s.r_p, t_s=s.body["t_surface"], rho_m=s.mantle.params["rho"],
                     c_m=s.mantle.params["cp"], k_m=s.mantle.params["k"], rho_cr=s.lid.params["rho_crust"],
                     c_cr=s.lid.params["cp_crust"], k_cr=s.lid.params["k_crust"])
    t_l0 = sm.lid_base_temperature(y[1], s.e_star, s.opt["a_rh"], s.opt["r_gas"])
    lid.start(y[2], t_l0)
    cells = lid_base_cells(s)
    grad = lid_base_reading(s, lid.t, y[2], y[3]) if cells else (s.body["t_surface"] - t_l0) / y[2]
    rows = []
    s._rows = rows                               # read by _refused_fields (a refused run's T_c − T_b log)
    try:
        refuse_molten_start(s, y[1], y[2])
    except sm.Refused as e:
        return {"refused": str(e), "refused_at_gyr": t0, "rows": rows, "n_steps": 0, **_refused_fields(s)}
    t = t0
    n = 0
    h_min = None
    worst = (0.0, None)
    grid_rule, exact_lid = cold_core_grid(s), engine_rules(s)
    while True:
        try:
            f1 = state_terms(s, *y, t, grad, mode="accept")
            if grid_rule:
                f1 = cold_state(s, y, t, grad, f1, cap)
        except sm.Refused as e:
            return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        rows.append({"ddl": f1["ddl"], "lid_net": -s.mantle.params["k"] * f1["lid_gradient"] - f1["q_m"],
                     "crust_term": s.lid.params["rho_crust"] * (s.mantle.params["latent"] + s.mantle.params["cp"]
                                                         * (y[1] - s.body["t_surface"])) * f1["ddcr"],
                     "t": t, "t_c": y[0], "t_m": y[1], "d_l": y[2], "d_cr": y[3], "delta_u": f1["delta_u"],
                     "q_m": f1["q_m"], "q_c": f1["q_c"], "eps_m": f1["eps_m"], "stefan": f1["stefan"],
                     "subcritical": f1["subcritical"], "p_m": f1["p_m"], "ceiling": f1["ceiling"],
                     "guarded": f1["guarded"], "guard_gap": f1["guard_gap"], "delta_b_raw_over_shell": f1["delta_b_raw_over_shell"],
                     "tc_tb_gap": f1["tc_tb_gap"], "t_b": f1["t_b"], "layer": f1["layer"]})
        try:
            if s.mantle.params["bottom"] == "tbl":                   # r2 2dc5bff3 P1: the pole is the printed bottom's only
                pole_check(rows[-1:] if grid_rule else rows)         # one row: only that it is a number (board 2-86)
        except sm.Refused as e:
            return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        if s.lam / f1["ceiling"] > worst[0]:
            worst = (s.lam / f1["ceiling"], t)
        remaining = (s.body["age_gyr"] - t) * GYR_S
        if remaining <= 1e-9 * GYR_S:
            break
        h = min(cap, STEP_FRACTION * _tau_s(y, f1), remaining)
        k_start = _rates(f1)
        push = lid_push_back(s, y, t, grad, f1) if exact_lid else None
        tracked = s.track is not None and s.opt["root_branch"] == "nearest"

        def step(y0, t0, hh):
            # one step on the step-start branch (RK4; the lid's push-back exactly under the engine's rules); with a track, the end state must keep the root too (C145)
            dt, k1 = hh / GYR_S, k_start
            if s.cold_db is not None:                # board 2-86: the still layer's mean flow over this very step
                cold_step(s, y0, f1, hh)
                k1 = _rates(state_terms(s, *y0, t0, grad))
            if push is not None:
                y_end = _lid_exact_step(s, y0, t0, hh, k1, push, grad)
            else:
                y2 = crust_cap(s, [a + 0.5 * hh * b for a, b in zip(y0, k1)])      # board 2-82: every state evaluated
                k2 = _rates(state_terms(s, *y2, t0 + 0.5 * dt, grad))
                y3 = crust_cap(s, [a + 0.5 * hh * b for a, b in zip(y0, k2)])
                k3 = _rates(state_terms(s, *y3, t0 + 0.5 * dt, grad))
                y4 = crust_cap(s, [a + hh * b for a, b in zip(y0, k3)])
                k4 = _rates(state_terms(s, *y4, t0 + dt, grad))
                y_end = crust_cap(s, [a + hh * (b + 2 * c + 2 * d + e) / 6.0 for a, b, c, d, e in zip(y0, k1, k2, k3, k4)])
            if tracked:
                state_terms(s, *y_end, t0 + dt, grad)
            return y_end
        try:
            if tracked:
                y_new, h_used, ev = ft.advance(step, y, t, h, GYR_S)
                if ev is not None or h_used != h:
                    # trials ran after the kept step; run it once more so the stage side effects (the basal
                    # grid's T_i, the counters) are the kept step's own
                    y_new = step(y, t, h_used) if h_used > 0.0 else y
            else:
                y_new, h_used, ev = step(y, t, h), h, None
        except sm.Refused as e:
            return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        except ft.Lost as e:
            return {"refused": f"the adopted root of {e.equation} left its bracket and halving gave up at "
                               f"t = {t:.6f} Gyr (C145 §2.1)", "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        if h_used == 0.0:
            # the fold sits at this very state: switch here and redo the row on the new branch
            try:
                switch_branch(s, y, t, ev)
            except sm.Refused as e:
                return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
            rows.pop()
            continue
        h = h_used
        h_min = h if h_min is None else min(h_min, h)
        dt_gyr = h / GYR_S
        y = y_new
        if s.cold_db is not None:
            s.cold_layer.commit()
        t = s.body["age_gyr"] if h == remaining else t + dt_gyr
        n += 1
        if ev is not None:
            try:
                switch_branch(s, y, t, ev)
            except sm.Refused as e:
                return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        t_l = sm.lid_base_temperature(y[1], s.e_star, s.opt["a_rh"], s.opt["r_gas"])
        v_sil, v_cr = _shell(s.r_p, s.r_c), _shell(s.r_p, s.r_p - y[3])
        h_pm = sm.primitive_heat((s.body["age_gyr"] - t) * 1000.0, s.mantle.params["rho"], s.body["concentration"])
        try:
            h_m, h_cr = lid_heat(s, h_pm, v_sil, v_cr)
        except sm.Refused as e:
            return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
        grad = lid.step(h, d_l=y[2], d_cr=y[3], t_l=t_l, h_m=h_m, h_cr=h_cr)
        if cells:
            grad = lid_base_reading(s, lid.t, y[2], y[3])
        if s.layer_grid is not None:
            try:
                s.layer_q = s.layer_grid.step(h, t_c=y[0], t_i=s.layer_t_i, h_d=s.basal.params["lambda_d"] * h_pm,
                                              t_now=t)
            except sm.Refused as e:
                return {"refused": str(e), "refused_at_gyr": t, "rows": rows, "n_steps": n, **_refused_fields(s)}
    return {"rows": rows, "n_steps": n, "cap_myr": cap_myr, "h_min_myr": h_min / GYR_S * 1e3,
            "max_lambda_over_ceiling": worst,
            "guard_stage_hits": list(s.guard_stage_hits), "guard_iter_hits": list(s.guard_iter_hits),
            "fixed_point_limit_hits": list(s.fixed_point_limit_hits),
            "lid_slope_missed": s.lid_slope_missed, "multi_root_evals": s.multi_root_evals, "root_jumps": list(s.root_jumps), "root_notes": list(s.root_notes),
            "fold_events": list(s.fold_events), "fold_rejected": list(s.fold_rejected), "tc_tb_sign": tc_tb_sign(rows),
            **span_labels(s, rows), "carries": ft.carry_summary(s.carries),
            "path_checks": list(s.path_checks),
            "layer": None if s.layer_grid is None else {
                "describe": s.layer_grid.describe(), "margin": s.layer_grid.margin,
                "max_phi": max(s.layer_grid.phi) if s.layer_grid.latent is not None else None,
                "iterations_max": s.layer_grid.iterations_max, "source": s.basal.params.get("source"),
                "history": s.layer_grid.history}}
