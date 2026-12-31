# 받아들인 패스의 물질 설명 문구 수집 — 노드마다 기록 뷰를 다시 읽어 답의 Note 로 묶음 (switch-over registration §4)
"""Switch-over registration §4 (N16, D3(c)): the material facts an answer rests on reach `Answer.notes`.

`collect(body, views, acc)` runs once, on the accepted pass only, after every value of the answer is made. It walks
that pass's accepted nodes per layer and asks each record view what it read there: `state(p, t)`'s notes and
`phase_read(p, t)`. Trial passes, rejected stages and probe passes never reach it, so trace separation (A6) holds by
construction, and since it runs after the values, it cannot change one (§4.3).

Kinds (compare.NOTE_KINDS, comparator note 15):
- `material_band`: one per (layer, material, edge), with the largest error met, where, and the P range;
- `material_band_sum`: one per (layer, material) where some node reads two or more band notes on one field: per field
  (ρ, dT/dP, c_P), the largest per-node sum of the notes' absolute bands, term × scale (the note's own denominators;
  without them, the read's |ρ| and |dT/dP|), where, and the edges summed (directing 10-17: separate error sources add,
  the sum is the conservative band; registration reg-interp-term §4, §7.4);
- `material_declared_note`: one per (layer, material, phase, text), with the P range met;
  plus one per stretch the accepted path read without the density repair, with its count of `steps` (board 2-59);
  plus one per phase read on its cold curve's expansion side at an accepted node, with its `worst` node (board 2-80);
  a view that is not a record view contributes it through `typed_notes(p, t)` when it has one (LegacyView: the melt
  window's seam note only; melt-window registration B4);
- `material_source_seam`: one per source seam the layer's temperature crossed (from below t to t or above; the
  upper side owns t), with its measured step (material_joins.seam_delta);
- `material_disclosure`: an assemblage record's declared disclosures (`of: record`), on every answer that read it;
  with the s read on, the count of its flat open ends of s (`of: s_open_ends`, s-read §3.1 X1 (iii));
  the cross-check disclosures of every phase read; a disclosed formula-check fail whose
  `boundary` pair holds a phase read (that phase's field test evaluates the boundary), or, with no `boundary`, of
  every record read;
- `material_grade`: a record with a user-declared source anywhere (impl note 3 B2). Such a body refuses at solve
  (input.declared_grade_not_wired) until the grade rewrite lands (switch-over note 3); the note is the wired path;
- `material_reach` (range-flag registration 17c3f334 §1 item 3): one per layer whose view's material has phases with
  `density_reach`, when some accepted node reads «graded-extrapolation»; one span per contiguous run of such nodes in
  node order, exact P, carrying `range: declared_extension`;
- every band and declared note's fields carry `range`, the worst level its merged notes set (None, a site that set no
  level, reads as «unplaced»: result.range_of);
- `material_reread_stop`: an accepted node whose re-read gives a Stop. It answered in the pass, so this records a
  re-read that differs from the pass; never skipped silently (r2 on 131e824a).
Bands are maxima over the accepted nodes, not between them; seams and window edges are landed events, so nodes sit
at the edges.
Wording comes from the record's fields only.
"""
from solver import material_assemblage as ma, material_joins as mj, material_registry as mr, material_view as mv, result, stepper as st
from solver import range_sites
import re


#: the fields a band note's terms are on, in BandNote order (error, dtdp_error, c_p_error)
SUM_FIELDS = ("rho", "dtdp", "c_p")


def _reads(path):
    """(P, T) pairs the pass's rhs read at each accepted node: T_ad, and the lid's local T where it differs."""
    for _m, y, _k in path:
        yield y[1], y[2]
        if y[3] != y[2]:
            yield y[1], y[3]


def _span(d, p, t):
    d["p_min"] = min(d.get("p_min", p), p)
    d["p_max"] = max(d.get("p_max", p), p)


def _worse(a, b):
    """The worse of two note levels (None = unplaced, §1.5)."""
    return a if result.RANGE_LEVELS.index(result.range_of(a)) >= result.RANGE_LEVELS.index(result.range_of(b)) else b


