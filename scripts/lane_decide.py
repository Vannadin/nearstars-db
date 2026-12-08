# 바뀐 파일만 보고 차선을 고른다 — 앵커 지문을 안 쓰고, 판정하려고 코드를 돌리지도 않는다 (차선 규칙)
"""Choose the gate's lane from a diff, and print the reason.

    python3 scripts/lane_decide.py <parent-sha> <target-sha> <gate-logs-dir>

⚠ **앵커의 입력 지문을 쓰지 않는다.** 그 33 개는 얼음거인 경로뿐이라 `engine/mantle_budget.py` 도
`engine/tools/c51_regimes.py` 도 그 목록에 없다 — 어젯밤 적분 방향을 뒤집은 커밋이 지문으로는
«같음» 이었고, quick 여덟에는 그 시험이 없다 (감사석 반례). 그래서 경계는 **diff** 다.

⚠ **import 하지 않는다.** 판정하려고 판정 대상 모듈을 실행하면 부작용을 사는 셈이고, `compile()`
만으로 충분하다 — 리터럴 기본값은 감싸는 코드 객체의 상수이고(`MAKE_FUNCTION` 앞의 `LOAD_CONST`),
리터럴이 아니면 그 계산식 자체가 코드다. 실측: `b=0.5 → 0.6` 은 해시를 움직이고 주석만 더한 사본은
안 움직인다.
"""
from __future__ import annotations

import datetime
import hashlib
import math
import pathlib
import re
import subprocess
import sys
import types

#: 바뀌면 **무조건 full**. 게이트 자신·선언·엔진이 읽는 데이터다.
ALWAYS_FULL = re.compile(
    r"(^scripts/.*\.sh$)|(^engine/chain\.yaml$)|(^engine/requirements\.txt$)"
    r"|(^engine/ice_giant_anchor\.json$)|(^engine/bodies/.*\.(yaml|json)$)"
    r"|(^engine/.*\.(yaml|json|csv|tsv|txt)$)|(^scripts/.*\.py$)"
    r"|(^scripts/gate_expected_red\.yaml$)|(^scripts/verdict_reads_baseline\.json$)")   # 판정 읽기 기준표(착지 3) — 손으로 올린 기준표가 quick 을 못 탄다
#: 기대 빨강 목록 (C128) — 이 칸과 정확히 같은 빨강만 있는 `rc≠0` full 을 인정한다.
EXPECTED_RED = pathlib.Path(__file__).with_name("gate_expected_red.yaml")
#: 산문·미러·생성 페이지. 계산에 안 들어간다.
PROSE = re.compile(r"(\.md$)|(^ko/)|(^docs/)|(^plans/)|(^phase4/.*\.md$)"
                   r"|(^engine/chain-explorer\.html$)")


def _sh(*args: str) -> str:
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def code_digest(blob: bytes, name: str) -> str:
    """코드 객체의 정규 해시 — 주석·빈 줄·docstring 의 **위치**는 안 잡고, 상수·바이트코드는 잡는다.

    ⚠ **docstring 의 내용이 바뀌면 코드 객체가 움직인다** — docstring 은 `co_consts` 의 상수라
    `repr(k)` 에 그대로 들어간다 (감사석 픽스처 2026-09-18: `+주석` SAME · 빈 줄 SAME ·
    모듈 docstring 변경 MOVED · 함수 docstring 변경 MOVED). 이 레포는 산문을 docstring 에 쓰므로
    「산문만 고친 코드 커밋」의 대부분이 **full** 이다. 주석으로 옮겨 적으면 quick 을 탄다.
    """
    def walk(c: types.CodeType) -> str:
        parts = [c.co_name, c.co_argcount, c.co_kwonlyargcount, tuple(c.co_varnames)]
        for k in c.co_consts:
            parts.append(walk(k) if isinstance(k, types.CodeType) else repr(k))
        parts.append(c.co_code.hex())
        return "|".join(map(str, parts))
    return hashlib.sha256(walk(compile(blob, name, "exec")).encode()).hexdigest()[:16]


def _via_also() -> set[str]:
    import gate_step_inputs
    return gate_step_inputs.via_also()


