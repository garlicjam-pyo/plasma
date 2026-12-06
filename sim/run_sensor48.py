"""문서 48 2판: 진단은 웨이퍼 위 1 cm 에서 재고, 제어 목표는 기판면 밀도일 때의 검증.

    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py ratio    # 기판면/1 cm 비를 플랜트 κ 1·0.1·0.01 에서 (압력 × k) 격자로 맞춤 (1분 미만)
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py steady   # 압력 ±10 % 계단 뒤 정상상태: 제어 구성 × 센서 (대리 모델, 1분 미만)
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py lots     # 25장 로트, 압력 시나리오 × 제어 구성 × 센서 (약 5분)
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py zone     # 한 영역 유지 폐루프, 센서 두 가지 (직접 풀이, 3코어 약 10분)
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py figdata  # 보고서 그림 8·9 꼴 시계열 (1분 미만)
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py plot
    PLASMA_FIG_SUB=geom48 python sim/run_sensor48.py all

센서 세 가지 (hybrid/sensor.py): 기판면 직접(문서 48 1판), 1 cm + 고정 비(압력 모름), 1 cm + 압력계 보정.
결과: figures/hybrid/geom48/sensor48/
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

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run_lot43 as L43  # noqa: E402
import run_zone46 as Z46  # noqa: E402
from hybrid import export, lot  # noqa: E402
from hybrid.closed_loop import IDEAL, IDEAL47, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.sensor import MODES, RatioModel, Sensor, fit_ratio  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(HERE.parent) / "sensor48"
P0, K0 = 250.0, 1.0
PLANTS = (1.0, 0.1, 0.01)
CTRL = 0.1
SISO = replace(IDEAL, g_rho=0.0)                     # 평균만 되먹임 (문서 45)
CONFIGS = {"레시피 고정": ("레시피 고정", IDEAL), "평균만 되먹임": ("되먹임", SISO), "두 출력 되먹임": ("되먹임 + 식별", IDEAL)}


def _ratio(ks: float) -> RatioModel:
    return RatioModel.load(OUT / f"ratio_kappa{ks:g}.npz")


def sensor_for(mode: str, ks: float, p_scale: float = 1.0) -> Sensor:
    if mode == "기판면":
        return Sensor(mode)
    return Sensor(mode, _ratio(ks), _ratio(CTRL), p_scale=p_scale, k0=K0)


# ---------------------------------------------------------------- 비 맞춤
def _ratio_job(ks):
    rm, rows = fit_ratio(Config().with_num(kappa_scale=ks), P0)
    rm.save(OUT / f"ratio_kappa{ks:g}.npz")
    return ks, rm, rows


def ratio() -> None:
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(_ratio_job, PLANTS))
    pts, summ = [], []
    for ks, rm, rows in res:
        pts += [[ks, *r] for r in rows]
        r0 = np.exp(rm(10.0, 1.0))
        dp = (rm(11.0, 1.0) - rm(9.0, 1.0)) / np.log(11.0 / 9.0)
        dk = (rm(10.0, 1.1) - rm(10.0, 1 / 1.1)) / (2 * np.log(1.1))
        summ.append([ks, *np.round(r0, 4), *np.round(dp, 4), *np.round(dk, 4), round(100 * rm.err_max, 4)])
        print(summ[-1], flush=True)
    export.write_csv(OUT / "ratio_points.csv", ["플랜트 κ", "압력 [mTorr]", "k", "비 n_c", "비 n_edge", "비 n̄", "비 ρ"], pts)
    export.write_csv(OUT / "ratio_fit.csv",
                     ["플랜트 κ", "기준 비 n_c", "n_edge", "n̄", "ρ", "d ln 비/d ln p: n_c", "n_edge", "n̄", "ρ",
                      "d ln 비/d ln k: n_c", "n_edge", "n̄", "ρ", "맞춤 최대 오차 [%]"], summ)


# ---------------------------------------------------------------- 압력 계단 뒤 정상상태 (보고서 표 7 꼴)
def steady() -> None:
    tab, surs = L43.load_all()
    rows = []
    for ks in PLANTS:
        plant = surs[ks]
        y_star = np.array(plant(P0, K0, 0.0, p_mtorr=10.0))
        for dp in (0.10, -0.10):
            dist = (lambda t, dp=dp: {"p_mtorr": 10.0 * (1 + dp) if t >= 20.0 else 10.0})
            for cname, (mode, s) in CONFIGS.items():
                fb = mode != "레시피 고정"
                for sm in (MODES if fb else ("기판면",)):
                    si = replace(s, integral=fb, ident=False)
                    run = simulate(plant, None, [], 60.0, si, dist=dist, r0=tuple(y_star), K_table=tab, start=(P0, K0, 0.0),
                                   sensor=sensor_for(sm, ks))
                    a = run.arrays()
                    sel = a["t"] >= 55.0
                    dn = 100 * (np.mean(a["n_bar"][sel]) / y_star[0] - 1)   # 보고서 표 7 과 같은 선형 %
                    dr = 100 * (np.mean(a["rho"][sel]) / y_star[1] - 1)
                    rows.append([ks, f"압력 {100 * dp:+.0f} %", cname, sm if fb else "—", round(dn, 3), round(dr, 3),
                                 round(float(np.mean(a["P"][sel])), 1), round(float(np.mean(a["k"][sel])), 4)])
                    print(rows[-1], flush=True)
    export.write_csv(OUT / "steady.csv", ["플랜트 κ", "외란", "제어 구성", "센서", "기판면 Δn̄ [%]", "기판면 Δρ [%]", "P [W]", "k"], rows)


# ---------------------------------------------------------------- 25장 로트
SEASONED = dict(dist_scale=0.0, T_amb=330.0)          # 첫 웨이퍼 없음: 벽은 길든 온도(T_wall_ref 330 K, 기체 300 K)에 머문다
SCEN = {
    "압력 계단 ±10 %": (dict(p_step=0.10, **SEASONED), 1.0),
    "압력 드리프트 ±5 %": (dict(p_drift=0.05, **SEASONED), 1.0),
    "압력 드리프트 ±10 %": (dict(p_drift=0.10, **SEASONED), 1.0),
    "압력 드리프트 ±5 %, 효과 ×2.5": (dict(p_drift=0.05, **SEASONED), 2.5),
}


def _lot_job(args):
    name, ks = args
    tab, surs = L43.load_all()
    over, ps = SCEN[name]
    sc = replace(lot.Scenario(T_p=30.0), **over)
    sens = L43.sens_for(sc)
    plant = surs[ks].with_p_scale(ps)
    rows = []
    for cname, (mode, s) in CONFIGS.items():
        for sm in (MODES if mode != "레시피 고정" else ("기판면",)):
            r = lot.run_lot(plant, sc, mode, tab, sens, P0, K0, s=s, keep_trace=False, sensor=sensor_for(sm, ks, ps))
            ws = r["wafers"]
            rows.append([name, ks, cname, sm if mode != "레시피 고정" else "—", r["n_fail"], r["n_fail_target"],
                         sum(w["D_n"] > lot.SPEC["n"] for w in ws), sum(w["D_rho"] > lot.SPEC["rho"] for w in ws),
                         round(100 * r["worst_D_n"], 3), round(100 * r["worst_D_rho"], 3)])
            print(rows[-1], flush=True)
    return rows


def lots() -> None:
    jobs = [(nm, ks) for nm in SCEN for ks in PLANTS]
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(_lot_job, jobs))
    export.write_csv(OUT / "lots.csv", ["시나리오", "플랜트 κ", "제어 구성", "센서", "규격 밖 웨이퍼", "설계 목표 밖 웨이퍼",
                                        "n̄ 규격 밖", "ρ 규격 밖", "최악 D_n̄ [%]", "최악 D_ρ [%]"], [r for rs in res for r in rs])


# ---------------------------------------------------------------- 한 영역 유지 (직접 풀이)
def _zone_job(args):
    hold, ks, sm = args
    t, dz, run, t_step = Z46.loop_run(hold, ks, IDEAL47, sensor_for(sm, ks))
    q = Z46.loop_summary(hold, t, dz, t_step)
    row = [hold, ks, sm, round(run.ident.get("lam_hat", np.nan), 3), *np.round(q["after_step"], 3), round(q["held_move"], 3),
           *np.round(q["after_press"], 3), round(q["held_press"], 3), round(q["t90"], 2)]
    ts = t - t_step
    keep = (ts >= Z46.T_PRESS - Z46.T_STEP - 2.0) | (np.arange(t.size) % 5 == 0)
    tr = [[hold, ks, sm, round(float(x), 2), *np.round(v, 4)] for x, v, kp in zip(ts, dz, keep) if kp]
    print(row, flush=True)
    return row, tr


def zone() -> None:
    jobs = [(h, ks, sm) for sm in ("고정 비", "압력계 보정") for h in Z46.ROWS for ks in PLANTS]
    with ProcessPoolExecutor(3) as ex:
        res = list(ex.map(_zone_job, jobs))
    export.write_csv(OUT / "zone.csv", ["유지할 양", "플랜트 κ", "센서", "λ̂", "계단 뒤 중앙 [%]", "계단 뒤 가장자리 [%]", "계단 뒤 평균 [%]",
                                        "계단 뒤 밀도비 [%]", "이동 중 유지 대상의 최대 이동 [%]", "압력 계단 뒤 중앙 [%]",
                                        "압력 계단 뒤 가장자리 [%]", "압력 계단 뒤 평균 [%]", "압력 계단 뒤 밀도비 [%]",
                                        "압력 계단 때 유지 대상의 최대 이동 [%]", "옮기는 쪽 90 % 도달 [s]"], [r for r, _ in res])
    export.write_csv(OUT / "zone_traces.csv", ["유지할 양", "플랜트 κ", "센서", "계단 뒤 시각 [s]", "중앙 [%]", "가장자리 [%]", "평균 [%]",
                                               "밀도비 [%]"], [x for _, tr in res for x in tr])


# ---------------------------------------------------------------- 보고서 그림용 시계열
FIG_CASES = (("두 출력 되먹임", "기판면"), ("두 출력 되먹임", "고정 비"), ("두 출력 되먹임", "압력계 보정"), ("평균만 되먹임", "고정 비"))


def stepfig_data() -> None:
    """압력 +10 % 계단(20 s), 플랜트 κ × 0.1: 기판면 참값 n̄·ρ 와 P, k 시계열 (보고서 그림 8 꼴)."""
    tab, surs = L43.load_all()
    plant = surs[CTRL]
    y_star = np.array(plant(P0, K0, 0.0, p_mtorr=10.0))
    dist = (lambda t: {"p_mtorr": 11.0 if t >= 20.0 else 10.0})
    rows = []
    for cname, sm in FIG_CASES:
        mode, s = CONFIGS[cname]
        run = simulate(plant, None, [], 60.0, replace(s, integral=True, ident=False), dist=dist, r0=tuple(y_star), K_table=tab,
                       start=(P0, K0, 0.0), sensor=sensor_for(sm, CTRL))
        a = run.arrays()
        rows += [[cname, sm, round(float(t), 2), round(100 * (n / y_star[0] - 1), 4), round(100 * (r / y_star[1] - 1), 4),
                  round(float(P), 2), round(float(k), 5)] for t, n, r, P, k in zip(a["t"], a["n_bar"], a["rho"], a["P"], a["k"])]
    export.write_csv(OUT / "step_traces.csv", ["제어 구성", "센서", "시각 [s]", "기판면 Δn̄ [%]", "기판면 Δρ [%]", "P [W]", "k"], rows)


def lotfig_data() -> None:
    """압력 드리프트 ±5 %, 플랜트 κ × 0.1: 웨이퍼별 기판면 오차 (보고서 그림 9 (b) 꼴)."""
    tab, surs = L43.load_all()
    over, ps = SCEN["압력 드리프트 ±5 %"]
    sc = replace(lot.Scenario(T_p=30.0), **over)
    sens = L43.sens_for(sc)
    rows = []
    for cname, sm in (("레시피 고정", "기판면"),) + FIG_CASES:
        mode, s = CONFIGS[cname]
        r = lot.run_lot(surs[CTRL], sc, mode, tab, sens, P0, K0, s=s, keep_trace=False, sensor=sensor_for(sm, CTRL))
        rows += [[cname, sm if mode != "레시피 고정" else "—", w["wafer"], round(100 * w["D_n"], 4), round(100 * w["D_rho"], 4)]
                 for w in r["wafers"]]
    export.write_csv(OUT / "lot_wafers.csv", ["제어 구성", "센서", "웨이퍼", "D_n̄ [%]", "D_ρ [%]"], rows)


# ---------------------------------------------------------------- 그림
def plot() -> None:
    import csv

    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    rd = lambda p: list(csv.DictReader(open(p, encoding="utf-8")))
    # 그림 1: 압력 +5 % 계단 때 유지 대상(기판면 참값). 센서 세 가지, 플랜트 κ × 0.1
    z0 = rd(Z46.OUT / "loop_traces.csv")
    zs = rd(OUT / "zone_traces.csv")
    hcol = {"평균 유지": "평균 [%]", "가장자리 유지": "가장자리 [%]", "중앙 유지": "중앙 [%]"}
    ttl = {"평균 유지": "(a) 유지 대상: 웨이퍼 평균", "가장자리 유지": "(b) 유지 대상: 가장자리", "중앙 유지": "(c) 유지 대상: 중앙"}
    col = {"기판면": INK, "고정 비": ORANGE, "압력계 보정": BLUE}
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.7), constrained_layout=True, sharey=True)
    t_p = Z46.T_PRESS - Z46.T_STEP
    for ax, hold in zip(axs, Z46.ROWS):
        for sm in col:
            rows = ([r for r in z0 if r["유지할 양"] == hold and float(r["플랜트 κ"]) == CTRL and r["전력 명령"] == "전력 동기화"]
                    if sm == "기판면" else [r for r in zs if r["유지할 양"] == hold and float(r["플랜트 κ"]) == CTRL and r["센서"] == sm])
            x = np.array([float(r["계단 뒤 시각 [s]"]) for r in rows]); y = np.array([float(r[hcol[hold]]) for r in rows])
            m = (x >= t_p - 2) & (x <= t_p + 12)
            ax.plot(x[m] - t_p, y[m], color=col[sm], lw=1.3)
        ax.axhline(0, color=MUTED, lw=0.6); ax.axhline(-1, color=MUTED, lw=0.6, ls=":"); ax.axhline(1, color=MUTED, lw=0.6, ls=":")
        ax.set(xlabel="압력 +5 % 뒤 시각 [s]")
        ax.set_title(ttl[hold], fontsize=8.5, loc="left")
    axs[0].set_ylabel("기판면 유지 대상의 변화 [%]")
    hs = [Line2D([], [], color=c, lw=1.3) for c in col.values()]
    fig.legend(hs, ["기판면 직접 측정", "1 cm 측정 + 고정 비", "1 cm 측정 + 압력계 보정"], loc="outside lower center", ncol=3,
               frameon=False, fontsize=7.5)
    fig.savefig(OUT / "sensor48_zone_pressure.png", dpi=150)
    plt.close(fig)

    LAB = {("두 출력 되먹임", "기판면"): "전력 + 전류비, 기판면 직접 측정", ("두 출력 되먹임", "고정 비"): "전력 + 전류비, 1 cm + 고정 비",
           ("두 출력 되먹임", "압력계 보정"): "전력 + 전류비, 1 cm + 압력계 보정", ("평균만 되먹임", "고정 비"): "전력만, 1 cm + 고정 비",
           ("레시피 고정", "—"): "레시피 고정"}
    STY = {("두 출력 되먹임", "기판면"): (INK, "-"), ("두 출력 되먹임", "고정 비"): (ORANGE, "-"),
           ("두 출력 되먹임", "압력계 보정"): (BLUE, "--"), ("평균만 되먹임", "고정 비"): (ORANGE, ":"), ("레시피 고정", "—"): (MUTED, "-")}
    # 그림 2: 압력 +10 % 계단 (보고서 그림 8 대체)
    tr = rd(OUT / "step_traces.csv")
    fig, axs = plt.subplots(2, 2, figsize=(7.2, 4.8), constrained_layout=True, sharex=True)
    for (cn, sm) in FIG_CASES:
        r = [x for x in tr if x["제어 구성"] == cn and x["센서"] == sm]
        t = np.array([float(x["시각 [s]"]) for x in r])
        c, ls = STY[(cn, sm)]
        for ax, key in zip(axs.ravel(), ("기판면 Δn̄ [%]", "기판면 Δρ [%]", "P [W]", "k")):
            ax.plot(t, [float(x[key]) for x in r], color=c, ls=ls, lw=1.3, label=LAB[(cn, sm)])
    for ax, (yl, band) in zip(axs.ravel(), (("기판면 평균 밀도 변화 [%]", 1.0), ("기판면 밀도비 변화 [%]", 2.0), ("총전력 P [W]", None), ("전류비 k", None))):
        if band:
            ax.axhspan(-band, band, color=MUTED, alpha=0.12, lw=0)
        ax.axvline(20.0, color=INK, lw=0.6, ls="--")
        ax.set_ylabel(yl)
    for ax in axs[1]:
        ax.set_xlabel("시각 [s]")
    axs[0, 0].legend(fontsize=6.8, frameon=False, loc="lower left")
    fig.savefig(OUT / "sensor48_pressure_step.png", dpi=150)
    plt.close(fig)
    # 그림 3: 로트 (보고서 그림 9 (b) 대체)
    lw = rd(OUT / "lot_wafers.csv")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.3), constrained_layout=True, sharex=True)
    for key in [("레시피 고정", "—")] + list(FIG_CASES):
        r = [x for x in lw if x["제어 구성"] == key[0] and x["센서"] == key[1]]
        w = [int(x["웨이퍼"]) for x in r]
        c, ls = STY[key]
        for ax, col_, spec in zip(axs, ("D_n̄ [%]", "D_ρ [%]"), (1.0, 2.0)):
            ax.plot(w, [max(float(x[col_]), 1e-3) for x in r], color=c, ls=ls, lw=1.2, marker="o", ms=2.5, label=LAB[key])
    for ax, spec, yl in zip(axs, (1.0, 2.0), ("웨이퍼 평균 |Δn̄| (기판면) [%]", "웨이퍼 평균 |Δρ| (기판면) [%]")):
        ax.axhline(spec, color=INK, lw=1.0); ax.axhline(spec / 2, color=INK, lw=0.7, ls="--")
        ax.set(yscale="log", ylim=(1e-3, 10), xlabel="웨이퍼", ylabel=yl)
    hs, ls_ = axs[0].get_legend_handles_labels()
    fig.legend(hs, ls_, loc="outside lower center", ncol=3, frameon=False, fontsize=6.8)
    fig.savefig(OUT / "sensor48_lot_drift5.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd in ("ratio", "all"):
        ratio()
    if cmd in ("steady", "all"):
        steady()
    if cmd in ("lots", "all"):
        lots()
    if cmd in ("zone", "all"):
        zone()
    if cmd in ("figdata", "all"):
        stepfig_data()
        lotfig_data()
    if cmd in ("plot", "all"):
        plot()
