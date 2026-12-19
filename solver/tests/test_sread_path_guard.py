# s 읽기 길 지킴 시험 — 기록 경로 x0 풀이(화성·금성)가 실제로 읽는 칸의 인공물 갈래(열린 끝 너머·평평·단일 마디·s 없음·Δs 교환 행)와 만난 가장 큰 |Δs| 를 오늘 값에 고정; 산 길에서 늘면 빨강 (슬로 시험 일, 지휘석 판정 12-08)
"""The s-read path guard (slow-test job, directing's ruling of 12-08 on test_s_read; artifacts
pc/ea-kernel/formal/integration/slow-triage/job1/sread-desk-reading.md §3b).

test_s_read's table-wide counts (open ends, swap rows, |Δs|) were re-pinned after the 11-15 rebuild, whose rise is
unjudged. That re-pin is accepted only with this guard: the record route's two live paths, Mars's and Venus's
crust_x0 solve (i) (`crust_x0 --check --route records` solves them the same way), are solved here, every cell of the
record's table their s read evaluates is classed, and each class's count and the largest |Δs| met are pinned at the
values of 12-08. A rise in any of them on a live path is red: the next rebuild cannot add an artefact cell to a path a
body takes unseen. A fall is printed, not red (re-pin it on purpose).

Classing, per piece (r2 n1 on the probe: no representative-point shortcut). A read at (P, T) falls in cell (ia, k); on
each of the cell's two T rows it falls in one phase region (`_partition(row).pbs`, as `_runs` assigns it). A piece is
(ia, k, row, region): a cell cut by a region edge has a piece on each side, each classed. Run ends sit on P nodes, so a
piece's position against its region's runs is the same for every ln P inside it, and one read per piece classes it. Per
piece: beyond_end (past the region's first or last run; flat when that end has s∞ = 0; one_node when that end's run is a
single node), gap (between two runs of the region), no_s (no run in the region). A cell is counted once in a class when
any of its pieces is in it, so a cell can hold several classes. swap: a swap cut run with a row at T_k or T_k+1 whose P_b
lies in the cell (with_ds when it carries Δs). edge_cut counts the cells with pieces in two regions on some row. Reads
at P ≤ 0 have no cell and are counted apart.

    solver/.venv/bin/python -m unittest solver.tests.test_sread_path_guard      (about 10 min on the Mac)
"""
import bisect
import math
import pathlib
import unittest

import yaml

from solver import material_assemblage as ma           # crust_x0 and kview are imported by path_cells (the classing runs on older trees too)

ROOT = pathlib.Path(__file__).resolve().parents[2]
BODIES = {"mars": "engine/bodies/mars.yaml", "venus": "engine/bodies/venus.yaml"}
CLASSES = ("cells", "beyond_end", "flat", "one_node", "gap", "no_s", "swap", "swap_with_ds", "edge_cut")
#: 12-08, the job tip (engine/ea-job1; tables of ea5e1e74), classed per piece: artifacts slow-triage/job1/
#: reclass_pieces.out. The same path points on the tables before ea5e1e74 (928a8344) gave Mars the same and Venus
#: beyond_end 50, no_s 35, edge_cut 19 (one cell more in each), the rest the same.
PINNED = {
    "mars": {"silicate_slb_mars_khan2022": {"cells": 143, "beyond_end": 17, "flat": 3, "one_node": 4, "gap": 0, "no_s": 2,
                                            "swap": 3, "swap_with_ds": 3, "edge_cut": 14, "max_abs_delta_s": 4.547}},
    "venus": {"silicate_slb_default_bse": {"cells": 263, "beyond_end": 49, "flat": 4, "one_node": 16, "gap": 0, "no_s": 34,
                                           "swap": 4, "swap_with_ds": 4, "edge_cut": 18, "max_abs_delta_s": 5.443}},
}


def piece_key(v, p, t):
    """(ia, k, ((row, region), (row, region))) of a read at (p, t) in view v, or None at P ≤ 0."""
    if not p > 0.0:
        return None
    ia = min(max(bisect.bisect_right(v.ps, p) - 1, 0), len(v.ps) - 2)
    k = min(max(bisect.bisect_right(v.ts, t) - 1, 0), len(v.ts) - 2)
    return ia, k, tuple((row, bisect.bisect_left(v._partition(row).pbs, p)) for row in (k, k + 1))


