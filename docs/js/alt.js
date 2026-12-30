// 공공·타직종(진출 백과·타직종 공고·해외 이민·자격 적합 진단). 화면 연결은 index.html 이 initAlt()을 부를 때 한다.
// 공공·타직종 자료(약 170KB)는 그 탭을 처음 열 때 받는다
let ALT_LOADED = false, ALT_P = null;
function loadAltCareers(){
  if (ALT_P) return ALT_P;
  ALT_P = (async () => {
    try {
      const r = await fetch(LOCAL_MODE ? "/alt_careers.json?t=" + Date.now() : "./alt_careers.json", { cache: "no-cache" });
      if (r.ok){ ALT_DATA = await r.json(); ALT_LOADED = true; }
    } catch (e) {}
    ALT_P = null;
    renderAltTab();
  })();
  return ALT_P;
}

function riPill(t){
  if (t.ri_status === "none") return "";
  return `<span class="ri-pill req">${esc(t.ri_short || (t.ri_status === "optional" ? "RI 우대" : "RI 필수"))}</span>`;
}
// 해외 이민 6개국: 본문은 index.html의 #altAbroadSrc, 카드는 거기서 읽어 만든다
function abroadCards(){
  return [...document.querySelectorAll("#altAbroadSrc .guide-card[data-country]")].map(el => ({
    id: el.dataset.country, el, logo: el.dataset.logo, fresh: el.dataset.fresh === "1",
    name: el.querySelector("h3").textContent.trim(),
    tag: (el.querySelector("p b") || {}).textContent || "",
    elig: el.dataset.elig || "",
    cut: el.dataset.cut || "",
  }));
}
function openAbroadDetail(id){
  const c = abroadCards().find(x => x.id === id);
  if (!c) return;
  SHEET_HOSP = "";
  $("sheetTitle").textContent = c.name;
  setSheetLogo(c.logo);
  $("sheetSub").innerHTML = `<span class="icat-tag">해외 이민</span><span class="fresh-pill ${c.fresh ? "" : "exp"}">${c.fresh ? "신졸 면허 도전 가능" : "경력·현지요건 필요"}</span>`;
  const box = document.createElement("div");
  box.className = "guide-card in-sheet";
  const ctx = getAltUserCtx();
  const abEv = evaluateAbroadTrack(c, ctx);
  const abPillCls = altStatusClass(abEv.status);
  const abDiagHtml = `<div class="alt-diag-box">
    <div class="alt-diag-head">
      <h5>내 스펙 대조 진단</h5>
      <span class="alt-fit-pill${abPillCls}">${esc(abEv.label)}</span>
    </div>
    <ul class="alt-diag-list">${abEv.items.map(it => {
      const cls = it.ok ? "ok" : it.kind === "req" ? "req-no" : "cut-no";
      const ic = it.ok ? "✓" : it.kind === "req" ? "✗" : "△";
      const tag = it.ok ? "" : it.kind === "req" ? `<span class="alt-diag-tag req">필수</span>` : `<span class="alt-diag-tag cut">권장·필요</span>`;
      const cur = it.curNote ? ` <span style="color:var(--faint);font-size:11.5px">(${esc(it.curNote)})</span>` : "";
      return `<li class="alt-diag-item ${cls}"><span class="alt-diag-ic">${ic}</span><span>${esc(it.label)}${cur}${tag}</span></li>`;
    }).join("")}</ul>
  </div>`;
  const heroReq = (c.elig || c.cut) ? `<div class="alt-hero-req">
    ${c.elig ? `<div class="alt-hero-req-sec"><h5>응시자격 · 핵심 요건</h5><p>${esc(c.elig)}</p></div>` : ""}
    ${c.cut ? `<div class="alt-hero-req-sec cut"><h5>영어 · 시험 · 경력 컷</h5><p>${esc(c.cut)}</p></div>` : ""}
  </div>` : "";
  box.innerHTML = abDiagHtml + heroReq + c.el.innerHTML;
  box.querySelector(".guide-head").remove();
  renderAbroadPrivate(box);
  $("sheetBody").replaceChildren(box);
  $("sheetBody").scrollTop = 0;
  $("sheetFootNote").textContent = "2026-12-26 확인 · 신청 전 공식 사이트에서 다시 확인";
  $("sheetFootActs").innerHTML = "";
  showSheetModal();
}

// 톡방 참고 후기는 맥에만 있는 파일(data/alt_private.json)에서 온다. 공개 웹에는 싣지 않는다
function altNotes(t){ const a = APP.alt_private?.[t.id]; return Array.isArray(a) ? a : []; }
const SPEAK_RANK = { "": 0, IM1: 1, IM2: 2, IM3: 3, IH: 4, AL: 5 };
const GRAD_RANK  = { "": 0, master: 1, phd: 2 };
const RI_RANK    = { "": 0, ri: 1, sri: 2 };
const NDT_RANK   = { "": 0, ind: 1, eng: 2 };
const US_RANK    = { "": 0, ksum: 1, ardms1: 2, ardms2: 3 };
const UW_RANK    = { "": 0, cklu: 1, adj1: 2, adj2: 3 };
const DATA_LABEL = { sajo: "사조사 2급", adsp: "ADsP", sqld: "SQLD", bigdata: "빅데이터분석기사", eip: "정처기·네트워크" };
const US_LABEL   = { ksum: "KSUM·KUST", ardms1: "ARDMS 1과목", ardms2: "ARDMS 2과목+" };
const UW_LABEL   = { cklu: "CKLU", adj1: "손해사정 1차", adj2: "손해사정 최종" };
const NDT_LABEL  = { ind: "비파괴 산업기사", eng: "비파괴 기사" };
const FLAG_LABEL = { drive: "운전면허", nuc: "원자력기사", rpe: "방사선관리기술사", bme: "의공기사", cro: "KoNECT", kor: "한국어·글쓰기" };

function normalizeAltCerts(prof){
  const c = (prof && prof.certs) || {};
  const riLevel = c.ri_level || (c.sri ? "sri" : (prof?.has_ri || c.ri) ? "ri" : "");
  const hist = Number(c.hist || (c.hist3 || c.hist === true ? 3 : 0)) || 0;
  const com  = Number(c.com  || (c.com1  || c.com === true  ? 1 : 0)) || 0;
  const speak = typeof c.speak === "string" ? c.speak : (c.speak ? "IH" : "");
  const gtelp = Number(c.gtelp === true ? 32 : (c.gtelp || 0)) || 0;
  const ielts = typeof c.ielts === "string" ? c.ielts : "";
  const grad = typeof c.grad === "string" ? c.grad : (c.grad ? "master" : "");
  const ncs  = Number(c.ncs || (c.ncs_edu ? 5 : 0)) || 0;
  const data = typeof c.data === "string" ? c.data : (c.data ? "sajo" : "");
  const ndt  = typeof c.ndt === "string" ? c.ndt : (c.ndt ? "ind" : "");
  const ra   = Number(c.ra === true ? 2 : (c.ra || 0)) || 0;
  const us   = typeof c.us === "string" ? c.us : (c.us ? "ksum" : "");
  const uw   = typeof c.uw === "string" ? c.uw : (c.uw ? "cklu" : "");
  return {
    ri_level: riLevel, hist, com, speak, gtelp, ielts, grad, ncs, data, ndt, ra, us, uw,
    drive: !!c.drive, nuc: !!c.nuc, rpe: !!c.rpe, bme: !!c.bme, cro: !!c.cro, kor: !!c.kor,
  };
}

function summarizeHeldCerts(nc){
  const out = [];
  if (nc.ri_level === "sri") out.push("SRI 감독자");
  else if (nc.ri_level === "ri") out.push("RI 일반면허");
  if (nc.hist) out.push(`한능검 ${nc.hist}급`);
  if (nc.com) out.push(`컴활 ${nc.com}급`);
  if (nc.speak) out.push(`오픽·토스 ${nc.speak}`);
  if (nc.gtelp) out.push(`지텔프 ${nc.gtelp}+`);
  if (nc.ielts) out.push(nc.ielts === "70" ? "IELTS 7.0+·PTE 63+" : "IELTS 6.5·PTE 58+");
  if (nc.grad) out.push(nc.grad === "phd" ? "박사" : "석사");
  if (nc.ncs) out.push(nc.ncs >= 5 ? "NCS교육 5+" : "NCS교육 1~4");
  if (nc.data) out.push(DATA_LABEL[nc.data] || nc.data);
  if (nc.ndt) out.push(NDT_LABEL[nc.ndt] || nc.ndt);
  if (nc.ra) out.push(`RA ${nc.ra}급`);
  if (nc.us) out.push(US_LABEL[nc.us] || nc.us);
  if (nc.uw) out.push(UW_LABEL[nc.uw] || nc.uw);
  ["drive","nuc","rpe","bme","cro","kor"].forEach(k => { if (nc[k]) out.push(FLAG_LABEL[k]); });
  return out;
}

function getAltUserCtx(){
  const configured = (typeof hasSimProfile === "function") ? hasSimProfile() : false;
  const prof = (typeof loadSimProfile === "function") ? loadSimProfile() : { ...SIM_DEFAULTS };
  const certs = normalizeAltCerts(prof);
  const expMonths = prof.exp_tier === "무경력" ? 0 : Math.max(0, Number(prof.exp_months || 0));
  const ti = (typeof toeicExpiryInfo === "function") ? toeicExpiryInfo(prof.toeic_date) : null;
  const toeicExpired = !!(ti && ti.expired);
  const rawToeic = Number(prof.toeic || 0);
  return {
    configured, prof, certs, expMonths,
    isFresh: expMonths < 6,
    toeic: toeicExpired ? 0 : rawToeic,
    rawToeic, toeicExpired,
    licenseDate: String(prof.license_date || "").trim(),
    gpa: Number(prof.gpa || 0),
    age: Number(prof.age || 0) || 0,
    is3Yr: String(prof.degree || "").startsWith("3년"),
  };
}

