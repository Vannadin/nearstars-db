# 지각 근거 1단계 도구 — 선언된 지각(두께·밀도)을 몸의 풀이 한 번과 인쇄값 자료로 비교 천체·물리 경계(a 현무암 뒤집힘/고상선, b 공극 닫힘, c 밀도 띠, d 하한 없음)·일관성에 맞대어 카드로 쓰고, --check 로 풀이 없이 카드가 지금 트리와 맞는지 봄 (crust-ground-s1 등록, 사후 노트 1)
"""usage: python -m solver.crust_ground BODY.yaml            → writes solver/cards/crust/<stem>.crust-card.yaml (one solve)
          python -m solver.crust_ground --check BODY.yaml    → rc 0 fresh, 1 stale, 2 refused (no solve)
          python -m solver.crust_ground --check --all        → every card under solver/cards/crust/

Crust grounding stage 1 (rewrite/layers/crust-ground-s1-prereg.frozen.md, with post-freeze note 1). The tool never
changes a body file and never blocks a solve: its verdicts are art-direction checks («inside / marginal / outside»), and
its refusals are its own (crust_ground.*), raised only for a crusted body whose `crust_grounding` record is missing or
malformed. Stage 1 accepts `origin: declared` only. The solver does not read the record.

Card values fall into two classes: solve-free values (the declaration, the analog rows, bound a's P_lim and edges, the
relayed bands), which --check recomputes and compares exactly; and solve-dependent values, each tagged with the solve_id
of the solve it came from. --check recomputes that solve_id from the loaded body (context.solve_id_of), so any change of
solver code, material data or the body turns the card red."""
from __future__ import annotations

import hashlib
import json
import math
import platform
import subprocess
import sys
from pathlib import Path
from types import MappingProxyType

import yaml

from solver import context, from_v1, result, solve as sv
from solver.rhs import G                                    # the solver's own constant (r2 rule 3: not retyped)

TREE = Path(__file__).resolve().parent.parent
CARD_DIR = TREE / "solver" / "cards" / "crust"
DATA = TREE / "solver" / "data"
TOOL_VERSION = "crust_ground stage 1"
CRUST_CLASSES = ("mafic", "felsic", "anorthositic", "other")
DENSITY_KINDS = ("rock", "column_average")
PORE_FILLS = ("none", "water", "ice", "other")
TRIO = ("grade", "source", "counter_evidence_searched")
NO_LID_ROW = MappingProxyType({"stagnant": 5, "contested": 5, "mobile": 25})   # §2.2 a; note 1 item B: contested → 5; the rest → none
WALK_STEPS = 200


class Refused(Exception):
    """The tool's own refusal (§4): an id `crust_ground.<why>` and a detail; rc 2."""

    def __init__(self, rid: str, detail: str):
        super().__init__(f"{rid}: {detail}")
        self.rid, self.detail = rid, detail


def blob(path) -> str:
    b = Path(path).read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()


def this_platform() -> str:
    return f"{platform.system()}-{platform.machine()}"


# ── the declaration ──────────────────────────────────────────────────────────────────────────────────────────────
def _value(x):
    return x.get("value") if isinstance(x, dict) else x


