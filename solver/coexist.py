# 공존 구간 훅 — swap 곡선에 착지한 걸음이 T_b(P) 를 따라 읽기 자신의 s 를 보존하며 건너가게 하는 일반 객체 (reg-coexistence §2–§3, 노트 3·4)
"""The coexistence segment's stepper hook (reg-coexistence §2–§3 with post-freeze notes 3–4; Q-P3 (a)).

A `Segment` is built per cut swap curve from side-read callables, so the view stays stateless and a planted analytic
pair of sides can drive it in tests:
    s_side(side, p, t) → s | Stop      the read's s with the curve's side forced (side −1: P < P_b, +1: P > P_b)
    rho_side(side, p, t) → ρ | Stop    the read's ρ with the side forced, the ρ repair bypassed (`side_rho`)
    p_b(t) → P_b | None, t_b(p) → T | None, dpb_dt(t) → dP_b/dT      the curve, as boundary_pressure reads it
    rows_t → the curve's row T (the segment lands each, mapped to P, as a seam)
    ds_model(t) → the rows' signed delta_s at t, or None              disclosed, never carried (note 3 §2)
On the segment T = T_b(P) (algebraic, 68 B2); the lever rule on s gives the new side's fraction
    φ = (s_L − s_old) / (s_new − s_old),   1/ρ = (1 − φ)/ρ_old + φ/ρ_new,
and the exit is s_new(P, T_b(P)) = s_L: the read's own s is conserved (note 3 §2, Δs_read carried, δ = 0)."""
from __future__ import annotations

import bisect
import functools
import math
import types

from solver import rhs as rh, stepper as st


class Segment:
    """One cut swap curve's hook (stepper.Event.coexist)."""

    def __init__(self, name, s_side, rho_side, p_b, t_b, dpb_dt, rows_t=(), ds_model=None, entry_tol=1e-12):
        self.name, self.s_side, self.rho_side = name, s_side, rho_side
        self.p_b, self.t_b, self.dpb_dt = p_b, t_b, dpb_dt
        self.rows_t, self.ds_model, self.entry_tol = tuple(rows_t), ds_model, entry_tol

    # ── entry ────────────────────────────────────────────────────────────────────────────────────────────────────
    def enter(self, m, y):
        """At the landed new-side node: a CoexistToken, or a «sharp» CoexistRecord where no segment exists in the read
        (§2.2: the read's Δs and the curve's slope disagree; a zero-length segment, 68 n2) (note 4 B2″)."""
        p, t = y[1], y[3]
        pb = self.p_b(t)
        if pb is None:
            return st.CoexistRecord("sharp", {"reason": "no_curve"})
        new = 1 if p >= pb else -1
        old = -new
        s_l, s_n = self.s_side(old, p, t), self.s_side(new, p, t)
        if isinstance(s_l, st.Stop) or isinstance(s_n, st.Stop):
            return st.CoexistRecord("sharp", {"reason": "side_read_refused"})
        g0 = s_n - s_l
        if abs(g0) <= self.entry_tol * max(abs(s_l), 1.0):
            return st.CoexistRecord("sharp", {"reason": "zero_length", "ds_read": g0})
        # the exit exists along the walk (P moving away from the old side) only if g moves toward 0 there (§2.2, «The
        # exit exists along increasing P when g moves toward 0»). One probe dp = 1e-6·|P| along the curve: g moving
        # toward 0 is |g2| < |g0|, or g2 past 0 (the exit lies inside the probe: a real segment shorter than dp, not a
        # disagreement). A probe whose T_b(P + dp) is off the curve's stored domain (rows plus reach) is its own named
        # refusal, never read as «toward»; a side read refused at the probe likewise.
        dp = new * 1e-6 * abs(p)
        t2 = self.t_b(p + dp)
        if t2 is None:
            return st.CoexistRecord("sharp", {"reason": "probe_past_curve_end", "ds_read": g0})
        s2 = self.s_side(new, p + dp, t2)
        if s2 is None or isinstance(s2, st.Stop):
            return st.CoexistRecord("sharp", {"reason": "side_read_refused", "ds_read": g0})
        g2 = s2 - s_l
        if not (g2 * g0 < 0.0 or abs(g2) < abs(g0)):
            return st.CoexistRecord("sharp", {"reason": "clapeyron_read", "ds_read": g0})
        dm = self.ds_model(t) if self.ds_model is not None else None
        tok = st.CoexistToken({"curve": self.name, "old": old, "new": new, "s_L": s_l, "ds_read": g0, "ds_model": dm,
               "delta": None if dm is None else g0 - dm, "entry": (m, p, t), "phi_range": [math.inf, -math.inf],
               "rho_jump_entry": None, "exit": None, "rho_jump_exit": None, "projection": None})
        ro = self.rho_side(old, p, t)
        if not isinstance(ro, st.Stop):
            tok["rho_old_entry"] = ro
        return tok

    # ── the segment ──────────────────────────────────────────────────────────────────────────────────────────────
    def _phi_rho(self, tok, p, t):
        s_o, s_n = self.s_side(tok["old"], p, t), self.s_side(tok["new"], p, t)
        if isinstance(s_o, st.Stop):
            return s_o
        if isinstance(s_n, st.Stop):
            return s_n
        phi = 1.0 if s_n == s_o else min(max((tok["s_L"] - s_o) / (s_n - s_o), 0.0), 1.0)
        r_o, r_n = self.rho_side(tok["old"], p, t), self.rho_side(tok["new"], p, t)
        if isinstance(r_o, st.Stop):
            return r_o
        if isinstance(r_n, st.Stop):
            return r_n
        return phi, 1.0 / ((1.0 - phi) / r_o + phi / r_n)

    def rhs(self, tok, f_mat):
        """dy/dm on the segment: make_rhs's shape at the lever-rule ρ, T = T_b(P), dT/dm = dP/dm / (dP_b/dT)."""
        def f(m, y):
            r, p = y[0], y[1]
            if r <= 0.0:
                return st.Stop("centre_crossed", {"m": m, "r": r})
            t = self.t_b(p)
            if t is None:
                return st.Stop("coexist_unfinished", {"curve": self.name, "m": m, "P": p, "T": y[3]})
            got = self._phi_rho(tok, p, t)
            if isinstance(got, st.Stop):
                return got
            phi, rho = got
            pr = tok["phi_range"]
            pr[0], pr[1] = min(pr[0], phi), max(pr[1], phi)
            drdm = 1.0 / (rh.FOUR_PI * r * r * rho)
            dpdm = -rh.G * m / (rh.FOUR_PI * r ** 4)
            dtdm = dpdm / self.dpb_dt(t)
            k = f_mat(m, (r, p, t, t) + tuple(y[4:]))       # the quadratures' own terms (I, V_p) at the segment's state
            if isinstance(k, st.Stop):
                vp = 0.0
                di = -2.0 / 3.0 * r * r
            else:
                di = k[4]
                vp = k[5] * (drdm / k[0]) if k[0] else 0.0
            return (drdm, dpdm, dtdm, dtdm, di, vp) + tuple(0.0 for _ in y[6:])
        return f

    def exit_g(self, tok):
        """g = s_new(P, T_b(P)) − s_L (the read's own new-side s back at the entry s), landed as an event."""
        def g(m, y):
            t = self.t_b(y[1])
            if t is None:
                return None
            s_n = self.s_side(tok["new"], y[1], t)
            return None if isinstance(s_n, st.Stop) else s_n - tok["s_L"]
        return g

    def exit_scale(self, tok):
        """s's own magnitude: the landing tolerance event_tol·|s_L| (~2.5e-9 J/kg/K, ~3e-9 K) sits above s's rounding
        at T_b(P); |Δs| alone (~6e-12) is below it, and Mars's first declared solve chattered at the exit."""
        return max(abs(tok["ds_read"]), abs(tok["s_L"]), 1.0)

    def row_events(self, tok):
        """The curve's row T, mapped to P, ahead of the entry: seams of the segment (dP_b/dT jumps there; §3.2)."""
        _m, p0, _t = tok["entry"]
        out = []
        for k, t_k in enumerate(self.rows_t):
            pk = self.p_b(t_k)
            if pk is not None and tok["new"] * (pk - p0) > 0.0:
                out.append(st.Event(f"coexist-row:{self.name}:{k}", (lambda m, y, pk=pk: y[1] - pk), scale=abs(pk),
                                    terminal=False, seam=True, component=1))
        return out

    def note_entry(self, tok, m, y, k_mat):
        """r2 v3 / n1: ρ_read, the material's own read at the landed node (repair applied), beside side_rho's."""
        tok["rho_read_entry"] = 1.0 / (rh.FOUR_PI * y[0] * y[0] * k_mat[0]) if k_mat and k_mat[0] else None

    def note_exit(self, tok, m, y, k_mat):
        tok["rho_read_exit"] = 1.0 / (rh.FOUR_PI * y[0] * y[0] * k_mat[0]) if k_mat and k_mat[0] else None

    def project(self, tok, y):
        """At the exit: T and T_ad onto T_b(P), one recorded projection (≤ the step tolerance)."""
        t = self.t_b(y[1])
        if t is None:
            return y
        tok["projection"] = (y[3] - t, y[2] - t)
        tok["exit"] = (y[1], t)
        rn = self.rho_side(tok["new"], y[1], t)
        if not isinstance(rn, st.Stop):
            tok["rho_new_exit"] = rn
        return (y[0], y[1], t, t) + tuple(y[4:])


