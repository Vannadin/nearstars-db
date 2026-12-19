# 덮개가 고체를 벗어나는 곳에서 끝나는지 — 2-38 (선택 D): 이분 끝, 위가 이미 고체 아님, 모두 고체면 오늘과 같음, 상태 없는 뷰는 이름 붙은 멈춤
"""2-38 registration (option D, notes 1–3) on toy views: each test names the wrong implementation it catches.

Run from the worktree root:  python -m unittest solver.tests.test_lid_solid_end
"""
import unittest

from solver import lid, rhs, material_view as mv, served_state as ss
from solver import stepper as st

M_E, R_E = 5.972e24, 6.371e6
T_S, T_POT, D = 293.0, 1600.0, 135e3
RS = rhs.r_scale_of(M_E, 5514.0)


class Toy:
    """ρ = ρ0 (1 − α (T − 1600)), dT/dP = k. served_state: `solid` below T_m, else `kind` (T_m None: always solid)."""

    def __init__(self, t_m=None, kind="liquid", rho0=3300.0, alpha=3e-5, k=1e-8):
        self.t_m, self.kind, self.rho0, self.alpha, self.k = t_m, kind, rho0, alpha, k
        self.state_reads = []

    def state(self, p, t, guess):
        return (self.rho0 * (1.0 - self.alpha * (t - 1600.0)), self.k)

    def served_state(self, p, t):
        self.state_reads.append((p, t))
        return "solid" if self.t_m is None or t < self.t_m else self.kind


class StepToy(Toy):
    """Toy with ρ ×0.9 at and above T_m: a density step at the state change, the right-hand side jump that made an
    event-located probe chatter (2b607e54; 55 H1)."""

    def state(self, p, t, guess):
        rho, k = Toy.state(self, p, t, guess)
        return (rho * 0.9 if self.t_m is not None and t >= self.t_m else rho, k)


class NoState(Toy):
    served_state = None


def _lid(view, **kw):
    return lid.lid_pass(view, M_E, R_E, D, 0.0, T_S, T_POT, RS, **kw)


