# oracle 이 실제로 import·open 하는 engine/ 파일 목록을 추적으로 만드는 도구 — solver/oracle_engine_files.txt 생성, C 확장·하위 프로세스 조사 (closure-split 설계 ac5e2e68 §3)
"""Generate solver/oracle_engine_files.txt: the engine/ paths the oracle process imports or opens.

Each run in RUNS is one fresh process with an audit hook installed before any solver import; it calls run_oracle.one the
way test_run_oracle and the oracle runs do, then reports: the engine/ files in sys.modules, the engine/ paths opened
(the «open» event), every subprocess spawned (the «subprocess.Popen» event, with its argv), and every C extension module
loaded (a reader that could open files itself, unseen by the hook). The list is the union over RUNS, minus OUTPUT_ONLY
modules. Its header names the runs, the tree and this tool's blob.

usage: python -m solver.tools.oracle_trace [--write] [--survey OUT.json]
"""
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
LIST = REPO / "solver" / "oracle_engine_files.txt"

#: (body, state, chain, materials, silicate_records): the bodies and switches test_run_oracle runs, and the oracle's own
#: --legacy-materials and --silicate-records on/off
RUNS = (
    ("engine/bodies/earth.yaml", "declared", True, "registry", None),
    ("engine/bodies/earth.yaml", "declared", True, "legacy", False),
    ("engine/bodies/earth.yaml", "declared", True, "registry", True),
    ("engine/bodies/earth.yaml", 2093.0, False, "registry", None),
    ("engine/bodies/mars.yaml", "declared", True, "registry", None),
    ("engine/bodies/venus.yaml", "declared", True, "registry", None),
    ("engine/bodies/dante_fixture.yaml", "declared", True, "registry", None),
    ("engine/bodies/dante_fixture.yaml", 1600.0, True, "registry", None),
    ("engine/bodies/alpha_centauri_a_b.yaml", "declared", True, "registry", None),
)

#: The outcome each run must end in, by RUNS index: «answer», or the refusal id a declared input refusal gives. A list
#: traced on any other path (a stale fall set's material_registry refusal, say) shows only the reads up to that stop,
#: so it is not evidence for the run and must not be pinned (directing 12-12, after run 3 refused at every tip since the
#: split: the pin at 36c7ef1a was traced on a refusal path for the silicate run).
EXPECT = ("answer", "answer", "answer", "answer", "answer", "answer", "answer",
          "refusal input.cross_field", "refusal input.composition_undeclared")


def outcome_word(t) -> str:
    return "answer" if t["outcome"] == "answer" else f'{t["outcome"]} {t.get("refusal_id")}'


def off_path(per) -> list:
    """Runs whose outcome is not EXPECT's, as «run → got (expected …)» lines; empty when every run is on its path."""
    assert len(EXPECT) == len(RUNS)
    return [f"{p['run']} → {outcome_word(p)} (expected {e})" for p, e in zip(per, EXPECT) if outcome_word(p) != e]