def read_declaration(doc: dict) -> dict | None:
    """The crust as the body file declares it, or None when no crust is declared (N5). Refuses a crusted body whose
    `crust_grounding` record is missing or malformed (N1–N3, N9)."""
    inp = doc.get("inputs", {})
    if "crust_thickness_km" not in inp:
        return None
    cg = inp.get("crust_grounding")
    if not isinstance(cg, dict) or "density_kind" not in cg:
        raise Refused("crust_ground.density_kind_missing", "a crusted body declares crust_grounding.density_kind (§1)")
    kind = cg["density_kind"]
    if kind not in DENSITY_KINDS:
        raise Refused("crust_ground.density_kind_missing", f"density_kind {kind!r} is not one of {list(DENSITY_KINDS)}")
    cls = cg.get("crust_class", "other")
    if cls not in CRUST_CLASSES:
        raise Refused("crust_ground.crust_class", f"crust_class {cls!r} is not one of {list(CRUST_CLASSES)}")
    fill = cg.get("pore_fill")
    if fill is not None and fill not in PORE_FILLS:
        raise Refused("crust_ground.pore_fill", f"pore_fill {fill!r} is not one of {list(PORE_FILLS)}")
    origin = cg.get("origin", {"thickness": "declared", "density": "declared"})
    for what in ("thickness", "density"):
        o = origin.get(what, "declared") if isinstance(origin, dict) else origin
        if o != "declared":
            raise Refused("crust_ground.origin_not_built", f"origin.{what} = {o!r}: stage 1 accepts «declared» only "
                                                          "(stage 2 does not exist)")
    for name in ("rock_density", "porosity"):
        blk = cg.get(name)
        if blk is not None:
            empty = [f for f in TRIO if not (isinstance(blk, dict) and blk.get(f))]
            if empty:
                raise Refused("crust_ground.provenance_missing", f"crust_grounding.{name} lacks {empty} (N9)")
    if kind == "column_average" and cg.get("rock_density") is None:
        raise Refused("crust_ground.rock_density_missing", "density_kind column_average needs rock_density (§1)")
    rock = cg.get("rock_density")
    return {
        "thickness_km": float(_value(inp["crust_thickness_km"])),
        "density": float(_value(inp["crust_density"])),
        "density_kind": kind,
        "crust_class": cls,
        "origin": {"thickness": "declared", "density": "declared"},
        "rock_density": None if rock is None else {
            "value": rock.get("value"), "band": list(rock["band"]) if rock.get("band") else None,
            "grade": rock["grade"]},
        "porosity": None if cg.get("porosity") is None else {"value": _value(cg["porosity"]),
                                                             "grade": cg["porosity"]["grade"]},
        "pore_fill": fill,
        "lithosphere_thickness_km": (float(_value(inp["lithosphere_thickness_km"]))
                                     if "lithosphere_thickness_km" in inp else None),
        "tectonic_regime": _value(inp.get("tectonic_regime")),
        "t_surface_k": (float(_value(inp["surface_temperature_k"])) if "surface_temperature_k" in inp else None),
    }


def _rock_edges(dec) -> list:
    rd = dec.get("rock_density")
    if rd is None:
        return [dec["density"]] if dec["density_kind"] == "rock" else []
    if rd.get("band"):
        return [float(rd["band"][0]), float(rd["band"][1])]
    return [float(rd["value"])]


# ── bound a: basalt overturn / solidus (Semprich 2025 Table 1) ──────────────────────────────────────────────────
def bound_a_rows(bounds: dict, rho: float, g: float) -> list:
    """The five rows transferred to a body of overburden ρ and gravity g: P_lim = ρ_S g_S h (and the ± edges), then
    h = P_lim / (ρ g). Solve-free given (ρ, g); G2 checks it at Semprich's own (3000, 8.87)."""
    s = bounds["semprich_2025"]
    rs, gs = float(s["conversion"]["rho_kg_m3"]), float(s["conversion"]["g_m_s2"])
    out = []
    for r in s["rows"]:
        h0, pm = float(r["h_max_km"]), float(r["pm_km"])
        p = {"mid": rs * gs * h0 * 1e3, "lo": rs * gs * (h0 - pm) * 1e3, "hi": rs * gs * (h0 + pm) * 1e3}
        out.append({"gradient_c_per_km": int(r["gradient_c_per_km"]), "mechanism": r["mechanism"],
                    "p_lim_pa": p["mid"], "p_lim_lo_pa": p["lo"], "p_lim_hi_pa": p["hi"],
                    "h_km": p["mid"] / (rho * g) / 1e3, "h_lo_km": p["lo"] / (rho * g) / 1e3,
                    "h_hi_km": p["hi"] / (rho * g) / 1e3})
    return out


def row_gradient_k_per_pa(bounds: dict, row: dict) -> float:
    s = bounds["semprich_2025"]["conversion"]
    return row["gradient_c_per_km"] / 1e3 / (float(s["rho_kg_m3"]) * float(s["g_m_s2"]))


def verdict(h_km: float, lo: float, hi: float) -> str:
    return "inside" if h_km < lo else ("outside" if h_km > hi else "marginal")


