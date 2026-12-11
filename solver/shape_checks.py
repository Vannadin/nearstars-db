# 상설 모양 검사 세 가지(K_T 단조, 순수 상 넘었다 돌아옴, ρ(P) 변곡 쌍)와 면제 표 — 고정 등록(핵 합금 §3.4–§3.5, §3b)의 도구 shape_checks 1c5b8645 의 엔진판; 경로 위 배열에 대한 순수 함수와 일반 survey
"""The three standing shape checks on a material record (core-alloy registration, frozen de9bcfc35, §3.4, §3.5, §3b).

Ported from the frozen tool artifacts rewrite/core-alloy-420/q2-shape/shape_checks.py, blob 1c5b8645: the constants, the
exemption table, `path_grid`, `exempt`, `check_arrays`, `seam_kprime` and `rows` are its text unchanged; `survey` takes
the rule as functions (ρ(comp, P, T) and the path T(P)) instead of the prototype's rule module, with the same arithmetic.
The identity control is artifacts q2-shape/shape_checks_identity.py (the prototype's survey and this one, equal hits and
reports on the frozen rule) and solver/tests/test_shape_checks.py (the 23 plants of shape_plants 7a35553a).

  K   K_T strictly increasing in P: every grid step K(p_i) > K(p_{i-1}); a non-increase is a hit.
  X   no crossing of the pure phase that comes back, in either direction: two successive crossings of K_alloy/K_pure
      across 1 are one excursion, and every excursion is a hit unless an exemption covers it.
  I   no inflection pair in ln ρ(P): two or more sign changes of the second difference on the joined regular grid are a
      hit (the differences centred on a seam point are left out, and the changes on both sides still count together).
Not yet in the gate: the records' own-path run (artifacts record-shape-sweep) has unexempted hits on fe_prem, the SLB
tables and h2o; the reaction cuts, the grid-step rule and the named exemptions come first (directing 12-11 (b), (c), (d))."""
import math
from types import MappingProxyType

EPS_D2, GRID_STEP = 1e-12, 0.25
SEAMS = (19.0, 35.0, 51.0, 136.0, 329.0, 420.0)
P_LO, P_HI = 0.5, 500.0
#: Each exemption: the element the composition must hold (and its largest fraction), the check, the direction of the
#: excursion, where its two crossings lie (start and end windows, GPa, open intervals) and its extreme (a peak bound for
#: an upward excursion, a trough bound for a downward one). Anything else, or a larger one, is a hit.
#: Ni (owner 12-10 «냅둬»): equal-volume substitution sits on pure Fe at 136-329 GPa, peak 1.000-1.008 at c ≤ 0.25.
#: C (directing 12-11, delegation line 4): the sources force two crossings — 2a's C is stiffer than Fe up to 51 GPa
#: (1.028 at c 0.30), Ichikawa's 136 GPa node is softer (0.981) and its slopes stiffer again above 176.5 GPa; the trough
#: below both end ratios is the joiner's cost under A1's slope at 51 (c_knot_scan: 0.922 at knot 8 … 0.828 at knot 70).
#: Bounds at the measured extremes of the δ 7 smooth form, no extra margin.
EXEMPT = (     # read-only (phase1-design §A6, test_a6_state)
    MappingProxyType({"key": "Ni", "c_max": 0.25, "check": "X", "direction": "up", "start": (136.0, 329.0), "end": (136.0, 329.0),
     "bound": 1.0085}),
    MappingProxyType({"key": "C", "c_max": 0.30, "check": "X", "direction": "up", "start": (0.0, 51.0), "end": (51.0, 177.0),
     "bound": 1.029}),
    MappingProxyType({"key": "C", "c_max": 0.30, "check": "X", "direction": "down", "start": (51.0, 177.0), "end": (51.0, 177.0),
     "bound": 0.917}),
)
#: each row's sampled end. Ni (directing 12-12): Ichikawa & Tsuchiya 2020 Methods, «Three Ni/(Fe + Ni) ratios of 0, 0.06
#: (consistent with the geochemically modeled value) [43], and 0.12 are examined.» (the 0.25 «SI Fig. S1» label was not
#: read from the source). The bound is the ratio Ni/(Fe+Ni) ≤ 0.12 (directing 12-12, after 68 H1): the binary end is c 0.12,
#: and the Ni + 0.01 trace pairs sit at Ni 0.1188 (ratio 0.12). The other ends are re-checked against print by ea (note 3) and taken from that list when it clears.
ENDC = MappingProxyType({"O": 0.5, "Si": 0.3, "S": 0.3, "C": 0.3, "H": 0.4, "Ni": 0.12})
#: the declared pairs: S and Si stack on one column below 136 GPa (Si = k·b_S), S alone set the knot, and the Ni exemption
#: is keyed on «holds Ni»; so S+Si and S+O near their sampled ends, and Ni with a trace light row
PAIRS = (MappingProxyType({"S": 0.25, "Si": 0.05}), MappingProxyType({"S": 0.05, "Si": 0.25}),
         MappingProxyType({"S": 0.15, "Si": 0.15}), MappingProxyType({"S": 0.25, "O": 0.25}),
         MappingProxyType({"S": 0.30, "O": 0.10}),
         MappingProxyType({"Ni": 0.1188, "S": 0.01}), MappingProxyType({"Ni": 0.1188, "H": 0.01}),
         MappingProxyType({"Ni": 0.10, "O": 0.01}))


