# 학술 하한(읽는 쪽 보기) — 답의 범위 등급으로 «undeclared/unplaced» 양을 걸러 냄; 답은 바꾸지 않음 (범위 깃발 등록 §1 7)
"""range-flag registration 17c3f334 §1 item 7: the floor is a reader's view over an answer, never part of the solve.

`apply_floor(answer, floor) -> (passed, below_floor)`, floor ∈ FLOORS:
- «general» passes every quantity;
- «academic» (S2) filters a quantity whose level is «undeclared» or «unplaced». Rule (a) coarse: a quantity's level is
  the body's (Answer.range["body"]); `below_floor` names each filtered quantity with that level and the layers that
  set it.
An answer with no range roll-up ({}: not made by the solve) reads «unplaced» (fail closed, §1.5). The answer is not
modified."""
from solver import result

FLOORS = ("general", "academic")
#: the levels the academic floor filters
ACADEMIC_FILTERS = ("undeclared", "unplaced")


def apply_floor(answer, floor: str):
    result.check_in("floor", floor, FLOORS)
    qs = tuple(answer.quantities)
    if floor == "general":
        return qs, []
    rng = answer.range or {}
    level = result.range_of(rng.get("body"))
    if level not in ACADEMIC_FILTERS:
        return qs, []
    by = sorted(lid for lid, d in (rng.get("layers") or {}).items() if d["level"] == level)
    return (), [{"key": q.key, "where": result.plain(q.where), "level": level, "layers": by} for q in qs]
