# 두 출처 K 잇기(c 규칙, 호출 1 = h2o vii_x) — 창 [p_lo, p_lo+W] 안 ρ 는 각 T 에서 지은 K 경로, α·c_P·(dT/dP)_S 는 B 에서
"""The (c) join of two sources across a pressure window (artifacts ea-alloy360
rewrite/record-shape-sweep/c-join-registration.frozen.md, with post-freeze note 1).

Inside the window [p_lo, p_lo + W] of a phase, ρ(P, T) follows a K path built at each T itself:
K_θ(x) = (1 − θ)·K1(x) + θ·K2(x), x = P − p_lo, where K1 and K2 are the two extreme piecewise-linear paths whose slopes
stay inside the caller's constant bounds [k_lo, k_hi], with K1(0) = K2(0) = K_A(p_lo, T) and K1(W) = K2(W) = K_B(p_lo + W, T).
θ in [0, 1] is solved so that ∫₀^W dx/K_θ = Δ(T) = ln ρ_B(p_hi, T) − ln ρ_A(p_lo, T) (the ends of ln ρ meet).
The integral is exact (K_θ is linear between the bends, a log per piece).

Served (PFN1): ρ is the join. α, c_P and so (dT/dP)_S = α_B·T/(ρ_join·c_P,B) are B's (G7). A's α (Bezacier's bm2
carries a constant α, an EoS simplification extrapolated past its data) is never served inside the window.
Below p_lo the phase reads A, above p_lo + W it reads B. Units inside: P and K in GPa, as the registration's numbers.
"""
from __future__ import annotations

import math

from solver import stepper as st

GPA = 1.0e9
DT_ALPHA = 0.5               # K: the centred T step for α, as material_joins
DP_TANGENT_A = 1.0e-3        # GPa: A's K at p_lo is its tangent, one-sided below (registration ed. 4, r2 H1 on ed. 3)
DP_SECANT_B = 0.5            # GPa: B's K at p_hi is a centred 1 GPa secant (FR2015's tabulated K steps irregularly)
BISECT = 60


def _refuse(view, p, t, why):
    from solver import material_joins as mj
    return st.Stop("refused", mj._refusal(view, p, t, why))


def _ln(view, pi, sid, p_gpa, t):
    r = view.source_density(pi, sid, p_gpa * GPA, t)
    return r if isinstance(r, st.Stop) else math.log(r)


def exact_I(K, breaks, X):
    """∫₀^X dx/K(x) for K linear between the given breakpoints: exact, a log per piece."""
    pts = [0.0] + sorted(b for b in breaks if 0.0 < b < X) + [X]
    tot = 0.0
    for a_, b_ in zip(pts, pts[1:]):
        if b_ <= a_:
            continue
        ka, kb = K(a_), K(b_)
        sl = (kb - ka) / (b_ - a_)
        tot += (math.log(kb / ka) / sl) if abs(sl) > 1e-14 * max(ka, kb) else (b_ - a_) / ka
    return tot


def curves(KA, KB, klo, khi, W):
    """K1 (stiffening first) and K2 (stiffening last) and their bends."""
    def K1(x):
        return min(KA + khi * x, KB - klo * (W - x))

    def K2(x):
        return max(KA + klo * x, KB - khi * (W - x))
    return K1, K2, ((KB - KA - klo * W) / (khi - klo), (KB - KA - khi * W) / (klo - khi))


def window(join):
    """(a, b, p_lo, W, k_lo, k_hi) of a k_join, P in GPa."""
    a, b = join["between"]
    return a, b, float(join["p_lo"]) / GPA, float(join["w_star"]) / GPA, float(join["k_lo"]), float(join["k_hi"])


