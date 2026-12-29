# 핵이 액체인지 고체인지, 내핵 경계가 어디인지 — 풀이가 끝난 뒤 녹는곡선에 대 보고 알림 하나로만 적음 (답의 값은 안 바꿈)
"""The core's state, reported after the solve (core ICB option 1; artifacts pc/core-icb/registration.md with note 1).

A port of `engine/core_state.py`'s branches. It reads the accepted answer (pressures, temperatures, the core's path) and
the body's declared `core_cmb_temperature`; it runs after every value is made and returns one Note of kind `core_state`.
Nothing in the pass reads it, so no value can move by it.

- An iron core (a material whose own melting curve is iron's, with its light-element factor): with T_CMB declared, the
  core's adiabat T = T_CMB · (ρ/ρ_CMB)^γ against the melting curve at the CMB and at the centre; between a liquid top and
  a solid centre, their crossing. Without a declaration the solved temperatures are lower bounds (they lack the boundary
  layer at the CMB): «liquid» or «undecided», never solid.
- An alloy has no liquidus here. T at the CMB is a lower bound for the whole core, so it is «liquid» where that lies
  above a fence at the CMB and at the centre: for 13–19 wt% S the Fe–S eutectic (above it a core is not solid; not a
  liquidus), for any alloy pure iron's curve (light elements taken to lower melting). Everything else is `melt_bracket`.
- A number that does not exist is None in the Note and named with its reason in `not_computable`.
"""
from __future__ import annotations

from types import MappingProxyType

from solver import legacy_materials as lm, result

eos = lm.eos

LIQUID, SOLID, SOLID_INNER = "liquid", "solid", "liquid_outer_solid_inner"      # core_state's own words
UNDECIDED, BRACKET = "undecided", "melt_bracket"
#: a record's core whose melting curve is that of an engine material
IRON = MappingProxyType({"fe_prem": "fe_prem", "fe_prem_legacy": "fe_prem", "fe_eps": "fe_eps"})
#: the engine's two Fe–S materials carry their sulphur in the name; every other alloy declares its composition
NAMED_S = MappingProxyType({"fe_s_13wt_19gpa": 0.13, "fe_s_19wt_19gpa": 0.19})
EUTECTIC_S = (0.13, 0.19)            # wt fraction: the range those two stand for
HALVINGS = 80                        # as core_state._cross
TURN_REACH = 2.0                     # the centre's turn is looked for up to this many times its melting T
DECLARED, LOWER = "declared", "solved: a lower bound, without the boundary layer at the CMB"


class _NoState(Exception):
    """No verdict can be formed; the text says why."""


def _root(f, lo, hi):
    """Where f changes sign on [lo, hi], by halving; f(lo) and f(hi) differ in sign."""
    up = f(lo) > 0.0
    for _ in range(HALVINGS):
        mid = 0.5 * (lo + hi)
        lo, hi = (mid, hi) if (f(mid) > 0.0) == up else (lo, mid)
    return 0.5 * (lo + hi)


def _word(m_cmb, m_c):
    if m_cmb > 0.0 and m_c > 0.0:
        return LIQUID
    if m_cmb <= 0.0 and m_c <= 0.0:
        return SOLID
    return SOLID_INNER if m_cmb > 0.0 else UNDECIDED      # a solid top over a liquid centre: the inputs disagree


