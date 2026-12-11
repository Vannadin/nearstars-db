---
name: nearstars-add-star
description: >
  Add a star (or binary/multiple system) to the NearStars KSP mod database
  pipeline. Trigger this skill whenever the user wants to add any stellar
  system to the project — phrases like "X 별 추가해줘", "add Y star", "GJ
  XXX 추가", "(별 이름) 데이터 만들어줘", "이 시스템도 데이터베이스에
  넣자", or any time the conversation involves expanding the target_list to
  include a new star. The DB layer is distance-agnostic; downstream cfg
  writers (Kopernicus ~50 ly, Principia ~80 ly) handle their own range
  limits. Also use this skill when the user says "이거 Phase 2로 격상" or
  "정밀 큐레이션 해줘" for an existing star — the same procedure applies to
  the curation upgrade. Do NOT use this skill for writing Kopernicus or
  Principia cfg files (those are downstream of the DB); use kopernicus-cfg
  for that.
---

# NearStars — Add Star to DB

This skill executes the full pipeline-driven workflow for adding one or more
stellar components to `db/systems/`. The user has delegated the small
decisions (Gaia ID lookup, recommended-measurement selection, default
planet-curation depth); follow the policies in user memory rather than
asking each time.

---

> **Scope.** This skill drives the **workflow and judgment** of adding a
> star — pre-research, when to escalate Curation Phase, Korean trigger
> phrases, edge-case decisions. The **field-level schema** for every
> file the skill edits (`target_list.json`, `stellar_props_curated.json`,
> `binary_orbits.json`) is defined in
> [`docs/reference/adding_stars.md`](../../../docs/reference/adding_stars.md);
> consult that file for what each key means and how to obtain its value.
> This skill assumes the schema is known and focuses on the *when* and
> *why*.

---

## Trigger Recap

You are running this skill if any of these hold:
- The user explicitly named a star and asked to add it to the database.
- The user asked to expand the project to cover a new system.
- The user requested Phase 2 (full literature) curation for a system that
  already exists in the DB.

If the request is about generating a Kopernicus or Principia cfg, stop —
that's the `kopernicus-cfg` skill and runs downstream of this DB.

---

## Workflow Overview

```
1. Pre-research            ← look up Gaia DR3 ID, distance, structure, planets
2. File edits              ← target_list, stellar_props_curated, conditional files
3. Planet curation         ← Phase 1 default (Phase 2 if user requested)
4. Pipeline run            ← ./run_pipeline.sh (or just build_systems if no fetch needed)
5. Verify                  ← inspect output JSON, validate.py FAIL=0
6. Report                  ← summary to user
```

Each step is detailed below. For full templates, decision trees, and edge
cases, see the `references/` files when you reach the relevant step.

---

## Step 1 — Pre-research

Goal: gather everything you need so the rest is mechanical edits.

For each component of the system, you need:

| Required | How to find |
|---|---|
| Common name (e.g. "GJ 412 A") | User-provided |
| Distance | SIMBAD or RECONS — record it. No hard limit at the DB layer; note >50 ly in `meta.notes` since downstream Kopernicus cfg ignores it |
| Gaia DR3 `source_id` | SIMBAD `ident` table — see `scripts/lookup_gaia.py` |
| Component structure (single/binary/triple) | SIMBAD or discovery paper |
| V magnitude (only if Gaia-saturated, V<~6) | Hipparcos / SIMBAD |
| Mass/radius literature values | NASA ADS — method-priority |
| Planets (auto-fetched, but check if recent) | NASA Exoplanet Archive |
| Mutual orbit if binary/multiple | Pourbaix, WDS, Sixth Orbit Catalog |

Run the helper script when you have a candidate name:

```bash
python3 .claude/skills/nearstars-add-star/scripts/lookup_gaia.py "GJ 412 A"
```

It returns Gaia DR3 source_id (if any), SIMBAD canonical name, distance, V
magnitude, and component flags. If SIMBAD returns nothing, the name is
ambiguous — try alternate names or escalate to user.

