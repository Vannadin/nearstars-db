# 가벼운 격자 정식 읽기 — lg_read f3854e70(블록 6 의 읽기)을 solver/ 로 옮긴 것: 스위치는 환경 대신 인자, 기록의 읽기 적재기(파일은 이름으로, halo 는 목록에 있어야, 계약 검사 먼저, 채택 옵션만), band 칸 가장자리 seam 사건 (가벼운 격자 정식 2단계)
"""GridRead: the read over a plain (ln P, T) grid of equilibrium nodes (owner 11-30 «세 번째 길»).

Formal step 2 (light grid → formal, registration step2-registration.md): this is c8's lg_read.py blob f3854e70 moved under
solver/. Its values are unchanged. The LG_* switches are keyword arguments (field_check, frozen_fill, v_limit, min_frag),
never read from the environment; `load_read` is a record's loader (files by name, listed halo only, light_contract first,
only the adopted read); `events(2)` returns the band-cell edge seam events of c8's lg_solve_side (LG_SIDE=1, block 6).
The switch names in the text below (LG_FIELD_CHECK=9 etc.) are those arguments' former environment names.


- A **field** is a 4-connected set of ok nodes (status 0) with one key (eq_pure.key_of(spec), copies counted).
- Per field, s and V are each a C² interpolating bicubic spline (scipy RectBivariateSpline, kx = ky = 3, s = 0) over the
  field's node box grown by HALO nodes. Values in the box: the field's own nodes, then the halo's metastable continuation of
  the field's key (the fixed re-solve of that key at the node) within Chebyshev distance HALO of the field, then a
  linear extrapolation fill for what is left (counted per field as `filled`).
- Derived as the smooth design's S/V form (proto/fast.py derived_sv): c_P = T ∂s/∂T, ∂V/∂T, ∂V/∂P = (∂V/∂ln P) / P,
  ρ = 1/V, α = (∂V/∂T)/V, K_T = −V/(∂V/∂P), dT/dP|_s = T (∂V/∂T) / c_P; «maxwell» = (∂s/∂P) + (∂V/∂T) (zero if exact).
- A **field cell** (all four corners in one field) is served from that field's splines, grade «field».
- A **band cell** (corners in more than one field) is served as Σ_F w_F(u, v)·(s_F, V_F), w_F = Σ over F's corners of
  S(u_c) S(v_c), S(u) = 3u² − 2u³ (C¹ across cell edges; w is 1 on an edge whose two corners are one field), with the
  derivatives of w carried into ∂s and ∂V: grade «band». A latent heat across a swap boundary becomes a spread excess in c_P
  and dT/dP inside the band; ∫ c_P/T dT across it equals the blended Δs.
- band_mode «hermite»: the band cell is a bicubic Hermite patch of s and V from its four corners' own data — each corner's
  value, ∂/∂T, ∂/∂ln P and ∂²/∂T∂ln P from the spline of the field that holds that corner, at the corner (a node of that
  field, where the spline is exact). No continuation is used. C¹ against the neighbouring field cells (a bicubic spline
  restricted to a cell edge is the cubic Hermite of its end data); a jump in s between corners is spread over the cell with
  ∫ ∂s = Δs kept. Derived as in the field cells.
- LG_V_LIMIT=1 (off by default; Mars 11-30, where the plain patch gave ∂V/∂P > 0 at the 410): the corners' ln-P slopes of V in
  a band cell are limited by Fritsch–Carlson along each T row (sign to the row's V difference, α² + β² ≤ 9), and the mixed
  slope of a limited corner is set to 0. V is then monotone in ln P along both rows; C¹ against field cells is lost only where
  it acts (counted «band_v_limited»).
- band_mode «bilin-sall» (directing 11-30, §6.7): in a band cell s and V are bilinear in (ln P, T) from the four corners' stored
  VALUES only (no corner slopes, no cross terms); dT/dP = −(∂s/∂P)/(∂s/∂T) as «hermite-sall», which it also is in field cells.
  ∂V/∂P < 0 and c_P > 0 hold whenever the stored corner values are monotone along the cell's rows and columns; α's sign is the
  stored T edges' sign. α and K_T are piecewise constant in u or v, C⁻¹ at band-cell edges; s and V are C⁰ between band cells but
  jump against a field cell by the field spline's curvature along the shared edge (measured, lg_bilin_cells).
  LG_MIN_FRAG=N (with bilin-sall only; off by default): a cell whose four corners are one field of ≤ N nodes is read as a band
  cell (counted «band_small_field»).
  LG_FIELD_CHECK (owner 12-02: =9 is the default under bilin-sall; 0 turns it off, 1 picks the 3 × 3 check; under any other
  band mode it is off unless set, and a set 1 or 9 is refused there). LG_FIELD_CHECK=1 (directing 12-01 A): a field cell whose field
  spline has a wrong sign at any of its 3 × 3 corner / edge-midpoint / centre points (∂V/∂ln P ≥ 0, ∂s/∂T ≤ 0, or ∂V/∂T against
  both stored T edges where they share a sign) is read bilinear from its stored corner values like a band cell, graded «field»
  with «field_bilinear» set (counted «field_bilinear»). The wrong signs come from sliver fields (1–2 nodes across, box mostly
  linear fill) and from near-flat V at low P (lg_field_defect).
  LG_FIELD_CHECK=9 (the default; directing 12-02 variant, adopted by the owner 12-02): the same rule on a 9 × 9 lattice of each cell (corners, edges and
  centre included), and the switched cells graded «band» (declared lower grade, field «band:<label>», counted «band» and
  «field_bilinear»), so their edges are band-cell edges.
- band_mode «ratq-sall» (directing 12-01, §6.7 second column; the owner's point that a free handle length can always be made
  monotone): on each of a band cell's two T rows, V and s along ln P are the C¹ monotone rational quadratic of Gregory &
  Delbourgo (1982): f = f0 + (f1 − f0)·[Δt² + d0 t(1 − t)] / [Δ + (d0 + d1 − 2Δ) t(1 − t)], Δ the row secant, d0, d1 the end slopes,
  monotone for any end slopes of Δ's sign. The end slope at a corner is its own field's spline slope there when it has Δ's
  sign, else the secant (counted «ratq_fallback», per corner and quantity). Linear in T between the two rows; dT/dP from s as
  «hermite-sall», which it also is in field cells. ∂V/∂ln P equals the corner field's slope at the nodes (no fallback), so K_T is
  C⁰ across ln-P edges at the nodes; between rows it is linear in T against the field's spline, and c_P is C⁻¹ at T rows.
- band_mode «property» (the alternative): each corner field's own derived ρ, dT/dP, c_P, α, K_T, s at the point are
  blended with the same weights (values only; C¹ across cell edges since S′ = 0 there). Robust where the continuations are
  only approximate (failed halo re-solves filled by extrapolation), but it carries no latent heat: a jump in s across the band
  is not spread into c_P or dT/dP. The default «potential» blend keeps the integrated jump but needs continuations that agree
  to better than the cell's ΔV (≈ 0.2 % of V at 1 GPa on a 0.05 ln-P cell), or ∂V/∂P changes sign.
- A cell with a frozen corner (status 1, below the freeze line, or 4, certified but frozen by note 28 (e): never served from
  its own values, directing (i) 11-30) is delegated, as RecordRead delegates below its freeze line
  (post-freeze note 15), to the engine's shipped table view of the layer when one is attached (`with_delegate`): grade
  «delegated», ρ and dT/dP from that view; so is a cell whose other corners are failed (status 2) beside it (c8 11-30, dmm 0.025). Otherwise, and for any other corner not ok, the cell is refused «invalid_state»; outside the axes «extent», except below the
  grid's first P (the surface, P = 0), which is served at that P and flagged «p_clamped» (as RecordRead clamps to its p_min).
- LG_FROZEN_FILL (directing 12-02; a measurement behind a switch, off by default). «held»: a cell with a held corner (status 5, ea's
  held last-good cold state per column, the shipped table's construction) whose four corners are all status 0 or 5 is read bilinear
  from them (s and V, the s form, as bilin-sall), graded «frozen» (its own declared lower grade, counted apart from band), before
  the delegate. «status4-compare»: the same with status 4 in place of 5, a comparison lane only (status 4 is node.node's own low-T
  equilibrium, which the owner rejected for the cold region on 11-12; directing dropped it as a fill 12-02). Any other corner (1,
  2, or the other lane's code) is delegated or refused as before. Off ("" or "0"), status 5 is delegated like 1 and 4. Any other
  value is refused at load (the bare «1» of §6.18 too, so a script written for the status-4 fill cannot silently read held).
  Under «held», dT/dP is not the s form: each column holds its own source state, so s jumps between columns (ea 12-02); it is
  bilinear in the corners' own dT/dP, ea's `dtdp` (dtdp_s of the held state) at status 5 and the field's s form at status 0. V jumps
  between columns too (c8 12-02, ea's Mac 0.05 grids: V rises with P across held cells at 8–80 MPa, 293–347 K), so c_P, α and K_T
  are bilinear in the corners' own values as well (ea's `c_p`, `alpha`, `K_T` at status 5, the field's derivatives at status 0);
  only ρ and s come from the bilinear s and V. A corner whose four values are not all finite, or whose c_P or K_T ≤ 0, refuses the cell.
  On a grid with ea's eq_* arrays (12-02; the shipped equilibrium dT/dP, c_P, α, K_T), a status-0 corner of a held cell reads
  them instead of the field (a NaN there refuses); fix_* and eq_band are not read.
  A held read in a cell whose corners do not share one assemblage key is served, flagged «held_mixed» and counted «frozen_mixed»
  as well as «frozen» (directing 12-02 item 4: the shipped view blends such steps in P, this read does not). On an
  ea --held grid every node at or below a column's first frozen node is 5 (former 0, 2 and 4 too); status 4 then does not appear.
- events() is empty: no curves, no folds, no tagged swap events (the trial has no fold seam)."""
import bisect, json, math, os
from types import MappingProxyType
import numpy as np
from scipy import ndimage
from scipy.interpolate import RectBivariateSpline

