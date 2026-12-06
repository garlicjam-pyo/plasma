"""운전 시작 식별 계단의 크기 정하기와 검증 (docs/39).

    python sim/run_ident39.py mc       # 선형 플랜트 몬테카를로: 계단 크기 δ·평균 보고 수 N 비교 (약 2분)
    python sim/run_ident39.py phys     # 물리 모델 플랜트(이득 비 0.56–1.94) 폐루프 (약 5분)
    python sim/run_ident39.py plot     # 저장된 표로 그림만
    python sim/run_ident39.py all

결과: figures/hybrid/ident39/

선형 플랜트
  ln y = ln y0 + K (u − u0), K = K̂ ∘ Λ.  K̂ 는 기준점 모델 이득(문서 30·36), Λ 는 원소별 이득 비.
  λ_k(전류비 → 밀도비)를 0.22–8 로 바꾸고, λ_P = 1.25(문서 38 근거 안), 교차 이득 비는 1 과 근거 끝값(2.35, 1.88)을 쓴다.
  제어기 코드는 hybrid/closed_loop.simulate 를 그대로 쓴다(플랜트만 함수로 바꿈).
  잡음: 센서 보고(1 s 평균)마다 ln 값에 σ = 0.01 (문서 30, FHP ln R_Γ 불확도 약 1 %).
  계단: 식별이 끝난 뒤 t = 15 s 에 ρ 목표를 로그로 −0.12 (문서 30·36 과 같은 크기).
"""
from __future__ import annotations

import os
import sys
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.closed_loop import LoopSettings, metrics, simulate  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "ident39"
KH = np.array([[0.9700, -0.1745], [-0.0952, -0.5761]])     # 기준점 모델 이득 (figures/hybrid/jacobian_P300_k1_phi0.csv)
P0, K0, N0, RHO0 = 300.0, 1.0, 5.2216e16, 1.2682           # 기준점 (10 mTorr, 300 W, k = 1)
STEP, T_STEP = -0.12, 15.0
LAMS = (0.22, 0.5, 1.0, 2.0, 4.0, 8.0)
SEEDS = 200


def linear_plant(lam_k: float, lam_P: float = 1.25, lam_nk: float = 1.0, lam_rP: float = 1.0, drift: float = 0.0):
    K = KH * np.array([[lam_P, lam_nk], [lam_rP, lam_k]])
    clock = {"t": 0.0}

    def f(P, k, phi, **_):
        du = np.log([P / P0, k / K0])
        y = np.log([N0, RHO0]) + K @ du
        return float(np.exp(y[0])), float(np.exp(y[1] + drift * clock["t"]))
    return f, clock


def run_linear(lam_k, s: LoopSettings, seed: int, **kw):
    f, clock = linear_plant(lam_k, **kw)
    dt = s.dt

    def tick(P, k, phi, **extra):            # 플랜트 평가마다 시계를 한 칸 (드리프트용)
        out = f(P, k, phi)
        clock["t"] += dt
        return out
    target = RHO0 * np.exp(STEP)
    run = simulate(tick, None, [(T_STEP, target)], T_STEP + 60.0, replace(s, seed=seed), K_hat=KH,
                   start=(P0, K0, 0.0), r0=(N0, RHO0))
    a = run.arrays()
    sel = a["t"] >= T_STEP - 0.25
    err = np.log(a["rho"][sel] / target)
    diverged = bool(np.max(np.abs(err)) > 1.0)
    m = metrics(run, T_STEP - 0.25, target, N0) if not diverged else dict(overshoot_pct=np.inf, settle_s=np.nan)
    pre = a["t"] < T_STEP - 0.5
    exc = float(np.max(np.abs(np.log(a["rho"][pre] / RHO0))) * 100)
    return dict(lam_hat=run.ident.get("lam_hat", 1.0), lam_raw=run.ident.get("lam_raw", np.nan),
                t_id=run.ident.get("t_end", 0.0), over=m["overshoot_pct"], settle=m["settle_s"],
                diverged=diverged, excursion=exc)


def lam_eff(lam_k: float, lam_P: float = 1.25, lam_nk: float = 1.0, lam_rP: float = 1.0) -> float:
    """k 채널이 움직이는 방향(K̂⁻¹[0, 1], n̄ 을 모델로 유지)에서 본 실제 ρ 이득. 식별이 재는 값이고 루프 이득도 이것이다."""
    K = KH * np.array([[lam_P, lam_nk], [lam_rP, lam_k]])
    return float((K @ np.linalg.solve(KH, np.array([0.0, 1.0])))[1])


