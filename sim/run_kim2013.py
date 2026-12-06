"""Kim 등(2013) 직접 구동 이중 코일의 전류비 실측과 모델 비교 (docs/40).

    python sim/run_kim2013.py              # figures/hybrid/kim2013/ 에 CSV 와 그림 (2코어 약 2분)
    python sim/run_kim2013.py --plot-only  # 저장된 CSV 로 그림만

참고: J.-Y. Kim, S.-J. Oh, Y.-C. Kim, I.-J. Choi, C.-W. Chung, Meas. Sci. Technol. 24, 095102 (2013),
      doi:10.1088/0957-0233/24/9/095102
측정 데이터: sim/ref_data/kim2013_fig10b_line.csv (sim/digitize_kim2013.py, 그림 10(b))

논문 조건(4절, 그림 5·10)
  챔버 지름 400 mm, 높이 240 mm, 석영 창 20 mm. 창 위 두 턴 안테나: 안쪽 지름 160 mm, 바깥 지름 320 mm (한 턴씩).
  13.56 MHz 발생기 하나와 자동 정합기. 안쪽:바깥 전류비는 정합 조건을 바꿔 1:1, 1:19 로 맞췄다.
  Ar 20 sccm. 총 전력 300·500 W. 웨이퍼형 탐침(지름 300 mm)을 받침대 위에 놓고 x 축 일곱 점(0, ±42.5, ±85, ±127.5 mm).
  논문에 없는 것: 그림 10 의 압력(실험은 5·20 mTorr 두 가지), 받침대 높이(첫 실험은 챔버 가운데 h/2 = 120 mm),
  두 코일 전류의 위상, 코일 저항.

모델에 맞춘 방법
  - 형상 두 가지(문서 34 와 같은 방식): (가) L = 24 cm, 단면은 가운데 z = 12 cm.
    (나) 탐침 받침대를 바닥 벽으로 본 L = 12 cm, 단면 z = 0. 반경 1D 수송이라 모양은 단면 높이와 무관하다.
  - 코일: 반지름 8·16 cm 한 턴씩, 창 위 0.5 cm(모델 기본). 위상 φ = 0 (민감도 90°).
  - 코일 저항: Lee 2013 같은 연구실 한 턴 코일의 계산값(반지름 7 cm 0.025 Ω, 14 cm 0.0533 Ω)을 둘레에 비례해
    0.0286·0.061 Ω. 정합기 손실은 0. 평균 밀도 비교의 민감도로 저항 0 도 푼다.
  - 압력 5·10·20 mTorr. 전자 열전도 배수 κ × 1, 0.3, 0.1, 0.03, 0.01 (문서 34 의 국소화 가설).
  - 격자 Nr 62, 셀 높이 4 mm (문서 32·34 와 같은 셀 크기).
비교 지표
  - 모양: 중심/가장자리 = n(0) / n(127.5 mm). 측정은 ±127.5 mm 두 점의 평균. 변화 Δ = ln(1:19 값) − ln(1:1 값).
  - 수준: 일곱 점 평균(선 평균)의 1:19 / 1:1. 측정은 같은 정규화 축(그림 10(b))에서 읽는다.
  - 이득 비 λ = 측정 Δ / 모델 Δ (큰 신호, ln k 2.94 만큼의 평균 기울기 비).
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, FuncFormatter, NullFormatter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import lee2013 as LE  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from run_kim2020 import BLUE, GREY, INK, LIGHT, LINE  # noqa: E402  (글꼴·축 설정도 함께 적용된다)

HERE = Path(__file__).resolve().parent
from figroot import fig_root  # noqa: E402
OUT = fig_root(HERE.parent) / "kim2013"
MEAS = HERE / "ref_data" / "kim2013_fig10b_line.csv"
R1, R2 = 0.025 * 8 / 7, 0.0533 * 16 / 14            # 코일 저항 [Ω]
GEOMS = {"L 24 cm": (dict(L=0.24, z_w=0.12), 0.12, 60), "받침대 바닥 L 12 cm": (dict(L=0.12, z_w=0.0), 0.0, 30)}
KAPPAS = (1.0, 0.3, 0.1, 0.03, 0.01)
PRESS = (5, 10, 20)
K_SWEEP = (1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 19.0)
R_PROBE = np.array([0.0, 42.5, 85.0, 127.5])
LN19 = float(np.log(19.0))


def base_cfg(p: int, geom: str, ks: float, R_in: float = R1, R_out: float = R2) -> Config:
    g, _, nz = GEOMS[geom]
    cfg = Config().with_geom(R=0.20, window=0.02, coil_gap=0.005, r_in=(0.08,), r_out=(0.16,), R_w=0.15, **g)
    return cfg.with_num(Nr=62, Nz_plasma=nz, kappa_scale=ks).with_op(
        p_mtorr=p, P_tot=500.0, coil_mode="dual", R_coil_in=R_in, R_coil_out=R_out, k=1.0, phi=0.0)


def probe(sol, z: float) -> dict:
    c = LE.probe_cut(sol, z)
    n = np.interp(R_PROBE, c["r_mm"], c["n_cm3"])
    Te = np.interp(R_PROBE, c["r_mm"], c["Te"])
    return dict(n0=n[0], n42=n[1], n85=n[2], n127=n[3], ce=n[0] / n[3], line=(n[0] + 2 * n[1:].sum()) / 7,
                Te0=Te[0], Te127=Te[3], P_abs=sol.heating.P_abs, P_tot=sol.cfg.op.P_tot, converged=bool(sol.converged))


# ---------------------------------------------------------------- 계산
def job(args):
    p, geom, ks = args
    z = GEOMS[geom][1]
    cfg = base_cfg(p, geom, ks)
    rows, prof = [], []
    guess = None
    for k in K_SWEEP:                                       # 500 W, φ = 0, k 를 올리며 이어 풀기
        s = solve_point(cfg.with_op(k=k), guess=guess)
        guess = s.state
        rows.append(dict(case="sweep", P_W=500, k=k, phi_deg=0, R_coil="기본", **probe(s, z)))
        if k in (1.0, 19.0):
            c = LE.probe_cut(s, z)
            prof += [dict(p_mTorr=p, geom=geom, kappa_scale=ks, k=k, r_mm=r, n_cm3=n, Te=t) for r, n, t in zip(c["r_mm"], c["n_cm3"], c["Te"])]
    for k in (1.0, 19.0):
        s = solve_point(cfg.with_op(k=k, P_tot=300.0))
        rows.append(dict(case="300 W", P_W=300, k=k, phi_deg=0, R_coil="기본", **probe(s, z)))
        s = solve_point(cfg.with_op(k=k, phi=np.pi / 2))
        rows.append(dict(case="φ 90°", P_W=500, k=k, phi_deg=90, R_coil="기본", **probe(s, z)))
        s = solve_point(base_cfg(p, geom, ks, 0.0, 0.0).with_op(k=k))
        rows.append(dict(case="코일 저항 0", P_W=500, k=k, phi_deg=0, R_coil="0", **probe(s, z)))
    for k, tag in ((0.0, "안쪽만"), (1e3, "바깥만")):
        s = solve_point(cfg.with_op(k=k))
        rows.append(dict(case=tag, P_W=500, k=k, phi_deg=0, R_coil="기본", **probe(s, z)))
    for r in rows:
        r.update(p_mTorr=p, geom=geom, kappa_scale=ks)
    print(f"  {p} mTorr, {geom}, κ × {ks:g}: 완료", flush=True)
    return rows, prof


def our_chamber() -> pd.DataFrame:
    """우리 기준 챔버(10 mTorr, 300 W, k = 1)의 형상 감도를 κ 배수별로 (run_lee2013.our_chamber 와 같은 정의, 0.01 추가)."""
    from run_calibration33 import jacobian
    rows = []
    for ks in KAPPAS:
        cfg = Config().with_op(p_mtorr=10).with_num(kappa_scale=ks)
        base = solve_point(cfg)
        J = jacobian(cfg, base)
        rows.append(dict(kappa_scale=ks, rho=base.metrics.rho, J_n_P=J[0, 0], J_n_k=J[0, 1], J_rho_P=J[1, 0], J_rho_k=J[1, 1],
                         shape_sens=J[1, 1] - J[1, 0] * J[0, 1] / J[0, 0]))
    df = pd.DataFrame(rows)
    df["lambda_vs_base"] = df.shape_sens / df.shape_sens.iloc[0]
    df["lambda_nk_vs_base"] = df.J_n_k / df.J_n_k.iloc[0]
    return df


# ---------------------------------------------------------------- 측정
def meas_points() -> pd.DataFrame:
    """±x 를 |x| 로 접어 평균. 열: P_W, k, r_mm, n_norm."""
    d = pd.read_csv(MEAS)
    d["r_mm"] = d.x_nominal_mm.abs()
    return d.groupby(["P_W", "k_out_over_in", "r_mm"], as_index=False).n_norm.mean().rename(columns={"k_out_over_in": "k"})


def meas_metrics() -> pd.DataFrame:
    d = pd.read_csv(MEAS)
    rows = []
    for (P, k), g in d.groupby(["P_W", "k_out_over_in"]):
        n0 = g[g.x_nominal_mm.abs() < 1].n_norm.mean()
        ne = g[g.x_nominal_mm.abs() > 120].n_norm.mean()
        rows.append(dict(P_W=P, k=k, ce=n0 / ne, line=g.n_norm.mean()))
    return pd.DataFrame(rows)


def compare(res: pd.DataFrame) -> pd.DataFrame:
    mm = meas_metrics()
    mp = meas_points()
    out = []
    keyc = ["p_mTorr", "geom", "kappa_scale"]
    for key, g in res.groupby(keyc, sort=False):
        for P, case in ((500, "sweep"), (300, "300 W"), (500, "φ 90°"), (500, "코일 저항 0")):
            q = g[(g.case == case) & (g.P_W == P)].set_index("k")
            m = mm[mm.P_W == P].set_index("k")
            d_model_ce = np.log(q.loc[19.0, "ce"] / q.loc[1.0, "ce"])
            d_meas_ce = np.log(m.loc[19.0, "ce"] / m.loc[1.0, "ce"])
            d_model_n = np.log(q.loc[19.0, "line"] / q.loc[1.0, "line"])
            d_meas_n = np.log(m.loc[19.0, "line"] / m.loc[1.0, "line"])
            rms = {}
            for k in (1.0, 19.0):
                mv = mp[(mp.P_W == P) & (mp.k == k)].sort_values("r_mm")
                mod = q.loc[k, ["n0", "n42", "n85", "n127"]].to_numpy(float)
                lr = np.log(mod / mv.n_norm.to_numpy())
                rms[k] = float(100 * (np.exp(np.sqrt(np.mean((lr - lr.mean()) ** 2))) - 1))
            out.append(dict(zip(keyc, key), P_W=P, case=case, ce_model_k1=q.loc[1.0, "ce"], ce_model_k19=q.loc[19.0, "ce"],
                            ce_meas_k1=m.loc[1.0, "ce"], ce_meas_k19=m.loc[19.0, "ce"],
                            dln_ce_model=d_model_ce, dln_ce_meas=d_meas_ce, lambda_shape=d_meas_ce / d_model_ce,
                            dln_line_model=d_model_n, dln_line_meas=d_meas_n, lambda_mean=d_meas_n / d_model_n,
                            shape_rms_k1_pct=rms[1.0], shape_rms_k19_pct=rms[19.0],
                            P_abs_frac_k1=q.loc[1.0, "P_abs"] / q.loc[1.0, "P_tot"], P_abs_frac_k19=q.loc[19.0, "P_abs"] / q.loc[19.0, "P_tot"]))
    return pd.DataFrame(out)


# ---------------------------------------------------------------- 그림
KSTYLE = {1.0: (BLUE, "-", 1.3), 0.1: (LIGHT, "-", 1.2), 0.01: (GREY, "-", 1.0)}


def _ratio_axis(axis, ticks=(0.2, 0.5, 1, 2)):
    axis.set_major_locator(FixedLocator(list(ticks)))
    axis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    axis.set_minor_formatter(NullFormatter())


def plot_profiles(prof: pd.DataFrame, path: Path, geom: str = "받침대 바닥 L 12 cm") -> None:
    mp = meas_points()
    m1 = mp[(mp.P_W == 500) & (mp.k == 1.0)].sort_values("r_mm")
    m19 = mp[(mp.P_W == 500) & (mp.k == 19.0)].sort_values("r_mm")
    ref = (m1.n_norm.iloc[0] + 2 * m1.n_norm.iloc[1:].sum()) / 7
    fig, axs = plt.subplots(1, 2, figsize=(7.2, 3.1), sharey=True)
    for j, (ax, p) in enumerate(zip(axs, (10, 20))):
        ax.plot(m1.r_mm, m1.n_norm / ref, "s", ms=4, mfc=INK, mec=INK, zorder=4)
        ax.plot(m19.r_mm, m19.n_norm / ref, "s", ms=4, mfc="white", mec=INK, mew=1.0, zorder=4)
        for ks, (col, _, lw) in KSTYLE.items():
            q = prof[(prof.p_mTorr == p) & (prof.geom == geom) & (prof.kappa_scale == ks)]
            q1, q19 = q[q.k == 1.0], q[q.k == 19.0]
            n1 = np.interp(R_PROBE, q1.r_mm, q1.n_cm3)
            refm = (n1[0] + 2 * n1[1:].sum()) / 7
            ax.plot(q1.r_mm, q1.n_cm3 / refm, "-", color=col, lw=lw, zorder=3)
            ax.plot(q19.r_mm, q19.n_cm3 / refm, "--", color=col, lw=lw, zorder=3)
        for rc in (80, 160):
            ax.axvline(rc, color=LINE, lw=0.7, zorder=0)
        ax.set_xlim(-4, 204); ax.set_ylim(0, 1.45)
        ax.set_xlabel("반경 r (mm)")
        ax.set_title(f"({'ab'[j]}) {p} mTorr, 받침대를 바닥 벽으로 (L 12 cm)", loc="left")
    axs[0].set_ylabel("밀도 / (1:1 일곱 점 평균)")
    h = [Line2D([], [], ls="none", marker="s", ms=4, mfc=INK, mec=INK), Line2D([], [], ls="none", marker="s", ms=4, mfc="white", mec=INK),
         *[Line2D([], [], color=c, lw=w) for c, _, w in KSTYLE.values()],
         Line2D([], [], color=INK, lw=1.0), Line2D([], [], color=INK, lw=1.0, ls="--")]
    lab = ["측정 1:1 (500 W)", "측정 1:19", "모델 κ × 1", "모델 κ × 0.1", "모델 κ × 0.01", "모델 k = 1", "모델 k = 19"]
    fig.legend(h, lab, loc="lower center", ncol=7, frameon=False, bbox_to_anchor=(0.5, -0.02), handlelength=1.6, columnspacing=1.0)
    fig.tight_layout(rect=(0, 0.08, 1, 1))
    fig.savefig(path); plt.close(fig)


def _logx(ax, ticks):
    ax.set_xscale("log"); ax.set_xticks(list(ticks))
    ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}")); ax.xaxis.set_minor_formatter(NullFormatter())


def plot_shape(res: pd.DataFrame, cmp: pd.DataFrame, ours: pd.DataFrame, path: Path) -> None:
    mm = meas_metrics()
    m = mm[mm.P_W == 500].sort_values("k")
    fig, axs = plt.subplots(2, 2, figsize=(7.2, 5.6))
    for j, p in enumerate((10, 20)):
        ax = axs[0, j]
        for ks, (col, _, lw) in KSTYLE.items():
            for geom, ls in zip(GEOMS, (":", "-")):
                q = res[(res.case == "sweep") & (res.p_mTorr == p) & (res.geom == geom) & (res.kappa_scale == ks)].sort_values("k")
                ax.plot(q.k, q.ce, ls, color=col, lw=lw)
        ax.plot(m.k, m.ce, "s", ms=4.5, mfc="white", mec=INK, mew=1.1, zorder=4)
        _logx(ax, (1, 2, 5, 10, 19)); ax.set_yscale("log")
        ax.set_ylim(0.25, 2.5); _ratio_axis(ax.yaxis, (0.3, 0.5, 1, 2))
        ax.set_xlabel("전류비 k = 바깥 / 안쪽"); ax.set_title(f"({'ab'[j]}) {p} mTorr, 500 W", loc="left")
        if j == 0:
            ax.set_ylabel("중심 / 가장자리 (127.5 mm)")
    h = [Line2D([], [], color=c, lw=w) for c, _, w in KSTYLE.values()] + [Line2D([], [], color=INK, lw=1.0),
         Line2D([], [], color=INK, lw=1.0, ls=":"), Line2D([], [], ls="none", marker="s", ms=4.5, mfc="white", mec=INK, mew=1.1)]
    axs[0, 0].legend(h, ["κ × 1", "κ × 0.1", "κ × 0.01", "받침대 바닥 L 12 cm", "L 24 cm", "측정 (1:1, 1:19)"],
                     loc="lower left", frameon=False, fontsize=7, handlelength=1.6)
    ax = axs[1, 0]
    ax.axvspan(0.01, 0.1, color="#efefef", lw=0, zorder=0)
    for geom, mk, ls in zip(GEOMS, ("o", "^"), (":", "-")):
        for p, col in zip(PRESS, (GREY, BLUE, INK)):
            q = cmp[(cmp.case == "sweep") & (cmp.geom == geom) & (cmp.p_mTorr == p)].sort_values("kappa_scale")
            ax.plot(q.kappa_scale, q.lambda_shape, mk + ls, color=col, ms=3.4, lw=1.0)
    _logx(ax, KAPPAS); ax.set_yscale("log"); _ratio_axis(ax.yaxis, (1, 2, 5, 10, 20))
    ax.axhline(1, color=LINE, lw=0.7, zorder=0)
    ax.set_xlabel("전자 열전도 배수 κ"); ax.set_ylabel("측정 Δ ÷ 모델 Δ (중심/가장자리)")
    ax.set_title("(c) Kim 챔버에서 1:1 → 1:19 모양 변화의 비", loc="left")
    h = [Line2D([], [], color=c, lw=1.0) for c in (GREY, BLUE, INK)] + [Line2D([], [], color=INK, marker="^", ms=3.4, lw=1.0),
         Line2D([], [], color=INK, marker="o", ms=3.4, lw=1.0, ls=":")]
    ax.legend(h, ["5 mTorr", "10 mTorr", "20 mTorr", "받침대 바닥", "L 24 cm"], loc="upper left", frameon=False, fontsize=7, ncol=2)
    ax = axs[1, 1]
    ax.axvspan(0.01, 0.1, color="#efefef", lw=0, zorder=0)
    ax.plot(ours.kappa_scale, ours.lambda_vs_base, "o-", color=BLUE, ms=3.4, lw=1.0)
    _logx(ax, KAPPAS); ax.set_ylim(0.9, 2.15)
    ax.set_xlabel("전자 열전도 배수 κ"); ax.set_ylabel("형상 감도 ÷ (κ × 1의 값)")
    ax.set_title("(d) 우리 챔버 (10 mTorr, k = 1)", loc="left")
    fig.tight_layout(h_pad=1.6)
    fig.savefig(path); plt.close(fig)


def main(plot_only: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if not plot_only:
        jobs = [(p, g, ks) for p in PRESS for g in GEOMS for ks in KAPPAS]
        with ProcessPoolExecutor(max_workers=2) as ex:
            got = list(ex.map(job, jobs))
        res = pd.DataFrame([r for rows, _ in got for r in rows])
        prof = pd.DataFrame([r for _, pr in got for r in pr])
        res.to_csv(OUT / "model_points.csv", index=False)
        prof.to_csv(OUT / "model_profiles.csv", index=False)
        cmp = compare(res)
        cmp.to_csv(OUT / "compare.csv", index=False)
        ours = our_chamber()
        ours.to_csv(OUT / "our_chamber_kappa.csv", index=False)
        meas_metrics().to_csv(OUT / "meas_metrics.csv", index=False)
    res = pd.read_csv(OUT / "model_points.csv")
    prof = pd.read_csv(OUT / "model_profiles.csv")
    cmp = pd.read_csv(OUT / "compare.csv")
    ours = pd.read_csv(OUT / "our_chamber_kappa.csv")
    plot_profiles(prof, OUT / "kim2013_profiles.png")
    plot_shape(res, cmp, ours, OUT / "kim2013_shape.png")
    print("저장:", OUT)


if __name__ == "__main__":
    main(plot_only="--plot-only" in sys.argv)
