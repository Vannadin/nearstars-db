# 상 구간 행 시험 — 풀린 몸의 층별 행·이음·사건 끝·결정성·받아들인 패스만 읽기, 그리고 h2o·집합표 고정장치 (zones-prereg §4.2–§4.3, 사후 노트 1·3)
"""Tests of `rewrite/layers/zones-prereg.frozen.md` §4.2–§4.3 (artifacts blob 244711f0) and its post-freeze
notes 1 and 3 (names are read between the nodes; board 2-78, `pc/item3/zone-list/registration.frozen.md`).

Solved states (switch off): Earth 1700 K, Mars, Venus, Dante and Pandora as declared. Earth 1600 K with the switch on is
checked in the landing proof (solver/landing/zones_identity.py), not here (68 n1 on rev 1: ≈ 13 min). Every control
must go red. Fixtures (f) and (g), Between and OceanPath need no solve.

Run from the engine tree root:  <gate venv>/python -m unittest solver.tests.test_phase_zones
"""
import dataclasses
import math
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from solver import context, fall_sets, from_v1, phase_zones as pz, result
from solver import material_view as mv
from solver import solve as sv
from solver.tests._mutants import variant

REPO = Path(__file__).resolve().parents[2]


def _body(stem, t_pot=None):
    got = from_v1.load_v1(str(REPO / "engine" / "bodies" / f"{stem}.yaml"))
    body = got[0] if isinstance(got, tuple) else got
    if t_pot is not None:
        body = dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=t_pot))
    return body


_CACHE = {}


def _solve(stem, t_pot=None):
    """(answer, warm, body, views, acc) of one solve, the accepted pass captured from collect's own call."""
    key = (stem, t_pot)
    if key not in _CACHE:
        seen = {}
        real = pz.collect

        def spy(body, views, acc):
            seen.update(views=views, acc=acc)
            return real(body, views, acc)
        pz.collect = spy
        try:
            body = _body(stem, t_pot)
            ans, warm = sv.solve(body, context.Options())
        finally:
            pz.collect = real
        _CACHE[key] = (ans, warm, body, seen.get("views"), seen.get("acc"))
    return _CACHE[key]


def _rows(ans, layer):
    return [z for z in ans.zones if z.layer == layer]


class Type(unittest.TestCase):
    def test_zoned_answer_is_a_result_answer_named_answer(self):
        ans = _solve("earth", 1700.0)[0]
        self.assertIsInstance(ans, result.Answer)
        self.assertIsInstance(ans, pz.Answer)
        self.assertEqual(type(ans).__name__, "Answer")

    def test_plain_bytes_are_z1(self):
        # frozen Z1 as post-freeze note 2 has it: result.Answer's fields, then «zones», then «closure_residual»; without
        # those two, the base Answer's plain form exactly
        ans = _solve("earth", 1700.0)[0]
        p = result.plain(ans)
        self.assertEqual(list(p), ["type"] + [f.name for f in dataclasses.fields(result.Answer)] + ["zones", "closure_residual"])
        base = result.Answer(ans.quantities, ans.boundaries, ans.profiles, ans.missing, ans.notes, range=ans.range)   # range-flag: Answer.range
        self.assertEqual({k: v for k, v in p.items() if k not in ("zones", "closure_residual")}, result.plain(base))

    def test_result_py_edit_trips_the_fall_set_stamp(self):
        # post-freeze note 1: result.py is in the fall sets' read closure; a tree whose result.py differs refuses
        self.assertIn("result", fall_sets.closure(REPO))
        stamp = {"solver": {m: fall_sets.blob(REPO / "solver" / f"{m}.py") for m in fall_sets.closure(REPO)},
                 "engine_static": fall_sets.engine_static(REPO), "engine": {}, "solver_data": {},
                 "switches": fall_sets._switches()}
        fall_sets.check_stamp(stamp, REPO, "unplanted")                 # the unplanted tree passes its own stamp
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for top in ("engine",):
                os.symlink(REPO / top, root / top)
            (root / "solver").mkdir()
            for f in (REPO / "solver").iterdir():
                if f.name != "result.py":
                    os.symlink(f, root / "solver" / f.name)
            shutil.copy(REPO / "solver" / "result.py", root / "solver" / "result.py")
            with open(root / "solver" / "result.py", "a", encoding="utf-8") as fh:
                fh.write("\n# planted\n")
            with self.assertRaises(Exception) as cm:
                fall_sets.check_stamp(stamp, root, "planted")
            self.assertIn("solver/result.py", str(cm.exception))


