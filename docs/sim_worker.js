// Monte Carlo document-screening pass simulator Web Worker
// Runs 10,000 correlated (GPA, TOEIC rho=0.35) + non-quant noise draws per hospital.
// Outputs clean 0..100 score-index distributions with explicit myScore & cutoffScore
// so the UI clearly shows "내 위치" vs "서류 컷라인" + What-If ROI TOP 3.

let SIM_DATA = null;

const HIST_BINS = 60;
const IDX_MIN = 0;
const IDX_MAX = 100;

function toIdx(zVal) {
  return Math.max(2, Math.min(98, 55 + zVal * 16));
}

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a = (a + 0x6D2B79F5) >>> 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function hashSeed(str) {
  let h = 2166136261 >>> 0;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619) >>> 0;
  }
  return h >>> 0;
}

function expValue(expMonths, expTier, multMap) {
  if (!expMonths || expMonths <= 0 || expTier === "무경력") return 0.0;
  const mult = (multMap && multMap[expTier] != null) ? multMap[expTier] : 0.5;
  const m = Math.min(Number(expMonths), 60.0);
  const raw = Math.log1p(m / 12.0) / Math.log1p(2.0);
  return mult * Math.min(raw, 1.45);
}

function deterministicScore(model, hp, profile) {
  const gpa = Number(profile.gpa || 3.8);
  const toeic = Number(profile.toeic || 0);
  const degree = profile.degree || "4년제";
  const expTier = profile.exp_tier || "무경력";
  const expMonths = Number(profile.exp_months || 0);
  const dept = profile.dept || "영상";
  const track = profile.track || "정규직";
  const hasRi = Boolean(profile.has_ri);
  const kuksi = profile.kuksi != null && profile.kuksi !== "" ? Number(profile.kuksi) : null;

  let score =
    hp.w_gpa * ((gpa - model.ref_gpa) / model.sigma_gpa) +
    hp.w_toeic * ((toeic - model.ref_toeic) / model.sigma_toeic);

  score += hp.exp_weight * expValue(expMonths, expTier, model.exp_tier_mult);

  if (degree === "3년제") {
    score += track === "정규직" ? hp.degree3_penalty : 0.25 * hp.degree3_penalty;
  }

  if (kuksi != null && kuksi > 0 && hp.kuksi_weight > 0) {
    const kz = Math.max(-1.2, Math.min(2.2, (kuksi - model.kuksi_ref) / model.kuksi_sd));
    score += hp.kuksi_weight * kz;
  }

  if (hasRi && hp.ri_weights) {
    score += hp.ri_weights[dept] != null ? hp.ri_weights[dept] : 0.10;
  }

  if (model.dept_offset && model.dept_offset[dept] != null) {
    score += model.dept_offset[dept];
  }

  return score;
}

