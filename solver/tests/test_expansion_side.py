# 뜨거운 작은 천체의 철: 열압력이 전체 압력을 넘는 곳의 밀도 읽기 — 옛 엔진과 같음, 0 에서 안 끊김, 바닥 밑은 거절, 답에 알림 (보드 2-80)
"""Board 2-80, way A (artifacts pc/item3/hot-core/registration.frozen.md 13ff7f68): RecordView reads ρ on the cold
curve's expansion side where P − P_th ≤ 0. L1, L2, L6, L7 and one body of L3; each rule with a mutant that goes red."""
import functools
import os
import types
import unittest
from unittest import mock

from solver import context, material_notes as mn, material_view as mv, result, solve as sv, stepper as st
from solver.tests import test_material_view as tm, test_solver_lithosphere as tl
from solver.tests._mutants import variant

import eos  # noqa: E402  (engine/, put on the path by legacy_materials)

OPT = context.Options(sensitivity_dt=0.0, silicate_records=True)
P_MIN = -37.15e9


@functools.lru_cache(maxsize=1)
def record():
    return tm.fe_prem(False)


def view(p_stop=0.0):
    return mv.RecordView(record(), 1600.0, p_stop)          # the view reads its own copy of the record


def t_zero(v, p):
    """The T where the rest P − P_th is zero, by halving."""
    lo, hi = 1500.0, 4000.0
    for _ in range(80):
        mid = 0.5 * (lo + hi)
        if p - v._thermal_pressure(v.phases[0], mid, p) > 0.0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def small(t_pot):
    """0.0005 Earth masses, 2 % iron core, surface 100 K."""
    d = tl.ColdTop.rock(100.0, mass_earth=0.0005, potential_temperature=t_pot)
    d["layers"][0]["extent"]["mass_fraction"] = 0.02
    return tl.body(d)


def iron(t):
    """0.05 Earth masses of iron alone, its surface at the potential temperature."""
    d = tl.dry(mass_earth=0.05, potential_temperature=t, surface_temperature_k=t)
    d["layers"] = [{"id": "core", "role": "core", "material": "fe_prem"}]
    return tl.body(d)


def said(ans):
    return [n for n in ans.notes if n.kind == "material_declared_note" and n.fields["text"] == mv.EXPANSION_NOTE]


def todays_stop(self, ph, p, p_th, t):
    """1eb5ef70's refusal in the branch's place."""
    return st.Stop("refused", mv.RecordRefusal(self.material_id, p - p_th, t, "input.material_out_of_data",
                                               f"{ph.id}: thermal pressure exceeds the total (expansion side not "
                                               "built in phase 2)"))


def patched(name, fn):
    return mock.patch.object(mv.RecordView, name, fn)


class Read(unittest.TestCase):
    def check_l1(self):
        v, old = view(), eos.MATERIALS["fe_prem"].phases[0]
        ph = v.phases[0]
        self.assertEqual((ph.rho0, ph.k0), (old.rho0, old.k0))
        for i in range(20):
            rest = P_MIN * 0.999 * i / 19.0
            got = v._expanded_density(ph, 1.0e9 + rest, 1.0e9, 2000.0)
            self.assertLess(abs(got / old._density_tension((1.0e9 + rest) - 1.0e9, 2000.0) - 1.0), 1e-12)

    def test_l1_equals_the_old_engine(self):
        self.check_l1()
        rho_s, p_s = (v := view())._cold_minimum(v.phases[0])
        self.assertAlmostEqual(rho_s / v.phases[0].rho0, 0.6037, places=4)
        self.assertAlmostEqual(p_s / 1e9, -37.15, delta=0.01)

    def check_l2(self):
        """R-FLOOR-1: across zero ρ and dT/dP differ in proportion to the distance, and dT/dP by no more than twice
        its change over the next equal distance on one side."""
        v = view()
        for p in (0.55e9, 2.0e9, 5.0e9):
            t0, last = t_zero(v, p), None
            for h in (0.1, 1e-3, 1e-6):
                a, b, c = (v.state(p, t0 + k * h)[:2] for k in (-1.0, 1.0, 3.0))
                d = [abs(b[i] - a[i]) for i in (0, 1)]
                self.assertGreater(d[0], 0.0)
                self.assertLessEqual(d[1], 2.0 * abs(c[1] - b[1]) + 1e-9 * a[1])
                if last is not None:
                    for i, floor in ((0, 1e-9 * a[0]), (1, 1e-8 * a[1])):
                        self.assertLessEqual(d[i], 1.1 * last[1][i] * h / last[0] + floor)
                last = (h, d)

    def test_l2_no_step_at_zero(self):
        self.check_l2()

    def test_mutant_held_at_rho0(self):
        with patched("_expanded_density", lambda self, ph, p, p_th, t: ph.rho0):
            self.assertRaises(AssertionError, self.check_l1)
            self.assertRaises(AssertionError, self.check_l2)

    def check_floor(self):
        s = view().state(1.0e5, 4600.0)
        self.assertIsInstance(s, st.Stop)
        self.assertEqual(s.record.refusal, "input.material_out_of_data")
        for word in ("100000 Pa", "4600.000 K", "-3.85778e+10 Pa", "minimum -3.71449e+10 Pa"):
            self.assertIn(word, s.record.why)
        self.assertNotIsInstance(view().state(1.0e5, 4500.0), st.Stop)

    def test_l6_below_the_minimum_refuses(self):
        self.check_floor()

    def test_mutant_refusal_removed(self):
        fn = mv.RecordView._expanded_density
        with patched("_expanded_density", variant(fn)):
            self.check_floor()
        with patched("_expanded_density", variant(fn, "if rest < p_s:", "if False:")):
            self.assertRaises(AssertionError, self.check_floor)


