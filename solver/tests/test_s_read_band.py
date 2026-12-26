# s 읽기 전환 띠 시험 — 얼어붙은 스텐실 전환을 한 T 행에 걸쳐 C¹ 로 섞기, 갇힌 띠의 표시와 받아들인 걸음의 이름 붙은 거절 (s-read 사후 노트 3)
"""s-read post-freeze note 3 (artifacts rewrite/s2-loop-entropy/reg-s-read.frozen.md, note 3 blob 7cb634f6) with note 4's
flags: the frozen-stencil switch blended over one T row (§2.2), its C¹ claim on w (§2.3), the precheck (§2.3's cost
line), the islands (68 n3), 68's planted switch (§6), and the trapping band's refusal on an accepted pass (§2.4).

    solver/.venv/bin/python -m unittest solver.tests.test_s_read_band
"""
import inspect
import math
import textwrap
import unittest
from unittest import mock

from scipy.integrate import solve_ivp

from solver import band_walk, context, legacy_materials as lm, material_assemblage as ma, solve as sv
from solver.tests.test_p1fix_b2 import _earth
from solver.tests.test_s_read import _view

#: note 3 §1's contours where the band starts, as note 4's flags place them (the cell middle in P; k is the first T cell
#: whose s path holds no frozen node, so cell k − 1 is flagged and the band is cell k), and whether the band traps:
#: bse at 10.56 / 12.22 GPa with both reads positive; one trapping band per record near 24 GPa, where the two reads
#: have opposite signs (§1).
#: Found by property since the slow-test job (registration §1 item 1): the columns are the P-grid cells at note 3 §1's
#: contours (the grid did not move at ea5e1e74), the k on each is the first band start the read's own flags give on it, and
#: the trapping point is each record's one trapping band start between 20 and 30 GPa. On the tables before ea5e1e74
#: (928a8344) `_points()` returns the old pins (bse 113/18, 116/18, 130/24; dmm 130/25; khan 130/26); on ea5e1e74's
#: tables bse 113/7, 116/7, 130/24; dmm 130/25; khan 132/16 (artifacts slow-triage/job1/select_band.out).
SAME_SIGN_P = {"silicate_slb_default_bse": (10.56e9, 12.22e9)}
TRAP_WINDOW = (20.0e9, 30.0e9)
RECORDS = ("silicate_slb_default_bse", "silicate_slb_earth_dmm_wh2005", "silicate_slb_mars_khan2022")
_POINTS = []


def _band_starts(v, off, ia):
    """[(k, trap)] of every band start on column ia, in T order — cell k − 1 a frozen stencil, cells k and k + 1 free,
    w 0 / ½ / 1 at T_k, the middle and T_k+1 — with whether its two reads have opposite signs there."""
    p = _at(v, ia)
    out = []
    for k in range(1, len(v.ts) - 2):                 # every row: a band's frozen cell k − 1 can sit above _t_frozen_max
        d = v.ts[k + 1] - v.ts[k]
        if v._s_path(p, v.ts[k] - d / 2, p, ia, k - 1) is not None:
            continue
        if v._s_path(p, v.ts[k] + d / 2, p, ia, k) is None or v._s_path(p, v.ts[k + 1] + d / 2, p, ia, k + 1) is None:
            continue
        if (v._band_w(p, v.ts[k], p, ia, k), v._band_w(p, v.ts[k] + d / 2, p, ia, k), v._band_w(p, v.ts[k + 1], p, ia, k)) \
                != (0.0, 0.5, 1.0):
            continue
        t = v.ts[k] + d / 2
        sv_ = v.s_path(p, t)
        out.append((k, off.state(p, t)[1] * (-(sv_.dx / p) / sv_.dt) < 0.0))
    return out


