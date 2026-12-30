# 전도 덮개(암석권) — 암석 꼭대기에서 아래로 T = A/r + B, 바닥 온도는 기준 기둥의 단열선 T_ad(P) 에서 읽고 작은 고정점으로 맞춤; 지각이 있으면 모호에서 두 조각
"""The conductive lid and its small fixed point.

Frozen design: rewrite/phase1-design.frozen.md §A1.4 (R-LITHO-2/-3/-4), as changed by the lid registration
(pc/ea-kernel/lid/registration.frozen.md §2, blob 77b2e963; post-freeze note 6): the adiabat is one curve per solve, not stepped in the lid.

From the rock's top r = r_t (the surface, or an ocean's floor) down to r_b = r_t − d:
    T(r) = A/r + B,   T(r_t) = T_t,   T(r_b) = T_b
The density is read at that T. On an adiabat dT/dP depends on P and T alone, so T_ad(P; T_p) is one curve for every trial
radius and every T inside the lid; it is read from the solve's reference column (reference_column.py). T_b must equal
T_ad(P_b), and P_b depends on the lid's own density. Fixed point inside one trial:
    T_b⁰ = T_ad at a guessed P_b (this lid weighed beforehand, else hydrostatic: `weigh`); T_b^{k+1} = T_ad(P_b^k);
    stop when |ΔT_b| ≤ lid_t_tol·T_b, at most lid_iters iterations, else once more from the hydrostatic guess, else
    Stop("lid_unconverged", trail). The weighed guess never decides a refusal, and nothing comes from another trial (board 2-73).
`m_cap` (derived lids): a pass ends at the law's radius or at that mass, whichever comes first; the next pass's profile
takes r_b from where this one ended, its end radius stays the law's, and the convergence test covers r_b too.
State y = (r, P, T_ad, T, I, V); y[2] is filled from the curve on the converged pass's nodes.
"""
from __future__ import annotations

import bisect
import dataclasses
import math
from dataclasses import dataclass

from solver import fixed_grid, reference_column, rhs
from solver import stepper as st

#: The hydrostatic guess's rock density [kg/m³]: a start value only.
RHO_GUESS = 3400.0
#: The steps `weigh` walks a lid in. A cost choice: the guess is some 0.01 K off, and the repeats end by their own test.
WEIGH_STEPS = 24
#: A pass that stops before the lid's base is believed when its T_b is that of its own column to this relative size (0.01 K at 300 K).
STOP_T_TOL = 3e-5


@dataclass(frozen=True)
class LidResult:
    m: float
    y: tuple                     # the base state, T = T_b = T_ad (continuous into the adiabatic layer below)
    t_b: float                   # the converged base temperature (T_ad at the base)
    a: float                     # the profile coefficients the last pass was integrated with (T = a/r + b)
    b: float
    t_profile_base: float        # the stepped T at the base node of that pass (= a/r_b + b to the stepper's rtol)
    trail: tuple                 # T_b iterates
    path: tuple
    counters: dict               # the accepted (last) pass's own, which alone integrates the state F reads (G2-C-05)
    events: tuple = ()           # the accepted pass's landed events, as (name, m, y) (G1-R-02 = G2-R-01)
    graze: object = None         # the curve's closest graze above P_b, or None
    discarded: dict = None       # summed counters of the other passes, for cost
    band_grazes: tuple = ()      # the accepted pass's band-floor acceptances (notes 13 §1 / 13a)
    monitor: object = None       # the graze monitor run along the curve to P_b, which the layer below may continue
    upper_path: tuple = ()       # crust step 2: the upper piece's path (surface → Moho), when the block has two pieces
    moho: tuple | None = None    # crust step 2: (m, y) at the Moho, or None for a one-layer block
    upper_events: tuple = ()     # crust step 2 (68 F1): the upper piece's landed events, kept apart from the lid piece's
    ended: dict | None = None    # 2-38 (option D): the lid ended above its declared base where its read left the solid
    curve_accepted: int = 0      # the curve's accepted steps to P_b (bulk water D2 (d): in N_acc once)
    capped: bool = False         # the base is m_cap's, not the thickness asked for
    cold_top: tuple = ()         # the pieces read at their record's T floor (post-freeze note 3)
    base: object = None          # the reference column's Start at P_b (its nodes, and the segment P_b lies in, if any)
    below: object = None         # the column's Start the layer below begins at: `base`, or the one where the lid ended early