class GibbsLine:
    """Liquid → solid where two phases of one library have equal G (design note 7): T_b(P) and P_b(T) by Newton, from a
    polynomial through a few solved nodes, to TOL. The answer depends on P or T alone, never on where a walk came from (55 B1).
    Past the top pressure P_TOP·p_top the line is held there: a stage beyond the joint is re-stepped, never kept."""
    TOL, NODES, P_TOP, FAR = 1e-10, 24, 1.03, 0.01
    DT = 0.02          # K, the node slopes' difference

    def __init__(self, liq, sol, t_min, p_top):
        self.liq, self.sol, self.t_min, self.p_top, self._memo = liq, sol, t_min, p_top, {}
        self.p_cap = min(self.P_TOP * p_top, liq.p_max, sol.p_max)

    def side(self, side, p, t):
        """The library's own state of one phase, or None outside its range."""
        from solver import material_library as ml
        key = (side, p, t)
        if key not in self._memo:
            if len(self._memo) >= 64:
                self._memo.clear()
            try:
                self._memo[key] = (self.liq if side < 0 else self.sol).library.at(min(p, self.p_cap), t)
            except (ml.LibraryOutOfRange, ValueError):
                return None
        return self._memo[key]

    def _gap(self, p, t):
        """(G_s − G_l, v_s − v_l, s_s − s_l), or None."""
        a, b = self.side(-1, p, t), self.side(1, p, t)
        if a is None or b is None:
            return None
        for side, x in ((-1, a), (1, b)):                               # a joined state without its own G would mix surfaces
            if "v_g" in x and ("g_j" not in x or side > 0):
                raise ValueError(f"{(self.liq if side < 0 else self.sol).id}: joined liquid state without g_j on side {side}")
        if "g_w" in a:                                                  # slot 2-b: a solution meets ice on its solvent's surface
            from solver import material_library as ml
            g, v, s = ml.solvent_gvs(a)
            return b["g"] - g, 1.0 / b["rho"] - v, b["s"] - s
        if "g_j" in a:                                                  # 2-41 (iii): the joined surface's own G, v, s
            return b["g"] - a["g_j"], 1.0 / b["rho"] - 1.0 / a["rho"], b["s"] - a["s"]
        return b["g"] - a["g"], 1.0 / b["rho"] - 1.0 / a["rho"], b["s"] - a["s"]

    def _newton(self, f, x):
        for _ in range(20):
            d = f(x)
            if d is None or not math.isfinite(d):
                return None
            if abs(d) <= self.TOL * abs(x):             # the point just read: its state is the memo's, not a new read
                return x
            x += d
        return None

    def _t_at(self, p, t):
        def f(x):
            g = self._gap(p, x)
            return None if g is None or g[2] == 0.0 else g[0] / g[2]
        return self._newton(f, t)

    @functools.cached_property
    def _nodes(self):
        """[(P, T_b, dT_b/dP)] up the line, from its low end to the cap."""
        def f(x):
            g = self._gap(x, self.t_min)
            return None if g is None or g[1] == 0.0 else -g[0] / g[1]
        p0, t, out = self._newton(f, 0.3 * self.p_top), self.t_min, []
        if p0 is None:
            raise ValueError(f"{self.liq.id} | {self.sol.id}: no point of equal G at {self.t_min:g} K")
        for k in range(self.NODES + 1):
            p = p0 + (self.p_cap - p0) * k / self.NODES
            t = self._t_at(p, t if not out else out[-1][1] + out[-1][2] * (p - out[-1][0]))
            if t is None:
                raise ValueError(f"{self.liq.id} | {self.sol.id}: the line of equal G is lost at {p:g} Pa")
            up, dn = self._gap(p, t + self.DT), self._gap(p, t - self.DT)       # Δs from G itself: the library's own s of
            if up is None or dn is None:                                        # ice VI is off −∂G/∂T by up to 0.2 J/kg/K
                raise ValueError(f"{self.liq.id} | {self.sol.id}: no slope at {p:g} Pa")      # below its T knots
            out.append((p, t, -self._gap(p, t)[1] * 2.0 * self.DT / (up[0] - dn[0])))
        return out

    def _guess(self, x, i):
        """(value, slope) of the polynomial through four nodes' values and slopes: T at P (i = 0) or P at T (i = 1)."""
        n, j = self._nodes, 1 - i
        k = min(max(bisect.bisect_right([a[i] for a in n], x) - 2, 0), len(n) - 4)
        at = [a for a in n[k:k + 4] for _ in (0, 1)]                              # each node twice: Newton's form
        z = [a[i] for a in at]
        d = [a[j] for a in at]
        out = [d[0]]
        for m in range(1, 8):
            d = [(at[q][2] if i == 0 else 1.0 / at[q][2]) if z[q + m] == z[q] else (d[q + 1] - d[q]) / (z[q + m] - z[q])
                 for q in range(8 - m)]
            out.append(d[0])
        got, der = out[7], 0.0
        for m in range(6, -1, -1):
            got, der = out[m] + (x - z[m]) * got, got + (x - z[m]) * der
        return got, der

    def t_b(self, p):
        p = min(p, self.p_cap)
        return None if p < self._nodes[0][0] * (1.0 - 1e-9) else self._t_at(p, self._guess(p, 0)[0])

    @functools.cached_property
    def t_top(self):
        """T where the line reaches the joint's pressure."""
        return self.t_b(self.p_top)

    def p_b(self, t, p=None):
        """P_b(T). A column at `p`, more than FAR·p_top short of the line, gets that polynomial's value: only which side it
        is on is asked there, and it is within 1e-5·p_top."""
        if not self.t_min <= t <= self._nodes[-1][1]:
            return None
        x0 = self._guess(t, 1)[0]
        if p is not None and p < x0 - self.FAR * self.p_top:
            return x0

        def f(x):
            g = self._gap(x, t)
            return None if g is None or g[1] == 0.0 else -g[0] / g[1]
        x = self._newton(f, x0)
        return None if x is None else x + f(x)          # the landing asks P_b to 4e-12: the last step is taken too

    def slope(self, t):
        """dP_b/dT of the line itself."""
        return self._guess(t, 1)[1]


