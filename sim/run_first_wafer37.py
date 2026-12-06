"""첫 웨이퍼 효과 폐루프 비교: 되먹임만 / + 벽 온도 피드포워드 / + 리셋 펄스 피드포워드 (docs/37).

    python sim/run_first_wafer37.py          # figures/hybrid/first_wafer37/ 에 표와 그림 저장 (약 14분)
    python sim/run_first_wafer37.py --plot-only   # 저장된 traces.csv 로 그림과 dose30.csv 만 다시 만듦

시나리오: 세정이 끝나 리셋 펄스가 들어온 뒤 플라즈마를 켠 t = 0 부터 300 s 동안 연속 운전한다.
  벽 온도  T_w(t) = 330 − 30·exp(−t/τ_T) [K]   300 K 에서 출발해 길든 상태 330 K 로 간다 (기체 온도 −10 % 와 같은 크기)
  불순물   x(t)   = 1 %·exp(−t/τ_x)             1 % 는 Fox-Lyon 의 보정점(1 % → 밀도 약 −4 %)
  τ_x = 100 s  : 염소 식각에서 세정 뒤 완전 회복에 약 5분 걸림(Klimecky 2003) → 5분 ≈ 3τ
  τ_T = 1200 s : 창 온도가 25장 로트(장당 약 230 s)에 걸쳐 계속 오름(US 5,863,376) → 수십 분. 180 s 도 민감도로 본다

제어기 (밀도 되먹임은 문서 30 설계 그대로, 레시피는 길든 상태 기준):
  FB     : 되먹임만
  FB+T   : + 벽 온도 센서 피드포워드  Δu = −K̂⁻¹ S_T (T_w − 330 K)
  FB+T+R : + 리셋 펄스 피드포워드     Δu = −K̂⁻¹ S_x x̂(t),  x̂(t) = x̂₀ exp(−t_RF/τ̂)  (지난 세정에서 배운 회복 곡선)
  S_T, S_x 는 모델의 감도 ∂(ln n̄, ln ρ)/∂T_w, ∂/∂x, K̂ 는 ∂(ln n̄, ln ρ)/∂(ln P, ln k).
강건성: 배운 곡선의 크기가 2배·0.5배로 틀린 경우, 실제 형상 이득이 모델의 약 1.75배(열전도 ×0.1)인 플랜트
(이 플랜트에서는 세 제어기를 모두 돌려 비교한다).
"""
from __future__ import annotations

from dataclasses import replace

import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.closed_loop import DOC30, LoopSettings, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.control import control_jacobian  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from hybrid.plots_point import BLUE, INK, MUTED, ORANGE  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "first_wafer37"
T_REF, DT_W, X0, TAU_X = 330.0, 30.0, 0.01, 100.0
T_END = 300.0
SET = replace(DOC30, noise=0.0)   # 문서 30 설계값 (식별 없음), 문서 37 결과 재현
GREEN = "#2a9d55"


def wall(tau_T: float, x0: float = X0, tau_x: float = TAU_X):
    return lambda t: {"T_wall": T_REF - DT_W * np.exp(-t / tau_T), "x_imp": x0 * np.exp(-t / tau_x)}


def sensitivities(model: Config) -> dict:
    """모델 감도: S_T [1/K], S_x [1/분율], K̂ (2×2)."""
    s0 = solve_point(model.with_op(T_wall=T_REF))
    y0 = np.log([s0.metrics.n_bar, s0.metrics.rho])
    sT = solve_point(model.with_op(T_wall=T_REF - 10.0), guess=s0.state)
    sx = solve_point(model.with_op(T_wall=T_REF, x_imp=0.005), guess=s0.state)
    S_T = (np.log([sT.metrics.n_bar, sT.metrics.rho]) - y0) / -10.0
    S_x = (np.log([sx.metrics.n_bar, sx.metrics.rho]) - y0) / 0.005
    K = control_jacobian(model.with_op(T_wall=T_REF)).J_norm[:, :2]
    return dict(S_T=S_T, S_x=S_x, K=K, y0=y0)


def feedforward(sens: dict, use_T: bool, use_R: bool, wall_fn, x_hat0: float = X0, tau_hat: float = TAU_X):
    if not (use_T or use_R):
        return None
    Kinv = np.linalg.inv(sens["K"])

    def ff(t: float):
        d = np.zeros(2)
        if use_T:                                   # 벽 온도 센서 값 (열전대 지연 수 초 ≪ τ_T 이므로 무시)
            d += sens["S_T"] * (wall_fn(t)["T_wall"] - T_REF)
        if use_R:                                   # 리셋 펄스 뒤 RF 시간으로 불순물 추정
            d += sens["S_x"] * x_hat0 * np.exp(-t / tau_hat)
        return -Kinv @ d
    return ff