class Rows(unittest.TestCase):
    def test_earth_1700_off(self):
        ans = _solve("earth", 1700.0)[0]
        lith, mantle, core = _rows(ans, "lithosphere"), _rows(ans, "mantle"), _rows(ans, "core")
        self.assertEqual([z.label for z in lith], ["mgsio3_en"])
        self.assertEqual([z.label for z in mantle], ["mgsio3_en", "mgsio3_prem"])
        self.assertEqual(mantle[0].base_by, "event:seam:2.383e+10")
        self.assertEqual(mantle[0].base, mantle[1].top)
        self.assertAlmostEqual(mantle[0].base[2], 2.383e10, delta=2.383e10 * 1e-9)
        self.assertFalse(any(z.top_by == "event:seam:2e+10" or z.base_by == "event:seam:2e+10" for z in ans.zones))
        self.assertEqual([z.label for z in core], ["fe_prem"])
        self.assertEqual(core[0].record_phases, 1)
        self.assertEqual(core[0].single_phase_why, pz.FE_PREM_WHY)
        self.assertEqual(pz.check_rows(ans), [])

    def test_mars_declared_off(self):
        ans, _w, _b, views, _acc = _solve("mars")
        self.assertEqual([z.label for z in _rows(ans, "mantle")], ["mantle_assemblage"])
        self.assertEqual([z.label for z in _rows(ans, "basal")], ["mantle_assemblage"])
        core = _rows(ans, "core")
        self.assertEqual(len(core), 1)
        self.assertTrue(core[0].label.startswith("fe_core_"), core[0].label)
        self.assertEqual(core[0].record_phases, max(1, len(views["core"].mat.phases)))
        self.assertEqual(pz.check_rows(ans), [])

    def test_venus_dante_pandora_rows_hold(self):
        for stem in ("venus", "dante_fixture", "pandora"):
            with self.subTest(body=stem):
                ans = _solve(stem)[0]
                self.assertIsInstance(ans, result.Answer, ans)
                self.assertTrue(ans.zones)
                self.assertEqual(pz.check_rows(ans), [])


def LOWER():
    """A collector that reads each piece at its lower point instead of its middle (note 3; the control of test_c)."""
    return variant(pz._zones, "p = 0.5 * (a[2] + b[2])", "p = b[2]")


