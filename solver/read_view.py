# 매끄러운 읽기 보기 — 기록이 이름 붙인 조각별 매끄러운 읽기를 엔진의 보기 규약(state → ρ, dT/dP)으로 감싸고, 읽기의 사건·거절·T 점프 핀을 엔진에 넘김 (read-view 등록 rewrite/read-view/prereg-read-view.frozen.md, note 1)
"""The engine's view of a record served by its piecewise-smooth read (read-view registration §1, §4; frozen at artifacts
main 99df438b8, post-freeze note 1 at 9ff9ecaf6).

- `load(files, stamp, root)`: the read named by a record's `assemblage.read` (files, stamp). The stamp is sha256 over,
  for each file in the order written, its repo path, a NUL, its bytes, a NUL (registration §1, 68 n1). The first file
  is the read's loader module (a .py inside the repo, stamped with the rest); its `load_read(paths)` gets the other
  files' absolute paths and returns the read. A missing file or a stale stamp is `ReadUnavailable`, never a fallback.
  A module the loader newly imports from inside the repo must be one of the stamped files, or an engine module under
  solver/ outside solver/tests/ (those are bound by solve_id's solver_code_bytes). The guard sees only modules new to
  sys.modules during the load: one already imported is not re-checked. A git-ignored .py under solver/ is outside solver_code_bytes
  and so bound by neither the read stamp nor solve_id (68 on a5de93a4).
- `ReadView(read, p_stop, record_id)`: `state(p, t, guess_rho) → (ρ, dT/dP, ())` or `Stop("read_refusal", …)`;
  `events(t_index)`; per-pass counters `read_retried` (by kind) and `curve_end_steps`; the T-jump pin table (§4.5).
  A refusal is an exception whose class is named ReadRefusal and that carries `.kind` (c8's proto/inv.py); only
  RETRYABLE's kinds are retried (§4.4; note 3 §2; board 2-95). A retryable refusal surfaces at h_min, or
  at once when it is met by an accepted node's k1 read (§4.4). Any other exception escaping the read propagates: an
  engine error.
- Post-freeze note 3 (artifacts main 037775429): every forced-field read carries `pin=(zone, curve, dir)` and goes
  through `pinned_state`, which refuses «pin_unserved» itself (never forwarding the call) at a T outside the pinning
  fold's `walk_t_served_<dir>` or for a pin naming no tagged fold; `props` takes no `field`.

Imported by solver/solve.py only, so it stays outside `fall_sets.closure()` (registration §1, A2)."""
from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import inspect
import sys
from pathlib import Path

from solver import entropy_hold as eh, stepper as st

Q_MAX = 0.9                                                 # reg-coexistence note 6 step 3 (68 GO, 5b9dfac53)
RETRYABLE = frozenset({"extent", "past_deepest", "pin_unserved",    # §4.4 + note 3 §2: a trial stage outside what is built
                       "p_negative",           # board 2-95: only a trial stage can lie at P < 0 (inward from P = 0)
                       "grade_undeclared"})    # light-grid formal step 3 §2 (owner 12-07): a trial stage only probing a
#                                                cell of a grade the record does not serve retries, as «extent» does
KINDS = frozenset({"extent", "past_deepest", "cut", "invalid_state", "tjump_untagged", "p_negative", "p_nan", "field_unknown",
                   "pin_unserved", "grade_undeclared", "unserved"})
# item 3 B4 (owner 11-26 «나», post-freeze note 1): a zone the grid does not serve (outside it, or a cell with a corner
# not ok) is read on the record's own table view, graded «fallback» and marked by the accepted nodes it served; every
# other kind keeps its Stop, so a wrong value is never served
FALLBACK = frozenset({"extent", "unserved"})
#: board 2-58: the ceiling of the hand-over's carried-on rows, K: the first 50 K step above the engine's MgSiO3 liquidus where
#: that curve ends (9451.6 K at 500 GPa). Below 500 GPa rock that hot is liquid and the solid is not read; above, no curve speaks
CARRY_T_TOP = 9500.0
CARRY_NOTE = ("dT/dP and heat capacity carried on in temperature above the hand-over's last row, in a straight line (stand-in, "
              "not from a source)")


class ReadRefusal(Exception):
    """The read view's own refusal (note 3 §3: «pin_unserved» is raised here, before any call to the read)."""

    def __init__(self, kind: str, why: str):
        super().__init__(why)
        self.kind = kind


def _dir(up) -> str:
    return "up" if up else "down"


class PinGuard:
    """Note 3 §3 at run time (68 B2 on 5d3f3679): the read as the engine holds it. Every attribute is the read's own,
    except that `state` refuses, as a code error, any call with a field (keyword or positional) and no pin, however the
    call is spelled (an alias, getattr, a helper in a subpackage). Equality and hash are the read's; copy, deepcopy and
    pickle rebuild the guard around the read (68 on 1ec44fee). `isinstance(view.read, <the read's class>)` is False:
    engine code does not test the read's type (grep, 68 on 1ec44fee). Reaching past it (`._read`) is a lint error."""
    __slots__ = ("_read",)

    def __init__(self, read):
        object.__setattr__(self, "_read", read)

    def __getattr__(self, name):
        if name == "_read":
            raise AttributeError(name)
        return getattr(self._read, name)

    def __setattr__(self, name, value):
        setattr(self._read, name, value)

    def __eq__(self, other):
        return self._read == (other._read if isinstance(other, PinGuard) else other)

    def __hash__(self):
        return hash(self._read)

    def __reduce__(self):
        return (PinGuard, (self._read,))

    def state(self, p, t, *args, **kw):
        if (args or kw.get("field") is not None) and kw.get("pin") is None:
            raise TypeError("a forced-field read without pin (read-view note 3 §3): an engine code error")
        return self._read.state(p, t, *args, **kw)


