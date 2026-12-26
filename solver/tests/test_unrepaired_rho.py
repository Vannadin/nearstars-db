# 보드 2-59 시험 — 밀도 보정이 정해지지 않는 구간에서 보정 없는 밀도로 답하고 메모를 남기는지, 목록 밖은 이름 있는 거절인지, 그 밖의 읽기는 비트 그대로인지
"""Board 2-59 (registration ed. 3, 53af9856): KView where the density repair of a silicate table cannot decide."""
import math
import random
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

from solver import coexist, context, kview, material_assemblage as ma, material_notes, material_registry as mr
from solver import material_view as mv, solve as sv, stepper as st
from solver.tests import test_solver_lithosphere as tl

DMM = "silicate_slb_earth_dmm_wh2005"
RECORDS = ("silicate_slb_default_bse", DMM, "silicate_slb_mars_khan2022")
IN = (1.03e10, 454.0)                           # inside the region
SMALL_R = 318550.0                              # the default scan's lowest radius
OPT = context.Options(sensitivity_dt=0.0, silicate_records=True)
REG = None


def setUpModule():
    global REG
    REG = mr.load()


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


def view(rid=DMM, t_pot=420.0, make=kview.view):
    return make(mv.thaw_plain(REG.get(rid)), REG.tables[rid], t_pot)


def unlisted():
    return mock.patch.object(kview, "UNREPAIRED", {})


def body(t_pot):
    d = tl.dry(mass_earth=0.1, potential_temperature=t_pot, surface_temperature_k=290.0)
    d["lithosphere"] = {"source": "none"}
    d["layers"][1]["material"] = DMM
    return d


class TheRead(unittest.TestCase):
    def test_every_reader_answers_in_the_region(self):
        """A5: the base raises; KView answers with side_rho's density to the last bit."""
        with self.assertRaises(ma.TableStop) as e:
            view(make=ma.view).state(*IN)
        self.assertEqual(e.exception.check, "fall bridge")
        want = coexist.side_rho(view(), *IN, {})
        v = view()
        self.assertEqual(v.density(*IN), want)
        self.assertEqual(v.state(*IN)[0], want)
        self.assertGreater(v.dtdp(*IN), 0.0)
        self.assertEqual(v.phase_read(*IN), ma.PHASE_ID)
        self.assertFalse(v._in_bridge)
        k = v.fresh(1.01)
        self.assertEqual(k.density(*IN), 1.01 * want)

    def test_nothing_else_moves(self):
        """A4: 2000 seeded points per table, each after a read inside the region on the same view (the switch put back)."""
        rng = random.Random(259)
        for rid in RECORDS:
            a, b, n = view(rid, make=ma.view), view(rid), 0
            pts = [(math.exp(rng.uniform(math.log(1e5), math.log(1.3e11))), rng.uniform(250.0, 4000.0)) for _ in range(1970)]
            pts += [(rng.uniform(1.0e10, 1.06e10), rng.uniform(440.0, 470.0)) for _ in range(30)]
            for p, t in pts:
                if rid == DMM:
                    b.state(*IN)
                try:
                    want = a.state(p, t)
                except ma.TableStop:
                    continue
                n += 1
                self.assertEqual(repr(b.state(p, t)), repr(want), (rid, p, t))
            self.assertGreater(n, 1970, rid)

    def test_another_table_stop_still_raises(self):
        """A8."""
        with mock.patch.object(ma.AssemblageView, "_rho_fall", side_effect=ma.TableStop("planted", check="fall sets")):
            with self.assertRaisesRegex(ma.TableStop, "planted"):
                view().state(*IN)

    def test_the_substitute_is_defensible(self):
        """A6, the registration's §3 lines on the shipped table: no fall with P, and within 1e-4 of the repaired read at the
        nearest points where both answer; every raising point of the frame lies in the listed box."""
        base, v = view(make=ma.view), view()
        (p0, p1, t0, t1), = v._unrepaired_boxes()
        raised, worst = 0, 0.0
        for t in np.arange(450.4, 457.41, 0.2):
            prev = None
            for p in np.linspace(10.19e9, 10.39e9, 81):
                s = coexist.side_rho(v, p, t, {})
                if prev is not None:
                    self.assertGreaterEqual(s, prev, (p, t))
                prev = s
                try:
                    worst = max(worst, abs(base.density(p, t) / s - 1.0))
                except ma.TableStop:
                    raised += 1
                    self.assertTrue(p0 <= p <= p1 and t0 <= t <= t1, (p, t))
        self.assertGreater(raised, 1500)
        for p in np.linspace(10.21e9, 10.37e9, 5):
            for ok in (450.4, 457.4):
                bad = 454.0
                for _ in range(40):
                    m = 0.5 * (ok + bad)
                    try:
                        base.density(p, m)
                        ok = m
                    except ma.TableStop:
                        bad = m
                worst = max(worst, abs(base.density(p, ok) / coexist.side_rho(v, p, ok, {}) - 1.0))
        self.assertLessEqual(worst, 1e-4)
        self.assertGreater(worst, 1e-6)          # the edge was reached: the two reads do differ there


