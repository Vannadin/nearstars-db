# 2-39 시험 — SeaFreeze 상의 1차 미분(ρ, S, α, K_T)을 BSpline 으로 읽는 길이 G 의 차분과 맞는지, 옛 splev 길의 오차·가드 노트·패키지 모양
"""registration-2-39.frozen.md §4: acceptance 1 (every output against differences, every record phase, every knot span's
ends and middle in both directions, at the states `at` serves), 2 (the old path's error at the mapped points, gone after), 3 (G and c_P bit-identical,
printed as a zero diff: r2 B2), 5 (the guard's plants in T and in P, and its control), 6 (the package-shape test)."""
import platform
import unittest

import numpy as np

from solver import material_library as ml

PHASES = ml.RECORD_SUBMODELS + ml.TEST_ONLY_SUBMODELS
#: r2 B1's cross-machine control: SF_OLD_PATH=1 puts mlbspline's own splev evaluation back under every first derivative.
#: On a machine whose splev is right (the PC) every test here still passes; on the Mac acceptance 1 and 2 go red.
OLD_PATH = __import__("os").environ.get("SF_OLD_PATH") == "1"
HT, HP = 1e-3, 1e-2          # K, MPa: the central differences' steps
BOUND = 1e-7                  # relative to the quantity's scale on the grid (S and α cross zero inside some boxes)
MAC = platform.system() == "Darwin" and platform.machine() == "arm64"


def g_old(sub, p, t, der):
    """G or a derivative by mlbspline's own path (FITPACK splev), on the grid p × t."""
    from mlbspline.eval import evalMultivarSpline
    return np.asarray(evalMultivarSpline(ml._spline(sub), [np.asarray(p, float), np.asarray(t, float)], list(der), True),
                      dtype=float)


def _old_g_derivs(sub, p_mpa, t, ders):
    return {d: g_old(sub, np.atleast_1d(p_mpa), np.atleast_1d(t), d) for d in ders}


if OLD_PATH:
    ml.g_derivs = _old_g_derivs


def grids(sub):
    """(P rows, T columns) for each direction: every knot span's ends and middle along one axis, on the middle row of every
    knot span of the other; the ends taken 30 steps inside their span (α's stencil is ten steps wide)."""
    (ap, at_), _c = ml._axes(sub)

    def pts(axis, h):
        u = np.unique(axis[0][axis[1]:len(axis[0]) - axis[1]])
        mid = 0.5 * (u[:-1] + u[1:])
        ends = np.concatenate([u[:-1] + 30 * h, u[1:] - 30 * h])      # each span's ends, the stencil inside the span: across a
        #   knot G's highest derivative steps, and a difference there measures the step, not the path
        both = np.unique(np.concatenate([ends[ends <= np.repeat(mid, 2)[:len(ends)] * 0 + ends], mid]))
        return np.clip(both, u[0] + 30 * h, u[-1] - 30 * h), mid
    (p_all, p_mid), (t_all, t_mid) = pts(ap, HP), pts(at_, HT)
    return ((p_mid, t_all), (p_all, t_mid))


def rich(f, hp, ht):
    """f's derivative along (hp, ht) by Richardson's extrapolation of two central differences: truncation O(h⁴). Inside
    the boxes some splines run through steep unphysical states (water2 at 5–50 GPa below its melting: α 37–78 /K), where a
    plain central difference converges only as h² (4.6e-4 at 1e-3 K, 4.6e-6 at 1e-4 K, measured)."""
    c = lambda k: (f(k * hp, k * ht) - f(-k * hp, -k * ht)) / (2 * k * (hp or ht))      # noqa: E731
    return (4 * c(0.5) - c(1.0)) / 3


def new(sub, p, t):
    rho, s, alpha, kt = ml._first_derivs(sub, p, t)
    return {"rho": rho, "s": s, "alpha": alpha, "kt": kt}


def served(sub, p, t, kt):
    """The states the engine serves: inside the phase's box (seafreeze.phaselines.phase_range, `at`'s gate) with K_T > 0.
    Outside it some splines run through unphysical states (water2 near 0.1 MPa above 800 K: K_T 0.1 MPa, or negative),
    where a difference converges only as h² from far away; those are not read."""
    from seafreeze.phaselines import phase_range
    rng = phase_range(sub)
    inside = ((rng.P[0] <= p) & (p <= rng.P[1]))[:, None] & ((rng.T[0] <= t) & (t <= rng.T[1]))[None, :]
    return inside & (kt > 0)


