# 지각 x₀ R-mid — 기록 경로 x₀ 블록이 낡았거나 없을 때, 평소 실행은 solve (i) 를 다시 풀어(저장소 밖 캐시) x₀ 를 채우고 엄격 모드(x0_strict·게이트)는 거절하게 하는 자리
"""Crust record-route post-freeze note 4 (§1.2 = R-mid, owner 2026-12-05).

`solve._x0_route_guard` (note 1 B) is the one switch site. When a crusted inversion body on the record route carries a
stale x₀ block (its view stamp differs from the loaded views) or none (from_v1's marker has no `x0_views`):
- **strict** (`strict(options)`: the Option `x0_strict`, or the gate, GATE_RUNNING=1) refuses as before
  (`crust_x0_stale`, `crust_x0_route`) and never reads or writes the cache;
- **ordinary** (everything else) calls `recompute`: solve (i) — the crusted Body minus its crust layer, the core's x₀
  freed back to its closure (`free_body`), at `crust_x0.solve_i_options("records")` — or a cache hit for the same key,
  and the guard's caller re-enters the solve with the x₀-set body (`with_x0`), so the solve_id hashes the value used.
  The Answer carries the Note `crust_x0_recomputed`; a solve (i) without an Answer refuses `crust_x0_unsolved`.

The cache (note 4 §3) lives outside every repository: `$XDG_CACHE_HOME/nearstars/crust-x0/`, else
`~/.cache/nearstars/crust-x0/`; a directory inside this tree or any git work tree is refused
(`crust_x0_cache_in_tree`). One file per key,
`<key>.json`, holding x₀ (repr) and the key's terms; written atomically (a temp file in the same directory, then
`os.replace`). It is not A6 state: a miss recomputes the same value. The hazard is an incomplete key, so the key is
the sha256 of the canonical JSON of five terms (`key_terms`):
1. solve (i)'s own solve_id, formed without solving (`context.solve_id_of` on its canonical body, the material bytes of
   its views, its Options): it binds the crust-free body, the engine modules and data the adapter reads, every record's
   JSON and hand-over, the Options, SOLVER_VERSION and the solver code;
2. the view stamp of solve (i)'s views (`solve.views_stamp`);
3. the platform (`crust_x0.this_platform()`);
4. the fall sets: the git blob id of each set file's bytes in `fall_sets.directory()` (an NS_FALL_SETS override is
   keyed by its files; r2 on note 4: the id comes from the bytes, not from git's index);
5. `ENV_KEYED`: each env's value as the environment holds it now (absent is its own value), and, for the three that a
   module reads once at import, the value that module holds (`material_assemblage.FALL_SETS_DIR` and `RHO_BRIDGE`,
   `interior.FREE_SOLVE_CONTRACT`), since that is what the solve computes with.
An env whose value cannot bind what it points at (`ENV_UNKEYABLE`: a directory whose contents are read) refuses
ordinary recompute while it is set (`crust_x0_unkeyable`). Every other path or behaviour env of
solver/tests/env_tiers.yaml is in `ENV_EXCLUDED`, with the reason it moves no x₀; a test keeps the three sets equal to
that list's classes, so a new env needs a decision here."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import tempfile
import warnings
from pathlib import Path
from types import MappingProxyType

from solver import body as bd
from solver import context, refusals, result

DENSITY_FACTOR = "density_factor"
TREE = Path(__file__).resolve().parent.parent

#: note 4 §3 term 5: path and behaviour envs a solve can read, keyed by value
ENV_KEYED = ("MANTLE_TABLE_DIR", "STRUCTURE_GRID_DIR", "NS_FALL_SETS", "NS_BUILD_ASSEMBLAGE", "NS_RHO_BRIDGE",
             "NS_FREE_SOLVE_CONTRACT", "NEARSTARS_REFERENCE_BUILD")
#: note 4 §3: a set path whose value does not bind its contents; ordinary recompute refuses while one is set
#: (NS_FALL_SETS is not here: term 4 keys its files)
ENV_UNKEYABLE = ("MANTLE_TABLE_DIR", "STRUCTURE_GRID_DIR", "NS_BUILD_ASSEMBLAGE")
#: path and behaviour envs of env_tiers.yaml left out of the key, and why none of them moves x₀ (r2 on note 4)
ENV_EXCLUDED = MappingProxyType({
    "NEARSTARS_PAPERS": "the papers cache: material_p4 (the materials CLI's P4 check; no solve imports it), gate_env "
                        "and structure_grid's read-audit hook (OUTSIDE_ROLES) read it to judge which reads are allowed; "
                        "no value is computed from it",
    "NEARSTARS_PAPERS_ABSENT": "material_p4 only, as NEARSTARS_PAPERS",
    "NEARSTARS_ARTIFACTS": "read by tests and derived/ tools only; no module a solve imports reads it",
    "NEARSTARS_EXTERNAL": "derived/check.py only",
    "NEARSTARS_C8_PROTO": "a checkout of c8's proto, read by tests only (test_read_conformance's final and kept reads, "
                          "test_tjump's committed Pandora read); no module a solve imports reads it",
    "NS_NAN_AUDIT": "a log file: rootfind and signs append NaN events to it; behaviour is unchanged either way "
                    "(signs.py module note)",
    "NEARSTARS_LOOKUP_LOG": "the old engine's lookup log on or off (engine/state.py): whether a read is recorded, not "
                            "what it returns",
    "GIT_LITERAL_PATHSPECS": "derived/check.py's git calls only; were it to change the git reads behind solve (i)'s "
                             "material and code bytes, term 1 (solve (i)'s solve_id) would move with them",
    "XDG_CACHE_HOME": "where this cache lives, not what solve (i) computes",
    "SF_OLD_PATH": "read by test_sf_derivs only (it swaps ml.g_derivs in the test process); no solver module reads it, "
                   "so no x₀ depends on it",
})


def strict(options) -> bool:
    """R-mid's strict mode: the Option `x0_strict`, or the gate. GATE_RUNNING=1 is read here as engine/gate_env.in_gate()
    reads it: solver imports nothing from engine/ but through legacy_materials (design §L)."""
    return bool(options.x0_strict) or os.environ.get("GATE_RUNNING") == "1"


def _marker(body):
    layer = next(l for l in body.layers if l.id == body.closure.layer)
    return layer, dict(getattr(layer.params.get(DENSITY_FACTOR), "extra", None) or {})


def free_body(body):
    """Solve (i)'s body rebuilt from the crusted Body: its crust layer dropped, the mantle's density_factor marker
    dropped, the core's x₀ freed back to the closure the marker names (`x0_axis`, `x0_axis_range`). It equals
    `crust_x0.load_without_crust` of the body file (G-R0). A Body, or a Refusal when the axis has no home."""
    mantle, extra = _marker(body)
    axis, rng = extra.get("x0_axis"), extra.get("x0_axis_range")
    where = f"{body.name}.layers.{mantle.id}"
    if not axis or not rng:
        return refusals.make("input.cross_field", where, rule="crust_x0_unsolved",
                             detail="the density_factor marker names no x0_axis / x0_axis_range, so solve (i)'s body "
                                    "cannot be rebuilt (load the body through from_v1 on the record route)")
    layers = []
    for l in body.layers:
        if l.role == "crust":
            continue
        params = {k: v for k, v in l.params.items() if not (l.id == mantle.id and k == DENSITY_FACTOR)}
        comp, ext = l.composition, l.extent
        if l.id == axis["layer"]:
            if axis["kind"] == "boundary_mass":
                ext = None
            elif comp is not None and axis["name"] in comp.value:
                comp = dataclasses.replace(comp, value={**dict(comp.value), axis["name"]: "fit"})
            elif axis["name"] in params:
                params[axis["name"]] = bd.Declared(value="fit")
            else:
                return refusals.make("input.cross_field", where, rule="crust_x0_unsolved",
                                     detail=f"the axis {axis['name']!r} is in neither layer {l.id!r}'s composition "
                                            "nor its params")
        layers.append(dataclasses.replace(l, params=params, composition=comp, extent=ext))
    closure = bd.Closure(axis["kind"], float(rng[0]), float(rng[1]), axis["layer"], axis.get("name"))
    return dataclasses.replace(body, layers=tuple(layers), closure=closure)


def with_x0(body, x0: float, views: dict):
    """The crusted Body with the core's x₀ set to `x0` (where from_v1 writes a block's value) and the marker stamped
    with `views`, solve (i)'s view stamp: the body a fresh block would load as."""
    mantle, extra = _marker(body)
    axis = extra["x0_axis"]
    layers = []
    for l in body.layers:
        params, comp, ext = dict(l.params), l.composition, l.extent
        if l.id == axis["layer"]:
            if axis["kind"] == "boundary_mass":
                ext = bd.Extent("mass_fraction", float(x0))
            elif comp is not None and axis["name"] in comp.value:
                comp = dataclasses.replace(comp, value={**dict(comp.value), axis["name"]: float(x0)})
            else:
                params[axis["name"]] = dataclasses.replace(params[axis["name"]], value=float(x0))
        if l.id == mantle.id:
            d = params[DENSITY_FACTOR]
            params[DENSITY_FACTOR] = dataclasses.replace(d, extra={**dict(d.extra), "x0_views": dict(views)})
        layers.append(dataclasses.replace(l, params=params, composition=comp, extent=ext))
    return dataclasses.replace(body, layers=tuple(layers))


