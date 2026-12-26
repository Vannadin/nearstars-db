# 놀이터 v2 천체 만들기 — 미리 정한 천체를 불러와 화면의 편집(층·조성·닫힘·표면·계산 선택)을 바깥에서 덧씌운다 (solver/ 는 한 줄도 안 고침)
"""A solve spec is {"preset": name, "quick": {...}, "layers": [...], "body": {...}, "options": {...}}.

- The preset gives a Body exactly as the solver's own loaders give it (earth.yaml / pandora.yaml / dante_fixture.yaml
  via from_v1; the water body as solver.validate reads the document _water writes).
- "quick" holds the front-page fields (mass, T, core / ocean fraction, lid); they act on the preset first.
- "layers" (optional) is the full layer list from the editor. A row with "from": <preset layer id> keeps that layer
  object and replaces only the fields whose value differs from it, so an untouched row is the preset's own object
  (its Declared provenance included). A row with "from": null is a new layer built here, grade "declared".
- "body" edits closure, radius, surface P / T and boundary jumps; "options" edits the allowed solver Options.
Anything the solver does not accept is not checked here: the solver refuses it, and the page shows the refusal.
Mars and Venus are loaded on the records route (from_v1 silicate_records=True), as they ship. With the option silicate_records
off the solver refuses them (rule crust_x0_route), and the page does not offer that choice for them.
"""
from __future__ import annotations

import dataclasses

M_EARTH = 5.972e24
PLAY_SOURCE = "playground v2 (owner edit)"

QUICK = {
    "mass_earth": {"label": "질량", "unit": "M⊕", "min": 0.01, "max": 5.0, "step": 0.01},
    "t_pot": {"label": "맨틀 포텐셜 온도", "unit": "K", "min": 1300, "max": 2200, "step": 10},
    "t_top": {"label": "바다 표면 온도", "unit": "K", "min": 250, "max": 700, "step": 5},
    "core_mf": {"label": "핵 질량 비", "unit": "", "min": 0.05, "max": 0.7, "step": 0.005},
    "f_ocean": {"label": "바다 질량 비", "unit": "", "min": 0.01, "max": 0.6, "step": 0.01},
    "lid": {"label": "전도 뚜껑(암석권+지각)", "unit": "", "choices": [[1, "켬"], [0, "끔"]]},
}

PRESETS = {
    "earth": {"label": "지구형 암석 천체 (earth.yaml)", "slow": "1분 안팎",
              "quick": {"mass_earth": 1.0, "t_pot": 1600.0, "core_mf": 0.325, "lid": 1}},
    "mars": {"label": "화성 (mars.yaml)", "slow": "1분 안팎", "records_only": True,
             "quick": {"mass_earth": None, "t_pot": 1600.0}},
    "venus": {"label": "금성 (venus.yaml)", "slow": "1분 안팎", "records_only": True,
              "quick": {"mass_earth": None, "t_pot": 1600.0, "core_mf": None}},
    "water": {"label": "물 천체 (지구 핵·맨틀 + 바다)", "slow": "30 % 바다는 3분 안팎",
              "quick": {"mass_earth": 1.0, "f_ocean": 0.3, "t_top": 300.0, "t_pot": 1600.0, "lid": 1}},
    "pandora": {"label": "판도라 (pandora.yaml, 핵 + 맨틀)", "slow": "1분 안쪽",
                "quick": {"mass_earth": None, "t_pot": 1600.0, "core_mf": 0.325}},
    "dante": {"label": "단테 (dante_fixture.yaml, 다공성 암석 한 층)", "slow": "수 초",
              "quick": {"mass_earth": None}},
}

