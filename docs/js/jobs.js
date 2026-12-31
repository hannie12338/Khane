// 공고 목록·지도·필터·별표. 화면 연결은 index.html 이 initJobs()를 부를 때 한다.
// 수집 원문에 섞여 온 접수기간·회차·버튼 글자를 화면에서만 제거 (공고 id는 그대로)
const TITLE_DATETIME_RANGE_RE = /\s*(?:모집중|접수중|모집마감|마감)?\s*20\d\d[.\-]\d\d?[.\-]\d\d?(?:\s+\d\d?:\d\d(?::\d\d)?)?\s*~\s*(?:20\d\d[.\-])?\d\d?[.\-]\d\d?(?:\s+(\d\d?:\d\d)(?::\d\d)?)?\s*/g;
function extractTitleClosingHm(t){
  const m = /~\s*(?:20\d\d[.\-])?\d\d?[.\-]\d\d?\s+(\d\d?:\d\d)(?::\d\d)?/.exec(String(t || ""));
  return m ? m[1] : "";
}
function cleanTitle(t){
  const raw = String(t || "");
  const out = raw
    .replace(TITLE_DATETIME_RANGE_RE, " ")
    .replace(/^\[\d+회차\]\s*/, "")
    .replace(/★\s*내용\s*수정\s*★\s*/g, "")
    .replace(/\s*자세히\s*보기\s*$/, "")
    .replace(/\s*D-\d{1,3}\s*$/, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return out || raw;
}
// 화면용 제목: 왼쪽 병원명·아래 칩과 겹치는 말만 뺀다 (원본 j.field 는 분류·검색에 그대로 사용)
const EMP_WORDS = /계약직|정규직|비정규직|임시직|기간제|휴직|대체\s*(?:인력|근로)?|전환|탄력적\s*근로/;
function shortTitle(j){
  const full = String(j.field || "");
  const norm = s => String(s || "").replace(/\s|대학교|가톨릭|학교법인|의료원/g, "");
  const org = norm(j.org);
  const isOrg = s => { const n = norm(s).replace(/병원$/, ""); return n.length >= 2 && org.includes(n); };
  const redundant = x => /병원|^일반-|^\s*신입\s*$|^\d{2}\.\d{1,2}\.\d{1,2}|^(?:안암|구로|안산)병원/.test(x) || isOrg(x)
    || (EMP_WORDS.test(x) && !/(팀|과|실|센터|파트|야간|시간)/.test(x.replace(new RegExp(EMP_WORDS.source + "|시간제", "g"), "")));
  let t = full.replace(/\[([^\]]*)\]|\(([^()]*)\)/g, (m, a, b) => redundant(a ?? b) ? " " : m)
    .replace(/(^|\s)(?:세브|연세암)\)\s*/g, "$1")
    .replace(/(^|\s)\d{2}\.\d{1,2}\s*(?=모집|$)/g, "$1");
  if (empKind(j)) t = t.replace(/(^|\s)(?:계약직|정규직|비정규직|임시직)(?=\s|$)/g, "$1");
  const kind = (empKind(j) || [])[0];
  if (kind === "계약직") t = t.replace(/(^|[^\/가-힣])(?:계약직|비정규직|기간제(?:\s*근로자)?)(?![원으이은을]|\s*(?:\/|or|및))/g, "$1 ");
  if (kind === "정규직") t = t.replace(/(^|[^\/가-힣])정규직(?!\s*(?:\/|or|및|전환|[,.]))/g, "$1 ");
  if (kind === "휴직대체") t = t.replace(/(?:출산\s*휴가\s*|육아\s*)?휴직\s*(?:기간\s*)?대체\s*(?:근로자|인력|자)?|(?:출산\s*휴가\s*|육아\s*)?대체\s*(?:근로자|인력)/g, " ");
  if (kind === "파트타임") t = t.replace(/\(\s*(?:아르바이트|파트\s*타임|알바)\s*\)/g, " ");
  t = t.replace(/([(\[])\s*[:,\/·\-]\s*/g, "$1").replace(/\(\s*\)|\[\s*\]/g, " ");
  const words = t.trim().split(/\s+/);
  while (words.length > 1 && /병원$|의료원$|^(?:학교법인)$/.test(words[0]) && isOrg(words[0])) words.shift();
  t = words.join(" ").replace(/^[\s\-_·:]+|[\s\-_·:]+$/g, "")
    .replace(/([)\]])\s*[-–]\s+/g, "$1 ")
    .replace(/^\(([^()]*방사선사[^()]*)\)\s*/, "$1 ").replace(/\s{2,}/g, " ").trim();
  return t.length >= 4 ? t : full;
}
// 태그: 전환형은 '정규직전환'(파란색), '경력'은 제목이 경력직 채용일 때만, '신입'은 표시 안 함
function isConvertJob(j){
  const t = String(j.field || "");
  if (/전환\s*(?:없|불가)/.test(t)) return false;
  return j.sub === "정규직전환형" || (j.specs || []).includes("전환형");
}
function isExperiencedOnly(j){
  const t = String(j.field || "").replace(/경력\s*경쟁/g, ""); // '경력경쟁채용'은 공무원 채용 방식 이름이라 경력 조건이 아니다
  return /경력/.test(t) && !/신입|신규|졸업|경력\s*(?:무관|우대|없)/.test(t);
}
// 고용형태 박스 하나: 정규직 > 정규직전환 > 계약직(기간제 포함) > 휴직대체·임시직·파트타임
const BOTH_EMP = "정규직·계약직"; // 한 공고에서 둘 다 뽑는 경우. 정규직·계약직 필터 양쪽에 나온다
function empKind(j){
  const o = ELIG[j.id] && ELIG[j.id].emp; // 원문에서 확인한 고용형태가 있으면 우선
  if (o) return [o, /^정규직/.test(o) ? "full" : o === "계약직" ? "mid" : "low"];
  const info = (ELIG[j.id] && ELIG[j.id].info) || ""; // 통합 공고의 방사선사 칸 설명
  if ((j.sub || "").includes("대체") || j.type === "대체" || /휴직\s*대체|육아\s*(?:휴직|대체)|대체\s*(?:인력|근로)/.test(j.field || "")
      || (/(?:휴직|육아)\s*대체/.test(info) && !/정규직|무기/.test(info))) return ["휴직대체","low"];
  if (j.type === "정규직") return ["정규직","full"];
  if (isConvertJob(j)) return ["정규직전환","full"];
  if (j.type === BOTH_EMP) return [BOTH_EMP,"full"];
  if (j.type === "계약직" || j.type === "기간제") return ["계약직","mid"];
  if (["임시직","파트타임","프리랜서"].includes(j.type)) return [j.type,"low"];
  return null;
}
// 응시조건: 원문에서 확인한 것(eligibility.json) + 제목이 경력직인 공고
let ELIG = {}, WK = {}, JOB_KIND = "job";
// 알바(파트타임·주말·대진) 판별과 토·일 근무 표시 (본문에서 읽은 값은 eligibility.json 의 wk)
// '탄력적근로시간제'·'선택적근로시간제'·'유연근무시간제', '대진의료재단', '주말근무X' 등은 알바 오탐 방지
const NON_ALBA_WORK_RE = /(?:탄력적?|선택적?|유연|단축|교대|시차)?\s*(?:근로|근무|출퇴근)?\s*(?:탄력|선택|유연|근로|근무|교대)\s*시간제|대진\s*(?:의료|병원|재단|대학|고등)|주말\s*근무\s*(?:X|x|없음|없|안함|안|휴무|제외|무|NO)\b/gi;
const ALBA_EXPLICIT_RE = /알바|아르바이트|파트\s*타임|시간제|초?단시간|대진(?!\s*(?:의료|병원|재단|대학))|주말\s*(?:알바|아르바이트|만|전담|파트)|토요일?\s*(?:만|알바|아르바이트|근무자|파트)|주\s*[12]\s*[회일](?!\s*(?:휴|야간|당직|off))|격\s*주\s*토요일/i;
function isAlba(j){
  if (j.type === "파트타임") return true;
  const clean = String(j.field || "").replace(NON_ALBA_WORK_RE, " ");
  if (ALBA_EXPLICIT_RE.test(clean)) return true;
  // '주말 근무' 단독 표기는 정규직·계약직·임시직·기간제가 아닐 때만 알바로 본다
  if (!["정규직","계약직",BOTH_EMP,"임시직","기간제"].includes(j.type || "") && /주말\s*근무/.test(clean)) return true;
  return false;
}
function weekendDays(j){
  if (WK[j.id]) return WK[j.id];
  const t = `${j.field || ""} ${j.note || ""}`;
  if (/주말/.test(t)) return "주말";
  const sat = /토요|\(토\)|토\s*[,·/]\s*일/.test(t), sun = /일요|\(일\)|토\s*[,·/]\s*일/.test(t);
  return [sat && "토", sun && "일"].filter(Boolean).join("·");
}
let ELIG_RAW = "";
// 지난번과 달라졌으면 true
async function loadEligibility(){
  try {
    const r = await fetch("eligibility.json", {cache:"no-cache"}); if (!r.ok) return false;
    const raw = await r.text();
    if (raw === ELIG_RAW && !LOCAL_MODE) return false;
    const d = JSON.parse(raw), changed = raw !== ELIG_RAW;
    ELIG = d.jobs || {}; WK = d.wk || {}; ELIG_RAW = raw;
    return changed;
  } catch (e) { return false; }
}
// 제목에 방사선사가 없는 통합 공고는 원문에서 읽은 방사선사 칸 설명(info)으로 분야를 정한다
function deptFromInfo(info){
  const t = String(info || "");
  if (/초음파/.test(t)) return "초음파";
  if (/혈관조영|심혈관|심장혈관/.test(t)) return "혈관조영";
  if (/핵의학/.test(t)) return "핵의학과";
  if (/방사선종양|방사선치료/.test(t)) return "방사선종양학과";
  if (/건강검진|검진센터|건진/.test(t)) return "건강검진";
  if (/영상의학/.test(t)) return "영상의학과";
  return "";
}
// 서버 분류가 놓친 부서 이름(선량설계·EP실·방사선검사팀 등)을 제목에서 보완
function deptFromTitle(title){
  const t = String(title || "");
  if (/선량\s*설계|방사선\s*종양|방사선\s*치료/.test(t)) return "방사선종양학과";
  if (/심장\s*전기\s*생리|EP실|부정맥|심방세동|심도자|카테터/i.test(t)) return "혈관조영";
  if (/차움|검진센터|건강검진/.test(t)) return "건강검진";
  if (/방사선\s*(?:검사|촬영)|영상\s*(?:검사|의학|진단)/.test(t)) return "영상의학과";
  return "";
}
function applyEligDeadlines(){
  [APP?.docs?.jobs].forEach(list => (list || []).forEach(j => {
    const e = ELIG[j.id];
    const d = e?.deadline;
    if (d && String(j.deadline || "2099") >= "2090") j.deadline = d;
    // 사람인·잡코리아 상세 페이지에서 확인한 날짜가 목록에서 읽은 날짜보다 우선
    if (e?.su && e.su === j.url){
      if (e.sdl) j.deadline = e.sdl;
      if (e.site_closed) j.closed = true;
    }
    if (!j.dept || j.dept === "기타"){
      const dept = deptFromInfo(ELIG[j.id]?.info) || deptFromTitle(j.field);
      if (dept) j.dept = dept;
    }
  }));
  closePastShortJobs();
}
// 제목에 적힌 근무 날짜가 모두 지난 단기 알바, '구인완료' 글은 마감으로 처리한다
function pastShortJobDate(j){
  const t = String(j.field || "");
  const today = kstTodayMs();
  if (/(?:구인|채용|모집)\s*완료/.test(t)) return today - DAY;
  if (!/알바|아르바이트|단기|대진|일일|하루/.test(t)) return null;
  if (/부터|시작|장기|매주|격주|매월|고정|상시|이후|~\s*(?:$|[)\]])|주\s*\d\s*(?:회|일)/.test(t)) return null;
  if (/\d\s*일?\s*(?:\([^)]{0,3}\))?\s*~(?!\s*\d)/.test(t)) return null; // "12/23~ 주간 알바"처럼 시작일만 적힌 공고
  const re = /(?<![\d.])(1[0-2]|0?[1-9])\s*(?:월\s*|\/)(3[01]|[12]\d|0?[1-9])(?!\d)((?:\s*일?\s*(?:\([^)]{0,3}\))?\s*[~,\-]\s*(?:(?:1[0-2]|0?[1-9])\s*(?:월\s*|\/))?(?:3[01]|[12]\d|0?[1-9])(?!\d))*)/g;
  const base = new Date(today), dates = [];
  for (const m of t.matchAll(re)){
    let mon = +m[1];
    const add = (mo, d) => {
      let x = Date.UTC(base.getUTCFullYear(), mo - 1, d);
      if (x - today > 180 * DAY) x = Date.UTC(base.getUTCFullYear() - 1, mo - 1, d);
      if (today - x > 185 * DAY) x = Date.UTC(base.getUTCFullYear() + 1, mo - 1, d);
      dates.push(x);
    };
    add(mon, +m[2]);
    for (const n of (m[3] || "").matchAll(/(?:(1[0-2]|0?[1-9])\s*(?:월\s*|\/))?(3[01]|[12]\d|0?[1-9])(?!\d)/g)){
      if (n[1]) mon = +n[1];
      add(mon, +n[2]);
    }
  }
  const last = dates.length ? Math.max(...dates) : null;
  return last !== null && last < today ? last : null;
}
function closePastShortJobs(){
  (APP?.docs?.jobs || []).forEach(j => {
    const d = pastShortJobDate(j);
    if (d !== null) j.deadline = new Date(d).toISOString().slice(0, 10);
  });
}
// 같은 공고가 여러 수집 사이트에 올라온 것은 하나만 남긴다 (병원명이 조금 달라도, 제목에 남는 말이 같을 때만)
const dedupeOrg = o => String(o || "").replace(/\([^)]*\)|㈔|사단법인|\S*부설|의료법인|재단|종합병원|병원|\s|의원$/g, "");
// 이름이 다르면, 남는 부분(수원·포천·김포공항 등)이 제목이나 지역에 있을 때만 같은 곳으로 본다
function sameOrg(a, b){
  if (a.org === b.org) return true;
  const [s, l] = a.org.length <= b.org.length ? [a, b] : [b, a];
  if (!l.org.includes(s.org)) return false;
  const extra = l.org.replace(s.org, "");
  return extra === l.job.region || (a.job.field + b.job.field).replace(/\s/g, "").includes(extra);
}
const dedupeTitle = t => String(t || "")
  .replace(/\S*병원\S*/g, " ")
  .replace(/정규직|계약직|영상의학(?:과|팀|실)?|방사선사?|선생님[을들]*|모집|채용|구인|공고|합니다|모십니다|함께|일하실|근무하실|에서/g, " ")
  .replace(/[^0-9a-zA-Z가-힣]/g, "");
