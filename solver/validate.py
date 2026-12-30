# 천체 파일 검사 — yaml 을 읽어 Body 또는 이름 붙은 거절 하나를 낸다; 몸 파일을 읽는 유일한 곳 (phase1-design D-A7-1..5).
"""The input boundary of the phase-1 solver (`rewrite/phase1-design.frozen.md` D-A7-1..5, §X1).

`load(path)` parses a v2 body file with the project loader (`yamlio`) and calls `validate(raw)`. Both return a
`Body` or a `Refusal`; neither raises on any input. The schema (`data/schema.yaml`) is the closed key vocabulary,
and the role registry (`data/roles.yaml`) decides layer order and named interfaces.

Check order is fixed: top-level keys, inputs (in file order), layers, closure, remainders, jumps, cross-field rules.
Two files with the same content in a different key order may give a different first refusal.

Deferred, recorded here: R-C74-2-9 (a layer declaration without T_pot where the material needs one) needs the
material resolver (b9 S7); v1-only conflicts (R-CLE-4/8) are `from_v1`'s.
"""
from __future__ import annotations

import dataclasses
import difflib
import math
from pathlib import Path
from typing import Mapping, Protocol

from solver import body as bd
from solver import partition as pt
from solver import refusals as rf
from solver.result import Refusal
from solver.yamlio import LoadError, load_data, parse

SCHEMA_PATH = Path(__file__).resolve().parent / "data" / "schema.yaml"
SCHEMA = load_data(SCHEMA_PATH)
PRESETS_PATH = Path(__file__).resolve().parent / "data" / "presets.yaml"
#: The default_bse composition (impl note 5): MS95 Table 4 col. 1 as printed. A default_bse declaration equals it.
BSE = load_data(Path(__file__).resolve().parent / "data" / "bse_ms95.yaml")
#: Preset ids a composition declaration may name (impl P1): every preset key, expanded or listed.
PRESET_IDS = frozenset([k for k in load_data(PRESETS_PATH) if k != "not_expanded"]
                       + list(load_data(PRESETS_PATH).get("not_expanded", ())))

#: Unit factors to SI. Earth mass and radius are the old engine's (engine/interior.py:80–81 at 097a8aa3), so a
#: converted body solves the oracle's mass and radius bit for bit.
EARTH_MASS_KG = 5.972e24
EARTH_RADIUS_M = 6.371e6
KM = 1.0e3
BLOCK_FIELDS = ("value", "unit", "grade", "source", "counter_evidence_searched", "note", "band", "uncertainty",
                "uncertainty_basis")
TRIO = ("grade", "source", "counter_evidence_searched")
TEXT_FIELDS = ("grade", "source", "counter_evidence_searched", "note")
#: Solver inputs that go into `Body.surface` / `Body.radius`; every other solver input rides in `Body.solver_flags`.
SURFACE_KEYS = ("mass_earth", "radius_earth", "potential_temperature", "surface_temperature_k", "surface_pressure_pa")
MAX_DEPTH = 32                     # nesting allowed inside a layer composition's value (every other key has a kind)


class Materials(Protocol):
    """The material resolver validate asks (D-A7-4); b9's legacy_materials provides it (S7)."""

    def known(self, material_id: str) -> bool: ...

    def composition_window(self, material_id: str, system: str) -> Mapping | None:
        """component → (lo, hi, source), or None when the material declares no window."""

    def pressure_floor(self, material_id: str) -> float | None:
        """The material's pressure floor [Pa] (0 = none), or None when not known (phase-1 design note 14 item 4)."""

    def record_components(self, material_id: str) -> tuple | None:
        """The components an alloy_mix record takes (its rows), or None for any other material (iron-alloy record
        registration §1.3). Optional: a resolver without it is read as None (the test fixtures' resolvers)."""


#: The iron_alloy components every material takes unless its record names more (iron-alloy record §1.3 and A6, 68 H1
#: on 426c7b11, directing 12-07): the retired legacy core's S, O, C, the schema's iron_alloy list at 30e68825. The
#: schema now lists H and Ni too, for the alloy_mix record only; a material whose resolver names no components (or no
#: resolver) takes this base list (Mars to the record, item 4, D3).
IRON_ALLOY_BASE = ("S", "O", "C")


#: the three ids the phase-1 adapter builds itself (solve._view_for); «plain» params are refused on them (note 14)
BUILT_MATERIALS = ("silicate_basal_const", "silicate_decl", "silicate_crust_const")      # Mars to the record (D3)
CRUST_CARD = "silicate_crust_const"     # crust step 1 (rewrite/layers/crust-s1-prereg.frozen.md)

#: the production loads' default (note 14 item 4): `load` / `from_v1.load_v1` resolve it to the legacy adapter's
#: Materials, so no production caller loads a file without one. An explicit `materials=None` keeps the raw behaviour.
PRODUCTION = object()


def production_materials(materials, registry=None):
    if materials is PRODUCTION:
        from solver.legacy_materials import LegacyMaterials
        return LegacyMaterials(registry)
    return materials


# ── refusal plumbing ──────────────────────────────────────────────────────────────────────────────────────────
class _Refuse(Exception):
    def __init__(self, refusal: Refusal):
        super().__init__(refusal.id)
        self.refusal = refusal


def _no(id_, where, **ev):
    raise _Refuse(rf.make(id_, where, **ev))


def _nearest(key, known):
    hit = difflib.get_close_matches(str(key), [str(k) for k in known], n=1, cutoff=0.0)
    return hit[0] if hit else ""


def _mapping(v, key, where):
    if v is None:
        _no("input.null_value", where, key=key)
    if not isinstance(v, Mapping):
        _no("input.cross_field", where, rule=f"{key} is a mapping", detail=repr(v)[:80])
    return v


def _keys(m: Mapping, allowed, where, holder=""):
    """`holder`: the path of the key that holds `m`, put before the unknown name (board 2-91)."""
    for k in m:
        if k not in allowed:
            _no("input.unknown_key", where, key=f"{holder}.{k}" if holder else str(k), nearest=_nearest(k, allowed))


# ── scalar checks ─────────────────────────────────────────────────────────────────────────────────────────────
def _number(v, key, where, domain=None, scale=1.0):
    """A finite number in its domain; `scale` converts to SI and the SI value must be finite too."""
    if v is None:
        _no("input.null_value", where, key=key)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        _no("input.not_number", where, key=key, got=repr(v)[:80])
    try:
        f = float(v)
    except OverflowError:
        _no("input.non_finite", where, key=key, got=f"int of {len(str(v))} digits")
    if not math.isfinite(f):
        _no("input.non_finite", where, key=key, got=repr(v))
    for op, bound in (domain or {}).items():
        ok = {"gt": f > bound, "ge": f >= bound, "lt": f < bound, "le": f <= bound}[op]
        if not ok:
            _no("input.out_of_domain", where, key=key, value=repr(v), domain=dict(domain))
    if not math.isfinite(f * scale):
        _no("input.out_of_domain", where, key=key, value=repr(v), domain={"finite in SI": True})
    return f


def _text(v, key, where):
    if v is None:
        _no("input.null_value", where, key=key)
    if not isinstance(v, str) or not v:
        _no("input.not_text", where, key=key, got=repr(v)[:80])
    return v


def _enum(v, key, where, values):
    _text(v, key, where)
    if v not in values:
        _no("input.not_in_vocabulary", where, key=key, got=repr(v), allowed=list(values))
    return v


def _bool(v, key, where):
    if v is None:
        _no("input.null_value", where, key=key)
    if not isinstance(v, bool):
        _no("input.not_boolean", where, key=key, got=repr(v)[:80])
    return v


def _grade(g, key, where):
    grades = SCHEMA["grades"]
    if not isinstance(g, str) or g in grades["forbidden"] or g not in grades["input"]:
        _no("input.bad_grade", where, key=key, grade=str(g), allowed=list(grades["input"]))


