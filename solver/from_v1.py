# 옛 천체 파일(v1) 변환기 — 오늘의 bodies/*.yaml 을 층 목록(v2)으로 옮기고, 옮기며 고친 것을 이름 붙은 메모로 남긴다 (D-A2-6/7, c8 메모 1).
"""v1 → v2 body conversion (`rewrite/phase1-design.frozen.md` D-A2-6, D-A2-7; `rewrite/phase1-impl-c8.frozen.md`
post-freeze note 1).

`load_v1(path)` reads a v1 body file the way the old engine does (PyYAML `safe_load`, YAML 1.1: that is v1's own
grammar), maps it to a v2 raw document with `from_v1`, and validates that with `validate.validate`. It returns
`(Body | Refusal, aside)`. `aside` holds what is not body input: the v1 `expected:`, `transfers:` and `units:`
sections, for the comparator and run.py-style checks.

`check_v1` judges every value of the file by the schema's table of kinds (`validate._input`) before any is
used; the layer engine's reader (engine/body_stack.py) parses with `read_document` and judges with the same function.

Every change the conversion makes to a v1 value or shape is a typed `Note` on the Body; nothing is changed silently.
A v1 body whose layer list would need a solve (the old inversion axis) and is not in the fixed table is refused.
"""
from __future__ import annotations

import copy
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

import yaml

from solver import refusals as rf
from solver import validate as vd
from solver.body import Body
from solver.result import Note, Refusal, freeze
from solver.yamlio import load_data

PRESETS = load_data(Path(__file__).resolve().parent / "data" / "presets.yaml")


def thaw(x):
    """A frozen data value as plain dicts and lists (the v2 raw document is plain data)."""
    if isinstance(x, Mapping):
        return {k: thaw(v) for k, v in x.items()}
    if isinstance(x, tuple):
        return [thaw(v) for v in x]
    return x

#: interior.LIGHT_ELEMENT_PINS at 097a8aa3 (interior.py:5838–5839): the owner box's fixed O · C ends (R-CLE-6).
LIGHT_ELEMENT_PINS = freeze({"box_floor": {"O": 0.01, "C": 0.005}, "box_ceiling": {"O": 0.04, "C": 0.014}})
#: The components a v1 core_light_elements may name (owner 12-08, Mars-to-record note 3, iron-alloy note 6): S, O and C.
#: H and Ni go on the record only in the native form; a v1 file naming them is refused by the key's kind, by name.
V1_CORE_LIGHT = vd.SCHEMA["v1_layer_keys"]["core_light_elements"]["components"]
#: porosity.P_LAB_MAX at 097a8aa3 (porosity.py:84): the compaction experiments' highest pressure (Durham+ 2005). The
#: old porous-rock inversion reads the porosity law only below it (interior.py:5180–5236; c8 note 1 §2 (a)).
P_LAB_MAX_PA = 150.0e6
#: Classes the old engine refuses before any solve (FLUID_CLASSES, interior.py:4033, checked :4149) and classes it can
#: invert (INFERABLE_CLASSES, :5826, checked :6181).
FLUID_CLASSES = ("brown_dwarf", "star")
INFERABLE_CLASSES = ("rocky", "moon", None)

#: Mantle and declared-core material ids the adapter builds from (system, composition) (c8 note 1 §3a; b9 S7).
CORE_LIGHT_MATERIAL = "fe_alloy_2a"          # Mars to the record (D1): the iron-alloy record, not the retired builder
MANTLE_DECL_MATERIAL = "silicate_decl"
BASAL_MATERIAL = "silicate_basal_const"
CRUST_MATERIAL = "silicate_crust_const"     # crust step 1 (rewrite/layers/crust-s1-prereg.frozen.md)

#: v1 keys the conversion turns into layers or the closure; every other v1 input key is carried as a v2 input.
LAYER_KEYS = ("composition_intent", "core_mass_fraction", "core_material", "ice_mass_fraction",
              "lithosphere_thickness_km", "mantle_composition", "core_light_elements", "light_element_fixing",
              "core_plus_layer_radius_km", "basal_layer_thickness_km", "basal_layer_density",
              "crust_thickness_km", "crust_density", "crust_inversion_x0", "crust_inversion_x0_records")
