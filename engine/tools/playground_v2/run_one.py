# 놀이터 v2 풀이 일꾼 — 천체 하나를 solver.solve 로 풀고 결과를 정규 JSON 으로 파일에 쓴다 (서버가 자식 프로세스로 띄움)
"""Usage: run_one.py SPEC_JSON OUT_JSON. SPEC as bodies.build reads it (preset, quick, layers, body, options).
OUT = {"type": Answer|Refusal|NoAnswer|error, "outcome": result.plain(outcome), "canonical": result.canonical(outcome),
"wall_s": float}. The outcome is written as the solver returned it; nothing is rounded or renamed here."""
import json
import os
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))


def _thin(seq, n=160):
    k = max(1, len(seq) // n)
    out = list(seq[::k])
    if seq and out[-1] is not seq[-1]:
        out.append(seq[-1])
    return out


def _clean(o):
    import math
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o if isinstance(o, (int, str, bool, type(None))) else None


def live_hook(sv, path, body):
    """실시간 보기: 이 자식 프로세스 안에서만 solve.inward(패스 하나)를 감싸, 원래 함수를 부르고 그 결과를 그대로 돌려주며
    PassOut 의 x·F·R·경계·프로필을 줄 하나씩 파일에 적는다. 결과 객체는 읽기만 한다 (selfcheck 가 바이트 동일로 확인)."""
    orig = sv.inward
    layers = [{"id": l.id, "role": l.role, "material": l.material} for l in body.layers]
    n = [0]
    fh = open(path, "a", encoding="utf-8")
    fh.write(json.dumps({"layers": layers}) + "\n")
    fh.flush()

    def wrapped(*a, **k):
        got = orig(*a, **k)
        n[0] += 1
        try:
            x = a[2] if len(a) > 2 else k.get("x")
            if isinstance(got, sv.PassOut):
                prof = {}
                for lid, pth in got.profiles.items():
                    pts = _thin(pth)
                    prof[lid] = {"r": [q[1][0] for q in pts], "P": [q[1][1] for q in pts],
                                 "T": [q[1][3] for q in pts] if len(pts[0][1]) > 3 else []}
                rec = {"pass": n[0], "x": x, "F": got.F, "R": got.R,
                       "boundaries": [[b[0], b[3]] for b in got.boundaries], "profiles": prof}
            else:
                rec = {"pass": n[0], "x": x, "stop": type(got).__name__}
            fh.write(json.dumps(_clean(rec)) + "\n")
            fh.flush()
        except Exception as e:                      # 보기용 기록이 실패해도 풀이는 그대로
            fh.write(json.dumps({"pass": n[0], "hook_error": str(e)[:200]}) + "\n")
            fh.flush()
        return got
    sv.inward = wrapped


def solve_spec(spec, live=None):
    import bodies
    from solver import solve as sv
    body, opts = bodies.build(spec)
    from solver import result
    if isinstance(body, result.Refusal):          # 전체 조성 경로: solver.validate 의 거절 그대로 (풀이 전)
        return body, None, None
    if live:
        live_hook(sv, live, body)
    out, warm = sv.solve(body, opts)
    return out, warm, body.closure


def main():
    spec = json.loads(Path(sys.argv[1]).read_text())
    t0 = time.monotonic()
    try:
        import bodies
        from solver import result
        try:
            bodies.build(spec)
        except ValueError as e:                # solver 자신의 천체 형식 검사(body.py 등)가 거절: 풀이 전 단계
            doc = {"type": "BodyRejected", "text": str(e), "wall_s": time.monotonic() - t0}
            Path(sys.argv[2]).write_text(json.dumps(doc, ensure_ascii=False))
            return
        live = None if os.environ.get("PG2_LIVE", "1") == "0" else sys.argv[2] + ".live"
        out, warm, clo = solve_spec(spec, live)
        doc = {"type": type(out).__name__, "outcome": result.plain(out), "canonical": result.canonical(out),
               # solve() 의 둘째 반환값(닫힘의 근 x)을 그대로: 반지름을 줄 때 엔진이 찾은 값 (density_factor·S 는 Answer 값에 없음)
               "x_root": warm if isinstance(warm, (int, float)) else None,
               "closure": None if clo is None else {"kind": clo.kind, "name": clo.name, "layer": clo.layer},
               "stage": "validate" if clo is None else "solve"}
        if type(out).__name__ == "Answer":
            doc["grade"] = out.grade
    except Exception:
        doc = {"type": "error", "text": traceback.format_exc()}
    doc["wall_s"] = time.monotonic() - t0
    Path(sys.argv[2]).write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
