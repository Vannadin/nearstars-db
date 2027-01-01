# 핵이 맨틀보다 찰 때 핵 위에 생기는 안 섞이는 층(보드 2-86)의 시험 — 격자는 해석해로, 들고 나는 조건은 심은 상태 셋으로, 안 생길 때는 옛 식 그대로인지
"""Board 2-86: `cold_core.CoreLayer` against the printed solution of a sphere in an infinite solid, and the rule of
`thermal_stack.cold_state` that enters and leaves it. The made-up Earth and Mars through their whole histories are in
test_body_stack.py.

    python3 engine/test_cold_core.py"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path
from unittest import mock

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
import cold_core as cc                  # noqa: E402
import samuel_model as sm               # noqa: E402
import samuel_stack as ss               # noqa: E402
import samuel_thermal as st             # noqa: E402
import thermal_ale as ta                # noqa: E402
import thermal_stack as ts              # noqa: E402

MYR = ts.GYR_S * 1e-3
fails = 0
T0 = time.time()


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}  ({time.time() - T0:.0f} s)")
    fails += not ok


# ── the grid: no heat and a flat adiabat is a sphere held at a colder temperature in an infinite solid, whose flow is
#    k ΔT (1/r_c + 1/√(π κ t)) (Carslaw & Jaeger 1959, §9.10)
K, RHO, CP, R_C, D_T = 4.0, 3500.0, 1142.0, 1.7e6, 100.0
KAPPA = K / (RHO * CP)


def grow(steps: list) -> tuple:
    """(the heat the rock lost, the heat that flowed into the core), J per m² of core."""
    g = cc.CoreLayer(r_c=R_C, k=K, rho=RHO, cp=CP, depth=1.5e6, first_step_s=steps[0])
    flowed = 0.0
    for dt in steps:
        flowed -= g.preview(dt, 2000.0 - D_T, 2000.0, 0.0, 0.0)[0] * dt
        g.commit()
    return -g.store, flowed


steps = [1.0 * MYR] * 10 + [10.0 * MYR] * 49
t_all = sum(steps)
exact = K * D_T * (t_all / R_C + 2.0 * math.sqrt(t_all / (math.pi * KAPPA)))
took, flowed = grow(steps)
check("grid — the heat drawn over 0.5 Gyr is the exact one", abs(flowed / exact - 1.0) < 0.01, f"{flowed / exact - 1.0:+.2e}")
check("grid — what flowed into the core left the rock", abs(took / flowed - 1.0) < 0.005, f"{took / flowed - 1.0:+.2e}")
n0 = cc.NODES, cc.SUBSTEPS
cc.NODES, cc.SUBSTEPS = 800, 8
_, fine = grow(steps)
cc.NODES, cc.SUBSTEPS = n0
check("grid — twice the nodes and substeps come closer", abs(fine / exact - 1.0) < abs(flowed / exact - 1.0), f"{fine / exact - 1.0:+.2e}")
g = cc.CoreLayer(r_c=R_C, k=K, rho=RHO, cp=CP, depth=1.5e6, first_step_s=MYR)
for _ in range(400):                                         # heated rock that conducts alone reaches the adiabat again at a steady height
    flow, height, rate = g.preview(10 * MYR, 1990.0, 2000.0, 0.0, 2e-8)
    g.commit()
check("grid — with heat in the rock the layer stops growing", abs(rate) < 1e-3 * abs(flow), f"{height / 1e3:.1f} km, store rate {rate:+.1e} of {flow:.1e} W/m²")

# ── the rule: planted states below both adiabats, above both and between them, each met from either side
class Prof:
    """Mars's size with a constant gravity: the rule is under test here, not a body's structure."""
    radius_m, core_radius_m = st.R_PLANET_M, st.R_CORE_NO_BML_M

    def pressure(self, r):
        return 3500.0 * 3.7 * (st.R_PLANET_M - r)

    def gravity(self, r):
        return 3.7


T_M, D_L, D_CR, T, GRAD = 1900.0, 250e3, 50e3, 1.0, -0.003


def stack(form: str = "engine", **kw):
    return ss.samuel_stack(**{**dict(lam=11.7, profile=Prof(), g=3.7, model="no_bml", p_m_mode="top", stefan_mode="total", crust_recycling=True,
                                     lid_base_flux="cells", source_volume=True, source_lid_heat=True, rules=form), **kw})


def settle(s, mod, side: str, t_c: float) -> dict:
    """A stack at (t_c, T_M, …) that came from `side`: a layer grown for 200 Myr 20 K below the adiabat, or eq. 17."""
    f = mod.state_terms(s, t_c, T_M, D_L, D_CR, T, GRAD, mode="accept")
    if side == "still layer":
        y = [ts._adiabat_at_core(s, [t_c, T_M, D_L, D_CR], f["delta_u"])[0] - 20.0, T_M, D_L, D_CR]
        s.track = s.fixed_point_start = None
        f = ts.cold_state(s, y, T, GRAD, mod.state_terms(s, *y, T, GRAD, mode="accept"), 10 * MYR, mod.state_terms)
        for _ in range(20):
            ts.cold_step(s, y, f, 10 * MYR)
            s.cold_layer.commit()
        s.cold_handovers.clear()
    return f


def planted(mod, side: str, t_c: float) -> tuple:
    """(the rule after one accepted state at t_c, after four more with a step between each, the hand-overs)."""
    s = stack()
    settle(s, mod, side, t_c)
    y, first = [t_c, T_M, D_L, D_CR], None
    for _ in range(5):
        s.track = s.fixed_point_start = None
        f = ts.cold_state(s, y, T, GRAD, mod.state_terms(s, *y, T, GRAD, mode="accept"), 10 * MYR, mod.state_terms)
        now = "still layer" if s.cold_db is not None else "eq. 17"
        first = first or now
        if s.cold_db is not None:
            ts.cold_step(s, y, f, 10 * MYR)
            s.cold_layer.commit()
    return first, now, len(s.cold_handovers)


def crossing(side: str) -> float:
    """T_c equal to the adiabat under one rule: the root of T_c − T_ad(T_c)."""
    lo, hi = 1950.0, 2150.0
    for _ in range(30):
        m = 0.5 * (lo + hi)
        s = stack()
        f = settle(s, ts, side, m)
        if side == "still layer":
            s.track = s.fixed_point_start = None
            f = ts.state_terms(s, m, T_M, D_L, D_CR, T, GRAD, mode="accept")
        lo, hi = (m, hi) if m < ts._adiabat_at_core(s, [m, T_M, D_L, D_CR], f["delta_u"])[0] else (lo, m)
    return 0.5 * (lo + hi)


eq17, still = crossing("eq. 17"), crossing("still layer")
print(f"  adiabat under eq. 17 {eq17:.3f} K, under the still layer {still:.3f} K")
low, high = min(eq17, still), max(eq17, still)
check("rule — the two adiabats differ, so there is a state between", high - low > 0.01, f"{high - low:.3f} K")
for name, mod in (("thermal_stack", ts), ("thermal_ale", ta)):
    for side in ("eq. 17", "still layer"):
        for where, t_c, want in (("below both", low - 1.0, "still layer"), ("above both", high + 1.0, "eq. 17"),
                                 ("between", 0.5 * (low + high), None)):
            try:
                first, last, n = planted(mod, side, t_c)
            except sm.Refused as e:
                first, last, n = "refused", str(e)[:90], 0
            ok = first == last and n <= 1 and (want is None or first == want)
            check(f"rule — {name}, {where}, from {side}: one rule, and it stays", ok, f"{first} → {last}, {n} hand-overs")

# ── what the mantle takes from a state in the layer: no drive from the core's temperature (eq. 16's T_c − T_b is zero), and at its
#    base the grid's flow less what the layer itself takes up
for name, mod in (("thermal_stack", ts), ("thermal_ale", ta)):
    s = stack()
    settle(s, mod, "still layer", still)

    def at(t_c: float, q: float, rate: float) -> dict:
        s.track, s.fixed_point_start, s.cold_q, s.cold_rate = None, None, q, rate
        return mod.state_terms(s, t_c, T_M, D_L, D_CR, T, GRAD)
    q, rate = s.cold_q, s.cold_rate
    a, b = at(still - 0.1, q, rate), at(still - 60.0, q, rate)
    t_b = sm.mantle_base_temperature(T_M, s.mantle.params["alpha"], s.g, s.mantle.params["cp"],
                                     sm.convecting_thickness(s.r_p, D_L, s.r_base, a["delta_u"], s.cold_db))
    check(f"in the layer — {name}: one core is hotter than the stirred mantle's base, one colder", still - 60.0 < t_b < still - 0.1, f"{still - 0.1 - t_b:+.2f} K")
    check(f"in the layer — {name}: the lid's heat flow does not see how cold the core is",
          all(abs(a[k] - b[k]) < 1e-9 * abs(a[k]) for k in ("q_m", "delta_u")), f"q_m {a['q_m']:.9e} and {b['q_m']:.9e} W/m²")
    c, d = at(still - 0.1, q - rate, 0.0), at(still - 0.1, q, 0.0)
    check(f"in the layer — {name}: the layer's own store is not charged to the mantle",
          abs(a["dtm"] - c["dtm"]) < 1e-9 * abs(a["dtm"]) and abs(d["dtm"] - a["dtm"]) > 1e-5 * abs(a["dtm"]),
          f"dT_m/dt {a['dtm']:.9e}; the base flow less the store {c['dtm']:.9e}; the store charged {d['dtm']:.9e} K/s; store {rate:.2e} W/m²")

# ── a state in the layer with T_c just above the layer's own adiabat leaves it at once, and the heat flow stays of the grid's
#    size: keeping the layer there once gave δ_b 0.09 m, q_c 5421 W/m² and a core 96 K hotter after one step (thermal_ale)
for name, mod in (("thermal_stack", ts), ("thermal_ale", ta)):
    s = stack()
    settle(s, mod, "still layer", still)
    below = s.cold_q
    s.track = s.fixed_point_start = None
    y = [still + 0.02, T_M, D_L, D_CR]
    f = ts.cold_state(s, y, T, GRAD, mod.state_terms(s, *y, T, GRAD, mode="accept"), 10 * MYR, mod.state_terms)
    check(f"just above — {name}: the layer is left, the flow is of the grid's size", s.cold_db is None and len(s.cold_handovers) == 1
          and all(math.isfinite(q) and abs(q) < 10.0 * abs(below) for q in s.cold_handovers[0]["q_c"]),
          f"{s.cold_handovers[0]['q_c'] if s.cold_handovers else None} against {below:.2e} W/m²")

# ── where the layer never forms the answer is the printed form's, bit for bit; a wrong switch and a layer too tall are refused
def start(form: str, t_c: float, age: float, **kw):
    s = stack(form, **kw)
    s.core.params["t0"], s.mantle.params["t0"], s.body["age_gyr"] = t_c, 1750.0, age
    return s


for name, mod in (("thermal_stack", ts), ("thermal_ale", ta)):
    with mock.patch.object(ts, "lid_push_back", lambda *a: None):       # the lid's own step (board 2-101) off: the layer alone is asked here
        a, b = (mod.run(start(f, 2300.0, 0.02), 5.0) for f in ("engine", "printed"))
    check(f"no layer — {name}: a hot core's run is the printed form's", a.get("refused") is None and a["rows"] == b["rows"] and len(a["rows"]) > 10
          and a["core_colder_span"] is None, f"{len(a['rows'])} rows")
    o = mod.run(start("engine", 1700.0, 0.02), 5.0)
    span = o.get("core_colder_span") or {"handovers": [], "source": ""}
    check(f"cold — {name}: a run that ends with the layer says so", o.get("refused") is None and [h["to"] for h in span["handovers"]] == ["still layer"]
          and span["to_gyr"] == o["rows"][-1]["t"] and "3400 and 1700 km" in span["source"], f"{o.get('refused')} · {span['handovers']}")
LAYER = dict(k_d=4.0, d_d=st.D_D_M, lambda_d=14.373, fe_top=94.1306, fe_mean=96.97, nodes=41, melting=True, source="test")
check("basal layer — the rule is off", not ts.cold_core_grid(stack(lam=10.0, model="bml", layer=LAYER)))
try:
    ts.run(stack("half shell"), 5.0)
    msg = "no error"
except ValueError as e:
    msg = str(e)
check("switch — an unknown form is an error", "«engine» or «printed»" in msg, msg)
s = stack()
y = [1700.0, T_M, D_L, D_CR]
f = ts.state_terms(s, *y, T, GRAD, mode="accept")
try:
    ts.cold_step(s, y, {**f, "h_m": 0.0}, 1e6 * MYR)                  # with the rock's own heat it would stop growing
    msg = f"no refusal, {s.cold_db / 1e3:.0f} km"
except sm.Refused as e:
    msg = str(e)
check("height — a layer that fills the mantle is refused by name", "fills the convecting mantle" in msg, msg)

print(f"  test_cold_core — {'모두 통과' if not fails else f'실패 {fails}'} · {time.time() - T0:.0f} s")
sys.exit(1 if fails else 0)
