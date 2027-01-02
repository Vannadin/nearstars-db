# 풀이 입구 — Body 하나를 겉에서 안쪽으로 층마다 적분하고, 자유 변수 하나를 중심 잔차로 닫아 Answer/Refusal/NoAnswer 를 낸다 (설계 §A1)
"""`solve(body, options, warm) -> (Outcome, warm)`: the only public entry of the phase-1 solver.

Frozen design: rewrite/phase1-design.frozen.md §A1, §A6, §X; registration rewrite/phase1-a1-impl.frozen.md S7
with notes 1–2. The body comes validated (c8's `validate` / `from_v1`); the solver never reads yaml.

One trial x of the closure scalar = one inward pass through every layer, top to bottom:
- R = x for closure «R», else the declared radius; a boundary_mass closure sets that layer's mass fraction to x.
- a `conductive` top layer is the lid (lid.py); every other layer is an adiabatic segment (rhs + stepper + events);
- a layer ends at the top of the layer below: a radius_from_centre value (event in r), a mass level when every layer
  below (or every layer above) is mass-declared, or the base of a depth_from_surface layer above;
- same-material boundaries are still step ends (note 2 item 5); a declared temperature jump is added at its
  boundary, inner side hotter;
- the pass ends at m_ε or at the r floor; F is the centre residual (rhs.residual).
A refusing trial is a wall of the closure scan (closure.py); only a refusal at the root, or when nothing solves,
is the outcome.
"""
from __future__ import annotations

import contextvars
import copy
import dataclasses
import itertools
from collections.abc import Mapping
import math
from types import MappingProxyType
from dataclasses import dataclass, field

from solver import band_walk
from solver import body as bd
from solver import closure as cl
from solver import context, core_crossing, deep_rock as dr, events, legacy_materials as lm, lid, material_notes, phase_zones, refusals, result, rhs
from solver import material_registry as mr, material_view as mv
from solver import fixed_grid
from solver import lid_thickness
from solver import read_view as rv, reference_column as rc

REPO_ROOT = mr.MATERIALS_DIR.parent.parent       # read-view registration §1: assemblage.read paths are repo-relative
from solver import stepper as st


@dataclass
class PassOut:
    F: float | None
    m: float
    y: tuple
    rho_end: float
    stop: st.Stop | None
    boundaries: list = field(default_factory=list)      # (name, kind, m, r, p, t_upper, t_lower)
    profiles: dict = field(default_factory=dict)        # layer id → path tuple
    graze: object = None
    floor_end: bool = False
    dtdp_end: float = float("nan")                       # the bottom view's dT/dP at the end state (the T centre series)
    entered: list = field(default_factory=list)          # layer ids the pass integrated, top to bottom
    events: list = field(default_factory=list)           # every landed event name, in order (phase, seam, onset, …)
    events_at: list = field(default_factory=list)        # zones-prereg §3.1: (layer id, name, m, y) of each landed event
    band_grazes: list = field(default_factory=list)      # notes 13 §1 / 13a: steps accepted at the band floor
    coexist: list = field(default_factory=list)          # coexistence note 4: segments and records (values, not names)
    counters: dict = field(default_factory=dict)
    R: float = 0.0
    r_scale: float = 0.0
    read_counts: dict | None = None                     # read-view §1: read_retried, curve_end_steps; note 3: pinned_*
    lid_ended: dict | None = None                       # 2-38 (option D): the lid ended above its declared base
    starts: list = field(default_factory=list)          # bulk water D2: (layer id, P_floor, T above, reference_column.Start)
    lids: dict = field(default_factory=dict)            # lid registration: lid layer id → what the pass did there (_lid_layer)
    tol_F: float | None = None                          # board 2-73 note 2: set only on an accepted pass that met |F| ≤ tol_F


def _value(d):
    return getattr(d, "value", d)


def _radius_of(body, x):
    return x if body.closure.kind == "R" else float(_value(body.radius))


def _fractions(body, x):
    out = {}
    for l in body.layers:
        if body.closure.kind == "boundary_mass" and l.id == body.closure.layer:
            out[l.id] = x
        elif l.extent is not None and l.extent.kind == "mass_fraction":
            out[l.id] = l.extent.value
    return out


def _carved(layer) -> bool:
    """A lid is carved out of its mantle: its mass is the mantle's, so it takes no part in the mass accounting."""
    return layer.role == "lid" and layer.thermal == "conductive"


def _top_of(body, j, x, R):
    """('r', radius) or ('m', mass) at the top of layer j (index from the centre)."""
    layers, M = body.layers, body.mass
    lj = layers[j]
    if lj.extent is not None and lj.extent.kind == "radius_from_centre":
        return ("r", lj.extent.value)
    fr = _fractions(body, x)
    below = [l for l in layers[:j + 1] if not _carved(l)]
    if all(l.id in fr for l in below):
        return ("m", M * sum(fr[l.id] for l in below))
    above = [l for l in layers[j + 1:] if not _carved(l)]
    if above and all(l.id in fr for l in above):
        return ("m", M * (1.0 - sum(fr[l.id] for l in above)))
    if j + 1 < len(layers) and layers[j + 1].extent is not None \
            and layers[j + 1].extent.kind == "depth_from_surface":
        return ("r", R - layers[j + 1].extent.value)
    return None


def _jump(body, lower, upper):
    name = f"{lower.id}/{upper.id}"
    b = next((b for b in body.boundaries if b.name == name), None)
    for key in (name, getattr(b, "interface", None)):
        if key and key in body.jumps:
            return float(_value(body.jumps[key]))
    return 0.0


def _layer_t_pot(body, layer):
    """Layer `layer`'s own potential temperature (board 2-47): surface.t_pot plus the declared jumps on the boundaries
    above it, or 0.0 where the body declares none (no temperature path). Every view builder reads this, not the
    surface's number: the legacy silicate reads its density against it. A layer with `params.potential_temperature`
    (bulk water D2) restarts the sum: it has that number, and the layers below it that number plus the jumps between
    (post-freeze note 3 item 1)."""
    t = body.surface.t_pot
    if t is None:
        return 0.0
    for upper, lower in zip([None, *reversed(body.layers)], reversed(body.layers)):
        own = _own_t_pot(lower)
        if own is not None:
            t = own
        elif upper is not None:
            t = t + _jump(body, lower, upper)
        if lower.id == layer.id:
            break
    return t


OWN_T_POT = "potential_temperature"     # the layer parameter: this layer lies on its own adiabat of that T_pot


def _own_t_pot(layer):
    v = _param(layer, OWN_T_POT)
    return None if v is None else float(v)


def _reference_t_pot(body):
    """The potential temperature «d/dT_pot» and the warm sweep move (bulk water §2a): the outermost layer's own one where
    a layer declares it, else the surface's."""
    return next((t for t in map(_own_t_pot, reversed(body.layers)) if t is not None), body.surface.t_pot)


def _with_t_pot(body, t):
    """The body with its reference potential temperature at t; the ocean's top stays put when a layer has its own."""
    if all(_own_t_pot(l) is None for l in body.layers):
        return dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=t))
    t0 = _reference_t_pot(body)

    def moved(l):
        own = _own_t_pot(l)
        if own is None:
            return l
        d = dataclasses.replace(l.params[OWN_T_POT], value=t if own == t0 else own + (t - t0))
        return dataclasses.replace(l, params={**l.params, OWN_T_POT: d})
    return dataclasses.replace(body, layers=tuple(moved(l) for l in body.layers))


#: The reference columns of the running solve (one dict per `_solve` call); a direct `inward` call has none and builds its own.
_COLUMNS = contextvars.ContextVar("solve_reference_columns", default=None)


def _column(body, layer, view, x, p_s, opt):
    """This solve's reference column of `layer` (D2 (b)), whose starts do not depend on what was asked before: one per T_p, reused only for the view it was built from, so a view
    that changes for any reason gets its own. The one exception is a density factor's trials: k leaves dT/dP alone."""
    cols = _COLUMNS.get()
    k_axis = body.closure.kind == "composition" and body.closure.name == DENSITY_FACTOR
    key = (layer.id, _layer_t_pot(body, layer), p_s, opt.rtol)
    old = None if cols is None else cols.get(key)
    if old is not None and (old.view is view or k_axis):
        return old
    evs, h_cap = _plan(view)
    col = rc.ReferenceColumn(layer.id, view, p_s, key[1], body.mass, opt, evs, h_cap, _band(view))
    if cols is not None:
        cols[key] = col
    return col


def _plan(view):
    """(layer events, step cap) of one view, built once and kept on the view (S1: G1-SP-07, G2-SP-06). A view is built
    per solve (or per trial on a composition closure), so nothing outlives the solve that owns it. Events are frozen
    and their g functions pure; the cap's table constant is per phase. A view that takes no attribute is rebuilt."""
    got = getattr(view, "_s1_plan", None)
    if got is None and rv.is_read_view(view):         # read-view registration §1: the read's own events, no table cap
        got = (view.events(), None)
        view._s1_plan = got
    if got is None:
        got = (tuple(events.layer_events(view, getattr(view, "p_stop", 0.0))),
               events.step_cap(getattr(view, "mat", None) or view))
        try:
            view._s1_plan = got
        except (AttributeError, TypeError):
            pass
    return got


def _band(view):
    """Notes 13 §1 / 13a / 13b: the view's band test factory (None without a legacy table phase), kept on the view as
    _plan; each stepper run takes a fresh test from it. A read view has none (read-view registration §1)."""
    if rv.is_read_view(view):
        return None
    got = getattr(view, "_a4_band", None)
    if got is None:
        got = (events.band_check(getattr(view, "mat", None) or view),)
        try:
            view._a4_band = got
        except (AttributeError, TypeError):
            pass
    return got[0]


SIDE_PREFIX = "lgside:"     # light-grid formal step 2 (d): the light read's band-cell edge seam events


def _drop_side_events(view, res, field="events"):
    """Light-grid formal step 2 (d): a read view's landed «lgside:» seam events are removed from the run's events and
    counted on the view (its read counts), as c8's lg_solve_side did under LG_SIDE=1 (block 6), so the boundary sets,
    the T_pot + δ compare and the output see what they see without them."""
    evs = getattr(res, field, None)
    if not evs or not rv.is_read_view(view):
        return res
    keep = tuple(e for e in evs if not str(e[0]).startswith(SIDE_PREFIX))   # x3-ok: an event name, not a refusal
    if len(keep) == len(evs):
        return res
    view.side_events_landed += len(evs) - len(keep)
    return dataclasses.replace(res, **{field: keep})


def _segment(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events=()):
    """One adiabatic layer from (m0, y0) down to `end` (('m', m) | ('r', r) | None for the centre); a read view's
    side events are dropped from its result (light-grid formal step 2 (d))."""
    return _drop_side_events(view, _segment_run(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events))


def _segment_run(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events=()):
    """One adiabatic layer from (m0, y0) down to `end` (('m', m) | ('r', r) | None for the centre)."""
    evs = [st.Event("r_floor", lambda m, y: y[0] - opt.r_floor_frac * r_scale, scale=r_scale)]
    m_end = opt.eps * mass
    if end is not None and end[0] == "r":
        evs.append(st.Event("layer_end", (lambda m, y, rr=end[1]: y[0] - rr), scale=r_scale))
    elif end is not None:
        m_end = end[1]
    layer_evs, h_cap = _plan(view)
    evs += list(layer_evs) + list(extra_events)
    if rv.is_read_view(view):                           # §4.8: steps with a curve's g None at one end, counted per pass
        if view.hold is not None and opt.fixed_dr > 0.0:
            view.hold.off = "fixed steps"                  # item 3 note 16: fixed_grid moves no T; said in the read counts
        monitor = _curve_end_monitor(view, layer_evs, monitor)
    if opt.fixed_dr > 0.0:
        r_end, name = (end[1], "layer_end") if end is not None and end[0] == "r" else \
            (opt.r_floor_frac * r_scale, "r_floor")
        return fixed_grid.run_r(rhs.make_rhs(view), m0, y0, m_end, r_end, name, opt.fixed_dr, evs[1:] if
                                end is None or end[0] != "r" else evs[2:], on_accept=monitor,
                                max_steps=opt.max_steps_solve, event_min_progress=opt.event_min_progress * r_scale,
                                event_restarts_step=opt.event_restarts_step,
                                event_restarts_run=opt.event_restarts_solve, m_scale=mass)
    sopt = st.Options(rtol=opt.rtol, floors=rhs.floors(mass, r_scale), h0=1e-3 * mass, h_min=1e-15 * mass,
                      h_max=mass / 20.0, max_steps=opt.max_steps_solve,
                      event_min_progress=opt.event_min_progress * mass,
                      event_restarts_step=opt.event_restarts_step, event_restarts_run=opt.event_restarts_solve,
                      event_rewalks=opt.event_rewalks,
                      h_cap=h_cap, step_check=None if _band(view) is None else _band(view)(), read_args=rhs.READ_ADIABATIC)
    return st.run(rhs.make_rhs(view), m0, y0, m_end, sopt, evs, on_accept=monitor)


def _curve_end_monitor(view, evs, inner):
    """§4.8: an on_accept that records, per accepted step, a read event whose g is None at exactly one end, then calls
    the inner monitor (the graze monitor, whose `best` solve reads from the monitor object itself)."""
    prev = {}

    def mon(x, y):
        if "xy" in prev:
            view.note_step(evs, *prev["xy"], x, y)
            if view.hold is not None:                       # item 3 note 16: does the held stretch go on past this step
                view.hold.step(x, prev["xy"][1], y)
        elif view.hold is not None:
            view.hold.first(x, y)
        prev["xy"] = (x, y)
        if inner is not None:
            inner(x, y)
    return mon


def _same_read(a, b) -> bool:
    """Two views of one record's one read. The engine loads the read once per layer, so its objects differ; the record and the read's
    stamp, the hash of its files, say what it is. A view without a stamp is the same only as itself."""
    return a is b or (rv.is_read_view(a) and rv.is_read_view(b) and a.material_id == b.material_id and a.stamp is not None and a.stamp == b.stamp)


def _carry_entropy(above, below):
    """Item 3 note 16 §3: across a layer boundary with T continuous and the same material, the held stretch's s0 carries on, so what
    is still open there is not lost. Another material, or another read, starts anew."""
    if above is not below and rv.is_read_view(above) and rv.is_read_view(below) and above.hold is not None and below.hold is not None \
            and _same_read(above, below):
        below.hold.carry, below.hold.carry_open = above.hold.s0, above.hold._open


def _start_entropy(col_view, below, got, m, y, opt):
    """Item 3 note 20: the state a layer starts at below a lid or an ocean, whose top T is the reference column's `got` (a Start of a
    column read through `col_view`). The column's s0 goes on by `_carry_entropy`'s door, T equal to the column's, and the first T is set
    to it. Else y as it is, and the layer's stretch starts anew. Fixed steps move no T."""
    if got is None or got.s0 is None or got.t != y[2] or opt.fixed_dr > 0.0 or not (rv.is_read_view(col_view) and rv.is_read_view(below)) \
            or below.hold is None or not _same_read(col_view, below):
        return y
    return below.hold.from_column(_plan(below)[0], m, y, got.s0)


class _LidCurveEnds:
    """§4.8 in the lid: the curve-end count per accepted step. The read's melt onset and its graze (item 3 note 14 §3.7)
    are the reference column's, as the table view's."""

    def __init__(self, view, evs):
        self.view, self.evs, self.prev = view, evs, None

    def __call__(self, x, y):
        if self.prev is not None:
            self.view.note_step(self.evs, *self.prev, x, y)
        self.prev = (x, y)


def _lid_wiring(lv_, want_graze: bool = True, t_top: float | None = None) -> dict:
    """The lid pass's events, step cap, band test and per-step count for its view `lv_`, all at the lid's own T, y[3], where
    its density reads (G1-C-04, note 13a item 4). T_ad's own events belong to the reference column (lid registration §2).
    `monitor` builds the graze monitor that is run along that column's nodes down to the lid's base. `t_top`: the block's top T;
    below the record's floor the events watch the T that is read (lid registration, post-freeze note 3)."""
    floor = lid.t_floor(lv_)
    cold = (lambda evs: lid.floored(evs, floor)) if None not in (floor, t_top) and 0.0 < t_top < floor else tuple
    if rv.is_read_view(lv_):                        # read-view registration §1: no table cap, no band test
        evs = cold(lv_.events(t_index=3))
        return {"events": evs, "h_cap": None, "step_check": None,
                "monitor": (lambda: events.GrazeMonitor(lv_, lv_.p_stop))        # item 3 note 14: the melt onset's graze
                if want_graze and lv_.melt_variant is not None else None,
                "on_accept": lambda: _LidCurveEnds(lv_, evs)}      # 68 n2 on C1: lid steps are counted too
    mat = getattr(lv_, "mat", None) or lv_      # review 2 S-C-02: a record view (no .mat) is its own source, as in _plan
    return {"events": cold(events.layer_events(lv_, getattr(lv_, "p_stop", 0.0), t_index=3)),
            "h_cap": events.step_cap(mat, t_index=3),
            "step_check": events.band_check(mat, t_index=3),   # a factory
            "monitor": (lambda: events.GrazeMonitor(mat, getattr(lv_, "p_stop", 0.0))) if want_graze else None,
            "on_accept": None}


#: A derived lid leaves at least this fraction of the mantle's mass (mantle plus lid) below it (lid registration §2).
MANTLE_LEFT = 0.01
#: A derived lid's base lies at least this many crust depths down.
CRUST_ROOM = 1.01
#: The thinnest lid a pass builds [m]: ΔT → 0 at the rock's top gives a thickness → 0.
LID_MIN_M = 1.0


def _lid_layer(body, views, x, opt, out, j, m, y, rs, p_s, want_graze):
    """The conductive block whose top layer is layer j: a lid, a lone conductive shell, or a crust over its lid (one block in
    two pieces). Starts at the block's top with that state's radius, pressure and temperature and the sums above it; the
    adiabat is this solve's reference column of the lid's view. Fills `out`; returns (m, y, index below, monitor) or a Stop."""
    layers, M, sf = body.layers, body.mass, body.surface
    pair = j == len(layers) - 1 and _moho_lid(body) is not None
    i = j - 1 if pair else j
    lt, lv_ = layers[i], views[layers[i].id]
    r_t, p_t, t_t = y[0], y[1], (sf.t_s if j == len(layers) - 1 else y[3])
    upper = None
    if pair:
        ct = layers[j]
        cw = _lid_wiring(views[ct.id], want_graze, t_t)
        upper = lid.Upper(views[ct.id], ct.extent.value, ct.id, events=tuple(cw["events"]), h_cap=cw["h_cap"],
                          step_check=cw["step_check"], on_accept=cw["on_accept"])
    curve, t_p = _column(body, lt, lv_, x, p_s, opt), _layer_t_pot(body, lt)
    depth, m_cap, info = lt.extent.value, None, {"source": "declared"}
    if lt.extent.kind == "derived_thickness":
        got = curve.start(p_t)
        if isinstance(got, st.Stop):
            return got
        d = lt.extent.derived
        if not got.t > t_t:                         # the rock's top is as hot as its adiabat: no lid here, and the accepted
            out.entered.append(lt.id)               # pass refuses the step as any layer on its own adiabat (R-IJ-3)
            out.starts.append((lt.id, p_t, t_t, got))
            y = _start_entropy(lv_, views[layers[i - 1].id], got, m, (r_t, p_t, got.t, got.t, *y[4:]), opt)     # item 3 note 20
            out.boundaries.append((f"{layers[i - 1].id}/{lt.id}", "layer", m, r_t, p_t, t_t, y[3]))
            return m, y, i - 1, None
        top = lid_thickness.RockTop(r_t, rhs.G * m / r_t ** 2, t_t, got.t, t_p, d.age_gyr, d.regime)
        law = lid_thickness.thickness(d.source, top)
        crust = 0.0 if upper is None else CRUST_ROOM * upper.depth
        depth = max(law.m, LID_MIN_M, crust)
        info = {"source": d.source, "law_m": law.m, "evidence": dict(law.evidence), "crust_rules": crust > law.m}
        core = _top_of(body, i - 2, x, _radius_of(body, x)) if i >= 2 else ("m", 0.0)
        if core is None:
            return st.Stop("layer_order", {"layer_id": layers[i - 1].id, "rule": "end", "expected": "a determinable base",
                                           "got_m": m, "got_r": r_t})
        if core[0] == "m":
            m_cap = core[1] + MANTLE_LEFT * (m - core[1])
            if not 0.0 <= core[1] < m:
                return st.Stop("layer_order", {"layer_id": layers[i - 1].id, "rule": "mass_fraction",
                                               "expected": f"base mass {core[1]:.6g} below the top {m:.6g}",
                                               "got_m": m, "got_r": r_t})
        else:                                       # a core given by its radius: the same share of the mantle's volume
            if not 0.0 <= core[1] < r_t:                                # a trial radius inside the core
                return st.Stop("layer_order", {"layer_id": layers[i - 1].id, "rule": "end",
                                               "expected": f"base radius {core[1]:.6g} below the top {r_t:.6g}",
                                               "got_m": m, "got_r": r_t})
            limit = r_t - (core[1] ** 3 + MANTLE_LEFT * (r_t ** 3 - core[1] ** 3)) ** (1.0 / 3.0)
            if upper is not None and crust > limit:
                return st.Stop("crust_reaches_core", {"layer_id": upper.layer_id, "crust_depth_m": upper.depth,
                                                      "limit_depth_m": limit})
            info["radius_cap"] = depth > limit
            depth = min(depth, limit)
        if upper is not None and crust >= r_t:
            return st.Stop("crust_reaches_core", {"layer_id": upper.layer_id, "crust_depth_m": upper.depth,
                                                  "limit_depth_m": r_t})
        depth = min(depth, (1.0 - 1e-3) * r_t)      # the mass cap ends the pass long before this
    popt = rhs.PassOptions(rtol=opt.rtol, eps=opt.eps, r_floor_frac=opt.r_floor_frac, max_steps=opt.max_steps_solve,
                           event_min_progress=opt.event_min_progress, fixed_dr=opt.fixed_dr,
                           event_rewalks=opt.event_rewalks,
                           event_restarts_step=opt.event_restarts_step,     # P1R-G1-C-06: the context's restart caps
                           event_restarts_run=opt.event_restarts_solve)
    got = lid.lid_pass(lv_, M, r_t, depth, p_t, t_t, t_p, rs, popt, lid_iters=opt.lid_iters, lid_t_tol=opt.lid_t_tol,
                       layer_id=lt.id, upper=upper, curve=curve, start=(m, y[4], y[5]), m_cap=m_cap,
                       **_lid_wiring(lv_, want_graze, t_t))
    if isinstance(got, st.Stop):
        if m_cap is not None and upper is not None and got.kind == "lid_base_not_reached" \
                and got.record["layer_id"] == upper.layer_id:
            return st.Stop("crust_reaches_core", {"layer_id": upper.layer_id, "crust_depth_m": upper.depth,
                                                  "limit_depth_m": None})
        return got
    if got.capped and upper is not None and r_t - got.y[0] < CRUST_ROOM * upper.depth:
        return st.Stop("crust_reaches_core", {"layer_id": upper.layer_id, "crust_depth_m": upper.depth,
                                              "limit_depth_m": r_t - got.y[0]})
    got = _drop_side_events(lv_, got)               # the lid's own grid lines, as the mantle's
    if upper is not None:
        got = _drop_side_events(upper.view, got, "upper_events")
    m, y = got.m, got.y
    if pair:                                        # the crust first, then the Moho boundary (T continuous)
        mm, ym = got.moho
        out.entered.append(ct.id)
        out.profiles[ct.id] = got.upper_path
        out.events += [e[0] for e in got.upper_events]                     # 68 F1: the crust piece's own events,
        out.events_at += [(ct.id, e[0], e[1], e[2]) for e in got.upper_events]  # tagged with the crust's id
        out.boundaries.append((f"{lt.id}/{ct.id}", "layer", mm, ym[0], ym[1], ym[3], ym[3]))
    out.entered.append(lt.id)
    out.profiles[lt.id] = got.path
    out.events += [e[0] for e in got.events]
    out.events_at += [(lt.id, e[0], e[1], e[2]) for e in got.events]
    if got.graze is not None and (out.graze is None or abs(got.graze.g) < abs(out.graze.g)):
        out.graze = got.graze
    out.band_grazes += list(got.band_grazes)
    for k, v in got.counters.items():                # G2-C-05: the accepted lid pass's steps only enter N_acc
        out.counters[k] = out.counters.get(k, 0) + v
    out.counters["accepted"] = out.counters.get("accepted", 0) + got.curve_accepted       # D2 (d): the curve's, once
    out.counters["lid_discarded_accepted"] = out.counters.get("lid_discarded_accepted", 0) \
        + (got.discarded or {}).get("accepted", 0)                                      # cost, not tol_F
    if got.ended is not None:
        out.lid_ended = got.ended
    out.lids[lt.id] = {**info, "p_top": p_t, "r_top": r_t, "r_base": y[0], "p_base": y[1], "base": got.base, "ended": got.ended,
                       "capped": got.capped or info.get("radius_cap", False), "under_water": j < len(layers) - 1,
                       "below": layers[i - 1].id if i > 0 else None, "cold_top": got.cold_top,
                       "top_boundary": f"{lt.id}/{layers[j + 1].id}" if j + 1 < len(layers) else None,
                       "base_boundary": f"{layers[i - 1].id}/{lt.id}" if i > 0 else None}
    if i > 0:                                        # 2-38: an early end carries T_melt above, T_ad below (ΔT named)
        t_up = y[3] if got.ended is None else got.ended["t_melt"]
        y = _start_entropy(lv_, views[layers[i - 1].id], got.below, m, y, opt)       # item 3 note 20: the mantle's own first T
        out.boundaries.append((f"{layers[i - 1].id}/{lt.id}", "layer", m, y[0], y[1], t_up, y[3]))
    return m, y, i - 1, got.monitor


