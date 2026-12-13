# 범위 깃발 시험 — 메모 등급 어휘·닫힌 실패(A4), 하한 보기(A5), HpView 틈 건너 구간(A7), c_max 넘은 합금(A8)
"""range-flag registration 17c3f334 §2: the unit half of A4, A5, A7 and A8. A1–A3, A5's real control and A6 run on the
eleven runs of R (the tip half), not here.

A7 is the view-level form the registration allows («HpView over a node list built from the zones, through the same
collect path»): no body declares an fe_alloy_hp core, and the node list below crosses two in-data stretches."""
import dataclasses
import unittest

from solver import alloy_hp as hp, alloy_mix as am, material_notes as mn, material_view as mv, range_floor as rf
from solver import result
from solver.tests import test_alloy_hp as tah, test_alloy_mix as tam

GPA = 1e9


def _path(ps, t=4000.0):
    """An accepted-pass path as collect reads it: (m, y, k) with y[1] = P, y[2] = y[3] = T."""
    return [(0.0, (0.0, p, t, t, 0.0, 0.0), 0) for p in ps]


def _runs(ph, ps):
    """The A0-style per-node runs, computed here from density_reach directly: contiguous «graded-extrapolation»."""
    runs, cur = [], None
    for p in ps:
        if ph.density_reach(p)[0] == "graded-extrapolation":
            if cur is None:
                cur = [p, p]
                runs.append(cur)
            cur[1] = p
        else:
            cur = None
    return [tuple(r) for r in runs]


class _Layer:
    id = "core"


def _ans(notes, levels):
    q = result.Quantity("mass", "kg", 1.0, "exact", "direct", result.Where("body"),
                        result.Provenance("judgment", result.SolverInfo("x")), band_reason=result.BAND_NOT_MEASURED)
    return result.Answer(quantities=(q,), notes=tuple(notes), range=result.range_rollup(notes, levels))


def _note(kind, level, layer="mantle"):
    f = {"layer": layer, "material": "m", "edge": "e", "p_min": 1.0, "p_max": 2.0}
    if level is not None:
        f["range"] = level
    return result.Note(kind, "t", f)


class TA4FailClosed(unittest.TestCase):
    def test_out_of_vocabulary_refuses_at_the_constructor(self):
        with self.assertRaises(ValueError):
            mv.DeclaredNote("m", "p", "t", "outside")
        with self.assertRaises(ValueError):
            mv.BandNote("m", "e", "relative", 0.1, None, "g", "o", range="in-data")
        for lv in result.RANGE_LEVELS:
            self.assertEqual(mv.DeclaredNote("m", "p", "t", lv).range, lv)

    def test_no_range_is_unplaced_and_academic_filters_it(self):
        for kind in ("material_band", "material_declared_note"):
            a = _ans([_note(kind, None)], {"mantle": "in_data"})
            self.assertEqual(a.range["layers"]["mantle"]["level"], "unplaced")
            self.assertEqual(a.range["body"], "unplaced")
            passed, below = rf.apply_floor(a, "academic")
            self.assertEqual(passed, ())
            self.assertEqual(below[0]["level"], "unplaced")
            self.assertEqual(below[0]["layers"], ["mantle"])

    def test_one_plant_per_level(self):
        for lv in result.RANGE_LEVELS:
            a = _ans([_note("material_band", lv)], {"mantle": "in_data", "core": "in_data"})
            self.assertEqual(a.range["layers"]["mantle"]["level"], lv)
            self.assertEqual(a.range["body"], lv)
            self.assertEqual(a.range["layers"]["core"]["level"], "in_data")

    def test_view_level_counts_and_other_kinds_do_not(self):
        a = _ans([result.Note("material_disclosure", "t", {"layer": "mantle"})], {"mantle": "undeclared"})
        self.assertEqual(a.range["body"], "undeclared")
        self.assertEqual(a.range["layers"]["mantle"]["set_by"], ("view",))
        self.assertEqual(_ans([], {}).range["body"], "unplaced")       # nothing placed: fail closed

    def test_legacy_view_is_undeclared_alloy_views_are_not(self):
        from solver import legacy_materials as lm
        self.assertEqual(lm.LegacyView.range_level, "undeclared")
        self.assertEqual(am.AlloyMixView.range_level, "in_data")
        self.assertEqual(hp.HpView.range_level, "in_data")


