// 병원 정보·상세 시트·조감도·사진/로고 캐시. 화면 연결은 index.html 이 initIntel()을 부를 때 한다.
// 채용공고의 표기가 병원 정보 이름과 다른 곳 (같은 병원으로 확인한 것만)
const ORG_ALIAS = {
  "(복)양친사회복지회 성남중앙병원": "성남중앙병원",
  "/지샘병원": "지샘병원",
  "검단 탑 종합병원": "검단탑병원",
  "천주교부산교구메리놀병원": "메리놀병원",
  "H+양지병원": "에이치플러스양지병원",
  "부민서울병원": "서울 부민병원",
  "정병원": "성남정병원"
};

// 병원 정보 전체를 아직 안 받았으면 받아 온다 (상세창·병원정보·취준 탭에서 부른다)
let INTEL_FULL_P = null;
function ensureIntel(){
  if (!APP.intel?.partial) return Promise.resolve(APP.intel);
  if (!INTEL_FULL_P){
    const url = LOCAL_MODE ? "/api/intel" : "./hospital_intel.json";
    INTEL_FULL_P = fetch(url, { cache: "no-cache" }).then(r => r.ok ? r.json() : null)
      .then(full => { if (full && APP.intel?.partial){ APP.intel = LOCAL_MODE ? full : withPrivIntel(full); } return APP.intel; })
      .catch(() => APP.intel).finally(() => { INTEL_FULL_P = null; });
  }
  return INTEL_FULL_P;
}
function findHospitalIntel(orgName){
  const map = APP.intel?.hospitals || {};
  if (map[orgName]) return { name: orgName, data: map[orgName] };
  const alias = ORG_ALIAS[orgName];
  if (alias && map[alias]) return { name: alias, data: map[alias] };
  // 이름이 바로 안 맞을 때 병원 287곳을 매번 정규식으로 돌리면 의원 목록에서 화면이 멈칫해서, 한 번 만든 표를 쓴다
  if (HI_CACHE.map !== map){
    HI_CACHE = { map, norm: new Map(), hit: new Map() };
    for (const k of Object.keys(map)){ const n = normOrgKey(k); if (n && !HI_CACHE.norm.has(n)) HI_CACHE.norm.set(n, k); }
  }
  let k = HI_CACHE.hit.get(orgName);
  if (k === undefined){ const t = normOrgKey(orgName); k = (t && HI_CACHE.norm.get(t)) || null; HI_CACHE.hit.set(orgName, k); }
  return k ? { name: k, data: map[k] } : null;
}
let HI_CACHE = { map: null, norm: null, hit: null };

let LAST_SHEET_FOCUS = null;
let INTEL_CMP = []; // 2-10: 병원 2~3곳 비교 목록
let _SHEET_PUSHED_STATE = false;
function showSheetModal(){
  LAST_SHEET_FOCUS = document.activeElement;
  $("intelModal").hidden = false;
  document.body.style.overflow = "hidden";
  if ($("sheetBody")) $("sheetBody").scrollTop = 0;
  if (!_SHEET_PUSHED_STATE){
    try { history.pushState({ radSheet: 1 }, ""); _SHEET_PUSHED_STATE = true; } catch (e) {}
  }
  setTimeout(() => { try { $("btnCloseSheet")?.focus(); } catch (e) {} }, 20);
}
function closeSheetModal(fromPop=false){
  $("intelModal").hidden = true;
  document.body.style.overflow = "";
  if (!fromPop && _SHEET_PUSHED_STATE){
    _SHEET_PUSHED_STATE = false;
    try { if (history.state && history.state.radSheet) history.back(); } catch (e) {}
  } else {
    _SHEET_PUSHED_STATE = false;
  }
  if (LAST_SHEET_FOCUS && typeof LAST_SHEET_FOCUS.focus === "function"){
    try { LAST_SHEET_FOCUS.focus(); } catch (e) {}
  }
  LAST_SHEET_FOCUS = null;
}
window.addEventListener("popstate", () => {
  if ($("intelModal") && !$("intelModal").hidden) closeSheetModal(true);
});

async function openIntelSheet(orgName, initialCat=""){
  if (APP.intel?.partial) await ensureIntel();
  const found = findHospitalIntel(orgName);
  if (!found){ toast("해당 병원의 수집된 정보가 아직 없습니다."); return; }
  SHEET_HOSP = found.name;
  SHEET_CAT = initialCat;
  renderIntelSheet();
  showSheetModal();
}

let LOGOS = null, LOGOS_NORM = null, logosLoading = false;
function lookupLogo(key){
  if (!LOGOS || !key) return null;
  if (LOGOS[key]) return LOGOS[key];
  if (!LOGOS_NORM){
    LOGOS_NORM = {};
    Object.entries(LOGOS).forEach(([k, v]) => { LOGOS_NORM[k.replace(/\s+/g, "")] = v; });
  }
  return LOGOS_NORM[String(key).replace(/\s+/g, "")] || null;
}
async function loadLogos(){
  if (logosLoading) return;
  logosLoading = true;
  try {
    const r = await fetch("./logos.json", { cache: "no-cache" });
    if (r.ok){ LOGOS = (await r.json()).logos || {}; LOGOS_NORM = null; prefetchLogos(); if (!$("intelModal").hidden && SHEET_HOSP) setSheetLogo(SHEET_HOSP); if (!$("pAlt").hidden) renderAltTab(); }
  } catch(e){}
  logosLoading = false;
}

const BLIND_LABEL = {grade:"블라인드 · 과목 성적 기재", gpa:"블라인드 · 학점 점수 반영", nograde:"블라인드 · 학점 안 봄", unknown:"블라인드 · 학점 반영 미확인"};
function blindMatch(h, mode){
  const t = h?.blind?.type;
  if (!mode) return true;
  if (!t) return false;
  if (mode === "grade") return t === "grade" || t === "gpa";
  return mode === "any" || t === mode;
}
function modMatch(h, mod){
  if (!mod) return true;
  if (!h) return false;
  if (Array.isArray(h.mods)) return h.mods.includes(mod);
  return Number((h.equipment_counts || {})[mod] || 0) > 0;
}

// 병원 수집 감시 수준: 직접 감시 / 채용 사이트로만 / 미감시
function hospitalCoverage(name, h){
  const nk = normOrgKey(name);
  const tracked = (APP.docs?.hospitals || []).find(x => x.active && normOrgKey(x.name) === nk && !/^(saramin|jobkorea|medijob|nursejob|work24|alio_public|incruit)/.test(x.portal_id || ""));
  if (tracked) return { code: "direct", label: "직접 감시", cls: "ok", tracked };
  const inJobs = (APP.docs?.jobs || []).some(j => normOrgKey(j.org) === nk);
  if (inJobs || h?.tier === "공공·의료원") return { code: "agg", label: "채용 사이트로만", cls: "amber", tracked: null };
  return { code: "none", label: "미감시", cls: "muted", tracked: null };
}

// 2-2: 병원 채용 이력 (jobs.json hospitals[].history)
function hospitalHistory(name){
  const nk = normOrgKey(name);
  const matches = (APP.docs?.hospitals || []).filter(x => normOrgKey(x.name) === nk && x.history && x.history.total > 0);
  if (!matches.length) return null;
  matches.sort((a, b) => (b.history.total || 0) - (a.history.total || 0));
  return matches[0].history;
}
function historyPeakLine(hist){
  if (!hist || !hist.total) return "";
  const counts = {};
  if (hist.by_month && Object.keys(hist.by_month).length){
    Object.entries(hist.by_month).forEach(([mm, v]) => { counts[Number(mm)] = (v.reg || 0) + (v.other || 0); });
  } else {
    (hist.recent || []).forEach(r => { const mm = Number(String(r.month || "").slice(5, 7)); if (mm) counts[mm] = (counts[mm] || 0) + 1; });
  }
  const top = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 3).map(([m]) => Number(m)).sort((a, b) => a - b);
  if (top.length) return `보통 ${top.join("·")}월 채용 (누적 ${hist.total}건${hist.regular ? ` · 정규 ${hist.regular}` : ""})`;
  return hist.last_month ? `최근 ${hist.last_month} 채용 (누적 ${hist.total}건)` : `누적 ${hist.total}건`;
}
function renderHistorySection(hist){
  if (!hist || !hist.total) return "";
  const bm = {};
  if (hist.by_month && Object.keys(hist.by_month).length){
    Object.entries(hist.by_month).forEach(([mm, v]) => { bm[Number(mm)] = { reg: v.reg || 0, other: v.other || 0 }; });
  } else {
    (hist.recent || []).forEach(r => {
      const mm = Number(String(r.month || "").slice(5, 7));
      if (!mm) return;
      bm[mm] = bm[mm] || { reg: 0, other: 0 };
      if (r.type === "정규직") bm[mm].reg++; else bm[mm].other++;
    });
  }
  const maxV = Math.max(1, ...Array.from({ length: 12 }, (_, i) => (bm[i+1]?.reg || 0) + (bm[i+1]?.other || 0)));
  const bars = Array.from({ length: 12 }, (_, i) => {
    const m = i + 1, reg = bm[m]?.reg || 0, oth = bm[m]?.other || 0, tot = reg + oth;
    const hPx = tot ? Math.max(8, Math.round(tot / maxV * 48)) : 2;
    const regPx = tot ? Math.round(reg / tot * hPx) : 0;
    const othPx = tot ? Math.max(0, hPx - regPx) : 0;
    return `<div class="hist-col" title="${m}월: 정규 ${reg}건 · 계약/기타 ${oth}건"><div class="hist-stk" style="height:${hPx}px">${regPx ? `<div class="hist-reg" style="height:${regPx}px"></div>` : ""}${othPx ? `<div class="hist-oth" style="height:${othPx}px"></div>` : ""}</div><span class="hist-m">${m}</span></div>`;
  }).join("");
  const rec = (hist.recent || []).slice(0, 5);
  return `<div class="sheet-sec"><h3 class="sheet-sec-title">채용 이력 <span style="color:var(--faint);font-weight:500">(누적 ${hist.total}건 · 정규 ${hist.regular || 0}건)</span></h3>
    <div class="exam-box">
      <div style="display:flex;justify-content:space-between;align-items:center;font-size:11.5px;color:var(--faint);margin-bottom:4px">
        <span>${esc(historyPeakLine(hist))}</span>
        <span><span style="color:var(--accent)">■</span> 정규 · <span style="color:var(--amber)">■</span> 계약/기타</span>
      </div>
      <div class="hist-bars">${bars}</div>
      ${rec.length ? `<ul class="hist-rec">${rec.map(r => `<li><b>${esc(r.month || "-")}</b> ${r.type ? `[${esc(r.type)}] ` : ""}${esc(r.field || "")}</li>`).join("")}</ul>` : ""}
    </div></div>`;
}

