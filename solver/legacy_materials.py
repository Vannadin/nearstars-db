# phase-1 물질 어댑터 — 옛 engine/eos 재료와 interior 의 단열 기울기 경로를 MaterialView 규약 뒤에 둔다 (설계 §X4)
"""Phase-1 material adapter: today's engine materials behind the `MaterialView` protocol.

Frozen design: rewrite/phase1-design.frozen.md §X4, §A1.1 (dT/dP from the view), §A6 (adapter debt);
registration rewrite/phase1-a1-impl.frozen.md S4. Phase 2 (A4) replaces this module.

The only module under solver/ that imports engine/ (design §L). It reproduces, for one layer material, what the old
integrator's stage function evaluates at 097a8aa3 (engine/interior.py `deriv` and `_dp.dT`, :1533–1604):
- density: `mat.density(_at_floor(max(P, p_stop)), T, t_pot)`, times (1 − porosity) where the body declares one;
  the column-steam stage below water2's table floor; the hot-surface rule (SURF_RHO) for P ≤ 0;
- (dT/dP)_ad: `interior._adiabatic_dtdp(mat, max(P, p_stop), mat.density(_at_floor(max(P, p_stop)), T, t_pot), T,
  t_pot)`, 0 when T ≤ 0 (no declared temperature), unchanged including the melt-window terms and the 0-with-note
  branch for materials without thermal constants.
An `eos.PhaseGap` (and subclasses) becomes a `stepper.Stop("refused", MaterialRefusal)`; nothing is raised.
"""
from __future__ import annotations

import copy
import importlib
import math
import os
import sys
from dataclasses import dataclass
from types import MappingProxyType

from solver import stepper as st

_ENGINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "engine")
if _ENGINE not in sys.path:
    sys.path.insert(0, _ENGINE)

#: «Material data bytes» of solve_id (design §A6; r2 S7 note-4 HOLDs): the engine tree as git tracks it — the blob ids
#: of every tracked engine file outside bodies/, test fixtures, tests, tools, requirements and prose (r2: untracked and
#: generated files must not count). A tracked file modified in the working tree adds its path and content hash, so a
#: dirty tree gets its own id. A fixed function of the tree: no process history, no machine paths, no file reads beyond
#: git's own (r2: no per-solve re-read of every table).
_DATA_SUFFIXES = (".py", ".json", ".yaml", ".yml", ".csv", ".txt", ".npz", ".npy", ".dat", ".h5")
_NOT_DATA_PARTS = ("engine/bodies/", "engine/test_fixtures/", "engine/tools/", "/__pycache__/")


def _counts(path: str) -> bool:
    base = path.rsplit("/", 1)[-1]
    return (path.endswith(_DATA_SUFFIXES) and not base.startswith(("test_", "requirements"))
            and not any(x in path for x in _NOT_DATA_PARTS))


def material_bytes() -> bytes:
    """sha256 over the tracked engine files' (path, blob id) lines of `git ls-files -s`, plus (path, content sha256) of
    every such file modified in the working tree."""
    import hashlib
    import subprocess
    repo = os.path.dirname(_ENGINE)
    ls = subprocess.run(["git", "-C", repo, "ls-files", "-s", "--", "engine"], capture_output=True, text=True,
                        check=True).stdout.splitlines()
    h = hashlib.sha256()
    for line in sorted(ls):
        meta, path = line.split("\t", 1)
        if _counts(path):
            h.update(f"{path} {meta.split()[1]}\n".encode())
    # ls-files -m, not diff: porcelain diff refreshes the index's stat cache and rewrites .git/index (68 N1, light-grid
    # formal step 2); ls-files reads it only, and checks content where the stat differs, so the dirty set is the same
    dirty = subprocess.run(["git", "-C", repo, "ls-files", "-m", "--", "engine"], capture_output=True, text=True,
                           check=True).stdout.split()
    for path in sorted(p for p in dirty if _counts(p)):
        full = os.path.join(repo, path)
        content = open(full, "rb").read() if os.path.isfile(full) else b"<deleted>"
        h.update(f"dirty {path} ".encode() + hashlib.sha256(content).digest())
    h.update(_switch_bytes())
    return h.digest()


