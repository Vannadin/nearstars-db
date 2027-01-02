# 지각 x₀ R-mid 시험 — 엄격 모드 거절·캐시 무접촉, 평소 모드 재계산 배선, 지각 뺀 몸 재구성(G-R0), 키 다섯 항목마다 캐시가 안 새는지, 동시 쓰기, 무거운 쪽은 solve (i) 재현(G-R1, crust_x0 의 판정)과 평소 풀이(G-R3) (지각 기록 경로 사후 노트 4)
"""Crust record-route post-freeze note 4 (§1.2 = R-mid): acceptance G-R0 … G-R6 and N7 inverted.

Light (zero-solve: registries and views are built, `inward` and the closure are stubbed to fail):
- G-R0: `crust_x0_mid.free_body` of the crusted Body equals `crust_x0.load_without_crust` of its file;
- G-R2 / G-R6: a stale stamp refuses crust_x0_stale and a missing block crust_x0_route, under x0_strict=True and
  separately under GATE_RUNNING=1, and a primed cache is neither read nor written;
- G-R2b: run_oracle's member solve meets the guard in the run's mode (member_of passes x0_strict), and its header
  names the mode; run_oracle is strict by default and ordinary only under --x0 ordinary;
- G-R3's wiring: ordinary mode recomputes (a cache hit here), re-enters with the x₀-set body and adds the Note; a
  solve (i) without an Answer refuses crust_x0_unsolved;
- G-R4: each of the key's five terms, changed alone, keeps a primed wrong x₀ from being served; a set unkeyable env
  refuses; the env lists equal env_tiers.yaml's path and behaviour classes;
- G-R5: two processes writing one key leave one whole file, and a reader polling meanwhile never sees half of one;
- r2 on note 4: every member_of call site passes x0_strict, and the measuring and landing tools build strict Options.
Heavy (NEARSTARS_HEAVY=1): G-R1 (solve (i) recomputed gives the body-file block by crust_x0's own verdict, Mars and Venus) and
G-R3 (a stale Venus solves in ordinary mode, carries the Note with G-R1's x₀; two cache values give two solve_ids).
Every test points XDG_CACHE_HOME at its own temporary directory."""
import dataclasses
import json
import multiprocessing
import os
import tempfile
import unittest
import unittest.mock as mock
import warnings
from pathlib import Path

import yaml

from solver import context, crust_x0, from_v1, refusals, result
from solver import crust_x0_mid as xm
from solver import material_assemblage as ma
from solver import solve as sv

HERE = Path(__file__).resolve().parent.parent.parent
REC = "crust_inversion_x0_records"


def _doc(name):
    return yaml.safe_load((HERE / "engine" / "bodies" / f"{name}.yaml").read_text(encoding="utf-8"))


def _write(doc, td, name):
    f = Path(td) / f"{name}.yaml"
    f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return f


def _load(doc, name):
    with tempfile.TemporaryDirectory() as td:
        got = from_v1.load_v1(str(_write(doc, td, name)), silicate_records=True)
    return got[0]


def _stale_doc(name):
    """The shipped document with one digit of its record-route stamp changed (the block is stale)."""
    doc = _doc(name)
    views = doc["inputs"][REC]["views"]
    lid = sorted(views)[0]
    s0 = views[lid]
    i = s0.index("@") + 1
    views[lid] = s0[:i] + ("0" if s0[i] != "0" else "1") + s0[i + 1:]
    return doc


def _missing_doc(name):
    doc = _doc(name)
    doc["inputs"].pop(REC)
    doc.get("units", {}).pop(REC, None)
    return doc


def _views_now(body):
    opt = context.Options(silicate_records=True)
    return sv.views_stamp(sv._views(body, registry=sv.registry_for(body, opt), silicate=True))


def _no_solve():
    def boom(*a, **k):
        raise AssertionError("an integration or closure call ran")
    return mock.patch.multiple(sv, inward=boom), mock.patch("solver.closure.solve_scalar", boom)


def _ordinary():
    """os.environ without the gate switch (restored after): ordinary mode is reachable in a test under the gate."""
    p = mock.patch.dict(os.environ)
    p.start()
    os.environ.pop("GATE_RUNNING", None)
    return p


def _core_x0(body):
    core = next(l for l in body.layers if l.id == "core")
    return core.extent.value if body.name == "Venus" else core.composition.value["S"]


def _x0_check(name, x0):
    """crust-rmid (pc/crust-rmid/registration.frozen.md 256dca39): the record-route block's x₀ of `name` against x0 by
    crust_x0's own machine verdict — within X0_LINE on the declaring platform, DRIFT within B_X0 elsewhere. A source with no
    «· platform …» fails the test: no default platform. → (rc, line)"""
    block = _doc(name)["inputs"][REC]
    m = crust_x0.PLATFORM_RE.search(block["source"])
    if m is None:
        raise AssertionError(f"{name}'s record-route x₀ source names no platform: {block['source']!r}")
    return crust_x0.machine_verdict(block["value"], x0, m.group(1), crust_x0.this_platform())


class X0Check(unittest.TestCase):
    """crust-rmid A2: the helper itself, no solve (this_platform patched)."""

    def _block(self):
        return _doc("mars")["inputs"][REC]

    def _here(self, plat):
        return mock.patch.object(crust_x0, "this_platform", return_value=plat)

    def _decl(self):
        return crust_x0.PLATFORM_RE.search(self._block()["source"]).group(1)

    def test_a_drift_within_b_off_the_declaring_platform_passes(self):
        v = self._block()["value"]
        with self._here("Other-x0"):
            rc, line = _x0_check("mars", v * (1.0 + crust_x0.B_X0 / 2))
        self.assertEqual(rc, 0, line)
        self.assertTrue(line.startswith("DRIFT: "), line)

    def test_b_a_move_of_two_b_off_the_declaring_platform_is_red(self):
        v = self._block()["value"]
        with self._here("Other-x0"):
            rc, line = _x0_check("mars", v * (1.0 + 2 * crust_x0.B_X0))
        self.assertEqual(rc, 1, line)
        self.assertIn(f"B {crust_x0.B_X0:g} (set)", line)

    def test_c_the_declaring_platform_has_its_own_line(self):
        """Crust step 5's post-freeze note 5 (board 2-102): one ulp is MOVED and passes, twice the line is red."""
        import math
        v = self._block()["value"]
        with self._here(self._decl()):
            self.assertEqual(_x0_check("mars", v)[0], 0)
            rc, line = _x0_check("mars", math.nextafter(v, math.inf))
            far, text = _x0_check("mars", v * (1.0 + 2 * crust_x0.X0_LINE))
        self.assertEqual((rc, line.split(":")[0]), (0, "MOVED"), line)
        self.assertEqual((far, text.split(":")[0]), (1, "DIFFER"), text)
        self.assertNotIn("B ", line + text)

    def test_d_a_source_without_a_platform_fails(self):
        d = json.loads(json.dumps(_doc("mars")))
        d["inputs"][REC]["source"] = d["inputs"][REC]["source"].split(" · platform ")[0]
        with mock.patch(f"{__name__}._doc", return_value=d):
            with self.assertRaises(AssertionError):
                _x0_check("mars", d["inputs"][REC]["value"])