def ts_bias(mechanism: str, t_s_k: float | None, t_ref_c: float) -> dict:
    """§2.2 a's surface-temperature bias table (r2 H4): the direction only, and |T_s − 450 °C|."""
    if t_s_k is None:
        return {"direction": "unknown: no surface temperature declared"}
    d = (t_s_k - 273.15) - t_ref_c
    cold = d < 0
    if mechanism == "solidus":
        txt = ("true limit deeper than printed: «inside» robust, «outside» may be a false alarm" if cold else
               "true limit shallower: «outside» robust, «inside» not robust")
    else:
        txt = ("the basalt → eclogite reaction has a positive P–T slope, so a colder column overturns at lower P: true "
               "limit may be shallower, «inside» not robust" if cold else "the reverse: «inside» robust")
    return {"direction": txt, "abs_ts_minus_450c_k": abs(d)}


def highlighted_row(bounds, rows, lid_gradient: float | None, regime: str | None) -> dict:
    """The row whose dT/dP is nearest the body's lid mean (T_b − T_s)/P_b; colder than the coldest row prints «below the
    coldest row»; with no lid the regime picks it (§2.2 a; note 1 item B)."""
    if lid_gradient is None:
        g = NO_LID_ROW.get(regime)
        if g is None:
            return {"row": None, "why": f"no lid; regime {regime!r}: no regime row highlighted"}
        return {"row": g, "why": f"no lid; regime {regime!r} picks the {g} °C/km row"}
    gs = [(abs(row_gradient_k_per_pa(bounds, r) - lid_gradient), r["gradient_c_per_km"]) for r in rows]
    coldest = min(rows, key=lambda r: r["gradient_c_per_km"])
    if lid_gradient < row_gradient_k_per_pa(bounds, coldest):
        return {"row": coldest["gradient_c_per_km"], "why": "below the coldest row", "lid_k_per_gpa": lid_gradient * 1e9}
    return {"row": min(gs)[1], "why": "nearest the lid mean dT/dP", "lid_k_per_gpa": lid_gradient * 1e9}


# ── bound b: porosity closure; bound c: density band ────────────────────────────────────────────────────────────
#: A declared column average denser than a relayed rock edge gives 1 − ρ/ρ_rock < 0: that is not a porosity (r2 on the
#: crust S1 clear, carried in _surveys/crust-ground-s1-pending.md); the numbers are still printed, under this label.
DENSER_LABEL = "column denser than this rock edge: no porosity reading; printed only, no verdict reads it"

def bound_b(bounds, dec, g: float) -> dict:
    pc = bounds["porosity_closure"]
    rho, h = dec["density"], dec["thickness_km"]
    edges = []
    for e in pc["edges"]:
        z = float(e["p_gpa"]) * 1e9 / (rho * g) / 1e3
        edges.append({"p_close_gpa": float(e["p_gpa"]), "grade": e["grade"], "source": e["source"], "z_km": z})
    implied = []
    if dec["density_kind"] == "column_average":
        for rr in _rock_edges(dec):
            phi = 1.0 - rho / rr
            denser = phi < 0.0                                        # the column is denser than this rock edge
            label = (DENSER_LABEL if denser else
                     "possible only with φ ≤ 1 in the layer above z; printed only, no verdict reads it")
            per = []
            for e in edges:
                zz = min(e["z_km"], h)
                need = phi * h / zz                                   # φ the layer above z needs if all pores sit there
                per.append({"p_close_gpa": e["p_close_gpa"], "phi_above_z_if_all_pores_there": need,
                            "needs_pores_below_z": bool(need > 1.0), "label": label})
            implied.append({"rock_density": rr, "implied_mean_porosity": phi, "per_edge": per,
                            "reading": DENSER_LABEL if denser else "porosity"})
    return {"edges": edges, "implied_porosity": implied, "condition": pc["condition"]}


def bound_c(bounds, dec, rho_below: float | None) -> dict:
    lower = None
    if dec.get("porosity") and dec["porosity"].get("value") is not None:
        lower = [rr * (1.0 - float(dec["porosity"]["value"])) for rr in _rock_edges(dec)]
    rel = bounds["rock_densities_relay"]
    return {"upper_rho_below_moho": rho_below,
            "lower": lower if lower is not None else "unchecked: no porosity declared",
            "verdict_upper": (None if rho_below is None else
                              ("buoyant" if dec["density"] < rho_below else "not buoyant")),
            "relayed_rock_densities": [{"name": r["name"], "band": list(r["band"]), "anchor": r["anchor"]}
                                       for r in rel["rows"]], "relay_source": rel["source"]}