def _switch_bytes() -> bytes:
    """P1R-G3-R-01: the two engine switches that change material numbers with no file change, read from the state they
    set (not from the environment, which may have changed since import): NEARSTARS_REFERENCE_BUILD=1 leaves fe_prem
    out of eos.REFERENCE_ADIABAT (the pre-C148 ΔT form); MANTLE_TABLE_DIR moves mantle_composition.TABLE_DIR, whose
    tables are then hashed by name and content (no machine path). The default state adds nothing, so the ids of every
    run without a switch are unchanged."""
    import hashlib
    import importlib
    from pathlib import Path
    eos_ = importlib.import_module("eos")
    mc = importlib.import_module("mantle_composition")
    out = b""
    if "fe_prem" not in eos_.REFERENCE_ADIABAT:
        out += b"switch reference_adiabat fe_prem absent\n"
    table_dir = Path(mc.TABLE_DIR).resolve()
    if table_dir != (Path(mc.HERE) / "mantle_tables").resolve():
        out += b"switch mantle_table_dir\n"
        for f in sorted(table_dir.glob("*.json")):
            out += f.name.encode() + b" " + hashlib.sha256(f.read_bytes()).digest() + b"\n"
    return out


import eos            # noqa: E402  (engine/, 097a8aa3)
import interior       # noqa: E402
import process_state  # noqa: E402
import steam_if97     # noqa: E402
import water2_table   # noqa: E402


@dataclass(frozen=True)
class MaterialRefusal:
    material_id: str
    p: float
    t: float
    kind: str              # the exception class name, e.g. "PhaseGap", "SpinodalGap", "ValueError"
    message_old: str       # the old engine's reason text (oracle T0 match while the adapter is in use)
    axis: str = "P"        # G2-R-03: «T» when the engine's PhaseGap names a temperature; «none» for a ValueError
    too_cold: bool = False # the T wall's side: raise T to pass (True) or lower it (False)


#: MEMO entries filled at import (node and placeholder registries). Clearing them would unregister the engine itself,
#: so they are kept; their description in process_state says «registered at import».
IMPORT_REGISTRIES = frozenset({("provisional", "REGISTRY"), ("registry", "_REGISTRY")})


def _registry_entries():
    for (mod, name), (kind, why, initial) in process_state.REGISTRY.items():
        if kind == process_state.FLAG or (mod, name) in IMPORT_REGISTRIES:
            continue
        try:
            m = importlib.import_module(mod)
        except ImportError:
            continue                      # tooling-only modules may be absent from a solver run
        if hasattr(m, name):
            yield (mod, name, kind, m)


#: MEMOs that are functions of constants or static data by their own REGISTRY text («lazily built table, a function
#: of the constants only», «keyed by the phase constants», «… same arithmetic, same values», «lazily loaded …»), plus
#: the tooling-only checker memos. They cannot carry one solve's state into the next, so they are neither checked
#: nor reset (clearing them would only cost a rebuild).
CONSTANT_MEMOS = frozenset({
    ("rtpress", "_VMIN_TAB"), ("ice_fr2015", "_GL_NODES"), ("mantle_composition", "_TABLE_PHASE"),
    ("mantle_composition", "_TABLES"), ("rocky_roster", "_ROWS"), ("eos", "_SPINODAL"), ("eos", "_PRESSURE_FAST"),
    ("water_table", "_CACHE"), ("water2_table", "_CACHE"), ("paleos", "_FACTS"),
    ("check_refs", "BASENAMES"), ("check_refs", "CACHE")})

#: Audit-only COUNTERs that accumulate across solves for the whole process and are dumped at its exit (the NaN-sign
#: audit, NS_NAN_AUDIT; empty without it). They sit outside every value, so resetting them per solve only loses events:
#: NaN run 2 (artifacts ea-nanbisect-out-e5e65073 ef942f11) kept a multi-solve process's last solve alone. Not reset.
AUDIT_ACCUMULATORS = frozenset({("rootfind", "_AUDIT")})

#: Record-shaped MEMOs: a dict with fixed fields, at rest when every field is empty, None or 0.
RECORD_MEMOS = frozenset({("interior", "_FAMILY_TRAIL")})


def _empty(v) -> bool:
    return v is None or v == 0 or (isinstance(v, (list, set, dict, tuple)) and len(v) == 0)


def _at_rest(key, v) -> bool:
    """A per-solve memo's empty form: None, an empty container (keyed caches must be **empty**, r2 N4), a tuple of
    Nones (rtpress._LAST_LIQUID = (None, None, None)), or a RECORD_MEMOS dict whose fields are all empty."""
    if key in RECORD_MEMOS and isinstance(v, dict):
        return all(_empty(x) for x in v.values())
    if v is None or (isinstance(v, (list, set, dict)) and len(v) == 0):
        return True
    return isinstance(v, tuple) and all(x is None for x in v)


