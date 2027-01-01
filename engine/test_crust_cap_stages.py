# 보드 2-82 시험 — 지각을 뚜껑에 맞추는 일이 걸음 안의 모든 상태에 걸리는지, 두 엔진에서: 걸리면 계속 가고, 한 상태에서라도 빼면 Λ 한계로 잘못 거절되는지
"""Registration `pc/ea-kernel/2-81/registration.frozen.md` (artifacts), line B6. A planted state: the crust sits at the lid
base, the lid thins, and the Λ ceiling lies one metre deeper. Crust capped at the lid can never reach it; a stage that
carries the crust uncapped does. The profile is a planted linear one, so no structure is solved.
Run: python test_crust_cap_stages.py"""
import contextlib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import samuel_model as sm              # noqa: E402
import samuel_stack as ss              # noqa: E402
import samuel_thermal as st            # noqa: E402
import thermal_ale as ta               # noqa: E402
import thermal_stack as ts             # noqa: E402

D0, T_M, T_C, ETA0, CAP_MYR, STEPS = 200e3, 1850.0, 2150.0, 1e19, 1.0, 3      # a soft mantle: the lid thins while the crust grows
CEILING = "is above its ceiling V_sil/V_cr"
bad = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    bad += not ok
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


class Prof:
    radius_m, core_radius_m = st.R_PLANET_M, st.R_CORE_NO_BML_M

    def pressure(self, r):
        return 3500.0 * 3.7 * (st.R_PLANET_M - r)

    def gravity(self, r):
        return 3.7


def stack(margin_m: float, recycling: bool = True):
    r_p, r_c = st.R_PLANET_M, st.R_CORE_NO_BML_M
    lam = ts._shell(r_p, r_c) / ts._shell(r_p, r_p - D0 - margin_m)          # the ceiling: D_cr = D0 + margin
    s = ss.samuel_stack(lam=lam, profile=Prof(), g=3.7, model="no_bml", stefan_mode="total", crust_recycling=recycling,
                        lid_base_flux="cells", source_volume=True, source_lid_heat=True)
    s.core.params["t0"], s.mantle.params["t0"] = T_C, T_M
    s.mantle.params["eta0"] = s.eta0 = ETA0
    return s


@contextlib.contextmanager
def planted(mod, skip: int | None = None):
    """Start `mod.run` at D_l = D_cr = D0 and stop it after STEPS accepted states; `skip` takes the cap out of the
    skip-th state a step forms. Yields every (D_l, D_cr) evaluated."""
    orig, cap, d0, seen, n, k = mod.state_terms, ts.crust_cap, (mod.D_L_0_M, mod.D_CR_0_M), [], [0], [0]

    def f(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage"):
        if mode == "accept":
            n[0] += 1
            k[0] = 0
            if n[0] > STEPS:
                raise sm.Refused("planted stop")
        seen.append((d_l, d_cr))
        return orig(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)

    def g(s_, y):
        k[0] += 1
        return y if k[0] == skip else cap(s_, y)
    mod.state_terms, ts.crust_cap = f, g
    mod.D_L_0_M = mod.D_CR_0_M = D0
    try:
        yield seen
    finally:
        mod.state_terms, ts.crust_cap = orig, cap
        mod.D_L_0_M, mod.D_CR_0_M = d0


for name, mod, stages in (("thermal_stack", ts, (None, "y2", "y3", "y4", "the end state")), ("thermal_ale", ta, ("y2", "y3"))):
    with planted(mod) as seen:
        out = mod.run(stack(1.0), CAP_MYR)
    rows = out["rows"]
    check(f"B6 — {name}: the step goes on", out.get("refused") == "planted stop" and len(rows) == STEPS,
          f"{str(out.get('refused'))[:90]} · D_l {rows[0]['d_l'] / 1e3:.3f} to {rows[-1]['d_l'] / 1e3:.3f} km")
    check(f"B6 — {name}: no state it evaluates has crust below the lid", all(c <= d for d, c in seen), f"{len(seen)} states")
    for i, stage in enumerate(stages, 1):
        if stage is None:                                # the state that measures the lid's push-back (board 2-101): refused there, it is counted, not the run's end
            continue
        with planted(mod, skip=i):
            out = mod.run(stack(1.0), CAP_MYR)
        check(f"B6 — {name}: control, no cap on {stage}: refused at the ceiling", CEILING in str(out.get("refused")),
              f"after {len(out['rows'])} states · {str(out.get('refused'))[:70]}")
    with planted(mod) as seen:
        out = mod.run(stack(1.0, recycling=False), CAP_MYR)
    check(f"B6 — {name}: without crust_recycling nothing is capped", CEILING in str(out.get("refused"))
          and any(c > d for d, c in seen), str(out.get("refused"))[:70])
print(f"{bad} failed" if bad else "all passed")
sys.exit(1 if bad else 0)
