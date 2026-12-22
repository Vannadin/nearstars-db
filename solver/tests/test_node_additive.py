# 노드용 솔버 추가분(C1)이 순수 추가인지 — solve_id 를 뺀 풀이 결과 동일성과 거절 사전 동일성 (prereg-t-eq-stellar N1·N2)
"""Registration `rewrite/nodes/prereg-t-eq-stellar.frozen.md` (artifacts, blob 9e9f08ae), acceptance N1 and N2.

C1 adds to solver/ only: METHODS += read, chosen; a `_NODE` refusal tuple; NODE_ITERATE_PASSES. These tests prove
nothing existing changed.

N1 (moved to nodes/landing/n1_identity.py, a one-time landing proof outside the suite; audit 68 L1): solve() on
Earth (T_pot 1700 K), Mars and Venus, as `plain((ans, warm))` with every `solve_id` removed, hashes
to the values captured at C1's parent. solve_id itself must move (it hashes every solver/*.py, 707aa7a4), so it is
dropped, as in the silicate switch-off identity. Planted controls: a 1-ulp change must fail, a solve_id-only
change must pass.

N2: every refusal entry of C1's parent is unchanged and renders the same text; the registries grew by exactly the
node ids and the one budget.

Capture (run at C1's parent, before the edit):
    solver/.venv/bin/python -m solver.tests.test_node_additive capture
Run (N2 only; the hashes and helpers stay here because the landing proof and `capture` use them):
    solver/.venv/bin/python -m unittest solver.tests.test_node_additive
"""
import dataclasses
import hashlib
import json
import math
import sys
import unittest

#: C1's parent, where the hashes below were captured.
PARENT = "b0a17107"
#: sha256 of canonical(plain((ans, warm)) without solve_id), captured at PARENT.
CAPTURED = {
    "earth_1700": "71c8bdd08452b72ab3ce1aa97eadff2b19362645ba090d7632d926ab0f2b907c",
    "mars": "716ea6f2906a339635df54e5c6e0069694f1ae9037a6e5300aeb616cc9bd2a7b",
    "venus": "2867f4d10c4e10bafc42072f5e25d0e35be3ea3a978fdd562c3125beefffaa7e",
}
#: The registry ids at PARENT (N2), captured with the hashes.
PARENT_IDS = ["input.bad_grade",
              "input.class_out_of_scope",
              "input.closure_count",
              "input.composition_component",
              "input.composition_fraction",
              "input.composition_missing",
              "input.composition_sum",
              "input.composition_system",
              "input.composition_undeclared",
              "input.composition_window",
              "input.cross_field",
              "input.declared_grade_not_wired",
              "input.deviation",
              "input.duplicate_key",
              "input.duplicate_layer_id",
              "input.duplicate_name",
              "input.empty",
              "input.extent_invalid",
              "input.extent_order",
              "input.extent_overdetermined",
              "input.jump_at_lithosphere",
              "input.jump_boundary",
              "input.layer_order",
              "input.mass_fraction_sum",
              "input.material_record_unavailable",
              "input.material_registry",
              "input.missing_key",
              "input.non_finite",
              "input.not_boolean",
              "input.not_in_vocabulary",
              "input.not_mapping",
              "input.not_number",
              "input.not_text",
              "input.null_value",
              "input.out_of_domain",
              "input.param_not_for_material",
              "input.provenance_missing",
              "input.role_material_class",
              "input.source_kind",
              "input.source_kind_not_built",
              "input.thickness_above_pattern",
              "input.unit_mismatch",
              "input.unknown_key",
              "input.unknown_material",
              "input.unknown_role",
              "input.unreadable",
              "input.v1_unmapped",
              "input.value_missing",
              "input.zero_extent",
              "solve.basal_not_attached",
              "solve.basal_unconverged",
              "solve.closure_discontinuous",
              "solve.event_chatter",
              "solve.event_undefined",
              "solve.layer_order",
              "solve.lid_unconverged",
              "solve.material_domain",
              "solve.material_record",
              "solve.melting_not_in_phase2",
              "solve.no_bracket",
              "solve.non_finite",
              "solve.two_roots",
              "solve.unlocated_discontinuity"]
