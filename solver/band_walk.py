# 받아들인 단열선이 동결 전환 띠의 부호 반대 구역을 지날 때, 두 읽기를 따로 걸어 온도가 얼마나 벌어지는지 잼
"""s-read post-freeze note 7 (board 2-56): how far a band read of opposite signs carries an adiabat from either read.

In a switch band the assemblage view blends two reads of dT/dP: today's (used where the stencil is frozen) and the s
read's. Where their signs differ (`material_assemblage.BandTrap`) the blend can hold an adiabat at a temperature that is
neither read's. `crossings` finds those zones on an accepted path, between its nodes too, so the result does not depend on
where a node landed. For each zone it walks both reads alone from the path's entry and keeps the larger distance to the served
walk: a measured departure in K, not a bound.

It runs on the accepted pass only, after every value is made, inside solve._quiet_views: it changes no value."""
import bisect
import math

from solver import material_assemblage as ma, stepper as st

#: The path is read on one fixed grid of pressures, never at its own nodes, so what is found does not depend on where a node
#: landed: [Pa] every 2 MPa up to 2 GPa, where the narrow zones are, and every 10 MPa above. A zone between two samples is
#: missed. At the largest differences of the two slopes found on the records that is 0.02 K below 2 GPa (8.4e-9 K/Pa) and
#: 2.6 K above (2.6e-7, default_bse at 24.3 GPa), against a row of 50 K. A zone found is measured from the last sample before
#: it to the first after.
FINE_DP, COARSE_DP, FINE_TO = 2.0e6, 1.0e7, 2.0e9
#: The walks' step [Pa], and their least number of steps in a zone (fixed-step RK4).
WALK_DP, WALK_STEPS = 5.0e6, 64


class _ReadStopped(Exception):
    """A walk of one read left the data: the departure has no value."""


def band_row(view, t: float) -> float:
    """The width of the table's T row that holds t: the size a band's note already allows (s-read note 3 §2.4)."""
    ts = _table(view).ts
    k = min(max(bisect.bisect_right(ts, t) - 1, 0), len(ts) - 2)
    return ts[k + 1] - ts[k]


def _table(view):
    """The view whose two reads they are: a basal layer's are its overlying view's."""
    return getattr(view, "overlying", None) or view


def hottest(view) -> float:
    """No band lies at or above this T: a band row k needs a frozen row at k − 2 or below (s-read note 3 §2.2)."""
    v = _table(view)
    below = [i for i, t in enumerate(v.ts) if t <= v._t_frozen_max]
    return v.ts[min(below[-1] + 3, len(v.ts) - 1)] if below else -math.inf


def _state(view, p, t):
    """The view's read, where a table that cannot be read there (TableStop) is a Stop like any other."""
    try:
        return view.state(p, t, None)
    except ma.TableStop as e:
        return st.Stop("refused", str(e))


def mark(view, p: float, t: float):
    """The read's BandTrap at (p, t), or None."""
    got = _state(view, p, t)
    return None if isinstance(got, st.Stop) else next((n for n in got[2] if isinstance(n, ma.BandTrap)), None)


def _slope(got) -> float:
    if isinstance(got, st.Stop):
        raise _ReadStopped
    return got[1]


def _served(view, p, t):
    return _slope(_state(_table(view), p, t))


def _today(view, p, t):
    v = _table(view)
    v.s_read = False
    try:
        return _slope(_state(v, p, t))
    finally:
        v.s_read = True


def _entropy(view, p, t):
    """The s read alone: −(∂s/∂P)_T/(∂s/∂T)_P, and today's read where the stencil is frozen (s-read §3.2)."""
    v = _table(view)
    try:
        s = v.s_path(p, t)
    except ma.TableStop:
        raise _ReadStopped from None
    if isinstance(s, st.Stop):
        raise _ReadStopped
    return _today(view, p, t) if s is None else -(s.dx / max(p, v.ps[0])) / s.dt       # P is held at the table's first row


