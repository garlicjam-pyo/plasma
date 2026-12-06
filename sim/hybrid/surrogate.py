"""정적 플라즈마 사상의 다항식 대리 모델 (docs/43, 로트 시뮬레이션용).

플라즈마는 µs 단위로 정착하므로 플랜트는 정적 사상 (ln n̄, ln ρ) = f(ln P_tot, ln k, T_wall, x_imp, p)이다(φ 고정).
로트 하나(25장 × 공정 30–180 s, 0.25 s 간격)는 해를 3000–18000번 풀어야 해서 직접 풀면 수십 분이 걸린다.
그래서 운전에 쓰이는 범위에서 하이브리드 모델 해를 라틴 초입방 표본으로 풀고, 다섯 변수의 다항식(총차수 DEG)을
최소제곱으로 맞춘다. 맞추지 않은 표본으로 오차를 따로 재서 보고하고, 대표 로트 하나는 직접 풀이로 다시 돌려 대조한다.

범위 (제어기가 실제로 움직이는 폭보다 넓게)
    ln(P/250 W) ±0.25, ln k ±0.35, T_wall 295–335 K, x_imp 0–2.5 %, p 7–13 mTorr
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass
from pathlib import Path

import numpy as np

CENTER = np.array([np.log(250.0), 0.0, 315.0, 0.0125, 10.0])   # 기준 250 W (문서 25–47 은 300)
HALF = np.array([0.25, 0.35, 20.0, 0.0125, 3.0])
NAMES = ("ln P", "ln k", "T_wall", "x_imp", "p")
DEG = 4


def _exponents(deg: int, nvar: int = 5) -> list:
    return [e for e in itertools.product(range(deg + 1), repeat=nvar) if sum(e) <= deg]


_EXPS: dict = {}


def _exps(deg: int) -> list:
    if deg not in _EXPS:
        _EXPS[deg] = _exponents(deg)
    return _EXPS[deg]


_EXP_CACHE: dict = {}


def _features(X: np.ndarray, exps: list) -> np.ndarray:
    """단항식 값. 변수별 거듭제곱 표를 한 번 만들고 지수 표로 골라 곱한다 (점 하나에 수 µs)."""
    E = _EXP_CACHE.get(len(exps))
    if E is None:
        E = _EXP_CACHE[len(exps)] = np.array(exps, dtype=int)
    Z = (np.atleast_2d(X) - CENTER) / HALF                      # (n, 5)
    deg = int(E.max())
    pw = Z[:, None, :] ** np.arange(deg + 1)[None, :, None]      # (n, deg+1, 5)
    return np.prod(pw[:, E, np.arange(5)], axis=2)               # (n, n_terms)


@dataclass
class Surrogate:
    coef: np.ndarray        # (n_terms, 2)
    deg: int
    err_fit: np.ndarray     # 맞춘 표본의 최대 |오차| (ln n̄, ln ρ)
    err_val: np.ndarray     # 맞추지 않은 표본의 최대 |오차|
    rms_val: np.ndarray
    p_scale: float = 1.0    # 압력 효과 배율 (docs/42: 모델 압력 지수 0.4, 문헌 약 1 → 2.5배 민감도)

    def lny(self, P, k, T_wall=330.0, x_imp=0.0, p_mtorr=10.0) -> np.ndarray:
        p_eff = 10.0 + self.p_scale * (p_mtorr - 10.0)
        X = np.array([[np.log(P), np.log(k), T_wall, x_imp, p_eff]])
        return (_features(X, _exps(self.deg)) @ self.coef)[0]

    def __call__(self, P, k, phi=0.0, **dist):
        T_wall = dist.get("T_wall", 330.0)
        if T_wall is None:
            T_wall = 330.0
        y = self.lny(P, k, T_wall, dist.get("x_imp", 0.0), dist.get("p_mtorr", 10.0))
        return float(np.exp(y[0])), float(np.exp(y[1]))

    def with_p_scale(self, s: float) -> "Surrogate":
        return Surrogate(self.coef, self.deg, self.err_fit, self.err_val, self.rms_val, s)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.savez(path, coef=self.coef, deg=self.deg, err_fit=self.err_fit, err_val=self.err_val, rms_val=self.rms_val)


def load(path: Path) -> Surrogate:
    d = np.load(path)
    return Surrogate(d["coef"], int(d["deg"]), d["err_fit"], d["err_val"], d["rms_val"])


def _lhs(n: int, rng) -> np.ndarray:
    u = (np.argsort(rng.random((n, 5)), axis=0) + rng.random((n, 5))) / n
    return CENTER + HALF * (2 * u - 1)


def _solve(cfg, X: np.ndarray) -> np.ndarray:
    from .coupled import solve_point
    Y, guess = [], None
    order = np.argsort(X[:, 0] + 0.5 * X[:, 1])           # 가까운 점끼리 이어 풀어 수렴을 빠르게
    out = np.zeros((len(X), 2))
    for idx in order:
        lp, lk, Tw, x, p = X[idx]
        s = solve_point(cfg.with_op(P_tot=float(np.exp(lp)), k=float(np.exp(lk)), T_wall=float(Tw), x_imp=float(x),
                                    p_mtorr=float(p)), guess=guess)
        guess = s.state
        out[idx] = np.log([s.metrics.n_bar, s.metrics.rho])
    return out


def build(cfg, n_fit: int = 320, n_val: int = 80, deg: int = DEG, seed: int = 7) -> tuple[Surrogate, dict]:
    """cfg(플랜트 설정: kappa_scale 등)의 해를 표본으로 풀어 다항식을 맞춘다. 표본도 돌려준다(재현용)."""
    rng = np.random.default_rng(seed)
    Xf, Xv = _lhs(n_fit, rng), _lhs(n_val, rng)
    Yf, Yv = _solve(cfg, Xf), _solve(cfg, Xv)
    exps = _exponents(deg)
    A = _features(Xf, exps)
    coef, *_ = np.linalg.lstsq(A, Yf, rcond=None)
    ef = np.max(np.abs(A @ coef - Yf), axis=0)
    rv = _features(Xv, exps) @ coef - Yv
    sur = Surrogate(coef, deg, ef, np.max(np.abs(rv), axis=0), np.sqrt(np.mean(rv ** 2, axis=0)))
    return sur, dict(Xf=Xf, Yf=Yf, Xv=Xv, Yv=Yv)