# ── consistency ─────────────────────────────────────────────────────────────────────────────────────────────────
def crust_mass(rho_c: float, r_m: float, h_m: float) -> float:
    return 4.0 / 3.0 * math.pi * rho_c * (r_m ** 3 - (r_m - h_m) ** 3)


def shell_estimate(rho_c: float, rho_m: float, r_m: float, h_m: float) -> dict:
    """ΔR ≈ h − h′ with ρ_m [R³ − (R − h′)³] = ρ_c [R³ − (R − h)³] (choice 6): «estimate, not a paired solve»."""
    inner3 = r_m ** 3 - (rho_c / rho_m) * (r_m ** 3 - (r_m - h_m) ** 3)
    h2 = r_m - inner3 ** (1.0 / 3.0)
    return {"delta_r_km": (h_m - h2) / 1e3, "h_prime_km": h2 / 1e3, "label": "estimate, not a paired solve"}


def walk_rho_m(doc, crusted_r: float, mass: float, h_m: float, t_s: float, d_lid_m: float | None,
               t_b: float | None, t_pot: float | None, opts=None) -> dict:
    """§2.3: the mass-mean ρ over the top h of the crust-free body's top layer, along a hydrostatic walk from the crusted
    Answer's R (not a solve). P from 0 with g = GM/r², WALK_STEPS equal r steps; T by the top layer's thermal kind."""
    from solver import crust_x0
    opts = context.Options() if opts is None else opts
    body0 = crust_x0.load_without_crust(doc, "crust_ground")
    if isinstance(body0, result.Refusal):
        raise Refused("crust_ground.walk", f"the crust-free load refused: {body0.id}")
    views = _views_or_refuse(body0, opts, opts.silicate_records, "walk")   # board M (i): the card's own Options
    top = body0.layers[-1]
    view = views[top.id]
    conductive = top.thermal == "conductive"
    if conductive:
        if d_lid_m is None or t_b is None:
            raise Refused("crust_ground.walk", "a conductive top layer needs lithosphere_thickness_km and the lid base T")
        r1, r2 = crusted_r, crusted_r - d_lid_m
        a = (t_s - t_b) / (1.0 / r1 - 1.0 / r2)
        b = t_s - a / r1
    dr = h_m / WALK_STEPS
    p, t, num, den = 0.0, (t_s if conductive else float(t_pot)), 0.0, 0.0
    rho = None
    for i in range(WALK_STEPS + 1):
        r = crusted_r - i * dr
        if conductive:
            t = a / r + b
        got = view.state(p, t, rho)
        if not isinstance(got, tuple):
            raise Refused("crust_ground.walk", f"the top layer's view refused at P {p:g} Pa, T {t:g} K: {got}")
        rho, dtdp = float(got[0]), float(got[1])
        w = (0.5 if i in (0, WALK_STEPS) else 1.0) * r * r          # trapezoid in r of ρ r²
        num += w * rho
        den += w
        if i < WALK_STEPS:
            dp = rho * G * mass / (r * r) * dr
            if not conductive:
                t += dtdp * dp
            p += dp
    return {"rho_m": num / den, "layer": top.id, "thermal": top.thermal, "steps": WALK_STEPS,
            "p_at_h_pa": p, "t_at_h_k": t}


# ── the Answer's reads ──────────────────────────────────────────────────────────────────────────────────────────
def answer_reads(body, ans) -> dict:
    """R, nmoi, solve_id, the Moho's P and T (the boundary below the crust), the lid base (the boundary below the lid),
    k for an inversion body (its crust_mantle_absorbs note)."""
    qs = {q.key: q for q in ans.quantities}
    out = {"radius_m": qs["radius"].point, "nmoi": qs["nmoi"].point,
           "solve_id": qs["radius"].provenance.solver.solve_id}
    ids = [l.id for l in body.layers]
    crust = next(l for l in body.layers if l.role == "crust")
    below = ids[ids.index(crust.id) - 1]
    lb = {b.name: b for b in ans.boundaries}
    moho = lb.get(f"{below}/{crust.id}")
    out["moho"] = None if moho is None else {"r_m": moho.r, "p_pa": moho.p, "t_k": moho.t, "below_layer": below}
    lid = next((l for l in body.layers if l.role == "lid"), None)
    if lid is not None:
        lb_lid = lb.get(f"{ids[ids.index(lid.id) - 1]}/{lid.id}")
        out["lid_base"] = None if lb_lid is None else {"p_pa": lb_lid.p, "t_k": lb_lid.t, "r_m": lb_lid.r}
    else:
        out["lid_base"] = None
    k = next((n.fields for n in ans.notes if n.kind == "crust_mantle_absorbs"), None)
    out["k"] = None if k is None else float(k["k"])
    return out


