# 한 상의 두 자료(물: water1, water2)를 깁스 에너지에 더하는 곡선 하나로 이음 (설계 노트 8, 보드 2-24; 2-45 부터 자료는 선언으로)
"""Two sources of one phase joined on one curve (design note 8; registration-seam, 2-24).

`low` answers at P ≤ p and T ≤ t, `high` everywhere else. With D = G_high − G_low read on the two edges only:
  T(P, T), P(P, T)  D expanded to second order from the t edge at the same P, from the p edge at the same T; X both, from
                    the corner; each expansion bounded away from its edge (`_terms`)
  f = rⁿ/(1 + rⁿ)   r = P/p with n_p, r = T/t with n_t
  a = f_T·T + f_P·P − f_T·f_P·X is added to G_low, b = a − (T + P − X) to G_high
so a − b = D to second order on both edges. Every property is a derivative of the shifted G. `g` stays each source's own:
the field's choice between phases does not move (`v_g`, `s_g`: the volume and entropy of that G). The lead melting leg's
line is located on the joined G (`g_j`, 2-41 (iii)).
Below `t_cold` the p edge is not read (`high` is no liquid there): its coefficients go on by their expansion at t_cold.
The edges are read once per process, at the first state asked; after that a Join does not change.

`hot` (design note 9): below `hot.p_max` and above `hot.t_min` the high side's source is IAPWS-95 (solver/iapws95.py)
with c0 + c1·T added to its g (so −c1 to its s), and the same shift b on top. The edges are still read from `high`
(water2), so nothing above 0.1 GPa or below 500 K moves. Below its boiling pressure the formula refuses by name.

2-45 §2 (B): each side is built from its phase's eos as the view builds it, a library (any package, `ml.phase`) or an
evaluator; an evaluator side answers through `_EvalSource`, which needs g and s (a formula without them refuses at load,
material_registry._source_joins). The hot source is the evaluator its phase declares, not an import."""
from __future__ import annotations

import bisect
import functools
import math
from collections.abc import Mapping

from solver import material_library as ml
from solver import material_registry as mr


def _cubic(x, y):
    """A not-a-knot cubic spline through (x, y[i][:]): f(x, nth derivative), the end pieces continued outside."""
    from scipy.interpolate import CubicSpline
    c, xs = CubicSpline(x, y).c, [float(v) for v in x]

    def f(at, nu=0):
        i = min(max(bisect.bisect_right(xs, at) - 1, 0), len(xs) - 2)
        d, (a3, a2, a1, a0) = at - xs[i], c[:, i]
        if nu == 0:
            return ((a3 * d + a2) * d + a1) * d + a0
        return (3.0 * a3 * d + 2.0 * a2) * d + a1 if nu == 1 else 6.0 * a3 * d + 2.0 * a2
    return f


def _mul(f):
    """The matrix taking (g, g′, g″) to ((f·g), (f·g)′, (f·g)″)."""
    import numpy as np
    return np.array([[f[0], 0.0, 0.0], [f[1], f[0], 0.0], [f[2], 2.0 * f[1], f[0]]])


def _z(x, x0, n):
    """z = (rⁿ − 1)/(rⁿ + 1), r = 1 + x/x0, with its first two derivatives."""
    r = max(1.0 + x / x0, 1e-9)
    z, k = math.tanh(0.5 * n * math.log(r)), n / (2.0 * x0 * r)
    d = (1.0 - z * z) * k
    return z, d, -2.0 * z * d * k - d / (x0 * r)


def _terms(x, x0, n):
    """(the three functions carrying D, D′, D″ away from the edge, as rows of value and two derivatives; f's own row).
    Functions of z alone, with the values (1, x, x²/2) have at the edge to second order: bounded at any distance."""
    import numpy as np
    z, (_, c1, c2) = _z(x, x0, n), _z(0.0, x0, n)
    z2 = (z[0] * z[0], 2.0 * z[0] * z[1], 2.0 * (z[1] * z[1] + z[0] * z[2]))
    rows = [(1.0, 0.0, 0.0), tuple(a / c1 - b * c2 / (2.0 * c1 ** 3) for a, b in zip(z, z2)),
            tuple(b / (2.0 * c1 * c1) for b in z2)]
    return np.array(rows), (0.5 * (1.0 + z[0]), 0.5 * z[1], 0.5 * z[2])


