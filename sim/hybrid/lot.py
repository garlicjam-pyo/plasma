"""웨이퍼·로트 시나리오와 판정 (docs/43, 검증 계획 3·4단계).

로트는 웨이퍼 n장을 차례로 처리한다. 웨이퍼마다 공정 단계 T_p 동안 플라즈마를 켜고, 이송·대기 T_o 동안 끈다.
세정이나 장시간 대기 뒤 첫 웨이퍼부터 시작한다. 외란은 모델 수식에 이미 있는 입력(벽 온도, 불순물, 압력)으로만 넣는다.

벽 온도 (집중 열 모델, docs/37 의 값에서)
    dT/dt = (T_amb + ΔT_on·u(t) − T)/τ_T,   u = 1 (켬), 0 (끔)
    연속 운전(듀티 1)의 길든 상승을 ΔT_c = 30 K (docs/37 가정)로 둔다. 듀티 d = T_p/(T_p+T_o)인 로트의 길든 평균 상승은
    ΔT_c·d 가 된다(duty_scaled). 민감도로 공정과 관계없이 길든 상승이 ΔT_c 인 경우도 본다(ΔT_on = ΔT_c/d).
불순물 (docs/37)
    x = x0·exp(−t_RF/τ_x), t_RF 는 세정 뒤 누적 플라즈마 시간
압력 (docs/42 4.2절, 5단계)
    웨이퍼 시작마다 계단 ±p_step 이 τ_p 로 회복하고, 느린 사인 드리프트 p_drift 가 겹친다

레시피(P0, k0)는 길든 상태(주기 정상상태, 불순물 0, 10 mTorr)에서 맞춘 값이고 그때의 출력이 목표 (n̄*, ρ*)다.

판정 (docs/43 규격)
    웨이퍼 도즈 오차 D = 공정 시간 동안 |ln(y/y*)| 의 평균. n̄ ≤ 1 % (S1), ρ ≤ 2 % (S2)
    설계 목표는 규격의 절반(n̄ 0.5 %, ρ 1 %)
    순간 오차(±1 %, ±2 % 밖 시간)와 최대 오차는 함께 보고한다
"""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .closed_loop import IDEAL, LoopSettings, simulate

SPEC = dict(n=0.01, rho=0.02)          # S1, S2 (docs/43)
TARGET = dict(n=0.005, rho=0.01)       # 설계 목표 = 규격의 절반


@dataclass(frozen=True)
class Scenario:
    T_p: float = 60.0           # 공정 단계 (플라즈마 켬) [s]
    T_o: float = 80.0           # 이송·대기 (플라즈마 끔) [s]. US 5,863,376: 장당 230 s 중 플라즈마 150 s
    n_wafers: int = 25
    T_amb: float = 300.0        # 세정·장시간 대기 뒤 벽 온도 [K]
    dT_c: float = 30.0          # 연속 운전의 길든 벽 온도 상승 [K] (docs/37 가정)
    tau_T: float = 1200.0       # 벽 열 시정수 [s] (docs/37)
    duty_scaled: bool = True
    x0: float = 0.01            # 세정 직후 불순물 몰분율 (docs/37)
    tau_x: float = 100.0        # 불순물 감소 시정수 [누적 RF s] (docs/37)
    p0: float = 10.0            # 압력 [mTorr]
    p_step: float = 0.0         # 웨이퍼 시작 압력 계단 (상대값, 부호는 웨이퍼마다 번갈아)
    tau_p: float = 1.0          # 압력 계단 회복 시정수 [s]
    p_drift: float = 0.0        # 느린 압력 드리프트 진폭 (상대값)
    p_period: float = 3000.0    # 드리프트 주기 [s]
    dist_scale: float = 1.0     # 첫 웨이퍼 외란(벽 상승·불순물) 크기 배율

    @property
    def T_c(self) -> float:
        return self.T_p + self.T_o

    @property
    def duty(self) -> float:
        return self.T_p / self.T_c

    @property
    def dT_on(self) -> float:
        dT = self.dist_scale * self.dT_c
        return dT if self.duty_scaled else dT / self.duty


