"""운전점별 K̂ 표 (docs/43, 검증 계획 1단계).

실행 중 제어기가 가진 플라즈마 지식을 이 표 하나로 만든다. 표의 칸마다 제어기 모델(closed_loop.controller_model,
전자 열전도 κ × 0.1 보정층)로 정상상태 출력 (n̄, ρ)와 무차원 이득 K̂ = ∂(ln n̄, ln ρ)/∂(ln P_tot, ln k)를 구해 둔다.
실행 중에는 (ln P, ln k)에서 쌍선형 보간으로 읽기만 한다. 모델을 풀지 않는다.

    표의 축 : P_tot (W)와 전류비 k, 로그 간격. 압력·위상은 레시피가 정한다(기본 10 mTorr, φ = 0)
    칸 하나 : n̄, ρ, K̂ 네 원소 (중심 차분, control_jacobian)
    읽기    : K(P, k), y(P, k) = (n̄, ρ), 그리고 목표 (n̄*, ρ*)를 내는 (P, k)를 찾는 inverse (운전점 피드포워드)

외란 아래 이득 변화가 9 % 이하라서(docs/42 2.2절) 표의 칸은 운전점만으로 나눈다. 벽 상태·압력 축은 두지 않는다.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np

P_GRID = (125.0, 177.0, 250.0, 354.0, 500.0)   # 기준 250 W 둘레 √2 간격 (문서 25–47 은 150–600 W, 300 W 중심)
K_GRID = (0.4, 0.5, 0.63, 0.8, 1.0, 1.26, 1.6, 2.0, 2.5)
HEAD = ["P_tot [W]", "k", "n̄ [m⁻³]", "ρ", "K_nP", "K_nk", "K_ρP", "K_ρk"]


@dataclass
class KTable:
    lnP: np.ndarray          # (nP,)
    lnk: np.ndarray          # (nk,)
    lny: np.ndarray          # (nP, nk, 2)   ln n̄, ln ρ
    K4: np.ndarray           # (nP, nk, 2, 2)

    # ---- 보간
    def _w(self, P: float, k: float):
        x, y = np.log(P), np.log(k)
        i = int(np.clip(np.searchsorted(self.lnP, x) - 1, 0, len(self.lnP) - 2))
        j = int(np.clip(np.searchsorted(self.lnk, y) - 1, 0, len(self.lnk) - 2))
        tx = (x - self.lnP[i]) / (self.lnP[i + 1] - self.lnP[i])
        ty = (y - self.lnk[j]) / (self.lnk[j + 1] - self.lnk[j])
        tx, ty = float(np.clip(tx, 0.0, 1.0)), float(np.clip(ty, 0.0, 1.0))     # 표 밖은 가장자리 값
        return i, j, tx, ty

    def _interp(self, A: np.ndarray, P: float, k: float) -> np.ndarray:
        i, j, tx, ty = self._w(P, k)
        return ((1 - tx) * (1 - ty) * A[i, j] + tx * (1 - ty) * A[i + 1, j]
                + (1 - tx) * ty * A[i, j + 1] + tx * ty * A[i + 1, j + 1])

    def K(self, P: float, k: float) -> np.ndarray:
        return self._interp(self.K4, P, k).copy()

    def y(self, P: float, k: float) -> np.ndarray:
        return np.exp(self._interp(self.lny, P, k))

    def inverse(self, n_target: float, rho_target: float, guess=(250.0, 1.0), iters: int = 20) -> tuple:
        """표에서 (n̄*, ρ*)를 내는 (P, k). 뉴턴 반복, 이득은 표의 K̂."""
        u = np.log(np.asarray(guess, float))
        r = np.log([n_target, rho_target])
        for _ in range(iters):
            P, k = np.exp(u)
            e = r - np.log(self.y(P, k))
            if np.max(np.abs(e)) < 1e-7:
                break
            u = u + np.linalg.solve(self.K(P, k), e)
        return float(np.exp(u[0])), float(np.exp(u[1]))

    # ---- 저장
    def rows(self) -> list:
        out = []
        for i, lp in enumerate(self.lnP):
            for j, lk in enumerate(self.lnk):
                n, rho = np.exp(self.lny[i, j])
                out.append([round(float(np.exp(lp)), 3), round(float(np.exp(lk)), 4), f"{n:.6e}", round(float(rho), 6),
                            *(round(float(v), 6) for v in self.K4[i, j].ravel())])
        return out

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(HEAD)
            w.writerows(self.rows())


def load(path: Path) -> KTable:
    with open(path, encoding="utf-8") as f:
        rd = csv.reader(f)
        next(rd)
        rows = [[float(x) for x in r] for r in rd]
    Ps = sorted({r[0] for r in rows}); ks = sorted({r[1] for r in rows})
    lny = np.zeros((len(Ps), len(ks), 2)); K4 = np.zeros((len(Ps), len(ks), 2, 2))
    for r in rows:
        i, j = Ps.index(r[0]), ks.index(r[1])
        lny[i, j] = np.log(r[2:4]); K4[i, j] = np.array(r[4:8]).reshape(2, 2)
    return KTable(np.log(Ps), np.log(ks), lny, K4)


def build(model_cfg, P_grid=P_GRID, k_grid=K_GRID, verbose: bool = False) -> KTable:
    """제어기 모델로 표를 만든다. 칸마다 control_jacobian (해 다섯 번)."""
    from .control import control_jacobian
    from .coupled import solve_point
    lny = np.zeros((len(P_grid), len(k_grid), 2)); K4 = np.zeros((len(P_grid), len(k_grid), 2, 2))
    guess = None
    for i, P in enumerate(P_grid):
        for j, k in enumerate(k_grid):
            cfg = model_cfg.with_op(P_tot=P, k=k)
            base = solve_point(cfg, guess=guess)
            guess = base.state
            J = control_jacobian(cfg, base=base)
            lny[i, j] = np.log([base.metrics.n_bar, base.metrics.rho])
            K4[i, j] = J.J_norm[:, :2]
            if verbose:
                print(f"P {P:6.1f} W, k {k:4.2f}: n̄ {base.metrics.n_bar:.3e}, ρ {base.metrics.rho:.4f}, K̂ {np.round(K4[i, j].ravel(), 4)}",
                      flush=True)
    return KTable(np.log(P_grid), np.log(k_grid), lny, K4)
