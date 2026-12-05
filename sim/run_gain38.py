"""제어 입력 변화에 대한 밀도 응답 크기: 모델과 실측 비교 (docs/38).

    python sim/run_gain38.py park      # Park 2017 챔버에서 전력 주사 (몇 초)
    python sim/run_gain38.py ours      # 우리 챔버 이득 행렬과 열전도 변형 (몇 초)
    python sim/run_gain38.py ref       # Lee 2013·Kim 2020 의 k 변화 비교 (저장된 결과만 씀, 몇 초)
    python sim/run_gain38.py ctrl      # 이득 왜곡에 대한 제어기 선형 해석 (몇 초)
    python sim/run_gain38.py plot      # 요약 표(distortion_summary.csv)와 그림 두 장
    python sim/run_gain38.py all

결과는 figures/hybrid/gain38/ 에 쓴다.

비교 방법
  "왜곡" = 같은 입력 변화에 대한 실측 출력 변화 ÷ 모델 출력 변화 (로그 기울기의 비).
  절대값(밀도 수준, 탐침 위치에 따른 h_R 의 크기)은 쓰지 않고, 입력을 바꿀 때의 변화만 본다.
  제어기가 쓰는 것이 로그 이득 d ln y / d ln u 이기 때문이다(문서 30).

Park 2017 챔버 (논문 2절, 그림 1)
  지름 26 cm, 높이 11 cm, 세라믹 창, 두 턴 평면 안테나, 13.56 MHz, Ar, 전력 20–300 W(발생기 출력, 반사 1 % 미만).
  중심 탐침과 벽 탐침은 창 아래 3 cm → 모델 단면 z = L − 3 cm = 8 cm.
  안테나: 그림 1 에 안쪽 턴 지름 9 cm 만 적혀 있다 → 턴 반지름 4.5 cm 와 6 cm (가정), 민감도로 4.5·7.5 cm.
  안테나·정합 손실: 논문에 없다 → 같은 연구실 Kim & Chung (2020) 의 측정값 R1 = 0.23 Ω (가정), 비교로 0 Ω.
  H 모드 구간 80–300 W 에서 로그-로그 기울기를 비교한다(E–H 전이는 20–50 W, 논문 그림 3·8).
"""
from __future__ import annotations

import csv
import os
import sys
from pathlib import Path

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid import export  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.control import control_jacobian  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "figures" / "hybrid" / "gain38"
REF = ROOT / "sim" / "ref_data"
P_H = (80.0, 100.0, 150.0, 200.0, 300.0)          # H 모드 비교 구간
Z_PARK = 0.08                                      # 창 아래 3 cm (바닥에서 8 cm)
R_EDGE = 0.115                                     # 논문 반경 주사의 마지막 위치 [m]


# ----------------------------------------------------------------------------- 공통
def slope(x, y) -> float:
    """로그-로그 최소제곱 기울기."""
    return float(np.polyfit(np.log(np.asarray(x, float)), np.log(np.asarray(y, float)), 1)[0])


def read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ----------------------------------------------------------------------------- Park 2017
def park_config(turns=(0.045, 0.060), R_coil=0.23) -> Config:
    cfg = Config().with_geom(R=0.13, L=0.11, r_in=turns, r_out=(0.12,), r_c=0.03, r_1=0.10, r_2=0.12,
                             R_w=0.12, z_w=Z_PARK)
    return cfg.with_op(coil_mode="single_inner", R_coil_in=R_coil, R_coil_out=0.0, k=0.0)


def park_point(cfg: Config, p: float, P: float, guess=None):
    sol = solve_point(cfg.with_op(p_mtorr=p, P_tot=P), guess=guess)
    z = np.array([Z_PARK])
    r = sol.grid.r
    n = sol.state.ne_rz(z, sol.cfg)[0]
    Te = sol.state.Te_rz(z)[0]
    n_edge = float(np.interp(R_EDGE, r, n))
    flux = n * np.sqrt(Te)                         # 평판 탐침 이온 선속 ∝ n u_B
    return sol, dict(p_mTorr=p, P_W=P, P_abs_W=round(float(sol.heating.P_abs), 3),
                     eta=round(float(sol.heating.P_abs) / P, 4), n0_cm3=float(n[0]) / 1e6,
                     n115_cm3=n_edge / 1e6, nwall_cm3=float(n[-1]) / 1e6, Te0=float(Te[0]),
                     edge_center_n=n_edge / float(n[0]),
                     wall_flux_ratio=float(n[-1] * np.sqrt(Te[-1]) / (n[0] * np.sqrt(Te[0]))),
                     converged=sol.converged), dict(r_mm=r * 1e3, flux=flux)


