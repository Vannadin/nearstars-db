# 몸 파일의 선언에서 층 적분기 Stack 을 짓는 곳 — 없는 칸은 이름 대고 거절, 판 이동 몸은 밖 (ⓐ1)
"""Build a `thermal_stack.Stack` from a body file (pre-registration `prereg-a1-body-stack.md`, frozen ea6000e1).

    import body_stack
    s = body_stack.body_stack(Path("bodies/mars.yaml"), crust_lambda=10.0)

Where each slot comes from (§1 of the pre-registration):
  structure  — pressure profile, surface gravity, core and planet radii, and the core density (derived: the
               core's mass over its volume, grade derived);
  body file  — age, surface temperature, radiogenic concentrations, and the `thermal_evolution:` block (each field
               value · grade · source · counter_evidence_searched), with this engine's own two start temperatures
               (board 2-85): `mantle.initial_temperature_top`, at the top of the convecting mantle under the lid's
               boundary layer, not a potential temperature, and `core.initial_temperature_top`. The older history's
               `core_initial_temperature` and `mantle_initial_potential_temperature` are not read here;
  derived    — the core's start where the file declares none (`derived_core_start`);
  the model  — Samuel's constants (a_rh, Ra_c, β_u, u₀, the δ_b law, R, the viscosity reference state, the
               start time), the same for every body;
  run choice — the source-form main plate (decision ⑥): P_m at the upper end, the convective volume, the lid's
               heat split like the mantle's, and the still rock above a core colder than the
               mantle's adiabat solved on its own grid (board 2-86). Three options differ from
               `samuel_stack`'s defaults: the Stefan number of the whole convecting mantle (Samuel+ 2021 p. 11; board 2-61); crust below the lid returned
               to the mantle (Morschhauser+ 2011 eq. 23; board 2-62), which is valid only with the third;
               the heat flow at the lid base read with the conductivity of the rock lying there (board 2-79).
               Morschhauser+ reject Mars models that recycle crust, as incompatible with the SNC data; a
               result names the span (`crust_capped_span`). The rest as `samuel_stack`'s defaults.

A body whose `tectonic_regime` is not `stagnant` is refused by name (decision ①): the layer integrator is a
stagnant-lid model. So is one with tidal heat, or with ice above the rock (board 2-103). A missing field is refused by name;
nothing is filled silently. What a body declares, bears on heat and is not read here is named in every answer (`left_out`).

The structure is the old chain's unless `profile` is given; `solver_profile.solve_profile` gives the new solver's.

The file is parsed and every value under it judged by the solver's reader (`solver.from_v1.read_document`, `check_v1`:
one table of kinds, the solver's schema, board 2-91); what is read here is a value the table has judged.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent))     # the repository's root, for the solver's reader
import samuel_model as sm              # noqa: E402
import samuel_structure as sst         # noqa: E402
import samuel_thermal as st            # noqa: E402
import tectonic_regime                 # noqa: E402
from solver import from_v1             # noqa: E402
from thermal_stack import Layer, Stack  # noqa: E402

MOBILE_REFUSAL = ("the layer integrator is a stagnant-lid model — a body with moving plates stays outside it "
                  "until the crust-type stage (ⓧ)")

#: every field `thermal_evolution:` must carry; their kinds, domains and provenance are the table's (board 2-91)
FIELDS = {
    "mantle": ("rho", "cp", "k", "alpha", "latent", "eta0", "e_star", "v_star", "initial_temperature_top"),
    "crust": ("rho", "cp", "k"),
    "core": ("cp", "epsilon"),
    "melting": ("solidus_seam_gpa", "solidus_low", "solidus_high", "liquidus", "melt_extraction_below_pa",
                "delta_t_sol", "crust_reference_fraction", "valid_to_gpa"),
}
#: a third solidus line [from GPa, K, K/GPa], read only when the body's source prints one (board 2-81)
OPTIONAL_TOP = "solidus_top"
#: (group, field) read only when declared
OPTIONAL = (("melting", "solidus_top"), ("crust", "enrichment"), ("core", "initial_temperature_top"))

#: Samuel's model constants — the model's, not a body's (§2); every body gets the same
MODEL = dict(a_rh=st.A_RH, ra_critical=st.RA_CRITICAL, beta_u=st.BETA_U, u0=st.U0_M_PER_S,
             ra_delta_b=(st.RA_DELTA_B_COEFF, st.RA_DELTA_B_EXP), t_ref=st.T_REF_K, p_ref=st.P_REF_PA,
             r_gas=st.R_GAS_J_PER_MOL_K)
T_INITIAL_GYR = st.T_INITIAL_ROW_GYR

#: the source-form main plate (decision ⑥)
RUN_CHOICE = dict(eps_mode="derived", p_m_mode="top", melt_pressure="engine", stefan_mode="total",
                  crust_recycling=True, lid_base_flux="cells", rules="engine", lid_mode="grid", melt_shells=1920,
                  delta_b_cap_fraction=0.5, root_branch="nearest", path_check_every=0, hydrostatic_rho=st.RHO_MANTLE_KG_M3, hydrostatic_g=3.7)
LID_NODES = 161                       # O8 (owner 10-30): samuel_stack's lid default; A1-화성-비트 binds the two


#: Board 2-103: every key of the solver's schema stands in exactly one of the four lists below (test_left_out.py), so a new
#: key fails that test until somebody places it. READ: read here.
READ = ("age_gyr", "surface_temperature_k", "radiogenic_concentration", "tectonic_regime", "differentiated", "thermal_evolution",
        "tidal_heating", "ice_mass_fraction")
#: reaches the history through the structure alone
THROUGH_STRUCTURE = ("mass_earth", "radius_earth", "surface_pressure_pa", "body_class", "basal_iron_number", "composition_intent",
                     "core_mass_fraction", "core_material", "mantle_composition", "core_light_elements", "light_element_fixing",
                     "core_plus_layer_radius_km", "crust_inversion_x0", "crust_inversion_x0_records")
#: says nothing about the heat of a body by itself
NOT_HEAT = ("crust_grounding", "perturber_mass_earth", "semi_major_axis_km", "rotation_period_h", "dynamo_alive", "luminosity_lsun",
            "isolated", "radius_rj", "radius_rj_min", "radius_rj_max")
#: bears on heat and is not read: (what, a key of it). One key to a row, so that test_input_kinds can read the names here
LEFT_OUT = (
    ("basal layer", "basal_layer_thickness_km"), ("basal layer", "basal_layer_density"),
    ("tidal inputs", "k2_over_q"), ("tidal inputs", "eccentricity_forced"), ("tidal inputs", "eccentricity"),
    ("start temperatures of the older history", "core_initial_temperature"),
    ("start temperatures of the older history", "mantle_initial_potential_temperature"),
    ("core temperature today", "core_cmb_temperature"), ("potential temperature today", "potential_temperature"),
    ("lid", "lithosphere_thickness_km"), ("lid", "lid_thickness_km"), ("crust", "crust_thickness_km"), ("crust", "crust_density"),
)
#: the sentence of the answer for each
WHY = {
    "basal layer": "the body declares a layer at the mantle's base; this history has none and treats that depth as ordinary mantle",
    "tidal inputs": "the body declares tidal inputs without `tidal_heating: true`; this history has no tidal heat",
    "start temperatures of the older history":
        "declared for the older history; this one starts from `thermal_evolution`, or from a derived core start",
    "core temperature today": "declared; this history ends at a core temperature of its own and is not fitted to the declared one",
    "potential temperature today": "declared, and the structure was solved with it; this history ends at a mantle temperature of its "
                                   "own and is not fitted to it",
    "lid": "declared; this history grows a lid of its own",
    "crust": "declared; this history grows a crust of its own, with its own density",
}

#: what a structure under a history may be made of: the new solver's layer roles (solver_profile writes them as the material), or
#: the old chain's iron and silicate materials by the start of their names
ROLES = ("core", "basal_layer", "mantle", "crust", "lid")
ROCK_AND_IRON = ("fe_", "silicate")


class Refused(Exception):
    """The body file cannot build a stack — the message names what is missing or why."""


def _declared(rec, key: str, where: str):
    """The value of a key the table has judged: the block's `value`, or the bare value. A list goes on as a tuple."""
    if rec is None or key not in rec:
        raise Refused(f"`{where}.{key}` is not declared")
    v = rec[key]
    v = v["value"] if isinstance(v, dict) else v
    return tuple(v) if isinstance(v, list) else v


