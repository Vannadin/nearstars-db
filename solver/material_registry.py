# 물질 등록부 — solver/materials/*.yaml 을 읽어 스키마와 적재 규칙으로 검사하고 등록부를 짓는다; 어긋나면 이름 붙은 적재 멈춤 (phase-2 등록 P2)
"""The material registry (rewrite/phase2-impl.frozen.md P2; design D-M1, D-M2, D-P1, note 1 item 3).

`load()` reads every record under `solver/materials/` (the schema file excepted), checks it against the P1 schema and
the load rules, and returns a `Registry`, or a `LoadStop` naming the first rule a record breaks. Nothing is
hand-listed and nothing raises on a bad record: a STOP is a value with an id and evidence, as a refusal is.

Load rules:
- the schema's closed key lists, required keys and shapes (`material.unknown_key`, `material.missing_key`,
  `material.bad_shape`); the record id equals its file stem;
- D-M2: every phase has a field and a window; where the field passes a finite window edge, that edge declares a band
  or a refusal (`material.edge_undeclared`). Both are allowed; declaring neither is the STOP. A field given only by
  curves is taken as unbounded, so each finite edge must be declared;
- every band states its error's origin (the schema requires `origin`);
- γ has its own window: each thermal set lies inside `gamma_window` (`material.gamma_window`). There is no fallback
  field, so a record carrying one stops as an unknown key;
- the citation form (note 1 item 3): exactly one of cache (with page, where and a 64-hex sha256), `name@version`, or
  `doi:10.…` (`material.bad_cite`). A cache cite's sha256 must match a row of the tracked source manifest
  `solver/materials/sources.yaml` (impl note 3 C3, `material.unregistered_source`). Load never opens the paper cache:
  it is git-ignored, and a host without it must still load. Existence and hash against the file are a P4 test;
- kinds (D-P1): a branched record declares one boundary per adjacent phase pair, naming its phases; a hand-over record
  declares its joins (`material.kind_rule`).
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from solver.yamlio import LoadError, load_data, parse
from solver.result import freeze
from solver import signs as sg                 # NaN is never a sign (pc/ea-f13b/nanbisect/plan.md)

MATERIALS_DIR = Path(__file__).resolve().parent / "materials"
SCHEMA = load_data(MATERIALS_DIR / "schema.yaml")
#: The tracked source manifest (impl note 3 C3): one row per registered PDF, keyed by sha256.
MANIFEST = MATERIALS_DIR / "sources.yaml"
NOT_RECORDS = ("schema.yaml", "sources.yaml")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_LIB = re.compile(r"^[A-Za-z][\w.-]*@[0-9][\w.+-]*$")
_DOI = re.compile(r"^doi:10\.\d{4,9}/\S+$")
#: forms that read γ and dT/dP from their own form, so they carry no thermal sets and no gamma_window (68 on 6c7bb337;
#: impl note 9; the assemblage kind reads its table, silicate record registration §3.2; alloy_mix derives γ from its
#: rule, iron-alloy record registration §1.1)
OWN_THERMAL_FORMS = ("library", "evaluator", "table", "assemblage", "layer_density", "handover", "fit_table", "alloy_mix")
#: forms whose view needs context outside the record (a compact table; a layer param and the overlying view; the
#: layer's composition for alloy_mix): P4's walkers and the materials CLI list such records by name and leave them to
#: their own suites (silicate Q6; iron-alloy record: solver/tests/test_alloy_mix.py)
CONTEXT_FORMS = ("assemblage", "layer_density", "handover", "fit_table", "alloy_mix")
#: where a layer_density phase takes dT/dP: the overlying assemblage view (the basal record, silicate Q6) or the next
#: layer inward's view (the crust record, crust record-route registration §1 (a1), D2-b)
LAYER_DENSITY_FROM = ("overlying_assemblage", "underlying_layer")
_EDGES = (("p_min", "p_min", "lower"), ("p_max", "p_max", "upper"), ("t_min", "t_min", "lower"),
          ("t_max", "t_max", "upper"))

#: The load STOP ids: (evidence fields, how to fix). A STOP is data, never an exception; the fix text is what the
#: checker prints after «what is wrong» (impl note 3 C2: field / what is wrong / how to fix).
STOPS = MappingProxyType({
    "material.placeholder": (("file", "path", "text"),
                             "Replace the scaffold's FILL placeholder with the value from your source."),
    "material.unreadable": (("file", "detail"),
                            "Fix the YAML syntax at the line named; duplicate keys are not allowed."),
    "material.unknown_key": (("file", "path", "key", "allowed"),
                             "Remove the key or correct its spelling to one of the allowed keys (solver/materials/schema.yaml)."),
    "material.missing_key": (("file", "path", "key"),
                             "Add the key; the scaffold (`python -m solver.materials new`) lists every required key."),
    "material.bad_shape": (("file", "path", "expected", "got"),
                           "Give the value in the expected form (number in SI, text, one of the listed values, or a list)."),
    "material.id_mismatch": (("file", "id"),
                             "Make `id` equal to the file name without .yaml, or rename the file."),
    "material.duplicate_id": (("file", "id"),
                              "Two files declare the same id; rename one."),
    "material.edge_undeclared": (("file", "phase", "edge"),
                                 "The stability field reaches past this window edge: declare `edges.<edge>` as "
                                 "{refusal: input.material_out_of_data} or as a band with form, error, grade and origin."),
    "material.edge_both": (("file", "phase", "edge"),
                           "An edge is either a refusal or a band; keep one."),
    "material.gamma_window": (("file", "phase", "set", "why"),
                              "Move the thermal set's window inside `thermal.gamma_window`, or widen the γ window "
                              "only if a source supports γ there. There is no γ fallback value."),
    "material.bad_cite": (("file", "path", "why"),
                          "Cite where the value was read: {cache, page, where, sha256} for a registered PDF, "
                          "{library: name@version}, {doi: doi:10.…}, {formula: <formula and inputs>}, or "
                          "{user_declared: <reason>} for a value with no source; exactly one."),
    "material.unregistered_source": (("file", "path", "sha256"),
                                     "Register the PDF first: `python -m solver.materials add-source <pdf>` adds its "
                                     "sha256 to solver/materials/sources.yaml."),
    "material.sigma_rule": (("file", "phase", "source", "why"),
                            "Give σ in one of three forms: propagated {from, correlation}, constant {value, "
                            "reduction}, or not_printed {where}; never a stand-in value for an unprinted σ."),
    "material.join_rule": (("file", "phase", "join", "why"),
                           "A join names two of the phase's sources. blend and cross_check need the overlap box; "
                           "blend and taper weigh by P only; a taper needs edge_p and side; k is 2."),
    "material.precedence": (("file", "phase", "why"),
                            "Fix the preferred source before any comparison: measured over computed (rule basis), "
                            "else a declared precedence with its date, or a frozen record as ref. Never swap after a "
                            "gate result."),
    "material.table_check": (("file", "phase", "why"),
                             "Fix the table at the node named: ρ must rise with P on every isotherm, K_T > 0, c_P > 0, "
                             "α inside its declared range, no holes or NaN; a bilinear table carries α and c_P "
                             "columns (impl note 9); Maxwell within the declared maxwell_tolerance."),
    "material.library_pin": (("file", "why"),
                             "Install the pinned library version (pip install --require-hashes from the repo's pin "
                             "file), or update the record's library.version and library.sha256 after a reviewed "
                             "upgrade; the sha256 is material_library.tree_sha256(<name>)."),
    "material.library_fixed": (("file", "phase", "why"),
                               "A library spline with axes beyond P and T is read at the values the record fixes "
                               "(2-45): fix each further axis once in library.fixed, in the unit library_submodels.yaml "
                               "gives it, inside the axis's knots; fix nothing on a P–T spline."),
    "material.library_solvent": (("file", "phase", "why"),
                                 "A solution's solvent (slot 2-b) names a chemical potential its library returns, with "
                                 "molar_mass in kg/mol; a solution that is also a joined phase is not defined: drop one."),
    "material.triple_point_miss": (("file", "phases", "why"),
                                   "At a declared mixed triple point the declared curves and the min-G boundary must "
                                   "pass within the tolerance set before measuring; correct the curve or the printed "
                                   "point (impl note 6 item 4), never widen the tolerance after seeing the miss."),
    "material.source_conflict": (("file", "phase", "sources", "quantity", "max_r", "node", "sigma_allow",
                                  "sigma_allow_formed", "k"),
                                 "Two sources declared as a blend disagree beyond k σ_allow at a node of the overlap "
                                 "grid. Choose one of impl note 3 A6: measured beats computed inside the measured "
                                 "range (source seams at its edges), a different source, or a narrower window; never "
                                 "a column picked after the comparison."),
    "material.multi_source": (("file", "phase", "sources", "family"),
                              "A source outside the record's primary family answers in this phase. Use it only beyond "
                              "the family's reach (taper rules) or for a whole phase, and say which in the phase's "
                              "multi_source_reason {reach: beyond_primary | whole_phase, text} (design note 4); this "
                              "is a warning, never a STOP."),
    "material.source_seam": (("file", "seam", "why"),
                             "A source seam in T joins two phases of one family, lower-T first, whose windows meet at "
                             "t, with its sampling inside both and its nil equal to the global SEAM_NIL (phase-2 "
                             "design note 5); otherwise keep one source for the whole phase."),
    "material.source_join": (("file", "why"),
                             "Two sources of one phase are joined by a `source_joins` entry naming all of its gibbs "
                             "phases, low source first, whose windows meet at its p and t (phase-2 design note 8)."),
    "material.assemblage_table": (("file", "why"),
                                  "Regenerate the record and its compact table with rewrite/phase2-records/"
                                  "gen_silicate_records.py from the pinned table (never hand-edit either); a development "
                                  "record loads only in tests (Registry.load(allow_development=True))."),
    "material.kind_rule": (("file", "why"),
                           "Match the record kind: single = one phase; branched = one boundary per adjacent phase "
                           "pair; hand_over = joins; a library form names its pinned library."),
})


@dataclass(frozen=True)
class LoadStop:
    id: str
    evidence: Mapping

    def __post_init__(self):
        want = STOPS[self.id][0]
        if set(self.evidence) != set(want):
            raise ValueError(f"{self.id}: evidence {sorted(self.evidence)} vs {sorted(want)}")

    @property
    def fix(self) -> str:
        """How to fix it, in plain words (impl note 3 C2)."""
        return STOPS[self.id][1]


class _Stop(Exception):
    def __init__(self, id_, **ev):
        super().__init__(id_)
        self.stop = LoadStop(id_, MappingProxyType(dict(ev)))


@dataclass(frozen=True)
class Registry:
    records: Mapping            # id → the record, deep-frozen
    unavailable: Mapping = field(default_factory=lambda: MappingProxyType({}))   # id → LoadStop: a library pin
                                                                                   # that does not match (note 1 §6)
    warnings: tuple = ()        # LoadStop-shaped warnings that never block a load (design note 4 item 3)
    development: bool = False   # loaded with allow_development (tests only): the resolver may then read an assemblage
                                # record whose boundaries are pending (68 S3)
    tables: Mapping = field(default_factory=lambda: MappingProxyType({}))   # id → an assemblage record's compact table
                                                                              # (read-only by convention; its sha256 is
                                                                              # in the record, so solve_id binds it)

    def declared(self) -> tuple:
        """Ids of records carrying a user-declared source anywhere (impl note 3 B2): counted on boards and gates."""
        return tuple(sorted(i for i, r in self.records.items() if _has_user_declared(r)))

    def get(self, material_id: str):
        """The record, or the LoadStop that made it unavailable (with its fix text), or None for an unknown id
        (68 N31: a body asking for an unavailable record gets why, not a missing key)."""
        if material_id in self.records:
            return self.records[material_id]
        return self.unavailable.get(material_id)

    def known(self, material_id: str) -> bool:
        return material_id in self.records

    def __getitem__(self, material_id: str):
        return self.records[material_id]


def has_user_declared(rec) -> bool:
    """A record carrying a user-declared source anywhere (impl note 3 B2)."""
    return _has_user_declared(rec)


def _has_user_declared(x) -> bool:
    if isinstance(x, Mapping):
        return "user_declared" in x or any(_has_user_declared(v) for v in x.values())
    if isinstance(x, (list, tuple)):
        return any(_has_user_declared(v) for v in x)
    return False


# ── shape walk over the schema ──────────────────────────────────────────────────────────────────────────────────
def _is_number(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and not math.isnan(x)


PLACEHOLDER = "FILL"         # what the scaffold writes where a value is owed (impl note 3 C1)


def _check(v, spec, path, file, cites: list):
    if isinstance(v, str) and v.startswith(PLACEHOLDER):
        raise _Stop("material.placeholder", file=file, path=path, text=v[:80])
    shape = spec["shape"]
    if shape == "number":
        if not _is_number(v):
            raise _Stop("material.bad_shape", file=file, path=path, expected="number", got=repr(v)[:60])
    elif shape == "text":
        if not isinstance(v, str) or not v.strip():
            raise _Stop("material.bad_shape", file=file, path=path, expected="text", got=repr(v)[:60])
    elif shape == "bool":
        if not isinstance(v, bool):
            raise _Stop("material.bad_shape", file=file, path=path, expected="bool", got=repr(v)[:60])
    elif shape == "enum":
        if v not in spec["values"]:
            raise _Stop("material.bad_shape", file=file, path=path, expected=f"one of {list(spec['values'])}",
                        got=repr(v)[:60])
    elif shape in ("record", "constant", "source"):
        _section(v, spec.get("of", shape), path, file, cites)
    elif shape == "list":
        if not isinstance(v, (list, tuple)) or len(v) < spec.get("min", 0):
            raise _Stop("material.bad_shape", file=file, path=path, expected=f"a list of ≥ {spec.get('min', 0)}",
                        got=repr(v)[:60])
        if "of" in spec:
            for i, x in enumerate(v):
                _section(x, spec["of"], f"{path}[{i}]", file, cites)
        if "values" in spec:                    # light-grid formal step 3 §1 (r2 H1): each item one of the listed values
            bad = [x for x in v if x not in spec["values"]]
            if bad:
                raise _Stop("material.bad_shape", file=file, path=path,
                            expected=f"a list of {list(spec['values'])}", got=repr(bad)[:60])
    elif shape == "mapping":
        if not isinstance(v, Mapping):
            raise _Stop("material.bad_shape", file=file, path=path, expected="mapping", got=repr(v)[:60])
        if "of" in spec:
            for k, x in v.items():
                _section(x, spec["of"], f"{path}.{k}", file, cites)
    else:
        raise AssertionError(f"schema shape {shape!r} at {path}")


def _section(v, name, path, file, cites: list):
    """Walk one schema section; cache cites are collected into `cites` as (path, sha256) for the manifest check."""
    spec = SCHEMA[name]
    if not isinstance(v, Mapping):
        raise _Stop("material.bad_shape", file=file, path=path, expected=f"a {name} mapping", got=repr(v)[:60])
    for k in v:
        if k not in spec:
            raise _Stop("material.unknown_key", file=file, path=path, key=str(k), allowed=sorted(spec))
    for k, s in spec.items():
        if s.get("required") and k not in v:
            raise _Stop("material.missing_key", file=file, path=path, key=k)
    for k, x in v.items():
        _check(x, spec[k], f"{path}.{k}", file, cites)
    if name == "source":
        _cite(v, path, file, cites)


# ── load rules beyond shape ─────────────────────────────────────────────────────────────────────────────────────
#: seam note 3 (owner (a) 2026-12-17): the only places a method_parameter source may stand
_METHOD_PARAM_PATH = re.compile(r"record\.source_joins\[\d+\]\.power_[pt]\.source")


def method_parameters(rec) -> list:
    """Seam note 3: (name, value, reason) of each method_parameter in a record's joins, in join order."""
    return [(k, float(j[k]["value"]), j[k]["source"]["method_parameter"]) for j in rec.get("source_joins") or ()
            for k in ("power_p", "power_t") if "method_parameter" in (j.get(k) or {}).get("source", {})]


