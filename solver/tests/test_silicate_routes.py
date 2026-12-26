# 규산염 기록 경로 시험 — silicate_records 스위치 하나가 모든 경로를 켜고 끔, 조성 지문 맞춤·불일치 거절, 경계 미정 표는 개발 때만, solve_id 묶음 (규산염 기록 등록 §4)
"""Tests of the silicate routes (rewrite/phase2-silicate-record-registration.frozen.md §4; 68 S1, S3; §7 item 10).
Records are synthetic and live in a temporary directory; the roster bodies are the shipped body files.

Run from the worktree root:  <solver venv>/python -m unittest solver.tests.test_silicate_routes
"""
import dataclasses
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

import yaml

from solver import context, crust_x0, from_v1, legacy_materials as lm, material_registry as mr, refusals, result
from solver import material_assemblage as ma
from solver import material_view as mv
from solver import read_view
from solver import solve as sv
from solver.tests import test_material_assemblage as T

ROOT = Path(__file__).resolve().parents[2]
ROSTER = ("earth", "venus", "mars", "pandora", "dante_fixture")
MARS_KEY = "19e84b63bac74c9a"


def body(name):
    # crust step 5 (note 3): earth/mars/venus.yaml declare the crust, and a crust card refuses on the record route by name
    # (crust step 1's rule crust_card_record_route; test_s10.ShippedCrustRecordRoute pins it). These tests' subject is the
    # silicate record routes, so every fixture is the body without its crust keys; subjects and tolerances are unchanged
    return crust_x0.load_file_without_crust(ROOT / "engine/bodies" / f"{name}.yaml")


