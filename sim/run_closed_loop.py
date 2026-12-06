"""밀도 루프 폐루프 시뮬레이션 실행기 (docs/30_제어기_설계.md 8절).

    python sim/run_closed_loop.py            # 모든 경우를 돌리고 그림·표를 figures/hybrid/ 에 저장

경우
  S1–S3  권장 설계 (적분 + 비율 피드포워드, P_tot 1 s · k 3 s): 모델 = 실제, 실제 형상 이득 1.45배, 0.56배
         목표는 각 플랜트의 처음 ρ 에서 ln ρ −0.12 (약 −11 %). 열전도가 다르면 처음 ρ 와 도달 범위가 달라서다
  S4     비교: 속도 위주 (k 도 1 s, 피드포워드 100 %, 이득 1), 실제 형상 이득 1.45배
  S5     드리프트 (정합 효율 1 → 0.85): 적분 있음 / 피드포워드만
  S6     λ̂ 이득 보정 (실제 형상 이득 0.56배, 계단 두 번): 보정 있음 / 없음
  S7     φ = 180° 운전점에서 ρ −10 % 계단: J 를 180° 에서 구함 / 0° 의 J 를 그대로 씀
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
from hybrid.inverse import solve_targets  # noqa: E402
from hybrid.plots_point import BLUE, INK, MUTED, ORANGE  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent)
GREEN, RED = "#2f8f6b", "#c0392b"
REC = replace(DOC30, noise=0.0)                                       # 문서 30 권장 설계 (설계 성질을 보려고 잡음 0)
FAST = replace(REC, T_k=1.0, alpha_n=1.0, alpha_rho=1.0, g_n=1.0, g_rho=1.0)
STEP = -0.12                                                          # 계단 크기 Δln ρ


def _rho0(plant: Config) -> float:
    return simulate(plant, plant, [], 0.0, REC).rho[0]


def steps(cfg: Config) -> dict:
    cases = {"S1 권장 · 모델 = 실제": (cfg, REC), "S2 권장 · 형상 이득 1.45배": (cfg.with_num(kappa_scale=0.3), REC),
             "S3 권장 · 형상 이득 0.56배": (cfg.with_num(kappa_scale=3.0), REC),
             "S4 속도 위주 · 형상 이득 1.45배": (cfg.with_num(kappa_scale=0.3), FAST),
             "S1n 권장 · 모델 = 실제 · 잡음 1%": (cfg, replace(REC, noise=0.01))}
    out = {}
    for name, (plant, st) in cases.items():
        target = _rho0(plant) * np.exp(STEP)
        run = simulate(plant, cfg, [(5.0, target)], 75.0, st)
        a = run.arrays()
        out[name] = (run, metrics(run, 4.75, target, a["n_bar"][0]))
        print(f"{name:32s} ρ {a['rho'][0]:.3f} → {target:.3f}", {k: round(v, 2) for k, v in out[name][1].items()}, flush=True)
    return out


def drift(cfg: Config) -> dict:
    eta = lambda t: 1.0 - 0.15 * np.clip((t - 10.0) / 60.0, 0.0, 1.0)
    out = {}
    for name, st in (("적분 있음", replace(REC, noise=0.0)), ("피드포워드만", replace(REC, noise=0.0, integral=False))):
        run = simulate(cfg, cfg, [], 100.0, st, eta=eta)
        a = run.arrays()
        out[name] = run
        tail = a["t"] >= 85
        print(f"드리프트 {name}: 끝 15 s 평균 n̄ 오차 {np.mean(a['n_bar'][tail]) / a['n_bar'][0] * 100 - 100:+.2f}%, "
              f"ρ 오차 {np.mean(a['rho'][tail]) / a['rho'][0] * 100 - 100:+.2f}%", flush=True)
    return out


def adapt(cfg: Config) -> dict:
    plant = cfg.with_num(kappa_scale=3.0)
    r0 = _rho0(plant)
    tgt = [(5.0, r0 * np.exp(-0.08)), (65.0, r0 * np.exp(-0.16))]
    out = {}
    for name, st in (("λ̂ 보정 있음", replace(REC, adapt=True)), ("λ̂ 보정 없음", REC)):
        run = simulate(plant, cfg, tgt, 125.0, st)
        a = run.arrays()
        m1 = metrics(run, 4.75, tgt[0][1], a["n_bar"][0], t_to=64.9)
        m2 = metrics(run, 64.75, tgt[1][1], a["n_bar"][0])
        out[name] = (run, m2, m1)
        print(f"{name}: 첫 계단 설정 {m1['settle_s']:.1f} s, 두 번째 계단 {({k: round(v, 2) for k, v in m2.items()})}, "
              f"λ̂ {[(t, round(l, 2)) for t, l in run.lam_hat]}", flush=True)
    return out


def phi_switch(cfg: Config) -> dict:
    n0 = simulate(cfg, cfg, [], 0.0, REC).n_bar[0]
    inv = solve_targets(cfg.with_op(phi=np.pi), n0, 0.95)            # 운전점 층: φ = 180° 에서 ρ 0.95 인 운전점
    P0, k0 = inv.solution.cfg.op.P_tot, inv.solution.cfg.op.k
    plant = cfg.with_op(P_tot=P0, k=k0, phi=np.pi)
    target = 0.95 * np.exp(-0.10)
    print(f"φ = 180° 운전점: P_tot {P0:.1f} W, k {k0:.3f}, ρ 0.95 → {target:.3f}", flush=True)
    out = {}
    for name, lin in (("J 를 180° 에서 구함", None), ("0° 의 J 를 그대로 씀", cfg)):
        run = simulate(plant, cfg, [(5.0, target)], 60.0, REC, lin_cfg=lin)
        out[name] = (run, metrics(run, 4.75, target, n0))
        print(f"S7 {name}:", {k: round(v, 2) for k, v in out[name][1].items()}, flush=True)
    return out


def _band(ax, t, target, band=0.02):
    ax.axhspan(target * (1 - band), target * (1 + band), color=MUTED, alpha=0.12, lw=0)
    ax.axhline(target, color=MUTED, lw=0.8, ls="--")


def plot_steps(res: dict, path: Path) -> None:
    fig, axs = plt.subplots(3, 1, figsize=(10, 9), sharex=True, constrained_layout=True)
    cols = [INK, GREEN, BLUE, RED]
    for (name, (run, m)), c in zip([kv for kv in res.items() if not kv[0].startswith("S1n")], cols):
        a = run.arrays()
        lab = f"{name}  (넘침 {m['overshoot_pct']:.1f}%, 오차 {m['sse_pct']:+.2f}%, 설정 {m['settle_s']:.0f} s)"
        axs[0].plot(a["t"], a["rho"] / a["r_rho"][-1], color=c, lw=1.8, label=lab)
        axs[1].plot(a["t"], a["n_bar"] / a["n_bar"][0] * 100 - 100, color=c, lw=1.4)
        axs[2].plot(a["t"], a["k"], color=c, lw=1.4)
    _band(axs[0], None, 1.0)
    axs[0].set(ylabel="ρ / 목표", title="ρ 계단 Δln ρ = −0.12 (평균 밀도 유지). 회색 띠: 목표 ±2 %")
    axs[0].legend(frameon=False, fontsize=8.5, loc="upper right")
    axs[1].axhspan(-5, 5, color=MUTED, alpha=0.08, lw=0)
    axs[1].set(ylabel="n̄_w 변화 [%]", ylim=(-6, 6))
    axs[2].set(ylabel="전류비 k (실제)", xlabel="시간 [s]")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_drift_adapt(dr: dict, ad: dict, path: Path) -> None:
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.4), constrained_layout=True)
    for (name, run), c in zip(dr.items(), (INK, RED)):
        a = run.arrays()
        axs[0].plot(a["t"], a["n_bar"] / a["n_bar"][0] * 100 - 100, color=c, lw=1.8, label=f"n̄_w · {name}")
        axs[0].plot(a["t"], a["rho"] / a["rho"][0] * 100 - 100, color=c, lw=1.2, ls="--", label=f"ρ · {name}")
    axs[0].set(xlabel="시간 [s]", ylabel="처음 값 대비 [%]", title="정합 효율 드리프트 1 → 0.85 (10–70 s)")
    axs[0].legend(frameon=False, fontsize=8.5)
    for (name, (run, m, m1)), c in zip(ad.items(), (GREEN, MUTED)):
        a = run.arrays()
        axs[1].plot(a["t"], a["rho"], color=c, lw=1.8, label=f"{name} (설정 시간 첫 계단 {m1['settle_s']:.0f} s, 두 번째 {m['settle_s']:.0f} s)")
    a0 = next(iter(ad.values()))[0].arrays()
    for tg in sorted(set(np.round(a0["r_rho"][a0["t"] >= 5.0], 6))):
        _band(axs[1], None, tg)
    axs[1].set(xlabel="시간 [s]", ylabel="밀도비 ρ", title="실제 형상 이득 0.56배: λ̂ 보정의 효과")
    axs[1].legend(frameon=False, fontsize=8.5)
    fig.savefig(path, dpi=150)
    plt.close(fig)


def plot_phi(res: dict, path: Path) -> None:
    fig, axs = plt.subplots(1, 2, figsize=(12, 4.4), constrained_layout=True)
    for (name, (run, m)), c in zip(res.items(), (GREEN, RED)):
        a = run.arrays()
        axs[0].plot(a["t"], a["rho"], color=c, lw=1.8, label=f"{name} (넘침 {m['overshoot_pct']:.1f}%, 오차 {m['sse_pct']:+.2f}%)")
        axs[1].plot(a["t"], a["k"], color=c, lw=1.6, label=name)
    _band(axs[0], None, next(iter(res.values()))[0].r_rho[-1])
    axs[0].set(xlabel="시간 [s]", ylabel="밀도비 ρ", title="φ = 180° 운전점에서 ρ 0.95 → 0.86 (t = 5 s)")
    axs[0].legend(frameon=False, fontsize=8.5)
    axs[1].set(xlabel="시간 [s]", ylabel="전류비 k (실제)")
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main() -> None:
    cfg = Config()
    OUT.mkdir(parents=True, exist_ok=True)
    st = steps(cfg)
    dr = drift(cfg)
    ad = adapt(cfg)
    ph = phi_switch(cfg)
    rows = [[name, *(round(v, 3) for v in m.values())] for name, (_, m) in st.items()]
    rows += [[f"S6 {n} (첫 계단)", *(round(v, 3) for v in m1.values())] for n, (_, _, m1) in ad.items()]
    rows += [[f"S6 {n} (두 번째 계단)", *(round(v, 3) for v in m.values())] for n, (_, m, _) in ad.items()]
    rows += [[f"S7 {n}", *(round(v, 3) for v in m.values())] for n, (_, m) in ph.items()]
    export.write_csv(OUT / "closed_loop.csv", ["경우", "넘침[%]", "정상상태오차[%]", "설정시간[s]", "n̄최대변화[%]"], rows)
    plot_steps(st, OUT / "closed_loop_steps.png")
    plot_drift_adapt(dr, ad, OUT / "closed_loop_drift_adapt.png")
    plot_phi(ph, OUT / "closed_loop_phi.png")
    print("저장:", OUT / "closed_loop_steps.png", OUT / "closed_loop_drift_adapt.png", OUT / "closed_loop_phi.png")


if __name__ == "__main__":
    main()
