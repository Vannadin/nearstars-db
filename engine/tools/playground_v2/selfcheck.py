# 놀이터 v2 자체 점검 — 같은 천체를 solver 직접 호출과 놀이터 일꾼(run_one.py)으로 풀어 정규 바이트가 같은지 본다 (입력 묶음마다 한 건)
"""Run from the worktree root with the gate 3.12 python and PYTHONPATH=.:engine.
    selfcheck.py              every case (about an hour on one core; name some cases to split it)
    selfcheck.py --map-only   only the checks without a solve (refusal map, scan_sides wording, bulk bodies)
    selfcheck.py NAME…        only the named cases (substring match)

The direct side builds each Body by hand from the solver's own loaders and test helpers (from_v1, test_solve.earth,
test_solver_lithosphere.wet, test_surface_default.wet) with dataclasses.replace, NOT through this tool's bodies.py. The adapter side is what the
page sends: the editor rows from /api/describe, edited, posted as a spec to run_one.py in a child process. The two
must give identical canonical bytes (result.canonical); a refusal's id and text must match verbatim."""
import dataclasses
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PLAY = "playground v2 (owner edit)"         # bodies.PLAY_SOURCE, spelled out so a change there shows here


# ── direct side (no bodies.py) ────────────────────────────────────────────
def _v1(name, records=False):
    from solver import from_v1
    return from_v1.load_v1(f"engine/bodies/{name}.yaml", silicate_records=records)[0]


def _d(value):
    from solver import body as b
    return b.Declared(value=value, grade="declared", source=PLAY)


def _lay(body, lid, **ch):
    return dataclasses.replace(body, layers=tuple(dataclasses.replace(l, **ch) if l.id == lid else l for l in body.layers))


def _new(**kw):
    from solver import body as b
    ext = kw.pop("extent")
    return b.Layer(extent=b.Extent(*ext), **kw)


def d_alloy(tsd, ts):
    return _lay(_v1("pandora"), "core", material="fe_alloy_hp", system="iron_alloy", composition=_d({"S": 0.05, "O": 0.02}))


OXIDE = {"SiO2": 46.66, "Al2O3": 3.49, "MgO": 32.81, "CaO": 2.66, "FeO": 13.68, "Na2O": 0.69}


def d_oxide(tsd, ts):
    return _lay(_v1("pandora"), "mantle", material="silicate_decl", system="silicate", composition=_d(OXIDE))


LID_OFF = "the lid was switched off or removed in the playground"      # bodies.LID_OFF, spelled out
GAP_JUMP = 904.25                           # core/mantle step [K] of the body of board 2-51


def _no_lid(body, ts):
    return dataclasses.replace(ts.no_lid(body), no_lid=LID_OFF)


def d_wet(f, t_top, p_s=None):
    """The solver's own test document of a wet body (test_solver_lithosphere.wet), read by validate."""
    def f_(tsd, ts):
        from solver.tests import test_solver_lithosphere as tl
        d = dict(tl.wet(f), name=f"wet{f}")
        d["inputs"] = dict(d["inputs"], potential_temperature=t_top, surface_temperature_k=t_top)
        body = tl.body(d)
        return body if p_s is None else dataclasses.replace(
            body, surface=dataclasses.replace(body.surface, p_s=p_s, p_s_source="declared"))
    return f_


def d_wet_step(f, t_top, step, core_step=None):
    """The older shape: no lid and a hand-written step on the mantle's top (test_surface_default.wet)."""
    def f_(tsd, ts):
        body = tsd.wet(f, t_top)
        jumps = {"mantle/ocean": step, **({} if core_step is None else {"core/mantle": core_step})}
        return dataclasses.replace(body, jumps=jumps, radius=None, no_lid="declared: lithosphere.source none",
                                   surface=dataclasses.replace(body.surface, t_s=None))   # the helper keeps Earth's own R and T_s
    return f_


def e_wet_step(step, core_step=None):
    def f_(d):
        d["layers"][1]["params"] = {}
        d["body"]["t_s"] = None
        d["body"]["jumps"] = {"mantle/ocean": step, **({} if core_step is None else {"core/mantle": core_step})}
    return f_


def d_range(tsd, ts):
    from solver import body as b
    return dataclasses.replace(ts.earth(), closure=b.Closure("R", 3.0e5, 2.4e6))


