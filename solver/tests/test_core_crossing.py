# 핵 상태 알림: 옛 core_state 와 같은 판정·같은 내핵 경계, 선언이 없으면 고체라 하지 않음, 거절되는 경우들, 답의 값은 안 바뀜 (핵 ICB 1안)
"""Core ICB option 1 (artifacts pc/core-icb/registration.md bbe05dce, with note 1): the note on the core's state.
A1 on one solved body, A2 port fidelity against engine/core_state.py, A3 a lower bound never says solid, A4 the cases
without a number, each rule with a mutant that goes red."""
import dataclasses
import functools
import types
import unittest
from unittest import mock

from solver import context, core_crossing as cc, result, solve as sv
from solver.tests import test_solver_lithosphere as tl
from solver.tests._mutants import variant

import core_state  # noqa: E402  (engine/, put on the path by legacy_materials)
import eos  # noqa: E402

GPA = 1e9
KIND = "core_state"
EARTH = (135.003671, 357.276380, 2684.2, 3398.5)        # today's answer: P at the CMB and the centre, GPa; T solved there, K
MARS = (20.75, 39.38, 1870.9, 2050.0)
PANDORA = (60.0, 160.0, 2400.0, 2900.0)                  # an undecided lower bound
HOT = (60.0, 160.0, 6000.0, 7000.0)                      # a lower bound above melting


def new(case, t=None, name="fe_prem"):
    p_b, p_c, t_b, t_c = case
    return cc.iron(name, p_b * GPA, p_c * GPA, t, t_b, t_c)


def old(case, t=None, name="fe_prem"):
    p_b, p_c, t_b, t_c = case
    return core_state.solve(core_pressure=p_c, cmb_pressure=p_b, core_temperature=t_c, cmb_temperature=t_b,
                            core_material=name, core_cmb_temperature=t).values


def fake(material="fe_prem", system=None, comp=None, t_cmb=None, closure=("R", None, None), role="core"):
    core = types.SimpleNamespace(id="core", role=role, material=material, system=system, composition=comp)
    return types.SimpleNamespace(layers=(core,), declarations={} if t_cmb is None else {"core_cmb_temperature": t_cmb},
                                 closure=types.SimpleNamespace(kind=closure[0], layer=closure[1], name=closure[2]))


def said(case, x=6.4e6, temps=True, **k):
    """The Note on planted quantities and a planted path: r² falls linearly with P."""
    p_b, p_c, t_b, t_c = case
    q = [("core_pressure", p_c * GPA), ("cmb_pressure", p_b * GPA)] + (
        [("cmb_temperature", t_b), ("core_temperature", t_c)] if temps else [])
    quantities = [types.SimpleNamespace(key=a, point=b) for a, b in q]
    path = [(0.0, (3.4e6 * (1.0 - i / 40) ** 0.5, (p_b + (p_c - p_b) * i / 40) * GPA, 0.0, 0.0), None) for i in range(40)]
    return cc.note(fake(**k), quantities, {"core": path}, x)


