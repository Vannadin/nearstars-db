# 136 GPa 위 암석 기록(Sakai 2016)과 그 읽기의 시험 — 옮겨 적은 값, 따로 지은 식과의 대조, 표 오차, 열역학 항등식, 불러오기의 거절, 답의 이름표 (보드 2-99)
"""Board 2-99 (artifacts pc/item3/above-136/scaled/registration.frozen.md): A1 to A3 on the record silicate_ppv_sakai2016 and its reader
solver/deep_rock.py, the refusals of its loader, and that a view is stamped by the record it reads. The formula here is written apart from
the generator's (engine/tools/gen_deep_rock.py): another integral, another root search, the pressure in terms of V."""
import copy
import dataclasses
import math
import random
import unittest
from pathlib import Path
from unittest import mock

from scipy.integrate import quad
from scipy.optimize import brentq

from solver import deep_rock as dr, material_registry as mr, material_view as mv, solve as sv, stepper as st
from solver.from_v1 import thaw
from solver.tests.test_hot_rock import RECORDS, body, view, OPT

ID = "silicate_ppv_sakai2016"
REG = mr.load(only=[ID])
REC, TABLE = thaw(REG.get(ID)), REG.tables[ID]
#: Table 1 of the paper (p. 3), row «Keane, ab initio LDA, fit 8», in the record's units
TABLE_1 = {"v0": 164.22e-30, "k0": 205.4e9, "k0p": 5.069, "k_inf": 2.627, "gamma0": 1.495, "gamma_inf": 0.818, "beta": 1.97, "theta0": 995.0}
R, N_A = 8.314462618, 6.02214076e23
F = {k: c["value"] for k, c in REC["phases"][0]["eos"]["params"].items()}
MOLAR = F.pop("molar_mass")
V0 = F["v0"] * N_A / 4


def gamma(v): return F["gamma_inf"] + (F["gamma0"] - F["gamma_inf"]) * (v / V0) ** F["beta"]
def theta(v): return F["theta0"] * (v / V0) ** -F["gamma_inf"] * math.exp((F["gamma0"] - F["gamma_inf"]) / F["beta"] * (1 - (v / V0) ** F["beta"]))


def energy(v, t):
    """The Debye thermal energy of 5 atoms, J/mol."""
    z = theta(v) / t
    return 9 * 5 * R * t / z ** 3 * quad(lambda x: x ** 3 / math.expm1(x) if x else 0.0, 0.0, z, epsabs=0, epsrel=1e-12)[0]


def heat(v, t):
    z = theta(v) / t
    return 9 * 5 * R / z ** 3 * quad(lambda x: x ** 4 * math.exp(-x) / math.expm1(-x) ** 2 if x else 0.0, 0.0, z, epsabs=0, epsrel=1e-12)[0]


def pressure(v, t):
    k, ki = F["k0p"], F["k_inf"]
    keane = F["k0"] * (k / ki ** 2 * ((V0 / v) ** ki - 1) - (k / ki - 1) * math.log(V0 / v))
    return keane + gamma(v) / v * (energy(v, t) - energy(v, 300.0))


def formula(p, t):
    """(ρ, dT/dP, c_P) of the printed fit."""
    v = brentq(lambda x: pressure(x, t) - p, 0.25 * V0, 1.02 * V0, xtol=1e-15 * V0, rtol=1e-14)
    h = 1e-5 * v
    kt, cv, g = -v * (pressure(v + h, t) - pressure(v - h, t)) / (2 * h), heat(v, t), gamma(v)
    f = 1 + g * g * cv * t / (v * kt)
    return MOLAR / v, g * t / (kt * f), cv * f / MOLAR


def worst(states, k=None):
    """The largest relative distance of the table's read, at factor 1, from the formula, per quantity."""
    ho = dr.DeepRock(REC, TABLE, "silicate_slb_default_bse")
    ho.factor, out = 1.0, [0.0] * 3
    for p, t in states:
        got, want = ho.at(p, t)[0], formula(p, t)
        out = [max(o, abs(a / b - 1)) for o, a, b in zip(out, got, want)]
    return out


def identity(ho, by=1.0):
    """A3: the largest relative miss of α·T/(ρ·c_P) against dT/dP over the table's nodes from 1000 K up; `by` multiplies c_P."""
    miss = 0.0
    for p in ho.ps:
        for t in ho.ts:
            if t >= 1000.0:
                a, b = (t - 1.0, t) if t == ho.ts[-1] else (t - 0.5, t + 0.5)
                ra, rb = ho.at(p, a)[0][0], ho.at(p, b)[0][0]
                rho, dtdp, c_p = ho.at(p, t)[0]
                miss = max(miss, abs(-(rb - ra) / rho * t / (rho * c_p * by) / dtdp - 1))
    return miss