def d_bmass(tsd, ts):
    from solver import body as b
    e = _no_lid(ts.earth(), ts)
    e = _lay(_lay(e, "mantle", extent=b.Extent("mass_fraction", 0.675)), "core", extent=None)   # mantle first: one rest
    return dataclasses.replace(e, closure=b.Closure("boundary_mass", 0.1, 0.6, "core", None))


def d_lid(tsd, ts):
    from solver import body as b
    return _lay(ts.earth(), "lithosphere", extent=b.Extent("depth_from_surface", 100000.0))


def d_surface(tsd, ts):
    e = ts.earth()
    return dataclasses.replace(e, surface=dataclasses.replace(e.surface, t_s=250.0), jumps={"core/mantle": 500.0})


def d_envelope(tsd, ts):
    p = _v1("pandora")
    return dataclasses.replace(p, layers=p.layers + (_new(id="env", role="envelope", material="h_he",
                                                          extent=("mass_fraction", 0.01)),))


def d_ice(tsd, ts):
    p = _v1("pandora")
    p = dataclasses.replace(p, surface=dataclasses.replace(p.surface, t_pot=280.0),
                            layers=p.layers + (_new(id="ice", role="ice", material="h2o", extent=("mass_fraction", 0.1)),))
    return dataclasses.replace(p, jumps={"mantle/ice": 1320.0})     # after the layer: the boundary must exist


def d_dante(tsd, ts):
    d = _v1("dante_fixture")
    rock = d.layers[0]
    params = dict(rock.params)
    params["porosity_p_cap"] = dataclasses.replace(params["porosity_p_cap"], value=1.0e8, grade="declared", source=PLAY)
    return _lay(d, "rock", params=params)


# ── adapter side (what the page sends) ────────────────────────────────────
NEW = {"silicate_records": True}            # the page's default read; a case without options is on the old read


def page_spec(preset, quick=None, edit=None, options=None):
    import bodies
    q = dict(bodies.PRESETS[preset]["quick"], **(quick or {}))
    d = json.loads(json.dumps(bodies.describe(bodies.preset(preset, q))))
    if edit:
        edit(d)
    return {"preset": preset, "quick": q, "layers": d["layers"], "body": d["body"],
            "options": options or {"silicate_records": False}}


def _row(d, lid):
    return next(r for r in d["layers"] if r["id"] == lid)


def e_alloy(d):
    _row(d, "core").update(material="fe_alloy_hp", system="iron_alloy", composition={"S": 0.05, "O": 0.02})


def e_oxide(d):
    _row(d, "mantle").update(material="silicate_decl", system="silicate", composition=dict(OXIDE))


def e_bmass(d):
    _row(d, "core").update(extent_kind="rest", extent_value=None)
    _row(d, "mantle").update(extent_kind="mass_fraction", extent_value=0.675)
    d["body"].update(closure_kind="boundary_mass", closure_layer="core", closure_lo=0.1, closure_hi=0.6)


def e_lid(d):
    _row(d, "lithosphere")["extent_value"] = 100000.0


def e_surface(d):
    d["body"].update(t_s=250.0, jumps={"core/mantle": 500.0})


def _add(d, **row):
    d["layers"].append({"from": None, "thermal": "adiabatic", "t_declared": None, "system": None, "composition": None,
                        "params": {}, **row})


def e_envelope(d):
    _add(d, id="env", role="envelope", material="h_he", extent_kind="mass_fraction", extent_value=0.01)


def e_ice(d):
    _add(d, id="ice", role="ice", material="h2o", extent_kind="mass_fraction", extent_value=0.1)
    d["body"]["jumps"] = {"mantle/ice": 1320.0}


def e_dante(d):
    _row(d, "rock")["params"]["porosity_p_cap"] = 1.0e8


def _rad(body, r):
    if body.radius is not None and float(body.radius.value) == r:      # the file's own radius: kept as declared
        return body
    return dataclasses.replace(body, radius=dataclasses.replace(body.radius, value=r, grade="declared", source=PLAY))


def d_close(preset, kind, layer, name, lo, hi, r, edit=None):
    """Direct side of a radius-given closure: the preset, its layer edit, the new radius and the Closure."""
    def f(tsd, ts):
        from solver import body as b
        body = _no_lid(ts.earth(), ts) if preset == "earth" else ts.earth() if preset == "earth_lid" else _v1(preset)
        if edit:
            body = edit(body)
        return dataclasses.replace(_rad(body, r), closure=b.Closure(kind, lo, hi, layer, name))
    return f