class _EvalSource:
    """An evaluator as one side of a join (2-45): `at` gives ρ, α, c_P, K_T, g, s in the library's keys, `row` the same
    on a grid, state by state. An evaluator with a `state` (IAPWS-95) is read through it; a failure is out of range."""

    def __init__(self, ev):
        self.ev = ev

    def at(self, p, t):
        try:
            x = self.ev.state(p, t) if hasattr(self.ev, "state") else self.ev.at(p, t)
        except (ValueError, ZeroDivisionError, OverflowError) as e:
            raise ml.LibraryOutOfRange(str(e)) from e
        return {"rho": x["rho"] if "rho" in x else x["density"], "alpha": x["alpha"], "c_p": x["c_p"], "k_t": x["k_t"],
                "g": x["g"], "s": x["s"]}

    def row(self, ps, ts):
        import numpy as np
        got = [[self.at(p, t) for t in ts] for p in ps]
        return {k: np.array([[x[k] for x in r] for r in got]) for k in ("rho", "alpha", "c_p", "k_t", "g", "s")}


def source(desc):
    """A join side from its hashable description: ("library", name, submodel, fixed) or ("evaluator", name, frozen
    args)."""
    if desc[0] == "library":
        _, name, sub, fixed = desc
        return ml.ADAPTERS[name](sub, fixed=None if fixed is None else {a: {"value": v, "unit": u} for a, v, u in fixed})
    from solver import material_view as mv
    _, name, args = desc
    return _EvalSource(mv.EVALUATORS[name]({k: ({"value": v} if isinstance(v, float) else list(v)) for k, v in args}))


def describe(eos) -> tuple:
    """A phase eos → the hashable description `source` builds from."""
    if eos["form"] == "library":
        lib, fx = eos["library"], eos["library"].get("fixed")
        return ("library", lib["name"], lib["submodel"],
                None if fx is None else tuple((a, float(x["value"]), x["unit"]) for a, x in fx.items()))
    return ("evaluator", eos["evaluator"]["name"], _frozen(mr.evaluator_args(eos["evaluator"])))


class Join:
    """The curve between two sources of one phase. Parameters are the record's `source_joins` entry; `low` and `high`
    are the sides' descriptions (`describe`), or a submodel name for a SeaFreeze side (the tests' short form)."""

    def __init__(self, low, high, p, t, n_p, n_t, t_cold, s0, p_nodes, t_nodes, hot=None):
        self.low, self.high = (ml.SeaFreezePhase(x) if isinstance(x, str) else source(x) for x in (low, high))
        self.hot = hot                                   # (the hot phase's evaluator, p_max, t_min, c0, c1) or None
        self.p, self.t, self.n_p, self.n_t, self.t_cold, self.s0 = p, t, n_p, n_t, t_cold, s0
        self.p_nodes, self.t_nodes = p_nodes, t_nodes

    @functools.cached_property
    def edges(self):
        """{"t": [P nodes, (D, D_T, D_TT)], "p": [T nodes, (D, D_P, D_PP)]}, zeros taken out: s0 (the sources' shared
        zero, added to the high side's s), and D = 0 at the corner."""
        ps = [lo + (hi - lo) * k / n for lo, hi, n in self.p_nodes for k in range(n)] + [self.p]
        ts = [self.t_cold + (self.t - self.t_cold) * k / self.t_nodes for k in range(self.t_nodes)] + [self.t]

        def line(src, p, t):
            got = {k: v.reshape(-1).tolist() for k, v in src.row(p, t).items()}
            return [dict(zip(got, q)) for q in zip(*got.values())]

        def pairs(p, t):
            return zip(line(self.low, p, t), line(self.high, p, t))
        on_t = [[b["g"] - a["g"], a["s"] - b["s"] - self.s0, (a["c_p"] - b["c_p"]) / self.t] for a, b in pairs(ps, [self.t])]
        on_p = []
        for t, (a, b) in zip(ts, pairs([self.p], ts)):
            va, vb = 1.0 / a["rho"], 1.0 / b["rho"]
            on_p.append([b["g"] - a["g"] - self.s0 * (t - self.t), vb - va, va / a["k_t"] - vb / b["k_t"]])
        g0 = on_t[-1][0]
        for x in on_t + on_p:
            x[0] -= g0
        return {"t": [ps, on_t], "p": [ts, on_p]}

    @functools.cached_property
    def _fit(self):
        import numpy as np
        on_t, on_p = _cubic(*self.edges["t"]), _cubic(*self.edges["p"])
        return on_t, on_p, np.array([on_t(self.p, i) for i in range(3)]).T, [on_p(self.t_cold, j) for j in range(3)]

    def shift(self, p, t):
        """(a, b): [i][j] = ∂ⁱ⁺ʲ/∂Pⁱ∂Tʲ of what is added to G_low and to G_high."""
        import numpy as np
        on_t, on_p, corner, (c0, c1, c2) = self._fit
        bp, fp = _terms(p - self.p, self.p, self.n_p)
        bt, ft = _terms(t - self.t, self.t, self.n_t)
        mp, mt = _mul(fp), _mul(ft).T
        x = bp.T @ corner.T @ bt
        tt = np.array([on_t(p, i) for i in range(3)]) @ bt if p <= self.p else x
        if t > self.t:
            pp = x
        else:
            if t >= self.t_cold:
                d = [on_p(t, j) for j in range(3)]
            else:
                dt = t - self.t_cold
                d = [c0 + dt * (c1 + 0.5 * dt * c2), c1 + dt * c2, c2]
            pp = bp.T @ np.array(d).T
        a = tt @ mt + mp @ pp - mp @ x @ mt
        return a, a - (tt + pp - x)

    def at(self, p, t):
        """The liquid's state at (P, T), from the source whose side it is on."""
        side = 0 if p <= self.p and t <= self.t else 1
        o = self._hot(p, t) if side and self.hot is not None and p < self.hot[1] and t > self.hot[2] \
            else (self.low, self.high)[side].at(p, t)
        d = self.shift(p, t)[side]
        v0, s0 = 1.0 / o["rho"], o["s"] + side * self.s0
        v = v0 + float(d[1, 0])
        vt, kv = v0 * o["alpha"] + float(d[1, 1]), v0 / o["k_t"] - float(d[2, 0])
        s, c_p = s0 - float(d[0, 1]), o["c_p"] - t * float(d[0, 2])
        return {"rho": 1.0 / v, "alpha": vt / v, "c_p": c_p, "k_t": v / kv, "dtdp": vt * t / c_p, "g": o["g"], "s": s,
                "v_g": v0, "s_g": s0, "g_j": o["g"] + float(d[0, 0])}


    def _hot(self, p, t):
        ev, _p_max, _t_min, c0, c1 = self.hot
        x = _EvalSource(ev).at(p, t)
        return {"rho": x["rho"], "alpha": x["alpha"], "c_p": x["c_p"], "k_t": x["k_t"], "g": x["g"] + c0 + c1 * t,
                "s": x["s"] - c1}


