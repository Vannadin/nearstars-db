# 보드 M 경로 파일 시험(풀이 없음) — silicate_route 의 철자·링크·거절 대조(합격 10), 진입점마다 경로가 닿는지와 조회를 뺀 변이(합격 11)
"""Board M (prereg-M-switch §1, §6 items 10 and 11): solver/data/silicate_routes.yaml routes Mars and Venus to the record
route at every default entry point; zero-solve throughout (entry points stubbed below the route lookup)."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from solver import context, crust_ground as cg, from_v1, method_term as mt, result, run_oracle as ro

REPO = Path(from_v1.__file__).resolve().parent.parent
MARS = REPO / "engine" / "bodies" / "mars.yaml"
EARTH = REPO / "engine" / "bodies" / "earth.yaml"
PANDORA = REPO / "engine" / "bodies" / "pandora.yaml"
DANTE = REPO / "engine" / "bodies" / "dante_fixture.yaml"   # board EP: the shipped unlisted body (legacy by §4's line)


class TRouteReader(unittest.TestCase):
    """Acceptance 10."""

    def test_spellings_of_a_routed_file_agree(self):
        cwd = os.getcwd()
        try:
            os.chdir(REPO)
            for p in (str(MARS), "engine/bodies/mars.yaml", "./engine/bodies/../bodies/mars.yaml"):
                with self.subTest(p=p):
                    self.assertIs(from_v1.silicate_route(p), True)
        finally:
            os.chdir(cwd)
        self.assertIs(from_v1.silicate_route(REPO / "engine" / "bodies" / "venus.yaml"), True)

    def test_unlisted_and_outside_paths_are_legacy(self):
        self.assertIs(from_v1.silicate_route(DANTE), False)                      # board EP: Earth is routed now
        d = Path(tempfile.mkdtemp())
        (d / "mars.yaml").write_bytes(MARS.read_bytes())
        self.assertIs(from_v1.silicate_route(d / "mars.yaml"), False)            # a temp copy is no key
        out = d / "outside.yaml"
        out.write_text("x: 1\n")
        link = d / "link.yaml"
        link.symlink_to(out)
        self.assertIs(from_v1.silicate_route(link), False)                       # a symlink resolving outside

    def test_a_symlink_inside_bodies_to_mars_routes(self):
        """64 n2 on the registration: a link that resolves to mars.yaml is mars.yaml's key (stated, not a leak)."""
        d = Path(tempfile.mkdtemp())
        link = d / "m.yaml"
        link.symlink_to(MARS)
        self.assertIs(from_v1.silicate_route(link), True)

    def test_bad_values_and_stale_keys_refuse_every_lookup(self):
        """64 n1: the whole file is validated on every lookup, so one bad entry refuses Earth's lookup too."""
        for routes in ({"engine/bodies/mars.yaml": "on"}, {"engine/bodies/nowhere.yaml": "records"},
                       {"engine/bodies/mars.yaml": "records", "solver/data/presets.yaml": "legacy"}):
            with self.subTest(routes=routes):
                for p in (MARS, EARTH):
                    got = from_v1.silicate_route(p, routes)
                    self.assertIsInstance(got, result.Refusal)
                    self.assertEqual(got.id, "input.silicate_route")

    def test_an_unreadable_or_shapeless_file_refuses(self):
        d = Path(tempfile.mkdtemp())
        (d / "a.yaml").write_text("routes: [1, 2]\n")
        for src in (d / "missing.yaml", d / "a.yaml"):
            with self.subTest(src=src.name):
                self.assertEqual(from_v1.silicate_route(EARTH, src).id, "input.silicate_route")

    def test_a_routes_mapping_naming_earth_routes_earth(self):
        self.assertIs(from_v1.silicate_route(EARTH, {"engine/bodies/earth.yaml": "records"}), True)

    def test_the_shipped_file(self):
        import yaml
        doc = yaml.safe_load(from_v1.SILICATE_ROUTES.read_text(encoding="utf-8"))
        self.assertEqual(doc, {"routes": {"engine/bodies/mars.yaml": "records", "engine/bodies/venus.yaml": "records",
                                    "engine/bodies/earth.yaml": "records", "engine/bodies/pandora.yaml": "records"}})