def copy_shipped(d, skip=()):
    """The shipped records, the manifest and the records' own tables into d (on a TIP every shipped record that
    carries a table, the assemblage records and the hand-over, loads only with it; ea on 4d9661b8)."""
    for f in mr.MATERIALS_DIR.glob("*.yaml"):
        if f.name not in mr.NOT_RECORDS and f.name not in skip:
            (Path(d) / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    (Path(d) / "sources.yaml").write_text((mr.MATERIALS_DIR / "sources.yaml").read_text(encoding="utf-8"),
                                          encoding="utf-8")
    (Path(d) / "tables").mkdir(exist_ok=True)
    for f in (mr.MATERIALS_DIR / "tables").glob("*"):
        (Path(d) / "tables" / f.name).write_bytes(f.read_bytes())


def registry(d, keys=(("silicate_slb_default_bse", "14f8758a7681f418"), ("silicate_slb_mars_khan2022", MARS_KEY)),
             status="pinned", allow_development=False):
    """A registry holding the shipped records plus synthetic assemblage records under the given ids and keys."""
    copy_shipped(d)
    tb = T.table()
    body_ = (json.dumps(tb, sort_keys=True, separators=(",", ":")) + "\n").encode()
    for rid, key in keys:
        (Path(d) / "tables" / f"{rid}.json").write_bytes(body_)
        rec = T.record(hashlib.sha256(body_).hexdigest(), status)
        rec.update(id=rid, composition_key=key, requires_switch="silicate_records")
        rec["assemblage"]["file"] = f"tables/{rid}.json"
        (Path(d) / f"{rid}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
    got = mr.load(Path(d), allow_development=allow_development)
    assert isinstance(got, mr.Registry), got
    return got


def kinds(views):
    return {lid: (type(v).__name__, getattr(v, "material_id", None)) for lid, v in views.items()}


class Switch(unittest.TestCase):
    def test_off_is_today(self):
        """§4: with the switch off every layer of every roster body resolves exactly as today; no silicate route is
        consulted, even one planted in SILICATE_ROUTES (a fifth route not under the flag fails this)."""
        today = mr.load()                                   # the shipped records, no assemblage record among them
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            real, planted = sv._silicate_route, dict(sv.SILICATE_ROUTES)
            try:
                sv._silicate_route = lambda *a, **k: (_ for _ in ()).throw(AssertionError("route consulted"))
                sv.SILICATE_ROUTES = {**planted, "silicate_basal_const": "silicate_slb_default_bse"}
                for name in ROSTER:
                    b = body(name)
                    with self.subTest(body=name):
                        off = sv._views(b, registry=reg, silicate=False)
                        base = sv._views(b, registry=today)
                        self.assertEqual(kinds(off) if isinstance(off, dict) else off,
                                         kinds(base) if isinstance(base, dict) else base)
            finally:
                sv._silicate_route, sv.SILICATE_ROUTES = real, planted

    def test_on_routes(self):
        """§4's table: Earth's mantle and lid and Venus read default_bse; Mars's mantle reads its record by key, its
        basal layer the basal record (Q6); Dante stays legacy (Q5)."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            for name, want in (("earth", "silicate_slb_default_bse"), ("venus", "silicate_slb_default_bse"),
                               ("pandora", "silicate_slb_default_bse"), ("mars", "silicate_slb_mars_khan2022")):
                b = body(name)
                views = sv._views(b, registry=reg, silicate=True)
                with self.subTest(body=name):
                    self.assertIsInstance(views, dict)
                    sil = [l for l in b.layers if l.material in ("silicate", "silicate_decl")]
                    self.assertTrue(sil)
                    for l in sil:
                        self.assertIsInstance(views[l.id], ma.AssemblageView)
                        self.assertEqual(views[l.id].material_id, want)
                    for l in b.layers:
                        if l.material == lm.BASAL_CONST:              # Q6: the basal record over the mantle's view
                            self.assertIsInstance(views[l.id], ma.BasalView)
            b = body("dante_fixture")
            on = sv._views(b, registry=reg, silicate=True)
            self.assertEqual(kinds(on), kinds(sv._views(b, registry=None)))

    def test_boundaries_pending_refused_outside_development(self):
        """68 S3: an assemblage record with pending boundaries is not read unless the registry is a development one."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d)
            got = sv._views(body("earth"), registry=reg, silicate=True)
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.id, "input.cross_field")
        self.assertEqual(got.evidence["rule"], "record_boundaries_pending")

    def test_composition_key_misses(self):
        """§4, §7 item 10 at the resolver: a silicate_decl layer whose fingerprint has no record refuses by name,
        naming the key and the built keys; one changed oxide misses."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            b = body("mars")
            layers = []
            for l in b.layers:
                if l.material == lm.BASAL_CONST:       # it stays legacy and would refuse first on the moved oxides
                    continue
                if l.material == "silicate_decl":
                    v = dict(l.composition.value)
                    v["MgO"] += 0.01
                    l = dataclasses.replace(l, composition=dataclasses.replace(l.composition, value=v))
                layers.append(l)
            got = sv._views(dataclasses.replace(b, layers=tuple(layers)), registry=reg, silicate=True)
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.id, "input.no_table_for_composition")
        self.assertNotEqual(got.evidence["composition_key"], MARS_KEY)
        self.assertIn(MARS_KEY, got.evidence["built_keys"])
        self.assertIn("input.no_table_for_composition", refusals.REGISTRY)


def with_layer(b, lid, **over):
    return dataclasses.replace(b, layers=tuple(dataclasses.replace(l, **over) if l.id == lid else l for l in b.layers))


def _crustless_mars(d):
    """mars.yaml without its crust keys, in directory `d`. The drivers load a body for the run's route (crust
    record-route D1-a), and mars.yaml has no record-route x₀ block until the blocks are printed on the rebuilt sets, so
    a switch-passing test runs on the crust-free form."""
    import yaml
    from solver import crust_x0
    doc = yaml.safe_load((ROOT / "engine/bodies/mars.yaml").read_text(encoding="utf-8"))
    for k in crust_x0.CRUST_KEYS:
        doc["inputs"].pop(k, None)
        (doc.get("units") or {}).pop(k, None)
    f = Path(d) / "mars.yaml"
    f.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return f


def closure_on(b, lid, name):
    return dataclasses.replace(b, closure=dataclasses.replace(b.closure, kind="composition", layer=lid, name=name,
                                                              lo=0.1, hi=0.9))


class Routes(unittest.TestCase):
    """68 B1, B3 on aa48d1bf: one test per route guard."""

    def test_closure_axis_refused_as_legacy(self):
        """B1 / R13: a closure axis on a routed layer refuses exactly as legacy does, switched on or off."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            for name, lid, axis in (("earth", "mantle", "mg_number"), ("mars", "mantle", "fe_number")):
                b = closure_on(body(name), lid, axis)
                layer = next(l for l in b.layers if l.id == lid)
                off = sv._view_for(b, layer, 0.5, 0.0, reg, False)
                on = sv._view_for(b, layer, 0.5, 0.0, reg, True)
                with self.subTest(body=name):
                    self.assertIsNone(on[0])
                    self.assertEqual(on, off)
                    self.assertEqual(on[1][0], "closure_axis")

    def test_one_record_per_composition(self):
        """R4: two assemblage records with one composition key STOP at load."""
        with tempfile.TemporaryDirectory() as d:
            copy_shipped(d)
            tb = T.table()
            raw = (json.dumps(tb, sort_keys=True, separators=(",", ":")) + "\n").encode()
            for rid in ("silicate_slb_a", "silicate_slb_b"):
                (Path(d) / "tables" / f"{rid}.json").write_bytes(raw)
                rec = T.record(hashlib.sha256(raw).hexdigest(), "pinned")
                rec.update(id=rid, composition_key=MARS_KEY)
                rec["assemblage"]["file"] = f"tables/{rid}.json"
                (Path(d) / f"{rid}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
            got = mr.load(Path(d))
        self.assertIsInstance(got, mr.LoadStop)
        self.assertEqual(got.id, "material.kind_rule")
        self.assertIn("one assemblage record per composition", got.evidence["why"])

    def test_ambiguous_key_at_the_resolver(self):
        """R4: a hand-built registry with two records under one key is refused by name, never resolved to one."""
        from types import MappingProxyType
        from solver.result import freeze
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            twin = dict(result.plain(reg.records["silicate_slb_mars_khan2022"]), id="silicate_slb_mars_twin")
            reg2 = mr.Registry(MappingProxyType({**reg.records, "silicate_slb_mars_twin": freeze(twin)}),
                               reg.unavailable, reg.warnings, True,
                               MappingProxyType({**reg.tables, "silicate_slb_mars_twin": reg.tables[
                                   "silicate_slb_mars_khan2022"]}))
            b = body("mars")
            layer = next(l for l in b.layers if l.material == "silicate_decl")
            v, why = sv._view_for(b, layer, None, 0.0, reg2, True)
        self.assertIsNone(v)
        self.assertEqual(why[0], "composition_key_ambiguous")

    def test_switched_record_names_need_the_switch(self):
        """registry_for: a body whose only record names require the switch loads no registry with the switch off (as
        before the record file existed); on, it loads. Mars to the record (item 5): Mars's core is the record
        fe_alloy_2a, which needs no switch, so the premise is held on Mars with its core renamed to an engine material
        that is no record (fe_eps; registry_for reads layer names only); Mars itself loads exactly fe_alloy_2a with the
        switch off — the basal record still waits for the switch."""
        mars = body("mars")
        got = sv.registry_for(mars, context.Options())
        self.assertIsInstance(got, mr.Registry)
        self.assertEqual(set(got.records), {"fe_alloy_2a"})
        core = next(l for l in mars.layers if l.material == "fe_alloy_2a")
        plain = dataclasses.replace(mars, layers=tuple(dataclasses.replace(l, material="fe_eps", composition=None)
                                                       if l is core else l for l in mars.layers))
        self.assertNotIn("fe_eps", {f.stem for f in mr.MATERIALS_DIR.glob("*.yaml")})
        self.assertIn("silicate_basal_const", {l.material for l in plain.layers})
        self.assertIsNone(sv.registry_for(plain, context.Options()))
        self.assertIsInstance(sv.registry_for(plain, context.Options(silicate_records=True)), mr.Registry)

    def test_registry_loads_for_silicate_routes(self):
        """R5: a body whose only record-named layers are silicate routes gets a registry only when switched on."""
        import types
        b = types.SimpleNamespace(layers=[types.SimpleNamespace(material="silicate")])
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            self.assertIsNone(sv.registry_for(b, context.Options(), reg))
            self.assertIs(sv.registry_for(b, context.Options(silicate_records=True), reg), reg)

    def test_option_reaches_every_views_call(self):
        """R6, R7: the solve's views and the sensitivity rebuild both read options.silicate_records."""
        seen = []
        real = sv._views

        def spy(*a, **k):
            seen.append(k.get("silicate", a[3] if len(a) > 3 else False))
            raise _Stop()

        class _Stop(Exception):
            pass
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            try:
                sv._views = spy
                with self.assertRaises(_Stop):
                    sv.solve(body("earth"), context.Options(silicate_records=True), registry=reg)
                with self.assertRaises(_Stop):
                    sv._with_sensitivity(body("earth"), {}, None, context.Options(silicate_records=True), None, (),
                                         registry=reg)
            finally:
                sv._views = real
        self.assertEqual(seen, [True, True])

    def test_named_record_direct(self):
        """R8, R15: a layer naming an assemblage record directly gets an AssemblageView (switch on: the record requires
        it), and with params it refuses."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            b = with_layer(body("earth"), "mantle", material="silicate_slb_default_bse")
            layer = next(l for l in b.layers if l.id == "mantle")
            v, why = sv._view_for(b, layer, None, 0.0, reg, True)
            self.assertIsInstance(v, ma.AssemblageView)
            mars = body("mars")
            dens = next(l.params["density"] for l in mars.layers if l.material == lm.BASAL_CONST)
            b2 = with_layer(b, "mantle", params={"density": dens})
            v, why = sv._view_for(b2, next(l for l in b2.layers if l.id == "mantle"), None, 0.0, reg, True)
            self.assertIsNone(v)
            self.assertEqual(why[0], "record_params")

    def test_direct_record_checks_the_declared_composition(self):
        """Review 2 R-S-03: a layer naming an assemblage record directly with a declared composition is checked against
        the record's composition_key, as the silicate_decl route matches it: the record's own fingerprint answers, one
        changed oxide refuses by record_composition naming both keys. Before the fix the branch returned before any
        composition guard and answered on the record whatever the layer declared; this test fails there."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            mars = body("mars")
            decl = next(l for l in mars.layers if l.material == "silicate_decl")
            rid = "silicate_slb_mars_khan2022"
            same = with_layer(mars, decl.id, material=rid)
            v, why = sv._record_view(same, next(l for l in same.layers if l.id == decl.id), False, 0.0, reg)
            self.assertIsNone(why)
            self.assertIsNotNone(v)
            moved = dict(decl.composition.value)
            moved["MgO"] += 0.01
            other = with_layer(mars, decl.id, material=rid,
                               composition=dataclasses.replace(decl.composition, value=moved))
            v, why = sv._record_view(other, next(l for l in other.layers if l.id == decl.id), False, 0.0, reg)
        self.assertIsNone(v)
        self.assertEqual(why[0], "record_composition")
        self.assertIn(MARS_KEY, why[1])

    def test_silicate_with_composition_stays_legacy(self):
        """R11: `silicate` with a declared composition is not routed (only the no-composition line is): it refuses
        as today, switched on or off."""
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            mars = body("mars")
            comp = next(l for l in mars.layers if l.material == "silicate_decl")
            b = with_layer(body("earth"), "mantle", composition=comp.composition, system=comp.system)
            on = sv._views(b, registry=reg, silicate=True)
            off = sv._views(b, registry=reg, silicate=False)
        self.assertIsInstance(on, result.Refusal)
        self.assertEqual((on.id, on.evidence.get("rule")), (off.id, off.evidence.get("rule")))
        self.assertEqual(on.evidence.get("rule"), "composition_not_consumed")


class BasalRecord(unittest.TestCase):
    """§7.4a: the basal record (Q6)."""

    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.reg = registry(self.d.name, allow_development=True)
        self.mars = body("mars")
        self.basal = next(l for l in self.mars.layers if l.material == lm.BASAL_CONST)

    def tearDown(self):
        self.d.cleanup()

    def test_density_and_dtdp(self):
        """ρ equals the declared 4050 kg/m³; dT/dP equals the overlying assemblage record's at the same (P, T) to
        1e-12; the notes name the declared grade."""
        views = sv._views(self.mars, registry=self.reg, silicate=True)
        bv = views[self.basal.id]
        above = bv.overlying
        self.assertIsInstance(above, ma.AssemblageView)
        self.assertEqual(above.material_id, "silicate_slb_mars_khan2022")
        for p, t in ((2.1e10, 420.0), (2.5e10, 510.0), (2.8e10, 375.0)):      # inside the synthetic table
            got, ref = bv.state(p, t), above.state(p, t)
            with self.subTest(p=p, t=t):
                self.assertEqual(got[0], 4050.0)
                self.assertLessEqual(abs(got[1] - ref[1]), 1e-12 * abs(ref[1]))
                self.assertTrue(any(isinstance(n, mv.DeclaredNote) and "declared" in n.text for n in got[2]))
        self.assertEqual(bv.name, lm.BASAL_CONST)
        self.assertEqual(bv.onset_curves(2e10, 2000.0), above.onset_curves(2e10, 2000.0))

    def test_no_overlying_assemblage_refuses(self):
        """Control: the record with no overlying assemblage layer refuses by name."""
        legacy_above = {l.id: lm.LegacyView("silicate", lm.eos.MATERIALS["silicate"], 1600.0) for l in self.mars.layers}
        v, why = sv._basal_view(self.mars, self.basal, legacy_above, self.reg)
        self.assertIsNone(v)
        self.assertEqual(why[0], "basal_without_assemblage")

    def test_missing_density_refuses(self):
        """Control: a missing `density` param refuses, as today's silicate_basal_const does."""
        b = with_layer(self.mars, self.basal.id, params={k: v for k, v in self.basal.params.items() if k != "density"})
        got = sv._views(b, registry=self.reg, silicate=True)
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual(got.id, "input.unknown_material")
        off = sv._views(b, registry=self.reg, silicate=False)
        self.assertEqual(off.id, got.id)

    def test_other_params_refused(self):
        """The record_params lift is for density and thickness_km only."""
        b = with_layer(self.mars, self.basal.id, params={**self.basal.params, "porosity": self.basal.params["density"]})
        got = sv._views(b, registry=self.reg, silicate=True)
        self.assertEqual((got.id, got.evidence["rule"]), ("input.cross_field", "record_params"))

    def test_formula_check_identity(self):
        """The record's one formula check (ρ = the layer's declared density, tolerance 0), run here since P4 lists
        the record as a context record."""
        rec = result.plain(self.reg.records[lm.BASAL_CONST])
        fc = rec["formula_checks"][0]
        views = sv._views(self.mars, registry=self.reg, silicate=True)
        bv = ma.BasalView(rec, fc["state"]["layer_density"], views["mantle"], 1600.0)
        got = bv.state(2.5e10, 510.0)[0]
        self.assertLessEqual(abs(got - fc["expected"]), fc["tolerance"])

    def test_record_route_never_builds_it(self):
        """The plain record route refuses to build the basal record (it needs the layer above)."""
        v, why = sv._record_view(self.mars, self.basal, False, 0.0, self.reg)
        self.assertIsNone(v)
        self.assertEqual(why[0], "record_context")

    def test_hand_over_record_named_by_a_layer_refuses(self):
        """Review 2 R-M-02: a layer naming the hand-over record (a context record: eos form «handover», read only
        through an assemblage record above p_dataset) refuses by record_context, as the basal record does, instead of
        reaching a RecordView whose first read raised ValueError («form 'handover' is not built in this view»). Before
        the fix _record_view built that view, and this test fails."""
        hid = next(r for r, rec in self.reg.records.items()
                   if any(ph["eos"]["form"] == "handover" for ph in rec["phases"]))
        b = with_layer(self.mars, "mantle", material=hid, params=None, composition=None)
        v, why = sv._record_view(b, next(l for l in b.layers if l.id == "mantle"), False, 0.0, self.reg)
        self.assertIsNone(v)
        self.assertEqual(why[0], "record_context")
        self.assertIn(hid, why[1])
        got = sv._views(b, registry=self.reg, silicate=True)
        self.assertEqual((got.id, got.evidence["rule"]), ("input.cross_field", "record_context"))

    def test_notes_attributed_to_the_basal_record(self):
        """68: the overlying view's band note rides with the basal answer under the basal record's id."""
        views = sv._views(self.mars, registry=self.reg, silicate=True)
        notes = views[self.basal.id].state(2.5e10, 510.0)[2]
        bands = [n for n in notes if isinstance(n, mv.BandNote)]
        self.assertTrue(bands)
        self.assertTrue(all(n.material_id == lm.BASAL_CONST for n in bands))

    def test_rebuilds_carry_the_basal_view(self):
        """68: the sensitivity rebuild's basal view holds the rebuilt overlying view; a closure rebuild of the
        overlying layer rebuilds the basal view over the new one."""
        b2 = dataclasses.replace(self.mars, surface=dataclasses.replace(self.mars.surface,
                                                                        t_pot=self.mars.surface.t_pot + 10.0))
        v2 = sv._views(b2, registry=self.reg, silicate=True)
        self.assertIs(v2[self.basal.id].overlying, v2["mantle"])
        self.assertEqual(v2["mantle"].t_pot, b2.surface.t_pot)
        # re-pinned by the crust record-route step (6508139b §1 (a2), note 1 A.2): an assemblage view on the closure
        # layer is a KView and its one fit axis is density_factor; _views_at rebuilds it fresh at x, and the basal view
        # over it is rebuilt over the new view (it went through a planted legacy _view_for with axis fe_number before;
        # that axis now refuses by name)
        from solver import kview
        core = next(l for l in self.mars.layers if l.id == "core")       # the core keeps a declared S off the S axis
        core = dataclasses.replace(core, composition=dataclasses.replace(
            core.composition, value={**dict(core.composition.value), "S": 0.15}))
        b3 = closure_on(dataclasses.replace(self.mars, layers=tuple(core if l.id == "core" else l
                                                                    for l in self.mars.layers)), "mantle",
                        "density_factor")
        views = sv._views(b3, registry=self.reg, silicate=True)
        got = sv._views_at(b3, views, 1.01)
        self.assertIsInstance(got["mantle"], kview.KView)
        self.assertEqual(got["mantle"].density_factor, 1.01)
        self.assertIsNot(got["mantle"], views["mantle"])
        self.assertIs(type(got[self.basal.id]), ma.BasalView)
        self.assertIs(got[self.basal.id].overlying, got["mantle"])
        with self.assertRaisesRegex(RuntimeError, "fits only density_factor"):
            sv._views_at(closure_on(self.mars, "mantle", "fe_number"), views, 0.5)

    def test_registry_walkers_never_meet_a_context_record(self):
        """68: the registry's own RecordView builds (triple points, blend conflicts) return before a context record."""
        rec = dict(result.plain(self.reg.records[lm.BASAL_CONST]))
        rec["triple_points"] = [{"phases": ["a", "b", "c"]}]
        self.assertIsNone(mr.triple_point_misses(rec, "x.yaml"))
        rec["phases"] = [{**rec["phases"][0], "joins_within": [{"kind": "blend", "between": ["a", "b"]}]}]
        self.assertIsNone(mr.source_conflicts(rec, "x.yaml"))

    def test_named_assemblage_record_needs_the_switch(self):
        """68: a layer naming an assemblage record directly reads it only with the switch on (requires_switch)."""
        b = with_layer(body("earth"), "mantle", material="silicate_slb_default_bse")
        on = sv._views(b, registry=self.reg, silicate=True)
        self.assertIsInstance(on["mantle"], ma.AssemblageView)
        off = sv._views(b, registry=self.reg, silicate=False)
        self.assertIsInstance(off, result.Refusal)
        self.assertEqual(off.id, "input.unknown_material")

    def test_overlying_refusal_carries_the_basal_id(self):
        """68 K6 (Q6 condition 1): an overlying record's refusal read through the basal view is re-raised under the
        basal record's id, keeps the overlying refusal id, and names the overlying record in why."""
        from solver import stepper as st

        class _Refusing:
            material_id = "silicate_slb_mars_khan2022"
            onset_curve_names = ()

            def state(self, p, t):
                return st.Stop("refused", mv.RecordRefusal(self.material_id, p, t,
                                                           "input.material_above_solid_window", "above the top"))
        rec = result.plain(self.reg.records[lm.BASAL_CONST])
        got = ma.BasalView(rec, 4050.0, _Refusing(), 1600.0).state(2.5e10, 2600.0)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.record.material_id, lm.BASAL_CONST)
        self.assertEqual(got.record.refusal, "input.material_above_solid_window")
        self.assertIn("silicate_slb_mars_khan2022", got.record.why)

    def test_layer_density_kind_rule(self):
        """68 K10: a layer_density phase is a single record's, reads layer_param density and takes dT/dP from_layer
        overlying_assemblage; each clause broken alone stops the load by name (wrong values of the two enums stop earlier,
        at the schema)."""
        src = yaml.safe_load((mr.MATERIALS_DIR / f"{lm.BASAL_CONST}.yaml").read_text(encoding="utf-8"))

        def breaks(edit):
            rec = json.loads(json.dumps(src))
            edit(rec)
            with tempfile.TemporaryDirectory() as d:
                copy_shipped(d, skip=(f"{lm.BASAL_CONST}.yaml",))
                (Path(d) / f"{lm.BASAL_CONST}.yaml").write_text(yaml.safe_dump(rec, sort_keys=False), encoding="utf-8")
                return mr.load(Path(d))
        cases = {                    # a wrong from_layer or layer_param value is the schema's enum (material.bad_shape)
            "from_layer missing": lambda r: r["phases"][0]["thermal"].pop("from_layer"),
            "layer_param missing": lambda r: r["phases"][0]["eos"].pop("layer_param"),
            "kind not single": lambda r: r.update(kind="branched", choice="chain"),
        }
        for name, edit in cases.items():
            with self.subTest(name):
                got = breaks(edit)
                self.assertIsInstance(got, mr.LoadStop)
                self.assertEqual(got.id, "material.kind_rule")
                self.assertIn("layer_density", got.evidence["why"])
        self.assertNotIsInstance(breaks(lambda r: None), mr.LoadStop)      # control: the record as shipped loads

    def test_off_keeps_legacy_basal(self):
        """With the record file present and the switch off, the basal layer is today's LegacyView."""
        views = sv._views(self.mars, registry=self.reg, silicate=False)
        self.assertIsInstance(views[self.basal.id], lm.LegacyView)


