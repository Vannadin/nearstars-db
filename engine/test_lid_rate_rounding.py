# 보드 2-84 시험 — 뚜껑 두께 변화율 Ḋ_l 의 찾기가 제 반올림 안에서 멈추면 받고, 그 밖에서 멈추거나 NaN 이 끼면 전과 같이 «잃음» 인지
"""Registration `pc/ea-kernel/2-84/registration.frozen.md` (artifacts), lines C2 to C5. Two stored stages of the made-up Venus
start (solidus, Λ 5, 1850 K) that the search lost before the board: at 2.224 Gyr crust reaches the lid base, at 0.948 Gyr
it does not. Their inputs are in test_fixtures/lid_rate_stages.json, so no history is run. Whether the stored search meets
its line by luck depends on the machine, so the line is set to 0 where the give-up itself is tested.
Run: python test_lid_rate_rounding.py"""
import contextlib
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import fold_track as ft                # noqa: E402
import samuel_lid as sl                # noqa: E402
import thermal_ale as ta               # noqa: E402

NAN = float("nan")
bad = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    bad += not ok
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


class Stage:
    """One stored stage: the arguments of `_lid_stage`, and g(Ḋ), R(Ḋ) written here from the registration."""

    def __init__(self, d: dict):
        self.s = SimpleNamespace(r_p=d["r_p"], r_c=d["r_c"], e_star=d["e_star"], lam=d["lam"], opt=d["opt"], body=d["body"],
                                 basal=None, mantle=SimpleNamespace(params=d["mantle"]), lid=SimpleNamespace(params=d["lid_params"]))
        self.lid = sl.LidGrid(d["lid"]["n"], r_p=d["lid"]["r_p"], t_s=d["lid"]["t_s"], rho_m=1.0, c_m=1.0, k_m=1.0, rho_cr=1.0, c_cr=1.0, k_cr=1.0)
        self.lid.mantle, self.lid.crust = tuple(d["lid"]["mantle"]), tuple(d["lid"]["crust"])
        self.args = (self.s, self.lid, d["rhs"], d["alpha"], d["y"], d["t"], {"ddl": d["ddl"], "lid_gradient": d["lid_gradient"]})
        y, m = d["y"], d["mantle"]
        self.t_l, h_m, h_cr, _ = ta._bc_src(self.s, y, d["t"])
        self.co = ta.lid_coeffs(self.lid, y[2], y[3], h_m, h_cr)
        self.b = -m["k"] / (m["rho"] * m["cp"] * (y[1] - self.t_l))
        self.a = d["ddl"] - self.b * d["lid_gradient"]
        self.y, self.rhs, self.alpha = y, d["rhs"], d["alpha"]
        self.crust_at_base = y[3] > y[2] - 2.0 * self.co[0]

    def g_and_r(self, dd: float) -> tuple:
        th = SOLVE(self.lid, self.rhs, self.alpha, self.y, self.co, self.t_l, dd)
        bg, u = self.b * READ(self.s, th, self.y, self.co[0]), 2.0 ** -53
        w = ta.ts.lid_base_weights(self.s, self.y[2], self.y[3], self.co[0])
        r = 3.0 * u * abs(self.b) * sum(abs(p * q) for p, q in zip(w, th)) + 2.0 * u * (abs(self.a) + abs(bg) + abs(dd))
        return self.a + bg - dd, r

    def run(self):
        """((Ḋ or None, the loss), the iterates' Ḋ in order)."""
        seen = []

        def solve(*a):
            seen.append(a[-1])
            return SOLVE(*a)
        ta.reset_stats()
        kept, ta._lid_solve = ta._lid_solve, solve
        try:
            return (ta._lid_stage(*self.args)[1], None), seen
        except ft.Lost as e:
            return (None, e), seen
        finally:
            ta._lid_solve = kept


SOLVE, READ = ta._lid_solve, ta._base_reading


@contextlib.contextmanager
def line_at_zero():
    kept, (ta.DDOT_TOL, ta.DDOT_ABS) = (ta.DDOT_TOL, ta.DDOT_ABS), (0.0, 0.0)
    try:
        yield
    finally:
        ta.DDOT_TOL, ta.DDOT_ABS = kept


class Planted(float):
    """A reading that carries the residual planted for it through g = a + b · reading − Ḋ, so that g is that number to the
    last digit on any machine. Its own value stays the true reading's, which R is made of."""

    def __new__(cls, value: float, g: float):
        x = super().__new__(cls, value)
        x.g = g
        return x

    def __rmul__(self, b):
        return Planted(b * float(self), self.g)

    def __radd__(self, a):
        return Planted(a + float(self), self.g)

    def __sub__(self, dd):
        return self.g


