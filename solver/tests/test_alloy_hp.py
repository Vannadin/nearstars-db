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


A3_SEAMS = (19e9, 35e9, 51e9, 136e9, 329e9)
A3_T = (2700.0, 3500.0, 4000.0, 5300.0, 6000.0)
A3_COMPS = ({}, {"S": 0.2}, {"O": 0.15}, {"Si": 0.15}, {"S": 0.08, "O": 0.03, "C": 0.01, "Si": 0.04, "Ni": 0.05})


def a3_worst(phase_of=None):
    """the largest relative one-sided difference of ρ and of (∂ln ρ/∂P)_T at every seam, T and composition of A3: the
    left limit read at the seam, the right one at the next float above it (one ulp of P, ~1e-16 of the value)"""
    worst = (0.0, None)
    for comp in A3_COMPS:
        x = tuple(comp.get(e, 0.0) for e in ALH.elements)          # mole fractions given directly
        ph = (phase_of or (lambda xx: hp.phase(HP, xx)))(x)
        for p in A3_SEAMS:
            for t in A3_T:
                (l0, s0), (l1, s1) = ph.ln_rho(p, t), ph.ln_rho(math.nextafter(p, math.inf), t)
                for a, b, what in ((math.exp(l0), math.exp(l1), "rho"), (s0, s1, "dlnrho/dP")):
                    rel = abs(a - b) / abs(a)
                    if rel > worst[0]:
                        worst = (rel, (comp, p / 1e9, t, what))
    return worst


class A2Nodes(unittest.TestCase):
    """A2: pure Fe at 136 and 329 GPa on the path reproduces the end member's ρ, K_T and α to 1e-9 relative; N5: the
    136 GPa node's ρ moved by 1e-6 fails it."""
    def _check(self, rule):
        for (p, t), s in zip(zip(rule.pn, rule.tn), rule.node_states):
            ref = rule.em.state(p, t)
            lp, _ = rule.path(p)
            got = {"rho": math.exp(lp) / 1e3, "k_t": None, "alpha": rule.alpha(p)[0]}
            x = (0.0,) * len(ALH.rows)
            got["k_t"] = 1.0 / rule.ln_rho(x, p, t)[1]
            for k in ("rho", "k_t", "alpha"):
                if abs(got[k] - ref[k]) > 1e-9 * abs(ref[k]):
                    return (p, k, got[k], ref[k])
        return None

    def test_nodes(self):
        self.assertIsNone(self._check(hp.rule_of(HP)))

    def test_table3_isochores(self):
        """the evaluator against Ichikawa 2014 Table 3 (28 cells), within 0.2 GPa (§10 A2; the prototype 0.13)"""
        tab = {8.935: (109.5, 118.7, 128.5, 138.9), 8.578: (134.1, 143.6, 153.7, 164.4), 8.220: (163.8, 173.6, 184.1, 195.1),
               7.863: (199.9, 210.0, 220.9, 232.3), 7.505: (243.9, 254.4, 265.7, 277.6), 7.148: (298.0, 308.9, 320.6, 332.9),
               6.791: (364.8, 376.1, 388.3, 401.2)}
        em = hp.rule_of(HP).em
        worst = max(abs(em.pressure(v, t) - pt) for v, ps in tab.items() for t, pt in zip((4000, 5000, 6000, 7000), ps))
        print(f"  [D] A2: Table 3 isochores, max |P_eval − P_printed| {worst:.3f} GPa over 28 cells")
        self.assertLess(worst, 0.2)

    def test_n5_node_moved_fails(self):
        import copy
        bad = copy.deepcopy(HP)
        rule = hp.rule_of(bad)
        lp = list(rule.l_nodes)
        lp[1] += math.log1p(1e-6)
        rule.l_nodes = tuple(lp)
        self.assertIsNotNone(self._check(rule))


class A3(unittest.TestCase):
    def test_c1_at_every_seam(self):
        rel, where = a3_worst()
        print(f"  [D] A3: largest one-sided relative difference {rel:.2e} at {where}")
        self.assertLess(rel, 1e-9)

    def test_n3_piecewise_linear_t_path_fails(self):
        """N3: a piecewise-linear T_path (each node slope the chord on its own side) breaks A3 at 136 GPa"""
        rule = hp.rule_of(HP)
        base = rule.tpath

        def linear(p):
            if p <= rule.pn[0]:
                s = (rule.tn[0] - rule.t_nodes[0]) / (rule.pn[0] - rule.pj)
                return rule.t_nodes[0] + s * (p - rule.pj), s
            if p <= rule.pn[1]:
                s = (rule.tn[1] - rule.tn[0]) / (rule.pn[1] - rule.pn[0])
                return rule.tn[0] + s * (p - rule.pn[0]), s
            return base(p)
        rule.tpath = linear

        def ph(x):
            import dataclasses
            return dataclasses.replace(hp.phase(HP, x), rule=rule)
        rel, where = a3_worst(ph)
        print(f"  [D] N3: piecewise-linear T_path, largest one-sided difference {rel:.2e} at {where}")
        self.assertGreater(rel, 1e-6)


