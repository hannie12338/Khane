// 병원 정보·상세 시트·조감도·사진/로고 캐시. 화면 연결은 index.html 이 initIntel()을 부를 때 한다.
// 채용공고의 표기가 병원 정보 이름과 다른 곳 (같은 병원으로 확인한 것만)
const ORG_ALIAS = {
  "(복)양친사회복지회 성남중앙병원": "성남중앙병원",
  "/지샘병원": "지샘병원",
  "검단 탑 종합병원": "검단탑병원",
  "천주교부산교구메리놀병원": "메리놀병원",
  "H+양지병원": "에이치플러스양지병원",
  "부민서울병원": "서울 부민병원",
  "정병원": "성남정병원",
  "동아대학교의료원": "동아대학교병원",
  "CM병원": "씨엠병원"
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
  if (LOGOS || logosLoading) return;
  logosLoading = true;
  try {
    const r = await fetch("./logos.json", { cache: "no-cache" });
    if (r.ok){ LOGOS = (await r.json()).logos || {}; LOGOS_NORM = null; if (!$("intelModal").hidden && SHEET_HOSP) setSheetLogo(SHEET_HOSP); if (!$("pAlt").hidden) renderAltTab(); }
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
  if (top.length) return `${top.join("·")}월에 많았음 (최근 1년 ${hist.total}건${hist.regular ? ` · 정규 ${hist.regular}` : ""})`;
  return hist.last_month ? `최근 ${hist.last_month} 채용 (최근 1년 ${hist.total}건)` : `최근 1년 ${hist.total}건`;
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
  // 같은 부서·고용형태는 한 줄로 묶고 몇 월에 나왔는지만 보여 준다
  const rec = hist.recent || [], groups = new Map();
  rec.forEach(r => {
    const reg = r.type === "정규직";
    const dept = r.dept && !["기타", "방사선사"].includes(r.dept) ? r.dept : "부서 안 적힘";
    const kind = !r.type || r.type === "채용공고" ? "고용형태 안 적힘" : r.type;
    const k = dept + "|" + kind, g = groups.get(k) || { dept, kind, reg, n: 0, months: new Map() };
    g.n++; g.months.set(r.month || "", (g.months.get(r.month || "") || 0) + 1);
    groups.set(k, g);
  });
  const monTxt = g => [...g.months].sort((a, b) => b[0].localeCompare(a[0])).filter(([m]) => m)
    .map(([m, n]) => `${Number(m.slice(5, 7))}월${n > 1 ? `(${n})` : ""}`).join(", ");
  const rows = [...groups.values()].sort((a, b) => b.reg - a.reg || b.n - a.n)
    .map(g => `<li><span class="hr-name">${esc(g.dept)} <b class="${g.reg ? "reg" : ""}">${esc(g.kind)}</b></span><span class="hr-n">${g.n}회</span><span class="hr-m">${esc(monTxt(g))}</span></li>`).join("");
  return `<div class="sheet-sec"><h3 class="sheet-sec-title">채용 이력</h3>
    <div class="exam-box">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;font-size:11.5px;color:var(--faint);margin-bottom:4px">
        <span>${esc(historyPeakLine(hist))}</span>
        <span><span style="color:var(--accent)">■</span> 정규 <span style="color:var(--amber);margin-left:6px">■</span> 계약/기타</span>
      </div>
      <div class="hist-bars">${bars}</div>
      ${rows ? `<ul class="hist-rec">${rows}</ul>${hist.total > rec.length ? `<div class="hist-more">최근 ${rec.length}건만 묶은 목록이에요</div>` : ""}` : ""}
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

// 장비 클릭 시 실물 사진 + 정밀 스펙 사전 (docs/equip_catalog.json 지연 로딩)
let EQUIP_CAT = null, EQUIP_CAT_P = null, EQUIP_COMPILED = null;
function loadEquipCatalog(){
  if (EQUIP_CAT) return Promise.resolve(EQUIP_CAT);
  if (EQUIP_CAT_P) return EQUIP_CAT_P;
  const url = LOCAL_MODE ? "/equip_catalog.json?t=" + Date.now() : "./equip_catalog.json";
  EQUIP_CAT_P = fetch(url, { cache: "no-cache" })
    .then(r => r.ok ? r.json() : null)
    .then(data => {
      if (data && Array.isArray(data.models)){
        EQUIP_CAT = data;
        EQUIP_COMPILED = data.models.map(m => ({ ...m, rx: new RegExp(m.re, "i") }));
      }
      EQUIP_CAT_P = null;
      return EQUIP_CAT;
    }).catch(() => { EQUIP_CAT_P = null; return null; });
  return EQUIP_CAT_P;
}

const EQ_MOD_FALLBACK = {
  XR: ["일반촬영장치 (DR/CR)", "흉부·복부·골격계 기본 X선 진단을 수행하는 영상의학과 기본 촬영 장비입니다."],
  CT: ["전산화단층촬영장치 (CT)", "X선관 회전으로 인체 단면 및 3D 혈관·장기 영상을 신속하게 획득하는 진단 장비입니다."],
  MRI: ["자기공명영상장치 (MRI)", "방사선 피폭 없이 강한 자기장과 고주파로 뇌·척추·관절·연부조직을 고대조도로 촬영합니다."],
  Angio: ["혈관조영촬영장치 (Angio)", "실시간 X선 투시와 조영제로 심·뇌·복부 혈관을 시각화하고 중재시술(스텐트·색전술)을 지원합니다."],
  Fluoro: ["X선 투시촬영장치 (Fluoroscopy)", "조영제를 이용해 위장관·비뇨기·담도 등의 움직임을 실시간 동영상으로 관찰·촬영합니다."],
  CArm: ["이동형 C-arm 투시장치", "수술실·시술실로 이동해 정형·척추·혈관 시술 중 실시간 X선 영상을 제공합니다."],
  Mammo: ["유방촬영장치 (Mammography)", "저에너지 X선으로 유방 조직의 미세석회화와 조기 종괴를 검출하는 유방 전용 장비입니다."],
  US: ["초음파 진단장치 (Ultrasound)", "방사선 없이 초음파 반사파로 복부·심장·혈관·갑상선·근골격 등을 실시간 단면 검사합니다."],
  BMD: ["골밀도 측정기 (BMD / DEXA)", "이중에너지 X선(DEXA)으로 요추·대퇴골의 골밀도를 정량 측정해 골다공증을 진단합니다."],
  RT: ["방사선치료장치 (RT / LINAC)", "고에너지 방사선을 종양에 정밀 조사해 암세포를 치료하는 방사선종양학과 핵심 장비입니다."],
  NM: ["핵의학 영상장치 (PET/CT · SPECT)", "방사성의약품 투여 후 체내 대사·기능 분포를 영상화해 암·심장·뼈 질환을 진단합니다."],
  Dental: ["치과용 X선 · CBCT 촬영장치", "파노라마·세팔로·3D 치과용 CBCT로 치아·악골·턱관절을 정밀 촬영합니다."],
  ESWL: ["체외충격파 쇄석기 (ESWL)", "체외에서 발생시킨 충격파로 요로·신장 결석을 비수술적으로 분쇄합니다."],
};
function describeEquipment(modKey, rawLabel){
  const clean = String(rawLabel || "").replace(/\s*\([^)]*대[^)]*\)\s*$/, "").trim();
  if (EQUIP_COMPILED){
    for (const m of EQUIP_COMPILED){
      if (m.rx.test(clean)){
        return { name: clean, badge: m.badge, specs: m.specs || [], desc: m.desc };
      }
    }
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
  const catFb = EQUIP_CAT?.fallbacks?.[modKey];
  if (catFb){
    const badge = [mfg, catFb.badge, ...specHints].filter(Boolean).join(" · ");
    return { name: clean, badge, specs: catFb.specs || [], desc: catFb.desc };
  }
  const fb = EQ_MOD_FALLBACK[modKey] || ["의료영상장비", "해당 진료과·검사실에서 운용 중인 방사선·영상 진단 장비입니다."];
  const badge = [mfg, fb[0], ...specHints].filter(Boolean).join(" · ");
  return { name: clean, badge, specs: [], desc: fb[1] };
}

function renderEquipExplainHtml(info){
  const specsHtml = (info.specs || []).length
    ? `<div class="eq-specs">${info.specs.map(([k, v]) => `<span class="eq-spec-chip"><span>${esc(k)}</span> ${esc(v)}</span>`).join("")}</div>` : "";
  return `<div class="eq-exp-body">
    <div class="eq-explain-head"><b>${esc(info.name)}</b><span class="icat-tag">${esc(info.badge)}</span></div>
    ${specsHtml}
    <p class="eq-exp-desc">${esc(info.desc)}</p>
  </div>`;
}

// 면접 질문 원문은 건드리지 않고 형태(전형 정보 / 번호 질문 리스트 / 분위기 메모)만 깔끔히 정리
function parseInterviewStructure(rawText){
  const lines = String(rawText || "").replace(/\r\n?/g, "\n").split("\n").map(s => s.trim()).filter(Boolean);
  const ctx = [], qBlocks = [], notes = [];
  let seenQ = false;
  let qCount = 0;
  const isSubHead = s => /^(?:\[?\s*(?:공통\s*질문|개별\s*질문|개인\s*질문|직무\s*질문|전공\s*질문|인성\s*질문|실무\s*면접|최종\s*면접|1차\s*면접|2차\s*면접|면접\s*질문|꼬리\s*질문)\s*\]?\s*:?)$/.test(s);
  const isQLine = s => /^(?:\d{1,2}\s*[.)]\s*|[Qq]\d*\s*[.:)]\s*|[-•·▪○●]\s+)/.test(s);
  const isNoteLine = s => /^(?:※|Tmi\)|tmi\)|참고\)|분위기|면접관|면접\s*(?:대상자|응시자|인원|시간|방식)|기억나는|굉장히|전체적|마무리\s*멘트|주차증|합격\s*후기|꿀팁)/i.test(s);
  for (const raw of lines){
    // 내용 없는 빈 번호줄(예: "3.")은 형태만 정리하며 건너뜀
    if (/^\d{1,2}\s*[.)]\s*$/.test(raw)) continue;
    if (isSubHead(raw)){
      seenQ = true;
      qBlocks.push({ type: "sub", text: raw.replace(/^\[|\]$|:$/g, "").trim() });
      continue;
    }
    if (isQLine(raw)){
      const cleaned = raw.replace(/^(?:\d{1,2}\s*[.)]\s*|[Qq]\d*\s*[.:)]\s*|[-•·▪○●]\s+)/, "").trim();
      if (!cleaned) continue;
      seenQ = true;
      qCount++;
      qBlocks.push({ type: "q", num: qCount, text: cleaned });
      continue;
    }
    if (!seenQ){
      ctx.push(raw.replace(/^※\s*/, ""));
    } else if (isNoteLine(raw) || raw.length > 42 && !/[?？]$/.test(raw)){
      notes.push(raw.replace(/^※\s*/, ""));
    } else if (/[?？]$/.test(raw) || /질문|이유|경험|장단점|포부|자기소개/.test(raw)){
      qCount++;
      qBlocks.push({ type: "q", num: qCount, text: raw });
    } else {
      notes.push(raw.replace(/^※\s*/, ""));
    }
  }
  return { ctx, qBlocks, notes, qCount };
}

function interviewDateSortKey(it){
  const d = String(it?.date || "").trim();
  const mFull = /^(20\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})/.exec(d);
  if (mFull) return `${mFull[1]}-${mFull[2].padStart(2,"0")}-${mFull[3].padStart(2,"0")}`;
  const mYm = /^(20\d{2})[.\-/](\d{1,2})/.exec(d);
  if (mYm) return `${mYm[1]}-${mYm[2].padStart(2,"0")}-00`;
  return "0000-00-00";
}
function formatInterviewDateBadge(d){
  const s = String(d || "").trim();
  if (!s) return "시기 미상";
  if (/^20\d{2}-\d{2}-\d{2}$/.test(s)) return s.replace(/-/g, ".");
  if (/^20\d{2}-\d{2}$/.test(s)) return s.replace(/-/g, ".");
  if (s === "면접모음") return "시기 미상";
  return s.replace(/\s*[·/]?\s*\(?엑셀[^)·]*\)?/g, "").trim() || "시기 미상";
}
// 칸에는 출처 대신 부서를 보여준다
function interviewDept(it){
  const tag = String(it.tag || "");
  // '면접 후기'·'면접자'·'계약직'처럼 부서가 아닌 태그는 내용에서 찾는다
  if (/영상|종양|방종|핵의학|심장|심혈관|초음파|산부|검진|건진|치과|MRI|CT/.test(tag)) return tag.replace(/\s*[(·].*$/, "");
  const t = String(it.text || "");
  const rules = [["방종", /방종|방사선종양|종양학|치료팀|선형가속|LINAC/i], ["핵의학", /핵의학|PET|SPECT|감마카메라|동위원소/i],
    ["심혈관", /심혈관|혈관조영|angio|부정맥|심도자/i], ["초음파", /초음파|산부인과/], ["건진", /검진|건진|건강증진/],
    ["영상의학", /영상의학|일반촬영|CT|MRI|X-?ray|촬영/i]];
  const hit = rules.find(([, rx]) => rx.test(t));
  return hit ? hit[0] : "부서 미상";
}
function renderFormattedInterviewItem(it){
  const { ctx, qBlocks, notes } = parseInterviewStructure(it.text);
  // 인사말·후기는 빼고 질문만. 번호 질문이 없으면 질문처럼 보이는 줄만 남긴다
  const isAsk = l => /[?？]|자기\s*소개|지원\s*동기|이유|포부|장단점|경험|말해|설명|목표|갈등/.test(l) && !/^(안녕|감사|다들|혹시|저는|오늘|금일|이번|조금)|면접.*(공유|정리|질문입니다|드립니다)/.test(l);
  let qs = qBlocks.filter(b => b.type === "q").map(b => b.text).filter(q => !/^(안녕|감사합니다)/.test(q));
  if (!qs.length) qs = [...ctx, ...notes].filter(isAsk);
  if (!qs.length) return "";
  // 거의 모든 면접이 자기소개로 시작해서, 제목은 그 다음 질문을 쓴다
  const head = qs.find(q => !/자기\s*소개/.test(q)) || qs[0];
  const title = head.length > 48 ? head.slice(0, 48) + "…" : head;
  return `<details class="sheet-item iv-item">
    <summary>
      <span class="sheet-tag">${esc(interviewDept(it))}</span>
      <span class="iv-sum-txt">${esc(title)}</span>
      <span class="iv-sum-cnt">질문 ${qs.length}</span>
      <span class="iv-sum-date">${esc(formatInterviewDateBadge(it.date))}</span>
    </summary>
    <div class="iv-body"><ol class="iv-q-list">${qs.map((q, n) => `<li class="iv-q-row"><span class="iv-q-num">Q${n + 1}</span><span>${esc(q)}</span></li>`).join("")}</ol></div>
  </details>`;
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
  if (!EQUIP_CAT) loadEquipCatalog();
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
    const rawItems = h[k] || [];
    if (!rawItems.length) return;
    const items = k === "interview"
      ? [...rawItems].sort((a, b) => interviewDateSortKey(b).localeCompare(interviewDateSortKey(a)))
      : rawItems;
    html += `<div class="sheet-sec"><h3 class="sheet-sec-title">${label} <span style="color:var(--faint);font-weight:500">(${items.length})</span></h3>`;
    if (k === "interview"){
      const im = APP.intel?.interview_meta;
      html += `<div class="iv-src-note">${esc(im?.period ? `${im.period} · 최신순` : "최신순")}</div>`;
    }
    items.forEach(it => {
      const txt = String(it.text || "");
      const dateLbl = formatInterviewDateBadge(it.date);
      if (k === "interview") html += renderFormattedInterviewItem(it);
      else html += `<div class="sheet-item">${esc(txt)}<div class="sheet-item-meta"><span class="sheet-tag">${esc(it.tag||"참고")}</span><span>${esc(dateLbl)}</span></div></div>`;
    });
    html += `</div>`;
  });
  $("sheetBody").innerHTML = html;
  $("sheetBody").querySelectorAll(".eq-chip[data-eq-name]").forEach(btn => btn.addEventListener("click", async () => {
    const acc = btn.closest(".eq-acc");
    const box = acc?.querySelector(".eq-explain");
    if (!box) return;
    const wasOn = btn.getAttribute("aria-pressed") === "true";
    acc.querySelectorAll(".eq-chip").forEach(x => x.setAttribute("aria-pressed", "false"));
    if (wasOn){ box.hidden = true; box.innerHTML = ""; return; }
    btn.setAttribute("aria-pressed", "true");
    if (!EQUIP_CAT) await loadEquipCatalog();
    const info = describeEquipment(btn.dataset.eqMod, btn.dataset.eqName);
    box.innerHTML = renderEquipExplainHtml(info);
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
        if (!textHit(hay, q)) return false;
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

$("tIntel").addEventListener("click", () => { setTab("intel"); if (!LOGOS) loadLogos(); renderIntelTab(); });
$("btnCloseSheet").addEventListener("click", () => closeSheetModal());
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