def _points():
    """POINTS by property (see above), built once per process."""
    if not _POINTS:
        got = []
        for rid in RECORDS:
            v, off = _view(rid), _view(rid, s_read=False)
            col = lambda pc: min(range(len(v.ps) - 1), key=lambda i: abs(_at(v, i) - pc))
            for pc in SAME_SIGN_P.get(rid, ()):
                ia = col(pc)
                k, trap = _band_starts(v, off, ia)[0]         # the contour's first band start
                assert not trap, (rid, ia, k)                 # a same-sign contour that traps is a finding
                got.append((rid, ia, k, False))
            traps = [(ia, k) for ia in range(len(v.ps) - 1) if TRAP_WINDOW[0] <= _at(v, ia) <= TRAP_WINDOW[1]
                     for k, trap in _band_starts(v, off, ia) if trap]
            assert len(traps) == 1, (rid, traps)              # one trapping band per record (§1); else a finding
            got.append((rid, *traps[0], True))
        _POINTS.append(tuple(got))
    return _POINTS[0]


def _at(v, ia):
    return math.sqrt(v.ps[ia] * v.ps[ia + 1])


def _dtdp(v, p, t):
    return v.state(p, t)[1]


class BandOnRecord(unittest.TestCase):
    """§2.2–§2.3 on the three records at §1's contours."""

    @classmethod
    def setUpClass(cls):
        cls.views = {}
        for rid, *_ in _points():
            if rid not in cls.views:
                cls.views[rid] = _view(rid)

    def test_the_band_sits_where_the_flags_say(self):
        for rid, ia, k, _trap in _points():
            v, = (self.views[rid],)
            p = _at(v, ia)
            d = v.ts[k + 1] - v.ts[k]
            with self.subTest(rid=rid, ia=ia, k=k):
                self.assertIsNone(v._s_path(p, v.ts[k] - d / 2, p, ia, k - 1))          # cell k − 1: frozen stencil
                self.assertIsNotNone(v._s_path(p, v.ts[k] + d / 2, p, ia, k))           # cell k: free
                self.assertIsNotNone(v._s_path(p, v.ts[k + 1] + d / 2, p, ia, k + 1))   # cell k + 1: free
                self.assertEqual(v._band_w(p, v.ts[k], p, ia, k), 0.0)
                self.assertEqual(v._band_w(p, v.ts[k] + d / 2, p, ia, k), 0.5)
                self.assertEqual(v._band_w(p, v.ts[k + 1], p, ia, k), 1.0)
                self.assertEqual(v._band_w(p, v.ts[k + 1], p, ia, k + 1), 1.0)     # cell k + 1 sees no flag below

    def test_w_is_c1_at_both_nodes(self):
        """§2.3 (r2 B2): w and its T-slope agree across both band nodes; S′ = 0 at each end. The slope is taken one-
        sided at h = 1e-6·Δ, where a smoothstep's own slope is 6h/Δ² — so the bound is 1e-5/Δ, not a fixed 1e-12."""
        for rid, ia, k, _trap in _points():
            v = self.views[rid]
            p = _at(v, ia)
            d = v.ts[k + 1] - v.ts[k]
            h = 1e-6 * d
            with self.subTest(rid=rid, ia=ia, k=k):
                self.assertLess(v._band_w(p, v.ts[k] + h, p, ia, k) / h, 1e-5 / d)
                self.assertLess((1.0 - v._band_w(p, v.ts[k + 1] - h, p, ia, k)) / h, 1e-5 / d)

    def test_the_switch_adds_no_step_at_either_node(self):
        """§6 «across a band node on the record», as §2.3 states the claim: the blend adds no step. At T_k the field is
        today's read on both sides (cell k − 1 frozen, w = 0 in cell k), at T_k+1 the s read on both sides (w = 1 in
        cells k and k + 1), bit for bit. Those reads' own T-node steps inside (c′) windows are §8's class, not the
        switch's (on the 24.2 GPa contours the s read steps 5e-4 to 6e-4 relative at T_k+1). Today's read's own continuity
        at T_k is test_todays_read_is_continuous_at_the_band_node (split out, slow-test job)."""
        for rid, ia, k, _trap in _points():
            on, off = self.views[rid], _view(rid, s_read=False)
            p = _at(on, ia)
            eps = 1e-9 * (on.ts[k + 1] - on.ts[k])
            with self.subTest(rid=rid, ia=ia, k=k):
                lo, hi = (_dtdp(on, p, on.ts[k] + e) for e in (-eps, eps))
                self.assertEqual((lo, hi), tuple(_dtdp(off, p, on.ts[k] + e) for e in (-eps, eps)))
                for e in (-eps, eps):
                    t = on.ts[k + 1] + e
                    sv_ = on.s_path(p, t)
                    self.assertEqual(_dtdp(on, p, t), -(sv_.dx / p) / sv_.dt)

    def test_todays_read_is_continuous_at_the_band_node(self):
        """s-read note 3 (7cb634f6), «More tests»: «Across a band node on the record … dT/dP is continuous to 1e-9
        relative (C⁰ of the field …)». Today's read (s off) at T_k ± 1e-9·Δ: |lo − hi| / |lo| < 1e-9. Split out of
        test_the_switch_adds_no_step_at_either_node by the slow-test job (directing 12-08): the switch's own claim stays
        there; this one is today's read's, the 11-15 F4 class, and is held red at bse 116/7 and khan 132/16 by its own
        exact_lines row. Each node over the bound prints one [FAIL] line with its value to 3 significant digits, so a third
        node or any change in the third digit, larger or smaller, is a new red (an improvement too needs the row
        re-registered, by design; r2 n2 on note 6), and a machine's last bits are not: the full values 1.2557e-9 (bse)
        and 1.5866e-9 (khan) sit 5.7e-4 and 1.0e-3 (relative) from their rounding edges, against ~1e-7 for a 1-ulp change
        in lo or hi (r2 n1 on note 6)."""
        over = []
        for rid, ia, k, _trap in _points():
            off = _view(rid, s_read=False)               # today's read itself (r2 n3 on note 6), not the s view's equal
            p = _at(off, ia)
            eps = 1e-9 * (off.ts[k + 1] - off.ts[k])
            lo, hi = (_dtdp(off, p, off.ts[k] + e) for e in (-eps, eps))
            rel = abs(lo - hi) / abs(lo)
            if not rel < 1e-9:
                # 3 significant digits: a machine's last bits do not change the line; a third-digit change either way does
                print(f"  [FAIL] today's read steps at the band node: {rid} ia {ia} k {k} · |Δ|/|dT/dP| {rel:.3g} ≥ 1e-9")
                over.append((rid, ia, k, rel))
        self.assertEqual(over, [])

    def test_band_read_is_the_blend_with_its_note_and_mark(self):
        """§2.2's values at the band's middle (w = 0.5), BAND_NOTE on every band read, and a BandTrap mark exactly
        where the two reads have opposite signs (§2.4)."""
        for rid, ia, k, trap in _points():
            on, off = self.views[rid], _view(rid, s_read=False)
            p = _at(on, ia)
            t = on.ts[k] + (on.ts[k + 1] - on.ts[k]) / 2
            with self.subTest(rid=rid, ia=ia, k=k):
                n0 = dict(on.s_counts)
                got, today = on.state(p, t), off.state(p, t)
                sv_ = on.s_path(p, t)
                ds = -(sv_.dx / p) / sv_.dt
                self.assertAlmostEqual(got[1], 0.5 * today[1] + 0.5 * ds, delta=1e-12 * abs(today[1]) + 1e-24)
                self.assertEqual(got[0], today[0])                      # ρ is today's
                self.assertEqual(on.s_counts["band_reads"] - n0["band_reads"], 1)
                self.assertIn(ma.BAND_NOTE, [n.text for n in got[2] if hasattr(n, "text")])
                marks = [n for n in got[2] if isinstance(n, ma.BandTrap)]
                self.assertEqual(bool(marks), trap)
                self.assertEqual(today[1] * ds < 0.0, trap)
                if trap:
                    self.assertLess(marks[0].dtdp_today * marks[0].dtdp_s, 0.0)
                    self.assertEqual(marks[0].w, 0.5)

    def test_sign_mutant_marks_a_same_sign_band(self):
        """Mutant (§2.4): the sign test dropped, so every band read is marked; bse at 10.56 GPa (same sign) goes red."""
        src = textwrap.dedent(inspect.getsource(ma.AssemblageView._with_s))
        self.assertEqual(src.count("if got[1] * dtdp_s < 0.0:"), 1)
        ns = dict(vars(ma))
        exec(src.replace("if got[1] * dtdp_s < 0.0:", "if True:"), ns)
        rid, ia, k, trap = _points()[0]
        self.assertFalse(trap)
        v = _view(rid)
        p = _at(v, ia)
        t = v.ts[k] + (v.ts[k + 1] - v.ts[k]) / 2
        self.assertFalse(any(isinstance(n, ma.BandTrap) for n in v.state(p, t)[2]))
        with mock.patch.object(ma.AssemblageView, "_with_s", ns["_with_s"]):
            self.assertTrue(any(isinstance(n, ma.BandTrap) for n in v.state(p, t)[2]))

    def test_precheck_reads_no_flag_above_the_frozen_rows(self):
        """§2.3's cost line: at T_ib − 2 above the table's highest frozen T no flag is read (counted), and the answer is
        the s read bit for bit. Mutant: flags always read (the precheck's bound at +∞); the count shows it."""
        rid, ia = "silicate_slb_default_bse", 130
        v = _view(rid)
        p = _at(v, ia)
        ib = next(i for i in range(2, len(v.ts) - 2) if v.ts[i - 2] > v._t_frozen_max)
        t = v.ts[ib] + 10.0
        n0 = v.s_counts["flag_reads"]
        got = v.state(p, t)
        sv_ = v.s_path(p, t)
        self.assertEqual(v.s_counts["flag_reads"], n0)
        self.assertEqual(got[1], -(sv_.dx / p) / sv_.dt)
        with mock.patch.object(v, "_t_frozen_max", math.inf):
            again = v.state(p, t)
        self.assertGreater(v.s_counts["flag_reads"], n0)
        self.assertEqual(again[1], got[1])

    def test_island_one_row(self):
        """68 n3: a planted one-row island, a free cell between two flagged ones: w ≤ 0.25 at its middle (S(½)²),
        today's read in the flagged cells, and w C¹ at both of its nodes (0 with zero slope)."""
        rid, ia, k, _trap = _points()[2]
        v = _view(rid)
        p = _at(v, ia)
        real = v._s_path

        def planted(p_, t_, pr_, ia_, ib_, force=None):
            return None if ib_ != k else real(p_, t_, pr_, ia_, ib_, force)

        d = v.ts[k + 1] - v.ts[k]
        h = 1e-6 * d
        with mock.patch.object(v, "_s_path", planted), mock.patch.object(v, "_t_frozen_max", math.inf):
            self.assertEqual(v._band_w(p, v.ts[k] + d / 2, p, ia, k), 0.25)
            for tn, sgn in ((v.ts[k], 1.0), (v.ts[k + 1], -1.0)):
                self.assertEqual(v._band_w(p, tn, p, ia, k), 0.0)
                self.assertLess(v._band_w(p, tn + sgn * h, p, ia, k) / h, 1e-5 / d)