def _moho_lid(body):
    """Crust step 2 (crust-s2-prereg.frozen.md §1, 68 Q2), found by role (test_types T-layers / W-L15-02, owner 12-07
    route A): the lid layer of the conductive crust–lid block, or None. The pair is a boundary named `moho` (roles.yaml:
    role lid below, role crust above, so (c1) and (c2)) whose upper layer is the top layer, with (c3) the top and (c4)
    the lid both conductive. A `moho` boundary lies between neighbours, so «its upper is the top layer» is crust-s2's
    «the top two layers». No depth clause: `_not_yet`'s conductive_extent bounds each by depth_from_surface, and
    validate's input.extent_order orders them. `_not_yet` and `inward` both call this; there is no second copy."""
    top = body.layers[-1]
    for b in body.boundaries:
        if b.interface == "moho" and b.upper == top.id:
            lid = next((l for l in body.layers if l.id == b.lower), None)     # r2 n2 (Mars to the record, item 6)
            if lid is not None and top.thermal == "conductive" and lid.thermal == "conductive":
                return lid
    return None


def _crust_lid_pair(body) -> bool:
    """Crust step 2's predicate (see _moho_lid)."""
    return _moho_lid(body) is not None


def surface_start(body, top_view):
    """Design note 10 (2-34, owner 2026-12-17): the start pressure of the column, and the Note that says so, or a
    Refusal. A declared p_s is used as given, and refuses when liquid water boils at it. An undeclared liquid water
    surface starts at the least pressure that keeps it liquid, p_σ(T_s); above T_c no liquid surface exists, and the
    body must declare one. Everything else starts at the material floor, as before."""
    sf = body.surface
    ws = getattr(top_view, "water_surface", None)
    got = ws(sf.t_pot or 0.0) if ws is not None and sf.t_pot else None
    if sf.p_s is not None:
        if got is not None and got[0] == "liquid" and sf.p_s < got[1]:
            return refusals.make("input.surface_water_boils", f"{body.name}.surface", p_s=sf.p_s, t_s=sf.t_pot,
                                 p_sigma=got[1])
        return sf.p_s, None
    if got is None or got[0] == "ice":
        return surface_floor(body, top_view), None
    if got[0] == "supercritical":
        return refusals.make("input.surface_no_liquid", f"{body.name}.surface", t_s=sf.t_pot, t_c=got[1])
    return got[1], result.Note("surface_pressure_assumed",
                               f"표면 압력을 적지 않은 바다 천체: 수면이 액체로 남을 최소 압력, {sf.t_pot:g} K 의 끓는 압력 "
                               f"{got[1]:.6g} Pa 에서 풀었다 (설계 노트 10)", {"p_s": got[1], "t_s": sf.t_pot})


def method_parameter_notes(body, views) -> list:
    """Seam note 3 (owner (a) 2026-12-17, his «쪽지»): one note per method_parameter of each record a layer reads, once
    per record. Any body with a layer on such a record carries them, whatever phases its column meets: an all-ice
    ocean on h2o included, so the count is the record's, not the path's (r2's nit)."""
    out, seen = [], set()
    for lay in body.layers:
        rec = getattr(views.get(lay.id), "record", None)
        if rec is None or rec["id"] in seen:
            continue
        seen.add(rec["id"])
        for name, value, why in mr.method_parameters(rec):
            out.append(result.Note("method_parameter_declared",
                                   f"{rec['id']} 의 {name} = {value:g}: 두 자료를 이은 구간의 지수, 골라 정한 값 ({why})",
                                   {"material": rec["id"], "name": name, "value": value, "reason": why}))
    return out


def library_derivative_notes(body, views) -> list:
    """2-39 §3 (registration-2-39.frozen.md): when this machine's splev first derivative is off for a SeaFreeze phase a
    layer's record holds, one note per solve names the machine and the phases; the values are BSpline's either way."""
    from solver import material_library as ml
    subs = set()
    for lay in body.layers:
        for ph in getattr(views.get(lay.id), "phases", ()) or ():
            lib = getattr(ph, "library", None)
            if isinstance(lib, ml.LibraryPhase) and lib.derivative_note():      # 2-45: any package's adapter answers
                subs.add(lib.submodel)
    if not subs:
        return []
    names = sorted(subs)
    return [result.Note("library_derivative_path", f"이 기계의 splev 1차 미분이 {', '.join(names)} 에서 어긋남: 1차 미분은 "
                        f"BSpline 으로 읽음 ({ml.SPLEV_NOTE})", {"phases": names, "note": ml.SPLEV_NOTE})]


def surface_floor(body, top_view) -> float:
    """The surface pressure when the body declares none: the top view's p_floor; a record view has none of its own
    (an h2o top layer raised AttributeError, the N2 ocean probe 10-17), so the legacy material's, by the layer's
    material name, as the assemblage view takes it (silicate registration §3.1); 0 where neither has one."""
    floor = getattr(top_view, "p_floor", None)
    if floor is None:
        floor = getattr(lm.interior.MATERIALS.get(body.layers[-1].material), "p_floor", 0.0)
    return floor or 0.0


def _reset_starts():
    """Puts the engine's iteration starts (kind START of engine/process_state.REGISTRY: an earlier call's answer, which moves
    the last digits of the next one) back to their initial values."""
    for mod, name, kind, m in lm._registry_entries():
        if kind == lm.process_state.START:
            setattr(m, name, copy.deepcopy(lm.process_state.REGISTRY[mod, name][2]))


def inward(body, views, x, opt: context.Options, want_graze: bool = True) -> PassOut | st.Stop:
    """One pass at closure value x (see _inward). Read views' per-pass counters are reset before it and carried on its
    PassOut or its Stop after it (read-view registration §1, r2 B3/B6). A pass's result depends on the body and x alone
    (board 2-73): the engine's iteration starts are put back too, and the reference column's starts keep no history."""
    _reset_starts()
    for v in views.values():
        if rv.is_read_view(v):
            v.reset_pass()
    return rv.with_counts(_inward(body, views, x, opt, want_graze), views)


def _inward(body, views, x, opt: context.Options, want_graze: bool = True) -> PassOut | st.Stop:
    """One pass at closure value x. `want_graze` False skips the graze monitor: a trial pass whose graze record no
    one reads (S1: G2-SP-02, G1-SP-03); the accepted and the sensitivity pass keep it."""
    M = body.mass
    R = _radius_of(body, x)
    rho_mean = 3.0 * M / (4.0 * math.pi * R ** 3)
    rs = rhs.r_scale_of(M, rho_mean)
    sf = body.surface
    top_view = views[body.layers[-1].id]
    if getattr(top_view, "surface_shell", None) is not None:
        # P1R-G1-C-10: §A1.2's analytic shell (ρ(P_s) → 0) exists on rhs.inward_pass, the physics tests' pass only; no
        # phase-1 material has one. Reaching it here is a bug, not a refusal: ρ = 0 would divide by zero in the rhs
        raise NotImplementedError(f"{body.name}: a surface shell (ρ(P_s) = 0) is not implemented in solve.inward")
    p_s = surface_start(body, top_view)[0]           # design note 10; _solve has refused a start that refuses
    t_pot = sf.t_pot or 0.0
    out = PassOut(None, M, (), float("nan"), None, R=R, r_scale=rs)
    layers = body.layers
    m, y = M, (R, p_s, t_pot, t_pot, 0.0, 0.0)
    graze_mon, below_lid = None, len(layers) - 1
    for j in range(len(layers) - 1, -1, -1):
        if j > below_lid:                            # the lid piece of a crust–lid block, already walked
            continue
        layer = layers[j]
        view = views[layer.id]
        if layer.thermal == "conductive":
            got = _lid_layer(body, views, x, opt, out, j, m, y, rs, p_s, want_graze)
            if isinstance(got, st.Stop):
                return _at(got, y, m)                # a lid stop: the block's start (note 13 §3)
            m, y, below_lid, lid_mon = got
            graze_mon = None
            if lid_mon is not None and below_lid >= 0:
                # review 2 X-04 (silicate registration §3.1's «name» row): a mantle of the lid's own material keeps the
                # monitor that walked the column to the lid's base, as two same-material segments share one (P1R-G1-C-09);
                # the name test below decides, as it does between segments
                nxt = views[layers[below_lid].id]
                name = getattr(getattr(nxt, "mat", None) or nxt, "name", None)
                if name is not None and getattr(lid_mon.mat, "name", None) == name:
                    graze_mon = lid_mon
            continue
        end = _top_of(body, j - 1, x, R) if j > 0 else None
        if j > 0 and end is None:
            return _at(st.Stop("layer_order", {"layer_id": layer.id, "rule": "end", "expected": "a determinable base",
                                           "got_m": m, "got_r": y[0]}), y, m)
        if end is not None and end[0] == "m" and 0.0 < end[1] < opt.eps * M:
            # phase-1 design note 17 §4 (G2-C-12): a mass base strictly inside (0, m_ε) would reverse the next segment;
            # x-dependent on a boundary-mass closure, so at trial level it is a wall in x (as «mass_fraction» is)
            return _at(st.Stop("layer_order", {"layer_id": layer.id, "rule": "base_below_m_eps",
                                           "expected": f"a base mass ≥ m_ε = {opt.eps * M:.6g} or the centre",
                                           "got_m": end[1], "got_r": y[0]}), y, m)
        if end is not None and end[0] == "m" and end[1] >= m:
            return _at(st.Stop("layer_order", {"layer_id": layer.id, "rule": "mass_fraction",
                                           "expected": f"base mass {end[1]:.6g} below the top {m:.6g}",
                                           "got_m": m, "got_r": y[0]}), y, m)
        mat_j = getattr(view, "mat", None) or view
        if not want_graze:
            graze_mon = None
        elif graze_mon is None or getattr(graze_mon.mat, "name", None) != getattr(mat_j, "name", None) \
                or getattr(mat_j, "name", None) is None:
            # P1R-G1-C-09: the old detector cleared its history on a material change only; a same-material layer
            # boundary keeps the three-node window (the best graze so far is kept by the merge below either way)
            graze_mon = events.GrazeMonitor(mat_j, getattr(view, "p_stop", 0.0))
        out.entered.append(layer.id)
        res = _segment(view, M, m, y, end, rs, opt, graze_mon)
        out.profiles[layer.id] = res.path
        out.events += [e[0] for e in res.events]
        out.events_at += [(layer.id, e[0], e[1], e[2]) for e in res.events]
        out.band_grazes += list(res.band_grazes)
        out.coexist += [dict(c, layer=layer.id) for c in getattr(res, "coexist", ())]
        if graze_mon is not None and graze_mon.best is not None and (out.graze is None
                                                                       or abs(graze_mon.best.g) < abs(out.graze.g)):
            out.graze = graze_mon.best
        for k, v in vars(res.counters).items():
            out.counters[k] = out.counters.get(k, 0) + v
        kind = res.stop.kind
        if kind not in ("end", "event"):
            return _at(res.stop, res.y, res.x)
        for c, twice in itertools.combinations([c for c in getattr(res, "coexist", ()) if "latent" in c], 2):
            if c["solid"] == twice["solid"]:          # impl note 10 item 5: one melting transition, entered once per pass
                return _at(st.Stop("coexist_reentered", {"curve": twice["curve"], "m": twice["entry"][0],
                                                         "P": twice["entry"][1], "T": twice["entry"][2],
                                                         "exit_m": c["exit_m"]}), res.y, res.x)
        m, y = res.x, res.y
        melts = events.melting_events(view)             # D-P3: phase 2 does not cross a melting boundary
        if kind == "event" and res.event in melts:
            return _at(st.Stop("melting_not_in_phase2", {"material_id": getattr(view, "material_id", layer.material),
                                                     "boundary": melts[res.event], "p": res.y[1], "t": res.y[2]}), y, m)
        if kind == "event" and res.event == "r_floor":
            out.floor_end = True
            break
        # the base is reached at its radius event, or at its mass level (x1); reaching the centre end (m_ε) while
        # waiting for a radius event is not the base (that layer below is then never entered)
        reached = (kind == "event" and res.event == "layer_end") or (kind == "end" and end is not None
                                                                      and end[0] == "m")
        if j > 0 and not reached:
            break                                 # the pass reached the centre end before this layer's base
        if j > 0:
            below = layers[j - 1]
            if _own_t_pot(below) is not None and below.thermal != "conductive":     # bulk water D2: it starts on its own adiabat, at this pressure
                got = _column(body, below, views[below.id], x, p_s, opt).start(y[1])
                if isinstance(got, st.Stop):
                    return _at(got, y, m)
                out.starts.append((below.id, y[1], y[3], got))
                out.counters["accepted"] = out.counters.get("accepted", 0) + got.accepted      # D2 (d): in N_acc once
                t_up = y[3]
                y = _start_entropy(views[below.id], views[below.id], got, m, (y[0], y[1], got.t, got.t, *y[4:]), opt)  # item 3 note 20
                out.boundaries.append((f"{below.id}/{layer.id}", "layer", m, y[0], y[1], t_up, y[3]))
                continue
            jump = _jump(body, below, layer)
            out.boundaries.append((f"{below.id}/{layer.id}", "layer", m, y[0], y[1], y[3], y[3] + jump))
            if jump:
                y = (y[0], y[1], y[2] + jump, y[3] + jump, *y[4:])
            else:
                _carry_entropy(view, views[below.id])
    # F's end density (design §A1.5, rhs.residual): one material for every end point, the bottom layer's, so F stays
    # continuous in x where the end switches layer. P1R-G2-C-11 is accepted under that convention (directing ruling R1,
    # 10-13): where the bottom material refuses the end state of a trial that stopped above the bottom layer, the trial
    # is a wall naming that material, and its reached state records the layer the pass ended in (reporting only).
    # Reading the ended layer's view instead (707aa7a4; as a domain-refusal fallback in 785868db) made F jump at the
    # switch: +30–90 % net instructions on Mars 1978–1989 and the cost line at 8/12
    got = views[layers[0].id].state(y[1], y[2], None)
    if isinstance(got, st.Stop):
        stop = _at(got, y, m)
        if out.entered and out.entered[-1] != layers[0].id and stop.state is not None:
            stop = dataclasses.replace(stop, state={**stop.state, "end_layer": out.entered[-1]})
        return stop
    out.m, out.y, out.rho_end, out.dtdp_end = m, y, got[0], got[1]
    out.F = rhs.residual(m, y[0], got[0], rs)
    return out


def _comp(layer) -> dict:
    v = getattr(layer.composition, "value", None) if layer.composition is not None else None
    return dict(v) if v is not None else {}


def _param(layer, name):
    v = (layer.params or {}).get(name)
    return getattr(v, "value", v)


def _density_factor(body, layer, on_me, x):
    """The mantle density factor k this layer's view carries, or None: the closure root when k is the closure axis
    (crust step 3 Part B), else a numeric `params.density_factor` (crust step 5 note 3: the forward member of an
    inversion body carries the declared answer's k as a number; before this it was silently not read)."""
    if on_me and body.closure.name == DENSITY_FACTOR:
        return float(x)
    v = _param(layer, DENSITY_FACTOR)
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def registry_for(body, options, loaded=None):
    """Switch-over §1: the registry for this solve, None when the switch is off or no layer names a record file, or a
    Refusal for a registry-level STOP. `loaded` is a registry (or its LoadStop) the caller loaded once and owns (r2 on
    note 4: one load per run); without it the solve loads its own. Never a module-level cache (A6)."""
    if options.materials == "legacy":
        return None
    files = [f for f in mr.MATERIALS_DIR.glob("*.yaml") if f.name not in mr.NOT_RECORDS]
    if options.silicate_records:                    # silicate registration §4: the silicate routes read records too
        names = {f.stem for f in files} | set(SILICATE_ROUTES)
    else:                                           # a record that requires the switch is not a record name off it
        names = {f.stem for f in files if not _file_requires_switch(f)}
    if not any(l.material in names for l in body.layers):
        return None
    if loaded is None:                              # review 2 SP-M-06: only the records this body can read
        only = {l.material for l in body.layers if l.material in names and l.material not in SILICATE_ROUTES}
        if options.silicate_records:
            only |= {r for r in SILICATE_ROUTES.values() if r is not None} | set(SILICATE_SWITCHED_RECORDS)
        decl = options.silicate_records and any(l.material == "silicate_decl" for l in body.layers)
        reg = mr.load(only=None if decl else only)  # silicate_decl matches a key across every assemblage record
    else:
        reg = loaded
    if isinstance(reg, mr.LoadStop):
        return refusals.make("input.material_registry", f"{body.name}.materials", load_stop=reg.id,
                             detail=result.plain(dict(reg.evidence)))
    return reg


#: Silicate record registration §4: the layer materials the switch `silicate_records` routes to assemblage records,
#: each with its line. One Option gates all of them together (the map line, the composition-key match, and the
#: `record_composition` lift, which only an assemblage record takes); `silicate_basal_const` is not routed yet (its
#: record, Q6, is built with the basal step) and stays legacy under both settings.
SILICATE_ROUTES = MappingProxyType({
    "silicate": "silicate_slb_default_bse",        # Q-P2 (a) / Q2: no declared composition → default_bse
    "silicate_decl": None,                         # by composition key (material_assemblage.composition_key)
})
#: The basal record's id (silicate registration §4 route 3, Q6): with the switch on its layer is built after the loop,
#: over the next layer outward. Whether a record is read at all with the switch off is the record's own
#: `requires_switch` field (68 on the Q6 proposal), read by `_view_for`.
SILICATE_SWITCHED_RECORDS = ("silicate_basal_const", "silicate_crust_const")   # the crust: record-route §1 (a1)
#: the layer params the basal record reads (the record_params lift, for this record only; registration §4)
BASAL_PARAMS = ("density", "thickness_km")
#: §4's named legacy line: Dante's porosity fit axis (Q5) keeps legacy silicate until the porosity modifier record.
SILICATE_LEGACY_AXES = ("initial_porosity",)