class _Cache(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        p = mock.patch.dict(os.environ, {"XDG_CACHE_HOME": self.td.name})
        p.start()
        self.addCleanup(p.stop)

    def prime(self, body, x0):
        """A cache file under `body`'s real key, holding `x0`: (key, path, bytes, mtime_ns)."""
        terms = xm.key_terms(xm.free_body(body))
        key = xm.key_of(terms)
        xm.write(key, x0, terms)
        f = xm.cache_dir() / f"{key}.json"
        return key, f, f.read_bytes(), f.stat().st_mtime_ns


class FreeBody(unittest.TestCase):
    """G-R0: one crust-free body. Key term 1 and G-R1 stand on it."""

    def test_rebuild_equals_load_without_crust(self):
        for name in ("mars", "venus"):
            body, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=True)
            free = xm.free_body(body)
            want = crust_x0.load_file_without_crust(f"engine/bodies/{name}.yaml")
            with self.subTest(body=name):
                self.assertEqual(sv._canonical(free), sv._canonical(want))
                for f in dataclasses.fields(want):
                    if f.name != "notes":                   # from_v1's notes are the only difference, and no solve reads them
                        self.assertEqual(getattr(free, f.name), getattr(want, f.name), f.name)

    def test_missing_block_with_x0_equals_the_block_body(self):
        """The x₀-set body of a block-less load, at the block's value and stamp, is the body the block loads as (so
        an ordinary recompute's solve_id is the block's when x₀ is equal)."""
        for name in ("mars", "venus"):
            blk = _doc(name)["inputs"][REC]
            got = xm.with_x0(_load(_missing_doc(name), name), blk["value"], blk["views"])
            want, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=True)
            with self.subTest(body=name):
                self.assertEqual(got.layers, want.layers)
                self.assertEqual(sv._canonical(got), sv._canonical(want))

    def test_marker_names_solve_i_closure(self):
        for name, axis, rng in (("mars", {"kind": "composition", "layer": "core", "name": "S"}, (0.13, 0.25)),
                                ("venus", {"kind": "boundary_mass", "layer": "core"}, (0.001, 0.999))):
            body, _ = from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=True)
            extra = dict(next(l for l in body.layers if l.id == "mantle").params["density_factor"].extra)
            self.assertEqual(dict(extra["x0_axis"]), axis, name)
            self.assertEqual(tuple(extra["x0_axis_range"]), rng, name)


class Strict(_Cache):
    """G-R2 / G-R6 and N7's strict side: zero solves, the cache untouched."""

    def _check(self, body, rule, opts, env):
        _k, f, raw, mt = self.prime(body, 0.123)            # solve (i)'s key: the same for a stale or a missing block
        before = sorted(p.name for p in f.parent.iterdir())
        p1, p2 = _no_solve()
        with p1, p2, mock.patch.dict(os.environ, env), \
                mock.patch.object(xm, "read", side_effect=AssertionError("cache read")), \
                mock.patch.object(xm, "write", side_effect=AssertionError("cache write")):
            out, _w = sv.solve(body, opts)
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], rule)
        self.assertEqual((f.read_bytes(), f.stat().st_mtime_ns), (raw, mt))
        self.assertEqual(sorted(p.name for p in f.parent.iterdir()), before)

    def test_x0_strict_refuses_stale_and_missing(self):
        p = _ordinary()
        self.addCleanup(p.stop)
        for name in ("mars", "venus"):
            for doc, rule in ((_stale_doc(name), "crust_x0_stale"), (_missing_doc(name), "crust_x0_route")):
                with self.subTest(body=name, rule=rule):
                    self._check(_load(doc, name), rule, context.Options(silicate_records=True, x0_strict=True), {})

    def test_the_gate_is_strict_whatever_the_option(self):
        for name in ("venus",):
            for doc, rule in ((_stale_doc(name), "crust_x0_stale"), (_missing_doc(name), "crust_x0_route")):
                with self.subTest(body=name, rule=rule):
                    self._check(_load(doc, name), rule, context.Options(silicate_records=True),
                                {"GATE_RUNNING": "1"})

    def test_route_mismatch_is_never_recomputed(self):
        """A body loaded for the other route refuses crust_x0_route in ordinary mode too (only stale or missing is
        recomputed)."""
        p = _ordinary()
        self.addCleanup(p.stop)
        body, _ = from_v1.load_v1("engine/bodies/venus.yaml")
        p1, p2 = _no_solve()
        with p1, p2, mock.patch.object(xm, "recompute", side_effect=AssertionError("recomputed")):
            out, _w = sv.solve(body, context.Options(silicate_records=True))
        self.assertEqual(out.evidence["rule"], "crust_x0_route")