def _provenance(blk: Mapping, key, where, rule):
    """`rule`: «trio» = grade · source · counter_evidence_searched (R-A1-12); «shape» = grade, source, and a
    counter_evidence_searched or a note (the block shape, D-A7-3); «source» = grade and source; None = nothing required."""
    if rule == "trio":
        empty = [f for f in TRIO if not blk.get(f)]
    elif rule == "shape":
        empty = [f for f in ("grade", "source") if not blk.get(f)]
        if not blk.get("counter_evidence_searched") and not blk.get("note"):
            empty.append("counter_evidence_searched|note")
    elif rule == "source":
        empty = [f for f in ("grade", "source") if not blk.get(f)]
    else:
        empty = []
    if empty:
        _no("input.provenance_missing", where, key=key, fields=empty)


def _block(v, key, where, spec, value_check) -> bd.Declared:
    """A scalar-with-provenance block (D-A7-3)."""
    if not isinstance(v, Mapping):
        _no("input.cross_field", where, rule="this key is a block {value, grade, source, …}", detail=f"{key}: {v!r}"[:120])
    extra = spec.get("extra_fields", ())
    pair = spec.get("band") == "pair"                       # board 2-91: [low, high] in the domain, with or without a value
    names = BLOCK_FIELDS + tuple(extra)
    if "value" not in v and not any(k in names for k in v):  # some other map: the fault is the key that holds it
        _no("input.value_missing", where, key=key)
    _keys(v, names, where, key)
    if "value" not in v and not (pair and "band" in v):
        _no("input.value_missing", where, key=key)
    value = value_check(v["value"]) if "value" in v else None
    for f in TEXT_FIELDS:
        if f in v:
            _text(v[f], f"{key}.{f}", where)
    if "grade" in v:
        _grade(v["grade"], f"{key}.grade", where)
    if isinstance(extra, Mapping):                          # a list of names is checked by its own rule (_source_kind)
        for f, fs in extra.items():
            if f in v:
                _input(f"{key}.{f}", v[f], fs, where)
    _provenance(v, key, where, "trio" if spec.get("provenance") is True else spec.get("provenance"))
    unit = v.get("unit")
    if unit is not None and unit != spec.get("unit"):
        _no("input.unit_mismatch", where, key=key, got=str(unit), expected=str(spec.get("unit")))
    band = None
    if "band" in v and pair:
        dom = spec.get("domain", {})
        band = tuple(_numbers(v["band"], f"{key}.band", where, (dom, dom)))
        if band[0] > band[1]:
            _no("input.cross_field", where, rule="band [low, high]: low ≤ high", detail=f"{key}.band: {band}")
    elif "band" in v:
        b = v["band"]
        if not isinstance(b, Mapping) or set(b) != {"lo", "hi"}:
            _no("input.cross_field", where, rule="band is {lo, hi}", detail=f"{key}: {b!r}"[:120])
        si = spec.get("si", 1.0)
        band = (_number(b["lo"], f"{key}.band.lo", where, None, si), _number(b["hi"], f"{key}.band.hi", where, None, si))
        if band[0] > band[1]:
            _no("input.cross_field", where, rule="band lo ≤ hi", detail=f"{key}: {band}")
    unc = basis = None
    if "uncertainty" in v or "uncertainty_basis" in v:
        unc = _number(v.get("uncertainty"), f"{key}.uncertainty", where, {"ge": 0}, spec.get("si", 1.0))
        basis = _enum(v.get("uncertainty_basis"), f"{key}.uncertainty_basis", where, bd.UNCERTAINTY_BASES)
    ex = {f: v[f] for f in extra if f in v}
    return bd.Declared(value=value, unit=spec.get("unit"), grade=v.get("grade"), source=v.get("source"),
                       counter_evidence_searched=v.get("counter_evidence_searched"), note=v.get("note"),
                       band=band, uncertainty=unc, uncertainty_basis=basis, extra=ex)


def _walk(v, key, where, depth):
    """The value of a layer's composition: finite numbers, no nulls, text keys, bounded depth. Its components are
    `_composition_rule`'s."""
    if depth > MAX_DEPTH:
        _no("input.cross_field", where, rule=f"nesting deeper than {MAX_DEPTH}", detail=key)
    if v is None:
        _no("input.null_value", where, key=key)
    if isinstance(v, Mapping):
        for k in v:
            if not isinstance(k, str):
                _no("input.not_text", where, key=f"{key} key", got=repr(k)[:80])
        for k, sub in v.items():
            _walk(sub, f"{key}.{k}", where, depth + 1)
    elif isinstance(v, (list, tuple)):
        for i, sub in enumerate(v):
            _walk(sub, f"{key}[{i}]", where, depth + 1)
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        _number(v, key, where)
    elif not isinstance(v, (str, bool)):
        _no("input.not_text", where, key=key, got=repr(v)[:80])


def _numbers(v, key, where, each):
    """A list with one finite number per entry of `each`, that entry's domain."""
    if not isinstance(v, (list, tuple)) or len(v) != len(each):
        _no("input.cross_field", where, rule=f"this key is a list of {len(each)} numbers", detail=f"{key}: {v!r}"[:120])
    return [_number(x, f"{key}[{i}]", where, dom) for i, (x, dom) in enumerate(zip(v, each))]


def _shares(v, key, where, spec):
    """A map component → number in the domain; a component named in `fit` may say «fit» (board 2-91)."""
    known = spec.get("components") or SCHEMA["composition_systems"][spec["system"]]["components"]
    _mapping(v, key, where)
    for c, x in v.items():
        if c not in known:
            _no("input.composition_component", f"{where}.{key}", layer_id=spec.get("layer", key), system=spec["system"],
                component=str(c), known=list(known))
        if x == "fit" and "fit" in spec:
            if c not in spec["fit"]:                        # the record's solve fits S only, in the v2 form too (board 2-89)
                _no("input.cross_field", where, rule=f"only {', '.join(spec['fit'])} can be fitted", detail=f"{key}.{c}: fit")
        else:
            _number(x, f"{key}.{c}", where, spec.get("domain"))
    return v


def _texts(v, key, where, spec):
    if not isinstance(v, (list, tuple)) or not v:
        _no("input.cross_field", where, rule="this key is a non-empty list of texts", detail=f"{key}: {v!r}"[:120])
    return [_text(x, f"{key}[{i}]", where) for i, x in enumerate(v)]


def _text_map(v, key, where, spec):
    bad = key if not isinstance(v, Mapping) or not v else next(
        (f"{key}.{k}" for k, x in v.items() if not all(isinstance(t, str) and t for t in (k, x))), None)
    if bad:
        _no("input.cross_field", where, rule=spec.get("rule", "a map of text to text"),
            detail=f"{bad}: {key} is a non-empty map of text to text, not {v!r}"[:200])
    return v


def _words(spec):
    return sorted(PRESET_IDS) if spec.get("values_of") == "presets" else spec["values"]


def _scalar(shape, v, key, where, spec):
    """A value of one kind, without a block around it."""
    if shape == "bool":
        return _bool(v, key, where)
    if shape == "enum":
        return _enum(v, key, where, _words(spec))
    if shape == "number":
        return _number(v, key, where, spec.get("domain"), spec.get("si", 1.0))
    if shape == "text":
        return _text(v, key, where)
    if shape == "numbers":
        return _numbers(v, key, where, spec["each"])
    if shape == "shares":
        return _shares(v, key, where, spec)
    if shape == "texts":
        return _texts(v, key, where, spec)
    if shape == "text_map":
        return _text_map(v, key, where, spec)
    if shape == "mapping":
        _mapping(v, key, where)
        _walk(v, key, where, 1)
        return v
    raise AssertionError(f"schema shape {shape!r} for {key}")