class _Layer:
    def __init__(self, lid):
        self.id = lid
        self.thermal = "adiabatic"


class _Body:
    def __init__(self, *ids):
        self.layers = tuple(_Layer(i) for i in ids)


class _Acc:
    def __init__(self, profiles):
        self.profiles = profiles
        self.starts, self.lids = [], {}  # no layer here starts on its own adiabat (bulk water D2) or lies under a lid


def _path(p, t, dp=4e7):
    """Two accepted nodes at one T, dp on each side of p (note 7 reads the path between its nodes)."""
    return [(0.0, (0.0, q, t, t), None) for q in (p - dp, p + dp)]


class BasalAndQuietCheck(unittest.TestCase):
    """r2 B1 on e2386b42: a basal layer's dT/dP is the overlying read's, so its band reads carry BAND_NOTE and the
    BandTrap mark too (attributed to the basal record), and _band_trap checks a basal layer whose overlying view reads
    s. 68 B2 on e2386b42: _band_trap's re-reads leave the views' s_counts, cut_counts, marks and notes as they were."""

    def _basal(self, rid):
        over = _view(rid)
        rec = {"id": "basal_test", "kind": "assemblage", "phases": [{"id": "basal"}]}
        return over, ma.BasalView(rec, 4000.0, over, 1600.0)

    def test_basal_forwards_the_band_note_by_type(self):
        """X3 (r2 on the a8e37d1b suite): BasalView forwards a band read's note by its class (BandReadNote), so a plain
        DeclaredNote carrying the same text is not forwarded, and the forwarded note keeps the class."""
        rid, ia, k, _trap = _points()[0]
        over, b = self._basal(rid)
        p = _at(over, ia)
        t = over.ts[k] + (over.ts[k + 1] - over.ts[k]) / 2
        got = b.state(p, t)
        fwd = [n for n in got[2] if isinstance(n, ma.BandReadNote)]
        self.assertTrue(fwd)
        self.assertEqual({(n.material_id, n.text) for n in fwd}, {("basal_test", ma.BAND_NOTE)})
        real = type(over).state

        def plain(view, p_, t_, guess_rho=None):
            g = real(view, p_, t_, guess_rho)
            notes = tuple(mv_ if not isinstance(mv_, ma.BandReadNote) else
                          ma.mv.DeclaredNote(mv_.material_id, mv_.phase, mv_.text) for mv_ in g[2])
            return g[0], g[1], notes
        over2, b2 = self._basal(rid)
        with mock.patch.object(type(over2), "state", plain):
            got2 = b2.state(p, t)
        self.assertFalse([n for n in got2[2] if isinstance(n, ma.mv.DeclaredNote) and n.material_id == "basal_test"
                          and n.text == ma.BAND_NOTE])

    def test_basal_trapping_is_noted_and_same_sign_is_not(self):
        for rid, ia, k, trap in (_points()[2], _points()[0]):
            over, b = self._basal(rid)
            p = _at(over, ia)
            t = over.ts[k] + (over.ts[k + 1] - over.ts[k]) / 2
            got = b.state(p, t)
            with self.subTest(rid=rid, trap=trap):
                self.assertTrue(b.s_read)
                self.assertIn(ma.BAND_NOTE, [n.text for n in got[2] if isinstance(n, ma.mv.DeclaredNote)])
                marks = [n for n in got[2] if isinstance(n, ma.BandTrap)]
                self.assertEqual(bool(marks), trap)
                check = lambda: sv._band_trap(_Body("basal"), {"basal": b}, _Acc({"basal": _path(p, t)}))
                ev, notes = check()
                self.assertIsNone(ev)                              # 80 MPa of it carries T by far less than a row
                self.assertEqual([(n.kind, n.fields["layer"], n.fields["material"]) for n in notes],
                                 [("band_departure", "basal", "basal_test")] if trap else [])
                if trap:
                    self.assertEqual(marks[0].material_id, "basal_test")
                    with mock.patch.object(band_walk, "band_row", lambda *_: 1e-6):       # above the limit it refuses
                        ev, notes = check()
                    self.assertEqual((ev["layer_id"], ev["material_id"], notes), ("basal", "basal_test", ()))
        _over, b = self._basal("silicate_slb_default_bse")
        b.overlying.s_read = False
        self.assertFalse(b.s_read)

    def _state(self, v):
        marks = getattr(v, "_marks", {})
        return ({k: (set(x) if isinstance(x, set) else x) for k, x in marks.items()},
                dict(getattr(v, "s_counts", {})), dict(getattr(v, "cut_counts", {})), list(v.notes))

    def test_the_scan_leaves_no_trace(self):
        rid, ia, k, _trap = _points()[2]
        over, b = self._basal(rid)
        p = _at(over, ia)
        mid = over.ts[k] + (over.ts[k + 1] - over.ts[k]) / 2
        for ts in (mid - 200.0, mid):                           # a path with no trap, and one into a trapping band
            over.state(p, 2500.0)                                 # some prior read: its notes stand on the view
            for view, layer in ((over, "mantle"), (b, "basal")):
                before = [self._state(x) for x in (over, b)]
                sv._band_trap(_Body(layer), {layer: view}, _Acc({layer: _path(p, ts)}))
                self.assertTrue(over.s_read)
                with self.subTest(ts=ts, layer=layer):
                    self.assertEqual([self._state(x) for x in (over, b)], before)

    def test_without_the_restore_is_red(self):
        """Mutant: _band_trap without _quiet_views; the trap-free path's re-reads move the counts."""
        import contextlib
        rid, ia, k, _trap = _points()[2]
        over = _view(rid)
        p = _at(over, ia)
        before = self._state(over)
        with mock.patch.object(sv, "_quiet_views", lambda v: contextlib.nullcontext()):
            sv._band_trap(_Body("mantle"), {"mantle": over}, _Acc({"mantle": _path(p, over.ts[k] - 175.0)}))
        self.assertNotEqual(self._state(over), before)