def classify(parent: str, target: str, passed: list[str] | None = None) -> tuple[str, list[str], int]:
    """`passed` (선택) 에 통과시킨 경로를 모은다 — C136 의 also 가 그 경로로 단계를 고른다."""
    # ⚠ **상태까지 읽는다** — 더해지거나 지워지거나 이름이 바뀐 `.py` 는 비교할 짝이 없다.
    rows = [l for l in _sh("git", "diff", "--name-status", f"{parent}..{target}").split("\n") if l]
    if not rows:
        # ⚠ 이유 줄이 아니라 **바뀐 파일 수**가 0 이다 — 이유 목록 길이로 세면 여기서 1 이 찍힌다.
        return "quick", [], 0
    reasons: list[str] = []
    verdict = "quick"
    for row in rows:
        cols = row.split("\t")
        status, path = cols[0], cols[-1]
        if status[:1] in ("A", "D", "R") and path.endswith(".py"):
            reasons.append(f"{path} {status} — 새/지워진/이름바뀐 코드는 잰 적이 없다 → **full**")
            verdict = "full"
            continue
        if PROSE.search(path):
            reasons.append(f"{path} 산문/미러/생성물 → 통과")
            if passed is not None:
                passed.append(path)
            continue
        if path in _via_also():
            # C149: a data file only gate-only modules read — its declared readers run in `also`
            reasons.append(f"{path} 게이트 전용 데이터 (gate_data_via_also.txt) → 통과, 읽는 단계는 also")
            if passed is not None:
                passed.append(path)
            continue
        if ALWAYS_FULL.search(path):
            reasons.append(f"{path} 게이트·선언·데이터 → **full**")
            verdict = "full"
            continue
        if path.endswith(".py"):
            try:
                a = _sh("git", "show", f"{parent}:{path}")
                b = _sh("git", "show", f"{target}:{path}")
            except subprocess.CalledProcessError:
                reasons.append(f"{path} 한쪽에만 있음 → **full**")
                verdict = "full"
                continue
            if code_digest(a.encode(), path) == code_digest(b.encode(), path):
                reasons.append(f"{path} 코드 객체 동일(주석 전용) → 통과")
                if passed is not None:
                    passed.append(path)
            else:
                reasons.append(f"{path} 코드 객체 다름(docstring 내용 포함) → **full**")
                verdict = "full"
            continue
        reasons.append(f"{path} 분류 없음 → **full**")
        verdict = "full"
    return verdict, reasons, len(rows)


def _step_range(lines: list[str], step: str) -> list[str] | None:
    """단계 X 의 구간 — `[COST] X —` 줄에서 위로 올라가 처음 만나는 `[STEP]`/`[COST]` 줄 바로 다음부터
    `[COST] X —` 줄까지 (C128 §1.2). 풀 단계는 부모가 `_pool_drain` 에서 자기 로그를 `cat` 한 번에
    붙이고 `[STEP]` 은 띄울 때 따로 찍으므로, `[STEP] X` 부터 세면 남의 출력이 섞인다.
    `[COST] X` 가 없으면 None (구간을 못 정함 → 불인정)."""
    head = f"[COST] {step} —"
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith(head):
            j = i - 1
            while j >= 0 and not re.match(r"\s*\[(STEP|COST)\]", lines[j]):
                j -= 1
            return lines[j + 1:i + 1]
    return None


#: kind table_triggers (SG-MARS-HOLD-ENGINE, ES-f6 note 3 §3.1): each step's mars.json FAIL form, bound to that step
TABLE_TRIGGER_FORMS = {
    "structure_grid.py --check": re.compile(r"^\[FAIL\] (\S+) — 데이터 방아쇠 (\[.*\]) 가 움직였다 — "),
    "test_structure_grid.py": re.compile(r"^\[FAIL\] (\S+) — 방아쇠 그대로 — 구조 표가 낡았다 — 방아쇠 (\[.*\]) 가 움직였다\. "),
}


def _step_bounds(lines: list[str], step: str):
    """`_step_range` as (first, last) line indices, or None."""
    head = f"[COST] {step} —"
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].strip().startswith(head):
            j = i - 1
            while j >= 0 and not re.match(r"\s*\[(STEP|COST)\]", lines[j]):
                j -= 1
            return j + 1, i
    return None


def _trigger_set(text):
    import ast
    try:
        v = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return None
    return set(v) if isinstance(v, list) and all(isinstance(x, str) for x in v) else None


