# 놀이터 v2 자체 점검 — 같은 천체를 solver 직접 호출과 놀이터 일꾼(run_one.py)으로 풀어 정규 바이트가 같은지 본다
"""Run from the worktree root with the gate 3.12 python and PYTHONPATH=.:engine.
Direct side builds bodies with the solver's own test helpers (solver/tests/test_solve.earth,
solver/tests/test_surface_default.wet), not with this tool's bodies.py, so a wrong copy in bodies.py would show.
Each case solves one at a time: direct in this process, then the adapter worker as a child process."""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

CASES = [
    ("water f0.3 T300", lambda tsd, ts: tsd.wet(0.3, 300.0), {"body": "water", "inputs": {"f_ocean": 0.3, "t_top": 300.0}}),
    ("earth.yaml as declared", lambda tsd, ts: ts.earth(), {"body": "earth", "inputs": {}}),
    ("water boils (refuses)", lambda tsd, ts: tsd.wet(0.3, 450.0, p_s=1.0e5),
     {"body": "water", "inputs": {"f_ocean": 0.3, "t_top": 450.0, "p_s": 1.0e5}}),
]


def check_ref_map():
    """Every REF_KO key in index.html is a real refusal id (solver.refusals.REGISTRY), and every PREFIX_KO key is the
    prefix of at least one; a key that names no id would never show (audit 64)."""
    import re
    from solver import refusals
    page = (HERE / "index.html").read_text(encoding="utf-8")
    keys = re.findall(r"^ '([a-z_]+\.[a-z_0-9.]+)':\[", page.split("const REF_KO={", 1)[1].split("};", 1)[0], re.M)
    prefixes = re.findall(r"'([a-z_]+)':'", page.split("const PREFIX_KO={", 1)[1].split("};", 1)[0])
    ids = set(refusals.REGISTRY)
    bad = [k for k in keys if k not in ids] + [p for p in prefixes if not any(i.startswith(p + ".") for i in ids)]
    print(f"[ref map] {len(keys)} id keys, {len(prefixes)} prefixes against {len(ids)} registry ids: "
          f"{'all real' if not bad else 'NOT REAL ' + str(bad)}", flush=True)
    return bool(keys) and not bad


def main():
    if not check_ref_map():
        print("SELFCHECK FAIL")
        sys.exit(1)
    if "--map-only" in sys.argv:
        print("SELFCHECK PASS (map only)")
        return
    from solver import result, solve as sv
    from solver.tests import test_solve as ts, test_surface_default as tsd
    tmp = Path(tempfile.mkdtemp(prefix="pg2check-"))
    ok_all = True
    for i, (name, direct_body, spec) in enumerate(CASES):
        t0 = time.monotonic()
        direct, _w = sv.solve(direct_body(tsd, ts))
        t1 = time.monotonic()
        sp, out = tmp / f"s{i}.json", tmp / f"o{i}.json"
        sp.write_text(json.dumps(spec))
        subprocess.run([sys.executable, str(HERE / "run_one.py"), str(sp), str(out)], check=True)
        got = json.loads(out.read_text())
        same = got.get("canonical") == result.canonical(direct)
        line = f"[{name}] direct {type(direct).__name__} ({t1 - t0:.0f} s) | adapter {got['type']} " \
               f"({got['wall_s']:.0f} s) | canonical bytes identical: {same}"
        if isinstance(direct, result.Refusal):
            verb = got["outcome"]["text"] == direct.text and got["outcome"]["id"] == direct.id
            line += f" | refusal id {direct.id!r}, text verbatim: {verb}"
            same = same and verb
        elif isinstance(direct, result.Answer):
            qs = {(q.key, str(q.where)): q.point for q in direct.quantities}
            line += f" | {len(qs)} quantities, solve_id {direct.quantities[0].provenance.solver.solve_id[:12]}"
        print(line, flush=True)
        ok_all = ok_all and same
    print("SELFCHECK", "PASS" if ok_all else "FAIL")
    sys.exit(0 if ok_all else 1)


if __name__ == "__main__":
    main()