#: v1 unit spellings mapped to the schema's (D-A2-7). The prose unit is matched exactly, never by pattern.
UNIT_ALIASES = freeze({"dimensionless": "1",
                       "Fe#(=100·Fe/(Fe+Mg), 몰비) — 0–100 이지 0–1 이 아니다": "Fe#, molar, 0–100"})


_Refuse, _no = vd._Refuse, vd._no


class NoKind(Exception):
    """A reader asked for a key the table of kinds does not have: a defect in the code, never a refusal of the file."""


class Inputs(Mapping):
    """Checked inputs. A key without a declared kind raises `NoKind`, read, asked for with a default or tested for
    presence, so no reader can use a value the table did not judge (board 2-91)."""

    def __init__(self, data, specs, path="inputs"):
        self._data, self._specs, self._path = data, specs, path

    def _ask(self, key):
        if key not in self._specs:
            raise NoKind(f"{self._path}.{key} has no kind in the schema")

    def __getitem__(self, key):
        self._ask(key)
        return self._data[key]

    def __contains__(self, key):
        self._ask(key)
        return key in self._data

    def __iter__(self):
        return iter(self._data)

    def __len__(self):
        return len(self._data)

    def record(self, key):
        """The record under `key` as `Inputs` of its own fields, or None when it is not declared."""
        if key not in self:
            return None
        spec = self._specs[key]
        return Inputs(self._data[key], {**spec["fields"], **{m: {"shape": "text"} for m in spec.get("meta", ())}},
                      f"{self._path}.{key}")


def input_specs(layer_engine=False) -> dict:
    """Every key a v1 file may have under `inputs`, with its kind; `layer_engine` adds what only that reader takes."""
    specs = {**vd.SCHEMA["inputs"], **vd.SCHEMA["v1_layer_keys"]}
    if layer_engine:
        only = vd.SCHEMA["layer_engine_only"]
        specs.update(only["inputs"])
        for k, more in only["extra_fields"].items():
            specs[k] = {**specs[k], "extra_fields": {**specs[k]["extra_fields"], **more}}
    return specs


def _sulphur(inp, where):
    """The four rules of a v1 core's sulphur beyond its kind (board 2-91 item 5; the fit on another element is the
    kind's). A missing flag means nothing: the value alone says what is fitted."""
    cle = inp.get("core_light_elements")
    if cle is None:
        return
    s = cle["value"].get("S")
    if "fit" in cle and cle["fit"] != (s == "fit"):
        _no("input.cross_field", where, rule="core_light_elements.fit agrees with core_light_elements.value",
            detail=f"core_light_elements.fit is {cle['fit']}, core_light_elements.value.S is {s!r}")
    if s not in (None, "fit") and "crust_inversion_x0" in inp:
        _no("input.cross_field", where, rule="a declared S does not go with crust_inversion_x0",
            detail=f"core_light_elements.value.S is {s!r}; crust_inversion_x0 was found for a fitted S and would replace it "
                   "(board 2-92)")


def check_v1(doc, where, layer_engine=False) -> Inputs:
    """The whole v1 document judged by the table of kinds, before any value is used: its `inputs`, or a `_Refuse`.
    It judges only: every value stays as the file has it."""
    if doc is None:
        _no("input.empty", where, path=where)
    if not isinstance(doc, Mapping):
        _no("input.not_mapping", where, path=where, got_type=type(doc).__name__)
    unknown = sorted(map(str, set(doc) - {"name", "kind", "parent", "inputs", "units", "expected", "transfers"}))
    if unknown:
        _no("input.v1_unmapped", where, key=unknown[0], detail="unknown v1 top-level section")
    if not isinstance(doc.get("inputs"), Mapping):
        _no("input.v1_unmapped", where, key="inputs", detail="v1 inputs is not a mapping")
    if not isinstance(doc.get("units"), (Mapping, type(None))):
        _no("input.v1_unmapped", where, key="units", detail="v1 units is not a mapping")
    for k in ("name", "kind", "parent"):
        if k in doc and not (k == "parent" and doc[k] is None):          # parent: null = a free-floating body
            vd._input(k, doc[k], vd.SCHEMA["top"][k], where)
    specs, at = input_specs(layer_engine), f"{where}.inputs"
    vd._keys(doc["inputs"], tuple(specs), at)
    for k, v in doc["inputs"].items():
        vd._input(k, v, specs[k], at)
    units = doc.get("units") or {}
    vd._keys(units, tuple(specs), where, "units")
    for k, u in units.items():
        vd._text(u, f"units.{k}", where)
    inp = Inputs(dict(doc["inputs"]), specs)
    _sulphur(inp, at)
    return inp


