"""진단이 재는 높이와 제어 목표 높이가 다를 때의 센서 모델 (문서 48 2판).

제어 목표는 기판면 밀도(Geometry.z_w = 0)이고, 진단은 웨이퍼 위 Z_MEAS(1 cm)에서 잰다.
반경 1D 모델에서 두 높이의 밀도 비 n(0)/n(Z_MEAS) 는 높이 방향 모드의 위상각 x 로 정해진다
(n(z) = n0 cos(k_z(z − L/2)), x tan x = u_B L / (2 D_a)). 이 비는 전력·효율로는 거의 변하지 않고
(0.02 % 이하), 전류비로는 밀도비 쪽만 조금 변하며(10 % 에 0.2 % 이하), 압력으로 크게 변한다(10 % 에 약 3.6 %).

제어기는 1 cm 측정값에 비를 곱해 기판면 값을 추정한다. 비는 시작 때 기준 압력·k = 1 에서 실제 챔버로 한 번 맞추고
(예: 기준 웨이퍼 측정), 그 뒤의 변화는 제어기 모델(κ × 0.1)의 비 표로 고친다.
  - "기판면"   : 기판면을 직접 잰다 (비 없음, 문서 48 1판의 가정)
  - "고정 비"  : 기준 압력에서 한 번 맞춘 비를 쓴다. 제어기는 자기가 낸 k 는 알지만 압력은 모른다
  - "압력계 보정": 챔버 압력계 값으로 비를 고친다 (비는 제어기 모델 κ × 0.1 에서 구한 표)
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .config import Config
from .coupled import solve_point
from .metrics import wafer_metrics

Z_MEAS = 0.01                                   # 진단 측정 높이 (웨이퍼 위) [m]
OUTS = ("n_c", "n_edge", "n_bar", "rho")        # run_zone46._zones 와 같은 순서
P_REF = 10.0                                    # 기준 압력 [mTorr]
MODES = ("기판면", "고정 비", "압력계 보정")


def log_ratio(sol, z_meas: float = Z_MEAS) -> np.ndarray:
    """한 해에서 ln(목표 높이 값 / 측정 높이 값), 출력 네 개 (OUTS 순서)."""
    mt = wafer_metrics(sol.state, sol.grid, sol.cfg)
    mm = wafer_metrics(sol.state, sol.grid, sol.cfg.with_geom(z_w=z_meas))
    return np.log([mt.n_c / mm.n_c, mt.n_edge / mm.n_edge, mt.n_bar / mm.n_bar, mt.rho / mm.rho])


def measured_zones(sol, z_meas: float = Z_MEAS) -> np.ndarray:
    """측정 높이의 (n_c, n_edge, n̄, ρ)."""
    m = wafer_metrics(sol.state, sol.grid, sol.cfg.with_geom(z_w=z_meas))
    return np.array([m.n_c, m.n_edge, m.n_bar, m.rho])


def _feat(p, k) -> np.ndarray:
    x, y = np.log(np.asarray(p, float) / P_REF), np.log(np.asarray(k, float))
    return np.stack([np.ones_like(x), x, x * x, y, x * y, y * y], axis=-1)


@dataclass
class RatioModel:
    """ln(목표/측정) ≈ 다항식(ln p, ln k). 계수 모양 (6, 4)."""
    coef: np.ndarray
    err_max: float = 0.0                        # 맞춤점 최대 오차 [ln]

    def __call__(self, p: float, k: float) -> np.ndarray:
        return _feat(p, k) @ self.coef

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, coef=self.coef, err_max=self.err_max)

    @staticmethod
    def load(path: Path) -> "RatioModel":
        d = np.load(path)
        return RatioModel(d["coef"], float(d["err_max"]))


def fit_ratio(cfg: Config, P0: float, ps=(8.0, 9.0, 10.0, 11.0, 12.0, 13.0), ks=(0.6, 0.8, 1.0, 1.25, 1.6)):
    """운전점 (P0, k) × 압력 격자에서 비를 풀어 맞춘다. 돌려주는 것: (RatioModel, 맞춤점 행 목록)."""
    pts, Y, rows = [], [], []
    guess = None
    for k in ks:
        for p in ps:
            sol = solve_point(cfg.with_op(P_tot=P0, k=k, p_mtorr=p), guess=guess)
            guess = sol.state
            lr = log_ratio(sol)
            pts.append((p, k)); Y.append(lr)
            rows.append([p, k, *np.round(np.exp(lr), 5)])
    X = _feat(*np.array(pts).T)
    Y = np.array(Y)
    coef, *_ = np.linalg.lstsq(X, Y, rcond=None)
    err = float(np.max(np.abs(X @ coef - Y)))
    return RatioModel(coef, err), rows


class Sensor:
    """simulate(sensor=...) 에 넘기는 센서. 입력은 기판면 참값 ln(n̄, ρ), 돌려주는 것은 제어기가 추정한 기판면 ln(n̄, ρ)."""

    def __init__(self, mode: str, plant_ratio: RatioModel | None = None, ctrl_ratio: RatioModel | None = None,
                 p_scale: float = 1.0, p0: float = P_REF, k0: float = 1.0):
        assert mode in MODES
        self.mode, self.plant_ratio, self.ctrl_ratio, self.p_scale, self.p0, self.k0 = mode, plant_ratio, ctrl_ratio, p_scale, p0, k0

    def assumed(self, p_used: float, k: float, n: slice = slice(2, 4)) -> np.ndarray:
        """제어기가 쓰는 ln 비: 시작 때 (p0, k0) 에서 실제 챔버로 한 번 맞춘 값 + 제어기 모델이 말하는 변화."""
        cal = self.plant_ratio(self.p0, self.k0)[n]
        return cal + self.ctrl_ratio(p_used, k)[n] - self.ctrl_ratio(self.p0, self.k0)[n]

    def __call__(self, y: np.ndarray, P: float, k: float, d: dict) -> np.ndarray:
        if self.mode == "기판면":
            return y
        p = d.get("p_mtorr", self.p0)
        p_eff = self.p0 + self.p_scale * (p - self.p0)        # 압력 효과 배율(스트레스 시험)은 비에도 같이 건다
        true = self.plant_ratio(p_eff, k)[2:]
        return y - true + self.assumed(self.p0 if self.mode == "고정 비" else p, k)
