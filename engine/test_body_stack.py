# 몸 파일에서 층 적분기 Stack 을 짓는 body_stack 의 시험 — 화성 칸 대조 · 비트 · 이름 댄 거절 · 핵이 더 차가운 시작의 거절 (ⓐ1)
"""Checks for ⓐ1 (pre-registration `prereg-a1-body-stack.md`, frozen ea6000e1, addenda 1–2).

    python3 engine/test_body_stack.py

A1-화성      — `body_stack(mars.yaml)` against `samuel_stack` (no-layer set, source-form switches, P_m at the upper
               end — addendum 1), slot by slot: every difference must be a body-file declaration or a structure
               derivation, and each is printed with its reason.
A1-화성-비트  — with those differences overwritten by the plate's values, one evaluation and one full 4.5 Gyr run are
               bit-identical to `samuel_stack` (the builder moves slots without changing values). ⚠ The frozen text
               also names a 4S point; Mars declares no basal layer (addendum 1), so no layered stack can be built
               from its body file — the check runs on the no-layer form only.
A1-거절      — each required field removed is refused by its name; Λ missing with no argument is refused; a bad grade
               and a non-number are refused; the shipped Earth (`mobile`) is refused by name.
A1-역전      — the test-only stagnant Earth, on a start written over it whose core is colder than its mantle's base and
               none of whose mantle is molten, reaches its age with the still layer above its core solved and ends on eq. 17
               (board 2-86); with eq. 17 alone it ends by the named refusal of that crossing (board 2-83); no
               `samuel_model` default is used.
2-85         — the engine's own two start temperatures: read from their own keys alone; a missing mantle start refused, a
               missing core start derived and noted; a start above the liquidus refused at step zero by both solvers; both
               body files, as they stand, run to their age.
"""
from __future__ import annotations

import copy
import math
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import body_stack as bs                # noqa: E402
import samuel_model as sm              # noqa: E402
import samuel_structure as sst         # noqa: E402
import thermal_ale as ta               # noqa: E402
import thermal_stack as ts             # noqa: E402

fails = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global fails
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}{' — ' + detail if detail else ''}")
    fails += 0 if ok else 1


MARS = HERE / "bodies" / "mars.yaml"
EARTH = HERE / "bodies" / "earth.yaml"
FAKE_EARTH = HERE / "test_fixtures" / "earth_stagnant_test_only.yaml"
STATE = (2191.8284607057844, 1752.7913502870781, 80e3, 20e3, 1.0)

prof = sst.mars_profile(MARS)
b = bs.body_stack(MARS, profile=prof)
s = ts.samuel_stack(lam=b.lam, profile=prof, g=prof.gravity(prof.radius_m), model="no_bml", p_m_mode="top",
                    source_volume=True, source_lid_heat=True, stefan_mode="total", crust_recycling=True, lid_base_flux="cells",
                    r_c=prof.core_radius_m)

# ── A1-화성 — slot by slot
EXPECTED = {("core", "rho"): "derived from the structure (core mass ÷ volume, decision ③)",
            ("core", "t0"): "the body file's thermal_evolution.core.initial_temperature_top",
            ("mantle", "t0"): "the body file's thermal_evolution.mantle.initial_temperature_top",
            ("lid", "r_top"): "the structure's radius",
            ("body", "age_gyr"): "the body file's age_gyr",
            ("body", "t_surface"): "the body file's surface_temperature_k"}
diffs = []
for L1, L2 in zip(b.layers, s.layers):
    for k in sorted(set(L1.params) | set(L2.params)):
        if L1.params.get(k, "<none>") != L2.params.get(k, "<none>"):
            diffs.append((L1.role, k, L1.params.get(k), L2.params.get(k)))
    for k, a, c in (("r_bot", L1.r_bot, L2.r_bot), ("r_top", L1.r_top, L2.r_top)):
        if a != c:
            diffs.append((L1.role, k, a, c))
for tag, x, y in (("opt", b.opt, s.opt), ("body", b.body, s.body)):
    for k in sorted(set(x) | set(y)):
        if x.get(k, "<none>") != y.get(k, "<none>"):
            diffs.append((tag, k, x.get(k), y.get(k)))