def theta(view, pi, join, t, p=None):
    """→ (θ, K_A, K_B, K1, K2, breaks, lnA_lo) at T, or a Stop naming the failed condition."""
    a, b, p_lo, W, klo, khi = window(join)
    if not float(join["t_lo"]) <= t <= float(join["t_hi"]):
        return _refuse(view, p, t, f"{a}→{b} join: T {t:g} K is outside the join's declared T domain "
                                   f"{join['t_lo']}–{join['t_hi']} K")
    la0, la1 = _ln(view, pi, a, p_lo, t), _ln(view, pi, a, p_lo - DP_TANGENT_A, t)
    lb_hi = _ln(view, pi, b, p_lo + W, t)
    lb_p, lb_m = _ln(view, pi, b, p_lo + W + DP_SECANT_B, t), _ln(view, pi, b, p_lo + W - DP_SECANT_B, t)
    for x in (la0, la1, lb_hi, lb_p, lb_m):
        if isinstance(x, st.Stop):
            return x
    KA = DP_TANGENT_A / (la0 - la1)
    KB = 2.0 * DP_SECANT_B / (lb_p - lb_m)
    D = lb_hi - la0
    if not klo * W <= KB - KA <= khi * W:
        return _refuse(view, p, t, f"{a}→{b} join at T {t:g} K: the rise K_B − K_A {KB - KA:.4g} GPa is outside "
                                  f"[k_lo·W, k_hi·W] = [{klo * W:.4g}, {khi * W:.4g}]")
    K1, K2, br = curves(KA, KB, klo, khi, W)
    i1, i2 = exact_I(K1, br, W), exact_I(K2, br, W)
    if not i1 <= D <= i2:
        return _refuse(view, p, t, f"{a}→{b} join at T {t:g} K: Δ {D:.6g} is outside [I(K1), I(K2)] = "
                                  f"[{i1:.6g}, {i2:.6g}]: infeasible")
    lo, hi = 0.0, 1.0
    for _ in range(BISECT):
        m = 0.5 * (lo + hi)
        if exact_I(lambda x: (1 - m) * K1(x) + m * K2(x), br, W) < D:
            lo = m
        else:
            hi = m
    return 0.5 * (lo + hi), KA, KB, K1, K2, br, la0


def ln_rho(view, pi, join, p, t, cache=None):
    """ln ρ_join at (P [Pa], T), inside the window; a Stop where the construction refuses."""
    key = (pi, id(join), t)
    got = None if cache is None else cache.get(key)
    if got is None:
        got = theta(view, pi, join, t, p)
        if cache is not None and not isinstance(got, st.Stop):
            cache[key] = got
    if isinstance(got, st.Stop):
        return got
    th, _KA, _KB, K1, K2, br, la0 = got
    _a, _b, p_lo, _W, _klo, _khi = window(join)
    return la0 + exact_I(lambda x: (1 - th) * K1(x) + th * K2(x), br, p / GPA - p_lo)


def in_window(join, p):
    _a, _b, p_lo, W, _klo, _khi = window(join)
    return p_lo <= p / GPA <= p_lo + W


def state(view, pi, join, p, t, cache=None, taper=None):
    """(ρ, (dT/dP)_S, note) inside the window: ρ the join; c_P B's (PFN1 §1). α (PFN2, directing 12-14 (c)): inside
    the phase's taper zone (`taper`, today's A→B join) today's taper α, recovered from its (ρ, dT/dP) with B's c_P (A
    carries c_p_from B, so the taper's c_P is B's); above the zone B's. So α moves from today nowhere and every
    (dT/dP)_S move is the ρ move. note carries the band |ρ_join/ρ_B − 1| at the state. A Stop where a source or the
    construction cannot answer."""
    from solver import material_joins as mj
    _a, b, *_ = window(join)
    lr = ln_rho(view, pi, join, p, t, cache)
    if isinstance(lr, st.Stop):
        return lr
    rho = math.exp(lr)
    rb, rbh, rbl = (view.source_density(pi, b, p, tt) for tt in (t, t + DT_ALPHA, t - DT_ALPHA))
    cp = mj.source_cp(view, pi, b, p, t)
    for x in (rb, rbh, rbl, cp):
        if isinstance(x, st.Stop):
            return x
    alpha = -(math.log(rbh) - math.log(rbl)) / (2.0 * DT_ALPHA)          # B's α (G7 above the taper zone)
    if taper is not None and p <= mj.taper_zone(taper, mj._src(view, pi, taper["between"][0]))[1]:
        got = mj.taper_state(view, pi, taper, p, t)                     # today's taper α in its zone (PFN2)
        if isinstance(got, st.Stop):
            return got
        alpha = got[1] * got[0] * cp / t
    dtdp = alpha * t / (rho * cp)
    return rho, dtdp, {"grade": f"joined ({_a}→{b}, c rule)", "band": abs(rho / rb - 1.0), "alpha": alpha, "c_p": cp}