def _cite(src: Mapping, path, file, cites: list):
    """Note 1 item 3, form only: exactly one of cache / library / doi; a cache cite has page, where and sha256."""
    kinds = [k for k in ("cache", "library", "doi", "user_declared", "formula", "method_parameter") if k in src]
    if len(kinds) != 1:
        raise _Stop("material.bad_cite", file=file, path=path,
                    why=f"exactly one of cache/library/doi/user_declared/formula/method_parameter, got {kinds}")
    k = kinds[0]
    if k == "method_parameter" and not _METHOD_PARAM_PATH.fullmatch(path):
        raise _Stop("material.bad_shape", file=file, path=path,          # seam note 3: by path, never by record
                    expected="a method_parameter source only at source_joins[*].power_p or power_t",
                    got="method_parameter here")
    if k == "cache":
        cites.append((path, src.get("sha256")))
        gone = [f for f in ("page", "where", "sha256") if f not in src]
        if gone:
            raise _Stop("material.bad_cite", file=file, path=path, why=f"a cache cite needs {gone}")
        if not _SHA.match(src["sha256"]):
            raise _Stop("material.bad_cite", file=file, path=path, why="sha256 is 64 lowercase hex")
        if "/" in src["cache"] or src["cache"].startswith("."):
            raise _Stop("material.bad_cite", file=file, path=path, why="cache is a file name in the paper cache")
    elif k == "library" and not _LIB.match(src["library"]):
        raise _Stop("material.bad_cite", file=file, path=path, why="library is name@version")
    elif k == "doi" and not _DOI.match(src["doi"]):
        raise _Stop("material.bad_cite", file=file, path=path, why="doi is doi:10.…")


def _edges(ph: Mapping, file):
    """D-M2: where the field passes a finite window edge, the edge declares a band or a refusal."""
    win, field, edges = ph["window"], ph["field"], ph["edges"]
    fbox = field.get("box")
    for name, key, side in _EDGES:
        w = win.get(key)
        if w is None or (side == "lower" and w <= 0.0) or (side == "upper" and math.isinf(w)):
            continue                                   # no finite edge on this side
        f = None if fbox is None else fbox.get(key)
        inside = f is not None and ((side == "lower" and f >= w) or (side == "upper" and f <= w))
        e = edges.get(name)
        if e is not None and ("refusal" in e) == ("band" in e):
            raise _Stop("material.edge_both" if "refusal" in e else "material.edge_undeclared",
                        file=file, phase=ph["id"], edge=name)
        if not inside and e is None:
            raise _Stop("material.edge_undeclared", file=file, phase=ph["id"], edge=name)


def _library_thermal(ph: Mapping, file):
    """68 on 6c7bb337: a library-form phase takes γ and dT/dP from the library, so it carries no thermal sets and no
    gamma_window (fields read by nothing would claim a decision lives there); every other phase needs gamma_window.
    A table phase is the same: dT/dP comes from its α and c_P columns (impl note 9; P7 cold run); so is an assemblage
    phase, from its compact table (silicate record registration §3.2)."""
    th = ph["thermal"]
    if ph["eos"]["form"] in OWN_THERMAL_FORMS:
        extra = [k for k in ("sets", "gamma_window", "phase_constants") if k in th]
        if extra:
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']}: a {ph['eos']['form']} phase reads γ and dT/dP from its own form; "
                            f"remove {extra}")
    elif "gamma_window" not in th:
        raise _Stop("material.missing_key", file=file, path=f"phase {ph['id']}.thermal", key="gamma_window")


def _gamma(ph: Mapping, file):
    if ph["eos"]["form"] in OWN_THERMAL_FORMS:
        return
    gw = ph["thermal"]["gamma_window"]
    for i, ts in enumerate(ph["thermal"].get("sets", ())):
        w = ts["window"]
        if w["p_min"] < gw["p_min"] or w["p_max"] > gw["p_max"]:
            raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=i,
                        why=f"set [{w['p_min']}, {w['p_max']}] Pa outside γ window [{gw['p_min']}, {gw['p_max']}]")
        sc = ts.get("printed_scope")
        if sc is not None and w["p_max"] > sc["p_max"]:            # 68 N9: a window is not widened by declaration
            raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=i,
                        why=f"set p_max {w['p_max']} Pa past its printed scope {sc['p_max']} Pa; use edge_above")
        if "edge_above" in ts:
            ea, pw = ts["edge_above"], ph["window"]["p_max"]
            if ea["limit"] > pw:                                     # 68 N11
                raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=i,
                            why=f"edge_above limit {ea['limit']} Pa past the phase window's p_max {pw} Pa")
            if ea["limit"] < pw and "refusal" not in ea:             # 68 N10: the Stop above the limit has an id
                raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=i,
                            why="edge_above below the phase window's p_max declares its refusal id")
        # past the γ window only through a declared edge band to a stated limit (G4): γ never falls back silently
        if "edge_above" in ts and not ts["edge_above"]["limit"] > w["p_max"]:
            raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=i,
                        why="edge_above's limit must lie above the set window's p_max")


def _gamma_constants(ph: Mapping, file):
    """P7 cold run: where γ comes from constants (the phase's own over phase_constants or a set-less phase, or a set
    with no evaluator), both alpha_k and c_v are present and c_v > 0; otherwise γ = αK_T/(ρc_V) has no value (the
    view crashed on c_v = 0) and no silent 0 is taken."""
    th = ph["thermal"]
    if ph["eos"]["form"] in OWN_THERMAL_FORMS:
        return

    def need(consts, where):
        gone = [k for k in ("alpha_k", "c_v") if k not in consts]
        cv = consts.get("c_v")
        if gone or not float(cv["value"] if isinstance(cv, Mapping) else cv) > 0.0:
            raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=-1,
                        why=f"{where} gives γ from constants: it needs alpha_k and c_v > 0 (missing {gone})")
    gw = th.get("gamma_window") or {}
    if "phase_constants" in th or (not th.get("sets") and float(gw.get("p_max", 0.0)) > float(gw.get("p_min", 0.0))):
        need(th.get("pressure") or {}, "thermal.pressure")
    for i, s in enumerate(th.get("sets", ())):
        if "evaluator" not in s:
            need(s.get("constants") or {}, f"thermal set {i}")


def _gamma_tiling(ph: Mapping, file):
    """68 N19: inside the γ window, the sets ([p_min, p_max)) and the declared phase_constants span cover every P."""
    th = ph["thermal"]
    sets = th.get("sets", ())
    if not sets or ph["eos"]["form"] in OWN_THERMAL_FORMS:
        return                                    # a phase with no sets: its constants are the γ source throughout
    gw = th["gamma_window"]
    spans = sorted([(s["window"]["p_min"], s["window"]["p_max"]) for s in sets]
                   + ([(th["phase_constants"]["p_min"], th["phase_constants"]["p_max"])] if "phase_constants" in th else []))
    at = gw["p_min"]
    for lo, hi in spans:
        if lo > at:
            break
        at = max(at, hi)
    if at < gw["p_max"]:
        raise _Stop("material.gamma_window", file=file, phase=ph["id"], set=-1,
                    why=f"γ window [{gw['p_min']}, {gw['p_max']}] Pa is not covered from {at} Pa: declare the span "
                        "in thermal.phase_constants or add a set")


def _bands(x, path, file):
    """Every band states exactly one of error / method (a method is evaluated by the checker, never hand-written)."""
    if isinstance(x, Mapping):
        if {"origin", "form", "grade"} <= set(x) and (("error" in x) == ("method" in x)):
            raise _Stop("material.bad_shape", file=file, path=path, expected="a band with exactly one of error / method",
                        got=repr(sorted(x))[:60])
        for k, v in x.items():
            _bands(v, f"{path}.{k}", file)
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            _bands(v, f"{path}[{i}]", file)


