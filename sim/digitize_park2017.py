"""Park 등(2017) 그림의 측정값을 PDF 벡터 그림에서 직접 읽는다 (docs/38).

참고: I.-S. Park, H.-J. Kang, K.-H. Kim, C.-W. Chung, Phys. Plasmas 24, 123506 (2017),
      doi:10.1063/1.5001961, "Experimental investigation of edge-to-center density ratio in
      E-H mode transition of an inductively coupled plasma"

    python sim/digitize_park2017.py <논문 PDF 경로>     # sim/ref_data/park2017_*.csv 를 쓴다

논문 PDF 는 저작권 때문에 저장소에 넣지 않는다. 그림이 벡터로 들어 있어서 표식의 중심 좌표를
그대로 읽을 수 있다(래스터 추출 오차 없음). 축은 눈금 막대의 위치로 맞춘다.
  그림 3(b) 중심 전자 밀도 n_e [cm^-3]       (창 아래 3 cm, 챔버 중심, EEPF 적분)
  그림 4(b) 벽 이온 선속 Γ_i [cm^-2 s^-1]     (평판 탐침, 챔버 가장자리)
  그림 5    가장자리/중심 h_R = Γ_i / (n_e u_B)
  그림 6(b) 반경 이온 선속 [mA/cm^2]         (3·10 mTorr, 20·100 W)
압력별 색: 검정 3, 빨강 10, 파랑 25, 자홍 50, 초록 100 mTorr (그림 3–5).
전력은 표식 위치에서 읽은 값을 그대로 쓴다(20–50 W 구간은 5 W 간격이 아니다). 범례 상자 안의 표식과
틀 모서리의 점선 조각(19 W 아래)은 버린다.
"""
from __future__ import annotations

import csv
import sys
from pathlib import Path

import numpy as np
import pdfplumber

OUT = Path(__file__).resolve().parent / "ref_data"
COLOURS = {(0.0, 0.0, 0.0): 3, (1.0, 0.0, 0.0): 10, (0.0, 0.0, 1.0): 25, (1.0, 0.0, 1.0): 50,
           (0.0, 0.50196, 0.0): 100}

# (쪽 번호(0부터), 틀 x0, y0, x1, y1 [pt], x 축: (눈금 pt, 값) 두 점, y 축: (눈금 pt, 값) 두 점, y 로그 여부)
# 눈금 위치는 PDF 의 눈금 막대 중심에서 읽었다(본 스크립트의 tick_report 로 다시 확인할 수 있다).
FIGS = {
    "fig3b": dict(page=3, box=(256.98, 244.46, 402.69, 352.31), xcal=((273.44, 50), (390.92, 300)),
                  ycal=((244.46, 12.0), (325.33, 9.0)), ylog=True, exclude=(338.0, 300.0, 402.0, 350.0)),
    "fig4b": dict(page=3, box=(261.05, 636.53, 402.69, 741.37), xcal=((277.04, 50), (391.26, 300)),
                  ycal=((636.53, 17.0), (715.15, 14.0)), ylog=True, exclude=(338.0, 690.0, 402.0, 740.0)),
    "fig5": dict(page=4, box=(103.73, 65.24, 267.4, 185.57), xcal=((123.16, 50), (261.87, 300)),
                 ycal=((65.24, 1.0), (185.57, 0.0)), ylog=False,
                 exclude=[(138.0, 69.0, 202.5, 116.2), (204.0, 66.0, 267.0, 117.0), (128.0, 117.0, 139.0, 126.0)]),  # 확대 그림, 범례, 화살표
}


def lin(cal):
    (a, va), (b, vb) = cal
    return lambda u: va + (u - a) * (vb - va) / (b - a)