class JoinedPhase(ml.LibraryPhase):
    """One phase id of the joined liquid: the same surface whichever id asks. It belongs to one view, and keeps the last
    state it gave: the field's choice and the read that follows ask for the same one. Its knot box, grid row and
    derivative note are its own source's (`own`), as when it was that source's subclass (before 2-45)."""

    def __init__(self, own, join):
        self.own = ml.SeaFreezePhase(own) if isinstance(own, str) else own
        self.submodel = getattr(self.own, "submodel", None)
        self.join, self._last = join, (None, None)

    def box(self):
        return self.own.box()

    def row(self, ps, ts):
        return self.own.row(ps, ts)

    def derivative_note(self):
        return self.own.derivative_note() if isinstance(self.own, ml.LibraryPhase) else None

    def at(self, p, t):
        if self._last[0] != (p, t):
            self._last = ((p, t), self.join.at(p, t))
        return self._last[1]


def _frozen(args) -> tuple:
    """An evaluator's params and arrays as a hashable key (constants by value, lists as tuples)."""
    return tuple(sorted((k, float(v["value"]) if isinstance(v, Mapping) else tuple(float(x) for x in v))
                        for k, v in args.items()))


@functools.lru_cache(maxsize=None)
def _join(*args):
    """One Join per process and set of parameters, the hot source's included (`hot`: phase id, p_max, t_min, c0, c1,
    and its evaluator side's description)."""
    *key, hot = args
    return Join(*key, None if hot is None else (source(hot[5]).ev, *hot[1:5]))


def from_record(rec) -> dict:
    """{phase id: its JoinedPhase} of a record's `source_joins`; one Join per process and set of parameters."""
    out, by_id = {}, {ph["id"]: ph for ph in rec["phases"]}
    for j in rec.get("source_joins", ()):
        sub = [describe(by_id[i]["eos"]) for i in j["between"]]
        num = {k: float(j[k]["value"]) for k in ("p", "t", "power_p", "power_t", "t_cold", "s_zero")}
        hs = j.get("hot_source")
        hot = None if hs is None else (hs["phase"], float(hs["p_max"]), float(hs["t_min"]), float(hs["g_shift"]["value"]),
                                       float(hs["g_shift_t"]["value"]))
        join = _join(sub[0], sub[1], num["p"], num["t"], num["power_p"], num["power_t"], num["t_cold"], num["s_zero"],
                     tuple((float(a), float(b), int(n)) for a, b, n in j["p_nodes"]), int(j["t_nodes"]),
                     None if hot is None else (*hot, describe(by_id[hot[0]]["eos"])))
        out.update((i, JoinedPhase(source(s), join)) for i, s in zip(j["between"], sub))
        if hot is not None:
            out[hot[0]] = JoinedPhase(source(sub[1]), join)       # the formula's phase id reads the same joined surface
    return out