function dedupeJobs(){
  const list = APP?.docs?.jobs;
  if (!list) return;
  const today = new Date(kstTodayMs()).toISOString().slice(0, 10);
  const host = j => { try { return new URL(j.url).host; } catch(e){ return ""; } };
  const rank = j => (isBookmarked(getBookmark(j.id)) ? 8 : 0) + (sourceRank(j) ? 0 : 4) + (String(j.deadline || "2099") < "2090" ? 2 : 0);
  const open = list.filter(j => !j.closed && String(j.deadline || "2099") >= today)
    .sort((a, b) => rank(b) - rank(a) || String(a.deadline).localeCompare(String(b.deadline)));
  const kept = [], drop = new Set();
  for (const j of open){
    const org = dedupeOrg(j.org), title = dedupeTitle(j.field), kind = (empKind(j) || [])[0];
    const same = org.length >= 1 && kept.find(k => {
      const kk = (empKind(k.job) || [])[0];
      return k.region === j.region && host(k.job) !== host(j) && k.title === title
        && sameOrg(k, { job: j, org }) && (!kind || !kk || kind === kk);
    });
    if (same){
      drop.add(j.id);
      mergeEligEntry(same.job.id, j.id);
    } else if (org.length >= 1) kept.push({ job: j, org, title, region: j.region, url: j.url });
  }
  if (drop.size) APP.docs.jobs = list.filter(j => !drop.has(j.id));
}
function mergeEligEntry(winId, loseId){
  const a = ELIG[winId], b = ELIG[loseId];
  if (!b) return;
  if (!a){ ELIG[winId] = { ...b }; return; }
  ELIG[winId] = {
    ...b, ...a,
    grad: a.grad === true || b.grad === true,
    gno: !(a.grad === true || b.grad === true) && (a.gno === true || b.gno === true),
    lic: !(a.grad === true || b.grad === true) && (a.lic === true || b.lic === true),
    block: !!(a.block || b.block),
    req: a.req || b.req || "",
    info: a.info || b.info || "",
    cond: a.cond || b.cond || "",
    time: a.time || b.time || "",
    deadline: a.deadline || b.deadline || "",
  };
}
// 졸업예정자(면허 취득예정자) 판별: 엄격 필터("졸업예정자 가능만")는 명시적으로 가능한 공고만 통과
function gradNo(j){
  const t = String(j.field || "");
  if (/(?:졸업|취득)\s*\(?\s*예정\s*\)?\s*자?.{0,10}(?:불가|제외)/.test(t)) return true;
  return ELIG[j.id]?.gno === true;
}
function gradOk(j){
  const t = String(j.field || "");
  if (/(?:졸업|취득)\s*\(?\s*예정\s*\)?\s*자?.{0,10}(?:불가|제외)/.test(t)) return false;
  return ELIG[j.id]?.grad === true || /졸예\s*가능|졸업\s*\(?\s*예정|취득\s*\(?\s*예정|(?:소지|보유)\s*\(\s*예정\s*\)/.test(t);
}

// 원문에서 확인한 조건 한 줄. 확인 못 한 문구와 방사선사 면허 얘기(거의 모든 공고가 같음)는 빼고, RI 등 다른 면허는 남긴다
function condLine(req){
  const t = String(req || "");
  if (!t || /안 보임|확인 필요/.test(t)) return "";
  return t.replace(/\s*\((?:병원 )?원문[^)]*\)/g, "")
    .replace(/·\s*방사선사 면허(?:증)?\s*소지자/g, "")
    .replace(/^공고 경력란:\s*(.+), 본문엔/, "경력란엔 $1, 본문엔").replace(/^공고 경력란:\s*/, "")
    .split(" · ").map(x => x.trim()).filter(x => x && !/면허증|방사선사 면허/.test(x)).join(" · ")
    .replace(/^(방사선사 \d+명)\([^)]*\)/, "$1") // 부서·휴직대체는 바로 윗줄에 이미 있다
    .replace(/^경력\s*무관$/, "경력 무관").replace(/^신입\/경력$/, "신입·경력 모두");
}
// 확인한 조건 + 본문에서 자동으로 읽은 근무 조건(계약기간·교대·학점 등). 경력 문구가 겹치면 한 번만
function condText(el){
  const base = condLine(el?.req);
  const auto = String(el?.cond || "").split(" · ").filter(x => x && !(base && /경력|신입/.test(base) && x === "경력 무관"));
  return [base, ...auto].filter(Boolean).join(" · ");
}
function needsCondition(j){ return !!(ELIG[j.id] && ELIG[j.id].block) || isExperiencedOnly(j); }
function displaySpecs(j){
  const rest = (j.specs || []).filter(s => !["신입","경력","전환형"].includes(s));
  return isExperiencedOnly(j) && !ELIG[j.id]?.block ? [...rest, "경력"] : rest;
}
function cleanDocTitles(){
  [APP.docs && APP.docs.jobs, APP.docs && APP.docs.alt_jobs].forEach(list =>
    (list || []).forEach(j => {
      const hm = extractTitleClosingHm(j.field);
      if (hm && !/\d{1,2}:\d{2}\s*마감/.test(j.note || "")){
        j.note = j.note ? `${hm} 마감 · ${j.note}` : `${hm} 마감`;
      }
      j.field = cleanTitle(j.field);
    }));
}
function sourceRank(j){ const n = j.note || ""; return ["잡코리아 수집","인크루트 수집","사람인 수집","메디잡 수집","고용24 수집","널스잡 수집"].some(k => n.includes(k)) ? 1 : 0; }
function dateSourceMeta(j){
  if (sourceRank(j) === 0){
    return { label: "병원 공식", cls: "official", tip: "병원 공식 채용 페이지에서 직접 수집한 날짜예요" };
  }
  const el = ELIG[j.id];
  if (el && ((el.su === j.url && el.sdl) || (el.auto === false && el.deadline))){
    return { label: "원문 확인", cls: "verified", tip: "채용사이트 상세 원문 페이지에서 마감일을 대조·확인했어요" };
  }
  return { label: "목록 날짜(미확인)", cls: "unverified", tip: "채용사이트 목록에서 읽은 날짜이며 원문 대조 전이에요. 공고를 직접 열어 확인하세요" };
}
// 고용형태 필터용 묶음. 형태를 모르는 공고는 '미확인'으로 따로 둔다 (계약직으로 몰면 대형병원 공채가 사라진다)
function typeGroup(j){
  const k = (empKind(j) || [])[0] || "";
  if ((j.sub||"").includes("대체") || k === "휴직대체") return "대체";
  if (k === BOTH_EMP) return BOTH_EMP;
  if (k === "정규직" || k === "정규직전환") return "정규직";
  if (k === "계약직" || k === "기간제" || k === "임시직" || k === "파트타임" || k === "프리랜서") return "계약직";
  return "미확인";
}
function stageClass(st){
  if (st === "지원예정" || st === "관심") return "s-plan";
  if (st === "지원완료") return "s-applied";
  if (st === "서류합격" || st === "면접") return "s-pass";
  if (st === "불합격") return "s-drop";
  return "";
}


function getBookmark(id){ return (APP.bookmarks && APP.bookmarks[id]) || {}; }
// '지원 예정·지원' 숫자와 모아보기에는 별표·상태가 있는 것만 센다 (메모만 적은 공고는 빼고)
function isPlanned(bm){ return !!(bm && (bm.starred || bm.stage)); }
function isBookmarked(bm){ return !!(bm && (bm.starred || bm.stage || bm.memo)); }
async function saveBookmark(id, patch, fromSync=false){
  const cur = {...getBookmark(id), ...patch};
  try {
    if (LOCAL_MODE){
      const res = await api("/api/bookmarks", { id, ...cur });
      APP.bookmarks = res.bookmarks || {};
    } else {
      const next = {...(APP.bookmarks || {})};
      if (!cur.starred && !cur.stage && !cur.memo) delete next[id];
      else next[id] = cur;
      APP.bookmarks = next;
      try { localStorage.setItem("radBookmarks", JSON.stringify(next)); } catch(e){}
    }
    if (!fromSync){
      markSyncBmTs(id);
      scheduleSyncPush();
    }
    updateSummaryCards();
    drawDeptChips();
    renderJobs();
    if (typeof renderPrepTab === "function") renderPrepTab();
  } catch (e) { toast("별표 저장에 실패했습니다.", "err"); }
}

function downloadIcsBrowser(job){
  const dl = job.deadline || "";
  if (!/^20\d{2}-\d{2}-\d{2}$/.test(dl) || dl >= "2090-01-01"){ toast("마감일이 확정된 공고만 추가할 수 있습니다.", "err"); return; }
  const ymd = dl.replace(/-/g, "");
  const next = new Date(dayMs(dl) + DAY);
  const nextYmd = `${next.getUTCFullYear()}${String(next.getUTCMonth()+1).padStart(2,"0")}${String(next.getUTCDate()).padStart(2,"0")}`;
  const nowUtc = new Date().toISOString().replace(/[-:]/g,"").replace(/\.\d{3}Z$/,"Z");
  const escIcs = s => String(s||"").replace(/\r\n?/g,"\n").replace(/\\/g,"\\\\").replace(/;/g,"\\;").replace(/,/g,"\\,").replace(/\n/g,"\\n");
  const summary = escIcs(`[마감] ${job.org} — ${job.field}`);
  const url = (job.url || job.site || "").startsWith("http") ? (job.url || job.site) : "";
  const ics = [
    "BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//RadJobTracker//KR","BEGIN:VEVENT",
    `UID:radjob-${job.id}@radtracker`,`DTSTAMP:${nowUtc}`,`DTSTART;VALUE=DATE:${ymd}`,`DTEND;VALUE=DATE:${nextYmd}`,
    `SUMMARY:${summary}`,`DESCRIPTION:${escIcs(url)}`, url ? `URL:${url}` : "",
    "BEGIN:VALARM","TRIGGER:-P1D","ACTION:DISPLAY",`DESCRIPTION:${summary} 마감 1일 전`,"END:VALARM",
    "END:VEVENT","END:VCALENDAR"
  ].filter(Boolean).join("\r\n");
  const blobUrl = URL.createObjectURL(new Blob([ics], {type:"text/calendar;charset=utf-8"}));
  const a = document.createElement("a");
  a.href = blobUrl;
  a.download = `${String(job.org||"job").replace(/[\\/:*?"<>|]/g,"_")}_${dl}.ics`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
  toast("캘린더 일정(.ics)을 다운로드했습니다.", "ok");
}