// 2-10: 병원 2~3곳 나란히 비교 모달
function openHospitalCompare(){
  if (INTEL_CMP.length < 2){ toast("비교할 병원을 2~3곳 선택해 주세요."); return; }
  SHEET_HOSP = "";
  const items = INTEL_CMP.map(nm => ({ name: nm, h: (APP.intel?.hospitals || {})[nm] || {} }));
  $("sheetTitle").textContent = `병원 비교 (${items.length}곳)`;
  setSheetLogo("");
  $("sheetSub").innerHTML = items.map(x => `<span class="icat-tag">${esc(x.name)}</span>`).join("");
  const row = (lbl, fn) => `<tr><th>${lbl}</th>${items.map(x => `<td>${fn(x)}</td>`).join("")}</tr>`;
  $("sheetBody").innerHTML = `<div style="overflow-x:auto"><table class="cmp-tbl">
    <thead><tr><th>항목</th>${items.map(x => `<td><b>${esc(x.name)}</b></td>`).join("")}</tr></thead>
    <tbody>
      ${row("등급·병상", x => `${esc(x.h.tier || "-")}${x.h.beds ? ` · ${Number(x.h.beds).toLocaleString()}병상` : ""}`)}
      ${row("위치", x => esc(x.h.place || x.h.region || "-"))}
      ${row("블라인드", x => esc(x.h.blind ? (BLIND_LABEL[x.h.blind.type] || "블라인드") : "일반/미기재"))}
      ${row("공인영어", x => esc(x.h.apply_meta?.toeic || "-"))}
      ${row("필기·역검", x => esc(x.h.apply_meta?.test || "-"))}
      ${row("국시 반영", x => esc(x.h.apply_meta?.kuksi || "-"))}
      ${row("중복지원", x => esc(x.h.group_policy || "특이사항 없음"))}
      ${row("채용 이력", x => esc(historyPeakLine(hospitalHistory(x.name)) || "-"))}
      ${row("보유 장비", x => { const ec = x.h.equipment_counts || {}; return ["MRI","CT","Angio","RT","NM"].filter(k => ec[k] > 0).map(k => `${k} ${ec[k]}`).join(" · ") || "-"; })}
    </tbody></table></div>`;
  $("sheetFootNote").textContent = "병원 최대 3곳 나란히 비교";
  $("sheetFootActs").innerHTML = `<button type="button" class="btn sm" id="btnClearCmp">선택 비우기</button>`;
  $("btnClearCmp")?.addEventListener("click", () => { INTEL_CMP = []; closeSheetModal(); renderIntelTab(); });
  showSheetModal();
}
function renderIntelCmpBar(){
  const bar = $("intelCmpBar"); if (!bar) return;
  if (!INTEL_CMP.length){ bar.hidden = true; bar.innerHTML = ""; return; }
  bar.hidden = false;
  bar.innerHTML = `<span style="font-size:12px;font-weight:700">비교 선택 (${INTEL_CMP.length}/3):</span>` +
    INTEL_CMP.map(nm => `<span class="icat-tag">${esc(nm)}</span>`).join("") +
    `<button type="button" class="btn sm primary" id="btnRunCmp" style="margin-left:auto"${INTEL_CMP.length < 2 ? " disabled" : ""}>나란히 비교</button>` +
    `<button type="button" class="btn sm" id="btnResetCmp">초기화</button>`;
  $("btnRunCmp")?.addEventListener("click", openHospitalCompare);
  $("btnResetCmp")?.addEventListener("click", () => { INTEL_CMP = []; renderIntelTab(); });
}

// 폰에서는 창이 길어져서, 지원 조건(블라인드·지원 요건)만 펴 두고 나머지는 제목을 눌러 펴게 한다
function foldSheetSections(){
  if (!matchMedia("(max-width: 640px)").matches) return;
  $("sheetBody").querySelectorAll(".sheet-sec").forEach(sec => {
    const h = sec.querySelector(".sheet-sec-title");
    if (!h || /블라인드|지원 요건|채용$/.test(h.textContent.trim())) return;
    sec.classList.add("is-fold");
    h.classList.add("is-toggle");
    h.tabIndex = 0;
    h.setAttribute("role", "button");
    h.setAttribute("aria-expanded", "false");
    const flip = () => h.setAttribute("aria-expanded", String(!sec.classList.toggle("is-fold")));
    h.addEventListener("click", flip);
    h.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " "){ e.preventDefault(); flip(); } });
  });
}

