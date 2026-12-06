"""재검토 문서(docs/31)의 모델 수치를 다시 만든다.

    python sim/run_review31.py            # 결과는 figures/hybrid/review31/ 에 JSON 으로 저장

계산
  1. 구조 비교 (docs/31 3.3절): 세 가지 입출력 구조의 이득 행렬, RGA, 조건수
        ① (P_tot, k) → (n̄, ρ)      ② (P_tot, k) → (n_c, n_edge)      ③ (I_in, I_out) → (n_c, n_edge)
     압력 5·10·20 mTorr × k 0.5·1·2, φ = 0, P_tot = 기본값(문서 48부터 250 W, 그 전 300 W). 미분은 로그 중심 차분 (h = 0.03)
  2. 평균 밀도를 유지하고 k 를 훑을 때 ρ, 웨이퍼 면 불균일도, 코일별 포트 전력 (3.6절, 5.3절, 5.6절)
        10 mTorr (φ = 0°, 180°), 5·20 mTorr (φ = 0°, 180°)
  3. 문서 30 권장 설계의 ρ 계단 응답을 도즈 오차로 평가 (5.4절)
  4. 램프 외란의 정상 추종 오차 어림 (5.5절)
"""
from __future__ import annotations

from dataclasses import replace

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hybrid.closed_loop import DOC30, LoopSettings, simulate  # noqa: E402
from hybrid.config import Config  # noqa: E402
from hybrid.control import iso_mean_scan  # noqa: E402
from hybrid.coupled import solve_point  # noqa: E402
from hybrid.em_field import port_drive  # noqa: E402

from figroot import fig_root  # noqa: E402
OUT = fig_root(Path(__file__).resolve().parent.parent) / "review31"
H = 0.03                                                    # 로그 중심 차분 스텝


def rga(G: np.ndarray) -> np.ndarray:
    """상대 이득 배열 (Bristol 1966): G ∘ (G⁻¹)ᵀ."""
    return G * np.linalg.inv(G).T


def _outs(sol) -> np.ndarray:
    m = sol.metrics
    return np.log([m.n_bar, m.rho, m.n_c, m.n_edge, sol.heating.I0])


def jacobian(cfg: Config):
    """d ln(n̄, ρ, n_c, n_edge, I0) / d ln(P_tot, k). 반환: 기준 해, 5×2 행렬."""
    base = solve_point(cfg)
    J = np.zeros((5, 2))
    for j, key in enumerate(("P_tot", "k")):
        v = getattr(cfg.op, key)
        plus = solve_point(cfg.with_op(**{key: v * np.exp(H)}), guess=base.state)
        minus = solve_point(cfg.with_op(**{key: v * np.exp(-H)}), guess=base.state)
        J[:, j] = (_outs(plus) - _outs(minus)) / (2 * H)
    return base, J


def structures(cfg0: Config) -> list[dict]:
    rows = []
    for p in (5.0, 10.0, 20.0):
        for k in (0.5, 1.0, 2.0):
            base, J = jacobian(cfg0.with_op(p_mtorr=p, k=k))
            G1, G2 = J[0:2], J[2:4]                         # ① (n̄, ρ), ② (n_c, n_edge) — 입력 (P_tot, k)
            a, b = J[4]                                     # d ln I0 / d ln(P_tot, k)
            M = np.array([[a, b], [a, b + 1.0]])            # d ln(I_in, I_out)/d ln(P_tot, k): I_in = I0, I_out = k·I0
            G3 = G2 @ np.linalg.inv(M)                      # ③ 입력 (I_in, I_out)
            row = dict(p_mtorr=p, k=k, rho=float(base.metrics.rho), converged=bool(base.converged),
                       dlnnbar_per_dlnrho_k_only=float(J[0, 1] / J[1, 1]))
            for name, G in (("s1", G1), ("s2", G2), ("s3", G3)):
                row[name] = dict(G=np.round(G, 4).tolist(), rga11=float(rga(G)[0, 0]), cond=float(np.linalg.cond(G)))
            rows.append(row)
            print(f"p={p:4.0f} k={k:3.1f} ρ={row['rho']:.3f}  "
                  + "  ".join(f"{n}: λ11={row[n]['rga11']:5.2f} cond={row[n]['cond']:5.1f}" for n in ("s1", "s2", "s3"))
                  + f"  dln n̄/dln ρ (k 만) = {row['dlnnbar_per_dlnrho_k_only']:.3f}")
    return rows


