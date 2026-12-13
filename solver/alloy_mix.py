# 철 합금 조성 기록의 평가기 — alloy_mix 꼴 기록의 행(경원소)만 읽어 두 앵커 액체 핵 상과 재질을 짓고, 옛 HuangTwoAnchorPhase 의 연산 순서를 그대로 따름
"""The evaluator of an `alloy_mix` record (iron-alloy record registration §1.1, §1.4; post-freeze note 2 §5).

The record holds every number and every text: the pure-liquid-Fe end member at the two anchors, the pressure frame,
the summation order and one row per light element. This module reads only the record and builds:

- `mole_fractions(alloy, weights)`: wt → mole fraction with Fe the remainder, summed in the record's row order (never
  the body's key order; a row the body does not declare enters as an exact 0.0);
- `AlloyMixPhase`: an `eos.Phase` whose operations are `eos.HuangTwoAnchorPhase`'s, step for step and in the same
  floating-point order, over the record's values (the legacy order is the reference; a ULP difference is fixed by
  matching the order, never by a tolerance);
- `material(alloy, weights)`: the one-phase `eos.Material` the core view reads through the legacy core path
  (eos.Material + interior._adiabatic_dtdp), as `legacy_materials.build_fe_core_light` builds the legacy one.

Nothing numeric is taken from eos's Huang constants on this route. eos supplies only the machinery (Phase, Material,
PhaseGap, the BM2 turn point of the K′ = 4 isotherm and the density-reach counters the legacy phase also
writes). The two totals of the mole conversion use `sum`, as eos.core_mole_fractions does: on Python 3.12 `sum` of
floats is compensated, so a plain left-to-right loop differs from it in the last bit (measured on the A2 grid). solver/
is outside test_c143_guard's census roots (engine/, scripts/).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from solver import legacy_materials as lm

eos = lm.eos


def _v(c) -> float:
    """A record constant's value ({value, unit, source, grade, …}) or a bare number."""
    return float(c["value"]) if hasattr(c, "get") else float(c)


@dataclass(frozen=True)
class Row:
    element: str
    molar_mass: float
    kind: str                       # "quadratic" (a, b) as S, or "constant" (b)
    drho: tuple                     # per anchor: (a, b) or (b,)  [g/cm³]
    dkt: tuple                      # per anchor: (a, b) or (b,)  [GPa] — the report line only (rule item 4)
    c_max: float                    # sampled end, mole fraction
    beyond: str                     # the grade text past c_max (str.format: c_s, c, beyond, element, c_max)


@dataclass(frozen=True)
class Alloy:
    """An alloy_mix record, read once into plain tuples (hashable, so phases built from it compare by value)."""
    record_id: str
    p: tuple                        # anchor pressures [Pa], (19, 35) GPa
    t: tuple                        # anchor temperatures [K]
    rho: tuple                      # pure Fe ρ [kg/m³]
    k_t: tuple                      # pure Fe K_T [Pa]
    alpha: tuple                    # [1/K]
    c_v: tuple                      # [J kg⁻¹ K⁻¹]
    gamma: tuple                    # printed γ (carried, not used: γ is derived, rule item 3)
    p_floor: float                  # [Pa]
    p_graded_above: float           # [Pa]
    p_ceiling: float                # [Pa]
    k0p: float
    fe_molar_mass: float
    rows: tuple                     # Row, in the summation order
    texts: tuple                    # sorted (key, text) pairs

    def text(self, key: str) -> str:
        return dict(self.texts)[key]

    @property
    def elements(self) -> tuple:
        return tuple(r.element for r in self.rows)


