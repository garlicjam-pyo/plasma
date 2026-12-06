"""밀도 루프 폐루프 시뮬레이션 (docs/30_제어기_설계.md).

플랜트는 하이브리드 모델의 정적 사상 y = f(P_tot, k, φ) 이다. 플라즈마(τ_p ≈ 15 μs)는
센서 주기(1 s)보다 10⁴배 이상 빨라서 매 부분 시간마다 정상상태로 본다. 시간에 따라 움직이는 것은
  - 구동부: k 는 정합기를 따라 1차 지연 τ_m 으로 따라간다 (P_tot 는 즉시)
  - 센서  : FHP 가 T_meas 동안의 ln y 를 평균해 주기마다 보고하고, 잡음 σ_m 이 붙는다
  - 드리프트: 정합 효율 η(t) 같은 느린 외란
제어기 (로그 좌표 y = (ln n̄_w, ln ρ), u = (ln P_tot, ln k), φ 는 운전점 층이 정함)
  - 피드포워드 : 목표가 바뀌면 Δu = K̂⁻¹ diag(α_n, α_ρ/λ̂) Δr  (α = 1/λ_max 이면 넘침 없음)
  - P_tot 채널 : 매 T_P 마다 Δln P = g_n e_n / K̂₁₁                 (n̄ 만 보정)
  - k 채널     : 매 T_k 마다 Δu = K̂⁻¹ [0, g_ρ e_ρ / λ̂]ᵀ             (n̄ 를 유지하며 ρ 만 보정)
  - 비례·미분 항은 0 (정적 플랜트에서 비례 항은 음의 실수 극을 만들고, 미분 항은 센서 잡음만 키운다)
  - 신뢰 영역 : ln k 나 ln P 가 선형화점에서 TRUST 보다 멀어지면 K̂ 를 그 점에서 다시 구함
  - 이득 보정 : k 를 움직인 뒤 측정한 Δln ρ / 예측 Δln ρ 로 λ̂ 를 갱신 (들뜸이 잡음의 3배 이상일 때만)
  - 시작 식별 (docs/39) : 루프를 닫기 전에 두 루프를 멈추고 작은 이중 계단(기준 → Δu = K̂⁻¹[0, δ] → 기준)을 넣어
                         λ̂ = Δln ρ 측정/δ 의 보수적 상한(+ z σ)을 정한다. 이중 계단이라 느린 드리프트가 지워진다.
                         상한을 쓰므로 실제 이득을 작게 볼 확률이 z = 2 에서 약 2 % 이고, 그러면 g λ/λ̂ ≤ g 로 넘침이 없다.
설정값 (팀 결정 2026-12-05, docs/39): α_ρ 0.5, α_n 0.65, 시작 식별 사용. 문서 30 의 값은 DOC30 에 남긴다.
제어기 모델 (docs/41): K̂ 는 controller_model(cfg) (전자 열전도 κ × 0.1 보정 모델)에서 구한다. 플랜트 기본값은 κ × 1.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from .config import Config
from .control import control_jacobian
from .coupled import solve_point


@dataclass(frozen=True)
class LoopSettings:
    T_P: float = 1.0            # P_tot 채널 갱신 주기 [s] (= 센서 갱신 주기)
    T_k: float = 3.0            # k 채널 갱신 주기 [s] (≥ 5 τ_m + T_meas)
    T_meas: float = 1.0         # 센서 평균 창 [s]
    dt: float = 0.25            # 플랜트 부분 시간 [s]
    tau_m: float = 0.3          # 정합기를 따라가는 k 의 1차 지연 [s]
    noise: float = 0.01         # 센서 잡음 (ln 값의 표준편차)
    T_delay: float = 0.0        # 센서 지연 [s]: 시각 t 의 보고는 [t − T_delay − T_meas, t − T_delay] 평균 (docs/44)
    g_n: float = 0.5            # P_tot 채널 적분 이득 (한 갱신의 보정 비율)
    g_rho: float = 0.5          # k 채널 적분 이득
    alpha_n: float = 0.65       # n̄ 피드포워드 비율 = 1/λ_P,max, λ_P,max = 1.53 (docs/38 Park 2017 근거의 최댓값)
    alpha_rho: float = 0.5      # ρ 피드포워드 비율 = 1/λ_max, λ_max = 2 (docs/36, 팀 결정)
    Kp: float = 0.0             # 비교용 비례 이득 (권장 0)
    trust: float = 0.3          # 신뢰 영역 반지름 (ln k, ln P)
    adapt: bool = False         # λ̂ 이득 보정 사용
    integral: bool = True       # 적분 동작 (False 면 피드포워드만)
    k_range: tuple = (0.4, 2.5)
    P_range: tuple = (50.0, 1500.0)
    seed: int = 1
    # 운전 시작 식별 (docs/39)
    ident: bool = True          # 루프를 닫기 전에 전류비 → 밀도비 이득을 잰다
    ident_delta: float = 0.05   # 식별 계단의 모델 예측 Δln ρ (모델 기준 ρ 5 %)
    ident_n: int = 3            # 각 구간에서 평균하는 센서 보고 수 (T_meas 마다 한 번)
    ident_settle: float = 1.5   # 계단 뒤 버리는 시간 [s] (5 τ_m: k 가 99 % 따라감)
    ident_z: float = 2.0        # 상한 배수 (한쪽 97.7 %)
    ident_range: tuple = (0.2, 10.0)   # λ̂ 허용 범위
    ident_start: float = 0.0    # 식별을 시작하는 시각 [s]. 그 전에는 사전 이득(λ̂ = lam_hat0)으로 루프를 돌린다 (docs/43)
    # 구동부 시간 처리 (docs/47)
    lag_exact: bool = False     # False: 명령이 바뀐 시각에 전류비를 한 간격(dt) 먼저 옮기고 출력을 기록한다 (문서 30–46 의 순서)
                                # True : 시각 t 의 출력을 그 시각의 실제 전류비로 계산한다 (명령이 방금 바뀌었으면 아직 옛 값)
    sync_P: bool = False        # True: 전류비와 짝지어 내는 전력 이동(목표 변경, k 채널, 식별 계단)을 정합기와 같은 1차 지연으로 늦춘다
    tau_sync: float = 0.3       # 제어기가 아는 정합기 시정수 [s] (sync_P 에서 전력 명령을 늦추는 데 쓴다)


DOC30 = LoopSettings(alpha_n=0.95, alpha_rho=0.66, ident=False)   # 문서 30 설계값 (문서 30–38 재현용)

# 이상 진단 가정의 설계값 (팀 결정 2026-12-05, docs/43). 진단 팀이 두 영역 밀도를 왜곡 없이 준다고 본다.
#   센서: 잡음 0, 평균 창 = 보고 주기 = 0.25 s (요구사항 R10)
#   P_tot 채널 0.25 s (센서마다), k 채널 2 s (≥ 5 τ_m + T_meas = 1.75 s, 정합기가 자리 잡은 뒤 측정)
#   시작 식별: 잡음이 없으므로 한 번 보고로 충분(N 1). 계단 δ 1 % 는 비관 이득 2.1 에서도 ρ 이동이 R1(±2 %) 안에 들게 고름
# 문서 39–41 스크립트는 LoopSettings() 기본값(잡음 1 %, 1 s 센서)을 그대로 쓴다. 그 결과를 다시 만들 때는 기본값을 쓴다.
#   식별 시작 4 s: 첫 웨이퍼 외란을 루프가 먼저 지운 뒤(k 갱신 두 번) 잰다. 루프를 멈춘 식별 동안 외란이 쌓이지 않게 한다
IDEAL = LoopSettings(noise=0.0, T_meas=0.25, T_P=0.25, T_k=2.0, ident_n=1, ident_delta=0.01, ident_start=4.0)

# 문서 47 설계값: IDEAL 에 전력 동기화를 넣고, 구동부 시간 처리를 정확한 순서와 0.05 s 간격으로 한다.
#   전력 동기화: 전류비와 짝지어 내는 전력 이동(목표 변경, k 채널, 식별 계단)을 정합기 시정수(0.3 s)의 1차 지연으로 내보낸다.
#               전력만 먼저 움직여 유지 대상이 순간적으로 밀리는 것을 막는다. n̄ 을 직접 고치는 P_tot 채널 보정은 늦추지 않는다.
#   0.05 s 간격: 센서 평균 창(0.25 s)에 표본이 다섯 개 들어간다 (0.25 s 간격에서는 표본 하나라 평균이 아니라 순간값이 된다).
# 문서 30–46 의 표와 그림을 다시 만들 때는 IDEAL 을 쓴다. 두 설정의 로트 판정 차이는 docs/47 의 수렴 시험에 있다.
IDEAL47 = replace(IDEAL, sync_P=True, lag_exact=True, dt=0.05)


def sensor_settings(noise: float, T_meas: float, T_delay: float = 0.0, wait: bool = True,
                    base: LoopSettings = IDEAL) -> LoopSettings:
    """진단 성능(잡음, 보고 주기, 지연)에 맞춘 제어기 설정 (docs/44). 이득 g 와 피드포워드 비율은 그대로 둔다.

    wait=True (기본, 설계 규칙): 채널마다 자기 이동 뒤에 시작한 측정만 쓴다. 지연은 속도만 늦추고 안정 한계(gλ < 2)는 그대로다.
      P_tot 채널 T_P = T_meas + T_delay
      k 채널     T_k = 5 τ_m + T_meas + T_delay 이상인 T_meas 의 배수 (이상 진단 설정의 2 s 보다 짧게는 두지 않음)
    wait=False (비교용): 지연이 있어도 보고마다 갱신한다 (T_P = T_meas, T_k 는 지연 없는 규칙).
    시작 식별: 잡음이 있으면 보고 3개 평균, 계단 δ = max(1 %, 4.7 σ) (docs/41 3.3절 규칙). 시작은 k 갱신 두 번 뒤 (docs/43).
    """
    d = T_delay if wait else 0.0
    T_P = T_meas + d
    T_k = max(base.T_k, float(np.ceil(round((5 * base.tau_m + T_meas + d) / T_meas, 9)) * T_meas))
    n = 1 if noise == 0 else 3
    delta = max(0.01, 4.7 * noise)
    return replace(base, noise=noise, T_meas=T_meas, T_delay=T_delay, T_P=T_P, T_k=T_k,
                   ident_n=n, ident_delta=delta, ident_start=2 * T_k)


# 제어기 모델(K̂)의 보정층 (docs/41). 물리 기본 모델(κ × 1, 교재 유체 닫힘)은 그대로 두고, 제어기가 이득을 구할 때만
# 실측(Kim 2013 직접 구동, Lee 2013)을 재현한 전자 열전도 배수를 쓴다. 장비나 COMSOL 로 옮길 때는 이 값만 다시 맞추거나
# simulate(K_hat=...) 로 외부 이득 행렬을 직접 준다. 시작 식별(LoopSettings.ident)은 어느 쪽이든 그대로 쓴다.
CTRL_KAPPA = 0.1


def controller_model(cfg: Config | None = None, kappa_scale: float = CTRL_KAPPA) -> Config:
    """제어기가 K̂ 를 구할 때 쓰는 보정 모델. cfg 의 형상·운전 조건은 그대로 두고 전자 열전도 배수만 바꾼다 (docs/41)."""
    return (cfg or Config()).with_num(kappa_scale=kappa_scale)


@dataclass
class Run:
    t: list = field(default_factory=list)
    n_bar: list = field(default_factory=list)
    rho: list = field(default_factory=list)
    P: list = field(default_factory=list)
    k: list = field(default_factory=list)
    r_n: list = field(default_factory=list)
    r_rho: list = field(default_factory=list)
    events: list = field(default_factory=list)      # (시각, 설명)
    lam_hat: list = field(default_factory=list)     # (시각, λ̂)
    ident: dict = field(default_factory=dict)       # 시작 식별 결과 (docs/39)
    final: dict = field(default_factory=dict)       # 끝 상태 (P, k_set, λ̂, K): 다음 웨이퍼로 넘길 제어기 상태 (docs/43)

    def arrays(self) -> dict:
        return {k: np.asarray(v) for k, v in self.__dict__.items() if k not in ("events", "lam_hat", "ident", "final")}


def _J2(cfg: Config) -> np.ndarray:
    """(ln P, ln k) 두 열만 쓴 무차원 J."""
    return control_jacobian(cfg).J_norm[:, :2]


class _Point:
    """함수 플랜트의 결과를 solve_point 결과처럼 쓰기 위한 작은 껍데기."""
    def __init__(self, n_bar, rho):
        self.metrics = type("M", (), {"n_bar": n_bar, "rho": rho})()
        self.state = None


def _evaluate(plant, P, k, phi, extra: dict, guess):
    if callable(plant):
        return _Point(*plant(P, k, phi, **extra))
    return solve_point(plant.with_op(P_tot=P, k=k, phi=phi, **extra), guess=guess)


def simulate(plant, model: Config, targets: list, T_end: float, s: LoopSettings = LoopSettings(),
             eta=None, phi_events: list = (), update_on_phi: bool = True, lin_cfg: Config | None = None,
             dist=None, ff=None, r0=None, K_hat: np.ndarray | None = None, start: tuple | None = None,
             K_table=None, lam_hat0: float = 1.0, sensor=None) -> Run:
    """폐루프를 T_end 초까지 돌린다.

    plant  : 실제로 쓰는 설정 (모델 오차는 여기서 kappa_scale 등을 바꿔 준다)
    model  : 제어기가 믿는 모델 (K̂ 와 피드포워드의 출처)
    targets: [(시각, ρ 목표)] 또는 [(시각, ρ 목표, False)] (피드포워드 생략) — n̄ 목표는 시작할 때의 측정값으로 고정
    eta    : 시각 → 정합 효율 (드리프트 외란), None 이면 1
    phi_events: [(시각, φ [rad], (P_ff, k_ff) 또는 None)] — 운전점 층이 위상 구간을 바꾸는 사건
    lin_cfg: 처음 K̂ 를 구할 운전점 (없으면 plant 의 시작 운전점). 갱신되지 않은 J 를 시험할 때 쓴다
    dist   : 시각 → 플랜트 운전 조건 덮어쓰기 dict (예: {"T_wall": 305.0, "x_imp": 0.004}). 벽 상태 외란 (docs/37)
    ff     : 시각 → (Δln P, Δln k) 피드포워드. 되먹임 상태(P, k_set)에 곱해서 내보낸다. 적분기는 남은 오차만 본다
    r0     : (n̄, ρ) 목표. None 이면 시작할 때의 측정값을 목표로 쓴다
    plant  : Config 대신 함수 (P, k, φ, **dist) → (n̄, ρ) 를 줄 수 있다 (선형 플랜트로 잡음 몬테카를로, docs/39)
    sensor : 함수 (참값 ln(n̄, ρ), P, k, dist) → 제어기가 보는 ln(n̄, ρ). 진단 높이와 목표 높이가 다를 때 (hybrid/sensor.py, 문서 48)
    K_hat  : 제어기가 쓰는 (ln P, ln k) 이득 2×2. 주면 model 로 야코비안을 구하지 않는다(신뢰 영역 재선형화도 안 함)
    start  : 함수 플랜트일 때 시작 (P_tot, k, φ). Config 플랜트에서도 주면 그 입력에서 시작한다(로트의 다음 웨이퍼)
    K_table: 운전점별 K̂ 표 (ktable.KTable). 주면 실행 중에 모델을 풀지 않고, 시작점과 신뢰 영역을 벗어난 점에서 표를 읽는다 (docs/43)
    lam_hat0: 시작 λ̂ (앞 웨이퍼에서 식별한 값을 넘길 때)
    """
    rng = np.random.default_rng(s.seed)
    if start is not None:
        P, k_set, phi = start
    else:
        P, k_set, phi = plant.op.P_tot, plant.op.k, plant.op.phi
    k_act = k_set
    fixed_K = K_hat is not None
    if fixed_K:
        lin, K = None, np.asarray(K_hat, float)
    elif K_table is not None:
        lin, K = None, K_table.K(P, k_set)
    else:
        lin = lin_cfg or model.with_op(P_tot=P, k=k_set, phi=phi)
        K = _J2(lin)
    u_lin = np.log([P, k_set])
    lam_hat, pend = float(lam_hat0), None   # pend: 마지막 k 이동의 (측정 ln ρ, 예측 Δln ρ)
    k_loop_ok = True                    # 식별에서 부호가 반대로 나오면 k 채널을 닫지 않는다
    idn = dict(phase=0, t0=s.ident_start, base=(P, k_set), m=[[], [], []], pred=0.0, on=False) if s.ident else None
    d0 = dist(0.0) if dist else {}
    f0 = np.asarray(ff(0.0)) if ff else np.zeros(2)
    k_act = k_set * np.exp(f0[1])
    sol = _evaluate(plant, P * np.exp(f0[0]), k_act, phi, d0, None)
    run, window = Run(), []
    y0 = np.log([sol.metrics.n_bar, sol.metrics.rho])
    if sensor:
        y0 = sensor(y0, P, k_act, d0)
    r = np.log(r0) if r0 is not None else y0.copy()
    m = y0.copy(); e_prev = np.zeros(2)
    tgt = sorted(targets); phe = sorted(phi_events, key=lambda x: x[0])
    n_steps = int(round(T_end / s.dt))
    every_P, every_k, every_m = (int(round(x / s.dt)) for x in (s.T_P, s.T_k, s.T_meas))
    every_d = int(round(s.T_delay / s.dt))   # 센서 지연 (부분 시간 수)
    next_k = every_k                    # k 채널 다음 갱신 (입력을 크게 옮기면 T_k 뒤로 미룸: 정합기가 자리 잡은 뒤 측정)
    lagP, f_prev = 0.0, f0              # lagP: 짝지은 전력 이동 가운데 아직 내보내지 않은 몫 (ln). 실제 전력 = P · exp(lagP)
    a_m, a_s = 1 - np.exp(-s.dt / s.tau_m), np.exp(-s.dt / s.tau_sync)
    for i in range(n_steps + 1):
        t = i * s.dt
        if s.lag_exact and i:           # 지난 간격 동안 구동부가 움직인 만큼 (명령은 간격 동안 그대로)
            k_act += (k_set * np.exp(f_prev[1]) - k_act) * a_m
            lagP *= a_s
        # ---- 운전점 층: 위상 구간 바꾸기 (사건)
        while phe and phe[0][0] <= t + 1e-9:
            _, phi, ff = phe.pop(0)
            if ff is not None:
                P, k_set = ff; k_act = k_set
            if update_on_phi and not fixed_K:
                if K_table is not None:
                    K = K_table.K(P, k_set); u_lin = np.log([P, k_set])
                else:
                    lin = model.with_op(P_tot=P, k=k_set, phi=phi); K = _J2(lin); u_lin = np.log([P, k_set])
            pend, next_k = None, i + every_k
            run.events.append((t, f"φ → {np.degrees(phi):.0f}°" + (", J 갱신" if update_on_phi else ", J 그대로")))
        # ---- 목표 변경 → 피드포워드
        id_active = idn is not None and idn["phase"] < 3 and t >= s.ident_start - 1e-9
        while tgt and tgt[0][0] <= t + 1e-9 and (idn is None or idn["phase"] == 3):
            _, rho_t, *opt = tgt.pop(0)
            dr = np.array([0.0, np.log(rho_t) - r[1]])
            r[1] = np.log(rho_t)
            if not opt or opt[0]:                    # (시각, ρ, False) 이면 운전점 층이 이미 입력을 옮겼으므로 생략
                du = np.linalg.solve(K, np.array([s.alpha_n * dr[0], s.alpha_rho * dr[1] / lam_hat]))
                P_new, k_set = _clip(P * np.exp(du[0]), k_set * np.exp(du[1]), s)
                lagP += np.log(P / P_new) if s.sync_P else 0.0
                P = P_new
            pend, next_k = None, i + every_k
            run.events.append((t, f"ρ 목표 {rho_t:.2f}"))
        # ---- 플랜트 (구동부 지연 → 정상상태 플라즈마). 피드포워드는 되먹임 상태 위에 얹는다
        f = np.asarray(ff(t)) if ff else np.zeros(2)
        k_tgt = k_set * np.exp(f[1])
        if i and not s.lag_exact:
            k_act += (k_tgt - k_act) * a_m
            lagP *= a_s
        P_out, f_prev = P * np.exp(f[0] + lagP), f
        d_now = dist(t) if dist else {}
        sol = _evaluate(plant, P_out * (eta(t) if eta else 1.0), k_act, phi, d_now, sol.state)
        y = np.log([sol.metrics.n_bar, sol.metrics.rho])
        window.append(sensor(y, P_out, k_act, d_now) if sensor else y)   # 센서: 측정 높이가 다르면 추정한 목표 높이 값
        for key, v in (("t", t), ("n_bar", sol.metrics.n_bar), ("rho", sol.metrics.rho), ("P", P_out), ("k", k_act),
                       ("r_n", np.exp(r[0])), ("r_rho", np.exp(r[1]))):
            getattr(run, key).append(v)
        # ---- 센서
        j = i - every_d                      # 이번 보고가 담는 창의 끝 (지연만큼 앞)
        report = bool(j >= every_m and j % every_m == 0)
        if report:
            m = np.mean(window[j - every_m + 1:j + 1], axis=0) + rng.normal(0.0, s.noise, 2)
        # ---- 운전 시작 식별: 두 루프를 멈추고 기준 → 계단 → 기준 (docs/39)
        if id_active:
            if not idn["on"]:                           # 식별 시작: 지금 입력을 기준으로 잡는다
                idn["on"], idn["base"], idn["t0"] = True, (P, k_set), t
                run.events.append((t, "식별 시작"))
            ph = idn["phase"]
            if report and t - s.T_delay - s.T_meas >= idn["t0"] + (s.ident_settle if ph else 0.0) - 1e-9:
                idn["m"][ph].append(m.copy())
            if len(idn["m"][ph]) >= s.ident_n:
                if ph == 0:
                    du = np.linalg.solve(K, np.array([0.0, s.ident_delta]))
                    P_new, k_new = _clip(P * np.exp(du[0]), k_set * np.exp(du[1]), s)
                    idn["pred"] = float((K @ np.log([P_new / P, k_new / k_set]))[1])
                    lagP += np.log(P / P_new) if s.sync_P else 0.0
                    P, k_set = P_new, k_new
                    run.events.append((t, "식별 계단"))
                elif ph == 1:
                    lagP += np.log(P / idn["base"][0]) if s.sync_P else 0.0
                    P, k_set = idn["base"]
                    run.events.append((t, "식별 되돌림"))
                else:
                    m0, m1, m2 = (np.mean(x, axis=0) for x in idn["m"])
                    d = m1 - 0.5 * (m0 + m2)                     # 느린 드리프트를 지운 계단 응답
                    sig = s.noise * np.sqrt(1.5 / s.ident_n)     # d 의 잡음 표준편차
                    raw = d[1] / idn["pred"]
                    upper = raw + s.ident_z * sig / abs(idn["pred"])
                    if upper <= 0:                               # 부호가 반대: k 채널을 닫지 않는다
                        k_loop_ok = False
                        run.events.append((t, "식별: 부호 반대, k 채널 열어 둠"))
                    lam_hat = float(np.clip(upper, *s.ident_range))
                    run.ident = dict(t_end=t, lam_raw=float(raw), lam_hat=lam_hat, sigma=float(sig),
                                     dn_over_delta=float(d[0] / idn["pred"]), pred=idn["pred"])
                    run.lam_hat.append((t, lam_hat))
                    run.events.append((t, f"식별 끝: λ̂ = {lam_hat:.2f}"))
                    pend, next_k = None, i + every_k
                idn["phase"] += 1
                idn["t0"] = t
            continue
        if not s.integral or i == 0:
            continue
        e = r - m
        # ---- P_tot 채널 (n̄ 만)
        if i % every_P == 0:
            d = s.g_n * e[0] + s.Kp * (e[0] - e_prev[0])
            P, _ = _clip(P * np.exp(d / K[0, 0]), k_set, s)
            e_prev[0] = e[0]
        # ---- k 채널 (n̄ 유지 + ρ 보정)
        if i >= next_k and k_loop_ok:
            next_k = i + every_k
            if s.adapt and pend is not None and abs(pend[1]) >= max(3 * s.noise, 0.01):
                lam_new = (m[1] - pend[0]) / pend[1]          # 실제 이득 ÷ 모델 이득
                lam_hat = float(np.clip(0.5 * lam_hat + 0.5 * lam_new, 0.2, 3.0))
                run.lam_hat.append((t, lam_hat))
            v = s.g_rho * e[1] + s.Kp * (e[1] - e_prev[1])
            du = np.linalg.solve(K, np.array([0.0, v / lam_hat]))
            P_new, k_new = _clip(P * np.exp(du[0]), k_set * np.exp(du[1]), s)
            pend = (m[1], float((K @ np.log([P_new / P, k_new / k_set]))[1]))
            lagP += np.log(P / P_new) if s.sync_P else 0.0
            P, k_set = P_new, k_new
            e_prev[1] = e[1]
            # 신뢰 영역을 벗어나면 그 점에서 K̂ 를 다시 구함
            if not fixed_K and np.max(np.abs(np.log([P, k_set]) - u_lin)) > s.trust:
                if K_table is not None:
                    K = K_table.K(P, k_set); u_lin = np.log([P, k_set])
                    run.events.append((t, "K̂ 표에서 다시 읽음"))
                else:
                    lin = model.with_op(P_tot=P, k=k_set, phi=phi); K = _J2(lin); u_lin = np.log([P, k_set])
                    run.events.append((t, "K̂ 재선형화"))
    run.final = dict(P=float(P), k_set=float(k_set), phi=float(phi), lam_hat=float(lam_hat), K=K.copy(),
                     k_loop_ok=bool(k_loop_ok))
    return run


def _clip(P, k, s: LoopSettings):
    return float(np.clip(P, *s.P_range)), float(np.clip(k, *s.k_range))


def metrics(run: Run, t_from: float, rho_target: float, n_target: float, band: float = 0.02, t_to: float = np.inf) -> dict:
    """t_from 이후 구간의 넘침 [계단 크기의 %], 정상상태 오차 [목표의 %] (마지막 15 s 평균),
    설정 시간 [s] (목표 ±band 안에 끝까지 머무르기 시작한 때), n̄ 최대 변화 [%]."""
    a = run.arrays(); sel = (a["t"] >= t_from) & (a["t"] < t_to)
    t, rho, nb = a["t"][sel], a["rho"][sel], a["n_bar"][sel]
    step = np.log(rho_target) - np.log(rho[0]); sgn = np.sign(step) or 1.0
    over = max(0.0, float(np.max(sgn * (np.log(rho) - np.log(rho_target))) / abs(step) * 100)) if step else 0.0
    tail = t >= t[-1] - 15
    sse = float(np.mean(rho[tail]) / rho_target * 100 - 100)
    out = np.abs(rho / rho_target - 1) > band
    idx = np.nonzero(out)[0]
    settle = float(t[idx[-1] + 1] - t_from) if idx.size and idx[-1] + 1 < t.size else (np.nan if idx.size else 0.0)
    n_dev = float(np.max(np.abs(nb / n_target - 1)) * 100)
    return dict(overshoot_pct=over, sse_pct=sse, settle_s=settle, n_bar_max_dev_pct=n_dev)
