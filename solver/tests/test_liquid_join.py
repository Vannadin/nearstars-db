# 물의 두 자료를 곡선 하나로 이은 것의 시험: 계단·항등식·읽는 쪽·영점·선언 규칙 (설계 노트 8, 보드 2-24)
"""Tests of solver/liquid_join.py on the shipped h2o record (phase-2 design note 8; 2-24 registration-seam)."""
import copy
import hashlib
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from solver import liquid_join as lj
from solver import material_library as ml
from solver import material_registry as mr
from solver import material_view as mv
from solver import stepper as st

FILE = Path(mr.__file__).parent / "materials" / "h2o.yaml"
REC = yaml.safe_load(FILE.read_text(encoding="utf-8"))
KEYS = ("rho", "s", "c_p", "alpha", "dtdp")


def side_state(j, side, p, t):
    """One source's own state at (P, T) with its own shift, on whichever side of the edges the point is."""
    o, d = (j.low, j.high)[side].at(p, t), j.shift(p, t)[side]
    v0 = 1.0 / o["rho"]
    v, vt, c_p = v0 + d[1, 0], v0 * o["alpha"] + d[1, 1], o["c_p"] - t * d[0, 2]
    return dict(rho=1.0 / v, s=o["s"] + side * j.s0 - d[0, 1], c_p=c_p, alpha=vt / v, dtdp=vt * t / c_p)