class Checks(unittest.TestCase):
    def test_a_tiling_control_drop_one_row(self):
        ans = _solve("earth", 1700.0)[0]
        cut = dataclasses.replace(ans, zones=tuple(z for z in ans.zones if z.label != "mgsio3_en" or z.layer != "mantle"))
        self.assertTrue(pz.check_rows(cut))

    def test_b_control_events_ignored_splits_between_nodes(self):
        ans, _w, body, views, acc = _solve("earth", 1700.0)
        zones = pz.collect(body, views, dataclasses.replace(acc, events_at=[]))
        self.assertIn("between_nodes", [z.base_by for z in zones])
        self.assertTrue(pz.check_rows(dataclasses.replace(ans, zones=zones)))

    def test_b_control_a_landed_edge_put_between_two_reads_is_red(self):
        ans, _w, body, views, acc = _solve("earth", 1700.0)
        with mock.patch.object(pz, "_zones", variant(pz._zones, "if j == 0 and stands[k]:", "if False:")):
            zones = pz.collect(body, views, acc)
        self.assertTrue(pz.check_rows(dataclasses.replace(ans, zones=zones)))

    def test_b_control_reads_just_below_the_lower_point_are_red(self):
        ans, _w, body, views, acc = _solve("earth", 1700.0)
        # just below the point: on a landed edge itself the read may still give the name above it (2-75 lands exactly there)
        below = variant(pz._zones, "p = 0.5 * (a[2] + b[2])", "p = b[2] * (1.0 + 1e-9)")
        with mock.patch.object(pz, "_zones", below):
            zones = pz.collect(body, views, acc)
        self.assertTrue(pz.check_rows(dataclasses.replace(ans, zones=zones)))

    def _reads(self):
        """(layer's node pressures, pressures read) of every layer of Earth 1700 K, the accepted pass collected again."""
        _ans, _w, body, views, acc = _solve("earth", 1700.0)
        real, got = pz._read, {}
        layer_of = {id(v): k for k, v in views.items()}

        def spy(view, mid, p, t):
            got.setdefault(layer_of[id(view)], []).append(p)
            return real(view, mid, p, t)
        with mock.patch.object(pz, "_read", spy):
            pz.collect(body, views, acc)
        return [({y[1] for _m, y, _k in path}, got[lid]) for lid, path in acc.profiles.items()]

    def test_c_no_read_falls_on_a_node(self):
        on = lambda: [sum(p in nodes for p in reads) for nodes, reads in self._reads()]
        self.assertEqual(set(on()), {0})
        with mock.patch.object(pz, "_zones", LOWER()):
            self.assertTrue(all(on()))

    def test_d_determinism_and_warm_start(self):
        ans, warm, body, _v, _a = _solve("earth", 1700.0)
        again, _w2 = sv.solve(body, context.Options())
        self.assertEqual(result.plain(again.zones), result.plain(ans.zones))
        warmed, _w3 = sv.solve(body, context.Options(), warm)
        self.assertEqual(result.plain(warmed.zones), result.plain(ans.zones))

    def test_e_reads_only_the_accepted_pass(self):
        real, calls = pz._read, [0]

        def spy(*a):
            calls[0] += 1
            return real(*a)
        pz._read = spy
        try:
            ans, _w = sv.solve(_body("earth", 1700.0), context.Options())
        finally:
            pz._read = real
        views, want = _solve("earth", 1700.0)[3], 0
        for lid, cols in ans.profiles.items():             # one read a piece, two an edge of a record view (note 3)
            want += sum(b - a > pz.SAME_P * b for a, b in zip(cols["P"], cols["P"][1:]))
            if isinstance(views[lid], mv.RecordView) and not pz._assemblage_family(views[lid]):
                want += 2 * (len(_rows(ans, lid)) - 1)
        self.assertEqual(calls[0], want)


class _NoReadView:
    """A duck-typed view the solver accepts with state() alone (test_solve's Uniform): no phase_read, no mat.phase_at."""

    def __init__(self, rho, mat=None):
        self.rho, self.mat, self.p_floor = rho, mat, 0.0

    def state(self, p, t, guess):
        return (self.rho, 0.0, ())


def _two_layer(mantle_mat=None):
    from solver import body as b
    layers = (b.Layer("core", "core", "x", b.Extent("mass_fraction", 0.5)), b.Layer("mantle", "mantle", "y"))
    body = b.Body("fixture", "planet", b.SurfaceState(5.0e24, t_pot=0.0), layers, b.Closure("R", 1e5, 1e8))
    return body, {"core": _NoReadView(6000.0), "mantle": _NoReadView(3000.0, mantle_mat)}


class NoRead(unittest.TestCase):
    """Zones note 2: a view with no phase read gives one disclosed row per entered layer, never a raise and never a _read
    call; §4.3 (b) counts that row as a finding. Engine 55794a9f raised TypeError here (30 suite errors on the PC)."""

    def _solve(self, views_body):
        body, views = views_body
        real, calls = pz._read, [0]

        def spy(*a):
            calls[0] += 1
            return real(*a)
        pz._read = spy
        try:
            ans, _w = sv.solve(body, views=views)
        finally:
            pz._read = real
        return ans, calls[0]

    def test_no_read_layers_give_one_disclosed_row_each(self):
        ans, calls = self._solve(_two_layer())
        self.assertIsInstance(ans, pz.Answer, getattr(ans, "text", ans))
        self.assertEqual(calls, 0)
        self.assertEqual(set(ans.profiles), {"core", "mantle"})
        for lid in ("mantle", "core"):
            rows = _rows(ans, lid)
            self.assertEqual(len(rows), 1, rows)
            z, cols = rows[0], ans.profiles[lid]
            self.assertEqual((z.label, z.record_phases, z.single_phase_why, z.crossings),
                             (pz.ZONE_NO_READ, 1, pz.NO_READ_WHY, ()))
            self.assertEqual(z.top[0], cols["m"][0])
            self.assertEqual(z.base[0], cols["m"][-1])
        self.assertEqual([z.layer for z in ans.zones], ["mantle", "core"])
        self.assertEqual(_rows(ans, "mantle")[0].base_by, _rows(ans, "core")[0].top_by)
        bad = pz.check_rows(ans)
        self.assertEqual(sorted(x.split(":")[0] for x in bad), ["(b) core", "(b) mantle"], bad)

    def test_control_a_view_with_phase_at_is_read(self):
        ph = SimpleNamespace(name="y_ph", p_min=0.0, p_max=float("inf"), gamma_sets=None)
        mat = SimpleNamespace(phases=(ph,), phase_at=lambda p: ph)
        ans, calls = self._solve(_two_layer(mat))
        self.assertIsInstance(ans, pz.Answer, getattr(ans, "text", ans))
        self.assertGreater(calls, 0)
        self.assertEqual({z.label for z in _rows(ans, "mantle")}, {"y_ph"})
        self.assertEqual({z.label for z in _rows(ans, "core")}, {pz.ZONE_NO_READ})

    def test_control_planted_always_read_raises_as_55794a9f(self):
        real = pz._has_read
        pz._has_read = lambda view: True
        try:
            with self.assertRaisesRegex(TypeError, "has no phase read"):
                sv.solve(*_two_layer()[:1], views=_two_layer()[1])
        finally:
            pz._has_read = real