async function addJobToCalendar(job){
  if (LOCAL_MODE){
    try {
      const res = await api("/api/calendar/open", job);
      if (res.ok) toast("Apple 캘린더에서 일정을 열었습니다.", "ok");
      else toast(res.error || "캘린더 추가 실패", "err");
    } catch (e) { toast("캘린더 열기 실패", "err"); }
  } else {
    downloadIcsBrowser(job);
  }
}

function syncJobTierPills(){
  document.querySelectorAll("#fTierPills [data-jtier]").forEach(btn => {
    const t = btn.dataset.jtier;
    const pressed = t === "" ? JOB_TIERS.size === 0 : JOB_TIERS.has(t);
    btn.setAttribute("aria-pressed", String(pressed));
  });
  if (typeof syncJobTierSettingsUi === "function") syncJobTierSettingsUi();
}

// 분야별 숫자는 분야만 빼고 다른 필터를 모두 거친 목록(renderJobs 가 넘겨준다)으로 센다
let DEPT_BASE = [];
function drawDeptChips(base){
  const sel = $("fDept");
  if (!sel) return;
  if (base) DEPT_BASE = base;
  const baseJobs = DEPT_BASE;
  const cnt = {};
  baseJobs.forEach(j => { const d = j.dept || "기타"; cnt[d] = (cnt[d]||0) + 1; });
  const opts = [
    `<option value="">전체 분야 (${baseJobs.length})</option>`,
    ...ALL_DEPTS.map(d => `<option value="${esc(d)}">${esc(deptLabel(d))} (${cnt[d]||0})</option>`),
  ];
  sel.innerHTML = opts.join("");
  sel.value = DEPT || "";
}

function renderClinicBanner(show){
  const el = $("clinicBanner");
  if (!show){ el.hidden = true; return; }
  const cs = APP.docs.clinic_stats || {};
  const avgTxt = cs.avg_annual ? `약 ${Number(cs.avg_annual).toLocaleString()}만 원` : "집계 중";
  const rangeTxt = (cs.min_annual && cs.max_annual)
    ? `중앙값 ${Number(cs.median_annual||0).toLocaleString()}만 · 범위 ${Number(cs.min_annual).toLocaleString()}~${Number(cs.max_annual).toLocaleString()}만 · 급여 공개 ${cs.with_salary||0}/${cs.total_open||0}건`
    : `접수 중 의원·로컬 공고 ${cs.total_open||0}건`;
  const syncedShort = cs.synced_at ? cs.synced_at.slice(5, 16) : "";
  const srcTxt = Object.entries(cs.sources || {}).map(([k,v]) => `${k} ${v}`).join(" · ");
  const curReg = $("fRegion").value;
  const regChips = Object.entries(cs.by_region || {}).map(([r, st]) => {
    const tot = st.total ?? st.count ?? 0;
    const lbl = st.avg
      ? `${esc(r)} ~${Number(st.avg).toLocaleString()}만 (${st.count}/${tot})`
      : `${esc(r)} (${tot}건)`;
    return `<button type="button" class="clinic-reg-chip ${curReg===r?"active":""}" data-creg="${esc(r)}">${lbl}</button>`;
  }).join("");
  const isClinicRefreshing = !!(APP.scan?.running && APP.scan?.mode === "clinics_only");
  const refreshBtn = LOCAL_MODE
    ? `<button type="button" class="btn sm" id="btnRefreshClinics" ${APP.scan?.running ? "disabled" : ""}>${isClinicRefreshing ? "표본 갱신 중…" : "의원·로컬 표본 갱신"}</button>`
    : "";
  el.innerHTML = `<div class="clinic-banner-top">
    <div class="clinic-kpi">
      <span style="font-size:12.5px;font-weight:700;color:var(--ink)">의원·로컬 예상 연봉 평균</span>
      <span class="clinic-kpi-val">${avgTxt}</span>
      <span class="clinic-kpi-meta">${rangeTxt}</span>
    </div>
    <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap">
      <span style="font-size:11.5px;color:var(--faint)">${syncedShort ? `표본 갱신 ${esc(syncedShort)} · ` : ""}일 1회 자동 · 알림 OFF</span>
      ${refreshBtn}
    </div>
  </div>
  ${srcTxt ? `<div style="font-size:11.5px;color:var(--faint);margin-top:6px">수집처: ${esc(srcTxt)}</div>` : ""}
  ${regChips ? `<div class="clinic-reg-chips"><button type="button" class="clinic-reg-chip ${!curReg?"active":""}" data-creg="">전국 전체</button>${regChips}</div>` : ""}`;
  el.hidden = false;
  el.querySelectorAll("[data-creg]").forEach(b => b.addEventListener("click", () => {
    $("fRegion").value = b.dataset.creg;
    renderJobs();
  }));
  const btnRef = $("btnRefreshClinics");
  if (btnRef) btnRef.addEventListener("click", runClinicRefreshNow);
}

// ── 공고 지도 (대한민국 17개 시·도 + 250개 시·군·구 벡터 + 한국어 상세도로 + 마커 클러스터링) ──
var JOB_VIEW = "list", JOB_MAP_LIST = [], JOB_MAP = null, JOB_MAP_POLY = null, JOB_MAP_SGG = null, JOB_MAP_PROV_LBLS = null, JOB_MAP_SGG_LBLS = null, JOB_MAP_STREET = null, JOB_MAP_STREET_REF = null, JOB_MAP_LAYER = null, JOB_MAP_MARKERS = {}, JOB_MAP_SGG_COUNTS = {}, JOB_GEO = null, JOB_KR_GEO = null, JOB_SGG_GEO = null, JOB_MAP_LOADING = null, JOB_MAP_FIT = "", JOB_MAP_REGION = "all", JOB_MAP_MODE = "vector", JOB_MAP_SEL_KEY = "";

const KR_MAX_BOUNDS = [[32.85, 124.55], [38.75, 131.05]];
const KR_REGION_VIEWS = {
  all:         { bounds: [[33.15, 125.75], [38.45, 129.65]], label: "대한민국 전체" },
  capital:     { regions: ["서울","경기","인천"], bounds: [[37.05, 126.45], [37.90, 127.60]], label: "수도권" },
  chungcheong: { regions: ["대전","세종","충북","충남"], bounds: [[35.98, 126.35], [37.15, 128.05]], label: "충청·대전" },
  daegu:       { regions: ["대구","경북"], bounds: [[35.55, 128.05], [36.95, 129.60]], label: "대구·경북" },
  busan:       { regions: ["부산","울산","경남"], bounds: [[34.80, 127.75], [35.85, 129.50]], label: "부산·울산·경남" },
  honam:       { regions: ["광주","전북","전남"], bounds: [[34.55, 126.25], [36.08, 127.75]], label: "광주·호남" },
  gangwon:     { regions: ["강원"], bounds: [[37.05, 127.55], [38.35, 129.35]], label: "강원" },
  jeju:        { regions: ["제주"], bounds: [[33.15, 126.15], [33.58, 126.98]], label: "제주" },
};
const KR_LABEL_POS = {
  "서울":[37.56,126.98],"인천":[37.45,126.62],"경기":[37.33,127.35],"강원":[37.75,128.38],
  "충북":[36.82,127.78],"충남":[36.52,126.82],"대전":[36.35,127.38],"세종":[36.56,127.27],
  "전북":[35.72,127.15],"전남":[34.92,126.92],"광주":[35.16,126.85],"경북":[36.45,128.78],
  "대구":[35.87,128.60],"경남":[35.34,128.28],"부산":[35.18,129.08],"울산":[35.54,129.31],"제주":[33.37,126.54]
};

// 중구·동구처럼 여러 도시에 있는 이름은 시·도까지 붙여서 센다
let SGG_DUP = null;
function sggKey(region, name){ return SGG_DUP?.has(name) ? `${region} ${name}` : name; }
function sggFeatKey(f){
  const n = f?.properties?.n || "", c = f?.properties?.c;
  if (!SGG_DUP && JOB_SGG_GEO){
    const seen = new Set(); SGG_DUP = new Set();
    (JOB_SGG_GEO.features || []).forEach(x => { const k = x.properties?.n; if (seen.has(k)) SGG_DUP.add(k); seen.add(k); });
  }
  if (!n || !c || !SGG_DUP?.has(n)) return n;
  const near = Object.entries(KR_LABEL_POS).sort((a, b) => Math.hypot(a[1][0]-c[0], a[1][1]-c[1]) - Math.hypot(b[1][0]-c[0], b[1][1]-c[1]))[0];
  return `${near[0]} ${n}`;
}
function krSggStyle(hover=false, feat=null){
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const street = JOB_MAP_MODE === "street";
  const nm = feat?.properties?.n || "";
  const cnt = nm ? (JOB_MAP_SGG_COUNTS[sggFeatKey(feat)] || 0) : 0;
  if (street){
    return {
      fillColor: hover ? "#3b82f6" : "transparent",
      fillOpacity: hover ? 0.14 : 0,
      color: hover ? "#2563eb" : (dark ? "rgba(148,163,184,0.32)" : "rgba(71,85,105,0.22)"),
      weight: hover ? 1.5 : 0.65,
    };
  }
  if (dark){
    const fill = hover ? "#2b4266"
      : cnt >= 6 ? "#1e3a5f"
      : cnt >= 3 ? "#1b3152"
      : cnt >= 1 ? "#192a44"
      : "#161f30";
    return {
      fillColor: fill,
      fillOpacity: 1,
      color: hover ? "#60a5fa" : (cnt > 0 ? "#334d73" : "#24324a"),
      weight: hover ? 1.4 : 0.75,
    };
  }
  const fill = hover ? "#bfdbfe"
    : cnt >= 6 ? "#dbeafe"
    : cnt >= 3 ? "#e8f2ff"
    : cnt >= 1 ? "#f2f8ff"
    : "#ffffff";
  return {
    fillColor: fill,
    fillOpacity: 1,
    color: hover ? "#3b82f6" : (cnt > 0 ? "#b8d0ec" : "#d7e2ef"),
    weight: hover ? 1.4 : 0.75,
  };
}

function krProvOutlineStyle(){
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const street = JOB_MAP_MODE === "street";
  return {
    fill: false,
    color: street ? (dark ? "#60a5fa" : "#1d4ed8") : (dark ? "#475f85" : "#94a9c4"),
    weight: street ? 1.3 : 1.5,
    opacity: street ? 0.55 : 0.95,
    interactive: false,
  };
}

function syncMapStreetLayers(){
  if (!JOB_MAP) return;
  const dark = document.documentElement.getAttribute("data-theme") === "dark";
  const wantStreet = JOB_MAP_MODE === "street";
  if (JOB_MAP_STREET){ JOB_MAP.removeLayer(JOB_MAP_STREET); JOB_MAP_STREET = null; }
  if (JOB_MAP_STREET_REF){ JOB_MAP.removeLayer(JOB_MAP_STREET_REF); JOB_MAP_STREET_REF = null; }
  if (wantStreet){
    const baseUrl = dark
      ? "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png"
      : "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
    const attr = dark ? "&copy; OpenStreetMap &copy; CARTO" : "&copy; OpenStreetMap";
    JOB_MAP_STREET = L.tileLayer(baseUrl, { maxZoom: 18, subdomains: "abcd", attribution: attr }).addTo(JOB_MAP);
    JOB_MAP_STREET.bringToBack();
  }
  if (JOB_MAP_SGG) JOB_MAP_SGG.setStyle(f => krSggStyle(false, f));
  if (JOB_MAP_POLY) JOB_MAP_POLY.setStyle(krProvOutlineStyle());
  syncMapZoomLabels();
}

