# 리뷰 수정 A3 시험 — 전도 덮개 경로: 덮개 안 사건·스침이 통과 기록에 닿는지, 덮개의 걸음 상한, N_acc 는 받아들인 통과만, 덮개만 있는 천체 거절
"""Post-phase-1 review fix batch A3 (rewrite/p1review/fix-plan.md; phase-1 design note 13 §4): G1-R-02 = G2-R-01,
G1-C-04 = G2-C-06 (closing G2-T-03), G2-C-04, G2-C-05 with LOW G1-C-05. Each test fails on cc1d20f0.

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_p1fix_a3
"""
import dataclasses
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from solver import body as bd, context, crust_x0, events, from_v1, lid, member as mb, result, solve as sv

OPT = context.Options(sensitivity_dt=0.0)


def _crustless(name):
    """crust step 5: engine/bodies/<name>.yaml without its crust keys — the fixture for tests whose subject is not the
    shipped crust (their subject and tolerances are unchanged)."""
    return crust_x0.load_file_without_crust(f"engine/bodies/{name}.yaml")


def _earth(t_pot=None):
    body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
    if t_pot is not None:
        body = dataclasses.replace(body, surface=dataclasses.replace(body.surface, t_pot=t_pot))
    return body


def _accepted_pass(body):
    """(PassOut, the accepted pass's LidResult) at the body's root."""
    ans, x = sv.solve(body, OPT)
    assert isinstance(ans, result.Answer), getattr(ans, "text", ans)
    got, real = [], lid.lid_pass

    def spy(*a, **k):
        r = real(*a, **k)
        got.append(r)
        return r
    with mock.patch.object(lid, "lid_pass", spy):
        out = sv.inward(body, sv._views_at(body, sv._views(body), x), x, context.Options())
    return out, got[-1]


class LidEventsReachThePass(unittest.TestCase):
    """G1-R-02 = G2-R-01: the lid's landed events reach the pass record. Since the lid registration (§2) the lid watches its
    own T only: Earth at 1800 K crosses the solidus along T_ad above the lid's base, and that onset is the reference
    column's, not the lid's."""

    def test_the_lids_events_come_first_in_the_pass(self):
        body = _earth(1800.0)
        ans, x = sv.solve(body, OPT)
        real, planted = lid.lid_pass, ("seam:planted", 5.0e24, (6.3e6, 1.0e9, 1700.0, 900.0, 0.0, 0.0))
        with mock.patch.object(lid, "lid_pass", lambda *a, **k: dataclasses.replace(real(*a, **k), events=(planted,))):
            out = sv.inward(body, sv._views_at(body, sv._views(body), x), x, context.Options())
        self.assertEqual(out.events[0], "seam:planted")
        self.assertEqual(out.events_at[0][:2], (body.layers[-2].id if sv._crust_lid_pair(body) else body.layers[-1].id,
                                                "seam:planted"))

    def test_t_ads_onset_is_the_columns(self):
        for t_p, crossed in ((1800.0, True), (1600.0, False)):
            body = _earth(t_p)
            out, lr = _accepted_pass(body)
            self.assertFalse(any(e[0].startswith("onset:") for e in lr.events), lr.events)
            lid_l = next(l for l in body.layers if l.role == "lid")
            view = sv._views(body)[lid_l.id]
            col = sv._column(body, lid_l, view, None, 0.0, context.Options())
            res, _tol = col._run(col.checks[0][1], col.checks[0][2], lr.y[1])
            self.assertEqual(any(e[0].startswith("onset:") for e in res.events), crossed, (t_p, res.events))


class LidGraze(unittest.TestCase):
    """G1-R-02, moved by the lid registration (§2): the graze monitor walks the reference column down to the lid's base,
    once, on the accepted pass, and its graze reaches the pass."""

    def test_the_monitor_walks_the_column_to_the_base(self):
        seen, built = [], []

        class Mon:
            mat = None                                                 # names no material: no hand-over (X-04)

            def __init__(self):
                self.best = NS(curve="planted", material="m", p=1.0, g=float(len(built)), m=0.0)
                built.append(self)

            def __call__(self, m, y):
                seen.append((m, y[1], y[2], y[3]))
        body = _earth(1800.0)
        ans, x = sv.solve(body, OPT)
        real, results, own = lid.lid_pass, [], []

        def call(*a, **k):
            own.append(k["monitor"]())
            got = real(*a, **{**k, "monitor": Mon})
            results.append(got)
            return got
        with mock.patch.object(lid, "lid_pass", call), mock.patch.object(lid, "weigh", lambda *a: None):   # a lid that repeats
            sv.inward(body, sv._views_at(body, sv._views(body), x), x, context.Options())
        got = results[-1]
        self.assertIsInstance(got, lid.LidResult, got)
        self.assertTrue(own and all(b.t_index == 3 for b in own))
        self.assertEqual(len(built), 1)                               # one per lid pass, however often it iterates
        self.assertGreater(len(got.trail), 2)
        self.assertIs(got.graze, built[-1].best)
        self.assertTrue(all(a == b for _m, _p, a, b in seen))         # the adiabat, not the lid's own profile
        ps, ms = [q[1] for q in seen], [q[0] for q in seen]
        self.assertEqual(ps, sorted(ps))
        self.assertLessEqual(ps[-1], got.y[1])
        self.assertGreater(ps[-1], 0.9 * got.y[1])
        self.assertTrue(all(got.m <= m <= body.mass * (1 + 1e-12) for m in ms), ms)   # masses of the body, not labels

    def test_inward_takes_the_lids_graze(self):
        body = _earth(1800.0)
        ans, x = sv.solve(body, OPT)
        real = lid.lid_pass
        planted = events.Graze("planted", "m", 1.0e9, 1.0e-6, 1.0)

        def fake(*a, **k):
            return dataclasses.replace(real(*a, **k), graze=planted)
        with mock.patch.object(lid, "lid_pass", fake):
            out = sv.inward(body, sv._views_at(body, sv._views(body), x), x, context.Options())
        self.assertIs(out.graze, planted)


