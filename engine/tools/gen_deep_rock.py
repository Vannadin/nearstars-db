# 136 GPa 위 암석 기록과 표를 만듦 — Sakai 2016 의 식 8 을 ln P·T 격자에 펼치고, 암석 기록 셋마다 밀도를 맞추는 배율 하나를 셈해 solver/materials 에 씀 (보드 2-99)
"""gen_deep_rock.py write | check          run from the engine tree's root

write  solver/materials/silicate_ppv_sakai2016.yaml and tables/silicate_ppv_sakai2016.json.gz
check  the formula laid out again against the stored table and factors (BAR of each value) and the record's own text, byte for byte;
       prints the largest move of each quantity; rc 1 on a difference

The fit (T. Sakai et al. 2016, Sci. Rep. 6, 22652): the numbers are Table 1's row «Keane, ab initio LDA, fit 8»; the forms are printed in the
paper's Supplementary Information A, pp. 3-4: the Keane pressure, P(V, T) = P(V, 300 K) + E_th(V, T) - E_th(V, 300 K) with
E_th = 9nRT (γ/V)(T/θ)³ ∫₀^{θ/T} z³/(e^z - 1) dz, and Al'tshuler's γ and θ.
From them: K_T by a central difference in V, C_V from Debye's function, α = γ C_V/(V K_T), dT/dP = γT/(K_T (1 + αγT)), c_P = C_V (1 + αγT)/M.

The factor of a rock record is its light read's density over the fit's at 203.2 GPa and 3500 K; the light reads end at 203.3 GPa."""
import gzip
import hashlib
import json
import math
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "engine")]
ID = "silicate_ppv_sakai2016"
REC, TAB = ROOT / f"solver/materials/{ID}.yaml", ROOT / f"solver/materials/tables/{ID}.json.gz"
R, NA = 8.314462618, 6.02214076e23
M = 0.1003887                                                    # kg/mol, MgSiO3: Mg 24.305, Si 28.0855, O 15.9994
FIT = {"v0": 164.22, "k0": 205.4, "k0p": 5.069, "k_inf": 2.627, "gamma0": 1.495, "gamma_inf": 0.818, "beta": 1.97, "theta0": 995.0}
P0, P1, NP = 136e9, 3456284736871.7383, 68                       # the pressures of the table this one takes over from
TS = [200.0 + 10 * i for i in range(20)] + [400.0 + 25 * i for i in range(24)] + [1000.0 + 50 * i for i in range(171)]
ROCKS = ("silicate_slb_default_bse", "silicate_slb_earth_dmm_wh2005", "silicate_slb_mars_khan2022")
BAR = 1e-9                                                       # the registration's A1 line; K_T's central difference turns a libm's last bit into some 1e-12
JOIN_P, JOIN_T, SPREAD_T = 203.2e9, 3500.0, (2000.0, 2500.0, 3000.0, 3500.0, 4000.0, 4500.0)
GAUSS = [(-0.9602898564975363, 0.1012285362903763), (-0.7966664774136267, 0.2223810344533745), (-0.5255324099163290, 0.3137066458778873),
         (-0.1834346424956498, 0.3626837833783620)]
GAUSS += [(-x, w) for x, w in GAUSS]


def debye(z):
    """(E/3nRT, C_V/3nR) at z = θ/T by 8-point Gauss, in three panels from z = 3 up."""
    n = 1 if z < 3 else 3
    h = z / n
    a = b = 0.0
    for k in range(n):
        for x, w in GAUSS:
            u = h * (k + 0.5 * (x + 1))
            e = math.exp(u)
            a += w * u ** 3 / (e - 1) * h / 2
            b += w * u ** 4 * e / (e - 1) ** 2 * h / 2
    return 3 * a / z ** 3, 3 * b / z ** 3


class Fit:
    """The fit as printed; x = V/V0, 4 formula units in a cell of V0 Å³."""

    def __init__(self, f=FIT):
        self.f, self.v0 = f, f["v0"] * 1e-30 * NA / 4

    def gamma(self, x):
        f = self.f
        return f["gamma_inf"] + (f["gamma0"] - f["gamma_inf"]) * x ** f["beta"]

    def theta(self, x):
        f = self.f
        return f["theta0"] * x ** -f["gamma_inf"] * math.exp((f["gamma0"] - f["gamma_inf"]) / f["beta"] * (1 - x ** f["beta"]))

    def cold(self, x):
        k0, k1, ki = self.f["k0"], self.f["k0p"], self.f["k_inf"]
        return 1e9 * k0 * (k1 / ki ** 2 * (x ** -ki - 1) - (k1 / ki - 1) * math.log(1 / x))

    def p(self, x, t):
        th = self.theta(x)
        e = lambda q: 15 * R * q * debye(th / q)[0]
        return self.cold(x) + self.gamma(x) / (x * self.v0) * (e(t) - e(300.0))

    def x(self, p, t):
        """V/V0 at (P, T): a secant kept inside a bracket, to rounding."""
        lo, hi, a = 0.2, 1.05, 0.55
        fa, b = self.p(a, t) - p, a * 1.001
        for _ in range(60):
            fb = self.p(b, t) - p
            if fb > 0:
                lo = max(lo, b)
            else:
                hi = min(hi, b)
            if fb == fa or abs(b - a) < 1e-14 * b:
                return b
            n = b - fb * (b - a) / (fb - fa)
            a, fa, b = b, fb, n if lo < n < hi else 0.5 * (lo + hi)
        return b

    def at(self, p, t):
        """(ρ, dT/dP, c_P)"""
        x, h = self.x(p, t), 1e-5
        g, v = self.gamma(x), x * self.v0
        kt = -x * (self.p(x * (1 + h), t) - self.p(x * (1 - h), t)) / (2 * h * x)
        cv = 15 * R * debye(self.theta(x) / t)[1]
        f = 1 + g * cv / (v * kt) * g * t
        return M / v, g * t / (kt * f), cv * f / M


