# 뚜껑의 되밀림을 걸음 안에서 정확히 푸는 식(보드 2-101)의 시험 — 계수는 인쇄된 꼴과, 되밀림이 0 이면 RK4 와, 세면 RK4 는 튀고 이 걸음은 안 튀는지
"""Board 2-101: `thermal_stack.lid_push_back` and `_lid_exact_step`. Whole histories are artifacts runs and test_body_stack.py.

    python3 engine/test_lid_step.py"""
from __future__ import annotations

import math
import sys
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import samuel_model as sm               # noqa: E402
import thermal_stack as ts              # noqa: E402

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")
    fails += not ok


# ── the weights, against the scheme as Kassam & Trefethen 2005 reprint it (SIAM J. Sci. Comput. 26, section 2, ETDRK4 and eq. 2.5)
worst = 0.0
for z in (-0.6, -1.0, -3.0, -8.0, -20.0):
    p1, p2, p3 = ts._phi(z)
    e = math.exp(z)
    got = (p1 - 3 * p2 + 4 * p3, 2 * p2 - 4 * p3, 4 * p3 - p2)
    want = ((-4 - z + e * (4 - 3 * z + z * z)) / z ** 3, 2 * (2 + z + e * (z - 2)) / z ** 3, (-4 - 3 * z - z * z + e * (4 - z)) / z ** 3)
    worst = max(worst, *(abs(a - b) for a, b in zip(got, want)))
check("the step's weights are the printed ones", worst < 1e-13, f"largest difference {worst:.1e}")
near = max(abs(a - b) for a, b in zip(ts._phi(-0.5 + 1e-12), ts._phi(-0.5 - 1e-12)))
check("the series and the closed form meet", near < 1e-11, f"{near:.1e}")
check("at 0 they are RK4's", ts._phi(0.0) == (1.0, 0.5, 1.0 / 6.0), str(ts._phi(0.0)))

# ── a made-up lid: dD_l/dt = −p (D_l − D*(t)), D* falling slowly; T_c, T_m and the crust drift
STACK = NS(opt={}, lid=NS(params={"fixed_m": None}), lid_slope_missed=0)
D0, DROP = 90e3, 5e3 / ts.GYR_S                        # m; m/s


def rates(p_gyr: float):
    p = p_gyr / ts.GYR_S

    def f(s, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage"):
        return {"dtc": -1e-16 * t_c, "dtm": -2e-16 * t_m, "ddl": -p * (d_l - (D0 - DROP * t_gyr * ts.GYR_S)), "ddcr": 1e-14}
    return f


def exact(p_gyr: float, d: float, t: float) -> float:
    p = p_gyr / ts.GYR_S                               # of D' = −p (D − D0 + DROP·t) from D(0) = d
    lag = D0 - DROP * t + DROP / p
    return lag + (d - D0 - DROP / p) * math.exp(-p * t)


def rk4(f, y: list, t: float, hh: float) -> list:
    g = lambda q, tt: ts._rates(f(None, *q, tt, 0.0))  # noqa: E731
    k1 = g(y, t)
    k2 = g([a + 0.5 * hh * b for a, b in zip(y, k1)], t + 0.5 * hh / ts.GYR_S)
    k3 = g([a + 0.5 * hh * b for a, b in zip(y, k2)], t + 0.5 * hh / ts.GYR_S)
    k4 = g([a + hh * b for a, b in zip(y, k3)], t + hh / ts.GYR_S)
    return [a + hh * (b + 2 * c + 2 * d + e) / 6.0 for a, b, c, d, e in zip(y, k1, k2, k3, k4)]


def march(p_gyr: float, hh: float, n: int, new: bool) -> list:
    f, y, t, out = rates(p_gyr), [3300.0, 1900.0, D0 + 1e3, 1.0], 0.0, []
    with mock.patch.object(ts, "state_terms", f):
        for _ in range(n):
            if new:
                lam = ts.lid_push_back(STACK, y, t, 0.0, f(STACK, *y, t, 0.0))
                y = ts._lid_exact_step(STACK, y, t, hh, ts._rates(f(STACK, *y, t, 0.0)), lam, 0.0)
            else:
                y = rk4(f, y, t, hh)
            t += hh / ts.GYR_S
            out.append(abs(y[2] - exact(p_gyr, D0 + 1e3, t * ts.GYR_S)))
    return out


H = 15e-3 * ts.GYR_S
a, b = march(330.0, H, 30, True), march(330.0, H, 30, False)
check("push-back 330 per Gyr, steps of 15 Myr: the step stays on the lid", max(a) < 30.0, f"largest error {max(a):.2g} m")
check("control: RK4 runs away there", b[-1] > 1e6, f"{b[-1]:.2g} m after 30 steps")
f = rates(0.0)
with mock.patch.object(ts, "state_terms", f):
    y = [3300.0, 1900.0, D0, 1.0]
    new, old = ts._lid_exact_step(STACK, y, 0.0, H, ts._rates(f(None, *y, 0.0, 0.0)), 0.0, 0.0), rk4(f, y, 0.0, H)
check("no push-back: RK4's own step", max(abs(p - q) / abs(q) for p, q in zip(new, old)) < 1e-14, str(new))

# ── the measured push-back: its value, never a push forward, and a refused state counted
with mock.patch.object(ts, "state_terms", rates(330.0)):
    y = [3300.0, 1900.0, D0 + 1e3, 1.0]
    got = ts.lid_push_back(STACK, y, 0.0, 0.0, rates(330.0)(None, *y, 0.0, 0.0)) * ts.GYR_S
check("the push-back is measured", abs(got + 330.0) < 1e-6, f"{got:.6f} per Gyr")
with mock.patch.object(ts, "state_terms", rates(-50.0)):
    check("a push forward is left to RK4", ts.lid_push_back(STACK, y, 0.0, 0.0, rates(-50.0)(None, *y, 0.0, 0.0)) == 0.0)


def refuse(*a, **k):
    raise sm.Refused("planted")


with mock.patch.object(ts, "state_terms", refuse):
    got = ts.lid_push_back(STACK, y, 0.0, 0.0, {"ddl": 1.0})
check("a state that is refused gives 0 and is counted", got == 0.0 and STACK.lid_slope_missed == 1, str(STACK.lid_slope_missed))
STACK.lid.params["fixed_m"] = 90e3
check("a fixed lid is not measured", ts.lid_push_back(STACK, y, 0.0, 0.0, {}) == 0.0)

print(f"  test_lid_step — {'모두 통과' if not fails else f'실패 {fails}'}")
sys.exit(1 if fails else 0)