// 장비 클릭 시 간단 설명 (주요 임상 모델 사전 + 제조사/모달리티 자동 분석)
const EQ_MODELS = [
  // MRI
  [/NAEOTOM\s*Alpha/i, "Siemens · 광자계수 CT (PCCT)", "세계 최초 임상용 광자계수(Photon-Counting) CT. 기존 대비 초저선량·초고해상도(0.2mm)와 상시 스펙트럴 영상 구현.", "최신 하이엔드 CT 도입 병원 — 면접 시 초저선량·스펙트럴 강점 언급 유리"],
  [/MAGNETOM\s*Terra/i, "Siemens · 7.0T 초고자장 MRI", "국내 소수 상급종합병원만 보유한 7T 연구·정밀 뇌신경 전용 MRI. 미세 해부학·기능적 MRI(fMRI) 최상위 해상도.", "최첨단 뇌신경 연구 인프라 보유 병원"],
  [/MAGNETOM\s*Vida/i, "Siemens · 3.0T 플래그십 MRI", "BioMatrix 호흡·심박 자동 감지 센서와 70cm 와이드 보어를 탑재한 지멘스 주력 3.0T MRI. 복부·심장 검사 효율이 높음.", "빅5·상급종합 대표 3T 기종 — BioMatrix·Compressed Sensing 숙지"],
  [/MAGNETOM\s*Skyra/i, "Siemens · 3.0T 프리미엄 MRI", "70cm 와이드 보어 + Tim 4G/Dot 워크플로우 엔진 탑재. 국내 대학병원에서 가장 폭넓게 쓰이는 대표 3.0T 기종.", "가장 흔한 대학병원 3T 기종 — Dot 엔진 워크플로우 강점"],
  [/MAGNETOM\s*Lumina/i, "Siemens · 3.0T BioMatrix MRI", "70cm 와이드 보어와 BioMatrix·Turbo Suite 가속 스캔을 탑재한 차세대 임상 3.0T MRI.", "스캔 시간 단축·환자 편의 중심 3T 기종"],
  [/MAGNETOM\s*(?:Sola|Avanto)/i, "Siemens · 1.5T MRI", "1.5T 자장 기반 범용 MRI. Sola는 BioMatrix 탑재 신형, Avanto는 Tim 코일 기반의 대표적 1.5T 기종으로 금속 인공물(임플란트) 부담이 적음.", "1.5T vs 3.0T 차이(SNR·SAR·인공물) 면접 단골 질문"],
  [/MAGNETOM\s*(?:Verio|Prisma|Trio|Cima)/i, "Siemens · 3.0T MRI", "70cm 개방형(Verio) 또는 초고경사자장 연구·임상용(Prisma/Cima.X) 3.0T MRI.", "신경계·근골격계 고정밀 3T 검사 주력"],
  [/Ingenia\s*Elition/i, "Philips · 3.0T 플래그십 MRI", "Compressed SENSE로 검사 시간을 최대 50% 단축하고 Vega 경사자장 코일로 초고해상도를 구현한 필립스 최상위 3T.", "필립스 최신 3T — Compressed SENSE 고속촬영 언급 시 어필"],
  [/Ingenia/i, "Philips · 디지털 광대역 MRI (1.5T/3.0T)", "코일에서 바로 디지털 신호로 변환하는 dStream 아키텍처 탑재. SNR 향상과 70cm 와이드 보어가 특징.", "dStream 디지털 코일 기반 — 상급종합 다수 운용"],
  [/Achieva/i, "Philips · 1.5T/3.0T MRI", "국내 대학병원에 다수 보급된 필립스 주력 MRI 시리즈. 뇌·척추·근골격 전반에 안정적 화질 제공.", "표준 임상 MRI — 1.5T/3.0T 프로토콜 기본기 중요"],
  [/SIGNA\s*Premier/i, "GE HealthCare · 3.0T 최상위 MRI", "SuperG 고성능 경사자장과 가벼운 담요형 AIR 코일, AIR Recon DL(딥러닝 영상복원)을 탑재한 GE 최상위 3T.", "AIR 코일(환자 편의)·AIR Recon DL(딥러닝 노이즈 저감) 핵심"],
  [/SIGNA\s*Architect/i, "GE HealthCare · 3.0T 프리미엄 MRI", "70cm 와이드 보어 + 128ch RF 채널 + AIR 코일/DL 호환의 상급병원 주력 3.0T MRI.", "GE 3T 주력 기종 — 다채널 코일·딥러닝 복원 강점"],
  [/SIGNA\s*(?:Hero|Pioneer|Artist|Explorer|HDxt)/i, "GE HealthCare · MRI", "AIR Recon DL을 지원하는 3.0T(Hero·Pioneer) 또는 1.5T(Artist·Explorer) 임상 MRI 시리즈.", "GE MRI 라인업 — AIR Recon DL 고속·고화질 재구성"],
  [/Vantage|EXCELART/i, "Canon(Toshiba) · MRI", "저소음 Pianissimo 기술과 AiCE 딥러닝 재구성을 지원하는 캐논(구 도시바) MRI.", "저소음 검사·폐쇄공포증 환자 친화적 특성"],
  // CT
  [/SOMATOM\s*Force/i, "Siemens · 듀얼소스 최상위 CT", "X선관·검출기 2세트를 동시 구동하는 3세대 Dual-Source CT. 초당 73cm 초고속 촬영으로 심박수 조절 없이 관상동맥(Coronary) CT 가능.", "국내 상급종합 최상위 심장·응급 CT — Dual-Source·저선량·Tin Filter 핵심"],
  [/SOMATOM\s*Definition\s*Flash/i, "Siemens · 듀얼소스 CT", "2세대 Dual-Source CT. 초고속 Flash 모드로 소아·응급·심장 CT에서 진정제나 베타차단제 없이 저선량 촬영.", "심장·소아 초고속 Dual-Source CT 대표 모델"],
  [/SOMATOM\s*(?:Definition\s*Edge|Definition\s*AS|X\.?cite|X\.?ceed|Pro\.?Pulse|Drive|go\.)/i, "Siemens · 멀티슬라이스 CT", "SAFIRE/ADMIRE 반복재구성과 CARE Dose4D 자동 선량조절을 갖춘 지멘스 임상 CT. X.cite/X.ceed는 myExam 자동화 워크플로우 탑재.", "선량 저감(CARE Dose4D·반복재구성) 면접 포인트"],
  [/Revolution\s*(?:APEX|CT|Frontier)/i, "GE HealthCare · 256~512ch 최상위 CT", "16cm 와이드 커버리지 검출기로 심장 전체를 단 1회 심박(0.28초)에 촬영. TrueFidelity 딥러닝 재구성 탑재.", "1회전 심장 촬영·TrueFidelity 딥러닝 저선량 핵심"],
  [/Revolution\s*(?:EVO|Maxima|ACT)/i, "GE HealthCare · 64~128ch CT", "ASiR-V 저선량 반복재구성과 AI 자동 포지셔닝(Maxima)을 갖춘 GE 주력 범용 CT.", "ASiR-V 저선량·응급/외래 다목적 CT"],
  [/Discovery\s*CT750|Discovery\s*CT590/i, "GE HealthCare · 고해상도/RT-Sim CT", "CT750 HD는 듀얼에너지(GSI) 보석 검출기 탑재, CT590 RT는 방사선종양학과 치료계획(CT-Sim) 전용 와이드 보어 CT.", "듀얼에너지(GSI) 또는 방종 CT-Sim 전용 기종"],
  [/IQon\s*Spectral|Spectral\s*CT/i, "Philips · 듀얼레이어 스펙트럴 CT", "매 촬영마다 별도 설정 없이 일반 영상과 스펙트럴(물질분리·요오드맵) 영상을 동시에 얻는 검출기 기반 스펙트럴 CT.", "상시 스펙트럴 영상으로 조영제 감량·병변 감별 강점"],
  [/Brilliance.*Big\s*Bore/i, "Philips · 방사선치료계획(CT-Sim) 전용 CT", "85cm 대형 보어로 방사선종양학과 고정기구(마스크·보디프레임) 장착 상태의 치료계획 CT 시뮬레이션에 특화.", "방사선종양학과 CT-Sim 필수 대표 장비"],
  [/Ingenuity|Incisive|Brilliance/i, "Philips · 멀티슬라이스 CT", "iDose4/IMR 반복재구성으로 피폭을 줄이는 필립스 임상 CT(64~128ch).", "반복재구성(iDose4·IMR) 기반 저선량 CT"],
  [/Aquilion\s*ONE/i, "Canon · 320열(640슬라이스) 볼륨 CT", "16cm 광폭 검출기로 1회 회전에 뇌·심장 전체를 촬영하고 관류(Perfusion)·4D 동적 영상에 특화.", "320열 광폭 검출기·AiCE 딥러닝 재구성"],
  [/Aquilion/i, "Canon · 멀티슬라이스 CT", "AIDR 3D/AiCE 저선량 재구성을 탑재한 캐논(도시바) 임상 CT(80~160ch).", "저선량·고속 스캔 범용 CT"],
  // RT (방사선종양)
  [/TrueBeam/i, "Varian · 하이엔드 선형가속기(LINAC)", "IMRT·VMAT·SBRT·SRS(HyperArc)까지 모두 수행하는 세계 표준 최상위 LINAC. STx는 2.5mm 초미세 HD-MLC 탑재로 뇌·척추 정위방사선수술 특화.", "방종 면접 최빈출 기종 — FFF 고선량률·IGRT·HyperArc 숙지"],
  [/VitalBeam/i, "Varian · 범용 디지털 LINAC", "TrueBeam 플랫폼 기반으로 IMRT·VMAT·IGRT를 안정적으로 수행하는 중상급 선형가속기.", "TrueBeam 계열 호환 워크플로우"],
  [/Halcyon/i, "Varian · 링형 고속 LINAC", "O-ring(도넛형) 구조로 100% IGRT(CBCT)를 기본 수행하며 셋업·치료 속도가 기존 LINAC 대비 매우 빠름.", "링형(O-ring) 고속 치료기 — 영남대 등 면접 기출 모델"],
  [/Ethos/i, "Varian · AI 적응형 방사선치료(ART)", "Halcyon 기반에 AI를 결합해 매일 변하는 종양·장기 모양에 맞춰 치료계획을 실시간 재수립하는 적응형 치료기.", "최신 AI Adaptive Radiotherapy(ART) 장비"],
  [/CLINAC/i, "Varian · 클래식 선형가속기(LINAC)", "오랜 기간 국내 방종 표준으로 쓰여온 배리안 선형가속기(3D-CRT·IMRT·RapidArc).", "LINAC 기본 구조(Gantry·MLC·OBI) 이해 필수"],
  [/Versa\s*HD/i, "Elekta · 하이엔드 선형가속기(LINAC)", "Agility 160-leaf 고속 MLC와 FFF 고선량률, 4D-CBCT를 갖춘 엘렉타 최상위 LINAC. SBRT·VMAT에 강점.", "TrueBeam과 양대 산맥 — Agility MLC·HexaPOD 6축 카우치"],
  [/Unity/i, "Elekta · MR-Linac (MRI 일체형 치료기)", "1.5T MRI와 LINAC을 결합해 치료 중 실시간 연부조직 종양 움직임을 보며 조사하는 최첨단 적응형 치료기.", "국내 극소수 보유 최첨단 MR-Linac"],
  [/Infinity|Synergy/i, "Elekta · 선형가속기(LINAC)", "VMAT·IGRT(XVI CBCT)를 수행하는 엘렉타 임상 선형가속기.", "엘렉타 XVI(CBCT)·MLC 기반 치료"],
  [/Gamma\s*Knife|Leksell/i, "Elekta · 감마나이프 (뇌 정위방사선수술)", "Co-60 감마선을 다방향에서 뇌 병변에 초정밀 집중 조사하는 비침습 뇌수술 장비.", "뇌종양·혈관기형 SRS 전용 장비"],
  [/Radixact|TomoTherapy/i, "Accuray · 토모테라피 (나선형 IMRT)", "CT와 유사한 링 구조로 360도 회전·테이블 이동하며 나선형(Helical)으로 세기조절 방사선치료를 수행. 다발성·긴 부위(CSI) 치료에 강점.", "면접 단골: 일반 LINAC vs 토모테라피 차이 숙지"],
  [/CyberKnife/i, "Accuray · 사이버나이프 (로봇 정위치료)", "로봇 팔에 소형 LINAC을 장착해 호흡에 따라 움직이는 종양을 실시간 추적(Synchrony)하며 비동일평면 정위방사선치료(SBRT/SRS).", "로봇 팔·실시간 호흡추적(Synchrony)이 핵심"],
  [/ProBeam|양성자|중입자|Carbon|Proton/i, "입자치료기 (양성자·중입자)", "브래그 피크(Bragg Peak) 특성으로 종양에만 에너지를 집중하고 정상조직 선량을 극소화하는 최첨단 암 치료기.", "면접 빈출: X선 vs 입자치료(Bragg Peak·RBE) 차이"],
  [/Flexitron|MicroSelectron|GammaMed|Brachy/i, "근접치료기 (HDR Brachytherapy)", "Ir-192 등 고선량률 동위원소를 종양 내부·인접 강내로 원격 삽입해 국소 고선량 조사(자궁경부암 등).", "HDR 원격후장전장치·방사선안전관리 중요"],
  [/Catalyst|AlignRT/i, "SGRT (표면유도 방사선치료)", "광학 카메라로 환자 피부 표면을 3D 실시간 추적해 문신(타투) 없이 정밀 셋업·호흡연동(DIBH) 수행.", "면접 빈출 최신 트렌드: SGRT 개념 숙지"],
  // NM (핵의학)
  [/Biograph\s*Vision/i, "Siemens · 디지털 PET/CT 최상위", "SiPM 디지털 검출기와 초고속 TOF(214ps)를 갖춘 지멘스 최상위 PET/CT. 소량 방사성의약품으로 미세 병변 검출.", "핵의학 최상위 디지털 PET/CT — TOF·SiPM 강점"],
  [/Biograph\s*mCT/i, "Siemens · PET/CT", "LSO 결정체 기반 TOF PET/CT로 국내 상급병원에 가장 널리 보급된 주력 모델.", "FDG PET/CT 표준 프로토콜·정도관리(QC) 숙지"],
  [/Symbia/i, "Siemens · SPECT / SPECT-CT", "감마카메라(Symbia E/Evo) 및 CT 결합형(Symbia Intevo/T)으로 Bone scan, 심근관류, 갑상선 등 핵의학 일반검사 주력.", "Bone scan·감마카메라 QC 면접 기출"],
  [/Discovery\s*MI/i, "GE HealthCare · 디지털 PET/CT", "SiPM 디지털 검출기와 Q.Clear 재구성을 결합한 GE 최상위 PET/CT.", "디지털 PET/CT·저선량 고감도 영상"],
  [/Discovery\s*PET|Discovery\s*NM|NM\/CT|Infinia|Optima\s*NM/i, "GE HealthCare · 핵의학 감마카메라 / PET-CT", "전신 뼈스캔·심장·종양 핵의학 영상 진단용 GE 감마카메라 및 SPECT/CT·PET/CT 라인업.", "핵의학 정도관리(Uniformity·COR)·피폭방호 숙지"],
  [/GEMINI|Vereos|BrightView/i, "Philips · PET/CT · SPECT", "Vereos는 풀 디지털 PET/CT, GEMINI TF는 TOF PET/CT, BrightView는 감마카메라/SPECT.", "핵의학 분자영상 진단 장비"],
  // Angio
  [/Azurion/i, "Philips · 최신 혈관조영장치 (Angio)", "ClarityIQ 초저선량 기술과 직관적 터치 모듈(FlexVision)을 갖춘 필립스 주력 인터벤션/심혈관 조영장치. B=Biplane(양면), M=Monoplane.", "심혈관·뇌혈관 중재시술(PCI·TACE·코일색전술) 주력"],
  [/Allura\s*Xper/i, "Philips · 혈관조영장치 (Angio)", "국내 대학병원 혈관조영실에 널리 보급된 필립스 대표 Angio 시리즈(FD20/FD10). Clarity 버전은 대폭 선량 저감.", "인터벤션 표준 기종 — Biplane(뇌혈관)·Monoplane(복부/심장)"],
  [/Artis\s*(?:icono|Q|Zee|pheno)/i, "Siemens · 혈관조영장치 (Angio)", "icono/pheno는 최신 하이브리드·뇌심혈관 최상위 기종, Q/Zee는 대학병원 주력 Angio. 천장형(Ceiling)·바닥형·양면형(Biplane)으로 구분.", "지멘스 인터벤션 주력 — 납복 착용·콜당직·시술 협업 중요"],
  [/Allia|Innova/i, "GE HealthCare · 혈관조영장치 (Angio)", "자유로운 갠트리 이동(Allia/Discovery IGS)과 저선량 투시·3D 로드맵을 지원하는 GE 인터벤션 장비.", "하이브리드 수술실·혈관중재 특화"],
  // Fluoro
  [/Sonialvision|Flexavision|Shimavision/i, "Shimadzu · 디지털 투시촬영장치 (R/F)", "위장관 조영·배뇨방광조영·ERCP·척추시술 및 토모신세시스(Sonialvision G4)를 지원하는 대표 디지털 투시장치.", "투시검사(UGI·Barium·ERCP) 및 조영제 관리"],
  [/Luminos\s*dRF/i, "Siemens · 디지털 투시/일반촬영 겸용(R/F)", "투시검사와 일반촬영을 한 대에서 수행하는 2-in-1 디지털 R/F 시스템.", "투시+일반촬영 겸용 워크플로우"],
  // Mammo
  [/Selenia|3\s*Dimensions/i, "Hologic · 3D 디지털 유방촬영기 (DBT)", "세계 유방촬영 표준 홀로직사의 3D 단층합성(Tomosynthesis) 유방촬영장치. 치밀유방 미세석회화 검출에 탁월.", "유방촬영(CC·MLO)·환자 통증 공감 응대 면접 빈출"],
  [/Senographe\s*(?:Pristina|Crystal|Essential)/i, "GE HealthCare · 디지털 유방촬영기", "Pristina는 둥근 모서리·환자 자가압박 리모컨으로 통증을 줄인 프리미엄 3D 맘모, Crystal은 국내 보급형 디지털 맘모.", "치밀유방 3D 토모신세시스·환자 배려 설계"],
  [/MAMMOMAT/i, "Siemens · 디지털 유방촬영기", "50도 광각 토모신세시스(Revelation)와 부드러운 압박(SoftSpeed)을 갖춘 지멘스 유방촬영기.", "광각 3D 유방단층촬영 강점"],
  // C-arm
  [/OEC\s*(?:Elite|9900|9800|Fluorostar)/i, "GE HealthCare · 이동형 C-arm", "수술실(정형외과·신경외과·통증클리닉)에서 실시간 투시 가이드를 제공하는 글로벌 표준 이동형 C-arm.", "수술실 무균 영역 유지·산란선 피폭 방호 중요"],
  [/Ziehm/i, "Ziehm · 이동형 C-arm", "독일 전문 C-arm 제조사. Vision RFD는 평판디텍터(FPD) 기반으로 왜곡 없는 고화질 수술 중 투시·3D 영상 지원.", "정형·척추·혈관 수술실 FPD C-arm"],
  [/ARCADIS|Cios/i, "Siemens · 이동형 C-arm", "수술실·응급시술용 지멘스 이동형 투시장치.", "수술실 협업·저선량 펄스 투시"],
  [/BV\s*Pulsera|Zenition/i, "Philips · 이동형 C-arm", "정형·혈관 수술실용 필립스 이동형 C-arm.", "수술실 실시간 투시"],
  // XR
  [/GM85/i, "삼성메디슨 · 이동형 디지털 X-ray (Portable)", "콤팩트한 본체와 슬림 컬럼, S-Align(각도 정렬)·SimGrid(가상 그리드)를 갖춘 국내 병동 포터블 DR 최다 보급 기종.", "신규 방사선사 병동 포터블 주력 장비 — 감염관리·체력 핵심"],
  [/GC85A/i, "삼성메디슨 · 천장형 디지털 X-ray (DR)", "S-Vue 영상처리·자동 트래킹·저선량 촬영을 지원하는 국내 대학병원 대표 천장형 고정 DR.", "일반촬영실 주력 — 자동 트래킹·고화질 DR"],
  [/ELMO|INNOVISION/i, "DK메디칼솔루션 · 디지털 X-ray (DR)", "국내 병원에 매우 폭넓게 보급된 천장형(INNOVISION)·이동형(ELMO) 디지털 일반촬영장치.", "국내 일반촬영실 핵심 보급 기종"],
  [/DRX-?Revolution/i, "Carestream · 이동형 디지털 X-ray (Portable)", "접이식 컬럼으로 이동 시 시야가 넓고 파워 어시스트 주행이 강점인 프리미엄 병동 포터블 DR.", "중환자실·병동 포터블 대표 외산 기종"],
  [/DigitalDiagnost/i, "Philips · 천장형 디지털 X-ray (DR)", "UNIQUE 영상처리와 높은 내구성을 갖춘 필립스 주력 고정형 DR.", "대형병원 일반촬영실 다수 운용"],
  [/YSIO/i, "Siemens · 천장형 디지털 X-ray (DR)", "자동 위치 이동(MAX align)과 무선 검출기를 갖춘 지멘스 고정형 DR.", "자동화 일반촬영 워크플로우"],
  // US (초음파)
  [/EPIQ/i, "Philips · 하이엔드 초음파 (복부·심장·혈관)", "nSIGHT 빔포밍과 PureWave 트랜스듀서를 탑재한 필립스 최상위 초음파. 대학병원 영상의학과·심장내과 주력.", "상급종합 초음파실 대표 하이엔드 기종"],
  [/Affiniti|iU22|iE33|CX50/i, "Philips · 임상/심장/이동형 초음파", "iU22(복부/범용)·iE33(심장)·Affiniti(중상급 범용)·CX50(이동형) 등 병원 표준 필립스 초음파.", "복부·심장·중환자실 초음파 주력"],
  [/LOGIQ/i, "GE HealthCare · 영상의학과 범용 초음파", "E9/E10/P9 등 복부·갑상선·유방·근골격 진단에 폭넓게 쓰이는 GE 대표 영상의학과 초음파.", "복부·갑상선·근골격 표준 초음파"],
  [/Vivid/i, "GE HealthCare · 심장 전용 초음파", "E95/E9 등 4D 심초음파(Echocardiography)와 심근 스트레인 분석에 특화된 심장내과 최상위 기종.", "심장초음파(Echo) 파트 대표 장비"],
  [/Voluson/i, "GE HealthCare · 산부인과 전용 초음파", "태아 3D/4D 정밀초음파의 글로벌 표준 기종.", "산부인과 초음파 전문 기종"],
  [/RS85|HS\d|V[78]\b|HERA/i, "삼성메디슨 · 프리미엄 초음파", "MV-Flow·S-Shearwave(간탄성도) 등 최신 영상 기능을 갖춘 국산 프리미엄 초음파.", "복부·유방·갑상선·근골격 진단"],
  [/Aplio/i, "Canon · 하이엔드 초음파", "SMI(미세혈류 영상)와 간 탄성도 측정에 강한 캐논(구 도시바) 최상위 초음파.", "미세혈류(SMI)·간초음파 강점"],
  [/ACUSON/i, "Siemens · 임상 초음파", "Sequoia·Juniper 등 간 탄성도·복부·심장 진단에 쓰이는 지멘스 초음파.", "간 탄성도·복부/심장 진단"],
  // BMD & ESWL
  [/Prodigy|DPX/i, "GE Lunar · 골밀도 측정기 (DEXA)", "이중에너지 X선 흡수계측법(DEXA)으로 요추·대퇴골 골밀도(T-score)를 측정하는 글로벌 표준 기종.", "골다공증 진단(T-score ≤ -2.5)·포지셔닝 정확도 중요"],
  [/Horizon|Discovery\s*[WC]/i, "Hologic · 골밀도 측정기 (DEXA)", "빠른 팬빔(Fan-Beam) 스캔과 체성분 분석까지 지원하는 홀로직 대표 DEXA 골밀도기.", "검진·내분비내과 주력 DEXA"],
  [/DEXXUM|PRIMUS/i, "OsteoSys · 국산 골밀도 측정기 (DEXA)", "국내 병·의원 및 검진센터에 널리 보급된 국산 DEXA 골밀도 측정기.", "검진센터·정형외과 다수 운용"],
  [/ASADAL|Compact\s*Delta|SDS-|URO-|Integra/i, "체외충격파 쇄석기 (ESWL)", "요로결석·신장결석에 체외 충격파를 집중해 비수술적으로 분쇄하는 비뇨의학과 장비(C-arm/초음파 가이드 병행).", "결석 위치 조준(투시·초음파)·환자 통증 케어"],
];
const EQ_MOD_FALLBACK = {
  XR: ["일반촬영장치 (DR/CR)", "흉부·복부·골격계 기본 X선 진단을 수행하는 영상의학과 핵심 장비입니다.", "신규 입사 시 가장 먼저 투입되는 파트 — 포지셔닝·ALARA 선량 저감 중요"],
  CT: ["전산화단층촬영장치 (CT)", "X선관 회전으로 인체 단면 및 3D 혈관·장기 영상을 신속하게 획득하는 진단 장비입니다.", "조영제 부작용 대처·관전압/관전류 조절·선량 저감(반복재구성) 숙지"],
  MRI: ["자기공명영상장치 (MRI)", "방사선 피폭 없이 강한 자기장과 고주파로 뇌·척추·관절·연부조직을 고대조도로 촬영합니다.", "자장 안전(금속·심박동기 확인)·폐쇄공포증 응대·T1/T2 원리 숙지"],
  Angio: ["혈관조영촬영장치 (Angio)", "실시간 X선 투시와 조영제로 심·뇌·복부 혈관을 시각화하고 중재시술(스텐트·색전술)을 지원합니다.", "응급 콜당직·납복 피폭 방호·다직종(의사·간호사) 협업이 핵심"],
  Fluoro: ["X선 투시촬영장치 (Fluoroscopy)", "조영제를 이용해 위장관·비뇨기·담도 등의 움직임을 실시간 동영상으로 관찰·촬영합니다.", "실시간 투시 시간 최소화(펄스 투시)·조영제 관리 중요"],
  CArm: ["이동형 C-arm 투시장치", "수술실·시술실로 이동해 정형·척추·혈관 시술 중 실시간 X선 영상을 제공합니다.", "수술실 멸균 구역 준수·산란선 방호(거리·차폐) 중요"],
  Mammo: ["유방촬영장치 (Mammography)", "저에너지 X선으로 유방 조직의 미세석회화와 종괴를 조기 발견하는 전용 장비입니다.", "CC/MLO 포지셔닝 정확도와 압박 통증에 대한 환자 공감 응대 중요"],
  US: ["초음파 진단장치 (Ultrasound)", "방사선 없이 초음파 반사파로 복부·심장·혈관·갑상선·근골격 등을 실시간 검사합니다.", "해부학·실시간 스캔 숙련도 및 검진·전문초음파 확장성"],
  BMD: ["골밀도 측정기 (BMD / DEXA)", "이중에너지 X선으로 요추·대퇴골의 골밀도를 정량 측정해 골다공증을 진단합니다.", "재현성 높은 자세 정렬(대퇴골 내회전 등)이 중요"],
  RT: ["방사선치료장치 (RT / LINAC)", "고에너지 방사선을 종양에 정밀 조사해 암세포를 사멸시키는 방사선종양학과 핵심 장비입니다.", "환자 확인·셋업 오차(mm 단위) 검증·환자 심리 케어 중요"],
  NM: ["핵의학 영상장치 (PET/CT · SPECT)", "방사성의약품 투여 후 체내 대사·기능 분포를 영상화해 암·심장·뼈 질환을 진단합니다.", "동위원소 취급(RI)·내/외부 피폭 방호·장비 정도관리(QC) 중요"],
  Dental: ["치과용 X선 · CBCT 촬영장치", "파노라마·세팔로·3D 치과용 CBCT로 치아·악골·턱관절을 정밀 촬영합니다.", "금속 제거·교합 정렬·임산부/소아 차폐 안내 중요"],
  ESWL: ["체외충격파 쇄석기 (ESWL)", "체외에서 발생시킨 충격파로 요로·신장 결석을 비침습적으로 분쇄합니다.", "결석 초점 정렬·실시간 투시 모니터링"],
};
function describeEquipment(modKey, rawLabel){
  const clean = String(rawLabel || "").replace(/\s*\([^)]*대[^)]*\)\s*$/, "").trim();
  for (const [re, badge, desc, tip] of EQ_MODELS){
    if (re.test(clean)) return { name: clean, badge, desc, tip };
  }
  const mfg = /지멘스|siemens/i.test(clean) ? "Siemens"
    : /필립스|philips/i.test(clean) ? "Philips"
    : /\bGE\b|지이|lunar|oec/i.test(clean) ? "GE HealthCare"
    : /캐논|canon|toshiba|도시바/i.test(clean) ? "Canon"
    : /배리안|varian/i.test(clean) ? "Varian"
    : /엘렉타|elekta/i.test(clean) ? "Elekta"
    : /삼성|samsung/i.test(clean) ? "삼성메디슨"
    : /시마즈|shimadzu/i.test(clean) ? "Shimadzu"
    : /홀로직|hologic/i.test(clean) ? "Hologic"
    : /후지|fuji|fdr/i.test(clean) ? "Fujifilm"
    : /dk|innovision|elmo/i.test(clean) ? "DK메디칼"
    : /ziehm/i.test(clean) ? "Ziehm"
    : /바텍|vatech|rayscan|포인트닉스|hdv/i.test(clean) ? "치과영상 전문"
    : "";
  const specHints = [];
  if (/3\.?0\s*T|3T\b/i.test(clean)) specHints.push("3.0T 고자장");
  else if (/1\.?5\s*T|1\.5T\b/i.test(clean)) specHints.push("1.5T");
  if (/biplane|양면/i.test(clean)) specHints.push("양면(Biplane)");
  if (/portable|mobile|이동/i.test(clean)) specHints.push("이동형(Portable)");
  if (/hdr/i.test(clean)) specHints.push("고선량률(HDR)");
  if (/cbct|3d/i.test(clean)) specHints.push("3D 영상");
  const fb = EQ_MOD_FALLBACK[modKey] || ["의료영상장비", "해당 진료과·검사실에서 운용 중인 방사선·영상 진단 장비입니다.", "장비 특성과 환자 안전·정도관리 기본기를 확인하세요."];
  const badge = [mfg, fb[0], ...specHints].filter(Boolean).join(" · ");
  return { name: clean, badge, desc: fb[1], tip: fb[2] };
}