def table() -> dict:
    fit = Fit()
    ps = [P0 * (P1 / P0) ** (i / (NP - 1)) for i in range(NP)]
    ps[-1] = P1
    v = [[fit.at(p, t) for t in TS] for p in ps]
    return {"id": ID, "p": ps, "t": TS, **{f: [[c[k] for c in row] for row in v] for k, f in enumerate(("rho", "dtdp", "c_p"))}}


def packed(tab) -> bytes:
    return gzip.compress(json.dumps(tab, sort_keys=True, separators=(",", ":")).encode(), mtime=0)


def factors() -> list:
    """One row a rock record: the factor, its spread over SPREAD_T, and the stamp of the read it was taken on."""
    from solver import read_view as rv, yamlio
    fit, out = Fit(), []
    for rock in ROCKS:
        rd = yamlio.parse((ROOT / f"solver/materials/{rock}.yaml").read_text(encoding="utf-8"))["assemblage"]["read"]
        read = rv.load(rd["files"], rd["stamp"], ROOT)
        f = {t: float(read.state(JOIN_P, t)["rho"]) / fit.at(JOIN_P, t)[0] for t in SPREAD_T}
        out.append({"rock": rock, "value": f[JOIN_T], "lo": min(f.values()), "hi": max(f.values()), "stamp": rd["stamp"]})
    return out


# ── the record ─────────────────────────────────────────────────────────────────────────────────────────────────────────
PAPER = {"cache": "2016NatSR...622652S.pdf", "sha256": "058806798b4410b91350ff50b5c171015a54d65e746d4cd4afa36638460244e5"}
SI = {"cache": "2016NatSR...622652S_SI.pdf", "sha256": "c7cbf0cc5b38a169c845118c79f539aaa0106108ba3981b1eb153db4dcc0af8d"}
PRINTED = {   # name: (value in SI, unit, as printed, conversion)
    "v0": (FIT["v0"] * 1e-30, "m3", "V0 = 164.22 Å3 (the unit cell, 4 MgSiO3)", "×1e-30"),
    "k0": (FIT["k0"] * 1e9, "Pa", "K0 = 205.4 GPa", "×1e9"),
    "k0p": (FIT["k0p"], "1", "K0′ = 5.069", None),
    "k_inf": (FIT["k_inf"], "1", "K′∞ = 2.627", None),
    "gamma0": (FIT["gamma0"], "1", "γ0 = 1.495", None),
    "gamma_inf": (FIT["gamma_inf"], "1", "γ∞ = 0.818", None),
    "beta": (FIT["beta"], "1", "β = 1.97", None),
    "theta0": (FIT["theta0"], "K", "θ0 = 995 K", None),
}