HALO = 3
FROZEN = (1, 4, 5)   # status 1 frozen; status 4 «certified, frozen by note 28 (e)» (ea, PC grids on): measurement only, delegated like 1 (directing (i)); 5 held (below)
HELD = 5             # ea's held last-good cold state per column (directing 12-02), served only under LG_FROZEN_FILL=held
FILL_MODES = MappingProxyType({"held": (0, HELD), "status4-compare": (0, 4)})
HELD_PROPS = ("c_p", "alpha", "K_T")   # stored at status 5 by ea's --held build (split.props of the held state)
EQ_KEYS = ("eq_dtdp", "eq_c_p", "eq_alpha", "eq_K_T")   # ea's status-0 corner values of held cells, the shipped equilibrium ones (same order as a corner's q)


class ReadRefusal(Exception):
    def __init__(self, kind, why):
        super().__init__(why); self.kind = kind


def _smooth(u): return u * u * (3.0 - 2.0 * u), 6.0 * u * (1.0 - u)


def _ratq(f0, f1, d0, d1, h, t):
    """Gregory & Delbourgo (1982) C¹ rational quadratic on [0, h] at t ∈ [0, 1]: (value, d/dx). Monotone when d0, d1 have the
    secant's sign; a zero secant gives the constant."""
    D = (f1 - f0) / h
    if D == 0.0: return f0, 0.0
    q = t * (1.0 - t); den = D + (d0 + d1 - 2.0 * D) * q
    val = f0 + (f1 - f0) * (D * t * t + d0 * q) / den
    der = D * D * (d1 * t * t + 2.0 * D * q + d0 * (1.0 - t) ** 2) / (den * den)
    return val, der


def _lin_rows(a, k):
    """per row, unknown entries beyond the known run extrapolated linearly from its two outermost known values"""
    a = a.copy(); k = k.copy()
    for r in range(a.shape[0]):
        idx = np.nonzero(k[r])[0]
        if len(idx) < 2: continue
        lo, hi = idx[0], idx[-1]
        for j in range(0, lo): a[r, j] = a[r, lo] + (a[r, lo + 1] - a[r, lo]) * (j - lo) if k[r, lo + 1] else a[r, lo]; k[r, j] = True
        for j in range(hi + 1, a.shape[1]): a[r, j] = a[r, hi] + (a[r, hi] - a[r, hi - 1]) * (j - hi) if k[r, hi - 1] else a[r, hi]; k[r, j] = True
    return a, k

def _fill(a, known):
    """fill of the unknown entries of a 2-D array: linear extrapolation along x (rows), then along T (columns), then a
    neighbour mean for what is left (inner holes); returns (array, number of entries filled)"""
    n0 = int((~known).sum()); a, k = _lin_rows(a, known); at, kt = _lin_rows(a.T, k.T); a, k = at.T.copy(), kt.T.copy(); n = 0
    while not k.all():
        s = np.zeros_like(a); c = np.zeros_like(a)
        for di, dj in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.where(k, a, 0.0), (di, dj), (0, 1)); ck = np.roll(k.astype(float), (di, dj), (0, 1))
            if di == 1: sh[0, :] = 0; ck[0, :] = 0
            if di == -1: sh[-1, :] = 0; ck[-1, :] = 0
            if dj == 1: sh[:, 0] = 0; ck[:, 0] = 0
            if dj == -1: sh[:, -1] = 0; ck[:, -1] = 0
            s += sh; c += ck
        new = (~k) & (c > 0)
        if not new.any(): raise ValueError("fill: no known neighbour")
        a[new] = s[new] / c[new]; k = k | new; n += int(new.sum())
    return a, n0