#: the masked count per phase on the grids, measured (r2 H1 on 1983393e): a bounded exemption; any change is red
MASKED = {"water2": 13066, "VII_X_French": 12}


def physical(q):
    """ρ > 0, K_T > 0 and |α| ≤ 1e-2 /K: water2's spline also runs, inside its box, through states with α of 37–78 /K
    (5–50 GPa below its melting, never read: the engine reads water2 as a liquid only), where ρ changes by e⁷⁸ per K and
    no difference of fixed step is a measure. Their count is printed."""
    return (q["rho"] > 0) & (q["kt"] > 0) & (np.abs(q["alpha"]) <= 1e-2)


def off(got, want, mask):
    if not mask.any():
        return 0.0
    return float(np.nanmax(np.abs(got - want)[mask]) / np.nanmax(np.abs(want)[mask]))


class EveryOutput(unittest.TestCase):
    """Acceptance 1: ρ = 1/(∂G/∂P), S = −∂G/∂T by central differences of G; α = −∂ln ρ/∂T and 1/K_T = ∂ln ρ/∂P by central
    differences of the new ρ; c_P = T·∂S/∂T by a central difference of the new S. Each difference is Richardson's (two
    central differences, truncation O(h⁴)); round-off ε|G|/h stays below 1e-10 of the scale."""

    def test_every_output_against_differences(self):
        worst = {}
        for sub in PHASES:
            for p, t in grids(sub):
                q = new(sub, p, t)
                g = lambda dp, dt: g_old(sub, p + dp, t + dt, (0, 0))      # noqa: E731
                r = lambda dp, dt: np.log(new(sub, p + dp, t + dt)["rho"])    # noqa: E731
                st = lambda dp, dt: new(sub, p, t + dt)["s"]                  # noqa: E731
                rho_fd = 1e6 / rich(g, HP, 0)
                s_fd = -rich(g, 0, HT)
                a_fd = -rich(r, 0, 10 * HT)     # α ~ 1e-4 /K: at 1e-3 K the read's round-off in ln ρ (~1e-14 after
                #   cancellation in the coefficients) is 1e-7 of α; at 1e-2 K it is 1e-8 and the truncation stays O(h⁴)
                b_fd = rich(r, HP, 0)       # 1/K_T [1/MPa]: K_T = ρ/(∂ρ/∂P) in its well-conditioned form (at water1's cold
                #   high-P corner K_T reaches 2e6 MPa and ∂ρ/∂P → 0)
                c_fd = t[None, :] * rich(st, 0, HT)
                cp = g_old(sub, p, t, (0, 2)) * -t[None, :]
                box = served(sub, p, t, q["kt"])
                mask = box & physical(q)
                worst[(sub, "n")] = worst.get((sub, "n"), 0) + int(mask.sum())
                worst[(sub, "out")] = worst.get((sub, "out"), 0) + int((box & ~mask).sum())
                for k, got, want in (("rho", q["rho"], rho_fd), ("s", q["s"], s_fd), ("alpha", q["alpha"], a_fd),
                                     ("1/kt", 1.0 / q["kt"], b_fd), ("c_p", cp, c_fd)):
                    e = off(got, want, mask)
                    worst[(sub, k)] = max(worst.get((sub, k), 0.0), e)
                    self.assertLessEqual(e, BOUND, (sub, k, e))
        for sub in PHASES:
            self.assertEqual(worst[(sub, "out")], MASKED.get(sub, 0), (sub, "states out of the physical mask"))
        print("\n  [2-39 a1] worst relative to scale: " + ", ".join(f"{s}.{k} {e:.1e}" if k not in ("n", "out") else f"{s} {e} states {k}" for (s, k), e in sorted(worst.items())))