class MeltSegment:
    """One melting transition crossed with its latent heat (design note 6, impl note 10): liquid → solid, inward only.
    - The solid's s is tied to the liquid's on the curve by Clapeyron at every P: s_sol = s_liq + (v_sol − v_liq)·dP_b/dT.
    - The liquid is read in one phase for the whole segment, the group's deepest (a joined liquid is one surface whichever
      of its ids is asked: design note 8); the solid as the record reads it.
    - The curve is read on one branch, continued smoothly past its kink until the kink's row has landed. The branch held
      belongs to the segment's token (55 B1), never to this hook: a view's hooks serve many passes.
    - `lead` (design note 7): a library leg below the curve's start, liquid → a lower solid on one Gibbs source, held as
      branch −1. At the curve's start P the column goes over to branch 0 with its entropy kept: the same melting, whose
      solid is from there on the curve's."""
    TOL_DS = 3e-9      # the exit's landing tolerance as a share of the entropy step at the entry (the read's noise is 4e-11)

    def __init__(self, name, view, curve, liquids, solid, lead=None):
        self.name, self.view, self.curve, self.liquids, self.solid = name, view, curve, tuple(liquids), solid
        self.liq = max((p for p in view.phases if p.id in self.liquids), key=lambda p: p.p_max)
        self.br = [{k: float(b[k]["value"]) for k in ("p0", "t0", "a", "c")} for b in curve["branches"]]
        self.p_end = self._pb(float(curve["t_max"]["value"]), len(self.br) - 1)
        self.lead, self._last = None, (None, None)
        if lead is not None:
            by_id, (liq, low, c) = {p.id: p for p in view.phases}, lead
            self.lead = GibbsLine(by_id[liq], by_id[low], float(c["t_min"]["value"]), self.br[0]["p0"])
            #: the solid boundary between the two legs' solids: on the lead the lower one's phase is forced up to the joint
            self.quiet = (f"phase:{low}|{solid}",)
    quiet = ()

    def line(self, t, p=None):
        """P_b(T) of the whole line, the event's: the library leg, flat at the joint's P up to the curve's T, the curve.
        `p`: where the column is (GibbsLine.p_b)."""
        if self.lead is None or t >= self.br[0]["t0"]:
            return self.view.boundary_pressure(self.curve, t)
        return self.br[0]["p0"] if t >= self.lead.t_top else self.lead.p_b(t, p)

    # ── the curve on one branch ──────────────────────────────────────────────────────────────────────────────────
    def _pb(self, t, i):
        b = self.br[i]
        return b["p0"] + b["a"] * ((t / b["t0"]) ** b["c"] - 1.0)

    def _tb(self, p, i):
        if i < 0:
            return self.lead.t_b(p)
        b = self.br[i]
        x = (p - b["p0"]) / b["a"] + 1.0
        return None if x <= 0.0 or p > self.p_end else b["t0"] * x ** (1.0 / b["c"])

    def _slope(self, t, i):
        if i < 0:
            return self.lead.slope(t)
        b = self.br[i]
        return b["a"] * b["c"] / b["t0"] * (t / b["t0"]) ** (b["c"] - 1.0)

    # ── the two sides ────────────────────────────────────────────────────────────────────────────────────────────
    def _liquid(self, p, t):
        from solver import material_library as ml
        if self._last[0] == (p, t):                     # a stage asks for s and ρ of one state
            return self._last[1]
        try:
            q = self.liq.library.at(p, t)
            self._last = ((p, t), q)
            return q
        except (ml.LibraryOutOfRange, ValueError) as e:
            return st.Stop("coexist_side_read", {"curve": self.name, "p": p, "t": t, "field": self.liq.id,
                                                 "reason": str(e)})

    def _lead_side(self, side, p, t):
        q = self.lead.side(side, p, t)
        return q if q is not None else st.Stop("coexist_side_read", {
            "curve": self.name, "p": p, "t": t, "field": (self.lead.liq if side < 0 else self.lead.sol).id,
            "reason": "outside its library's range"})

    def rho_side(self, side, p, t, i=0):
        if i < 0:
            q = self._lead_side(side, p, t)
            return q if isinstance(q, st.Stop) else q["rho"]
        if side < 0:
            q = self._liquid(p, t)
            return q if isinstance(q, st.Stop) else q["rho"]
        r = self.view.solid_density(self.solid, p, t)
        if not isinstance(r, st.Stop):
            return r
        return st.Stop("coexist_side_read", {"curve": self.name, "p": p, "t": t, "field": self.solid,
                                             "reason": str(getattr(r.record, "why", r.kind))})

    def s_side(self, side, p, t, i):
        if i < 0:
            q = self._lead_side(side, p, t)
            return q if isinstance(q, st.Stop) else q["s"]
        q = self._liquid(p, t)
        if isinstance(q, st.Stop) or side < 0:
            return q if isinstance(q, st.Stop) else q["s"]
        r = self.rho_side(1, p, t)
        return r if isinstance(r, st.Stop) else q["s"] + (1.0 / r - 1.0 / q["rho"]) * self._slope(t, i)

    def _on(self, tok):
        """The assemblage segment's own walk (rhs, exit's g, projection) over this curve, on the branch the token holds."""
        return Segment(self.name, lambda side, p, t: self.s_side(side, p, t, tok["branch"]),
                       lambda side, p, t: self.rho_side(side, p, t, tok["branch"]),
                       lambda t: self._pb(t, tok["branch"]), lambda p: self._tb(p, tok["branch"]),
                       lambda t: self._slope(t, tok["branch"]))

    def phi(self, tok, p, t):
        """The frozen fraction at a landed or accepted node, on the branch held now."""
        s_l, s_s = self.s_side(-1, p, t, tok["branch"]), self.s_side(1, p, t, tok["branch"])
        return (tok["s_L"] - s_l) / (s_s - s_l)

    # ── the segment ──────────────────────────────────────────────────────────────────────────────────────────────
    def enter_from(self, m, y, g0):
        """At the landed node, coming from the side g0 = P − P_b had before it: a token, or the named refusal (never a
        sharp step: that would drop the latent heat)."""
        p, t = y[1], y[3]
        i = max(k for k, b in enumerate(self.br) if k == 0 or p >= b["p0"])
        t_line = t
        if self.lead is not None and t < self.br[0]["t0"]:
            i, t_line = (-1, t) if t < self.lead.t_top else (0, self.br[0]["t0"])
        s_l, s_s = self.s_side(-1, p, t_line, i), self.s_side(1, p, t_line, i)
        ds = None if isinstance(s_l, st.Stop) or isinstance(s_s, st.Stop) else s_s - s_l
        if t_line != t and ds is not None:              # between the two legs' ends: onto the curve with the entropy kept
            s_l = self.s_side(-1, p, t, -1)
        if not g0 < 0.0 or isinstance(s_l, st.Stop) or isinstance(s_s, st.Stop) or not ds < 0.0:
            at = next((q.id for q in self.view.phases if q.id in self.liquids and q.p_min <= p <= q.p_max), self.liq.id)
            return st.Stop("melting_not_in_phase2", {"material_id": self.view.material_id, "boundary": (at, self.solid),
                                                     "p": p, "t": t})
        return st.CoexistToken({"curve": self.name, "old": -1, "new": 1, "s_L": s_l, "ds_read": ds,
                                "ds_model": None, "delta": None, "entry": (m, p, t), "phi_range": [math.inf, -math.inf],
                                "rho_jump_entry": None, "exit": None, "rho_jump_exit": None, "projection": None,
                                "latent": True, "liquid": self.liq.id, "solid": self.solid, "branch": i, "kinks": [],
                                "lead": self.lead.sol.id if i < 0 else None, "handover": None,
                                "cut": None, "phi_end": None, "exit_m": None})

    def entry_state(self, tok, y):
        """A column that lands between the two legs' ends starts on the curve, at its T."""
        t0 = self.br[0]["t0"]
        if self.lead is None or tok["branch"] != 0 or not y[3] < t0:
            return y
        tok["handover"] = {"p": y[1], "t_below": y[3], "t_above": t0, "phi_below": 0.0, "phi_above": self.phi(tok, y[1], t0)}
        return (y[0], y[1], t0, t0) + tuple(y[4:])

    def row_state(self, tok, name, y):
        """The joint's second node: T on the curve. None at a kink, where T is continuous."""
        if int(name.rsplit(":", 1)[1]) != 0:
            return None
        t0 = self.br[0]["t0"]
        return (y[0], y[1], t0, t0) + tuple(y[4:])

    def rhs(self, tok, _f_mat):
        """Of the material's own f the walk takes the quadratures alone (I, V_p), which need no read of the field: they
        are given here in make_rhs's form, so a stage reads each side once."""
        por = getattr(self.view, "porosity", None)

        def quad(m, y):
            a = rh.FOUR_PI * y[0] * y[0]
            return 1.0, 0.0, 0.0, 0.0, -2.0 / 3.0 * y[0] * y[0], -(por(y[1]) if por is not None else 0.0) * a
        return self._on(tok).rhs(tok, quad)

    def exit_g(self, tok):
        return self._on(tok).exit_g(tok)

    def exit_scale(self, tok):
        """The landing tolerance is event_tol·scale: TOL_DS of the entropy step, above the s read's noise (impl note 10)."""
        return self.TOL_DS * abs(tok["ds_read"]) / st.Options.event_tol

    def row_events(self, tok):
        return [st.Event(f"coexist-row:{self.name}:{k}", (lambda m, y, p=b["p0"]: y[1] - p), scale=b["p0"], terminal=False,
                         seam=True, component=1) for k, b in enumerate(self.br) if k > tok["branch"]]

    def row_exit(self, tok, name, m, y):
        """At the kink's landed node: φ on both sides (P_b's slope steps there), the next branch from here on. True when φ
        passed 1 in the step: the solid then starts at the curve's T, hotter by dt_dropped than s would put it."""
        k = int(name.rsplit(":", 1)[1])
        p, t = self.br[k]["p0"], self.br[k]["t0"]
        t_lo = t if k else self.lead.t_top
        lo = self.phi(tok, p, t_lo)
        tok["branch"] = k
        hi = self.phi(tok, p, t)
        over = hi >= 1.0
        d_t = None
        if over:
            c_p = self.view.solid_cp(self.solid, p, t)
            if not isinstance(c_p, st.Stop):
                d_t = (self.s_side(1, p, t, k) - tok["s_L"]) * t / c_p
            tok["exit_m"], tok["phi_end"] = m, 1.0
        if k:
            tok["kinks"].append({"p": p, "t": t, "phi_below": lo, "phi_above": hi, "dt_dropped": d_t})
        else:
            tok["handover"] = {"p": p, "t_below": t_lo, "t_above": t, "phi_below": lo, "phi_above": hi, "dt_dropped": d_t}
        return over

    def layer_end(self, tok, m, y):
        """The layer ends while the liquid is still freezing: an answer (design note 6 item 5), T and T_ad on the curve."""
        t = self._tb(y[1], tok["branch"])
        tok["cut"], tok["phi_end"] = (y[1], t), self.phi(tok, y[1], t)
        return (y[0], y[1], t, t) + tuple(y[4:])

    def note_exit(self, tok, m, y, k_mat):
        tok["exit_m"], tok["phi_end"] = m, 1.0

    def project(self, tok, y):
        return self._on(tok).project(tok, y)