class GridRead:
    def __init__(self, x, T, key, status, s, V, halo=None, labels=None, meta=None, kx=3, band_mode="potential", node_dtdp=None, node_props=None, node_eq=None,
                 field_check=None, frozen_fill=None, v_limit=False, min_frag=0, lower_grade=None):
        self.x = np.asarray(x, float); self.T = np.asarray(T, float)
        # item 3 post-freeze note 4 §3: grid.npz lower_grade (lg-grid-2; 1 a K-graded served node, 2 held from one), or None
        self.lower = None if lower_grade is None else np.asarray(lower_grade)
        self.key = np.asarray(key); self.status = np.asarray(status); self.ok = self.status == 0
        bad = self.ok & ~(np.isfinite(np.asarray(s, float)) & np.isfinite(np.asarray(V, float)) & (np.asarray(V, float) > 0))
        if bad.any():                             # 68 / r2 11-30: status is not trusted for the columns the read uses
            raise ValueError(f"grid: {int(bad.sum())} status-0 nodes with a non-finite s or V, or V ≤ 0 (first at {tuple(int(v) for v in np.argwhere(bad)[0])})")
        badh = (self.status == HELD) & ~(np.isfinite(np.asarray(s, float)) & np.isfinite(np.asarray(V, float)) & (np.asarray(V, float) > 0))
        if badh.any():                            # held nodes are served under LG_FROZEN_FILL=held: the same check as status 0
            raise ValueError(f"grid: {int(badh.sum())} held (status {HELD}) nodes with a non-finite s or V, or V ≤ 0 (first at {tuple(int(v) for v in np.argwhere(badh)[0])})")
        self.labels = labels or {}; self.meta = meta or {}; self.folds = []
        self.s_n, self.V_n = np.asarray(s, float), np.asarray(V, float)      # stored node values (bilin-sall reads only these in band cells)
        nT, nP = self.key.shape
        self.fid = -np.ones((nT, nP), int); self.fields = []
        for k in np.unique(self.key[self.ok]):
            lab, n = ndimage.label((self.key == k) & self.ok)
            for c in range(1, n + 1):
                self.fid[lab == c] = len(self.fields); self.fields.append({"key": int(k), "nodes": int((lab == c).sum())})
        hz = {}                                   # key → {(iT, iP): (s, V)} of ok re-solves
        if halo is not None:
            for iT, iP, k, st, hs, hv in zip(halo["iT"], halo["iP"], halo["key"], halo["status"], halo["s"], halo["V"]):
                if st == 0:
                    if not (math.isfinite(float(hs)) and math.isfinite(float(hv)) and float(hv) > 0):   # 68 11-30: no silent fill of a bad pad
                        raise ValueError(f"grid: halo status-0 entry ({int(iT)}, {int(iP)}, key {int(k)}) with a non-finite s or V, or V ≤ 0")
                    hz.setdefault(int(k), {})[(int(iT), int(iP))] = (float(hs), float(hv))
        st8 = np.ones((3, 3), bool)
        for f, fd in enumerate(self.fields):
            own = self.fid == f; rows, cols = np.nonzero(own)
            i0, i1 = max(rows.min() - HALO, 0), min(rows.max() + HALO, nT - 1); j0, j1 = max(cols.min() - HALO, 0), min(cols.max() + HALO, nP - 1)
            while i1 - i0 < 3 and (i0 > 0 or i1 < nT - 1): i0, i1 = max(i0 - 1, 0), min(i1 + 1, nT - 1)
            while j1 - j0 < 3 and (j0 > 0 or j1 < nP - 1): j0, j1 = max(j0 - 1, 0), min(j1 + 1, nP - 1)
            near = ndimage.binary_dilation(own, st8, iterations=HALO)[i0:i1 + 1, j0:j1 + 1]
            o = own[i0:i1 + 1, j0:j1 + 1]; S = np.where(o, s[i0:i1 + 1, j0:j1 + 1], np.nan); W = np.where(o, V[i0:i1 + 1, j0:j1 + 1], np.nan)
            same = (self.key[i0:i1 + 1, j0:j1 + 1] == fd["key"]) & self.ok[i0:i1 + 1, j0:j1 + 1] & ~o & near   # the key's own values elsewhere
            S[same] = s[i0:i1 + 1, j0:j1 + 1][same]; W[same] = V[i0:i1 + 1, j0:j1 + 1][same]
            nh = 0
            for (iT, iP), (hs, hv) in hz.get(fd["key"], {}).items():
                if i0 <= iT <= i1 and j0 <= iP <= j1 and near[iT - i0, iP - j0] and np.isnan(S[iT - i0, iP - j0]):
                    S[iT - i0, iP - j0] = hs; W[iT - i0, iP - j0] = hv; nh += 1
            kn = ~np.isnan(S); S, nf = _fill(np.nan_to_num(S), kn); W, _ = _fill(np.nan_to_num(W), kn)
            k_T, k_x = min(kx, i1 - i0), min(kx, j1 - j0)
            fd.update(box=(i0, i1, j0, j1), halo_used=nh, filled=nf,
                      s=RectBivariateSpline(self.T[i0:i1 + 1], self.x[j0:j1 + 1], S, kx=k_T, ky=k_x, s=0),
                      V=RectBivariateSpline(self.T[i0:i1 + 1], self.x[j0:j1 + 1], W, kx=k_T, ky=k_x, s=0))
        self.counts = {"field": 0, "band": 0, "refused": 0}; self.band_mode = band_mode
        if not isinstance(v_limit, bool): raise ValueError(f"v_limit is True or False, got {v_limit!r}")
        self.v_limit = v_limit                                  # Fritsch–Carlson on the band patch's V slopes in ln P (off by default)
        if isinstance(min_frag, bool) or not isinstance(min_frag, int) or min_frag < 0: raise ValueError(f"min_frag is an int ≥ 0, got {min_frag!r}")
        self.min_frag = min_frag                                # fields of ≤ min_frag nodes read as band (bilin-sall only)
        if self.min_frag and band_mode != "bilin-sall": raise ValueError(f"LG_MIN_FRAG needs band_mode «bilin-sall» (got {band_mode!r})")
        # wrong-sign field cells read bilinear (bilin-sall only). Owner 12-02: =9 is the default under bilin-sall; unset (or empty)
        # means 9 there and off under any other band mode; 0 turns it off, 1 picks the 3 × 3 check for comparison
        fc_ = ("9" if band_mode == "bilin-sall" else "0") if field_check is None else str(field_check); self._fchk = {}
        if fc_ not in ("0", "1", "9"): raise ValueError(f"LG_FIELD_CHECK is 0 (off), 1 (3 × 3, grade field) or 9 (9 × 9, grade band; the bilin-sall default), got {fc_!r}")
        ff_ = "" if frozen_fill is None else frozen_fill                 # directing 12-02: «held» (status 5) or the «status4-compare» lane
        if ff_ not in ("", "0") and ff_ not in FILL_MODES: raise ValueError(f"LG_FROZEN_FILL is held or status4-compare (or 0 / unset: off), got {ff_!r}")
        self.frozen_fill = ff_ if ff_ in FILL_MODES else None
        self.dtdp_n = None if node_dtdp is None else np.asarray(node_dtdp, float)   # ea's held grids: dtdp_s of the held state at status-5 nodes
        if self.frozen_fill == "held" and (self.status == HELD).any() and self.dtdp_n is None:
            raise ValueError("LG_FROZEN_FILL=held: the grid has held (status 5) nodes but no dtdp array")
        self.props_n = None if node_props is None else {k: np.asarray(node_props[k], float) for k in HELD_PROPS}   # ea's split.props at status 5
        # ea 12-02 (directing item 5, ruling (b) on r2's HOLD): eq_dtdp / eq_c_p / eq_alpha / eq_K_T, the shipped equilibrium values
        # (dtdp_eq's seven-solve stencil) at the status-0 corners of held cells; when the grid has them, those corners read them
        # instead of the field's derivatives (ea's fix_* fixed-assemblage values and eq_band are not read)
        self.eq_n = None if node_eq is None else {k: np.asarray(node_eq[k], float) for k in EQ_KEYS}
        if self.frozen_fill == "held" and (self.status == HELD).any() and self.props_n is None:
            raise ValueError(f"LG_FROZEN_FILL=held: the grid has held (status 5) nodes but no {'/'.join(HELD_PROPS)} arrays")
        self.field_check = fc_ in ("1", "9"); self.fchk_n = 9 if fc_ == "9" else 3; self.fchk_band = fc_ == "9"
        if self.field_check and band_mode != "bilin-sall": raise ValueError(f"LG_FIELD_CHECK needs band_mode «bilin-sall» (got {band_mode!r})")

    def label(self, f): return self.labels.get(self.fields[f]["key"], str(self.fields[f]["key"]))

    def _wrong_sign(self, f, i, j):
        """LG_FIELD_CHECK (directing 12-01 A; =9: the 9 × 9 lattice, 12-02): does field f's spline have a wrong sign on cell (i, j) at its corners, edge midpoints or
        centre — ∂V/∂ln P ≥ 0, ∂s/∂T ≤ 0, or ∂V/∂T against both stored T edges when they share a sign? Cached per cell."""
        k = (i, j)
        if k not in self._fchk:
            if self.fchk_n == 3: t = np.array([self.T[i], 0.5 * (self.T[i] + self.T[i + 1]), self.T[i + 1]]); x = np.array([self.x[j], 0.5 * (self.x[j] + self.x[j + 1]), self.x[j + 1]])
            else: t = np.linspace(self.T[i], self.T[i + 1], self.fchk_n); x = np.linspace(self.x[j], self.x[j + 1], self.fchk_n)
            fd = self.fields[f]; Vx = fd["V"](t, x, dy=1); VT = fd["V"](t, x, dx=1); sT = fd["s"](t, x, dx=1)
            d0, d1 = self.V_n[i + 1, j] - self.V_n[i, j], self.V_n[i + 1, j + 1] - self.V_n[i, j + 1]
            a = 1.0 if (d0 > 0 and d1 > 0) else (-1.0 if (d0 < 0 and d1 < 0) else 0.0)
            self._fchk[k] = bool((Vx >= 0).any() or (sT <= 0).any() or (a != 0 and (np.sign(VT) == -a).any()))
        return self._fchk[k]

    def _ev(self, f, x, t):
        fd = self.fields[f]; i0, i1, j0, j1 = fd["box"]
        if not (self.T[i0] <= t <= self.T[i1] and self.x[j0] <= x <= self.x[j1]):
            raise ReadRefusal("invalid_state", f"field {self.label(f)} box does not cover ({x:.6f}, {t:.3f})")
        s_, v_ = fd["s"], fd["V"]
        return (s_.ev(t, x), s_.ev(t, x, dx=1), s_.ev(t, x, dy=1), v_.ev(t, x), v_.ev(t, x, dx=1), v_.ev(t, x, dy=1))

    def with_delegate(self, view):
        """a per-layer proxy serving frozen cells from `view` (the engine's shipped table view, state(p, t) → (ρ, dT/dP, notes))"""
        return _Delegating(self, view)

    def state(self, p, t, field=None, pin=None, _delegate=None):
        """The read at (p, t); item 3 note 4 §3 then grades it. A served grid read whose cell has a corner at lower_grade 1
        or 2 carries lower_grade True (the view marks its step, whatever its key). Precedence fallback > frozen > lower >
        band > field: a «field» or «band» read becomes «lower» (field «lower:zero-pinned trace», counted «lower», its own
        grade and field kept as grade_base, field_base); a «frozen» read stays «frozen» and is marked. A read served by the shipped table
        («delegated») reads no grid corner and is not marked, as the view's fallback."""
        d = self._state(p, t, field, pin, _delegate)
        if self.lower is not None and d.get("grade") in ("field", "band", "frozen"):
            i, j = d["cell"]
            if (self.lower[i:i + 2, j:j + 2] != 0).any():
                d["lower_grade"] = True
                if d["grade"] != "frozen":
                    self.counts[d["grade"]] -= 1
                    self.counts["lower"] = self.counts.get("lower", 0) + 1
                    d.update(grade_base=d["grade"], field_base=d["field"], grade="lower", field=LOWER_FIELD)
        return d

    # ── item 3 note 16: entropy in a named cell ────────────────────────────────────────────────────────────────
    def cell_of(self, p, t):
        """(i, j): the T row and P column the read's own lookup gives, as `_state`."""
        x = math.log(max(p, math.exp(self.x[0])))
        return (max(min(int(np.searchsorted(self.T, t, "right")) - 1, len(self.T) - 2), 0),
                max(min(int(np.searchsorted(self.x, x, "right")) - 1, len(self.x) - 2), 0))

    def cell_entropy(self, i, j, p, t):
        """(s, c_p) of cell (i, j)'s own form at (p, t), held inside the cell; None where the cell has no isentrope of its own (frozen,
        delegated, unserved, refused) or does not exist. The same code as every read (`_state`), and no count is left behind."""
        if not (0 <= i < len(self.T) - 1 and 0 <= j < len(self.x) - 1):
            return None
        kept = dict(self.counts)
        try:
            d = self._state(p, t, cell=(i, j))
        except ReadRefusal:
            return None
        finally:
            self.counts.clear(); self.counts.update(kept)
        return (float(d["s"]), float(d["c_p"])) if d.get("grade") in ("field", "band") else None

    def t_of_entropy(self, i, j, p, s0, t):
        """The T strictly inside cell (i, j) where its own s(p, T) = s0, or None. s rises with T inside a cell (c_p > 0, or the read
        refuses), so there is at most one. Newton from `t`, kept in the bracket; ends at a step below 4 ulp of T."""
        a, b = float(self.T[i]), float(self.T[i + 1])
        ends = self.cell_entropy(i, j, p, a), self.cell_entropy(i, j, p, b)
        if None in ends or not ends[0][0] < s0 < ends[1][0]:
            return None
        lo, hi, t = a, b, (t if a < t < b else a + (b - a) * (s0 - ends[0][0]) / (ends[1][0] - ends[0][0]))
        for _ in range(60):
            got = self.cell_entropy(i, j, p, t)
            if got is None:
                return None
            ds = s0 - got[0]
            if ds == 0.0:
                break
            lo, hi = (t, hi) if ds > 0.0 else (lo, t)
            new = t + ds * t / got[1]
            if not lo < new < hi:
                new = 0.5 * (lo + hi)
            if abs(new - t) <= 4.0 * math.ulp(t):
                t = new
                break
            t = new
        return min(max(t, math.nextafter(a, math.inf)), math.nextafter(b, -math.inf))

    def _state(self, p, t, field=None, pin=None, _delegate=None, cell=None):
        if field is not None or pin is not None: raise ReadRefusal("field_unknown", "the trial read serves no forced field")
        if p < 0 or p != p: raise ReadRefusal("p_negative", f"p {p!r}")
        clamped = p < math.exp(self.x[0])                 # below the grid's first P (the surface, P = 0): served at it, flagged
        if clamped: p = math.exp(self.x[0])
        x = math.log(p)
        if not (self.x[0] <= x <= self.x[-1] and self.T[0] <= t <= self.T[-1]):
            raise ReadRefusal("extent", f"({p:.6g} Pa, {t:.3f} K) outside the grid")
        i = min(int(np.searchsorted(self.T, t, "right")) - 1, len(self.T) - 2); j = min(int(np.searchsorted(self.x, x, "right")) - 1, len(self.x) - 2)
        if cell is not None:                              # note 16: the caller names the cell; the state is held inside it
            i, j = cell; t = min(max(t, float(self.T[i])), float(self.T[i + 1])); x = min(max(x, float(self.x[j])), float(self.x[j + 1]))
        cf = (self.fid[i, j], self.fid[i + 1, j], self.fid[i, j + 1], self.fid[i + 1, j + 1])   # (T, x) corners: 00, 10, 01, 11
        if self.frozen_fill and min(cf) < 0:
            st_ = [int(self.status[a, b]) for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))]
            ok_ = FILL_MODES[self.frozen_fill]
            if any(v in FROZEN for v in st_) and all(v in ok_ for v in st_):
                hT = self.T[i + 1] - self.T[i]; hx = self.x[j + 1] - self.x[j]; v = (t - self.T[i]) / hT; u = (x - self.x[j]) / hx
                def bilf(A):
                    a00, a10, a01, a11 = A[i, j], A[i + 1, j], A[i, j + 1], A[i + 1, j + 1]
                    return ((1 - u) * (1 - v) * a00 + (1 - u) * v * a10 + u * (1 - v) * a01 + u * v * a11,
                            ((a10 - a00) * (1 - u) + (a11 - a01) * u) / hT, ((a01 - a00) * (1 - v) + (a11 - a10) * v) / hx)
                (s, sT, sx), (V, VT, Vx) = bilf(self.s_n), bilf(self.V_n)
                if self.frozen_fill != "held":                # counted «frozen» only once served (68 H3 on 5cb4df9f): a refusal counts refused only
                    out = self._derive(s, sT, sx, V, VT, Vx, p, t, f"frozen ({self.frozen_fill}: status-{ok_[1]} corners, bilinear)", "frozen", i, j, clamped, sform=True)
                    self.counts["frozen"] = self.counts.get("frozen", 0) + 1
                    return out
                # held (ea 12-02): each column holds its own source state, so s and V jump between columns and a cell difference across
                # a column edge is no derivative (c8 12-02: V rises with P across 8–80 MPa cells at 293–347 K, dV/dP > 0, K_T < 0).
                # Every derivative quantity is bilinear in the corners' own values: ea's dtdp and split.props at status 5, the field's
                # own (s, V) derivatives at status 0; only ρ and s come from the bilinear s and V
                cq = []
                for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1)):
                    if self.status[a, b] == HELD:
                        q_ = (float(self.dtdp_n[a, b]),) + tuple(float(self.props_n[k][a, b]) for k in HELD_PROPS)
                    elif self.eq_n is not None:           # stored: a NaN here (a corner ea did not write) refuses below
                        q_ = tuple(float(self.eq_n[k][a, b]) for k in EQ_KEYS)
                    else:
                        pb, tb = math.exp(self.x[b]), float(self.T[a])
                        fs_, fsT_, fsx_, fV_, fVT_, fVx_ = (float(z_) for z_ in self._ev(int(self.fid[a, b]), float(self.x[b]), tb))
                        q_ = (-(fsx_ / pb) / fsT_, tb * fsT_, fVT_ / fV_, -fV_ * pb / fVx_)
                    if not all(math.isfinite(z_) for z_ in q_) or not (q_[1] > 0 and q_[3] > 0):
                        self.counts["refused"] += 1; raise ReadRefusal("invalid_state", f"held cell ({i}, {j}): corner ({a}, {b}) dT/dP, c_p, α, K_T {q_}")
                    cq.append(q_)
                w_ = ((1 - u) * (1 - v), (1 - u) * v, u * (1 - v), u * v)
                dtdp_, c_p, alpha_, K_T = (sum(w_[n] * cq[n][m] for n in range(4)) for m in range(4))
                out = {"rho": 1.0 / V, "V": V, "s": s, "c_p": c_p, "alpha": alpha_, "K_T": K_T, "dtdp": dtdp_, "maxwell": float("nan"),
                       "field": "frozen (held: status-5 corners, bilinear)", "grade": "frozen", "cell": (i, j), "p_clamped": clamped,
                       "dtdp_from": "corner dtdp, bilinear", "props_from": "corner c_p, α, K_T, bilinear" + ("; status-0 corners from eq_*" if self.eq_n is not None else "; status-0 corners from the field")}
                # directing 12-02 item 4: served as is, but reported. A held cell whose four corners do not share one assemblage key
                # (the held state's key at 5, the field's at 0) spans an assemblage step, where the shipped view blends in P and this
                # read holds one state per column (dmm 0.810 GPa: −2.16 % against dmm's own table). Counted «frozen_mixed», flagged
                mx_ = len({int(self.key[a, b]) for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))}) > 1
                out["held_mixed"] = mx_
                self.counts["frozen"] = self.counts.get("frozen", 0) + 1
                if mx_: self.counts["frozen_mixed"] = self.counts.get("frozen_mixed", 0) + 1
                return out                    # V > 0 (bilinear of V > 0 nodes, checked at load), c_P and K_T > 0 (bilinear of positive corners)
        if min(cf) < 0 and _delegate is not None and any(self.status[a, b] in FROZEN for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))) \
                and all(self.status[a, b] in (0, 2) + FROZEN for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))):   # a failed node beside the frozen region is never served either (dmm 0.025: cell (11, 345), 475 K, 0.557 GPa, status [4, 4, 2, 4])
            g = _delegate.state(p, t)
            if not isinstance(g, tuple):
                self.counts["refused"] += 1; raise ReadRefusal("invalid_state", f"delegated (frozen) cell ({i}, {j}): shipped view {getattr(g, 'kind', g)}")
            self.counts["delegated"] = self.counts.get("delegated", 0) + 1
            return {"rho": float(g[0]), "dtdp": float(g[1]), "field": "frozen (shipped table read)", "grade": "delegated", "cell": (i, j), "p_clamped": clamped}
        if min(cf) < 0:
            self.counts["refused"] += 1; raise ReadRefusal("unserved", f"cell ({i}, {j}) has a corner not ok (status {[int(self.status[a, b]) for a, b in ((i, j), (i + 1, j), (i, j + 1), (i + 1, j + 1))]})")
        small = self.min_frag and cf[0] == cf[1] == cf[2] == cf[3] and self.fields[cf[0]]["nodes"] <= self.min_frag
        if self.band_mode == "ratq-sall" and not cf[0] == cf[1] == cf[2] == cf[3]:
            hT = self.T[i + 1] - self.T[i]; hx = self.x[j + 1] - self.x[j]; v = (t - self.T[i]) / hT; u = (x - self.x[j]) / hx
            rows = []
            for di in (0, 1):
                tc = self.T[i + di]; r_ = []
                for A, k_ in ((self.s_n, "s"), (self.V_n, "V")):
                    f0, f1 = A[i + di, j], A[i + di, j + 1]; D = (f1 - f0) / hx; d = []
                    for dj, f in ((0, cf[di]), (1, cf[2 + di])):
                        g = float(self.fields[f][k_].ev(tc, self.x[j + dj], dy=1))
                        if D * g > 0 or (D == 0 and g == 0): d.append(g)
                        else: d.append(D); self.counts["ratq_fallback"] = self.counts.get("ratq_fallback", 0) + 1
                    r_.append(_ratq(f0, f1, d[0], d[1], hx, u))
                rows.append(r_)
            (s0, s0x), (V0, V0x) = rows[0]; (s1, s1x), (V1, V1x) = rows[1]
            s = (1 - v) * s0 + v * s1; sT = (s1 - s0) / hT; sx = (1 - v) * s0x + v * s1x
            V = (1 - v) * V0 + v * V1; VT = (V1 - V0) / hT; Vx = (1 - v) * V0x + v * V1x
            fl = "band:" + "|".join(sorted({self.label(f) for f in set(cf)})); self.counts["band"] += 1
            return self._derive(s, sT, sx, V, VT, Vx, p, t, fl, "band", i, j, clamped, True)   # ratq-sall: the s form
        fchk = self.field_check and not small and cf[0] == cf[1] == cf[2] == cf[3] and self._wrong_sign(cf[0], i, j)
        if self.band_mode == "bilin-sall" and (small or fchk or not cf[0] == cf[1] == cf[2] == cf[3]):
            hT = self.T[i + 1] - self.T[i]; hx = self.x[j + 1] - self.x[j]; v = (t - self.T[i]) / hT; u = (x - self.x[j]) / hx
            def bil(A):
                a00, a10, a01, a11 = A[i, j], A[i + 1, j], A[i, j + 1], A[i + 1, j + 1]
                return ((1 - u) * (1 - v) * a00 + (1 - u) * v * a10 + u * (1 - v) * a01 + u * v * a11,
                        ((a10 - a00) * (1 - u) + (a11 - a01) * u) / hT, ((a01 - a00) * (1 - v) + (a11 - a10) * v) / hx)
            (s, sT, sx), (V, VT, Vx) = bil(self.s_n), bil(self.V_n)
            if fchk:                                  # LG_FIELD_CHECK: a field cell read bilinear from its stored values (grade «field»)
                self.counts["field_bilinear"] = self.counts.get("field_bilinear", 0) + 1
                if self.fchk_band:                    # LG_FIELD_CHECK=9: declared lower grade, as a band cell
                    self.counts["band"] += 1
                    return {**self._derive(s, sT, sx, V, VT, Vx, p, t, "band:" + self.label(cf[0]), "band", i, j, clamped, sform=True), "field_bilinear": True}
                self.counts["field"] += 1
                return {**self._derive(s, sT, sx, V, VT, Vx, p, t, self.label(cf[0]), "field", i, j, clamped, sform=True), "field_bilinear": True}
            fl = "band:" + "|".join(sorted({self.label(f) for f in set(cf)})); self.counts["band"] += 1
            if small: self.counts["band_small_field"] = self.counts.get("band_small_field", 0) + 1
            return self._derive(s, sT, sx, V, VT, Vx, p, t, fl, "band", i, j, clamped, sform=True)
        if cf[0] == cf[1] == cf[2] == cf[3]:
            s, sT, sx, V, VT, Vx = self._ev(cf[0], x, t); grade = "field"; fl = self.label(cf[0]); self.counts["field"] += 1
        else:
            hT = self.T[i + 1] - self.T[i]; hx = self.x[j + 1] - self.x[j]; v = (t - self.T[i]) / hT; u = (x - self.x[j]) / hx
            Sv, dSv = _smooth(v); Su, dSu = _smooth(u)
            phi = {(0, 0): ((1 - Sv) * (1 - Su), -dSv * (1 - Su) / hT, -(1 - Sv) * dSu / hx), (1, 0): (Sv * (1 - Su), dSv * (1 - Su) / hT, -Sv * dSu / hx),
                   (0, 1): ((1 - Sv) * Su, -dSv * Su / hT, (1 - Sv) * dSu / hx), (1, 1): (Sv * Su, dSv * Su / hT, Sv * dSu / hx)}
            w = {}
            for c, f in zip(((0, 0), (1, 0), (0, 1), (1, 1)), cf):
                a = w.setdefault(f, [0.0, 0.0, 0.0]); a[0] += phi[c][0]; a[1] += phi[c][1]; a[2] += phi[c][2]
            if self.band_mode.startswith("hermite"):
                s, sT, sx, V, VT, Vx = self._hermite(i, j, cf, x, t)
                grade = "band"; fl = "band:" + "|".join(sorted({self.label(f) for f in set(cf)})); self.counts["band"] += 1
                return self._derive(s, sT, sx, V, VT, Vx, p, t, fl, grade, i, j, clamped, sform=self.band_mode in ("hermite-s", "hermite-sall"))
            if self.band_mode == "property":
                acc = {}
                for f, (wf, _, _) in w.items():
                    fs, fsT, fsx, fV, fVT, fVx = self._ev(f, x, t); cp_ = t * fsT
                    dF = {"rho": 1.0 / fV, "V": fV, "s": fs, "c_p": cp_, "alpha": fVT / fV, "K_T": -fV * p / fVx, "dtdp": t * fVT / cp_}
                    if not (fV > 0 and cp_ > 0 and fVx < 0):
                        self.counts["refused"] += 1; raise ReadRefusal("invalid_state", f"band continuation {self.label(f)} invalid at ({p:.6g} Pa, {t:.3f} K)")
                    for k_, v_ in dF.items(): acc[k_] = acc.get(k_, 0.0) + wf * v_
                self.counts["band"] += 1
                return {**acc, "maxwell": None, "field": "band:" + "|".join(sorted({self.label(f) for f in w})), "grade": "band", "cell": (i, j), "p_clamped": clamped}
            s = sT = sx = V = VT = Vx = 0.0
            for f, (wf, wT, wx) in w.items():
                fs, fsT, fsx, fV, fVT, fVx = self._ev(f, x, t)
                s += wf * fs; sT += wf * fsT + wT * fs; sx += wf * fsx + wx * fs
                V += wf * fV; VT += wf * fVT + wT * fV; Vx += wf * fVx + wx * fV
            grade = "band"; fl = "band:" + "|".join(sorted({self.label(f) for f in w})); self.counts["band"] += 1
        if grade == "field" and self.band_mode in ("hermite-sall", "bilin-sall", "ratq-sall"):
            return self._derive(s, sT, sx, V, VT, Vx, p, t, fl, grade, i, j, clamped, sform=True)
        c_p = t * sT; dVdP = Vx / p
        out = {"rho": 1.0 / V, "V": V, "s": s, "c_p": c_p, "alpha": VT / V, "K_T": -V / dVdP, "dtdp": t * VT / c_p,
               "maxwell": sx / p + VT, "field": fl, "grade": grade, "cell": (i, j), "p_clamped": clamped}
        if not (V > 0 and c_p > 0 and dVdP < 0 and math.isfinite(out["dtdp"])):
            self.counts["refused"] += 1; raise ReadRefusal("invalid_state", f"{fl} at ({p:.6g} Pa, {t:.3f} K): V {V:.4g}, c_p {c_p:.4g}, dV/dP {dVdP:.4g}")
        return out

    def _hermite(self, i, j, cf, x, t):
        """bicubic Hermite of s and V on cell (i, j) from each corner's own field at the corner node"""
        hT = self.T[i + 1] - self.T[i]; hx = self.x[j + 1] - self.x[j]; v = (t - self.T[i]) / hT; u = (x - self.x[j]) / hx
        def basis(z):           # (value basis at 0, slope basis at 0, value basis at 1, slope basis at 1) and their d/dz
            z2, z3 = z * z, z * z * z
            return ((2 * z3 - 3 * z2 + 1, z3 - 2 * z2 + z, -2 * z3 + 3 * z2, z3 - z2), (6 * z2 - 6 * z, 3 * z2 - 4 * z + 1, -6 * z2 + 6 * z, 3 * z2 - 2 * z))
        (Bu, dBu), (Bv, dBv) = basis(u), basis(v)
        out = [0.0] * 6; C = {}
        for (di, dj), f in zip(((0, 0), (1, 0), (0, 1), (1, 1)), cf):
            tc, xc = self.T[i + di], self.x[j + dj]; fd = self.fields[f]
            for k_, spl in enumerate((fd["s"], fd["V"])):
                C[(k_, di, dj)] = [float(spl.ev(tc, xc)), float(spl.ev(tc, xc, dx=1)), float(spl.ev(tc, xc, dy=1)), float(spl.ev(tc, xc, dx=1, dy=1))]
        if self.v_limit:                # LG_V_LIMIT (Mars 11-30): Fritsch–Carlson on V's ln-P slopes along each T row of the cell
            lim = False
            for di in (0, 1):
                a0, a1 = C[(1, di, 0)], C[(1, di, 1)]; d = a1[0] - a0[0]; m0, m1 = a0[2] * hx, a1[2] * hx
                if d == 0.0: n0 = n1 = 0.0
                else:
                    al, be = m0 / d, m1 / d; n0 = 0.0 if al < 0 else m0; n1 = 0.0 if be < 0 else m1
                    r2 = (n0 / d) ** 2 + (n1 / d) ** 2
                    if r2 > 9.0: k = 3.0 / math.sqrt(r2); n0 *= k; n1 *= k
                if (n0, n1) != (m0, m1):
                    lim = True; a0[2], a1[2] = n0 / hx, n1 / hx; a0[3] = a1[3] = 0.0
            if lim: self.counts["band_v_limited"] = self.counts.get("band_v_limited", 0) + 1
        for (di, dj), f in zip(((0, 0), (1, 0), (0, 1), (1, 1)), cf):
            for k_ in (0, 1):
                F, FT, Fx, FTx = C[(k_, di, dj)]
                av, sv = Bv[2 * di], Bv[2 * di + 1]; au, su = Bu[2 * dj], Bu[2 * dj + 1]
                dav, dsv = dBv[2 * di], dBv[2 * di + 1]; dau, dsu = dBu[2 * dj], dBu[2 * dj + 1]
                terms = ((F, av, au), (FT * hT, sv, au), (Fx * hx, av, su), (FTx * hT * hx, sv, su))
                out[3 * k_] += sum(c * a * b for c, a, b in terms)
                out[3 * k_ + 1] += sum(c * da * b for (c, _, b), da in zip(terms, (dav, dsv, dav, dsv))) / hT
                out[3 * k_ + 2] += sum(c * a * db for (c, a, _), db in zip(terms, (dau, dau, dsu, dsu))) / hx
        return out[0], out[1], out[2], out[3], out[4], out[5]

    def _derive(self, s, sT, sx, V, VT, Vx, p, t, fl, grade, i, j, clamped, sform=False):
        """sform (band modes «hermite-s» in band cells, «hermite-sall» everywhere; directing 11-30 item 2): dT/dP|_s from s alone,
        −(∂s/∂P)_T / (∂s/∂T)_P, so the stepper follows the read's own isentrope and s is conserved through the cell by
        construction; otherwise the S/V form T (∂V/∂T) / c_P (the two agree when Maxwell holds)"""
        c_p = t * sT; dVdP = Vx / p
        out = {"rho": 1.0 / V, "V": V, "s": s, "c_p": c_p, "alpha": VT / V, "K_T": -V / dVdP, "dtdp": (-(sx / p) / sT) if sform else t * VT / c_p,
               "maxwell": sx / p + VT, "field": fl, "grade": grade, "cell": (i, j), "p_clamped": clamped}
        if not (V > 0 and c_p > 0 and dVdP < 0 and math.isfinite(out["dtdp"])):
            self.counts["refused"] += 1; raise ReadRefusal("invalid_state", f"{fl} at ({p:.6g} Pa, {t:.3f} K): V {V:.4g}, c_p {c_p:.4g}, dV/dP {dVdP:.4g}")
        return out

    def events(self, t_index=2, conductive=False):
        """Formal step 2 (input item 5): the band-cell edge seam events of c8's lg_solve_side under LG_SIDE=1 with its
        defaults, block 6's setting (LG_SIDE_SWMASK 1: the field_check-9 switched cells are in the mask; LG_SIDE_HOLD off).
        t_index 3 (a lid's own T; item 3's lid-edge registration, 2026-12-24): the same lines at y[3], and the edges of the
        frozen cells with them, since a cold lid reads those and its step control meets their kinks too. One «lgside:c<j>» per ln-P column line with a band cell on
        either side (g = P − P_j, component 1) and one «lgside:r<i>» per T row line (g = y[t_index] − T_i, that component); g is None
        where the line is not a band edge at the state's own row / column. Only the adopted read has them (the driver
        refused any other); built once per read. `conductive` (the lid's T_ad set, read_view passes it): none, no
        density is read at that T."""
        if t_index not in (2, 3) or conductive:
            return ()
        if self.band_mode != "bilin-sall" or self.min_frag or (self.field_check and not self.fchk_band):
            raise ValueError("side events are defined for the adopted read only (bilin-sall, min_frag 0, field_check 9 or 0)")
        got = self.__dict__.setdefault("_side_evs", {})
        if t_index not in got:
            got[t_index] = self._side_events(t_index)
        return got[t_index]

    def _side_events(self, tc=2):
        from solver import stepper as st
        XL, TL = [float(v) for v in self.x], [float(v) for v in self.T]; PL = [math.exp(v) for v in XL]
        f_ = self.fid; nT_, nP_ = f_.shape
        c_ = np.stack([f_[:-1, :-1], f_[1:, :-1], f_[:-1, 1:], f_[1:, 1:]])
        bandc = (c_.min(0) >= 0) & ~(c_ == c_[0]).all(0)                   # cell (i, j) read as a bilin-sall band cell
        if self.field_check:                                                # the switched cells join the mask (SWMASK 1)
            swc = np.zeros_like(bandc); one = (c_.min(0) >= 0) & (c_ == c_[0]).all(0)
            for i_, j_ in zip(*np.nonzero(one)):
                swc[i_, j_] = self._wrong_sign(int(c_[0][i_, j_]), int(i_), int(j_))
            bandc = bandc | swc
        if tc == 3 and self.frozen_fill:                                    # the frozen cells: any corner of a frozen status
            fz = np.isin(self.status, FROZEN)
            bandc = bandc | fz[:-1, :-1] | fz[1:, :-1] | fz[:-1, 1:] | fz[1:, 1:]
        cole = np.zeros((nT_ - 1, nP_), bool); cole[:, 1:-1] = bandc[:, :-1] | bandc[:, 1:]   # column line j at row i
        rowe = np.zeros((nT_, nP_ - 1), bool); rowe[1:-1, :] = bandc[:-1, :] | bandc[1:, :]   # row line i at column j

        def _row(t):                                                        # the read's own lookup (state)
            if not (TL[0] <= t <= TL[-1]): return None
            return min(bisect.bisect_right(TL, t) - 1, nT_ - 2)

        def _col(p):
            if not p > 0: return None
            x = math.log(max(p, PL[0]))
            if x > XL[-1]: return None
            return min(bisect.bisect_right(XL, x) - 1, nP_ - 2)

        def _gcol(j):
            pj, ce = PL[j], cole[:, j].tolist()
            def g(m, y):
                i = _row(y[tc]); return None if i is None or not ce[i] else y[1] - pj
            return g

        def _grow(i):
            ti, re_ = TL[i], rowe[i, :].tolist()
            def g(m, y):
                j = _col(y[1]); return None if j is None or not re_[j] else y[tc] - ti
            return g
        side = lambda v: {"side": True, "line": v}  # not a curve: read_view.note_step (§4.8 curve ends) skips it
        return tuple([st.Event(f"lgside:c{j}", _gcol(j), scale=PL[j], terminal=False, seam=True, component=1, tag=side(PL[j]))
                      for j in range(1, nP_ - 1) if cole[:, j].any()] +
                     [st.Event(f"lgside:r{i}", _grow(i), scale=TL[i], terminal=False, seam=True, component=tc, tag=side(TL[i]))
                      for i in range(1, nT_ - 1) if rowe[i, :].any()])