#: shipped bodies that from_v1 refuses by design (giant without a declared composition; brown dwarfs out of scope)
REFUSED_AT_LOAD = {"alpha_centauri_a_b", "luhman_16_a", "luhman_16_b"}


class ShippedViewsHaveARead(unittest.TestCase):
    """Zones note 2, 68 n2: «no shipped view hits the no-read branch» as a guard. Every view solve builds for a shipped
    body (switch off and on, and a composition closure's rebuilt layer at lo and hi), and every engine MATERIALS entry a
    LegacyView can hold, has a phase read by phase_zones' own predicate."""

    def test_every_engine_material_has_phase_at(self):
        from solver import legacy_materials as lm
        mats = dict(lm.interior.MATERIALS)
        self.assertGreater(len(mats), 0)
        self.assertEqual([k for k, m in mats.items() if not pz._has_read(SimpleNamespace(mat=m))], [])
        self.assertTrue(pz._has_read(SimpleNamespace(mat=lm.interior.BasalConstDensity(4050.0))))

    def test_every_shipped_body_view_has_a_read(self):
        from solver import legacy_materials as lm
        stems = sorted(p.stem for p in (REPO / "engine" / "bodies").glob("*.yaml"))
        refused, seen = set(), 0
        for stem in stems:
            got = from_v1.load_v1(str(REPO / "engine" / "bodies" / f"{stem}.yaml"))
            body0 = got[0] if isinstance(got, tuple) else got
            if isinstance(body0, result.Refusal):
                refused.add(stem)
                continue
            for sil in (False, True):
                # crust step 5 (note 3): a declared crust refuses on the record route by name (crust_card_record_route,
                # pinned by test_s10.ShippedCrustRecordRoute); with the switch on, this test reads the body without its
                # crust keys — its subject (every view has a read) and its checks are unchanged
                body = body0
                if sil and any(l.role == "crust" for l in body0.layers):
                    from solver import crust_x0
                    body = crust_x0.load_file_without_crust(REPO / "engine" / "bodies" / f"{stem}.yaml")
                lm.reset_engine_state()
                reg = sv.registry_for(body, context.Options(silicate_records=sil), None)
                self.assertNotIsInstance(reg, result.Refusal, (stem, sil))
                views = sv._views(body, registry=reg, silicate=sil)
                self.assertNotIsInstance(views, result.Refusal, (stem, sil, getattr(views, "text", "")))
                sets = [views]
                if body.closure.kind == "composition":
                    sets += [sv._views_at(body, views, x) for x in (body.closure.lo, body.closure.hi)]
                for vs in sets:
                    for lid, v in vs.items():
                        seen += 1
                        self.assertTrue(pz._has_read(v), (stem, sil, lid, type(v).__name__))
        self.assertEqual(refused, REFUSED_AT_LOAD)          # a new shipped body is checked, not silently skipped
        self.assertGreater(seen, 0)

    def test_control_a_material_without_phase_at_has_no_read(self):
        from solver import legacy_materials as lm
        mat = lm.interior.MATERIALS["silicate"]
        self.assertTrue(pz._has_read(SimpleNamespace(mat=mat)))
        self.assertFalse(pz._has_read(SimpleNamespace(mat=SimpleNamespace(phases=getattr(mat, "phases", ())))))
        self.assertFalse(pz._has_read(SimpleNamespace(mat=None)))