#: The params each registered evaluator reads (68 H1 on 6c735c86): a value the solver needs comes from the record, so a
#: record lacking one STOPs at load, not at view construction. The view reads its list from here.
EVALUATOR_PARAMS = MappingProxyType({
    # IAPWS R6-95(2018) (design note 9): Tables 1–2 by machine from Brown 2018's IAPWS95.m; the saturation tables baked by gen_h2o
    "iapws95": ("r", "t_c", "rho_c", "t_max", "t_triple"),
    "dorogokupets2017_liquid_fe": ("v0", "k0", "k0p", "theta0", "gamma0", "beta", "gamma_inf", "e0", "g_el", "t_ref",
                                   "molar_mass"),
    # French & Redmer 2015 (2015PhRvB..91a4308F) eqs (6), (9), (11), (12), (14), (15); coefficients in the fit's own
    # units (ρ in g/cm³, f in kJ/g), as printed (c8); the evaluator converts at its boundary. rho_search_min/max: the
    # inversion bracket (legacy 1.6 and 5.75 g/cm³), declared in the record.
    "french_redmer2015": ("a0", "a1", "a2", "a3", "a4", "a5", "b0", "b1", "b2", "b3", "b4", "t_d", "t_e", "a_d", "a_e",
                          "k0", "alpha_0_m4", "alpha_0_m3", "alpha_0_m2",
                          "gamma_0_m4", "gamma_0_m3", "gamma_0_m2", "gamma_1_m4", "gamma_1_m3", "gamma_1_m2",
                          "gamma_2_m4", "gamma_2_m3", "gamma_2_m2", "gamma_3_m4", "gamma_3_m3", "gamma_3_m2",
                          "rho_search_min", "rho_search_max"),
    # IAPWS R10-06 (2006/2009) ice Ih, eq. (1), Tables 1–2 (c8's readings, artifacts fb2e318); complex constants as
    # real/imaginary pairs.
    "iapws06_ih": ("g00", "g01", "g02", "g03", "g04", "s0", "t1_re", "t1_im", "r1_re", "r1_im", "t2_re", "t2_im",
                   "r20_re", "r20_im", "r21_re", "r21_im", "r22_re", "r22_im", "t_t", "p_t", "p0"),
})
#: The lists each evaluator reads from its `arrays` (design note 9): coefficients read by machine, tables baked by the generator.
EVALUATOR_ARRAYS = MappingProxyType({
    "iapws95": ("n", "d", "t", "c", "gauss_n", "gauss_d", "gauss_t", "gauss_alpha", "gauss_beta", "gauss_gamma",
                "gauss_eps", "na_n", "na_a", "na_b", "na_bb", "na_c", "na_d", "na_aa", "na_beta", "n0", "gamma0",
                "sat_t", "sat_lnp", "sat_rho_liquid"),
})


def evaluator_args(ev) -> dict:
    """What an evaluator is built from: its params (constants) and its arrays (lists), as one mapping."""
    return {**dict(ev.get("params") or {}), **dict(ev.get("arrays") or {})}



def _evaluators(ph: Mapping, file):
    eos_ev = ph["eos"].get("evaluator")
    if ph["eos"]["form"] == "evaluator" and eos_ev is None:
        raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: an evaluator form names its evaluator")
    for i, ts in enumerate(list(ph["thermal"].get("sets", ())) + ([{"evaluator": eos_ev}] if eos_ev else [])):
        ev = ts.get("evaluator")
        if ev is None:
            continue
        need = EVALUATOR_PARAMS.get(ev["name"])
        if need is None:
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']} set {i}: evaluator {ev['name']!r} is not registered {sorted(EVALUATOR_PARAMS)}")
        gone = [k for k in need if k not in (ev.get("params") or {})]
        if gone:
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']} set {i}: evaluator {ev['name']} needs params {gone}")
        arrays = ev.get("arrays") or {}
        want = EVALUATOR_ARRAYS.get(ev["name"], ())
        bad = [k for k in want if not (isinstance(arrays.get(k), (list, tuple)) and arrays[k]
                                       and all(_is_number(x) and math.isfinite(x) for x in arrays[k]))]
        extra = sorted(set(arrays) - set(want))
        if bad or extra:
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']} set {i}: evaluator {ev['name']} arrays: missing or not finite lists {bad}, "
                            f"not read {extra}")
        if "sat_t" in want and not _increasing(arrays["sat_t"]):
            raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: sat_t must increase")


K_GATE = 2.0        # impl note 3 A3: fixed; a different k is a recorded change, never a per-record choice
#: Phase-2 design note 5 (r2 SB1, binding): the nil step of a source seam in T, global like K_GATE. A record's `nil`
#: must equal it; changing it is a recorded change.
#: 68 N61: the Maxwell α check's floor [1/K], so a table whose α passes through 0 (water near its density maximum,
#: Ih at low T) is compared against max(|α_col|, |α_fd|, ALPHA_FLOOR) and not against a vanishing |α|.
ALPHA_FLOOR = 1.0e-6
SEAM_NIL = MappingProxyType({"rho": 1e-9, "alpha": 1e-6, "c_p": 1e-6})


def _sources_and_joins(ph: Mapping, file):
    """Impl note 3 A3, A4, A8 and note 4 items 1, 3, 4: the per-source σ form, the join shapes, and precedence."""
    srcs = {x["id"]: x for x in ph.get("sources", ())}
    if len(srcs) != len(ph.get("sources", ())):
        raise _Stop("material.join_rule", file=file, phase=ph["id"], join=-1, why="source ids repeat")
    for sid, x in srcs.items():
        sg = x["sigma"]
        need = {"propagated": ("from", "correlation"), "constant": ("value", "reduction"),
                "not_printed": ("where",), "by_region": ("regions", "else")}[sg["kind"]]
        gone = [f for f in need if f not in sg]
        if gone:
            raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                        why=f"sigma kind {sg['kind']} needs {gone}")
        if sg["kind"] == "by_region":                     # c8: IAPWS-06 Table 7 prints σ by region
            sub = sg["else"]
            if not sg["regions"] or any(float(r["value"]) <= 0.0 for r in sg["regions"]):
                raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                            why="by_region lists at least one box, each with a printed σ > 0")
            if sub["kind"] not in ("constant", "not_printed") or (sub["kind"] == "not_printed" and "value" in sub) \
                    or [f for f in {"constant": ("value", "reduction"), "not_printed": ("where",)}[sub["kind"]]
                        if f not in sub]:
                raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                            why="by_region's else is a constant σ (value, reduction) or not_printed (where, no value)")
            if x["sigma_kind"] == "not_applicable":
                raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                            why="a by_region σ is printed somewhere, so its sigma_kind says which kind")
        elif (x["sigma_kind"] == "not_applicable") != (sg["kind"] == "not_printed"):   # 68 N47
            raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                        why="sigma_kind not_applicable goes with an unprinted σ, and only with it")
        if sg["kind"] == "not_printed" and "value" in sg:
            raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                        why="an unprinted σ takes no stand-in value")
        if sg.get("correlation") == "printed" and "matrix" not in sg:
            raise _Stop("material.sigma_rule", file=file, phase=ph["id"], source=sid,
                        why="a printed correlation gives its matrix")
    joins = ph.get("joins_within", ())
    for i, j in enumerate(joins):
        bad = [b for b in j["between"] if b not in srcs]
        if len(j["between"]) != 2 or bad:
            raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                        why=f"between names two of the phase's sources {sorted(srcs)}; unknown {bad}")
        kind = j["kind"]
        need = {"blend": ("overlap", "weight", "sampling"), "cross_check": ("overlap",),
                "taper": ("edge_p", "side", "weight"),
                "seam": (), "k_join": ("p_lo", "w_star", "k_lo", "k_hi", "t_lo", "t_hi")}[kind]
        gone = [f for f in need if f not in j]
        if gone:
            raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i, why=f"{kind} needs {gone}")
        if "k" in j and j["k"] != K_GATE:
            raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                        why=f"k is {K_GATE:g} (impl note 3 A3); a different k is a recorded change")
        if kind == "blend":                                       # 68 H2: A1's box is the data-range intersection
            ov, a_dr, b_dr = j["overlap"], srcs[j["between"][0]]["data_range"], srcs[j["between"][1]]["data_range"]
            for lo_k, hi_k in (("p_min", "p_max"), ("t_min", "t_max")):
                lo = max(float(a_dr.get(lo_k, -math.inf)), float(b_dr.get(lo_k, -math.inf)))
                hi = min(float(a_dr.get(hi_k, math.inf)), float(b_dr.get(hi_k, math.inf)))
                if not (lo <= float(ov.get(lo_k, lo)) and float(ov.get(hi_k, hi)) <= hi):
                    raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                                why=f"the overlap's {lo_k}–{hi_k} lies outside both sources' data ranges "
                                    f"[{lo:g}, {hi:g}] (note 3 A1: extrapolated parts take no part)")
            bx = j["sampling"]["box"]
            t_lo = max(float(a_dr.get("t_min", -math.inf)), float(b_dr.get("t_min", -math.inf)))
            t_hi = min(float(a_dr.get("t_max", math.inf)), float(b_dr.get("t_max", math.inf)))
            if not (t_lo <= float(bx["t_min"]) and float(bx["t_max"]) <= t_hi):     # 68 N60: a T-open overlap
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why=f"the sampling box's T [{bx['t_min']}, {bx['t_max']}] lies outside both sources' "
                                f"data T range [{t_lo:g}, {t_hi:g}] (note 3 A1)")
            if float(bx["p_min"]) != float(ov["p_min"]) or float(bx["p_max"]) != float(ov["p_max"]) or any(
                    k in ov and float(bx.get(k, math.nan)) != float(ov[k]) for k in ("t_min", "t_max")):
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why="a blend's sampling box is its overlap box (note 3 A1, A3: the gate walks the overlap)")
        if kind in ("taper", "blend"):                            # note 3 A4 item 3: c_P on both sides of a V-blend
            for sid in j["between"]:
                x = srcs[sid]
                native = (x.get("eos") or {}).get("form") in ("library", "evaluator")
                via = x.get("c_p_from")
                if not native and not (via in srcs and (srcs[via].get("eos") or {}).get("form") in ("library", "evaluator")):
                    raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                                why=f"{kind} side {sid} has no c_P: give it a library/evaluator eos or c_p_from")
        if kind == "k_join":                                      # the (c) rule (c-join registration, PFN1)
            if not (0.0 < float(j["k_lo"]) < float(j["k_hi"]) and float(j["w_star"]) > 0.0
                    and float(j["t_lo"]) <= float(j["t_hi"])):
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why="a k_join has 0 < k_lo < k_hi, W* > 0 and t_lo ≤ t_hi")
            if "above_t_hi" in j and j["above_t_hi"] != j["between"][1]:
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why=f"above_t_hi names the join's second source {j['between'][1]!r}, the one it meets "
                                f"(got {j['above_t_hi']!r})")
            b = srcs[j["between"][1]]
            native = (b.get("eos") or {}).get("form") in ("library", "evaluator")
            via = b.get("c_p_from")
            if not native and not (via in srcs and (srcs[via].get("eos") or {}).get("form") in ("library", "evaluator")):
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why="a k_join serves α and c_P from its second source, which has none")
        if kind == "taper" and "width" in j:
            w, pe = j["width"]["p_end"], j["edge_p"]
            if (j["side"] == "upper" and w <= pe) or (j["side"] == "lower" and w >= pe):
                raise _Stop("material.join_rule", file=file, phase=ph["id"], join=i,
                            why=f"a {j['side']} taper ends on the far side of P_e")
    if joins:
        pr = ph.get("precedence")
        if pr is None:
            raise _Stop("material.precedence", file=file, phase=ph["id"], why="a phase with joins declares precedence")
        if pr["by"] == "declared" and "declared_before_comparison" not in pr:
            raise _Stop("material.precedence", file=file, phase=ph["id"], why="a declared precedence carries its date")
        if pr["by"] == "frozen" and "ref" not in pr:
            raise _Stop("material.precedence", file=file, phase=ph["id"], why="a frozen precedence names its ref")
        for i, j in enumerate(joins):
            a, b = (srcs[x]["basis"] for x in j["between"])
            if pr["by"] == "basis" and a == b:
                raise _Stop("material.precedence", file=file, phase=ph["id"],
                            why=f"join {i}: both sources are {a}; basis cannot decide, so declare or freeze it")
            if a == "computed" and b == "measured":
                raise _Stop("material.precedence", file=file, phase=ph["id"],
                            why=f"join {i}: measured beats computed (note 3 A6.1); the preferred source is listed first")


