# 게이트의 run.py 단계 래퍼 — engine/run.py 를 그대로 돌리고, 출하값 대조가 어긋나면 값마다 전체 정밀도 줄을 단계 끝에 덧붙임 (C59 노트 1)
"""Run engine/run.py exactly as `cd engine && python3 run.py <args>` does, plus one block for scripts/lane_decide.py.

    cd engine && python3 ../scripts/run_body.py bodies/mars.yaml

When run.py's `compare` returns nonzero (a red step), one line per expected key the engine produced is printed after
the comparison, in sorted key order:

             전체 정밀도: <key> 엔진 <repr(float(engine))> · 보드 <repr(float(board))>

A green step gets nothing added, so its output is byte-identical to run.py's. lane_decide judges a registered red
(scripts/gate_expected_red.yaml, row C59) on these lines (C59 pin, post-freeze note 1 §2.1). run.py stays unedited:
an edit there would move every solve_id through legacy_materials.material_bytes and stale the crust cards.

The guard refuses with exit code 3 and one stdout line «[래퍼 거절] scripts/run_body.py: <reason>» when:
- `run.compare` is missing or not callable;
- `run.main` no longer names `compare` (a rename, inline code, or a call through an alias);
- `run.main` exited with 0 or 1, or returned with no SystemExit, without the wrapped compare having run.
The line goes to stdout because the gate's serial fallback sends stderr to fd 3, not to the log. Any other exit code of
main (2 = usage) passes through unchanged.
"""
import os
import sys

REFUSAL = "[래퍼 거절] scripts/run_body.py: "


def _refuse(reason):
    print(REFUSAL + reason, flush=True)
    sys.exit(3)


if __name__ == "__main__":
    # what CPython sets for `python3 run.py`: the script's directory with symbolic links resolved (sys.path docs)
    ENGINE = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), os.pardir, "engine"))
    sys.path[0] = ENGINE
    import run

    original = getattr(run, "compare", None)
    if not callable(original):
        _refuse("run.compare 가 없거나 호출할 수 없다 — run.py 가 바뀌었으면 이 래퍼도 고친다")
    main = getattr(run, "main", None)
    if not callable(main) or "compare" not in getattr(getattr(main, "__code__", None), "co_names", ()):
        _refuse("run.main 이 compare 를 이름으로 부르지 않는다 — run.py 가 바뀌었으면 이 래퍼도 고친다")

    ran = []

    def compare(body, expected, *args, **kwargs):
        bad = original(body, expected, *args, **kwargs)
        ran.append(True)
        if bad:
            for key in sorted(expected or {}):
                got = body.get(key)
                if got is None:
                    continue
                want = expected[key]["value"]
                print(f"             전체 정밀도: {key} 엔진 {float(got)!r} · 보드 {float(want)!r}")
        return bad

    run.compare = compare
    try:
        main()
        code = None
    except SystemExit as e:
        code = e.code
        if code not in (0, 1, None):
            raise
    if not ran:
        sys.stdout.flush()
        _refuse(f"run.main 이 compare 를 부르지 않고 끝났다 (종료 {code!r})")
    sys.exit(code)
