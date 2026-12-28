#!/usr/bin/env python3
"""
Calibrate document-screening pass probability parameters for all hospitals
in docs/hospital_intel.json using:
  - Inverse Mills Ratio (IMR) survivor-bias correction from spec_aggregates.json
    and tier-level screening pass rates (no 96:18 naive intercept)
  - Empirical Bayes shrinkage of individual samples in data/spec_samples.csv
  - Structural rules from docs/hospital_intel.json (official TOEIC cutoffs,
    pass_fail_screen regime for written-exam public/national hospitals,
    3-year single-degree penalty at Asan/Samsung regular track,
    elevated experience weight at Korea Univ / CMC / CAU Gwangmyeong,
    kuksi_weight > 0 for the 11 kuksi-reflecting hospitals)

Outputs parameter-only JSON to docs/sim_params.json and runs the 5 asserts.
"""

from __future__ import annotations

import csv
import json
import math
import re
import sys
from pathlib import Path
from statistics import NormalDist

ROOT = Path(__file__).resolve().parent.parent
SAMPLES_CSV = ROOT / "data" / "spec_samples.csv"
MIN_SHRINK_N = 5  # 병원별 표본 보정에 필요한 최소 표본 수
AGGREGATES_JSON = ROOT / "data" / "spec_aggregates.json"
INTEL_JSON = ROOT / "docs" / "hospital_intel.json"
OUT_JSON = ROOT / "docs" / "sim_params.json"

NORM = NormalDist(0.0, 1.0)

# Global reference scale & correlation
REF_GPA = 4.00
SIGMA_GPA = 0.28
REF_TOEIC = 800.0
SIGMA_TOEIC = 95.0
RHO_GE = 0.35

# Cohort/parameter uncertainty (with GPA-TOEIC correlation rho=0.35) & non-quant noise
SIGMA_COHORT = 0.25
DEFAULT_SIGMA_NOISE = 0.85

# Experience tier multipliers
EXP_TIER_MULT = {
    "무경력": 0.0,
    "대병계약": 1.00,
    "종병": 0.72,
    "로컬·검진": 0.42,
    "로컬": 0.42,
    "검진": 0.42,
    "기타": 0.35,
    "미상": 0.65,
}

CAPITAL_REGIONS = {"서울", "경기", "인천"}

BIG5_TOP = {"삼성서울병원", "서울아산병원"}
BIG5_OTHER = {"세브란스병원", "서울대학교병원", "가톨릭대학교 서울성모병원"}

EXP_HEAVY_PREFIXES = (
    "고려대학교",
    "가톨릭대학교",
    "중앙대학교광명병원",
)

# Tier/stratum priors: (mu_gpa_0, mu_toeic_0, pass_rate_p, w_gpa_raw, w_toeic_raw, sigma_noise, track_contract_offset)
STRATUM_PRIORS = {
    "big5_top":           (3.96, 780.0, 0.22, 0.68, 0.32, 0.82, -0.50),
    "big5_other":         (3.92, 760.0, 0.32, 0.64, 0.36, 0.85, -0.50),
    "metro_tertiary":     (3.90, 755.0, 0.34, 0.62, 0.38, 0.85, -0.52),
    "regional_tertiary":  (3.84, 720.0, 0.50, 0.60, 0.40, 0.85, -0.55),
    "metro_secondary":    (3.82, 725.0, 0.44, 0.58, 0.42, 0.88, -0.55),
    "regional_secondary": (3.76, 690.0, 0.58, 0.58, 0.42, 0.88, -0.55),
    "public":             (3.75, 700.0, 0.72, 0.45, 0.55, 0.75, -0.30),
    "general":            (3.65, 650.0, 0.68, 0.55, 0.45, 0.90, -0.45),
    "checkup":            (3.68, 660.0, 0.65, 0.55, 0.45, 0.90, -0.45),
}


def norm_weights(wg_raw: float, we_raw: float, rho: float = RHO_GE) -> tuple[float, float]:
    """Normalize (w_gpa, w_toeic) so Var(Q) = 1 under Corr(G, E) = rho."""
    sd_q = math.sqrt(wg_raw * wg_raw + we_raw * we_raw + 2.0 * rho * wg_raw * we_raw)
    return wg_raw / sd_q, we_raw / sd_q


def quant_score(gpa: float, toeic: float, wg: float, we: float) -> float:
    return wg * ((gpa - REF_GPA) / SIGMA_GPA) + we * ((toeic - REF_TOEIC) / SIGMA_TOEIC)