class Port(unittest.TestCase):
    CASES = [(EARTH, t) for t in (3000.0, 3300.0, 3470.0, 3700.0, 3760.0, 3770.0, 4050.0, None)] + [
        (PANDORA, None), (HOT, None), (PANDORA, 2000.0), (PANDORA, 3000.0), (PANDORA, 5000.0),
        ((300.0, 700.0, 4000.0, 5000.0), 6000.0), ((300.0, 340.0, 4000.0, 5000.0), 5200.0)]

    def check(self):
        words = set()
        for name in ("fe_prem", "fe_eps"):
            for case, t in self.CASES:
                a, b = new(case, t, name), old(case, t, name)
                self.assertEqual(a["verdict"], b["conductor_phase"], (name, case, t))
                for x, y in (("margin_centre", "center_margin"), ("margin_cmb", "cmb_margin")):
                    self.assertAlmostEqual(a[x], b[y], delta=1e-9 * abs(b["center_melt_temperature"]))
                self.assertEqual("p_icb" in a, b["icb_pressure"] > 0.0)
                if "p_icb" in a:
                    self.assertAlmostEqual(a["p_icb"] / (b["icb_pressure"] * GPA), 1.0, delta=1e-9)
                self.assertEqual(cc.splice(case[1] * GPA), b["melt_splice_disagreement"])
                words.add(a["verdict"])
        self.assertEqual(words, {cc.LIQUID, cc.SOLID, cc.SOLID_INNER, cc.UNDECIDED})

    def test_a2_iron(self):
        self.check()

    def test_a2_mutants(self):
        with mock.patch.object(cc, "iron", variant(cc.iron)):
            self.check()
        one = dataclasses.replace(eos.MATERIALS["fe_prem"], phases=tuple(
            dataclasses.replace(p, melt_scale=1.0) for p in eos.MATERIALS["fe_prem"].phases))
        only = types.SimpleNamespace(**{k: getattr(eos, k) for k in dir(eos) if not k.startswith("__")})
        only.MATERIALS = {**eos.MATERIALS, "fe_prem": one}                       # the factor 0.80 → 1.0, in the port alone
        with mock.patch.object(cc, "eos", only):
            self.assertRaises(AssertionError, self.check)
        with mock.patch.object(cc, "iron", variant(cc.iron, "[0]\n\n    def word", "[2]\n\n    def word")):   # γ
            self.assertRaises(AssertionError, self.check)

    def test_a2_mars(self):
        for t in (2000.0, None):
            words = {old(MARS, t, n)["conductor_phase"] for n in ("fe_s_13wt_19gpa", "fe_s_19wt_19gpa")}
            got = said(MARS, material="fe_alloy_2a", system="iron_alloy", comp={"S": 0.1592}, t_cmb=t)
            self.assertEqual({got.fields["verdict"]}, words)
            self.assertEqual(words, {cc.LIQUID})
            self.assertIn("eutectic", got.fields["curve"])


class LowerBound(unittest.TestCase):
    """A3: without a declaration, never solid and no boundary."""

    def check(self):
        seen = set()
        for t_b in range(500, 9000, 250):
            for dt in (100.0, 700.0):
                d = new((60.0, 160.0, float(t_b), t_b + dt))
                self.assertIn(d["verdict"], (cc.LIQUID, cc.UNDECIDED))
                self.assertNotIn("p_icb", d)
                self.assertIn("turns_at", d["missing"])
                seen.add(d["verdict"])
        self.assertEqual(seen, {cc.LIQUID, cc.UNDECIDED})

    def test_a3(self):
        self.check()

    def test_a3_mutant(self):
        with mock.patch.object(cc, "iron", variant(cc.iron)):
            self.check()
        with mock.patch.object(cc, "iron", variant(cc.iron, "LIQUID if a > 0.0 and c > 0.0 else UNDECIDED", "_word(a, c)")):
            self.assertRaises(AssertionError, self.check)