class Ordinary(_Cache):
    """G-R3's wiring and N7's ordinary side, on a cache hit (the solve after re-entry is stubbed to an empty Answer)."""

    def setUp(self):
        super().setUp()
        p = _ordinary()
        self.addCleanup(p.stop)

    reentry_outcome = (result.Answer(quantities=()), 1.0)

    def _reentry(self):
        seen, real = [], sv._solve

        def fake(body, options, warm, views, registry, _first=None, _id_options=None, _recomputed=False):
            if _recomputed:
                seen.append(body)
                return self.reentry_outcome
            return real(body, options, warm, views, registry, _first, _id_options, _recomputed)
        return seen, mock.patch.object(sv, "_solve", fake)

    def test_stale_and_missing_recompute_and_reenter_with_the_x0_set_body(self):
        for name in ("mars", "venus"):
            for doc, reason in ((_stale_doc(name), "stale"), (_missing_doc(name), "missing")):
                body = _load(doc, name)
                planted = 0.2 if name == "mars" else 0.3
                self.prime(body, planted)
                seen, p = self._reentry()
                with p, self.subTest(body=name, reason=reason), \
                        self.assertWarns(xm.CrustX0Recomputed), \
                        mock.patch.object(sv, "inward", side_effect=AssertionError("integrated before re-entry")):
                    out, _w = sv.solve(body, context.Options(silicate_records=True))
                    self.assertIsInstance(out, result.Answer)
                    note = next(n for n in out.notes if n.kind == "crust_x0_recomputed")
                    self.assertEqual(note.fields["x0"], planted)
                    self.assertEqual((note.fields["reason"], note.fields["cache"]), (reason, "hit"))
                    self.assertEqual(len(seen), 1)
                    self.assertEqual(_core_x0(seen[0]), planted)          # the body re-entered is the x₀-set one
                    stamp = dict(next(l for l in seen[0].layers if l.id == "mantle").params["density_factor"]
                                 .extra["x0_views"])
                    self.assertEqual(stamp, _views_now(body))
                    self.assertNotEqual(sv._canonical(seen[0]), sv._canonical(body))

    def test_unsolved_solve_i_refuses_by_name_and_writes_nothing(self):
        body = _load(_stale_doc("venus"), "venus")
        planted = refusals.make("input.cross_field", "planted", rule="planted_inner", detail="planted")
        with mock.patch.object(sv, "solve", return_value=(planted, None)):
            out, _w = sv._solve(body, context.Options(silicate_records=True), None, None, None)
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], "crust_x0_unsolved")
        self.assertIn("planted_inner", out.evidence["detail"])
        self.assertFalse(xm.cache_dir().exists() and any(xm.cache_dir().iterdir()))

    def test_member_of_builds_the_member_on_the_x0_set_body(self):
        """68 H1 on 7f78dc2b: member_of's forward member is built on the body the declared Answer was computed on (the
        recomputed x₀ and its stamp), not on the placeholder or stale body it was handed (Mars kept its legacy S)."""
        from solver import member as mb
        for name in ("mars", "venus"):
            for doc, reason in ((_stale_doc(name), "stale"), (_missing_doc(name), "missing")):
                body = _load(doc, name)
                planted = 0.2 if name == "mars" else 0.3
                self.prime(body, planted)
                seen, p = self._reentry()
                held = []
                planted_refusal = refusals.make("input.cross_field", "planted", rule="planted_member", detail="planted")
                with p, self.subTest(body=name, reason=reason), self.assertWarns(xm.CrustX0Recomputed), \
                        mock.patch.object(mb, "forward_member", lambda b, a, x: held.append(b) or planted_refusal):
                    got = mb.member_of(body, silicate_records=True)
                    self.assertEqual(got[1]["member_refusal"]["evidence"]["rule"], "planted_member")
                    self.assertEqual(len(held), 1)
                    self.assertEqual(_core_x0(held[0]), planted)
                    self.assertEqual(sv._canonical(held[0]), sv._canonical(seen[0]))
                    self.assertNotEqual(sv._canonical(held[0]), sv._canonical(body))

    def test_two_roots_sweep_runs_on_the_x0_set_body(self):
        """68 H1: when the re-entered solve refuses two roots, solve()'s warm-side sweep gets the x₀-set body (x₀ held at
        the declared state's, no solve (i) per sweep step), and its Answer carries the recompute Note."""
        body = _load(_stale_doc("venus"), "venus")
        self.prime(body, 0.3)
        self.reentry_outcome = (refusals.make("solve.two_roots", "planted", roots=[0.4, 0.6], F_scan=[], n_scan=0, x=None,
                                               closure_kind="composition", pass_kind="scan"),
                                None)
        seen, p = self._reentry()
        swept = []

        def warm_root(b, options, registry, refusal):
            swept.append(b)
            return result.Answer(quantities=()), 0.5
        with p, self.assertWarns(xm.CrustX0Recomputed), mock.patch.object(sv, "_warm_root", warm_root), \
                mock.patch.object(xm, "recompute", wraps=xm.recompute) as rc:
            out, x = sv.solve(body, context.Options(silicate_records=True))
        self.assertIsInstance(out, result.Answer)
        self.assertEqual(x, 0.5)
        self.assertEqual(rc.call_count, 1)
        self.assertEqual(len(swept), 1)
        self.assertEqual(_core_x0(swept[0]), 0.3)
        self.assertEqual(sv._canonical(swept[0]), sv._canonical(seen[0]))
        note = next(n for n in out.notes if n.kind == "crust_x0_recomputed")
        self.assertEqual(note.fields["x0"], 0.3)

    def test_a_recompute_whose_stamp_misses_refuses_instead_of_looping(self):
        """68 H2 (B): the re-entered solve never recomputes again. A recompute whose stamp is not this solve's views
        (stubbed) leaves the re-entered body stale: it refuses crust_x0_stale after one recompute."""
        body = _load(_stale_doc("venus"), "venus")
        now = _views_now(body)
        lid = sorted(now)[0]
        i = now[lid].index("@") + 1
        other = {**now, lid: now[lid][:i] + ("0" if now[lid][i] != "0" else "1") + now[lid][i + 1:]}
        note = result.Note("crust_x0_recomputed", "planted", {"x0": 0.3, "terms": {"views": other}})
        p1, p2 = _no_solve()
        with p1, p2, mock.patch.object(xm, "recompute",           # a second call fails at once, where B would recurse
                                       side_effect=[(0.3, other, note), AssertionError("recomputed again")]) as rc:
            out, _w = sv.solve(body, context.Options(silicate_records=True))
        self.assertIsInstance(out, result.Refusal)
        self.assertEqual(out.evidence["rule"], "crust_x0_stale")
        self.assertEqual(rc.call_count, 1)

    def test_solve_i_views_differing_from_this_solve_refuses(self):
        """68 H2 (A): recompute refuses crust_x0_unsolved, before any cache read or solve, when solve (i)'s view stamp
        (stubbed one digit off) is not the crusted solve's."""
        body = _load(_stale_doc("venus"), "venus")
        real = xm.key_terms

        def off(free):
            t = real(free)
            lid = sorted(t["views"])[0]
            v = t["views"][lid]
            i = v.index("@") + 1
            return {**t, "views": {**t["views"], lid: v[:i] + ("0" if v[i] != "0" else "1") + v[i + 1:]}}
        with mock.patch.object(xm, "key_terms", off), \
                mock.patch.object(xm, "read", side_effect=AssertionError("cache read")), \
                mock.patch.object(sv, "solve", side_effect=AssertionError("solve (i) ran")):
            got = xm.recompute(body, _views_now(body), "stale")
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.evidence["rule"], "crust_x0_unsolved")
        self.assertIn("differ from this solve's", got.evidence["detail"])

    def test_cache_inside_a_repository_refuses(self):
        """This tree, and any other git work tree (a directory holding .git), is refused before any key or solve."""
        body = _load(_stale_doc("venus"), "venus")
        other = Path(self.td.name) / "repo"
        (other / ".git").mkdir(parents=True)
        for base in (HERE / "solver", other / "sub"):
            with self.subTest(base=str(base)), mock.patch.dict(os.environ, {"XDG_CACHE_HOME": str(base)}), \
                    mock.patch.object(xm, "key_terms", side_effect=AssertionError("keyed")):
                got = xm.recompute(body, _views_now(body), "stale")
                self.assertEqual(got.evidence["rule"], "crust_x0_cache_in_tree")
        self.assertFalse((HERE / "solver" / "nearstars").exists())


class SolveIdMode(unittest.TestCase):
    """Note 4 §2: «The Option enters every solve_id, as all Options do» (r2 HOLD H3 on 7f78dc2b; code note 1 had left
    it out). A strict and an ordinary solve of one canonical body get two ids."""

    def test_x0_strict_enters_solve_id(self):
        canon = {"x": 1}
        self.assertNotIn("x0_strict", context.UNHASHED_OPTIONS)
        self.assertNotEqual(context.solve_id_of(canon, b"m", context.Options(x0_strict=True)),
                            context.solve_id_of(canon, b"m", context.Options(x0_strict=False)))


