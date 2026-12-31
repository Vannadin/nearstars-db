# 상 구간 행 수집 — 받아들인 패스의 층마다 노드 사이에서 읽은 상 이름, 착지 사건, 기록이 선언한 이음, 공존 구간으로 구간 행을 만들어 Answer.zones 에 (zones-prereg, 물리 변화 없음)
"""Phase-zone rows of the accepted pass (`rewrite/layers/zones-prereg.frozen.md`, artifacts blob 244711f0).

`collect(body, views, acc)` runs once, on the accepted pass only, after every value of the answer is made (as
material_notes.collect does). It reads each entered layer's accepted nodes and that layer's landed events, and
returns a tuple of `PhaseZone`. It never calls `state()`, touches no counter, no warm start and no notes, so
it cannot change a value (§3.2). Every label read goes through `_read`, the one function §4.3 (e) spies on.

Labels (§2.2): a record view's `phase_read(p, t)` (a Stop reads `stop:<kind>`); a legacy view's
`mat.phase_at(p).name` (an empty name reads `<material>#<index>`); an assemblage-family view (AssemblageView, and
BasalView, which carries the overlying view's curves) gives one row per layer with its landed transition and
coexistence events as `crossings`, unchained (§2.2, 68 n4).

Reads and ends (post-freeze note 3, board 2-78): points are the nodes and the changes of source the record declares
(`source_joins`, `source_seams`), put where the straight line between two nodes crosses them. A name is read once in the
middle of each piece between two points, T on the straight line; no node is read. An edge is the point between two reads
that differ. For a record view it must show the change itself: the reads just beside it are the two names. Where it does
not, or has no name (two ices of h2o change by the lowest G, neither landed nor declared), the two pieces around it are
read at fixed pressures and the edge is the middle between two reads, `between_nodes`. A stretch walked on a coexistence
curve is one zone, `coexist:<curve>`, taken from the pass's record and not read. A layer without extent in P is `unread`.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from solver import material_view as mv
from solver import result
from solver import stepper as st

#: what may end a phase zone (zones-prereg §2.1); `layer:`, `event:` and `join:` carry a name after the colon
#: (`join:`, the sources a declared change joins: note 3)
ZONE_END_KINDS = ("surface", "layer:", "event:", "join:", "centre", "r_floor", "between_nodes")
#: the label of a layer without extent in P (zones-prereg §2.3, note 3)
ZONE_UNREAD = "unread"
#: the label of a layer whose view declares no phase read (neither phase_read nor mat.phase_at): a duck-typed view the
#: solver accepts with state() alone. One row tiles the layer; §4.3 (b) counts it as a finding (zones note 2)
ZONE_NO_READ = "no_phase_read"
NO_READ_WHY = "the view declares no phase read (neither phase_read nor mat.phase_at); one row, not read"


def _zone_end(name: str, by: str) -> None:
    if not any(by == k if not k.endswith(":") else (by.startswith(k) and len(by) > len(k)) for k in ZONE_END_KINDS):
        raise ValueError(f"PhaseZone.{name} {by!r} is not one of {ZONE_END_KINDS}")


@dataclass(frozen=True)
class PhaseZone:
    """One contiguous run of one phase label inside one entered layer of the accepted pass (zones-prereg §2.1).
    `top` / `base` are the pass's node values (m, r, p, t) at the zone's ends; `crossings` lists an assemblage layer's
    landed transition and coexistence events as (name, m, p, t), reported and not chained (§2.2)."""
    layer: str
    material: str
    label: str
    top: tuple
    base: tuple
    top_by: str
    base_by: str
    record_phases: int
    single_phase_why: str | None = None
    crossings: tuple = ()

    def __post_init__(self):
        for n in ("top", "base"):
            v = tuple(getattr(self, n))
            if len(v) != 4:
                raise ValueError(f"PhaseZone.{n} must be (m, r, p, t), got {v!r}")
            object.__setattr__(self, n, tuple(result.check_finite(f"PhaseZone.{n}", x) for x in v))
        _zone_end("top_by", self.top_by)
        _zone_end("base_by", self.base_by)
        if not self.label:
            raise ValueError("PhaseZone.label is empty")
        if int(self.record_phases) != self.record_phases or self.record_phases < 1:
            raise ValueError(f"PhaseZone.record_phases {self.record_phases!r} is not a positive int")
        cr = []
        for c in self.crossings:
            name, *nums = tuple(c)
            if not name or len(nums) != 3:
                raise ValueError(f"PhaseZone crossing {c!r} is not (name, m, p, t)")
            cr.append((str(name), *(result.check_finite("PhaseZone crossing", x) for x in nums)))
        object.__setattr__(self, "crossings", tuple(cr))


@dataclass(frozen=True)
class Answer(result.Answer):
    """`result.Answer` with the accepted pass's phase-zone rows (zones-prereg §2.4 Z1, post-freeze note 1).

    A subclass here, not a field in solver/result.py: result.py is in the shipped fall sets' read closure
    (fall_sets.closure(), pinned by blob at load), so editing it makes every set refuse until rebuilt — the same reason
    nodes/types.py subclasses Provenance. The class keeps the name «Answer», so result.plain's «type» is unchanged and
    its bytes are frozen Z1's: result.Answer's fields, then «zones». Readers use getattr(answer, "zones", ()).
    closure_residual (zones-prereg post-freeze note 2): {"F", "tol_F"} of the accepted pass, or None where the residual check
    did not run."""
    zones: tuple = ()
    closure_residual: dict | None = None

    def __post_init__(self):
        super().__post_init__()
        object.__setattr__(self, "zones", tuple(self.zones))
        for z in self.zones:
            if not isinstance(z, PhaseZone):
                raise ValueError(f"Answer.zones holds {z!r}, not a PhaseZone")

#: two points closer than this, of P, are one place; how far beside a point its two reads are, of P
SAME_P, BESIDE_P = 1e-12, 1e-8
#: the fixed pressures around a change neither landed nor declared: (step, up to), Pa
FINE_READS = ((2.0e6, 2.0e9), (1.0e7, math.inf))
COEXIST = "coexist:"
#: event-name prefixes listed as an assemblage layer's crossings (transitions and walked coexistence segments)
CROSSING_PREFIXES = ("phase:", "coexist-")
FE_PREM_WHY = ("one structure phase in the record: no liquid/solid split and no inner-core step "
               "(inventory-phase1 §2; phase-plan row 3, owner 10-06)")
LEGACY_ONE_WHY = "one name read in this layer"
RECORD_ONE_WHY = "one structure phase in the record"
ASSEMBLAGE_WHY = "the table's one id; crossings not chained"


def _assemblage_family(view) -> bool:
    from solver import material_assemblage as ma, read_view as rv
    # light-grid formal step 2, input item 4: a read-served layer is an assemblage too, labelled by the read's fields
    return isinstance(view, (ma.AssemblageView, ma.BasalView)) or rv.is_read_view(view)


def _read(view, material_id, p, t) -> str:
    """The phase label the view gives at (p, t): the one read function of this module (§4.3 (e))."""
    from solver import read_view as rv
    if rv.is_read_view(view):                     # light-grid formal step 2, input item 4: the read's field label
        if view.melt_phi(p, t)[0] >= 1.0:         # item 3 note 14: the liquid alone, no field was read
            return "liquid"
        if view.handover is None and view.p_dataset is not None and p > view.p_dataset:
            return "stop:refused"                 # the view's own no-hand-over guard (r2 on bdae5bcd): it refuses there
        if view.handover is not None and p >= 1.5 * view.p_dataset:
            return f"handover:{view.handover.material_id}"
        try:                                      # the read itself: no pass counter or pin moves after the pass
            return str(view.read.state(view.read_p(p), t).get("field"))
        except Exception as e:                    # noqa: BLE001 — a refusal is a label, anything else an engine error
            if rv._kind(e) is None:
                raise
            return f"stop:read_refusal:{rv._kind(e)}"
    if isinstance(view, mv.RecordView):
        got = view.phase_read(p, t)
        return f"stop:{got.kind}" if isinstance(got, st.Stop) else str(got)
    mat = getattr(view, "mat", None)
    if mat is not None and hasattr(mat, "phase_at"):
        ph = mat.phase_at(p)
        name = getattr(ph, "name", None)
        if name:
            return str(name)
        phases = list(getattr(mat, "phases", ()) or ())
        return f"{material_id}#{phases.index(ph) if ph in phases else '?'}"
    raise TypeError(f"{material_id}: {type(view).__name__} has no phase read (phase_read or mat.phase_at)")


def _has_read(view) -> bool:
    """True when _read can read this view: a RecordView, a read view, or a view whose mat has phase_at."""
    from solver import read_view as rv
    if isinstance(view, mv.RecordView) or rv.is_read_view(view):
        return True
    mat = getattr(view, "mat", None)
    return mat is not None and hasattr(mat, "phase_at")


def _record_phases(view) -> int:
    if _assemblage_family(view):
        return 1
    if isinstance(view, mv.RecordView):
        return max(1, len(getattr(view, "phases", ()) or ()))
    mat = getattr(view, "mat", None)
    return max(1, len(getattr(mat, "phases", ()) or ()))


def _why(view, material_id, n_phases):
    if n_phases != 1:
        return None
    if _assemblage_family(view):
        return ASSEMBLAGE_WHY
    if isinstance(view, mv.RecordView):
        return FE_PREM_WHY if material_id.startswith("fe_prem") else RECORD_ONE_WHY
    return LEGACY_ONE_WHY


def _node(path_node) -> tuple:
    m, y, _k = path_node
    return (m, y[0], y[1], y[3])


def _ends(body, acc, j):
    """(top_by, base_by) of layer j (index into body.layers) on the accepted pass."""
    layers = body.layers
    names = {b[0] for b in acc.boundaries}
    top = "surface" if j == len(layers) - 1 else f"layer:{layers[j].id}/{layers[j + 1].id}"
    if j > 0 and f"{layers[j - 1].id}/{layers[j].id}" in names:
        base = f"layer:{layers[j - 1].id}/{layers[j].id}"
    else:
        base = "r_floor" if getattr(acc, "floor_end", False) else "centre"
    if top != "surface" and top[len("layer:"):] not in names:
        top = "surface"          # the pass started inside this layer (no boundary above was located)
    return top, base


def _between(a, b, p) -> tuple:
    """(m, r, p, t) at pressure p on the straight line between two nodes."""
    w = (p - a[2]) / (b[2] - a[2])
    return (a[0] + w * (b[0] - a[0]), a[1] + w * (b[1] - a[1]), p, a[3] + w * (b[3] - a[3]))


def _declared(view) -> list:
    """[(index in a node, value, «join:<ids>»)] of the changes of source the view's record declares; index 2 = P, 3 = T."""
    rec = getattr(view, "record", None) or {}
    out = [(i, float(j[k]["value"]), "join:" + "+".join(j["between"]))
           for j in rec.get("source_joins", ()) for i, k in ((2, "p"), (3, "t"))]
    return out + [(3, float(j["t"]["value"]), "join:" + "+".join(j["between"])) for j in rec.get("source_seams", ())]