@contextlib.contextmanager
def residuals(st: Stage, change):
    """g becomes change(k, g, Ḋ), exactly, at the k-th iterate."""
    k = [-1]
    dds = []

    def solve(*a):
        dds.append(a[-1])
        return SOLVE(*a)

    def read(s, th, y, dr):
        k[0] += 1
        v = READ(s, th, y, dr)
        g = st.a + st.b * v - dds[-1]
        new = change(k[0], g, dds[-1])
        return Planted(v, new)
    kept, (ta._lid_solve, ta._base_reading) = (ta._lid_solve, ta._base_reading), (solve, read)
    try:
        yield dds
    finally:
        ta._lid_solve, ta._base_reading = kept


def stage(st: Stage):
    ta.reset_stats()
    try:
        return ta._lid_stage(*st.args)[1], None
    except ft.Lost as e:
        return None, e


def lost(e) -> bool:
    return e is not None and e.equation == "Ḋ_l" and e.fold is False and ta.STATS["ddot_rejects"] == 1


stages = {q["name"]: Stage(q["inputs"]) for q in json.loads((HERE / "test_fixtures/lid_rate_stages.json").read_text(encoding="utf-8"))["stages"]}
check("the two stages are of the two kinds: crust at the lid base, and mantle rock there",
      [st.crust_at_base for st in stages.values()] == [True, False], ", ".join(stages))

for name, st in stages.items():
    (dd, e), _ = st.run()
    g, r = st.g_and_r(dd) if e is None else (NAN, NAN)
    check(f"C2 {name}: a root with |g| ≤ R at the engine's own line", e is None and abs(g) <= r, f"|g|/R {abs(g) / r:.3f}")
    with line_at_zero():
        (dd, e), seen = st.run()
        g, r = st.g_and_r(dd) if e is None else (NAN, NAN)
        exact = g == 0.0 and ta.STATS["ddot_at_rounding"] == 0
        best = min(abs(st.g_and_r(d)[0]) for d in seen)
        check(f"C2 {name}: the search made to give up returns its smallest |g|, under R",
              e is None and abs(g) == best and (exact or (abs(g) <= r and ta.STATS["ddot_at_rounding"] == 1
              and ta.STATS["ddot_at_rounding_worst"] == abs(g) / r and ta.STATS["ddot_rejects"] == 0
              and (ta.STATS["ddot_worst_rel"], ta.STATS["ddot_worst_scaled"], ta.STATS["ddot_worst_dd"]) == (0.0, 0.0, 0.0))),
              "a g of exactly 0" if exact else f"|g|/R {abs(g) / r:.3f}, {len(seen)} iterates")
        if e is not None:                            # already red above; the planted residuals below need a root
            continue
        r = st.g_and_r(dd)[1]
        sign = lambda x: math.copysign(1.0, x)      # noqa: E731
        with residuals(st, lambda k, g, d: g + sign(g) * 2.0 * r):
            dd, e = stage(st)
            check(f"C3 {name}: a jump of 2R across zero stays lost", lost(e), f"{e!r}")
        with residuals(st, lambda k, g, d: g + sign(g) * 0.5 * r):
            dd, e = stage(st)
            check(f"C3 {name}: a jump of R/2 is taken", e is None and ta.STATS["ddot_at_rounding"] == 1, f"{e!r}, |g|/R {ta.STATS['ddot_at_rounding_worst']:.3f}")
        with residuals(st, lambda k, g, d: abs(g) + 1e3 * r):
            dd, e = stage(st)
            check(f"C3 {name}: a g without a root is lost", lost(e), f"{e!r}")
        for f, taken in ((0.5, True), (2.0, False)):      # the first two residuals differ, the third equals the second
            with residuals(st, lambda k, g, d, f=f: (3.0 if k == 0 else f) * r) as dds:
                dd, e = stage(st)
                check(f"C3b {name}: two equal residuals at {f} R are {'taken' if taken else 'lost'}",
                      len(dds) == 3 and (e is None and ta.STATS["ddot_at_rounding"] == 1 if taken else lost(e)), f"{e!r}, {len(dds)} iterates")
        with residuals(st, lambda k, g, d: NAN):
            dd, e = stage(st)
            check(f"C4 {name}: all residuals NaN are lost", lost(e), f"{e!r}")
        n = ta.DDOT_MAX_IT + 2
        for at in (0, n // 2, n - 1):                # under R before the NaN, and never two equal, so the search runs on
            with residuals(st, lambda k, g, d, at=at: NAN if k == at else (0.5 + 0.01 * k) * r * (-1) ** k) as dds:
                dd, e = stage(st)
                check(f"C4 {name}: one NaN at iterate {at + 1} of {n} is lost, although others lie under R", lost(e), f"{e!r}, {len(dds)} iterates")
        with residuals(st, lambda k, g, d: (0.5 if k == n - 1 else 3.0 + 0.01 * k) * r * (-1) ** k) as dds:
            dd, e = stage(st)
            check(f"C5 {name}: the last iterate, the only one under R, is taken", e is None and len(dds) == n and dd == dds[-1], f"{e!r}, {len(dds)} iterates")

print(f"\n{'PASS' if not bad else 'FAIL'}: {bad} failure(s)")
sys.exit(1 if bad else 0)