def alloy_of(record) -> Alloy:
    """The Alloy of a registry record (its one phase's `eos.alloy_mix` block)."""
    am = record["phases"][0]["eos"]["alloy_mix"]
    an = am["anchors"]
    rows = []
    for r in am["rows"]:
        keys = ("a", "b") if r["kind"] == "quadratic" else ("b",)

        def cols(block):
            """one column per anchor, in the anchors' order (the kind rule checks the tags match)"""
            return tuple(tuple(_v(col[k]) for k in keys) for col in block)
        rows.append(Row(r["element"], _v(r["molar_mass"]), r["kind"], cols(r["drho"]), cols(r["dkt"]),
                        _v(r["c_max"]), r["beyond_text"]))
    fr = am["frame"]
    return Alloy(record["id"],
                 tuple(_v(a["p"]) for a in an), tuple(_v(a["t"]) for a in an), tuple(_v(a["rho"]) for a in an),
                 tuple(_v(a["k_t"]) for a in an), tuple(_v(a["alpha"]) for a in an),
                 tuple(_v(a["c_v"]) for a in an), tuple(_v(a["gamma"]) for a in an),
                 _v(fr["p_floor"]), _v(fr["p_graded_above"]), _v(fr["p_ceiling"]), _v(fr["k0p"]),
                 _v(am["fe_molar_mass"]), tuple(rows), tuple(sorted(dict(am["texts"]).items())))


def mole_fractions(alloy: Alloy, weights) -> tuple:
    """Mass fractions → mole fractions, one per row in the record's order (registration §1.4, r2 H3 on ced0bbb6).

    `eos.core_mole_fractions`' rule: Fe is the remainder; the light sum must lie in [0, 1). The light fractions are
    summed in row order, the moles are built Fe first and then the rows, and the total is summed in that order. A row
    the body does not declare enters as an exact 0.0 (bit-neutral, as the legacy builder's always-present O and C).
    A component the record does not take raises ValueError, naming it."""
    unknown = sorted(set(weights) - set(alloy.elements))      # Fe too: it is the remainder, never declared (68 N2)
    if unknown:
        raise ValueError(f"{alloy.record_id}: 이 기록이 받지 않는 성분 {unknown} (받는 것: {list(alloy.elements)})")
    w = [float(weights.get(r.element, 0.0)) for r in alloy.rows]
    w_light = sum(w)
    if not 0.0 <= w_light < 1.0:
        raise ValueError(f"가벼운 원소의 무게분율 합이 0–1 밖이다: {w_light}")
    moles = [(1.0 - w_light) / alloy.fe_molar_mass] + [x / r.molar_mass for x, r in zip(w, alloy.rows)]
    total = sum(moles)
    return tuple(m / total for m in moles[1:])


# ── the two-anchor rule over the record's values (eos's «두 앵커» block, operation for operation) ─────────────────────
def _line(alloy: Alloy, v19: float, v35: float, p: float) -> tuple:
    p19, p35 = alloy.p
    s = (v35 - v19) / (p35 - p19)
    return v19 + s * (p - p19), s


def _bm2_ln(alloy: Alloy, i: int, p: float) -> tuple:
    # the record holds ρ [kg/m³] and K_T [Pa] in SI; eos converts its printed g/cm³ and GPa here (×1e3, ×1e9), and both
    # products are exact for these values (8083.0, 8640.0, 1.56e11, 2.15e11), so the bits are the same
    p_ref, rho_ref, k_ref = alloy.p[i], alloy.rho[i], alloy.k_t[i]
    c = 1.5 * k_ref
    lo, hi, x = eos.BM2_TURN, 4.0, 1.0
    for _ in range(100):
        f = p_ref + c * (x ** (7.0 / 3.0) - x ** (5.0 / 3.0)) - p
        if f > 0.0:
            hi = x
        else:
            lo = x
        d = c * (7.0 / 3.0 * x ** (4.0 / 3.0) - 5.0 / 3.0 * x ** (2.0 / 3.0))
        nxt = x - f / d if d > 0.0 else 0.5 * (lo + hi)
        if not lo < nxt < hi:
            nxt = 0.5 * (lo + hi)
        if abs(nxt - x) <= 1e-15 * x:
            x = nxt
            break
        x = nxt
    else:
        raise ValueError(f"순수 Fe {alloy.p[i] / 1e9:g}GPa BM2 등온선이 {p / 1e9:.6g} GPa 에서 수렴하지 않는다")
    k = c * (7.0 / 3.0 * x ** (7.0 / 3.0) - 5.0 / 3.0 * x ** (5.0 / 3.0))
    return math.log(rho_ref * x), 1.0 / k