#: material_assemblage.py note calls with a computed text / edge (pinned; each covered in test_each_site_and_the_unlisted)
CENSUS_COMPUTED = {
    ("BandNote", "edge"),                       # TERM_NOTES' edges and CLOSURE_NOTE's: read interpolation, under-resolved
                                                # loop, isentrope closure
    ("DeclaredNote", "text"),                   # SWAP_NOTE + «; P a–b GPa» (+ the s-read latent tail)
    ("DeclaredNote", "f'molten basal layer: density declared by the layer (graded "),
    ("DeclaredNote", "f'{NODE_NOTE}; P_b {a / 1000000000.0:.4g}–{b / 1000000000.0:"),
    ("DeclaredNote", 'f"frozen assemblage below its freeze temperature (class: {c.'),
}


class TSlbSites(unittest.TestCase):
    """range_sites: the assemblage view's notes, levelled outside material_assemblage.py (its blob is pinned)."""
    def test_each_site_and_the_unlisted(self):
        from solver import material_assemblage as ma, range_sites as rs
        band = lambda edge, grade="g": mv.BandNote("m", edge, "relative", 0.1, None, grade, "o")    # noqa: E731
        decl = lambda text: mv.DeclaredNote("m", ma.PHASE_ID, text)                             # noqa: E731
        want = [(band("read interpolation"), "in_data"), (band("under-resolved loop"), "in_data"),
                (band("isentrope closure"), "in_data"), (band("dT/dP model consistency"), "in_data"),
                (band("p_min floor"), "declared_extension"),
                (band("taper to the hand-over", ma.TAPER_GRADE), "declared_extension"),
                (band("taper to the hand-over", "PREM"), "in_data"),
                (decl("frozen assemblage below its freeze temperature (class: x); one fixed state re-evaluated"),
                 "declared_extension"),
                (decl("solid above the solidus cap: SLB extrapolated in T"), "declared_extension"),
                (decl(ma.LIQUID_ALONE_NOTE), "in_data"), (decl(ma.MULTI_NOTE), "in_data"),
                (decl(ma.NODE_NOTE + "; P_b 1–2 GPa"), "in_data"), (decl(ma.SWAP_NOTE + "; P 1–2 GPa"), "in_data"),
                (decl("molten basal layer: density declared by the layer"), "in_data"),
                (ma.BandReadNote("m", ma.PHASE_ID, ma.BAND_NOTE), "in_data"),
                (band("an edge no site emits"), None), (decl("a text no site emits"), None),
                (mv.DeclaredNote("m", "p", "a text no site emits", "undeclared"), "undeclared")]
        for n, lv in want:
            self.assertEqual(rs.level(n), lv, n)

    def test_census_every_note_site_has_a_level(self):
        """The A3 census (A4's acceptance line «every site levelled», which missed BandReadNote: the site table matched
        texts, and the AST check named only DeclaredNote / BandNote calls). Over every solver module: (1) every subclass
        of DeclaredNote / BandNote is in range_sites.CLASS_LEVELS; (2) every note constructor call outside
        material_assemblage.py passes a level or builds a CLASS_LEVELS class; (3) in material_assemblage.py every call
        whose text / edge is a constant or a module name levels to non-None, and the calls with a computed argument are
        exactly the pinned set, each covered by test_each_site_and_the_unlisted."""
        import ast
        import importlib
        import pkgutil
        from pathlib import Path
        import solver
        from solver import material_assemblage as ma, range_sites as rs
        for m in pkgutil.iter_modules(solver.__path__):
            if m.name != "tests":
                try:
                    importlib.import_module(f"solver.{m.name}")
                except Exception:  # noqa: BLE001 — a module that cannot import builds no note in a solve
                    pass

        def subs(c):
            return {c} | {y for x in c.__subclasses__() for y in subs(x)}
        classes = (subs(mv.DeclaredNote) | subs(mv.BandNote)) - {mv.DeclaredNote, mv.BandNote}
        self.assertEqual({c for c in classes if c not in rs.CLASS_LEVELS}, set(), "a note subclass with no class level")
        names = {"DeclaredNote", "BandNote"} | {c.__name__ for c in classes}
        cls_named = {c.__name__ for c in rs.CLASS_LEVELS}
        computed, outside = set(), []
        for f in sorted(Path(solver.__file__).parent.glob("*.py")):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                fn = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", None)
                if fn not in names:
                    continue
                band = fn == "BandNote"
                has_level = any(k.arg == "range" for k in node.keywords) or len(node.args) > (9 if band else 3)
                if f.name != "material_assemblage.py":
                    if not (has_level or fn in cls_named):
                        outside.append((f.name, node.lineno, fn))
                    continue
                if has_level or fn in cls_named:
                    continue
                a = node.args[1] if band else node.args[2]
                if isinstance(a, ast.Constant):
                    v = a.value
                elif isinstance(a, ast.Name) and isinstance(getattr(ma, a.id, None), str):
                    v = getattr(ma, a.id)
                else:
                    computed.add((fn, ast.unparse(a)[:60])); continue
                n = mv.BandNote("m", v, "relative", 0.1, None, "g", "o") if band else mv.DeclaredNote("m", "p", v)
                self.assertIsNotNone(rs.level(n), f"material_assemblage.py:{node.lineno} {fn} {v!r}")
        self.assertEqual(outside, [], "note calls outside material_assemblage.py without a level")
        self.assertEqual(computed, CENSUS_COMPUTED, "a new computed-text assemblage site: level it in range_sites")

    def test_material_assemblage_is_the_pinned_blob(self):
        import subprocess
        from pathlib import Path
        f = Path(ma_file := __import__("solver.material_assemblage", fromlist=["x"]).__file__)
        blob = subprocess.run(["git", "hash-object", str(f)], capture_output=True, text=True).stdout.strip()
        self.assertEqual(blob, "a21205fa634a7d0910e257f051d2eb7108eb45fd", ma_file)