function syncMapZoomLabels(){
  if (!JOB_MAP) return;
  const z = JOB_MAP.getZoom();
  const street = JOB_MAP_MODE === "street";
  if (JOB_MAP_PROV_LBLS){
    const showProv = !street && z < 9.5;
    if (showProv && !JOB_MAP.hasLayer(JOB_MAP_PROV_LBLS)) JOB_MAP_PROV_LBLS.addTo(JOB_MAP);
    if (!showProv && JOB_MAP.hasLayer(JOB_MAP_PROV_LBLS)) JOB_MAP.removeLayer(JOB_MAP_PROV_LBLS);
  }
  if (JOB_MAP_SGG_LBLS){
    const showSgg = !street && z >= 9;
    if (showSgg && !JOB_MAP.hasLayer(JOB_MAP_SGG_LBLS)) JOB_MAP_SGG_LBLS.addTo(JOB_MAP);
    if (!showSgg && JOB_MAP.hasLayer(JOB_MAP_SGG_LBLS)) JOB_MAP.removeLayer(JOB_MAP_SGG_LBLS);
  }
  const el = $("jobMap");
  if (el) el.classList.toggle("show-pin-lbls", z >= 10);
}

function updateJobMapTheme(){
  if (typeof JOB_MAP !== "undefined" && JOB_MAP){
    syncMapStreetLayers();
  }
}

function loadMapAssets(){
  if (!JOB_MAP_LOADING){
    const loadScript = src => new Promise((ok, no) => {
      const existing = document.querySelector(`script[src="${src}"]`);
      if (existing){
        if (existing.dataset.loaded === "1"){ ok(); return; }
        existing.addEventListener("load", ok, {once:true}); existing.addEventListener("error", no, {once:true}); return;
      }
      const js = document.createElement("script"); js.src = src;
      js.onload = () => { js.dataset.loaded = "1"; ok(); };
      js.onerror = no;
      document.head.appendChild(js);
    });
    const loadCss = href => {
      if (!document.querySelector(`link[href="${href}"]`)){
        const css = document.createElement("link"); css.rel = "stylesheet"; css.href = href; document.head.appendChild(css);
      }
    };
    loadCss("./vendor/leaflet.css");
    loadCss("./vendor/MarkerCluster.css");
    JOB_MAP_LOADING = (window.L ? Promise.resolve() : loadScript("./vendor/leaflet.js"))
      .then(() => (window.L && window.L.markerClusterGroup) ? null : loadScript("./vendor/leaflet.markercluster.js").catch(() => null))
      .then(() => Promise.all([
        fetch("./geo.json", { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error("geo"); return r.json(); }),
        fetch("./kr_provinces.json", { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error("kr"); return r.json(); }),
        fetch("./kr_sigungu.json", { cache: "no-cache" }).then(r => r.ok ? r.json() : null).catch(() => null),
      ])).then(([g, kr, sgg]) => { JOB_GEO = g; JOB_KR_GEO = kr; JOB_SGG_GEO = sgg; }).catch(e => { JOB_MAP_LOADING = null; throw e; });
  }
  return JOB_MAP_LOADING;
}

// 병원 좌표가 있으면 그 자리, 없으면 시·군·구 중심에 그 지역 병원을 한 핀으로 묶는다
function mapPins(list, geo){
  const pins = new Map(); let missing = 0;
  const orgMap = geo.o || {};
  const orgNorm = new Map();
  const normGeoOrg = s => String(s || "").replace(/\([^)]*\)/g, "").replace(/\s+/g, "").replace(/대학교병원/g, "대병원");
  Object.entries(orgMap).forEach(([k, v]) => {
    orgNorm.set(k.replace(/\s+/g, ""), v);
    orgNorm.set(normGeoOrg(k), v);
  });
  list.filter(j => j.left >= 0).forEach(j => {
    const exact = orgMap[j.org] || orgNorm.get(String(j.org || "").replace(/\s+/g, "")) || orgNorm.get(normGeoOrg(j.org));
    const area = geo.p?.[j.place] || geo.p?.[j.region];
    const at = exact || area;
    if (!at || at[0] < 32.9 || at[0] > 38.75 || at[1] < 124.5 || at[1] > 131.05){ missing++; return; }
    const key = exact ? "o:" + j.org : "p:" + (j.place || j.region);
    if (!pins.has(key)) pins.set(key, { key, at, exact: !!exact, place: j.place || j.region || "", orgs: new Map(), left: 999, totalJobs: 0 });
    const pin = pins.get(key);
    if (!pin.orgs.has(j.org)) pin.orgs.set(j.org, []);
    pin.orgs.get(j.org).push(j);
    pin.region = pin.region || j.region || "";
    pin.totalJobs++;
    pin.left = Math.min(pin.left, j.left);
  });
  return { pins: [...pins.values()], missing };
}

function mapPopupHtml(pin){
  const orgs = [...pin.orgs].map(([org, jobs]) => {
    const rows = jobs.slice(0, 4).map(j => {
      const d = j.left >= 998 ? (j.left === 998 ? "상시" : "") : j.left === 0 ? "오늘 마감" : "D-" + j.left;
      return `<li><a href="${esc(safeUrl(j.url || j.site))}" target="_blank" rel="noopener">${esc(shortTitle(j))}</a>${d ? ` <b class="${j.left <= 3 ? "soon" : ""}">${d}</b>` : ""}</li>`;
    }).join("");
    const more = jobs.length > 4 ? `<li>외 ${jobs.length - 4}건</li>` : "";
    return `<div class="map-org"><strong>${esc(org)}</strong><ul>${rows}${more}</ul>
      <a class="map-naver" href="https://map.naver.com/p/search/${encodeURIComponent(org + (pin.exact ? "" : " " + pin.place))}" target="_blank" rel="noopener">네이버 지도에서 보기 &#8599;</a></div>`;
  }).join("");
  return (pin.exact ? "" : `<div class="map-approx">${esc(pin.place)} 일대 (정확한 위치 아님)</div>`) + orgs;
}

function pinInRegion(pin, regKey){
  if (!regKey || regKey === "all") return true;
  const v = KR_REGION_VIEWS[regKey], b = v?.bounds;
  if (!b) return true;
  // 네모 좌표로 가르면 옆 시·도가 섞인다. 공고에 적힌 지역이 있으면 그걸로 가른다
  if (pin.region && pin.region !== "전국") return v.regions.includes(pin.region);
  return pin.at[0] >= b[0][0] && pin.at[0] <= b[1][0] && pin.at[1] >= b[0][1] && pin.at[1] <= b[1][1];
}

function renderMapSidebar(pins){
  const body = $("mapSideList"), title = $("mapSideTitle"), cnt = $("mapSideCount");
  if (!body) return;
  const regLabel = (KR_REGION_VIEWS[JOB_MAP_REGION] || KR_REGION_VIEWS.all).label;
  const filtered = pins.filter(p => pinInRegion(p, JOB_MAP_REGION));
  const sorted = [...filtered].sort((a, b) => {
    if (a.key === JOB_MAP_SEL_KEY) return -1;
    if (b.key === JOB_MAP_SEL_KEY) return 1;
    return (a.left - b.left) || (b.totalJobs - a.totalJobs);
  });
  if (title) title.textContent = `${regLabel} 접수 중 공고`;
  if (cnt) cnt.textContent = `${filtered.length}개 위치 · ${filtered.reduce((s, p) => s + p.totalJobs, 0)}건`;
  if (!sorted.length){
    body.innerHTML = `<div class="empty" style="padding:28px 10px">${esc(regLabel)}에 해당하는 지도 공고가 없습니다.</div>`;
    return;
  }
  body.innerHTML = sorted.map(pin => {
    const orgEntries = [...pin.orgs.entries()];
    const mainOrg = orgEntries.length === 1 ? orgEntries[0][0] : `${pin.place || orgEntries[0][0]} (${orgEntries.length}개 병원)`;
    const dBadge = pin.left >= 998 ? (pin.left === 998 ? '<span class="dday muted">상시</span>' : "")
      : pin.left === 0 ? '<span class="dday today">오늘 마감</span>'
      : `<span class="dday ${pin.left <= 3 ? "soon" : ""}">D-${pin.left}</span>`;
    const jobItems = orgEntries.flatMap(([org, jobs]) => jobs.map(j => ({ org, j }))).slice(0, 4).map(({ org, j }) => {
      const lbl = orgEntries.length > 1 ? `[${org}] ${shortTitle(j)}` : shortTitle(j);
      const d = j.left >= 998 ? (j.left === 998 ? "상시" : "") : j.left === 0 ? "오늘" : "D-" + j.left;
      const dCls = j.left >= 998 ? "muted" : j.left === 0 ? "today" : j.left <= 3 ? "soon" : "";
      return `<li><a href="${esc(safeUrl(j.url || j.site))}" target="_blank" rel="noopener" title="${esc(lbl)}">${esc(lbl)}</a>${d ? `<span class="dday ${dCls}" style="font-size:10.5px;padding:1px 6px">${d}</span>` : ""}</li>`;
    }).join("");
    const extraCnt = Math.max(0, pin.totalJobs - 4);
    const naverQ = orgEntries.length === 1 ? (orgEntries[0][0] + (pin.exact ? "" : " " + pin.place)) : (pin.place + " 병원");
    return `<div class="map-card ${pin.key === JOB_MAP_SEL_KEY ? "is-sel" : ""}" data-mkey="${esc(pin.key)}" data-lat="${pin.at[0]}" data-lng="${pin.at[1]}">
      <div class="map-card-top">
        <span class="map-card-org">${esc(mainOrg)}</span>
        ${dBadge}
      </div>
      <ul class="map-card-jobs">${jobItems}${extraCnt ? `<li style="color:var(--faint);font-size:11px">외 ${extraCnt}건 더 있음</li>` : ""}</ul>
      <div class="map-card-foot">
        <span class="map-card-place">${esc(pin.place)}${pin.exact ? "" : " · 대략 위치"}</span>
        <a class="map-naver" href="https://map.naver.com/p/search/${encodeURIComponent(naverQ)}" target="_blank" rel="noopener" onclick="event.stopPropagation()">네이버 지도 &#8599;</a>
      </div>
    </div>`;
  }).join("");
  body.querySelectorAll("[data-mkey]").forEach(el => el.addEventListener("click", () => {
    JOB_MAP_SEL_KEY = el.dataset.mkey;
    const lat = Number(el.dataset.lat), lng = Number(el.dataset.lng);
    if (JOB_MAP && isFinite(lat) && isFinite(lng)){
      const mk = JOB_MAP_MARKERS[JOB_MAP_SEL_KEY];
      if (mk && JOB_MAP_LAYER && typeof JOB_MAP_LAYER.zoomToShowLayer === "function"){
        JOB_MAP_LAYER.zoomToShowLayer(mk, () => {
          JOB_MAP.setView([lat, lng], Math.max(JOB_MAP.getZoom(), 13), { animate: true });
          mk.openPopup();
        });
      } else {
        JOB_MAP.setView([lat, lng], Math.max(JOB_MAP.getZoom(), 12.5), { animate: true });
        if (mk) mk.openPopup();
      }
    }
    body.querySelectorAll(".map-card").forEach(c => c.classList.toggle("is-sel", c.dataset.mkey === JOB_MAP_SEL_KEY));
  }));
}

