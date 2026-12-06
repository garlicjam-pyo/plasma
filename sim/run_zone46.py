"""한 영역의 밀도를 유지하면서 다른 영역을 바꾸는 시험 (docs/46, 주제안 검토 사항 3·4).

    python sim/run_zone46.py reach     # 정상상태: 한쪽을 유지하고 다른 쪽을 ±5–20 % 옮기는 (P_tot, k) (약 1분)
    python sim/run_zone46.py loop      # 폐루프: 유지할 양 세 가지 × 플랜트 세 개 × 전력 동기화 유무, 목표 계단 + 압력 계단 (2코어 약 25분)
    python sim/run_zone46.py plot
    python sim/run_zone46.py all

결과: figures/hybrid/zone46/

제어기 구조는 그대로 두고 첫째 출력(전력 채널이 지키는 양)만 고른다.
    y = (ln a, ln ρ),   a = n̄ (웨이퍼 평균) | n_edge (가장자리 유지) | n_c (중앙 유지)
    K̂_a = ∂(ln a, ln ρ)/∂(ln P_tot, ln k)  — 보정 모델(κ × 0.1)의 영역별 야코비안에서 두 행을 고른 것
ρ 목표를 옮기면 k 채널이 K̂_a⁻¹[0, Δ]ᵀ 방향으로 움직여 a 를 지키면서 ρ 를 바꾼다. a = n_edge 면 중앙만, a = n_c 면 가장자리만 움직인다.

문서 47에서 바꾼 것: (1) 시간 처리를 정확한 순서·0.05 s 간격으로 (IDEAL47). 문서 46의 0.25 s 계산은 명령이 바뀐 순간의 최대 이동을 놓쳤다.
(2) 전력 동기화가 있을 때와 없을 때를 함께 계산. (3) 평균 유지의 '유지 대상' 열이 가장자리를 가리키던 것을 웨이퍼 평균으로.
K̂_a 는 기준점(250 W, k = 1)에서 한 번 구한 행렬을 끝까지 쓴다 (운전점별 표는 평균 밀도·밀도비용만 있다).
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
from hybrid.closed_loop import IDEAL, IDEAL47, controller_model, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from run_review31 import jacobian  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "zone46"
P0, K0 = 250.0, 1.0                     # 기준점 (Lee 2013 운전점, 문서 48. 문서 25–47 은 300 W)
ROWS = {"평균 유지": 0, "가장자리 유지": 3, "중앙 유지": 2}       # jacobian() 의 행: n̄, ρ, n_c, n_edge
PLANTS = (1.0, 0.1, 0.01)
K_RANGE, P_RANGE = IDEAL.k_range, IDEAL.P_range
STEP, T_STEP, T_PRESS, T_END = np.log(1.05), 15.0, 45.0, 75.0


def _zones(sol) -> np.ndarray:
    m = sol.metrics
    return np.array([m.n_c, m.n_edge, m.n_bar, m.rho])


# ---------------------------------------------------------------- 정상상태 도달 범위
def _solve_zone_targets(cfg: Config, tc: float, te: float, base, Jz: np.ndarray):
    """(n_c, n_edge) = (tc, te) 가 되는 (P, k) 를 뉴턴 반복으로 찾는다. 범위를 벗어나면 실패."""
    P, k, sol = cfg.op.P_tot, cfg.op.k, base
    J = Jz.copy()
    for it in range(12):
        m = sol.metrics
        r = np.log([tc / m.n_c, te / m.n_edge])
        if np.max(np.abs(r)) < 1e-6:
            return True, P, k, sol
        du = np.clip(np.linalg.solve(J, r), -0.4, 0.4)
        P, k = P * np.exp(du[0]), k * np.exp(du[1])
        if not (P_RANGE[0] <= P <= P_RANGE[1] and K_RANGE[0] <= k <= K_RANGE[1]):
            return False, P, k, sol
        new = solve_point(cfg.with_op(P_tot=P, k=k), guess=sol.state)
        if it >= 1:                                        # 큰 이동에서는 그 점의 야코비안으로 바꾼다
            _, J5 = jacobian(cfg.with_op(P_tot=P, k=k)); J = J5[2:4]
        sol = new
    return False, P, k, sol


def reach() -> None:
    rows = []
    for ks in (0.1, 1.0):
        cfg = Config().with_num(kappa_scale=ks).with_op(P_tot=P0, k=K0)
        base, J5 = jacobian(cfg)
        Jz = J5[2:4]
        z0 = _zones(base)
        # (1) 선형 명령 한 번: Δu = J⁻¹ Δr 를 내고 비선형 모델을 다시 푼다
        for name, dr in (("평균 유지, 밀도비 +5 %", None), ("중앙 +5 %, 가장자리 유지", (STEP, 0.0)), ("중앙 유지, 가장자리 +5 %", (0.0, STEP))):
            du = np.linalg.solve(J5[0:2], [0.0, STEP]) if dr is None else np.linalg.solve(Jz, dr)
            P, k = P0 * np.exp(du[0]), K0 * np.exp(du[1])
            z = _zones(solve_point(cfg.with_op(P_tot=P, k=k), guess=base.state))
            rows.append([ks, "선형 명령 한 번", name, 1, round(P, 1), round(k, 4), *np.round(100 * (z / z0 - 1), 3)])
        # (2) 정확한 정상상태: 한쪽을 유지하고 다른 쪽을 옮길 수 있는 범위
        for which in ("중앙", "가장자리"):
            for pct in (-20, -10, -5, 5, 10, 20, 30):
                tc, te = (z0[0] * (1 + pct / 100), z0[1]) if which == "중앙" else (z0[0], z0[1] * (1 + pct / 100))
                ok, P, k, sol = _solve_zone_targets(cfg, tc, te, base, Jz)
                z = _zones(sol)
                rows.append([ks, "정확한 정상상태", f"{which} {pct:+d} %, 다른 쪽 유지", int(ok), round(P, 1), round(k, 4),
                             *np.round(100 * (z / z0 - 1), 3)])
                print(rows[-1], flush=True)
    export.write_csv(OUT / "reach.csv", ["모델 κ", "방법", "목표", "범위 안", "P_tot [W]", "k", "중앙 변화 [%]", "가장자리 변화 [%]",
                                         "웨이퍼 평균 변화 [%]", "밀도비 변화 [%]"], rows)


# ---------------------------------------------------------------- 폐루프
HELD = {"평균 유지": 2, "가장자리 유지": 1, "중앙 유지": 0}        # _zones() 의 열: 유지 대상
MOVED = {"평균 유지": 0, "가장자리 유지": 0, "중앙 유지": 1}       # 옮기는 쪽 (평균 유지에서는 중앙을 본다)


def loop_run(hold: str, ks: float, s=IDEAL47, sensor=None):
    """폐루프 한 번. 돌려주는 것: 시각 t, 영역별 변화 dz [%] (열: 중앙, 가장자리, 평균, 밀도비; 목표 계단 직전 대비), run, 계단 시각.

    sensor: hybrid.sensor.Sensor (진단 1 cm, 목표 기판면). 주면 제어기는 1 cm 측정값에 비를 곱한 추정값을 보고,
    dz 는 기판면 참값이다. 비는 영역별(중앙·가장자리·평균·밀도비)로 쓴다."""
    cfg = Config().with_op(P_tot=P0, k=K0)
    _, J5 = jacobian(controller_model(cfg))
    K_hat = np.array([J5[ROWS[hold]], J5[1]])              # (ln a, ln ρ). 기준점(250 W, k = 1) 한 곳의 행렬을 끝까지 쓴다
    plant = cfg.with_num(kappa_scale=ks)
    st = {"state": None, "log": []}
    col = {"평균 유지": 2, "가장자리 유지": 1, "중앙 유지": 0}[hold]

    def f(P, k, phi, **d):
        sol = solve_point(plant.with_op(P_tot=P, k=k, phi=phi, **d), guess=st["state"])
        st["state"] = sol.state
        z = _zones(sol); st["log"].append(z)
        if sensor is None or sensor.mode == "기판면":
            return float(z[col]), float(z[3])
        from hybrid.sensor import measured_zones
        p = d.get("p_mtorr", sensor.p0)
        est = np.log(measured_zones(sol)) + sensor.assumed(sensor.p0 if sensor.mode == "고정 비" else p, k, slice(0, 4))
        return float(np.exp(est[col])), float(np.exp(est[3]))

    rho0 = solve_point(plant).metrics.rho
    sign = -1.0 if hold == "중앙 유지" else 1.0            # 중앙 유지: ρ 를 내려 가장자리를 +5 %
    target = rho0 * np.exp(sign * STEP)
    run = simulate(f, None, [(T_STEP, target)], T_END, s, K_hat=K_hat, start=(P0, K0, 0.0),
                   dist=lambda t: ({"p_mtorr": 10.5} if t >= T_PRESS else {}))
    t = run.arrays()["t"]
    Z = np.array(st["log"][1:])                            # 첫 평가는 초기화용
    t_step = next(tt for tt, e in run.events if e.startswith("ρ 목표"))
    ref = Z[(t >= t_step - 3.0) & (t < t_step)].mean(axis=0)
    return t, 100 * (Z / ref - 1), run, t_step


def loop_summary(hold: str, t, dz, t_step) -> dict:
    """유지 대상(HELD)과 옮기는 쪽의 지표. 평균 유지에서도 유지 대상은 웨이퍼 평균이다 (문서 47에서 바로잡음)."""
    sel1 = (t >= T_PRESS - 10.0) & (t < T_PRESS)           # 목표 계단 뒤 정상상태
    sel2 = t >= T_END - 10.0                               # 압력 계단 뒤 정상상태
    h, mvd = HELD[hold], MOVED[hold]
    mv = (t >= t_step) & (t < T_PRESS)
    pk = t >= T_PRESS
    tgt = dz[sel1][:, mvd].mean()
    i90 = np.nonzero((t >= t_step) & (np.abs(dz[:, mvd]) >= 0.9 * abs(tgt)))[0]
    return dict(after_step=dz[sel1].mean(axis=0), after_press=dz[sel2].mean(axis=0),
                held_move=float(np.max(np.abs(dz[mv, h]))),
                held_press=float(np.max(np.abs(dz[pk][:, h] - dz[sel1][:, h].mean()))),
                t90=float(t[i90[0]] - t_step) if i90.size else np.nan)


SYNC = {1: ("전력 동기화", IDEAL47), 0: ("동기화 없음", replace(IDEAL47, sync_P=False))}


def _loop_job(args):
    hold, ks, sync = args
    name, st = SYNC[sync]
    t, dz, run, t_step = loop_run(hold, ks, st)
    a = run.arrays()
    q = loop_summary(hold, t, dz, t_step)
    sel1 = (t >= T_PRESS - 10.0) & (t < T_PRESS)
    row = [hold, ks, name, round(run.ident.get("lam_hat", np.nan), 3), round(t_step, 2), *np.round(q["after_step"], 3),
           round(q["held_move"], 3), *np.round(q["after_press"], 3), round(q["held_press"], 3),
           round(a["P"][sel1].mean(), 1), round(a["k"][sel1].mean(), 4), round(q["t90"], 2)]
    ts = t - t_step
    fine = ((ts >= -1.0) & (ts <= 8.0)) | ((ts >= T_PRESS - T_STEP - 1.0) & (ts <= T_PRESS - T_STEP + 6.0))
    keep = fine | (np.arange(t.size) % 5 == 0)             # 계단 둘레만 0.05 s, 나머지는 0.25 s 간격으로 저장
    tr = [[hold, ks, name, round(float(x), 2), *np.round(v, 4), round(float(P), 2), round(float(k), 5)]
          for x, v, P, k, kp in zip(ts, dz, a["P"], a["k"], keep) if kp]
    print(row, flush=True)
    return row, tr


def loop() -> None:
    jobs = [(h, ks, sy) for sy in (1, 0) for h in ROWS for ks in PLANTS]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_loop_job, jobs))
    export.write_csv(OUT / "loop.csv",
                     ["유지할 양", "플랜트 κ", "전력 명령", "λ̂", "계단 시각 [s]", "계단 뒤 중앙 [%]", "계단 뒤 가장자리 [%]", "계단 뒤 평균 [%]",
                      "계단 뒤 밀도비 [%]", "이동 중 유지 대상의 최대 이동 [%]", "압력 계단 뒤 중앙 [%]", "압력 계단 뒤 가장자리 [%]",
                      "압력 계단 뒤 평균 [%]", "압력 계단 뒤 밀도비 [%]", "압력 계단 때 유지 대상의 최대 이동 [%]", "P_tot [W]", "k",
                      "옮기는 쪽 90 % 도달 [s]"], [r for r, _ in res])
    export.write_csv(OUT / "loop_traces.csv", ["유지할 양", "플랜트 κ", "전력 명령", "계단 뒤 시각 [s]", "중앙 [%]", "가장자리 [%]", "평균 [%]",
                                               "밀도비 [%]", "P_tot [W]", "k"], [x for _, tr in res for x in tr])


def _traces():
    import csv
    with open(OUT / "loop_traces.csv", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def plot() -> None:
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    tr = _traces()
    pick = lambda hold, ks, name: [x for x in tr if x["유지할 양"] == hold and float(x["플랜트 κ"]) == ks and x["전력 명령"] == name]
    col = lambda r, c: np.array([float(x[c]) for x in r])
    ls = {1.0: ":", 0.1: "-", 0.01: "--"}
    # ---- 그림 1: 설계값(전력 동기화)에서 세 가지 유지 방식
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.9), constrained_layout=True, sharey=True)
    ttl = {"평균 유지": "(a) 웨이퍼 평균 유지, 밀도비 +5 %", "가장자리 유지": "(b) 가장자리 유지, 중앙 +5 %", "중앙 유지": "(c) 중앙 유지, 가장자리 +5 %"}
    for ax, hold in zip(axs, ROWS):
        for ks in PLANTS:
            r = pick(hold, ks, "전력 동기화")
            ax.plot(col(r, "계단 뒤 시각 [s]"), col(r, "중앙 [%]"), color=BLUE, ls=ls[ks], lw=1.2)
            ax.plot(col(r, "계단 뒤 시각 [s]"), col(r, "가장자리 [%]"), color=ORANGE, ls=ls[ks], lw=1.2)
        ax.axhline(0, color=MUTED, lw=0.6); ax.axhline(5, color=MUTED, lw=0.6, ls=(0, (1, 3)))
        ax.axvline(T_PRESS - T_STEP, color=INK, lw=0.6, ls="--")
        ax.text(T_PRESS - T_STEP + 0.6, -3.6, "압력 +5 %", fontsize=7, color=INK, va="bottom")
        ax.set(xlim=(-3, 58), ylim=(-4, 8.5), xlabel="목표 변경 뒤 시각 [s]")
        ax.set_title(ttl[hold], fontsize=8.5, loc="left")
    axs[0].set_ylabel("밀도 변화 [%] (목표 변경 직전 대비)")
    hs = [Line2D([], [], color=BLUE, lw=1.2), Line2D([], [], color=ORANGE, lw=1.2)] + [Line2D([], [], color=INK, ls=ls[k], lw=1.0) for k in PLANTS]
    fig.legend(hs, ["중앙 n_c", "가장자리 n_edge", "플랜트 κ × 1", "κ × 0.1", "κ × 0.01"], loc="outside lower center", ncol=5,
               frameon=False, fontsize=7.5)
    fig.savefig(OUT / "zone46_loop.png", dpi=150)
    plt.close(fig)
    # ---- 그림 2: 목표를 옮기는 순간의 유지 대상. 전력 동기화가 있을 때와 없을 때 (문서 47)
    fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.7), constrained_layout=True, sharey=True)
    hcol = {"평균 유지": "평균 [%]", "가장자리 유지": "가장자리 [%]", "중앙 유지": "중앙 [%]"}
    ttl = {"평균 유지": "(a) 유지 대상: 웨이퍼 평균", "가장자리 유지": "(b) 유지 대상: 가장자리", "중앙 유지": "(c) 유지 대상: 중앙"}
    for ax, hold in zip(axs, ROWS):
        for ks in PLANTS:
            for name, c in (("동기화 없음", MUTED), ("전력 동기화", BLUE)):
                r = pick(hold, ks, name)
                x = col(r, "계단 뒤 시각 [s]"); m = (x >= -0.5) & (x <= 6.0)
                ax.plot(x[m], col(r, hcol[hold])[m], color=c, ls=ls[ks], lw=1.2)
        ax.axhline(0, color=INK, lw=0.5)
        ax.set(xlim=(-0.5, 6.0), xlabel="목표 변경 뒤 시각 [s]")
        ax.set_title(ttl[hold], fontsize=8.5, loc="left")
    axs[0].set_ylabel("유지 대상의 밀도 변화 [%]")
    hs = [Line2D([], [], color=MUTED, lw=1.2), Line2D([], [], color=BLUE, lw=1.2)] + [Line2D([], [], color=INK, ls=ls[k], lw=1.0) for k in PLANTS]
    fig.legend(hs, ["전력 즉시 (동기화 없음)", "전력 동기화", "플랜트 κ × 1", "κ × 0.1", "κ × 0.01"], loc="outside lower center", ncol=5,
               frameon=False, fontsize=7.5)
    fig.savefig(OUT / "zone46_sync.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd in ("reach", "all"):
        reach()
    if cmd in ("loop", "all"):
        loop()
    if cmd in ("plot", "all"):
        plot()