def fe_path(alloy: Alloy, p: float) -> tuple:
    """Pure liquid Fe on the path T_path(P): (ln ρ, d ln ρ/dP) — eos.huang_fe_path."""
    p19, p35 = alloy.p
    t_path, dt_path = _line(alloy, alloy.t[0], alloy.t[1], p)
    alpha, dalpha = _line(alloy, alloy.alpha[0], alloy.alpha[1], p)
    if p19 <= p <= p35:
        h = p35 - p19
        u = (p - p19) / h
        ends = []
        for i in (0, 1):
            ends.append((math.log(alloy.rho[i]), 1.0 / alloy.k_t[i] - alloy.alpha[i] * dt_path))
        (l0, m0), (l1, m1) = ends
        h00, h10, h01, h11 = (2 * u ** 3 - 3 * u ** 2 + 1, u ** 3 - 2 * u ** 2 + u, -2 * u ** 3 + 3 * u ** 2, u ** 3 - u ** 2)
        d00, d10, d01, d11 = (6 * u ** 2 - 6 * u, 3 * u ** 2 - 4 * u + 1, -6 * u ** 2 + 6 * u, 3 * u ** 2 - 2 * u)
        return (h00 * l0 + h10 * h * m0 + h01 * l1 + h11 * h * m1,
                (d00 * l0 + d01 * l1) / h + d10 * m0 + d11 * m1)
    i, t_a = (0, alloy.t[0]) if p < p19 else (1, alloy.t[1])
    lr, dlr = _bm2_ln(alloy, i, p)
    return lr - alpha * (t_path - t_a), dlr - dalpha * (t_path - t_a) - alpha * dt_path


def drho(alloy: Alloy, x: tuple, p: float) -> tuple:
    """Eq. 7's Δρ(x, P) [kg/m³] and its P slope — eos.huang_drho over the record's rows, in row order. A quadratic row
    gives b·c + a·c²/2, a constant row b·c; each column is P-linear through its two anchor values. The first row starts
    the total (as the legacy S term does), each later row adds to it."""
    d = dd = None
    for r, c in zip(alloy.rows, x):
        if r.kind == "quadratic":
            a, da = _line(alloy, r.drho[0][0], r.drho[1][0], p)
            b, db = _line(alloy, r.drho[0][1], r.drho[1][1], p)
            t, dt = b * c + a * c * c / 2.0, db * c + da * c * c / 2.0
        else:
            v, dv = _line(alloy, r.drho[0][0], r.drho[1][0], p)
            t, dt = v * c, dv * c
        d, dd = (t, dt) if d is None else (d + t, dd + dt)
    return d * 1e3, dd * 1e3