function renderIntelSheet(){
  const found = findHospitalIntel(SHEET_HOSP);
  if (!found) return;
  const h = found.data;
  const tm = tierMeta(h.tier);
  const showChat = hasChatIntel();
  const chatCnt = showChat ? (h.total_items || 0) : 0;
  $("sheetTitle").textContent = found.name;
  setSheetLogo(found.name);
  if (!LOGOS) loadLogos();
  const cov = hospitalCoverage(found.name, h);
  const covStyle = cov.code === "direct" ? "color:var(--ok);border-color:var(--ok-line)" : cov.code === "agg" ? "color:var(--amber);border-color:var(--amber-line)" : "color:var(--faint)";
  $("sheetSub").innerHTML = `<span class="tier-micro ${tm.cls}">${esc(h.tier||"")}</span>` +
    `<span class="icat-tag" style="${covStyle}">${esc(cov.label)}</span>` +
    (h.beds ? `<span class="bed-pill">병상수 ${Number(h.beds).toLocaleString()}개</span>` : "") +
    (h.place ? `<span style="font-size:12px;color:var(--faint)">${esc(h.place)}</span>` : "") +
    (chatCnt > 0 ? `<span style="font-size:12px;color:var(--faint)">최신 ${esc(h.latest_date||"-")}</span>` : "");

  const EQ_LABELS = [["XR","일반촬영"],["CT","CT"],["MRI","MRI"],["Angio","혈관조영"],["Fluoro","투시"],["CArm","C-arm"],["Mammo","유방촬영"],["US","초음파"],["BMD","골밀도"],["RT","방사선치료"],["NM","핵의학"],["Dental","치과촬영"],["ESWL","쇄석기"]];
  const ke = h.key_equipment || {};
  const cv = h.core_values || {};
  const upcoming = ke.upcoming || [];
  const issues = cv.issues || [];
  const hasEq = EQ_LABELS.some(([k]) => (ke[k]||[]).length);
  // "미션 (비전: …)" 형태는 미션만 위에 두고 비전은 핵심가치 쪽에 보여준다
  const mv = String(cv.mission || "").match(/^([\s\S]*?)\s*\(([^()]*비전[^():]*):\s*([\s\S]*)\)\s*$/);
  const mission = mv ? mv[1] : (cv.mission || "");
  const visionLabel = mv ? mv[2].trim() : "";
  const vision = mv ? mv[3].trim() : "";
  const cvTitle = vision ? "핵심가치 · 비전" : "핵심가치";
  const hasCv = !!(cv.values||[]).length || !!vision;
  const hasAm = !!(h.apply_meta || h.group_policy);
  const hasInf = showChat && !!(h.infra && (h.infra.dorm || h.infra.pension || h.infra.perk));
  const webChips = [];
  if (hasEq) webChips.push(["_eq", "보유장비", EQ_LABELS.reduce((s,[k])=>s+(ke[k]?.length||0),0)]);
  if (hasCv) webChips.push(["_cv", vision ? "핵심가치·비전" : "핵심가치", (cv.values||[]).length + (vision ? 1 : 0)]);
  if (issues.length) webChips.push(["_is", "주요 이슈", issues.length]);
  if (upcoming.length) webChips.push(["_up", "도입예정", upcoming.length]);
  const hospHist = hospitalHistory(found.name);
  if (hospHist && hospHist.total > 0) webChips.push(["_hist", "채용 이력", hospHist.total]);
  if (hasAm) webChips.push(["_am", "지원·중복규정", 1]);
  if (hasInf) webChips.push(["_inf", "기숙사·연금", 1]);

  const catChips = [["","전체", chatCnt + webChips.length], ...webChips, ...(showChat ? INTEL_CATS.map(([k,l]) => [k, l, (h[k]||[]).length]).filter(x => x[2] > 0) : [])];
  let html = (mission && !SHEET_CAT) ? `<div class="sheet-mission"><span>미션</span>${esc(mission)}</div>` : "";
  html += (h.photo && !SHEET_CAT) ? `<figure class="sheet-photo">${photoPicture(h.photo.url)}<img src="${esc(photoFullUrl(h.photo.url))}" alt="${esc(found.name)} 전경" width="720" height="405" decoding="async" fetchpriority="high" style="${h.photo.pos?`object-position:${esc(h.photo.pos)};background-position:${esc(h.photo.pos)};`:""}${h.photo.thumb?`background-image:url(data:image/webp;base64,${esc(h.photo.thumb)})`:""}" onerror="photoErr(this)">${photoPicture(h.photo.url) ? "</picture>" : ""}<figcaption><a ${h.photo.page ? `href="${esc(safeUrl(h.photo.page))}" target="_blank" rel="noopener"` : ""}>사진: ${esc(h.photo.credit)} · ${esc(h.photo.license)}</a></figcaption></figure>` : "";
  if (showChat && h.summary) html += `<div class="sheet-sum">${esc(h.summary)}</div>`;
  else if (h.desc) html += `<div class="sheet-sum">${esc(h.desc)}</div>`;
  const bl = h.blind;
  if (bl && (!SHEET_CAT || SHEET_CAT === "_am")) html += `<div class="sheet-sec"><h3 class="sheet-sec-title">${BLIND_LABEL[bl.type]||"블라인드 채용"}</h3>
    <div class="exam-box"><div class="exam-box-det">${esc(bl.note||"")}</div>${bl.src ? `<div class="exam-box-det" style="margin-top:6px;color:var(--faint)">출처: ${bl.url ? `<a href="${esc(safeUrl(bl.url))}" target="_blank" rel="noopener">${esc(bl.src)}</a>` : esc(bl.src)}</div>` : ""}</div></div>`;
  html += `<div class="chips" style="margin-bottom:14px">${catChips.map(([k,l,n]) =>
    `<button type="button" class="chip" data-scat="${k}" aria-pressed="${SHEET_CAT===k}">${l}<span class="n">${n}</span></button>`
  ).join("")}</div>`;

  // Official Web & Infra Structured Blocks
  if (hasEq && (!SHEET_CAT || SHEET_CAT === "_eq")){
    const ec = h.equipment_counts || {};
    const eqRows = EQ_LABELS.map(([k,lbl]) => {
      const arr = ke[k] || [];
      if (!arr.length) return "";
      return `<details class="eq-acc"${k==="XR"?" open":""}><summary>${lbl}<b>${ec[k] > 0 ? ec[k] + "대" : ""}</b></summary><div class="eq-vals">${arr.map(x => `<button type="button" class="eq-chip" data-eq-mod="${k}" data-eq-name="${esc(x)}" aria-pressed="false">${esc(x)}</button>`).join("")}</div><div class="eq-explain" hidden></div></details>`;
    }).join("");
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">보유 장비 <span style="color:var(--faint);font-weight:500">(장비 클릭 시 설명)</span></h3><div class="exam-box">${eqRows}</div></div>`;
  }
  if (hasCv && (!SHEET_CAT || SHEET_CAT === "_cv")){
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">${cvTitle} <span style="color:var(--faint);font-weight:500">(자소서·면접용)</span></h3>
      <div class="exam-box">${vision ? `<div class="cv-vision"><b>${esc(visionLabel)}</b>${esc(vision)}</div>` : ""}<div style="display:flex;flex-wrap:wrap;gap:5px">${(cv.values||[]).map(v => `<span class="cv-val-chip">${esc(v)}</span>`).join("")}</div></div></div>`;
  }
  const listSec = (title, items) => `<div class="sheet-sec"><h3 class="sheet-sec-title">${title}</h3>
      <div class="exam-box"><ul style="margin:0;padding-left:17px;font-size:12.5px;color:var(--ink-2);line-height:1.55">${items.map(x => `<li>${esc(x)}</li>`).join("")}</ul></div></div>`;
  if (issues.length && (!SHEET_CAT || SHEET_CAT === "_is")) html += listSec("주요 이슈", issues);
  if (upcoming.length && (!SHEET_CAT || SHEET_CAT === "_up")) html += listSec("도입예정", upcoming);
  if (hospHist && hospHist.total > 0 && (!SHEET_CAT || SHEET_CAT === "_hist")) html += renderHistorySection(hospHist);
  if (hasAm && (!SHEET_CAT || SHEET_CAT === "_am")){
    const am = h.apply_meta || {};
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">지원 요건 · 자소서 · 중복지원 규정</h3>
      <div class="exam-box">
        ${am.official_eval ? `<div class="exam-box-det" style="margin-bottom:5px;padding-bottom:5px;border-bottom:1px dashed var(--line)"><b>서류 정량·전형 (2024~2026 공고):</b> ${esc(am.official_eval)}</div>` : ""}
        ${am.alio_pay ? `<div class="exam-box-det" style="margin-bottom:5px;padding-bottom:5px;border-bottom:1px dashed var(--line)"><b>공시 연봉 (알리오·알리미):</b> ${esc(am.alio_pay)}</div>` : ""}
        ${am.kuksi ? `<div class="exam-box-det"><b>국시 반영:</b> ${esc(am.kuksi)}</div>` : ""}
        ${am.toeic ? `<div class="exam-box-det" style="margin-top:3px"><b>공인영어:</b> ${esc(am.toeic)}</div>` : ""}
        ${am.test ? `<div class="exam-box-det" style="margin-top:3px"><b>필기·역검:</b> ${esc(am.test)}</div>` : ""}
        ${am.essay ? `<div class="exam-box-det" style="margin-top:3px"><b>자소서:</b> ${esc(am.essay)}</div>` : ""}
        ${am.qual ? `<div class="exam-box-det" style="margin-top:3px"><b>응시자격:</b> ${esc(am.qual)}</div>` : ""}
        ${h.apply_meta ? `<div class="exam-box-det" style="margin-top:6px;color:var(--faint)">${am.src ? "출처: " + esc(am.src) : "※ 공고 원문으로 확인하지 않은 정보 — 지원 전 공고 확인 필수"}</div>` : ""}
      </div>
      ${h.group_policy ? `<div class="policy-warn"><b>중복지원 규정:</b> ${esc(h.group_policy)}</div>` : ""}
    </div>`;
  }
  if (hasInf && (!SHEET_CAT || SHEET_CAT === "_inf")){
    const inf = h.infra;
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">기숙사 · 연금 · 복지 인프라 <span style="color:var(--faint);font-weight:500">(현직자 피셜)</span></h3>
      <div class="exam-box">
        ${inf.pension ? `<div class="exam-box-det"><b>연금:</b> ${esc(inf.pension)}</div>` : ""}
        ${inf.dorm ? `<div class="exam-box-det" style="margin-top:3px"><b>기숙사:</b> ${esc(inf.dorm)}</div>` : ""}
        ${inf.perk ? `<div class="exam-box-det" style="margin-top:3px"><b>복지·당직·주차:</b> ${esc(inf.perk)}</div>` : ""}
      </div></div>`;
  }

  if (showChat) INTEL_CATS.forEach(([k, label]) => {
    if (SHEET_CAT && SHEET_CAT !== k) return;
    const items = h[k] || [];
    if (!items.length) return;
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">${label} <span style="color:var(--faint);font-weight:500">(${items.length})</span></h3>`;
    if (k === "interview"){
      const im = APP.intel?.interview_meta;
      const srcLine = im ? `출처: ${im.source} · 수집 기간 ${im.period}` : "출처: 비공개 면접 기출 모음 · 수집 기간 2025.09.29 ~ 2026.12.20";
      html += `<div class="iv-src-note">${esc(srcLine)}</div>`;
    }
    items.forEach(it => {
      const txt = String(it.text || "");
      const metaRight = [it.date, it.src && !String(it.date || "").includes("엑셀") ? (it.src.includes("엑셀") ? "채팅방 엑셀" : "채팅방") : ""].filter(Boolean).join(" · ");
      if (k === "interview" && (txt.includes("\n") || it.src || it.date === "엑셀 정리본" || it.date === "면접모음")){
        const firstLine = (txt.split(/\n/).map(s => s.trim()).find(s => /^\d+\s*[.)]/.test(s)) || txt.split(/\n/).map(s => s.trim()).find(Boolean) || "").slice(0, 65);
        html += `<details class="sheet-item iv-item"><summary>${it.tag ? `<span class="sheet-tag">${esc(it.tag)}</span> ` : ""}${esc(firstLine)}</summary><div class="iv-text">${esc(txt)}</div><div class="sheet-item-meta"><span class="sheet-tag">${esc(it.tag||"면접질문")}</span><span>${esc(metaRight)}</span></div></details>`;
      } else {
        html += `<div class="sheet-item">${esc(txt)}<div class="sheet-item-meta"><span class="sheet-tag">${esc(it.tag||"참고")}</span><span>${esc(metaRight)}</span></div></div>`;
      }
    });
    html += `</div>`;
  });
  $("sheetBody").innerHTML = html;
  $("sheetBody").querySelectorAll(".eq-chip[data-eq-name]").forEach(btn => btn.addEventListener("click", () => {
    const acc = btn.closest(".eq-acc");
    const box = acc?.querySelector(".eq-explain");
    if (!box) return;
    const wasOn = btn.getAttribute("aria-pressed") === "true";
    acc.querySelectorAll(".eq-chip").forEach(x => x.setAttribute("aria-pressed", "false"));
    if (wasOn){ box.hidden = true; box.innerHTML = ""; return; }
    btn.setAttribute("aria-pressed", "true");
    const info = describeEquipment(btn.dataset.eqMod, btn.dataset.eqName);
    box.innerHTML = `<div class="eq-explain-head"><b>${esc(info.name)}</b><span class="icat-tag">${esc(info.badge)}</span></div><div>${esc(info.desc)}</div><div class="eq-explain-tip">포인트 · ${esc(info.tip)}</div>`;
    box.hidden = false;
  }));
  if (!SHEET_CAT) foldSheetSections();
  $("sheetBody").querySelectorAll("[data-scat]").forEach(b => b.addEventListener("click", () => {
    SHEET_CAT = b.dataset.scat; renderIntelSheet();
  }));

  const hospMeta = (APP.docs.hospitals || []).find(x => normOrgKey(x.name) === normOrgKey(found.name));
  const openCnt = (APP.docs.jobs || []).filter(j => dleft(j) >= 0 && normOrgKey(j.org) === normOrgKey(found.name)).length;
  $("sheetFootNote").textContent = chatCnt > 0
    ? "공식 공개 정보(장비·가치·규정) + 로컬 참고 후기"
    : "공식 공개 정보 (의료장비 현황 · 논문 · 병원 공식 공고·핵심가치)";
  const careerHref = hospMeta?.site || h.career_url || "";
  const isFav = typeof loadFavHospitals === "function" && loadFavHospitals().includes(found.name);
  $("sheetFootActs").innerHTML =
    `<button type="button" class="btn sm${isFav ? " primary" : ""}" id="btnSheetFav">${isFav ? "🔔 찜함 · 공고 알림 켜짐" : "🔔 이 병원 공고 알림"}</button>` +
    (openCnt > 0 ? `<button type="button" class="btn sm primary" id="btnSheetJobs">접수 중 공고 ${openCnt}건 보기</button>` : "") +
    (careerHref ? `<a class="btn sm" style="text-decoration:none" href="${esc(safeUrl(careerHref))}" target="_blank" rel="noopener">채용사이트 &#8599;</a>` : "");
  $("btnSheetFav")?.addEventListener("click", () => {
    if (typeof loadFavHospitals !== "function") return;
    const cur = new Set(loadFavHospitals());
    if (cur.has(found.name)){ cur.delete(found.name); toast(`${found.name} 공고 알림을 껐어요.`); }
    else { cur.add(found.name); toast(`${found.name} 찜 완료! 새 공고 시 소리 알림 & 목록 상단에 표시돼요.`, "ok"); }
    saveFavHospitals([...cur]);
    renderIntelSheet();
    renderIntelTab();
    if (typeof renderJobs === "function") renderJobs();
  });
  const btnJobs = $("btnSheetJobs");
  if (btnJobs) btnJobs.addEventListener("click", () => {
    closeSheetModal();
    setTab("jobs");
    STAR_ONLY = false; DEPT = "";
    if (JOB_TIERS.size) (APP.docs.jobs || []).forEach(j => { if (dleft(j) >= 0 && normOrgKey(j.org) === normOrgKey(found.name)) JOB_TIERS.add(j.tier); });
    syncJobTierPills(); $("hideCond").checked = false;
    $("fRegion").value = ""; $("fType").value = ""; $("fBlind").value = ""; if ($("fMod")) $("fMod").value = ""; $("onlyGrad").checked = false;
    if ($("onlyNew")) $("onlyNew").checked = false;
    if ($("onlyFav")) $("onlyFav").checked = false;
    const matchedJob = (APP.docs.jobs || []).find(j => dleft(j) >= 0 && normOrgKey(j.org) === normOrgKey(found.name));
    $("q").value = matchedJob?.org || hospMeta?.name || found.name;
    drawDeptChips();
    renderJobs();
  });
}