# 계산 선택: 놀이터가 바꾸게 하는 것만. choices 의 첫 항목이 화면의 기본값. 허용오차·반복 횟수는 엔진의 등록 상수라 내놓지 않음.
OPTIONS = {
    "silicate_records": {"label": "새 암석 읽기 (규산염 표 기록)", "choices": [[True, "켬 (기본)"], [False, "끔 (빠른 옛 읽기)"]],
                         "note": "새 암석 읽기를 끄면 몇 초 만에 풀리지만 값이 다름. 화성·금성은 새 읽기로만 풂"},
    "materials": {"label": "물질 출처", "choices": [["registry", "기록 우선"], ["legacy", "옛 물질(비교용)"]]},
    "sensitivity_dt": {"label": "민감도 추가 풀이 (K, 0 = 끔)", "unit": "K", "min": 0, "max": 50, "step": 1},
    "fixed_dr": {"label": "고정 격자 간격 (m, 0 = 적응 걸음)", "unit": "m", "min": 0, "max": 100000, "step": 1000},
}

CLOSURE_NAMES = {"density_factor": "맨틀 밀도 배율", "S": "핵 황(S) 함량", "initial_porosity": "초기 다공도"}


_REG = None


def registry():
    """The solver's records, loaded once for the page's vocabulary and prechecks (a load takes seconds). A solve runs in its own
    child and loads its own."""
    global _REG
    if _REG is None:
        from solver import material_registry as mr
        _REG = mr.load()
    return _REG


def vocab():
    """Choices the page offers, read from the solver's own tables (nothing typed here)."""
    from solver import body as b, legacy_materials as lm, material_registry as mr, solve as sv
    reg = registry()
    records = {k: {"label": v.get("label"), "role_hint": v.get("role_hint"), "system": v.get("system"),
                   "requires_switch": v.get("requires_switch")} for k, v in reg.records.items()}
    legacy = sorted(k for k in lm.interior.MATERIALS if k not in lm.NOT_PORTED and k not in records)
    return {
        "roles": list(b.ROLES["roles"]), "extent_kinds": list(b.EXTENT_KINDS), "thermal_kinds": list(b.THERMAL_KINDS),
        "closure_kinds": list(b.CLOSURE_KINDS), "p_s_sources": list(b.P_S_SOURCES),
        "closure_names": CLOSURE_NAMES, "records": records, "legacy": legacy + ["silicate_decl"],
        "density_factor_materials": list(sv.DENSITY_FACTOR_MATERIALS),
    }


# ── presets ───────────────────────────────────────────────────────────────
def _v1(name, records=False):
    from solver import from_v1
    body, _aside = from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=records)
    return body


def _water(q):
    """A water world as a body document, read by the solver's own validate: Earth's core and mantle with an ocean on top,
    the mantle on its own potential temperature (no hand-written temperature step), so it gets the automatic lid."""
    from solver import body as b, validate as vd
    f, t_top = _num(q.get("f_ocean"), 0.3), _num(q.get("t_top"), 300.0)
    doc = {"name": f"wet{f}", "kind": "planet",
           "inputs": {"mass_earth": _num(q.get("mass_earth"), 1.0), "potential_temperature": t_top,
                      "surface_temperature_k": t_top},
           "layers": [{"id": "core", "role": "core", "material": "fe_prem", "extent": {"mass_fraction": 0.325 * (1.0 - f)}},
                      {"id": "mantle", "role": "mantle", "material": "silicate",
                       "params": {"potential_temperature": _num(q.get("t_pot"), 1600.0)}},
                      {"id": "ocean", "role": "ocean", "material": "h2o", "extent": {"mass_fraction": f}}],
           "closure": {"kind": "R"}}
    if q.get("lid") not in (None, "") and not int(q["lid"]):
        doc["lithosphere"] = {"source": "none"}
    got = vd.validate(doc, "playground", vd.production_materials(vd.PRODUCTION))
    if not isinstance(got, b.Body):
        raise ValueError(f"{got.id}: {got.text}")
    return got


def _num(v, default):
    if v is None or v == "":
        return default
    return float(v)


