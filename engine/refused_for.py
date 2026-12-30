# 시험 전용 도우미 — «거절됐고, 그 까닭이 이것이다» 를 한 번에 묻는 자리. 까닭 없이는 부를 수 없음 (보드 2-83)
"""refused_for(out, reason): True only when `out` is a refusal and its own words, id or kind hold `reason`.

A test that asks only «was it refused» passes on any refusal, the wrong one included. `engine/test_refusal_reason.py` finds
such lines in the text of the suite and is red on a new one."""
from __future__ import annotations


def words(out) -> str | None:
    """The refusal's own words, or None when `out` is not a refusal. Four kinds: an engine result (`applicable`, `reason`),
    a solver refusal (`id`, `evidence`, `text`), a stop (`kind`, `record`), a raised exception."""
    if isinstance(out, BaseException):
        return f"{type(out).__name__}: {out}"
    if hasattr(out, "applicable"):
        return None if out.applicable else (out.reason or "")  # verdict-ok: 거절의 말을 꺼내는 자리 — 답으로 세지 않는다
    if type(out).__name__ == "Refusal":
        return f"{out.id} {dict(out.evidence)} {out.text}"
    if type(out).__name__ == "Stop":
        return None if out.kind == "end" else f"{out.kind} {out.record}"
    return None


def refused_for(out, reason: str) -> bool:
    if not isinstance(reason, str) or len(reason.strip()) < 3:
        raise TypeError(f"refused_for asks for the reason's own words, got {reason!r}")
    said = words(out)
    return said is not None and reason in said


def raised(fn, *a, **k):
    """The ValueError `fn` raises, for refused_for; None when it returns."""
    try:
        fn(*a, **k)
    except ValueError as exc:
        return exc
    return None