class PlantedSwitch(unittest.TestCase):
    """§6, 68's planted test: two constant fields of opposite sign across a switch node, f_today = +a below and
    f_s = −b above. Unblended (§3.2 as frozen) the walk chatters on the node; blended over one row with note 3's w it
    passes with normal steps. Mutant: w a step function (w = 1 above the node): red."""

    A, B, TN, D = 5e-9, 7e-9, 1000.0, 50.0          # K/Pa, K/Pa, the node, one T row
    P0, P1 = 10e9, 30e9

    N = 50000                                              # N: the unblended walk's calls must reach it (blended: 356)

    class _Cap(Exception):
        pass

    def _walk(self, w):
        """RHS calls of one walk, cut at N (a chattering walk never ends on its own: millions of calls, note 3 §1)."""
        calls = [0]

        def f(_p, y):
            calls[0] += 1
            if calls[0] >= self.N:
                raise self._Cap
            return [(1.0 - w(y[0])) * self.A + w(y[0]) * (-self.B)]

        try:
            got = solve_ivp(f, (self.P0, self.P1), [self.TN - 20.0], rtol=1e-10, atol=1e-8)
        except self._Cap:
            return calls[0], False
        return calls[0], got.success

    def test_blended_walk_has_normal_steps(self):
        n_band, ok = self._walk(lambda t: 0.0 if t <= self.TN else ma._smoothstep((t - self.TN) / self.D))
        n_step, _ok = self._walk(lambda t: 0.0 if t <= self.TN else 1.0)     # mutant: w a step function
        self.assertTrue(ok)
        self.assertGreaterEqual(n_step, self.N, "the unblended switch no longer chatters: the plant is not testing")
        self.assertLess(n_band, self.N / 100)


