# figures

그림과 스크립트 산출 CSV. 그림을 만드는 코드는 `sim/`에 둔다.

| 파일 | 내용 |
| --- | --- |
| `drive_architecture_B.png` | 선택 구조 B의 구동부 구성도 (두 코일 독립 전원, 위상 고정). 1차 발표 때 `sim/presentation1_figures.py arch`로 만든 그림 |

## 하이브리드 자기일관 모델 (`hybrid/`)

전자기장 2D + 수송 반경 1D 모델의 결과. 모두 `python sim/run_hybrid.py <부명령>` 으로 다시 만든다 (설명: `sim/hybrid/README.md`).

| 파일 | 내용 | 부명령 |
|---|---|---|
| `hybrid/check.csv` | 자체 검산 8항목 (포인팅, 상반성, 수지, T_e 균일 극한의 해석해) | `check` |
| `hybrid/point_dual_P300_k1_phi0.png`, `_summary.json`, `_radial.csv`, `_field_rz.csv`, `_convergence.csv` | 기준 운전점의 장·가열·밀도 지도, 웨이퍼 지표, 수렴 이력과 그 데이터 | `point` |
| `hybrid/jacobian_P300_k1_phi0.png`, `.csv`, `_dual.json`, `_single.json` | J_ctrl (이중 코일 2×3, 단일 코일 2×1), 특이값, 형상 감도 | `jacobian` |
| `hybrid/iso_mean_scan.png`, `.csv` | n̄_w 를 고정하고 k 를 훑었을 때의 ρ, 필요한 P_tot, 분포 모양 (φ = 0, 90, 180°) | `iso` |
| `hybrid/response_map.png`, `.csv` | P_tot 고정, (k, φ) 평면의 ρ 지도와 n̄_w 등고선 | `map` |
| `hybrid/timing.png`, `.csv` | 격자별 계산 시간, 예산 대비 마진, 격자 오차 | `timing` |
| `hybrid/gui_control.png`, `hybrid/gui_manual.png` | 독립 제어 GUI 화면 (목표로 맞추기, 직접 조정) | `python sim/app/server.py` 실행 화면 |
| `hybrid/loop_margin.png`, `.csv` | 기준점 J 를 제어기에 넣었을 때 시나리오별 이득 불일치 λ, 위상 여유, 설정 시간 | `margin` |
| `hybrid/validate2d.png`, `.csv` | 반경 1D 수송과 (r, z) 2D 수송의 비교: 밀도 비 지도, 2D T_e, z 분포, 웨이퍼 분포, J_ctrl, 운전점별 차 | `validate2d` |
| `hybrid/point_dual_P300_k1_phi0_2d.png` 와 같은 이름의 데이터 | 2D 수송으로 푼 기준 운전점 | `point --transport 2d` |

## 2차 설계·검증 (문서별 폴더)

| 폴더 | 문서 | 내용 |
| --- | --- | --- |
| `hybrid/review31/` | 31 | 짝짓기, 도달 범위, 도즈 오차 |
| `hybrid/kim2020/`, `calibration33/`, `lee2013/`, `kim2013/` | 32–34, 40 | 실측 비교와 보정 |
| `hybrid/closed_loop36/`, `disturbance35/`, `first_wafer37/` | 35–37 | 외란과 폐루프 |
| `hybrid/gain38/`, `ident39/`, `prior41/`, `arch42/` | 38–42 | 이득 왜곡, 시작 식별, 제어기 모델, 아키텍처 점검 |
| `hybrid/lot43/` | 43 | K̂ 표, 25장 로트, 압력 외란 |
| `hybrid/robust44/` | 44 | 진단 잡음·주기·지연 통과 지도(시드 20개), 계단 응답, 대기 규칙 비교 |
| `hybrid/zone46/` | 46, 47 | 한 영역 유지: 도달 범위, 폐루프 시계열(전력 동기화 유무), 목표를 옮기는 순간의 유지 대상 |
| `hybrid/check47/` | 47 | 발표 전 정정: 계산 간격 민감도, 로트 판정 수렴, 잡음별 첫 웨이퍼 실패율(시드 1만 개) |
| `hybrid/review45/` | 45 | 팀 구성 통과 지도(시드 200개), 단일 루프 비교, 이온 선속 잔차, 교차 이득 오차 |