def profile_stats(sol, r_max: float | None = None):
    """웨이퍼 면 밀도의 (r, n/평균, 범위 불균일도 %, 면적 가중 1σ %)."""
    g = sol.grid
    nw = sol.state.wafer_profile(sol.cfg)
    r_max = sol.cfg.geom.R_w if r_max is None else r_max
    sel = g.r_face[1:] <= r_max + 1e-9
    rc = 0.5 * (g.r_face[:-1] + g.r_face[1:])[sel]
    w = (g.r_face[1:] ** 2 - g.r_face[:-1] ** 2)[sel]
    n = nw[sel]
    mean = np.sum(n * w) / np.sum(w)
    sigma = np.sqrt(np.sum(w * (n - mean) ** 2) / np.sum(w)) / mean
    return rc, n / mean, 100 * (n.max() - n.min()) / (2 * mean), 100 * sigma


def shape_scan(cfg0: Config, target: float) -> list[dict]:
    cases = [(10.0, 0.0, [0.4, 0.6, 0.8, 1.0, 1.3, 1.6, 2.0, 2.5]),
             (10.0, np.pi, [0.5, 0.7, 0.9, 1.0, 1.1, 1.2, 1.3, 1.45]),
             (5.0, 0.0, [0.5, 1.0, 2.0, 3.0, 4.0]), (5.0, np.pi, [0.6, 0.8, 1.0, 1.2, 1.4]),
             (20.0, 0.0, [0.5, 1.0, 2.0, 3.0, 4.0]), (20.0, np.pi, [0.6, 0.8, 1.0, 1.2, 1.4])]
    rows = []
    for p, phi, ks in cases:
        scan = iso_mean_scan(cfg0.with_op(p_mtorr=p, phi=phi), np.array(ks), phi, target=target)
        for k, sol in zip(ks, scan["solutions"]):
            r, nn, rng, sig = profile_stats(sol)
            pd = port_drive(sol.unit, sol.heating, sol.cfg)
            rows.append(dict(p_mtorr=p, phi_deg=float(np.degrees(phi)), k=k, P_tot=float(sol.cfg.op.P_tot),
                             rho=float(sol.metrics.rho), range_pct=float(rng), sigma_pct=float(sig),
                             P_in=float(pd["P_in"]), P_out=float(pd["P_out"]), converged=bool(sol.converged),
                             center=float(nn[0]), peak=float(nn.max()), r_peak_cm=float(100 * r[np.argmax(nn)]),
                             edge=float(nn[-1])))
            print(f"p={p:4.0f} φ={np.degrees(phi):3.0f} k={k:4.2f} P={sol.cfg.op.P_tot:6.1f} ρ={sol.metrics.rho:5.3f} "
                  f"range={rng:5.1f} 1σ={sig:5.1f} P_in={pd['P_in']:6.1f} P_out={pd['P_out']:6.1f}")
    return rows


def dose(cfg0: Config, step: float = -0.12) -> list[dict]:
    """문서 30 권장 설계에 ρ 목표 계단을 넣고 도즈 오차 D = (1/T)∫|ln ρ/ρ*| dt 를 구한다."""
    rec = replace(DOC30, noise=0.0)   # 문서 30 설계값
    cases = {"gain_x1.00": cfg0, "gain_x1.45": cfg0.with_num(kappa_scale=0.3), "gain_x0.56": cfg0.with_num(kappa_scale=3.0)}
    rows = []
    for name, plant in cases.items():
        target = simulate(plant, plant, [], 0.0, rec).rho[0] * np.exp(step)
        a = simulate(plant, cfg0, [(5.0, target)], 70.0, rec).arrays()
        t = a["t"]; dt = t[1] - t[0]
        e_rho = np.abs(np.log(a["rho"] / target)); e_n = np.abs(np.log(a["n_bar"] / a["n_bar"][0]))
        row = dict(case=name, tau_eq_s=float(np.sum(e_rho[t >= 5.0]) * dt / abs(step)))
        for T in (10.0, 20.0, 60.0):
            sel = (t >= 5.0) & (t < 5.0 + T)
            row[f"D_rho_{int(T)}s_pct"] = float(100 * np.sum(e_rho[sel]) * dt / T)
            row[f"D_nbar_{int(T)}s_pct"] = float(100 * np.sum(e_n[sel]) * dt / T)
        rows.append(row)
        print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in row.items()})
    return rows


def ramp_error() -> dict:
    """적분 제어(주기 T, 한 주기에 오차의 g 배를 고침)의 정상 램프 오차 = 램프율·T/g."""
    rate = np.log(1.5) / 300.0                              # +50 % 가 300 s 에 걸쳐 변한다고 둠
    out = dict(rate_pct_per_s=float(100 * rate), nbar_pct=float(100 * rate * 1.0 / 0.5), rho_pct=float(100 * rate * 3.0 / 0.66))
    print(out)
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cfg0 = Config()
    target = solve_point(cfg0).metrics.n_bar
    results = dict(structures=structures(cfg0), shape_scan=shape_scan(cfg0, target), dose=dose(cfg0), ramp=ramp_error())
    for name, data in results.items():
        (OUT / f"{name}.json").write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    print("저장:", OUT)


if __name__ == "__main__":
    main()
