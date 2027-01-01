# δ_u 근 찾기가 Ra = Ra_c 의 뜀을 근으로 받지 않는지 — 240 점 훑기의 개수, 심은 여덟 경우, 줄을 하나씩 뺀 변이 아홉이 빨강인지
"""The Z defect (artifacts pc/ea-kernel/formal/z-root/registration.frozen.md 9203e0f4, post-freeze note 1): below Ra_c the
upper layer is δ_u = 0, just above it the whole shell, so the δ_u scan sees a sign change that is no root; there δ_b's cap
is 0 and q_c divided by it. Lines Z1 (counts), Z4, Z6 and N1–N9. The bit identity of the 100 roots is an artifacts run.

    python3 engine/test_z_root.py

A mutant is an in-memory edit of thermal_stack.py's text; the tree is only read."""
from __future__ import annotations

import math
import sys
import types
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS

ENGINE = Path(__file__).resolve().parent
sys.path.insert(0, str(ENGINE))
import fold_track as ft                 # noqa: E402
import samuel_model as sm               # noqa: E402
import samuel_stack as ss               # noqa: E402
import samuel_thermal as st             # noqa: E402
import thermal_stack as ts              # noqa: E402

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")
    fails += not ok


class Prof:
    """Hydrostatic Mars-size pressure (review-1207 numerics.md's fixture); no structure is solved."""
    radius_m = st.R_PLANET_M

    def pressure(self, r):
        return 3500.0 * 3.7 * (st.R_PLANET_M - r)

    def gravity(self, r):
        return 3.7


def stack(mode, **kw):
    return ss.samuel_stack(lam=11.7, profile=Prof(), g=3.7, model="no_bml", p_m_mode=mode, **kw)


def cold(mod, mode, d_l, t_m):
    """(kind, jump brackets dropped, |residual| / shell) of one cold solve at T_c = T_m + 300 K."""
    s = stack(mode)
    t_l = sm.lid_base_temperature(t_m, s.e_star, s.opt["a_rh"], s.opt["r_gas"])
    try:
        z = mod.solve_boundary_layers(s, t_m + 300.0, t_m, d_l, t_l, None, "nearest")
    except (sm.Refused, ZeroDivisionError) as e:
        return type(e).__name__, s.jump_brackets, 0.0
    if z is None:
        return "no bracket", s.jump_brackets, 0.0
    return "root", s.jump_brackets, abs(z[3]["delta_u"] - z[0]) / (s.r_p - d_l - s.r_base)


# ── Z1, Z4 — the 240-point sweep ───────────────────────────────────────────────────────────────
POINTS = [(m, d, float(t)) for m in ("top", "mid") for d in (150e3, 250e3, 350e3) for t in range(1560, 1640, 2)]
got = {p: cold(ts, *p) for p in POINTS}
kinds = Counter(k for k, _, _ in got.values())
check("Z1 — 240 cold starts: 101 roots, 139 named «no bracket», nothing else",
      kinds == {"root": 101, "no bracket": 139}, str(dict(kinds)))
dropped = Counter(n > 0 for k, n, _ in got.values() if k == "no bracket")
check("Z1 — a jump was dropped at 102 of the 139 (100 former crashes, 2 former silent states)", dropped[True] == 102, str(dict(dropped)))
check("Z1 — T_m 1594 K under a 150 km lid solves (a crash before)", got["top", 150e3, 1594.0][0] == "root", str(got["top", 150e3, 1594.0]))
worst = max(r for _, _, r in got.values())
check("Z4 — every accepted root's residual is within the tolerance", worst <= ts.ROOT_RESIDUAL_TOL, f"largest {worst:.2g} of the shell")

# ── planted layers ─────────────────────────────────────────────────────────────────────────────
W = 1.0e6                               # the planted shell, m; x = δ_u / W


def poly(*roots):
    return lambda x: 0.4 * math.prod(q - x for q in roots)


def hole(f, a, b):
    """f with a cap of 0 on (a, b)."""
    def g(x):
        if a < x < b:
            raise sm.CapZero("planted")
        return f(x), False
    return g