def _val(x):
    return x.get("value") if isinstance(x, Mapping) else x


def _schema_unit(key):
    return input_specs()[key].get("unit")


def _units(doc, inputs, where, notes):
    units = doc.get("units") or {}
    for key, u in units.items():
        want = _schema_unit(key)
        got = UNIT_ALIASES.get(u, u)
        if got != u:
            notes.append(Note("v1_unit_alias", f"v1 unit «{u}» of {key} read as the schema unit «{got}»",
                              {"key": key, "v1": u, "schema": got}))
        if want is not None and got != want:
            _no("input.unit_mismatch", where, key=key, got=str(u), expected=str(want))
    for key, v in inputs.items():
        want = _schema_unit(key)
        if key not in units and want not in (None, "1") and isinstance(_val(v), (int, float)) \
                and not isinstance(_val(v), bool):
            notes.append(Note("v1_unit_assumed", f"{key} has no v1 unit; the schema unit «{want}» is assumed",
                              {"key": key, "schema": want}))


def _block(v1: Mapping, key, notes, drop=()) -> dict:
    """A v1 block as a v2 block: `uncertainty_km` → `uncertainty` (basis «±»), listed v1-only fields dropped."""
    out = {k: thaw(copy.deepcopy(x)) for k, x in v1.items() if k not in drop and k != "uncertainty_km"}
    for k in drop:
        if k in v1:
            notes.append(Note("v1_field_dropped", f"{key}.{k} dropped: v1-only, carried by the v2 shape",
                              {"key": key, "field": k}))
    if "uncertainty_km" in v1:
        out["uncertainty"], out["uncertainty_basis"] = v1["uncertainty_km"], "±"
        notes.append(Note("v1_uncertainty", f"{key}.uncertainty_km read as uncertainty ± in km",
                          {"key": key, "value": v1["uncertainty_km"]}))
    return out


def _preset_layers(inp, where, notes):
    """Declared branch (old `_solve_declared`): the preset's layers, with declared fields winning (R-PO-1..3)."""
    intent = inp.get("composition_intent")
    if intent is None:
        _no("input.v1_unmapped", where, key="core_mass_fraction",
            detail="core_mass_fraction without composition_intent (the old solve refuses composition None)")
    if intent not in PRESETS or intent == "not_expanded" or "layers" not in PRESETS[intent]:
        _no("input.v1_unmapped", where, key="composition_intent",
            detail=f"preset {intent!r} has no registered layer list")
    layers = thaw(PRESETS[intent]["layers"])
    core = layers[0]
    for key, field, now in (("core_mass_fraction", "extent", core["extent"]["mass_fraction"]),
                            ("core_material", "material", core["material"])):
        if key in inp:
            got = _val(inp[key])
            if got != now:
                notes.append(Note("preset_override", f"`composition_intent` '{intent}' 의 `{key}` {now} 을 선언 {got} 이 "
                                  "덮음 — 선언이 이긴다(규칙)", {"intent": intent, "key": key, "preset": now,
                                                               "declared": got}))
            if field == "extent":
                core["extent"] = {"mass_fraction": got}
            else:
                core["material"] = got
    if _val(inp.get("ice_mass_fraction")):
        _no("input.v1_unmapped", where, key="ice_mass_fraction", detail="an ice layer on the declared branch")
    for key in ("mantle_composition", "core_light_elements", "core_plus_layer_radius_km"):
        if key in inp:
            _no("input.v1_unmapped", where, key=key, detail="not on the declared branch at 097a8aa3")
    return layers


