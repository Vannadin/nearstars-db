# s 읽기 길 지킴 시험 — 기록 경로 x0 풀이(화성·금성)가 실제로 읽는 칸의 인공물 갈래(열린 끝 너머·평평·단일 마디·s 없음·Δs 교환 행)와 만난 가장 큰 |Δs| 를 오늘 값에 고정; 가벼운 읽기는 등급마다 읽은 칸 수를 따로 고정; 선언한 기계에서는 움직이면 빨강, 거의 못 보면 어느 기계에서나 빨강 (지휘석 판정 12-08, 64 판정 12-24)
"""The s-read path guard (slow-test job, directing's ruling of 12-08 on test_s_read; artifacts
pc/ea-kernel/formal/integration/slow-triage/job1/sread-desk-reading.md §3b).

test_s_read's table-wide counts (open ends, swap rows, |Δs|) were re-pinned after the 11-15 rebuild, whose rise is
unjudged. That re-pin is accepted only with this guard: the record route's two live paths, Mars's and Venus's
crust_x0 solve (i) (`crust_x0 --check --route records` solves them the same way), are solved here, every cell of the
record's table their s read evaluates is classed, and each class's count and the largest |Δs| met are pinned at the
values of 12-08.

Since the item 3 switch the two paths read their silicate through the light read (ReadView), and the table is met in a few
cells only (Mars), or since board 2-99 in none (Venus). So the light read has a count of its own: the distinct cells of its grid that a read of each grade fell in,
every grade the view counts (a cell can hold several). Cells and not reads: the number of reads moves with the stepper's
re-steps. The rules for both counts (audit 64, 12-24):
- on the declaring platform the path is exact, so every count equals its pin; a move either way is red;
- away from it a move is printed as DRIFT;
- blindness is red on every platform: a pinned record that no read met, or fewer than half of its pinned cells;
- a grade without a pin is red on every platform.
The exact run is therefore the Mac's; a gate elsewhere guards against blindness and unknown grades only.

Classing, per piece (r2 n1 on the probe: no representative-point shortcut). A read at (P, T) falls in cell (ia, k); on
each of the cell's two T rows it falls in one phase region (`_partition(row).pbs`, as `_runs` assigns it). A piece is
(ia, k, row, region): a cell cut by a region edge has a piece on each side, each classed. Run ends sit on P nodes, so a
piece's position against its region's runs is the same for every ln P inside it, and one read per piece classes it. Per
piece: beyond_end (past the region's first or last run; flat when that end has s∞ = 0; one_node when that end's run is a
single node), gap (between two runs of the region), no_s (no run in the region). A cell is counted once in a class when
any of its pieces is in it, so a cell can hold several classes. swap: a swap cut run with a row at T_k or T_k+1 whose P_b
lies in the cell (with_ds when it carries Δs). edge_cut counts the cells with pieces in two regions on some row. Reads
at P ≤ 0 have no cell and are counted apart.

    solver/.venv/bin/python -m unittest solver.tests.test_sread_path_guard      (about 2 min on the Mac)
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
#: The table's cells that the light read's x0 paths still meet (item 3 switch, Mac, 12-24). The pins of 12-08, Mars 143 cells
#: and Venus 263, were the table read's own path; it is no longer the shipped one.
#: None: not measured yet, which the guard calls red.
PINNED = {
    "mars": {"silicate_slb_mars_khan2022": {"cells": 3, "beyond_end": 1, "flat": 0, "one_node": 0, "gap": 0, "no_s": 1, "swap": 0,
                                            "swap_with_ds": 0, "edge_cut": 1, "max_abs_delta_s": 0.0}},
    "venus": {},                                             # no cell since board 2-99: a cell met is a record without a pin, red
}
#: The light read's cells by grade on the same two paths; «cells» is all of them together. A cell read under two grades counts in
#: both, so the grades add up to more than «cells»: «fade», for one, is always counted beside the read's own grade.
#: Re-pinned 12-25 («field» and «cells» only; Mars 277 and 303, Venus 339 and 471 before): since 0a40fe74 a step lands only the grid
#: lines that can be the first, so the discarded landings on farther lines no longer read their cells; no new point is read.
#: Re-pinned 12-28 (Mars 299, 273; Venus 470, 338, band 59 before): board 2-75 takes other steps, so other cells are met.
#: Re-pinned 12-30 (Venus «handover_carried_t» only, no pin before): board 2-58 serves the one read above 4800 K that a trial radius
#: asks for; it was refused and counted under no grade. No other count moves.
#: Re-pinned 12-31 (Venus 349, 26, «handover_carried_t» 1 and «fallback» 1 before, and the table's one cell): board 2-99 reads the rock
#: above 136 GPa from its own record, and the one read past the light read's last node below 204 GPa asks the light read at that
#: node instead of the table. x0 is the same to the last bit.
LIGHT = {
    "mars": {"silicate_slb_mars_khan2022": {"cells": 298, "field": 272, "band": 26}},
    "venus": {"silicate_slb_default_bse": {"cells": 476, "field": 350, "band": 54, "fade": 27, "handover": 73}},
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
    """(x0, {record id: (view, {(ia, k, row, region): a P in it})}, the count of reads at P ≤ 0, {record id: {grade: cells}}) over
    the record-route solve (i) of body_yaml: the table's s reads (KView or AssemblageView with s_read on), and every read of a
    ReadView, whose cell counts under each grade the view counted for it. The views are the solve's own."""
    from solver import crust_x0, kview, read_view
    seen, nonpos, light = {}, [0], {}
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
    #: every read of the view that raises a grade: `props` (state, density and served_state go through it), and `pinned_state`,
    #: which the T-jump hook calls directly
    graded = {n: read_view.ReadView.__dict__[n] for n in ("props", "pinned_state")}

    def count(real):
        def read(self, p, t, *a):
            before = dict(self.grades)
            d = real(self, p, t, *a)
            for g, n in self.grades.items():              # one read can raise two: «fade» or «melt» beside the solid's own
                if n > before.get(g, 0):
                    light.setdefault(self.material_id, {}).setdefault(g, set()).add(self.read.cell_of(p, t))
            return d
        return read
    try:
        wrap(ma.AssemblageView)
        wrap(kview.KView)
        for name, real in graded.items():
            setattr(read_view.ReadView, name, count(real))
        doc = yaml.safe_load((ROOT / body_yaml).read_text(encoding="utf-8"))
        x0, ans = crust_x0.solve_i(doc, body_yaml, "records")
    finally:
        for cls_, real in reals.items():
            cls_.state = real
        for name, real in graded.items():
            setattr(read_view.ReadView, name, real)
    return x0, seen, nonpos[0], light