check("A1-화성 — same layers", [x.role for x in b.layers] == [x.role for x in s.layers],
      str([x.role for x in b.layers]))
unexplained = [d for d in diffs if (d[0], d[1]) not in EXPECTED]
for d in diffs:
    print(f"      differs: {d[0]}.{d[1]} — body_stack {d[2]!r} · samuel_stack {d[3]!r} — "
          f"{EXPECTED.get((d[0], d[1]), 'UNEXPLAINED')}")
check("A1-화성 — every difference is a body declaration or a structure derivation", not unexplained,
      f"{len(diffs)} differ, {len(unexplained)} unexplained")
check("A1-화성 — gravity from the same structure", b.g == s.g)

# ── A1-화성-비트 — overwrite the differences with the plate's values
for L1, L2 in zip(b.layers, s.layers):
    for k in ("rho", "t0"):
        if k in L2.params:
            L1.params[k] = L2.params[k]
    L1.r_bot, L1.r_top = L2.r_bot, L2.r_top
b.r_p = s.r_p
b.body.update(age_gyr=s.body["age_gyr"], t_surface=s.body["t_surface"])
check("A1-화성-비트 — one evaluation bit-identical to samuel_stack",
      ts.state_terms(b, *STATE, -0.02) == ts.state_terms(s, *STATE, -0.02))
b2 = bs.body_stack(MARS, profile=prof)
s2 = ts.samuel_stack(lam=b2.lam, profile=prof, g=prof.gravity(prof.radius_m), model="no_bml", p_m_mode="top",
                     source_volume=True, source_lid_heat=True, stefan_mode="total", crust_recycling=True, lid_base_flux="cells",
                     r_c=prof.core_radius_m)
for L1, L2 in zip(b2.layers, s2.layers):
    for k in ("rho", "t0"):
        if k in L2.params:
            L1.params[k] = L2.params[k]
    L1.r_bot, L1.r_top = L2.r_bot, L2.r_top
b2.r_p = s2.r_p
b2.body.update(age_gyr=s2.body["age_gyr"], t_surface=s2.body["t_surface"])
ra, rb = ts.run(b2, 10.0), ts.run(s2, 10.0)
print(f"  [C145 접힘 사건] A1-화성-비트: body_stack {b2.fold_events} · samuel_stack {s2.fold_events}")
key = lambda out: (out.get("refused"), [(r["t"], r["t_c"], r["t_m"], r["d_l"], r["d_cr"]) for r in out["rows"]])
to_age = lambda out, age: out.get("refused") is None and len(out["rows"]) > 1 and abs(out["rows"][-1]["t"] - age) < 1e-9   # noqa: E731
check("A1-화성-비트 — full run bit-identical to samuel_stack, and both reach the age", key(ra) == key(rb)      # board 2-83: two
      and all(to_age(o, s2.body["age_gyr"]) for o in (ra, rb)), f"{len(ra['rows'])} rows · refused {ra.get('refused')} · {rb.get('refused')}")  # equal refusals passed

# ── A1-거절
doc = yaml.safe_load(MARS.read_text(encoding="utf-8"))


def refused_with(mutate, needle: str, lam=None) -> tuple[bool, str]:
    d = copy.deepcopy(doc)
    mutate(d["inputs"])
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
        yaml.safe_dump(d, f, allow_unicode=True)
        path = Path(f.name)
    try:
        bs.body_stack(path, profile=prof, crust_lambda=lam)
        return False, "built"
    except bs.Refused as e:
        return needle in str(e), str(e)
    finally:
        path.unlink()


n_ok = 0
for group, keys in bs.FIELDS.items():
    for k in keys:
        ok, msg = refused_with(lambda i, g=group, k=k: i["thermal_evolution"][g].pop(k), f"thermal_evolution.{group}.{k}")
        n_ok += ok
        if not ok:
            print(f"      not refused by name: {group}.{k} — {msg}")