def pair(x):
    """Roots .502 and .506 and the jump at .525, all in scan cell 16 (.5–.53125); its midpoint leads to the jump."""
    return (4e2 * (x - .502) * (x - .506), False) if x < .525 else (-.3, True)


def two_steps(x):
    return .3 if x < .2 else -.2 if x < .35 else .2 if x < .41 else -.2


def vanish(x):
    """Two of three inner δ_b roots (120, 140, 190 km) vanish at x = .41, so «smallest» leaps from 120 to 190 km and δ_u's
    residual changes sign with no δ_u root: samuel_run's Λ 20 «smallest» row (artifacts z-root/note-1225/jump_look.out)."""
    def g_b(db):
        return db - (1e-11 * (db - 120e3) * (db - 140e3) * (db - 190e3) if x < .41 else .1 * (db - 190e3))
    return (lambda db: .003 if db < 130e3 else -.004), False, g_b


#: (name, layer function, tracked root or None, the passing answers)
CASES = [
    ("a no-value trial in the first bracket, roots at .5 and .7", hole(poly(.2, .5, .7), .202, .2035), None, lambda r: r in ("0.5", "0.7")),
    ("Z6 a jump and a root pair in one cell", pair, None, lambda r: r in ("0.502", "0.506", "no bracket, 1 dropped")),
    ("a step without a root", lambda x: (.3 if x < .41 else -.2, False), None, lambda r: r.startswith("Refused: no δ_u root: 1 ")),
    ("two steps and a no-value bracket: only the steps are counted", hole(two_steps, .202, .2035), None, lambda r: r.startswith("Refused: no δ_u root: 2 ")),
    ("two inner roots vanish between trials", vanish, None, lambda r: r.startswith("Refused: no δ_u root: 1 ")),
    ("a tracked trial meets a cap of 0", hole(poly(.4), .39, .5), .4, lambda r: r == "Lost δ_u"),
    ("a tracked bracket holds a jump", lambda x: (.3, False) if x < .4005 else (-.2, True), .4, lambda r: r == "Lost δ_u"),
]


def planted(mod, f, tracked):
    def layers(du, db):
        v, sub, *g_b = f(du / W)
        return ({"delta_u": du + (v(db) if callable(v) else v) * W, "subcritical": sub},
                {"delta_b": g_b[0](db) if g_b else 1e3}, 1900.0, 2e10, 1e21)
    keep, mod._layers_fn = mod._layers_fn, lambda *a: layers
    s = NS(r_p=3.4e6, r_base=2.3e6, carries=[], cold_db=None)
    prev = None if tracked is None else ft.Track(ft.Root(tracked * W, dx=500.0), ft.Root(1e3, dx=1.0))
    try:
        z = mod.solve_boundary_layers(s, 2100.0, 1700.0, 1e5, 1500.0, prev, "smallest" if f is vanish else "nearest")
        return f"no bracket, {s.jump_brackets} dropped" if z is None else f"{z[0] / W:.6g}"
    except ft.Lost as e:
        return f"Lost {e.equation}"
    except sm.Refused as e:
        return f"Refused: {e}"
    finally:
        mod._layers_fn = keep


def path_check(mod):
    """state_terms at a good state whose second, record-only cold solve refuses (55 H1)."""
    s, solve, n = stack("top", path_check_every=1), mod.solve_boundary_layers, [0]

    def second_refuses(*a, **k):
        n[0] += 1
        if n[0] == 2:
            raise sm.Refused("planted")
        return solve(*a, **k)
    mod.solve_boundary_layers = second_refuses
    try:
        mod.state_terms(s, 1950.0, 1650.0, 1e5, 1e3, 0.1, 0.01)
        return "NaN recorded" if n[0] == 2 and math.isnan(s.path_checks[0][4]) else f"calls {n[0]}, {s.path_checks}"
    except sm.Refused as e:
        return f"Refused: {e}"
    finally:
        mod.solve_boundary_layers = solve