def exp_value(exp_months: float, exp_tier: str) -> float:
    """Diminishing-returns experience score normalized so 24m 대병계약 = 1.0."""
    if exp_months <= 0 or exp_tier == "무경력":
        return 0.0
    mult = EXP_TIER_MULT.get(exp_tier, 0.5)
    # 12m -> 0.58, 24m -> 1.00, 36m -> 1.25, 48m+ -> capped ~1.40
    m = min(float(exp_months), 60.0)
    raw = math.log1p(m / 12.0) / math.log1p(2.0)
    return mult * min(raw, 1.45)


def imr(z: float) -> float:
    """Inverse Mills Ratio lambda(z) = phi(z) / (1 - Phi(z))."""
    sf = max(1.0 - NORM.cdf(z), 1e-9)
    return NORM.pdf(z) / sf


def imr_lower(z: float) -> float:
    """Lower-tail Inverse Mills Ratio phi(z) / Phi(z) for S < c."""
    cdf = max(NORM.cdf(z), 1e-9)
    return NORM.pdf(z) / cdf


def norm_org_key(name: str) -> str:
    s = re.sub(r"\([^)]*\)|（[^）]*）|\[[^\]]*\]|\s+", "", str(name or ""))
    s = re.sub(
        r"의료법인|학교법인|사회복지법인|재단법인|사단법인|"
        r"[가-힣]{1,6}(?:의료재단|유지재단|공익재단|사회복지재단|재단|학원)|"
        r"한국원자력의학원|한국보훈복지의료공단|가톨릭대학교|가톨릭대|한림대학교|한림대|"
        r"인제대학교|인제대|가톨릭관동대학교|차의과학대학교부속|차의과학대학교|국립|"
        r"서울특별시|부산광역시|인천광역시|경기도|강원특별자치도|충청북도|충청남도|"
        r"전라북도|전라남도|경상북도|경상남도|제주특별자치도",
        "",
        s,
    )
    s = (
        s.replace("국민건강보험공단", "국민건강보험")
        .replace("이화여자대학교의과대학부속", "이대")
        .replace("이화여자대", "이대")
        .replace("대학교의과대학부속", "대")
        .replace("대학교부속", "대")
        .replace("대학교병원", "대병원")
        .replace("대학교의료원", "대병원")
        .replace("대학의료원", "대병원")
    )
    return s