total = sum(len(v) for v in bs.FIELDS.values())
check(f"A1-거절 — each required field removed is refused by its name", n_ok == total, f"{n_ok}/{total}")
ok, msg = refused_with(lambda i: i["thermal_evolution"]["crust"].pop("enrichment"), "crust.enrichment")
check("A1-거절 — Λ missing and no crust_lambda: refused by name", ok, msg)
ok, _ = refused_with(lambda i: i["thermal_evolution"]["crust"].pop("enrichment"), "", lam=10.0)
check("A1-거절 — Λ missing but crust_lambda given: builds", not ok)
ok, msg = refused_with(lambda i: i["thermal_evolution"]["mantle"]["k"].update(grade="calibrated"), "mantle.k.grade")
check("A1-거절 — a result-only grade in an input field is refused", ok, msg)
ok, msg = refused_with(lambda i: i["thermal_evolution"]["mantle"]["k"].pop("counter_evidence_searched"),
                       "counter_evidence_searched")
check("A1-거절 — a missing counter_evidence_searched is refused", ok, msg)
ok, msg = refused_with(lambda i: i["thermal_evolution"]["mantle"]["eta0"].update(value="6.0e21"),
                       "thermal_evolution.mantle.eta0.value' 의 값 '6.0e21' 이(가) 수가 아니다")
check("A1-거절 — a value YAML read as text is refused", ok, msg)
try:
    bs.read(EARTH)
    check("A1-거절 — the shipped Earth (mobile) is refused by name", False, "built")
except bs.Refused as e:
    check("A1-거절 — the shipped Earth (mobile) is refused by name", bs.MOBILE_REFUSAL in str(e), str(e))
lam_override = bs.body_stack(MARS, profile=prof, crust_lambda=5.0).lam
check("A1-거절 — crust_lambda overrides the body file's Λ", lam_override == 5.0 and b.lam == 11.7,
      f"file {b.lam} · override {lam_override}")

# ── A1-역전 — a start with the core colder than the mantle's base reaches its age (board 2-86), and with eq. 17 alone is refused
#    by name (board 2-83, note 1).
#    The start is the test's own, written over the file's, and no shell of it is molten (board 2-85).
sm.DEFAULT_USES.clear()
CROSSING = "T_c − T_b changed sign between t = "


def cold_core_earth(form: str):
    x = bs.body_stack(FAKE_EARTH, profile=fake_prof)
    x.core.params["t0"], x.mantle.params["t0"], x.opt["rules"] = 3300.0, 2150.0, form
    ts.refuse_molten_start(x, 2150.0, ts.D_L_0_M)
    return x


def visits(o) -> list:
    """The rule taken at each hand-over, in order, from the run's record (board 2-86)."""
    return [h["to"] for h in (o.get("core_colder_span") or {"handovers": []})["handovers"]]


try:
    fake_prof = sst.mars_profile(FAKE_EARTH)
    e = cold_core_earth("printed")
    out = ts.run(e, 10.0)
except Exception as err:                                     # refused while read or built, or a crash: no state was accepted
    check("A1-역전 — the test-only stagnant Earth is read, built and started", False, f"{type(err).__name__}: {err}")
