# 상설 모양 검사의 심은 대조 23개(+이음매 점 제외 1) — 고정 도구 shape_plants 7a35553a 의 갈래 대조 18개는 배열 그대로(적중 문구까지), 기록 대조 5개는 엔진의 fe_alloy_2a 를 자기 T_path(0.5–51 GPa) 위에서
"""solver/shape_checks.py's planted controls (core-alloy registration §3.6; shape_plants 7a35553a, r2's rule 3: every branch
a guard takes has its own plant).

Branch plants (18): arrays passed to check_arrays, the prototype's arrays and its printed hits word for word.
Record plants (5): the prototype planted them on fe_alloy_hp's rule over 35–200 GPa, which is not in the engine yet; here
they run on the registered fe_alloy_2a through its view, on the record's own T_path (the line through 19 GPa/2100 K and
35 GPa/2400 K) over 0.5–51 GPa, with its 19 and 35 GPa seams inside: identity, a row bump, the same bump on a column, a
slope added above a seam, and the smallest inflection pair. The bump is sized as the prototype sizes it (the smallest K
drop it flagged, 0.042 %). fe_alloy_hp's code note re-points these five at its own rule."""
import math
import unittest
from functools import lru_cache

from solver import material_registry as mr, material_view as mv
from solver import shape_checks as SC