def run_park() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    variants = [("기준 (턴 4.5·6 cm, R1 0.23 Ω)", (0.045, 0.060), 0.23, (3.0, 10.0, 25.0)),
                ("R1 0 Ω (흡수 전력 = 발생기 전력)", (0.045, 0.060), 0.0, (3.0, 10.0, 25.0)),
                ("턴 4.5·7.5 cm", (0.045, 0.075), 0.23, (10.0,))]
    rows, prof = [], []
    for name, turns, Rc, pressures in variants:
        cfg = park_config(turns, Rc)
        for p in pressures:
            guess = None
            for P in (50.0,) + P_H:
                sol, row, pr = park_point(cfg, p, P, guess)
                guess = sol.state
                rows.append({"variant": name, **row})
                print(f"{name} · {p:g} mTorr · {P:g} W: P_abs {row['P_abs_W']:.1f} W, n0 {row['n0_cm3']:.3g}, "
                      f"가장자리/중심 {row['edge_center_n']:.3f}", flush=True)
                if P == 100.0 and name.startswith("기준") and p in (3.0, 10.0):
                    prof += [[p, P, round(float(a), 2), float(b)] for a, b in zip(pr["r_mm"], pr["flux"] / pr["flux"][0])]
    keys = list(rows[0].keys())
    export.write_csv(OUT / "park_model_sweep.csv", keys, [[r[k] for k in keys] for r in rows])
    export.write_csv(OUT / "park_model_flux_profile.csv", ["p_mTorr", "P_W", "r_mm", "flux_over_center"], prof)


def park_shape() -> list[list]:
    """그림 6(b) 반경 이온 선속(창 아래 3 cm)과 모델 n·√T_e 의 모양 (중심으로 정규화)."""
    meas = read_csv(REF / "park2017_fig6b_ion_flux.csv")
    mod = read_csv(OUT / "park_model_flux_profile.csv")
    out = []
    for p in (3.0, 10.0):
        rm = np.array([float(r["r_mm"]) for r in meas if float(r["p_mTorr"]) == p and r["P_W"] == "100"])
        vm = np.array([float(r["ion_flux_mA_cm2"]) for r in meas if float(r["p_mTorr"]) == p and r["P_W"] == "100"])
        o = np.argsort(rm); rm, vm = rm[o], vm[o] / vm[o][0]
        rr = np.array([float(r["r_mm"]) for r in mod if float(r["p_mTorr"]) == p])
        vv = np.array([float(r["flux_over_center"]) for r in mod if float(r["p_mTorr"]) == p])
        vmod = np.interp(rm, rr, vv)
        lr = np.log(vmod / vm)
        out.append([p, 100, round(float(vm[-1]), 3), round(float(vmod[-1]), 3),
                    round(float(np.sqrt(np.mean((lr - lr.mean()) ** 2)) * 100), 1)])
    export.write_csv(OUT / "park_shape.csv", ["p_mTorr", "P_W", "115 mm/중심 실측", "115 mm/중심 모델", "모양 RMS [%]"], out)
    for r in out:
        print("그림 6(b) 모양:", r)
    return out


def park_slopes() -> list[list]:
    """실측과 모델의 80–300 W 로그 기울기."""
    meas = read_csv(REF / "park2017_power_scan.csv")
    mod = read_csv(OUT / "park_model_sweep.csv")

    def mseries(fig, p):
        pts = sorted((float(r["P_W"]), float(r["value"])) for r in meas
                     if r["fig"] == fig and float(r["p_mTorr"]) == p and float(r["P_W"]) >= 79.0)
        return [a for a, _ in pts], [b for _, b in pts]

    out = []
    for p in (3.0, 10.0, 25.0):
        Pn, n = mseries("fig3b", p)
        Pg, g = mseries("fig4b", p)
        Ph, h = mseries("fig5", p)
        hi = [i for i, x in enumerate(Pn) if x >= 149.0]
        a, b = np.polyfit(Pn, n, 1)                          # n = a P + b → 문턱 전력 P0 = −b/a
        print(f"{p:g} mTorr: n_e ≈ {a:.3g}·(P − {-b / a:.1f} W) (80–300 W 직선 맞춤, 최대 잔차 "
              f"{np.max(np.abs(np.polyval([a, b], Pn) / np.asarray(n) - 1)) * 100:.1f} %)")
        out.append(["실측", p, "", round(slope(Pn, n), 3), round(slope(Pg, g), 3), round(slope(Ph, h), 3), "",
                    round(slope([Pn[i] for i in hi], [n[i] for i in hi]), 3)])
        for v in sorted({r["variant"] for r in mod}):
            sel = sorted(((float(r["P_W"]), r) for r in mod if r["variant"] == v and float(r["p_mTorr"]) == p
                          and float(r["P_W"]) >= 79.0 and r["converged"] == "True"), key=lambda x: x[0])
            if len(sel) < 3:
                continue
            P = [a for a, _ in sel]
            n0 = [float(r["n0_cm3"]) for _, r in sel]
            gw = [float(r["nwall_cm3"]) * np.sqrt(float(r["Te0"])) for _, r in sel]
            hr = [float(r["edge_center_n"]) for _, r in sel]
            pab = [float(r["P_abs_W"]) for _, r in sel]
            hi = [i for i, x in enumerate(P) if x >= 149.0]
            out.append(["모델", p, v + ("" if len(sel) == len(P_H) else f" ({sel[0][0]:g} W 이상, 아래는 방전 유지 안 됨)"),
                        round(slope(P, n0), 3), round(slope(P, gw), 3), round(slope(P, hr), 3), round(slope(P, pab), 3),
                        round(slope([P[i] for i in hi], [n0[i] for i in hi]), 3)])
    export.write_csv(OUT / "park_slopes.csv",
                     ["출처", "p_mTorr", "변형", "d ln n_e(중심)/d ln P", "d ln Γ_i(벽)/d ln P",
                      "d ln (가장자리/중심)/d ln P", "d ln P_abs/d ln P", "d ln n_e/d ln P (150–300 W)"], out)
    for r in out:
        print(r)
    return out