def _table_trigger_rows(lines, table, notes):
    """(claimed FAIL line indices, None) or (None, why): every FAIL line in a table_triggers row's step ranges must be
    the step's own form naming the row's table and exactly its trigger set, or the step's exit line when that range
    also holds the form line. An exit line with no form line in its range is 불인정 (r2 B1)."""
    claimed = set()
    for row in (r for r in table if r.get("kind") == "table_triggers"):
        hit = False
        for st in row["steps"]:
            b = _step_bounds(lines, st)
            if b is None:
                continue
            form = TABLE_TRIGGER_FORMS.get(st)
            exits, forms = [], []
            for i in range(b[0], b[1] + 1):
                t = lines[i].strip()
                if not t.startswith("[FAIL]"):
                    continue
                if t == f"[FAIL] {st} — 비0 종료 (이 단계가 fail=1 을 세웠다)":
                    exits.append(i)
                    continue
                m = form.match(t) if form else None
                if m and m.group(1) == row["table"] and _trigger_set(m.group(2)) == set(row["triggers"]):
                    forms.append(i)
                    continue
                return None, f"{row['id']} — {st} 구간에 기대 밖 FAIL: {t[:90]} → 불인정"
            # r2 B1 (3b 8a2b9cf9): the exit line is the row's only when the step's own form line is in the same range;
            # an exit-only range (a crash, a traceback) is not the hold's red
            if exits and not forms:
                return None, f"{row['id']} — {st} 구간에 종료 줄만 있고 방아쇠 줄이 없음 (죽은 단계?) → 불인정"
            claimed.update(exits)
            claimed.update(forms)
            hit = hit or bool(forms)
        if hit:
            notes.append(f"기대 빨강 {row['id']} 만 있음 → 인정")
    return claimed, None


UNWIRED_LINE = re.compile(r"^\[FAIL\] 안 엮인 시험 (\S+)$")
DEADLINE_LINE = re.compile(r"^\[FAIL\] pool_barrier_deadline — 살아 있지만 조용한 워커 (\d+) 개를 \d+ s 기다렸다 \(천장 \d+ s\)\.$")
#: check.sh's machine line, printed once right after GATE START (C134): `echo "  [기록] gate_machine: $GATE_MACHINE"`
GATE_MACHINE_LINE = re.compile(r"^\[기록\] gate_machine: (\S+)$")
#: the row kinds that may carry `machine` (slow-test job, post-freeze note 2 A): a row bound to one machine's output
MACHINE_KINDS = ("exact_lines", "pool_deadline")


def _gate_machines(lines: list[str]) -> list[str]:
    """every machine key the log's gate_machine lines name, in order (one line in a check.sh log since C134)"""
    return [m.group(1) for m in (GATE_MACHINE_LINE.match(l.strip()) for l in lines) if m]


def _machine_of(lines: list[str], table: list[dict]):
    """(machine key or None, why or None) for a log judged against `table` (note 2 A, fail-closed):
    - a row with `machine` on a kind outside MACHINE_KINDS, a `machine` that is not a non-empty string, or an
      exact_lines row with `machine` and no `step` → why;
    - while any row has `machine`: no gate_machine line, or more than one → why;
    - otherwise the one key (or None when the log has none and no row is keyed)."""
    keyed = [r for r in table if "machine" in r]
    for r in keyed:
        kind = r.get("kind", "step_mismatch")
        if kind not in MACHINE_KINDS:
            return None, f"{r.get('id')} — machine 은 {'/'.join(MACHINE_KINDS)} 칸에만 (이 칸은 {kind}) → 불인정"
        if not isinstance(r["machine"], str) or not r["machine"].strip():
            return None, f"{r.get('id')} — machine 이 빈 값이거나 문자열이 아님 ({r['machine']!r}) → 불인정"
        if kind == "exact_lines" and not r.get("step"):
            return None, f"{r.get('id')} — machine 이 있는 exact_lines 칸에 step 이 없음 → 불인정"
    keys = _gate_machines(lines)
    if keyed and len(keys) != 1:
        return None, f"gate_machine 줄 {len(keys)} 개 — 기계 키 칸({', '.join(r['id'] for r in keyed)})을 못 가림 → 불인정"
    return (keys[0] if keys else None), None


def _machine_tag(key) -> str:
    """the machine field every «가 초록» note carries (note 2 B)"""
    return f"gate_machine {key}" if key else "gate_machine 없음"


#: kind exact_lines (directing 12-03, owner «제안대로»): the clock and wall-time fields of a line, which move run to run
EXACT_CLOCK = re.compile(r"\b\d{2}:\d{2}:\d{2}\b")
EXACT_WALL = re.compile(r"\b\d+(?:\.\d+)? s\b")


def exact_norm(line: str) -> str:
    """A log line as an `exact_lines` row compares it: stripped, every HH:MM:SS → «HH:MM:SS», every «<n> s» → «N s»."""
    return EXACT_WALL.sub("N s", EXACT_CLOCK.sub("HH:MM:SS", line.strip()))


