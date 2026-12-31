# 136 GPa 위 암석 기록(silicate_ppv_sakai2016)을 읽음 — 미리 지은 표에서 밀도·dT/dP·비열을 읽어 아래 암석에 맞춘 배율 하나를 곱하고 나눔 (보드 2-99)
"""Board 2-99 (artifacts pc/item3/above-136/scaled/registration.frozen.md): rock above a rock record's dataset top.

- The record is Sakai et al. 2016's ab initio fit of post-perovskite; its generator (engine/tools/gen_deep_rock.py) lays the fit out
  on a grid of ln P and T. The engine reads the table, never the formula.
- One factor per rock record brings the fit's density to that record's at the join. The density is multiplied by it and the heat
  capacity divided, so that α·T/(ρ·c_P) stays dT/dP.
- `at(p, t)` is the one read: ((ρ, dT/dP, c_P), None) or (None, why). ReadView mixes it with the rock below or serves it alone.

Imported by solver/solve.py and solver/material_notes.py only, so it stays outside `fall_sets.closure()`."""
from __future__ import annotations

import bisect
import math

from solver.material_assemblage import cubic2

FIELDS = ("rho", "dtdp", "c_p")
NOTE = ("Rock above 136 GPa: Sakai et al. 2016, ab initio fit for iron-free post-perovskite; from 136 to 204 GPa mixed with the rock "
        "table below, above that alone. Its density is multiplied by {factor:.4f} to meet the rock below it; that factor is our own "
        "step, not the source's.")
PAST_NOTE = ("Read past the range of its source ({p:g} GPa, {t:g} K): the formula is carried on. Published fits differ by up to 1200 K "
             "at the base of the mantle of a rock planet of 10 Earth masses.")


class DeepRock:
    """The record as one rock record reads it: `rock_id` picks the factor."""

    def __init__(self, record, table, rock_id: str):
        self.material_id, self.record, self.rock_id = record["id"], record, rock_id
        block = record["fit_table"]
        self.factor = float(next(f for f in block["factors"] if f["rock"] == rock_id)["factor"]["value"])
        self.source_p, self.source_t = float(block["source_range"]["p_max"]), float(block["source_range"]["t_max"])
        self.ps, self.ts = [float(p) for p in table["p"]], [float(t) for t in table["t"]]
        self.lnps = [math.log(p) for p in self.ps]
        self._cols = [table[f] for f in FIELDS]              # each [ia][ib], P first
        self._memo = (None, None)

    def at(self, p, t):
        """((ρ, dT/dP, c_P), None) at (P, T), or (None, why) outside the table. A P or T that is no number is outside."""
        if not self.ts[0] <= t <= self.ts[-1]:
            return None, f"{t:g} K is outside its rows, {self.ts[0]:g} to {self.ts[-1]:g} K"
        if not self.ps[0] <= p <= self.ps[-1]:
            return None, f"{p / 1e9:g} GPa is outside its table, {self.ps[0] / 1e9:g} to {self.ps[-1] / 1e9:g} GPa"
        if self._memo[0] != (p, t):
            x = math.log(p)
            ia = min(max(bisect.bisect_left(self.lnps, x) - 1, 0), len(self.lnps) - 2)
            ib = min(max(bisect.bisect_right(self.ts, t) - 1, 0), len(self.ts) - 2)
            rho, dtdp, c_p = (cubic2(x, t, self.lnps, self.ts, (lambda a, b, c=c: c[a][b]), ia, ib) for c in self._cols)
            self._memo = ((p, t), (rho * self.factor, dtdp, c_p / self.factor))
        return self._memo[1], None

    def past_source(self, p, t) -> float:
        """How far (P, T) lies past the source's own range, as the larger of the two ratios less one; ≤ 0 inside it."""
        return max(p / self.source_p, t / self.source_t) - 1.0