def _mars_with_lid(depth=100.0e3):
    body = _crustless("mars")                                  # crust step 5: the body file declares the crust; this fixture is its crust-free form
    body, _m = mb.member_of(body)
    top = body.layers[-1]
    lid_layer = dataclasses.replace(top, id="lithosphere", role="lid", thermal="conductive",
                                    extent=bd.Extent("depth_from_surface", depth))
    t_s = body.surface.t_s if body.surface.t_s is not None else 210.0
    return dataclasses.replace(body, layers=(*body.layers, lid_layer),
                               surface=dataclasses.replace(body.surface, t_s=t_s))


class LidStepCap(unittest.TestCase):
    """G1-C-04 = G2-C-06 (closes G2-T-03): a table-phase lid (Mars's mantle material) passes the note-12 cap and takes
    more steps than without it."""

    def test_capped_lid_takes_more_steps(self):
        body = _mars_with_lid()
        views = sv._views(body, registry=sv.registry_for(body, context.Options()))   # Mars to the record (item 5): Mars's core is the record fe_alloy_2a with a composition, read on the record path
        x = 0.5 * (body.closure.lo + body.closure.hi)
        real = lid.lid_pass

        def steps(cap_on):
            got = []

            def spy(*a, **k):
                r = real(*a, **k)
                got.append((k.get("h_cap"), r))
                return r
            # the lid's cap is events.step_cap(mat, t_index=3) since note 13a item 4; the band test is held off in
            # both runs, so the step counts differ by the cap alone
            real_cap = events.step_cap
            cap = real_cap if cap_on else (lambda *a, **k: None)
            with mock.patch.object(lid, "lid_pass", spy), mock.patch.object(events, "step_cap", cap), \
                    mock.patch.object(events, "band_check", lambda *a, **k: None):
                sv.inward(body, sv._views_at(body, views, x), x, context.Options())
            cap, r = got[-1]
            self.assertEqual(cap is not None, cap_on)
            self.assertIsInstance(r, lid.LidResult, r)
            return r.counters["accepted"]
        self.assertGreater(steps(True), steps(False))

    def test_cap_and_band_test_read_the_lids_own_t(self):
        body = _mars_with_lid()
        views = sv._views(body, registry=sv.registry_for(body, context.Options()))
        lid_ = next(l for l in body.layers if l.role == "lid")
        with mock.patch.object(events, "step_cap") as cap, mock.patch.object(events, "band_check") as band:
            sv._lid_wiring(views[lid_.id])
        self.assertEqual((cap.call_args.kwargs, band.call_args.kwargs), ({"t_index": 3}, {"t_index": 3}))


class LidOnlyBody(unittest.TestCase):
    """G2-C-04 (note 13 §4): a body whose only layer is a conductive lid is refused by name."""

    def test_refused(self):
        e = _crustless("earth")                                    # crust step 5: the body file declares the crust; this fixture is its crust-free form
        lid_only = dataclasses.replace(e, layers=(e.layers[-1],))
        got, _w = sv.solve(lid_only, OPT)
        self.assertIsInstance(got, result.Refusal)
        self.assertEqual((got.id, got.evidence["rule"]), ("input.cross_field", "lid_only_body"))

    def test_control_earth_answers(self):
        got, _w = sv.solve(_earth(), OPT)
        self.assertIsInstance(got, result.Answer)


class AcceptedPassNAcc(unittest.TestCase):
    """G2-C-05 (with LOW G1-C-05): N_acc counts the accepted lid pass's steps only; the discarded passes' are kept for
    cost under lid_discarded_accepted."""

    def test_n_acc(self):
        body = _earth(1800.0)
        ans, x = sv.solve(body, OPT)
        lids, segs, real_l, real_s = [], [], lid.lid_pass, sv._segment

        def spy_l(*a, **k):
            r = real_l(*a, **k)
            lids.append(r)
            return r

        def spy_s(*a, **k):
            r = real_s(*a, **k)
            segs.append(r)
            return r
        with mock.patch.object(lid, "lid_pass", spy_l), mock.patch.object(sv, "_segment", spy_s), \
                mock.patch.object(lid, "weigh", lambda *a: None):         # a lid that repeats
            out = sv.inward(body, sv._views_at(body, sv._views(body), x), x, context.Options())
        lr = lids[-1]
        self.assertEqual(out.counters["accepted"], lr.counters["accepted"] + lr.curve_accepted
                         + sum(s.counters.accepted for s in segs))      # the reference column's, once (D2 (d))
        self.assertGreater(lr.discarded["accepted"], 0)                # Earth's lid iterates
        self.assertEqual(out.counters["lid_discarded_accepted"], lr.discarded["accepted"])


if __name__ == "__main__":
    unittest.main()
