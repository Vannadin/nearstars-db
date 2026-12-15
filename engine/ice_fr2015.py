# 얼음 VII·VII*·X 의 French & Redmer 2015 자유에너지 — 인쇄된 퍼텐셜을 그대로 평가한다 (브리프 190)
"""French & Redmer, *Phys. Rev. B* **91**, 014308 (2015) ([`2015PhRvB..91a4308F`], 보유).

논문이 인쇄하는 것은 **성질이 아니라 퍼텐셜**이다 — 식 (6) 의 자유에너지 f(ρ, T) 와 그 세 항,
식 (9) 전자 바닥상태 · 식 (11) 열항 · 식 (15) 핵 바닥상태. c_V·α·γ 는 그 미분이고, 그래서 이
모듈의 등급 라벨은 «printed potential, our derivative» 다.

⚠ **저자가 권하는 것은 식 (9) 의 HSE 매개변수화다** (§VI): *"For standard applications we recommend
using the electronic ground-state parametrization derived with the HSE XC functional"*. ⚠ **범위를
좁혀 읽는다**: XC 변종이 있는 것은 **Table I (식 (9), u_e) 뿐**이고 Table II (식 (11)·(13)) 와
Table III (식 (15)) 에는 변종이 없다 — 그래서 라벨은 «HSE parametrization of Eq. (9)» 이지
«the HSE column» 이 아니다. ⚠ 논문은 «second row in Table I» 이라고 적지만 Table I 에서 행은
a0…a5 이고 XC 는 **열**이다 — 그래서 위치가 아니라 **이름(HSE)** 으로 고른다.

⚠ **적합의 창은 상 안정 영역이 아니라 MD 격자다** (브리프 190 Amendment 1): p3 이 인쇄하는 것은
«densities were varied between 1.6 and 4.25 g/cm³, and the temperatures were chosen from 295 up to
2000 K» 이고, p1 의 «valid in the entire stability region» 은 **상**이 어디 있는가지 적합이 어디를
덮는가가 아니다. 그 둘은 p1 에서 한 문장으로 «and» 로 이어져 있어서, 한 쪽을 인용하면 다른 쪽이
딸려 온다 — 인용 전에 문장을 쪼갠다.

단위: ρ [g/cm³] · T [K] · f [kJ/g] (= MJ/kg) · p = ρ²(∂f/∂ρ)_T [GPa].
"""
from __future__ import annotations

import math
import rootfind as rf                     # NaN is never a sign (pc/ea-f13b/nanbisect/plan.md)

import convergence

#: Table I 의 **HSE** 매개변수화 (저자 권고, 식 (9) 한정). ue [kJ/g], ρ [g/cm³].
UE_HSE = (-16.8923, -85.0197, 8.33865, -0.150425, 59.9442, 38.2224)
#: Table I 의 다른 열들 — 권고가 아니지만 «다섯 중 하나를 골랐다» 를 보이기 위해 든다.
UE_COLUMNS = {
    "PBE": (78.0913, -172.712, 18.095, -0.717051, 130.541, 67.2915),
    "HSE": UE_HSE,
    "vdW-optB86b": (84.7263, -175.063, 18.6251, -0.757606, 131.406, 66.7509),
    "AM05": (137.924, -217.067, 22.4402, -0.943835, 166.409, 82.6152),
    "LDA": (134.099, -240.338, 25.5167, -1.13834, 182.303, 88.3112),
}

#: Table III — 식 (15) 의 핵 바닥상태 계수.
UN_B = (2.08, 0.272, 0.096, 0.788, 2.54e-5)

#: Table II — 식 (11)·(13) 의 α_ik 와 γ_jk. 키는 (i 또는 j, k), k0 = 3.
ALPHA = {(0, -4): 6.869192e-3, (0, -3): -3.919234e-3, (0, -2): 6.790631e-5}
GAMMA = {(0, -4): -2.604037e-2, (0, -3): 2.104060e-2, (0, -2): -1.515928e-3,
         (1, -4): 6.721305e-2, (1, -3): -1.158057e-1, (1, -2): 5.234025e-2,
         (2, -4): -1.178112e-1, (2, -3): 1.754266e-1, (2, -2): -6.213482e-2,
         (3, -4): 1.206828e-1, (3, -3): -1.910820e-1, (3, -2): 7.712887e-2}