_PH = {}


def rho_mole(comp, p, t):
    """ρ [g/cm³] at P [GPa], T, for a composition in mole fractions (the shape tool's and the prototype's convention)"""
    key = tuple(sorted(comp.items()))
    if key not in _PH:
        _PH[key] = hp.phase(HP, tuple(comp.get(e, 0.0) for e in ALH.elements))
    return _PH[key].density(p * 1e9, t) / 1e3


def t_joined(p):
    """the joined path: 2a's line T_path at or below 51 GPa, the record's T_path above"""
    return am._line(ALH, ALH.t[0], ALH.t[1], p * 1e9)[0] if p <= 51.0 else hp._rule_cached(HP).tpath(p)[0]


def ratio_end_rows():
    """§10 S1's domain on the code tip after post-freeze note 3: every row to the record's own sampled end above 51 GPa
    (Ni's is the ratio Ni/(Fe + Ni) 0.12, the binary end c 0.12), the two mixtures, and the declared pairs with the Ni +
    trace pairs re-placed on the ratio end (Ni 0.1188 + S/H 0.01, ratio 0.1200): 202 rows"""
    from solver import shape_checks as SC
    ends = {r["element"]: _end(r) for r in HP["phases"][0]["eos"]["alloy_hp"]["rows"]}
    out = [(el, round(i / 100, 2), {el: i / 100}) for el, cm in ends.items() for i in range(1, int(round(cm * 100)) + 1)]
    mix = [r for r in SC.rows() if r[0] in ("mix", "mars-like")]
    pairs = []
    for m in SC.PAIRS:
        m = dict(m)
        if "Ni" in m:
            light = sum(v for k, v in m.items() if k != "Ni")
            m["Ni"] = round(min(m["Ni"], ends["Ni"] * (1.0 - light)), 6)
        pairs.append((f"pair {'+'.join(f'{k}{v}' for k, v in m.items())}", round(sum(m.values()), 4), m))
    return out + mix + pairs


def _end(r):
    return (r.get("c_max_hp") or r["ratio_to_fe_max_hp"])["value"]


class S1S3(unittest.TestCase):
    """S1–S3 (§10, §3.4; post-freeze note 3): the three standing shape checks over every row to its sampled end on the
    joined path 0.5–500 GPa, 0 hits with the two named exemptions."""
    def test_survey(self):
        from solver import shape_checks as SC
        rows = ratio_end_rows()
        hits, report = SC.survey(rho_mole, t_joined, row_list=rows, seams_report=False)
        print(f"  [D] S1-S3: {len(rows)} rows, {len(hits)} hits; smallest K_T step margin "
              f"{min(r[2]['min_step'] for r in report):.2e}")
        self.assertEqual((len(rows), hits), (202, []))
        self.assertIn(("pair Ni0.1188+S0.01", 0.1288, {"Ni": 0.1188, "S": 0.01}), rows)


_LO, _HI, _DROP = 35.0, 200.0, 4.2e-4


def _survey(rows, plant):
    from solver import shape_checks as SC
    return SC.survey(rho_mole, t_joined, row_list=rows, plant=plant, lo=_LO, hi=_HI, seams_report=False)[0]


def _gauss(amp, p0, w):
    return lambda p: amp * math.exp(-((p - p0) / w) ** 2)


def _bump_on(el, b):
    return lambda comp, p: math.exp(b(p)) if el in comp else 1.0


def _max_drop(rows, plant, agg=max):
    from solver import shape_checks as SC

    def K(comp, p, h=0.01):
        t = t_joined(p)
        r = rho_mole(comp, p, t) * plant(comp, p)
        return r / ((rho_mole(comp, p + h, t) * plant(comp, p + h) - r) / h)
    ps = SC.path_grid(_LO, _HI)
    return agg(max((ks[i - 1] - ks[i]) / ks[i - 1] for i in range(1, len(ks)))
               for ks in ([K(comp, p) for p in ps] for _r, _c, comp in rows))


def _size_to(target, make, rows, hi=1e-2, n=20, agg=max):
    lo = 0.0
    for _ in range(n):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if _max_drop(rows, make(mid), agg) < target else (lo, mid)
    return hi