def _points(nodes, names, joins) -> list:
    """[(node, edge name or None)]: the nodes, touching ones taken as one (the landed one stands for them), and the
    declared changes that the straight line between two nodes crosses."""
    out = []
    for z in nodes:
        name = names.get(z[0])
        if out and not z[2] - out[-1][0][2] > SAME_P * z[2]:
            if name and not out[-1][1]:
                out[-1] = (z, name)
            continue
        if out:
            a, new = out[-1][0], {}
            for i, v, join in joins:
                w = (v - a[i]) / (z[i] - a[i]) if a[i] != z[i] else -1.0
                p = v if i == 2 else a[2] + w * (z[2] - a[2])
                if 0.0 < w < 1.0 and min(p - a[2], z[2] - p) > SAME_P * z[2]:
                    new.setdefault(p, join)
            out += [(_between(a, z, p), new[p]) for p in sorted(new)]
        out.append((z, name))
    return out


def _fine_pressures(p0, p1) -> list:
    """The fixed pressures strictly between p0 and p1 (FINE_READS); the middle where none falls inside."""
    out, lo = [], p0
    for step, top in FINE_READS:
        n = math.floor(lo / step - 0.5) + 1
        while (p := (n + 0.5) * step) < min(p1, top):
            if p > lo:
                out.append(p)
            n += 1
        lo = max(lo, top)
    return out or [0.5 * (p0 + p1)]