T_D, T_E, A_D, A_E, K0 = 700.0, 1000.0, 2.0, 2.0, 3.0   # 식 (14) 와 그 아래 문단

REF = ("French & Redmer 2015 Phys. Rev. B 91, 014308 (2015PhRvB..91a4308F), "
       "eqs (6)(9)(11)(15) with Tables I (HSE column) · II · III")

#: 적합 격자 — p3 이 인쇄한 그대로. 창의 근거는 이것이고 상 안정 영역이 아니다.
FIT_RHO_MIN, FIT_RHO_MAX = 1.6, 4.25          # g/cm³
#: 역산이 실제로 훑는 상한 — **적합 격자 위쪽으로 넓힌 끝** (M2 = (a), 브리프 190 C).
#: ⚠ **수의 이유는 퍼텐셜과 엔진의 선언에서 온다, 둥글어서가 아니다**: `eos.ICE_X_P_MAX` 가
#:   1000 GPa 에서 이름 대며 거절하므로 괄호는 **딱 거기까지** 닿으면 된다. 그 압력에 해당하는
#:   밀도는 295 K 에서 5.7088, 2000 K 에서 5.6899 g/cm³ 라(실측), 둘을 다 덮는 **5.75** 로 둔다.
#: ⚠ **아래로는 안 넓힌다**: P(ρ) 가 2000 K 에서 ρ ≈ 1.2 g/cm³ 아래로 **단조가 아니다**(실측:
#:   0.50 → 18.54 GPa, 0.80 → 14.33, 1.00 → 14.19). 단조가 깨진 구간에서는 이분도 세컨트도 뿌리를
#:   보장 못 하므로, 아래 끝은 격자 바닥에 그대로 둔다.
EXTRAP_RHO_MAX = 5.75                         # g/cm³
FIT_T_MIN, FIT_T_MAX = 295.0, 2000.0          # K


#: 가우스-르장드르 32점의 마디와 무게 — **한 번만 만든다**.
#: ⚠ 첫 판은 이것을 `_debye` 안에서 매 호출 다시 풀었다(마디마다 뉴턴 60회). 값은 같지만
#:   한 호출이 0.3 ms 였고, 적분기가 걸음마다 묻는 자리에서 그것이 천왕성 한 판을 분 단위로
#:   밀어 올렸다 (지휘석 실측: 기준선 2:22 대 9 분 넘김). 마디는 z 에 무관하므로 캐시가 맞다.
_GL_NODES: list[tuple[float, float]] = []


def _gl_nodes(n: int = 32) -> list[tuple[float, float]]:
    """[-1, 1] 의 가우스-르장드르 마디·무게. 첫 호출에서 만들고 이후는 그대로 쓴다."""
    global _GL_NODES
    if _GL_NODES:
        return _GL_NODES
    out = []
    for k in range(n):
        x = math.cos(math.pi * (k + 0.75) / (n + 0.5))
        for _ in range(60):
            p0, p1 = 1.0, 0.0
            for j in range(n):
                p0, p1 = ((2 * j + 1) * x * p0 - j * p1) / (j + 1), p0
            dp = n * (x * p0 - p1) / (x * x - 1.0)
            dx = -p0 / dp
            x += dx
            if abs(dx) < 1e-15:
                break
        out.append((x, 2.0 / ((1.0 - x * x) * dp * dp)))
    _GL_NODES = out
    return out


def _debye(z: float) -> float:
    """식 (12) 의 D(z) = 3/z³ ∫₀^z x³/(eˣ−1) dx — 가우스-르장드르 32점.

    ⚠ 적분을 급수로 바꾸지 않는다: 논문이 적분으로 인쇄했고, 32점은 z ≤ 30 에서
    상대오차 1e-12 아래다 (모듈 시험이 그 수를 낸다)."""
    if z <= 0.0:
        return 1.0
    total = 0.0
    for x, w in _gl_nodes():
        t = 0.5 * z * (x + 1.0)
        total += 0.5 * z * w * (t ** 3 / math.expm1(t) if t > 0 else 0.0)
    return 3.0 * total / z ** 3