def _table_view(view):
    """The silicate assemblage table a view reads, itself or through a crust, basal or light read; None for any other."""
    from solver import material_assemblage as ma, read_view as rv
    while view is not None and not isinstance(view, ma.AssemblageView):
        view = view.table_view() if rv.is_read_view(view) else getattr(view, "overlying", None)
    return view


def t_floor(view):
    """The temperature below which this view's record has no rows, or None (post-freeze note 3: the owner's rule of 11-26, a
    marked substitute where a table cannot serve). The silicate assemblage tables name one, their first T row. Legacy
    silicate density does not read T and has none; water's records refuse for reasons of their own, which stay."""
    from solver import material_assemblage as ma
    return None if _table_view(view) is None else ma.T_FLOOR


def read_t(floor, t):
    """The T a conductive layer's read is made at: its own, or the record's floor where the layer is colder. t ≤ 0 (no
    temperature path) stays what it is and is refused."""
    return floor if floor is not None and 0.0 < t < floor else t


def floored(events_, floor):
    """The events of a layer whose top is colder than the record's floor: they watch the T that is read."""
    def at(g):
        return lambda m, y: g(m, y if not 0.0 < y[3] < floor else (*y[:3], floor, *y[4:]))
    return tuple(dataclasses.replace(e, g=at(e.g)) for e in events_)


def near_lines(events_, p_top, t_top, t_base):
    """The events of one piece, without the read's grid lines (tag «line») it cannot meet: P rises inward from p_top, and T
    runs from t_top to t_base along A/r + B. Every other event stays. The lines are marked: P and T are monotonic along the
    piece, so a step crosses each once, and the stepper lands only those that can be the first (Event.line)."""
    lo, hi = min(t_top, t_base), max(t_top, t_base)

    def met(e):
        v = (e.tag or {}).get("line")
        return v is None or (v > p_top if e.component == 1 else lo < v < hi)
    return tuple(e if (e.tag or {}).get("line") is None else dataclasses.replace(e, line=True) for e in events_ if met(e))


def _cold_top(view, layer_id, a, b, r_top, r_end):
    """What the substitute did in this piece of the accepted pass, or None: the depths read at the floor, and how much too
    light the coldest read is by the record's own expansion at its floor (an upper bound: expansion falls with T)."""
    floor, table = t_floor(view), _table_view(view)
    if floor is None or not 0.0 < a / r_top + b < floor or getattr(view, "overlying", None) is not None:
        return None                              # a card's density is declared, so nothing it gives was substituted
    r_f = max(a / (floor - b), r_end) if floor > b else r_end
    lo, hi = table.state(1.0e5, floor, None), table.state(1.0e5, floor + 10.0, None)
    light = None if isinstance(lo, st.Stop) or isinstance(hi, st.Stop) else \
        float((lo[0] - hi[0]) / 10.0 / lo[0] * (floor - (a / r_top + b)))
    return {"layer": layer_id, "t_floor_k": float(floor), "t_top_k": float(a / r_top + b), "r_from": float(r_top),
            "r_to": float(r_f), "density_low_by_at_most": light}


def _lid_rhs(view, a: float, b: float):
    floor = t_floor(view)

    def f(m, y):
        r, p, t = y[0], y[1], y[3]
        if r <= 0.0:
            return st.Stop("centre_crossed", {"m": m, "r": r})
        got = view.state(p, read_t(floor, t), None)   # the stepped a/r + b: the T the events watch, so a landing's stages
        if isinstance(got, st.Stop):                  # are held on one side of a line (a/r + b read here chattered on one)
            return got
        rho = got[0]
        drdm = 1.0 / (rhs.FOUR_PI * r * r * rho)
        dpdm = -rhs.G * m / (rhs.FOUR_PI * r ** 4)
        por = view.porosity(p) if hasattr(view, "porosity") else 0.0
        return (drdm, dpdm, 0.0, -a / (r * r) * drdm, -2.0 / 3.0 * r * r, -por * drdm * rhs.FOUR_PI * r * r)
    return f


def _coeffs(radius: float, r_b: float, t_s: float, t_b: float):
    a = (t_s - t_b) / (1.0 / radius - 1.0 / r_b)
    return a, t_s - a / radius