def _concentration(rc) -> dict:
    at = "inputs.radiogenic_concentration"
    return {"U": _declared(rc, "U_ppb", at) * 1e-9, "Th": _declared(rc, "Th_ppb", at) * 1e-9,
            "K": _declared(rc, "K_ppm", at) * 1e-6}


def _checked(body_path: Path):
    """The file's inputs, judged by the table of kinds, or `Refused` with the solver's words and this reader's name."""
    doc = from_v1.read_document(body_path)
    if isinstance(doc, from_v1.Refusal):
        raise Refused(f"the layer engine's reader, {doc.where}: {doc.text}")
    try:
        return from_v1.check_v1(doc, Path(body_path).name, layer_engine=True)
    except from_v1._Refuse as r:
        raise Refused(f"the layer engine's reader, {r.refusal.where}: {r.refusal.text}") from None


def read(body_path: Path) -> dict:
    """The body file's slot values, or `Refused` naming the first thing missing or malformed. No structure is solved here."""
    return _read(_checked(body_path))


def left_out(inp) -> list:
    """What the body declares, bears on heat, and this history does not read (board 2-103). A basal layer of thickness 0 is none."""
    given = [(what, k) for what, k in LEFT_OUT if k in inp]
    if "basal_layer_thickness_km" in inp and _declared(inp, "basal_layer_thickness_km", "inputs") == 0.0:
        given = [(what, k) for what, k in given if what != "basal layer"]
    return [{"what": w, "declared": [k for what, k in given if what == w], "why": why} for w, why in WHY.items()
            if any(what == w for what, _ in given)]


