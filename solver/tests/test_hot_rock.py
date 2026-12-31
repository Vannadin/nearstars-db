# 136 GPa 위 암석이 Sakai 2016 기록으로 읽히는지: 아래 암석과 섞이는 구간, 거절 세 가지, 204 GPa 바로 아래 띠, 알림 두 가지, 변형 시험 (보드 2-99; 2-58 의 직선은 없어짐)
"""Board 2-99 (artifacts pc/item3/above-136/scaled/registration.frozen.md, with post-freeze note 1): A4, A4b, A4c and A9 on the light
read's view, each rule with a mutant that goes red, and three bodies in the slow tier. The record itself is test_deep_rock's."""
import functools
import os
import types
import unittest
from unittest import mock

from solver import context, deep_rock as dr, material_notes as mn, material_view as mv, read_view as rv, solve as sv, stepper as st
from solver.tests import test_solver_lithosphere as tl
from solver.tests._mutants import variant

OPT = context.Options(sensitivity_dt=0.0, silicate_records=True)
RECORDS = ("default_bse", "earth_dmm_wh2005", "mars_khan2022")
ROWS = [200.0 + 50 * i for i in range(93)]                      # 200 to 4800 K
FIRST = "Rock above 136 GPa: "
PAST = "Read past the range of its source (1200 GPa, 5000 K): "


def body(m, t, core, rec="default_bse"):
    d = tl.dry(mass_earth=m, potential_temperature=float(t))
    d["layers"][0]["extent"]["mass_fraction"] = core
    d["layers"][1]["material"] = f"silicate_slb_{rec}"
    return tl.body(d)


@functools.lru_cache(maxsize=None)
def view(rec="default_bse"):
    b = body(3.0, 1800.0, 0.02, rec)
    return sv._views(b, 9.2e6, sv.registry_for(b, OPT), True)["mantle"]


def off_join(rec):
    """A4: the rows on which the density does not rise from 136 GPa through the mixed zone to the record alone."""
    v, bad = view(rec), []
    ps = [136e9 + 1e9 * i for i in range(68)] + [203.29e9, 203.3e9, 203.6e9, 203.99e9, 204e9, 205e9, 210e9]
    for t in ROWS:
        got = [v._props(p, t) for p in ps]
        if any(isinstance(d, st.Stop) for d in got) or not all(a["rho"] < b["rho"] for a, b in zip(got, got[1:])):
            bad.append(t)
    return bad


def off_strip(rec):
    """A4c: the states between the light read's last pressure and 204 GPa where the mix is not the new record alone."""
    v, bad = view(rec), []
    for t in ROWS:
        for p in (203.2954e9, 203.6e9, 203.999e9):
            d, alone = v._props(p, t), v.handover.at(p, t)[0]
            if isinstance(d, st.Stop) or abs(d["rho"] / alone[0] - 1) > 2e-6 or abs(d["dtdp"] / alone[1] - 1) > 2e-4:
                bad.append((p, t))
    return bad


def ends(v):
    """A4b: what a solve reads (`props`) on both sides of each limit, at a temperature that is no number, and where the rock is liquid."""
    def said(p, t):
        d = v.props(p, t)
        if not isinstance(d, st.Stop):
            return d["grade"]
        return (d.record["kind"], d.record["why"]) if d.kind == "read_refusal" else (d.record.refusal, d.record.why)
    return {"zone_in": said(170e9, 4800.0), "zone": said(170e9, 4801.0), "strip": said(203.9e9, 4900.0),
            "top_in": said(600e9, 9500.0), "top": said(600e9, 9501.0), "nan": said(600e9, float("nan")), "liquid": said(300e9, 9501.0),
            "deep_in": said(3456e9, 4000.0), "deep": said(3457e9, 4000.0)}


def bad_ends(v):
    got = ends(v)
    want = {"zone": ("extent", "outside the grid"), "strip": ("extent", "outside the grid"),
            "top": ("input.material_out_of_data", "9501 K is outside its rows, 200 to 9500 K"),
            "nan": ("input.material_out_of_data", "nan K is outside its rows"),
            "deep": ("input.material_out_of_data", "3457 GPa is outside its table, 136 to 3456.28 GPa")}
    bad = [k for k, (r, w) in want.items() if isinstance(got[k], str) or got[k][0] != r or w not in got[k][1]]
    served = {"zone_in": ("field", "band", "frozen"), "top_in": ("handover",), "deep_in": ("handover",), "liquid": ("liquid",)}
    return bad + [k for k, g in served.items() if got[k] not in g]