else:
    print(f"  [C145 접힘 사건] A1-역전: {len(e.fold_events)} — {e.fold_events}")
    rows, why = out["rows"], out.get("refused")
    ran = len(rows) >= 2 and all(math.isfinite(v) for r in rows for v in r.values() if isinstance(v, (int, float)))
    check("A1-역전 — the test-only stagnant Earth is read, built and started", ran, f"{len(rows)} accepted states, all finite")
    check("A1-역전 — control: eq. 17 alone ends by the named refusal of the T_c − T_b crossing, nothing else", ran and (why or "").startswith(CROSSING),
          f"end {rows[-1]['t'] if rows else None} Gyr of {e.body['age_gyr']} · {why or 'reached its age'}")
    check("2-85 — a core start written over the derived one is not called derived", bool(e.body.get("core_start_note"))
          and "core_start_note" in out and out["core_start_note"] is None, str(out.get("core_start_note", "no such field")))
    e = cold_core_earth("engine")
    out = ts.run(e, 50.0)
    span, end = out.get("core_colder_span") or {}, out["rows"][-1]
    # the lid swings by up to 23 km a step there and moves the adiabat by a few K (board 2-101), so the layer may come back once
    check("2-86 — with the still layer solved it reaches its age, starts in the layer and ends on eq. 17",
          to_age(out, e.body["age_gyr"]) and visits(out)[:1] == ["still layer"] and visits(out)[-1:] == ["eq. 17"] and len(visits(out)) <= 4,
          f"{out.get('refused')} · {[(round(h['t_gyr'], 4), h['to']) for h in span.get('handovers', [])]} · T_c {end['t_c']:.2f} T_m {end['t_m']:.2f}")
    check("2-86 — its answer says what the rule was compared with, and this body's size", "3400 and 1700 km" in span.get("source", "")
          and f"{e.r_p / 1e3:.0f} and {e.r_c / 1e3:.0f} km" in span.get("source", ""), span.get("source", "")[:60])
    check("A1-역전 — no samuel_model default used", ran and sm.DEFAULT_USES == {}, str(sm.DEFAULT_USES))

# ── 2-85 — the engine's own start temperatures
SHARED = ("core_initial_temperature", "mantle_initial_potential_temperature")
OWN_M, OWN_C = "thermal_evolution.mantle.initial_temperature_top", "thermal_evolution.core.initial_temperature_top"
fake_doc = yaml.safe_load(FAKE_EARTH.read_text(encoding="utf-8"))


def built(d, mutate, p):
    """(what `read` gives, the stack) of a changed copy of the file `d`."""
    d = copy.deepcopy(d)
    mutate(d["inputs"])
    with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as f:
        yaml.safe_dump(d, f, allow_unicode=True)
        path = Path(f.name)
    try:
        return bs.read(path), bs.body_stack(path, profile=p)
    finally:
        path.unlink()


def slots(st) -> tuple:
    return [(x.role, x.kind, x.r_bot, x.r_top, x.params) for x in st.layers], st.opt, st.body, st.g


def block(v) -> dict:
    return {"value": v, "grade": "authored", "source": "test_body_stack", "counter_evidence_searched": "none: a test's value"}


for name, d, p in (("mars", doc, prof), ("made-up Earth", fake_doc, fake_prof)):
    was, st0 = built(d, lambda i: None, p)
    for label, mutate in (("changed", lambda i: i.update({k: 1234.5 for k in SHARED})),
                          ("removed", lambda i: [i.pop(k) for k in SHARED])):
        now, st1 = built(d, mutate, p)
        check(f"2-85 C1 — {name}: the older history's two starts {label}: nothing the engine reads moves",
              now == was and slots(st1) == slots(st0))
    _, st1 = built(d, lambda i: (i["thermal_evolution"]["mantle"].update(initial_temperature_top=block(1777.0)),
                                 i["thermal_evolution"]["core"].update(initial_temperature_top=block(2222.0))), p)
    check(f"2-85 C1 — {name}: the engine's own two starts reach the stack",
          (st1.mantle.params["t0"], st1.core.params["t0"]) == (1777.0, 2222.0) and "core_start_note" not in st1.body)
    try:
        built(d, lambda i: i["thermal_evolution"]["mantle"].pop("initial_temperature_top"), p)
        msg = "built"
    except bs.Refused as err:
        msg = str(err)
    check(f"2-85 C2 — {name}: no mantle start: refused by its full path, the older history's two still there",
          f"`{OWN_M}` is not declared" in msg and all(k in d["inputs"] for k in SHARED), msg)
    _, st1 = built(d, lambda i: i["thermal_evolution"]["core"].pop("initial_temperature_top", None), p)
    curve, p_cmb, note = sm.melt_curves(st1.body["curves"]), p.pressure(p.core_radius_m) / 1e9, st1.body.get("core_start_note") or {}
    check(f"2-85 C2 — {name}: no core start: the mantle's solidus at the core-mantle boundary, with its note",
          st1.core.params["t0"] == curve.sol(p_cmb) == note.get("value") and note.get("liquidus_end") == curve.liq(p_cmb)
          and note.get("grade") == "derived" and note.get("pressure_gpa") == p_cmb and "solidus" in note.get("rule", ""), str(note))