class BranchPlants(unittest.TestCase):
    """the 18 array plants of shape_plants 7a35553a, verdicts and hit strings as it printed them (shape_plants-smooth.out)"""

    ps = SC.path_grid(51.0, 329.0)
    kf = [250.0 + 4.0 * (p - 51.0) for p in ps]
    l0 = [-0.002 * (p - 51.0) ** 2 / 300.0 for p in ps]

    def ratio_row(self, f):
        return [k * (1 + f(p)) for k, p in zip(self.kf, self.ps)]

    @staticmethod
    def bumpr(c, w, amp):
        return lambda p: amp * math.exp(-((p - c) / w) ** 2) - 0.002

    @staticmethod
    def dip(p):
        return 0.002 - 0.004 * math.exp(-((p - 230.0) / 10.0) ** 2)

    def xhits(self, f, comp):
        ks = self.ratio_row(f)
        self.assertTrue(all(ks[i] > ks[i - 1] for i in range(1, len(ks))))
        hits, _ = SC.check_arrays(self.ps, ks, self.kf, self.l0, comp)
        return [x for x in hits if x.startswith("X ")]

    def test_x_branches(self):
        b = self.bumpr
        cases = (
            ("across a seam", b(136.0, 3.0, 0.004), {"O": 0.1}, ["X up 133.50->138.50 extreme 1.0020"]),
            ("down then up", self.dip, {"O": 0.1}, ["X down 221.50->238.50 extreme 0.9980"]),
            ("exemption key: non-Ni inside the bound", b(230.0, 20.0, 0.006), {"O": 0.1}, ["X up 209.00->251.00 extreme 1.0040"]),
            ("exemption: the exempt case", b(230.0, 20.0, 0.006), {"Ni": 0.1}, []),
            ("exemption size: Ni peak 1.02", b(230.0, 20.0, 0.022), {"Ni": 0.1}, ["X up 199.00->261.00 extreme 1.0200"]),
            ("exemption segment: Ni spanning 136", b(136.0, 3.0, 0.004), {"Ni": 0.1}, ["X up 133.50->138.50 extreme 1.0020"]),
            ("exemption direction: a Ni dip", self.dip, {"Ni": 0.1}, ["X down 221.50->238.50 extreme 0.9980"]),
        )
        for name, f, comp, want in cases:
            with self.subTest(name):
                self.assertEqual(self.xhits(f, comp)[:1], want)

    def test_i_across_a_seam_and_identity(self):
        wig = [x - 1e-4 * math.exp(-((p - 136.0) / 2.0) ** 2) for x, p in zip(self.l0, self.ps)]
        hits, _ = SC.check_arrays(self.ps, self.ratio_row(lambda p: -0.01), self.kf, wig, {"O": 0.1})
        self.assertEqual([x for x in hits if x.startswith("I ")], ["I 2 sign changes"])
        d2 = [(self.ps[i], wig[i + 1] - 2 * wig[i] + wig[i - 1]) for i in range(1, len(wig) - 1) if self.ps[i] not in SC.SEAMS]
        sg = [(p, 1 if v > SC.EPS_D2 else -1) for p, v in d2 if abs(v) > SC.EPS_D2]
        chg = [sg[i][0] for i in range(1, len(sg)) if sg[i][1] != sg[i - 1][1]]
        self.assertEqual(([c for c in chg if c < 136.0][:3], [c for c in chg if c > 136.0][:3]), ([135.0], [137.25]))
        hits, _ = SC.check_arrays(self.ps, self.ratio_row(lambda p: -0.01), self.kf, self.l0, {"O": 0.1})
        self.assertEqual(hits, [])

    def test_seam_point_is_left_out_of_i(self):
        """beyond the frozen 23 (a mutant keeping the seam points survived them): a C¹ kink at the 136 GPa seam, ln ρ's
        slope stepping up there, gives one positive second difference centred on the seam point and none elsewhere. The
        rule leaves that difference out, so no I hit; counted, it would make a pair."""
        kinked = [x + 2e-4 * max(0.0, p - 136.0) for x, p in zip(self.l0, self.ps)]
        hits, _ = SC.check_arrays(self.ps, self.ratio_row(lambda p: -0.01), self.kf, kinked, {"O": 0.1})
        self.assertEqual(hits, [])
        i = self.ps.index(136.0)
        self.assertGreater(kinked[i + 1] - 2 * kinked[i] + kinked[i - 1], SC.EPS_D2)

    def test_c_and_ni_exemption_branches(self):
        psC = SC.path_grid(0.5, 329.0)
        kfC = [150.0 + 4.0 * p for p in psC]
        lC = [-0.002 * p ** 2 / 300.0 for p in psC]

        def c_pattern(peak, trough, a=20.5, m=54.5, e=176.5, extra=False):
            def f(p):
                if p < a:
                    return -0.01
                if p <= m:
                    return (peak - 1) * math.sin(math.pi * (p - a) / (m - a)) + 1e-9
                if p <= e:
                    return -(1 - trough) * math.sin(math.pi * (p - m) / (e - m)) - 1e-9
                if extra:
                    return 0.01 - 0.012 * math.exp(-((p - 245.0) / 12.0) ** 2)
                return 0.01
            return [k * (1 + f(q)) for k, q in zip(kfC, psC)]

        both = ["X up 20.25->54.75 extreme 1.0280", "X down 54.50->176.75 extreme 0.9180"]
        cases = (
            ("in", c_pattern(1.028, 0.918), {"C": 0.30}, []),
            ("peak just out", c_pattern(1.030, 0.918), {"C": 0.30}, ["X up 20.25->54.75 extreme 1.0300"]),
            ("trough just out", c_pattern(1.028, 0.916), {"C": 0.30}, ["X down 54.50->176.75 extreme 0.9160"]),
            ("key: a row without C", c_pattern(1.028, 0.918), {"O": 0.30}, both),
            ("c_max: C 0.31", c_pattern(1.028, 0.918), {"C": 0.31}, both),
            ("start above 51", c_pattern(1.010, 0.918, a=52.0, m=80.0), {"C": 0.30}, ["X up 51.75->80.25 extreme 1.0100"]),
            ("end beyond 177", c_pattern(1.028, 0.918, e=180.0), {"C": 0.30}, ["X down 54.50->180.25 extreme 0.9180"]),
            ("a third crossing", c_pattern(1.028, 0.918, extra=True), {"C": 0.30},
             ["X up 176.50->240.00 extreme 1.0100", "X down 239.75->250.25 extreme 0.9980"]),
            ("Ni c_max 0.26", [k * (1 + BranchPlants.bumpr(230.0, 20.0, 0.006)(q)) for k, q in zip(kfC, psC)], {"Ni": 0.26},
             ["X up 209.00->251.00 extreme 1.0040"]),
        )
        for name, ks, comp, want in cases:
            with self.subTest(name):
                self.assertTrue(all(ks[i] > ks[i - 1] for i in range(1, len(ks))))
                hits, _ = SC.check_arrays(psC, ks, kfC, lC, comp)
                self.assertEqual([x for x in hits if x.startswith("X ")][:2], want)


MM = {"Fe": 55.845, "S": 32.06, "O": 15.999, "C": 12.011, "H": 1.008, "Ni": 58.693}
LO, HI, DROP = 0.5, 50.75, 4.2e-4          # 50.75: K reads ρ at P + 0.01 GPa, and the record refuses above 51