function simulateHospital(name, model, hp, profile, nIter = 10000, withViz = false) {
  const toeic = Number(profile.toeic || 0);
  const track = profile.track || "정규직";
  const score = deterministicScore(model, hp, profile);
  const cutoff = hp.cutoff + (track === "계약직" ? hp.contract_offset : 0.0);
  const isPF = hp.regime === "pass_fail_screen";

  const myIdx = Math.round(toIdx(score) * 10) / 10;
  const cutIdx = Math.round(toIdx(isPF ? (cutoff - 1.0) : cutoff) * 10) / 10;

  if (hp.official_toeic_cut > 0 && toeic < hp.official_toeic_cut) {
    return {
      name,
      prob: 0.0,
      range_low: 0.0,
      range_high: 0.0,
      cut_failed: true,
      official_toeic_cut: hp.official_toeic_cut,
      data_grade: hp.data_grade,
      regime: hp.regime,
      sample_n: hp.sample_n,
      kuksi_weight: hp.kuksi_weight,
      sigma_noise: hp.sigma_noise,
      tier: hp.tier,
      region: hp.region,
      beds: hp.beds || 0,
      viz: withViz ? {
        bins: new Array(HIST_BINS).fill(0),
        myIdx,
        cutIdx,
        gapIdx: Math.round((myIdx - cutIdx) * 10) / 10,
        rug: [],
      } : undefined,
    };
  }

  const rho = model.rho_ge != null ? model.rho_ge : 0.35;
  const sqrtOneMinusRho2 = Math.sqrt(Math.max(0, 1.0 - rho * rho));
  const sigCoh = model.sigma_cohort != null ? model.sigma_cohort : 0.25;
  const sigNq = hp.sigma_noise != null ? hp.sigma_noise : 0.85;
  const wg = hp.w_gpa;
  const we = hp.w_toeic;
  const baseMargin = isPF ? (0.55 * (score - cutoff) + 0.55) : (score - cutoff);
  const gradeUnc = hp.data_grade === "실측앵커" ? 0.18 : (hp.data_grade === "표본보정" ? 0.28 : 0.38);

  const seed = hashSeed(
    `${name}|${profile.degree}|${profile.gpa}|${profile.toeic}|${profile.exp_tier}|${profile.exp_months}|${profile.dept}|${profile.track}|${profile.has_ri}|${profile.kuksi || ""}`
  );
  const rng = mulberry32(seed);

  let spare = null;
  function randn() {
    if (spare !== null) {
      const v = spare;
      spare = null;
      return v;
    }
    let u, v, s;
    do {
      u = rng() * 2.0 - 1.0;
      v = rng() * 2.0 - 1.0;
      s = u * u + v * v;
    } while (s >= 1.0 || s === 0.0);
    const mul = Math.sqrt((-2.0 * Math.log(s)) / s);
    spare = v * mul;
    return u * mul;
  }

  let passCount = 0;
  let passLowCount = 0;
  let passHighCount = 0;

  const bins = withViz ? new Array(HIST_BINS).fill(0) : null;
  const rug = withViz ? [] : null;
  const rugStride = Math.max(1, Math.floor(nIter / 70));

  for (let i = 0; i < nIter; i++) {
    const z1 = randn();
    const z2 = randn();
    const z3 = randn();
    const ug = z1;
    const ue = rho * z1 + sqrtOneMinusRho2 * z2;
    const epsGE = sigCoh * (wg * ug + we * ue);
    const epsNQ = sigNq * z3;
    const noise = epsGE + epsNQ;
    const total = baseMargin + noise;

    if (total >= 0) passCount++;
    if (total - gradeUnc >= 0) passLowCount++;
    if (total + gradeUnc >= 0) passHighCount++;

    if (withViz) {
      // Position on 0..100 score index centered at myIdx so area right of cutIdx == pass probability
      const trialScore = isPF ? (score + noise / 0.55) : (score + noise);
      const tIdx = Math.max(0.5, Math.min(99.5, 55 + trialScore * 16));
      let b = Math.floor(((tIdx - IDX_MIN) / (IDX_MAX - IDX_MIN)) * HIST_BINS);
      if (b < 0) b = 0;
      else if (b >= HIST_BINS) b = HIST_BINS - 1;
      bins[b]++;
      if (i % rugStride === 0 && rug.length < 70) {
        rug.push(Math.round(tIdx * 10) / 10);
      }
    }
  }

  let prob = (passCount / nIter) * 100.0;
  let rLow = (passLowCount / nIter) * 100.0;
  let rHigh = (passHighCount / nIter) * 100.0;

  if (isPF) {
    prob = Math.max(5.0, Math.min(95.0, prob));
    rLow = Math.max(5.0, Math.min(prob, rLow));
    rHigh = Math.min(95.0, Math.max(prob, rHigh));
  }

  return {
    name,
    prob: Math.round(prob * 10) / 10,
    range_low: Math.round(rLow * 10) / 10,
    range_high: Math.round(rHigh * 10) / 10,
    cut_failed: false,
    official_toeic_cut: hp.official_toeic_cut,
    data_grade: hp.data_grade,
    regime: hp.regime,
    sample_n: hp.sample_n,
    kuksi_weight: hp.kuksi_weight,
    sigma_noise: hp.sigma_noise,
    tier: hp.tier,
    region: hp.region,
    beds: hp.beds || 0,
    viz: withViz ? {
      bins,
      myIdx,
      cutIdx,
      gapIdx: Math.round((myIdx - cutIdx) * 10) / 10,
      rug,
    } : undefined,
  };
}