#: unittest writes one progress mark per test (. F E s x u) to stderr with no newline. In the gate both streams go to one
#: file unbuffered (check.sh: PYTHONUNBUFFERED=1, `2>&1`), so a test's own print lands on the marks' physical line:
#: «......  [FAIL] today's read steps …» (job 1's PC gate at 44be9f58, 12-08: three held rows' first lines, unseen as reds).
#: Only a run of progress marks at line start, directly before a [FAIL]/[RED] mark, is cut; any other prefix stays, so a
#: «[PASS] fixture … → [FAIL] …» line is still not a red.
PROGRESS_GLUE = re.compile(r"^[.FEsxu]+(?=[ \t]*\[(?:FAIL|RED)\])", re.M)


def unglue(text: str) -> str:
    """The log with unittest's progress marks cut from the front of every [FAIL]/[RED] line they ran onto."""
    return PROGRESS_GLUE.sub("", text)


def _exact_rows(lines, table, notes, key=None):
    """(claimed FAIL line indices, None) or (None, why) for the rows pinned to an exact set of lines (s4r ruling 3,
    directing 11-08):
    - kind `unwired_set` (`step`, `paths`): the «안 엮인 시험 <path>» lines must name exactly `paths` — a new unwired
      test, or a listed one now wired, is 불인정 — and then the step's exit line is claimed too;
    - kind `pool_deadline` (`live`): a pool_barrier_deadline line whose live names are exactly `live`, and each
      reaped worker's exit line «<name> — 비0 종료», are claimed. No deadline at all is a note (the row may go).
    Any other pool line (pool_incomplete, pool_reap_stuck, pool_orphan) stays unclaimed, so it is 불인정.
    A row with `machine` (note 2 A; `key` is the log's gate_machine, from `_machine_of`) is judged as above on its
    machine. Off it the row claims nothing: its step (exact_lines) must have no [FAIL]/[RED] line, and there must be
    no pool_barrier_deadline line (pool_deadline), else 불인정; when green it gives a record line, not the ⚠ note.
    So keying never widens what any machine accepts. Every ⚠ «가 초록» note names the machine (note 2 B).
    - kind `exact_lines` (`step`, `lines`): in the step's range every [FAIL]/[RED] line must be one of `lines`, and every
      one of `lines` must be in the range, both after `exact_norm`. `lines` may hold non-[FAIL] lines (a failure block's
      digits): they are required, not claimed. A range with no [FAIL]/[RED] line at all is a note (the row may go)."""
    claimed = set()
    for row in (r for r in table if r.get("kind") == "exact_lines"):
        b = _step_bounds(lines, row["step"])
        if b is None:
            return None, f"{row['id']} — {row['step']} 의 [COST] 줄 없음, 구간을 못 정함 → 불인정"
        rng = range(b[0], b[1] + 1)
        reds = [i for i in rng if re.match(r"\s*\[(FAIL|RED)\]", lines[i])]
        if "machine" in row and row["machine"] != key:
            if reds:
                return None, (f"{row['id']} — {row['machine']} 전용 칸인데 이 기계 {key} 에서 {row['step']} 구간에 "
                              f"빨강: {lines[reds[0]].strip()[:80]} → 불인정")
            notes.append(f"기대 빨강 {row['id']} 은 {row['machine']} 전용 — 이 기계 {key} 에서 초록 → 인정")
            continue
        if not reds:
            notes.append(f"⚠ 기대 빨강 {row['id']} 가 초록 ({row['step']} 에 [FAIL]/[RED] 없음 · {_machine_tag(key)}) "
                         f"— 목록에서 빼는 등록이 필요 (이 기계의 관찰)")
            continue
        want = [exact_norm(l) for l in row["lines"]]
        have = {exact_norm(lines[i]) for i in rng}
        extra = [lines[i].strip()[:90] for i in reds if exact_norm(lines[i]) not in want]
        if extra:
            return None, f"{row['id']} — {row['step']} 구간에 등록 밖 줄: {extra[0]} → 불인정"
        missing = [w[:90] for w in want if w not in have]
        if missing:
            return None, f"{row['id']} — {row['step']} 구간에 등록 줄이 없음: {missing[0]} → 불인정"
        claimed.update(reds)
        notes.append(f"기대 빨강 {row['id']} 만 있음 ({len(want)} 줄 그대로) → 인정")
    for row in (r for r in table if r.get("kind") == "unwired_set"):
        got = {UNWIRED_LINE.match(l.strip()).group(1): i for i, l in enumerate(lines) if UNWIRED_LINE.match(l.strip())}
        want = set(row["paths"])
        if set(got) != want:
            return None, (f"{row['id']} — 안 엮인 시험 {len(got)} 개 ≠ 등록 {len(want)} 개 · 새로 {sorted(set(got) - want)[:5]} · "
                          f"이제 엮임 {sorted(want - set(got))[:5]} → 불인정")
        exit_line = f"[FAIL] {row['step']} — 비0 종료 (이 단계가 fail=1 을 세웠다)"
        exits = [i for i, l in enumerate(lines) if l.strip() == exit_line]
        if want and len(exits) != 1:
            return None, f"{row['id']} — {row['step']} 종료 줄 {len(exits)} 개 → 불인정"
        claimed.update(got.values())
        claimed.update(exits)
        if want:
            notes.append(f"기대 빨강 {row['id']} 만 있음 ({len(want)} 개 그대로) → 인정")
    for row in (r for r in table if r.get("kind") == "pool_deadline"):
        live = set(row["live"])
        dl = [i for i, l in enumerate(lines) if DEADLINE_LINE.match(l.strip())]
        if "machine" in row and row["machine"] != key:
            if dl:
                return None, f"{row['id']} — {row['machine']} 전용 칸인데 이 기계 {key} 에 천장 줄이 있음 → 불인정"
            notes.append(f"기대 빨강 {row['id']} 은 {row['machine']} 전용 — 이 기계 {key} 에서 초록 → 인정")
            continue
        if not dl:
            notes.append(f"⚠ 기대 빨강 {row['id']} 가 초록 (천장에 걸린 워커 없음 · {_machine_tag(key)}) "
                         f"— 목록에서 빼는 등록이 필요 (이 기계의 관찰)")
            continue
        for i in dl:
            n = int(DEADLINE_LINE.match(lines[i].strip()).group(1))
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            names = set(nxt.split(":", 1)[1].split()) if nxt.startswith("아직 살아 있는 이름:") else None
            if names != live or n != len(live):
                return None, f"{row['id']} — 천장에 걸린 워커 {sorted(names or [])} ≠ 등록 {sorted(live)} → 불인정"
            claimed.add(i)
        for name in live:
            ex = [i for i, l in enumerate(lines) if l.strip() == f"[FAIL] {name} — 비0 종료 (이 단계가 fail=1 을 세웠다)"]
            claimed.update(ex)
        notes.append(f"기대 빨강 {row['id']} 만 있음 ({', '.join(sorted(live))}) → 인정")
    return claimed, None


