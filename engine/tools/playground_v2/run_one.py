# 놀이터 v2 풀이 일꾼 — 천체 하나를 solver.solve 로 풀고 결과를 정규 JSON 으로 파일에 쓴다 (서버가 자식 프로세스로 띄움)
"""Usage: run_one.py SPEC_JSON OUT_JSON. SPEC = {"body": kind, "inputs": {...}}.
OUT = {"type": Answer|Refusal|NoAnswer|error, "outcome": result.plain(outcome), "canonical": result.canonical(outcome),
"wall_s": float}. The outcome is written as the solver returned it; nothing is rounded or renamed here."""
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def solve_spec(spec):
    import bodies
    from solver import solve as sv
    body = bodies.build(spec["body"], spec.get("inputs", {}))
    out, _warm = sv.solve(body)
    return out


def main():
    spec = json.loads(Path(sys.argv[1]).read_text())
    t0 = time.monotonic()
    try:
        from solver import result
        out = solve_spec(spec)
        doc = {"type": type(out).__name__, "outcome": result.plain(out), "canonical": result.canonical(out)}
        if type(out).__name__ == "Answer":
            doc["grade"] = out.grade
    except Exception:
        doc = {"type": "error", "text": traceback.format_exc()}
    doc["wall_s"] = time.monotonic() - t0
    Path(sys.argv[2]).write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