def _assemblage_view(body, layer, rid, p_stop, registry, density_factor=1.0, k_axis=False, table_only=False):
    """(AssemblageView, None) or (None, why) for record `rid` (silicate registration §3; 68 S1–S3), at mantle density
    factor `density_factor` (crust record-route §1 (a2); the default 1.0 takes no branch).

    Light-grid formal step 2: a record naming its read gives a ReadView carrying the record's hand-over (option (a):
    the read is the SLB side of the 136 → 1.5·p_dataset fade). Item 3 B4k (plan note 3 §1): the ReadView takes k as
    its `density_factor` (k on its ρ only); k as the closure axis is rebuilt per trial by `fresh`. `table_only` builds the
    record's table view even when it names a read: the source a basal layer or a crust card reads (§1.3 (c), (f))."""
    from solver import material_assemblage as ma
    got = registry.get(rid)
    if got is None or isinstance(got, mr.LoadStop):
        return None, ("record_unavailable", (rid, got if got is not None else mr.LoadStop(
            "material.assemblage_table", MappingProxyType({"file": f"{rid}.yaml", "why": "no such record"}))))
    table = registry.tables[rid]
    if table["boundaries"]["status"] == "pending" and not registry.development:    # 68 S3
        return None, ("record_boundaries_pending", f"the assemblage record {rid!r} has its phase boundaries pending "
                                                   "(registration §3.3); it is read only in development")
    from solver.from_v1 import thaw
    ho = None                                     # §3.4, note 7: the hand-over above p_dataset, where its record loads
    hid = got["assemblage"].get("handover")
    hrec = registry.get(hid) if hid else None
    if hrec is not None and not isinstance(hrec, mr.LoadStop) and rid in registry.tables.get(hid, {}).get("blocks", {}):
        ho = ma.HandOver(thaw(hrec), registry.tables[hid], rid, 1.5 * float(got["assemblage"]["p_dataset"]))
    rd_decl = None if table_only else got["assemblage"].get("read")
    if rd_decl is not None:                             # read-view registration §1: the record names its smooth read
        try:                                            # (after the pending guard, 68 B3 on C1)
            read = rv.load(rd_decl["files"], rd_decl["stamp"], REPO_ROOT, registry=registry)   # the solve's own (11-21)
        except rv.ReadUnavailable as e:                 # never a silent fallback to the table (A7)
            return None, ("read_unavailable", (rid, e.reason, e.detail))
        if got["assemblage"].get("melt_variant") is None:       # item 3 note 14 §3.1: a read never serves solid silently
            return None, ("read_unavailable", (rid, "melt_variant_missing", "a record naming a read declares its melt "
                                                                            "variant"))
        ho, why = _deep_rock(rid, got["assemblage"]["read"], registry)      # board 2-99: the read's own record above p_dataset
        if why is not None:
            return None, why
        pd_ = got["assemblage"].get("p_dataset")          # no usable hand-over: the read refuses above it (r2 H1)
        return rv.ReadView(read, p_stop, rid, rd_decl["stamp"], handover=ho,
                           p_dataset=None if pd_ is None else float(pd_), record=thaw(got),
                           # item 3 B4 (note 2 §7): the read block's declared low-accuracy zones, [P_lo, P_hi] in Pa and
                           # [T_lo, T_hi] in K; served there as read, marked in read_counts' low_accuracy_intervals
                           low_accuracy=[(z["p"][0], z["p"][1], z["t"][0], z["t"][1])
                                         for z in rd_decl.get("low_accuracy_zones", ())],
                           density_factor=density_factor,    # item 3 B4k (plan note 3 §1): k on the view's ρ
                           # item 3 B4 (owner 11-26 «나»): a zone the read does not serve reads this record's table
                           # view at k = 1.0 (as _table_view_of), named in read_counts' fallback_intervals
                           fallback=lambda: _assemblage_view(body, layer, rid, p_stop, registry,
                                                             table_only=True)[0]), None
    floor = getattr(lm.interior.MATERIALS.get(layer.material), "p_floor", 0.0) or 0.0    # legacy's, by name (§3.1)
    from solver import kview                     # crust record-route (a2), amended (ii): the record route builds KView
    return kview.view(thaw(got), table, _layer_t_pot(body, layer), p_stop, floor, ho, density_factor), None


def _deep_rock(rid, read, registry):
    """(DeepRock or None, None), or (None, why): the record a rock read names in `above` (board 2-99). A read that names none has
    none, and refuses above its p_dataset. One that is named but cannot serve this rock refuses the view: never the older record."""
    did = read.get("above")
    if did is None:
        return None, None
    rec = registry.get(did)
    if rec is None or isinstance(rec, mr.LoadStop) or did not in registry.tables or "fit_table" not in rec:
        return None, ("read_unavailable", (rid, "above_unavailable", f"its read names {did!r} above the dataset top, which is not a "
                                                                     "loaded fit_table record"))
    row = next((f for f in rec["fit_table"]["factors"] if f["rock"] == rid), None)
    if row is None or row["read_stamp"] != read["stamp"]:
        return None, ("read_unavailable", (rid, "above_unavailable", f"{did} holds no factor for it" if row is None else
                                           f"{did}'s factor for it was taken on another read ({row['read_stamp'][:12]})"))
    from solver.from_v1 import thaw
    return dr.DeepRock(thaw(rec), registry.tables[did], rid), None


def _silicate_route(body, layer, on_me, p_stop, registry, x=None):
    """Silicate registration §4 with the switch on: the assemblage view of a silicate layer, (None, why), or None for
    a layer the routes leave to legacy (Dante's porosity axis; any other material). The mantle density factor k
    (crust record-route §1 (a2)) is the view's own field: the closure value `x` when k is this layer's closure axis
    (`_views` passes closure.lo before the closure, `_views_at` rebuilds each trial fresh), else a numeric
    `params.density_factor`, else 1.0."""
    if layer.material not in SILICATE_ROUTES:
        return None
    if on_me and body.closure.name in SILICATE_LEGACY_AXES:
        return None
    if layer.material == "silicate" and layer.composition is not None:
        return None                                 # not routed: legacy refuses it first, as when switched off (68 NB)
    if on_me and body.closure.name != DENSITY_FACTOR:   # an assemblage view fits k only: refuse as legacy does (68 B1)
        if layer.material == "silicate_decl":
            return None, ("closure_axis", "silicate_decl has no fit axis in phase 1")
        return None, ("closure_axis", f"no fit axis {body.closure.name!r} on material {layer.material!r}")
    k = _density_factor(body, layer, on_me, body.closure.lo if (on_me and x is None) else x)   # crust record-route (a2)
    k = 1.0 if k is None else k
    k_axis = on_me and body.closure.name == DENSITY_FACTOR        # B4k: unused by a read view (fresh rebuilds it)
    if layer.material == "silicate":
        return _assemblage_view(body, layer, SILICATE_ROUTES["silicate"], p_stop, registry, k, k_axis)
    from solver import silicate_source as ss       # layers S2 (106041ab): the match and the build request moved there
    c = layer.composition
    rid, why = ss.resolve(_comp(layer), registry, source_kind=c.extra.get("source_kind") if c is not None else None,
                          grade=c.grade if c is not None else None, requested_by=f"{body.name}.{layer.id}")
    if rid is None:
        return None, why
    return _assemblage_view(body, layer, rid, p_stop, registry, k, k_axis)


def _record_view(body, layer, on_me, p_stop, registry, x=None):
    """(view, None), (None, why), or None when the registry holds no record for this layer (legacy resolves it)."""
    rid = layer.material                                      # switch-over step 2: fe_prem reads fe_prem
    got = registry.get(rid)
    if got is None:
        return None
    if isinstance(got, mr.LoadStop):                          # never a fallback to legacy (impl note 1 §6)
        return None, ("record_unavailable", (rid, got))
    forms = {ph["eos"]["form"] for ph in got["phases"]}
    if "alloy_mix" in forms:                                  # iron-alloy record registration §1.3–§1.4, note 2 §5
        return _alloy_view(body, layer, on_me, p_stop, rid, got, x)
    if on_me:
        return None, ("closure_axis", f"the record {rid!r} has no fit axis {body.closure.name!r}")
    if "layer_density" in forms:                              # built only by the basal and crust routes
        return None, ("record_context", f"the record {rid!r} reads a neighbouring layer's view; it is built by the "
                                        "silicate basal route or the record-route crust card only")
    if forms & (set(mr.CONTEXT_FORMS) - {"layer_density", "assemblage"}):   # review 2 R-M-02: every context form
        return None, ("record_context", f"the record {rid!r} is a context record (form {sorted(forms)}): it is read "
                                        "only through the record that names it (the hand-over: an assemblage record "
                                        "above its p_dataset), never as a layer's own material")
    if got["kind"] == "assemblage":                           # a layer naming an assemblage record directly
        if layer.params:
            return None, ("record_params", f"layer {layer.id!r} declares {sorted(layer.params)} on the record "
                                           f"{rid!r}, which reads none of them")
        if layer.composition is not None:                     # review 2 R-S-03: as the silicate_decl route matches it
            from solver import material_assemblage as ma
            try:
                key = ma.composition_key(_comp(layer))
            except (KeyError, TypeError, ValueError, ZeroDivisionError) as e:
                return None, ("record_composition", f"layer {layer.id!r} declares a composition with no CFMASNa "
                                                    f"reduction on the record {rid!r}: {e!r}")
            if key != got["composition_key"]:
                return None, ("record_composition", f"layer {layer.id!r} declares composition key {key} on the record "
                                                    f"{rid!r}, built for composition key {got['composition_key']}")
        return _assemblage_view(body, layer, rid, p_stop, registry)
    if layer.composition is not None:                          # G4-C-01's class on the record path (r2, p1review)
        return None, ("record_composition", f"layer {layer.id!r} declares a composition on the record {rid!r}, "
                                            "which takes none (records with compositions: c8's silicate registration)")
    params = layer.params or {}
    if params:                                                 # a record reads no layer params (68 N69: any key, e.g.
        return None, ("record_params", f"layer {layer.id!r} declares {sorted(params)} on the record {rid!r}, which "
                                       "reads none of them")     # the basal path's density, not porosity only)
    from solver.from_v1 import thaw
    return mv.RecordView(thaw(got), _layer_t_pot(body, layer), p_stop), None


def _alloy_mix():
    from solver import alloy_mix
    return alloy_mix


#: the alloy_mix record's one fit axis (iron-alloy record registration §1.3: S only, as the retired legacy core)
ALLOY_FIT_AXIS = "S"


def _alloy_view(body, layer, on_me, p_stop, rid, rec, x=None):
    """An alloy_mix record's core view (iron-alloy record registration §1.3–§1.4; post-freeze note 2 §5): the layer's
    declared mass fractions, with S the closure value when the closure acts on this layer, converted and built by
    solver/alloy_mix.py through material_view.alloy_view. Refused by name: a composition closure on another component
    (closure_axis), no composition, a component the record does not take or a light sum outside [0, 1)
    (record_composition), and layer params (the record reads none)."""
    if on_me and body.closure.name != ALLOY_FIT_AXIS:
        return None, ("closure_axis", f"the record {rid!r} fits {ALLOY_FIT_AXIS} only, not {body.closure.name!r}")
    if layer.params:
        return None, ("record_params", f"layer {layer.id!r} declares {sorted(layer.params)} on the record {rid!r}, "
                                       "which reads none of them")
    if layer.composition is None:
        return None, ("record_composition", f"layer {layer.id!r} names the alloy record {rid!r} with no composition")
    comp = _comp(layer)
    weights = {k: v for k, v in comp.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}
    markers = sorted(set(comp) - set(weights) - ({ALLOY_FIT_AXIS} if on_me else set()))
    if markers:                                               # a marker (fit) with no closure on it: never a silent 0
        return None, ("record_composition", f"layer {layer.id!r} on the record {rid!r}: {markers} carry no number "
                                            "and are not the closure axis")
    if on_me:
        weights[ALLOY_FIT_AXIS] = float(x)
    from solver.from_v1 import thaw
    try:
        view = mv.alloy_view(thaw(rec), weights, _layer_t_pot(body, layer), p_stop)
    except ValueError as e:                                   # alloy_mix.mole_fractions: unknown component, light sum
        return None, ("record_composition", f"layer {layer.id!r} on the record {rid!r}: {e}")
    return view, None


def _view_for(body, layer, x, p_stop, registry=None, silicate=False):
    """One layer's view; `x` is the closure value when the closure acts on this layer (note 5 item 3a). Returns a view,
    or (None, why) for a material the adapter cannot build. With a registry, a record of the layer's id wins
    (switch-over §1)."""
    t_pot = _layer_t_pot(body, layer)
    on_me = body.closure.kind == "composition" and body.closure.layer == layer.id
    if layer.material not in DENSITY_FACTOR_MATERIALS and (
            (on_me and body.closure.name == DENSITY_FACTOR) or _density_factor(body, layer, False, None) is not None):
        return None, ("density_factor_material", f"layer {layer.id!r} carries a mantle density factor k on material "
                                                 f"{layer.material!r}; k is read on {list(DENSITY_FACTOR_MATERIALS)} "
                                                 "only (the body schema's density_factor.materials; 68 N1 on crust "
                                                 "step 5 note 3)")
    if layer.material == CRUST_CONST:                       # crust step 1 (crust-s1-prereg.frozen.md §1, §3)
        return _crust_view(body, layer, silicate, t_pot, p_stop)
    if registry is not None and silicate:             # silicate registration §4, before every other route
        got = _silicate_route(body, layer, on_me, p_stop, registry, x)
        if got is not None:
            return got
    if registry is not None and (silicate or not _requires_switch(registry, layer.material)):
        got = _record_view(body, layer, on_me, p_stop, registry, x)
        if got is not None:
            return got
    if layer.material == "silicate_decl":                      # note 5 item 3c
        if on_me and body.closure.name != DENSITY_FACTOR:
            return None, ("closure_axis", "silicate_decl has no fit axis in phase 1")
        mat, why = lm.build_silicate_decl(_comp(layer))
        if mat is None:
            return None, ("unknown_material", why)
        k = _density_factor(body, layer, on_me, x)
        if k is not None:                                       # crust step 3 Part B: ρ → k·ρ, dT/dP the base's
            mat = DensityFactor(mat, k)
        return lm.LegacyView("silicate_decl", mat, t_pot, p_stop), None
    if layer.composition is not None:                          # P1R-G4-C-01: only the two builders read one
        return None, ("composition_not_consumed",
                      f"layer '{layer.id}' declares a composition on material {layer.material!r}, which the phase-1 "
                      "adapter builds without one; use silicate_decl (silicate), or a "
                      "material record that takes a composition")
    if layer.material == lm.BASAL_CONST:                       # r2 S10 B1: the basal layer's thermal base
        rho = _param(layer, "density")
        if rho is None:
            return None, ("unknown_material", "silicate_basal_const needs params.density")
        decl = next((l for l in body.layers if l.material == "silicate_decl"), None)
        base = lm.interior.MATERIALS["silicate"]
        if decl is not None:                                    # the old run built it inside the `_mantle` swap
            base, why = lm.build_silicate_decl(_comp(decl))
            if base is None:
                return None, ("unknown_material", why)
        return lm.LegacyView(lm.BASAL_CONST, BasalBaseGradient(float(rho), base=base), t_pot,     # crust step 3 Part A
                             p_stop), None
    if on_me and body.closure.name == "initial_porosity":      # note 5 item 3d (Dante)
        mat = lm.interior.MATERIALS.get(layer.material)
        if mat is None or layer.material in lm.NOT_PORTED or lm._has_water(mat):
            return None, ("unknown_material", "not in the phase-1 adapter")
        cap = _param(layer, "porosity_p_cap")
        return lm.LegacyView(layer.material, mat, t_pot, p_stop, phi0=float(x),
                             p_cap=None if cap is None else float(cap)), None
    k = _density_factor(body, layer, on_me, x)
    if k is not None:                                          # crust step 3 Part B (Venus's plain silicate mantle);
        mat = lm.interior.MATERIALS.get(layer.material)        # a numeric k as well (crust step 5 note 3)
        if mat is None or layer.material in lm.NOT_PORTED or lm._has_water(mat):
            return None, ("unknown_material", "not in the phase-1 adapter")
        return lm.LegacyView(layer.material, DensityFactor(mat, k), t_pot, p_stop), None
    if on_me:
        return None, ("closure_axis", f"no fit axis {body.closure.name!r} on material {layer.material!r}")
    v = lm.resolve(layer, t_pot, p_stop)
    return (v, None) if v is not None else (None, ("unknown_material", "not in the phase-1 adapter"))


#: The crust card (crust step 1, rewrite/layers/crust-s1-prereg.frozen.md §1): ρ is the layer's declared density, every
#: other property the next layer inward's legacy material at the same (P, T). It lives here, not in legacy_materials.py:
#: that module is in the fall sets' read closure (fall_sets.check_stamp), and any edit there STOPs every record load
#: until the sets are rebuilt.
CRUST_CONST = "silicate_crust_const"


class BasalBaseGradient(lm.interior.BasalConstDensity):
    """Crust step 3 Part A (owner 12-03 night «제안대로»; directing's ruling (a)): the basal layer's material on the
    new-solver route — BasalConstDensity (ρ the declared constant, everything else the base's) with (dT/dP)_ad the base's at
    the same (P, T), at the base's own ρ, not the base's γ and K_T read at the layer's ρ, which BasalConstDensity's
    forwarding gives. It lives here, not in engine/interior.py: interior.py is in all three fall sets' read closure, and an
    edit there STOPs every record load (the class of step 1's note-1 item 1). The old engine route (interior.py's own
    `basal_mat`) keeps the forwarding, a named defect for the post-solver cleanup."""

    def dtdp_adiabat(self, p, t, t_pot=0.0):
        base = self._base
        lo = getattr(base, "shoot_lo", 0.0)                   # LegacyView._at_floor on the base's own floor
        return lm.interior._adiabatic_dtdp(base, p, base.density(lo if (lo and p < lo) else p, t, t_pot), t, t_pot)


#: Crust step 3 Part B: the closure axis on an inversion body that declares a crust and its no-crust x₀.
DENSITY_FACTOR = "density_factor"
#: the materials k is read on (the body schema's `density_factor.materials`); any other refuses by name (68 N1)
DENSITY_FACTOR_MATERIALS = ("silicate_decl", "silicate")


class DensityFactor:
    """Crust step 3 Part B (crust-s3-prereg.frozen.md): a uniform factor k on a legacy mantle material's ρ, the closure axis
    by which the mantle absorbs a crust's mass deficit on an inversion body. dT/dP is untouched: (dT/dP)_ad is the base's
    at the base's own ρ, as BasalBaseGradient reads it. A stand-in, labelled so on the Answer; not an FeO reading."""

    def __init__(self, base, k: float):
        self._base = base
        self.k = float(k)

    def density(self, p, t=0.0, t_pot=0.0):
        return self.k * self._base.density(p, t, t_pot)

    def dtdp_adiabat(self, p, t, t_pot=0.0):
        base = self._base
        lo = getattr(base, "shoot_lo", 0.0)                   # LegacyView._at_floor on the base's own floor
        return lm.interior._adiabatic_dtdp(base, p, base.density(lo if (lo and p < lo) else p, t, t_pot), t, t_pot)

    def __getattr__(self, attr):
        return getattr(self._base, attr)


class CrustConstDensity(BasalBaseGradient):
    """The crust card's material: BasalBaseGradient (ρ constant; dT/dP_ad the base's at the base's own ρ, 68 H1 on the
    step-2 draft, directing 12-03) under the card's own name, so its GrazeMonitor and notes name the crust card, not the
    basal one. The card supplies ρ only."""

    name = CRUST_CONST


def _crust_view(body, layer, silicate, t_pot, p_stop):
    """The crust card's view (crust-s1-prereg.frozen.md §1): ρ the layer's declared density, every other property the
    legacy material of the next layer inward, by position (not the basal branch's first silicate_decl anywhere). With
    silicate_records on, the record card is built by `_views` after its inward neighbour (`_crust_record_view`, crust
    record-route §1 (a1)); a single-layer call cannot see that neighbour and refuses by name."""
    if silicate:
        return None, ("record_context", f"layer {layer.id!r} reads {CRUST_CONST!r}; with silicate_records on its record "
                                        "card is built after the next layer inward, by the solve's view build")
    if layer.composition is not None:                          # P1R-G4-C-01's class: the card reads no composition
        return None, ("composition_not_consumed", f"layer '{layer.id}' declares a composition on material "
                                                  f"{layer.material!r}, which reads none (its ρ is declared)")
    rho = _param(layer, "density")
    if rho is None:
        return None, ("unknown_material", f"{CRUST_CONST} needs params.density")
    ids = [l.id for l in body.layers]
    i = ids.index(layer.id)
    below = body.layers[i - 1] if i > 0 else None
    base = None
    if below is not None and below.material == "silicate_decl":
        base, why = lm.build_silicate_decl(_comp(below))
        if base is None:
            return None, ("unknown_material", why)
    elif below is not None and below.material in lm.interior.MATERIALS and below.composition is None:
        base = lm.interior.MATERIALS[below.material]
    if base is None or lm._has_water(base):
        what = ("there is no layer below" if below is None else f"layer {below.id!r} ({below.material!r}) has none"
                if base is None else f"layer {below.id!r} ({below.material!r}) is water-family")
        return None, ("crust_base", f"layer {layer.id!r} reads {CRUST_CONST!r}, whose thermal gradient comes from "
                                    f"the next layer inward's legacy material; {what}")
    return lm.LegacyView(CRUST_CONST, CrustConstDensity(float(rho), base=base), t_pot, p_stop), None


def _crust_record_view(body, layer, views, registry, p_stop):
    """(CrustView, None) or (None, why): the crust record over the next layer inward's assemblage view (crust record-route
    registration §1 (a1), D2-b). body.layers runs from the centre outward, so the next layer inward is the previous
    entry; a missing one, or one that is not an assemblage view (with or without k), refuses `crust_base` as on legacy."""
    from solver import crust_view as cv
    from solver import material_assemblage as ma
    from solver.from_v1 import thaw
    if layer.composition is not None:                          # P1R-G4-C-01's class: the card reads no composition
        return None, ("composition_not_consumed", f"layer '{layer.id}' declares a composition on material "
                                                  f"{layer.material!r}, which reads none (its ρ is declared)")
    extra = sorted(k for k in (layer.params or {}) if k != "density")
    if extra:
        return None, ("record_params", f"layer {layer.id!r} declares {extra} on the record {layer.material!r}, which "
                                       "reads only ['density']")
    rho = _param(layer, "density")
    if rho is None:
        return None, ("unknown_material", f"{CRUST_CONST} needs params.density")
    rec = registry.get(layer.material)
    if rec is None or isinstance(rec, mr.LoadStop):
        return None, ("record_unavailable", (layer.material, rec if rec is not None else mr.LoadStop(
            "material.kind_rule", MappingProxyType({"file": f"{layer.material}.yaml", "why": "no such record"}))))
    src = rec["phases"][0]["thermal"].get("from_layer")
    if src != "underlying_layer":                              # N16: the crust reads inward, never the layer above
        return None, ("crust_record_from_layer", f"the record {layer.material!r} takes dT/dP from_layer {src!r}; the "
                                                 "crust card reads the next layer inward (underlying_layer)")
    ids = [l.id for l in body.layers]
    i = ids.index(layer.id)
    below = views.get(ids[i - 1]) if i > 0 else None
    over_table = None
    if rv.is_read_view(below):                    # light-grid formal step 2 (f): over the record's table view (k = 1.0)
        below, why = _table_view_of(body, ids[i - 1], below, registry)
        if below is None:
            return None, why
        over_table = below.material_id
    if not isinstance(below, ma.AssemblageView):
        what = "there is no layer below" if i == 0 else f"layer {ids[i - 1]!r} is {type(below).__name__}"
        return None, ("crust_base", f"layer {layer.id!r} reads {CRUST_CONST!r}, whose thermal gradient comes from the "
                                    f"next layer inward's assemblage view on the record route; {what}")
    crv = cv.CrustView(thaw(rec), float(rho), below, _layer_t_pot(body, layer), p_stop)
    if over_table is not None:
        crv.over_table_view = over_table          # named in the Answer: crust_over_table_view
    return crv, None


def _p_stop(body) -> float:
    top = lm.interior.MATERIALS.get(body.layers[-1].material)
    return (getattr(top, "p_floor", 0.0) or 0.0) if top is not None else 0.0