#: scripts/run_body.py's block line, one per expected key the engine produced, after a red run.py step's comparison
#: (C59 pin, post-freeze note 1 §2.1 and §2.3)
FULL_LINE = re.compile(r"^\s*전체 정밀도: (\S+) 엔진 (\S+) · 보드 (\S+)\s*$")
#: a line that starts like a block line; one that is not a FULL_LINE match is refused, never skipped
FULL_HEAD = re.compile(r"^\s*전체 정밀도:")
#: a value token must be a plain decimal float literal (C59 §1 item 3, 68 H6): `float()` takes `0.500_3`, `nan` and
#: `inf`, and raises ValueError on `0.5x`, which would escape expected_red_only into full_ran_today and main
FULL_TOKEN = re.compile(r"-?\d+(\.\d+)?([eE][-+]?\d+)?")


def _real(x) -> bool:
    """a finite int or float that is not a bool (a yaml `true` is an int to isinstance)"""
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _full_pair(rng: list[str], key: str):
    """((engine, board), None) for `key` from the block lines in a step's range, or (None, reason).
    The key needs its own `[어긋남]` line in the range and exactly one block line; a block line of any key that is not
    in the exact form is a refusal too."""
    if not any(re.match(r"\s*\[어긋남\]\s+" + re.escape(key) + r"(\s|$)", l) for l in rng):
        return None, f"[어긋남] {key} 줄이 구간에 없다"
    hits = []
    for l in rng:
        if not FULL_HEAD.match(l):
            continue
        m = FULL_LINE.match(l)
        if m is None:
            return None, f"전체 정밀도 줄의 꼴이 다르다: {l.strip()[:90]}"
        if m.group(1) == key:
            hits.append(m)
    if not hits:
        return None, "전체 정밀도 줄(scripts/run_body.py) 없음"
    if len(hits) > 1:
        return None, f"전체 정밀도 줄이 {len(hits)} 개 (하나여야 한다)"
    toks = hits[0].group(2), hits[0].group(3)
    for side, t in zip(("엔진", "보드"), toks):
        if not FULL_TOKEN.fullmatch(t):
            return None, f"{side} 값 {t!r} 이 소수 리터럴이 아니다 (nan · inf · 밑줄 · 섞인 글자는 불인정)"
    return (float(toks[0]), float(toks[1])), None