def _input(key, v, spec, where):
    """The one function that applies the table of kinds (board 2-91): `validate`, `from_v1` and engine/body_stack.py
    all judge a value here. `key` is its full path below `where`, and a refusal names it."""
    shape = spec["shape"]
    if v is None:
        _no("input.null_value", where, key=key)
    if shape in ("block", "number_or_block"):
        inner = spec.get("value_shape", "number")
        if not isinstance(v, Mapping) and (shape == "number_or_block" or spec.get("bare")):
            return _scalar(inner, v, key, where, spec)
        return _block(v, key, where, {"provenance": "shape", **spec},
                      lambda x: _scalar(inner, x, f"{key}.value", where, spec))
    if shape == "record":
        _mapping(v, key, where)
        fields = spec["fields"]
        _keys(v, tuple(fields) + tuple(spec.get("meta", ())), where, key)
        for f, fs in fields.items():
            if f in v:
                _input(f"{key}.{f}", v[f], fs, where)
        for f in TEXT_FIELDS:
            if f in v and f not in fields:
                _text(v[f], f"{key}.{f}", where)
        if "grade" in v:
            _grade(v["grade"], f"{key}.grade", where)
        if spec.get("check") == "declared_needs_override" and v.get("grade") == "declared" and "override" not in v:
            _no("input.cross_field", where, rule="a radiogenic «declared» grade has its override block (R-GV-4)",
                detail=key)
        return bd.Declared(value=v)
    return _scalar(shape, v, key, where, spec)


def _value(x):
    return x.value if isinstance(x, bd.Declared) else x


# ── layers ────────────────────────────────────────────────────────────────────────────────────────────────────
def _extent(raw, lid, where, ids_below, roles_below):
    if not isinstance(raw, Mapping) or len(raw) != 1:
        _no("input.extent_invalid", where, layer_id=lid, why=f"extent is one form of {list(SCHEMA['extent'])}")
    (kind, v), = raw.items()
    spec = SCHEMA["extent"].get(kind)
    if spec is None:
        _no("input.extent_invalid", where, layer_id=lid, why=f"unknown form {kind!r}")
    if kind == "phase":
        return bd.Extent("phase", ref=_text(v, f"{lid}.extent.phase", where))
    scale = KM if spec.get("unit") == "km" else 1.0
    raw_x = (v.get("km") if kind == "thickness_above" and isinstance(v, Mapping) else v)
    raw_x = raw_x.get("value") if isinstance(raw_x, Mapping) else raw_x
    if isinstance(raw_x, (int, float)) and not isinstance(raw_x, bool) and raw_x == 0:
        _no("input.zero_extent", where, layer_id=lid, kind=kind, value=raw_x)    # note 14 item 1
    if kind == "thickness_above":
        if not isinstance(v, Mapping) or set(v) != {"layer", "km"}:
            _no("input.extent_invalid", where, layer_id=lid, why="thickness_above is {layer, km}")
        ref = _text(v["layer"], f"{lid}.extent.thickness_above.layer", where)
        if not ids_below or ref != ids_below[-1] or bd.family(roles_below[-1]) != "core":
            _no("input.thickness_above_pattern", where, layer_id=lid, ref=ref)
        v, key = v["km"], f"{lid}.extent.thickness_above.km"
    else:
        key = f"{lid}.extent.{kind}"
    if isinstance(v, Mapping):            # a declared extent keeps its provenance (D-A2-2; R-LITHO-1, R-MLD-2)
        decl = _block(v, key, where, {"unit": spec.get("unit"), "provenance": "shape"},
                      lambda y: _number(y, f"{key}.value", where, spec["domain"], scale))
        x = decl.value
    else:
        decl, x = None, _number(v, key, where, spec["domain"], scale)
    ref = ids_below[-1] if kind == "thickness_above" else None
    return bd.Extent(kind, x * scale, ref=ref, declared=decl)


def _layers(raw, where, materials: Materials | None) -> tuple:
    if raw is None:
        _no("input.null_value", where, key="layers")
    if not isinstance(raw, list) or not raw:
        _no("input.cross_field", where, rule="layers is a non-empty list", detail=repr(raw)[:80])
    spec = SCHEMA["layer"]
    out, ids, roles = [], [], []
    for i, l in enumerate(raw):
        w = f"{where}.layers[{i}]"
        _mapping(l, f"layers[{i}]", w)
        _keys(l, tuple(spec), w)
        for k, s in spec.items():
            if s.get("required") and k not in l:
                _no("input.missing_key", w, key=k)
        lid = _text(l["id"], "id", w)
        if lid in ids:
            _no("input.duplicate_layer_id", w, layer_id=lid)
        role = _text(l["role"], f"{lid}.role", w)
        if role not in bd.ROLES["roles"]:
            _no("input.unknown_role", w, layer_id=lid, role=role)
        mat = _text(l["material"], f"{lid}.material", w)
        if materials is not None and mat not in BUILT_MATERIALS and not materials.known(mat):   # a built id is known (crust s1)
            _no("input.unknown_material", w, layer_id=lid, material=mat)
        ext = _extent(l["extent"], lid, w, ids, roles) if "extent" in l else None
        thermal = _enum(l.get("thermal", "adiabatic"), f"{lid}.thermal", w, spec["thermal"]["values"])
        t_decl = None
        if "t_declared" in l:
            t_decl = _value(_input(f"{lid}.t_declared", l["t_declared"], spec["t_declared"], w))
        if (thermal == "isothermal") != (t_decl is not None):
            _no("input.cross_field", w, rule="t_declared goes with thermal isothermal", detail=lid)
        system = _text(l["system"], f"{lid}.system", w) if "system" in l else None
        comp = None
        if "composition" in l:
            if system is None:
                _no("input.cross_field", w, rule="composition needs a system (R-LAYERGEN-1)", detail=lid)
            comp = _input(f"{lid}.composition", l["composition"], spec["composition"], w)
            _composition_rule(comp, system, lid, w)
            if system == "iron_alloy":                    # iron-alloy record §1.3: what this material takes
                takes = getattr(materials, "record_components", None) if materials is not None else None
                takes = (takes(mat) if takes is not None else None) or IRON_ALLOY_BASE
                for c in comp.value:
                    if c not in takes:
                        _no("input.composition_component", w, layer_id=lid, system=system, component=str(c),
                            known=list(takes))
            window = materials.composition_window(mat, system) if materials is not None else None
            for c, x in comp.value.items():
                if x == "fit":
                    continue
                if window and c in window and not window[c][0] <= x <= window[c][1]:
                    _no("input.composition_window", w, layer_id=lid, component=str(c), value=x,
                        window=[window[c][0], window[c][1]], source=window[c][2])
        params = {}
        vocab = SCHEMA["layer_params"]
        for pk, pv in _mapping(l.get("params", {}), f"{lid}.params", w).items():
            _text(pk, f"{lid}.params key", w)
            ps = vocab.get(pk)
            if ps is None:                    # note 14 item 2: a closed vocabulary (D-A7-3)
                _no("input.unknown_key", w, key=f"{lid}.params.{pk}",
                    nearest=SCHEMA.get("layer_params_renamed", {}).get(pk) or _nearest(pk, vocab))
            if ps.get("reserved"):            # crust step 1: a reserved name (owner 12-02), not built
                _no("input.cross_field", w, rule=f"{pk}_reserved", detail=f"{lid}.params.{pk}: {ps['reserved']}")
            allowed = ps["materials"]
            if (mat in BUILT_MATERIALS) if allowed == "plain" else (mat not in allowed):
                _no("input.param_not_for_material", w, layer_id=lid, key=pk, material=mat)
            if pv == "fit":                   # a closure axis marker, not a declared value: no trio (c8 note 1 §3a)
                if not ps.get("fit"):
                    _no("input.cross_field", w, rule=f"params.{pk} has no fit axis", detail=lid)
                params[pk] = bd.Declared(value="fit")
                continue
            if pk == "density_factor" and isinstance(pv, Mapping) and pv.get("value") == "fit":
                # crust record-route D1-a (note 1 B): from_v1's route marker, structured, exact (r2 R1 on code note 1);
                # R-mid (note 4) adds solve (i)'s closure: exactly value, x0_route «records», x0_axis (an inverse
                # closure's kind, layer and, for a composition, name) and x0_axis_range (that axis's schema range), and
                # x0_views (a non-empty str → str mapping) when the block had a stamp; anything else refuses
                views, axis = pv.get("x0_views"), pv.get("x0_axis")
                keys = {"value", "x0_route", "x0_axis", "x0_axis_range"} | ({"x0_views"} if "x0_views" in pv else set())
                ok = set(pv) == keys and pv.get("x0_route") == "records" and isinstance(axis, Mapping) and \
                    axis.get("kind") in ("composition", "boundary_mass") and \
                    set(axis) == ({"kind", "layer", "name"} if axis.get("kind") == "composition" else {"kind", "layer"}) \
                    and all(isinstance(v, str) for v in axis.values()) and \
                    closure_default(axis["kind"], axis.get("name")) is not None and \
                    pv.get("x0_axis_range") == closure_default(axis["kind"], axis.get("name"))
                if ok and "x0_views" in pv:
                    ok = isinstance(views, Mapping) and bool(views) and \
                        all(isinstance(k, str) and isinstance(v, str) for k, v in views.items())
                if not ok:
                    _no("input.cross_field", w, rule="crust_x0_marker",
                        detail=f"{lid}.params.{pk}: a fit marker carries exactly value «fit», x0_route «records», "
                               "x0_axis, its schema x0_axis_range and, when stamped, a non-empty x0_views mapping "
                               "(from_v1 writes it; crust record-route D1-a, note 4)")
                extra = {"x0_route": "records", "x0_axis": dict(axis), "x0_axis_range": list(pv["x0_axis_range"])}
                if "x0_views" in pv:
                    extra["x0_views"] = dict(views)
                params[pk] = bd.Declared(value="fit", extra=extra)
                continue
            if ps.get("shape") == "number_or_block":     # bulk water note 3 item 4: the entry of the input it repeats
                v = _input(f"{lid}.params.{pk}", pv, {k: ps[k] for k in ("shape", "unit", "domain")}, w)
                params[pk] = v if isinstance(v, bd.Declared) else bd.Declared(value=v, unit=ps["unit"])
                continue
            params[pk] = _input(f"{lid}.params.{pk}", pv,
                                {"shape": "block", "provenance": True, "unit": ps["unit"], "domain": ps["domain"]}, w)
        if mat in ("silicate_basal_const", CRUST_CARD) and "density" not in params:   # note 14 item 2 (68 N72); crust s1
            _no("input.missing_key", w, key=f"{lid}.params.density")
        for pk in params:
            need = vocab[pk].get("requires")
            if need and need not in params:
                _no("input.cross_field", w, rule=f"params.{pk} needs params.{need}", detail=lid)
        out.append(bd.Layer(id=lid, role=role, material=mat, extent=ext, thermal=thermal, t_declared=t_decl,
                            system=system, composition=comp, params=params))
        ids.append(lid)
        roles.append(role)
    bad = bd.order_violations(tuple(out))
    if bad:
        pair, rule = bad[0]
        _no("input.layer_order", where, pair=pair, rule=rule)
    if materials is not None and hasattr(materials, "pressure_floor"):   # note 14 item 4: envelope class by material
        for l in out:
            floor = materials.pressure_floor(l.material)
            is_env_mat = floor is not None and floor > 0.0
            is_env_role = bd.family(l.role) == "envelope"
            if is_env_mat != is_env_role:
                _no("input.role_material_class", where, layer_id=l.id, role=l.role, material=l.material,
                    material_class="envelope" if is_env_mat else "not envelope")
    return tuple(out)