class OneCurve(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.view = mv.RecordView(REC, 300.0)
        cls.ids = {ph.id: ph.library for ph in cls.view.phases if ph.id.startswith("water")}
        cls.j = cls.ids["water1"].join

    def steps(self, j):
        """The largest relative step over the four joins and the corner."""
        worst = 0.0
        for p, t in [(p, j.t) for p in np.linspace(1.0e8, j.p, 40)] + [(j.p, t) for t in np.linspace(j.t_cold, j.t, 40)]:
            a, b = side_state(j, 0, p, t), side_state(j, 1, p, t)
            worst = max(worst, *(abs(a[k] / b[k] - 1.0) for k in KEYS))
        for (p, t), (q, u) in [((p, j.t), (p, math.nextafter(j.t, math.inf))) for p in np.linspace(2.31e9, 4.4e9, 40)] \
                + [((j.p, t), (math.nextafter(j.p, math.inf), t)) for t in np.linspace(501.0, 1800.0, 40)]:
            a, b = j.at(p, t), j.at(q, u)
            worst = max(worst, *(abs(a[k] / b[k] - 1.0) for k in KEYS))
        return worst

    def test_no_step_at_the_four_joins(self):
        self.assertLess(self.steps(self.j), 1.0e-4)

    def test_controls_a_term_left_out_is_seen(self):
        """Without the corner's term, and with one edge only, a step shows."""
        real = lj.Join.shift

        def with_out(drop):
            def shift(j, p, t):
                with mock.patch.dict(j.__dict__, {"_fit": drop(*j._fit)}):
                    return real(j, p, t)
            return shift
        zero = lambda _x, _nu=0: np.zeros(3)                                                       # noqa: E731
        for drop in (lambda a, b, c, d: (a, b, c * 0.0, d), lambda a, b, c, d: (a, zero, c, [x * 0.0 for x in d])):
            with mock.patch.object(lj.Join, "shift", with_out(drop)):
                self.assertGreater(self.steps(self.j), 1.0e-3)

    def test_every_property_is_one_g_s(self):
        """ρ, s, c_P and α against differences of the shifted G taken here, outside the module."""
        j = self.j

        def g(p, t):
            side = 0 if p <= j.p and t <= j.t else 1
            return (j.low, j.high)[side].at(p, t)["g"] - side * j.s0 * t + j.shift(p, t)[side][0, 0]
        for p, t in ((1.0e9, 330.0), (2.0e9, 360.0), (1.5e9, 600.0), (3.0e9, 480.0), (6.0e9, 700.0)):
            o, dp, dt = j.at(p, t), 2.0e5, 0.02
            v, s = (g(p + dp, t) - g(p - dp, t)) / (2 * dp), -(g(p, t + dt) - g(p, t - dt)) / (2 * dt)
            self.assertLess(abs(v * o["rho"] - 1.0), 1.0e-6)
            self.assertLess(abs(s / o["s"] - 1.0), 1.0e-6)
            up, dn = j.at(p, t + dt), j.at(p, t - dt)
            self.assertLess(abs(t * (up["s"] - dn["s"]) / (2 * dt) / o["c_p"] - 1.0), 1.0e-6)
            self.assertLess(abs((1 / up["rho"] - 1 / dn["rho"]) / (2 * dt) * o["rho"] / o["alpha"] - 1.0), 1.0e-6)

    def test_the_choice_keeps_the_sources_g(self):
        for p, t, k in ((1.0e9, 330.0, "water1"), (3.0e9, 450.0, "water2")):
            raw, o = ml.SeaFreezePhase(k).at(p, t), self.j.at(p, t)
            self.assertEqual((o["g"], o["v_g"]), (raw["g"], 1.0 / raw["rho"]))

    def test_each_id_reads_the_one_surface(self):
        for p, t in ((2.25e9, 380.0), (3.0e9, 450.0), (1.0e9, 600.0)):
            a = [x.at(p, t) for x in self.ids.values()]
            self.assertEqual(a[0], a[1])
            self.assertEqual(a[0], a[2])

    def test_no_source_is_read_past_its_side(self):
        """The low source never above 500 K or 2.30 GPa; the high one inside the low box on the two edges only."""
        seen, real, grid = [], ml.SeaFreezePhase.at, ml.SeaFreezePhase.row

        def at(s, p, t):
            seen.append((s.submodel, p, t))
            return real(s, p, t)

        def row(s, ps, ts):
            seen.extend((s.submodel, p, t) for p in ps for t in ts)
            return grid(s, ps, ts)
        j = lj.Join("water1", "water2", self.j.p, self.j.t, 4.0, 12.0, self.j.t_cold, self.j.s0, ((3.0e6, 2.3e9, 20),), 12)
        with mock.patch.object(ml.SeaFreezePhase, "at", at), mock.patch.object(ml.SeaFreezePhase, "row", row):
            for p in (1.0e5, 1.0e9, 2.3e9, 2.4e9, 6.0e9):
                for t in (385.0, 500.0, 501.0, 900.0):
                    if not (t > 500.0 and p < 1.0e8):
                        j.at(p, t)
        low = [x for x in seen if x[0] == "water1"]
        self.assertTrue(low and all(p <= j.p and t <= j.t for _k, p, t in low))
        inside = [x for x in seen if x[0] == "water2" and x[1] <= j.p and x[2] <= j.t]
        self.assertTrue(inside and all(p == j.p or t == j.t for _k, p, t in inside))
        self.assertTrue(all(t >= j.t_cold for _k, p, t in inside if p == j.p))

    def test_a_grid_read_has_the_bits_of_single_reads(self):
        ps, ts = (1.0e8, 1.3e9, 2.3e9), (365.0, 430.0, 500.0)
        for k in ("water1", "water2"):
            lib = ml.SeaFreezePhase(k)
            got = lib.row(ps, ts)
            for i, p in enumerate(ps):
                for n, t in enumerate(ts):
                    one = lib.at(p, t)
                    self.assertEqual({q: float(v[i, n]) for q, v in got.items()}, {q: one[q] for q in got})
        with self.assertRaises(ml.LibraryOutOfRange):
            ml.SeaFreezePhase("water1").row((1.0e9,), (900.0,))

    def test_the_zero_is_the_shared_one(self):
        """s(water1) − s(water2) at 0.1 MPa is the declared zero at every T, and is not at 2.3 GPa."""
        a, b = ml.SeaFreezePhase("water1"), ml.SeaFreezePhase("water2")
        for t in (300.0, 355.0, 400.0, 500.0):
            self.assertLess(abs(a.at(1.0e5, t)["s"] - b.at(1.0e5, t)["s"] - self.j.s0), 5.0e-3)
        self.assertGreater(abs(a.at(2.3e9, 365.0)["s"] - b.at(2.3e9, 365.0)["s"]), 10.0)

    def test_the_surface_stays(self):
        for t in (280.0, 290.0, 300.0):
            raw, o = ml.SeaFreezePhase("water1").at(1.0e5, t), self.j.at(1.0e5, t)
            self.assertLess(abs(o["rho"] / raw["rho"] - 1.0), 2.0e-6)
            self.assertLess(abs(o["c_p"] / raw["c_p"] - 1.0), 2.5e-4)

    def fault(self):
        """The refusal over water2's fault, as the record has it."""
        return next(r["box"] for r in REC["refusals"] if "surface is broken" in r["reason"])

    def test_the_floor_of_the_hot_liquid(self):
        """Seam note 2, 9a: water2 answers up to its fault at 508.88 K, and above it from 0.1 GPa."""
        for p, t in ((3.0e6, 505.0), (1.0e8, 505.0), (9.0e7, 508.8), (1.0e8, 540.0)):
            self.assertFalse(isinstance(self.view.state(p, t), st.Stop), (p, t))
        for p, t in ((9.0e7, 508.9), (9.9e7, 600.0), (math.nextafter(1.0e8, 0.0), 540.0)):
            self.assertIn("508.88 K below 0.1 GPa", self.view.state(p, t).record.why)

    def off_iapws95(self, t_top):
        """The largest distance [%] of the joined liquid from the package's IAPWS-95 spline, 3-100 MPa x 500 K to t_top."""
        import numpy as np
        from seafreeze import seafreeze as sf
        x = np.empty(2, dtype=object)
        x[0], x[1] = np.linspace(3.0, 100.0, 34), np.linspace(500.001, t_top, 20)
        ref = sf.getProp(x, "water_IAPWS95")
        got = [[self.j.at(p * 1.0e6, float(t)) for t in x[1]] for p in x[0]]
        return [100.0 * np.abs(np.array([[o[k] for o in row] for row in got]) / getattr(ref, a) - 1.0).max()
                for k, a in (("rho", "rho"), ("c_p", "Cp"), ("alpha", "alpha"))]

    def test_the_strip_below_the_fault_against_iapws95(self):
        """9b, up to the record's own refusal; control: up to the source's next T knot it is far off."""
        for off, limit in zip(self.off_iapws95(self.fault()["t_min"]), (0.005, 0.4, 0.4)):
            self.assertLess(off, limit)
        self.assertGreater(self.off_iapws95(521.779)[0], 1.0)

    def test_the_500_k_join_below_0_1_gpa(self):
        """9c: one surface through 500 K from 3 MPa up, in value and in slope."""
        for i in range(40):
            p = 3.0e6 + i * (9.7e7 / 39)
            a, b = self.j.at(p, 500.0), self.j.at(p, math.nextafter(500.0, 600.0))
            for k in ("rho", "s"):
                self.assertLess(abs(b[k] / a[k] - 1.0), 1.0e-4)
            for f in (lambda o: o["rho"] * o["alpha"], lambda o: o["c_p"], lambda o: o["rho"] / o["k_t"], lambda o: o["alpha"] / o["rho"]):
                self.assertLess(abs(f(b) / f(a) - 1.0), 5.0e-3)

    def test_two_processes_build_one_table(self):
        mine = hashlib.sha256(json.dumps(self.j.edges).encode()).hexdigest()
        code = ("import hashlib, json, yaml\nfrom solver import liquid_join as lj\n"
                f"j = lj.from_record(yaml.safe_load(open({str(FILE)!r}, encoding='utf-8')))['water1'].join\n"
                "print(hashlib.sha256(json.dumps(j.edges).encode()).hexdigest())")
        out = subprocess.run([sys.executable, "-B", "-W", "ignore", "-c", code], capture_output=True, text=True, check=True,
                             cwd=Path(mr.__file__).parent.parent)
        self.assertEqual(out.stdout.split()[-1], mine)


class Declared(unittest.TestCase):
    def no(self, edit):
        rec = copy.deepcopy(REC)
        edit(rec)
        with self.assertRaises(mr._Stop) as e:
            mr._source_joins(rec, "h2o.yaml")
        return e.exception

    def test_the_shipped_entry_holds(self):
        mr._source_joins(REC, "h2o.yaml")

    def test_a_source_seam_stands_in_for_the_entry(self):
        """Design note 8, Data: two sources with no source_joins entry pass when note 5 declares their seam, and only then."""
        def seamed(r, *ids):
            r.pop("source_joins")
            r["source_seams"].extend({"between": list(x)} for x in ids)
        rec = copy.deepcopy(REC)
        seamed(rec, ("water1", "water2"), ("water1", "water2_hot"))
        mr._source_joins(rec, "h2o.yaml")
        self.no(lambda r: seamed(r, ("water1", "water2")))                  # the hot liquid's seam is not declared

    def test_what_is_refused(self):
        j = lambda r: r["source_joins"][0]                                                         # noqa: E731
        phase = lambda r, i: next(x for x in r["phases"] if x["id"] == i)                          # noqa: E731
        edits = {
            "no entry": lambda r: r.pop("source_joins"),
            "a liquid not named": lambda r: j(r)["between"].pop(),
            "high first": lambda r: j(r)["between"].reverse(),
            "windows apart": lambda r: phase(r, "water1")["window"].update(p_max=2.2e9),
            "high inside low": lambda r: phase(r, "water2_hot")["window"].update(t_min=499.0),
            "cold end past the corner": lambda r: j(r)["t_cold"].update(value=510.0),
            "power 2": lambda r: j(r)["power_p"].update(value=2.0),
            "nodes short of p": lambda r: j(r)["p_nodes"][-1].__setitem__(1, 2.2e9),
            "nodes apart": lambda r: j(r)["p_nodes"][1].__setitem__(0, 1.5e8)}
        for name, edit in edits.items():
            with self.subTest(name):
                self.no(edit)


if __name__ == "__main__":
    unittest.main()