def path(*nodes):
    return [(0.0, (1.0, p, t, t), None) for p, t in nodes]


class Join(unittest.TestCase):
    def test_density_rises_through_the_mixed_zone(self):
        for rec in RECORDS:
            self.assertEqual(off_join(rec), [], rec)

    def test_the_strip_below_204_is_the_new_record(self):
        for rec in RECORDS:
            self.assertEqual(off_strip(rec), [], rec)

    def test_the_mix_is_the_two_sides_by_the_old_weights(self):
        from solver import material_assemblage as ma
        v = view()
        for p, t in ((150e9, 1500.0), (170e9, 3210.0), (195e9, 4700.0)):
            low, up, d = v.read.state(p, t), v.handover.at(p, t)[0], v._props(p, t)
            w = ma._smoothstep((p - 136e9) / 68e9)
            self.assertEqual(d["taper_w"], w)
            for f, want in (("rho", 1 / ((1 - w) / low["rho"] + w / up[0])), ("dtdp", (1 - w) * low["dtdp"] + w * up[1]),
                            ("c_p", (1 - w) * low["c_p"] + w * up[2])):
                self.assertLess(abs(d[f] / want - 1), 1e-14, (f, p, t))

    def test_the_zone_label_in_the_strip_is_the_reads_field(self):
        """The report's label (phase_zones) between the read's last node and 204 GPa is the field at that node, as below it."""
        from solver import phase_zones as pz
        v = view()
        ask = lambda read, p: read(v, v.material_id, p, 3000.0)
        self.assertEqual([ask(pz._read, p) for p in (203.2e9, 203.6e9)], ["ppv+fp+capv"] * 2)
        self.assertEqual(ask(pz._read, 204e9), "handover:silicate_ppv_sakai2016")
        self.assertEqual(ask(variant(pz._read), 203.6e9), "ppv+fp+capv")
        self.assertEqual(ask(variant(pz._read, "view.read_p(p)", "p"), 203.6e9), "stop:read_refusal:extent")

    def test_mutants(self):
        same = variant(rv.ReadView._props)
        with mock.patch.object(rv.ReadView, "_props", same):
            self.assertEqual((off_strip("default_bse"), bad_ends(view())), ([], []))
        back = variant(rv.ReadView._props, "q = self.read_p(p)", "q = p", more=[
            (" and not (self.handover is not None and p > self.p_dataset):", ":")])
        with mock.patch.object(rv.ReadView, "_props", back):
            self.assertGreater(len(off_strip("default_bse")), 100, "the older record is mixed in again through the table")
        low = variant(rv.ReadView._props, "if self.handover is not None and p >= 1.5 * self.p_dataset:",
                      "if self.handover is not None and p >= self.p_dataset:")
        with mock.patch.object(rv.ReadView, "_props", low):
            self.assertEqual(bad_ends(view()), ["zone", "strip", "zone_in"])
        open_ = variant(dr.DeepRock.at, "if not self.ts[0] <= t <= self.ts[-1]:", "if t < self.ts[0] or t > self.ts[-1]:")
        with mock.patch.object(dr.DeepRock, "at", open_):
            self.assertEqual(bad_ends(view()), ["nan"], "a temperature that is no number passes two bare comparisons")


class Walls(unittest.TestCase):
    def test_the_limits_from_both_sides(self):
        for rec in RECORDS:
            self.assertEqual(bad_ends(view(rec)), [], rec)

    def test_the_last_row_is_the_first_step_above_the_liquidus(self):
        v = view()
        self.assertEqual(v.melt_phi(499.9e9, v.handover.ts[-1])[0], 1.0, "liquid at the last row where the curve ends")
        self.assertLess(v.melt_phi(499.9e9, v.handover.ts[-1] - 50.0)[0], 1.0, "and not one step lower")

    def test_reads_are_counted(self):
        v = view()
        with mock.patch.object(v, "grades", {}):
            v._props(300e9, 4000.0), v._props(300e9, 6000.0), v._props(300e9, 9999.0)
            self.assertEqual(v.grades, {"handover": 2})


