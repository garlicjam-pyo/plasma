"""Lee et al. (2013) 실측(10·20 mTorr, 수동 공진 안테나)과 GUI 모델의 비교 (docs/34).

    python sim/run_lee2013.py              # 결과는 figures/hybrid/lee2013/ 에 CSV 와 그림 (2코어 약 5분)
    python sim/run_lee2013.py --plot-only  # 저장된 CSV 로 그림만 다시 그림
    python sim/run_lee2013.py --sweep-only # C 훑기와 비교만 다시 (진단·점검 CSV 는 그대로)
    python sim/run_lee2013.py --diag-only  # 진단·점검만 다시 (훑기 CSV 는 그대로)

측정 데이터: sim/ref_data/lee2013_fig6_10mTorr_radial.csv, lee2013_fig7_20mTorr.csv (sim/digitize_lee2013.py)
조건 맞춤과 수동 코일 풀이는 sim/hybrid/lee2013.py 머리말에 있다.

1. 10·20 mTorr 에서 κ 두 닫힘(유체, 완화 길이)으로 C = 60–250 pF 를 훑는다(170 pF 에서 바깥쪽으로 이어 풀기).
   기준 형상은 팀 결정대로 L = 19 cm, 단면 z = 9.5 cm.
   민감도: 측정 기판(지름 약 30 cm, 그림 5)을 플라즈마의 바닥 벽으로 본 형상(L = 9.5 cm, 단면은 기판 위 z = 0).
2. 측정이 있는 C 에서 단면을 측정과 비교한다(수준 = 기하평균 비, 모양 = 로그 비의 RMS).
3. 진단: 모델이 낼 수 있는 모양의 한계(안쪽 코일만 / 바깥 코일만)를 열전도·이온 이동도 배수를 바꿔 가며 본다.
4. 점검: 격자(Nr 60), 창 위 차폐 확장.
"""
from __future__ import annotations

import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):   # 프로세스 두 개가 BLAS 스레드로 코어를 다투지 않게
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
from hybrid.coupled import solve_point  # noqa: E402
from run_kim2020 import BLUE, GREY, INK, LIGHT, LINE  # noqa: E402  (글꼴·축 설정도 함께 적용된다)

STYLE = {"유체 κ": (BLUE, "-"), "완화 길이 κ": (LIGHT, "--"), "기판 바닥, 유체 κ": (GREY, "-"), "기판 바닥, 완화 길이 κ": (GREY, ":")}
HERE = Path(__file__).resolve().parent
from figroot import fig_root  # noqa: E402
OUT = fig_root(HERE.parent) / "lee2013"
M6 = pd.read_csv(HERE / "ref_data" / "lee2013_fig6_10mTorr_radial.csv")
M7 = pd.read_csv(HERE / "ref_data" / "lee2013_fig7_20mTorr.csv")
SUB = (dict(L=0.095, z_w=0.0), 0.0)               # 기판을 바닥 벽으로: (형상, 단면 높이 [m])
FULL = ({}, LE.Z_PROBE)
RELAX = dict(kappa_model="relaxation")
# 이름 → (형상 바꿈, 단면 높이, 수치 옵션)
VARIANTS = {"유체 κ": (*FULL, {}), "완화 길이 κ": (*FULL, RELAX),
            "기판 바닥, 유체 κ": (*SUB, {}), "기판 바닥, 완화 길이 κ": (*SUB, RELAX)}
