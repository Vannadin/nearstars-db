# 시험 파일의 `if __name__ == "__main__":` 블록 뒤에 TestCase 클래스가 있으면 잡는다 — 스크립트로 돌리면 그 클래스는 안 돈다 (2-38 곁일)
"""Fail when a tracked Python file defines a unittest.TestCase class after its top-level `__main__` block.

`python file.py` runs unittest.main() where that block stands: classes defined below it are never collected, so a
hooked or counted run in script mode silently skips them (2-44's 28-file guard did, 12-19). The gate runs
`-m unittest`, which collects every class; this check keeps the two modes the same.
A class counts as a test class when one of its bases' source names TestCase (unittest.TestCase, a TestCase subclass
imported by name).
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys


def offenders(src: str) -> tuple[int | None, list[str]]:
    """(line of the first top-level __main__ block, names of TestCase classes defined after it)."""
    main, after = None, []
    for nd in ast.parse(src).body:
        if isinstance(nd, ast.If) and "__main__" in ast.unparse(nd.test):
            main = main or nd.lineno
        elif main is not None and isinstance(nd, ast.ClassDef) and any("TestCase" in ast.unparse(b) for b in nd.bases):
            after.append(nd.name)
    return main, after


def main(root: pathlib.Path) -> int:
    out = subprocess.run(["git", "ls-files", "*.py"], cwd=root, capture_output=True, text=True, check=True).stdout
    fails = 0
    files = [p for p in out.split("\n") if p]
    for p in files:
        line, after = offenders((root / p).read_text(encoding="utf-8"))
        if after:
            fails += 1
            print(f"  [FAIL] {p}: TestCase after the __main__ block (line {line}): {' '.join(after)}")
    if fails:
        print(f"  [FAIL] main_last — {fails} file(s): move the __main__ block to the end")
        return 1
    print(f"  [PASS] main_last — no TestCase class after a __main__ block · {len(files)} tracked .py files")
    return 0


if __name__ == "__main__":
    sys.exit(main(pathlib.Path(__file__).resolve().parent.parent))
