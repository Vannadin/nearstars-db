# 놀이터 v2 천체 목록 — 새 엔진(solver/)이 받는 Body 를 바깥에서 만든다 (solver/ 는 한 줄도 안 고침)
"""Body builders for the v2 playground. Each entry takes only inputs the solver's Body really holds.

- earth: engine/bodies/earth.yaml through from_v1, with mass, potential temperature, core mass fraction and the
  conductive lid (lithosphere + crust) as the editable inputs.
- water: the ocean body of solver/tests/test_surface_default.wet (Earth core + mantle, the lid removed, an h2o ocean
  layer by mass fraction), with ocean fraction, surface temperature and an optional declared surface pressure.
- Mars and Venus are not offered: their new read waits for board item 3 (step B4k).
"""
from __future__ import annotations

import dataclasses

M_EARTH = 5.972e24

CATALOG = {
    "earth": {
        "label": "지구형 암석 천체 (earth.yaml)",
        "fields": [
            {"key": "mass_earth", "label": "질량", "unit": "M⊕", "default": 1.0, "min": 0.3, "max": 3.0, "step": 0.05},
            {"key": "t_pot", "label": "맨틀 포텐셜 온도", "unit": "K", "default": 1600.0, "min": 1400, "max": 2000, "step": 10},
            {"key": "core_mf", "label": "핵 질량 비", "unit": "", "default": 0.325, "min": 0.1, "max": 0.6, "step": 0.005},
            {"key": "lid", "label": "전도 뚜껑(암석권+지각)", "unit": "", "default": 1, "choices": [[1, "켬"], [0, "끔"]]},
        ],
        "slow": "뚜껑을 켜면 수 분 걸릴 수 있음",
    },
    "water": {
        "label": "물 천체 (지구 핵·맨틀 + h2o 바다, 뚜껑 없음)",
        "fields": [
            {"key": "mass_earth", "label": "질량", "unit": "M⊕", "default": 1.0, "min": 0.3, "max": 3.0, "step": 0.05},
            {"key": "f_ocean", "label": "바다 질량 비", "unit": "", "default": 0.3, "min": 0.01, "max": 0.6, "step": 0.01},
            {"key": "t_top", "label": "표면 온도", "unit": "K", "default": 300.0, "min": 250, "max": 700, "step": 5},
            {"key": "p_s", "label": "표면 압력(선언, 비우면 기본값)", "unit": "Pa", "default": None, "optional": True},
        ],
        "slow": "30 % 바다는 약 3–4분",
    },
}

# 슬라이더 범위는 화면 편의일 뿐 solver 의 허용 범위가 아니다: 범위 밖 값은 칸에 직접 쳐서 넣을 수 있고, 판단은 solver 가 한다.
NOT_OFFERED = {
    "mars": "화성은 새 읽기가 보드 3번(B4k 단계)을 기다림",
    "venus": "금성은 새 읽기가 보드 3번(B4k 단계)을 기다림",
}


def _earth_yaml():
    from solver import from_v1
    body, _aside = from_v1.load_v1("engine/bodies/earth.yaml")
    return body


def _num(v, default):
    if v is None or v == "":
        return default
    return float(v)


def _with_mass(body, mass_earth):
    return dataclasses.replace(body, surface=dataclasses.replace(body.surface, m=mass_earth * M_EARTH))


def earth(inp: dict):
    from solver import body as b
    e = _earth_yaml()
    lay = []
    for l in e.layers:
        if l.role == "core":
            l = dataclasses.replace(l, extent=b.Extent("mass_fraction", _num(inp.get("core_mf"), 0.325)))
        if l.thermal == "conductive" and not int(_num(inp.get("lid"), 1)):
            continue
        lay.append(l)
    e = dataclasses.replace(e, layers=tuple(lay),
                            surface=dataclasses.replace(e.surface, t_pot=_num(inp.get("t_pot"), 1600.0)))
    return _with_mass(e, _num(inp.get("mass_earth"), 1.0))


def water(inp: dict):
    """Same construction as solver/tests/test_surface_default.wet (copied, so the tool does not import tests)."""
    from solver import body as b
    f = _num(inp.get("f_ocean"), 0.3)
    t_top = _num(inp.get("t_top"), 300.0)
    p_s = inp.get("p_s")
    e = _earth_yaml()
    e = dataclasses.replace(e, layers=tuple(l for l in e.layers if l.thermal != "conductive"))
    ls = []
    for lay in e.layers:
        if lay.extent is not None and lay.extent.kind == "mass_fraction":
            lay = dataclasses.replace(lay, extent=b.Extent("mass_fraction", lay.extent.value * (1 - f)))
        elif lay.role == "mantle":
            lay = dataclasses.replace(lay, extent=b.Extent("mass_fraction", 0.675 * (1 - f)))
        ls.append(lay)
    ls = [lay for lay in ls if lay.role in ("core", "mantle")]
    ls[-1] = dataclasses.replace(ls[-1], extent=None)
    ls.append(b.Layer(id="ocean", role="ocean", material="h2o", extent=b.Extent("mass_fraction", f)))
    surface = dataclasses.replace(e.surface, t_pot=t_top)
    if p_s not in (None, ""):
        surface = dataclasses.replace(surface, p_s=float(p_s), p_s_source="declared")
    body = dataclasses.replace(e, name=f"wet{f}", layers=tuple(ls), surface=surface,
                               jumps={**(e.jumps or {}), "mantle/ocean": 1600.0 - t_top})
    return _with_mass(body, _num(inp.get("mass_earth"), 1.0))


BUILD = {"earth": earth, "water": water}


def build(kind: str, inp: dict):
    if kind not in BUILD:
        raise ValueError(f"body {kind!r} is not offered: {NOT_OFFERED.get(kind, 'unknown')}")
    return BUILD[kind](inp)
