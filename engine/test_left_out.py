# 열역사가 빠뜨린 것을 답에 적는지(보드 2-103)와 새 솔버의 답을 구조로 바꾸는 어댑터의 시험 — 스키마 전수, 거절, 모든 끝, 한 번의 실제 풀이
"""Registration pc/ea-kernel/thermal-adapter/registration.md, A1 and A3 to A6.    python3 engine/test_left_out.py"""
from __future__ import annotations

import copy
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as NS

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import body_stack as bs                # noqa: E402
import samuel_model as sm              # noqa: E402
import samuel_structure as sst         # noqa: E402
import solver_profile as sp            # noqa: E402
import thermal_ale as ta               # noqa: E402
import thermal_stack as ts             # noqa: E402
from solver import context, from_v1, result, solve  # noqa: E402

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")
    fails += 0 if ok else 1


MARS, FAKE = HERE / "bodies/mars.yaml", HERE / "test_fixtures/earth_stagnant_test_only.yaml"
DOCS = {p: yaml.safe_load(p.read_text(encoding="utf-8")) for p in (MARS, FAKE)}


def written(path, mutate, use):
    """`use` on a changed copy of the file."""
    d = copy.deepcopy(DOCS[path])
    mutate(d["inputs"])
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / path.name
        out.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return use(out)


def outcome(path, mutate):
    try:
        return written(path, mutate, bs.read)
    except bs.Refused as e:
        return str(e)


def named(path, mutate=lambda i: None) -> dict:
    return {e["what"]: e for e in written(path, mutate, lambda p: bs.left_out(bs._checked(p)))}


# ── A6: every key of the schema in exactly one list, and the lists agree with what the reader asks for
def unplaced(schema) -> tuple:
    placed = [*bs.READ, *bs.THROUGH_STRUCTURE, *bs.NOT_HEAT, *(k for _, k in bs.LEFT_OUT)]
    return sorted(set(schema) - set(placed)), sorted(set(placed) - set(schema)), sorted({k for k in placed if placed.count(k) > 1})


schema = from_v1.input_specs(layer_engine=True)
check("A6 — every schema key stands in one list, and no list holds another", unplaced(schema) == ([], [], []), str(unplaced(schema)))
check("A6 — every thing left out has its sentence, and no sentence is without one", list(bs.WHY) == list(dict.fromkeys(w for w, _ in bs.LEFT_OUT)))
check("A6 — control: a new schema key is caught", unplaced({**schema, "new_heat_key": {}})[0] == ["new_heat_key"])
asked, real = set(), from_v1.Inputs._ask


def recording(self, key):
    if self._path == "inputs":
        asked.add(key)
    return real(self, key)


for path in DOCS:
    got = bs._checked(path)
    from_v1.Inputs._ask = recording
    try:
        bs._read(got)
    finally:
        from_v1.Inputs._ask = real
check("A6 — the keys the reader asks for are the list READ", asked == set(bs.READ), str(asked ^ set(bs.READ)))

# ── A5: refusals by name
for key, bad, fine in (("tidal_heating", True, False), ("ice_mass_fraction", 0.1, 0.0)):
    msg = outcome(FAKE, lambda i: i.update({key: bad}))
    check(f"A5 — {key} {bad} is refused by name", isinstance(msg, str) and msg.startswith(f"`inputs.{key}`"), str(msg)[:120])
    check(f"A5 — {key} {fine} reads as if absent", outcome(FAKE, lambda i: i.update({key: fine})) == outcome(FAKE, lambda i: None))

# ── A4: what is named, per body
mars, fake = named(MARS), named(FAKE)
check("A4 — Mars names its basal layer, the made-up Earth none", "basal layer" in mars and "basal layer" not in fake, f"{list(mars)} · {list(fake)}")
check("A4 — a basal layer of thickness 0 is none", "basal layer" not in named(MARS, lambda i: i["basal_layer_thickness_km"].update(value=0.0)))
tidal = named(FAKE, lambda i: i.update(eccentricity_forced=0.005, k2_over_q=0.0016)).get("tidal inputs", {})
check("A4 — tidal inputs without the flag are named", tidal.get("declared") == ["k2_over_q", "eccentricity_forced"], str(tidal))
check("A4 — nothing else is named on a file without it", "tidal inputs" not in mars and "tidal inputs" not in fake)


# ── A1, A3: the adapter, on one real solve (the legacy route, the quick one; both routes give the same kind of Answer)
body, _ = from_v1.load_v1(MARS)
ans, _ = solve.solve(body, context.Options(x0_strict=True))
check("A1 — Mars solves", isinstance(ans, result.Answer), str(getattr(ans, "text", "")))
prof = sp.from_answer(body, ans, "test")
edge, q = {b.name: b for b in ans.boundaries}, {x.key: x.point for x in ans.quantities}
core = edge["core/basal"] if "core/basal" in edge else edge["basal/core"]
over = next(b for n, b in edge.items() if "basal" in n and "core" not in n)


