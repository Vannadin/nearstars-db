# 풀이 사이에 남는 모듈 수준 상태를 한 곳에 등록하고 반복 출발점만 초기화하는 레지스트리 (structure-grid 덧붙임 44)
"""One registry for module-level state that survives from one solve to the next.

Each entry is (module, name, kind, reason). Kinds:
- ``start``   — the previous solve's answer, used only as an iteration's starting point. It can move the
  last digits of the next solve, so `reset()` puts it back to the module's initial value.
- ``memo``    — returns a stored value only for the same key, or a lazily loaded table: harmless.
- ``counter`` — counts events; outside the value path.
- ``flag``    — a build switch.

`test_process_state.py` counts the module-level names that functions rebind with ``global`` or whose
contents functions mutate, and fails on any that is not listed here — a new cache has to be registered.
`reset()` is called per point by `parallel_points` (table building only); node solves elsewhere do not
call it, so shipped values do not move through this module.
"""
from __future__ import annotations

import importlib

START, MEMO, COUNTER, FLAG = "start", "memo", "counter", "flag"

#: (module, name) → (kind, reason, initial value for ``start`` entries)
REGISTRY: dict[tuple[str, str], tuple[str, str, object]] = {
    ("water_hot", "_LAST_DENSITY"): (START, "previous (P, T, rho): secant starting point (C122)", (0.0, 0.0, 0.0)),
    ("fermi", "_LAST_INVERSE"): (START, "previous (value, eta): Newton starting point", (0.0, 0.0)),
    ("rtpress", "_LAST_LIQUID"): (MEMO, "returned only for the same (P, T)", None),
    ("rtpress", "_VMIN_TAB"): (MEMO, "lazily built table, a function of the constants only", None),
    ("ice_fr2015", "_GL_NODES"): (MEMO, "lazily built quadrature nodes", None),
    ("ice_fr2015", "_CACHE"): (MEMO, "keyed by (name, P, T)", None),
    ("fe_liquid", "_CACHE"): (MEMO, "keyed by (name, P, T), cleared at each structure solve (C161)", None),
    ("fe_liquid", "_VOLUME_MEMO"): (MEMO, "molar volume keyed by (name, P, T), cleared at each structure solve (C161 (4a))", None),
    ("mantle_composition", "_TABLE_PHASE"): (MEMO, "lazily loaded phase table", None),
    ("rocky_roster", "_ROWS"): (MEMO, "lazily loaded roster rows", None),
    ("rocky_roster", "_CACHE"): (MEMO, "keyed by name", None),
    ("eos", "_SPINODAL"): (MEMO, "keyed by the phase constants", None),
    ("eos", "_PRESSURE_FAST"): (MEMO, "pressure closure keyed by the phase constants (C137)", None),
    ("interior", "ADAPTIVE_STATS"): (COUNTER, "step counts", None),
    ("hop_track", "STATS"): (COUNTER, "D2 (D) tracker counts (bisections, trips, carries), reset per run", None),
    ("hop_track", "STEP"): (START, "D2 step state (ratio, h_last, c, ale); hop_track.install saves and restores it per run",
                            {"ratio": 1.0, "h_last": None, "c": 1.0}),
    ("thermal_ale", "STATS"): (COUNTER, "D2 ALE-mode counts (rejects, landings, ramp caps), reset per run", None),
    ("mantle_composition", "TABLE_ASKS"): (COUNTER, "table lookups", None),
    ("rtpress", "OUTSIDE"): (COUNTER, "calls outside the calibration window", None),
    ("rtpress", "CALLS"): (COUNTER, "call count", None),
    ("eos", "P_EDGE_CALLS"): (COUNTER, "edge-evaluator calls", None),
    ("water_table", "_CACHE"): (MEMO, "C157 note 10 PCHIP row coefficients keyed by the static table and its cells (same arithmetic, same values)", None),
    ("water2_table", "_CACHE"): (MEMO, "C157 note 10 PCHIP row coefficients keyed by the static table and its cells (same arithmetic, same values)", None),
    ("smooth_table", "EXTRAPOLATED_READS"): (COUNTER, "C157 note 10 stencil nodes extrapolated next to a ragged table edge (slope estimation only), a count outside values", None),
    ("eos", "DENSITY_REACH"): (COUNTER, "density-fit reach", None),
    ("eos", "DENSITY_BELOW_REF"): (COUNTER, "calls below the reference pressure", None),
    ("eos", "FE_S_MODEL_ASKS"): (COUNTER, "Fe-S model asks", None),
    ("ice_fr2015", "STATS"): (COUNTER, "inversion counts", None),
    ("paleos", "PALEOS_COST"): (COUNTER, "lookup cost", None),
    ("check_refs", "BASENAMES"): (MEMO, "file index of the reference checker (tooling)", None),
    ("check_refs", "CACHE"): (MEMO, "file text read once (tooling)", None),
    ("interior", "_BASAL_INFO"): (MEMO, "side facts keyed by id(structure), cleared at each solve", None),
    ("interior", "_ICE_GRID_DELTA"): (MEMO, "side facts keyed by id(structure), cleared at each solve", None),
    ("interior", "_LITHO_INFO"): (MEMO, "side facts keyed by id(structure), cleared at each solve", None),
    ("interior", "_FAMILY_INFO"): (MEMO, "family-oscillation facts keyed by id(structure), cleared at each solve", None),
    ("interior", "_REF_INFO"): (MEMO, "side facts keyed by id(structure), cleared at each solve (C148)", None),
    ("mantle_composition", "_TABLES"): (MEMO, "lazily loaded mantle tables, keyed", None),
    ("paleos", "_FACTS"): (MEMO, "lazily read table facts, keyed", None),
    ("provisional", "REGISTRY"): (MEMO, "placeholders registered at import", None),
    ("registry", "_REGISTRY"): (MEMO, "node functions registered at import", None),
    ("eos", "VERDICT_ASKINGS"): (COUNTER, "thermal-set verdict asks", None),
    ("ice_fr2015", "CLAMPED_STATES"): (COUNTER, "record of clamped states", None),
    ("rocky_roster", "_FUNNEL"): (COUNTER, "roster funnel counts", None),
    ("samuel_model", "DEFAULT_USES"): (COUNTER, "default-parameter uses", None),
    ("samuel_model", "_RESOLVED"): (MEMO, "board 2-81: melting-curve sets with their hand-over, keyed by the coefficients' values", None),
    ("interior", "COMPOSITIONS"): (FLAG, "constant table swapped inside one call and restored in finally", None),
    ("parallel_points", "_FN"): (FLAG, "the function the helper is solving now", None),
    ("interior", "_REOPEN"): (FLAG, "re-entry guard while re-closing melt families inside one solve, reset in finally", None),
    ("interior", "_FAMILY_TRAIL"): (MEMO, "one solve's outer-loop family record (addendum 57), cleared at each solve", None),
    ("interior", "TIGHT_RECHECKS"): (COUNTER, "C152 note 6: loose-bracket jump or budget refusals re-run as a SHOOT_TOL loop, a count outside values", None),
    ("interior", "STALL_CONTINUATIONS"): (COUNTER, "C152 note 8 (2): continuations run after the named stall exit, a count outside values", None),
    ("interior", "PLATEAU_REOPEN_SKIPS"): (COUNTER, "C152 note 8 (3): answers inside a family re-close that skip plateau detection, a count outside values", None),
    ("interior", "PLATEAU_SCANS"): (COUNTER, "C152 note 8 (3): plateau envelope scans run, a count outside values", None),
    ("interior", "PLATEAU_PROBES"): (COUNTER, "C152 note 8 (3): plateau-uniqueness probe shots, a count outside values", None),
    ("interior", "WALL_LOCATE_SHOTS"): (COUNTER, "C152 rule-4 wall-location shots, a count outside values", None),
    ("structure_grid", "_READS"): (MEMO, "C159 note 1: files opened during one --check run, filled by the audit hook, read by the in-check read guard", None),
    ("structure_grid", "GUARD_RUNS"): (COUNTER, "C159 note 1: how many times the in-check read guard ran, a count outside values", None),
    ("interior", "_ALIVE"): (MEMO, "structure-grid addendum 60 follow-up: every structure integrated in one solve, held so id keys cannot be reused, cleared at each solve", None),
    ("interior", "_SOLVE_DEPTH"): (FLAG, "structure-grid addendum 60 follow-up: nesting depth of live interior.solve calls, restored in finally; only the outermost releases _ALIVE", None),
    ("water_hot", "CLAMPED"): (COUNTER, "density-bracket clamps on any route, a count outside values; integrate reads the first per integration", None),
    ("interior", "_GRAZE_INFO"): (MEMO, "C157 note 5 onset-graze tag keyed by id(structure), cleared at each solve", None),
    ("interior", "_LAST_GRAZE"): (FLAG, "C157 note 5 closest onset approach of the integration in progress, reset at each integration", None),
    ("interior", "_LOOP_TRIALS"): (FLAG, "C157 note 5 trial list of the outer temperature-loop call in progress, reset to None in finally", None),
    ("eos", "VALUE_BOUND_MIXED"): (COUNTER, "E-steps note 6: mixture stencils that crossed a part's value bound (declared gap), a count outside values", None),
    ("interior", "SURF_RHO_FALLBACKS"): (COUNTER, "C164 rule 3 surface half-steps that fell back to the cold rho0, a count outside values", None),
    ("interior", "MELT_SEAMS_LANDED"): (FLAG, "window-edge registration N1: False restores the path before melt-seam landing (controls only)", None),
    ("interior", "STAGE_CLAMP_EVERY_STEP"): (FLAG, "window-edge note 1: False restores the landing-step-only stage clamp (controls only)", None),
    ("interior", "_FOLD_INFO"): (MEMO, "core-tc-fold: continuation facts keyed by id(structure), cleared at each outermost solve", None),
    ("interior", "CONTRACT_SITES_OFF"): (FLAG, "item A A5: test-only mutant switch, the sites restored to ecb355d7 behaviour; empty on every shipped path", None),
    ("interior", "CONTRACT_EXITS"): (MEMO, "item A K4: the exit tag of each answer keyed by id(structure), cleared at each outermost solve", None),
    ("interior", "FOLD_RUNS"): (COUNTER, "core-tc-fold: continuation walks run, a count outside values", None),
    ("interior", "_FOLD_DEPTH"): (FLAG, "core-tc-fold: outer-shoot depth, so only the outermost shoot continues; reset in finally", None),
    ("interior", "STEPS"): (FLAG, "the integrator's step count, a build setting; core-tc-fold R2 doubles it for one solve and restores it in finally", None),
    ("interior", "TABLE_POINT"): (FLAG, "ES-f6 (a.1): inside a structure-grid table point solve, which skips the R2 doubled solve; set and cleared in finally by structure_grid._solve_raw", None),
    ("interior", "FOLD_DOUBLED"): (FLAG, "core-tc-fold R2: inside the doubled-STEPS solve, which does not double again; reset in finally", None),
    ("interior", "MELT_SEAM_CUTS"): (COUNTER, "window-edge registration §2.2: steps landed on a silicate melt-curve seam (eos.melt_curve_seams), a count outside values", None),
    ("interior", "PHASE_CUT_REWALKS"): (COUNTER, "C157 secant re-walks landing a step on a phase, seam or layer boundary, a count outside values", None),
    ("interior", "_CALL"): (FLAG, "index of the outer shoot call in progress (addendum 58 rule 2), set and restored by shoot()", None),
    ("interior", "_ENTRY"): (FLAG, "re-close entry for one table solve (addendum 57 rule 3c), set and cleared in finally by the caller", None),
    ("interior", "_PIN"): (FLAG, "pinned (T_c, p_c) for the table build's self-check (structure-grid addendum 60), set and cleared in finally by the caller", None),
    ("structure_grid", "BUILDING"): (FLAG, "table build in progress", None),
    ("structure_grid", "JUDGE_A_ONLY"): (FLAG, "quick build: member a only at firing points, set and cleared in finally by quick_build (C161 note 3)", None),
    ("structure_grid", "SOLVE_KINDS"): (COUNTER, "structure solves by kind during a table build (C161 H-count)", None),
    ("structure_grid", "GRID_DIR"): (FLAG, "table directory override", None),
    ("rootfind", "_AUDIT"): (COUNTER, "nanbisect audit: NaN refusals by site and bisection residual ratios, filled only under NS_NAN_AUDIT and dumped at exit, a count outside values", None),
}


def reset() -> None:
    """Put every ``start`` entry back to its initial value (per point, table building)."""
    for (mod, name), (kind, _why, initial) in REGISTRY.items():
        if kind == START:
            setattr(importlib.import_module(mod), name, initial)