class RecordPlants(unittest.TestCase):
    """§3.6's five record plants, re-pointed from 2a's path (solver/tests/test_shape_checks.py) at this record's rule
    over 35–200 GPa as the prototype planted them: identity, a row bump at 100 GPa, the same bump on the S column, a
    ln ρ slope added above the 136 GPa seam, and the smallest inflection pair; each sized to the K drop 0.042 %."""
    S010, O010, C010 = [("S", 0.10, {"S": 0.10})], [("O", 0.10, {"O": 0.10})], [("C", 0.10, {"C": 0.10})]
    SALL = [("S", c / 100, {"S": c / 100}) for c in range(1, 31)]

    def test_identity(self):
        self.assertEqual(_survey(self.S010 + self.O010, lambda comp, p: 1.0), [])

    def test_row_and_column(self):
        a = _size_to(_DROP, lambda a: _bump_on("S", _gauss(a, 100.0, 6.0)), self.S010)
        h = _survey(self.S010, _bump_on("S", _gauss(a, 100.0, 6.0)))
        self.assertTrue(h and any(x.startswith("K drop") for x in h[0][2]), (a, h))
        ac = _size_to(_DROP, lambda a: _bump_on("S", _gauss(a, 100.0, 6.0)), self.SALL, agg=min)
        hc = _survey(self.SALL, _bump_on("S", _gauss(ac, 100.0, 6.0)))
        self.assertEqual(len(hc), len(self.SALL), (ac, [r[:2] for r in hc]))

    def test_seam(self):
        kink = lambda b: (lambda comp, p: math.exp(b * (p - 136.0)) if ("O" in comp and p > 136.0) else 1.0)   # noqa: E731
        h = _survey(self.O010, kink(2.0e-6))
        self.assertTrue(h and any(x.startswith("K drop at [136") for x in h[0][2]), h)

    def test_inflection_pair(self):
        lo, hi = 0.0, 1e-2
        for _ in range(20):
            mid = 0.5 * (lo + hi)
            r = _survey(self.C010, _bump_on("C", _gauss(mid, 100.0, 6.0)))
            lo, hi = (mid, hi) if not any(x.startswith("I ") for hh in r for x in hh[2]) else (lo, mid)
        h = _survey(self.C010, _bump_on("C", _gauss(hi, 100.0, 6.0)))
        self.assertTrue(any(x.startswith("I ") for hh in h for x in hh[2]), (hi, h))


def _x(comp):
    return tuple(comp.get(e, 0.0) for e in ALH.elements)


def _refused(f):
    try:
        f()
    except Exception as e:                           # noqa: BLE001
        return str(e)
    return None


