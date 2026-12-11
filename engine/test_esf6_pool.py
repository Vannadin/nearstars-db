# ES-f6 풀 시험 — 표 점 깃발이 포크된 일꾼 안에서만 켜지는지(a §4.2)와, 일꾼 줄이 점마다 시작·끝으로 바로 흘러나오는지(d1)
"""ES-f6 (a) frozen §4.2 (artifacts pc/ea-esf6/prereg-a.frozen.md, blob 2ceec161) and (d) frozen §3 (prereg-d.frozen.md,
blob 65a1eeb4):
- through structure_grid._solve_raw on a real forked pool of 2 (and in-process with pool 1), a fake solve sees
  interior.TABLE_POINT[0] true; after the call it is false in the parent and in a later direct call;
- a raising point solve leaves TABLE_POINT false (the finally);
- (d1): a child process running parallel_points.solve_points on a pool of 2 with sleeping jobs writes each job's
  «점 시작» line before its «점 끝» line, the first start line reaches the parent's pipe before the slowest job ends, and
  the results come back in input order;
- (d1′, (d) post-freeze note 1): under a recorder standing in for sys.stdout, parallel_points._one writes each of its two
  lines in one write() call ending in its only newline (print() under PYTHONUNBUFFERED made two calls, and two workers
  interleaved inside a line in gate run 3 at 22e1c5a4), and a line stays under PIPE_BUF even with a long job repr; (d1) also
  fails by name when a line holds two markers."""
import os
import subprocess
import sys
import textwrap
import time
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
fails = []


def check(name, ok, detail=""):
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        fails.append(name)


import interior  # noqa: E402
import structure_grid as sg  # noqa: E402


def fake_solve(t, p_hint=None):
    if t < 0:
        raise RuntimeError("planted")
    return types.SimpleNamespace(applicable=False, reason=f"TABLE_POINT={interior.TABLE_POINT[0]}", regime=None,
                                 converged=True, notes=(), inputs={}, values={})


print("(a §4.2) the switch reaches the workers and is cleared after")
for pool in (2, 1):
    saved = sg.GRID_POOL
    sg.GRID_POOL = pool
    try:
        got = sg._solve_raw(fake_solve, [(1500.0, None, None), (1600.0, None, None), (1700.0, None, None)])
    finally:
        sg.GRID_POOL = saved
    check(f"pool {pool}: every point solve saw TABLE_POINT true", [g.reason for g in got] == ["TABLE_POINT=True"] * 3,
          str([g.reason for g in got]))
    check(f"pool {pool}: false in the parent after", interior.TABLE_POINT[0] is False)
check("a direct solve after a table build sees TABLE_POINT false", fake_solve(1.0).reason == "TABLE_POINT=False")
saved = sg.GRID_POOL
sg.GRID_POOL = 1
try:
    try:
        sg._solve_raw(fake_solve, [(-1.0, None, None)])
        raised = False
    except RuntimeError:
        raised = True
finally:
    sg.GRID_POOL = saved
check("a raising point solve leaves TABLE_POINT false", raised and interior.TABLE_POINT[0] is False)

print("(d1) worker lines reach the pipe per job, start before end, results in order")
child = textwrap.dedent(f"""
    import sys, time
    sys.path.insert(0, {str(HERE)!r})
    import parallel_points
    def fn(t, d):
        time.sleep(d)
        return t * 10
    out = parallel_points.solve_points(fn, [(1, 0.2), (2, 2.5), (3, 0.2), (4, 0.2)], 2)
    print("RESULT", out, flush=True)
""")
p = subprocess.Popen([sys.executable, "-B", "-c", child], stdout=subprocess.PIPE, text=True, env=dict(os.environ))
t0, lines = time.time(), []
for line in p.stdout:
    lines.append((time.time() - t0, line.rstrip("\n")))
p.wait()
starts = {ln.split("—")[1].split("·")[0].strip(): (i, ts) for i, (ts, ln) in enumerate(lines) if ln.startswith("점 시작")}
ends = {ln.split("—")[1].split("·")[0].strip(): (i, ts) for i, (ts, ln) in enumerate(lines) if ln.startswith("점 끝")}
check("a start and an end line for each of the 4 jobs", sorted(starts) == sorted(ends) == ["1", "2", "3", "4"],
      f"{sorted(starts)} {sorted(ends)}")
merged = [ln for _t, ln in lines if ln.count("점 시작") + ln.count("점 끝") > 1]
check("no line holds more than one «점 시작»/«점 끝» marker ((d) post-freeze note 1: a merge is named, not a lost key)",
      not merged, str(merged[:2]))
check("each job's start line comes before its end line", all(starts[k][0] < ends[k][0] for k in starts if k in ends))
first = min(ts for _i, ts in starts.values()) if starts else 99.0
check("the first start line reaches the parent before the slow job (2.5 s) ends", first < 2.0, f"{first:.2f} s")
check("results in input order", any(ln == "RESULT [10, 20, 30, 40]" for _t, ln in lines), str(lines[-1:]))
check("the child exits 0", p.returncode == 0, str(p.returncode))

print("(d1′) each worker line is one write ending in its newline ((d) post-freeze note 1: the gate run 3 interleave)")
import parallel_points  # noqa: E402
import point_lines  # noqa: E402


class _Recorder:
    """Stands in for sys.stdout and keeps every write() call as it came."""

    def __init__(self):
        self.calls = []

    def write(self, s):
        self.calls.append(s)
        return len(s)

    def flush(self):
        pass


rec, saved_out, saved_fn = _Recorder(), sys.stdout, parallel_points._FN
parallel_points._FN = lambda t: t * 10
sys.stdout = rec
try:
    got = parallel_points._one((7,))
finally:
    sys.stdout, parallel_points._FN = saved_out, saved_fn
check("a job's «점 시작» and «점 끝» lines are one write() each, each ending in its only newline",
      got == 70 and len(rec.calls) == 2 and rec.calls[0].startswith("점 시작 — 7 ") and rec.calls[1].startswith("점 끝 — 7 ")
      and all(c.endswith("\n") and c.count("\n") == 1 for c in rec.calls), repr(rec.calls))
rec.calls.clear()
parallel_points._FN = lambda t: 0
sys.stdout = rec
try:
    parallel_points._one(("x" * 2000,))
finally:
    sys.stdout, parallel_points._FN = saved_out, saved_fn
check(f"a line with a 2000-character job repr is still one write() of at most {point_lines.LINE_MAX_BYTES} + 1 bytes",
      len(rec.calls) == 2 and all(c.endswith("\n") and c.count("\n") == 1
                                   and len(c.encode()) <= point_lines.LINE_MAX_BYTES + 1 for c in rec.calls),
      str([len(c.encode()) for c in rec.calls]))

print(f"test_esf6_pool: {'모두 통과' if not fails else f'FAIL {fails}'}")
sys.exit(1 if fails else 0)