# ---- the generator's side (G1: W*, the bounds and the T domain are computed, never typed) ----

def _K_tangent_a(view, pi, a, p, t):
    l0, l1 = _ln(view, pi, a, p, t), _ln(view, pi, a, p - DP_TANGENT_A, t)
    return None if isinstance(l0, st.Stop) or isinstance(l1, st.Stop) else DP_TANGENT_A / (l0 - l1)


def _ln_exact(view, pi, sid, p_gpa, t):
    """ln ρ of an evaluator source whose potential has an analytic ∂f/∂ρ (FR2015), on P = ρ²·∂f/∂ρ inverted by
    bisection to the last bit. The generator's end slopes read it (2-14 A3): K′_B is two finite differences of ln ρ_B,
    and the served inversion (a secant on a central-difference P before 2-25, ~4e-9 roundoff) left k_lo 1.4e-6 apart between the
    Mac and the PC. There is no fallback to the served read: it would bring that split back silently (55 H1 on
    c21a7bb0), so a source without an analytic ∂f/∂ρ, or a P outside its bracket, raises ValueError and derive refuses.
    → ln ρ."""
    ev = getattr(view.source_engine(pi, sid), "ev", None) if hasattr(view, "source_engine") else None
    if not hasattr(ev, "_dfdrho"):
        raise ValueError(f"{sid}: the generator's end slope needs a source with an analytic ∂f/∂ρ (FR2015); none here")
    a, b = ev.rho_lo, ev.rho_hi
    g = lambda r: r * r * ev._dfdrho(r, t) - p_gpa                 # noqa: E731
    ga, gb = g(a), g(b)
    if not (ga <= 0.0 <= gb):
        raise ValueError(f"{sid}: {p_gpa:g} GPa at {t:g} K is outside the analytic-P bracket")
    for _ in range(200):
        m = 0.5 * (a + b)
        if m in (a, b):
            break
        gm = g(m)
        if gm == 0.0:
            a = b = m
            break
        a, b = (m, b) if gm < 0.0 else (a, m)
    else:
        raise ValueError(f"{sid}: the analytic-P bisection did not close at {p_gpa:g} GPa, {t:g} K")
    return math.log(0.5 * (a + b) * 1e3)


def _K_secant_b(view, pi, b, p, t, ln=_ln):
    lp, lm = ln(view, pi, b, p + DP_SECANT_B, t), ln(view, pi, b, p - DP_SECANT_B, t)
    return None if isinstance(lp, st.Stop) or isinstance(lm, st.Stop) else 2.0 * DP_SECANT_B / (lp - lm)


def end_slopes(view, pi, a, b, p_lo, W, t, db=0.5):
    """(K′_A at p_lo over 0.5 GPa below, K′_B at p_lo + W over ± db GPa), the registration's end slopes. B is read on
    its analytic P (_ln_exact). Runtime state() reads K_B at the window's end through the served P, analytic since 2-25
    but inverted by the served secant (1e-10 relative), not bisection to the last bit. That mismatch is not exact: its
    size in ρ at the window ends was measured in the 2-14 A3 note, at the 1e-9 class, on the pre-2-25 central difference."""
    ka0, ka1 = _K_tangent_a(view, pi, a, p_lo, t), _K_tangent_a(view, pi, a, p_lo - 0.5, t)
    ph = p_lo + W
    kbp, kbm = (_K_secant_b(view, pi, b, ph + db, t, _ln_exact), _K_secant_b(view, pi, b, ph - db, t, _ln_exact))
    if None in (ka0, ka1, kbp, kbm):
        return None
    return (ka0 - ka1) / 0.5, (kbp - kbm) / (2.0 * db)