@dataclass(frozen=True)
class Upper:
    """Crust step 2 (crust-s2-prereg.frozen.md §1): the upper piece of a two-piece conductive block — the crust layer's view
    above the Moho at depth `depth` from the rock's top, its layer id, and its own wiring (solve._lid_wiring of that view)."""
    view: object
    depth: float
    layer_id: str
    events: tuple = ()
    h_cap: object = None
    step_check: object = None
    on_accept: object = None


def _early_end(res, layer_id, radius):
    """A lid pass that ended before its base. A material boundary's event (a melting or phase line: a «melt:» or
    «phase:» name) ends it there, since the conductive lid keeps each pair's event terminal (design note 6): the stop
    names the line, P, T (the lid's own) and the depth, so the refusal says why (registration-vi post-freeze note,
    directing (ii) 2026-12-17). Anything else is the lid base not reached, as before."""
    name = res.event if res.stop.kind == "event" else None
    if name and name.split(":", 1)[0] in ("melt", "phase"):
        y = res.y
        return st.Stop("lid_meets_boundary", {"layer_id": layer_id, "m": res.x, "curve": name, "p": float(y[1]),
                                              "t": float(y[3]), "depth_m": float(radius - y[0])})
    return st.Stop("lid_base_not_reached", {"layer_id": layer_id, "m": res.x})


SOLID = "solid"


def _state_at(view, y, a, b):
    """2-38 note 1: the declared state of what `view` serves at the density read's (P, T_loc) of node state y."""
    fn = getattr(view, "served_state", None)
    if fn is None:
        return st.Stop("lid_view_has_no_state", {"view": type(view).__name__,
                                                 "material_id": getattr(view, "material_id", None),
                                                 "why": "the view has no served_state"})
    return fn(y[1], read_t(t_floor(view), a / y[0] + b))


def _solid_end(view, res, a, b, radius, r_b, r_scale, sopt, t_pot, layer_id, t_ad_of):
    """2-38 (option D, registration §2 mechanism, notes 1–2): on the converged pass `res`, the lid ends at the first
    accepted node whose density read's declared state is not solid. None: every node is solid. A Stop: a state the view
    cannot give, or the curve's own. Else (m, y, path, info): the crossing bisected (in m, to mass end points) between the
    last solid and the first non-solid node, re-integrating from the last solid node, to |Δr| ≤ event_tol·r_scale; y carries
    T = T_ad there (`t_ad_of`, the curve), the layer below starts on its adiabat; info names T_melt (the lid's own T at the
    crossing), T_ad and ΔT."""
    path = res.path
    k = None
    for i, (m_i, y_i, _f) in enumerate(path):
        got = _state_at(view, y_i, a, b)
        if isinstance(got, st.Stop):
            return got
        if got != SOLID:
            k = i
            break
    if k is None:
        return None
    if k == 0:                                     # non-solid at the top (55 H 2): the lid is dropped
        node, state, probes = path[0], _state_at(view, path[0][1], a, b), 0
        kept = (path[0],)
    else:
        m_s, y_s, _ = path[k - 1]
        m_hi, m_lo = m_s, path[k][0]
        r_hi, r_lo = y_s[0], path[k][1][0]
        f = _lid_rhs(view, a, b)
        node, state, probes = (m_s, y_s, path[k - 1][2]), SOLID, 0
        # bisection in m to a mass end point, not with an event: the step that crosses a phase change has a discontinuous
        # right-hand side, and an event located inside it chatters (EVENT_REWALKS, planted II/III → liquid at 70 km)
        while r_hi - r_lo > sopt.event_tol * r_scale:
            m_mid = 0.5 * (m_hi + m_lo)
            if not min(m_hi, m_lo) < m_mid < max(m_hi, m_lo):
                break
            got = st.run(f, m_s, y_s, m_mid, sopt)
            probes += 1
            if got.stop.kind != "end":
                return _named(got.stop, layer_id)
            here = _state_at(view, got.y, a, b)
            if isinstance(here, st.Stop):
                return here
            if here == SOLID:
                m_hi, r_hi, node = got.x, got.y[0], (got.x, got.y, got.path[-1][2])
            else:
                m_lo, r_lo = got.x, got.y[0]
        kept = tuple(path[:k]) + (node,)
    m_c, y_c, _f = node
    r, p = y_c[0], y_c[1]
    t_ad = t_ad_of(p)
    if isinstance(t_ad, st.Stop):
        return t_ad
    t_melt = a / r + b
    info = {"layer_id": layer_id, "declared_depth_m": float(radius - r_b), "solid_depth_m": float(radius - r) if k else 0.0,
            "p": float(p), "t_melt": float(t_melt), "t_pot": float(t_pot), "t_ad": float(t_ad),
            "delta_t": float(t_ad - t_melt), "state": state, "probes": probes}
    return m_c, (r, p, t_ad, t_ad, y_c[4], y_c[5]), kept, info