def preset(name: str, q: dict):
    """The preset Body with the quick fields applied (a quick field left empty keeps the preset's value)."""
    from solver import body as b
    if name == "water":
        return _water(q)
    if name == "earth":
        body = _v1("earth")
    elif name == "pandora":
        body = _v1("pandora")
    elif name == "dante":
        body = _v1("dante_fixture")
    elif name in ("mars", "venus"):
        body = _v1(name, records=True)
    else:
        raise ValueError(f"preset {name!r} is not offered")
    lay = []
    for l in body.layers:
        if l.role == "core" and q.get("core_mf") not in (None, "") \
                and l.extent is not None and l.extent.kind == "mass_fraction" \
                and float(q["core_mf"]) != l.extent.value:
            l = dataclasses.replace(l, extent=b.Extent("mass_fraction", float(q["core_mf"])))
        if l.thermal == "conductive" and q.get("lid") not in (None, "") and not int(q["lid"]):
            continue
        lay.append(l)
    surface = body.surface
    if q.get("t_pot") not in (None, ""):
        surface = dataclasses.replace(surface, t_pot=float(q["t_pot"]))
    if q.get("mass_earth") not in (None, ""):
        surface = dataclasses.replace(surface, m=float(q["mass_earth"]) * M_EARTH)
    return dataclasses.replace(body, layers=tuple(lay), surface=surface)


# ── body ↔ page ───────────────────────────────────────────────────────────
def _val(d):
    return getattr(d, "value", d)


def _plain(x):
    from solver.from_v1 import thaw
    return thaw(x)


def describe(body) -> dict:
    """What the editor shows: the values the solver reads, per layer and for the body."""
    rows = []
    for l in body.layers:
        rows.append({"from": l.id, "id": l.id, "role": l.role, "material": l.material,
                     "extent_kind": l.extent.kind if l.extent else None,
                     "extent_value": l.extent.value if l.extent else None,
                     "extent_ref": l.extent.ref if l.extent else None,
                     "thermal": l.thermal, "t_declared": l.t_declared, "system": l.system,
                     "composition": _plain(_val(l.composition)) if l.composition is not None else None,
                     "params": {k: _plain(_val(v)) for k, v in l.params.items()}})
    s, c = body.surface, body.closure
    return {"layers": rows, "body": {
        "mass_earth": s.m / M_EARTH, "p_s": s.p_s, "p_s_source": s.p_s_source, "t_s": s.t_s, "t_pot": s.t_pot,
        "closure_kind": c.kind, "closure_lo": c.lo, "closure_hi": c.hi, "closure_layer": c.layer,
        "closure_name": c.name, "radius": _val(body.radius) if body.radius is not None else None,
        "jumps": {k: _val(v) for k, v in body.jumps.items()},
        "boundaries": [x.name for x in body.boundaries]}}


def _same(a, b):
    return _plain(a) == _plain(b)


def _decl(orig, value):
    """A changed declaration: the original's provenance with the new value, or a new «declared» one."""
    from solver import body as b
    if orig is not None and hasattr(orig, "value"):
        return dataclasses.replace(orig, value=value, grade="declared", source=PLAY_SOURCE)
    return b.Declared(value=value, grade="declared", source=PLAY_SOURCE)


