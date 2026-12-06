"""제어기 모델(K̂)을 보정 모델(κ × 0.1)로 바꾼 뒤의 검증 (docs/41).

    python sim/run_prior41.py phys    # 물리 모델 플랜트 다섯 개 × 제어기 모델 두 가지 (2코어 약 10분)
    python sim/run_prior41.py noise   # 선형 플랜트: 식별 계단 δ 와 센서 잡음 (약 30초)
    python sim/run_prior41.py plot
    python sim/run_prior41.py all

결과: figures/hybrid/prior41/

물리 모델 플랜트
  플랜트 = 같은 물리 모델에서 전자 열전도 배수 κ 만 바꾼 것. κ × 1 은 교재 유체 닫힘(COMSOL 기본 전자 에너지 수송과 같은 계열),
  κ × 0.1–0.01 은 Kim 2013 직접 구동 실측을 재현한 범위(docs/40).
  제어기 모델: 이전(κ × 1)과 지금(closed_loop.controller_model, κ × 0.1).
  설정: LoopSettings() 기본값(α_ρ 0.5, α_n 0.65, 식별 δ 0.05, N 3). 식별 없이(λ̂ = 1) 도 돌려 사전 이득만의 품질을 본다.
  시험: 문서 39 와 같다. 식별 뒤 t = 15 s 에 ρ 목표를 로그로 −0.12.
선형 플랜트
  run_ident39.run_linear 를 그대로 쓴다(K̂ 는 기준점 κ × 1 이득, λ 는 그에 대한 비). δ 0.03·0.05 × 센서 잡음 0.01·0.02.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.closed_loop import CTRL_KAPPA, LoopSettings, controller_model, metrics, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "prior41"
STEP, T_STEP = -0.12, 15.0
PLANTS = (1.0, 0.3, 0.1, 0.03, 0.01)
PRIORS = {"κ × 1 (이전)": 1.0, f"κ × {CTRL_KAPPA:g} (지금)": CTRL_KAPPA}
SETS = {"식별, 잡음 0.01": LoopSettings(), "식별, 잡음 0": replace(LoopSettings(), noise=0.0),
        "식별 없음, 잡음 0.01": replace(LoopSettings(), ident=False)}


def gains() -> list:
    """기준점의 K̂ 와 식별 계단 δ = 0.05 의 구동부 이동량."""
    from hybrid.control import control_jacobian
    rows = []
    for ks in PLANTS:
        K = control_jacobian(Config().with_num(kappa_scale=ks)).J_norm[:, :2]
        du = np.linalg.solve(K, np.array([0.0, 0.05]))
        rows.append([ks, *np.round(K.ravel(), 4), round(100 * du[0], 2), round(100 * du[1], 2)])
    return rows


def _job(args):
    pk, prior_name, sname = args
    cfg = Config()
    plant = cfg.with_num(kappa_scale=pk)
    model = controller_model(cfg, PRIORS[prior_name])
    s = SETS[sname]
    r0 = simulate(plant, model, [], 0.0, replace(s, ident=False)).rho[0]
    target = r0 * np.exp(STEP)
    run = simulate(plant, model, [(T_STEP, target)], T_STEP + 60.0, s)
    m = metrics(run, T_STEP - 0.25, target, run.n_bar[0])
    a = run.arrays()
    pre = a["t"] < T_STEP - 0.5
    exc = float(np.max(np.abs(np.log(a["rho"][pre] / a["rho"][0]))) * 100)
    idn = run.ident or {}
    row = [pk, prior_name, sname, round(idn.get("lam_raw", np.nan), 3), round(idn.get("lam_hat", 1.0), 3), round(exc, 2),
           *(round(v, 3) for v in m.values())]
    tr = [[pk, prior_name, sname, float(t), float(x)] for t, x in zip(a["t"], a["rho"] / target)]
    print(row, flush=True)
    return row, tr


def run_phys() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    export.write_csv(OUT / "gains.csv", ["κ 배수", "K_nP", "K_nk", "K_ρP", "K_ρk", "식별 δ 0.05: Δln P [%]", "Δln k [%]"], gains())
    jobs = [(pk, pr, sn) for pk in PLANTS for pr in PRIORS for sn in SETS]
    with ProcessPoolExecutor(max_workers=2) as ex:
        got = list(ex.map(_job, jobs))
    export.write_csv(OUT / "phys.csv", ["플랜트 κ", "제어기 모델", "설정", "λ 측정(원값)", "λ̂", "식별 중 ρ 최대 변화 [%]",
                                        "넘침 [%]", "정상상태오차 [%]", "정착 [s]", "n̄ 최대 변화 [%]"], [r for r, _ in got])
    export.write_csv(OUT / "phys_traces.csv", ["플랜트 κ", "제어기 모델", "설정", "t [s]", "ρ/목표"], [x for _, tr in got for x in tr])


def run_noise() -> None:
    from run_ident39 import lam_eff, run_linear
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for noise in (0.01, 0.02):
        for d in (0.03, 0.05):
            s = replace(LoopSettings(), ident_delta=d, noise=noise)
            for lam in (0.57, 1.0, 1.15, 2.0):
                res = [run_linear(lam, s, seed) for seed in range(100)]
                st = np.array([r["settle"] for r in res]); ov = np.array([r["over"] for r in res])
                lh = np.array([r["lam_hat"] for r in res]); exc = np.array([r["excursion"] for r in res])
                div = np.array([r["diverged"] for r in res])
                rows.append([noise, d, lam, round(lam_eff(lam), 3), round(float(np.median(lh)), 3), round(float(np.mean(lh < lam_eff(lam))), 3),
                             round(float(np.median(exc)), 2), round(float(np.nanmedian(st[~div])), 1), round(float(np.percentile(ov[~div], 95)), 1),
                             round(float(div.mean()), 3)])
                print(rows[-1], flush=True)
    export.write_csv(OUT / "noise.csv", ["센서 잡음", "δ", "λ_k", "λ_eff", "λ̂ 중앙값", "λ̂ < λ_eff 비율", "식별 중 ρ 변화 [%]",
                                         "정착 중앙값 [s]", "넘침 95 % [%]", "발산 비율"], rows)


def plot() -> None:
    import csv
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    tr = list(csv.DictReader(open(OUT / "phys_traces.csv", encoding="utf-8")))
    fig, axs = plt.subplots(2, 5, figsize=(13.5, 5.4), sharex=True, sharey=True, constrained_layout=True)
    for j, pk in enumerate(PLANTS):
        for i, prior in enumerate(PRIORS):
            ax = axs[i, j]
            for sname, c, ls in (("식별, 잡음 0.01", BLUE, "-"), ("식별 없음, 잡음 0.01", ORANGE, "-"), ("식별, 잡음 0", INK, ":")):
                sub = [r for r in tr if float(r["플랜트 κ"]) == pk and r["제어기 모델"] == prior and r["설정"] == sname]
                ax.plot([float(r["t [s]"]) for r in sub], [float(r["ρ/목표"]) for r in sub], ls, color=c, lw=1.2, label=sname)
            ax.axhspan(0.98, 1.02, color=MUTED, alpha=0.15, lw=0)
            ax.axvline(T_STEP, color=MUTED, lw=0.8, ls="--")
            ax.set_ylim(0.85, 1.35)
            if i == 0:
                ax.set_title(f"플랜트 κ × {pk:g}" + (" (기본 물리)" if pk == 1.0 else ""), fontsize=10)
            if i == 1:
                ax.set_xlabel("시간 [s]")
            if j == 0:
                ax.set_ylabel(f"제어기 {prior}\nρ / 계단 뒤 목표")
    axs[0, 0].legend(frameon=False, fontsize=8, loc="upper right")
    fig.savefig(OUT / "prior_phys.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("phys", "all"):
        run_phys()
    if what in ("noise", "all"):
        run_noise()
    if what in ("plot", "all"):
        plot()