def d_shipped(name, **ch):
    """The body as run_oracle loads it for the records route; `ch`: Closure or radius (m) typed on the page."""
    def f(tsd, ts):
        body = _v1(name, records=True)
        if "radius" in ch:
            body = _rad(body, ch["radius"])
        return dataclasses.replace(body, closure=ch["closure"]()) if "closure" in ch else body
    return f


def d_mars_r(tsd, ts):
    """Mars with the radius as the answer: no fit on the mantle, the file's core sulphur kept."""
    from solver import body as b
    return dataclasses.replace(_lay(_v1("mars", records=True), "mantle", params={}), closure=b.Closure("R", 318550.0, 191130000.0))


def e_mars_r(d):
    _row(d, "mantle")["params"] = {}
    d["body"].update(closure_kind="R", closure_layer=None, closure_name=None, closure_lo=318550.0, closure_hi=191130000.0)


def e_close(kind, layer, name, lo, hi, r, edit=None):
    def f(d):
        if edit:
            edit(d)
        d["body"].update(closure_kind=kind, closure_layer=layer, closure_name=name, closure_lo=lo, closure_hi=hi, radius=r)
    return f


def _fit(lid, key):
    return lambda body: _lay(body, lid, params={**dict(next(l for l in body.layers if l.id == lid).params), key: _d("fit")})


def _efit(lid, key):
    return lambda d: _row(d, lid)["params"].update({key: "fit"})


def _alloy_s(body):
    return _lay(body, "core", material="fe_alloy_hp", system="iron_alloy", composition=_d({"S": "fit", "O": 0.02}))


def _ealloy_s(d):
    _row(d, "core").update(material="fe_alloy_hp", system="iron_alloy", composition={"S": "fit", "O": 0.02})


# ── 전체 조성 경로: direct = solver.validate(시험의 문서) · adapter = 페이지가 보내는 bulk spec ──
BULK_NAME = "playground_bulk"          # the page's document name; the tests' docs differ only by name (bulk_earth/bulk_mars)
RADIUS_BLOCK = {"value": 6371.0 / 6371.0, "grade": "measured",
                "source": "playground v2 (owner input): radius in km / 6371 km",
                "counter_evidence_searched": "none: owner play input"}


def d_bulk_earth(**inputs):
    def f(tsd, ts):
        from solver import validate as vd
        from solver.tests import test_bulk_validate as tb
        return vd.validate({**tb.earth_doc(potential_temperature=1600.0, **inputs), "name": BULK_NAME})
    return f


def d_bulk_mars(tsd, ts):
    from solver import validate as vd
    from solver.tests import test_bulk_validate as tb
    d = tb.mars_doc()
    d["inputs"] = {"mass_earth": 0.107, "potential_temperature": 1600.0}     # the page sends no radius unless typed
    d["name"] = BULK_NAME
    return vd.validate(d)


def d_bulk_water(tsd, ts, **inputs):
    from solver import validate as vd
    from solver.tests import test_bulk_validate as tb
    d = {**tb.earth_doc(potential_temperature=1600.0, **inputs), "name": BULK_NAME}
    el = {k: 0.99 * (v["value"] if isinstance(v, dict) else v) for k, v in d["bulk"]["elements"].items()}
    el["H2O"] = 0.01
    d["bulk"] = {"elements": el, "source_kind": "measured", "grade": "authored",
                 "source": "playground v2 (owner input)", "counter_evidence_searched": "none: owner play input"}
    return vd.validate(d)


def bulk_spec(start, **kw):
    return {"mode": "bulk", "bulk": {"start": start, "potential_temperature": 1600.0, **kw}, "options": {}}


def _bulk_water_spec(**kw):
    import bodies
    el = {k: 0.99 * v for k, v in bodies.bulk_start("earth_wang")["elements"].items()}
    el["H2O"] = 0.01
    return bulk_spec("earth_wang", elements=el, params={}, **kw)


def _opts(**kw):
    from solver import context
    return dataclasses.replace(context.Options(), **kw)