def table_route():
    """The record route with every silicate view on its record's table, as before the records named a read."""
    real = sv._assemblage_view
    return mock.patch.object(sv, "_assemblage_view", lambda *a, **kw: real(*a, **{**kw, "table_only": True}))


class CrossingsOnRealPaths(unittest.TestCase):
    """Note 7 on the records: single passes that cross each of the three zones of the default table, and what the note says.
    On the record's table: the zones are the table read's own (s_read); the shipped ReadView has none."""

    @staticmethod
    def one(mass, radius, t_pot, **kw):
        from solver.tests import test_solver_lithosphere as tl
        with table_route():
            got = tl.one_pass(tl.ColdTop.rock(293.0, mass_earth=mass, potential_temperature=t_pot), radius,
                              context.Options(sensitivity_dt=0.0, silicate_records=True, **kw))
        assert isinstance(got[2], sv.PassOut), got[2]
        return got

    @staticmethod
    def uncovered(b, vs, out, notes):
        """The marked reads on the accepted adiabats, every 1 MPa, that lie in no noted zone and not within a sample of one."""
        said = [(n.fields["layer"], z["p_from"], z["p_to"]) for n in notes for z in n.fields["zones"]]
        paths = [(l.id, out.profiles[l.id]) for l in b.layers if l.thermal != "conductive" and l.id in out.profiles] + \
            [(k, d["base"].path) for k, d in out.lids.items()]
        left = []
        for layer, path in paths:
            if not getattr(vs[layer], "s_read", False):
                continue
            with sv._quiet_views(vs[layer]):
                for (_a, x, _b), (_c, y, _d) in zip(path, path[1:]):
                    for j in range(max(1, int((y[1] - x[1]) / 1e6))):
                        u = j / max(1, int((y[1] - x[1]) / 1e6))
                        p, t = x[1] + u * (y[1] - x[1]), x[2] + u * (y[2] - x[2])
                        if t < band_walk.hottest(vs[layer]) and band_walk.mark(vs[layer], p, t) is not None and \
                                not any(i == layer and lo <= p <= hi for i, lo, hi in said):
                            left.append((layer, p, t))
        return left

    def test_each_zone_is_noted_with_its_size(self):
        for mass, radius, t_pot, at, size in ((0.0015, 8.62e5, 1200.0, 0.905e9, (0.03, 0.06)),
                                              (0.107, 3.5e6, 1240.0, 16.53e9, (0.6, 1.0)),
                                              (0.2, 4.3e6, 1195.0, 24.1e9, (15.0, 25.5))):
            b, vs, out = self.one(mass, radius, t_pot)
            with self.subTest(at=at):
                ev, notes = sv._band_trap(b, vs, out)
                self.assertIsNone(ev)
                z = [z for n in notes for z in n.fields["zones"] if z["p_from"] < at < z["p_to"]]
                self.assertEqual(len(z), 1, notes)
                self.assertTrue(size[0] < z[0]["departure_k"] < size[1], z)
                self.assertEqual(z[0]["departure_k"], max(z[0]["off_today_k"], z[0]["off_entropy_k"]))
                self.assertEqual({n.fields["limit_k"] for n in notes}, {50.0})
                self.assertEqual({n.fields["body_departure_k"] for n in notes},
                                 {sum(z["departure_k"] for n in notes for z in n.fields["zones"])})
                self.assertEqual(self.uncovered(b, vs, out, notes), [])

    def test_plant_a_missing_note_is_seen(self):
        b, vs, out = self.one(0.0015, 8.62e5, 1200.0)
        with mock.patch.object(band_walk, "mark", lambda *_: None):
            ev, notes = sv._band_trap(b, vs, out)
        self.assertEqual((ev, notes), (None, ()))
        self.assertTrue(self.uncovered(b, vs, out, notes))

    def test_the_size_does_not_depend_on_the_nodes(self):
        got = []
        for rtol in (1e-10, 1e-8):
            _ev, notes = sv._band_trap(*self.one(0.107, 3.5e6, 1240.0, rtol=rtol))
            got.append([(n.fields["layer"], z["p_from"], z["p_to"], round(z["departure_k"], 2)) for n in notes
                        for z in n.fields["zones"]])
        self.assertTrue(got[0])
        self.assertEqual(*got)

    def test_a_hot_mantle_is_never_read(self):
        b, vs, out = self.one(0.107, 3.5e6, 1600.0)
        with mock.patch.object(band_walk, "mark", side_effect=AssertionError("read")):
            self.assertEqual(sv._band_trap(b, vs, out), (None, ()))

    def test_a_walk_that_leaves_the_data_refuses(self):
        b, vs, out = self.one(0.0015, 8.62e5, 1200.0)
        for stop in (dict(side_effect=ma.TableStop("planted")), dict(return_value=ma.st.Stop("refused", "planted"))):
            with self.subTest(stop=stop), mock.patch.object(type(vs["lithosphere"]), "s_path", **stop):
                ev, notes = sv._band_trap(b, vs, out)
                self.assertEqual((ev["departure_k"], notes), (math.inf, ()))
                self.assertTrue(9.0e8 < ev["p"] < 9.08e8, ev)              # the evidence is the zone's own mark

    def test_a_table_that_stops_at_a_sample_is_no_mark(self):
        b, vs, _out = self.one(0.0015, 8.62e5, 1200.0)
        with mock.patch.object(type(vs["lithosphere"]), "state", side_effect=ma.TableStop("planted")):
            self.assertIsNone(band_walk.mark(vs["lithosphere"], 9.05e8, 1207.7))