def _read(inp) -> dict:
    if "tectonic_regime" not in inp:
        raise Refused("`inputs.tectonic_regime` is not declared")
    reading = tectonic_regime.declared(inp["tectonic_regime"])     # C158 R1 — the one parser
    if reading.refusal is not None:
        raise Refused(f"tectonic_regime: {reading.refusal}")
    regime = reading.value
    if regime != "stagnant":
        raise Refused(f"tectonic_regime «{regime}»: {MOBILE_REFUSAL}")
    if "tidal_heating" in inp and _declared(inp, "tidal_heating", "inputs") is True:
        raise Refused("`inputs.tidal_heating` is true: the layer integrator has no tidal heat, and a history without it would be "
                      "too cold (board 2-103)")
    if "ice_mass_fraction" in inp and _declared(inp, "ice_mass_fraction", "inputs") > 0.0:
        raise Refused("`inputs.ice_mass_fraction` is above 0: the layer integrator has rock up to the surface (board 2-103)")
    # board 2-81: past their range the melting curves go over to the engine's peridotitic ones, a differentiated body's
    if "differentiated" in inp and _declared(inp, "differentiated", "inputs") is False:
        raise Refused("`inputs.differentiated` is false: the layer integrator needs a core, and its melting curves are a "
                      "differentiated body's")
    te = inp.record("thermal_evolution")
    if te is None:
        raise Refused("`inputs.thermal_evolution` is not declared")
    groups = {g: te.record(g) for g in FIELDS}
    out = {g: {k: _declared(groups[g], k, f"thermal_evolution.{g}") for k in keys} for g, keys in FIELDS.items()}
    # optional: solidus_top (board 2-81), Λ (inverted, not fixed, in Samuel's framework) and the core's start (derived
    # without it, board 2-85): None when not declared
    for g, k in OPTIONAL:
        out[g][k] = _declared(groups[g], k, f"thermal_evolution.{g}") if k in groups[g] else None
    rc = inp.record("radiogenic_concentration")
    if rc is None:
        raise Refused("`inputs.radiogenic_concentration` is not declared")
    out["body"] = dict(age_gyr=_declared(inp, "age_gyr", "inputs"),
                       t_surface=_declared(inp, "surface_temperature_k", "inputs"), concentration=_concentration(rc))
    return out


