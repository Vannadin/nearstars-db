# IAPWS-95 평가기와 뜨거운 얕은 물의 시험: 공표문 표 7·8, 끓는 압력 표(B1), 상자·경계·이동·끓음·임계·1273 K (등록 2-34 합격선 1–6, 대조군)
"""Tests of solver/iapws95.py and of the record's hot shallow liquid (pc/ea-kernel/2-34/registration.frozen.md lines 1–6,
B1, and their controls). Every number the formula reads comes from the shipped h2o record."""
import copy
import math
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from solver import iapws95
from solver import liquid_join as lj
from solver import material_registry as mr
from solver import material_view as mv
from solver import stepper as st

FILE = Path(mr.__file__).parent / "materials" / "h2o.yaml"
REC = yaml.safe_load(FILE.read_text(encoding="utf-8"))
PH = next(p for p in REC["phases"] if p["id"] == "water95")
EV_ARGS = mr.evaluator_args(PH["eos"]["evaluator"])
HOT = REC["source_joins"][0]["hot_source"]

#: R6-95(2018) Table 7, p. 15: T [K], ρ [kg/m³], p [MPa], c_v [kJ/kg/K], w [m/s], s [kJ/kg/K]
TABLE7 = ((300, 996.5560, 0.992418352e-1, 4.13018112, 1501.51914, 0.393062643),
          (300, 1005.308, 20.0022515, 4.06798347, 1534.92501, 0.387405401),
          (300, 1188.202, 700.004704, 3.46135580, 2443.57992, 0.132609616),
          (500, 0.4350000, 0.999679423e-1, 1.50817541, 548.314253, 7.94488271),
          (500, 4.532000, 0.999938125, 1.66991025, 535.739001, 6.82502725),
          (500, 838.0250, 10.0003858, 3.22106219, 1271.28441, 2.56690919),
          (500, 1084.564, 700.000405, 3.07437693, 2412.00877, 2.03237509),
          (647, 358.0000, 22.0384756, 6.18315728, 252.145078, 4.32092307),
          (900, 0.2410000, 0.100062559, 1.75890657, 724.027147, 9.16653194),
          (900, 52.61500, 20.0000690, 1.93510526, 698.445674, 6.59070225),
          (900, 870.7690, 700.000006, 2.66422350, 2019.33608, 4.17223802))
#: R6-95(2018) Table 8, p. 15: T [K], p_σ [MPa], ρ′, ρ″ [kg/m³], s′, s″ [kJ/kg/K]
TABLE8 = ((275, 0.698451167e-3, 999.887406, 0.550664919e-2, 0.283094670e-1, 9.10660121),
          (450, 0.932203564, 890.341250, 4.81200360, 2.10865845, 6.60921221),
          (625, 16.9082693, 567.090385, 118.290280, 3.80194683, 5.18506121))


def table7_off(ev):
    worst = 0.0
    for t, r, p, cv, w, s in TABLE7:
        o = ev.at_rho(r, t)
        sound = math.sqrt(o["c_p"] / o["c_v"] * o["dpdr"])
        worst = max(worst, abs(o["p"] / (p * 1e6) - 1), abs(o["c_v"] / (cv * 1e3) - 1), abs(sound / w - 1),
                    abs(o["s"] / (s * 1e3) - 1))
    return worst


def saturation(ev, t, rl, rv):
    """The formula's own equal-P, equal-G solve at T (Newton in ρ′, ρ″; p from the vapour side)."""
    for _ in range(400):
        a, b = ev.at_rho(rl, t), ev.at_rho(rv, t)
        f = np.array([a["p"] - b["p"], a["g"] - b["g"]])
        if abs(f[0]) <= 1e-13 * b["p"] and abs(f[1]) <= 1e-13 * abs(b["g"]):
            break
        j = np.array([[a["dpdr"], -b["dpdr"]], [a["dpdr"] / rl, -b["dpdr"] / rv]])
        dl, dv = np.linalg.solve(j, -f)
        lam = 1.0
        while not (rl + lam * dl > ev.rho_c > rv + lam * dv > 0) and lam > 1e-12:
            lam *= 0.5
        rl, rv = rl + lam * dl, rv + lam * dv
    return ev.at_rho(rv, t)["p"], rl, rv, ev.at_rho(rl, t)["s"], ev.at_rho(rv, t)["s"]


