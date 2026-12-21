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

## What works (v1)

- **Earth-type** (`engine/bodies/earth.yaml` via `from_v1`): mass, mantle potential T, core mass fraction,
  conductive lid on/off.
- **Water body** (Earth core + mantle, no lid, h2o ocean by mass fraction; the same construction as
  `solver/tests/test_surface_default.wet`): mass, ocean fraction, surface T, optional declared surface P.
  Hot or boiling surfaces show the solver's typed refusal.
- The page is in Korean: body list, sliders with units (slider range is display only; the solver decides),
  key numbers first with the raw solver value under each, collapsible tables, the last 6 runs with a two-run
  compare. A refusal shows a Korean sentence and the inputs it likely came from (marked «추정»), then the
  solver's id, where and text verbatim.
- **Stop** kills the running solve: each solve is a child process in its own session, stop is `killpg` of that
  group only (TERM, KILL after 3 s). Stopping the server stops its running solve too.
- `selfcheck.py`: three cases (water, Earth, a refusal) solved directly and through the adapter; the canonical
  bytes (`result.canonical`) must be identical and the refusal text verbatim.

## What does not

- Mars and Venus: their new read waits for board item 3 (step B4k).
- Old-page fields with no Body input behind them are dropped, not faked.
- No live trial curves (the old `hooks.py`); the page shows elapsed time only.
- One solve at a time.