def _layer(row, orig):
    from solver import body as b
    if row.get("extent_kind") in (None, "", "rest"):
        want_ext = None
    elif row["extent_kind"] == "derived_thickness":            # 자동 뚜껑: 두께는 결과라 숫자가 없음. 원래 층이면 그 근거를 그대로
        if not (row.get("role") == "lid" and row.get("thermal") == "conductive"):
            raise ValueError(f"층 '{row.get('id')}': derived_thickness 는 전도(conductive) 뚜껑(lid) 층에만 쓸 수 있음 (놀이터 검사)")
        old = orig.extent if orig is not None else None
        want_ext = old if old is not None and old.kind == "derived_thickness" else \
            b.Extent("derived_thickness", derived=b.DerivedLid("age_law"))
    else:
        want_ext = b.Extent(row["extent_kind"], None if row.get("extent_value") in (None, "") else float(row["extent_value"]),
                            row.get("extent_ref") or None)
    if orig is None:
        comp = row.get("composition")
        return b.Layer(id=row["id"], role=row["role"], material=row["material"], extent=want_ext,
                       thermal=row.get("thermal") or "adiabatic",
                       t_declared=None if row.get("t_declared") in (None, "") else float(row["t_declared"]),
                       system=row.get("system") or None,
                       composition=None if not comp else _decl(None, comp),
                       params={k: _decl(None, v) for k, v in (row.get("params") or {}).items()})
    ch = {}
    for k in ("id", "role", "material", "thermal", "system"):
        if row.get(k, getattr(orig, k)) != getattr(orig, k):
            ch[k] = row[k] or None if k == "system" else row[k]
    old_ext = (orig.extent.kind, orig.extent.value, orig.extent.ref) if orig.extent else None
    new_ext = (want_ext.kind, want_ext.value, want_ext.ref) if want_ext else None
    if old_ext != new_ext:
        ch["extent"] = want_ext
    td = None if row.get("t_declared") in (None, "") else float(row["t_declared"])
    if td != orig.t_declared:
        ch["t_declared"] = td
    comp = row.get("composition") or None
    if not _same(comp, _val(orig.composition) if orig.composition is not None else None):
        ch["composition"] = None if comp is None else _decl(orig.composition, comp)
    params = row.get("params") or {}
    old = {k: _val(v) for k, v in orig.params.items()}
    if not _same(params, old):
        ch["params"] = {k: (orig.params[k] if k in orig.params and _same(v, old[k]) else _decl(orig.params.get(k), v))
                        for k, v in params.items()}
    return dataclasses.replace(orig, **ch) if ch else orig


def _f(v):
    return None if v in (None, "") else float(v)


LID_OFF = "the lid was switched off or removed in the playground"      # the reason the Answer's lithosphere note gives


def _own_t_pot_check(body):
    """validate's own rule for a layer with its own potential temperature, on the edited body. The page edits a Body after
    validate ran, and the solve does not repeat the rule: a step typed above such a layer would be ignored in silence."""
    from solver import body as b, validate as vd
    for j, bd in enumerate(b.derive_boundaries(body.layers)):      # validate's rule skips a layer under its own lid; the solve ignores the step there too
        k = next((k for k in (bd.name, bd.interface) if k in body.jumps), None)
        if k and "potential_temperature" in body.layers[j].params:
            raise ValueError(f"층 '{body.layers[j].id}' 은(는) 자기 포텐셜 온도로 시작하므로 그 위 경계의 온도 차이({k})는 쓰이지 않음. "
                             "둘 중 하나만 적어야 함 (놀이터 검사)")
    got = {} if body.surface.t_pot is None else {"potential_temperature": body.surface.t_pot}
    try:
        vd._own_t_pot_rules(body.layers, body.jumps, got, body.name)
    except vd._Refuse as e:
        raise ValueError("자기 포텐셜 온도(potential_temperature)를 가진 층은 바로 위 경계에 온도 차이를 함께 적을 수 없고, "
                         f"그 위의 전도 뚜껑은 같은 온도를 적어야 함. solver 원문: {e.refusal.text}") from e