def light_counts(cells):
    """{grade: number of cells, «cells»: of all grades together} of path_cells' {grade: cells}."""
    return {**{g: len(c) for g, c in cells.items()}, "cells": len(set().union(*cells.values()))}


def faults(got, want, home):
    """The guard's verdict on one record's counts, the table's or the light read's: (red, drift), lists of text. `got` is {} for a
    record that no read met. One helper, used by the guard and driven red by its controls (r2 H1)."""
    n, pin = got.get("cells", 0), want["cells"]
    if n == 0 or 2 * n < pin:
        return [f"blind: {n} cells of {pin}"], []
    red = [f"{g}: {got[g]} without a pin" for g in sorted(set(got) - set(want))]
    moved = [f"{g} {got.get(g, 0)} (pin {want[g]})" for g in want if got.get(g, 0) != want[g]]
    return (red + moved, []) if home else (red, moved)


def declared(body_yaml):
    """(declared crust_inversion_x0_records value, its declaring platform) of the body file."""
    from solver import crust_x0
    d = yaml.safe_load((ROOT / body_yaml).read_text(encoding="utf-8"))["inputs"]["crust_inversion_x0_records"]
    m = crust_x0.PLATFORM_RE.search(str(d.get("source", "")))
    return d["value"], (m.group(1) if m else None)


def guard(body, out=print):
    """[(record id and count, what is red)] for one body, by `faults`. On the declaring platform a changed x0 or an unpinned record
    is red too. Off it (2-43, registration pc/2-43 b9a003bb §2 item 5) the path is still solved, and x0's move is
    crust_x0.machine_verdict's DRIFT line, red once a set B is passed. A declaration whose source names no platform is red (r2 H1
    on 79aec466)."""
    from solver import crust_x0
    path = BODIES[body]
    if PINNED[body] is None or LIGHT[body] is None:
        raise AssertionError(f"{body}: its pins are open")
    dv, decl = declared(path)
    if decl is None:                                      # r2 H1 on 79aec466: refuse as crust_x0 does
        raise AssertionError(f"{body}: crust_inversion_x0_records' source names no platform; the guard cannot bind it "
                             "(re-declare with solver/crust_x0.py)")
    here = crust_x0.this_platform()
    x0, seen, nonpos, light = path_cells(path)
    if decl == here:
        if x0 != float(dv):                               # r2 n2: a path change is its own red, not moved classes
            raise AssertionError(f"{body}: solve (i) x0 {x0!r} is not the declared {dv!r}; the pins are for the declared path")
    else:
        rc, line = crust_x0.machine_verdict(float(dv), x0, decl, here)
        out(f"  {body}: {line}")
        if rc:
            raise AssertionError(f"{body}: {line}")
    found = []
    for name, got, pins in (("table", {r: classify(*vp) for r, vp in seen.items()}, PINNED[body]),
                            ("light", {r: light_counts(c) for r, c in light.items()}, LIGHT[body])):
        for rid in sorted(set(got) | set(pins)):
            if rid not in pins:
                red, drift = ([f"no pin for this record: {got[rid]}"], []) if decl == here else ([], [f"unpinned record {got[rid]}"])
            else:
                red, drift = faults(got.get(rid, {}), pins[rid], decl == here)
            out(f"  {body} · {rid} · {name}: x0 {x0!r} · reads at P ≤ 0 {nonpos} · {got.get(rid)}")
            if drift:
                out(f"  {body} · {rid} · {name}: DRIFT off the declaring platform: {drift}")
            found.append((f"{rid} · {name}", red))
    return found