function drawJobMap(){
  if (JOB_VIEW !== "map" || !window.L || !JOB_GEO || !JOB_KR_GEO) return;
  if (!JOB_MAP){
    JOB_MAP = L.map("jobMap", {
      preferCanvas: false,
      maxBounds: KR_MAX_BOUNDS,
      maxBoundsViscosity: 1.0,
      minZoom: 6.5,
      maxZoom: 18,
      zoomSnap: 0.5,
      attributionControl: true,
    });
    JOB_MAP.attributionControl.setPrefix("대한민국 시·군·구 행정경계");
    const polyGeo = JOB_SGG_GEO || JOB_KR_GEO;
    JOB_MAP_SGG = L.geoJSON(polyGeo, {
      style: f => krSggStyle(false, f),
      onEachFeature: (feat, layer) => {
        const nm = feat.properties?.n || feat.properties?.short || feat.properties?.name || "";
        if (nm) layer.bindTooltip(() => {
          const c = JOB_MAP_SGG_COUNTS[sggFeatKey(feat)] || 0;
          return c ? `${esc(nm)} · 공고 ${c}건` : esc(nm);
        }, { sticky: true, direction: "top", opacity: 0.9 });
        layer.on("mouseover", () => layer.setStyle(krSggStyle(true, feat)));
        layer.on("mouseout", () => layer.setStyle(krSggStyle(false, feat)));
        layer.on("click", () => {
          JOB_MAP.fitBounds(layer.getBounds(), { padding: [26, 26], maxZoom: 13, animate: true });
        });
      },
    }).addTo(JOB_MAP);
    JOB_MAP_POLY = L.geoJSON(JOB_KR_GEO, { style: krProvOutlineStyle }).addTo(JOB_MAP);

    JOB_MAP_PROV_LBLS = L.layerGroup();
    Object.entries(KR_LABEL_POS).forEach(([short, pos]) => {
      L.marker(pos, {
        interactive: false,
        icon: L.divIcon({ className: "kr-prov-lbl", html: esc(short), iconSize: [32, 16], iconAnchor: [16, 8] }),
      }).addTo(JOB_MAP_PROV_LBLS);
    });
    JOB_MAP_SGG_LBLS = L.layerGroup();
    JOB_MAP_LAYER = (typeof L.markerClusterGroup === "function")
      ? L.markerClusterGroup({
          maxClusterRadius: 42,
          spiderfyOnMaxZoom: true,
          showCoverageOnHover: false,
          zoomToBoundsOnClick: true,
          iconCreateFunction: cluster => {
            const kids = cluster.getAllChildMarkers();
            let total = 0, hasSoon = false;
            kids.forEach(m => { total += (m.options._jobCnt || 1); if (m.options._isSoon) hasSoon = true; });
            const sz = total >= 20 ? 38 : total >= 10 ? 34 : 30;
            return L.divIcon({
              className: "",
              html: `<div class="kr-cluster${hasSoon ? " is-soon" : ""}" style="width:${sz}px;height:${sz}px">${total}</div>`,
              iconSize: [sz, sz],
              iconAnchor: [sz / 2, sz / 2],
            });
          },
        }).addTo(JOB_MAP)
      : L.layerGroup().addTo(JOB_MAP);
    JOB_MAP.on("zoomend", syncMapZoomLabels);
    JOB_MAP.fitBounds(KR_REGION_VIEWS.all.bounds, { padding: [14, 14], animate: false });
    syncMapStreetLayers();
  }
  JOB_MAP.invalidateSize();
  JOB_MAP_LAYER.clearLayers();
  JOB_MAP_MARKERS = {};
  const { pins, missing } = mapPins(JOB_MAP_LIST, JOB_GEO);

  // 시군구별 공고 밀도 집계 → 벡터 코로플레스 음영 & 라벨 강조 갱신
  const sggCounts = {};
  sggFeatKey(null);
  JOB_MAP_LIST.filter(j => j.left >= 0).forEach(j => {
    const parts = String(j.place || "").trim().split(/\s+/);
    const sgg = parts.length >= 2 ? parts[1] : "";
    if (sgg){
      const key = sggKey(parts[0], sgg);
      sggCounts[key] = (sggCounts[key] || 0) + 1;
      if (!/[시군구]$/.test(sgg)){
        sggCounts[sgg + "시"] = (sggCounts[sgg + "시"] || 0) + 1;
        const gun = sggKey(parts[0], sgg + "군");
        sggCounts[gun] = (sggCounts[gun] || 0) + 1;
      }
    }
  });
  JOB_MAP_SGG_COUNTS = sggCounts;
  if (JOB_MAP_SGG) JOB_MAP_SGG.setStyle(f => krSggStyle(false, f));
  if (JOB_MAP_SGG_LBLS && JOB_SGG_GEO){
    JOB_MAP_SGG_LBLS.clearLayers();
    (JOB_SGG_GEO.features || []).forEach(f => {
      const nm = f.properties?.n || "", c = f.properties?.c;
      if (!nm || !c) return;
      const cnt = sggCounts[sggFeatKey(f)] || 0;
      L.marker(c, {
        interactive: false,
        icon: L.divIcon({
          className: `kr-sgg-lbl${cnt ? " has-jobs" : ""}`,
          html: cnt ? `${esc(nm)} (${cnt})` : esc(nm),
          iconSize: [72, 14],
          iconAnchor: [36, 7],
        }),
      }).addTo(JOB_MAP_SGG_LBLS);
    });
  }

  pins.sort((a, b) => b.left - a.left).forEach(pin => {
    const isSoon = pin.left <= 3;
    const sz = pin.totalJobs > 1 ? Math.min(22 + pin.totalJobs * 1.5, 30) : 16;
    const cls = `kr-pin ${isSoon ? "is-soon" : "is-norm"}${pin.exact ? "" : " is-approx"}`;
    const firstOrg = [...pin.orgs.keys()][0] || "";
    const pinLbl = pin.orgs.size > 1
      ? `${pin.place || firstOrg} (${pin.orgs.size}곳)`
      : firstOrg.replace(/^가톨릭대학교\s*|^연세대학교\s*|^성균관대학교\s*|^고려대학교\s*|^순천향대학교\s*|^한림대학교|^인제대학교\s*|^경상북도\s*|^경기도의료원\s*|^서울특별시\s*/,"");
    const icon = L.divIcon({
      className: "",
      html: `<div class="${cls}" style="width:${sz}px;height:${sz}px;position:relative">${pin.totalJobs > 1 ? pin.totalJobs : ""}<span class="kr-pin-lbl">${esc(pinLbl)}</span></div>`,
      iconSize: [sz, sz],
      iconAnchor: [sz / 2, sz / 2],
    });
    const mk = L.marker(pin.at, { icon, _jobCnt: pin.totalJobs, _isSoon: isSoon })
      .bindPopup(mapPopupHtml(pin), { maxWidth: 300, maxHeight: 280 })
      .bindTooltip(pin.orgs.size > 1 ? `${esc(pin.place)} (${pin.orgs.size}곳 · ${pin.totalJobs}건)` : esc(firstOrg), { direction: "top", offset: [0, -sz / 2] })
      .addTo(JOB_MAP_LAYER);
    mk.on("click", () => {
      JOB_MAP_SEL_KEY = pin.key;
      renderMapSidebar(pins);
    });
    JOB_MAP_MARKERS[pin.key] = mk;
  });
  renderMapSidebar(pins);
  $("jobMapNote").textContent = `대한민국 시·군·구 고정 · 확대 시 구·시/병원명 표시 · '상세도로'로 도로·지하철 확인${missing ? ` · 좌표 미확인 ${missing}건 제외` : ""}`;
  const sig = JOB_MAP_REGION + "|" + pins.length;
  if (sig !== JOB_MAP_FIT){
    JOB_MAP_FIT = sig;
    const rv = KR_REGION_VIEWS[JOB_MAP_REGION] || KR_REGION_VIEWS.all;
    JOB_MAP.fitBounds(rv.bounds, { padding: [14, 14], maxZoom: 12, animate: false });
  }
}

function applyJobView(){
  const map = JOB_VIEW === "map";
  $("jobMapWrap").hidden = !map;
  $("jobListShell").hidden = map;
  if (map){ $("ongoingFold").hidden = true; drawJobMap(); }
}

// 2-6: 지난번 방문 이후 새 공고 판별용 시각 (기기별)
const LAST_VISIT_KEY = "radLastSeenAt";
let PREV_VISIT_AT = "";
try { PREV_VISIT_AT = localStorage.getItem(LAST_VISIT_KEY) || ""; } catch (e) {}
function markVisitNow(){
  try {
    const now = new Date(Date.now() + 9 * 3600000).toISOString().slice(0, 16).replace("T", " ");
    localStorage.setItem(LAST_VISIT_KEY, now);
  } catch (e) {}
}
function isNewSinceVisit(j){
  if (!PREV_VISIT_AT || !j?.first_seen) return false;
  return String(j.first_seen) > PREV_VISIT_AT;
}
function jobEligibilityScore(j){
  let pen = 0;
  if (ELIG[j.id]?.block) pen += 100;
  if (needsCondition(j)) pen += 40;
  if (gradNo(j)) pen += 30;
  return pen;
}
function jobDateCertChips(j, profArg, toeicInfoArg){
  const prof = profArg !== undefined ? profArg : ((typeof loadSimProfile === "function") ? loadSimProfile() : null);
  if (!prof) return "";
  let out = "";
  const ti = toeicInfoArg !== undefined ? toeicInfoArg : ((typeof toeicExpiryInfo === "function") ? toeicExpiryInfo(prof.toeic_date) : null);
  const intel = findHospitalIntel(j.org)?.data;
  const needsToeic = !!(intel?.apply_meta?.toeic && /\d{3}/.test(intel.apply_meta.toeic));
  if (ti && needsToeic){
    const dl = j.deadline && j.deadline < "2090" ? j.deadline.slice(0, 10) : "";
    if (ti.expired || (dl && ti.expStr < dl)) out += `<span class="emp-chip" style="border-color:var(--danger);color:var(--danger)">토익 만료</span>`;
    else if (ti.soon) out += `<span class="emp-chip" style="border-color:var(--amber-line);color:var(--amber)">토익 만료 예정</span>`;
  }
  return out;
}
function warnConflictIfAny(orgName){
  if (typeof PREP_CONFLICT_GROUPS === "undefined" || !orgName) return;
  const k = normOrgKey(orgName);
  const hitGroup = PREP_CONFLICT_GROUPS.find(g => g.members.some(m => normOrgKey(m) === k));
  if (!hitGroup) return;
  const apps = typeof loadApps === "function" ? loadApps() : {};
  const activeOther = Object.values(apps).find(r => r && !r.del && normOrgKey(r.org) !== k && hitGroup.members.some(m => normOrgKey(m) === normOrgKey(r.org)) && !/탈락|미응시/.test(apProgress(r)));
  if (activeOther){
    toast(`⚠ 중복지원 주의 (${hitGroup.group}): 이미 '${activeOther.org}' 지원/예정 중 — ${hitGroup.rule}`, "err");
  }
}

// F8: 폰·웹에서 잘못된/이미 마감된 공고 로컬 숨기기
const HIDDEN_JOBS_KEY = "radHiddenJobs";
function loadHiddenJobs(){ try { const a = JSON.parse(localStorage.getItem(HIDDEN_JOBS_KEY) || "[]"); return new Set(Array.isArray(a) ? a : []); } catch (e) { return new Set(); } }
function hideJobLocally(id){
  const s = loadHiddenJobs(); s.add(id);
  try { localStorage.setItem(HIDDEN_JOBS_KEY, JSON.stringify([...s].slice(-500))); } catch (e) {}
}
// D9·B12: 오늘 마감 공고의 시각 판정 (이미 지남 / 3시간 이내 남음)
function deadlineClockStatus(j, hm){
  if (j.left !== 0 || !hm || !/^\d{1,2}:\d{2}$/.test(hm)) return null;
  const [hh, mm] = hm.split(":").map(Number);
  const nowKst = new Date(Date.now() + 9 * 3600000);
  const curMin = nowKst.getUTCHours() * 60 + nowKst.getUTCMinutes();
  const targetMin = hh * 60 + mm;
  const diff = targetMin - curMin;
  if (diff <= 0) return { passed: true, hm, label: `마감(${hm} 지남)` };
  if (diff <= 180) return { passed: false, soon: true, hm, label: diff >= 60 ? `${Math.ceil(diff / 60)}시간 남음` : `${diff}분 남음` };
  return { passed: false, soon: false, hm, label: "" };
}
// D3: 사이트 간 동일 공고 정규화 키 (병원명+핵심제목+마감일)
function normCrossSiteTitle(field, org){
  let s = String(field || "").toLowerCase();
  const ok = normOrgKey(org);
  s = s.replace(/\[[^\]]*(?:정규|계약|기간|임시|신입|경력|채용|모집|서울|경기|인천|부산|대구|광주|대전|울산)[^\]]*\]/g, " ");
  s = s.replace(/\([^\)]*(?:정규|계약|기간|임시|신입|경력|전환|대체)[^\)]*\)/g, " ");
  s = s.replace(/[^가-힣a-z0-9]/g, "");
  if (ok && s.startsWith(ok)) s = s.slice(ok.length);
  return s.slice(0, 28);
}

