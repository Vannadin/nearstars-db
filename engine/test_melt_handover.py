# 보드 2-81 시험 — 녹는 곡선을 자기 범위 안에서만 읽고 엔진 곡선으로 넘기는 규칙: 이음매가 이어지는지, 안 만나면 상수로 미는지, 읽는 곳마다 규칙을 타는지, 미분화 천체 거절
"""Registration `pc/ea-kernel/2-81/registration.frozen.md` (artifacts), lines A1, A4, A6, A7. No history is run and no
structure is solved: the pressure profile is a planted linear one. Run: python test_melt_handover.py"""
import copy
import math
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import body_stack as bs                # noqa: E402
import eos                             # noqa: E402
import melt_exact                      # noqa: E402
import samuel_layer as lay             # noqa: E402
import samuel_model as sm              # noqa: E402
import thermal_ale as ta               # noqa: E402

HERE = Path(__file__).resolve().parent
bad = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global bad
    bad += not ok
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""))


def refused(fn, needle: str, kind=sm.Refused) -> tuple[bool, str]:
    try:
        fn()
        return False, "not refused"
    except kind as e:
        return needle in str(e), str(e)


MARS = sm.plate_curves()
m = sm.melt_curves(MARS)

# ── A1: the joints
eps = 1e-9
for name, p, f in (("the solidus' second and third line", m.p_top, m.sol), ("the solidus onto the engine's", m.p_sol, m.sol),
                   ("the liquidus onto the engine's", m.p_liq, m.liq)):
    step = abs(f(p, math.nextafter(p, math.inf)) - f(p, p))
    check(f"A1 — {name} meet at {p:.3f} GPa", step < 1e-6, f"step {step:.1e} K")
check("A1 — no shift where the curves cross", m.shift_sol == 0.0 and m.shift_liq == 0.0)
check("A1 — the engine's own seams, 140 and 173.6 GPa, are among the seams a shell is cut at",
      {140.0, 173.6} <= {round(p, 1) for p in m.seams}, str(m.seams))
grid = [10.0 + 0.01 * k for k in range(1, 12901)]
sol, liq = [m.sol(p) for p in grid], [m.liq(p) for p in grid]
check("A1 — both rise at every 0.01 GPa from 10 to 139 GPa", all(b > a for a, b in zip(sol, sol[1:])) and
      all(b > a for a, b in zip(liq, liq[1:])))
check("A1 — the liquidus stays above the solidus", all(b > a for a, b in zip(sol, liq)),
      f"least {min(b - a for a, b in zip(sol, liq)):.0f} K")
check("A1 — past the hand-over the engine's curves are read", m.sol(60.0) == eos.silicate_solidus(60e9) and
      m.liq(60.0) == eos.silicate_liquidus(60e9))
LOW = {**MARS, "liquidus": (1900.0, 64.7109, -3.97463, 0.0957894)}       # a liquidus that never meets the engine's
u = sm.melt_curves(LOW)
h = u.handover["liquidus"]
step = abs(u.liq(25.0, math.nextafter(25.0, math.inf)) - u.liq(25.0, 25.0))
check("A1 — curves that never meet: shifted to meet at the range's end", h["at_gpa"] == 25.0 and h["shift_k"] != 0.0
      and step < 1e-6, f"shift {h['shift_k']:+.1f} K, step {step:.1e} K")
check("A1 — the shift carries grade, source and counter-evidence", h["grade"] == "derived" and "25 GPa" in h["source"]
      and bool(h["counter_evidence_searched"]))
ok, msg = refused(lambda: sm.melt_curves({**MARS, "valid_to_gpa": 600.0}), "no value at 600")
check("A1 — no value at the range's end: refused by name", ok, msg)
CROSS = {**MARS, "low": (900.0, 120.2, -4.877), "high": (1614.0, 38.18, -1.323), "top": (23.0, 1887.0, 77.75),
         "liquidus": (1700.0, 20.0, 0.0, 0.0)}
