"""외란 크기 추정: 압력, 기체 온도, 전력 전달 효율이 기준점의 n̄_w, ρ 를 얼마나 움직이는가 (docs/35).

    python sim/run_disturbance35.py      # figures/hybrid/disturbance35/sensitivity.csv (수 초)

기준점: 10 mTorr, 300 W, k = 1 (GUI 기본값). 모든 외란은 다른 입력을 고정한 채 하나씩 바꾼다.
기체 온도는 두 가지로 본다.
  - 현재 모델: n_g = p / (k T_g) 만 바뀌고, 이온 평균 자유 경로는 λ_i = 1/(330 p) (300 K 기준 압력 식) 그대로
  - 이동도 일관: λ_i ∝ 1/n_g ∝ T_g / p 가 되도록 이온 이동도에 T_g/300 을 곱함(mobility_scale)
  같은 압력에서 기체가 식으면 중성 밀도가 늘어 이온 이동도가 줄어야 하므로 두 번째가 물리적으로 맞다.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "disturbance35"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = Config().with_op(p_mtorr=10)
    base = solve_point(cfg)

    def resp(c):
        s = solve_point(c, guess=base.state)
        return s.metrics.n_bar / base.metrics.n_bar - 1, s.metrics.rho / base.metrics.rho - 1, s.converged

    rows = []
    for dp in (-0.10, -0.05, 0.05, 0.10):
        rows.append(("압력", "p", dp, *resp(cfg.with_op(p_mtorr=10 * (1 + dp)))))
    for T in (270, 330, 360):
        rows.append(("기체 온도, 현재 모델", "T_gas", T / 300 - 1, *resp(cfg.with_op(T_gas=T))))
        rows.append(("기체 온도, 이동도 일관", "T_gas", T / 300 - 1, *resp(cfg.with_op(T_gas=T).with_num(mobility_scale=T / 300))))
    for e in (0.95, 0.90):
        rows.append(("전력 전달 효율", "eta_match", e - 1, *resp(cfg.with_op(eta_match=e))))
    df = pd.DataFrame(rows, columns=["disturbance", "parameter", "relative_change", "d_n_bar", "d_rho", "converged"])
    df.to_csv(OUT / "sensitivity.csv", index=False, float_format="%.5g")
    print(df.round(4).to_string())


if __name__ == "__main__":
    main()
