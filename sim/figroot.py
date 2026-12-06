"""그림·데이터 저장 위치.

환경 변수 PLASMA_FIG_SUB 를 주면 결과를 figures/hybrid/<PLASMA_FIG_SUB>/ 아래에 저장한다.
기준 형상을 바꾼 재계산(문서 48, PLASMA_FIG_SUB=geom48)이 문서 25–47 의 결과를 덮어쓰지 않게 하려는 것이다.
"""
from __future__ import annotations

import os
from pathlib import Path

SUB = os.environ.get("PLASMA_FIG_SUB", "").strip()


def fig_root(repo: Path | str) -> Path:
    """쓰기용 결과 폴더 figures/hybrid[/SUB]."""
    base = Path(repo) / "figures" / "hybrid"
    return base / SUB if SUB else base


def fig_read(repo: Path | str, *parts: str) -> Path:
    """읽기용: SUB 아래에 있으면 그것을, 없으면 원래 위치(형상과 무관한 논문 비교 결과 등)를 쓴다."""
    p = fig_root(repo).joinpath(*parts)
    return p if p.exists() else (Path(repo) / "figures" / "hybrid").joinpath(*parts)