def _lid(inp, layers, notes):
    """`lithosphere_thickness_km` → a conductive lid layer below the surface (R-LITHO-2/3, c8 note 1 §3)."""
    blk = inp["lithosphere_thickness_km"]
    mantle_material = layers[-1]["material"]
    layers.append({"id": "lithosphere", "role": "lid", "material": mantle_material, "thermal": "conductive",
                   "extent": {"depth_from_surface": _block(blk, "lithosphere_thickness_km", notes)
                              if isinstance(blk, Mapping) else blk}})
    notes.append(Note("v1_lid_layer", "lithosphere_thickness_km becomes a conductive lid layer of the mantle material",
                      {"material": mantle_material}))


def _crust(inp, layers, where, notes):
    """`crust_thickness_km` + `crust_density` → the crust card's layer on top (crust step 1, crust-s1-prereg.frozen.md
    §1): conductive when a lid was appended below it (its thermal treatment follows the body), else adiabatic."""
    for k in ("crust_thickness_km", "crust_density"):
        if k not in inp:
            _no("input.v1_unmapped", where, key=k,
                detail="crust_thickness_km and crust_density are declared together (crust step 1)")
    thick, dens = inp["crust_thickness_km"], inp["crust_density"]
    lid_below = bool(layers) and layers[-1].get("role") == "lid"
    layer = {"id": "crust", "role": "crust", "material": CRUST_MATERIAL,
             "extent": {"depth_from_surface": _block(thick, "crust_thickness_km", notes)
                        if isinstance(thick, Mapping) else thick},
             "params": {"density": _block(dens, "crust_density", notes) if isinstance(dens, Mapping) else dens}}
    if lid_below:
        layer["thermal"] = "conductive"
    layers.append(layer)
    notes.append(Note("v1_crust_layer", "crust_thickness_km + crust_density become the crust card's top layer ("
                      + ("conductive, over the lid" if lid_below else "adiabatic, gradient from the layer below") + ")",
                      {"material": CRUST_MATERIAL, "thermal": "conductive" if lid_below else "adiabatic"}))


#: the record-route x₀ block (crust record-route registration D1-a, §1.1; note 1 B): the record route's own crust-free
#: closure value, with the view stamp of the solve (i) it came from
X0_RECORDS = "crust_inversion_x0_records"


def _crust_x0(name, inp, layers, where, notes, silicate_records=False, axis=None):
    """Crust step 3 Part B (crust-s3-prereg.frozen.md): x₀, the body's no-crust closure value from solver/crust_x0.py,
    becomes the core's declared value (Mars: composition S; Venus: the core's mass_fraction), and the closure moves to
    the mantle's density factor k (`params.density_factor: fit`). from_v1 stays a loader: it runs no solve.
    With `silicate_records` (crust record-route D1-a, note 1 B) the record route's block `crust_inversion_x0_records`
    is mapped instead; the mantle's fit marker then carries the route and the block's view stamp as structured fields,
    which the solve's entry guard compares with the loaded registry.
    R-mid (crust record-route note 4): the marker also carries solve (i)'s closure, `x0_axis` (the inversion row's
    closure, `axis`) and `x0_axis_range` (its schema range), so the guard can rebuild solve (i)'s body. A record-route
    block that is absent, or has no view stamp, no longer refuses here (a malformed stamp still does): the marker then
    has no `x0_views`, the core holds the legacy block's x₀ as a placeholder, and the guard refuses (strict) or
    recomputes (ordinary) before any solve reads it. (Leaving the core unset would refuse Venus at validation, two
    remainder layers, and would leave Mars a valid body at its composition's default S.)"""
    blk = inp["crust_inversion_x0"]
    marker = "fit"
    if silicate_records:
        rec = inp.get(X0_RECORDS)
        views = rec.get("views") if isinstance(rec, Mapping) else None
        marker = {"value": "fit", "x0_route": "records", "x0_axis": dict(axis),
                  "x0_axis_range": vd.closure_default(axis["kind"], axis.get("name"))}
        if views is not None:                   # well formed by its kind (rule crust_x0_route); an absent stamp is missing
            blk = rec
            marker["x0_views"] = dict(views)
    x0 = _val(blk)
    core = next(l for l in layers if l["id"] == "core")
    mantle = next(l for l in layers if l["id"] == "mantle")
    if name == "Mars":
        comp = core["composition"]
        val = dict(comp["value"]) if isinstance(comp, Mapping) and "value" in comp else dict(comp)
        val["S"] = float(x0)
        if isinstance(comp, Mapping) and "value" in comp:
            comp["value"] = val
        else:
            core["composition"] = val
        where_x0 = "core composition S"
    elif name == "Venus":
        core["extent"] = {"mass_fraction": float(x0)}
        where_x0 = "core mass_fraction"
    else:
        _no("input.v1_unmapped", where, key="crust_inversion_x0",
            detail="crust step 3 maps x₀ for Mars and Venus only")
    mantle.setdefault("params", {})["density_factor"] = marker
    src = blk.get("source") if isinstance(blk, Mapping) else None
    placeholder = silicate_records and "x0_views" not in marker
    key = X0_RECORDS if silicate_records and not placeholder else "crust_inversion_x0"
    notes.append(Note("v1_crust_x0", f"{key} {x0!r} becomes the declared {where_x0}; the closure moves to "
                      "mantle.density_factor (crust step 3: the mantle absorbs the crust's deficit)"
                      + (f"; {X0_RECORDS} is absent or has no view stamp, so this is a placeholder the solve's "
                         "x₀ guard refuses (strict) or replaces (R-mid, crust record-route note 4)" if placeholder else ""),
                      {"x0": x0, "axis": where_x0, "source": src, "route": "records" if silicate_records else "legacy",
                       **({"placeholder": True} if placeholder else {})}))
    return {"kind": "composition", "layer": "mantle", "name": "density_factor"}


