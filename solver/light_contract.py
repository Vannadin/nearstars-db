# 가벼운 격자 계약 검사기(lg-grid-1·2, 단계 1·3번 메모 4) — 격자 디렉터리가 파일·배열·코드·단위·값·키·halo·평형 모서리 규칙을 지키는지 읽기만 해서 규칙 id 로 보고; status 2 의 사유 코드(why)도 여기서 정함
"""python -I lg_contract.py check GRID_DIR [--pre-contract]

The light grid's file contract, version «lg-grid-2» (formal/step1-contracts.md §1, r2 CLEAR 4f94570e; item 3 post-freeze
note 4 §2 adds rule L1, K's lower grade). An lg-grid-1 grid still checks as lg-grid-1 (L1 not applied; the production read,
light_read.load_read, refuses it). Reads only. Prints one line per broken rule, «<rule id>: <what>», and «OK <contract>»
(or «OK pre-contract») when none; exit 1 on any. The artifacts copy is pc/ea-kernel/solves/lg_contract.py (8ef34f92).

The shape is grid.json's: a grid whose header lists `keys` is multi-phase (key, G, s and halo.npz required); one without
is single-phase (no halo.npz). Status-5 nodes require a non-empty grid.json `held` (J1), so the held, eq_* and E1 checks
cannot be switched off by the header.
A1 reads grid.json `grid.rows` [a, b] when present: a row slice's T axis starts at T0 + a·dT (block 6's full grids have
rows [0, nT]); lnP always starts at lnP0.

Rule ids: F1 files, A1 axes, A2 dtypes and shapes, C1 codes, U1 units, J1 grid.json keys, V1 values, K1 keys, H1 halo,
L1 lower grade (lg-grid-2 only), E1 equilibrium corners.

--pre-contract (validation only; such a grid is never served): waives grid.json `contract`, the `why` array (derived here
from errors.jsonl instead, with why_code) and the `units` keys T and dtdp.

`why` (status 2 only, else 0): WHY codes below; why_code(text) maps an errors.jsonl / grid_build «why» string to its code.
grid_build imports WHY and why_code from here, so the build and the check share one mapping."""
import json
import math
import os
import sys
from types import MappingProxyType

import numpy as np

CONTRACT = "lg-grid-2"          # item 3 post-freeze note 4 §2: lg-grid-1 + rule L1 (K's lower grade); what grid_build writes
CONTRACTS = ("lg-grid-1", "lg-grid-2")     # an lg-grid-1 grid still checks as lg-grid-1 (L1 not applied); the production read refuses it
LOWER_CODES = frozenset({0, 1, 2})         # note 4 §1: 0 ordinary, 1 a K-graded served node, 2 held from one
WHY = MappingProxyType({1: "skipped by the declared mask", 2: "BandNotEvaluable", 3: "NodeStop", 9: "another exception, named in errors.jsonl"})
STATUS = range(7)
SIDE = frozenset({-1, 0, 1, 9, 127})
STEP = frozenset({0, 1, 10})
HELD_FROM = frozenset({-2, -1, 1, 4})
UNITS = MappingProxyType({"P": "Pa", "T": "K", "V": "m3/kg", "c_p": "J/kg/K", "alpha": "1/K", "K_T": "Pa", "dtdp": "K/Pa"})
UNITS_POT = MappingProxyType({"G": "J/kg", "s": "J/kg/K"})
VALUES = ("V", "c_p", "alpha", "K_T", "dtdp")
POT = ("G", "s")
HELD_ARR = MappingProxyType({"held_src_iT": "i2", "held_from": "i1", **{f"pre_{k}": "f8" for k in ("G", "s", "V", "c_p", "alpha", "K_T")}})
HELD_COL = ("hold_T", "freeze_T")
EQ_F = ("eq_dtdp", "eq_c_p", "eq_alpha", "eq_K_T", "eq_band")
EQ_I = ("eq_side_T", "eq_side_P", "eq_step")
HALO = MappingProxyType({"iT": "i4", "iP": "i4", "key": "i4", "status": "i1", "G": "f8", "s": "f8", "V": "f8"})
JKEYS = ("record", "tier", "grid", "units", "status_codes", "engine", "tool_sha256", "frozen_state", "held", "skip",
         "orphan_census", "column_sweep", "halo_depth")
GKEYS = ("dlnP", "dT", "nP", "nT", "lnP0", "T0", "p_range_pa", "t_range_k")
STAMPS = ("burnman_cpp", "platform", "record_digest", "kernel")