def _counter_at_rest(v) -> bool:
    """A counter's zero form as written in its source: 0, None, an empty container, a list of zeros, or a dict whose
    values are all at rest (eos.DENSITY_BELOW_REF = {"lowest_pa": None, …}, rtpress.OUTSIDE = {"calls": 0, …})."""
    if v is None or (isinstance(v, (int, float)) and v == 0):
        return True
    if isinstance(v, (list, set, tuple)):
        return all(_counter_at_rest(x) for x in v)
    if isinstance(v, dict):
        return all(_counter_at_rest(x) for x in v.values())
    return False


#: Snapshot at the adapter's import (deep copies) of the per-solve MEMOs and the COUNTERs. Restoring a COUNTER keeps
#: its keys (e.g. eos.DENSITY_BELOW_REF["lowest_pa"]); restoring a MEMO gives its empty form, checked here: a memo
#: filled before this import makes the import fail by name (r2). START entries are not snapshotted: they go back to
#: their REGISTRY initial, which equals the source value for both (r2 S4 B1).
_PRISTINE = {(mod, name): copy.deepcopy(getattr(m, name)) for mod, name, k, m in _registry_entries()
             if k != process_state.START and (mod, name) not in CONSTANT_MEMOS}
_NOT_AT_REST = sorted(f"{mod}.{name}" for mod, name, k, m in _registry_entries()
                      if k == process_state.MEMO and (mod, name) not in CONSTANT_MEMOS
                      and not _at_rest((mod, name), getattr(m, name)))
_NOT_AT_REST += sorted(f"{mod}.{name}" for mod, name, k, m in _registry_entries()
                      if k == process_state.COUNTER and not _counter_at_rest(getattr(m, name)))
if _NOT_AT_REST:
    raise ImportError("solver.legacy_materials imported after engine memos or counters were filled: " + ", ".join(_NOT_AT_REST))


def reset_engine_state() -> list:
    """Reset the per-solve entries of engine/process_state.REGISTRY (r2 M11):
    - START → its REGISTRY initial value (equal to the source value);
    - per-solve MEMO → its empty form (snapshotted at rest at import), in place;
    - COUNTER → its value at import, in place (keys kept).
    Not touched: FLAG entries (set and restored in `finally` by their owner, e.g. interior.COMPOSITIONS), the two
    import-time registries (IMPORT_REGISTRIES), the CONSTANT_MEMOS and the AUDIT_ACCUMULATORS. Returns
    [(module, name, kind)] reset."""
    done = []
    initial = {(mod, name): init for (mod, name), (_k, _w, init) in process_state.REGISTRY.items()}
    for mod, name, kind, m in _registry_entries():
        if (mod, name) in CONSTANT_MEMOS or (mod, name) in AUDIT_ACCUMULATORS:
            continue
        fresh = copy.deepcopy(initial[(mod, name)] if kind == process_state.START else _PRISTINE.get((mod, name)))
        cur = getattr(m, name)
        if isinstance(cur, dict) and isinstance(fresh, dict):
            cur.clear()
            cur.update(fresh)
        elif isinstance(cur, list) and isinstance(fresh, list):
            cur[:] = fresh
        elif isinstance(cur, set) and isinstance(fresh, set):
            cur.clear()
            cur.update(fresh)
        else:
            setattr(m, name, fresh)
        done.append((mod, name, kind))
    return done


def flags_snapshot() -> dict:
    """Current values of the FLAG entries (by repr), to check that a solve leaves them as it found them."""
    out = {}
    for (mod, name), (kind, _why, _initial) in process_state.REGISTRY.items():
        if kind != process_state.FLAG:
            continue
        try:
            m = importlib.import_module(mod)
        except ImportError:
            continue
        if hasattr(m, name):
            out[(mod, name)] = repr(getattr(m, name))
    return out