def _reference_and_sets(ph: Mapping, file):
    """68 on 738358de N3 and b0169870 N5: the reference adiabat's nodes are paired and strictly increasing in ln P; a
    thermal set with an adiabat kind or a T² term names its own t_ref (legacy's trap: without it ΔT runs from 0 K)."""
    ad = ph["eos"]["reference"].get("adiabat")
    if ad is not None:
        if len(ad["lnp"]) != len(ad["t"]) or len(ad["lnp"]) < 2 or not _increasing(ad["lnp"]) \
                or not all(_is_number(x) and x > 0.0 for x in ad["t"]):
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']}: reference adiabat needs paired lnp/t nodes, lnp strictly increasing, T > 0")
    for i, ts in enumerate(ph["thermal"].get("sets", ())):
        k_dt = (ts.get("constants") or {}).get("alpha_k_dt")
        needs = ts.get("t_ref_kind") == "adiabat" or (k_dt is not None and k_dt["value"] != 0.0)
        if needs and "t_ref" not in ts:
            raise _Stop("material.kind_rule", file=file,
                        why=f"phase {ph['id']} set {i}: an adiabat kind or a T² term needs the set's own t_ref")


def _curve_ends(rec: Mapping, file):
    """Impl note 7: a physical curve end carries its reason and source, and (r2) matches a declared triple point:
    same T within that point's dt, and the triple names both phases of the curve. One printed line may bound a phase
    against two fits of the other state (h2o's ice VII against water1 and water2, 2-24): the same curve shares the end
    its twin matched."""
    tps = rec.get("triple_points") or ()

    def at_triple(between, t_end):
        return any(set(between) <= set(tp["phases"])
                   and abs(float(tp["t"]["value"]) - t_end) <= float(tp["tolerance"]["dt"]) for tp in tps)
    for i, b in enumerate(rec.get("boundaries", ())):
        c = b["curve"]
        for key, tkey in (("t_min_end", "t_min"), ("t_max_end", "t_max")):
            end = c.get(key)
            if end is None or end["kind"] != "physical":
                continue
            if not end.get("reason") or "source" not in end:
                raise _Stop("material.kind_rule", file=file, why=f"boundary {i} {key}: a physical end gives reason and source")
            if c["form"] == "table":
                t_end = float(c["nodes"][0 if key == "t_min_end" else -1][0])
            else:
                t_end = float(c[tkey]["value"])
            twins = [x["between"] for x in rec["boundaries"]
                     if x is not b and x["curve"] == c and x["between"][1] == b["between"][1]]
            if not any(at_triple(bt, t_end) for bt in [b["between"], *twins]):
                raise _Stop("material.kind_rule", file=file,
                            why=f"boundary {i} {key} at {t_end:g} K is physical but matches no declared triple point")


def _disclosures(rec: Mapping, file):
    """A disclosed fail cites a cached source (page) that prints the disagreement; no other source kind will do. A
    bound in K converts with a slope read from the record's own boundary (curve(…) or melt_p(…)), never a literal
    (68 N42)."""
    ids = [ph["id"] for ph in rec.get("phases", ())]
    for i, fc in enumerate(rec["formula_checks"]):
        bd = fc.get("boundary")
        if bd is not None and not (isinstance(bd, (list, tuple)) and len(bd) == 2 and bd[0] != bd[1]
                                   and all(x in ids for x in bd)):
            raise _Stop("material.bad_shape", file=file, path=f"record.formula_checks[{i}].boundary",
                        expected="two distinct phase ids of this record (switch-over note 3)", got=repr(bd)[:60])
        d = fc.get("disclosed_fail")
        b = (d or {}).get("bound") or {}
        if b.get("unit") == "K" and not any(f in b.get("slope", "") for f in ("curve(", "melt_p(")):
            raise _Stop("material.bad_shape", file=file, path=f"record.formula_checks[{i}].disclosed_fail.bound.slope",
                        expected="a slope read from the record's own boundary: curve(…) or melt_p(…)",
                        got=repr(b.get("slope"))[:60])
        if d is not None and "cache" not in d["source"]:
            raise _Stop("material.bad_cite", file=file, path=f"record.formula_checks[{i}].disclosed_fail.source",
                        why="a disclosed fail cites the cached source that prints the disagreement")


CURVE_SAMPLES = 2000     # nodes on which a T(P) curve's monotonicity is checked at load


def _curves(rec: Mapping, file):
    """68 N32: a clapeyron boundary declares its printed T range (t_min, t_max), as a table's nodes do."""
    for i, b in enumerate(rec.get("boundaries", ())):
        c = b["curve"]
        if c["form"] == "t_of_p_lnsqrt":              # c8: AQUA 2020 eq. (22); P_b(T) inverts it, so it is monotone
            gone = [k for k in ("x1", "x2", "x3", "x4", "p_min", "p_max", "t_min", "t_max") if k not in c]
            if gone:
                raise _Stop("material.kind_rule", file=file, why=f"boundary {i}: a t_of_p_lnsqrt curve needs {gone}")
            from solver import material_view as mv
            lo, hi = float(c["p_min"]["value"]), float(c["p_max"]["value"])
            if not 0.0 < lo < hi:
                raise _Stop("material.kind_rule", file=file, why=f"boundary {i}: needs 0 < p_min < p_max")
            ts = [mv.t_of_p_lnsqrt(c, lo + (hi - lo) * k / CURVE_SAMPLES) for k in range(CURVE_SAMPLES + 1)]
            if not (_increasing(ts) or _increasing(ts[::-1])):
                raise _Stop("material.kind_rule", file=file,
                            why=f"boundary {i}: T_b(P) is not strictly monotone on [p_min, p_max]; P_b(T) is not one value")
            t_lo, t_hi = min(ts[0], ts[-1]), max(ts[0], ts[-1])
            if not t_lo <= float(c["t_min"]["value"]) < float(c["t_max"]["value"]) <= t_hi:
                raise _Stop("material.kind_rule", file=file,
                            why=f"boundary {i}: [t_min, t_max] lies outside T_b over [p_min, p_max] "
                                f"({t_lo:.6g}–{t_hi:.6g} K)")
        if c["form"] in ("clapeyron", "ln_sum", "simon") and not ("t_min" in c and "t_max" in c):
            raise _Stop("material.kind_rule", file=file,
                        why=f"boundary {i}: a {c['form']} curve declares t_min and t_max")
        if c["form"] == "ln_sum" and not ("p_star" in c and "t_star" in c and c.get("terms")):
            raise _Stop("material.kind_rule", file=file, why=f"boundary {i}: an ln_sum curve needs p_star, t_star, terms")
        if c["form"] == "simon":
            _simon(c, i, file)


JOINT_RTOL = 1.0e-9      # P of two branches at their shared T: float rounding only, so the line has no step


def _simon(c: Mapping, i, file):
    """A Simon–Glatzel line in branches (2-24): each rises (a, c > 0), they follow one another in T, and each starts
    on the one below it."""
    from solver import material_view as mv

    def no(why):
        raise _Stop("material.kind_rule", file=file, why=f"boundary {i}: a simon curve {why}")
    br = c.get("branches") or ()
    if not br:
        no("needs branches")
    v = [{k: float(x[k]["value"]) for k in ("p0", "t0", "a", "c")} for x in br]
    if not all(x["a"] > 0.0 and x["c"] > 0.0 and x["t0"] > 0.0 for x in v):
        no("rises with T: a, c and t0 are > 0")
    t_lo, t_hi = float(c["t_min"]["value"]), float(c["t_max"]["value"])
    if not (_increasing([x["t0"] for x in v]) and v[0]["t0"] <= t_lo < t_hi and v[-1]["t0"] < t_hi):
        no(f"has its branches in rising t0, the first at or below t_min {t_lo:g} K, the last below t_max {t_hi:g} K")
    for lo, hi in zip(br, br[1:]):
        p_lo, p_hi = mv.simon_p(lo, float(hi["t0"]["value"])), float(hi["p0"]["value"])
        if abs(p_lo - p_hi) > JOINT_RTOL * p_hi:
            no(f"steps at {hi['t0']['value']:g} K: {p_lo:.9g} Pa below, {p_hi:.9g} Pa above")


def _source_seams(rec: Mapping, file):
    """Phase-2 design note 5: a source seam names two phases of the record, lower-T first, whose windows meet at t;
    not two gibbs phases of one pin (that is a min-G boundary); its sampling inside both windows' P range; its nil
    equal to SEAM_NIL."""
    phases = {ph["id"]: ph for ph in rec["phases"]}
    for i, sm in enumerate(rec.get("source_seams", ())):
        def stop(why):
            return _Stop("material.source_seam", file=file, seam=i, why=why)
        ids = list(sm["between"])
        if len(ids) != 2 or any(x not in phases for x in ids) or ids[0] == ids[1]:
            raise stop(f"between names two phases of the record {sorted(phases)}, got {ids}")
        lo, hi = phases[ids[0]], phases[ids[1]]
        t = float(sm["t"]["value"])
        if lo["window"].get("t_max") != t or hi["window"].get("t_min") != t:
            raise stop(f"{ids[0]}'s window must end at t = {t:g} K and {ids[1]}'s begin there (lower-T phase first)")
        if lo["field"]["kind"] == "gibbs" and hi["field"]["kind"] == "gibbs":
            raise stop("two gibbs phases of one pin meet at their min-G boundary, not at a source seam")
        smp = sm["sampling"]
        p_lo = max(float(lo["window"]["p_min"]), float(hi["window"]["p_min"]))
        p_hi = min(float(lo["window"]["p_max"]), float(hi["window"]["p_max"]))
        if not (p_lo <= float(smp["p_min"]) < float(smp["p_max"]) <= p_hi and float(smp["dp"]) > 0.0):
            raise stop(f"sampling [{smp['p_min']}, {smp['p_max']}] Pa (dp {smp['dp']}) must lie in both windows' "
                       f"P range [{p_lo:g}, {p_hi:g}] with dp > 0")
        got = {k: float(sm["nil"][k]) for k in SEAM_NIL}
        if got != dict(SEAM_NIL):
            raise stop(f"nil {got} must equal the global SEAM_NIL {dict(SEAM_NIL)} (r2 SB1: a record cannot raise "
                       f"its own nil)")


def _source_joins(rec: Mapping, file):
    """Phase-2 design note 8: one phase answered by two sources is joined on one curve. 2-45 §2 (B): a side is any
    library or evaluator phase, of any state; a record may hold several entries, each over its own phase ids, low source
    first; the windows meet at its p and t (the L), and nothing of the high source lies inside the low box. A library
    liquid with more than one source and no join or seam still refuses, as before."""
    def no(why):
        return _Stop("material.source_join", file=file, why=why)
    by_id = {ph["id"]: ph for ph in rec["phases"]}
    liquids = {ph["id"]: ph for ph in rec["phases"] if ph["state"] == "liquid" and ph["eos"]["form"] == "library"}
    subs = {i: ph["eos"]["library"]["submodel"] for i, ph in liquids.items()}
    joins = rec.get("source_joins", ())
    seamed = {x for sm in rec.get("source_seams", ()) for x in sm["between"]}      # note 5's own way to join two sources
    joined = [i for j in joins for i in j["between"]]
    if len(set(subs.values())) > 1 and not set(liquids) <= seamed | set(joined):
        raise no(f"the liquid has sources {sorted(set(subs.values()))} and neither a source_joins entry nor a source seam (note 5)")
    if len(joined) != len(set(joined)):
        twice = sorted({i for i in joined if joined.count(i) > 1})
        raise no(f"phase {twice} in two source_joins entries: each entry joins its own phases")
    from solver import liquid_join as lj

    def side(i):
        ph = by_id.get(i)
        if ph is None or ph["eos"]["form"] not in ("library", "evaluator"):
            raise no(f"{i!r} is no library or evaluator phase of this record: a join side gives a full G")
        return lj.describe(ph["eos"])
    for j in joins:
        low, *high = j["between"]
        if not high:
            raise no("an entry names the low phase and at least one high one")
        lo_src, hi_src = side(low), {side(i) for i in high}
        if len(hi_src) != 1 or lo_src in hi_src:
            raise no("the first id has the low source, the others all the high one")
        for i, d in ((low, lo_src), (high[0], next(iter(hi_src)))):
            if d[0] == "evaluator":
                from solver import material_view as mv
                ev = mv.EVALUATORS[d[1]]({k: ({"value": v} if isinstance(v, float) else list(v)) for k, v in d[2]})
                if not (hasattr(ev, "state") or hasattr(ev, "gibbs")):
                    raise no(f"{i}'s evaluator {d[1]!r} gives no g: a join side needs G and s")
        p, t, cold = (float(j[k]["value"]) for k in ("p", "t", "t_cold"))
        w = by_id[low]["window"]
        if float(w["p_max"]) != p or float(w["t_max"]) != t:
            raise no(f"{low}'s window must end at p = {p:g} Pa and t = {t:g} K")
        for i in high:
            w = by_id[i]["window"]
            if not (float(w["p_min"]) == math.nextafter(p, math.inf) or float(w["t_min"]) == math.nextafter(t, math.inf)):
                raise no(f"{i}'s window must open at the next float above p or above t")
        if not (w_lo := float(by_id[low]["window"]["t_min"])) < cold < t:
            raise no(f"t_cold {cold:g} K lies between {w_lo:g} and {t:g} K")
        if not (float(j["power_p"]["value"]) > 2.0 and float(j["power_t"]["value"]) > 2.0):
            raise no("a power of 2 or less moves the compressibility or c_P where the curve starts")
        ends = [x for a, b, _n in j["p_nodes"] for x in (float(a), float(b))]
        if ends[-1] != p or ends != sorted(ends) or any(a != b for a, b in zip(ends[1:-1:2], ends[2::2])) \
                or any(not (n == int(n) and n >= 1) for *_x, n in j["p_nodes"]) or not j["t_nodes"] >= 3:
            raise no("p_nodes are adjoining [from, to, intervals] up to p, t_nodes at least 3")