def _composition_rule(comp: bd.Declared, system: str, lid: str, where):
    """The per-system rule of a layer composition and its source kind (phase-2 impl P1 and post-freeze note 2).
    silicate: oxide wt% as printed, the CFMASNa six present, the printed sum within 100 ± 2.0; the value is stored as
    printed and the one normalisation stays legacy's `cfmasna()` on the table key path. iron_alloy: light-element
    fractions in [0, 1] summing below 1, or the `fit` marker; no sum-to-1 rule."""
    systems = SCHEMA["composition_systems"]
    if system not in systems:
        _no("input.composition_system", where, layer_id=lid, system=system, known=sorted(systems))
    rule = systems[system]
    value = comp.value
    for c in value:
        if c not in rule["components"]:
            _no("input.composition_component", where, layer_id=lid, system=system, component=str(c),
                known=list(rule["components"]))
    if rule["form"] == "bulk":
        missing = [c for c in rule["required"] if c not in value]
        if missing:
            _no("input.composition_missing", where, layer_id=lid, system=system, missing=missing)
        for c, x in value.items():
            _number(x, f"{lid}.composition.{c}", where, {"ge": 0})
        total = math.fsum(float(x) for x in value.values())      # as legacy (C143): a correctly rounded sum
        sm = rule["sum"]
        if abs(total - sm["target"]) > sm["tolerance"]:
            _no("input.composition_sum", where, layer_id=lid, system=system, total=total, target=sm["target"],
                tolerance=sm["tolerance"], unit=sm["unit"])
    else:
        light = 0.0
        for c, x in value.items():
            if isinstance(x, str):
                if x not in rule["markers"]:
                    _no("input.composition_fraction", where, layer_id=lid, component=str(c), value=x,
                        why=f"a marker is one of {list(rule['markers'])}")
                continue
            x = _number(x, f"{lid}.composition.{c}", where)
            if not 0.0 <= x <= 1.0:
                _no("input.composition_fraction", where, layer_id=lid, component=str(c), value=x,
                    why="a mass fraction lies in [0, 1]")
            light += x
        if light >= 1.0:
            _no("input.composition_fraction", where, layer_id=lid, component="+".join(map(str, value)), value=light,
                why="the light elements sum below 1")
    _source_kind(comp, rule, lid, where)


def _source_kind(comp: bd.Declared, rule, lid: str, where):
    """`source_kind` and its companion fields (phase-2 design note 1 item 2; impl P1, c8 item 9)."""
    kinds = SCHEMA["source_kinds"]
    ex = comp.extra
    if "source_kind" not in ex:
        if rule["source_kind_required"]:
            _no("input.missing_key", where, key=f"{lid}.composition.source_kind")
        for f in ("deviation", "preset", "owner_direction", "anchor"):
            if f in ex:
                _no("input.cross_field", where, rule=f"{f} goes with a source_kind", detail=lid)
        return
    sk = ex["source_kind"]
    if sk in kinds["not_built"]:
        _no("input.source_kind_not_built", where, layer_id=lid, source_kind=str(sk))
    if sk not in kinds["accepted"]:
        _no("input.source_kind", where, layer_id=lid, source_kind=str(sk),
            why=f"one of {list(kinds['accepted'])}")
    need = list(kinds["companions"][sk])
    gone = [f for f in need if not ex.get(f)]
    if gone:
        _no("input.source_kind", where, layer_id=lid, source_kind=sk, why=f"needs {gone}")
    stray = [f for f in ("preset", "owner_direction", "anchor") if f in ex and f not in need]
    if stray:
        _no("input.source_kind", where, layer_id=lid, source_kind=sk, why=f"{stray} belong to another kind")
    if sk == "default_bse" and dict(comp.value) != dict(BSE["oxides_wt"]):
        _no("input.source_kind", where, layer_id=lid, source_kind=sk,
            why="default_bse is MS95 Table 4 col. 1 as printed (solver/data/bse_ms95.yaml)")
    if sk == "preset" and ex["preset"] not in PRESET_IDS:
        _no("input.source_kind", where, layer_id=lid, source_kind=sk,
            why=f"preset '{ex['preset']}' is not in presets.yaml")
    if "deviation" in ex:
        d = ex["deviation"]
        if not isinstance(d, Mapping) or set(d) != {"kind", "grade"}:
            _no("input.deviation", where, layer_id=lid, why="deviation is {kind, grade}")
        if d["kind"] not in SCHEMA["deviation_kinds"]:
            _no("input.deviation", where, layer_id=lid, why=f"kind is one of {list(SCHEMA['deviation_kinds'])}")
        if not isinstance(d["grade"], str) or not d["grade"].strip():
            _no("input.deviation", where, layer_id=lid, why="grade is a non-empty text")
        if d["kind"] == "distance_condensation" and SCHEMA["deviation_distance_grade"] not in d["grade"]:
            _no("input.deviation", where, layer_id=lid,
                why=f"distance_condensation's grade carries «{SCHEMA['deviation_distance_grade']}»")