class X0Readers(unittest.TestCase):
    """Note 5 §2.1 (directing 12-06 (b), on r2 HOLD H3): a block-less record load puts the legacy x₀ in the core as a
    placeholder (marker without `x0_views`; from_v1's note `placeholder: true`). A reader that took x₀ off such a Body
    without solving would see the legacy value (68 H1 found member_of doing so). Every read of a layer's `extent` or
    `composition` in tracked non-test code, and every caller of the solver helpers that hand such a value on, is
    listed here with the reason it cannot use a placeholder x₀. A new reader fails until it is reviewed. If it reads x₀
    off a Body without solving, it must check the placeholder (the mantle's density_factor marker without `x0_views`)
    or build on `crust_x0_mid.answered_body`.
    Each reviewed function is also pinned at source level (PINS: the hash of its normalised AST), so any edit to one
    fails too. A re-pin is a re-review: re-check that every read in the edited function still meets its reason (after
    the guard, before it for the stamp only, on the answered body, ...), that is, that no read can take a placeholder
    x₀ as a value, and only then update the hash."""

    LOADER = "loader / validation, before any solve: checks form and legality, computes nothing from the value"
    PRE_GUARD = ("before the solve-entry guard: builds views or checks kinds; on a placeholder body the views serve only "
                 "the guard's stamp, and the re-entry rebuilds them on the x₀-set body")
    POST_GUARD = "after the solve-entry guard (inside _solve's integration or Answer): the body is the x₀-set one"
    REVIEWED = {
        ("solver/body.py", "Body.__post_init__"): LOADER,
        ("solver/body.py", "Layer.__post_init__"): LOADER,
        ("solver/validate.py", "_closure"): LOADER,
        ("solver/validate.py", "_crust_card_rules"): LOADER,
        ("solver/validate.py", "_extent_rules"): LOADER,
        ("solver/validate.py", "_fits"): LOADER,
        ("solver/validate.py", "_remainders"): LOADER,
        ("solver/validate.py", "_lithosphere"): LOADER + " (hands the mantle's composition on to the lid carved from it)",
        ("solver/solve.py", "solve"): "reads composition.extra['bulk_plan'] only, never the x₀ value",
        ("solver/solve.py", "_not_yet"): "reads extent kinds only (phase-1 refusals), never the x₀ value",
        ("solver/solve.py", "_comp"): "a helper: its callers are listed below",
        ("solver/solve.py", "_crust_record_view"): PRE_GUARD,
        ("solver/solve.py", "_crust_view"): PRE_GUARD,
        ("solver/solve.py", "_record_view"): PRE_GUARD,
        ("solver/solve.py", "_alloy_view"): PRE_GUARD + (" (iron-alloy record: the alloy_mix core view; its record stamp in "
                                                       "views_stamp hashes the record, never the S it was built at)"),
        ("solver/solve.py", "_silicate_route"): PRE_GUARD,
        ("solver/solve.py", "_view_for"): PRE_GUARD,
        ("solver/solve.py", "_solve_closure"): POST_GUARD + (" (_solve's body, renamed: _solve now only opens the solve's own "
                                                             "reference columns and calls it)"),
        ("solver/solve.py", "_lid_layer"): POST_GUARD + " (called from _inward: the conductive block, moved out of it)",
        ("solver/solve.py", "_lid_thickness_m"): POST_GUARD + " (the Answer's quantity: a declared lid's own depth)",
        ("solver/solve.py", "lithosphere_note"): POST_GUARD + " (the Answer's note: a declared lid's own depth)",
        ("solver/solve.py", "_inward"): POST_GUARD + (" (inward's body, moved unchanged by the read-view landing 8eec8c0a: the "
                                                     "same 24 statements by ast.dump; inward now only resets the read "
                                                     "views' counters and calls it)"),
        ("solver/solve.py", "_top_of"): POST_GUARD + " (called from _inward)",
        ("solver/solve.py", "_fractions"): POST_GUARD + " (called from _top_of)",
        ("solver/solve.py", "_layers_ahead"): POST_GUARD + (" (2-51, 2-72: called from _side_at only, which _solve's scan and "
                                                           "outcome steps call on _solve's body; it reads layer tops "
                                                           "through _top_of)"),
        ("solver/solve.py", "_held_x0"): POST_GUARD + (" (called from _solve's Answer notes: the crust note's x₀ on the "
                                                    "x₀-set body, by the marker's axis or the core's numeric S)"),
        ("solver/core_crossing.py", "_sulphur"): POST_GUARD + (" (core ICB option 1: the core's S for the note on its state; "
                                                               "`note` is called from _solve_closure only, when the Answer "
                                                               "is made)"),
        ("solver/solve.py", "_canonical"): "a helper hashing the body: its callers are listed below",
        ("solver/crust_x0_mid.py", "free_body"): "the x₀ machinery: frees x₀ back to solve (i)'s closure",
        ("solver/crust_x0_mid.py", "with_x0"): "the x₀ machinery: sets x₀",
        ("solver/crust_x0_mid.py", "key_terms"): "hashes solve (i)'s free body, whose x₀ is freed (no placeholder)",
        ("solver/crust_x0_mid.py", "recompute"): "the x₀ machinery: frees the body for solve (i) (free_body)",
        ("solver/crust_x0_mid.py", "answered_body"): "the x₀ machinery: sets the Answer's recomputed x₀ (with_x0)",
        ("solver/member.py", "forward_member"): "member_of hands it crust_x0_mid.answered_body (68 H1, 5b8d80ab)",
        ("solver/member.py", "member_of"): "reads the member built on the answered body",
        ("solver/crust_ground.py", "solve_id_now"): ("hashes the body (_canonical) for a crust card's solve_id only, never "
                                                     "the x₀ value; crust_ground solves with the default Options (the "
                                                     "legacy route and the body file's block), and a placeholder's marker "
                                                     "is in the canonical bytes, as for run_oracle._sid"),
        ("solver/crust_ground.py", "refuse_derived_lid"): "reads extent kinds only (a refusal), never the x₀ value",
        ("solver/run_oracle.py", "fe_budget_record"): "reads composition.extra['bulk_plan'] only, never the x₀ value",
        ("solver/run_oracle.py", "_sid"): ("hashes a non-Answer record's body for its id only; the marker without "
                                           "x0_views is in the canonical bytes, so it never equals a block body's id"),
        ("scripts/refs/emit_atmosphere_color.py", "main"): "an atmosphere's composition, not a Body layer",
        ("scripts/refs/reentry_color.py", "main"): "an atmosphere's composition, not a Body layer",
    }
    #: sha256[:16] of each reviewed function's ast.dump, pinned at 7ad8af2d after each was checked against its reason
    #: (_solve's four reads all after `_x0_guard`)
    #: Re-reviewed and re-pinned at the integration tip 8a011986 (ea 12-06, step 2 + crust-ground + R-mid): _inward is
    #: inward's reviewed body moved unchanged (inward dropped: it no longer reads); _crust_record_view (a read-served
    #: layer's table view swap), _silicate_route (k_axis from the closure name) and _solve (the read_counts and
    #: *_over_table_view notes) gained no read of extent or composition; solve_id_now is new (crust grounding)
    #: Re-reviewed and re-pinned for the iron-alloy record (c8, 12-07; registration A8, r2 rule 3 via note 1): _alloy_view
    #: is new (reads the core's composition and the closure's S to build the alloy view, before the guard; a placeholder
    #: S reaches only views_stamp, which hashes the record, and the re-entry rebuilds the view on the x₀-set body);
    #: _record_view routes an alloy_mix record to it with the closure value x before its own on_me refusal and gained no
    #: other read; _view_for passes x on and its fe_core_light branch refuses components other than S, O, C (a key test
    #: on the same composition read, refusal only). After the A3 pre-run (c8, 12-07): _solve's crust note reads its x₀
    #: through the new _held_x0 (the marker's axis, else the core's numeric S, else the extent; it was keyed on the name
    #: fe_core_light), called after the guard; _solve gained no read of its own (one inline read moved out).
    #: test_types route A (owner 12-07, note 1 §2 item 5): _not_yet's conductive_not_top clause tests `l is _moho_lid(body)`
    #: and _inward takes the pair's lid from _moho_lid; neither gained a read of extent or composition (_not_yet's eight
    #: extent reads are kinds; _inward's two read the conductive piece's depth after the guard), so both reasons stand;
    #: _moho_lid and _crust_lid_pair read boundaries, role, thermal and id only, and are not readers
    #: Re-reviewed and re-pinned for Mars to the record (c8, 12-08; registration §1 item 4, D3): _view_for loses its
    #: fe_core_light branch (the S, O, C key test, the pin check, the legacy build) and one name in a refusal text;
    #: no read is added or moved, its remaining reads are as reviewed above. _held_x0's docstring drops fe_core_light
    #: from the composition-axis sentence; its code is unchanged.
    #: _not_yet gains r2 n2's check (item 6): a moho boundary whose lower id is not a layer id refuses by name; it reads
    #: boundaries and layer ids only, no extent or composition, so its eight reviewed extent reads stand.
    #: Re-reviewed and re-pinned for the reference columns, bulk water and the automatic lid (ea, 12-23, on 14c79f96). New
    #: readers: _lid_layer reads a lid's or crust's own extent and, through _top_of and _radius_of, where the core ends, in
    #: the integration after the guard; _lid_thickness_m and lithosphere_note read a declared lid's depth at the Answer;
    #: _lithosphere copies the mantle's composition to the lid at load; refuse_derived_lid reads kinds. _solve_closure is
    #: _solve's body under a new name, its reads (with_x0, _canonical) where they were. Changed without a read of a value
    #: added: _inward (its lid block is now _lid_layer), _top_of (skips a lid carved from the mantle), _record_view,
    #: _alloy_view, _view_for and _crust_record_view (each takes the layer's own T_pot), _not_yet and forward_member (one more extent kind),
    #: _canonical (a derived lid's source, age and regime enter the hash), _extent_rules (the same three reads).
    PINS = {
        ("scripts/refs/emit_atmosphere_color.py", "main"): "6e952bddf8353785",
        ("scripts/refs/reentry_color.py", "main"): "92020d242d6e021c",
        ("solver/body.py", "Body.__post_init__"): "0b2d65783ae24412",
        ("solver/body.py", "Layer.__post_init__"): "69437c826fa72c6a",
        ("solver/crust_x0_mid.py", "answered_body"): "3ba4c3027f1ab615",
        ("solver/crust_x0_mid.py", "free_body"): "b9d23692a917ae60",
        ("solver/crust_x0_mid.py", "key_terms"): "699d70e9188eafdb",
        ("solver/crust_x0_mid.py", "recompute"): "94192c32377031ea",
        ("solver/crust_x0_mid.py", "with_x0"): "2c75660573bd618d",
        ("solver/crust_ground.py", "solve_id_now"): "4a659224cb3c2ec4",   # board M re-review (k parameter): the views
        #   still come from _views_or_refuse; with k given they are re-formed by solve._views_at at the card's solved k
        #   (consistency.inversion.k, a card value, never the body's x₀); the function hashes the canonical body and the
        #   views' material bytes only, so a placeholder x₀ is never read as a value. Earlier: Mars to the record (P2).
        ("solver/member.py", "forward_member"): "911c6490755d12b6",
        ("solver/member.py", "member_of"): "079d22d46af29824",
        ("solver/run_oracle.py", "_sid"): "d0d331fe7fb26eec",
        ("solver/run_oracle.py", "fe_budget_record"): "175a4c5530361873",
        ("solver/solve.py", "_canonical"): "b2bfc4e015b4693d",   # re-reviewed 12-29 (core ICB option 1): the declared
        #   core_cmb_temperature enters the hash; no extent/composition read added
        ("solver/solve.py", "_comp"): "01f7fbe50fc691bf",
        ("solver/solve.py", "_crust_record_view"): "29a91a8d5d2382f9",
        ("solver/solve.py", "_crust_view"): "7c81772f48b8a57a",
        ("solver/solve.py", "_fractions"): "b32b53281ab6265d",
        ("solver/solve.py", "_not_yet"): "b5322a0bba11b458",
        ("solver/solve.py", "_record_view"): "6facf0745c5caba2",
        ("solver/solve.py", "_alloy_view"): "4ea75fc8552d75ba",
        ("solver/solve.py", "_silicate_route"): "bd006903bdde33d8",
        ("solver/solve.py", "_solve_closure"): "f7a1e0c08f9ab8ff",   # light-grid formal step 3 §2, re-reviewed on 8d2663c4: the
        #   read_counts note gains «grades» from acc.read_counts, after the solve-entry guard; no read takes a placeholder x₀
        #   re-reviewed 12-13 (T2 test_switchover, 55 H1): the roll-up reads material_notes.range_notes of the pass's made notes (the accepted pass's
        #   range notes, after the guard), not the collected notes; no extent/composition read added
        #   re-reviewed 12-17 (2-34 6d5f948c, seam note 3 66c532b3): surface_start's start or refusal and its note, and
        #   method_parameter_notes over the views' records, after the guard; no extent/composition read added
        #   re-reviewed 12-17 (2-39, r2 H2): library_derivative_notes over the views' phases' libraries at the Answer,
        #   after the guard; no extent/composition read added
        #   re-reviewed 12-20 (2-38 71c23178): the lid_ended_early note from acc.lid_ended (the lid rule's result on the
        #   accepted pass, after the guard); no extent/composition read added (the reads: _canonical(body), unchanged)
        #   re-reviewed 12-22 (item 3 B4 + B4k on f2c02b10, three commits at once): the read_counts note gains
        #   fallback_intervals, low_accuracy_intervals and lower_grade_intervals, all from acc.read_counts (the accepted
        #   pass's read counters, after the guard); no extent/composition read added
        #   re-reviewed 12-23 (2-51 8726a618): `side` hands _solve's body to _trial_side, the scan's `scan_sides` and the
        #   radius_scan_gap note read trials and gaps, all after the guard; no extent/composition read added here
        #   re-reviewed 12-23 (2-56, s-read note 7): _band_trap also returns the band_departure notes, measured on the accepted
        #   pass's T_ad paths and columns, after the guard; no extent/composition read added
        #   re-reviewed 12-23 on the joint text (2-51 with the automatic lid): 2-51's `side`, `scan_sides` and _side_gap_notes stand
        #   beside this branch's accepted-pass notes, which start from them; each read is one of those reviewed above
        #   re-reviewed 12-23 (lid note 5): the melt_on_adiabat notes and read_counts' `columns` come from the accepted pass's reference
        #   columns, after the guard; no extent/composition read added
        #   re-reviewed 12-23 (item 3 note 16, again on the joint text b80e57a7): the read_counts note gains «entropy_hold» from acc.read_counts, after the guard; no
        #   extent/composition read added
        #   re-reviewed 12-27 (board 2-72): the refusal's scan_sides also for a density-factor search (_k_side, _k_end), from the trials' verdicts,
        #   after the guard; no extent/composition read added
        #   re-reviewed 12-28 (board 2-73 note 2): the accepted pass takes tol_F and the Answer the residual's two numbers, both after
        #   the guard; no extent/composition read added
        #   re-reviewed 12-31 (board 2-89 §3, 48f6b5de): a no_bracket refusal's text also says where the solved radii end; `ends` holds
        #   the walls' x and mapped refusals, _with_wall_end reads the trials and F, after the guard; no extent/composition read added
        #   re-reviewed 01-02 (board 2-102): F keeps the names of the searched layer's material (F.searched, from the views of each
        #   trial) and _gap_trial reads them, after the guard; no extent/composition read added
        ("solver/solve.py", "_layers_ahead"): "dc129d50758acd13",
        ("solver/solve.py", "_held_x0"): "7b72b2f669ccb294",
        ("solver/solve.py", "_top_of"): "cf91e070978cbf70",
        ("solver/solve.py", "_view_for"): "057a44c3ab2f5913",
        ("solver/solve.py", "_inward"): "ff17e89f1068310a",   # re-reviewed 12-17 (2-24 S3 81bd9e3b, 2-34 6d5f948c): p_s
        #   from surface_start (body.surface and the top view, not an extent) and the coexist_reentered guard over the
        #   pass's tokens; no extent/composition read added
        #   re-reviewed 12-20 (2-38 71c23178): out.lid_ended = got.ended (lid.run's result) and the lid/layer boundary's
        #   upper T (T_melt when the lid ended early) from that result; no extent/composition read added (the reads:
        #   ct.extent and lt.extent, unchanged, inside _solve's integration after the guard)
        #   on item 3 note 14 (cd3cd262): its hand-on out of the lid's step counter is gone, since a read lid's graze monitor
        #   now runs along the reference column as every view's (_lid_wiring); no line of this function comes from it
        #   re-reviewed 12-23 (item 3 note 16, again on the joint text b80e57a7): at a boundary without a T jump _carry_entropy hands one read view's s0 to the
        #   next (two views and a number); no extent/composition read added
        #   re-reviewed 12-29 (core ICB option 1): it calls core_crossing.note on the made Answer's body; no extent/composition
        #   read added here, the one inside is _sulphur below
        ("solver/solve.py", "solve"): "a1cf352d62128289",
        ("solver/core_crossing.py", "_sulphur"): "9033c2ddadb79959",
        ("solver/validate.py", "_closure"): "8d1684376e556ea8",
        ("solver/validate.py", "_crust_card_rules"): "a6630576a34a3d3c",
        ("solver/validate.py", "_extent_rules"): "704e24b4059ae0db",
        ("solver/validate.py", "_fits"): "cef77799b85edcd9",
        ("solver/validate.py", "_remainders"): "577ca4b65198ed4e",
        ("solver/validate.py", "_lithosphere"): "1fac36662af50bc7",
        ("solver/solve.py", "_lid_layer"): "65c6fabe70b623ec",   # re-reviewed 12-27 (board 2-73): it hands lid_pass no carried guess and keeps none; no extent/composition read added
        #   re-reviewed 12-24 (lid edges, audit 64): it also drops the landed grid lines of the lid and the crust; 12-23 (lid note 5): it keeps the pressure of the block's top
        #   (p_t, the state it was given); no extent/composition read added
        ("solver/solve.py", "_lid_thickness_m"): "35c3ebab29375199",
        ("solver/solve.py", "lithosphere_note"): "9bd937e6144dbcd5",
        ("solver/crust_ground.py", "refuse_derived_lid"): "903492f0f49de978",
    }
    #: solver helpers that hand a layer's value on; their callers are readers too (in solver/ and in files importing
    #: solver: phase3 and the pipeline have their own unrelated `_canonical`, engine/ its own `_fractions`)
    HELPERS = ("_comp", "_canonical", "_fractions", "_top_of", "forward_member", "free_body", "with_x0")

    def test_every_core_x0_reader_is_reviewed(self):
        import ast
        import subprocess
        files = subprocess.run(["git", "ls-files", "*.py"], cwd=HERE, capture_output=True, text=True,
                               check=True).stdout.split()
        found, defs = {}, {}
        for rel in files:
            if "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_"):
                continue
            try:
                tree = ast.parse((HERE / rel).read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError, FileNotFoundError):
                continue
            # helper calls count in solver/ and in any file importing solver (nodes/, derived/, scripts/ that use it);
            # phase3 and the pipeline have an unrelated `_canonical` and import no solver module
            uses_solver = rel.startswith("solver/") or any(
                (isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "solver") or
                (isinstance(n, ast.Import) and any(a.name.split(".")[0] == "solver" for a in n.names))
                for n in ast.walk(tree))

            def walk(node, stack):
                for c in ast.iter_child_nodes(node):
                    st = stack + [c.name] if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                        else stack
                    if st is not stack:
                        defs[(rel, ".".join(st))] = c
                    hit = isinstance(c, ast.Attribute) and c.attr in ("extent", "composition") and \
                        isinstance(c.ctx, ast.Load)
                    hit = hit or (isinstance(c, ast.Call) and getattr(c.func, "id", None) == "getattr" and
                                  len(c.args) >= 2 and isinstance(c.args[1], ast.Constant) and
                                  c.args[1].value in ("extent", "composition"))
                    if isinstance(c, ast.Call) and uses_solver:
                        name = c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", None)
                        hit = hit or name in self.HELPERS
                    if hit:
                        found.setdefault((rel, ".".join(stack) or "<module>"), []).append(c.lineno)
                    walk(c, st)
            walk(tree, [])
        new = sorted(k for k in found if k not in self.REVIEWED)
        gone = sorted(k for k in self.REVIEWED if k not in found)
        self.assertEqual(new, [], "unreviewed readers of a layer's extent/composition (see the class docstring)")
        self.assertEqual(gone, [], "reviewed readers no longer found: drop them from REVIEWED")
        # r2 HOLD H2 on note 5 f32b3eb0 / directing 12-06: each reviewed function is pinned at source level, by the
        # sha256 of its normalised AST (ast.dump: no line numbers, no comments). Any edit to a reviewed reader, a read
        # added, removed or moved (before the guard inside _solve, say), fails until it is re-reviewed and re-pinned
        import hashlib
        got = {k: hashlib.sha256(ast.dump(defs[k]).encode()).hexdigest()[:16] for k in found if k in defs}
        self.assertEqual(sorted(k for k in found if k not in defs), [], "a read outside any function")
        self.assertEqual(got, self.PINS, "a reviewed reader changed: re-check its placeholder path (class docstring), "
                                         "then re-pin PINS")


