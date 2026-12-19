# 기록 경로 맨틀 밀도 인자 k 뷰 — AssemblageView 의 하위 클래스로, ρ 를 내주는 세 곳(state 의 반환·_term_notes 와 _taper_term_notes 가 단 BandNote 의 ρ 척도 k·max(ρ_s, F_ρ))에서만 k≠1 일 때 곱하고 나머지는 그대로 물려받음 (지각 기록 경로 등록 사후 노트, 지휘석 12-05 (ii))
"""The mantle density factor k on the record route, as a subclass of the assemblage view (crust record-route registration
6508139b §1 (a2) and §1.3, as amended by directing's choice (ii) on 12-05: the field lives on a subclass in this module, so
material_assemblage.py, whose bytes the tables' closure_terms build-time check is pinned to, stays untouched).

A KView *is* an AssemblageView: every attribute, method, cache, isinstance answer and family label is the base's own, with
no forwarding. It adds:
- `density_factor` (default 1.0) and its own constructor inputs, so `fresh(k)` builds a pristine view of the same
  record, table, T_pot, P limits and hand-over (r2 H9/H10: never a copy of a used view);
- three overrides, each multiplying only when k != 1.0, so the default takes no branch and is bit-identical by
  construction:
  - `state`: the returned ρ (both of the base's returns, the liquid-alone one and the normal one), after the melt mix;
    `density` and `dtdp` read `state`, so they follow;
  - `_term_notes`: the ρ entry of the BandNote scales it appends becomes k·max(ρ_s, F_ρ), i.e. k times the k = 1
    scale, so the absolute ρ band («term × scale») is k·ρ's (frozen §1 (a2) site 3, r2 R2; directing's ruling on 68's
    H2 on code note 1: the floor scales too), at P ≤ p_dataset;
  - `_taper_term_notes`: the same in the taper zone above p_dataset (r2 H1 on note 1: the base's `_term_notes`
    returns early there, and the zone's read builds its own term notes).
  The «isentrope closure» note those two append (`_closure_note`) carries the constant 1.0 as its ρ entry and is left
  alone.
The third ρ site is coexist.side_rho (a closure module; ×v.density_factor). dT/dP, g, c_P, s, the s path, phase and band
decisions, transitions and the hand-over are the base's, unscaled. The internal `_read`, its memo, the ρ repair and the
fall-set intervals are the base's and stay unscaled: they see what the sets were built on."""
from __future__ import annotations

import dataclasses

from solver import material_assemblage as ma
from solver import stepper as st


class KView(ma.AssemblageView):
    """An AssemblageView whose handed-out ρ is k·ρ (crust record-route §1 (a2), amended (ii))."""

    def __init__(self, record, table, t_pot: float, p_stop: float = 0.0, p_floor: float = 0.0, handover=None,
                 density_factor: float = 1.0):
        #: the constructor's own inputs, for `fresh`; only immutable inputs are shared by a fresh view: the record
        #: mapping, the registry-owned table and the hand-over (a HandOver sets every attribute in its __init__ and
        #: none after, so it holds no per-pass state)
        self._inputs = (record, table, t_pot, p_stop, p_floor, handover)
        self.density_factor = float(density_factor)
        super().__init__(record, table, t_pot, p_stop, p_floor, handover)

    def fresh(self, density_factor: float = 1.0) -> "KView":
        """A pristine view at density factor `density_factor`: `__init__` again on the stored inputs, so it carries
        none of the per-view state a pass or the solver set (`_s1_plan`, `_a4_band`, coexist's `_marks` /
        `_read_memo`), and its coexistence Segments will read its own k (r2 H9/H10)."""
        return type(self)(*self._inputs, density_factor=density_factor)

    def served_state(self, p: float, t: float):
        """2-38 note 1: this view's own single-phase record's declared state."""
        from solver import served_state as ss
        return ss.single(self, self.record)

    def state(self, p: float, t: float, guess_rho=None):
        got = super().state(p, t, guess_rho)
        if self.density_factor != 1.0 and not isinstance(got, st.Stop):   # sites 1 and 2: k on the final ρ
            return (self.density_factor * got[0], got[1], got[2])
        return got

    def _scale_rho_entries(self, n0: int) -> None:
        """k × the ρ entry of every BandNote scale appended since index n0, except the closure note's constant 1.0."""
        k = self.density_factor
        for i in range(n0, len(self.notes)):
            n = self.notes[i]
            sc = getattr(n, "scale", None)
            if isinstance(n, ma.mv.BandNote) and sc is not None and n.edge != ma.CLOSURE_NOTE[0]:
                self.notes[i] = dataclasses.replace(n, scale=(k * sc[0],) + tuple(sc[1:]))

    def _term_notes(self, p, t, rho_s, g_s, cp_s):
        n0 = len(self.notes)
        out = super()._term_notes(p, t, rho_s, g_s, cp_s)
        if self.density_factor != 1.0:                  # site 3: ρ scale k·max(ρ_s, F_ρ) (frozen site 3; 68 H2)
            self._scale_rho_entries(n0)
        return out

    def _taper_term_notes(self, w, ib, rho, dtdp, cp):
        n0 = len(self.notes)
        out = super()._taper_term_notes(w, ib, rho, dtdp, cp)
        if self.density_factor != 1.0:                  # site 3b: the taper zone's, likewise (r2 H1 on note 1)
            self._scale_rho_entries(n0)
        return out


def view(record, table, t_pot, p_stop=0.0, p_floor=0.0, handover=None, density_factor=1.0) -> KView:
    """ma.view's counterpart: the record route's assemblage view, at density factor `density_factor`."""
    return KView(record, table, t_pot, p_stop, p_floor, handover, density_factor)