def _zones(pts, read, stretches, shown) -> list:
    """[(top, base, label, base_by)] of one layer, the last base_by None. `read(a, b, p)` names the phase at p between two
    points; `stretches` are (P of entry, P of exit or None, curve); `shown`: an edge must show its change (record views)."""
    pieces = []
    for (a, _), (b, _) in zip(pts, pts[1:]):
        p = 0.5 * (a[2] + b[2])
        on = next((c for lo, hi, c in stretches if lo < p and (hi is None or p < hi)), None)
        pieces.append([(p, COEXIST + on if on else read(a, b, p))])
    fine, done, sides, stands = set(), set(), {}, {}     # sides: the two reads just beside a named point, [(p, label)] * 2

    def shows(i, x, y):
        """Point i is the edge from x to y: always at a stretch's end, else its name and the reads just beside it say so."""
        z, name = pts[i]
        if not shown or x.startswith(COEXIST) or y.startswith(COEXIST):
            return True
        if name is None:
            return False
        if i not in sides:
            a, b, d = pts[i - 1][0], pts[i + 1][0], BESIDE_P * z[2]
            p, q = z[2] - min(d, 0.5 * (z[2] - a[2])), z[2] + min(d, 0.5 * (b[2] - z[2]))
            sides[i] = ((p, read(a, z, p)), (q, read(z, b, q)))
        return (sides[i][0][1], sides[i][1][1]) == (x, y)
    while True:                                        # each point and each piece is taken once, so this ends
        fail = []
        for i in range(1, len(pieces)):
            x, y = pieces[i - 1][-1][1], pieces[i][0][1]
            stands[i] = x == y or shows(i, x, y)
            if not stands[i] and i not in done:
                fail.append(i)
        if not fail:
            break
        for k in sorted({k for i in fail for k in (i - 1, i)} - fine):
            a, b = pts[k][0], pts[k + 1][0]
            pieces[k] = [(p, read(a, b, p)) for p in _fine_pressures(a[2], b[2])]
            fine.add(k)
        done |= set(fail)
        for i in fail:                                 # the two reads beside the point are reads like the others
            for k, got in zip((i - 1, i), sides.get(i, ())):
                pieces[k] = sorted(pieces[k] + [got])
    rows, top, cur, last = [], pts[0][0], pieces[0][0][1], pieces[0][0][0]
    for k, piece in enumerate(pieces):
        for j, (p, x) in enumerate(piece):
            if x != cur:
                if j == 0 and stands[k]:
                    end, name = pts[k]
                    by = (f"event:coexist-in:{x[len(COEXIST):]}" if x.startswith(COEXIST) else
                          f"event:coexist-out:{cur[len(COEXIST):]}" if cur.startswith(COEXIST) else
                          "between_nodes" if name is None else name if name.startswith("join:") else f"event:{name}")
                else:                                  # the point lends neither its place nor its name
                    q = 0.5 * (last + p)
                    n = k if j or q > pts[k][0][2] else k - 1
                    end, by = _between(pts[n][0], pts[n + 1][0], q), "between_nodes"
                rows.append((top, end, cur, by))
                top, cur = end, x
            last = p
    rows.append((top, pts[-1][0], cur, None))
    return rows


