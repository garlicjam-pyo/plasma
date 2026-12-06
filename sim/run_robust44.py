"""검증 계획 6단계(일부): 진단의 잡음·보고 주기·지연에 대한 강건성 (docs/44).

    python sim/run_robust44.py sweep    # 25장 로트, 이득 세 경우 × 잡음 4 × 주기 3 × 지연 3 × 구성 2 (2코어 약 5분)
    python sim/run_robust44.py ffonly   # 같은 격자, 식별만 뺀 구성(되먹임 + 외란 FF) (약 3분)
    python sim/run_robust44.py step     # ρ 목표 계단의 넘침·정착 (같은 격자, 식별 사용, 약 3분)
    python sim/run_robust44.py fixed    # 비교: 지연이 있어도 보고마다 갱신하면 (대기 규칙 없음)
    python sim/run_robust44.py plot
    python sim/run_robust44.py all

결과: figures/hybrid/robust44/

플랜트 (선형, 플라즈마 식을 쓰지 않음)
  ln y = ln y* + (K̂ ∘ Λ)(u − u0) + d(t),   u = (ln P_tot, ln k),   Λ = [[λ_P, 1], [1, λ_k]]
  K̂ 는 제어기가 쓰는 기준점 이득(보정 모델 κ × 0.1, figures/hybrid/lot43/ktable.csv).
  국소 가정의 오차는 Λ 로만 들어간다. 이득 세 경우:
    낮음  λ_P 1,    λ_k 0.57  (물리 기본 모델 κ × 1 을 플랜트로 본 값, 문서 43 1.5절)
    중심  λ_P 1,    λ_k 1
    높음  λ_P 1.53, λ_k 2.1   (전력 이득 근거 상한 문서 38, 전류비 이득 비관값 문서 41)
  d(t) 는 문서 43 설계점 로트(공정 30 s, 이송 80 s, 외란 ×1)의 첫 웨이퍼 외란을 레시피 고정 출력 공간에 옮긴 것이다.
  외란 크기가 가장 큰 플랜트(κ × 1 대리 모델)에서 구했다.
제어기: closed_loop.sensor_settings 규칙 (대기 규칙, 식별 δ = max(1 %, 4.7σ), N = 3). 이득 g, 피드포워드 비율은 그대로.
"""
from __future__ import annotations

import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export, ktable, lot, surrogate  # noqa: E402
from hybrid.closed_loop import simulate, sensor_settings  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
from figroot import fig_root  # noqa: E402
LOT43 = fig_root(ROOT) / "lot43"
OUT = fig_root(ROOT) / "robust44"
P0, K0 = 250.0, 1.0                     # 기준점 (Lee 2013 운전점, 문서 48. 문서 25–47 은 300 W)
SC = lot.Scenario(T_p=30.0, T_o=80.0)
GAINS = {"낮음": (1.0, 0.57), "중심": (1.0, 1.0), "높음": (1.53, 2.1)}
NOISES = (0.0, 0.005, 0.01, 0.02)
T_MEAS = (0.25, 0.5, 1.0)
DELAYS = (0, 1, 2)                       # 보고 주기의 배수
MODES = ("되먹임", "전체 (FF + 식별 + 되먹임)")
SEEDS = 20
STEP, T_STEP = -0.12, 15.0
DIVERGE = 0.5                            # |ln 오차| 가 이보다 크면 발산으로 본다


class LinearPlant:
    """ln y = ln y* + (K̂ ∘ Λ) Δu + d. d 는 레시피 고정 출력에서 길든 출력을 뺀 외란 (대리 모델)."""

    def __init__(self, K_hat, lam_P, lam_k, sur, seasoned, with_dist=True):
        self.K = np.asarray(K_hat) * np.array([[lam_P, 1.0], [1.0, lam_k]])
        self.sur, self.with_dist = sur, with_dist
        self.y0 = np.log(sur(P0, K0, 0.0, **seasoned))

    def __call__(self, P, k, phi=0.0, **d):
        y = self.y0 + self.K @ np.log([P / P0, k / K0])
        if self.with_dist and d:
            y = y + np.log(self.sur(P0, K0, 0.0, **d)) - self.y0
        return float(np.exp(y[0])), float(np.exp(y[1]))


_CACHE: dict = {}


def _setup():
    if not _CACHE:
        tab = ktable.load(LOT43 / "ktable.csv")
        sur = surrogate.load(LOT43 / "surrogate_kappa1.npz")
        OUT.mkdir(parents=True, exist_ok=True)
        sens_path = OUT / "ff_sensitivities.npz"
        if sens_path.exists():
            z = np.load(sens_path); sens = dict(S_T=z["S_T"], S_x=z["S_x"])
        else:
            from run_lot43 import sens_for
            sens = sens_for(SC)
            np.savez(sens_path, **sens)
        _CACHE.update(tab=tab, sur=sur, sens=sens, seas=lot.Disturbance(SC).seasoned())
    return _CACHE


