# 4800 K 보다 뜨거운 깊은 암석: 204 GPa 위에서 넘겨받는 표의 마지막 두 온도 줄을 곧게 이어 읽음 — 식, 천장, 거절 세 가지, 알림, 변형 시험 (보드 2-58)
"""Board 2-58, way B (artifacts pc/item3/hot-rock/registration.frozen.md): L4 to L7, and one body of L1 and one of L2's kind in the
slow tier. The light read's hand-over-only branch above the hand-over's last T row; each rule with a mutant that goes red."""
import functools
import os
import types
import unittest
from unittest import mock

from solver import context, material_notes as mn, material_view as mv, read_view as rv, solve as sv, stepper as st
from solver.tests import test_solver_lithosphere as tl
from solver.tests._mutants import variant

OPT = context.Options(sensitivity_dt=0.0, silicate_records=True)
RECORDS = ("default_bse", "earth_dmm_wh2005", "mars_khan2022")
#: L4's states, off the hand-over's nodes, Pa and K
PRESSURES, TEMPS = (205e9, 333e9, 777e9, 1508e9, 3400e9), (4800.5, 5123.0, 6600.0, 8332.0, 9500.0)


def body(m, t, core, rec="default_bse"):
    d = tl.dry(mass_earth=m, potential_temperature=float(t))
    d["layers"][0]["extent"]["mass_fraction"] = core
    d["layers"][1]["material"] = f"silicate_slb_{rec}"
    return tl.body(d)


@functools.lru_cache(maxsize=None)
def view(rec="default_bse"):
    b = body(3.0, 1800.0, 0.02, rec)
    return sv._views(b, 9.2e6, sv.registry_for(b, OPT), True)["mantle"]


def by_hand(ho, f, p, t):
    """The rule of the registration's section 1 from the hand-over's own reads at 4750 and 4800 K."""
    k = {"dtdp": 0, "c_p": 1}[f]
    a, b = ho.thermal(p, 4750.0)[0][k], ho.thermal(p, 4800.0)[0][k]
    return b + (t - 4800.0) / 50.0 * (b - a)


def off_rule():
    """The states of L4 where the read is not the rule."""
    bad = []
    for rec in RECORDS:
        v = view(rec)
        for p in PRESSURES:
            for t in TEMPS:
                d = v._props(p, t)
                if isinstance(d, st.Stop) or d["grade"] != "handover_carried_t" or d["rho"] != v.handover.rho(p) or any(
                        abs(d[f] / by_hand(v.handover, f, p, t) - 1.0) > 1e-12 for f in ("dtdp", "c_p")):
                    bad.append((rec, p, t))
    return bad


def ends(v):
    """L5: what a solve reads (`props`) at the three walls, for a temperature that is no number, just at the ceiling, just below 204 GPa, and where the rock is liquid."""
    def said(p, t):
        d = v.props(p, t)
        return (d.record.refusal, d.record.why) if isinstance(d, st.Stop) else d["grade"]
    return {"strip": said(150e9, 4900.0), "strip_end": said(203.9e9, 4900.0), "ceiling": said(600e9, 9500.0), "above": said(600e9, 9501.0),
            "nan": said(600e9, float("nan")), "liquid": said(300e9, 9501.0), "deep": said(3500e9, 5000.0)}


def bad_ends(v):
    got = ends(v)
    want = {"strip": ("input.material_above_solid_window", "last T node 4800 K"), "strip_end": ("input.material_above_solid_window", "last T node 4800 K"),
            "above": ("input.material_out_of_data", "stand-in's ceiling 9500 K"),
            "nan": ("input.material_out_of_data", "stand-in's ceiling 9500 K"),
            "deep": ("input.material_out_of_data", "last thermal node / window")}
    bad = [k for k, (r, w) in want.items() if isinstance(got[k], str) or got[k][0] != r or w not in got[k][1]]
    return bad + [k for k, g in (("ceiling", "handover_carried_t"), ("liquid", "liquid")) if got[k] != g]


def path(*nodes):
    return [(0.0, (1.0, p, t, t), None) for p, t in nodes]