class SharpOnly:
    """A cut swap with no single-valued T_b(P) (one row, or P_b not monotone in T): the sharp step, named (§2.2's
    fallback), never a silent None."""

    def __init__(self, name, reason):
        self.name, self.reason = name, reason

    def enter(self, m, y):
        return st.CoexistRecord("sharp", {"reason": self.reason})


class CutFinding:
    """A non-swap cut (a cut edge run; note 3 §3, 68 B1): no segment, T continuous; the read's own step in s at the
    crossing is reported as a FINDING for BA. Also a curve end (a row-step seam; note 4 S5, r2 v2) with kind «restart».
    The step is measured on the **unforced** read either side of the cut, s(P_b(1 + ε), T) − s(P_b(1 − ε), T), taken at
    ε and 2ε and extrapolated to ε → 0 (2·d(ε) − d(2ε)), so the read's own slope drops out (r2 R1: a forced side
    read is overridden inside an edge window, which made the first measure vacuous). A side that does not read gives
    ds None with its reason: counted as a FINDING, never as 0."""

    def __init__(self, name, s_at, p_b, kind="finding", eps=1e-7):
        self.name, self.s_at, self.p_b, self.kind, self.eps = name, s_at, p_b, kind, eps

    def step(self, p, t):
        pb = self.p_b(t)
        if pb is None:
            pb = p
        d = []
        for e in (self.eps, 2.0 * self.eps):
            a, b = self.s_at(pb * (1.0 - e), t), self.s_at(pb * (1.0 + e), t)
            if isinstance(a, st.Stop) or isinstance(b, st.Stop):
                return None, f"a side does not read ({(a if isinstance(a, st.Stop) else b).kind})"
            d.append(b - a)
        return 2.0 * d[0] - d[1], None

    def enter(self, m, y):
        ds, why = self.step(y[1], y[3])
        vals = {"ds": ds}
        if why is not None:
            vals["reason"] = why
        return st.CoexistRecord(self.kind, vals)