def _value_check(row: dict, rng: list[str]):
    """(reason, []) to refuse, or (None, notes) to accept: a step_mismatch row with `values` (C59 pin registration, and
    its post-freeze note 1). Per registered key, from the step's block line:
    - engine: finite on both sides and |engine − registered| ≤ the row's `abs_tol`;
    - board: finite and equal to the registered value (a literal from the body's `expected:` block, so a change is an
      authored edit and needs a new registration).
    Equal to the registered pair → no note; engine moved inside abs_tol → one note naming the value and the difference.
    Everything else is a refusal: engine outside abs_tol, board changed, the block line missing, doubled or not a literal,
    any side non-finite, abs_tol missing, a bool, negative or non-finite, `values` not a mapping of [engine, board]
    pairs. Every acceptance test is written so that a NaN
    fails it (68 B1: «> band» as the refusal let a NaN through)."""
    vals = row.get("values") or {}
    if not vals:
        return None, []
    if not isinstance(vals, dict):
        return f"{row['id']} — 등록 값 values 가 키 → [엔진, 보드] 꼴이 아니다 → 불인정", []
    tol = row.get("abs_tol")
    if not _real(tol) or tol < 0:
        return f"{row['id']} — values 가 있는 칸의 abs_tol {tol!r} 이 유한한 0 이상의 수가 아니다 → 불인정", []
    notes = []
    for k, reg in sorted(vals.items()):
        if not (isinstance(reg, (list, tuple)) and len(reg) == 2):
            return f"{row['id']} {k} — 등록 값 {reg!r} 이 [엔진, 보드] 두 값이 아니다 → 불인정", []
        got, why = _full_pair(rng, k)
        if why:
            return f"{row['id']} {k} — {why} → 불인정", []
        (eng, board), (eng0, board0) = got, reg
        if not (_real(eng) and _real(eng0) and abs(eng - eng0) <= tol):
            return (f"{row['id']} {k} 엔진 {eng!r} ≠ 등록 {eng0!r} (abs_tol {tol:g}) — 값 바뀜, 칸을 다시 등록하기 전엔 "
                    f"→ 불인정"), []
        if not (_real(board) and _real(board0) and board == board0):
            return f"{row['id']} {k} 보드 {board!r} ≠ 등록 {board0!r} — 보드는 글자값 그대로여야 한다 → 불인정", []
        if eng != eng0:
            notes.append(f"⚠ {row['id']} {k} 엔진 {eng!r} (등록 {eng0!r}, 차 {eng - eng0:+.3g}, abs_tol {tol:g} 안) "
                         f"— 허용 안에서 움직임")
    return None, notes


def _value_notes(lines: list[str], table: list[dict]) -> list[str]:
    """불인정 판에서도 값 판정을 따로 찍는다 (s4r C59-NOTE-DROPPED, 지휘 11-08): 다른 빨강 뒤에서 등록 값이 말없이
    바뀌지 않게. 칸마다 `_value_check` 의 이유 한 줄, 또는 허용 안 움직임 알림."""
    out = []
    for row in table:
        if row.get("kind", "step_mismatch") != "step_mismatch" or not row.get("values"):
            continue
        rng = _step_range(lines, row["step"])
        if rng is None:
            continue
        why, notes = _value_check(row, rng)
        out += [why] if why else notes
    return out


def expected_red_only(text: str, table: list[dict]) -> tuple[bool, list[str]]:
    """`rc≠0` 로그의 **모든** `[FAIL]` 줄이 기대 칸의 단계 FAIL 줄이고, 그 단계 구간의 `[어긋남]` 키
    집합이 칸의 `mismatch_keys` 와 정확히 같을 때만 참. ⚠ `[FAIL]` 이 0 줄이면 불인정 — 빈 집합에서
    «전부가 기대 줄» 이 참이 되는 꼴을 막는다 (합성 ④). 불인정이면 이유 뒤에 값 알림(`_value_notes`)을 «참고:» 로
    붙인다 — 다른 빨강 뒤에서 등록 값이 말없이 바뀌지 않게 (s4r C59-NOTE-DROPPED). 판정 전에 unittest 진행 표시가
    붙은 빨강 줄을 떼어 낸다(`unglue`) — 모든 칸 종류와 미등록 FAIL 셈이 같은 줄을 본다."""
    text = unglue(text)
    ok, why = _expected_red_only(text, table)
    if not ok:
        why = why + [f"참고: {n}" for n in _value_notes(text.split("\n"), table) if n not in why]   # the reason itself once
    return ok, why


