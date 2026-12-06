"""발표 전 정정용 확인 계산 (docs/47).

    python sim/run_check47.py dt         # 영역 유지 시험의 '이동 중 최대 이동'이 플랜트 계산 간격에 얼마나 민감한가 (약 15분)
    python sim/run_check47.py hold       # 중앙 유지에서 정확한 순서, 전력 동기화, 정합기 시정수 불일치 (약 15분)
    python sim/run_check47.py conv       # 로트 판정이 계산 간격·갱신 순서·전력 동기화에 얼마나 민감한가 (약 6분)
    python sim/run_check47.py seeds      # 잡음 0.75 % 조건을 새 시드 201–1200 으로 (약 5분)
    python sim/run_check47.py tail       # 잡음 크기별 첫 웨이퍼 실패 확률, 시드 1만 개 (2코어 약 20분)
    python sim/run_check47.py tailbox    # 조건 상자의 나머지 모서리, 시드 1만 개 (2코어 약 5분)
    python sim/run_check47.py tailsync   # 전력 동기화와 시간 처리가 잡음 판정을 바꾸는가, 시드 4,000개 (2코어 약 12분)
    python sim/run_check47.py step12     # 밀도비 목표를 12 % 옮길 때 n̄ 의 순간 이동 (1분 미만)
    python sim/run_check47.py mapfix     # 문서 45 지도의 로트 실패 수를 중복 없이 다시 센다 (약 5분)
결과: figures/hybrid/check47/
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
import run_robust44 as R44  # noqa: E402
import run_zone46 as Z46  # noqa: E402
from hybrid import export, lot  # noqa: E402
from hybrid.closed_loop import IDEAL, sensor_settings  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "check47"
P0, K0 = 250.0, 1.0                     # 기준점 (Lee 2013 운전점, 문서 48. 문서 25–47 은 300 W)


def dt() -> None:
    rows = []
    for hold, ks in (("중앙 유지", 1.0),):
        for step in (0.25, 0.05, 0.025):
            t, dz, run, t_step = Z46.loop_run(hold, ks, replace(IDEAL, dt=step))
            q = Z46.loop_summary(hold, t, dz, t_step)
            rows.append([hold, ks, step, round(run.ident.get("lam_hat", np.nan), 3), round(q["held_move"], 3),
                         *np.round(q["after_step"], 3), round(q["held_press"], 3), round(q["t90"], 2)])
            print(rows[-1], flush=True)
    export.write_csv(OUT / "zone_dt.csv", ["유지할 양", "플랜트 κ", "계산 간격 [s]", "λ̂", "이동 중 유지 대상의 최대 이동 [%]",
                                           "계단 뒤 중앙 [%]", "계단 뒤 가장자리 [%]", "계단 뒤 평균 [%]", "계단 뒤 밀도비 [%]",
                                           "압력 계단 때 유지 대상의 최대 이동 [%]", "옮기는 쪽 90 % 도달 [s]"], rows)


HOLD_CASES = {
    "정확한 순서, 0.25 s": dict(dt=0.25, lag_exact=True),
    "정확한 순서, 0.05 s": dict(dt=0.05, lag_exact=True),
    "전력 동기화, 0.05 s": dict(dt=0.05, lag_exact=True, sync_P=True),
    "전력 동기화, 정합기가 두 배 느림 (0.6 s)": dict(dt=0.05, lag_exact=True, sync_P=True, tau_m=0.6),
    "전력 동기화, 정합기가 두 배 빠름 (0.15 s)": dict(dt=0.05, lag_exact=True, sync_P=True, tau_m=0.15),
    "동기화 없음, 정합기 0.6 s": dict(dt=0.05, lag_exact=True, tau_m=0.6),
}


def _hold_job(args):
    h, ks, name = args
    t, dz, run, t_step = Z46.loop_run(h, ks, replace(IDEAL, **HOLD_CASES[name]))
    q = Z46.loop_summary(h, t, dz, t_step)
    row = [h, ks, name, round(run.ident.get("lam_hat", np.nan), 3), round(q["held_move"], 3),
           *np.round(q["after_step"], 3), round(q["held_press"], 3), round(q["t90"], 2)]
    print(row, flush=True)
    return row


def hold(names, holds=("중앙 유지",), plants=(1.0,)) -> None:
    """중앙 유지, 플랜트 κ × 1 (가장 어긋나는 경우)에서 전력 동기화와 정합기 시정수 불일치."""
    from concurrent.futures import ProcessPoolExecutor
    jobs = [(h, ks, name) for h in holds for ks in plants for name in names]
    with ProcessPoolExecutor(3) as ex:                     # 경우마다 따로 (결과는 순차 계산과 같다)
        rows = list(ex.map(_hold_job, jobs))
    export.write_csv(OUT / "hold_sync.csv", ["유지할 양", "플랜트 κ", "시간 처리", "λ̂", "이동 중 유지 대상의 최대 이동 [%]",
                                                   "계단 뒤 중앙 [%]", "계단 뒤 가장자리 [%]", "계단 뒤 평균 [%]", "계단 뒤 밀도비 [%]",
                                                   "압력 계단 때 유지 대상의 최대 이동 [%]", "옮기는 쪽 90 % 도달 [s]"], rows)


def seeds(first: int = 201, last: int = 1200, g: str = "높음", sg: float = 0.0075, tm: float = 0.5, dl: int = 1) -> None:
    c = R44._setup()
    pl = R44.LinearPlant(c["tab"].K(P0, K0), *R44.GAINS[g], c["sur"], c["seas"])
    rows = []
    for seed in range(first, last + 1):
        s = replace(sensor_settings(sg, tm, dl * tm), seed=seed)
        ws = lot.run_lot(pl, R44.SC, "전체 (FF + 식별 + 되먹임)", c["tab"], c["sens"], P0, K0, s=s, keep_trace=False)["wafers"]
        bad = [i + 1 for i, w in enumerate(ws) if not w["pass_spec"]]
        rows.append([g, sg, tm, dl, seed, len(bad), " ".join(map(str, bad)), round(100 * ws[0]["D_n"], 4), round(100 * ws[0]["D_rho"], 4),
                     round(float(max(max(w["D_n"] / lot.SPEC["n"], w["D_rho"] / lot.SPEC["rho"]) for w in ws[1:])), 4)])
        if bad:
            print(rows[-1], flush=True)
    export.write_csv(OUT / f"seeds_{g}_{sg:g}_{tm:g}_{dl}_{first}-{last}.csv",
                     ["이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "시드", "규격 밖 웨이퍼 수", "규격 밖 웨이퍼 번호", "1번 D_n̄ [%]",
                      "1번 D_ρ [%]", "2–25번 최악 D ÷ 규격"], rows)
    n_bad = sum(1 for r in rows if r[5])
    print(f"시드 {first}–{last}: 규격 밖 웨이퍼가 나온 로트 {n_bad} / {len(rows)}", flush=True)


def _tail_job(args):
    g, sg, tm, dl, n, *rest = args
    kw = rest[0] if rest else {}
    c = R44._setup()
    pl = R44.LinearPlant(c["tab"].K(P0, K0), *R44.GAINS[g], c["sur"], c["seas"])
    sc1 = replace(R44.SC, n_wafers=1)                       # 첫 웨이퍼만: 25장 로트의 1번과 같은 난수·같은 외란
    d = np.empty((n, 2))
    for j in range(n):
        s = replace(sensor_settings(sg, tm, dl * tm), seed=j + 1, **kw)
        w = lot.run_lot(pl, sc1, "전체 (FF + 식별 + 되먹임)", c["tab"], c["sens"], P0, K0, s=s, keep_trace=False)["wafers"][0]
        d[j] = 100 * w["D_n"], 100 * w["D_rho"]
    bad = (d[:, 0] > 100 * lot.SPEC["n"]) | (d[:, 1] > 100 * lot.SPEC["rho"])
    return [g, sg, tm, dl, n, int(bad.sum()), int((d[:, 0] > 100 * lot.SPEC["n"]).sum()), int((d[:, 1] > 100 * lot.SPEC["rho"]).sum()),
            *(float(x) for x in np.round(np.percentile(d[:, 1], [50, 95, 99]), 3)), round(float(d[:, 1].max()), 3),
            *(float(x) for x in np.round(np.percentile(d[:, 0], [50, 99]), 3)), round(float(d[:, 0].max()), 3)], d


def tail(n: int = 5000) -> None:
    """첫 웨이퍼가 규격을 벗어날 확률을 잡음 크기별로 (시드 n개, 첫 웨이퍼만). 실패는 거의 모두 식별이 들어 있는 첫 웨이퍼에서 난다."""
    from concurrent.futures import ProcessPoolExecutor
    R44._setup()
    jobs = [(g, sg, tm, dl, n) for tm, dl in ((0.5, 1), (0.25, 0)) for g in ("높음", "중심", "낮음")
            for sg in (0.0025, 0.005, 0.00625, 0.0075, 0.01)]
    rows = []
    with ProcessPoolExecutor(2) as ex:
        for r, d in ex.map(_tail_job, jobs):
            rows.append(r); print(r, flush=True)
    export.write_csv(OUT / "first_wafer_tail.csv",
                     ["이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "시드 수", "1번 웨이퍼 규격 밖", "그중 n̄ 규격 밖", "그중 ρ 규격 밖",
                      "D_ρ 중앙값 [%]", "D_ρ 95 % [%]", "D_ρ 99 % [%]", "D_ρ 최대 [%]", "D_n̄ 중앙값 [%]", "D_n̄ 99 % [%]", "D_n̄ 최대 [%]"], rows)


def step12() -> None:
    """밀도비 목표를 12 % 옮길 때 n̄ 의 순간 이동 (문서 45 2.3절의 값). 시간 처리와 전력 동기화에 따라. 이상 진단, 선형 플랜트."""
    import run_review45 as R45
    from hybrid.closed_loop import simulate
    cases = {"문서 30–46 순서, 0.25 s": {}, "정확한 순서, 0.05 s": dict(dt=0.05, lag_exact=True),
             "정확한 순서 + 전력 동기화, 0.05 s": dict(dt=0.05, lag_exact=True, sync_P=True)}
    rows = []
    for g in R44.GAINS:
        for cross in R45.CROSS:
            pl2, c, _ = R45._plant(g, cross, with_dist=False)
            y0 = pl2.y0; target = float(np.exp(y0[1] + R44.STEP))
            for name, kw in cases.items():
                st = replace(IDEAL, **kw)
                run = simulate(pl2, None, [(R44.T_STEP, target)], R44.T_STEP + 90.0, st, K_table=c["tab"], start=(P0, K0, 0.0),
                               r0=tuple(np.exp(y0)))
                a = run.arrays(); t = a["t"]
                t_step = next(tt for tt, e in run.events if e.startswith("ρ 목표"))
                sel = (t >= t_step) & (t <= t_step + 60.0)
                nn = np.abs(np.log(a["n_bar"][sel] / np.exp(y0[0])))
                rr = (np.log(a["rho"][sel]) - y0[1]) / R44.STEP
                rows.append([g, cross, name, round(100 * float(nn.max()), 3), round(100 * max(0.0, float(rr.max() - 1.0)), 2)])
                print(rows[-1], flush=True)
    export.write_csv(OUT / "step12_nbar.csv", ["이득", "교차 이득 비 (전류비→n̄, 전력→ρ)", "시간 처리", "n̄ 순간 최대 이동 [%]", "ρ 넘침 [%]"], rows)


def tailbox(n: int = 10000) -> None:
    """조건 상자(보고 ≤ 0.5 s, 지연 ≤ 0.5 s)의 나머지 모서리: 이득 높음에서 보고 0.25 s·지연 1–2 주기, 0.5 s·지연 0."""
    from concurrent.futures import ProcessPoolExecutor
    R44._setup()
    jobs = [("높음", sg, tm, dl, n) for sg in (0.005, 0.0075) for tm, dl in ((0.25, 2), (0.25, 1), (0.5, 0))]
    rows = []
    with ProcessPoolExecutor(2) as ex:
        for r, _ in ex.map(_tail_job, jobs):
            rows.append(r); print(r, flush=True)
    export.write_csv(OUT / "first_wafer_tail_box.csv",
                     ["이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "시드 수", "1번 웨이퍼 규격 밖", "그중 n̄ 규격 밖", "그중 ρ 규격 밖",
                      "D_ρ 중앙값 [%]", "D_ρ 95 % [%]", "D_ρ 99 % [%]", "D_ρ 최대 [%]", "D_n̄ 중앙값 [%]", "D_n̄ 99 % [%]", "D_n̄ 최대 [%]"], rows)


def tailsync(n: int = 4000) -> None:
    """전력 동기화와 시간 처리(정확한 순서, 0.05 s)가 잡음 판정을 바꾸는가. 같은 시드로 비교한다."""
    from concurrent.futures import ProcessPoolExecutor
    R44._setup()
    cases = {"문서 30–46 순서, 0.25 s": {}, "정확한 순서, 0.05 s": dict(dt=0.05, lag_exact=True),
             "정확한 순서 + 전력 동기화, 0.05 s": dict(dt=0.05, lag_exact=True, sync_P=True)}
    jobs = [("높음", sg, 0.5, 1, n, kw) for sg in (0.0075, 0.005) for kw in cases.values()]
    names = [nm for _ in (0, 1) for nm in cases]
    rows = []
    with ProcessPoolExecutor(2) as ex:
        for nm, (r, d) in zip(names, ex.map(_tail_job, jobs)):
            rows.append([nm] + r); print(rows[-1], flush=True)
    export.write_csv(OUT / "first_wafer_tail_sync.csv",
                     ["시간 처리", "이득", "잡음 σ", "보고 주기 [s]", "지연 [주기]", "시드 수", "1번 웨이퍼 규격 밖", "그중 n̄ 규격 밖", "그중 ρ 규격 밖",
                      "D_ρ 중앙값 [%]", "D_ρ 95 % [%]", "D_ρ 99 % [%]", "D_ρ 최대 [%]", "D_n̄ 중앙값 [%]", "D_n̄ 99 % [%]", "D_n̄ 최대 [%]"], rows)


def mapfix() -> None:
    """seeds_map200.csv 에 '규격 밖 웨이퍼가 나온 로트 수' 열을 채운다.
    2–25번 실패가 없는 칸은 1번 실패 로트 수와 같다. 있는 칸만 같은 시드 1–200 으로 다시 돌려 중복 없이 센다."""
    import csv
    import run_review45 as R45
    path = R45.OUT / "seeds_map200.csv"
    with open(path, encoding="utf-8") as fh:
        rd = csv.reader(fh); head = next(rd); rows = [r for r in rd]
    col = "규격 밖 웨이퍼가 나온 로트 수"
    if col in head:
        rows = [r[:head.index(col)] for r in rows]; head = head[:head.index(col)]
    i1, il = head.index("1번 웨이퍼 규격 밖 (로트 수)"), head.index("2–25번 규격 밖 (웨이퍼 수)")
    out = []
    for r in rows:
        if int(r[il]) == 0:
            out.append(r + [r[i1]]); continue
        new = R45._seed_job((r[0], float(r[1]), float(r[2]), int(r[3]), r[4]))
        assert new[6] == int(r[i1]) and new[7] == int(r[il]), (r, new)      # 같은 시드면 같은 결과
        print(r[:4], "합", int(r[i1]) + int(r[il]), "→ 로트", new[-1], flush=True)
        out.append(r + [new[-1]])
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh); w.writerow(head + [col]); w.writerows(out)


TIMES = {"문서 30–46 순서, 0.25 s": dict(dt=0.25), "정확한 순서, 0.25 s": dict(dt=0.25, lag_exact=True),
         "정확한 순서, 0.05 s": dict(dt=0.05, lag_exact=True), "정확한 순서, 0.025 s": dict(dt=0.025, lag_exact=True),
         "정확한 순서 + 전력 동기화, 0.05 s": dict(dt=0.05, lag_exact=True, sync_P=True)}


def conv() -> None:
    """로트 판정이 플랜트 계산 간격과 구동부 갱신 순서에 얼마나 민감한가 (잡음 없는 설계값, 대리 모델 플랜트)."""
    import run_lot43 as L43
    tab, surs = L43.load_all()
    rows = []
    scen = {"설계점 30 s": (lot.Scenario(T_p=30.0), 1.0), "공정 90 s": (lot.Scenario(T_p=90.0), 1.0)}
    for name, (over, ps) in L43.P_SCEN.items():
        scen[name + ", 30 s"] = (replace(lot.Scenario(T_p=30.0), **over), ps)
    for sname, (sc, ps) in scen.items():
        sens = L43.sens_for(sc)
        for ks in L43.PLANTS:
            plant = surs[ks].with_p_scale(ps) if ps != 1.0 else surs[ks]
            for tname, kw in TIMES.items():
                r = lot.run_lot(plant, sc, "전체 (FF + 식별 + 되먹임)", tab, sens, P0, K0, s=replace(IDEAL, **kw), keep_trace=False)
                w = r["wafers"]
                rows.append([sname, ks, tname, r["n_fail"], r["n_fail_target"], round(100 * w[0]["D_n"], 4), round(100 * w[0]["D_rho"], 4),
                             round(100 * max(x["D_n"] for x in w[1:]), 4), round(100 * max(x["D_rho"] for x in w[1:]), 4),
                             round(100 * max(x["max_n"] for x in w), 3), round(100 * max(x["max_rho"] for x in w), 3)])
                print(rows[-1], flush=True)
    export.write_csv(OUT / "lot_dt.csv", ["시나리오", "플랜트 κ", "시간 처리", "규격 밖", "설계 목표 밖", "1번 D_n̄ [%]", "1번 D_ρ [%]",
                                          "2–25번 최악 D_n̄ [%]", "2–25번 최악 D_ρ [%]", "순간 최대 |Δn̄| [%]", "순간 최대 |Δρ| [%]"], rows)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    OUT.mkdir(parents=True, exist_ok=True)
    if cmd == "dt":
        dt()
    elif cmd == "hold":
        hold(list(HOLD_CASES))
    elif cmd == "tail":
        tail(int(sys.argv[2]) if len(sys.argv) > 2 else 5000)
    elif cmd == "step12":
        step12()
    elif cmd == "tailbox":
        tailbox(int(sys.argv[2]) if len(sys.argv) > 2 else 10000)
    elif cmd == "tailsync":
        tailsync(int(sys.argv[2]) if len(sys.argv) > 2 else 4000)
    elif cmd == "mapfix":
        mapfix()
    elif cmd == "conv":
        conv()
    elif cmd == "seeds":
        a = sys.argv[2:]
        seeds(*(int(a[0]), int(a[1])) if len(a) >= 2 else ())