def iron(name, p_cmb, p_c, t_cmb, t_cmb_solved, t_c_solved) -> dict:
    """The verdict of an iron core: pressures in Pa, T in K; `t_cmb` None without a declaration.

    The adiabat's reference density is read at the solved T at the CMB, not at the declared one: core_state's way, kept
    for A2. For a material whose density depends on T the adiabat then does not start at the declared T (fe_eps at
    Earth's pressures: 20 K at the centre), and over a small pressure span the centre can come out cooler than the top.
    fe_prem is untouched by it: its density here does not depend on T."""
    mat = eos.MATERIALS[name]
    scale = mat.phases[0].melt_scale
    out = {"curve": "pure iron's melting curve" + (f" × {scale:g} for light elements" if scale != 1.0 else ""),
           "t_cmb_source": DECLARED if t_cmb is not None else LOWER, "missing": {}}
    if p_c > eos.IRON_MELT_MAX:
        raise _NoState(f"iron's melting curve ends at {eos.IRON_MELT_MAX / 1e12:g} TPa and the centre is at "
                       f"{p_c / 1e12:.3g} TPa")
    if t_cmb is None and (t_cmb_solved is None or t_c_solved is None):
        raise _NoState("no potential temperature and no core-top temperature is declared, so the core has no temperature")
    m_b, m_e = mat.t_melt(p_cmb), mat.t_melt(p_c)
    if t_cmb is None:
        a, c = t_cmb_solved - m_b, t_c_solved - m_e
        out["missing"]["turns_at"] = "no core-top temperature is declared"
        return {**out, "verdict": LIQUID if a > 0.0 and c > 0.0 else UNDECIDED, "t_cmb": t_cmb_solved,
                "t_centre": t_c_solved, "margin_cmb": a, "margin_centre": c}
    rho_b = mat.density(p_cmb, t_cmb if t_cmb_solved is None else t_cmb_solved, 0.0)

    def adiabat(p, t):
        return t * (mat.density(p, t, 0.0) / rho_b) ** eos.core_gamma(mat, p, t)[0]

    def word(t):
        return _word(t - m_b, adiabat(p_c, t) - m_e)

    t_e = adiabat(p_c, t_cmb)
    out.update(verdict=word(t_cmb), t_cmb=t_cmb, t_centre=t_e, margin_cmb=t_cmb - m_b, margin_centre=t_e - m_e,
               gamma=eos.core_gamma(mat, p_c, t_cmb)[0])
    if out["verdict"] == SOLID_INNER:
        out["p_icb"] = _root(lambda p: adiabat(p, t_cmb) - mat.t_melt(p), p_cmb, p_c)
    # the verdict turns where the top or the centre reaches melting; the nearer of the two, and what lies beyond it
    turns, hi = [m_b], m_e
    try:                                    # the centre can be cooler than the top (see the docstring): then above m_e
        while adiabat(p_c, hi) <= m_e and hi < TURN_REACH * m_e:
            hi *= 1.05
        if adiabat(p_c, 0.1 * m_e) <= m_e < adiabat(p_c, hi):
            turns.append(_root(lambda t: adiabat(p_c, t) - m_e, 0.1 * m_e, hi))
    except eos.PhaseGap:                    # the material has no density that hot, so no verdict lies there to turn to
        pass
    at = min(turns, key=lambda t: abs(t - t_cmb))
    beyond = word(at + (1e-6 if at >= t_cmb else -1e-6) * at)
    out.update(turns_at=at, turns_to=beyond)
    return out


def alloy(x_s, p_cmb, p_c, t_cmb, t_cmb_solved) -> dict:
    """The verdict of an alloy core: `x_s` its sulphur mass fraction as solved, None where none is known."""
    t = t_cmb if t_cmb is not None else t_cmb_solved
    out = {"t_cmb_source": DECLARED if t_cmb is not None else LOWER, "missing": {}}
    if t is None:
        raise _NoState("no potential temperature and no core-top temperature is declared, so the core has no temperature")

    def eutectic(p):
        band = eos.iron_fes_eutectic_bracket(p)
        return band[1] if band is not None else eos.iron_fes_eutectic_t_melt(p)

    out["margin_centre_from"] = "the temperature at the core's top, a lower bound for the centre"
    fences, none = [], {}
    rows = [("the Fe–S eutectic (above it, not above a liquidus)", eutectic)] if (
        x_s is not None and EUTECTIC_S[0] <= x_s <= EUTECTIC_S[1]) else []
    for name, curve in rows + [("pure iron's melting curve (light elements taken to lower melting)", eos.iron_t_melt)]:
        at = {"cmb": curve(p_cmb), "centre": curve(p_c)}
        gone = [f"{k} ({p / 1e9:.4g} GPa)" for k, p in (("cmb", p_cmb), ("centre", p_c)) if at[k] is None]
        if gone:
            none[name] = "no value at the " + " and the ".join(gone)
        else:
            fences.append((name, at["cmb"], at["centre"]))
    if none:
        out["curves_without_a_value"] = none
    met = next((f for f in fences if t > f[1] and t > f[2]), None)
    if met is None:
        why = "the core lies between or below the fences, and an alloy has no single melting curve here"
        del out["margin_centre_from"]
        out["missing"].update({"margin_cmb": why, "margin_centre": why, "turns_at": why})
        return {**out, "verdict": BRACKET, "curve": None, "t_cmb": t, "t_centre": None, "margin_cmb": None,
                "margin_centre": None, "fences": [{"curve": n, "t_cmb": b, "t_centre": c} for n, b, c in fences]}
    out.update(verdict=LIQUID, curve=met[0], t_cmb=t, t_centre=None, margin_cmb=t - met[1], margin_centre=t - met[2])
    if t_cmb is None:
        out["missing"]["turns_at"] = "no core-top temperature is declared"
    else:
        out.update(turns_at=min(max(f[1], f[2]) for f in fences), turns_to=BRACKET)
    return out


def radius_at(path, p_c, p):
    """r on the accepted path at pressure `p`: P is close to linear in r² between two nodes of a core."""
    nodes = sorted({(y[0], y[1]) for _m, y, *_ in path})
    if nodes[0][0] > 0.0:
        nodes.insert(0, (0.0, max(p_c, nodes[0][1])))
    for (ra, pa), (rb, pb) in zip(nodes, nodes[1:]):
        if pb <= p <= pa and pa > pb:
            return (ra * ra + (rb * rb - ra * ra) * (pa - p) / (pa - pb)) ** 0.5
    return None