class Formula(unittest.TestCase):
    """Line 1 and B1."""

    @classmethod
    def setUpClass(cls):
        cls.ev = iapws95.Iapws95(EV_ARGS)

    def test_table_7(self):
        self.assertLess(table7_off(self.ev), 1e-8)

    def test_table_8(self):
        for t, p, rl, rv, sl, sv in TABLE8:
            got = saturation(self.ev, t, rl * 1.001, rv * 0.999)
            for g, want in zip(got, (p * 1e6, rl, rv, sl * 1e3, sv * 1e3)):
                with self.subTest(t=t, want=want):
                    self.assertLess(abs(g / want - 1), 1e-8)

    def test_the_record_table_against_table_8(self):
        for t, p, *_ in TABLE8[1:]:
            self.assertLess(abs(self.ev.p_sigma(t) / (p * 1e6) - 1), 1e-8)

    def test_b1_midpoints_from_500_k_to_t_c(self):
        """B1: the baked table against the formula's own solve at the midpoints of its nodes, 500 K to T_c, 1e-8."""
        ts = [t for t in EV_ARGS["sat_t"] if t >= 500.0]
        worst, rl, rv = 0.0, 840.0, 13.0
        for a, b in zip(ts, ts[1:-1]):                # the last interval ends at T_c itself, where no two branches exist
            m = 0.5 * (a + b)
            p, rl, rv, *_ = saturation(self.ev, m, max(rl, self.ev.rho_liquid_sat(m)), rv)
            worst = max(worst, abs(self.ev.p_sigma(m) / p - 1))
        self.assertLess(worst, 1e-8)

    def test_the_coefficients_are_the_sources(self):
        """The record says where they come from: the release and the machine-read file, with its sha256."""
        where = PH["eos"]["evaluator"]["source"]["where"]
        self.assertIn("IAPWS95.m", where)
        self.assertIn("sha256", where)
        self.assertEqual(PH["eos"]["evaluator"]["source"]["cache"], "IAPWS-R6-95-2018.pdf")

    def test_control_a_coefficient_in_its_tenth_digit(self):
        args = copy.deepcopy(EV_ARGS)
        args["n"] = list(args["n"])
        args["n"][2] *= 1 + 1e-9
        self.assertGreater(table7_off(iapws95.Iapws95(args)), 1e-8)