def classify(v, pieces):
    """{class: count of cells, "cells", "edge_cut", "max_abs_delta_s"} for pieces {(ia, k, row, region): a P in it}."""
    cls = {c: set() for c in CLASSES[1:]}
    regions = {}
    dsmax = 0.0
    for (ia, k, row, reg_i), p in pieces.items():
        regions.setdefault((ia, k, row), set()).add(reg_i)
        x = math.log(p)
        qs = v._runs("s", row).get(reg_i)
        if not qs:
            cls["no_s"].add((ia, k))
            continue
        first, last = qs[0], qs[-1]
        if x < first[0][0] or x > last[0][-1]:
            cls["beyond_end"].add((ia, k))
            q, hi = (first, False) if x < first[0][0] else (last, True)
            if len(q[0]) == 1:
                cls["one_node"].add((ia, k))
            elif (q.f_hi if hi else q.f_lo) == 0.0:
                cls["flat"].add((ia, k))
        elif not any(q[0][0] <= x <= q[0][-1] for q in qs):
            cls["gap"].add((ia, k))
    cells = {(ia, k) for ia, k, _r, _g in pieces}
    for c in (c for c in v._cut if c.kind == "swap"):
        for r in c.rows:
            pb = c.p_b_ext(r["t"], v._reach)
            if not pb:
                continue
            ia = bisect.bisect_right(v.ps, pb) - 1
            for k in (v.ts.index(r["t"]) - 1, v.ts.index(r["t"])) if r["t"] in v.ts else ():
                if (ia, k) in cells:
                    cls["swap"].add((ia, k))
                    if r.get("delta_s") is not None:
                        cls["swap_with_ds"].add((ia, k))
                        dsmax = max(dsmax, abs(r["delta_s"]))
    edge_cut = {(ia, k) for (ia, k, _row), rs in regions.items() if len(rs) > 1}
    return {"cells": len(cells), **{c: len(s_) for c, s_ in cls.items()}, "edge_cut": len(edge_cut),
            "max_abs_delta_s": round(dsmax, 3)}


def path_cells(body_yaml):
    """{record id: (view, {(ia, k, row, region): a P in it})}, and the count of reads at P ≤ 0, over the s reads of the record-route
    solve (i) of body_yaml; the views are the solve's own (KView or AssemblageView with s_read on)."""
    from solver import crust_x0, kview
    seen, nonpos = {}, [0]
    reals = {}

    def wrap(cls_):
        real = cls_.__dict__["state"]
        reals[cls_] = real

        def state(self, p, t, guess_rho=None):
            if getattr(self, "s_read", False):
                if not p > 0.0:
                    nonpos[0] += 1
                else:
                    ia, k, rr = piece_key(self, p, t)
                    got = seen.setdefault(self.material_id, (self, {}))[1]
                    for row, reg_i in rr:
                        got.setdefault((ia, k, row, reg_i), p)
            return real(self, p, t, guess_rho)
        cls_.state = state
    try:
        wrap(ma.AssemblageView)
        wrap(kview.KView)
        doc = yaml.safe_load((ROOT / body_yaml).read_text(encoding="utf-8"))
        x0, ans = crust_x0.solve_i(doc, body_yaml, "records")
    finally:
        for cls_, real in reals.items():
            cls_.state = real
    return x0, seen, nonpos[0]


#: the classes a rise in is red (edge_cut and cells are printed only: more region edges on a path is not an artefact)
JUDGED = ("beyond_end", "flat", "one_node", "gap", "no_s", "swap", "swap_with_ds", "max_abs_delta_s")


def rises(got, want):
    """The guard's verdict: the judged classes whose value on the path is above its pin (r2 H1: one helper, used by the
    guard and driven red by its controls)."""
    return [c for c in JUDGED if got[c] > want[c]]