def _fixture_acc(layer_id, path, events, coexist=()):
    return SimpleNamespace(profiles={layer_id: path}, boundaries=[], floor_end=False, coexist=list(coexist),
                           events_at=[(layer_id, name, m, y) for name, m, y in events])


def _h2o(t_pot=250.0):
    from solver import material_registry as mr
    return mv.RecordView(mv.thaw_plain(mr.load().records["h2o"]), t_pot)


class _Drawn(mv.RecordView):
    """A record view whose phases are drawn: `names[i]` from edges[i − 1] to edges[i], in P. `joins`: declared at P."""

    def __init__(self, edges, names, joins=()):
        self.edges, self.names, self.material_id, self.phases = edges, names, "drawn", [None] * len(set(names))
        self.record = {"source_joins": [{"between": list(ids), "p": {"value": p}, "t": {"value": 1e9}} for p, ids in joins]}

    def phase_read(self, p, t):
        return self.names[sum(p >= e for e in self.edges)]


def _list(view, ps, events=(), coexist=()):
    """[(label, P of the base, base_by)] of one layer with nodes at `ps`; `events`: (name, P); `coexist`: (curve, in, out)."""
    y = lambda p: (7e6 - p / 1e6, p, 300.0, 300.0, 0.0, 0.0)
    m = lambda p: -p                                                  # keeps two touching nodes apart
    segs = [{"kind": "segment", "layer": "l", "curve": c, "entry": (m(p), p, 300.0), "exit": q and (q, 300.0)} for c, p, q in coexist]
    acc = _fixture_acc("l", [(m(p), y(p), None) for p in ps], [(name, m(p), y(p)) for name, p in events], segs)
    zones = pz.collect(SimpleNamespace(layers=[SimpleNamespace(id="l", material="drawn")]), {"l": view}, acc)
    assert zones[0].top == (m(ps[0]), y(ps[0])[0], ps[0], 300.0) and zones[-1].base[2] == ps[-1]
    assert all(a.base == b.top and a.base_by == b.top_by for a, b in zip(zones, zones[1:]))
    return [(z.label, z.base[2], z.base_by) for z in zones]