def u_electronic(rho: float, column: str = "HSE") -> float:
    """식 (9) — 전자 바닥상태 에너지 [kJ/g].

    ⚠ **적재된 계수가 그 이름의 것인지 파싱 시점에 묻는다** (187 의 상압 K_T 가드와 같은 모양):
    Table I 에서 `a0` 는 **HSE 에서만 음수**이고 PBE·vdW-optB86b·AM05·LDA 에서는 양수다. 이름과
    수가 어긋나면 여기서 멈춘다 — 열을 잘못 실은 채 다섯 자리로 «일치» 하는 것이 이 항목에서
    가장 조용한 실패다."""
    a0, a1, a2, a3, a4, a5 = UE_COLUMNS[column]
    if (column == "HSE") != (a0 < 0.0):
        raise ValueError(f"Table I 의 {column} 계수가 이름과 맞지 않는다 — a0={a0!r} "
                         f"(HSE 만 음수, 나머지 넷은 양수)")
    ln = math.log(rho)
    return a0 + a1 * rho + a2 * rho ** 2 + a3 * rho ** 3 + a4 * ln + a5 * ln ** 2


def u_nuclear(rho: float) -> float:
    """식 (15) — 핵 바닥상태 에너지 [kJ/g]."""
    b0, b1, b2, b3, b4 = UN_B
    return b0 + b1 * rho + b2 * rho ** 2 + b3 * math.exp(-b4 * rho ** 10)


def f_thermal(rho: float, t: float) -> float:
    """식 (11) — 자유에너지의 열항 [kJ/g]."""
    out = 0.0
    for (i, k), a in ALPHA.items():
        ti = T_D * A_D ** i
        out += a * t * (3.0 * math.log(-math.expm1(-ti / t)) - _debye(ti / t)) * rho ** (k / K0)
    for (j, k), g in GAMMA.items():
        tj = T_E * A_E ** j
        out += g * t * math.log(-math.expm1(-tj / t)) * rho ** (k / K0)
    return out


def free_energy(rho: float, t: float, column: str = "HSE") -> float:
    """식 (6) — f(ρ, T) = u_e(ρ) + u_n(ρ) + f_t(ρ, T) [kJ/g].

    ⚠ §VI 이 권하는 **조립 방식** 그대로다: *"Expression (6) is composed of three individual
    terms, which are separately described by Eqs. (9), (11), and (15)"*."""
    return u_electronic(rho, column) + u_nuclear(rho) + f_thermal(rho, t)


# ── 미분으로 나오는 양들 ─────────────────────────────────────────────────────
#
# ⚠ **논문은 성질을 인쇄하지 않는다 — 퍼텐셜을 인쇄한다.** 그래서 아래는 전부 식 (6) 의 미분이고,
#   등급 라벨이 «printed potential, our derivative» 인 이유가 이것이다.
# ⚠ **P · K_T · (∂P/∂T)_ρ · c_V 는 해석 미분이다 (2-25).** 예전 중앙차분은 반올림 위에 앉아 ρ 끝자리
#   ±3 ulp 에 1e-3–2e-2 씩 흔들렸다. D′(z) = 3/(eᶻ−1) − 3D/z 라 새 적분은 생기지 않는다. 산술은
#   solver/material_view.FrenchRedmer2015.derivs 와 같은 순서라 P3b 의 비트 동일이 그대로 선다.
#   entropy 만 중앙차분으로 남는다(2-25 등록 밖, 소비자 시험 대상 아님).

_DT = 1e-3          # K. T 방향 차분 폭 — f 는 T 에 매끄럽다
_DRHO = 1e-6        # g/cm³