def _fits(layers) -> list:
    """Each (layer id, axis) marked «fit», in a composition (core S) or in params (rock initial_porosity)."""
    out = [(l.id, c) for l in layers if l.composition is not None
           for c, x in l.composition.value.items() if x == "fit"]
    return out + [(l.id, k) for l in layers for k, d in l.params.items() if d.value == "fit"]


# ── closure (D-A2-8) ──────────────────────────────────────────────────────────────────────────────────────────
def closure_default(kind, name=None):
    """The schema's default [lo, hi] of a closure axis (a composition axis by its name), or None. One source for
    `_closure` and for the record-route marker's `x0_axis_range` (from_v1; R-mid, crust record-route note 4)."""
    spec = SCHEMA["closure"]["kinds"][kind]
    d = spec.get("defaults", {}).get(name) if kind == "composition" else spec.get("default")
    return [float(d[0]), float(d[1])] if d else None


def _closure(raw, layers, has_radius, where) -> bd.Closure:
    _mapping(raw, "closure", where)
    kinds = SCHEMA["closure"]["kinds"]
    kind = _enum(raw.get("kind"), "closure.kind", where, tuple(kinds))
    spec = kinds[kind]
    _keys(raw, ("kind", "lo", "hi") + tuple(spec["fields"]), f"{where}.closure")
    for f in spec["fields"]:
        if f not in raw:
            _no("input.missing_key", where, key=f"closure.{f}")
    layer = _text(raw["layer"], "closure.layer", where) if "layer" in raw else None
    name = _text(raw["name"], "closure.name", where) if "name" in raw else None
    ids = [l.id for l in layers]
    if layer is not None and layer not in ids:
        _no("input.cross_field", where, rule="closure names a layer of the list", detail=layer)
    # The closure record and the «fit» markers must agree: exactly one free scalar (D-A2-8, r2 S2-B3).
    fits = set(_fits(layers))
    want = {(layer, name)} if kind == "composition" else set()
    if fits != want:
        extra = sorted(f"{a}.{b} = fit" for a, b in fits - want)
        own = [] if kind == "composition" and (layer, name) not in fits else \
            [f"closure {kind}" + (f"({layer}.{name})" if name else f"({layer})" if layer else "")]
        _no("input.closure_count", where, count=len(own) + len(extra), free=own + extra)
    if kind in ("boundary_mass", "composition") and not has_radius:
        _no("input.cross_field", where, rule="an inverse closure needs radius_earth", detail=kind)
    if kind == "boundary_mass":
        if layers[ids.index(layer)].extent is not None:
            _no("input.cross_field", where, rule="boundary_mass solves a layer declared without extent", detail=layer)
        others = [l.id for l in layers if l.id != layer and l.extent is None]
        if len(others) != 1:
            # with no other remainder the other layers' extents already fix this layer's mass: nothing is free
            _no("input.closure_count", where, count=0,
                free=[f"boundary_mass({layer}) needs exactly one other layer without extent, has {others}"])
    default = closure_default(kind, name)
    dom = spec.get("domain")
    scale = EARTH_RADIUS_M if kind == "R" else 1.0       # the SI value must stay finite too (r2 fix-s3 B1)
    lo = _number(raw["lo"], "closure.lo", where, dom, scale) if "lo" in raw else (default[0] if default else None)
    hi = _number(raw["hi"], "closure.hi", where, dom, scale) if "hi" in raw else (default[1] if default else None)
    if lo is None or hi is None:
        _no("input.missing_key", where, key="closure.lo/hi (no schema default for this axis)")
    if not lo < hi:
        _no("input.cross_field", where, rule="closure lo < hi", detail=f"[{lo}, {hi}]")
    if kind == "R":
        lo, hi = lo * EARTH_RADIUS_M, hi * EARTH_RADIUS_M
    return bd.Closure(kind=kind, lo=lo, hi=hi, layer=layer, name=name)


def _remainders(layers, closure, where):
    rest = [l.id for l in layers if l.extent is None
            and not (closure.kind == "boundary_mass" and l.id == closure.layer)]
    if len(rest) > 1:
        _no("input.extent_invalid", where, layer_id=rest[1], why=f"only one layer may take the rest of the mass: {rest}")
    fr = [l.extent.value for l in layers if l.extent is not None and l.extent.kind == "mass_fraction"]
    tol = SCHEMA["tolerances"]["mass_fraction_sum"]
    if len(fr) == len(layers) and abs(sum(fr) - 1.0) > tol:
        _no("input.mass_fraction_sum", where, total=sum(fr), tol=tol)
    if sum(fr) > 1.0 + tol:
        _no("input.mass_fraction_sum", where, total=sum(fr), tol=tol)


def _extent_rules(layers, closure, where):
    """Phase-1 design note 14 item 3 (D-A7-5, G4-C-05): every interface determined by at most one declaration; the
    top layer's radius is R and is never declared; declared radii rise and declared depths fall outward. Plus item 1's
    zero remainder, and note 14a's condition: a basal params.thickness_km agrees with the two radii."""
    n = len(layers)
    mf = [l.extent is not None and l.extent.kind == "mass_fraction" for l in layers]
    for j in range(n - 1):
        lo, up = layers[j], layers[j + 1]
        src = []
        if lo.extent is not None and lo.extent.kind == "radius_from_centre":
            src.append(f"{lo.id}.radius_from_centre")
        if up.extent is not None and up.extent.kind == "depth_from_surface":
            src.append(f"{up.id}.depth_from_surface")
        if all(mf[:j + 1]) or all(mf[j + 1:]):
            src.append("mass_fraction")
        if lo.extent is not None and lo.extent.kind == "thickness_above":    # it bounds its own layer's top (14b)
            src.append(f"{lo.id}.thickness_above")
        if len(src) > 1:
            _no("input.extent_overdetermined", where, interface=f"{lo.id}/{up.id}", sources=src)
    top = layers[-1]
    if top.extent is not None and top.extent.kind == "radius_from_centre":
        _no("input.extent_overdetermined", where, interface="surface",
            sources=[f"{top.id}.radius_from_centre", "the body's R"])
    for kind, sign in (("radius_from_centre", 1.0), ("depth_from_surface", -1.0)):
        got = [(l.id, l.extent.value) for j, l in enumerate(layers) if l.extent is not None and l.extent.kind == kind
               and not (l.role == "lid" and j + 1 < len(layers)       # a lid under water: its depth is below the rock's top
                        and bd.family(layers[j + 1].role) in ("ocean", "ice"))]
        if any(sign * (b[1] - a[1]) <= 0.0 for a, b in zip(got, got[1:])):
            _no("input.extent_order", where, layers=[i for i, _ in got], values=[v for _, v in got])
    rest = [l for l in layers if l.extent is None and not (closure.kind == "boundary_mass" and l.id == closure.layer)]
    others = [l for l in layers if l not in rest]
    tol = SCHEMA["tolerances"]["mass_fraction_sum"]
    if len(rest) == 1 and others and all(l.extent is not None and l.extent.kind == "mass_fraction" for l in others) \
            and closure.kind != "boundary_mass" and abs(1.0 - sum(l.extent.value for l in others)) <= tol:
        _no("input.zero_extent", where, layer_id=rest[0].id, kind="remainder", value=0.0)
    for j, l in enumerate(layers):
        t = l.params.get("thickness_km")
        if t is None or j == 0:
            continue
        below = layers[j - 1]
        if not (l.extent is not None and l.extent.kind == "radius_from_centre" and below.extent is not None
                and below.extent.kind == "radius_from_centre"):
            continue
        thick = float(t.value) * KM
        if abs(l.extent.value - below.extent.value - thick) > 1e-9 * l.extent.value:
            _no("input.cross_field", where, rule="basal_thickness_consistent",
                detail=f"{l.id}: r_top − r_core = {(l.extent.value - below.extent.value) / KM} km, thickness_km = "
                       f"{t.value}")