class Between(unittest.TestCase):
    """2-78 Z5: each part of the rule by hand, and the rule without that part is red."""

    def red(self, want, fn, *pairs, view, **k):
        """The list is `want`; with the source of pz.<fn> changed by each (old, new) it is not."""
        self.assertEqual(_list(view, **k), want)
        for old, new in pairs:
            with mock.patch.object(pz, fn, variant(getattr(pz, fn), old, new)):
                self.assertNotEqual(_list(view, **k), want, new)

    NO_STRETCH = ("on = next((c for lo, hi, c in stretches if lo < p and (hi is None or p < hi)), None)", "on = None")

    def test_a_stretch_whose_ends_carry_other_names(self):
        v = _Drawn([2e9, 5e9], ["a", "b", "c"])
        self.red([("a", 2e9, "event:coexist-in:K"), ("coexist:K", 5e9, "event:coexist-out:K"), ("c", 8e9, "centre")],
                 "_zones", self.NO_STRETCH, view=v, ps=[1e9, 2e9, 3e9, 5e9, 8e9], coexist=[("K", 2e9, 5e9)],
                 events=[("phase:a|c", 2e9), ("coexist-in:K", 2e9), ("seam:5e9", 5e9)])

    def test_a_layer_that_ends_on_the_curve(self):
        self.red([("a", 2e9, "event:coexist-in:K"), ("coexist:K", 5e9, "centre")], "_zones",
                 self.NO_STRETCH, ("(hi is None or p < hi)", "(hi is not None and p < hi)"),
                 view=_Drawn([2e9], ["a", "b"]), ps=[1e9, 2e9, 3e9, 5e9], coexist=[("K", 2e9, None)])

    def test_two_stretches(self):
        v = _Drawn([2e9, 3e9, 5e9, 6e9], ["a", "b", "c", "d", "e"])
        self.red([("a", 2e9, "event:coexist-in:K"), ("coexist:K", 3e9, "event:coexist-out:K"),
                  ("c", 5e9, "event:coexist-in:L"), ("coexist:L", 6e9, "event:coexist-out:L"), ("e", 8e9, "centre")],
                 "_zones", self.NO_STRETCH, ("for lo, hi, c in stretches if", "for lo, hi, c in stretches[:1] if"),
                 view=v, ps=[1e9, 2e9, 2.5e9, 3e9, 4e9, 5e9, 5.5e9, 6e9, 8e9], coexist=[("K", 2e9, 3e9), ("L", 5e9, 6e9)])

    def test_a_node_a_digit_before_the_entry(self):
        # as in one stored answer: the piece belongs to the stretch by its middle, not by its upper point
        p = 2345435949.5708423
        self.red([("a", p - 7e-5, "event:coexist-in:K"), ("coexist:K", 5e9, "event:coexist-out:K"), ("c", 8e9, "centre")],
                 "_zones", ("if lo < p and", "if lo <= a[2] and"),
                 view=_Drawn([p, 5e9], ["a", "b", "c"]), ps=[1e9, p - 7e-5, 3e9, 5e9, 8e9], coexist=[("K", p, 5e9)])

    def test_an_ordinary_node_that_touches_a_landed_one(self):
        p, want = 2e9, [("a", 2e9, "event:phase:a|b"), ("b", 3e9, "centre")]
        k = dict(view=_Drawn([p], ["a", "b"]), events=[("phase:a|b", p)])
        self.assertEqual(_list(ps=[1e9, p, math.nextafter(p, 1e10), 3e9], **k), want)
        self.red(want, "_points", ("if name and not out[-1][1]:", "if False:"), ps=[1e9, math.nextafter(p, 0), p, 3e9], **k)

    def test_a_declared_join_between_two_nodes(self):
        want = [("a", 2.3e9, "join:a+b"), ("b", 2.5e9, "event:phase:b|c"), ("c", 4e9, "centre")]
        k = dict(ps=[1e9, 2.5e9, 4e9], events=[("phase:b|c", 2.5e9)])
        self.assertEqual(_list(_Drawn([2.3e9, 2.5e9], ["a", "b", "c"], [(2.3e9, "ab")]), **k), want)
        self.assertNotEqual(_list(_Drawn([2.3e9, 2.5e9], ["a", "b", "c"]), **k), want)        # not declared

    def test_an_undeclared_change(self):
        # b lies in the piece above the node that sees it: only the fine reads find where it begins
        got = _list(_Drawn([1.21e9, 2.505e9], ["a", "b", "c"]), [1e9, 1.6e9, 4e9])
        self.assertEqual([x for x, _p, _by in got], ["a", "b", "c"])
        for (_x, p, by), edge, step in zip(got, (1.21e9, 2.505e9), (2e6, 1e7)):
            self.assertEqual(by, "between_nodes")
            self.assertLessEqual(abs(p - edge), step)
        with mock.patch.object(pz, "_fine_pressures", lambda p0, p1: [0.5 * (p0 + p1)]):
            self.assertNotEqual([x for x, _p, _by in _list(_Drawn([1.21e9, 2.505e9], ["a", "b", "c"]), [1e9, 1.6e9, 4e9])],
                                ["a", "b", "c"])

    def test_a_point_that_does_not_show_the_change_lends_neither_name_nor_place(self):
        # the change stands 4 MPa from a declared join of two other phases, nearer than a fine step (64, 28 Dec)
        for p, who in ((2.304e9, "join"), (2.296e9, "join"), (2.304e9, "event"), (2.296e9, "event")):
            with self.subTest(p=p, who=who):
                v = _Drawn([p], ["a", "b"], [(2.3e9, "xy")] if who == "join" else [])
                k = dict(ps=[1e9, 2.3e9, 4e9], events=[("seam:x", 2.3e9)]) if who == "event" else dict(ps=[1e9, 4e9])
                (a, edge, by), (b, _end, _c) = _list(v, **k)
                self.assertEqual((a, b, by), ("a", "b", "between_nodes"))
                self.assertLess(abs(edge - p), 1e7)
                self.assertNotEqual(edge, 2.3e9)
                with mock.patch.object(pz, "_zones", variant(pz._zones, "if name is None:\n            return False", "return True")):
                    self.assertEqual(_list(v, **k)[0][1], 2.3e9)

    def test_an_undeclared_and_a_landed_change_within_one_fine_step(self):
        # the reads just beside the landed point see the short zone b, and the landed edge keeps its name and place
        want = ["a", "b", "c"]
        v, k = _Drawn([2.297e9, 2.3e9], want), dict(ps=[1e9, 2.3e9, 4e9], events=[("phase:b|c", 2.3e9)])
        got = _list(v, **k)
        self.assertEqual([x for x, _p, _by in got], want)
        self.assertEqual(got[1][1:], (2.3e9, "event:phase:b|c"))
        self.assertLess(abs(got[0][1] - 2.297e9), 1e7)
        with mock.patch.object(pz, "_zones", variant(pz._zones, "for k, got in zip((i - 1, i), sides.get(i, ())):", "for k, got in ():")):
            self.assertNotEqual([x for x, _p, _by in _list(v, **k)], want)


