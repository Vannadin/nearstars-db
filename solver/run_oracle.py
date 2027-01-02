# 오라클 대조용 풀이 드라이버 — 천체 v1 파일과 점 목록을 받아 (천체, 상태)마다 비교기 계약 JSON 하나를 쓴다 (비교기 등록 §4)
"""Rewrite side of the regression-oracle comparison (c8's comparator registration §4; b9 registration S10).

    solver/.venv/bin/python -m solver.run_oracle BODY_YAML POINTS_JSON OUT_DIR [--sensitivity-dt K] [--legacy-materials]
        [--silicate-records on|off] [--x0 strict|ordinary]

- BODY_YAML: a v1 body file (engine/bodies/<stem>.yaml).
- POINTS_JSON: rewrite/oracle/points.py's gen() output [[body, t_pot, tag], …], or «-» for the declared state only.
  The declared state is always written; each distinct T_pot of POINTS_JSON whose body is this stem adds one state.
- OUT_DIR: must be absent or empty (no stale files). One JSON per (body, state), <stem>__declared.json or
  <stem>__<repr(t_pot)>.json, written to a temporary directory first and moved into place only when every state ran.
- --sensitivity-dt: the §A1.7 sensitivity δ in K (default 10; 0 switches the field off). It is in each header's options.
- --legacy-materials: the switch-over off (switch-over §5 baseline): every layer resolves through legacy_materials.
  Without it, a layer whose material has a phase-2 record reads that record (step 2: fe_prem reads fe_prem).
- --silicate-records on|off: the silicate switch (silicate record registration §4), stated either way so a round does not
  depend on the Option's default; absent, the default holds. It is in each header's options and in solve_id, and the
  member of an inverse body is solved under it too.
- --x0 strict|ordinary: R-mid's mode (crust record-route post-freeze note 4). Strict by default: a crusted inversion
  body whose record-route x₀ block is stale or missing refuses (crust_x0_stale / crust_x0_route), as a shipped record
  must. «ordinary» is the authoring path: x₀ is recomputed from solve (i) (or the out-of-tree cache) and the Answer
  carries the Note crust_x0_recomputed. The mode is in each header's options (x0_strict); the gate is strict whatever
  this says (GATE_RUNNING=1). The member of an inverse body is solved in the same mode.
- --no-chain-for-points: T_pot states skip the old chain (legacy_nodes {}, table_read false; header «chain» false). The
  O9 comparison reads interior_layers and the verdict only (compare.py judge_point); declared states keep the chain.
Exit 0 on success; 2 on any STOP (bad arguments, a non-empty OUT_DIR, an exception), with nothing written.

A T_pot state overrides the potential temperature in memory, on both sides: the Body's SurfaceState for the solve, and
the old BodyState's `potential_temperature` for legacy_view's chain. A body that declares no T_pot gets no T_pot state:
such a row is a refusal record (rule `t_pot_state_without_t_pot`). On a refusal or no-answer the old chain still runs,
with the refusal injected as interior_layers' out-of-domain result, so the old nodes decline as they did (r2 B3).
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

#: closure split (design ac5e2e68 §3, no escape): every engine/ path this process opens from here on, by the «open» audit
#: event; imports are read from sys.modules at header time (so imports before this hook count too)
_ENGINE_OPENS = set()
_ENGINE_DIR = str(Path(__file__).resolve().parents[1] / "engine") + os.sep


def _engine_open_hook(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        p = os.fsdecode(args[0])
        p = os.path.realpath(p if os.path.isabs(p) else os.path.join(os.getcwd(), p))
        if p.startswith(_ENGINE_DIR):
            _ENGINE_OPENS.add("engine/" + os.path.relpath(p, _ENGINE_DIR).replace(os.sep, "/"))


sys.addaudithook(_engine_open_hook)

from solver import context, from_v1, legacy_view as lv, member as mb, partition as pt, result, solve as sv
from solver import validate as vd
from solver import legacy_materials as lm
from solver import material_registry as mr

interior = lm.interior
ORACLE_TREE = "097a8aa3cfaf0b42f0b8c3a451a391095cc5c6cc"
#: The engine tree the oracle now is (owner-direction c573d894): the two-anchor core item changed engine/ (core two-anchor
#: registration §4), so the oracle's engine is that item's engine/ tree, declared here by its git tree id. ORACLE_TREE
#: stays the phase-1 commit (the frozen-table blobs `table_read` checks were not touched by the item).
#: Rebased onto the stage-A line (gap-wall ad2f5b67, whose melt-window base changed engine/), with the item's §7
#: structure-trigger commit, the audit text fixes, the window-edge item and tc-fold (whose engine/ tree was 60b7c102);
#: re-declared in the same commit as each engine/ change (the 10-16 ruling; 68 n5). Stage A composition: the C145 NaN
#: fix (1c25dab3 … d502785f, engine/ only) replayed on tc-fold-sA with the ρ line (no engine/ change), declared once at
#: the composed tip (directing 10-20): bf6ff298. Stage A's candidate tip (rev3d 50f044c0 + the triage-fixes stack,
#: directing 10-21 (b)): engine/ changes only by 1f3a028c's output-key rename basal_layer_thickness_km →
#: basal_layer_thickness_solved_km in interior.py, plus test and tool files (test_ice_giant + its anchor's key,
#: test_hobby_table, test_basal_layer, tools/basal_sulphur_scan); the four declared records equal ff6ce10f's with that
#: key mapped and solve_id aside: da0b9372. The NaN-sign fix (ea-nanbisect: a NaN is never a sign, bisections refuse a
#: NaN probe; rootfind's audit counter registered, the c143 inventory's two sign-counter lines) changes engine/ for
#: NaN inputs only, so the four declared records must equal TIP 8d3f4aae's, header and solve_id aside (pc-nanbisect.sh
#: §1c; a difference there voids this line): f6a8b686.
#: On the D2 line (split from ae300563 at da0b9372): D2 landing with the O8 default configuration (engine/d2-default-c8; owner
#: 10-30 a60a9db3, directing's ruling to re-declare in this landing): engine/ changes in hop_track, melt_exact,
#: process_state, samuel_model, thermal_ale, thermal_stack (D2) and body_stack, samuel_run, samuel_stack (O8), plus
#: tests and tools. Re-declared on the four declared answers dumped with the solver at this tip over engine/ =
#: da0b9372 and over this tip's engine/, leaf-identical solve_id aside (artifacts pc/d2-default-c8/pc_oracle.sh,
#: round 2): a2a10f1f. Expected, not the basis (68 B1): a solver process imports six of the nine — legacy_materials
#: imports process_state, whose REGISTRY walk (_registry_entries) import_module's hop_track and thermal_ale, which
#: bring thermal_stack, samuel_model and melt_exact — for the state reset and the at-rest check only; the changed
#: constants feed thermal runs no oracle body calls (an Earth and a Mars declared solve call no function of the nine).
#: D2 + O8 integrated onto stage A (merge of engine/d2-default-c8 10084664 into engine/stageA-sA 34d44eaa, directing
#: 10-30): engine/ is the union of the NaN-sign fix (f6a8b686) and D2 + O8 (a2a10f1f), with no conflicting engine/ hunk.
#: Re-declared at the merged tree; the basis is the integration package's declared-answer comparison of the merge against
#: each parent (artifacts pc/stageA-d2-c8/): 98b1ad7955e958ac9d7393a405dd3e45923f94bc.
#: D2-nan (engine/d2-nan-c8; plan artifacts d2nan-pkg-c8 rev 1 e1234269, 68 clear 377a5faf): engine/ changes in
#: melt_exact, thermal_ale and hop_track (the NaN rule at N1–N9; finite arithmetic unchanged) and the new
#: test_d2_nan.py. Re-declared on the four declared answers dumped with the solver at this tip over engine/ =
#: 98b1ad79 and over this tip's engine/, leaf-identical solve_id aside (artifacts pc/d2-nan-c8/, the PC package): a5180f4b.
#: Item A + E-id landing (14f3cf7b = stage-2 TIP b5ece585 + the test-only 63eaaa2c) merged with D2-nan (78766b10),
#: directing 10-31: item A's engine/ (interior, rootfind, process_state, c143 inventory) and D2-nan's (melt_exact,
#: thermal_ale, hop_track) share no hunk. Re-declared at the merged tree; the basis is the integration package's
#: declared-answer comparison of the merge against each parent: edbe4128.
#: E-steps landing (esteps-prereg rev 3 + notes 1–3, §5.1 R7): engine/ changes in interior.py (the fixed-step T state,
#: FIXED_T_STATE), reference_adiabats.json (R6), the earth and venus structure tables (R3), ice_giant_anchor.json (R5),
#: chain.yaml's Earth note and chain-explorer.html (R9), plus tests. Re-declared at the landing's engine/ tree. Basis:
#: the dump comparison, Mac r3 (registration §3.5.2: mars and pandora identical, earth and venus differ only in
#: core_thermal_history), re-read by round 2's oracle at the landing tip (note 2 §3: oracle_judge base vs nofpc).
#: E-steps R10 (post-freeze note 5 §2): engine/ changes only in mars_sulphur_anchor.json and ice_giant_anchor.json,
#: re-frozen on the reference machine for R9's chain.yaml byte pin (F1). No solve reads a changed field: interior
#: reads S and halvings, unchanged; the changed fields reach the anchors' own tests, structure_grid's sulphur_fixings
#: trigger and tools/methane_thresholds.py. Re-declared at R10's engine/ tree; read again by the R10 round's oracle
#: at the new stage-2 TIP.
#: ES-f6 (a)+(d1) landing (prereg-a clear 886a83c7, prereg-d clear 76df8079, post-freeze note 1): engine/ changes in
#: interior.py (TABLE_POINT; the doubled shoot's trace isolated), structure_grid.py (the switch in _solve_raw's one),
#: parallel_points.py (per-job flushed worker lines), process_state.py (the TABLE_POINT FLAG row), plus tests. No
#: oracle body enters a changed function (note 1 §6, fold_reach at 42f28876). Re-declared at this engine/ tree; read
#: again by the oracle at this tip against R10's tip dump, all four identical required.
#: ES-f6 FIX2 follow-up (directing 11-06): engine/ changes only in c143_sum_inventory.json, the census row for FIX2's new
#: sum() in scripts/check_mass_formula.py · r_bound. Only engine/test_c143_guard.py reads it; no solve does. Re-declared
#: at this engine/ tree.
#: E-steps post-landing note 6 (value-bound stencils, directing 11-08): engine/ changes in eos.py (value_floor,
#: value_bounds, value_floor_stencil, VALUE_BOUND_MIXED, Material.k_t, HotWater.value_bounds), interior.py
#: (_phase_stencil, STENCIL_VALUE_FLOOR, Structure.value_bound_mixed), mantle_composition.py (TablePhase.p_value_floor), process_state.py, plus
#: test_esteps_step_edge.py and test_state_survey.py. Only a material with a value bound takes the new branch: the declared-mantle table (Mars)
#: and hot water (no oracle body carries water). Mars's leaves move; every other oracle body's solve never reaches it
#: (note 6's measured reach). interior.py also gains the named refusal of a converged answer carrying a mixture's
#: value-bound crossing (_refuse_if_value_bound_mixed) and a solve note for trial crossings; no oracle body crosses.
#: Re-declared at this engine/ tree; read by the round's oracle at this tip.
#: E-steps on the landed PROTO (directing 11-10): engine/ changes only in test_esteps_step_edge.py, whose row 7b reads
#: the answer by interior.is_answer instead of `.applicable` (check_verdict_reads). No solve reads it. Re-declared at
#: this engine/ tree.
#: Crust step 5 (owner 12-04): engine/ changes only in bodies/earth.yaml, mars.yaml and venus.yaml, which gain
#: crust_thickness_km, crust_density (and, on Mars and Venus, crust_inversion_x0). The old engine reads none of them
#: (no crust key in engine/; step 5 G4: run.py prints the same number fields). Re-declared at this engine/ tree.
#: Crust record-route D1-a (12-05): engine/ changes only in bodies/mars.yaml and venus.yaml, which gain
#: crust_inversion_x0_records (and Mars's crust counter-evidence prose names Samuel+ 2023). The old engine counts the key
#: as a declared input (25 → 26, 15 → 16) and reads it nowhere: run.py prints the same number fields, line for line, as
#: at the step-5 tip (artifacts _surveys/crust-rr/G4old, g4_cmp: Mars 403 and Venus 344 numbers, Earth's lines alike; 0 lines
#: differing). Re-declared at this engine/ tree.
#: Crust grounding stage 1 (12-05, G1a): engine/ changes only in bodies/earth.yaml, mars.yaml and venus.yaml, which gain
#: the later-tools record crust_grounding (no solver reads it). The old engine counts it as one more declared input
#: (Earth 19 → 20, Mars 26 → 27, Venus 16 → 17) and reads it nowhere: run.py prints the same number fields, line for
#: line, at d880682a and at this tip (artifacts-wt ea-crust-s1/runs/G4old, crust-s5 g4_cmp.py: Earth 189, Mars 403,
#: Venus 344 numbers, 0 lines differing). Re-declared at this engine/ tree.
#: Integration tip, the crust x0 re-declare (12-06, directing): engine/ changes only in bodies/mars.yaml and venus.yaml,
#: whose crust_inversion_x0 (venus) and crust_inversion_x0_records (mars, venus) values and source prose move. The old
#: engine reads neither key: run.py prints the same number fields, line for line, as at 47ef39cd (artifacts ea-kernel-fix
#: formal/integration/G4x0, crust-s5 g4_cmp.py: Earth 189, Mars 403, Venus 344 numbers, 0 lines differing; declared
#: inputs 20 / 27 / 17 unchanged). Re-declared at this engine/ tree.
#: Integration tip, the Samuel+ 2023 citations (12-06, c8 33f9d374, r2 CLEAR): engine/ changes only in
#: tools/basal_sulphur_scan.py (docstring and printed header) and interior-core.md (the C107 row's citation), from
#: 2019 to 2023. run.py imports neither: it prints the same number fields, line for line, as at 40e6c785 (artifacts
#: ea-kernel-fix formal/integration, crust-s5 g4_cmp.py: Earth 189, Mars 403, Venus 344 numbers, 0 lines differing;
#: declared inputs 20 / 27 / 17 unchanged). Re-declared at this engine/ tree.
#: Stacked tip S, the structure-table refresh (12-07, PC block 3, artifacts pc/ea-landing-block3-30e68825 50c789cf):
#: engine/ changes only in structure_grid/earth.json and venus.json (65c4697b → 2b12e6cd, 2cb67e75 → f6a16568), whose
#: stored fields are unchanged at every point (largest relative move 0.0, grid equal; only the top-level «triggers»
#: differ). run.py prints the same number fields, line for line, as at 30e68825 (artifacts ea-kernel-fix
#: formal/integration/stack-pc/G4S, crust-s5 g4_cmp.py: Earth 189, Mars 403, Venus 344 numbers, 0 lines differing;
#: declared inputs 20 / 27 / 17 unchanged). Re-declared at this engine/ tree.
#: Mars to the record, the x₀ reprint (12-09, Mac step (b), e1a91f4f): engine/ changes only in bodies/mars.yaml, whose
#: crust_inversion_x0 and crust_inversion_x0_records blocks get new source lines (values bit-equal) and the records block
#: a core view. The old engine reads neither key (no engine/ file outside bodies/ names them): run.py prints the same
#: number fields, line for line, as at 5a6a2afe (artifacts c8-mars-record rewrite/mars-record-evidence/mac-steps/c,
#: g4_run.sh against ea's stack-pc/G4S s5 outputs: Earth 189, Mars 403, Venus 344 numbers, 0 lines differing; declared
#: inputs 20 / 27 / 17 unchanged). Re-declared at this engine/ tree.
#: Mars to the record, follow-up 1 note 4 (12-11, T0″): ES-f6 (58f2b86b) changes engine/ in parallel_points.py and
#: test_esf6_pool.py only (engine/ diff 1cc59248..a1069d0e: those two files). run.py earth, mars and venus at T0′
#: 0cc2e155 print the same output as at 22e1c5a4, byte for byte (number fields: Earth 189, Mars 403, Venus 344, 0 lines
#: differing; declared inputs 20 / 27 / 17 unchanged; artifacts c8-mars-record rewrite/followup-1/landing/pin, g4.out).
#: Re-declared at this engine/ tree.
#: Closure split trial tip (12-12): engine/ changes in parallel_points.py (recording moved out), the new point_lines.py and
#: test_esf6_pool.py (engine/ diff a1069d0e..a2a5f9df). run.py earth, mars and venus at fd61ffcf print the same output as
#: at 5d1afbd7, byte for byte (number fields Earth 189, Mars 403, Venus 344, 0 lines differing; declared inputs 20 / 27 /
#: 17 unchanged; artifacts c8-mars-record rewrite/core-alloy-code-note/trial/g4). Re-declared at this engine/ tree. From
#: here the flag reads ORACLE_ENGINE_DIGEST (below); this tree is kept for the record and the printed outside-set line.
#: Z defect (12-26, artifacts pc/ea-kernel/formal/z-root/registration.frozen.md): engine/ changes in thermal_stack.py and
#: samuel_model.py (the δ_u root search), plus the new test_z_root.py, which is off the list. G4 at ORACLE_ENGINE_DIGEST.
#: Re-declared at this engine/ tree.
#: Report tools (12-27): engine/tools/samuel_a0_report.py and samuel_a_report.py take thermal_stack by default. Both are off
#: the list, so ORACLE_ENGINE_DIGEST is unmoved and its G4 stands. Tree re-declared.
#: Used stacks (12-27, board 2-74, artifacts pc/ea-kernel/2-74/registration.frozen.md): engine/ changes in thermal_stack.py
#: and thermal_ale.py (both runs refuse a stack that was already used), plus test_thermal_stack.py, which is off the list.
#: G4 at ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
#: Heat balance of the thermal histories (12-29, boards 2-61, 2-62, 2-63, 2-79, artifacts pc/ea-kernel/thermal-61/step2/
#: registration.frozen.md): engine/ changes in thermal_stack.py and thermal_ale.py (Stefan number of the whole mantle, crust
#: capped at the lid, pole check in ALE, heat flow at the lid base), plus body_stack.py, samuel_stack.py and two test files,
#: which are off the list. G4 at ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
#: Melting curves and crust below the lid (12-30, boards 2-81, 2-82, 2-83, artifacts pc/ea-kernel/2-81 and 2-83,
#: registration.frozen.md): engine/ changes in melt_exact.py, samuel_layer.py, samuel_model.py, samuel_thermal.py,
#: thermal_ale.py, thermal_stack.py and bodies/mars.yaml (curves handed over at the end of their range, crust below the
#: lid returned in every state), plus body_stack.py, four test files and a fixture, which are off the list. G4 at
#: ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
#: Start temperatures and the lid rate at its rounding (12-31, boards 2-85 and 2-84, artifacts pc/ea-kernel/2-85 and 2-84,
#: registration.frozen.md): engine/ changes in thermal_stack.py, thermal_ale.py and bodies/mars.yaml, plus files that are off
#: the list, those of boards 2-83 and 2-91 among them. G4 at ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
#: Rock above 136 GPa (2027-01-01, board 2-99, artifacts pc/item3/above-136/scaled/registration.frozen.md): the record-route x₀
#: blocks of bodies/mars.yaml and venus.yaml, plus tools/gen_deep_rock.py, which is off the list. Re-declared at this engine/ tree.
#: A core colder than the mantle and the lid's own step (2027-01-01, boards 2-86 and 2-101, artifacts pc/ea-kernel/2-86/
#: registration-engine.frozen.md and 2-101/registration.frozen.md): engine/ changes in thermal_stack.py and thermal_ale.py and the
#: new cold_core.py, which thermal_stack imports; body_stack.py, samuel_stack.py, nine test files and c143_sum_inventory.json
#: (one entry, a sum() in test_cold_core.py) are off the list. G4 at ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
#: The adapter to the new solver's structure and what a history left out (2027-01-02, board 2-103, artifacts pc/ea-kernel/
#: thermal-adapter/registration.frozen.md): engine/ changes in thermal_stack.py (every answer carries `left_out`); body_stack.py, the
#: new solver_profile.py and test_left_out.py are off the list. G4 at ORACLE_ENGINE_DIGEST. Re-declared at this engine/ tree.
ORACLE_ENGINE_TREE = "a956ab1668eab344b9fdfc363f49b27908c1fd85"
REPO = Path(lm._ENGINE).parent


def _git(*args) -> str:
    r = subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _engine_unchanged(repo) -> bool:
    """No engine/ change against HEAD in the work tree, read-only (68 N1, light-grid formal step 2): `git diff --quiet
    HEAD` refreshes the stat cache and rewrites .git/index; the same verdict is the index against HEAD (diff-index
    --cached) plus no unstaged modification (ls-files -m, which checks content where the stat differs). Outside a git
    work tree ls-files raises where the old diff returned non-zero (False); require_git_tree refuses such a solve first."""
    staged = subprocess.run(["git", "-C", str(repo), "diff-index", "--cached", "--quiet", "HEAD", "--", "engine"]).returncode
    unstaged = subprocess.run(["git", "-C", str(repo), "ls-files", "-m", "--", "engine"], capture_output=True, text=True,
                              check=True).stdout.strip()
    return staged == 0 and not unstaged


#: closure split (design ac5e2e68 §3, owner «ㅇㅇ» 12-11, directing's condition): the flag means «every engine file the
#: oracle imports or opens equals the declared one, and it read no engine file outside the declared set». The set is
#: solver/oracle_engine_files.txt, generated by solver/tools/oracle_trace.py; the pin is sha256 over its sorted
#: «<path> <git blob>» lines. Re-declared in the same commit as each change to a listed file, with G4.
ORACLE_ENGINE_FILES = REPO / "solver" / "oracle_engine_files.txt"
#: Declared at the closure-split trial tip (12-12): the list as traced at fd61ffcf and re-traced at 0b6d5295 (78 files, same; tool blob 930138bf),
#: G4 EQUAL against T0″'s declaration (artifacts c8-mars-record rewrite/core-alloy-code-note/trial/g4).
#: Re-declared 12-12 (alloy landing pfn-3): engine/bodies/mars.yaml's record-route x₀ block reprinted at c5911475 (stamp
#: fields only, value byte-identical); was ef0b4d8bc906a94c9695103613905b5069ea10991f648e6a0b7ebe4006948f36. G4 at T1 (M1 step 6).
#: Re-declared 12-16 (board 2-25): engine/ice_fr2015.py gives P, K_T, ∂P/∂T and c_V by analytic derivatives (107b3530);
#: was 61bec4950ad3928ab870a53fcfc01473b42268a9866d95571cdbc740c3300b74. G4 against 84b841a6.
#: Re-declared 12-26 (Z defect): engine/thermal_stack.py and samuel_model.py, the δ_u root search (076c332a, e5f8c285); was
#: 9714e701517a6a1ae96a8a2c126b26e48e86e0b93b4f2e47909a3c37fce6099d. G4 against 1dde89a3: run.py earth, mars and venus
#: print the same output, byte for byte (number fields Earth 189, Mars 403, Venus 344).
#: Re-declared 12-27 (board 2-74): engine/thermal_stack.py and thermal_ale.py, the refusal of a used stack (c115eadd); was
#: 5df26d557c37a90478c3ab9d335115ddcde603cf84862fbcfae8b199ef7ed55b. G4: run.py earth, mars and venus print the same output,
#: byte for byte, as at e5f8c285, whose 78 listed files give that digest, as those of the parent 0c81edff do.
#: Re-declared 12-28 (boards 2-75 and 2-78): the record-route x₀ blocks of mars.yaml and venus.yaml, printed again
#: (029093b4); was 8c0dc868625f165f77bdad5780b2ae01b7bebe6cf3fc10d32b1d5edf96a9580e. G4: run.py earth, venus and mars
#: print the same output, byte for byte, at 46a26c76 and at 9cda9102 (mars ends with rc 1 on both, the known red C59).
#: Re-declared 12-29 (boards 2-61, 2-62, 2-63, 2-79): engine/thermal_stack.py and thermal_ale.py, the heat balance of the
#: thermal histories (d6732f57, f5a95aff); was aaa907d3a74573c101ada60bfa242bbb9749c7d2f0c24e3839688029303fe732. G4: run.py
#: earth, venus and mars print the same output, byte for byte, as at 8ac8921c (mars ends with rc 1 on both, C59).
#: Re-declared 12-30 (boards 2-81, 2-82, 2-83): engine/melt_exact.py, samuel_layer.py, samuel_model.py, samuel_thermal.py,
#: thermal_ale.py, thermal_stack.py and bodies/mars.yaml, the melting curves' hand-over and the crust below the lid
#: (d5ac5966, c662da87, 6ee1d90f, aa187206); 2-83 changes no listed file; was
#: fce48800ab95a369c2c1cd8ce8e2d9f192f6c1f235f42f216be26c4ca0bdae00. G4: run.py earth, venus and mars print the same output,
#: byte for byte, at 3c818f82 and at 4d69993a (mars ends with rc 1 on both, C59).
#: Re-declared 12-31 (boards 2-85 and 2-84): engine/thermal_stack.py, thermal_ale.py and bodies/mars.yaml, the layer engine's
#: own start temperatures and the lid rate taken at its rounding (07099488, d63a9be5, 1ad52b73, a6837951,
#: b0b5afde); boards 2-83 and 2-91 change no listed file; was
#: 0a0fffcbc9a21306780ec8a3424bca8feb5c9430c0a765df3fc62b851bbeb453. G4: run.py earth, venus and mars at bbc8e49e, the tip this
#: landing stands on, against this commit; the verdict is in artifacts pc/ea-kernel/2-85/landing/acceptance-list.md.
#: Re-declared 2027-01-01 (board 2-99): the record-route x₀ blocks of mars.yaml and venus.yaml, printed again (d650adac; source
#: and view stamp only, both values the same to the last digit); was
#: f293db4697cfc4816b009b622179ee7531dea80c28fbda1fff46c68b978bb4c0. G4: run.py earth, venus and mars at 269bc4c3, the tip this
#: landing stands on, against this commit; the verdict is in artifacts pc/item3/above-136/scaled/landing/acceptance.md.
#: Re-declared 2027-01-01 (boards 2-86 and 2-101): engine/thermal_stack.py and thermal_ale.py, the still layer above a cold core and
#: the lid's own step; the list traced again, 79 files, engine/cold_core.py the one added; was
#: fafaeaf66f1245e92a90a20b5385194d6d5be65ba06c2d726aaad9275dc8b10d. G4: run.py earth, venus and mars print the same output, byte for
#: byte, at 51916e53, whose engine/ is that of d4921802, the landed tip this landing stands on, and with the landing's engine
#: commits on it, all but the sum inventory's entry, which no solve reads (artifacts pc/ea-kernel/2-86/landing/trial-51916e53/g4.log).
#: Re-declared 2027-01-02 (board 2-103): engine/thermal_stack.py, one field more in a history's answer; the list traced again and
#: unchanged, 79 files; was f9a01cf1ec72d28d4ccf907c7e9927e976e1b70ebb420922f0a23258bb36a960.
#: G4: run.py earth, venus and mars print the same output, byte for byte, at 02e24fe6 and with this landing's code commits on it
#: (artifacts pc/ea-kernel/thermal-adapter/landing/g4.log); fed923d4, the base here (board 2-102), changes no file they open (g4_reads.out).
ORACLE_ENGINE_DIGEST = "8d009cc5286b351f9b249c0186d4ab4b12dc41ac998aa1c1a8f7143a36ca512f"


def oracle_engine_list(path=None) -> list:
    text = Path(path or ORACLE_ENGINE_FILES).read_text(encoding="utf-8")
    return [x for x in text.splitlines() if x and not x.startswith("#")]


def _blobs_at_head(paths) -> dict:
    out = _git("ls-tree", "-r", "HEAD", "--", *paths)
    got = {}
    for line in out.splitlines():
        meta, _, path = line.partition("\t")
        got[path] = meta.split()[2]
    return got


def oracle_engine_digest(paths, blobs) -> str:
    import hashlib
    return hashlib.sha256("".join(f"{p} {blobs.get(p, 'MISSING')}\n" for p in sorted(paths)).encode()).hexdigest()


def _engine_loaded() -> set:
    """engine/ .py files in sys.modules and engine/ paths opened since the hook, OUTPUT_ONLY and bytecode dropped."""
    from solver import fall_sets as fs
    mods = set()
    for m in list(sys.modules.values()):
        f = getattr(m, "__file__", None)
        if f:
            rf = os.path.realpath(f)
            if rf.startswith(_ENGINE_DIR):
                mods.add("engine/" + os.path.relpath(rf, _ENGINE_DIR).replace(os.sep, "/"))
    return {p for p in mods | _ENGINE_OPENS if not fs.output_only(p) and "/__pycache__/" not in p}


def oracle_engine_check(loaded=None):
    """→ (identical, reasons, outside_set_differs): identical when the listed files' digest at HEAD is the pin, none of
    them differs in the work tree, and nothing loaded lies off the list; reasons name each failure; outside_set_differs
    names the engine/ files that differ from ORACLE_ENGINE_TREE but are off the list (printed, not failing)."""
    if not ORACLE_ENGINE_FILES.is_file():
        return False, [f"no oracle engine list at {ORACLE_ENGINE_FILES.relative_to(REPO)}"], []
    listed = oracle_engine_list()
    reasons = []
    blobs = _blobs_at_head(listed)
    if oracle_engine_digest(listed, blobs) != ORACLE_ENGINE_DIGEST:
        reasons.append("the oracle's engine files differ from the declared digest")
    dirty = subprocess.run(["git", "-C", str(REPO), "ls-files", "-m", "--", *listed], capture_output=True,
                           text=True).stdout.split()
    staged = subprocess.run(["git", "-C", str(REPO), "diff-index", "--cached", "--name-only", "HEAD", "--", *listed],
                            capture_output=True, text=True).stdout.split()
    reasons += [f"oracle engine file changed in the work tree: {p}" for p in sorted(set(dirty) | set(staged))]
    from solver import fall_sets as fs
    off = sorted(p for p in (loaded if loaded is not None else _engine_loaded()) - set(listed) if not fs.output_only(p))
    reasons += [f"engine file outside the oracle's list: {p}" for p in off]
    diff = _git("diff-tree", "-r", "--name-only", ORACLE_ENGINE_TREE, _git("rev-parse", "HEAD:engine"))
    # 68 H2 on 9571eae7: the work-tree half too (modified, staged, untracked off-list engine/ paths), as the old
    # whole-tree compare saw them; design §3 «Nothing becomes invisible»
    wt = []
    for args in (["ls-files", "-m"], ["ls-files", "-o", "--exclude-standard"], ["diff-index", "--cached", "--name-only", "HEAD"]):
        wt += subprocess.run(["git", "-C", str(REPO), *args, "--", "engine"], capture_output=True, text=True).stdout.split()
    outside = sorted({f"engine/{p}" for p in diff.split()} | set(wt))
    outside = [p for p in outside if p not in set(listed)]
    return not reasons, reasons, outside


def _header(options, solve_id):
    import numpy
    import scipy
    # identical: the files the oracle imports or opens are the declared ones, and it read no other (design ac5e2e68 §3)
    engine_same, why, outside = oracle_engine_check()
    return {"tree": _git("rev-parse", "HEAD"), "venv": sys.prefix, "python": sys.version.split()[0],
            "numpy": numpy.__version__, "scipy": scipy.__version__,
            "options": result.plain(dataclasses.asdict(options)), "solve_id": solve_id,
            "engine_identical_to_oracle_tree": engine_same, "oracle_tree": ORACLE_TREE,
            "oracle_engine_tree": ORACLE_ENGINE_TREE,
            "oracle_engine_files": _git("hash-object", str(ORACLE_ENGINE_FILES)),
            "engine_not_identical_because": why,
            "engine_tree_differs_outside_oracle_set": outside,
            "dirty": context.tree_dirty(REPO)}               # read-only (68 N1): status rewrote .git/index


#: R7b (E-steps landing, esteps-prereg §5.1 R7b and note 3): table_read's pin, the commit whose structure tables count as
#: «the committed table». It was ORACLE_TREE (097a8aa3, the phase-1 commit), whose earth.json and venus.json R3 replaced
#: with the reference machine's round 1 builds (earth 65c4697b, venus 2cb67e75; mars stays 2031a61e under the E18-mars
#: hold, and Mars's history reads no table, note 3). ORACLE_TREE stays the phase-1 commit and stays in the header
#: (owner-direction c573d894), so the pin is its own constant: the R3 commit. What moved, on the reference machine at
#: that commit (artifacts pc-esteps-r9 62d8a22c): core_thermal_history earth T_c 3890.981530554493 K, q_cmb
#: 3534249132139.734 W (on the 10-08 tables, Mac r3, registration §3.5.2: 3911.37 K, 3.728e12 W); venus 3809.373754511077 K, 3208626127667.47 W
#: (3795.37 K, 3.058e12 W), and venus's entropy_history_verdict «fails» → «cannot-say» (registration §3.5.2). Why: R3's
#: tables carry the E-steps code, R6's reference table and the melt-window isentrope (33a6ac21) the 10-08 tables predate.
#: Basis: round 2's own oracle at the landing tip (E-steps note 2 §3) discloses the node's moves against 8390fb09.
#: Stacked tip S (12-07, PC block 3, artifacts pc/ea-landing-block3-30e68825 50c789cf): the pin moves to S's tables
#: commit 90d7108a, whose earth.json 2b12e6cd and venus.json f6a16568 replace R3's 65c4697b / 2cb67e75 (mars stays
#: 2031a61e under the hold). The stored fields are unchanged at every point (largest relative move 0.0; only the
#: top-level «triggers» differ), so core_thermal_history's numbers do not move: run.py prints the same number fields
#: at 30e68825 and at S5 (G4 EQUAL, artifacts stack-pc/G4S). If S is rebuilt, the pin follows its tables commit.
TABLE_TREE = "90d7108a988bf5d93097ebfba5b325b8acc652bb"


def _committed_blob(rel_path: str) -> str:
    return _git("rev-parse", f"{TABLE_TREE}:{rel_path}")


def _legacy(rec, chain):
    out = {}
    for node, r in chain.body.results.items():
        if node == "interior_layers":
            continue
        out[node] = {"verdict_kind": interior.verdict_of(r).kind, "applicable": bool(r.applicable),
                     "values": result.plain(dict(r.values)), "units": dict(r.units)}
    rec["legacy_nodes"] = out
    # notes: the Answer's notes plus the old chain's (core_balance_not_solved, switch-over note 7); all class R (note 15)
    rec["notes"] = list(rec.get("notes") or []) + list(chain.notes)
    # table_read: the history actually read O3's table, i.e. load_for returned a grid from a file whose blob equals the
    # pinned table tree's committed table (t2 note 2's frozen-table mode; r2 run_oracle B1; TABLE_TREE since E-steps R7b)
    rec["table_read"] = any(ok and blob is not None and blob == _committed_blob(path) for path, blob, ok in
                            chain.table_reads)


def _sid(body, options, answer=None) -> str:
    if answer is not None and answer.quantities:
        return answer.quantities[0].provenance.solver.solve_id
    return context.solve_id_of(sv._canonical(body), lm.material_bytes(), options) if body is not None else ""


def one(body_yaml: str, state, options=None, chain: bool = True, member=None,
        registry=None) -> dict:
    """The comparator record of one (body, state). `state` is «declared» or a T_pot float. `chain` False skips the old
    chain (legacy_nodes stays {}), for O9 states only (--no-chain-for-points). `member`: member.member_of(body),
    solved once by a caller with many states; None solves it here when the body is inverse."""
    if options is None:                              # board M: the body's route (silicate_routes.yaml); explicit Options win
        route = from_v1.silicate_route(body_yaml)
        if isinstance(route, result.Refusal):
            opts0 = context.Options(x0_strict=True)
            return {"header": {**_header(opts0, ""), "chain": chain or state == "declared"}, "body": Path(body_yaml).stem,
                    "state": state, "outcome_kind": "refusal", "quantities": [], "boundaries": [],
                    "refusal": {"id": route.id, "evidence": result.plain(dict(route.evidence))}, "no_answer": None,
                    "legacy_nodes": {}, "table_read": False, "notes": []}
        options = context.Options(x0_strict=True, silicate_records=route)
    rec = _one(body_yaml, state, options, chain if state != "declared" else True, member, registry)
    rec["header"]["chain"] = chain or state == "declared"
    return rec


def is_bulk_v2(body_yaml: str) -> bool:
    """layers S1 §2.5: a body file whose top level holds `bulk:` is a v2 document (validate.load); every other file
    keeps the v1 path (from_v1.load_v1) byte for byte."""
    try:
        doc = vd.parse(Path(body_yaml).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, vd.LoadError):   # unreadable: the v1 loader names the refusal as today
        return False
    return isinstance(doc, dict) and "bulk" in doc


def requests_dir(out) -> Path:
    """layers S2 §3 (rev 1, 68 B2): build requests go beside OUT_DIR, never into it — OUT_DIR's readers (compare.py
    load_rewrite, evc_acceptance, the evc-a5 scripts) take every .json or every entry there as a record."""
    return Path(str(out).rstrip("/") + "-build-requests")


def write_request(rec, stem: str, tmp: Path):
    """layers S2 §3: the record's build request, if its refusal carries one, into the run's tmp (moved with the
    records after the run; a STOP before that leaves neither). Returns the tmp path or None."""
    from solver import silicate_source as ss
    req = ((rec.get("refusal") or {}).get("evidence") or {}).get("request")
    if rec.get("outcome_kind") != "refusal" or (rec.get("refusal") or {}).get("id") != "input.no_table_for_composition" \
            or req is None:
        return None
    d = tmp / "requests"
    d.mkdir(exist_ok=True)
    f = d / f"{stem}__{req['composition_key']}.json"
    f.write_text(ss.request_json(req), encoding="utf-8")
    return f


def load_body(body_yaml: str, registry=None, silicate_records=False):
    """The body of a run: v2 `bulk:` documents through validate.load, every other file through from_v1.load_v1, loaded
    for the run's route (`silicate_records`: a crusted inversion body maps its record-route x₀ block; crust record-route
    D1-a, note 1 B)."""
    if is_bulk_v2(body_yaml):
        return vd.load(body_yaml, vd.production_materials(vd.PRODUCTION, registry))
    got = from_v1.load_v1(body_yaml, registry=registry, silicate_records=silicate_records)
    return got[0] if isinstance(got, tuple) else got


def fe_budget_record(body, answer):
    """layers S1 §2.5 (design §4.6 (b2), S0 68 n1): the Fe-budget misfit as a recorded field, or None. Written only
    when the body's mantle carries `bulk_plan` and the closure is boundary_mass (the conditional way `member` is
    written), so every other record keeps exactly the contract's FIELDS."""
    if body.closure.kind != "boundary_mass":
        return None
    plan = next((l.composition.extra["bulk_plan"] for l in body.layers
                 if l.composition is not None and "bulk_plan" in l.composition.extra), None)
    if plan is None:                                    # no bulk_plan: nothing read from the answer (68 51c3a7658)
        return None
    cmf = next((q.point for q in answer.quantities if q.key == "core_mass_fraction"), None)   # result.Quantity.point
    if cmf is None:
        return None
    return pt.fe_budget_misfit(plan["x_Fe"], plan["bulk_Fe"], plan["fe_metal_fraction"], cmf)