C_SWEEP = np.array([60, 70, 100, 130, 140, 150, 160, 165, 168, 170, 172, 175, 180, 200, 230, 250]) * 1e-12
MEAS_C = {10: (70, 170, 230), 20: (140, 160, 170)}
R_EDGE = 135.0                                    # 모양 지표 n(135 mm) / n(5 mm): 10 mTorr 지도에서 끝까지 덮이는 고리
DIAG = {"유체 κ": (*FULL, {}), "완화 길이 κ": (*FULL, RELAX), "κ × 0.03": (*FULL, dict(kappa_scale=0.03)),
        "μ_i × 0.3": (*FULL, dict(mobility_scale=0.3)), "기판 바닥, 유체 κ": (*SUB, {}), "기판 바닥, 완화 길이 κ": (*SUB, RELAX),
        "기판 바닥, κ × 0.3": (*SUB, dict(kappa_scale=0.3)), "기판 바닥, κ × 0.1": (*SUB, dict(kappa_scale=0.1)),
        "기판 바닥, κ × 0.03": (*SUB, dict(kappa_scale=0.03))}


def make_cfg(p: int, geom: dict, num: dict):
    return LE.base_config(p).with_geom(**geom).with_num(**num)


# ---------------------------------------------------------------- 측정
def meas(p: int, C: int):
    """(반경 mm, n cm^-3, 아래·위 범위). 10 mTorr: 고리 평균(10–90 백분위). 20 mTorr: 지름 단면 점(±x 를 |x| 로 접음)."""
    if p == 10:
        d = M6[(M6.C_pF == C) & M6.r_mm.notna()].sort_values("r_mm")
        return d.r_mm.to_numpy(), d.n_mean_cm3.to_numpy(), d.n_p10_cm3.to_numpy(), d.n_p90_cm3.to_numpy()
    d = M7[M7.C_pF == C].copy()
    d["r"] = d.x_mm.abs()
    return d.r.to_numpy(), d.n_cm3.to_numpy(), None, None


def meas_ratio(p: int, C: int) -> float:
    """측정 모양 지표 n(가장자리)/n(중심). 20 mTorr 는 ±143 mm 두 점의 기하평균 / 0 mm."""
    if p == 10:
        r, v, _, _ = meas(10, C)
        return float(np.interp(R_EDGE, r, v) / np.interp(5.0, r, v))
    d = M7[M7.C_pF == C]
    edge = d[d.x_mm.abs() > 140].n_cm3.to_numpy()
    return float(np.exp(np.log(edge).mean()) / d.loc[d.x_mm.abs().idxmin(), "n_cm3"])


def model_ratio(cut: dict, p: int) -> float:
    r_e = R_EDGE if p == 10 else 143.0
    return float(np.interp(r_e, cut["r_mm"], cut["n_cm3"]) / np.interp(5.0 if p == 10 else 0.0, cut["r_mm"], cut["n_cm3"]))


# ---------------------------------------------------------------- 계산
def sweep(p: int, vname: str, geom: dict, z: float, num: dict):
    cfg = make_cfg(p, geom, num)
    inner = solve_point(cfg.with_op(k=0.0, phi=0.0))
    res, X_off = LE.calibrate(cfg, guess=inner.state)
    out, prof = [], {}
    order = [C_SWEEP[C_SWEEP >= LE.C_RES], C_SWEEP[C_SWEEP < LE.C_RES][::-1]]   # 170 pF 에서 위로, 아래로 이어 풀기
    for branch in order:
        a2, guess = res.a2, res.sol.state
        for C in branch:
            r = res if abs(C / LE.C_RES - 1) < 1e-9 else LE.solve_passive(cfg, LE.x_ext(C, X_off, cfg.op.omega), C=C, a2_0=a2, guess=guess)
            a2, guess = r.a2, r.sol.state
            cut = LE.probe_cut(r.sol, z)
            out.append(dict(p_mTorr=p, variant=vname, C_pF=round(C * 1e12, 1), k=abs(r.a2), phi_deg=float(np.degrees(np.angle(r.a2))),
                            X_loop=r.X_loop, P_plasma=r.P_plasma, P_R1=r.P_R1, P_R2=r.P_R2, converged=r.converged, iters=r.iters,
                            n_center=float(np.interp(5.0, cut["r_mm"], cut["n_cm3"])), ratio=model_ratio(cut, p),
                            Te_center=float(np.interp(5.0, cut["r_mm"], cut["Te"])), Te_140=float(np.interp(140.0, cut["r_mm"], cut["Te"]))))
            prof[round(C * 1e12)] = cut
    prof["inner"] = LE.probe_cut(inner, z)
    df = pd.DataFrame(out).drop_duplicates(["C_pF"]).sort_values("C_pF")
    I1 = res.sol.heating.I0
    return df, prof, dict(p_mTorr=p, variant=vname, X_off=X_off, k_res=abs(res.a2), phi_res_deg=float(np.degrees(np.angle(res.a2))),
                          M_res_uH=float(np.imag(res.sol.unit.Z_port[1, 0]) / cfg.op.omega * 1e6),
                          R22_pl_res=float(np.real(res.sol.unit.R_pl[1, 1])), R11_pl_res=float(np.real(res.sol.unit.R_pl[0, 0])),
                          I1_peak_A=I1, I2_peak_A=abs(res.a2) * I1, V2_peak_V=abs(res.a2) * I1 * cfg.op.omega * LE.L2_PAPER,
                          P_plasma_W=res.P_plasma, P_R2_W=res.P_R2)