def build(spec: dict):
    """(Body | Refusal, Options) from a spec. Raises ValueError on a body the solver's own types reject (shown as such).
    A «bulk» spec goes through solver.validate (its Refusal is returned as the outcome, verbatim)."""
    from solver import body as b, context
    if spec.get("mode") == "bulk":
        # 전체 조성에서 나온 맨틀은 새 암석 읽기 없이는 solver 가 거절함 (solve.py: input.bulk_needs_silicate_records)
        opts = dataclasses.replace(context.Options(), silicate_records=True)
        o = {k: v for k, v in (spec.get("options") or {}).items() if k in OPTIONS and v not in (None, "")}
        o = {k: (float(v) if k in ("sensitivity_dt", "fixed_dr") else v) for k, v in o.items()}
        o = {k: v for k, v in o.items() if getattr(opts, k) != v}
        body = bulk_body(spec["bulk"])
        from solver import result as _r
        if (spec.get("bulk") or {}).get("mantle_default_bse") and not isinstance(body, _r.Refusal):
            # 사용자가 고른 경우만: 맨틀을 조성 없는 «silicate» 로 바꿈 → solver 가 default_bse 표로 보냄 (solve.SILICATE_ROUTES).
            # 그 표의 조성으로 푸는 것이지 사용자의 조성이 아님 (화면에 그렇게 표시)
            body = dataclasses.replace(body, layers=tuple(
                dataclasses.replace(l, material="silicate", composition=None, system=None)
                if l.material == "silicate_decl" else l for l in body.layers))
        return body, (dataclasses.replace(opts, **o) if o else opts)
    body = preset(spec["preset"], spec.get("quick", {}))
    if spec.get("layers") is not None:
        orig = {l.id: l for l in body.layers}
        body = dataclasses.replace(body, layers=tuple(_layer(r, orig.get(r.get("from"))) for r in spec["layers"]))
    e = spec.get("body") or {}
    s = body.surface
    sch = {}
    if "p_s_source" in e and e["p_s_source"] != s.p_s_source:
        sch["p_s_source"] = e["p_s_source"]
    for k in ("p_s", "t_s"):
        if k in e and _f(e[k]) != getattr(s, k):
            sch[k] = _f(e[k])
    if sch.get("p_s") is not None and "p_s_source" not in sch:
        sch["p_s_source"] = "declared"
    if sch:
        body = dataclasses.replace(body, surface=dataclasses.replace(s, **sch))
    c = body.closure
    want = (e.get("closure_kind", c.kind), _f(e.get("closure_lo", c.lo)), _f(e.get("closure_hi", c.hi)),
            e.get("closure_layer", c.layer) or None, e.get("closure_name", c.name) or None)
    if want != (c.kind, c.lo, c.hi, c.layer, c.name):
        body = dataclasses.replace(body, closure=b.Closure(*want))
    if "radius" in e and _f(e["radius"]) != (_val(body.radius) if body.radius is not None else None):
        r = _f(e["radius"])
        body = dataclasses.replace(body, radius=None if r is None else _decl(body.radius, r))
    if "jumps" in e:
        jumps = {k: float(v) for k, v in (e["jumps"] or {}).items() if v not in (None, "")}
        if jumps != {k: _val(v) for k, v in body.jumps.items()}:
            body = dataclasses.replace(body, jumps={k: (body.jumps[k] if k in body.jumps and _val(body.jumps[k]) == v
                                                        else v) for k, v in jumps.items()})
    if body.no_lid is None and not any(l.thermal == "conductive" for l in body.layers):
        body = dataclasses.replace(body, no_lid=LID_OFF)
    _own_t_pot_check(body)
    opts = context.Options()
    o = {k: v for k, v in (spec.get("options") or {}).items() if k in OPTIONS and v not in (None, "")}
    o = {k: (float(v) if k in ("sensitivity_dt", "fixed_dr") else v) for k, v in o.items()}
    o = {k: v for k, v in o.items() if getattr(opts, k) != v}
    if o:
        opts = dataclasses.replace(opts, **o)
    return body, opts


# ── 전체 조성 → 층: solver 자신의 경로 (validate 의 bulk: 블록 → partition.partition) ──────────────────────
# 놀이터는 문서만 만들고 나누기는 하지 않는다. 층·핵 비·맨틀 산화물은 전부 solver 가 정한다.
BULK_STARTS = {
    "earth_wang": "지구 (Wang+ 2018 Table 1 전체 조성, solver 시험 픽스처)",
    "mars_khan": "화성형 조성 (Khan+ 2022 왕복, solver 시험 픽스처) — 화성 본체가 아님",
}
OWNER_TRIO = {"grade": "authored", "source": "playground v2 (owner input)",
              "counter_evidence_searched": "none: owner play input"}