def _crust_card_rules(layers, radius_earth, where):
    """Crust step 1 (rewrite/layers/crust-s1-prereg.frozen.md §1, §3): a layer reading the crust card is the top layer,
    has role crust, is bounded by depth_from_surface, and, with a declared radius, lies less deep than it. The role
    registry is not changed (role crust under ice or ocean stays accepted for other materials)."""
    for j, l in enumerate(layers):
        if l.material != CRUST_CARD:
            continue
        if j != len(layers) - 1 or l.role != "crust":
            _no("input.cross_field", where, rule="crust_card_top",
                detail=f"{l.id}: the crust card is the top layer with role crust (role {l.role!r}, "
                       f"{'top' if j == len(layers) - 1 else 'not top'})")
        if l.extent is None or l.extent.kind != "depth_from_surface":
            _no("input.cross_field", where, rule="crust_card_extent",
                detail=f"{l.id}: the crust card is bounded by depth_from_surface, not "
                       f"{l.extent.kind if l.extent is not None else 'the remainder'}")
        if radius_earth is not None:
            r_m = float(_value(radius_earth)) * EARTH_RADIUS_M
            if l.extent.value >= r_m:
                _no("input.cross_field", where, rule="crust_card_thickness",
                    detail=f"{l.id}: depth {l.extent.value} m is not less than the declared radius {r_m} m")


def _jumps(raw, layers, where):
    bounds = bd.derive_boundaries(layers)
    by_id = {l.id: l for l in layers}
    alias = {b.interface: b.name for b in bounds if b.interface}
    names = {b.name for b in bounds} | set(alias)
    out, hit = {}, {}
    for j, v in _mapping(raw, "jumps", where).items():
        if j not in names:
            _no("input.jump_boundary", where, boundary=str(j), known=sorted(names))
        canon = alias.get(j, j)
        b_here = next(b for b in bounds if b.name == canon or b.interface == canon)
        lid_base = by_id[b_here.upper].thermal == "conductive"
        if lid_base or "lid" in b_here.roles:      # P1R-G4-C-09 + G2-R-11 (R-LITHO-7): by role, never by name text
            _no("input.jump_at_lithosphere", where, boundary=str(j),
                why="the conductive lid's own profile sets T at its base" if lid_base
                else "a jump at the lithosphere (lid) boundary")
        if canon in hit:                     # one boundary named twice, by alias and by id (R-IJ-3)
            _no("input.cross_field", where, rule="a boundary's jump is declared once (R-IJ-3)",
                detail=f"{hit[canon]} and {j} are both {canon}")
        hit[canon] = j
        got = _input(f"jumps.{j}", v, {"shape": "number_or_block", **SCHEMA["jump"]}, where)
        out[j] = got if isinstance(got, bd.Declared) else bd.Declared(value=got, unit="K")
    return out


def _cross_inputs(got, where):
    reg = got.get("tectonic_regime")
    if isinstance(reg, bd.Declared) and "contested" in reg.extra:
        c = reg.extra["contested"]
        if not isinstance(c, tuple) or not c or not all(isinstance(x, str) and x for x in c):
            _no("input.cross_field", where, rule="contested is a non-empty list of sources (R-GV-5)",
                detail=repr(c)[:80])


# ── bulk: (layers S1 registration 1346ffc6 §2) ──────────────────────────────────────────────────────────────
#: The top-level keys a `bulk:` block replaces; with `bulk`, declaring either refuses (§1.2).
BULK_REPLACES = ("layers", "closure")
BULK_FORMS = ("materials", "elements", "preset")
BULK_E_KEYS = ("source_kind", "grade", "source", "counter_evidence_searched", "owner_direction", "anchor", "params")
BULK_KEYS = BULK_FORMS + BULK_E_KEYS + ("lithosphere_thickness_km",)
BULK_PARAMS = ("fe_metal_fraction", "core_material", "core_light")
#: The twelve silicate components the (E) mantle declares (schema composition_systems.silicate; LAYERS-S1-NOTES n3).
SILICATE_COMPONENTS = tuple(SCHEMA["composition_systems"]["silicate"]["components"])
CFMASNA_SIX = tuple(SCHEMA["composition_systems"]["silicate"]["required"])


def _plain(x):
    """A frozen plan value as plain lists and dicts (the layer list `_layers` reads is plain data)."""
    if isinstance(x, Mapping):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


def _expand_bulk(raw, got, where, inputs):
    """§2.2–§2.3: a `bulk:` block → (layers, closure) in today's v2 form, or a refusal. (M) and (P): the plan's layers
    and closure R (today's declared branch). (E): core + silicate_decl mantle; closure (b2) boundary_mass on the core
    iff `radius_earth` is a block graded `measured` (rev 1, 68 B1: the grade alone), else (a) R with the core's extent
    at the plan's CMF. The lid, if declared, is from_v1._lid's rule: a conductive layer of the mantle material."""
    w = f"{where}.bulk"
    _mapping(raw, "bulk", where)
    _keys(raw, BULK_KEYS, w)
    forms = [f for f in BULK_FORMS if f in raw]
    if len(forms) != 1:
        _no("input.not_in_vocabulary", w, key="bulk", got=sorted(raw), allowed=list(BULK_FORMS))
    form = forms[0]
    if form != "elements":
        stray = [k for k in BULK_E_KEYS if k in raw]
        if stray:
            _no("input.cross_field", w, rule="source_kind, the trio and params belong to the (E) form", detail=", ".join(stray))
    params = dict(_mapping(raw.get("params", {}), "bulk.params", w))
    _keys(params, BULK_PARAMS, f"{w}.params")
    fmf = params.get("fe_metal_fraction")
    if isinstance(fmf, Mapping):                     # a block carries its trio, as every block does (§2.2)
        _keys(fmf, BLOCK_FIELDS, f"{w}.params.fe_metal_fraction")
        if "value" not in fmf:
            _no("input.value_missing", w, key="bulk.params.fe_metal_fraction")
        if "grade" in fmf:
            _grade(fmf["grade"], "bulk.params.fe_metal_fraction", w)
        _provenance(fmf, "bulk.params.fe_metal_fraction", w, "trio")
        params["fe_metal_fraction"] = fmf["value"]
    if form == "elements":
        sk = raw.get("source_kind")
        if sk in SCHEMA["source_kinds"]["not_built"]:
            _no("input.source_kind_not_built", w, layer_id="bulk", source_kind=str(sk))
        if "grade" in raw:
            _grade(raw["grade"], "bulk", w)
    plan = pt.partition({k: raw[k] for k in (form,) + TRIO + ("source_kind",) if k in raw}, params, w)
    if isinstance(plan, Refusal):
        raise _Refuse(plan)
    if form != "elements":
        layers, closure = _plain(plan.layers), {"kind": "R"}
    else:
        if plan.volatile is not None:
            r_ = got.get("radius_earth")
            if "lithosphere_thickness_km" in raw and isinstance(r_, bd.Declared) and r_.grade == "measured":     # D6
                _no("input.cross_field", w, rule="a rock lid under an ocean needs a solved radius (R-LITHO-6, owner Q3)",
                    detail="bulk.lithosphere_thickness_km")
            for k in ("surface_temperature_k", "potential_temperature"):
                if k not in got:
                    _no("input.bulk_water_needs_temperatures", w, key=f"inputs.{k}", h2o=plan.volatile["H2O"])
        layers, closure = _bulk_e_layers(raw, params, plan, got, w)
        if plan.volatile is not None:
            _bulk_ocean(layers, plan, got, inputs, closure)
    if "lithosphere_thickness_km" in raw:
        i = next(i for i, l in enumerate(layers) if l["role"] == "mantle")          # under an ocean: below the rock's top
        lid = {"id": "lithosphere", "role": "lid", "material": layers[i]["material"], "thermal": "conductive",
               "extent": {"depth_from_surface": raw["lithosphere_thickness_km"]}}
        if "potential_temperature" in layers[i].get("params", {}):
            lid["params"] = {"potential_temperature": layers[i]["params"]["potential_temperature"]}
        layers.insert(i + 1, lid)
    return layers, closure