class TEntryPoints(unittest.TestCase):
    """Acceptance 11: each routed entry point reaches the route; with the lookup removed (a mutant), it does not.
    The unmutated case runs first in each test."""

    def setUp(self):                                   # 64 H2: no test here may write a shipped card
        self._cards = {f: f.read_bytes() for f in (REPO / "solver" / "cards" / "crust").glob("*.yaml")}

    def tearDown(self):
        now = {f: f.read_bytes() for f in (REPO / "solver" / "cards" / "crust").glob("*.yaml")}
        self.assertEqual(now, self._cards, "a test wrote solver/cards/crust")

    def _ro_main(self, path):
        seen = {}

        def one(body_yaml, state, options=None, chain=True, member=None, registry=None):
            seen.setdefault("options", options)
            return {"header": {}, "state": state}
        p = Path(tempfile.mkdtemp(), "pts.json")
        p.write_text("[]")
        with mock.patch.object(ro, "one", one):
            rc = ro.main([str(path), str(p), tempfile.mkdtemp()])
        return rc, seen.get("options")

    def _ro_one(self, path):
        seen = {}

        def _one(body_yaml, state, options, chain, member=None, registry=None):
            seen["options"] = options
            return {"header": {}}
        with mock.patch.object(ro, "_one", _one):
            ro.one(str(path), "declared")
        return seen["options"]

    def _mt_main(self, path):
        seen = {}

        def controls(body_yaml, silicate_records=False):
            seen["s"] = silicate_records
            return {"holds": True}
        with mock.patch.object(mt, "controls", controls), mock.patch("builtins.print"):
            mt.main(["controls", str(path)])
        return seen["s"]

    def _cg_write(self, path):
        seen = {}

        def solve(body, opts):
            seen["opts"] = opts
            raise cg.Refused("stub", "stop after the solve call")
        with mock.patch.object(cg.sv, "solve", solve):
            try:
                cg.write(path)
            except cg.Refused:
                pass
        return seen["opts"].silicate_records

    def _cg_sid(self, path):
        seen = {}

        def sid(body, silicate=False, k=None):
            seen["s"] = silicate
            return "x"
        card = cg.card_path(path)
        with mock.patch.object(cg, "solve_id_now", sid), mock.patch("builtins.print"):
            if card.exists():
                cg.check(path)
        return seen.get("s")

    def _all(self):
        return {"run_oracle.main": self._ro_main(MARS)[1].silicate_records,
                "run_oracle.one(None)": self._ro_one(MARS).silicate_records,
                "method_term.main": self._mt_main(MARS),
                "crust_ground.write": self._cg_write(MARS),
                "crust_ground.check→solve_id_now": self._cg_sid(MARS)}

    def test_mars_routes_at_every_entry_point_and_the_mutant_does_not(self):
        got = self._all()
        for k, v in got.items():
            with self.subTest(entry=k):
                self.assertIs(v, True)
        with mock.patch.object(from_v1, "silicate_route", lambda *a, **k: False):   # the lookup removed
            mut = self._all()
        for k, v in mut.items():
            with self.subTest(mutant=k):
                self.assertIs(v, False)

    def test_earth_routes_dante_stays_legacy_and_explicit_options_win(self):
        # board EP (prereg-EP-switch §2): Earth is routed; Dante is the shipped unlisted body
        self.assertIs(self._ro_main(EARTH)[1].silicate_records, True)
        self.assertIs(self._ro_one(EARTH).silicate_records, True)
        self.assertIs(self._mt_main(EARTH), True)
        self.assertIs(self._ro_one(PANDORA).silicate_records, True)                # 64 n1: Pandora by name
        self.assertIs(self._ro_main(DANTE)[1].silicate_records, False)
        self.assertIs(self._ro_one(DANTE).silicate_records, False)
        self.assertIs(self._mt_main(DANTE), False)
        seen = {}
        with mock.patch.object(ro, "_one", lambda b, s, o, c, m=None, r=None: seen.setdefault("o", o) and {"header": {}}):
            ro.one(str(MARS), "declared", context.Options(x0_strict=True))
        self.assertIs(seen["o"].silicate_records, False)

    def test_a_bad_route_file_stops_each_entry_point(self):
        bad = from_v1.rf.make("input.silicate_route", "silicate_routes.yaml", path="x", why="test")
        with mock.patch.object(from_v1, "silicate_route", lambda *a, **k: bad), mock.patch("builtins.print"):
            self.assertEqual(self._ro_main(MARS)[0], 2)
            self.assertEqual(ro.one(str(MARS), "declared")["refusal"]["id"], "input.silicate_route")
            self.assertEqual(mt.main(["controls", str(MARS)]), 2)
            with self.assertRaises(cg.Refused) as e:
                cg.write(MARS)
            self.assertEqual(e.exception.rid, "crust_ground.silicate_route")

    def test_legacy_materials_with_no_flag_on_a_routed_body_stops(self):
        """§6 item 6: route applies, so the existing «records needs the registry» STOP fires (intended)."""
        p = Path(tempfile.mkdtemp(), "pts.json")
        p.write_text("[]")
        with mock.patch("builtins.print"):
            self.assertEqual(ro.main([str(MARS), str(p), tempfile.mkdtemp(), "--legacy-materials"]), 2)
            self.assertEqual(ro.main([str(EARTH), str(p), tempfile.mkdtemp(), "--legacy-materials"]), 2)   # board EP
            self.assertEqual(ro.main([str(DANTE), str(p), tempfile.mkdtemp(), "--legacy-materials"]), 0)


if __name__ == "__main__":
    unittest.main()


class TSolveIdAtK(unittest.TestCase):
    """The record route's solve_id is formed from the views at the solved k; solve_id_now takes the card's k."""

    def test_k_reaches_the_views(self):
        seen = {}
        real = cg.sv._views_at

        def views_at(body, views, k):
            seen["k"] = k
            return real(body, views, k)
        body, _doc = cg._load(MARS, True)
        with mock.patch.object(cg.sv, "_views_at", views_at):
            cg.solve_id_now(body, True, 1.0123)
        self.assertEqual(seen["k"], 1.0123)
        self.assertEqual(cg._card_k({"crust_grounding_card": {"solve_dependent": {"consistency": {"inversion": {"k": 2.0}}}}}), 2.0)
        self.assertIsNone(cg._card_k({"crust_grounding_card": {}}))