@dataclass(frozen=True)
class AlloyMixPhase(eos.Phase):
    """The record's liquid core phase: eos.HuangTwoAnchorPhase's reading spots under the same names, over the record's
    values (eos's «두 앵커» docstring). `alloy` is the record, `x` the mole fractions in its row order."""
    alloy: Alloy = None
    x: tuple = ()

    @property
    def ceiling_why(self) -> str:
        return self.alloy.text("ceiling_why")

    def ln_rho(self, p: float, t: float) -> tuple:
        al = self.alloy
        lp, dlp = fe_path(al, p)
        t_path, dt_path = _line(al, al.t[0], al.t[1], p)
        alpha, dalpha = _line(al, al.alpha[0], al.alpha[1], p)
        t = t_path if t is None or t <= 0.0 else t
        d, dd = drho(al, self.x, p)
        rho_path = math.exp(lp)
        br = 1.0 + d / rho_path
        if not br > 0.0:
            raise eos.PhaseGap(self.name, p, al.text("phase_gap").format(br=br))
        return (lp - alpha * (t - t_path) + math.log(br),
                dlp - dalpha * (t - t_path) + alpha * dt_path + (dd - d * dlp) / rho_path / br)

    def density(self, p: float, t: float = 0.0, t_pot: float = 0.0, _p_th: float | None = None) -> float:
        return math.exp(self.ln_rho(p, t)[0])

    def k_t_at(self, p: float, t: float = 0.0) -> float:
        return 1.0 / self.ln_rho(p, t)[1]

    def alpha_at(self, p: float) -> float:
        return _line(self.alloy, self.alloy.alpha[0], self.alloy.alpha[1], p)[0]

    def thermal_pressure(self, t: float, t_pot: float = 0.0, p: float | None = None) -> float:
        return 0.0

    def dpdt_v(self, t: float, t_pot: float = 0.0, p: float | None = None) -> float:
        if p is None:
            raise ValueError(f"{self.name}: 두 앵커 상의 αK_T 는 압력을 요구한다")
        return self.alpha_at(p) * self.k_t_at(p, t)

    def c_v_at(self, p: float | None = None, t: float | None = None) -> float:
        if p is None:
            raise ValueError(f"{self.name}: 두 앵커 상의 C_V 는 압력을 요구한다")
        return _line(self.alloy, self.alloy.c_v[0], self.alloy.c_v[1], p)[0]

    def gruneisen(self, rho: float, t: float, t_pot: float = 0.0, p: float | None = None) -> float:
        if rho <= 0.0:
            return 0.0
        return self.dpdt_v(t, t_pot, p) / (rho * self.c_v_at(p, t))

    def pressure(self, rho: float) -> float:
        raise ValueError(f"{self.name}: 두 앵커 상의 ρ 는 (P, T) 의 닫힌 꼴이다 — 냉각 곡선 P(ρ) 가 없다")

    def density_reach(self, p: float) -> tuple:
        why = []
        if p > self.p_graded_above:
            eos.DENSITY_REACH["graded"] += 1
            why.append(self.alloy.text("graded_reason").format(p_gpa=p / 1e9,
                                                               beyond_gpa=(p - self.p_graded_above) / 1e9))
        for r, c in zip(self.alloy.rows, self.x):
            if c > r.c_max:
                why.append(r.beyond.format(c_s=c, c=c, beyond=c - r.c_max, element=r.element, c_max=r.c_max))
        return ("graded-extrapolation", " · ".join(why)) if why else ("ok", "")

    def note_below_ref(self, p: float) -> None:
        if not p < self.p_ref:
            return
        eos.DENSITY_REACH["beyond_measured"] += 1
        lo = eos.DENSITY_BELOW_REF["lowest_pa"]
        if lo is None or p < lo:
            eos.DENSITY_BELOW_REF["lowest_pa"] = p
        ratio = p / self.p_ref
        cur = eos.DENSITY_BELOW_REF["min_p_over_ref"]
        if cur is None or ratio < cur:
            eos.DENSITY_BELOW_REF["min_p_over_ref"] = ratio


def phase_name(alloy: Alloy, x: tuple) -> str:
    """The legacy rule (huang_core_phase): the prefix, then each element with x > 0 in row order, x formatted .4f."""
    return alloy.text("name_prefix") + "".join(f"{r.element}{c:.4f}" for r, c in zip(alloy.rows, x) if c > 0.0)


def phase(alloy: Alloy, x: tuple) -> AlloyMixPhase:
    """eos._huang_two_anchor over the record: a probe for the 19 GPa mixed ρ and K_T, then the phase."""
    name = phase_name(alloy, x)
    ceiling = alloy.p_ceiling
    probe = AlloyMixPhase(name=name, form="huang_two_anchor", rho0=1.0, k0=1.0, k0p=alloy.k0p, p_max=ceiling,
                          ref=alloy.text("ref"), alloy=alloy, x=x)
    p19, t19 = alloy.p[0], alloy.t[0]
    rho19, k19 = probe.density(p19, t19), probe.k_t_at(p19, t19)
    alpha, c_v = alloy.alpha[0], alloy.c_v[0]
    return AlloyMixPhase(
        name=name, form="huang_two_anchor",
        rho0=rho19, k0=k19, k0p=alloy.k0p, p_min=alloy.p_floor, p_max=ceiling, p_ref=p19,
        alpha_k=alpha * k19, t_ref=t19, t_ref_kind="isotherm", c_v_ref=c_v,
        thermal_source_state="liquid", thermal_source_composition="pure-Fe-liquid",
        p_graded_above=alloy.p_graded_above, ref=alloy.text("ref"), fit_state="liquid",
        join=alloy.text("join"), join_note=alloy.text("join_note"), alloy=alloy, x=x)