BULK_MISSING = [
    ["얼음 층", "H2O 는 전부 맨 위 바다 층 하나가 됨 (맨틀에 녹아드는 물은 없음)"],
    ["기체 외피", "전체 조성 경로에 외피가 없음"],
    ["프리셋 iron · silicate · water · gas_giant", "presets.yaml 에 이름만 있고 층으로 펼쳐지지 않음 (거절)"],
    ["반지름으로 «핵이냐 얼음이냐» 고르기 (옛 infer_composition)", "새 경로는 반지름이 측정값이면 핵 질량만 찾음"],
]


def bulk_start(name):
    """Starting element mass fractions and params, read from the solver's own test fixtures (labelled as such)."""
    from solver.tests import test_bulk_validate as tb, test_partition as tp
    if name == "earth_wang":
        b, _ = tp.wang_bulk()
        el = {k: (v["value"] if isinstance(v, dict) else v) for k, v in b["elements"].items()}
        return {"elements": el, "params": {}, "trio": dict(tb.E_TRIO, source=b["source"]), "mass_earth": 1.0}
    if name == "mars_khan":
        d = tb.mars_doc()
        return {"elements": d["bulk"]["elements"], "params": d["bulk"]["params"],
                "trio": dict(tb.E_TRIO, source=d["bulk"]["source"]), "mass_earth": 0.107}
    raise ValueError(f"unknown start {name!r}")


def bulk_doc(spec):
    """The raw body document the solver's validate reads (bulk: (E) form). Untouched starting values keep their own
    provenance (the fixture's trio, sigma included for Wang); any edit makes the whole block grade «authored»."""
    st = bulk_start(spec["start"])
    el = {k: float(v) for k, v in (spec.get("elements") or st["elements"]).items() if v not in (None, "")}
    params = {k: v for k, v in (spec.get("params") if spec.get("params") is not None else st["params"]).items()
              if v not in (None, "", {})}
    untouched = el == {k: float(v) for k, v in st["elements"].items()} and params == st["params"]
    if untouched and spec["start"] == "earth_wang":
        from solver.tests import test_partition as tp
        el = tp.wang_bulk()[0]["elements"]                     # the fixture as the test feeds it (± as sigma)
    bulk = {"elements": el, **(st["trio"] if untouched else {"source_kind": "measured", **OWNER_TRIO})}
    if params:
        bulk["params"] = params
    if spec.get("lithosphere_thickness_km") not in (None, ""):
        bulk["lithosphere_thickness_km"] = float(spec["lithosphere_thickness_km"])
    inputs = {"mass_earth": float(spec.get("mass_earth") or st["mass_earth"])}
    for k in ("potential_temperature", "surface_temperature_k"):
        if spec.get(k) not in (None, ""):
            inputs[k] = float(spec[k])
    if spec.get("radius_km") not in (None, ""):
        inputs["radius_earth"] = {"value": float(spec["radius_km"]) / 6371.0, "grade": "measured",
                                  "source": "playground v2 (owner input): radius in km / 6371 km",
                                  "counter_evidence_searched": "none: owner play input"}
    return {"name": "playground_bulk", "kind": "planet", "inputs": inputs, "bulk": bulk}


def bulk_body(spec):
    """Body or Refusal, exactly as solver.validate.validate returns it."""
    from solver import validate as vd
    return vd.validate(bulk_doc(spec))