def rho_below_moho(body, reads, views) -> float | None:
    """ρ just below the Moho: the layer under the crust, read through its own view at the Moho's P and T (N8: never
    the crust's own view above the boundary)."""
    m = reads["moho"]
    if m is None:
        return None
    got = views[m["below_layer"]].state(m["p_pa"], m["t_k"], None)
    return float(got[0]) if isinstance(got, tuple) else None


# ── the card ────────────────────────────────────────────────────────────────────────────────────────────────────
def _data():
    return (yaml.safe_load((DATA / "crust_analogs.yaml").read_text(encoding="utf-8")),
            yaml.safe_load((DATA / "crust_bounds.yaml").read_text(encoding="utf-8")))


def analog_rows(analogs, body_paths: dict) -> list:
    """Earth, Mars and Venus read from their body files at run time (G3), the Moon and Mercury from the data file."""
    rows = []
    for name, path in body_paths.items():
        d = yaml.safe_load(Path(path).read_text(encoding="utf-8")).get("inputs", {})
        if "crust_thickness_km" not in d:
            continue
        rows.append({"name": name, "thickness_km": float(_value(d["crust_thickness_km"])),
                     "density_kg_m3": float(_value(d["crust_density"])), "engine_declared": True,
                     "source": f"{Path(path).relative_to(TREE)}"})
    for r in analogs["rows"]:
        rows.append({"name": r["name"], "thickness_km": float(r["thickness_km"]),
                     "density_kg_m3": float(r["density_kg_m3"]), "engine_declared": False,
                     "rho_mantle_top": float(r["rho_mantle_top_kg_m3"]),
                     "scaled": "no source held (M and R of this body are not cached)", "source": analogs["source"]})
    return rows


SHIPPED = MappingProxyType({"Earth": "engine/bodies/earth.yaml", "Mars": "engine/bodies/mars.yaml",
                            "Venus": "engine/bodies/venus.yaml"})


def solve_free(body_path, dec, analogs, bounds) -> dict:
    """Every card value that does not depend on a solve (§2.4 check 1)."""
    s = bounds["semprich_2025"]
    rows = bound_a_rows(bounds, float(s["conversion"]["rho_kg_m3"]), float(s["conversion"]["g_m_s2"]))
    return {
        "declared": {k: dec[k] for k in ("thickness_km", "density", "density_kind", "crust_class", "origin")},
        "analog_rows": analog_rows(analogs, {k: TREE / v for k, v in SHIPPED.items()}),
        "bound_a_p_lim": [{"gradient_c_per_km": r["gradient_c_per_km"], "mechanism": r["mechanism"],
                           "p_lim_gpa": r["p_lim_pa"] / 1e9, "p_lim_lo_gpa": r["p_lim_lo_pa"] / 1e9,
                           "p_lim_hi_gpa": r["p_lim_hi_pa"] / 1e9} for r in rows],
        "relayed_bands": {"rock_densities": bounds["rock_densities_relay"]["rows"],
                          "porosity": bounds["porosity_relay"],
                          "closure_edges": bounds["porosity_closure"]["edges"]},
    }


def declaration_hash(body_path) -> str:
    h = hashlib.sha256()
    for p in (Path(body_path), Path(__file__), DATA / "crust_analogs.yaml", DATA / "crust_bounds.yaml"):
        h.update(blob(p).encode() + b"\0")
    return h.hexdigest()