class _Delegating:
    def __init__(self, grid, view): self.grid, self.view, self.folds = grid, view, []
    def state(self, p, t, field=None, pin=None): return self.grid.state(p, t, field, pin, _delegate=self.view)
    def events(self, t_index=2): return ()


LOWER_FIELD = "lower:zero-pinned trace"       # item 3 note 4 §3: the field of a «lower» read (K's grade, f450dc53)
ADOPTED = MappingProxyType({"band_mode": "bilin-sall", "field_check": 9, "frozen_fill": "held", "v_limit": False, "min_frag": 0})   # block 6 (c8 12-04); a constant, read only by load_read
DATA_FILES = ("grid.json", "grid.npz", "halo.npz", "read-options.json")


def load_grid(d, band_mode="potential", halo=True, *, field_check=None, frozen_fill=None, v_limit=False, min_frag=0, halo_path=None):
    """GridRead from ea's OUT dir: grid.json (header), grid.npz ([nT, nP] arrays and the axes), halo.npz when present (or
    `halo_path`, the listed one). The four read switches are arguments (formal step 2); a comparison lane passes its own."""
    h = json.load(open(os.path.join(d, "grid.json"))); z = np.load(os.path.join(d, "grid.npz"))
    ax = lambda k: z[k] if k in z.files else np.asarray(h[k])
    keys = h.get("keys") or []
    labels = {i: (k.get("label") if isinstance(k, dict) else str(k)) for i, k in enumerate(keys)}
    hp = halo_path or os.path.join(d, "halo.npz"); hz = dict(np.load(hp)) if (halo and os.path.exists(hp)) else None   # halo=False: fill only (ea 11-30: one-sided ends)
    import hashlib                                                  # 68 11-30: every run names the exact grid files it read
    h["files_sha256"] = {n: hashlib.sha256(open(os.path.join(d, n), "rb").read()).hexdigest() for n in ("grid.json", "grid.npz", "halo.npz") if os.path.exists(os.path.join(d, n))}
    return GridRead(ax("lnP"), ax("T"), z["key"], z["status"], z["s"], z["V"], halo=hz, labels=labels, meta=h, band_mode=band_mode,
                    node_dtdp=z["dtdp"] if "dtdp" in z.files else None,
                    lower_grade=z["lower_grade"] if "lower_grade" in z.files else None,   # note 4 §3 (lg-grid-2)
                    node_props={k: z[k] for k in HELD_PROPS} if all(k in z.files for k in HELD_PROPS) else None,
                    node_eq={k: z[k] for k in EQ_KEYS} if all(k in z.files for k in EQ_KEYS) else None,   # ea --held grids carry dtdp (status 5 only)
                    field_check=field_check, frozen_fill=frozen_fill, v_limit=v_limit, min_frag=min_frag)


