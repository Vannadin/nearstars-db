# 층 뷰마다 덮개 규칙이 읽는 상태 — 2-38 노트 1 8a: 실제 레코드로 만든 뷰 클래스별 served_state 값
"""2-38 post-freeze note 1, acceptance 8a: each constructed layer-view class answers served_state from its own record
at one node, on real records through the registry (no doubles).

Run from the worktree root:  python -m unittest solver.tests.test_lid_served_state
"""
import dataclasses
import unittest
from unittest import mock

from solver import from_v1, legacy_materials as lm, material_registry as mr, solve as sv
from solver import stepper as st

REG = None


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


def reg():
    global REG
    if REG is None:
        REG = mr.load()
    return REG


def views(path, **kw):
    bd, _ = from_v1.load_v1(path)
    got = sv._views(bd, None, **kw)
    return bd, (got[0] if isinstance(got, tuple) else got)


class EachClass(unittest.TestCase):

    def check(self, v, cls, want, p=1.0e9, t=1500.0):
        self.assertEqual(type(v).__name__, cls)
        self.assertEqual(v.served_state(p, t), want, (cls, getattr(v, "material_id", None)))

    def test_record_view_h2o_reads_the_field(self):
        """RecordView: the field-chosen phase's state (one solid node, one liquid node)."""
        from solver.tests import test_surface_default as T
        bd = T.LidMeetsBoundary.lidded(5.0)
        _, vs = None, sv._views(bd, None, registry=reg())
        vs = vs[0] if isinstance(vs, tuple) else vs
        v = vs["ice"]
        self.assertEqual(type(v).__name__, "RecordView")
        self.assertEqual(v.served_state(1.0e6, 250.0), "solid")      # Ih
        self.assertEqual(v.served_state(30.0e6, 280.0), "liquid")    # water1

    def test_silicate_route_classes(self):
        """ReadView (the shipped read), KView on the record's table (inherits AssemblageView's answer), CrustView (its own
        record: solid), on Earth's silicate route."""
        with table_route():
            _, vs = views("engine/bodies/earth.yaml", registry=reg(), silicate=True)
        self.check(vs["mantle"], "KView", "solid")
        _, vs = views("engine/bodies/earth.yaml", registry=reg(), silicate=True)
        self.check(vs["mantle"], "ReadView", "solid")
        self.check(vs["crust"], "CrustView", "solid")

    def test_basal_view_is_mixed(self):
        _, vs = views("engine/bodies/mars.yaml", registry=reg(), silicate=True)
        self.check(vs["basal"], "BasalView", "mixed")

    def test_assemblage_and_read_views(self):
        """AssemblageView (table_only) and the view the record's own route builds (ReadView where it names a read)."""
        bd, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        layer = next(l for l in bd.layers if l.id == "mantle")
        p_stop = sv._p_stop(bd)
        from solver import material_assemblage as ma
        rid = "silicate_slb_default_bse"
        av = ma.AssemblageView(reg().get(rid), reg().tables[rid], 1600.0, p_stop)
        self.check(av, "AssemblageView", "solid")
        bv = ma.BasalView(reg().get("silicate_basal_const"), 3500.0, av, 1600.0, p_stop)
        self.check(bv, "BasalView", "mixed")

        class SubA(ma.AssemblageView):           # directing 12-19: a subclass is the named error, never inherited
            pass

        class SubB(ma.BasalView):
            pass
        for sub in (SubA(reg().get(rid), reg().tables[rid], 1600.0, p_stop),
                    SubB(reg().get("silicate_basal_const"), 3500.0, av, 1600.0, p_stop)):
            got = sub.served_state(1.0e9, 1500.0)
            self.assertIsInstance(got, st.Stop, type(sub).__name__)
            self.assertEqual(got.kind, "lid_view_has_no_state")
        from solver import read_view as rv
        from solver.from_v1 import thaw
        rv_ = rv.ReadView(object(), p_stop, rid, record=thaw(reg().get(rid)))   # solve.py builds it with record=thaw(got)
        self.check(rv_, "ReadView", "solid")

    def test_legacy_view_sites(self):
        """LegacyView at its solve sites: silicate, silicate_decl, silicate_crust_const solid; silicate_basal_const mixed."""
        _, vs = views("engine/bodies/earth.yaml")
        self.check(vs["mantle"], "LegacyView", "solid")
        self.check(vs["crust"], "LegacyView", "solid")
        _, vs = views("engine/bodies/mars.yaml", registry=reg())
        self.check(vs["mantle"], "LegacyView", "solid")
        self.check(vs["basal"], "LegacyView", "mixed")

    def test_unlisted_legacy_kinds_are_named(self):
        """fe_prem (legacy core) and AlloyMixView (a LegacyView subclass, Mars's registry core) give the named error."""
        _, vs = views("engine/bodies/earth.yaml")
        got = vs["core"].served_state(1.0e11, 4000.0)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, "lid_view_has_no_state")
        _, vs = views("engine/bodies/mars.yaml", registry=reg())
        self.assertEqual(type(vs["core"]).__name__, "AlloyMixView")
        self.assertEqual(vs["core"].served_state(1.0e11, 4000.0).kind, "lid_view_has_no_state")



class Caches(unittest.TestCase):
    """2-38 acceptance 7 (by note 4): the three caches exist on every class, created on first use, one per view."""
    NAMES = ("_band_errors", "_source_engines", "_kjoin_cache")

    def built(self):
        from solver import material_assemblage as ma
        rid = "silicate_slb_default_bse"
        av = ma.AssemblageView(reg().get(rid), reg().tables[rid], 1600.0, 0.0)
        with table_route():                         # the caches are the table views' own; a ReadView has none
            _, vs = views("engine/bodies/earth.yaml", registry=reg(), silicate=True)
            _, vm = views("engine/bodies/mars.yaml", registry=reg(), silicate=True)
        return [av, vs["mantle"], vm["basal"], vs["crust"]]

    def test_each_class_has_its_own_caches(self):
        vs = self.built()
        self.assertEqual([type(v).__name__ for v in vs], ["AssemblageView", "KView", "BasalView", "CrustView"])
        for v in vs:
            for n in self.NAMES:
                c = v._cache(n)
                self.assertIsInstance(c, dict)
                self.assertIs(v._cache(n), c)
        self.assertIsNot(vs[0]._cache("_band_errors"), vs[1]._cache("_band_errors"))

    def test_mutant_without_lazy_creation_fails(self):
        """The mutation that removes the lazy creation (a plain attribute read) gives the AttributeError back."""
        from unittest import mock
        from solver import material_view as mv
        with mock.patch.object(mv.RecordView, "_cache", lambda self, name: getattr(self, name)):
            v = self.built()[0]
            with self.assertRaises(AttributeError):
                v._cache("_band_errors")


if __name__ == "__main__":
    unittest.main()
