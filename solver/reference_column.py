# 기준 기둥 — 한 물질 뷰의 단열선 T_ad(P; T_p) 를 표면 압력에서 아래로 한 번 적분해 두고, 바다 바닥 압력에서의 시작 온도를 내준다
"""The reference column of bulk water D2 (rewrite registration bulk-water, blob 4a47e740 and post-freeze notes 1–4).

A layer with its own potential temperature T_p starts, at the pressure P_floor of its top, on its own adiabat:
T_start = T_ad(P_floor; T_p). dT/dP on an adiabat depends on P and T alone, so T_ad(P) is one curve per view and T_p,
integrated with the stepper and the view's own events at a constant dP/dm (which only labels pressure). A coexistence
segment's hook computes its own dP/dm = −G·m/(4π·r⁴) from the state, so the label state (m, r) is chosen to give the same
number there: m starts at LABEL_M body masses, far from 0 at any pressure, and r is the radius that makes it so.

- A run ends at P = P_floor: on the pressure event, or on an accepted node within the event tolerance of P_floor (a table
  seam exactly there, note 3 item 2). A run that reaches its mass end is a stop, never an answer.
- T_start depends on P_floor alone, never on what was asked before (board 2-73). The column is walked once from rung to rung,
  the declared pressures P_s + k·RUNG_PA (past EVEN_RUNGS each an eighth deeper); a P_floor restarts at the last checkpoint the column had when it stood at the last
  rung above that P_floor, and its own run leaves nothing behind.
- A checkpoint is an accepted node outside every
  coexistence segment; landing nodes, duplicate-m nodes, a run's end node, the window of a T jump and the nodes past
  an exit that are still within MARGIN_K of the curve are not.
- P_floor inside a coexistence segment, or past its exit with T within MARGIN_K of the curve: T_start is SET MARGIN_K
  off the curve on the side the segment exits on (D2 (b′), note 3 item 3), so rounding never chooses the side.
- Its reads leave no trace on the view (counts, marks, notes, pins), and its stops carry their own name. What the Answer must
  say about them is stated under the column's own name, for the accepted pass: `melt` and `disclosed` (lid note 5).
"""
from __future__ import annotations

import bisect
import copy
import dataclasses
import math

from solver import entropy_hold as eh, rhs, stepper as st

#: D2 (b′): the declared distance of T_start from the curve, on the exit side [K].
MARGIN_K = 0.01
#: The pressure one body mass stands for in the column's independent variable. A label: the step control is rtol's.
P_PER_MASS = 3.0e11
LABEL_M = 10.0
#: The smallest step, in body masses (3 mPa): above the float spacing of the label m (LABEL_M · 2⁻⁵² = 2e-15), so a run at a
#: table's end stops there instead of taking steps that do not move.
H_MIN = 1e-14
#: The mass end lies this far past P_floor, so the pressure event is always inside the run (on a segment dP/dm drifts
#: with m by up to P_floor / (LABEL_M · P_PER_MASS) of itself).
PAST_FRAC, PAST_PA = 2e-2, 1.0e6
#: The distance of the rungs [Pa]. A cost choice: closer rungs shorten each start's run and lengthen the walk to them.
RUNG_PA = 1.0e9
#: Below this many rungs each stands an eighth deeper than the one before (board 2-76): a wrong trial radius asks at thousands of
#: GPa, and a rung costs a run. Declared pressures too, so a start still depends on its own pressure alone. A cost choice.
EVEN_RUNGS, RUNG_GROWTH = 128, 1.125
#: The unreleased heat of a start inside a segment is read off a run this far past P_floor (accepted pass only).
EXIT_REACH = 0.05

#: The silicate solidus among a material's onset curves (engine/eos.py, legacy_materials.silicate_solidus_onset).
SOLIDUS = "고상선"
#: A node this close to the solidus (relative, in T) stands on it: far above an event's landing, far below a kelvin.
ON_CURVE = 1e-9

_TRACE = ("s_counts", "cut_counts", "_marks", "notes", "surface_fallbacks", "read_retried", "curve_end_steps",
          "pinned_reads", "pinned_continued", "side_events_landed", "grades", "pins")