def _named(stop, layer_id):
    """A pass's own stop with the layer's id added; «refused» wraps a view's Stop and goes up as it is."""
    if stop.kind == "refused":
        return stop
    rec = stop.record if isinstance(stop.record, dict) else {"record": stop.record}
    return st.Stop(stop.kind, {**rec, "layer_id": layer_id})


def weigh(view, upper, radius, depth, p_t, t_t, m_t, m_end, curve, dp):
    """P_b − P_t of a lid of this thickness by its own weight, or None: the first guess of the fixed point (board 2-73), from
    this pass alone. Pressure and mass are walked down in WEIGH_STEPS plain fourth-order steps, shared between the crust and
    the lid by depth, with the density read on T = A/r + B; no events, no step control. T_b comes from the curve at P_t + `dp`,
    then twice more from the weighing itself, where a repeat is cheap. None where a density or the curve cannot be read."""
    parts = [(0.0, depth, view)] if upper is None else [(0.0, upper.depth, upper.view), (upper.depth, depth, view)]
    for steps in (WEIGH_STEPS // 4, WEIGH_STEPS, WEIGH_STEPS):
        base = curve.start(p_t + dp)
        if isinstance(base, st.Stop):
            return None
        a, b = _coeffs(radius, radius - depth, t_t, base.t)
        p, m = p_t, m_t
        for d0, d1, v in parts:
            n = max(2, round(steps * (d1 - d0) / depth))
            h, floor = (d1 - d0) / n, t_floor(v)

            def slope(d, p, m):
                r = radius - d
                got = v.state(p, read_t(floor, a / r + b), None)
                return None if isinstance(got, st.Stop) else (got[0] * rhs.G * m / r ** 2, -rhs.FOUR_PI * r * r * got[0])
            for i in range(n):
                ks, d = [], d0 + i * h
                for w in (0.0, 0.5, 0.5, 1.0):
                    k = slope(d + w * h, p + w * h * (ks[-1][0] if ks else 0.0), m + w * h * (ks[-1][1] if ks else 0.0))
                    if k is None:
                        return None
                    ks.append(k)
                dp_, dm_ = (h / 6.0 * (ks[0][j] + 2.0 * ks[1][j] + 2.0 * ks[2][j] + ks[3][j]) for j in (0, 1))
                if m + dm_ <= m_end:                     # a derived lid ends at its mass cap, inside this step
                    p += dp_ * (m - m_end) / -dm_
                    m = m_end
                    break
                p, m = p + dp_, m + dm_
            if m <= m_end:
                break
        dp = p - p_t
    return dp


def _along(base):
    """T_ad at pressures up to P_b: in each cell between two nodes of the curve a cubic through both and the slopes the walk had
    there (a line would be off by millikelvins), for the converged pass's profile nodes only (the base's T_ad is the curve's own
    value, not this). A landed node keeps the slope of its deeper side, which the cell above it does not have: that cell takes a
    parabola from its other end."""
    cells, landed = [], set(base.landed)
    for (_m, y0, k0), (_n, y1, k1) in zip(base.path, base.path[1:]):
        if y1[1] > y0[1]:                               # not a T jump at one pressure
            cells.append((y0[1], y0[3], k0[3] / k0[1] if k0 else None, y1[1], y1[3], None if y1[1] in landed else k1[3] / k1[1]))
    ps = [c[0] for c in cells]

    def t(p):
        i = bisect.bisect_right(ps, p) - 1
        if i < 0:
            return base.path[0][1][3]
        p0, t0, d0, p1, t1, d1 = cells[i]
        if p >= p1:
            return base.path[-1][1][3]
        h, dt, w = p1 - p0, t1 - t0, (p - p0) / (p1 - p0)
        if d0 is None or d1 is None:                    # one slope: a parabola; none: a line
            d0, d1 = (dt / h,) * 2 if d0 is d1 else (2.0 * dt / h - d1, d1) if d0 is None else (d0, 2.0 * dt / h - d0)
        return t0 + w * dt + w * (1.0 - w) * ((1.0 - w) * (h * d0 - dt) - w * (h * d1 - dt))
    return t


def lid_pass(view, mass: float, radius: float, depth: float, p_s: float, t_s, t_pot: float,
             r_scale: float, opt: rhs.PassOptions = rhs.PassOptions(), lid_iters: int = 24,
             lid_t_tol: float = 1e-9, t_b_seed: float | None = None, layer_id: str = "lid", events=(),
             h_cap=None, monitor=None, step_check=None, on_accept=None, upper: Upper | None = None, curve=None,
             start: tuple | None = None, m_cap: float | None = None):
    """Integrate the lid from the rock's top to its base. Returns a LidResult, or a Stop:
    - Stop("lid_input", {layer_id, field, value}) for R-LITHO-6's input refusals (depth ≤ 0 or ≥ r_t, no T_t);
    - the pass's own stop, with layer_id added; the curve's own Stop("reference_column");
    - Stop("lid_unconverged", {layer_id, trail, iters, tol}).
    `mass` is the body's; `radius`, `p_s`, `t_s` are the rock's top: the surface, or an ocean's floor, where `start` = (m, I, V)
    carries the mass and the inertia and pore sums on from the layers above. `curve`: the solve's reference column of this
    lid's view; without one the pass builds its own from p_s and t_pot (tests). `events` watch the lid's own T (y[3]), as its
    density reads; `h_cap` and `step_check` read the same T. `monitor` () → a fresh graze monitor, run along the curve to
    P_b; `on_accept` () → a fresh per-step callable of the lid's own nodes. `t_b_seed` replaces T_b⁰ (a test control).
    `upper` (crust step 2): the block has two pieces split at the Moho r_m = r_t − upper.depth. Each pass integrates the upper
    piece (upper.view, its wiring) from the top to a `moho` event, then the lid piece (`view`) from there to the lid base,
    with the same A, B. `depth` is the lid's, from the rock's top (it includes the crust)."""
    if t_s is None:
        return st.Stop("lid_input", {"layer_id": layer_id, "field": "surface_temperature_k", "value": None})
    if not (0.0 < depth < radius):
        return st.Stop("lid_input", {"layer_id": layer_id, "field": "depth", "value": depth})
    if upper is not None and not (0.0 < upper.depth < depth):     # 68 N1: the Moho must lie inside the block
        return st.Stop("lid_input", {"layer_id": upper.layer_id, "field": "moho_depth", "value": upper.depth,
                                     "lid_depth": depth})
    m_t, i_t, v_t = (mass, 0.0, 0.0) if start is None else start
    if curve is None:
        curve = reference_column.plain(layer_id, view, p_s, t_pot, mass, opt)
    r_law, m_end = radius - depth, 0.0 if m_cap is None else m_cap
    sopt = st.Options(rtol=opt.rtol, floors=rhs.floors(mass, r_scale), h0=1e-3 * mass,
                      h_min=1e-15 * mass, h_max=mass / 20.0, max_steps=opt.max_steps,
                      event_min_progress=opt.event_min_progress * mass,
                      event_restarts_step=opt.event_restarts_step, event_restarts_run=opt.event_restarts_run,
                      event_rewalks=opt.event_rewalks, read_args=rhs.READ_CONDUCTIVE)    # the search for the base below has it too
    discarded: dict = {}
    last: dict = {}

    def piece(v, a, b, m0, y0, r_end, name, evs, cap, check, accept):
        f, call = _lid_rhs(v, a, b), None if accept is None else accept()
        evs = near_lines(evs, y0[1], a / y0[0] + b, a / r_end + b if r_end > 0.0 else math.inf)
        if opt.fixed_dr > 0.0:                   # the grid restarts with the full dr at the Moho (68 H2)
            return fixed_grid.run_r(f, m0, y0, m_end, r_end, name, opt.fixed_dr, evs, on_accept=call,
                                    max_steps=opt.max_steps, event_min_progress=opt.event_min_progress * r_scale,
                                    event_restarts_step=opt.event_restarts_step,
                                    event_restarts_run=opt.event_restarts_run, m_scale=mass)
        so = dataclasses.replace(sopt, h_cap=cap, step_check=None if check is None else check())   # fresh per pass
        return st.run(f, m0, y0, m_end, so, [st.Event(name, lambda m, y: y[0] - r_end, scale=r_scale), *evs], on_accept=call)

    def run(a, b):
        """One pass of the block: the base node's StepResult, or a Stop. The counters are both pieces' summed."""
        for k, v in last.get("counters", {}).items():         # the previous pass is now a discarded one
            discarded[k] = discarded.get(k, 0) + v
        last.clear()
        m0, y0 = m_t, (radius, p_s, t_pot, t_s, i_t, v_t)
        grazes, cnt = (), {}
        if upper is not None:
            up = piece(upper.view, a, b, m0, y0, radius - upper.depth, "moho",
                       tuple(upper.events), upper.h_cap, upper.step_check, upper.on_accept)
            cnt = dict(vars(up.counters))
            last["counters"] = cnt
            if up.stop.kind != "event" or up.event != "moho":
                last["ended"] = (upper.view, up)
                return _early_end(up, upper.layer_id, radius) if up.stop.kind in ("end", "event") \
                    else _named(up.stop, upper.layer_id)
            m0, y0, grazes = up.x, up.y, tuple(getattr(up, "band_grazes", ()))
            last.update(upper=up)
        res = piece(view, a, b, m0, y0, r_law, "lid_base", tuple(events), h_cap, step_check, on_accept)
        for k, v in vars(res.counters).items():
            cnt[k] = cnt.get(k, 0) + v
        last["counters"] = cnt
        last["capped"] = m_cap is not None and res.stop.kind == "end"
        if not last["capped"] and (res.stop.kind != "event" or res.event != "lid_base"):
            last["ended"] = (view, res)
            return _early_end(res, layer_id, radius) if res.stop.kind in ("end", "event") else _named(res.stop, layer_id)
        return dataclasses.replace(res, band_grazes=grazes + tuple(getattr(res, "band_grazes", ())))

    def end_of_ended(a, b, r_b):
        """T_ad at the pressure a pass that stopped early would have had at r_b, or None: the same profile carried on past the
        line with no events; where the read itself ends, or in the crust piece, on a line by the last density."""
        v, res = last["ended"]
        r, p, t = res.y[0], res.y[1], res.y[3]
        if not r > r_b:
            return None
        if v is view:
            on = piece(v, a, b, res.x, res.y, r_b, "lid_base", (), None, None, None)
            if on.stop.kind == "event" and on.event == "lid_base":
                base = curve.start(on.y[1])
                return None if isinstance(base, st.Stop) else base.t
        got = v.state(p, read_t(t_floor(v), t), None)
        if isinstance(got, st.Stop):
            return None
        base = curve.start(p + got[0] * rhs.G * res.x / r ** 2 * (r - r_b))
        return None if isinstance(base, st.Stop) else base.t

    def solve(t_b):
        """The fixed point from T_b⁰: (StepResult, a, b, Start at P_b, trail), or a Stop."""
        trail, r_b = [t_b], r_law
        before = None
        for _ in range(lid_iters):
            a, b = _coeffs(radius, r_b, t_s, t_b)
            res = run(a, b)
            if isinstance(res, st.Stop):             # a pass on a wrong T_b may stop where the right one does not, or elsewhere
                t_next = end_of_ended(a, b, r_b)
                if t_next is None or abs(t_next - t_b) <= STOP_T_TOL * t_next:
                    return res
                off = t_next - t_b                   # density steps make the plain repeat swing: a secant from the second on
                step = off if before is None or off == before[1] else -off * (t_b - before[0]) / (off - before[1])
                before = (t_b, off)
                t_b = t_b + step if abs(step) <= 2.0 * abs(off) else t_next
                trail.append(t_b)
                continue
            before = None
            got = curve.start(res.y[1])
            if isinstance(got, st.Stop):
                return got
            r_new = res.y[0] if last["capped"] else r_law
            trail.append(got.t)
            if abs(got.t - t_b) <= lid_t_tol * abs(got.t) and abs(r_new - r_b) <= lid_t_tol * radius:
                return res, a, b, got, tuple(trail)
            t_b, r_b = got.t, r_new
        return st.Stop("lid_unconverged", {"layer_id": layer_id, "trail": tuple(trail), "iters": lid_iters, "tol": lid_t_tol})

    def seed(weighed):
        if t_b_seed is not None:
            return t_b_seed
        got = curve.start(p_s + (hydrostatic if weighed is None else weighed))
        if isinstance(got, st.Stop) and weighed is None:           # the guess, not the lid, lies past the curve's end
            top = (view if upper is None else upper.view).state(p_s, read_t(t_floor(view), t_s), None)
            if not isinstance(top, st.Stop):
                got = curve.start(p_s + top[0] * rhs.G * m_t / radius ** 2 * depth)
        return got if isinstance(got, st.Stop) else got.t

    hydrostatic = RHO_GUESS * rhs.G * m_t / radius ** 2 * depth
    guess = None if t_b_seed is not None else weigh(view, upper, radius, depth, p_s, t_s, m_t, m_end, curve, hydrostatic)
    out = None
    for weighed in ((guess, None) if guess is not None else (None,)):
        t_0 = seed(weighed)
        out = t_0 if isinstance(t_0, st.Stop) else solve(t_0)
        if not isinstance(out, st.Stop):
            break
    if isinstance(out, st.Stop):
        return out
    res, a, b, base, trail = out
    line = _along(base)

    def filled(path):
        return tuple((m, (y[0], y[1], line(y[1]), *y[3:]), f) for m, y, f in path)

    def filled_events(evs, name):
        return tuple((e[0], e[1], (*e[2][:2], line(e[2][1]), *e[2][3:])) for e in evs if e[0] != name)
    extra = {}
    if upper is not None:                        # 2-38: the crust piece's states (silicate records: solid)
        up = last["upper"]
        for node in up.path:
            got = _state_at(upper.view, node[1], a, b)
            if isinstance(got, st.Stop):
                return got
            if got != SOLID:
                return st.Stop("lid_upper_not_solid", {"layer_id": upper.layer_id, "state": got, "p": float(node[1][1]),
                                                       "t": float(a / node[1][0] + b)})
        extra = {"upper_path": filled(up.path), "moho": (up.x, (*up.y[:2], line(up.y[1]), *up.y[3:])),
                 "upper_events": filled_events(up.events, "moho")}

    below = [base]

    def t_ad_of(p):
        got = curve.start(p)
        below.append(got)
        return got if isinstance(got, st.Stop) else got.t
    end = _solid_end(view, res, a, b, radius, res.y[0], r_scale, sopt, t_pot, layer_id, t_ad_of)
    if isinstance(end, st.Stop):
        return end
    r, p, _t, t_prof, i_moi, v_pore = res.y
    m_b, y_b, path, ended, evs = res.x, (r, p, base.t, base.t, i_moi, v_pore), res.path, None, res.events
    if end is not None:                          # 2-38 (option D): the lid ends where its read leaves the solid
        m_b, y_b, path, ended = end
        t_prof, evs = ended["t_melt"], tuple(e for e in res.events if e[1] >= m_b)
    mon = None if monitor is None else monitor()
    if mon is not None:                          # the curve's nodes to the base, in the order it was walked
        for m, y, _k in base.path:
            if p_s <= y[1] <= y_b[1]:            # from the rock's top: above it the body has no rock (lid note 5)
                mon(_mass_at(path, extra.get("upper_path", ()), y[1]), y)
    r_moho = y_b[0] if upper is None else radius - upper.depth
    cold = [] if upper is None else [_cold_top(upper.view, upper.layer_id, a, b, radius, r_moho)]
    cold.append(_cold_top(view, layer_id, a, b, radius if upper is None else r_moho, y_b[0]))
    return LidResult(m_b, y_b, y_b[2], a, b, t_prof, trail, filled(path), last["counters"],
                     filled_events(evs, "lid_base"), None if mon is None else mon.best, discarded,
                     tuple(res.band_grazes), mon, ended=ended, curve_accepted=base.accepted, capped=last["capped"],
                     base=base, below=below[-1], cold_top=tuple(c for c in cold if c is not None), **extra)


def _mass_at(path, upper_path, p):
    """The lid's own mass coordinate at pressure p, on a line between its nodes: a graze is reported where it lies."""
    nodes = [*upper_path, *path]
    i = min(max(bisect.bisect_right([n[1][1] for n in nodes], p), 1), len(nodes) - 1)
    (m0, y0, _a), (m1, y1, _b) = nodes[i - 1], nodes[i]
    return m0 if y1[1] == y0[1] else m0 + (m1 - m0) * (p - y0[1]) / (y1[1] - y0[1])