# (name, direct body builder, direct Options or None, page spec builder)
CASES = [
    ("water f0.3 T300", d_wet(0.3, 300.0), None, lambda: page_spec("water", {"f_ocean": 0.3, "t_top": 300.0})),
    ("water, step declared by hand", d_wet_step(0.3, 300.0, 1300.0), None,
     lambda: page_spec("water", {"f_ocean": 0.3, "t_top": 300.0, "lid": 0}, e_wet_step(1300.0))),
    ("water, answer between two scanned radii (board 2-51)", d_wet_step(0.5, 455.0, 1145.0, GAP_JUMP), None,
     lambda: page_spec("water", {"f_ocean": 0.5, "t_top": 455.0, "lid": 0}, e_wet_step(1145.0, GAP_JUMP))),
    ("earth.yaml as declared", lambda tsd, ts: ts.earth(), None, lambda: page_spec("earth")),
    ("every tried radius refused (earth, range too small)", d_range, None,
     lambda: page_spec("earth", edit=lambda d: d["body"].update(closure_lo=3.0e5, closure_hi=2.4e6))),
    ("water boils (refuses)", d_wet(0.3, 450.0, p_s=1.0e5), None,
     lambda: page_spec("water", {"f_ocean": 0.3, "t_top": 450.0}, lambda d: d["body"].update(p_s=1.0e5))),
    ("alloy core composition", d_alloy, None, lambda: page_spec("pandora", edit=e_alloy)),
    ("oxide mantle composition", d_oxide, None, lambda: page_spec("pandora", edit=e_oxide)),
    ("closure boundary_mass", d_bmass, None, lambda: page_spec("earth", {"lid": 0}, e_bmass)),
    ("lid thickness", d_lid, None, lambda: page_spec("earth", edit=e_lid)),
    ("surface T_s and jump", d_surface, None, lambda: page_spec("earth", edit=e_surface)),
    ("options sensitivity_dt 0", lambda tsd, ts: ts.earth(), {"sensitivity_dt": 0.0},
     lambda: page_spec("earth", options={"sensitivity_dt": 0})),
    ("options materials legacy", lambda tsd, ts: ts.earth(), {"materials": "legacy"},
     lambda: page_spec("earth", options={"materials": "legacy"})),
    ("new layer: envelope", d_envelope, None, lambda: page_spec("pandora", edit=e_envelope)),
    ("new layer: ice + T_pot", d_ice, None, lambda: page_spec("pandora", {"t_pot": 280.0}, e_ice)),
    ("dante porosity cap", d_dante, None, lambda: page_spec("dante", edit=e_dante)),
    ("radius given: boundary_mass core (earth no lid)",
     d_close("earth", "boundary_mass", "core", None, 0.05, 0.7, 6371000.0), None,
     lambda: page_spec("earth", {"lid": 0}, e_close("boundary_mass", "core", None, 0.05, 0.7, 6371000.0))),
    ("radius given: boundary_mass core (pandora)",
     d_close("pandora", "boundary_mass", "core", None, 0.05, 0.7, 5700000.0), None,
     lambda: page_spec("pandora", edit=e_close("boundary_mass", "core", None, 0.05, 0.7, 5700000.0))),
    ("radius given: density_factor (pandora)",
     d_close("pandora", "composition", "mantle", "density_factor", 0.9, 1.1, 5700000.0, _fit("mantle", "density_factor")),
     None, lambda: page_spec("pandora", edit=e_close("composition", "mantle", "density_factor", 0.9, 1.1, 5700000.0,
                                                       _efit("mantle", "density_factor")))),
    ("radius given: S on fe_alloy_hp core (pandora)",
     d_close("pandora", "composition", "core", "S", 0.0, 0.3, 5650000.0, _alloy_s), None,
     lambda: page_spec("pandora", edit=e_close("composition", "core", "S", 0.0, 0.3, 5650000.0, _ealloy_s))),
    ("radius given: initial_porosity (pandora)",
     d_close("pandora", "composition", "mantle", "initial_porosity", 0.0, 0.6, 5700000.0, _fit("mantle", "initial_porosity")),
     None, lambda: page_spec("pandora", edit=e_close("composition", "mantle", "initial_porosity", 0.0, 0.6, 5700000.0,
                                                       _efit("mantle", "initial_porosity")))),
    ("radius given with lid: refuses (earth)",
     d_close("earth_lid", "boundary_mass", "core", None, 0.05, 0.7, 6371000.0), None,
     lambda: page_spec("earth", edit=e_close("boundary_mass", "core", None, 0.05, 0.7, 6371000.0))),
    ("bulk full solve: Mars-like (Khan), silicate_records", d_bulk_mars, {"silicate_records": True},
     lambda: bulk_spec("mars_khan")),
    ("bulk: Earth (Wang) has no table (refuses)", d_bulk_earth(), {"silicate_records": True},
     lambda: bulk_spec("earth_wang")),
    # the page's default: the new read
    ("new read: earth.yaml as shipped", d_shipped("earth"), NEW, lambda: page_spec("earth", options=NEW)),
    ("new read: mars.yaml as shipped", d_shipped("mars"), NEW, lambda: page_spec("mars", options=NEW)),
    ("new read: venus.yaml as shipped", d_shipped("venus"), NEW, lambda: page_spec("venus", options=NEW)),
    ("new read: Mars, radius 3400 km typed", d_shipped("mars", radius=3400000.0), NEW,
     lambda: page_spec("mars", edit=lambda d: d["body"].update(radius=3400000.0), options=NEW)),
    ("new read: Mars, the engine finds the radius", d_mars_r, NEW, lambda: page_spec("mars", edit=e_mars_r, options=NEW)),
    ("Mars with the new read off (refuses)", d_shipped("mars"), None, lambda: page_spec("mars")),
    ("new read: water f0.3 T300", d_wet(0.3, 300.0), NEW,
     lambda: page_spec("water", {"f_ocean": 0.3, "t_top": 300.0}, options=NEW)),
    ("new read: boundary_mass core (pandora)", d_close("pandora", "boundary_mass", "core", None, 0.05, 0.7, 5700000.0), NEW,
     lambda: page_spec("pandora", edit=e_close("boundary_mass", "core", None, 0.05, 0.7, 5700000.0), options=NEW)),
    ("new read: density_factor (pandora, refuses)",
     d_close("pandora", "composition", "mantle", "density_factor", 0.9, 1.1, 5700000.0, _fit("mantle", "density_factor")), NEW,
     lambda: page_spec("pandora", edit=e_close("composition", "mantle", "density_factor", 0.9, 1.1, 5700000.0,
                                               _efit("mantle", "density_factor")), options=NEW)),
    ("new read: S on fe_alloy_hp core (pandora)", d_close("pandora", "composition", "core", "S", 0.0, 0.3, 5650000.0, _alloy_s), NEW,
     lambda: page_spec("pandora", edit=e_close("composition", "core", "S", 0.0, 0.3, 5650000.0, _ealloy_s), options=NEW)),
    ("new read: initial_porosity (pandora)",
     d_close("pandora", "composition", "mantle", "initial_porosity", 0.0, 0.6, 5700000.0, _fit("mantle", "initial_porosity")), NEW,
     lambda: page_spec("pandora", edit=e_close("composition", "mantle", "initial_porosity", 0.0, 0.6, 5700000.0,
                                               _efit("mantle", "initial_porosity")), options=NEW)),
]