class MaskPlants(unittest.TestCase):
    """r2 H1's plants on the mask: a sign flip of ρ in served states changes the masked count (red); an error planted in
    a state inside the mask is still caught."""

    def counts(self, flip=None, bend=None):
        out = 0
        for p, t in grids("III"):
            q = new("III", p, t)
            if flip:
                q["rho"] = np.where(np.arange(q["rho"].size).reshape(q["rho"].shape) % 7 == 0, -q["rho"], q["rho"])
            out += int((served("III", p, t, q["kt"]) & ~physical(q)).sum())
        return out

    def test_sign_flip_changes_the_count(self):
        self.assertEqual(self.counts(), MASKED.get("III", 0))
        self.assertNotEqual(self.counts(flip=True), MASKED.get("III", 0))

    def test_an_error_inside_the_mask_is_caught(self):
        p, t = grids("III")[0]
        q = new("III", p, t)
        mask = served("III", p, t, q["kt"]) & physical(q)
        self.assertTrue(mask.any())
        k = np.flatnonzero(mask)[0]
        bent = q["s"].copy()
        bent.flat[k] *= 1 + 1e-6                     # one state inside the mask, off by 1e-6 of itself
        self.assertGreater(off(bent, q["s"], mask), 0.0)
        self.assertGreater(off(bent, q["s"], mask) / (abs(q["s"].flat[k]) / np.abs(q["s"][mask]).max()), 0.5e-6)


class SolveNote(unittest.TestCase):
    """2-39 §3 (r2 H2): the guard's note reaches a solve's notes, once, when a layer's record holds a phase the guard
    names; a body with no SeaFreeze phase carries none."""

    def test_ocean_body_note_once_and_dry_control(self):
        from solver import material_registry as mr
        from solver import solve as sv
        from solver.tests.test_surface_default import R, wet
        from solver import from_v1
        got = sv._views(wet(0.3, 280.0), R, registry=mr.load())
        views = got[0] if isinstance(got, tuple) else got
        notes = sv.library_derivative_notes(wet(0.3, 280.0), views)
        flagged = sorted(s for s in ml.RECORD_SUBMODELS if ml.derivative_note(s))
        if flagged:
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0].kind, "library_derivative_path")
            self.assertEqual(list(notes[0].fields["phases"]), flagged)
        else:
            self.assertEqual(notes, [])
        body, _ = from_v1.load_v1("engine/bodies/earth.yaml")
        dry = sv._views(body, registry=mr.load())
        self.assertEqual(sv.library_derivative_notes(body, dry[0] if isinstance(dry, tuple) else dry), [])
        print(f"\n  [2-39 note] {platform.system()} {platform.machine()}: {[n.text for n in notes]}")

    def test_planted_guard_reaches_the_note(self):
        from solver import material_registry as mr
        from solver import solve as sv
        from solver.tests.test_surface_default import R, wet
        keep = ml.derivative_note
        ml.derivative_note = lambda sub: ml.SPLEV_NOTE if sub == "Ih" else None
        ml.splev_check.cache_clear()                    # plants clear the guard's memo before and after (a6 entry)
        try:
            got = sv._views(wet(0.3, 280.0), R, registry=mr.load())
            notes = sv.library_derivative_notes(wet(0.3, 280.0), got[0] if isinstance(got, tuple) else got)
            self.assertEqual([list(n.fields["phases"]) for n in notes], [["Ih"]])
        finally:
            ml.derivative_note = keep
            ml.splev_check.cache_clear()


class OldPathOnThisMachine(unittest.TestCase):
    """Acceptance 2 (and r2 B1's control on the PC): the old path's α at the mapped points. On the Mac it is off by the
    mapped amounts and the new path is not; elsewhere both agree."""
    MAPPED = (("VI", 700.0, 240.0, -7.23e-4), ("VI", 700.0, 240.5, -1.04e-3), ("V", 400.0, 241.0, -1.39e-4))

    def test_mapped_points(self):
        from lbftd import evalGibbs
        for sub, p, t, mapped in self.MAPPED:
            pt = np.empty((1,), dtype=object)
            pt[0] = (p, t)
            old = float(np.ravel(evalGibbs.evalSolutionGibbsScatter(ml._spline(sub), pt, "alpha").alpha)[0])
            a = float(np.ravel(new(sub, np.array([p]), np.array([t]))["alpha"])[0])
            fd = float(-(np.log(new(sub, np.array([p]), np.array([t + HT]))["rho"]) -
                         np.log(new(sub, np.array([p]), np.array([t - HT]))["rho"]))[0, 0] / (2 * HT))
            self.assertLessEqual(abs(a / fd - 1), BOUND, (sub, p, t))
            print(f"\n  [2-39 a2] {sub} {p:g} MPa {t:g} K: old α {old / a - 1:+.3e}, new {a / fd - 1:+.1e} against ∂lnρ/∂T")
            if MAC:
                self.assertLess(abs(old / a - 1 - mapped), 0.05 * abs(mapped), (sub, p, t, old / a - 1))
            else:
                self.assertLessEqual(abs(old / a - 1), BOUND, (sub, p, t))