def material_name(alloy: Alloy, weights) -> str:
    """The material's name, from the declared mass fractions as the legacy builder names it (wt% to 4 decimals):
    `closure.opposite_walls` and every refusal key on the view's material id, and the legacy core's id changes with its
    S, so two trial cores at different S are two «materials» there. The record's id follows the same rule over its own
    declared rows, so the closure's choices, and with them A3's bits, are the legacy core's (iron-alloy record A3)."""
    return alloy.record_id + "".join(f"_{r.element.lower()}{float(weights[r.element]) * 100:.4f}" for r in alloy.rows
                                     if r.element in weights)


def material(alloy: Alloy, weights):
    """The core material at these mass fractions: the record's phase in an eos.Material with the record's refusal
    texts (as legacy_materials.build_fe_core_light builds the legacy one)."""
    x = mole_fractions(alloy, weights)
    ph = phase(alloy, x)
    name = material_name(alloy, weights)
    return eos.Material(
        name, f"{name} · {ph.name}", (ph,),
        fit_composition="-".join([alloy.text("fit_composition_base")]
                                 + [r.element for r, c in zip(alloy.rows, x) if c > 0.0]), role="core",
        gap_reason=alloy.text("gap_reason"), under_reason=alloy.text("under_reason"),
        floor_source=alloy.text("floor_source"), over_reason=alloy.text("over_reason"))


class AlloyMixView(lm.LegacyView):
    """The core view of an alloy_mix record (iron-alloy record post-freeze note 2 §5): the record's material read
    through LegacyView's own methods, the legacy core path (eos.Material + interior._adiabatic_dtdp), so whole solves are
    bit-equal to the legacy core's (A3; the legacy order is the reference).

    What makes it a record view is declared here, not inferred from its type: `record` is the registry record
    (solve._material_bytes and views_stamp hash it), and `arithmetic` names the path. It defines no `transitions`, so
    events.layer_events reads its events from `.mat`, as the legacy core's. It is not a material_view.RecordView, so no
    RecordView reader takes it for one. With c_H > 0 the record's h_thermal_note rides with every answer (§1.2), through
    `typed_notes`, the channel a non-record view's notes take (material_notes)."""
    #: range-flag §1 item 4: the alloy record declares its reach (density_reach), so the view is in data and its
    #: graded nodes ride as material_reach spans; HpView inherits it
    range_level = "in_data"


    def __init__(self, record, weights, t_pot: float, p_stop: float = 0.0):
        alloy = alloy_of(record)
        mat = material(alloy, weights)
        super().__init__(mat.name, mat, t_pot, p_stop)        # the material's name, as solve builds the legacy view
        self.record = record
        self.arithmetic = "legacy_core_path"                  # declared here, with `record` (directing's condition 1)
        self.alloy = alloy
        self.x = mat.phases[0].x

    def _record_notes(self, p: float, t: float) -> tuple:
        """The record's declared phase notes whose box holds (P, T), as material_view's _declared_notes gives them for a
        record view (follow-up (b): the 2a/hp 31.75–35.75 GPa inflection note did not reach an alloy answer)."""
        import math
        from solver import material_view as mv
        out = []
        for rp in self.record.get("phases", ()):
            for n in rp.get("notes", ()):
                b = n["box"]
                if b["p_min"] <= p <= b["p_max"] and b.get("t_min", -math.inf) <= t <= b.get("t_max", math.inf):
                    out.append(mv.DeclaredNote(self.material_id, rp["id"], n["text"], mv.IN_DATA))   # range-flag: as _declared_notes
        return tuple(out)

    def typed_notes(self, p: float, t: float) -> tuple:
        notes = tuple(super().typed_notes(p, t)) + self._record_notes(p, t)
        c_h = dict(zip(self.alloy.elements, self.x)).get("H", 0.0)
        if c_h > 0.0:
            from solver import material_view as mv
            notes = tuple(notes) + (mv.DeclaredNote(self.material_id, self.mat.phases[0].name,
                                                    self.alloy.text("h_thermal_note"), mv.IN_DATA),)
        return notes