def run_case(plant: Config, model: Config, sens: dict, wall_fn, use_T: bool, use_R: bool, x_hat0: float = X0):
    nom = solve_point(plant.with_op(T_wall=T_REF))          # 길든 상태의 출력 = 목표
    r0 = (nom.metrics.n_bar, nom.metrics.rho)
    run = simulate(plant.with_op(T_wall=T_REF), model, [], T_END, SET, dist=wall_fn,
                   ff=feedforward(sens, use_T, use_R, wall_fn, x_hat0), r0=r0)
    a = run.arrays()
    en = 100 * (a["n_bar"] / r0[0] - 1)
    er = 100 * (a["rho"] / r0[1] - 1)
    return a, en, er


def summary(t, en, er) -> list:
    def out_band(e):
        return float(np.sum(np.abs(e) > 2.0) * SET.dt)
    late = t > 30.0
    return [round(float(np.max(np.abs(en))), 2), round(out_band(en), 1), round(float(np.max(np.abs(en[late]))), 3),
            round(float(np.max(np.abs(er))), 2), round(out_band(er), 1), round(float(np.max(np.abs(er[late]))), 3)]


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    model = Config()
    sens = sensitivities(model)
    print("S_T [%/K]", np.round(100 * sens["S_T"], 4), "S_x [%/%]", np.round(sens["S_x"], 3), flush=True)

    cases = [  # (이름, 시나리오, τ_T, 플랜트, T, R, x̂₀)
        ("FB", "기준 τ_T 1200 s", 1200.0, model, False, False, X0),
        ("FB+T", "기준 τ_T 1200 s", 1200.0, model, True, False, X0),
        ("FB+T+R", "기준 τ_T 1200 s", 1200.0, model, True, True, X0),
        ("FB+T+R, 곡선 2배", "기준 τ_T 1200 s", 1200.0, model, True, True, 2 * X0),
        ("FB+T+R, 곡선 0.5배", "기준 τ_T 1200 s", 1200.0, model, True, True, 0.5 * X0),
        ("FB, 플랜트 λ≈1.75", "기준 τ_T 1200 s", 1200.0, model.with_num(kappa_scale=0.1), False, False, X0),
        ("FB+T, 플랜트 λ≈1.75", "기준 τ_T 1200 s", 1200.0, model.with_num(kappa_scale=0.1), True, False, X0),
        ("FB+T+R, 플랜트 λ≈1.75", "기준 τ_T 1200 s", 1200.0, model.with_num(kappa_scale=0.1), True, True, X0),
        ("FB", "빠른 가열 τ_T 180 s", 180.0, model, False, False, X0),
        ("FB+T", "빠른 가열 τ_T 180 s", 180.0, model, True, False, X0),
        ("FB+T+R", "빠른 가열 τ_T 180 s", 180.0, model, True, True, X0),
    ]
    rows, traces = [], {}
    for name, scen, tau_T, plant, uT, uR, xh in cases:
        a, en, er = run_case(plant, model, sens, wall(tau_T), uT, uR, xh)
        traces[(name, scen)] = (a, en, er)
        s = summary(a["t"], en, er)
        rows.append([scen, name, *s])
        print(f"{scen} · {name}: n̄ 최대 {s[0]} %, ±2 % 밖 {s[1]} s, 30 s 뒤 {s[2]} % | "
              f"ρ 최대 {s[3]} %, ±2 % 밖 {s[4]} s, 30 s 뒤 {s[5]} %", flush=True)
    export.write_csv(OUT / "first_wafer37.csv",
                     ["시나리오", "제어", "n̄최대오차[%]", "n̄±2%밖[s]", "n̄30s뒤최대[%]",
                      "ρ최대오차[%]", "ρ±2%밖[s]", "ρ30s뒤최대[%]"], rows)
    export.write_csv(OUT / "sensitivity.csv", ["항목", "ln n̄", "ln ρ"],
                     [["S_T [1/K]", *np.round(sens["S_T"], 6)], ["S_x [1/분율]", *np.round(sens["S_x"], 4)]])
    export.write_csv(OUT / "traces.csv", ["시나리오", "제어", "t[s]", "P[W]", "k", "n̄오차[%]", "ρ오차[%]"],
                     [[sc, nm, float(t_), round(float(P_), 3), round(float(k_), 5), round(float(a_), 4), round(float(b_), 4)]
                      for (nm, sc), (a, en, er) in traces.items()
                      for t_, P_, k_, a_, b_ in zip(a["t"], a["P"], a["k"], en, er)])
    dose_table(traces)
    plot(traces)