@lru_cache(maxsize=None)
def _record():
    return mr.load(only=["fe_alloy_2a"]).records["fe_alloy_2a"]


@lru_cache(maxsize=None)
def _view(key):
    w = {el: c * MM[el] / (c * MM[el] + (1 - c) * MM["Fe"]) for el, c in key}      # mole fraction → mass fraction
    return mv.alloy_view(_record(), w, 1600.0)


def rho(comp, p, t):
    return _view(tuple(sorted(comp.items()))).density(p * 1e9, t)


def T(p):
    return 2100.0 + 300.0 * (p - 19.0) / 16.0


def survey(rows, plant):
    return SC.survey(rho, T, row_list=rows, plant=plant, lo=LO, hi=HI, seams_report=False)[0]


def gauss(amp, p0, w):
    return lambda p: amp * math.exp(-((p - p0) / w) ** 2)


def bump_on(el, b):
    return lambda comp, p: math.exp(b(p)) if el in comp else 1.0


def max_drop(rows, plant_fn, agg=max):
    def K(comp, p, h=0.01):
        t = T(p)
        r = rho(comp, p, t) * plant_fn(comp, p)
        return r / ((rho(comp, p + h, t) * plant_fn(comp, p + h) - r) / h)
    ps = SC.path_grid(LO, HI)
    return agg(max((ks[i - 1] - ks[i]) / ks[i - 1] for i in range(1, len(ks)))
               for ks in ([K(comp, p) for p in ps] for _r, _c, comp in rows))


def size_to(target, make, rows, hi=1e-2, n=24, agg=max):
    """the smallest amplitude whose K drop reaches `target` on the easiest row (agg max) or on every row (agg min)"""
    lo = 0.0
    for _ in range(n):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if max_drop(rows, make(mid), agg) < target else (lo, mid)
    return hi


class RecordPlants(unittest.TestCase):
    """the five record plants on fe_alloy_2a, its own path 0.5–51 GPa (seams 19 and 35 inside)"""

    S010, O010, C010 = [("S", 0.10, {"S": 0.10})], [("O", 0.10, {"O": 0.10})], [("C", 0.10, {"C": 0.10})]
    SALL = [("S", c / 100, {"S": c / 100}) for c in range(1, 31)]

    def test_identity(self):
        self.assertEqual(survey(self.S010 + self.O010, lambda comp, p: 1.0), [])

    def test_row_and_column(self):
        a = size_to(DROP, lambda a: bump_on("S", gauss(a, 27.0, 3.0)), self.S010)
        h = survey(self.S010, bump_on("S", gauss(a, 27.0, 3.0)))
        self.assertTrue(h and any(x.startswith("K drop") for x in h[0][2]), (a, h))
        # the column: sized on its hardest row (the heavier S rows are stiffer there; the prototype's rule needed no
        # resizing), then every row of the column is hit, and at the row's own size the heaviest rows are not
        ac = size_to(DROP, lambda a: bump_on("S", gauss(a, 27.0, 3.0)), self.SALL, agg=min)
        hc = survey(self.SALL, bump_on("S", gauss(ac, 27.0, 3.0)))
        self.assertEqual(len(hc), len(self.SALL), (ac, [r[:2] for r in hc]))
        self.assertGreater(ac, a)

    def test_seam(self):
        kink = lambda b: (lambda comp, p: math.exp(b * (p - 35.0)) if ("O" in comp and p > 35.0) else 1.0)   # noqa: E731
        b = size_to(DROP, kink, self.O010, hi=1e-3)
        h = survey(self.O010, kink(b))
        self.assertTrue(h and any(x.startswith("K drop") for x in h[0][2]), (b, h))

    def test_inflection_pair(self):
        lo, hi = 0.0, 1e-2
        for _ in range(24):
            mid = 0.5 * (lo + hi)
            r = survey(self.C010, bump_on("C", gauss(mid, 27.0, 3.0)))
            lo, hi = (mid, hi) if not any(x.startswith("I ") for hh in r for x in hh[2]) else (lo, mid)
        h = survey(self.C010, bump_on("C", gauss(hi, 27.0, 3.0)))
        self.assertTrue(any(x.startswith("I ") for hh in h for x in hh[2]), (hi, h))
        h0 = survey(self.C010, bump_on("C", gauss(lo, 27.0, 3.0)))
        self.assertFalse(any(x.startswith("I ") for hh in h0 for x in hh[2]), (lo, h0))


if __name__ == "__main__":
    unittest.main()