class A5Controls(unittest.TestCase):
    """A5: each row of §8's (c) table, the 500 GPa ceiling and the light-row checks refuse exactly their planted
    violation, by name; the identity reads answer (§10 A5, A5b; N4)."""
    def _phase_with(self, comp, edit):
        import dataclasses
        rule = hp.rule_of(HP)
        edit(rule)
        return dataclasses.replace(hp.phase(HP, _x(comp)), rule=rule)

    def test_identity_answers(self):
        for comp in ({}, {"S": 0.05, "O": 0.2}, {"S": 0.1, "Ni": 0.05}):
            for p in (19e9, 51e9, 100e9, 200e9, 320e9, 420.5e9, 499e9):
                self.assertIsNone(_refused(lambda: hp.phase(HP, _x(comp)).ln_rho(p, 0.0)), (comp, p))

    def test_composition_outside_the_simplex(self):
        self.assertIn("단체 밖", _refused(lambda: hp.phase(HP, _x({"S": 0.6, "O": 0.4}))))
        self.assertIn("단체 밖", _refused(lambda: hp.phase(HP, _x({"S": -0.01}))))

    def test_bracket(self):
        def edit(rule):
            base = rule.column
            rule.column = lambda el, part, p: (-60.0, 0.0) if (el, part) == ("O", "b") else base(el, part, p)
        ph = self._phase_with({"O": 0.2}, edit)
        self.assertIn("괄호", _refused(lambda: ph.ln_rho(200e9, 0.0)))

    def test_k_t(self):
        def edit(rule):
            ln = list(rule.l_nodes)
            ln[1] += math.log(0.7)
            rule.l_nodes = tuple(ln)
        ph = self._phase_with({}, edit)
        self.assertIn("K_T ≤ 0", _refused(lambda: ph.ln_rho(100e9, 0.0)))

    def test_alpha_and_c_v(self):
        def ea(rule):
            a = list(rule.a_nodes)
            a[2] = -1e-6
            rule.a_nodes = tuple(a)

        def ec(rule):
            c = list(rule.c_nodes)
            c[2] = -1.0
            rule.c_nodes = tuple(c)
        self.assertIn("α ≤ 0", _refused(lambda: self._phase_with({}, ea).ln_rho(328e9, 0.0)))
        self.assertIn("C_V ≤ 0", _refused(lambda: self._phase_with({}, ec).ln_rho(328.9e9, 0.0)))

    def test_light_rows(self):
        def plus4(rule):
            """the prototype's plant (phys_checks2.py): S's column set to a = 0, b = +4.0 g/cm³ per mole fraction"""
            base = rule.column
            rule.column = lambda el, part, p: ((4.0 if part == "b" else 0.0, 0.0) if el == "S" else base(el, part, p))
        for ni in (0.0, 0.05, 0.001):
            ph = self._phase_with({"S": 0.2, "Ni": ni}, plus4)
            self.assertIn("light elements do not lower", _refused(lambda: ph.ln_rho(200e9, 5000.0)) or "", ni)
        masked = self._phase_with({"S": 0.05, "O": 0.2}, plus4)          # A5b: the aggregate passes, the row does not
        self.assertIn("light row S does not lower", _refused(lambda: masked.ln_rho(200e9, 5000.0)) or "")

    def test_n4_s_slopes_flipped(self):
        import copy
        bad = copy.deepcopy(HP)
        for r in bad["phases"][0]["eos"]["alloy_hp"]["rows"]:
            if r["element"] == "S":
                r["slopes"] = [dict(s, value=-s["value"]) for s in r["slopes"]]
        for ni in (0.0, 0.05):
            x = tuple({"S": 0.1, "Ni": ni}.get(e, 0.0) for e in ALH.elements)
            self.assertIn("lower the density", _refused(lambda: hp.phase(bad, x).ln_rho(200e9, 0.0)), ni)

    def test_temperature(self):
        """directing 12-12 Q1 (post-freeze note 2), planted on each of the reader's three P branches (2a's reader at or
        below 51 GPa, the Hermite frame 51-329, the end member above 329): None and 0.0 read the path (sentinel);
        a negative, NaN or infinite T is refused in ln_rho; the check entry refuses None, 0.0, a negative T and a
        non-finite T, and answers a positive T exactly as the reader does"""
        for comp in ({}, {"S": 0.1}):
            ph = hp.phase(HP, _x(comp))
            for p in (30e9, 51e9, 200e9, 450e9):
                on_path = ph.ln_rho(p, ph.rule.tpath(p / 1e9)[0]) if p > 51e9 else None
                self.assertEqual(ph.ln_rho(p, None), ph.ln_rho(p, 0.0), (comp, p))
                if on_path is not None:
                    self.assertEqual(ph.ln_rho(p, 0.0), on_path, (comp, p))
                for t in (-1.0, -1e-300):
                    self.assertIn("T ≤ 0", _refused(lambda: ph.ln_rho(p, t)) or "", (comp, p, t))
                self.assertIn("T ≤ 0", _refused(lambda: ph.c_v_at(p, -1.0)) or "", (comp, p))
                self.assertEqual(ph.c_v_at(p, None), ph.c_v_at(p, 0.0), (comp, p))
                for t in (float("nan"), float("inf"), float("-inf")):
                    self.assertIn("유한하지 않다", _refused(lambda: ph.ln_rho(p, t)) or "", (comp, p, t))
                    self.assertIn("유한하지 않다", _refused(lambda: ph.c_v_at(p, t)) or "", (comp, p, t))
                    self.assertIn("유한하지 않다", _refused(lambda: ph.check(p, t)) or "", (comp, p, t))
                for t in (0.0, -5.0):
                    self.assertIn("T ≤ 0", _refused(lambda: ph.check(p, t)) or "", (comp, p, t))
                self.assertIn("T missing", _refused(lambda: ph.check(p, None)) or "", (comp, p))
                self.assertEqual(ph.check(p, 4500.0), ph.ln_rho(p, 4500.0), (comp, p))

    def test_ceiling(self):
        """(d): 500.5 GPa refused by the Material, by name; 420.5 GPa answered"""
        mat = hp.material(HP, {"S": 0.05})
        self.assertIsNone(_refused(lambda: mat.density(420.5e9, 5500.0)))
        self.assertIsNotNone(_refused(lambda: mat.density(500.5e9, 5500.0)))