class quiet:
    """Saves the per-pass read state of a view (and of a basal view's overlying view) and puts it back on exit. A light read
    names its own state (pass_state) and starts from a fresh one inside: its lists point into one another (an open run is an
    element of its intervals), so the objects themselves are put back, not copies."""

    def __init__(self, view):
        self.views = [v for v in (view, getattr(view, "overlying", None)) if v is not None]

    def __enter__(self):
        self.whole = [(v, {f: getattr(v, f) for f in v.pass_state()}) for v in self.views if hasattr(v, "pass_state")]
        self.saved = [(v, {f: copy.copy(getattr(v, f)) if f != "_marks" else
                           {k: copy.copy(x) for k, x in getattr(v, f).items()}
                           for f in _TRACE if hasattr(v, f) and not (hasattr(v, "pass_state") and f in v.pass_state())})
                      for v in self.views]
        for v, _got in self.whole:
            v.reset_pass()
        return self

    def __exit__(self, *exc):
        for v, got in self.whole:
            for f, old in got.items():
                setattr(v, f, old)
        for v, got in self.saved:
            for f, old in got.items():
                cur = getattr(v, f)
                if isinstance(cur, dict):
                    cur.clear()
                    cur.update(old)
                elif isinstance(cur, list):
                    cur[:] = old
                else:
                    setattr(v, f, old)
        return False


@dataclasses.dataclass(frozen=True)
class Start:
    """T_start at one P_floor. `inside`: None, or the segment P_floor lies in. `path`: the column's nodes to P_floor
    (for the band trap); `accepted`: its accepted steps; `crossed`: the names of the events landed on the way to P_floor,
    in order (T_start carries their latent heat, so the sensitivity compares them). `s0`: the read entropy the column's isentrope
    began with, for the layer that starts here (item 3 note 20); None where none is held there, or T_start is set off a curve.
    `landed`: the pressures of those events, where the slope of T can jump."""
    t: float
    inside: dict | None
    path: tuple
    accepted: int
    crossed: tuple = ()
    s0: float | None = None
    landed: tuple = ()


def _silicate_variant(src, p):
    """The solidus variant of a material: a record view's own, or that of the legacy phase at P; of a legacy mixture, its first
    silicate part, whose curve is the one eos.Mixture.onset_curves gives."""
    got = getattr(src, "melt_variant", None) or getattr(src, "variant", None)
    if got is not None:
        return got
    for m in [m for m, w in getattr(src, "parts", ()) if w > 0.0] or [src]:
        ph = m.phase_at(p)
        if getattr(ph, "melt", None) == "silicate":
            return ph.melt_variant
    return None


def _melt_at(view, p, t):
    """(T − T of the silicate solidus or None, φ) at (P, T). The curve is read by the onset events' own reader (their pressure at
    a surface, their guard for a material that ends there), φ as the melt terms do. Only the silicate's curve: the legacy water's
    fluid–ice line is no melt of this kind, and a record view without melt terms gives none."""
    from solver import events, legacy_materials as lm
    src, stop = getattr(view, "mat", None) or view, getattr(view, "p_stop", 0.0)
    g = events._curve_at(src, SOLIDUS, p, t, stop)
    if g is None:
        return None, 0.0
    pe = max(p, stop) if p > 0.0 else max(1.0e5, stop)
    variant = _silicate_variant(src, pe)
    return g, 0.0 if variant is None else lm.silicate_melt_phi(pe, t, variant)


