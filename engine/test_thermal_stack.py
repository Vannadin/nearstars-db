# 층 목록 열진화(T2)의 시험 — 판 2 · 4 한 번 평가가 samuel_run 과 비트 같음 · B1′ · 판 2 회귀 여섯
"""Checks for `thermal_stack` (pre-registration `prereg-T2-layer-list.md` §7). The box sweeps (R4 · R4P)
are `tools/samuel_a_report.py --engine stack`'s; here one evaluation each and one full plate-2 run.

    python3 engine/test_thermal_stack.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import samuel_model as sm              # noqa: E402
import samuel_run as sr                # noqa: E402
import samuel_structure as ss          # noqa: E402
import samuel_thermal as st            # noqa: E402
import thermal_ale as ta               # noqa: E402
import thermal_stack as ts             # noqa: E402

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")
    fails += 0 if ok else 1


prof = ss.mars_profile(Path(__file__).resolve().parent / "bodies" / "mars.yaml")
G = prof.gravity(prof.radius_m)
LAYER = dict(d_d=st.D_D_M, k_d=4.0, lambda_d=14.373, fe_mean=96.97, fe_top=94.1306, nodes=41, melting=True)
STATE = (2158.1024424461625, 1815.5593199821958, 80e3, 20e3, 1.0)

# One evaluation, stack against the frozen `samuel_run` — plate 2 (no layer), plate 4 and 4P (layer).
for name, lam, kw in (("plate 2", 20.0, {}), ("plate 4", 10.0, {"model": "bml", "layer": LAYER}),
                      ("plate 4P", 10.0, {"model": "bml", "layer": LAYER, "p_m_mode": "top"})):
    a = sr.state_terms(sr.Setup(lam=lam, profile=prof, g=G, g_c=0.0, **kw), *STATE, -0.02)
    b = ts.state_terms(ts.samuel_stack(lam=lam, profile=prof, g=G, **kw), *STATE, -0.02)
    check(f"{name} — one evaluation bit-identical to samuel_run", a == b, f"{len(a)} keys · dT_m/dt {b['dtm']!r}")

# B1′ — D_d = 0 is no layer: the stack has no basal layer and evaluates as plate 2's bundle does.
s0 = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml", layer={**LAYER, "d_d": 0.0})
s1 = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml")
check("B1′ — D_d = 0 builds no basal layer, bit-identical to no layer",
      s0.basal is None and [x.role for x in s0.layers] == ["core", "mantle", "lid"]
      and ts.state_terms(s0, *STATE, -0.02) == ts.state_terms(s1, *STATE, -0.02))
check("the mantle names its volume — silicate without a layer, convective with one (C113)",
      s1.mantle.params["volume"] == "silicate"
      and ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml", layer=LAYER).mantle.params["volume"] == "convective")
check("the inner-core slot is empty in every reproduction stack (T2 §6)", s1.core.params["inner_core"] is None)

# Source-form switches (prereg-source-form-plates d9d5af99). SF-B1: off is T2 — every check above ran with
# them off. SF-에너지: in a layered stack every heating term adds back to the whole silicate's (1e-12).
import math                            # noqa: E402
sf = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml", layer=LAYER, source_volume=True, source_lid_heat=True)
L = ts.state_terms(sf, *STATE, -0.02)["layer"]
r_p, d_l, d_cr = st.R_PLANET_M, STATE[2], STATE[3]
shell = lambda a, b: 4 / 3 * math.pi * (a ** 3 - b ** 3)
v_lid, v_cr, v_sil = shell(r_p, r_p - d_l), shell(r_p, r_p - d_cr), shell(r_p, st.R_CORE_M)
h_pm = L["h_d"] / LAYER["lambda_d"]
lid_m, lid_cr = ts.lid_heat(sf, h_pm, v_sil, v_cr)     # what `run` hands the lid grid (backlog #33)
total = lid_m * (v_lid - v_cr) + lid_cr * v_cr + L["h_m"] * L["v_conv_p"] + L["h_d"] * L["v_d"]
check("SF-에너지 — h_m (V_lid − V_cr) + h_cr V_cr + h_m V_conv′ + H_d V_d = H_pm V_sil (1e-12)",
      abs(total / (h_pm * v_sil) - 1.0) < 1e-12, f"ratio {total / (h_pm * v_sil) - 1.0:+.2e}")
off = ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml", layer=LAYER)
om, oc = ts.lid_heat(off, h_pm, v_sil, v_cr)
t_off = om * (v_lid - v_cr) + oc * v_cr + L["h_m"] * L["v_conv_p"] + L["h_d"] * L["v_d"]
check("C114 switch — with it off the lid's split breaks the balance (the preserved T2 behaviour)",
      abs(t_off / (h_pm * v_sil) - 1.0) > 1e-3, f"ratio off {t_off / (h_pm * v_sil) - 1.0:+.3e}")
p2 = ts.state_terms(ts.samuel_stack(lam=20.0, profile=prof, g=G), *STATE, -0.02)
p2s_stack = ts.samuel_stack(lam=20.0, profile=prof, g=G, source_volume=True)
p2s = ts.state_terms(p2s_stack, *STATE, -0.02)
check("C113 switch — plate 2's mantle volume becomes the convective one and dT_m/dt moves",
      p2s_stack.mantle.params["volume"] == "convective" and p2s["dtm"] != p2["dtm"],
      f"dT_m/dt {p2['dtm']:.4e} → {p2s['dtm']:.4e} K/s")

# C145 check 6 — the continuation on synthetic roots driven over time (prereg-c145-fold-continuation §4.6):
# a close pair tracked down to 0.2 km into a fold (one event at t*, onto the far root), a neighbour 0.2 km
# behind (no event, no halving loop), and E0's 20 km pair with no fold (no event, no branch change).
import fold_track as ft                # noqa: E402

FX_LO, FX_HI = 0.0, 1.4e6                                   # a shell of the real size (cells 0.34 km)


def fixture_run(h_of, x0, dt, seed=None):
    t, events, tries, min_gap = 0.0, [], 0, math.inf
    h0 = h_of(0.0)
    r = seed if seed is not None else ft.accept(h0, None, min(ft.scan(h0, FX_LO, FX_HI, ft.FULL_SCAN),
                                                              key=lambda q: abs(q - x0)), FX_LO, FX_HI)
    if seed is not None:
        r.g = ft.hump_sign(h0, r)
    while t < 1.0 - 1e-15:
        count = [0]

        def step(y, t0, hh, r=r):
            count[0] += 1
            hf = h_of(t0 + hh)
            if ft.local_root(hf, r, FX_LO, FX_HI) is None:
                raise ft.lost(hf, r, "δ_b")
            return [t0 + hh]
        _, used, ev = ft.advance(step, [t], t, min(dt, 1.0 - t), 1.0)
        tries += count[0]
        t += used
        hf = h_of(t)
        if ev is not None:
            cell, nb = (FX_HI - FX_LO) / ft.FULL_SCAN, r.ahead()
            new = ft.pick_after(ft.scan(hf, FX_LO, FX_HI, ft.FULL_SCAN), r.x, (min(r.x, nb) - cell, max(r.x, nb) + cell))
            events.append((t, new))
            r = ft.accept(hf, None, new, FX_LO, FX_HI)
        else:
            r = ft.accept(hf, r, ft.local_root(hf, r, FX_LO, FX_HI), FX_LO, FX_HI)
        if r.ahead() is not None:
            min_gap = min(min_gap, abs(r.ahead() - r.x))
    return r, events, tries, min_gap


C0, FAR, TSTAR = 500e3, 560e3, 0.37
r, ev, tries, gap = fixture_run(lambda t: (lambda x: ((x - C0) ** 2 - 1e6 * (TSTAR - t) / TSTAR) * (FAR - x)),
                                C0 - 1000.0, 0.002)
check("C145 ⑥ close pair into a fold — tracked to ≤ 0.2 km, one event at t*, onto the far root",
      len(ev) == 1 and abs(ev[0][0] - TSTAR) <= 2 * ft.EVENT_TOL_GYR and abs(ev[0][1] - FAR) < 1.0 and gap <= 200.0,
      f"events {len(ev)} · t* {ev[0][0] if ev else None!r} · closest tracked gap {gap:.1f} m · tries {tries}")
r, ev, tries, gap = fixture_run(lambda t: (lambda x: (x - (C0 - 200.0)) * (x - (C0 + 2000.0 * t)) * (FAR - x)),
                                C0, 0.05, seed=ft.Root(C0, 0.0, C0 - 200.0, FAR))
check("C145 ⑥ neighbour 0.2 km behind — no event, the adopted root kept, bounded tries",
      not ev and abs(r.x - (C0 + 2000.0)) < 1.0 and tries <= 40, f"end {r.x:.1f} m · tries {tries} for 20 steps")
r, ev, tries, gap = fixture_run(lambda t: (lambda x: (x - (C0 + 5000.0 * t)) * (x - (C0 + 20e3 + 5000.0 * t))
                                           * (FAR + 50e3 - x)), C0 + 20e3, 0.05)
check("C145 ⑥ E0 window a — a 20 km pair, no fold: no event, no branch change",
      not ev and abs(r.x - (C0 + 25e3)) < 1.0, f"end {r.x:.1f} m · tries {tries}")

# the pole (directing 10-20): a run whose T_c − T_b changes sign ends in the named refusal, not a result. T_b is
# shifted to T_c + 5 K on accepted rows past 0.05 Gyr (the run's own gap is ≥ 0.43 K and keeps its sign on R2).
# r2 2dc5bff3 P1: only on the printed bottom. A basal-layer run (grid_flux+jump) shifted the same way runs on past the
# sign change; it is stopped at 0.1 Gyr by a planted refusal, which it must reach instead of the pole at 0.0577.
def _pole_run(mod, mk, stop_at=None):
    orig = mod.state_terms

    def shifted(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode="stage", _o=orig):
        if stop_at is not None and t_gyr > stop_at:
            raise mod.sm.Refused("planted stop")
        f = _o(s_, t_c, t_m, d_l, d_cr, t_gyr, grad, mode=mode)
        if mode == "accept" and t_gyr > 0.05:
            f = {**f, "t_b": t_c + 5.0}
        return f
    mod.state_terms = shifted
    try:
        return mod.run(mk(), 10.0)
    finally:
        mod.state_terms = orig


for mod, mk, mk_layer in (
        (ts, lambda: ts.samuel_stack(lam=20.0, profile=prof, g=G, rules="printed"),      # the pole is eq. 17's own (board 2-86)
         lambda: ts.samuel_stack(lam=10.0, profile=prof, g=G, model="bml", layer=LAYER)),
        (sr, lambda: sr.Setup(lam=20.0, profile=prof, g=G, g_c=prof.gravity(st.R_CORE_NO_BML_M)),
         lambda: sr.Setup(lam=10.0, profile=prof, g=G, g_c=0.0, model="bml", layer=LAYER))):
    pol = _pole_run(mod, mk)
    check(f"pole — {mod.__name__}: a run across T_c = T_b refuses by name",
          pol.get("refused", "").startswith("T_c − T_b changed sign between t = ") and pol["refused_at_gyr"] < 0.2
          and "tc_tb_sign" in pol, f"{pol.get('refused', 'no refusal')[:160]} at {pol.get('refused_at_gyr')}")
    pol = _pole_run(mod, mk_layer, stop_at=0.1)
    check(f"pole — {mod.__name__}: a basal-layer run across T_c = T_b runs on (no pole on a jump bottom)",
          pol.get("refused") == "planted stop" and pol.get("tc_tb_sign", {}).get("sign_changes", 0) >= 1,
          f"{pol.get('refused', 'no refusal')[:120]} at {pol.get('refused_at_gyr')} · {pol.get('tc_tb_sign')}")

# Board 2-74 — a run refuses a stack that was already used (registration: artifacts pc/ea-kernel/2-74). Without the check
# the used stack runs on and answers other numbers (plate 4P); the history is 1e-6 Gyr, 68–70 rows, a fresh run 8–30 s.
def _short(**kw):
    s = ts.samuel_stack(profile=prof, g=G, **kw)
    s.body["age_gyr"] = s.body["t_initial_gyr"] + 1e-6
    return s


def _carried(s) -> dict:
    """Every field on the stack, the grid and track by their contents."""
    return {k: repr(vars(v)) if hasattr(v, "__dict__") else repr(v) for k, v in vars(s).items()}


def _used_check(name: str, mod, s) -> None:
    before = _carried(s)
    try:
        o = mod.run(s, 5.0)
        got = f"ran on: {len(o['rows'])} rows, T_c {o['rows'][-1]['t_c']!r}, limit hits {len(s.fixed_point_limit_hits)}"
    except ValueError as e:
        got = str(e)
    except Exception as e:                       # noqa: BLE001 — another error is a red line, not a crash
        got = f"{type(e).__name__}: {e}"
    after = _carried(s)
    check(f"2-74 — {name}, then {mod.__name__}.run: refused by name",
          got.startswith(f"{mod.__name__}.run: this stack was already used"), got[:160])
    check(f"2-74 — {name}, then {mod.__name__}.run: the refusal changes nothing on the stack", before == after,
          f"changed {sorted(k for k in after if before.get(k) != after[k])}")


P4 = dict(lam=10.0, model="bml", layer=LAYER, p_m_mode="top")
for first in (ts, ta):
    used = _short(**P4, root_branch="smallest")
    r1 = first.run(used, 5.0)
    check(f"2-74 — a fresh stack runs in {first.__name__}", "refused" not in r1 and len(r1["rows"]) > 60,
          f"{len(r1['rows'])} rows, T_c {r1['rows'][-1]['t_c']!r}")
    for second in (ts, ta):                      # one first run serves both rows: a refusal leaves the stack as it was
        _used_check(f"run by {first.__name__} (4P, smallest root)", second, used)
for second in (ts, ta):
    seen = _short(**P4)
    ts.state_terms(seen, seen.core.params["t0"] - 200.0, seen.mantle.params["t0"] + 100.0, 80e3, 20e3, 1.0, -0.02)
    _used_check("evaluated once (4P, main path)", second, seen)
    seen = _short(lam=20.0)
    try:
        ts.state_terms(seen, 1400.0, 1100.0, 300e3, 20e3, 1.0, -0.02)
        why = "answered"
    except sm.Refused as e:
        why = str(e)
    check("2-74 — the planted evaluation is refused before eval_count is raised",
          why.startswith("no bracket for δ_u") and seen.eval_count == 0, f"{why} · eval_count {seen.eval_count}")
    _used_check("evaluated once and refused (plate 2)", second, seen)

# R2 — plate 2's six regression pins, through the stack. They are `samuel_run`'s, which has eq. 17 alone: the printed form (board 2-86).
out = ts.run(ts.samuel_stack(lam=20.0, profile=prof, g=G, rules="printed"), 10.0)
# 거절된 판은 접힘 사건 · 여섯 핀 칸이 없다 — KeyError 로 죽지 않고 거절 까닭을 이름 댄 FAIL 로 찍는다(줄은 빨강 그대로).
if "refused" in out:
    check("R2 — the stack runs to 4.5 Gyr (the six pins need a full run)", False,
          f"refused at {out['refused_at_gyr']:.6f} Gyr — {out['refused'][:200]}")
    print(f"  test_thermal_stack — 실패 {fails}")
    sys.exit(1)
v = sr.curve_values(out["rows"])
print(f"  [C145 접힘 사건] R2: {len(out['fold_events'])} — {out['fold_events']} · 거절된 접힘 {out['fold_rejected']}")
print(f"  [T_c − T_b 부호] R2: {out['tc_tb_sign']}")
print(f"  [안쪽 근 이어 따라감] R2: {out['carries']}")
# the same pins and widths as test_samuel_run.FROZEN_L20 / FROZEN_TOL (K to the frozen decimal; peak time 0.0005 Gyr)
# C116: moved with INFER_TOL 5e-7 (Mars's core mass fraction); old values beside FROZEN_L20
# C118: moved again with the phase-boundary step cut (Mars's Fe-S core crosses 19 GPa); old values beside FROZEN_L20
# speed stack (2026-09-29): moved again with Mars's table rebuilt on the new shot path; old values beside FROZEN_L20
# C145 (2026-10-01): moved with the continuation of the δ_b root (no artefact jump at 0.783 Gyr); old values beside FROZEN_L20
# C145 NaN class (2026-10-19): the move is layered Mars (db3c73b4), now reachable; the tracker fix removes the false
# refusal at 0.749176 Gyr (r2 5cee6df2 n1); old values beside FROZEN_L20. R2 passes the printed pole at 0.426 K
# (1.081 Gyr): a future refusal there is the pole (pole_check), not this fix; the gain cap (cleared 74205ba5) is the
# ready answer (r2 2dc5bff3 m1)
# O8 (owner 10-30): moved with the default configuration; old values and the 0.709015 Gyr multi-root carry beside FROZEN_L20
# E-steps RK4-T (01f82725, landed in ee5b24fe): moved with the fixed step's T as an RK4 state; old values beside FROZEN_L20
#   (post-landing owner disclosure: artifacts rewrite/owner-direction.md at 1ad0a2371; PC check b0be927da equal)
for key, want, tol in (("T_c today", 2094.26, 0.005), ("T_m today", 1936.80, 0.005), ("T_c(1) − T_c0", -50.33, 0.005),
                       ("T_m(1) − T_m0", 287.31, 0.005), ("T_m peak", 2042.37, 0.005), ("T_m peak time", 1.1641, 0.0005)):
    check(f"R2 — {key} = {want}", abs(v[key] - want) <= tol, f"{v[key]:.6f}")

print(f"  test_thermal_stack — {'모두 통과' if not fails else f'실패 {fails}'}")
sys.exit(1 if fails else 0)