def _increasing(xs) -> bool:
    return all(_is_number(x) for x in xs) and all(b > a for a, b in zip(xs, xs[1:]))


def _maxwell(tb: Mapping, no):
    """Impl note 3 B3: Maxwell consistency where the columns allow it, within the declared maxwell_tolerance.
    - α against ρ: α = −(∂ ln ρ/∂T)_P, by differences along each isobar (needs α, ρ and ≥ 2 T nodes), scaled by
      max(|α_col|, |α_fd|, ALPHA_FLOOR) (68 N61);
    - c_P against v = 1/ρ: (∂c_P/∂P)_T = −T(∂²v/∂T²)_P per unit mass, with ∂v/∂T = αv (needs c_P, α, ρ, ≥ 2 P and
      ≥ 2 T nodes); compared against max(|lhs|, |rhs|, c_P/P) so a vanishing side does not divide by zero.
    A table whose columns allow a check and that declares no tolerance STOPs; the tolerance is never chosen after
    the check (a recorded value, as every declared number)."""
    first, ts, cols = tb["first"], tb["t"], tb["columns"]
    can_a = {"alpha", "rho"} <= set(cols) and len(ts) >= 2
    can_c = {"c_p", "alpha", "rho"} <= set(cols) and len(ts) >= 2 and len(first) >= 2
    if not (can_a or can_c):
        return
    tol = tb.get("maxwell_tolerance")
    if tol is None:
        no("the columns allow the Maxwell check (B3): declare maxwell_tolerance, set before running it")
    rho, al = cols["rho"], cols["alpha"]
    n_t = len(ts)
    for i in range(len(first)):
        for k in range(n_t):
            k0, k1 = (k - 1 if k > 0 else k), (k + 1 if k + 1 < n_t else k)
            a_fd = -(math.log(rho[i][k1]) - math.log(rho[i][k0])) / (ts[k1] - ts[k0])
            if abs(a_fd - al[i][k]) > tol * max(abs(al[i][k]), abs(a_fd), ALPHA_FLOOR):
                no(f"Maxwell: α {al[i][k]:.4g} against −∂lnρ/∂T {a_fd:.4g} at node ({first[i]}, {ts[k]}), "
                   f"beyond the declared {tol:g}")
    if can_c:
        cp = cols["c_p"]
        for i in range(len(first) - 1):
            for k in range(n_t):
                k0, k1 = (k - 1 if k > 0 else k), (k + 1 if k + 1 < n_t else k)
                pm = 0.5 * (first[i] + first[i + 1])
                lhs = (cp[i + 1][k] - cp[i][k]) / (first[i + 1] - first[i])

                def avt(kk):                          # (∂v/∂T)_P = αv at the mid isobar, node kk
                    return 0.5 * (al[i][kk] / rho[i][kk] + al[i + 1][kk] / rho[i + 1][kk])
                rhs = -ts[k] * (avt(k1) - avt(k0)) / (ts[k1] - ts[k0])
                scale = max(abs(lhs), abs(rhs), 0.5 * (cp[i][k] + cp[i + 1][k]) / pm)
                if abs(lhs - rhs) > tol * scale:
                    no(f"Maxwell: (∂c_P/∂P)_T {lhs:.4g} against −T(∂²v/∂T²)_P {rhs:.4g} at ({pm:g}, {ts[k]}), "
                       f"beyond the declared {tol:g}")


def _table(ph: Mapping, file):
    """Impl note 3 B1–B3 and note 4 item 5: the direct table's shape and physical checks."""
    if ph["eos"]["form"] != "table":
        return
    if "table" not in ph["eos"]:
        raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: a table form carries its table")
    tb = ph["eos"]["table"]
    pid = ph["id"]

    def no(why):
        raise _Stop("material.table_check", file=file, phase=pid, why=why)

    if tb["axes"] != "P_T" or tb["interpolation"] != "bilinear_lnp_t":
        raise _Stop("material.kind_rule", file=file, why=f"phase {pid}: only (P, T) tables with bilinear_lnp_t "
                                                         f"interpolation are built in phase 2 (got {tb['axes']}, "
                                                         f"{tb['interpolation']})")
    first, ts, cols = tb["first"], tb["t"], tb["columns"]
    if not _increasing(first) or not _increasing(ts):
        no("the axis nodes are numbers in increasing order")
    for name, rows in cols.items():
        if len(rows) != len(first) or any(len(r) != len(ts) for r in rows):
            no(f"column {name} is {len(first)} rows × {len(ts)} values")
        for i, r in enumerate(rows):
            for k, v in enumerate(r):
                if not _is_number(v) or math.isinf(v):
                    no(f"column {name} has a hole or NaN at node ({first[i]}, {ts[k]})")
    if tb["interpolation"] == "bilinear_lnp_t" and not {"alpha", "c_p"} <= set(cols):
        no("a bilinear table carries α and c_P columns, so that (dT/dP)_S = αT/(ρc_P) is read from columns "
           "(impl note 9, correcting note 4 item 5)")
    dens = "rho" if tb["axes"] == "P_T" else None
    if dens is not None and dens not in cols:
        no("a (P, T) table carries a rho column")
    for k, t in enumerate(ts):
        seq = [cols["rho"][i][k] for i in range(len(first))] if dens else [cols["P"][i][k] for i in range(len(first))] \
            if "P" in cols else None
        if seq is None:
            no("a (ρ, T) table carries a P column")
        for i in range(1, len(seq)):
            if not seq[i] > seq[i - 1]:
                no(f"ρ does not rise with P on the {t} K isotherm between nodes {first[i - 1]} and {first[i]}")
    for name, test, why in (("k_t", lambda v: v > 0.0, "K_T > 0"), ("c_p", lambda v: v > 0.0, "c_P > 0")):
        for i, r in enumerate(cols.get(name, ())):
            for k, v in enumerate(r):
                if not test(v):
                    no(f"{why} fails at node ({first[i]}, {ts[k]}): {v}")
    w = ph["window"]
    if not (first[0] <= float(w["p_min"]) and float(w["p_max"]) <= first[-1]
            and ts[0] <= float(w.get("t_min", ts[0])) and float(w.get("t_max", ts[-1])) <= ts[-1]):
        no(f"the window lies outside the table's grid P [{first[0]:g}, {first[-1]:g}] × T [{ts[0]:g}, {ts[-1]:g}] "
           "(B1: the table's edges are its window)")
    _maxwell(tb, no)
    if "alpha" in cols:
        rng = tb.get("alpha_range")
        if not rng or len(rng) != 2:
            no("an α column needs its declared alpha_range [lo, hi]")
        for i, r in enumerate(cols["alpha"]):
            for k, v in enumerate(r):
                if not rng[0] <= v <= rng[1]:
                    no(f"α {v} outside its declared range {list(rng)} at node ({first[i]}, {ts[k]})")


def _crossings(rec: Mapping, file):
    """Design note 6, impl note 10 item 2: `crossing: coexistence` is for a melting boundary liquid | solid whose curve has
    a closed inverse (simon) and whose liquid is a library phase (its s is read); boundaries that share a curve and a
    solid are one transition, so they all declare it or none does. Design note 7: also a library curve, two gibbs phases
    of one pin, which ends where a simon crossing of the same liquid starts, at a declared triple point of the three."""
    def no(i, why):
        raise _Stop("material.kind_rule", file=file, why=f"boundary {i}: crossing {why}")
    phs, bs = {p["id"]: p for p in rec["phases"]}, list(rec.get("boundaries", ()))
    for i, b in enumerate(bs):
        twins = [x for x in bs if x["kind"] == b["kind"] == "melting" and x["between"][1] == b["between"][1]
                 and x["curve"] == b["curve"]]
        if any(("crossing" in x) != ("crossing" in b) for x in twins):
            no(i, "is declared on one of two boundaries that share a curve and a solid")
        if "crossing" not in b:
            continue
        if b["crossing"] != "coexistence":
            no(i, f"{b['crossing']!r} is not «coexistence»")
        if b["kind"] != "melting":
            no(i, f"is for a melting boundary, not {b['kind']}")
        if b["curve"]["form"] == "library":
            _library_crossing(rec, b, lambda why, i=i: no(i, why))
            continue
        if b["curve"]["form"] != "simon":
            no(i, "needs a simon curve (its inverse and slope in closed form)")
        if (phs[b["between"][0]].get("eos") or {}).get("form") != "library":
            no(i, "needs a library liquid (its entropy is read)")


def _library_crossing(rec: Mapping, b: Mapping, no):
    """Design note 7: the lower leg of a melting, read from one source's Gibbs surfaces, and the leg that takes over."""
    phs = {p["id"]: p for p in rec["phases"]}
    liq, sol = b["between"]
    pins = [(phs[i].get("eos") or {}).get("library") for i in (liq, sol)]
    if any(phs[i]["field"]["kind"] != "gibbs" for i in (liq, sol)) or None in pins or \
            len({(p["name"], p["version"], p["sha256"]) for p in pins}) != 1:
        no("on a library curve needs two gibbs phases of one library pin")
    if not ("t_min" in b["curve"] and "t_max" in b["curve"]):
        no("on a library curve needs t_min and t_max")
    legs = [x for x in rec["boundaries"] if x["between"][1] == sol and "crossing" in x]
    from solver import material_view as mv
    if len(legs) != 1 or mv.melt_joint(rec, b) is None:
        no("on a library curve ends at a declared triple point where one simon crossing of the same liquid starts")


def _field_record(rec: Mapping, ids: list, pairs: list, file):
    """Impl note 6 item 4: every phase has a gibbs or sourced field; the gibbs phases are library-form phases of one
    pin (one source); each boundary names two of the record's phases and is a declared curve (clapeyron / table),
    never a library-derived line, since G is never compared across sources. Design note 7: a melting crossed with its
    latent heat may be one, between two gibbs phases (_crossings checks they share the pin)."""
    gibbs_pins = set()
    hot = {j["hot_source"]["phase"] for j in rec.get("source_joins", ()) if "hot_source" in j}
    for ph in rec["phases"]:
        k = ph["field"]["kind"]
        if k not in ("gibbs", "sourced"):
            raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: a field record's fields are gibbs or sourced")
        if k == "gibbs" and ph["id"] in hot:
            if ph["eos"]["form"] != "evaluator":        # design note 9: its G is shifted onto the join's library source
                raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: a join's hot source is an evaluator")
            continue
        if k == "gibbs":
            lib = ph["eos"].get("library")
            if ph["eos"]["form"] != "library" or lib is None:
                raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: a gibbs field needs a library phase")
            gibbs_pins.add((lib["name"], lib["version"], lib["sha256"]))
    if len(gibbs_pins) > 1:
        raise _Stop("material.kind_rule", file=file, why="gibbs phases come from more than one library pin (one source)")
    for a, b in pairs:
        if a not in ids or b not in ids:
            raise _Stop("material.kind_rule", file=file, why=f"boundary {a}–{b} names a phase the record lacks")
    for bnd in rec.get("boundaries", ()):
        if bnd["curve"]["form"] == "library" and bnd["kind"] == "melting" and "crossing" in bnd:
            continue
        if bnd["curve"]["form"] not in ("clapeyron", "table", "ln_sum", "simon", "t_of_p_lnsqrt"):
            raise _Stop("material.kind_rule", file=file,
                        why=f"boundary {tuple(bnd['between'])}: a field record's boundary is a declared curve")