def parse_official_toeic_cut(toeic_text: str) -> int:
    """Extract strict mandatory TOEIC cutoff from apply_meta.toeic."""
    txt = str(toeic_text or "").strip()
    if not txt:
        return 0
    if any(kw in txt for kw in ("필수 아님", "컷 미명시", "미명시", "필수 컷 낮", "가산점", "선택", "무토익")):
        return 0
    # Match explicit mandatory cutoffs: "필수: TOEIC 700점 이상" or "기준 준용 (TOEIC 700점 이상..."
    if "필수" in txt or "기준 준용" in txt:
        m = re.search(r"TOEIC\s*(\d{3})\s*점?\s*이상", txt, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return 0


def is_kuksi_reflected(apply_meta: dict) -> bool:
    k = str((apply_meta or {}).get("kuksi") or "")
    return ("반영" in k) and ("미반영" not in k)


def is_pass_fail_screen(name: str, info: dict) -> bool:
    """Written-exam-centered national/public hospitals use pass_fail_screen regime."""
    tier = info.get("tier", "")
    if tier == "공공·의료원":
        return True
    if name == "분당서울대학교병원":
        return False  # Explicit AI역량검사, 전공 필기시험 없음
    am = info.get("apply_meta") or {}
    test_txt = str(am.get("test") or "")
    national_kw = (
        "서울대학교병원", "보라매병원", "부산대학교병원", "경북대학교병원",
        "전남대학교병원", "충남대학교병원", "충북대학교병원", "전북대학교병원",
        "경상국립대학교병원", "강원대학교병원",
    )
    is_national = any(kw in name for kw in national_kw)
    if is_national:
        return True
    # Only national/public written-exam hospitals, not private hospitals with 인적성/쪽지시험
    if "전공 필기시험 실시" in test_txt or "필기시험 실시" in test_txt:
        return True
    return False


def classify_stratum(name: str, info: dict) -> str:
    if name in BIG5_TOP:
        return "big5_top"
    if name in BIG5_OTHER:
        return "big5_other"
    tier = info.get("tier", "")
    region = info.get("region", "")
    is_cap = region in CAPITAL_REGIONS
    if tier == "상급종합":
        return "metro_tertiary" if is_cap else "regional_tertiary"
    if tier == "2차대학":
        return "metro_secondary" if is_cap else "regional_secondary"
    if tier == "공공·의료원":
        return "public"
    return "general"


def load_data():
    with INTEL_JSON.open("r", encoding="utf-8") as f:
        intel = json.load(f)
    with AGGREGATES_JSON.open("r", encoding="utf-8") as f:
        aggregates = json.load(f)
    samples = []
    with SAMPLES_CSV.open("r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            samples.append(row)
    return intel, aggregates, samples


def extract_person_id(quote: str) -> str:
    m = re.search(r"\[(P\d+)\]", str(quote or ""))
    return m.group(1) if m else ""


def build_stages(name: str, info: dict, regime: str) -> tuple[list[str], bool, str]:
    """Return (stages_list, has_next_exam, concise_public_note) using official & [공지]/[직접] facts only."""
    am = info.get("apply_meta") or {}
    test_txt = str(am.get("test") or "")

    # Hospital-specific [공지]/[직접] verified recruitment flows (concise own-word summaries)
    if name == "삼성서울병원":
        return ["서류", "GSAT", "면접"], True, "서류 후 GSAT(직무적성검사) 및 면접 진행"
    if name == "서울아산병원":
        return ["서류", "AI·인성", "면접"], True, "서류 후 AI역량검사(JOBDA) 및 면접 진행"
    if name in ("세브란스병원", "강남세브란스병원", "용인세브란스병원"):
        return ["서류", "AI·인성", "면접"], True, "서류 연계 AI역량검사 후 면접 진행"
    if name == "서울대학교병원":
        return ["서류", "필기", "면접"], True, "전공 5과목 기입 서류 후 전공 필기·면접 진행"
    if name == "서울특별시 보라매병원":
        return ["서류", "필기", "면접"], True, "서류 후 전공 필기 및 1·2차 면접 진행"
    if name == "분당서울대학교병원":
        return ["서류", "AI·인성", "면접"], True, "서류 적부 후 AI역량검사·면접 진행 (직종별 필기 상이)"
    if name == "충북대학교병원":
        return ["서류", "필기", "AI·인성", "면접"], True, "어학 기준 충족 후 전공 필기·AI역량검사·면접 진행"
    if name in ("경북대학교병원", "칠곡경북대학교병원"):
        return ["서류", "필기", "면접"], True, "필기·국시·어학 합산 후 면접 진행"
    if name == "전남대학교병원" or name == "화순전남대학교병원":
        return ["서류", "필기", "면접"], True, "어학 기준 충족 후 전공 필기·면접 진행"
    if name in ("부산대학교병원", "양산부산대학교병원", "경상국립대학교병원", "충남대학교병원", "전북대학교병원"):
        return ["서류", "필기", "면접"], True, "자격·어학 기준 확인 후 전공 필기·면접 진행"
    if name in ("중앙보훈병원", "동남권원자력의학원", "서울특별시 서울의료원"):
        return ["서류", "필기", "면접"], True, "서류 후 전공 필기시험 및 면접 진행"
    if name == "인천광역시의료원":
        return ["서류", "면접"], False, "1차 정량평가 후 면접 진행"
    if name in ("고려대학교 안암병원", "고려대학교 구로병원", "고려대학교 안산병원"):
        return ["서류", "면접"], False, "필기·AI검사 없이 서류 후 면접 진행"
    if name in ("이대목동병원", "이대서울병원"):
        return ["서류", "AI·인성", "면접"], True, "서류 후 온라인 종합인적성·AI면접 및 면접 진행"
    if name in ("분당차병원", "강남차병원", "일산차병원"):
        return ["서류", "면접", "AI·인성"], True, "서류·면접 후 온라인 인성검사 진행"
    if name.startswith("가톨릭대학교"):
        return ["서류", "AI·인성", "면접"], True, "서류 후 인적성 또는 AI역량검사·면접 진행"
    if name in ("성균관대학교 삼성창원병원", "동아대학교병원"):
        return ["서류", "면접"], False, "별도 필기·인적성 없이 서류 후 면접 진행"

    # Generic rule from official apply_meta.test & regime
    has_written = (
        ("필기" in test_txt and "필기시험 없음" not in test_txt and "필기 없음" not in test_txt and "전공필기 없음" not in test_txt)
        or regime == "pass_fail_screen"
    )
    has_ai_or_pers = any(
        kw in test_txt for kw in ("AI", "인성", "인적성", "역량검사")
    ) and ("AI역량검사 없음" not in test_txt or "인성검사" in test_txt or "인적성" in test_txt)

    stages = ["서류"]
    if has_ai_or_pers and not has_written:
        stages.append("AI·인성")
    if has_written:
        stages.append("필기")
        if has_ai_or_pers:
            stages.append("AI·인성")
    stages.append("면접")

    has_next = has_written or has_ai_or_pers
    if has_written and has_ai_or_pers:
        note = "서류 후 필기·AI·인성검사 및 면접 진행"
    elif has_written:
        note = "서류 후 필기시험 및 면접 진행 (공고별 확인)"
    elif has_ai_or_pers:
        note = "서류 후 AI·인성검사 및 면접 진행"
    else:
        note = "서류 후 면접 진행 (공고별 확인)"
    return stages, has_next, note


def calibrate() -> dict:
    intel, aggregates, samples = load_data()
    hospitals_intel = intel["hospitals"]

    # Map normalized names to canonical intel hospital names
    norm_to_name = {norm_org_key(n): n for n in hospitals_intel}

    # Index aggregates by canonical hospital name
    agg_by_hosp: dict[str, list[dict]] = {}
    for a in aggregates:
        hname = a.get("hospital_name", "")
        cname = hname if hname in hospitals_intel else norm_to_name.get(norm_org_key(hname))
        if cname:
            agg_by_hosp.setdefault(cname, []).append(a)

    # Index individual samples by canonical hospital name (excluding 미상) & count [P###] occurrences
    samples_by_hosp: dict[str, list[dict]] = {}
    pid_counts: dict[str, int] = {}
    for s in samples:
        hname = (s.get("hospital_name") or "").strip()
        if not hname or hname.startswith("미상"):
            continue
        cname = hname if hname in hospitals_intel else norm_to_name.get(norm_org_key(hname))
        if cname:
            samples_by_hosp.setdefault(cname, []).append(s)
            pid = extract_person_id(s.get("evidence_quote", ""))
            if pid:
                pid_counts[pid] = pid_counts.get(pid, 0) + 1

    params_hospitals: dict[str, dict] = {}
    kuksi_count = 0
    anchor_count = 0
    sample_adj_count = 0
    tier_est_count = 0

    for name, info in hospitals_intel.items():
        am = info.get("apply_meta") or {}
        stratum = classify_stratum(name, info)
        mu_g_pr, mu_e_pr, p_pr, wg_raw, we_raw, sigma_noise, contract_offset = STRATUM_PRIORS[stratum]

        regime = "pass_fail_screen" if is_pass_fail_screen(name, info) else "competitive"
        toeic_cut = parse_official_toeic_cut(am.get("toeic", ""))
        kuksi_w = 0.30 if is_kuksi_reflected(am) else 0.0
        if kuksi_w > 0:
            kuksi_count += 1

        # Hospital-specific structural weights
        if name in BIG5_TOP:
            # 삼성서울 has higher TOEIC weight (official 730 cut & 870 mean); 아산 heavier on GPA (4.21/830)
            if name == "삼성서울병원":
                wg_raw, we_raw = 0.62, 0.38
            else:
                wg_raw, we_raw = 0.70, 0.30
            degree3_penalty = -1.75
        elif stratum == "big5_other" and name == "가톨릭대학교 서울성모병원":
            degree3_penalty = -0.35
        elif stratum == "metro_tertiary" and name == "분당서울대학교병원":
            degree3_penalty = -0.45
        else:
            degree3_penalty = -0.15 if (info.get("tier") == "상급종합" and regime == "competitive") else 0.0

        # Elevated experience weight for Korea Univ, CMC (성모), CAU Gwangmyeong
        if any(name.startswith(pref) for pref in EXP_HEAVY_PREFIXES):
            exp_w = 1.95
        elif name == "중앙대학교병원":
            exp_w = 1.25
        elif regime == "pass_fail_screen":
            exp_w = 0.45
        else:
            exp_w = 0.75

        # RI weight by hospital (elevated for 원자력 hospitals)
        ri_w_nm = 0.55
        ri_w_rt = 0.22
        ri_w_img = 0.35 if "원자력" in name else 0.10

        wg, we = norm_weights(wg_raw, we_raw, RHO_GE)
        sigma_s = math.sqrt(1.0 + sigma_noise * sigma_noise)
        corr_gs = (wg + RHO_GE * we) / sigma_s
        corr_es = (we + RHO_GE * wg) / sigma_s

        # Pass-fail screen hospitals have flatter hurdle after meeting eligibility
        p_use = p_pr
        if regime == "pass_fail_screen":
            if info.get("tier") == "상급종합":
                p_use = 0.76
                mu_g_pr, mu_e_pr = 3.82, 725.0
                sigma_noise = 0.75
            elif info.get("tier") == "2차대학":
                p_use = 0.78
                mu_g_pr, mu_e_pr = 3.78, 710.0
                sigma_noise = 0.75
            else:
                p_use = 0.80
                sigma_noise = 0.75
            sigma_s = math.sqrt(1.0 + sigma_noise * sigma_noise)
            corr_gs = (wg + RHO_GE * we) / sigma_s
            corr_es = (we + RHO_GE * wg) / sigma_s

        # Special aggregate meta adjustments (internal_ratio, etc.)
        hosp_aggs = agg_by_hosp.get(name, [])
        for a in hosp_aggs:
            if a.get("internal_ratio") and a.get("track") == "정규직":
                # High internal conversion reduces external regular pass rate
                p_use = max(0.15, p_use * (1.0 - 0.35 * float(a["internal_ratio"])))

        z_c_pr = NORM.inv_cdf(1.0 - p_use)
        mu_s_pr = quant_score(mu_g_pr, mu_e_pr, wg, we)
        c_prior = mu_s_pr + sigma_s * z_c_pr

        # Step 1: Inverse Mills Ratio inversion from aggregate accepted means (if available)
        mu_g0 = mu_g_pr
        mu_e0 = mu_e_pr
        c_final = c_prior
        data_grade = "티어추정"
        anchor_n = 0

        # Prefer regular-track 서류 aggregate (dept=="영상" preferred over "전체")
        doc_aggs = [
            a for a in hosp_aggs
            if a.get("track") == "정규직" and a.get("stage") == "서류"
            and a.get("mean_gpa") is not None and a.get("mean_toeic") is not None
        ]
        if doc_aggs:
            # Sort so dept=="영상" comes first, then larger sample_n
            doc_aggs.sort(key=lambda a: (0 if a.get("dept") == "영상" else 1, -(a.get("sample_n") or 0)))
            best_agg = doc_aggs[0]
            mean_g_pass = float(best_agg["mean_gpa"])
            mean_e_pass = float(best_agg["mean_toeic"])
            anchor_n = int(best_agg.get("sample_n") or 10)
            lam = imr(z_c_pr)
            # IMR de-biasing: E[X | S >= c] = mu_X0 + Corr(X,S) * sigma_X * lambda(z_c)
            mu_g0 = mean_g_pass - corr_gs * SIGMA_GPA * lam
            mu_e0 = mean_e_pass - corr_es * SIGMA_TOEIC * lam
            mu_s0 = quant_score(mu_g0, mu_e0, wg, we)
            c_final = mu_s0 + sigma_s * z_c_pr
            data_grade = "실측앵커"

        # Step 2: Empirical Bayes shrinkage from individual samples (if not already anchored, or gentle update)
        hosp_samples = samples_by_hosp.get(name, [])
        implied_cs: list[tuple[float, float]] = []  # (implied_c, weight)
        lam_pos = imr(z_c_pr)
        lam_neg = imr_lower(z_c_pr)
        delta_pos = sigma_s * (lam_pos - z_c_pr)
        delta_neg = sigma_s * (z_c_pr + lam_neg)

        for s in hosp_samples:
            g_str = (s.get("gpa") or "").strip()
            e_str = (s.get("toeic") or "").strip()
            # Treat "0" / "0.0" as '미언급' (unmentioned)
            has_g = bool(g_str) and float(g_str) > 0
            has_e = bool(e_str) and float(e_str) > 0
            if not has_g and not has_e:
                continue
            gpa_val = float(g_str) if has_g else mu_g0
            toeic_val = float(e_str) if has_e else mu_e0
            exp_m = float(s.get("exp_months") or 0)
            exp_t = (s.get("exp_tier") or "무경력").strip()
            deg = (s.get("degree") or "미상").strip()
            track = (s.get("track") or "미상").strip()
            outcome = int(s.get("outcome") or 0)
            conf = (s.get("confidence") or "").strip().lower()
            pid = extract_person_id(s.get("evidence_quote", ""))

            s_obs = quant_score(gpa_val, toeic_val, wg, we) + exp_w * exp_value(exp_m, exp_t)
            if deg == "3년제" and track == "정규직":
                s_obs += degree3_penalty
            # Map contract track back onto canonical regular-track cutoff scale
            if track == "계약직":
                s_obs -= contract_offset  # subtracting negative offset raises comparable regular-equivalent score

            # Weighting: same [P###] combined total = 1.0, approx = 0.5x, single-metric = 0.5x
            w_base = (1.0 / pid_counts[pid]) if (pid and pid in pid_counts) else 1.0
            if conf == "approx":
                w_base *= 0.5
            if not (has_g and has_e):
                w_base *= 0.5

            # Truncated-normal variance weighting (pass samples vs fail samples, NOT 96:18 intercept!)
            if outcome == 1:
                c_imp = s_obs - delta_pos
                w_imp = w_base
            else:
                # Only use fail samples that were not auto-rejected by TOEIC cut
                if toeic_cut > 0 and has_e and toeic_val < toeic_cut:
                    continue
                c_imp = s_obs + delta_neg
                w_imp = w_base
            implied_cs.append((c_imp, w_imp))

        n_samples = len(implied_cs)
        # 표본이 5건 미만이면 병원별로 보정하지 않는다: 공개 파일(sim_params.json)의 병원 평균이
        # 사실상 한두 사람의 스펙이 되는 것을 막고, 너무 적은 표본으로 결과가 흔들리지 않게 한다
        if n_samples < MIN_SHRINK_N and data_grade != "실측앵커":
            n_samples = 0
        if n_samples > 0:
            w_sum = sum(w for _, w in implied_cs)
            c_obs_mean = sum(c * w for c, w in implied_cs) / w_sum
            if data_grade == "실측앵커":
                # Keep aggregate anchor dominant (high kappa = anchor_n + 8)
                kappa = float(anchor_n) + 8.0
                w_eb = w_sum / (w_sum + kappa)
                c_final = (1.0 - w_eb) * c_final + w_eb * c_obs_mean
            else:
                # Empirical Bayes shrinkage toward tier prior
                kappa = 6.0
                w_eb = w_sum / (w_sum + kappa)
                c_post = (1.0 - w_eb) * c_prior + w_eb * c_obs_mean
                # Bound drift from prior to prevent tiny-sample distortion
                c_final = max(c_prior - 0.55, min(c_prior + 0.55, c_post))
                # Update implied applicant pool means consistently
                shift = c_final - c_prior
                mu_g0 = round(mu_g_pr + 0.5 * shift * SIGMA_GPA, 3)
                mu_e0 = round(mu_e_pr + 0.5 * shift * SIGMA_TOEIC, 1)
                data_grade = "표본보정"

        # If Samsung Changwon has explicit contract pass_rate aggregate (12/13), adjust its contract offset
        for a in hosp_aggs:
            if a.get("track") == "계약직" and a.get("applicants_n") and a.get("pass_n"):
                p_con = min(0.92, float(a["pass_n"]) / float(a["applicants_n"]))
                z_con = NORM.inv_cdf(1.0 - p_con)
                c_con = quant_score(mu_g0, mu_e0, wg, we) + sigma_s * z_con
                contract_offset = min(contract_offset, round(c_con - c_final, 3))

        if data_grade == "실측앵커":
            anchor_count += 1
        elif data_grade == "표본보정":
            sample_adj_count += 1
        else:
            tier_est_count += 1

        stages, has_next_exam, stage_note = build_stages(name, info, regime)

        params_hospitals[name] = {
            "tier": info.get("tier", ""),
            "region": info.get("region", ""),
            "beds": info.get("beds") or 0,
            "stratum": stratum,
            "regime": regime,
            "data_grade": data_grade,
            "sample_n": anchor_n if data_grade == "실측앵커" else n_samples,
            "official_toeic_cut": toeic_cut,
            "pass_rate_prior": round(p_use, 3),
            "mu_gpa_0": round(mu_g0, 3),
            "mu_toeic_0": round(mu_e0, 1),
            "cutoff": round(c_final, 4),
            "contract_offset": round(contract_offset, 3),
            "w_gpa": round(wg, 4),
            "w_toeic": round(we, 4),
            "sigma_noise": round(sigma_noise, 3),
            "exp_weight": round(exp_w, 3),
            "degree3_penalty": round(degree3_penalty, 3),
            "kuksi_weight": round(kuksi_w, 3),
            "ri_weights": {"영상": ri_w_img, "방종": ri_w_rt, "핵의학": ri_w_nm},
            "stages": stages,
            "has_next_exam": has_next_exam,
            "stage_note": stage_note,
        }

    output = {
        "version": "1.0",
        "model": {
            "method": "IMR_debiased_EmpiricalBayes_Analytical",
            "ref_gpa": REF_GPA,
            "sigma_gpa": SIGMA_GPA,
            "ref_toeic": REF_TOEIC,
            "sigma_toeic": SIGMA_TOEIC,
            "rho_ge": RHO_GE,
            "sigma_cohort": SIGMA_COHORT,
            "kuksi_ref": 205.0,
            "kuksi_sd": 20.0,
            "exp_tier_mult": EXP_TIER_MULT,
            "dept_offset": {"영상": 0.0, "방종": 0.0, "핵의학": 0.0},
        },
        "summary": {
            "total_hospitals": len(params_hospitals),
            "kuksi_hospitals": kuksi_count,
            "grades": {
                "실측앵커": anchor_count,
                "표본보정": sample_adj_count,
                "티어추정": tier_est_count,
            },
        },
        "hospitals": params_hospitals,
    }
    return output


def predict_prob(model: dict, hp: dict, profile: dict) -> float:
    """Analytical equivalent of the 10,000-draw Monte Carlo forward model."""
    toeic = float(profile.get("toeic", 0))
    if hp["official_toeic_cut"] > 0 and toeic < hp["official_toeic_cut"]:
        return 0.0

    gpa = float(profile.get("gpa", 3.8))
    degree = profile.get("degree", "4년제")
    exp_tier = profile.get("exp_tier", "무경력")
    exp_months = float(profile.get("exp_months", 0))
    dept = profile.get("dept", "영상")
    track = profile.get("track", "정규직")
    has_ri = bool(profile.get("has_ri", False))
    kuksi = profile.get("kuksi")

    wg = hp["w_gpa"]
    we = hp["w_toeic"]
    q = wg * ((gpa - model["ref_gpa"]) / model["sigma_gpa"]) + we * ((toeic - model["ref_toeic"]) / model["sigma_toeic"])

    score = q
    score += hp["exp_weight"] * exp_value(exp_months, exp_tier)

    if degree == "3년제":
        if track == "정규직":
            score += hp["degree3_penalty"]
        else:
            score += 0.25 * hp["degree3_penalty"]

    if kuksi is not None and float(kuksi) > 0 and hp["kuksi_weight"] > 0:
        kz = max(-1.2, min(2.2, (float(kuksi) - model["kuksi_ref"]) / model["kuksi_sd"]))
        score += hp["kuksi_weight"] * kz

    if has_ri:
        score += hp["ri_weights"].get(dept, 0.10)

    score += model["dept_offset"].get(dept, 0.0)

    cutoff = hp["cutoff"] + (hp["contract_offset"] if track == "계약직" else 0.0)

    # Effective SD matches MC: cohort draw (correlated GPA/TOEIC perturbation with rho=0.35 -> SD = sigma_cohort)
    # + independent non-quant noise (SD = sigma_noise)
    sigma_eff = math.sqrt(model["sigma_cohort"] ** 2 + hp["sigma_noise"] ** 2)

    if hp["regime"] == "pass_fail_screen":
        # Written-exam public/national hospitals: gentle screening slope (mostly P/F qualification)
        z = (0.55 * (score - cutoff) + 0.55) / sigma_eff
        prob = NORM.cdf(z)
        return max(0.05, min(0.95, prob))

    z = (score - cutoff) / sigma_eff
    return NORM.cdf(z)


def run_asserts(params: dict) -> tuple[bool, list[dict]]:
    model = params["model"]
    hosps = params["hospitals"]

    def p_pct(hname: str, prof: dict) -> float:
        return round(predict_prob(model, hosps[hname], prof) * 100.0, 1)

    results = []

    # Assert 1: 3/3.50/650/무/영상정규 -> 삼성·아산·분당서울대·이대 0%
    prof1 = {"degree": "3년제", "gpa": 3.50, "toeic": 650, "exp_tier": "무경력", "exp_months": 0, "dept": "영상", "track": "정규직"}
    t1 = {h: p_pct(h, prof1) for h in ["삼성서울병원", "서울아산병원", "분당서울대학교병원", "이대목동병원", "이대서울병원"]}
    ok1 = all(v == 0.0 for v in t1.values())
    results.append({"id": 1, "ok": ok1, "detail": t1, "rule": "삼성·아산·분당서울대·이대 모두 0%"})

    # Assert 2: 3/4.20/850/무/영상정규 -> 아산 <15%
    prof2 = {"degree": "3년제", "gpa": 4.20, "toeic": 850, "exp_tier": "무경력", "exp_months": 0, "dept": "영상", "track": "정규직"}
    v2 = p_pct("서울아산병원", prof2)
    ok2 = v2 < 15.0
    results.append({"id": 2, "ok": ok2, "detail": {"서울아산병원": v2}, "rule": "아산 < 15%"})

    # Assert 3: 4/3.83/935/무/영상정규 -> 아산 15~45%
    prof3 = {"degree": "4년제", "gpa": 3.83, "toeic": 935, "exp_tier": "무경력", "exp_months": 0, "dept": "영상", "track": "정규직"}
    v3 = p_pct("서울아산병원", prof3)
    ok3 = 15.0 <= v3 <= 45.0
    results.append({"id": 3, "ok": ok3, "detail": {"서울아산병원": v3}, "rule": "아산 15~45%"})

    # Assert 4: 4/4.25/880/무/영상정규 -> 삼성·아산 50~78%, 세브란스 >=70%, 지방상급 >=80%
    prof4 = {"degree": "4년제", "gpa": 4.25, "toeic": 880, "exp_tier": "무경력", "exp_months": 0, "dept": "영상", "track": "정규직"}
    v4_ss = p_pct("삼성서울병원", prof4)
    v4_as = p_pct("서울아산병원", prof4)
    v4_sv = p_pct("세브란스병원", prof4)
    reg_tert_probs = {
        h: p_pct(h, prof4)
        for h, hp in hosps.items()
        if hp["stratum"] == "regional_tertiary"
    }
    reg_min = min(reg_tert_probs.values())
    reg_avg = round(sum(reg_tert_probs.values()) / len(reg_tert_probs), 1)
    ok4 = (50.0 <= v4_ss <= 78.0) and (50.0 <= v4_as <= 78.0) and (v4_sv >= 70.0) and (reg_min >= 80.0)
    results.append({
        "id": 4,
        "ok": ok4,
        "detail": {
            "삼성서울병원": v4_ss,
            "서울아산병원": v4_as,
            "세브란스병원": v4_sv,
            "지방상급_평균": reg_avg,
            "지방상급_최소": reg_min,
            "지방상급_수": len(reg_tert_probs),
        },
        "rule": "삼성·아산 50~78%, 세브란스 ≥70%, 지방상급 ≥80%",
    })

    # Assert 5: 4/3.60/750/대병계약2년/영상계약 -> 고대안암·구로·의정부성모 >=60%
    prof5 = {"degree": "4년제", "gpa": 3.60, "toeic": 750, "exp_tier": "대병계약", "exp_months": 24, "dept": "영상", "track": "계약직"}
    t5 = {h: p_pct(h, prof5) for h in ["고려대학교 안암병원", "고려대학교 구로병원", "가톨릭대학교 의정부성모병원"]}
    ok5 = all(v >= 60.0 for v in t5.values())
    results.append({"id": 5, "ok": ok5, "detail": t5, "rule": "고대안암·구로·의정부성모 ≥60%"})

    return all(r["ok"] for r in results), results


def apply_sim_overrides(params: dict) -> dict:
    ov_path = Path(__file__).resolve().parent.parent / "data" / "sim_overrides.json"
    if not ov_path.exists():
        return params
    try:
        ov = json.loads(ov_path.read_text(encoding="utf-8")).get("hospitals", {})
    except Exception:
        return params
    hosps = params.get("hospitals", {})
    for name, patch in ov.items():
        if name in hosps:
            hosps[name].update(patch)
        elif "tier" in patch:
            base = {
                "tier": patch.get("tier", "공공·의료원"),
                "region": patch.get("region", ""),
                "beds": patch.get("beds", 0),
                "stratum": patch.get("stratum", "public"),
                "regime": patch.get("regime", "pass_fail_screen"),
                "data_grade": "티어추정",
                "sample_n": 0,
                "official_toeic_cut": 0,
                "pass_rate_prior": 0.75,
                "mu_gpa_0": 3.70,
                "mu_toeic_0": 700.0,
                "cutoff": -1.60,
                "contract_offset": -0.30,
                "w_gpa": 0.30,
                "w_toeic": 0.20,
                "sigma_noise": 0.78,
                "exp_weight": 0.45,
                "degree3_penalty": 0.0,
                "kuksi_weight": 0.0,
                "ri_weights": {"영상": 0.10, "방종": 0.22, "핵의학": 0.55},
            }
            base.update(patch)
            hosps[name] = base
    by_grade = {}
    for hp in hosps.values():
        g = hp.get("data_grade", "티어추정")
        by_grade[g] = by_grade.get(g, 0) + 1
    params["summary"] = {
        "total_hospitals": len(hosps),
        "by_data_grade": by_grade,
        "kuksi_hospitals": sum(1 for hp in hosps.values() if (hp.get("kuksi_weight") or 0) > 0),
        "pass_fail_hospitals": sum(1 for hp in hosps.values() if hp.get("regime") == "pass_fail_screen"),
    }
    return params


def main() -> int:
    params = apply_sim_overrides(calibrate())
    OUT_JSON.write_text(json.dumps(params, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    all_ok, results = run_asserts(params)
    print(f"Wrote {OUT_JSON} ({params['summary']})")
    for r in results:
        status = "PASS" if r["ok"] else "FAIL"
        print(f"Assert {r['id']} [{status}] ({r['rule']}): {r['detail']}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
