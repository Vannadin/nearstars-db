# package_pins 시험 — 심은 틀린 고정값·없는 패키지·SeaFreeze 고정값 둘은 이름 대고 rc 1, check.sh 머리는 rc 2 로 단계 하나도 안 띄움 (pkgpin 등록 A2–A5′)
"""GATE_PY -B scripts/test_package_pins.py   (artifacts c8-joblist pc/pkgpin/registration.frozen.md 999f5dc6)

A2–A4 drive scripts/package_pins.check with the real material_library hash code and a planted pin set or a patched
find_spec. A5′ runs check.sh's own head, from its first line through the package-pin block, with GATE_PY a stub dir
whose python3 runs the real interpreter but answers package_pins.py with a wrong-pin line and rc 1; `step` is defined
after the head to record any start. The true-pin control runs the same head with the real GATE_PY."""
import importlib.util
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
import package_pins  # noqa: E402
from solver import material_library as ml  # noqa: E402

END = '  echo "  [FAIL] package trees not the pins: '


class Script(unittest.TestCase):
    def setUp(self):
        self.true = package_pins.pins(ml)

    def test_a1_true_pins_pass(self):
        rc, lines = package_pins.check(ml, self.true)
        self.assertEqual(rc, 0, lines)
        self.assertEqual([x.split()[2] for x in lines], ["SeaFreeze", "mlbspline", "lbftd"])
        for x in lines:
            name, sha = x.split()[2:4]
            self.assertEqual({sha}, self.true[name])
            self.assertTrue(x.endswith(" OK"))

    def test_a2_one_wrong_pin_is_named_and_the_others_stay_ok(self):
        for name in self.true:
            want = {**self.true, name: {"0" * 64}}
            rc, lines = package_pins.check(ml, want)
            self.assertEqual(rc, 1)
            hit = [x for x in lines if x.split()[2] == name][0]
            self.assertIn("NOT THE PIN " + "0" * 64, hit)
            self.assertEqual(len([x for x in lines if x.endswith(" OK")]), 2, lines)

    def test_a3_missing_package_is_named(self):
        real = importlib.util.find_spec
        with mock.patch.object(importlib.util, "find_spec", side_effect=lambda n, *a: None if n == "lbftd" else real(n, *a)):
            rc, lines = package_pins.check(ml, self.true)
        self.assertEqual(rc, 1)
        self.assertIn("package tree lbftd lbftd is not installed", lines)

    def test_a4_two_seafreeze_pins_fail(self):
        import yaml
        rec = yaml.safe_load((ROOT / "solver/materials/h2o.yaml").read_text(encoding="utf-8"))
        lib = [p for p in rec["phases"] if p["eos"].get("form") == "library"]
        lib[0]["eos"]["library"]["sha256"] = "f" * 64
        want = package_pins.pins(ml, rec)
        self.assertEqual(len(want["SeaFreeze"]), 2)
        rc, lines = package_pins.check(ml, want)
        self.assertEqual(rc, 1)
        self.assertIn("NOT THE PIN", [x for x in lines if x.split()[2] == "SeaFreeze"][0])


    def test_a4c_a_pin_set_without_three_names_fails(self):
        want = {k: v for k, v in self.true.items() if k != "lbftd"}
        rc, lines = package_pins.check(ml, want)
        self.assertTrue(all(x.endswith(" OK") for x in lines), lines)
        self.assertEqual(rc, 1)


def head() -> str:
    lines = (ROOT / "scripts" / "check.sh").read_text(encoding="utf-8").splitlines(keepends=True)
    i = next(k for k, x in enumerate(lines) if x.startswith(END))
    end = next(k for k in range(i, len(lines)) if lines[k].strip() == "fi")
    return "".join(lines[:end + 1]) + 'step() { echo "$1" >> "$STEPS_FILE"; }\nstep first true\necho "HEAD-OK"\n'


def run_head(gate_py: str, d: Path):
    (d / "head.sh").write_text(head(), encoding="utf-8")
    steps = d / "steps"
    env = {**os.environ, "GATE_PY": gate_py, "STEPS_FILE": str(steps)}
    r = subprocess.run(["bash", str(d / "head.sh")], cwd=ROOT, env=env, capture_output=True, text=True)
    return r, (steps.read_text().split() if steps.exists() else [])


class CheckShHead(unittest.TestCase):
    def test_a5_wrong_pin_stops_before_any_step(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            stub = d / "venv" / "bin" / "python3"
            stub.parent.mkdir(parents=True)
            stub.write_text('#!/bin/sh\ncase "$*" in *package_pins.py*)\n'
                            '  echo "package tree lbftd ' + "1" * 64 + ' NOT THE PIN ' + "2" * 64 + '"; exit 1;;\nesac\n'
                            f'exec "{sys.executable}" "$@"\n')
            stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
            r, steps = run_head(str(stub), d)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("  [FAIL] package trees not the pins: lbftd", r.stdout)
        self.assertEqual(steps, [])
        self.assertNotIn("HEAD-OK", r.stdout)

    def test_a5_control_true_pins_pass_the_head(self):
        with tempfile.TemporaryDirectory() as t:
            r, steps = run_head(sys.executable, Path(t))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("HEAD-OK", r.stdout)
        self.assertEqual(steps, ["first"])
        self.assertEqual(r.stdout.count(" OK\n"), 3, r.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