def collect(body, views, acc) -> tuple:
    rows = []
    events_at = getattr(acc, "events_at", ())
    for j in range(len(body.layers) - 1, -1, -1):
        layer = body.layers[j]
        path = acc.profiles.get(layer.id)
        if not path:
            continue
        view = views[layer.id]
        mid = getattr(view, "material_id", None) or layer.material
        top_by, base_by = _ends(body, acc, j)
        if not _has_read(view):
            # zones note 2: no read, so no _read call; one disclosed row over the whole layer
            rows.append(PhaseZone(layer.id, mid, ZONE_NO_READ, _node(path[0]), _node(path[-1]), top_by, base_by, 1,
                                  NO_READ_WHY, ()))
            continue
        n_ph = _record_phases(view)
        why = _why(view, mid, n_ph)
        nodes, family = [_node(z) for z in path], _assemblage_family(view)
        names, crossings, joins, stretches = {}, [], [], []
        if family:                                     # its events are listed, unchained; none names an edge (§2.2)
            crossings = [(name, m, y[1], y[3]) for lid, name, m, y in events_at
                         if lid == layer.id and name.startswith(CROSSING_PREFIXES)]
        else:
            for lid, name, m, _y in events_at:
                if lid == layer.id:
                    names.setdefault(m, name)
            joins = _declared(view)
            stretches = [(c["entry"][1], c["exit"][0] if c.get("exit") else None, c["curve"])
                         for c in getattr(acc, "coexist", ()) if c.get("kind") == "segment" and c.get("layer") == layer.id]
        pts = _points(nodes, names, joins)
        if len(pts) < 2:
            segs = [(nodes[0], nodes[-1], ZONE_UNREAD, None)]
        else:
            segs = _zones(pts, lambda a, b, p: _read(view, mid, p, _between(a, b, p)[3]), stretches,
                          isinstance(view, mv.RecordView) and not family)
            segs[0], segs[-1] = (nodes[0], *segs[0][1:]), (segs[-1][0], nodes[-1], *segs[-1][2:])
        for k, (top, base, label, by) in enumerate(segs):
            rows.append(PhaseZone(layer.id, mid, label, top, base, top_by if k == 0 else rows[-1].base_by, by or base_by, n_ph,
                                  why, tuple(crossings) if k == 0 else ()))
    return tuple(rows)


