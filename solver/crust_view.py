# 기록 경로 지각 카드 뷰 — ρ 는 층 선언 상수, dT/dP·용융 창·시작 곡선은 바로 안쪽 층의 집합 뷰이고 그 뷰의 고상–고상 경계는 내보내지 않음 (지각 기록 경로 등록 §1 (a1))
"""The crust card on the record route (crust record-route registration §1 (a1), D2-b).

It mirrors the legacy crust card (solve.CrustConstDensity) as BasalView mirrors BasalBaseGradient: ρ is the layer's
declared `params.density`, graded «declared»; dT/dP, the onset curves, the melt window and the band notes are the next
layer inward's assemblage view at the same (P, T), by position. It subclasses BasalView for that state logic, under its
own record id, note text and relation word. It lives outside the fall sets' read closure (registration §1 (a1)).

One difference from BasalView (r2 R3): `transitions()` drops the solid_solid kind. The crust's ρ is a constant of its
own rock, so the inward mantle assemblage's solid–solid boundaries do not apply to it: no seam, no coexistence hook."""
from __future__ import annotations

import dataclasses

from solver import material_assemblage as ma
from solver import material_view as mv
from solver import stepper as st

#: the crust layer's declared note (BasalView's counterpart, under the crust's own wording)
CRUST_NOTE = ("crust card: density declared by the layer (graded «declared»; band origin «the declared layer density»); "
              "dT/dP from the next layer inward's record {material} at the same (P, T)")


class CrustView(ma.BasalView):
    """The record-route crust card: BasalView's construction and delegation (`overlying` holds the next layer inward's
    view; the attribute name is BasalView's), its own `state` note text, and no solid–solid transition of its own.
    BasalView itself is unchanged (material_assemblage.py stays untouched, directing's (ii), 12-05)."""

    def served_state(self, p: float, t: float):
        """2-38 note 1: this view's own single-phase record's declared state."""
        from solver import served_state as ss
        return ss.single(self, self.record)

    def state(self, p: float, t: float, guess_rho=None):
        """BasalView.state's logic under the crust's wording: ρ the declared density, g and the dT/dP band, BandTrap and
        band-read marks from the inward view at the same (P, T), attributed to this record."""
        self.notes.clear()
        got = self.overlying.state(p, t)
        if isinstance(got, st.Stop):
            rec = got.record
            if isinstance(rec, mv.RecordRefusal):
                return st.Stop("refused", mv.RecordRefusal(self.material_id, p, t, rec.refusal,
                                                           f"the inward record {rec.material_id}: {rec.why}"))
            return got
        self.notes.append(mv.DeclaredNote(self.material_id, self._phase_id,
                                          CRUST_NOTE.format(material=self.overlying.material_id), mv.IN_DATA))
        self.notes.extend(dataclasses.replace(n, material_id=self.material_id, error=None, c_p_error=None,
                                              c_p_origin=None)
                          for n in got[2] if isinstance(n, mv.BandNote) and n.dtdp_error is not None)
        for n in got[2]:
            if isinstance(n, ma.BandTrap):
                self.notes.append(ma.BandTrap(self.material_id, *n[1:]))
            elif isinstance(n, ma.BandReadNote):
                self.notes.append(ma.BandReadNote(self.material_id, self._phase_id, ma.BAND_NOTE))
        return (self.density_declared, got[1], tuple(self.notes))

    def transitions(self) -> tuple:
        """The inward view's exported curves without the solid_solid kind (r2 R3): every assemblage curve is one, so on
        today's records this is empty."""
        return tuple(c for c in self.overlying.transitions() if c[1] != "solid_solid")