def notes_of(nodes):
    """collect's expansion notes over planted accepted nodes (P, T) of an iron core."""
    path = [(0.0, (0.0, p, t, t, 0.0, 0.0), 0) for p, t in nodes]
    body = types.SimpleNamespace(layers=(types.SimpleNamespace(id="core"),))
    made = mn.collect(body, {"core": view()}, types.SimpleNamespace(profiles={"core": path}))
    return [n for n in made if n.fields.get("text") == mv.EXPANSION_NOTE]


class NoteOfTheNodes(unittest.TestCase):
    NODES = [(3.0e9, 1700.0), (0.6e9, 1800.0), (0.5e9, 2400.0), (0.55e9, 1900.0), (2.0e9, 1650.0)]

    def check_worst(self):
        (n,) = notes_of(self.NODES)
        self.assertEqual((n.fields["worst"]["p"], n.fields["worst"]["t"]), (0.5e9, 2400.0))
        self.assertLess(n.fields["worst"]["rest"], 0.0)
        self.assertLess(n.fields["worst"]["rho_over_rho0"], 1.0)
        self.assertEqual((n.fields["p_min"], n.fields["p_max"], n.fields["range"]), (0.5e9, 0.6e9, mv.DECLARED_EXTENSION))
        self.assertEqual(result.range_rollup((n,), {"core": "in_data"})["body"], "declared_extension")

    def check_none(self):
        """No accepted node reads there, so no note, also just above zero, where dT/dP's stencil can cross it."""
        v = view()
        self.assertEqual(notes_of([(3.0e9, 1700.0), (0.55e9, t_zero(v, 0.55e9) - 1e-6)]), [])

    def test_the_worst_node_is_named_and_sets_the_range(self):
        self.check_worst()

    def test_no_such_node_no_note(self):
        self.check_none()

    def test_a_node_below_p_stop_is_read_as_state_reads_it(self):
        v = view(3.0e9)
        self.assertIsNone(v.expansion_read(1.0e5, 1700.0))
        self.assertEqual(view().expansion_read(0.0, 1700.0)["p"], 1.0e5)

    def test_mutants(self):
        with mock.patch.object(mn, "_expansion", variant(mn._expansion)):
            self.check_worst()
        with mock.patch.object(mn, "_expansion", variant(mn._expansion, 'min(own, key=lambda x: x["rho_over_rho0"])', "own[0]")):
            self.assertRaises(AssertionError, self.check_worst)
        with mock.patch.object(mn, "_expansion", lambda *a: []):                 # no note at all: the range stays in_data
            self.assertRaises(ValueError, self.check_worst)
        self.assertEqual(result.range_rollup((), {"core": "in_data"})["body"], "in_data")
        with patched("expansion_read", variant(mv.RecordView.expansion_read, "if p_th and pe - p_th <= 0.0 else", "if p_th else")):
            self.assertRaises(AssertionError, self.check_none)


class IronBody(unittest.TestCase):
    def test_l6_iron_alone(self):
        hot, _ = sv.solve(iron(4600.0), OPT)
        self.assertIsInstance(hot, result.Refusal)
        self.assertIn("below its minimum", hot.text)
        ans, _ = sv.solve(iron(4000.0), OPT)
        self.assertIsInstance(ans, result.Answer, getattr(ans, "text", ""))
        self.assertEqual([n.fields["layer"] for n in said(ans)], ["core"])
        self.assertEqual(ans.range["body"], "declared_extension")


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS"), "two whole solves of a small rock, minutes each (NS_SLOW_TESTS)")
class SmallBody(unittest.TestCase):
    def test_l3_l7_1750_answers_and_off_refuses(self):
        with patched("_expanded_density", todays_stop):
            off, _ = sv.solve(small(1750.0), OPT)
        self.assertIsInstance(off, result.Refusal)
        self.assertEqual(off.id, "solve.material_record")
        self.assertIn("thermal pressure exceeds the total", off.text)
        ans, _ = sv.solve(small(1750.0), OPT)
        self.assertIsInstance(ans, result.Answer, getattr(ans, "text", ""))
        (n,) = said(ans)
        self.assertEqual((n.fields["layer"], ans.range["layers"]["core"]["level"], ans.range["body"]),
                         ("core", "declared_extension", "declared_extension"))


if __name__ == "__main__":
    unittest.main()