class Turning(unittest.TestCase):
    def test_earth(self):
        d = new(EARTH, 3760.0)
        self.assertAlmostEqual(d["turns_at"], 3768.1, delta=0.1)
        self.assertEqual((d["verdict"], d["turns_to"]), (cc.SOLID_INNER, cc.LIQUID))
        self.assertEqual(new(EARTH, d["turns_at"] - 0.01)["verdict"], cc.SOLID_INNER)
        self.assertEqual(new(EARTH, d["turns_at"] + 0.01)["verdict"], cc.LIQUID)

    def test_the_nearer_one(self):
        d = new(EARTH, 3300.0)                           # solid from 3212 K down, liquid from 3768 K up
        self.assertEqual((d["verdict"], d["turns_to"]), (cc.SOLID_INNER, cc.SOLID))
        self.assertEqual(new(EARTH, 3000.0)["turns_to"], cc.SOLID_INNER)
        self.assertEqual(new(EARTH, 4500.0)["turns_to"], cc.SOLID_INNER)

    def check_the_turn_is_the_verdicts_own(self):
        """From the declared T up to turns_at the verdict stays; just past it stands the one that the Note names."""
        cases = [((4.0, 4.5, 1500.0, 1650.0), 2500.0)] + [
            ((p, p * k, t_b, 1.1 * t_b), t) for p in (4.0, 20.0, 135.0) for k in (1.05, 1.5, 2.6)
            for t_b in (1000.0, 1500.0, 2700.0) for t in (1500.0, 2500.0, 3760.0, 6000.0)]
        for name in ("fe_eps", "fe_prem"):
            for case, t in cases:
                d = new(case, t, name)
                at, side = d["turns_at"], 1.0 if d["turns_at"] >= t else -1.0
                for i in range(12):
                    self.assertEqual(new(case, t + (at - 0.01 * side - t) * i / 11, name)["verdict"], d["verdict"], (name, case, t))
                self.assertEqual(new(case, at + 0.01 * side, name)["verdict"], d["turns_to"], (name, case, t))
                self.assertNotEqual(d["turns_to"], d["verdict"], (name, case, t))

    def test_the_turn_is_the_verdicts_own(self):
        self.check_the_turn_is_the_verdicts_own()
        d = new((4.0, 4.5, 1500.0, 1650.0), 2500.0, "fe_eps")          # 64's case: the centre cooler than the top
        self.assertAlmostEqual(d["turns_at"], 1925.95, delta=0.01)
        self.assertEqual(d["turns_to"], cc.SOLID_INNER)

    def test_the_turn_mutant(self):
        with mock.patch.object(cc, "iron", variant(cc.iron)):
            self.check_the_turn_is_the_verdicts_own()
        for reach in (1.0,):                                            # the search ends at the centre's melting T
            with mock.patch.object(cc, "TURN_REACH", reach):
                self.assertRaises(AssertionError, self.check_the_turn_is_the_verdicts_own)