# ── the assemblage view's side (note 4 S4), outside material_assemblage.py ─────────────────────────────────────────
# material_assemblage.py's git blob is pinned by the records' closure_terms (s-read §3.4's build-time check) and by the
# fall sets' stamp (read_blob), so these readers sit here and use the view's existing reads (s_path with `force`, and
# _read with the ρ repair bypassed as _edge_read does). Every read leaves no note, count, mark or memo on the view.

def _restore(v, n, counts, marks, memo):
    del v.notes[n:]
    v.cut_counts.clear()
    v.cut_counts.update(counts)
    v._marks, v._read_memo = marks, memo


def side_rho(v, p, t, force):
    """ρ of the read at (p, t) with `force` {curve: side}, the ρ repair bypassed (r2 B3: the fall sets were built on the
    unforced read); a Stop when the read refuses."""
    import bisect
    from solver import material_assemblage as ma
    pr = max(p, v.ps[0])
    ia = min(max(bisect.bisect_left(v.ps, pr, 1) - 1, 0), len(v.ps) - 2)
    ib = min(max(bisect.bisect_right(v.ts, t) - 1, 0), len(v.ts) - 2)
    n, counts, marks, memo = len(v.notes), dict(v.cut_counts), v._marks, v._read_memo
    v._in_bridge = True
    try:
        got = v._read(p, t, pr, ma._log(pr), ia, ib, fields=("rho",), force=force)
    except (ma._NoRead, ma.CellMissing):
        got = None
    finally:
        v._in_bridge = False
        _restore(v, n, counts, marks, memo)
    if got is None:
        return st.Stop("coexist_side_read", {"p": p, "t": t, "field": "rho"})
    if isinstance(got, st.Stop):
        return got
    r = float(getattr(got["rho"], "v", got["rho"]))
    k = getattr(v, "density_factor", 1.0)
    if k != 1.0:                         # crust record-route (a2) site 4: the one ρ read that bypasses state (r2 H1)
        r = k * r
    return r