class MethodTerm(unittest.TestCase):
    """method_term passes the silicate switch to member_of and every solve it makes (the class of ad90aa3a's fix)."""

    def test_switch_reaches_member_and_solves(self):
        from solver import member as mb
        from solver import method_term as mt
        seen = {"member": [], "solve": []}
        real_m, real_s = mb.member_of, sv.solve

        class _Stop(Exception):
            pass

        def spy_member(body, materials="registry", registry=None, silicate_records=False, x0_strict=False):
            seen["member"].append((silicate_records, x0_strict))   # a measuring tool is R-mid strict (r2 HOLD H1)
            raise _Stop()

        def spy_solve(body, options=context.Options(), *a, **k):
            seen["solve"].append(options.silicate_records)
            raise _Stop()
        try:
            mb.member_of, sv.solve = spy_member, spy_solve
            td = tempfile.TemporaryDirectory()
            mars = _crustless_mars(td.name)
            for on in (True, False):
                with self.assertRaises(_Stop):
                    mt._body_at(str(mars), 1600.0, None, mr.load(), on)
                with self.assertRaises(_Stop):
                    mt.one_state(str(ROOT / "engine/bodies/earth.yaml"), "declared", "O1", registry=mr.load(),
                                 silicate_records=on)
        finally:
            mb.member_of, sv.solve = real_m, real_s
            td.cleanup()
        self.assertEqual(seen, {"member": [(True, True), (False, True)], "solve": [True, False]})

    def test_run_passes_the_switch_to_its_shared_member(self):
        """68 K16: run() solves an inverse body's member once for all its T_pot states, under the run's switch."""
        from solver import member as mb
        from solver import method_term as mt
        seen = []
        real_m, real_one = mb.member_of, mt.one_state

        def spy_member(body, materials="registry", registry=None, silicate_records=False, x0_strict=False):
            seen.append((silicate_records, x0_strict))             # strict, as every method_term solve (R-mid)
            return None

        def stub_one(body_yaml, state, tag, steps=mt.STEPS, member=None, registry=None, silicate_records=False):
            return {"body": "mars", "state": state}
        p = Path(tempfile.mkdtemp(), "pts.json")
        p.write_text(json.dumps([["mars", 1800.0, "node"]]))
        mars = _crustless_mars(tempfile.mkdtemp())
        try:
            mb.member_of, mt.one_state = spy_member, stub_one
            for on in (True, False):
                self.assertEqual(mt.run(str(mars), str(p),
                                        str(Path(tempfile.mkdtemp(), "o.jsonl")), silicate_records=on), 0)
        finally:
            mb.member_of, mt.one_state = real_m, real_one
        self.assertEqual(seen, [(True, True), (False, True)])