def _basal_view(body, layer, views, registry):
    """(BasalView, None) or (None, why): the basal record over the next layer outward (silicate registration Q6).
    body.layers runs from the centre outward (D-A2-2: core first), so the next layer outward is the next entry; a
    missing one, or one that is not an assemblage view, refuses by name (§7.4a)."""
    from solver import material_assemblage as ma
    from solver.from_v1 import thaw
    if body.closure.kind == "composition" and body.closure.layer == layer.id:
        return None, ("closure_axis", f"no fit axis {body.closure.name!r} on material {layer.material!r}")
    rec = registry.get(layer.material)
    if rec is None or isinstance(rec, mr.LoadStop):
        return None, ("record_unavailable", (layer.material, rec if rec is not None else mr.LoadStop(
            "material.kind_rule", MappingProxyType({"file": f"{layer.material}.yaml", "why": "no such record"}))))
    extra = sorted(k for k in (layer.params or {}) if k not in BASAL_PARAMS)
    if extra:
        return None, ("record_params", f"layer {layer.id!r} declares {extra} on the record {layer.material!r}, which "
                                       f"reads only {list(BASAL_PARAMS)}")
    rho = _param(layer, "density")
    if rho is None:
        return None, ("unknown_material", "silicate_basal_const needs params.density")
    ids = [l.id for l in body.layers]
    i = ids.index(layer.id)
    above = views.get(ids[i + 1]) if i + 1 < len(ids) else None
    over_table = None
    if rv.is_read_view(above):                    # light-grid formal step 2 (c): over the record's table view (k = 1.0)
        above, why = _table_view_of(body, ids[i + 1], above, registry)
        if above is None:
            return None, why
        over_table = above.material_id
    if not isinstance(above, ma.AssemblageView):
        return None, ("basal_without_assemblage", f"layer {layer.id!r} reads {layer.material!r}, whose dT/dP comes "
                                                  "from the overlying layer's assemblage record, and the layer above "
                                                  f"is {type(above).__name__ if above is not None else 'absent'}")
    bv = ma.BasalView(thaw(rec), float(rho), above, _layer_t_pot(body, layer), above.p_stop)
    if over_table is not None:
        bv.over_table_view = over_table           # named in the Answer: basal_over_table_view
    return bv, None


def _table_view_of(body, layer_id, read_view, registry):
    """(view, None) or (None, why): the table view of the record a ReadView serves, for the layer `layer_id`, at
    k = 1.0 (light-grid formal step 2, §1.3 (c) and (f)): what a basal layer or a crust card reads in its place."""
    layer = next(l for l in body.layers if l.id == layer_id)
    return _assemblage_view(body, layer, read_view.material_id, read_view.p_stop, registry, table_only=True)


def _file_requires_switch(path) -> bool:
    """A record file declaring `requires_switch` (read before any load, so registry_for stays None for a body whose
    only record-named layers need the switch; test_switchover's «a body naming no record loads no registry»).
    Review 2 SP-S-05: read from the file's top-level `requires_switch:` line, not a YAML parse of the whole record
    (registry_for runs on every _solve, and the parse of 9 records was ~4 % of a solve). A line this scan misses only
    makes the body load the registry, whose own read of the field (_requires_switch) still gates the record."""
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if line.startswith("requires_switch:"):
                    return line.split(":", 1)[1].split("#", 1)[0].strip().strip("'\"") == "silicate_records"
    except OSError:
        return False                                # a broken file is the registry load's to name, not this check's
    return False


def _requires_switch(registry, rid) -> bool:
    """A record that declares `requires_switch: silicate_records` is read only with that Option on (68)."""
    rec = registry.get(rid)
    return isinstance(rec, Mapping) and rec.get("requires_switch") == "silicate_records"


#: the keys of a record's assemblage block that no solve reads for a value: texts that go into notes (disclosures, dataset,
#: floor_band, dtdp.band_origin), what the load checks read (b3, pins, dtdp.band_floor, dtdp.refused_count), what only a test or
#: nothing reads (transition_check, frozen_classes, dtdp.sidecar). Every other key, one nobody thought of included, is in the x₀ stamp
STAMP_LEAVES_OUT = MappingProxyType({"": ("b3", "dataset", "disclosures", "floor_band", "frozen_classes", "pins", "transition_check"),
                                     "dtdp": ("band_floor", "band_origin", "refused_count", "sidecar")})