def _reach(layer, view, path) -> list:
    """range-flag §1 item 3: the material_reach note of one layer, from density_reach at the accepted nodes collect
    re-reads (one call per node; density_reach is unchanged). Spans are the contiguous runs of «graded-extrapolation»."""
    phases = [ph for ph in getattr(getattr(view, "mat", None), "phases", ()) if hasattr(ph, "density_reach")]
    out = []
    for ph in phases:
        spans, cur = [], None
        for p, _t in _reads(path):
            status, why = ph.density_reach(p)
            if status == "graded-extrapolation":
                if cur is None:
                    cur = {"p_min": p, "p_max": p, "nodes": 0, "why": why}
                    spans.append(cur)
                cur["p_min"], cur["p_max"] = min(cur["p_min"], p), max(cur["p_max"], p)
                cur["nodes"] += 1
            else:
                cur = None
        if spans:
            mid = getattr(view, "material_id", None)
            out.append(result.Note("material_reach", f"{mid} {getattr(ph, 'name', '')}: density read past its fitted "
                                   f"reach on {len(spans)} span(s)", {
                                       "layer": layer.id, "material": mid, "phase": getattr(ph, "name", None),
                                       "range": mv.DECLARED_EXTENSION, "spans": spans}))
    return out


def _expansion(layer, mid, reads) -> list:
    """Board 2-80: one material_declared_note per phase from the accepted nodes read on the expansion side (`reads`:
    RecordView.expansion_read's answers), with `worst`, the node whose ρ/ρ0 is lowest. No such node, no note."""
    out = []
    for phase in dict.fromkeys(x["phase"] for x in reads):
        own = [x for x in reads if x["phase"] == phase]
        worst = min(own, key=lambda x: x["rho_over_rho0"])
        out.append(result.Note("material_declared_note", f"{mid} {phase}: {mv.EXPANSION_NOTE}", {
            "layer": layer.id, "material": mid, "phase": phase, "text": mv.EXPANSION_NOTE,
            "p_min": min(x["p"] for x in own), "p_max": max(x["p"] for x in own), "range": mv.DECLARED_EXTENSION,
            "worst": {k: v for k, v in worst.items() if k != "phase"}}))
    return out


#: board 2-89 §2: the band HpView.typed_notes holds γ in (2a's); a test holds that the two places agree
GAMMA_BAND = (1.0, 3.5)


def _numbered(view) -> list:
    """Board 2-89 §2: (pattern, low, high) of each sentence an alloy record's view emits with a number in it: outside [low, high]
    it is met, so a printed number at a limit is outside it too."""
    out = []
    for ph in getattr(getattr(view, "mat", None), "phases", ()):
        rule = getattr(ph, "rule", None)
        texts = getattr(rule, "texts", None)
        if not isinstance(texts, dict):
            continue
        for key, slot, (lo, hi) in (("t_off_domain", "{t:.0f}", getattr(rule, "t_domain", (None, None))),
                                    ("gamma_band", "{gamma:.3f}", GAMMA_BAND)):
            if lo is not None and texts.get(key, "").count(slot) == 1:
                a, b = texts[key].split(slot)
                out.append((re.compile(re.escape(a) + r"(-?[0-9.]+)" + re.escape(b)), lo, hi))
    return out


def _join_numbered(declared, view) -> list:
    """Board 2-89 §2: `_typed_notes`' rows with the ones that differ only in a sentence's number put together, each side of the
    sentence's range apart (never over the good stretch between). The ends are the printed numbers, `from` and `to`. One printed
    number: the row as it was."""
    forms, groups = _numbered(view), {}
    for (mid, phase, text), d in declared.items():
        key, num = (mid, phase, None, text), None
        for i, (pat, lo, hi) in enumerate(forms):
            m = pat.fullmatch(text)      # x3-ok: a record's own note, not a refusal; its printed number is read back (2-89 §2)
            if m is not None and not lo < float(m[1]) < hi:
                key, num = (mid, phase, i, float(m[1]) >= hi), m
                break
        groups.setdefault(key, []).append((num, text, d))
    rows = []
    for (mid, phase, *_), g in groups.items():
        _num, text, d = g[0]
        if len(g) > 1:
            a, b = min((m for m, _t, _d in g), key=lambda m: float(m[1])), max((m for m, _t, _d in g), key=lambda m: float(m[1]))
            text = f"{a.string[:a.start(1)]}{a[1]}–{b[1]}{a.string[a.end(1):]}"
            d = {**d, "from": float(a[1]), "to": float(b[1])}
            for _m, _t, x in g[1:]:
                d["range"] = _worse(d["range"], x["range"])
                d["p_min"], d["p_max"] = min(d["p_min"], x["p_min"]), max(d["p_max"], x["p_max"])
        rows.append(((mid, phase, text), d))
    return rows