### Stellarium Web skysource ID lookup — automatic

`docs/index.html`'s Stellarium button falls back to `stellarium-web.org`
when the desktop app at `localhost:8090` is offline. The fallback needs
a noctuasky-resolved catalog ID. Pre-computing it at star-addition time
(a) makes the click instantaneous and (b) survives noctuasky outages.

**`run_pipeline.sh` runs this automatically as step 5/7.** New
components are queued; already-mapped components are skipped
per-component. No manual action required after appending a new system
to `target_list.json`.

Manual invocations for debugging / targeted work:
```bash
python3 scripts/pipeline/fetch_stellarium_ids.py                # new components only
python3 scripts/pipeline/fetch_stellarium_ids.py --retry-failed # re-query null entries
python3 scripts/pipeline/fetch_stellarium_ids.py --only "Procyon,GJ 412 A"
python3 scripts/pipeline/fetch_stellarium_ids.py --dry-run      # print only, no save
```

Lookup procedure (inside the helper):
1. Try the component name directly against the noctuasky API.
2. On failure, walk the SIMBAD `ident` table (GJ, HIP, HD, Bayer
   designation, etc.) and try each alias.
3. If both fail, store `null` — the HTML runtime path retries at click
   time, so a `null` here is harmless.

Result is saved in place to `db/target_list.json` under each system's
`stellarium_ids: {component: id}` field.

---

## Step 2 — File edits

Edit only the files needed for the case. The pipeline merges raw + curated
on next run.

| File | When to edit | What to add |
|---|---|---|
| `target_list.json` | **Always** | One new entry — system/components/gaia_source_ids/binary |
| `db/stellar_props_curated.json` | **Almost always** | Mass + radius measurements per component |
| `scripts/pipeline/fetch_photometry.py` `HIPPARCOS_V` | If Gaia-saturated bright star (V<~6) | Hardcoded V magnitude with comment |
| `scripts/pipeline/fetch_stellar_props.py` `SIMBAD_ALIASES` | If SIMBAD canonical name differs from `target_list` name | `"our name": "SIMBAD name"` |
| `db/binary_orbits.json` | If multiple star system | Mutual orbit block |
| `db/planets_curated.json` | If host star has confirmed planets (Phase 1) | Per-planet orbital + physical literature values. NASA-Archive-listed planets are auto-filled by Step 3's `build_curated_from_ps.py`; edit manually only when the planet isn't in Archive or needs additional supplementation |
| `db/stellar_props_curated.json` (auto) | Auto-updated by Step 3 batch run | Adds NASA `pscomppars` `st_mass`/`st_rad` values with `method: "unverified"`. PRESERVED_HOSTS and any star with existing mass/radius_measurements are protected |

**Exact schemas and examples are in [references/file-edits.md](references/file-edits.md). Read it before editing any file.**

---

## Step 3 — Planet curation depth

Default = **Phase 1** (memory: `feedback-planet-curation`).

**Batch path (preferred — works for 1 host or many)**:

```bash
# 1) Fetch default_flag=1 paper rows from NASA Archive ps table
python3 scripts/pipeline/fetch_planets_ps.py
#    → db/planets_ps_default.json

# 2) Build curated JSON (Crossref resolves DOI)
python3 scripts/pipeline/build_curated_from_ps.py
#    → updates db/planets_curated.json + stellar_props_curated.json
#    Auto-added entries get method="unverified" (replace on Phase 2 escalation).
#    PRESERVED_HOSTS (α Cen A/B, Barnard, etc — manually curated) are protected.
```

Run these two after appending a new host to `target_list.json` and every
NASA-Archive-listed planet receives a per-paper bibcode automatically.
Direct ADS access via WebFetch fails (JS-rendered SPA), so this batch
path is effectively the only automation route.

**Manual path** (planets not in NASA Archive — fresh discoveries etc.):
- Identify the discovery bibcode (from NASA `ps.pl_refname` or SIMBAD ref)
- Add the entry directly to `db/planets_curated.json`
- For RV-detected planets missing `omega_deg`/`tperi_bjd` in NASA Archive,
  check DACE (`https://dace.unige.ch/exoplanets/?planet=<name>`)