const NEW_TO = [
 {
  "name": "근로복지공단 울산병원",
  "year": "2027년 1월 8일 정식 개원",
  "region": "울산 울주",
  "size": "300병상 산재·공공병원 (2026년 10월 20일 외래 시작)",
  "hire": "12~20명 (개원 인력 포함)",
  "when": "개원 뒤 결원·증원 수시",
  "type": "pub"
 },
 {
  "name": "조선대병원 호남권 감염병전문병원",
  "year": "2027년 5월 개원 목표",
  "region": "광주 동구",
  "size": "98병상 (음압 36병상)",
  "hire": "3~6명",
  "when": "2027년 상반기",
  "type": "pub"
 },
 {
  "name": "연세하남병원",
  "year": "2027년 개원 목표",
  "region": "경기 하남 미사",
  "size": "210병상 종합병원",
  "hire": "6~10명",
  "when": "개원 3~6개월 전",
  "type": "gen"
 },
 {
  "name": "서울대병원 기장 중입자치료센터",
  "year": "2027년 하반기 개원 목표",
  "region": "부산 기장",
  "size": "중입자치료센터 신축",
  "hire": "8~15명",
  "when": "2027년",
  "type": "rt"
 },
 {
  "name": "용인세브란스병원 암센터",
  "year": "2028년 2월 준공 목표",
  "region": "경기 용인",
  "size": "120~150병상 증축 (2026년 11월 착공)",
  "hire": "8~15명",
  "when": "2027년 하반기~2028년",
  "type": "uni"
 },
 {
  "name": "원주세브란스 새 본관·제2병원",
  "year": "2028년 (제2병원 6월)",
  "region": "강원 원주",
  "size": "본원 약 900병상(소폭 증가) · 제2병원 50병상(외래·검진)",
  "hire": "5~12명",
  "when": "2027년 하반기~2028년",
  "type": "uni"
 },
 {
  "name": "서부산의료원",
  "year": "2028년 이후 (2027 착공 추진)",
  "region": "부산 사하",
  "size": "300병상 공공",
  "hire": "12~20명",
  "when": "개원 6~12개월 전",
  "type": "pub"
 },
 {
  "name": "국립암센터 양성자치료기 추가",
  "year": "2028년 가동 예정",
  "region": "경기 고양",
  "size": "치료기 1대 추가",
  "hire": "2~5명",
  "when": "2027~2028년",
  "type": "rt"
 },
 {
  "name": "군산전북대학교병원",
  "year": "2028년 10월 목표",
  "region": "전북 군산",
  "size": "500병상",
  "hire": "25~40명",
  "when": "2027년 말~2028년",
  "type": "uni"
 },
 {
  "name": "내포어린이병원 (단국대병원 위탁)",
  "year": "2028년 10월 개원 목표",
  "region": "충남 내포",
  "size": "30~40병상대 소아 특화",
  "hire": "2~4명",
  "when": "2028년",
  "type": "pub"
 },
 {
  "name": "고려대의료원 양성자치료기",
  "year": "2029~ (추진)",
  "region": "서울·안산",
  "size": "방사선종양학과 신규 장비",
  "hire": "센터당 4~8명",
  "when": "가동 1~2년 전",
  "type": "rt"
 },
 {
  "name": "시흥배곧서울대학교병원",
  "year": "2029년 목표",
  "region": "경기 시흥",
  "size": "800병상",
  "hire": "30~50명 (내부 이동 뒤 외부 공채)",
  "when": "2028년~",
  "type": "uni"
 },
 {
  "name": "송도세브란스병원",
  "year": "2029년 전후 (불확실)",
  "region": "인천 송도",
  "size": "800병상",
  "hire": "30~50명",
  "when": "2028년~",
  "type": "uni"
 },
 {
  "name": "서울성모병원 양성자치료센터",
  "year": "2029년 목표",
  "region": "서울 서초",
  "size": "방사선종양학과 신규",
  "hire": "5~10명",
  "when": "2028년~",
  "type": "rt"
 },
 {
  "name": "국립경찰병원 아산분원",
  "year": "2029년 준공 목표 (2027년 착공)",
  "region": "충남 아산",
  "size": "300병상 (550병상에서 축소)",
  "hire": "12~20명",
  "when": "2029년~",
  "type": "pub"
 },
 {
  "name": "의왕해밀리병원",
  "year": "2029년 목표",
  "region": "경기 의왕",
  "size": "250병상 종합병원",
  "hire": "7~12명",
  "when": "2028년 하반기~",
  "type": "gen"
 },
 {
  "name": "금천종합병원 (부영)",
  "year": "2029년 준공 계획 (장기 지연)",
  "region": "서울 금천",
  "size": "810병상 종합병원",
  "hire": "30~50명",
  "when": "공사 진행 확인 필요",
  "type": "gen"
 },
 {
  "name": "서울아산청라병원",
  "year": "2029년 하반기 목표 (지연 가능)",
  "region": "인천 청라",
  "size": "800병상",
  "hire": "30~50명",
  "when": "2028년 하반기~",
  "type": "uni"
 },
 {
  "name": "계명대 동산병원 양성자치료기",
  "year": "2029년 12월 가동 목표",
  "region": "대구",
  "size": "비수도권 최초 도입 계약",
  "hire": "5~10명",
  "when": "2028~2029년",
  "type": "rt"
 },
 {
  "name": "고려대 구로병원 새암병원",
  "year": "2029년 말 완공 목표",
  "region": "서울 구로",
  "size": "암병원 신축 (2026년 9월 기공)",
  "hire": "8~15명",
  "when": "2029년~",
  "type": "uni"
 },
 {
  "name": "대전의료원",
  "year": "2030년 목표",
  "region": "대전 동구",
  "size": "319병상 공공",
  "hire": "12~20명",
  "when": "2029년~",
  "type": "pub"
 },
 {
  "name": "분당서울대 감염병전문병원",
  "year": "2030년 완공 목표",
  "region": "경기 성남",
  "size": "348병상",
  "hire": "8~15명",
  "when": "2029년~",
  "type": "pub"
 },
 {
  "name": "경남 서부의료원",
  "year": "2030년 상반기 개원 목표 (2027년 7월 착공)",
  "region": "경남 진주",
  "size": "300병상 공공",
  "hire": "12~20명",
  "when": "2029년 하반기~",
  "type": "pub"
 },
 {
  "name": "국립중앙의료원 신축이전",
  "year": "2031년까지",
  "region": "서울 방산동",
  "size": "499 → 776병상, 중앙외상·감염병병원",
  "hire": "10~25명 (증원분)",
  "when": "2029년~",
  "type": "pub"
 },
 {
  "name": "서울아산병원 중입자치료센터",
  "year": "2031년 가동 목표",
  "region": "서울 송파",
  "size": "중입자치료기 3대",
  "hire": "8~15명",
  "when": "2029년~",
  "type": "rt"
 },
 {
  "name": "아주대 평택병원",
  "year": "2031년 예상 (지연 중)",
  "region": "경기 평택",
  "size": "500병상 이상",
  "hire": "25~40명",
  "when": "2030년~",
  "type": "uni"
 },
 {
  "name": "인하대 김포메디컬캠퍼스",
  "year": "2031년 500병상 우선",
  "region": "경기 김포",
  "size": "500 → 700병상",
  "hire": "25~40명",
  "when": "2030년~",
  "type": "uni"
 },
 {
  "name": "전남대학교병원 새병원",
  "year": "2031년 완공 목표",
  "region": "광주 학동",
  "size": "기존 병원 전면 신축 (예타 기준 1,070병상)",
  "hire": "10~25명 (증원분)",
  "when": "2030년~",
  "type": "uni"
 },
 {
  "name": "울산의료원",
  "year": "2031년 개원 목표 (예타 면제 추진)",
  "region": "울산 북구",
  "size": "200병상 어린이 특화 공공",
  "hire": "8~14명",
  "when": "2030년~",
  "type": "pub"
 },
 {
  "name": "과천 아주대병원",
  "year": "2032년 목표",
  "region": "경기 과천",
  "size": "262병상 (2026년 8월 병상 승인)",
  "hire": "10~18명",
  "when": "2031년~",
  "type": "uni"
 },
 {
  "name": "국립순천대 대학병원",
  "year": "2032년 9월 개원 목표",
  "region": "전남 순천",
  "size": "500병상",
  "hire": "25~40명",
  "when": "2031년~",
  "type": "uni"
 },
 {
  "name": "목포 전남대병원 분원",
  "year": "2033년 개원 목표 (2028년 착공)",
  "region": "전남 목포",
  "size": "500병상",
  "hire": "25~40명",
  "when": "2032년~",
  "type": "uni"
 },
 {
  "name": "경기 동북부 공공의료원 (양주·남양주)",
  "year": "2033년 개원 목표 (예타 신청)",
  "region": "경기 양주·남양주",
  "size": "각 300병상 이상",
  "hire": "곳당 12~20명",
  "when": "2032년~",
  "type": "pub"
 },
 {
  "name": "고려대 동탄병원",
  "year": "2035년 목표",
  "region": "경기 화성",
  "size": "700병상",
  "hire": "30~45명",
  "when": "2033년~",
  "type": "uni"
 },
 {
  "name": "위례성심병원 (강동성심)",
  "year": "개원 미정 (2027년 착공 목표)",
  "region": "서울 송파 위례",
  "size": "700병상",
  "hire": "30~45명",
  "when": "2030년 이후",
  "type": "uni"
 },
 {
  "name": "국립경국대 의대 부속병원 (안동)",
  "year": "미정 (의대 2030년 개교)",
  "region": "경북 안동",
  "size": "500병상 이상",
  "hire": "25~40명",
  "when": "2030년대",
  "type": "uni"
 },
 {
  "name": "영월의료원 이전신축",
  "year": "미정 (민간사업자 응모 없음)",
  "region": "강원 영월",
  "size": "300병상 공공",
  "hire": "5~10명 (증원분)",
  "when": "미정",
  "type": "pub"
 },
 {
  "name": "거창적십자병원 이전신축",
  "year": "미정 (예타 진행)",
  "region": "경남 거창",
  "size": "200~300병상 검토",
  "hire": "4~8명 (증원분)",
  "when": "미정",
  "type": "pub"
 },
 {
  "name": "파주 조선대병원 분원",
  "year": "미정 (2027년 협약 목표)",
  "region": "경기 파주 서패동",
  "size": "500병상",
  "hire": "25~40명",
  "when": "미정",
  "type": "uni"
 },
 {
  "name": "안산 한양대병원",
  "year": "미정 (재원 협의 중)",
  "region": "경기 안산 ERICA",
  "size": "500병상",
  "hire": "25~40명",
  "when": "미정",
  "type": "uni"
 }
];
const TO_PREP = {"gen": "면허 + 실무 경험. 민간 종합병원은 서류·면접 위주로 뽑는 곳이 많아 CT·MRI·초음파 가능 여부와 당직 가능 여부를 준비", "uni": "면허 + 토익 700~900점대(병원별 지원요건 확인) + AI역량검사. 개원 공채는 경력자와 함께 뽑으니 CT·MRI 등 임상 1~2년이 유리", "rt": "방사선치료 실무 경력이 사실상 핵심. RI 면허(일반·감독), 종양학과 실습·계약직 경험", "pub": "블라인드 채용 대비: NCS·전공 필기, 면허, 한국사·컴활 등 가점은 공고에서 확인"};
const TO_NOTES = ["신규 인원은 병상 수·장비로 어림한 값이며 병원이 발표한 정원이 아니다 (800병상 대학병원의 방사선사 전체를 60~90명으로 가정, 기존 병원 이동분 제외).", "개원 일정은 자주 밀린다. 공개 보도 기준이며 2026년 12월에 정리했다. 양성자·중입자 일정은 가동 목표다."];