class LegacyView:
    """One layer material as the old integrator sees it. `p_stop` is the outermost material's floor (the oracle's
    surface pressure); `t_pot` the body's potential temperature (today's ΔT-referenced phases need it, W-L11-02);
    `phi0`, `p_cap` the declared porosity law (0 = none); `column_steam` whether the old column-steam stage rule
    applies (no gas envelope and no envelope Z)."""

    def __init__(self, material_id: str, material, t_pot: float, p_stop: float = 0.0,
                 phi0: float = 0.0, p_cap: float | None = None, column_steam: bool = False):
        self.material_id = material_id
        self.mat = material
        self.t_pot = t_pot
        self.p_stop = p_stop
        self.phi0 = phi0
        self.p_cap = p_cap
        self.column_steam = column_steam
        self.lo = getattr(material, "shoot_lo", 0.0)
        self.surface_fallbacks = 0      # SURF_RHO falls back to rho0 (§A1.2): counted here, read into the trace
        self.p_floor = getattr(material, "p_floor", 0.0)
        self._dense = eos.MATERIALS["h2o_liquid_dense"]

    def _at_floor(self, p: float) -> float:
        return self.lo if (self.lo and p < self.lo) else p

    def _refusal(self, exc, p, t):
        gap = isinstance(exc, eos.PhaseGap)                  # 68 H1: a ValueError names no axis and no edge
        t_wall = gap and bool(getattr(exc, "temperature_k", 0.0))
        return st.Stop("refused", MaterialRefusal(self.material_id, p, t, type(exc).__name__, str(exc),
                                                  axis=("T" if t_wall else "P") if gap else "none",
                                                  too_cold=bool(getattr(exc, "too_cold", False))))

    def density(self, p: float, t: float):
        mat = self.mat
        try:
            if (self.column_steam and mat is self._dense and 0.0 < p < water2_table.P_MIN_PA
                    and steam_if97.in_domain(p, t)):
                rho = interior.COLUMN_STEAM.density(p, t)
            elif p > 0.0:
                rho = mat.density(self._at_floor(max(p, self.p_stop)), t, self.t_pot)
            elif interior.SURF_RHO:
                try:
                    rho = mat.density(self._at_floor(max(1.0e5, self.p_stop)), t, self.t_pot)
                except eos.PhaseGap:
                    rho = mat.rho0          # counted on this view (owned by the solve's context), not a module dict
                    self.surface_fallbacks += 1
            else:
                rho = mat.rho0
        except (eos.PhaseGap, ValueError) as exc:          # G3-C-01: the engine's second refusal channel
            return self._refusal(exc, p, t)
        return rho * (1.0 - interior.porosity_at(mat, p, self.phi0, self.p_cap))

    def dtdp(self, p: float, t: float):
        if t <= 0.0:
            return 0.0
        # at the surface start P = 0 the old engine never evaluated dT/dP (its pass ended there); the start is read at
        # the same pressure as the hot-surface density rule (SURF_RHO): max(1 bar, p_stop)
        pe = max(p, self.p_stop) if p > 0.0 else max(1.0e5, self.p_stop)
        try:
            rho = self.mat.density(self._at_floor(pe), t, self.t_pot)
            return interior._adiabatic_dtdp(self.mat, pe, rho, t, self.t_pot)
        except (eos.PhaseGap, ValueError) as exc:          # G3-C-01: the engine's second refusal channel
            return self._refusal(exc, p, t)

    def typed_notes(self, p: float, t: float) -> tuple:
        """The typed notes this view exposes to material_notes.collect (melt-window registration B4, class rule): only
        the window-seam note, for a silicate melt phase read inside the window at P ≥ WINDOW_SEAM_P. state() is
        unchanged, so every other answer through this view keeps its notes bit for bit."""
        if t <= 0.0 or p <= 0.0 or not isinstance(self.mat, eos.Material):
            return ()
        try:
            ph = self.mat.phase_at(max(p, self.p_stop))
        except (eos.PhaseGap, ValueError):
            return ()
        if getattr(ph, "melt", None) != "silicate":
            return ()
        pe = max(p, self.p_stop)
        return tuple(n for n in (window_seam_note(self.material_id, pe, t, ph.melt_variant),
                                 melt_grade_note(self.material_id, pe)) if n is not None)

    def porosity(self, p: float) -> float:
        """φ(P) of the declared porosity law (0 without one), as the old stage applies it (interior.porosity_at)."""
        return interior.porosity_at(self.mat, p, self.phi0, self.p_cap) if self.phi0 > 0.0 else 0.0

    def state(self, p: float, t: float, guess_rho=None):
        """(ρ, (dT/dP)_ad, notes) or a Stop. `guess_rho` is accepted for the X4 signature and unused: the old
        materials keep their own inversion start. Notes: «surface_rho0_fallback» when the hot-surface rule fell back
        to ρ₀ (then (dT/dP)_ad is 0 there: the material refuses the surface state, so it has no gradient);
        «no_thermal_constants» when the material carries none (the old engine's 0-with-note branch)."""
        if p > 0.0 and t > 0.0 and not (self.column_steam and self.mat is self._dense
                                         and p < water2_table.P_MIN_PA and steam_if97.in_domain(p, t)):
            # S1 (G1-SP-01, G2-SP-03, G3-SP-07): density() and dtdp() read mat.density at the same (max(p, p_stop), t);
            # read it once. Same calls, same order, same refusal: bit-identical
            pe = max(p, self.p_stop)
            try:
                raw = self.mat.density(self._at_floor(pe), t, self.t_pot)
                g = interior._adiabatic_dtdp(self.mat, pe, raw, t, self.t_pot)
            except (eos.PhaseGap, ValueError) as exc:
                return self._refusal(exc, p, t)
            has = getattr(self.mat, "has_thermal", None)
            has = has() if callable(has) else has
            return (raw * (1.0 - interior.porosity_at(self.mat, p, self.phi0, self.p_cap)), g,
                    ("no_thermal_constants",) if has is False else ())
        before = self.surface_fallbacks
        rho = self.density(p, t)
        if isinstance(rho, st.Stop):
            return rho
        if self.surface_fallbacks != before:
            return (rho, 0.0, ("surface_rho0_fallback",))
        g = self.dtdp(p, t)
        if isinstance(g, st.Stop):
            return g
        has = getattr(self.mat, "has_thermal", None)          # a property on eos.Material
        has = has() if callable(has) else has
        notes = ("no_thermal_constants",) if (t > 0.0 and has is False) else ()
        return (rho, g, notes)