#: cases also run through the adapter with the live hook off (PG2_LIVE=0), compared byte for byte with the hook on
HOOK_OFF_TOO = ("earth.yaml as declared", "water boils (refuses)", "closure boundary_mass")


#: bulk cases checked at the validate stage: the page's spec and the test's own document must give the same Body bytes
BULK_BODY = [
    ("bulk body: Earth (Wang)", d_bulk_earth(), lambda: bulk_spec("earth_wang")),
    ("bulk body: Earth + measured radius → boundary_mass", d_bulk_earth(radius_earth=RADIUS_BLOCK),
     lambda: bulk_spec("earth_wang", radius_km=6371.0)),
    ("bulk body: Mars-like (Khan) alloy core", d_bulk_mars, lambda: bulk_spec("mars_khan")),
    ("bulk body: 1 % H2O without a surface temperature refuses (validate)", d_bulk_water, _bulk_water_spec),
    ("bulk body: 1 % H2O becomes an ocean layer over a lid",
     lambda tsd, ts: d_bulk_water(tsd, ts, surface_temperature_k=300.0), lambda: _bulk_water_spec(surface_temperature_k=300.0)),
]


def check_bulk_bodies():
    import bodies
    from solver import result
    from solver.tests import test_solve as ts, test_surface_default as tsd
    ok = True
    for name, direct, spec in BULK_BODY:
        d = direct(tsd, ts)
        got, opts = bodies.build(spec())
        same = result.canonical(d) == result.canonical(got)
        tag = (f"Refusal {d.id}" if isinstance(d, result.Refusal) else
               f"Body closure {d.closure.kind}, layers {[l.id + ':' + l.material for l in d.layers]}")
        print(f"[{name}] direct {tag} | page spec gives identical canonical bytes: {same} | "
              f"page Options.silicate_records {opts.silicate_records}", flush=True)
        ok = ok and same and opts.silicate_records
    return ok