def markers(page, box, colour, exclude=None):
    """틀 안에서 한 색으로 채운 작은 도형(2–5 pt)의 중심. 겹친 도형(채움+외곽)은 하나로 묶는다."""
    x0, y0, x1, y1 = box
    pts = []
    for o in page.curves + page.rects:
        if o.get("non_stroking_color") != colour:
            continue
        w, h = o["x1"] - o["x0"], o["bottom"] - o["top"]
        if not (2.0 <= w <= 5.0 and 2.0 <= h <= 5.0):
            continue
        cx, cy = (o["x0"] + o["x1"]) / 2, (o["top"] + o["bottom"]) / 2
        if not (x0 - 2 <= cx <= x1 + 2 and y0 - 2 <= cy <= y1 + 2):
            continue
        boxes = [exclude] if exclude and not isinstance(exclude[0], tuple) else (exclude or [])
        if any(b[0] <= cx <= b[2] and b[1] <= cy <= b[3] for b in boxes):
            continue
        pts.append((cx, cy))
    merged = []
    for cx, cy in sorted(pts):
        for m in merged:
            if abs(m[0] - cx) < 1.0 and abs(m[1] - cy) < 1.0:
                break
        else:
            merged.append((cx, cy))
    return merged


def read_power_fig(pdf, name, spec):
    page = pdf.pages[spec["page"]]
    fx, fy = lin(spec["xcal"]), lin(spec["ycal"])
    rows = []
    for colour, p_mt in COLOURS.items():
        for cx, cy in markers(page, spec["box"], colour, spec.get("exclude")):
            P = fx(cx)
            if not 19.0 <= P <= 301.0:
                continue
            v = fy(cy)
            rows.append([name, p_mt, round(P, 1), 10 ** v if spec["ylog"] else v])
    rows.sort(key=lambda r: (r[1], r[2]))
    return rows


def read_fig6b(pdf):
    """그림 6(b): y 축이 0.6–3.0(위)과 0–0.06(아래)으로 끊겨 있다. x 는 0–120 mm."""
    page = pdf.pages[4]
    fx = lin(((274.57, 0.0), (391.08, 120.0)))
    f_up = lin(((639.85, 3.0), (685.43, 0.6)))
    f_lo = lin(((697.96, 0.06), (733.22, 0.01)))
    series = {(1.0, 0.0, 1.0): (10, 100), (0.0, 0.0, 1.0): (3, 100), (1.0, 0.0, 0.0): (10, 20), (0.0, 0.0, 0.0): (3, 20)}
    grid = np.array([0, 15, 25, 35, 45, 55, 65, 75, 85, 95, 105, 115], float)   # 측정 위치 [mm]
    rows = []
    for colour, (p_mt, P) in series.items():
        for cx, cy in markers(page, (264.88, 639.85, 400.77, 740.27), colour):
            r = fx(cx)
            upper = cy < 689.0
            if upper != (P == 100):               # 100 W 는 위 축, 20 W 는 아래 축. 반대쪽은 범례
                continue
            if np.min(np.abs(grid - r)) > 1.0:
                continue
            v = f_up(cy) if upper else f_lo(cy)
            if upper and v > 2.0:                 # 범례(오른쪽 위)
                continue
            rows.append(["fig6b", p_mt, P, round(r, 1), v])
    rows.sort(key=lambda r: (r[1], r[2], r[3]))
    return rows


def main(pdf_path: str) -> None:
    pdf = pdfplumber.open(pdf_path)
    rows = []
    for name, spec in FIGS.items():
        rows += read_power_fig(pdf, name, spec)
    with open(OUT / "park2017_power_scan.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fig", "p_mTorr", "P_W", "value"])
        for r in rows:
            w.writerow(r[:3] + [f"{r[3]:.5g}"])
    prof = read_fig6b(pdf)
    with open(OUT / "park2017_fig6b_ion_flux.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["fig", "p_mTorr", "P_W", "r_mm", "ion_flux_mA_cm2"])
        for r in prof:
            w.writerow(r[:4] + [f"{r[4]:.4g}"])
    for name in FIGS:
        sub = [r for r in rows if r[0] == name]
        print(name, {p: sum(1 for r in sub if r[1] == p) for p in COLOURS.values()})
    print("fig6b", len(prof), "점")


if __name__ == "__main__":
    main(sys.argv[1])