class ThePass(unittest.TestCase):
    def test_the_two_bodies_go_past_the_region(self):
        """A1: 421 K crosses the region on its path, 400 K only with a trial point; both raised in this pass."""
        for t_pot in (421.0, 400.0):
            with self.subTest(t_pot=t_pot), table_route():
                _b, _v, got = tl.one_pass(body(t_pot), SMALL_R, OPT)
                self.assertIsInstance(got, st.Stop)             # the radius is far too small, so the pass still ends
                self.assertGreater(got.state["P"], 1.1e10)

    def test_an_unlisted_region_is_a_named_refusal(self):
        """A7: the plain sentence first, and no false direction: 318.55 km is too small (0.1 Earth masses need about
        3000 km); from a pass at that size there is no direction. On the record's table: the shipped read has no
        such region (next test)."""
        with unlisted(), table_route():
            for r, side in ((SMALL_R, "low"), (3.0e6, None)):
                b, vs, got = tl.one_pass(body(421.0), r, OPT)
                rec = got.record.record                         # the stepper's Stop holds the view's
                self.assertEqual((got.kind, rec.refusal), ("refused", "input.material_out_of_data"))
                self.assertTrue(rec.why.startswith(kview.UNREPAIRED_WHY))
                ref = sv._to_refusal(got, "b", r, "R", "scan")
                self.assertEqual((ref.id, ref.evidence["material_id"]), ("solve.material_record", DMM))
                self.assertEqual(sv._trial_side(b, vs, r, got), side)

    def test_the_shipped_read_does_not_meet_the_region(self):
        """The record's light read passes 1.1e10 Pa with the list emptied: the table's overlap is not in its grid."""
        with unlisted():
            _b, vs, got = tl.one_pass(body(421.0), SMALL_R, OPT)
        self.assertEqual(type(vs["mantle"]).__name__, "ReadView")
        self.assertIsInstance(got, st.Stop)                 # the radius is far too small, so the pass still ends
        self.assertGreater(got.state["P"], 1.1e10)


class TheNote(unittest.TestCase):
    """A9: from the accepted path, by steps, on the T the density is read at."""

    @staticmethod
    def notes(nodes):
        """nodes: (P, T_ad, T local)."""
        path = [(1e23 * i, (3e6, p, t_ad, t), 0) for i, (p, t_ad, t) in enumerate(nodes)]
        v = view()
        lay = NS(id="mantle")
        out = material_notes.collect(NS(layers=[lay]), {"mantle": v}, NS(profiles={"mantle": path}))
        return [n for n in out if n.kind == "material_declared_note" and n.fields["text"] == kview.UNREPAIRED_NOTE]

    def test_a_step_across_without_a_node_inside(self):
        (n,) = self.notes([(1.00e10, 453.0, 453.0), (1.06e10, 455.0, 455.0)])
        self.assertEqual((n.fields["steps"], n.fields["layer"], n.fields["material"], n.fields["range"]), (1, "mantle", DMM, "in_data"))
        self.assertAlmostEqual(n.fields["p_min"], 1.020e10, delta=1.0)
        self.assertAlmostEqual(n.fields["p_max"], 1.038e10, delta=1.0)

    def test_steps_are_counted_and_the_span_is_the_paths(self):
        (n,) = self.notes([(1.00e10, 453.0, 453.0), (1.03e10, 454.0, 454.0), (1.035e10, 454.1, 454.1), (1.06e10, 455.0, 455.0), (1.1e10, 456.0, 456.0)])
        self.assertEqual(n.fields["steps"], 3)

    def test_a_path_beside_it_has_none(self):
        self.assertEqual(self.notes([(1.00e10, 430.0, 430.0), (1.06e10, 432.0, 432.0)]), [])
        self.assertEqual(self.notes([(1.05e10, 454.0, 454.0), (1.2e10, 456.0, 456.0)]), [])
        self.assertEqual(self.notes([(1.03e10, 449.0, 449.0), (1.2e10, 458.0, 458.0)]), [])   # past it in P before it is warm enough

    def test_a_lid_is_judged_by_its_local_temperature(self):
        (n,) = self.notes([(1.00e10, 1600.0, 453.0), (1.06e10, 1600.0, 455.0)])
        self.assertEqual(n.fields["steps"], 1)
        self.assertEqual(self.notes([(1.00e10, 453.0, 900.0), (1.06e10, 455.0, 1000.0)]), [])

    def test_the_roll_up_reads_it(self):
        self.assertIn("material_declared_note", {n.kind for n in material_notes.range_notes(
            self.notes([(1.00e10, 453.0, 453.0), (1.06e10, 455.0, 455.0)]))})


if __name__ == "__main__":
    unittest.main()