def _venus(inp, where, notes):
    return ([{"id": "core", "role": "core", "material": "fe_prem"},
             {"id": "mantle", "role": "mantle", "material": "silicate"}],
            {"kind": "boundary_mass", "layer": "core"})


def _dante(inp, where, notes):
    if _val(inp.get("ice_mass_fraction")) != 0.0:
        _no("input.v1_unmapped", where, key="ice_mass_fraction", detail="the fixed table's Dante row assumes ice 0")
    notes.append(Note("v1_ice_excluded", "ice_mass_fraction 0.0: no ice layer (it selects the porosity axis in the "
                      "old rule)", {"key": "ice_mass_fraction"}))
    cap = {"value": P_LAB_MAX_PA, "grade": "literature", "source": "porosity.P_LAB_MAX at 097a8aa3 (porosity.py:84), "
           "the compaction experiments' highest pressure, Durham+ 2005",
           "counter_evidence_searched": "the old inversion also built the uncapped envelope (interior.py:5130 ff.) and "
           "judged on the conservative side; v2 carries the capped law only (c8 note 1 §2, r2 non-blocking)"}
    return ([{"id": "rock", "role": "mantle", "material": "silicate",
              "params": {"initial_porosity": "fit", "porosity_p_cap": cap}}],
            {"kind": "composition", "layer": "rock", "name": "initial_porosity"})