def entropy(rho: float, t: float, column: str = "HSE") -> float:
    """s = −(∂f/∂T)_ρ [kJ/(g·K)]."""
    h = _DT * max(1.0, t * 1e-3)
    return -(free_energy(rho, t + h, column) - free_energy(rho, t - h, column)) / (2.0 * h)


def _thermal_terms(rho: float, t: float) -> list:
    """열항과 그 T 미분의 ρ 미분들, 해석적 (2-25). 디바이 항 A = T(3L − D), A′ = 3L − 4D,
    A″ = (9z/(eᶻ−1) − 12D)/T; 아인슈타인 항 B = T·L, B′ = L − z/(eᶻ−1), B″ = −z²eᶻ/(T(eᶻ−1)²);
    z = θ/T, L = ln(1 − e⁻ᶻ). → 행 (f_t, ∂f_t/∂T, ∂²f_t/∂T²), 열 (ρ⁰, ∂ρ, ∂ρ²)."""
    out = [[0.0, 0.0, 0.0] for _ in range(3)]

    def add(cs, e):
        r0, r1, r2 = rho ** e, e * rho ** (e - 1.0), e * (e - 1.0) * rho ** (e - 2.0)
        for row, c in zip(out, cs):
            row[0] += c * r0
            row[1] += c * r1
            row[2] += c * r2
    for (i, k), a in ALPHA.items():
        z = T_D * A_D ** i / t
        em1, lg, d = math.expm1(z), math.log(-math.expm1(-z)), _debye(z)
        add((a * t * (3.0 * lg - d), a * (3.0 * lg - 4.0 * d), a * (9.0 * z / em1 - 12.0 * d) / t), k / K0)
    for (j, k), gm in GAMMA.items():
        z = T_E * A_E ** j / t
        em1, lg = math.expm1(z), math.log(-math.expm1(-z))
        add((gm * t * lg, gm * (lg - z / em1), -gm * z * z * (em1 + 1.0) / (t * em1 * em1)), k / K0)
    return out


def _d_rho(rho: float, column: str = "HSE") -> tuple:
    """u_e + u_n 의 (u′, u″), 해석적 (2-25). u_electronic 과 같은 열 가드를 든다 — 미분 경로가 그 가드를 비켜 가지 않게."""
    a0, a1, a2, a3, a4, a5 = UE_COLUMNS[column]
    if (column == "HSE") != (a0 < 0.0):
        raise ValueError(f"Table I 의 {column} 계수가 이름과 맞지 않는다 — a0={a0!r} "
                         f"(HSE 만 음수, 나머지 넷은 양수)")
    ln = math.log(rho)
    d1 = a1 + 2.0 * a2 * rho + 3.0 * a3 * rho ** 2 + (a4 + 2.0 * a5 * ln) / rho
    d2 = 2.0 * a2 + 6.0 * a3 * rho + (2.0 * a5 - a4 - 2.0 * a5 * ln) / rho ** 2
    b0, b1, b2, b3, b4 = UN_B
    ex = math.exp(-b4 * rho ** 10)
    d1 += b1 + 2.0 * b2 * rho - 10.0 * b3 * b4 * rho ** 9 * ex
    d2 += 2.0 * b2 - 10.0 * b3 * b4 * (9.0 * rho ** 8 - 10.0 * b4 * rho ** 18) * ex
    return d1, d2


def derivs(rho: float, t: float, column: str = "HSE") -> tuple:
    """(P [GPa], ∂P/∂ρ|_T, ∂P/∂T|_ρ [GPa/K], c_V [kJ/(g·K)]) — 전부 해석적 (2-25)."""
    u1, u2 = _d_rho(rho, column)
    (_f0, f1, f2), (_t0, ft1, _t2), (ftt, _x, _y) = _thermal_terms(rho, t)
    fr, frr = u1 + f1, u2 + f2
    return rho * rho * fr, 2.0 * rho * fr + rho * rho * frr, rho * rho * ft1, -t * ftt


def c_v(rho: float, t: float, column: str = "HSE") -> float:
    """c_V = −T(∂²f/∂T²)_ρ [kJ/(g·K)] — 식 (16) 의 정의, 해석 미분 (2-25)."""
    return derivs(rho, t, column)[3]