PARENT_NO_ANSWER_IDS = ["span_too_long", "unconverged"]
PARENT_BUDGETS = ["CLOSE_ITERS", "MAX_STEPS_SOLVE", "WALL_SHOTS", "MAX_SPLITS"]
NODE_IDS = ("node.out_of_domain", "node.input_missing", "node.source_not_cached", "node.undeclared_read",
            "node.record_not_measured", "node.fiction_in_measured_db")   # sixth: prereg-orbit-adopted D1
#: Solver ids added after C1 (b0a17107), one line each with the commit that added it; C1's PARENT_IDS stay pinned.
ADDED_AFTER_C1 = {"input.no_table_for_composition": "silicate step 4 aa48d1bf",
                  "input.surface_water_boils": "2-34 design note 10 (engine ea-2-24 6d5f948c)",
                  "input.surface_no_liquid": "2-34 design note 10 (engine ea-2-24 6d5f948c)",
                  "solve.lid_meets_boundary": "registration-vi post-freeze note, directing (ii) 2026-12-17 (engine ea-2-24)",
                  "core_fold_off_domain": "core-tc-fold C4 (engine/tc-fold-c8)",
                  "core_fold_states": "core-tc-fold C4 (engine/tc-fold-c8)",
                  "solve.frozen_band_trapped": "s-read post-freeze note 3 §2.4 (engine ea-sA-note3)",
                  "solve.coexist_crossed": "coexistence post-freeze note 4 S6 (engine ea-coex-impl)",
                  "solve.coexist_reentered": "coexistence post-freeze note 4 S6 (engine ea-coex-impl)",
                  "solve.coexist_unfinished": "coexistence post-freeze note 4 S6 (engine ea-coex-impl)",
                  "input.bulk_fractions": "layers S1 §3 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_core_draw_short": "layers S1 §3 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_oxygen_short": "layers S1 §3 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_oxygen_excess": "layers S1 §3 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_core_light": "layers S1 §3, LAYERS-S1-NOTES n2 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_water_needs_temperatures": "bulk water D2 (engine/ea-bulk-water)",
                  "solve.reference_column": "bulk water D2 (engine/ea-bulk-water)",
                  "solve.start_below_upper": "bulk water D2 (engine/ea-bulk-water)",
                  "solve.crust_reaches_core": "automatic lid, lid registration 77b2e963 §2 (engine/ea-bulk-water-r2)",
                  "input.lid_source_not_built": "automatic lid, lid registration 77b2e963 §2 (engine/ea-bulk-water-r2)",
                  "input.bulk_needs_silicate_records": "layers S1 §3 / design §3 (engine/layers-s1-c8 9c4ea96b)",
                  "input.bulk_no_mantle": "layers S1 note 1 §7, 68 B1 on 9c4ea96b (engine/layers-s1-c8 42c1edfd)",
                  "input.bulk_core_light_shape": "Mars to the record follow-up 1 F1 (engine/fu1-core-light)",
                  "input.bulk_core_light_not_alloy": "core_light refuse 71a1e719 (engine ea-si2a)",
                  "solve.read_refusal": "read-view C1 (engine/fable-readview 8eec8c0a)",
                  "input.material_read_unavailable": "read-view C1 (engine/fable-readview 8eec8c0a)",
                  "solve.tjump_refused": "reg-coexistence note 6, read-view C3 (engine/fable-readview 8055a60d)",
                  "solve.tjump_not_cleared": "reg-coexistence note 6, read-view C3 (engine/fable-readview 8055a60d)",
                  "solve.tjump_in_conductive_T": "reg-coexistence note 6, read-view C3 (engine/fable-readview 8055a60d)",
                  "solve.seam_side_undefined": "light-grid formal step 3 §4 (engine/ea-lg-formal-s3)",
                  "solve.seam_side_unreached": "light-grid formal step 3 §4 (engine/ea-lg-formal-s3)",
                  "input.silicate_route": "board M prereg-M-switch §1 (engine/c8-m-switch)",
                  "solve.lid_view_has_no_state": "2-38 lid rule D, post-freeze note 1 (engine ea-2-38 71c23178)",
                  "solve.lid_upper_not_solid": "2-38 lid rule D, two-piece block (engine ea-2-38 71c23178)"}
#: NoAnswer reasons added after C1, the same way; C1's PARENT_NO_ANSWER_IDS stay pinned.
ADDED_NO_ANSWER_AFTER_C1 = {"core_fold_budget": "core-tc-fold C4 (engine/tc-fold-c8)"}