def _kind(rec: Mapping, file):
    ids = [p["id"] for p in rec["phases"]]
    if len(set(ids)) != len(ids):
        raise _Stop("material.kind_rule", file=file, why=f"phase ids repeat: {ids}")
    kind = rec["kind"]
    if kind == "single" and len(ids) != 1:
        raise _Stop("material.kind_rule", file=file, why="a single record has one phase")
    if rec.get("refusals") and not (kind == "branched" and rec.get("choice") == "field"):
        # review 2 M-C2-05: the view applies refusal regions only in _field_at (a field record); elsewhere they loaded,
        # never applied (the record answered bare values inside them) and P4 reported them as hit
        raise _Stop("material.kind_rule", file=file,
                    why="refusal regions are read by a field record only (kind branched, choice field)")
    if kind == "branched":
        choice = rec.get("choice")
        if choice is None:                                    # impl note 6 item 1
            raise _Stop("material.kind_rule", file=file, why="a branched record declares choice: chain | field")
        pairs = [tuple(b["between"]) for b in rec.get("boundaries", ())]
        if choice == "chain":
            want = list(zip(ids, ids[1:]))
            if sorted(pairs) != sorted(want):
                raise _Stop("material.kind_rule", file=file, why=f"boundaries {pairs} vs adjacent pairs {want}")
        else:
            _field_record(rec, ids, pairs, file)
    if kind == "assemblage":
        _assemblage_kind(rec, file)
    elif "assemblage" in rec or "composition_key" in rec or any(p["eos"]["form"] == "assemblage" for p in rec["phases"]):
        raise _Stop("material.kind_rule", file=file, why="assemblage, composition_key and the assemblage form belong "
                                                          "to an assemblage record")
    for ph in rec["phases"]:
        if ph["eos"]["form"] == "layer_density":         # silicate registration Q6: the basal record's shape
            if kind != "single" or ph["eos"].get("layer_param") != "density" or \
                    ph["thermal"].get("from_layer") not in LAYER_DENSITY_FROM:
                raise _Stop("material.kind_rule", file=file, why="a layer_density phase is a single record's, reads "
                                                                  "layer_param density, and takes dT/dP from_layer "
                                                                  f"{' or '.join(LAYER_DENSITY_FROM)}")
        elif "layer_param" in ph["eos"] or "from_layer" in ph["thermal"]:
            raise _Stop("material.kind_rule", file=file, why="layer_param and from_layer belong to a layer_density phase")
        if ph["eos"]["form"] == "handover":              # silicate registration §3.4, note 7 §3: the hand-over's shape
            if kind != "single" or ph["thermal"].get("from_assemblage") != "handover_table" or \
                    "handover_table" not in rec or \
                    sorted(ph["eos"].get("params", {})) != ["k0", "k0p", "rho0"]:
                raise _Stop("material.kind_rule", file=file, why="a handover phase is a single record's, carries the "
                                                                  "BM2 params rho0, k0, k0p, and takes dT/dP and c_P "
                                                                  "from_assemblage handover_table, which the record "
                                                                  "declares")
        elif "from_assemblage" in ph["thermal"]:
            raise _Stop("material.kind_rule", file=file, why="from_assemblage belongs to a handover phase")
    for ph in rec["phases"]:
        if (ph["eos"]["form"] == "alloy_mix") != ("alloy_mix" in ph["eos"]):
            raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: the alloy_mix block belongs to an "
                                                              "alloy_mix-form phase, and that phase carries it")
        if ph["eos"]["form"] == "alloy_mix":
            _alloy_mix_kind(rec, ph, file)
        if ph["eos"]["form"] == "fit_table" and (kind != "single" or "fit_table" not in rec or not ph["eos"].get("params")):
            raise _Stop("material.kind_rule", file=file, why="a fit_table phase is a single record's, carries its fit's params, and "
                                                              "reads the fit_table block, which the record declares")
    if "fit_table" in rec and not any(ph["eos"]["form"] == "fit_table" for ph in rec["phases"]):
        raise _Stop("material.kind_rule", file=file, why="fit_table belongs to a fit_table-form record")
    if "handover_table" in rec and not any(ph["eos"]["form"] == "handover" for ph in rec["phases"]):
        raise _Stop("material.kind_rule", file=file, why="handover_table belongs to a handover-form record")
    if kind == "hand_over" and not rec.get("joins"):
        raise _Stop("material.kind_rule", file=file, why="a hand-over record declares its joins")
    for ph in rec["phases"]:
        if ph["eos"]["form"] == "library" and "library" not in ph["eos"]:
            raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: a library form names its pin")


def _alloy_element_lists(schema: Mapping = None):
    """F-si-2a: the record schema's alloy_mix_elements and its hp-only subset alloy_mix_hp_elements, each a named
    material.kind_rule Stop on schema.yaml when missing, and the subset rule checked (never a bare KeyError)."""
    schema = SCHEMA if schema is None else schema
    for key in ("alloy_mix_elements", "alloy_mix_hp_elements"):
        if key not in schema:
            raise _Stop("material.kind_rule", file="schema.yaml", why=f"schema lacks {key}")
    allowed, hp_only = list(schema["alloy_mix_elements"]), list(schema["alloy_mix_hp_elements"])
    outside = [e for e in hp_only if e not in allowed]
    if outside:
        raise _Stop("material.kind_rule", file="schema.yaml",
                    why=f"schema alloy_mix_hp_elements must be a subset of alloy_mix_elements: {outside}")
    return allowed, hp_only


def _alloy_mix_kind(rec: Mapping, ph: Mapping, file):
    """Iron-alloy record registration §1.1, §2: an alloy_mix phase is a single liquid record's one phase. Its two anchors
    rise in P inside the frame (floor < graded-above < ceiling); its rows name distinct elements; every row has one drho
    and one dkt column per anchor, tagged in the anchors' order, with `a` on every column of a quadratic row and on
    none of a constant row."""
    def bad(why):
        raise _Stop("material.kind_rule", file=file, why=f"phase {ph['id']}: {why}")
    if rec["kind"] != "single" or ph["state"] != "liquid":
        bad("an alloy_mix phase is a single record's liquid phase")
    am = ph["eos"]["alloy_mix"]
    tags = [a["tag"] for a in am["anchors"]]
    ps = [float(a["p"]["value"]) for a in am["anchors"]]
    fr = {k: float(am["frame"][k]["value"]) for k in ("p_floor", "p_graded_above", "p_ceiling")}
    if len(tags) != 2 or len(set(tags)) != 2 or not ps[0] < ps[1]:
        bad(f"alloy_mix has two anchors with distinct tags, in rising pressure (got {tags}, {ps})")
    if not fr["p_floor"] < ps[0] < ps[1] <= fr["p_graded_above"] < fr["p_ceiling"]:
        bad(f"alloy_mix's frame must hold the anchors: floor < anchors ≤ graded-above < ceiling (got {fr}, {ps})")
    els = [r["element"] for r in am["rows"]]
    if len(set(els)) != len(els):
        bad(f"alloy_mix rows repeat an element: {els}")
    if "Fe" in els:                                   # r2 n1 (Mars to the record, item 6): Fe is the remainder
        bad("alloy_mix has no row named Fe: Fe is the remainder of the mole conversion, never a row")
    allowed, hp_only = _alloy_element_lists()        # r2 n1: the record schema's lists (top-level, ruling (A))
    stray = [e for e in els if e not in allowed]
    if stray:
        bad(f"alloy_mix rows name elements outside the record schema's list {allowed}: {stray}")
    needs_hp = [e for e in els if e in hp_only]
    if needs_hp and "alloy_hp" not in ph["eos"]:     # F-si-2a (registration 0ec5f152): Si only above the 2a frame
        bad(f"alloy_mix rows name elements that need an alloy_hp block: {needs_hp}")
    first = am["rows"][0]
    if first["element"] != "S" or first["kind"] != "quadratic":      # r2 n1: the Δρ total starts on the S row (A2/A3)
        bad(f"alloy_mix's first row is the quadratic S row (got {first['element']} {first['kind']})")
    for r in am["rows"]:
        for blk in ("drho", "dkt"):
            cols = r[blk]
            if [c["anchor"] for c in cols] != tags:
                bad(f"row {r['element']} {blk}: one column per anchor, tagged {tags} in order")
            if any(("a" in c) != (r["kind"] == "quadratic") for c in cols):
                bad(f"row {r['element']} {blk}: `a` on every column of a quadratic row and on none of a constant row")
    if "alloy_hp" in ph["eos"]:
        _alloy_hp_rule(am, ph["eos"]["alloy_hp"], fr, ps, els, bad)


def _alloy_hp_rule(am, hp, fr, ps, els, bad):
    """Core-alloy registration §0–§9: the block above the join node. The join node (2a's own ceiling, 51 GPa) sits on
    or above the upper anchor; nodes rise above it; the ceiling is the frame's; one hp row per alloy_mix
    row in its order, a slope per node, `knot_a` exactly on the quadratic rows; `scaled_by` names an earlier row."""
    pj = float(hp["join_p"]["value"])
    nodes = [float(n["p"]["value"]) for n in hp["nodes"]]
    if not ps[1] <= pj:
        bad(f"alloy_hp's join_p lies on or above the upper anchor (got {pj}, anchors {ps})")
    if not all(a < b for a, b in zip([pj] + nodes, nodes)):
        bad(f"alloy_hp's nodes rise above join_p (got {pj}, {nodes})")
    if float(hp["p_ceiling"]["value"]) != fr["p_ceiling"] or not nodes[-1] < fr["p_ceiling"]:
        bad("alloy_hp's p_ceiling is the frame's, above the last node")
    if not nodes[-1] <= float(hp["p_judgment_above"]["value"]) <= fr["p_ceiling"]:
        bad("alloy_hp's p_judgment_above lies in [last node, ceiling]")
    t = hp["t_domain"]
    if not 0.0 < float(t["t_min"]["value"]) < float(t["t_max"]["value"]):
        bad("alloy_hp's t_domain is 0 < t_min < t_max")
    hels = [r["element"] for r in hp["rows"]]
    if hels != els:
        bad(f"alloy_hp has one row per alloy_mix row, in its order (got {hels}, alloy_mix {els})")
    kinds = {r["element"]: r["kind"] for r in am["rows"]}
    for i, r in enumerate(hp["rows"]):
        if len(r["slopes"]) != len(nodes):
            bad(f"alloy_hp row {r['element']}: one slope per node ({len(nodes)})")
        if ("knot_a" in r) != (kinds[r["element"]] == "quadratic"):
            bad(f"alloy_hp row {r['element']}: knot_a exactly on alloy_mix's quadratic rows")
        if "scaled_by" in r and r["scaled_by"] not in hels[:i]:
            bad(f"alloy_hp row {r['element']}: scaled_by names an earlier row (got {r['scaled_by']!r})")
        ends = [k for k in ("c_max_hp", "ratio_to_fe_max_hp") if k in r]
        if len(ends) != 1 or not float(r[ends[0]]["value"]) > 0.0:
            bad(f"alloy_hp row {r['element']}: exactly one sampled end (c_max_hp or ratio_to_fe_max_hp), > 0")


def _assemblage_kind(rec: Mapping, file):
    """Silicate record registration §2.1: an assemblage record carries its table and its composition key, has one
    phase of the assemblage form, and no boundaries, joins, triple points or choice (68: so the RecordView-based gates
    never run over it; its boundaries live in the compact table's export, §3.3)."""
    for k in ("assemblage", "composition_key"):
        if k not in rec:
            raise _Stop("material.kind_rule", file=file, why=f"an assemblage record carries `{k}`")
    extra = [k for k in ("boundaries", "joins", "triple_points", "choice", "field_probe", "field_probes",
                         "source_seams") if k in rec]
    if extra:
        raise _Stop("material.kind_rule", file=file, why=f"an assemblage record has no {extra}")
    if len(rec["phases"]) != 1 or rec["phases"][0]["eos"]["form"] != "assemblage":
        raise _Stop("material.kind_rule", file=file, why="an assemblage record has one phase, of the assemblage form")
    a = rec["assemblage"]
    if not _is_sha(a["sha256"]) or a["sha256"] != a["pins"]["compact_sha256"]:
        raise _Stop("material.kind_rule", file=file, why="assemblage.sha256 is the 64-hex compact_sha256 of its pins")