def run_mc() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    designs = [("식별 없음 (λ̂ = 1)", replace(LoopSettings(), ident=False))]
    for n in (2, 3):
        for d in (0.02, 0.03, 0.05, 0.08):
            designs.append((f"δ {d:.2f}, N {n}", replace(LoopSettings(), ident_delta=d, ident_n=n)))
    rows = []
    for cross, kw in (("교차 1", {}), ("교차 근거 끝", dict(lam_nk=2.35, lam_rP=1.88))):
        for name, s in designs:
            if cross != "교차 1" and name not in ("식별 없음 (λ̂ = 1)", "δ 0.05, N 3"):
                continue
            for lam in LAMS:
                res = [run_linear(lam, s, seed, **kw) for seed in range(SEEDS)]
                lh = np.array([r["lam_hat"] for r in res])
                over = np.array([r["over"] for r in res])
                settle = np.array([r["settle"] for r in res])
                div = np.array([r["diverged"] for r in res])
                le = lam_eff(lam, **kw)
                rows.append([cross, name, lam, round(le, 3), round(float(np.median(lh)), 3), round(float(np.percentile(lh, 5)), 3),
                             round(float(np.mean(lh < le)), 3), round(float(np.mean(div)), 3),
                             round(float(np.median(over[~div])) if (~div).any() else np.nan, 1),
                             round(float(np.percentile(over[~div], 95)) if (~div).any() else np.nan, 1),
                             round(float(np.nanmedian(settle[~div])) if (~div).any() else np.nan, 1),
                             round(float(np.median([r["excursion"] for r in res])), 2),
                             round(float(np.median([r["t_id"] for r in res])), 1)])
                print(rows[-1], flush=True)
    # 드리프트 시험: ρ 가 식별 동안 0.2 %/s 로 움직일 때 (실제 벽 외란은 이보다 약 100배 느림, 문서 37)
    for name, s in (("δ 0.05, N 3", LoopSettings()),):
        for lam in (1.0, 4.0):
            res = [run_linear(lam, s, seed, drift=0.002) for seed in range(SEEDS)]
            lh = np.array([r["lam_hat"] for r in res])
            le = lam_eff(lam)
            rows.append(["드리프트 0.2 %/s", name, lam, round(le, 3), round(float(np.median(lh)), 3), round(float(np.percentile(lh, 5)), 3),
                         round(float(np.mean(lh < le)), 3), round(float(np.mean([r["diverged"] for r in res])), 3),
                         "", "", "", "", ""])
            print(rows[-1], flush=True)
    export.write_csv(OUT / "ident_mc.csv",
                     ["교차 이득", "설계", "λ_k 실제", "λ_eff (k 채널 방향)", "λ̂ 중앙값", "λ̂ 5 %", "λ̂ < λ_eff 비율", "발산 비율",
                      "넘침 중앙값 [%]", "넘침 95 % [%]", "정착 중앙값 [s]", "식별 중 ρ 최대 변화 [%]", "식별 시간 [s]"], rows)


def run_phys() -> None:
    from hybrid.config import Config
    OUT.mkdir(parents=True, exist_ok=True)
    cfg = Config()
    plants = {"λ ≈ 0.56 (κ × 3)": 3.0, "λ = 1": 1.0, "λ ≈ 1.75 (κ × 0.1)": 0.1, "λ ≈ 1.94 (κ × 0.03)": 0.03}
    rows, traces = [], []
    for pname, ks in plants.items():
        plant = cfg.with_num(kappa_scale=ks)
        r0 = simulate(plant, plant, [], 0.0, replace(LoopSettings(), ident=False)).rho[0]
        target = r0 * np.exp(STEP)
        for sname, s in (("식별, 잡음 0.01", LoopSettings()), ("식별, 잡음 0", replace(LoopSettings(), noise=0.0))):
            run = simulate(plant, cfg, [(T_STEP, target)], T_STEP + 60.0, s)
            m = metrics(run, T_STEP - 0.25, target, run.n_bar[0])
            idn = run.ident
            rows.append([pname, sname, round(r0, 4), round(idn["lam_raw"], 3), round(idn["lam_hat"], 3),
                         round(idn["dn_over_delta"], 3), *(round(v, 3) for v in m.values())])
            a = run.arrays()
            traces += [[pname, sname, float(t_), float(x_), float(y_), float(p_), float(k_)]
                       for t_, x_, y_, p_, k_ in zip(a["t"], a["rho"] / target, a["n_bar"] / a["n_bar"][0], a["P"], a["k"])]
            print(pname, sname, rows[-1][3:], flush=True)
    export.write_csv(OUT / "ident_phys.csv", ["플랜트", "설정", "처음 ρ", "λ 측정(원값)", "λ̂ (상한)", "Δln n̄/δ",
                                              "넘침[%]", "정상상태오차[%]", "설정시간[s]", "n̄최대변화[%]"], rows)
    export.write_csv(OUT / "ident_phys_traces.csv", ["플랜트", "설정", "t[s]", "ρ/목표", "n̄/처음", "P[W]", "k"], traces)


