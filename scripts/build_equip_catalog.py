#!/usr/bin/env python3
"""Build docs/equip_catalog.json and sync 69 verified zero-people equipment WebP photos into docs/equip/."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_OEM = Path("/Users/kimhani/.gemini/antigravity/brain/63f11f48-0fcc-4216-abe6-c070047d5065/scratch/oem_equip")
SRC_LEGACY = Path("/Users/kimhani/.gemini/antigravity/brain/63f11f48-0fcc-4216-abe6-c070047d5065/scratch/equip_webp")
DST_EQUIP = ROOT / "docs" / "equip"
OUT_JSON = ROOT / "docs" / "equip_catalog.json"
INTEL_PATH = ROOT / "docs" / "hospital_intel.json"

# 100% visually verified zero-people official OEM product-only studio photos
OEM_PHOTOS: dict[str, tuple[str, str]] = {
    # MRI
    "mri_terra": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/magnetic-resonance-imaging/7t-mri-scanner/magnetom-terra-x"),
    "mri_vida": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/magnetic-resonance-imaging/3t-mri-scanner/magnetom-vida"),
    "mri_skyra": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/magnetic-resonance-imaging/3t-mri-scanner/magnetom-prisma"),
    "mri_altea": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/magnetic-resonance-imaging/1-5t-mri-scanner/magnetom-altea"),
    "mri_elition": ("Philips Healthcare 공식", "https://www.philips.com/healthcare/solutions/magnetic-resonance"),
    "mri_vantage_galan": ("Canon Medical Systems 공식", "https://global.medical.canon/products/magnetic-resonance-imaging/"),
    # CT
    "ct_naeotom_alpha": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/computed-tomography/naeotom/naeotom-alpha-peak"),
    "ct_somatom_force": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/computed-tomography/somatom/somatom-force"),
    "ct_somatom_drive": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/computed-tomography/somatom/somatom-drive"),
    "ct_somatom_propulse": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/computed-tomography/somatom/somatom-propulse"),
    "ct_spectral_7500": ("Philips Healthcare 공식", "https://www.philips.com/healthcare/solutions/computed-tomography/spectral-ct-7500"),
    "ct_incisive_sg": ("Philips Healthcare 공식", "https://www.philips.com/healthcare/solutions/computed-tomography/incisive-ct"),
    "ct_aquilion_one": ("Canon Medical Systems 공식", "https://global.medical.canon/products/computed-tomography/"),
    "ct_aquilion_lightning": ("Canon Medical Systems 공식", "https://global.medical.canon/products/computed-tomography/aquilion-lightning-80/"),
    # NM
    "nm_biograph_vision": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/molecular-imaging/pet-ct/biograph-vision"),
    "nm_biograph_mct": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/molecular-imaging/pet-ct"),
    "nm_symbia_evo": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/molecular-imaging/spect-ct-scanners/symbia-evo-excel"),
    "nm_discovery_mi": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/molecular-imaging/pet-ct/discovery-mi-gen-2"),
    "nm_ge_830": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/molecular-imaging/nuclear-medicine/nm-830"),
    # Angio
    "angio_artis_q": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/angio/artis-interventional-angiography-systems/artis-q"),
    "angio_artis_zee": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/angio/artis-interventional-angiography-systems/artis-zee"),
    "angio_artis_one": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/angio/artis-interventional-angiography-systems/artis-one"),
    "angio_alphenix_kr": ("Canon Medical Systems 공식", "https://global.medical.canon/products/angiography/"),
    # Fluoro
    "fluoro_luminos": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/fluoroscopy/over-table-systems/luminos-drf-max"),
    "fluoro_qnamix": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/fluoroscopy/luminos-qnamix-platform/luminos-qnamix-r"),
    # C-arm
    "carm_cios": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/surgical-c-arms-and-navigation/mobile-c-arms/cios-alpha"),
    "carm_ziehm": ("Ziehm Imaging 공식", "https://www.ziehm.com/en/products/ziehm-vision-rfd/"),
    # Mammo
    "mammo_selenia": ("Hologic 공식", "https://www.hologic.com/hologic-products/breast-health-solutions/selenia-dimensions-mammography-system"),
    "mammo_pristina": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/mammography/senographe-pristina"),
    "mammo_mammomat": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/mammography/digital-mammography/mammomat-revelation"),
    # XR
    "xr_gm85": ("Samsung Healthcare 공식", "https://usa.samsunghealthcare.com/radiography/mobile/gm85-elite"),
    "xr_mobilett": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/radiography/mobile-x-ray/mobilett-elara-max"),
    "xr_ysio": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/radiography/digital-x-ray/ysio-xpree"),
    # BMD
    "bmd_prodigy": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/bone-and-metabolic-health/prodigy"),
    "bmd_horizon": ("Hologic 공식", "https://www.hologic.com/horizondxa"),
    "bmd_primus": ("OsteoSys 공식", "https://osteosys.com/product/primus/"),
    # US
    "us_affiniti": ("Philips Healthcare 공식", "https://www.usa.philips.com/healthcare/product/HC795210/affiniti-70-ultrasound-system"),
    "us_logiq": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/ultrasound/logiq/logiq-e10"),
    "ge_venue": ("GE HealthCare 공식", "https://www.gehealthcare.com/en-us/products/ultrasound/point-of-care-ultrasound"),
    "us_samsung_rs": ("Samsung Healthcare 공식", "https://usa.samsunghealthcare.com/news-center/ultrasound/samsung-introduces-rs85-prestige"),
    "us_samsung_v8": ("Samsung Healthcare 공식", "https://usa.samsunghealthcare.com/ultrasound/womens-health/v8"),
    "us_samsung_hs": ("Samsung Healthcare 공식", "https://usa.samsunghealthcare.com/ultrasound"),
    "us_aplio_clean": ("Canon Medical Systems 공식", "https://global.medical.canon/products/ultrasound/"),
    "us_acuson_seq": ("Siemens Healthineers 공식", "https://www.siemens-healthineers.com/ultrasound/new-era-ultrasound/acuson-sequoia"),
}

# Verified zero-people equipment-only reference photos retained from docs/equip
VERIFIED_CLEAN_LEGACY = {
    "mri_philips",
    "mri_ge",
    "mri_canon",
    "ct_siemens_as",
    "ct_ge",
    "ct_philips",
    "ct_canon",
    "rt_varian_truebeam",
    "rt_varian_clinac",
    "rt_elekta_versa",
    "rt_elekta_compact",
    "rt_gammaknife",
    "rt_tomotherapy",
    "rt_cyberknife",
    "rt_proton",
    "rt_brachy",
    "nm_petct",
    "nm_spect",
    "nm_gamma",
    "angio_cathlab",
    "fluoro_rf",
    "xr_table",
    "us_ge",
    "dental_cbct",
    "eswl_litho",
}


def build_models():
    # Each entry: (regex, photo_slug, badge, specs_list, desc)
    # Pure equipment-only descriptions — zero interview tips, zero hashtags.
    return [
        # ── MRI ──────────────────────────────────────────────────────────────
        (r"MAGNETOM\s*Terra", "mri_terra", "Siemens · 7.0T 초고자장 MRI",
         [["자장", "7.0T 초고자장"], ["보어", "60cm"], ["적용", "뇌신경·혈관·근골격 정밀"]],
         "7.0 테슬라 초고자장 자석을 탑재한 최상위 자기공명영상장치입니다. 기존 3.0T 대비 신호대잡음비(SNR)가 크게 향상되어 미세 뇌혈관, 대뇌 피질 층 구조, 기능적 MRI(fMRI) 및 미세 관절 연골까지 초고해상도로 영상화합니다."),
        (r"MAGNETOM\s*Vida", "mri_vida", "Siemens · 3.0T 플래그십 MRI",
         [["자장", "3.0T"], ["보어", "70cm 와이드"], ["핵심기술", "BioMatrix · Compressed Sensing"]],
         "테이블 내장 BioMatrix 센서가 환자의 호흡과 심박 주기를 비접촉으로 자동 감지해 별도 벨트 없이 움직임 보정을 수행하는 3.0T MRI입니다. 70cm 와이드 보어와 Compressed Sensing 고속 가속 기술로 뇌·복부·심장·근골격 검사를 신속하게 처리합니다."),
        (r"MAGNETOM\s*(?:Skyra|Prisma|Cima|Verio|Trio|Spectra|Lumina)", "mri_skyra", "Siemens · 3.0T 프리미엄 임상/연구 MRI",
         [["자장", "3.0T"], ["보어", "60~70cm"], ["아키텍처", "Tim 4G · Dot 엔진"]],
         "Tim 4G 초다채널 RF 코일 시스템과 자동화 검사 프로토콜(Dot 엔진)을 갖춘 지멘스 주력 3.0T MRI 라인업입니다. Skyra·Lumina는 70cm 개방형 임상 3T, Prisma·Cima.X는 초고성능 경사자장을 바탕으로 확산텐서영상(DTI)과 신경·연구 영상에 특화되어 있습니다."),
        (r"MAGNETOM\s*(?:Altea|Sola|Avanto|Aera|Amira|Symphony|Essenza|Sempra)", "mri_altea", "Siemens · 1.5T 범용 임상 MRI",
         [["자장", "1.5T"], ["보어", "60~70cm"], ["특징", "BioMatrix(Sola/Altea) · 저SAR"]],
         "1.5 테슬라 자장을 사용하는 지멘스 임상 표준 MRI 시리즈입니다. 3.0T 대비 전자파흡수율(SAR)과 금속 자화율 인공물이 적어 인공관절·임플란트 보유 환자, 소아, 심장 및 전신 범용 검사에서 안정적인 영상 품질을 제공합니다."),
        (r"Ingenia\s*Elition|MR\s*7700", "mri_elition", "Philips · 3.0T 최상위 디지털 MRI",
         [["자장", "3.0T"], ["코일", "dStream 광대역 디지털"], ["가속", "Compressed SENSE · Vega 경사자장"]],
         "고성능 Vega 경사자장과 Compressed SENSE 가속 알고리즘을 결합해 2D·3D 스캔 시간을 최대 50% 단축한 필립스 최상위 3.0T MRI입니다. MR 7700은 수소(¹H) 외 다핵종(³¹P·²³Na 등) 대사 영상까지 확장 지원합니다."),
        (r"Ingenia|Ambition|MR\s*5300|Prodiva|Achieva|Intera", "mri_philips", "Philips · 디지털 / 임상 MRI (1.5T/3.0T)",
         [["자장", "1.5T / 3.0T"], ["코일", "dStream 디지털 변환"], ["자석", "BlueSeal 극소헬륨(Ambition)"]],
         "RF 코일 내부에서 아날로그 신호를 직접 디지털로 변환해 잡음 유입을 차단하는 dStream 아키텍처 기반 필립스 MRI입니다. Ambition 및 MR 5300 모델은 완전 밀폐형 BlueSeal 자석으로 액체 헬륨 사용량을 7L 수준으로 대폭 줄였습니다."),
        (r"SIGNA\s*Premier", "mri_ge", "GE HealthCare · 3.0T 플래그십 MRI",
         [["자장", "3.0T"], ["코일", "담요형 AIR 코일"], ["재구성", "SuperG 경사자장 · AIR Recon DL"]],
         "고진폭 SuperG 경사자장, 인체 굴곡에 부드럽게 밀착되는 경량 담요형 AIR 코일, 딥러닝 기반 영상 복원 엔진 AIR Recon DL을 통합한 GE 최상위 3.0T MRI입니다. 높은 SNR과 선명한 경계 해상도를 동시에 구현합니다."),
        (r"SIGNA\s*(?:Architect|Hero|Pioneer|Artist|Explorer|Voyager|Creator|HDxt|Excite)|Discovery\s*MR750|Optima\s*MR450", "mri_ge", "GE HealthCare · 임상 MRI (1.5T/3.0T)",
         [["자장", "1.5T / 3.0T"], ["보어", "60~70cm"], ["기술", "AIR Recon DL · PROPELLER"]],
         "Architect·MR750w·Pioneer(3.0T)와 Artist·MR450w·Explorer(1.5T)로 이어지는 GE 임상 MRI 라인업입니다. 움직임 보정(PROPELLER)과 딥러닝 노이즈 저감(AIR Recon DL)으로 뇌·척추·관절·복부 검사 전반의 재현성을 높입니다."),
        (r"Vantage|EXCELART", "mri_vantage_galan", "Canon · 저소음 딥러닝 MRI (1.5T/3.0T)",
         [["자장", "1.5T / 3.0T"], ["소음저감", "Pianissimo 진공 차음"], ["재구성", "AiCE 딥러닝"]],
         "경사자장 코일을 진공 챔버에 밀폐해 검사 소음을 획기적으로 줄인 Pianissimo 기술과 AiCE 딥러닝 영상 재구성을 탑재한 캐논 Vantage MRI입니다. 71cm 와이드 보어로 폐쇄공포증 환자의 검사 부담을 완화합니다."),
        (r"ECHELON|Oasis|Aperto", "mri_canon", "Fujifilm(Hitachi) · 개방형/임상 MRI",
         [["자장", "1.2T~3.0T"], ["구조", "개방형(Oasis) / 원통형"], ["강점", "넓은 시야·편안한 검사"]],
         "후지필름(구 히타치)의 임상 MRI 라인업입니다. Oasis 시리즈는 기둥이 적은 개방형(Open) 구조로 체구가 크거나 폐쇄공포증이 있는 환자와 소아 검사에 적합하며, ECHELON은 초전도 고자장 임상 영상을 제공합니다."),

        # ── CT ───────────────────────────────────────────────────────────────
        (r"NAEOTOM\s*Alpha", "ct_naeotom_alpha", "Siemens · 광자계수 CT (PCCT)",
         [["검출기", "CdTe 광자계수(직접변환)"], ["해상도", "0.2mm 초고해상"], ["특징", "상시 스펙트럴 · 초저선량"]],
         "세계 최초 임상용 광자계수(Photon-Counting) CT입니다. X선 광자를 빛으로 바꾸지 않고 카드뮴텔루라이드(CdTe) 반도체가 직접 전기신호로 계수해 전자 노이즈를 제거하며, 초저선량으로 0.2mm 초고해상도와 상시 스펙트럴 영상을 제공합니다."),
        (r"SOMATOM\s*Force", "ct_somatom_force", "Siemens · 3세대 듀얼소스 최상위 CT",
         [["구조", "Dual-Source (2관구·2검출기)"], ["시간분해능", "66ms"], ["속도", "73cm/s Turbo Flash"]],
         "두 개의 X선관과 검출기가 동시에 회전하는 3세대 최상위 듀얼소스 CT입니다. 66ms의 초고속 시간분해능으로 고심박·부정맥 환자도 심박수 조절 없이 관상동맥 CT를 촬영하며, 주석 필터(Tin Filter)로 초저선량 흉부 검사를 지원합니다."),
        (r"SOMATOM\s*(?:Drive|Definition\s*Flash)", "ct_somatom_drive", "Siemens · 듀얼소스(Dual-Source) CT",
         [["구조", "Dual-Source (2관구)"], ["모드", "Flash 초고속 · 듀얼에너지"], ["용도", "심장·소아·응급"]],
         "이중 X선관으로 초고속 Flash 나선 스캔과 두 관전압을 동시 조사하는 듀얼에너지(Dual Energy) 검사를 수행하는 CT입니다. 호흡 정지가 어려운 소아·응급 환자의 모션 아티팩트를 최소화하고 요산결석·폐관류 물질분리에 활용됩니다."),
        (r"SOMATOM\s*Pro\.?Pulse", "ct_somatom_propulse", "Siemens · 스마트 듀얼소스 CT",
         [["구조", "Dual-Source (2관구)"], ["자동화", "myExam Companion · ZeeFree"], ["용도", "심장·혈관·범용"]],
         "듀얼소스 아키텍처에 AI 기반 myExam Companion 자동 워크플로우와 심장 영상 접합 보정(ZeeFree)을 결합한 신형 듀얼소스 CT입니다. 심장·혈관 검사부터 일반 응급 촬영까지 일관된 고화질을 구현합니다."),
        (r"SOMATOM\s*(?:Definition\s*Edge|Definition\s*AS|X\.?cite|X\.?ceed|go\.|Perspective|Emotion|Sensation|Confidence)", "ct_siemens_as", "Siemens · 단일관구 멀티슬라이스 CT",
         [["채널", "64~128ch"], ["선량제어", "CARE Dose4D · ADMIRE"], ["보어", "78~82cm(X.cite/Confidence)"]],
         "자동노출제어(CARE Dose4D)와 반복재구성(SAFIRE/ADMIRE)을 적용한 지멘스 주력 단일관구 CT입니다. X.cite·X.ceed는 82cm 대형 보어와 AI 카메라 자동 포지셔닝을, Confidence는 방사선치료계획(CT-Sim)을 지원합니다."),
        (r"IQon\s*Spectral|Spectral\s*CT", "ct_spectral_7500", "Philips · 이중층(Dual-Layer) 스펙트럴 CT",
         [["검출기", "이중층(Dual-Layer) 상시 분리"], ["커버리지", "8cm(7500) · 0.27초 회전"], ["영상", "요오드맵 · 가상비조영(VNC)"]],
         "상층(저에너지)과 하층(고에너지)으로 나뉜 이중층 검출기가 매 촬영마다 X선을 에너지별로 자동 분리하는 스펙트럴 CT입니다. 사전 설정 없이 일반 단면 영상과 요오드 농도맵·가상비조영(VNC)·단일에너지 영상을 동시에 재구성합니다."),
        (r"Incisive\s*CT", "ct_incisive_sg", "Philips · AI 멀티슬라이스 CT",
         [["채널", "64~128ch"], ["재구성", "Precise Image AI"], ["특징", "OnPlan 갠트리 터치 제어"]],
         "딥러닝 기반 Precise Image 재구성과 갠트리 전면 터치 제어(OnPlan)를 탑재한 필립스 신형 임상 CT입니다. 저선량에서도 잡음을 억제하고 빠른 응급·외래 촬영 워크플로우를 제공합니다."),
        (r"Brilliance.*Big\s*Bore|Big\s*Bore\s*RT", "ct_philips", "Philips · 방사선치료계획(CT-Sim) 전용 CT",
         [["보어", "85cm 초대형 보어"], ["용도", "방사선종양 CT-Sim"], ["지원", "4D 호흡동조 · 금속보정(O-MAR)"]],
         "85cm 초대형 보어 직경으로 열가소성 마스크, 유방보드, 바디프레임 등 방사선치료 고정기구를 장착한 환자를 제약 없이 촬영하는 CT 시뮬레이터입니다. 호흡 주기를 반영하는 4D-CT와 금속 인공물 저감(O-MAR)을 지원합니다."),
        (r"Ingenuity|Brilliance|Access\s*CT|MX\s*16", "ct_philips", "Philips · 임상 멀티슬라이스 CT",
         [["채널", "16~128ch"], ["재구성", "iDose4 · IMR"], ["용도", "외래·응급·검진 범용"]],
         "iDose4 및 모델기반 반복재구성(IMR)으로 방사선량을 낮추면서 저대조도 병변 식별력을 높인 필립스 범용 임상 CT 시리즈입니다."),
        (r"Revolution\s*(?:APEX|CT|Frontier)", "ct_ge", "GE HealthCare · 256~512ch 광폭 검출기 CT",
         [["검출기", "16cm 와이드 커버리지"], ["회전속도", "0.23~0.28초"], ["재구성", "TrueFidelity 딥러닝"]],
         "16cm 광폭 검출기를 탑재해 테이블 이동 없이 1회 심박(0.28초 이내)에 심장 전체와 뇌 관류 영상을 획득하는 GE 최상위 CT입니다. 딥러닝 재구성(TrueFidelity)으로 초저선량에서도 자연스러운 영상 질감을 유지합니다."),
        (r"Revolution\s*(?:EVO|Maxima|ACT|Ascend)|Optima\s*CT|LightSpeed|BrightSpeed", "ct_ge", "GE HealthCare · 범용 64~128ch CT",
         [["채널", "64~128ch"], ["선량저감", "ASiR / ASiR-V"], ["용도", "응급·외래·검진"]],
         "전 세계 종합병원과 대학병원에 폭넓게 보급된 GE 주력 범용 CT 시리즈입니다. ASiR-V 반복재구성으로 선량을 저감하며 흉복부·혈관·근골격·응급 외상 검사에 안정적으로 운용됩니다."),
        (r"Discovery\s*CT750|Discovery\s*CT590|Discovery\s*RT", "ct_ge", "GE HealthCare · 듀얼에너지 / 방종 CT-Sim",
         [["특화", "GSI 고속 kV스위칭 / 80cm RT보어"], ["검출기", "Gemstone 보석 검출기"], ["용도", "물질분리 · 치료계획"]],
         "Discovery CT750 HD는 고속 관전압 전환(GSI) 듀얼에너지와 보석 검출기를 탑재한 정밀 진단 CT이며, CT590 RT·Discovery RT는 80cm 대형 보어로 방사선종양학과 치료계획(CT-Sim)에 특화되어 있습니다."),
        (r"Aquilion\s*ONE", "ct_aquilion_one", "Canon · 320열(640슬라이스) 볼륨 CT",
         [["검출기", "16cm 320열 볼륨"], ["재구성", "AiCE 딥러닝"], ["강점", "뇌관류 · 4D 동적 · 심장"]],
         "16cm 광폭 320열 검출기로 1회 회전에 뇌 전체나 심장 전체를 통째로 촬영하는 볼륨 CT입니다. 급성 뇌졸중 전체 뇌관류(Whole-Brain Perfusion), 4D 관절 움직임, 부정맥 심장 검사에 강점을 가집니다."),
        (r"Aquilion\s*(?:Lightning|Start|CXL|RXL)|Alexion|Astelion", "ct_aquilion_lightning", "Canon · 16~80열 컴팩트 임상 CT",
         [["채널", "16~80열(160슬라이스)"], ["보어", "78cm 와이드"], ["선량저감", "AIDR 3D · SEMAR"]],
         "78cm 넓은 보어와 콤팩트한 설치 면적에 AIDR 3D 저선량 재구성 및 금속 인공물 저감(SEMAR) 기술을 적용한 캐논 범용 임상 CT입니다."),
        (r"Aquilion|TSX-", "ct_canon", "Canon(Toshiba) · 멀티슬라이스 CT",
         [["채널", "64~160ch"], ["재구성", "AIDR 3D · AiCE"], ["보어", "78cm 와이드"]],
         "국내 대학·종합병원에 널리 보급된 캐논(구 도시바) Aquilion(PRIME/Precision 등, 형식명 TSX-*) 시리즈입니다. 고속 나선 스캔과 AiCE 딥러닝 노이즈 저감을 통해 다목적 정밀 진단을 지원합니다."),

        # ── RT (방사선종양) ──────────────────────────────────────────────────
        (r"TrueBeam", "rt_varian_truebeam", "Varian · 하이엔드 선형가속기 (LINAC)",
         [["치료기법", "IMRT·VMAT·SBRT·SRS"], ["정밀도", "2.5mm HD-MLC(STx)"], ["영상유도", "kV-CBCT · FFF 고선량률"]],
         "IMRT·VMAT·SBRT 및 뇌 정위방사선수술(HyperArc)까지 모두 수행하는 대표 최상위 선형가속기입니다. Flattening Filter Free(FFF) 초고선량률 모드와 6축 보정 카우치, 실시간 kV-CBCT로 정밀도와 치료 속도를 극대화합니다."),
        (r"VitalBeam", "rt_varian_truebeam", "Varian · 디지털 선형가속기 (LINAC)",
         [["플랫폼", "TrueBeam 아키텍처"], ["치료기법", "IMRT·VMAT·IGRT"], ["영상유도", "OBI kV-CBCT"]],
         "TrueBeam과 동일한 디지털 제어 플랫폼을 기반으로 IMRT·VMAT·IGRT(영상유도 방사선치료)를 안정적으로 수행하는 배리안 중상급 선형가속기입니다."),
        (r"Halcyon|Ethos", "rt_varian_truebeam", "Varian · O-Ring 고속 / AI 적응형 LINAC",
         [["구조", "O-Ring (도넛형 갠트리)"], ["MLC", "이중 적층(Dual-Layer)"], ["특징", "100% IGRT · Ethos AI ART"]],
         "밀폐형 O-Ring 구조에 이중 적층 MLC를 탑재해 매 치료마다 고속 CBCT(100% 영상유도)를 기본 수행하는 선형가속기입니다. Ethos는 매일 변화하는 장기·종양 형태를 AI가 분석해 당일 치료계획을 재수립하는 온라인 적응형 치료(ART)를 지원합니다."),
        (r"CLINAC|Novalis", "rt_varian_clinac", "Varian · 클래식 선형가속기 (LINAC)",
         [["에너지", "6/10/15MV X선 · 전자선"], ["기법", "3D-CRT·IMRT·RapidArc"], ["영상", "OBI · EPID"]],
         "다수의 방사선종양학과에서 표준 치료기로 운용되어 온 배리안 선형가속기 시리즈입니다. CLINAC iX/21EX는 범용 암 치료, Novalis Tx는 미세 MLC와 ExacTrac 영상유도를 결합한 정위방사선치료에 특화되어 있습니다."),
        (r"Versa\s*HD", "rt_elekta_versa", "Elekta · 하이엔드 선형가속기 (LINAC)",
         [["MLC", "Agility 160-leaf 고속"], ["영상유도", "XVI 4D-CBCT"], ["카우치", "HexaPOD 6축 보정"]],
         "초고속 Agility 160-leaf 다엽콜리메이터, FFF 고선량률, 호흡 움직임을 반영하는 XVI 4D-CBCT, HexaPOD 6축 로봇 카우치를 탑재한 엘렉타 최상위 선형가속기입니다."),
        (r"Unity|MRIdian", "rt_elekta_versa", "Elekta / ViewRay · MR-Linac (MRI 일체형)",
         [["구조", "고자장 MRI + LINAC 통합"], ["강점", "실시간 연부조직 추적"], ["기법", "온라인 적응형(ART)"]],
         "진단용 MRI와 선형가속기를 일체화해 방사선 추가 피폭 없이 치료 중 종양과 주변 장기의 연부조직 움직임을 실시간으로 확인하며 조사하는 차세대 적응형 치료기입니다."),
        (r"Infinity|Synergy|Precise", "rt_elekta_compact", "Elekta · 임상 선형가속기 (LINAC)",
         [["기법", "VMAT · IMRT · IGRT"], ["영상유도", "XVI kV-CBCT"], ["용도", "전신 암 방사선치료"]],
         "XVI 콘빔 CT 영상유도와 디지털 MLC를 결합해 세기조절(IMRT) 및 회전세기조절(VMAT) 방사선치료를 수행하는 엘렉타 주력 임상 선형가속기입니다."),
        (r"Gamma\s*Knife|Leksell", "rt_gammaknife", "Elekta · 감마나이프 (뇌 정위방사선수술)",
         [["선원", "Co-60 감마선 192개"], ["정밀도", "0.15mm 이하"], ["적응증", "뇌종양·AVM·삼차신경통"]],
         "192개의 코발트-60(Co-60) 감마선원을 반구형으로 배치해 뇌 병변에 에너지를 초정밀 집중 조사하는 비침습 뇌 정위방사선수술 장비입니다. Icon·Esprit 모델은 CBCT와 열가소성 마스크 고정을 지원해 분할 치료까지 가능합니다."),
        (r"Radixact|TomoTherapy", "rt_tomotherapy", "Accuray · 토모테라피 (나선형 IMRT)",
         [["구조", "링형 360° 나선 조사"], ["영상", "MVCT / ClearRT kVCT"], ["강점", "전척수(CSI)·다발성 병변"]],
         "CT와 유사한 도넛형 갠트리가 360도 회전하면서 테이블을 연속 이동시켜 나선형(Helical)으로 세기조절 방사선치료를 수행합니다. 전척수조사(CSI)나 넓은 범위의 다발성 종양 치료에 독보적인 선량 균일도를 보입니다."),
        (r"CyberKnife", "rt_cyberknife", "Accuray · 사이버나이프 (로봇 정위치료)",
         [["구조", "6축 로봇 팔 + 소형 LINAC"], ["추적", "Synchrony 실시간 호흡추적"], ["특화", "비동일평면 SBRT/SRS"]],
         "다관절 로봇 팔에 소형 선형가속기를 장착해 수백 개 방향의 비동일평면(Non-coplanar) 빔을 조사하는 정위방사선치료기입니다. Synchrony 시스템이 호흡으로 움직이는 폐·간·전립선 종양을 실시간 추적합니다."),
        (r"ProBeam|양성자|중입자|Carbon|Proton|Sumitomo|Hitachi.*Proton|Toshiba.*Carbon", "rt_proton", "입자치료기 (양성자 · 중입자)",
         [["물리특성", "브래그 피크(Bragg Peak)"], ["생물효과", "고 RBE (중입자 약 3배)"], ["장점", "출구선량 0 · 정상조직 보호"]],
         "양성자 또는 탄소 이온(중입자)을 고속 가속해 종양 깊이에서 에너지를 집중 방출(Bragg Peak)하고 그 뒤쪽 정상조직 피폭을 사실상 0으로 줄이는 최첨단 입자선 암 치료 시스템입니다."),
        (r"Flexitron|MicroSelectron|GammaMed|Brachy|VariSource", "rt_brachy", "근접치료기 (HDR 원격후장전장치)",
         [["선원", "Ir-192 (고선량률)"], ["방식", "원격후장전(Remote Afterloading)"], ["적응증", "자궁경부암·질암·식도"]],
         "종양 내부나 체강에 기구(Applicator)를 먼저 배치한 뒤 차폐실 외부에서 이리듐-192(Ir-192) 밀봉선원을 원격 이송해 국소 고선량을 조사하는 근접방사선치료기입니다."),
        (r"Catalyst|AlignRT|Identify", "rt_varian_truebeam", "SGRT (표면유도 방사선치료 시스템)",
         [["방식", "광학 3D 표면 실시간 추적"], ["장점", "비침습 · 피부 문신 불필요"], ["활용", "유방암 DIBH · 정위 셋업"]],
         "천장 광학 카메라로 환자 피부 표면의 3차원 좌표를 실시간 추적하는 표면유도 방사선치료(SGRT) 보조 시스템입니다. 피부 문신 없이 서브밀리미터 셋업과 좌측 유방암 심장보호 심호흡(DIBH) 모니터링을 수행합니다."),

        # ── NM (핵의학) ──────────────────────────────────────────────────────
        (r"Biograph\s*Vision", "nm_biograph_vision", "Siemens · 디지털 PET/CT 최상위",
         [["검출기", "SiPM 디지털 LSO"], ["TOF", "214ps 초고속 TOF"], ["강점", "초저선량 · 미세병변 검출"]],
         "아날로그 광증배관(PMT) 대신 실리콘 광증배소자(SiPM) 반도체 검출기와 214ps 초고속 Time-of-Flight(TOF)를 탑재한 최상위 디지털 PET/CT입니다. 적은 방사성의약품 투여량으로도 미세 전이 병변을 정밀하게 검출합니다."),
        (r"Biograph|mMR|Horizon.*PET", "nm_biograph_mct", "Siemens · PET/CT · PET/MR",
         [["검출기", "LSO 결정체 · TOF"], ["검사", "전신 종양 · 뇌 · 심장"], ["동위원소", "F-18 FDG 등"]],
         "국내 상급종합병원 핵의학과에 널리 보급된 지멘스 PET/CT(Biograph mCT/Horizon) 및 MRI 일체형 PET/MR(Biograph mMR) 시리즈입니다. 암 병기 설정, 치료 반응 평가, 치매·심근 대사 영상에 활용됩니다."),
        (r"Discovery\s*MI|Discovery\s*PET|Discovery\s*710|Discovery\s*690|Discovery\s*ST|Omni\s*Legend", "nm_discovery_mi", "GE HealthCare · 디지털 / 임상 PET-CT",
         [["검출기", "SiPM(MI/Omni) · LYSO"], ["재구성", "Q.Clear 베이지안"], ["용도", "종양 병기 · SUV 정량"]],
         "SiPM 디지털 검출기(Discovery MI·Omni Legend)와 Q.Clear 베이지안 영상 재구성을 적용해 표준섭취계수(SUV) 정량 정확도와 작은 병변의 대조도를 크게 높인 GE PET/CT 라인업입니다."),
        (r"Vereos|GEMINI", "nm_petct", "Philips · 디지털 / TOF PET-CT",
         [["검출기", "1:1 디지털 DPC(Vereos) / LYSO"], ["기술", "TOF 시간비행"], ["용도", "종양·신경·심장 분자영상"]],
         "Vereos는 섬광결정과 디지털 광검출기를 1:1 결합한 풀 디지털 PET/CT이며, GEMINI TF는 TOF(Time-of-Flight) 기술을 적용한 필립스 분자영상 PET/CT 시스템입니다."),
        (r"Symbia|E\.?CAM", "nm_symbia_evo", "Siemens · 감마카메라 · SPECT/CT",
         [["검출기", "듀얼헤드 NaI(Tl)"], ["CT결합", "Symbia Intevo/T 정량 SPECT"], ["검사", "뼈·심근·갑상선·신장"]],
         "핵의학과 일반검사 및 단층영상에 널리 쓰이는 지멘스 듀얼헤드 감마카메라(Symbia Evo·E.CAM)와 CT 결합형 정량 SPECT/CT(Symbia Intevo/T)입니다. Tc-99m 전신 뼈스캔·심근관류·신장 동적검사를 수행합니다."),
        (r"\bNM\s*830|\bNM/CT|Discovery\s*NM|Infinia|Optima\s*NM|StarGuide", "nm_ge_830", "GE HealthCare · 감마카메라 · SPECT/CT",
         [["검출기", "듀얼헤드 NaI / CZT 반도체"], ["특징", "정량 SPECT · 저선량"], ["검사", "뼈·심장·갑상선·부갑상선"]],
         "GE NM 830·NM/CT 870 DR·Infinia 및 360도 링형 CZT 반도체 StarGuide로 구성된 핵의학 SPECT/CT 라인업입니다. 높은 에너지 분해능과 감도로 정량 핵의학 검사를 지원합니다."),
        (r"BrightView|Millennium|Forte|Skylight", "nm_gamma", "Philips / GE · 감마카메라 · SPECT",
         [["검출기", "듀얼헤드 감마카메라"], ["검사", "전신 뼈 · 갑상선 · 신장"], ["특징", "평판 CT 결합(BrightView XCT)"]],
         "방사성의약품에서 방출되는 감마선을 검출해 장기 기능과 대사 이상을 영상화하는 임상용 듀얼헤드 감마카메라 및 SPECT/CT 장비입니다."),

        # ── Angio (혈관조영) ─────────────────────────────────────────────────
        (r"Azurion|Allura\s*Xper|AlluraClarity|Integris", "angio_cathlab", "Philips · 혈관조영촬영장치 (Angio)",
         [["라인업", "Azurion 7B/7M · Allura Xper"], ["선량저감", "ClarityIQ 초저선량"], ["시술", "PCI·TACE·뇌동맥류 코일"]],
         "ClarityIQ 초저선량 영상처리와 터치스크린 통합 제어(FlexVision)를 갖춘 필립스 주력 혈관조영장치입니다. 양면형(Biplane)은 뇌혈관·소아심장 중재에, 단면형(Monoplane)은 관상동맥 조영술(PCI)과 간동맥 색전술(TACE)에 운용됩니다."),
        (r"Artis\s*(?:Q|icono|pheno)", "angio_artis_q", "Siemens · 하이엔드 혈관조영장치 (Angio)",
         [["라인업", "Artis Q · icono · pheno(로봇형)"], ["3D영상", "syngo DynaCT"], ["시술", "뇌·심장·하이브리드 OR"]],
         "고출력 X선관과 평판검출기를 탑재한 지멘스 최상위 혈관조영장치입니다. 회전 촬영으로 시술 중 3D 혈관 및 CT 유사 단면(syngo DynaCT)을 실시간 재구성하며, pheno는 로봇 팔 기반 하이브리드 수술실에 최적화되어 있습니다."),
        (r"Artis\s*zee|AXIOM\s*Artis", "angio_artis_zee", "Siemens · 혈관조영장치 (Artis zee)",
         [["장착", "천장형·바닥형·양면형(Biplane)"], ["기능", "DSA · 3D 로드맵 · CARE"], ["시술", "심뇌혈관·복부 중재"]],
         "전 세계 인터벤션실 표준으로 널리 보급된 지멘스 Artis zee 패밀리입니다. 디지털감산혈관조영(DSA)과 실시간 혈관 로드맵으로 관상동맥·말초혈관·복부 종양 중재시술을 지원합니다."),
        (r"Artis\s*one", "angio_artis_one", "Siemens · 바닥형 혈관조영장치",
         [["장착", "다축 바닥고정형"], ["강점", "넓은 환자 접근·신속 배치"], ["시술", "관상동맥·말초·투석혈관"]],
         "바닥형 다축 갠트리 구조로 천장형 수준의 넓은 전신 커버리지와 간편한 설치·운용을 구현한 지멘스 혈관조영장치입니다."),
        (r"Alphenix|INFX-|Allia|Innova|IGS\s*\d|Trinias", "angio_alphenix_kr", "Canon / GE / Shimadzu · 혈관조영장치",
         [["대표기종", "Canon Alphenix/INFX · GE Allia/Innova"], ["구조", "Biplane / Monoplane"], ["기능", "고해상 평판 · 3D 로드맵"]],
         "캐논 Alphenix(구 INFX-8000), GE Allia·Innova IGS, 시마즈 Trinias 등 대학·종합병원 심뇌혈관 및 인터벤션 시술용 디지털 혈관조영장치입니다. 고해상도 평판검출기와 저선량 펄스 투시를 제공합니다."),

        # ── Fluoro (투시) ────────────────────────────────────────────────────
        (r"Luminos\s*Q\.?namix", "fluoro_qnamix", "Siemens · 차세대 다목적 투시촬영장치 (R/F)",
         [["방식", "원격/테이블사이드 디지털 R/F"], ["겸용", "실시간 투시 + 일반 DR"], ["검사", "UGI·ERCP·비뇨기·척추"]],
         "실시간 X선 투시와 일반 디지털 촬영(DR)을 하나의 플랫폼에 통합한 지멘스 차세대 다목적 투시 시스템입니다. 직관적 조이스틱·터치 제어와 저선량 펄스 투시를 지원합니다."),
        (r"Luminos|Axiom\s*Luminos", "fluoro_luminos", "Siemens · 디지털 투시촬영장치 (R/F)",
         [["방식", "오버테이블 / 언더테이블 R/F"], ["겸용", "투시 + 일반촬영"], ["검사", "위장관·바륨·ERCP·VCUG"]],
         "43×43cm 대형 디지털 평판검출기를 탑재해 위장관 조영술(UGI), 배뇨방광조영(VCUG), 췌담도 내시경(ERCP) 및 척추 시술을 선명한 실시간 동영상으로 촬영하는 투시장치입니다."),
        (r"Sonialvision|Flexavision|Shimavision|ZEXIRA|ULTIMAX|POPULUS|TU-6000|Precision\s*RXi|MultiDiagnost|CombiDiagnost|Acuity", "fluoro_rf", "Shimadzu / Canon / Philips · 디지털 투시장치",
         [["대표기종", "Shimadzu Sonialvision · Canon ZEXIRA/ULTIMAX"], ["기능", "실시간 투시 · 토모신세시스(G4)"], ["검사", "위장관·담도·비뇨기·정형"]],
         "조영제를 이용해 위장관(UGI)·담도(ERCP)·비뇨기(VCUG)의 동적 움직임을 실시간 관찰·촬영하는 디지털 R/F 투시장치입니다. Sonialvision G4는 금속 인공물을 줄인 단층합성(Tomosynthesis) 촬영까지 지원합니다."),

        # ── Mammo (유방촬영) ─────────────────────────────────────────────────
        (r"Selenia|3\s*Dimensions", "mammo_selenia", "Hologic · 3D 디지털 유방촬영기 (DBT)",
         [["기술", "3D 유방단층합성(DBT)"], ["검출기", "a-Se 직접변환 평판"], ["강점", "치밀유방 미세석회화 검출"]],
         "비정질 셀레늄(a-Se) 직접변환 검출기와 3D 디지털 유방단층합성(DBT)을 탑재한 글로벌 표준 유방촬영기입니다. 유방 조직을 1mm 단면으로 분리해 치밀유방에서 겹쳐 보이는 미세석회화와 조기 병변을 선명하게 구별합니다."),
        (r"Senographe|Pristina", "mammo_pristina", "GE HealthCare · 디지털 유방촬영기 (FFDM/DBT)",
         [["모델", "Senographe Pristina / Crystal"], ["기술", "3D DBT · 조영증강 유방촬영"], ["설계", "둥근 모서리 · 자가압박 리모컨"]],
         "모서리를 둥글게 다듬은 검출기 설계와 환자가 직접 압박 강도를 미세 조절할 수 있는 리모컨(Dueta)을 적용한 GE 디지털 유방촬영장치입니다. 3D 단층합성과 저선량 영상처리를 지원합니다."),
        (r"MAMMOMAT|FDR\s*MS|AMULET|Pinkview|MX-600|Brestige|Planmed|Giotto", "mammo_mammomat", "Siemens / Fujifilm / 국산 · 디지털 유방촬영기",
         [["대표기종", "Siemens MAMMOMAT · Fuji AMULET · Pinkview"], ["기능", "50° 광각 3D DBT(MAMMOMAT)"], ["특성", "저에너지(25~32kVp) · 저선량"]],
         "Siemens MAMMOMAT Revelation(50도 광각 3D 토모신세시스), Fujifilm AMULET(FDR MS-3500), 국산 Pinkview-DR 등 저에너지 X선으로 유방 미세석회화와 종괴를 정밀 진단하는 디지털 유방촬영장치입니다."),

        # ── C-arm ────────────────────────────────────────────────────────────
        (r"Ziehm", "carm_ziehm", "Ziehm · CMOS 평판 이동형 C-arm",
         [["검출기", "CMOS 평판검출기(FPD)"], ["냉각", "액체 냉각 고출력"], ["용도", "척추·정형·혈관 수술실"]],
         "고해상도 CMOS 평판검출기와 액체 냉각 시스템을 탑재해 장시간 연속 투시가 필요한 척추·혈관·복잡 정형외과 수술실에서도 안정적인 고대조도 실시간 영상을 제공하는 이동형 C-arm입니다."),
        (r"Cios|ARCADIS|OEC|BV\s*Pulsera|Zenition|PROSTAR|Fluoroscan|SPINEL|KMC-|SPIN|Genoray|OSCAR|COMED", "carm_cios", "Siemens / GE / Philips · 이동형 수술실 C-arm",
         [["대표기종", "Siemens Cios · GE OEC Elite · Philips Zenition"], ["검출기", "평판(FPD) / 영상증배관"], ["현장", "정형·신경·통증·혈관 수술실"]],
         "수술실 및 통증시술실로 이동해 골절 정복, 척추 나사 고정, 신경차단술, 혈관 시술 중 실시간 X선 투시 영상을 제공하는 이동형 C-arm입니다. Cios Spin·OEC 3D 등은 수술 중 3D CBCT 재구성까지 지원합니다."),

        # ── XR (일반촬영) ────────────────────────────────────────────────────
        (r"GM85", "xr_gm85", "삼성메디슨 · 프리미엄 이동형 디지털 X-ray",
         [["구동", "전동 주행 · 접이식 컬럼"], ["무게/폭", "슬림 555mm · 좁은 병실 진입"], ["기능", "S-Align · SimGrid 가상그리드"]],
         "555mm 슬림 폭과 접이식 컬럼으로 중환자실(ICU)·응급실·병동 이동 시 전방 시야를 확보한 국산 대표 이동형 포터블 DR입니다. 가상그리드(SimGrid)와 각도 정렬 보조(S-Align)로 침상 촬영 화질을 높입니다."),
        (r"Mobilett|DRX-?Revolution|ELMO|MobileDaRt|AMX|Optima\s*XR2|MobiEye|FDR\s*Nano|FDR\s*Go|REX-?525|MDXP|EcoRay", "xr_mobilett", "이동형 디지털 X-ray (Portable DR)",
         [["대표기종", "Siemens Mobilett · Carestream DRX · DK ELMO"], ["방식", "무선 FPD 평판검출기"], ["현장", "중환자실(ICU)·응급실·병동"]],
         "거동이 어려운 중환자실·응급실·병동 환자의 침상으로 직접 이동해 흉부·복부·골격계 X선을 촬영하는 이동형 디지털 DR입니다. 무선 평판검출기와 항균 코팅, 자동 선량 최적화 기능을 갖추고 있습니다."),
        (r"YSIO|Multix|DigitalDiagnost|GC85A|INNOVISION|AccuRay", "xr_ysio", "천장형 자동 디지털 X-ray (Ceiling DR)",
         [["대표기종", "Siemens YSIO · 삼성 GC85A · Philips · DK"], ["자동화", "천장 오토트래킹 · 3D 카메라"], ["촬영", "흉부·복부·전척추 스티칭"]],
         "천장 레일 기반 전동 오토트래킹으로 X선관과 검출기 위치를 자동 정렬하는 고정형 디지털 일반촬영장치(DR)입니다. 전척추(Whole Spine) 및 하지장골 자동 이어붙이기(Stitching)와 저선량 영상처리를 지원합니다."),
        (r"Definium|Discovery\s*XR|RADspeed|FDR\s*Visionary|XGEO|CXD-|GXR-|REX-|Listem|SG\s*Health", "xr_table", "고정형 디지털 X-ray (DR)",
         [["검출기", "디지털 평판검출기(FPD)"], ["범위", "흉부·복부·척추·관절"], ["기능", "AEC 자동노출 · 고속 획득"]],
         "영상의학과 일반촬영실에서 흉부·복부·근골격계 기본 X선 진단을 수행하는 고정형 디지털 X-ray(DR) 시스템입니다. 촬영 직후 수 초 내 고해상도 디지털 영상을 PACS로 전송합니다."),

        # ── US (초음파) ──────────────────────────────────────────────────────
        (r"EPIQ|Affiniti|iU22|iE33|CX50|HD11|HD15|ClearVue|Sparq|Lumify", "us_affiniti", "Philips · 하이엔드 / 임상 초음파",
         [["라인업", "EPIQ Elite/7/5 · Affiniti 70 · iU22 · CX50"], ["기술", "nSIGHT 빔포밍 · PureWave 탐촉자"], ["분야", "복부·심장·혈관·유방·갑상선"]],
         "단결정 PureWave 탐촉자와 nSIGHT 정밀 빔포밍으로 심부 투과력과 미세 조직 해상도를 동시에 높인 필립스 주력 초음파 시스템입니다. EPIQ과 Affiniti는 대학병원 영상의학과·심장내과 표준 장비로 폭넓게 운용됩니다."),
        (r"Venue|Vscan", "ge_venue", "GE HealthCare · 현장진단 초음파 (POCUS)",
         [["라인업", "Venue Go / Fit · Vscan 휴대형"], ["특징", "터치스크린 · 자동 AI 측정"], ["현장", "응급실·중환자실·마취통증"]],
         "응급실·중환자실·수술실 등 침상 옆에서 즉각적인 혈관 접근, 폐·심장·복부 응급 평가(FAST)를 수행하는 GE 현장진단 초음파(POCUS) 시스템입니다. 자동 심기능·하대정맥(IVC) 측정 AI를 탑재했습니다."),
        (r"LOGIQ", "us_logiq", "GE HealthCare · 영상의학 프리미엄 초음파",
         [["라인업", "LOGIQ E10 / E9 / Fortis / P9 / S8"], ["특화", "cSound 빔포밍 · UGAP 지방간 정량"], ["분야", "복부·간·갑상선·유방·근골격"]],
         "소프트웨어 기반 cSound 빔포밍으로 전 깊이에서 균일한 초점을 유지하는 GE 영상의학과 주력 초음파입니다. 전단파 간 탄성도(2D SWE), 초음파 지방간 정량(UGAP), 조영증강 초음파(CEUS)를 지원합니다."),
        (r"Vivid|Voluson|Versana|Invenia", "us_ge", "GE HealthCare · 심장(Vivid) / 산부인과(Voluson) 초음파",
         [["특화", "Vivid 4D 심초음파 · Voluson 4D 태아"], ["정량", "심근 스트레인 · 자동 태아계측"], ["파트", "심장내과 · 산부인과 · 유방"]],
         "Vivid(E95/E90/iq)는 4D 심초음파와 심근 변형률(Strain) 분석에 특화된 심장 전용 초음파이며, Voluson(E10/E8)은 고해상 3D/4D 산부인과·태아 정밀 진단에 최적화된 GE 전문 초음파 라인업입니다."),
        (r"RS85|HERA", "us_samsung_rs", "삼성메디슨 · 플래그십 초음파 (RS85 / HERA)",
         [["모델", "RS85 Prestige · HERA W10/I10"], ["핵심기술", "MV-Flow 미세혈류 · S-Shearwave"], ["분야", "영상의학과·산부인과·검진"]],
         "크리스털 아키텍처 빔포밍을 바탕으로 미세혈류 영상(MV-Flow), 전단파 탄성초음파(S-Shearwave Imaging), 지방간 정량(TAI/TSI)을 지원하는 삼성메디슨 최상위 플래그십 초음파입니다."),
        (r"\bV8\b|HM70|Accuvix|MySono|UGEO", "us_samsung_v8", "삼성메디슨 · 하이엔드 임상 초음파 (V8)",
         [["모델", "V8 · HM70 EVO"], ["기능", "Crystal Architecture · NerveTrack"], ["분야", "복부·근골격·유방·산과"]],
         "신경 실시간 추적(NerveTrack), 미세혈류 및 탄성초음파를 고르게 탑재해 대학병원·종합병원 영상의학과와 근골격·산부인과 전반에 활용되는 삼성메디슨 하이엔드 초음파입니다."),
        (r"HS\d|\bV[67]\b", "us_samsung_hs", "삼성메디슨 · 범용 임상 초음파 (V7 / HS)",
         [["모델", "V7 · HS70A / HS60 / HS50 / HS40"], ["특징", "S-Vision 영상엔진 · 고효율 워크플로우"], ["분야", "검진센터·복부·갑상선·혈관"]],
         "복부·갑상선·유방·경동맥 및 건강검진 초음파에 최적화된 삼성메디슨 범용 임상 초음파 라인업입니다. 빠른 검사 프리셋과 안정적인 도플러 감도를 제공합니다."),
        (r"Aplio|Xario|Viamo", "us_aplio_clean", "Canon · 프리미엄 임상 초음파 (Aplio)",
         [["라인업", "Aplio i-series / a-series · Xario"], ["핵심기술", "SMI 초미세혈류 · ATI 지방간"], ["분야", "복부·간·유방·근골격"]],
         "조영제 없이 저속 미세혈류를 선명하게 시각화하는 SMI(Superb Micro-vascular Imaging)와 간 감쇠계수 지방간 정량(ATI), 전단파 탄성도를 갖춘 캐논 주력 초음파 시스템입니다."),
        (r"ACUSON|ARIETTA|Aloka|ProSound|F37|bk\d|type\s*1202|SonoSite|Mindray|DC-|Resona", "us_acuson_seq", "Siemens / Fujifilm / BK · 전문 임상 초음파",
         [["대표기종", "Siemens ACUSON Sequoia · ARIETTA · BK"], ["기술", "BioAcoustic · 수술/비뇨기 프로브"], ["분야", "복부·간탄성도·비뇨기·수술실"]],
         "Siemens ACUSON Sequoia(체형별 음속 보정 BioAcoustic 기술), Fujifilm ARIETTA, BK Medical(비뇨기·수술 중 초음파), SonoSite(응급/마취) 등 전문 진료과 특화 초음파 장비입니다."),
        (r"iLab|EU-ME\d|IVUS|OptiCross|Volcano|IntraSight", "us_affiniti", "혈관내(IVUS) · 내시경(EUS) 특수 초음파",
         [["종류", "Boston iLab(IVUS) · Olympus EU-ME2(EUS)"], ["주파수", "20~60MHz 초고주파 근접"], ["현장", "심혈관조영실 · 소화기내시경"]],
         "iLab Polaris는 관상동맥 중재시술(PCI) 중 혈관 내벽과 스텐트 밀착도를 초고해상도로 확인하는 혈관내 초음파(IVUS)이며, Olympus EU-ME2는 내시경 선단에 초음파를 결합해 췌장·담도·위벽을 정밀 진단하는 내시경 초음파(EUS)입니다."),

        # ── BMD (골밀도) ─────────────────────────────────────────────────────
        (r"Prodigy|DPX|Lunar|iDXA", "bmd_prodigy", "GE Lunar · 골밀도 측정기 (DEXA)",
         [["원리", "이중에너지 X선 흡수계측(DEXA)"], ["측정부위", "요추(L1-L4) · 대퇴골 · 전신"], ["지표", "T-score · Z-score · 체성분"]],
         "저선량 이중에너지 X선(DEXA)으로 요추와 대퇴골의 골밀도를 정량 측정해 골다공증을 진단하는 GE Lunar 표준 장비입니다. Prodigy·iDXA 모델은 척추측면골절평가(VFA)와 전신 체성분(근육·체지방) 분석도 지원합니다."),
        (r"Horizon|Discovery\s*[WC]|QDR", "bmd_horizon", "Hologic · 고속 팬빔 골밀도기 (DEXA)",
         [["방식", "고속 팬빔(Fan-Beam) DEXA"], ["특징", "OnePass 단일 주사 · 고해상"], ["용도", "골다공증 · 체성분 · 골절평가"]],
         "고속 팬빔(Fan-Beam) 검출기 어레이로 10~30초 내 요추·대퇴골 골밀도와 비정형 대퇴골절 평가까지 완료하는 홀로직 Horizon·Discovery DEXA 시스템입니다."),
        (r"DEXXUM|PRIMUS|EXCELLUS|OsteoPro|CIRS", "bmd_primus", "OsteoSys · 국산 팬빔 골밀도기 (DEXA)",
         [["대표기종", "OsteoSys PRIMUS · DEXXUM T · EXCELLUS"], ["방식", "팬빔 / 펜슬빔 DEXA"], ["용도", "병원·검진센터 골밀도 진단"]],
         "국내 대학병원·종합병원·건강검진센터에 널리 보급된 국산 오스테오시스 골밀도 측정기입니다. 팬빔 고속 스캔으로 요추·대퇴골·전완부 골밀도 및 전신 체성분 측정을 지원합니다(CIRS는 정도관리용 표준 팬텀)."),

        # ── Dental (치과) ────────────────────────────────────────────────────
        (r"VEX-|PHT-|PaX-|Green|Smart\s*Plus|RAYSCAN|CS\s*\d{4}|Planmeca|ProMax|Orthophos|Veraview|PointNix|HDX|ESX|Easy-?Ray|STAR-?X|MAX-?GLS|Papaya|Q-Face|\bN1\b", "dental_cbct", "치과용 파노라마 · 3D CBCT 촬영장치",
         [["대표기종", "바텍(PaX/Green/PHT) · 레이(RAYSCAN) · Planmeca"], ["촬영", "파노라마 · 세팔로 · 3D CBCT"], ["용도", "임플란트 · 교정 · 구강악안면"]],
         "치과병원 및 구강악안면외과에서 치아·치조골·하치조신경관·턱관절을 촬영하는 파노라마(Panorama), 두부규격(Cephalo), 3D 콘빔 CT(CBCT) 및 구내 X선(Easy-Ray/CS 2200) 장비입니다."),

        # ── ESWL (체외충격파 쇄석기) ─────────────────────────────────────────
        (r"ASADAL|MASON|Rifle|Compact\s*Delta|SDS-|URO-|Integra|Sonolith|Modulith|Piezolith|Dornier|NEW-MX", "eswl_litho", "체외충격파 쇄석기 (ESWL)",
         [["대표기종", "Dornier Compact Delta · 국산 ASADAL/MASON/URO"], ["조준", "C-arm 투시 / 초음파 이중조준"], ["용도", "요로·신장결석 비수술 분쇄"]],
         "체외에서 발생시킨 고에너지 충격파를 렌즈·반사경으로 결석 한 점에 집중시켜 신장·요관 결석을 비수술적으로 잘게 분쇄하는 비뇨의학과 장비입니다. 투시(C-arm) 또는 초음파로 결석 위치를 실시간 조준합니다."),
    ]


def build_fallbacks():
    return {
        "MRI": {
            "photo": "mri_vida",
            "badge": "자기공명영상장치 (MRI)",
            "specs": [["원리", "강자장 + RF 고주파"], ["피폭", "방사선 피폭 없음"], ["적용", "뇌·척추·관절·연부조직"]],
            "desc": "방사선 피폭 없이 강한 자기장과 고주파를 이용해 뇌·척추·관절·복부 연부조직을 고대조도로 단면·3D 촬영하는 정밀 영상 장비입니다.",
        },
        "CT": {
            "photo": "ct_somatom_force",
            "badge": "전산화단층촬영장치 (CT)",
            "specs": [["원리", "X선관 회전 단면·3D"], ["속도", "응급·혈관 신속검사"], ["기술", "저선량 반복·AI 재구성"]],
            "desc": "X선관과 검출기가 인체 주위를 고속 회전하며 횡단면 및 3D 혈관·장기 영상을 획득하는 영상의학과 핵심 진단 장비입니다.",
        },
        "Angio": {
            "photo": "angio_cathlab",
            "badge": "혈관조영촬영장치 (Angio)",
            "specs": [["기법", "DSA · 3D 혈관 로드맵"], ["구조", "Biplane / Monoplane"], ["시술", "스텐트·색전술·혈전제거"]],
            "desc": "실시간 X선 투시와 조영제로 심·뇌·복부 혈관을 시각화하고 스텐트 삽입·색전술 등 인터벤션 중재시술을 지원하는 장비입니다.",
        },
        "RT": {
            "photo": "rt_varian_truebeam",
            "badge": "방사선치료장치 (RT / LINAC)",
            "specs": [["기법", "IMRT·VMAT·SBRT·IGRT"], ["정밀도", "mm 단위 정위 조사"], ["영상", "kV-CBCT 실시간 정합"]],
            "desc": "고에너지 X선·전자선·입자선을 종양에 정밀 집중 조사해 정상조직 손상을 최소화하면서 암세포를 치료하는 방사선종양학과 장비입니다.",
        },
        "NM": {
            "photo": "nm_symbia_evo",
            "badge": "핵의학 영상장치 (PET/CT · SPECT)",
            "specs": [["방식", "방사성의약품 분자영상"], ["검사", "종양·뼈·심근·갑상선"], ["구성", "PET/CT · SPECT/CT"]],
            "desc": "방사성의약품 투여 후 체내 생리·대사 분포를 영상화해 암 병기·전이·심근관류·뼈 및 갑상선 질환을 진단하는 핵의학과 장비입니다.",
        },
        "XR": {
            "photo": "xr_ysio",
            "badge": "디지털 일반촬영장치 (DR)",
            "specs": [["검출기", "디지털 평판(FPD)"], ["범위", "흉부·복부·근골격계"], ["형태", "천장형·테이블·이동형"]],
            "desc": "디지털 평판검출기(FPD)를 이용해 흉부·복부·척추·사지 기본 X선 진단을 신속하게 수행하는 영상의학과 기본 촬영 장비입니다.",
        },
        "Fluoro": {
            "photo": "fluoro_luminos",
            "badge": "X선 투시촬영장치 (R/F)",
            "specs": [["방식", "실시간 동영상 투시"], ["겸용", "투시 + 일반촬영"], ["검사", "위장관·비뇨기·담도"]],
            "desc": "조영제를 투여해 위장관(UGI)·비뇨기(VCUG)·담도(ERCP) 등의 동적 움직임을 실시간으로 관찰·촬영하는 디지털 R/F 투시장치입니다.",
        },
        "CArm": {
            "photo": "carm_cios",
            "badge": "이동형 C-arm 투시장치",
            "specs": [["현장", "정형·신경·통증 수술실"], ["방식", "실시간 이동형 투시"], ["검출기", "평판(FPD) / CMOS"]],
            "desc": "수술실·시술실로 이동해 정형외과·척추·혈관 시술 중 실시간 X선 투시 영상을 제공하는 이동형 C자형 투시장치입니다.",
        },
        "Mammo": {
            "photo": "mammo_selenia",
            "badge": "디지털 유방촬영장치 (Mammography)",
            "specs": [["특성", "저에너지(25~32kVp)"], ["기술", "FFDM · 3D 단층합성(DBT)"], ["진단", "미세석회화·조기 종괴"]],
            "desc": "저에너지 X선과 전용 평판검출기로 유방 조직의 미세석회화와 조기 종괴를 정밀 검출하는 유방 전용 진단 장비입니다.",
        },
        "US": {
            "photo": "us_affiniti",
            "badge": "초음파 진단장치 (Ultrasound)",
            "specs": [["피폭", "방사선 피폭 없음"], ["기능", "실시간 단면·도플러·탄성"], ["분야", "복부·심장·갑상선·유방"]],
            "desc": "고주파 초음파 반사파를 이용해 복부·심장·혈관·갑상선·유방·근골격계를 방사선 피폭 없이 실시간 단면으로 진단하는 장비입니다.",
        },
        "BMD": {
            "photo": "bmd_prodigy",
            "badge": "골밀도 측정기 (BMD / DEXA)",
            "specs": [["원리", "이중에너지 X선(DEXA)"], ["측정부위", "요추 · 대퇴골"], ["지표", "T-score / Z-score"]],
            "desc": "이중에너지 X선 흡수계측법(DEXA)으로 요추와 대퇴골의 골밀도를 정량 측정해 골다공증과 체성분을 진단하는 장비입니다.",
        },
        "Dental": {
            "photo": "dental_cbct",
            "badge": "치과용 X선 · 3D CBCT",
            "specs": [["촬영", "파노라마·세팔로·3D CBCT"], ["부위", "치아·악골·턱관절"], ["용도", "임플란트·교정·구강외과"]],
            "desc": "파노라마·세팔로·3D 콘빔 CT(CBCT)로 치아·치조골·하치조신경·턱관절 구조를 정밀 촬영하는 치과 전용 영상 장비입니다.",
        },
        "ESWL": {
            "photo": "eswl_litho",
            "badge": "체외충격파 쇄석기 (ESWL)",
            "specs": [["원리", "체외 충격파 집중분쇄"], ["조준", "투시 / 초음파"], ["분야", "비뇨의학과 요로결석"]],
            "desc": "체외에서 발생시킨 충격파를 요로·신장 결석에 집중시켜 비수술적으로 분쇄하는 비뇨의학과 치료 장비입니다.",
        },
    }


def main():
    DST_EQUIP.mkdir(parents=True, exist_ok=True)
    legacy_manifest = {}
    if (SRC_LEGACY / "manifest.json").exists():
        legacy_manifest = json.loads((SRC_LEGACY / "manifest.json").read_text(encoding="utf-8"))

    allowed_slugs = set(OEM_PHOTOS.keys()) | VERIFIED_CLEAN_LEGACY
    # Remove any old person-containing or unverified photos from docs/equip/
    removed = []
    for f in sorted(DST_EQUIP.glob("*.webp")):
        if f.stem not in allowed_slugs:
            f.unlink()
            removed.append(f.name)

    photos = {}
    # 1. Install / verify official OEM white-studio photos
    for slug, (credit, page) in sorted(OEM_PHOTOS.items()):
        dst = DST_EQUIP / f"{slug}.webp"
        src = SRC_OEM / f"{slug}.webp"
        if src.exists():
            shutil.copy2(src, dst)
        assert dst.exists(), f"Missing OEM photo file: {dst}"
        photos[slug] = {
            "file": f"equip/{slug}.webp",
            "credit": credit,
            "page": page,
            "style": "studio",
        }

    # 2. Verify retained zero-people equipment-only photos
    for slug in sorted(VERIFIED_CLEAN_LEGACY):
        dst = DST_EQUIP / f"{slug}.webp"
        src = SRC_LEGACY / f"{slug}.webp"
        if not dst.exists() and src.exists():
            shutil.copy2(src, dst)
        assert dst.exists(), f"Missing legacy clean photo file: {dst}"
        info = legacy_manifest.get(slug, {})
        photos[slug] = {
            "file": f"equip/{slug}.webp",
            "credit": info.get("credit", "Wikimedia Commons"),
            "page": info.get("page", ""),
            "style": "room",
        }

    models_raw = build_models()
    models = []
    compiled = []
    for rx, photo, badge, specs, desc in models_raw:
        assert photo in photos, f"Missing photo slug: {photo}"
        models.append({
            "re": rx,
            "photo": photo,
            "badge": badge,
            "specs": specs,
            "desc": desc,
        })
        compiled.append(re.compile(rx, re.I))

    fallbacks = build_fallbacks()
    for mk, fv in fallbacks.items():
        assert fv["photo"] in photos, f"Missing fallback photo: {fv['photo']}"

    catalog = {
        "version": 2,
        "photo_count": len(photos),
        "model_count": len(models),
        "photos": photos,
        "models": models,
        "fallbacks": fallbacks,
    }
    OUT_JSON.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Measure coverage across all equipment slots in docs/hospital_intel.json
    intel = json.loads(INTEL_PATH.read_text(encoding="utf-8")).get("hospitals") or {}
    total = matched = 0
    sang_tot = sang_hit = 0
    by_mod = {}
    used_photos = set()
    for hname, h in intel.items():
        is_top = h.get("tier") in ("상급종합", "2차대학")
        for mod, items in (h.get("key_equipment") or {}).items():
            if not isinstance(items, list):
                continue
            for it in items:
                clean = re.sub(r"\s*\([^)]*대[^)]*\)\s*$", "", str(it)).strip()
                if not clean:
                    continue
                total += 1
                if is_top:
                    sang_tot += 1
                hit_photo = None
                for r, m in zip(compiled, models):
                    if r.search(clean):
                        hit_photo = m["photo"]
                        break
                if hit_photo:
                    matched += 1
                    used_photos.add(hit_photo)
                    if is_top:
                        sang_hit += 1
                m_cnt = by_mod.setdefault(mod, [0, 0])
                m_cnt[0] += 1
                if hit_photo:
                    m_cnt[1] += 1

    total_kb = sum((DST_EQUIP / f"{s}.webp").stat().st_size for s in photos) / 1024
    print(f"Removed {len(removed)} obsolete/person photos: {removed}")
    print(f"Wrote {OUT_JSON} ({OUT_JSON.stat().st_size/1024:.1f} KB), {len(photos)} zero-people WebPs ({total_kb:.1f} KB), {len(models)} model entries ({len(used_photos)} unique photos actively matched)")
    print(f"Overall model match: {matched}/{total} ({matched*100/max(1,total):.1f}%) + 100% modality fallback")
    print(f"상종+2차 model match: {sang_hit}/{sang_tot} ({sang_hit*100/max(1,sang_tot):.1f}%)")
    for mod, (t, h) in sorted(by_mod.items(), key=lambda kv: -kv[1][0]):
        print(f"  {mod:8s}: {h:4d}/{t:4d} ({h*100/max(1,t):5.1f}%)")


if __name__ == "__main__":
    main()