def check_core_t(tmp):
    """핵 쪽 온도: (1) ΔT 모드와 (2) 핵 쪽 직접(abs) 모드의 마지막 답이, 같은 턱을 Body.jumps 에 넣은 직접 solve() 와 바이트까지
    같은지; (3) 옛 core_state 에 넘긴 값이 새 답의 값(단위만 나눔) 그대로인지, 노드 결과가 같은 값으로 직접 부른 것과 같은지."""
    import os
    import run_one
    import core_state
    from solver import result, solve as sv
    from solver.tests import test_solve as ts
    ok = True
    for name, ct in (("core T: jump ΔT 1000 K (earth)", {"mode": "jump", "value": 1000.0}),
                     ("core T: core side 3760 K (earth, page iterates)", {"mode": "abs", "value": 3760.0})):
        spec = dict(page_spec("earth"), core_t=ct)
        sp, out = tmp / f"ct{ct['mode']}.json", tmp / f"ct{ct['mode']}o.json"
        sp.write_text(json.dumps(spec))
        subprocess.run([sys.executable, str(HERE / "run_one.py"), str(sp), str(out)], check=True,
                       env={**os.environ, "PG2_LIVE": "0"})
        got = json.loads(out.read_text())
        c = got["core_t"]
        jump = c["final_jump"] if ct["mode"] == "abs" else ct["value"]
        direct, _ = sv.solve(run_one.with_cmb_jump(ts.earth(), jump), __import__("solver.context", fromlist=["x"]).Options())
        same = got["canonical"] == result.canonical(direct)
        base, _ = sv.solve(run_one.with_cmb_jump(ts.earth(), 0.0), __import__("solver.context", fromlist=["x"]).Options())
        base_same = c["passes"][0]["radius"] == run_one._q(base, "radius")
        q = lambda k: run_one._q(direct, k)
        side = q("cmb_temperature") + jump
        ins = {"core_pressure": q("core_pressure") / 1e9, "cmb_pressure": q("cmb_pressure") / 1e9,
               "core_temperature": q("core_temperature"), "cmb_temperature": q("cmb_temperature"),
               "core_material": "fe_prem", "core_cmb_temperature": side}
        oc = got["old_core_state"]
        ins_same = oc["inputs"] == ins
        import dataclasses as dc
        node = dc.asdict(core_state.solve(**ins))
        node_same = json.dumps(oc["result"], sort_keys=True, default=str) == json.dumps(
            json.loads(json.dumps(node, default=str)), sort_keys=True, default=str)
        met = c.get("met", True) and abs(side - ct["value"]) <= c.get("tol_k", 1e9) if ct["mode"] == "abs" else True
        print(f"[{name}] solves {len(c['passes'])}, final jump {jump!r} | adapter Answer canonical identical to direct "
              f"solve() with that jump: {same} | no-jump pass equals a direct no-jump solve: {base_same} | core side "
              f"{side:.3f} K{' within ±' + str(c['tol_k']) + ' K of ' + str(ct['value']) + ': ' + str(met) if ct['mode'] == 'abs' else ''} | "
              f"old core_state inputs = the Answer's values: {ins_same}, node result as a direct call: {node_same} "
              f"({oc['result'].get('values', {}).get('conductor_phase')})", flush=True)
        ok = ok and same and base_same and met and ins_same and node_same
    return ok


#: every form of the evidence `scan_sides`, with what the page must say; the form with `too_small_below` comes with board 2-60
SIDES = [
    ("one refusal", {"one_refusal": "x"}, "모두 같은 이유로 거절됨", None),
    ("too large from", {"too_large_from": 3.0e5, "end_refusal": "x"}, "300 km 도 너무 큼", "아래 끝을 낮춰"),
    ("too small to", {"too_small_to": 2.4e6, "end_refusal": "x"}, "2400 km 도 너무 작음", "위 끝을 높여"),
    ("too small below, next has no direction (2-60)",
     {"too_small_below": 7.8e6, "next": 1.16e7, "low_refusal": "x", "next_refusal": "y"},
     ("그다음 11600 km 는 거절됐지만 너무 큰지 작은지", "답은 찾은 범위의 위 끝보다 위에 있을 수도 있음"),
     "위 끝을 높이거나, 아래 끝이 7800 km 보다 낮으면 그 값으로 올려"),
    ("between", {"lo": 5.0e6, "hi": 7.0e6, "lo_side": "low", "hi_side": "high", "shots": 6, "lo_refusal": "x", "hi_refusal": "y"},
     "사이를 6번 더 시험했지만", "양 끝을 이 둘로"),
    ("between, not tried", {"lo": 5.0e6, "hi": 7.0e6, "lo_side": "low", "hi_side": "high", "shots": 0, "lo_refusal": "x",
                            "hi_refusal": "y"}, "그 사이는 시험하지 않음", "양 끝을 이 둘로"),
    ("under", {"lo": 5.0e6, "hi": 7.0e6, "lo_side": None, "hi_side": "high", "shots": 0, "lo_refusal": "x", "hi_refusal": "y"},
     "7000 km 는 너무 큼", "7000 km 아래로 낮춰"),
    ("unknown form", {"some_new_key": 1.0e6}, "엔진 설명: ENGINE &lt;TEXT&gt;", None),
]


