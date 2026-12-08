# 광물 집합 읽기 C¹ 항목(5d998d40) 시험 — 실제 기록에서 변 P_b 의 C⁰, 곁 읽기가 남기는 표시·노트 없음, 꺾임 조사 부분집합의 이름 붙은 부류·한도
"""The C¹ read's acceptance in the suite, on the shipped records (a TIP; skipped on the engine branch alone).
- C⁰ at every cut edge (68 ruling 1 (1)): across x_b in ln P by the J₄ test (stage 5c's form, r2 4a60fad7), to 1e-9 of
  the field's size there, in all three fields, every third row, wherever neither side refuses; unresolved at the
  floor is a FINDING; planted jumps of 1e-6 and 1e-8 go red. The blend's C⁰ there rests on the own read equalling the
  same-side side read.
- Side reads leave nothing on the read (ruling 1 (3)): inside the windows a read's notes and counts are its own read's
  (the blend switched off), and a point read cold (fresh view) and warm (after the other points) is the same.
- Slope jumps (68 ruling 4): kinkscan's subset of lines finds no kink outside the named classes or above their bounds;
  the full scan does the same once per landing, outside the suite (landing_kink_scan.py, a PC round task).

Run from the worktree root:  <solver venv>/python -m unittest solver.tests.test_assemblage_c1
"""
import dataclasses
import math
import unittest

from solver import material_assemblage as ma, material_registry as mr, material_view as mv
from solver.from_v1 import thaw
from solver.tests import kinkscan as ks

#: the in-suite kink subset (68 ruling 4, Q4): per record two fixed-T lines that hold T-clip kinks and one fixed-P line
#: (the full scan's line nearest the given GPa) that holds a T-row-line kink, at v4
SUBSET = {"silicate_slb_default_bse": ((1068.5, 1568.5), (0.9606,)),
          "silicate_slb_earth_dmm_wh2005": ((1668.5, 2268.5), (1.4193,)),
          "silicate_slb_mars_khan2022": ((1668.5, 1768.5), (120.3063,))}

RECORDS = ("silicate_slb_default_bse", "silicate_slb_earth_dmm_wh2005", "silicate_slb_mars_khan2022")


def _shipped():
    reg = mr.load()
    return all(reg.get(r) is not None and r in reg.tables for r in RECORDS)


def _view(reg, rid):
    return ma.view(thaw(reg.get(rid)), reg.tables[rid], 1600.0)


#: r2 4a60fad7: the edges where the s read crosses the narrow loops, checked by name. Found by property since the
#: slow-test job (note 4 #1; the ids 34/36/42/43 named other edges after ea5e1e74 and the test stayed green): every cut
#: edge with a row whose phase labels (left | right) are one of the narrow loops' transitions. On 928a8344 they are
#: 33–36 and 42–45, the old four among them; on ea5e1e74's tables 47–50 and 56–59 (artifacts slow-triage/job1/
#: probe_loop_checked-*.out)
LOOP_LABELS = {"silicate_slb_default_bse": (("bg+capv+fp+ppv", "capv+cf+fp+ppv"), ("bg+capv+gt+ri", "bg+capv+fp+gt"))}
#: the mapped-id check (note 4 §3 item 3): the old named four (34, 36, 42, 43) on ea5e1e74's tables, the same rows and
#: P_b; a renumbering shows here as a changed id beside an unchanged feature
MAPPED_EDGES = {"silicate_slb_default_bse": (48, 50, 56, 57)}


def _loop_edges(v, rid):
    """The ids of the cut edges with a row labelled by one of `rid`'s narrow-loop transitions (LOOP_LABELS)."""
    want = set(LOOP_LABELS.get(rid, ()))
    lab = lambda r: ("+".join(sorted(r.get("left") or ())), "+".join(sorted(r.get("right") or ())))   # noqa: E731
    return tuple(sorted(c.id for c in v._cut if c.kind == "edge" and any(lab(r) in want for r in c.rows)))


