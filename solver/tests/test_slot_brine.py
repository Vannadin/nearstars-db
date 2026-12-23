# 슬롯 시험 1: 선언만으로 넣은 NaCl LP 소금물 바다 천체를 sv.solve 로 풂 (솔버 0줄, 등록 pc/ea-kernel/slot-brine)
"""Slot test 1 (artifacts pc/ea-kernel/slot-brine/registration.frozen.md): a brine ocean by declaration only.

The record solver/tests/fixtures/brine_nacl_lp_test.yaml (§3) is loaded with the shipped records from a temporary copy of
solver/materials (§1, the load route) and the ocean body is solved by sv.solve. No double: every solve is the real one."""
import copy
import dataclasses
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from solver import material_library as ml
from solver import material_registry as mr
from solver import result
from solver import solve as sv
from solver.tests import test_surface_default as tsd

RECORD = yaml.safe_load((Path(__file__).parent / "fixtures" / "brine_nacl_lp_test.yaml").read_text(encoding="utf-8"))
ID, PHASE = "brine_nacl_lp_test", "brine_lp"
F, T_TOP, P_S = 2.0e-4, 280.0, 1.0e5
#: acceptance 3(b): 10× the worst measured trapezoid gap (7.39e-5, brine m 1; water1 control 1.25e-5), rounded
THICK_LINE = 1.0e-3


def getprop_rho(name, p, t, m=None):
    from seafreeze.seafreeze import getProp
    pt = np.empty((len(p),), dtype=object)
    for i in range(len(p)):
        pt[i] = (p[i] / 1e6, t[i]) if m is None else (p[i] / 1e6, t[i], m)
    return np.ravel(getProp(pt, name).rho).astype(float)


def record(m=1.0, sha=None):
    """§3's record at molality m: fixed.m and the formula check's expected ρ (getProp at 0.1 MPa, 300 K) both set."""
    r = copy.deepcopy(RECORD)
    lib = r["phases"][0]["eos"]["library"]
    lib["fixed"]["m"]["value"] = m
    if sha is not None:
        lib["sha256"] = sha
    r["formula_checks"][0]["expected"] = float(getprop_rho("NaClaq_LP", [1.0e5], [300.0], m)[0])
    return r


def registry(rec):
    """§1: the shipped records plus this one, from a temporary copy of solver/materials."""
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp, "materials")
        shutil.copytree(Path(mr.__file__).parent / "materials", d)
        Path(d, f"{rec['id']}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
        return mr.load(d)


def body(material=ID, f=F, t=T_TOP, p_s=P_S):
    b = tsd.wet(f, t, p_s=p_s)
    return dataclasses.replace(b, layers=tuple(dataclasses.replace(lay, material=material) if lay.role == "ocean"
                                               else lay for lay in b.layers))


def thickness(ans, name, m=None):
    """3(b): dr = dm / (4π r² ρ) by the trapezoid over the Answer's own ocean nodes, ρ from getProp; against r_top − r_bot."""
    oc = ans.profiles["ocean"]
    mm, r, p, t = (np.array(oc[c]) for c in ("m", "r", "P", "T"))
    g = 1.0 / (4.0 * math.pi * r ** 2 * getprop_rho(name, p, t, m))
    outside = float(np.sum(0.5 * (g[1:] + g[:-1]) * np.abs(np.diff(mm))))
    engine = abs(r[0] - r[-1])
    return engine, outside / engine - 1.0


class SlotBrine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.regs = {m: registry(record(m)) for m in (0.0, 1.0, 3.0)}
        cls.ans = {m: sv.solve(body(), registry=reg)[0] for m, reg in cls.regs.items()}

    def test_1b_the_shipped_registry_has_no_test_id(self):
        self.assertNotIn(ID, mr.load().records)
        self.assertIn(ID, self.regs[1.0].records)

    def test_2_the_body_answers(self):
        for m, got in self.ans.items():
            with self.subTest(m=m):
                self.assertIsInstance(got, result.Answer, getattr(got, "evidence", got))

    def test_3a_the_ocean_holds_its_declared_mass(self):
        """Guards that the declared layer is the one solved, at its size; it does not tell brine from water (3(b) does)."""
        for m, got in self.ans.items():
            oc = got.profiles["ocean"]
            with self.subTest(m=m):
                self.assertLess(abs(abs(oc["m"][0] - oc["m"][-1]) / (F * 5.972e24) - 1.0), 1e-9)

    def test_3b_the_ocean_is_the_brine(self):
        for m, got in self.ans.items():
            eng, gap = thickness(got, "NaClaq_LP", m)
            print(f"\n  [slot 3b] m {m}: engine thickness {eng:.3f} m, outside gap {gap:.3e}")
            with self.subTest(m=m):
                self.assertLess(abs(gap), THICK_LINE)
        water = sv.solve(body("h2o"), registry=mr.load())[0]
        eng, gap = thickness(water, "water1")
        print(f"  [slot 3b] control h2o (water1): engine thickness {eng:.3f} m, gap {gap:.3e}")
        self.assertLess(abs(gap), THICK_LINE)

    def test_3b_plants_fail(self):
        for name, m in (("water1", None), ("NaClaq_LP", 3.0)):
            _eng, gap = thickness(self.ans[1.0], name, m)
            print(f"\n  [slot 3b plant] {name} m {m} on the m 1 Answer: gap {gap:.3e}")
            with self.subTest(name):
                self.assertGreater(abs(gap), THICK_LINE)

    def test_4i_reverted_reader_fails_at_view_naming_m(self):
        """B1 (55): with the reader reverted (2-45's mock) the record fails naming 'm'. Measured here first:
        the registry loads it (the reader is not called at load) and the view build inside sv.solve raises ValueError
        naming the axis, as 2-45's control does at RecordView; it is not a Refusal (results note, B1)."""
        with mock.patch.object(ml, "phase", lambda lib: ml.SeaFreezePhase(lib["submodel"])):
            reg = registry(record(1.0))
            with self.assertRaises(ValueError) as e:
                sv.solve(body(), registry=reg)
        self.assertIn("'m'", str(e.exception))
        self.assertIn(ID, reg.records)

    def test_4_ii_to_iv_refusals_pinned(self):
        reg = self.regs[1.0]
        cases = {"(ii) ocean to 1 GPa": (body(f=0.01), "past p_max", "wall"),
                 "(iii) T 240 K": (body(t=240.0), "past t_min", "scan"),
                 "(iv) p_s undeclared (today's behaviour, on purpose)": (body(p_s=None), "past p_min", "gap")}
        for name, (b, why, kind) in cases.items():
            got = sv.solve(b, registry=reg)[0]
            ev = getattr(got, "evidence", {})
            with self.subTest(name):
                self.assertEqual(getattr(got, "id", None), "solve.material_record")
                self.assertEqual((ev.get("material_id"), ev.get("refusal"), ev.get("why"), ev.get("pass_kind")),
                                 (ID, "input.material_out_of_data", f"{PHASE}: {why}", kind))

    def test_4v_tree_pin_both_sides(self):
        reg = registry(record(1.0, sha="f" * 64))
        self.assertEqual(reg.unavailable[ID].id, "material.library_pin")
        got = sv.solve(body(), registry=reg)[0]
        self.assertEqual(got.id, "input.material_record_unavailable")
        self.assertEqual(got.evidence["load_stop"], "material.library_pin")
        self.assertIn(ID, self.regs[1.0].records)            # the pinned sha loads


if __name__ == "__main__":
    unittest.main()
