"""하이브리드 ICP 모델의 설정값 모음.

모든 치수·운전 조건·수치 옵션을 이 파일의 dataclass 에 모은다.
다른 모듈은 여기서 만든 객체만 받아 쓰므로, 형상이나 조건을 바꿀 때는
이 파일의 기본값을 고치거나 `dataclasses.replace(cfg, ...)` 로 복사본을 만든다.
COMSOL 모델과 비교할 때도 이 파일의 값과 COMSOL 매개변수를 1:1 로 맞추면 된다.

단위는 모두 SI (m, s, kg, A, V, W, Pa). 전자온도 T_e 만 볼트(수치상 eV)로 쓴다.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Optional, Tuple

import numpy as np

# ------------------------------------------------------------------ 물리 상수
E_CHARGE = 1.602176634e-19      # 기본 전하 e [C]
M_ELECTRON = 9.1093837e-31      # 전자 질량 m_e [kg]
M_ARGON = 39.948 * 1.66053907e-27   # Ar 이온 질량 M [kg]
K_BOLTZ = 1.380649e-23          # 볼츠만 상수 k_B [J/K]
MU0 = 4e-7 * np.pi              # 진공 투자율 μ0 [H/m]


@dataclass(frozen=True)
class Geometry:
    """챔버와 코일 형상 (축대칭, 반단면 r–z).

    z = 0 이 웨이퍼(바닥), z = L 이 유전체 창의 아랫면이다.
    기본값의 챔버는 Lee 등(2013, Plasma Sources Sci. Technol. 22, 032002)의 실측 챔버다
    (팀 결정 2026-12-06, docs/48). 반지름은 안지름 56.5 cm 의 절반인 28.25 cm, 높이는 챔버 길이 19 cm 가 아니라
    창에서 측정 기판(웨이퍼 면)까지의 약 9.5 cm 다. 문서 34 5.2절에서 Lee 측정 분포가 이 높이에서 맞았다.
    그 전(문서 25–47)의 기준 형상은 Zhao 등(2026)의 R 21 cm, L 6 cm 였다.
    코일과 창도 Lee 장비를 따른다: 반지름 7 cm·14 cm 한 턴씩, 석영 창 2 cm (팀 결정 2026-12-06 두 번째).
    문서 25–47 과 문서 48 첫 계산의 코일은 1차 결정보고서의 두 턴 띠(7.5·8.5 cm, 15.25·15.75 cm), 창 1.5 cm 였다.
    밀도는 기판면(z_w = 0, Bohm 경계의 쉬스 끝 밀도)에서 본다. Lee 의 웨이퍼형 탐침이 기판면에서 재므로 같게 맞췄다.
    문서 25–47 은 웨이퍼 위 1 cm 에서 봤다.
    """
    R: float = 0.2825               # 챔버(플라즈마) 반지름 [m] (Lee 2013. 문서 25–47 은 0.21)
    L: float = 0.095                # 플라즈마 높이 = 웨이퍼–창 간격 [m] (Lee 2013 창–기판. 문서 25–47 은 0.06)
    window: float = 0.02            # 유전체 창 두께 [m] (Lee 2013 석영 창. 문서 25–47 은 0.015)
    coil_gap: float = 0.005         # 창 윗면에서 코일 중심까지 높이 [m]
    top_gap: float = 0.06           # 코일 위쪽 금속 덮개까지 거리 [m]
    R_shield: float = 0.0           # 창 위쪽(코일 영역) 금속 차폐의 반지름 [m]. R 이하이면 측벽이 r = R 로 그대로 올라간다
    r_in: Tuple[float, ...] = (0.07,)             # 안쪽 코일 각 턴의 반지름 [m] (Lee 2013. 문서 25–47 은 (0.075, 0.085))
    r_out: Tuple[float, ...] = (0.14,)            # 바깥쪽 코일 각 턴의 반지름 [m] (Lee 2013. 문서 25–47 은 (0.1525, 0.1575))
    # 평가 영역 (발표 덱 2·12쪽): 중앙 0–5 cm, 가장자리 12–14.5 cm
    r_c: float = 0.05               # 중앙 영역 바깥 경계 [m]
    r_1: float = 0.12               # 가장자리 고리 안쪽 경계 [m]
    r_2: float = 0.145              # 가장자리 고리 바깥쪽 경계 [m]
    R_w: float = 0.15               # 웨이퍼 관측면 평가 반지름 [m]
    z_w: float = 0.0                # 관측 높이 (웨이퍼 위) [m]. 0 이면 기판면 (문서 25–47 은 0.01)

    @property
    def z_coil(self) -> float:
        """코일 중심의 z 좌표 [m]."""
        return self.L + self.window + self.coil_gap

    @property
    def z_top(self) -> float:
        """전자기장 계산 영역의 위쪽 끝(금속 덮개) z 좌표 [m]."""
        return self.z_coil + self.top_gap


@dataclass(frozen=True)
class Operating:
    """운전 조건. 제어 입력은 (P_tot, k, phi) 세 개다."""
    p_mtorr: float = 10.0           # 기체 압력 [mTorr]
    T_gas: float = 300.0            # 중성 기체(=이온) 온도 [K]
    freq: float = 13.56e6           # RF 주파수 [Hz]
    P_tot: float = 250.0            # 총 공급 전력 [W] (Lee 2013 운전점. 문서 25–47 은 300)
    k: float = 1.0                  # 전류 크기비 |I_out| / |I_in|
    phi: float = 0.0                # 전류 위상차 [rad]
    coil_mode: str = "dual"         # "dual" | "single_series" | "single_inner"
    eta_match: float = 1.0          # 정합기·배선 효율 (P_port = eta_match · P_tot)
    R_coil_in: float = 0.025        # 안쪽 코일 직렬 저항 [Ω] (Lee 2013 R1. 문서 25–47 은 0.10)
    R_coil_out: float = 0.0533      # 바깥쪽 코일 직렬 저항 [Ω] (Lee 2013 R2. 문서 25–47 은 0.15)
    # ---- 벽 상태 (docs/37). 기본값이면 이전 결과와 같다.
    T_wall: Optional[float] = None  # 벽 온도 센서 값 [K]. None 이면 T_gas 를 그대로 기체 온도로 쓴다
    T_wall_ref: float = 330.0       # 길든(정상) 상태의 벽 온도 [K]. 이때 기체 온도가 T_gas 가 된다
    x_imp: float = 0.0              # 벽에서 나온 탈기체 불순물의 몰분율 (전자 에너지 손실로만 반영)

    @property
    def omega(self) -> float:
        return 2 * np.pi * self.freq

    @property
    def T_g(self) -> float:
        """실제로 쓰는 기체 온도 [K].

        벽 온도를 주면 T_g = T_gas + (T_wall − T_wall_ref). 압력이 일정할 때 중성 기체의 열은 벽으로 전도되어
        빠지므로, 같은 전력에서는 기체 온도 분포 전체가 벽 온도 변화만큼 평행 이동한다고 본다 (dT_g/dT_w = 1).
        """
        if self.T_wall is None:
            return self.T_gas
        return self.T_gas + (self.T_wall - self.T_wall_ref)

    @property
    def n_gas(self) -> float:
        """중성 기체 밀도 n_g = p / (k_B T_g) [m^-3]. 압력은 벽 쪽 게이지 값이다."""
        return self.p_mtorr * 1e-3 * 133.322 / (K_BOLTZ * self.T_g)

    def effective_k_phi(self) -> Tuple[float, float]:
        """코일 구성에 따라 실제로 쓰는 (k, phi).

        - dual: 입력 그대로 (안쪽·바깥쪽을 따로 구동)
        - single_series: 모든 턴을 직렬로 묶은 코일 하나 → k = 1, phi = 0 고정
        - single_inner: 안쪽 코일만 구동 → k = 0
        """
        if self.coil_mode == "single_series":
            return 1.0, 0.0
        if self.coil_mode == "single_inner":
            return 0.0, 0.0
        return self.k, self.phi


@dataclass(frozen=True)
class Numerics:
    """격자와 반복 옵션."""
    Nr: int = 88                    # 반경 방향 셀 수 (전자기장·수송 공통). 셀 3.2 mm (문서 25–47 은 R 21 cm 에 60)
    Nz_plasma: int = 24             # 플라즈마 영역 z 셀 수 (전자기장만 사용). 셀 4.0 mm (문서 25–47 은 L 6 cm 에 2.5 mm)
    Nz_upper: int = 32              # 창 + 코일 + 위쪽 공간 z 셀 수
    transport: str = "radial_1d"    # 수송 모델: "radial_1d"(z 적분 반경 1D) | "full_2d"(검증용 (r, z) 2D)
    axial_closure: str = "robin"    # 축 방향 손실 닫힘: "robin"(유체 Bohm 경계) | "h_factor"(교재 h_L)
    kappa_scale: float = 1.0        # 전자 열전도도 배수 (모델 민감도용. 아주 크게 주면 T_e 균일 극한)
    # 전자 열전도도 닫힘: "fluid"(기본, κ = (5/2) n e² T_e / (m ν_m)) | "relaxation"(열 완화 길이 = 운동학 에너지 완화 길이)
    #   relaxation: κ = e n λ_ε² ∂ν_E/∂T_e. 이렇게 두면 국소 열 완화 길이 sqrt(κ / (e n ∂ν_E/∂T_e)) 가 λ_ε 와 같아진다.
    #   λ_ε = lambda_eps_ng / n_g. 기준값은 Kim & Chung, Phys. Plasmas 27, 063511 (2020) 식 (5)의 15.7 eV 값
    #   (1 mTorr 119 cm, 50 mTorr 2.3 cm)에서 λ_ε × p = 117 cm·mTorr (300 K) → λ_ε n_g = 1.17 m × 3.219e19 m^-3.
    #   docs/33 참고. 문서 32 의 비교에서 50 mTorr 모양을 맞추는 방향(κ 를 줄임)과 같았다.
    kappa_model: str = "fluid"
    lambda_eps_ng: float = 1.17 * 3.219e19
    mobility_scale: float = 1.0     # 이온 이동도(양극성 확산 계수 D_a = μ_i T_e) 배수. 진단용(docs/34). 축 방향 손실 닫힘에도 같이 들어간다
    # --- 수송 Newton 반복
    newton_tol: float = 1e-10       # 무차원 잔차의 최대값 허용치
    newton_max: int = 40
    # --- 전자기장–수송 바깥 반복
    outer_tol: float = 1e-7         # 연속 반복 사이 상대 갱신량 허용치
    outer_max: int = 60
    relax: float = 1.0              # 바깥 반복 완화 계수 (1 = 완화 없음)


@dataclass(frozen=True)
class Config:
    """모델 전체 설정 묶음."""
    geom: Geometry = field(default_factory=Geometry)
    op: Operating = field(default_factory=Operating)
    num: Numerics = field(default_factory=Numerics)

    def with_op(self, **kw) -> "Config":
        """운전 조건만 바꾼 복사본 (예: cfg.with_op(k=1.5, phi=np.pi))."""
        return replace(self, op=replace(self.op, **kw))

    def with_num(self, **kw) -> "Config":
        return replace(self, num=replace(self.num, **kw))

    def with_geom(self, **kw) -> "Config":
        return replace(self, geom=replace(self.geom, **kw))

    def with_open_shield(self, margin: float = 0.11, top_gap: float = 0.20) -> "Config":
        """창 위쪽 금속 차폐를 넓힌 복사본 (docs/33).

        반지름은 R + margin, 덮개는 코일 위 top_gap. 창 위 영역의 z 셀 크기는 원래 값으로 유지한다
        (자기 인덕턴스가 격자 크기에 기대므로). 기본값은 Kim & Chung (2020) 형상에서 결합이
        더 넓혀도 5 % 안에서 그대로인 지점(반지름 30 cm, 덮개 20 cm)이다.
        """
        g, num = self.geom, self.num
        dz_up = (g.window + g.coil_gap + g.top_gap) / num.Nz_upper
        nzu = int(round((g.window + g.coil_gap + top_gap) / dz_up))
        return replace(self, geom=replace(g, R_shield=g.R + margin, top_gap=top_gap), num=replace(num, Nz_upper=nzu))
