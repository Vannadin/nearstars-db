# 지각 근거 1단계 도구 시험(풀이 없음) — G2 bound a 배선, G3 비교 행은 몸 파일에서 읽음, G5 껍질 추정, G6 지각 질량, G9 v1 경로, G10/N7 --check 의 엄격함(변이 넷), N1–N6·N8·N9 거절과 이름, 사후 노트 1 B 의 뚜껑 없는 행 (crust-ground-s1 등록 §3–§4)
"""Crust grounding stage 1 (rewrite/layers/crust-ground-s1-prereg.frozen.md, post-freeze note 1): the tool's no-solve
lines. G4, G7, G7a and G8 are the three card runs (one solve each), after the gate."""
import copy
import math
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

from solver import crust_ground as cg
from solver import from_v1, result

def variant(fn, old=None, new=None):
    """fn rebuilt from its source with `old` replaced by `new` (exactly once) on fn's own module globals; with no
    replacement, the identity copy (tests/_mutants.variant's rule; that module is not on this base)."""
    import inspect
    import textwrap
    src = textwrap.dedent(inspect.getsource(fn))
    if old is not None:
        if src.count(old) != 1:
            raise AssertionError(f"mutant anchor found {src.count(old)} times in {fn.__name__}")
        src = src.replace(old, new)
    loc = {}
    exec(compile(src, inspect.getsourcefile(fn), "exec"), fn.__globals__, loc)
    return loc[fn.__name__]


ROOT = Path(__file__).resolve().parents[2]
BODIES = ROOT / "engine" / "bodies"


def _doc(name):
    return yaml.safe_load((BODIES / f"{name}.yaml").read_text(encoding="utf-8"))


class G2BoundA(unittest.TestCase):
    def test_semprichs_own_rho_and_g_return_the_printed_rows(self):
        _a, b = cg._data()
        rows = cg.bound_a_rows(b, 3000.0, 8.87)
        want = [(39, 35, 43), (65, 58, 72), (44, 40, 48), (30, 27, 33), (23, 21, 25)]
        for r, (h, lo, hi) in zip(rows, want):
            self.assertAlmostEqual(r["h_km"], h, places=9)
            self.assertAlmostEqual(r["h_lo_km"], lo, places=9)
            self.assertAlmostEqual(r["h_hi_km"], hi, places=9)
        self.assertEqual([r["mechanism"] for r in rows], ["overturn"] + ["solidus"] * 4)

    def test_ts_bias_directions(self):
        cold, hot = 300.0 + 273.15, 600.0 + 273.15
        self.assertIn("«inside» robust, «outside» may be a false alarm", cg.ts_bias("solidus", cold, 450.0)["direction"])
        self.assertIn("«outside» robust, «inside» not robust", cg.ts_bias("solidus", hot, 450.0)["direction"])
        self.assertIn("«inside» not robust", cg.ts_bias("overturn", cold, 450.0)["direction"])
        self.assertIn("the reverse: «inside» robust", cg.ts_bias("overturn", hot, 450.0)["direction"])
        self.assertAlmostEqual(cg.ts_bias("solidus", cold, 450.0)["abs_ts_minus_450c_k"], 150.0, places=9)

    def test_highlighted_row_and_no_lid_rows(self):
        _a, b = cg._data()
        rows = cg.bound_a_rows(b, 3000.0, 8.87)
        g5 = cg.row_gradient_k_per_pa(b, rows[0])
        self.assertAlmostEqual(g5 * 1e9, 5.0 / (3000 * 8.87 * 1e3) * 1e9, places=9)      # ≈ 188 °C/GPa
        self.assertEqual(cg.highlighted_row(b, rows, 0.5 * g5, None)["why"], "below the coldest row")
        self.assertEqual(cg.highlighted_row(b, rows, cg.row_gradient_k_per_pa(b, rows[2]) * 1.01, None)["row"], 15)
        # note 1 item B: with no lid, stagnant and contested → 5, mobile → 25, the rest → none
        for reg, want in (("stagnant", 5), ("contested", 5), ("mobile", 25), ("heat_pipe", None),
                          ("transitional", None), ("episodic", None)):
            with self.subTest(regime=reg):
                self.assertEqual(cg.highlighted_row(b, rows, None, reg)["row"], want)

    def test_no_lid_mutant_after_identity(self):
        _a, b = cg._data()
        rows = cg.bound_a_rows(b, 3000.0, 8.87)
        ident = variant(cg.highlighted_row)                            # identity copy first
        self.assertEqual(ident(b, rows, None, "contested")["row"], 5)
        mut = variant(cg.highlighted_row, "        g = NO_LID_ROW.get(regime)\n",
                      "        g = None if regime == \"contested\" else NO_LID_ROW.get(regime)\n")
        self.assertIsNone(mut(b, rows, None, "contested")["row"])        # contested → «no row»: the line goes red