def load_traces() -> dict:
    import csv
    out = {}
    with open(OUT / "traces.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            d = out.setdefault((row["제어"], row["시나리오"]), {"t": [], "en": [], "er": []})
            d["t"].append(float(row["t[s]"])); d["en"].append(float(row["n̄오차[%]"])); d["er"].append(float(row["ρ오차[%]"]))
    return {k: ({"t": np.array(v["t"])}, np.array(v["en"]), np.array(v["er"])) for k, v in out.items()}


def dose_table(traces: dict) -> None:
    """첫 30 s 공정(문헌의 30 s 식각 단위)에서 평균 오차 = 도즈 오차."""
    rows = []
    for (nm, sc), (a, en, er) in traces.items():
        m = a["t"] <= 30.0
        rows.append([sc, nm, round(float(np.mean(en[m])), 3), round(float(np.mean(er[m])), 3)])
    export.write_csv(OUT / "dose30.csv", ["시나리오", "제어", "n̄첫30s평균[%]", "ρ첫30s평균[%]"], rows)


def plot(traces: dict) -> None:

    # ---- 그림 1: 기준 시나리오에서 세 제어기
    scen = "기준 τ_T 1200 s"
    fig, axs = plt.subplots(3, 1, figsize=(7.2, 7.8), constrained_layout=True)
    t = np.linspace(0, T_END, 601)
    w = wall(1200.0)
    axs[0].plot(t, [w(x)["T_wall"] for x in t], color=INK, lw=1.6, label="벽 온도 (왼쪽 축)")
    ax2 = axs[0].twinx()
    ax2.plot(t, [100 * w(x)["x_imp"] for x in t], color=MUTED, lw=1.6, ls="--", label="불순물 (오른쪽 축)")
    axs[0].set(ylabel="벽 온도 [K]", xlabel="플라즈마를 켠 뒤 시간 [s]", title="(a) 외란: 세정 직후 벽 온도와 탈기체 불순물 (300 s)")
    ax2.set_ylabel("불순물 [%]")
    h1, l1 = axs[0].get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    axs[0].legend(h1 + h2, l1 + l2, frameon=False, fontsize=8.5, loc="center right")
    for name, c in (("FB", ORANGE), ("FB+T", BLUE), ("FB+T+R", GREEN)):
        a, en, er = traces[(name, scen)]
        axs[1].plot(a["t"], en, color=c, lw=1.5, label=name)
        axs[2].plot(a["t"], er, color=c, lw=1.5, label=name)
    for ax, lab, ttl in ((axs[1], "평균 밀도 오차 [%]", "(b) 평균 밀도 오차, 첫 30 s"),
                         (axs[2], "밀도비 오차 [%]", "(c) 밀도비 오차, 첫 30 s")):
        ax.set_xlim(0, 30)
        ax.axhspan(-2, 2, color=MUTED, alpha=0.12, lw=0)
        ax.axhline(0, color=MUTED, lw=0.8)
        ax.set(ylabel=lab, title=ttl, xlabel="플라즈마를 켠 뒤 시간 [s]")
        ax.legend(frameon=False, fontsize=8.5, loc="lower right", ncol=3)
    fig.savefig(OUT / "first_wafer37_main.png", dpi=150)
    plt.close(fig)

    # ---- 그림 2: 강건성. 윗줄은 배운 회복 곡선의 크기 오차, 아랫줄은 플랜트 형상 이득이 모델과 다른 경우
    fig, axs = plt.subplots(2, 2, figsize=(7.2, 6.4), constrained_layout=True)
    rows_ = (
        ("배운 곡선 크기 오차", (("FB", ORANGE, "-"), ("FB+T+R", GREEN, "-"),
                              ("FB+T+R, 곡선 2배", INK, "--"), ("FB+T+R, 곡선 0.5배", MUTED, "--"))),
        ("플랜트 이득 λ≈1.75", (("FB, 플랜트 λ≈1.75", ORANGE, "-"), ("FB+T, 플랜트 λ≈1.75", BLUE, "-"),
                              ("FB+T+R, 플랜트 λ≈1.75", GREEN, "-"))),
    )
    for i, (rt, lines) in enumerate(rows_):
        for name, c, ls in lines:
            a, en, er = traces[(name, scen)]
            lab = name.replace(", 플랜트 λ≈1.75", "")
            axs[i, 0].plot(a["t"], en, color=c, lw=1.5, ls=ls, label=lab)
            axs[i, 1].plot(a["t"], er, color=c, lw=1.5, ls=ls, label=lab)
        for j, (q, ylab) in enumerate((("평균 밀도", "평균 밀도 오차 [%]"), ("밀도비", "밀도비 오차 [%]"))):
            ax = axs[i, j]
            ax.set_xlim(0, 30)
            ax.axhspan(-2, 2, color=MUTED, alpha=0.12, lw=0)
            ax.axhline(0, color=MUTED, lw=0.8)
            ax.set(ylabel=ylab, xlabel="플라즈마를 켠 뒤 시간 [s]", title=f"({'abcd'[2 * i + j]}) {rt}: {q}")
        axs[i, 1].legend(frameon=False, fontsize=8, loc="lower right")
    fig.savefig(OUT / "first_wafer37_robust.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    if "--plot-only" in sys.argv:
        _tr = load_traces()
        dose_table(_tr)
        plot(_tr)
    else:
        main()