def _one(body_yaml: str, state, options, chain: bool, member=None, registry=None) -> dict:
    stem = Path(body_yaml).stem
    v2 = is_bulk_v2(body_yaml)
    if v2:                                             # layers S1 §2.5: no v1 file, so no legacy chain to run
        chain = False
    body = load_body(body_yaml, registry, options.silicate_records)
    rec = {"header": None, "body": stem, "state": state, "outcome_kind": None, "quantities": [], "boundaries": [],
           "refusal": None, "no_answer": None, "legacy_nodes": {}, "table_read": False, "notes": []}
    if v2:
        rec["notes"].append({"kind": "bulk_v2_no_legacy_chain", "text": "a v2 bulk: body has no v1 file; the legacy "
                             "chain is not run (layers S1 §2.5)"})
    t_pot = None if state == "declared" else float(state)
    if isinstance(body, result.Refusal):
        rec.update(header=_header(options, ""), outcome_kind="refusal",
                   refusal={"id": body.id, "evidence": result.plain(dict(body.evidence))})
        chain and _legacy(rec, lv.run_chain(body_yaml, None, refusal_text=body.text, t_pot=t_pot))
        return rec
    if t_pot is not None and body.surface.t_pot is None:
        rec.update(header=_header(options, _sid(body, options)), outcome_kind="refusal",
                   refusal={"id": "input.cross_field", "evidence": {
                       "rule": "t_pot_state_without_t_pot",
                       "detail": f"{stem} declares no potential temperature; a T_pot state has no meaning for it"}})
        return rec
    if t_pot is not None:
        got_m = member if member is not None else mb.member_of(body, options.materials, registry,   # its member
                                                               options.silicate_records, options.x0_strict)
        if got_m is not None:
            fb, info = got_m
            rec["member"] = result.plain(info)
            if fb is None and info.get("member_refusal") is not None:   # 68 N2: the member's own named refusal
                rec.update(header=_header(options, _sid(body, options)), outcome_kind="refusal",
                           refusal=info["member_refusal"])
                return rec
            if fb is None:
                rec.update(header=_header(options, _sid(body, options)), outcome_kind="refusal",
                           refusal={"id": "input.cross_field", "evidence": {
                               "rule": "member_needs_declared_answer",
                               "detail": f"{stem}'s declared state did not answer, so it has no forward member"}})
                return rec
            body = fb
        body = dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=t_pot))
    out, _warm = sv.solve(body, options, registry=registry)
    if isinstance(out, result.Answer):
        rec.update(header=_header(options, _sid(body, options, out)), outcome_kind="answer",
                   quantities=[result.plain(q) for q in out.quantities],
                   boundaries=[result.plain(b) for b in out.boundaries],
                   notes=rec["notes"] + [result.plain(n) for n in out.notes],   # switch-over §5 (Q2); comparator note 15: class R
                   zones=[result.plain(z) for z in getattr(out, "zones", ())])        # zones-prereg §2.4: class R
        if getattr(out, "closure_residual", None) is not None:
            rec["closure_residual"] = result.plain(out.closure_residual)     # zones-prereg note 2: only when the check ran
        fe = fe_budget_record(body, out)
        if fe is not None:
            rec["fe_budget_misfit"] = fe                     # layers S1 §2.5: optional, like rec["member"]
        chain and _legacy(rec, lv.run_chain(body_yaml, out, t_pot=t_pot))
    elif isinstance(out, result.NoAnswer):
        rec.update(header=_header(options, _sid(body, options)), outcome_kind="no_answer",
                   no_answer={"reason": out.reason, "evidence": result.plain(dict(out.evidence))})
        chain and _legacy(rec, lv.run_chain(body_yaml, None, refusal_text=out.text, t_pot=t_pot))
    else:
        rec.update(header=_header(options, _sid(body, options)), outcome_kind="refusal",
                   refusal={"id": out.id, "evidence": result.plain(dict(out.evidence))})
        chain and _legacy(rec, lv.run_chain(body_yaml, None, refusal_text=out.text, t_pot=t_pot))
    return rec