def why_code(text):
    """the `why` code of a status-2 node from its «why» text"""
    t = text or ""
    if t.startswith("skipped: declared mask"):
        return 1
    if t.startswith("BandNotEvaluable"):
        return 2
    if t.startswith("NodeStop"):
        return 3
    return 9


def unit_token(v):
    return str(v).split(",")[0].strip()   # x3-ok: a unit string from grid.json, not a refusal


def why_from_errors(d, status):
    """--pre-contract: `why` derived from errors.jsonl at the grid's status-2 nodes (0 elsewhere; 9 where none is named)"""
    w = np.zeros(status.shape, dtype=np.int8)
    named = {}
    p = os.path.join(d, "errors.jsonl")
    if os.path.exists(p):
        for line in open(p):
            r = json.loads(line)
            named[(r["iT"], r["iP"])] = r.get("why")
    for it, ip in zip(*np.nonzero(status == 2)):
        w[it, ip] = why_code(named.get((int(it), int(ip)))) if (int(it), int(ip)) in named else 9
    return w


def check(d, pre=False):
    """[(rule id, message)] for grid directory d"""
    bad = []

    def b(rule, msg):
        bad.append((rule, msg))
    for f in ("grid.npz", "grid.json"):
        if not os.path.exists(os.path.join(d, f)):
            b("F1", f"{f} missing")
    if bad:
        return bad
    z = np.load(os.path.join(d, "grid.npz"))
    try:
        j = json.load(open(os.path.join(d, "grid.json")))
    except ValueError as e:
        return [("J1", f"grid.json unreadable: {e}")]
    A = {k: z[k] for k in z.files}
    multi = isinstance(j.get("keys"), list)          # the shape is the header's, never the arrays' (r2 H1 on 07f82f61)
    held = bool(j.get("held"))
    if multi and not os.path.exists(os.path.join(d, "halo.npz")):
        b("F1", "halo.npz missing on a multi-phase grid")
    if not multi and os.path.exists(os.path.join(d, "halo.npz")):
        b("F1", "halo.npz present on a single-phase grid (grid.json lists no keys)")
    # J1
    for k in (() if pre else ("contract",)) + JKEYS:
        if k not in j:
            b("J1", f"grid.json key {k} missing")
    if not pre and "contract" in j and j["contract"] not in CONTRACTS:
        b("J1", f"contract {j['contract']!r} is not one of {CONTRACTS}")
    g = j.get("grid") or {}
    for k in GKEYS:
        if k not in g:
            b("J1", f"grid.{k} missing")
    st_ = (j.get("engine") or {}).get("stamps") or {}
    for k in STAMPS:
        if k not in st_:
            b("J1", f"engine.stamps.{k} missing")
    if not isinstance(j.get("status_codes"), dict) or set(j.get("status_codes") or {}) != {str(s) for s in STATUS}:
        b("J1", "status_codes is not the seven codes 0-6")
    # U1
    u = j.get("units") or {}
    want = dict(UNITS, **(UNITS_POT if multi else {}))
    for k, tok in want.items():
        if k not in u:
            if not (pre and k in ("T", "dtdp")):
                b("U1", f"units.{k} missing")
        elif unit_token(u[k]) != tok:
            b("U1", f"units.{k} token {unit_token(u[k])!r} is not {tok!r}")
    # A2: presence, dtype, shape
    need = {"lnP": "f8", "T": "f8", "status": "i1", **{k: "f8" for k in VALUES}}
    if not pre:
        need["why"] = "i1"
    if multi:
        need.update({k: "f8" for k in POT}, key="i4")
    if held:
        need.update(HELD_ARR, **{k: "f8" for k in HELD_COL + EQ_F}, **{k: "i1" for k in EQ_I})
    for k, dt in need.items():
        if k not in A:
            b("A2", f"array {k} missing")
        elif A[k].dtype != np.dtype(dt):
            b("A2", f"array {k} dtype {A[k].dtype} is not {dt}")
    if "lnP" not in A or "T" not in A or A["lnP"].ndim != 1 or A["T"].ndim != 1:
        return bad
    nT, nP = A["T"].size, A["lnP"].size
    for k in need:
        if k in A and k not in ("lnP", "T"):
            want_shape = (nP,) if k in HELD_COL else (nT, nP)
            if A[k].shape != want_shape:
                b("A2", f"array {k} shape {A[k].shape} is not {want_shape}")
    if any(r == "A2" for r, _ in bad):
        return bad
    # A1
    try:
        r0 = (g.get("rows") or [0])[0]               # a row slice (--rows a:b) starts at T0 + a·dT
        for ax, d0, dx, n in (("lnP", g["lnP0"], g["dlnP"], g["nP"]), ("T", g["T0"] + r0 * g["dT"], g["dT"], g["nT"])):
            a = A[ax]
            if a.size != n:
                b("A1", f"{ax} has {a.size} points, grid.json says {n}")
            ref = d0 + dx * np.arange(a.size)
            dev = float(np.max(np.abs(a - ref) / np.maximum(np.abs(ref), 1.0)))
            if not dev <= 1e-9:
                b("A1", f"{ax} not uniform from grid.json's origin and step (max rel dev {dev:.3g})")
    except KeyError:
        pass
    st = A["status"]
    why = why_from_errors(d, st) if pre else A["why"]
    if (st == 5).any() and not held:                 # r2 H2 on 07f82f61: the header cannot switch the held checks off
        b("J1", f"grid.json held is empty while {int((st == 5).sum())} nodes are status 5")
    # C1
    if not np.isin(st, list(STATUS)).all():
        b("C1", f"status outside 0-6: {sorted(set(np.unique(st).tolist()) - set(STATUS))}")
    if not np.isin(why, list(WHY) + [0]).all():
        b("C1", f"why outside {{0, 1, 2, 3, 9}}: {sorted(set(np.unique(why).tolist()) - set(WHY) - {0})}")
    if ((why != 0) & (st != 2)).any():   # x3-ok: why is the grid's int code array (contract C1), not reason text
        b("C1", f"why ≠ 0 at {int(((why != 0) & (st != 2)).sum())} non-status-2 nodes")   # x3-ok: why is the grid's int code array (contract C1), not reason text
    if ((why == 0) & (st == 2)).any():   # x3-ok: why is the grid's int code array (contract C1), not reason text
        b("C1", f"why = 0 at {int(((why == 0) & (st == 2)).sum())} status-2 nodes")   # x3-ok: why is the grid's int code array (contract C1), not reason text
    if held:
        for k in ("eq_side_T", "eq_side_P"):
            if not np.isin(A[k], list(SIDE)).all():
                b("C1", f"{k} outside {sorted(SIDE)}")
        if not np.isin(A["eq_step"], list(STEP)).all():
            b("C1", f"eq_step outside {sorted(STEP)}")
        if not np.isin(A["held_from"], list(HELD_FROM)).all():
            b("C1", f"held_from outside {sorted(HELD_FROM)}")
    # V1
    val = (st == 0) | (st == 5)
    for k in ("V", "c_p", "alpha", "K_T"):
        n = int((~np.isfinite(A[k][val])).sum())
        if n:
            b("V1", f"{k} non-finite at {n} status-0/5 nodes")
    for k in ("V", "c_p", "K_T"):
        n = int((A[k][val] <= 0).sum())
        if n:
            b("V1", f"{k} ≤ 0 at {n} status-0/5 nodes")
    n = int((~np.isfinite(A["dtdp"][st == 5])).sum())
    if n:
        b("V1", f"dtdp non-finite at {n} status-5 nodes")
    if not multi:
        n = int((~np.isfinite(A["dtdp"][st == 0])).sum())
        if n:
            b("V1", f"dtdp non-finite at {n} status-0 nodes of a single-phase grid")
    else:                                            # §1.5: the read derives field dT/dP from G and s (r2 n1)
        n = int(np.isfinite(A["dtdp"][st == 0]).sum())
        if n:
            b("V1", f"dtdp finite at {n} status-0 nodes of a multi-phase grid (the read derives it there)")
    # K1
    if multi:
        nk = len(j.get("keys") or [])
        key = A["key"]
        if ((key < -1) | (key >= nk)).any():
            b("K1", f"key outside [-1, {nk}) at {int(((key < -1) | (key >= nk)).sum())} nodes")
        if (key[val] < 0).any():
            b("K1", f"key < 0 at {int((key[val] < 0).sum())} status-0/5 nodes")
    # H1
    if multi and os.path.exists(os.path.join(d, "halo.npz")):
        h = np.load(os.path.join(d, "halo.npz"))
        H = {k: h[k] for k in h.files}
        miss = [k for k in HALO if k not in H]
        if miss:
            b("H1", f"halo arrays missing: {miss}")
        else:
            n = H["iT"].size
            if any(H[k].shape != (n,) for k in HALO):
                b("H1", "halo arrays differ in length")
            else:
                if ((H["iT"] < 0) | (H["iT"] >= nT) | (H["iP"] < 0) | (H["iP"] >= nP)).any():
                    b("H1", "halo slot outside the grid")
                nk = len(j.get("keys") or [])
                if ((H["key"] < 0) | (H["key"] >= nk)).any():
                    b("H1", f"halo key outside [0, {nk})")
                if not np.isin(H["status"], [0, 2]).all():
                    b("H1", "halo status outside {0, 2}")
                for k in ("G", "s", "V"):
                    if not np.isfinite(H[k][H["status"] == 0]).all():
                        b("H1", f"halo {k} non-finite at status 0")
                    if np.isfinite(H[k][H["status"] == 2]).any():
                        b("H1", f"halo {k} finite at status 2")
    # E1
    if held:
        corner = A["eq_side_T"] != 127
        if ((A["eq_side_P"] != 127) != corner).any():
            b("E1", "eq_side_T and eq_side_P disagree on which nodes are corners")
        for k in EQ_F[:4]:
            fin = np.isfinite(A[k])
            if (fin & ~corner).any():
                b("E1", f"{k} finite at {int((fin & ~corner).sum())} non-corner nodes")
            if (corner & ~fin & (A["eq_side_T"] != 9) & (A["eq_side_P"] != 9)).any():
                b("E1", f"{k} non-finite at {int((corner & ~fin & (A['eq_side_T'] != 9) & (A['eq_side_P'] != 9)).sum())} corners with a solved side")
        onesided = corner & ((A["eq_step"] == 10) | (A["eq_side_T"] != 0) | (A["eq_side_P"] != 0))
        if (np.isfinite(A["eq_band"]) & onesided).any():
            b("E1", "eq_band finite at a δ/10 or one-sided corner")
    if not pre and j.get("contract") == "lg-grid-2":
        lower_rule(A, j, b)
    return bad