class G3AnalogRows(unittest.TestCase):
    def test_rows_equal_the_body_files_and_move_with_them(self):
        a, _b = cg._data()
        rows = {r["name"]: r for r in cg.analog_rows(a, {k: ROOT / v for k, v in cg.SHIPPED.items()})}
        for name, body in (("Earth", "earth"), ("Mars", "mars"), ("Venus", "venus")):
            d = _doc(body)["inputs"]
            self.assertEqual(rows[name]["thickness_km"], float(d["crust_thickness_km"]["value"]))
            self.assertEqual(rows[name]["density_kg_m3"], float(d["crust_density"]["value"]))
        self.assertFalse(rows["Moon"]["engine_declared"])
        tmp = Path(tempfile.mkdtemp())                                 # the mutant: a body file's crust value edited
        self.addCleanup(shutil.rmtree, tmp, True)
        doc = _doc("venus")
        doc["inputs"]["crust_thickness_km"]["value"] = 16.0
        (tmp / "venus.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True))
        self.assertEqual(self._rows_from(a, tmp / "venus.yaml")[0]["thickness_km"], 16.0)

    @staticmethod
    def _rows_from(a, path):
        with mock.patch.object(cg, "TREE", Path(path).parent):
            return cg.analog_rows(a, {"Venus": path})


class G11CardLocation(unittest.TestCase):
    """r2 rule 3: the card basenames are unique repo-wide, so check_refs' basename index (engine/check_refs.py l.196,
    `ROOT.rglob("*")`, and l.228, `ROOT.rglob(bare)`) finds each at most once, the card itself."""

    def test_card_basenames_unique_repo_wide(self):
        import subprocess
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True,
                               check=True).stdout.split()
        for stem in ("earth", "mars", "venus"):
            card = f"{stem}.crust-card.yaml"
            with self.subTest(card=card):
                others = [n for n in names if Path(n).name == card and n != f"solver/cards/crust/{card}"]
                self.assertEqual(others, [])
        self.assertEqual(len({f"{s}.crust-card.yaml" for s in ("earth", "mars", "venus")}), 3)


class G5G6Arithmetic(unittest.TestCase):
    def test_shell_estimate_at_s2rs_inputs(self):
        se = cg.shell_estimate(2715.30, 3229.78, 6.371e6, 24.4e3)
        self.assertLess(abs(se["delta_r_km"] / 3.874 - 1.0), 0.01, se)
        self.assertEqual(se["label"], "estimate, not a paired solve")

    def test_crust_mass_is_prems(self):
        m = cg.crust_mass(2715.30, 6.371e6, 24.4e3)
        self.assertAlmostEqual(100.0 * m / 5.972e24, 0.5637, delta=0.0001)


class G9V1Path(unittest.TestCase):
    def test_load_v1_carries_the_record_unchanged(self):
        for name in ("earth", "mars", "venus"):
            with self.subTest(body=name):
                got = from_v1.load_v1(str(BODIES / f"{name}.yaml"))
                body = got[0] if isinstance(got, tuple) else got
                self.assertNotIsInstance(body, result.Refusal)
                self.assertEqual(from_v1.thaw(body.later_tools["crust_grounding"].value),
                                 _doc(name)["inputs"]["crust_grounding"])