def derived_core_start(curves, p_cmb_gpa: float) -> dict:
    """The core's start temperature where none is declared: the mantle's solidus at the body's own core-mantle boundary
    pressure, on the body's curves. The owner's rule (7 December) is a range, solidus to liquidus; taking its solidus end
    for any body is directing's extension (board 2-85), so the note names the other end too."""
    curve = sm.melt_curves(curves)
    return {"value": curve.sol(p_cmb_gpa), "liquidus_end": curve.liq(p_cmb_gpa), "grade": "derived", "pressure_gpa": p_cmb_gpa,
            "rule": "no core start declared: the mantle's solidus at the core-mantle boundary, on the body's melting curves "
                    "(Noack & Lasbleis 2020, eq. 21, «warm», after Stixrude 2014); the range runs up to the liquidus there"}


def body_stack(body_path: Path, *, crust_lambda: float | None = None, profile=None) -> Stack:
    """The stack for `body_path`. The crustal enrichment Λ is the caller's `crust_lambda` if given, else the body
    file's `thermal_evolution.crust.enrichment`, else refused by name (directing, 09-26: an optional body field
    that a run argument overrides). `profile` may be passed to skip re-solving the structure (it must be this
    body's)."""
    inp = _checked(body_path)
    v = _read(inp)
    lam = crust_lambda if crust_lambda is not None else v["crust"]["enrichment"]
    if lam is None:
        raise Refused("`thermal_evolution.crust.enrichment` is not declared and no `crust_lambda` was given")
    prof = profile if profile is not None else sst.mars_profile(Path(body_path))   # name only — any body file
    other = sorted({m for m in prof.material if m not in ROLES and not m.startswith(ROCK_AND_IRON)})
    if other:                                  # the structure decides, not a key: a preset can bring water without one (55)
        raise Refused(f"the structure holds {', '.join(other)}: the layer integrator has only iron and dry silicate rock (board 2-103)")
    r_p, r_c = prof.radius_m, prof.core_radius_m
    if not r_c > 0.0:
        raise Refused("the structure has no core: the layer integrator is for a differentiated body")
    m_core = prof._interp(prof.m, r_c)
    rho_core = m_core / (4.0 / 3.0 * math.pi * r_c ** 3)    # derived: the core's mass over its volume (decision ③)
    M, C, K, L = v["mantle"], v["crust"], v["core"], v["melting"]
    p_cmb = prof.pressure(r_c) / 1e9
    curves = sm.CurveSet(seam_gpa=L["solidus_seam_gpa"], low=L["solidus_low"], high=L["solidus_high"],
                         liquidus=L["liquidus"], top=L[OPTIONAL_TOP], valid_to_gpa=L["valid_to_gpa"])
    try:
        sm.melt_curves(curves).check_to(p_cmb)
        start = derived_core_start(curves, p_cmb) if K["initial_temperature_top"] is None else None
    except sm.Refused as e:
        raise Refused(f"thermal_evolution.melting: {e}") from None
    layers = [
        Layer("core", "lumped", 0.0, r_c, {"t0": K["initial_temperature_top"] if start is None else start["value"], "inner_core": None, "rho": rho_core,
                                            "cp": K["cp"], "epsilon": K["epsilon"]}),
        Layer("mantle", "convective", None, None,
              {"t0": M["initial_temperature_top"], "eta0": M["eta0"], "e_star": M["e_star"], "v_star": M["v_star"],
               "volume": "convective", "bottom": "tbl", "rho": M["rho"], "cp": M["cp"], "k": M["k"],
               "alpha": M["alpha"], "latent": M["latent"]}),
        Layer("lid", "conductive", None, r_p,
              {"nodes": LID_NODES, "fixed_m": None, "crust_lambda": lam, "source_heat": True,
               "rho_crust": C["rho"], "cp_crust": C["cp"], "k_crust": C["k"]}),
    ]
    body = dict(v["body"], t_initial_gyr=T_INITIAL_GYR, curves=curves,
                melt_extraction_below_pa=L["melt_extraction_below_pa"], delta_t_sol=L["delta_t_sol"],
                crust_reference_fraction=L["crust_reference_fraction"])
    if start is not None:
        body["core_start_note"] = start
    s = Stack(layers, profile=prof, g=prof.gravity(r_p), options=dict(RUN_CHOICE, **MODEL), body=body)
    s.left_out = left_out(inp)
    return s