# ----------------------------------------------------------------------------- 우리 챔버
def run_ours() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    base = Config()
    rows = []
    for name, cfg in (("기본", base), ("열전도 ×0.3", base.with_num(kappa_scale=0.3)),
                      ("열전도 ×0.1", base.with_num(kappa_scale=0.1)), ("열전도 ×0.03", base.with_num(kappa_scale=0.03))):
        J = control_jacobian(cfg).J_norm
        rows.append([name, *np.round(J[:, :2].ravel(), 4)])
        print(name, np.round(J[:, :2], 3), flush=True)
    export.write_csv(OUT / "ours_jacobian.csv", ["변형", "J_nP", "J_nk", "J_rP", "J_rk"], rows)
    rng_rows = []
    for name, cfg in (("기본", base), ("열전도 ×0.3", base.with_num(kappa_scale=0.3)),
                      ("열전도 ×0.1", base.with_num(kappa_scale=0.1)), ("열전도 ×0.03", base.with_num(kappa_scale=0.03))):
        vals = {kk: solve_point(cfg.with_op(k=kk)).metrics for kk in (0.5, 1.0, 2.0)}
        rng_rows.append([name] + [round(float(vals[kk].rho), 4) for kk in (0.5, 1.0, 2.0)]
                        + [round(float(vals[kk].n_bar / vals[1.0].n_bar), 4) for kk in (0.5, 2.0)])
        print(rng_rows[-1], flush=True)
    export.write_csv(OUT / "ours_k_range.csv", ["변형", "ρ (k 0.5)", "ρ (k 1)", "ρ (k 2)", "n̄/n̄(k 1) (k 0.5)",
                                                "n̄/n̄(k 1) (k 2)"], rng_rows)
    # 전력 이득을 회로 몫(정합 후 흡수 효율 η)과 플라즈마 몫으로 나눈다
    eta_rows = []
    for name, cfg in (("기본 (코일 저항 0.10·0.15 Ω)", base),
                      ("코일 저항 0 (흡수 = 공급)", base.with_op(R_coil_in=0.0, R_coil_out=0.0))):
        pts = []
        for P in (300 * np.exp(-0.05), 300.0, 300 * np.exp(0.05)):
            s_ = solve_point(cfg.with_op(P_tot=P))
            pts.append((P, float(s_.heating.P_abs), float(s_.metrics.n_bar)))
        P_, Pa, nb = map(np.array, zip(*pts))
        eta_rows.append([name, round(float(Pa[1] / P_[1]), 4), round(slope(P_, Pa / P_), 4), round(slope(Pa, nb), 4),
                         round(slope(P_, nb), 4)])
        print(eta_rows[-1], flush=True)
    export.write_csv(OUT / "ours_power_split.csv",
                     ["변형", "η = P_abs/P_tot", "d ln η/d ln P_tot", "d ln n̄/d ln P_abs", "d ln n̄/d ln P_tot"], eta_rows)


# ----------------------------------------------------------------------------- Lee 2013 · Kim 2020 (k 변화)
def ring_mean(r_mm, n, r_max=150.0) -> float:
    """r ≤ r_max 의 면적 가중 평균 (고리 중심 값, 사다리꼴). Lee 측정 고리는 135 mm 까지라 그 안에서 평균한다."""
    r = np.asarray(r_mm, float); v = np.asarray(n, float)
    sel = r <= r_max
    r, v = r[sel], v[sel]
    trap = getattr(np, "trapezoid", None) or np.trapz
    return float(trap(v * r, r) / trap(r, r))