def fall_set_ids() -> dict:
    """{file name: git blob id of its bytes} for the set files in `fall_sets.directory()` (note 4 §3 term 4)."""
    from solver import fall_sets
    d = Path(fall_sets.directory())
    out = {}
    if d.is_dir():
        for f in sorted(d.iterdir()):
            if f.is_file() and (f.name.endswith(".json") or f.name.endswith(".json.gz")):
                b = f.read_bytes()
                out[f.name] = hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
    return out


def env_terms() -> dict:
    """Note 4 §3 term 5 (see the module note)."""
    from solver import legacy_materials as lm
    from solver import material_assemblage as ma
    out = {n: os.environ.get(n) for n in ENV_KEYED}
    out["state"] = {"NS_FALL_SETS": ma.FALL_SETS_DIR, "NS_RHO_BRIDGE": bool(ma.RHO_BRIDGE),
                    "NS_FREE_SOLVE_CONTRACT": bool(lm.interior.FREE_SOLVE_CONTRACT)}
    return out


def key_terms(free):
    """The five key terms of solve (i)'s body `free`, zero-solve (its registry and views are built, nothing is
    solved), or a Refusal from building them."""
    from solver import crust_x0
    from solver import solve as sv
    opt = crust_x0.solve_i_options("records")
    reg = sv.registry_for(free, opt)
    if isinstance(reg, result.Refusal):
        return reg
    views = sv._views(free, registry=reg, silicate=True)
    if isinstance(views, result.Refusal):
        return views
    return {"solve_i_id": context.solve_id_of(sv._canonical(free), sv._material_bytes(views), opt),
            "views": sv.views_stamp(views), "platform": crust_x0.this_platform(), "fall_sets": fall_set_ids(),
            "env": env_terms()}