class SolveId(unittest.TestCase):
    def test_option_and_table_bind_solve_id(self):
        """The Option enters solve_id (§4); the view's record carries the compact sha, so a changed table moves the
        material bytes (68 S1), and two loads give one id."""
        b = body("earth")
        canon = {"x": 1}
        self.assertNotEqual(context.solve_id_of(canon, b"m", context.Options()),
                            context.solve_id_of(canon, b"m", context.Options(silicate_records=True)))
        ids = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as d:
                reg = registry(d, allow_development=True)
                ids.append(sv._material_bytes(sv._views(b, registry=reg, silicate=True)))
        self.assertEqual(ids[0], ids[1])
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            views = sv._views(b, registry=reg, silicate=True)
            lid = next(l.id for l in b.layers if l.material == "silicate")
            rec = dict(result.plain(views[lid].record))
            rec["assemblage"] = {**rec["assemblage"], "sha256": "f" * 64}
            moved = {**views, lid: ma.view(rec, reg.tables[views[lid].material_id], 1600.0)}
            self.assertNotEqual(sv._material_bytes(moved), ids[0])

    def test_handover_record_binds_solve_id(self):
        """Review 2 S-C-01: the hand-over record a view reads above p_dataset enters the material bytes, so a changed
        hand-over record (its values, or its table pin) moves solve_id. Before the fix only the assemblage record was
        hashed, and this test fails (equal bytes)."""
        from solver.from_v1 import thaw
        b = body("earth")
        with tempfile.TemporaryDirectory() as d:
            reg = registry(d, allow_development=True)
            views = sv._views(b, registry=reg, silicate=True)
            lid = next(l.id for l in b.layers if l.material == "silicate")
            v = views[lid]
            self.assertIsNotNone(v.handover, "Earth's switched mantle view holds the hand-over")
            hid, rid = v.handover.material_id, v.material_id
            base = sv._material_bytes(views)
            hrec = thaw(reg.get(hid))
            p_end = v.handover.p_end
            same = ma.HandOver(thaw(reg.get(hid)), reg.tables[hid], rid, p_end)
            self.assertEqual(sv._material_bytes({**views, lid: ma.view(thaw(reg.get(rid)), reg.tables[rid],
                                                                         v.t_pot, v.p_stop, v.p_floor, same)}), base)
            prm = hrec["phases"][0]["eos"]["params"]
            prm["rho0"] = {**prm["rho0"], "value": float(prm["rho0"]["value"]) * 1.001}
            moved = ma.HandOver(hrec, reg.tables[hid], rid, p_end)
            self.assertNotEqual(sv._material_bytes({**views, lid: ma.view(thaw(reg.get(rid)), reg.tables[rid],
                                                                            v.t_pot, v.p_stop, v.p_floor, moved)}), base)


