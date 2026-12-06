"""설계·검증 논리 검토용 확인 계산 (docs/45).

    python sim/run_review45.py siso      # 평균 밀도만 되먹임하는 단일 루프(선행 연구 방식)를 문서 43 시나리오에 (약 3분)
    python sim/run_review45.py sisopress # 같은 비교를 압력 시나리오만 (문서 48)
    python sim/run_review45.py cross     # 교차 이득 오차를 넣은 선형 플랜트: 로트와 계단 (약 4분)
    python sim/run_review45.py seeds     # 통과 경계 칸을 시드 200개로 다시 (약 3분)
    python sim/run_review45.py flux      # n̄·ρ 를 지킬 때 이온 선속(n·u_B)과 두 영역 대용값이 얼마나 어긋나나 (직접 풀이, 약 1분)
    python sim/run_review45.py scale     # 레시피 고정이 규격을 넘기 시작하는 외란 크기 (1분 미만)
    python sim/run_review45.py map200    # 팀 구성의 진단 격자를 시드 200개로 (2코어 약 30분)
    python sim/run_review45.py all

결과: figures/hybrid/review45/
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
import run_lot43 as L43  # noqa: E402
import run_robust44 as R44  # noqa: E402
from hybrid import export, lot  # noqa: E402
from hybrid.closed_loop import IDEAL, sensor_settings, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from hybrid.inverse import solve_targets  # noqa: E402
from hybrid.metrics import ring_average  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "review45"
P0, K0 = 250.0, 1.0                     # 기준점 (Lee 2013 운전점, 문서 48. 문서 25–47 은 300 W)
SISO = replace(IDEAL, g_rho=0.0)           # k 채널을 움직이지 않는다: 전력 하나로 평균 밀도만 맞춤


# ---------------------------------------------------------------- 1. 단일 루프 기준선
def _siso_job(args):
    kind, a = args
    tab, surs = L43.load_all()
    if kind == "first":
        T_p, T_o, duty_scaled, dist_scale, ks = a
        sc = lot.Scenario(T_p=T_p, T_o=T_o, duty_scaled=duty_scaled, dist_scale=dist_scale)
        plant, name = surs[ks], f"첫 웨이퍼 ×{dist_scale:g}"
    else:
        name, T_p, ks = a
        over, ps = L43.P_SCEN[name]
        sc = replace(lot.Scenario(T_p=T_p), **over)
        plant = surs[ks].with_p_scale(ps)
        T_o, duty_scaled = sc.T_o, sc.duty_scaled
    sens = L43.sens_for(sc)
    rows = []
    for label, mode, s in (("레시피 고정", "레시피 고정", IDEAL), ("평균만 되먹임", "되먹임", SISO), ("되먹임 (두 출력)", "되먹임", IDEAL)):
        r = lot.run_lot(plant, sc, mode, tab, sens, P0, K0, s=s, keep_trace=False)
        ws = r["wafers"]
        rows.append([name, T_p, T_o, int(duty_scaled), ks, label, r["n_fail"], r["n_fail_target"],
                     sum(w["D_n"] > lot.SPEC["n"] for w in ws), sum(w["D_rho"] > lot.SPEC["rho"] for w in ws),
                     round(100 * r["worst_D_n"], 3), round(100 * r["worst_D_rho"], 3)])
    return rows


def siso(press_only: bool = False) -> None:
    """press_only: 압력 시나리오만 (문서 48. 첫 웨이퍼 시나리오는 2026-12-06 팀 결정으로 뺐다)."""
    jobs = [] if press_only else [("first", (tp, 80.0, True, 1.0, ks)) for tp in L43.T_PS for ks in L43.PLANTS]
    if not press_only:
        jobs += [("first", (tp, to, True, 1.0, 1.0)) for tp in L43.T_PS for to in L43.T_OS if to != 80.0]
        jobs += [("first", (tp, 80.0, False, 1.0, 1.0)) for tp in L43.T_PS]
        jobs += [("first", (tp, 80.0, True, ds, 1.0)) for tp in L43.T_PS for ds in (2.0, 3.0)]
    jobs += [("press", (nm, tp, ks)) for nm in L43.P_SCEN for tp in (30.0, 90.0) for ks in L43.PLANTS
             if not (press_only and nm.startswith("첫 웨이퍼"))]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_siso_job, jobs))
    export.write_csv(OUT / "siso_baseline.csv",
                     ["시나리오", "공정 T_p [s]", "이송 T_o [s]", "벽 상승 듀티 비례", "플랜트 κ", "제어 구성", "규격 밖 웨이퍼",
                      "설계 목표 밖 웨이퍼", "n̄ 규격 밖", "ρ 규격 밖", "최악 D_n̄ [%]", "최악 D_ρ [%]"], [r for rs in res for r in rs])


# ---------------------------------------------------------------- 2. 교차 이득 오차
CROSS = {"교차 1 (문서 44)": (1.0, 1.0), "교차 큼 (2.35, 1.88)": (2.35, 1.88), "교차 작음 (0.6, 0.85)": (0.6, 0.85),
         "엇갈림 (2.4, 0.85)": (2.4, 0.85), "엇갈림 (0.6, 1.9)": (0.6, 1.9)}
SENSORS = ((0.0, 0.25, 0), (0.01, 0.25, 0), (0.01, 0.25, 2), (0.005, 1.0, 1))


def _plant(g: str, cross: str, with_dist=True):
    c = R44._setup()
    pl = R44.LinearPlant(c["tab"].K(P0, K0), *R44.GAINS[g], c["sur"], c["seas"], with_dist=with_dist)
    lam_nk, lam_rP = CROSS[cross]
    Kh = c["tab"].K(P0, K0)
    lam_P, lam_k = R44.GAINS[g]
    pl.K = Kh * np.array([[lam_P, lam_nk], [lam_rP, lam_k]])
    return pl, c, Kh


def _cross_job(args):
    g, cross, (sg, tm, dl) = args
    pl, c, Kh = _plant(g, cross)
    lam_eff = float((pl.K @ np.linalg.solve(Kh, np.array([0.0, 1.0])))[1])      # k 채널 방향에서 본 실제 ρ 이득 비
    rows = []
    for mode in R44.MODES:
        worst, nf, div, lam = 0.0, 0, 0, []
        for seed in range(1 if sg == 0 else R44.SEEDS):
            s = replace(sensor_settings(sg, tm, dl * tm), seed=seed + 1)
            r = lot.run_lot(pl, R44.SC, mode, c["tab"], c["sens"], P0, K0, s=s, keep_trace=False)
            ws = r["wafers"]
            worst = max(worst, max(r["worst_D_n"] / lot.TARGET["n"], r["worst_D_rho"] / lot.TARGET["rho"]))
            nf = max(nf, r["n_fail"]); div |= int(max(max(w["max_n"], w["max_rho"]) for w in ws) > R44.DIVERGE)
            lam.append(r["ident"].get("lam_hat", np.nan))
        rows.append([g, cross, round(lam_eff, 3), sg, tm, dl, mode, nf, round(worst, 3), div,
                     round(float(np.nanmedian(lam)), 3) if np.isfinite(lam).any() else ""])
    # 계단 넘침 (공통 난수), 식별 있음·없음
    pl2, _, _ = _plant(g, cross, with_dist=False)
    y0 = pl2.y0; target = float(np.exp(y0[1] + R44.STEP))
    for ident in (True, False):
        over, settle = [], []
        for seed in range(1 if sg == 0 else R44.SEEDS):
            s = replace(sensor_settings(sg, tm, dl * tm), seed=seed + 1, ident=ident)
            kw = dict(K_table=c["tab"], start=(P0, K0, 0.0), r0=tuple(np.exp(y0)))
            run = simulate(pl2, None, [(R44.T_STEP, target)], R44.T_STEP + 90.0, s, **kw)
            ref = simulate(pl2, None, [(R44.T_STEP, float(np.exp(y0[1])))], R44.T_STEP + 90.0, s, **kw)
            a, b = run.arrays(), ref.arrays(); t = a["t"]
            t_step = next(tt for tt, e in run.events if e.startswith("ρ 목표"))
            rr = (np.log(a["rho"]) - np.log(b["rho"])) / R44.STEP
            nn = np.log(a["n_bar"]) - np.log(b["n_bar"])
            sel = (t >= t_step) & (t <= t_step + 60.0)
            over.append((max(0.0, float(np.max(rr[sel]) - 1.0)) * 100, float(np.max(np.abs(nn[sel]))) * 100,
                         float(np.max(np.abs(rr[sel]))) > 5.0))
        rows.append([g, cross, round(lam_eff, 3), sg, tm, dl, "계단, 식별 " + ("있음" if ident else "없음"),
                     "", round(max(o[0] for o in over), 2), int(any(o[2] for o in over)), round(max(o[1] for o in over), 3)])
    return rows


def cross() -> None:
    R44._setup()
    jobs = [(g, cr, sn) for g in R44.GAINS for cr in CROSS for sn in SENSORS]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_cross_job, jobs, chunksize=2))
    export.write_csv(OUT / "cross_gain.csv",
                     ["이득", "교차 이득 비 (전류비→n̄, 전력→ρ)", "k 채널 방향 실효 이득 비", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "구성",
                      "규격 밖 웨이퍼 (최대)", "로트: 최악 D ÷ 설계 목표 / 계단: ρ 넘침 [%]", "발산", "로트: λ̂ 중앙값 / 계단: n̄ 최대 이동 [%]"],
                     [r for rs in res for r in rs])


# ---------------------------------------------------------------- 3. 경계 칸을 시드 200개로
SEED_CELLS = (("높음", 0.01, 0.25, 0), ("높음", 0.01, 0.25, 2), ("중심", 0.01, 0.25, 2), ("낮음", 0.01, 0.25, 2),
              ("높음", 0.005, 1.0, 1), ("높음", 0.005, 0.25, 0), ("높음", 0.0075, 0.25, 0), ("높음", 0.0075, 0.25, 2))
N_SEEDS = 200


def _seed_job(args):
    g, sg, tm, dl, mode = args
    c = R44._setup()
    pl = R44.LinearPlant(c["tab"].K(P0, K0), *R44.GAINS[g], c["sur"], c["seas"])
    d1, dl_, fail1, fail_late, fail_lot = [], [], 0, 0, 0
    for seed in range(N_SEEDS):
        s = replace(sensor_settings(sg, tm, dl * tm), seed=seed + 1)
        ws = lot.run_lot(pl, R44.SC, mode, c["tab"], c["sens"], P0, K0, s=s, keep_trace=False)["wafers"]
        d1.append((ws[0]["D_n"], ws[0]["D_rho"]))
        fail1 += int(not ws[0]["pass_spec"]); fail_late += sum(not w["pass_spec"] for w in ws[1:])
        fail_lot += int(any(not w["pass_spec"] for w in ws))          # 규격 밖 웨이퍼가 하나라도 나온 로트 (중복 없이)
        dl_.append(max(max(w["D_n"] / lot.SPEC["n"], w["D_rho"] / lot.SPEC["rho"]) for w in ws[1:]))
    d1 = np.array(d1) * 100
    return [g, sg, tm, dl, mode, N_SEEDS, fail1, fail_late, round(float(np.percentile(d1[:, 1], 50)), 3),
            round(float(np.percentile(d1[:, 1], 95)), 3), round(float(d1[:, 1].max()), 3), round(float(d1[:, 0].max()), 3),
            round(float(max(dl_)), 3), fail_lot]


def seeds() -> None:
    R44._setup()
    jobs = [(*cell, mode) for cell in SEED_CELLS for mode in R44.MODES]
    with ProcessPoolExecutor(2) as ex:
        rows = list(ex.map(_seed_job, jobs))
    export.write_csv(OUT / "seeds200.csv",
                     ["이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "구성", "시드 수", "1번 웨이퍼 규격 밖 (로트 수)",
                      "2–25번 규격 밖 (웨이퍼 수)", "1번 D_ρ 중앙값 [%]", "1번 D_ρ 95 % [%]", "1번 D_ρ 최대 [%]", "1번 D_n̄ 최대 [%]",
                      "2–25번 최악 D ÷ 규격", "규격 밖 웨이퍼가 나온 로트 수"], rows)


def map200() -> None:
    """팀 구성의 진단 격자 전체를 시드 200개로 (문서 44 그림 1의 통과 경계를 다시 판정)."""
    R44._setup()
    jobs = [(g, sg, tm, dl, "전체 (FF + 식별 + 되먹임)") for sg in (0.01, 0.0075, 0.005) for g in R44.GAINS
            for tm in R44.T_MEAS for dl in R44.DELAYS]
    with ProcessPoolExecutor(2) as ex:
        rows = []
        for r in ex.map(_seed_job, jobs):
            rows.append(r); print(r[:8], r[10], r[12], flush=True)
    export.write_csv(OUT / "seeds_map200.csv",
                     ["이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "구성", "시드 수", "1번 웨이퍼 규격 밖 (로트 수)",
                      "2–25번 규격 밖 (웨이퍼 수)", "1번 D_ρ 중앙값 [%]", "1번 D_ρ 95 % [%]", "1번 D_ρ 최대 [%]", "1번 D_n̄ 최대 [%]",
                      "2–25번 최악 D ÷ 규격", "규격 밖 웨이퍼가 나온 로트 수"], rows)


# ---------------------------------------------------------------- 4. 제어량(밀도)과 공정량(이온 선속)
def _flux(sol):
    g, cfg = sol.grid, sol.cfg
    n_w = sol.state.wafer_profile(cfg)
    Te = sol.state.Te_radial()
    gam = n_w * np.sqrt(Te)                               # 봄 선속 ∝ n u_B ∝ n √T_e
    geo = cfg.geom
    f = lambda v, a, b: ring_average(v, g, a, b)
    m = sol.metrics
    return dict(n_bar=m.n_bar, rho=m.rho, n_c=m.n_c, n_e=m.n_edge,
                G_bar=f(gam, 0.0, geo.R_w), G_rho=f(gam, 0.0, geo.r_c) / f(gam, geo.r_1, geo.r_2),
                Te_bar=f(Te, 0.0, geo.R_w), n_mid=f(n_w, geo.r_c, geo.r_1),
                unif=float(np.std(n_w[g.r <= geo.R_w]) / np.mean(n_w[g.r <= geo.R_w])))


DISTS = {"압력 +5 %": dict(p_mtorr=10.5), "압력 −5 %": dict(p_mtorr=9.5), "압력 +10 %": dict(p_mtorr=11.0),
         "벽 −8 K (설계점 로트의 첫 웨이퍼)": dict(T_wall=322.0), "벽 −30 K": dict(T_wall=300.0),
         "불순물 1 %": dict(T_wall=330.0, x_imp=0.01), "첫 웨이퍼 (벽 −8 K + 불순물 1 %)": dict(T_wall=322.0, x_imp=0.01)}


def flux() -> None:
    rows = []
    for ks in (1.0, 0.1):
        base_cfg = Config().with_num(kappa_scale=ks).with_op(P_tot=P0, k=K0, T_wall=330.0)
        b = solve_point(base_cfg); fb = _flux(b)
        for name, d in DISTS.items():
            cfg = base_cfg.with_op(**d)
            o = _flux(solve_point(cfg, guess=b.state))                                    # 레시피 고정
            res = solve_targets(cfg, fb["n_bar"], fb["rho"], start=b, tol=1e-6)          # 두 출력을 되돌린 뒤
            c = _flux(res.solution)
            ln = lambda x, y: round(100 * float(np.log(x / y)), 3)
            proxy = lambda q: np.sqrt(q["n_c"] * q["n_e"])
            rows.append([ks, name, int(res.success), ln(o["n_bar"], fb["n_bar"]), ln(o["rho"], fb["rho"]),
                         ln(c["n_bar"], fb["n_bar"]), ln(c["rho"], fb["rho"]),
                         ln(c["Te_bar"], fb["Te_bar"]), ln(c["G_bar"], fb["G_bar"]), ln(c["G_rho"], fb["G_rho"]),
                         ln(proxy(c), proxy(fb)), ln(c["n_mid"], fb["n_mid"]),
                         round(100 * fb["unif"], 2), round(100 * c["unif"], 2),
                         round(res.solution.cfg.op.P_tot, 1), round(res.solution.cfg.op.k, 4)])
            print(rows[-1], flush=True)
    export.write_csv(OUT / "flux_vs_density.csv",
                     ["플랜트 κ", "외란", "되돌림 성공", "레시피 고정 Δln n̄ [%]", "레시피 고정 Δln ρ [%]", "제어 뒤 Δln n̄ [%]",
                      "제어 뒤 Δln ρ [%]", "제어 뒤 Δln T_e [%]", "제어 뒤 Δln 선속 평균 [%]", "제어 뒤 Δln 선속 비 [%]",
                      "제어 뒤 Δln √(n_c n_e) [%]", "제어 뒤 Δln n(5–12 cm) [%]", "기준 불균일도 1σ [%]", "제어 뒤 불균일도 1σ [%]",
                      "P [W]", "k"], rows)


# ---------------------------------------------------------------- 5. 레시피 고정이 깨지기 시작하는 외란 크기
def scale() -> None:
    tab, surs = L43.load_all()
    rows = []
    for T_p in (30.0, 60.0, 90.0):
        sc0 = lot.Scenario(T_p=T_p)
        sens = L43.sens_for(sc0)
        for ds in (0.2, 0.3, 0.35, 0.4, 0.5, 0.75, 1.0):
            sc = replace(sc0, dist_scale=ds)
            for ks in L43.PLANTS:
                r = lot.run_lot(surs[ks], sc, "레시피 고정", tab, sens, P0, K0, keep_trace=False)
                f = lot.run_lot(surs[ks], sc, "되먹임", tab, sens, P0, K0, keep_trace=False)
                rows.append([T_p, ds, ks, r["n_fail"], r["n_fail_target"], round(100 * r["worst_D_n"], 3),
                             round(100 * r["worst_D_rho"], 3), f["n_fail"], f["n_fail_target"]])
    export.write_csv(OUT / "disturbance_scale.csv",
                     ["공정 T_p [s]", "외란 배율", "플랜트 κ", "레시피 고정 규격 밖", "레시피 고정 설계 목표 밖", "레시피 고정 최악 D_n̄ [%]",
                      "레시피 고정 최악 D_ρ [%]", "되먹임 규격 밖", "되먹임 설계 목표 밖"], rows)


def plot() -> None:
    """팀 구성의 통과 지도 (시드 200개): 칸마다 규격 밖 웨이퍼가 하나라도 나온 로트의 비율."""
    import csv
    import matplotlib.pyplot as plt
    from matplotlib.colors import BoundaryNorm, ListedColormap
    from matplotlib.patches import Patch
    from hybrid.plots_point import INK
    with open(OUT / "seeds_map200.csv", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    noises = (0.005, 0.0075, 0.01)
    timing = [(tm, dl) for tm in R44.T_MEAS for dl in R44.DELAYS]
    lab = {"낮음": "이득 낮음 (λ_k 0.57)", "중심": "이득 중심 (λ 1)", "높음": "이득 높음 (λ_P 1.53, λ_k 2.1)"}
    cmap = ListedColormap(["#cfe3f7", "#f6dcc4", "#e8875a"])
    norm = BoundaryNorm([-0.5, 0.5, 4.5, 1e3], cmap.N)          # 0개 / 1–4개(2 % 이하) / 그보다 많음
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 3.6), constrained_layout=True, sharey=True)
    for j, g in enumerate(R44.GAINS):
        ax = axs[j]
        Z = np.zeros((len(timing), len(noises)))
        for a_, (tm, dl) in enumerate(timing):
            for b_, sg in enumerate(noises):
                r = next(x for x in rows if x["이득"] == g and float(x["잡음 σ"]) == sg
                         and float(x["보고 주기 [s]"]) == tm and int(x["지연 [주기]"]) == dl)
                Z[a_, b_] = int(r["규격 밖 웨이퍼가 나온 로트 수"])     # 중복 없이 센 로트 수 (docs/47 에서 바로잡음)
        ax.imshow(Z, cmap=cmap, norm=norm, aspect="auto"); ax.grid(False)
        for a_ in range(Z.shape[0]):
            for b_ in range(Z.shape[1]):
                v = int(Z[a_, b_])
                ax.text(b_, a_, "0" if v == 0 else (f"{v / 2:.1f} %" if v < 20 else f"{v / 2:.0f} %"), ha="center", va="center", fontsize=7.5,
                        color="white" if v > 4 else INK)
        for y in (2.5, 5.5):
            ax.axhline(y, color="white", lw=2)
        ax.set_xticks(range(len(noises)), [f"{100 * x:g}" for x in noises])
        ax.set_yticks(range(len(timing)), [f"{tm:g} s · {dl}" for tm, dl in timing])
        ax.tick_params(length=0, labelsize=7.5)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_xlabel("센서 잡음 1σ [%] (보고 하나)", fontsize=8)
        if j == 0:
            ax.set_ylabel("보고 주기 · 지연 [주기 수]", fontsize=8)
        ax.set_title(f"({'abc'[j]}) {lab[g]}", fontsize=8.5, loc="left")
    fig.legend([Patch(color=cmap(i)) for i in range(3)], ["0 (200개 중 없음)", "2 % 이하", "2 % 초과"], loc="outside lower center",
               ncol=3, frameon=False, fontsize=8, title_fontsize=8,
               title="칸의 수: 규격 밖 웨이퍼가 나온 로트의 비율 (팀 구성, 칸마다 로트 200개)")
    fig.savefig(OUT / "review45_map200.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("flux", flux), ("scale", scale), ("siso", siso), ("cross", cross), ("seeds", seeds), ("map200", map200)):
        if cmd in (name, "all"):
            fn()
    if cmd == "sisopress":                     # 문서 48: 압력 시나리오만
        siso(press_only=True)
    if cmd in ("plot", "all"):
        plot()