def _sweep_job(job):
    return sweep(*job)


def compare_rows(p, vname, prof):
    rows = []
    for C in MEAS_C[p]:
        r, v, _, _ = meas(p, C)
        c = LE.compare(r, v, prof[C]["r_mm"], prof[C]["n_cm3"])
        rows.append(dict(p_mTorr=p, variant=vname, C_pF=C, n_ratio_geo=c["ratio_geo"], n_shape_rms_pct=c["shape_rms_pct"],
                         ratio_meas=meas_ratio(p, C), ratio_model=model_ratio(prof[C], p)))
    return rows


def diagnostics():
    """모양 한계: 안쪽 코일만(k = 0), 바깥 코일만(k = 1000). 170 pF 공진 맞춤 해도 함께."""
    rows = []
    for p in (10, 20):
        for name, (geom, z, kw) in DIAG.items():
            cfg = make_cfg(p, geom, kw)
            s_in = solve_point(cfg.with_op(k=0.0, phi=0.0))
            s_out = solve_point(cfg.with_op(k=1e3, phi=0.0), guess=s_in.state)
            res, _ = LE.calibrate(cfg, guess=s_in.state)
            for tag, s in (("안쪽 코일만", s_in), ("170 pF 공진", res.sol), ("바깥 코일만", s_out)):
                cut = LE.probe_cut(s, z)
                S_at = np.interp([104.0, 140.0], s.grid.r * 1000, s.heating.S)     # z 적분 가열 [W/m²]
                rows.append(dict(p_mTorr=p, variant=name, drive=tag, ratio=model_ratio(cut, p), S104_over_S140=float(S_at[0] / S_at[1]),
                                 n_center=float(np.interp(5.0, cut["r_mm"], cut["n_cm3"])),
                                 Te_center=float(np.interp(5.0, cut["r_mm"], cut["Te"])), Te_140=float(np.interp(140.0, cut["r_mm"], cut["Te"])),
                                 converged=s.converged))
            print(f"  진단 {p} mTorr {name}: 완료", flush=True)
    return pd.DataFrame(rows)


def our_chamber():
    """우리 기준 챔버(10 mTorr, 300 W, k = 1)의 형상 감도를 유효 열전도 배수별로. Lee 진단이 가리키는 κ 범위를 이득 비 λ 로 옮긴다."""
    from hybrid.config import Config
    from run_calibration33 import jacobian
    rows = []
    for ks in (1.0, 0.3, 0.1, 0.03):
        cfg = Config().with_op(p_mtorr=10).with_num(kappa_scale=ks)
        base = solve_point(cfg)
        J = jacobian(cfg, base)
        rows.append(dict(kappa_scale=ks, rho=base.metrics.rho, n_bar=base.metrics.n_bar, J_rho_k=J[1, 1],
                         shape_sens=J[1, 1] - J[1, 0] * J[0, 1] / J[0, 0], converged=base.converged))
    df = pd.DataFrame(rows)
    df["lambda_vs_base"] = df.shape_sens / df.shape_sens.iloc[0]
    return df