def check_rows(answer) -> list:
    """§4.3 (a) tiling and (b) no between_nodes / unread, over an Answer's rows; [] when they hold."""
    bad = []
    by_layer = {}
    for z in answer.zones:
        by_layer.setdefault(z.layer, []).append(z)
    located = {b.name for b in answer.boundaries}
    for lid, zs in by_layer.items():
        for a, b in zip(zs, zs[1:]):
            if a.base != b.top or a.base_by != b.top_by:
                bad.append(f"(a) {lid}: {a.label} base {a.base_by} ≠ {b.label} top {b.top_by}")
        for z in zs:
            if z.base[2] < z.top[2]:
                bad.append(f"(a) {lid}: {z.label} P falls from {z.top[2]!r} to {z.base[2]!r}")
            for end in (z.top_by, z.base_by):
                if end.startswith("layer:") and end[len("layer:"):] not in located:
                    bad.append(f"(a) {lid}: {end} is not a located boundary")
            if z.base_by == "between_nodes" or z.label in (ZONE_UNREAD, ZONE_NO_READ):
                bad.append(f"(b) {lid}: {z.label} ends {z.base_by}")
        if zs[0].top_by.startswith("event:") or zs[-1].base_by.startswith("event:"):
            bad.append(f"(a) {lid}: the layer's own ends are events")
    for lid in answer.profiles:
        if lid not in by_layer:
            bad.append(f"(a) {lid}: a profiled layer has no row")
    return bad