def _typed_notes(layer, view, path, typed) -> list:
    """material_declared_note per (phase, text) from a non-record view's `typed_notes(p, t)` on the accepted nodes, with
    the P range met. Only DeclaredNote is taken; any other object is a TypeError, never dropped silently. Notes of one sentence
    that differ in its number are one per side (`_join_numbered`)."""
    declared = {}
    for p, t in _reads(path):
        for n in typed(p, t):
            if not isinstance(n, mv.DeclaredNote):
                raise TypeError(f"{view.material_id}: typed_notes gave {type(n).__name__}, not a DeclaredNote")
            d = declared.setdefault((n.material_id, n.phase, n.text), {"range": range_sites.level(n)})
            d["range"] = _worse(d["range"], range_sites.level(n))
            _span(d, p, t)
    return [result.Note("material_declared_note", f"{mid} {phase}: {text}", {
        "layer": layer.id, "material": mid, "phase": phase, "text": text, "p_min": d["p_min"], "p_max": d["p_max"],
        "range": d["range"], **{k: d[k] for k in ("from", "to") if k in d}})
        for (mid, phase, text), d in _join_numbered(declared, view)]


def _deep_rock(layer, view, path) -> list:
    """Board 2-99: the notes of rock read from the record above 136 GPa. The first wherever an accepted node reads it: `declared_extension`
    if one lies in the zone mixed with the rock below (that read is carried past its own data there) or past the source's range, else
    `in_data`. The second only where nodes lie past that range, with `worst`, the one furthest outside."""
    ask = getattr(view, "handover_read", None)
    own = [(p, t, x) for p, t, x in ((p, t, ask(p, t)) for p, t in _reads(path)) if x is not None] if ask is not None else []
    if not own:
        return []
    from solver import deep_rock as dr
    ho = view.handover
    mid, phase, past = ho.material_id, ho.record["phases"][0]["id"], [r for r in own if r[2] > 0.0]

    def note(text, rows, level, **more):
        return result.Note("material_declared_note", f"{mid} {phase}: {text}", {
            "layer": layer.id, "material": mid, "phase": phase, "text": text, "p_min": min(r[0] for r in rows),
            "p_max": max(r[0] for r in rows), "range": level, **more})
    mixed = any(p < 1.5 * view.p_dataset for p, _t, _x in own)
    out = [note(dr.NOTE.format(factor=ho.factor), own, mv.DECLARED_EXTENSION if mixed or past else mv.IN_DATA)]
    if past:
        p, t, _x = max(past, key=lambda r: r[2])
        out.append(note(dr.PAST_NOTE.format(p=ho.source_p / 1e9, t=ho.source_t), past, mv.DECLARED_EXTENSION, worst={"p": p, "t": t}))
    return out


def render(made) -> tuple:
    """The material notes the Answer carries, from `collect`'s output for the accepted pass (switch-over §4). The
    seam the collection-off tests switch (directing 12-13, 55 H1): the roll-up reads `range_notes(made)`, not this."""
    return tuple(made)


def range_notes(made) -> tuple:
    """range-flag §1 item 6: the range-carrying notes of `collect`'s output, which the roll-up reads, so the Answer's
    range and Provenance.extrapolation do not depend on whether notes are rendered (directing 12-13, T2 red)."""
    return tuple(n for n in made if n.kind in result.RANGE_NOTE_KINDS)


