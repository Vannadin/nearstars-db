# 물질 추가 명령 시험 — 뼈대가 스키마와 어긋나지 않고 FILL 에서 멈추는지, 검사기가 평이한 말로 고칠 법을 말하는지, 출처 등록이 목록에 들어가 인용이 읽히는지 (phase-2 impl note 3 C1–C3)
"""Impl note 3 C1–C3: the scaffold, the checker report, and source registration.

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_materials_cli
"""
import contextlib
import copy
import hashlib
import io
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

import yaml

from solver import material_registry as mr
from solver.materials import __main__ as cli
from solver.tests.test_material_registry import GOOD
from solver.yamlio import parse

KINDS = ("single", "branched", "hand_over", "table")


def structure_problems(v, section, path="record") -> list:
    """Keys the scaffold writes that the schema lacks, and required keys it leaves out (values ignored)."""
    spec = mr.SCHEMA[section]
    if not isinstance(v, Mapping):
        return [f"{path}: not a mapping"]
    out = [f"{path}.{k}: unknown" for k in v if k not in spec]
    out += [f"{path}.{k}: required, missing" for k, s in spec.items() if s.get("required") and k not in v]
    for k, x in v.items():
        s = spec.get(k)
        if s is None:
            continue
        sub = s.get("of") or (s["shape"] if s["shape"] in ("constant", "source") else None)
        if sub is None or sub not in mr.SCHEMA:
            continue
        if s["shape"] == "list":
            for i, e in enumerate(x or ()):
                out += structure_problems(e, sub, f"{path}.{k}[{i}]")
        elif s["shape"] != "mapping":
            out += structure_problems(x, sub, f"{path}.{k}")
    return out


class TScaffold(unittest.TestCase):
    def test_scaffold_matches_the_schema_and_stops_on_fill(self):
        for kind in KINDS:
            with self.subTest(kind=kind):
                raw = parse(cli.scaffold(kind, "toy"))
                self.assertEqual(structure_problems(raw, "record"), [])
                out = mr.check_record(raw, "toy.yaml")
                self.assertEqual(out.id, "material.placeholder", dict(out.evidence))

    def test_comments_come_from_the_schema(self):
        self.assertIn("the composition the record was fitted to", cli.scaffold("single", "toy"))
        self.assertGreater(len(cli.schema_comments()), 60)

    def test_a_values_list_names_its_values(self):
        """Light-grid formal step 3 note 1 n1: a `values:` list with no `of` (assemblage_read.grades) is emitted as one
        placeholder naming the allowed values, which the checker refuses as a placeholder until filled."""
        lines = []
        cli._emit("assemblage_read", "", lines, cli.schema_comments(), only=["grades"])
        self.assertEqual(len(lines), 1, lines)
        self.assertIn(f"{mr.PLACEHOLDER}: a list, each one of ['field', 'band', 'frozen']", lines[0])
        v = parse("\n".join(lines))["grades"]
        self.assertTrue(isinstance(v, str) and v.startswith(mr.PLACEHOLDER), v)

    def test_control_without_the_values_branch(self):
        """Red control: without the step-3 branch the list falls to the scalar placeholder, which names no list."""
        from solver.tests._mutants import variant
        mut = variant(cli._emit, """        elif shape == "list" and "values" in ks and not sub:   # light-grid formal step 3 §1 (r2 n1): name the values
            lines.append(f'{ind}{key}: "{mr.PLACEHOLDER}: a list, each one of {list(ks["values"])}"{tail}')
""", "")
        same, lines = variant(cli._emit), []                      # the identity copy first: names the list
        same("assemblage_read", "", lines, cli.schema_comments(), only=["grades"])
        self.assertIn("a list, each one of", "\n".join(lines))
        lines = []
        mut("assemblage_read", "", lines, cli.schema_comments(), only=["grades"])
        self.assertNotIn("a list, each one of", "\n".join(lines))

    def test_assemblage_is_refused(self):
        with self.assertRaises(SystemExit):
            cli.scaffold("assemblage", "toy")