class ReadUnavailable(Exception):
    """A record names a read that cannot be served: a missing file or a stale stamp (selector, A7)."""

    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail = reason, detail


def stamp_of(files, root) -> str:
    h = hashlib.sha256()
    for rel in files:
        h.update(str(rel).encode() + b"\0" + (Path(root) / rel).read_bytes() + b"\0")
    return h.hexdigest()


def load(files, stamp: str, root, registry=None):
    """The read a record names, or ReadUnavailable (never a fallback to the table). `registry`: the caller's engine
    registry, handed to the loader's load_read when its signature takes it, so a read that builds a view of a shipped
    record uses the solve's own registry rather than loading another (directing 11-21: «caller's registry first»). A
    loader without the parameter is called as before."""
    files = [str(f) for f in files]
    base = Path(root).resolve()
    bad = [f for f in files if Path(f).is_absolute() or ".." in Path(f).parts
           or not (base / f).resolve().is_relative_to(base)]
    if bad:                                     # a data-named path never leaves the repo (directing on C1)
        raise ReadUnavailable("path_outside_repo", ", ".join(bad))
    if not files[0].endswith(".py"):
        raise ReadUnavailable("loader_not_python", files[0])
    missing = [f for f in files if not (base / f).is_file()]
    if missing:
        raise ReadUnavailable("missing_file", ", ".join(missing))
    got = stamp_of(files, root)
    if got != stamp:
        raise ReadUnavailable("stale_stamp", f"declared {stamp}, files give {got}")
    path = base / files[0]
    before = set(sys.modules)
    spec = importlib.util.spec_from_file_location(f"_read_loader_{got[:12]}", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    paths = [str(base / f) for f in files[1:]]
    takes = registry is not None and "registry" in inspect.signature(mod.load_read).parameters
    read = mod.load_read(paths, registry=registry) if takes else mod.load_read(paths)
    named = {(base / f).resolve() for f in files}
    for name in set(sys.modules) - before:          # 68 n1: a module the loader pulled in from inside the root must
        fn = getattr(sys.modules[name], "__file__", None)    # be one of the stamped files
        if fn and Path(fn).resolve().is_relative_to(base) and Path(fn).resolve() not in named \
                and not (Path(fn).resolve().is_relative_to(base / "solver")
                         and not Path(fn).resolve().is_relative_to(base / "solver" / "tests")):
            raise ReadUnavailable("unstamped_module", str(Path(fn).resolve().relative_to(base)))
    return read


def _kind(e) -> str | None:
    """The refusal kind of an exception the read raised, or None when it is not a ReadRefusal."""
    if type(e).__name__ != "ReadRefusal" and not any(c.__name__ == "ReadRefusal" for c in type(e).__mro__):
        return None
    k = getattr(e, "kind", None)
    return k if k in KINDS else None


def _mark_step(pending, open_, intervals, y0, y1):
    """Item 3 B4 (ed. 2): an accepted step y0 → y1. A marked read since the previous accepted step whose P lies in
    the step's span [P(y0), P(y1)], widened by one step length each side, is one its value may rest on (a stage or node
    read; a rejected trial outside it is dropped), so the step is marked: it extends the open run, or opens one. A step
    with none closes the run. Matching by P span, not by (P, T) keys: stage reads sit off the nodes, and a node's own read
    can differ from the accepted y in the last bits (64 HOLD on c2283ca9, the 6548-reads-one-mark gap). Over-marks rather
    than misses. Shared by fallback_intervals and low_accuracy_intervals (note 2 §7). Returns (pending, open run)."""
    lo, hi = sorted((y0[1], y1[1]))
    d = hi - lo                                     # a stage point may sit past the step's end node in P: the span
    lo, hi = lo - d - 1e-12 * lo, hi + d + 1e-12 * hi   # is widened by one step length each side (over-marks)
    hits = {}
    for p, kind in pending:
        if lo <= p <= hi:
            hits[kind] = hits.get(kind, 0) + 1
    if not hits:
        return [], None
    if open_ is None:
        open_ = [min(y0[1], y1[1]), max(y0[1], y1[1]), {}]
        intervals.append(open_)
    open_[0] = min(open_[0], y0[1], y1[1])
    open_[1] = max(open_[1], y0[1], y1[1])
    for k, n in hits.items():
        open_[2][k] = open_[2].get(k, 0) + n
    return [], open_


def _flush(pending, open_, intervals):
    """The pass-end mark (ReadView.end_pass): every read still pending, at its own P range. Returns (pending, open)."""
    if not pending:
        return pending, open_
    ps = [p for p, _ in pending]
    if open_ is None:
        open_ = [min(ps), max(ps), {}]
        intervals.append(open_)
    open_[0], open_[1] = min(open_[0], *ps), max(open_[1], *ps)
    for _, k in pending:
        open_[2][k] = open_[2].get(k, 0) + 1
    return [], open_


class ReadView:
    """A record's read as the engine's view (registration §1). Built per solve; its counters and pins are per pass."""

    def __init__(self, read, p_stop: float, record_id: str, stamp: str | None = None, handover=None, p_dataset=None,
                 record=None, fallback=None, low_accuracy=(), density_factor=1.0):
        # item 3 B4k (light-grid plan note 3 §1): the constructor's inputs, for `fresh(k)`; the read, record, hand-over
        # and fallback callable are shared, never the per-view state (pins, counters, the solve's _s1_plan)
        self._inputs = dict(read=read, p_stop=p_stop, record_id=record_id, stamp=stamp, handover=handover,
                            p_dataset=p_dataset, record=record, fallback=fallback, low_accuracy=low_accuracy)
        self.density_factor = float(density_factor)   # B4k: k on every ρ props hands out; dT/dP never scaled
        self.fallback = fallback
        # item 3 B4 (directing 12-21, note 2 §7): (P_lo, P_hi, T_lo, T_hi) boxes the record's read block declares as
        # low-accuracy; a served read inside one is marked in low_accuracy_intervals, its value unchanged
        self.low_accuracy = tuple(tuple(float(x) for x in z) for z in low_accuracy)                # item 3 B4: a zero-argument callable → the record's table view or None
        self._fallback_view = None
        self.read, self.p_stop, self.material_id, self.stamp = PinGuard(read), p_stop, record_id, stamp
        self.record = record                    # light-grid formal step 2 (r2 H1 on bdae5bcd): solve_id hashes it
        # light-grid formal step 2, input item 2 (option (a)): the record's hand-over above its declared dataset top,
        # the read as the SLB side of the table's 136 → 1.5·p_dataset fade. A record that declares p_dataset with no
        # usable hand-over refuses above it, as the table does (r2 H1 on 4c973aab); no p_dataset: the read alone
        self.handover, self.p_dataset = handover, (None if p_dataset is None else float(p_dataset))
        if handover is not None and p_dataset is None:
            raise ValueError("a hand-over needs its p_dataset")
        self._rise_rows = {}
        self.pins = {}                      # curve name → field label (§4.5; filled by the T-jump hook, C3)
        #: item 3 note 14: the record's melt rule (C120), as the table view applies it; None (a view built without a
        #: record, the fixtures) serves the read's solid alone. The onset and the graze monitor key on the two names
        self.melt_variant = ((record or {}).get("assemblage") or {}).get("melt_variant")
        if self.melt_variant is not None:
            self.name, self.onset_curve_names = record_id, ("고상선",)
        self.reset_pass()

    def fresh(self, density_factor: float = 1.0) -> "ReadView":
        """B4k (plan note 3 §1, r2 N1): a pristine view at density factor `density_factor`: __init__ again on the stored
        inputs, so it carries no solve-side cache (`_s1_plan`), pin or counter from its parent."""
        return type(self)(**self._inputs, density_factor=density_factor)

    def served_state(self, p, t):
        """2-38 note 1: the read's record's single phase state (solid in the three slb records)."""
        from solver import served_state as ss
        return ss.single(self, self.record)

    # ── per pass (§1 solve.inward row; r2 B3, B6) ─────────────────────────────────────────────────────────────────
    def reset_pass(self):
        read = getattr(self, "read", None)    # pass_state runs this on a bare object, which has no read
        self.hold = eh.EntropyHold(read) if getattr(read, "cell_entropy", None) is not None else None   # item 3 note 16
        self.read_retried = {}              # kind → count of refusals returned for a stage (retried or surfaced)
        self.curve_end_steps = []           # (curve, P) of accepted steps with g None at exactly one end (§4.8)
        self.pinned_reads = 0               # note 3/4: forced-field reads served (every stage, trial ones included)
        self.pinned_continued = 0           # of them, served by the to-field's declared T continuation (t_continuation)
        self.side_events_landed = 0         # light-grid formal step 2 (d): the read's «lgside:» seam events landed
        self.grades = {}                    # light-grid formal step 3 §2: reads served by grade, every stage (and «fade»)
        self.pins = {}
        self._fb_pending = []               # item 3 B4: (P, kind) of fallback reads since the last accepted step
        self.fallback_intervals = []        # [P_from, P_to, {kind: fallback reads}] runs of accepted steps
        self._fb_open = None
        self._lg_pending = []               # item 3 note 4 §3: (P, "lower") of served grid reads with a K-graded corner
        self.lower_grade_intervals = []     # [P_from, P_to, {"lower": reads}] runs of accepted steps (the fallback rule)
        self._lg_open = None
        self._la_pending = []               # item 3 B4 §7: (P, "low_accuracy") of served reads inside a declared zone
        self.low_accuracy_intervals = []
        self._la_open = None

    @classmethod
    def pass_state(cls) -> tuple:
        """The names of the per-pass state: whatever reset_pass sets, so a new counter cannot be left out of a caller that puts
        the state back (reference_column.quiet; 64's HOLD of 12-23 on the lid's column)."""
        import types
        probe = types.SimpleNamespace()
        cls.reset_pass(probe)
        return tuple(vars(probe))

    def counts(self) -> dict:
        return {"read_retried": dict(self.read_retried), "curve_end_steps": list(self.curve_end_steps),
                "pinned_reads": self.pinned_reads, "pinned_continued": self.pinned_continued,
                "side_events_landed": self.side_events_landed, "grades": dict(self.grades),
                "fallback_intervals": [list(r[:2]) + [dict(r[2])] for r in self.fallback_intervals],
                "low_accuracy_intervals": [list(r[:2]) + [dict(r[2])] for r in self.low_accuracy_intervals],
                "lower_grade_intervals": [list(r[:2]) + [dict(r[2])] for r in self.lower_grade_intervals]}

    # ── the read, as the engine's view ──────────────────────────────────────────────────────────────────────────
    def _refusal(self, p, t, e, kind):
        if kind == "p_negative" and p != p:
            kind = "p_nan"        # board 2-95: a P that is not a number follows a read's non-finite density: a defect, never retried
        self.read_retried[kind] = self.read_retried.get(kind, 0) + 1
        return st.Stop("read_refusal", {"p": p, "t": t, "material_id": self.material_id, "kind": kind,
                                        "why": str(e), "retryable": kind in RETRYABLE})

    def _pinned(self, p, t, d):
        """note 6 step 3 / read-view §4.5: inside a jump's walk-side window [P_m, P_m + 2·band], a read whose own field
        is the jump's old field is re-read on the new field, pinned (note 3: served T only, else pin_unserved)."""
        for curve, (frm, to, pm, band, up, zone) in self.pins.items():
            if (0.0 <= p - pm <= 2.0 * band) if up else (0.0 <= pm - p <= 2.0 * band):
                if d.get("field_base", d.get("field")) == frm:     # note 4 §3: a «lower» read keeps its field here
                    return self.pinned_state(p, t, to, (zone, curve, _dir(up)))
        return d

    def fold(self, zone, curve):
        for f in (getattr(self.read, "folds", None) or []):
            if f.get("zone") == zone and f.get("curve") == curve:
                return f
        return None

    def pinned_state(self, p, t, field, pin):
        """Note 3 §2–§3: the only forced-field read. `pin` = (zone, curve, dir); the read is called only at a T inside
        the fold's walk_t_served_<dir>, else ReadRefusal «pin_unserved» (retryable), also for a pin naming no fold."""
        zone, curve, d = pin
        f = self.fold(zone, curve)
        if f is None:
            raise ReadRefusal("pin_unserved", f"pin names no tagged fold ({zone!r}, {curve!r})")
        served = f.get(f"walk_t_served_{d}")
        if served is None:
            raise ReadRefusal("pin_unserved", f"fold ({zone!r}, {curve!r}) stores no walk_t_served_{d}")
        lo, hi = float(served[0]), float(served[1])
        if not lo <= t <= hi:
            raise ReadRefusal("pin_unserved", f"pinned field {field} served only on [{lo!r}, {hi!r}] K, t {t!r}")
        got = self.read.state(p, t, field=field, pin=(zone, curve, d))
        if not isinstance(got, st.Stop):         # r2 n4 (carried to the landing): a Stop is no served read; it passes
            self._grade(got)                    # through as props' Stops do (props guards the same way, :248/:258)
        # light-grid formal step 3 §2: every read served under a record, the
        #                                         T-jump hook's direct pinned reads included (code note 1); checked
        #                                         before it is counted, so a refused read is not counted served (r2 n2)
        self.pinned_reads += 1                  # counted by the engine, not taken from the read's own log (directing)
        if isinstance(got, dict) and got.get("t_continuation"):
            self.pinned_continued += 1
        return got

    def _declared_grades(self):
        """The grades the record's read block declares (light-grid formal step 3 §1), or None: no record, or a record
        whose read block carries no `grades` (the schema requires it on a loaded record), checks nothing."""
        rd = ((self.record or {}).get("assemblage") or {}).get("read") if isinstance(self.record, dict) else None
        g = rd.get("grades") if isinstance(rd, dict) else None
        return None if g is None else frozenset(g)

    def _grade(self, d):
        """Owner 12-07 (light-grid formal step 3 §2): a read whose grade the record does not declare, or that states no
        grade, is refused «grade_undeclared» (retryable: a trial stage retries; the accepted path stops by name). A
        served read is counted under its grade, by the engine, not from the read's own log."""
        g = d.get("grade") if isinstance(d, dict) else None
        dec = self._declared_grades()
        gd = d.get("grade_base") if g == "lower" else g     # item 3 note 4 §3: K's «lower» is the waiver's grade, not the
        if dec is not None and gd not in dec:                # record's; the read's own grade (field, band) is what it declares
            raise ReadRefusal("grade_undeclared", f"grade {g!r} is not among the record's declared {sorted(dec)}")
        key = g if isinstance(g, str) else "ungraded"     # a read with no grade, under no declaration: counted apart
        self.grades[key] = self.grades.get(key, 0) + 1

    def props(self, p, t):
        """B4k: the one place ρ leaves the view (state, density and served_state read it; every branch below returns
        through here: plain, pinned, fallback, hand-over alone, fade), so k is applied once, only when ≠ 1.0, on the
        ρ that already holds the melt (item 3 note 14 §3.2, the table view's and KView's order)."""
        d = self._melted(p, t)
        if self.hold is not None:
            self.hold.saw(p, t, d, pinned=bool(self.pins))
        if self.density_factor != 1.0 and not isinstance(d, st.Stop):
            return {**d, "rho": self.density_factor * d["rho"]}
        return d

    # ── item 3 note 14: the shipped melt rule (C120) on the read's solid ──────────────────────────────────────────
    def melt_phi(self, p, t):
        """(φ, the P the melt terms read), the table view's clamp; φ = 0 for a view without a melt variant."""
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        if self.melt_variant is None:
            return 0.0, pe
        from solver import legacy_materials as lm
        return lm.silicate_melt_phi(pe, t, self.melt_variant), pe

    def _melted(self, p, t):
        """The solid of `_props` with melt mixed in by the table view's own functions, called and not copied. φ = 0: the
        solid as it is. φ ≥ 1: the liquid alone, the read not called. A fallback or delegated answer comes from the
        table view and holds its melt already. A solid without c_P cannot be mixed and refuses by name."""
        phi, pe = self.melt_phi(p, t)
        if phi <= 0.0:
            return self._props(p, t)
        from solver import legacy_materials as lm
        solid = None
        if phi < 1.0:
            solid = self._props(p, t)
            if isinstance(solid, st.Stop) or solid.get("grade") in ("fallback", "delegated"):
                return solid
            if solid.get("c_p") is None:
                return self._out_of_data(p, t, f"melt at φ = {phi:.6g}, but the read's {solid.get('grade')!r} answer "
                                               "carries no c_P to mix with (item 3 note 14 §3.5)")
        try:
            rho, g, _ = lm.silicate_melt_mix(pe, t, self.melt_variant, *((None,) * 3 if solid is None else
                                                                         (solid["rho"], solid["dtdp"], solid["c_p"])))
        except lm.eos.PhaseGap as e:                             # RTpress's own refusal, named as the table view names it
            return self._out_of_data(p, t, f"RTpress liquid: {e}")
        key = "liquid" if solid is None else "melt"
        self.grades[key] = self.grades.get(key, 0) + 1           # counted beside the solid's own grade, as «fade» is
        base = {"field": "liquid", "grade": "liquid"} if solid is None else solid
        return {**base, "rho": rho, "dtdp": g, "c_p": None, "alpha": None, "K_T": None, "phi": phi}

    def onset_curves(self, p, t) -> list:
        if self.melt_variant is None:
            return []
        from solver import legacy_materials as lm
        return lm.silicate_solidus_onset(p, t, self.melt_variant)

    def typed_notes(self, p, t) -> tuple:
        """The melt notes the table view gives with its state, on the channel a non-record view has (material_notes)."""
        if self.melt_variant is None:
            return ()
        from solver import legacy_materials as lm, material_assemblage as ma, material_view as mv
        phi, pe = self.melt_phi(p, t)
        liquid = mv.DeclaredNote(self.material_id, ma.PHASE_ID, ma.LIQUID_ALONE_NOTE, mv.IN_DATA) if phi >= 1.0 else None
        return tuple(n for n in (lm.melt_grade_note(self.material_id, pe), liquid,
                                 lm.window_seam_note(self.material_id, pe, t, self.melt_variant)) if n is not None)

    def _props(self, p, t):
        if self.handover is None and self.p_dataset is not None and p > self.p_dataset:
            return self._out_of_data(p, t, f"above the SLB dataset top {self.p_dataset / 1e9:g} GPa (declaration §4); "
                                           "the taper to the hand-over is not built yet (registration §3.4, note 2)")
        if self.handover is not None and p >= 1.5 * self.p_dataset:
            d = self._handover_only(p, t)                       # above the fade: the hand-over alone, the read not called
            if not isinstance(d, st.Stop):                      # the hand-over's own grade, not the record's: counted,
                self.grades[d["grade"]] = self.grades.get(d["grade"], 0) + 1   # never checked (step 3 §2)
            return d
        if self.handover is not None and p > self.p_dataset:
            why = self._rise_check(t)
            if why is not None:
                return self._out_of_data(p, t, why)
        try:
            d0 = self.read.state(p, t)
            d = self._pinned(p, t, d0) if self.pins else d0
            if d is d0 and not isinstance(d, st.Stop):          # a read _pinned replaced was graded in pinned_state
                self._grade(d)                                  # plain and fade reads alike, by the read's grade (r2 H2)
        except Exception as e:                                  # noqa: BLE001 — classified below, others re-raised
            kind = _kind(e)
            if kind is None:
                raise
            if kind in FALLBACK and self.fallback is not None:
                return self._fallback(p, t, e, kind)
            return self._refusal(p, t, e, kind)
        if self.low_accuracy and not isinstance(d, st.Stop):
            self._low_accuracy(p, t)
        if isinstance(d, dict) and d.get("lower_grade"):        # note 4 §3: marked whatever its key (fallback never gets here)
            self._lg_pending.append((p, "lower"))
        if self.handover is not None and p > self.p_dataset and not isinstance(d, st.Stop):
            self.grades["fade"] = self.grades.get("fade", 0) + 1
            return self._fade(p, t, d)
        return d

    def _low_accuracy(self, p, t):
        for p0, p1, t0, t1 in self.low_accuracy:
            if p0 <= p <= p1 and t0 <= t <= t1:
                self._la_pending.append((p, "low_accuracy"))
                return

    def _fallback(self, p, t, e, kind):
        """Item 3 B4: the record's table view at (p, t), graded «fallback», counted under that key and not checked
        against the record's declared grades (the hand-over precedent). The table view's own Stop is returned as is:
        no second fallback. No table view: the read's refusal, as before."""
        fv = self.table_view()
        if fv is None:
            return self._refusal(p, t, e, kind)
        g = fv.state(p, t)
        if isinstance(g, st.Stop):
            return g
        self._fb_pending.append((p, kind))
        self.grades["fallback"] = self.grades.get("fallback", 0) + 1
        return {"rho": float(g[0]), "dtdp": float(g[1]), "c_p": None, "alpha": None, "K_T": None,
                "field": f"fallback:{fv.material_id}", "grade": "fallback", "fallback_kind": kind, "why": str(e)}

    def table_view(self):
        """The record's own table view (the fallback's), built once and kept; None where the view has no fallback source."""
        if self._fallback_view is None and self.fallback is not None:
            self._fallback_view = self.fallback()
        return self._fallback_view

    def _note_fallback(self, y0, y1):
        self._fb_pending, self._fb_open = _mark_step(self._fb_pending, self._fb_open, self.fallback_intervals, y0, y1)

    def end_pass(self):
        """Item 3 B4 (64 HOLD on 59c54fc0): reads left pending after the pass's last accepted step, such as F's end
        density (solve._inward reads the bottom layer's view at the end state), are marked at their own P: they extend
        the open run, or open one [min P, max P]. with_counts calls it once per pass, before it reads the intervals."""
        self._fb_pending, self._fb_open = _flush(self._fb_pending, self._fb_open, self.fallback_intervals)
        self._la_pending, self._la_open = _flush(self._la_pending, self._la_open, self.low_accuracy_intervals)
        self._lg_pending, self._lg_open = _flush(self._lg_pending, self._lg_open, self.lower_grade_intervals)

    def _note_low_accuracy(self, y0, y1):
        self._la_pending, self._la_open = _mark_step(self._la_pending, self._la_open, self.low_accuracy_intervals,
                                                     y0, y1)

    # ── light-grid formal step 2, input item 2, option (a): the hand-over above the declared dataset top ──────────
    def _out_of_data(self, p, t, why):
        from solver import material_view as mv
        return st.Stop("refused", mv.RecordRefusal(self.material_id, p, t, "input.material_out_of_data", why))

    def _handover_only(self, p, t):
        top = getattr(self.handover, "ts", (float("inf"),))[-1]
        th, why = self.handover.thermal(p, t) if t <= top else self._carried(p, t)
        if th is None:
            return self._out_of_data(p, t, f"{self.handover.material_id}: {why}")
        return {"rho": self.handover.rho(p), "dtdp": th[0], "c_p": th[1], "alpha": None, "K_T": None,
                "field": f"handover:{self.handover.material_id}", "grade": "handover" if t <= top else "handover_carried_t",
                "taper_w": 1.0}

    def _carried(self, p, t):
        """Board 2-58, a stand-in until a published equation replaces it: above the hand-over's last T row its dT/dP and c_P
        are the line through its last two rows, up to CARRY_T_TOP. In HandOver.thermal's form: (values, None) or (None, why)."""
        t0, t1 = self.handover.ts[-2:]
        if not t <= CARRY_T_TOP:
            return None, (f"above the stand-in's ceiling {CARRY_T_TOP:g} K (its rows end at {t1:g} K and are carried on in a "
                          "line)")
        a, why = self.handover.thermal(p, t0)
        b, why = (None, why) if a is None else self.handover.thermal(p, t1)
        if b is None:
            return None, why
        w = (t - t1) / (t1 - t0)
        return (b[0] + w * (b[0] - a[0]), b[1] + w * (b[1] - a[1])), None

    def carried_read(self, p, t):
        """Board 2-58 (material_notes): how far above the hand-over's last T row the read at (P, T) is, {p, t, above_k}; None where
        it is not, or where the rock is wholly liquid and the solid was not read."""
        if self.handover is None or p < 1.5 * self.p_dataset or not t > self.handover.ts[-1] or self.melt_phi(p, t)[0] >= 1.0:
            return None
        return {"p": p, "t": t, "above_k": t - self.handover.ts[-1]}

    def _fade(self, p, t, d):
        """material_assemblage `_blend`'s forms with the read as the SLB side: w the same smoothstep in P, ρ by the
        V-blend, dT/dP and c_P linear; no 136 GPa match shift (both sides of the match are the read)."""
        from solver import material_assemblage as ma
        p_end = 1.5 * self.p_dataset
        w = ma._smoothstep((p - self.p_dataset) / (p_end - self.p_dataset))
        rho_h = self.handover.rho(p)
        th, why = self.handover.thermal(p, t)
        if th is None:
            return self._out_of_data(p, t, f"{self.handover.material_id}: {why}")
        dtdp_h, cp_h, _band = th
        rho = 1.0 / ((1.0 - w) / d["rho"] + w / rho_h)
        cp = d.get("c_p")
        return {**d, "rho": rho, "dtdp": (1.0 - w) * d["dtdp"] + w * dtdp_h,
                "c_p": None if cp is None else (1.0 - w) * cp + w * cp_h, "alpha": None, "K_T": None, "taper_w": w}

    def _rise_check(self, t):
        """Note 7 §5 on the read: None if the zone's blended ρ rises with P along the read's two T rows around t, at the
        read's own P nodes in [p_dataset, 1.5·p_dataset] and their geometric midpoints; else the table's refusal text.
        Found once per row; the zone's internal reads leave no count or pin behind."""
        import bisect
        import math
        ts = [float(v) for v in self.read.T]
        ps = [math.exp(float(v)) for v in self.read.x]
        ib = min(max(bisect.bisect_right(ts, t) - 1, 0), len(ts) - 2)
        for kb in (ib, ib + 1):
            if kb not in self._rise_rows:
                row = ts[kb]
                nodes = [q for q in ps if self.p_dataset <= q <= 1.5 * self.p_dataset]
                xs = sorted(set(nodes) | {math.sqrt(a * b) for a, b in zip(nodes, nodes[1:])})
                why, last = None, None
                for q in xs[1:]:
                    try:
                        got = self._fade(q, row, self.read.state(q, row))
                    except Exception as e:                      # noqa: BLE001 — a refusal there is the read's own
                        if _kind(e) is None:
                            raise
                        continue
                    if isinstance(got, st.Stop):
                        continue
                    if last is not None and not got["rho"] > last:
                        why = (f"ρ does not rise with P across the taper zone (§3.4's load check) at T row {row:g} K "
                               f"(note 7 §5)")
                        break
                    last = got["rho"]
                self._rise_rows[kb] = why
            if self._rise_rows[kb] is not None:
                return self._rise_rows[kb]
        return None

    def state(self, p, t, guess_rho=None):
        d = self.props(p, t)
        return d if isinstance(d, st.Stop) else (d["rho"], d["dtdp"], ())

    def density(self, p, t):
        d = self.props(p, t)
        return d if isinstance(d, st.Stop) else d["rho"]

    def porosity(self, p):
        return 0.0

    def events(self, t_index: int = 2, conductive: bool = False):
        """The read's curve and seam events (§4.3), each recording its t_index (note 6 step 1b). A tagged curve (its
        Event.tag {curve, zone, tagged: True}) gets the engine's T-jump hook, built here from the tag and rd.folds
        (§4.5): the read constructs no protocol object. `conductive`: the lid's T_ad set (renamed «:ad» by the caller),
        whose jump shifts T_ad only. The melt curve's seams and onset (item 3 note 14 §3.7) join every set but that one;
        the onset watches T_ad, y[2], which a lid does not step (lid registration §2), so t_index 3 has none, as the
        table view's."""
        if conductive and "conductive" in inspect.signature(self.read.events).parameters:
            evs = list(self.read.events(t_index=t_index, conductive=True))   # light-grid formal step 2: the lid's T_ad
        else:                                                                # set takes no side events (block 6)
            evs = list(self.read.events(t_index=t_index)) if t_index != 2 else list(self.read.events())
        out = []
        for ev in evs:
            ev = dataclasses.replace(ev, t_index=t_index)
            tag = ev.tag or {}
            if tag.get("side"):
                ev = dataclasses.replace(ev, level=tag["line"], line=t_index == 2)      # the lid marks its own (near_lines)
            if tag.get("side") and self.hold is not None and t_index == 2 and not conductive:     # item 3 note 16
                ev = dataclasses.replace(ev, move=eh.EdgeMove(self, ev.name.split(":", 1)[1]))
            if tag.get("tagged"):
                ev = dataclasses.replace(ev, coexist=TJumpHook(self, tag.get("zone"), tag.get("curve"), conductive))
            out.append(ev)
        if self.melt_variant is not None and not conductive:
            from solver import events as ev_
            out += [dataclasses.replace(e, tag={"melt": True}) for e in ev_.seam_events_of_curves(self)
                    + (ev_.onset_events(self, self.p_stop) if t_index == 2 else [])]
        return tuple(out)

    def note_step(self, live, x0, y0, x1, y1):
        """§4.8: an accepted step at which a live curve's g is None at exactly one end. A read's side events (tag «side»,
        light-grid formal step 2) are band-cell edge lines, not curves, so their g None off the edges is no curve end.
        Item 3 B4: the accepted step marks or ends a fallback run."""
        if self._fb_pending or self._fb_open is not None:
            self._note_fallback(y0, y1)
        if self._la_pending or self._la_open is not None:
            self._note_low_accuracy(y0, y1)
        if self._lg_pending or self._lg_open is not None:        # item 3 note 4 §3: K-graded reads, the same rule
            self._lg_pending, self._lg_open = _mark_step(self._lg_pending, self._lg_open, self.lower_grade_intervals, y0, y1)
        for ev in live:
            if (ev.tag or {}).get("side") or (ev.tag or {}).get("melt"):     # nor is the melt curve one of the read's
                continue
            g0, g1 = ev.g(x0, y0), ev.g(x1, y1)
            if (g0 is None) != (g1 is None):
                self.curve_end_steps.append((ev.name, y1[1]))


class TJumpHook:
    """The engine's T-jump hook on a tagged curve (read-view §4.5, reg-coexistence note 6): the read gives the jump
    (rd.t_jump) and the stored max|dP_b/dT| and walk reach (rd.folds); the engine computes the band, checks q and the
    reach, and pins the new field in the view until the stepper releases it (curve's own g) or a run starts."""

    def __init__(self, view, zone, curve, conductive=False):
        self.view, self.zone, self.curve, self.conductive = view, zone, curve, conductive

    def _fold(self):
        f = self.view.fold(self.zone, self.curve)
        if f is None:
            raise st.TJumpRefusal(f"refused: no stored fold for tagged curve {self.curve!r} in zone {self.zone!r}")
        return f

    def t_jump(self, m, y, upward):
        p, t_ad = y[1], y[2]
        try:
            got = dict(self.view.read.t_jump(p, t_ad, self.zone, self.curve, upward))
        except Exception as e:                                  # noqa: BLE001 — a ReadRefusal by kind; others re-raised
            if _kind(e) is None:
                raise
            raise st.TJumpRefusal(f"refused: read t_jump {_kind(e)}: {e}") from e
        fold = self._fold()
        d = _dir(upward)
        to_f = fold.get(f"to_field_{d}")            # note 3 §1: the direction convention checked at every jump
        if to_f is None or to_f != got.get("to"):
            raise st.TJumpRefusal(f"refused: fold direction mismatch, crossing {d}: fold to_field_{d} {to_f!r}, "
                                  f"t_jump to {got.get('to')!r}")
        k = fold.get("dPb_dT_max_Pa_per_K")
        if k is None:
            raise st.TJumpRefusal(f"refused: fold {self.curve!r} stores no dPb_dT_max_Pa_per_K")
        k = abs(float(k))
        moved = abs(got["dT"]) * k
        try:
            q = k * abs(self.view.pinned_state(p, got["T_new"], got["to"], (self.zone, self.curve, d))["dtdp"])
        except Exception as e:                                  # noqa: BLE001 — as above
            if _kind(e) is None:
                raise
            if _kind(e) == "pin_unserved":                       # note 3 §3: the open residual class (note 7a)
                raise st.TJumpRefusal(f"refused: pin_unserved at T_new: {e}") from e
            raise st.TJumpRefusal(f"refused: read state at T_new {_kind(e)}: {e}") from e
        if not q < Q_MAX:
            raise st.TJumpRefusal(f"refused: path near-tangent to tip curve, q {q:.4g} ≥ {Q_MAX}")
        band = moved / (1.0 - q)
        reach = fold.get(f"walk_reach_pa_{d}")           # note 3 §1: per crossing direction, no single key
        if reach is None or not 2.0 * band <= float(reach):
            raise st.TJumpRefusal(f"refused: walk reach short, crossing {d}: 2·band {2.0 * band:.6g} Pa > "
                                  f"walk_reach_pa_{d} {reach!r}")
        self.view.pins[self.curve] = (got["from"], got["to"], p, band, upward, self.zone)
        got.update(dpb_dt_max=k, moved_pa=moved, path_curve_ratio=q, band_pa=band,
                   shift=(2,) if self.conductive else (2, 3))
        return got

    def release(self):
        self.view.pins.pop(self.curve, None)

    def run_start(self):
        self.view.pins.pop(self.curve, None)

    def enter(self, m, y):                              # never reached: the stepper decides the jump before enter
        return st.CoexistRecord("sharp", {"reason": "tjump_hook_enter"})


def is_read_view(view) -> bool:
    return isinstance(view, ReadView)


def with_counts(out_or_stop, views):
    """§1 (r2 B3, B6): the pass's read counters on its PassOut or on its Stop's state, summed over its ReadViews.
    `_at` adds the reached state only when a Stop has none, so the counts are added in both cases (r2 n on rev 5)."""
    rvs = [v for v in views.values() if isinstance(v, ReadView)]
    if not rvs:
        return out_or_stop
    tot = {"read_retried": {}, "curve_end_steps": [], "pinned_reads": 0, "pinned_continued": 0, "side_events_landed": 0,
           "grades": {}, "fallback_intervals": {}, "low_accuracy_intervals": {}, "lower_grade_intervals": {}}
    hold = {k: h for k, v in views.items() if isinstance(v, ReadView) and v.hold is not None and (h := v.hold.report())}
    if hold:                                    # item 3 note 16: per layer, what the entropy rule did
        tot["entropy_hold"] = hold
    for v in rvs:
        v.end_pass()                            # item 3 B4: reads after the last accepted step (F's end density)
        for k, n in v.grades.items():           # light-grid formal step 3 §2: the Answer's read_counts note (r2 H1)
            tot["grades"][k] = tot["grades"].get(k, 0) + n
        tot["side_events_landed"] += v.side_events_landed
        tot["pinned_reads"] += v.pinned_reads
        tot["pinned_continued"] += v.pinned_continued
        for k, n in v.read_retried.items():
            tot["read_retried"][k] = tot["read_retried"].get(k, 0) + n
        tot["curve_end_steps"] += v.curve_end_steps
        if v.fallback_intervals:                # item 3 B4: per record, P runs of accepted fallback nodes
            tot["fallback_intervals"].setdefault(v.material_id, []).extend(
                [list(r[:2]) + [dict(r[2])] for r in v.fallback_intervals])
        if v.low_accuracy_intervals:            # note 2 §7: per record, P runs of accepted reads in a declared zone
            tot["low_accuracy_intervals"].setdefault(v.material_id, []).extend(
                [list(r[:2]) + [dict(r[2])] for r in v.low_accuracy_intervals])
        if v.lower_grade_intervals:             # item 3 note 4 §3: per record, P runs of accepted reads on K-graded cells
            tot["lower_grade_intervals"].setdefault(v.material_id, []).extend(
                [list(r[:2]) + [dict(r[2])] for r in v.lower_grade_intervals])
    if isinstance(out_or_stop, st.Stop):
        return dataclasses.replace(out_or_stop, state={**(out_or_stop.state or {}), **tot})
    out_or_stop.read_counts = tot
    return out_or_stop
