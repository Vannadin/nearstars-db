# 2-44 시험: 물 기록의 밀도 바닥 — ρc 아래 물 상태는 어느 평가기로 읽어도 input.water_gas_density 로 거절, 바닥 없는 기록은 그대로
"""2-44 registration (frozen) with post-freeze note 1: acceptance lines (c) and 4b, and the restated negative controls.
Every read is a RecordView over solver/materials/h2o.yaml as committed (no registry load)."""
import copy
import math
import unittest
from pathlib import Path
from unittest import mock

import yaml

from solver import liquid_join as lj, material_library as ml, material_view as mv, stepper as st

FILE = Path(__file__).resolve().parent.parent / "materials" / "h2o.yaml"
REC = yaml.safe_load(FILE.read_text(encoding="utf-8"))
GAS = "input.water_gas_density"


def view(rec=REC):
    return mv.RecordView(rec, 300.0)


def refused(got):
    return isinstance(got, st.Stop) and got.record.refusal == GAS


def no_floor():
    rec = copy.deepcopy(REC)
    rec.pop("refuse_below_density")
    return rec


def top(v, t):
    """The water2_hot wedge's top at T: the P above 0.1 GPa where ρ = ρc, by bisection on the floorless view."""
    lo, hi = 1.0000001e8, 2.3e9
    for _ in range(60):
        m = 0.5 * (lo + hi)
        if v.density(m, t) < 322.0:
            lo = m
        else:
            hi = m
    return lo


class Floor(unittest.TestCase):
    def test_the_floor_is_the_records_rho_c(self):
        f = REC["refuse_below_density"]
        rc = next(p for p in REC["phases"] if p["id"] == "water95")["eos"]["evaluator"]["params"]["rho_c"]["value"]
        self.assertEqual((f["value"], f["refuses_as"]), (rc, GAS))

    def test_4b_water95_both_sides(self):
        v = view()
        self.assertFalse(isinstance(v.state(37.2285e6, 700.0), st.Stop))
        self.assertTrue(refused(v.state(36.4913e6, 700.0)))

    def test_c_water2_hot_both_sides_at_1273_k(self):
        pt = top(view(no_floor()), 1273.0)
        v = view()
        self.assertEqual(v._phase_at(0.95 * pt, 1273.0).id, "water2_hot")
        self.assertTrue(refused(v.state(0.95 * pt, 1273.0)))
        self.assertFalse(isinstance(v.state(1.05 * pt, 1273.0), st.Stop))

    def test_c_bypass_paths_density_dtdp_state(self):
        v = view()
        for f in (v.density, v.dtdp, v.state):
            self.assertTrue(refused(f(0.15e9, 1273.0)), f.__name__)
            self.assertFalse(isinstance(f(0.25e9, 1273.0), st.Stop), f.__name__)

    def test_c_planted_low_rho_on_each_library_class(self):
        for cls, (p, t) in ((lj.JoinedPhase, (1.0e8, 400.0)), (ml.SeaFreezePhase, (0.5e9, 250.0))):
            real = cls.at
            for rho, want in ((100.0, True), (400.0, False)):
                def at(self, p, t, _real=real, _rho=rho):
                    return {**_real(self, p, t), "rho": _rho}
                with mock.patch.object(cls, "at", at):
                    got = view().density(p, t)
                self.assertEqual(refused(got), want, (cls.__name__, rho, got))


class Controls(unittest.TestCase):
    def test_no_field_answers_where_the_floor_refuses(self):
        v = view(no_floor())
        for p, t in ((1e5, 700.0), (0.05e9, 800.0), (0.15e9, 1273.0), (36.4913e6, 700.0)):
            self.assertFalse(isinstance(v.state(p, t), st.Stop), (p, t))

    def test_no_field_reads_identically_where_the_floor_is_not_reached(self):
        a, b = view(), view(no_floor())
        for p, t in ((1e5, 300.0), (0.5e9, 400.0), (2.0e9, 1000.0), (0.25e9, 1273.0), (10e9, 900.0), (50e6, 600.0)):
            self.assertEqual(a.state(p, t), b.state(p, t), (p, t))

    def test_check_at_state_alone_would_miss_density_and_dtdp(self):
        """The old single-site reading: a floor checked only in state() leaves density() and dtdp() serving."""
        v = view(no_floor())
        self.assertLess(v.density(0.15e9, 1273.0), 322.0)
        self.assertFalse(isinstance(v.dtdp(0.15e9, 1273.0), st.Stop))


if __name__ == "__main__":
    unittest.main()
