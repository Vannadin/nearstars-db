# 덮개 규칙이 읽는 상태 — 뷰가 (P, T) 에서 내주는 상의 선언된 state (solid | liquid | fluid | mixed), 없으면 이름 붙은 멈춤 (2-38 노트 1)
"""What a layer view serves at (p, t), as the record declares it (2-38 post-freeze note 1).

Every constructed layer-view class answers `served_state(p, t)` with the declared `phase.state` of what it serves
there, or a `Stop("lid_view_has_no_state", …)`. The lid rule (lid.py) reads it on the converged pass; a view with no
answer is a named error there, never a skipped rule.
"""
from __future__ import annotations

from pathlib import Path

from solver import stepper as st

NO_STATE = "lid_view_has_no_state"
LEGACY_STATES = Path(__file__).resolve().parent / "data" / "legacy_states.yaml"


def no_state(view, why: str) -> st.Stop:
    return st.Stop(NO_STATE, {"view": type(view).__name__, "material_id": getattr(view, "material_id", None),
                              "why": why})


def single(view, record) -> str | st.Stop:
    """The state of a single-phase record (assemblage, basal, crust and read records); a Stop otherwise."""
    phases = (record or {}).get("phases") if hasattr(record, "get") else None
    if not phases or len(phases) != 1 or not isinstance(phases[0].get("state"), str):
        return no_state(view, "the record is not one phase with a declared state")
    return phases[0]["state"]


def legacy_states() -> dict:
    """solver/data/legacy_states.yaml's kinds, read afresh (no module state, phase1-design §A6)."""
    from solver import yamlio
    return dict(yamlio.load_data(LEGACY_STATES)["kinds"])


def legacy(view) -> str | st.Stop:
    """A LegacyView's state from solver/data/legacy_states.yaml, keyed by its first argument (material_id)."""
    # the table is owned by the view that reads it: loaded once per view, kept in that view's own __dict__
    tab = view.__dict__.get("_legacy_states")
    if tab is None:
        tab = view.__dict__["_legacy_states"] = legacy_states()
    got = tab.get(view.material_id)
    if got is None:
        return no_state(view, "the legacy kind is not in solver/data/legacy_states.yaml")
    return got["state"]