def _grid():
    for g in GAINS:
        for tm in T_MEAS:
            for dl in DELAYS:
                for sg in NOISES:
                    yield g, tm, dl, sg


# ---------------------------------------------------------------- 로트
def _lot_job(args):
    g, tm, dl, sg, mode, wait = args
    c = _setup()
    plant = LinearPlant(c["tab"].K(P0, K0), *GAINS[g], c["sur"], c["seas"])
    rows = []
    for seed in range(1 if sg == 0 else SEEDS):
        s = replace(sensor_settings(sg, tm, dl * tm, wait=wait), seed=seed + 1)
        r = lot.run_lot(plant, SC, mode, c["tab"], c["sens"], P0, K0, s=s, keep_trace=False)
        ws = r["wafers"]
        div = bool(max(max(w["max_n"], w["max_rho"]) for w in ws) > DIVERGE)
        late = ws[5:]
        # 도즈 오차: 부호 있는 공정 시간 평균 = 식각 깊이·균일도가 보는 값. D(|오차|의 평균)는 그 상한
        mn = [abs(w["mean_n"]) for w in ws]; mr = [abs(w["mean_rho"]) for w in ws]
        f_spec = sum(a > lot.SPEC["n"] or b > lot.SPEC["rho"] for a, b in zip(mn, mr))
        f_tgt = sum(a > lot.TARGET["n"] or b > lot.TARGET["rho"] for a, b in zip(mn, mr))
        rows.append([g, tm, dl, sg, mode, int(wait), seed + 1, f_spec, f_tgt, 100 * max(mn), 100 * max(mr),
                     100 * mn[0], 100 * mr[0], r["n_fail"], r["n_fail_target"],
                     100 * r["worst_D_n"], 100 * r["worst_D_rho"], 100 * ws[0]["D_n"], 100 * ws[0]["D_rho"],
                     100 * np.mean([w["D_n"] for w in late]), 100 * np.mean([w["D_rho"] for w in late]),
                     100 * max(w["max_n"] for w in ws), 100 * max(w["max_rho"] for w in ws), int(div),
                     r["ident"].get("lam_hat", np.nan), r["ident"].get("t_end", np.nan)])
    return rows


def _fmt(r):
    return [*r[:9], *(round(float(x), 4) for x in r[9:13]), r[13], r[14],
            *(round(float(x), 4) for x in r[15:23]), r[23], round(float(r[24]), 4), r[25]]


LOT_HEAD = ["이득", "보고 주기 [s]", "지연 [주기]", "잡음 σ", "제어 구성", "대기 규칙", "시드",
            "도즈 규격 밖 웨이퍼", "도즈 설계 목표 밖 웨이퍼", "최악 |평균 n̄ 오차| [%]", "최악 |평균 ρ 오차| [%]",
            "1번 |평균 n̄ 오차| [%]", "1번 |평균 ρ 오차| [%]", "D 규격 밖 웨이퍼", "D 설계 목표 밖 웨이퍼",
            "최악 D_n̄ [%]", "최악 D_ρ [%]", "1번 D_n̄ [%]", "1번 D_ρ [%]", "6–25번 평균 D_n̄ [%]", "6–25번 평균 D_ρ [%]",
            "최대 순간 n̄ [%]", "최대 순간 ρ [%]", "발산", "λ̂", "식별 끝 [s]"]


def sweep(modes=MODES, name="lots.csv") -> None:
    _setup()
    jobs = [(g, tm, dl, sg, mode, True) for g, tm, dl, sg in _grid() for mode in modes]
    jobs.sort(key=lambda j: -j[3])                     # 잡음이 있는 (시드가 많은) 일부터
    t0 = time.time()
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_lot_job, jobs, chunksize=2))
    rows = [_fmt(r) for rs in res for r in rs]
    export.write_csv(OUT / name, LOT_HEAD, rows)
    print(f"로트 {len(rows)}개, {time.time() - t0:.0f} s", flush=True)


def fixed() -> None:
    """대기 규칙 없이 보고마다 갱신할 때 (지연 1·2 주기, 0.25 s, 잡음 0): 발산 여부."""
    _setup()
    jobs = [(g, 0.25, dl, 0.0, mode, False) for g in GAINS for dl in (1, 2) for mode in MODES]
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_lot_job, jobs))
    rows = [_fmt(r) for rs in res for r in rs]
    export.write_csv(OUT / "lots_fixed_timing.csv", LOT_HEAD, rows)
    for r in rows:
        print(r[0], r[2], r[4][:4], "발산" if r[23] else "", r[7], r[10], flush=True)