class TrapOnTheAcceptedPass(unittest.TestCase):
    """§2.4 on a real solve (Earth, the old materials, 7 s): the view only marks; _solve refuses an accepted pass
    whose T_ad reads cross trapping zones by more than one T row in all (note 7), and notes a smaller crossing. The
    marks are planted on LegacyView.state, which the check reads through the same `s_read` gate. Trial passes see the same marks and keep going, so the closure still reaches its root."""

    def _solve(self, mark_if, sign=True):
        real = lm.LegacyView.state

        def state(view, p, t, guess_rho=None):
            got = real(view, p, t, guess_rho)
            if isinstance(got, tuple) and mark_if(t):
                n = ma.BandTrap(view.material_id, p, t, 0.5, 1e-9, -1e-9) if sign else \
                    ma.mv.DeclaredNote(view.material_id, ma.PHASE_ID, ma.BAND_NOTE)
                return got[0], got[1], tuple(got[2]) + (n,)
            return got

        class S:                                         # the planted s read: dT/dP = −1e-9 K/Pa everywhere
            dt = 1.0

            def __init__(self, p):
                self.dx = 1e-9 * p

        plant = lambda name, value: mock.patch.object(lm.LegacyView, name, value, create=True)
        with plant("s_read", True), plant("ps", (1.0,)), \
                plant("ts", [50.0 * i for i in range(4, 200)]), plant("_t_frozen_max", math.inf), \
                plant("s_path", lambda view, p, t: S(p)), mock.patch.object(lm.LegacyView, "state", state):
            return sv.solve(_earth(), context.Options(sensitivity_dt=0.0))[0]

    def test_trapping_band_on_t_ad_refuses_by_name(self):
        out = self._solve(lambda t: t > 1650.0)
        self.assertEqual(getattr(out, "id", None), "solve.frozen_band_trapped", out)
        ev = out.evidence
        self.assertEqual(ev["pass_kind"], "accepted")
        self.assertGreater(ev["t"], 1650.0)
        self.assertLess(ev["dtdp_today"] * ev["dtdp_s"], 0.0)
        self.assertIn(ev["layer_id"], ("lithosphere", "mantle"))
        self.assertGreater(ev["departure_k"], ev["limit_k"])
        self.assertEqual(ev["limit_k"], 50.0)

    def test_same_sign_band_answers(self):
        out = self._solve(lambda t: t > 1650.0, sign=False)
        self.assertEqual(type(out).__name__, "Answer", out)

    def test_lid_local_t_marks_answer_and_mutant_is_noted(self):
        """68 B1: the conductive lid's local-T reads (Earth's lid runs from 293 K) are never checked; T_ad starts at
        1600 K. Mutant: the check also walks the lid's own nodes, at their local T; the planted lid gets a note. (Since the
        automatic lid, the check reads a lid's T_ad on its column, so the mutant puts the lid's own nodes back too.)"""
        noted = lambda a: [n.fields["layer"] for n in a.notes if n.kind == "band_departure"]
        out = self._solve(lambda t: t < 1000.0)
        self.assertEqual(type(out).__name__, "Answer", out)
        self.assertEqual(noted(out), [])
        src = textwrap.dedent(inspect.getsource(sv._band_trap))
        old = "[(y[1], y[2]) for _m, y, _k in path]"
        self.assertEqual(src.count(old), 1)
        mut = src.replace(old, "[(y[1], y[3]) for _m, y, _k in path]")      # the lid's local T where it differs
        skip = ' for l in body.layers if l.thermal != "conductive"]'
        self.assertEqual(mut.count(skip), 1)
        mut = mut.replace(skip, " for l in body.layers]")
        ns = dict(vars(sv))
        exec(mut, ns)
        with mock.patch.object(sv, "_band_trap", ns["_band_trap"]):
            out = self._solve(lambda t: t < 1000.0)
        self.assertIn("lithosphere", noted(out))                     # a few GPa of it: less than a row, so a note

    def test_no_marks_answers(self):
        self.assertEqual(type(self._solve(lambda t: False)).__name__, "Answer")


if __name__ == "__main__":
    unittest.main()