def _drop_solve_id(x):
    if isinstance(x, dict):
        return {k: _drop_solve_id(v) for k, v in x.items() if k != "solve_id"}
    if isinstance(x, list):
        return [_drop_solve_id(v) for v in x]
    return x


def _digest(plain_obj) -> str:
    text = json.dumps(_drop_solve_id(plain_obj), sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))
    return hashlib.sha256(text.encode()).hexdigest()


def _solve_plain(name):
    from solver import from_v1, result, solve as sv
    path = {"earth_1700": "engine/bodies/earth.yaml", "mars": "engine/bodies/mars.yaml",
            "venus": "engine/bodies/venus.yaml"}[name]
    body, _aside = from_v1.load_v1(path)
    if name == "earth_1700":
        body = dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=1700.0))
    ans, warm = sv.solve(body)
    return result.plain((ans, warm))


def _render_all(registry):
    """One fixed evidence set per entry: every field set to its own name (rendering only, no vocab check)."""
    from solver import refusals as rf
    out = {}
    for rid, e in registry.items():
        ev = {f: f for f in e.fields + e.optional}
        out[rid] = (e.fields, e.optional, e.template, e.preamble, e.solve, rf.render(e, "where", ev))
    return out


def capture():
    from solver import refusals as rf
    hashes = {n: _digest(_solve_plain(n)) for n in CAPTURED}
    render = hashlib.sha256(repr(sorted(_render_all(rf.REGISTRY).items())).encode()).hexdigest()
    print(json.dumps({"hashes": hashes, "ids": sorted(rf.REGISTRY), "no_answer_ids": sorted(rf.NO_ANSWER_REGISTRY),
                      "budgets": list(rf.NO_ANSWER_BUDGETS), "render": render}, indent=1))


class N2Registry(unittest.TestCase):
    def test_parent_entries_unchanged(self):
        from solver import refusals as rf
        parent, node, added = set(PARENT_IDS), set(NODE_IDS), set(ADDED_AFTER_C1)
        self.assertEqual(set(rf.REGISTRY), parent | node | added)     # C1's pins, plus each later id by name
        self.assertFalse(parent & node or parent & added or node & added)
        self.assertEqual(sorted(rf.NO_ANSWER_REGISTRY), sorted(PARENT_NO_ANSWER_IDS + list(ADDED_NO_ANSWER_AFTER_C1)))
        self.assertEqual(list(rf.NO_ANSWER_BUDGETS), PARENT_BUDGETS + ["NODE_ITERATE_PASSES"])
        # 2-51 added one optional field to them; without it the parent's own hash must still come out
        parent_only = {k: dataclasses.replace(v, optional=tuple(f for f in v.optional if f != "scan_sides"))
                       for k, v in rf.REGISTRY.items() if k in PARENT_IDS}
        render = hashlib.sha256(repr(sorted(_render_all(parent_only).items())).encode()).hexdigest()
        self.assertEqual(render, PARENT_RENDER)

    def test_added_entries_render(self):
        """Every id added after C1 makes a Refusal through refusals.make, every field given, vocabularies respected, and
        renders non-empty text (68 on e83433e9: C1 and C3's five ids were added without this check)."""
        from solver import refusals as rf
        vocab = {"pass_kind": sorted(rf.PASS_KINDS)[0], "closure_kind": sorted(rf.CLOSURE_KINDS)[0],
                 "cap_name": sorted(rf.EVENT_CAPS)[0], "budget_name": sorted(rf.NO_ANSWER_BUDGETS)[0]}
        for rid in sorted(ADDED_AFTER_C1):
            e = rf.REGISTRY[rid]
            ev = {f: vocab.get(f, f) for f in e.fields + e.optional}
            if "walls" in ev:
                ev["walls"] = []                       # a list of wall dicts; empty is a valid list
            got = rf.make(rid, "where", **ev)
            self.assertEqual(got.id, rid)
            self.assertTrue(got.text, rid)

    def test_methods_appended(self):
        from solver import result
        self.assertEqual(result.METHODS, ("direct", "interpolated", "bridged", "derived", "read", "chosen"))


PARENT_RENDER = "d75c56444d4f9109e8e1fece0e524bfa6b623b08e1ce5e47affacb05817e615e"

if __name__ == "__main__":
    if sys.argv[1:] == ["capture"]:
        capture()
    else:
        unittest.main()
