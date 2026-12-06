# sim — 챔버 모델과 제어기 시뮬레이션

2차 발표 브랜치의 코드다.

## 구성

| 위치 | 내용 | 문서 |
| --- | --- | --- |
| `hybrid/` | 하이브리드 챔버 모델(전자기장 2D + 수송 반경 1D), 제어기(`closed_loop.py`), K̂ 표(`ktable.py`), 로트 시나리오(`lot.py`), 대리 모델(`surrogate.py`) | [`hybrid/README.md`](hybrid/README.md), [3장](../docs/flow/03_챔버_모델_수식.md) |
| `app/` | 독립 제어 GUI (목표 → 입력 찾기, 직접 조정) | [`docs/24`](../docs/24_GUI_설치_접속_안내.md) |
| `ref_data/` | 논문 그림에서 추출한 실측값 (Kim 2013, Kim & Chung 2020, Lee 2013, Park 2017) | 32, 34, 38, 40 |
| `digitize_*.py` | 위 실측값 추출 | 같음 |
| `kiz_sensitivity.py`, `theory_note_check.py` | 국소 맥스웰리안 이온화 감도 (문서 16의 수치) | 16 |

## 재현 스크립트

| 명령 | 내용 | 문서 |
| --- | --- | --- |
| `python sim/run_hybrid.py all` | 검산, 기준 운전점, J_ctrl, 등평균 스캔, 지도, 계산 시간 | 25, 3장 |
| `python sim/run_closed_loop.py`, `run_closed_loop36.py` | 폐루프 기본 설계 | 30, 36 |
| `python sim/run_review31.py` | 짝짓기(RGA), 도달 범위, 도즈 오차 | 31 |
| `python sim/run_kim2020.py`, `run_calibration33.py`, `run_lee2013.py`, `run_kim2013.py` | 실측 비교와 보정 | 32–34, 40 |
| `python sim/run_disturbance35.py`, `run_first_wafer37.py` | 외란 감도, 첫 웨이퍼 시나리오 | 35, 37 |
| `python sim/run_gain38.py`, `run_ident39.py`, `run_prior41.py` | 이득 왜곡, 시작 식별, 제어기 모델 | 38, 39, 41 |
| `python sim/run_arch42.py` | 외란 아래 이득, 레시피 고정 첫 웨이퍼 | 42 |
| `python sim/run_lot43.py prep / step / bigstep / sweep / pressure / validate / plot` | K̂ 표, 회귀, 25장 로트, 압력 외란, 직접 풀이 대조, 그림 | 43 |
| `python sim/run_robust44.py sweep / ffonly / step / fixed / plot` | 선형 플랜트로 진단 잡음·주기·지연 강건성, 대기 규칙 비교 (`plots_robust44.py`) | 44 |
| `python sim/run_review45.py flux / scale / siso / cross / seeds / map200 / plot` | 논리 검토: 이온 선속 잔차, 외란 크기 문턱, 단일 루프 비교, 교차 이득 오차, 시드 200개 통과 지도 | 45 |
| `python sim/run_zone46.py reach / loop / plot` | 한 영역을 유지하며 다른 영역 바꾸기: 정상상태 범위, 폐루프(플랜트 세 개 × 전력 동기화 유무) | 46, 47 |
| `PLASMA_FIG_SUB=geom48 python sim/run_<이름>.py …`, `python sim/geom48_tasks.py all` | 기준 챔버를 Lee 2013(R 28.25, L 9.5 cm, Lee 코일, 250 W, 기판면 목표)으로 바꾼 재계산. `run_sensor48.py`는 웨이퍼 위 1 cm 진단(`hybrid/sensor.py`). 결과는 `figures/hybrid/geom48/`(`figroot.py`) | 48 |
| `python sim/run_check47.py dt / hold / conv / seeds / tail / tailbox / tailsync / step12 / mapfix` | 발표 전 정정: 계산 간격 민감도, 전력 동기화, 로트 판정 수렴, 잡음별 첫 웨이퍼 실패율(시드 1만 개), 지도 재집계 | 47 |

## 규칙

- 매개변수는 파일 상단에 모으고 단위를 주석으로 적는다.
- 결과는 `figures/hybrid/<문서>/`에 저장한다. 환경 변수 `PLASMA_FIG_SUB`를 주면 `figures/hybrid/<값>/<문서>/`에 저장한다(`figroot.py`).
- 문서에 옮긴 수치는 어느 스크립트·부명령에서 나왔는지 함께 적는다.
