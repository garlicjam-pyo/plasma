"""Lee, Lee, Kim, Chung (2013) 그림 6·7 의 측정값을 PDF 안의 그림 이미지에서 읽어 CSV 로 만든다.

    python sim/digitize_lee2013.py 논문.pdf     # sim/ref_data/lee2013_*.csv 를 다시 만든다

H.-J. Lee, H.-C. Lee, Y.-C. Kim and C.-W. Chung, Plasma Sources Sci. Technol. 22, 032002 (2013),
doi:10.1088/0963-0252/22/3/032002. 논문 PDF 는 저작권 때문에 저장소에 넣지 않는다. 결과 CSV 만 넣는다.

두 그림 모두 PDF 안에 무손실(Flate) 래스터 이미지로 들어 있다(그림 6: 953×982, 그림 7: 670×564 화소).

그림 7 (20 mTorr, 140·160·170 pF, 지름 방향 단면, 세로축 로그)
  - 축: 아래 축의 눈금 7개(−150 … 150 mm)와 왼쪽 축의 로그 눈금(1e10–5e11)으로 맞춘다.
    화소 → 값: x = (px − 391.0) / 1.5747 mm,  n = 1e10 · 10^((467 − py) / 261) cm⁻³ (눈금 15개에서 오차 1 화소 이하)
  - 표식: 각 표식 가운데의 작은 점(자료점)을 계열 색으로 찾는다. 선이 표식을 가려 점이 안 보이는 표식은
    확대 화면에서 읽은 표식 중심을 쓰고, 삼각형은 점이 보이는 삼각형에서 잰 차이(중심보다 2.5 화소 아래)를 더한다.
    1 화소 = 밀도 0.9 %, 반경 0.6 mm.
  - 160 pF 는 ±68 mm 에 표식이 없다(그림 그대로).

그림 6 (10 mTorr, 70·170·230 pF, 2D 등고선)
  - 축: 패널마다 아래 축 눈금(25 mm 간격, 0.95 화소/mm)과 왼쪽 축 눈금(25 mm 간격, 0.84 화소/mm)으로 맞춘다.
  - 색 → 값: 등고선 채움 색 17가지를 0.5e10 간격 구간에 대응시킨다. 지도 채움 색은 색 막대와 거의 같지만
    파란 쪽 두 색이 다르다((0,174,236), (0,112,186)). 이 둘은 색 순서(이웃 관계)로 2.5–3.0, 2.0–2.5 e10 에 놓았다.
    맨 위 두 구간(8.5–9.0, 9.0 이상)은 같은 빨강이라, 다른 색과 맞닿지 않고 빨강 안에 갇힌 덩어리를 9.0 이상으로 본다.
  - 화소마다 구간 가운데 값을 주고, 등고선과 경계 화소는 가장 가까운 분류 화소의 값을 쓴다.
  - 축대칭 모델과 비교하려고 중심(0, 0) 둘레의 고리(폭 10 mm)마다 평균과 10–90 백분위를 낸다. 양자화 오차 ±0.25e10.
    지도 안에 절반 이상 들어오는 고리(0–140 mm)만 쓴다. 지도 안 화소의 64–78 % 가 채움 색과 정확히 맞고,
    나머지(등고선·경계)는 가장 가까운 분류 화소의 값을 받는다.
  - 20 mTorr 지도(d–f)는 쓰지 않는다. 지도 채움 색(17가지)이 그 색 막대(22가지)와 맞지 않아 값을 정할 수 없다.
    20 mTorr 는 그림 7 을 쓴다.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypdfium2 as pdfium
import pypdfium2.raw as pr
from scipy import ndimage as ndi

REF = Path(__file__).resolve().parent / "ref_data"
OUT7 = REF / "lee2013_fig7_20mTorr.csv"
OUT6 = REF / "lee2013_fig6_10mTorr_radial.csv"

# ---------------------------------------------------------------- 그림 7
FIG7_X = (391.0, 1.5747)          # px = x0 + s · mm
FIG7_Y = (467.0, 261.0)           # 1e10 의 화소, 한 decade 의 화소
FIG7_COLOR = {"170": lambda r, g, b: (r + g + b < 330) & (abs(r - g) < 40) & (abs(g - b) < 40),
              "160": lambda r, g, b: (r > 150) & (g < 120) & (b < 120),
              "140": lambda r, g, b: (b > 110) & (r < 110) & (b - r > 40)}
# 확대 화면에서 읽은 표식 중심 (x, y) [화소]. 가운데 점이 보이면 그 점으로 바꾼다.
FIG7_MARKS = {
    "170": [(165, 221.5), (202, 220), (284, 315), (320, 364), (390, 402), (461, 346), (497, 294), (579, 199), (615, 198.5)],
    "160": [(165, 264), (202, 212), (319, 182.5), (390, 184), (461, 154), (578, 217), (615, 281)],
    "140": [(166, 352.5), (202, 275), (284, 168.5), (321, 152.5), (391.5, 140), (461.5, 129), (497, 145), (579.5, 275), (616, 361)],
}
TRIANGLE_DY = 2.5                 # 삼각형: 표식 중심에서 자료점까지 [화소]


def _images(pdf_path: str) -> dict:
    doc = pdfium.PdfDocument(pdf_path)
    out = {}
    for page_no, name in ((4, "fig6"), (5, "fig7")):
        for obj in doc[page_no].get_objects():
            if obj.type == pr.FPDF_PAGEOBJ_IMAGE:
                out[name] = np.asarray(obj.get_bitmap(render=False).to_pil().convert("RGB")).astype(int)
    return out


def _center_dot(img, mask, x0, y0, w=5):
    """표식 가운데의 작은 점(1–3 화소, 둘레가 흰색)을 찾는다. 없으면 None."""
    xs, ys = int(round(x0)), int(round(y0))
    lab, n = ndi.label(mask[ys - w:ys + w + 1, xs - w:xs + w + 1])
    best = None
    for i in range(1, n + 1):
        pts = np.argwhere(lab == i)
        if len(pts) <= 3 and np.ptp(pts[:, 0]) <= 1 and np.ptp(pts[:, 1]) <= 1:
            cy, cx = pts.mean(0)
            Y, X = ys - w + cy, xs - w + cx
            ring = img[int(round(Y)) - 2:int(round(Y)) + 3, int(round(X)) - 2:int(round(X)) + 3].sum(2)
            if (ring > 600).sum() >= 20:
                d = np.hypot(X - x0, Y - y0)
                if best is None or d < best[2]:
                    best = (X, Y, d)
    return best


def fig7(img) -> pd.DataFrame:
    r, g, b = img[..., 0], img[..., 1], img[..., 2]
    rows = []
    for cap, marks in FIG7_MARKS.items():
        mask = FIG7_COLOR[cap](r, g, b)
        for x0, y0 in marks:
            dot = _center_dot(img, mask, x0, y0)
            if dot:
                x, y, how = dot[0], dot[1], "centre dot"
            else:
                x, y, how = x0, y0 + (TRIANGLE_DY if cap == "140" else 0.0), "marker outline"
            rows.append(dict(p_mTorr=20, C_pF=int(cap), x_mm=(x - FIG7_X[0]) / FIG7_X[1],
                             n_cm3=1e10 * 10 ** ((FIG7_Y[0] - y) / FIG7_Y[1]), px=x, py=y, located_by=how))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- 그림 6
FIG6_FRAMES = {"a": (42, 62, 313, 303), "b": (42, 386, 314, 627), "c": (42, 720, 315, 960)}   # x0, y0, x1, y1 [화소]
FIG6_ZERO = {"a": (177.82, 182.7), "b": (178.14, 507.0), "c": (178.00, 839.0)}                 # (x, y) = (0, 0) mm 의 화소
FIG6_SCALE = {"a": 0.9520, "b": 0.9505, "c": 0.9544}                                         # x 화소/mm
FIG6_SY = 21.0 / 25.0                                                                       # y 화소/mm
FIG6_CAP = {"a": 70, "b": 170, "c": 230}
MAP10 = [((236, 42, 45), 8.5, 9.5), ((239, 100, 46), 8.0, 8.5), ((242, 147, 46), 7.5, 8.0), ((247, 193, 33), 7.0, 7.5),
         ((248, 235, 40), 6.5, 7.0), ((182, 211, 54), 6.0, 6.5), ((87, 186, 72), 5.5, 6.0), ((0, 170, 77), 5.0, 5.5),
         ((0, 172, 79), 4.5, 5.0), ((0, 169, 112), 4.0, 4.5), ((0, 176, 185), 3.5, 4.0), ((0, 183, 240), 3.0, 3.5),
         ((0, 174, 236), 2.5, 3.0), ((0, 112, 186), 2.0, 2.5), ((27, 97, 175), 1.5, 2.0), ((51, 59, 151), 1.0, 1.5),
         ((35, 31, 32), 0.5, 1.0)]
R_BINS = np.arange(0.0, 150.0, 10.0)


def fig6_map(img, name):
    """패널 하나를 (x_mm, y_mm, n [1e10 cm⁻³]) 화소 지도로 바꾼다."""
    x0, y0, x1, y1 = FIG6_FRAMES[name]
    sub = img[y0 + 2:y1 - 1, x0 + 2:x1 - 1]
    cols = np.array([c for c, _, _ in MAP10])
    d = np.abs(sub[:, :, None, :] - cols[None, None, :, :]).max(-1)
    gi = np.where(d.min(-1) <= 1, d.argmin(-1), -1)
    lo = np.full(gi.shape, np.nan)
    hi = np.full(gi.shape, np.nan)
    for i, (_, a, b) in enumerate(MAP10):
        m = gi == i
        if i == 0 and m.any():
            lab, n = ndi.label(m)
            for c in range(1, n + 1):
                cm = lab == c
                ring = ndi.binary_dilation(cm, iterations=4) & ~cm
                nb = set(gi[ring][gi[ring] >= 0].tolist()) - {0}
                lo[cm], hi[cm] = (9.0, 9.5) if not nb else (8.5, 9.0)
        else:
            lo[m], hi[m] = a, b
    inside = ndi.binary_fill_holes(ndi.binary_closing(sub.min(2) < 235, iterations=2))
    known = np.isfinite(lo)
    _, ind = ndi.distance_transform_edt(~known, return_indices=True)
    fill = inside & ~known
    lo[fill], hi[fill] = lo[ind[0][fill], ind[1][fill]], hi[ind[0][fill], ind[1][fill]]
    val = np.where(inside, 0.5 * (lo + hi), np.nan)
    yy, xx = np.mgrid[y0 + 2:y1 - 1, x0 + 2:x1 - 1]
    xm = (xx - FIG6_ZERO[name][0]) / FIG6_SCALE[name]
    ym = (FIG6_ZERO[name][1] - yy) / FIG6_SY
    return xm, ym, val, float(known[inside].mean())


def fig6(img) -> pd.DataFrame:
    rows = []
    for name in FIG6_FRAMES:
        xm, ym, val, exact = fig6_map(img, name)
        rr = np.hypot(xm, ym)
        for a in R_BINS:
            sel = (rr >= a) & (rr < a + 10.0)
            v = val[sel]
            cover = np.isfinite(v).mean() if v.size else 0.0
            v = v[np.isfinite(v)]
            if v.size < 20 or cover < 0.5:      # 140–150 mm 고리는 지도 바깥이 대부분이라 뺀다
                continue
            rows.append(dict(p_mTorr=10, C_pF=FIG6_CAP[name], r_mm=a + 5.0, n_mean_cm3=1e10 * v.mean(),
                             n_p10_cm3=1e10 * np.percentile(v, 10), n_p90_cm3=1e10 * np.percentile(v, 90),
                             ring_coverage=cover, pixels=int(v.size), exact_colour_fraction=exact))
        # 가로 단면 y = 0 (±3 mm): 그림 7 과 같은 방식의 지름 단면
        sel = np.abs(ym) < 3.0
        for a in np.arange(-140.0, 141.0, 10.0):
            s = sel & (np.abs(xm - a) < 5.0) & np.isfinite(val)
            if s.sum() >= 5:
                rows.append(dict(p_mTorr=10, C_pF=FIG6_CAP[name], x_mm=a, n_cut_y0_cm3=1e10 * val[s].mean()))
    return pd.DataFrame(rows)


def main(pdf_path: str) -> None:
    img = _images(pdf_path)
    d7 = fig7(img["fig7"])
    d6 = fig6(img["fig6"])
    REF.mkdir(exist_ok=True)
    d7.to_csv(OUT7, index=False, float_format="%.5g")
    d6.to_csv(OUT6, index=False, float_format="%.5g")
    print(f"그림 7: {len(d7)} 점 → {OUT7.name}  (가운데 점으로 찾은 표식 {int((d7.located_by == 'centre dot').sum())}개)")
    print(f"그림 6: 고리 {int(d6.r_mm.notna().sum())}개, 단면 {int(d6.x_mm.notna().sum())}점 → {OUT6.name}")


if __name__ == "__main__":
    main(sys.argv[1])