class SolidEnd(unittest.TestCase):

    def test_all_solid_is_todays_result(self):
        """Catches a rule that touches an all-solid lid (acceptance 2, 1b)."""
        got = _lid(Toy())
        self.assertIsInstance(got, lid.LidResult)
        self.assertIsNone(got.ended)
        self.assertAlmostEqual(got.y[0], R_E - D, delta=1e-6 * RS)

    def test_the_lid_ends_at_the_crossing(self):
        """Catches an end at a node instead of the bisected crossing, or T = T_loc (not T_ad) handed below."""
        got = _lid(Toy(t_m=900.0))
        self.assertIsInstance(got, lid.LidResult, repr(got)[:300])
        e = got.ended
        self.assertIsNotNone(e)
        r = got.y[0]
        self.assertTrue(R_E - D < r < R_E)
        self.assertAlmostEqual(got.a / r + got.b, 900.0, delta=1e-6 * 900.0)    # T_loc at the end = T_m
        self.assertAlmostEqual(e["t_melt"], got.a / r + got.b, places=9)
        self.assertEqual(got.y[2], got.y[3])                                      # T = T_ad below
        self.assertAlmostEqual(e["delta_t"], e["t_ad"] - e["t_melt"], places=9)
        self.assertAlmostEqual(e["solid_depth_m"], R_E - r, places=6)
        self.assertEqual(e["declared_depth_m"], D)
        self.assertEqual(got.path[-1][1][0], r)
        v = Toy(t_m=900.0)                                                         # B1: nodes above the base solid
        for m_i, y_i, _f in got.path[:-1]:
            self.assertEqual(v.served_state(y_i[1], got.a / y_i[0] + got.b), "solid")

    def test_a_density_step_at_the_crossing_is_located(self):
        """Catches a probe that locates an event inside the step across the jump (71c23178's: Stop chatter,
        EVENT_REWALKS); the bisection runs to mass end points and lands within event_tol·r_scale of T_m."""
        got = _lid(StepToy(t_m=900.0))
        self.assertIsInstance(got, lid.LidResult, repr(got)[:300])
        self.assertIsNotNone(got.ended)
        r = got.y[0]
        self.assertTrue(R_E - D < r < R_E)
        self.assertAlmostEqual(got.a / r + got.b, 900.0, delta=1e-6 * 900.0)
        self.assertEqual(got.ended["state"], "solid")

    def test_mixed_and_fluid_end_the_lid(self):
        """Catches a rule that only stops on `liquid` (mixed is not solid: stated as the rule)."""
        for kind in ("mixed", "fluid"):
            with self.subTest(kind):
                got = _lid(Toy(t_m=900.0, kind=kind))
                self.assertIsNotNone(got.ended)

    def test_non_solid_at_the_top_drops_the_lid(self):
        """Catches a refusal or a one-node lid that is not dropped (55 H 2)."""
        got = _lid(Toy(t_m=200.0))
        self.assertIsInstance(got, lid.LidResult, repr(got)[:300])
        self.assertEqual(got.ended["solid_depth_m"], 0.0)
        self.assertEqual(got.y[0], R_E)
        self.assertEqual(got.m, M_E)
        self.assertEqual(got.y[3], got.y[2])

    def test_a_view_without_state_is_named(self):
        """Catches a skipped rule on a view that cannot answer (note 1)."""
        got = _lid(NoState())
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, "lid_view_has_no_state")

    def test_a_view_shaped_class_outside_the_roots_is_named(self):
        """55 B1 on note 4: a view-shaped class with `state` and no served_state attribute at all (as light_read's GridRead
        and _Delegating) gets the named Stop, not a skipped rule."""
        class Shaped:
            material_id = "shaped"

            def state(self, p, t, guess):
                return (3300.0, 1e-8)
        self.assertFalse(hasattr(Shaped(), "served_state"))
        got = _lid(Shaped())
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, "lid_view_has_no_state")

    def test_control_rule_off_reads_through(self):
        """Negative control: with _solid_end mocked away the lid runs to its declared base through the non-solid part."""
        from unittest import mock
        with mock.patch.object(lid, "_solid_end", lambda *a, **k: None):
            got = _lid(Toy(t_m=900.0))
        self.assertIsNone(got.ended)
        self.assertAlmostEqual(got.y[0], R_E - D, delta=1e-6 * RS)


class PlantedSubclass(unittest.TestCase):

    def test_a_subclass_without_override_is_named(self):
        """8b: a RecordView subclass that does not override served_state gets the named Stop, not a field lookup."""
        class Planted(mv.RecordView):
            def __init__(self):
                self.material_id, self.record = "planted", {"phases": [{"id": "x", "state": "solid"}]}
        got = Planted().served_state(1e5, 300.0)
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, ss.NO_STATE)

    def test_a_legacy_kind_missing_from_the_file_is_named(self):
        class L:
            material_id = "not_a_kind"
        got = ss.legacy(L())
        self.assertIsInstance(got, st.Stop)
        self.assertEqual(got.kind, ss.NO_STATE)

    def test_the_legacy_table_is_owned_by_the_view(self):
        """Catches a module-level cache of legacy_states.yaml (phase1-design §A6; the c38 PC block's test_a6_state red):
        each view loads its own table once; the module keeps none."""
        class L:
            material_id = "silicate"
        a, b = L(), L()
        self.assertEqual((ss.legacy(a), ss.legacy(b)), ("solid", "solid"))
        self.assertIsNot(a.__dict__["_legacy_states"], b.__dict__["_legacy_states"])
        a.__dict__["_legacy_states"] = {"silicate": {"state": "mixed"}}     # a second call reads the view's own table
        self.assertEqual(ss.legacy(a), "mixed")
        self.assertFalse([k for k, v in vars(ss).items() if not k.startswith("__") and isinstance(v, (dict, list, set))])

    def test_single_phase_records(self):
        class V:
            material_id = "v"
        self.assertEqual(ss.single(V(), {"phases": [{"id": "a", "state": "mixed"}]}), "mixed")
        self.assertEqual(ss.single(V(), {"phases": [{"id": "a", "state": "solid"}, {"id": "b", "state": "solid"}]}).kind,
                         ss.NO_STATE)
        self.assertEqual(ss.single(V(), None).kind, ss.NO_STATE)


if __name__ == "__main__":
    unittest.main()