_CHILD = r"""
import json, os, sys
ROOT = sys.argv[1]
ENG = os.path.join(ROOT, "engine") + os.sep
SEEN = {"open": set(), "spawn": [], "probe": set(), "listing": set(), "missing_open": set()}
def rel(x):
    x = os.fsdecode(x)
    p = os.path.realpath(x if os.path.isabs(x) else os.path.join(os.getcwd(), x))
    return os.path.relpath(p, ROOT).replace(os.sep, "/") if (p + os.sep).startswith(ENG) or p.startswith(ENG) else None
def hook(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        p = os.path.realpath(os.fsdecode(args[0]) if os.path.isabs(os.fsdecode(args[0]))
                             else os.path.join(os.getcwd(), os.fsdecode(args[0])))
        if p.startswith(ENG):
            SEEN["open"].add(os.path.relpath(p, ROOT).replace(os.sep, "/"))
    elif event in ("os.listdir", "os.scandir", "glob.glob", "glob.glob/2") and args and args[0] is not None:
        r = rel(args[0]) if isinstance(args[0], (str, bytes, os.PathLike)) else None
        if r:
            SEEN["listing"].add(f"{event} {r}")
    elif event == "subprocess.Popen":
        SEEN["spawn"].append([os.fsdecode(a) for a in (args[1] or [])] if len(args) > 1 and args[1] else [str(args[0])])
sys.addaudithook(hook)
# existence checks (directing 12-12, r2's point): pathlib's exists/is_file/is_dir/stat call os.stat; importlib binds
# posix.stat itself, so imports stay out. A probe that finds nothing is recorded as missing.
_stat, _lstat = os.stat, os.lstat
def _wrap(f):
    def g(path, *a, **k):
        r = None
        if isinstance(path, (str, bytes, os.PathLike)) and not isinstance(path, int):
            x = os.path.abspath(os.fsdecode(path))      # abspath: no stat, so no recursion through the wrapper
            r = os.path.relpath(x, ROOT).replace(os.sep, "/") if x.startswith(ENG) else None
        try:
            out = f(path, *a, **k)
        except FileNotFoundError:
            if r:
                SEEN["probe"].add(r + " (absent)")
            raise
        if r:
            SEEN["probe"].add(r)
        return out
    return g
os.stat, os.lstat = _wrap(_stat), _wrap(_lstat)
sys.path.insert(0, ROOT)
import dataclasses
from solver import context, run_oracle as ro
body, state, chain, materials, silicate = json.loads(sys.argv[2])
opt = context.Options(materials=materials)
if silicate is not None:
    opt = dataclasses.replace(opt, silicate_records=silicate)
rec = ro.one(body, state, opt, chain=chain)
mods, ext = set(), set()
for m in list(sys.modules.values()):
    f = getattr(m, "__file__", None)
    if not f:
        continue
    rf = os.path.realpath(f)
    if rf.startswith(ENG):
        mods.add(os.path.relpath(rf, ROOT).replace(os.sep, "/"))
    if rf.endswith((".so", ".pyd", ".dylib")):
        ext.add(m.__name__)
print("TRACE " + json.dumps({"modules": sorted(mods), "opens": sorted(SEEN["open"]), "spawn": SEEN["spawn"],
                             "probe": sorted(SEEN["probe"]), "listing": sorted(SEEN["listing"]),
                             "ext": sorted(ext), "outcome": rec["outcome_kind"],
                             "refusal_id": (rec.get("refusal") or {}).get("id")}))
"""


def trace_one(run):
    env = dict(os.environ, PYTHONPATH=str(REPO), PYTHONDONTWRITEBYTECODE="1")
    got = subprocess.run([sys.executable, "-B", "-c", _CHILD, str(REPO), json.dumps(run)], capture_output=True,
                         text=True, env=env, cwd=str(REPO))
    line = [x for x in got.stdout.splitlines() if x.startswith("TRACE ")]
    if got.returncode != 0 or not line:
        raise SystemExit(f"STOP: trace of {run} failed (rc {got.returncode}): {got.stderr[-2000:]}")
    return json.loads(line[-1][6:])


def build():
    sys.path.insert(0, str(REPO))
    from solver import fall_sets as fs
    per, files = [], set()
    for run in RUNS:
        t = trace_one(run)
        per.append({"run": run, **t})
        files |= set(t["modules"]) | set(t["opens"])
    files = sorted(f for f in files if not fs.output_only(f) and (REPO / f).is_file()
                   and "/__pycache__/" not in f)
    return files, per


def tool_blob():
    return subprocess.run(["git", "-C", str(REPO), "hash-object", str(Path(__file__).resolve())], capture_output=True,
                          text=True, check=True).stdout.strip()


def render(files):
    tree = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    head = ["# oracle_engine_files: the engine/ paths the oracle imports or opens (closure-split design ac5e2e68 §3)",
            f"# generated by solver/tools/oracle_trace.py blob {tool_blob()} at tree {tree}",
            "# runs: " + "; ".join(f"{b} {s} chain={c} materials={m} silicate={si}" for b, s, c, m, si in RUNS),
            "# OUTPUT_ONLY modules dropped. A body or switch outside these runs that reads an unlisted file reads False."]
    return "\n".join(head + files) + "\n"


def main(argv):
    files, per = build()
    if "--survey" in argv:
        Path(argv[argv.index("--survey") + 1]).write_text(json.dumps(per, indent=1) + "\n", encoding="utf-8")
    text = render(files)
    bad = off_path(per)
    if bad:
        sys.stderr.write("STOP: oracle_trace — a run ended off its expected path, so the trace is not evidence for it "
                         "and no list is produced:\n  " + "\n  ".join(bad) + "\n")
        return 2
    if "--write" in argv:
        LIST.write_text(text, encoding="utf-8")
    sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