class TA5FloorIsAView(unittest.TestCase):
    def test_plain_unchanged_and_general_passes(self):
        a = _ans([_note("material_band", "undeclared")], {"mantle": "in_data"})
        before = result.plain(a)
        passed, below = rf.apply_floor(a, "general")
        self.assertEqual((passed, below), (a.quantities, []))
        rf.apply_floor(a, "academic")
        self.assertEqual(result.plain(a), before)

    def test_declared_extension_passes_academic(self):
        a = _ans([_note("material_band", "declared_extension")], {"mantle": "in_data"})
        self.assertEqual(rf.apply_floor(a, "academic"), (a.quantities, []))
        self.assertEqual(len(result.extrapolation_of(a.range)), 1)

    def test_unknown_floor_refuses(self):
        with self.assertRaises(ValueError):
            rf.apply_floor(_ans([], {"core": "in_data"}), "strict")


class TA7HpViewAcrossGaps(unittest.TestCase):
    PS = [g * GPA for g in (5, 10, 25, 30, 40, 60, 100, 200, 300, 350, 400)]

    def setUp(self):
        self.v = hp.HpView(tah.HP, {"S": 0.05, "O": 0.02, "C": 0.01}, 4000.0)
        self.ph = self.v.mat.phases[0]

    def test_spans_equal_the_per_node_runs_on_both_sides_of_a_gap(self):
        runs = _runs(self.ph, self.PS)
        self.assertGreaterEqual(len(runs), 2, runs)                       # the node list crosses an in-data stretch
        notes = mn._reach(_Layer, self.v, _path(self.PS))
        self.assertEqual(len(notes), 1)
        f = notes[0].fields
        self.assertEqual(f["range"], "declared_extension")
        self.assertEqual([(s["p_min"], s["p_max"]) for s in f["spans"]], runs)

    def test_all_ok_nodes_carry_no_note(self):
        ps = [p for p in self.PS if self.ph.density_reach(p)[0] == "ok"]    # from the statuses, not a P bound
        self.assertTrue(ps)
        self.assertEqual(mn._reach(_Layer, self.v, _path(ps)), [])


class TA8AlloyPastCMax(unittest.TestCase):
    def test_every_node_below_p_graded_above_spans(self):
        base = am.AlloyMixView(tam.REC, {"S": 0.15, "O": 0.04, "C": 0.014}, 1600.0, 0.0)
        ph = base.mat.phases[0]
        row = next(r for r in ph.alloy.rows if r.element == "S")
        v = am.AlloyMixView(tam.REC, {"S": row.c_max + 0.02, "O": 0.04, "C": 0.014}, 1600.0, 0.0)
        ph = v.mat.phases[0]
        ps = [g * GPA for g in (20, 25, 30)]
        self.assertTrue(all(p < ph.p_graded_above for p in ps))
        self.assertEqual(mn._reach(_Layer, base, _path(ps)), [])           # inside c_max: no note (control)
        notes = mn._reach(_Layer, v, _path(ps))
        self.assertEqual([(s["p_min"], s["p_max"], s["nodes"]) for s in notes[0].fields["spans"]], [(ps[0], ps[-1], 3)])


class TRollupShape(unittest.TestCase):
    def test_reach_spans_become_provenance_entries(self):
        n = result.Note("material_reach", "t", {"layer": "core", "material": "fe", "range": "declared_extension",
                                                  "spans": [{"p_min": 1.0, "p_max": 2.0, "why": "w"},
                                                            {"p_min": 4.0, "p_max": 5.0, "why": "w"}]})
        r = result.range_rollup([n], {"core": "in_data"})
        self.assertEqual(r["body"], "declared_extension")
        self.assertEqual(len(result.extrapolation_of(r)), 2)
        dataclasses.replace(result.Provenance("judgment", result.SolverInfo("x")),
                            extrapolation=result.extrapolation_of(r))


if __name__ == "__main__":
    unittest.main()
