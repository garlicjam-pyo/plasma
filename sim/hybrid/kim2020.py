"""Kim & Chung (2020) 실측과 하이브리드(국소 맥스웰리안) 모델의 비교.

참고: J.-H. Kim and C.-W. Chung, Phys. Plasmas 27, 063511 (2020), doi:10.1063/5.0006698
      "Effect of electron kinetics on plasma density in inductively coupled plasmas using a passive resonant antenna"

논문 조건 (2절)
  챔버 반지름 19 cm, 길이 10 cm, Ar, 13.56 MHz
  구동 안테나: 반지름 9.5 cm 한 턴.  수동 공진 안테나: 반지름 17.5 cm 한 턴, 약 1 µH, 진공 가변 커패시터
  랭뮤어 프로브: 창(위쪽) 아래 4 cm 높이에서 반경 방향으로 이동 → 모델에서는 바닥에서 z = 6 cm 단면
  R1 = 0.23 Ω (구동 안테나 + 정합 회로), 측정 전류 I1 (실효값), η = (P_in − I1² R1) / P_in
  수동 안테나 저항 R2 ≈ 0.03 Ω

모델에 맞춘 방법
  - 형상: R = 19 cm, L = 10 cm, 안쪽 코일 9.5 cm 한 턴, 바깥 코일 17.5 cm 한 턴.
    창 두께와 코일 높이는 논문에 없어 모델 기본값(1.5 cm, 창 위 0.5 cm)을 쓰고 민감도를 따로 본다.
    금속 경계는 r = 19 cm 에서 코일 영역까지 그대로 둔다(팀 결정, 2026-12-05).
  - 전력: 측정 흡수 전력 P_abs = P_in − I1² R1 을 포트 전력으로 넣고 구동 코일 저항은 0 으로 둔다.
    회로 검산은 P_in 과 R_coil_in = R1 로 따로 돌려 모델이 예측하는 I1 과 η 를 본다.
  - 비공진: 수동 안테나 전류 0 (k = 0). 비공진 때의 커패시턴스가 논문에 없어서다.
  - 공진: 바깥 코일을 (k, φ) 로 구동하되, 그 값을 측정에서 역산한다(팀 결정, 2026-12-05).
      조건 1 (무전원): 수동 코일 단자로 들어가는 유효 전력이 0. 코일 저항 R2 는 Z22 에 들어 있다.
                      Re[(Z21 + Z22 a2) a2*] = 0,  a2 = k e^{jφ} = I2 / I1
      조건 2 (부하비): 플라즈마가 흡수하는 전력을 구동 전류로 나눈 등가 저항의 공진/비공진 비가 측정과 같다.
                      R_pl,eq = aᴴ R_pl a (a = [1, a2]),  R_pl,eq,res / R_pl,eq,non = (P_abs/I1²)_res / (P_abs/I1²)_non
                      수동 코일 저항 손실(k² R2)은 넣지 않는다. 논문이 R2 항을 무시할 만하다고 했고,
                      넣으면 플라즈마가 꺼진 채 R2 손실만으로 부하비를 맞추는 가짜 해가 생긴다(1 mTorr 에서 확인).
    비(比)로 맞추는 이유: 모델의 결합 저항 절대값이 측정보다 수 배–수십 배 작아(충돌 가열만 있음),
    절대값으로 맞추면 k 가 물리적으로 의미 없는 값이 된다. 비는 그 공통 오차를 상쇄한다.
    두 근(공진점 양쪽) 가운데 수동 루프가 용량성(Im(Z22 + jX_C) < 0)인 쪽을 고른다.
    진공에서 맞춘 C 에 플라즈마가 들어오면 루프 인덕턴스가 줄어 용량성 쪽으로 어긋나기 때문이다.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import Config
from .coupled import Solution, solve_point
from .state import Grid, PlasmaState
from .em_field import EMSolver

R1 = 0.23            # 구동 안테나 + 정합 회로 저항 [Ω] (논문 3절)
R2 = 0.03            # 수동 안테나 저항 [Ω]
Z_PROBE = 0.06       # 프로브 높이: 바닥에서 6 cm (창 아래 4 cm) [m]

# 측정 회로 값: (P_in [W], p [mTorr]) → I1 실효값 [A] (비공진, 공진).
# 150 W·50 mTorr 는 I1 대신 η 만 있다(0.93 → 0.98): I1 = sqrt((1 − η) P_in / R1).
CIRCUIT = {
    (50, 1): (5.9, 2.0),
    (50, 50): (4.5, 2.0),
    (150, 1): (8.5, 4.0),
    (150, 50): (np.sqrt(0.07 * 150 / R1), np.sqrt(0.02 * 150 / R1)),
}


def base_config(window: float = 0.015, coil_gap: float = 0.005) -> Config:
    """논문 챔버 형상. 평가 영역(r_c, r_1, r_2, R_w)은 우리 지표 정의를 그대로 쓴다."""
    return Config().with_geom(R=0.19, L=0.10, window=window, coil_gap=coil_gap,
                              r_in=(0.095,), r_out=(0.175,), R_w=0.15, z_w=Z_PROBE)


def measured_power(P_in: float, p: float, case: str) -> dict:
    """측정에서 구한 흡수 전력, 등가 부하 저항, 효율."""
    I_non, I_res = CIRCUIT[(P_in, p)]
    I1 = I_non if case == "non-resonance" else I_res
    P_abs = P_in - I1**2 * R1
    return dict(I1=I1, P_abs=P_abs, R_eq=P_abs / I1**2, eta=P_abs / P_in)


def probe_cut(sol: Solution, z: float = Z_PROBE) -> dict:
    """프로브 높이 단면의 n_e [cm^-3], T_e [V] (반경은 cm)."""
    zz = np.array([z])
    return dict(r_cm=sol.grid.r * 100, n_cm3=sol.state.ne_rz(zz, sol.cfg)[0] / 1e6,
                Te=sol.state.Te_rz(zz)[0])


def vacuum_impedance(cfg: Config) -> np.ndarray:
    """플라즈마가 없을 때의 2×2 포트 임피던스 [Ω] (코일 저항 포함)."""
    g = Grid(cfg)
    st = PlasmaState(np.full(g.Nr, 1e6), np.full(g.Nr, 3.0))
    return EMSolver(g, cfg).solve_unit(st).Z_port


def solve_nonres(cfg: Config, P_in: float, p: float, circuit: bool = False, guess=None) -> Solution:
    """비공진: 구동 코일만 (k = 0). circuit=True 이면 P_in 과 R1 로 회로까지 푼다."""
    m = measured_power(P_in, p, "non-resonance")
    if circuit:
        c = cfg.with_op(p_mtorr=p, P_tot=P_in, coil_mode="single_inner", R_coil_in=R1, R_coil_out=0.0)
    else:
        c = cfg.with_op(p_mtorr=p, P_tot=m["P_abs"], coil_mode="single_inner", R_coil_in=0.0, R_coil_out=0.0)
    return solve_point(c, guess=guess)


def _roots(Z: np.ndarray, Rpl: np.ndarray, target: float):
    """무전원 조건 위에서 aᴴ R_pl a = target 인 φ 와 그때의 k, 루프 리액턴스를 찾는다.

    반환: (근 목록, 무전원 조건 위에서 닿을 수 있는 최대 플라즈마 등가 저항, 그때의 근)
    """
    phi = np.radians(np.linspace(-180.0, 180.0, 72001))
    k = -np.real(Z[1, 0] * np.exp(-1j * phi)) / np.real(Z[1, 1])
    ok = k > 0
    a2 = k * np.exp(1j * phi)
    Req = np.real(Rpl[0, 0] + 2 * np.real(Rpl[0, 1] * a2) + Rpl[1, 1] * np.abs(a2) ** 2)
    f = np.where(ok, Req - target, np.nan)

    def info(ph_):
        kk = -np.real(Z[1, 0] * np.exp(-1j * ph_)) / np.real(Z[1, 1])
        Ztot = -Z[1, 0] / (kk * np.exp(1j * ph_))               # Z22 + jX_C
        return dict(k=float(kk), phi=float(ph_), X_loop=float(np.imag(Ztot)),
                    X_C=float(np.imag(Ztot) - np.imag(Z[1, 1])))
    out = []
    for i in np.where(ok[:-1] & ok[1:] & (np.sign(f[:-1]) != np.sign(f[1:])))[0]:
        t = f[i] / (f[i] - f[i + 1])
        out.append(info(phi[i] + t * (phi[i + 1] - phi[i])))
    i_max = int(np.nanargmax(np.where(ok, Req, np.nan)))
    return out, float(Req[i_max]), info(phi[i_max])


@dataclass
class ResonanceFit:
    sol: Solution
    k: float
    phi: float
    X_C: float              # 수동 루프에 달린 커패시터의 리액턴스 [Ω] (음수)
    C_implied: float        # 그 리액턴스에 해당하는 커패시턴스 [F]
    R_eq_target: float      # 모델 단위의 목표 등가 저항 [Ω]
    R_eq_model: float
    passive_power: float    # 수동 코일 단자 유효 전력 [W] (0 이어야 함)
    reachable: bool         # 측정 부하비에 닿았는가. 못 닿으면 플라즈마 흡수가 최대인 (k, φ) 를 쓴다
    R_eq_max: float         # 무전원 조건 위에서 모델이 낼 수 있는 최대 플라즈마 등가 저항 [Ω]
    P_R2: float             # 수동 코일 저항 손실 [W]
    history: list


def _pick(Z, Rpl, target):
    roots, Rmax, at_max = _roots(Z, Rpl, target)
    cap = [r for r in roots if r["X_loop"] < 0]
    return (cap[0], True, Rmax) if cap else (at_max, False, Rmax)


def solve_resonance(cfg: Config, P_in: float, p: float, non: Solution, max_iter: int = 80,
                    relax: float = 0.5, tol: float = 1e-5, r2: float = R2, stop_unreachable: int | None = None) -> ResonanceFit:
    """공진: 측정 부하비와 무전원 조건으로 (k, φ) 를 역산하며 플라즈마와 자기일관으로 푼다.

    r2: 수동 코일 저항 [Ω]. 기본은 논문의 0.03 Ω. 0 에 가깝게 주면 손실 없는 수동 코일(진단용)이다.
    stop_unreachable: 이 횟수만큼 연속으로 목표 밖이면 멈춘다(계산 시간 절약, docs/33). None 이면 끝까지 반복(docs/32).
    """
    m_non = measured_power(P_in, p, "non-resonance")
    m_res = measured_power(P_in, p, "resonance")
    ratio = m_res["R_eq"] / m_non["R_eq"]
    target = ratio * float(np.real(non.unit.R_pl[0, 0]))
    c0 = cfg.with_op(p_mtorr=p, P_tot=m_res["P_abs"], coil_mode="dual", R_coil_in=0.0, R_coil_out=r2)
    # 출발점: 비공진 해의 장으로 역산
    Z = non.unit.Z_port.copy(); Z[0, 0] -= non.cfg.op.R_coil_in; Z[1, 1] += r2 - non.cfg.op.R_coil_out
    r, _, _ = _pick(Z, non.unit.R_pl, target)
    k, phi = r["k"], r["phi"]
    guess, hist, miss = non.state, [], 0
    for it in range(max_iter):
        sol = solve_point(c0.with_op(k=k, phi=phi), guess=guess)
        guess = sol.state
        r, reach, Rmax = _pick(sol.unit.Z_port, sol.unit.R_pl, target)
        k_new = np.exp((1 - relax) * np.log(k) + relax * np.log(r["k"]))
        phi_new = phi + relax * (r["phi"] - phi)
        hist.append(dict(it=it, k=k, phi_deg=np.degrees(phi), k_target=r["k"], phi_target_deg=np.degrees(r["phi"]), reachable=reach))
        done = abs(np.log(k_new / k)) < tol and abs(phi_new - phi) < tol
        k, phi = k_new, phi_new
        miss = 0 if reach else miss + 1
        if done or (stop_unreachable and miss >= stop_unreachable):
            break
    sol = solve_point(c0.with_op(k=k, phi=phi), guess=guess)
    Z = sol.unit.Z_port
    a2 = k * np.exp(1j * phi)
    I = sol.heating.I0 * np.array([1.0, a2])
    V = Z @ I
    P2 = 0.5 * float(np.real(V[1] * np.conj(I[1])))
    r, reach, Rmax = _pick(Z, sol.unit.R_pl, target)
    a = np.array([1.0, a2])
    Rpl_eq = float(np.real(np.conj(a) @ sol.unit.R_pl @ a))
    return ResonanceFit(sol, k, phi, r["X_C"], -1.0 / (cfg.op.omega * r["X_C"]), target, Rpl_eq, P2,
                        reach, Rmax, 0.5 * sol.heating.I0**2 * k**2 * r2, hist)


def compare(meas_r, meas_v, model_r, model_v, log: bool = True) -> dict:
    """측정점 위치에서 모델을 보간해 비교. 밀도는 로그 비, 온도는 차로 본다."""
    mv = np.interp(meas_r, model_r, model_v)
    if log:
        lr = np.log(mv / meas_v)
        return dict(ratio_geo=float(np.exp(lr.mean())), shape_rms_pct=float(100 * (np.exp(np.sqrt(np.mean((lr - lr.mean())**2))) - 1)),
                    ratio_min=float(np.exp(lr.min())), ratio_max=float(np.exp(lr.max())),
                    r_peak_meas=float(meas_r[np.argmax(meas_v)]), r_peak_model=float(meas_r[np.argmax(mv)]),
                    edge_center_meas=float(meas_v[-1] / meas_v[0]), edge_center_model=float(mv[-1] / mv[0]))
    d = mv - meas_v
    return dict(mean_diff=float(d.mean()), rms_diff=float(np.sqrt(np.mean(d**2))),
                range_meas=float(meas_v.max() - meas_v.min()), range_model=float(mv.max() - mv.min()),
                r_peak_meas=float(meas_r[np.argmax(meas_v)]), r_peak_model=float(meas_r[np.argmax(mv)]))