def table_step_cap(phase, p):
    """Phase-1 design note 12: a legacy table phase's fine scale, one ln P cell of its table [Pa], else None.
    Its blend band's entry and exit curves g = E(P) − T_STEP/2 − T_ad (TablePhase._w) move cell by cell with the
    table's upper edge E(P); a step longer than a cell can carry both crossings and land neither (Mars 1793 K: one
    step 1.56 → 2.4 GPa skipped the 15 MPa bump at 1.715–1.73 GPa, which jumped F by ±2–4e-5 between passes)."""
    f = table_cell_factor(phase)
    return None if f is None else p * f


def table_cell_factor(phase):
    """exp(narrowest ln P cell) − 1 of a legacy table phase, else None: table_step_cap's constant (S1: G1-SP-02,
    G2-SP-05, G3-SP-10 — the caller computes it once per phase, not per step)."""
    key = getattr(phase, "table_key", "")
    if not key:
        return None
    tab = importlib.import_module("mantle_composition")._TABLES[key]
    return math.exp(min(b - a for a, b in zip(tab.lnp, tab.lnp[1:]))) - 1.0   # the narrowest cell, everywhere


def table_band(phase):
    """Phase-1 design note 12a: the blend band of a legacy table phase, else None, as (edge, offset, width, lnp,
    secant, t_lo). TablePhase._w = h((E(P) − T_STEP/2 − T)/BLEND_K) · h((T − T_LO)/BLEND_K): with g = E(P) − offset − T
    the band is 0 < g < width (w strictly between 0 and 1; w = 1 above it, the old phase below it). secant[i] is
    |ΔE / Δ ln P| of node cell i (inf beside an empty column). Computed once per phase by the caller."""
    key = getattr(phase, "table_key", "")
    if not key:
        return None
    mc = importlib.import_module("mantle_composition")
    tab = mc._TABLES[key]
    sec = tuple(abs((b - a) / (y - x)) if math.isfinite(a) and math.isfinite(b) else math.inf
                for a, b, x, y in zip(tab.edge, tab.edge[1:], tab.lnp, tab.lnp[1:]))
    return tab.edge_at, 0.5 * mc.T_STEP, mc.BLEND_K, tuple(tab.lnp), sec, mc.T_LO


def ammonia_isotherms() -> tuple:
    """The ammonia table's isotherm nodes [K] (Bethkenhagen+ 2013 Table I, engine/ammonia_table.T_K): interpolation
    switches isotherm pair there, so the integrand has a kink in T (located as events, design §A1.3)."""
    import ammonia_table
    return tuple(float(t) for t in ammonia_table.T_K)


BASAL_CONST = "silicate_basal_const"