def _bulk_ocean(layers, plan, got, inputs, closure):
    """Bulk water D1, D2: the bulk's H2O as one ocean layer on top. The mantle takes the document's potential temperature
    as its own (`params.potential_temperature`, the entry verbatim), and the body's surface potential temperature becomes
    the document's surface temperature: the ocean's top. `layers` and `got` are changed in place, into what a
    hand-written document holds."""
    h = plan.ledger["volatile"]
    t_p = _plain(inputs["potential_temperature"])
    mantle = next(l for l in layers if l["role"] == "mantle")
    mantle["params"] = {"potential_temperature": t_p}
    mantle["composition"]["bulk_plan"]["volatile"] = {
        "H2O": h, "placed": "one ocean layer on top; hydrated mantle not modelled",
        "potential_temperature_declared": t_p,
        "lithosphere": "a layer of its own under the ocean (the Answer's lithosphere note)" if closure["kind"] == "R"
        else "zero thickness; the step at the ocean floor stands for it"}
    layers.append({"id": "ocean", "role": "ocean", "material": "h2o", "extent": {"mass_fraction": h}})
    got["potential_temperature"] = got["surface_temperature_k"]


def _own_number(layer):
    return getattr(layer.params.get("potential_temperature"), "value", layer.params.get("potential_temperature"))


#: The mantle materials the automatic lid is built for (their basal and crust stand-ins are not mantles).
NOT_MANTLE_SILICATE = ("silicate_basal_const", "silicate_crust_const")
LID_SOURCES_RESERVED = ("history",)


def _lithosphere(raw, layers, closure, jumps, got, where):
    """The automatic lithosphere (lid registration §2, owner 2026-12-22): (layers, why there is no lid or None). A body whose
    radius is solved, with one silicate mantle and both temperatures, gets a conductive lid carved out of that mantle; its
    thickness is a result, read from a named source on every pass. A declared lid is used as it stands."""
    source = None
    if "lithosphere" in raw:
        spec = _mapping(raw["lithosphere"], "lithosphere", where)
        _keys(spec, ("source",), f"{where}.lithosphere")
        if "source" not in spec:
            _no("input.missing_key", f"{where}.lithosphere", key="source")
        source = _text(spec["source"], "lithosphere.source", where)
        if source in LID_SOURCES_RESERVED:
            _no("input.lid_source_not_built", where, source=source, built=["age_law", "none"])
        _enum(source, "lithosphere.source", where, ("age_law", "none"))
    mantles = [i for i, l in enumerate(layers) if l.role == "mantle"]
    if any(l.role == "lid" and l.thermal == "conductive" for l in layers):
        if source is not None:
            _no("input.cross_field", where, rule="a declared lid beats a derived one: declare the lid or lithosphere.source",
                detail=f"lithosphere.source {source}")
        return layers, None
    if source == "none":
        return layers, "declared: lithosphere.source none"
    if closure.kind != "R":
        why = "the radius is measured: an inversion keeps no lid (owner Q3)"
        if any(bd.family(l.role) in ("ocean", "ice") for l in layers):
            why += "; the temperature step at the ocean floor stands for the lithosphere"
        return layers, why
    if len(mantles) != 1:
        return layers, "more than one mantle layer" if mantles else "no mantle layer"
    i = mantles[0]
    mantle, above = layers[i], layers[i + 1:]
    if not mantle.material.startswith("silicate") or mantle.material in NOT_MANTLE_SILICATE:
        return layers, f"the mantle's material {mantle.material} is not a silicate mantle"
    fams = [bd.family(l.role) for l in above]
    wet = bool(fams) and all(f in ("ocean", "ice") for f in fams)
    if fams and not wet and fams != ["crust"]:
        return layers, f"above the mantle lies {', '.join(l.id for l in above)}: neither one rock crust nor water"
    if mantle.thermal != "adiabatic":
        return layers, f"the mantle is declared {mantle.thermal}"
    if above:
        b = next(b for b in bd.derive_boundaries(layers) if b.name == f"{mantle.id}/{above[0].id}")
        if b.name in jumps or (b.interface and b.interface in jumps):
            return layers, "a temperature jump is declared on the mantle's upper boundary"
    if "surface_temperature_k" not in got:
        return layers, "not declared: inputs.surface_temperature_k"
    if "potential_temperature" not in got:
        return layers, "not declared: inputs.potential_temperature"
    own = _own_number(mantle)
    if wet and own is None:
        return layers, f"not declared: {mantle.id}.params.potential_temperature"
    t_p, t_s = float(own if own is not None else _value(got["potential_temperature"])), float(_value(got["surface_temperature_k"]))
    if t_s >= t_p:
        return layers, f"the surface ({t_s:g} K) is not colder than the mantle's potential temperature ({t_p:g} K)"
    regime = _value(got["tectonic_regime"]) if "tectonic_regime" in got else None
    if regime == "heat_pipe":
        return layers, "the regime is heat_pipe: no thickness law is built for it"
    from solver import legacy_materials as lm              # noqa: F401  (engine/ on sys.path)
    import eos
    if t_p >= eos.silicate_liquidus(1.0e5):
        return layers, f"the mantle's potential temperature ({t_p:g} K) is above the 1-bar silicate liquidus"
    age = float(_value(got["age_gyr"])) if "age_gyr" in got else None
    name = "lithosphere"
    while any(l.id == name for l in layers):
        name += "_"
    lid = bd.Layer(id=name, role="lid", material=mantle.material, thermal="conductive", system=mantle.system,
                   composition=mantle.composition, params=mantle.params,
                   extent=bd.Extent("derived_thickness", derived=bd.DerivedLid("age_law", age, regime)))
    if fams == ["crust"]:                                  # one conductive block in two pieces (crust step 2)
        above = (dataclasses.replace(above[0], thermal="conductive"),)
    return (*layers[:i + 1], lid, *above), None


def _own_t_pot_rules(layers, jumps, got, where):
    """Bulk water D2: `params.potential_temperature` puts a layer on its own adiabat at the pressure of its top. It needs a
    layer above that is not conductive, a surface potential temperature for that layer, and no declared jump there."""
    for j, l in enumerate(layers):
        if "potential_temperature" not in l.params:
            continue
        key = f"{l.id}.params.potential_temperature"
        if j == len(layers) - 1:
            _no("input.cross_field", where, rule="the top layer's potential temperature is inputs.potential_temperature",
                detail=key)
        up = layers[j + 1]
        if up.role == "lid" and up.thermal == "conductive" and _own_number(up) == _own_number(l):
            continue                                       # its lid lies on the same adiabat, and starts it
        if up.thermal == "conductive":
            _no("input.cross_field", where, rule="a layer under a conductive layer starts at that layer's base", detail=key)
        if "potential_temperature" not in got:
            _no("input.cross_field", where, rule="a layer's own potential temperature needs inputs.potential_temperature "
                "for the layers above it", detail=key)
        b = next(b for b in bd.derive_boundaries(layers) if b.name == f"{l.id}/{up.id}")
        both = [k for k in jumps if k in (b.name, b.interface)]
        if both:
            _no("input.cross_field", where, rule="a layer's start temperature is declared once: its own potential "
                "temperature or a jump on the boundary above it", detail=f"{key} and jumps.{both[0]}")