def melt(view, path, p_start):
    """Lid note 5: where the column lies above the solidus on its way to the layer's start at `p_start`, or None. The onset is a
    landed event, on the solidus to rounding: a node within ON_CURVE of it begins or ends a range, whichever side it fell on; it
    ends one only if the range already holds a node clearly above the curve. A range still open at the start ends there. One that
    only touches the curve is none. The range ends do not depend on the solve's history, since they are landed;
    `above_solidus_k` and `phi_max` are the largest over the nodes, and the nodes do, so those two can shift a little."""
    runs, open_, top, phi_max = [], None, 0.0, 0.0       # open_ = [P_from, P_to, a node clearly above the curve is in it]
    for _m, y, _k in path:
        if y[1] > p_start:                           # a lid that ended early starts its mantle above the column's end
            if open_ is not None:
                open_[1] = p_start
            break
        g, phi = _melt_at(view, y[1], y[3])
        if g is None or g < -ON_CURVE * y[3]:
            open_ = None
            continue
        if open_ is None:
            open_ = [y[1], y[1], False]
            runs.append(open_)
        open_[1] = y[1]
        if g > ON_CURVE * y[3]:
            open_[2] = True
            top, phi_max = max(top, g), max(phi_max, phi)
        elif open_[2]:                               # on the curve, coming from above: the range ends here
            open_ = None
    runs = tuple((a, b) for a, b, above in runs if above and b > a)
    return {"intervals": runs, "above_solidus_k": top, "phi_max": phi_max} if runs and phi_max > 0.0 else None


def plain(layer_id, view, p_s, t_pot, mass, opt):
    """A column outside a solve (tests, a direct lid pass): the view's own events, cap and band test, as solve._plan builds
    them, and the pass's own caps (rhs.PassOptions)."""
    from types import SimpleNamespace

    from solver import events, read_view as rv
    o = SimpleNamespace(rtol=opt.rtol, max_steps_solve=opt.max_steps, event_min_progress=opt.event_min_progress,
                        event_restarts_step=opt.event_restarts_step, event_restarts_solve=opt.event_restarts_run,
                        event_rewalks=opt.event_rewalks)
    if rv.is_read_view(view):
        return ReferenceColumn(layer_id, view, p_s, t_pot, mass, o, view.events(), None, None)
    mat = getattr(view, "mat", None) or view
    return ReferenceColumn(layer_id, view, p_s, t_pot, mass, o, events.layer_events(view, getattr(view, "p_stop", 0.0)),
                           events.step_cap(mat), events.band_check(mat))