class GradeTexts(unittest.TestCase):
    """§9 as texts (directing 12-12 Q2): density_reach names the zone and each row past its sampled end for the zone;
    the view's typed notes carry §6's thermal note, the off-domain T, C's joiner note, the Fe–O note and γ's band."""
    def _reach(self, comp, p):
        return hp.phase(HP, _x(comp)).density_reach(p)

    def test_zones(self):
        tx = hp.rule_of(HP).texts
        self.assertEqual(self._reach({}, 10e9), ("graded-extrapolation", tx["zone_0_19"]))
        self.assertEqual(self._reach({}, 25e9), ("ok", ""))                      # 19–35 GPa: analog, no reason
        self.assertIn("35–51 GPa", self._reach({}, 40e9)[1])
        self.assertEqual(self._reach({}, 80e9), ("graded-extrapolation", tx["zone_51_136"]))
        self.assertEqual(self._reach({}, 200e9), ("ok", ""))                     # 136–329 GPa: analog
        self.assertEqual(self._reach({}, 350e9), ("graded-extrapolation", tx["zone_329_420"]))
        self.assertEqual(self._reach({}, 450e9), ("graded-extrapolation", tx["zone_420_500"]))

    def test_rows(self):
        self.assertIn("51 GPa 위 표본 끝(0.30)", self._reach({"S": 0.35}, 200e9)[1])
        self.assertNotIn("표본 끝", self._reach({"O": 0.45}, 200e9)[1])          # O's sampled end above 51 is 0.5
        self.assertIn("equal atomic volume", self._reach({"Ni": 0.1}, 200e9)[1])
        self.assertIn("Si below 136 GPa", self._reach({"Si": 0.1}, 80e9)[1])
        self.assertEqual(self._reach({"Si": 0.1}, 200e9), ("ok", ""))

    def test_ni_ratio_end(self):
        """post-freeze note 3: Ni's end is the ratio Ni/(Fe + Ni) ≤ 0.12 the source sampled, on both sides of the
        guard's light-row branch (r2 rule 3)"""
        out = lambda comp: "비 0.12" in self._reach(comp, 200e9)[1]          # noqa: E731
        self.assertFalse(out({"Ni": 0.12}))                     # binary at the end: ratio 0.12, inside
        self.assertTrue(out({"Ni": 0.1201}))                    # just outside
        self.assertFalse(out({"Ni": 0.1199}))                   # just inside
        self.assertTrue(out({"Ni": 0.12, "S": 0.30}))           # ratio 0.171: outside, though c_Ni is 0.12
        self.assertFalse(out({"Ni": 0.0839, "S": 0.30}))        # ratio 0.11986: inside
        self.assertTrue(out({"Ni": 0.0841, "S": 0.30}))         # ratio 0.12014: outside

    def test_view_notes(self):
        v = hp.HpView(HP, {"S": 0.05, "O": 0.02, "C": 0.01}, 4000.0)
        tx = hp.rule_of(HP).texts
        texts = lambda p, t: [n.text for n in v.typed_notes(p, t)]          # noqa: E731
        self.assertIn(tx["fe_o_note"], texts(30e9, 2400.0))
        self.assertNotIn(tx["thermal_note"], texts(30e9, 2400.0))
        got = texts(100e9, 3000.0)
        for k in ("thermal_note", "c_note"):
            self.assertIn(tx[k], got)
        self.assertIn(tx["t_off_domain"].format(t=3000.0), got)
        self.assertEqual(texts(200e9, 5000.0), [tx["thermal_note"]])

    def test_record_phase_notes_reach_the_answer(self):
        """Follow-up (b): the record's declared phase note (2a and hp: the 31.75–35.75 GPa inflection pair) rides with an
        alloy view's notes inside its box and only there, for both views."""
        for rec, v in ((tam.REC, am.AlloyMixView(tam.REC, {"S": 0.15, "O": 0.04, "C": 0.014}, 1600.0, 0.0)),
                       (HP, hp.HpView(HP, {"S": 0.05, "O": 0.02, "C": 0.01}, 4000.0))):
            want = rec["phases"][0]["notes"][0]["text"]
            texts = lambda p, t: [n.text for n in v.typed_notes(p, t)]      # noqa: E731
            self.assertEqual(texts(33e9, 2400.0).count(want), 1, rec["id"])
            for p in (31.7e9, 35.8e9, 100e9):
                self.assertNotIn(want, texts(p, 2400.0), (rec["id"], p))