function jobClosingHm(j){
  const m = String(j.note || "").match(/(\d{1,2}:\d{2})\s*마감/);
  if (m) return m[1];
  return ELIG[j.id]?.time || extractTitleClosingHm(j.field) || "";
}
function renderJobs(){
  const q = $("q").value.trim().toLowerCase();
  const reg = $("fRegion").value;
  const typ = $("fType").value;
  const hide = !STAR_ONLY;
  const sort = $("sort").value;

  let list = (APP.docs.jobs || []).map(j => {
    const rawLeft = dleft(j);
    const hm = jobClosingHm(j);
    const clk = deadlineClockStatus({ left: rawLeft }, hm);
    return { ...j, left: clk?.passed ? -1 : rawLeft };
  });
  const alba = JOB_KIND === "alba";
  $("albaCnt").textContent = list.filter(j => j.left >= 0 && isAlba(j)).length;
  $("onlyWkWrap").hidden = !alba;
  // '전체'이거나 의원·로컬을 골랐으면 위쪽 숫자에도 의원을 함께 센다. 병원 등급만 골랐을 때는 병원만 센다
  const withClinics = JOB_TIERS.size === 0 || JOB_TIERS.has("의원·로컬");
  const openHospList = list.filter(j => j.left >= 0 && (withClinics || j.tier !== "의원·로컬") && !isAlba(j));
  const newSinceCnt = PREV_VISIT_AT ? openHospList.filter(isNewSinceVisit).length : 0;
  if ($("onlyNewWrap")) $("onlyNewWrap").hidden = newSinceCnt === 0;
  if (newSinceCnt === 0 && $("onlyNew")) $("onlyNew").checked = false;  // 칸이 숨으면 끌 수 없으니 같이 끈다
  if ($("newSinceCnt")) $("newSinceCnt").textContent = newSinceCnt;
  const favSet = new Set((typeof loadFavHospitals === "function" ? loadFavHospitals() : []).map(normOrgKey));
  if ($("onlyFavWrap")) $("onlyFavWrap").hidden = favSet.size === 0;
  if (favSet.size === 0 && $("onlyFav")) $("onlyFav").checked = false;
  const soonCount = openHospList.filter(j => j.left <= 3).length;
  $("sOpen").textContent = openHospList.length + "건";
  $("sOpenSub").textContent = soonCount > 0 ? `3일내 마감 ${soonCount}건` : "접수 중";
  $("sOpenSub").classList.toggle("soon-alert", soonCount > 0);
  $("bJobs").textContent = openHospList.length;
  if ($("mOpen")) $("mOpen").textContent = openHospList.length + "건";
  if ($("mSoon")) $("mSoon").textContent = soonCount + "건";
  if ($("mStarBtn")) $("mStarBtn").setAttribute("aria-pressed", String(STAR_ONLY));
  $("cStar").setAttribute("aria-pressed", String(STAR_ONLY));
  updateMobFilterCount();

  renderClinicBanner(JOB_TIERS.has("의원·로컬"));

  const hiddenJobs = loadHiddenJobs();
  list = list.filter(j => {
    const bm = getBookmark(j.id);
    if (!STAR_ONLY && hiddenJobs.has(j.id)) return false;
    if (STAR_ONLY && !isPlanned(bm)) return false;
    if (hide && j.left < 0) return false;
    if (!STAR_ONLY && isAlba(j) !== alba) return false;
    if (alba && $("onlyWk").checked && !weekendDays(j)) return false;
    // 알바는 의원이 대부분이라 병원 종류 선택과 상관없이 모두 보인다. 아무 등급도 안 고르면('전체') 의원·로컬까지 모두 보인다
    if (!STAR_ONLY && !alba && JOB_TIERS.size > 0 && !tierOn(j.tier)) return false;
    if (reg && j.region !== reg) return false;
    if (!alba && typ){
      const g = typeGroup(j);
      // '정규직'은 형태가 안 적힌 공고도 함께 보여 준다 (대형병원 공채는 제목에 형태가 없는 경우가 많다)
      if (g === BOTH_EMP ? typ === "대체" : typ === "정규직" ? !(g === "정규직" || g === "미확인") : typ === "정규직!" ? g !== "정규직" : g !== typ) return false;
    }
    if ($("fBlind").value && !blindMatch(findHospitalIntel(j.org)?.data, $("fBlind").value)) return false;
    if ($("fMod")?.value && !modMatch(findHospitalIntel(j.org)?.data, $("fMod").value)) return false;
    if ($("hideCond").checked && needsCondition(j)) return false;
    if ($("onlyNew")?.checked && !isNewSinceVisit(j)) return false;
    if ($("onlyFav")?.checked && !favSet.has(normOrgKey(j.org))) return false;
    if (q){
      const hay = `${j.org} ${j.field} ${j.place} ${deptLabel(j.dept)} ${j.type} ${j.salary||""} ${(j.specs||[]).join(" ")} ${j.note||""} ${ELIG[j.id]?.info||""} ${bm.memo||""} ${bm.stage||""}`.toLowerCase();
      if (!textHit(hay, q)) return false;
    }
    return true;
  });

  // D3: Deduplicate identical (hospital, normalized title, deadline) postings across sites
  const dedupMap = new Map();
  list.forEach(j => {
    const key = `${normOrgKey(j.org)}|${normCrossSiteTitle(j.field, j.org) || String(j.field||"").trim().replace(/\s+/g," ")}|${j.deadline||""}`;
    const prev = dedupMap.get(key);
    if (!prev){
      dedupMap.set(key, { ...j, dupCount: 1 });
    } else {
      const prevBm = isBookmarked(getBookmark(prev.id));
      const curBm = isBookmarked(getBookmark(j.id));
      const preferCur = (curBm && !prevBm) || (!prevBm && sourceRank(j) < sourceRank(prev));
      const winner = preferCur ? { ...j } : { ...prev };
      const loser = preferCur ? prev : j;
      mergeEligEntry(winner.id, loser.id);
      winner.dupCount = (prev.dupCount || 1) + 1;
      dedupMap.set(key, winner);
    }
  });
  list = [...dedupMap.values()];

  drawDeptChips($("onlyGrad").checked ? list.filter(gradOk) : list);
  if (DEPT) list = list.filter(j => (j.dept||"기타") === DEPT);
  const gradMatchList = list.filter(gradOk);
  if ($("gradOkCnt")) $("gradOkCnt").textContent = gradMatchList.length;
  if ($("onlyGrad").checked) list = gradMatchList;

  const simProf = (typeof loadSimProfile === "function") ? loadSimProfile() : null;
  const simToeicInfo = (simProf && typeof toeicExpiryInfo === "function") ? toeicExpiryInfo(simProf.toeic_date) : null;
  const liveMap = apLiveMap();
  const liveByOrgDue = new Map();
  Object.values(liveMap).forEach(r => {
    if (r && !r.del && r.org && r.due) liveByOrgDue.set(normOrgKey(r.org) + "|" + r.due, r);
  });

  list.sort((a,b) => {
    const ac = a.left < 0 ? 1 : 0, bc = b.left < 0 ? 1 : 0;
    if (ac !== bc) return ac - bc;
    const as = isBookmarked(getBookmark(a.id)) ? 0 : 1;
    const bs = isBookmarked(getBookmark(b.id)) ? 0 : 1;
    if (as !== bs) return as - bs;
    if (as === 0 && bs === 0){
      if (deadlineBucket(a) !== deadlineBucket(b)) return deadlineBucket(a) - deadlineBucket(b);
      if (a.left !== b.left) return a.left - b.left;
      if (tierOrder(a.tier) !== tierOrder(b.tier)) return tierOrder(a.tier) - tierOrder(b.tier);
      return a.org.localeCompare(b.org, "ko");
    }
    const af = favSet.has(normOrgKey(a.org)) ? 0 : 1;
    const bf = favSet.has(normOrgKey(b.org)) ? 0 : 1;
    if (af !== bf) return af - bf;
    if (sort === "eligible"){
      const ea = jobEligibilityScore(a), eb = jobEligibilityScore(b);
      if (ea !== eb) return ea - eb;
      if (deadlineBucket(a) !== deadlineBucket(b)) return deadlineBucket(a) - deadlineBucket(b);
      return a.left - b.left;
    }
    if (sort === "salary"){
      const sa = Number(a.salary_est||0), sb = Number(b.salary_est||0);
      if (sa !== sb) return sb - sa;
      return a.left - b.left;
    }
    if (sort === "org") return a.org.localeCompare(b.org, "ko");
    if (sort === "seen") return (b.first_seen||"").localeCompare(a.first_seen||"");
    if (sort === "deadline"){
      if (deadlineBucket(a) !== deadlineBucket(b)) return deadlineBucket(a) - deadlineBucket(b);
      if (a.left !== b.left) return a.left - b.left;
      return tierOrder(a.tier) - tierOrder(b.tier);
    }
    if (tierOrder(a.tier) !== tierOrder(b.tier)) return tierOrder(a.tier) - tierOrder(b.tier);
    if (deadlineBucket(a) !== deadlineBucket(b)) return deadlineBucket(a) - deadlineBucket(b);
    if (sourceRank(a) !== sourceRank(b)) return sourceRank(a) - sourceRank(b);
    if (a.left !== b.left) return a.left - b.left;
    return a.org.localeCompare(b.org, "ko");
  });

  // 제목에 '상시공고'라고 적힌 글은 마감일이 있어도 상시 쪽에 둔다 (마감일 표시는 유지)
  // 단, 알바 탭에서는 상시 공고를 따로 접지 않고 전체를 한 번에 표시한다
  const isRolling = j => isOngoing(j) || /상시\s*(?:공고|채용|모집)/.test(j.field || "");
  const mainList = alba ? list : list.filter(j => isBookmarked(getBookmark(j.id)) || !isRolling(j));
  const ongoingList = alba ? [] : list.filter(j => !isBookmarked(getBookmark(j.id)) && isRolling(j));
  const grouped = sort === "tier";
  const jobById = {};

  function buildJobRowsHtml(items, useTierGroup){
    const tierCounts = {};
    if (useTierGroup) items.forEach(j => {
      const gk = isBookmarked(getBookmark(j.id)) ? "__STAR__" : j.tier;
      tierCounts[gk] = (tierCounts[gk]||0) + 1;
    });
    let lastTier = null;
    const rows = [];
    items.forEach(j => {
      jobById[j.id] = j;
      const tm = tierMeta(j.tier);
      const bm = getBookmark(j.id);
      const gk = isBookmarked(bm) ? "__STAR__" : j.tier;
      if (useTierGroup && gk !== lastTier){
        lastTier = gk;
        if (gk === "__STAR__"){
          rows.push(
            `<tr class="tier-group t1"><td colspan="5"><div class="tg-inner"><span class="tg-dot"></span><span class="tg-title">★ 지원 예정 · 지원한 공고</span><span class="tg-count">${tierCounts[gk]}건</span><span class="tg-desc">마감 임박순 우선 표시</span></div></td></tr>`
          );
        } else {
          rows.push(
            `<tr class="tier-group ${tm.cls}"><td colspan="5"><div class="tg-inner"><span class="tg-dot"></span><span class="tg-title">${esc(TIER_LABELS[j.tier] || j.tier)}</span><span class="tg-count">${tierCounts[gk]}건</span><span class="tg-desc">${tm.desc}</span></div></td></tr>`
          );
        }
      }

      const timeMatch = String(j.note || "").match(/(\d{1,2}:\d{2}) 마감/);
      const el = ELIG[j.id];
      const hmRaw = timeMatch ? timeMatch[1] : (el?.time || "");
      const clk = deadlineClockStatus(j, hmRaw);
      let badge = "";
      if (j.left < 0) badge = '<span class="dday closed">마감</span>';
      else if (clk?.passed) badge = `<span class="dday closed">${esc(clk.label)}</span>`;
      else if (clk?.soon) badge = `<span class="dday today">${esc(clk.label)}</span>`;
      else if (j.left === 998) badge = '<span class="dday muted">상시</span>';
      else if (j.left === 999) badge = "";
      else if (j.left === 0) badge = '<span class="dday today">오늘 마감</span>';
      else badge = `<span class="dday ${j.left<=3?"soon":""}">D-${j.left}</span>`;

      const metaParts = (j.dept && j.dept !== "기타") ? [j.dept] : [];
      if (j.sub && !["신입","경력","정규직전환형"].includes(j.sub) && !j.sub.includes("대체")) metaParts.push(j.sub);
      if (j.dupCount > 1) metaParts.push(`동일 공고 ${j.dupCount}건 통합`);
      const ek = empKind(j);
      const regChip = ek ? `<span class="emp-chip ${ek[1]}">${esc(ek[0])}</span>`
        : ELIG[j.id]?.gv ? `<span class="emp-chip none" title="공고 원문에 정규직·계약직 표시가 없어요. 병원에 물어보세요">고용형태 안 적힘</span>`
        : `<span class="emp-chip none" title="공고 원문에서 고용형태를 읽지 못했어요. 공고를 열어 확인해 주세요">고용형태 확인 필요</span>`;
      const salBadge = j.tier !== "의원·로컬" ? ""
        : j.salary ? `<span class="sal-badge">${esc(j.salary)}</span>` : '<span class="sal-badge muted">급여 협의</span>';
      const newBadge = isNewJob(j) ? '<span class="badge-new">NEW</span>' : "";
      const nameTier = `<span class="tier-micro ${tm.cls}">${esc(j.tier)}</span>`;
      // 키워드는 박스 대신 점 나열에 합침 (부서명 등과 겹치면 생략)
      displaySpecs(j).forEach(k => {
        if (!metaParts.join(" ").toLowerCase().includes(String(k).toLowerCase())) metaParts.push(k);
      });
      // 지원 현황에 기록이 있으면 그 진행 상황(서류 결과 대기·서류 합격 등)을 그대로 보여준다
      const dueKey = apDue(j);
      const apRec = liveMap["j:" + j.id] || (dueKey ? liveByOrgDue.get(normOrgKey(j.org) + "|" + dueKey) : null);
      const apTxt = apRec && !apRec.del && !apBlank(apRec) ? apProgress(apRec) : "";
      const stTxt = apTxt || (stageOf(bm) === "지원예정" ? "지원 예정" : stageOf(bm) === "지원완료" ? "서류 결과 대기" : "");
      const stCls = apTxt ? (/탈락|미응시/.test(apTxt) ? "s-drop" : /합격/.test(apTxt) ? "s-pass" : "s-applied") : stageClass(stageOf(bm));
      const stagePill = stTxt
        ? `<button type="button" class="stage-pill ${stCls}" data-bm-open="${esc(j.id)}">${esc(stTxt)}</button>`
        : "";
      const intelMatch = findHospitalIntel(j.org);
      const orgNameHtml = intelMatch
        ? `<button type="button" class="org-name-btn" data-intel-hosp="${esc(intelMatch.name)}" title="병원 상세 보기"><span class="org-name-txt">${esc(j.org)}</span><span class="mob-chev" aria-hidden="true">›</span></button>`
        : `<div class="org-name"><span class="org-name-txt">${esc(j.org)}</span></div>`;
      const memoPreview = bm.memo ? `<div class="bm-memo-preview">${esc(bm.memo)}</div>` : "";

      const canCal = /^20\d{2}-\d{2}-\d{2}$/.test(j.deadline || "") && !isOngoing(j);
      const calTitle = LOCAL_MODE ? "Apple 캘린더에 마감일 추가" : "캘린더 일정(.ics) 다운로드";
      const calBtn = canCal
        ? `<button type="button" class="icon-act" data-cal-id="${esc(j.id)}" title="${calTitle}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg><span class="icon-lbl">달력</span></button>` : "";
      const memoBtn = `<button type="button" class="icon-act" data-bm-open="${esc(j.id)}" title="지원 상태 · 메모 기록"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/></svg><span class="icon-lbl">메모</span></button>`;

      const starSvg = bm.starred
        ? '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="1.8"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>'
        : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>';

      const roll = !!el?.roll || /채용\s*시\s*마감/.test(j.note || "");
      const clockText = timeMatch ? timeMatch[0]
        : el?.time ? `${el.time} 마감${el.time_site ? " (사이트 기준)" : ""}` : "";
      const dlTime = roll ? (clockText ? `${clockText} · 채용 시 조기마감` : "채용 시 마감 (일찍 닫힐 수 있음)")
        : clockText || (el?.tv && /^20[0-8]\d-/.test(j.deadline || "") ? "시각 미기재" : "");
      const dlSrc = j.left !== 999 ? dateSourceMeta(j) : null;
      // 수집 출처·'채용시 마감'(마감일 칸에 이미 표시)은 숨기고 나머지 메모만 보여준다
      const noteText = String(j.note || "").split("·").map(x => x.trim())
        .filter(x => x && !/수집$/.test(x) && x !== "채용시 마감" && !/^(?:계약직|정규직|비정규직|기간제)$/.test(x) && !/^\d{1,2}:\d{2} 마감$/.test(x)).join(" · ");

      const condTxt = condText(ELIG[j.id]);
      rows.push(`<tr class="job-row ${j.left<0?"is-closed":""} ${j.left===0?"is-today":""}">
        <td class="col-org">
          <div class="org-row">
            <button type="button" class="star-btn ${bm.starred?"on":""}" data-star-id="${esc(j.id)}" title="별표하면 지원 예정에 담겨요" aria-label="지원 예정 별표">${starSvg}</button>
            <div style="min-width:0">
              <div class="org-head">${orgNameHtml}${nameTier}</div>
              <div class="org-sub">${stagePill}</div>
            </div>
          </div>
        </td>
        <td class="col-title">
          <div class="job-title" title="${esc(j.field)}">${esc(shortTitle(j))}${newBadge}${isNewSinceVisit(j) && !newBadge ? '<span class="badge-new">새</span>' : ""}</div>
          <div class="job-meta">${regChip}${gradOk(j) ? '<span class="emp-chip grad">졸예 가능</span>' : ""}${jobSpecFitBadge(j, simProf)}${jobDateCertChips(j, simProf, simToeicInfo)}${salBadge}<span>${esc(metaParts.join(" · "))}</span></div>
          ${ELIG[j.id]?.block ? `<div class="job-req">지원 제한: ${esc(ELIG[j.id].req)}</div>` : condTxt ? `<div class="job-cond">조건: ${esc(condTxt)}</div>` : ""}
          ${noteText ? `<div class="job-note">${esc(noteText)}</div>` : ""}
          ${memoPreview}
        </td>
        <td class="col-place"><span class="place-txt">${esc(j.place || j.region)}</span></td>
        <td class="col-dl">
          <div class="dl-main"><span>${fmtDate(j)}</span>${badge}</div>
          ${dlTime ? `<div class="dl-time">${esc(dlTime)}</div>` : ""}
          ${dlSrc ? `<div class="dl-src ${dlSrc.cls}" title="${esc(dlSrc.tip)}">${esc(dlSrc.label)}</div>` : ""}
        </td>
        <td class="links col-links">
          <div class="link-stack">
            <div class="link-btn-row">
              ${calBtn}${memoBtn}
              <a class="link-primary" href="${esc(safeUrl(j.url||j.site))}" target="_blank" rel="noopener">공고 &#8599;</a>
            </div>
            ${j.site && j.site !== j.url ? `<a class="link-sub" href="${esc(safeUrl(j.site))}" target="_blank" rel="noopener">채용사이트</a>` : ""}
          </div>
        </td>
      </tr>`);

      if (OPEN_DRAWER_ID === j.id){
        const opts = STAGES.map(s => `<option value="${esc(s)}" ${stageOf(bm)===s?"selected":""}>${s === "지원예정" ? "지원 예정 (★)" : s === "지원완료" ? "지원함" : "상태 없음 (별표 해제)"}</option>`).join("");
        const dismissBtn = LOCAL_MODE
          ? `<button type="button" class="btn sm danger-ghost" data-bm-dismiss="${esc(j.id)}" title="채용사이트에서 이미 마감·삭제된 공고라면 바로 숨깁니다">이미 마감됨</button>`
          : `<button type="button" class="btn sm danger-ghost" data-bm-hide="${esc(j.id)}" title="이 기기 목록에서 공고를 숨깁니다">공고 숨기기</button>`;
        rows.push(`<tr class="bm-drawer"><td colspan="5">
          <div class="bm-bar">
            <select class="input" id="bmStage_${esc(j.id)}">${opts}</select>
            <input type="text" class="input" id="bmMemo_${esc(j.id)}" value="${esc(bm.memo||"")}" placeholder="메모 (예: 자소서 12/22까지, 면접 일정 등)">
            <button type="button" class="btn sm primary" data-bm-save="${esc(j.id)}">저장</button>
            ${dismissBtn}
            <button type="button" class="btn sm" data-bm-close="1">닫기</button>
          </div>
        </td></tr>`);
      }
    });
    return rows.join("");
  }

  JOB_MAP_LIST = list;
  // 목록을 다시 그려도 적고 있던 메모·상태는 남긴다
  const draftIds = OPEN_DRAWER_ID ? ["bmStage_" + OPEN_DRAWER_ID, "bmMemo_" + OPEN_DRAWER_ID] : [];
  const draft = draftIds.map(id => { const el = $(id); return el ? { id, v: el.value, focus: document.activeElement === el, at: el.selectionStart } : null; }).filter(Boolean);
  $("rows").innerHTML = buildJobRowsHtml(mainList, grouped);
  $("emptyJobs").textContent = STAR_ONLY
    ? (q ? "별표한 공고 중에 검색어와 맞는 것이 없습니다." : "별표(★)한 지원 예정 공고나 지원한 공고가 없습니다.")
    : (ongoingList.length > 0 ? "마감일이 지정된 공고가 없습니다. 아래 상시 채용 공고를 확인하세요." : "조건에 맞는 접수 중 공고가 없습니다.");
  $("emptyJobs").hidden = mainList.length > 0;
  // 필터 때문에 아무것도 안 보일 때 한 번에 풀 수 있게
  if (!STAR_ONLY && !ongoingList.length && !mainList.length && APP.docs.jobs?.length){
    $("emptyJobs").insertAdjacentHTML("beforeend", ` <button type="button" class="btn sm" id="btnClearFilters" style="margin-left:6px">필터 모두 풀기</button>`);
    $("btnClearFilters").addEventListener("click", () => {
      ["q","fRegion","fType","fBlind","fMod","fDept"].forEach(id => { if ($(id)) $(id).value = ""; });
      ["hideCond","onlyGrad","onlyNew","onlyFav","onlyWk"].forEach(id => { if ($(id)) $(id).checked = false; });
      try { localStorage.setItem("radHideCond", "0"); } catch (e) {}
      DEPT = ""; JOB_TIERS.clear(); saveJobTiers(); syncJobTierPills();
      drawDeptChips(); renderJobs();
    });
  }

  const fold = $("ongoingFold");
  if (ongoingList.length > 0){
    fold.hidden = false;
    $("ongoingSummary").textContent = `상시 채용 공고 ${ongoingList.length}건`;
    $("ongoingRows").innerHTML = buildJobRowsHtml(ongoingList, false);
  } else {
    fold.hidden = true;
    $("ongoingRows").innerHTML = "";
  }

  draft.forEach(d => {
    const el = $(d.id); if (!el) return;
    el.value = d.v;
    if (d.focus){ el.focus({ preventScroll: true }); if (d.at != null) try { el.setSelectionRange(d.at, d.at); } catch (e) {} }
  });
  const hiddenOpen = (APP.docs.jobs || []).filter(j => hiddenJobs.has(j.id) && dleft(j) >= 0).length;
  $("hiddenNote").hidden = !hiddenOpen;
  $("hiddenNoteText").textContent = `숨긴 공고 ${hiddenOpen}건`;
  applyJobView();
  window._JOB_BY_ID = jobById;
}