class Rule(unittest.TestCase):
    def test_the_line_through_the_last_two_rows(self):
        self.assertEqual(off_rule(), [])

    def test_the_edge_itself_is_todays_read(self):
        for rec in RECORDS:
            v = view(rec)
            for p in PRESSURES:
                d, up = v._props(p, 4800.0), v._props(p, 4800.0 + 1e-9)
                self.assertEqual((d["dtdp"], d["c_p"], d["grade"]), (*v.handover.thermal(p, 4800.0)[0][:2], "handover"))
                self.assertLess(abs(up["dtdp"] / d["dtdp"] - 1.0), 1e-12)

    def test_mutants(self):
        same = variant(rv.ReadView._carried)
        steep = variant(rv.ReadView._carried, "w = (t - t1) / (t1 - t0)", "w = 1.2 * (t - t1) / (t1 - t0)")
        open_ = variant(rv.ReadView._carried, "if not t <= CARRY_T_TOP:", "if False:")
        with mock.patch.object(rv.ReadView, "_carried", same):
            self.assertEqual((off_rule(), bad_ends(view())), ([], []))
        with mock.patch.object(rv.ReadView, "_carried", steep):
            self.assertEqual(len(off_rule()), len(RECORDS) * len(PRESSURES) * len(TEMPS))
        with mock.patch.object(rv.ReadView, "_carried", open_):
            self.assertEqual(bad_ends(view()), ["above", "nan"])
        loose = variant(rv.ReadView._carried, "if not t <= CARRY_T_TOP:", "if t > CARRY_T_TOP:")
        with mock.patch.object(rv.ReadView, "_carried", loose):
            self.assertEqual(bad_ends(view()), ["nan"], "a temperature that is no number passes a bare >")
        low = variant(rv.ReadView._props, "if self.handover is not None and p >= 1.5 * self.p_dataset:",
                      "if self.handover is not None and p >= self.p_dataset:")
        with mock.patch.object(rv.ReadView, "_props", low):
            self.assertEqual(bad_ends(view()), ["strip", "strip_end"])


class Walls(unittest.TestCase):
    def test_three_refusals_with_three_texts(self):
        self.assertEqual(bad_ends(view()), [])

    def test_the_ceiling_is_the_first_step_above_the_liquidus(self):
        v = view()
        self.assertEqual(v.melt_phi(499.9e9, rv.CARRY_T_TOP)[0], 1.0, "liquid at the ceiling where the curve ends")
        self.assertLess(v.melt_phi(499.9e9, rv.CARRY_T_TOP - 50.0)[0], 1.0, "and not one step lower")


class Note(unittest.TestCase):
    HOT = path((100e9, 3900.0), (210e9, 4790.0), (400e9, 5500.0), (900e9, 7000.0), (800e9, 7100.0), (300e9, 8500.0))     # the last is wholly liquid

    def notes(self, nodes, fn=None):
        return (fn or mn._carried)(types.SimpleNamespace(id="mantle"), view(), nodes)

    def test_one_note_with_the_hottest_node(self):
        got = self.notes(self.HOT)
        self.assertEqual(len(got), 1)
        f = got[0].fields
        self.assertEqual((got[0].kind, f["worst"], f["range"], f["material"], f["p_min"], f["p_max"]),
                         ("material_declared_note", {"p": 800e9, "t": 7100.0, "above_k": 2300.0}, mv.DECLARED_EXTENSION,
                          "silicate_prem_zeng2016", 400e9, 900e9))

    def test_none_where_nothing_was_carried(self):
        self.assertEqual(self.notes(path((300e9, 8500.0))), [], "liquid alone: the solid was not read")
        self.assertEqual(self.notes(path((100e9, 3900.0), (210e9, 4800.0), (150e9, 4900.0))), [])
        self.assertEqual(mn._carried(types.SimpleNamespace(id="core"), object(), self.HOT), [], "a view that has no such read")

    def test_the_reads_are_counted_apart(self):
        v = view()
        with mock.patch.object(v, "grades", {}):
            v._props(300e9, 4000.0), v._props(300e9, 6000.0), v._props(300e9, 9999.0)
            self.assertEqual(v.grades, {"handover": 1, "handover_carried_t": 1})


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS") == "1", "whole solves, about 30 s each")
class Bodies(unittest.TestCase):
    def solve(self, m, t, core):
        a = sv.solve(body(m, t, core), OPT)
        return a[0] if isinstance(a, tuple) else a

    def said(self, a):
        return [n for n in a.notes if n.kind == "material_declared_note" and n.fields["text"] == rv.CARRY_NOTE]

    def test_a_body_that_was_refused_answers_and_says_so(self):
        a = self.solve(10.0, 2200.0, 0.325)
        self.assertTrue(hasattr(a, "quantities"), str(a)[:300])
        got = self.said(a)
        self.assertEqual(len(got), 1)
        worst, pr = got[0].fields["worst"], a.profiles["mantle"]
        hot = max((t, p) for p, t in zip(pr["P"], pr["T"]) if p >= 204e9 and view().melt_phi(p, t)[0] < 1.0)
        self.assertEqual((worst["t"], worst["p"]), hot)
        with mock.patch.object(mn, "_carried", lambda *a_: []):
            self.assertEqual(self.said(self.solve(10.0, 2200.0, 0.325)), [], "red without the collector")

    def test_a_body_below_the_edge_carries_no_note(self):
        a = self.solve(3.0, 2200.0, 0.65)
        self.assertTrue(hasattr(a, "quantities"), str(a)[:300])
        self.assertEqual(self.said(a), [])
        self.assertNotIn("handover_carried_t", next(n for n in a.notes if n.kind == "read_counts").fields["grades"])


if __name__ == "__main__":
    unittest.main()
