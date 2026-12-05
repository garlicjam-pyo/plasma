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
    g_n: float = 0.5            # P_tot 채널 적분 이득 (한 갱신의 보정 비율)
    g_rho: float = 0.5          # k 채널 적분 이득
    alpha_n: float = 0.95       # n̄ 피드포워드 비율 (1/λ_max, λ_max ≈ 1.05)
    alpha_rho: float = 0.66     # ρ 피드포워드 비율 (1/λ_max, λ_max ≈ 1.52)
    Kp: float = 0.0             # 비교용 비례 이득 (권장 0)
    trust: float = 0.3          # 신뢰 영역 반지름 (ln k, ln P)
    adapt: bool = False         # λ̂ 이득 보정 사용
    integral: bool = True       # 적분 동작 (False 면 피드포워드만)
    k_range: tuple = (0.4, 2.5)
    P_range: tuple = (50.0, 1500.0)
    seed: int = 1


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

    def arrays(self) -> dict:
        return {k: np.asarray(v) for k, v in self.__dict__.items() if k not in ("events", "lam_hat")}


def _J2(cfg: Config) -> np.ndarray:
    """(ln P, ln k) 두 열만 쓴 무차원 J."""
    return control_jacobian(cfg).J_norm[:, :2]


def simulate(plant: Config, model: Config, targets: list, T_end: float, s: LoopSettings = LoopSettings(),
             eta=None, phi_events: list = (), update_on_phi: bool = True, lin_cfg: Config | None = None,
             dist=None, ff=None, r0=None) -> Run:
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
    """
    rng = np.random.default_rng(s.seed)
    P, k_set, phi = plant.op.P_tot, plant.op.k, plant.op.phi
    k_act = k_set
    lin = lin_cfg or model.with_op(P_tot=P, k=k_set, phi=phi)
    K = _J2(lin); u_lin = np.log([P, k_set])
    lam_hat, pend = 1.0, None           # pend: 마지막 k 이동의 (측정 ln ρ, 예측 Δln ρ)
    d0 = dist(0.0) if dist else {}
    f0 = np.asarray(ff(0.0)) if ff else np.zeros(2)
    k_act = k_set * np.exp(f0[1])
    sol = solve_point(plant.with_op(P_tot=P * np.exp(f0[0]), k=k_act, **d0))
    run, window = Run(), []
    y0 = np.log([sol.metrics.n_bar, sol.metrics.rho])
    r = np.log(r0) if r0 is not None else y0.copy()
    m = y0.copy(); e_prev = np.zeros(2)
    tgt = sorted(targets); phe = sorted(phi_events, key=lambda x: x[0])
    n_steps = int(round(T_end / s.dt))
    every_P, every_k, every_m = (int(round(x / s.dt)) for x in (s.T_P, s.T_k, s.T_meas))
    next_k = every_k                    # k 채널 다음 갱신 (입력을 크게 옮기면 T_k 뒤로 미룸: 정합기가 자리 잡은 뒤 측정)
    for i in range(n_steps + 1):
        t = i * s.dt
        # ---- 운전점 층: 위상 구간 바꾸기 (사건)
        while phe and phe[0][0] <= t + 1e-9:
            _, phi, ff = phe.pop(0)
            if ff is not None:
                P, k_set = ff; k_act = k_set
            if update_on_phi:
                lin = model.with_op(P_tot=P, k=k_set, phi=phi); K = _J2(lin); u_lin = np.log([P, k_set])
            pend, next_k = None, i + every_k
            run.events.append((t, f"φ → {np.degrees(phi):.0f}°" + (", J 갱신" if update_on_phi else ", J 그대로")))
        # ---- 목표 변경 → 피드포워드
        while tgt and tgt[0][0] <= t + 1e-9:
            _, rho_t, *opt = tgt.pop(0)
            dr = np.array([0.0, np.log(rho_t) - r[1]])
            r[1] = np.log(rho_t)
            if not opt or opt[0]:                    # (시각, ρ, False) 이면 운전점 층이 이미 입력을 옮겼으므로 생략
                du = np.linalg.solve(K, np.array([s.alpha_n * dr[0], s.alpha_rho * dr[1] / lam_hat]))
                P, k_set = _clip(P * np.exp(du[0]), k_set * np.exp(du[1]), s)
            pend, next_k = None, i + every_k
            run.events.append((t, f"ρ 목표 {rho_t:.2f}"))
        # ---- 플랜트 (구동부 지연 → 정상상태 플라즈마). 피드포워드는 되먹임 상태 위에 얹는다
        f = np.asarray(ff(t)) if ff else np.zeros(2)
        P_out, k_tgt = P * np.exp(f[0]), k_set * np.exp(f[1])
        k_act += (k_tgt - k_act) * (1 - np.exp(-s.dt / s.tau_m)) if i else 0.0
        c = plant.with_op(P_tot=P_out * (eta(t) if eta else 1.0), k=k_act, phi=phi, **(dist(t) if dist else {}))
        sol = solve_point(c, guess=sol.state)
        y = np.log([sol.metrics.n_bar, sol.metrics.rho])
        window.append(y)
        for key, v in (("t", t), ("n_bar", sol.metrics.n_bar), ("rho", sol.metrics.rho), ("P", P_out), ("k", k_act),
                       ("r_n", np.exp(r[0])), ("r_rho", np.exp(r[1]))):
            getattr(run, key).append(v)
        # ---- 센서
        if i and i % every_m == 0:
            m = np.mean(window[-every_m:], axis=0) + rng.normal(0.0, s.noise, 2)
        if not s.integral or i == 0:
            continue
        e = r - m
        # ---- P_tot 채널 (n̄ 만)
        if i % every_P == 0:
            d = s.g_n * e[0] + s.Kp * (e[0] - e_prev[0])
            P, _ = _clip(P * np.exp(d / K[0, 0]), k_set, s)
            e_prev[0] = e[0]
        # ---- k 채널 (n̄ 유지 + ρ 보정)
        if i >= next_k:
            next_k = i + every_k
            if s.adapt and pend is not None and abs(pend[1]) >= max(3 * s.noise, 0.01):
                lam_new = (m[1] - pend[0]) / pend[1]          # 실제 이득 ÷ 모델 이득
                lam_hat = float(np.clip(0.5 * lam_hat + 0.5 * lam_new, 0.2, 3.0))
                run.lam_hat.append((t, lam_hat))
            v = s.g_rho * e[1] + s.Kp * (e[1] - e_prev[1])
            du = np.linalg.solve(K, np.array([0.0, v / lam_hat]))
            P_new, k_new = _clip(P * np.exp(du[0]), k_set * np.exp(du[1]), s)
            pend = (m[1], float((K @ np.log([P_new / P, k_new / k_set]))[1]))
            P, k_set = P_new, k_new
            e_prev[1] = e[1]
            # 신뢰 영역을 벗어나면 그 점에서 K̂ 를 다시 구함
            if np.max(np.abs(np.log([P, k_set]) - u_lin)) > s.trust:
                lin = model.with_op(P_tot=P, k=k_set, phi=phi); K = _J2(lin); u_lin = np.log([P, k_set])
                run.events.append((t, "K̂ 재선형화"))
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