class KindRule(unittest.TestCase):
    """The registry's alloy_hp kind rule (material_registry._alloy_hp_rule): the record loads; each planted break is
    refused by name."""
    def _stop(self, edit):
        import copy
        from solver import material_registry as mr
        rec = copy.deepcopy(HP)
        edit(rec["phases"][0]["eos"])
        am_, hb = rec["phases"][0]["eos"]["alloy_mix"], rec["phases"][0]["eos"]["alloy_hp"]
        fr = {k: float(am_["frame"][k]["value"]) for k in ("p_floor", "p_graded_above", "p_ceiling")}
        ps = [float(a["p"]["value"]) for a in am_["anchors"]]
        got = []
        mr._alloy_hp_rule(am_, hb, fr, ps, [r["element"] for r in am_["rows"]], got.append)
        return got

    def test_identity(self):
        self.assertEqual(self._stop(lambda e: None), [])

    def test_plants(self):
        def drop_row(e):
            e["alloy_hp"]["rows"].pop()

        def swap_rows(e):
            r = e["alloy_hp"]["rows"]
            r[1], r[2] = r[2], r[1]

        def ceiling(e):
            e["alloy_hp"]["p_ceiling"]["value"] = 420e9

        def nodes(e):
            n = e["alloy_hp"]["nodes"]
            n[0], n[1] = n[1], n[0]

        def knot_a(e):
            e["alloy_hp"]["rows"][1]["knot_a"] = e["alloy_hp"]["rows"][1]["knot_b"]

        def slope(e):
            e["alloy_hp"]["rows"][0]["slopes"].pop()

        def two_ends(e):
            for r in e["alloy_hp"]["rows"]:
                if r["element"] == "Ni":
                    r["c_max_hp"] = r["ratio_to_fe_max_hp"]

        def no_end(e):
            del e["alloy_hp"]["rows"][0]["c_max_hp"]

        def scaled(e):
            for r in e["alloy_hp"]["rows"]:
                if "scaled_by" in r:
                    r["scaled_by"] = "Si"
        for f in (drop_row, swap_rows, ceiling, nodes, knot_a, slope, scaled, two_ends, no_end):
            self.assertTrue(self._stop(f), f.__name__)