def run_ref() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    # Lee 10 mTorr: 그림 6 고리 평균(측정), 모델 프로필(같은 단면)
    meas = read_csv(REF / "lee2013_fig6_10mTorr_radial.csv")
    prof = read_csv(ROOT / "figures" / "hybrid" / "lee2013" / "profiles.csv")
    comp = read_csv(ROOT / "figures" / "hybrid" / "lee2013" / "compare.csv")
    sweep = read_csv(ROOT / "figures" / "hybrid" / "lee2013" / "sweep.csv")

    def lee_meas(C):
        rr = [(float(r["r_mm"]), float(r["n_mean_cm3"])) for r in meas if r["C_pF"] == str(C) and r["r_mm"]]
        rr.sort()
        return [a for a, _ in rr], [b for _, b in rr]

    def lee_model(C, variant, p="10"):
        rr = sorted((float(r["r_mm"]), float(r["n_cm3"])) for r in prof
                    if r["p_mTorr"] == p and r["variant"] == variant and r["C_pF"] == str(C))
        return [a for a, _ in rr], [b for _, b in rr]

    def ratio(p, variant, C):
        for r in comp:
            if r["p_mTorr"] == p and r["variant"] == variant and r["C_pF"] == str(C):
                return float(r["ratio_meas"]), float(r["ratio_model"])

    def kval(p, variant, C):
        for r in sweep:
            if r["p_mTorr"] == p and r["variant"] == variant and r["C_pF"] == str(C):
                return float(r["k"])
        return np.nan

    for variant in ("유체 κ", "기판 바닥, 유체 κ"):
        for C0, C1 in ((70, 170), (70, 230)):
            rm0, nm0 = lee_meas(C0); rm1, nm1 = lee_meas(C1)
            rmod0, nmod0 = lee_model(C0, variant); rmod1, nmod1 = lee_model(C1, variant)
            rmax = min(max(rm0), 150.0)
            dn_meas = np.log(ring_mean(rm1, nm1, rmax) / ring_mean(rm0, nm0, rmax))
            dn_mod = np.log(ring_mean(rmod1, nmod1, rmax) / ring_mean(rmod0, nmod0, rmax)) if rmod0 else np.nan
            em0, mo0 = ratio("10", variant, C0); em1, mo1 = ratio("10", variant, C1)
            ds_meas, ds_mod = np.log(em1 / em0), np.log(mo1 / mo0)
            rows.append(["Lee 2013", "10 mTorr, 250 W", variant, f"{C0}→{C1} pF",
                         round(kval("10", "유체 κ", C0), 3), round(kval("10", "유체 κ", C1), 3),
                         round(dn_meas, 3), round(dn_mod, 3), round(ds_meas, 3), round(ds_mod, 3)])
    for variant in ("유체 κ", "기판 바닥, 유체 κ"):
        for C0, C1 in ((140, 160), (160, 170), (140, 170)):
            em0, mo0 = ratio("20", variant, C0); em1, mo1 = ratio("20", variant, C1)
            rows.append(["Lee 2013", "20 mTorr, 250 W", variant, f"{C0}→{C1} pF", "", "",
                         "", "", round(np.log(em1 / em0), 3), round(np.log(mo1 / mo0), 3)])
    # Kim 50 mTorr · 1 mTorr: 비공진(k = 0) → 공진(측정 회로로 역산한 k)
    diag = read_csv(ROOT / "figures" / "hybrid" / "calibration33" / "paper_compare.csv")
    for P in ("50", "150"):
        for p in ("50", "1"):
            def g(case):
                for r in diag:
                    if r["P_W"] == P and r["p_mTorr"] == p and r["case"] == case and r["variant"] == "기존":
                        return r
            a, b = g("non-resonance"), g("resonance")
            if a is None or b is None or float(b["P_plasma_W"]) < 0.5 * float(a["P_plasma_W"]):
                rows.append(["Kim 2020", f"{p} mTorr, {P} W", "기존", "비공진→공진", 0, "", "",
                             "모델 결합 부족 (공진 흡수 전력이 비공진의 절반 미만)", "", ""])
                continue
            dn_meas = np.log(float(b["n_mean_meas"]) / float(a["n_mean_meas"]))
            dn_mod = np.log(float(b["n_mean_model"]) / float(a["n_mean_model"]))
            ds_meas = np.log(float(b["n17_n0_meas"]) / float(a["n17_n0_meas"]))
            ds_mod = np.log(float(b["n17_n0_model"]) / float(a["n17_n0_model"]))
            rows.append(["Kim 2020", f"{p} mTorr, {P} W", "기존", "비공진→공진", 0, "",
                         round(dn_meas, 3), round(dn_mod, 3), round(ds_meas, 3), round(ds_mod, 3)])
    export.write_csv(OUT / "k_swing.csv",
                     ["논문", "조건", "모델 변형", "변화", "k 전(모델)", "k 후(모델)",
                      "Δln n̄ 실측", "Δln n̄ 모델", "Δln(가장자리/중심) 실측", "Δln(가장자리/중심) 모델"], rows)
    for r in rows:
        print(r)


# ----------------------------------------------------------------------------- 제어기 선형 해석
def period_map(K: np.ndarray, Kh: np.ndarray, g_n=0.5, g_r=0.5, lam_hat=1.0) -> np.ndarray:
    """3 s 한 주기 동안 오차 e = r − y 가 받는 선형 사상 (closed_loop.simulate 와 같은 갱신 순서).

    t = 1, 2 s: P 채널만 (Δln P = g_n e_n / K̂₁₁).  t = 3 s: 같은 측정으로 P 채널 뒤 k 채널(Δu = K̂⁻¹[0, g_ρ e_ρ/λ̂]).
    플랜트는 정적이고(플라즈마 ≪ 1 s), k 지연(0.3 s)은 다음 측정 창 전에 끝난다고 본다.
    """
    BP = np.array([[1.0 / Kh[0, 0], 0.0], [0.0, 0.0]]) * g_n               # e → Δu (P 채널)
    Bk = np.linalg.solve(Kh, np.array([[0.0, 0.0], [0.0, g_r / lam_hat]]))  # e → Δu (k 채널)
    A1 = np.eye(2) - K @ BP
    A3 = np.eye(2) - K @ (BP + Bk)
    return A3 @ A1 @ A1


