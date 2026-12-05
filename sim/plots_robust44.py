"""문서 44 그림 (run_robust44.py plot)."""
from __future__ import annotations

import csv
import collections
from pathlib import Path

import numpy as np

GAINS = ("낮음", "중심", "높음")
GAIN_LAB = {"낮음": "이득 낮음 (λ_k 0.57)", "중심": "이득 중심 (λ 1)", "높음": "이득 높음 (λ_P 1.53, λ_k 2.1)"}
NOISES = (0.0, 0.005, 0.01, 0.02)
ROWS = [(tm, dl) for tm in (0.25, 0.5, 1.0) for dl in (0, 1, 2)]


def _read(out: Path, name: str) -> list:
    with open(out / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def plot(out: Path) -> None:
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    from matplotlib.patches import Patch
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE

    lots = _read(out, "lots.csv")
    agg = collections.defaultdict(list)
    for r in lots:
        agg[(r["제어 구성"], r["이득"], float(r["보고 주기 [s]"]), int(r["지연 [주기]"]), float(r["잡음 σ"]))].append(r)

    # ---- 그림 1: 통과 지도 (로트 25장, 시드 20개 중 최악)
    cmap = ListedColormap(["#cfe3f7", "#f6dcc4", "#e8875a", "#3a3a3a"])
    norm = BoundaryNorm([0, 1, 2, 50, 1e9], cmap.N)
    modes = (("전체 (FF + 식별 + 되먹임)", "팀 구성: 외란 FF + 시작 식별 + 되먹임"), ("되먹임", "기본 구성: 되먹임만"))
    fig, axs = plt.subplots(2, 3, figsize=(7.2, 6.6), constrained_layout=True, sharey=True)
    for i, (mode, mlab) in enumerate(modes):
        for j, g in enumerate(GAINS):
            ax = axs[i, j]
            Z = np.zeros((len(ROWS), len(NOISES)))
            for a, (tm, dl) in enumerate(ROWS):
                for b, sg in enumerate(NOISES):
                    rs = agg[(mode, g, tm, dl, sg)]
                    v = max(max(float(r["최악 D_n̄ [%]"]) / 0.5, float(r["최악 D_ρ [%]"]) / 1.0) for r in rs)
                    Z[a, b] = 1e6 if any(r["발산"] == "1" for r in rs) else v
            ax.imshow(Z, cmap=cmap, norm=norm, aspect="auto")
            ax.grid(False)
            for a in range(Z.shape[0]):
                for b in range(Z.shape[1]):
                    v = Z[a, b]
                    ax.text(b, a, "발산" if v >= 1e6 else f"{v:.2f}", ha="center", va="center", fontsize=7,
                            color="white" if v > 2 else INK)
            for y in (2.5, 5.5):
                ax.axhline(y, color="white", lw=2)
            ax.set_xticks(range(len(NOISES)), [f"{100 * s:g}" for s in NOISES])
            ax.set_yticks(range(len(ROWS)), [f"{tm:g} s · {dl}" for tm, dl in ROWS])
            ax.tick_params(length=0, labelsize=7.5)
            for sp in ax.spines.values():
                sp.set_visible(False)
            ax.set_xlabel("센서 잡음 1σ [%] (보고 하나)", fontsize=8)
            if j == 0:
                ax.set_ylabel("보고 주기 · 지연 [주기 수]", fontsize=8)
            ax.set_title(f"({'abcdef'[3 * i + j]}) {GAIN_LAB[g]}", fontsize=8.5, loc="left")
        axs[i, 0].annotate(mlab, xy=(0, 1.13), xycoords="axes fraction", fontsize=9, fontweight="bold", ha="left")
    handles = [Patch(color=cmap(k)) for k in range(3)]
    fig.legend(handles, ["설계 목표 안 (≤ 1)", "규격 안 (1–2)", "규격 밖 (> 2)"], loc="outside lower center", ncol=3,
               frameon=False, fontsize=8, title="칸의 수: 로트 25장 × 시드 20개 중 최악 웨이퍼의 D ÷ 설계 목표 (평균 밀도 0.5 %, 밀도비 1 % 중 큰 쪽)",
               title_fontsize=8)
    fig.savefig(out / "robust44_map.png", dpi=150)
    plt.close(fig)

    # ---- 그림 2: (a) 계단 응답 (b) 잡음이 만드는 출력 흔들림 (c) 첫 웨이퍼 ρ 오차와 식별
    st = _read(out, "step_traces.csv")
    stp = _read(out, "step.csv")
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.7), constrained_layout=True)
    ax = axs[0]
    picks = [(0.25, 0, BLUE, "-"), (0.25, 2, BLUE, "--"), (0.5, 1, ORANGE, "-"), (1.0, 0, INK, "-"), (1.0, 2, INK, "--")]
    for tm, dl, c, ls in picks:
        rs = [r for r in st if r["이득"] == "높음" and float(r["보고 주기 [s]"]) == tm and int(r["지연 [주기]"]) == dl
              and float(r["잡음 σ"]) == 0.01]
        ax.plot([float(r["계단 뒤 시각 [s]"]) for r in rs], [float(r["계단 응답 (0 → 1, 시드 평균)"]) for r in rs],
                color=c, ls=ls, lw=1.2, label=f"{tm:g} s · {dl}")
    ax.axhline(1.0, color=MUTED, lw=0.7)
    ax.axhspan(1 - np.log(1.02) / 0.12, 1 + np.log(1.02) / 0.12, color=MUTED, alpha=0.15, lw=0)
    ax.set(xlim=(-2, 30), ylim=(-0.05, 1.15), xlabel="목표 변경 뒤 시각 [s]", ylabel="ρ 계단 응답 (0 → 1)")
    ax.set_title("(a) 넘침 없음, 느린 센서는 느리게", fontsize=8.5, loc="left")
    ax.legend(frameon=False, fontsize=7, loc="lower right", title="주기 · 지연", title_fontsize=7)
    ax.text(29, 0.66, "이득 높음, 잡음 1 %\n시드 20개 평균", ha="right", va="bottom", fontsize=7, color=MUTED)

    ax = axs[1]
    gcol = {"낮음": MUTED, "중심": BLUE, "높음": ORANGE}
    xs = np.array(NOISES) * 100
    for g in GAINS:
        for key, mk in (("6–25번 평균 D_n̄ [%]", "o"), ("6–25번 평균 D_ρ [%]", "s")):
            ys = [np.mean([float(r[key]) for r in agg[("전체 (FF + 식별 + 되먹임)", g, 0.25, 0, sg)]]) for sg in NOISES]
            ax.plot(xs, ys, marker=mk, ms=3.5, lw=1.0, color=gcol[g], mfc="white" if mk == "s" else gcol[g])
    for lamP, ls in ((1.0, ":"), (1.53, "-.")):
        a = 0.5 * lamP
        ax.plot(xs, xs * np.sqrt(a / (2 - a)) * np.sqrt(2 / np.pi), color=INK, lw=0.8, ls=ls)
    ax.axhline(0.5, color=INK, lw=0.6, ls="--"); ax.axhline(1.0, color=INK, lw=0.6, ls="--")
    ax.text(0.05, 0.52, r"$\bar{n}$ 설계 목표", fontsize=7, va="bottom"); ax.text(0.05, 0.98, "ρ 설계 목표", fontsize=7, va="top")
    ax.text(2.05, 0.04, r"● $\bar{n}$    □ ρ", ha="right", va="bottom", fontsize=7.5)
    ax.set(xlabel="센서 잡음 1σ [%]", ylabel="6–25번 웨이퍼 평균 D [%]", xlim=(-0.1, 2.1), ylim=(0, 1.62))
    ax.set_xlim(-0.1, 2.1)
    ax.set_title("(b) 외란이 지난 뒤: 잡음만의 몫", fontsize=8.5, loc="left")
    from matplotlib.lines import Line2D
    hs = [Line2D([], [], color=gcol[g], lw=1.0) for g in GAINS] + \
         [Line2D([], [], color=INK, lw=0.8, ls=":"), Line2D([], [], color=INK, lw=0.8, ls="-.")]
    ax.legend(hs, ["이득 낮음", "이득 중심", "이득 높음", r"이론 $\bar{n}$ (λ_P 1)", r"이론 $\bar{n}$ (λ_P 1.53)"],
              frameon=True, facecolor="white", edgecolor="none", framealpha=1.0, fontsize=6.8, loc="upper left", ncol=1,
              handlelength=1.8)

    ax = axs[2]
    for g in GAINS:
        for mode, ls in (("전체 (FF + 식별 + 되먹임)", "-"), ("되먹임", "--")):
            ys = [max(float(r["1번 D_ρ [%]"]) for r in agg[(mode, g, 0.25, 0, sg)]) for sg in NOISES]
            ax.plot(xs, ys, ls=ls, marker="o", ms=3, lw=1.0, color=gcol[g])
    ax.axhline(2.0, color=INK, lw=0.9); ax.axhline(1.0, color=INK, lw=0.6, ls="--")
    ax.text(0.05, 2.04, "규격", fontsize=7, va="bottom"); ax.text(0.05, 1.04, "설계 목표", fontsize=7, va="bottom")
    ax.set(xlabel="센서 잡음 1σ [%]", ylabel="1번 웨이퍼 D_ρ [%] (시드 중 최악)", xlim=(-0.1, 2.1), ylim=(0, 3.4))
    ax.set_title("(c) 첫 웨이퍼: 식별 계단의 몫", fontsize=8.5, loc="left")
    hs = [Line2D([], [], color=INK, ls="-"), Line2D([], [], color=INK, ls="--")]
    ax.legend(hs, ["식별 있음 (팀 구성)", "식별 없음 (되먹임만)"], frameon=False, fontsize=7, loc="upper left")
    ax.text(2.05, 0.1, "보고 주기 0.25 s, 지연 0", ha="right", fontsize=7, color=MUTED)
    fig.savefig(out / "robust44_mech.png", dpi=150)
    plt.close(fig)
    print("저장:", out)