#: Water-family materials (interior.VOLATILE_NAMES at 097a8aa3). The old integrator chooses among them per step
#: (liquid_material, with_rock / with_ices, the liquid-crust refusal); that dispatch is not in the phase-1 adapter
#: (registration note 2), so a layer of one of them is a named refusal until it is ported.
NOT_PORTED = frozenset(interior.VOLATILE_NAMES)


def _has_water(mat) -> bool:
    """A water-family material, or a mixture holding one (with_rock / with_ices / envelope water)."""
    if getattr(mat, "name", "") in NOT_PORTED or interior._volatile(mat):
        return True
    return any(w > 0.0 and _has_water(m) for m, w in (getattr(mat, "parts", None) or ()))


def resolve(layer, t_pot: float, p_stop: float, column_steam: bool = False):
    """The view of one layer (S7). Plain ids are engine MATERIALS keys (eos.py:4431 + CORE_BOX_MATERIALS); the basal
    constant-density layer is `silicate_basal_const` with params.density. Composition-built materials (declared or
    fitted cores, declared mantles) are built inside their old contexts by the caller per trial (not here).
    Returns a LegacyView, or None for an id this adapter cannot build (the caller refuses input.unknown_material)."""
    params = layer.params or {}
    if layer.material == BASAL_CONST:
        rho = params.get("density")
        rho = getattr(rho, "value", rho)
        if rho is None:
            return None
        return LegacyView(BASAL_CONST, interior.BasalConstDensity(float(rho)), t_pot, p_stop)
    if layer.material in NOT_PORTED or layer.material.startswith(("h2o", "steam")):
        return None
    mat = interior.MATERIALS.get(layer.material)
    if mat is None or _has_water(mat):
        return None
    phi0 = params.get("initial_porosity")      # one name for φ₀, declared or fit (phase-1 design note 14 item 2)
    p_cap = params.get("porosity_p_cap")
    return LegacyView(layer.material, mat, t_pot, p_stop,
                      phi0=float(getattr(phi0, "value", phi0) or 0.0),
                      p_cap=None if p_cap is None else float(getattr(p_cap, "value", p_cap)),
                      column_steam=column_steam)


# ── S10 builders (registration note 5 item 3b/3c): composition-built materials, made as the old context managers make
#    them, but never registered in MATERIALS and never swapping COMPOSITIONS (FLAG state) ──────────────────────────────

def _pin_of(o: float, c: float) -> str:
    for pin, v in interior.LIGHT_ELEMENT_PINS.items():
        if v["O"] == o and v["C"] == c:
            return pin
    return f"o{o}_c{c}"


class LegacyMaterials:
    """validate's Materials (D-A7-4) for the production loads (phase-1 design note 14 item 4, r2 H1 on note A6).

    `known`: an engine MATERIALS id, one of the three built ids, or a record id. Record ids come from the registry
    the run already loaded (`registry`, switch-over note 5: one load per run, passed down). Without one, the registry
    is loaded `only` the id asked about, once per id (Mars to the record, named item). If that load stops, `known`
    answers True for a non-engine id, so solve refuses it by name (`input.material_registry`) as today, not a second,
    different id at load.
    `composition_window`: None for every id until D2 gives windows (no window check changes in this batch).
    `pressure_floor`: the engine material's p_floor (0 when absent); a built id reads its base material; a record
    gives None until records carry one."""

    BUILT = MappingProxyType({"fe_core_light": "fe_prem", "silicate_decl": "silicate", BASAL_CONST: "silicate"})

    def __init__(self, registry=None):
        self._reg, self._loaded = registry, registry is not None
        self._only = {}                                  # id → the registry loaded `only` that id (Mars to the record)

    def _registry(self, material_id: str):
        """The registry the run passed, else one loaded `only=[material_id]` (the record and what it names), once per id
        and instance. Mars to the record (named item, directing 12-08): a full load parsed and checked every record —
        three assemblage tables' check_table / s_monotone, ≈ 5.5 s on the Mac — on every v1 Mars load, for one id. An
        unknown id gives a registry without it (known False, as before); a stop in that record's own file is a LoadStop
        (known True, solve names it, as before). The full load and its table checks still run in the wired steps that
        load the whole registry (test_run_oracle, test_crust_rr, test_d2_store, derived 7-fall-sets' stamp check)."""
        if self._loaded:
            return self._reg
        if material_id not in self._only:
            from solver import material_registry as mr
            self._only[material_id] = mr.load(only=[material_id])
        return self._only[material_id]

    def known(self, material_id: str) -> bool:
        if material_id in interior.MATERIALS or material_id in self.BUILT:
            return True
        reg = self._registry(material_id)
        if not hasattr(reg, "known"):                      # the registry stopped: solve names it
            return True
        return reg.known(material_id) or reg.get(material_id) is not None

    def composition_window(self, material_id: str, system: str):
        return None

    def record_components(self, material_id: str):
        """The elements an alloy_mix record's rows name (iron-alloy record registration §1.3), or None: an engine or
        built id, a record of any other form, or a registry that stopped (solve then names the stop)."""
        if material_id in interior.MATERIALS or material_id in self.BUILT:
            return None
        reg = self._registry(material_id)
        rec = reg.get(material_id) if hasattr(reg, "known") else None
        if not hasattr(rec, "get") or "phases" not in rec:
            return None
        for ph in rec["phases"]:
            am = ph["eos"].get("alloy_mix")
            if am is not None:
                return tuple(r["element"] for r in am["rows"])
        return None

    def pressure_floor(self, material_id: str):
        mat = interior.MATERIALS.get(self.BUILT.get(material_id, material_id))
        if mat is None:
            return None
        parts = getattr(mat, "parts", None)
        if parts:
            return max((float(getattr(m, "p_floor", 0.0) or 0.0) for m, w in parts if w > 0.0), default=0.0)
        return float(getattr(mat, "p_floor", 0.0) or 0.0)