def collect(body, views, acc) -> tuple:
    out = []
    for layer in reversed(body.layers):
        view = views.get(layer.id)
        path = acc.profiles.get(layer.id)
        if not path:
            continue
        if not isinstance(view, mv.RecordView):
            # melt-window registration B4, the class rule: typed notes from any view that exposes them (LegacyView: the
            # window-seam note only), as material_declared_note
            typed = getattr(view, "typed_notes", None)
            if typed is not None:
                out.extend(_typed_notes(layer, view, path, typed))
            out.extend(_deep_rock(layer, view, path))
            out.extend(_reach(layer, view, path))
            continue
        mid = view.material_id
        bands, declared, phases_read, ts, rereads, sums, expanded = {}, {}, [], [], [], {}, []
        for p, t in _reads(path):
            got = view.state(p, t, None)
            if isinstance(got, st.Stop):                  # the pass answered here: a re-read that differs is recorded
                rereads.append((p, t, got.kind))
                continue
            ts.append(t)
            x = view.expansion_read(p, t)
            if x is not None:
                expanded.append(x)
            ph = view.phase_read(p, t)
            if not isinstance(ph, st.Stop) and ph not in phases_read:
                phases_read.append(ph)
            node = [[0.0, []] for _ in SUM_FIELDS]       # per field: the absolute band summed over this node's notes
            for n in got[2]:
                if isinstance(n, mv.BandNote):
                    d = bands.setdefault(n.edge, {"note": n, "error": n.error, "p": p, "t": t, "range": range_sites.level(n)})
                    d["range"] = _worse(d["range"], range_sites.level(n))
                    if n.error is not None and (d["error"] is None or n.error > d["error"]):
                        d.update(note=n, error=n.error, p=p, t=t)
                    if n.dtdp_error is not None:
                        if n.error is None and n.dtdp_error > (d.get("dtdp_error") or 0.0):
                            d.update(note=n, p=p, t=t)       # a dT/dP-only band: its location follows dtdp_error (68)
                        d["dtdp_error"] = max(d.get("dtdp_error") or 0.0, n.dtdp_error)
                    if n.c_p_error is not None:
                        if n.error is None and n.dtdp_error is None and n.c_p_error > (d.get("c_p_error") or 0.0):
                            d.update(note=n, p=p, t=t)
                        d["c_p_error"] = max(d.get("c_p_error") or 0.0, n.c_p_error)
                    _span(d, p, t)
                    for f, e in enumerate((n.error, n.dtdp_error, n.c_p_error)):
                        if n.scale is not None:
                            scale = n.scale[f]
                        elif f == 0 and n.form == "absolute":      # an absolute ρ band is its own band
                            scale = 1.0
                        else:
                            scale = abs(got[f]) if f < 2 else None  # state carries no c_P: a c_P term needs a scale
                        if e is not None and scale is not None:
                            node[f][0] += e * scale
                            node[f][1].append(n.edge)
                elif isinstance(n, mv.DeclaredNote):
                    dd = declared.setdefault((n.phase, n.text), {"range": range_sites.level(n)})
                    dd["range"] = _worse(dd["range"], range_sites.level(n))
                    _span(dd, p, t)
            for f, (band, edges) in enumerate(node):
                if len(edges) > 1 and band > sums.get(f, {}).get("band", -1.0):
                    sums[f] = {"band": band, "edges": edges, "p": p, "t": t}
        for edge, d in bands.items():
            n = d["note"]
            out.append(result.Note("material_band", f"{mid} {edge}: {_band_text(n, d)} ({n.grade}; "
                                   f"{n.origin})", {
                                       "layer": layer.id, "material": mid, "edge": edge, "form": n.form,
                                       "error": d["error"], "method": n.method, "grade": n.grade, "origin": n.origin,
                                       "dtdp_error": d.get("dtdp_error"), "dtdp_origin": n.dtdp_origin,
                                       **({"c_p_error": d["c_p_error"], "c_p_origin": n.c_p_origin}
                                          if d.get("c_p_error") is not None else {}),
                                       "p_at_max": d["p"], "t_at_max": d["t"], "p_min": d["p_min"],
                                       "p_max": d["p_max"], "range": d["range"]}))
        if sums:
            out.append(result.Note("material_band_sum", f"{mid}: summed bands " + ", ".join(
                f"{SUM_FIELDS[f]} {d['band']:.3g} ({' + '.join(d['edges'])})" for f, d in sorted(sums.items())), {
                    "layer": layer.id, "material": mid,
                    **{SUM_FIELDS[f]: {"band": d["band"], "edges": list(d["edges"]), "p_at_max": d["p"],
                                       "t_at_max": d["t"]} for f, d in sorted(sums.items())}}))
        for (phase, text), d in declared.items():
            out.append(result.Note("material_declared_note", f"{mid} {phase}: {text}", {
                "layer": layer.id, "material": mid, "phase": phase, "text": text, "p_min": d["p_min"],
                "p_max": d["p_max"], "range": d["range"]}))
        spans = getattr(view, "unrepaired_spans", None)  # board 2-59: where the accepted path met a stretch read without the
        for d in (spans(path) if spans is not None else ()):    # ρ repair; from the path, so a rejected trial leaves nothing
            out.append(result.Note("material_declared_note", f"{mid} {ma.PHASE_ID}: {d['text']}", {
                "layer": layer.id, "material": mid, "phase": ma.PHASE_ID, "text": d["text"], "p_min": d["p_min"],
                "p_max": d["p_max"], "steps": d["steps"], "range": mv.IN_DATA}))
        out.extend(_expansion(layer, mid, expanded))
        if ts:
            t_lo, t_hi = min(ts), max(ts)
            for sm in view.record.get("source_seams", ()):
                t_s = mv._v(sm["t"])
                if t_lo < t_s <= t_hi:
                    step = mj.seam_delta(view, sm)
                    out.append(result.Note("material_source_seam", f"{mid} source seam at {t_s:g} K between "
                                           f"{sm['between'][0]} and {sm['between'][1]}", {
                                               "layer": layer.id, "material": mid, "t": t_s,
                                               "between": list(sm["between"]), "band": dict(sm["band"]),
                                               "step": None if isinstance(step, st.Stop) else step,
                                               "step_stop": step.kind if isinstance(step, st.Stop) else None,
                                               "source": sm["source"]}))
        for pi, ph in enumerate(view.record["phases"]):
            if ph["id"] not in phases_read:
                continue
            for j in ph.get("joins_within", ()):
                for text in j.get("disclosures", ()):
                    out.append(result.Note("material_disclosure", f"{mid} {ph['id']}: {text}", {
                        "layer": layer.id, "material": mid, "phase": ph["id"], "of": "cross_check",
                        "between": list(j["between"]), "text": text}))
        # s-read §3.1 X1 (iii) (r2 B3): the record's flat open ends of s, from the view that owns the s path (a basal
        # layer's s read is its overlying record's, disclosed on that layer; 68 C1 on cd0010fb)
        if ts and getattr(view, "s_read", False) and hasattr(view, "s_open_ends"):
            oe = view.s_open_ends()
            out.append(result.Note("material_disclosure", f"{mid}: s read flat in P past {oe['flat']} of {oe['ends']} "
                                   "open run ends of s (s∞ = 0), dT/dP 0 there", {
                                       "layer": layer.id, "material": mid, "of": "s_open_ends", "text":
                                       f"the s read is flat in P past the bump length at {oe['flat']} of {oe['ends']} "
                                       f"open run ends of s, where s∞ = 0, so dT/dP is 0 there; {oe['one_node']} "
                                       "more are one-node runs (s-read registration §3.1 X1 (iii))",
                                       **{k: oe[k] for k in ("ends", "flat", "one_node")}}))
        if ts:                                       # an assemblage record's disclosures, on every answer reading it
            for text in (view.record.get("assemblage") or {}).get("disclosures", ()):     # (silicate registration §2.1)
                out.append(result.Note("material_disclosure", f"{mid}: {text}", {
                    "layer": layer.id, "material": mid, "of": "record", "text": text}))
        for fc in view.record.get("formula_checks", ()):
            df = fc.get("disclosed_fail")
            bd = fc.get("boundary")
            if df is not None and (bd is None or set(bd) & set(phases_read)):
                out.append(result.Note("material_disclosure", f"{mid} {fc['quantity']}: {df['why']}", {
                    "layer": layer.id, "material": mid, "of": "formula_check", "quantity": fc["quantity"],
                    "why": df["why"], "bound": df["bound"], "source": df["source"],
                    "boundary": None if bd is None else list(bd)}))
        if rereads:
            out.append(result.Note("material_reread_stop", f"{mid}: {len(rereads)} accepted node(s) did not answer "
                                   "on re-read", {"layer": layer.id, "material": mid,
                                                  "points": [list(r) for r in rereads[:8]], "count": len(rereads)}))
        if mr.has_user_declared(view.record):
            out.append(result.Note("material_grade", f"{mid} carries a user-declared source (grade «declared»)", {
                "layer": layer.id, "material": mid, "grade": "declared"}))
    return tuple(out)


def _band_text(n, d) -> str:
    """A band note's error in words: ρ's when it has one, else the field the band rides on (review 2 n1, r2 214f37c0:
    the γ-set band moved to dT/dP in M-C1a-05 and the text read «error None»)."""
    if d["error"] is not None:
        return f"{n.form} error {d['error']}"
    for lab, k in (("dT/dP", "dtdp_error"), ("c_P", "c_p_error")):
        if d.get(k) is not None:
            return f"{n.form} {lab} error {d[k]}"
    return f"{n.form} error None"