def step_response(K, Kh, d_rho=-0.12, alpha_n=0.95, alpha_r=0.5, periods=12, g_n=0.5, g_r=0.5):
    """ρ 목표 계단(로그 −0.12, 문서 36) 응답: 1 s 마다의 (ln n̄, ln ρ) 변화."""
    du = np.linalg.solve(Kh, np.array([0.0, alpha_r * d_rho]))
    y = K @ du
    r = np.array([0.0, d_rho])
    traj = [y.copy()]
    BP = np.array([[1.0 / Kh[0, 0], 0.0], [0.0, 0.0]]) * g_n
    Bk = np.linalg.solve(Kh, np.array([[0.0, 0.0], [0.0, g_r]]))
    u = du.copy()
    for t in range(1, 3 * periods + 1):
        e = r - K @ u
        u = u + BP @ e + (Bk @ e if t % 3 == 0 else 0)
        traj.append(K @ u)
    return np.array(traj)


def run_ctrl() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    Kh = np.array([[0.9700, -0.1745], [-0.0952, -0.5761]])     # 기준점 모델 이득 (jacobian_P300_k1_phi0.csv)
    rows = []
    # (1) 대각 왜곡: λ_P (P→n̄), λ_k (k→ρ) 격자에서 한 주기 사상의 스펙트럼 반경과 고유값 성질
    for lP in (0.8, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0):
        for lk in (0.22, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0):
            K = Kh * np.array([[lP, 1.0], [1.0, lk]])
            ev = np.linalg.eigvals(period_map(K, Kh))
            sr = float(np.max(np.abs(ev)))
            osc = bool(np.any(np.real(ev) < -1e-9) or np.any(np.abs(np.imag(ev)) > 1e-9))
            st = step_response(K, Kh)
            over = max(0.0, float(np.max(-(st[:, 1] - (-0.12))) / 0.12 * 100))
            ndev = float(np.max(np.abs(st[:, 0])) * 100)
            rows.append(["대각", lP, lk, 1.0, 1.0, round(sr, 4), osc, round(over, 1), round(ndev, 2)])
    # (2) 교차 왜곡: k→n̄ (λ_nk), P→ρ (λ_rP) 를 λ_k 와 함께
    for lnk in (0.0, 1.0, 2.5, 4.0):
        for lrP in (0.0, 1.0, 3.0, 5.0):
            for lk in (1.0, 1.94, 4.0):
                K = Kh * np.array([[1.25, lnk], [lrP, lk]])
                ev = np.linalg.eigvals(period_map(K, Kh))
                sr = float(np.max(np.abs(ev)))
                osc = bool(np.any(np.real(ev) < -1e-9) or np.any(np.abs(np.imag(ev)) > 1e-9))
                st = step_response(K, Kh)
                over = max(0.0, float(np.max(-(st[:, 1] - (-0.12))) / 0.12 * 100))
                ndev = float(np.max(np.abs(st[:, 0])) * 100)
                rows.append(["교차", 1.25, lk, lnk, lrP, round(sr, 4), osc, round(over, 1), round(ndev, 2)])
    export.write_csv(OUT / "controller_tolerance.csv",
                     ["구분", "λ_P (P→n̄)", "λ_k (k→ρ)", "λ_nk (k→n̄)", "λ_rP (P→ρ)", "한 주기 스펙트럼 반경",
                      "진동 성분", "ρ 계단 넘침 [%]", "n̄ 최대 변화 [%]"], rows)
    # 경계: λ_P = 1.25 에서 λ_k 를 늘려 발산(스펙트럼 반경 1)과 진동이 시작되는 값
    for lP in (1.0, 1.25):
        grid = np.linspace(0.1, 8.0, 791)
        srs = [np.max(np.abs(np.linalg.eigvals(period_map(Kh * np.array([[lP, 1], [1, lk]]), Kh)))) for lk in grid]
        unstable = grid[np.argmax(np.array(srs) >= 1.0)] if np.any(np.array(srs) >= 1.0) else np.nan
        print(f"λ_P {lP}: 발산 시작 λ_k ≈ {unstable:.2f}")
    print("저장:", OUT / "controller_tolerance.csv")
    for lk in (1.75, 1.94):
        st = step_response(Kh * np.array([[1, 1], [1, lk]]), Kh, alpha_r=0.66)
        print(f"검증: α_ρ 0.66, λ_k {lk}: 선형 넘침 {max(0.0, float(np.max(-(st[:, 1] + 0.12)) / 0.12 * 100)):.1f} %")
    lim = []
    band = np.log(1.02)
    for g_r in (0.5, 0.35, 0.25):
        grid = np.linspace(0.05, 12.0, 2391)
        sr = np.array([np.max(np.abs(np.linalg.eigvals(period_map(Kh * np.array([[1.25, 1], [1, lk]]), Kh, g_r=g_r))))
                       for lk in grid])
        div = float(grid[np.argmax(sr >= 1.0)]) if np.any(sr >= 1.0) else np.nan
        row = [g_r, round(1.0 / g_r, 2), round(div, 2)]
        for lk in (0.22, 1.0, 1.94):
            K = Kh * np.array([[1.25, 1], [1, lk]])
            st = step_response(K, Kh, g_r=g_r, periods=40)
            out = np.nonzero(np.abs(st[:, 1] - (-0.12)) > band)[0]
            row.append(float(out[-1] + 1) if out.size else 0.0)   # 1 s 단위
        lim.append(row)
        print(row)
    export.write_csv(OUT / "controller_g_rho.csv", ["g_ρ", "넘침 없는 λ_k 상한 (1/g_ρ)", "발산 시작 λ_k",
                                                     "정착 [s] λ_k 0.22", "정착 [s] λ_k 1", "정착 [s] λ_k 1.94"], lim)