class Record(unittest.TestCase):
    def test_a1_the_printed_values(self):
        self.assertEqual(F, TABLE_1)
        self.assertAlmostEqual(MOLAR, (24.305 + 28.0855 + 3 * 15.9994) * 1e-3, places=12)
        self.assertEqual((REC["fit_table"]["source_range"]["p_max"], REC["fit_table"]["source_range"]["t_max"]), (1200e9, 5000.0))

    def test_a1_the_nodes_are_the_formula(self):
        pick = random.Random(299)
        nodes = [(TABLE["p"][pick.randrange(68)], TABLE["t"][pick.randrange(215)]) for _ in range(300)]
        nodes += [(TABLE["p"][a], TABLE["t"][b]) for a in (0, -1) for b in (0, 20, 44, -1)]
        self.assertLess(max(worst(nodes)), 1e-9)

    def test_a2_between_the_nodes(self):
        pick = random.Random(136)
        pts = [(136e9 * (TABLE["p"][-1] / 136e9) ** pick.random(), 200.0 + 9300.0 * pick.random()) for _ in range(1500)]
        rho, dtdp, c_p = worst(pts)
        self.assertLess(rho, 2e-6), self.assertLess(dtdp, 2e-5), self.assertLess(c_p, 1e-3)

    def test_a3_the_three_belong_together(self):
        for rec in RECORDS:
            ho = view(rec).handover
            self.assertLess(identity(ho), 1e-2, rec)
            self.assertGreater(identity(ho, by=ho.factor), 3e-2, "red when the heat capacity is not divided by the factor")

    def test_the_factors_are_the_reads_density_over_the_fits(self):
        for f, rec in zip(REC["fit_table"]["factors"], RECORDS):
            v = view(rec)
            self.assertEqual((f["rock"], f["read_stamp"], v.handover.factor), (v.material_id, v.stamp, f["factor"]["value"]))
            got = {t: float(v.read.state(203.2e9, t)["rho"]) / formula(203.2e9, t)[0] for t in f["spread_t"]}
            self.assertLess(abs(got[3500.0] / f["factor"]["value"] - 1), 1e-10)
            self.assertLess(max(abs(min(got.values()) / f["spread"][0] - 1), abs(max(got.values()) / f["spread"][1] - 1)), 1e-10)
            self.assertEqual((f["factor"]["grade"], bool(f["counter_evidence_searched"])), ("derived", True))


class Loading(unittest.TestCase):
    """What the registry and the view refuse. Never the older record in its place."""

    def stop(self, change, table=None):
        rec = copy.deepcopy(REC)
        change(rec)
        try:
            with mock.patch("solver.material_assemblage.read_table", lambda *_a: copy.deepcopy(thaw(table or TABLE))):
                mr._fit_table(rec, "x.yaml", Path("."))
        except mr._Stop as s:
            return s.stop.evidence["why"]
        return None

    def test_the_table(self):
        t = thaw(TABLE)
        self.assertIsNone(self.stop(lambda r: None))
        for name, table in (("do not rise", {**t, "p": t["p"][::-1]}), ("rho is not one positive number", {**t, "rho": t["rho"][:-1]}),
                            ("c_p is not one positive number", {**t, "c_p": [[float("nan")] * 215] + t["c_p"][1:]}), ("id differs", {**t, "id": "x"})):
            self.assertIn(name, self.stop(lambda r: None, table) or "")
        self.assertIn("repeats", self.stop(lambda r: r["fit_table"]["factors"].append(r["fit_table"]["factors"][0])))
        self.assertIn("outside its own spread", self.stop(lambda r: r["fit_table"]["factors"][0]["factor"].update(value=1.1)))
        self.assertIn("under solver/materials", self.stop(lambda r: r["fit_table"].update(file="../x.gz")))

    def test_the_shipped_file_is_pinned(self):
        rec = copy.deepcopy(REC)
        rec["fit_table"]["sha256"] = "0" * 64
        with self.assertRaises(mr._Stop) as c:
            mr._fit_table(rec, "x.yaml", Path(mr.__file__).parent / "materials")
        self.assertIn("not the record's pinned", c.exception.stop.evidence["why"])

    def test_a_view_whose_record_cannot_serve_it_is_refused(self):
        b = body(3.0, 1800.0, 0.02)
        reg = sv.registry_for(b, OPT)
        self.assertIn(ID, reg.records, "a rock record's load brings what its read names")
        rd = reg.get("silicate_slb_default_bse")["assemblage"]["read"]
        self.assertEqual(sv._deep_rock("silicate_slb_default_bse", {"stamp": rd["stamp"]}, reg), (None, None))
        gone = dataclasses.replace(reg, records={k: v for k, v in reg.records.items() if k != ID})
        for why, args in (("not a loaded fit_table record", ("silicate_slb_default_bse", rd, gone)),
                          ("not a loaded fit_table record", ("silicate_slb_default_bse", {**rd, "above": "silicate_prem_zeng2016"}, reg)),
                          ("holds no factor for it", ("another_rock", rd, reg)),
                          ("taken on another read", ("silicate_slb_default_bse", {**rd, "stamp": "0" * 64}, reg))):
            got, stop = sv._deep_rock(*args)
            self.assertIsNone(got)
            self.assertEqual((stop[0], stop[1][1]), ("read_unavailable", "above_unavailable"))
            self.assertIn(why, stop[1][2])


class Stamped(unittest.TestCase):
    def test_another_factor_is_another_answer(self):
        """The view's stamp and the solve's id both take the record in."""
        v = view()
        other = copy.copy(v)
        rec = copy.deepcopy(v.handover.record)
        rec["fit_table"]["factors"][0]["factor"]["value"] += 1e-6
        other.handover = dr.DeepRock(rec, TABLE, v.material_id)
        for f in (sv.views_stamp, sv._material_bytes):
            self.assertEqual(f({"mantle": v}), f({"mantle": copy.copy(v)}))
            self.assertNotEqual(f({"mantle": v}), f({"mantle": other}))


if __name__ == "__main__":
    unittest.main()
