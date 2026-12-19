# check_main_last.py 의 판정 시험 — 뒤에 놓인 TestCase 는 잡고, 끝에 놓인 main·시험 아닌 클래스·main 없는 파일은 통과
import pathlib
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import check_main_last as c

HEAD = "import unittest\n"
MAIN = 'if __name__ == "__main__":\n    unittest.main()\n'
T = "class A(unittest.TestCase):\n    def test_x(self):\n        pass\n"


class Offenders(unittest.TestCase):
    def test_a_class_after_main_is_caught(self):
        self.assertEqual(c.offenders(HEAD + MAIN + T), (2, ["A"]))

    def test_main_at_the_end_passes(self):
        self.assertEqual(c.offenders(HEAD + T + MAIN)[1], [])

    def test_a_plain_class_after_main_is_not_a_test(self):
        self.assertEqual(c.offenders(HEAD + MAIN + "class B:\n    pass\n")[1], [])

    def test_a_subclass_named_testcase_counts(self):
        src = "from unittest import TestCase\n" + MAIN + "class C(TestCase):\n    pass\n"
        self.assertEqual(c.offenders(src)[1], ["C"])

    def test_no_main_block(self):
        self.assertEqual(c.offenders(HEAD + T), (None, []))

    def test_the_skip_is_real(self):
        """Control: script mode really skips the class after main, -m unittest collects it."""
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "test_tmp_ml.py"
            p.write_text(HEAD + "class Z(unittest.TestCase):\n    def test_z(self):\n        pass\n" + MAIN + T)
            script = subprocess.run([sys.executable, str(p)], capture_output=True, text=True, cwd=d).stderr
            module = subprocess.run([sys.executable, "-m", "unittest", "test_tmp_ml"], capture_output=True, text=True,
                                    cwd=d).stderr
            self.assertIn("Ran 1 test", script)
            self.assertIn("Ran 2 tests", module)


if __name__ == "__main__":
    unittest.main()