class Cases(unittest.TestCase):
    """A4 and note 1's «not computable»: each through the Note."""
    ALLOY = {"material": "fe_alloy_2a", "system": "iron_alloy"}

    def test_solid_inner_names_the_boundary_and_what_it_hangs_on(self):
        n = said(EARTH, t_cmb=3760.0)
        self.assertEqual((n.kind, n.fields["verdict"], n.fields["grade"]), (KIND, cc.SOLID_INNER, "judgment"))
        b = n.fields["boundary"]
        p_b, p_c = EARTH[0] * GPA, EARTH[1] * GPA
        self.assertAlmostEqual(b["r"], 3.4e6 * ((p_c - b["p"]) / (p_c - p_b)) ** 0.5, delta=1.0)
        self.assertIn("hangs on the declared core-top temperature", n.text)
        self.assertIn("uncertainty is not carried", n.text)
        self.assertEqual(n.fields["not_computable"], {})

    def test_liquid_has_no_boundary_and_has_its_margins(self):
        n = said(EARTH, t_cmb=4050.0)
        self.assertEqual(n.fields["verdict"], cc.LIQUID)
        self.assertNotIn("boundary", n.fields)
        self.assertGreater(n.fields["margin_centre_k"], 0.0)
        self.assertNotIn("hangs on", n.text)

    def test_solid_only_with_a_declaration(self):
        self.assertEqual(said(EARTH, t_cmb=3000.0).fields["verdict"], cc.SOLID)
        n = said(EARTH)
        self.assertEqual((n.fields["verdict"], n.fields["t_cmb_source"]), (cc.UNDECIDED, cc.LOWER))
        self.assertEqual(set(n.fields["not_computable"]), {"turns_at"})

    def test_above_the_curve_no_number(self):
        n = said((3000.0, 5100.0, 9000.0, 11000.0), t_cmb=12000.0)
        f = n.fields
        self.assertEqual((f["verdict"], f["margin_cmb_k"], f["margin_centre_k"], f["turns_at_t_cmb"]),
                         (cc.UNDECIDED, None, None, None))
        self.assertIn("5 TPa", f["not_computable"]["margin_centre"])

    def test_the_two_fits(self):
        self.assertAlmostEqual(said(EARTH, t_cmb=3760.0).fields["melt_splice_disagreement"], 0.043, delta=0.003)
        self.assertIsNone(said((135.0, 366.0, 2700.0, 3400.0), t_cmb=3760.0).fields["melt_splice_disagreement"])
        self.assertIsNone(said(PANDORA, t_cmb=3000.0).fields["melt_splice_disagreement"])

    def test_no_temperature_no_core_no_boundary_above(self):
        self.assertEqual(said(EARTH, temps=False).fields["verdict"], cc.UNDECIDED)
        self.assertEqual(said(EARTH, temps=False, t_cmb=3760.0).fields["verdict"], cc.SOLID_INNER)
        self.assertIsNone(said(EARTH, role="mantle"))
        q = [types.SimpleNamespace(key="core_pressure", point=1e11)]
        self.assertIn("no boundary above", cc.note(fake(), q, {"core": []}, 1.0).fields["not_computable"]["margin_cmb"])
        self.assertIn("no melting curve", said(EARTH, material="else").fields["not_computable"]["margin_cmb"])

    def test_sulphur_alloy(self):
        n = said(MARS, comp={"S": 0.1592}, t_cmb=2000.0, **self.ALLOY)
        f = n.fields
        self.assertAlmostEqual(f["margin_cmb_k"], 2000.0 - 1423.0, delta=1.0)
        self.assertAlmostEqual(f["margin_centre_k"], 2000.0 - 1642.0, delta=1.0)
        self.assertAlmostEqual(f["turns_at_t_cmb"], 1642.0, delta=1.0)
        self.assertEqual(f["turns_to"], cc.BRACKET)
        self.assertIn("lower bound for the centre", f["margin_centre_from"])

    def check_little_sulphur(self):
        for s in (0.05, 0.20, None):                       # between the fences: the eutectic says nothing for it
            n = said(MARS, comp={"S": s}, t_cmb=2000.0, **self.ALLOY)
            self.assertEqual((n.fields["verdict"], n.fields["margin_cmb_k"]), (cc.BRACKET, None))
            self.assertEqual(set(n.fields["not_computable"]), {"margin_cmb", "margin_centre", "turns_at"})
            self.assertEqual(len(n.fields["fences"]), 1)

    def test_little_sulphur_is_a_bracket(self):
        self.check_little_sulphur()
        n = said(MARS, comp={"S": 0.05}, t_cmb=2600.0, **self.ALLOY)       # above pure iron's 2564 K at the centre
        self.assertEqual((n.fields["verdict"], n.fields["turns_to"]), (cc.LIQUID, cc.BRACKET))
        self.assertAlmostEqual(n.fields["turns_at_t_cmb"], 2564.0, delta=2.0)

    def test_little_sulphur_mutant(self):
        with mock.patch.object(cc, "alloy", variant(cc.alloy)):
            self.check_little_sulphur()
        with mock.patch.object(cc, "alloy", variant(cc.alloy, "EUTECTIC_S[0] <= x_s <= EUTECTIC_S[1]", "True")):
            self.assertRaises((AssertionError, TypeError), self.check_little_sulphur)

    def check_one_end_is_not_enough(self):
        for s, t in ((0.15, 1500.0), (0.05, 2400.0)):      # above its fence at the CMB (1423, 2231 K), below at the centre
            n = said(MARS, comp={"S": s}, t_cmb=t, **self.ALLOY)
            self.assertEqual(n.fields["verdict"], cc.BRACKET, (s, t))

    def check_the_range_of_sulphur(self):
        for s, word in ((0.1299, cc.BRACKET), (0.13, cc.LIQUID), (0.19, cc.LIQUID), (0.1901, cc.BRACKET)):
            self.assertEqual(said(MARS, comp={"S": s}, t_cmb=2000.0, **self.ALLOY).fields["verdict"], word, s)

    def test_one_end_and_the_range_with_mutants(self):
        self.check_one_end_is_not_enough()
        self.check_the_range_of_sulphur()
        with mock.patch.object(cc, "alloy", variant(cc.alloy, "t > f[1] and t > f[2]", "t > f[1] or t > f[2]")):
            self.assertRaises(AssertionError, self.check_one_end_is_not_enough)
        for ends in ((0.10, 0.19), (0.13, 0.20), (0.14, 0.19), (0.13, 0.18)):
            with mock.patch.object(cc, "EUTECTIC_S", ends):
                self.assertRaises(AssertionError, self.check_the_range_of_sulphur)

    def test_an_alloy_is_never_solid(self):
        for t in (300.0, 1000.0, 1500.0, 2300.0, 5000.0):
            for s in (0.0, 0.15):
                self.assertIn(said(MARS, comp={"S": s}, t_cmb=t, **self.ALLOY).fields["verdict"], (cc.LIQUID, cc.BRACKET))

    def test_a_curve_without_a_value(self):
        n = said((5.0, 9.0, 1500.0, 1600.0), comp={"S": 0.15}, t_cmb=1700.0, **self.ALLOY)      # below 10 GPa
        self.assertEqual(n.fields["verdict"], cc.BRACKET)
        (why,) = n.fields["curves_without_a_value"].values()
        self.assertIn("5 GPa", why)
        self.assertIn("9 GPa", why)

    def test_sulphur_as_solved(self):
        core = fake(comp={"S": "fit"}, closure=("composition", "core", "S"), **self.ALLOY)
        self.assertEqual(cc._sulphur(core, core.layers[0], 0.148), 0.148)
        core = fake(comp={"S": 0.16}, closure=("composition", "mantle", "density_factor"), **self.ALLOY)
        self.assertEqual(cc._sulphur(core, core.layers[0], 1.01), 0.16)