def first_step(mod, st) -> dict:
    """`mod.run` stopped after its second accepted state."""
    orig, seen = mod.state_terms, set()

    def f(*a, mode="stage", **kw):
        if mode == "accept":
            seen.add(a[5])                                       # its time: a hand-over evaluates one state more than once (board 2-86)
        if len(seen) > 2:
            raise sm.Refused("planted stop")
        return orig(*a, mode=mode, **kw)
    mod.state_terms = f
    try:
        return mod.run(st, 5.0)
    finally:
        mod.state_terms = orig


def nearest_start(p_file, p) -> float:
    """The mantle start at which the start's adiabat first touches the liquidus: T(x) is t_m times a fixed factor of the shell."""
    st = bs.body_stack(p_file, profile=p)
    n, top, bot = st.opt["melt_shells"], st.r_p - ts.D_L_0_M, st.r_base
    rise, liq = st.mantle.params["alpha"] * st.g / st.mantle.params["cp"] * (top - bot), sm.melt_curves(st.body["curves"]).liq
    return min(liq(st.melt_p(bot + (k + 0.5) / n * (top - bot)) / 1e9) / (1.0 + rise * (1.0 - (k + 0.5) / n)) for k in range(n))


for name, path, p, old in (("mars", MARS, prof, (4800.0, 4021.0)), ("made-up Earth", FAKE_EARTH, fake_prof, (4800.0, 3040.0))):
    touch = nearest_start(path, p)
    for mod in (ts, ta):
        for label, (t_c, t_m), molten in (("the old start", old, True), ("1 K above the touching start", (touch + 400.0, touch + 1.0), True),
                                          ("1 K below it", (touch + 400.0, touch - 1.0), False)):
            st = bs.body_stack(path, profile=p)
            st.core.params["t0"], st.mantle.params["t0"] = t_c, t_m
            o = first_step(mod, st)
            why = str(o.get("refused"))
            good = (why.startswith("molten start: at ") and o["rows"] == [] and o["n_steps"] == 0
                    and o["refused_at_gyr"] == st.body["t_initial_gyr"]) if molten else \
                (why == "planted stop" and len(o["rows"]) == 2)
            check(f"2-85 C3 — {name}, {mod.__name__}: {label}: {'refused at step zero' if molten else 'runs its first step'}", good,
                  f"T_m {t_m:.1f} K · {len(o['rows'])} rows · {why[:200]}")
real = ts.refuse_molten_start
ts.refuse_molten_start = lambda *a: None
try:
    st = bs.body_stack(MARS, profile=prof)
    st.core.params["t0"], st.mantle.params["t0"] = 4800.0, 4021.0
    o = first_step(ts, st)
finally:
    ts.refuse_molten_start = real
check("2-85 C3 — control: without the check the molten start is taken", len(o["rows"]) >= 1 and "molten start" not in str(o.get("refused")),
      f"{len(o['rows'])} rows · {o.get('refused')}")
for name, path, p in (("mars", MARS, prof), ("made-up Earth", FAKE_EARTH, fake_prof)):
    st = bs.body_stack(path, profile=p)
    o = ts.run(st, 50.0)
    last = o["rows"][-1] if o["rows"] else {}
    check(f"2-85 C4 — {name}: the file as it stands runs to its age", to_age(o, st.body["age_gyr"]),
          f"{len(o['rows'])} rows · T_c {last.get('t_c')} · T_m {last.get('t_m')} · refused {o.get('refused')}")
    check(f"2-86 — {name}: the still layer is entered and left {'once' if name == 'mars' else 'never'}",
          visits(o) == (["still layer", "eq. 17"] if name == "mars" else []), str(visits(o)))
    check(f"2-85 C4 — {name}: the result carries the core's derived start, or none", o.get("core_start_note") == st.body.get("core_start_note"),
          str(o.get("core_start_note")))

print(f"\n  test_body_stack — {'모두 통과' if fails == 0 else f'실패 {fails}'}")
sys.exit(1 if fails else 0)