def _assemblage_stamp(asm, served) -> str:
    """sha256 of the canonical JSON of the block's value keys (board 2-49). `served`: the view reads the block's named read; a
    table view does not, so `read` is left out of its stamp."""
    import hashlib
    import json
    kept = {k: v for k, v in result.plain(asm).items() if k not in STAMP_LEAVES_OUT[""] and (served or k != "read")}
    if isinstance(kept.get("dtdp"), dict):
        kept["dtdp"] = {k: v for k, v in kept["dtdp"].items() if k not in STAMP_LEAVES_OUT["dtdp"]}
    return hashlib.sha256(json.dumps(kept, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def views_stamp(views) -> dict:
    """The record-family views' identity, {layer id: stamp} (crust record-route §1.1, note 1 B; one function for the
    `crust_x0 --route records` block and the solve's entry guard, r2 R2/R3): an assemblage record is «id@its table
    sha256», with «+values@» and the hash of the block's other value keys (_assemblage_stamp: melt variant, dataset top, the
    grades served, …) and «+handover id@its table sha256» when the view holds one; any other record view is «id@sha256 of the
    record's canonical JSON» (as _material_bytes hashes it). A view that serves the record's named read adds «+read@»
    and the read's stamp, the hash of its files (loader, grid, options): the table's hash is the same on both reads, so
    without it an x₀ solved on one read passed on the other (board 2-49).
    The crust card is left out: solve (i) has no crust.
    Legacy views carry no record and are left out (solver-code drift is G6's --check)."""
    import hashlib
    import json
    out = {}
    for lid in sorted(views):
        v = views[lid]
        rec = getattr(v, "record", None)
        if rec is None or getattr(v, "material_id", None) == CRUST_CONST:
            continue
        asm = rec.get("assemblage") if hasattr(rec, "get") else None
        if asm is not None:
            stamp = f"{rec['id']}@{asm['sha256']}+values@{_assemblage_stamp(asm, rv.is_read_view(v))}"
        else:
            canon = json.dumps(result.plain(rec), sort_keys=True, separators=(",", ":")).encode()
            stamp = f"{rec['id']}@{hashlib.sha256(canon).hexdigest()}"
        ho = getattr(v, "handover", None)
        if ho is not None:
            if "fit_table" in ho.record:           # board 2-99: its factors stand in the record, its table's sha256 too
                canon = json.dumps(result.plain(ho.record), sort_keys=True, separators=(",", ":")).encode()
                stamp += f"+{ho.record['id']}@{hashlib.sha256(canon).hexdigest()}"
            else:
                stamp += f"+{ho.record['id']}@{ho.record['handover_table']['sha256']}"
        if rv.is_read_view(v):                     # 2-49: the same table read another way gives another x₀
            stamp += f"+read@{v.stamp}"
        out[lid] = stamp
    return out


def _x0_route_guard(body, options, views):
    """The record-route x₀ guard at solve entry, before the closure (crust record-route D1-a, §1.1 as amended by note 1
    B): on a crust-k closure, the route from_v1 loaded the x₀ block for must be this solve's route (no marker counts as
    legacy), and on the record route the block must be there (the marker holds its view stamp) and its stamp must equal
    the loaded views'. A Refusal or None. Zero solves. `_x0_guard` also says which case refused; `_solve` switches on it
    (§1.2 = R-mid, note 4)."""
    return _x0_guard(body, options, views)[1]


def _x0_guard(body, options, views):
    """(case, Refusal) or (None, None); case is «route» (never recomputed), «missing» or «stale» (R-mid recomputes these
    in ordinary mode, crust_x0_mid)."""
    if body.closure.kind != "composition" or body.closure.name != DENSITY_FACTOR:
        return None, None
    layer = next(l for l in body.layers if l.id == body.closure.layer)
    d = (layer.params or {}).get(DENSITY_FACTOR)
    extra = dict(getattr(d, "extra", None) or {})
    route = extra.get("x0_route", "legacy")
    where = f"{body.name}.layers.{layer.id}"
    if (route == "records") != bool(options.silicate_records):
        return "route", refusals.make(
            "input.cross_field", where, rule="crust_x0_route",
            detail=f"the crust x₀ block was loaded for the {route} route and this solve runs the "
                   f"{'records' if options.silicate_records else 'legacy'} route; load the body with the matching "
                   "from_v1 silicate_records (crust record-route D1-a)")
    if route == "records" and "x0_views" not in extra:
        return "missing", refusals.make(
            "input.cross_field", where, rule="crust_x0_route",
            detail="the body has no crust_inversion_x0_records block with a view stamp, and this solve is strict "
                   "(x0_strict, or the gate); print it with `python -m solver.crust_x0 --route records` (D1-a, note 4)")
    if route == "records":
        want, got = dict(extra.get("x0_views") or {}), views_stamp(views)
        if want != got:
            return "stale", refusals.make(
                "input.cross_field", where, rule="crust_x0_stale",
                detail=f"the record-route x₀ block was computed on views {want}; this solve loads {got}; reprint it "
                       "with `python -m solver.crust_x0 --route records` (§1.1)")
    return None, None


def _view_refusal(body, l, fail):
    """The Refusal for a layer whose view failed: fail = (typed kind, detail); only the kind is read."""
    kind_, detail = fail
    where = f"{body.name}.layers.{l.id}"
    if kind_ == "record_unavailable":
        rid, stop = detail
        return refusals.make("input.material_record_unavailable", where, layer_id=l.id, material_id=rid,
                             load_stop=stop.id, detail=result.plain(dict(stop.evidence)))
    if kind_ == "read_unavailable":                    # read-view registration §1, A7: material.read_unavailable
        rid, why, det = detail
        return refusals.make("input.material_read_unavailable", where, layer_id=l.id, material_id=rid, reason=why,
                             detail=det)
    if kind_ == "unknown_material":
        return refusals.make("input.unknown_material", where, layer_id=l.id, material=l.material)
    if kind_ == "no_table_for_composition":          # layers S2 §2.1: the detail carries the build request third
        key, built, req = detail
        return refusals.make("input.no_table_for_composition", where, layer_id=l.id, composition_key=key,
                             built_keys=built, request=result.plain(req))
    return refusals.make("input.cross_field", where, rule=kind_, detail=detail)


def _views(body, x=None, registry=None, silicate=False):
    out = {}
    p_stop = _p_stop(body)
    deferred = []                                    # silicate Q6: the basal record reads the view above it
    for l in body.layers:
        if silicate and registry is not None and l.material in SILICATE_SWITCHED_RECORDS:
            deferred.append(l)
            continue
        on_closure = body.closure.kind == "composition" and body.closure.layer == l.id
        v, fail = _view_for(body, l, body.closure.lo if (on_closure and x is None) else x, p_stop, registry, silicate)
        if v is None:
            return _view_refusal(body, l, fail)
        out[l.id] = v
    for l in deferred:                               # in layer order: the basal over the next layer out, the crust over in
        if l.material == CRUST_CONST:
            v, fail = _crust_record_view(body, l, out, registry, p_stop)
        else:
            v, fail = _basal_view(body, l, out, registry)
        if v is None:
            return _view_refusal(body, l, fail)
        out[l.id] = v
    return {l.id: out[l.id] for l in body.layers}


def _held_x0(body, core):
    """Crust step 3 Part B's x₀ on the Answer note: the value the core holds. Read on the axis the crust marker names
    when it names one (the record route's marker carries `x0_axis`); else the core's declared S when it is a number (the
    composition axis: an alloy_mix record's S, iron-alloy record A3 (the legacy core retired, Mars to the record); not keyed on the material's
    name); else the core's extent (Venus: boundary_mass)."""
    mantle = next(l for l in body.layers if l.id == body.closure.layer)
    axis = dict(getattr((mantle.params or {}).get(DENSITY_FACTOR), "extra", None) or {}).get("x0_axis")
    if axis:
        held = next((l for l in body.layers if l.id == axis.get("layer")), None)
        if held is not None and axis.get("kind") == "composition":
            return _comp(held).get(axis.get("name"))
        if held is not None:
            return getattr(held.extent, "value", None)
    s_ = _comp(core).get("S")
    return s_ if isinstance(s_, (int, float)) and not isinstance(s_, bool) else getattr(core.extent, "value", None)


def _views_at(body, views, x):
    """The views for trial x: only the closure's own layer is rebuilt (composition closure).
    - An assemblage view (the record route; its one fit axis is the density factor k, crust record-route §1 (a2)) is
      rebuilt as `view.fresh(density_factor=x)`: a pristine view of its own record, table, T_pot and hand-over, so a
      trial never carries another trial's per-view state (r2 H9/H10) and keeps the route it was built on.
    - An alloy_mix record's view (iron-alloy record §1.3: S is its one fit axis) is rebuilt by `_alloy_view` from its
      own record at x, so a trial keeps the record route it was built on.
    - Any other view rebuilds through the legacy path (no registry, no silicate switch): no other record route takes a
      fit axis — `_record_view` and `_silicate_route` refuse one (68 on aa48d1bf).
    The assemblage branch comes before the fixture hook, so a record-family view never reaches `at` with x (r2 H3).
    A basal or crust view over the rebuilt layer is rebuilt over the new view, as its own type (68; §1 (a1))."""
    if body.closure.kind != "composition":
        return views
    from solver import kview
    from solver import material_assemblage as ma
    layer = next(l for l in body.layers if l.id == body.closure.layer)
    old = views.get(layer.id)
    if isinstance(old, ma.AssemblageView):
        if body.closure.name != DENSITY_FACTOR or not isinstance(old, kview.KView):
            raise RuntimeError(f"closure layer {layer.id!r}: an assemblage view fits only density_factor, on a KView "
                               f"(got axis {body.closure.name!r} on {type(old).__name__}); _silicate_route builds KView")
        v = old.fresh(density_factor=float(x))
    elif rv.is_read_view(old):                       # item 3 B4k: a ReadView's one fit axis is k, rebuilt pristine
        if body.closure.name != DENSITY_FACTOR:
            raise RuntimeError(f"closure layer {layer.id!r}: a read view fits only density_factor (got axis "
                               f"{body.closure.name!r})")
        v = old.fresh(density_factor=float(x))
    elif isinstance(old, _alloy_mix().AlloyMixView):
        v, why = _alloy_view(body, layer, True, old.p_stop, old.record["id"], old.record, x)
        if v is None:
            raise RuntimeError(f"closure layer view failed at trial {x!r} after it built at lo: {why}")
    elif hasattr(old, "at"):                         # a fixture view that knows its own x-dependence
        return {**views, layer.id: old.at(x)}
    else:
        v, why = _view_for(body, layer, x, _p_stop(body))
        if v is None:
            raise RuntimeError(f"closure layer view failed at trial {x!r} after it built at lo: {why}")
    out = {**views, layer.id: v}
    for lid, bv in views.items():
        if isinstance(bv, ma.BasalView) and bv.overlying is old:
            out[lid] = type(bv)(bv.record, bv.density_declared, v, bv.t_pot, bv.p_stop)
    return out


def _name_searched(body, views, names: set):
    """Board 2-102: the name of the searched layer's material in these views joins `names`, the set an F keeps as
    `F.searched` (closure.searched_names). A closure that looks for no composition names nothing."""
    if body.closure.kind == "composition":
        name = getattr(views.get(body.closure.layer), "material_id", None)
        if name is not None:
            names.add(name)


def _state(y, m):
    return {"m": m, "r": y[0], "P": y[1], "T": y[3]} if y else None


def _at(stop, y, m):
    """The stop with the pass's reached state (phase-1 note 13 §3: the last accepted node), unless it has one."""
    return stop if stop.state is not None else dataclasses.replace(stop, state=_state(y, m))


def _hung(stop) -> str:
    """Board 2-87: the words a refusal's text ends with when the pass stopped because the argument it hangs on stands still."""
    return "" if stop.stands is None else f"; reached in {'P' if stop.stands == 1 else 'T'}, which the shortest step no longer moves"


def _refused_text(stop) -> str:
    """The reason a refused read gave, in its own words."""
    rec = stop.record
    said = rec.get("why") if isinstance(rec, dict) else getattr(rec, "why", None) or getattr(rec, "message_old", None)
    return str(said or rec or stop.kind)


def _to_refusal(stop: st.Stop, where: str, x, kind: str, pass_kind: str, scan=None):
    common = {"x": x, "closure_kind": kind, "pass_kind": pass_kind}
    if stop.state is not None:                         # phase-1 note 13 §3: the last accepted node
        common["state"] = stop.state
    if scan is not None:                               # no_solved: the scan in the evidence (§A1.5)
        common["scan"] = scan
    rec = stop.record
    if stop.kind == "reference_column":                # bulk water D2 (c): before the unwrap, so no inner stop takes a layer's name
        return refusals.make("solve.reference_column", where, **{k: rec[k] for k in (
            "layer_id", "p_floor", "p", "t", "inner", "why")}, **common)
    if stop.kind == "refused" and isinstance(rec, st.Stop):
        stop, rec = rec, rec.record
    if stop.kind in ("tjump_refused", "tjump_no_band"):     # reg-coexistence note 6
        return refusals.make("solve.tjump_refused", where, curve=rec.get("curve"), m=rec.get("m"),
                             why=rec.get("why", "the hook returned no finite band (an engine bug made visible)"),
                             **common)
    if stop.kind == "tjump_not_cleared":
        return refusals.make("solve.tjump_not_cleared", where, **{k: rec.get(k) for k in (
            "curve", "m", "P", "T", "P_m", "band_pa", "g", "reason")}, **common)
    if stop.kind == "tjump_in_conductive_T":
        return refusals.make("solve.tjump_in_conductive_T", where, curve=rec["curve"], m=rec["m"], P=rec["P"],
                             T=rec["T"], **common)
    if stop.kind == "read_refusal":                   # read-view registration §1, §4.4
        cnt = common.get("state") or {}
        return refusals.make("solve.read_refusal", where, material_id=rec.get("material_id"), p=rec.get("p"),
                             t=rec.get("t"), kind=rec.get("kind"),
                             why=rec.get("why") if stop.stands is None else f"{rec.get('why')}{_hung(stop)}",
                             read_retried=dict(cnt.get("read_retried", {})),
                             curve_end_steps=list(cnt.get("curve_end_steps", [])),
                             pinned_reads=cnt.get("pinned_reads", 0), pinned_continued=cnt.get("pinned_continued", 0),
                             **common)
    if type(rec).__name__ == "RecordRefusal":            # switch-over §2: a phase-2 record view refuses by its id
        return refusals.make("solve.material_record", where, material_id=rec.material_id, p=rec.p, t=rec.t,
                             refusal=rec.refusal, why=rec.why + _hung(stop), **common)
    if stop.kind == "melting_not_in_phase2":
        return refusals.make("solve.melting_not_in_phase2", where, material_id=rec["material_id"],
                             boundary=rec["boundary"], p=rec["p"], t=rec["t"], **common)
    if isinstance(rec, lm.MaterialRefusal):
        # G2-R-03: the axis the engine named; `bound` is the reached value on that axis (the engine does not hand
        # over its limit, which stays in message_old), and `bound_kind` says so
        t_axis = rec.axis == "T"
        if rec.axis == "none":                             # 68 H1: the engine's ValueError channel, no edge named
            bk = "engine_value_error"
        elif t_axis:
            bk = "reached_t_below_floor" if rec.too_cold else "reached_t_above_ceiling"
        else:
            bk = "reached_p_outside_table"
        return refusals.make("solve.material_domain", where, material_id=rec.material_id, axis=rec.axis,
                             bound=rec.t if t_axis else rec.p, bound_kind=bk,
                             source="engine/eos.py (097a8aa3)", message_old=rec.message_old + _hung(stop), t=rec.t, gap=rec.kind,
                             **common)
    if stop.kind in ("coexist_crossed", "coexist_reentered", "coexist_unfinished"):    # coexistence note 4 S6
        fields = {k: rec.get(k) for k in refusals.REGISTRY[f"solve.{stop.kind}"].fields if k in rec}
        if stop.kind == "coexist_unfinished":
            fields.setdefault("reason", rec.get("reason", "the segment's curve ended before its exit"))
        return refusals.make(f"solve.{stop.kind}", where, **fields, **common)
    if stop.kind == "coexist_side_read":
        return refusals.make("solve.coexist_unfinished", where, curve=rec.get("curve", "?"), m=x, P=rec.get("p"),
                             T=rec.get("t"), reason=f"a side read refused ({rec.get('field')}, {rec.get('reason', '')})",
                             **common)
    if stop.kind in ("seam_side_undefined", "seam_side_unreached"):     # light-grid formal step 3 §4
        return refusals.make(f"solve.{stop.kind}", where, event_name=rec["event"], m=rec["x"], nudges=rec["nudges"],
                             **({"g": rec["g"]} if stop.kind == "seam_side_unreached" else {}),
                             **({"new_side": rec["new_side"]} if "new_side" in rec else {}),   # step 3 note 4: jump only
                             **common)
    if stop.kind == "chatter":
        return refusals.make("solve.event_chatter", where, event_name=rec["event"], count=rec["count"],
                             cap_name=rec["cap_name"], cap_value=rec["cap_value"], **common)
    if stop.kind == "h_min":
        return refusals.make("solve.unlocated_discontinuity", where, h=rec["h"], h_min=rec["h_min"],
                             m_at=rec["m_at"], err_norm=rec["err_norm"], rejected_in_row=rec["rejected_in_row"],
                             **common)
    if stop.kind == "lid_unconverged":
        return refusals.make("solve.lid_unconverged", where, layer_id=rec["layer_id"], trail=list(rec["trail"]),
                             iters=rec["iters"], tol=rec["tol"], **common)
    if stop.kind == "lid_input":
        if rec["field"] == "surface_temperature_k":
            return refusals.make("input.missing_key", where, key="surface_temperature_k")
        if rec["field"] == "moho_depth":                    # crust step 2 (68 R1 on 61213547): the Moho guard's own bound
            return refusals.make("input.extent_invalid", where, layer_id=rec["layer_id"],
                                 why=f"the crust depth {rec['value']!r} must lie in (0, lid depth {rec['lid_depth']!r}) "
                                     "(crust step 2: the Moho inside the conductive block)")
        return refusals.make("input.extent_invalid", where, layer_id=rec["layer_id"],
                             why=f"conductive layer depth {rec['value']!r} must lie in (0, R) (R-LITHO-6)")
    if stop.kind == "lid_meets_boundary":              # registration-vi post-freeze note (directing (ii) 2026-12-17)
        return refusals.make("solve.lid_meets_boundary", where, layer_id=rec["layer_id"], curve=rec["curve"],
                             p=rec["p"], t=rec["t"], depth_m=rec["depth_m"], got_m=rec["m"], **common)
    if stop.kind == "lid_view_has_no_state":          # 2-38 post-freeze note 1
        return refusals.make("solve.lid_view_has_no_state", where, view=rec["view"], material_id=rec["material_id"],
                             why=rec["why"], **common)
    if stop.kind == "lid_upper_not_solid":            # 2-38: the crust piece of a two-piece block
        return refusals.make("solve.lid_upper_not_solid", where, layer_id=rec["layer_id"], state=rec["state"],
                             p=rec["p"], t=rec["t"], **common)
    if stop.kind == "crust_reaches_core":             # lid registration §2
        return refusals.make("solve.crust_reaches_core", where, **rec, **common)
    if stop.kind == "lid_base_not_reached":
        return refusals.make("solve.layer_order", where, layer_id=rec["layer_id"], rule="depth_from_surface",
                             expected="the lid base reached before the centre end", got_m=rec["m"],
                             got_r=float("nan"), **common)
    if stop.kind == "layer_order":
        return refusals.make("solve.layer_order", where, **rec, **common)
    # phase-1 design note 17 §6: the four stops that raised or misreported
    if stop.kind == "no_residual":
        return refusals.make("solve.non_finite", where, where_kind="residual", value=repr(rec.get("value")), **common)
    if stop.kind == "non_finite":
        return refusals.make("solve.non_finite", where, where_kind="state", value=repr(rec.get("y")), **common)
    if stop.kind == "centre_crossed":
        return refusals.make("solve.layer_order", where, layer_id="(pass)", rule="centre_crossed",
                             expected="r > 0 to the centre end", got_m=rec["m"], got_r=rec["r"], **common)
    if stop.kind == "event_undefined":
        return refusals.make("solve.event_undefined", where, event_name=rec["event"], **common)
    if stop.kind == "max_steps":
        last = rec.get("last_refusal")                 # board 2-87: what the pass was refused by before the steps ran out
        return refusals.no_answer("unconverged", where, budget_name="MAX_STEPS_SOLVE",
                                  budget_value=rec["budget"], last_residual=None, x=x, pass_kind=pass_kind,
                                  **({} if last is None else {"last_refusal": {
                                      "text": _refused_text(last["stop"]), "steps_before_end": last["steps_before_end"]}}))
    # an unmapped stop kind is a bug in this mapping, not a refusal (design A3: exceptions mean bugs only; r2 S7)
    raise RuntimeError(f"unmapped solver stop {stop.kind!r}: {rec!r}")


def centre_dp(rho_end: float, r_end: float) -> float:
    """P(0) − P(r_ε) to leading order: the constant-density centre series (2π/3)·G·ρ_ε²·r_ε², exact for uniform ρ
    and O(r_ε⁴) otherwise; core_pressure adds it, and core_temperature adds (dT/dP)_ε times it (prereg-centre-series)."""
    return 2.0 * math.pi / 3.0 * rhs.G * rho_end ** 2 * r_end ** 2


def centre_left_over(p: PassOut) -> float:
    """What the closure's residual F takes from P at the centre (board 2-73 note 2, the centre term). r³ at the last node is off
    by F·r_scale³, and P there with it, by (4π/3)·G·ρ_ε²·F·r_scale³/r_ε to leading order. Only for an accepted pass that met
    the residual check, and not where the pass ended at the r floor."""
    if p.tol_F is None or p.floor_end:
        return 0.0
    return 4.0 * math.pi / 3.0 * rhs.G * p.rho_end ** 2 * p.F * p.r_scale ** 3 / p.y[0]


def _rock_lid(body, p):
    """(layer id, what the pass did there) of the body's lithosphere, or None: the one conductive layer of role lid."""
    return next(((l.id, p.lids[l.id]) for l in body.layers if _carved(l) and l.id in p.lids), None)


def _lid_thickness_m(body, lid_id, d) -> float:
    """A declared lid prints its declared depth, so its last digit does not move with the solver; where it ends early, and for
    a derived one, the thickness is the one that was built: the rock surface's r minus the base's."""
    if d["source"] == "declared" and d["ended"] is None:
        return next(l for l in body.layers if l.id == lid_id).extent.value
    return d["r_top"] - d["r_base"]


def cold_top_note(r_top, c) -> result.Note:
    """Lid registration, post-freeze note 3: the part of a conductive layer that is colder than its record's first T row."""
    return result.Note("read_at_t_floor", "the coldest part of a conductive layer is read at its record's lowest temperature: "
                       "a substitute of lower grade", {
                           "layer": c["layer"], "from_depth_m": r_top - c["r_from"], "to_depth_m": r_top - c["r_to"],
                           "t_floor_k": c["t_floor_k"], "t_top_k": c["t_top_k"], "substitute": "value at the record's floor",
                           "why": f"the record's table has no rows below {c['t_floor_k']:g} K; the layer's own temperature "
                                  "still sets its thickness and its heat flow",
                           "density_low_by_at_most": c["density_low_by_at_most"]})


def _column_starts(acc) -> list:
    """(layer id, its Start, the pressure of the rock's top, the pressure where the layer below starts) of every reference column
    the accepted pass rests on: a lid's, by the lid's id, and that of a mantle under an ocean without a lid, by its own."""
    return [(i, d["base"], d["p_top"], d["p_base"]) for i, d in acc.lids.items()] + \
        [(i, got, p, p) for i, p, _t, got in acc.starts]


def column_melt_notes(acc, views) -> list:
    """Lid registration, post-freeze note 5: melt that the solve read on a reference column only, where no layer's own notes and
    counts show it, though it sets the temperature the mantle starts at."""
    out = []
    for id_, got, p_top, p_start in _column_starts(acc):
        d = rc.melt(views[id_], got.path, p_start)
        if d is not None:
            out.append(result.Note("melt_on_adiabat", "the adiabat that gives the mantle its first temperature lies above the "
                                   "solidus on part of its way there: melt was read in that temperature", {
                                       "layer": id_, "material": views[id_].material_id, "curve": rc.SOLIDUS, **d,
                                       "p_rock_top": p_top, "p_start": p_start,
                                       "why": "a range at lower pressure than p_rock_top lies on the adiabat's extension above the "
                                              "rock, not in the body; phi_max is the largest melt fraction read (1: the liquid "
                                              "alone)"}))
    return out


def column_read_counts(body, acc, views, x, p_s, options) -> dict:
    """Lid registration, post-freeze note 5: {"columns": {layer id: the light read's counts on its reference column}}, or {} when
    no column of the accepted pass reads one. They stay apart from the counts along the body's own profile."""
    out = {}
    for id_, _got, _p_top, p_start in _column_starts(acc):
        layer = next(l for l in body.layers if l.id == id_)
        d = _column(body, layer, views[id_], x, p_s, options).disclosed(p_start)
        if d is not None:
            out[id_] = d
    return {"columns": out} if out else {}


def lithosphere_note(body, p) -> result.Note:
    """Lid registration §3: one note per Answer, what the lithosphere is and where its thickness comes from, or why the body
    has none."""
    got = _rock_lid(body, p)
    if got is None:
        why = body.no_lid or "the body was built without validate, which decides on the lid"
        if any(_carved(l) for l in body.layers):
            why = "the rock's top is as hot as the mantle's own adiabat there: nothing to conduct through"
        return result.Note("lithosphere", "no conductive lid: the note says why", {"source": "none", "why": why})
    lid_id, d = got
    f = {"source": d["source"], "thickness_m": _lid_thickness_m(body, lid_id, d), "base_boundary": d["base_boundary"],
         "top_boundary": d["top_boundary"]}
    if d["source"] == "declared":
        if d["ended"] is not None:
            f["declared_depth_m"] = next(l for l in body.layers if l.id == lid_id).extent.value
        return result.Note("lithosphere", "the lithosphere is a declared conductive lid", f)
    f.update(d["evidence"])
    if d["capped"]:
        f["limited_by"] = ("the lid reaches the core: conductive throughout, its thickness set by the core and not by the "
                           f"law; {MANTLE_LEFT:.0%} of the mantle's {'volume' if d.get('radius_cap') else 'mass'} is left below it")
        f["law_thickness_m"] = d["law_m"]
    elif d["crust_rules"]:
        f["limited_by"] = f"the crust: the lid's base is {CRUST_ROOM:g} times the crust's depth"
        f["law_thickness_m"] = d["law_m"]
    if "limited_by" in f:                             # the law's rigid part belongs to the law's thickness, not to this one
        f.pop("rigid_m", None)
    if d["under_water"]:
        f["ocean"] = "the flux law is extrapolated to the floor's pressure"
    return result.Note("lithosphere", "the lithosphere is a conductive lid whose thickness is derived from the state at the "
                       "rock's surface; every d/dT_pot includes the lid's own change", f)


def _quantities(body, p: PassOut, sid: str, x, views=None):
    M, R = body.mass, p.R
    prov = result.Provenance("judgment", result.SolverInfo(sid, counters=tuple(sorted(p.counters.items()))),
                             consumed_observations=(("radius",) if body.closure.kind != "R" else ()))

    def q(key, unit, val, where):
        return result.Quantity(key, unit, val, "exact", "direct", where, prov, band_reason=result.BAND_NOT_MEASURED)
    body_w = result.Where("body")
    m_e, (r_e, p_e, tad_e, t_e, i_e, v_pore) = p.m, p.y
    p_c = p_e + (centre_dp(p.rho_end, r_e) + centre_left_over(p))      # constant-density centre series, the closure's left-over
    # stage-A centre-series registration (prereg-centre-series, note 1): the same series for T, T_c = T_ε + (dT/dP)_ε·ΔP
    # with ΔP the p_c term above, at an m_ε end; a pass ended at the r floor keeps T_ε (m there is not small)
    if not p.floor_end and math.isfinite(p.dtdp_end):
        t_e = t_e + p.dtdp_end * (p_c - p_e)
    i_tot = i_e + 0.4 * m_e * r_e ** 2
    has_t = body.surface.t_pot is not None       # no declared T_pot: no temperature path, no T quantities (c8)
    if views is not None and any(getattr(v, "phi0", 0.0) > 0.0 for v in views.values()):
        out_bp = v_pore / (4.0 / 3.0 * math.pi * R ** 3)       # comparator rulings 225888af A7 (Dante); V_p in the state
    else:
        out_bp = None
    out = [q("radius", "m", R, body_w), q("nmoi", "1", i_tot / (M * R * R), body_w),
           q("core_pressure", "Pa", p_c, body_w)]
    if has_t:
        out.append(q("core_temperature", "K", t_e, body_w))
    basal = next((l for l in body.layers if l.role == "basal_layer"), None)
    if basal is not None:                             # note 5 item 3g (R-C100-9/10 as the located layer)
        r_base = next((b[3] for b in p.boundaries if b[0].endswith(f"/{basal.id}")), None)
        r_top = next((b[3] for b in p.boundaries if b[0].startswith(f"{basal.id}/")), None)
        if r_base is not None and r_top is not None:
            out += [q("basal_layer_thickness_solved_km", "km", (r_top - r_base) / 1e3, result.Where("layer", basal.id)),
                    q("core_plus_layer_radius_solved_km", "km", r_top / 1e3, result.Where("layer", basal.id))]
    cmb = body.interface("cmb")
    for name, _k, m_b, r_b, p_b, t_up, t_lo in p.boundaries:
        if cmb is not None and name == cmb.name:
            bw = result.Where("boundary", cmb.name, "upper")
            out += [q("core_radius", "m", r_b, bw), q("cmb_pressure", "Pa", p_b, bw),
                    q("core_mass_fraction", "1", m_b / M, body_w),
                    q("core_radius_fraction", "1", r_b / R, body_w)]        # comparator rulings 225888af A3
            if has_t:
                out.append(q("cmb_temperature", "K", t_up, bw))
    got = _rock_lid(body, p)
    if got is not None:                               # lid registration §3: metres, the note's own float
        out.append(q("lithosphere_thickness", "m", _lid_thickness_m(body, *got), result.Where("layer", got[0])))
    if out_bp is not None:
        out.append(q("bulk_porosity", "1", out_bp, body_w))
    return tuple(out)


def _not_yet(body):
    """(rule, detail) for a declaration phase 1 does not implement, else None (r2 S7 B2/B3). Each is a named
    refusal until its step lands, never a silent misreading."""
    ids = {l.id for l in body.layers}
    for b in body.boundaries:                         # r2 n2 (Mars to the record, item 6): validate orders this, but a
        if b.interface == "moho" and b.lower not in ids:     # Body that skipped it must not reach _moho_lid's next()
            return ("moho_layer_missing", f"boundary '{b.name}' (moho) names lower layer '{b.lower}', which the body "
                                          "does not have")
    for i, l in enumerate(body.layers):
        if l.thermal == "isothermal":
            return ("thermal_isothermal_not_in_phase1",
                    f"layer '{l.id}' declares an isothermal profile; phase 1 integrates adiabatic layers and one "
                    "conductive top lid only")
        if l.extent is not None and l.extent.kind == "thickness_above":
            return ("thickness_above_not_in_phase1",
                    f"layer '{l.id}' is bounded by thickness_above('{l.extent.ref}'); §A1.6's basal fixed point is "
                    "not implemented in phase 1 (A1 impl note 7)")
        if l.thermal == "conductive" and l.role == "crust" and not (
                i > 0 and body.layers[i - 1].role == "lid" and body.layers[i - 1].thermal == "conductive"):
            # crust step 1 (owner 12-02): a lone conductive crust, with no conductive lid directly below, is refused;
            # keyed on the role, whatever the material (directing 12-03 on 68 F3, as crust_on_inversion)
            return ("crust_conductive_without_lid",
                    f"layer '{l.id}' is a conductive role-crust layer ({l.material!r}) with no conductive lid directly "
                    "below it (owner 12-02)")
        if l.thermal == "conductive" and i != len(body.layers) - 1 and not (
                l is _moho_lid(body) or l.role == "lid" and i > 0 and body.layers[i - 1].role == "mantle"
                and bd.family(body.layers[i + 1].role) in ("ocean", "ice")):    # lid registration: a rock lid under water                        # crust step 2: the lid under a crust, found by role
            return ("conductive_not_top", f"layer '{l.id}' is conductive but not the top layer")
        if l.thermal == "conductive" and (l.extent is None or l.extent.kind not in ("depth_from_surface",
                                                                                       "derived_thickness")):
            return ("conductive_extent", f"the conductive top layer '{l.id}' must be bounded by depth_from_surface")
        if l.extent is not None and l.extent.kind == "phase":       # P1R-G4-C-06: accepted at load, no solve branch
            return ("extent_phase_not_in_phase1",
                    f"layer '{l.id}' is bounded by the phase event '{l.extent.ref}'; phase-bounded extents are not "
                    "implemented in phase 1")
    if any(l.thermal == "conductive" for l in body.layers) and body.surface.t_pot is None:
        # phase-1 design note 17 §2b (G1-R-09, closes G4-C-12): R-LITHO-4 anchors the lid's T_ad on T_pot; without it the
        # lid's fixed point targets T_b = 0 and its relative test passes at 0 ≤ 0
        return ("lid_without_t_pot", "a conductive lid is anchored on the potential temperature (R-LITHO-4); this body "
                                     "declares none")
    if body.layers and all(l.thermal == "conductive" for l in body.layers):
        # phase-1 design note 13 §4 (G2-C-04): with no adiabatic layer below the lid, F would be taken at the lid
        # base as if it were the centre
        return ("lid_only_body", "phase 1 integrates the interior below a lid as adiabatic layers; this body declares "
                                 "none")
    if body.closure.kind != "R" and any(l.role == "crust" for l in body.layers) and body.closure.name != DENSITY_FACTOR:
        # crust step 1 (directing 12-02 on r2 H1; keyed on the role, whatever the material, directing 12-03): on an
        # inversion closure a crust's deficit would go to the closure layer (the core), against owner 12-02 (4) «the
        # mantle absorbs»; the mantle closure is crust step 3
        crust = next(l for l in body.layers if l.role == "crust")
        return ("crust_on_inversion",
                f"layer '{crust.id}' has role crust ({crust.material!r}); a crust on a {body.closure.kind} closure needs "
                "its no-crust closure value declared: declare crust_inversion_x0 (solver/crust_x0.py), and the mantle "
                "absorbs the deficit through density_factor (crust step 3, owner 12-02)")
    if body.closure.kind != "R" and any(l.thermal == "conductive" for l in body.layers):
        # P1R-G4-C-08: owner Q3 / R-LITHO-6, as from_v1 refuses it on the v1 path: an inversion keeps no structural lid
        return ("lid_on_inversion",
                f"a conductive lid on a {body.closure.kind} closure is refused through phase 1 (R-LITHO-6, owner Q3): "
                "it would move the inferred core values")
    return None


def _canonical(body) -> dict:
    """The Body as solve_id binds it: only what the solve reads, as plain data with sorted keys and every number a
    float (P1R-G4-SP-01, with LOWs G4-C-15 and G4-R-11). Values, units and bands of the declarations the solve reads
    enter; grades, sources, notes, counter-evidence, the body's name and the fields the solver never reads
    (declarations, solver_flags, later_tools, surface_declared, notes) do not, so a prose edit keeps the id and an
    int/float spelling or a key order cannot move it. One declaration is read, after the solve, by the note on the core's
    state: `core_cmb_temperature`; its value enters where it is declared."""
    def num(x):
        return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else x

    def plain(x):
        if isinstance(x, Mapping):
            return {str(k): plain(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
        if isinstance(x, (list, tuple)):
            return [plain(v) for v in x]
        return num(x)

    def decl(d):
        if d is None:
            return None
        if not isinstance(d, bd.Declared):
            return plain(d)
        return {"value": plain(d.value), "unit": d.unit, "band": plain(d.band), "uncertainty": num(d.uncertainty)}

    sf = body.surface
    t_core = core_crossing.declared_t_cmb(body)
    return {
        **({} if t_core is None else {"core_cmb_temperature": t_core}),
        "surface": {"m": num(sf.m), "p_s": num(sf.p_s), "p_s_source": sf.p_s_source, "t_s": num(sf.t_s),
                    "t_pot": num(sf.t_pot)},
        "radius": decl(body.radius),
        "layers": [{"id": l.id, "role": l.role, "material": l.material, "thermal": l.thermal,
                    "t_declared": num(l.t_declared), "system": l.system,
                    "extent": None if l.extent is None else {"kind": l.extent.kind, "value": num(l.extent.value),
                                                            "ref": l.extent.ref,
                                                            **({} if l.extent.derived is None else {"derived": {
                                                                "source": l.extent.derived.source,
                                                                "age_gyr": num(l.extent.derived.age_gyr),
                                                                "regime": l.extent.derived.regime}})},
                    "composition": decl(l.composition),
                    "params": {k: decl(v) for k, v in sorted(l.params.items())}} for l in body.layers],
        "closure": {"kind": body.closure.kind, "lo": num(body.closure.lo), "hi": num(body.closure.hi),
                    "layer": body.closure.layer, "name": body.closure.name},
        "jumps": {k: decl(v) for k, v in sorted(body.jumps.items())},
    }


def _material_bytes(views) -> bytes:
    """«Material data bytes» of solve_id: the adapter's record of engine modules and data files read
    (`legacy_materials.material_bytes`), plus each layer's view id and material id; a fixture view without a material
    contributes its repr; a record view contributes its record as canonical JSON (switch-over note 4), and the
    hand-over record it reads above p_dataset, when it holds one, the same way (review 2 S-C-01: that record carries
    its own values and its table pin)."""
    import hashlib
    import json
    h = hashlib.sha256(lm.material_bytes())
    for lid in sorted(views):
        v = views[lid]
        h.update(lid.encode())
        if rv.is_read_view(v):                          # 68 B1 on C1: a read view is its record id and its read's stamp,
            h.update(b"read\0" + str(v.material_id).encode() + b"\0" + str(v.stamp).encode())
            # light-grid formal step 2 (r2 H1 on bdae5bcd): and what its answer also reads — the record (p_dataset, the
            # hand-over id, the table pin that a basal layer or crust card over this layer reads: §1.3 (c), (f)) and the
            # hand-over record, in the table branch's form (a fixture ReadView built without a record adds neither)
            if getattr(v, "record", None) is not None:
                h.update(b"record")
                h.update(json.dumps(result.plain(v.record), sort_keys=True, separators=(",", ":")).encode())
            if getattr(v, "handover", None) is not None:
                h.update(b"handover")
                h.update(json.dumps(result.plain(v.handover.record), sort_keys=True, separators=(",", ":")).encode())
            k = getattr(v, "density_factor", 1.0)
            if k != 1.0:                                # item 3 B4k: as the record view's, only ≠ 1.0
                h.update(b"density_factor" + repr(float(k)).encode())
        elif getattr(v, "record", None) is not None:    # a record view: its record, canonical (never a repr: addresses)
            h.update(json.dumps(result.plain(v.record), sort_keys=True, separators=(",", ":")).encode())
            ho = getattr(v, "handover", None)
            if ho is not None:                          # a hand-over without its record is not hashable: fail loudly
                h.update(b"handover")
                h.update(json.dumps(result.plain(ho.record), sort_keys=True, separators=(",", ":")).encode())
            k = getattr(v, "density_factor", 1.0)
            if k != 1.0:                                # crust record-route (a2): only ≠ 1.0, so every k-free id stays
                h.update(b"density_factor" + repr(float(k)).encode())
        elif getattr(v, "mat", None) is None:
            h.update(repr(vars(v)).encode())
    return h.digest()


#: P1R-G2-C-09: declared Options the solve does not read (the closure reads closure.py's constants).
INERT_OPTIONS = ("close_tol", "close_iters", "wall_tol", "wall_shots", "basal_iters", "basal_tol", "band_pass")

SENSITIVE_KEYS = ("core_temperature", "cmb_temperature", "radius")


def _with_sensitivity(body, views, x, opt, acc, qs, supplied=False, ctx=None, registry=None):
    """Note 5 item 3f: one warm solve at T_pot + δ (δ = opt.sensitivity_dt), forward differences d q / d T_pot on
    SENSITIVE_KEYS. Omitted, with a note, when the located-boundary set changes between the two states (r2) or the
    warm solve does not answer."""
    dt = opt.sensitivity_dt
    b2 = _with_t_pot(body, _reference_t_pot(body) + dt)
    v2 = dict(views) if supplied else _views(b2, x, registry, opt.silicate_records)
    if isinstance(v2, result.Refusal):
        return qs, result.Note("sensitivity_not_measured", "the T_pot + δ views could not be built", {"dt": dt})

    kept = {}                                         # SR1: the (a″) probe passes, kept while `keep` is on

    def F2(xx):
        vx = _views_at(b2, v2, xx)
        if isinstance(vx, st.Stop):
            return vx
        _name_searched(b2, vx, F2.searched)
        got = inward(b2, vx, xx, opt, want_graze=False)     # a trial: its graze is never read
        if kept.get("on"):
            kept[xx] = got
        return got if isinstance(got, st.Stop) else got.F

    F2.searched = set()
    # phase-1 note 15 §2: start from the root already found; any refusal or no bracket falls back unchanged
    out = cl.refine(F2, x, b2.closure.lo, b2.closure.hi)
    if out is None:
        span = 1e-2 * abs(x) if x else 1e-3
        lo, hi = max(b2.closure.lo, x - span), min(b2.closure.hi, x + span)
        out = cl.solve_scalar(F2, lo, hi, 5)
    if out.kind != "root":
        out = cl.solve_scalar(F2, b2.closure.lo, b2.closure.hi, opt.n_scan)
    if out.kind != "root":
        return qs, result.Note("sensitivity_not_measured", f"the T_pot + δ solve gave {out.kind}", {"dt": dt})
    x2 = out.roots[0]
    if ctx is not None:
        for t in out.trials:
            ctx.record("sensitivity_" + t.kind, x=t.x, F=t.F, stop=None if t.stop is None else t.stop.kind)
    acc2 = inward(b2, _views_at(b2, v2, x2), x2, opt)
    if isinstance(acc2, st.Stop):
        return qs, result.Note("sensitivity_not_measured", f"the T_pot + δ pass stopped: {acc2.kind}", {"dt": dt})
    # phase-1 design note 13 §2 (G2-C-03): the sensitivity root gets notes 8/12's checks; a failure omits the
    # sensitivity with its reason (the answer stands), a failing probe side keeps it and discloses
    if any(not w.located for w in out.walls):
        return qs, result.Note("sensitivity_not_measured", "the T_pot + δ scan left a wall unlocated",
                               {"dt": dt, "reason": "unlocated_wall"})
    rt2 = None
    if opt.fixed_dr <= 0.0 and x2 in out.detail.get("brackets", {}):
        rt2 = _root_tolerance(x2, acc2, opt, out.detail["brackets"][x2], out.trials)
        if not abs(acc2.F) <= rt2["tol_F"]:
            return qs, result.Note("sensitivity_not_measured", "the T_pot + δ root closed on a jump of F (note 8 (a))",
                                   {"dt": dt, "reason": "closure_discontinuous", "F": acc2.F, "tol_F": rt2["tol_F"]})
        acc2.tol_F = rt2["tol_F"]
    names1, names2 = _crossed_names(acc), _crossed_names(acc2)
    if names1 != names2 or (acc.graze is None) != (acc2.graze is None):
        return qs, result.Note("sensitivity_across_boundary_change", "the located-boundary set differs at T_pot + δ",
                               {"dt": dt, "at": names1, "at_plus": names2})
    q1 = {q.key: q.point for q in qs}
    if (acc.tol_F is None) != (acc2.tol_F is None):     # the centre term is in both of the difference's values or in neither
        acc2.tol_F = None
        q1 = {q.key: q.point for q in _quantities(body, dataclasses.replace(acc, tol_F=None), "", x)}
    q2 = {q.key: q.point for q in _quantities(b2, acc2, "", x2)}
    new = []
    for q in qs:
        if q.key in SENSITIVE_KEYS and q.key in q2 and not (q.key == "radius" and body.closure.kind != "R"):
            new.append(dataclasses.replace(q, sensitivity=(q2[q.key] - q1[q.key]) / dt))
        else:
            new.append(q)
    notes = []
    if rt2 is not None:
        kept["on"] = True
        sides = [_side_check(F2, x2, acc2.F, -1.0, rt2, b2.closure.lo, b2.closure.hi),
                 _side_check(F2, x2, acc2.F, 1.0, rt2, b2.closure.lo, b2.closure.hi)]
        kept["on"] = False
        if not all(sd["ok"] for sd in sides):
            ratios = [sd["deviation"] / sd["allowed"] for sd in sides if sd.get("deviation") is not None]
            notes.append(result.Note(
                "sensitivity_probe_disclosure", "the local probe found F off one line beside the T_pot + δ root "
                "(note 13 §2): the sensitivity stands, disclosed",
                {"dt": dt, "x": x2, "delta": rt2["delta"], "dev_ratio": max(ratios) if ratios else None,
                 "sides": [{k: sd.get(k) for k in ("side", "stop", "deviation", "allowed", "ok")} for sd in sides]}))
        if any(q.sensitivity is not None for q in new):
            notes.append(_sensitivity_resolution(b2, x2, acc2, q2, new, dt, rt2, out.trials, sides, kept))
    return tuple(new), (notes or None)


def _crossed_names(acc) -> list:
    """What a pass crossed, for the T_pot + δ comparison: its boundaries, its events, and the adiabat that a layer under a
    lid, or under an ocean without one (bulk water D2), took its first temperature from. That curve and the layer are one
    adiabat, so its events (surface to the layer's top) and the layer's are one list: a phase line between the two tops is
    crossed at both temperatures and changes nothing, and one that appears on the stretch at T_pot + δ alone moves that
    temperature by its latent heat (board 2-48)."""
    below = {d["below"]: d["base"] for d in acc.lids.values() if d["below"] is not None}
    below.update({s[0]: s[3] for s in acc.starts})
    names = [b[0] for b in acc.boundaries]
    if not below:
        return names + acc.events
    names += [n for id_, n, _m, _y in acc.events_at if id_ not in below]
    for id_, start in below.items():
        names += [f"adiabat:{id_}:{n}" for n in (*getattr(start, "crossed", ()),
                                                 *(e[1] for e in acc.events_at if e[0] == id_))
                  if not n.startswith(SIDE_PREFIX)]
    return names


def _sensitivity_resolution(b2, x2, acc2, q2, new, dt, rt2, trials, sides, kept):
    """SR1 (rewrite/sr1-sensitivity-resolution-registration.frozen.md): the sensitivity's root-placement resolution.
    x_res = max(2·tol_F2/s2, E): the guard's constant, and E, the contiguous extent around x2 of the δ-solve's own
    trials and probes with |F| ≤ tol_F2, sign changes among them included (a lower bound, limited by trial density).
    Per key: dq/dx from the + side's nearer probe pass (else the − side's), Δs_q = |dq/dx|·x_res/δ, reported as
    |Δs_q / s_q|. The fixed-x read is not in scope (§5)."""
    tol, s2 = rt2["tol_F"], rt2["s"]
    guard = 2.0 * tol / s2 if s2 > 0.0 else math.inf
    pts = sorted({(t.x, t.F) for t in trials if t.F is not None}
                 | {(sd[k], sd[f]) for sd in sides for k, f in (("x1", "F1"), ("x2", "F2")) if sd.get(f) is not None}
                 | {(x2, acc2.F)})
    i0 = min(range(len(pts)), key=lambda i: abs(pts[i][0] - x2))
    near = lambda i: abs(pts[i][1]) <= tol
    # the contiguous run of near trials (|F| ≤ tol_F2) around x2; a sign change inside the run is part of it, and a
    # crossing between a near trial and a far one is not extended past the near one (E stays a lower bound)
    lo = hi = i0
    while lo > 0 and near(lo - 1):
        lo -= 1
    while hi < len(pts) - 1 and near(hi + 1):
        hi += 1
    extent = pts[hi][0] - pts[lo][0]
    x_res = max(guard, extent)
    side_used, why = None, []
    qp, xp = None, None
    for sd in sorted(sides, key=lambda d: -d["side"]):      # the + side first (registration §2, r2 N1)
        got = kept.get(sd["x1"])
        if got is None or isinstance(got, st.Stop) or sd["x1"] == x2:
            # a stopped or missing probe pass, or a probe step below x2's resolution (δ rounds to 0 at x2)
            why.append(f"side {sd['side']:+.0f}: " + ("probe at x2" if got is not None and sd["x1"] == x2
                                                      else getattr(got, "kind", "not run")))
            continue
        qp = {q.key: q.point for q in _quantities(b2, got, "", sd["x1"])}
        xp, side_used = sd["x1"], sd["side"]
        break
    per_key = {}
    if qp is not None:
        for q in new:
            if q.sensitivity is not None and q.key in qp and q.key in q2 and q.sensitivity != 0.0:
                dqdx = (qp[q.key] - q2[q.key]) / (xp - x2)
                per_key[q.key] = abs(dqdx * x_res / dt / q.sensitivity)
    return result.Note("sensitivity_resolution", "the printed sensitivity's resolution from where the T_pot + δ root "
                       "lands in F's floor crossing set (SR1); the fixed-x read is not included",
                       {"x_res": x_res, "x_res_from": "trials" if extent > guard else "guard", "per_key": per_key,
                        "probe_side": side_used if side_used is not None else "; ".join(why) or None,
                        "scope": "root placement"})


def _regions(out) -> list:
    """Solved stretches of the scan, split at every refusing trial except an isolated one (A1 impl note 8 rule 2: an
    isolated refusal never splits a solved stretch; G2-C-07)."""
    regs, cur = [], []
    for t in sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x):
        if t.F is None:
            if cur:
                regs.append([cur[0], cur[-1]])
            cur = []
        else:
            cur.append(t.x)
    if cur:
        regs.append([cur[0], cur[-1]])
    return regs


def _straddled_wall(out):
    """G2-R-04: the located wall between two solved neighbours whose F have opposite signs, else None. The root then lies
    inside the refusing stretch, so that wall's refusal is the outcome, not «F does not change sign». A stretch can refuse for
    another reason at each end: the wall named is the one nearer to where the line between the two solved F is zero."""
    order = sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x)
    solved = [t for t in order if t.F is not None]
    for a, b in zip(solved, solved[1:]):
        if a.F * b.F < 0.0 and any(a.x < t.x < b.x and t.F is None for t in order):
            inside = [w for w in out.walls if a.x <= w.x <= b.x]
            if inside:
                zero = a.x - a.F * (b.x - a.x) / (b.F - a.F)
                return min(inside, key=lambda w: (abs(w.x - zero), w.x))
    return None


def _nearest_wall(out, reach_log=None):
    """Directing 10-17: no solved stretch changes sign, but the solved F falls in |F| toward a wall: the root lies past
    that wall, so its refusal names the cause, not «F does not change sign» nor the first scan point.
    prereg-gap-wall §2.2: for each wall, its stretch is the solved trials on its solved side with no refusing trial
    between them and the wall. The trend is read as side_point reads a secant: the stretch's two scan points nearest
    the wall; with fewer, its nearest and farthest solved trials, only when they are at least NARROW·|x| apart (a
    narrower pair's secant sits in F's noise: K8's floor), else no trend. A wall qualifies when |F| falls toward it,
    F does not resume past it with the same sign (a dip is not «past the wall»), and the linear zero d = |a.F|/s from
    the nearest point a lands inside the refusing stretch: |w − a| ≤ d ≤ |e − a|, e the nearest solved trial across
    the wall, else the closure range's end beyond it (no range known: no upper bound). Gap-wall note 2: the lower
    bound is what separates «the root lies past the wall» from «|F| has a minimum inside the stretch» (the
    ClosureRoundTrip wrong-sign control); note 1's drop of it is void. Of the qualifying walls, the one with the smallest |a.F|. None
    when no wall qualifies. A wall failing the reach alone is appended to `reach_log` (W5's named count)."""
    order = sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x)
    refused = [t.x for t in order if t.F is None]
    detail = getattr(out, "detail", None) or {}
    lo, hi = detail.get("lo"), detail.get("hi")
    best = None
    for w in out.walls:
        sgn = 1.0 if w.solved_side > w.x else -1.0
        side = sorted((t for t in order if t.F is not None and (t.x - w.x) * sgn > 0.0
                       and not any(min(t.x, w.x) < r < max(t.x, w.x) for r in refused)),
                      key=lambda t: abs(t.x - w.x))
        scan = [t for t in side if t.kind == "scan"]
        if len(scan) >= 2:
            a, b = scan[0], scan[1]
        elif len(side) >= 2 and abs(side[-1].x - side[0].x) >= cl.NOISE_STOP_MIN_WIDTH * abs(side[0].x):
            a, b = side[0], side[-1]
        else:
            continue
        if abs(a.F) >= abs(b.F):
            continue
        across = next((t for t in sorted((t for t in order if (t.x - w.x) * sgn < 0.0), key=lambda t: abs(t.x - w.x))
                       if t.F is not None), None)
        if across is not None and across.F * a.F > 0.0:
            continue
        s = abs(a.F - b.F) / abs(a.x - b.x)
        d = abs(a.F) / s
        end = across.x if across is not None else (lo if sgn > 0.0 else hi)
        if d < abs(w.x - a.x) or (end is not None and d > abs(end - a.x)):   # note 2: both bounds; no range, no upper
            if reach_log is not None:
                reach_log.append({"wall": w.x, "a": a.x, "d": d, "far_end": end})
            continue
        if best is None or abs(a.F) < best[0]:
            best = (abs(a.F), w)
    return None if best is None else best[1]


#: 2-51: a layer ahead counts as «this dense» at half its density read at the node, for an inside hotter than the node
#: (measured on the shipped iron and silicate: at 4 times the node's T the lowest density is 0.52–0.58 of the read one).
SIDE_MARGIN = 0.5
SIDE_HOTTER = (1.0, 2.0, 4.0)       # the temperatures, as multiples of the node's, a material is asked at
SIDE_P_STEP, SIDE_P_MAX = 1.5, 1e15  # the pressure ladder a material is asked on where it refuses at the node
#: A state within this share of a lid's top mass is at that top: far under the thinnest lid's mass (LID_MIN_M, 1 m of rock
#: is about 3e-7 of an Earth) and far over the rounding of a landed mass.
LID_TOP_REL = 1e-9


def _answers_from(view, p, t):
    """The view's density at the lowest pressure ≥ p of the ladder where it answers at t, or None where it never does.
    p itself is always asked."""
    while True:
        got = view.state(p, t, None)
        if not isinstance(got, st.Stop):
            rho = float(got[0])
            return rho if math.isfinite(rho) and rho > 0.0 else None
        p *= SIDE_P_STEP
        if p > SIDE_P_MAX:
            return None


def _layers_ahead(body, x, m, r):
    """The layers, from the centre, that a pass at (m, r) has not left. A layer is behind once the one below it began. A
    lid's mass is its mantle's (`_carved`), so it is behind once the state lies below the lid's own top: a refused lid pass
    records its block's top, never a state inside it."""
    ahead, n = [], len(body.layers)
    for j, l in enumerate(body.layers):
        ahead.append(l)
        if j + 1 == n:
            break
        if _carved(body.layers[j + 1]):
            top = _top_of(body, j + 1, x, x) if j + 2 < n else ("m", body.mass)
            if top is not None and (m if top[0] == "m" else r) < top[1] * (1.0 - LID_TOP_REL):
                break
        else:
            top = _top_of(body, j, x, x)
            if top is not None and (m if top[0] == "m" else r) <= top[1]:
                break
    return ahead


def _trial_side(body, views, x, stop):
    """2-51: which way the trial radius x is wrong, from the last accepted node (m, r, P, T) of its refused pass:

    - "low" (R too small): the centre pressure is at least P + Gm²/(8πr⁴) however m is spread inside r, and at and above
      it the innermost material answers nowhere (at the node's T, at the T it can have at least, and hotter), though it
      does answer at a lower P.
    - "high" (R too large): m inside r needs a mean density below SIDE_MARGIN times the lowest density of any layer still
      ahead. A layer under another one can be much hotter than the node, so one whose density falls below that margin when
      it is asked hotter (water; no name is used) gives no side, and neither does a conductive layer ahead.
      Each layer ahead is asked at no less than its own potential temperature: a mantle under an ocean or a lid starts on
      its own adiabat, not at the node's T.
    - None: neither, or the pass carries no state.

    No order of densities is assumed. Both say that this radius is no solution; that every smaller (larger) one is none
    either is expected, not proven, so an answer found with them carries both (Note «radius_scan_gap»)."""
    return _side_at(body, views, x, stop) if body.closure.kind == "R" else None


def _finds_k(body) -> bool:
    """Whether the closure looks for the mantle's density factor. By name: the core's sulphur or mass is a composition closure too."""
    return body.closure.name == DENSITY_FACTOR


def _k_side(body, views, k, stop):
    """2-72: which way a refused trial density factor is wrong, from the same test at the declared radius, with the mantle's
    view at k. Too much mass left for the core («low») means a mantle too light, k too small; too little («high»), k too large."""
    at = _views_at(body, views, k)
    return None if isinstance(at, st.Stop) else _side_at(body, at, _radius_of(body, k), stop)


def _side_at(body, views, x, stop):
    """`_trial_side`'s test at the radius x, whatever the closure looks for."""
    s = stop.state
    if not s:
        return None
    m, r, p, t = (s.get(k) for k in ("m", "r", "P", "T"))
    if not all(isinstance(q, (int, float)) and math.isfinite(q) for q in (m, r, p, t)) or min(m, r, p) <= 0.0 or t < 0.0:
        return None
    ahead = _layers_ahead(body, x, m, r)
    #: the lowest T of each layer ahead where it begins, outermost first; a pass refused at a mantle's start still carries
    #: the T of the ocean or lid above it
    temps = [max(t, _layer_t_pot(body, ahead[-1]))]
    for up, low in zip(ahead[:0:-1], ahead[-2::-1]):    # the inner side hotter, as declared
        temps.append(max(temps[-1] + max(0.0, _jump(body, low, up)), _layer_t_pot(body, low)))
    inner = views[body.layers[0].id]
    p_c = p + rhs.G * m * m / (8.0 * math.pi * r ** 4)
    asked = [k * q for q in dict.fromkeys((t, temps[-1])) for k in SIDE_HOTTER]
    if all(_answers_from(inner, p_c, q) is None for q in asked):
        if any(not isinstance(inner.state(q, t_, None), st.Stop) for t_ in asked
               for q in (min(p_c, SIDE_P_MAX) / SIDE_P_STEP ** n for n in range(1, 58)) if q >= 1.0e5):
            return "low"
    if any(l.thermal == "conductive" for l in ahead):
        return None
    need = 3.0 * m / (4.0 * math.pi * r ** 3)
    for n, t in zip(range(len(ahead) - 1, -1, -1), temps):
        rho = _answers_from(views[ahead[n].id], p, t)
        if rho is None or need >= SIDE_MARGIN * rho:
            return None
        if n < len(ahead) - 1:
            hot = [_answers_from(views[ahead[n].id], p, k * t) for k in SIDE_HOTTER[1:]]
            if any(h is not None and h < SIDE_MARGIN * rho for h in hot):
                return None
    return "high"


def _refusal_name(stop, where, x, kind):
    got = _to_refusal(stop, where, x, kind, "scan")
    return got.reason if isinstance(got, result.NoAnswer) else got.id


def _takes_sides(name) -> bool:
    """Whether the refusal id (or NoAnswer reason) carries `scan_sides`; an input refusal does not."""
    e = refusals.NO_ANSWER_REGISTRY.get(name) or refusals.REGISTRY[name]
    return "scan_sides" in e.optional


def _scan_sides(out, side, where, kind):
    """2-51, for a scan without a root: (evidence, the trial it is named by), or (None, None). The pair is the first
    refused trial «too large» and its refused neighbour below. When the lowest radius is too large already, or the highest
    still too small, the answer, if any, is outside the range and that end is named instead. 2-60: with no «too large» and a
    «too small» below refusals that give no direction, the pair is the highest «too small» and the next radius; that every
    radius up to it is too small is expected, not proven. The next radius names the refusal, or the «too small» one where
    the next one's id takes no evidence of the scan. With no direction at all: the reason all scan trials share, if any."""
    order = sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x)
    none_solved = all(t.stop is not None for t in order)    # else F at the solved radii gives the direction
    if order and order[0].stop is not None and side(order[0].x, order[0].stop) == "high":
        if not none_solved:
            return None, None
        return {"too_large_from": order[0].x, "end_refusal": _refusal_name(order[0].stop, where, order[0].x, kind)}, None
    for a, b in zip(order, order[1:]):                   # the first «too large» is b, so a is never one itself
        if b.stop is not None and side(b.x, b.stop) == "high":
            if a.stop is None:
                break                                    # a solved stretch below: its walls are the evidence
            shots = sum(g["shots"] for g in out.detail.get("gaps", []) if g["lo"] <= a.x and b.x <= g["hi"])
            return {"lo": a.x, "hi": b.x, "lo_side": side(a.x, a.stop), "hi_side": "high", "shots": shots,
                    "lo_refusal": _refusal_name(a.stop, where, a.x, kind),
                    "hi_refusal": _refusal_name(b.stop, where, b.x, kind)}, a
    if order and none_solved and side(order[-1].x, order[-1].stop) == "low":
        return {"too_small_to": order[-1].x, "end_refusal": _refusal_name(order[-1].stop, where, order[-1].x, kind)}, None
    low = max((i for i, t in enumerate(order) if side(t.x, t.stop) == "low"), default=None) if none_solved else None
    if low is not None:                                  # 2-60: order[low + 1] exists, or the branch above took it
        a, b = order[low], order[low + 1]
        names = [_refusal_name(t.stop, where, t.x, kind) for t in (a, b)]
        turn = next((t for t, n in ((b, names[1]), (a, names[0])) if _takes_sides(n)), None)
        if turn is not None:
            return {"too_small_below": a.x, "next": b.x, "low_refusal": names[0], "next_refusal": names[1]}, turn
    scan = [t for t in order if t.kind == "scan"]
    if len(scan) > 1 and all(t.stop is not None for t in scan):
        ids = {_refusal_name(t.stop, where, t.x, kind) for t in scan}
        if len(ids) == 1:
            return {"one_refusal": ids.pop()}, None
    return None, None