def check_sides():
    """The page's own sidesHtml, run in node on one evidence per form: the right words, the range advice only outside the
    bulk mode, and the solver's text without advice for a form the page does not know."""
    import shutil
    node = shutil.which("node")
    if node is None:
        print("[scan sides] node not found: the page's wording was NOT checked", flush=True)
        return False
    page = (HERE / "index.html").read_text(encoding="utf-8")
    esc = next(ln for ln in page.splitlines() if ln.startswith("const esc="))
    fn = "function sidesHtml(" + page.split("function sidesHtml(", 1)[1].split("function triesHtml(", 1)[0]
    cases = [dict(s, bulk=b, text="ENGINE <TEXT>") for _n, s, _w, _a in SIDES for b in (False, True)]
    got = json.loads(subprocess.run([node, "-e", f"{esc}\n{fn}\nconsole.log(JSON.stringify({json.dumps(cases)}.map(sidesHtml)))"],
                                    check=True, capture_output=True, text=True).stdout)
    ok = True
    for i, (name, _s, words, advice) in enumerate(SIDES):
        one, bulk = got[2 * i], got[2 * i + 1]
        words = (words,) if isinstance(words, str) else words
        good = (all(w in one and w in bulk for w in words) and "«찾는 범위»" not in bulk and "NaN" not in one + bulk
                and "undefined" not in one + bulk and (advice in one if advice else "«찾는 범위»" not in one))
        print(f"[scan sides: {name}] page words as expected: {good}{'' if good else ' ' + one}", flush=True)
        ok = ok and good
    return ok


def check_ref_map():
    """Every REF_KO key in index.html is a real refusal id (solver.refusals.REGISTRY), and every PREFIX_KO key is the
    prefix of at least one; a key that names no id would never show (audit 64)."""
    import re
    from solver import refusals
    page = (HERE / "index.html").read_text(encoding="utf-8")
    keys = re.findall(r"^ '([a-z_]+\.[a-z_0-9.]+)':\[", page.split("const REF_KO={", 1)[1].split("};", 1)[0], re.M)
    prefixes = re.findall(r"'([a-z_]+)':'", page.split("const PREFIX_KO={", 1)[1].split("};", 1)[0])
    ids = set(refusals.REGISTRY)
    bad = [k for k in keys if k not in ids] + [p for p in prefixes if not any(i.startswith(p + ".") for i in ids)]
    print(f"[ref map] {len(keys)} id keys, {len(prefixes)} prefixes against {len(ids)} registry ids: "
          f"{'all real' if not bad else 'NOT REAL ' + str(bad)}", flush=True)
    return bool(keys) and not bad