sm.melt_curves(CROSS).check_to(135.0)            # shifted too, but its liquidus stays on top: it serves
ok, msg = refused(lambda: sm.melt_curves({**CROSS, "liquidus": (1000.0, 41.0, 0.0, 0.0)}).check_to(135.0), "cannot serve")
check("A1 — a shift that puts the liquidus under the solidus: refused by name", ok, msg)
ok, msg = refused(lambda: sm.melt_curves({k: v for k, v in MARS.items() if k != "valid_to_gpa"}), "no range")
check("A1 — a curve set without a range: refused by name", ok, msg)
ok, msg = refused(lambda: m.sol(501.0), "500 GPa")
check("A1 — past 500 GPa: refused by name", ok, msg)
cs = sm.plate_curves()
first = sm.melt_curves(cs)
again = sm.melt_curves(cs)
cs["valid_to_gpa"] = 23.5
check("a set keeps its hand-over, and a changed coefficient is worked out again", first is again and
      sm.melt_curves(cs) is not first and sm.melt_curves(cs).end == 23.5)
check("the note: none while the body's curves cover it, else where and onto what",
      m.note(21.5) is None and m.note(114.0)["solidus"]["at_gpa"] == m.p_sol and "above_140_gpa" not in m.note(114.0)
      and "above_140_gpa" in m.note(150.0))

# ── the kept hand-over goes by the values
d1 = copy.deepcopy(MARS)
a = sm.solidus(15.0, d1)
d1["high"] = (d1["high"][0] - 50.0,) + tuple(d1["high"][1:])
check("a curve set changed in place is resolved again", sm.solidus(15.0, d1) == a - 50.0)

# ── A4: every read site changes when the range ends early, and only through the rule
R_P, R_C = 6000e3, 3000e3
P = lambda r: 60e9 * (R_P - r) / (R_P - R_C)      # noqa: E731
KW = dict(d_cr=20e3, d_ref=300e3, delta_t_sol=150.0, extraction_below_pa=7.4e9, shells=240)
WIDE = {**MARS, "valid_to_gpa": 25.0}
EARLY = {**MARS, "top": None, "valid_to_gpa": 14.0}


class FakeStack:
    r_p, r_c = R_P, R_C
    body = {"melt_extraction_below_pa": 16e9, "crust_reference_fraction": 0.2, "delta_t_sol": 150.0}


def sites(cv: dict) -> dict:
    fs = FakeStack()
    fs.body = {**FakeStack.body, "curves": cv}
    g = lay.LayerGrid(5, r_c=R_C, d_d=100e3, c_p=1142.0, k_d=4.0, fe_mean=30.0, fe_top=None, latent=6e5,
                      pressure_gpa=lambda r: 18.0, curves=cv)
    return {"samuel_model.solidus": sm.solidus(18.0, cv), "samuel_model.liquidus": sm.liquidus(18.0, cv),
            "samuel_model.melt_integrals": sm.melt_integrals(2500.0, 2900.0, 5900e3, R_C, P, curves=cv, **KW),
            "melt_exact.solidus_branch": melt_exact.solidus_branch(18.0, False, 18.0, d_cr=0.0, d_ref=1.0,
                                                                   delta_t_sol=0.0, curves=cv),
            "melt_exact.melt_integrals": melt_exact.melt_integrals(2500.0, 2900.0, 5900e3, R_C, P, curves=cv, **KW),
            "thermal_ale.event_thresholds": ta.event_thresholds(fs, 20e3),
            "samuel_layer.LayerGrid solidus": g.t_sol, "samuel_layer.LayerGrid liquidus": g.t_liq}


w, e = sites(WIDE), sites(EARLY)
for k in w:
    check(f"A4 — {k} follows the range", w[k] != e[k])
