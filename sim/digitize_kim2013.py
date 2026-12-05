"""Kim 등(2013) 그림 10(b)의 측정값을 래스터 그림에서 읽는다 (docs/40).

참고: J.-Y. Kim, S.-J. Oh, Y.-C. Kim, I.-J. Choi, C.-W. Chung, Meas. Sci. Technol. 24, 095102 (2013),
      doi:10.1088/0957-0233/24/9/095102, "Wireless wafer-type probe system for measurement of
      two-dimensional plasma parameters and spatial uniformity"

    python sim/digitize_kim2013.py <논문 PDF 경로>      # sim/ref_data/kim2013_fig10b_line.csv 를 쓴다

논문 PDF 는 저작권 때문에 저장소에 넣지 않는다. 그림 10 은 PDF 안에 JPEG 한 장(1034 × 1695 px)으로 들어 있다.
  그림 10(b): 안쪽:바깥 코일 전류비 1:1, 1:19, 총 전력 300·500 W 에서 x 축 단면의 정규화 이온 밀도.
  탐침은 웨이퍼형(지름 300 mm, 25개: 중심 + 8개씩 세 고리)이라 x = 0, ±42.5, ±85, ±127.5 mm 에 일곱 점이 있다.
  계열: 검정 채운 사각형 500 W 1:1, 빨강 빈 사각형 500 W 1:19, 파랑 채운 원 300 W 1:1, 자홍 빈 원 300 W 1:19.

축 맞춤: 틀 밖으로 나온 눈금 막대의 위치(픽셀)를 이 스크립트가 찾는다. 긴 눈금이 주 눈금이다.
  x: −150, −100, …, 150 mm.  y: 1.2, 1.0, …, 0.2 (위에서 아래).
표식: 색 마스크 → 구멍 메우기(빈 표식 안쪽을 채움) → 9 × 9 열기(굵기 3 px 이하의 선과 글자를 지움) → 연결 성분의 무게중심.
범례 상자 안의 표식은 버린다.
"""
from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from pypdf import PdfReader
from scipy import ndimage as ndi

OUT = Path(__file__).resolve().parent / "ref_data" / "kim2013_fig10b_line.csv"
PAGE = 7                                   # 0부터 (논문 7쪽, PDF 8쪽)
FRAME = dict(left=199.5, right=936.0, top=1040.5, bottom=1588.5)     # 틀 선(픽셀), main()이 다시 확인한다
LEGEND = (720, 1045, 765, 1175)            # 범례 표식 칸 (x0, y0, x1, y1)
SERIES = {                                 # 이름 → (전력 W, 안쪽:바깥 전류비 바깥/안쪽, 색 판정)
    "500W 1:1": (500, 1.0, lambda R, G, B: (R < 90) & (G < 90) & (B < 90)),
    "500W 1:19": (500, 19.0, lambda R, G, B: (R > 170) & (G < 110) & (B < 110)),
    "300W 1:1": (300, 1.0, lambda R, G, B: (B > 170) & (R < 110) & (G < 140)),
    "300W 1:19": (300, 19.0, lambda R, G, B: (R > 170) & (B > 170) & (G < 140)),
}


def image(pdf: str) -> np.ndarray:
    im = PdfReader(pdf).pages[PAGE].images[0]
    return np.asarray(Image.open(io.BytesIO(im.data)).convert("RGB")).astype(int)


def _runs(mask1d):
    idx = np.nonzero(mask1d)[0]
    if idx.size == 0:
        return []
    return [(g[0], g[-1]) for g in np.split(idx, np.nonzero(np.diff(idx) > 1)[0] + 1)]


def ticks(im: np.ndarray) -> tuple[list, list]:
    """틀 밖 눈금 막대: [(중심 픽셀, 길이)]. 긴 것이 주 눈금."""
    dark = im.sum(axis=2) < 250
    f = FRAME
    b = int(f["bottom"]) + 2
    band = dark[b:b + 12, int(f["left"]) - 4:int(f["right"]) + 5].sum(axis=0)
    xt = [((a + c) / 2 + int(f["left"]) - 4, int(band[a:c + 1].max())) for a, c in _runs(band >= 3)]
    l = int(f["left"]) - 1
    band = dark[int(f["top"]) - 5:int(f["bottom"]) + 6, l - 12:l].sum(axis=1)
    yt = [((a + c) / 2 + int(f["top"]) - 5, int(band[a:c + 1].max())) for a, c in _runs(band >= 3)]
    return xt, yt


def calibration(im: np.ndarray):
    xt, yt = ticks(im)
    xmaj = [p for p, n in xt if n >= 8]
    ymaj = [p for p, n in yt if n >= 8]
    assert len(xmaj) == 7, xmaj          # −150 … 150
    assert len(ymaj) == 6, ymaj          # 1.2 … 0.2
    xv = np.arange(-150, 151, 50)
    yv = np.array([1.2, 1.0, 0.8, 0.6, 0.4, 0.2])
    ax, bx = np.polyfit(xmaj, xv, 1)
    ay, by = np.polyfit(ymaj, yv, 1)
    rx = float(np.max(np.abs(np.polyval([ax, bx], xmaj) - xv)))
    ry = float(np.max(np.abs(np.polyval([ay, by], ymaj) - yv)))
    return (lambda u: ax * u + bx), (lambda v: ay * v + by), dict(x_major_px=xmaj, y_major_px=ymaj, x_fit_resid_mm=rx, y_fit_resid=ry)


def markers(im: np.ndarray, test) -> list[tuple[float, float, int]]:
    R, G, B = im[..., 0], im[..., 1], im[..., 2]
    m = test(R, G, B)
    f = FRAME
    inside = np.zeros_like(m)
    inside[int(f["top"]) + 3:int(f["bottom"]) - 2, int(f["left"]) + 3:int(f["right"]) - 2] = True
    x0, y0, x1, y1 = LEGEND
    inside[y0:y1, x0:x1] = False
    m &= inside
    m = ndi.binary_fill_holes(ndi.binary_closing(m, np.ones((3, 3))))
    m = ndi.binary_opening(m, np.ones((9, 9)))
    lab, n = ndi.label(m)
    out = []
    for i in range(1, n + 1):
        yy, xx = np.nonzero(lab == i)
        if 60 <= yy.size <= 600:
            out.append((float(xx.mean()), float(yy.mean()), int(yy.size)))
    return sorted(out)


def main(pdf: str) -> None:
    im = image(pdf)
    fx, fy, cal = calibration(im)
    print("축 맞춤:", cal)
    rows = []
    for name, (P, k, test) in SERIES.items():
        pts = markers(im, test)
        # 표식(약 15 × 15 px, 200 px 이상)이고 탐침 위치(42.5 mm 간격)에서 3 mm 안인 것만. 굵은 글자 조각을 버린다.
        keep = [(xp, yp, npx) for xp, yp, npx in pts
                if npx >= 180 and abs(fx(xp) - np.round(fx(xp) / 42.5) * 42.5) <= 3.0]
        print(name, len(pts), "개 중", len(keep), "개")
        assert len(keep) == 7, keep
        for xp, yp, npx in keep:
            x, y = fx(xp), fy(yp)
            rows.append(dict(series=name, P_W=P, k_out_over_in=k, x_mm=round(x, 1), x_nominal_mm=float(np.round(x / 42.5) * 42.5),
                             n_norm=round(y, 4), marker_px=npx))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("저장:", OUT)


if __name__ == "__main__":
    main(sys.argv[1])