function evalSingleCond(cond, ctx){
  const c = ctx.certs;
  if (!cond || cond.always) return { ok: true, missType: "", shortMiss: "", curNote: "" };
  if (cond.max_age > 0){
    if (!ctx.age) return { ok: true, missType: "", shortMiss: "", curNote: "만 나이 미입력" };
    const ok = ctx.age <= cond.max_age;
    return {
      ok, missType: "miss", shortMiss: `만 ${cond.max_age}세 이하`,
      curNote: !ok ? `현재 만 ${ctx.age}세 · 상한 초과` : (ctx.age >= 28 ? `현재 만 ${ctx.age}세 · 제대군인 연장 확인` : `현재 만 ${ctx.age}세`)
    };
  }
  if (cond.exp > 0){
    const gradOk = cond.or_grad && GRAD_RANK[c.grad] >= GRAD_RANK[cond.or_grad];
    const ok = ctx.expMonths >= cond.exp || !!gradOk;
    const yrs = cond.exp >= 96 ? "8년+" : cond.exp >= 24 ? "2년+" : "1년+";
    return { ok, missType: "miss", shortMiss: `경력 ${yrs}`, curNote: !ok && ctx.expMonths > 0 ? `현재 ${ctx.expMonths}개월` : "" };
  }
  if (cond.deg === "4년제"){
    const ok = !ctx.is3Yr;
    return { ok, missType: "miss", shortMiss: "4년제 학사", curNote: !ok ? `현재 ${ctx.prof.degree}` : "" };
  }
  if (cond.toeic > 0){
    const speakOk = cond.or_speak && SPEAK_RANK[c.speak] >= SPEAK_RANK[cond.or_speak];
    const gtelpOk = cond.or_gtelp && c.gtelp >= cond.or_gtelp;
    const ok = ctx.toeic >= cond.toeic || !!speakOk || !!gtelpOk;
    const altLbl = cond.or_gtelp ? `/지텔프${cond.or_gtelp}+` : cond.or_speak ? `/${cond.or_speak}+` : "";
    const curParts = [];
    if (ctx.toeicExpired && ctx.rawToeic) curParts.push(`토익 ${ctx.rawToeic} 만료됨`);
    else if (ctx.toeic) curParts.push(`토익 ${ctx.toeic}`);
    if (c.speak) curParts.push(c.speak);
    if (c.gtelp) curParts.push(`지텔프 ${c.gtelp}+`);
    return { ok, missType: "miss", shortMiss: `토익 ${cond.toeic}+${altLbl}`, curNote: !ok && curParts.length ? `현재 ${curParts.join("·")}` : "" };
  }
  if (cond.gpa > 0){
    const ok = ctx.gpa >= cond.gpa;
    return { ok, missType: "miss", shortMiss: `학점 ${cond.gpa}+`, curNote: !ok && ctx.gpa ? `현재 ${ctx.gpa.toFixed(2)}` : "" };
  }
  if (cond.hist > 0){
    const ok = c.hist > 0 && c.hist <= cond.hist;
    return { ok, missType: "extra", shortMiss: `한능검 ${cond.hist}급+`, curNote: !ok && c.hist ? `현재 ${c.hist}급` : "" };
  }
  if (cond.com > 0){
    const ok = c.com > 0 && c.com <= cond.com;
    return { ok, missType: "extra", shortMiss: `컴활 ${cond.com}급${cond.com===2?"+":""}`, curNote: !ok && c.com ? `현재 ${c.com}급` : "" };
  }
  if (cond.speak){
    const ok = SPEAK_RANK[c.speak] >= SPEAK_RANK[cond.speak];
    return { ok, missType: "extra", shortMiss: `오픽 ${cond.speak}+`, curNote: !ok && c.speak ? `현재 ${c.speak}` : "" };
  }
  if (cond.grad){
    const ok = GRAD_RANK[c.grad] >= GRAD_RANK[cond.grad];
    return { ok, missType: "extra", shortMiss: cond.grad === "phd" ? "박사" : "석·박사", curNote: "" };
  }
  if (cond.ri){
    const flagOk = (cond.or_flags || []).some(k => !!c[k]);
    const ok = RI_RANK[c.ri_level] >= RI_RANK[cond.ri] || flagOk;
    const reqLbl = cond.ri === "sri" ? "SRI 면허" : ((cond.or_flags || []).includes("nuc") ? "RI·원자력기사" : "RI 면허");
    return { ok, missType: "extra", shortMiss: reqLbl, curNote: !ok && c.ri_level ? `현재 ${c.ri_level.toUpperCase()}` : "" };
  }
  if (cond.ncs > 0){
    const ok = c.ncs >= cond.ncs;
    return { ok, missType: "extra", shortMiss: `NCS교육 ${cond.ncs}+`, curNote: !ok && c.ncs ? `현재 1~4개` : "" };
  }
  if (cond.data && cond.data.length){
    const ok = !!c.data && cond.data.includes(c.data);
    return { ok, missType: "extra", shortMiss: cond.data.includes("sajo") ? "사조사·ADsP·SQLD" : "IT·데이터 자격", curNote: !ok && c.data ? `현재 ${DATA_LABEL[c.data]}` : "" };
  }
  if (cond.ndt){
    const ok = NDT_RANK[c.ndt] >= NDT_RANK[cond.ndt];
    return { ok, missType: "extra", shortMiss: cond.ndt === "eng" ? "비파괴 기사" : "비파괴 산업기사+", curNote: !ok && c.ndt ? `현재 ${NDT_LABEL[c.ndt]}` : "" };
  }
  if (cond.ra > 0){
    const ok = c.ra > 0 && c.ra <= cond.ra;
    return { ok, missType: "extra", shortMiss: `RA ${cond.ra}급+`, curNote: !ok && c.ra ? `현재 RA ${c.ra}급` : "" };
  }
  if (cond.us){
    const ok = US_RANK[c.us] >= US_RANK[cond.us];
    return { ok, missType: "extra", shortMiss: cond.us === "ardms2" ? "ARDMS 2과목+" : "초음파 자격", curNote: !ok && c.us ? `현재 ${US_LABEL[c.us]}` : "" };
  }
  if (cond.uw){
    const ok = UW_RANK[c.uw] >= UW_RANK[cond.uw];
    return { ok, missType: "extra", shortMiss: "손해사정·CKLU", curNote: "" };
  }
  if (cond.flag){
    const ok = !!c[cond.flag];
    return { ok, missType: "extra", shortMiss: FLAG_LABEL[cond.flag] || cond.flag, curNote: "" };
  }
  return { ok: true, missType: "", shortMiss: "", curNote: "" };
}

// 4단계 정직 판정: stable(서류 안정) / apply(지원 가능·필기·경계) / boost(보강 필요) / inelig(응시 불가)
const ALT_EXAM_GATE_IDS = new Set([
  "customs_xray", "military_civil_rad", "local_medtech_9", "military_medic_nco", "health_env_inst"
]);
const ALT_LIC_STRICT_IDS = new Set(["nhis_health", "public_health_contract", "comwel"]);
function altStatusClass(st){
  return st === "stable" ? "" : st === "apply" ? " apply" : st === "boost" ? " boost" : " inelig";
}
function altStatusRank(st){
  return st === "stable" ? 0 : st === "apply" ? 1 : st === "boost" ? 2 : 3;
}