class DensityEnd(unittest.TestCase):
    """Board 2-72: a search over the mantle's density factor that ends at its range says so in the refusal; another
    composition search (the core's sulphur) keeps its words."""
    HIGH, LOW = "밀도 배율의 위 끝 {} 에서도 맨틀 밀도가 너무 낮음", "밀도 배율의 아래 끝 {} 에서도 맨틀 밀도가 너무 높음"

    @classmethod
    def setUpClass(cls):
        from solver import material_registry as mr
        cls.reg = mr.load()
        cls.opt = context.Options(sensitivity_dt=0.0, materials="registry", silicate_records=True)

    def body(self, stem, t_pot, lo=0.95, hi=1.05):
        from solver import run_oracle as ro
        b = ro.load_body(f"engine/bodies/{stem}.yaml", self.reg, True)
        self.assertEqual((b.closure.name, b.closure.lo, b.closure.hi), ("density_factor", 0.95, 1.05))
        return dataclasses.replace(b, surface=dataclasses.replace(b.surface, t_pot=t_pot), closure=dataclasses.replace(b.closure, lo=lo, hi=hi))

    def refused(self, body):
        got = sv.solve(body, self.opt, registry=self.reg)[0]
        self.assertIsInstance(got, result.Refusal)
        return got

    def test_a_hot_mars_and_a_hot_venus_are_told_the_mantle_is_too_light(self):
        """K1. The end was solved (F below 0) at Mars 1838 K and Venus 2000 K, refused at Mars 1840 and 1855 K."""
        for stem, t, id, solved in (("mars", 1838.0, "solve.no_bracket", True), ("mars", 1840.0, "solve.material_domain", False),
                                    ("mars", 1855.0, "solve.material_domain", False), ("venus", 2000.0, "solve.no_bracket", True)):
            with self.subTest(body=stem, t_pot=t):
                got = self.refused(self.body(stem, t)); s = got.evidence["scan_sides"]
                self.assertEqual((got.id, s["k_too_small_to"], s["end_refusal"] is None), (id, 1.05, solved))
                self.assertIn(self.HIGH.format("1.05"), got.text)
                if t == 1840.0:                                                 # the rest of the text is today's
                    with mock.patch.object(sv, "_k_end", return_value=None):
                        self.assertEqual(got.text, f"{self.refused(self.body(stem, t)).text} {refusals.sides_text(s)}")

    def test_the_sentence_points_at_the_end_the_root_lies_beyond(self):
        """K3, Mars at 1600 K, whose root is at k = 1.0123. K4: with the verdicts turned round it points the wrong way."""
        real = sv._k_end

        def turned(out, side, where, kind):
            t = [q if q.F is None else dataclasses.replace(q, F=-q.F) for q in out.trials]
            return real(dataclasses.replace(out, trials=t), lambda x, stop: {"low": "high", "high": "low"}.get(side(x, stop)), where, kind)
        for lo, hi, key, end, text in ((0.95, 0.98, "k_too_small_to", 0.98, self.HIGH), (1.03, 1.05, "k_too_large_from", 1.03, self.LOW)):
            with self.subTest(lo=lo, hi=hi):
                got = self.refused(self.body("mars", 1600.0, lo, hi))
                self.assertAlmostEqual(got.evidence["scan_sides"][key], end, places=12); self.assertIn(text.format(end), got.text)
                with mock.patch.object(sv, "_k_end", turned):
                    self.assertNotIn(key, self.refused(self.body("mars", 1600.0, lo, hi)).evidence["scan_sides"])

    def planted(self, body, says):
        """The refusal of a search whose trials are planted: a number is F at a solved trial, a word the verdict on a refused one."""
        from solver import closure as cl, stepper as st
        lo, hi = body.closure.lo, body.closure.hi; xs = [lo + (hi - lo) * i / (len(says) - 1) for i in range(len(says))]
        stop = st.Stop("no_residual", {"x": lo, "value": None})
        trials = [cl.Trial(x, None, stop, "scan") if w is None or isinstance(w, str) else cl.Trial(x, w, None, "scan") for x, w in zip(xs, says)]
        out = cl.Outcome("no_bracket", trials=trials, detail={"gaps": []})
        with mock.patch.object(cl, "solve_scalar", return_value=out), mock.patch.object(sv, "_straddled_wall", return_value=None), \
                mock.patch.object(sv, "_nearest_wall", return_value=None), mock.patch.object(sv, "_k_side", lambda b, v, x, s: says[xs.index(x)]):
            return sv._solve(body, self.opt, None, None, self.reg)[0]

    def test_no_sentence_without_one_verdict_for_all(self):
        """K5."""
        mars = self.body("mars", 1600.0)
        for says, key in ((("low", None, "low"), "k_too_small_to"), ((None, -1.0, -1.0), "k_too_small_to"), (("high", 1.0, None), "k_too_large_from"),
                          ((None, None, None), None), (("low", "low", None), None), ((None, "high", "high"), None),
                          (("high", "low", "low"), None), ((1.0, None, "low"), None), (("low", 1.0, 1.0), None), ((1.0, 1.0, "low"), None)):
            with self.subTest(says=says):
                got = self.planted(mars, says).evidence
                self.assertEqual(set(got.get("scan_sides", {})), {key, "end_refusal"} if key else set())

    def test_a_search_over_the_cores_sulphur_keeps_its_words(self):
        """K7. Mars without its crust looks for the core's sulphur, a composition closure too. Control: the kind asked for the name."""
        mars = crust_x0.load_without_crust(_doc("mars"), "mars.yaml")
        self.assertEqual((mars.closure.kind, mars.closure.name), ("composition", "S"))
        with mock.patch.object(sv, "_k_end", side_effect=AssertionError("asked")):
            got = self.planted(mars, (-1.0, -1.0, -1.0))
        self.assertEqual(got.id, "solve.no_bracket"); self.assertNotIn("scan_sides", got.evidence); self.assertNotIn("밀도 배율", got.text)
        with mock.patch.object(sv, "_finds_k", lambda b: b.closure.kind == "composition"):
            self.assertIn("밀도 배율", self.planted(mars, (-1.0, -1.0, -1.0)).text)