def lower_rule(A, j, b):
    """L1 (item 3 note 4 §2): grid.npz lower_grade i1 of status's shape with codes {0, 1, 2}; 1 only on status 0; 2 only on
    status 5 whose stored held_src_iT row holds a 1 in the same column; grid.json lower_grade's count and (P, T) cells
    equal to the nonzero cells, both ways"""
    lg = A.get("lower_grade")
    if lg is None:
        b("L1", "grid.npz lower_grade missing")
        return
    st = A["status"]
    if lg.dtype.str[1:] != "i1" or lg.shape != st.shape:
        b("L1", f"lower_grade dtype {lg.dtype.str} shape {lg.shape} (want i1, {st.shape})")
        return
    if not np.isin(lg, sorted(LOWER_CODES)).all():
        b("L1", f"lower_grade outside {{0, 1, 2}}: {sorted(set(np.unique(lg).tolist()) - LOWER_CODES)}")
    if ((lg == 1) & (st != 0)).any():
        b("L1", f"lower_grade 1 on {int(((lg == 1) & (st != 0)).sum())} cells whose status is not 0")
    for it, ip in zip(*np.nonzero(lg == 2)):
        src = A.get("held_src_iT")
        si = None if src is None else int(src[it, ip])
        if st[it, ip] != 5 or si is None or not (0 <= si < lg.shape[0]) or lg[si, ip] != 1:
            b("L1", f"lower_grade 2 at ({it}, {ip}): status {int(st[it, ip])}, held_src_iT {si}, source not a 1")
    h = j.get("lower_grade")
    if not isinstance(h, dict) or "count" not in h or "cells" not in h:
        b("L1", "grid.json lower_grade {count, cells} missing")
        return
    lnp, T = A["lnP"], A["T"]
    marked = {(float(math.exp(lnp[ip])), float(T[it])) for it, ip in zip(*np.nonzero(lg))}
    listed = [tuple(map(float, c)) for c in h["cells"]]
    if set(listed) != marked or len(listed) != len(set(listed)):
        b("L1", f"grid.json lower_grade cells differ from the marked cells: {len(marked - set(listed))} missing, "
                f"{len(set(listed) - marked)} extra, {len(listed) - len(set(listed))} repeated")
    if h["count"] != len(listed):
        b("L1", f"grid.json lower_grade count {h['count']} ≠ len(cells) {len(listed)}")


def main(a):
    if len(a) < 2 or a[0] != "check":
        raise SystemExit(__doc__)
    pre = "--pre-contract" in a
    bad = check(a[1], pre)
    for r, m in bad:
        print(f"{r}: {m}")
    if not bad:
        with open(os.path.join(a[1], "grid.json"), encoding="utf-8") as f:
            print("OK pre-contract" if pre else f"OK {json.load(f).get('contract')}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
