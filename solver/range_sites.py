# 범위 깃발의 SLB 자리 표 — material_assemblage.py(표의 closure_terms 가 blob 을 고정)를 건드리지 않고 그 메모에 등급을 붙임
"""range-flag registration 17c3f334 §1 item 2 for the assemblage view's sites.

material_assemblage.py's git blob is pinned by the shipped tables' closure_terms (s-read §3.4's build-time check) and by
the fall sets' stamp, so its note sites cannot take a `range` argument without a table rebuild (the cost line: no table
changes). The same pattern as kview.py and coexist.py: the sites' levels are set here, outside it, keyed by the module's
own constants (edges, grades, note texts), read when material_notes.collect folds a note whose site set no level.

`level(note)` returns the note's own `range` when its site set one; for an assemblage note, the level of the site that
emitted it; anything else None, which result.range_of reads as «unplaced» (§1.5, fail closed): a new assemblage site
with an unlisted edge or text shows up unplaced, never in_data."""
from types import MappingProxyType

from solver import material_assemblage as ma
from solver import material_view as mv

IN, EXT = mv.IN_DATA, mv.DECLARED_EXTENSION

#: BandNote edges the assemblage view emits → level. «taper to the hand-over» is decided by its grade (below).
BAND_EDGES = MappingProxyType({
    **{edge: IN for edge, _g, _l in ma.TERM_NOTES.values()},   # read interpolation, under-resolved loop: a read's terms
    ma.CLOSURE_NOTE[0]: IN,                                    # isentrope closure
    "dT/dP model consistency": IN,                             # the corner cells' equilibrium-isentrope band
    "p_min floor": EXT,                                        # extrapolated in P below the grid floor
})
TAPER_EDGE = "taper to the hand-over"

#: DeclaredNote text prefixes (phase slb_assemblage, or a basal layer's) → level
#: a note class whose every instance has one level, told by its class, never its text (A3 Earth record row: BandReadNote
#: was unplaced at 9dc7a130; a band read blends two in-grid reads, a read-method note like MULTI / NODE)
CLASS_LEVELS = MappingProxyType({
    ma.BandReadNote: IN,
})

DECLARED_PREFIXES = (
    ("frozen assemblage below its freeze temperature", EXT),  # draft judgement carried by the registration §4
    ("solid above the solidus cap", EXT),                     # SLB extrapolated in T
    (ma.LIQUID_ALONE_NOTE, IN),
    (ma.MULTI_NOTE, IN),
    (ma.NODE_NOTE, IN),
    (ma.SWAP_NOTE, IN),
    ("molten basal layer", IN),                                # the registration §4: molten basal layer in_data
)


def level(n):
    """The note's level: its site's own, else the assemblage site table's, else None (unplaced)."""
    if n.range is not None:
        return n.range
    if type(n) in CLASS_LEVELS:
        return CLASS_LEVELS[type(n)]
    if isinstance(n, mv.BandNote):
        if n.edge == TAPER_EDGE:                               # inside the zone the SLB extrapolated blend; above, the
            return EXT if n.grade == ma.TAPER_GRADE else IN   # hand-over's own window
        return BAND_EDGES.get(n.edge)
    if isinstance(n, mv.DeclaredNote):
        for prefix, lv in DECLARED_PREFIXES:
            if n.text.startswith(prefix):    # x3-ok: a note's site by its own constant text, not a refusal reason
                return lv
    return None