def build_card(body_path, body, doc, ans, views, opts=None) -> dict:
    """The card from the body, its one solve's Answer and that solve's views (no solve here)."""
    analogs, bounds = _data()
    dec = read_declaration(doc)
    reads = answer_reads(body, ans)
    mass = body.surface.m
    refuse_ocean_top(body)
    refuse_derived_lid(body)
    r = reads["radius_m"]
    g = G * mass / (r * r)
    h_m = dec["thickness_km"] * 1e3
    rows = bound_a_rows(bounds, dec["density"], g)
    t_ref = float(bounds["semprich_2025"]["conversion"]["t_surface_c"])
    lid = reads["lid_base"]
    lid_grad = None if (lid is None or dec["t_surface_k"] is None) else (lid["t_k"] - dec["t_surface_k"]) / lid["p_pa"]
    hl = highlighted_row(bounds, rows, lid_grad, dec["tectonic_regime"])
    if dec["crust_class"] == "mafic":
        a = {"rows": [{**rr, "verdict": verdict(dec["thickness_km"], rr["h_lo_km"], rr["h_hi_km"]),
                       "t_s_bias": ts_bias(rr["mechanism"], dec["t_surface_k"], t_ref)} for rr in rows],
             "highlighted": hl, "condition": bounds["semprich_2025"]["conditions"]}
    else:
        a = {"verdict": f"unchecked: class {dec['crust_class']}"}
    rho_below = rho_below_moho(body, reads, views)
    b = bound_b(bounds, dec, g)
    c = bound_c(bounds, dec, rho_below)
    m_c = crust_mass(dec["density"], r, h_m)
    sil = mass * (1.0 - body_core_fraction(body, ans))
    cons = {"crust_mass_kg": m_c, "crust_mass_fraction_of_m": m_c / mass, "crust_mass_fraction_of_silicate": m_c / sil,
            "moho": reads["moho"], "buoyancy": c["verdict_upper"]}
    if body.closure.name == "density_factor" or reads["k"] is not None:
        cons["inversion"] = {"k": reads["k"], "k_minus_1": None if reads["k"] is None else reads["k"] - 1.0}
    else:
        w = walk_rho_m(doc, r, mass, h_m, dec["t_surface_k"] or 0.0,
                       None if dec["lithosphere_thickness_km"] is None else dec["lithosphere_thickness_km"] * 1e3,
                       None if lid is None else lid["t_k"], body.surface.t_pot, opts)
        se = shell_estimate(dec["density"], w["rho_m"], r, h_m)
        cons["walk"] = w
        cons["shell_estimate"] = se
    sid = reads["solve_id"]
    near = counter_evidence(dec, a, b, c)
    return {"crust_grounding_card": {
        "tool": f"solver/crust_ground.py {blob(__file__)}",
        "data": {"crust_analogs.yaml": blob(DATA / "crust_analogs.yaml"),
                 "crust_bounds.yaml": blob(DATA / "crust_bounds.yaml")},
        "declaration_hash": declaration_hash(body_path),
        "solve": {"solve_id": sid, "tree": _git_head(), "platform": this_platform()},
        "solve_free": solve_free(body_path, dec, analogs, bounds),
        "solve_dependent": {"solve_id": sid, "radius_m": r, "nmoi": reads["nmoi"], "g_m_s2": g,
                            "lid_base": lid, "bound_a": a, "bound_b": b, "bound_c": c, "consistency": cons},
        "verdict": {"a": (hl, [x.get("verdict") for x in a.get("rows", [])]) if "rows" in a else a["verdict"],
                    "b": [(e["p_close_gpa"], e["grade"], round(e["z_km"], 3)) for e in b["edges"]],
                    "c": c["verdict_upper"], "d": "no transferable bound"},
        "condition": {"a": bounds["semprich_2025"]["conditions"], "b": bounds["porosity_closure"]["condition"]},
        "grade": "authored",
        "source": f"{TOOL_VERSION} on solve {sid}; analog rows; bound anchors (crust_bounds.yaml)",
        "counter_evidence_searched": near or "none within 10 %",
    }}


def body_core_fraction(body, ans) -> float:
    q = next((q for q in ans.quantities if q.key == "core_mass_fraction"), None)
    return 0.0 if q is None else float(q.point)


