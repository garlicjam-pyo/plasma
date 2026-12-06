"""제어기 구성 고정(1단계)과 웨이퍼·로트 시뮬레이션(3·4단계) (docs/43).

    python sim/run_lot43.py prep       # K̂ 표(제어기 모델 κ × 0.1)와 플랜트 대리 모델 세 개 (2코어 약 4분)
    python sim/run_lot43.py step       # 1단계 회귀: ρ 목표 계단, 물리 플랜트 다섯 개 × (실행 중 재선형화 / K̂ 표) (약 6분)
    python sim/run_lot43.py bigstep    # 1단계 회귀: 큰 계단(K̂ 를 다시 읽는 경우), 플랜트 두 개 (약 3분)
    python sim/run_lot43.py sweep      # 공정 단계 길이·이송 시간·플랜트·제어 구성 훑기 (대리 모델, 약 2분)
    python sim/run_lot43.py pressure   # 5단계: 압력 외란 로트 (대리 모델, 약 3분)
    python sim/run_lot43.py validate   # 대표 로트 하나를 직접 풀이로 다시 돌려 대리 모델과 대조 (약 7분)
    python sim/run_lot43.py plot

결과: figures/hybrid/lot43/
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
from hybrid import export, ktable, lot, surrogate  # noqa: E402
from hybrid.closed_loop import IDEAL, LoopSettings, controller_model, metrics, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "lot43"
PLANTS = (1.0, 0.1, 0.01)
P0, K0 = 250.0, 1.0                     # 기준점 (Lee 2013 운전점, 문서 48. 문서 25–47 은 300 W)


def _sur_path(ks: float) -> Path:
    return OUT / f"surrogate_kappa{ks:g}.npz"


def _build_sur(ks: float):
    sur, smp = surrogate.build(Config().with_num(kappa_scale=ks))
    sur.save(_sur_path(ks))
    return ks, sur.err_fit, sur.err_val, sur.rms_val


def prep() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with ProcessPoolExecutor(2) as ex:
        futs = [ex.submit(_build_sur, ks) for ks in PLANTS]
        tab = ktable.build(controller_model(Config()), verbose=True)
        tab.save(OUT / "ktable.csv")
        rows = []
        for f in futs:
            ks, ef, ev, rv = f.result()
            rows.append([ks, *np.round(100 * ef, 4), *np.round(100 * ev, 4), *np.round(100 * rv, 4)])
            print("대리 모델 κ", ks, rows[-1], flush=True)
    export.write_csv(OUT / "surrogate_accuracy.csv",
                     ["플랜트 κ", "맞춤 최대 ln n̄ [%]", "맞춤 최대 ln ρ [%]", "검증 최대 ln n̄ [%]", "검증 최대 ln ρ [%]",
                      "검증 RMS ln n̄ [%]", "검증 RMS ln ρ [%]"], rows)
    # 표 점검: 기준점에서 표 값과 직접 구한 K̂
    from hybrid.control import control_jacobian
    Kd = control_jacobian(controller_model(Config())).J_norm[:, :2]
    Kt = tab.K(P0, K0)
    print("기준점 K̂ 직접", np.round(Kd, 4).tolist(), "표", np.round(Kt, 4).tolist())


def load_all():
    tab = ktable.load(OUT / "ktable.csv")
    surs = {ks: surrogate.load(_sur_path(ks)) for ks in PLANTS}
    return tab, surs


# ---------------------------------------------------------------- 1단계 회귀 (물리 플랜트)
STEP, T_STEP = -0.12, 15.0
STEP_PLANTS = (1.0, 0.3, 0.1, 0.03, 0.01)


def _step_job(args):
    pk, kind, sname = args
    cfg = Config()
    plant = cfg.with_num(kappa_scale=pk)
    model = controller_model(cfg)
    s = {"문서 41 설정 (잡음 0)": replace(LoopSettings(), noise=0.0), "이상 진단 설정": IDEAL,
         "이상 진단, 식별 없음": replace(IDEAL, ident=False)}[sname]
    tab = ktable.load(OUT / "ktable.csv") if kind == "K̂ 표" else None
    r0 = simulate(plant, model, [], 0.0, replace(s, ident=False)).rho[0]
    target = r0 * np.exp(STEP)
    run = simulate(plant, model, [(T_STEP, target)], T_STEP + 60.0, s, K_table=tab)
    m = metrics(run, T_STEP - s.dt, target, run.n_bar[0])
    a = run.arrays()
    pre = a["t"] < T_STEP - 0.5
    exc = float(np.max(np.abs(np.log(a["rho"][pre] / a["rho"][0]))) * 100)
    idn = run.ident or {}
    relin = sum(1 for _, e in run.events if "K̂" in e)
    row = [pk, kind, sname, round(idn.get("lam_raw", np.nan), 4), round(idn.get("lam_hat", 1.0), 4),
           round(idn.get("t_end", np.nan), 2), round(exc, 3), *(round(v, 3) for v in m.values()), relin]
    print(row, flush=True)
    tr = [[pk, kind, sname, float(t), float(x), float(y)] for t, x, y in zip(a["t"], a["rho"] / target, a["n_bar"] / a["n_bar"][0])]
    return row, tr


def step() -> None:
    jobs = [(pk, kind, sn) for pk in STEP_PLANTS for kind in ("실행 중 재선형화", "K̂ 표")
            for sn in ("문서 41 설정 (잡음 0)", "이상 진단 설정")]
    jobs += [(pk, "K̂ 표", "이상 진단, 식별 없음") for pk in STEP_PLANTS]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_step_job, jobs))
    export.write_csv(OUT / "step_regression.csv",
                     ["플랜트 κ", "K̂ 출처", "설정", "λ 측정", "λ̂", "식별 끝 [s]", "식별 중 ρ 최대 이동 [%]", "넘침 [%]",
                      "정상상태 오차 [%]", "정착 [s]", "n̄ 최대 변화 [%]", "K̂ 갱신 횟수"], [r for r, _ in res])
    export.write_csv(OUT / "step_traces.csv", ["플랜트 κ", "K̂ 출처", "설정", "t [s]", "ρ/ρ*", "n̄/n̄₀"],
                     [x for _, tr in res for x in tr])


def _big_job(args):
    pk, kind = args
    cfg = Config()
    plant = cfg.with_num(kappa_scale=pk)
    model = controller_model(cfg)
    tab = ktable.load(OUT / "ktable.csv") if kind == "K̂ 표" else None
    s = replace(IDEAL, ident=False)
    r0 = simulate(plant, model, [], 0.0, s).rho[0]
    target = r0 * np.exp(BIG)
    run = simulate(plant, model, [(5.0, target)], 65.0, s, K_table=tab)
    m = metrics(run, 5.0 - s.dt, target, run.n_bar[0])
    relin = sum(1 for _, e in run.events if "K̂" in e)
    row = [pk, kind, BIG, *(round(v, 3) for v in m.values()), relin, round(run.final["k_set"], 4), round(run.final["P"], 2)]
    print(row, flush=True)
    return row


BIG = -0.4


def bigstep() -> None:
    """큰 목표 계단(ln ρ −0.4): 신뢰 영역을 벗어나 K̂ 를 다시 읽는 경우. 표와 실행 중 재선형화가 같은지 본다."""
    jobs = [(pk, kind) for pk in (1.0, 0.01) for kind in ("실행 중 재선형화", "K̂ 표")]
    with ProcessPoolExecutor(2) as ex:
        rows = list(ex.map(_big_job, jobs))
    export.write_csv(OUT / "step_big.csv", ["플랜트 κ", "K̂ 출처", "계단 Δln ρ", "넘침 [%]", "정상상태 오차 [%]", "정착 [s]",
                                            "n̄ 최대 변화 [%]", "K̂ 갱신 횟수", "끝 k", "끝 P [W]"], rows)


# ---------------------------------------------------------------- 로트
def sens_for(sc: lot.Scenario) -> dict:
    """외란 피드포워드 감도: 제어기 모델(κ × 0.1)을 직접 풀어 구한다 (길든 벽 온도에서)."""
    model = controller_model(Config())
    T_ref = lot.Disturbance(sc).T_ref

    def f(P, k, phi=0.0, **d):
        s = solve_point(model.with_op(P_tot=P, k=k, **d))
        return s.metrics.n_bar, s.metrics.rho
    return lot.ff_sensitivities(f, P0, K0, T_ref)


T_PS = (30.0, 60.0, 90.0, 120.0, 180.0)
T_OS = (40.0, 80.0, 120.0)
SWEEP_MODES = ("레시피 고정", "되먹임", "되먹임 + 식별", "되먹임 + 외란 FF", "전체 (FF + 식별 + 되먹임)")


def _sweep_job(args):
    T_p, T_o, duty_scaled, dist_scale, ks = args
    tab, surs = load_all()
    sc = lot.Scenario(T_p=T_p, T_o=T_o, duty_scaled=duty_scaled, dist_scale=dist_scale)
    sens = sens_for(sc)
    rows, waf = [], []
    for mode in SWEEP_MODES:
        r = lot.run_lot(surs[ks], sc, mode, tab, sens, P0, K0, keep_trace=False)
        idn = r["ident"]
        rows.append([T_p, T_o, round(sc.duty, 3), int(duty_scaled), dist_scale, ks, mode, r["n_fail"], r["n_fail_target"],
                     round(100 * r["worst_D_n"], 3), round(100 * r["worst_D_rho"], 3),
                     round(100 * r["wafers"][0]["D_n"], 3), round(100 * r["wafers"][0]["D_rho"], 3),
                     round(r["T_ref"], 2), round(idn.get("lam_hat", np.nan), 3)])
        for w in r["wafers"]:
            waf.append([T_p, T_o, int(duty_scaled), dist_scale, ks, mode, w["wafer"], round(100 * w["D_n"], 4),
                        round(100 * w["D_rho"], 4), round(100 * w["mean_n"], 4), round(100 * w["mean_rho"], 4),
                        round(100 * w["max_n"], 4), round(100 * w["max_rho"], 4), w["out_n_s"], w["out_rho_s"],
                        int(w["pass_spec"])])
    print(T_p, T_o, duty_scaled, dist_scale, ks, [(r[6][:6], r[7]) for r in rows], flush=True)
    return rows, waf


def sweep() -> None:
    jobs = [(tp, 80.0, True, 1.0, ks) for tp in T_PS for ks in PLANTS]
    jobs += [(tp, to, True, 1.0, 1.0) for tp in T_PS for to in T_OS if to != 80.0]
    jobs += [(tp, 80.0, False, 1.0, 1.0) for tp in T_PS]                 # 길든 벽 상승이 공정과 무관한 경우
    jobs += [(tp, 80.0, True, ds, 1.0) for tp in T_PS for ds in (2.0, 3.0)]  # 외란 크기 배율
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_sweep_job, jobs))
    export.write_csv(OUT / "sweep.csv",
                     ["공정 T_p [s]", "이송 T_o [s]", "듀티", "벽 상승 듀티 비례", "외란 배율", "플랜트 κ", "제어 구성",
                      "규격 밖 웨이퍼", "설계 목표 밖 웨이퍼", "최악 D_n̄ [%]", "최악 D_ρ [%]", "1번 D_n̄ [%]", "1번 D_ρ [%]",
                      "길든 벽 온도 [K]", "λ̂"], [r for rows, _ in res for r in rows])
    export.write_csv(OUT / "sweep_wafers.csv",
                     ["공정 T_p [s]", "이송 T_o [s]", "벽 상승 듀티 비례", "외란 배율", "플랜트 κ", "제어 구성", "웨이퍼",
                      "D_n̄ [%]", "D_ρ [%]", "평균 n̄ 오차 [%]", "평균 ρ 오차 [%]", "최대 n̄ [%]", "최대 ρ [%]",
                      "n̄ ±1 % 밖 [s]", "ρ ±2 % 밖 [s]", "규격 통과"], [w for _, waf in res for w in waf])


def main_lot(T_p: float, T_o: float = 80.0) -> None:
    """선정한 공정의 핵심 그림용 시계열 (플랜트 세 개 × 레시피 고정 / 되먹임 / 전체)."""
    tab, surs = load_all()
    sc = lot.Scenario(T_p=T_p, T_o=T_o)
    sens = sens_for(sc)
    rows = []
    for ks in PLANTS:
        for mode in ("레시피 고정", "되먹임", "전체 (FF + 식별 + 되먹임)"):
            r = lot.run_lot(surs[ks], sc, mode, tab, sens, P0, K0)
            rows += [[ks, mode, round(t, 2), w, round(100 * a, 4), round(100 * b, 4), round(P, 3), round(k, 5)]
                     for t, w, a, b, P, k in r["trace"]]
    export.write_csv(OUT / f"main_traces_Tp{T_p:g}.csv",
                     ["플랜트 κ", "제어 구성", "로트 시각 [s]", "웨이퍼", "n̄ 오차 [%]", "ρ 오차 [%]", "P [W]", "k"], rows)


def validate(T_p: float = 30.0, ks: float = 1.0, mode: str = "전체 (FF + 식별 + 되먹임)", n_wafers: int = 25) -> None:
    """같은 로트를 대리 모델과 직접 풀이로 돌려 웨이퍼별 도즈 오차를 대조한다."""
    tab, surs = load_all()
    sc = lot.Scenario(T_p=T_p, n_wafers=n_wafers)
    sens = sens_for(sc)
    rows = []
    for mode_ in ("레시피 고정", mode):
        r_s = lot.run_lot(surs[ks], sc, mode_, tab, sens, P0, K0, keep_trace=False)
        r_p = lot.run_lot(Config().with_num(kappa_scale=ks), sc, mode_, tab, sens, P0, K0, keep_trace=False)
        for ws, wp in zip(r_s["wafers"], r_p["wafers"]):
            rows.append([ks, T_p, mode_, ws["wafer"], round(100 * ws["D_n"], 4), round(100 * wp["D_n"], 4),
                         round(100 * ws["D_rho"], 4), round(100 * wp["D_rho"], 4),
                         round(100 * ws["max_rho"], 4), round(100 * wp["max_rho"], 4)])
        print(mode_, "규격 밖 (대리/직접):", r_s["n_fail"], r_p["n_fail"], flush=True)
    export.write_csv(OUT / "validate_direct.csv",
                     ["플랜트 κ", "공정 T_p [s]", "제어 구성", "웨이퍼", "D_n̄ 대리 [%]", "D_n̄ 직접 [%]", "D_ρ 대리 [%]",
                      "D_ρ 직접 [%]", "최대 ρ 대리 [%]", "최대 ρ 직접 [%]"], rows)


# ---------------------------------------------------------------- 5단계: 압력 외란
P_SCEN = {
    # 이름: (Scenario 덮어쓰기, 압력 효과 배율)
    # 문서 48부터 T_amb 330 K: 첫 웨이퍼가 없으면 벽은 길든 온도에 있다 (문서 43–47 은 300 K 로 둬서 기체가 270 K 였다)
    "압력 계단 ±10 %": (dict(p_step=0.10, dist_scale=0.0, T_amb=330.0), 1.0),
    "압력 계단 ±10 %, 효과 ×2.5": (dict(p_step=0.10, dist_scale=0.0, T_amb=330.0), 2.5),
    "압력 드리프트 ±5 %": (dict(p_drift=0.05, dist_scale=0.0, T_amb=330.0), 1.0),
    "압력 드리프트 ±5 %, 효과 ×2.5": (dict(p_drift=0.05, dist_scale=0.0, T_amb=330.0), 2.5),
    "첫 웨이퍼 + 계단 ±10 % + 드리프트 ±5 %": (dict(p_step=0.10, p_drift=0.05), 1.0),
}
P_MODES = ("레시피 고정", "되먹임", "전체 (FF + 식별 + 되먹임)")


def _p_job(args):
    name, T_p, ks = args
    tab, surs = load_all()
    over, ps = P_SCEN[name]
    sc = replace(lot.Scenario(T_p=T_p), **over)
    sens = sens_for(sc)
    plant = surs[ks].with_p_scale(ps)
    rows, waf, tr = [], [], []
    for mode in P_MODES:
        r = lot.run_lot(plant, sc, mode, tab, sens, P0, K0, keep_trace=True)
        ws = r["wafers"]
        rows.append([name, T_p, ks, mode, r["n_fail"], r["n_fail_target"], round(100 * r["worst_D_n"], 3),
                     round(100 * r["worst_D_rho"], 3), round(100 * max(w["max_n"] for w in ws), 3),
                     round(100 * max(w["max_rho"] for w in ws), 3), round(sum(w["out_n_s"] for w in ws), 2),
                     round(sum(w["out_rho_s"] for w in ws), 2)])
        for w in ws:
            waf.append([name, T_p, ks, mode, w["wafer"], round(100 * w["D_n"], 4), round(100 * w["D_rho"], 4),
                        round(100 * w["mean_n"], 4), round(100 * w["mean_rho"], 4), int(w["pass_spec"])])
        if ks == 0.1 and T_p == 30.0:
            tr += [[name, mode, round(t, 2), wi, round(100 * a, 4), round(100 * b, 4)] for t, wi, a, b, _, _ in r["trace"]
                   if wi <= 2]
    print(name, T_p, ks, [(x[3][:6], x[4], x[6], x[7]) for x in rows], flush=True)
    return rows, waf, tr


def pressure() -> None:
    jobs = [(nm, tp, ks) for nm in P_SCEN for tp in (30.0, 90.0) for ks in PLANTS]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_p_job, jobs))
    export.write_csv(OUT / "pressure.csv",
                     ["시나리오", "공정 T_p [s]", "플랜트 κ", "제어 구성", "규격 밖 웨이퍼", "설계 목표 밖 웨이퍼", "최악 D_n̄ [%]",
                      "최악 D_ρ [%]", "최대 순간 n̄ [%]", "최대 순간 ρ [%]", "n̄ ±1 % 밖 합계 [s]", "ρ ±2 % 밖 합계 [s]"],
                     [r for rows, _, _ in res for r in rows])
    export.write_csv(OUT / "pressure_wafers.csv",
                     ["시나리오", "공정 T_p [s]", "플랜트 κ", "제어 구성", "웨이퍼", "D_n̄ [%]", "D_ρ [%]", "평균 n̄ 오차 [%]",
                      "평균 ρ 오차 [%]", "규격 통과"], [w for _, waf, _ in res for w in waf])
    export.write_csv(OUT / "pressure_traces.csv", ["시나리오", "제어 구성", "로트 시각 [s]", "웨이퍼", "n̄ 오차 [%]", "ρ 오차 [%]"],
                     [x for _, _, tr in res for x in tr])


# ---------------------------------------------------------------- 그림
def _read(name: str) -> list:
    import csv
    with open(OUT / name, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def plot(T_p_main: float = 30.0) -> None:
    import matplotlib.pyplot as plt
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    GREEN = "#2a9d55"
    FLOOR = 1e-4
    COL = {"레시피 고정": MUTED, "되먹임": ORANGE, "전체 (FF + 식별 + 되먹임)": BLUE}
    LAB = {"레시피 고정": "레시피 고정", "되먹임": "되먹임만", "전체 (FF + 식별 + 되먹임)": "전체 (외란 FF + 식별 + 되먹임)"}

    # ---- 그림 1: 핵심 그림. 웨이퍼별 도즈 오차 (플랜트 세 개) + 첫 웨이퍼 시계열
    waf = [r for r in _read("sweep_wafers.csv") if float(r["공정 T_p [s]"]) == T_p_main and float(r["이송 T_o [s]"]) == 80.0
           and r["벽 상승 듀티 비례"] == "1" and float(r["외란 배율"]) == 1.0]
    fig, axs = plt.subplots(2, 2, figsize=(7.2, 6.2), constrained_layout=True)
    marks = {1.0: "o", 0.1: "s", 0.01: "^"}
    for j, (key, spec, ttl) in enumerate((("D_n̄ [%]", 1.0, "평균 밀도 n̄"), ("D_ρ [%]", 2.0, "밀도비 ρ"))):
        ax = axs[0, j]
        for mode in COL:
            for ks, mk in marks.items():
                rows = [r for r in waf if r["제어 구성"] == mode and float(r["플랜트 κ"]) == ks]
                x = [int(r["웨이퍼"]) for r in rows]; y = [max(float(r[key]), FLOOR) for r in rows]
                ax.plot(x, y, marker=mk, ms=3.5, lw=0.9, color=COL[mode], mfc="white" if ks != 0.1 else COL[mode],
                        label=(LAB[mode] if ks == 0.1 else None))
        ax.axhline(spec, color=INK, lw=1.0)
        ax.axhline(spec / 2, color=INK, lw=0.8, ls="--")
        xl = 20
        ax.text(xl, spec * 1.1, "규격", va="bottom", ha="center", fontsize=8, color=INK)
        ax.text(xl, spec / 2 / 1.1, "설계 목표", va="top", ha="center", fontsize=8, color=INK)
        ax.set_yscale("log"); ax.set_ylim(FLOOR * 0.8, 300); ax.set_xlim(0.5, 25.5)
        ax.set(xlabel="로트 안 웨이퍼 순서", ylabel=f"웨이퍼 도즈 오차 {key.split()[0]} [%]",
               title=f"({'ab'[j]}) {ttl}: 웨이퍼마다 공정 시간 평균 오차")
    axs[0, 0].legend(frameon=False, fontsize=7.5, loc="upper right")
    from matplotlib.lines import Line2D
    hs = [Line2D([], [], marker=mk, color=INK, mfc="white" if ks != 0.1 else INK, lw=0, ms=4) for ks, mk in marks.items()]
    axs[0, 1].legend(hs, [f"플랜트 κ×{ks:g}" for ks in marks], frameon=False, fontsize=7.5, loc="upper left",
                     title="10⁻⁴ % 미만은 아래 끝", title_fontsize=7)
    tr = _read(f"main_traces_Tp{T_p_main:g}.csv")
    for j, (key, band, ttl) in enumerate((("n̄ 오차 [%]", 1.0, "평균 밀도"), ("ρ 오차 [%]", 2.0, "밀도비"))):
        ax = axs[1, j]
        for mode in COL:
            rows = [r for r in tr if r["제어 구성"] == mode and float(r["플랜트 κ"]) == 0.1 and r["웨이퍼"] == "1"]
            ax.plot([float(r["로트 시각 [s]"]) for r in rows], [float(r[key]) for r in rows], color=COL[mode], lw=1.4,
                    label=LAB[mode])
        ax.axhspan(-band, band, color=MUTED, alpha=0.12, lw=0)
        ax.axhline(0, color=MUTED, lw=0.7)
        ax.set(xlabel="첫 웨이퍼 플라즈마를 켠 뒤 시간 [s]", ylabel=key, xlim=(0, T_p_main),
               title=f"({'cd'[j]}) 첫 웨이퍼의 {ttl} 오차 (플랜트 κ×0.1)")
    axs[1, 1].axvspan(4.0, 7.75, color=GREEN, alpha=0.10, lw=0)
    axs[1, 1].text(5.9, axs[1, 1].get_ylim()[1] * 0.9, "식별", ha="center", va="top", fontsize=8, color=GREEN)
    axs[1, 0].legend(frameon=False, fontsize=7.5, loc="lower right")
    fig.savefig(OUT / "lot43_main.png", dpi=150)
    plt.close(fig)

    # ---- 그림 2: 공정 단계 길이 훑기
    sw = _read("sweep.csv")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 4.0), constrained_layout=True)
    ax = axs[0]
    for T_o, c, ls in ((40.0, MUTED, ":"), (80.0, INK, "-"), (120.0, MUTED, "--")):
        rows = sorted([r for r in sw if float(r["이송 T_o [s]"]) == T_o and r["벽 상승 듀티 비례"] == "1"
                       and float(r["외란 배율"]) == 1.0 and float(r["플랜트 κ"]) == 1.0 and r["제어 구성"] == "레시피 고정"],
                      key=lambda r: float(r["공정 T_p [s]"]))
        ax.plot([float(r["공정 T_p [s]"]) for r in rows], [int(r["규격 밖 웨이퍼"]) for r in rows], marker="o", color=c, ls=ls,
                lw=1.3, label=f"레시피 고정, 이송 {T_o:.0f} s")
    for ds, c in ((2.0, ORANGE), (3.0, "#b54a1e")):
        rows = sorted([r for r in sw if float(r["외란 배율"]) == ds and r["제어 구성"] == "레시피 고정"],
                      key=lambda r: float(r["공정 T_p [s]"]))
        ax.plot([float(r["공정 T_p [s]"]) for r in rows], [int(r["규격 밖 웨이퍼"]) for r in rows], marker="s", color=c,
                lw=1.1, label=f"레시피 고정, 외란 ×{ds:.0f}")
    rows = sorted([r for r in sw if r["제어 구성"] == "전체 (FF + 식별 + 되먹임)" and float(r["외란 배율"]) == 1.0
                   and float(r["이송 T_o [s]"]) == 80.0 and r["벽 상승 듀티 비례"] == "1" and float(r["플랜트 κ"]) == 1.0],
                  key=lambda r: float(r["공정 T_p [s]"]))
    ax.plot([float(r["공정 T_p [s]"]) for r in rows], [int(r["규격 밖 웨이퍼"]) for r in rows], marker="D", color=BLUE, lw=1.3,
            label="되먹임 구성 (모든 시나리오 0장)")
    ax.set(xlabel="공정 단계 길이 T_p [s]", ylabel="25장 중 규격 밖 웨이퍼 [장]", title="(a) 규격 밖 웨이퍼 수", ylim=(-0.5, 10))
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2)
    ax = axs[1]
    for mode, c in (("되먹임", ORANGE), ("전체 (FF + 식별 + 되먹임)", BLUE)):
        for key, ls, nm in (("최악 D_n̄ [%]", "-", "n̄"), ("최악 D_ρ [%]", "--", "ρ")):
            sp = 0.5 if nm == "n̄" else 1.0
            rows = sorted([r for r in sw if r["제어 구성"] == mode and float(r["외란 배율"]) == 1.0
                           and float(r["이송 T_o [s]"]) == 80.0 and r["벽 상승 듀티 비례"] == "1"],
                          key=lambda r: (float(r["플랜트 κ"]), float(r["공정 T_p [s]"])))
            tps = sorted({float(r["공정 T_p [s]"]) for r in rows})
            worst = [max(float(r[key]) for r in rows if float(r["공정 T_p [s]"]) == tp) / sp for tp in tps]
            ax.plot(tps, worst, marker="o", ms=3.5, color=c, ls=ls, lw=1.3, label=f"{LAB[mode]}, {nm}")
    ax.axhline(1.0, color=INK, lw=1.0)
    ax.text(178, 1.0, "설계 목표", ha="right", va="bottom", fontsize=8)
    ax.set(xlabel="공정 단계 길이 T_p [s]", ylabel="최악 웨이퍼 도즈 오차 ÷ 설계 목표", ylim=(0, 1.1),
           title="(b) 되먹임 구성의 여유 (플랜트 세 개 중 최악)")
    ax.legend(frameon=False, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=1)
    fig.savefig(OUT / "lot43_sweep.png", dpi=150)
    plt.close(fig)

    # ---- 그림 3: 1단계 회귀. 이상 진단에서 ρ 목표 계단 응답
    st = _read("step_traces.csv")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0), constrained_layout=True, sharey=True)
    cols = {1.0: INK, 0.3: "#5b5b57", 0.1: BLUE, 0.03: ORANGE, 0.01: "#b54a1e"}
    for ax, sn, ttl in ((axs[0], "이상 진단 설정", "(a) 시작 식별 사용"), (axs[1], "이상 진단, 식별 없음", "(b) 식별 없음")):
        for pk, c in cols.items():
            rows = [r for r in st if r["설정"] == sn and r["K̂ 출처"] == "K̂ 표" and float(r["플랜트 κ"]) == pk]
            ax.plot([float(r["t [s]"]) for r in rows], [100 * (float(r["ρ/ρ*"]) - 1) for r in rows], color=c, lw=1.2,
                    label=f"플랜트 κ×{pk:g}")
        ax.axhline(0, color=MUTED, lw=0.7); ax.axvline(15.0, color=MUTED, lw=0.7, ls=":")
        ax.set(xlabel="시간 [s]", title=ttl, xlim=(0, 40))
    axs[0].set_ylabel("ρ ÷ 목표 − 1 [%]")
    axs[0].axvspan(4.0, 7.75, color=GREEN, alpha=0.10, lw=0)
    axs[1].legend(frameon=False, fontsize=7.5, loc="upper right")
    fig.savefig(OUT / "lot43_step.png", dpi=150)
    plt.close(fig)

    # ---- 그림 4: 운전점별 K̂ 표
    tab = ktable.load(OUT / "ktable.csv")
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.0), constrained_layout=True)
    Ps = np.exp(tab.lnP); ks_ = np.exp(tab.lnk)
    shades = [MUTED, "#5b5b57", INK, BLUE, ORANGE]
    for i, P in enumerate(Ps):
        axs[0].plot(ks_, tab.K4[i, :, 1, 1], marker="o", ms=3, color=shades[i], lw=1.2, label=f"{P:.0f} W")
        axs[1].plot(ks_, tab.K4[i, :, 0, 1], marker="o", ms=3, color=shades[i], lw=1.2)
    for ax, ttl, yl in ((axs[0], "(a) 전류비 → 밀도비 이득", "K̂_ρk = ∂ln ρ/∂ln k"),
                        (axs[1], "(b) 전류비 → 평균 밀도 이득", "K̂_nk = ∂ln n̄/∂ln k")):
        from matplotlib.ticker import NullFormatter
        ax.set_xscale("log"); ax.set_xticks([0.4, 0.63, 1.0, 1.6, 2.5]); ax.set_xticklabels(["0.4", "0.63", "1", "1.6", "2.5"])
        ax.xaxis.set_minor_formatter(NullFormatter())
        ax.set(xlabel="전류비 k", ylabel=yl, title=ttl)
    axs[0].legend(frameon=False, fontsize=7.5, title="총전력", title_fontsize=7.5)
    fig.savefig(OUT / "lot43_ktable.png", dpi=150)
    plt.close(fig)

    # ---- 그림 5: 압력 외란 (5단계)
    pw = _read("pressure_wafers.csv"); pt = _read("pressure_traces.csv")
    fig, axs = plt.subplots(2, 2, figsize=(7.2, 6.0), constrained_layout=True)
    scen_d = "압력 드리프트 ±5 %, 효과 ×2.5"
    for j, (key, spec, ttl) in enumerate((("D_n̄ [%]", 1.0, "평균 밀도"), ("D_ρ [%]", 2.0, "밀도비"))):
        ax = axs[0, j]
        for mode in COL:
            rows = [r for r in pw if r["시나리오"] == scen_d and r["제어 구성"] == mode and float(r["플랜트 κ"]) == 0.1
                    and float(r["공정 T_p [s]"]) == 30.0]
            ax.plot([int(r["웨이퍼"]) for r in rows], [max(float(r[key]), FLOOR) for r in rows], marker="s", ms=3.5, lw=0.9,
                    color=COL[mode], label=LAB[mode])
        ax.axhline(spec, color=INK, lw=1.0); ax.axhline(spec / 2, color=INK, lw=0.8, ls="--")
        ax.text(8, spec * 1.1, "규격", va="bottom", ha="center", fontsize=8)
        ax.text(8, spec / 2 / 1.1, "설계 목표", va="top", ha="center", fontsize=8)
        ax.set_yscale("log"); ax.set_ylim(1e-3, 300); ax.set_xlim(0.5, 25.5)
        ax.set(xlabel="로트 안 웨이퍼 순서", ylabel=f"웨이퍼 도즈 오차 {key.split()[0]} [%]",
               title=f"({'ab'[j]}) {ttl}: 느린 압력 드리프트")
    axs[0, 0].legend(frameon=False, fontsize=7.5, loc="upper left")
    scen_s = "압력 계단 ±10 %, 효과 ×2.5"
    for j, (key, band, ttl) in enumerate((("n̄ 오차 [%]", 1.0, "평균 밀도"), ("ρ 오차 [%]", 2.0, "밀도비"))):
        ax = axs[1, j]
        for mode in COL:
            for wi in ("1", "2"):
                rows = [r for r in pt if r["시나리오"] == scen_s and r["제어 구성"] == mode and r["웨이퍼"] == wi]
                ax.plot([float(r["로트 시각 [s]"]) for r in rows], [float(r[key]) for r in rows], color=COL[mode], lw=1.3,
                        label=LAB[mode] if wi == "1" else None)
        ax.axhspan(-band, band, color=MUTED, alpha=0.12, lw=0); ax.axhline(0, color=MUTED, lw=0.7)
        ax.axvspan(30.0, 110.0, color=MUTED, alpha=0.06, lw=0)
        ax.text(70.0, ax.get_ylim()[1] * 0.92, "플라즈마 끔 (이송)", ha="center", va="top", fontsize=7.5, color=MUTED)
        ax.set_xticks([0, 20, 40, 60, 80, 100, 120])
        ax.set(xlabel="로트 시각 [s] (웨이퍼 1·2)", ylabel=key, xlim=(0, 140),
               title=f"({'cd'[j]}) {ttl}: 웨이퍼 시작 압력 계단")
    fig.savefig(OUT / "lot43_pressure.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd in ("prep", "all"):
        prep()
    if cmd in ("step", "all"):
        step()
    if cmd in ("sweep", "all"):
        sweep()
    if cmd in ("bigstep", "all"):
        bigstep()
    if cmd == "main":
        main_lot(float(sys.argv[2]) if len(sys.argv) > 2 else 60.0)
    if cmd == "pressure":
        pressure()
    if cmd == "plot":
        plot(float(sys.argv[2]) if len(sys.argv) > 2 else 30.0)
    if cmd == "validate":
        validate(float(sys.argv[2]) if len(sys.argv) > 2 else 30.0)