#: the ocean of Earth with 30 % water at 1600 K (artifacts pc/item3/zone-list/out/samples.json.gz), thinned: P (Pa), T (K)
OCEAN = ((3536.8, 300.0), (683531000.7, 320.95662676), (1304055610.6, 339.84010128), (2113460054.66, 360.95290571),
         (2251618328.379193, 364.1590927514668), (2345435949.5708423, 366.27592342848436), (4010080136.2, 479.22052496),
         (8550786087.99, 669.99726296), (12072923176.583645, 774.0360409691857), (15402826789.1, 829.64700178),
         (26929278416.1, 987.52646581))
CURVE = "melt:water1+water2|VI+vii_x"


class OceanPath(unittest.TestCase):
    """2-78 Z4: the wet body's path, whose list has four zones, read with the shipped h2o record."""

    def names(self, nodes):
        y = lambda p, t: (1.0, p, t, t, 0.0, 0.0)
        (p_in, t_in), (p_out, t_out) = OCEAN[5], OCEAN[8]
        m = {p: 6e24 - p * 1e12 for p, _t in nodes}
        acc = _fixture_acc("ocean", [(m[p], y(p, t), None) for p, t in nodes], [("coexist-in:" + CURVE, m[p_in], y(p_in, t_in))],
                           [{"kind": "segment", "layer": "ocean", "curve": CURVE, "entry": (m[p_in], p_in, t_in), "exit": (p_out, t_out)}])
        zones = pz.collect(SimpleNamespace(layers=[SimpleNamespace(id="ocean", material="h2o")]), {"ocean": _h2o(300.0)}, acc)
        return [(z.label, z.base[2], z.base_by) for z in zones]

    def test_the_list_whatever_the_nodes(self):
        want = [("water1", 2.3e9, "join:water1+water2+water2_hot"), ("water2", OCEAN[5][0], "event:coexist-in:" + CURVE),
                ("coexist:" + CURVE, OCEAN[8][0], "event:coexist-out:" + CURVE), ("vii_x", OCEAN[-1][0], "centre")]
        mid = lambda a, b: tuple(0.5 * (x + y) for x, y in zip(a, b))
        self.assertEqual(self.names(OCEAN), want)
        self.assertEqual(self.names([OCEAN[i] for i in (0, 5, 8, 10)]), want)                  # no other node at all
        self.assertEqual(self.names(sorted({*OCEAN, *(mid(a, b) for a, b in zip(OCEAN, OCEAN[1:]))})), want)
        with mock.patch.object(pz, "_declared", lambda view: []):
            self.assertNotIn("join:water1+water2+water2_hot", [by for _x, _p, by in self.names(OCEAN)])

    def test_an_ice_change_near_the_waters_join(self):
        # 64's case: along 340 K the record goes from VI to vii_x at 2.177 GPa, and the declared join stands at 2.3
        y = lambda p: (1.0, p, 340.0, 340.0, 0.0, 0.0)
        acc = _fixture_acc("ocean", [(-p, y(p), None) for p in (1.98e9, 2.02e9, 2.6e9)], [])
        go = lambda: pz.collect(SimpleNamespace(layers=[SimpleNamespace(id="ocean", material="h2o")]), {"ocean": _h2o(300.0)}, acc)
        zones = go()
        self.assertEqual([z.label for z in zones], ["VI", "vii_x"])
        self.assertEqual(zones[0].base_by, "between_nodes")
        self.assertLess(abs(zones[0].base[2] - 2.177e9), 1e7)
        with mock.patch.object(pz, "_zones", variant(pz._zones, "if name is None:\n            return False", "return True")):
            self.assertEqual(go()[0].base[2], 2.3e9)