function renderIntelTab(){
  // 병원 정보 전체를 아직 안 받았으면, 이 탭이 보일 때만 받아서 그린다
  if (APP.intel?.partial){ if ($("pIntel") && !$("pIntel").hidden) ensureIntel().then(() => { if (!APP.intel?.partial) renderIntelTab(); }); return; }
  const hmap = APP.intel?.hospitals || {};
  const totalHosps = Object.keys(hmap).length;
  const showChat = hasChatIntel();
  const hasFuture = NEW_TO.length > 0;
  const hasChatCats = showChat && Object.values(hmap).some(h => (h.total_items || 0) > 0);
  if ($("btnIntelFuture")) $("btnIntelFuture").hidden = !hasFuture;
  if ($("intelModeSeg")) $("intelModeSeg").hidden = !hasFuture;
  if ($("ifCat")) $("ifCat").hidden = !hasChatCats;
  if (INTEL_MODE !== "future" || !hasFuture) INTEL_MODE = "hosp";

  $("bIntel").textContent = totalHosps;

  $("intelHospPane").hidden = INTEL_MODE !== "hosp";
  $("intelFuturePane").hidden = INTEL_MODE !== "future";

  if (INTEL_MODE === "hosp"){
    const q = ($("iq")?.value || "").trim().toLowerCase();
    const tier = $("ifTier")?.value || "";
    const cat = $("ifCat")?.value || "";
    let list = Object.entries(hmap).map(([name, d]) => ({ name, ...d }));
    list = list.filter(h => {
      if (tier && h.tier !== tier) return false;
      if (!blindMatch(h, $("ifBlind")?.value)) return false;
      if (!modMatch(h, $("ifMod")?.value)) return false;
      if (cat && !(h[cat] && h[cat].length)) return false;
      if (q){
        const eqTxt = h.key_equipment ? Object.values(h.key_equipment).flat().join(" ") : "";
        const cvTxt = h.core_values ? `${h.core_values.mission||""} ${(h.core_values.values||[]).join(" ")} ${(h.core_values.issues||[]).join(" ")}` : "";
        const amTxt = `${h.blind ? BLIND_LABEL[h.blind.type] : ""} ${h.group_policy||""} ${Object.values(h.apply_meta||{}).join(" ")} ${Object.values(h.infra||{}).join(" ")}`;
        const hay = (h.name + " " + (h.place||"") + " " + (h.region||"") + " " + (h.summary||"") + " " + (h.desc||"") + " " + eqTxt + " " + cvTxt + " " + amTxt + " " + INTEL_CATS.map(([k]) => (h[k]||[]).map(x => `${x.text} ${x.tag||""}`).join(" ")).join(" ")).toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    list.sort((a,b) => (tierOrder(a.tier) - tierOrder(b.tier)) || ((b.beds||0) - (a.beds||0)) || a.name.localeCompare(b.name, "ko"));
    $("intelGrid").innerHTML = list.map(h => {
      const tm = tierMeta(h.tier);
      const cov = hospitalCoverage(h.name, h);
      const covStyle = cov.code === "direct" ? "color:var(--ok);border-color:var(--ok-line)" : cov.code === "agg" ? "color:var(--amber);border-color:var(--amber-line)" : "";
      const isFav = typeof loadFavHospitals === "function" && loadFavHospitals().includes(h.name);
      const histLine = historyPeakLine(hospitalHistory(h.name));
      const inCmp = INTEL_CMP.includes(h.name);
      const extraBadges = [`<span class="icat-tag" style="${covStyle}">${esc(cov.label)}</span>`];
      if (isFav) extraBadges.unshift('<span class="icat-tag" style="color:var(--amber);border-color:var(--amber-line)">🔔 찜함</span>');
      if (h.key_equipment && Object.values(h.key_equipment).some(a => a && a.length)) extraBadges.push('<span class="icat-tag" style="color:var(--accent);border-color:var(--accent-line)">장비</span>');
      if (h.core_values?.mission) extraBadges.push('<span class="icat-tag" style="color:var(--ok);border-color:var(--ok-line)">핵심가치</span>');
      if (h.blind) extraBadges.push(`<span class="icat-tag">${BLIND_LABEL[h.blind.type]||"블라인드"}</span>`);
      if (h.apply_meta) extraBadges.push('<span class="icat-tag">지원요건</span>');
      if (h.group_policy) extraBadges.push('<span class="icat-tag" style="color:var(--amber);border-color:var(--amber-line)">중복규정</span>');
      if (showChat && (h.infra?.dorm || h.infra?.pension)) extraBadges.push('<span class="icat-tag">기숙사·연금</span>');
      const tags = extraBadges.join("") + (showChat ? INTEL_CATS.filter(([k]) => (h[k]||[]).length > 0).map(([k,l]) => `<span class="icat-tag">${l} ${h[k].length}</span>`).join("") : "");
      const subSummary = (showChat && h.summary?.length >= 60 && h.summary) || h.desc || h.core_values?.mission || (h.apply_meta?.toeic ? `어학: ${h.apply_meta.toeic}` : "클릭하여 장비·핵심가치·지원규정을 확인하세요.");
      return `<div class="icard" data-intel-hosp="${esc(h.name)}">
        <div class="icard-top">
          <h3>${esc(h.name)}</h3>
          <button type="button" class="icard-cmp" data-cmp-hosp="${esc(h.name)}" aria-pressed="${inCmp}">${inCmp ? "비교중" : "+ 비교"}</button>
        </div>
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap">
          <span class="tier-micro ${tm.cls}">${esc(h.tier)}</span>
          <span style="font-size:11.5px;color:var(--faint)">${esc(h.place||h.region||"")}${(showChat && h.latest_date) ? ` · 최신 ${esc(h.latest_date)}` : ""}</span>
        </div>
        ${histLine ? `<div style="font-size:11.5px;color:var(--accent);font-weight:600;margin-top:2px">${esc(histLine)}</div>` : ""}
        <p class="icard-sum">${esc(subSummary)}</p>
        <div class="icard-tags">${tags}</div>
      </div>`;
    }).join("");
    $("intelGrid").querySelectorAll("[data-cmp-hosp]").forEach(btn => btn.addEventListener("click", e => {
      e.stopPropagation();
      const nm = btn.dataset.cmpHosp;
      if (INTEL_CMP.includes(nm)) INTEL_CMP = INTEL_CMP.filter(x => x !== nm);
      else if (INTEL_CMP.length >= 3) { toast("최대 3곳까지 비교할 수 있어요."); return; }
      else INTEL_CMP.push(nm);
      renderIntelTab();
    }));
    $("intelGrid").querySelectorAll("[data-intel-hosp]").forEach(el => el.addEventListener("click", () => openIntelSheet(el.dataset.intelHosp)));
    renderIntelCmpBar();
    $("emptyIntel").hidden = list.length > 0;
  } else if (INTEL_MODE === "future"){
    const row = (k,v) => `<li><strong>${k}</strong> ${esc(v)}</li>`;
    $("futureGrid").innerHTML = `<div class="gcard" style="grid-column:1/-1">
      <h3>숫자는 추정치다</h3>
      <ul>${TO_NOTES.map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    </div>` + NEW_TO.map(f => { const img = (APP.intel?.to_photos || {})[f.name]; return `<div class="gcard${img ? " to-link" : ""}"${img ? ` data-to="${esc(f.name)}" role="button" tabindex="0"` : ""}>
      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap">
        <span class="ri-pill opt">${esc(f.year)}</span>
        <span style="font-size:11.5px;color:var(--faint)">${esc(f.region)}</span>
      </div>
      <h3 style="margin-top:6px">${esc(f.name)}</h3>
      <ul style="margin-top:6px">${row("규모", f.size)}${row("방사선사 신규(추정)", f.hire)}${row("채용 예상", f.when)}${row("준비", TO_PREP[f.type])}</ul>
      ${img ? '<div class="to-more">조감도 보기 ›</div>' : ""}
    </div>`; }).join("");
    $("futureGrid").querySelectorAll("[data-to]").forEach(el => {
      el.addEventListener("click", () => openFutureSheet(el.dataset.to));
      el.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " "){ e.preventDefault(); openFutureSheet(el.dataset.to); } });
    });
  }
}