class SolvePath(unittest.TestCase):
    """The hp rule is the one a solve reads (directing 12-12, H2 wiring): solve._alloy_view → material_view.alloy_view
    dispatches on the record's declared alloy_hp block. At or below 51 GPa it equals 2a's reader bit for bit; above, it
    is not 2a's carried lines; each (c) refusal is reached by name from this path; a block-less record is today's
    AlloyMixView. Plant: alloy_view without the dispatch → red."""
    def _view(self, rec, comp, t_pot=1600.0, rid="fe_alloy_hp"):
        import types
        from solver import solve as sv
        lay = types.SimpleNamespace(id="core", params={}, composition=types.SimpleNamespace(value=comp))
        body = types.SimpleNamespace(closure=types.SimpleNamespace(kind="R", name=None, layer=None),
                                     surface=types.SimpleNamespace(t_pot=t_pot), layers=(lay,))
        return sv._alloy_view(body, lay, False, 0.0, rid, rec, None)

    def _hp_view(self, comp=None):
        v, why = self._view(HP, comp or {"S": 0.05, "O": 0.02})
        self.assertIsNone(why)
        return v

    def test_dispatch_and_values(self):
        import copy
        v = self._hp_view()
        self.assertIsInstance(v, hp.HpView)
        flat = copy.deepcopy(HP)                          # the same record without its block: 2a's carried lines
        del flat["phases"][0]["eos"]["alloy_hp"]
        w, why = self._view(flat, {"S": 0.05, "O": 0.02})
        self.assertIsNone(why)
        self.assertIs(type(w), am.AlloyMixView)
        for p in (5e9, 19e9, 35e9, 50e9, 51e9):
            for t in (0.0, 2000.0, 2400.0):
                self.assertEqual(v.density(p, t), w.density(p, t), (p, t))
        self.assertGreater(abs(v.density(200e9, 4500.0) / w.density(200e9, 4500.0) - 1.0), 1e-3)

    def test_block_less_record_is_todays_view(self):
        v, why = self._view(tam.REC, {"S": 0.15, "O": 0.04, "C": 0.014}, rid="fe_alloy_2a")
        self.assertIsNone(why)
        self.assertIs(type(v), am.AlloyMixView)
        base = am.AlloyMixView(tam.REC, {"S": 0.15, "O": 0.04, "C": 0.014}, 1600.0, 0.0)
        for p in (10e9, 30e9, 45e9):
            self.assertEqual(v.density(p, 2000.0), base.density(p, 2000.0))

    def _refusal(self, v, p, t):
        got = v.density(p, t)
        return str(got) if not isinstance(got, float) else None

    def test_refusals_by_name(self):
        v = self._hp_view()
        for p in (30e9, 200e9, 450e9):
            self.assertIn("T ≤ 0", self._refusal(v, p, -1.0) or "")
            self.assertIn("유한하지 않다", self._refusal(v, p, float("inf")) or "")
        self.assertIsNotNone(self._refusal(v, 500.5e9, 5000.0))          # (d): above the ceiling
        rule = v.mat.phases[0].rule
        saved = dict(rule.__dict__)
        try:
            ln = list(rule.l_nodes)
            ln[1] += math.log(0.7)
            rule.l_nodes = tuple(ln)
            self.assertIn("K_T ≤ 0", self._refusal(v, 100e9, 3000.0) or "")
            rule.__dict__.update(saved)
            a = list(rule.a_nodes)
            a[2] = -1e-6
            rule.a_nodes = tuple(a)
            self.assertIn("α ≤ 0", self._refusal(v, 328e9, 5000.0) or "")
            rule.__dict__.update(saved)
            c = list(rule.c_nodes)
            c[2] = -1.0
            rule.c_nodes = tuple(c)
            self.assertIn("C_V ≤ 0", self._refusal(v, 328.9e9, 5000.0) or "")
            rule.__dict__.update(saved)
            base = rule.column
            rule.column = lambda el, part, p: ((4.0 if part == "b" else 0.0, 0.0) if el == "S" else base(el, part, p))
            self.assertIn("light elements do not lower", self._refusal(v, 200e9, 5000.0) or "")
        finally:
            rule.__dict__.clear()
            rule.__dict__.update(saved)
        for t_pot, name in ((-5.0, "T ≤ 0"), (float("nan"), "유한하지 않다")):
            w, why = self._view(HP, {"S": 0.05}, t_pot=t_pot)
            self.assertIsNone(w)
            self.assertIn(name, why[1])
        w, why = self._view(HP, {"S": 0.6, "O": 0.5})
        self.assertIsNone(w)

    def test_two_records_never_share_a_rule(self):
        """directing 12-12: two different hp records built in sequence, the first freed, never share a rule"""
        import copy
        import gc
        a = copy.deepcopy(HP)
        ra = hp.phase(a, _x({"S": 0.1})).ln_rho(200e9, 0.0)
        del a
        gc.collect()
        b = copy.deepcopy(HP)
        for r in b["phases"][0]["eos"]["alloy_hp"]["rows"]:
            if r["element"] == "S":
                r["slopes"] = [dict(s, value=s["value"] * 1.5) for s in r["slopes"]]
        rb = hp.phase(b, _x({"S": 0.1})).ln_rho(200e9, 0.0)
        self.assertNotEqual(ra, rb)
        self.assertEqual(rb, hp.phase(copy.deepcopy(b), _x({"S": 0.1})).ln_rho(200e9, 0.0))

    def test_sentinel_t_pot_builds(self):
        """r2 H2 (rule 3, benign side): t_pot 0.0 (and None, which solve turns into 0.0) builds HpView"""
        for t_pot in (0.0, None):
            v, why = self._view(HP, {"S": 0.05}, t_pot=t_pot)
            self.assertIsNone(why, t_pot)
            self.assertIsInstance(v, hp.HpView, t_pot)

    def test_plant_no_dispatch_is_red(self):
        from solver import material_view as mv
        real = mv.alloy_view
        mv.alloy_view = lambda record, weights, t_pot, p_stop=0.0: am.AlloyMixView(record, weights, t_pot, p_stop)
        try:
            v, _ = self._view(HP, {"S": 0.05, "O": 0.02})
            self.assertNotIsInstance(v, hp.HpView)          # the dispatch is what makes the solve read the hp rule
        finally:
            mv.alloy_view = real
        self.assertIsInstance(self._hp_view(), hp.HpView)