def _loop_edge(v, t, p_min=100.0e9, sliver=0.1e9):
    """c0's plant site, found by property (slow-test job, registration §1 item 1): the bg→ppv loop on bse is a pair of cut
    edges whose P_b agree within `sliver` at a row they share, above `p_min`; of the pair whose P_b at `t` are both
    defined, the upper edge. On the tables before ea5e1e74 (928a8344) it returns edge 34 (P_b_ext(1650 K) 118.087 GPa,
    its pair 36); on ea5e1e74's tables edge 48, the same edge renumbered (the same rows and P_b; artifacts slow-triage/job1/
    probe_named_edges-*.out)."""
    edges = [c for c in v._cut if c.kind == "edge"]
    found = []
    for a in edges:
        for b in edges:
            if a.id >= b.id:
                continue
            pa_t, pb_t = a.p_b_ext(t, v._reach), b.p_b_ext(t, v._reach)
            if not (pa_t and pb_t and min(pa_t, pb_t) > p_min):
                continue
            shared = {r["t"] for r in a.rows} & {r["t"] for r in b.rows}
            if any(abs(a.p_b_ext(u, v._reach) - b.p_b_ext(u, v._reach)) < sliver for u in shared
                   if a.p_b_ext(u, v._reach) and b.p_b_ext(u, v._reach)):
                found.append(max((a, b), key=lambda c: c.p_b_ext(t, v._reach)))
    assert len(found) == 1, [c.id for c in found]           # one bg→ppv sliver reaching t; more or none is a finding
    return found[0]
#: the J₄ ladder in ln P (start, floor: reads down to ±floor/8; under the s read the loop edges 43 resolve at 7.8e-9) and the round-off floor's multiplier on ε|v| (stage 5c,
#: r2 32cf0efe: J₄'s weights (|8| + |6| + |1|)/3 = 5 over two-read differences, 1.6 ε|v| each: 16)
C0_H0, C0_H_FLOOR, C0_FLOOR_K = 1e-6, 1e-10, 16.0


def _j3(s, h):
    return (8.0 * s(h / 4.0) - 6.0 * s(h / 2.0) + s(h)) / 3.0


def _c0_j4(s, v_abs, tol):
    """The stage 5c C⁰ test (r2 32cf0efe, B1 on ac9af31a, addendum db668a80): J = J₃(h/2) + (J₃(h/2) − J₃(h))/7,
    allowance |J₃(h) − J₃(h/2)|/7 + C0_FLOOR_K·ε·|v|; resolved when allowance ≤ tol/2, then ok when |J| ≤ tol + allowance;
    else h halves from C0_H0 down to C0_H_FLOOR, and still unresolved there is «C⁰ unresolved» (not ok)."""
    h = C0_H0
    while True:
        a, b = _j3(s, h), _j3(s, h / 2.0)
        est, allow = b + (b - a) / 7.0, abs(a - b) / 7.0 + C0_FLOOR_K * 2.220446049250313e-16 * v_abs
        q = {"J": est, "allowance": allow, "tol": tol, "h": h}
        if allow <= tol / 2.0:
            return {**q, "resolved": True, "ok": abs(est) <= tol + allow}
        if h / 2.0 < C0_H_FLOOR * (1.0 - 1e-12):
            return {**q, "resolved": False, "ok": False}
        h /= 2.0


def _edge_c0(v, xb, t, plant=None):
    """Per field, _c0_j4 of s(h) = v(x_b + h) − v(x_b − h) in ln P at T; tol 1e-9 of the field's size there (max of
    |v| at x_b and half a window either side, not a 0 crossing). None when a read refuses (a refusal boundary).
    `plant` (field, rel): a jump of rel × the field's size added above x_b (the plants)."""
    cache = {}

    def read(x):
        if x not in cache:
            g = v._solid(math.exp(x), t)
            if not isinstance(g, tuple):
                raise LookupError
            cache[x] = g
        return cache[x]
    try:
        w = v._width(xb)
        mid, far = read(xb), [read(xb + e * w) for e in (-0.5, 0.5)]
        out = []
        for f in range(3):
            scale = max(abs(mid[f]), abs(far[0][f]), abs(far[1][f]))
            add = (lambda x, f=f, sc=scale: plant[1] * sc if (plant and plant[0] == f and x > xb) else 0.0)
            s = (lambda h, f=f: (read(xb + h)[f] + add(xb + h)) - (read(xb - h)[f] + add(xb - h)))
            out.append(_c0_j4(s, scale, 1e-9 * scale))
        return out
    except LookupError:
        return None


def _noscale(n):
    return dataclasses.replace(n, scale=None) if isinstance(n, mv.BandNote) else n