class Refusals(unittest.TestCase):
    def dec(self, **cg_over):
        doc = copy.deepcopy(_doc("mars"))
        rec = doc["inputs"]["crust_grounding"]
        for k, v in cg_over.items():
            if v is None:
                rec.pop(k, None)
            else:
                rec[k] = v
        return doc

    def refused(self, doc):
        with self.assertRaises(cg.Refused) as c:
            cg.read_declaration(doc)
        return c.exception.rid

    def test_n1_no_record_or_no_density_kind(self):
        doc = self.dec()
        del doc["inputs"]["crust_grounding"]
        self.assertEqual(self.refused(doc), "crust_ground.density_kind_missing")
        self.assertEqual(self.refused(self.dec(density_kind=None)), "crust_ground.density_kind_missing")

    def test_n2_column_average_without_rock_density(self):
        self.assertEqual(self.refused(self.dec(rock_density=None)), "crust_ground.rock_density_missing")

    def test_n3_derived_origin(self):
        self.assertEqual(self.refused(self.dec(origin={"thickness": "derived:thermal_history", "density": "declared"})),
                         "crust_ground.origin_not_built")

    def test_n9_band_only_rock_density_without_trio(self):
        self.assertEqual(self.refused(self.dec(rock_density={"band": [3250.0, 3450.0]})), "crust_ground.provenance_missing")

    def test_n5_crust_free_body(self):
        self.assertIsNone(cg.read_declaration(_doc("pandora")))
        self.assertEqual(cg.main([str(BODIES / "pandora.yaml")]), 0)
        self.assertFalse((cg.CARD_DIR / "pandora.crust-card.yaml").exists())

    def test_n6_unknown_field_is_refused_by_validation(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        doc = _doc("venus")
        doc["inputs"]["crust_grounding"]["colour"] = "grey"
        (tmp / "venus.yaml").write_text(yaml.safe_dump(doc, allow_unicode=True))
        got = from_v1.load_v1(str(tmp / "venus.yaml"))
        body = got[0] if isinstance(got, tuple) else got
        self.assertIsInstance(body, result.Refusal)
        self.assertEqual(body.id, "input.unknown_key")

    def test_n4_venus_at_80_km_is_outside_not_refused(self):
        _a, b = cg._data()
        doc = copy.deepcopy(_doc("venus"))
        doc["inputs"]["crust_thickness_km"]["value"] = 80.0
        dec = cg.read_declaration(doc)
        g = 6.674e-11 * 4.867e24 / 6.0518e6 ** 2
        rows = cg.bound_a_rows(b, dec["density"], g)
        self.assertEqual({cg.verdict(80.0, r["h_lo_km"], r["h_hi_km"]) for r in rows}, {"outside"})


class N8MohoRho(unittest.TestCase):
    class V:
        def __init__(self, rho):
            self.rho = rho

        def state(self, p, t, guess):
            return (self.rho, 0.0, ())

    def test_reads_the_layer_below(self):
        reads = {"moho": {"p_pa": 6e8, "t_k": 800.0, "below_layer": "lithosphere"}}
        views = {"lithosphere": self.V(3300.0), "crust": self.V(2700.0)}
        self.assertEqual(cg.rho_below_moho(None, reads, views), 3300.0)
        mut = variant(cg.rho_below_moho, '    got = views[m["below_layer"]].state(m["p_pa"], m["t_k"], None)\n',
                      '    got = views["crust"].state(m["p_pa"], m["t_k"], None)\n')
        self.assertNotEqual(mut(None, reads, views), 3300.0)


class H1ViewsAtTheSolvedK(unittest.TestCase):
    """r2 H1 on 015069db: on an inversion body the Moho read uses the mantle at the solved k, not closure.lo."""

    class Body:
        class closure:
            kind, lo, hi, name = "composition", 0.95, 1.05, "density_factor"

    def captured(self, fn):
        seen = {}
        with mock.patch.object(cg.sv, "_views_at", lambda body, views, x: seen.setdefault("x", x) and views):
            fn(self.Body, {"k": 1.0123}, {"mantle": "V"})
        return seen["x"]

    def test_the_solved_k_reaches_views_at(self):
        self.assertEqual(self.captured(variant(cg.views_at_solution)), 1.0123)           # identity copy
        self.assertEqual(self.captured(cg.views_at_solution), 1.0123)
        mut = variant(cg.views_at_solution, '    return sv._views_at(body, views, reads["k"])\n',
                      '    return sv._views_at(body, views, body.closure.lo)\n')
        self.assertEqual(self.captured(mut), 0.95)                                        # the mutant keeps lo: red

    def test_r_closure_untouched_and_missing_k_refused(self):
        class RBody:
            class closure:
                kind = "radius"
        self.assertEqual(cg.views_at_solution(RBody, {"k": None}, {"a": 1}), {"a": 1})
        with self.assertRaises(cg.Refused):
            cg.views_at_solution(self.Body, {"k": None}, {})

    def test_other_composition_axis_refused(self):
        class SBody:
            class closure:
                kind, name = "composition", "S"
        with self.assertRaises(cg.Refused) as c:
            cg.views_at_solution(SBody, {"k": 1.01}, {})
        self.assertEqual(c.exception.rid, "crust_ground.closure_axis")


class G8LowerEdge(unittest.TestCase):
    def test_lower_edge_within_10_percent_is_listed(self):
        dec = {"thickness_km": 10.0, "density": 2700.0}
        c = {"upper_rho_below_moho": None, "lower": [2500.0]}
        self.assertTrue(any("bound c lower" in x for x in cg.counter_evidence(dec, {}, {"edges": []}, c)))
        c2 = {"upper_rho_below_moho": None, "lower": [2000.0]}
        self.assertFalse(any("bound c lower" in x for x in cg.counter_evidence(dec, {}, {"edges": []}, c2)))


class NegativePorosityLabel(unittest.TestCase):
    """r2 on the crust S1 clear: a column average denser than a rock edge (Earth's 2715.30 against the 2700 edge) gives
    1 − ρ/ρ_rock < 0, which is no porosity; that edge is labelled so, and a lighter column keeps the porosity label."""
    BOUNDS = {"porosity_closure": {"edges": [{"p_gpa": 0.25, "grade": "g", "source": "s"}], "condition": "c"}}

    def dec(self, rho):
        return {"density": rho, "thickness_km": 24.4, "density_kind": "column_average",
                "rock_density": {"band": [2700.0, 2800.0]}}

    def test_denser_column_is_no_porosity(self):
        got = cg.bound_b(self.BOUNDS, self.dec(2715.30), 9.75)["implied_porosity"]
        lo, hi = got[0], got[1]
        self.assertLess(lo["implied_mean_porosity"], 0.0)
        self.assertEqual(lo["reading"], cg.DENSER_LABEL)
        self.assertTrue(all(e["label"] == cg.DENSER_LABEL for e in lo["per_edge"]))
        self.assertGreater(hi["implied_mean_porosity"], 0.0)              # control: the 2800 edge is a porosity
        self.assertEqual(hi["reading"], "porosity")
        self.assertTrue(all(e["label"].startswith("possible only with φ ≤ 1") for e in hi["per_edge"]))

    def test_lighter_column_keeps_the_porosity_label(self):
        got = cg.bound_b(self.BOUNDS, self.dec(2650.0), 9.75)["implied_porosity"]
        self.assertEqual([r["reading"] for r in got], ["porosity", "porosity"])


class G10CheckIsStrict(unittest.TestCase):
    """--check on a card built from the solve-free values and the recomputed solve_id (no solve): rc 0; each of G10's
    mutants turns it rc 1, naming its side."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cards = self.tmp / "cards"
        self.cards.mkdir()
        self.p = mock.patch.object(cg, "CARD_DIR", self.cards)
        self.p.start()
        self.addCleanup(self.p.stop)
        self.body = BODIES / "venus.yaml"

    def fresh_card(self, body_path):
        route = cg.route_of(body_path)                     # board M: the card is the body's route's (venus → records)
        body, doc = cg._load(body_path, route)
        dec = cg.read_declaration(doc)
        a, b = cg._data()
        sid = cg.solve_id_now(body, route)
        card = {"crust_grounding_card": {"declaration_hash": cg.declaration_hash(body_path),
                                         "solve": {"solve_id": sid, "tree": "t", "platform": cg.this_platform()},
                                         "solve_free": cg.solve_free(body_path, dec, a, b)}}
        import json
        cg.card_path(body_path).write_text(yaml.safe_dump(json.loads(json.dumps(card)), allow_unicode=True))

    def test_fresh_then_each_mutant_red(self):
        self.fresh_card(self.body)
        self.assertEqual(cg.check(self.body), 0)
        # (d) one solve-free value altered in the card
        c = yaml.safe_load(cg.card_path(self.body).read_text())
        c["crust_grounding_card"]["solve_free"]["declared"]["density"] = 2975.3
        cg.card_path(self.body).write_text(yaml.safe_dump(c, allow_unicode=True))
        self.assertEqual(cg.check(self.body), 1)
        # (a) an edited crust value in the body file (a copy beside a copy of the card)
        self.fresh_card(self.body)
        alt = self.tmp / "venus_alt.yaml"
        doc = _doc("venus")
        doc["inputs"]["crust_thickness_km"]["value"] = 15.5
        alt.write_text(yaml.safe_dump(doc, allow_unicode=True))
        shutil.copy(cg.card_path(self.body), cg.card_path(alt))
        self.assertEqual(cg.check(alt), 1)
        # (b) an edited analog-data value
        self.fresh_card(self.body)
        a, b = cg._data()
        a2 = copy.deepcopy(a)
        a2["rows"][0]["density_kg_m3"] = 2551.0
        with mock.patch.object(cg, "_data", lambda: (a2, b)):
            self.assertEqual(cg.check(self.body), 1)
        # (c) a changed solver/*.py byte: the solver code digest moves (that a byte moves the digest is shown on a
        # throwaway repo by test_crust_rr's KView A.5 test); here the digest of the changed tree stands in, so the solve
        # side of --check, through solve_id_of, is what turns red
        self.fresh_card(self.body)
        from solver import context
        real = context.solver_code_bytes()
        with mock.patch.object(context, "solver_code_bytes", lambda: real + b"one byte"):
            self.assertEqual(cg.check(self.body), 1)


class RegistryStopIsNamed(unittest.TestCase):
    """Mars to the record, directing P2: a registry-level stop on Mars reaches each of the four callers that used to
    pass registry=None on a refusal, and each names it — never a TypeError from subscripting a bare-views Refusal, never
    {} that --check reports as a stale block. The stop is planted at material_registry.load (a LoadStop), so
    registry_for makes its own input.material_registry refusal; no solve runs."""

    MARS = Path(cg.TREE) / "engine" / "bodies" / "mars.yaml"
    PLANTED = "material.library_pin"                     # a registered stop id (STOPS), planted with its fields

    def _stop(self):
        from solver import material_registry as mr
        return mock.patch.object(mr, "load", lambda *a, **k: mr.LoadStop(self.PLANTED, {"file": "fe_alloy_2a.yaml",
                                                                                 "why": "planted (P2 test)"}))

    def _doc(self):
        return yaml.safe_load(self.MARS.read_text(encoding="utf-8"))

    def _named(self, cm, where):
        self.assertEqual(cm.exception.rid, "crust_ground.registry")
        self.assertIn(where, cm.exception.detail)
        self.assertIn(self.PLANTED, cm.exception.detail)

    def test_walk_names_the_registry_stop(self):
        with self._stop(), self.assertRaises(cg.Refused) as cm:
            cg.walk_rho_m(self._doc(), 3.39e6, 6.4e23, 5.0e4, 210.0, None, None, None)
        self._named(cm, "walk")

    def test_solve_id_now_names_the_registry_stop(self):
        got = from_v1.load_v1(str(self.MARS))
        body = got[0] if isinstance(got, tuple) else got
        with self._stop(), self.assertRaises(cg.Refused) as cm:
            cg.solve_id_now(body)
        self._named(cm, "solve_id_now")

    def test_write_names_the_registry_stop(self):
        answer = object.__new__(result.Answer)              # the solve is not this test's subject: a stand-in Answer
        with self._stop(), mock.patch.object(cg.sv, "solve", lambda *a, **k: (answer, None)), \
                mock.patch.object(cg, "CARD_DIR", Path(tempfile.mkdtemp())), self.assertRaises(cg.Refused) as cm:
            cg.write(self.MARS)
        self._named(cm, "write")

    def test_views_of_returns_the_registry_refusal(self):
        from solver import crust_x0
        with self._stop():
            got = crust_x0.views_of(self._doc())
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.id, "input.material_registry")
        self.assertEqual(got.evidence["load_stop"], self.PLANTED)

    # Mars to the record, post-freeze note 10: P2's --check test ran on the committed mars.yaml, whose record-route x₀ is
    # declared on Darwin-arm64, so on any other platform crust_x0.main's platform SKIP (rc 0) came before views_of and the
    # planted registry stop was never reached (landing gate run 2, f55201dbd). Both branches are now pinned on every
    # machine on temp copies whose declared platform is set, never by mocking the platform.

    def _copy_declared_on(self, td, plat):
        """mars.yaml written to td with its record-route x₀ source declaring `plat` (test_crust_rr's form)."""
        from solver import crust_x0
        doc = self._doc()
        src = str(doc["inputs"]["crust_inversion_x0_records"]["source"])
        doc["inputs"]["crust_inversion_x0_records"]["source"] = crust_x0.PLATFORM_RE.sub(f"· platform {plat}", src)
        f = Path(td) / "mars.yaml"
        f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return f

    def _check_records(self, f):
        import contextlib
        import io
        from solver import crust_x0
        out, calls = io.StringIO(), []
        real = crust_x0.views_of

        def counted(*a, **k):
            calls.append(1)
            return real(*a, **k)
        with self._stop(), mock.patch.object(crust_x0, "views_of", counted), contextlib.redirect_stdout(out):
            rc = crust_x0.main(["--check", "--route", "records", str(f)])
        return rc, out.getvalue(), len(calls)

    def test_check_records_names_the_cause_on_this_platform(self):
        """T1: declared on this platform, the planted registry stop is named (rc 1), not a stale DIFFER."""
        from solver import crust_x0
        with tempfile.TemporaryDirectory() as td:
            f = self._copy_declared_on(td, crust_x0.this_platform())
            declared = yaml.safe_load(f.read_text(encoding="utf-8"))["inputs"]["crust_inversion_x0_records"]["source"]
            m = crust_x0.PLATFORM_RE.search(str(declared))
            self.assertEqual(m.group(1) if m else None, crust_x0.this_platform())   # the precondition, stated
            rc, out, calls = self._check_records(f)
        self.assertEqual(rc, 1)
        self.assertIn("STOP: the record-route views refused: input.material_registry", out)
        self.assertNotIn("DIFFER", out)
        self.assertEqual(calls, 1)

    def test_check_records_on_another_platform_reaches_views(self):
        """T2, re-pinned by 2-43 (was the platform SKIP): declared on the other platform, the views are built on every
        platform, so the planted registry stop is named (rc 1) there too."""
        from solver import crust_x0
        here = crust_x0.this_platform()
        other = "Darwin-arm64" if here == "Linux-x86_64" else "Linux-x86_64"
        with tempfile.TemporaryDirectory() as td:
            rc, out, calls = self._check_records(self._copy_declared_on(td, other))
        self.assertEqual(rc, 1)
        self.assertIn("STOP: the record-route views refused: input.material_registry", out)
        self.assertNotIn("SKIP", out)
        self.assertEqual(calls, 1)

    def test_check_records_stale_stamp_off_platform_is_differ_without_solve(self):
        """2-43 A3/N4: crust_x0.main driven with views_of (counted, returns a stamp unequal to the declared one),
        solve_i (counted) and the declared platform set to the other one: DIFFER rc 1, views_of 1 call, solve_i 0."""
        import contextlib
        import io
        from solver import crust_x0
        here = crust_x0.this_platform()
        other = "Darwin-arm64" if here == "Linux-x86_64" else "Linux-x86_64"
        vcalls, scalls = [], []
        with tempfile.TemporaryDirectory() as td:
            f = self._copy_declared_on(td, other)
            out = io.StringIO()
            with mock.patch.object(crust_x0, "views_of", lambda *a, **k: vcalls.append(1) or {"stale": True}), \
                    mock.patch.object(crust_x0, "solve_i", lambda *a, **k: scalls.append(1) or (None, None)), \
                    contextlib.redirect_stdout(out):
                rc = crust_x0.main(["--check", "--route", "records", str(f)])
        self.assertEqual((rc, len(vcalls), len(scalls)), (1, 1, 0))
        self.assertIn("DIFFER: declared views", out.getvalue())

if __name__ == "__main__":
    unittest.main()