def _mars(inp, where, notes):
    cle = inp.get("core_light_elements")
    cplr = inp.get("core_plus_layer_radius_km")
    thick = inp.get("basal_layer_thickness_km")
    dens = inp.get("basal_layer_density")
    mc = inp.get("mantle_composition")
    for key, x in (("core_light_elements", cle), ("core_plus_layer_radius_km", cplr), ("basal_layer_thickness_km", thick),
                   ("basal_layer_density", dens), ("mantle_composition", mc)):
        if x is None:
            _no("input.v1_unmapped", where, key=key, detail="not declared, and the fixed table's Mars row needs it")
    comp = _val(cle)
    pin = next((n for n, oc in LIGHT_ELEMENT_PINS.items() if comp.get("O") == oc["O"] and comp.get("C") == oc["C"]), None)
    fix = _val(inp.get("light_element_fixing"))
    if fix is not None and fix != pin:
        _no("input.cross_field", where, rule="light_element_fixing agrees with core_light_elements (R-CLE-4)",
            detail=f"fixing {fix!r}, O·C point to {pin!r}")
    if fix is not None:
        notes.append(Note("v1_fixing_checked", f"light_element_fixing «{fix}» agrees with core_light_elements; dropped",
                          {"pin": pin}))
    r_top = _val(cplr)
    r_core = r_top - _val(thick)
    notes.append(Note("v1_core_radius_derived", f"core boundary r = {r_top} − {_val(thick)} = {r_core} km "
                      "(core_plus_layer_radius_km − basal_layer_thickness_km; b9's shared sentence, D-A2-8)",
                      {"r_top_km": r_top, "thickness_km": _val(thick), "r_core_km": r_core}))
    layers = [{"id": "core", "role": "core", "material": CORE_LIGHT_MATERIAL, "system": "iron_alloy",
               "composition": _block(cle, "core_light_elements", notes, drop=("fit",)),
               "extent": {"radius_from_centre": r_core}},
              {"id": "basal", "role": "basal_layer", "material": BASAL_MATERIAL,
               "extent": {"radius_from_centre": _block(cplr, "core_plus_layer_radius_km", notes)},
               "params": {"density": _block(dens, "basal_layer_density", notes),
                          "thickness_km": _block(thick, "basal_layer_thickness_km", notes)}},
              {"id": "mantle", "role": "mantle", "material": MANTLE_DECL_MATERIAL, "system": "silicate",
               # the v1 grade and source are carried verbatim: «measured» = a paper's value for this body, and the
               # grade is never upgraded (phase-2 impl note 2 item 5)
               "composition": {**_block(mc, "mantle_composition", notes), "source_kind": "measured"}}]
    if _val(thick) == 0:                     # R-BL-7: 0 means «no basal layer»; v2 refuses a zero extent (note 14 item 1)
        layers = [l for l in layers if l["id"] != "basal"]
        notes.append(Note("v1_field_dropped", "basal_layer_thickness_km 0: no basal layer (R-BL-7); the core reaches "
                          "core_plus_layer_radius_km", {"key": "basal_layer_thickness_km"}))
    return layers, {"kind": "composition", "layer": "core", "name": "S"}


#: The layer-forming keys each branch consumes; any other layer-forming key present is refused.
BRANCH_KEYS = freeze({
    "declared": ("composition_intent", "core_mass_fraction", "core_material", "ice_mass_fraction",
                 "lithosphere_thickness_km", "crust_thickness_km", "crust_density"),
    "Venus": ("lithosphere_thickness_km", "crust_thickness_km", "crust_density", "crust_inversion_x0",
              "crust_inversion_x0_records"),
    "Dante (fixture)": ("ice_mass_fraction", "lithosphere_thickness_km", "crust_thickness_km", "crust_density"),
    "Mars": ("mantle_composition", "core_light_elements", "light_element_fixing", "core_plus_layer_radius_km",
             "basal_layer_thickness_km", "basal_layer_density", "lithosphere_thickness_km", "crust_thickness_km",
             "crust_density", "crust_inversion_x0", "crust_inversion_x0_records"),
})

#: The old engine's inversion axis per v1 body, from the Mac run at 097a8aa3 (c8 note 1 §2). Re-checked against
#: O1 when the PC capture lands; a mismatch is a STOP.
INVERSION_TABLE = MappingProxyType({"Venus": _venus, "Dante (fixture)": _dante, "Mars": _mars})


def from_v1(doc, where: str = "<v1>", silicate_records: bool = False):
    """A v1 document → (v2 raw document, notes, aside), or a Refusal. Never raises on input: `check_v1` judges every
    value first, so an error after it is a defect in the code and is seen (board 2-91). `silicate_records`: map the
    record route's x₀ block on a crusted inversion body (crust record-route D1-a); a no-op on every other body."""
    try:
        return _from_v1(doc, where, silicate_records)
    except _Refuse as r:
        return r.refusal


