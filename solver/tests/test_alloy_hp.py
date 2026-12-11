# 고압 철 합금 기록 시험 — A1(51 GPa 이하 2a 와 비트 일치), A1n(2a 의 변곡 주석을 그대로 지님), 마디·C¹·모양·(c)(d) 검사 (핵 합금 등록 §10)
"""Core-alloy registration (artifacts rewrite/core-alloy-hp-registration.frozen.md, ed. 5 with post-freeze note 1), §10.

A1: at or below 51 GPa the fe_alloy_hp phase's ρ, (∂ln ρ/∂P)_T, K_T, α, C_V and γ equal 2a's bit for bit (2a is
solver/materials/fe_alloy_2a.yaml, blob faa2b25c) on the alloy prereg's A2 grid (test_alloy_mix's P_GRID, T_GRID, the S
series at its three (O, C) pairs and the S binary), plus H and Ni compositions inside their c_max.
A1n: the record carries 2a's declared inflection note on 31.75–35.75 GPa byte-equal, where its values are 2a's.

Run from the worktree root:  python3 -m unittest solver/tests/test_alloy_hp.py
"""
import math
import subprocess
import unittest
from pathlib import Path

import yaml

from solver import alloy_hp as hp
from solver import alloy_mix as am
from solver.tests import test_alloy_mix as tam

ROOT = Path(__file__).resolve().parents[2]
A2_BLOB = "faa2b25cee37e483d978a001492c26a3c5489e87"
HP = yaml.safe_load((ROOT / "solver" / "materials" / "fe_alloy_hp.yaml").read_text(encoding="utf-8"))
AL2, ALH = tam.AL, am.alloy_of(HP)
HN_CASES = [{"H": h} for h in (0.001, 0.002, 0.003)] + [{"Ni": n} for n in (0.01, 0.05, 0.1)] + \
    [{"S": 0.1, "O": 0.01, "C": 0.005, "H": 0.002, "Ni": 0.05}]


def _six(ph, p, t):
    """the six quantities A1 names, each as a value or the refusal's (type, text)"""
    out = []
    for f in (lambda: ph.ln_rho(p, t), lambda: ph.density(p, t), lambda: ph.k_t_at(p, t), lambda: ph.alpha_at(p),
              lambda: ph.c_v_at(p, t), lambda: ph.gruneisen(ph.density(p, t), t, 0.0, p)):
        try:
            out.append(f())
        except Exception as e:                       # noqa: BLE001
            out.append((type(e).__name__, str(e)))
    return out


def a1_misses():
    """(composition, P, T, quantity index) where hp and 2a differ (`!=`, so -0.0 == 0.0 and NaN fails)"""
    misses, cells = [], 0
    cases = [{"S": s, "O": o, "C": c} for s in tam.S_WT for o, c in tam.OC_PAIRS] + HN_CASES
    xs = [(w, am.mole_fractions(AL2, w), am.mole_fractions(ALH, w)) for w in cases]
    xs += [({"c_S": c}, (c,) + (0.0,) * (len(AL2.rows) - 1), (c,) + (0.0,) * (len(ALH.rows) - 1)) for c in tam.C_S_BINARY]
    for w, x2, xh in xs:
        if xh[:len(x2)] != x2 or any(v != 0.0 for v in xh[len(x2):]):
            misses.append((w, None, None, "mole fractions"))
            continue
        L, R = am.phase(AL2, x2), hp.phase(HP, xh)
        for p in tam.P_GRID:
            for t in tam.T_GRID:
                cells += 1
                for i, (a, b) in enumerate(zip(_six(L, p, t), _six(R, p, t))):
                    if a != b:
                        misses.append((w, p, t, i))
    return misses, cells


class A1(unittest.TestCase):
    def test_reference_blob(self):
        out = subprocess.run(["git", "hash-object", "solver/materials/fe_alloy_2a.yaml"], cwd=ROOT, capture_output=True,
                             text=True, check=True).stdout.strip()
        self.assertEqual(out, A2_BLOB)

    def test_bit_identical_at_or_below_51(self):
        misses, cells = a1_misses()
        print(f"  [D] A1: {cells} (composition, P, T) cells × 6 quantities, {len(misses)} differ")
        self.assertEqual(misses, [])

    def test_the_branch_is_taken_above_51(self):
        """control: just above the join node hp answers from its own rule, not 2a's line (which would be refused
        there by 2a's frame or give 2a's extrapolation)"""
        x = am.mole_fractions(ALH, {"S": 0.1})
        R = hp.phase(HP, x)
        p = math.nextafter(51e9, math.inf)
        self.assertNotEqual(R.ln_rho(p, 0.0), am.AlloyMixPhase.ln_rho(R, p, 0.0))
        self.assertAlmostEqual(R.ln_rho(p, 0.0)[0], am.AlloyMixPhase.ln_rho(R, p, 0.0)[0], delta=1e-12)


class A1n(unittest.TestCase):
    def test_note_carried_byte_equal(self):
        two_a = yaml.safe_load((ROOT / "solver" / "materials" / "fe_alloy_2a.yaml").read_text(encoding="utf-8"))
        self.assertEqual(HP["phases"][0]["notes"], two_a["phases"][0]["notes"])
        box = HP["phases"][0]["notes"][0]["box"]
        self.assertEqual((box["p_min"], box["p_max"]), (31.75e9, 35.75e9))
        self.assertLessEqual(box["p_max"], 51e9)          # inside the range where hp's values are 2a's (A1)


if __name__ == "__main__":
    unittest.main()