def counter_evidence(dec, a, b, c) -> list:
    """Every bound the declared value sits outside or within 10 % of, with its anchor (G8)."""
    out, h = [], dec["thickness_km"]
    for r in a.get("rows", []):
        if r["verdict"] != "inside" or h > 0.9 * r["h_lo_km"]:
            out.append(f"bound a {r['gradient_c_per_km']} °C/km ({r['mechanism']}): h {h:g} km vs "
                       f"{r['h_lo_km']:.2f}–{r['h_hi_km']:.2f} km — Semprich 2025 Table 1")
    for e in b["edges"]:
        if h > 0.9 * e["z_km"]:
            out.append(f"bound b {e['p_close_gpa']} GPa ({e['grade']}): h {h:g} km vs z {e['z_km']:.2f} km — {e['source']}")
    up = c["upper_rho_below_moho"]
    if up is not None and dec["density"] > 0.9 * up:
        out.append(f"bound c upper: ρ {dec['density']:g} vs ρ below the Moho {up:.1f} — this solve")
    if isinstance(c["lower"], list):                    # r2 rule 3: the lower edge too (porosity declared)
        for lo in c["lower"]:
            if dec["density"] < 1.1 * lo:
                out.append(f"bound c lower: ρ {dec['density']:g} vs ρ_rock (1 − φ) {lo:.1f} — the declared porosity")
    return out