def red(mod) -> list:
    """The planted cases `mod` fails."""
    out = [(name, r) for name, f, tr, ok in CASES if not ok(r := planted(mod, f, tr))]
    r = path_check(mod)
    return out + ([] if r == "NaN recorded" else [("the path check refuses", r)])


for name in [c[0] for c in CASES] + ["the path check refuses"]:
    bad = dict(red(ts))
    check(name, name not in bad, bad.get(name, ""))

# ── N1–N9 — each line taken out must turn its own case red ─────────────────────────────────────
SRC = (ENGINE / "thermal_stack.py").read_text(encoding="utf-8")
FILTER = ("    brackets = [b for b in brackets if b[0] in flat]\n", "")
RESIDUAL = ("<= ROOT_RESIDUAL_TOL * (r_l - r_c):\n            return", "<= math.inf:\n            return")


def uncaught(comment):
    return ("except sm.CapZero:                           # " + comment, "except ZeroDivisionError:  # " + comment)


MUTANTS = [
    ("N1 the flip filter removed", [FILTER], "Z6"),
    ("N2 the residual check removed", [RESIDUAL], "a step without"),
    ("N2 the residual check removed, for the vanishing inner roots", [RESIDUAL], "two inner roots"),
    ("N4 the tracked residual check removed", [('if not abs(up["delta_u"] - d_u) <= ROOT_RESIDUAL_TOL * (r_l - r_c):', "if False:")], "a tracked bracket"),
    ("N5 a cap of 0 escapes its trial", [uncaught("Ra at Ra_c on this trial")], "a no-value trial"),
    ("N6 filter and residual check removed", [FILTER, RESIDUAL], "Z6"),
    ("N7 a no-value trial ends the search", [("            continue\n        try:\n            rts", "            return None\n        try:\n            rts")], "a no-value trial"),
    ("N8 a cap of 0 escapes the tracked path", [uncaught("Ra at Ra_c on a tracked trial")], "a tracked trial"),
    ("N9 the path check's refusal escapes", [("except sm.Refused:                           # a record only", "except ZeroDivisionError:  # a record only")], "the path check"),
    ("the refusal counts skipped brackets", [("{len(failed)} brackets held", "{len(brackets)} brackets held")], "two steps"),
]


def mutant(edits):
    src = SRC
    for a, b in edits:
        assert src.count(a) == 1, (src.count(a), a)
        src = src.replace(a, b)
    mod = types.ModuleType("thermal_stack_mutant")
    mod.__file__ = str(ENGINE / "thermal_stack.py")
    sys.modules[mod.__name__] = mod
    exec(compile(src, mod.__file__, "exec"), mod.__dict__)
    return mod


check("the unedited text run as a mutant is green (the identity control)", not red(mutant([])))
for name, edits, case in MUTANTS:
    mod = mutant(edits)
    bad = red(mod)
    check(f"{name} → red", any(c.startswith(case) for c, _ in bad), "; ".join(f"{c}: {r[:40]}" for c, r in bad))
    if name.startswith("N5"):
        k = cold(mod, "top", 150e3, 1594.0)[0]
        check("N5 on the engine's own layers — T_m 1594 K is refused", k == "CapZero", k)

real = sm.lower_layer
model = types.ModuleType("samuel_model_mutant")
model.__file__ = str(ENGINE / "samuel_model.py")
text = (ENGINE / "samuel_model.py").read_text(encoding="utf-8")
assert text.count("    if delta_b <= 0.0:\n") == 1
sys.modules[model.__name__] = model
exec(compile(text.replace("    if delta_b <= 0.0:\n", "    if False:\n"), model.__file__, "exec"), model.__dict__)
sm.lower_layer = model.lower_layer
try:
    k = cold(ts, "top", 150e3, 1594.0)[0]
finally:
    sm.lower_layer = real
check("N3 CapZero removed → T_m 1594 K crashes again", k == "ZeroDivisionError", k)

print(f"  test_z_root — {'모두 통과' if not fails else f'실패 {fails}'}")
sys.exit(1 if fails else 0)
