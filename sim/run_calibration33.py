"""모델 보정 두 가지(창 위 차폐 확장, 열 완화 길이 닫힘)의 효과 (docs/33).

    python sim/run_calibration33.py              # 결과는 figures/hybrid/calibration33/ 에 CSV 와 그림 (2코어 약 12분)
    python sim/run_calibration33.py --plot-only  # 저장된 CSV 로 그림만 다시 그림

1. Kim & Chung (2020) 비교(docs/32)를 네 가지 모델 변형으로 다시 계산한다.
     기존 · 차폐 확장 · κ 완화 길이 · 둘 다
   조건 맞춤(흡수 전력, 비공진 k = 0, 공진 (k, φ) 역산)은 docs/32 와 같다.
2. 우리 기준 챔버(R 21 cm, L 6 cm, 이중 코일)의 5·10·20 mTorr 기준점에서 같은 네 변형으로
   n̄_w, ρ, 이득 J = ∂ln(n̄, ρ)/∂ln(P_tot, k), 평균 고정 시 형상 감도, RGA, 등평균 ρ 범위를 비교한다.
기본 모델(GUI)의 설정은 바꾸지 않는다. 보정은 선택 옵션이다(팀 결정, 2026-12-05).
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
from hybrid.config import Config  # noqa: E402
from hybrid.control import iso_mean_scan  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from run_kim2020 import BLUE, INK, KO, LINE, meas, row  # noqa: E402  (글꼴·축 설정도 함께 적용된다)

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "calibration33"
CONDS = [(50, 1), (50, 50), (150, 1), (150, 50)]
H = 0.03                                    # 로그 중심 차분 스텝 (docs/30, 31 과 같음)
BASE_GREY = "#a9a9a9"


def variants(cfg: Config) -> dict:
    return {"기존": cfg,
            "차폐 확장": cfg.with_open_shield(),
            "κ 완화 길이": cfg.with_num(kappa_model="relaxation"),
            "둘 다": cfg.with_open_shield().with_num(kappa_model="relaxation")}


def paper_compare():
    rows, fits, prof = [], [], {}
    for vname, cfg in variants(K.base_config()).items():
        for P, p in CONDS:
            non = K.solve_nonres(cfg, P, p)
            r = row(P, p, "non-resonance", non, vname)
            r.update(R11_pl=float(np.real(non.unit.R_pl[0, 0])), R22_pl=float(np.real(non.unit.R_pl[1, 1])),
                     M12_uH=float(np.imag(non.unit.Z_port[0, 1]) / cfg.op.omega * 1e6))
            rows.append(r); prof[(vname, P, p, "non-resonance")] = K.probe_cut(non)
            f = K.solve_resonance(cfg, P, p, non, stop_unreachable=4)
            r2 = row(P, p, "resonance", f.sol, vname)
            rows.append(r2); prof[(vname, P, p, "resonance")] = K.probe_cut(f.sol)
            fits.append(dict(variant=vname, P_W=P, p_mTorr=p, reached=f.reachable, k=f.k, phi_deg=float(np.degrees(f.phi)),
                             C_implied_pF=f.C_implied * 1e12, P_plasma_W=f.sol.heating.P_abs, P_R2_W=f.P_R2,
                             R22_pl_res=float(np.real(f.sol.unit.R_pl[1, 1])), alive=bool(K.probe_cut(f.sol)["n_cm3"].max() > 1e6)))
            print(f"{vname:8s} {P:3d} W {p:2d} mTorr: non ×{r['n_ratio_geo']:.3g} rms {r['n_shape_rms_pct']:.0f}% | "
                  f"res reach {f.reachable} k {f.k:.2f} φ {np.degrees(f.phi):.1f}° P_pl {f.sol.heating.P_abs:.1f} W ×{r2['n_ratio_geo']:.3g} rms {r2['n_shape_rms_pct']:.0f}%")
    return pd.DataFrame(rows), pd.DataFrame(fits), prof


def jacobian(cfg: Config, base):
    """d ln(n̄, ρ) / d ln(P_tot, k), 중심 차분."""
    J = np.zeros((2, 2))
    for j, key in enumerate(("P_tot", "k")):
        v = getattr(cfg.op, key)
        out = []
        for sgn in (1, -1):
            s = solve_point(cfg.with_op(**{key: v * np.exp(sgn * H)}), guess=base.state)
            out.append(np.log([s.metrics.n_bar, s.metrics.rho]))
        J[:, j] = (out[0] - out[1]) / (2 * H)
    return J


def our_chamber():
    rows = []
    for p in (5.0, 10.0, 20.0):
        for vname, cfg in variants(Config().with_op(p_mtorr=p)).items():
            base = solve_point(cfg)
            J = jacobian(cfg, base)
            rga11 = float((J * np.linalg.inv(J).T)[0, 0])
            shape = J[1, 1] - J[1, 0] * J[0, 1] / J[0, 0]          # 평균 고정 시 d ln ρ / d ln k
            ks = np.array([0.5, 0.7, 1.0, 1.4, 2.0])
            sc = iso_mean_scan(cfg, ks, 0.0, target=base.metrics.n_bar)
            rows.append(dict(p_mTorr=p, variant=vname, converged=base.converged, n_bar_1e16=base.metrics.n_bar / 1e16, rho=base.metrics.rho,
                             J_nP=J[0, 0], J_nk=J[0, 1], J_rP=J[1, 0], J_rk=J[1, 1], shape_sens=shape, rga11=rga11,
                             cond=float(np.linalg.cond(J)), rho_k05=float(sc["rho"][0]), rho_k2=float(sc["rho"][-1]),
                             P_k05=float(sc["P_tot"][0]), P_k2=float(sc["P_tot"][-1]),
                             Te_center=float(base.state.Te_radial()[0]), I0_A=base.heating.I0))
            r = rows[-1]
            print(f"{p:4.0f} mTorr {vname:8s}: n̄ {r['n_bar_1e16']:.3f} ρ {r['rho']:.3f} J [[{J[0,0]:.3f},{J[0,1]:.3f}],[{J[1,0]:.3f},{J[1,1]:.3f}]] "
                  f"shape {shape:.3f} RGA {rga11:.3f} ρ(k 0.5→2) {r['rho_k05']:.3f}→{r['rho_k2']:.3f}")
    return pd.DataFrame(rows)


def plot_profiles(cmp_, fits, prof, qty, path):
    cols = [(50, "non-resonance"), (50, "resonance"), (150, "non-resonance"), (150, "resonance")]
    fig, axes = plt.subplots(2, 4, figsize=(7.2, 4.0), sharex=True, sharey=True)
    yk = "n_cm3" if qty == "n_e_cm3" else "Te"
    for i, p in enumerate((1, 50)):
        for j, (P, case) in enumerate(cols):
            ax = axes[i, j]
            rm, vm = meas(P, p, case, qty)
            ax.plot(rm, vm, "s", ms=3.2, mfc="none", mec=INK, mew=0.9, zorder=3)
            texts = []
            for vname, col, lw in (("기존", BASE_GREY, 1.1), ("둘 다", BLUE, 1.4)):
                c = prof[(vname, P, p, case)]
                r = cmp_[(cmp_.P_W == P) & (cmp_.p_mTorr == p) & (cmp_.case == case) & (cmp_.variant == vname)].iloc[0]
                reached = True
                if case == "resonance":
                    fr = fits[(fits.variant == vname) & (fits.P_W == P) & (fits.p_mTorr == p)].iloc[0]
                    reached = bool(fr.reached)
                if not reached:
                    texts.append(("공진 재현 불가", col))
                elif c["n_cm3"].max() > 1e6:
                    ax.plot(c["r_cm"], c[yk], "-", color=col, lw=lw, zorder=2 if vname == "둘 다" else 1)
                    if qty == "n_e_cm3":
                        texts.append((f"×{r.n_ratio_geo:.2g}, 모양 {r.n_shape_rms_pct:.0f}%", col))
                    else:
                        texts.append((f"{r.Te_mean_model - r.Te_mean_meas:+.1f} V", col))
                else:
                    texts.append(("방전 꺼짐", col))
            for t, (txt, col) in enumerate(texts):
                ax.text(0.04, 0.97 - 0.1 * t, txt, transform=ax.transAxes, va="top", fontsize=7,
                        color=INK if col == BASE_GREY else col)
            if qty == "n_e_cm3":
                ax.set_yscale("log"); ax.set_ylim(1e8, 1e13)
                ax.yaxis.set_major_locator(FixedLocator([1e8, 1e9, 1e10, 1e11, 1e12, 1e13]))
                ax.yaxis.set_minor_locator(LogLocator(subs=np.arange(2, 10)))
            else:
                ax.set_ylim(1, 8)
            ax.set_xlim(-0.6, 19); ax.xaxis.set_major_locator(FixedLocator([0, 5, 10, 15]))
            ax.axvline(9.5, color=LINE, lw=0.7, zorder=0)
            if case == "resonance":
                ax.axvline(17.5, color=LINE, lw=0.7, ls=":", zorder=0)
            if i == 0:
                ax.set_title(f"{P} W, {KO[case]}", loc="left")
            if j == 0:
                ax.set_ylabel(f"{p} mTorr\n" + ("n$_e$ (cm$^{-3}$)" if qty == "n_e_cm3" else "T$_e$, T$_{eff}$ (V)"))
            if i == 1:
                ax.set_xlabel("반경 r (cm)")
    h = [Line2D([], [], ls="none", marker="s", ms=3.2, mfc="none", mec=INK, mew=0.9), Line2D([], [], color=BASE_GREY, lw=1.1),
         Line2D([], [], color=BLUE, lw=1.4), Line2D([], [], color=LINE, lw=0.9), Line2D([], [], color=LINE, lw=0.9, ls=":")]
    fig.legend(h, ["측정 (창 아래 4 cm)", "기존 모델", "보정 모델 (차폐 확장 + κ 완화 길이)", "구동 코일 9.5 cm", "수동 코일 17.5 cm"],
               loc="lower center", ncol=3, frameon=False, bbox_to_anchor=(0.5, 0.0))
    fig.subplots_adjust(wspace=0.08, hspace=0.14, bottom=0.21)
    fig.savefig(path); plt.close(fig)


def save_profiles(prof, path):
    rows = []
    for (vname, P, p, case), c in prof.items():
        for r, n, T in zip(c["r_cm"], c["n_cm3"], c["Te"]):
            rows.append(dict(variant=vname, P_W=P, p_mTorr=p, case=case, r_cm=r, n_cm3=n, Te_V=T))
    pd.DataFrame(rows).to_csv(path, index=False)


def load_profiles(path):
    d = pd.read_csv(path)
    return {(v, int(P), int(p), c): dict(r_cm=g.r_cm.to_numpy(), n_cm3=g.n_cm3.to_numpy(), Te=g.Te_V.to_numpy())
            for (v, P, p, c), g in d.groupby(["variant", "P_W", "p_mTorr", "case"])}


def plot_all():
    cmp_ = pd.read_csv(OUT / "paper_compare.csv"); fits = pd.read_csv(OUT / "resonance_fit.csv")
    prof = load_profiles(OUT / "probe_profiles.csv")
    plot_profiles(cmp_, fits, prof, "n_e_cm3", OUT / "calibration_ne_profiles.png")
    plot_profiles(cmp_, fits, prof, "T_eff_V", OUT / "calibration_Te_profiles.png")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if "--plot-only" not in sys.argv:
        cmp_, fits, prof = paper_compare()
        cmp_.to_csv(OUT / "paper_compare.csv", index=False)
        fits.to_csv(OUT / "resonance_fit.csv", index=False)
        save_profiles(prof, OUT / "probe_profiles.csv")
        our_chamber().to_csv(OUT / "our_chamber_impact.csv", index=False)
    plot_all()
    print("저장:", OUT)


if __name__ == "__main__":
    main()
