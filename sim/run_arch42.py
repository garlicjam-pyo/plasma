"""아키텍처 점검용 계산 두 가지 (docs/42).

    python sim/run_arch42.py        # figures/hybrid/arch42/ 에 CSV (약 1분)

1. 외란 상태에서의 플랜트 이득. 고정 K̂ 하나로 외란 아래에서도 버틸 수 있는지 본다.
   기준점(10 mTorr, 300 W, k = 1)과 압력 ±10 %, 첫 웨이퍼 시작 상태(벽 300 K, 불순물 1 %)의 2×2 이득을
   플랜트 κ × 1(물리 기본)과 κ × 0.1(보정, 실제 챔버 쪽)에서 구하고, 기준점 이득에 대한 비를 낸다.
2. 되먹임이 없을 때(레시피 고정) 첫 웨이퍼 효과의 오차와 규격 밖 시간 (준정적).
   외란은 문서 37 과 같다: T_w(t) = 330 − 30·e^(−t/1200 s) K, x(t) = 1 %·e^(−t/100 s).
   플라즈마는 µs 단위로 정착하므로 각 시각의 정상상태를 그대로 쓴다. 0–1500 s 를 5 s 간격으로 푼다.
   규격은 문서 31 의 제안값: ρ ±2 %(R1), n̄ ±1 %(R2).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.control import control_jacobian  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "arch42"
T_REF, DT_W, X0, TAU_T, TAU_X = 330.0, 30.0, 0.01, 1200.0, 100.0
STATES = {"기준": {}, "압력 +10 %": dict(p_mtorr=11.0), "압력 −10 %": dict(p_mtorr=9.0),
          "첫 웨이퍼 시작 (벽 300 K, 불순물 1 %)": dict(T_wall=300.0, x_imp=0.01)}


def gains() -> list:
    rows = []
    for ks in (1.0, 0.1):
        base = Config().with_num(kappa_scale=ks).with_op(T_wall=T_REF)
        K0 = control_jacobian(base).J_norm[:, :2]
        for name, op in STATES.items():
            K = control_jacobian(base.with_op(**op)).J_norm[:, :2]
            r = K / K0
            rows.append([ks, name, *np.round(K.ravel(), 4), *np.round(r.ravel(), 3)])
            print(rows[-1], flush=True)
    return rows


def open_loop() -> tuple[list, list]:
    t = np.arange(0.0, 1500.0 + 1e-9, 5.0)
    rows, summ = [], []
    for ks in (1.0, 0.1):
        plant = Config().with_num(kappa_scale=ks)
        nom = solve_point(plant.with_op(T_wall=T_REF))
        n0, r0 = nom.metrics.n_bar, nom.metrics.rho
        guess, en, er = nom.state, [], []
        for ti in t:
            s = solve_point(plant.with_op(T_wall=T_REF - DT_W * np.exp(-ti / TAU_T), x_imp=X0 * np.exp(-ti / TAU_X)), guess=guess)
            guess = s.state
            en.append(100 * (s.metrics.n_bar / n0 - 1)); er.append(100 * (s.metrics.rho / r0 - 1))
            rows.append([ks, ti, round(en[-1], 3), round(er[-1], 3)])
        en, er = np.array(en), np.array(er)
        out_n = t[np.abs(en) > 1.0]; out_r = t[np.abs(er) > 2.0]
        summ.append([ks, round(en[0], 2), round(er[0], 2), float(out_n.max() + 5) if out_n.size else 0.0,
                     float(out_r.max() + 5) if out_r.size else 0.0])
        print(summ[-1], flush=True)
    return rows, summ


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    export.write_csv(OUT / "gains_under_disturbance.csv",
                     ["플랜트 κ", "상태", "K_nP", "K_nk", "K_ρP", "K_ρk", "비_nP", "비_nk", "비_ρP", "비_ρk"], gains())
    rows, summ = open_loop()
    export.write_csv(OUT / "open_loop_first_wafer.csv", ["플랜트 κ", "t [s]", "n̄ 오차 [%]", "ρ 오차 [%]"], rows)
    export.write_csv(OUT / "open_loop_summary.csv", ["플랜트 κ", "시작 n̄ 오차 [%]", "시작 ρ 오차 [%]",
                                                     "n̄ ±1 % 밖 마지막 시각 [s]", "ρ ±2 % 밖 마지막 시각 [s]"], summ)
    print("저장:", OUT)


if __name__ == "__main__":
    main()