def _expected_red_only(text: str, table: list[dict]) -> tuple[bool, list[str]]:
    lines = text.split("\n")
    fails = [l.strip() for l in lines if re.match(r"\s*\[FAIL\]", l)]
    if not fails:
        return False, ["rc≠0 인데 [FAIL] 줄 0 → 불인정"]
    notes: list[str] = []
    key, why = _machine_of(lines, table)
    if why:
        return False, [why]
    claimed, why = _table_trigger_rows(lines, table, notes)
    if why:
        return False, [why]
    exact, why = _exact_rows(lines, table, notes, key)
    if why:
        return False, [why]
    claimed |= exact
    fails = [l.strip() for i, l in enumerate(lines) if re.match(r"\s*\[FAIL\]", l) and i not in claimed]
    steps_rows = [r for r in table if r.get("kind", "step_mismatch") == "step_mismatch"]
    for f in fails:
        row = next((r for r in steps_rows if f.startswith(f"[FAIL] {r['step']} —")
                    and f.endswith("(이 단계가 fail=1 을 세웠다)")), None)
        if row is None:
            return False, [f"기대 밖 FAIL: {f[:90]} → 불인정"]
        rng = _step_range(lines, row["step"])
        if rng is None:
            return False, [f"{row['id']} — [COST] 줄 없음, 구간을 못 정함 → 불인정"]
        if row.get("derived_entry"):
            # 파생 파일 관문 칸(sg-gate): 방아쇠 집합 대조는 derived/check.py 가 한다 — 그 구간에 이 id 의 EXPECTED RED
            # 줄이 정확히 하나 있고 «not the red» 줄이 없을 때만 인정
            tag = f"{row['derived_entry']}: EXPECTED RED, gate_expected_red.yaml id {row['id']} "
            hits = [l for l in rng if l.strip().startswith(tag)]
            if len(hits) != 1 or any("not the red gate_expected_red.yaml" in l for l in rng):
                return False, [f"{row['id']} — {row['step']} 구간에 EXPECTED RED 줄 {len(hits)} 개 → 불인정"]
            notes.append(f"기대 빨강 {row['id']} 만 있음 → 인정")
            continue
        mis = {m.group(1) for m in (re.match(r"\s*\[어긋남\]\s+(\S+)", l) for l in rng) if m}
        if mis != set(row["mismatch_keys"]):
            return False, [f"{row['id']} — 어긋남 키 {sorted(mis)} ≠ 기대 {sorted(row['mismatch_keys'])} → 불인정"]
        why, vnotes = _value_check(row, rng)
        if why:
            return False, [why]
        notes += vnotes
        notes.append(f"기대 빨강 {row['id']} 만 있음 → 인정")
    return True, notes


def _load_expected_red() -> list[dict]:
    import yaml
    return yaml.safe_load(EXPECTED_RED.read_text(encoding="utf-8")) or []