class C1(unittest.TestCase):
    @unittest.skipUnless(_shipped(), "no shipped assemblage records with their tables")
    def test_continuous_at_every_cut_edge(self):
        """C⁰ in ln P across every cut edge's P_b_ext (every third row, T and T + 17 K), each field, by the J₄ test (r2
        4a60fad7: the stage 5c form): a field whose steps don't resolve its jump to the floor is «C⁰ unresolved», a
        FINDING, never a pass. The narrow-loop edges where the s read crosses the loops (by label, LOOP_LABELS: on the old tables bse 34/36 at 118
        GPa and 42/43 at 23.5–24 GPa, with their sliver partners; two-phase slivers ~1/230 of the blend width, the read C¹
        with a steep slope across them) must be among those checked; their resolved h and allowance are printed. Both reads, s on and off, explicitly
        (r2 n1 on 19178a16: the records' default doesn't leave the other unchecked)."""
        reg = mr.load()
        for rid, s_on in ((r, m) for r in RECORDS for m in (False, True)):
            v = _view(reg, rid)
            v.s_read = s_on
            rid_m = f"{rid} (s read {'on' if s_on else 'off'})"
            n, bad, unres, named = 0, [], [], {}
            loop = _loop_edges(v, rid)
            print(f"{rid_m}: narrow-loop edges by label {loop}")
            self.assertTrue(set(MAPPED_EDGES.get(rid, ())) <= set(loop), (rid_m, loop))
            for c in v._cut:
                if c.kind != "edge":
                    continue
                for r in c.rows[::3]:
                    for t in (r["t"], r["t"] + 17.0):
                        pb = c.p_b_ext(t, v._reach)
                        if pb is None or not v.ps[0] < pb < v.p_dataset:
                            continue
                        xb = math.log(pb)
                        got = _edge_c0(v, xb, t)
                        if got is None:
                            continue                         # a refusal boundary
                        n += 1
                        for f, q in enumerate(got):
                            if not q["resolved"]:
                                unres.append((c.id, pb / 1e9, t, f, q["h"], q["allowance"]))
                            elif not q["ok"]:
                                bad.append((c.id, pb / 1e9, t, f, q["J"], q["tol"] + q["allowance"]))
                        if c.id in loop:
                            named.setdefault(c.id, []).append((t, [(q["h"], q["allowance"]) for q in got]))
            for cid in sorted(named):
                print(f"{rid_m} edge {cid}: (T, [(resolved h, allowance) per field]) {named[cid][:2]}")
            self.assertGreater(n, 100, rid_m)
            self.assertEqual(sorted(named), list(loop), rid_m)
            self.assertEqual(unres[:5], [], f"{rid_m}: C⁰ unresolved at the floor (a FINDING for review)")
            self.assertEqual(bad[:5], [], rid_m)

    @unittest.skipUnless(_shipped(), "no shipped assemblage records with their tables")
    def test_c0_plants_go_red(self):
        """r2 4a60fad7 (a): a jump planted at the bse bg→ppv loop edge's P_b_ext (1650 K; edge 34 on the old tables, found
        by property since the slow-test job, `_loop_edge`) in dT/dP, 1e-6 and 1e-8 of the field's size,
        goes red (resolved, not ok); the same point unplanted passes. The 1e-8 plant shows the floor sits below the band
        the test claims (1e-9 of the field's size). On the s read, explicitly (r2 n1 on 19178a16): the read F13 ships,
        where the loop edges need the deepest resolution."""
        reg = mr.load()
        v = _view(reg, "silicate_slb_default_bse")
        v.s_read = True
        t = 1650.0
        c = _loop_edge(v, t)
        xb = math.log(c.p_b_ext(t, v._reach))
        clean = _edge_c0(v, xb, t)
        self.assertTrue(all(q["ok"] for q in clean), clean)
        for jump in (1e-6, 1e-8):
            with self.subTest(jump=jump):
                got = _edge_c0(v, xb, t, plant=(1, jump))
                self.assertTrue(got[1]["resolved"] and not got[1]["ok"], got[1])

    @unittest.skipUnless(_shipped(), "no shipped assemblage records with their tables")
    def test_side_reads_leave_no_note(self):
        """Inside the windows, a read's notes and counts are its own read's: the same as with the blend switched off
        (side reads on scratch marks, 68 ruling 1 (3)); and a point read cold (fresh view) and warm (after the others)
        is the same, values and notes."""
        reg = mr.load()
        for rid in RECORDS:
            v = _view(reg, rid)
            pts = []
            for c in v._cut:
                if c.kind != "edge":
                    continue
                for r in c.rows[::3]:
                    xb = math.log(r["p_b"])
                    w = v._width(xb)
                    for f in (-0.6, -0.2, 0.2, 0.6):
                        p = math.exp(xb + f * w)
                        if v.ps[0] < p < v.p_dataset:
                            pts.append((p, r["t"] + 11.0))
            self.assertGreater(len(pts), 300, rid)
            on, off = _view(reg, rid), _view(reg, rid)
            off._blend_sides = lambda f, x, t, ib, sides, near, own: own
            keys = [k for k in on.cut_counts if k not in ("corrections", "blend_drops")]
            for p, t in pts:
                a, b = on.state(p, t), off.state(p, t)
                if isinstance(a, tuple) and isinstance(b, tuple):
                    # a term note's scale is its read's own value's denominators, so it follows the blend; the
                    # notes are otherwise the read's own (registration reg-interp-term §4)
                    self.assertEqual([repr(_noscale(n)) for n in a[2]], [repr(_noscale(n)) for n in b[2]], (rid, p, t))
                else:
                    self.assertEqual(type(a), type(b), (rid, p, t))
            self.assertEqual({k: on.cut_counts[k] for k in keys}, {k: off.cut_counts[k] for k in keys}, rid)
            for p, t in pts[:40]:                            # cold against warm
                self.assertEqual(repr(_view(reg, rid).state(p, t)), repr(on.state(p, t)), (rid, p, t))

    @unittest.skipUnless(_shipped(), "no shipped assemblage records with their tables")
    def test_kinks_named_and_bounded_subset(self):
        reg = mr.load()
        named = 0
        # held red since 10-19 (d6060321; its own ruling, scan classes against SUBSET, c8 / 68, is open). Slow-test job
        # post-freeze note 8 (directing 12-08): every record is scanned and its violation count printed first, one keyed
        # line each, for the held C1-KINKS-HELD row; then the same assertions in the same order
        scans = {}
        for rid, (t_lines_at, p_gpa) in SUBSET.items():
            v = _view(reg, rid)
            _ts, ps = ks.full_lines(v)
            p_lines = [min(ps, key=lambda q: abs(q / 1e9 - g)) for g in p_gpa]
            scans[rid] = ks.scan(v, p_lines=t_lines_at, t_lines=p_lines)
            n = len(ks.violations(scans[rid], rid))
            print(f"  {'[FAIL] ' if n else ''}kink subset violations: {rid} {n}")
        for rid, kinks in scans.items():
            self.assertEqual(ks.violations(kinks, rid), [], rid)
            named += len(kinks)
        self.assertGreater(named, 0)                         # the scan sees the named classes it bounds

    def test_landing_scan_is_the_full_scan(self):
        """The full scan runs once per landing outside the suite (solver/tests/landing_kink_scan.py, a phase-1 task of
        the PC round; directing 10-18). Its scan is every full line in both directions with the full bounds, on the
        same view as the subset; the module is not collected by discover."""
        import inspect
        from solver.tests import landing_kink_scan as lk
        src = inspect.getsource(lk.full)
        for part in ("ks.full_lines(v)", "ks.scan(v, p_lines=ts, t_lines=ps)", "full=True", "_view(reg, rid)"):
            self.assertIn(part, src)
        self.assertFalse(lk.__name__.rsplit(".", 1)[1].startswith("test"))

    def test_landing_scan_exit_code(self):
        """The landing task fails only by main()'s exit code (68 B1 on bb274848): with full() stubbed, one violation
        exits 1 and none exits 0, and the JSON is written both times."""
        import json
        import os
        import tempfile
        from unittest import mock
        from solver.tests import landing_kink_scan as lk
        rid = RECORDS[0]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(lk.mr, "load", return_value=None), \
                mock.patch.object(lk, "_shipped", return_value=True):
            for viol, rc in ((["planted"], 1), ([], 0)):
                out = os.path.join(d, f"scan-{rc}.json")
                with mock.patch.object(lk, "full", return_value=([object()], viol)):
                    self.assertEqual(lk.main([out, rid]), rc)
                self.assertEqual(json.load(open(out)), {rid: {"kinks": 1, "violations": [repr(x) for x in viol]}})