class Key(_Cache):
    """G-R4: each term, changed alone, keeps a primed wrong x₀ from being served (a mutant dropping that term serves
    it); an unkeyable env refuses instead of being keyed by its value."""

    def setUp(self):
        super().setUp()
        self.body, _ = from_v1.load_v1("engine/bodies/venus.yaml", silicate_records=True)

    def _served_after(self, change, body=None):
        self.prime(self.body, 0.777)                        # a wrong x₀ under the unchanged key
        with change():
            terms = xm.key_terms(xm.free_body(body or self.body))
        return xm.read(xm.key_of(terms))

    def test_unchanged_key_serves(self):
        """The control: with nothing changed, the primed value is served."""
        import contextlib
        self.assertEqual(self._served_after(contextlib.nullcontext), 0.777)

    def test_term1_solve_i_id(self):
        import contextlib
        warm = dataclasses.replace(self.body, surface=dataclasses.replace(self.body.surface,
                                                                         t_pot=self.body.surface.t_pot + 1.0))
        self.assertIsNone(self._served_after(contextlib.nullcontext, warm))

    def test_term2_views(self):
        real = sv.views_stamp
        self.assertIsNone(self._served_after(
            lambda: mock.patch.object(sv, "views_stamp", lambda v: {**real(v), "planted": "x@0"})))

    def test_term3_platform(self):
        self.assertIsNone(self._served_after(lambda: mock.patch.object(crust_x0, "this_platform",
                                                                       return_value="Planted-cpu")))

    def test_term4_fall_set_bytes(self):
        """The fall-set directory is the same path before and after; one file's bytes change (term 5 is unmoved)."""
        import shutil
        from solver import fall_sets
        d = Path(self.td.name) / "sets"
        shutil.copytree(fall_sets.DEFAULT_DIR, d)
        with mock.patch.object(ma, "FALL_SETS_DIR", str(d)):
            self.prime(self.body, 0.777)
            f = sorted(d.iterdir())[0]
            f.write_bytes(f.read_bytes() + b"\0")
            terms = xm.key_terms(xm.free_body(self.body))
        self.assertIsNone(xm.read(xm.key_of(terms)))

    def test_term5_env_state_and_value(self):
        self.assertIsNone(self._served_after(lambda: mock.patch.object(ma, "RHO_BRIDGE", not ma.RHO_BRIDGE)))
        self.assertIsNone(self._served_after(lambda: mock.patch.dict(os.environ, {"NS_FREE_SOLVE_CONTRACT": "1"})))

    def test_unkeyable_env_refuses(self):
        p = _ordinary()
        self.addCleanup(p.stop)
        body = _load(_stale_doc("venus"), "venus")
        for n in xm.ENV_UNKEYABLE:
            with self.subTest(env=n), mock.patch.dict(os.environ, {n: self.td.name}), \
                    mock.patch.object(xm, "key_terms", side_effect=AssertionError("keyed")):
                got = xm.recompute(body, _views_now(body), "stale")
                self.assertIsInstance(got, result.Refusal)
                self.assertEqual(got.evidence["rule"], "crust_x0_unkeyable")

    def test_a_file_whose_terms_do_not_hash_to_its_key_is_not_served(self):
        key, f, _raw, _mt = self.prime(self.body, 0.777)
        d = json.loads(f.read_text())
        d["terms"]["platform"] = "edited"
        f.write_text(json.dumps(d))
        self.assertIsNone(xm.read(key))

    def test_env_lists_cover_env_tiers_path_and_behaviour(self):
        names = yaml.safe_load((HERE / "solver" / "tests" / "env_tiers.yaml").read_text())["names"]
        want = {n for n, v in names.items() if v["class"] in ("path", "behaviour")}
        self.assertEqual(set(xm.ENV_KEYED) | set(xm.ENV_EXCLUDED), want)
        self.assertFalse(set(xm.ENV_KEYED) & set(xm.ENV_EXCLUDED))
        self.assertLessEqual(set(xm.ENV_UNKEYABLE), set(xm.ENV_KEYED))
        self.assertNotIn("NS_FALL_SETS", xm.ENV_UNKEYABLE)