def _git_head() -> str:
    try:
        return subprocess.run(["git", "-C", str(TREE), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


# ── the two modes ───────────────────────────────────────────────────────────────────────────────────────────────
def _views_or_refuse(body, opts, silicate, where):
    """The solve's own views of `body` (its registry, then solve._views), or a named Refused: a registry-level
    refusal, or a view that refuses, is named here, never passed on as registry=None (Mars to the record, directing
    P2: from the adapter on, a bare _views call on Mars's record core is itself a Refusal, which the callers used to
    subscript or hash). Failure path only: with a registry, the views are the ones built before."""
    reg = sv.registry_for(body, opts)
    if isinstance(reg, result.Refusal):
        raise Refused("crust_ground.registry", f"{where}: the registry refused: {reg.id} {dict(reg.evidence)}")
    views = sv._views(body, registry=reg, silicate=silicate)
    if isinstance(views, result.Refusal):
        raise Refused("crust_ground.views", f"{where}: the views refused: {views.id} {dict(views.evidence)}")
    return views


def route_of(body_path) -> bool:
    """Board M: the body file's mantle route (solver/data/silicate_routes.yaml), or Refused."""
    got = from_v1.silicate_route(body_path)
    if isinstance(got, result.Refusal):
        raise Refused("crust_ground.silicate_route", got.text)
    return got


def refuse_ocean_top(body):
    """Bulk water D8: no walk and no silicate mass under an ocean."""
    if body.layers[-1].role == "ocean":
        raise Refused("crust_ground.ocean_top", "the crust-free walk reads surface.t_pot as the mantle's and counts mass × "
                                                "(1 − core fraction) as silicate; with an ocean on top both are wrong")


def refuse_derived_lid(body):
    """Lid registration §2: the walk reads only the declared lithosphere key, so a derived lid would be ignored."""
    if any(l.extent is not None and l.extent.kind == "derived_thickness" for l in body.layers):
        raise Refused("crust_ground.derived_lid", "the crust-free walk reads only a declared lithosphere_thickness_km; this "
                                                  "body's lid thickness is derived in the solve")


def _load(body_path, silicate=False):
    got = from_v1.load_v1(str(body_path), silicate_records=silicate)
    body = got[0] if isinstance(got, tuple) else got
    if isinstance(body, result.Refusal):
        raise Refused("crust_ground.body_refused", f"{body.id} {getattr(body, 'evidence', '')}")
    doc = yaml.safe_load(Path(body_path).read_text(encoding="utf-8"))
    if "crust_grounding" in (doc.get("inputs") or {}):
        refuse_ocean_top(body)
        refuse_derived_lid(body)
    return body, doc


def card_path(body_path) -> Path:
    return CARD_DIR / f"{Path(body_path).stem}.crust-card.yaml"


def solve_id_now(body, silicate=False, k=None) -> str:
    """solve_id as solve.py forms it for the card's Options (the body's route, board M), without a solve (§2.4 check 2).
    `k`: an inversion body's solved density factor (the card's consistency.inversion.k). solve.py forms solve_id from the
    views at the solved k, and a record view's bytes carry k (a legacy view's do not), so on the record route the views at
    closure.lo give another id (board M, found on the Mars/Venus rebuild)."""
    opts = context.Options(silicate_records=silicate)
    views = _views_or_refuse(body, opts, opts.silicate_records, "solve_id_now")
    if k is not None:
        views = sv._views_at(body, views, k)
    return context.solve_id_of(sv._canonical(body), sv._material_bytes(views), opts)


def _card_k(card):
    """The card's solved density factor k (consistency.inversion.k), or None for a body that is not an inversion."""
    inv = ((card["crust_grounding_card"].get("solve_dependent") or {}).get("consistency") or {}).get("inversion") or {}
    return inv.get("k")


def views_at_solution(body, reads, views):
    """The solve's views at its solved closure value (r2 H1 on 015069db): `_views` builds a composition closure's layer
    at closure.lo; an inversion body's mantle is read at the solved k (its crust_mantle_absorbs note). Other closures
    leave the views as built (an R closure does not rebuild a layer)."""
    if body.closure.kind != "composition":
        return views
    if body.closure.name != "density_factor":           # r2 rule 3: another composition axis is not k; refuse by name
        raise Refused("crust_ground.closure_axis", f"composition closure on {body.closure.name!r}: only the mantle "
                                                   "density factor k is read back from the Answer in stage 1")
    if reads["k"] is None:
        raise Refused("crust_ground.closure_value", "a composition-closure body's Answer carries no solved value "
                                                    "(no crust_mantle_absorbs note)")
    return sv._views_at(body, views, reads["k"])


def write(body_path) -> int:
    silicate = route_of(body_path)
    body, doc = _load(body_path, silicate)
    dec = read_declaration(doc)
    if dec is None:
        print("no crust declared: no card written (N5)")
        return 0
    opts = context.Options(silicate_records=silicate)
    ans = sv.solve(body, opts)
    ans = ans[0] if isinstance(ans, tuple) else ans
    if not isinstance(ans, result.Answer):
        raise Refused("crust_ground.no_answer", f"the body's solve gave no Answer: {getattr(ans, 'id', ans)}")
    views = _views_or_refuse(body, opts, opts.silicate_records, "write")
    views = views_at_solution(body, answer_reads(body, ans), views)
    card = build_card(body_path, body, doc, ans, views, opts)
    CARD_DIR.mkdir(parents=True, exist_ok=True)
    p = card_path(body_path)
    p.write_text(yaml.safe_dump(json.loads(json.dumps(card)), allow_unicode=True, sort_keys=False, width=120),
                 encoding="utf-8")
    sid = card["crust_grounding_card"]["solve"]["solve_id"]
    print(f"wrote {p.relative_to(TREE)}; solve_id {sid}; recomputed {solve_id_now(body, silicate, _card_k(card))}")
    return 0


def check(body_path) -> int:
    """rc 0 fresh, 1 stale (naming the side), 2 refused; no solve."""
    p = card_path(body_path)
    if not p.exists():
        print(f"STALE {p.name}: no card"); return 1
    card = yaml.safe_load(p.read_text(encoding="utf-8"))["crust_grounding_card"]
    silicate = route_of(body_path)
    body, doc = _load(body_path, silicate)
    dec = read_declaration(doc)
    analogs, bounds = _data()
    bad = []
    if card["declaration_hash"] != declaration_hash(body_path):
        bad.append("declaration side: declaration_hash")
    want = json.loads(json.dumps(solve_free(body_path, dec, analogs, bounds)))
    if card["solve_free"] != want:
        keys = [k for k in want if card["solve_free"].get(k) != want[k]]
        bad.append(f"declaration side: solve-free values {keys}")
    sid = solve_id_now(body, silicate, _card_k({"crust_grounding_card": card}))
    if card["solve"]["solve_id"] != sid:
        bad.append(f"solve side: solve_id {card['solve']['solve_id'][:12]} ≠ now {sid[:12]}")
    if card["solve"]["platform"] != this_platform():
        print(f"note: card platform {card['solve']['platform']}, here {this_platform()} (not a red)")
    for x in bad:
        print(f"STALE {p.name}: {x}")
    if not bad:
        print(f"FRESH {p.name}")
    return 1 if bad else 0


def main(argv=None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    try:
        if a[:1] == ["--check"]:
            if a[1:] == ["--all"]:
                rc = 0
                for c in sorted(CARD_DIR.glob("*.crust-card.yaml")):
                    stem = c.name[:-len(".crust-card.yaml")]
                    rc = max(rc, check(TREE / "engine" / "bodies" / f"{stem}.yaml"))
                return rc
            if len(a) == 2:
                return check(a[1])
        elif len(a) == 1:
            return write(a[0])
        print(__doc__)
        return 2
    except Refused as e:
        print(f"REFUSED {e.rid}: {e.detail}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