def declared(body_yaml):
    """(declared crust_inversion_x0_records value, its declaring platform) of the body file."""
    from solver import crust_x0
    d = yaml.safe_load((ROOT / body_yaml).read_text(encoding="utf-8"))["inputs"]["crust_inversion_x0_records"]
    m = crust_x0.PLATFORM_RE.search(str(d.get("source", "")))
    return d["value"], (m.group(1) if m else None)


def guard(body, out=print):
    """[(record id, rises)] for one body. On the declaring platform a changed x0 or record set is red and each class rise is
    returned (the pins hold bit for bit). Off it (2-43, registration pc/2-43 b9a003bb §2 item 5) the path is still solved:
    x0's move is crust_x0.machine_verdict's DRIFT line, and a changed record set or a class rise is printed as DRIFT naming
    what moved, with no rise returned, until a set B is passed (then red). A declaration whose source names no platform
    is red (r2 H1 on 79aec466)."""
    from solver import crust_x0
    path = BODIES[body]
    dv, decl = declared(path)
    if decl is None:                                      # r2 H1 on 79aec466: refuse as crust_x0 does
        raise AssertionError(f"{body}: crust_inversion_x0_records' source names no platform; the guard cannot bind it "
                             "(re-declare with solver/crust_x0.py)")
    here = crust_x0.this_platform()
    x0, seen, nonpos = path_cells(path)
    if decl == here:
        if x0 != float(dv):                               # r2 n2: a path change is its own red, not moved classes
            raise AssertionError(f"{body}: solve (i) x0 {x0!r} is not the declared {dv!r}; the pins are for the declared path")
        if sorted(seen) != sorted(PINNED[body]):
            raise AssertionError(f"{body}: records read {sorted(seen)} ≠ pinned {sorted(PINNED[body])}")
    else:
        rc, line = crust_x0.machine_verdict(float(dv), x0, decl, here)
        out(f"  {body}: {line}")
        if rc:
            raise AssertionError(f"{body}: {line}")
        if sorted(seen) != sorted(PINNED[body]):
            out(f"  {body}: DRIFT: records read {sorted(seen)} ≠ pinned {sorted(PINNED[body])}")
    found = []
    for rid, (v, pieces) in seen.items():
        want = PINNED[body].get(rid)
        if want is None:
            continue                                      # off platform only: named in the DRIFT line above
        got = classify(v, pieces)
        out(f"  {body} · {rid}: x0 {x0!r} · reads at P ≤ 0 {nonpos} · " +
            " · ".join(f"{c} {got[c]} (pin {want[c]})" for c in (*CLASSES, "max_abs_delta_s")))
        up = rises(got, want)
        if decl != here and up:
            out(f"  {body} · {rid}: DRIFT: rose off the declaring platform: {up}")
            up = []
        found.append((rid, up))
    return found


class PathGuard(unittest.TestCase):
    def test_no_rise_on_a_live_path(self):
        for body in BODIES:
            for rid, up in guard(body) or ():
                with self.subTest(body=body, rid=rid):
                    self.assertEqual(up, [], f"{body} {rid}: rose on a live path: {up}")