class PathGuard(unittest.TestCase):
    def test_the_live_paths_meet_their_pinned_cells(self):
        for body in BODIES:
            found = guard(body)
            self.assertEqual({n.split(" · ")[1] for n, _red in found}, {"table", "light"} if PINNED[body] else {"light"}, body)
            for name, red in found:
                with self.subTest(body=body, name=name):
                    self.assertEqual(red, [], f"{body} {name}: {red}")


class Controls(unittest.TestCase):
    """The verdict and the class rules each go red on a planted artefact, and off the declaring platform a move is DRIFT; no solve
    (r2 H1 on 145c9ea3: a guard's control drives the guard's own verdict, not only its classifier)."""

    @staticmethod
    def drive(home, table=None, light=None, body="mars"):
        """guard() on doubles: path_cells gives the pinned counts, `table` / `light` change them by {key: change} or, as {}, empty
        them (a body whose pins hold no table cell has no table line); the platform is the declared one or, for home False, another (named from it, so it is foreign wherever x0 is made)."""
        from unittest import mock
        from solver import crust_x0
        dv, decl = declared(BODIES[body])
        (rid, want), = PINNED[body].items() or ((None, {}),)
        (lrid, lwant), = LIGHT[body].items()
        tab = {**want, **{k: want.get(k, 0) + d for k, d in (table or {}).items()}}
        lit = {**lwant, **{k: lwant.get(k, 0) + d for k, d in (light or {}).items()}}
        lines = []
        with mock.patch.object(crust_x0, "this_platform", return_value=decl if home else f"not-{decl}"), \
                mock.patch(f"{__name__}.path_cells", return_value=(float(dv), {} if table == {} or rid is None else {rid: (None, None)}, 0,
                                                                   {} if light == {} else {lrid: None})), \
                mock.patch(f"{__name__}.classify", return_value=tab), mock.patch(f"{__name__}.light_counts", return_value=lit):
            return dict(guard(body, lines.append)), lines, f"{rid} · table", f"{lrid} · light"

    def test_identity_is_green_on_both_platforms(self):
        for body in (b for b in BODIES if LIGHT[b] is not None):
            for home in (True, False):
                found, lines, tab, lit = self.drive(home, body=body)
                self.assertEqual(found, {**({tab: []} if PINNED[body] else {}), lit: []}, (body, home))
                self.assertFalse(any("DRIFT off" in x for x in lines), lines)
                if not home:                              # 2-43 A2 for C3: x0 equal gives a DRIFT line r = 0
                    self.assertTrue(lines[0].strip().startswith(f"{body}: DRIFT:") and "|Δ|/x0 = 0.000e+00" in lines[0], lines)

    def test_a_small_move_is_red_at_home_and_drift_elsewhere(self):
        """2-43 N6, and 64's ruling of 12-24: either way, in the table's count and in the light read's."""
        for kw, at in (({"table": {"beyond_end": 1}}, 0), ({"light": {"field": 1}}, 1), ({"light": {"field": -1}}, 1),
                       ({"light": {"field": -1, "fallback": 1}}, 1)):
            for home in (True, False):
                found, lines, *names = self.drive(home, **kw)
                new = "fallback" in kw.get("light", {}) and "fallback" not in LIGHT["mars"][names[1].split(" · ")[0]]
                self.assertEqual(bool(found[names[at]]), home or new, (kw, home, found))
                self.assertEqual(found[names[1 - at]], [], (kw, home))
                self.assertEqual(any("DRIFT off" in x for x in lines), not home, (kw, home, lines))

    def test_a_grade_without_a_pin_is_red_everywhere(self):
        for home in (True, False):
            found, _lines, _tab, lit = self.drive(home, light={"a new grade": 1})
            self.assertTrue(any("a new grade" in x for x in found[lit]), (home, found))

    def test_a_blind_count_is_red_everywhere(self):
        """No cell seen, or less than half of the pin; at half it is a move and not blindness."""
        n = next(iter(LIGHT["mars"].values()))["cells"]
        for home in (True, False):
            for kw, at in (({"table": {}}, 0), ({"light": {}}, 1), ({"light": {"cells": -(n // 2 + 1)}}, 1)):
                found, _lines, *names = self.drive(home, **kw)
                self.assertTrue(found[names[at]] and found[names[at]][0].startswith("blind"), (home, kw, found))
            found, _lines, _tab, lit = self.drive(home, light={"cells": -(n // 2)})
            self.assertFalse(any(x.startswith("blind") for x in found[lit]), (home, found))

    def test_the_light_counter_sees_the_view_and_is_taken_off_again(self):
        """path_cells itself, its solve replaced by reads of a real ReadView on a grid double: distinct cells by grade, not reads;
        a faded read counts under both its grades; a direct pinned read counts too. With the counter taken off the view before the
        reads nothing is seen, which the guard calls blind."""
        from types import SimpleNamespace as NS
        from unittest import mock
        from solver import crust_x0, read_view
        grid = NS(state=lambda p, t, field=None, pin=None: {"rho": 4e3, "dtdp": 1e-9, "field": "a",
                                                            "grade": "field" if p < 3e9 else "band"},
                  cell_of=lambda p, t: (int(t // 100), int(p // 1e9)), T=[1000.0, 2000.0],
                  x=[math.log(p) for p in (1e9, 3e9, 4e9, 5e9)],
                  folds=[{"zone": "z", "curve": "c", "walk_t_served_up": (1000.0, 2000.0)}])
        above = NS(material_id="above", at=lambda p, t: ((4e3 + p / 1e6, 1e-9, 1e3), None))
        real = {n: getattr(read_view.ReadView, n) for n in ("props", "pinned_state")}

        def solve(attached):
            def solve_i(_doc, _where, _route):
                if not attached:
                    for n, f in real.items():
                        setattr(read_view.ReadView, n, f)
                v = read_view.ReadView(grid, 1e5, "planted", handover=above, p_dataset=3e9)
                for p in (1.1e9, 1.2e9, 2.5e9, 3.5e9, 5e9):     # two in one cell; one faded; one above the fade
                    self.assertIsInstance(v.state(p, 1600.0), tuple, p)
                v.pinned_state(0.5e9, 1600.0, "a", ("z", "c", "up"))
                return 0.1, None
            return mock.patch.object(crust_x0, "solve_i", solve_i)
        with solve(True):
            light = path_cells(BODIES["mars"])[3]
        self.assertEqual({r: light_counts(c) for r, c in light.items()},
                         {"planted": {"field": 3, "band": 1, "fade": 1, "handover": 1, "cells": 5}})
        self.assertEqual({n: getattr(read_view.ReadView, n) for n in real}, real)
        with solve(False):
            self.assertEqual(path_cells(BODIES["mars"])[3], {})
        self.assertEqual(faults({}, {"cells": 3}, False), (["blind: 0 cells of 3"], []))

    def test_a_declaration_with_no_platform_is_red_not_a_skip(self):
        from unittest import mock
        lines = []
        with mock.patch(f"{__name__}.declared", return_value=(0.15982523090973674, None)), \
                mock.patch(f"{__name__}.path_cells", side_effect=AssertionError("solved")):
            with self.assertRaises(AssertionError) as cm:
                guard("venus", lines.append)
        self.assertIn("names no platform", str(cm.exception))
        self.assertEqual(lines, [])

    def test_a_table_cell_on_a_path_that_has_none_is_red_at_home(self):
        """Board 2-99: Venus's path meets no cell of the table; one met is a record without a pin."""
        from unittest import mock
        from solver import crust_x0
        dv, decl = declared(BODIES["venus"])
        (rid, want), = LIGHT["venus"].items()
        for home in (True, False):
            with mock.patch.object(crust_x0, "this_platform", return_value=decl if home else f"not-{decl}"), \
                    mock.patch(f"{__name__}.path_cells", return_value=(float(dv), {rid: (None, None)}, 0, {rid: None})), \
                    mock.patch(f"{__name__}.classify", return_value={"cells": 1}), \
                    mock.patch(f"{__name__}.light_counts", return_value=want):
                found = dict(guard("venus", lambda _line: None))
            self.assertEqual((bool(found[f"{rid} · table"]), found[f"{rid} · light"]), (home, []), found)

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
        self.assertEqual(faults(base, base, True), ([], []))
        self.assertTrue(any(x.startswith("beyond_end") for x in faults(planted, base, True)[0]))


if __name__ == "__main__":
    unittest.main()