function openFutureSheet(name){
  const f = NEW_TO.find(x => x.name === name), img = (APP.intel?.to_photos || {})[name];
  if (!f || !img) return;
  const row = (k,v) => `<li><strong>${k}</strong> ${esc(v)}</li>`;
  SHEET_HOSP = "";
  $("sheetTitle").textContent = f.name;
  setSheetLogo("");
  $("sheetSub").innerHTML = `<span class="ri-pill opt">${esc(f.year)}</span><span style="font-size:12px;color:var(--faint)">${esc(f.region)}</span>`;
  $("sheetBody").innerHTML = `<figure class="sheet-photo to-photo">${photoPicture(img.url)}<img src="${esc(photoFullUrl(img.url))}" alt="${esc(f.name)} 조감도" decoding="async"${img.thumb ? ` style="background-image:url(data:image/webp;base64,${esc(img.thumb)})"` : ""} onerror="photoErr(this)">${photoPicture(img.url) ? "</picture>" : ""}<figcaption><a href="${esc(safeUrl(img.page))}" target="_blank" rel="noopener">${f.name === "근로복지공단 울산병원" ? "사진" : "조감도"}: ${esc(img.credit)}</a></figcaption></figure>
    <div class="exam-box"><ul style="margin:0;padding-left:17px;font-size:13px;line-height:1.7">${row("규모", f.size)}${row("방사선사 신규(추정)", f.hire)}${row("채용 예상", f.when)}${row("준비", TO_PREP[f.type])}</ul></div>`;
  $("sheetBody").scrollTop = 0;
  $("sheetFootNote").textContent = "조감도는 계획안이라 실제와 다를 수 있음 · 일정은 2026년 12월 보도 기준";
  $("sheetFootActs").innerHTML = "";
  showSheetModal();
}