def _assemblage_table(rec: Mapping, file, directory: Path, allow_development: bool):
    """§2.2–§2.3: the compact table, its pinned sha256 and its B3 (as post-freeze note 3 §3 amends it). A development
    record (pins.status development) loads only when a test asks (68, «dev records refused outside tests»)."""
    from solver import material_assemblage as ma
    a = rec["assemblage"]
    if a["pins"]["status"] != "pinned" and not allow_development:
        raise _Stop("material.assemblage_table", file=file,
                    why=f"pins.status is {a['pins']['status']}: a development record is refused outside tests")
    path = Path(directory) / a["file"]
    if Path(a["file"]).is_absolute() or ".." in Path(a["file"]).parts:
        raise _Stop("material.assemblage_table", file=file, why="assemblage.file is a path under solver/materials")
    try:
        table = ma.read_table(path, a["sha256"])
        ma.check_table(a, table)
        from solver import coexist as cx                # coexistence note 4: the hooks' load checks (cut rows, Clapeyron)
        cx.check_table(table)
        from solver import fall_sets as fs              # E24 rule 5: the ρ repair's sets load eagerly, per record
        fs.check_record(rec, table)
    except ma.TableStop as e:
        raise _Stop("material.assemblage_table", file=file, why=str(e)) from None
    if table.get("p_dataset") != a["p_dataset"]:
        raise _Stop("material.assemblage_table", file=file, why="the table's p_dataset differs from the record's")
    return freeze(table)                            # 68 N3: handed out read-only, as the records are


def _handover_table(rec: Mapping, file, directory: Path):
    """Note 7 §3: the hand-over's thermal blocks, pinned by sha256 like a compact table; its blocks are the ones the
    record lists, each with its P nodes and T rows (dtdp and c_p on the nodes up to the row's p_max)."""
    from solver import material_assemblage as ma
    h = rec["handover_table"]
    if Path(h["file"]).is_absolute() or ".." in Path(h["file"]).parts:
        raise _Stop("material.assemblage_table", file=file, why="handover_table.file is a path under solver/materials")
    try:
        table = ma.read_table(Path(directory) / h["file"], h["sha256"])
    except ma.TableStop as e:
        raise _Stop("material.assemblage_table", file=file, why=str(e)) from None
    if table.get("id") != rec["id"] or sorted(table.get("blocks", {})) != sorted(h["blocks"]):
        raise _Stop("material.assemblage_table", file=file, why="the hand-over table's id or blocks differ from the "
                                                                "record's")
    for bid, b in table["blocks"].items():
        n = len(b["p_nodes"])
        if any(b["p_nodes"][i] >= b["p_nodes"][i + 1] for i in range(n - 1)) or \
                any(len(r["dtdp"]) != len(r["c_p"]) or len(r["dtdp"]) > n for r in b["rows"]):
            raise _Stop("material.assemblage_table", file=file, why=f"block {bid}: P nodes not rising, or a row's "
                                                                    "values do not match its nodes")
    return freeze(table)


def _fit_table(rec: Mapping, file, directory: Path):
    """Board 2-99: a printed fit's table, pinned by sha256: P [Pa] and T [K] nodes rising, density, dT/dP and heat capacity on
    every node, each a positive finite number; one factor per rock record, its spread around it."""
    from solver import material_assemblage as ma
    h = rec["fit_table"]

    def bad(why):
        raise _Stop("material.assemblage_table", file=file, why=why)
    if Path(h["file"]).is_absolute() or ".." in Path(h["file"]).parts:
        bad("fit_table.file is a path under solver/materials")
    try:
        table = ma.read_table(Path(directory) / h["file"], h["sha256"])
    except ma.TableStop as e:
        bad(str(e))
    if table.get("id") != rec["id"]:
        bad("the fit table's id differs from the record's")
    ps, ts = table.get("p") or (), table.get("t") or ()
    if min(len(ps), len(ts)) < 4 or not all(a < b for ax in (ps, ts) for a, b in zip(ax, ax[1:])):
        bad("the fit table's P or T nodes do not rise, or are fewer than four")
    for f in ("rho", "dtdp", "c_p"):
        rows = table.get(f) or ()
        if len(rows) != len(ps) or any(len(r) != len(ts) or not all(0.0 < v < math.inf for v in r) for r in rows):
            bad(f"the fit table's {f} is not one positive number per node")
    rocks = [x["rock"] for x in h["factors"]]
    if len(set(rocks)) != len(rocks):
        bad(f"fit_table.factors repeats a rock record: {rocks}")
    for x in h["factors"]:
        if not 0.0 < x["spread"][0] <= x["factor"]["value"] <= x["spread"][1]:
            bad(f"the factor of {x['rock']} lies outside its own spread")
    return freeze(table)


def _is_sha(x) -> bool:
    return isinstance(x, str) and _SHA.match(x) is not None


def read_manifest(path: Path = MANIFEST) -> frozenset | LoadStop:
    """The registered sha256 set. An absent manifest registers nothing; a malformed one STOPs."""
    if not Path(path).exists():
        return frozenset()
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return LoadStop("material.unreadable", MappingProxyType({"file": Path(path).name, "detail": str(e)[:200]}))
    return manifest_shas(text, Path(path).name)


def manifest_shas(text: str, name: str = "sources.yaml") -> frozenset | LoadStop:
    """The registered sha256 set from manifest text (also used to check a new manifest before it is written)."""
    try:
        doc = parse(text)
    except LoadError as e:
        return LoadStop("material.unreadable", MappingProxyType({"file": name, "detail": str(e)[:200]}))
    path = Path(name)
    rows = (doc or {}).get("sources", []) if isinstance(doc, Mapping) else None
    if not isinstance(rows, list) or not all(isinstance(r, Mapping) and _is_sha(r.get("sha256")) for r in rows):
        return LoadStop("material.unreadable", MappingProxyType(
            {"file": Path(path).name, "detail": "sources is a list of rows, each with a 64-hex sha256"}))
    return frozenset(r["sha256"] for r in rows)


#: Review 2 M-C2-12: the refusal ids a record may name (an edge's or an edge_above's `refusal`, a refusal region's `id`),
#: the ids a record view gives for a refused read (material_view's RecordRefusal at a window or region); a record's
#: refusal text is returned verbatim, so a misspelt id loaded, passed P4 (which compared the string with itself) and
#: reached the answer
RECORD_REFUSAL_IDS = frozenset({"input.material_out_of_data", "input.material_above_solid_window"})


def _refusal_ids(x, path, file):
    """Every `refusal` text and every refusal region's `id` in the record names a RECORD_REFUSAL_IDS entry."""
    if isinstance(x, Mapping):
        for k, v in x.items():
            sub = f"{path}.{k}"
            if k == "refusal" and isinstance(v, str) and v not in RECORD_REFUSAL_IDS:
                raise _Stop("material.bad_shape", file=file, path=sub, expected=f"one of {sorted(RECORD_REFUSAL_IDS)}",
                            got=repr(v)[:60])
            if k == "refusals" and isinstance(v, (list, tuple)):
                for i, r in enumerate(v):
                    if isinstance(r, Mapping) and r.get("id") not in RECORD_REFUSAL_IDS:
                        raise _Stop("material.bad_shape", file=file, path=f"{sub}[{i}].id",
                                    expected=f"one of {sorted(RECORD_REFUSAL_IDS)}", got=repr(r.get("id"))[:60])
            _refusal_ids(v, sub, file)
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            _refusal_ids(v, f"{path}[{i}]", file)


def _box_order(x, path, file):
    """Review 2 M-C2-04: every box is ordered — wherever a mapping holds p_min and p_max (or t_min and t_max) as numbers,
    min ≤ max (.inf allowed above). Windows, γ windows, data ranges, overlaps, sampling and refusal boxes, constants
    spans and field boxes alike; an inverted one loaded, never answered and slipped past P4."""
    if isinstance(x, Mapping):
        for lo, hi in (("p_min", "p_max"), ("t_min", "t_max")):
            a, b = x.get(lo), x.get(hi)
            if _is_number(a) and _is_number(b) and float(a) > float(b):
                raise _Stop("material.bad_shape", file=file, path=f"{path}.{lo}", expected=f"{lo} ≤ {hi}",
                            got=f"{lo} {a!r} > {hi} {b!r}")
        for k, v in x.items():
            _box_order(v, f"{path}.{k}", file)
    elif isinstance(x, (list, tuple)):
        for i, v in enumerate(x):
            _box_order(v, f"{path}[{i}]", file)


def check_record(raw, file: str, registered: frozenset = frozenset()) -> Mapping | LoadStop:
    """One record's load rules; the record (deep-frozen) or the first STOP."""
    cites: list = []
    try:
        _section(raw, "record", "record", file, cites)
        for path, sha in cites:
            if sha not in registered:
                raise _Stop("material.unregistered_source", file=file, path=path, sha256=str(sha))
        if raw["id"] != Path(file).stem:
            raise _Stop("material.id_mismatch", file=file, id=raw["id"])
        _box_order(raw, "record", file)
        _refusal_ids(raw, "record", file)
        _kind(raw, file)
        _curves(raw, file)
        _crossings(raw, file)
        _source_seams(raw, file)
        _source_joins(raw, file)
        _disclosures(raw, file)
        _curve_ends(raw, file)
        _bands(raw, "record", file)
        for ph in raw["phases"]:
            _edges(ph, file)
            _library_thermal(ph, file)
            _gamma(ph, file)
            _gamma_tiling(ph, file)
            _gamma_constants(ph, file)
            _sources_and_joins(ph, file)
            _reference_and_sets(ph, file)
            _evaluators(ph, file)
            _table(ph, file)
    except _Stop as s:
        return s.stop
    return freeze(raw)


def load(directory: Path = MATERIALS_DIR, manifest: Path | None = None,
         allow_development: bool = False, only=None) -> Registry | LoadStop:
    """Every record in `directory` (schema and manifest excepted), checked; the registry or the first STOP.
    `allow_development` admits a development assemblage record; only tests set it (never an env var or an Option).
    `only` (review 2 SP-M-06): the record ids a solve names; then just those files and the records they name in turn
    (an assemblage record's hand-over) are read and checked, so a solve naming fe_prem does not parse, check and hash
    every record, and a STOP in a record it never reads does not refuse it. None: every record, as before."""
    registered = read_manifest(Path(directory) / "sources.yaml" if manifest is None else manifest)
    if isinstance(registered, LoadStop):
        return registered
    out, unavailable, shas, tables = {}, {}, {}, {}   # shas: a library's tree sha, computed once per load (68 N30)
    files = sorted(Path(directory).glob("*.yaml"))
    if only is not None:
        want, seen = set(only), set()
        while want - seen:                           # the named records and what they name (the hand-over), by stem
            for stem in sorted(want - seen):
                seen.add(stem)
                f = Path(directory) / f"{stem}.yaml"
                if not f.is_file() or f.name in NOT_RECORDS:
                    continue
                try:
                    asm = parse(f.read_text(encoding="utf-8")).get("assemblage") or {}
                    named = (asm.get("handover"), (asm.get("read") or {}).get("above"))   # board 2-99: and what its read names
                except (LoadError, OSError, AttributeError):
                    named = ()                       # the check below names a broken file
                want.update(x for x in named if isinstance(x, str))
        files = [f for f in files if f.stem in seen]
    for f in files:
        if f.name in NOT_RECORDS:
            continue
        try:
            raw = parse(f.read_text(encoding="utf-8"))
        except (LoadError, OSError) as e:
            return LoadStop("material.unreadable", MappingProxyType({"file": f.name, "detail": str(e)[:200]}))
        rec = check_record(raw, f.name, registered)
        if isinstance(rec, LoadStop):
            return rec
        if rec["id"] in out or rec["id"] in unavailable:
            return LoadStop("material.duplicate_id", MappingProxyType({"file": f.name, "id": rec["id"]}))
        pin = _library_pin(rec, f.name, shas)
        if pin is not None:                         # that record only: the others still load (impl note 1 §6)
            unavailable[rec["id"]] = pin
            continue
        if rec["kind"] == "assemblage":
            try:
                tables[rec["id"]] = _assemblage_table(rec, f.name, Path(directory), allow_development)
            except _Stop as s:
                return s.stop
        if "handover_table" in rec:
            try:
                tables[rec["id"]] = _handover_table(rec, f.name, Path(directory))
            except _Stop as s:
                return s.stop
        if "fit_table" in rec:
            try:
                tables[rec["id"]] = _fit_table(rec, f.name, Path(directory))
            except _Stop as s:
                return s.stop
        miss = triple_point_misses(rec, f.name)
        if miss is not None:
            return miss
        conflict = source_conflicts(rec, f.name)
        if conflict is not None:
            return conflict
        out[rec["id"]] = rec
    keys = {}
    for rid, rec in out.items():                     # one assemblage record per composition (silicate registration
        if rec["kind"] == "assemblage":              # §2.1): the resolver matches exactly one (68 R4 on aa48d1bf)
            if rec["composition_key"] in keys:
                return LoadStop("material.kind_rule", MappingProxyType({
                    "file": f"{rid}.yaml", "why": f"composition_key {rec['composition_key']} is also "
                                                  f"{keys[rec['composition_key']]}'s: one assemblage record per "
                                                  "composition"}))
            keys[rec["composition_key"]] = rid
    warns = tuple(w for rec in out.values() for w in multi_source_warnings(rec, f"{rec['id']}.yaml"))
    return Registry(MappingProxyType(out), MappingProxyType(unavailable), warns, allow_development,
                    MappingProxyType(tables))