def states_for(stem: str, points_json: str) -> list:
    states = ["declared"]
    if points_json != "-":
        rows = json.loads(Path(points_json).read_text(encoding="utf-8"))
        for b, t, _tag in rows:
            if b == stem and float(t) not in states:
                states.append(float(t))
    return states


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    dt = 10.0
    if "--sensitivity-dt" in argv:
        i = argv.index("--sensitivity-dt")
        try:
            dt = float(argv[i + 1])
        except (IndexError, ValueError):
            print("STOP: --sensitivity-dt needs a number")
            return 2
        del argv[i:i + 2]
    chain = "--no-chain-for-points" not in argv
    if not chain:
        argv.remove("--no-chain-for-points")
    silicate = None                                  # board M: no flag → the body's route (silicate_routes.yaml)
    if "--silicate-records" in argv:
        i = argv.index("--silicate-records")
        val = argv[i + 1] if i + 1 < len(argv) else None
        if val not in ("on", "off"):
            print("STOP: --silicate-records needs on or off")
            return 2
        silicate = val == "on"
        del argv[i:i + 2]
    x0_strict = True                                 # R-mid (crust record-route note 4): a record ships, so strict
    if "--x0" in argv:                               # unless the authoring path asks for ordinary by name
        i = argv.index("--x0")
        val = argv[i + 1] if i + 1 < len(argv) else None
        if val not in ("strict", "ordinary"):
            print("STOP: --x0 needs strict or ordinary")
            return 2
        x0_strict = val == "strict"
        del argv[i:i + 2]
    materials = "legacy" if "--legacy-materials" in argv else "registry"
    if materials == "legacy":
        argv.remove("--legacy-materials")
    if silicate is None:
        if len(argv) != 3:
            print(__doc__)
            return 2
        silicate = from_v1.silicate_route(argv[0])
        if isinstance(silicate, result.Refusal):
            print(f"STOP: silicate_route: {silicate.text}")
            return 2
    if silicate and materials == "legacy":            # 68 B2: legacy resolution ignores the switch (board M: a routed body too)
        print("STOP: --silicate-records on (or a body routed to records by solver/data/silicate_routes.yaml) needs the "
              "registry (not --legacy-materials): a legacy solve reads no record; pass --silicate-records off")
        return 2
    if len(argv) != 3:
        print(__doc__)
        return 2
    body_yaml, points_json, out_dir = argv
    out = Path(out_dir)
    if out.exists() and any(out.iterdir()):
        print(f"STOP: {out} is not empty (stale files would mix into the comparison)")
        return 2
    req_out = requests_dir(out)
    if req_out.exists() and any(req_out.iterdir()):
        print(f"STOP: {req_out} is not empty (stale build requests would mix in; layers S2 §3)")
        return 2
    options = context.Options(sensitivity_dt=dt, materials=materials, silicate_records=silicate, x0_strict=x0_strict)
    registry = mr.load() if materials == "registry" else None     # switch-over note 5: one load per run, passed down
    stem = Path(body_yaml).stem
    tmp = Path(tempfile.mkdtemp(prefix=f"run_oracle_{stem}_"))
    try:
        states = states_for(stem, points_json)
        member = None
        if len(states) > 1:                          # one declared solve per body for all its T_pot states
            body = load_body(body_yaml, registry, options.silicate_records)
            if not isinstance(body, result.Refusal):
                member = mb.member_of(body, options.materials, registry, options.silicate_records, options.x0_strict)
        for state in states:
            rec = one(body_yaml, state, options, chain, member, registry)
            name = f"{stem}__{'declared' if state == 'declared' else repr(state)}.json"
            (tmp / name).write_text(json.dumps(rec, ensure_ascii=False, allow_nan=False, indent=1) + "\n",
                                    encoding="utf-8")
            write_request(rec, stem, tmp)            # layers S2 §3: inside the try, so a STOP leaves neither file
            if "fe_budget_misfit" in rec:            # layers S1 §2.5: printed from the record, not recomputed
                fe = rec["fe_budget_misfit"]
                print(f"{name}: fe_budget_misfit {fe['misfit']!r} (implied core Fe {fe['implied_core_Fe']!r} = "
                      f"x_Fe {fe['x_Fe']!r} × fitted CMF {fe['fitted_core_mass_fraction']!r}; declared "
                      f"{fe['declared_core_Fe']!r} = {fe['fe_metal_fraction']!r} × bulk Fe {fe['bulk_Fe']!r}; {fe['grade']})")
    except Exception as exc:                         # a STOP: nothing is written to OUT_DIR
        shutil.rmtree(tmp, ignore_errors=True)
        print(f"STOP: {type(exc).__name__}: {exc}")
        return 2
    out.mkdir(parents=True, exist_ok=True)
    reqs = tmp / "requests"
    for f in sorted(tmp.iterdir()):
        if f != reqs:
            shutil.move(str(f), out / f.name)
    if reqs.is_dir():                                # layers S2 §3: beside OUT_DIR, as the records are moved (68 n4:
        req_out.mkdir(parents=True, exist_ok=True)   # this loop is outside the try, as the records' is)
        for f in sorted(reqs.iterdir()):
            shutil.move(str(f), req_out / f.name)
        reqs.rmdir()
    tmp.rmdir()
    return 0


if __name__ == "__main__":
    sys.exit(main())