def same(p) -> list:
    """Where the profile differs from the Answer's own values."""
    rc = p.core_radius_m
    pairs = {"radius": (p.radius_m, q["radius"]), "core radius": (rc, core.r), "core mass": (p._interp(p.m, rc), core.m),
             "pressure there": (p.pressure(rc), core.p), "nmoi": (p.nmoi, q["nmoi"]), "mass": (p.mass_kg, body.mass)}
    return [f"{k}: {a!r} against {b!r}" for k, (a, b) in pairs.items() if a != b]


check("A1 — the profile's values are the Answer's own, exactly", same(prof) == [], "; ".join(same(prof)))
check("A1 — the rows rise from centre to surface", all(a <= b for a, b in zip(prof.r, prof.r[1:])) and all(a >= b for a, b in zip(prof.p, prof.p[1:])))
wrong = copy.copy(prof)
wrong.core_radius_m = over.r
check("A3 — control: the core's surface taken above the basal layer is caught", {x.split(":")[0] for x in same(wrong)} >= {"core radius", "core mass"}, "; ".join(same(wrong)))
grav = sst.interior.G * body.mass / q["radius"] ** 2
check("A1 — the surface gravity is the Answer's mass over its radius squared", prof.gravity(prof.radius_m) == grav, f"{prof.gravity(prof.radius_m)!r} against {grav!r}")
sea = copy.copy(prof)
sea.material = [*prof.material[:-1], "h2o_liquid"]
for label, mutate in (("the preset «water»", lambda i: i.update(composition_intent="water")), ("the made-up Earth", lambda i: None)):
    try:
        written(FAKE, mutate, lambda p: bs.body_stack(p, profile=sea))
        msg = "built"
    except bs.Refused as e:
        msg = str(e)
    check(f"A5 — {label}: a structure with water in it is refused by name", "h2o_liquid" in msg, msg)
check("A5 — control: the same file on the dry structure is built", written(FAKE, lambda i: None, lambda p: bs.body_stack(p, profile=prof)).r_p == prof.radius_m)
wet = NS(layers=(*body.layers, NS(id="sea", role="ocean")))
for label, b in (("an ocean above the rock", wet), ("no core", NS(layers=body.layers[1:]))):
    try:
        sp.from_answer(b, ans, "test")
        msg = "taken"
    except sp.Refused as e:
        msg = str(e)
    check(f"A5 — the adapter refuses {label} by name", ("sea" in msg) if b is wet else ("no core" in msg), msg)
with tempfile.TemporaryDirectory() as folder:
    loaded, _ = from_v1.load_v1(sp._for_the_solver(FAKE, folder))
    check("the made-up Earth's own mark is taken off for the solver, and the file of Mars is handed on as it is",
          not isinstance(loaded, result.Refusal) and sp._for_the_solver(MARS, folder) == MARS, str(getattr(loaded, "text", "")))


# ── A4: every ending of both solvers, bodies and plates
def endings(mod, make, stop_at):
    """`mod.run` refused at the accepted state number `stop_at` (None: run to an age cut to two steps)."""
    st, n, orig = make(), [0], mod.state_terms

    def f(*a, mode="stage", **kw):
        n[0] += mode == "accept"
        if stop_at is not None and n[0] > stop_at:
            raise sm.Refused("planted stop")
        return orig(*a, mode=mode, **kw)
    if stop_at is None:
        st.body["age_gyr"] = st.body["t_initial_gyr"] + 1e-4
    mod.state_terms = f
    try:
        return mod.run(st, 5.0)
    finally:
        mod.state_terms = orig


def molten(mod):
    st = bs.body_stack(MARS, profile=prof)
    st.core.params["t0"], st.mantle.params["t0"] = 4800.0, 4021.0
    return mod.run(st, 5.0)


makers = {"Mars": lambda: bs.body_stack(MARS, profile=prof),
          "plate 2": lambda: ts.samuel_stack(lam=5.0, profile=prof, g=prof.gravity(prof.radius_m))}
for mod in (ts, ta):
    runs = {f"{n}, {'reached' if k is None else f'refused at state {k + 1}'}": (n, k, endings(mod, m, k)) for n, m in makers.items() for k in (None, 0, 2)}
    runs["Mars, molten start"] = ("Mars", 0, molten(mod))
    for label, (who, k, o) in runs.items():
        what = [e["what"] for e in o.get("left_out", [])]
        want = ["inner core", *(named(MARS) if who == "Mars" else {})]
        check(f"A4 — {mod.__name__}, {label}: the answer says what was left out", (o.get("refused") is None) == (k is None) and what == want,
              f"{o.get('refused')} · {what}")

print(f"\n  test_left_out — {'모두 통과' if fails == 0 else f'실패 {fails}'}")
sys.exit(1 if fails else 0)