class LidEvents(unittest.TestCase):
    def test_switched_lid_lands_the_onset_as_switched_off(self):
        """Review 2 S-C-02, moved by the lid registration (§2): on Earth at a hot T_pot (1750 K, where T_ad crosses the
        peridotite solidus above the lid's base) the switched lid's reference column lands the same onset events as the
        switch-off solve's. The lid pass runs through solve's own wiring (_lid_wiring) and column, with the solve's
        options. The lid itself watches its own T and lands no onset."""
        import math
        from solver import lid, rhs
        reg = mr.load()
        b = body("earth")
        b = dataclasses.replace(b, surface=dataclasses.replace(b.surface, t_pot=1750.0))
        lt = b.layers[-1]
        self.assertEqual(lt.thermal, "conductive")
        landed = {}
        for sil in (False, True):
            views = sv._views(b, registry=reg, silicate=sil)
            lv = views[lt.id]
            if sil:
                self.assertIsInstance(lv, (ma.AssemblageView, read_view.ReadView))
            opt = context.Options(silicate_records=sil)
            M, R = b.mass, 6.371e6
            rs = rhs.r_scale_of(M, 3.0 * M / (4.0 * math.pi * R ** 3))
            res = lid.lid_pass(lv, M, R, lt.extent.value, sv.surface_floor(b, lv) if b.surface.p_s is None
                               else b.surface.p_s, b.surface.t_s, 1750.0, rs,
                               rhs.PassOptions(rtol=opt.rtol, eps=opt.eps, r_floor_frac=opt.r_floor_frac,
                                               max_steps=opt.max_steps_solve,
                                               event_min_progress=opt.event_min_progress, fixed_dr=opt.fixed_dr,
                                               event_rewalks=opt.event_rewalks,
                                               event_restarts_step=opt.event_restarts_step,
                                               event_restarts_run=opt.event_restarts_solve),
                               lid_iters=opt.lid_iters, lid_t_tol=opt.lid_t_tol, layer_id=lt.id,
                               curve=(col := sv._column(b, lt, lv, None, sv.surface_start(b, lv)[0], opt)),
                               **sv._lid_wiring(lv, True))
            self.assertIsInstance(res, lid.LidResult, (sil, res))
            self.assertFalse([e for e in res.events if e[0].startswith("onset:")])
            run, _tol = col._run(col.checks[0][1], col.checks[0][2], res.y[1])
            landed[sil] = [e[0] for e in run.events if e[0].startswith("onset:")]
        self.assertTrue(landed[False], "the switch-off lid lands the solidus onset at 1750 K")
        self.assertEqual(landed[True], landed[False])