def path_grid(lo=P_LO, hi=P_HI):
    return [lo + GRID_STEP * i for i in range(int(round((hi - lo) / GRID_STEP)) + 1)]


def exempt(comp, check, a, b, direction, extreme):
    for e in EXEMPT:
        if e["check"] != check or e["direction"] != direction:
            continue
        c = (comp or {}).get(e["key"], 0)
        if not 0 < c <= e["c_max"]:
            continue
        if not (e["start"][0] < a < e["start"][1] and e["end"][0] < b < e["end"][1]):
            continue
        if (direction == "up" and extreme <= e["bound"]) or (direction == "down" and extreme >= e["bound"]):
            return True
    return False


def check_arrays(ps, ks, kf, l, comp=None):
    """The three checks on arrays over the joined path: ps (GPa, the regular grid), ks and kf (K of the row and of the
    pure phase), l (ln ρ of the row). → (hits, report)."""
    hits = []
    steps = [ks[i] / ks[i - 1] - 1 for i in range(1, len(ks))]
    drops = [ps[i + 1] for i, s in enumerate(steps) if s <= 0]
    if drops:
        hits.append(f"K drop at {drops[:2]}")
    r = [k / f - 1 for k, f in zip(ks, kf)]
    cross = []                                   # (index of the first point past the crossing, direction)
    for i in range(1, len(r)):
        if (r[i - 1] < 0 <= r[i]) or (r[i - 1] >= 0 > r[i]):
            cross.append((i, "up" if r[i] >= 0 else "down"))
    for (i, d1), (j, _d2) in zip(cross, cross[1:]):
        seg = r[i:j]
        extreme = 1 + (max(seg) if d1 == "up" else min(seg))
        if not exempt(comp, "X", ps[i - 1], ps[j], d1, extreme):
            hits.append(f"X {d1} {ps[i - 1]:.2f}->{ps[j]:.2f} extreme {extreme:.4f}")
    d2 = [l[i + 1] - 2 * l[i] + l[i - 1] for i in range(1, len(l) - 1)]
    sg = [1 if x > EPS_D2 else (-1 if x < -EPS_D2 else 0) for x, p in zip(d2, ps[1:-1]) if p not in SEAMS]
    within = sum(1 for s in sg if s == 0)
    sg = [s for s in sg if s]
    changes = sum(1 for i in range(1, len(sg)) if sg[i] != sg[i - 1])
    if changes >= 2:
        hits.append(f"I {changes} sign changes")
    return hits, {"min_step": min(steps), "d2_within": within}


def seam_kprime(K, comp, s, d=GRID_STEP):
    """one-sided K′ at a seam from each side"""
    return (K(comp, s) - K(comp, s - d)) / d, (K(comp, s + d) - K(comp, s)) / d


def rows(include_mix=True):
    out = [(el, round(i / 100, 2), {el: i / 100}) for el, cm in ENDC.items() for i in range(1, int(round(cm * 100)) + 1)]
    if include_mix:
        out += [("mix", 0.29, {"S": 0.10, "O": 0.05, "C": 0.02, "H": 0.03, "Si": 0.05, "Ni": 0.04}),
                ("mars-like", 0.18, {"S": 0.10, "O": 0.02, "C": 0.01, "H": 0.01, "Ni": 0.04})]
        out += [(f"pair {'+'.join(f'{k}{v}' for k, v in m.items())}", round(sum(m.values()), 2), m) for m in PAIRS]
    return out


def survey(rho, T, row_list=None, plant=None, lo=P_LO, hi=P_HI, seams_report=True):
    """rho(comp, p_gpa, t) → ρ; T(p_gpa) → the path's T. plant(comp, p) → a multiplicative factor on ρ (controls).
    → (hits [(row, c, [hit, …])], report [(row, c, {min_step, d2_within}, {seam: (K′ below, K′ above)})])"""
    def rho_(comp, p, t): return rho(comp, p, t) * (plant(comp, p) if plant else 1.0)
    def K(comp, p, h=0.01):
        t = T(p); r = rho_(comp, p, t); r2 = rho_(comp, p + h, t); return r / ((r2 - r) / h)
    def lnr(comp, p): return math.log(rho_(comp, p, T(p)))
    ps = path_grid(lo, hi)
    kf = [K({}, p) for p in ps]
    hits, report = [], []
    for row, c, comp in (row_list or rows()):
        ks = [K(comp, p) for p in ps]
        l = [lnr(comp, p) for p in ps]
        h, rep = check_arrays(ps, ks, kf, l, comp)
        if h:
            hits.append((row, c, h))
        kp = {s: seam_kprime(K, comp, s) for s in SEAMS if lo < s < hi} if seams_report else {}
        report.append((row, c, rep, kp))
    return hits, report
