# 열역사의 열 수지 세 결함(보드 2-61·62·63)이 고쳐졌는지 — 스테판 수가 음수가 안 됨, 지각이 뚜껑보다 두꺼워지지 않음, ALE 도 극점에서 거절함, 심은 대조는 빨강
"""Registration: artifacts pc/ea-kernel/thermal-61/step2/registration.frozen.md, lines A1–A8. The whole histories of A3, A3b,
A4 and A6 are artifacts runs; here each line is met on short runs that a planted refusal stops.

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


def plate(layer: bool, **kw):
    s = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml" if layer else "no_bml", layer=LAYER if layer else None)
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
for name, mod in ENGINES:
    for t0, cold in ((1700.0, True), (None, False)):
        with planted(mod, 4):
            out = mod.run(plate(False, **({"t0": t0} if t0 else {})), 5.0)
        lab = out.get("core_colder_span")
        gap = out["rows"][0]["t_c"] - out["rows"][0]["t_b"]
        check(f"A7 — {name}: a start with T_c {'<' if cold else '>'} T_b runs on, {'labelled' if cold else 'without a label'}",
              out.get("refused") == "planted stop" and (gap < 0) == cold
              and (lab is not None and "Thiriet" in lab["source"] if cold else lab is None), f"first gap {gap:+.1f} K")
try:
    ts.pole_check([{"t": 1.0, "t_c": 2000.0, "t_b": 1900.0}, {"t": 1.1, "t_c": 2000.0, "t_b": math.nan}])
    msg = "no refusal"
except sm.Refused as e:
    msg = str(e)
check("A7 — a NaN gap is refused by its own name", "is not a number" in msg, msg)

print(f"  test_thermal_heat — {'모두 통과' if not fails else f'실패 {fails}'} · {time.time() - T0:.0f} s")
sys.exit(1 if fails else 0)