def _rk4(f, view, p, t, h):
    a = f(view, p, t)
    b = f(view, p + h / 2, t + h / 2 * a)
    c = f(view, p + h / 2, t + h / 2 * b)
    return t + h * (a + 2 * b + 2 * c + f(view, p + h, t + h * c)) / 6


def departures(view, p0: float, t0: float, p1: float) -> tuple:
    """(from today's read, from the s read) [K]: the largest distance of each read's own walk from the served one, all three
    from (p0, t0) to p1. A walk that leaves the data gives inf: the size is not known, so the body refuses."""
    n = max(WALK_STEPS, math.ceil((p1 - p0) / WALK_DP))
    h, t, u, s, off_u, off_s = (p1 - p0) / n, t0, t0, t0, 0.0, 0.0
    try:
        for i in range(n):
            p = p0 + i * h
            t, u, s = _rk4(_served, view, p, t, h), _rk4(_today, view, p, u, h), _rk4(_entropy, view, p, s, h)
            off_u, off_s = max(off_u, abs(u - t)), max(off_s, abs(s - t))
    except _ReadStopped:
        return math.inf, math.inf
    return off_u, off_s


def _between(view, a, b):
    """T(p) between two accepted nodes: the cubic through both with the read's own slopes, a line where a read stops."""
    h, ends = b[0] - a[0], [_state(view, *q) for q in (a, b)]
    if any(isinstance(e, st.Stop) for e in ends):
        return lambda p: a[1] + (b[1] - a[1]) * (p - a[0]) / h
    fa, fb = ends[0][1], ends[1][1]

    def t(p):
        u = (p - a[0]) / h
        return (1 + 2 * u) * (1 - u) ** 2 * a[1] + u * (1 - u) ** 2 * h * fa + u * u * (3 - 2 * u) * b[1] \
            + u * u * (u - 1) * h * fb
    return t


def _grid(p0: float, p1: float):
    """The fixed grid's pressures in (p0, p1]."""
    n = math.floor(p0 / FINE_DP) + 1
    while p0 < FINE_TO and (p := n * FINE_DP) <= min(p1, FINE_TO):
        yield p
        n += 1
    n = math.floor(max(p0, FINE_TO) / COARSE_DP) + 1
    while (p := n * COARSE_DP) <= p1:
        yield p
        n += 1


def zones(view, nodes) -> list:
    """[(p0, t0, p1, t1, mark)] of the zones the path (P, T_ad) crosses, in P order; mark is the zone's BandTrap with the
    largest difference of the two slopes. A step of T at one P ends a zone."""
    hot, out, at, last, worst = hottest(view), [], None, None, None       # at: the open zone's entry; last: the last sample
    gap = lambda n: abs(n.dtdp_today - n.dtdp_s)
    for a, b in zip(nodes, nodes[1:]):
        if not b[0] > a[0] or min(a[1], b[1]) >= hot:     # a jump of T, or a stretch too hot for a band
            if at is not None:
                out.append((*at, *a, worst))
            at = last = None
            continue
        last = a if last is None else last
        t = None
        for p in _grid(a[0], b[0]):
            t = t or _between(view, a, b)
            here = (p, t(p))
            n = mark(view, *here)
            if n is not None:
                at, worst = (last, n) if at is None else (at, max(worst, n, key=gap))
            elif at is not None:
                out.append((*at, *here, worst))
                at = None
            last = here
    if at is not None:
        out.append((*at, *nodes[-1], worst))
    return [z for z in out if z[2] > z[0]]


def crossings(view, nodes) -> list:
    """[(zone, mark)]: a dict per zone (where, the row's width, the departure from each read alone) and its BandTrap."""
    out = []
    for p0, t0, p1, t1, n in zones(view, nodes):
        today, entropy = departures(view, p0, t0, p1)
        out.append(({"p_from": p0, "p_to": p1, "t_from": t0, "t_to": t1, "off_today_k": today, "off_entropy_k": entropy,
                     "departure_k": max(today, entropy), "row_k": band_row(view, t0)}, n))
    return out