# ----------------------------------------------------------------------------- 요약 표와 그림
def summary() -> list[list]:
    """이득 원소별 '실제 ÷ 모델' 근거 목록 (모두 위 CSV 에서 계산)."""
    sl = read_csv(OUT / "park_slopes.csv")
    ks = read_csv(OUT / "k_swing.csv")
    oj = {r["변형"]: r for r in read_csv(OUT / "ours_jacobian.csv")}

    def park(src, p, var=None, col="d ln n_e/d ln P (150–300 W)"):
        for r in sl:
            if r["출처"] == src and float(r["p_mTorr"]) == p and (var is None or r["변형"].startswith(var)):
                return float(r[col])

    rows = []
    for p in (10.0, 25.0):
        for col, tag in (("d ln n_e/d ln P (150–300 W)", "150–300 W"), ("d ln n_e(중심)/d ln P", "80–300 W")):
            m = park("실측", p, col=col)
            lo, hi = m / park("모델", p, "기준", col), m / park("모델", p, "R1 0", col)
            rows.append(["P→n̄", f"Park 2017, {p:g} mTorr, {tag}", round(lo, 2), round(hi, 2),
                         "아래: 모델 회로 효율 그대로, 위: 실제 효율이 일정하다고 볼 때"])
    J0 = float(oj["기본"]["J_rP"])
    for p in (10.0, 25.0):
        d = -(park("실측", p, col="d ln (가장자리/중심)/d ln P") - park("모델", p, "기준", "d ln (가장자리/중심)/d ln P"))
        rows.append(["P→ρ", f"Park 2017, {p:g} mTorr (우리 모델 {J0:+.3f} 에 실측−모델 차 {d:+.3f} 를 더함)",
                     round((J0 + d) / J0, 2), round((J0 + d) / J0, 2), "ρ = 중심/가장자리, 80–300 W"])
    for r in ks:
        if r["Δln n̄ 모델"] not in ("",) and not r["Δln n̄ 모델"].startswith("모델"):
            if r["Δln n̄ 실측"]:
                rr = float(r["Δln n̄ 실측"]) / float(r["Δln n̄ 모델"])
                if r["변화"] != "70→230 pF":
                    rows.append(["k→n̄", f"{r['논문']}, {r['조건']}, {r['변화']} ({r['모델 변형']})", round(rr, 2), round(rr, 2), "큰 신호(비공진→공진)"])
        if r["Δln(가장자리/중심) 실측"] and r["변화"] not in ("70→230 pF", "140→170 pF"):
            rr = float(r["Δln(가장자리/중심) 실측"]) / float(r["Δln(가장자리/중심) 모델"])
            rows.append(["k→ρ", f"{r['논문']}, {r['조건']}, {r['변화']} ({r['모델 변형']})", round(rr, 2), round(rr, 2), "큰 신호, 수동 공진 코일"])
    base = oj["기본"]
    for name in ("열전도 ×0.3", "열전도 ×0.1", "열전도 ×0.03"):
        o = oj[name]
        for el, key in (("k→n̄", "J_nk"), ("k→ρ", "J_rk"), ("P→n̄", "J_nP")):
            rows.append([el, f"우리 챔버, {name} (문서 34 의 국소화 가설)", round(float(o[key]) / float(base[key]), 2),
                         round(float(o[key]) / float(base[key]), 2), "모델 변형끼리의 비"])
    export.write_csv(OUT / "distortion_summary.csv", ["이득", "근거", "실제/모델 (아래)", "실제/모델 (위)", "비고"], rows)
    for r in rows:
        print(r)
    return rows