function computeWhatIfROI(name, model, hp, profile, nIter = 10000) {
  const base = simulateHospital(name, model, hp, profile, nIter, true);
  const actions = [];

  if (Number(profile.toeic || 0) < 990) {
    const nextToeic = Math.min(990, Number(profile.toeic || 0) + 50);
    const res = simulateHospital(name, model, hp, { ...profile, toeic: nextToeic }, nIter, true);
    actions.push({
      id: "toeic50",
      label: `토익 +50 (${profile.toeic}→${nextToeic})`,
      short: "토익+50",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: base.cut_failed && !res.cut_failed ? "공식 토익 컷 충족!" : "",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  if (Number(profile.gpa || 0) < 4.5) {
    const nextGpa = Math.min(4.5, Math.round((Number(profile.gpa || 0) + 0.15) * 100) / 100);
    const res = simulateHospital(name, model, hp, { ...profile, gpa: nextGpa }, nIter, true);
    actions.push({
      id: "gpa15",
      label: `학점 +0.15 (${Number(profile.gpa).toFixed(2)}→${nextGpa.toFixed(2)})`,
      short: "학점+0.15",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: "",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  const curKuksi = profile.kuksi != null && profile.kuksi !== "" ? Number(profile.kuksi) : 0;
  if (curKuksi < 225) {
    const res = simulateHospital(name, model, hp, { ...profile, kuksi: 228 }, nIter, true);
    actions.push({
      id: "kuksi225",
      label: "국시 225점 이상",
      short: "국시225+",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: hp.kuksi_weight > 0 ? "국시 성적 반영 병원" : "국시 P/F 병원(미반영)",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  if (!profile.has_ri) {
    const res = simulateHospital(name, model, hp, { ...profile, has_ri: true }, nIter, true);
    actions.push({
      id: "ri",
      label: "RI 일반면허 취득",
      short: "RI",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: profile.dept === "핵의학" ? "핵의학 핵심 우대" : "",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  {
    const curMonths = Number(profile.exp_months || 0);
    const nextMonths = profile.exp_tier === "대병계약" ? curMonths + 12 : Math.max(12, curMonths + 12);
    const res = simulateHospital(name, model, hp, { ...profile, exp_tier: "대병계약", exp_months: nextMonths }, nIter, true);
    actions.push({
      id: "exp1y",
      label: "대병 계약직 1년 경력",
      short: "대병계약1년",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: hp.exp_weight >= 1.5 ? "경력 가중치 높은 병원" : "",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  if (profile.degree === "3년제") {
    const res = simulateHospital(name, model, hp, { ...profile, degree: "3년제+전공심화" }, nIter, true);
    actions.push({
      id: "bachelor",
      label: "학사 취득 (전공심화·편입)",
      short: "학사취득",
      from: base.prob,
      to: res.prob,
      delta: Math.round((res.prob - base.prob) * 10) / 10,
      note: hp.degree3_penalty <= -1.0 ? "3년제 단일학제 감점 해소" : "",
      bins: res.viz ? res.viz.bins : null,
      myIdx: res.viz ? res.viz.myIdx : base.viz.myIdx,
    });
  }

  actions.sort((a, b) => (b.delta - a.delta) || (b.to - a.to));
  return {
    name,
    base,
    top3: actions.slice(0, 3),
    all: actions,
  };
}

self.onmessage = function (e) {
  const msg = e.data || {};
  if (msg.type === "init") {
    SIM_DATA = msg.params;
    self.postMessage({ type: "ready", count: Object.keys(SIM_DATA?.hospitals || {}).length });
    return;
  }
  if (!SIM_DATA) {
    self.postMessage({ type: "error", message: "시뮬레이터 파라미터가 로드되지 않았습니다." });
    return;
  }
  if (msg.type === "run_all") {
    const t0 = Date.now();
    const nIter = msg.iterations || 10000;
    const model = SIM_DATA.model;
    const focusName = msg.focusHospital || "서울아산병원";
    const results = [];
    let focusDetail = null;
    for (const [name, hp] of Object.entries(SIM_DATA.hospitals || {})) {
      const wantViz = name === focusName;
      const res = simulateHospital(name, model, hp, msg.profile, nIter, wantViz);
      if (wantViz) focusDetail = res;
      results.push(res);
    }
    if (!focusDetail && results.length) {
      const first = results[0].name;
      focusDetail = simulateHospital(first, model, SIM_DATA.hospitals[first], msg.profile, nIter, true);
    }
    self.postMessage({
      type: "all_results",
      reqId: msg.reqId,
      results,
      focusDetail,
      elapsedMs: Date.now() - t0,
    });
    return;
  }
  if (msg.type === "focus") {
    const hp = (SIM_DATA.hospitals || {})[msg.hospital];
    if (!hp) return;
    const detail = simulateHospital(msg.hospital, SIM_DATA.model, hp, msg.profile, msg.iterations || 10000, true);
    const roi = computeWhatIfROI(msg.hospital, SIM_DATA.model, hp, msg.profile, msg.iterations || 10000);
    self.postMessage({ type: "focus_result", reqId: msg.reqId, detail, roi });
    return;
  }
  if (msg.type === "roi") {
    const hp = (SIM_DATA.hospitals || {})[msg.hospital];
    if (!hp) {
      self.postMessage({ type: "roi_result", reqId: msg.reqId, error: "병원 정보 없음" });
      return;
    }
    const roi = computeWhatIfROI(msg.hospital, SIM_DATA.model, hp, msg.profile, msg.iterations || 10000);
    self.postMessage({ type: "roi_result", reqId: msg.reqId, roi });
  }
};
