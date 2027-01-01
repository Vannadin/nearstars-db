# 열역사의 열 수지 네 결함(보드 2-61·62·63·79)이 고쳐졌는지 — 스테판 수, 지각의 상한, ALE 의 극점 거절, 뚜껑 바닥 열흐름과 착지 되풀이. 심은 대조는 빨강
"""Registration: artifacts pc/ea-kernel/thermal-61/step2/registration.frozen.md, lines A1–A8, A13, A14. The whole histories of A3, A3b,
A4, A6, A9, A15 and A16 are artifacts runs; here each line is met on short runs that a planted refusal stops.

    python3 engine/test_thermal_heat.py"""
from __future__ import annotations

import contextlib
import math
import sys
import time
from pathlib import Path

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
import body_stack as bs                 # noqa: E402
import melt_exact                       # noqa: E402
import samuel_lid as sl                 # noqa: E402
import samuel_model as sm               # noqa: E402
import samuel_structure as sst          # noqa: E402
import samuel_thermal as st             # noqa: E402
import thermal_ale as ta                # noqa: E402
import thermal_stack as ts              # noqa: E402

MARS = ENGINE / "bodies" / "mars.yaml"
prof = sst.mars_profile(MARS)
G = prof.gravity(prof.radius_m)
LAYER = dict(k_d=4.0, d_d=st.D_D_M, lambda_d=14.373, fe_top=94.1306, fe_mean=96.97, nodes=41, melting=True, source="test")
STEP_K = 0.5                            # A1's registered step
fails = 0
T0 = time.time()


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}  ({time.time() - T0:.0f} s)")
    fails += not ok


# ── A1 · A2: the Stefan number over the opening of the deep melt zone (the review's fixed radii)
def sweep(mode: str, d_cr: float, melt_fn) -> list:
    fn = sm.stefan_number if mode == "printed" else sm.stefan_number_total          # state_terms' own choice
    rt, rb = st.R_PLANET_M - 300e3, st.R_CORE_NO_BML_M + 90e3
    kw = dict(v_m=ts._shell(rt, rb), l_m=st.L_MANTLE_J_PER_KG, c_m=st.CP_MANTLE_J_PER_KG_K, dt_k=1.0, d_cr=d_cr,
              d_ref=sm.crust_reference_thickness(st.R_PLANET_M, st.R_CORE_NO_BML_M, 0.2), delta_t_sol=st.DELTA_T_SOL_K,
              extraction_below_pa=st.MELT_EXTRACTION_BELOW_PA, shells=1920, curves=sm.plate_curves(), melt_fn=melt_fn)

    def p(r):
        return sm.hydrostatic_pressure(r, rho_m=3500.0, g=3.7, r_p=st.R_PLANET_M)
    return [fn(t, 1.15 * t, rt, rb, p, **kw) for t in (1900.0 + STEP_K * i for i in range(int(130 / STEP_K) + 1))]


mode = bs.body_stack(MARS, profile=prof).opt["stefan_mode"]
for rule, melt_fn in (("midpoint", None), ("exact", melt_exact.melt_integrals)):
    for d_cr in (1.0, 30e3):
        v, w = sweep(mode, d_cr, melt_fn), sweep("printed", d_cr, melt_fn)
        check(f"A1 — body_stack's Stefan number never negative, {rule}, D_cr {d_cr / 1e3:g} km", min(v) >= 0.0,
              f"min {min(v):+.3f} over {len(v)}")
        check(f"A2 — control: the printed form is negative there, {rule}, D_cr {d_cr / 1e3:g} km", min(w) < 0.0,
              f"min {min(w):+.3f}, {len([x for x in w if x < 0])} of {len(w)}")