class RunEnd(unittest.TestCase):
    """The truth check's run-end rule (item 5d998d40; 68 ruling on the bump): an open run end's node slope s_n is PCHIP's
    end slope capped at 4|s∞|, s∞ = minmod(PCHIP end, the run's gentlest secant); past the end, s∞'s line plus the bump
    (s_n − s∞)·d(1 − d/L)² within L = END_BUMP·h_end. Mutants: L = 0 (a kink at the node), no cap (the bump turns),
    the linear ramp with its offset (bse 2125 K falls past 21.42 GPa)."""

    XS, YS = [0.0, 1.0, 2.0, 3.0], [10.0, 20.0, 21.0, 22.0]       # a steep first segment: s_e 14.5, s∞ 1, s_n 4

    def _d(self, run, x, h):
        return (run.value(x + h) - run.value(x - h)) / (2.0 * h)

    def test_bump_shape(self):
        run = ma._Run(list(self.XS), list(self.YS), [0, 1, 2, 3], 0)
        self.assertEqual((run.se_lo, run.f_lo, run.m_lo), (14.5, 1.0, 4.0))
        x0, L, h = self.XS[0], run.L_lo, 1e-6
        self.assertEqual(L, ma.END_BUMP * 1.0)
        # the node: the same slope s_n from the run's end segment and from the bump
        inner = (run.value(x0 + h) - run.value(x0)) / h
        outer = (run.value(x0) - run.value(x0 - h)) / h
        self.assertAlmostEqual(inner, 4.0, delta=1e-3)
        self.assertAlmostEqual(outer, 4.0, delta=1e-3)
        # at L: C¹, slope s∞ on both sides
        self.assertAlmostEqual((run.value(x0 - L + h) - run.value(x0 - L)) / h, 1.0, delta=1e-3)
        self.assertAlmostEqual((run.value(x0 - L) - run.value(x0 - L - h)) / h, 1.0, delta=1e-3)
        # beyond L: exactly the line of s∞ (no offset)
        for d in (L, 2 * L, 1.0, 7.0):
            self.assertEqual(run.value(x0 - d), self.YS[0] - 1.0 * d)
        # monotone throughout, the cap at its bound included
        xs = [x0 - 2 * L + i * 2 * L / 400 for i in range(401)]
        self.assertTrue(all(run.value(a) <= run.value(b) for a, b in zip(xs, xs[1:])))
        cap = ma._Run([0.0, 1.0, 2.0], [0.0, 4.0, 5.0], [0, 1, 2], 0)       # s_e 5.5 > 4·s∞ = 4: s_n = 4 exactly
        self.assertEqual(cap.m_lo, 4.0)
        xs = [-0.5 + i * 0.5 / 400 for i in range(401)]
        self.assertTrue(all(cap.value(a) <= cap.value(b) for a, b in zip(xs, xs[1:])))

    def test_gap_end_shared_with_the_bridge(self):
        """An end facing a gap takes PCHIP's end slope clipped against the gap's secant, in its end segment and in the
        bridge alike: C¹ at both run ends. The bridge is the linear join plus each end's bump over L = min(¼ h_end, h/2).
        Mutant: the cubic Hermite bridge (its value at the gap's middle is 4.19375, not 4)."""
        a = ma._Run([0.0, 1.0, 2.0, 3.0], [0.0, 0.1, 1.0, 3.0], [0, 1, 2, 3], 0)   # gentlest secant 0.1: Z's s_n 0.4
        b = ma._Run([4.0, 5.0, 6.0], [5.0, 6.0, 7.0], [4, 5, 6], 0)
        s = (b[1][0] - a[1][-1]) / (b[0][0] - a[0][-1])
        a.set_end(True, s)
        b.set_end(False, s)
        self.assertEqual((a.se_hi, s, a.m_hi), (2.55, 2.0, 2.55))      # PCHIP's end slope, inside the clip's 3|s|
        # planted values: the join's middle (both bumps 0 past L = 0.25), and 0.1 into each end's bump
        self.assertAlmostEqual(ma._bridge(3.5, a, b), 4.0, places=12)
        self.assertAlmostEqual(ma._bridge(3.1, a, b), 3.2 + 0.55 * 0.1 * 0.6 ** 2, places=12)
        self.assertAlmostEqual(ma._bridge(3.9, a, b), 4.8 + 1.0 * 0.1 * 0.6 ** 2, places=12)
        h = 1e-6
        for x, left_f, right_f in ((3.0, a.value, lambda x: ma._bridge(x, a, b)),
                                   (4.0, lambda x: ma._bridge(x, a, b), b.value)):
            self.assertAlmostEqual((left_f(x) - left_f(x - h)) / h, (right_f(x + h) - right_f(x)) / h, delta=1e-4)

    def test_bridge_shape(self):
        """_bridge (68 on the gap-bridge fix, condition 3): the linear join plus each end's bump over L = min(¼ h_end,
        h/2). C¹ at both ends (the end's slope), exactly the join between the bumps, monotone at m = 3s and at m = 0;
        a short gap whose two bumps meet in the middle (L = h/2 from both ends) is C¹ there; a one-node partner's end
        has slope 0."""
        h = 1e-7
        def slope(f, x, side):
            return (f(x + h) - f(x)) / h if side > 0 else (f(x) - f(x - h)) / h
        def monotone(f, lo, hi):
            xs = [lo + (hi - lo) * i / 2000 for i in range(2001)]
            return all(f(p) <= f(q) for p, q in zip(xs, xs[1:]))
        for ma_hi, mb_lo in ((3.0, 3.0), (0.0, 0.0), (3.0, 0.0)):         # in units of the gap secant s = 1
            a = ma._Run([0.0, 1.0, 2.0], [0.0, 1.0, 2.0], [0, 1, 2], 0)
            b = ma._Run([4.0, 5.0, 6.0], [4.0, 5.0, 6.0], [4, 5, 6], 0)
            a.m_hi, b.m_lo = ma_hi, mb_lo
            br = lambda x: ma._bridge(x, a, b)
            self.assertAlmostEqual(slope(br, 2.0, 1), ma_hi, delta=1e-5)
            self.assertAlmostEqual(slope(br, 4.0, -1), mb_lo, delta=1e-5)
            for x in (2.25, 2.6, 3.0, 3.4, 3.75):                         # between the bumps (L = 0.25): the join
                self.assertEqual(br(x), 2.0 + 1.0 * (x - 2.0))
            self.assertTrue(monotone(br, 2.0, 4.0), (ma_hi, mb_lo))
        a = ma._Run([0.0, 4.0], [0.0, 2.0], [0, 1], 0)                     # h_end 4: ¼ h_end = 1 > h/2 = 0.25
        b = ma._Run([4.5, 8.5], [2.5, 4.5], [2, 3], 0)
        a.m_hi, b.m_lo = 3.0, 0.0
        br = lambda x: ma._bridge(x, a, b)
        self.assertAlmostEqual(slope(br, 4.25, -1), slope(br, 4.25, 1), delta=1e-5)
        self.assertAlmostEqual(slope(br, 4.25, 1), 1.0, delta=1e-5)       # both bumps end at the middle with slope s
        self.assertTrue(monotone(br, 4.0, 4.5))
        one = ma._Run([0.0], [1.0], [0], 0)                                # a one-node partner: slope 0 at its end
        b = ma._Run([1.0, 2.0, 3.0], [2.0, 3.0, 4.0], [1, 2, 3], 0)
        b.m_lo = 1.0
        br = lambda x: ma._bridge(x, one, b)
        self.assertAlmostEqual(slope(br, 0.0, 1), 0.0, delta=1e-5)
        self.assertEqual(br(0.5), 1.5)                                     # L = h/2 from the one-node end: the join
        self.assertTrue(monotone(br, 0.0, 1.0))

    def test_cap_by_field(self):
        """END_CAPPED: an open end's node slope is capped at 4|s∞| for ρ only; dT/dP and c_P keep PCHIP's end slope (the
        hold-out truth). Unit: a run whose s_e 5.5 exceeds 4·s∞ = 4. Mutant: the cap on every field."""
        xs, ys = [0.0, 1.0, 2.0], [0.0, 4.0, 5.0]
        self.assertEqual(ma._Run(xs, ys, [0, 1, 2], 0).m_lo, 4.0)
        free = ma._Run(xs, ys, [0, 1, 2], 0, capped=False)
        self.assertEqual(free.m_lo, free.se_lo)
        self.assertGreater(free.m_lo, 4.0)
        self.assertEqual(ma.END_CAPPED, frozenset({"rho"}))

    @unittest.skipUnless(_shipped(), "no shipped assemblage record with its table (the engine branch without records)")
    def test_cap_by_field_wired(self):
        """_runs builds each field's runs with its cap: on the shipped bse record some ρ open end and some dT/dP or c_P
        open end have |s_e| > 4|s∞| > 0, and only ρ's node slope is capped there."""
        v = _view(mr.load(), "silicate_slb_default_bse")
        seen = set()
        for f in ("rho", "dtdp_eq", "c_p"):
            for k in range(len(v.ts)):
                for runs in v._runs(f, k).values():
                    q = runs[0]
                    if len(q[0]) > 1 and q.f_lo != 0.0 and abs(q.se_lo) > 4.0 * abs(q.f_lo) and len(runs) == 1:
                        self.assertEqual(q.m_lo, 4.0 * q.f_lo if f == "rho" else q.se_lo, (f, k))
                        seen.add(f)
        self.assertIn("rho", seen)
        self.assertTrue(seen & {"dtdp_eq", "c_p"})

    def test_one_node_gap_partner(self):
        """An end whose gap's far side is a one-node run (slope 0 in the bridge) keeps its own slope, clipped against
        the gap's secant, so the bridge's clip is a no-op and the read is C¹ there (68 z3)."""
        a = ma._Run([0.0, 1.0, 2.0], [0.0, 1.0, 2.0], [0, 1, 2], 0)     # s_n 1
        b = ma._Run([3.0], [2.1], [3], 0)
        s = (b[1][0] - a[1][-1]) / (b[0][0] - a[0][-1])
        a.set_end(True, s, keep=True)
        self.assertAlmostEqual(a.m_hi, 3 * s, places=12)                # 1 clipped to 3·0.1
        h, x = 1e-6, 2.0
        self.assertAlmostEqual((a.value(x) - a.value(x - h)) / h, (ma._bridge(x + h, a, b) - ma._bridge(x, a, b)) / h,
                               delta=1e-4)

    #: the ρ-monotone cases each run-end variant failed (rhomono on the three records): (record, T row, P range GPa)
    #: - bse 2100 K, 19–25 GPa: dd3e58a7's steep first segment (22.49 → 23.62 GPa), and the linear ramp's offset
    #:   carried past 21.42 GPa at 2125 K (−0.2 % to −1.4 %);
    #: - bse 900 K, 10–14 GPa: a loop cell's end segment at 11.93 GPa, 925 K, under L = 0 and an end-two s∞ (−1e-4), and
    #:   under a sharper ρ blend (BLEND_SHARP ρ 2: −5e-3);
    #: - dmm 1000 K, 11–14 GPa: 12.52 GPa, 1025 K, under BLEND_SHARP ρ 2 (−1.1e-3; 68 on BLEND_SHARP, condition 1)
    CASES = (("silicate_slb_default_bse", 2100.0, 19.0, 25.0), ("silicate_slb_default_bse", 900.0, 10.0, 14.0),
             ("silicate_slb_earth_dmm_wh2005", 1000.0, 11.0, 14.0))

    @unittest.skipUnless(_shipped(), "no shipped assemblage record with its table (the engine branch without records)")
    def test_named_rho_cases(self):
        """On each case's line (the cell centres' T above the row), ρ at consecutive cell centres rises wherever the
        table rises (Envelope's test, on these lines). Mutants: L = 0, no cap, the linear ramp, s∞ end-two, κ_ρ = 2."""
        reg = mr.load()
        for rid, row, lo, hi in self.CASES:
            v = _view(reg, rid)
            ib = max(i for i, t in enumerate(v.ts) if t <= row)
            t, last, bad = 0.5 * (v.ts[ib] + v.ts[ib + 1]), None, []
            for ia in range(len(v.ps) - 1):
                if not lo * 1e9 <= v.ps[ia] <= hi * 1e9:
                    continue
                got = v._solid(math.sqrt(v.ps[ia] * v.ps[ia + 1]), t)
                if not isinstance(got, tuple):
                    last = None
                    continue
                if last is not None:
                    cols = [[(v._cell(j, k) or {}).get("rho") for k in (ib, ib + 1)] for j in (ia - 1, ia, ia + 1)]
                    if all(p and q and r and p < q < r for p, q, r in zip(*cols)) and got[0] < last * (1.0 - 1e-5):
                        bad.append((v.ps[ia], got[0] / last - 1.0))
                last = got[0]
            self.assertEqual(bad, [], (rid, row))


if __name__ == "__main__":
    unittest.main()