- Transiting planets fall back to TEPCat automatically — no extra step

### Phase 2 trigger

Phase 2 escalation is **system-level** and requires an explicit user request.
Korean signal phrases are kept verbatim since the user routes Phase 2 by
phrase recognition.

| User signal | Action |
|---|---|
| "Phase 2 로 격상해줘", "정밀 큐레이션 부탁해" | Escalate |
| "이 시스템 인게임에 구현하자", "X 풀 큐레이션" | Escalate |
| "이 별 더 깊이 봐줘", "자료 더 모아줘" | Confirm first — "Phase 2 (in-game-implementation depth) 으로 진행할까요?" |
| User cites a single specific paper | Stay in Phase 1 — add only that paper to curated |
| Default add-star request | Phase 1. Do NOT prompt the user about depth |

### Phase 2 prerequisites (working trio, CLAUDE.md › Gotchas)

Phase 2 is 1-2 hours per system, so the work itself is non-trivial.
Before writing any code, create two files in the working directory.

- `checklist.md` — per-planet items as checkboxes, ticked as you go
- `context-notes.md` — rationale for paper selection, tiebreakers,
  method-tier conflict resolution. Append continuously during the work.

`build_systems.py` accepts array-form `physical`/`orbital`/`environment`/
`atmosphere` since 2026-05-21 (Phase 2 schema expansion). `schema.py`
enforces method whitelist + exactly-one `recommended: true` per array.
See [references/planet-curation.md §Phase 2](references/planet-curation.md)
for the full procedure and the eight stellar measurement categories
now supported (mass / radius / teff / luminosity / age / metallicity /
rotation / activity).

Details, manual ADS workarounds, and the curated.json schema:
[references/planet-curation.md](references/planet-curation.md).

---

## Step 4 — Pipeline run

If you only added/changed curated files and `target_list.json`, **and** the
star is already in `astrometry_raw.json` from a previous run:

```bash
python3 scripts/pipeline/build_systems.py
python3 scripts/pipeline/validate.py
```

Otherwise (new star — no raw data yet):

```bash
./run_pipeline.sh
```

This runs all four fetches (Gaia, SIMBAD, NASA Archive, photometry) plus
build + validate + site build. ~5 minutes for full run, dominated by
SIMBAD OID lookups (~2s/star).

If you used the Step 3 batch path, `fetch_planets_ps.py` +
`build_curated_from_ps.py` run once separately from `run_pipeline.sh`,
and `build_systems.py` then absorbs the result (priority order:
curated > tepcat > nasa_archive).

`validate.py` checks:
- raw file schemas (astrometry/photometry/stellar_props)
- `binary_orbits.json` schema (§4b/4c)
- `stellar_props_curated.json` schema — method whitelist, ≤1 recommended:true (§4d)
- `planets_curated.json` schema — orbital/physical keys + provenance (§4e)
- `db/systems/*.json` derived consistency

---

## Step 5 — Verify

After the pipeline finishes, inspect the new file:

```bash
python3 -c "import json; d=json.load(open('db/systems/<filename>.json')); print(json.dumps({k:v for k,v in d.items() if k!='planets'}, indent=2)[:1500])"
```

The `<filename>` is the canonical file slug — `scripts/pipeline/_naming.py::to_filename`
derives it from the host name and `build_systems.py` calls that function.
Rule: lowercase + strip apostrophes + non-alphanumeric runs collapse to `_`.

Examples:
- `Barnard's star` → `barnards_star.json`
- `Teegarden's Star` → `teegardens_star.json`
- `TRAPPIST-1` → `trappist_1.json`
- `Alpha Centauri A` → `alpha_centauri_a.json`
- `40 Eridani A` → `40_eridani_a.json`

You don't construct this manually — the build derives it. But when
referencing the file in checklists, notes, or other skills, use the
same rule (the URL slug variant uses `-` instead of `_`; see the
nearstars-phase3 skill).

Checklist for each new component:

- [ ] File exists at `db/systems/<filename>.json`
- [ ] `stars[0].raw`: ra/dec/parallax/proper motion not null
- [ ] `stars[0].derived.position_ulp_km` is reasonable (~1e-2 to 1e-3 km for 10-50 ly)
- [ ] `stars[0].principia.gravitational_parameter_km3_s2` not null (else curated mass missing)
- [ ] `stars[0].principia.mean_radius_km` not null (else curated radius missing)
- [ ] If binary: `binary_orbit` block present (primary) or `binary_orbit_ref` (sibling)
- [ ] If planets: each planet has `derived.semi_major_axis_m` and `mass_kg`
- [ ] `validate.py` reports `FAIL: 0` (WARN is OK for known-missing data)

If any item fails, see [references/troubleshooting.md](references/troubleshooting.md).

---

## Step 6 — Report

Summarize back to the user:

```
<star name> 추가 완료.
- Gaia DR3 ID: 12345...  (or "없음, Hipparcos 폴백")
- Distance: 8.2 ly
- Components: 1  (or "binary: A+B")
- Planets: 2 confirmed (b, c)
- Mass source: <Author Year>, <method>
- 파일: db/systems/<filename>.json
- validate.py: FAIL 0, WARN N
```

If any value was assumed or estimated (e.g. inclination unknown → null in
DB), note it explicitly so the user knows what the Kopernicus writer will
have to fill in later.

If you filed a new entry in `docs/reference/archive_issues.md` during this
work, surface it as a separate line in the report (`- Archive issue
filed: Issue N — <one-line summary>`) so the user can choose whether to
escalate to the catalog maintainer.

---

## Key Policies (from user memory)

These are the user-confirmed defaults. Do NOT ask the user about them.
Memory references use `[[memory-name]]` — the LLM loads memory by name
from the user's memory store, not by file path.

- **Gaia ID lookup**: search SIMBAD `ident` yourself, don't ask user.
  See `[[feedback-star-addition]]`.