def _k_end(out, side, where, kind):
    """2-72, for a search over the density factor without a root: the end of the range that every verdict points past, or
    None. A solved k is judged by its F (below 0: too small), a refused one by `side`. One verdict for the other way, and
    nothing is said. That every k beyond the end is no solution is not claimed: the text says «if there is one»."""
    order = sorted((t for t in out.trials if t.kind != "isolated"), key=lambda t: t.x)
    says = [side(t.x, t.stop) if t.stop is not None else "low" if t.F < 0.0 else "high" for t in order]
    for end, word, other, key in ((-1, "low", "high", "k_too_small_to"), (0, "high", "low", "k_too_large_from")):
        if order and says[end] == word and other not in says:
            t = order[end]
            return {key: t.x, "end_refusal": None if t.stop is None else _refusal_name(t.stop, where, t.x, kind)}
    return None


def _with_sides(ref, sides):
    """The refusal (or NoAnswer) with `scan_sides` in its evidence and the advice after its text. Unchanged without sides,
    or when its id takes no scan evidence (an input refusal, as for `scan`). Its other evidence was checked when it was made
    and is frozen since, so it is carried over, not made again."""
    if sides is None:
        return ref
    e = refusals.NO_ANSWER_REGISTRY[ref.reason] if isinstance(ref, result.NoAnswer) else refusals.REGISTRY[ref.id]
    if "scan_sides" not in e.optional:
        return ref
    return dataclasses.replace(ref, evidence=dict(ref.evidence, scan_sides=sides), text=f"{ref.text} {refusals.sides_text(sides)}")