# ── short runs: a planted refusal stops them, so the history (its age) stays the body's own
@contextlib.contextmanager
def planted(mod, rows: int, start=None, shift_after=None):
    """Stop `mod.run` at accepted state number `rows`; optionally start at (D_l, D_cr), and move T_b to 5 K on the other
    side of T_c from accepted state `shift_after` on."""
    orig, d0, n = mod.state_terms, (mod.D_L_0_M, mod.D_CR_0_M), [0]

    def f(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage"):
        if mode != "accept":
            return orig(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)
        n[0] += 1
        if n[0] > rows:
            raise sm.Refused("planted stop")
        out = orig(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)
        return {**out, "t_b": t_c + 5.0} if shift_after is not None and n[0] > shift_after else out
    mod.state_terms = f
    if start:
        mod.D_L_0_M, mod.D_CR_0_M = start
    try:
        yield
    finally:
        mod.state_terms = orig
        mod.D_L_0_M, mod.D_CR_0_M = d0


def counted(s, r) -> float:
    """The share of H_pm·V_sil heated at row r, by volumes, with the engine's own H_m and H_cr."""
    v_sil, v_cr = ts._shell(s.r_p, s.r_c), ts._shell(s.r_p, s.r_p - r["d_cr"])
    h_m, h_cr = ts.lid_heat(s, 1.0, v_sil, v_cr)
    v_in = ts._shell(s.r_p, s.r_p - min(r["d_cr"], r["d_l"]))
    return (h_cr * v_in + h_m * (v_sil - v_in)) / v_sil


ENGINES = (("thermal_stack", ts), ("thermal_ale", ta))
for name, mod in ENGINES:
    for on in (True, False):
        s = bs.body_stack(MARS, profile=prof)
        s.opt["crust_recycling"] = on
        with planted(mod, 5, start=(40e3, 50e3)):
            out = mod.run(s, 5.0)
        rows = out["rows"][1:]
        over, err = len([r for r in rows if r["d_cr"] > r["d_l"]]), max((abs(counted(s, r) - 1.0) for r in rows), default=math.nan)
        told = out.get("refused") == "planted stop" and len(rows) == 4
        if on:
            check(f"A3 — {name}: a crust thicker than the lid is cut to it", told and over == 0, f"{over} of {len(rows)} rows over")
            check(f"A4 — {name}: all radiogenic heat is counted", err <= 1e-9, f"off by {err:.1e}")
            check(f"B1 — {name}: a refused run names the capped span", out.get("crust_capped_span") is not None,
                  str(out.get("crust_capped_span")))
        else:
            check(f"A5 — {name}: control, option off: the crust stays over the lid and heat is lost",
                  told and over == len(rows) and err > 1e-2 and out["crust_capped_span"] is None, f"off by {err:.3f}")

# ── A6 · A8: the pole in ALE (test_thermal_stack holds thermal_stack's own)
POLE = "T_c − T_b changed sign between t = "


def plate(layer: bool, form: str = "printed", **kw):          # the pole is eq. 17's own: the printed form (board 2-86)
    s = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml" if layer else "no_bml", layer=LAYER if layer else None, rules=form)
    s.core.params.update(kw)
    return s


with planted(ta, 6, shift_after=3):
    out = ta.run(plate(False), 5.0)
check("A6 — thermal_ale: a run across T_c = T_b refuses by the pole's name", str(out.get("refused")).startswith(POLE),
      str(out.get("refused"))[:110])
with planted(ta, 6, shift_after=3):
    out = ta.run(plate(True), 5.0)
check("A6 — thermal_ale: a basal-layer run runs on", out.get("refused") == "planted stop" and out["core_colder_span"] is None,
      str(out.get("refused"))[:110])
real = ts.pole_check
ts.pole_check = lambda rows: None
try:
    with planted(ta, 6, shift_after=3):
        out = ta.run(plate(False), 5.0)
finally:
    ts.pole_check = real
check("A8 — control: without the check thermal_ale runs past it", out.get("refused") == "planted stop", str(out.get("refused"))[:110])

# ── A7: a core that starts colder than the mantle base runs on, labelled
for name, mod, form in [(*e, f) for e in ENGINES for f in ("printed", "engine")]:
    for t0, cold in ((1700.0, True), (None, False)):
        with planted(mod, 4 if form == "printed" else 6):          # the still layer's birth evaluates the first state three times
            out = mod.run(plate(False, form, **({"t0": t0} if t0 else {})), 5.0)
        lab = out.get("core_colder_span")
        gap = out["rows"][0]["t_c"] - out["rows"][0]["t_b"]
        check(f"A7 — {name}, {form}: a start with T_c {'<' if cold else '>'} T_b runs on, {'labelled' if cold else 'without a label'}",
              out.get("refused") == "planted stop" and (gap < 0) == cold
              and (lab is not None and ("eq. 17" if form == "printed" else "board 2-86") in lab["source"] if cold else lab is None),
              f"first gap {gap:+.1f} K")
try:
    ts.pole_check([{"t": 1.0, "t_c": 2000.0, "t_b": 1900.0}, {"t": 1.1, "t_c": 2000.0, "t_b": math.nan}])
    msg = "no refusal"
except sm.Refused as e:
    msg = str(e)
check("A7 — a NaN gap is refused by its own name", "is not a number" in msg, msg)

# ── A13: the heat flow at the lid base on the exact steady lid of two rocks
def steady(s, d_l, d_cr, t_l=1470.0, t_s=220.0, h_m=2.0e-8, h_cr=1.0e-7):
    """(T(r), k ∂T/∂r at the base): −H r²/6k + A/r + B in each rock, T and the heat flow continuous between them."""
    k_m, k_cr, rl, rp = s.mantle.params["k"], s.lid.params["k_crust"], s.r_p - d_l, s.r_p
    if d_cr >= d_l:
        a = (t_l - t_s + h_cr * (rl ** 2 - rp ** 2) / (6 * k_cr)) / (1 / rl - 1 / rp)
        b = t_l + h_cr * rl ** 2 / (6 * k_cr) - a / rl
        return (lambda r: -h_cr * r * r / (6 * k_cr) + a / r + b), -h_cr * rl / 3 - k_cr * a / rl ** 2
    ri = rp - d_cr
    a1, b1, a2, b2 = sl._solve4(
        [[1 / rl, 1, 0, 0], [0, 0, 1 / rp, 1], [1 / ri, 1, -1 / ri, -1], [-k_m / ri ** 2, 0, k_cr / ri ** 2, 0]],
        [t_l + h_m * rl ** 2 / (6 * k_m), t_s + h_cr * rp ** 2 / (6 * k_cr),
         h_m * ri ** 2 / (6 * k_m) - h_cr * ri ** 2 / (6 * k_cr), h_m * ri / 3 - h_cr * ri / 3])
    return (lambda r: -h_m * r * r / (6 * k_m) + a1 / r + b1 if r < ri else -h_cr * r * r / (6 * k_cr) + a2 / r + b2), \
        -h_m * rl / 3 - k_m * a1 / rl ** 2


s = bs.body_stack(MARS, profile=prof)
K_M, K_CR, N = s.mantle.params["k"], s.lid.params["k_crust"], s.lid.params["nodes"]
for d_l in (40e3, 80e3, 230e3):
    dr, off, old3, old4 = d_l / (N - 1), [], [], []
    for i in range(-30, 61):                                        # the crust's base from 3 cells below to 6 above
        temp, q = steady(s, d_l, d_l - 0.1 * i * dr)
        th = [temp(s.r_p - d_l + j * dr) for j in range(N)]
        off.append(abs(K_M * ts.lid_base_reading(s, th, d_l, d_l - 0.1 * i * dr) / q - 1.0))
        old3.append(abs(K_M * (-3 * th[0] + 4 * th[1] - th[2]) / (2 * dr) / q - 1.0))
        old4.append(abs(K_M * ta.base_gradient(th, dr) / q - 1.0))
    if d_l < 200e3:
        check(f"A13 — the heat flow at the lid base is the exact one, D_l {d_l / 1e3:g} km", max(off) <= 1e-3, f"off by {max(off):.2%}")
        check(f"A13 — control: both printed gradients are not, D_l {d_l / 1e3:g} km", min(max(old3), max(old4)) > 0.5,
              f"{max(old3):.0%} and {max(old4):.0%}")
    else:
        print(f"  [read] A13 — D_l 230 km, no bar: off by {max(off):.2%} at a heat flow of {abs(q) * 1e3:.1f} mW/m²")

# ── B1 of the audit: the first state of a planted crust already reads crust at the base
for name, mod in ENGINES:
    seen = {}
    for how in ("cells", "gradient"):
        s = bs.body_stack(MARS, profile=prof)
        s.opt["lid_base_flux"] = how
        grads, orig = [], mod.state_terms

        def first(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage", orig=orig, grads=grads):
            grads.append(grad)
            return orig(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)
        mod.state_terms = first
        try:
            with planted(mod, 1, start=(80e3, 80e3)):
                mod.run(s, 5.0)
        finally:
            mod.state_terms = orig
        seen[how] = grads[0]
    check(f"2-79 — {name}: the start gradient too", abs(seen["cells"] / seen["gradient"] - K_CR / K_M) < 1e-9,
          f"ratio {seen['cells'] / seen['gradient']:.4f}, k_cr/k_m {K_CR / K_M:.4f}")

# ── M1 of the audit: the running loops keep that reading, at every accepted state and in every stage of ALE
for name, mod in ENGINES:
    for how in ("cells", "gradient"):
        s = bs.body_stack(MARS, profile=prof)
        s.opt["lid_base_flux"] = how
        lids, off, orig, start = [], [], mod.state_terms, sl.LidGrid.start

        def keep(self, *a, start=start, lids=lids):
            lids.append(self)
            return start(self, *a)

        def read(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage", orig=orig, lids=lids, off=off, ale=mod is ta):
            if mode == "accept":
                th = s_._ale_state["th"] if ale else lids[-1].t
                off.append(abs(grad / ts.lid_base_reading(s_, th, d_l, d_cr) - 1.0))
            return orig(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)
        sl.LidGrid.start, mod.state_terms = keep, read
        try:
            with planted(mod, 5, start=(40e3, 50e3)):
                out = mod.run(s, 5.0)
        finally:
            sl.LidGrid.start, mod.state_terms = start, orig
        told = out.get("refused") == "planted stop" and len(off) == 5
        if how == "gradient":
            check(f"2-79 — {name}: control, «gradient» is another reading", told and max(off) > 1e-2, f"off by up to {max(off):.1e}")
            continue
        check(f"2-79 — {name}: every accepted state reads its own lid", told and max(off) < 1e-9, f"off by {max(off):.1e} over {len(off)}")
        if mod is ta:
            worst = out["stats"]["ddot_consistency_worst"]
            check("2-79 — thermal_ale: the stages of a step read the same heat flow", 0.0 < worst < 1e-9, f"dD_l/dt off by {worst:.1e}")

# ── the steady lid mode: the heat flow is continuous where the crust reaches the lid base
for how, bar in (("cells", True), ("gradient", False)):
    s = bs.body_stack(MARS, profile=prof)
    s.opt.update(lid_mode="quasi_steady", lid_base_flux=how)
    lo, hi = (ts.state_terms(s, 2000.0, 1700.0, 80e3, 80e3 + d, 1.0, 0.0)["lid_gradient"] for d in (-1e-3, 1e-3))
    check(f"2-79 — steady lid, «{how}»: the heat flow {'does not jump' if bar else 'jumps (control)'} at D_cr = D_l",
          abs(hi / lo - 1.0) < 1e-6 if bar else abs(hi / lo - K_M / K_CR) < 1e-3, f"ratio {hi / lo:.6f}")

# ── A14: a start from which ALE landed on one event again and again
def in_a_row(out) -> int:
    lands, best, run = {round(t, 13) for t in out["stats"]["landing_t"]}, 0, 0
    for r in out["rows"]:
        run = run + 1 if round(r["t"], 13) in lands else 0
        best = max(best, run)
    return best


for how in ("cells", "gradient"):
    s = bs.body_stack(MARS, crust_lambda=5.0, profile=prof)
    s.core.params["t0"], s.mantle.params["t0"], s.body["t_initial_gyr"] = 1783.0, 1568.0, 0.8
    s.mantle.params["eta0"] = s.eta0 = 1e18
    s.opt.update(crust_recycling=False, lid_base_flux=how)
    with planted(ta, 14, start=(86e3, 86e3)):
        out = ta.run(s, 5.0)
    k, told = in_a_row(out), out.get("refused") == "planted stop" and len(out["rows"]) == 14
    check(f"A14 — thermal_ale, «{how}»: {'no repeated landing' if how == 'cells' else 'control: it lands again and again'}",
          told and (k <= 3 if how == "cells" else k > 3), f"{out['stats']['landings']} landings, {k} in a row")

print(f"  test_thermal_heat — {'모두 통과' if not fails else f'실패 {fails}'} · {time.time() - T0:.0f} s")
sys.exit(1 if fails else 0)
