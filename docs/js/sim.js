// 서류 통과 추정 시뮬레이터. 화면 연결은 index.html 이 initSim()을 부를 때 한다.
// === Pass Probability Simulator (Web Worker 10,000-iter Monte Carlo) ===
const SIM_STORAGE_KEY = "radSimProfile";
const SIM_DEFAULTS = { degree:"4년제", gpa:3.85, toeic:800, exp_tier:"무경력", exp_months:0, dept:"영상", track:"정규직", kuksi:"", age:"", has_ri:false, toeic_date:"", license_date:"", certs:{}, score_inputs:{} };

// 토익 2년 유효기간 계산 (만료일 및 남은 일수)
function toeicExpiryInfo(toeicDateStr){
  if (!toeicDateStr || !/^\d{4}-\d{2}-\d{2}$/.test(toeicDateStr)) return null;
  const [y, m, d] = toeicDateStr.split("-").map(Number);
  const exp = new Date(Date.UTC(y + 2, m - 1, d));
  const expStr = exp.toISOString().slice(0, 10);
  const today = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 10);
  const leftDays = Math.round((Date.parse(expStr) - Date.parse(today)) / 86400000);
  return { expStr, leftDays, expired: leftDays < 0, soon: leftDays >= 0 && leftDays <= 30 };
}
// 지원 자격(어학 컷)을 볼 때 쓰는 토익 점수. 2년이 지나 만료됐으면 0점으로 본다
function validToeic(prof){ return toeicExpiryInfo(prof?.toeic_date)?.expired ? 0 : Number(prof?.toeic || 0); }
function renderSimExpiryNote(prof){
  const box = $("simExpiryNote"); if (!box) return;
  const parts = [];
  const ti = toeicExpiryInfo(prof?.toeic_date);
  if (ti){
    if (ti.expired) parts.push(`<span style="color:var(--danger);font-weight:700">⚠ 토익 만료됨 (${ti.expStr})</span>`);
    else if (ti.soon) parts.push(`<span style="color:var(--amber);font-weight:700">⚠ 토익 만료 임박 (${ti.expStr}, D-${ti.leftDays})</span>`);
    else parts.push(`토익 만료일 ${ti.expStr} (D-${ti.leftDays})`);
  }
  const lic = prof?.license_date || "";
  if (lic) parts.push(`면허 발급일 ${lic}`);
  else parts.push(`면허 미발급 상태 (국시 합격 발표 2027-01-08 기준)`);
  if (!ti && !lic){ box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.innerHTML = parts.join(" · ");
}
let SIM_PARAMS = null;
let SIM_RESULTS = [];
let SIM_BAND = "";
let SIM_OPEN_HOSP = "";
let SIM_FOCUS_HOSP = "서울아산병원";
let SIM_FOCUS_DETAIL = null;
let SIM_ACTIVE_WIF_IDS = new Set();
let SIM_LAST_PROF = null;
let SIM_ROI_CACHE = {};
let SIM_DEBOUNCE = null;
function readSimCertsFromDom(){
  const riLevel = $("simRiLevel")?.value || "";
  return {
    ri_level: riLevel,
    hist: Number($("simHist")?.value || 0) || 0,
    com: Number($("simCom")?.value || 0) || 0,
    speak: $("simSpeak")?.value || "",
    gtelp: Number($("simGtelp")?.value || 0) || 0,
    ielts: $("simIelts")?.value || "",
    grad: $("simGrad")?.value || "",
    ncs: Number($("simNcsEdu")?.value || 0) || 0,
    data: $("simDataCert")?.value || "",
    ndt: $("simNdt")?.value || "",
    ra: Number($("simRa")?.value || 0) || 0,
    us: $("simUs")?.value || "",
    uw: $("simUw")?.value || "",
    drive: !!$("simFlagDrive")?.checked,
    nuc: !!$("simFlagNuc")?.checked,
    rpe: !!$("simFlagRpe")?.checked,
    bme: !!$("simFlagBme")?.checked,
    cro: !!$("simFlagCro")?.checked,
    kor: !!$("simFlagKor")?.checked,
  };
}

// 석차율(%) = 석차 ÷ 전체인원 × 100. 하나라도 비었거나 말이 안 되면 null
function rankPct(inp){
  const no = Number(inp?.rank_no), of = Number(inp?.rank_of);
  if (no >= 1 && of >= no) return no * 100 / of;
  if (inp?.rank_no || inp?.rank_of) return null;
  const old = Number(inp?.rank); // 예전에 석차율(%)만 넣어 둔 값
  return old > 0 && old <= 100 ? old : null;
}
function readRankInputs(){
  const inp = { ...(loadSimProfile().score_inputs || {}) };
  [["rank_no","simRankNo"],["rank_of","simRankOf"]].forEach(([k, id]) => {
    const v = Math.round(Number($(id)?.value || 0));
    if (v > 0) inp[k] = v; else delete inp[k];
  });
  return inp;
}
function renderRankOut(inp){
  const el = $("simRankOut"); if (!el) return;
  const pct = rankPct(inp), no = inp?.rank_no, of = inp?.rank_of;
  const bad = no && of && Number(no) > Number(of);
  el.textContent = bad ? "석차가 총인원보다 커요" : pct != null ? `석차율 ${(Math.round(pct * 10) / 10).toFixed(1)}%` : "";
  el.classList.toggle("bad", !!bad);
  el.hidden = !el.textContent;
}

function validateAndReadSimForm(){
  const gpaRaw = ($("simGpa").value ?? "").trim();
  const toeicRaw = ($("simToeic").value ?? "").trim();
  const exp_tier = $("simExpTier").value || "무경력";
  const expRaw = ($("simExpMonths").value ?? "").trim();
  const kuksiRaw = ($("simKuksi").value ?? "").trim();
  const ageRaw = ($("simAge")?.value ?? "").trim();

  if (gpaRaw === ""){
    return { ok:false, error:"학점을 입력해 주세요 (2.0 ~ 4.5)." };
  }
  const gpa = Number(gpaRaw);
  if (!Number.isFinite(gpa) || gpa < 2.0 || gpa > 4.5){
    return { ok:false, error:`학점은 2.0 ~ 4.5 사이로 입력해 주세요. (현재 입력: ${gpaRaw})` };
  }

  if (toeicRaw === ""){
    return { ok:false, error:"토익 입력 필요 (0 ~ 990 사이의 점수를 입력해 주세요)" };
  }
  const toeic = Number(toeicRaw);
  if (!Number.isFinite(toeic) || toeic < 0 || toeic > 990){
    return { ok:false, error:`토익 점수는 0 ~ 990 사이로 입력해 주세요. (현재 입력: ${toeicRaw})` };
  }

  let exp_months = 0;
  if (exp_tier !== "무경력"){
    exp_months = expRaw === "" ? 0 : Number(expRaw);
    if (!Number.isFinite(exp_months) || exp_months < 0 || exp_months > 120){
      return { ok:false, error:"경력 개월 수는 0 ~ 120 사이로 입력해 주세요." };
    }
  }

  let kuksi = "";
  if (kuksiRaw !== ""){
    const kv = Number(kuksiRaw);
    if (!Number.isFinite(kv) || kv < 0 || kv > 250){
      return { ok:false, error:"국시 점수는 0 ~ 250 사이로 입력해 주세요." };
    }
    kuksi = Math.round(kv);
  }

  let age = "";
  if (ageRaw !== ""){
    const av = Number(ageRaw);
    if (!Number.isFinite(av) || av < 18 || av > 60){
      return { ok:false, error:"만 나이는 18 ~ 60 사이로 입력해 주세요." };
    }
    age = Math.round(av);
  }

  const certs = readSimCertsFromDom();
  const riLevel = certs.ri_level;
  return {
    ok: true,
    profile: {
      degree: $("simDegree").value || "4년제",
      gpa: Math.round(gpa * 100) / 100,
      toeic: Math.round(toeic),
      exp_tier,
      exp_months: Math.round(exp_months),
      dept: $("simDept").value || "영상",
      track: $("simTrack").value || "정규직",
      kuksi,
      age,
      has_ri: riLevel === "ri" || riLevel === "sri",
      toeic_date: ($("simToeicDate")?.value || "").trim(),
      license_date: ($("simLicenseDate")?.value || "").trim(),
      certs,
      score_inputs: readRankInputs(),
    },
  };
}

function updateSimExtBadge(nc){
  const el = $("simExtCnt");
  if (!el) return;
  let cnt = summarizeHeldCerts(nc).length;
  if (($("simToeicDate")?.value || "").trim()) cnt++;
  if (($("simLicenseDate")?.value || "").trim()) cnt++;
  if (($("simAge")?.value || "").trim()) cnt++;
  el.textContent = cnt ? `${cnt}개 입력` : "미입력";
}

function writeSimForm(p){
  const v = { ...SIM_DEFAULTS, ...(p || {}) };
  const nc = normalizeAltCerts(v);
  $("simDegree").value = v.degree;
  $("simGpa").value = v.gpa;
  $("simToeic").value = v.toeic;
  $("simExpTier").value = v.exp_tier;
  $("simExpMonths").value = v.exp_months;
  $("simExpMonths").disabled = v.exp_tier === "무경력";
  $("simDept").value = v.dept;
  $("simTrack").value = v.track;
  $("simKuksi").value = v.kuksi === "" || v.kuksi == null ? "" : v.kuksi;
  if ($("simRankNo")) $("simRankNo").value = v.score_inputs?.rank_no ?? "";
  if ($("simRankOf")) $("simRankOf").value = v.score_inputs?.rank_of ?? "";
  renderRankOut(v.score_inputs);
  if ($("simAge")) $("simAge").value = v.age === "" || v.age == null ? "" : v.age;
  if ($("simToeicDate")) $("simToeicDate").value = v.toeic_date || "";
  if ($("simLicenseDate")) $("simLicenseDate").value = v.license_date || "";
  renderSimExpiryNote(v);
  if ($("simRiLevel")) $("simRiLevel").value = nc.ri_level;
  if ($("simHist")) $("simHist").value = nc.hist ? String(nc.hist) : "";
  if ($("simCom")) $("simCom").value = nc.com ? String(nc.com) : "";
  if ($("simSpeak")) $("simSpeak").value = nc.speak || "";
  if ($("simGtelp")) $("simGtelp").value = nc.gtelp ? String(nc.gtelp) : "";
  if ($("simIelts")) $("simIelts").value = nc.ielts || "";
  if ($("simGrad")) $("simGrad").value = nc.grad || "";
  if ($("simNcsEdu")) $("simNcsEdu").value = nc.ncs ? String(nc.ncs) : "";
  if ($("simDataCert")) $("simDataCert").value = nc.data || "";
  if ($("simNdt")) $("simNdt").value = nc.ndt || "";
  if ($("simRa")) $("simRa").value = nc.ra ? String(nc.ra) : "";
  if ($("simUs")) $("simUs").value = nc.us || "";
  if ($("simUw")) $("simUw").value = nc.uw || "";
  if ($("simFlagDrive")) $("simFlagDrive").checked = nc.drive;
  if ($("simFlagNuc")) $("simFlagNuc").checked = nc.nuc;
  if ($("simFlagRpe")) $("simFlagRpe").checked = nc.rpe;
  if ($("simFlagBme")) $("simFlagBme").checked = nc.bme;
  if ($("simFlagCro")) $("simFlagCro").checked = nc.cro;
  if ($("simFlagKor")) $("simFlagKor").checked = nc.kor;
  updateSimExtBadge(nc);
}

// 내가 스펙을 넣은 적이 있는가 (없으면 코드 기본값이라 '미달' 같은 판정을 보여 주지 않는다)
function hasSimProfile(){ try { return !!localStorage.getItem(SIM_STORAGE_KEY); } catch(e){ return false; } }
function saveSimProfile(p, fromSync=false){
  if (!fromSync){
    // 탭을 열기만 해도 다시 계산되며 저장되면, 동기화 시각이 '지금'이 돼 다른 기기의 진짜 스펙을 덮는다.
    // 실제로 바뀌었을 때만, 그리고 처음엔 기본값과 다를 때만 저장한다
    let prev = null; try { prev = localStorage.getItem(SIM_STORAGE_KEY); } catch(e){}
    if (prev === JSON.stringify(p)) return;
    const sameAsDefault = Object.keys(SIM_DEFAULTS).every(k => k === "certs"
      ? Object.values(p.certs || {}).every(v => !v)
      : JSON.stringify(p[k]) === JSON.stringify(SIM_DEFAULTS[k]));
    if (!prev && sameAsDefault) return;
  }
  try { localStorage.setItem(SIM_STORAGE_KEY, JSON.stringify(p)); } catch(e){}
  if (!fromSync){
    markSyncMeta("sim_ts");
    scheduleSyncPush();
  }
}

function loadSimProfile(){
  try {
    const raw = localStorage.getItem(SIM_STORAGE_KEY);
    if (raw) return { ...SIM_DEFAULTS, ...JSON.parse(raw) };
  } catch(e){}
  return { ...SIM_DEFAULTS };
}

function simEligibleEntries(){
  return Object.entries(SIM_PARAMS?.hospitals || {}).filter(([, hp]) => hp && hp.tier !== "일반종합" && hp.tier !== "검진·기관");
}

async function ensureSimLoaded(){
  if (!SIM_PARAMS){
    $("simMeta").textContent = "추정 파라미터 불러오는 중…";
    try {
      const url = LOCAL_MODE ? "/sim_params.json?t=" + Date.now() : "./sim_params.json";
      const r = await fetch(url, { cache: "no-cache" });
      if (!r.ok) throw new Error("sim_params.json load failed");
      SIM_PARAMS = await r.json();
      $("bSim").textContent = simEligibleEntries().length;
    } catch (e) {
      $("simMeta").textContent = "추정 파라미터(sim_params.json) 로드 실패";
      toast("추정 데이터를 불러오지 못했습니다.", "err");
      return;
    }
  }
  if (!SCORING){
    try {
      const r = await fetch(LOCAL_MODE ? "/scoring.json?t=" + Date.now() : "./scoring.json", { cache: "no-cache" });
      if (r.ok) SCORING = await r.json();
    } catch (e) {}
  }
  runSimAll();
}

// ---- 국립대 공식 배점표: 어림 지수 대신 공고의 배점 그대로 계산한다 ----
let SCORING = null;
function scoreRule(name){ return SCORING?.hospitals?.[name] || null; }
function rankPoints(rule, pct){ const row = rule.rank.find(([max]) => pct <= max); return row ? row[1] : null; }
const NCS_GUESS = 75; // 정답률을 따로 안 넣었을 때 쓰는 가정(%)
function ncsRate(inp){ return inp.ncs === "" || inp.ncs == null ? NCS_GUESS : Math.max(0, Math.min(100, Number(inp.ncs) || 0)); }
function quantScore(rule, prof, inp){
  const rank = rankPct(inp);
  const kuksi = Number(prof.kuksi) > 0 ? Number(prof.kuksi) : null;
  const toeic = validToeic(prof);
  const edu = rank != null ? rankPoints(rule, rank) : null;
  const kk = kuksi != null ? kuksi / 250 * rule.weights.kuksi : null;
  const lang = toeic >= (rule.min_toeic || 0) ? toeic / 990 * rule.weights.toeic : 0;
  const ncs = ncsRate(inp) / 100 * rule.weights.ncs;
  const fixed = edu != null && kk != null ? edu + kk + lang : null;
  return { edu, kk, lang, ncs, fixed, total: fixed != null ? fixed + ncs : null };
}
function parseCuts(text){ return (String(text || "").match(/\d+(?:\.\d+)?/g) || []).map(Number).filter(n => n > 0 && n <= 100); }
function scoreInputs(){
  const p = loadSimProfile();
  const inp = { ...(p.score_inputs || {}) };
  // 맥 앱에만 있는 비공개 커트라인 메모(data/score_private.json)는 내 칸이 비어 있을 때만 채운다
  const priv = (typeof APP !== "undefined" && APP?.score_private?.cuts) || null;
  if (priv && !inp.cuts){ inp.cuts = { ...priv }; if (hasSimProfile()) saveSimProfile({ ...p, score_inputs: inp }); } // 스펙을 넣은 적 없으면 기본값을 저장하지 않는다
  return inp;
}
function scoreRowsHtml(rule, name, prof, inp){
  const r = quantScore(rule, prof, inp);
  const f = v => v == null ? "–" : (Math.round(v * 10) / 10).toFixed(1);
  const pct = rankPct(inp), eduMax = rule.rank[0][1], eduMin = rule.rank[rule.rank.length - 1][1];
  const rate = ncsRate(inp), items = rule.ncs_items;
  const rows = [
    ["교육사항 (석차율)", eduMax, r.edu, r.edu == null ? `위 '내 스펙'에 석차 / 총인원을 넣어 주세요 (지원서에 안 적으면 최하 ${eduMin}점)`
      : `${inp.rank_no && inp.rank_of ? `${inp.rank_no}등 / ${inp.rank_of}명 = ` : ""}석차율 ${f(pct)}%`],
    ["국가고시", rule.weights.kuksi, r.kk, r.kk == null ? "위 국시 점수 칸을 채워줘" : `${prof.kuksi} / 250`],
    ["어학 (토익)", rule.weights.toeic, r.lang, validToeic(prof) < rule.min_toeic ? (validToeic(prof) < Number(prof.toeic) ? "토익 만료(2년)라 0점" : `${rule.min_toeic} 미만은 0점`) : `${prof.toeic} / 990`],
    ["NCS 직업기초", rule.weights.ncs, r.ncs,  `정답률 ${rate}% ${inp.ncs === "" || inp.ncs == null ? "가정" : "예상"}${items ? ` (${items}문항 중 약 ${Math.round(items * rate / 100)}개)` : ""}`],
  ].map(([k, max, v, how]) => `<tr><td>${k}<div class="sc-how">${esc(how)}</div></td><td>${f(v)} / ${max}</td></tr>`).join("");
  const sum = r.total != null ? `합계 <b>${f(r.total)}점</b> <span class="sc-how">NCS 빼고 ${f(r.fixed)}점</span>` : "빈칸을 채우면 합계가 나와요";
  const cuts = parseCuts(inp.cuts?.[name]).map(c => {
    if (r.fixed == null) return "";
    const need = (c - r.fixed) / rule.weights.ncs * 100;
    const msg = need <= 0 ? "NCS 없이도 넘어요" : need > 100 ? "NCS 만점이어도 모자라요" : `NCS <b>${Math.ceil(need)}%</b> 이상이면 넘어요`;
    const gap = r.total == null ? "" : ` · 지금 예상 ${r.total >= c ? "+" : ""}${f(r.total - c)}점`;
    return `<li>커트 ${c}점: ${msg}${gap}</li>`;
  }).join("");
  return `<table class="sc-tbl">${rows}</table><div class="sc-sum">${sum}</div>${cuts ? `<ul class="sc-cuts">${cuts}</ul>` : ""}`;
}
// 판정: 근거가 있는 만큼만 말한다. 합격 표본이 모자란 병원은 등급을 매기지 않는다
function simVerdict(r){
  const v = (band, text, sub, pct=null) => ({ band, text, sub, pct });
  if (r.exp_failed) return v("low", "경력 미달", `경력 ${r.req_exp_months}개월+ 필수`);
  if (r.cut_failed) return v("low", "지원 불가", `토익 ${r.official_toeic_cut} 미달`);
  const rule = scoreRule(r.name);
  if (rule?.type === "quant"){
    const prof = SIM_LAST_PROF || loadSimProfile(), inp = scoreInputs();
    const q = quantScore(rule, prof, inp), cuts = parseCuts(inp.cuts?.[r.name]);
    if (q.total == null) return v("mid", "점수 계산", `내 스펙에 ${[q.edu == null && "석차", q.kk == null && "국시 점수"].filter(Boolean).join("·")} 입력`);
    const t = Math.round(q.total * 10) / 10, pts = `예상 ${t.toFixed(1)}점`;
    if (!cuts.length) return v("mid", pts, "커트라인을 넣으면 비교돼요", t);
    const hi = Math.max(...cuts), lo = Math.min(...cuts);
    return t >= hi ? v("ok", "커트 위", `${pts} · 아는 커트 ${lo}~${hi}`, t)
      : t >= lo ? v("amb", "빠듯", `${pts} · 아는 커트 ${lo}~${hi}`, t)
      : v("low", "모자람", `${pts} · 아는 커트 ${lo}~${hi}`, t);
  }
  if (rule?.type === "written") return v("mid", "필기 승부", "합격은 필기에서 갈려요");
  if (r.pf_pass) return v("mid", "판단 보류", "서류 방식 확인 못 함 · 필기 있음");
  if (r.data_grade === "티어추정") return v("mid", "자료 없음", "지원 조건 충족 · 합격선 모름");
  const sub = `합격 표본 ${r.sample_n}건으로 어림`;
  return r.prob >= 65 ? v("ok", "해볼 만", sub, r.prob) : r.prob >= 35 ? v("amb", "빠듯", sub, r.prob) : v("low", "어려움", sub, r.prob);
}

// 병원 줄을 눌렀을 때: 무엇으로 뽑는지와 무엇을 보완할지
function simDetailHtml(r, prof, changes){
  const rule = scoreRule(r.name);
  const src = rule?.source ? `<p class="sc-note">${rule.note ? esc(rule.note) + " " : ""}<a href="${esc(rule.source)}" target="_blank" rel="noopener">출처: ${esc(rule.source_label)}</a></p>` : "";
  const todo = items => items.length ? `<div class="sc-head">보완할 것</div><ul class="sc-cuts">${items.map(x => `<li>${x}</li>`).join("")}</ul>` : "";
  if (rule?.type === "quant"){
    const inp = scoreInputs();
    return `<div class="sc-head">배점 <span>${esc(rule.stage)}</span></div>
      <div class="sc-in">
        <label>NCS 예상 정답률 %<input type="number" data-sci="ncs" data-sch="${esc(r.name)}" inputmode="numeric" min="0" max="100" value="${esc(String(inp.ncs ?? ""))}" placeholder="비우면 ${NCS_GUESS}"></label>
        <label>아는 커트라인<input type="text" data-sci="cuts" data-sch="${esc(r.name)}" inputmode="text" value="${esc(String(inp.cuts?.[r.name] ?? ""))}" placeholder="예: 80, 75"></label>
      </div><div id="simScoreOut">${scoreRowsHtml(rule, r.name, prof, inp)}</div>
      ${todo([
        `<b>NCS</b>: 정답률 10%p마다 +${(rule.weights.ncs / 10).toFixed(1)}점. 지금 올릴 수 있는 폭이 제일 커요.`,
        `<b>국시</b>: 10점 더 맞으면 +${(10 / 250 * rule.weights.kuksi).toFixed(1)}점.`,
        `<b>토익</b>: 50점 올리면 +${(50 / 990 * rule.weights.toeic).toFixed(1)}점이라 우선순위가 낮아요.`,
        `<b>석차</b>: 10%p 구간마다 2점. 성적이 확정되면 못 바꿔요.`,
      ])}${src}`;
  }
  if (rule?.type === "written")
    return `<div class="sc-head">뽑는 방식 <span>${esc(rule.stage)}</span></div><p class="sc-text">${esc(rule.text)}</p>${todo([esc(rule.advice || "필기 준비가 핵심이에요.")])}${src}`;

  const stages = r.stages || [];
  const items = [];
  if (r.cut_failed || r.exp_failed) items.push("지원 조건부터 채워야 해요.");
  else if (r.data_grade !== "티어추정" && !r.pf_pass && changes){
    changes.all.slice().sort((a, b) => b.scoreGain - a.scoreGain).slice(0, 3)
      .forEach(a => items.push(`${esc(a.label)}${a.note ? ` <span class="sc-how">${esc(a.note)}</span>` : ""}`));
  }
  if (stages.includes("필기")) items.push("전공 필기 준비");
  if (stages.includes("AI·인성")) items.push("AI·인성검사 준비");
  if (r.kuksi_weight > 0) items.push("국시 점수가 서류에 반영돼요");
  const why = r.data_grade === "티어추정" && !r.cut_failed && !r.exp_failed
    ? `<p class="sc-text">이 병원은 합격 표본이 5건이 안 돼서 될지 안 될지 판정하지 않아요. 토익·학점이 얼마면 통과인지도 몰라요.</p>` : "";
  return `${why}${todo(items)}`;
}

function bindScoreInputs(root){
  root.querySelectorAll("[data-sci]").forEach(el => el.addEventListener("input", () => {
    const name = el.dataset.sch, rule = scoreRule(name);
    const p = loadSimProfile(), inp = { ...(p.score_inputs || {}) };
    if (el.dataset.sci === "cuts") inp.cuts = { ...(inp.cuts || {}), [name]: el.value };
    else inp[el.dataset.sci] = el.value;
    saveSimProfile({ ...p, score_inputs: inp });
    if (SIM_LAST_PROF) SIM_LAST_PROF.score_inputs = inp;
    $("simScoreOut").innerHTML = scoreRowsHtml(rule, name, SIM_LAST_PROF || p, inp);
    const row = el.closest(".sim-item"), r = SIM_RESULTS.find(x => x.name === name);
    if (row && r){
      const vd = simVerdict(r), head = row.querySelector(".sim-prob");
      head.textContent = vd.text; head.className = "sim-prob p-" + vd.band;
      row.querySelector(".sim-range").textContent = vd.sub;
    }
  }));
}

function simNormalCdf(z){
  const t = 1 / (1 + 0.2316419 * Math.abs(z));
  const d = 0.3989422804 * Math.exp(-0.5 * z * z);
  const p = d * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return z >= 0 ? 1 - p : p;
}

function simToIdx(zVal){ return Math.max(2, Math.min(98, 55 + zVal * 16)); }

// Exact analytical predict_prob matching scripts/calibrate_sim.py (no Monte Carlo noise)
function predictHospital(name, model, hp, profile){
  const toeic = Number(profile.toeic);
  const gpa = Number(profile.gpa);
  const expM = profile.exp_tier === "무경력" ? 0 : Math.min(Number(profile.exp_months || 0), 60);
  const expMult = (model.exp_tier_mult || {})[profile.exp_tier] ?? 0.5;
  const expVal = expM > 0 ? expMult * Math.min(Math.log1p(expM / 12) / Math.log1p(2), 1.45) : 0;

  let score =
    hp.w_gpa * ((gpa - model.ref_gpa) / model.sigma_gpa) +
    hp.w_toeic * ((toeic - model.ref_toeic) / model.sigma_toeic) +
    hp.exp_weight * expVal;

  if (profile.degree === "3년제"){
    score += (profile.track === "정규직" ? hp.degree3_penalty : 0.25 * hp.degree3_penalty);
  }
  if (profile.kuksi !== "" && profile.kuksi != null && Number(profile.kuksi) > 0 && hp.kuksi_weight > 0){
    score += hp.kuksi_weight * Math.max(-1.2, Math.min(2.2, (Number(profile.kuksi) - model.kuksi_ref) / model.kuksi_sd));
  }
  if (profile.has_ri && hp.ri_weights){
    score += hp.ri_weights[profile.dept] ?? 0.10;
  }
  const nc = normalizeAltCerts(profile);
  if (hp.com_weight > 0 && (nc.com > 0 || nc.data === "eip")){
    score += hp.com_weight * (nc.com === 1 || nc.data === "eip" ? 1.0 : 0.7);
  }
  score += (model.dept_offset || {})[profile.dept] ?? 0;

  const cutoff = hp.cutoff + (profile.track === "계약직" ? hp.contract_offset : 0);
  const sig = Math.hypot(model.sigma_cohort || 0.25, hp.sigma_noise || 0.85);
  const isPF = hp.regime === "pass_fail_screen";
  const myIdx = Math.round(simToIdx(score) * 10) / 10;
  const cutIdx = Math.round(simToIdx(isPF ? (cutoff - 1.0) : cutoff) * 10) / 10;
  const viz = { myIdx, cutIdx, gapIdx: Math.round((myIdx - cutIdx) * 10) / 10 };

  const stages = Array.isArray(hp.stages) && hp.stages.length ? hp.stages : ["서류", "면접"];
  const hasNextExam = Boolean(hp.has_next_exam);
  const stageNote = hp.stage_note || "";
  const scoringFormula = hp.scoring_formula || "";
  const altSpeakOk = hp.toeic_alt_speak && !hp.toeic_no_speak_alt && SPEAK_RANK[nc.speak] >= SPEAK_RANK[hp.toeic_alt_speak];
  const reqExpMonths = (hp.official_min_exp_dept && hp.official_min_exp_dept[profile.dept]) || hp.official_min_exp || 0;
  const expVariesWarn = hp.exp_policy === "varies" && profile.track === "정규직" && expM < (hp.exp_varies_months || 6);
  const expPolicyNote = hp.exp_policy_note || "";
  const effectiveToeicCut = (hp.toeic_cut_regular_only && profile.track === "계약직") ? 0 : (hp.official_toeic_cut || 0);

  if (reqExpMonths > 0 && expM < reqExpMonths){
    return {
      name, prob:0, range_low:0, range_high:0, cut_failed:true, exp_failed:true, req_exp_months:reqExpMonths, pf_pass:false,
      exp_varies_warn:false, exp_policy_note:expPolicyNote,
      official_toeic_cut:effectiveToeicCut, toeic_alt_speak:hp.toeic_alt_speak||"",
      data_grade:hp.data_grade, regime:hp.regime,
      sample_n:hp.sample_n, kuksi_weight:hp.kuksi_weight, sigma_noise:hp.sigma_noise,
      tier:hp.tier, region:hp.region, beds:hp.beds||0,
      stages, has_next_exam:hasNextExam, stage_note:stageNote, scoring_formula:scoringFormula, viz,
    };
  }

  if (effectiveToeicCut > 0 && validToeic(profile) < effectiveToeicCut && !altSpeakOk){
    return {
      name, prob:0, range_low:0, range_high:0, cut_failed:true, exp_failed:false, req_exp_months:reqExpMonths, pf_pass:false,
      exp_varies_warn:expVariesWarn, exp_policy_note:expPolicyNote,
      official_toeic_cut:effectiveToeicCut, toeic_alt_speak:hp.toeic_alt_speak||"",
      data_grade:hp.data_grade, regime:hp.regime,
      sample_n:hp.sample_n, kuksi_weight:hp.kuksi_weight, sigma_noise:hp.sigma_noise,
      tier:hp.tier, region:hp.region, beds:hp.beds||0,
      stages, has_next_exam:hasNextExam, stage_note:stageNote, scoring_formula:scoringFormula, viz,
    };
  }

  // 국립대병원 등 서류 적부(pass_fail_screen): 면허·공식어학 충족 시 서류는 통과, 본게임은 필기/AI
  if (isPF){
    return {
      name, prob:95, range_low:90, range_high:99, cut_failed:false, exp_failed:false, req_exp_months:reqExpMonths, pf_pass:true,
      exp_varies_warn:expVariesWarn, exp_policy_note:expPolicyNote,
      official_toeic_cut:effectiveToeicCut, toeic_alt_speak:hp.toeic_alt_speak||"",
      data_grade:hp.data_grade, regime:hp.regime,
      sample_n:hp.sample_n, kuksi_weight:hp.kuksi_weight, sigma_noise:hp.sigma_noise,
      tier:hp.tier, region:hp.region, beds:hp.beds||0,
      stages, has_next_exam:hasNextExam, stage_note:stageNote, scoring_formula:scoringFormula,
      viz: { myIdx: Math.max(myIdx, 82), cutIdx: 50, gapIdx: Math.round((Math.max(myIdx, 82) - 50) * 10) / 10 },
    };
  }

  const margin = score - cutoff;
  // 표본이 없는 '등급 추정' 병원은 범위를 넓게 잡는다 (좁으면 근거 없는 값이 확실해 보인다)
  const unc = hp.data_grade === "실측앵커" ? 0.18 : (hp.data_grade === "표본보정" ? 0.28 : 0.6);
  let prob = simNormalCdf(margin / sig) * 100;
  let rLow = simNormalCdf((margin - unc) / sig) * 100;
  let rHigh = simNormalCdf((margin + unc) / sig) * 100;
  return {
    name,
    prob: Math.round(prob * 10) / 10,
    range_low: Math.round(rLow * 10) / 10,
    range_high: Math.round(rHigh * 10) / 10,
    cut_failed: false,
    exp_failed: false,
    req_exp_months: reqExpMonths,
    exp_varies_warn: expVariesWarn,
    exp_policy_note: expPolicyNote,
    pf_pass: false,
    official_toeic_cut: effectiveToeicCut,
    toeic_alt_speak: hp.toeic_alt_speak || "",
    data_grade: hp.data_grade,
    regime: hp.regime,
    sample_n: hp.sample_n,
    kuksi_weight: hp.kuksi_weight,
    sigma_noise: hp.sigma_noise,
    tier: hp.tier,
    region: hp.region,
    beds: hp.beds || 0,
    stages,
    has_next_exam: hasNextExam,
    stage_note: stageNote,
    scoring_formula: scoringFormula,
    viz,
  };
}

function computeSpecChanges(hospName, prof){
  const hp = (SIM_PARAMS?.hospitals || {})[hospName];
  if (!hp) return null;
  const base = predictHospital(hospName, SIM_PARAMS.model, hp, prof);
  const nc = normalizeAltCerts(prof);
  const cands = [];
  if (prof.toeic < 990){
    const nt = Math.min(990, prof.toeic + 50);
    cands.push({ id:"toeic50", group:"score", short:"토익+50", label:`토익 +50 (${prof.toeic}→${nt})`, p2:{...prof, toeic:nt, toeic_date:""} });
    if (base.cut_failed && !base.exp_failed && hp.official_toeic_cut > nt){
      cands.push({ id:"toeicCut", group:"score", short:`토익 ${hp.official_toeic_cut}`, label:`토익 ${hp.official_toeic_cut}점 달성 (공식 컷)`, p2:{...prof, toeic:hp.official_toeic_cut, toeic_date:""} });
    }
  }
  if (base.cut_failed && !base.exp_failed && hp.toeic_alt_speak && !hp.toeic_no_speak_alt && SPEAK_RANK[nc.speak] < SPEAK_RANK[hp.toeic_alt_speak]){
    cands.push({ id:"speakCut", group:"score", short:`오픽 ${hp.toeic_alt_speak}`, label:`오픽·토스 ${hp.toeic_alt_speak} 취득 (어학 컷 대체)`, p2:{...prof, certs:{...(prof.certs||{}), speak:hp.toeic_alt_speak}} });
  }
  if (prof.gpa < 4.5){
    const ng = Math.min(4.5, Math.round((prof.gpa + 0.15) * 100) / 100);
    cands.push({ id:"gpa15", group:"score", short:"학점+0.15", label:`학점 +0.15 (${prof.gpa.toFixed(2)}→${ng.toFixed(2)})`, p2:{...prof, gpa:ng} });
  }
  if (!prof.kuksi || Number(prof.kuksi) < 225){
    cands.push({ id:"kuksi225", group:"score", short:"국시225+", label:"국시 225점 이상", p2:{...prof, kuksi:228} });
  }
  if (!prof.has_ri){
    cands.push({ id:"ri", group:"score", short:"RI", label:"RI 일반면허 취득", p2:{...prof, has_ri:true} });
  }
  if (hp.com_weight > 0 && nc.com !== 1 && nc.data !== "eip"){
    cands.push({ id:"com1", group:"score", short:"컴활 1급", label:"컴퓨터활용능력 1급 취득", p2:{...prof, certs:{...(prof.certs||{}), com:"1"}} });
  }
  const baseExpM = prof.exp_tier === "무경력" ? 0 : Math.max(0, Number(prof.exp_months || 0));
  const expMultMap = (SIM_PARAMS?.model?.exp_tier_mult) || {};
  const equivMonths = prof.exp_tier === "대병계약"
    ? baseExpM + 12
    : Math.round(baseExpM * ((expMultMap[prof.exp_tier] ?? 0.5) / (expMultMap["대병계약"] || 1.0))) + 12;
  cands.push({
    id:"exp1y", group:"time", short:"대병계약 1년", label:"대병 계약직 1년 경력",
    p2:{...prof, exp_tier:"대병계약", exp_months:equivMonths},
  });
  if (prof.degree === "3년제"){
    cands.push({ id:"bachelor", group:"time", short:"학사 취득", label:"학사 취득 (전공심화·편입)", p2:{...prof, degree:"3년제+전공심화"} });
  }

  const actions = cands.map(c => {
    const res = predictHospital(hospName, SIM_PARAMS.model, hp, c.p2);
    const delta = Math.round((res.prob - base.prob) * 10) / 10;
    const scoreGain = Math.round((res.viz.myIdx - base.viz.myIdx) * 10) / 10;
    let note = "";
    if (base.exp_failed && !res.exp_failed) note = "필수 경력 충족";
    else if (base.cut_failed && !base.exp_failed && !res.cut_failed) note = "공식 어학 컷 충족";
    else if (c.id === "com1" && hp.com_weight > 0) note = "전산자격 정량 가점";
    else if (c.id === "kuksi225" && hp.kuksi_weight > 0) note = "국시 반영 병원";
    else if (c.id === "exp1y" && hp.exp_weight >= 1.5) note = "경력 가중 높음";
    else if (c.id === "bachelor" && hp.degree3_penalty <= -1.0) note = "3년제 감점 해소";
    return {
      id: c.id, group: c.group, short: c.short, label: c.label,
      from: base.prob, to: res.prob, delta, scoreGain, note, myIdx: res.viz.myIdx,
    };
  }).filter(a => a.delta > 0); // Hide zero-change items

  const scoreItems = actions.filter(a => a.group === "score").sort((a,b) => (b.delta - a.delta) || (b.scoreGain - a.scoreGain));
  const timeItems = actions.filter(a => a.group === "time").sort((a,b) => (b.delta - a.delta) || (b.scoreGain - a.scoreGain));
  const allSorted = [...actions].sort((a,b) => (b.delta - a.delta) || (b.scoreGain - a.scoreGain));
  return { name: hospName, base, scoreItems, timeItems, top: allSorted.slice(0, 4), all: allSorted };
}

function applyWifModifiers(baseProf, activeIds, hp=null){
  const p = { ...baseProf, certs: { ...(baseProf.certs || {}) } };
  if (activeIds.has("toeicCut") && hp?.official_toeic_cut) p.toeic = Math.max(Number(p.toeic || 0), hp.official_toeic_cut);
  if (activeIds.has("toeic50")) p.toeic = Math.min(990, Number(p.toeic || 0) + 50);
  if (activeIds.has("speakCut") && hp?.toeic_alt_speak) p.certs.speak = hp.toeic_alt_speak;
  if (activeIds.has("gpa15")) p.gpa = Math.min(4.5, Math.round((Number(p.gpa || 0) + 0.15) * 100) / 100);
  if (activeIds.has("kuksi225")) p.kuksi = Math.max(Number(p.kuksi || 0), 228);
  if (activeIds.has("ri")) p.has_ri = true;
  if (activeIds.has("com1")) p.certs.com = "1";
  if (activeIds.has("exp1y")){
    const baseExpM = baseProf.exp_tier === "무경력" ? 0 : Math.max(0, Number(baseProf.exp_months || 0));
    const expMultMap = (SIM_PARAMS?.model?.exp_tier_mult) || {};
    p.exp_tier = "대병계약";
    p.exp_months = baseProf.exp_tier === "대병계약"
      ? baseExpM + 12
      : Math.round(baseExpM * ((expMultMap[baseProf.exp_tier] ?? 0.5) / (expMultMap["대병계약"] || 1.0))) + 12;
  }
  if (activeIds.has("bachelor") && p.degree === "3년제") p.degree = "3년제+전공심화";
  return p;
}

function getCombinedFocusDetail(){
  if (!SIM_FOCUS_DETAIL || !SIM_PARAMS || !SIM_LAST_PROF || SIM_ACTIVE_WIF_IDS.size === 0) return null;
  const hp = (SIM_PARAMS.hospitals || {})[SIM_FOCUS_DETAIL.name];
  if (!hp) return null;
  const modProf = applyWifModifiers(SIM_LAST_PROF, SIM_ACTIVE_WIF_IDS, hp);
  return predictHospital(SIM_FOCUS_DETAIL.name, SIM_PARAMS.model, hp, modProf);
}

function populateFocusSelect(){
  const sel = $("simFocusSel");
  if (!sel || !SIM_PARAMS) return;
  const eligible = simEligibleEntries();
  const names = eligible.map(([n]) => n);
  const nameSet = new Set(names);
  if (sel.options.length === names.length) { sel.value = SIM_FOCUS_HOSP; return; }
  const priority = ["서울아산병원","삼성서울병원","세브란스병원","서울대학교병원","가톨릭대학교 서울성모병원","분당서울대학교병원","고려대학교 안암병원","고려대학교 구로병원","아주대학교병원","중앙대학교광명병원"];
  const ordered = [...priority.filter(n => nameSet.has(n)), ...names.filter(n => !priority.includes(n)).sort((a,b)=>a.localeCompare(b,"ko"))];
  sel.innerHTML = ordered.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join("");
  sel.value = SIM_FOCUS_HOSP;
}

function simBandOf(rOrProb, cutFailed){
  const prob = (typeof rOrProb === "object" && rOrProb !== null) ? rOrProb.prob : rOrProb;
  const cf = (typeof rOrProb === "object" && rOrProb !== null) ? rOrProb.cut_failed : cutFailed;
  if (cf || prob < 35) return "low";
  if (prob < 65) return "amb";
  if (prob < 85) return "mid";
  return "ok";
}
function simLevelLabel(prob, cutFailed){
  const b = simBandOf(prob, cutFailed);
  return b === "ok" || b === "mid" ? "해볼 만" : b === "amb" ? "빠듯" : "어려움";
}

function renderWifPills(){
  const box = $("simWifPills");
  if (!box) return;
  const ch = SIM_ROI_CACHE[SIM_FOCUS_HOSP];
  const detail = SIM_FOCUS_DETAIL;
  const items = ch?.top || [];
  const validIds = new Set(items.map(x => x.id));
  [...SIM_ACTIVE_WIF_IDS].forEach(id => { if (!validIds.has(id)) SIM_ACTIVE_WIF_IDS.delete(id); });
  let html = `<button type="button" class="sim-wif-btn" data-wif-id="" aria-pressed="${SIM_ACTIVE_WIF_IDS.size===0}">현재 스펙</button>`;
  html += items.map(it => {
    const fromL = simLevelLabel(it.from, detail?.cut_failed);
    const toL = simLevelLabel(it.to, false);
    const tag = (fromL !== toL)
      ? `${fromL}→${toL}`
      : (it.scoreGain > 0 ? `+${it.scoreGain.toFixed(1)}점` : `${fromL}→${toL}`);
    return `<button type="button" class="sim-wif-btn" data-wif-id="${esc(it.id)}" aria-pressed="${SIM_ACTIVE_WIF_IDS.has(it.id)}">${esc(it.short)} <span class="d">${tag}</span></button>`;
  }).join("");
  box.innerHTML = html;
  box.querySelectorAll("[data-wif-id]").forEach(btn => btn.addEventListener("click", () => {
    const id = btn.dataset.wifId;
    if (!id){
      SIM_ACTIVE_WIF_IDS.clear();
    } else if (SIM_ACTIVE_WIF_IDS.has(id)){
      SIM_ACTIVE_WIF_IDS.delete(id);
    } else {
      SIM_ACTIVE_WIF_IDS.add(id);
    }
    renderWifPills();
    drawSimStageNow();
  }));
}

function updateSimHudHeader(detail, combinedDetail){
  if (!detail) return;
  const active = combinedDetail || detail;
  const band = simBandOf(active);
  const elP = $("simHudProb");
  elP.className = "sim-hud-prob p-" + band;
  const baseL = detail.exp_failed ? "경력 미달" : detail.pf_pass ? "서류 적부 통과" : simLevelLabel(detail.prob, detail.cut_failed);
  const curL = active.exp_failed ? "경력 미달" : active.pf_pass ? "서류 적부 통과" : simLevelLabel(active.prob, active.cut_failed);
  elP.textContent = (combinedDetail && baseL !== curL) ? `${baseL} → ${curL}` : curL;

  const myIdxNow = active.viz.myIdx;
  const cutIdxNow = active.viz.cutIdx;
  const gap = myIdxNow - cutIdxNow;
  const gapStr = `${gap >= 0 ? "+" : ""}${gap.toFixed(1)}점`;
  const nextStepLbl = (detail.stages || []).includes("필기") ? "전공 필기" : ((detail.stages || []).includes("AI·인성") ? "AI·인성" : "면접");
  if (active.exp_failed){
    $("simHudIter").textContent = `필수 임상경력 ${active.req_exp_months}개월 이상 미충족`;
  } else if (active.cut_failed){
    $("simHudIter").textContent = `공식 토익 ${active.official_toeic_cut}점 미달${active.toeic_alt_speak ? ` (또는 ${active.toeic_alt_speak}+)` : ""}`;
  } else if (active.pf_pass){
    $("simHudIter").textContent = `자격·어학 충족 시 서류 통과 · 본게임은 ${nextStepLbl}`;
  } else if (combinedDetail){
    $("simHudIter").textContent = `적용 후 ${myIdxNow.toFixed(1)} · 컷 ${cutIdxNow.toFixed(1)} (${gapStr})`;
  } else {
    $("simHudIter").textContent = `내 점수 ${myIdxNow.toFixed(1)} · 컷 ${cutIdxNow.toFixed(1)} (${gapStr})`;
  }
  const pills = [
    detail.regime === "pass_fail_screen"
      ? `<span class="sim-hud-pill live">서류 적부 (공식 기준)</span>`
      : simBasisTag(detail),
  ];
  if (detail.regime === "pass_fail_screen") pills.push(`<span class="sim-hud-pill">${esc(nextStepLbl)} 별도</span>`);
  if (detail.official_toeic_cut > 0) pills.push(`<span class="sim-hud-pill ${active.cut_failed ? "warn" : ""}">공식 토익 ${detail.official_toeic_cut}+${detail.toeic_alt_speak ? ` / ${detail.toeic_alt_speak}+` : ""}</span>`);
  if (detail.kuksi_weight > 0) pills.push(`<span class="sim-hud-pill">국시 반영</span>`);
  $("simHudBadges").innerHTML = pills.join("");
}

function renderScoreVsCutBar(detail, combinedDetail){
  if (!detail || !detail.viz) return;
  const v = detail.viz;
  const myIdx = Math.max(0, Math.min(100, v.myIdx));
  const cutIdx = Math.max(0, Math.min(100, v.cutIdx));
  const wifIdx = combinedDetail?.viz ? Math.max(myIdx, Math.min(100, combinedDetail.viz.myIdx)) : myIdx;
  const gain = Math.max(0, Math.round((wifIdx - myIdx) * 10) / 10);

  const active = combinedDetail || detail;
  const band = simBandOf(active);
  const myBar = $("simMyBar");
  myBar.className = "sim-cmp-fill" + (band === "ok" ? " is-ok" : band === "amb" ? " is-amb" : band === "low" ? " is-low" : "");
  myBar.style.width = myIdx + "%";

  const gainBar = $("simGainBar");
  gainBar.style.left = myIdx + "%";
  gainBar.style.width = gain + "%";

  $("simCutPin").style.left = cutIdx + "%";
  $("simCutBar").style.width = cutIdx + "%";

  const gap = Math.round((myIdx - cutIdx) * 10) / 10;
  const gapTxt = `${gap >= 0 ? "+" : ""}${gap.toFixed(1)}점`;
  const wifGap = Math.round((wifIdx - cutIdx) * 10) / 10;
  const wifGapTxt = `${wifGap >= 0 ? "+" : ""}${wifGap.toFixed(1)}점`;
  if (active.pf_pass){
    $("simMyScoreVal").textContent = "면허·공식 어학 충족 (서류 적부 통과)";
    $("simCutScoreVal").textContent = detail.official_toeic_cut > 0
      ? `공식 토익 ${detail.official_toeic_cut}+${detail.toeic_alt_speak ? ` 또는 ${detail.toeic_alt_speak}+` : ""}`
      : "면허·블라인드 적격 기준";
  } else {
    $("simMyScoreVal").textContent = (combinedDetail && gain > 0)
      ? `${myIdx.toFixed(1)} → ${wifIdx.toFixed(1)}점 (+${gain.toFixed(1)}, 컷 대비 ${wifGapTxt})`
      : `${myIdx.toFixed(1)}점 (컷 대비 ${gapTxt})`;
    $("simCutScoreVal").textContent = `${cutIdx.toFixed(1)}점`;
  }

  const warnEl = $("simCutWarn");
  const curProf = SIM_LAST_PROF || loadSimProfile();
  const isFreshOlder = Number(curProf.age || 0) >= 28 && (curProf.exp_tier === "무경력" || Number(curProf.exp_months || 0) < 6);
  const isBlindHosp = detail.regime === "pass_fail_screen" || detail.tier === "공공·의료원" || !!((APP.intel?.hospitals || {})[detail.name]?.blind?.type || findHospitalIntel(detail.name)?.data?.blind?.type);
  if (active.exp_failed){
    warnEl.hidden = false;
    warnEl.textContent = `공식 필수 자격(종합병원 임상경력 ${active.req_exp_months}개월 이상) 미충족으로 현재 경력으로는 정규 공채 지원이 어렵습니다.`;
  } else if (active.cut_failed){
    warnEl.hidden = false;
    warnEl.textContent = `공식 어학 기준(토익 ${active.official_toeic_cut}점${detail.toeic_alt_speak ? ` 또는 스피킹 ${detail.toeic_alt_speak}+` : ""}) 미달로 서류 자동 탈락입니다.`;
  } else if (active.exp_varies_warn && active.exp_policy_note){
    warnEl.hidden = false;
    warnEl.textContent = `공고별 상이 안내: ${active.exp_policy_note}`;
  } else if (isFreshOlder && !isBlindHosp && curProf.track === "정규직"){
    warnEl.hidden = false;
    warnEl.textContent = `참고 (만 ${curProf.age}세·무경력): 비블라인드 사립 정규직은 신졸 연령이 불리할 수 있어 블라인드 국립대·공공병원·계약직 경력 병행을 권장합니다. (임의 감점 미적용)`;
  } else {
    warnEl.hidden = true;
  }
}

function renderStageFlowBar(detail){
  const el = $("simFlowBar");
  if (!el || !detail) return;
  const stages = detail.stages || ["서류", "면접"];
  const stepsHtml = stages.map((st, idx) =>
    `<span class="sim-step-pill ${idx===0?"is-doc":""}">${esc(st)}</span>`
  ).join(`<span class="sim-step-arr">→</span>`);
  const noticeHtml = detail.has_next_exam
    ? `<span class="sim-stage-notice">이 확률은 서류 단계 기준</span>`
    : "";
  const formulaHtml = detail.scoring_formula
    ? `<div class="sim-flow-note" style="color:var(--ink);font-weight:600">정량 기준: ${esc(detail.scoring_formula)}</div>`
    : "";
  const noteHtml = detail.stage_note
    ? `<div class="sim-flow-note">${esc(detail.stage_note)}</div>`
    : "";
  el.innerHTML = `<div class="sim-flow-steps">${stepsHtml}</div>${noticeHtml}${formulaHtml}${noteHtml}`;
  el.hidden = false;
}

function drawSimStageNow(){
  if (!SIM_FOCUS_DETAIL || !SIM_FOCUS_DETAIL.viz) return;
  const combined = getCombinedFocusDetail();
  updateSimHudHeader(SIM_FOCUS_DETAIL, combined);
  renderStageFlowBar(SIM_FOCUS_DETAIL);
  renderScoreVsCutBar(SIM_FOCUS_DETAIL, combined);
}

function runSimAll(){
  const check = validateAndReadSimForm();
  const warnBox = $("simValidWarn");
  if (!check.ok){
    warnBox.textContent = check.error;
    warnBox.hidden = false;
    $("simStage").hidden = true;
    $("simKpiGrid").hidden = true;
    $("simList").hidden = true;
    $("emptySim").hidden = true;
    $("simMeta").textContent = check.error;
    return;
  }
  warnBox.hidden = true;
  $("simStage").hidden = false;
  $("simKpiGrid").hidden = false;
  $("simList").hidden = false;

  const prof = check.profile;
  SIM_LAST_PROF = prof;
  saveSimProfile(prof);
  if (!SIM_PARAMS){ ensureSimLoaded(); return; }

  const eligible = simEligibleEntries();
  const results = eligible.map(([name, hp]) =>
    predictHospital(name, SIM_PARAMS.model, hp, prof)
  );
  SIM_RESULTS = results;
  SIM_ROI_CACHE = {};
  populateFocusSelect();

  const focusName = (SIM_PARAMS.hospitals[SIM_FOCUS_HOSP] && SIM_PARAMS.hospitals[SIM_FOCUS_HOSP].tier !== "일반종합" && SIM_PARAMS.hospitals[SIM_FOCUS_HOSP].tier !== "검진·기관")
    ? SIM_FOCUS_HOSP : (results[0]?.name || "");
  SIM_FOCUS_HOSP = focusName;
  SIM_FOCUS_DETAIL = results.find(r => r.name === focusName) || results[0] || null;
  if ($("simFocusSel")) $("simFocusSel").value = SIM_FOCUS_HOSP;

  if (SIM_FOCUS_HOSP){
    SIM_ROI_CACHE[SIM_FOCUS_HOSP] = computeSpecChanges(SIM_FOCUS_HOSP, prof);
  }
  if (SIM_OPEN_HOSP && SIM_OPEN_HOSP !== SIM_FOCUS_HOSP){
    SIM_ROI_CACHE[SIM_OPEN_HOSP] = computeSpecChanges(SIM_OPEN_HOSP, prof);
  }

  $("simMeta").textContent = `${results.length}개 병원 자동 계산 완료 · 일반종합·검진기관 제외`;
  renderWifPills();
  drawSimStageNow();
  renderSimResults();
}

function focusSimHospital(hospName){
  if (!hospName || !SIM_PARAMS) return;
  const check = validateAndReadSimForm();
  if (!check.ok) return;
  SIM_LAST_PROF = check.profile;
  SIM_FOCUS_HOSP = hospName;
  SIM_ACTIVE_WIF_IDS.clear();
  if ($("simFocusSel")) $("simFocusSel").value = hospName;
  SIM_FOCUS_DETAIL = SIM_RESULTS.find(r => r.name === hospName) || predictHospital(hospName, SIM_PARAMS.model, SIM_PARAMS.hospitals[hospName], check.profile);
  SIM_ROI_CACHE[hospName] = computeSpecChanges(hospName, check.profile);
  renderWifPills();
  drawSimStageNow();
  renderSimResults();
}

function dataGradeOrder(g){
  return g === "실측앵커" ? 0 : g === "표본보정" ? 1 : 2;
}

// 추정의 근거가 얼마나 되는지 목록에서 바로 보이게 한다
function simBasisTag(r){
  if (scoreRule(r.name)?.type === "quant") return `<span class="sim-tag basis-real">공식 배점표 있음</span>`;
  if (r.data_grade === "실측앵커") return `<span class="sim-tag basis-real">근거: 실측</span>`;
  if (r.data_grade === "표본보정") return `<span class="sim-tag basis-some">근거: ${r.sample_n ? `표본 ${r.sample_n}건` : "일부 표본"}</span>`;
  return `<span class="sim-tag basis-guess" title="합격 표본이 5건 미만이에요">표본 부족</span>`;
}

function renderSimResults(){
  const focus = SIM_FOCUS_DETAIL;
  if (focus && $("simStage")) $("simStage").hidden = !!scoreRule(focus.name)?.source || focus.pf_pass || (focus.data_grade === "티어추정" && !focus.cut_failed && !focus.exp_failed);
  const cnts = { ok:0, mid:0, amb:0, low:0 };
  SIM_RESULTS.forEach(r => cnts[simVerdict(r).band]++);
  $("simCntOk").textContent = cnts.ok + "곳";
  $("simCntMid").textContent = cnts.mid + "곳";
  $("simCntAmb").textContent = cnts.amb + "곳";
  $("simCntLow").textContent = cnts.low + "곳";
  $("bSim").textContent = SIM_RESULTS.length || simEligibleEntries().length;

  const q = ($("simQ").value || "").trim().toLowerCase();
  const tier = $("simTier").value || "";
  const reg = $("simRegion").value || "";
  const grade = $("simGrade").value || "";
  const sortBy = $("simSort").value || "tier_group";
  const tierRank = t => ({ "상급종합": 0, "2차대학": 1, "공공·의료원": 2, "검진·기관": 3 }[t] ?? 9);
  const tierTitle = t => ({ "상급종합": "상급종합병원", "2차대학": "2차 대학병원", "공공·의료원": "공공·의료원·보훈", "검진·기관": "검진·유관기관" }[t] || t);

  let list = SIM_RESULTS.filter(r => {
    if (SIM_BAND && simVerdict(r).band !== SIM_BAND) return false;
    if (tier && r.tier !== tier) return false;
    if (reg && r.region !== reg) return false;
    if (grade && r.data_grade !== grade) return false;
    if (q && !textHit(`${r.name} ${r.region||""}`.toLowerCase(), q)) return false;
    return true;
  });

  list.sort((a, b) => {
    if (sortBy === "tier_group") return (tierRank(a.tier) - tierRank(b.tier)) || (dataGradeOrder(a.data_grade) - dataGradeOrder(b.data_grade)) || (b.prob - a.prob) || ((b.beds||0) - (a.beds||0));
    if (sortBy === "grade_prob") return (dataGradeOrder(a.data_grade) - dataGradeOrder(b.data_grade)) || (b.prob - a.prob) || ((b.beds||0) - (a.beds||0));
    if (sortBy === "prob_asc") return (a.prob - b.prob) || a.name.localeCompare(b.name, "ko");
    if (sortBy === "beds_desc") return ((b.beds||0) - (a.beds||0)) || (b.prob - a.prob);
    if (sortBy === "name") return a.name.localeCompare(b.name, "ko");
    return (b.prob - a.prob) || ((b.beds||0) - (a.beds||0));
  });

  $("emptySim").hidden = list.length > 0;
  const curProf = SIM_LAST_PROF || loadSimProfile();
  const isFreshOlder = Number(curProf.age || 0) >= 28 && (curProf.exp_tier === "무경력" || Number(curProf.exp_months || 0) < 6);
  const grouped = sortBy === "tier_group" && !tier;
  const renderSimRow = r => {
    const vd = simVerdict(r), band = vd.band;
    const barColor = band === "ok" ? "var(--ok)" : band === "amb" ? "var(--amber)" : band === "low" ? "var(--warn)" : "var(--faint)";
    const isOpen = SIM_OPEN_HOSP === r.name;
    const ch = SIM_ROI_CACHE[r.name];
    const isBlindHosp = r.regime === "pass_fail_screen" || r.tier === "공공·의료원" || !!((APP.intel?.hospitals || {})[r.name]?.blind?.type || findHospitalIntel(r.name)?.data?.blind?.type);
    let roiHtml = "";
    if (isOpen){
      const ageHintHtml = (isFreshOlder && !isBlindHosp && curProf.track === "정규직")
        ? `<div class="sim-age-note">참고(만 ${curProf.age}세·무경력): 비블라인드 사립 정규직은 신졸 연령이 불리할 수 있어 블라인드 국립대·계약직 경력 병행을 권장합니다.</div>`
        : "";
      roiHtml = `
        <div class="sim-roi-box">
          <div style="font-size:11.5px;color:var(--muted)"><strong>전형 단계:</strong> ${esc((scoreRule(r.name)?.stages || r.stages || ["서류","면접"]).join(" → "))}${r.stage_note && !scoreRule(r.name)?.source ? " · " + esc(r.stage_note) : ""}</div>
          ${simDetailHtml(r, curProf, ch)}
          ${ageHintHtml}
          <div style="margin-top:8px"><button type="button" class="btn sm" data-sim-intel="${esc(r.name)}">병원 상세 보기</button></div>
        </div>`;
    }
    const stageStr = (scoreRule(r.name)?.stages || r.stages || ["서류", "면접"]).join("→");
    return `<div class="sim-item ${isOpen ? "is-open" : ""}">
      <button type="button" class="sim-row" data-sim-hosp="${esc(r.name)}">
        <div class="sim-left">
          <div class="sim-name-row">
            <span class="sim-name">${esc(r.name)}</span>
            ${r.region ? `<span class="sim-reg">${esc(r.region)}</span>` : ""}
            ${!grouped ? `<span class="sim-tag">${esc(r.tier)}</span>` : ""}
          </div>
          <div class="sim-sub">
            ${simBasisTag(r)}
            <span>${esc(stageStr)}</span>
            ${r.req_exp_months > 0 ? `<span class="sim-tag${r.exp_failed ? " is-fail" : ""}">경력 ${r.req_exp_months}개월+</span>` : ""}
            ${r.exp_varies_warn ? `<span class="sim-tag" title="${esc(r.exp_policy_note)}">경력 공고별 상이</span>` : ""}
            ${r.official_toeic_cut > 0 ? `<span class="sim-tag${r.cut_failed && !r.exp_failed ? " is-fail" : ""}">토익 ${r.official_toeic_cut}+</span>` : ""}
            ${r.kuksi_weight > 0 ? `<span class="sim-tag">국시반영</span>` : ""}
            ${isFreshOlder && isBlindHosp ? `<span class="sim-tag is-blind">연령 블라인드</span>` : ""}
          </div>
        </div>
        <div class="sim-right">
          <div class="sim-prob p-${band}">${esc(vd.text)}</div>
          <div class="sim-range">${esc(vd.sub)}</div>
          ${vd.pct == null ? "" : `<div class="sim-bar"><i style="width:${Math.min(100, Math.max(0, vd.pct))}%;background:${barColor}"></i></div>`}
        </div>
      </button>
      ${roiHtml}
    </div>`;
  };

  if (grouped){
    const tiers = ["상급종합", "2차대학", "공공·의료원"];
    const knownSet = new Set(tiers);
    const extraTiers = [...new Set(list.map(r => r.tier).filter(t => !knownSet.has(t)))];
    $("simList").innerHTML = [...tiers, ...extraTiers].map(tk => {
      const grp = list.filter(r => r.tier === tk);
      if (!grp.length) return "";
      return `<div class="sim-tier-head"><span>${esc(tierTitle(tk))}</span><span class="n">${grp.length}</span></div>` +
        grp.map(renderSimRow).join("");
    }).join("");
  } else {
    $("simList").innerHTML = list.map(renderSimRow).join("");
  }

  $("simList").querySelectorAll("[data-sim-hosp]").forEach(btn => btn.addEventListener("click", () => {
    const hname = btn.dataset.simHosp;
    SIM_OPEN_HOSP = (SIM_OPEN_HOSP === hname) ? "" : hname;
    if (SIM_OPEN_HOSP) focusSimHospital(SIM_OPEN_HOSP);
    else renderSimResults();
  }));
  bindScoreInputs($("simList"));
  $("simList").querySelectorAll("[data-sim-intel]").forEach(btn => btn.addEventListener("click", (e) => {
    e.stopPropagation();
    openIntelSheet(btn.dataset.simIntel);
  }));
}


function initSim(){
$("tSim").addEventListener("click", () => { setTab("sim"); ensureSimLoaded(); });
$("btnResetSim").addEventListener("click", () => {
  try { localStorage.removeItem(SIM_STORAGE_KEY); } catch (e) {}
  writeSimForm(SIM_DEFAULTS);
  renderSimExpiryNote(SIM_DEFAULTS);
  markSyncMeta("sim_ts");
  scheduleSyncPush();
  runSimAll();
  if (ALT_DATA && ALT_DATA.tracks) renderAltTab();
  if (typeof renderJobs === "function" && APP.docs?.jobs?.length) renderJobs();
  toast("내 스펙을 초기값으로 되돌렸어요.", "ok");
});
$("simFocusSel").addEventListener("change", () => focusSimHospital($("simFocusSel").value));
$("simExpTier").addEventListener("change", () => {
  const isNone = $("simExpTier").value === "무경력";
  $("simExpMonths").disabled = isNone;
  if (isNone) $("simExpMonths").value = 0;
  else if (Number($("simExpMonths").value || 0) === 0) $("simExpMonths").value = 12;
});
["simDegree","simGpa","simToeic","simExpTier","simExpMonths","simDept","simTrack","simKuksi","simRankNo","simRankOf","simAge","simRiLevel","simToeicDate","simLicenseDate"].forEach(id => {
  if (!$(id)) return;
  $(id).addEventListener("input", () => {
    clearTimeout(SIM_DEBOUNCE);
    if (id.startsWith("simRank")) renderRankOut(readRankInputs());
    SIM_DEBOUNCE = setTimeout(() => {
      const check = validateAndReadSimForm();
      if (check.ok){
        renderSimExpiryNote(check.profile);
        updateSimExtBadge(normalizeAltCerts(check.profile));
      }
      runSimAll();
      if (ALT_DATA && ALT_DATA.tracks) renderAltTab();
      if (typeof renderJobs === "function" && APP.docs?.jobs?.length) renderJobs();
    }, 120);
  });
  $(id).addEventListener("change", () => {
    const check = validateAndReadSimForm();
    if (check.ok){
      renderSimExpiryNote(check.profile);
      updateSimExtBadge(normalizeAltCerts(check.profile));
    }
    runSimAll();
    if (ALT_DATA && ALT_DATA.tracks) renderAltTab();
    if (typeof renderJobs === "function" && APP.docs?.jobs?.length) renderJobs();
  });
});
["simHist","simCom","simSpeak","simGtelp","simIelts","simGrad","simNcsEdu","simDataCert","simNdt","simRa","simUs","simUw","simFlagDrive","simFlagNuc","simFlagRpe","simFlagBme","simFlagCro","simFlagKor"].forEach(id => {
  const el = $(id);
  if (!el) return;
  el.addEventListener("change", () => {
    const check = validateAndReadSimForm();
    const prof = check.ok ? check.profile : { ...loadSimProfile(), certs: readSimCertsFromDom() };
    saveSimProfile(prof);
    updateSimExtBadge(normalizeAltCerts(prof));
    if (SIM_PARAMS && (id === "simCom" || id === "simSpeak" || id === "simDataCert")) runSimAll();
    if (ALT_DATA && ALT_DATA.tracks) renderAltTab();
  });
});
["simTier","simRegion","simGrade","simSort"].forEach(id => $(id).addEventListener("input", () => renderSimResults()));
$("simQ").addEventListener("input", debounced(() => renderSimResults()));
document.querySelectorAll("#simKpiGrid [data-sband]").forEach(btn => btn.addEventListener("click", () => {
  const b = btn.dataset.sband;
  SIM_BAND = SIM_BAND === b ? "" : b;
  document.querySelectorAll("#simKpiGrid [data-sband]").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.sband === SIM_BAND)));
  renderSimResults();
}));

}
