"""Lee, Lee, Kim, Chung (2013) 실험과 하이브리드(국소 맥스웰리안) 모델의 비교 (docs/34).

참고: H.-J. Lee, H.-C. Lee, Y.-C. Kim and C.-W. Chung, Plasma Sources Sci. Technol. 22, 032002 (2013),
      doi:10.1088/0963-0252/22/3/032002
      "Control of plasma density distribution via wireless power transfer in an inductively coupled plasma"

논문 조건
  챔버: 안지름 56.5 cm(R = 28.25 cm), 길이 19 cm, 위쪽 석영 창 2 cm, 측벽 접지. Ar 30 sccm, 13.56 MHz, 250 W.
  구동 안테나: 지름 14 cm 한 턴 평면(반지름 7 cm). 수동 공진 안테나: 지름 28 cm 한 턴(반지름 14 cm) + 가변 C 30–250 pF.
  회로값(식 1–3, 계산값): R1 = 0.025 Ω, R2 = 0.0533 Ω, L1 = 0.322 µH, L2 = 0.762 µH, M = 0.0725 µH.
    논문 본문은 L1 = 32.2 µH, L2 = 76.2 µH, M = 7.25 µH 로 적었지만 단위 오기다. 13.56 MHz 에서 180 pF 와
    공진하려면 L2 = 0.765 µH 여야 하고(그림 3 의 공진이 180 pF), 반지름 7·14 cm 동평면 고리의 상호 인덕턴스는
    정확한 식(타원 적분)으로 0.077 µH 다.
  측정: 웨이퍼형 부유 탐침 배열(지름 30 cm, 탐침 29개). 높이는 논문에 없다.
    그림 6: 10·20 mTorr, C = 70·170·230 pF 의 2D 지도. 그림 7: 20 mTorr, C = 140·160·170 pF 의 지름 단면.
    170 pF 가 플라즈마가 있을 때의 공진(가장자리 최대), 160 pF 가 전이(두 안테나가 함께 가열), 140·70·230 pF 는 비공진.

모델에 맞춘 방법 (팀 결정, 2026-12-05)
  - 형상: R = 28.25 cm, L = 19 cm, 창 2 cm, 코일 반지름 7 cm·14 cm 한 턴씩. 창 위 코일 높이는 논문에 없어
    모델 기본값(창 위 0.5 cm)을 쓴다. 금속 경계는 모델 기본(측벽 r = R, 코일 위 6 cm 덮개).
  - 격자: Nr = 88, Nz_plasma = 48 (셀 3.2 mm × 4.0 mm, 문서 32 의 Kim 챔버와 같은 크기).
  - 전력: 총 250 W = 플라즈마 흡수 + I1² R1 / 2 + I2² R2 / 2 (논문 계산값 R1, R2). 정합기 손실은 0 으로 둔다.
  - 단면: 챔버 가운데 높이 z = 9.5 cm. 반경 1D 수송(코사인 축 모드)에서는 분포 모양이 높이에 무관하고
    절대값만 높이에 따라 달라진다.
  - 수동 코일: 단자 전압이 0 인 조건 Z21 I1 + (Z22 + jX_ext) I2 = 0 을 플라즈마와 자기일관으로 푼다.
    a2 = I2 / I1 = −Z21 / (Z22 + jX_ext). Z 는 플라즈마를 포함한 모델의 2×2 임피던스(코일 저항 R1, R2 포함).
    X_ext(C) = X_off − 1/(ωC). X_off 는 C = 170 pF 에서 수동 루프의 리액턴스가 0(공진)이 되도록 한 번 정한다.
    X_off 는 모델 자기 인덕턴스의 격자 의존성, 실제 L2, 기생 용량을 한데 흡수하는 보정값이다.
    나머지 C 는 이 기준에서 벗어난 정도(1/(ωC) 차이)로 예측한다.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .config import Config
from .coupled import Solution, solve_point
from .em_field import EMSolver
from .state import Grid, PlasmaState

R1 = 0.025               # 구동 안테나 저항 [Ω] (논문 식 1 계산값)
R2 = 0.0533              # 수동 안테나 저항 [Ω]
L2_PAPER = 0.762e-6      # 수동 안테나 인덕턴스 [H] (논문 76.2 µH 는 단위 오기)
M_PAPER = 0.0725e-6      # 상호 인덕턴스 [H] (논문 7.25 µH 는 단위 오기)
C_RES = 170e-12          # 플라즈마가 있을 때의 공진 커패시턴스 [F] (그림 6·7)
P_IN = 250.0             # 총 전력 [W]
Z_PROBE = 0.095          # 단면 높이 [m] (챔버 가운데, 팀 결정)


def base_config(p_mtorr: float, kappa: str = "fluid", Nr: int = 88, Nz_plasma: int = 48) -> Config:
    cfg = Config().with_geom(R=0.2825, L=0.19, window=0.02, coil_gap=0.005, r_in=(0.07,), r_out=(0.14,),
                             R_w=0.15, z_w=Z_PROBE)
    cfg = cfg.with_num(Nr=Nr, Nz_plasma=Nz_plasma, kappa_model=kappa)
    return cfg.with_op(p_mtorr=p_mtorr, P_tot=P_IN, coil_mode="dual", R_coil_in=R1, R_coil_out=R2)


def vacuum_impedance(cfg: Config) -> np.ndarray:
    g = Grid(cfg)
    st = PlasmaState(np.full(g.Nr, 1e6), np.full(g.Nr, 3.0))
    return EMSolver(g, cfg).solve_unit(st).Z_port


def probe_cut(sol: Solution, z: float = Z_PROBE) -> dict:
    """단면의 n_e [cm^-3], T_e [V] (반경은 mm)."""
    zz = np.array([z])
    return dict(r_mm=sol.grid.r * 1000, n_cm3=sol.state.ne_rz(zz, sol.cfg)[0] / 1e6, Te=sol.state.Te_rz(zz)[0])


@dataclass
class PassiveResult:
    sol: Solution
    C: float                # 가변 커패시턴스 [F] (공진 맞춤 때는 C_RES)
    X_ext: float            # 수동 루프에 더한 리액턴스 [Ω]
    a2: complex             # I2 / I1
    X_loop: float           # Im(Z22) + X_ext [Ω]. 0 이면 공진
    P_plasma: float         # [W]
    P_R1: float
    P_R2: float
    iters: int
    converged: bool
    history: list


def _blend(a_old: complex, a_new: complex, w: float) -> complex:
    """복소 전류비를 로그 크기와 위상으로 섞는다(위상은 가까운 쪽으로 감는다)."""
    if abs(a_old) < 1e-12:
        return a_new
    if abs(a_new) < 1e-12:
        return a_old * (1 - w)
    dphi = np.angle(a_new / a_old)
    return np.exp((1 - w) * np.log(abs(a_old)) + w * np.log(abs(a_new))) * np.exp(1j * (np.angle(a_old) + w * dphi))


def _finish(sol, C, X_ext, a2, it, conv, hist) -> PassiveResult:
    Z = sol.unit.Z_port
    I0 = sol.heating.I0
    return PassiveResult(sol, C, X_ext, a2, float(np.imag(Z[1, 1]) + X_ext), sol.heating.P_abs,
                         0.5 * I0**2 * R1, 0.5 * I0**2 * abs(a2)**2 * R2, it, conv, hist)


def solve_passive(cfg: Config, X_ext: float | None, C: float = np.nan, a2_0: complex = 0.0, guess=None,
                  relax: float = 0.5, tol: float = 1e-6, max_iter: int = 150) -> PassiveResult:
    """수동 코일 전류비 a2 를 플라즈마와 자기일관으로 푼다.

    X_ext = None 이면 공진 조건(수동 루프 리액턴스 0)으로 푼다: a2 = −Z21 / Re(Z22).
    """
    a2, hist, conv = complex(a2_0), [], False
    for it in range(max_iter):
        sol = solve_point(cfg.with_op(k=abs(a2), phi=float(np.angle(a2))), guess=guess)
        guess = sol.state
        Z = sol.unit.Z_port
        Xe = -float(np.imag(Z[1, 1])) if X_ext is None else X_ext
        a_new = -Z[1, 0] / (Z[1, 1] + 1j * Xe)
        hist.append(dict(it=it, k=abs(a2), phi_deg=float(np.degrees(np.angle(a2))), k_target=abs(a_new),
                         phi_target_deg=float(np.degrees(np.angle(a_new))), P_plasma=sol.heating.P_abs))
        a_next = _blend(a2, a_new, relax)
        done = abs(a_next - a2) <= tol * max(1.0, abs(a2))
        a2 = a_next
        if done:
            conv = True
            break
    sol = solve_point(cfg.with_op(k=abs(a2), phi=float(np.angle(a2))), guess=guess)
    Xe = -float(np.imag(sol.unit.Z_port[1, 1])) if X_ext is None else X_ext
    return _finish(sol, C, Xe, a2, it + 1, conv, hist)


def calibrate(cfg: Config, guess=None) -> tuple[PassiveResult, float]:
    """C = 170 pF 를 공진으로 놓고 X_off 를 정한다. 반환: (공진 해, X_off)."""
    res = solve_passive(cfg, None, C=C_RES, guess=guess)
    X_off = res.X_ext + 1.0 / (cfg.op.omega * C_RES)
    return res, X_off


def x_ext(C: float, X_off: float, omega: float) -> float:
    return X_off - 1.0 / (omega * C)


def compare(meas_r, meas_v, model_r, model_v) -> dict:
    """측정 위치에서 모델을 보간해 로그 비로 비교."""
    mv = np.interp(meas_r, model_r, model_v)
    lr = np.log(mv / meas_v)
    return dict(ratio_geo=float(np.exp(lr.mean())),
                shape_rms_pct=float(100 * (np.exp(np.sqrt(np.mean((lr - lr.mean())**2))) - 1)),
                ratio_min=float(np.exp(lr.min())), ratio_max=float(np.exp(lr.max())))
