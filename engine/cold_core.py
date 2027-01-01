# 핵이 맨틀 단열선보다 찬 동안 핵 위에 생기는 안 섞이는 층을 제 격자에서 푸는 곳 — 두께는 격자가 낸 열흐름에서 나옴 (보드 2-86)
"""The still layer above a core colder than the mantle's adiabat (board 2-86).

Samuel+ 2021 eq. 17 is the law of a layer that a hot core makes unstable. Below the adiabat the rock on the core is
stable: it conducts, with the mantle's own heat in it, and what reaches the adiabat is stirred away. So

    dT/dt = κ (1/r²) ∂/∂r (r² ∂T/∂r) + H/(ρ c),   T = T_c on the core,   T ≤ T_ad,

on a grid that grows out from the core, implicit in time. The stirred part is every node from the first one that reaches
the adiabat. The engine takes two things from the grid: the heat flow out of the core, and the height where the stirred
mantle begins, read between nodes. No thickness and no clock is chosen. An empty layer is a state of its own.
"""
from __future__ import annotations

import math

NODES = 400
SUBSTEPS = 4                           # implicit steps in one step of the run
FIRST_CELL = 0.1                       # of √(κ · the first step's length)
DEPTH_FRACTION = 0.98                  # the grid's end, of the convecting shell at the layer's first birth


class CoreLayer:
    """`preview` solves one step on trial, `commit` takes the last one solved, `empty` stirs the layer away."""

    def __init__(self, *, r_c: float, k: float, rho: float, cp: float, depth: float, first_step_s: float):
        self.k, self.rc, self.kappa = k, rho * cp, k / (rho * cp)
        z0, n = FIRST_CELL * math.sqrt(self.kappa * first_step_s), NODES + 1
        q = (DEPTH_FRACTION * depth / z0) ** (1.0 / (NODES - 1))
        self.z = [0.0] + [z0 * q ** i for i in range(NODES)]
        r = [r_c + z for z in self.z]
        f = [0.5 * (a + b) for a, b in zip(r, r[1:])]
        self.h = [b - a for a, b in zip(self.z, self.z[1:])]
        self.g = [(x / r_c) ** 2 / h for x, h in zip(f, self.h)]                # face area over cell width, per core area
        edges = [r_c, *f, r[-1]]
        self.v = [(b ** 3 - a ** 3) / (3.0 * r_c ** 2) for a, b in zip(edges, edges[1:])]      # volume, per core area
        self.n = n
        self.t, self.top, self.store, self.trial = None, 0, 0.0, None

    def empty(self) -> float:
        """Stirs the layer away; returns the heat it lacked against the adiabat, J per m² of core."""
        left, self.t, self.top, self.store, self.trial = self.store, None, 0, 0.0, None
        return left

    @property
    def reach(self) -> float:
        """The grid's own height (m): a layer that gets there has outgrown it."""
        return self.z[-1]

    def preview(self, dt: float, t_c: float, base: float, slope: float, heat: float) -> tuple:
        """One step of `dt` s with the core held at `t_c`. `base` is the adiabat on the core, `slope` its fall per metre
        upwards, `heat` in W/m³. Returns (the mean heat flow out of the core, W/m²; the height where the stirred mantle
        begins, m; the rate of `store`, W per m² of core)."""
        n, v = self.n, self.v
        ad = [base - slope * z for z in self.z]
        t = ad[:] if self.t is None else [min(a, b) for a, b in zip(self.t[:self.top + 1], ad)] + ad[self.top + 1:]
        h = dt / SUBSTEPS
        c, src = [h * self.kappa * g for g in self.g], h * heat / self.rc
        up, w = [0.0] * n, [1.0] * n                         # the sweep's factors: the matrix is the same in every substep
        for i in range(1, n - 1):
            w[i] = 1.0 / (v[i] + c[i - 1] + c[i] - c[i - 1] * up[i - 1])
            up[i] = c[i] * w[i]
        lean, top, height = 0.0, n - 1, self.z[-1]
        for _ in range(SUBSTEPS):
            d = [t_c] * n
            for i in range(1, n - 1):
                d[i] = ((t[i] + src) * v[i] + c[i - 1] * d[i - 1]) * w[i]
            x = [ad[-1]] * n
            for i in range(n - 2, -1, -1):
                x[i] = d[i] + up[i] * x[i + 1]
            top = next((i for i in range(1, n) if x[i] >= ad[i]), n - 1)
            under, over = ad[top - 1] - x[top - 1], x[top] - ad[top]
            height = self.z[top - 1] + (self.h[top - 1] * under / (under + over) if under + over > 0.0 else 0.0)
            t = x[:top] + ad[top:]
            lean += (t[1] - t[0]) / self.h[0]
        store = self.rc * math.fsum(a * (b - e) for a, b, e in zip(v, t, ad))
        self.trial = (t, top, store)
        return -self.k * lean / SUBSTEPS, height, (store - self.store) / dt

    def commit(self) -> None:
        if self.trial is not None:
            (self.t, self.top, self.store), self.trial = self.trial, None