def _with_wall_end(ref, ends, out):
    """Board 2-89 §3: a no_bracket refusal also says where the solved radii end and why. `ends`: (x, the wall's own refusal or
    NoAnswer). The wall named is the one whose nearest solved trial has the smallest |F| (a tie: the smaller radius). Text only:
    the id, the evidence and which refusal is chosen (`_nearest_wall`'s frozen bounds) stay. x is the closure's own variable: metres
    only where the closure is the radius (Mars closes on a density factor near 1)."""
    solved = [t for t in out.trials if t.F is not None]
    if not ends or not solved:
        return ref
    x, why = min(ends, key=lambda e: (abs(min(solved, key=lambda t: abs(t.x - e[0])).F), e[0]))
    name = f"no answer, {why.reason}" if isinstance(why, result.NoAnswer) else why.id
    end = f"풀리는 반지름은 {x:.0f} m" if ref.evidence["closure_kind"] == "R" else f"풀리는 닫힘 값은 {x:.6g}"
    return dataclasses.replace(ref, text=f"{ref.text}. {end} 에서 끝난다 — {name}: {why.text}")


def _side_gap_notes(out, where, kind) -> list:
    """2-51: the disclosure of a root found in a gap that only the two refusals' directions opened."""
    at = {t.x: t for t in out.trials}
    return [result.Note("radius_scan_gap", "the scan found no radius that solves; the root lies between two refused radii, "
                        "one judged too small and one too large from the state each pass had reached. The solution is "
                        "expected, not proven, to be the only one", {
                            "lo": g["lo"], "hi": g["hi"], "lo_side": "low", "hi_side": "high",
                            "lo_refusal": _refusal_name(at[g["lo"]].stop, where, g["lo"], kind),
                            "hi_refusal": _refusal_name(at[g["hi"]].stop, where, g["hi"], kind),
                            "shots": g["shots"], "kind_without": g["kind_without"]})
            for g in out.detail.get("gaps", []) if g.get("by") == "side" and g["roots_from_gap"]]


def _gap_trial(out, names=frozenset()):
    """No trial solved: the refusing trial at the narrowest gap whose two sides refused on opposite sides of a range
    (closure GAP_RATIO; the gap shots end there), its lower-x side, so the refusal names the range that closes the
    answer's window and not the first scan point. None without such a pair. `names`: the searched layer's in that search
    (closure.searched_names), so a gap that was shot is one here too."""
    order = sorted((t for t in out.trials if t.kind != "isolated" and t.stop is not None), key=lambda t: t.x)
    pairs = [(b.x - a.x, a) for a, b in zip(order, order[1:]) if cl.opposite_walls(a.stop, b.stop, names)]
    return min(pairs, key=lambda e: e[0])[1] if pairs else None


PROBE_SPAN = 50.0           # phase-1 design notes 8–9: δ = PROBE_SPAN·tol_F/s, so a side's chord s·2δ = 100·tol_F


def _root_tolerance(x, acc, options, bracket, trials) -> dict:
    """Phase-1 design notes 8–10 at the root x, in the closure's own variable (any closure kind).
    tol_F = 3·N_acc·rtol + 2·s·tol_x: 3·N_acc·rtol bounds the accepted pass's integration error in
    F = (r³ − …)/r_s³ with r_s = R (rho_mean is the bulk density at the pass's R, so r ≤ r_s and each accepted step
    moves r³/r_s³ by at most 3·rtol); 2·s·tol_x is Brent's stop bracket times the slope s.
    s is the secant of the points around the root: on each side, inside its solved stretch, the nearest scan point (a
    scan point at x itself is skipped), else the farthest solved trial (note 11). Note 10: a sign-change bracket can be a hair wide (a Brent or wall trial next to
    a scan point), where noise sets its secant and δ collapsed below the noise (Mars member at rtol/10, δ 5.5e-5 m).
    δ = PROBE_SPAN·tol_F/s, capped at an eighth of the scan pair's width."""
    scan = sorted((t.x, t.F) for t in trials if t.kind == "scan" and t.F is not None)
    solved = sorted((t.x, t.F) for t in trials if t.F is not None)
    refused = sorted(t.x for t in trials if t.F is None and t.kind != "isolated")

    def inside(q, sgn):
        """q lies on that side of x inside its solved stretch: no refused trial between q and x (r2 GB1, GB2). Every
        consumer of the solve's trials (the slope's points and each side's reference) goes through it."""
        wall = min((w for w in refused if (w - x) * sgn > 0.0), key=lambda w: abs(w - x), default=None)
        return (q[0] - x) * sgn > 0.0 and (wall is None or abs(q[0] - x) < abs(wall - x))

    def side_point(sgn):
        """Inside that side's solved stretch: the nearest scan point; with none, the farthest solved trial; so the
        secant never rests on a hair-wide pair nor spans a wall."""
        sc = [q for q in scan if inside(q, sgn)]
        if sc:
            return min(sc, key=lambda q: abs(q[0] - x))
        stretch = [q for q in solved if inside(q, sgn)]
        return max(stretch, key=lambda q: abs(q[0] - x)) if stretch else None

    lo_pt, hi_pt = side_point(-1.0), side_point(1.0)
    if lo_pt is None or hi_pt is None:                 # one side has no solved trial: the secant from x to the other
        lo_pt, hi_pt = (lo_pt or (x, acc.F)), (hi_pt or (x, acc.F))
    (xa, fa), (xb, fb) = lo_pt, hi_pt
    s = abs(fb - fa) / abs(xb - xa) if xb != xa else 0.0
    tol_x = 2.0 * 2.2e-16 * abs(x) + 0.5 * cl.CLOSE_TOL * abs(x)
    tol_f = 3.0 * acc.counters.get("accepted", 0) * options.rtol + 2.0 * s * tol_x
    # a probe that leaves the solved stretch (a wall within 2δ) refuses the solve by design (r2 on 55117864 (b))
    cap = 0.125 * abs(xb - xa)
    delta = min(PROBE_SPAN * tol_f / s, cap) if s > 0.0 else cap
    # each side's reference point: the nearest solved trial at least 4δ off the root inside that side's solved
    # stretch (r2 GB2: never beyond a wall); none → the side refuses «no_solved_reference»
    off = [q for q in solved if abs(q[0] - x) >= 4.0 * delta]
    left = [q for q in off if inside(q, -1.0)]
    right = [q for q in off if inside(q, 1.0)]
    far = (left[-1] if left else None, right[0] if right else None)
    return {"tol_F": tol_f, "s": s, "delta": delta, "far": far}


def _side_check(F, x, f_root, side, rt, lo=-math.inf, hi=math.inf) -> dict:
    """Phase-1 design note 9 (a″): one side of the root, both sides always (the rule, not the result, picks them).
    F at x + side·δ and x + side·2δ must lie on one line through F(x*) within 2·tol_F + ½·|F″_side|·δ², F″_side the
    second divided difference over (the side's reference point, x + side·2δ, x*), the reference being the nearest
    solved trial at least 4δ off the root on that side; the chord's slope must have the sign of the secant from x* to
    that point. A side with no solved trial is refused by name (its probes are not anchored). F has a slope change at its root by construction (the m_ε end for F > 0, the
    r-floor event for F < 0; rhs.residual), so a chord never straddles it."""
    d = rt["delta"]
    x1, x2 = x + side * d, x + side * 2.0 * d
    if not (lo <= x2 <= hi):                           # P1R-G2-R-10: a probe off the closure range is not taken
        return {"side": side, "x1": x1, "x2": x2, "F1": None, "F2": None, "stop": "outside_range", "ok": False}
    f1, f2 = cl._value(F, x1), cl._value(F, x2)
    out = {"side": side, "x1": x1, "x2": x2, "F1": None if isinstance(f1, st.Stop) else f1,
           "F2": None if isinstance(f2, st.Stop) else f2,
           "stop": next((z.kind for z in (f1, f2) if isinstance(z, st.Stop)), None)}
    if out["stop"] is not None:
        out["ok"] = False
        return out
    ref = rt["far"][1 if side > 0 else 0]
    if ref is None:
        out.update(ok=False, stop="no_solved_reference")
        return out
    xe, fe = ref
    curv = abs(2.0 * ((fe - f2) / (xe - x2) - (f2 - f_root) / (x2 - x)) / (xe - x))
    out["deviation"] = abs(f1 - 0.5 * (f_root + f2))
    out["allowed"] = 2.0 * rt["tol_F"] + 0.5 * curv * d * d
    secant = (fe - f_root) / (xe - x)
    out["ok"] = out["deviation"] <= out["allowed"] and (f2 - f_root) / (x2 - x) * secant > 0.0
    return out


#: Phase-1 design note 18 (draft): the accepted root failing note 8's residual check is re-closed once with the whole
#: solve at rtol / CLOSURE_RETRY_RTOL_DIV before it is refused (Mars 1773 K at the melt knee, 10-14)
CLOSURE_RETRY_RTOL_DIV = 10.0


#: Owner F12 ruling (owner-direction 82de8c46; solver-wide, switch or no switch: f3463ebe): where the closure F has two
#: roots, the answer is the root continuous with the warm-side T_pot sweep. The sweep steps T_pot up by WARM_STEP_K
#: (the sensitivity step when one is set) until one root is left, at most WARM_STEPS_MAX steps (200 K at 10 K; a declared
#: choice, named in silicate registration post-freeze note 4).
WARM_STEP_K = 10.0
WARM_STEPS_MAX = 20


def warm_continuation(solve_at, t0: float, roots0, step: float, n_max: int = WARM_STEPS_MAX):
    """The root of `roots0` (at T_pot t0) continuous with the warm-side sweep, and the trace.
    `solve_at(t)` gives ("root", x), ("two_roots", (x1, x2, …)) or ("other", id) for the closure at T_pot t.
    Steps t0 + k·step for k = 1 … n_max until one root is left, then walks back, taking at each T_pot the root nearest
    the one chosen at the next warmer T_pot. Returns (root or None, trace, why): None when the sweep meets anything but
    roots before one root is left, or never leaves two roots within n_max steps."""
    trace = [(t0, tuple(roots0))]
    for k in range(1, n_max + 1):
        t = t0 + k * step
        kind, val = solve_at(t)
        if kind == "root":
            trace.append((t, (val,)))
            chosen = val
            for _t, roots in reversed(trace[:-1]):
                chosen = min(roots, key=lambda r: abs(r - chosen))
            return chosen, trace, None
        if kind != "two_roots":
            trace.append((t, ()))
            return None, trace, f"the warm-side sweep met {val} at T_pot {t:g} K before one root was left"
        trace.append((t, tuple(val)))
    return None, trace, f"two roots persist over {n_max} warm steps of {step:g} K"


#: R-mid (68 H1): solve() sets a list here for one call; _solve's recompute appends (the x₀-set body, its Note). A context
#: variable rather than a parameter, so hand-written _solve stand-ins keep their signature (test_closure_root_choice).
_RESOLVED = contextvars.ContextVar("solve_x0_resolved", default=None)


def solve(body, options: context.Options = context.Options(), warm=None, views=None, registry=None):
    """Returns (Outcome, warm). Outcome is result.Answer, result.Refusal or result.NoAnswer.
    `views` (layer id → material view) replaces the adapter's resolution; it exists for physics fixtures only and is
    not reachable from Body, options or the context. `registry`: a loaded material registry the caller owns and
    reuses across solves (switch-over note 5); without it the solve loads its own.
    A closure with two roots is answered by the owner's F12 rule (`_warm_root`)."""
    for lay in body.layers:          # layers S1 §2.4 (design §3, 68 n5): a bulk mantle needs the silicate records
        if lay.composition is not None and "bulk_plan" in lay.composition.extra and not options.silicate_records:
            return refusals.make("input.bulk_needs_silicate_records", "solve", layer_id=lay.id), warm
    resolved = []                    # R-mid: the x₀-set body (and its Note) _solve re-entered with, when it recomputed
    token = _RESOLVED.set(resolved)  # a context variable, so _solve's signature (and its stand-ins') stays as it was
    try:
        out, w = _solve(body, options, warm, views, registry)
    finally:
        _RESOLVED.reset(token)
    if isinstance(out, result.Refusal) and out.id == "solve.two_roots" and views is None \
            and body.surface.t_pot is not None:
        # 68 H1 on 7f78dc2b: the sweep and the half solve run on the body the refusal was computed on, so x₀ stays the
        # declared state's (a placeholder body would recompute solve (i) at every sweep T_pot)
        rb, rnote = resolved[0] if resolved else (body, None)
        ans, x = _warm_root(rb, options, registry, out)
        if isinstance(ans, result.Answer) and rnote is not None:
            ans = dataclasses.replace(ans, notes=tuple(ans.notes) + (rnote,))
        return (ans, x) if isinstance(ans, result.Answer) else (ans, w)   # an Answer's second value is its root (68)
    return out, w


def _warm_root(body, options, registry, refusal):
    """Owner F12 (82de8c46): the root continuous with the warm-side T_pot sweep, solved alone in its half of the scan
    range (split at the two roots' midpoint), with a `closure_root_choice` note naming the other root and the sweep.
    If the sweep cannot decide, or the chosen half does not answer alone, the two_roots refusal stands unchanged.
    Returns (outcome, the half solve's root or None); `solve` hands the root on as its second value (member_of)."""
    roots = tuple(sorted(refusal.evidence["roots"]))
    step = options.sensitivity_dt if options.sensitivity_dt > 0.0 else WARM_STEP_K
    quiet = dataclasses.replace(options, sensitivity_dt=0.0)

    def at(t):
        bt = _with_t_pot(body, t)
        o, x = _solve(bt, quiet, None, None, registry)
        if isinstance(o, result.Answer):
            return "root", x
        if isinstance(o, result.Refusal) and o.id == "solve.two_roots":
            return "two_roots", tuple(sorted(o.evidence["roots"]))
        return "other", getattr(o, "id", None) or getattr(o, "reason", None)
    chosen, trace, why = warm_continuation(at, _reference_t_pot(body), roots, step)
    if chosen is None:                               # the refusal stands as it was: solve.two_roots's evidence fields
        return refusal, None                         # are C1's pinned set (test_node_additive), so the sweep is not added
    lo, hi = body.closure.lo, body.closure.hi
    i = roots.index(chosen)
    half_lo = lo if i == 0 else 0.5 * (roots[i - 1] + roots[i])
    half_hi = hi if i == len(roots) - 1 else 0.5 * (roots[i] + roots[i + 1])
    bh = dataclasses.replace(body, closure=dataclasses.replace(body.closure, lo=half_lo, hi=half_hi))
    ans, x_half = _solve(bh, options, None, None, registry)
    if not isinstance(ans, result.Answer):           # the chosen half does not answer alone: the refusal stands
        return refusal, None
    note = result.Note(
        "closure_root_choice", "the closure has two roots; the answer is the root continuous with the warm-side T_pot "
        "sweep (owner F12, owner-direction 82de8c46), the other root named", {
            "roots": list(roots), "chosen": chosen, "others": [r for r in roots if r != chosen],
            "closure": {"kind": body.closure.kind, "layer": body.closure.layer, "name": body.closure.name,
                        "range": [lo, hi], "solved_in": [half_lo, half_hi]},
            "warm_sweep": [[t, list(r)] for t, r in trace], "step_k": step})
    return phase_zones.Answer(ans.quantities, ans.boundaries, ans.profiles, ans.missing, tuple(ans.notes) + (note,),
                              range=ans.range, zones=getattr(ans, "zones", ()),
                              closure_residual=getattr(ans, "closure_residual", None)), x_half


def _with_first(outcome, first):
    """Note 18: every outcome of a retry other than an Answer carries the first attempt's residual failure (68 B1)."""
    if isinstance(outcome, result.Refusal):
        e = refusals.REGISTRY.get(outcome.id)
        if e is not None and e.solve and "first_attempt" not in outcome.evidence:
            return refusals.make(outcome.id, outcome.where, at=outcome.at, **dict(outcome.evidence), first_attempt=first)
    if isinstance(outcome, result.NoAnswer):
        e = refusals.NO_ANSWER_REGISTRY.get(outcome.reason)      # the registry says which reasons take it (X3)
        if e is not None and "first_attempt" in e.optional and "first_attempt" not in outcome.evidence:
            return refusals.no_answer(outcome.reason, outcome.where, at=outcome.at, **dict(outcome.evidence),
                                      first_attempt=first)
    return outcome


def _band_trap(body, views, acc):
    """s-read post-freeze note 3 §2.4 as note 7 changes it: (the refusal's evidence or None, the notes). Every zone of
    opposite signs on the accepted pass's adiabats is measured (band_walk.crossings), and the departures of the whole body
    are summed. Up to one table T row the body answers, with one `band_departure` note per layer; above it, it refuses with the
    largest zone's read as evidence. Adiabatic reads only (68 B1): the walk's T_ad and a lid's reference column; a conductive
    lid's local-T reads supply ρ only and are never checked. The view stays stateless and marks; this is the one place a mark
    becomes a refusal."""
    columns = {s[0]: s[3].path for s in acc.starts}       # bulk water D2 (e): the reference column to P_floor
    columns.update({k: v["base"].path for k, v in acc.lids.items()})          # a lid's T_ad is its column's, to P_b
    found = []
    for layer, path in [(l, acc.profiles.get(l.id)) for l in body.layers if l.thermal != "conductive"] + \
            [(l, columns[l.id]) for l in body.layers if l.id in columns]:
        view = views.get(layer.id)
        if not path or not getattr(view, "s_read", False):
            continue
        with _quiet_views(view):                     # 68 B2 on e2386b42: the re-reads leave no count, mark or note
            found += [(layer.id, z, n) for z, n in band_walk.crossings(view, [(y[1], y[2]) for _m, y, _k in path])]
    if not found:
        return None, ()
    total, limit = sum(z["departure_k"] for _l, z, _n in found), min(z["row_k"] for _l, z, _n in found)
    if not total <= limit:
        layer_id, _z, n = max(found, key=lambda f: f[1]["departure_k"])
        return {"layer_id": layer_id, "material_id": n.material_id, "p": n.p, "t": n.t, "w": n.w,
                "dtdp_today": n.dtdp_today, "dtdp_s": n.dtdp_s, "departure_k": total, "limit_k": limit}, ()
    return None, tuple(band_departure_note(i, [(z, n) for l, z, n in found if l == i], total, limit)
                       for i in dict.fromkeys(l for l, _z, _n in found))


def band_departure_note(layer_id, got, total, limit) -> result.Note:
    """s-read post-freeze note 7: the zones of one layer where the served adiabat is neither read's, and by how much."""
    return result.Note("band_departure", "the adiabat crosses a switch band where the table's two reads of dT/dP have opposite "
                       "signs: the served temperature is a blend of both, a substitute of lower grade", {
                           "layer": layer_id, "material": got[0][1].material_id,
                           "departure_k": sum(z["departure_k"] for z, _n in got), "body_departure_k": total,
                           "limit_k": limit, "zones": tuple(z for z, _n in got), "substitute": "blend of the two reads",
                           "why": "departure_k is how far the temperature would be from the served one at most, inside the zones, "
                                  "had either read been used alone from each zone's entry"})


class _quiet_views:
    """Saves and restores the read state a view.state call moves (s_counts, cut_counts, _marks, notes), on the view and
    on a basal view's overlying view: _band_trap's re-reads are checks, not reads (68 B2 on e2386b42)."""

    FIELDS = ("s_counts", "cut_counts", "_marks", "notes")

    def __init__(self, view):
        self.views = [x for x in (view, getattr(view, "overlying", None)) if x is not None]

    def __enter__(self):
        self.saved = []
        for v in self.views:
            got = {}
            for f in self.FIELDS:
                x = getattr(v, f, None)
                if isinstance(x, dict):
                    got[f] = {k: (set(y) if isinstance(y, set) else y) for k, y in x.items()}
                elif isinstance(x, list):
                    got[f] = list(x)
            self.saved.append((v, got))
        return self

    def __exit__(self, *exc):
        for v, got in self.saved:
            for f, x in got.items():
                cur = getattr(v, f)
                if isinstance(cur, dict):
                    cur.clear()
                    cur.update(x)
                else:
                    cur[:] = x
        return False


def _solve(body, options, warm, views, registry, _first=None, _id_options=None, _recomputed=False):
    """One closure solve with its own reference columns (bulk water D2 (b)); the solve itself is `_solve_closure`."""
    token = _COLUMNS.set({})
    try:
        return _solve_closure(body, options, warm, views, registry, _first, _id_options, _recomputed)
    finally:
        _COLUMNS.reset(token)