def _from_v1(doc, where, silicate_records=False):
    inp = check_v1(doc, where)
    notes: list = []
    aside = {k: doc[k] for k in ("expected", "transfers", "units") if k in doc}
    for k in ("expected", "transfers"):
        if k in doc:
            notes.append(Note("v1_aside", f"v1 `{k}:` is not body input; returned beside the Body", {"section": k}))
    _units(doc, inp, where, notes)
    cls = inp.get("body_class")
    if cls in FLUID_CLASSES:
        _no("input.class_out_of_scope", where, body_class=cls,
            why=vd.SCHEMA["inputs"]["body_class"]["out_of_scope"][cls])
    declared = inp.get("composition_intent") is not None or inp.get("core_mass_fraction") is not None
    if not declared and cls not in INFERABLE_CLASSES:
        _no("input.composition_undeclared", where, body_class=str(cls),
            looked_for="`composition_intent` · `core_mass_fraction`")
    if declared:
        layers = _preset_layers(inp, where, notes)
        closure = {"kind": "R"}
    else:
        row = INVERSION_TABLE.get(doc.get("name"))
        if row is None:
            _no("input.v1_unmapped", where, key="composition",
                detail="the inversion axis needs a solve (core, ice or porosity); declare the closure")
        layers, closure = row(inp, where, notes)
    if "crust_inversion_x0" in inp:          # crust step 3: refused by name before the branch's unused-key rule
        if declared:
            _no("input.cross_field", where, rule="crust_inversion_x0 is for an inversion body (crust step 3)",
                detail="this body closes on R")
        if "crust_thickness_km" not in inp:
            _no("input.cross_field", where, rule="crust_inversion_x0 needs a declared crust (crust step 3)",
                detail="no crust_thickness_km")
    used = BRANCH_KEYS["declared" if declared else doc.get("name")]
    unused = sorted(k for k in LAYER_KEYS if k in inp and k not in used)
    if unused:                 # a layer-forming key this branch would not consume is refused, never dropped (r2)
        _no("input.v1_unmapped", where, key=unused[0], detail="a layer-forming v1 key this branch does not consume")
    if "lithosphere_thickness_km" in inp:
        if not declared:
            _no("input.v1_unmapped", where, key="lithosphere_thickness_km",
                detail="a lid on an inversion body is refused through phase 1 (R-LITHO-6, owner Q3)")
        _lid(inp, layers, notes)
    if "crust_thickness_km" in inp or "crust_density" in inp:
        _crust(inp, layers, where, notes)
    if X0_RECORDS in inp and "crust_inversion_x0" not in inp:   # the record block rides beside the legacy one
        _no("input.cross_field", where, rule=f"{X0_RECORDS} needs crust_inversion_x0 (crust record-route D1-a)",
            detail="the record-route block is declared beside the legacy block, never alone")
    if "crust_inversion_x0" in inp:
        closure = _crust_x0(doc.get("name"), inp, layers, where, notes, silicate_records, closure)
    raw = {"name": doc.get("name"), "kind": doc.get("kind"),
           "inputs": {k: v for k, v in inp.items() if k not in LAYER_KEYS},
           "layers": layers, "closure": closure}
    if "parent" in doc:
        if doc["parent"] is None:
            notes.append(Note("v1_null_parent", "parent: null read as absent (a free-floating body)", {}))
        else:
            raw["parent"] = doc["parent"]
    return raw, notes, aside


class _V1Duplicate(Exception):
    def __init__(self, key, line):
        super().__init__(key)
        self.key, self.line = key, line