def build_fe_core_light(s: float, o: float, c: float):
    """The liquid Fe–S–O–C core material at S = s, O = o, C = c (mass fractions), as `interior._sulphur_core` builds it
    (core_mole_fractions → the two-anchor Huang+ 2023 phases in a Material with the fit-floor reasons; core two-anchor
    registration §1–§2; at 097a8aa3 it was huang_core_phase(x, "19GPa"), one anchor)."""
    x = eos.core_mole_fractions({"S": s, "O": o, "C": c})
    name = f"fe_core_fit_s{s * 100:.4f}_{_pin_of(o, c)}"
    return eos.Material(
        name, f"액체 Fe–S–O–C · S {s * 100:.4f} wt% ({_pin_of(o, c)})",
        (eos.huang_core_phase(x),), fit_composition="Fe-S-O-C", role="core",
        gap_reason="이 재질은 상이 하나라 상 **사이** 빈 구간이 없다",
        under_reason=eos.FE_S_FIT_FLOOR_REASON, floor_source=eos.FE_S_FIT_FLOOR_SOURCE,
        over_reason=eos.HUANG_CEILING_REASON)


class _MeltPhase:
    """The two attributes `eos.Material._latent_cp` reads of a phase: a silicate melt and its solidus variant."""
    melt = "silicate"

    def __init__(self, variant: str):
        self.melt_variant = variant


def silicate_melt_mix(p: float, t: float, variant: str, rho_s: float, dtdp_s: float, cp_s: float):
    """Phase 1's melt window (C120; addendum 4; C120b) with the solid's terms supplied by the caller: an assemblage
    record's ρ_s, its dT/dP field and the table's c_P (silicate record registration post-freeze note 3 §1; r2 78af8983).
    Returns (ρ, dT/dP, φ). φ = `eos.silicate_melt_fraction(p, t, variant)`, 0 below the solidus (ρ_s and dtdp_s exactly);
    at φ ≥ 1 the RTpress liquid alone, with no solid read; in the window 1/ρ = (1 − φ)/ρ_s + φ/ρ_ℓ and
    dT/dP = `eos.Material._latent_window`(mixed, c_P,mix), the isentropic window (c_P,mix·mixed + L·X)/(c_P,mix + L)
    with mixed = [(1 − φ)c_P,s·dtdp_s + φc_P,ℓ·dtdp_ℓ]/c_P,mix and c_P,mix = (1 − φ)c_P,s + φc_P,ℓ (melt-window
    registration §3 (b); called, never copied: C120b keeps the latent formula in one place), as
    `interior._adiabatic_dtdp` forms it. RTpress's own refusal (eos.PhaseGap) propagates."""
    import rtpress
    phi = silicate_melt_phi(p, t, variant)
    if phi <= 0.0:
        return rho_s, dtdp_s, 0.0
    rho_l, grad_l, cp_l = rtpress.liquid(p, t)
    dtdp_l = grad_l * t / p
    if phi >= 1.0:
        return rho_l, dtdp_l, 1.0
    rho = 1.0 / ((1.0 - phi) / rho_s + phi / rho_l)
    w_s, w_l = (1.0 - phi) * cp_s, phi * cp_l
    mixed = (w_s * dtdp_s + w_l * dtdp_l) / (w_s + w_l) if w_s + w_l > 0.0 else dtdp_l
    return rho, eos.Material._latent_window(_MeltPhase(variant), p, t, mixed, w_s + w_l), phi