def side_s(v, p, t, force):
    """s of the read at (p, t) with `force` (the s path's value); a Stop when it refuses or its stencil is frozen."""
    n, counts, marks, memo = len(v.notes), dict(v.cut_counts), v._marks, v._read_memo
    try:
        got = v.s_path(p, t, force)
    finally:
        _restore(v, n, counts, marks, memo)
    if got is None:
        return st.Stop("coexist_side_read", {"p": p, "t": t, "field": "s", "reason": "frozen stencil"})
    if isinstance(got, st.Stop):
        return got
    return float(getattr(got, "v", got))


def curve_inverse(v, c):
    """(p_b, t_b, dpb_dt) of a cut curve as boundary_pressure reads it (P_b_ext over its rows and reach), T_b(P) by
    bisection over the curve's T domain; None where P_b is not monotone in T there (no single T_b)."""
    lo, hi = c.t0 - v._reach, c.t1 + v._reach
    ts = [lo + (hi - lo) * k / 64.0 for k in range(65)]
    good = [(t, p) for t, p in ((t, c.p_b_ext(t, v._reach)) for t in ts) if p is not None]
    if len(good) < 2:
        return None
    if len({1 if b[1] > a[1] else -1 if b[1] < a[1] else 0 for a, b in zip(good, good[1:])} - {0}) != 1:
        return None
    t_lo, t_hi = good[0][0], good[-1][0]

    def p_b(t):
        return c.p_b_ext(t, v._reach)

    def t_b(p):
        a, b = t_lo, t_hi
        pa, pb_ = p_b(a), p_b(b)
        if pa is None or pb_ is None or (pa - p) * (pb_ - p) > 0.0:
            return None
        for _ in range(200):
            mid = 0.5 * (a + b)
            pm = p_b(mid)
            if pm is None:
                return None
            if (pm - p) * (pa - p) > 0.0:
                a, pa = mid, pm
            else:
                b = mid
            if not a < 0.5 * (a + b) < b:              # to machine resolution: the exit's g reads s at T_b(P), so a
                break                                   # looser T_b would put noise above the landing tolerance
        return 0.5 * (a + b)

    def dpb_dt(t):
        h = 1e-4
        pa, pb_ = p_b(t - h), p_b(t + h)
        if pa is None or pb_ is None:
            pa, pb_ = p_b(t), p_b(t + h)
            return (pb_ - pa) / h if pa is not None and pb_ is not None else math.nan
        return (pb_ - pa) / (2.0 * h)
    return p_b, t_b, dpb_dt


def view_hook(v, curve, name):
    """The stepper hook of one transitions() curve of an assemblage view (note 4 S4–S5):
    - a cut swap run → Segment (the read's own Δs carried, note 3 §2);
    - a cut edge run → CutFinding «finding» (T continuous, the read's δs for BA; note 3 §3, 68 B1);
    - a row step (a curve end) → CutFinding «restart» (its Δs; r2 v2; the curve dict stays {form, id});
    - a run read across (i ≥ len(_cut)) or any other form → None."""
    form = curve.get("form")
    if not hasattr(v, "_cut"):
        # a view that forwards another's curves (BasalView, review 2 R-M-03): its dT/dP is the overlying read but its ρ
        # is its own, and neither the registration nor note 4 covers a segment there — a cut swap takes the named sharp
        # step; edges and row steps record nothing (reported as a departure with the code)
        ov = getattr(v, "overlying", None)
        if ov is not None and hasattr(ov, "_cut") and form == "assemblage_curve" and curve["id"] < len(ov._cut) \
                and ov._events[curve["id"]].kind == "swap":
            return SharpOnly(name, "basal layer: coexistence segment not built here")
        return None
    if form == "assemblage_row_step":
        c, _k = v._row_steps[curve["id"]]
        return CutFinding(name, (lambda p, t: side_s(v, p, t, None)), (lambda t: v._row_step_p(curve["id"], t)),
                          kind="restart")
    if form != "assemblage_curve" or curve["id"] >= len(v._cut):
        return None
    c = v._events[curve["id"]]

    def s_side(side, p, t):
        return side_s(v, p, t, {c: side})
    if c.kind == "edge":
        return CutFinding(name, (lambda p, t: side_s(v, p, t, None)), lambda t: c.p_b_ext(t, v._reach), kind="finding")
    if c.kind != "swap":
        return None
    inv = curve_inverse(v, c)
    if inv is None:                                   # a single-row run or a P_b not monotone in T: no T_b(P), so no
        return SharpOnly(name, "no T_b: single row or P_b not monotone in T")    # segment — a named sharp step
    p_b, t_b, dpb_dt = inv
    rows = sorted((r["t"], r.get("delta_s")) for r in c.rows)
    ds_rows = [(tt, d) for tt, d in rows if d is not None]

    def ds_model(t):
        if not ds_rows:
            return None
        if t <= ds_rows[0][0]:
            return ds_rows[0][1]
        for (t0, d0), (t1, d1) in zip(ds_rows, ds_rows[1:]):
            if t0 <= t <= t1:
                return d0 + (d1 - d0) * (t - t0) / (t1 - t0)
        return ds_rows[-1][1]
    return Segment(name, s_side, (lambda side, p, t: side_rho(v, p, t, {c: side})), p_b, t_b, dpb_dt,
                   rows_t=[tt for tt, _d in rows], ds_model=ds_model)