def row_check(view, pi, a, b, p_lo, W, t, c_lo, c_hi):
    """The rule at width W on row T (registration §1): A's end slope benign and within [c_lo, c_hi] × B's, the rise
    and Δ feasible with this row's own bounds → (ok, why, (kpa, kpb))."""
    ka0, ka1 = _K_tangent_a(view, pi, a, p_lo, t), _K_tangent_a(view, pi, a, p_lo - 0.5, t)
    ph = p_lo + W
    kb0, kbp, kbm = (_K_secant_b(view, pi, b, x, t) for x in (ph, ph + 0.05, ph - 0.05))
    lb, la = _ln(view, pi, b, ph, t), _ln(view, pi, a, p_lo, t)
    if None in (ka0, ka1, kb0, kbp, kbm) or isinstance(lb, st.Stop) or isinstance(la, st.Stop):
        return False, "a source cannot answer on this row", None
    kpa, kpb = (ka0 - ka1) / 0.5, (kbp - kbm) / 0.1      # the precondition's K′_B at 0.1 GPa, as join_h2o.check
    if not (math.isfinite(kpa) and kpa > 0):
        return False, f"A's end slope at p_lo is not benign (K′_A {kpa:.3g})", None
    if not c_lo * kpb <= kpa <= c_hi * kpb:
        return False, f"A's end slope K′_A {kpa:.3g} outside [{c_lo:g}, {c_hi:g}] × K′_B {kpb:.3g}", None
    klo, khi = c_lo * min(kpa, kpb), c_hi * max(kpa, kpb)
    if not klo * W <= kb0 - ka0 <= khi * W:
        return False, "the rise is outside [k_lo·W, k_hi·W]", None
    K1, K2, br = curves(ka0, kb0, klo, khi, W)
    D = lb - la
    if not exact_I(K1, br, W) <= D <= exact_I(K2, br, W):
        return False, "Δ is outside [I(K1), I(K2)]", None
    return True, "", (kpa, kpb)


def derive(view, pi, a, b, p_lo_pa, c_lo=0.5, c_hi=2.0, step=0.25, wmax=300.0, scan_hi=40.0, t_lo=250.0, t_hi=1200.0,
           phase_id=None):
    """The join's declared numbers from the sources: the T domain (every 5 K T at which the phase is the one read
    somewhere in [p_lo, p_lo + scan_hi] GPa), W per T (smallest feasible, `step` GPa), W* = their max, the per-caller
    constant bounds k_lo = c_lo·min K′, k_hi = c_hi·max K′ over the domain at W*, and W*'s feasibility at every T with
    those bounds. → dict for the record, or raises ValueError naming the failing T."""
    p_lo = p_lo_pa / GPA
    pid = phase_id or view.phases[pi].id
    dom = [float(t) for t in range(int(t_lo), int(t_hi), 5)
           if any(view.phase_read((p_lo + 0.5 * k) * GPA, float(t)) == pid for k in range(int(scan_hi / 0.5) + 1))]
    if not dom:
        raise ValueError("the phase is read nowhere in the window: no T domain")
    per = {}
    for t in dom:
        W = step
        while W <= wmax and not row_check(view, pi, a, b, p_lo, W, t, c_lo, c_hi)[0]:
            W = round(W + step, 6)
        if W > wmax:
            raise ValueError(f"T {t:g} K: no feasible W up to {wmax} GPa")
        per[t] = W
    Wstar = max(per.values())
    sl = []
    for t in dom:
        ok, why, _det = row_check(view, pi, a, b, p_lo, Wstar, t, c_lo, c_hi)
        if not ok:
            raise ValueError(f"T {t:g} K at W* {Wstar}: {why}")
        sl.append(end_slopes(view, pi, a, b, p_lo, Wstar, t))      # the bounds' slopes at the 1 GPa scale (ed. 3)
    k_lo, k_hi = c_lo * min(min(x) for x in sl), c_hi * max(max(x) for x in sl)
    join = {"between": [a, b], "kind": "k_join", "p_lo": p_lo_pa, "w_star": Wstar * GPA, "k_lo": k_lo, "k_hi": k_hi,
            "t_lo": dom[0], "t_hi": dom[-1]}
    bad = [t for t in dom if isinstance(theta(view, pi, join, t, p_lo_pa), st.Stop)]
    if bad:
        raise ValueError(f"W* {Wstar} GPa infeasible with the constant bounds at T {bad[:5]}")
    return join, {"w_per_t": per, "end_slopes": sl}