class JoinedNotes(unittest.TestCase):
    """Board 2-89 §2: notes that differ only in a sentence's number are one per side of its range, the ends as printed."""

    def rows(self, *states, view=None):
        from types import SimpleNamespace as NS
        from solver import material_notes as mn
        v = view or hp.HpView(HP, {"S": 0.05, "O": 0.02, "C": 0.01}, 4000.0)
        return mn._typed_notes(NS(id="core"), v, [(0.0, (1.0, p, t, t, 0.0, 0.0), None) for p, t in states], v.typed_notes)

    def about(self, notes, key="t_off_domain", slot="{t:.0f}"):
        head = hp.rule_of(HP).texts[key].split(slot)[0]
        return [n for n in notes if n.fields["text"].startswith(head)]

    def test_cold_good_hot_is_two_notes(self):
        got = self.about(self.rows((60e9, 2672.4), (80e9, 3100.2), (100e9, 3634.0), (120e9, 5000.0), (150e9, 7100.0), (160e9, 7300.0)))
        self.assertEqual([(n.fields["from"], n.fields["to"], n.fields["p_min"], n.fields["p_max"]) for n in got],
                         [(2672.0, 3634.0, 60e9, 100e9), (7100.0, 7300.0, 150e9, 160e9)])
        text = hp.rule_of(HP).texts["t_off_domain"].replace("{t:.0f}", "2672–3634")
        self.assertEqual((got[0].fields["text"], got[0].fields["range"]), (text, "declared_extension"))
        self.assertTrue(got[0].text.endswith(text))

    def test_a_limit_is_outside_when_printed(self):
        """3999.7 K prints 4000 and 7000.3 K prints 7000: each still falls on its own side; 4000 and 5000 K give no note."""
        got = self.about(self.rows((60e9, 3000.0), (70e9, 3999.7), (80e9, 4000.0), (90e9, 5000.0), (100e9, 7000.3), (110e9, 7100.0)))
        self.assertEqual([(n.fields["from"], n.fields["to"]) for n in got], [(3000.0, 4000.0), (7000.0, 7100.0)])

    def test_one_printed_number_is_the_text_as_it_was(self):
        got = self.about(self.rows((60e9, 2672.1), (61e9, 2672.4)))
        self.assertEqual([n.fields["text"] for n in got], [hp.rule_of(HP).texts["t_off_domain"].format(t=2672.0)])
        self.assertNotIn("from", got[0].fields)

    def test_gamma_sides_and_other_notes(self):
        """γ below 1.0 and above 3.5 apart, 0.9996 (printed 1.000) with the low side; another sentence is never joined in."""
        from types import SimpleNamespace as NS
        from solver import material_view as mv
        tx, gs = hp.rule_of(HP).texts, {1e9: 0.9, 2e9: 0.9996, 3e9: 3.6, 4e9: 3.75}
        v = hp.HpView(HP, {"S": 0.05}, 4000.0)
        fake = NS(mat=v.mat, material_id=v.material_id, typed_notes=lambda p, t: (
            mv.DeclaredNote("m", "liq", tx["gamma_band"].format(gamma=gs[p]), mv.DECLARED_EXTENSION),
            mv.DeclaredNote("m", "liq", tx["t_off_domain"].format(t=t - 3000.0), mv.DECLARED_EXTENSION),
            mv.DeclaredNote("m", "liq", f"another sentence {t:.0f}", mv.IN_DATA)))
        got = self.rows(*((p, 5000.0 + p / 1e9) for p in gs), view=fake)
        self.assertEqual([(n.fields["from"], n.fields["to"]) for n in self.about(got)], [(2001.0, 2004.0)])
        self.assertEqual([(n.fields["from"], n.fields["to"]) for n in self.about(got, "gamma_band", "{gamma:.3f}")], [(0.9, 1.0), (3.6, 3.75)])
        self.assertEqual(sum(n.fields["text"].startswith("another") for n in got), 4)

    def test_gamma_band_is_the_views_own(self):
        """material_notes.GAMMA_BAND against HpView.typed_notes: the sentence appears just outside it and not on it."""
        from solver import material_notes as mn
        v, head = hp.HpView(HP, {"S": 0.05}, 4000.0), hp.rule_of(HP).texts["gamma_band"].split("{")[0]
        real = type(v.mat.phases[0]).gruneisen
        try:
            for g, said in ((mn.GAMMA_BAND[0], False), (mn.GAMMA_BAND[1], False), (mn.GAMMA_BAND[0] - 1e-9, True),
                            (mn.GAMMA_BAND[1] + 1e-9, True)):
                type(v.mat.phases[0]).gruneisen = lambda *a, **k: g
                self.assertEqual(any(n.text.startswith(head) for n in v.typed_notes(100e9, 5000.0)), said, g)
        finally:
            type(v.mat.phases[0]).gruneisen = real


class A1n(unittest.TestCase):
    def test_note_carried_byte_equal(self):
        two_a = yaml.safe_load((ROOT / "solver" / "materials" / "fe_alloy_2a.yaml").read_text(encoding="utf-8"))
        self.assertEqual(HP["phases"][0]["notes"], two_a["phases"][0]["notes"])
        box = HP["phases"][0]["notes"][0]["box"]
        self.assertEqual((box["p_min"], box["p_max"]), (31.75e9, 35.75e9))
        self.assertLessEqual(box["p_max"], 51e9)          # inside the range where hp's values are 2a's (A1)


if __name__ == "__main__":
    unittest.main()