def _source_key(cite) -> str | None:
    """A cite's family key: the library pin «name@version» for {library: …}, the cached file for {cache: …}."""
    if isinstance(cite, Mapping):
        if "library" in cite:
            return str(cite["library"])
        if "cache" in cite:
            return str(cite["cache"])
    return None


def _eos_keys(eos: Mapping) -> set:
    """The family keys an eos answers from: its library pin «name@version», else every cached file its constants
    cite, the reference state included (design note 4 item 3 as frozen; directing on 68's D4)."""
    if eos.get("form") == "library":
        return {f"{eos['library']['name']}@{eos['library']['version']}"}
    keys = set()

    def walk(x):
        if isinstance(x, Mapping):
            k = _source_key(x.get("source")) if "source" in x else None
            if k is not None:
                keys.add(k)
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk(eos)
    return keys


def answering_keys(ph: Mapping) -> set:
    """Design note 4 item 3: the family keys of every source that answers values in a phase: its own eos, both sides
    of a taper / blend / seam join, and a cross-check's preferred side when it declares an eos other than the
    phase's own. Cross-check sources that never answer do not count."""
    keys = set(_eos_keys(ph["eos"]))
    srcs = {s["id"]: s for s in ph.get("sources", ())}
    for j in ph.get("joins_within", ()):
        if j["kind"] in ("taper", "blend", "seam", "k_join"):
            ids = j["between"]
        elif j["kind"] == "cross_check" and srcs[j["between"][0]].get("eos") is not None \
                and srcs[j["between"][0]]["eos"] != ph["eos"]:
            ids = j["between"][:1]
        else:
            ids = []
        for sid in ids:
            s = srcs[sid]
            keys |= _eos_keys(s["eos"]) if s.get("eos") is not None else {_source_key(s["source"])} - {None}
    return keys


def multi_source_warnings(rec: Mapping, file: str) -> list:
    """Design note 4 item 3: a phase where a source outside the record's primary_family answers, with no
    multi_source_reason, is a `material.multi_source` warning (never a STOP). A record without primary_family is not
    checked yet (it becomes a STOP from P7's guide onward)."""
    fam = rec.get("primary_family")
    if fam is None:
        return []
    family = set(fam["sources"])
    out = []
    for ph in rec["phases"]:
        outside = sorted(answering_keys(ph) - family)
        if outside and "multi_source_reason" not in ph:
            out.append(LoadStop("material.multi_source", MappingProxyType(
                {"file": file, "phase": ph["id"], "sources": tuple(outside), "family": fam["name"]})))
    return out


def source_conflicts(rec: Mapping, file: str) -> LoadStop | None:
    """Impl note 3 A3: the conflict gate, for blends only (a cross-check is banded, never gated; A2). On the join's
    declared grid inside the overlap box, r = |Δρ|/σ_allow per node; any node with r > K_GATE is the load STOP
    material.source_conflict, naming the sources, the max r and its node, σ_allow and how it was formed, and k. A grid
    with no valid node is the same STOP (the gate cannot pass unseen)."""
    gated = [(pi, j) for pi, ph in enumerate(rec["phases"]) for j in ph.get("joins_within", ()) if j["kind"] == "blend"]
    if not gated or any(ph["eos"]["form"] in CONTEXT_FORMS for ph in rec["phases"]):   # a context record: never here
        return None
    from solver import material_joins as mj
    from solver import material_view as mv
    from solver import stepper as st
    view = mv.RecordView(rec, 0.0)
    for pi, j in gated:
        out = mj.cross_check(view, pi, j)
        ev = {"file": file, "phase": rec["phases"][pi]["id"], "sources": tuple(j["between"]), "quantity": "rho",
              "k": K_GATE, "sigma_allow_formed": "max (shared data)" if "shared_data" in j else "quadrature"}
        if isinstance(out, st.Stop):
            return LoadStop("material.source_conflict", MappingProxyType(
                {**ev, "max_r": None, "node": None, "sigma_allow": None}))
        bad = next((n for n in out["nodes"] if n.get("stop")), None)
        if bad is not None:                         # 68 H1: a blend cannot form where a side cannot answer
            side = next(sid for sid in j["between"]
                        if isinstance(view.source_density(pi, sid, bad["p"], bad["t"]), st.Stop))
            return LoadStop("material.source_conflict", MappingProxyType(
                {**ev, "max_r": None, "node": (bad["p"], bad["t"]), "sigma_allow": None,
                 "sigma_allow_formed": f"side {side} cannot answer at this node; narrow the overlap"}))
        nf = next((x for x in out["nodes"] if "r" in x and not (math.isfinite(x["sigma_allow"])
                                                                 and not math.isnan(x["r"]))), None)
        if nf is not None:                          # review 2 M-C2-01: a NaN σ (a refusing moved-parameter view)
            return LoadStop("material.source_conflict", MappingProxyType(     # masked every other node's r
                {**ev, "max_r": None, "node": (nf["p"], nf["t"]), "sigma_allow": None,
                 "sigma_allow_formed": f"σ_allow not finite at this node ({nf['sigma_allow']!r}): a source's σ could "
                                       "not be formed there; the gate cannot pass unseen"}))
        if out["max_r"] > K_GATE:
            n = max((x for x in out["nodes"] if "r" in x), key=lambda x: x["r"])
            return LoadStop("material.source_conflict", MappingProxyType(
                {**ev, "max_r": n["r"], "node": (n["p"], n["t"]), "sigma_allow": n["sigma_allow"]}))
    return None


def triple_point_misses(rec: Mapping, file: str) -> LoadStop | None:
    """Impl note 6 item 4 (68 (2)): at each declared mixed triple point, every declared curve between two of its phases
    passes within dp of the printed P at the printed T (the check is at that T, so dt is recorded but the printed T is
    taken as exact; 68 N36), and so does the min-G boundary between two of its gibbs
    phases (located by bisection in P over their G difference within ±2·dp, clipped to both phases' windows: a crossing
    farther away is a miss anyway, and the bracket keeps the library inside its own range)."""
    tps = rec.get("triple_points") or ()
    if not tps or any(ph["eos"]["form"] in CONTEXT_FORMS for ph in rec["phases"]):   # a context record: never here
        return None
    from solver import material_library as ml     # slot 2-b: choice_g
    from solver import material_view as mv
    view = mv.RecordView(rec, 0.0)
    kinds = {ph["id"]: ph["field"]["kind"] for ph in rec["phases"]}
    by_id = {ph.id: ph for ph in view.phases}
    for tp in tps:
        names = list(tp["phases"])
        p0, t0 = float(tp["p"]["value"]), float(tp["t"]["value"])
        dp = float(tp["tolerance"]["dp"])

        def stop(why):
            return LoadStop("material.triple_point_miss", MappingProxyType({"file": file, "phases": names, "why": why}))
        if "unchecked" in tp:                         # listed, not checked: only inside a declared refusal region (c8)
            if view.refusal_region_at(p0, t0) is None:
                return stop("marked unchecked but no declared refusal region holds the point")
            continue
        for b in rec.get("boundaries", ()):
            if set(b["between"]) <= set(names) and b["curve"]["form"] != "library":     # a library line: the gibbs pairs below
                pb = view.boundary_pressure(b["curve"], t0)
                if pb is None or abs(pb - p0) > dp:
                    return stop(f"curve {tuple(b['between'])} at {t0:g} K is {pb!r} Pa, not within {dp:g} of {p0:g}")
        gib = [n for n in names if kinds.get(n) == "gibbs"]
        for i in range(len(gib)):
            for j in range(i + 1, len(gib)):
                pa, pb_ = by_id[gib[i]], by_id[gib[j]]
                a, b = pa.library, pb_.library

                def dg(p):
                    return ml.choice_g(a.at(p, t0)) - ml.choice_g(b.at(p, t0))     # slot 2-b
                # c8 on 81b42e17: the bracket stays inside both phases' windows, so the library is never asked past
                # its range; a crossing outside that interval is a miss by name
                lo, hi = max(p0 - 2 * dp, pa.p_min, pb_.p_min), min(p0 + 2 * dp, pa.p_max, pb_.p_max)
                if not lo < hi:
                    return stop(f"min-G boundary {gib[i]}–{gib[j]}: the windows share no P within ±{2 * dp:g} Pa "
                                f"of {p0:g}")
                try:
                    flo, fhi = dg(lo), dg(hi)
                    if not sg.nan_free(flo, fhi, site="material_registry.min_g.bracket") or flo * fhi > 0.0:
                        return stop(f"min-G boundary {gib[i]}–{gib[j]} not found in [{lo:g}, {hi:g}] Pa (±{2 * dp:g} "
                                    f"of {p0:g}, inside both windows)")
                    for _ in range(60):
                        mid = 0.5 * (lo + hi)
                        fm = dg(mid)
                        if fm != fm:                         # a NaN probe: a miss by name (nanbisect plan)
                            sg.nan_seen("material_registry.min_g.bisect")
                            return stop(f"min-G boundary {gib[i]}–{gib[j]}: ΔG is NaN at {mid:g} Pa, {t0:g} K")
                        if (fm > 0.0) == (flo > 0.0):
                            lo, flo = mid, fm
                        else:
                            hi = mid
                except ImportError:                          # 68 N36: an import failure is not a miss
                    raise
                except Exception as e:                       # a library failure at the point is a miss, by name
                    return stop(f"min-G boundary {gib[i]}–{gib[j]} could not be evaluated: {e}")
                if abs(0.5 * (lo + hi) - p0) > dp:
                    return stop(f"min-G boundary {gib[i]}–{gib[j]} at {t0:g} K is {0.5 * (lo + hi):g} Pa, "
                                f"not within {dp:g} of {p0:g}")
    return None


def _library_pin(rec: Mapping, file: str, shas: dict) -> LoadStop | None:
    from solver import material_library as ml
    for ph in rec["phases"]:
        lib = ph["eos"].get("library")
        if ph["eos"]["form"] == "library" and lib is not None:
            if lib["name"] not in shas:
                shas[lib["name"]] = ml.tree_sha256(lib["name"]) if lib["name"] in ml.PACKAGES else None
            got = ml.check_pin(lib, shas[lib["name"]])
            if got is not None:
                return LoadStop("material.library_pin", MappingProxyType({"file": file, "why": got.why}))
            why = ml.check_fixed(lib)                     # 2-45 §2 (A): after the pin, so the file read is the pinned one
            if why is not None:
                return LoadStop("material.library_fixed", MappingProxyType({"file": file, "phase": ph["id"], "why": why}))
            if lib.get("solvent") is not None:            # slot 2-b
                why = ml.check_solvent(lib, joined=any(ph["id"] in (x if isinstance(x, (list, tuple)) else [x])
                                                     for j in rec.get("source_joins") or () for x in j["between"]))
                if why is not None:
                    return LoadStop("material.library_solvent", MappingProxyType({"file": file, "phase": ph["id"], "why": why}))
    return None