def moves() -> None:
    """대표 제어 동작 하나에 대한 출력 변화: 모델 값과, 근거 범위의 이득 비를 곱한 값."""
    Kh = np.array([[0.9700, -0.1745], [-0.0952, -0.5761]])
    cases = [("P_tot +10 %", 0, np.log(1.10)), ("k ×1.25", 1, np.log(1.25))]
    ranges = {(0, 0): [("10 mTorr 근거", 1.10, 1.25), ("25 mTorr 근거", 1.33, 1.53)],
              (1, 0): [("Park 25–10 mTorr", 0.85, 1.88)],
              (0, 1): [("참고 챔버·국소화 가설", 0.62, 2.35)],
              (1, 1): [("국소화 가설 (우리 챔버)", 1.45, 1.96), ("참고 챔버 직접 비교", 1.99, 8.35)]}
    rows = []
    for name, j, du in cases:
        for i, out in ((0, "n̄"), (1, "ρ")):
            m = Kh[i, j] * du
            for tag, lo, hi in ranges[(i, j)]:
                a, b = sorted([np.expm1(m * lo) * 100, np.expm1(m * hi) * 100])
                rows.append([name, out, round(float(np.expm1(m) * 100), 2), tag, lo, hi, round(float(a), 1), round(float(b), 1)])
    export.write_csv(OUT / "moves.csv", ["제어 동작", "출력", "모델 변화 [%]", "근거", "이득 비 아래", "이득 비 위",
                                         "실제 추정 변화 아래 [%]", "실제 추정 변화 위 [%]"], rows)
    for r in rows:
        print(r)