def checks():
    """격자와 차폐 점검 (10 mTorr, 유체 κ): 170 pF 공진과 70 pF."""
    rows = []
    for tag, cfg in (("기준 (Nr 88)", LE.base_config(10)), ("Nr 60", LE.base_config(10, Nr=60)),
                     ("창 위 차폐 확장", LE.base_config(10).with_open_shield())):
        res, X_off = LE.calibrate(cfg)
        r70 = LE.solve_passive(cfg, LE.x_ext(70e-12, X_off, cfg.op.omega), C=70e-12, a2_0=0.02, guess=res.sol.state)
        Zv = LE.vacuum_impedance(cfg)
        for C, r in ((170, res), (70, r70)):
            cut = LE.probe_cut(r.sol)
            rows.append(dict(check=tag, C_pF=C, k=abs(r.a2), ratio=model_ratio(cut, 10), n_center=float(np.interp(5.0, cut["r_mm"], cut["n_cm3"])),
                             M_vac_uH=float(np.imag(Zv[1, 0]) / cfg.op.omega * 1e6), L22_vac_uH=float(np.imag(Zv[1, 1]) / cfg.op.omega * 1e6),
                             X_off=X_off))
            if tag.startswith("기준"):          # 같은 전류비에서 2D 수송
                s2 = solve_point(r.sol.cfg.with_num(transport="full_2d"))
                c2 = LE.probe_cut(s2)
                rows.append(dict(check="2D 수송, 같은 전류비", C_pF=C, k=abs(r.a2), ratio=model_ratio(c2, 10),
                                 n_center=float(np.interp(5.0, c2["r_mm"], c2["n_cm3"])), converged=s2.converged))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 그림
def _style(ax):
    ax.set_yscale("log")
    ax.axvline(70, color=LINE, lw=0.7, zorder=0)
    ax.axvline(140, color=LINE, lw=0.7, ls=":", zorder=0)


def plot_profiles(prof: pd.DataFrame, path: Path):
    fig, axs = plt.subplots(2, 3, figsize=(7.2, 4.9), sharex=True)
    for i, p in enumerate((10, 20)):
        for j, C in enumerate(MEAS_C[p]):
            ax = axs[i, j]
            r, v, lo, hi = meas(p, C)
            if lo is not None:
                ax.fill_between(r, lo, hi, color="#e4e4e4", lw=0, zorder=0)
                ax.plot(r, v, "s", ms=3.0, mfc="none", mec=INK, mew=0.9, zorder=3)
            else:
                d = M7[M7.C_pF == C]
                ax.plot(d[d.x_mm < 0].x_mm.abs(), d[d.x_mm < 0].n_cm3, "s", ms=3.0, mfc="none", mec=INK, mew=0.9, zorder=3)
                ax.plot(d[d.x_mm >= 0].x_mm, d[d.x_mm >= 0].n_cm3, "s", ms=3.0, mfc=INK, mec=INK, mew=0.9, zorder=3)
            for vname, (col, ls) in STYLE.items():
                q = prof[(prof.p_mTorr == p) & (prof.variant == vname) & (prof.C_pF == C)]
                ax.plot(q.r_mm, q.n_cm3, ls, color=col, lw=1.3 if col != GREY else 1.0, zorder=2)
            _style(ax)
            ax.set_ylim(8e9, 4e11); ax.set_xlim(-6, 152)
            ax.set_title(f"{p} mTorr, {C} pF" + ("  (공진)" if C == 170 else ""), loc="left")
            if j == 0:
                ax.set_ylabel("n$_e$ (cm$^{-3}$)")
            if i == 1:
                ax.set_xlabel("반경 r (mm)")
    h = [Line2D([], [], ls="none", marker="s", ms=3.0, mfc="none", mec=INK, mew=0.9),
         Line2D([], [], ls="none", marker="s", ms=3.0, mfc=INK, mec=INK, mew=0.9),
         *[Line2D([], [], color=c, lw=1.3 if c != GREY else 1.0, ls=l) for c, l in STYLE.values()],
         Line2D([], [], color=LINE, lw=0.9), Line2D([], [], color=LINE, lw=0.9, ls=":")]
    lab = ["측정: 10 mTorr 고리 평균(띠 10–90 %), 20 mTorr −x 쪽", "측정: 20 mTorr +x 쪽",
           "모델 L 19 cm, 유체 κ", "모델 L 19 cm, 완화 길이 κ", "기판 바닥 L 9.5 cm, 유체 κ", "기판 바닥 L 9.5 cm, 완화 길이 κ",
           "구동 코일 7 cm", "수동 코일 14 cm"]
    fig.legend(h, lab, loc="lower center", ncol=2, frameon=False, bbox_to_anchor=(0.5, -0.13))
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(path); plt.close(fig)