- **Recommended measurement selection**: when authoring a curated entry,
  *you* set exactly one `recommended: true` per `mass_measurements` /
  `radius_measurements` array. The pipeline reads that flag literally —
  it does NOT auto-apply method tiers. Use the hierarchy below to pick:
  - Mass: `binary_orbit` > `asteroseismology` > `evolutionary_model` >
    `spectroscopic` > `spectroscopic_calibration`
  - Radius: `interferometry` > `eclipsing_binary` > `evolutionary_model`
  
  Ties within a tier → pick smaller fractional uncertainty. Record
  the choice and tiebreaker in the host's `meta.notes` after the build
  runs (manual edit; build doesn't propagate notes).
- **Planet curation depth**: Phase 1 default. Don't escalate to Phase 2
  without explicit user request. See `[[feedback-planet-curation]]`.
- **DB design**: derived blocks store unit-converted measurements only;
  null is null, never substitute defaults. See
  `[[project-nearstars-db-principle]]`.
- **Binary file layout**: one file per component; mutual orbit embeds
  in the representative (first) component; siblings store
  `binary_orbit_ref`. See `[[project-nearstars-binary-layout]]`.

If a policy conflict arises (e.g. two binary_orbit measurements 30%+
apart, or a new method tier not in the hierarchy), surface it to the
user rather than silently picking.

---

## Curation discipline (value-check, writer, categories)

**Value-check against the frozen cache.** Discovery may use live web
(ADS / arXiv / VizieR), but every `recommended` value you COMMIT must be
checked against the cached paper text, never re-fetched live. Flow: pin
`arxiv_id` in `docs/phase3/_bib/<slug>.yaml` →
`python3 scripts/phase3/fetch_arxiv_texts.py <bib>` caches to
`docs/phase3/_papers/<id>.md` → grep the cache for the exact value.
Catalog / survey papers (Cifuentes 2020, Mann 2015, Schweitzer 2019,
Gomes da Silva, Sousa / Santos) carry per-star values in their **VizieR
catalog**, not the ar5iv body — verify the named catalog (e.g.
`J/A+A/642/A115`) by object ID. Never cite from memory. See
`[[project-nearstars-curation-contract]]`.

**Write curated only through the canonical writer.** Edit
`db/stellar_props_curated.json` / `db/planets_curated.json` via
`apply_phase2.py <slug>` (from `phase2/<slug>/measurements.yaml`) or
`schema.write_canonical(path, data)`. NEVER hand-roll `json.dump` — a
different indent or key order re-serializes all ~142 keys (a 10k-line
diff that can mask another star's data). `validate.py` (check.sh gate 1)
now hard-fails any non-canonical curated file. See
`[[project-curated-whole-file-rewrite]]`.

**Category completeness is impact-ordered, not all-mandatory.** The eight
stellar categories matter to the cfg / visual layer in this order:
rotation > activity > teff / R / L / mass > age > metallicity.
- **[Fe/H]: skip for new hosts.** Metallicity only weakly tints the SED
  (line blanketing, below perception threshold); it does NOT drive
  magnetic field or stellar wind (those come from rotation + activity
  dynamo scaling), and Kopernicus does not ingest it. Don't spend
  research time on it. See `[[feedback-skip-metallicity]]`.
- **A-type stars: leave `activity_measurements` empty** — no chromospheric
  Ca II H&K dynamo, so log R'HK is undefined (omitting it is correct).
- **Rotation only from a real period.** Pole-on or v sin i-only stars
  have no measured P_rot — record `method=unverified` with a `notes`
  caveat, or omit. Never fabricate a period.

**`method=unverified` is the escape hatch, not a quality flag.** Use it
for a *real* measurement whose technique is outside the schema whitelist
(e.g. a chromospheric Ca II H&K rotation period — Simpson 2010 for
HD 69830). `recommended: true` is still allowed; put the grade / technique
caveat in `notes`.

**Don't infer "no measurement exists" from silence.** A negative claim
("no interferometric radius", "no measured rotation") must come from an
explicit lit / VizieR search, not from a quiet first pass. (HD 69830's
rotation was asserted absent in a prior note, but Simpson 2010 had
measured 35.1 d.)

**Delegate cache-bound work to subagents (token economy).** Reading
caches, drafting entries, and ko mirrors are delegable; the main thread
keeps the value-check gate in one deterministic place and verifies with
`check.sh` + block parity. Agent teams are safe ONLY when inputs are
frozen / cached (parallel × no live network × narrow scope): draft agents
propose `(bibcode, value, cache line)`, the main thread value-checks,
adversarial verify agents (refute-by-default) catch unbacked values, and
you ALWAYS self-verify block parity — never trust an agent's self-report.
See `[[feedback-agent-token-saving]]` and
`[[project-phase23-agent-methodology]]`.

---

## Autonomy guards (autonomy ≠ carelessness)

Autonomous execution is the default (`[[feedback-autonomy]]`), but the
following actions require explicit confirmation or a Read-first step.

- **Read before overwriting an existing entry**. `stellar_props_curated.json`,
  `planets_curated.json`, `binary_orbits.json` may all carry hand-curated
  results from previous sessions. Even if a newer paper looks more precise,
  inspect the current entry's method/bibcode first and judge whether the
  replacement is worth it.

- **PRESERVED_HOSTS explicit protection**. α Cen A/B (Pourbaix 2016
  binary_orbit), Barnard's star (Mann 2015 spectroscopic_calibration) are
  manually validated references. `build_curated_from_ps.py` hardcodes the
  skip, but manual edits must not overwrite them silently either.

- **Append-only when mass/radius_measurements already exist**.
  `build_curated_from_ps.py` follows a "skip if any measurement present"
  policy — apply the same policy to manual edits. If you intend to remove
  an existing entry, confirm with the user first.

- **Confirm before deletion**. Dead-alias cleanup, retracted-paper removal,
  star-retract handling — surface intent as a one-line question before
  acting.

- **Out-of-scope actions**. cfg generation, GitHub push, external-system
  calls etc. are out of scope; stop unless explicitly asked. NearStars DB
  population is this skill's only scope — anything else routes to a
  different skill or a direct user request.

---

## External data issues

External catalogs (NASA Exoplanet Archive, TEPCat, SIMBAD, Gaia DR3) are
authoritative inputs but not infallible. When cross-validation surfaces a
clear defect — stale pre-Gaia distance, missing DR3 crossmatch, off-by-10×
value, internal table disagreement — record it in
[`docs/reference/archive_issues.md`](../../../docs/reference/archive_issues.md).

### When to file

- A catalog value disagrees with a more authoritative source beyond
  measurement uncertainty (e.g. SIMBAD parallax × 1/d ≠ Archive `sy_dist`).
- A crossmatch field is NULL but the object is clearly present in the
  target catalog (e.g. nearby Gaia-bright star with empty `gaia_dr3_id`).
- Two columns of the same row encode the same quantity but disagree.
- A value is implausible (negative parallax, mass 10× expected, etc.) and
  isn't flagged by the catalog's own quality bits.

Not every WARN is an upstream defect — measurement-uncertainty overlap,
known catalog conventions, or NearStars-side parsing bugs are not
external issues. File only when the defect is reproducibly in the source.

### Format

Append a new section `## Issue N: <object> — <one-line summary>` at the
end of the file, following the existing pattern. Required parts:

- `**Table:**` / `**Field:**` lines naming exactly where the defect lives
- Comparison table (Archive value | Correct value | Source) with the
  authoritative cross-reference cited
- One paragraph on how it was found (the query / cross-check that
  surfaced it) so the issue is reproducible
- Catalog contact info if a known address exists (NASA Archive:
  `exoplanetarchive@ipac.caltech.edu`; TEPCat:
  `https://www.astro.keele.ac.uk/jkt/tepcat/`)

### What the skill does in the meantime

Recording the issue does not block the star-addition work. Proceed with
the value you believe is correct (cite the cross-source in `meta.notes`),
finish the pipeline run, then mention the new issue in the Step 6 report
so the user can decide whether to email the catalog maintainer.

---

## Common edge cases

Quick handling reference. Full details in
[references/decision-tree.md](references/decision-tree.md) and
[references/troubleshooting.md](references/troubleshooting.md).

| Symptom | Likely cause | Fix |
|---|---|---|
| `astrometry_raw에 없음 — 건너뜀` | Gaia DR3 has no entry and SIMBAD fallback failed | Verify name in SIMBAD, add to `SIMBAD_ALIASES` |
| `principia.gravitational_parameter_km3_s2: null` | No recommended mass in curated | Add mass measurement with `recommended: true` |
| `vmag_v: null` | No Gaia photometry and not in `HIPPARCOS_V` | Add to `HIPPARCOS_V` if V mag exists; leave null for Y dwarfs |
| Star is V<6 (Vega, Sirius, etc.) | Gaia saturation — astrometry from SIMBAD, photometry needs Hipparcos | Hardcode V in `HIPPARCOS_V`; epoch becomes J2000.0 instead of J2016.0 |
| Brown/sub-stellar dwarf with `value_msun < 0.08` | Sub-stellar mass measurement | Use SED/evolutionary model paper; record method correctly |
| Distance > 50 ly | Outside Kopernicus rendering range | Proceed with DB collection — distance is a downstream concern, not a DB-layer one. Note the distance in `meta.notes`. Whoever writes the Kopernicus cfg will skip this star (out of their range); Principia cfg writer may include it as a perturber if within their ~80 ly range. The DB itself stores any distance. |

---

## Related documents

For human-oriented reference (not used by the skill, but useful when
debugging discrepancies):

- `docs/reference/methodology.md` — DB schema and design intent
- `docs/reference/adding_stars.md` — original operational manual; this
  skill supersedes it for automated work but the manual stays
  authoritative for human edits
- `docs/reference/guideline.md` — project-level scope, dependencies,
  distance limits
- `docs/reference/principia-cfg-reference.md` — for the downstream
  cfg writer (out of scope here)
