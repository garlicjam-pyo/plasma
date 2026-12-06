"""문서 48: 기준 챔버를 Lee 2013 형상으로 바꾼 뒤, 기존 스크립트에 없는 작은 계산.

    PLASMA_FIG_SUB=geom48 python sim/geom48_tasks.py kappa      # 우리 챔버의 κ별 이득과 옮긴 λ (문서 40 3절과 같은 방법)
    PLASMA_FIG_SUB=geom48 python sim/geom48_tasks.py pressure   # 압력 감도, 압력·효율 외란 아래 K̂ 비, 전력만 되먹임 뒤 남는 ρ
    PLASMA_FIG_SUB=geom48 python sim/geom48_tasks.py height     # 반지름 28.25 cm 에서 높이 6·9.5·19 cm 비교 (높이 결정의 근거)
    PLASMA_FIG_SUB=geom48 python sim/geom48_tasks.py all

결과: figures/hybrid/geom48/tasks/. 같은 계산을 문서 48 첫 계산(팀 코일, 웨이퍼 위 1 cm, 300 W)과
문서 25–47 형상(R 21 cm, L 6 cm)으로도 해서 나란히 적는다.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hybrid import export  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from run_calibration33 import jacobian  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(HERE.parent) / "tasks"

KAPPAS = (1.0, 0.3, 0.1, 0.03, 0.01)
CTRL = 0.1                                   # 제어기 모델 κ 배수 (closed_loop.CTRL_KAPPA)
# 문서 40 2.4절: Kim 2013 측정 ÷ 그 측정을 재현한 모델의 남은 차이
RESID = {0.1: (1.01, 1.15), 0.01: (0.91, 1.03)}
RESID_PESS = (1.67, 1.80)                    # 그림 10 이 5 mTorr 라면


TEAM_COILS = dict(window=0.015, r_in=(0.075, 0.085), r_out=(0.1525, 0.1575), z_w=0.01)   # 문서 25–47 의 코일·창·관측 높이
TEAM_OP = dict(P_tot=300.0, R_coil_in=0.10, R_coil_out=0.15)


def geometries() -> dict:
    return {"Lee 2013 (Lee 코일, 기판면)": Config(),
            "문서 48 첫 계산 (팀 코일, 1 cm)": Config().with_geom(**TEAM_COILS).with_op(**TEAM_OP).with_num(Nr=81),
            "문서 25–47 (R 21, L 6)": Config().with_geom(R=0.21, L=0.06, **TEAM_COILS).with_op(**TEAM_OP).with_num(Nr=60, Nz_plasma=24)}


def _shape(J: np.ndarray) -> float:
    """n̄ 을 유지하면서 k 를 움직일 때의 ρ 이득 (문서 34·40 의 형상 감도)."""
    return float(J[1, 1] - J[1, 0] * J[0, 1] / J[0, 0])


def kappa() -> None:
    rows, lam = [], []
    for gname, g in geometries().items():
        sens = {}
        for ks in KAPPAS:
            cfg = g.with_op(p_mtorr=10.0).with_num(kappa_scale=ks)
            base = solve_point(cfg)
            J = jacobian(cfg, base)
            sens[ks] = (_shape(J), J)
            rows.append([gname, ks, round(base.metrics.rho, 4), round(base.metrics.n_bar / 1e16, 4),
                         *np.round(J.ravel(), 4), round(_shape(J), 4)])
            print(rows[-1], flush=True)
        s1, sc = sens[1.0][0], sens[CTRL][0]
        for ks in KAPPAS:
            rows_k = [r for r in rows if r[0] == gname and r[1] == ks][0]
            rows_k += [round(sens[ks][0] / s1, 3), round(sens[ks][0] / sc, 3)]
        # 옮긴 λ (실제 ÷ 모델): Kim 2013 을 재현한 κ(0.1–0.01) 의 우리 챔버 이득 × 남은 차이
        cen = [sens[k][0] / s1 * r for k, rr in RESID.items() for r in rr]
        pes = [sens[k][0] / s1 * r for k in RESID for r in RESID_PESS]
        lam.append([gname, "실제 챔버 중심", round(min(cen), 2), round(max(cen), 2),
                    round(min(cen) * s1 / sc, 2), round(max(cen) * s1 / sc, 2)])
        lam.append([gname, "실제 챔버 비관 (그림 10 이 5 mTorr)", round(min(pes), 2), round(max(pes), 2),
                    round(min(pes) * s1 / sc, 2), round(max(pes) * s1 / sc, 2)])
        lam.append([gname, "물리 플랜트 κ × 1 (COMSOL 예상)", 1.0, 1.0, round(s1 / sc, 3), round(s1 / sc, 3)])
        lam.append([gname, "물리 플랜트 κ × 0.01", round(sens[0.01][0] / s1, 3), round(sens[0.01][0] / s1, 3),
                    round(sens[0.01][0] / sc, 3), round(sens[0.01][0] / sc, 3)])
    export.write_csv(OUT / "kappa_gains.csv",
                     ["형상", "κ 배수", "ρ", "n̄ [1e16 m^-3]", "K_nP", "K_nk", "K_ρP", "K_ρk", "형상 감도",
                      "κ × 1 대비", "제어기 모델(κ × 0.1) 대비"], rows)
    export.write_csv(OUT / "lambda_transfer.csv",
                     ["형상", "경우", "λ_k (κ × 1 모델 기준) 하한", "상한", "λ_k (제어기 모델 κ × 0.1 기준) 하한", "상한"], lam)
    for r in lam:
        print(r)


def pressure() -> None:
    """기준점(250 W, k = 1)에서 압력·효율 외란의 영향과 그 아래의 K̂."""
    rows, kr = [], []
    for gname, g in geometries().items():
        for ks in (1.0, 0.1, 0.01):
            cfg = g.with_num(kappa_scale=ks)
            base = solve_point(cfg)
            K0 = jacobian(cfg, base)
            y0 = np.log([base.metrics.n_bar, base.metrics.rho])
            # 압력 로그 감도 (중심 차분 ±5 %)
            yp = [np.log([s.metrics.n_bar, s.metrics.rho]) for s in
                  (solve_point(cfg.with_op(p_mtorr=10.0 * np.exp(h)), guess=base.state) for h in (0.05, -0.05))]
            dp = (yp[0] - yp[1]) / 0.1
            c = -K0[1, 0] / K0[0, 0]
            for name, op in (("압력 +10 %", dict(p_mtorr=11.0)), ("압력 −10 %", dict(p_mtorr=9.0)),
                             ("두 코일 공통 효율 −20 %", dict(eta_match=0.8))):
                c2 = cfg.with_op(**op)
                b2 = solve_point(c2, guess=base.state)
                K = jacobian(c2, b2)
                d = np.log([b2.metrics.n_bar, b2.metrics.rho]) - y0
                # 전력만 되먹임: n̄ 을 되돌리는 전력 이동이 ρ 를 K_ρP/K_nP 만큼 같이 옮긴다 (플랜트 자신의 이득으로)
                resid = d[1] + c * d[0]
                kr.append([gname, ks, name, *np.round(100 * d, 3), round(100 * resid, 3),
                           *np.round((K / K0).ravel(), 3)])
                print(kr[-1], flush=True)
            rows.append([gname, ks, *np.round(dp, 4), *np.round(K0.ravel(), 4), round(c, 4)])
            print(rows[-1], flush=True)
    export.write_csv(OUT / "pressure_sensitivity.csv",
                     ["형상", "플랜트 κ", "d ln n̄ / d ln p", "d ln ρ / d ln p", "K_nP", "K_nk", "K_ρP", "K_ρk", "−K_ρP / K_nP"], rows)
    export.write_csv(OUT / "gains_under_disturbance.csv",
                     ["형상", "플랜트 κ", "외란", "Δ ln n̄ [%]", "Δ ln ρ [%]", "전력만 되먹임 뒤 남는 ρ [%]",
                      "비_nP", "비_nk", "비_ρP", "비_ρk"], kr)


def height() -> None:
    """반지름 28.25 cm 에서 높이 L 만 바꿀 때 (6, 9.5, 19 cm): 이득, k 범위의 ρ, 1D 축소 오차. 높이 결정(19 대 9.5)의 근거."""
    from hybrid.control import control_jacobian
    from hybrid.validate import solve_pair
    rows = []
    for L in (0.06, 0.095, 0.19):
        g = Config().with_geom(L=L).with_num(Nz_plasma=max(24, int(round(L / 0.004))))
        for ks in (1.0, 0.1, 0.01):
            c = g.with_num(kappa_scale=ks)
            jc = control_jacobian(c)
            J = jc.J_norm
            r = [solve_point(c.with_op(k=k)).metrics.rho for k in (0.4, 2.5)]
            e = [np.nan, np.nan, np.nan]
            if ks == 1.0:
                s1, s2 = solve_pair(c)
                e = [s1.metrics.n_bar / s2.metrics.n_bar - 1, s1.metrics.rho / s2.metrics.rho - 1,
                     float(np.max(np.ptp(s2.state.Te, axis=0)))]
            rows.append([round(100 * L, 1), ks, round(jc.base.metrics.rho, 4), *np.round(J[:, :2].ravel(), 4),
                         round(float(jc.shape_gain["k"]), 4), round(float(jc.condition), 3), round(r[0], 3), round(r[1], 3),
                         round(100 * e[0], 2), round(100 * e[1], 2), round(e[2], 3)])
            print(rows[-1], flush=True)
    export.write_csv(OUT / "height.csv",
                     ["L [cm]", "κ 배수", "ρ (k = 1)", "K_nP", "K_nk", "K_ρP", "K_ρk", "형상 감도", "조건수", "ρ (k = 0.4)", "ρ (k = 2.5)",
                      "1D−2D n̄ [%]", "1D−2D ρ [%]", "2D T_e z 차 [V]"], rows)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd in ("kappa", "all"):
        kappa()
    if cmd in ("pressure", "all"):
        pressure()
    if cmd in ("height", "all"):
        height()
    print("저장:", OUT)