#: the window-seam note's pressure (melt-window registration §2 B2): at and above the 140 GPa rock → MgSiO₃ seam the
#: melting curves jump (140 GPa; the 173.6 GPa Deng join is continuous, and 200 GPa is no seam since Deng ppv runs to 500 GPa) and no latent term covers a jump crossed inside the window; module-level so
#: the planted test can lower it into a validation walk's window
WINDOW_SEAM_P = eos.SILICATE_ROCK_MAX_PA
WINDOW_SEAM_PHASE = "silicate_melt_window"
WINDOW_SEAM_NOTE = ("melt window past the 140 GPa curve seam: the solidus/liquidus jump at 140 GPa and no "
                    "latent term covers a jump crossed inside the window (melt-window registration §2: 140 GPa "
                    "ends the window, forfeiting up to ≈ 220–317 K; 20 GPa ≤ 2 K; the Deng bdg → ppv join at 173.6 GPa "
                    "is continuous in value since the window-edge item, and 200 GPa is no seam since Deng ppv runs to "
                    "500 GPa)")


def window_seam_note(material_id: str, p: float, t: float, variant: str):
    """The typed seam note for a read at (p, t), or None: 0 < φ < 1 at P ≥ WINDOW_SEAM_P (registration §2 B2, B4)."""
    if p < WINDOW_SEAM_P:
        return None
    phi = silicate_melt_phi(p, t, variant)
    if not 0.0 < phi < 1.0:
        return None
    from solver import material_view as mv
    return mv.DeclaredNote(material_id, WINDOW_SEAM_PHASE, WINDOW_SEAM_NOTE)


#: the melting-curve grade note's pressure (window-edge item, owner 2026-10-19; directing's N1): a silicate melt read above
#: it reads Deng's ppv fit past its own ~200 GPa caveat, graded-extrapolation inside Fei+ 2021's printed pair; module-level
#: so the planted test can lower it into a validation walk
MELT_GRADE_P = eos.DENG_CEILING_PA
MELT_GRADE_PHASE = "silicate_melt_curve_grade"
MELT_GRADE_NOTE = "graded-extrapolation: " + eos.SILICATE_MELT_GRADE_REASON


def melt_grade_note(material_id: str, p: float):
    """The typed grade note for a silicate melt-curve read at p, or None: MELT_GRADE_P < p ≤ 500 GPa (the curve's end; above
    it the curve refuses by name). Every silicate melt phase read reads the curves (φ), so the rule is on P alone."""
    if not MELT_GRADE_P < p <= eos.SILICATE_MELT_MAX_PA:
        return None
    from solver import material_view as mv
    return mv.DeclaredNote(material_id, MELT_GRADE_PHASE, MELT_GRADE_NOTE)


def silicate_melt_phi(p: float, t: float, variant: str) -> float:
    """φ as `silicate_melt_mix` takes it (0 off the curve, below the solidus, or without P and T)."""
    return (eos.silicate_melt_fraction(p, t, variant) or 0.0) if (p > 0.0 and t > 0.0) else 0.0


def silicate_solidus_onset(p: float, t: float, variant: str) -> list:
    """Legacy `Material.onset_curves`'s silicate row for one variant: [("고상선", T_sol(P))], or [] off the curve
    (eos.silicate_solidus returns None past its end), for an assemblage record's onset events (registration §3.1)."""
    if p <= 0.0 or t <= 0.0:
        return []
    sol = eos.silicate_solidus(p, variant)
    return [] if sol is None else [("고상선", sol)]


def build_silicate_decl(wt: dict):
    """The declared-mantle silicate for oxide wt% `wt`: the object `mantle_composition.declared(wt)` installs as
    MATERIALS["silicate"] (table_material over the base silicate), built without the swap. Returns None with the old
    refusal text when the table is missing."""
    import mantle_composition
    tab, why = mantle_composition.load(dict(wt))
    if why:
        return None, why
    return mantle_composition.table_material(interior.MATERIALS["silicate"], tab.key), None