class GrazeAcrossLid(unittest.TestCase):
    def test_one_monitor_across_the_lid_base(self):
        """Review 2 X-04 (silicate registration §3.1's «name» row, frozen :213/:216): Earth's lid and mantle both read
        one material, so the switched solve keeps one GrazeMonitor across the lid→mantle boundary: the mantle's first
        segment gets the lid's accepted monitor, now reading the segment's T (t_index 3). A planted mantle view with
        name None starts a second one. Before the fix the segment loop always started a new monitor (the lid's own
        never reached it), and this test fails."""
        from solver import lid
        reg = mr.load()
        b = body("earth")
        got = {}
        real_lid, real_seg = lid.lid_pass, sv._segment

        def lid_spy(*a, **k):
            res = real_lid(*a, **k)
            got["lid"] = getattr(res, "monitor", None)
            return res

        def seg_spy(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events=()):
            got.setdefault("seg", monitor)
            return real_seg(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events)
        for planted in (False, True):
            got.clear()
            views = sv._views(b, registry=reg, silicate=True)
            mantle = next(l.id for l in b.layers if l.material == "silicate" and l.thermal == "adiabatic")
            if planted:
                views[mantle].name = None
            sv.lid.lid_pass, sv._segment = lid_spy, seg_spy
            try:
                sv.inward(b, views, 6.371e6, context.Options(silicate_records=True))
            finally:
                sv.lid.lid_pass, sv._segment = real_lid, real_seg
            self.assertIsNotNone(got.get("lid"), planted)
            self.assertIsNotNone(got.get("seg"), planted)
            if planted:
                self.assertIsNot(got["seg"], got["lid"])
            else:
                self.assertIs(got["seg"], got["lid"])
                self.assertEqual(got["seg"].t_index, 3)