def main():
    if not check_ref_map():
        print("SELFCHECK FAIL")
        sys.exit(1)
    if not check_sides():
        print("SELFCHECK FAIL")
        sys.exit(1)
    if not check_bulk_bodies():
        print("SELFCHECK FAIL")
        sys.exit(1)
    if "--map-only" in sys.argv:
        print("SELFCHECK PASS (map only)")
        return
    names = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not names or any("core T" in n for n in names):
        if not check_core_t(Path(tempfile.mkdtemp(prefix="pg2ct-"))):
            print("SELFCHECK FAIL (core T)")
            sys.exit(1)
        if names and all("core T" in n for n in names):
            print("SELFCHECK PASS (core T)")
            return
    from solver import context, result, solve as sv
    from solver.tests import test_solve as ts, test_surface_default as tsd
    tmp = Path(tempfile.mkdtemp(prefix="pg2check-"))
    ok_all, ran = True, 0
    for i, (name, direct_body, direct_opts, spec_of) in enumerate(CASES):
        if names and not any(n in name for n in names):
            continue
        ran += 1
        opts = _opts(**direct_opts) if direct_opts else context.Options()
        t0 = time.monotonic()
        dbody = direct_body(tsd, ts)
        if isinstance(dbody, result.Refusal):        # the validate stage refused: that refusal is the outcome
            direct, _w = dbody, None
        else:
            direct, _w = sv.solve(dbody, opts)
        t1 = time.monotonic()
        sp, out = tmp / f"s{i}.json", tmp / f"o{i}.json"
        sp.write_text(json.dumps(spec_of()))
        subprocess.run([sys.executable, str(HERE / "run_one.py"), str(sp), str(out)], check=True)   # live hook on
        got = json.loads(out.read_text())
        same = got.get("canonical") == result.canonical(direct)
        live = Path(str(out) + ".live")
        passes = sum(1 for ln in live.read_text().splitlines() if '"pass"' in ln) if live.exists() else 0
        if name in HOOK_OFF_TOO:                     # the same spec with the hook off: the adapter alone
            off = tmp / f"o{i}off.json"
            import os
            subprocess.run([sys.executable, str(HERE / "run_one.py"), str(sp), str(off)], check=True,
                           env={**os.environ, "PG2_LIVE": "0"})
            got_off = json.loads(off.read_text())
            hook_same = got_off.get("canonical") == got.get("canonical")
            same = same and hook_same and not Path(str(off) + ".live").exists()
            print(f"  [{name}] hook off vs on: canonical bytes identical: {hook_same}", flush=True)
        hook_err = live.exists() and "hook_error" in live.read_text()
        same = same and not hook_err
        line = f"[{name}] direct {type(direct).__name__} ({t1 - t0:.0f} s) | adapter {got['type']} " \
               f"({got['wall_s']:.0f} s, live hook on, {passes} passes logged{', HOOK ERROR' if hook_err else ''}) | canonical bytes identical: {same}"
        if isinstance(direct, result.Refusal):
            verb = got.get("outcome", {}).get("text") == direct.text and got["outcome"].get("id") == direct.id
            line += f" | refusal {direct.id!r}, text verbatim: {verb}"
            same = same and verb
            if "every tried radius" in name:
                same = same and "scan" in direct.evidence and "scan_sides" in direct.evidence
            if "scan" in direct.evidence and got["stage"] != "validate":       # every tried radius is shown, worded by the solver
                rows = (got.get("trials") or {}).get("rows") or []
                listed = bool(rows) and all(t["F"] is not None or t["id"] for t in rows)
                line += f" | tried values listed: {len(rows)}, each refusal with an id: {listed}"
                same = same and listed
        elif isinstance(direct, result.Answer):
            R = next(q.point for q in direct.quantities if q.key == "radius")
            gap = [n.fields for n in direct.notes if n.kind == "radius_scan_gap"]
            line += f" | R {R!r}" + (f" | found between two scanned radii: {gap[0]}" if gap else "")
            if "2-51" in name:
                same = same and bool(gap)
            if dbody.closure.kind != "R" and dbody.radius is not None:            # radius given: R must be the declared one; the root is shown on the page
                r0 = float(dbody.radius.value)
                root_same = got.get("x_root") == _w
                line += f" | declared R {r0!r}, |R/R0-1| {abs(R / r0 - 1):.1e}, found {dbody.closure.name or dbody.closure.layer} " \
                        f"x = {_w!r}, page x_root identical: {root_same}"
                same = same and root_same and abs(R / r0 - 1) <= 1e-9
        import bodies                                # the page's «내가 정함» chooser greys a choice on this precheck
        pre = bodies.precheck(json.loads(sp.read_text()))
        if pre.get("ok"):
            line += " | precheck ok"
        else:                                        # a precheck refusal must be the solve's own refusal, word for word
            pre_same = isinstance(direct, result.Refusal) and pre["id"] == direct.id and pre["text"] == direct.text
            line += f" | precheck refuses {pre['id']!r}, same id and text as solve: {pre_same}"
            same = same and pre_same
        if got["type"] in ("error", "BodyRejected"):
            line += f" | {got['text'][-300:]}"
        print(line, flush=True)
        ok_all = ok_all and same
    print(f"SELFCHECK {'PASS' if ok_all and ran else 'FAIL'} ({ran} cases)")
    sys.exit(0 if ok_all and ran else 1)


if __name__ == "__main__":
    main()
