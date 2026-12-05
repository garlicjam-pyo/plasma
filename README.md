# 중앙부·가장자리 플라즈마 밀도의 독립 제어 — 2차 발표

플라즈마 전자공학 IC-PBL 프로젝트 — **주제 3**

> **이 브랜치(`presentation/2nd`)는 2차 발표 내용이다.** 챔버 모델 수식과 제어기 설계 결론만 담았다.
> 1차 발표 자료는 [`presentation/1st`](https://github.com/garlicjam-pyo/plasma/tree/presentation/1st), 개발은 [`topic/two-zone-model`](https://github.com/garlicjam-pyo/plasma/tree/topic/two-zone-model)에 있다.

하나의 ICP 챔버에서 웨이퍼 평균 밀도 n̄를 지키면서 중앙/가장자리 밀도비 ρ = n_c / n_edge를 따로 맞춘다. 두 코일을 독립 RF 전원으로 구동하고, 챔버 수식 모델에서 구한 이득 행렬 하나로 피드포워드와 되먹임을 함께 한다. 범위는 아르곤 약 10 mTorr와 우리 챔버 수식이다.

**처음 읽을 곳: [설계 흐름과 결론](docs/flow/README.md)**

| 장 | 설계 질문 | 결정 |
| --- | --- | --- |
| [1](docs/flow/01_목표와_규격.md) | 무엇을 지키나 | 평균 밀도 n̄, 밀도비 ρ. 웨이퍼 평균 오차 n̄ ≤ 1 %, ρ ≤ 2 % |
| [2](docs/flow/02_구동부와_조작량.md) | 무엇으로 움직이나 | 두 코일 독립 RF 전원, 위상 0°, 조작량 (P_tot, k) |
| [3](docs/flow/03_챔버_모델_수식.md) | **챔버를 어떻게 모델링하나** | 전자기장 (r, z) 2D + 입자·에너지 수송 반경 1D, 국소 맥스웰리안, 자기일관 반복 |
| [4](docs/flow/04_모델_검증.md) | 모델이 맞는가 | 실측 네 편과 방향 일치, 크기는 보정층 κ_eff 0.1 |
| [5](docs/flow/05_야코비안과_피드포워드.md) | 목표를 어떻게 옮기나 | K̂⁻¹ 피드포워드 (α 0.65 / 0.5), 운전점별 K̂ 표 |
| [6](docs/flow/06_되먹임과_외란.md) | 외란을 어떻게 지우나 | 같은 K̂⁻¹의 적분 되먹임 + 외란 피드포워드 + 시작 식별 |
| [7](docs/flow/07_검증_결과와_결론.md) | **충분한가 (결론)** | 첫 웨이퍼·압력 외란 25장 로트에서 규격 밖 웨이퍼 0장 (레시피 고정은 0–22장). 진단 잡음 ≤ 1 %, 보고 0.25 s, 지연 ≤ 0.5 s까지 유지 |
| [8](docs/flow/08_결정_기록.md) | — | 날짜별 팀 결정과 근거 |

![25장 로트의 웨이퍼별 오차](figures/hybrid/lot43/lot43_main.png)

*세정 직후 25장 로트(공정 30 s, 이송 80 s). 회색은 레시피 고정, 주황은 되먹임만, 파랑은 외란 피드포워드 + 시작 식별 + 되먹임. 실선은 규격, 점선은 설계 목표.*

## 저장소 구조

```
.
├── README.md
├── docs/
│   ├── flow/        2차 발표 정리 8장 (설계 질문 순서, 3장 모델 수식, 7장 결론)
│   ├── 16, 18, 25   챔버 모델 원문 (국소 맥스웰리안, 수식 흐름, 모델과 코드 설명)
│   ├── 23, 24       코드 검토, GUI 설치·접속 안내
│   └── 30–44        제어기 설계·검증 원문 (날짜순)
├── sim/
│   ├── hybrid/      챔버 모델(전자기장 2D + 수송 1D)과 제어기·로트 시뮬레이션
│   ├── app/         독립 제어 GUI
│   ├── ref_data/    논문 그림에서 추출한 실측값
│   └── run_*.py     문서별 재현 스크립트
├── figures/hybrid/  문서별 그림과 CSV
└── presentations/template/  수업 발표 양식 (4:3)
```

## 다시 계산하기

```bash
python -m pip install -r requirements.txt
python sim/run_hybrid.py all          # 모델 검산, 기준 운전점, 이득 행렬 (3장)
python sim/run_lot43.py prep          # 운전점별 K̂ 표와 로트용 대리 모델
python sim/run_lot43.py sweep         # 25장 로트, 시나리오 40개 (7장)
python sim/run_lot43.py pressure      # 압력 외란 로트
python sim/run_lot43.py plot 30
python sim/run_robust44.py all       # 진단 잡음·주기·지연 강건성 (7장, 약 12분)
python sim/app/server.py              # GUI
```

문서별 재현 명령은 각 문서 끝의 "재현" 절에 있다.