def _writer(args):
    cache, key, x0, n = args
    os.environ["XDG_CACHE_HOME"] = cache
    from solver import crust_x0_mid
    for _ in range(n):
        crust_x0_mid.write(key, x0, {"planted": x0})
    return n


class ConcurrentWriters(_Cache):
    """G-R5: two processes write one key; the file is whole and equal to one of them, and no temp file is left."""

    def test_two_writers(self):
        """A reader polls the file while both write: every read it makes parses whole (an in-place write would be
        caught half-written)."""
        key = "f" * 64
        f = xm.cache_dir() / f"{key}.json"
        ctx = multiprocessing.get_context("spawn")
        reads = partial = 0
        with ctx.Pool(2) as pool:
            job = pool.map_async(_writer, [(self.td.name, key, 0.25, 400), (self.td.name, key, 0.75, 400)])
            while not job.ready():
                try:
                    json.loads(f.read_text(encoding="utf-8"))
                    reads += 1
                except FileNotFoundError:
                    pass
                except ValueError:
                    partial += 1
            job.get()
        self.assertEqual(partial, 0)
        self.assertGreater(reads, 0)
        files = sorted(p.name for p in xm.cache_dir().iterdir())
        self.assertEqual(files, [f"{key}.json"])
        d = json.loads((xm.cache_dir() / files[0]).read_text())
        self.assertIn(d["x0"], (repr(0.25), repr(0.75)))