// Event delegation on #rows & #ongoingRows (avoids O(N) listener rebinding on every render)
let _JOB_DELEGATED = false;
function setupJobTableDelegation(){
  if (_JOB_DELEGATED) return;
  _JOB_DELEGATED = true;
  $("btnUnhide").addEventListener("click", () => {
    try { localStorage.removeItem(HIDDEN_JOBS_KEY); } catch (e) {}
    renderJobs(); toast("숨긴 공고를 다시 보여 드려요.", "ok");
  });
  async function saveJobBookmarkRow(id){
    const stage = $("bmStage_" + id)?.value || "";
    const memo = $("bmMemo_" + id)?.value || "";
    OPEN_DRAWER_ID = null;
    const rec = loadApps()["j:" + id];
    const hasResult = rec && !rec.del && (rec.s || []).some((v, i) => v && !(i === 0 && v === "대기"));
    if (stage !== "지원완료" && hasResult){
      await saveBookmark(id, { starred: true, stage: "지원완료", memo });
      toast("지원 현황에 전형 결과가 있어서 '지원함'으로 뒀어요. 결과는 지원 현황에서 고쳐 주세요.", "ok");
      return;
    }
    const prevStage = stageOf(getBookmark(id)), wasPlanned = isPlanned(getBookmark(id));
    await saveBookmark(id, { starred: !!stage, stage, memo });
    if (stage === "지원완료" || stage === "지원예정") warnConflictIfAny((window._JOB_BY_ID || {})[id]?.org);
    if (stage === "지원완료") apFromJob(id, stage, prevStage !== "지원완료");
    else {
      if (rec && !rec.del && rec.applied) apPut("j:" + id, { ...rec, applied: "", s: ["","","",""], term: apTermOf(rec.due) });
      apOnStar(id, stage === "지원예정");
    }
    toast(stage === "지원완료" ? "지원함(서류 결과 대기)으로 저장하고 지원일을 오늘로 반영했어요." : stage === "지원예정" ? "지원 예정으로 저장했어요."
      : wasPlanned ? `상태를 비우고 별표를 뺐어요. 지원 현황에서도 뺐어요.${memo ? " 메모는 남겼어요." : ""}`
      : memo ? "메모를 저장했어요." : "저장했어요.", "ok");
  }
  ["rows", "ongoingRows"].forEach(cid => {
    const el = $(cid);
    if (!el) return;
    el.addEventListener("click", async e => {
      const starBtn = e.target.closest("[data-star-id]");
      if (starBtn){
        const id = starBtn.dataset.starId;
        const cur = getBookmark(id);
        const nextStar = !cur.starred;
        const nextStage = nextStar ? (stageOf({ stage: cur.stage }) || "지원예정") : (stageOf({ stage: cur.stage }) === "지원완료" ? "지원완료" : "");
        await saveBookmark(id, { starred: nextStar, stage: nextStage });
        if (nextStar) warnConflictIfAny((window._JOB_BY_ID || {})[id]?.org);
        apOnStar(id, nextStar);
        toast(nextStar ? "지원 예정에 담았어요. 지원 현황에도 생겨요." : nextStage === "지원완료" ? "별표를 뺐어요. 지원한 공고라 목록과 지원 현황에는 남겨 둬요." : "별표를 뺐어요. 지원 현황에서도 뺐어요.");
        return;
      }
      const openBtn = e.target.closest("[data-bm-open]");
      if (openBtn){
        const sy = window.scrollY;
        const id = openBtn.dataset.bmOpen;
        OPEN_DRAWER_ID = (OPEN_DRAWER_ID === id) ? null : id;
        renderJobs();
        window.scrollTo({ top: sy, behavior: "instant" });
        return;
      }
      const hideBtn = e.target.closest("[data-bm-hide]");
      if (hideBtn){
        hideJobLocally(hideBtn.dataset.bmHide);
        OPEN_DRAWER_ID = null;
        renderJobs();
        toast("이 기기에서 공고를 숨겼어요.", "ok");
        return;
      }
      const dismissBtn = e.target.closest("[data-bm-dismiss]");
      if (dismissBtn){
        const id = dismissBtn.dataset.bmDismiss;
        try {
          const res = await api("/api/jobs/dismiss", { id });
          if (res.ok){
            OPEN_DRAWER_ID = null;
            toast("마감된 공고로 숨겼습니다 (재수집 차단).", "ok");
            await refresh(false);
          }
        } catch (err) { toast("마감 처리에 실패했습니다.", "err"); }
        return;
      }
      if (e.target.closest("[data-bm-close]")){
        OPEN_DRAWER_ID = null; renderJobs(); return;
      }
      const saveBtn = e.target.closest("[data-bm-save]");
      if (saveBtn){ await saveJobBookmarkRow(saveBtn.dataset.bmSave); return; }
      const calBtn = e.target.closest("[data-cal-id]");
      if (calBtn){
        const job = (window._JOB_BY_ID || {})[calBtn.dataset.calId];
        if (job) addJobToCalendar(job);
        return;
      }
      const intelBtn = e.target.closest("[data-intel-hosp]");
      if (intelBtn){ openIntelSheet(intelBtn.dataset.intelHosp); }
    });
    el.addEventListener("keydown", async e => {
      if (e.key === "Enter" && e.target && e.target.id && e.target.id.startsWith("bmMemo_")){
        e.preventDefault();
        await saveJobBookmarkRow(e.target.id.slice("bmMemo_".length));
      }
    });
  });
}