OPT = context.Options(sensitivity_dt=0.0)


@functools.lru_cache(maxsize=None)
def solved(t_cmb, off=False):
    b = tl.body(tl.dry())
    b = dataclasses.replace(b, declarations={} if t_cmb is None else {"core_cmb_temperature": t_cmb})
    with mock.patch.object(cc, "note", (lambda *a: None) if off else cc.note):
        out, _ = sv.solve(b, OPT)
    assert isinstance(out, result.Answer), getattr(out, "text", out)
    return b, out


def bare(ans):
    """The Answer as plain data without solve_id and without this note."""
    def cut(x):
        if isinstance(x, dict):
            return {k: cut(v) for k, v in x.items() if k != "solve_id"}
        return [cut(v) for v in x] if isinstance(x, (list, tuple)) else x
    d = {f.name: cut(result.plain(getattr(ans, f.name))) for f in dataclasses.fields(ans)}
    d["notes"] = [n for n in d["notes"] if n["kind"] != KIND]
    return d


class Solved(unittest.TestCase):
    """A1 on one body: the note is the last, once, and nothing else of the answer moves, with and without T_CMB."""

    def test_a1_nothing_moves(self):
        ref = bare(solved(None, off=True)[1])
        for t in (None, 3760.0):
            _b, ans = solved(t)
            self.assertEqual([i for i, n in enumerate(ans.notes) if n.kind == KIND], [len(ans.notes) - 1])
            self.assertEqual(repr(bare(ans)), repr(ref))

    def test_the_declared_value_enters_the_id_and_only_where_declared(self):
        a, b, c = (sv._canonical(solved(t)[0]) for t in (None, 3760.0, 3000.0))
        self.assertNotIn("core_cmb_temperature", a)
        self.assertEqual({k: v for k, v in b.items() if k != "core_cmb_temperature"}, a)
        self.assertNotEqual(b, c)

    def test_a1_mutant_t_cmb_in_the_pass(self):
        """Option (i′): the declared value as a jump at the CMB. The core's temperature moves, so A1 goes red."""
        b, ans = solved(3760.0)
        q = {k.key: k.point for k in ans.quantities}
        name = next(x.name for x in b.boundaries if "core" in x.name)
        moved = dataclasses.replace(b, jumps={name: 3760.0 - q["cmb_temperature"]})
        out, _ = sv.solve(moved, OPT)
        self.assertIsInstance(out, result.Answer, getattr(out, "text", ""))
        self.assertNotEqual(repr(bare(out)), repr(bare(ans)))


if __name__ == "__main__":
    unittest.main()