class Disturbance:
    """로트 시각 t 의 (T_wall, x_imp, p). 벽 온도는 켬·끔 구간마다 정확한 지수해."""

    def __init__(self, sc: Scenario):
        self.sc = sc
        a_on, a_off = np.exp(-sc.T_p / sc.tau_T), np.exp(-sc.T_o / sc.tau_T)
        hi = sc.T_amb + sc.dT_on
        T = sc.T_amb
        self.T_start = []                       # 웨이퍼마다 켤 때의 벽 온도
        for _ in range(sc.n_wafers + 1):
            self.T_start.append(T)
            T_end_on = hi + (T - hi) * a_on
            T = sc.T_amb + (T_end_on - sc.T_amb) * a_off
        # 길든 주기 정상상태: 켤 때 온도 T* = 고정점, 켬 구간 평균을 기준 온도로 둔다
        Ts = (hi * (1 - a_on) * a_off + sc.T_amb * (1 - a_off)) / (1 - a_on * a_off)
        self.T_ss_start = Ts
        self.T_ref = hi + (Ts - hi) * (1 - a_on) * sc.tau_T / sc.T_p     # 켬 구간 시간 평균

    def T_wall(self, t: float) -> float:
        sc = self.sc
        i = min(int(t // sc.T_c), sc.n_wafers - 1)
        tau = t - i * sc.T_c
        T0 = self.T_start[i]
        hi = sc.T_amb + sc.dT_on
        if tau <= sc.T_p:
            return hi + (T0 - hi) * np.exp(-tau / sc.tau_T)
        T_end_on = hi + (T0 - hi) * np.exp(-sc.T_p / sc.tau_T)
        return sc.T_amb + (T_end_on - sc.T_amb) * np.exp(-(tau - sc.T_p) / sc.tau_T)

    def t_rf(self, t: float) -> float:
        sc = self.sc
        i = int(t // sc.T_c)
        return i * sc.T_p + min(t - i * sc.T_c, sc.T_p)

    def x_imp(self, t: float) -> float:
        sc = self.sc
        return sc.dist_scale * sc.x0 * np.exp(-self.t_rf(t) / sc.tau_x)

    def p(self, t: float) -> float:
        sc = self.sc
        i = int(t // sc.T_c)
        tau = t - i * sc.T_c
        sgn = 1.0 if i % 2 == 0 else -1.0
        step = sgn * sc.p_step * np.exp(-tau / sc.tau_p) if tau <= sc.T_p else 0.0
        return sc.p0 * (1.0 + step + sc.p_drift * np.sin(2 * np.pi * t / sc.p_period))

    def __call__(self, t: float) -> dict:
        return {"T_wall": self.T_wall(t), "x_imp": self.x_imp(t), "p_mtorr": self.p(t)}

    def seasoned(self) -> dict:
        return {"T_wall": self.T_ref, "x_imp": 0.0, "p_mtorr": self.sc.p0}


def ff_sensitivities(model_fn, P0: float, k0: float, T_ref: float) -> dict:
    """외란 피드포워드의 모델 감도 S_T [1/K], S_x [1/분율] (제어기 모델에서, docs/37 과 같은 차분)."""
    y0 = np.log(model_fn(P0, k0, T_wall=T_ref, x_imp=0.0))
    yT = np.log(model_fn(P0, k0, T_wall=T_ref - 10.0, x_imp=0.0))
    yx = np.log(model_fn(P0, k0, T_wall=T_ref, x_imp=0.005))
    return dict(S_T=(yT - y0) / -10.0, S_x=(yx - y0) / 0.005)


def make_ff(dist: Disturbance, sens: dict, K: np.ndarray, use_T=True, use_R=True, x_hat0=None, tau_hat=None):
    """Δu = −K̂⁻¹ [S_T (T_w − T_ref) + S_x x̂(t_RF)]. 벽 온도는 열전대 값, x̂ 는 지난 세정에서 배운 회복 곡선."""
    Kinv = np.linalg.inv(K)
    sc = dist.sc
    xh0 = sc.x0 if x_hat0 is None else x_hat0
    th = sc.tau_x if tau_hat is None else tau_hat

    def ff(t_lot: float):
        d = np.zeros(2)
        if use_T:
            d += sens["S_T"] * (dist.T_wall(t_lot) - dist.T_ref)
        if use_R:
            d += sens["S_x"] * xh0 * np.exp(-dist.t_rf(t_lot) / th)
        return -Kinv @ d
    return ff


MODES = {
    # 이름: (되먹임, 벽 온도 FF, 리셋 펄스 FF, 시작 식별)
    "레시피 고정": (False, False, False, False),
    "되먹임": (True, False, False, False),
    "되먹임 + 식별": (True, False, False, True),
    "되먹임 + 외란 FF": (True, True, True, False),
    "전체 (FF + 식별 + 되먹임)": (True, True, True, True),
}


def run_lot(plant, sc: Scenario, mode: str, K_table, sens: dict | None = None, P0: float = 250.0, k0: float = 1.0,
            s: LoopSettings = IDEAL, x_hat0=None, keep_trace: bool = True, sensor=None) -> dict:
    """로트 하나. plant 는 함수 (P, k, φ, **dist) → (n̄, ρ) (대리 모델) 또는 Config (직접 풀이)."""
    fb, use_T, use_R, ident = MODES[mode]
    dist = Disturbance(sc)
    seas = dist.seasoned()
    if callable(plant):
        y_star = np.array(plant(P0, k0, 0.0, **seas))
    else:
        from .coupled import solve_point
        sol = solve_point(plant.with_op(P_tot=P0, k=k0, **seas))
        y_star = np.array([sol.metrics.n_bar, sol.metrics.rho])
    K0 = K_table.K(P0, k0)
    if x_hat0 is None and sc.dist_scale == 0.0:
        x_hat0 = 0.0          # 세정이 없었던 로트(첫 웨이퍼 외란 없음): 리셋 펄스가 오지 않는다
    # 외란 크기 배율(dist_scale)이 1이 아니어도 리셋 펄스 피드포워드는 지난 세정에서 배운 기준 곡선(x0)을 그대로 쓴다
    ff_lot = make_ff(dist, sens, K0, use_T, use_R, x_hat0) if (use_T or use_R) else None
    P, k, lam = P0, k0, 1.0
    wafers, trace, ident_info = [], [], {}
    for i in range(sc.n_wafers):
        t0 = i * sc.T_c
        d_fn = (lambda t, t0=t0: dist(t0 + t))
        f_fn = (lambda t, t0=t0: ff_lot(t0 + t)) if ff_lot else None
        # 웨이퍼마다 다른 잡음 난수 (잡음 0 인 이상 진단 설정에서는 결과가 같다)
        si = replace(s, integral=fb, ident=(ident and i == 0), seed=s.seed * 1000 + i)
        run = simulate(plant, None, [], sc.T_p, si, dist=d_fn, ff=f_fn, r0=tuple(y_star), K_table=K_table,
                       start=(P, k, 0.0), lam_hat0=lam, sensor=sensor)
        if i == 0 and run.ident:
            ident_info = dict(run.ident)
        P, k, lam = run.final["P"], run.final["k_set"], run.final["lam_hat"]
        a = run.arrays()
        en, er = np.log(a["n_bar"] / y_star[0]), np.log(a["rho"] / y_star[1])
        w = np.ones_like(en); w[0] = w[-1] = 0.5            # 사다리꼴 평균
        Dn, Dr = float(np.sum(np.abs(en) * w) / np.sum(w)), float(np.sum(np.abs(er) * w) / np.sum(w))
        sn, sr = float(np.sum(en * w) / np.sum(w)), float(np.sum(er * w) / np.sum(w))
        out_n = float(np.sum(np.abs(en) > SPEC["n"]) * s.dt); out_r = float(np.sum(np.abs(er) > SPEC["rho"]) * s.dt)
        wafers.append(dict(wafer=i + 1, D_n=Dn, D_rho=Dr, mean_n=sn, mean_rho=sr,
                           max_n=float(np.max(np.abs(en))), max_rho=float(np.max(np.abs(er))),
                           out_n_s=out_n, out_rho_s=out_r,
                           pass_spec=bool(Dn <= SPEC["n"] and Dr <= SPEC["rho"]),
                           pass_target=bool(Dn <= TARGET["n"] and Dr <= TARGET["rho"]),
                           T_wall=dist.T_wall(t0), x_imp=dist.x_imp(t0), P_end=P, k_end=k))
        if keep_trace:
            for t_, a_, b_, P_, k_ in zip(a["t"], en, er, a["P"], a["k"]):
                trace.append((t0 + float(t_), i + 1, float(a_), float(b_), float(P_), float(k_)))
    n_fail = sum(not w["pass_spec"] for w in wafers)
    return dict(mode=mode, wafers=wafers, trace=trace, n_fail=n_fail,
                n_fail_target=sum(not w["pass_target"] for w in wafers),
                worst_D_n=max(w["D_n"] for w in wafers), worst_D_rho=max(w["D_rho"] for w in wafers),
                ident=ident_info, y_star=y_star, T_ref=dist.T_ref)