# ---------------------------------------------------------------- ρ 목표 계단 (넘침)
def _step_job(args):
    """ρ 목표 계단. 시드마다 계단 있는 것과 없는 것을 같은 잡음으로 돌려 빼면(공통 난수) 잡음이 정확히 지워지고,
    그 시드의 식별값 λ̂ 로 정해지는 결정론적 계단 응답이 남는다 (플랜트와 제어기가 로그 좌표에서 선형이므로).
    넘침과 정착은 이 응답으로, 잡음에 따른 출력 흔들림은 계단 없는 쪽으로 잰다."""
    g, tm, dl, sg = args
    c = _setup()
    plant = LinearPlant(c["tab"].K(P0, K0), *GAINS[g], c["sur"], c["seas"], with_dist=False)
    y0 = plant.y0
    target = float(np.exp(y0[1] + STEP))
    resp, over, settle, jit, exc, lam = [], [], [], [], [], []
    band = np.log(1.02) / abs(STEP)                     # 목표 ±2 % 띠를 계단 크기로 나눈 값
    for seed in range(1 if sg == 0 else SEEDS):
        s = replace(sensor_settings(sg, tm, dl * tm), seed=seed + 1)
        kw = dict(K_table=c["tab"], start=(P0, K0, 0.0), r0=tuple(np.exp(y0)))
        run = simulate(plant, None, [(T_STEP, target)], T_STEP + 90.0, s, **kw)
        # 같은 시각에 크기 0 인 목표 변경을 넣어 k 채널 갱신 시각까지 같게 한다 (그래야 같은 잡음 표본을 쓴다)
        ref = simulate(plant, None, [(T_STEP, float(np.exp(y0[1])))], T_STEP + 90.0, s, **kw)
        a, b = run.arrays(), ref.arrays()
        t = a["t"]
        t_step = next(tt for tt, e in run.events if e.startswith("ρ 목표"))
        r = (np.log(a["rho"]) - np.log(b["rho"])) / STEP        # 0 → 1
        sel = (t >= t_step) & (t <= t_step + 60.0)
        over.append(max(0.0, float(np.max(r[sel]) - 1.0)) * 100)
        out = np.nonzero(np.abs(r[sel] - 1.0) > band)[0]
        settle.append(float(t[sel][out[-1] + 1] - t_step) if out.size and out[-1] + 1 < sel.sum() else (np.nan if out.size else 0.0))
        idn_end = run.ident.get("t_end", 0.0)
        tail = (t >= idn_end + 10.0)
        jit.append(float(np.std(np.log(b["rho"][tail]) - y0[1])) * 100)
        pre = t < t_step - 0.5
        exc.append(float(np.max(np.abs(np.log(a["rho"][pre]) - y0[1]))) * 100)
        lam.append(run.ident.get("lam_hat", np.nan))
        resp.append(r)
    sel = (t >= t_step - 20) & (t <= t_step + 60)
    row = [g, tm, dl, sg, round(max(over), 3), round(float(np.nanmedian(settle)), 2), round(float(np.nanmax(settle)), 2),
           round(float(np.mean(jit)), 4), round(max(exc), 3), round(t_step, 2), round(float(np.nanmedian(lam)), 3),
           round(float(np.nanmin(lam)), 3), round(float(np.nanmax(lam)), 3)]
    mr = np.mean(resp, axis=0)
    mtr = [[g, tm, dl, sg, round(float(tt - t_step), 2), round(float(v), 5)] for tt, v in zip(t[sel], mr[sel])]
    return row, mtr


def step() -> None:
    _setup()
    jobs = list(_grid())
    jobs.sort(key=lambda j: -j[3])
    with ProcessPoolExecutor(2) as ex:
        res = list(ex.map(_step_job, jobs))
    export.write_csv(OUT / "step.csv", ["이득", "보고 주기 [s]", "지연 [주기]", "잡음 σ", "최대 넘침 [%]", "정착 중앙값 [s]",
                                        "정착 최댓값 [s]", "출력 흔들림 1σ [%]", "식별 중 ρ 최대 이동 [%]", "계단 시각 [s]",
                                        "λ̂ 중앙값", "λ̂ 최소", "λ̂ 최대"], [r for r, _ in res])
    export.write_csv(OUT / "step_traces.csv", ["이득", "보고 주기 [s]", "지연 [주기]", "잡음 σ", "계단 뒤 시각 [s]",
                                               "계단 응답 (0 → 1, 시드 평균)"], [x for _, tr in res for x in tr])


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "all"
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd in ("sweep", "all"):
        sweep()
    if cmd in ("ffonly", "all"):        # 식별만 뺀 구성: 식별 계단의 몫을 떼어 본다
        sweep(("되먹임 + 외란 FF",), "lots_ffonly.csv")
    if cmd in ("step", "all"):
        step()
    if cmd in ("fixed", "all"):
        fixed()
    if cmd in ("plot", "all"):
        from plots_robust44 import plot
        plot(OUT)
