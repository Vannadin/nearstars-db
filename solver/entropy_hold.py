# 라이트 읽기의 단열 구간에서 엔트로피를 지킴 — 칸 모서리를 건널 때마다 들어가는 칸 안에서 s = s0 인 T 를 찾음 (노트 16)
"""Item 3 note 16: the entropy rule on the light read's cell edges.

A held stretch is a part of an adiabatic layer whose path is an isentrope of the read itself. It has one number, s0: the read's entropy
at the stretch's first node. At every landed cell-edge event inside it, T is set so that s = s0 in the cell the path is entering; where that
cell holds no such T, T stays and the difference is made up at the next edge that has one. s0 is never replaced at an edge.

A stretch ends with the first accepted step that rests on a read which is no isentrope of the read (melt, frozen, delegated, fallback,
hand-over and fade, a pinned field), inner stages included. The next one starts at once, at the end of that same step, when the node
itself is a held read. Starting a step later makes s0 depend on whether that step lands on a cell edge or ends short of it, so T, and the
closure with it, jumps under a tiny change of the start."""
from __future__ import annotations

HELD_GRADES = ("field", "band", "lower")      # the read's own spline and straight cells («lower»: the same cells, K trace zero)
NODE_ULPS = 1e-12                             # a landed node's new-side read sits a few ulps past the node (stepper._new_side_k1)
SPAN_ULPS = 1e-12                             # rounding of a step's span; a read beyond it belongs to the next step, which passes there


def held(d) -> bool:
    """A served read whose dT/dP is the read's own constant entropy."""
    return isinstance(d, dict) and d.get("grade") in HELD_GRADES and not d.get("phi") and "taper_w" not in d


class EntropyHold:
    """One pass through one layer (the view makes a new one per pass)."""

    def __init__(self, read):
        self.read, self.s0, self.carry = read, None, None      # carry: the s0 the first stretch takes from above, or None
        self.carry_open = False               # the T it arrives with is not at that s0 (no solution there): still to be made up
        self.start = None                     # note 20: (K the layer's first T was moved, K left open), with the column's s0
        self.off = None                       # why the rule did not run on this layer (fixed steps), or None
        self._no = []                         # P of the reads since the last accepted node that are no isentrope of the read
        self._last = None                     # (P, T, s, c_p, dT/dP) of the last held read
        self._node = None                     # [m, |s − s0|·T/c_p] of the last accepted node, booked at the next one
        self._open = False                    # an edge without a solution was passed since the last one with
        self._began = None                    # m of the node the stretch began at
        self._behind = False                  # it began behind a step of the path, not at the layer's first node
        self._ask = None
        self.stretches = self.moves = self.no_solution = self.blocked = 0
        self.max_move = self.sum_move = self.max_closed = self.max_open = 0.0

    # ── reads (ReadView.props) ─────────────────────────────────────────────────────────────────────────────────
    def saw(self, p, t, d, pinned=False):
        if held(d) and not pinned:
            self._last = (p, t, float(d["s"]), float(d["c_p"]), float(d["dtdp"]))
        elif isinstance(d, dict):             # a Stop served nothing: no accepted step rests on it
            self._no.append(p)

    # ── accepted nodes (solve._curve_end_monitor) ──────────────────────────────────────────────────────────────
    def first(self, m, y):
        no, self._no = y[1] in self._no, []
        self.end()
        if no:
            self.carry = None
        else:
            self._begin(m, y)

    def step(self, m, y0, y1):
        """The step y0 → y1 was accepted. Of the reads since y0, those whose P lies in the step's span are ones the path passes through:
        its own stages, or an earlier trial's at the same place; a rejected or landing trial's beyond the span is dropped."""
        lo, hi = sorted((y0[1], y1[1]))
        pad = SPAN_ULPS * hi
        no, self._no = any(lo - pad <= p <= hi + pad for p in self._no), []
        self._book()
        if no:
            self.end()
            self.carry = None                 # a carry waits for the stretch's first node, and only a step like this drops it
            self._begin(m, y1, behind=True)
        elif self.s0 is None:
            self._begin(m, y1, behind=True)
        elif self._last is not None and self._last[:2] == (y1[1], y1[2]):
            self._node = [m, abs(self._last[2] - self.s0) * y1[2] / self._last[3]]

    def end(self):
        self._book()
        self.s0, self._began, self._behind, self._open, self._ask = None, None, False, False, None

    def _begin(self, m, y, behind=False):
        """`behind`: after a step of the path; the node's read may then sit a few ulps past it."""
        got, s0 = self._last, self.carry
        tol = NODE_ULPS if behind else 0.0
        if got is None or abs(got[0] - y[1]) > tol * y[1] or abs(got[1] - y[2]) > tol * y[2]:
            return                            # no held read of the node itself: the next step's end is tried
        s = got[2]
        if got[4] < 0.0:                      # T on a grid line and falling with depth: the row below is the one entered
            i, j = self.read.cell_of(y[1], y[2])
            if i > 0 and y[2] == float(self.read.T[i]):
                below = self.read.cell_entropy(i - 1, j, y[1], y[2])
                s = s if below is None else below[0]
        self.s0, self._began, self._behind, self.carry = (s if s0 is None else s0), m, behind and s0 is None, None
        self._open, self._node = s0 is not None and self.carry_open, [m, abs(s - self.s0) * y[2] / got[3]]
        self.stretches += 1

    def _book(self):
        if self._node is not None and self.s0 is not None:
            if self._open:
                self.max_open = max(self.max_open, self._node[1])
            else:
                self.max_closed = max(self.max_closed, self._node[1])
        self._node = None

    # ── a landed cell edge (stepper.run, Event.move) ───────────────────────────────────────────────────────────
    def t_new(self, m, y, edge, g0):
        """The T the path continues at, or None (stays). `edge` = ("c", j) | ("r", i); g0 < 0: P or T rises through the line. The entered
        cell comes from that direction, never from the read's lookup, which gives the upper row at a T line whichever way it is crossed."""
        self._ask = None
        if self.s0 is None:
            return None
        i, j = self.read.cell_of(y[1], y[2])
        kind, n = edge
        if kind == "c":
            j = n if g0 < 0.0 else n - 1
        else:
            i = n if g0 < 0.0 else n - 1
        here = self.read.cell_entropy(i, j, y[1], y[2])
        if here is None:                      # entering a cell with no isentrope of its own: the next step ends the stretch
            self._node = None
            return None
        if self._began == m:                  # the stretch begins on this very edge: its s0 is the entered cell's, but behind a step
            left = self._left(i, j, edge, g0, y) if self._behind else None      # through the cell it leaves that cell's, as if the step
            self.s0 = here[0] if left is None else left[0]                      # had ended short of the edge
        gap = abs(here[0] - self.s0) * y[2] / here[1]
        t = self.read.t_of_entropy(i, j, y[1], self.s0, y[2])
        self._ask = (m, y[2], t, gap)
        if t is None:
            self.no_solution += 1
            self._stay()
        return t

    def _left(self, i, j, edge, g0, y):
        """(s, c_p) of the cell the path leaves at `edge`, entering (i, j); None where it has no isentrope of its own."""
        back = -1 if g0 < 0.0 else 1
        return self.read.cell_entropy(*((i, j + back) if edge[0] == "c" else (i + back, j)), y[1], y[2])

    def _stay(self):
        self._open, self._node = True, [self._ask[0], self._ask[3]]

    def moved(self, ok: bool):
        """The stepper's answer to t_new's T: taken, or refused because another live curve lies between the two T."""
        m, t0, t, _gap = self._ask
        if not ok:
            self.blocked += 1
            self._stay()
            return
        d = abs(t - t0)
        self._open, self._node = False, [m, 0.0]
        self.moves += d > 0.0
        self.max_move, self.sum_move = max(self.max_move, d), self.sum_move + d

    def report(self):
        """The layer's row in the Answer's read counts, or None where the rule had nothing to do."""
        if self.off is not None:
            return {"off": self.off}
        self._book()
        if not self.stretches:
            return None
        return {"stretches": self.stretches, "moves": self.moves, "no_solution": self.no_solution, "blocked": self.blocked,
                "max_move_K": self.max_move, "sum_move_K": self.sum_move, "max_left_K": self.max_closed,
                "max_left_open_K": self.max_open,
                **({} if self.start is None else {"start": {"s0_from": "reference column", "moved_K": self.start[0],
                                                            "left_open_K": self.start[1]}})}

    # ── a layer that starts at a reference column's T (note 20) ────────────────────────────────────────────────
    def from_column(self, evs, m, y, s0):
        """Takes the column's s0 and gives the state the layer starts at: T and T_ad together moved to s = s0 in the start's own
        cell. Where that cell has no such T, or another live curve of `evs` lies between the two T, y stays and the difference is open
        until the next edge with a solution. A start on a T line belongs to the row below when only that one has the T."""
        i, j = self.read.cell_of(y[1], y[2])
        here = self.read.cell_entropy(i, j, y[1], y[2])
        if here is None:                      # no isentrope of the read at the start: nothing to hold, as today
            return y
        t = self.read.t_of_entropy(i, j, y[1], s0, y[2])
        if t is None and i > 0 and y[2] == float(self.read.T[i]):
            t = self.read.t_of_entropy(i - 1, j, y[1], s0, y[2])
        self.carry = s0
        if t is not None:
            y_to = (*y[:2], t, y[3] + (t - y[2]), *y[4:])
            if not crosses(evs, m, y, y_to):
                self.carry_open, self.start = False, (t - y[2], 0.0)
                return y_to
        self.carry_open, self.start = True, (0.0, abs(here[0] - s0) * y[2] / here[1])
        return y