class ReferenceColumn:
    def __init__(self, layer_id, view, p_s, t_pot, mass, opt, events, h_cap, band):
        self.layer_id, self.view, self.p_s, self.t_pot = layer_id, view, float(p_s), float(t_pot)
        self.mass, self.opt, self.events, self.h_cap, self.band = mass, opt, tuple(events), h_cap, band
        self.k = -P_PER_MASS / mass                          # dP/dm, the same for every P_floor
        m0 = LABEL_M * mass
        self.r0 = (rhs.G * m0 / (rhs.FOUR_PI * -self.k)) ** 0.25
        y0 = (self.r0, self.p_s, self.t_pot, self.t_pot, 0.0, 0.0)
        self.checks = [(self.p_s, m0, y0, 0, 1)]             # (P, m, y, accepted steps to here, nodes of `path` to here)
        self.path = [(m0, y0, None)]                       # every node of the longest run chain
        self.landed = []                                     # (P, name) of every event landed on that chain
        self.s0_at = {}                                      # item 3 note 20: m of a checkpoint → the s0 held there, or None
        self.rungs = [1]                                     # checkpoints known at rung k (0: the surface)
        self.depths = [0.0]                                  # how far rung k lies past P_s [Pa]
        self.top_rung = None                                 # the last rung that can be reached, once one could not
        self.full_runs = self.restarts = 0

    # ── one run ──────────────────────────────────────────────────────────────────────────────────────────────────
    def _rhs(self, m, y):
        got = self.view.state(y[1], y[2], None)
        if isinstance(got, st.Stop):
            return got
        d = got[1] * self.k
        return (0.0, self.k, d, d, 0.0, 0.0)

    def _run(self, m0, y0, p_floor):
        return self._watched(m0, y0, p_floor)[0], st.Options.event_tol * abs(p_floor)

    def _watched(self, m0, y0, p_floor):
        """(the run, {m of an accepted node: the s0 held there}); the second is empty for a view without the entropy rule."""
        with quiet(self.view):
            w = None
            if getattr(self.view, "hold", None) is not None:              # quiet puts the pass's own back
                first = m0 == self.checks[0][1]
                w = self.view.hold = eh.Watch(self.view.read, None if first else (self.s0_at.get(m0),))
            res = self._walk(m0, y0, p_floor, None if w is None else w.node)
            return res, {} if w is None else w.at

    def disclosed(self, p_floor):
        """Lid note 5: the light read's own counts on the way from the surface pressure to P_floor (its fallback, low-accuracy
        and lower-grade runs among them), or None for another view. The column is walked once more for it, whole and with the
        view's step marks, since the solve's own nodes come from several runs. Called on the accepted pass only. It enters no
        counter of the solve and leaves this column's own path as it was. If the walk itself stops, its counts are not given:
        {"walk_stopped": why, "p": where} says so instead."""
        if not hasattr(self.view, "pass_state") or not p_floor > self.p_s:
            return None
        _p, m0, y0, _n, _k = self.checks[0]
        p_floor = float(p_floor)
        tol, prev, said = st.Options.event_tol * p_floor, [], []

        def close():
            self.view.end_pass()                        # as with_counts: it closes the open runs before they are read
            said.append(self.view.counts())

        def seen(x, y):
            if said:                                    # a seam landed on P_floor itself: the run goes on past it, unread here
                return
            if prev:
                self.view.note_step(self.events, *prev.pop(), x, y)
            prev.append((x, y))
            if y[1] >= p_floor - tol:
                close()
        with quiet(self.view):
            got = self._walk(m0, y0, p_floor, seen)
            inner = got.stop
            while isinstance(inner.record, st.Stop):
                inner = inner.record
            if not said and inner.kind == "coexist_unfinished" and abs(inner.record["P"] - p_floor) <= tol:
                close()                                 # P_floor inside a coexistence segment, as in _start
            return said[0] if said else {"walk_stopped": inner.kind, "p": got.y[1], "p_start": p_floor}

    def _walk(self, m0, y0, p_floor, on_accept=None):
        o, M = self.opt, self.mass
        tol_ev = st.Event("p_floor", lambda m, y: y[1] - p_floor, scale=abs(p_floor))
        so = st.Options(rtol=o.rtol, floors=rhs.floors(M, self.r0), h0=1e-3 * M, h_min=H_MIN * M, h_max=M / 20.0,
                        max_steps=o.max_steps_solve, event_min_progress=o.event_min_progress * M,
                        event_restarts_step=o.event_restarts_step, event_restarts_run=o.event_restarts_solve,
                        event_rewalks=o.event_rewalks, h_cap=self.h_cap,
                        step_check=None if self.band is None else self.band(), read_args=rhs.READ_ADIABATIC)
        m_end = m0 + (p_floor * (1.0 + PAST_FRAC) + PAST_PA - y0[1]) / self.k
        return st.run(self._rhs, m0, y0, m_end, so, [*self.events, tol_ev], on_accept=on_accept)

    def _stop(self, p_floor, inner, y):
        rec = getattr(inner, "record", None)
        while isinstance(rec, st.Stop):                       # «refused» wraps the stop it met
            inner, rec = rec, rec.record
        return st.Stop("reference_column", {"layer_id": self.layer_id, "p_floor": p_floor, "p": y[1], "t": y[3],
                                            "inner": inner.kind, "why": str(rec)[:300]})

    # ── checkpoints ──────────────────────────────────────────────────────────────────────────────────────────────
    def allowed(self, res) -> list:
        """The indices of res.path that may be checkpoints (D2 (b); 55: a restart from a segment's entry node is off by
        −5.8 K, silently)."""
        ms = [n[0] for n in res.path]
        landed = {e[1] for e in res.events}
        spans, jumps = [], []
        for tok in res.coexist:
            if tok.get("kind") == "tjump":
                jumps.append((tok["P"], tok["P"] + 2.0 * tok["band_pa"]))
            elif tok.get("entry"):
                spans.append((tok["entry"][1], self._clear_of(tok, res.path) if tok.get("exit") else math.inf))
        out = []
        for i, (m, y, _k) in enumerate(res.path):
            if i == 0 or i == len(ms) - 1 or m in landed or m == ms[i - 1] or m == ms[i + 1]:
                continue
            if any(a <= y[1] <= b for a, b in spans + jumps):
                continue
            out.append(i)
        return out

    def _clear_of(self, tok, path):
        """The pressure up to which nodes past the segment's exit stay within MARGIN_K of its curve: a restart from
        such a node would walk the plain adiabat where `_judge` sets the start off the curve."""
        ev, end = next(e for e in self.events if e.name == tok["curve"]), tok["exit"][0]
        for _m, y, _k in path:
            if y[1] > tok["exit"][0]:
                t_b = self._on_curve(ev, tok, y[1])
                if t_b is None or abs(y[3] - t_b) >= MARGIN_K:
                    break
                end = y[1]
        return end

    def _extend(self, res, base, s0s):
        """Appends the run's nodes past the last checkpoint `base` it started from."""
        _p, _m, _y, n0, k0 = base
        del self.path[k0:]
        self.landed = [e for e in self.landed if e[0] <= _p] + self._names(res)
        ok = set(self.allowed(res))
        for i, (m, y, k) in enumerate(res.path):
            if i == 0:
                continue
            self.path.append((m, y, k))
            if i in ok:
                self.checks.append((y[1], m, y, n0 + i, len(self.path)))
                self.s0_at[m] = s0s.get(m)

    @staticmethod
    def _names(res):
        return [(e[2][1], e[0]) for e in res.events if e[0] != "p_floor"]

    # ── the answer ───────────────────────────────────────────────────────────────────────────────────────────────
    def start(self, p_floor):
        """T_start at P_floor as a Start, or Stop("reference_column")."""
        p_floor = float(p_floor)
        got, crossed = self._start(p_floor)
        if isinstance(got, st.Stop):
            return got
        names = [n for p, n in crossed if p <= p_floor * (1.0 + st.Options.event_tol)]
        if got.inside is not None:                           # entered and not left: not the same as crossed
            names.append(f"inside {got.inside['curve']}")
        return dataclasses.replace(got, crossed=tuple(names), landed=tuple(p for p, _n in crossed))

    def _known(self, p):
        """How many checkpoints a start at P may use: those of the walk to the last rung at or above it (in depth)."""
        while self.depths[-1] <= p - self.p_s < math.inf:     # a product at a time, so that every machine gets the same bits
            n = len(self.depths)
            self.depths.append(n * RUNG_PA if n <= EVEN_RUNGS else self.depths[-1] * RUNG_GROWTH)
        k = max(0, bisect.bisect_right(self.depths, p - self.p_s) - 1)
        while len(self.rungs) <= k and self.top_rung is None:
            if isinstance(self._from(self.p_s + self.depths[len(self.rungs)], len(self.checks), keep=True)[0], st.Stop):
                self.top_rung = len(self.rungs) - 1
            else:
                self.rungs.append(len(self.checks))
        return self.rungs[min(k, len(self.rungs) - 1)]

    def _start(self, p_floor):
        """(the Start or Stop, the (P, name) pairs landed by the runs it came from)."""
        if not p_floor >= self.p_s:
            return st.Stop("reference_column", {"layer_id": self.layer_id, "p_floor": p_floor, "p": self.p_s,
                                                "t": self.t_pot, "inner": "above_surface",
                                                "why": "the layer's top lies above the surface pressure"}), ()
        return self._from(p_floor, self._known(p_floor))

    def _from(self, p_floor, known, keep=False):
        """_start from the first `known` checkpoints. `keep`: the walk to a rung, whose nodes and checkpoints stay; it gives
        the run, or the Stop that kept it from the rung (and then nothing stays)."""
        i = bisect.bisect_right([c[0] for c in self.checks[:known]], p_floor) - 1
        base = self.checks[i]
        p0, m0, y0, n0, k0 = base
        if p_floor - p0 <= st.Options.event_tol * p_floor:    # note 3 item 2: the start node is the end
            return self._judge(p_floor, y0[3], None, tuple(self.path[:k0]), n0, self.s0_at.get(m0)), \
                [e for e in self.landed if e[0] <= p0]
        if i == 0:
            self.full_runs += 1
        elif not keep:
            self.restarts += 1
        head = tuple(self.path[:k0])
        (res, s0s), tol = self._watched(m0, y0, p_floor), st.Options.event_tol * abs(p_floor)
        crossed = [e for e in self.landed if e[0] <= p0] + self._names(res)
        path, seg = res.path, None
        inner = res.stop
        while isinstance(inner.record, st.Stop):
            inner = inner.record
        toks = [c for c in res.coexist if c.get("kind") == "segment"]
        if inner.kind == "coexist_unfinished" and toks and abs(inner.record["P"] - p_floor) <= tol:
            seg, t = toks[-1], inner.record["T"]
        elif inner.kind == "event" and res.event == "p_floor":
            t = res.y[3]
        else:                                                 # an accepted node at P_floor: a seam landed exactly there
            hit = [j for j, n in enumerate(path) if abs(n[1][1] - p_floor) <= tol]
            if not hit:
                return self._stop(p_floor, inner, res.y), ()
            path = path[:hit[-1] + 1]
            t = path[-1][1][3]
            toks = [c for c in toks if c["entry"][1] <= p_floor]
            seg = toks[-1] if toks and not (toks[-1].get("exit") and toks[-1]["exit"][0] <= p_floor + tol) else None
        if keep:
            self._extend(res, base, s0s)
            return res, ()
        return self._judge(p_floor, t, (seg, toks[-1] if toks else None, path), head + tuple(path[1:]),
                           n0 + len(path) - 1, s0s.get(path[-1][0])), crossed

    def _judge(self, p_floor, t, segs, path, n, s0=None):
        seg, last, run = segs if segs is not None else (None, None, None)
        tok = seg if seg is not None else last
        if tok is None:
            return Start(t, None, path, n, s0=s0)
        ev = next(e for e in self.events if e.name == tok["curve"])
        t_b = t if seg is not None else self._on_curve(ev, tok, p_floor)
        if t_b is None or (seg is None and abs(t - t_b) >= MARGIN_K):
            return Start(t, None, path, n, s0=None if seg is not None else s0)
        side = self._side(ev, tok, run, p_floor, t_b)
        if side is None:
            return self._stop(p_floor, st.Stop("no_far_side", f"the curve {ev.name!r} changes sign on neither side"),
                              run[-1][1])
        t_new = t_b + side * MARGIN_K
        inside = None if seg is None else {"curve": tok["curve"], "p_floor": p_floor, "t_curve": t_b,
                                           "p_entry": tok["entry"][1], "t_entry": tok["entry"][2]}
        return Start(t_new, inside, path, n)

    @staticmethod
    def _on_curve(ev, tok, p):
        """The curve's T at P, or None for a hook that has no such function (a melting segment moves its own T)."""
        t_b = getattr(ev.coexist, "t_b", None)
        return None if t_b is None else t_b(p)

    @staticmethod
    def _side(ev, tok, run, p, t_b):
        """+1 or −1: the direction in T, off the curve, of the phase the segment exits into; read from the sign of the
        curve's own event function against its sign on the last node before the entry. None when neither side changes it."""
        before = [n for n in run if n[1][1] < tok["entry"][1]]
        g_old = ev.g(before[-1][0], before[-1][1]) if before else None
        for s in (1.0, -1.0):
            y = (1.0, p, t_b + s * MARGIN_K, t_b + s * MARGIN_K, 0.0, 0.0)
            g = ev.g(0.0, y)
            if g is not None and g_old is not None and g * g_old < 0.0:
                return s
        return None

    def unreleased(self, got: Start):
        """The latent warming a start inside a segment leaves out [K]: how far T_start's own adiabat stays below the
        uninterrupted one at the segment's exit. None where no exit is met within EXIT_REACH of P_floor."""
        p = got.inside["p_floor"]
        p_in = got.inside["p_entry"]
        i = max(bisect.bisect_right([c[0] for c in self.checks[:self._known(p_in)]], p_in) - 1, 0)
        _p, m0, y0, _n, _k = self.checks[i]
        res, _tol = self._run(m0, y0, p * (1.0 + EXIT_REACH))
        tok = next((c for c in res.coexist if c.get("curve") == got.inside["curve"] and c.get("exit")), None)
        if tok is None:
            return None
        with quiet(self.view):
            st_ = self.view.state(p, got.t, None)
        return None if isinstance(st_, st.Stop) else tok["exit"][1] - (got.t + st_[1] * (tok["exit"][0] - p))