def full_ran_today(logs_dir: pathlib.Path, day: str) -> tuple[bool, list[str]]:
    """오늘 **끝난** full 게이트가 있었나 — 별도 상태 파일 없이 로그 디렉터리를 훑는다.

    세는 조건을 문장으로 (감사석 개정 1): **오늘(+0900)** · **END 줄이 있고** · **`rc=0`, 또는 기대 빨강만(C128, `expected_red_only`)** ·
    **`lane=full`** · **이 레포**(END 줄의 `isolated=` 경로나 sha 로 판별). ⚠ **END 가 없는 판은
    «미완 full 진행 중» 으로 따로 세고 «오늘 full 있었음» 으로 안 친다.**
    ⚠ **못 찾으면 full 쪽으로 실패한다** — 디렉터리가 없거나 사본이 안 옮겨졌을 때 조용히 quick
    으로 넘어가면, 안전망이 꺼진 것을 아무도 못 본다."""
    notes: list[str] = []
    if not logs_dir.is_dir():
        return False, [f"로그 디렉터리 없음 ({logs_dir}) → 안전망은 full 쪽으로 실패한다"]
    done = running = undated = 0
    table = _load_expected_red()
    for log in sorted(logs_dir.glob("gate-*.log")):
        text = log.read_text(encoding="utf-8", errors="ignore")
        end = [l for l in text.split("\n") if l.startswith("GATE END")]
        if not end:
            # ⚠ 파일 시각으로 «오늘» 을 정하지 않는다 — mtime 은 사본을 옮긴 때이기도 하다.
            start = [l for l in text.split("\n") if l.startswith("GATE START")]
            if start and f"date={day}" in start[-1]:
                running += 1
                notes.append(f"{log.name} — END 없음, **오늘 미완 full 진행 중**으로 셈")
            continue
        line = end[-1]
        m = re.search(r"\bdate=(\d{4}-\d\d-\d\d)\b", line)
        if m is None:
            undated += 1
            continue
        if m.group(1) != day:
            continue
        sha = re.search(r"\bsha=([0-9a-f]+)\b", line)
        if sha is None or subprocess.run(
                ["git", "merge-base", "--is-ancestor", sha.group(1), "HEAD"],
                capture_output=True).returncode != 0:
            notes.append(f"{log.name} — 이 레포의 조상이 아니다 → 안 셈")
            continue
        if "lane=full" not in line:
            continue
        if re.search(r"\brc=0\b", line):
            # note 2 A/B: each log's own gate_machine line; a keyed row off that log's machine is a record line, and
            # a log whose machine cannot be read while any row is keyed is not counted (the «안 셈» form)
            key, why = _machine_of(text.split("\n"), table)
            if why:
                notes.append(f"{log.name} — {'gate_machine 없음' if '줄 0 개' in why else why.removesuffix(' → 불인정')} → 안 셈")
                continue
            done += 1
            notes.append(f"{log.name} — 오늘 끝난 full (rc=0, sha={sha.group(1)})")
            for r in table:
                if "machine" in r and r["machine"] != key:
                    notes.append(f"기대 빨강 {r['id']} 은 {r['machine']} 전용 — {log.name} 의 기계 {key} 에서 초록 → 인정")
                else:
                    notes.append(f"⚠ 기대 빨강 {r['id']} 가 초록 ({_machine_tag(key)}) — 목록에서 빼는 등록이 필요 (이 기계의 관찰)")
            continue
        ok, why = expected_red_only(text, table)
        notes += [f"{log.name} — {w}" for w in why]
        if ok:
            done += 1
            notes.append(f"{log.name} — 오늘 끝난 full (rc≠0 이나 기대 빨강만, sha={sha.group(1)})")
    notes.append(f"오늘({day}) 끝난 full {done} · 미완 {running} · 날짜 없는 옛 로그 {undated}(안 셈)")
    return done > 0, notes


def main() -> int:
    parent, target, logs = sys.argv[1], sys.argv[2], pathlib.Path(sys.argv[3]).expanduser()
    today = datetime.datetime.now().astimezone().strftime("%Y-%m-%d %z")
    day = today.split()[0]
    had_full, notes = full_ran_today(logs, day)
    for n in notes:
        print(f"  · {n}")
    if not had_full:
        print(f"lane=full 이유=오늘({today}) 끝난 full 이 없다 — 안전망, diff 안 봄")
        return 0
    passed: list[str] = []
    verdict, reasons, n_files = classify(parent, target, passed)
    extra: list[str] = []
    if verdict == "quick" and passed:
        # C136: 통과시킨 경로를 **데이터로 읽는** 단계는 quick 에서도 돈다 (선언 표 gate_step_inputs.yaml)
        import gate_step_inputs as gsi
        extra, missing = gsi.also(passed, gsi.load(), gsi.step_names(), gsi.quick_steps())
        if missing:
            verdict = "full"
            reasons.append(f"선언 표에 없는 단계 {len(missing)} ({missing[0]} …) — 무엇을 읽는지 모르니 **full** (C136 §1.3)")
    print(f"lane={verdict} 이유={'모든 변경이 통과' if verdict == 'quick' else '아래 중 하나가 full 을 부름'}"
          f" · 오늘({today}) full 있었음 · 바뀐 파일 {n_files}")
    for r in reasons:
        print(f"  · {r}")
    if verdict == "quick":
        # ⚠ **이 줄은 `also=` 로 시작한다** — check.sh 가 그 뒤의 단계 이름을 quick 여덟에 더한다.
        #   이름에 빈칸이 있으므로 구분자는 탭이다.
        print("also=" + "\t".join(extra))
        for n in extra:
            print(f"  · also: {n} — 통과시킨 경로를 데이터로 읽는다")
        print(f"  ⚠ quick 은 여덟 단계 + also {len(extra)} 뿐이다 — 나머지는 안 돈다. 안 돈 것은 «통과» 가 아니다.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