def pressure(rho: float, t: float, column: str = "HSE") -> float:
    """p = ρ²(∂f/∂ρ)_T [GPa] — §V 가 실험과 대는 그 양이다. 해석 미분 (2-25)."""
    return derivs(rho, t, column)[0]


def dp_dt(rho: float, t: float, column: str = "HSE") -> float:
    """(∂P/∂T)_ρ [GPa/K], 해석 미분 (2-25)."""
    return derivs(rho, t, column)[2]


def k_t(rho: float, t: float, column: str = "HSE") -> float:
    """K_T = ρ(∂P/∂ρ)_T [GPa], 해석 미분 (2-25)."""
    return rho * derivs(rho, t, column)[1]


def gruneisen(rho: float, t: float, column: str = "HSE") -> float:
    """γ = (∂P/∂T)_ρ / (ρ c_V) — 새 상수가 아니라 이 파일이 든 항등식이다.

    ⚠ **단위 환산이 딱 떨어진다**: (∂P/∂T) [GPa/K] = 10⁹ Pa/K 이고 ρ c_V 는
    (g/cm³ = 10³ kg/m³) × (kJ/(g·K) = 10⁶ J/(kg·K)) = 10⁹ J/(m³·K) 라, 두 10⁹ 이 상쇄된다 —
    곱할 상수가 없다. 첫 판은 여기에 1e3 을 곱해 γ ≈ 560 을 냈고, 얼음의 γ 는 1 언저리다."""
    return gruneisen_from(rho, c_v(rho, t, column), dp_dt(rho, t, column))


def gruneisen_from(rho: float, cv: float, dpdt: float) -> float:
    """이미 가진 c_V 와 (∂P/∂T)_V 로 γ 를 만든다 — 같은 항등식, 재계산 없음 (브리프 190 B (b)).

    ⚠ 예전에는 `gruneisen` 이 c_V 와 (∂P/∂T)_V 를 **다시** 계산했다: 호출자가 방금 같은 (ρ, T)
    에서 둘 다 구했는데도 `free_energy` 를 일곱 번 더 불렀다. 산수는 한 글자도 안 바뀐다."""
    return 0.0 if cv <= 0.0 else dpdt / (rho * cv)


#: (열, P, T) → 결과. 적분기가 같은 자리를 여러 번 묻는다 (K_S 와 γ, 그리고 걸음의 반 칸 차분).
#: ⚠ **순수 메모 캐시다** — 키가 입력뿐이라 따뜻한 출발 전역과 달리 추가 호출이 다음 답을 흔들지
#:   않는다 (브리프 189 Amendment 2 가 그 둘을 갈라 둔 자리).
_CACHE: dict[tuple[str, float, float], dict] = {}
_CACHE_MAX = 4096