class SwitchScan(unittest.TestCase):
    def test_registry_for_parses_no_record_with_the_switch_off(self):
        """Review 2 SP-S-05: registry_for, run on every _solve, decides which files are record names with the switch
        off without a YAML parse of each record; the file scan agrees with a full parse on every shipped record.
        Before the fix it parsed all nine records per call, and this test fails (the parse count)."""
        from solver import yamlio
        calls = []
        real = yamlio.parse

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)
        yamlio.parse = spy
        try:
            for name in ("earth", "mars"):
                sv.registry_for(body(name), context.Options())
        finally:
            yamlio.parse = real
        self.assertEqual(calls, [])
        files = [f for f in mr.MATERIALS_DIR.glob("*.yaml") if f.name not in mr.NOT_RECORDS]
        self.assertTrue(any(sv._file_requires_switch(f) for f in files))
        for f in files:
            doc = real(f.read_text(encoding="utf-8"))
            self.assertEqual(sv._file_requires_switch(f), doc.get("requires_switch") == "silicate_records", f.name)
class ScopedLoad(unittest.TestCase):
    def test_a_solve_loads_only_the_records_it_names(self):
        """Review 2 SP-M-06: registry_for loads the records the body can read (its layers' record ids, with the switch
        on the routes' records and the basal record, and what they name: an assemblage record's hand-over), not every
        record; so a STOP in a record the body never reads does not refuse it. Before the fix load() took no scope
        and registry_for returned all shipped records for an fe_prem body, and this test fails."""
        reg = sv.registry_for(body("earth"), context.Options())
        self.assertNotIsInstance(reg, result.Refusal)
        self.assertEqual(set(reg.records), {"fe_prem"})
        on = sv.registry_for(body("earth"), context.Options(silicate_records=True))
        hid = on.records["silicate_slb_default_bse"]["assemblage"]["handover"]
        self.assertTrue({"fe_prem", "silicate_slb_default_bse", hid} <= set(on.records))
        self.assertNotIn("h2o", on.records)
        with tempfile.TemporaryDirectory() as d:
            copy_shipped(d)
            (Path(d) / "zz_broken.yaml").write_text("id: zz_broken\nkind: nonsense\n", encoding="utf-8")
            self.assertIsInstance(mr.load(Path(d)), mr.LoadStop)                 # the full load stops on it
            got = mr.load(Path(d), only={"fe_prem"})                            # a solve naming fe_prem does not
            self.assertNotIsInstance(got, mr.LoadStop)
            self.assertEqual(set(got.records), {"fe_prem"})

    def test_a_scoped_load_holds_the_full_loads_records(self):
        """Review 2 n3 (r2 214f37c0): «the same records, fewer of them», measured. For every id a scoped load holds, its
        record and its table equal the full load's, with the switch off and on."""
        full = mr.load()
        self.assertIsInstance(full, mr.Registry)
        for opts in (context.Options(), context.Options(silicate_records=True)):
            reg = sv.registry_for(body("earth"), opts)
            self.assertLess(len(reg.records), len(full.records))
            for rid in reg.records:
                with self.subTest(rid=rid, switch=opts.silicate_records):
                    self.assertEqual(reg.records[rid], full.records[rid])
                    self.assertEqual(reg.tables.get(rid), full.tables.get(rid))
            self.assertEqual(set(reg.tables), set(full.tables) & set(reg.records))