class TCheckAndSource(unittest.TestCase):
    def _dir(self, tmp, rec, registered=True):
        d = Path(tmp)
        rows = [{"sha256": "0" * 64, "name": "toy.pdf"}] if registered else []
        (d / "sources.yaml").write_text(yaml.safe_dump({"sources": rows}), encoding="utf-8")
        (d / f"{rec['id']}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
        return d

    def _run(self, *a, **k):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cli.check(*a, **k)
        return code, buf.getvalue()

    def test_check_good_and_bad(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp, GOOD)
            code, text = self._run([d / "toy.yaml"], d, Path(tmp) / "no-cache")
            self.assertEqual((code, text.strip()), (0, "toy.yaml: loads\ntoy.yaml: generated checks and formula checks pass"))
        bad = copy.deepcopy(GOOD)
        bad["phases"][0]["edges"].pop("t_min")
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp, bad)
            code, text = self._run([d / "toy.yaml"], d)
        self.assertEqual(code, 1)
        self.assertIn("phase toy_solid: edge undeclared — edge = t_min", text)
        self.assertIn("how to fix: The stability field reaches past this window edge", text)

    def test_check_runs_the_generated_checks(self):
        """Impl note 3 C2 (P7 cold run): a record that loads but answers nowhere (no thermal model), and one whose
        formula check misses, each fail `check` with the problem and its fix."""
        cold = copy.deepcopy(GOOD)
        th = cold["phases"][0]["thermal"]
        for k in ("pressure", "sets", "phase_constants"):
            th.pop(k, None)
        th["gamma_window"] = {"p_min": 0.0, "p_max": 0.0}
        off = copy.deepcopy(GOOD)
        off["formula_checks"][0]["expected"] = 2.1e11
        for rec, word in ((cold, "answers nowhere"), (off, "formula check «K0 as printed»")):
            with self.subTest(word), tempfile.TemporaryDirectory() as tmp:
                d = self._dir(tmp, rec)
                code, text = self._run([d / "toy.yaml"], d, Path(tmp) / "no-cache")
                self.assertEqual(code, 1, text)
                self.assertIn(word, text)
                self.assertIn("how to fix:", text)

    def test_context_record_is_listed_not_walked(self):
        """Silicate Q6 (68): `check` names a context record (the basal record) and its own suite; it never builds a
        RecordView for it and never drops it silently."""
        rec = parse((mr.MATERIALS_DIR / "silicate_basal_const.yaml").read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmp:
            d = self._dir(tmp, rec)
            code, text = self._run([d / "silicate_basal_const.yaml"], d, Path(tmp) / "no-cache")
        self.assertEqual(code, 0, text)
        self.assertIn("silicate_basal_const.yaml: a context record (form layer_density)", text)
        self.assertIn("test_silicate_routes", text)

    def test_scaffold_fills_params(self):
        """P7 cold run: a cold-curve scaffold carries rho0, k0, k0p as FILL lines, not commented out."""
        text = cli.scaffold("single", "toy")
        for k in ("rho0", "k0", "k0p"):
            self.assertIn(f"        {k}: {{value: FILL", text)

    def test_add_source_registers_and_the_cite_then_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp, "paper.pdf")
            pdf.write_bytes(b"%PDF-1.4 toy paper\n")
            sha = hashlib.sha256(pdf.read_bytes()).hexdigest()
            rec = copy.deepcopy(GOOD)
            for c in [rec["formula_checks"][0]["source"], rec["phases"][0]["field"]["source"]]:
                c.update(cache="paper.pdf", sha256=sha)
            for ph in rec["phases"]:
                for blk in (ph["eos"]["params"].values(), (ph["eos"]["reference"]["p"], ph["eos"]["reference"]["t"]),
                            ph["thermal"]["pressure"].values(), ph["thermal"]["sets"][0]["constants"].values()):
                    for x in blk:
                        x["source"].update(cache="paper.pdf", sha256=sha)
            d = self._dir(tmp, rec, registered=False)
            self.assertEqual(self._run([d / "toy.yaml"], d)[0], 1)            # not yet registered
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                self.assertEqual(cli.add_source(pdf, "Toy 2026, a paper", None, d / "sources.yaml"), 0)
                self.assertEqual(cli.add_source(pdf, "Toy 2026, a paper", None, d / "sources.yaml"), 0)
            self.assertIn("already registered", buf.getvalue())
            self.assertTrue(Path(tmp, "paper.pdf.PROVENANCE.txt").exists())
            self.assertIn(sha, mr.read_manifest(d / "sources.yaml"))
            self.assertEqual(self._run([d / "toy.yaml"], d, Path(tmp) / "no-cache")[0], 0)   # the manifest is the point

    def test_add_source_never_writes_a_manifest_that_does_not_read_back(self):
        """r2 on fa438fad: with content after the sources list, the append would land in the wrong place; nothing is
        written."""
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp, "paper.pdf")
            pdf.write_bytes(b"%PDF-1.4 another toy\n")
            man = Path(tmp, "sources.yaml")
            before = "sources:\n  - {name: a.pdf, sha256: " + "1" * 64 + "}\nother: 1\n"
            man.write_text(before, encoding="utf-8")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(cli.add_source(pdf, "Toy", None, man), 1)
            self.assertEqual(man.read_text(encoding="utf-8"), before)
            self.assertFalse(Path(tmp, "paper.pdf.PROVENANCE.txt").exists())      # 68 N1: no stub either


if __name__ == "__main__":
    unittest.main()