// 로고는 다 합쳐 5MB쯤이라, 공개 사이트에서는 한 번 받아 폰에 저장해 둔다 (데이터 절약 모드·2G 제외)
async function prefetchLogos(){
  const net = navigator.connection;
  if (LOCAL_MODE || !window.caches || !navigator.serviceWorker?.controller || net?.saveData || /2g/.test(net?.effectiveType || "")) return;
  try {
    const cache = await caches.open("rad-photos-v1");
    const urls = [...new Set(Object.values(LOGOS || {}).map(v => v.url))];
    for (let i = 0; i < urls.length; i += 6){
      await Promise.all(urls.slice(i, i + 6).map(async u => { if (!(await cache.match(u))) await cache.add(u); }).map(p => p.catch(() => null)));
    }
  } catch(e){}
}
// 병원 버튼에 손이 닿는 순간 사진과 로고를 먼저 받아, 창이 열릴 때 바로 보이게 한다
function warmHospital(e){
  const b = e.target.closest?.("[data-intel-hosp],[data-prep-intel],[data-sim-intel]");
  if (!b) return;
  const found = findHospitalIntel(b.dataset.intelHosp || b.dataset.prepIntel || b.dataset.simIntel);
  if (!found) return;
  const url = found.data.photo?.url;
  if (url) new Image().src = (!photoNeedsFull() && photoSmallUrl(url)) || photoFullUrl(url);
  const logo = (LOGOS || {})[found.name];
  if (logo) showLogo(new Image(), logo.url);
}

// 병원 사진은 Cloudflare R2 공개 버킷에서 서빙한다 (저장소 용량 절감)
const PHOTO_BASE = "https://pub-923fb9671195458d956e7dadc57bc7f5.r2.dev/";
let photosPrefetched = false;
// 병원 사진: 휴대폰·보통 화면은 가벼운 AVIF(가로 960, 원본의 절반 크기), 고해상도 큰 화면(맥·아이패드)은 원본 webp
function photoNeedsFull(){ return (window.devicePixelRatio || 1) >= 2 && window.innerWidth > 520; }
function photoFullUrl(url){ return url && url.startsWith("photos/") ? PHOTO_BASE + url : (url || ""); }
function photoSmallUrl(url){ const m = /^photos\/([0-9a-f]{12})\.webp$/.exec(url || ""); return m ? `${PHOTO_BASE}photos/m/${m[1]}.avif` : ""; }
// 여는 태그만 돌려준다. 빈 문자열이면 원본만 쓴다
function photoPicture(url){ const s = photoNeedsFull() ? "" : photoSmallUrl(url); return s ? `<picture><source type="image/avif" srcset="${esc(s)}">` : ""; }
// 가벼운 사진을 못 받으면 원본으로 다시, 원본도 없으면 사진 칸을 지운다
function photoErr(img){
  const pic = img.parentNode;
  if (pic && pic.tagName === "PICTURE" && /\.avif/.test(img.currentSrc || "")){ pic.querySelector("source")?.remove(); img.src = img.getAttribute("src"); return; }
  img.closest("figure")?.remove();
}
const AVIF_OK = new Promise(r => { const i = new Image(); i.onload = () => r(i.width > 0); i.onerror = () => r(false); i.src = "data:image/avif;base64,AAAAIGZ0eXBhdmlmAAAAAGF2aWZtaWYxbWlhZk1BMUIAAADybWV0YQAAAAAAAAAoaGRscgAAAAAAAAAAcGljdAAAAAAAAAAAAAAAAGxpYmF2aWYAAAAADnBpdG0AAAAAAAEAAAAeaWxvYwAAAABEAAABAAEAAAABAAABGgAAAB0AAAAoaWluZgAAAAAAAQAAABppbmZlAgAAAAABAABhdjAxQ29sb3IAAAAAamlwcnAAAABLaXBjbwAAABRpc3BlAAAAAAAAAAIAAAACAAAAEHBpeGkAAAAAAwgICAAAAAxhdjFDgQ0MAAAAABNjb2xybmNseAACAAIAAYAAAAAXaXBtYQAAAAAAAAABAAEEAQKDBAAAACVtZGF0EgAKCBgANogQEAwgMg8f8D///8WfhwB8+ErK42A="; });
function prefetchPhotos(){
  if (photosPrefetched) return;
  // 전부 받지 않고, 별표 공고와 2주 안에 마감하는 공고의 병원 사진만 미리 받는다. 나머지는 상세를 열 때 받는다
  if (navigator.connection && (navigator.connection.saveData || /2g/.test(navigator.connection.effectiveType || ""))) return;
  const bms = APP.bookmarks || {};
  const soon = (APP.docs?.jobs || []).filter(j => { const d = dleft(j); return bms[j.id]?.starred || (d >= 0 && d <= 14); });
  let urls = [...new Set(soon.map(j => findHospitalIntel(j.org)?.data?.photo?.url).filter(u => u && u.startsWith("photos/")))].slice(0, 24);
  if (!urls.length) return;
  // 상세창이 실제로 쓸 파일을 받는다
  photosPrefetched = true;
  setTimeout(async () => {
    const useSmall = !photoNeedsFull() && await AVIF_OK;
    urls = urls.map(u => (useSmall && photoSmallUrl(u)) || photoFullUrl(u));
    // 서비스워커가 아직 안 붙은 첫 방문에도 남도록 캐시에 직접 넣는다
    let cache = null;
    try { if (!LOCAL_MODE && window.caches) cache = await caches.open("rad-photos-v1"); } catch(e){}
    const get = async u => {
      if (!cache) return fetch(u, { priority: "low" });
      if (!(await cache.match(u))) await cache.add(u);
    };
    for (let i = 0; i < urls.length; i += 6){
      await Promise.all(urls.slice(i, i + 6).map(u => get(u).catch(() => null)));
    }
  }, 200);
}


// 다크모드: 흰 상자를 깔지 않고, 어두운 색 글자·도형만 밝게 바꾼 그림을 만든다.
// 흰색·금색이 섞였거나 네모 바탕인 덩어리(엠블럼 등)는 자체 대비가 있어 그대로 둔다
const DARK_LOGOS = {};
function lightenForDark(d, w, h){
  const lin = v => (v /= 255) <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  const seen = new Uint8Array(w * h), stack = [];
  for (let s = 0; s < w * h; s++){
    if (seen[s] || d[s * 4 + 3] <= 100) continue;
    const part = []; let white = 0, light = 0, x0 = w, x1 = 0, y0 = h, y1 = 0; seen[s] = 1; stack.push(s);
    while (stack.length){
      const i = stack.pop(), x = i % w, o = i * 4;
      part.push(i);
      const y = (i - x) / w;
      x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y);
      if (d[o + 3] > 200){
        if (Math.min(d[o], d[o+1], d[o+2]) > 235) white++;
        if (0.2126 * lin(d[o]) + 0.7152 * lin(d[o+1]) + 0.0722 * lin(d[o+2]) > 0.35) light++;
      }
      for (const n of [x > 0 ? i - 1 : -1, x < w - 1 ? i + 1 : -1, i - w, i + w])
        if (n >= 0 && n < w * h && !seen[n] && d[n * 4 + 3] > 100){ seen[n] = 1; stack.push(n); }
    }
    const bw = x1 - x0 + 1, bh = y1 - y0 + 1;
    if (white > part.length * 0.05 || light > part.length * 0.08 || (bw >= 40 && bh >= 40 && part.length > bw * bh * 0.85)) continue;
    for (const i of part){
      const o = i * 4, r = d[o], g = d[o+1], b = d[o+2];
      if (0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b) >= 0.16) continue;
      // 색조·채도는 두고 밝기만 올린다
      const max = Math.max(r, g, b) / 255, min = Math.min(r, g, b) / 255, l = (max + min) / 2;
      const c = max - min, sat = c ? c / (1 - Math.abs(2 * l - 1)) : 0;
      const nl = Math.max(0.72, 1 - l * 0.6), nc = (1 - Math.abs(2 * nl - 1)) * Math.min(1, sat);
      [r, g, b].forEach((v, k) => { d[o + k] = Math.round(255 * (nl + (c ? (v / 255 - l) / c * nc : 0))); });
    }
  }
  return d;
}
function showLogo(img, url){
  const dark = document.documentElement.dataset.theme === "dark";
  img.dataset.logo = url;
  if (!dark){ img.src = url; return; }
  if (DARK_LOGOS[url]){ img.src = DARK_LOGOS[url]; return; }
  img.removeAttribute("src");
  const raw = new Image();
  raw.onload = () => {
    const k = Math.min(3, 360 / Math.max(raw.naturalWidth || 300, raw.naturalHeight || 100));
    const c = document.createElement("canvas");
    c.width = Math.max(1, Math.round((raw.naturalWidth || 300) * k));
    c.height = Math.max(1, Math.round((raw.naturalHeight || 100) * k));
    const x = c.getContext("2d");
    x.drawImage(raw, 0, 0, c.width, c.height);
    const data = x.getImageData(0, 0, c.width, c.height);
    lightenForDark(data.data, c.width, c.height);
    x.putImageData(data, 0, 0);
    DARK_LOGOS[url] = c.toDataURL("image/png");
    if (img.dataset.logo === url) img.src = DARK_LOGOS[url];
  };
  raw.onerror = () => { img.src = url; };
  raw.src = url;
}
function setSheetLogo(key){
  const el = $("sheetLogo"), bar = $("sheetLogos"), logo = lookupLogo(key);
  if (bar){ bar.innerHTML = ""; bar.hidden = true; }
  el.hidden = !logo;
  if (logo){ el.onerror = () => { el.hidden = true; }; showLogo(el, logo.url); el.alt = key + " 로고"; }
  else el.removeAttribute("src");
}
// 1개 로고는 헤더 우측 상단, 2개 이상은 헤더 하단 1줄 로고 바로 통일
function setSheetLogos(keys, fallbackKey){
  const resolved = (keys || []).filter(k => lookupLogo(k));
  if (resolved.length <= 1){
    setSheetLogo(resolved[0] || fallbackKey || "");
    return;
  }
  setSheetLogo("");
  const bar = $("sheetLogos");
  if (!bar) return;
  bar.innerHTML = resolved.map(k => `<img alt="${esc(k)} 로고" onerror="this.remove()">`).join("");
  [...bar.children].forEach((img, i) => showLogo(img, lookupLogo(resolved[i]).url));
  bar.hidden = false;
}

function initIntel(){
document.addEventListener("pointerdown", warmHospital, { passive: true });
document.addEventListener("pointerover", warmHospital, { passive: true });
setTimeout(() => { if (!LOGOS) loadLogos(); }, 1500);

$("tIntel").addEventListener("click", () => { setTab("intel"); renderIntelTab(); });
$("btnCloseSheet").addEventListener("click", closeSheetModal);
$("intelModal").addEventListener("click", e => { if (e.target === $("intelModal")) closeSheetModal(); });
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("intelModal").hidden) closeSheetModal(); });
document.querySelectorAll("#intelModeSeg button").forEach(b => b.addEventListener("click", () => {
  INTEL_MODE = b.dataset.imode;
  document.querySelectorAll("#intelModeSeg button").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.imode === INTEL_MODE)));
  renderIntelTab();
}));
  ["ifTier","ifCat","ifBlind","ifMod"].forEach(id => { if ($(id)) $(id).addEventListener("input", () => renderIntelTab()); });
  $("iq").addEventListener("input", debounced(() => renderIntelTab()));
}
