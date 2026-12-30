# 파생 기록의 검사로, 도장이 가리키는 바로 그 생성기를 돌림 — artifacts origin/main 의 블롭을 임시 폴더에 꺼내 이 과정 안에서 실행(항목 8a·8e·8f)
"""python3 derived/generator_check.py GENERATOR [DATA ...] [--writes FILE [--bytes-on MACHINE]] [--and-test MODULE]

GENERATOR and DATA are `out_of_tree` paths of an entry. They are read from the artifacts commit that check.py's stamp reads
(origin/main as it fetched it), not from the working files of the artifacts checkout, which may be old or on another branch.
The generator runs in this process, so that the load census sees what it imports: as `python3 GENERATOR <this tree> --check`,
or with --writes as `python3 GENERATOR <scratch file>`, whose bytes must equal FILE's in this tree. With --bytes-on that is
asked on that machine alone (`Darwin-arm64`); on any other the two loaded records are compared: the same keys in the same
order, the same texts, numbers within 1e-8 relative (directing, 2026-12-14: machine differences pass). A [JUDGED] line says
which of the two it was. With --and-test the unittest target runs after it, and must run a test. rc 0 only when all of it
passes; every refusal is a STOP line that names its cause.
The [GENERATOR] line names the commit and each blob; check.py carries it into the entry's line.

Why: 8e's stamp held a generator that no longer wrote the record and could not run on the engine, from 11 to 31 Dec 2026.
Its check compared the record with the old engine and never ran the generator."""
import contextlib
import math
import os
import platform
import runpy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
#: check.py's ARTIFACTS_REFS, copied: importing check.py would load solver/ into the census. test_derived holds the two equal.
REFS = ("refs/remotes/origin-all/remotes/origin/main", "refs/remotes/origin/main")


def git(art: str, *args) -> bytes | None:
    r = subprocess.run(["git", "-C", art, *args], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def fetch(paths: list, into: Path) -> str:
    """Each path at artifacts origin/main, laid beside the generator as it is there; the [GENERATOR] line."""
    art = os.environ.get("NEARSTARS_ARTIFACTS")
    if not art or not Path(art).is_dir():
        raise SystemExit(f"STOP: NEARSTARS_ARTIFACTS={art!r} is not a checkout")
    sha = next((s.decode().strip() for s in (git(art, "rev-parse", "--verify", "-q", r + "^{commit}") for r in REFS) if s), None)
    if sha is None:
        raise SystemExit(f"STOP: no artifacts main commit in {art} ({', '.join(REFS)}): not fetched")
    blobs = []
    for p in paths:
        blob, data = git(art, "rev-parse", "--verify", "-q", f"{sha}:{p}"), git(art, "cat-file", "blob", f"{sha}:{p}")
        if blob is None or data is None:
            raise SystemExit(f"STOP: {p} is not in artifacts {sha}")
        (into / p).parent.mkdir(parents=True, exist_ok=True)
        (into / p).write_bytes(data)
        blobs.append(f"{p.rsplit('/', 1)[-1]} {blob.decode().strip()}")
    return f"[GENERATOR] artifacts {sha}: {', '.join(blobs)}"


class Said:
    """stdout, and whether anything was printed on it."""

    def __init__(self, out):
        self.out, self.any = out, False

    def write(self, s):
        self.any = self.any or bool(s.strip())
        return self.out.write(s)

    def flush(self):
        self.out.flush()


def run_generator(script: Path, args: list) -> int:
    """The generator as __main__. A traceback, or an end without a printed word, is a STOP and never a pass."""
    argv, said = sys.argv, Said(sys.stdout)
    sys.argv = [str(script), *args]
    sys.path.insert(0, str(script.parent))
    code = 0
    try:
        with contextlib.redirect_stdout(said):
            runpy.run_path(str(script), run_name="__main__")
    except SystemExit as e:
        if isinstance(e.code, str):
            said.write(e.code + "\n")
        code = 0 if e.code is None else int(e.code) if isinstance(e.code, int) else 1
    except Exception as e:                                # noqa: BLE001 — named, whatever it is
        print(f"STOP: {script.name} ended with a traceback: {type(e).__name__}: {e}")
        return 1
    finally:
        sys.argv = argv
        sys.path.remove(str(script.parent))      # what the generator added stays: its modules are loaded once
    if not said.any:
        print(f"STOP: {script.name} printed nothing (rc {code}): no verdict")
        return 1
    return code


REL = 1e-8


def record_diff(a, b, at: str = "") -> str | None:
    """The first place where two loaded records differ, or None. A number is not a text, an int not a float."""
    if type(a) is not type(b):
        return f"{at or 'the record'}: {type(a).__name__} and {type(b).__name__}"
    if isinstance(a, dict):
        if list(a) != list(b):
            return f"{at or 'the record'}: other keys, or in another order"
        return next((d for d in (record_diff(a[k], b[k], f"{at}.{k}") for k in a) if d), None)
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{at}: {len(a)} and {len(b)} items"
        return next((d for d in (record_diff(x, y, f"{at}[{i}]") for i, (x, y) in enumerate(zip(a, b))) if d), None)
    same = a == b or (isinstance(a, float) and math.isfinite(a) and math.isfinite(b) and abs(a - b) <= REL * max(abs(a), abs(b)))
    return None if same else f"{at}: {a!r} and {b!r}"


def judge_written(new: bytes, old: bytes, bytes_on: str | None) -> tuple[str | None, str]:
    """(the first difference or None, what was judged)."""
    here = f"{platform.system()}-{platform.machine()}"
    if bytes_on in (None, here):
        return (None if new == old else "other bytes"), f"the bytes, on {here}"
    import yaml
    d = record_diff(yaml.safe_load(old.decode("utf-8")), yaml.safe_load(new.decode("utf-8")))
    return d, (f"the loaded records, numbers within {REL:g} relative, on {here} (the bytes are {bytes_on}'s; here they are "
               f"{'equal too' if new == old else 'not equal'})")


def option(argv: list, name: str):
    if name not in argv:
        return None, argv
    i = argv.index(name)
    return argv[i + 1], argv[:i] + argv[i + 2:]


def main(argv: list) -> int:
    test, argv = option(argv, "--and-test")
    writes, argv = option(argv, "--writes")
    bytes_on, argv = option(argv, "--bytes-on")
    with tempfile.TemporaryDirectory() as d:
        os.environ["LOAD_CENSUS_OOT_ROOT"] = d            # the census judges a module of the generator's as if from the checkout
        line = fetch(argv, Path(d))
        script, out = Path(d) / argv[0], Path(d) / "out" / Path(writes or "none").name
        out.parent.mkdir()
        rc = run_generator(script, [str(out)] if writes else [str(REPO), "--check"])
        if rc == 0 and writes:
            if not out.is_file():
                print(f"STOP: {script.name} wrote no file")
                rc = 1
            else:
                diff, how = judge_written(out.read_bytes(), (REPO / writes).read_bytes(), bytes_on)
                line += f"; [JUDGED] {how}"
                if diff:
                    print(f"STOP: {writes} differs from what {script.name} writes: {diff[:300]}")
                    rc = 1
    print(f"{line}; rc {rc}")
    if rc == 0 and test:
        sys.path.insert(0, str(REPO))
        os.chdir(REPO)
        r = unittest.main(module=None, argv=["unittest", test], exit=False).result
        if r.testsRun <= len(r.skipped):                 # wasSuccessful() is True for no test at all
            print(f"STOP: {test} ran no test ({r.testsRun} found, {len(r.skipped)} skipped)")
            return 1
        rc = 0 if r.wasSuccessful() else 1
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