truth = sm.melt_curves(EARLY)
check("A4 — each scalar site gives the rule's own value",
      e["samuel_model.solidus"] == truth.sol(18.0) and e["samuel_model.liquidus"] == truth.liq(18.0)
      and e["melt_exact.solidus_branch"] == truth.sol(18.0) and e["thermal_ale.event_thresholds"][0] == truth.sol(16.0)
      and e["samuel_layer.LayerGrid solidus"][0] < truth.sol(18.0))
mid, ex = (sm.melt_integrals(2500.0, 2900.0, 5900e3, R_C, P, curves=EARLY, **{**KW, "shells": 4800}),
           melt_exact.melt_integrals(2500.0, 2900.0, 5900e3, R_C, P, curves=EARLY, **KW))
check("A4 — the midpoint and the exact rule agree on the same curves", ex["deep_phi_v"] > 0 and
      abs(mid["deep_phi_v"] / ex["deep_phi_v"] - 1) < 1e-3, f"{mid['deep_phi_v'] / ex['deep_phi_v'] - 1:+.1e}")

# melt first appears where the solidus bends (22.997 GPa): one shell across it, both of its ends unmelted
at_p = lambda p: R_P - p * 1e9 / 60e9 * (R_P - R_C)      # noqa: E731
t_at = lambda p: m.sol(m.p_top) + 10.0 + 30.0 * (p - m.p_top)      # noqa: E731
one = melt_exact.melt_integrals(t_at(20.0), t_at(26.0), at_p(20.0), at_p(26.0), P, curves=MARS, **{**KW, "shells": 1})
fine = melt_exact.melt_integrals(t_at(20.0), t_at(26.0), at_p(20.0), at_p(26.0), P, curves=MARS, **{**KW, "shells": 400})
check("A4 — the exact rule cuts at the bend: a melt zone inside one shell is seen", one["deep_v"] > 0.0 and
      abs(one["deep_v"] / fine["deep_v"] - 1) < 1e-6, f"{one['deep_v']:.6e} against {fine['deep_v']:.6e} m³")

# ── A6: the side of a seam is the caller's
fs = FakeStack()
fs.body = {"curves": MARS, "melt_extraction_below_pa": 7.4e9, "crust_reference_fraction": 0.2, "delta_t_sol": 150.0}
_, _, hi, lo = ta.event_thresholds(fs, 20e3)
check("A6 — event_thresholds: the high line 2075.0 K and the low line 2075.3 K at the seam",
      hi == 2075.0 + 38.18 * 0.0 - 1.323 * 0.0 ** 2 and lo == 1361.0 + 120.2 * 10.0 - 4.877 * 10.0 ** 2, f"{hi!r} · {lo!r}")
up, dn = math.nextafter(140.0, math.inf), math.nextafter(140.0, 0.0)
for f, name in ((m.sol, "solidus"), (m.liq, "liquidus")):
    check(f"A6 — {name} at 140 GPa: each side its own value, from either side of the rounding",
          f(140.0, 130.0) == f(up, 130.0) and f(140.0, 150.0) == f(dn, 150.0) and f(140.0, 150.0) - f(140.0, 130.0) > 300.0,
          f"{f(140.0, 130.0):.1f} · {f(140.0, 150.0):.1f} K")

# ── A7: an undifferentiated body
doc = yaml.safe_load((HERE / "bodies/mars.yaml").read_text(encoding="utf-8"))
for label, v in (("bare", False), ("block", {"value": False, "grade": "authored", "source": "test", "note": "test"})):
    d = copy.deepcopy(doc)
    d["inputs"]["differentiated"] = v
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
        yaml.safe_dump(d, f, allow_unicode=True)
        path = Path(f.name)
    try:
        ok, msg = refused(lambda: bs.read(path), "`inputs.differentiated` is false", bs.Refused)
    finally:
        path.unlink()
    check(f"A7 — an undifferentiated body is refused by name ({label})", ok, msg)

print(f"{bad} failed" if bad else "all passed")
sys.exit(1 if bad else 0)