class SameBits(unittest.TestCase):
    """Acceptance 3 (r2 B2): G and c_P from `at` against lbftd's own evaluation, the difference printed (zero)."""

    def test_g_and_cp_unchanged(self):
        from lbftd import evalGibbs
        diffs = []
        for sub in ml.RECORD_SUBMODELS:
            (p, t), _ = grids(sub)
            for pm, tk in zip(p[::3], t[::7]):
                pt = np.empty((1,), dtype=object)
                p_pa = float(pm) * 1e6
                pt[0] = (p_pa / 1e6, float(tk))                    # the MPa value `at` passes on
                o = evalGibbs.evalSolutionGibbsScatter(ml._spline(sub), pt, "G", "Cp")
                try:
                    got = ml.SeaFreezePhase(sub).at(p_pa, float(tk))
                except ml.LibraryOutOfRange:
                    continue
                diffs += [got["g"] - float(np.ravel(o.G)[0]), got["c_p"] - float(np.ravel(o.Cp)[0])]
        print(f"\n  [2-39 a3] G and c_P against lbftd: {len(diffs) // 2} states, max |diff| {max(map(abs, diffs)):g}")
        self.assertEqual(max(map(abs, diffs)), 0.0)


class Guard(unittest.TestCase):
    """Acceptance 5: the guard names a planted disagreement in T and in P; BSpline against itself gives none."""

    def plant(self, axis):
        import mlbspline.eval as me
        keep = me.evalMultivarSpline

        def bent(spd, x, der, allow):
            y = np.asarray(keep(spd, x, der, allow), dtype=float)
            if der == ([0, 1] if axis == "T" else [1, 0]):
                y = y.copy()
                y[:, :max(1, y.shape[1] // 4)] *= 1 + 1e-6
            return y
        me.evalMultivarSpline = bent
        ml.splev_check.cache_clear()
        try:
            return ml.splev_check("III"), ml.derivative_note("III")
        finally:
            me.evalMultivarSpline = keep
            ml.splev_check.cache_clear()

    def test_plant_in_t(self):
        bad, note = self.plant("T")
        self.assertTrue(bad and {b[0] for b in bad} == {"T"})
        self.assertEqual(note, ml.SPLEV_NOTE)

    def test_plant_in_p(self):
        bad, note = self.plant("P")
        self.assertTrue(bad and {b[0] for b in bad} == {"P"})
        self.assertEqual(note, ml.SPLEV_NOTE)

    def test_control_bspline_against_itself(self):
        import mlbspline.eval as me
        keep = me.evalMultivarSpline
        me.evalMultivarSpline = lambda spd, x, der, allow: ml.bspline_derivs(
            next(s for s in PHASES if ml._spline(s) is spd), x[0], x[1], [tuple(der)])[tuple(der)]
        ml.splev_check.cache_clear()
        try:
            self.assertEqual(ml.splev_check("VI"), ())
            self.assertIsNone(ml.derivative_note("VI"))
        finally:
            me.evalMultivarSpline = keep
            ml.splev_check.cache_clear()

    def test_this_machine(self):
        notes = {s: len(ml.splev_check(s)) for s in PHASES}
        print(f"\n  [2-39 guard] disagreements per phase on {platform.system()} {platform.machine()}: {notes}")


class PackageShape(unittest.TestCase):
    """Acceptance 6: a loader dict missing a named key fails by that name."""

    def test_missing_key_named(self):
        for k in ml.SPLINE_KEYS:
            keep = ml._spline("II")
            cut = {kk: v for kk, v in keep.items() if kk != k}
            ml._spline.cache_clear()
            real = ml._spline
            ml._spline = lambda sub, c=cut: c
            try:
                with self.assertRaisesRegex(KeyError, repr(k)):
                    ml._axes("II")
            finally:
                ml._spline = real


if __name__ == "__main__":
    unittest.main()