def thermal_at(p_pa: float, t: float, column: str = "HSE") -> dict:
    """(P, T) → (∂P/∂T)_V · c_V · γ · K_T · ρ — `eos.ThermalSet` 이 읽는 모양.

    ⚠ 논문의 좌표는 (ρ, T) 다. (P, T) 로 물으면 **밀도를 먼저 뒤집어야** 하고, 그 뒤집기는
    같은 퍼텐셜을 쓴다. ⚠ **밖에서는 거절하지 않는다 — C82**: 요청 압력이 ρ 괄호 [1.6, 4.25] 가 그 온도에서 덮는 구간 밖이면 역산이 ρ_min 또는 ρ_max 로 **포화하고 그대로 돌려준다**. 유일한 흔적은 `bracket_invalid` 목록이다. 이 독스트링은 2026-09-12 까지 «거절한다» 고 적혀 있었고, 거절은 지어진 적이 없다."""
    # ⚠ **격자 이탈은 «질의» 로 센다 — 메모 **위**에서** (브리프 190 C). 카운터가 캐시 아래 있으면
    #   미스만 보이고, 앞선(버려진) 시도가 채운 캐시에 맞는 순간 이긴 시도의 요청이 **안 보인다**.
    #   그러면 답이 격자를 벗어났는데 델타가 0 으로 읽힌다. T 는 매 질의마다 상수 비교이고, ρ 는
    #   역산이 이미 아는 사실이라 **메모 값에 실어** 두고 적중에도 센다.
    if t < FIT_T_MIN:
        STATS["below_t_min"] += 1
    key = (column, p_pa, t)
    hit = _CACHE.get(key)
    if hit is not None:
        if hit["outside_rho_grid"]:
            STATS["extrapolated_rho"] += 1
        return hit
    rho = density_at(p_pa / 1e9, t, column)
    cv = c_v(rho, t, column)
    dpdt = dp_dt(rho, t, column)
    out = {"dpdt_v": dpdt * 1e9,
            "c_v": cv * 1e6,
            "gruneisen": gruneisen_from(rho, cv, dpdt),
            "k_t": k_t(rho, t, column) * 1e9,
            "density": rho * 1e3,
            # ⚠ 이 비트는 **메모와 함께 산다** — 적중에서도 세려면 값에 붙어 있어야 한다 (190 C).
            "outside_rho_grid": rho > FIT_RHO_MAX}
    if out["outside_rho_grid"]:
        STATS["extrapolated_rho"] += 1
    if len(_CACHE) < _CACHE_MAX:
        _CACHE[key] = out
    return out


#: 세컨트의 정지 기준 — ρ 에 대한 **상대** 폭이다 (197 §3 (5)). 이 값에서 실제로 잰 수는
#: 인버전당 `free_energy` **약 24 회**(반복 8.868 × 2 + 진입 가드 4)이고, 앵커가 요청한 8 009
#: 상태에서 밀도가 움직인 최악이 **1.382e-9** 다 (격자 안 1.018e-9).
#: ⚠ 예전 초안의 **28.5 회 · 9.77e-10** 은 **표본 격자**에서 나온 수이고 여기에 대체된다 — 그
#:   표본은 엔진이 실제로 요청하는 상태를 담지 못했다.
DENSITY_TOL = 1e-10

#: 세기만 하는 칸. ⚠ **평가 경로는 이것을 읽지 않는다** — 값을 만드는 식 어디에도 안 들어가므로
#: 비트 동일성의 전제를 건드리지 않는다. 수용 실행이 「대체가 몇 번 걸렸나」를 인쇄하려고 둔다
#: (감사석, 197): 비용이 밴드를 넘으면 이 수가 원인을 댄다.
STATS = {"inversions": 0, "clamped": 0, "iterations": 0, "fallback": 0, "exhausted": 0,
         "extrapolated_rho": 0, "below_t_min": 0}
#: ⚠ **이 칸들은 두 갈래이고, 어느 갈래인지가 수의 뜻을 정한다** (브리프 190 C).
#:   · **인버전 갈래** — `inversions` · `clamped` · `iterations` · `fallback` · `exhausted` 는
#:     `density_at` 안에서, 즉 **메모 아래에서** 오른다. 맞은 요청은 여기까지 오지 않으므로 이 수들은
#:     «뒤집기를 몇 번 했나» 다. ⚠ `inversions` 는 진입 가드 **앞**에서 오르므로 클램프로 나간 요청도
#:     한 번의 인버전으로 센다 — 괄호를 넓히면 클램프가 반복으로 바뀌고, 그래서 `iterations` 는 늘어도
#:     `inversions` 는 안 움직인다 (실측: 천왕성 앵커 4 057 · 4 057, 클램프 275 → 3).
#:   · **질의 갈래** — `extrapolated_rho` 와 `below_t_min` 은 `thermal_at` 안에서, 즉 **메모 위에서**
#:     오른다. 적중도 세므로 이 수들은 «격자 밖을 몇 번 물었나» 다. 등급이 읽는 것이 이 갈래이고,
#:     그 이유는 `thermal_at` 의 주석에 있다.
#:   ⚠ **두 갈래의 수를 서로 환산하지 말 것**: 얼음 경로의 메모 적중률이 64.6 % 라 같은 사건을 세도
#:   질의 쪽이 더 크게 읽힌다 (실측: 카운터를 메모 위로 올렸을 때 같은 풀이에서 271 → 542 ·
#:   1 721 → 3 442). 둘 다 `interior` 가 차이를 읽어 쓰고, 값을 만드는 식은 이 딕셔너리를 안 읽는다.
#: ⚠ `exhausted` 는 **예산을 다 쓰고도 기준을 못 만난** 인버전이다 (감사석, 197). 190 B 의
#:   반대 자리다 — 거기서는 깃발이 늘 참이라 뜻이 없었고, 여기서는 **진짜 실패가 가능한데**
#:   세지 않으면 안 보인다. 나중에 밴드가 깨지면 이 수가 먼저 설명할 것이다.

