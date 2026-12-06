"""문서 48: 기준 챔버를 Lee 2013 형상(R 28.25 cm, 창–기판 높이 L 9.5 cm)으로 바꾼 뒤의 재계산.

기존 스크립트를 그대로 부르되, 결과는 figures/hybrid/geom48/ 아래(원래와 같은 하위 폴더)에 저장한다.
문서 25–47 의 그림·표(21 × 6 cm 형상)는 원래 폴더에 그대로 남는다. 형상 기본값은 sim/hybrid/config.py 에 있다.

    python sim/run_geom48.py hybrid all          # = PLASMA_FIG_SUB=geom48 python sim/run_hybrid.py all
    python sim/run_geom48.py review31            # run_<이름>.py 와 그 부명령
    PLASMA_FIG_SUB=geom48 python sim/geom48_tasks.py all   # 기존 스크립트에 없는 계산 (κ별 이득과 옮긴 λ, 압력 감도)
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__); sys.exit(0)
    os.environ["PLASMA_FIG_SUB"] = "geom48"
    name = sys.argv[1]
    script = HERE / f"run_{name}.py"
    sys.argv = [str(script), *sys.argv[2:]]
    sys.path.insert(0, str(HERE))
    runpy.run_path(str(script), run_name="__main__")
