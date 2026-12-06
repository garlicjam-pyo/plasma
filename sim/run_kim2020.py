"""Kim & Chung (2020) 실측과 GUI 모델(국소 맥스웰리안 하이브리드)의 비교 (docs/32).

    python sim/run_kim2020.py            # 결과는 figures/hybrid/kim2020/ 에 CSV 와 그림으로 저장 (약 2분)

측정 데이터: sim/ref_data/kim_chung_2020_fig3_fig8.csv (sim/digitize_kim2020.py 로 논문 PDF 에서 추출)
비교 방법과 가정은 sim/hybrid/kim2020.py 머리말에 있다.
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.ticker import FixedLocator, LogLocator

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import kim2020 as K  # noqa: E402
from hybrid import physics as ph  # noqa: E402
from hybrid.config import E_CHARGE, M_ELECTRON  # noqa: E402

HERE = Path(__file__).resolve().parent
from figroot import fig_root  # noqa: E402
OUT = fig_root(HERE.parent) / "kim2020"
MEAS = pd.read_csv(HERE / "ref_data" / "kim_chung_2020_fig3_fig8.csv")
CONDS = [(50, 1), (50, 50), (150, 1), (150, 50)]
CASES = ("non-resonance", "resonance")
KO = {"non-resonance": "비공진", "resonance": "공진"}
BLUE, LIGHT, GREY, INK, LINE = "#1f5fa8", "#8fb3dc", "#8a8a8a", "#222222", "#cfcfcf"
plt.rcParams.update({"font.family": ["Noto Sans CJK KR", "DejaVu Sans"], "axes.unicode_minus": False, "font.size": 9,
                     "axes.titlesize": 9, "axes.labelsize": 9, "legend.fontsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
                     "axes.spines.top": False, "axes.spines.right": False, "xtick.direction": "out", "ytick.direction": "out",
                     "savefig.dpi": 400, "savefig.bbox": "tight"})


def meas(P, p, case, qty):
    d = MEAS[(MEAS.P_W == P) & (MEAS.p_mTorr == p) & (MEAS.case == case) & (MEAS.quantity == qty)].sort_values("r_cm")
    return d.r_cm.to_numpy(float), d.value.to_numpy(float)


def probe_mean(sol):
    c = K.probe_cut(sol)
    return float(np.mean(np.interp(np.arange(0, 18), c["r_cm"], c["n_cm3"])))


def row(P, p, case, sol, variant):
    cut = K.probe_cut(sol)
    rn, vn = meas(P, p, case, "n_e_cm3"); rT, vT = meas(P, p, case, "T_eff_V")
    cn = K.compare(rn, vn, cut["r_cm"], cut["n_cm3"]); cT = K.compare(rT, vT, cut["r_cm"], cut["Te"], log=False)
    return dict(P_W=P, p_mTorr=p, case=case, variant=variant, converged=sol.converged, P_plasma_W=sol.heating.P_abs,
                n_mean_meas=float(vn.mean()), n_mean_model=probe_mean(sol), n_ratio_geo=cn["ratio_geo"],
                n_ratio_min=cn["ratio_min"], n_ratio_max=cn["ratio_max"], n_shape_rms_pct=cn["shape_rms_pct"],
                r_peak_meas=cn["r_peak_meas"], r_peak_model=cn["r_peak_model"],
                n17_n0_meas=cn["edge_center_meas"], n17_n0_model=cn["edge_center_model"],
                Te_mean_meas=float(vT.mean()), Te_mean_model=float(vT.mean() + cT["mean_diff"]),
                Te_range_meas=cT["range_meas"], Te_range_model=cT["range_model"])


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg0 = K.base_config()
    NON, RES, RES0, PROF, rows, fits = {}, {}, {}, {}, [], []
    # ---------------------------------------------------------------- 1. 기준 비교 (흡수 전력, 1D 와 2D)
    for P, p in CONDS:
        NON[(P, p)] = K.solve_nonres(cfg0, P, p)
        RES[(P, p)] = K.solve_resonance(cfg0, P, p, NON[(P, p)])
        RES0[(P, p)] = K.solve_resonance(cfg0, P, p, NON[(P, p)], r2=1e-6)
        for case, sol, tag in (("non-resonance", NON[(P, p)], "1D"), ("resonance", RES[(P, p)].sol, "1D"),
                               ("resonance", RES0[(P, p)].sol, "1D, R2→0")):
            for tr in ("1D", "2D"):
                s = sol if tr == "1D" else K.solve_point(sol.cfg.with_num(transport="full_2d"), guess=sol.state)
                v = tag.replace("1D", tr)
                PROF[(P, p, case, v)] = K.probe_cut(s)
                rows.append(row(P, p, case, s, v))
        mn, mr = K.measured_power(P, p, "non-resonance"), K.measured_power(P, p, "resonance")
        for tag, f in (("R2 = 0.03 Ω", RES[(P, p)]), ("R2 → 0", RES0[(P, p)])):
            fits.append(dict(P_W=P, p_mTorr=p, passive=tag, R_eq_meas_non=mn["R_eq"], R_eq_meas_res=mr["R_eq"],
                             R11_model_non=float(np.real(NON[(P, p)].unit.R_pl[0, 0])), target=f.R_eq_target, reached=f.reachable,
                             k=f.k, phi_deg=float(np.degrees(f.phi)), C_implied_pF=f.C_implied * 1e12,
                             P_passive_W=f.passive_power, P_R2_W=f.P_R2, P_plasma_W=f.sol.heating.P_abs))
    cmp_ = pd.DataFrame(rows); cmp_.to_csv(OUT / "compare_probe_height.csv", index=False)
    pd.DataFrame(fits).to_csv(OUT / "resonance_fit.csv", index=False)
    Zvac = K.vacuum_impedance(cfg0.with_op(R_coil_in=0.0, R_coil_out=K.R2))
    w = cfg0.op.omega
    pd.DataFrame([dict(L11_uH=np.imag(Zvac[0, 0]) / w * 1e6, L22_uH=np.imag(Zvac[1, 1]) / w * 1e6,
                       M12_uH=np.imag(Zvac[0, 1]) / w * 1e6, C_res_pF=1e12 / (w * np.imag(Zvac[1, 1])))]).to_csv(OUT / "vacuum_inductance.csv", index=False)
    # ---------------------------------------------------------------- 2. 회로 검산과 등가 전력
    circ, eqp = [], []
    for P, p in CONDS:
        s = K.solve_nonres(cfg0, P, p, circuit=True, guess=NON[(P, p)].state)
        m = K.measured_power(P, p, "non-resonance")
        circ.append(dict(P_W=P, p_mTorr=p, case="non-resonance", I1_meas=m["I1"], I1_model=s.heating.I0 / np.sqrt(2),
                         eta_meas=m["eta"], eta_model=s.heating.P_abs / P, n_mean_meas=meas(P, p, "non-resonance", "n_e_cm3")[1].mean(),
                         n_mean_model=probe_mean(s)))
        f = RES[(P, p)]
        s2 = K.solve_point(f.sol.cfg.with_op(P_tot=P, R_coil_in=K.R1), guess=f.sol.state)
        m2 = K.measured_power(P, p, "resonance")
        circ.append(dict(P_W=P, p_mTorr=p, case="resonance", I1_meas=m2["I1"], I1_model=s2.heating.I0 / np.sqrt(2),
                         eta_meas=m2["eta"], eta_model=s2.heating.P_abs / P, n_mean_meas=meas(P, p, "resonance", "n_e_cm3")[1].mean(),
                         n_mean_model=probe_mean(s2)))
        target, Pt, s = meas(P, p, "non-resonance", "n_e_cm3")[1].mean(), m["P_abs"], NON[(P, p)]
        for _ in range(8):
            Pt = Pt * target / probe_mean(s)
            s = K.solve_point(s.cfg.with_op(P_tot=Pt), guess=s.state)
        eqp.append(dict(P_W=P, p_mTorr=p, P_abs_meas=m["P_abs"], P_equiv=Pt, fraction=Pt / m["P_abs"]))
    pd.DataFrame(circ).to_csv(OUT / "circuit_check.csv", index=False)
    pd.DataFrame(eqp).to_csv(OUT / "equivalent_power.csv", index=False)
    # ---------------------------------------------------------------- 3. 창 두께 민감도
    win = []
    for wcm in (1.0, 1.5, 2.0, 2.5):
        cw = K.base_config(window=wcm / 100)
        for P, p in CONDS:
            non = K.solve_nonres(cw, P, p, guess=NON[(P, p)].state)
            r = row(P, p, "non-resonance", non, "1D")
            d = dict(window_cm=wcm, P_W=P, p_mTorr=p, R11_pl=float(np.real(non.unit.R_pl[0, 0])), R22_pl=float(np.real(non.unit.R_pl[1, 1])),
                     non_ratio=r["n_ratio_geo"], non_shape=r["n_shape_rms_pct"])
            f = K.solve_resonance(cw, P, p, non)
            r2 = row(P, p, "resonance", f.sol, "1D")
            d.update(res_reached=f.reachable, res_k=f.k, res_phi_deg=float(np.degrees(f.phi)), res_P_plasma=f.sol.heating.P_abs,
                     res_ratio=r2["n_ratio_geo"], res_shape=r2["n_shape_rms_pct"])
            win.append(d)
    pd.DataFrame(win).to_csv(OUT / "window_sensitivity.csv", index=False)
    # ---------------------------------------------------------------- 4. 원인 진단
    diag = []
    for P, p in CONDS:
        s = NON[(P, p)]
        diag.append(row(P, p, "non-resonance", s, "base"))
        diag.append(row(P, p, "non-resonance", K.solve_point(s.cfg.with_num(axial_closure="h_factor"), guess=s.state), "axial h_L"))
        diag.append(row(P, p, "non-resonance", K.solve_point(s.cfg.with_op(T_gas=600.0), guess=s.state), "T_gas 600 K"))
        Te = float(s.state.Te_radial()[0]); c = s.cfg
        nu_m = c.op.n_gas * ph.K_el(Te)
        dl = E_CHARGE * (ph.collision_loss_rate(Te + 1e-3, c.op.n_gas) - ph.collision_loss_rate(Te - 1e-3, c.op.n_gas)) / 2e-3
        diag[-3]["l_T_cm"] = 100 * np.sqrt(2.5 * E_CHARGE**2 * Te / (M_ELECTRON * nu_m) / dl)
    KAP = {}
    for P in (50, 150):
        s = NON[(P, 50)]
        for ks in (0.3, 0.1, 0.03):
            s2 = K.solve_point(s.cfg.with_num(kappa_scale=ks), guess=s.state)
            f = K.solve_resonance(cfg0.with_num(kappa_scale=ks), P, 50, s2)
            KAP[(P, ks)] = (s2, f.sol)
            diag.append(row(P, 50, "non-resonance", s2, f"kappa x{ks}"))
            diag.append(row(P, 50, "resonance", f.sol, f"kappa x{ks}"))
    pd.DataFrame(diag).to_csv(OUT / "diagnostics.csv", index=False)
    # ---------------------------------------------------------------- 5. 그림
    plot_profiles(cmp_, PROF, "n_e_cm3", OUT / "kim2020_ne_profiles.png")
    plot_profiles(cmp_, PROF, "T_eff_V", OUT / "kim2020_Te_profiles.png")
    plot_kappa(NON, RES, KAP, OUT / "kim2020_kappa_shape.png")
    print(cmp_[cmp_.variant == "1D"][["P_W", "p_mTorr", "case", "n_ratio_geo", "n_shape_rms_pct", "Te_mean_meas", "Te_mean_model"]].round(3))
    print("저장:", OUT)


def _legend(fig, extra):
    h = [Line2D([], [], ls="none", marker="s", ms=3.2, mfc="none", mec=INK, mew=0.9)] + [x[0] for x in extra]
    fig.legend(h, ["측정 (창 아래 4 cm)"] + [x[1] for x in extra], loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.0))


def plot_profiles(cmp_, PROF, qty, path):
    cols = [(50, "non-resonance"), (50, "resonance"), (150, "non-resonance"), (150, "resonance")]
    fig, axes = plt.subplots(2, 4, figsize=(7.2, 4.0), sharex=True, sharey=True)
    for i, p in enumerate((1, 50)):
        for j, (P, case) in enumerate(cols):
            ax = axes[i, j]
            rm, vm = meas(P, p, case, qty)
            ax.plot(rm, vm, "s", ms=3.2, mfc="none", mec=INK, mew=0.9, zorder=3)
            yk = "n_cm3" if qty == "n_e_cm3" else "Te"
            cut = PROF[(P, p, case, "1D")]
            alive = cut["n_cm3"].max() > 1e6
            if alive:
                ax.plot(cut["r_cm"], cut[yk], "-", color=BLUE, lw=1.4, zorder=2)
            if case == "resonance":
                c0 = PROF[(P, p, case, "1D, R2→0")]
                ax.plot(c0["r_cm"], c0[yk], "--", color=GREY, lw=1.1, zorder=1)
            if qty == "n_e_cm3":
                ax.set_yscale("log"); ax.set_ylim(1e8, 1e12)
                ax.yaxis.set_major_locator(FixedLocator([1e8, 1e9, 1e10, 1e11, 1e12]))
                ax.yaxis.set_minor_locator(LogLocator(subs=np.arange(2, 10)))
            else:
                ax.set_ylim(1, 7)
            ax.set_xlim(-0.6, 19); ax.xaxis.set_major_locator(FixedLocator([0, 5, 10, 15]))
            ax.axvline(9.5, color=LINE, lw=0.7, zorder=0)
            if case == "resonance":
                ax.axvline(17.5, color=LINE, lw=0.7, ls=":", zorder=0)
            r = cmp_[(cmp_.P_W == P) & (cmp_.p_mTorr == p) & (cmp_.case == case) & (cmp_.variant == "1D")].iloc[0]
            txt = ("모델: 방전 유지 안 됨" if not alive else f"모델/측정 ×{r.n_ratio_geo:.2g}" if qty == "n_e_cm3"
                   else f"모델 − 측정 {r.Te_mean_model - r.Te_mean_meas:+.1f} V")
            ax.text(0.04, 0.96, txt, transform=ax.transAxes, va="top", fontsize=8, color=BLUE if alive else INK)
            if i == 0:
                ax.set_title(f"{P} W, {KO[case]}", loc="left")
            if j == 0:
                ax.set_ylabel(f"{p} mTorr\n" + ("n$_e$ (cm$^{-3}$)" if qty == "n_e_cm3" else "T$_e$, T$_{eff}$ (V)"))
            if i == 1:
                ax.set_xlabel("반경 r (cm)")
    _legend(fig, [(Line2D([], [], color=BLUE, lw=1.4), "모델 (GUI, 반경 1D)"),
                  (Line2D([], [], color=GREY, lw=1.1, ls="--"), "모델, 수동 코일 손실 0 (진단)"),
                  (Line2D([], [], color=LINE, lw=0.9), "구동 코일 반경 9.5 cm"),
                  (Line2D([], [], color=LINE, lw=0.9, ls=":"), "수동 코일 반경 17.5 cm")])
    fig.subplots_adjust(wspace=0.08, hspace=0.14, bottom=0.21)
    fig.savefig(path); plt.close(fig)


def plot_kappa(NON, RES, KAP, path):
    P, p = 150, 50
    sols = {(1.0, "non-resonance"): NON[(P, p)], (1.0, "resonance"): RES[(P, p)].sol,
            (0.1, "non-resonance"): KAP[(P, 0.1)][0], (0.1, "resonance"): KAP[(P, 0.1)][1]}
    fig, axes = plt.subplots(2, 2, figsize=(7.2, 4.4), sharex=True, sharey="row")
    for j, case in enumerate(CASES):
        rn, vn = meas(P, p, case, "n_e_cm3"); rT, vT = meas(P, p, case, "T_eff_V")
        a, b = axes[0, j], axes[1, j]
        a.plot(rn, vn / vn.max(), "s", ms=3.2, mfc="none", mec=INK, mew=0.9, zorder=3)
        b.plot(rT, vT, "s", ms=3.2, mfc="none", mec=INK, mew=0.9, zorder=3)
        for ks, col in ((1.0, BLUE), (0.1, LIGHT)):
            c = K.probe_cut(sols[(ks, case)])
            a.plot(c["r_cm"], c["n_cm3"] / c["n_cm3"][c["r_cm"] <= 18].max(), color=col, lw=1.4)
            b.plot(c["r_cm"], c["Te"], color=col, lw=1.4)
        for ax in (a, b):
            ax.axvline(9.5, color=LINE, lw=0.7, zorder=0)
            if case == "resonance":
                ax.axvline(17.5, color=LINE, lw=0.7, ls=":", zorder=0)
            ax.set_xlim(-0.6, 19); ax.xaxis.set_major_locator(FixedLocator([0, 5, 10, 15]))
        a.set_ylim(0, 1.08); b.set_ylim(1, 5.2)
        a.set_title(f"150 W, 50 mTorr, {KO[case]}", loc="left"); b.set_xlabel("반경 r (cm)")
    axes[0, 0].set_ylabel("n$_e$ / 최댓값"); axes[1, 0].set_ylabel("T$_e$, T$_{eff}$ (V)")
    h = [Line2D([], [], ls="none", marker="s", ms=3.2, mfc="none", mec=INK, mew=0.9), Line2D([], [], color=BLUE, lw=1.4),
         Line2D([], [], color=LIGHT, lw=1.4), Line2D([], [], color=LINE, lw=0.9), Line2D([], [], color=LINE, lw=0.9, ls=":")]
    fig.legend(h, ["측정", "모델, κ$_e$ 기본값", "모델, κ$_e$ × 0.1", "구동 코일 9.5 cm", "수동 코일 17.5 cm"],
               loc="lower center", ncol=5, frameon=False, bbox_to_anchor=(0.5, 0.0))
    fig.subplots_adjust(wspace=0.08, hspace=0.18, bottom=0.17)
    fig.savefig(path); plt.close(fig)


if __name__ == "__main__":
    main()