// 모아보기를 끄면 켜기 전에 쓰던 필터로 돌아간다
const STAR_SEL = ["fDept","fRegion","fType","fBlind","fMod","sort"], STAR_CHK = ["hideCond","onlyGrad","onlyNew","onlyFav","onlyWk"];
let STAR_BACK = null;
function toggleStarOnly(){
  setTab("jobs");
  STAR_ONLY = !STAR_ONLY;
  if (!STAR_ONLY && STAR_BACK){
    STAR_SEL.forEach(id => { if ($(id)) $(id).value = STAR_BACK[id] || ""; });
    STAR_CHK.forEach(id => { if ($(id)) $(id).checked = !!STAR_BACK[id]; });
    DEPT = STAR_BACK.fDept || ""; STAR_BACK = null;
  }
  if (STAR_ONLY){
    STAR_BACK = {};
    STAR_SEL.forEach(id => { STAR_BACK[id] = $(id)?.value || ""; });
    STAR_CHK.forEach(id => { STAR_BACK[id] = !!$(id)?.checked; });
    DEPT = ""; $("fDept").value = ""; $("fRegion").value = ""; $("fType").value = ""; $("fBlind").value = ""; if ($("fMod")) $("fMod").value = "";
    ["hideCond","onlyGrad","onlyNew","onlyFav","onlyWk"].forEach(id => { if ($(id)) $(id).checked = false; });
    if ($("sort").value === "salary") $("sort").value = "deadline";
  }
  drawDeptChips(); renderJobs();
}
function updateMobFilterCount(){
  const badge = $("mobFilterCnt");
  if (!badge) return;
  let cnt = 0;
  if ($("fDept")?.value) cnt++;
  if ($("fRegion")?.value) cnt++;
  if ($("fType")?.value) cnt++;
  if (($("sort")?.value || "deadline") !== "deadline") cnt++;
  if ($("fBlind")?.value) cnt++;
  if ($("fMod")?.value) cnt++;
  badge.textContent = cnt;
  badge.hidden = cnt === 0;
}

let TIER_HOLD = false;
function applyTierChange(){
  saveJobTiers();
  syncJobTierPills();
  const clinicOnly = JOB_TIERS.size === 1 && JOB_TIERS.has("의원·로컬");
  if (clinicOnly) $("sort").value = "salary";
  else if (JOB_TIERS.size > 0 && !JOB_TIERS.has("의원·로컬") && $("sort").value === "salary") $("sort").value = "deadline";
  drawDeptChips(); renderJobs();
}
function toggleTier(t){ if (JOB_TIERS.has(t)) JOB_TIERS.delete(t); else JOB_TIERS.add(t); }

function initJobs(){
document.querySelectorAll("#jobMapMode [data-mmode]").forEach(btn => btn.addEventListener("click", () => {
  JOB_MAP_MODE = btn.dataset.mmode || "vector";
  document.querySelectorAll("#jobMapMode [data-mmode]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
  syncMapStreetLayers();
}));

document.querySelectorAll("#jobMapRegions [data-mreg]").forEach(btn => btn.addEventListener("click", () => {
  JOB_MAP_REGION = btn.dataset.mreg || "all";
  JOB_MAP_SEL_KEY = "";
  document.querySelectorAll("#jobMapRegions [data-mreg]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
  if (JOB_MAP){
    const rv = KR_REGION_VIEWS[JOB_MAP_REGION] || KR_REGION_VIEWS.all;
    JOB_MAP.stop();  // 앞선 이동이 남아 있으면 새 이동이 무시된다
    JOB_MAP.fitBounds(rv.bounds, { padding: [14, 14], maxZoom: 12, animate: false });
    JOB_MAP_FIT = JOB_MAP_REGION + "|" + JOB_MAP_LIST.length;
    const { pins } = mapPins(JOB_MAP_LIST, JOB_GEO || {});
    renderMapSidebar(pins);
  }
}));

document.querySelectorAll("#jobKindSeg [data-jkind]").forEach(btn => btn.addEventListener("click", () => {
  JOB_KIND = btn.dataset.jkind;
  document.querySelectorAll("#jobKindSeg [data-jkind]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
  renderJobs();
}));

document.querySelectorAll("#jobViewSeg [data-jview]").forEach(btn => btn.addEventListener("click", async () => {
  JOB_VIEW = btn.dataset.jview;
  document.querySelectorAll("#jobViewSeg [data-jview]").forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
  renderJobs();
  if (JOB_VIEW !== "map") return;
  $("jobMapNote").textContent = "지도를 불러오는 중…";
  try { await loadMapAssets(); drawJobMap(); }
  catch (e) { $("jobMapNote").textContent = "지도를 불러오지 못했습니다. 인터넷 연결을 확인한 뒤 '지도'를 다시 눌러 주세요."; }
}));

setupJobTableDelegation();
$("tJobs").addEventListener("click", () => { if (STAR_ONLY && !$("pJobs").hidden){ toggleStarOnly(); return; } setTab("jobs"); syncJobTierPills(); renderJobs(); });
$("cStar").addEventListener("click", toggleStarOnly);
$("cStar").addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " "){ e.preventDefault(); toggleStarOnly(); } });
if ($("mStarBtn")) $("mStarBtn").addEventListener("click", toggleStarOnly);
if ($("btnMobFilter")) $("btnMobFilter").addEventListener("click", () => {
  const box = $("jobFilterExtras");
  const open = !box.classList.contains("is-open");
  box.classList.toggle("is-open", open);
  $("btnMobFilter").setAttribute("aria-expanded", String(open));
});
try { $("hideCond").checked = localStorage.getItem("radHideCond") === "1"; } catch(e){}
$("hideCond").addEventListener("change", () => { try { localStorage.setItem("radHideCond", $("hideCond").checked ? "1" : "0"); } catch(e){} });
["fRegion","fType","fBlind","fMod","sort","hideCond","onlyGrad","onlyWk","onlyNew","onlyFav"].forEach(id => { if ($(id)) $(id).addEventListener("input", () => renderJobs()); });
window.addEventListener("pagehide", markVisitNow);
document.addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") markVisitNow(); });
$("q").addEventListener("input", debounced(() => renderJobs()));
$("fDept").addEventListener("input", () => {
  STAR_ONLY = false;
  DEPT = $("fDept").value;
  renderJobs();
});
// 등급 칩: 설정의 '채용 공고 등급 동시 선택'(기본 켜짐)에 따라 다중 토글 또는 단일 선택으로 동작한다
document.querySelectorAll("#fTierPills [data-jtier]").forEach(btn => {
  let timer = null;
  btn.addEventListener("click", e => {
    if (TIER_HOLD){ TIER_HOLD = false; return; }
    const t = btn.dataset.jtier;
    STAR_ONLY = false; DEPT = "";
    const multiOn = typeof JOB_TIER_MULTI === "boolean" ? JOB_TIER_MULTI : true;
    if (t === "") JOB_TIERS.clear();
    else if (multiOn || e.shiftKey || e.metaKey || e.ctrlKey) toggleTier(t);
    else if (JOB_TIERS.size === 1 && JOB_TIERS.has(t)) JOB_TIERS.clear();
    else JOB_TIERS = new Set([t]);
    applyTierChange();
  });
  btn.addEventListener("pointerdown", () => {
    TIER_HOLD = false;
    const multiOn = typeof JOB_TIER_MULTI === "boolean" ? JOB_TIER_MULTI : true;
    if (multiOn || !btn.dataset.jtier) return;
    clearTimeout(timer);
    timer = setTimeout(() => {
      TIER_HOLD = true; STAR_ONLY = false; DEPT = "";
      toggleTier(btn.dataset.jtier);
      if (navigator.vibrate) navigator.vibrate(10);
      applyTierChange();
    }, 450);
  });
  ["pointerup","pointerleave","pointercancel"].forEach(ev => btn.addEventListener(ev, () => clearTimeout(timer)));
  btn.addEventListener("contextmenu", e => e.preventDefault());
});
syncJobTierPills();
}
