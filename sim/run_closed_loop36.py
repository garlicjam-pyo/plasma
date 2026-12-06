"""λ 상한을 약 2로 넓혔을 때의 폐루프 점검 (docs/36 1부, docs/34 6절 3항).

    python sim/run_closed_loop36.py      # figures/hybrid/closed_loop36/ 에 표와 그림 저장

문서 34는 Lee 등(2013) 측정이 모델보다 국소적인 플라즈마를 가리킨다는 점에서, 실제 형상 이득이
모델의 최대 약 2배(λ ≈ 1.75–1.94)일 수 있다고 보았다. 문서 30의 권장 설계(g = 0.5, α_ρ = 0.66)와
피드포워드만 낮춘 설계(α_ρ = 0.5)를 그 플랜트에서 돌려 넘침을 확인한다.

  - 플랜트: 기준 챔버(10 mTorr, 300 W, k = 1, φ = 0)의 열전도 배수 kappa_scale 3, 1, 0.1, 0.03
            (형상 이득 비 0.56(문서 30), 1, 1.75, 1.94(문서 34의 our_chamber_kappa.csv))
  - 제어기 모델: 기본 모델(유체 κ)
  - 계단: 문서 30 8절과 같은 Δln ρ = −0.12, n̄_w 유지, 잡음 0
"""
from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.closed_loop import DOC30, LoopSettings, metrics, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.plots_point import BLUE, MUTED, ORANGE  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "closed_loop36"
REC = replace(DOC30, noise=0.0)   # 문서 30 설계값 (식별 없음)
STEP = -0.12
PLANTS = {"λ ≈ 0.56 (κ × 3)": 3.0, "λ = 1 (모델 = 실제)": 1.0, "λ ≈ 1.75 (κ × 0.1)": 0.1, "λ ≈ 1.94 (κ × 0.03)": 0.03}
DESIGNS = {"α_ρ 0.66 (문서 30)": REC, "α_ρ 0.5": replace(REC, alpha_rho=0.5)}


def main() -> None:
    cfg = Config()
    OUT.mkdir(parents=True, exist_ok=True)
    rows, runs = [], {}
    for pname, ks in PLANTS.items():
        plant = cfg.with_num(kappa_scale=ks)
        r0 = simulate(plant, plant, [], 0.0, REC).rho[0]
        target = r0 * np.exp(STEP)
        for dname, st in DESIGNS.items():
            run = simulate(plant, cfg, [(5.0, target)], 75.0, st)
            m = metrics(run, 4.75, target, run.n_bar[0])
            runs[(pname, dname)] = (run, m)
            rows.append([pname, dname, round(r0, 4), round(target, 4), *(round(v, 3) for v in m.values())])
            print(f"{pname} · {dname}: ρ {r0:.3f} → {target:.3f}", {k: round(v, 2) for k, v in m.items()}, flush=True)
    export.write_csv(OUT / "closed_loop36.csv",
                     ["플랜트", "설계", "처음ρ", "목표ρ", "넘침[%]", "정상상태오차[%]", "설정시간[s]", "n̄최대변화[%]"], rows)

    fig, axs = plt.subplots(2, 2, figsize=(11, 7.2), sharey=True, constrained_layout=True)
    for ax, pname in zip(axs.flat, PLANTS):
        for (dname, c) in zip(DESIGNS, (ORANGE, BLUE)):
            run, m = runs[(pname, dname)]
            a = run.arrays()
            ax.plot(a["t"], a["rho"] / a["r_rho"][-1], color=c, lw=1.8,
                    label=f"{dname}: 넘침 {m['overshoot_pct']:.0f} %, 설정 {m['settle_s']:.1f} s")
        ax.axhspan(0.98, 1.02, color=MUTED, alpha=0.12, lw=0)
        ax.axhline(1.0, color=MUTED, lw=0.8, ls="--")
        ax.set(title=f"실제 형상 이득 {pname}", xlabel="시간 [s]")
        ax.legend(frameon=False, fontsize=8.5, loc="upper right")
    for ax in axs[:, 0]:
        ax.set(ylabel="ρ / 목표")
    fig.savefig(OUT / "closed_loop36_steps.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    main()