def _ratio_axis(axis):
    """가장자리/중심 로그 축: 0.1, 0.2, 0.5, 1, 2, 5 를 보통 숫자로."""
    axis.set_major_locator(FixedLocator([0.1, 0.2, 0.5, 1, 2, 5]))
    axis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    axis.set_minor_formatter(NullFormatter())


def plot_shape(sw: pd.DataFrame, diag: pd.DataFrame, path: Path):
    fig = plt.figure(figsize=(7.2, 5.9))
    gs = fig.add_gridspec(2, 2, height_ratios=(1, 1.25), hspace=0.62, wspace=0.28)
    for j, p in enumerate((10, 20)):
        ax = fig.add_subplot(gs[0, j])
        for vname, (col, ls) in STYLE.items():
            q = sw[(sw.p_mTorr == p) & (sw.variant == vname)]
            ax.plot(q.C_pF, q.ratio, ls, color=col, lw=1.3 if col != GREY else 1.0)
        Cs = MEAS_C[p]
        ax.plot(Cs, [meas_ratio(p, C) for C in Cs], "s", ms=3.6, mfc="none", mec=INK, mew=1.0, zorder=3)
        ax.axhline(1.0, color=LINE, lw=0.7, zorder=0)
        ax.set_yscale("log"); ax.set_ylim(0.1, 8); _ratio_axis(ax.yaxis)
        ax.set_xlabel("가변 커패시턴스 C (pF)")
        ax.set_title(f"({'ab'[j]}) {p} mTorr: C에 따른 모양", loc="left")
        if j == 0:
            ax.set_ylabel("가장자리 / 중심 밀도")
    h = [*[Line2D([], [], color=c, lw=1.3 if c != GREY else 1.0, ls=l) for c, l in STYLE.values()],
         Line2D([], [], ls="none", marker="s", ms=3.6, mfc="none", mec=INK, mew=1.0)]
    lab = ["L 19 cm, 유체 κ", "L 19 cm, 완화 길이 κ", "기판 바닥, 유체 κ", "기판 바닥, 완화 길이 κ", "측정"]
    fig.legend(h, lab, loc="upper center", ncol=5, frameon=False, bbox_to_anchor=(0.5, 0.568))
    # 진단: 모델이 낼 수 있는 모양 범위
    ax = fig.add_subplot(gs[1, :])
    names = list(DIAG)
    for p, col, dy in ((10, BLUE, -0.17), (20, GREY, 0.17)):
        for i, name in enumerate(names):
            d = diag[(diag.p_mTorr == p) & (diag.variant == name)].set_index("drive").ratio
            if d.empty:
                continue
            ax.plot([d["안쪽 코일만"], d["바깥 코일만"]], [i + dy] * 2, "-", color=col, lw=1.2)
            ax.plot(d["안쪽 코일만"], i + dy, "o", ms=3.4, color=col)
            ax.plot(d["바깥 코일만"], i + dy, ">", ms=3.8, color=col)
    for p, C_off, C_on, col in ((10, 70, 170, BLUE), (20, 140, 170, GREY)):
        for C in (C_off, C_on):
            ax.axvline(meas_ratio(p, C), color=col, lw=0.9, ls="--", zorder=0)
    ax.set_yticks(range(len(names))); ax.set_yticklabels([n.replace("μ_i", "이온 이동도") for n in names]); ax.invert_yaxis()
    ax.set_xscale("log"); ax.set_xlim(0.12, 7); _ratio_axis(ax.xaxis); ax.axvline(1.0, color=LINE, lw=0.7, zorder=0)
    ax.set_xlabel("가장자리 / 중심 밀도")
    ax.set_title("(c) 모델이 낼 수 있는 모양의 범위: 안쪽 코일만(●) → 바깥 코일만(▶), 점선은 측정(비공진, 공진)", loc="left")
    h = [Line2D([], [], color=BLUE, lw=1.2), Line2D([], [], color=GREY, lw=1.2)]
    ax.legend(h, ["10 mTorr", "20 mTorr"], loc="lower right", frameon=False)
    fig.savefig(path); plt.close(fig)