def crosses(evs, m, y, y_to) -> bool:
    """Another live curve lies between the two T at this node (stepper.run's own test for a moved T)."""
    pairs = [(ev.g(m, y), ev.g(m, y_to)) for ev in evs]
    return any(a is not None and b is not None and (a * b < 0.0 or (b == 0.0 and a != 0.0)) for a, b in pairs)


class Watch(EntropyHold):
    """The reference column's hold (note 20 §3): it follows the stretches and their s0 and never moves T, so the column stays as
    smooth as without it. `at`: m of an accepted node → the s0 valid there, or None."""

    def __init__(self, read, resume=None):
        """`resume`: (s0 or None,) of the stored node the run restarts from; None for a run from the surface."""
        super().__init__(read)
        self.at, self._resume, self._prev = {}, resume, None

    def node(self, m, y):
        """on_accept of the column's run."""
        if self._prev is not None:
            self.step(m, self._prev, y)
        elif self._resume is None:
            self.first(m, y)
        else:                                 # as the run that stored the node had it, «no stretch» included
            self.s0, self._no = self._resume[0], []
        self._prev = y
        self.at[m] = self.s0

    def t_new(self, m, y, edge, g0):
        if self.s0 is not None and self._began == m:      # begun on this very edge: the entered cell's s0, moving or not
            super().t_new(m, y, edge, g0)
            self.at[m] = self.s0
        return None


class EdgeMove:
    """Event.move of one cell-edge event: asks the view's hold of the running pass."""

    def __init__(self, view, name):
        self.view, self.edge = view, (name[0], int(name[1:]))

    def t_new(self, m, y, g0):
        return self.view.hold.t_new(m, y, self.edge, g0)

    def moved(self, ok):
        self.view.hold.moved(ok)