class Drivers(unittest.TestCase):
    """r2 on note 4: every member_of call outside the tests passes x0_strict (run_oracle ×2, method_term ×2), and the
    measuring and landing tools build their solve Options strict (an Options call with arguments; a bare Options()
    reads a default and is exempt)."""

    def _calls(self, rel, name):
        import ast
        tree = ast.parse((HERE / rel).read_text(encoding="utf-8"))
        return [n for n in ast.walk(tree) if isinstance(n, ast.Call)
                and (getattr(n.func, "attr", None) or getattr(n.func, "id", None)) == name]

    def test_every_member_of_call_passes_x0_strict(self):
        sites = {}
        for f in sorted((HERE / "solver").rglob("*.py")):
            rel = f.relative_to(HERE).as_posix()
            if rel.startswith("solver/tests/") or rel == "solver/member.py":
                continue
            for c in self._calls(rel, "member_of"):
                sites[(rel, c.lineno)] = len(c.args) >= 5 or any(k.arg == "x0_strict" for k in c.keywords)
        self.assertEqual(sorted(r for r, _ in sites), ["solver/method_term.py"] * 2 + ["solver/run_oracle.py"] * 2)
        self.assertTrue(all(sites.values()), sites)

    def test_tools_build_strict_options(self):
        n = 0
        for rel in ("solver/method_term.py", "solver/landing/zones_identity.py"):
            for c in self._calls(rel, "Options") + self._calls(rel, "replace"):
                bare_replace = c.func.attr == "replace" if hasattr(c.func, "attr") else False
                if bare_replace and not (c.args and getattr(c.args[0], "func", None) is not None
                                         and getattr(c.args[0].func, "attr", None) == "Options"):
                    continue                                  # a replace of something else (a body, a surface)
                if not c.args and not c.keywords:
                    continue
                if not bare_replace and not c.keywords:
                    continue
                n += 1
                strict = [k for k in c.keywords if k.arg == "x0_strict"]
                with self.subTest(file=rel, line=c.lineno):
                    self.assertEqual(len(strict), 1)
                    self.assertIs(getattr(strict[0].value, "value", None), True)
        self.assertEqual(n, 6)                                # method_term ×5, zones_identity ×1


class RunOracleMode(_Cache):
    """G-R2b: run_oracle is strict by default, ordinary only under --x0 ordinary; the header names the mode; the
    member's declared solve meets the guard in the run's mode."""

    def test_flag_sets_the_mode(self):
        from solver import run_oracle as ro
        for argv, want in (([], True), (["--x0", "ordinary"], False), (["--x0", "strict"], True)):
            seen = []

            def one(body_yaml, state, options, *a, **k):
                seen.append(options)
                raise RuntimeError("stop here")
            with tempfile.TemporaryDirectory() as td, mock.patch.object(ro, "one", one), \
                    mock.patch.object(ro.mr, "load", return_value=None):
                rc = ro.main(argv + ["engine/bodies/venus.yaml", "-", str(Path(td) / "out")])
            with self.subTest(argv=argv):
                self.assertEqual(rc, 2)                      # the planted stop
                self.assertIs(seen[0].x0_strict, want)
                self.assertIs(ro._header(seen[0], "")["options"]["x0_strict"], want)
        self.assertEqual(ro.main(["--x0", "loose", "engine/bodies/venus.yaml", "-", "x"]), 2)

    def test_member_solve_is_strict_in_a_strict_run(self):
        from solver import run_oracle as ro
        p = _ordinary()
        self.addCleanup(p.stop)
        with tempfile.TemporaryDirectory() as td:
            path = _write(_stale_doc("venus"), td, "venus")
            p1, p2 = _no_solve()
            with p1, p2, mock.patch.object(xm, "recompute", side_effect=AssertionError("recomputed")):
                rec = ro.one(str(path), 1700.0, context.Options(silicate_records=True, x0_strict=True), chain=False)
        self.assertEqual(rec["outcome_kind"], "refusal")
        self.assertEqual(rec["member"]["declared_refusal"]["rule"], "crust_x0_stale")
        self.assertIs(rec["header"]["options"]["x0_strict"], True)


@unittest.skipUnless(os.environ.get("NEARSTARS_HEAVY") == "1",
                     "NEARSTARS_HEAVY=1 (solve (i) per body, minutes; G-R3 two crusted Venus solves)")
class RMidSolves(_Cache):
    """G-R1 and G-R3, on the declaring platform (the block's source names it)."""

    def setUp(self):
        super().setUp()
        p = _ordinary()
        self.addCleanup(p.stop)

    def test_g_r1_recomputed_x0_equals_the_block(self):
        for name in ("mars", "venus"):
            body = _load(_missing_doc(name), name)
            with self.subTest(body=name), warnings.catch_warnings():
                warnings.simplefilter("ignore", xm.CrustX0Recomputed)
                x0, stamp, note = xm.recompute(body, _views_now(body), "missing")
                rc, line = _x0_check(name, x0)          # within X0_LINE on the declaring platform, DRIFT ≤ B elsewhere
                print(f"  G-R1 {name}: {line}")
                self.assertEqual(rc, 0, line)
                self.assertEqual(stamp, _doc(name)["inputs"][REC]["views"])
                self.assertEqual(note.fields["cache"], "miss")
                x1, _s, n1 = xm.recompute(body, _views_now(body), "missing")
                self.assertEqual((x1, n1.fields["cache"]), (x0, "hit"))

    def test_g_r3_stale_venus_solves_in_ordinary_mode(self):
        body = _load(_stale_doc("venus"), "venus")
        x_block = _doc("venus")["inputs"][REC]["value"]
        opt = context.Options(silicate_records=True, sensitivity_dt=0.0)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", xm.CrustX0Recomputed)
            a1, _x = sv.solve(body, opt)                     # empty cache: solve (i), then the crusted solve
            self.assertIsInstance(a1, result.Answer)
            n1 = next(n for n in a1.notes if n.kind == "crust_x0_recomputed")
            rc, line = _x0_check("venus", n1.fields["x0"])
            print(f"  G-R3 venus: {line}")
            self.assertEqual((rc, n1.fields["cache"]), (0, "miss"), line)
            self.prime(body, x_block * (1.0 + 1e-6))         # a different cache value: another body, another id
            a2, _x = sv.solve(body, opt)
        self.assertIsInstance(a2, result.Answer)
        sid = [next(q.provenance.solver.solve_id for q in a.quantities) for a in (a1, a2)]
        self.assertNotEqual(sid[0], sid[1])
        shipped, _ = from_v1.load_v1("engine/bodies/venus.yaml", silicate_records=True)   # a1's body is the block's
        self.assertEqual(sv._canonical(xm.with_x0(body, x_block, _views_now(body))), sv._canonical(shipped))


if __name__ == "__main__":
    unittest.main()
