# Playground v2 — the playground on the rewrite engine (`solver/`)

A local page that builds a body, solves it with `solver.solve.solve`, and shows what the solver returned:
quantities (with grade, band or band reason, sensitivity), located layer boundaries, P(r) and T(r) profiles,
phase zones, range flags, every Note, the `missing` list, and a Refusal verbatim (id, where, text, evidence).
Numbers are the solver's own JSON (`result.plain`), not rounded. Nothing under `solver/` is changed; the tool
imports it from outside.

## Start

```
engine/tools/playground_v2/start.sh            # opens http://127.0.0.1:8766/
```

It uses the gate's Python 3.12 read-only (`PG2_PYTHON` overrides). The old playground keeps port 8765.

## What works

- **Presets** (bodies as the solver's own loaders give them): Earth-type (`earth.yaml`), Mars (`mars.yaml`), Venus
  (`venus.yaml`), water body (a body document
  with an ocean on top and the mantle on its own potential temperature, read by `solver.validate`, which adds the
  lithosphere under the ocean), Pandora (`pandora.yaml`), Dante (`dante_fixture.yaml`).
- **The read**: every preset solves on the new silicate read (`silicate_records` on), as the shipped bodies do
  (`solver/data/silicate_routes.yaml`). «고급» can switch it off for the old read, which takes seconds and gives other
  values; such a result carries one line saying so. The legacy materials solve on the old read only, so the page
  switches the two together. It does not offer them for Mars and Venus, nor for the water body (they have no `h2o`). Mars and Venus are loaded for the new read only (their core value was found on
  it), so the page does not offer the switch for them; a spec that turns it off gets the solver's refusal `crust_x0_route`.
- **Mars and Venus** come with the radius given: the solver finds the mantle's density factor, and the core keeps the file's own
  value. «엔진이 계산» drops that fit and solves for the radius. When mass, potential T or radius differs
  from the file, the page says that the core stays as found for the real planet. On the new read no other preset can look for the density
  factor (`crust_x0_route`); the chooser greys it out and says to switch the read. When the porosity is
  what the solver looks for, that layer is on the old read even with the new one on (`SILICATE_LEGACY_AXES`); the result says so.
- **Quick fields** up front: mass, mantle potential T or ocean surface T, core mass fraction, ocean fraction, lid on/off.
- **Radius on the front row**, under mass: «엔진이 계산» (closure R) or «내가 정함» (slider + km). With «내가 정함» the
  page offers what the engine finds instead (core mass fraction, density_factor, S on an fe_alloy_hp core, initial
  porosity). Each choice is built as the «고급» closure buttons build it, then checked by `/api/precheck`, which calls
  the steps `solve._solve` runs before the first pass, in its order (Body checks, `_not_yet`, `registry_for`, `_views`,
  the x₀ route guard, `surface_start`). A refused choice is greyed out with the solver's id and text. «ok» means not refused before the
  first pass. When the refusal is crust/lid_on_inversion, «뚜껑·지각 끄고 풀기» sets the lid switch off and solves.
  selfcheck checks every case: a precheck refusal must be the solve's own refusal, same id and text.
- **Sliders** on every numeric field (quick, «고급», bulk), each next to its number box. The slider ranges are display
  ranges, not solver limits. A typed value outside the range is sent as typed.
- **Bulk elements** as slider rows: majors (Fe O Si Mg Al Ca Na S Ni) up front, the rest folded. A live 합계 bar shows
  the sum. If the sum is off 1 by more than 1e-12, the values are divided by the sum when sent, and the column «보낼 값»
  shows what goes. Otherwise the typed values go unchanged, so an untouched fixture keeps its exact composition key.
- **«고급» fold**, filled from `/api/describe` with the values the solver reads:
  - a layer editor: add, remove and reorder layers; role, material (registry records and legacy materials), extent
    kind and value, thermal kind, isothermal T, composition (alloy light elements, silicate_decl oxide wt%), params
    (density, density_factor, initial_porosity, porosity_p_cap, …);
  - closure kind, fit name, layer and range, and radius; surface P source, P and T_s; a T jump per boundary;
  - Options: silicate_records, materials (registry / legacy), sensitivity_dt, fixed_dr. The tolerance constants are
    registered and not offered.
  An untouched row keeps the preset's layer object (its declared provenance included); a changed field becomes a
  declaration with grade «declared» and source «playground v2 (owner edit)». Combinations the solver does not accept
  show as its refusal, or as «천체 형식 거절» when the Body type checks reject them before a solve.
- **Radius given**: buttons set the closure. The solver then finds one free quantity: a layer's mass fraction
  (boundary_mass), or a composition value (mantle density factor, core S on an alloy record, initial porosity). The
  found value is shown first. It is the root `solve()` returns as its second value, because density_factor and S are
  not Answer quantities. A body with a conductive lid refuses both closures
  (`lid_on_inversion`). A body with a crust and no lid (Mars, Venus) takes only the density factor (`crust_on_inversion`).
- **Live view**: `run_one.py` wraps `solve.inward` (one trial pass) in its own child process only. It calls the
  original, logs x, F, R, boundaries and thinned profiles per pass to `<out>.live`, and returns the same object. The
  page redraws the cross-section (layers by role and material, radii to scale), P/T profiles and the trial-R trail
  each second. The granularity is per pass, not per step. `PG2_LIVE=0` turns the hook off; selfcheck shows identical
  bytes with it on and off.
- **P(r), T(r), g(r) and ρ(r)** are drawn with uPlot (`vendor/uplot/`, version and sha256 in its NOTICE): one line per run, layers
  as background bands, dotted phase-zone edges, a hover or arrow-key read-out (linear between the solver's own points,
  inside the layer that holds that radius), drag to zoom all plots, a log-pressure switch (points at P = 0 cannot be
  drawn on it), and a table of the solver's points. The two-run compare overlays both runs on the same axes. During a
  solve the same chart is updated in place, so zoom, focus and the read-out survive each pass.
  On the log axis the line between two points is straight in log P while the read-out is linear in P, so between points
  they differ slightly (up to about 12 % in Earth's crust); at the solver's points they agree.
- **When there is no answer**, the page lists every radius (or other closure value) the solver tried, with the solver's own
  text for each refusal; the solver's outcome carries only one of them (when none solved, the smallest radius's or that of a shot between two radii). The worker
  reads the list from `closure.solve_scalar`'s own result and words it with `solve._to_refusal`, changing neither. A solve
  can scan more than once, so the list is shown only when it matches the outcome's own evidence; `solve.two_roots` gets none. If the
  core-side temperature was set, the table of passes stays on the page too.
- **What the scan says**: when the solver knows on which side of the tried radii the answer would lie (`scan_sides` in the
  refusal's evidence), the page says which end of the range to move. When the answer was found between two refused
  radii (note `radius_scan_gap`), the page says so, and that it is not proven to be the only one.
- **Lid**: a layer whose size kind is `derived_thickness` has no number; the solver finds its thickness
  (`lithosphere_thickness` in the answer). The solver decides on the lid when it reads the body, before the «고급»
  edits, so an edit does not add one. A step typed above a layer with its own potential temperature is refused by the
  solver's own rule (`bodies._own_t_pot_check`).
- **Gravity and density** are not solver output. The page derives them from the solver's own m and r points:
  g = G m/r² with G from `solver/rhs.py`, and ρ = the mean density of the shell between a point's two neighbours in
  the same layer (one-sided at a layer's ends). So ρ blurs a jump inside a layer over the points next to it. The
  surface gravity card and the compare row use the outermost point. The page marks these values as its own.
- **Phase zones** (`Answer.zones`) are drawn as dashed sub-bands inside a layer and listed with Korean names, marked
  as computed results, not inputs. The new read gives one zone per mineral set, plus «band:» strips where it blends sets. The page
  joins neighbours that get the same name (upper mantle, transition zone, lower mantle, D″) and shows a strip that blends two
  names as «A·B 섞임»; the table lists every zone. It names only what the answer names. A strip is as wide as the read's grid
  cells, so its edge is not the exact place of a phase change; the page says so. Two stacked silicate layers are accepted by the solver and can be built in the
  editor.
- The page is in Korean: sliders with units (slider range is display only; the solver decides), key numbers first
  with the raw solver value under each, collapsible tables, the last 6 runs with a two-run compare. A refusal shows
  a Korean sentence and the inputs it likely came from (marked «추정»), then the solver's id, where and text verbatim.
- **Stop** kills the running solve: each solve is a child process in its own session, stop is `killpg` of that
  group only (TERM, KILL after 3 s). Stopping the server stops its running solve too.
- `selfcheck.py`: one case per input group, each solved directly (bodies built by hand from the solver's loaders and
  test helpers, not through `bodies.py`) and through the adapter with the page's own spec; canonical bytes
  (`result.canonical`) must be identical and refusal text verbatim. Cases named «new read» are on the page's default read,
  the others on the old one. `--map-only`
  checks the Korean refusal map against `solver.refusals.REGISTRY`.

## What does not

- Old-page fields with no Body input behind them are dropped, not faked (see `INPUTS_TABLE.ko.md`).
- Europa / Jupiter / Uranus anchors: no body files in the new engine; a similar stack can be built in the editor.
- No live trial curves (the old `hooks.py`); the page shows elapsed time only.
- One solve at a time.