def load_read(paths):
    """read_view.load's loader entry for a record's `assemblage.read` (formal step 2; input items 6–9): `paths` are the
    listed data files, found by basename — grid.json, grid.npz, read-options.json, and halo.npz when the grid has one —
    all in one directory. Refused (read_view.ReadUnavailable, never a fallback): another or a repeated basename, files in two
    directories, a halo.npz in the directory that is not listed, a grid breaking the light grid contract (light_contract.check,
    rule ids named), an lg-grid-1 grid («contract lg-grid-1: K grade not carried», item 3 note 4 §2), an unknown option, and any option off the adopted read (block 6)."""
    from solver.read_view import ReadUnavailable
    from solver import light_contract
    names = [os.path.basename(p) for p in paths]
    if sorted(set(names)) != sorted(names) or not set(names) <= set(DATA_FILES) or \
            not {"grid.json", "grid.npz", "read-options.json"} <= set(names):
        raise ReadUnavailable("read_files", f"want grid.json, grid.npz, read-options.json (+ halo.npz), got {names}")
    by = dict(zip(names, paths)); d = os.path.dirname(by["grid.json"])
    if len({os.path.dirname(p) for p in paths}) != 1:
        raise ReadUnavailable("read_files", "the listed files are not in one directory")
    if "halo.npz" not in by and os.path.exists(os.path.join(d, "halo.npz")):
        raise ReadUnavailable("unlisted_halo", f"{os.path.join(d, 'halo.npz')} is in the grid directory but not listed")
    bad = light_contract.check(d)
    if bad:
        raise ReadUnavailable("grid_contract", "; ".join(f"{r}: {m}" for r, m in bad[:5]))
    with open(by["grid.json"], encoding="utf-8") as f:   # item 3 note 4 §2: a pre-K-mark grid cannot say which cells are K's
        if json.load(f).get("contract") == "lg-grid-1":
            raise ReadUnavailable("grid_contract", "contract lg-grid-1: K grade not carried")
    with open(by["read-options.json"], encoding="utf-8") as f:
        opts = json.load(f)
    if not isinstance(opts, dict) or set(opts) != set(ADOPTED):       # every switch named, so the stamp names them all
        raise ReadUnavailable("read_options", f"want exactly the options {sorted(ADOPTED)}, got "
                                              f"{sorted(opts) if isinstance(opts, dict) else opts!r}")
    got = dict(opts)
    off = {k: v for k, v in got.items() if not (v == ADOPTED[k] and type(v) is type(ADOPTED[k]))}
    if off:
        raise ReadUnavailable("read_options", f"not the adopted read (block 6): {off}")
    try:                                  # item 3 B4: a grid whose values GridRead refuses (V ≤ 0 or non-finite at a served
        return load_grid(d, band_mode=got["band_mode"], halo="halo.npz" in by, halo_path=by.get("halo.npz"),   # node, held arrays
                         field_check=got["field_check"], frozen_fill=got["frozen_fill"], v_limit=got["v_limit"], min_frag=got["min_frag"])
    except ValueError as e:               # missing) is the record's named refusal, not an engine error (pre-existing, 64 on c2283ca9)
        raise ReadUnavailable("grid_values", str(e)) from e