def plot() -> None:
    import csv
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    GREEN = "#2f8f6b"
    mc = list(csv.DictReader(open(OUT / "ident_mc.csv", encoding="utf-8")))
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 4.0), constrained_layout=True)
    for name, c, ls in (("식별 없음 (λ̂ = 1)", ORANGE, "-"), ("δ 0.02, N 3", MUTED, "--"), ("δ 0.05, N 3", BLUE, "-"),
                        ("δ 0.08, N 3", INK, ":")):
        sub = [r for r in mc if r["교차 이득"] == "교차 1" and r["설계"] == name]
        lam = [float(r["λ_k 실제"]) for r in sub]
        st = [float(r["정착 중앙값 [s]"]) if r["정착 중앙값 [s]"] not in ("", "nan") else np.nan for r in sub]
        dv = [float(r["발산 비율"]) for r in sub]
        axs[0].plot(lam, st, ls, marker="o", ms=4, color=c, label=name)
        axs[1].plot(lam, [float(r["λ̂ 중앙값"]) / float(r["λ_eff (k 채널 방향)"]) for r in sub], ls, marker="o", ms=4, color=c, label=name)
        for x, d, y in zip(lam, dv, st):
            if d > 0.5:
                axs[0].annotate(f"λ_k {x:g}: 발산", (x, 61), color=c, fontsize=8, ha="right")
    axs[0].set(xscale="log", xlabel="실제 이득 비 λ_k", ylabel="ρ 계단 정착 시간 [s] (중앙값)", title="(a) 식별 뒤 ρ 계단 정착",
               ylim=(0, 65))
    axs[1].axhline(1.0, color=MUTED, lw=0.8)
    axs[1].set(xscale="log", xlabel="실제 이득 비 λ_k", ylabel="λ̂ ÷ 실제 k 채널 이득 (중앙값)", title="(b) 식별한 이득의 치우침")
    for ax in axs:
        ax.set_xticks(LAMS); ax.set_xticklabels([f"{x:g}" for x in LAMS])
        ax.xaxis.set_minor_formatter(plt.NullFormatter())
    axs[1].legend(frameon=False, fontsize=8, loc="upper right")
    fig.savefig(OUT / "ident_mc.png", dpi=150)
    plt.close(fig)

    tr = list(csv.DictReader(open(OUT / "ident_phys_traces.csv", encoding="utf-8")))
    plants = list(dict.fromkeys(r["플랜트"] for r in tr))
    fig, axs = plt.subplots(2, 2, figsize=(10.5, 6.6), sharey=True, constrained_layout=True)
    for ax, pname in zip(axs.flat, plants):
        for sname, c in (("식별, 잡음 0.01", BLUE), ("식별, 잡음 0", INK)):
            sub = [r for r in tr if r["플랜트"] == pname and r["설정"] == sname]
            ax.plot([float(r["t[s]"]) for r in sub], [float(r["ρ/목표"]) for r in sub], color=c, lw=1.3, label=sname)
        ax.axvspan(0, 13, color=GREEN, alpha=0.08, lw=0)
        ax.axhspan(0.98, 1.02, color=MUTED, alpha=0.15, lw=0)
        ax.axvline(T_STEP, color=MUTED, lw=0.8, ls="--")
        ax.set(title=f"실제 이득 {pname}", xlabel="시간 [s]")
        ax.legend(frameon=False, fontsize=8, loc="upper right")
    for ax in axs[:, 0]:
        ax.set(ylabel="ρ / 계단 뒤 목표")
    fig.savefig(OUT / "ident_phys.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("mc", "all"):
        run_mc()
    if what in ("phys", "all"):
        run_phys()
    if what in ("plot", "all"):
        plot()