def key_of(terms: dict) -> str:
    return hashlib.sha256(json.dumps(terms, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "nearstars" / "crust-x0"


def read(key: str):
    """The cached x₀ for `key`, or None. A file whose recorded terms do not hash to its key is not served."""
    try:
        d = json.loads((cache_dir() / f"{key}.json").read_text(encoding="utf-8"))
        if d.get("key") != key or key_of(d["terms"]) != key:
            return None
        return float(d["x0"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write(key: str, x0: float, terms: dict) -> None:
    """Atomic: a temp file in the cache directory, then os.replace (G-R5: concurrent writers leave one whole file)."""
    d = cache_dir()
    d.mkdir(parents=True, exist_ok=True)
    text = json.dumps({"key": key, "x0": repr(float(x0)), "terms": terms}, sort_keys=True, indent=1) + "\n"
    fd, tmp = tempfile.mkstemp(prefix=f".{key[:16]}.", suffix=".tmp", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.replace(tmp, d / f"{key}.json")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class CrustX0Recomputed(UserWarning):
    """Ordinary mode recomputed a record-route x₀ (R-mid warns; the Answer's Note `crust_x0_recomputed` holds the key)."""


def answered_body(body, answer):
    """The body `answer` (an outcome of solving `body`) was computed on. In ordinary mode a stale or missing block makes
    solve re-enter with the x₀-set body, whose x₀ and stamp the Answer's `crust_x0_recomputed` Note carries; that body
    is rebuilt here. Otherwise `body` itself. A caller pairing the body it holds with an Answer (member_of's forward
    member) builds on this one (68 H1 on 7f78dc2b: Mars's placeholder S survived into the member)."""
    n = next((n for n in getattr(answer, "notes", ()) if n.kind == "crust_x0_recomputed"), None)
    return body if n is None else with_x0(body, n.fields["x0"], dict(n.fields["terms"]["views"]))


def recompute(body, views_now: dict, reason: str):
    """Ordinary mode's x₀ for the crusted `body` whose block is `reason` («stale» or «missing»): (x0, solve (i)'s view
    stamp, the Note), or a Refusal (`crust_x0_unkeyable`, `crust_x0_cache_in_tree`, `crust_x0_unsolved`).
    `views_now`: the crusted solve's view stamp, which solve (i)'s must equal (the crust card is outside both)."""
    from solver import crust_x0
    from solver import solve as sv
    mantle, _extra = _marker(body)
    where = f"{body.name}.layers.{mantle.id}"

    def no(rule, detail):
        return refusals.make("input.cross_field", where, rule=rule, detail=detail)

    unkeyable = [n for n in ENV_UNKEYABLE if os.environ.get(n)]
    if unkeyable:
        return no("crust_x0_unkeyable", f"{unkeyable} is set: its value does not bind the contents it points at, so a "
                                        "recomputed x₀ cannot be keyed; unset it, or reprint the block with `python "
                                        "-m solver.crust_x0 --route records`")
    cdir = cache_dir().resolve()
    repo = next((d for d in (cdir, *cdir.parents) if d == TREE or (d / ".git").exists()), None)
    if repo is not None:
        return no("crust_x0_cache_in_tree", f"the x₀ cache {cdir} is inside the work tree {repo}; set XDG_CACHE_HOME "
                                            "outside every repository")
    free = free_body(body)
    if isinstance(free, result.Refusal):
        return free
    terms = key_terms(free)
    if isinstance(terms, result.Refusal):
        return no("crust_x0_unsolved", f"solve (i)'s views did not build: {terms.id} {result.plain(terms.evidence)}")
    if terms["views"] != views_now:
        return no("crust_x0_unsolved", f"solve (i)'s views {terms['views']} differ from this solve's {views_now}")
    key = key_of(terms)
    x0 = read(key)
    hit = x0 is not None
    if not hit:
        out = sv.solve(free, crust_x0.solve_i_options("records"))
        ans, x = out if isinstance(out, tuple) else (out, None)
        if not isinstance(ans, result.Answer):
            inner = getattr(ans, "id", None) or getattr(ans, "reason", type(ans).__name__)
            return no("crust_x0_unsolved", f"solve (i) gave no Answer: {inner} {result.plain(ans.evidence)}")
        x0 = float(x)
        write(key, x0, terms)
    text = (f"the record-route x₀ block is {reason}; x₀ {x0!r} was recomputed from solve (i) "
            f"({'cache hit' if hit else 'solved'}, key {key[:16]}…; R-mid, crust record-route note 4); a shipped or "
            "gate run refuses instead (x0_strict)")
    warnings.warn(f"{body.name}: {text}", CrustX0Recomputed, stacklevel=3)
    note = result.Note("crust_x0_recomputed", text, {"x0": x0, "reason": reason, "cache": "hit" if hit else "miss",
                                                    "key": key, "terms": terms})
    return x0, terms["views"], note