def check_table(table):
    """Load checks of an exported assemblage table for the coexistence hooks (note 4 S4, r2 v1 and 68 n; run by the
    registry after material_assemblage.check_table, raising its TableStop, check «coexist»):
    - every cut edge row (an edge-class row not read across) lies in a cut run, so no non-swap cut is left without a
      hook (the FINDING rule and G1's restarts cannot be silently vacuous), and every edge run row is an exported cut
      edge row (r2 R3: both directions);
    - on every cut swap run of two or more rows, each row's signed delta_s agrees with Clapeyron for Δv < 0:
      sign(delta_s) = −sign(dP_b/dT) on its segment (r2 B1′).
    A table without an exported block has no curves and passes."""
    from solver import material_assemblage as ma
    b = table.get("boundaries") or {}
    if b.get("status") != "exported":
        return
    ts = sorted({c["t"] for c in table["cells"]})
    curves = ma.build_curves(b, ts)
    runs = ma._cut_runs(curves)
    in_runs = {id(r) for c in runs for r in c.rows}
    lost = [(c.kind, r["t"], r["p_b"]) for c in curves if c.kind == "edge" for r in c.rows
            if not r["across"] and id(r) not in in_runs]
    if lost:
        raise ma.TableStop(f"coexist_cut_rows: {len(lost)} cut edge row(s) in no cut run, first {lost[0]!r}",
                           check="coexist")
    cut = {(r["t"], r["p_lo"], r["p_hi"]) for r in b.get("rows", ())
           if r["class"] != "swap" and not r.get("node_resolved") and not ma.row_across(r)}
    stray = [(r["t"], r["p_b"]) for c in runs if c.kind == "edge" for r in c.rows
             if (r["t"], r["p_lo"], r["p_hi"]) not in cut]
    if stray:
        raise ma.TableStop(f"coexist_cut_rows: {len(stray)} cut edge run row(s) not an exported cut edge row, first "
                           f"{stray[0]!r}", check="coexist")
    for c in runs:
        if c.kind != "swap" or len(c.rows) < 2:
            continue
        for a, b2 in zip(c.rows, c.rows[1:]):
            if b2["t"] == a["t"]:
                continue
            slope = (b2["p_b"] - a["p_b"]) / (b2["t"] - a["t"])
            for r in (a, b2):
                d = r.get("delta_s")
                if d is not None and slope != 0.0 and d != 0.0 and (d > 0.0) == (slope > 0.0):
                    raise ma.TableStop(f"coexist_clapeyron: swap run at T {r['t']!r} K has delta_s {d!r} of the "
                                       f"curve's slope sign ({slope!r} Pa/K); Clapeyron with Δv < 0 wants the opposite",
                                       check="coexist")



def cut_reason(r):
    """Why an exported edge-class row is cut (row_across's rule, read per reason for r2 R3's census): «gap» (the
    generator's mark), «unsolved» (an edge with delta_rho None), «over_tolerance», «not_converged», «no_edges»; None
    for a row read across. A row with several failing edges takes the first reason in that order."""
    from solver import material_assemblage as ma
    if r.get("node_resolved") or r["class"] == "swap" or ma.row_across(r):
        return None
    if r.get("cut_reason") == "gap":
        return "gap"
    es = r.get("edges") or ()
    if not es:
        return "no_edges"
    for why, bad in (("unsolved", lambda e: e.get("delta_rho") is None),
                     ("over_tolerance", lambda e: e.get("over_tolerance") is not False),
                     ("not_converged", lambda e: not e.get("converged"))):
        if any(bad(e) for e in es):
            return why
    raise AssertionError("row_across and cut_reason disagree")


def cut_census(table):
    """{reason: number of exported cut edge rows} of an assemblage table (r2 R3); {} without an exported block."""
    b = table.get("boundaries") or {}
    out = {}
    if b.get("status") == "exported":
        for r in b.get("rows", ()):
            why = cut_reason(r)
            if why is not None:
                out[why] = out.get(why, 0) + 1
    return out


#: design note 6 item 6: what the choices behind a melting segment are worth (30 % water, R 7600 km), said with the answer
MELT_TIE = "s_solid = s_liquid + (v_solid − v_liquid)·dP_b/dT at every P (Clapeyron on the declared curve)"
MELT_LEAD = "on ice {0}'s leg both entropies are SeaFreeze's own (design note 7)"
MELT_SIZES = types.MappingProxyType({"entropy tied once near the triple point": "R ≤ 0.5 %, base T −17 to +12 %",
              "another published melting line": "R ≤ 0.31 %, base T down to −16 %",
              "another published hot liquid density": "R 0.29–0.68 %, base T +2.7 to +8.6 %"})