class LidEvents(unittest.TestCase):
    def test_switched_lid_lands_the_onset_as_switched_off(self):
        """Review 2 S-C-02, moved by the lid registration (§2): on Earth at a hot T_pot (1750 K, where T_ad crosses the
        peridotite solidus above the lid's base) the switched lid's reference column lands the same onset events as the
        switch-off solve's. The lid pass runs through solve's own wiring (_lid_wiring) and column, with the solve's
        options. The lid itself watches its own T and lands no onset."""
        import math
        from solver import lid, rhs
        reg = mr.load()
        b = body("earth")
        b = dataclasses.replace(b, surface=dataclasses.replace(b.surface, t_pot=1750.0))
        lt = b.layers[-1]
        self.assertEqual(lt.thermal, "conductive")
        landed = {}
        for sil in (False, True):
            views = sv._views(b, registry=reg, silicate=sil)
            lv = views[lt.id]
            if sil:
                self.assertIsInstance(lv, (ma.AssemblageView, read_view.ReadView))
            opt = context.Options(silicate_records=sil)
            M, R = b.mass, 6.371e6
            rs = rhs.r_scale_of(M, 3.0 * M / (4.0 * math.pi * R ** 3))
            res = lid.lid_pass(lv, M, R, lt.extent.value, sv.surface_floor(b, lv) if b.surface.p_s is None
                               else b.surface.p_s, b.surface.t_s, 1750.0, rs,
                               rhs.PassOptions(rtol=opt.rtol, eps=opt.eps, r_floor_frac=opt.r_floor_frac,
                                               max_steps=opt.max_steps_solve,
                                               event_min_progress=opt.event_min_progress, fixed_dr=opt.fixed_dr,
                                               event_rewalks=opt.event_rewalks,
                                               event_restarts_step=opt.event_restarts_step,
                                               event_restarts_run=opt.event_restarts_solve),
                               lid_iters=opt.lid_iters, lid_t_tol=opt.lid_t_tol, layer_id=lt.id,
                               curve=(col := sv._column(b, lt, lv, None, sv.surface_start(b, lv)[0], opt)),
                               **sv._lid_wiring(lv, True))
            self.assertIsInstance(res, lid.LidResult, (sil, res))
            self.assertFalse([e for e in res.events if e[0].startswith("onset:")])
            run, _tol = col._run(col.checks[0][1], col.checks[0][2], res.y[1])
            landed[sil] = [e[0] for e in run.events if e[0].startswith("onset:")]
        self.assertTrue(landed[False], "the switch-off lid lands the solidus onset at 1750 K")
        self.assertEqual(landed[True], landed[False])


class GrazeAcrossLid(unittest.TestCase):
    def test_one_monitor_across_the_lid_base(self):
        """Review 2 X-04 (silicate registration §3.1's «name» row, frozen :213/:216): Earth's lid and mantle both read
        one material, so the switched solve keeps one GrazeMonitor across the lid→mantle boundary: the mantle's first
        segment gets the lid's accepted monitor, now reading the segment's T (t_index 3). A planted mantle view with
        name None starts a second one. Before the fix the segment loop always started a new monitor (the lid's own
        never reached it), and this test fails."""
        from solver import lid
        reg = mr.load()
        b = body("earth")
        got = {}
        real_lid, real_seg = lid.lid_pass, sv._segment

        def lid_spy(*a, **k):
            res = real_lid(*a, **k)
            got["lid"] = getattr(res, "monitor", None)
            return res

        def seg_spy(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events=()):
            got.setdefault("seg", monitor)
            return real_seg(view, mass, m0, y0, end, r_scale, opt, monitor, extra_events)
        for planted in (False, True):
            got.clear()
            views = sv._views(b, registry=reg, silicate=True)
            mantle = next(l.id for l in b.layers if l.material == "silicate" and l.thermal == "adiabatic")
            if planted:
                views[mantle].name = None
            sv.lid.lid_pass, sv._segment = lid_spy, seg_spy
            try:
                sv.inward(b, views, 6.371e6, context.Options(silicate_records=True))
            finally:
                sv.lid.lid_pass, sv._segment = real_lid, real_seg
            self.assertIsNotNone(got.get("lid"), planted)
            self.assertIsNotNone(got.get("seg"), planted)
            if planted:
                self.assertIsNot(got["seg"], got["lid"])
            else:
                self.assertIs(got["seg"], got["lid"])
                self.assertEqual(got["seg"].t_index, 3)


class SwitchScan(unittest.TestCase):
    def test_registry_for_parses_no_record_with_the_switch_off(self):
        """Review 2 SP-S-05: registry_for, run on every _solve, decides which files are record names with the switch
        off without a YAML parse of each record; the file scan agrees with a full parse on every shipped record.
        Before the fix it parsed all nine records per call, and this test fails (the parse count)."""
        from solver import yamlio
        calls = []
        real = yamlio.parse

        def spy(*a, **k):
            calls.append(1)
            return real(*a, **k)
        yamlio.parse = spy
        try:
            for name in ("earth", "mars"):
                sv.registry_for(body(name), context.Options())
        finally:
            yamlio.parse = real
        self.assertEqual(calls, [])
        files = [f for f in mr.MATERIALS_DIR.glob("*.yaml") if f.name not in mr.NOT_RECORDS]
        self.assertTrue(any(sv._file_requires_switch(f) for f in files))
        for f in files:
            doc = real(f.read_text(encoding="utf-8"))
            self.assertEqual(sv._file_requires_switch(f), doc.get("requires_switch") == "silicate_records", f.name)


class SurfaceFloor(unittest.TestCase):
    def test_record_top_view_takes_the_legacy_floor(self):
        """A body whose top layer is a record view (no p_floor attribute) takes the legacy material's floor by name, and
        a view that has one keeps it (the N2 ocean probe raised AttributeError before)."""
        from types import SimpleNamespace
        body_ = SimpleNamespace(layers=[SimpleNamespace(material="h2o")])
        want = getattr(lm.interior.MATERIALS.get("h2o"), "p_floor", 0.0) or 0.0
        self.assertEqual(sv.surface_floor(body_, SimpleNamespace()), want)
        self.assertEqual(sv.surface_floor(body_, SimpleNamespace(p_floor=123.0)), 123.0)
        self.assertEqual(sv.surface_floor(SimpleNamespace(layers=[SimpleNamespace(material="none")]),
                                          SimpleNamespace()), 0.0)


if __name__ == "__main__":
    unittest.main()