def _bulk_e_layers(raw, params, plan, got, where):
    led = plan.ledger
    trio = {k: raw[k] for k in TRIO if k in raw}
    by_role = {l["role"]: l for l in plan.layers}           # by role, never by stack index (W-L15-01/-02)
    mat = by_role["core"]["material"]
    core = {"id": "core", "role": "core", "material": mat}
    try:
        alloy = pt._is_alloy_record(mat, where)                # board 2-89 W1: asked of the record, never by name
    except pt._Refuse as r:
        raise _Refuse(r.refusal)
    if alloy:                                                  # Mars to the record (D2): the declared-light core
        light = pt.core_light(params, where)                   # follow-up 1 F1: the shared read; its refusal is ours
        if isinstance(light, Refusal):
            raise _Refuse(light)
        core.update(system="iron_alloy", composition={"value": light, **trio})
    wt = led["mantle_oxides_wt"]
    k = 100.0 / math.fsum(wt[c] for c in CFMASNA_SIX)          # the CFMASNa six to 100, the other six by the same k
    cf = by_role["mantle"]["composition"]["oxides_wt"]
    oxides = {c: (cf[c] if c in CFMASNA_SIX else wt[c] * k) for c in SILICATE_COMPONENTS if c in wt}
    bulk_plan = {"x_Fe": led["x_Fe"], "bulk_Fe": led["bulk_Fe"], "fe_metal_fraction": led["fe_metal_fraction"],
                 "core_mass_fraction": plan.core_mass_fraction, "residual": plan.residual,
                 "elemental_wt": {e: x * k for e, x in by_role["mantle"]["composition"]["dropped_wt"].items()
                                  if e not in SILICATE_COMPONENTS},
                 "o_check": _plain(plan.o_check) if plan.o_check is not None else "O not declared: computed"}
    comp = {"value": oxides, **trio, "source_kind": raw["source_kind"], "bulk_plan": _plain(bulk_plan)}
    comp.update({f: raw[f] for f in ("owner_direction", "anchor") if f in raw})
    mantle = {"id": "mantle", "role": "mantle", "material": "silicate_decl", "system": "silicate", "composition": comp}
    r = got.get("radius_earth")
    if isinstance(r, bd.Declared) and r.grade == "measured":          # (b2), frozen §4.6; rev 1 (68 B1)
        return [core, mantle], {"kind": "boundary_mass", "layer": "core"}
    core["extent"] = {"mass_fraction": plan.core_mass_fraction}       # (a): fully forward
    return [core, mantle], {"kind": "R"}


# ── entry points ──────────────────────────────────────────────────────────────────────────────────────────────
def validate(raw, where: str = "<body>", materials: Materials | None = None) -> bd.Body | Refusal:
    """§X1: a raw mapping → a frozen `Body`, or the first named refusal in a fixed check order. Never raises on input."""
    try:
        return _validate(raw, where, materials)
    except _Refuse as r:
        return r.refusal
    except RecursionError:
        return rf.make("input.cross_field", where, rule=f"nesting deeper than {MAX_DEPTH}", detail="document")


def _declared_or_value(v):
    return v if isinstance(v, bd.Declared) else bd.Declared(value=v)


def _validate(raw, where, materials):
    if raw is None:
        _no("input.empty", where, path=where)
    if not isinstance(raw, Mapping):
        _no("input.not_mapping", where, path=where, got_type=type(raw).__name__)
    top = SCHEMA["top"]
    _keys(raw, tuple(top), where)
    for k, s in top.items():
        if s.get("required") and k not in raw and not ("bulk" in raw and k in BULK_REPLACES):
            _no("input.missing_key", where, key=k)
    name = _text(raw["name"], "name", where)
    kind = _enum(raw["kind"], "kind", where, top["kind"]["values"])
    parent = _text(raw["parent"], "parent", where) if "parent" in raw else None
    inputs = _mapping(raw["inputs"], "inputs", where)
    ispec = SCHEMA["inputs"]
    _keys(inputs, tuple(ispec), f"{where}.inputs")
    for k, s in ispec.items():
        if s.get("required") and k not in inputs:
            _no("input.missing_key", f"{where}.inputs", key=k)
    got = {k: _input(k, v, ispec[k], f"{where}.inputs") for k, v in inputs.items()}
    cls = _value(got.get("body_class"))
    if cls in ispec["body_class"]["out_of_scope"]:
        _no("input.class_out_of_scope", where, body_class=cls, why=ispec["body_class"]["out_of_scope"][cls])
    _cross_inputs(got, where)
    if "bulk" in raw:                                       # layers S1 §2.1: bulk → today's layers and closure
        both = [k for k in BULK_REPLACES if k in raw]
        if both:
            _no("input.cross_field", where, rule="a body declares bulk: or layers:/closure:, not both (layers S1 §1.2)",
                detail=", ".join(both))
        layers_raw, closure_raw = _expand_bulk(raw["bulk"], got, where, raw["inputs"])
    else:
        layers_raw, closure_raw = raw["layers"], raw["closure"]
    layers = _layers(layers_raw, where, materials)
    closure = _closure(closure_raw, layers, "radius_earth" in got, where)
    _remainders(layers, closure, where)
    _extent_rules(layers, closure, where)
    _crust_card_rules(layers, got.get("radius_earth"), where)
    jumps = _jumps(raw.get("jumps", {}), layers, where)
    _own_t_pot_rules(layers, jumps, got, where)
    layers, no_lid = _lithosphere(raw, layers, closure, jumps, got, where)
    if any(l.thermal == "conductive" for l in layers) and "surface_temperature_k" not in got:
        _no("input.cross_field", where, rule="a conductive layer needs surface_temperature_k (R-LITHO-6)",
            detail=", ".join(l.id for l in layers if l.thermal == "conductive"))
    radius = got.get("radius_earth")
    if radius is not None:
        r = _declared_or_value(radius)
        radius = bd.Declared(value=r.value * EARTH_RADIUS_M, unit="m", grade=r.grade, source=r.source,
                             counter_evidence_searched=r.counter_evidence_searched, note=r.note,
                             band=tuple(x * EARTH_RADIUS_M for x in r.band) if r.band else None,
                             uncertainty=r.uncertainty * EARTH_RADIUS_M if r.uncertainty is not None else None,
                             uncertainty_basis=r.uncertainty_basis)
    p_s = got.get("surface_pressure_pa")
    surface = bd.SurfaceState(
        m=_value(got["mass_earth"]) * EARTH_MASS_KG,
        p_s=_value(p_s) if p_s is not None else None,
        p_s_source="declared" if p_s is not None else "material_floor",
        t_s=_value(got["surface_temperature_k"]) if "surface_temperature_k" in got else None,
        t_pot=_value(got["potential_temperature"]) if "potential_temperature" in got else None)
    by = {"solver": {}, "history": {}, "later-tools": {}}
    for k, v in got.items():
        by[ispec[k]["consumer"]][k] = v
    return bd.Body(name=name, kind=kind, parent=parent, surface=surface, layers=layers, closure=closure,
                   radius=radius, jumps=jumps, declarations=by["history"], no_lid=no_lid,
                   solver_flags={k: v for k, v in by["solver"].items() if k not in SURFACE_KEYS},
                   later_tools=by["later-tools"],
                   surface_declared={k: _declared_or_value(v) for k, v in got.items() if k in SURFACE_KEYS})


def load(path, materials=PRODUCTION) -> bd.Body | Refusal:
    """D-A7-1: the only reader of body files. Parses with the project loader, then `validate`. Never raises.
    `materials` defaults to the legacy adapter's (note 14 item 4)."""
    materials = production_materials(materials)
    where = Path(path).name
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return rf.make("input.unreadable", where, path=str(path), error=type(e).__name__)
    except UnicodeDecodeError as e:
        return rf.make("input.unreadable", where, path=str(path), error=f"not UTF-8 at byte {e.start}")
    try:
        raw = parse(text)
    except LoadError as e:
        if e.kind == "duplicate_key":
            return rf.make("input.duplicate_key", where, key=str(e.key), line=e.line)
        if e.kind == "bad_key":
            return rf.make("input.not_text", where, key=f"line {e.line} key", got=str(e.key)[:80])
        if e.kind == "bad_tag":
            return rf.make("input.not_text", where, key=f"line {e.line} tag", got=str(e.key)[:80])
        return rf.make("input.unreadable", where, path=str(path), error=e.detail)
    return validate(raw, where, materials)


def load_all(paths, materials: Materials | None = None) -> dict:
    """Each file on its own (W-L10-04): a bad file refuses by its own name and never breaks another's load.
    Two files with one `name` are both refused (input.duplicate_name)."""
    out = {str(p): load(p, materials) for p in sorted(map(str, paths))}
    names = {}
    for p, b in out.items():
        if isinstance(b, bd.Body):
            names.setdefault(b.name, []).append(p)
    for n, ps in names.items():
        if len(ps) > 1:
            for p in ps:
                out[p] = rf.make("input.duplicate_name", Path(p).name, name=n, paths=[Path(x).name for x in ps])
    return out