#: 클램프로 나간 (P, T) 를 모으는 자리 — **기본은 꺼져 있다**. 수용 실행만 켠다 (감사석, 197):
#: 생성기로 만드는 상태는 구성상 전부 괄호 **안**이라 클램프 경로를 한 번도 안 밟는다. 그 경로에서
#: 두 구현이 갈릴 자유가 가장 큰데 비교가 두 상태뿐이면, 안 본 쪽을 «같다» 로 읽게 된다.
#: ⚠ 켜면 리스트가 무한히 자라므로 배포 경로에서는 꺼 둔다 — 값은 이 목록을 읽지 않는다.
RECORD_CLAMPS = False
CLAMPED_STATES: list[tuple[float, float, str]] = []


def density_at(p_gpa: float, t: float, column: str = "HSE") -> float:
    """P(ρ) 를 뒤집는다 — 적합 격자 안에서 p 는 ρ 에 단조증가한다 (브리프 197).

    **보호된 세컨트.** 걸음마다 `pressure` 한 번(= `free_energy` 2 회)이고, 괄호를 놓지 않는다:
    세컨트 걸음이 `(a, b)` 밖으로 나가면 그 걸음은 **이분** 한 걸음으로 바뀐다. 그래서 최악이
    오늘의 거동이고, 반환값은 **언제나 탐색 괄호 `[FIT_RHO_MIN, EXTRAP_RHO_MAX]` 안**이다 — 197 이
    세운 성질은 그대로이고 괄호만 움직였다 (190 C). ⚠ **두 상한은 다른 것을 뜻한다**:
    `EXTRAP_RHO_MAX` 는 이 함수가 훑는 끝이고, `FIT_RHO_MAX` 는 **논문의 격자**가 끝나는 자리다.
    그 위의 반환값은 벽값이 아니라 **외삽**이고, `thermal_at` 이 그것을 세어 등급에 싣는다.

    ⚠ **괄호 밖은 명시적 가드가 받는다** (197 §3 (4)). 예전에는 «한쪽 벽을 향해 80 번 반으로
    접는» 성질이 우연히 벽값을 돌려줬다 — 세컨트에는 그런 성질이 없으므로, 목표 압력이 창 밖이면
    **반복 전에** 벽값을 돌려준다. 등록된 시연 두 상태가 그대로 서야 한다 (C82, M2 의 몫):
    `density_at(3.30, 2000.0)` = 1.6 — ⚠ 인자는 **GPa** 다. ⚠ **위쪽 짝은 190 C 가 클램프에서
    빼냈다**: `density_at(345.0, 295.0)` 는 벽값 4.25 가 아니라 **4.259294311056466** 을 돌려준다
    (실측). 그 상태는 C82 의 쐐기 안이고, 이제 뒤집혀 나온다 — **아래쪽 짝만 여전히 클램프다.**

    ⚠ **이 자리는 여전히 `None` 을 적는다.** 이제 진짜 기준(상대 1e-10)이 생겼지만, 상태를
    `True`/`False` 로 바꾸면 `interior_layers` 의 `converged`·`unconverged_solvers` 가 함께
    움직여 **197 이 등록한 밴드(ρ) 밖의 값이 바뀐다**. 그래서 기준이 생겼다는 사실은 원장에
    후속 항목으로 적고, 이 항목에서는 신호를 안 바꾼다 — 이 자리가 말하는 사실은 여전히
    **진입 괄호의 부호**다.

    ⚠ **비트 동일성의 전제는 그대로다**: `pressure` 는 순수하고, `_gl_nodes` 는 읽기만 하며,
    `_CACHE` 는 `pressure` 위층의 `thermal_at` 에 있다. 아래 `STATS` 는 **세기만 하고 평가
    경로가 읽지 않는다** — 값을 만드는 어떤 식도 이 딕셔너리를 보지 않는다."""
    lo, hi = FIT_RHO_MIN, EXTRAP_RHO_MAX
    f_lo, f_hi = pressure(lo, t, column) - p_gpa, pressure(hi, t, column) - p_gpa
    bracket_ok = convergence.bracket_valid(f_lo, f_hi)
    convergence.note("ice_fr2015.density_at", None, bracket_valid=bracket_ok)
    STATS["inversions"] += 1
    # ⚠ **격자 이탈은 여기서 세지 않는다** (190 C): 이 함수는 메모 **아래**라 미스만 본다. 세는
    #   자리는 `thermal_at` 이고, 그 이유는 거기 주석에 있다.
    # 괄호 밖 — 벽값을 그대로 돌려준다 (오늘과 같은 수, 이제는 우연이 아니라 분기).
    if f_lo > 0.0 or f_hi < 0.0:
        STATS["clamped"] += 1
        if RECORD_CLAMPS:
            CLAMPED_STATES.append((p_gpa, t, column))
        return lo if f_lo > 0.0 else hi
    # 양 끝이 세컨트의 첫 쌍이다 — 가드가 이미 값을 냈으므로 초기화는 공짜다.
    a, b = lo, hi                     # 부호가 갈리는 괄호 — 보호 장치로만 쓴다
    fa = f_lo
    x0, f0, x1, f1 = lo, f_lo, hi, f_hi
    fell_back = False
    for _ in range(60):
        # ⚠ **정지 기준은 괄호 폭이 아니라 걸음 크기다.** 세컨트는 한쪽 끝을 붙잡아 두는 일이
        #   잦아서 괄호는 느리게 줄고, 괄호로 재면 기준이 안 걸려 60 회를 다 돈다 (첫 판이 그랬다).
        x2 = x1 - f1 * (x1 - x0) / (f1 - f0) if f1 != f0 else 0.5 * (a + b)
        if not (a < x2 < b):          # 괄호를 벗어난 걸음은 이분 한 걸음으로 바꾼다
            x2 = 0.5 * (a + b)
            fell_back = True
        f2 = pressure(x2, t, column) - p_gpa
        STATS["iterations"] += 1
        if f2 != f2:                  # a NaN probe: never a sign; end as unconverged on the last finite x (nanbisect plan)
            rf.nan_seen("ice_fr2015.density_at")
            STATS["exhausted"] += 1
            break
        if (fa < 0.0) != (f2 < 0.0):
            b = x2
        else:
            a, fa = x2, f2
        done = f2 == 0.0 or abs(x2 - x1) <= DENSITY_TOL * abs(x2)
        x0, f0, x1, f1 = x1, f1, x2, f2
        if done:
            break
    else:
        STATS["exhausted"] += 1       # 예산을 다 썼다 — 돌려주는 값은 수렴한 값이 아니다
    if fell_back:
        STATS["fallback"] += 1
    return x1


def thermal_at_hse(p_pa: float, t: float) -> dict:
    """`eos.THERMAL_EVALUATORS` 가 이름으로 잡는 진입점 — **저자 권고인 HSE 열**이다.

    ⚠ SeaFreeze 의 `VII_X_French` 스플라인은 **PBE** 매개변수화이고 이 세트는 **HSE** 다. 둘을
    같은 검사에 놓을 때 라벨은 이것이다: «our implementation evaluated on the PBE column vs
    SeaFreeze's PBE spline — arithmetic only; the shipped set is HSE and differs in Eq. (9) by
    construction, so a PBE–HSE gap is not a failed check»."""
    return thermal_at(p_pa, t, "HSE")
