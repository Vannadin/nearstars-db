# 거절 사전 — 입력 거절(A7)과 풀이 거절(A1)의 id · 근거 칸 · 문장 틀을 한곳에 둔다 (phase1-design D-A7-6).
"""The one refusal registry of the phase-1 solver (`rewrite/phase1-design.frozen.md` D-A7-6, D-A3-2, §A1.5).

Each id declares its evidence fields and a Korean text template. `make` builds a `Refusal` and checks the id and
the fields; `no_answer` does the same for a `NoAnswer`. The text is rendered from the fields and never parsed back:
consumers read `Refusal.id` and `Refusal.evidence` (X3). A7 owns this module; A1 registers the `solve.*` ids
(evidence sets as b9 sent them, 2026-10-09).
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

from solver.body import CLOSURE_KINDS
from solver.result import NO_ANSWER_REASONS, NoAnswer, Refusal, Where


@dataclass(frozen=True)
class Entry:
    id: str
    fields: tuple          # required evidence fields (a field may hold None where the entry says so)
    template: str          # str.format over the evidence fields and `where`
    optional: tuple = ()   # evidence fields that may be absent
    preamble: str = ""     # lay sentence put before the technical one (R-C122-4)
    solve: bool = False    # a solver refusal: carries the common solve fields, checked below


#: Common fields of every `solve.*` id (b9): the closure scalar's trial or root value (or None), the closure kind,
#: the pass kind, and the reached state {m, r, P, T, layer_id} where one exists.
SOLVE_COMMON = ("x", "closure_kind", "pass_kind")
#: Optional on every solve.* id: the reached state, the scan trace, and the walls and solved regions (§A1.5: «the
#: refusal at the lowest-x wall is the Outcome, with the scan in the evidence»; b9 2026-10-09).
SOLVE_OPTIONAL = ("state", "scan", "walls", "solved_regions",
                  "first_attempt",   # phase-1 design note 18: a retried closure's first residual failure
                  "scan_sides")      # 2-51: the radii where the refusals turn from «too small» to «too large»
PASS_KINDS = ("scan", "wall", "brent", "accepted", "band", "probe", "gap")   # gap: prereg-gap-wall §1.2
#: A wall record (b9 2026-10-09): the trial x, what stopped it (a refusal id or a NoAnswer reason), the reached state,
#: and whether the wall's position was located.
WALL_FIELDS = ("x", "outcome_kind", "id_or_reason", "state", "located")
EVENT_CAPS = ("EVENT_MIN_PROGRESS", "EVENT_RESTARTS_STEP", "EVENT_RESTARTS_SOLVE", "EVENT_REWALKS")

_SOLVE = (
    Entry("solve.no_bracket", ("x_lo", "x_hi", "F_lo", "F_hi", "n_scan", "walls", "solved_regions"),
          "닫힘 잔차가 선언 범위 [{x_lo}, {x_hi}] 에서 부호를 바꾸지 않는다 — F {F_lo} · {F_hi}, 훑기 {n_scan} 번"),
    Entry("solve.two_roots", ("roots", "F_scan", "n_scan"),
          "닫힘 잔차의 근이 둘 이상이다 — 근 {roots} (훑기 {n_scan} 번)"),
    Entry("solve.material_domain", ("material_id", "axis", "bound", "bound_kind", "source", "message_old", "t", "gap"),
          "물질 '{material_id}' 이(가) 값을 내지 않았다 — 축 {axis}, 종류 {bound_kind}, 도달값 {bound} (출처 {source})"),
    Entry("solve.unlocated_discontinuity", ("h", "h_min", "m_at", "err_norm", "rejected_in_row"),
          "걸음이 h_min {h_min} 밑으로 줄었는데 그 자리(m {m_at})에 찾은 경계가 없다 — 오차 {err_norm}, 연속 기각 {rejected_in_row}"),
    Entry("solve.coexist_crossed", ("segment", "crossed", "m", "P", "T"),
          "공존 구간 '{segment}' 위에서 다른 상 경계 '{crossed}' 를 만났다 (P {P}, T {T}) — 불변점은 만들지 않았다"),
    Entry("solve.coexist_reentered", ("curve", "m", "P", "T", "exit_m"),
          "공존 구간 '{curve}' 를 빠져나온 뒤(m {exit_m}) 최소 진척 안에 옛 쪽으로 돌아왔다 (P {P}, T {T})"),
    Entry("solve.coexist_unfinished", ("curve", "m", "P", "T", "reason"),
          "공존 구간 '{curve}' 가 끝나기 전에 걸음이 멈췄다 (P {P}, T {T}): {reason}"),
    Entry("solve.seam_side_undefined", ("event_name", "m", "nudges"),
          "경계 '{event_name}' 에 착지한 뒤 새 쪽으로 {nudges} ulp 민 자리에서 경계 함수가 정의되지 않는다 (m {m}) "
          "(가벼운 격자 정식화 3단계 §4)",
          optional=("new_side",)),   # step 3 note 4: "jump" for a gibbs-form event (bound OLD_SIDE_MARGIN); absent = walk
    Entry("solve.seam_side_unreached", ("event_name", "m", "nudges", "g"),
          "경계 '{event_name}' 에 착지한 뒤 {nudges} ulp 를 밀어도 새 쪽에 닿지 않는다 (m {m}, g {g}) "
          "(가벼운 격자 정식화 3단계 §4 — 걷는 경계는 NUDGE_MAX ulp 까지, gibbs 꼴 경계는 OLD_SIDE_MARGIN 한 번 건너뛰기, "
          "3단계 노트 4)",
          optional=("new_side",)),   # step 3 note 4: as above
    Entry("solve.event_chatter", ("event_name", "count", "cap_name", "cap_value"),
          "경계 사건 '{event_name}' 이(가) {count} 번 되풀이돼 {cap_name} {cap_value} 에 걸렸다", optional=("g", "tol")),
    # registration-vi post-freeze note (directing (ii) 2026-12-17): a conductive lid that meets a material line
    Entry("solve.lid_meets_boundary", ("layer_id", "curve", "p", "t", "depth_m", "got_m"),
          "전도 뚜껑 '{layer_id}' 이(가) 바닥에 닿기 전에 물질의 경계 '{curve}' 를 만난다 — {p} Pa · {t} K, 깊이 {depth_m} m. "
          "뚜껑은 한 물질의 한 상으로 선언되어 경계를 건너지 않는다; 더 깊은 상은 따로 층으로 선언한다"),
    # 2-38 post-freeze note 1: the lid rule reads served_state on every view; a view without it is a named error
    Entry("solve.lid_view_has_no_state", ("view", "material_id", "why"),
          "뚜껑 규칙이 뷰 '{view}' ({material_id}) 에서 선언된 상(state)을 읽지 못한다 — {why}"),
    # 2-38: a two-piece conductive block whose crust piece reads a non-solid phase (silicate crust records: solid)
    Entry("solve.lid_upper_not_solid", ("layer_id", "state", "p", "t"),
          "전도 덮개 위 조각 '{layer_id}' 이(가) 고체가 아닌 상({state})을 읽는다 — {p} Pa · {t} K"),
    Entry("solve.layer_order", ("layer_id", "rule", "expected", "got_m", "got_r"),
          "층 '{layer_id}' 의 경계({rule})가 순서를 어긴다 — 기대 {expected}, 실제 m {got_m} · r {got_r}"),
    Entry("solve.closure_discontinuous", ("check", "F_root", "tol_F", "n_acc", "rtol", "bracket", "probes"),
          "닫힘 잔차가 근 x {x} 에서 연속이 아니다 ({check}) — F {F_root}, 허용 {tol_F}, 마지막 괄호 {bracket}, 탐침 {probes}",
          preamble="잔차가 끊긴 자리에 근이 걸려 답을 믿을 수 없다."),
    Entry("solve.tjump_refused", ("curve", "m", "why"),
          "쐐기 끝 곡선 '{curve}' 에서 T 점프를 할 수 없다 (m {m}) — {why} (reg-coexistence note 6)"),
    Entry("solve.tjump_not_cleared", ("curve", "m", "P", "T", "P_m", "band_pa", "g", "reason"),
          "T 점프 뒤 곡선 '{curve}' 를 새 쪽에서 풀지 못했다 ({reason}) — P {P}, P_m {P_m}, 띠 {band_pa} Pa, g {g}"),
    Entry("solve.tjump_in_conductive_T", ("curve", "m", "P", "T"),
          "전도층 온도가 쐐기 끝 곡선 '{curve}' 를 건넜다 (P {P}, T {T}) — 전도층의 잠열 처리는 등록되지 않았다 (note 6 1b)"),
    Entry("solve.read_refusal", ("material_id", "p", "t", "kind", "why", "read_retried", "curve_end_steps",
                                 "pinned_reads", "pinned_continued"),
          "물질 기록 '{material_id}' 의 매끄러운 읽기가 ({p} Pa, {t} K) 에서 답하지 않는다 — {kind}: {why} "
          "(read-view 등록 §4.4)"),
    Entry("solve.material_record", ("material_id", "p", "t", "refusal", "why"),
          "물질 기록 '{material_id}' 이(가) ({p} Pa, {t} K) 에서 답하지 않는다 — {refusal}: {why}"),
    Entry("solve.melting_not_in_phase2", ("material_id", "boundary", "p", "t"),
          "물질 기록 '{material_id}' 의 녹는 경계 {boundary} 에 닿았다 ({p} Pa, {t} K) — 위상 2 는 녹음을 건너지 않는다 (D-P3)"),
    Entry("solve.lid_unconverged", ("layer_id", "trail", "iters", "tol"),
          "전도층 '{layer_id}' 바닥 온도가 {iters} 번 안에 {tol} 로 닫히지 않았다 — 자취 {trail}"),
    # the automatic lithosphere (lid registration §2): the crust leaves no room for a lid above the core
    Entry("solve.crust_reaches_core", ("layer_id", "crust_depth_m", "limit_depth_m"),
          "지각 '{layer_id}' 이(가) 너무 깊다 — 암석권 바닥은 지각 깊이 {crust_depth_m} m 의 1.01 배보다 깊어야 하는데, 맨틀 질량의 "
          "1 % 를 남기는 깊이는 {limit_depth_m} m 다"),
    Entry("solve.basal_unconverged", ("layer_id", "trail", "iters", "tol"),
          "기저층 '{layer_id}' 의 반지름 고정점이 {iters} 번 안에 {tol} 로 닫히지 않았다 — 자취 {trail}"),
    Entry("solve.basal_not_attached", ("layer_id", "crossings", "n_crossings"),
          "기저층 '{layer_id}' 이(가) 아래 층에 붙지 않는다 — 건넘 {n_crossings} 번 {crossings}"),
    # phase-1 design note 17 §6: a value that is not a finite number (the residual F at a trial, or the integrated state)
    Entry("solve.non_finite", ("where_kind", "value"),
          "수가 아닌 값이 나왔다 ({where_kind}) — {value}"),
    # note 17 §6 (G1-R-07): an event's g undefined at a secant iterate (its curve absent there), not a cap tripping
    Entry("solve.event_undefined", ("event_name",),
          "경계 사건 '{event_name}' 의 함수가 착지 탐색 중 정의되지 않았다 (곡선이 그 자리에 없다)"),
    # s-read post-freeze note 3 §2.4 (r2 B1, directing): an accepted pass whose T_ad reads a trapping switch band
    # bulk water D2: a layer on its own adiabat starts at T_ad(P_floor; T_p), read off a reference column
    Entry("solve.reference_column", ("layer_id", "p_floor", "p", "t", "inner", "why"),
          "층 '{layer_id}' 의 시작 온도를 주는 기준 단열선이 바닥 압력 {p_floor} Pa 에 닿지 못했다 — {p} Pa · {t} K 에서 "
          "{inner} ({why})"),
    Entry("solve.start_below_upper", ("layer_id", "t_start", "t_upper", "p_floor"),
          "층 '{layer_id}' 의 시작 온도 {t_start} K 이(가) 바로 위층 바닥 온도 {t_upper} K 보다 낮다 (경계 압력 {p_floor} Pa) — "
          "안쪽이 더 뜨거워야 한다"),
    Entry("solve.frozen_band_trapped", ("layer_id", "material_id", "p", "t", "w", "dtdp_today", "dtdp_s", "departure_k",
                                        "limit_k"),
          "층 '{layer_id}' 의 받아들인 걸음이 물질 '{material_id}' 의 동결 전환 띠에서 갇힌다 ({p} Pa, {t} K, w {w}) — "
          "오늘 읽기 dT/dP {dtdp_today} 와 s 읽기 dT/dP {dtdp_s} 의 부호가 반대라 섞은 장이 띠 안에서 0 을 지나고, 어느 한 읽기만 썼을 "
          "때와 온도가 모두 {departure_k} K 벌어져 허용 {limit_k} K 를 넘는다",
          preamble="온도가 물리적인 단열선이 아닌 곳에 붙들려 답을 믿을 수 없다."),
)

#: Input refusals (A7: D-A7-1..5, D-A2-7). `where` names the file and key, e.g. «mars.yaml:inputs.mass_earth».
_INPUT = (
    Entry("input.unreadable", ("path", "error"), "파일 '{path}' 을(를) 읽지 못했다 — {error}"),
    Entry("input.empty", ("path",), "파일 '{path}' 이(가) 비어 있다"),
    Entry("input.not_mapping", ("path", "got_type"), "파일 '{path}' 의 최상위가 사전이 아니라 {got_type} 이다"),
    Entry("input.duplicate_key", ("key", "line"), "키 '{key}' 가 {line} 번째 줄에서 한 번 더 나온다"),
    Entry("input.zero_extent", ("layer_id", "kind", "value"),
          "층 '{layer_id}' 의 범위 {kind} = {value} 는 0 이다 — 없는 층은 목록에서 빼서 선언한다"),
    Entry("input.param_not_for_material", ("layer_id", "key", "material"),
          "층 '{layer_id}' 의 params 키 '{key}' 는 물질 '{material}' 에 쓰지 않는다"),
    Entry("input.extent_overdetermined", ("interface", "sources"),
          "경계 '{interface}' 를 정하는 선언이 둘 이상이다 — {sources}"),
    Entry("input.extent_order", ("layers", "values"),
          "선언된 범위가 바깥으로 갈수록 단조롭지 않다 — {layers}: {values}"),
    Entry("input.role_material_class", ("layer_id", "role", "material", "material_class"),
          "층 '{layer_id}' 의 역할 '{role}' 과 물질 '{material}'({material_class}) 이 맞지 않는다 — 외피 무리는 압력 바닥이 있는 "
          "물질만, 그런 물질은 외피 무리에만 (R-LAYERGEN-2)"),
    Entry("input.jump_at_lithosphere", ("boundary", "why"),
          "경계 '{boundary}' 의 온도 도약은 받지 않는다 — {why} (R-LITHO-7)"),
    Entry("input.unknown_key", ("key", "nearest"), "모르는 키 '{key}' — 가장 가까운 키 '{nearest}'"),
    # design note 10 (2-34): the surface of an ocean body
    Entry("input.surface_water_boils", ("p_s", "t_s", "p_sigma"),
          "선언한 표면 압력 {p_s} Pa 에서 물이 끓는다 — {t_s} K 의 끓는 압력은 {p_sigma} Pa (IAPWS-95); 증기는 다루지 않는다"),
    Entry("input.surface_no_liquid", ("t_s", "t_c"),
          "표면 {t_s} K 은 물의 임계 온도 {t_c} K 위라 액체 수면이 없다 — surface_pressure_pa 를 선언한다"),
    Entry("input.missing_key", ("key",), "필요한 키 '{key}' 가 없다"),
    Entry("input.null_value", ("key",), "키 '{key}' 의 값이 null 이다 — 없는 값은 키를 빼서 나타낸다"),
    Entry("input.not_number", ("key", "got"), "키 '{key}' 의 값 {got} 이(가) 수가 아니다"),
    Entry("input.not_boolean", ("key", "got"), "키 '{key}' 의 값 {got} 이(가) true/false 가 아니다"),
    Entry("input.not_text", ("key", "got"), "키 '{key}' 의 값 {got} 이(가) 글이 아니다"),
    Entry("input.not_in_vocabulary", ("key", "got", "allowed"), "키 '{key}' 의 값 {got} 이(가) 허용 목록 {allowed} 밖이다"),
    Entry("input.non_finite", ("key", "got"), "키 '{key}' 의 값 {got} 이(가) 유한한 수가 아니다"),
    Entry("input.out_of_domain", ("key", "value", "domain"), "키 '{key}' 의 값 {value} 이(가) 범위 {domain} 밖이다"),
    Entry("input.value_missing", ("key",), "키 '{key}' 의 블록에 value 가 없다 — 선언이 조용히 빠지지 않게 거절한다"),
    Entry("input.provenance_missing", ("key", "fields"), "키 '{key}' 의 출처 칸 {fields} 이(가) 비었다"),
    Entry("input.bad_grade", ("key", "grade", "allowed"), "키 '{key}' 의 등급 '{grade}' 이(가) 입력 등급 {allowed} 밖이다"),
    Entry("input.unit_mismatch", ("key", "got", "expected"), "키 '{key}' 의 단위 '{got}' 이(가) 스키마 단위 '{expected}' 와 다르다"),
    Entry("input.closure_count", ("count", "free"), "풀 미지수가 하나여야 하는데 {count} 개다 — {free}"),
    Entry("input.layer_order", ("pair", "rule"), "층 순서가 규칙을 어긴다 — {pair}: {rule}"),
    Entry("input.duplicate_layer_id", ("layer_id",), "층 id '{layer_id}' 가 두 번 나온다"),
    Entry("input.unknown_material", ("layer_id", "material"), "층 '{layer_id}' 의 물질 '{material}' 을(를) 물질 목록에서 찾지 못했다"),
    Entry("input.material_record_unavailable", ("layer_id", "material_id", "load_stop", "detail"),
          "층 '{layer_id}' 의 물질 기록 '{material_id}' 을(를) 쓸 수 없다 — {load_stop}: {detail} (옛 물질로 돌아가지 "
          "않는다, switch-over §1)"),
    Entry("input.material_read_unavailable", ("layer_id", "material_id", "reason", "detail"),
          "층 '{layer_id}' 의 물질 기록 '{material_id}' 이(가) 이름 붙인 매끄러운 읽기를 쓸 수 없다 — {reason}: {detail} "
          "(material.read_unavailable; 표로 돌아가지 않는다, read-view 등록 A7)"),
    Entry("input.material_registry", ("load_stop", "detail"),
          "물질 레지스트리가 열리지 않았다 — {load_stop}: {detail} (반쯤 열린 레지스트리로는 풀지 않는다, switch-over §1)"),
    Entry("input.declared_grade_not_wired", ("layer_id", "material_id"),
          "층 '{layer_id}' 의 물질 기록 '{material_id}' 에 사용자 선언 출처가 있다 — 등급 «declared» 전파가 아직 없다 "
          "(switch-over note 3)"),
    Entry("input.unknown_role", ("layer_id", "role"), "층 '{layer_id}' 의 역할 '{role}' 이(가) 역할 사전에 없다"),
    Entry("input.extent_invalid", ("layer_id", "why"), "층 '{layer_id}' 의 범위 선언이 맞지 않는다 — {why}"),
    Entry("input.mass_fraction_sum", ("total", "tol"), "질량 몫의 합 {total} 이(가) 1 에서 허용 {tol} 보다 멀다"),
    Entry("input.thickness_above_pattern", ("layer_id", "ref"),
          "층 '{layer_id}' 의 thickness_above('{ref}') 는 핵 바로 위 기저층 꼴에서만 받는다"),
    Entry("input.jump_boundary", ("boundary", "known"), "온도 점프의 경계 '{boundary}' 가 이 층 목록에 없다 — 있는 경계 {known}"),
    Entry("input.composition_window", ("layer_id", "component", "value", "window", "source"),
          "층 '{layer_id}' 의 조성 {component} = {value} 이(가) 물질 창 {window} 밖이다 — 출처 {source}"),
    Entry("input.composition_system", ("layer_id", "system", "known"),
          "층 '{layer_id}' 의 조성 체계 '{system}' 가 체계 목록에 없다 — 있는 것 {known}"),
    Entry("input.composition_component", ("layer_id", "system", "component", "known"),
          "층 '{layer_id}' 의 조성 성분 '{component}' 가 '{system}' 체계의 목록 밖이다 — 있는 것 {known}"),
    Entry("input.composition_missing", ("layer_id", "system", "missing"),
          "층 '{layer_id}' 의 '{system}' 조성에 꼭 있어야 할 성분 {missing} 가 없다"),
    Entry("input.composition_sum", ("layer_id", "system", "total", "target", "tolerance", "unit"),
          "층 '{layer_id}' 의 '{system}' 조성 합 {total} {unit} 이(가) {target} ± {tolerance} 밖이다"),
    Entry("input.composition_fraction", ("layer_id", "component", "value", "why"),
          "층 '{layer_id}' 의 조성 {component} = {value} 이(가) 맞지 않는다 — {why}"),
    Entry("input.source_kind", ("layer_id", "source_kind", "why"),
          "층 '{layer_id}' 조성의 출처 종류 '{source_kind}' 를 받을 수 없다 — {why}"),
    Entry("input.source_kind_not_built", ("layer_id", "source_kind"),
          "층 '{layer_id}' 조성의 출처 종류 '{source_kind}' 는 아직 만들지 않았다 (phase-2 note 1, (c))"),
    Entry("input.deviation", ("layer_id", "why"), "층 '{layer_id}' 조성의 편차 선언이 맞지 않는다 — {why}"),
    Entry("input.cross_field", ("rule", "detail"), "선언 사이가 맞지 않는다 — {rule}: {detail}"),
    Entry("input.duplicate_name", ("name", "paths"), "천체 이름 '{name}' 이(가) 여러 파일에 있다 — {paths}"),
    Entry("input.v1_unmapped", ("key", "detail"), "옛 꼴(v1) 키 '{key}' 에 층 목록 뜻이 없다 — {detail}"),
    Entry("input.silicate_route", ("path", "why"),
          "맨틀 경로 파일 '{path}' 을(를) 쓸 수 없다 — {why} (보드 M: 값은 legacy|records, 키는 있는 engine/bodies 파일)"),
    Entry("input.composition_undeclared", ("body_class", "looked_for"),
          "조성이 선언되지 않았다 — {looked_for} 가 없고, '{body_class}' 는 반지름으로 조성을 역산할 수 있는 무리가 아니다. 선언이 필요하다"),
    Entry("input.lid_source_not_built", ("source", "built"),
          "암석권 두께의 출처 '{source}' 는 아직 만들지 않았다 — 지금 있는 것 {built}"),
    Entry("input.class_out_of_scope", ("body_class", "why"), "'{body_class}' 는 이 내부구조 솔버 밖이다 — {why}"),
    Entry("input.no_table_for_composition", ("layer_id", "composition_key", "built_keys"),
          "층 '{layer_id}' 의 조성 지문 {composition_key} 에 맞는 광물 집합 표가 없다 — 지어진 표 {built_keys} "
          "(옛 물질로 돌아가지 않는다, 규산염 기록 등록 §4)",
          optional=("request",)),                   # layers S2 §2.3: the BuildRequest as data; the template is unchanged
    # layers S1 registration (1346ffc6) §3: the `bulk:` block's partition and expansion (S0's four plus three)
    Entry("input.bulk_fractions", ("total", "item", "value"),
          "bulk 블록의 몫이 맞지 않는다 — 합 {total}, 항목 {item}, 값 {value} (합은 1, 각 몫은 [0, 1])"),
    Entry("input.bulk_core_draw_short", ("element", "bulk", "core_draw", "core_mass"),
          "핵이 원소 '{element}' 를 {core_draw} 만큼 가져가야 하는데 덩어리에 {bulk} 뿐이다 (핵 질량 {core_mass}) — 자르지 않는다"),
    Entry("input.bulk_oxygen_short", ("o_needed", "o_remaining", "delta", "sigma_delta", "sigma_o_source"),
          "선언 O {o_remaining} 이(가) 맨틀 산화물에 필요한 O {o_needed} 보다 {delta} 모자라 3σ_Δ ({sigma_delta} 의 3배) 를 넘는다 "
          "(σ_O 출처: {sigma_o_source})"),
    Entry("input.bulk_oxygen_excess", ("o_needed", "o_remaining", "delta", "sigma_delta", "sigma_o_source"),
          "선언 O {o_remaining} 이(가) 맨틀 산화물에 필요한 O {o_needed} 보다 많아 차이 {delta} 가 3σ_Δ ({sigma_delta} 의 3배) 를 "
          "넘는다 — 핵으로 몰래 넣지 않는다 (σ_O 출처: {sigma_o_source})"),
    Entry("input.bulk_core_light", ("material", "components", "total"),
          "{material} 의 가벼운 원소 {components} (합 {total}) 가 맞지 않는다 — 각각 0 이상, 합은 1 미만이어야 Fe 가 남는다"),
    # Mars to the record, follow-up 1 F1 (registration 1733ccad, note 1): core_light that is neither absent/None nor a mapping
    Entry("input.bulk_core_light_shape", ("key", "got"),
          "'{key}' 는 원소 → 질량 몫 사전이어야 한다 (없음·빈 값은 가벼운 원소 없음) — {got} 이(가) 왔다; 꼴에서 값을 짐작하지 않는다"),
    # core_light refuse (registration 71a1e719, owner 12-12 «전부 권고» (나)): core_light declared on a non-alloy core
    Entry("input.bulk_core_light_not_alloy", ("material", "key"),
          "핵 물질 '{material}' 은(는) 가벼운 원소를 받지 않는다 — core_light 는 합금 기록 핵에만"),
    Entry("input.bulk_water_needs_temperatures", ("key", "h2o"),
          "bulk 의 H2O {h2o} 는 맨 위 바다 층이 된다 — 바다 꼭대기와 맨틀의 온도를 정하려면 '{key}' 가 있어야 한다"),
    # S1 division audit (68 B1 on 9c4ea96b; directing 11-07): the core draw leaves no CFMASNa cation for a mantle
    Entry("input.bulk_no_mantle", ("core_mass", "mantle_mass", "missing"),
          "핵이 가져간 뒤 맨틀에 CFMASNa 산화물이 하나도 남지 않는다 (핵 질량 {core_mass}, 남은 맨틀 질량 {mantle_mass}, 없는 것 "
          "{missing}) — 규산염 맨틀을 만들 수 없어 0 으로 나누지 않고 거절한다"),
    Entry("input.bulk_needs_silicate_records", ("layer_id",),
          "층 '{layer_id}' 는 bulk 에서 나온 규산염 조성이라 silicate_records 스위치가 켜져 있어야 한다 — 꺼진 채로는 옛 경로로 "
          "가지 않는다 (설계 §3)"),
)

#: Chain-node refusals (rewrite/nodes/node-contract.frozen.md §2, prereg-t-eq-stellar.frozen.md §1). Their own group,
#: kept apart from _SOLVE / _INPUT so other additions do not interleave (c8, 2026-10-14). `where` names the node run.
_NODE = (
    Entry("node.out_of_domain", ("input", "value", "bound", "bound_kind"),
          "입력 '{input}' 값 {value} 이(가) 노드의 적용 범위 밖이다 — {bound_kind} {bound}"),
    Entry("node.input_missing", ("input", "from"), "입력 '{input}' 이(가) 없다 — '{from}' 이(가) 값을 내지 않았다"),
    Entry("node.source_not_cached", ("bibcode", "why", "outputs"),
          "출력 {outputs} 이(가) 캐시에 없는 논문 {bibcode} 에 기댄다 — {why}"),
    Entry("node.undeclared_read", ("key",), "노드가 명세에 없는 입력 '{key}' 을(를) 읽었다"),
    Entry("node.record_not_measured", ("file", "key", "method"),
          "기록 {file}:{key} 의 방법 '{method}' 은(는) 관측이 아니다 — 측정값으로 읽지 않는다"),
    Entry("node.fiction_in_measured_db", ("file", "key"),
          "가상 천체의 기록 {file}:{key} 이(가) 측정 DB 에 있다 — 읽지 않는다 (가상 값은 오너 값 경로로만)"),
)

#: Old-chain core-shoot fold ids (core-tc-fold-registration.frozen.md §2 items 3, 4, 10; C4). The old chain raises them
#: as the head of its refusal text (engine/interior.FOLD_*); their own group, after _NODE. A solver-level closure that
#: calls the old chain sees them as its refusal.
_CORE = (
    Entry("core_fold_off_domain", ("t_pot", "why", "seed_bracket", "walk"),
          "핵 사격 접힘 이어 걷기가 T_pot {t_pot} K 에서 선언 영역을 벗어나 상태를 못 냈다 — {why} (씨앗 괄호 {seed_bracket}, 걸음 {walk})"),
    Entry("core_fold_states", ("t_pot", "states", "sweep", "why"),
          "핵 사격 접힘의 상태가 둘 이상이고 F12 훑기가 못 골랐다 — T_pot {t_pot} K, 상태 {states}: {why} (훑기 {sweep})"),
)

#: NoAnswer evidence sets (D-A3-2). `unconverged`: b9's set; GridExceeded maps to MAX_STEPS_SOLVE (r2 N3).
#: NODE_ITERATE_PASSES: `iterate.max_passes` of a chain node on a cycle (node-contract.frozen.md §3). Appended at the end.
NO_ANSWER_BUDGETS = ("CLOSE_ITERS", "MAX_STEPS_SOLVE", "WALL_SHOTS", "MAX_SPLITS", "NODE_ITERATE_PASSES")
_NO_ANSWER = (
    Entry("unconverged", ("budget_name", "budget_value", "last_residual"),
          "예산 {budget_name} = {budget_value} 안에 닫히지 않았다 — 마지막 잔차 {last_residual} (값 아님)",
          optional=("x", "pass_kind", "state", "scan", "m_at", "first_attempt", "scan_sides", "last_refusal")),
    Entry("span_too_long", ("t_lo", "t_hi", "width", "bound"),
          "[{t_lo}, {t_hi}] 폭 {width} 이(가) 잇기 한도 {bound} 보다 길어 빈 칸으로 둔다"),
    Entry("core_fold_budget", ("t_pot", "budget_value", "states_so_far", "walk"),
          "핵 사격 접힘 이어 걷기가 예산 {budget_value} 시도 안에 영역을 다 걷지 못했다 — T_pot {t_pot} K, 그때까지 상태 {states_so_far} (걸음 {walk})"),
)


def _index(entries: tuple) -> MappingProxyType:
    out = {}
    for e in entries:
        if e.id in out:
            raise ValueError(f"refusal id {e.id!r} registered twice")
        out[e.id] = e
    return MappingProxyType(out)


#: Phase-1 note 13 §3: refusals that a pass always reaches carry `state` (the last accepted node), required. Kinds
#: that may also fire before any pass (layer_order) keep it optional; a pass-time one fills it.
STATE_REQUIRED = ("solve.material_domain", "solve.material_record", "solve.read_refusal", "solve.tjump_refused",
                  "solve.tjump_not_cleared", "solve.tjump_in_conductive_T", "solve.melting_not_in_phase2",
                  "solve.coexist_crossed", "solve.coexist_reentered", "solve.coexist_unfinished",
                  "solve.event_chatter", "solve.unlocated_discontinuity", "solve.lid_unconverged",
                  "solve.seam_side_undefined", "solve.seam_side_unreached",
                  "solve.basal_unconverged", "solve.closure_discontinuous")


def _solve_entry(e):
    req = e.id in STATE_REQUIRED
    return Entry(e.id, SOLVE_COMMON + e.fields + (("state",) if req else ()), e.template,
                 tuple(f for f in SOLVE_OPTIONAL if not (req and f == "state")) + e.optional, e.preamble, solve=True)


REGISTRY = _index(tuple(_solve_entry(e) for e in _SOLVE) + _INPUT + _NODE + _CORE)
NO_ANSWER_REGISTRY = _index(_NO_ANSWER)
if tuple(NO_ANSWER_REGISTRY) != NO_ANSWER_REASONS:      # not an assert: it must hold under python -O too
    raise ImportError("NoAnswer registry and NO_ANSWER_REASONS disagree")


def _check_fields(e: Entry, evidence: dict) -> None:
    missing = [f for f in e.fields if f not in evidence]
    extra = [f for f in evidence if f not in e.fields and f not in e.optional]
    if missing or extra:
        raise ValueError(f"{e.id}: evidence fields missing {missing}, undeclared {extra}")


def sides_text(s: dict) -> str:
    """2-51: what a scan without a root says about the radius (2-72: or about the density factor). Each advice points only where the verdicts leave room for an
    answer: below a radius that is too large, above one that is too small."""
    if s.get("one_refusal"):
        return f"(훑은 반지름이 전부 같은 이유 {s['one_refusal']} 로 거절됨: 반지름 범위를 바꿔도 풀리지 않을 수 있다)"
    for key, end, way, side in (("k_too_small_to", "위 끝", "낮음", "높아야"), ("k_too_large_from", "아래 끝", "높음", "낮아야")):     # 2-72
        if key in s:
            return (f"(밀도 배율의 {end} {s[key]:.6g} 에서도 맨틀 밀도가 너무 {way}: 답이 있다면 맨틀 밀도가 물질 값의 {s[key]:.6g} 배보다 {side} 하는데, "
                    f"허용 범위 밖이다. 선언한 반지름·온도·조성이 서로 맞지 않는다는 뜻일 수 있다. 온도나 조성을 바꾸거나, 조성을 고정하고 반지름을 풀어 볼 수 있다)")
    if "too_large_from" in s:
        return (f"(훑은 가장 작은 반지름 {s['too_large_from'] / 1e3:.1f} km 도 너무 큼[{s['end_refusal']}]: 답이 있다면 그보다 작은 "
                f"반지름에 있다. 닫힘 범위의 아래 끝을 낮춰 다시 풀어 볼 수 있다)")
    if "too_small_to" in s:
        return (f"(훑은 가장 큰 반지름 {s['too_small_to'] / 1e3:.1f} km 도 너무 작음[{s['end_refusal']}]: 답이 있다면 그보다 큰 "
                f"반지름에 있다. 닫힘 범위의 위 끝을 높여 다시 풀어 볼 수 있다)")
    if "too_small_below" in s:
        a, b = s["too_small_below"] / 1e3, s["next"] / 1e3
        return (f"(반지름 {a:.1f} km 까지는 너무 작음[{s['low_refusal']}]: 답이 있다면 그보다 큰 반지름에 있다. 그다음으로 시험한 "
                f"{b:.1f} km 는 거절됐으나[{s['next_refusal']}] 방향을 알 수 없고, 그 사이는 시험하지 않았다. 답은 닫힘 범위의 "
                f"위 끝보다 위에 있을 수도 있다. 위 끝을 높이거나, 아래 끝이 {a:.1f} km 보다 낮으면 그 값으로 올려 다시 풀어 볼 수 있다)")
    known = s["lo_side"] == "low"
    seen = f"그 사이를 {s['shots']} 번 더 시험했으나 근이 없다" if s["shots"] else "그 사이는 시험하지 않았다"
    todo = "닫힘 범위를 이 사이로 좁혀" if known else f"답이 있다면 {s['hi'] / 1e3:.1f} km 보다 작은 반지름에 있다. 닫힘 범위의 위 끝을 그 아래로 낮춰"
    return (f"(반지름 {s['lo'] / 1e3:.1f} km 는 {'너무 작음' if known else '방향을 알 수 없음'}[{s['lo_refusal']}], {s['hi'] / 1e3:.1f} km 는 "
            f"너무 큼[{s['hi_refusal']}]: {seen}. {todo} 다시 풀어 볼 수 있다)")


def render(e: Entry, where: str, evidence: dict) -> str:
    body = e.template.format(where=where, **evidence)
    return f"{e.preamble} {body}" if e.preamble else body


def _check_vocab(e: Entry, ev: dict) -> None:
    if "pass_kind" in ev and ev["pass_kind"] not in PASS_KINDS:
        raise ValueError(f"{e.id}: pass_kind {ev['pass_kind']!r} not in {PASS_KINDS}")
    if e.solve and ev["closure_kind"] not in CLOSURE_KINDS:
        raise ValueError(f"{e.id}: closure_kind {ev['closure_kind']!r} not in {CLOSURE_KINDS}")
    if e.id == "solve.event_chatter" and ev["cap_name"] not in EVENT_CAPS:
        raise ValueError(f"{e.id}: cap_name {ev['cap_name']!r} not in {EVENT_CAPS}")
    if e.id == "unconverged" and ev["budget_name"] not in NO_ANSWER_BUDGETS:
        raise ValueError(f"unconverged: budget_name {ev['budget_name']!r} not in {NO_ANSWER_BUDGETS}")
    for w in ev.get("walls") or ():
        if not isinstance(w, dict) or set(w) != set(WALL_FIELDS):
            raise ValueError(f"{e.id}: a wall is {{{', '.join(WALL_FIELDS)}}}, got {w!r}")
        if w["outcome_kind"] not in ("refusal", "no_answer") or not isinstance(w["located"], bool):
            raise ValueError(f"{e.id}: bad wall {w!r}")


def make(id: str, where: str, at: Where | None = None, **evidence) -> Refusal:
    """A `Refusal` of a registered id. Unknown ids, missing or undeclared fields and out-of-vocabulary values raise
    (a bug, not a refusal)."""
    e = REGISTRY.get(id)
    if e is None:
        raise ValueError(f"unregistered refusal id {id!r}")
    _check_fields(e, evidence)
    _check_vocab(e, evidence)
    return Refusal(id=id, where=where, evidence=evidence, text=render(e, where, evidence), at=at)


def no_answer(reason: str, where: str, at: Where | None = None, **evidence) -> NoAnswer:
    """A `NoAnswer` of a registered reason, with the same checks as `make`."""
    e = NO_ANSWER_REGISTRY.get(reason)
    if e is None:
        raise ValueError(f"unregistered no-answer reason {reason!r}")
    _check_fields(e, evidence)
    _check_vocab(e, evidence)
    return NoAnswer(reason=reason, where=where, evidence=evidence, text=render(e, where, evidence), at=at)