class _V1Loader(yaml.SafeLoader):
    """PyYAML's SafeLoader (v1's own YAML 1.1 grammar: `017` is octal, `1:30` sexagesimal, as the old engine reads it),
    plus one rule: a repeated mapping key is refused, never last-wins (P1R-G4-R-05, D-A7-2; r2's condition 2 keeps the
    scalars as they are)."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _v in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                hashable = hash(key) is not None
            except TypeError:
                hashable = False
            if hashable and key in seen:
                raise _V1Duplicate(key, key_node.start_mark.line + 1)
            if hashable:
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


#: board M (prereg-M-switch §1): the solver-side mantle route per shipped body file, repo-relative key → legacy|records
SILICATE_ROUTES = Path(__file__).resolve().parent / "data" / "silicate_routes.yaml"
_REPO = Path(__file__).resolve().parent.parent          # the solver's own tree root (as fall_sets.REPO)


def silicate_route(body_path, routes=None):
    """Board M: True iff the route file names `body_path` with `records`; a Refusal (input.silicate_route) for a bad file.
    The key is the resolved path made relative to the solver's tree, so absolute, cwd-relative and worktree spellings
    agree; a path outside REPO/engine/bodies (a temp copy, a symlink resolving outside) is no key → False (legacy).
    The whole file is validated on every lookup (fail-closed, 64 n1): one bad value or stale key refuses every
    body's lookup, Earth's included. `routes` (a mapping or a file path) replaces the shipped file, for tests only."""
    where = str(SILICATE_ROUTES.name)
    if routes is None or not isinstance(routes, Mapping):
        src = Path(routes) if routes is not None else SILICATE_ROUTES
        where = src.name
        try:
            doc = yaml.safe_load(src.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, yaml.YAMLError) as e:
            return rf.make("input.silicate_route", where, path=str(src), why=f"unreadable: {type(e).__name__}")
        routes = (doc or {}).get("routes") if isinstance(doc, dict) else None
        if not isinstance(routes, Mapping):
            return rf.make("input.silicate_route", where, path=str(src), why="no «routes» mapping")
    bodies = _REPO / "engine" / "bodies"
    for k, v in routes.items():
        if v not in ("legacy", "records"):
            return rf.make("input.silicate_route", where, path=str(k), why=f"value {v!r} is not legacy|records")
        f = _REPO / str(k)
        if not (f.parent == bodies and f.is_file()):
            return rf.make("input.silicate_route", where, path=str(k), why="not an existing engine/bodies file")
    try:
        key = Path(body_path).resolve().relative_to(_REPO).as_posix()
    except ValueError:
        return False
    return routes.get(key) == "records"


def load_v1(path, materials=vd.PRODUCTION, registry=None, silicate_records=False):
    """Read a v1 body file, convert it and validate it: `(Body | Refusal, aside)`. `materials` defaults to the legacy
    adapter's, reading record ids from `registry` when the run has loaded one (phase-1 design note 14 item 4).
    `silicate_records`: the solve's route (crust record-route D1-a, note 1 B): on, a crusted inversion body maps its
    record-route x₀ block; off, byte-identical to before. The view stamp is compared at solve entry, not here."""
    materials = vd.production_materials(materials, registry)
    where = Path(path).name
    doc = read_document(path)
    if isinstance(doc, Refusal):
        return doc, {}
    try:
        out = from_v1(doc, where, silicate_records)
    except RecursionError:
        return rf.make("input.unreadable", where, path=str(path), error="nesting too deep"), {}
    if isinstance(out, Refusal):
        return out, {}
    raw, notes, aside = out
    core = _val(doc["inputs"].get("core_material"))         # an unknown word is refused at its place in the file (55, B9)
    if core is not None and materials is not None and core not in vd.BUILT_MATERIALS and not materials.known(core):
        return rf.make("input.unknown_material", f"{where}.inputs.core_material", layer_id="core", material=core), {}
    body = vd.validate(raw, where, materials)
    if isinstance(body, Body):
        body = replace(body, notes=tuple(notes))
    return body, aside


def read_document(path):
    """The parsed v1 file, or a Refusal: the one parser of v1 files, the layer engine's too (board 2-91)."""
    where = Path(path).name
    try:
        return yaml.load(Path(path).read_text(encoding="utf-8"), Loader=_V1Loader)
    except _V1Duplicate as e:
        return rf.make("input.duplicate_key", where, key=str(e.key), line=e.line)
    except OSError as e:
        return rf.make("input.unreadable", where, path=str(path), error=type(e).__name__)
    except UnicodeDecodeError as e:
        return rf.make("input.unreadable", where, path=str(path), error=f"not UTF-8 at byte {e.start}")
    except yaml.YAMLError as e:
        return rf.make("input.unreadable", where, path=str(path), error=str(e).splitlines()[0][:160])
    except (RecursionError, ValueError, TypeError) as e:
        return rf.make("input.unreadable", where, path=str(path), error=f"{type(e).__name__}: {str(e)[:120]}")