def _sulphur(body, core, x):
    """The core's sulphur as the solve used it: the closure's own value where S is what it solved for."""
    if core.material in NAMED_S:
        return NAMED_S[core.material]
    cl = body.closure
    if cl.kind == "composition" and cl.layer == core.id and cl.name == "S":
        return float(x)
    comp = getattr(core.composition, "value", core.composition)
    s = comp.get("S") if hasattr(comp, "get") else None
    return float(s) if isinstance(s, (int, float)) and not isinstance(s, bool) else None


def declared_t_cmb(body):
    """The body's declared temperature at the core's top, K, or None. The one declaration the solver reads."""
    d = body.declarations.get("core_cmb_temperature")
    v = getattr(d, "value", d)
    return float(v) if v is not None else None


def _text(d, r) -> str:
    what = {LIQUID: "the core is liquid", SOLID: "the core is solid", UNDECIDED: "the core's state is not decided",
            BRACKET: "the core's state is not decided: no melting curve for this alloy",
            SOLID_INNER: "the core has a solid inner part under a liquid one"}[d["verdict"]]
    s = f"{what}; reported after the solve, no value of the answer rests on it"
    if d["verdict"] == SOLID_INNER:
        s += (f". The boundary, P {d['p_icb'] / 1e9:.1f} GPa and r {r / 1e3:.0f} km, hangs on the declared core-top "
              "temperature")
    if d["t_cmb_source"] == DECLARED:
        s += ". The declared temperature's own uncertainty is not carried"
        if d.get("turns_at") is not None:
            s += f"; at {d['turns_at']:.1f} K instead of {d['t_cmb']:.1f} K the verdict turns to {d['turns_to']}"
    if d["missing"]:
        s += ". Not computable: " + ", ".join(sorted(d["missing"]))
    return s


def note(body, quantities, profiles, x):
    """The Note of the core's state, or None for a body without a core. `quantities`: the answer's; `profiles`: the
    accepted pass's nodes by layer; `x`: the closure's value."""
    core = body.layers[0]
    if core.role != "core":
        return None
    q = {k.key: k.point for k in quantities}
    p_c, p_cmb = q["core_pressure"], q.get("cmb_pressure")
    t_dec, t_b, t_e = declared_t_cmb(body), q.get("cmb_temperature"), q.get("core_temperature")
    try:
        if p_cmb is None:
            raise _NoState("the core has no boundary above it")
        if core.material in IRON:
            d = iron(IRON[core.material], p_cmb, p_c, t_dec, t_b, t_e)
        elif core.system == "iron_alloy" or core.material in NAMED_S:
            d = alloy(_sulphur(body, core, x), p_cmb, p_c, t_dec, t_b)
        else:
            raise _NoState(f"no melting curve is known for the core's material {core.material!r}")
    except (_NoState, eos.PhaseGap, eos.CoreGammaMisuse) as e:
        why = str(e)
        d = {"verdict": UNDECIDED, "curve": None, "t_cmb": t_dec if t_dec is not None else t_b, "t_centre": None,
             "t_cmb_source": DECLARED if t_dec is not None else LOWER, "margin_cmb": None, "margin_centre": None,
             "missing": {"margin_cmb": why, "margin_centre": why, "turns_at": why}}
    r = radius_at(profiles[core.id], p_c, d["p_icb"]) if "p_icb" in d else None
    f = {"layer": core.id, "material": core.material, "grade": "judgment", "verdict": d["verdict"], "curve": d["curve"],
         "p_cmb": p_cmb, "p_centre": p_c, "t_cmb": d["t_cmb"], "t_cmb_source": d["t_cmb_source"],
         "t_centre": d["t_centre"], "margin_cmb_k": d["margin_cmb"], "margin_centre_k": d["margin_centre"],
         "turns_at_t_cmb": d.get("turns_at"), "turns_to": d.get("turns_to"), "not_computable": d["missing"],
         "melt_splice_disagreement": splice(p_c)}
    if "p_icb" in d:
        f["boundary"] = {"p": d["p_icb"], "r": r, "gamma": d["gamma"]}
    for k in ("margin_centre_from", "fences", "curves_without_a_value"):
        if k in d:
            f[k] = d[k]
    return result.Note("core_state", _text(d, r), f)


def splice(p):
    """Iron's two melting fits against each other at `p` (high/low − 1) where both hold, else None (core_state's)."""
    (t0, p0, a, c), (u0, q0, b, e) = eos.IRON_MELT_LOW, eos.IRON_MELT_HIGH
    if not q0 <= p <= eos.IRON_MELT_SPLICE:
        return None
    return (u0 * (1.0 + (p - q0) / b) ** e) / (t0 * (1.0 + (p - p0) / a) ** c) - 1.0