class Note(unittest.TestCase):
    HOT = path((100e9, 3900.0), (210e9, 4790.0), (400e9, 5500.0), (900e9, 7000.0), (800e9, 7100.0), (1300e9, 4900.0), (300e9, 8500.0))     # the last is liquid

    def notes(self, nodes, rec="default_bse"):
        got = mn._deep_rock(types.SimpleNamespace(id="mantle"), view(rec), nodes)
        self.assertTrue(all((n.kind, n.fields["material"], n.fields["layer"]) == ("material_declared_note", "silicate_ppv_sakai2016", "mantle") for n in got))
        return [n.fields for n in got]

    def test_both_with_the_node_furthest_outside(self):
        a, b = self.notes(self.HOT)
        self.assertTrue(a["text"].startswith(FIRST) and "multiplied by 1.0372 " in a["text"], a["text"])
        self.assertEqual((a["p_min"], a["p_max"], a["range"]), (210e9, 1300e9, mv.DECLARED_EXTENSION))
        self.assertTrue(b["text"].startswith(PAST), b["text"])
        self.assertEqual((b["p_min"], b["p_max"], b["range"], b["worst"]), (400e9, 1300e9, mv.DECLARED_EXTENSION, {"p": 800e9, "t": 7100.0}))

    def test_the_factor_is_the_bodys_own(self):
        self.assertIn("multiplied by 1.0618 ", self.notes(path((210e9, 3000.0)), "mars_khan2022")[0]["text"])

    def test_the_level(self):
        level = lambda *nodes: [f["range"] for f in self.notes(path(*nodes))]
        self.assertEqual(level((210e9, 3000.0), (400e9, 4000.0)), [mv.IN_DATA])
        self.assertEqual(level((150e9, 3000.0), (400e9, 4000.0)), [mv.DECLARED_EXTENSION], "mixed with the rock table")

    def test_none_where_it_is_not_read(self):
        self.assertEqual(self.notes(path((300e9, 8500.0))), [], "liquid alone: the solid was not read")
        self.assertEqual(self.notes(path((100e9, 3900.0), (136e9, 3000.0))), [])
        self.assertEqual(mn._deep_rock(types.SimpleNamespace(id="core"), object(), self.HOT), [], "a view that has no such read")


@unittest.skipUnless(os.environ.get("NS_SLOW_TESTS") == "1", "whole solves, about 30 s each")
class Bodies(unittest.TestCase):
    def solve(self, m, t, core, rec="default_bse"):
        a = sv.solve(body(m, t, core, rec), OPT)
        a = a[0] if isinstance(a, tuple) else a
        self.assertTrue(hasattr(a, "quantities"), str(a)[:300])
        self.assertEqual([x for x in next(n for n in a.notes if n.kind == "read_counts").fields.get("fallback_intervals", ()) if x[1] > 136e9], [])
        return a

    def said(self, a):
        return [n.fields for n in a.notes if n.kind == "material_declared_note" and n.fields["material"] == "silicate_ppv_sakai2016"]

    def test_a_hot_body_says_both(self):
        a = self.solve(10.0, 2200.0, 0.325)
        first, past = self.said(a)
        pr = a.profiles["mantle"]
        out = max((max(p / 1.2e12, t / 5000.0), p, t) for p, t in zip(pr["P"], pr["T"]) if view().melt_phi(p, t)[0] < 1.0)
        self.assertTrue(first["text"].startswith(FIRST) and past["text"].startswith(PAST))
        self.assertEqual((past["worst"]["p"], past["worst"]["t"]), out[1:])
        with mock.patch.object(mn, "_deep_rock", lambda *a_: []):
            self.assertEqual(self.said(self.solve(10.0, 2200.0, 0.325)), [], "red without the collector")

    def test_a_body_on_marss_record(self):
        a = self.solve(3.0, 2200.0, 0.02, "mars_khan2022")
        self.assertIn("multiplied by 1.0618 ", self.said(a)[0]["text"])
        radius = next(q.point for q in a.quantities if q.key == "radius")
        self.assertLess(abs(radius / 9294593.529600672 - 1.0), 1e-6)

    def test_a_body_that_stays_below_says_nothing(self):
        self.assertEqual(self.said(self.solve(1.0, 1600.0, 0.325)), [])


if __name__ == "__main__":
    unittest.main()