def bulk_preview(spec):
    """The solver's own partition plan and the validated body's layers, for the page (no solve)."""
    from solver import partition as pt, result
    from solver.from_v1 import thaw
    doc = bulk_doc(spec)
    b = doc["bulk"]
    plan = pt.partition({k: b[k] for k in ("elements", "source_kind", "grade", "source", "counter_evidence_searched")},
                        dict(b.get("params", {})), "<bulk>")
    out = {"doc": doc}
    if isinstance(plan, result.Refusal):
        out["plan_refusal"] = result.plain(plan)
    else:
        out["plan"] = {"core_mass_fraction": plan.core_mass_fraction, "layers": thaw(plan.layers),
                       "ledger": thaw(plan.ledger), "disclosures": thaw(plan.disclosures),
                       "o_check": thaw(plan.o_check), "volatile": thaw(plan.volatile), "residual": plan.residual}
    body = vd_validate(doc)
    if isinstance(body, result.Refusal):
        out["body_refusal"] = result.plain(body)
    else:
        out["body"] = describe(body)
        from solver import material_registry as mr, silicate_source as ss
        reg = mr.load()
        for l in body.layers:                # 규산염 표 기록 찾기: solver 의 resolve 그대로 (조성 지문 정확히 일치)
            if l.material == "silicate_decl" and l.composition is not None:
                comp = dict(l.composition.value)
                rid, why = ss.resolve(comp, reg, source_kind=l.composition.extra.get("source_kind"),
                                      grade=l.composition.grade, requested_by=f"{body.name}.{l.id}")
                out["table"] = {"layer": l.id, "composition_key": ss.key(comp), "record": rid,
                                "why": None if rid else why[0],
                                "built": {r["composition_key"]: k for k, r in reg.records.items()
                                          if r.get("kind") == "assemblage"}}
    return out


def vd_validate(doc):
    from solver import validate as vd
    return vd.validate(doc)


# ── 풀기 전 검사: solver 의 _solve 가 적분 전에 하는 단계를 같은 순서로 부름 (적분·닫힘 없음) ──
_PRE_LOCK = None


def precheck(spec):
    """{"ok": True} when solve's pre-pass steps accept the body, else {"id", "text", "stage"} as the solver words it.
    Steps, in _solve's order: Body checks (ValueError), _not_yet, registry_for, _views, _x0_guard (only its
    «route» case refuses; the solve recomputes the other two), surface_start. Anything inside the passes is not run, so «ok» means «not refused before the first pass». Also skipped:
    _solve's INERT_OPTIONS NotImplementedError and input.declared_grade_not_wired; neither is reachable from the page
    (OPTIONS offers no inert key, and no shipped record is user-declared)."""
    import threading
    global _PRE_LOCK
    if _PRE_LOCK is None:
        _PRE_LOCK = threading.Lock()
    from solver import solve as sv, result, refusals, legacy_materials as lm
    try:
        body, opts = build(spec)
    except ValueError as e:
        return {"stage": "body", "id": "body_rejected", "text": str(e)}
    if isinstance(body, result.Refusal):
        return {"stage": "validate", "id": body.id, "text": body.text}
    nyi = sv._not_yet(body)
    if nyi is not None:
        r = refusals.make("input.cross_field", f"{body.name}.solve", rule=nyi[0], detail=nyi[1])
        return {"stage": "pre", "id": r.id, "rule": nyi[0], "text": r.text}
    with _PRE_LOCK:                       # the legacy engine state is process-wide; solves run in their own child
        lm.reset_engine_state()
        reg = sv.registry_for(body, opts, registry())       # the solver's own rule for a caller's load
        if isinstance(reg, result.Refusal):
            return {"stage": "pre", "id": reg.id, "text": reg.text}
        views = sv._views(body, registry=reg, silicate=opts.silicate_records)
        if isinstance(views, result.Refusal):
            return {"stage": "pre", "id": views.id, "text": views.text}
        case, stale = sv._x0_guard(body, opts, views)
        if case == "route":
            return {"stage": "pre", "id": stale.id, "rule": stale.evidence.get("rule"), "text": stale.text}
        start = sv.surface_start(body, views[body.layers[-1].id])
        if isinstance(start, result.Refusal):
            return {"stage": "pre", "id": start.id, "text": start.text}
    return {"ok": True}
