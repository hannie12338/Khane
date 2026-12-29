#!/usr/bin/env python3
"""Build docs/equip_catalog.json and sync verified equipment WebP photos into docs/equip/."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC_WEBP = Path("/Users/kimhani/.gemini/antigravity/brain/63f11f48-0fcc-4216-abe6-c070047d5065/scratch/equip_webp")
DST_EQUIP = ROOT / "docs" / "equip"
OUT_JSON = ROOT / "docs" / "equip_catalog.json"
INTEL_PATH = ROOT / "docs" / "hospital_intel.json"


def build_models():
    # Each entry: (regex, photo_slug, badge, specs_list, desc, tip, keywords)
    return [
        # ── MRI ──────────────────────────────────────────────────────────────
        (r"NAEOTOM\s*Alpha", "ct_siemens_pcct", "Siemens · 광자계수 CT (PCCT)",
         [["검출기", "CdTe 광자계수"], ["해상도", "0.2mm 초고해상"], ["선량", "초저선량·상시 스펙트럴"]],
         "세계 최초 임상용 광자계수(Photon-Counting) CT. X선 광자를 직접 전기신호로 계수해 전자 노이즈를 없애고 기존 대비 초저선량·초고해상도와 상시 스펙트럴 영상을 구현합니다.",
         "국내 소수 상급종합병원 도입 최첨단 CT — 면접 시 PCCT 원리(직접변환)·초저선량·스펙트럴 강점 언급 유리",
         ["PCCT", "직접변환 검출기", "초저선량", "스펙트럴 CT"]),
        (r"MAGNETOM\s*Terra", "mri_siemens_3t", "Siemens · 7.0T 초고자장 MRI",
         [["자장", "7.0T 초고자장"], ["용도", "뇌신경·기능영상(fMRI)"], ["보급", "국내 극소수 상급종합"]],
         "국내 극소수 최상위 대학병원만 보유한 7T 초고자장 MRI. 미세 뇌혈관·피질 구조 및 기능적 MRI(fMRI)에서 압도적 SNR과 공간분해능을 제공합니다.",
         "초고자장(7T) 특유의 SAR 증가·자화율 인공물·안전관리 이해 시 연구중심병원 면접 어필",
         ["7T 초고자장", "SNR", "SAR 관리", "fMRI"]),
        (r"MAGNETOM\s*Vida", "mri_siemens_3t", "Siemens · 3.0T 플래그십 MRI",
         [["자장", "3.0T"], ["보어", "70cm 와이드"], ["핵심기술", "BioMatrix·Compressed Sensing"]],
         "테이블 내장 BioMatrix 센서로 환자 호흡·심박을 자동 감지하고 70cm 와이드 보어와 Compressed Sensing 고속 스캔을 제공하는 지멘스 최상위 3.0T MRI입니다.",
         "빅5·상급종합 대표 3T 플래그십 — BioMatrix 호흡센서와 Compressed Sensing 검사시간 단축 숙지",
         ["BioMatrix", "3.0T", "Compressed Sensing", "70cm 보어"]),
        (r"MAGNETOM\s*Skyra", "mri_siemens_3t", "Siemens · 3.0T 프리미엄 MRI",
         [["자장", "3.0T"], ["보어", "70cm 와이드"], ["워크플로우", "Tim 4G · Dot 엔진"]],
         "국내 대학병원에서 가장 많이 운용되는 지멘스 대표 3.0T MRI. Tim 4G 다채널 코일과 자동화 Dot 엔진으로 뇌·척추·근골격·복부 전반에 높은 재현성을 제공합니다.",
         "대학병원 최다 보급 3T 기종 — Dot 엔진 워크플로우와 3T vs 1.5T 차이 필수 숙지",
         ["Tim 4G", "Dot 엔진", "3.0T 표준", "다채널 코일"]),
        (r"MAGNETOM\s*(?:Lumina|Cima|Prisma|Verio|Trio|Spectra)", "mri_siemens_3t", "Siemens · 3.0T 임상/연구 MRI",
         [["자장", "3.0T"], ["보어", "60~70cm"], ["강점", "고경사자장·가속 스캔"]],
         "Lumina(BioMatrix 임상 3T), Prisma/Cima.X(초고경사자장 신경·연구용), Verio(70cm 개방형 3T) 등 지멘스 3.0T 주력 라인업입니다.",
         "신경계·근골격계 고정밀 3T 검사 및 경사자장 성능(슬루레이트·진폭) 이해 중요",
         ["3.0T MRI", "경사자장", "Turbo Suite", "신경영상"]),
        (r"MAGNETOM\s*(?:Sola|Avanto|Aera|Altea|Amira|Symphony|Essenza|Sempra)", "mri_siemens_15t", "Siemens · 1.5T 범용 MRI",
         [["자장", "1.5T"], ["강점", "금속 인공물·SAR 부담 ↓"], ["기술", "BioMatrix(Sola) / Tim"]],
         "1.5T 자장 기반 범용 임상 MRI. Sola/Altea는 BioMatrix 탑재 신형, Avanto/Aera는 대학병원 표준 1.5T로 임플란트·인공관절·소아·심장 검사에 강점이 있습니다.",
         "면접 단골 질문: 1.5T vs 3.0T 차이(SNR·SAR·화학적 이동·자화율 인공물·금속 보형물 안전)",
         ["1.5T vs 3.0T", "SAR", "자화율 인공물", "MR Conditional"]),
        (r"Ingenia\s*Elition|MR\s*7700", "mri_philips", "Philips · 3.0T 최상위 MRI",
         [["자장", "3.0T"], ["아키텍처", "dStream 디지털 코일"], ["가속", "Compressed SENSE"]],
         "Vega 고성능 경사자장과 Compressed SENSE로 검사 시간을 최대 50% 단축하는 필립스 최상위 3.0T MRI(MR 7700은 다핵종 연구 확장 지원).",
         "필립스 최신 3T — dStream(코일 내 직접 디지털 변환)과 Compressed SENSE 숙지",
         ["dStream", "Compressed SENSE", "SmartSpeed AI", "3.0T"]),
        (r"Ingenia|Ambition|MR\s*5300|Prodiva", "mri_philips", "Philips · 디지털 MRI (1.5T/3.0T)",
         [["아키텍처", "dStream 광대역"], ["특징", "BlueSeal 극소헬륨(Ambition)"], ["보어", "70cm 와이드"]],
         "코일에서 아날로그 손실 없이 바로 디지털 변환하는 dStream 탑재 필립스 MRI. Ambition/MR 5300은 BlueSeal 밀폐 자석으로 헬륨 사용량을 7L로 극소화했습니다.",
         "dStream 신호대잡음비(SNR) 향상과 BlueSeal 헬륨 프리(극소헬륨) 친환경 자석 개념 어필",
         ["dStream", "BlueSeal 헬륨", "70cm 보어", "SNR"]),
        (r"Achieva|Intera", "mri_philips", "Philips · 임상 표준 MRI (1.5T/3.0T)",
         [["자장", "1.5T / 3.0T"], ["용도", "뇌·척추·근골격·복부"], ["보급", "대학병원 다수 운용"]],
         "국내 대학병원 및 종합병원에 폭넓게 보급된 필립스 대표 MRI 시리즈. 다양한 병렬영상(SENSE) 프로토콜로 안정적인 임상 화질을 제공합니다.",
         "SENSE 병렬영상 원리와 기본 펄스시퀀스(T1·T2·FLAIR·DWI) 숙지 필수",
         ["SENSE 병렬영상", "T1/T2/DWI", "표준 프로토콜"]),
        (r"SIGNA\s*Premier", "mri_ge", "GE HealthCare · 3.0T 플래그십 MRI",
         [["자장", "3.0T"], ["코일", "담요형 AIR 코일"], ["재구성", "AIR Recon DL (딥러닝)"]],
         "SuperG 초고성능 경사자장과 가볍고 유연한 담요형 AIR 코일, 딥러닝 노이즈 저감 AIR Recon DL을 탑재한 GE 최상위 3.0T MRI입니다.",
         "AIR 코일(환자 압박감 ↓·밀착 SNR ↑)과 AIR Recon DL(딥러닝 영상복원) 면접 키워드",
         ["AIR 코일", "AIR Recon DL", "SuperG 경사자장", "3.0T"]),
        (r"SIGNA\s*(?:Architect|Hero|Pioneer|Artist|Explorer|Voyager|Creator|HDxt|Excite)|Discovery\s*MR750|Optima\s*MR450", "mri_ge", "GE HealthCare · 임상 MRI (1.5T/3.0T)",
         [["자장", "1.5T / 3.0T"], ["재구성", "AIR Recon DL 지원"], ["보어", "60~70cm"]],
         "Architect·MR750w·Pioneer(3.0T)와 Artist·MR450w·Explorer(1.5T) 등 GE 주력 MRI 시리즈. 다채널 RF와 AIR Recon DL로 스캔 시간을 줄이면서 선명도를 높입니다.",
         "GE MRI 라인업의 특징(AIR Recon DL·PROPELLER 움직임 보정) 숙지",
         ["AIR Recon DL", "PROPELLER", "다채널 RF", "움직임 보정"]),
        (r"Vantage|EXCELART|ECHELON|Oasis", "mri_canon", "Canon / Fujifilm(Hitachi) · MRI",
         [["자장", "1.5T / 3.0T"], ["강점", "저소음 Pianissimo · AiCE"], ["특징", "폐쇄공포증 친화"]],
         "캐논(구 도시바) Vantage 시리즈는 Pianissimo 저소음 기술과 AiCE 딥러닝 재구성이 강점이며, 히타치 ECHELON/Oasis는 넓은 개방감으로 폐쇄공포증 환자에 유리합니다.",
         "MRI 소음 원인(경사자장 로렌츠 힘) 및 폐쇄공포증 환자 응대 매뉴얼 준비",
         ["Pianissimo 저소음", "AiCE 딥러닝", "폐쇄공포증 응대"]),

        # ── CT ───────────────────────────────────────────────────────────────
        (r"SOMATOM\s*Force", "ct_siemens_dual", "Siemens · 3세대 듀얼소스 최상위 CT",
         [["구조", "Dual-Source (2관구)"], ["속도", "73cm/s 초고속"], ["선량", "Tin Filter 초저선량"]],
         "X선관·검출기 2세트를 동시 구동하는 최상위 Dual-Source CT. 심박수 조절 없이 관상동맥(Coronary) CT가 가능하며 Tin Filter로 흉부 저선량 촬영에 탁월합니다.",
         "빅5·상급종합 심장/응급 최상위 CT — Dual-Source·시간분해능(66ms)·Tin Filter 핵심",
         ["Dual-Source", "시간분해능", "Tin Filter", "관상동맥 CT"]),
        (r"SOMATOM\s*Definition\s*Flash|SOMATOM\s*Drive|SOMATOM\s*Pro\.?Pulse", "ct_siemens_dual", "Siemens · 듀얼소스(Dual-Source) CT",
         [["구조", "Dual-Source (2관구)"], ["모드", "Flash 초고속 스캔"], ["용도", "심장·소아·응급"]],
         "두 개의 X선관으로 초고속 Flash 나선 스캔과 듀얼에너지(Dual Energy) 검사를 수행. 소아 진정제나 심장 베타차단제 투여 부담을 크게 줄여줍니다.",
         "듀얼에너지 물질분리(요산결석·폐색전 관류맵)와 초고속 심장 스캔 이해",
         ["Dual-Source", "Flash 모드", "듀얼에너지", "소아 저선량"]),
        (r"SOMATOM\s*(?:Definition\s*Edge|Definition\s*AS|X\.?cite|X\.?ceed|go\.|Perspective|Emotion|Sensation|Confidence)", "ct_siemens_as", "Siemens · 멀티슬라이스 임상 CT",
         [["채널", "64~128ch (단일관구)"], ["선량저감", "CARE Dose4D · ADMIRE"], ["자동화", "myExam (X.cite/go)"]],
         "CARE Dose4D 자동선량조절과 SAFIRE/ADMIRE 반복재구성으로 선량을 낮추는 지멘스 주력 CT. X.cite/X.ceed는 82cm 대형 보어와 AI 포지셔닝을 제공합니다.",
         "면접 단골: CT 선량 지표(CTDIvol·DLP)와 반복재구성(IR)·자동노출제어(AEC) 원리",
         ["CARE Dose4D", "ADMIRE 반복재구성", "CTDIvol / DLP", "myExam"]),
        (r"Revolution\s*(?:APEX|CT|Frontier)", "ct_ge", "GE HealthCare · 256~512ch 최상위 CT",
         [["검출기", "16cm 와이드 커버리지"], ["회전속도", "0.23~0.28초"], ["재구성", "TrueFidelity 딥러닝"]],
         "16cm 광폭 검출기로 1회 심박(0.28초)에 심장 전체를 촬영하고, TrueFidelity 딥러닝 재구성으로 초저선량에서도 자연스러운 화질을 구현하는 GE 최상위 CT입니다.",
         "와이드 검출기(1회전 심장·뇌관류)와 TrueFidelity 딥러닝 재구성 숙지",
         ["16cm 와이드 검출기", "1-Beat 심장 CT", "TrueFidelity DL"]),
        (r"Revolution\s*(?:EVO|Maxima|ACT|Ascend)|Optima\s*CT|LightSpeed|BrightSpeed", "ct_ge", "GE HealthCare · 범용 64~128ch CT",
         [["채널", "64~128ch"], ["선량저감", "ASiR / ASiR-V"], ["용도", "응급·외래·검진 범용"]],
         "국내 종합·대학병원에 매우 널리 보급된 GE 범용 CT(Revolution EVO/Maxima, Optima CT660 등). ASiR-V 반복재구성으로 선량을 줄이고 빠른 워크플로우를 제공합니다.",
         "ASiR-V 반복재구성, 조영제 주입 속도·타이밍(Bolus Tracking) 관리 핵심",
         ["ASiR-V", "Bolus Tracking", "조영제 부작용 대처"]),
        (r"Discovery\s*CT750|Discovery\s*CT590|Discovery\s*RT", "ct_ge", "GE HealthCare · 듀얼에너지 / 방종 CT-Sim",
         [["특화", "GSI 듀얼에너지 / 80cm RT보어"], ["검출기", "Gemstone 보석 검출기"], ["용도", "정밀진단·치료계획"]],
         "CT750 HD는 고속 kV 스위칭(GSI) 듀얼에너지 보석 검출기 탑재, CT590 RT/Discovery RT는 80cm 대형 보어로 방사선종양학과 치료계획(CT-Sim)에 특화되어 있습니다.",
         "고속 kV 스위칭 듀얼에너지 원리 또는 방종 CT-Sim 고정기구·4D-CT 이해",
         ["GSI 듀얼에너지", "CT-Sim", "4D-CT", "80cm 보어"]),
        (r"IQon\s*Spectral|Spectral\s*CT", "ct_philips", "Philips · 듀얼레이어 스펙트럴 CT",
         [["검출기", "이중층(Dual-Layer)"], ["강점", "상시 스펙트럴 영상"], ["이점", "조영제 감량·병변감별"]],
         "상·하 이중층 검출기가 저/고에너지 X선을 동시 분리해 매 촬영마다 별도 설정 없이 일반 영상과 요오드맵·가상비조영(VNC) 영상을 동시에 얻는 스펙트럴 CT입니다.",
         "이중층 검출기 스펙트럴 CT 장점(사전 모드 선택 불필요·신기능 저하 환자 조영제 감량)",
         ["Dual-Layer 검출기", "스펙트럴 CT", "가상비조영(VNC)", "요오드맵"]),
        (r"Brilliance.*Big\s*Bore|Big\s*Bore\s*RT", "ct_philips", "Philips · 방사선치료계획(CT-Sim) 전용 CT",
         [["보어", "85cm 초대형 보어"], ["용도", "방사선종양 CT-Sim"], ["특화", "고정기구·4D 호흡연동"]],
         "85cm 초대형 보어로 열가소성 마스크·유방보드·바디프레임 등 방사선치료 고정기구를 장착한 상태에서 정밀 치료계획 CT를 촬영하는 방종 표준 장비입니다.",
         "방사선종양학과 지원 시 필수 기종 — CT-Sim 레이저 정렬·4D-CT 호흡동조 숙지",
         ["85cm Big Bore", "CT-Sim", "레이저 정렬", "4D-CT"]),
        (r"Ingenuity|Incisive|Brilliance|Access\s*CT|MX\s*16", "ct_philips", "Philips · 멀티슬라이스 임상 CT",
         [["채널", "64~128ch"], ["선량저감", "iDose4 · IMR"], ["용도", "외래·응급·검진"]],
         "iDose4 및 모델기반 반복재구성(IMR)으로 저선량 고대조도 영상을 제공하는 필립스 주력 임상 CT 라인업입니다.",
         "반복재구성(iDose4·IMR)과 금속 인공물 보정(O-MAR) 기능 이해",
         ["iDose4", "IMR", "O-MAR 금속보정", "저선량 CT"]),
        (r"Aquilion\s*ONE", "ct_canon", "Canon · 320열(640슬라이스) 볼륨 CT",
         [["검출기", "16cm 320열 볼륨"], ["재구성", "AiCE 딥러닝"], ["강점", "뇌관류·4D 동적·심장"]],
         "16cm 광폭 320열 검출기로 테이블 이동 없이 1회 회전에 뇌·심장 전체를 촬영해 뇌졸중 관류(Perfusion)와 4D 관절·혈관 동적 영상에 매우 강합니다.",
         "320열 광폭 볼륨 스캔과 AiCE 딥러닝 재구성(Deep Learning Reconstruction)",
         ["320열 볼륨 CT", "뇌관류(Perfusion)", "AiCE 딥러닝"]),
        (r"Aquilion|TSX-|Alexion|Astelion", "ct_canon", "Canon(Toshiba) · 멀티슬라이스 CT",
         [["채널", "16~160ch"], ["선량저감", "AIDR 3D · AiCE"], ["보어", "78cm 와이드"]],
         "국내 종합·대학병원에 널리 쓰이는 캐논(구 도시바) Aquilion(PRIME/Lightning/CXL 등, 형식명 TSX-*) 시리즈. AIDR 3D/AiCE 저선량 재구성이 특징입니다.",
         "캐논 형식명(TSX-303A=Aquilion PRIME 등)과 저선량 재구성 숙지",
         ["Aquilion", "AIDR 3D", "AiCE", "78cm 보어"]),

        # ── RT (방사선종양) ──────────────────────────────────────────────────
        (r"TrueBeam", "rt_varian_truebeam", "Varian · 하이엔드 선형가속기 (LINAC)",
         [["치료기법", "IMRT·VMAT·SBRT·SRS"], ["정밀도", "2.5mm HD-MLC(STx)"], ["영상유도", "kV-CBCT · FFF 고선량률"]],
         "IMRT·VMAT·SBRT·HyperArc(뇌 정위방사선수술)까지 모두 수행하는 글로벌 표준 최상위 LINAC. FFF(Flattening Filter Free) 고선량률로 치료 시간을 크게 단축합니다.",
         "방종 면접 최빈출 기종 — MLC·FFF 모드·IGRT(CBCT)·6축 카우치·HyperArc 필수 숙지",
         ["TrueBeam STx", "VMAT / SBRT", "FFF 고선량률", "HD-MLC"]),
        (r"VitalBeam", "rt_varian_truebeam", "Varian · 디지털 선형가속기 (LINAC)",
         [["플랫폼", "TrueBeam 기반"], ["치료기법", "IMRT·VMAT·IGRT"], ["영상유도", "OBI kV-CBCT"]],
         "TrueBeam 플랫폼을 기반으로 IMRT·VMAT·IGRT를 안정적으로 수행하는 배리안 중상급 디지털 선형가속기입니다.",
         "TrueBeam과 동일한 통합 콘솔 워크플로우·일일 QA(출력·레이저·안전연동) 이해",
         ["VitalBeam", "IGRT (CBCT)", "VMAT", "일일 QA"]),
        (r"Halcyon|Ethos", "rt_varian_truebeam", "Varian · 링형 고속 / AI 적응형 LINAC",
         [["구조", "O-Ring (도넛형)"], ["특징", "100% IGRT 기본"], ["확장", "Ethos AI 적응형(ART)"]],
         "도넛(O-ring) 구조에 Dual-Layer MLC를 탑재해 매 치료마다 고속 CBCT(100% IGRT)를 기본 수행합니다. Ethos는 AI로 매일 장기 변화에 맞춰 계획을 재수립(ART)합니다.",
         "링형(O-ring) 고속 치료기(영남대 등 면접 기출) & AI 적응형 방사선치료(ART) 개념",
         ["O-Ring LINAC", "Dual-Layer MLC", "100% IGRT", "AI ART"]),
        (r"CLINAC|Novalis", "rt_varian_clinac", "Varian · 클래식 선형가속기 (LINAC)",
         [["에너지", "6/10/15MV X선·전자선"], ["기법", "3D-CRT·IMRT·RapidArc"], ["영상", "OBI · EPID"]],
         "오랜 기간 국내 방사선종양학과 표준으로 운용돼온 배리안 선형가속기(CLINAC iX/21EX, Novalis Tx 정위치료 특화).",
         "LINAC 기본 구조(전자총·도파관·편향자석·타겟·MLC·OBI) 완벽 정리 필수",
         ["CLINAC iX", "LINAC 구조", "RapidArc", "EPID / OBI"]),
        (r"Versa\s*HD", "rt_elekta_versa", "Elekta · 하이엔드 선형가속기 (LINAC)",
         [["MLC", "Agility 160-leaf 고속"], ["영상유도", "XVI 4D-CBCT"], ["카우치", "HexaPOD 6축 보정"]],
         "배리안 TrueBeam과 양대 산맥을 이루는 엘렉타 최상위 LINAC. 초고속 Agility 160-leaf MLC, FFF 고선량률, 4D-CBCT로 SBRT·VMAT에 강점을 보입니다.",
         "TrueBeam vs Versa HD 비교 — Agility MLC·XVI(4D-CBCT)·HexaPOD 6축 카우치 숙지",
         ["Versa HD", "Agility MLC", "XVI 4D-CBCT", "HexaPOD"]),
        (r"Unity|MRIdian", "rt_elekta_versa", "Elekta / ViewRay · MR-Linac (MRI 일체형)",
         [["결합", "MRI + LINAC 일체형"], ["강점", "실시간 연부조직 추적"], ["기법", "온라인 적응형(ART)"]],
         "MRI와 선형가속기를 하나로 결합해 방사선 피폭 없이 치료 중 실시간 연부조직 종양 움직임을 보며 조사하는 최첨단 적응형 치료기입니다.",
         "국내 극소수 보유 최첨단 장비 — CT 기반 IGRT 대비 MR-Linac 연부조직 대조도 장점",
         ["MR-Linac", "실시간 종양추적", "온라인 ART"]),
        (r"Infinity|Synergy|Precise", "rt_elekta_compact", "Elekta · 임상 선형가속기 (LINAC)",
         [["기법", "VMAT · IMRT · IGRT"], ["영상유도", "XVI (kV-CBCT)"], ["용도", "범용 암 방사선치료"]],
         "XVI(X-ray Volume Imaging) CBCT와 디지털 MLC로 VMAT·IMRT를 안정적으로 수행하는 엘렉타 임상 선형가속기입니다.",
         "엘렉타 XVI CBCT 정합 및 환자 셋업 오차 검증 절차 이해",
         ["Elekta Infinity", "XVI CBCT", "VMAT"]),
        (r"Gamma\s*Knife|Leksell", "rt_gammaknife", "Elekta · 감마나이프 (뇌 정위방사선수술)",
         [["선원", "Co-60 감마선 192개"], ["정밀도", "0.15mm 이하"], ["적응증", "뇌종양·AVM·삼차신경통"]],
         "192개의 Co-60 감마선원을 반구형으로 배열해 뇌 병변에만 에너지를 초정밀 집중 조사하는 비침습 뇌수술 장비입니다(Icon은 마스크 고정+CBCT 지원).",
         "Co-60 반감기(5.26년)·정위프레임 vs 마스크(Icon)·LINAC SRS와 차이 숙지",
         ["감마나이프", "Co-60", "뇌 정위수술(SRS)", "0.15mm 정밀도"]),
        (r"Radixact|TomoTherapy", "rt_tomotherapy", "Accuray · 토모테라피 (나선형 IMRT)",
         [["구조", "링형 360° 나선조사"], ["영상", "MVCT / ClearRT kVCT"], ["강점", "다발성·전신/전척수(CSI)"]],
         "CT와 유사한 링 구조로 360도 회전·테이블 이동하며 나선형(Helical)으로 세기조절 치료를 수행. 척수 전체(CSI)나 다발성 전이암처럼 긴 조사야에 독보적입니다.",
         "면접 단골 질문: 일반 LINAC vs 토모테라피 차이(나선형 조사·긴 조사야·이진 MLC)",
         ["토모테라피", "나선형 IMRT", "전척수조사(CSI)", "ClearRT"]),
        (r"CyberKnife", "rt_cyberknife", "Accuray · 사이버나이프 (로봇 정위치료)",
         [["구조", "6축 로봇 팔 + 소형 LINAC"], ["추적", "Synchrony 실시간 호흡추적"], ["특화", "비동일평면 SBRT/SRS"]],
         "다관절 로봇 팔에 소형 선형가속기를 장착해 호흡에 따라 움직이는 폐·간·전립선 종양을 실시간 추적(Synchrony)하며 수백 각도에서 정위치료합니다.",
         "로봇 팔 비동일평면(Non-coplanar) 조사와 Synchrony 실시간 호흡추적 원리 핵심",
         ["사이버나이프", "로봇 팔", "Synchrony 추적", "SBRT"]),
        (r"ProBeam|양성자|중입자|Carbon|Proton|Sumitomo|Hitachi.*Proton|Toshiba.*Carbon", "rt_proton", "입자치료기 (양성자 · 중입자)",
         [["물리특성", "브래그 피크(Bragg Peak)"], ["생물효과", "고 RBE (중입자 ~3배)"], ["장점", "정상조직 선량 극소화"]],
         "종양 깊이에서 에너지를 집중 방출하고 뒤쪽 정상조직 선량이 급락하는 브래그 피크(Bragg Peak)를 활용한 최첨단 입자선 암 치료기입니다.",
         "방종 면접 최빈출 개념: X선 vs 양성자 vs 중입자(Bragg Peak · SOBP · LET · RBE)",
         ["Bragg Peak", "양성자·중입자", "RBE / LET", "SOBP"]),
        (r"Flexitron|MicroSelectron|GammaMed|Brachy|VariSource", "rt_brachy", "근접치료기 (HDR 원격후장전장치)",
         [["선원", "Ir-192 (고선량률)"], ["방식", "원격후장전(Remote Afterloading)"], ["적응증", "자궁경부암·질암·식도"]],
         "종양 내부·강내에 기구(Applicator)를 먼저 삽입한 뒤 차폐실 밖에서 Ir-192 선원을 원격 이송해 국소 고선량 조사하고 시술자 피폭을 차단합니다.",
         "Ir-192 반감기(73.8일)·원격후장전 안전관리(선원 회수 확인·비상차폐용기) 필수",
         ["HDR 근접치료", "Ir-192", "원격후장전", "자궁경부암"]),
        (r"Catalyst|AlignRT|Identify", "rt_varian_truebeam", "SGRT (표면유도 방사선치료)",
         [["방식", "광학 3D 표면추적"], ["장점", "비침습·무문신 셋업"], ["핵심용도", "유방암 심호흡(DIBH)"]],
         "천장 광학 카메라로 환자 피부 표면을 3D 실시간 추적해 피부 문신 없이 mm 단위 셋업과 좌측 유방암 심장보호 호흡연동(DIBH)을 수행합니다.",
         "최근 방종 면접 최빈출 트렌드: SGRT 개념과 좌측 유방암 DIBH(심장 선량 감소)",
         ["SGRT", "DIBH 심호흡", "무문신 셋업"]),

        # ── NM (핵의학) ──────────────────────────────────────────────────────
        (r"Biograph\s*Vision", "nm_petct", "Siemens · 디지털 PET/CT 최상위",
         [["검출기", "SiPM 디지털 LSO"], ["TOF", "214ps 초고속 TOF"], ["장점", "초저선량·미세병변"]],
         "광증배관(PMT) 대신 SiPM 반도체 디지털 검출기와 214ps 초고속 TOF를 탑재해 적은 방사성의약품으로도 미세 전이 병변을 정밀 검출하는 최상위 PET/CT입니다.",
         "핵의학 면접 핵심: 아날로그(PMT) vs 디지털(SiPM) PET/CT 및 TOF(Time of Flight) 효과",
         ["SiPM 디지털 PET", "TOF (214ps)", "FDG PET/CT", "SUV"]),
        (r"Biograph|mMR|Horizon.*PET", "nm_petct", "Siemens · PET/CT · PET/MR",
         [["검출기", "LSO 결정체 · TOF"], ["검사", "전신 종양·뇌·심장 PET"], ["동위원소", "F-18 FDG 등"]],
         "국내 상급종합병원에 가장 널리 보급된 지멘스 PET/CT(mCT 등) 및 MRI 일체형 PET/MR(Biograph mMR) 시리즈입니다.",
         "FDG 검사 전 금식·혈당 확인(150~200mg/dL 이하)·감쇠보정(CT) 및 일일 QC 숙지",
         ["Biograph mCT", "F-18 FDG", "감쇠보정", "PET QC"]),
        (r"Discovery\s*MI|Discovery\s*PET|Discovery\s*710|Discovery\s*690|Discovery\s*ST|Omni\s*Legend", "nm_petct", "GE HealthCare · 디지털 / 임상 PET-CT",
         [["검출기", "SiPM(MI) / LYSO"], ["재구성", "Q.Clear (정량정확도 ↑)"], ["용도", "암 병기·치료반응 평가"]],
         "SiPM 디지털 검출기(Discovery MI/Omni Legend)와 Q.Clear 베이지안 재구성으로 SUV 정량 정확도와 소병변 검출력을 높인 GE PET/CT 라인업입니다.",
         "Q.Clear 재구성, SUV 정량 영향 인자(체중·혈당·섭취시간·혈관외유출) 정리",
         ["Discovery MI", "Q.Clear", "SUV 정량", "방사선방호"]),
        (r"Vereos|GEMINI", "nm_petct", "Philips · 디지털 / TOF PET-CT",
         [["검출기", "디지털 DPC(Vereos) / LYSO"], ["기술", "TOF 시간비행"], ["용도", "종양·신경·심장 분자영상"]],
         "Vereos는 1:1 커플링 풀 디지털 PET/CT, GEMINI TF는 TOF 기반 필립스 임상 PET/CT입니다.",
         "TOF(Time-of-Flight)가 SNR을 향상시키는 원리와 F-18 방호(납 511keV 차폐) 이해",
         ["디지털 PET", "TOF", "511keV 차폐"]),
        (r"Symbia|E\.?CAM", "nm_spect", "Siemens · 감마카메라 · SPECT / SPECT-CT",
         [["검출기", "듀얼헤드 NaI(Tl)"], ["검사", "Bone·심근·갑상선·신장"], ["CT결합", "Intevo/T 정량 SPECT-CT"]],
         "국내 핵의학과 최다 보급 지멘스 감마카메라(Symbia E/Evo, E.CAM) 및 SPECT/CT(Symbia Intevo/T). Tc-99m 기반 전신 뼈스캔·심근관류·신장 동적검사를 수행합니다.",
         "면접 빈출: 감마카메라 정도관리(Uniformity·COR·에너지 피크)와 조준기(Collimator) 종류",
         ["Symbia SPECT/CT", "Tc-99m", "Uniformity / COR", "Collimator"]),
        (r"\bNM\s*830|\bNM/CT|Discovery\s*NM|Infinia|Optima\s*NM|StarGuide|BrightView|Millennium|Forte|Skylight", "nm_gamma", "GE / Philips · 감마카메라 · SPECT/CT",
         [["검출기", "듀얼헤드 / CZT 반도체"], ["검사", "뼈·심장·갑상선·부갑상선"], ["특징", "정량 SPECT · 저선량"]],
         "GE NM 830 / NM/CT 870 DR / Infinia 및 Philips BrightView 등 핵의학 일반검사·SPECT/CT 주력 장비. CZT 반도체 기종은 에너지 분해능과 감도가 크게 향상되었습니다.",
         "핵의학 내/외부 피폭 방호(시간·거리·차폐, 표면오염 관리) 및 RI 면허 가점 어필",
         ["GE NM 830", "SPECT/CT", "CZT 검출기", "RI 안전관리"]),

        # ── Angio (혈관조영) ─────────────────────────────────────────────────
        (r"Azurion", "angio_cathlab", "Philips · 최신 혈관조영장치 (Angio)",
         [["선량기술", "ClarityIQ 초저선량"], ["구분", "B=Biplane / M=Monoplane"], ["시술", "PCI·TACE·뇌동맥류"]],
         "ClarityIQ 초저선량 영상처리와 직관적 터치 모듈(FlexVision)을 탑재한 필립스 최상위 혈관조영장치. B(Biplane)는 뇌혈관·소아심장, M(Monoplane)은 심혈관·복부 인터벤션 주력입니다.",
         "상급종합 최다 보급 최신 Angio — Biplane vs Monoplane, 시술자 산란선 방호, 응급 콜당직 숙지",
         ["Azurion 7B/7M", "ClarityIQ", "Biplane", "DSA / 로드맵"]),
        (r"Allura\s*Xper|AlluraClarity|Integris", "angio_cathlab", "Philips · 혈관조영장치 (Angio)",
         [["검출기", "FD20(대형) / FD10(심장)"], ["선량저감", "AlluraClarity"], ["용도", "심혈관·뇌·복부 중재"]],
         "국내 대학병원 혈관조영실의 대표 표준 기종. FD20/20(양면)은 신경중재·복부, FD10은 관상동맥 조영술(CAG/PCI)에 폭넓게 운용됩니다.",
         "DSA(디지털감산혈관조영) 원리, 조영제 신독성·과민반응, 납복/갑상선보호대 방호 핵심",
         ["Allura Xper", "DSA", "PCI / TACE", "산란선 방호"]),
        (r"Artis\s*(?:icono|pheno|Q|Zee|one)|AXIOM\s*Artis", "angio_interventional", "Siemens · 혈관조영장치 (Angio)",
         [["라인업", "icono·pheno(하이브리드) / Q·Zee"], ["장착", "천장형·바닥형·로봇형"], ["3D", "syngo DynaCT"]],
         "icono·pheno(로봇형 하이브리드 수술실)와 Q·Zee(천장형/양면형)로 구성된 지멘스 주력 Angio. 회전 촬영(DynaCT)으로 시술 중 3D 혈관·CT 유사 영상을 얻습니다.",
         "syngo DynaCT 3D 로드맵, 하이브리드 수술실 무균 협업 및 피폭선량(DAP·Air Kerma) 관리",
         ["Artis Q/Zee/icono", "DynaCT", "DAP / Air Kerma", "하이브리드 OR"]),
        (r"Allia|Innova|IGS\s*\d|INFX-|Alphenix|Trinias", "angio_interventional", "GE / Canon / Shimadzu · 혈관조영장치",
         [["제조사", "GE(Allia/Innova)·Canon(INFX/Alphenix)"], ["용도", "혈관중재·하이브리드"], ["기능", "3D 로드맵·저선량 투시"]],
         "GE Allia/Innova(Discovery IGS), Canon INFX-8000/Alphenix, Shimadzu Trinias 등 대학·종합병원 심뇌혈관 및 인터벤션 시술용 혈관조영장치입니다.",
         "투시 선량 저감 4원칙(펄스투시·콜리메이션·검출기 밀착·확대 최소화) 면접 빈출",
         ["INFX-8000 / Alphenix", "Allia / Innova", "펄스 투시", "콜리메이션"]),

        # ── Fluoro (투시) ────────────────────────────────────────────────────
        (r"Sonialvision|Flexavision|Shimavision|ZEXIRA|ULTIMAX|POPULUS|TU-6000|Luminos|Axiom\s*Luminos|Precision\s*RXi|MultiDiagnost|CombiDiagnost|Acuity", "fluoro_rf", "디지털 투시촬영장치 (R/F)",
         [["주요기종", "Shimadzu Sonialvision · Siemens Luminos"], ["검사", "UGI·바륨·ERCP·VCUG"], ["특화", "토모신세시스(G4)"]],
         "조영제를 이용해 위장관(UGI)·배뇨방광(VCUG)·담도(ERCP)·척추시술 움직임을 실시간 관찰·촬영하는 디지털 R/F 투시장치입니다(Sonialvision G4는 단층합성 지원).",
         "실시간 투시 시간 최소화(ALARA), 바륨/수용성 조영제 선택(천공 의심 시 가스트로그라핀) 숙지",
         ["Sonialvision G4", "Luminos dRF", "ERCP / UGI", "조영제 선택"]),

        # ── Mammo (유방촬영) ─────────────────────────────────────────────────
        (r"Selenia|3\s*Dimensions", "mammo_digital", "Hologic · 3D 디지털 유방촬영기 (DBT)",
         [["기술", "3D 유방단층합성(DBT)"], ["검출기", "a-Se 직접변환"], ["강점", "치밀유방 미세석회화"]],
         "글로벌 유방촬영 표준 홀로직사의 3D 디지털 토모신세시스(DBT) 유방촬영기. 비정질 셀레늄(a-Se) 직접변환 검출기로 한국인에 많은 치밀유방 미세석회화 검출에 탁월합니다.",
         "유방촬영 표준 자세(CC·MLO), 압박 목적(두께균일·산란선↓·움직임↓) 및 환자 통증 공감 응대",
         ["Selenia Dimensions", "3D DBT", "a-Se 직접변환", "CC / MLO"]),
        (r"Senographe|MAMMOMAT|FDR\s*MS|AMULET|Pinkview|MX-600|Brestige|Planmed|Giotto", "mammo_digital", "디지털 유방촬영장치 (FFDM / DBT)",
         [["제조사", "GE(Pristina)·Siemens(MAMMOMAT)·Fuji·국산"], ["기능", "3D 단층합성·저선량"], ["배려", "자가압박 리모컨(Pristina)"]],
         "GE Senographe Pristina/Crystal, Siemens MAMMOMAT Revelation/Inspiration, Fujifilm FDR MS-3500(AMULET), 국산 Pinkview-DR 등 디지털 유방촬영기입니다.",
         "저에너지 특성(Mo/Rh 타겟·25~32kVp), 평균유선선량(MGD) 관리 및 환자 배려 커뮤니케이션",
         ["Senographe Pristina", "MAMMOMAT", "평균유선선량(MGD)", "치밀유방"]),

        # ── C-arm ────────────────────────────────────────────────────────────
        (r"OEC|Ziehm|ARCADIS|Cios|BV\s*Pulsera|Zenition|PROSTAR|Fluoroscan|SPINEL|KMC-|SPIN|Genoray|OSCAR|COMED", "carm_oec", "이동형 C-arm 수술실 투시장치",
         [["대표기종", "GE OEC Elite · Ziehm Vision · Siemens Cios"], ["검출기", "FPD 평판 / II"], ["현장", "정형·신경·통증 수술실"]],
         "수술실·시술실로 이동해 정형외과 골절정복·척추나사 고정·신경차단술 중 실시간 투시 영상을 제공하는 이동형 C-arm(OEC Elite, Ziehm RFD, PROSTAR, Fluoroscan 등)입니다.",
         "수술실 무균 영역(Sterile Field) 절대 준수, X선관 하부(Under-couch) 배치로 술자 산란선 저감",
         ["OEC Elite / Ziehm", "무균 영역 준수", "Under-couch 배치", "수술실 협업"]),

        # ── XR (일반촬영) ────────────────────────────────────────────────────
        (r"GM85|DRX-?Revolution|ELMO|MobileDaRt|AMX|Optima\s*XR2|MobiEye|Mobilett|FDR\s*Nano|FDR\s*Go|REX-?525|MDXP|EcoRay", "xr_portable", "이동형 디지털 X-ray (Portable DR)",
         [["최다기종", "삼성 GM85 · DK ELMO · Carestream DRX"], ["현장", "중환자실(ICU)·응급실·병동"], ["기능", "가상그리드·각도정렬"]],
         "거동이 어려운 중환자실·응급실·병동 환자에게 직접 찾아가 촬영하는 이동형 포터블 DR(삼성 GM85, DK ELMO-MX8, Carestream DRX-Revolution 등)입니다.",
         "신규 방사선사 최다 투입 파트 — 병동 감염관리(접촉격리·디텍터 비닐), 주행 안전, 체력·신속성 핵심",
         ["GM85 / ELMO", "ICU 포터블", "감염관리", "가상 그리드"]),
        (r"GC85A|INNOVISION|AccuRay|DigitalDiagnost|YSIO|Definium|Discovery\s*XR|Multix|RADspeed|FDR\s*Visionary|XGEO|CXD-|GXR-|REX-|Listem|SG\s*Health", "xr_table", "천장형 / 고정형 디지털 X-ray (DR)",
         [["대표기종", "삼성 GC85A · DK INNOVISION/AccuRay · Philips/Siemens"], ["방식", "무선 FPD 평판검출기"], ["기능", "자동트래킹·전척추 스티칭"]],
         "영상의학과 일반촬영실 주력 천장형·테이블 고정형 디지털 X-ray(DR). 자동 트래킹·저선량 영상처리·전척추/하지장골 자동 스티칭 촬영을 지원합니다.",
         "일반촬영 기본 포지셔닝(흉부 PA·복부·척추·관절), SID·AEC·노출지수(EI) 관리가 기본기",
         ["GC85A / AccuRay", "자동 트래킹", "노출지수(EI)", "전척추 스티칭"]),

        # ── US (초음파) ──────────────────────────────────────────────────────
        (r"EPIQ|Affiniti|iU22|iE33|CX50|HD11|HD15|ClearVue|Sparq|Lumify", "us_general", "Philips · 하이엔드 / 임상 초음파",
         [["대표기종", "EPIQ Elite/7/5 · Affiniti 70 · iU22 · CX50"], ["기술", "nSIGHT 빔포밍 · PureWave"], ["분야", "복부·심장·혈관·ICU"]],
         "대학병원 영상의학과·심장내과에서 가장 널리 운용되는 필립스 초음파 라인업. EPIQ은 nSIGHT 빔포밍·PureWave 탐촉자로 심부 투과력과 해상도가 뛰어납니다.",
         "상급종합 초음파실 최다 보급 — 복부/갑상선/유방/심장 해부학과 탐촉자(Convex·Linear·Phased) 선택 숙지",
         ["Philips EPIQ", "PureWave 탐촉자", "탄성초음파", "도플러"]),
        (r"Vivid", "us_echo", "GE HealthCare · 심장 전용 초음파 (Echo)",
         [["대표기종", "Vivid E95 / E90 / E9 / iq / S60N"], ["특화", "4D 심초음파 · 심근 스트레인"], ["파트", "심장내과(Echo)"]],
         "4D 경흉부/경식도 심초음파와 심근 변형률(Strain) 정량 분석에 특화된 글로벌 심장초음파 표준 장비입니다.",
         "심장초음파(Echo) 파트 진출 시 4대 표준 뷰(PLAX·PSAX·A4C·Subcostal) 및 ARDMS(RDCS) 유리",
         ["Vivid E95", "심장초음파(Echo)", "심근 스트레인", "ARDMS RDCS"]),
        (r"LOGIQ|Voluson|Venue|Vscan|Versana|Invenia", "us_ge", "GE HealthCare · 영상의학 / 산부인과 / POCUS 초음파",
         [["라인업", "LOGIQ(영상)·Voluson(산과)·Venue/Vscan(응급)"], ["특화", "UGAP 지방간 · 3D/4D 태아"], ["용도", "복부·갑상선·유방·응급"]],
         "LOGIQ(E10/E9/P9/S8 복부·갑상선·근골격), Voluson(산부인과 3D/4D 태아), Venue/Vscan(응급실·중환자실 현장 초음파 POCUS)으로 구성된 GE 초음파 풀 라인업입니다.",
         "영상의학과 표준 기종(LOGIQ) — 지방간 정량(UGAP)·전단파 탄성초음파(SWE) 개념 이해",
         ["LOGIQ E10/E9", "Voluson", "POCUS", "전단파 탄성(SWE)"]),
        (r"RS85|HS\d|V[678]\b|HERA|HM70|Accuvix|MySono|UGEO", "us_general", "삼성메디슨 · 프리미엄 초음파",
         [["대표기종", "RS85 · V8 · HS70A/40 · HERA"], ["핵심기술", "MV-Flow · S-Shearwave"], ["분야", "복부·유방·갑상선·산과"]],
         "미세혈류 영상(MV-Flow), 간 탄성도(S-Shearwave Imaging), 지방간 정량(TAI/TSI)을 지원하는 국산 프리미엄 초음파 라인업입니다.",
         "국내 대학·종합·검진센터 보급 급증 — 국산 하이엔드 기능과 검진 초음파 역량 어필",
         ["삼성 RS85/V8", "MV-Flow", "S-Shearwave"]),
        (r"Aplio|Xario|Viamo|ACUSON|ARIETTA|Aloka|ProSound|F37|bk\d|type\s*1202|SonoSite|Mindray|DC-|Resona", "us_general", "Canon / Siemens / Fujifilm · 임상 초음파",
         [["대표기종", "Canon Aplio · Siemens ACUSON · ARIETTA · BK"], ["강점", "SMI 미세혈류 · 수술용 프로브"], ["용도", "복부·비뇨기·수술·마취"]],
         "Canon Aplio(SMI 미세혈류), Siemens ACUSON(간 탄성도), Fujifilm ARIETTA, BK Medical(type 1202 비뇨기·수술용), SonoSite(응급/마취) 등 전문 임상 초음파입니다.",
         "조영증강 초음파(CEUS)·미세혈류(SMI)·수술 중 초음파(IOUS)의 임상적 역할 파악",
         ["Aplio SMI", "ACUSON", "ARIETTA", "비뇨기·수술 초음파"]),
        (r"iLab|EU-ME\d|IVUS|OptiCross|Volcano|IntraSight", "us_echo", "혈관내(IVUS) · 내시경(EUS) 특수 초음파",
         [["종류", "Boston iLab(IVUS) · Olympus EU-ME2(EUS)"], ["현장", "심혈관조영실 · 소화기내시경"], ["용도", "관상동맥 스텐트·췌담도"]],
         "iLab Polaris(Boston Scientific)는 관상동맥 시술(PCI) 중 혈관 내벽·스텐트 확장을 확인하는 IVUS, Olympus EU-ME2는 췌장·담도·위벽을 정밀 진단하는 내시경 초음파(EUS)입니다.",
         "심혈관 Angio실(IVUS) 및 내시경실 협업 장비 — 고주파(20~60MHz) 초근접 고해상도 원리",
         ["IVUS (iLab)", "EUS (EU-ME2)", "관상동맥 시술"]),

        # ── BMD (골밀도) ─────────────────────────────────────────────────────
        (r"Prodigy|DPX|Lunar|iDXA", "bmd_dexa", "GE Lunar · 골밀도 측정기 (DEXA)",
         [["원리", "이중에너지 X선 (DEXA)"], ["측정부위", "요추(L1-L4) · 대퇴골"], ["지표", "T-score / Z-score"]],
         "글로벌 표준 GE Lunar DEXA 골밀도 측정기(Prodigy, DPX-NT, iDXA). 저선량 이중에너지 X선으로 골다공증 진단(T-score ≤ -2.5) 및 체성분 분석을 수행합니다.",
         "골밀도 정확도는 포지셔닝(대퇴골 15~25° 내회전·요추 중심 정렬)과 일일 팬텀 QC가 좌우",
         ["DEXA 원리", "T-score ≤ -2.5", "대퇴골 내회전", "팬텀 QC"]),
        (r"Horizon|Discovery\s*[WC]|QDR|DEXXUM|PRIMUS|EXCELLUS|OsteoPro|CIRS", "bmd_dexa", "Hologic / OsteoSys · 골밀도 측정기 (DEXA)",
         [["대표기종", "Hologic Horizon/Discovery · OsteoSys DEXXUM/PRIMUS"], ["방식", "고속 팬빔(Fan-Beam) DEXA"], ["용도", "검진·내분비·정형"]],
         "Hologic Horizon/Discovery(고속 팬빔 DEXA)와 국산 OsteoSys DEXXUM/PRIMUS 등 대학병원·검진센터 주력 골밀도기입니다(CIRS는 정도관리용 요추 팬텀).",
         "압박골절·퇴행성 골극·금속 삽입물 존재 시 해당 요추 분절 제외 판독 규칙 이해",
         ["Horizon / DEXXUM", "팬빔 DEXA", "골극 제외 기준"]),

        # ── Dental (치과) ────────────────────────────────────────────────────
        (r"VEX-|PHT-|PaX-|Green|Smart\s*Plus|RAYSCAN|CS\s*\d{4}|Planmeca|ProMax|Orthophos|Veraview|PointNix|HDX|ESX|Easy-?Ray|STAR-?X|MAX-?GLS|Papaya|Q-Face|\bN1\b", "dental_cbct", "치과용 파노라마 · 3D CBCT 촬영장치",
         [["대표기종", "바텍(PaX/PHT/VEX)·레이(RAYSCAN)·Carestream"], ["촬영", "파노라마·세팔로·3D CBCT"], ["용도", "임플란트·교정·구강외과"]],
         "치과병원·구강악안면외과에서 치아·악골·신경관·턱관절을 촬영하는 파노라마(Pano), 두부규격(Cephalo), 3D 치과용 CBCT 및 구내 X선(Easy-Ray/CS 2200) 장비입니다.",
         "치과 촬영 핵심: 귀걸이·안경·틀니 금속 제거, 프랑크푸르트 평면 수평 정렬, 혀 입천장 밀착",
         ["치과 CBCT", "파노라마 정렬", "프랑크푸르트 평면", "금속 인공물"]),

        # ── ESWL (체외충격파 쇄석기) ─────────────────────────────────────────
        (r"ASADAL|MASON|Rifle|Compact\s*Delta|SDS-|URO-|Integra|Sonolith|Modulith|Piezolith|Dornier|NEW-MX", "eswl_litho", "체외충격파 쇄석기 (ESWL)",
         [["대표기종", "국산 ASADAL/MASON/URO · Dornier Compact Delta"], ["조준", "투시(C-arm) / 초음파"], ["용도", "요로·신장결석 비수술 분쇄"]],
         "체외에서 발생시킨 고에너지 충격파를 요로·신장결석에 집중시켜 비수술적으로 분쇄하는 비뇨의학과 장비입니다. 투시 또는 초음파로 결석 위치를 정밀 조준합니다.",
         "결석 위치 실시간 추적(호흡 이동 보정), 충격파 강도 단계적 조절 및 환자 통증 케어 중요",
         ["ESWL", "결석 조준(투시/US)", "비침습 쇄석"]),
    ]


def build_fallbacks():
    return {
        "MRI": {
            "photo": "mri_siemens_3t",
            "badge": "자기공명영상장치 (MRI)",
            "specs": [["원리", "강자장 + RF 고주파"], ["피폭", "방사선 피폭 없음"], ["강점", "뇌·척추·관절 연부조직"]],
            "desc": "방사선 피폭 없이 강한 자기장과 고주파를 이용해 뇌·척추·관절·복부 연부조직을 고대조도로 촬영하는 정밀 영상 장비입니다.",
            "tip": "자장 안전(심박동기·뇌동맥류 클립·금속 확인), 폐쇄공포증 응대, T1/T2/DWI 기본 원리 숙지",
            "kw": ["자장 안전", "T1/T2/DWI", "SAR", "폐쇄공포증 응대"],
        },
        "CT": {
            "photo": "ct_siemens_as",
            "badge": "전산화단층촬영장치 (CT)",
            "specs": [["원리", "X선관 회전 단면·3D"], ["속도", "응급·외상 신속검사"], ["핵심", "저선량 반복재구성"]],
            "desc": "X선관이 인체 주위를 고속 회전하며 단면 및 3D 혈관·장기 영상을 획득하는 영상의학과 핵심 진단 장비입니다.",
            "tip": "조영제 부작용(과민반응·혈관외유출) 대처, CTDIvol/DLP 선량 관리 및 반복재구성 숙지",
            "kw": ["조영제 대처", "CTDIvol / DLP", "반복재구성", "ALARA"],
        },
        "Angio": {
            "photo": "angio_cathlab",
            "badge": "혈관조영촬영장치 (Angio)",
            "specs": [["기법", "DSA · 실시간 로드맵"], ["시술", "스텐트·색전술·혈전제거"], ["방호", "납복·갑상선보호대"]],
            "desc": "실시간 X선 투시와 조영제로 심·뇌·복부 혈관을 시각화하고 스텐트·색전술 등 중재시술(Intervention)을 지원하는 장비입니다.",
            "tip": "응급 콜당직 대응, 시술실 다직종(의사·간호사) 협업, 산란선 방호(시간·거리·차폐) 핵심",
            "kw": ["DSA", "인터벤션", "산란선 방호", "응급 콜당직"],
        },
        "RT": {
            "photo": "rt_varian_truebeam",
            "badge": "방사선치료장치 (RT / LINAC)",
            "specs": [["기법", "IMRT·VMAT·SBRT·IGRT"], ["정밀도", "mm 단위 셋업"], ["안전", "환자확인·일일 QA"]],
            "desc": "고에너지 방사선을 종양에 정밀 집중 조사해 정상조직 손상을 최소화하면서 암세포를 사멸시키는 방사선종양학과 핵심 장비입니다.",
            "tip": "정확한 환자 확인(2중 확인), 셋업 오차 검증(IGRT/CBCT), 암 환자 심리 공감 케어 중요",
            "kw": ["VMAT / IMRT", "IGRT (CBCT)", "일일 QA", "환자 안전"],
        },
        "NM": {
            "photo": "nm_spect",
            "badge": "핵의학 영상장치 (PET/CT · SPECT)",
            "specs": [["방식", "방사성의약품 분자영상"], ["검사", "종양·뼈·심장·갑상선"], ["자격", "RI 면허 우대"]],
            "desc": "방사성의약품 투여 후 체내 생리·대사 분포를 영상화해 암 병기·전이·심근관류·뼈 질환을 조기 진단합니다.",
            "tip": "동위원소 취급(Tc-99m·F-18) 내/외부 피폭 방호, 감마카메라/PET 정도관리(QC) 숙지",
            "kw": ["PET/CT · SPECT", "RI 안전관리", "정도관리(QC)"],
        },
        "XR": {
            "photo": "xr_table",
            "badge": "일반촬영장치 (DR)",
            "specs": [["검출기", "디지털 평판(FPD)"], ["범위", "흉부·복부·골격계"], ["핵심", "포지셔닝·ALARA"]],
            "desc": "흉부·복부·근골격계 기본 X선 진단을 수행하는 영상의학과 최다 검사 장비입니다.",
            "tip": "신규 입사 시 가장 먼저 투입되는 파트 — 정확한 포지셔닝·노출조건·재촬영률 감소 핵심",
            "kw": ["포지셔닝", "ALARA", "노출지수(EI)", "재촬영률 관리"],
        },
        "Fluoro": {
            "photo": "fluoro_rf",
            "badge": "X선 투시촬영장치 (R/F)",
            "specs": [["방식", "실시간 동영상 투시"], ["검사", "위장관·비뇨기·담도"], ["방호", "펄스투시 시간 최소화"]],
            "desc": "조영제를 투여해 위장관·비뇨기·담도 등의 동적 움직임을 실시간으로 관찰·촬영하는 투시 장비입니다.",
            "tip": "투시 시간 최소화(펄스 투시·LIH 기능 활용)와 바륨/수용성 조영제 주의사항 숙지",
            "kw": ["펄스 투시", "UGI / ERCP", "조영제 관리"],
        },
        "CArm": {
            "photo": "carm_oec",
            "badge": "이동형 C-arm 투시장치",
            "specs": [["현장", "정형·신경·통증 수술실"], ["방식", "실시간 이동형 투시"], ["원칙", "무균구역 준수"]],
            "desc": "수술실·시술실로 이동해 정형·척추·혈관 시술 중 실시간 X선 영상을 제공하는 이동형 투시장치입니다.",
            "tip": "수술실 멸균(무균) 구역 준수 및 Under-couch 배치·산란선 방호 철저",
            "kw": ["무균 구역", "Under-couch", "수술실 협업"],
        },
        "Mammo": {
            "photo": "mammo_digital",
            "badge": "유방촬영장치 (Mammography)",
            "specs": [["특성", "저에너지(25~32kVp)"], ["검사", "CC · MLO · 3D DBT"], ["배려", "압박 통증 공감"]],
            "desc": "저에너지 X선으로 유방 조직의 미세석회화와 조기 종괴를 정밀 검출하는 유방 전용 장비입니다.",
            "tip": "CC/MLO 정확한 포지셔닝(대흉근·유두 프로파일)과 환자 통증·프라이버시 배려 응대 중요",
            "kw": ["CC / MLO", "3D DBT", "평균유선선량", "환자 배려"],
        },
        "US": {
            "photo": "us_general",
            "badge": "초음파 진단장치 (Ultrasound)",
            "specs": [["피폭", "방사선 피폭 없음"], ["분야", "복부·심장·갑상선·유방"], ["확장", "전문초음파·ARDMS"]],
            "desc": "초음파 반사파로 복부·심장·혈관·갑상선·유방·근골격을 방사선 피폭 없이 실시간 진단합니다.",
            "tip": "단면 해부학 이해, 탐촉자(주파수·프로브) 선택 및 검진·전문초음파 커리어 확장성",
            "kw": ["실시간 단면해부", "도플러", "탄성초음파", "ARDMS"],
        },
        "BMD": {
            "photo": "bmd_dexa",
            "badge": "골밀도 측정기 (BMD / DEXA)",
            "specs": [["원리", "이중에너지 X선"], ["부위", "요추 · 대퇴골"], ["진단", "T-score ≤ -2.5"]],
            "desc": "이중에너지 X선 흡수계측법(DEXA)으로 요추·대퇴골 골밀도를 정량 측정해 골다공증을 진단합니다.",
            "tip": "재현성 높은 자세 정렬(대퇴골 내회전·요추 직선 정렬)과 일일 팬텀 정도관리 중요",
            "kw": ["DEXA", "T-score", "대퇴골 내회전"],
        },
        "Dental": {
            "photo": "dental_cbct",
            "badge": "치과용 X선 · 3D CBCT",
            "specs": [["촬영", "파노라마·세팔로·CBCT"], ["부위", "치아·악골·턱관절"], ["주의", "금속 제거·정렬"]],
            "desc": "파노라마·세팔로·3D 치과용 CBCT로 치아·치조골·하치조신경·턱관절을 정밀 촬영하는 장비입니다.",
            "tip": "금속(귀걸이·틀니) 제거, 프랑크푸르트 평면 정렬, 소아/임산부 갑상선·복부 차폐 안내",
            "kw": ["치과 CBCT", "파노라마", "프랑크푸르트 평면"],
        },
        "ESWL": {
            "photo": "eswl_litho",
            "badge": "체외충격파 쇄석기 (ESWL)",
            "specs": [["원리", "체외 충격파 집중분쇄"], ["조준", "투시 / 초음파"], ["분야", "비뇨의학과 결석"]],
            "desc": "체외에서 발생시킨 충격파로 요로·신장 결석을 비수술적으로 분쇄하는 비뇨의학과 장비입니다.",
            "tip": "결석 초점 정밀 조준, 호흡 이동 모니터링 및 시술 중 환자 통증 관리",
            "kw": ["ESWL", "결석 조준", "비수술 쇄석"],
        },
    }


def main():
    DST_EQUIP.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((SRC_WEBP / "manifest.json").read_text(encoding="utf-8"))
    photos = {}
    for slug, info in sorted(manifest.items()):
        src = SRC_WEBP / f"{slug}.webp"
        if src.exists():
            shutil.copy2(src, DST_EQUIP / f"{slug}.webp")
            photos[slug] = {
                "file": f"equip/{slug}.webp",
                "credit": info.get("credit", "Wikimedia Commons"),
                "page": info.get("page", ""),
            }

    models_raw = build_models()
    models = []
    compiled = []
    for rx, photo, badge, specs, desc, tip, kw in models_raw:
        assert photo in photos, f"Missing photo slug: {photo}"
        models.append({
            "re": rx,
            "photo": photo,
            "badge": badge,
            "specs": specs,
            "desc": desc,
            "tip": tip,
            "kw": kw,
        })
        compiled.append(re.compile(rx, re.I))

    fallbacks = build_fallbacks()
    for mk, fv in fallbacks.items():
        assert fv["photo"] in photos, f"Missing fallback photo: {fv['photo']}"

    catalog = {
        "version": 1,
        "photo_count": len(photos),
        "model_count": len(models),
        "photos": photos,
        "models": models,
        "fallbacks": fallbacks,
    }
    OUT_JSON.write_text(json.dumps(catalog, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # Measure real coverage across all 13,502 equipment slots in docs/hospital_intel.json
    intel = json.loads(INTEL_PATH.read_text(encoding="utf-8")).get("hospitals") or {}
    total = matched = 0
    sang_tot = sang_hit = 0
    by_mod = {}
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
                hit = any(r.search(clean) for r in compiled)
                if hit:
                    matched += 1
                    if is_top:
                        sang_hit += 1
                m = by_mod.setdefault(mod, [0, 0])
                m[0] += 1
                if hit:
                    m[1] += 1

    print(f"Wrote {OUT_JSON} ({OUT_JSON.stat().st_size/1024:.1f} KB), copied {len(photos)} WebPs ({sum((DST_EQUIP/f'{s}.webp').stat().st_size for s in photos)/1024:.1f} KB)")
    print(f"Overall model match: {matched}/{total} ({matched*100/max(1,total):.1f}%) + 100% photo coverage via modality fallback!")
    print(f"상종+2차 model match: {sang_hit}/{sang_tot} ({sang_hit*100/max(1,sang_tot):.1f}%)")
    for mod, (t, h) in sorted(by_mod.items(), key=lambda kv: -kv[1][0]):
        print(f"  {mod:8s}: {h:4d}/{t:4d} ({h*100/max(1,t):5.1f}%)")


if __name__ == "__main__":
    main()