def plot() -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from hybrid.plots_point import BLUE, INK, MUTED, ORANGE
    GREEN = "#2f8f6b"
    meas = read_csv(REF / "park2017_power_scan.csv")
    mod = read_csv(OUT / "park_model_sweep.csv")
    cols = {3.0: INK, 10.0: ORANGE, 25.0: BLUE}
    mk = {3.0: "s", 10.0: "o", 25.0: "^"}

    def mser(fig, p):
        pts = sorted((float(r["P_W"]), float(r["value"])) for r in meas if r["fig"] == fig and float(r["p_mTorr"]) == p
                     and float(r["P_W"]) >= 79.0)
        return np.array(pts).T

    def modser(var, p, key):
        pts = sorted((float(r["P_W"]), float(r[key])) for r in mod if r["variant"].startswith(var)
                     and float(r["p_mTorr"]) == p and float(r["P_W"]) >= 79.0 and r["converged"] == "True")
        return np.array(pts).T

    # 그림 1: Park 2017 비교
    fig, axs = plt.subplots(1, 3, figsize=(10.5, 3.7), constrained_layout=True)
    for p in (3.0, 10.0, 25.0):
        P, n = mser("fig3b", p)
        axs[0].plot(P, n / np.interp(150, P, n), mk[p], color=cols[p], ms=5, label=f"실측 {p:g} mTorr")
        P, h = mser("fig5", p)
        axs[1].plot(P, h / np.interp(150, P, h), mk[p], color=cols[p], ms=5, label=f"실측 {p:g} mTorr")
    for var, ls, lab in (("기준", "-", "모델 10 mTorr (R1 0.23 Ω)"), ("R1 0", "--", "모델 10 mTorr (R1 0)")):
        P, n = modser(var, 10.0, "n0_cm3")
        axs[0].plot(P, n / np.interp(150, P, n), ls, color=ORANGE, lw=1.4, label=lab)
        P, h = modser(var, 10.0, "edge_center_n")
        axs[1].plot(P, h / np.interp(150, P, h), ls, color=ORANGE, lw=1.4, label=lab)
    axs[0].set(xscale="log", yscale="log", xlabel="발생기 전력 [W]", ylabel="중심 밀도 (150 W 값으로 나눔)",
               title="(a) 전력에 따른 밀도", xticks=[80, 100, 150, 200, 300], yticks=[0.4, 0.6, 1.0, 1.5, 2.0, 2.5])
    axs[0].set_yticklabels(["0.4", "0.6", "1.0", "1.5", "2.0", "2.5"])
    axs[0].yaxis.set_minor_formatter(plt.NullFormatter())
    axs[0].set_xticklabels(["80", "100", "150", "200", "300"])
    axs[0].legend(frameon=False, fontsize=7.5, loc="upper left")
    axs[1].set(xscale="log", xlabel="발생기 전력 [W]", ylabel="가장자리/중심 (150 W 값으로 나눔)",
               title="(b) 전력에 따른 분포 모양", ylim=(0.8, 1.2), xticks=[80, 100, 150, 200, 300])
    axs[1].set_xticklabels(["80", "100", "150", "200", "300"])
    fl = read_csv(REF / "park2017_fig6b_ion_flux.csv")
    mp = read_csv(OUT / "park_model_flux_profile.csv")
    for p, c in ((10.0, ORANGE), (3.0, INK)):
        rm = np.array([float(r["r_mm"]) for r in fl if float(r["p_mTorr"]) == p and r["P_W"] == "100"])
        vm = np.array([float(r["ion_flux_mA_cm2"]) for r in fl if float(r["p_mTorr"]) == p and r["P_W"] == "100"])
        o = np.argsort(rm)
        axs[2].plot(rm[o], vm[o] / vm[o][0], mk[p], color=c, ms=5, label=f"실측 {p:g} mTorr")
        rr = np.array([float(r["r_mm"]) for r in mp if float(r["p_mTorr"]) == p])
        vv = np.array([float(r["flux_over_center"]) for r in mp if float(r["p_mTorr"]) == p])
        axs[2].plot(rr, vv, "-", color=c, lw=1.4, label=f"모델 {p:g} mTorr")
    axs[2].set(xlabel="반지름 [mm]", ylabel="이온 선속 (중심 값으로 나눔)", title="(c) 100 W 반경 분포 (창 아래 3 cm)",
               xlim=(0, 130), ylim=(0, 1.1))
    axs[2].legend(frameon=False, fontsize=7.5, loc="lower left")
    fig.savefig(OUT / "park2017_compare.png", dpi=150)
    plt.close(fig)

    # 그림 2: 이득별 왜곡 범위와 k 채널 안정 경계
    rows = read_csv(OUT / "distortion_summary.csv")
    fig, axs = plt.subplots(1, 2, figsize=(10.5, 4.4), constrained_layout=True, gridspec_kw=dict(width_ratios=[1.25, 1]))
    order = ["P→n̄", "P→ρ", "k→n̄", "k→ρ"]
    names = {"P→n̄": "전력 → 평균 밀도", "P→ρ": "전력 → 밀도비", "k→n̄": "전류비 → 평균 밀도", "k→ρ": "전류비 → 밀도비"}
    ycur, yt, yl = 0.0, [], []
    colour = {"Park": ORANGE, "Lee": BLUE, "Kim": GREEN, "우리": MUTED}
    for el in order:
        sub = [r for r in rows if r["이득"] == el]
        yt.append(ycur + (len(sub) - 1) / 2 * 0.32); yl.append(names[el])
        for r in sub:
            lo, hi = float(r["실제/모델 (아래)"]), float(r["실제/모델 (위)"])
            c = next(v for k, v in colour.items() if r["근거"].startswith(k))
            axs[0].plot([lo, hi], [ycur, ycur], "-", color=c, lw=3, solid_capstyle="round")
            axs[0].plot([lo, hi], [ycur, ycur], "o", color=c, ms=3.5)
            ycur += 0.32
        ycur += 0.45
    axs[0].axvline(1.0, color=INK, lw=0.8)
    axs[0].axvline(2.0, color=MUTED, lw=0.8, ls="--")
    axs[0].set(xscale="log", xlabel="실제 이득 ÷ 모델 이득", yticks=yt, yticklabels=yl,
               title="(a) 이득별 왜곡의 근거", xlim=(0.4, 12))
    axs[0].invert_yaxis()
    axs[0].set_xticks([0.5, 1, 2, 4, 8]); axs[0].set_xticklabels(["0.5", "1", "2", "4", "8"])
    for name, c in (("Park 2017 (전력 주사)", ORANGE), ("Lee 2013 (수동 공진 코일)", BLUE),
                    ("Kim 2020 (수동 공진 코일)", GREEN), ("우리 챔버 국소화 가설", MUTED)):
        axs[0].plot([], [], "-", color=c, lw=3, label=name)
    axs[0].legend(frameon=False, fontsize=7.5, loc="lower right")
    Kh = np.array([[0.9700, -0.1745], [-0.0952, -0.5761]])
    lk = np.linspace(0.1, 10, 400)
    for g_r, ls in ((0.5, "-"), (0.35, "--"), (0.25, ":")):
        sr = [np.max(np.abs(np.linalg.eigvals(period_map(Kh * np.array([[1.2, 1], [1, x]]), Kh, g_r=g_r)))) for x in lk]
        axs[1].plot(lk, sr, ls, color=INK, lw=1.4, label=f"g_ρ = {g_r}")
    axs[1].axhline(1.0, color=ORANGE, lw=1.0)
    axs[1].axvspan(1.45, 1.96, color=MUTED, alpha=0.25, lw=0, label="국소화 가설 (우리 챔버)")
    axs[1].axvspan(2.0, 8.4, color=BLUE, alpha=0.10, lw=0, label="참고 챔버 직접 비교")
    axs[1].set(xscale="log", xlabel="전류비 → 밀도비 이득 비 λ_k", ylabel="3 s 한 주기의 오차 축소율 (스펙트럼 반경)",
               title="(b) k 채널 수렴 경계 (λ_P = 1.2)", ylim=(0, 2.0), xlim=(0.1, 10))
    axs[1].set_xticks([0.2, 0.5, 1, 2, 4, 8]); axs[1].set_xticklabels(["0.2", "0.5", "1", "2", "4", "8"])
    axs[1].text(0.12, 1.05, "1 위: 발산", color=ORANGE, fontsize=8)
    axs[1].legend(frameon=False, fontsize=7.5, loc="upper left")
    fig.savefig(OUT / "distortion_summary.png", dpi=150)
    plt.close(fig)
    print("저장:", OUT)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    if what in ("park", "all"):
        run_park(); park_slopes(); park_shape()
    if what == "slopes":
        park_slopes(); park_shape()
    if what in ("ours", "all"):
        run_ours()
    if what in ("ref", "all"):
        run_ref()
    if what in ("ctrl", "all"):
        run_ctrl()
    if what in ("plot", "all"):
        summary(); moves(); plot()
