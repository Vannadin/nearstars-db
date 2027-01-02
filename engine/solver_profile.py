# 새 구조 솔버의 답을 층 적분기가 읽는 구조(압력·안쪽 질량·두 반지름)로 바꾸는 어댑터 — 구조를 새로 풀거나 고치지 않음
"""The new solver's Answer as the structure a thermal history reads (registration pc/ea-kernel/thermal-adapter/).

    import body_stack, solver_profile
    s = body_stack.body_stack(path, profile=solver_profile.solve_profile(path))

`body_stack` needs pressure against radius, the enclosed mass, and the radii of the planet and of the core. All of them are
read from the Answer: its layers' accepted nodes and its located boundaries. The core's surface is the boundary above the
core layer, so a basal layer lies above it. Between nodes the profile is a straight line in radius, as it is for the old
chain's structure.

The history is one unbroken shell of rock over a core, so a body with water, ice or any other layer is refused by name."""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.append(str(Path(__file__).resolve().parent.parent))     # the repository's root, for the solver
import samuel_structure as sst         # noqa: E402
from solver import context, from_v1, result, solve  # noqa: E402

#: the layers a history knows how to lie on or to replace
ROLES = ("core", "basal_layer", "mantle", "crust", "lid")


class Refused(Exception):
    """No structure for a history — the message names the layer, or carries the solver's own refusal."""


def from_answer(body, answer, source: str) -> sst.Profile:
    """The profile of a solved body, centre to surface. `body` is the Body that was solved."""
    for layer in body.layers:
        if layer.role not in ROLES:
            raise Refused(f"layer «{layer.id}» ({layer.role}): the layer integrator has rock up to the surface")
    if body.layers[0].role != "core":
        raise Refused("the structure has no core: the layer integrator is for a differentiated body")
    top = next(b for b in answer.boundaries if b.name.startswith(f"{body.layers[0].id}/") or b.name.endswith(f"/{body.layers[0].id}"))
    rows = []
    for layer in body.layers:
        c = answer.profiles[layer.id]
        rows += [(r, p, m, layer.id) for m, r, p in reversed(list(zip(c["m"], c["r"], c["P"])))]   # a pass runs inward
    out = sst.Profile.__new__(sst.Profile)
    out.r, out.p, out.m, out.material = ([row[i] for row in rows] for i in range(4))
    out.radius_m, out.core_radius_m, out.mass_kg = out.r[-1], top.r, out.m[-1]
    out.nmoi = next(q.point for q in answer.quantities if q.key == "nmoi")
    out.source = source
    return out


def _for_the_solver(path: Path, folder: str) -> Path:
    """The file without the keys that only the layer engine's reader takes (the schema's own list): the solver refuses them."""
    doc = from_v1.read_document(path)
    if isinstance(doc, result.Refusal):
        raise Refused(f"{doc.where}: {doc.text}")
    from_v1.check_v1(doc, path.name, layer_engine=True)
    only, inputs, cut = from_v1.vd.SCHEMA["layer_engine_only"], doc["inputs"], False
    for key in only["inputs"]:
        cut |= inputs.pop(key, None) is not None
    for key, more in only["extra_fields"].items():
        for name in more if isinstance(inputs.get(key), dict) else ():
            cut |= inputs[key].pop(name, None) is not None
    if not cut:
        return path
    out = Path(folder) / path.name
    out.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return out


def solve_profile(path: Path, *, records: bool | None = None, registry=None) -> sst.Profile:
    """The body file solved by the new solver, as a profile. `records` None: the body's own route (silicate_routes.yaml)."""
    path = Path(path)
    route = from_v1.silicate_route(path) if records is None else records
    if isinstance(route, result.Refusal):
        raise Refused(f"{route.where}: {route.text}")
    with tempfile.TemporaryDirectory() as folder:
        try:
            body, _ = from_v1.load_v1(_for_the_solver(path, folder), registry=registry, silicate_records=route)
        except from_v1._Refuse as r:
            raise Refused(f"{r.refusal.where}: {r.refusal.text}") from None
    if isinstance(body, result.Refusal):
        raise Refused(f"{body.where}: {body.text}")
    answer, _ = solve.solve(body, context.Options(x0_strict=True, silicate_records=route), registry=registry)
    if not isinstance(answer, result.Answer):
        raise Refused(f"the solver gives no structure: {answer.text}")
    return from_answer(body, answer, f"{path.name} → solver, {'records' if route else 'legacy'} route")