def _solve_closure(body, options, warm, views, registry, _first=None, _id_options=None, _recomputed=False):
    """solve()'s body. `_first` / `_id_options` are note 18's retry: the first attempt's residual-check record, and
    the caller's options, which keep the solve_id the request's. The retry calls _solve, not the module's `solve`, so
    a patched solve never sees it (68 N2). When R-mid recomputes x₀, (the x₀-set body, its Note) go to the list solve()
    set in `_RESOLVED`, for solve()'s two-roots path (68 H1)."""
    registry_arg = registry
    views_arg = views
    context.require_git_tree()                        # P1R-G2-R-07: before any pass, not after the accepted one
    # P1R-G2-C-09: these declared Options enter solve_id but the closure reads its module constants (close_*, wall_*)
    # and nothing reads basal_* or band_pass (A1 impl note 7); a caller setting one would get a new id with an
    # unchanged computation, so a non-default value is refused here as not wired
    inert = [k for k in INERT_OPTIONS if getattr(options, k) != getattr(context.Options(), k)]
    if inert:
        raise NotImplementedError(f"Options {inert} are declared but not wired into the solve (P1R-G2-C-09)")
    where = f"{body.name}.solve"
    nyi = _not_yet(body)                              # r2 S7 B2/B3: refuse by name what phase 1 does not implement
    if nyi is not None:
        return refusals.make("input.cross_field", where, rule=nyi[0], detail=nyi[1]), warm
    supplied = views is not None
    registry = None
    if views is None:
        lm.reset_engine_state()                      # reset before any material is touched (r2 S7)
        registry = registry_for(body, options, registry_arg)   # switch-over §1; note 5: the caller's load, reused
        if isinstance(registry, result.Refusal):
            return registry, warm
        views = _views(body, registry=registry, silicate=options.silicate_records)
    else:
        views = dict(views)
    if isinstance(views, result.Refusal):
        return views, warm
    case, stale = _x0_guard(body, options, views)    # crust record-route D1-a: before the closure, zero solves
    if stale is not None:
        from solver import crust_x0_mid as xm
        if case == "route" or _recomputed or xm.strict(options):
            return stale, warm
        got = xm.recompute(body, views_stamp(views), case)   # R-mid (note 4): ordinary mode recomputes x₀
        if isinstance(got, result.Refusal):
            return got, warm
        x0, stamp, note = got                         # the x₀-set body is solved from the top, so solve_id hashes it
        xb = xm.with_x0(body, x0, stamp)
        got_list = _RESOLVED.get()
        if got_list is not None:                      # solve()'s two-roots path continues on this body (68 H1)
            got_list.append((xb, note))
        out, w = _solve(xb, options, warm, views_arg, registry_arg, _first, _id_options, _recomputed=True)
        if isinstance(out, result.Answer):
            out = dataclasses.replace(out, notes=tuple(out.notes) + (note,))
        return out, w
    start = surface_start(body, views[body.layers[-1].id])     # design note 10: a declared p_s at which water boils,
    if isinstance(start, result.Refusal):                        # or an undeclared surface above T_c, refuses
        return start, warm
    for l in body.layers:                             # switch-over note 3: no ungraded declared value ships
        v = views.get(l.id)
        if hasattr(v, "record") and mr.has_user_declared(v.record):
            return refusals.make("input.declared_grade_not_wired", f"{body.name}.layers.{l.id}", layer_id=l.id,
                                 material_id=v.material_id), warm
    ctx = context.build(options, views, warm,
                        reset_legacy=any(isinstance(v, lm.LegacyView) for v in views.values()))
    kind = body.closure.kind

    views_all = views                                 # F keeps the unbound views: the probes run after `views` is bound to x*

    def F(x):
        vx = _views_at(body, views_all, x)
        if isinstance(vx, st.Stop):
            return vx
        _name_searched(body, vx, F.searched)
        got = inward(body, vx, x, options, want_graze=False)   # a trial: its graze is never read
        if isinstance(got, st.Stop):
            return got
        return got.F if got.F is not None else st.Stop("no_residual", {"x": x, "value": None})   # value named (68)

    F.searched = set()                                # board 2-102: the searched layer's names, one material to the closure
    seen: dict = {}                                   # 2-51: asked only where no radius solves

    def side(x, stop):
        if x not in seen:
            seen[x] = (_k_side if _finds_k(body) else _trial_side)(body, views_all, x, stop)
            ctx.record("trial_side", x=x, side=seen[x])
        return seen[x]

    out = cl.solve_scalar(F, body.closure.lo, body.closure.hi, options.n_scan, side=side if kind == "R" else None)
    for t in out.trials:                              # design §A1.5: passes tagged scan / wall / brent
        ctx.record(t.kind, x=t.x, F=t.F, stop=None if t.stop is None else t.stop.kind)
    for e in out.detail.get("noise_stops", []):       # prereg-k8-stop: every firing, its s_loc/s0 and «named»
        ctx.record("noise_stop", **e)
    for g in out.detail.get("gaps", []):              # prereg-gap-wall §1.2: every shot gap and what it changed
        ctx.record("gap_shots", **g)
    unlocated = [w for w in out.walls if not w.located]
    if out.kind in ("no_bracket", "no_solved") and unlocated:
        # note 2 item 8: a wall whose position WALL_SHOTS could not fix leaves the search incomplete
        return refusals.no_answer("unconverged", where, budget_name="WALL_SHOTS", budget_value=cl.WALL_SHOTS,
                                  last_residual=None, x=unlocated[0].x, pass_kind="wall"), warm
    if out.kind == "root":
        x = out.roots[0]
        for v in views.values():                      # count only the accepted pass's fallbacks (M1)
            if hasattr(v, "surface_fallbacks"):
                v.surface_fallbacks = 0
        views = _views_at(body, views, x)
        acc = inward(body, views, x, options)
        ctx.record("accepted", x=x, F=getattr(acc, "F", None), stop=getattr(acc, "kind", None))
        if not isinstance(acc, st.Stop):
            missing = [l.id for l in body.layers if l.id not in acc.entered]
            if missing:
                # r2 (note 3): at x* every declared layer must have been entered; a residual of 0 reached with a
                # layer never entered is a structurally wrong answer, refused by name
                lyr = missing[-1]
                return refusals.make("solve.layer_order", where, layer_id=lyr, rule="entered",
                                     expected="every declared layer entered at the root", got_m=acc.m,
                                     got_r=acc.y[0], x=x, closure_kind=kind, pass_kind="accepted"), x
        acc_fb = sum(getattr(v, "surface_fallbacks", 0) for v in views.values())
        if not isinstance(acc, st.Stop):
            acc.counters["surface_rho0_fallbacks"] = acc_fb
        if isinstance(acc, st.Stop):
            return _to_refusal(acc, where, x, kind, "accepted"), x
        guard = options.fixed_dr <= 0.0 and x in out.detail.get("brackets", {})   # a fixed grid has no rtol
        if guard:
            bracket = out.detail["brackets"][x]
            rt = _root_tolerance(x, acc, options, bracket, out.trials)
            tol_f = rt["tol_F"]
            if not abs(acc.F) <= tol_f:                  # note 8 (a): the root closed on a jump of F
                here = {"x": x, "F_root": acc.F, "tol_F": tol_f, "n_acc": acc.counters.get("accepted", 0),
                        "rtol": options.rtol, "bracket": bracket["final"]}
                if _first is None:
                    # note 18: where F's slope is below its per-pass noise (Mars's melt knee: ~5e-7 per m of R against
                    # ~1e-7 with tails to 8e-7 at rtol 1e-10) Brent can close on a noise sign change; the residual check
                    # catches it, and the solve is re-closed once at rtol/10 before it refuses
                    got, w = _solve(body, dataclasses.replace(options, rtol=options.rtol / CLOSURE_RETRY_RTOL_DIV),
                                    warm, views_arg, registry_arg, _first=here, _id_options=options)
                    return _with_first(got, here), w
                return refusals.make("solve.closure_discontinuous", where, x=x, closure_kind=kind,
                                     state=_state(acc.y, acc.m),     # note 13 §3: the node where F was taken
                                     pass_kind="accepted", check="residual", F_root=acc.F, tol_F=tol_f,
                                     n_acc=here["n_acc"], rtol=options.rtol,
                                     bracket=bracket["final"], probes=None, first_attempt=_first), x
            acc.tol_F = tol_f
        trap, crossed = _band_trap(body, views, acc)     # s-read note 3 §2.4, note 7: before the Answer is built (68 B2)
        if trap is not None:
            return refusals.make("solve.frozen_band_trapped", where, x=x, closure_kind=kind, pass_kind="accepted",
                                 **trap), x
        notes = _side_gap_notes(out, where, kind)
        for lid_, p_f, t_up, got in acc.starts:          # bulk water D2: judged on the accepted pass only
            if got.t < t_up:                             # R-IJ-3: the inner side is the hotter one
                return refusals.make("solve.start_below_upper", where, layer_id=lid_, t_start=got.t, t_upper=t_up,
                                     p_floor=p_f, x=x, closure_kind=kind, pass_kind="accepted"), x
            if got.inside is not None:                   # D2 (b′)
                lyr = next(l for l in body.layers if l.id == lid_)
                left = _column(body, lyr, views[lid_], x, start[0], options).unreleased(got)
                notes.append(result.Note("start_inside_coexistence", "the layer's top lies inside a coexistence segment "
                                         "of its own adiabat: it starts on the segment's far side, too cold by the "
                                         "latent heat not yet released there", {
                                             "layer": lid_, "curve": got.inside["curve"], "p_floor": p_f, "t_start": got.t,
                                             "t_curve": got.inside["t_curve"], "too_cold_by_k": left}))
        notes += [cold_top_note(d["r_top"], c) for d in acc.lids.values() for c in d["cold_top"]]
        notes += crossed
        notes += column_melt_notes(acc, views)
        for lid_, d in acc.lids.items():                 # the same rule where a lid's base lies inside a segment
            if d["base"].inside is not None and d["ended"] is None:
                lyr = next(l for l in body.layers if l.id == lid_)
                left = _column(body, lyr, views[lid_], x, start[0], options).unreleased(d["base"])
                ins = d["base"].inside
                notes.append(result.Note("start_inside_coexistence", "the lid's base lies inside a coexistence segment of "
                                         "the adiabat: the layer below starts on the segment's far side, too cold by the "
                                         "latent heat not yet released there", {
                                             "layer": lid_, "curve": ins["curve"], "p_floor": ins["p_floor"],
                                             "t_start": d["base"].t, "t_curve": ins["t_curve"], "too_cold_by_k": left}))
        if body.closure.name == DENSITY_FACTOR:         # crust step 3 Part B: the Answer's three duties
            core = body.layers[0]
            notes.append(result.Note("crust_mantle_absorbs", "a crust on an inversion body: the core keeps the body's "
                                     "no-crust closure value x0 (core values are the no-crust inference, not re-inferred); "
                                     "the mantle absorbs the crust's deficit through k, a stand-in (a uniform mantle "
                                     "density factor, not an FeO reading)", {"x0": _held_x0(body, core), "k": x,
                                                                             "layer": body.closure.layer}))
        if _first is not None:                          # note 18: the retry is disclosed on the Answer it gave
            notes.append(result.Note("closure_retried", "the first closure failed note 8's residual check, so the solve "
                                     f"was re-closed once at rtol/{CLOSURE_RETRY_RTOL_DIV:g}",
                                     {"first_attempt": _first, "rtol": options.rtol,
                                      "F_root": acc.F if guard else None, "tol_F": tol_f if guard else None,
                                      "n_acc": acc.counters.get("accepted", 0)}))
        if not guard and options.fixed_dr <= 0.0:       # r2 on 55117864 (a): never skipped silently
            notes.append(result.Note("closure_guard_skipped", "the root has no sign-change bracket (a solved point with "
                                     "F = 0), so phase-1 design notes 8–9's residual and probe checks did not run",
                                     {"x": x}))
        if acc.floor_end:
            notes.append(result.Note("centre_closed_at_floor", "the accepted pass ended at the r floor, not at m_ε",
                                     {"m_end_over_M": acc.m / body.mass, "r_floor_over_r_scale": options.r_floor_frac}))
        if acc.graze is not None:
            g = acc.graze
            notes.append(result.Note("graze", "an onset curve is grazed", {"curve": g.curve, "material": g.material,
                                                                         "p": g.p, "g": g.g}))
        if acc.lid_ended is not None:                    # 2-38 (option D, §2 «the note»): named, no ΔT threshold
            e = acc.lid_ended
            notes.append(result.Note("lid_ended_early", "the conductive lid's read left its solid phases above the "
                                     "declared base: the lid ends there at the melting temperature, the layer below "
                                     "starts on its adiabat, and the jump ΔT = T_ad − T_melt is not resolved",
                                     {k: e[k] for k in ("layer_id", "declared_depth_m", "solid_depth_m", "p", "t_melt",
                                                        "t_pot", "t_ad", "delta_t")}))
        lbs = tuple(result.LocatedBoundary(n, k, m_b, r_b, p_b, t_up) for n, k, m_b, r_b, p_b, t_up, _t in
                    acc.boundaries)
        if body.surface.t_pot is None:
            notes.append(result.Note("no_temperature_path", "no potential temperature is declared, so the structure "
                                     "has no temperature path and no temperature quantity is emitted", {}))
        own = {l.id: _layer_t_pot(body, l) for l in body.layers}         # board 2-47
        own = {lid: t for lid, t in own.items() if body.surface.t_pot is not None and t != body.surface.t_pot}
        by_own = [l.id for l in reversed(body.layers) if _own_t_pot(l) is not None and not _carved(l)]
        if by_own:                                                       # bulk water D2: a layer on its own adiabat
            lid_ = by_own[0]
            notes.append(result.Note("layer_potential_temperature", "a layer declares its own potential temperature: it "
                                     "starts on that adiabat at the pressure of its top, the layers below continue from "
                                     "it, and every d/dT_pot is by this number, with the surface held", {
                                         "surface_t_pot": body.surface.t_pot, "layers": own,
                                         "d_dt_pot_by": f"layers.{lid_}.params.{OWN_T_POT}",
                                         "starts": {s[0]: {"p": s[1], "t_upper": s[2], "t_start": s[3].t}
                                                    for s in acc.starts}}))
        elif own:
            notes.append(result.Note("layer_potential_temperature", "a declared temperature jump gives these layers a "
                                     "potential temperature of their own, the surface's plus the jumps above them; a "
                                     "layer's start temperature may lie on a hotter adiabat than this number",
                                     {"surface_t_pot": body.surface.t_pot, "layers": own}))
        profiles = {lid: {"m": tuple(n[0] for n in path), "r": tuple(n[1][0] for n in path),
                          "P": tuple(n[1][1] for n in path),
                          **({"T": tuple(n[1][3] for n in path)} if body.surface.t_pot is not None else {})}
                    for lid, path in acc.profiles.items()}
        # solve_id after the accepted pass, so every data file the solve opened is in the material bytes
        sid = context.solve_id_of(_canonical(body), _material_bytes(views), _id_options or options)
        qs = _quantities(body, acc, sid, x, views)
        if body.surface.t_pot is not None and options.sensitivity_dt > 0.0:
            qs, sens_note = _with_sensitivity(body, views, x, options, acc, qs, supplied=supplied, ctx=ctx,
                                              registry=registry)
            if isinstance(sens_note, list):
                notes.extend(sens_note)
            elif sens_note is not None:
                notes.append(sens_note)
        if guard:                                        # note 9 (a″): one-sided chords on both sides of x*
            sides = [_side_check(F, x, acc.F, -1.0, rt, body.closure.lo, body.closure.hi),
                     _side_check(F, x, acc.F, 1.0, rt, body.closure.lo, body.closure.hi)]
            for sd in sides:
                for xx, ff in ((sd["x1"], sd["F1"]), (sd["x2"], sd["F2"])):
                    ctx.record("probe", x=xx, F=ff, stop=sd["stop"])
            if not all(sd["ok"] for sd in sides):
                # phase-1 design note 12 (directing): a probabilistic detector with false positives never refuses;
                # its finding rides on the answer by name, with each side's deviation / allowed
                ratios = [sd["deviation"] / sd["allowed"] for sd in sides if sd.get("deviation") is not None]
                notes.append(result.Note(
                    "closure_probe_disclosure", "the local probe found F off one line beside the root (phase-1 "
                    "design notes 9, 12): the root may sit on a shifted level of a jagged F; the answer stands, "
                    "disclosed", {"x": x, "delta": rt["delta"], "dev_ratio": max(ratios) if ratios else None,
                                  "sides": [{k: sd.get(k) for k in ("side", "stop", "deviation", "allowed", "ok")}
                                            for sd in sides]}))
        for bg in acc.band_grazes:                       # notes 13 §1 / 13a: accepted at the band floor, disclosed
            notes.append(result.Note("band_graze", "a step on a legacy table phase reached the band test's floor with g "
                                     "still near a band edge: accepted there, the band's entry or exit may be a graze "
                                     "(phase-1 design notes 13 §1, 13a)", dict(bg)))
        made = material_notes.collect(body, views, acc)   # switch-over §4: after every value, accepted pass only; once
        notes += material_notes.render(made)              # per pass, handed to the notes and to the roll-up (55 H1)
        if acc.read_counts is not None:                  # read-view registration §1, A9 (68 B2 on C1): the accepted
            notes.append(result.Note("read_counts", "the read view's retried refusals by kind, curve-end steps and "
                                     "pinned reads (all, and those served by a declared T continuation) of the "
                                     "accepted pass", {"read_retried": dict(acc.read_counts["read_retried"]),
                                                       "curve_end_steps": [list(c) for c in
                                                                           acc.read_counts["curve_end_steps"]],
                                                       "pinned_reads": acc.read_counts["pinned_reads"],
                                                       "pinned_continued": acc.read_counts["pinned_continued"],
                                                       "side_events_landed": acc.read_counts.get("side_events_landed", 0),
                                                       # light-grid formal step 3 §2: reads served by grade, all
                                                       # stages of the accepted pass; a share of reads, not of path
                                                       # length or of the answer's error
                                                       "grades": dict(acc.read_counts.get("grades", {})),
                                                       # item 3 B4: per record, [P_from, P_to, {kind: accepted
                                                       # nodes}] where the accepted path read the table view
                                                       "fallback_intervals": {
                                                           k: [list(r) for r in v] for k, v in
                                                           acc.read_counts.get("fallback_intervals", {}).items()},
                                                       # note 2 §7: per record, where the accepted path read a
                                                       # declared low-accuracy zone (the hot strip)
                                                       "low_accuracy_intervals": {
                                                           k: [list(r) for r in v] for k, v in
                                                           acc.read_counts.get("low_accuracy_intervals", {}).items()},
                                                       # item 3 note 4 §3: per record, where the accepted path read
                                                       # a cell with a K-graded corner (K's lower grade, f450dc53)
                                                       "lower_grade_intervals": {
                                                           k: [list(r) for r in v] for k, v in
                                                           acc.read_counts.get("lower_grade_intervals", {}).items()},
                                                       # lid note 5: the same counts of each reference column the
                                                       # accepted pass rests on; absent without one
                                                       **column_read_counts(body, acc, views, x, start[0], options),
                                                       # item 3 note 16: per layer, what the entropy rule did
                                                       **({"entropy_hold": {k: dict(v) for k, v in
                                                                            acc.read_counts["entropy_hold"].items()}}
                                                          if "entropy_hold" in acc.read_counts else {})}))
        for lid_, v_ in views.items():                   # light-grid formal step 2 (c), (f): a basal layer or crust card
            src = getattr(v_, "over_table_view", None)    # reading a read-served layer's table view (recorded limit)
            if src is not None:
                kind_ = "crust_over_table_view" if v_.__class__.__name__ == "CrustView" else "basal_over_table_view"
                notes.append(result.Note(kind_, f"layer {lid_!r} takes its dT/dP from the table view of {src!r}, not "
                                         "from its read (light-grid formal step 2, a recorded limit)",
                                         {"layer": lid_, "record": src}))
        if acc.coexist:                                  # coexistence note 4 S6: segments, findings, restarts; a walked
            from solver import coexist as cx             # curve's SWAP_NOTE dropped (68 B4, keyed by curve)
            notes = cx.filter_notes(list(notes), acc.coexist, views)
        zones = phase_zones.collect(body, views, acc)   # zones-prereg §3.1: after every value and note, accepted pass only
        # range-flag registration 17c3f334 §1 item 6: the levels, derived from the notes just made and the views' own
        # levels (a LegacyView is «undeclared»); per quantity the body's declared-extension spans, rule (a). No value moves.
        # The range-carrying notes come from material_notes.range_notes over the pass's made notes, not from the
        # rendered `notes`, so switching rendering off leaves the Answer identical (directing 12-13, T2 test_switchover);
        # coexistence drops the same SWAP notes from them as from `notes`.
        rn = list(material_notes.range_notes(made))
        if acc.coexist:
            from solver import coexist as cx
            rn = cx.filter_notes(rn, acc.coexist, views)
        rng = result.range_rollup(rn, {lid_: getattr(v_, "range_level", "in_data") for lid_, v_ in views.items()})
        ext = result.extrapolation_of(rng)
        if ext:
            qs = tuple(dataclasses.replace(q_, provenance=dataclasses.replace(q_.provenance, extrapolation=ext))
                       for q_ in qs)
        s_note = surface_start(body, views[body.layers[-1].id])[1]     # design note 10: the answer says so
        if s_note is not None:
            notes = list(notes) + [s_note]
        notes = list(notes) + [lithosphere_note(body, acc)] + method_parameter_notes(body, views) + library_derivative_notes(body, views)
        core_note = core_crossing.note(body, qs, acc.profiles, x)       # core ICB option 1: after every value, a report only
        if core_note is not None:
            notes.append(core_note)
        ans = phase_zones.Answer(qs, lbs, profiles, (), tuple(notes), range=rng, zones=zones,
                                 closure_residual={"F": acc.F, "tol_F": acc.tol_F} if acc.tol_F is not None else None)
        return ans, x
    if out.kind == "two_roots":
        return refusals.make("solve.two_roots", where, x=None, closure_kind=kind, pass_kind="scan",
                             roots=list(out.roots), F_scan=[[t.x, t.F] for t in out.trials if t.F is not None],
                             n_scan=options.n_scan), warm
    if out.kind == "unconverged":
        budget = out.detail.get("budget", "CLOSE_ITERS")
        value = cl.MAX_SPLITS if budget == "MAX_SPLITS" else cl.CLOSE_ITERS
        # P1R-G2-R-08: the residual of the bracket that failed (closure's problem record), else the last solved trial
        failed = next((p for p in out.detail.get("problems", []) if p and p[0] == "unconverged"), None)
        last = failed[2] if failed is not None else next((t.F for t in reversed(out.trials) if t.F is not None), None)
        if failed is not None and cl.in_gap(failed[1], out.detail.get("gaps", [])):
            # prereg-gap-wall §1.2 (68 n2): the problem reported is a gap's; it is named, at Brent's last iterate
            return refusals.no_answer("unconverged", where, budget_name=budget, budget_value=value,
                                      last_residual=last, x=failed[1], pass_kind="gap"), warm
        return refusals.no_answer("unconverged", where, budget_name=budget, budget_value=value,
                                  last_residual=last), warm
    walls, ends = [], []
    for w in out.walls:
        mapped = _to_refusal(w.stop, where, w.x, kind, "wall")
        is_na = isinstance(mapped, result.NoAnswer)
        ends.append((w.x, mapped))
        walls.append({"x": w.x, "outcome_kind": "no_answer" if is_na else "refusal",
                      "id_or_reason": mapped.reason if is_na else mapped.id,
                      "state": getattr(w.stop, "state", None), "located": w.located})
    sides, turn = _scan_sides(out, side, where, kind) if kind == "R" else (_k_end(out, side, where, kind) if _finds_k(body) else None, None)
    if out.kind == "no_solved":
        first = _gap_trial(out, F.searched) or turn or min(out.trials, key=lambda t: t.x)
        scan = [[t.x, t.F, None if t.stop is None else t.stop.kind] for t in sorted(out.trials, key=lambda t: t.x)]
        return _with_sides(_to_refusal(first.stop, where, first.x, kind, "gap" if first.kind == "gap" else "scan",
                                       scan=scan), sides), warm     # R2-R-S-05: a gap shot is named as one
    reach_log: list = []
    straddled = _straddled_wall(out) or _nearest_wall(out, reach_log)
    for e in reach_log:                               # prereg-gap-wall W5 (68 n3): a trend whose zero lands outside
        ctx.record("nearest_wall_reach", **e)         # the refusing stretch (curved F) falls back to no_bracket
    if straddled is not None:
        scan = [[t.x, t.F, None if t.stop is None else t.stop.kind] for t in sorted(out.trials, key=lambda t: t.x)]
        return _with_sides(_to_refusal(straddled.stop, where, straddled.x, kind, "wall", scan=scan), sides), warm
    # P1R-G2-C-13: design §A1.5's «the scan ends, F there»: F at the lowest and highest scan points (None where that
    # end refused), not at the extreme solved trials
    scan_pts = sorted((t for t in out.trials if t.kind == "scan"), key=lambda t: t.x)
    return _with_sides(_with_wall_end(refusals.make(
        "solve.no_bracket", where, x=None, closure_kind=kind, pass_kind="scan", x_lo=body.closure.lo,
        x_hi=body.closure.hi, F_lo=scan_pts[0].F if scan_pts else None, F_hi=scan_pts[-1].F if scan_pts else None,
        n_scan=options.n_scan, walls=walls, solved_regions=_regions(out)), ends, out), sides), warm
