# 전도 덮개(암석권) — 표면에서 깊이 d 까지 T = A/r + B, 단열선은 그 밑에서 이어짐, 바닥 온도의 작은 고정점 (설계 §A1.4); 지각 2단계: 모호에서 두 조각
"""The conductive lid and its small fixed point.

Frozen design: rewrite/phase1-design.frozen.md §A1.4 (R-LITHO-2/-3/-4); registration rewrite/phase1-a1-impl.frozen.md S6.

Inside a layer of thermal kind `conductive`, from r = R down to r_b = R − d:
    T(r) = A/r + B,   T(R) = T_s,   T(r_b) = T_b
The density is read at that local T; the adiabat T_ad keeps stepping on the same P(m) (R-LITHO-4: «the adiabat,
continued to the surface, would reach T_pot»), so T_ad starts at T_pot at the surface.
T_b must equal T_ad(r_b), which depends on the lid's own density. Fixed point inside one trial:
    T_b⁰ = T_ad(r_b) from the lid integrated adiabatically; T_b^{k+1} = T_ad(r_b) with the profile through T_b^k;
    stop when |ΔT_b| ≤ lid_t_tol·T_b, at most lid_iters iterations, else Stop("lid_unconverged", trail).
State y = (r, P, T_ad, T, I); dT/dm = −(A/r²)·dr/dm inside the lid.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass

from solver import fixed_grid, rhs
from solver import stepper as st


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
    graze: object = None         # the accepted pass's closest graze of T_ad, or None
    discarded: dict = None       # summed counters of the other passes (T_b⁰ and the non-final iterates), for cost
    band_grazes: tuple = ()      # the accepted pass's band-floor acceptances (notes 13 §1 / 13a)
    monitor: object = None       # the accepted pass's graze monitor, which the layer below may continue (review 2 X-04)
    upper_path: tuple = ()       # crust step 2: the upper piece's path (surface → Moho), when the block has two pieces
    moho: tuple | None = None    # crust step 2: (m, y) at the Moho, or None for a one-layer block
    upper_events: tuple = ()     # crust step 2 (68 F1): the upper piece's landed events, kept apart from the lid piece's
    ended: dict | None = None    # 2-38 (option D): the lid ended above its declared base where its read left the solid


def _lid_rhs(view, a: float | None, b: float | None):
    """a, b None: adiabatic (the T_b⁰ pass)."""
    def f(m, y):
        r, p, t_ad, t = y[:4]
        if r <= 0.0:
            return st.Stop("centre_crossed", {"m": m, "r": r})
        t_loc = t_ad if a is None else a / r + b
        got = view.state(p, t_loc, None)
        if isinstance(got, st.Stop):
            return got
        rho = got[0]
        g = view.state(p, t_ad, None) if a is not None else got
        if isinstance(g, st.Stop):
            return g
        dtdp_ad = g[1]
        drdm = 1.0 / (rhs.FOUR_PI * r * r * rho)
        dpdm = -rhs.G * m / (rhs.FOUR_PI * r ** 4)
        dtad = dtdp_ad * dpdm
        dt = dtad if a is None else -a / (r * r) * drdm
        por = view.porosity(p) if hasattr(view, "porosity") else 0.0
        return (drdm, dpdm, dtad, dt, -2.0 / 3.0 * r * r, -por * drdm * rhs.FOUR_PI * r * r)
    return f


class _SeedShift:
    """A tagged «:ad» hook in the lid's T_b⁰ pass: y[3] is stepped as T_ad there, so the jump shifts (2, 3), not (2,)
    (68 n on C3's D1). Every other call goes to the hook."""

    def __init__(self, hook):
        self.hook = hook

    def __getattr__(self, name):
        return getattr(self.hook, name)

    def t_jump(self, m, y, upward):
        got = dict(self.hook.t_jump(m, y, upward))
        got["shift"] = (2, 3)
        return got

    @staticmethod
    def wrap(e):
        if getattr(e.coexist, "t_jump", None) is None:
            return e
        return dataclasses.replace(e, coexist=_SeedShift(e.coexist))


def _coeffs(radius: float, r_b: float, t_s: float, t_b: float):
    a = (t_s - t_b) / (1.0 / radius - 1.0 / r_b)
    return a, t_s - a / radius


@dataclass(frozen=True)
class Upper:
    """Crust step 2 (crust-s2-prereg.frozen.md §1): the upper piece of a two-piece conductive block — the crust layer's view
    above the Moho at depth `depth` from the surface, its layer id, and its own wiring (solve._lid_wiring of that view)."""
    view: object
    depth: float
    layer_id: str
    events: tuple = ()
    h_cap: object = None
    step_check: object = None
    monitor: object = None


def _early_end(res, layer_id, radius):
    """A lid pass that ended before its base. A material boundary's event (a melting or phase line: a «melt:» or
    «phase:» name) ends it there, since the conductive lid keeps each pair's event terminal (design note 6): the stop
    names the line, P, T and the depth, so the refusal says why (registration-vi post-freeze note, directing (ii)
    2026-12-17). Anything else is the lid base not reached, as before."""
    name = res.event if res.stop.kind == "event" else None
    if name and name.split(":", 1)[0] in ("melt", "phase"):
        y = res.y
        return st.Stop("lid_meets_boundary", {"layer_id": layer_id, "m": res.x, "curve": name, "p": float(y[1]),
                                              "t": float(y[2]), "depth_m": float(radius - y[0])})
    return st.Stop("lid_base_not_reached", {"layer_id": layer_id, "m": res.x})


SOLID = "solid"


def _state_at(view, y, a, b):
    """2-38 note 1: the declared state of what `view` serves at the density read's (P, T_loc) of node state y."""
    fn = getattr(view, "served_state", None)
    if fn is None:
        return st.Stop("lid_view_has_no_state", {"view": type(view).__name__,
                                                 "material_id": getattr(view, "material_id", None),
                                                 "why": "the view has no served_state"})
    return fn(y[1], a / y[0] + b)


def _solid_end(view, res, a, b, radius, r_b, r_scale, sopt, t_pot, layer_id):
    """2-38 (option D, registration §2 mechanism, notes 1–2): on the converged pass `res`, the lid ends at the first
    accepted node whose density read's declared state is not solid. None: every node is solid (the result is today's).
    A Stop: a state the view cannot give. Else (m, y, path, info): the crossing bisected (in m, to mass end points) between the last solid and
    the first non-solid node, re-integrating from the last solid node, to |Δr| ≤ event_tol·r_scale; y carries T = T_ad
    there, the layer below starts on its adiabat; info names T_melt (T_loc at the crossing), T_ad and ΔT."""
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
        m0, y0, f0 = path[0]
        r, p, t_ad = y0[0], y0[1], y0[2]
        info = {"layer_id": layer_id, "declared_depth_m": float(radius - r_b), "solid_depth_m": 0.0, "p": float(p),
                "t_melt": float(a / r + b), "t_pot": float(t_pot), "t_ad": float(t_ad),
                "delta_t": float(t_ad - (a / r + b)), "state": _state_at(view, y0, a, b), "probes": 0}
        return m0, (r, p, t_ad, t_ad, y0[4], y0[5]), (path[0],), info
    m_s, y_s, _ = path[k - 1]
    m_hi, m_lo = m_s, path[k][0]
    r_hi, r_lo = y_s[0], path[k][1][0]
    f = _lid_rhs(view, a, b)
    hi = (m_s, y_s, path[k - 1][2])
    probes = 0
    # bisection in m to a mass end point, not with an event: the step that crosses a phase change has a discontinuous
    # right-hand side, and an event located inside it chatters (EVENT_REWALKS, planted II/III → liquid at 70 km)
    while r_hi - r_lo > sopt.event_tol * r_scale:
        m_mid = 0.5 * (m_hi + m_lo)
        if not min(m_hi, m_lo) < m_mid < max(m_hi, m_lo):
            break
        got = st.run(f, m_s, y_s, m_mid, sopt)
        probes += 1
        if got.stop.kind != "end":
            rec = got.stop.record if isinstance(got.stop.record, dict) else {"record": got.stop.record}
            return st.Stop(got.stop.kind, {**rec, "layer_id": layer_id}) if got.stop.kind != "refused" else got.stop
        state = _state_at(view, got.y, a, b)
        if isinstance(state, st.Stop):
            return state
        if state == SOLID:
            m_hi, r_hi, hi = got.x, got.y[0], (got.x, got.y, got.path[-1][2])
        else:
            m_lo, r_lo = got.x, got.y[0]
    m_c, y_c, f_c = hi
    r, p, t_ad = y_c[0], y_c[1], y_c[2]
    t_melt = a / r + b
    info = {"layer_id": layer_id, "declared_depth_m": float(radius - r_b), "solid_depth_m": float(radius - r),
            "p": float(p), "t_melt": float(t_melt), "t_pot": float(t_pot), "t_ad": float(t_ad),
            "delta_t": float(t_ad - t_melt), "state": SOLID, "probes": probes}
    return m_c, (r, p, t_ad, t_ad, y_c[4], y_c[5]), tuple(path[:k]) + ((m_c, y_c, f_c),), info


def lid_pass(view, mass: float, radius: float, depth: float, p_s: float, t_s, t_pot: float,
             r_scale: float, opt: rhs.PassOptions = rhs.PassOptions(), lid_iters: int = 8,
             lid_t_tol: float = 1e-9, t_b_seed: float | None = None, layer_id: str = "lid", events=(),
             h_cap=None, monitor=None, step_check=None, upper: Upper | None = None):
    """Integrate the lid from the surface to its base. Returns a LidResult, or a Stop:
    - Stop("lid_input", {layer_id, field, value}) for R-LITHO-6's input refusals (depth ≤ 0 or ≥ R, no T_s);
    - the pass's own stop, with layer_id added;
    - Stop("lid_unconverged", {layer_id, trail, iters, tol}).
    `t_b_seed` replaces T_b⁰ (a test control). `events` are the layer's S5 events (seams, onset curves); `h_cap` is
    the material's note-12 step cap, as `_segment` passes it (G1-C-04); `step_check` a factory of notes 13 §1 / 13a's
    band test, one fresh test per pass. `monitor` () → a fresh on_accept callable
    with a `best` graze: one per pass, the accepted pass's kept (G1-R-02). It is built to read T_ad (t_index=2),
    since the lid's onset events watch T_ad (y[2]); the state reaches it as stepped.
    `upper` (crust step 2): the block has two pieces split at the Moho r_m = R − upper.depth. Each pass integrates the upper
    piece (upper.view, its wiring) from the surface to a `moho` event, then the lid piece (`view`) from there to the lid
    base, with the same A, B; T_b is the lid piece's end T_ad. `depth` is the lid's, from the surface (it includes the
    crust). `upper` None runs the one-piece code unchanged (G1)."""
    if t_s is None:
        return st.Stop("lid_input", {"layer_id": layer_id, "field": "surface_temperature_k", "value": None})
    if not (0.0 < depth < radius):
        return st.Stop("lid_input", {"layer_id": layer_id, "field": "depth", "value": depth})
    r_b = radius - depth
    if upper is not None and not (0.0 < upper.depth < depth):     # 68 N1: the Moho must lie inside the block
        return st.Stop("lid_input", {"layer_id": upper.layer_id, "field": "moho_depth", "value": upper.depth,
                                     "lid_depth": depth})
    sopt = st.Options(rtol=opt.rtol, floors=rhs.floors(mass, r_scale), h0=1e-3 * mass,
                      h_min=1e-15 * mass, h_max=mass / 20.0, max_steps=opt.max_steps,
                      event_min_progress=opt.event_min_progress * mass,
                      event_restarts_step=opt.event_restarts_step, event_restarts_run=opt.event_restarts_run,
                      event_rewalks=opt.event_rewalks, h_cap=h_cap)
    base = st.Event("lid_base", lambda m, y: y[0] - r_b, scale=r_scale)
    discarded: dict = {}
    last: dict = {}

    def run(a, b):
        if upper is not None:                    # crust step 2: the two-piece block (the one-piece lines below unchanged)
            return run_split(a, b)
        t0 = t_pot if a is None else t_s
        mon = monitor() if monitor is not None else None
        on_accept = mon                         # the monitor reads T_ad by its own t_index (review 2 SP-S-13)
        if opt.fixed_dr > 0.0:
            res = fixed_grid.run_r(_lid_rhs(view, a, b), mass, (radius, p_s, t_pot, t0, 0.0, 0.0), 0.0, r_b,
                                   "lid_base", opt.fixed_dr, events, on_accept=on_accept, max_steps=opt.max_steps,
                                   event_min_progress=opt.event_min_progress * r_scale,
                                   event_restarts_step=opt.event_restarts_step,
                                   event_restarts_run=opt.event_restarts_run, m_scale=mass)
        else:
            sopt_ = sopt if step_check is None else dataclasses.replace(sopt, step_check=step_check())   # fresh per pass
            # the T_b⁰ pass (a None) steps y[3] = T_ad, so a tagged curve's t_index 3 copy would meet the same crossing
            # as its «:ad» copy and refuse as a conductive-T crossing; there the «:ad» copy alone takes the jump
            # (reg-coexistence note 6 step 1b; found by 68 B4's lid test on C3), and it shifts y[3] with y[2], so y[3]
            # stays T_ad there (68 n on 23b8c826). Untagged events are kept as before
            evs = [_SeedShift.wrap(e) if a is None else e for e in events
                   if not (a is None and e.t_index == 3 and getattr(e.coexist, "t_jump", None))]
            res = st.run(_lid_rhs(view, a, b), mass, (radius, p_s, t_pot, t0, 0.0, 0.0), 0.0, sopt_,
                         [base, *evs], on_accept=on_accept)
        last["graze"] = None if mon is None else mon.best
        last["monitor"] = mon
        for k, v in last.get("counters", {}).items():         # the previous pass is now a discarded one
            discarded[k] = discarded.get(k, 0) + v
        last["counters"] = dict(vars(res.counters))
        if res.stop.kind != "event" or res.event != "lid_base":
            rec = res.stop.record if isinstance(res.stop.record, dict) else {"record": res.stop.record}
            if res.stop.kind in ("end", "event"):
                return _early_end(res, layer_id, radius)
            return st.Stop(res.stop.kind, {**rec, "layer_id": layer_id}) if res.stop.kind != "refused" \
                else res.stop
        return res

    def stop_of(res, end, end_id):
        rec = res.stop.record if isinstance(res.stop.record, dict) else {"record": res.stop.record}
        if res.stop.kind in ("end", "event"):
            return _early_end(res, end_id, radius)
        return st.Stop(res.stop.kind, {**rec, "layer_id": end_id}) if res.stop.kind != "refused" else res.stop

    def piece(f, m0, y0, r_end, name, evs, h_cap_, step_check_, on_accept):
        if opt.fixed_dr > 0.0:                   # the grid restarts with the full dr at the Moho (68 H2)
            return fixed_grid.run_r(f, m0, y0, 0.0, r_end, name, opt.fixed_dr, evs, on_accept=on_accept,
                                    max_steps=opt.max_steps, event_min_progress=opt.event_min_progress * r_scale,
                                    event_restarts_step=opt.event_restarts_step,
                                    event_restarts_run=opt.event_restarts_run, m_scale=mass)
        so = dataclasses.replace(sopt, h_cap=h_cap_, step_check=None if step_check_ is None else step_check_())
        return st.run(f, m0, y0, 0.0, so, [st.Event(name, lambda m, y: y[0] - r_end, scale=r_scale), *evs],
                      on_accept=on_accept)

    def run_split(a, b):
        """Crust step 2: one pass of the two-piece block. The pass's counters are both pieces' summed; its graze is the
        closer of the two pieces' (min |g|); the lid piece's monitor is the one the layer below may continue."""
        t0 = t_pot if a is None else t_s
        r_m = radius - upper.depth
        mon_u = upper.monitor() if upper.monitor is not None else None
        # 68 F2, the segment rule (P1R-G1-C-09): a new monitor only where the material name changes; the same name keeps
        # the upper piece's monitor across the Moho (and the layer below may continue it, as today)
        name = lambda v: getattr(getattr(v, "mat", None) or v, "name", None)
        same = mon_u is not None and name(upper.view) is not None and name(upper.view) == name(view)
        mon_l = mon_u if same else (monitor() if monitor is not None else None)
        res_u = piece(_lid_rhs(upper.view, a, b), mass, (radius, p_s, t_pot, t0, 0.0, 0.0), r_m, "moho",
                      list(upper.events), upper.h_cap, upper.step_check, mon_u)
        cnt = dict(vars(res_u.counters))
        res_l = None
        if res_u.stop.kind == "event" and res_u.event == "moho":
            res_l = piece(_lid_rhs(view, a, b), res_u.x, res_u.y, r_b, "lid_base", list(events), h_cap, step_check,
                          mon_l)
            for k, v in vars(res_l.counters).items():
                cnt[k] = cnt.get(k, 0) + v
        bests = [mn.best for mn in {id(x): x for x in (mon_u, mon_l) if x is not None}.values() if mn.best is not None]
        last["graze"] = min(bests, key=lambda g_: abs(g_.g)) if bests else None
        last["monitor"] = mon_l
        for k, v in last.get("counters", {}).items():         # the previous pass is now a discarded one
            discarded[k] = discarded.get(k, 0) + v
        last["counters"] = cnt
        if res_l is None:
            return stop_of(res_u, "moho", upper.layer_id)        # the Moho not reached: names the crust layer
        if res_l.stop.kind != "event" or res_l.event != "lid_base":
            return stop_of(res_l, "lid_base", layer_id)
        last["upper_path"], last["moho"] = res_u.path, (res_u.x, res_u.y)
        last["upper_events"] = tuple(e for e in res_u.events if e[0] != "moho")     # 68 F1: tagged by their own piece
        return dataclasses.replace(res_l, band_grazes=tuple(getattr(res_u, "band_grazes", ()))
                                   + tuple(getattr(res_l, "band_grazes", ())))

    first = run(None, None)
    if isinstance(first, st.Stop):
        return first
    t_b = first.y[2] if t_b_seed is None else t_b_seed
    trail = [t_b]
    for _ in range(lid_iters):
        a, b = _coeffs(radius, r_b, t_s, t_b)
        res = run(a, b)
        if isinstance(res, st.Stop):
            return res
        t_new = res.y[2]
        trail.append(t_new)
        if abs(t_new - t_b) <= lid_t_tol * abs(t_new):
            if upper is not None:                # 2-38: the crust piece's states (silicate records: solid)
                for node in last["upper_path"]:
                    got = _state_at(upper.view, node[1], a, b)
                    if isinstance(got, st.Stop):
                        return got
                    if got != SOLID:
                        return st.Stop("lid_upper_not_solid", {"layer_id": upper.layer_id, "state": got,
                                                               "p": float(node[1][1]),
                                                               "t": float(a / node[1][0] + b)})
            end = _solid_end(view, res, a, b, radius, r_b, r_scale, sopt, t_pot, layer_id)
            if isinstance(end, st.Stop):
                return end
            if end is not None:                  # 2-38 (option D): the lid ends where its read leaves the solid
                m_c, y_c, path_c, info = end
                out = LidResult(m_c, y_c, y_c[2], a, b, info["t_melt"], tuple(trail), path_c, last["counters"],
                                tuple(e for e in res.events if e[0] != "lid_base" and e[1] >= m_c),
                                last.get("graze"), discarded, tuple(getattr(res, "band_grazes", ())),
                                last.get("monitor"), ended=info)
                if upper is not None:
                    out = dataclasses.replace(out, upper_path=last["upper_path"], moho=last["moho"],
                                              upper_events=last["upper_events"])
                return out
            r, p, t_ad, t_prof, i_moi, v_pore = res.y
            out = LidResult(res.x, (r, p, t_ad, t_new, i_moi, v_pore), t_new, a, b, t_prof, tuple(trail), res.path,
                            last["counters"], tuple(e for e in res.events if e[0] != "lid_base"), last.get("graze"),
                            discarded, tuple(getattr(res, "band_grazes", ())), last.get("monitor"))
            if upper is not None:                # crust step 2: the upper piece's path and the Moho state
                out = dataclasses.replace(out, upper_path=last["upper_path"], moho=last["moho"],
                                          upper_events=last["upper_events"])
            return out
        t_b = t_new
    return st.Stop("lid_unconverged", {"layer_id": layer_id, "trail": tuple(trail), "iters": lid_iters,
                                       "tol": lid_t_tol})