class Controls(unittest.TestCase):
    """The verdict and the class rules each go red on a planted artefact, and off the declaring platform a move is DRIFT; no solve
    (r2 H1 on 145c9ea3: a guard's control drives the guard's own verdict, not only its classifier)."""

    def test_verdict_identity_then_a_planted_rise(self):
        for body, recs in PINNED.items():
            for rid, want in recs.items():
                self.assertEqual(rises(dict(want), want), [], (body, rid))                     # identity
                self.assertEqual(rises({**want, "beyond_end": want["beyond_end"] + 1}, want), ["beyond_end"])
                self.assertEqual(rises({**want, "max_abs_delta_s": want["max_abs_delta_s"] + 0.001}, want),
                                 ["max_abs_delta_s"])
                self.assertEqual(rises({**want, "edge_cut": want["edge_cut"] + 5, "cells": want["cells"] + 5}, want), [])
                self.assertEqual(rises({**want, "no_s": want["no_s"] - 1}, want), [])         # a fall is not red

    def test_off_platform_solves_and_reports_drift(self):
        """2-43 A2 for C3: off the declaring platform the path is solved (counted), x0 equal gives a DRIFT line r = 0."""
        from unittest import mock
        from solver import crust_x0
        dv, _ = declared(BODIES["mars"])
        calls, lines = [], []

        def fake_path_cells(path):
            calls.append(path)
            return float(dv), {}, 0
        with mock.patch.object(crust_x0, "this_platform", return_value="Linux-x86_64"), \
                mock.patch(f"{__name__}.path_cells", side_effect=fake_path_cells):
            found = guard("mars", lines.append)
        self.assertEqual(len(calls), 1)
        self.assertTrue(lines[0].strip().startswith("mars: DRIFT:") and "|Δ|/x0 = 0.000e+00" in lines[0], lines)
        self.assertEqual(found, [])

    def test_n6_a_moved_cell_off_platform_is_drift_not_red(self):
        """2-43 N6: guard() driven with path_cells (double: the pinned records, one class risen) and
        crust_x0.this_platform (double) — off platform the rise is a DRIFT line naming it, no rise returned; on the
        declaring platform the same rise is returned (red in PathGuard)."""
        from unittest import mock
        from solver import crust_x0
        dv, decl = declared(BODIES["mars"])
        rid = next(iter(PINNED["mars"]))
        seen = {r: (object(), {}) for r in PINNED["mars"]}

        risen = {r: dict(w) for r, w in PINNED["mars"].items()}
        risen[rid]["beyond_end"] += 1
        order = list(PINNED["mars"])
        it = {"i": 0}

        def cls(v, pieces):
            r = order[it["i"] % len(order)]
            it["i"] += 1
            return risen[r]
        for plat, expect_up in (("Linux-x86_64", []), (decl, ["beyond_end"])):
            it["i"] = 0
            lines = []
            with mock.patch.object(crust_x0, "this_platform", return_value=plat), \
                    mock.patch(f"{__name__}.path_cells", return_value=(float(dv), dict(seen), 0)), \
                    mock.patch(f"{__name__}.classify", side_effect=cls):
                found = dict(guard("mars", lines.append))
            self.assertEqual(found[rid], expect_up, (plat, lines))
            if plat != decl:
                self.assertTrue(any("DRIFT: rose off the declaring platform: ['beyond_end']" in x for x in lines), lines)

    def test_a_declaration_with_no_platform_is_red_not_a_skip(self):
        from unittest import mock
        lines = []
        with mock.patch(f"{__name__}.declared", return_value=(0.15982523090973674, None)), \
                mock.patch(f"{__name__}.path_cells", side_effect=AssertionError("solved")):
            with self.assertRaises(AssertionError) as cm:
                guard("mars", lines.append)
        self.assertIn("names no platform", str(cm.exception))
        self.assertEqual(lines, [])

    def test_a_planted_open_end_is_a_rise(self):
        from solver import material_registry as mr
        from solver.from_v1 import thaw
        reg = mr.load()
        rid = "silicate_slb_default_bse"
        v = ma.view(thaw(reg.get(rid)), reg.tables[rid], 1600.0)
        v.s_read = True
        k = 20
        runs = v._runs("s", k)
        r, qs = next((r, qs) for r, qs in runs.items() if len(qs[0][0]) > 2)
        x_in = (qs[0][0][0] + qs[0][0][1]) / 2                       # inside the region's first run
        ia = bisect.bisect_right(v.ps, math.exp(x_in)) - 1
        piece = {(ia, k, k, r): math.exp(x_in)}
        base = classify(v, piece)
        real = v._runs

        def cut_first(kind, row):
            got = real(kind, row)
            if kind == "s" and row == k:
                q = got[r][0]
                got = {**got, r: [ma._Run(list(q[0][-1:]), list(q[1][-1:]), list(q[2][-1:]), q[3] if len(q) > 3 else r)]
                       + got[r][1:]}
            return got
        v._runs = cut_first
        try:
            planted = classify(v, piece)
        finally:
            del v._runs
        self.assertEqual(base["beyond_end"], 0, base)
        self.assertGreater(planted["beyond_end"], base["beyond_end"], planted)
        self.assertEqual(rises(base, base), [])
        self.assertIn("beyond_end", rises(planted, base))


if __name__ == "__main__":
    unittest.main()
