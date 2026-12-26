<!-- 옛 엔진에 있고 새 엔진(solver/)에 없는 것 목록 — 지휘석 요청 12-22 -->
# What the old engine did that the new engine (solver/) does not (12-22)

Compared: the old playground (branch `playground`, tip c3102443, `engine/tools/playground/`), which calls the old
`engine/interior.py` at that tip through `interior._from_state`, against `solver/` at engine/prototype 300cfdd7.
I only read code. I did no new runs for this list. Where a row cites a run, it is one from 12-21 (selfcheck logs in
this folder, or `samples/*.json`). "Absent" means the word or the path is not in `solver/*.py` outside tests.
I give no size guesses. I could not ground any of them by reading.

Status words: **absent** (no such path), **refuses** (the solver names a refusal), **different input** (same goal,
asked another way), **present** (the solver does it; the playground may not show it yet), **untried** (the code
seems to allow it, but no run checked it).

## A. Ways of solving

| # | Old feature (file : function) | solver/ at 300cfdd7 | Evidence |
|---|---|---|---|
| A1 | Composition presets by name: `iron`, `earth_like`, `silicate`, `water`, `gas_giant` (`interior.py : COMPOSITIONS`, used by `solve(composition=…)`) | **different input**: no preset names. You declare layers one by one, with a material for each. | `solver/body.py` layer list. INPUTS_TABLE.ko.md §1 |
| A2 | No composition, but a radius: pick the free axis by itself (core fraction if denser than pure rock, ice fraction if lighter) and solve for it (`infer_composition`) | **different input**: you choose the closure yourself (density_factor, core S, initial_porosity, a layer's mass). Nothing picks between "more iron" and "more ice" for you. | `solver/closure.py`. The v2 radius box offers only the four |
| A3 | Two-axis band (core fraction × ice fraction) that fits the radius, narrowed by an observed C/MR² (`infer_three_layer`) | **absent** | no `three_layer` and no nmoi input in solver/ |
| A4 | Core sulphur fitted to a declared core(+basal layer) radius, with O and C held at the box floor or ceiling (`fit_sulphur_to_core_radius`, `read_sulphur_anchor`, `LIGHT_ELEMENT_PINS`) | **different input**: the only observation a closure fits is the body radius (`body.py:244,251`). An S closure exists. A core radius can only be declared as the core layer's size (`radius_from_centre`), so "fit S to the core radius" becomes "declare the core size, fit S to the body radius". Not the same problem, and I did not test it. The O/C "box floor/ceiling" names are gone. You type O and C. | `solver/body.py:17,244`. Old: `interior.py : _infer_from_state` |
| A5 | Refusing a body with no composition and no radius, and naming why (`_infer_from_state`) | **present** in a new form: you can't build a body without layers | — |
| A6 | Gas-envelope planets: `gas_mass_fraction`, `envelope_z`, `envelope_z_profile`, `envelope_z_rock_fraction` (`solve`). Jupiter and Uranus test anchors on the old page | **untried**: there is an `envelope` role, and validate checks that an envelope layer uses an envelope-class material (`validate.py:447`). No Z-mixing input. No run of mine solved one. | `solver/validate.py:447-454`. Old: `test_giant.py`, `test_ice_giant.py` anchors |
| A7 | Brown dwarfs and stars, through a separate fluid path (`FLUID_CLASSES`) | **absent** | no `brown_dwarf` in solver/ |
| A8 | Undifferentiated body (`differentiated=False`, chondritic rock) | **different input**: no body flag. The old material `silicate_chondritic` is still selectable as a layer. | INPUTS_TABLE.ko.md §2 material list |
| A9 | Serpentinised mantle (`serpentinisation`, antigorite) | **absent** | no `serpentin` or `antigorite` in solver/ |
| A10 | Rock mixed into the mantle or ice (`mantle_rock_fraction`, `crust_rock_fraction`), and a partial differentiation front (`differentiation_front`) | **absent** | no such inputs in solver/ |
| A11 | Porous crust (`crust_porosity`, `PorousCrust`) | **absent** as a crust switch. Body-wide porosity with an initial value and a closing pressure is **present** (Dante style). | `solver/body.py`, `crust_ground.py` |
| A12 | Porosity cap (`porosity_cap`) | **different input**: `porosity_p_cap` (a pressure), not a cap on the fraction | v2 layer params |
| A13 | Ammonia in the ice (`ammonia_mass_fraction`) | **absent** as an input. Only the ammonia table's isotherms are read, for a material view. | `solver/legacy_materials.py:392` |
| A14 | Basal layer from an iron number (`basal_iron_number`, `_basal_silicate_state`) | **different input**: the basal layer takes a declared density (`silicate_basal_const`) | INPUTS_TABLE.ko.md §2 |
| A15 | One boundary jump for the whole body (`boundary_temperature_jump`) next to named jumps | **different input**: named jumps per interface only | `solve._jump` |
| A16 | Isothermal layers | **refuses**: `thermal_isothermal_not_in_phase1` | `solver/solve.py:1339` |
| A17 | A layer sized as "thickness above another" | **refuses**: `thickness_above_not_in_phase1` | `solver/solve.py:1343` |
| A18 | A conductive lid on a body whose radius is inverted (Mars style), and a crust on top | lid: **refuses**, `lid_on_inversion`. Crust without a lid: solves for the mantle's density factor (Mars, Venus), **refuses** any other closure, `crust_on_inversion` | `_not_yet` in `solver/solve.py`. v2 «뚜껑·지각 끄고 풀기» |
| A19 | Bulk start for any composition: the old path built its own silicate per call | **refuses** unless a mantle table was built for that exact composition: `input.no_table_for_composition`. Only the Khan Mars-like start resolves. A 3e-19 shortfall refuses with `input.bulk_core_draw_short`. | 12-21 runs (selfcheck_1221_slow.log) |

## B. Outputs the old page showed that the new Answer does not carry

The new Answer's quantities (Earth and water samples): radius, nmoi, core_pressure, core_temperature, core_radius,
cmb_pressure, core_mass_fraction, core_radius_fraction, cmb_temperature, and lithosphere_thickness where the body has a lid (`samples/earth.json`, `samples/water.json`).

| # | Old output (`interior.py : solve` values, or `_from_state`) | New Answer | Evidence |
|---|---|---|---|
| B1 | `ice_mass_fraction` (a value, declared or inferred) | **absent** as a quantity | samples |
| B2 | `ocean_thickness`, `ice_shell_thickness` (km) | **absent** as quantities. The water zones carry phase crossings with r, so the page could derive them. It does not yet. | samples zones |
| B3 | `crust_thickness` (km) | **absent** as a quantity. The crust zone has top and base. | samples zones |
| B4 | `silicate_melt_state`, `silicate_melt_fraction_max` (does the mantle melt, and how much) | **absent** | no melt verdict in solver/. `melt_fraction` is only in `legacy_materials.py` |
| B5 | `ice_column_state` (frozen, ocean, …) | **absent** | — |
| B6 | `basal_silicate_state`, `basal_layer_thickness_km`, `core_plus_layer_radius_solved_km` | **absent** as values. A basal layer, if declared, shows as a zone. | — |
| B7 | `bulk_porosity`, `voids_expected` | **absent** | — |
| B8 | `cmb_temperature_core` next to `cmb_temperature_mantle` | **different**: only the mantle side (`cmb_temperature` is t_up). The 05fabfdf page shows the core side itself. | `solve._jump`. v2 core-T card |
| B9 | `figure_relaxation`, `maxwell_time_mantle_top`, `relaxation_threshold_max` (`_from_state` + `rheology.relaxation_verdict`, which needs `age_gyr`) | **absent**: no age input and no rheology | no `relaxation` or `age_gyr` in solver/ |
| B10 | `converged`, `unconverged_solvers`, `bracket_invalid`, `substituted_solvers` as values | **different**: no "unconverged answer". It refuses with `unconverged` instead. Fallbacks and substitutions sit in each quantity's provenance. | `solver/solve.py:1273, 2022`. Quantity provenance in samples |
| B11 | Integrator γ values (`_integrator_gamma_values`) | **different**: as a provenance extrapolation line plus a `material_band` note | samples |
| B12 | Regime string `integrated_<phases>` | **different**: zones with layer, material, label, crossings | samples |
| B13 | Calibrated vs analog grade from the declarations (`solve`, grade expression) | **different**: a per-quantity grade, worst taken over the Answer | `solver/result.py:414` |
| B14 | Note comparing a declared radius with the result ("off by x %, infer instead") | **absent**: a given radius is a closure target, not a check | — |
| B15 | Core state: liquid outer core and solid inner core, ICB pressure | **absent** in solver/. The old `core_state` node does it, labelled on the page (05fabfdf). | v2 `coreNote`, core-state card |
| B16 | Density ρ and gravity g profiles | **absent** in profiles (m, r, P, T only). The page now derives both from m and r. The old page's ρ was also a display value from Δm/Δr³, and g = Gm/r² can be derived. | samples `profiles` |

## C. Inputs the old page took that the v2 page dropped

The old page took any key in `structure_grid.structure_keys()` (25 keys). v2 keeps mass, core fraction, ocean
fraction, potential/surface temperature, lid and crust, jumps, radius (as a closure), and porosity (Dante).
Dropped, each for a reason in A:

| Old key | Why dropped | Row |
|---|---|---|
| `composition_intent` | no presets | A1 |
| `gas_mass_fraction`, `envelope_z` | envelope untried | A6 |
| `differentiated` | no body flag | A8 |
| `basal_iron_number` | basal is density-declared | A14 |
| `core_plus_layer_radius_km`, `light_element_fixing` | S fit targets body radius | A4 |
| `porosity_cap` | different input | A12 |
| `age_gyr` | no relaxation output | B9 |
| `tidal_heating` | the old page used it only for the void verdict (B7). solver/ has `solver_flags` (body.py:254) but no reader of mine. | B7 |
| `radiogenic_concentration`, `tectonic_regime`, `mantle_initial_potential_temperature`, `core_initial_temperature` | read by the old thermal nodes, not the structure. Neither page solves those. | — |
| `ice_mass_fraction` as a free inverse axis | see A2 | A2 |

The old page's Europa anchor works as a stack in v2 (small mass, iron core, silicate, water). Jupiter and Uranus wait
on A6.

## D. Page features

| Old page | v2 |
|---|---|
| Progress bar with % and ETA (`hooks.py` residual fractions) | live trial curves. No % and no ETA. |
| Stop button | present (kills the solve process) |
| Shot curves for T, P, ρ, g | T, P, ρ, g (ρ and g derived by the page, B16) |