// 주요 정량 공공·타직종 점수 계산기 (10개 국내 트랙 + 해외 호주/캐나다)
function evalQuantScore(trackId, ctx, branchName=""){
  const c = ctx.certs;
  if (trackId === "nhis_health"){
    const pts = [];
    pts.push({ label: "방사선사 면허 (기본)", got: 15, max: 15, ok: true });
    const comP = c.com === 1 ? 10 : c.com === 2 ? 5 : 0;
    pts.push({ label: "컴활 1급(10) / 2급(5)", got: comP, max: 10, ok: comP >= 10, miss: comP < 10 ? "컴활 1급" : "" });
    const histP = (c.hist > 0 && c.hist <= 3) ? 5 : 0;
    pts.push({ label: "한능검 3급 이상(5)", got: histP, max: 5, ok: histP >= 5, miss: histP < 5 ? "한능검 3급+" : "" });
    const engP = (ctx.toeic >= 800 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM3) ? 10 : (ctx.toeic >= 700 ? 5 : 0);
    pts.push({ label: "토익 800+ 또는 오픽 IM3+(10)", got: engP, max: 10, ok: engP >= 10, miss: engP < 10 ? (ctx.toeicExpired ? "토익 갱신" : "토익 800+") : "" });
    const dataP = ["sajo","adsp","sqld","bigdata"].includes(c.data) ? 10 : 0;
    pts.push({ label: "사조사2·ADsP·SQLD(10)", got: dataP, max: 10, ok: dataP >= 10, miss: dataP < 10 ? "데이터 자격" : "" });
    const ncsP = c.ncs >= 5 ? 15 : c.ncs >= 1 ? 8 : 0;
    pts.push({ label: "NCS 직업교육 5개+(15)", got: ncsP, max: 15, ok: ncsP >= 15, miss: ncsP < 15 ? "NCS교육 5+" : "" });
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 65, safe: 60, border: 48, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "2026 공고 기준 63점+ 안정권 (면허번호 발급 완료 필수)" };
  }
  if (trackId === "comwel"){
    const gpaP = ctx.gpa >= 4.0 ? 28 : ctx.gpa >= 3.5 ? 24 : ctx.gpa >= 3.0 ? 20 : ctx.gpa > 0 ? 15 : 0;
    const expP = ctx.expMonths >= 24 ? 30 : ctx.expMonths >= 12 ? 22 : ctx.expMonths >= 6 ? 15 : 10;
    const comP = (c.com === 1 || c.data === "eip") ? 20 : c.com === 2 ? 14 : 0;
    const proP = (c.ri_level || c.us || (ctx.toeic >= 750 && c.hist > 0 && c.hist <= 3)) ? 18 : (ctx.toeic >= 700 || c.hist > 0 ? 10 : 0);
    const pts = [
      { label: "학교성적(30)", got: gpaP, max: 30, ok: gpaP >= 24, miss: gpaP < 24 ? "학점 3.5+" : "" },
      { label: "직무경력(30)", got: expP, max: 30, ok: expP >= 22, miss: expP < 22 ? "경력 1년+" : "" },
      { label: "전산자격 컴활1·정처기(20)", got: comP, max: 20, ok: comP >= 20, miss: comP < 20 ? "컴활 1급" : "" },
      { label: "전문자격·어학/한국사(20)", got: proP, max: 20, ok: proP >= 18, miss: proP < 18 ? "RI·전문자격" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 72, border: 56, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "소속병원 의료직 정량 100점 체계 (학점30·경력30·전산20·전문20)" };
  }
  if (trackId === "hira_review" && /행정/.test(branchName)){
    const engP = (ctx.toeic >= 800 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM3) ? 15 : ctx.toeic >= 700 ? 8 : 0;
    const comP = c.com === 1 ? 10 : c.com === 2 ? 5 : 0;
    const histP = (c.hist > 0 && c.hist <= 3) ? 5 : 0;
    const dataP = ["sajo","adsp","sqld","bigdata","eip"].includes(c.data) ? 10 : 0;
    const ncsP = c.ncs >= 5 ? 15 : c.ncs >= 1 ? 8 : 0;
    const pts = [
      { label: "토익 800+ / 오픽 IM3+(15)", got: engP, max: 15, ok: engP >= 15, miss: engP < 15 ? "토익 800+" : "" },
      { label: "컴활 1급(10)", got: comP, max: 10, ok: comP >= 10, miss: comP < 10 ? "컴활 1급" : "" },
      { label: "한능검 3급+(5)", got: histP, max: 5, ok: histP >= 5, miss: histP < 5 ? "한능검 3급+" : "" },
      { label: "데이터·IT 자격(10)", got: dataP, max: 10, ok: dataP >= 10, miss: dataP < 10 ? "데이터·IT 자격" : "" },
      { label: "NCS 교육 5+(15)", got: ncsP, max: 15, ok: ncsP >= 15, miss: ncsP < 15 ? "NCS교육 5+" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 55, safe: 45, border: 30, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "심평원 행정직 서류 정량 가점 환산" };
  }
  if (trackId === "nuclear_big4" || trackId === "nuclear_safety_orgs"){
    const engP = (ctx.toeic >= 850 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IH) ? 35 : (ctx.toeic >= 750 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM3) ? 28 : ctx.toeic >= 700 ? 20 : 0;
    const riP = c.ri_level === "sri" ? 45 : (c.ri_level === "ri" || c.nuc) ? 40 : 10;
    const extraP = (c.hist > 0 && c.hist <= 2 ? 10 : c.hist === 3 ? 6 : 0) + (c.com === 1 || c.data === "eip" ? 10 : c.com === 2 ? 5 : 0);
    const pts = [
      { label: "공인어학 토익 800~850+(35)", got: engP, max: 35, ok: engP >= 28, miss: engP < 28 ? "토익 800+" : "" },
      { label: "RI 일반면허 · 원자력기사(45)", got: riP, max: 45, ok: riP >= 40, miss: riP < 40 ? "RI·원자력기사" : "" },
      { label: "한능검 · 컴활/정처기 우대(20)", got: extraP, max: 20, ok: extraP >= 15, miss: extraP < 15 ? (c.com !== 1 ? "컴활 1급" : "한능검 2급+") : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 78, border: 58, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "원자력 공기업·안전기관 서류 정량 지표 (어학35·RI/원자력45·우대20)" };
  }
  if (trackId === "checkup_assoc"){
    const expP = ctx.expMonths >= 24 ? 30 : ctx.expMonths >= 12 ? 22 : ctx.expMonths >= 6 ? 15 : 10;
    const usP = c.us ? 25 : 8;
    const comP = c.com === 1 ? 15 : c.com === 2 ? 10 : 0;
    const engP = (ctx.toeic >= 750 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM2) ? 15 : ctx.toeic >= 650 ? 10 : 5;
    const histP = (c.hist > 0 && c.hist <= 3) ? 15 : 8;
    const pts = [
      { label: "방사선사 면허 · 검진/임상경력(30)", got: expP, max: 30, ok: expP >= 22, miss: expP < 22 ? "경력 1년+" : "" },
      { label: "초음파 자격·숙련도(25)", got: usP, max: 25, ok: usP >= 20, miss: usP < 20 ? "초음파 자격" : "" },
      { label: "컴활 1·2급 전산가점(15)", got: comP, max: 15, ok: comP >= 10, miss: comP < 10 ? "컴활 1·2급" : "" },
      { label: "어학·한국사 기본 우대(30)", got: engP + histP, max: 30, ok: (engP + histP) >= 24, miss: (engP + histP) < 24 ? "토익·한능검" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 72, border: 52, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "건협(메디체크)·KMI 지부 채용 서류 경쟁력 환산" };
  }
  if (trackId === "kiha_kosha"){
    const licP = 30;
    const proP = (c.ri_level || c.nuc) ? 30 : c.com === 1 ? 20 : c.com === 2 ? 12 : 5;
    const engP = (ctx.toeic >= 800 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM3) ? 20 : ctx.toeic >= 700 ? 14 : 6;
    const expP = ctx.expMonths >= 12 ? 20 : (c.hist > 0 && c.hist <= 3 ? 14 : 8);
    const pts = [
      { label: "방사선사 면허(30)", got: licP, max: 30, ok: true },
      { label: "RI·안전·전산 자격(30)", got: proP, max: 30, ok: proP >= 20, miss: proP < 20 ? "컴활1·RI" : "" },
      { label: "토익 800+ / 오픽(20)", got: engP, max: 20, ok: engP >= 14, miss: engP < 14 ? "토익 750+" : "" },
      { label: "임상·검진 경력 / 한국사(20)", got: expP, max: 20, ok: expP >= 14, miss: expP < 14 ? "한능검·경력" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 72, border: 54, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "대한산업보건협회·안전보건공단 서류 정량 환산" };
  }
  if (trackId === "customs_xray"){
    const degP = 50;
    const licP = (c.ri_level || c.ndt) ? 30 : 22;
    const extraP = (c.com === 1 ? 10 : c.com === 2 ? 6 : 0) + (ctx.toeic >= 750 ? 10 : ctx.toeic >= 650 ? 6 : 0);
    const pts = [
      { label: "방사선학과 전공/면허 응시적격(50)", got: degP, max: 50, ok: true },
      { label: "면허·RI·비파괴 관련 자격(30)", got: licP, max: 30, ok: licP >= 22 },
      { label: "전산·어학 참고 우대(20)", got: extraP, max: 20, ok: extraP >= 12, miss: extraP < 12 ? "컴활·어학" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 72, border: 50, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "관세청 전문경력관 다군: 서류 적부 100% 통과, 필기(영어·사회·관세법) 승부" };
  }
  if (trackId === "military_civil_rad"){
    const licP = 40;
    const histP = (c.hist > 0 && c.hist <= 4) ? 30 : 0;
    const engP = (ctx.toeic >= 470 || c.gtelp >= 32 || SPEAK_RANK[c.speak] >= SPEAK_RANK.IM1) ? 30 : 0;
    const pts = [
      { label: "방사선사 면허 필수(40)", got: licP, max: 40, ok: true },
      { label: "한국사능력검정 4급 이상(30)", got: histP, max: 30, ok: histP >= 30, miss: histP < 30 ? "한능검 4급+" : "" },
      { label: "영어 대체 토익 470+ / 지텔프 32+(30)", got: engP, max: 30, ok: engP >= 30, miss: engP < 30 ? "토익 470+·지텔프" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 100, border: 70, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "군무원 9급 필기 응시요건 충족도 (100점 시 바로 응시·전공 2과목 승부)" };
  }
  if (trackId === "local_medtech_9"){
    const licP = 50;
    const histP = (c.hist > 0 && c.hist <= 3) ? 25 : 0;
    const comP = (c.com === 1 || c.data === "eip") ? 25 : c.com === 2 ? 15 : 0;
    const pts = [
      { label: "방사선사 면허 필수(50)", got: licP, max: 50, ok: true },
      { label: "2027 한능검 3급+ 대체 준비(25)", got: histP, max: 25, ok: histP >= 25, miss: histP < 25 ? "한능검 3급+" : "" },
      { label: "전산 자격 참고(컴활1·정처기)(25)", got: comP, max: 25, ok: comP >= 15, miss: comP < 15 ? "컴활 1급" : "" },
    ];
    const score = pts.reduce((s, p) => s + p.got, 0);
    return { score, max: 100, safe: 75, border: 50, missing: pts.filter(p => p.miss).map(p => p.miss), pts, note: "2027년 지방직 9급 한능검 3급+ 대체 대비 준비도 (최종은 필기 3과목 승부)" };
  }
  return null;
}

// 자격증·스펙 취득 ROI 계산 ("무엇을 따면 지원 가능·안정 트랙이 가장 많이 늘어나는가?")
function computeAltCertRoi(tracks, userCtx){
  const baseSt = new Map(tracks.map(t => [t.id, evaluateAltTrack(t, userCtx)]));
  const rankOf = s => s === "stable" ? 3 : s === "apply" ? 2 : s === "boost" ? 1 : 0;
  const c = userCtx.certs;
  const scenarios = [];
  if (c.com !== 1) scenarios.push({ label: "컴활 1급", mutate: x => ({ ...x, certs: { ...x.certs, com: 1 } }) });
  if (!(c.hist > 0 && c.hist <= 1)) scenarios.push({ label: c.hist > 0 ? "한능검 1급" : "한능검 1~3급", mutate: x => ({ ...x, certs: { ...x.certs, hist: 1 } }) });
  if (userCtx.toeic < 850) scenarios.push({ label: userCtx.toeic >= 800 ? "토익 850+" : "토익 800+", mutate: x => ({ ...x, toeic: Math.max(x.toeic + 50, x.toeic < 800 ? 800 : 850), toeicExpired: false }) });
  if (!c.ri_level) scenarios.push({ label: "RI 일반면허", mutate: x => ({ ...x, certs: { ...x.certs, ri_level: "ri" } }) });
  if (!["sajo","adsp","sqld","bigdata"].includes(c.data)) scenarios.push({ label: "사조사2·ADsP", mutate: x => ({ ...x, certs: { ...x.certs, data: "sajo" } }) });
  if (c.ncs < 5) scenarios.push({ label: "NCS 교육 5+", mutate: x => ({ ...x, certs: { ...x.certs, ncs: 5 } }) });
  if (!c.us) scenarios.push({ label: "초음파 자격", mutate: x => ({ ...x, certs: { ...x.certs, us: "krs" } }) });

  return scenarios.map(sc => {
    const nextCtx = sc.mutate(userCtx);
    let upgraded = 0, opened = 0, ptsGain = 0;
    tracks.forEach(t => {
      const b = baseSt.get(t.id);
      const n = evaluateAltTrack(t, nextCtx);
      const br = rankOf(b.status), nr = rankOf(n.status);
      if (nr > br){
        upgraded++;
        if (br < 2 && nr >= 2) opened++;
      }
      if (b.quant && n.quant && n.quant.score > b.quant.score){
        ptsGain += (n.quant.score - b.quant.score);
      }
    });
    return { label: sc.label, upgraded, opened, ptsGain, impact: opened * 12 + upgraded * 8 + ptsGain * 0.4 };
  }).filter(x => x.upgraded > 0 || x.ptsGain >= 10)
    .sort((a, b) => b.impact - a.impact)
    .slice(0, 3);
}

// 2027 공채 일정 .ics 캘린더 파일 다운로드
function downloadAltTimetableIcs(item){
  if (!item) return;
  const ms = (item.months || []).filter(m => m >= 1 && m <= 12);
  const nowM = new Date(Date.now() + 9 * 3600000).getUTCMonth() + 1;
  const nextM = ms.length ? ms.reduce((best, m) => ((m - nowM + 12) % 12) < ((best - nowM + 12) % 12) ? m : best, ms[0]) : nowM;
  const yr = nextM < nowM ? 2027 : (new Date(Date.now() + 9 * 3600000).getUTCFullYear() === 2026 && nextM <= 11 ? 2027 : 2027);
  const ymd = `${yr}${String(nextM).padStart(2, "0")}01`;
  const ymdEnd = `${yr}${String(nextM).padStart(2, "0")}02`;
  const escIcs = s => String(s || "").replace(/\\/g, "\\\\").replace(/;/g, "\\;").replace(/,/g, "\\,").replace(/\n/g, "\\n");
  const nowUtc = new Date().toISOString().replace(/[-:]/g, "").replace(/\.\d+Z$/, "Z");
  const ics = [
    "BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//RadJobTracker//Alt2027//KR",
    "BEGIN:VEVENT",
    `UID:alt-${(item.track_id || "track").replace(/[^a-z0-9_-]/gi, "")}-${ymd}@radtracker.local`,
    `DTSTAMP:${nowUtc}`,
    `DTSTART;VALUE=DATE:${ymd}`,
    `DTEND;VALUE=DATE:${ymdEnd}`,
    `SUMMARY:${escIcs("[공채 확인] " + item.name)}`,
    `DESCRIPTION:${escIcs((item.schedule || "") + (item.note ? "\n" + item.note : ""))}`,
    "BEGIN:VALARM", "TRIGGER:-P7D", "ACTION:DISPLAY", `DESCRIPTION:${escIcs(item.name + " 공채 일정 확인")}`, "END:VALARM",
    "END:VEVENT", "END:VCALENDAR",
  ].join("\r\n") + "\r\n";
  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${(item.name || "공채일정").replace(/[^\w가-힣-]+/g, "_").slice(0, 32)}_${yr}${String(nextM).padStart(2, "0")}.ics`;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  toast(`'${item.name}' 캘린더(.ics) 저장됨`, "ok");
}

function evalCheckList(checks, exam, ctx, trackId="", branchName=""){
  const items = (checks || []).map(ch => {
    const r = evalSingleCond(ch.cond, ctx);
    return { ...ch, ok: r.ok, missType: r.missType, shortMiss: r.shortMiss, curNote: r.curNote };
  });
  const missReq = items.filter(x => x.kind === "req" && !x.ok);
  const missCut = items.filter(x => x.kind === "cut" && !x.ok);
  const quant = evalQuantScore(trackId, ctx, branchName);
  const isExamGate = ALT_EXAM_GATE_IDS.has(trackId) || (trackId === "nuclear_big4");
  const licWarn = ctx.configured && !ctx.licenseDate && ALT_LIC_STRICT_IDS.has(trackId);

  let status = "stable", label = "서류 안정";
  if (missReq.length){
    status = "inelig";
    label = `응시 불가 · ${missReq.slice(0, 2).map(x => x.shortMiss).join("·")}`;
  } else if (quant){
    const missShort = quant.missing.slice(0, 2).join("·");
    if (quant.score >= quant.safe){
      status = isExamGate ? "apply" : "stable";
      label = isExamGate
        ? `지원 가능 · ${quant.score}/${quant.max}점 (${exam || "필기 승부"})`
        : `서류 안정 · ${quant.score}/${quant.max}점${licWarn ? " (면허발급 필수)" : ""}`;
    } else if (quant.score >= quant.border){
      status = "apply";
      label = `지원 가능 · ${quant.score}/${quant.max}점${missShort ? ` (${missShort})` : ""}`;
    } else {
      status = "boost";
      label = `보강 필요 · ${quant.score}/${quant.max}점${missShort ? ` (${missShort})` : ""}`;
    }
  } else if (isExamGate){
    if (missCut.length >= 2){
      status = "boost";
      label = `보강 필요 · ${missCut.slice(0, 2).map(x => x.shortMiss).join("·")}`;
    } else {
      status = "apply";
      label = missCut.length === 1
        ? `지원 가능 · 필기 승부 (${missCut[0].shortMiss} 가점)`
        : `지원 가능 · ${exam ? exam.split("(")[0].trim() : "필기 승부"}`;
    }
  } else if (missCut.length === 0){
    const onlyAlways = items.length > 0 && items.every(x => x.cond && x.cond.always);
    if (onlyAlways){
      status = "apply";
      label = exam ? `지원 가능 · ${exam}` : `지원 가능 · 면접·경쟁${licWarn ? " (면허발급 필수)" : ""}`;
    } else {
      status = "stable";
      label = exam ? `서류 안정 · ${exam}` : `서류 안정${licWarn ? " (면허발급 필수)" : ""}`;
    }
  } else if (missCut.length === 1){
    status = "apply";
    label = `지원 가능 · ${missCut[0].shortMiss} 보완`;
  } else {
    status = "boost";
    label = `보강 필요 · ${missCut.slice(0, 2).map(x => x.shortMiss).join("·")}`;
  }
  return { status, label, exam: exam || "", items, missReq, missCut, quant, licWarn };
}

function evaluateAltTrack(t, ctx){
  ctx = ctx || getAltUserCtx();
  const sp = t.eval_spec || {};
  if (sp.branches && sp.branches.length){
    const brs = sp.branches.map(b => ({ name: b.name, ...evalCheckList(b.checks, b.exam || sp.exam, ctx, t.id, b.name) }));
    const sorted = [...brs].sort((a, b) => altStatusRank(a.status) - altStatusRank(b.status) || a.missReq.length - b.missReq.length || a.missCut.length - b.missCut.length);
    const best = sorted[0];
    const primary = brs[0];
    const allStable = brs.every(b => b.status === "stable");
    let status = best.status, label = "";
    if (allStable){
      status = "stable";
      label = best.exam ? `전 트랙 서류 안정 · ${best.exam}` : "전 트랙 서류 안정";
    } else if (primary.status === "inelig" && (best.status === "stable" || best.status === "apply")){
      // 본 트랙(예: 정규교직원·심사직)이 미충족인데 하위 트랙(조교·행정직)만 되면 '서류 안정'으로 부풀리지 않는다
      status = "apply";
      label = `${best.name} 가능 · ${primary.name} 미충족`;
    } else if (best.status === "stable"){
      status = "stable";
      label = `${best.name} 안정`;
    } else if (best.status === "apply"){
      status = "apply";
      label = best.quant
        ? `${best.name} 가능 · ${best.quant.score}/${best.quant.max}점`
        : `${best.name} 지원 가능`;
    } else if (best.status === "boost"){
      status = "boost";
      label = `${best.name} 보강 필요`;
    } else {
      status = "inelig";
      label = `${best.name}: ${best.label}`;
    }
    return { status, label, branches: brs, items: null, quant: best.quant || null };
  }
  return { ...evalCheckList(sp.checks || [], sp.exam, ctx, t.id, ""), branches: null };
}

// 해외 이민 6개국 정직 판정
function evaluateAbroadTrack(c, ctx){
  ctx = ctx || getAltUserCtx();
  const id = c.id, ielts = ctx.certs.ielts || "", exp = ctx.expMonths;
  const has70 = ielts === "70", has65 = ielts === "65" || ielts === "70";
  const curIelts = has70 ? "IELTS 7.0+·PTE 63+" : has65 ? "IELTS 6.5·PTE 58+" : "미보유";
  const curExp = exp ? `현재 ${exp}개월` : "무경력";
  if (id === "us"){
    return {
      status: "inelig", label: "응시 불가 · 미국 인정 학과 필수",
      items: [
        { kind: "req", ok: false, label: "ARRT 인정 미국 현지 방사선 학과 졸업 필수 (한국 학위 단독 불가)", curNote: "현지 학과 재입학 필요" },
        { kind: "cut", ok: has70, label: "현지 취업비자·영어(IELTS/TOEFL)", curNote: curIelts },
      ],
    };
  }
  if (id === "sg"){
    return {
      status: "boost", label: "보강 필요 · 현지 오퍼 선행",
      items: [
        { kind: "req", ok: false, label: "싱가포르 현지 병원 채용 제안서(Job Offer) + 지도감독자 확약 선확보", curNote: "한국 대학 미인정" },
        { kind: "cut", ok: exp >= 12, label: "임상 경력 1년+ (현지 채용 경쟁력)", curNote: curExp },
        { kind: "cut", ok: has65, label: "영어 커뮤니케이션 (IELTS 6.5+)", curNote: curIelts },
      ],
    };
  }
  if (id === "me"){
    const uaeOk = exp >= 24, saudiOk = exp >= 12;
    const status = uaeOk ? "apply" : saudiOk ? "apply" : "inelig";
    const label = uaeOk ? "지원 가능 · DataFlow·Prometric" : saudiOk ? "사우디 가능 · UAE 경력 2년 필요" : "응시 불가 · 임상 경력 1~2년 필수";
    return {
      status, label,
      items: [
        { kind: "req", ok: saudiOk, label: "졸업 후 임상 경력 (사우디 1년+ / UAE 2년+)", curNote: curExp },
        { kind: "cut", ok: uaeOk, label: "UAE(두바이 DHA·아부다비 DOH) 기준 임상 경력 2년+", curNote: curExp },
        { kind: "cut", ok: has65 || SPEAK_RANK[ctx.certs.speak] >= SPEAK_RANK.IM3, label: "영어 면접·Prometric CBT 독해", curNote: curIelts },
      ],
    };
  }
  if (id === "au"){
    const status = has70 ? "apply" : "boost";
    const label = has70
      ? (exp >= 24 ? "지원 가능 · AHPRA·ASMIRT 시험" : "AHPRA 면허 도전 · 이민 경력 2년")
      : "보강 필요 · IELTS 7.0/PTE 63 필요";
    return {
      status, label,
      items: [
        { kind: "req", ok: true, label: "방사선학 학위 + 국내 방사선사 면허 (AHPRA 신졸 심사 가능)", curNote: ctx.prof.degree },
        { kind: "cut", ok: has70, label: "IELTS Academic 7.0 (쓰기 6.5) 또는 PTE 63+", curNote: curIelts },
        { kind: "cut", ok: exp >= 24, label: "ASMIRT 기술이민 권장 임상 경력 2년+", curNote: curExp },
      ],
    };
  }
  if (id === "ca"){
    const status = has65 ? "apply" : "boost";
    const label = has65
      ? (exp >= 12 ? "지원 가능 · WES·CAMRT 시험" : "CAMRT 면허 도전 · 영주권 경력 1년")
      : "보강 필요 · 영어·불어 성적 필요";
    return {
      status, label,
      items: [
        { kind: "req", ok: true, label: "방사선학 학위(WES 평가) + 과목별 영문 강의계획서", curNote: ctx.prof.degree },
        { kind: "cut", ok: has65, label: "영어(IELTS/CELPIP)·불어 공인성적", curNote: curIelts },
        { kind: "cut", ok: exp >= 12, label: "영주권(Express Entry) 경력 1년+", curNote: curExp },
      ],
    };
  }
  // uk
  const status = has70 ? "apply" : "boost";
  const label = has70
    ? (exp >= 12 ? "지원 가능 · HCPC 등록·NHS" : "HCPC 등록 도전 · NHS 경력 우대")
    : "보강 필요 · IELTS 7.0/OET 필요";
  return {
    status, label,
    items: [
      { kind: "req", ok: true, label: "방사선학 학위 + 국내 면허 (HCPC 국제 등록 심사)", curNote: ctx.prof.degree },
      { kind: "cut", ok: has70, label: "IELTS 7.0(각 6.5+) 또는 OET B+", curNote: curIelts },
      { kind: "cut", ok: exp >= 12, label: "임상 경력 1년+ (NHS 비자 스폰서 채용 유리)", curNote: curExp },
    ],
  };
}

function renderQuantHtml(q){
  if (!q) return "";
  const pct = Math.min(100, Math.round(q.score / q.max * 100));
  const cls = q.score >= q.safe ? " ok" : q.score < q.border ? " low" : "";
  const rows = q.pts.map(p => `<li class="alt-diag-item ${p.ok ? "ok" : "cut-no"}"><span class="alt-diag-ic">${p.ok ? "✓" : "△"}</span><span>${esc(p.label)} — <b>${p.got}/${p.max}점</b></span></li>`).join("");
  return `<div style="margin:8px 0 10px;padding:8px 10px;border-radius:8px;background:var(--surface-subtle);border:1px solid var(--line)">
    <div style="display:flex;justify-content:space-between;align-items:center;font-size:12px;font-weight:700;color:var(--ink)">
      <span>정량 환산 점수</span>
      <span>${q.score} / ${q.max}점 (안정 ${q.safe}+ · 경계 ${q.border}+)</span>
    </div>
    <div class="alt-qscore"><div class="alt-qscore-bar${cls}"><i style="width:${pct}%"></i></div></div>
    <div style="font-size:11px;color:var(--faint);margin-top:4px">${esc(q.note)}</div>
    <ul class="alt-diag-list" style="margin-top:6px">${rows}</ul>
  </div>`;
}

function renderAltDiagHtml(t){
  const ctx = getAltUserCtx();
  const ev = evaluateAltTrack(t, ctx);
  const pillCls = altStatusClass(ev.status);
  const renderItems = list => `<ul class="alt-diag-list">${list.map(it => {
    const cls = it.ok ? "ok" : it.kind === "req" ? "req-no" : "cut-no";
    const ic = it.ok ? "✓" : it.kind === "req" ? "✗" : "△";
    const tag = it.ok ? "" : it.kind === "req"
      ? `<span class="alt-diag-tag req">필수</span>`
      : `<span class="alt-diag-tag cut">안정권 가점</span>`;
    const cur = it.curNote ? ` <span style="color:var(--faint);font-size:11.5px">(${esc(it.curNote)})</span>` : "";
    return `<li class="alt-diag-item ${cls}"><span class="alt-diag-ic">${ic}</span><span>${esc(it.label)}${cur}${tag}</span></li>`;
  }).join("")}</ul>`;
  const body = ev.branches
    ? ev.branches.map(b => {
        const bCls = altStatusClass(b.status);
        return `<div class="alt-diag-branch">
          <div class="alt-diag-bname"><span>${esc(b.name)}</span><span class="alt-fit-pill${bCls}">${esc(b.label)}</span></div>
          ${b.quant ? renderQuantHtml(b.quant) : renderItems(b.items)}
        </div>`;
      }).join("")
    : (ev.quant ? renderQuantHtml(ev.quant) : renderItems(ev.items || []));
  const licNote = ev.licWarn ? `<div style="font-size:11.5px;color:var(--amber);margin-top:6px">※ 면허 발급일이 미입력 상태입니다. 접수 마감일 기준 면허번호 발급 완료가 필수인 공고입니다.</div>` : "";
  return `<div class="alt-diag-box">
    <div class="alt-diag-head">
      <h5>내 스펙 대조 진단</h5>
      <span class="alt-fit-pill${pillCls}">${esc(ev.label)}</span>
    </div>
    ${body}${licNote}
  </div>`;
}

function openAltDetail(trackId){
  const t = (ALT_DATA.tracks || []).find(x => x.id === trackId);
  if (!t) return;
  SHEET_HOSP = "";
  $("sheetTitle").textContent = t.name;
  setSheetLogos(t.logos, t.logo);
  $("sheetSub").innerHTML =
    riPill(t) +
    `<span class="fresh-pill ${t.fresh_ok ? "" : "exp"}">${esc(t.fresh_label)}</span>` +
    `<span class="icat-tag">${esc(t.category_label)}</span>`;

  const subjectsHtml = (t.exam_subjects || []).map(s =>
    `<div class="exam-box"><div class="exam-box-name">${esc(s.name)}</div><div class="exam-box-det">${esc(s.detail)}</div></div>`
  ).join("");

  $("sheetBody").innerHTML = `
    <p style="margin:0 0 12px;font-size:13.5px;color:var(--ink);font-weight:600;line-height:1.5">${esc(t.tagline)}</p>

    ${renderAltDiagHtml(t)}

    <div class="alt-hero-req">
      <div class="alt-hero-req-sec">
        <h5>응시자격 및 RI 요건</h5>
        <ul>${(t.eligibility || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      </div>
      <div class="alt-hero-req-sec cut">
        <h5>서류컷 · 합격선 · 경쟁률</h5>
        <p>${esc(t.cutoff_specs)}</p>
      </div>
    </div>

    <div class="exam-box" style="margin-bottom:14px">
      <div class="exam-box-det"><b>예상 연봉:</b> ${esc(t.salary)}</div>
      <div class="exam-box-det" style="margin-top:3px"><b>근무 형태:</b> ${esc(t.work_style)}</div>
      <div class="exam-box-det" style="margin-top:3px"><b>채용 시기:</b> ${esc(t.hiring_season)}</div>
    </div>

    <div class="alt-detail-sec">
      <h4>전형 절차 및 단계별 평가</h4>
      <ul>${(t.process || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    </div>

    <div class="alt-detail-sec" ${subjectsHtml || t.exam_notes ? "" : "hidden"}>
      <h4>필기 · 실기 과목 및 출제 범위</h4>
      ${subjectsHtml}
      ${t.exam_notes ? `<div class="exam-callout"><b>핵심 포인트 · 제외 범위:</b> ${esc(t.exam_notes)}</div>` : ""}
    </div>

    <div class="alt-detail-sec">
      <h4>장단점 비교</h4>
      <div class="pros-cons">
        <div class="pc-box pro"><h5>장점</h5><ul>${(t.pros_cons?.pros || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
        <div class="pc-box con"><h5>단점 · 주의</h5><ul>${(t.pros_cons?.cons || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul></div>
      </div>
    </div>

    <div class="alt-detail-sec">
      <h4>실전 준비 팁</h4>
      <ul>${(t.prep_tips || []).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
    </div>

    ${altNotes(t).length ? `
    <div class="alt-detail-sec">
      <h4>로컬 참고 후기 (${altNotes(t).length})</h4>
      <div class="insider-callout">
        <ul>${altNotes(t).map(x => `<li>${esc(x)}</li>`).join("")}</ul>
      </div>
    </div>` : ""}
  `;

  $("sheetFootNote").textContent = "2025~2026 공식 공고 기준 · 지원 전 최신 공고문 확인";
  $("sheetFootActs").innerHTML = (t.official_urls || []).map(u =>
    `<a class="btn sm primary" style="text-decoration:none" href="${esc(safeUrl(u.url))}" target="_blank" rel="noopener">${esc(u.label)} &#8599;</a>`
  ).join("");
  showSheetModal();
}

// 후기 칸에 맥에만 있는 메모(data/abroad_private.json)를 섞는다. 공개 웹에는 데이터가 없어 블로그 후기만 보인다
function renderAbroadPrivate(root){
  const au = (APP.abroad_private && APP.abroad_private.au) || {};
  root.querySelectorAll("details[data-au]").forEach(det => {
    const exp = det.querySelector(".au-exp"), ul = exp.querySelector("ul");
    ul.querySelectorAll("li[data-priv]").forEach(x => x.remove());
    (au[det.dataset.au] || []).forEach(t => {
      const li = document.createElement("li"); li.dataset.priv = "1"; li.textContent = t; ul.appendChild(li);
    });
    exp.hidden = !ul.children.length;
    det.hidden = !det.querySelector("li");
  });
}

function renderAltTab(){
  const tracks = ALT_DATA.tracks || [];
  const altJobs = APP.docs?.alt_jobs || [];
  const abroad = abroadCards();
  $("bAlt").textContent = tracks.length + abroad.length;
  $("bAlt").hidden = !ALT_LOADED;
  $("altGuideCnt").textContent = tracks.length ? `(${tracks.length + abroad.length})` : "";
  if (!LOGOS && !$("pAlt").hidden) loadLogos();
  $("altJobsCnt").textContent = `(${altJobs.length})`;

  $("altGuidePane").hidden = ALT_MODE !== "guide";
  $("altJobsPane").hidden = ALT_MODE !== "jobs";
  $("altPortalsPane").hidden = ALT_MODE !== "portals";

  // -1. 2027 Public & Alt-Career Expected Timetable
  const ttEl = $("altTimetable");
  const ttList = ALT_DATA.timetable_2027 || [];
  if (ttEl && ttList.length){
    const months = [1,2,3,4,5,6,7,8,9,10,11,12];
    const rowsHtml = ttList.map(item => {
      const mSet = new Set(item.months || []);
      const eSet = new Set(item.exam_months || []);
      const st = item.status || "expected";
      const cells = months.map(m => {
        const cls = eSet.has(m) ? `alt-tt-m exam st-${st}` : mSet.has(m) ? `alt-tt-m on st-${st}` : "alt-tt-m";
        return `<span class="${cls}" title="${m}월${eSet.has(m)?" (필기)":mSet.has(m)?" (공고·전형)":""}">${m}</span>`;
      }).join("");
      return `<div class="alt-tt-row" data-alt-track="${esc(item.track_id || "")}">
        <div class="alt-tt-info">
          <div class="alt-tt-title">
            <span>${esc(item.name)}</span>
            <span class="alt-tt-badge st-${esc(st)}">${esc(item.status_label || "")}</span>
            <button type="button" class="alt-ics-btn" data-tt-ics="${esc(item.track_id || "")}" title="2027 예상 일정 캘린더(.ics) 저장">.ics</button>
          </div>
          <div class="alt-tt-sched">${esc(item.schedule || "")}</div>
          ${item.note ? `<div class="alt-tt-note">${esc(item.note)}</div>` : ""}
        </div>
        <div class="alt-tt-months" aria-label="월별 공채·시험 시기">${cells}</div>
      </div>`;
    }).join("");
    // 지금 달에서 가장 가까운 공고 달 순서로 3개만 먼저 보여 준다
    const nowM = new Date(Date.now() + 9 * 3600000).getUTCMonth() + 1;
    const nextOf = item => (item.months || []).reduce((best, m) => {
      const d = (m - nowM + 12) % 12;
      return !best || d < best.d ? { d, m } : best;
    }, null);
    const soon = ttList.filter(i => i.status !== "always" && nextOf(i))
      .map(i => ({ i, n: nextOf(i) }))
      .sort((a, b) => a.n.d - b.n.d || (a.i.status === "announced" ? 0 : 1) - (b.i.status === "announced" ? 0 : 1))
      .slice(0, 3);
    const soonHtml = soon.map(({ i, n }) => `<div class="alt-tt-next st-${esc(i.status || "expected")}" data-alt-track="${esc(i.track_id || "")}" role="button" tabindex="0">
        <div class="alt-tt-next-top"><b>${n.d === 0 ? "이번 달" : n.m + "월"}</b><button type="button" class="alt-ics-btn" data-tt-ics="${esc(i.track_id || "")}" title="캘린더(.ics) 추가">.ics</button></div>
        <span>${esc(i.name)}</span>
        <small>${esc(i.schedule || "")}</small>
      </div>`).join("");
    const wasOpen = !!ttEl.querySelector("details[open]");
    ttEl.innerHTML = `
      <div class="alt-tt-head"><h3>다가오는 공채 (2027 예상)</h3></div>
      <div class="alt-tt-soon">${soonHtml}</div>
      <details class="alt-tt-all"${wasOpen ? " open" : ""}>
        <summary>전체 ${ttList.length}개 보기</summary>
        <div class="alt-tt-legend">
          <span><i style="background:var(--ok)"></i>2027 일정 공개</span>
          <span><i style="background:var(--accent)"></i>2026 기준 예상 (진한 칸: 필기)</span>
          <span><i style="background:var(--muted)"></i>연중 수시</span>
        </div>
        <div class="alt-tt-list">${rowsHtml}</div>
      </details>
    `;
    ttEl.hidden = false;
    ttEl.querySelectorAll("[data-tt-ics]").forEach(btn => btn.addEventListener("click", e => {
      e.stopPropagation();
      const it = ttList.find(x => x.track_id === btn.dataset.ttIcs);
      if (it) downloadAltTimetableIcs(it);
    }));
    ttEl.querySelectorAll("[data-alt-track]").forEach(el => {
      if (el.dataset.altTrack) el.addEventListener("click", () => openAltDetail(el.dataset.altTrack));
    });
  } else if (ttEl) {
    ttEl.hidden = true;
  }



  // 1.5. Clean 4-Tier Summary Banner (domestic 36 + abroad 6)
  const userCtx = getAltUserCtx();
  const evalCache = new Map(tracks.map(t => [t.id, evaluateAltTrack(t, userCtx)]));
  const evalTrackFit = t => evalCache.get(t.id) || evaluateAltTrack(t, userCtx);
  const abroadEvalCache = new Map(abroad.map(c => [c.id, evaluateAbroadTrack(c, userCtx)]));
  const evalAbroadFit = c => abroadEvalCache.get(c.id) || evaluateAbroadTrack(c, userCtx);
  const allSt = [...tracks.map(t => evalTrackFit(t).status), ...abroad.map(c => evalAbroadFit(c).status)];
  const stableCnt = allSt.filter(s => s === "stable").length;
  const applyCnt = allSt.filter(s => s === "apply").length;
  const boostCnt = allSt.filter(s => s === "boost").length;
  const ineligCnt = allSt.filter(s => s === "inelig").length;
  const specBar = $("altSpecBar");
  if (specBar){
    const heldList = summarizeHeldCerts(userCtx.certs);
    const certSummary = heldList.length ? ` · ${heldList.join(" · ")}` : " · 추가 자격 미입력";
    const toeicStr = userCtx.toeicExpired ? `${userCtx.rawToeic}(만료)` : (userCtx.toeic || "미입력");
    const unconfNote = !userCtx.configured
      ? `<div class="alt-profile-warn">아직 내 스펙이 입력되지 않아 기본 예시(4년제 · 3.85 · 토익 800)로 표시 중입니다. 오른쪽 <b>내 스펙·자격 수정</b>에서 본인 스펙을 입력하세요.</div>`
      : "";
    const roiTop = computeAltCertRoi(tracks, userCtx);
    const roiHtml = roiTop.length
      ? `<div class="alt-roi-row"><span class="alt-roi-k">취득 추천 ROI</span>${roiTop.map((r, i) => `<button type="button" class="alt-roi-pill" data-roi-go="1"><b>${i+1}. ${esc(r.label)}</b><span>${r.upgraded ? `+${r.upgraded}곳 상승` : `+${r.ptsGain}점`}</span></button>`).join("")}</div>` : "";
    specBar.innerHTML = `${unconfNote}
      <div class="alt-spec-left">
        <div class="alt-spec-title">
          <span class="alt-sum-stat"><i class="ap-dot ok"></i>서류 안정 <b>${stableCnt}</b></span>
          ${applyCnt ? `<span class="alt-sum-stat"><i class="ap-dot wait"></i>지원 가능 <b>${applyCnt}</b></span>` : ""}
          ${boostCnt ? `<span class="alt-sum-stat"><i class="ap-dot warn"></i>보강 필요 <b>${boostCnt}</b></span>` : ""}
          ${ineligCnt ? `<span class="alt-sum-stat"><i class="ap-dot no"></i>응시 불가 <b>${ineligCnt}</b></span>` : ""}
        </div>
        <div class="alt-spec-meta">${esc(userCtx.prof.degree || "4년제")} · 학점 ${userCtx.gpa ? userCtx.gpa.toFixed(2) : "미입력"} · 토익 ${toeicStr} · ${userCtx.isFresh ? "무경력" : `${esc(userCtx.prof.exp_tier)} ${userCtx.expMonths}개월`}${esc(certSummary)}</div>
      </div>
      <div class="alt-spec-acts">
        <button type="button" class="chip" id="btnAltFitOnly" aria-pressed="${ALT_FIT_ONLY}">지원 가능만 (${stableCnt + applyCnt})</button>
        <button type="button" class="btn sm primary" id="btnAltGoSim">내 스펙·자격 수정 &#8594;</button>
      </div>
      ${roiHtml}`;
    $("btnAltFitOnly").addEventListener("click", () => { ALT_FIT_ONLY = !ALT_FIT_ONLY; renderAltTab(); });
    const goSimCerts = () => {
      setTab("sim");
      ensureSimLoaded();
      const det = $("simExtDetails");
      if (det){ det.open = true; setTimeout(() => det.scrollIntoView({ behavior: "smooth", block: "center" }), 80); }
    };
    $("btnAltGoSim").addEventListener("click", goSimCerts);
    specBar.querySelectorAll("[data-roi-go]").forEach(b => b.addEventListener("click", goSimCerts));
  }

  // Track -> live alt_jobs matcher
  const trackLiveInfo = t => {
    const id = t.id || "";
    const catMap = {
      customs_xray: "공무원·국가기관", military_civil_rad: "공무원·국가기관", local_medtech_9: "공무원·국가기관",
      public_health_contract: "공무원·국가기관", military_medic_nco: "공무원·국가기관",
      mfds_reviewer: "공무원·국가기관", national_hosp_kdca: "공무원·국가기관", corrections_mma: "공무원·국가기관", nfs_nssc: "공무원·국가기관",
      nhis_health: "공기업·공공기관", hira_review: "공기업·공공기관", comwel: "공기업·공공기관",
      checkup_assoc: "공기업·공공기관", kiha_kosha: "공기업·공공기관", kmedi_koiha: "공기업·공공기관", public_policy_global_rad: "공기업·공공기관",
      corp_inhouse_clinic: "기업 사내·부속의원",
      medtech_cas: "의료기기·CAS/FSE", medtech_fse_ra: "의료기기·CAS/FSE", dental_cbct: "의료기기·CAS/FSE", pacs_hit: "의료기기·CAS/FSE",
      medical_ai: "의료AI·CRO", cro_imaging: "의료AI·CRO",
      kdca_inspector: "검사·비파괴·안전", ndt_inspection: "검사·비파괴·안전", nuclear_big4: "검사·비파괴·안전",
      ktl_ktc_nids: "검사·비파괴·안전", rso_dosimetry: "검사·비파괴·안전", nuclear_safety_orgs: "검사·비파괴·안전",
    };
    const kwMap = {
      customs_xray: /관세|x-?ray|판독/i,
      military_civil_rad: /군무원|국방부|육군|해군|공군/i,
      military_medic_nco: /부사관|국군/i,
      local_medtech_9: /지방직|시청|도청|군청|구청|보건소/i,
      public_health_contract: /보건소|공무직|임기제|시청|구청|군청/i,
      mfds_reviewer: /식약|식품의약품|의료기기.*심사/i,
      national_hosp_kdca: /국립|질병|보건복지|재활원/i,
      corrections_mma: /교정|법무부|병무청/i,
      nfs_nssc: /국과수|과학수사|원자력안전/i,
      nhis_health: /국민건강보험/i,
      hira_review: /심사평가원/i,
      comwel: /근로복지|보훈/i,
      checkup_assoc: /건강관리협회|메디체크|kmi|한국의학연구소|결핵협회|인구보건/i,
      kiha_kosha: /산업보건|안전보건공단|kosha/i,
      kmedi_koiha: /의료분쟁|평가인증원|인증원/i,
      public_policy_global_rad: /국민연금|보건산업진흥원|보건의료연구원|khidi|neca/i,
      corp_inhouse_clinic: /사내|부속의원|건강관리실|삼성전자|현대차|대한항공|하이닉스|네이버|포스코/i,
      medtech_cas: /어플리케이터|application|\bcas\b|임상|소노그래퍼|초음파/i,
      medtech_fse_ra: /\bfse\b|엔지니어|인허가|\bra\b|\bqa\b|기술지원|영업|연구원/i,
      dental_cbct: /치과|cbct|오스템|바텍|덴티움/i,
      pacs_hit: /pacs|의료정보|인피니트|테크하임/i,
      medical_ai: /ai|인공지능|영상|루닛|뷰노|딥노이드|코어라인|뉴큐어/i,
      cro_imaging: /cro|임상시험|cra|cta/i,
      ndt_inspection: /비파괴|ndt|안전|검사원/i,
      kdca_inspector: /검사원|방사선.*검사|진단용/i,
      rso_dosimetry: /안전관리|선량|판독|한일원자력|방사선서비스/i,
      nuclear_big4: /원자력|한수원|korad|kins|kaeri/i,
      nuclear_safety_orgs: /원자력안전재단|통제기술원|방사선진흥협회|kofons|kinac|kara/i,
      ktl_ktc_nids: /시험연구원|안전정보원|ktl|ktc|ktr|nids/i,
    };
    const targetCat = catMap[id] || "";
    if (!targetCat) return { count: 0, cat: "" };
    const inCat = altJobs.filter(j => j.category === targetCat);
    const re = kwMap[id];
    const matched = re ? inCat.filter(j => re.test(`${j.org} ${j.title}`)) : inCat;
    return { count: matched.length, cat: targetCat };
  };

  // Compare Box (up to 3 tracks side-by-side)
  const cmpBox = $("altCmpBox");
  const cmpTracks = ALT_CMP_IDS.map(id => tracks.find(t => t.id === id)).filter(Boolean);
  if (cmpBox){
    if (!cmpTracks.length){
      cmpBox.hidden = true;
    } else if (cmpTracks.length === 1){
      cmpBox.hidden = false;
      cmpBox.innerHTML = `<div class="alt-cmp-head" style="margin:0">
        <h3>트랙 비교 (${esc(cmpTracks[0].name)} 선택됨 · 1~2개 더 선택하면 표로 비교)</h3>
        <button type="button" class="btn sm" id="btnAltCmpClear">선택 해제</button>
      </div>`;
      $("btnAltCmpClear").addEventListener("click", () => { ALT_CMP_IDS = []; renderAltTab(); });
    } else {
      cmpBox.hidden = false;
      const rows = [
        ["응시자격", t => t.elig_short || (t.eligibility || [])[0] || "-", "cmp-hi"],
        ["서류컷·합격선", t => t.cutoff_short || t.cutoff_specs || "-", "cmp-hi-cut"],
        ["연봉", t => t.salary || "-", ""],
        ["RI 요건", t => t.ri_label || "-", ""],
        ["신입 가능", t => t.fresh_label || "-", ""],
        ["채용 시기", t => t.hiring_season || "-", ""],
        ["핵심 전형", t => (t.exam_subjects || []).map(s => s.name).slice(0, 3).join(" · ") || (t.process || []).slice(0, 3).join(" → ") || "-", ""],
        ["근무 형태", t => t.work_style || "-", ""],
      ];
      cmpBox.innerHTML = `
        <div class="alt-cmp-head">
          <h3>선택 트랙 비교 (${cmpTracks.length}/3)</h3>
          <button type="button" class="btn sm" id="btnAltCmpClear">비교 초기화</button>
        </div>
        <div class="alt-cmp-scroll">
          <table class="alt-cmp-tbl">
            <thead><tr><th>항목</th>${cmpTracks.map(t => `<th>${esc(t.name)}<button type="button" class="alt-cmp-rm" data-cmp-rm="${esc(t.id)}" title="제거">×</button></th>`).join("")}</tr></thead>
            <tbody>${rows.map(([lbl, fn, cls]) => `<tr${cls ? ` class="${cls}"` : ""}><th>${lbl}</th>${cmpTracks.map(t => `<td>${esc(fn(t))}</td>`).join("")}</tr>`).join("")}</tbody>
          </table>
        </div>`;
      $("btnAltCmpClear").addEventListener("click", () => { ALT_CMP_IDS = []; renderAltTab(); });
      cmpBox.querySelectorAll("[data-cmp-rm]").forEach(b => b.addEventListener("click", () => {
        ALT_CMP_IDS = ALT_CMP_IDS.filter(x => x !== b.dataset.cmpRm);
        renderAltTab();
      }));
    }
  }

  // 2. Category chips & grouped track cards
  const cats = ALT_DATA.categories || [];
  $("altCatChips").innerHTML = cats.concat([{ id: "abroad", label: "해외 이민" }]).map(c => {
    const cnt = c.id === "all" ? tracks.length + abroad.length : c.id === "abroad" ? abroad.length : tracks.filter(t => t.category === c.id).length;
    return `<button type="button" class="chip" data-acat="${esc(c.id)}" aria-pressed="${ALT_CAT === c.id}">${esc(c.label)}<span class="n">${cnt}</span></button>`;
  }).join("");
  $("altCatChips").querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
    ALT_CAT = b.dataset.acat; renderAltTab();
  }));

  const q = ($("aq")?.value || "").trim().toLowerCase();
  const riOnly = !!$("aRiOnly")?.checked;
  const freshOnly = !!$("aFreshOnly")?.checked;

  const shownTracks = tracks.filter(t => {
    if (ALT_CAT !== "all" && t.category !== ALT_CAT) return false;
    if (ALT_FIT_ONLY && !["stable","apply"].includes(evalTrackFit(t).status)) return false;
    if (riOnly && t.ri_status !== "none") return false;
    if (freshOnly && !t.fresh_ok) return false;
    if (q){
      const hay = [
        t.name, t.category_label, t.tagline, t.salary, t.work_style, t.hiring_season,
        t.cutoff_specs, t.exam_notes,
        ...(t.eligibility || []), ...(t.process || []), ...(t.prep_tips || []), ...altNotes(t),
        ...(t.exam_subjects || []).map(s => `${s.name} ${s.detail}`),
      ].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const renderCard = t => {
    const fitInfo = evalTrackFit(t);
    const fitCls = altStatusClass(fitInfo.status);
    const live = trackLiveInfo(t);
    const inCmp = ALT_CMP_IDS.includes(t.id);
    const eligTxt = t.elig_short || (t.eligibility || [])[0] || "";
    const qBar = fitInfo.quant ? (() => {
      const pct = Math.min(100, Math.round(fitInfo.quant.score / fitInfo.quant.max * 100));
      const bCls = fitInfo.quant.score >= fitInfo.quant.safe ? " ok" : fitInfo.quant.score < fitInfo.quant.border ? " low" : "";
      const miss = (fitInfo.quant.missing || []).slice(0, 2).join("·");
      return `<div class="alt-qscore">
        <div class="alt-qscore-top"><b>${fitInfo.quant.score}<span>/${fitInfo.quant.max}점</span></b>${miss ? `<small>${esc(miss)} 보강</small>` : `<small class="ok">컷 충족</small>`}</div>
        <div class="alt-qscore-bar${bCls}"><i style="width:${pct}%"></i></div>
      </div>`;
    })() : "";
    const shortFitLbl = fitInfo.quant ? fitInfo.label.replace(/\s*·\s*\d+\/\d+점.*$/, "") : fitInfo.label;
    const salShort = String(t.salary || "").split("/")[0].replace(/\s*\([^)]*\)/g, "").trim();
    const footMeta = [salShort, t.hiring_season].filter(Boolean).join(" · ");
    return `<div class="acard" data-alt-track="${esc(t.id)}">
      <div class="acard-top">
        <h3>${esc(t.name)}</h3>
        <button type="button" class="alt-cmp-btn" data-alt-cmp="${esc(t.id)}" aria-pressed="${inCmp}">${inCmp ? "비교중" : "+ 비교"}</button>
      </div>
      <div class="acard-badges">
        <span class="alt-fit-pill${fitCls}">${esc(shortFitLbl)}</span>
        ${riPill(t)}
        ${live.count > 0 ? `<button type="button" class="alt-live-btn" data-alt-live="${esc(live.cat)}">공고 ${live.count}건 &#8599;</button>` : ""}
      </div>
      ${qBar}
      <div class="acard-req">
        <div class="acard-req-row"><span class="rk">응시자격</span><span class="rv">${esc(eligTxt)}</span></div>
      </div>
      <div class="acard-sub">${esc(footMeta)}</div>
    </div>`;
  };
  const renderAbroad = c => {
    const abEv = evalAbroadFit(c);
    const abCls = altStatusClass(abEv.status);
    return `<div class="acard" data-abroad="${c.id}">
      <div class="acard-top"><h3>${esc(c.name)}</h3></div>
      <div class="acard-badges">
        <span class="alt-fit-pill${abCls}">${esc(abEv.label)}</span>
        <span class="fresh-pill ${c.fresh ? "" : "exp"}">${c.fresh ? "신졸 도전 가능" : "경력·현지요건"}</span>
      </div>
      ${c.elig ? `<div class="acard-req"><div class="acard-req-row"><span class="rk">응시자격</span><span class="rv">${esc(c.elig)}</span></div></div>` : ""}
      ${c.cut ? `<div class="acard-sub">${esc(c.cut)}</div>` : ""}
    </div>`;
  };
  const shownAbroad = abroad.filter(c => {
    if (ALT_CAT !== "all" && ALT_CAT !== "abroad") return false;
    if (ALT_FIT_ONLY && !["stable","apply"].includes(evalAbroadFit(c).status)) return false;
    if (freshOnly && !c.fresh) return false;
    if (q && !`해외 이민 ${c.el.textContent}`.toLowerCase().includes(q)) return false;
    return true;
  });
  const abroadHtml = shownAbroad.length
    ? `<div class="alt-sec-head"><h3>해외 이민</h3><span class="badge">${shownAbroad.length}</span></div>` +
      (q ? "" : `<div class="guide-note">${$("abroadNote").innerHTML}</div>`) +
      `<div class="alt-grid">${shownAbroad.map(renderAbroad).join("")}</div>`
    : "";

  if (ALT_CAT === "all" && !q){
    const groupedHtml = cats.filter(c => c.id !== "all").map(c => {
      const groupItems = shownTracks.filter(t => t.category === c.id);
      if (!groupItems.length) return "";
      return `<div class="alt-sec-head"><h3>${esc(c.label)}</h3><span class="badge">${groupItems.length}</span></div>` +
        `<div class="alt-grid">${groupItems.map(renderCard).join("")}</div>`;
    }).join("");
    $("altTrackGrid").innerHTML = groupedHtml + abroadHtml;
  } else {
    $("altTrackGrid").innerHTML = `<div class="alt-grid">${shownTracks.map(renderCard).join("")}</div>` + abroadHtml;
  }
  $("altTrackGrid").querySelectorAll("[data-alt-track]").forEach(el => el.addEventListener("click", () => openAltDetail(el.dataset.altTrack)));
  $("altTrackGrid").querySelectorAll("[data-alt-cmp]").forEach(btn => btn.addEventListener("click", e => {
    e.stopPropagation();
    const id = btn.dataset.altCmp;
    if (ALT_CMP_IDS.includes(id)) ALT_CMP_IDS = ALT_CMP_IDS.filter(x => x !== id);
    else if (ALT_CMP_IDS.length >= 3) { toast("최대 3개 트랙까지 비교할 수 있습니다.", "err"); return; }
    else ALT_CMP_IDS = [...ALT_CMP_IDS, id];
    renderAltTab();
  }));
  $("altTrackGrid").querySelectorAll("[data-alt-live]").forEach(btn => btn.addEventListener("click", e => {
    e.stopPropagation();
    ALT_MODE = "jobs";
    ALT_JOB_CAT = btn.dataset.altLive || "all";
    document.querySelectorAll("#altModeSeg button").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.amode === ALT_MODE)));
    renderAltTab();
  }));
  $("altTrackGrid").querySelectorAll("[data-abroad]").forEach(el => el.addEventListener("click", () => openAbroadDetail(el.dataset.abroad)));
  $("emptyAltTracks").hidden = shownTracks.length + shownAbroad.length > 0;

  // 3. Live non-hospital jobs pane
  const jCats = ["all", "공무원·국가기관", "공기업·공공기관", "기업 사내·부속의원", "의료기기·CAS/FSE", "의료AI·CRO", "검사·비파괴·안전"];
  $("altJobCatChips").innerHTML = jCats.map(c => {
    const cnt = c === "all" ? altJobs.length : altJobs.filter(j => j.category === c).length;
    const lbl = c === "all" ? "전체" : c;
    return `<button type="button" class="chip" data-ajcat="${esc(c)}" aria-pressed="${ALT_JOB_CAT === c}">${esc(lbl)}<span class="n">${cnt}</span></button>`;
  }).join("");
  $("altJobCatChips").querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
    ALT_JOB_CAT = b.dataset.ajcat; renderAltTab();
  }));

  const jq = ($("ajq")?.value || "").trim().toLowerCase();
  const noRi = !!$("ajNoRi")?.checked;
  const shownJobs = altJobs.filter(j => {
    if (ALT_JOB_CAT !== "all" && j.category !== ALT_JOB_CAT) return false;
    if (noRi && j.ri_hint) return false;
    if (jq && !`${j.org} ${j.title} ${j.category} ${j.region} ${j.source}`.toLowerCase().includes(jq)) return false;
    return true;
  }).sort((a, b) => (a.deadline || "9999").localeCompare(b.deadline || "9999"));

  const fmtAltRegion = reg => {
    if (!reg) return "";
    if (Array.isArray(reg)){
      const parts = reg.map(x => String(x || "").trim()).filter(Boolean);
      if (!parts.length) return "";
      if (parts.length >= 2 && (parts[1].includes(parts[0]) || parts[1] === parts[0])) return parts[1] === "전국" ? "" : parts[1];
      return [...new Set(parts)].filter(x => x !== "전국").join(" ");
    }
    const s = String(reg).trim();
    return s === "전국" ? "" : s;
  };
  $("altJobList").innerHTML = shownJobs.map(j => {
    const lf = j.deadline ? Math.round((dayMs(j.deadline) - kstTodayMs()) / DAY) : null;
    const dlBadge = j.deadline
      ? `<span class="dday ${lf !== null && lf <= 3 ? "soon" : ""}">${lf === 0 ? "오늘 마감" : lf > 0 ? "D-" + lf : j.deadline.slice(5)}</span>`
      : `<span class="dday">상시</span>`;
    const regTxt = fmtAltRegion(j.region);
    return `<div class="alt-job-row">
      <div class="alt-job-main">
        <div class="alt-job-org">
          <span class="icat-tag">${esc(j.category)}</span>
          <span>${esc(j.org)}</span>
          ${regTxt ? `<span style="color:var(--faint)">· ${esc(regTxt)}</span>` : ""}
          ${j.ri_hint ? `<span class="ri-pill req">${esc(j.ri_hint === "RI 필요/우대" ? "RI 우대·필수" : j.ri_hint)}</span>` : ""}
        </div>
        <div class="alt-job-title">${esc(j.title)} ${j.salary ? `<span class="sal-badge" style="margin-left:6px">${esc(j.salary)}</span>` : ""}</div>
      </div>
      <div class="alt-job-right">
        ${dlBadge}
        <a class="btn sm primary" style="text-decoration:none" href="${esc(safeUrl(j.url))}" target="_blank" rel="noopener">공고 &#8599;</a>
      </div>
    </div>`;
  }).join("");
  $("emptyAltJobs").hidden = shownJobs.length > 0;

  // 4. Quick portals
  $("altPortalChips").innerHTML = (ALT_DATA.quick_portals || []).map(p =>
    `<a class="portal-link" href="${esc(safeUrl(p.url))}" target="_blank" rel="noopener">${esc(p.name)} &#8599;</a>`
  ).join("");
}


function initAlt(){
$("tAlt").addEventListener("click", () => { setTab("alt"); if (typeof loadLogos === "function" && !LOGOS) loadLogos(); renderAltTab(); if (!ALT_LOADED) loadAltCareers(); });
document.querySelectorAll("#altModeSeg button").forEach(b => b.addEventListener("click", () => {
  ALT_MODE = b.dataset.amode;
  document.querySelectorAll("#altModeSeg button").forEach(x => x.setAttribute("aria-pressed", String(x.dataset.amode === ALT_MODE)));
  renderAltTab();
}));
["aRiOnly","aFreshOnly","ajNoRi"].forEach(id => $(id).addEventListener("input", () => renderAltTab()));
["aq","ajq"].forEach(id => $(id).addEventListener("input", debounced(() => renderAltTab())));
}
