"""Kim & Chung (2020) 그림 3·8 의 측정점을 PDF 의 벡터 그림에서 그대로 읽어 CSV 로 만든다.

    python sim/digitize_kim2020.py 논문.pdf            # sim/ref_data/kim_chung_2020_fig3_fig8.csv 를 다시 만든다

논문 PDF 는 저작권 때문에 저장소에 넣지 않는다. 결과 CSV 만 넣는다.
방법: 각 패널의 테두리와 눈금(작은 사각형)의 좌표로 축을 맞추고, 표식(검은 사각형 = 비공진, 빨간 원 = 공진)의
중심을 축 값으로 바꾼다. 범례 표식은 반경이 정수 cm 위치가 아니어서 걸러진다.
x 축 눈금 0, 2, …, 18 cm. n_e 축은 로그 10⁸–10¹¹ cm⁻³, T_eff 축은 1–5 V.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pdfplumber

OUT = Path(__file__).resolve().parent / "ref_data" / "kim_chung_2020_fig3_fig8.csv"
# 쪽 번호(0부터)와 패널 테두리 (x0, x1, top, bottom) [pt]
PANELS = {
    ("3", 3): {"3a_ne": (147.3, 303.8, 350.5, 465.6), "3a_Te": (343.1, 499.5, 350.5, 465.6),
               "3b_ne": (147.3, 303.8, 537.4, 652.5), "3b_Te": (343.1, 499.5, 537.4, 652.5)},
    ("8", 7): {"8a_ne": (139.8, 302.5, 331.3, 451.0), "8a_Te": (345.7, 508.3, 331.3, 451.0),
               "8b_ne": (139.8, 302.5, 531.5, 651.2), "8b_Te": (345.7, 508.3, 531.5, 651.2)},
}


def _col(o, key):
    c = o.get(key)
    return tuple(round(x, 2) for x in c) if isinstance(c, (list, tuple)) else c


def _objects(page):
    out = []
    for kind in ("rects", "curves"):
        for o in getattr(page, kind):
            out.append(dict(kind=kind, fill=_col(o, "non_stroking_color"), x0=o["x0"], x1=o["x1"],
                            top=o["top"], bottom=o["bottom"], w=o["width"], h=o["height"]))
    return out


def _panel(objs, x0, x1, top, bot):
    cx = lambda o: 0.5 * (o["x0"] + o["x1"])
    cy = lambda o: 0.5 * (o["top"] + o["bottom"])
    xt = sorted({round(cx(o), 2) for o in objs if o["kind"] == "rects" and o["w"] < 1.2 and 1.5 < o["h"] < 5
                 and x0 - 1 < cx(o) < x1 + 1 and (abs(o["bottom"] - bot) < 4.5 or abs(o["top"] - bot) < 1.5)})
    yt = sorted({round(cy(o), 2) for o in objs if o["kind"] == "rects" and o["h"] < 1.2 and 1.5 < o["w"] < 5
                 and top - 1 < cy(o) < bot + 1 and (abs(o["x0"] - x0) < 1.5 or abs(o["x1"] - x0) < 1.5)})
    marks = [o for o in objs if 2.5 < o["w"] < 4.0 and 2.5 < o["h"] < 4.0 and x0 < cx(o) < x1 and top < cy(o) < bot]
    return np.array(xt), np.array(yt), [(o["fill"], cx(o), cy(o)) for o in marks]


def digitize(pdf_path: str) -> pd.DataFrame:
    rows = []
    with pdfplumber.open(pdf_path) as pdf:
        for (fig, page_no), panels in PANELS.items():
            objs = _objects(pdf.pages[page_no])
            for name, frame in panels.items():
                xt, yt, marks = _panel(objs, *frame)
                assert len(xt) == 10, (name, xt)
                is_n = name.endswith("ne")
                assert len(yt) == (4 if is_n else 5), (name, yt)
                x_of = lambda px: np.interp(px, xt, np.arange(0, 20, 2))
                y_of = (lambda py: 10 ** np.interp(py, yt, [11, 10, 9, 8])) if is_n else (lambda py: np.interp(py, yt, [5, 4, 3, 2, 1]))
                for color, case in (((0.0, 0.0, 0.0), "non-resonance"), ((1.0, 0.0, 0.0), "resonance")):
                    pts = {}
                    for fill, px, py in marks:
                        if fill != color:
                            continue
                        r = float(x_of(px))
                        if abs(r - round(r)) > 0.15:        # 범례 표식
                            continue
                        pts.setdefault(int(round(r)), []).append(py)
                    for r in sorted(pts):
                        rows.append(dict(fig=fig, P_W=50 if fig == "3" else 150, p_mTorr=50 if "a_" in name else 1,
                                         quantity="n_e_cm3" if is_n else "T_eff_V", case=case, r_cm=r,
                                         value=float(y_of(np.median(pts[r])))))
    return pd.DataFrame(rows)


if __name__ == "__main__":
    df = digitize(sys.argv[1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(OUT, index=False)
    print(f"{len(df)} 점 → {OUT}")