class Fixtures(unittest.TestCase):
    def test_f_record_view_h2o_rows_split_at_landed_events(self):
        t, view = 250.0, _h2o()
        ps = [1e5 * 1.25 ** k for k in range(0, 45)]                  # 0.1 MPa to ≈ 1.8 GPa along 250 K
        fine = [1e5 * 1.25 ** (k / 100) for k in range(0, 4401)]      # the true list: the record read a hundred times finer
        reads = [view.phase_read(p, t) for p in fine]
        self.assertTrue(all(isinstance(r, str) for r in reads))
        events, truth = [], reads[:1]
        for lo, hi, x, r in zip(fine, fine[1:], reads, reads[1:]):
            if r != x:
                for _ in range(60):                                   # land the change by bisection, as a stepper would
                    mid = 0.5 * (lo + hi)
                    lo, hi = (mid, hi) if view.phase_read(mid, t) == x else (lo, mid)
                events.append((f"phase:{x}|{r}", hi))
                truth.append(r)
        self.assertGreater(len(truth), 2)
        y = lambda p: (1.0, p, t, t, 0.0, 0.0)
        place = {p: float(k) for k, p in enumerate(sorted(ps + [p for _n, p in events]))}
        nodes = [(m, y(p), None) for p, m in place.items()]
        acc = _fixture_acc("ocean", nodes, [(name, place[p], y(p)) for name, p in events])
        layer = SimpleNamespace(id="ocean", material="h2o")
        zones = pz.collect(SimpleNamespace(layers=[layer]), {"ocean": view}, acc)
        self.assertEqual([z.label for z in zones], truth)
        self.assertEqual([z.base_by for z in zones[:-1]], [f"event:{name}" for name, _p in events])
        self.assertEqual([z.base[2] for z in zones[:-1]], [p for _n, p in events])
        self.assertEqual(zones[0].record_phases, len(view.phases))
        # a piece whose middle is a Stop reads stop:<kind> (§2.2, n5): two nodes far outside the data
        far = lambda p: (1.0, p, 5000.0, 5000.0, 0.0, 0.0)
        stop_nodes = nodes[:2] + [(2.5, far(2e5), None), (2.6, far(3e5), None)]
        zs = pz.collect(SimpleNamespace(layers=[layer]), {"ocean": view}, _fixture_acc("ocean", stop_nodes, []))
        self.assertIn("stop:refused", [z.label for z in zs])

    def test_g_assemblage_rows_one_row_with_crossings(self):
        from solver import material_assemblage as ma

        class Fake(ma.AssemblageView):
            def __init__(self):
                self.material_id = "silicate_slb_fake"

            def phase_read(self, p, t):
                return "slb_assemblage"
        y = lambda p: (1.0, p, 1600.0, 1600.0, 0.0, 0.0)
        nodes = [(float(k), y(1e9 * k), None) for k in range(8)]
        events = [("seam:3e+09", 3.0, y(3e9)), ("phase:edge61:a|b", 2.0, y(2e9)),
                  ("coexist-in:phase:swap1:a|c", 4.0, y(4e9)), ("coexist-out:phase:swap1:a|c", 5.0, y(5e9))]
        layer = SimpleNamespace(id="mantle", material="silicate")
        zones = pz.collect(SimpleNamespace(layers=[layer]), {"mantle": Fake()}, _fixture_acc("mantle", nodes, events))
        self.assertEqual(len(zones), 1)
        self.assertEqual(zones[0].label, "slb_assemblage")
        self.assertEqual(zones[0].single_phase_why, pz.ASSEMBLAGE_WHY)
        self.assertEqual([c[0] for c in zones[0].crossings],
                         ["phase:edge61:a|b", "coexist-in:phase:swap1:a|c", "coexist-out:phase:swap1:a|c"])


if __name__ == "__main__":
    unittest.main()
