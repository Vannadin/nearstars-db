# 놀이터 v2 풀이 일꾼 — 천체 하나를 solver.solve 로 풀고 결과를 정규 JSON 으로 파일에 쓴다 (서버가 자식 프로세스로 띄움)
"""Usage: run_one.py SPEC_JSON OUT_JSON. SPEC as bodies.build reads it (preset, quick, layers, body, options).
OUT = {"type": Answer|Refusal|NoAnswer|error, "outcome": result.plain(outcome), "canonical": result.canonical(outcome),
"wall_s": float, "trials": every radius tried and its refusal (only when there is no Answer)}. The outcome is written as the solver returned it; nothing is rounded or renamed here."""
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
                    prof[lid] = {"m": [q[0] for q in pts], "r": [q[1][0] for q in pts], "P": [q[1][1] for q in pts],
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


def trials_hook(sv):
    """시도한 자유 변수 값(보통 반지름)과 저마다의 거절 이유: 이 자식 프로세스 안에서만 solve 의 solve_scalar 를 감싸, 원래
    함수의 결과를 그대로 돌려주며 마지막 호출의 trials 를 적어 둔다. 이유의 글은 solver 자신의 solve._to_refusal 이 만든다."""
    orig, box = sv.cl.solve_scalar, {}

    def wrapped(F, lo, hi, *a, **k):
        out = orig(F, lo, hi, *a, **k)
        box.update(lo=lo, hi=hi, trials=list(out.trials))
        return out
    sv.cl.solve_scalar = wrapped
    return box


def _own_scan(out, box):
    """적어 둔 마지막 훑기가 이 결과의 것인가. solve 는 한 번에 여러 번 훑을 수 있고(근이 둘이면 더 따뜻한 T_pot 풀이들이 뒤따른
    뒤 처음 거절 solve.two_roots 를 돌려줌) 그때 마지막 훑기는 남의 것이라, 결과 자신의 evidence 와 맞을 때만 쓴다."""
    ev, xs = out.evidence, {t.x for t in box["trials"]}
    if getattr(out, "id", None) == "solve.two_roots":
        return False
    if ev.get("scan") is not None:
        return {row[0] for row in ev["scan"]} == xs
    if getattr(out, "id", None) == "solve.no_bracket":
        return (ev["x_lo"], ev["x_hi"]) == (box["lo"], box["hi"])
    return ev.get("x") in xs if ev.get("x") is not None else type(out).__name__ == "NoAnswer"


def _trials(sv, box, body, out):
    """trials_hook 이 적어 둔 것을 작은 값부터: {x, F, kind, id, material, p, t, text}. 이 결과의 훑기가 없었으면 None."""
    if not box or not _own_scan(out, box):
        return None
    rows = []
    for t in sorted(box["trials"], key=lambda t: t.x):
        row = {"x": t.x, "F": t.F, "kind": t.kind}
        if t.stop is not None:
            try:
                m = sv._to_refusal(t.stop, f"{body.name}.solve", t.x, body.closure.kind, "scan")
                ev = m.evidence
                row.update(id=getattr(m, "id", None) or getattr(m, "reason", None), text=m.text,
                           material=ev.get("material_id") or ev.get("material"), t=ev.get("t"),
                           p=ev.get("bound") if ev.get("bound_kind") == "reached_p_outside_table" else ev.get("p"))
            except Exception as e:                      # 보기용: 글을 못 만들면 멈춘 종류만
                row.update(id=t.stop.kind, text=f"({type(e).__name__})")
        rows.append(row)
    return _clean({"lo": box["lo"], "hi": box["hi"], "closure_kind": body.closure.kind, "rows": rows})


#: 임시 우회 (보드 2-51 이 solver 에서 고쳐지면 지움): 훑기가 답을 건너뛰어, 앞 풀이가 답을 냈는데도 다음 풀이가 천체 자신의
#: 범위에서 풀리는 반지름을 하나도 못 찾을 때만, 앞 답의 반지름에서 이 비율 안을 다시 훑음. 첫 풀이에는 쓰지 않음
CORE_T_NEAR = 0.15


def _near_range(body, radius):
    import dataclasses
    c = body.closure
    lo, hi = max(c.lo, radius * (1 - CORE_T_NEAR)), min(c.hi, radius * (1 + CORE_T_NEAR))
    return dataclasses.replace(body, closure=dataclasses.replace(c, lo=lo, hi=hi)) if lo < hi else None


#: 핵 쪽 온도를 직접 정할 때: 핵 쪽 경계 온도가 선언값에서 이만큼 안에 들면 멈춤 (K), 풀이는 최대 이만큼
CORE_T_TOL_K = 0.5
CORE_T_MAX_SOLVES = 6


def with_cmb_jump(body, jump):
    """The body with Body.jumps at its core–mantle boundary set to `jump` (K, the core side hotter). solve adds it to T
    at that boundary (solve._jump); nothing else changes."""
    import dataclasses
    cmb = body.interface("cmb")
    if cmb is None:
        raise ValueError("이 천체에는 핵-맨틀 경계(cmb)가 없음")
    return dataclasses.replace(body, jumps={**dict(body.jumps), cmb.name: float(jump)})


def _q(out, key):
    return next((q.point for q in getattr(out, "quantities", ()) if q.key == key), None)


def _pass_rec(out, jump, wall):
    t_up = _q(out, "cmb_temperature")
    return {"jump": jump, "type": type(out).__name__, "id": getattr(out, "id", None),
            "cmb_t_mantle_side": t_up, "cmb_t_core_side": None if t_up is None else t_up + jump,
            "core_temperature": _q(out, "core_temperature"), "radius": _q(out, "radius"),
            "core_radius": _q(out, "core_radius"), "cmb_pressure": _q(out, "cmb_pressure"),
            "core_pressure": _q(out, "core_pressure"), "wall_s": wall}


def solve_spec(spec, live=None):
    """(outcome, warm, closure, core_t record or None, trials or None). With spec["core_t"] = {"mode": "jump"|"abs",
    "value": K} the page asks for a core-side temperature: solve once with no jump (the comparison), then with Body.jumps at the cmb.
    «abs» repeats: jump = declared − mantle-side CMB T of the last solve, until the core side is within CORE_T_TOL_K.
    Stopgap for board 2-51: a pass after the first whose own range has no solvable radius is solved once more within
    CORE_T_NEAR of the last answered radius; both solves are in the record («near» marks the second)."""
    import bodies
    from solver import solve as sv
    body, opts = bodies.build(spec)
    from solver import result
    if isinstance(body, result.Refusal):          # 전체 조성 경로: solver.validate 의 거절 그대로 (풀이 전)
        return body, None, None, None, None
    if live:
        live_hook(sv, live, body)
    box = trials_hook(sv)

    def run(b):
        box.clear()
        t0 = time.monotonic()
        got, w = sv.solve(b, opts)
        return got, w, None if type(got).__name__ == "Answer" else _trials(sv, box, b, got), time.monotonic() - t0
    ct = spec.get("core_t") or {}
    if ct.get("mode") not in ("jump", "abs"):
        out, warm, tr, _ = run(body)
        return out, warm, body.closure, None, tr
    want = float(ct["value"])
    passes = []

    def one(b, jump):
        got, w, tr, wall = run(with_cmb_jump(b, jump))
        passes.append(_pass_rec(got, jump, wall))
        passes[-1]["range"] = [b.closure.lo, b.closure.hi] if b.closure.kind == "R" else None
        passes[-1]["trials"] = tr
        return got, w, tr
    out, warm, tr = one(body, 0.0)                               # 턱 없음: 비교용
    if passes[-1]["cmb_t_mantle_side"] is None:
        return out, warm, body.closure, {"mode": ct["mode"], "value": want, "passes": passes, "stopped": "no CMB T"}, tr
    jump = want if ct["mode"] == "jump" else want - passes[-1]["cmb_t_mantle_side"]
    for _ in range(1 if ct["mode"] == "jump" else CORE_T_MAX_SOLVES - 1):
        root = passes[-1]["radius"]
        out, warm, tr = one(body, jump)
        if body.closure.kind == "R" and tr and tr["rows"] and all(t["F"] is None for t in tr["rows"]):   # 보드 2-51
            close = _near_range(body, root)
            if close is not None:
                out, warm, tr = one(close, jump)
                passes[-1]["near"] = {"frac": CORE_T_NEAR, "of": root}
        side = passes[-1]["cmb_t_core_side"]
        if ct["mode"] == "jump" or side is None or abs(side - want) <= CORE_T_TOL_K:
            break
        jump = want - passes[-1]["cmb_t_mantle_side"]
    side = passes[-1]["cmb_t_core_side"]
    rec = {"mode": ct["mode"], "value": want, "tol_k": CORE_T_TOL_K, "passes": passes, "final_jump": passes[-1]["jump"],
           "met": ct["mode"] == "jump" or (side is not None and abs(side - want) <= CORE_T_TOL_K)}
    return out, warm, body.closure, rec, tr


def old_core_state(out, material, core_cmb_t):
    """옛 엔진 노드 engine/core_state.solve 를 새 Answer 의 값 그대로 넣어 부름 (읽기만). 새 엔진의 답이 아님."""
    ins = {"core_pressure": _q(out, "core_pressure") / 1e9, "cmb_pressure": _q(out, "cmb_pressure") / 1e9,
           "core_temperature": _q(out, "core_temperature"), "cmb_temperature": _q(out, "cmb_temperature"),
           "core_material": material, "core_cmb_temperature": core_cmb_t}
    import core_state
    r = core_state.solve(**ins)
    import dataclasses as dc
    d = dc.asdict(r) if dc.is_dataclass(r) else dict(r.__dict__)
    return {"inputs": ins, "result": d}


def core_layer_of(spec):
    """The layer just below the core–mantle boundary (Body.interface("cmb").lower), or None."""
    import bodies
    body, _ = bodies.build(spec)
    cmb = getattr(body, "interface", lambda n: None)("cmb")
    return None if cmb is None else cmb.lower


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
        out, warm, clo, core_t, trials = solve_spec(spec, live)
        doc = {"type": type(out).__name__, "outcome": result.plain(out), "canonical": result.canonical(out),
               # solve() 의 둘째 반환값(닫힘의 근 x)을 그대로: 반지름을 줄 때 엔진이 찾은 값 (density_factor·S 는 Answer 값에 없음)
               "x_root": warm if isinstance(warm, (int, float)) else None,
               "closure": None if clo is None else {"kind": clo.kind, "name": clo.name, "layer": clo.layer},
               "stage": "validate" if clo is None else "solve"}
        if type(out).__name__ == "Answer":
            doc["grade"] = out.grade
        if core_t is not None:
            doc["core_t"] = core_t
        if trials is not None:
            doc["trials"] = trials
        if type(out).__name__ == "Answer" and _q(out, "core_pressure") is not None and _q(out, "cmb_temperature"):
            cl = core_layer_of(spec)
            mat = next((z.material for z in out.zones if z.layer == cl), None)
            try:
                doc["old_core_state"] = old_core_state(out, mat, None if core_t is None else
                                                       core_t["passes"][-1]["cmb_t_core_side"])
            except Exception as e:                # 옛 노드가 실패해도 새 답은 그대로
                doc["old_core_state"] = {"error": f"{type(e).__name__}: {e}"}
    except Exception:
        doc = {"type": "error", "text": traceback.format_exc()}
    doc["wall_s"] = time.monotonic() - t0
    Path(sys.argv[2]).write_text(json.dumps(doc, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