def record(table_sha: str, rows: list) -> dict:
    t1 = {"cache": PAPER["cache"], "page": "3 of 8", "where": "Table 1, Keane, ab initio LDA, fit 8", "sha256": PAPER["sha256"]}
    params = {}
    for k, (v, unit, printed, conv) in PRINTED.items():
        params[k] = {"value": v, "unit": unit, "grade": "read", "printed": printed, **({"conversion": conv} if conv else {}), "source": dict(t1)}
    params["molar_mass"] = {"value": M, "unit": "kg/mol", "grade": "derived", "source": {
        "formula": "MgSiO3 from the atomic weights Mg 24.305, Si 28.0855, O 15.9994 g/mol; the paper prints none"}}
    ident = {"tolerance": 0.0, "tolerance_reason": "the printed value, read as printed (an identity)"}
    box = {"p_min": P0, "p_max": P1}
    return {
        "id": ID, "label": "Post-perovskite above a rock record's dataset top: Sakai et al. 2016, ab initio (fit 8)", "kind": "single",
        "system": "silicate", "fit_composition": "MgSiO3 (no iron); the factor of fit_table stands for the rest", "role_hint": "mantle",
        "requires_switch": "silicate_records",
        "primary_family": {"name": "Sakai et al. 2016 MgSiO3 post-perovskite", "sources": [PAPER["cache"], SI["cache"]],
                           "reason": "board 2-99: one published fit gives density, dT/dP and heat capacity above the rock records' 136 GPa "
                                     "(owner, 2026-12-31)"},
        "fit_table": {
            "file": f"tables/{ID}.json.gz", "sha256": table_sha,
            "source_range": {"p_max": 1.2e12, "t_max": 5000.0, "source": {
                "cache": PAPER["cache"], "page": "6 of 8", "where": "Discussion: the ab initio calculation, to 1200 GPa and 5000 K",
                "sha256": PAPER["sha256"]}},
            "factors": [{
                "rock": r["rock"],
                "factor": {"value": r["value"], "unit": "1", "grade": "derived", "source": {
                    "formula": f"density of {r['rock']}'s light read over the fit's, at {JOIN_P / 1e9:g} GPa and {JOIN_T:g} K"},
                    "note": "one number at every pressure and temperature is our own step"},
                "spread": [r["lo"], r["hi"]], "spread_t": list(SPREAD_T), "read_stamp": r["stamp"],
                "counter_evidence_searched": "whether one number holds: the same ratio from 2000 to 4500 K (spread); whether missing iron "
                                             "explains it: it is largest for the record with the most iron, which supports it and does "
                                             "not prove it (board 2-99 registration, section 1)"} for r in rows]},
        "phases": [{
            "id": "ppv", "label": "MgSiO3 post-perovskite, Sakai et al. 2016", "state": "solid",
            "eos": {"form": "fit_table", "params": params, "reference": {"kind": "path", "path": "the 300 K isotherm of the fit"}},
            "thermal": {"source_state": "solid", "source_composition": "MgSiO3",
                        "grade": "Mie-Grüneisen-Debye with the printed γ(V) and θ(V); the forms are in the Supplementary Information, pp. 3-4"},
            "field": {"kind": "declared", "box": dict(box), "reason": "mixed with the rock record from its dataset top, 136 GPa, to 204 GPa; "
                                                                       "alone from there to the table's last pressure"},
            "window": dict(box),
            "multi_source_reason": {"reach": "beyond_primary", "text": "above the rock records' dataset top 136 GPa"},
            "edges": {}}],
        "formula_checks": [
            {"quantity": "V0 of the fit", "state": {}, "expected": PRINTED["v0"][0], "unit": "m3", **ident, "expression": "params.v0", "source": dict(t1)},
            {"quantity": "K0 of the fit", "state": {}, "expected": PRINTED["k0"][0], "unit": "Pa", **ident, "expression": "params.k0", "source": dict(t1)}],
        "note": "Read only through a rock record whose read names it (assemblage.read.above), by solver/deep_rock.py. Past the source's range, "
                "1200 GPa and 5000 K, the formula is carried on to the table's end and the answer says so."}


def text(rec) -> str:
    import yaml
    head = f"# {ID} — 136 GPa 위 암석 기록: Sakai 2016 이론 적합(식 8)의 표와 암석 기록마다의 배율; engine/tools/gen_deep_rock.py 가 씀, 손으로 고치지 않음\n"
    return head + yaml.safe_dump(rec, sort_keys=False, allow_unicode=True, width=130)


def far(us, ws) -> float:
    """The largest relative move from ws to us; inf when the lengths differ or a move is no number (max() alone passes over a NaN)."""
    if len(us) != len(ws):
        return math.inf
    return max(d if d < math.inf else math.inf for d in (abs(a / b - 1) for a, b in zip(us, ws)))


def main():
    if sys.argv[1:] not in (["write"], ["check"]):
        sys.exit(__doc__)
    tab, rows = table(), factors()
    if sys.argv[1] == "write":
        TAB.write_bytes(packed(tab))
        REC.write_text(text(record(hashlib.sha256(TAB.read_bytes()).hexdigest(), rows)), encoding="utf-8")
    old, stored = json.loads(gzip.decompress(TAB.read_bytes())), hashlib.sha256(TAB.read_bytes()).hexdigest()
    bad = [] if (old["id"], old["t"]) == (ID, TS) and len(old["p"]) == NP else ["the table's id, rows or pressures"]
    move = {}
    if not bad:
        flat = lambda rows: [x for row in rows for x in row]
        move = {"p": far(tab["p"], old["p"]), **{f: far(flat(tab[f]), flat(old[f])) for f in ("rho", "dtdp", "c_p")}}
    from solver import yamlio
    had = yamlio.parse(REC.read_text(encoding="utf-8"))["fit_table"]["factors"]
    for r, h in zip(rows, had):                                  # the factors to rounding, then the text with the stored ones
        pairs = [(r["value"], h["factor"]["value"]), (r["lo"], h["spread"][0]), (r["hi"], h["spread"][1])]
        move["factors"] = max(move.get("factors", 0.0), far(*zip(*pairs)))
        r["value"], r["lo"], r["hi"] = (float(b) for _a, b in pairs)
    bad += [f"{k} moved by {m:.1e}" for k, m in move.items() if not m <= BAR]
    if text(record(stored, rows)) != REC.read_text(encoding="utf-8"):
        bad.append("the record's text")
    print(f"{ID}: table {NP} x {len(TS)}, largest move " + ", ".join(f"{k} {m:.1e}" for k, m in move.items()) + "; factors " + ", ".join(f"{r['value']:.6f}" for r in rows)
          + ("; DIFFERS: " + "; ".join(bad) if bad else "; as stored"))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