class Field(unittest.TestCase):
    """Lines 2–6 on the record's view."""

    @classmethod
    def setUpClass(cls):
        cls.view = mv.RecordView(REC, 300.0)
        cls.j = cls.view._joined["water1"].join
        cls.ev = cls.j.hot[0]

    def count(self):
        n = [0]
        real = iapws95.Iapws95.state

        def counted(ev, p, t):
            n[0] += 1
            return real(ev, p, t)
        return n, mock.patch.object(iapws95.Iapws95, "state", counted)

    def test_line_2_the_box_answers_from_the_formula(self):
        bad, gas = [], 0
        for t in np.arange(500.1, 1273.0, 5.0):
            lo = self.ev.p_sigma(t) if t < self.ev.t_c else 1e5
            for p in np.arange(lo, 99.9e6, 2.0e6):
                got = self.view.state(float(p), float(t))
                x = self.ev.state(float(p), float(t))
                if x["rho"] < self.ev.rho_c:                     # 2-44 (2-34 note 4): the gas-density part refuses
                    gas += 1
                    if not (isinstance(got, st.Stop) and got.record.refusal == "input.water_gas_density"):
                        bad.append((p, t, "served below ρc", got))
                    continue
                if isinstance(got, st.Stop):
                    bad.append((p, t, got.record.why))
                    continue
                if not abs(got[0] / x["rho"] - 1) < 1e-3:     # the join's shift b moves ρ a little; the source is the formula
                    bad.append((p, t, got[0], x["rho"]))
        self.assertFalse(bad[:5])
        self.assertEqual(gas, 5207)                              # 2-44 note 1 / 2-34 note 4: the count, pinned

    def test_line_2_control_the_package_spline_in_place(self):
        """SeaFreeze's water_IAPWS95 spline as the hot source: at 600 K, 15 MPa it is tens of per cent off (scope §0)."""
        from seafreeze import seafreeze as sf

        def spline(j, p, t):
            x = np.empty(2, dtype=object)
            x[0], x[1] = np.array([p / 1e6]), np.array([t])
            o = sf.getProp(x, "water_IAPWS95")
            return {"rho": float(o.rho), "alpha": float(o.alpha), "c_p": float(o.Cp), "k_t": float(o.Kt) * 1e6,
                    "g": float(o.G), "s": float(o.S)}
        with mock.patch.object(lj.Join, "_hot", spline):
            got = self.j.at(15.0e6, 600.0)["rho"]
        self.assertGreater(abs(got / self.ev.state(15.0e6, 600.0)["rho"] - 1), 0.1)

    def test_line_8_control_the_500_k_edge_read_from_the_formula(self):
        """Note 8's edges read from water2, as built; read from the formula below 0.1 GPa, the edge tables move, and with
        them every h2o bit above 0.1 GPa: line 8 red."""
        j, ev = self.j, self.ev
        fresh = lj.Join(j.low.submodel, j.high.submodel, j.p, j.t, j.n_p, j.n_t, j.t_cold, j.s0, j.p_nodes, j.t_nodes, j.hot)
        real = fresh.high.row

        def row(ps, ts):
            out = real(ps, ts)
            ps = np.atleast_1d(ps)
            for i, p in enumerate(ps):
                if p < 1e8 and len(np.atleast_1d(ts)) == 1:
                    x = ev.state(float(p), float(np.atleast_1d(ts)[0]))
                    for k in ("rho", "c_p", "k_t", "s"):
                        out[k].reshape(-1)[i] = x[k]
            return out
        fresh.high.row = row
        self.assertNotEqual(fresh.edges["t"][1][:5], j.edges["t"][1][:5])

    def test_line_2_nothing_outside_reads_the_formula(self):
        n, patch = self.count()
        with patch:
            j = self.j
            fresh = lj.Join(j.low.submodel, j.high.submodel, j.p, j.t, j.n_p, j.n_t, j.t_cold, j.s0, j.p_nodes,
                            j.t_nodes, j.hot)
            fresh.edges                                    # the 500 K edge build
            for p in np.linspace(0.0, 2.3e9, 24):
                for t in np.linspace(250.0, 500.0, 11):
                    self.view.state(float(p), float(t))
            for p in np.linspace(1.0e8, 2.3e9, 12):
                for t in np.linspace(501.0, 1850.0, 12):
                    self.view.state(float(p), float(t))
        self.assertEqual(n[0], 0)

    def steps_at_0_1_gpa(self, j):
        worst, ds = 0.0, 0.0
        for t in np.linspace(500.1, 1273.0, 40)[:22]:           # 2-44 (2-34 note 4): the 18 from 936.09 K are gas-density
            a, b = j.at(math.nextafter(1e8, 0.0), float(t)), j.at(1e8, float(t))
            worst = max(worst, *(abs(a[k] / b[k] - 1) for k in ("rho", "c_p", "alpha")))
            ds = max(ds, abs(a["s"] - b["s"]))
        return worst, ds

    def test_line_3_the_0_1_gpa_edge(self):
        worst, ds = self.steps_at_0_1_gpa(self.j)
        self.assertLess(worst, 1e-4)
        self.assertLess(ds, 0.15)
        self.assertGreater(ds, 0.05)                       # the expected 0.13 J/kg/K is there: the exception is real

    def test_line_3_the_500_k_edge_and_the_corner(self):
        worst = 0.0
        for p in list(np.linspace(self.ev.p_sigma(500.0), 1e8, 40)) + [math.nextafter(1e8, 0.0)]:
            a, b = self.j.at(float(p), 500.0), self.j.at(float(p), math.nextafter(500.0, 600.0))
            worst = max(worst, *(abs(a[k] / b[k] - 1) for k in ("rho", "c_p", "alpha")))
        self.assertLess(worst, 1e-4)

    def test_line_3_control_no_shift(self):
        bare = copy.copy(self.j)
        bare.hot = (*self.j.hot[:3], 0.0, 0.0)
        self.assertGreater(self.steps_at_0_1_gpa(bare)[1], 0.15)

    def test_line_4_the_exception_is_in_the_record(self):
        for k in ("g_shift", "g_shift_t"):
            self.assertTrue(math.isfinite(float(HOT[k]["value"])))
        self.assertEqual(self.j.hot[3:], (float(HOT["g_shift"]["value"]), float(HOT["g_shift_t"]["value"])))
        self.assertIn("not to second order", HOT["exception"])

    def boiling(self):
        out = []
        for t in (520.0, 600.0, 640.0):
            ps = self.ev.p_sigma(t)
            out.append([self.view.state(ps * f, t) for f in (0.999, 1.0, 1.001)])
        return out

    def test_line_5_boiling(self):
        for row in self.boiling():
            self.assertIsInstance(row[0], st.Stop)
            self.assertIn("below its boiling pressure", row[0].record.why)
            self.assertFalse(isinstance(row[1], st.Stop) or isinstance(row[2], st.Stop))
        self.assertFalse(isinstance(self.view.state(0.0, 450.0), st.Stop))     # below 500 K the material answers, as today

    def test_line_5_control_no_boiling_refusal(self):
        with mock.patch.object(iapws95.Iapws95, "p_sigma", lambda ev, t: 0.0):
            got = [self.view.state(self.ev.p_sigma(t) * 0.999, t) for t in (520.0, 600.0)]
        self.assertFalse(any(isinstance(g, st.Stop) and "boiling" in g.record.why for g in got))

    def test_line_6_critical_box_and_1273_k(self):
        inside = self.view.state(22.84e6, 650.0)                     # on the critical isochore, 650 K
        self.assertIn("critical box", inside.record.why)
        self.assertFalse(isinstance(self.view.state(30.0e6, 650.0), st.Stop))
        self.assertIn("1273 K", self.view.state(3.0e7, 1273.5).record.why)
        self.assertEqual(self.view.state(3.0e7, 1272.5).record.refusal, "input.water_gas_density")   # 2-34 note 4

    def test_line_6_control_the_box_past_1273_k(self):
        rec = copy.deepcopy(REC)
        rec["refusals"] = [r for r in rec["refusals"] if "1273 K" not in r["reason"]]
        next(p for p in rec["phases"] if p["id"] == "water95")["window"]["t_max"] = 1400.0
        with mock.patch.object(iapws95.Iapws95, "state", lambda ev, p, t: iapws95.Iapws95.at_rho(ev, 600.0, t)):   # 2-44: above ρc, so only the box decides
            got = mv.RecordView(rec, 300.0).state(3.0e7, 1273.5)
        self.assertNotIsInstance(got, st.Stop)


if __name__ == "__main__":
    unittest.main()