def main(plot_only: bool = False, sweep_only: bool = False, diag_only: bool = False) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    if diag_only:
        diagnostics().to_csv(OUT / "shape_limits.csv", index=False, float_format="%.6g")
        our_chamber().to_csv(OUT / "our_chamber_kappa.csv", index=False, float_format="%.6g")
        checks().to_csv(OUT / "checks.csv", index=False, float_format="%.6g")
    if not (plot_only or diag_only):
        sws, profs, fits, cmps = [], [], [], []
        jobs = [(p, vname, geom, z, kw) for p in (10, 20) for vname, (geom, z, kw) in VARIANTS.items()]
        with ProcessPoolExecutor(max_workers=2) as ex:          # 조합마다 독립이라 2코어로 나눈다
            for (p, vname, *_), (df, prof, fit) in zip(jobs, ex.map(_sweep_job, jobs)):
                sws.append(df); fits.append(fit); cmps += compare_rows(p, vname, prof)
                for C, cut in prof.items():
                    profs.append(pd.DataFrame(dict(p_mTorr=p, variant=vname, C_pF=C, r_mm=cut["r_mm"], n_cm3=cut["n_cm3"], Te=cut["Te"])))
                print(f"  {p} mTorr {vname}: 훑기 완료", flush=True)
        pd.concat(sws).to_csv(OUT / "sweep.csv", index=False, float_format="%.6g")
        pd.concat(profs).to_csv(OUT / "profiles.csv", index=False, float_format="%.6g")
        pd.DataFrame(fits).to_csv(OUT / "resonance_fit.csv", index=False, float_format="%.6g")
        pd.DataFrame(cmps).to_csv(OUT / "compare.csv", index=False, float_format="%.6g")
        if not sweep_only:
            diagnostics().to_csv(OUT / "shape_limits.csv", index=False, float_format="%.6g")
            our_chamber().to_csv(OUT / "our_chamber_kappa.csv", index=False, float_format="%.6g")
            checks().to_csv(OUT / "checks.csv", index=False, float_format="%.6g")
    prof = pd.read_csv(OUT / "profiles.csv")
    prof = prof[prof.C_pF != "inner"].astype({"C_pF": float})
    plot_profiles(prof, OUT / "lee2013_ne_profiles.png")
    plot_shape(pd.read_csv(OUT / "sweep.csv"), pd.read_csv(OUT / "shape_limits.csv"), OUT / "lee2013_shape.png")
    print("저장:", OUT)


if __name__ == "__main__":
    main(plot_only="--plot-only" in sys.argv, sweep_only="--sweep-only" in sys.argv, diag_only="--diag-only" in sys.argv)