def _melt_note(rc, layer):
    """A melting segment's note (impl note 10 item 6). φ comes from landed nodes only (55 B2): phi_range also holds trial
    stages, so φ's range here is 0 at the entry to phi_end."""
    from solver import result
    (_m, p_in, t_in), ex, cut, end = rc["entry"], rc["exit"], rc["cut"], rc["phi_end"]
    p_out, t_out = ex or cut
    how = "all frozen" if ex else f"the layer ends with {end:.3f} of it frozen"
    return result.Note("coexistence_segment", f"melting segment: {rc['curve']}, P {p_in / 1e9:.6g} → {p_out / 1e9:.6g} GPa, "
                       f"T {t_in:.6g} → {t_out:.6g} K, {how}", {
                           "layer": layer, "curve": rc["curve"], "entry_p": p_in, "entry_t": t_in,
                           "exit_p": ex[0] if ex else None, "exit_t": ex[1] if ex else None, "ds_read": rc["ds_read"],
                           "ds_model": None, "delta": None, "phi_min": 0.0, "phi_max": end, "phi_end": end, "cut": cut,
                           "kink": list(rc["kinks"]), "lead": rc.get("lead"), "handover": rc.get("handover"), "projection": rc["projection"], "liquid": rc["liquid"],
                           "entropy_tie": MELT_TIE + (f"; {MELT_LEAD.format(rc['lead'])}" if rc.get("lead") else ""), "choice_sizes": dict(MELT_SIZES)})


def notes_of(records, views):
    """solve's notes from Result.coexist (note 4 S6), and the SWAP_NOTE texts to drop (68 B4, keyed by curve: m2).
    Returns (notes, drop) — drop is a set of (layer id, SWAP_NOTE text prefix) for every curve walked as a segment;
    solve removes a material_declared_note whose (layer, text) starts with one (its own «; latent heat …» tail too)."""
    from solver import material_assemblage as ma, result
    out, drop = [], set()
    for rc in records:
        kind, layer = rc.get("kind"), rc.get("layer")
        if kind == "segment" and rc.get("latent"):
            out.append(_melt_note(rc, layer))
        elif kind == "segment":
            (_m, p_in, t_in), ex = rc["entry"], rc.get("exit")
            p_out, t_out = (ex if ex else (None, None))
            text = (f"coexistence segment (Q-P3 (a)): {rc['curve']}, P {p_in / 1e9:.6g} → "
                    f"{(p_out or float('nan')) / 1e9:.6g} GPa, T {t_in:.6g} → {t_out if t_out is not None else float('nan'):.6g} K")
            out.append(result.Note("coexistence_segment", text, {
                "layer": layer, "curve": rc["curve"], "entry_p": p_in, "entry_t": t_in, "exit_p": p_out,
                "exit_t": t_out, "ds_read": rc.get("ds_read"), "ds_model": rc.get("ds_model"),
                "delta": rc.get("delta"), "phi_min": rc["phi_range"][0], "phi_max": rc["phi_range"][1],
                "rho_old_entry": rc.get("rho_old_entry"), "rho_new_exit": rc.get("rho_new_exit"),
                "projection": rc.get("projection")}))
            v = views.get(layer) if hasattr(views, "get") else None
            i = _run_id(rc["curve"])
            if v is not None and hasattr(v, "_events") and i is not None and i < len(v._events):
                a, b = v._events[i].p_range
                drop.add((layer, f"{ma.SWAP_NOTE}; P {a / 1e9:.4g}–{b / 1e9:.4g} GPa"))
        elif kind == "finding":
            out.append(result.Note("coexistence_cut_finding", f"non-swap cut {rc['curve']}: the read's s steps by "
                                   f"{rc.get('ds')!r} J/kg/K at P {rc['P'] / 1e9:.6g} GPa, T {rc['T']:.6g} K; T kept "
                                   "continuous (a read defect for BA; coexistence note 3 §3)", dict(rc)))
        elif kind == "restart":
            out.append(result.Note("coexistence_restart", f"curve end {rc['curve']}: restart, the read's s steps by "
                                   f"{rc.get('ds')!r} J/kg/K at P {rc['P'] / 1e9:.6g} GPa (no segment)", dict(rc)))
        elif kind == "tjump":                           # reg-coexistence note 6 step 2: a wedge-tip T jump
            out.append(result.Note("coexistence_tjump", f"{rc['curve']}: s-conserving T jump {rc.get('dT')!r} K "
                                   f"({rc.get('from')} → {rc.get('to')}) at P {rc['P'] / 1e9:.6g} GPa, band "
                                   f"{rc.get('band_pa')!r} Pa", dict(rc)))
        elif kind == "sharp":
            out.append(result.Note("coexistence_sharp_step", f"{rc['curve']}: sharp step, no coexistence segment "
                                   f"({rc.get('reason')}) at P {rc['P'] / 1e9:.6g} GPa", dict(rc)))
    return out, drop


def _run_id(event_name):
    """The run index i from an event name «phase:swap<i>:<labels>|…» (events.record_events' naming), else None."""
    import re
    m = re.match(r"phase:(?:swap|edge|node)(\d+):", event_name)
    return int(m.group(1)) if m else None


def filter_notes(notes, records, views):
    """solve's note step (note 4 S6; 68 B4 / m2): the coexistence notes appended, and each walked curve's own SWAP_NOTE
    (a material_declared_note of that layer, its text rebuilt from the curve's P range) dropped; a sharp step's note
    stays."""
    cx_notes, drop = notes_of(records, views)
    kept = [n for n in notes if not (n.kind == "material_declared_note" and any(
        n.fields.get("layer") == lay and str(n.fields.get("text", "")).startswith(pf) for lay, pf in drop))]  # x3-ok: a declared SWAP_NOTE matched to the text rebuilt from the walked curve (68 B4)
    return kept + cx_notes
