// 지원 현황. 화면 연결은 index.html 이 initApps()를 부를 때 한다.
// ===== 지원 현황: 페어링 코드별로 따로 저장 =====
const AP_STAGES = ["서류","필기","1차 면접","최종 면접"];
const AP_FIELDS = ["apOrg","apTermIn","apSize","apRole","apType","apExam","apApplied","apDue","apMemo"];
const AP_KEYS = ["org","term","size","role","type","exam","applied","due","memo"];
// AP_PICK: null = 오늘이 속한 반기 자동, "" = 전체, 그 외 = 직접 고른 시기
let AP_EDIT = null, AP_TERM = "", AP_PICK = null;
function apKey(){ const c = loadSyncConfig(); return c ? "radApps:" + c.gist_id : "radApps"; }
function apRead(k){ try { return JSON.parse(localStorage.getItem(k) || "{}") || {}; } catch (e) { return {}; } }
function loadApps(){ return apRead(apKey()); }
// 공고 목록을 그릴 때 줄마다 저장소를 다시 읽지 않게, 바뀌었을 때만 다시 읽는다
let AP_SNAP_RAW = null, AP_SNAP = {};
function apLiveMap(){ let raw = "{}"; try { raw = localStorage.getItem(apKey()) || "{}"; } catch (e) {} if (raw !== AP_SNAP_RAW){ AP_SNAP_RAW = raw; AP_SNAP = apRead(apKey()); } return AP_SNAP; }
// 코드 연결 전에 이 기기에 적은 기록은, 연결에 성공한 첫 코드로 옮긴다
// 코드를 새로 연결하면, 이 기기에 예전 코드로 쌓인 기록도 새 코드로 옮긴다 (기록이 사라진 것처럼 보이지 않게)
function apAdoptAll(keepOriginals=false){
  const k = apKey(); if (k === "radApps") return;
  try {
    const all = apRead(k); let moved = false;
    Object.keys(localStorage).filter(x => x !== k && !x.endsWith(":bak") && (x === "radApps" || x.startsWith("radApps:"))).forEach(x => {
      Object.entries(apRead(x)).forEach(([id, r]) => { if (r && Number(r.ts || 0) > Number(all[id]?.ts || 0)){ all[id] = r; moved = true; } });
      if (!keepOriginals) localStorage.removeItem(x);
    });
    if (moved) safeLsSet(k, JSON.stringify(all));
  } catch (e) {}
  esAdoptAll(keepOriginals);
}
// 자소서도 지원 기록과 같이 새 코드로 옮긴다
function esAdoptAll(keepOriginals=false){
  const k = esKey(); if (k === "radEssays") return;
  try {
    const all = loadEssays(), olds = Object.keys(localStorage).filter(x => x !== k && (x === "radEssays" || x.startsWith("radEssays:")));
    let moved = false;
    olds.forEach(x => {
      let from = {}; try { from = JSON.parse(localStorage.getItem(x) || "{}") || {}; } catch (e) {}
      Object.entries(from).forEach(([id, r]) => { if (r && Number(r.ts || 0) > Number(all[id]?.ts || 0)){ all[id] = r; moved = true; } });
    });
    if (moved && !safeLsSet(k, JSON.stringify(all))) return;
    if (!keepOriginals) olds.forEach(x => localStorage.removeItem(x));
  } catch (e) {}
}
function apCleanupOldKeys(){
  const k = apKey(); if (k === "radApps") return;
  try {
    Object.keys(localStorage).filter(x => x !== k && !x.endsWith(":bak") && (x === "radApps" || x.startsWith("radApps:"))).forEach(x => {
      localStorage.removeItem(x);
    });
  } catch (e) {}
  esAdoptAll();
}
function apAdopt(){
  const k = apKey();
  if (localStorage.getItem("radEssays")) esAdoptAll();
  if (k === "radApps" || !localStorage.getItem("radApps")) return;
  try { localStorage.setItem(k, JSON.stringify({ ...apRead("radApps"), ...apRead(k) })); localStorage.removeItem("radApps"); } catch (e) {}
}
const apLive = all => JSON.stringify(Object.entries(all).filter(([, r]) => r && !r.del).map(([id, r]) => { const { ts, delAt, ...rest } = r; return [id, rest]; }).sort((a, b) => a[0].localeCompare(b[0])));
function apBackups(){ try { return JSON.parse(localStorage.getItem(apKey() + ":bak") || "[]") || []; } catch (e) { return []; } }
// 내용이 바뀌기 직전 상태를 최근 30개까지 남긴다
function apSnapshot(next){
  try {
    const prev = loadApps(), before = apLive(prev);
    if (before === "[]" || before === apLive(next)) return;
    const list = apBackups(); list.unshift({ at: Date.now(), data: prev });
    localStorage.setItem(apKey() + ":bak", JSON.stringify(list.slice(0, 30)));
  } catch (e) { errLog("백업", e.message); }
}
const apWhen = t => new Date(t + 9*3600000).toISOString().slice(5,16).replace("-",".").replace("T"," ");
function apUndelete(id){
  const r = { ...loadApps()[id] }; delete r.del; delete r.delAt;
  apPut(id, r); toast("되살렸습니다.", "ok");
}
function apRestore(at){
  const b = apBackups().find(x => x.at === at); if (!b) return;
  const all = loadApps(); let n = 0;
  Object.entries(b.data).forEach(([id, r]) => {
    if (!r || r.del || (all[id] && !all[id].del && apLive({ [id]: all[id] }) === apLive({ [id]: r }))) return;
    all[id] = { ...r, ts: Date.now() }; n++;
  });
  if (n){ storeApps(all); scheduleSyncPush(); renderApps(); }
  toast(n ? `${n}건을 그때 내용으로 되살렸습니다.` : "지금과 다른 내용이 없습니다.", "ok");
}
const AP_EV_KINDS = ["서류 발표","필기","AI·역검","필기 발표","1차 면접","최종 면접","최종 발표","서류 제출","신체검사","기타"];
const AP_DEFAULT_DOCS = ["졸업(예정)증명서","성적증명서","공인어학성적표","면허증·합격확인서","자기소개서"];
const AP_DOC_CYCLE = ["필요","준비됨","제출"];
let AP_FORM_EVENTS = [];
let AP_FORM_DOCS = [];
let AP_FORM_ESSAYS = [];

// 자소서 별도 저장소(비공개 Gist rad_tracker_essays.json 으로 분리 동기화)
function esKey(){ const c = loadSyncConfig(); return c ? "radEssays:" + c.gist_id : "radEssays"; }
function loadEssays(){ try { return JSON.parse(localStorage.getItem(esKey()) || "{}") || {}; } catch (e) { return {}; } }
function saveEssays(all, fromSync=false){
  try { localStorage.setItem(esKey(), JSON.stringify(all)); } catch (e) { toast("자소서 저장 공간이 부족해요.", "err"); }
  if (!fromSync) scheduleSyncPush();
}
function esMerge(remote){
  const local = loadEssays(); let changed = false, newer = false;
  Object.entries(remote || {}).forEach(([id, entry]) => {
    if (entry && Number(entry.ts || 0) > Number(local[id]?.ts || 0)){ local[id] = entry; changed = true; }
  });
  Object.entries(local).forEach(([id, entry]) => {
    if (Number(entry?.ts || 0) > Number(remote?.[id]?.ts || 0)) newer = true;
  });
  if (changed) saveEssays(local, true);
  return newer;
}

// 기존 단일 next/nextWhat 를 events[] 로 안전하게 호환 읽기
function apGetEvents(r){
  if (!r) return [];
  if (Array.isArray(r.events) && r.events.length) return r.events.filter(e => e && (e.date || e.kind)).map(e => ({ kind: e.kind || "기타", date: e.date || "", time: e.time || "", place: e.place || "" }));
  if (r.next && r.nextWhat) return [{ kind: r.nextWhat, date: r.next, time: "", place: "" }];
  return [];
}
function apDownloadEventIcs(org, ev){
  if (!ev?.date) return;
  const d = ev.date.replace(/-/g, "");
  const nextDayStr = (() => {
    const dt = new Date(ev.date + "T12:00:00Z");
    if (isNaN(dt.getTime())) return d;
    dt.setUTCDate(dt.getUTCDate() + 1);
    return dt.toISOString().slice(0, 10).replace(/-/g, "");
  })();
  const tm = /^\d{2}:\d{2}$/.test(ev.time || "") ? ev.time.replace(":", "") + "00" : "";
  const dtStart = tm ? `DTSTART;TZID=Asia/Seoul:${d}T${tm}` : `DTSTART;VALUE=DATE:${d}`;
  const dtEnd = tm ? `DTEND;TZID=Asia/Seoul:${d}T${String(Math.min(23, Number(tm.slice(0,2)) + 1)).padStart(2,"0")}${tm.slice(2)}` : `DTEND;VALUE=DATE:${nextDayStr}`;
  const summary = `${org} ${ev.kind || "일정"}`.replace(/[\r\n,;]/g, " ");
  const loc = (ev.place || "").replace(/[\r\n,;]/g, " ");
  const ics = [
    "BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//RadTracker//KR","BEGIN:VEVENT",
    `UID:rad-${d}-${Date.now()}@radtracker`,
    dtStart, dtEnd, `SUMMARY:${summary}`,
    loc ? `LOCATION:${loc}` : "",
    "BEGIN:VALARM","TRIGGER:-PT12H","ACTION:DISPLAY",`DESCRIPTION:${summary}`,"END:VALARM",
    "END:VEVENT","END:VCALENDAR"
  ].filter(Boolean).join("\r\n");
  const blob = new Blob([ics], { type: "text/calendar;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = `${org}_${ev.kind || "일정"}_${ev.date}.ics`.replace(/[\\/:*?"<>|]/g, "_");
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 15000);
  toast("캘린더 일정(.ics)을 저장했어요.", "ok");
}
function apDocsSummary(r){
  const docs = Array.isArray(r?.docs) ? r.docs : [];
  const need = docs.filter(d => d && d.st === "필요").length;
  const ready = docs.filter(d => d && d.st === "준비됨").length;
  const done = docs.filter(d => d && d.st === "제출").length;
  return { total: docs.length, need, ready, done };
}

function renderSafety(){
  const box = $("apSafe"); if (!box) return;
  const gone = Object.entries(loadApps()).filter(([id, r]) => r && r.del && r.org && !(id.startsWith("j:") && apBlank(r))).sort((a, b) => (b[1].delAt || 0) - (a[1].delAt || 0));
  const row = (text, attr) => `<div class="ap-row"><span>${esc(text)}</span><button type="button" class="btn sm" ${attr}>되살리기</button></div>`;
  const errs = errList();
  box.innerHTML = `<h4>휴지통</h4>` + (gone.map(([id, r]) => row([r.org, r.role, r.delAt ? `${apWhen(r.delAt)} 삭제` : ""].filter(Boolean).join(" · "), `data-undel="${esc(id)}"`)).join("") || `<p>비어 있습니다.</p>`)
    + `<h4>자동 백업 (이 기기, 최근 ${apBackups().length}개)</h4>` + (apBackups().slice(0, 8).map(b => { const live = Object.values(b.data).filter(r => r && !r.del); return row(`${apWhen(b.at)} 이전 · ${live.length}건 (${live.slice(0, 3).map(r => r.org).join(", ")}${live.length > 3 ? " 외" : ""})`, `data-bak="${b.at}"`); }).join("") || `<p>아직 없습니다. 기록을 고치면 생깁니다.</p>`)
    + `<h4>오류 기록 ${errs.length}건 (이 기기에만)</h4>` + (errs.length ? errs.slice(0, 5).map(x => `<div class="ap-row"><span>${esc(`${apWhen(x.at)} ${x.where}: ${x.msg}`)}</span></div>`).join("") + `<div class="ap-acts"><button type="button" class="btn sm" id="errCopy">모두 복사</button><button type="button" class="btn sm" id="errClear">지우기</button></div>` : `<p>없습니다.</p>`);
  box.querySelectorAll("[data-undel]").forEach(el => el.addEventListener("click", () => apUndelete(el.dataset.undel)));
  box.querySelectorAll("[data-bak]").forEach(el => el.addEventListener("click", () => apRestore(Number(el.dataset.bak))));
  $("errCopy")?.addEventListener("click", async () => { try { await navigator.clipboard.writeText(errList().map(x => `${apWhen(x.at)} ${x.where}: ${x.msg}`).join("\n")); toast("복사했습니다.", "ok"); } catch (e) { toast("복사하지 못했습니다.", "err"); } });
  $("errClear")?.addEventListener("click", () => { localStorage.removeItem("radErrors"); renderSafety(); });
}
function storeApps(all){ apSnapshot(all); try { localStorage.setItem(apKey(), JSON.stringify(all)); } catch (e) { toast("저장 공간에 쓰지 못했습니다.", "err"); } }
// 지원 현황 정렬 기준: 실제 지원일(applied) 우선, 미지원(지원 예정)은 추가 시각(at)의 날짜 기준.
// 수정 시각(ts)은 정렬에 쓰지 않아, 과거 지원 기록의 메모/결과를 고쳐도 최신 기록 위로 올라오지 않는다.
function apSortDate(r){
  if (!r) return "";
  if (r.applied && /^\d{4}-\d{2}-\d{2}/.test(r.applied)) return r.applied.slice(0, 10);
  if (r.at) return new Date(Number(r.at) + 9*3600000).toISOString().slice(0, 10);
  return "";
}
function apSortTie(r){
  return Number(r?.at || 0);
}
function apCompareAsc(a, b, aIdx, bIdx){
  const da = apSortDate(a), db = apSortDate(b);
  if (da !== db) return da.localeCompare(db);
  const ta = apSortTie(a), tb = apSortTie(b);
  if (ta !== tb) return ta - tb;
  return aIdx - bIdx;
}
function apPut(id, rec){
  const all = loadApps(), prev = all[id], now = Date.now();
  const isNew = !prev || prev.del;
  const at = isNew ? (Number(rec.at || 0) || now) : (Number(rec.at || prev.at || 0) || (prev.applied ? Date.parse(prev.applied) || 0 : now));
  all[id] = { ...rec, at, ts: now };
  storeApps(all); scheduleSyncPush(); renderApps();
  if (typeof renderPrepTab === "function") renderPrepTab();
  if (APP.docs?.jobs?.length) try { renderJobs(); } catch (e) {}
}
function apToday(){ return new Date(Date.now() + 9*3600000).toISOString().slice(0,10); }
function apTermOf(d){ d = d || apToday(); return d.slice(0,4) + (Number(d.slice(5,7)) <= 6 ? " 상반기" : " 하반기"); }
// 병원별 실제 전형 단계 조회 (sim_params.json stages 기준, 미등록 시 기본 4단계)
function findSimHospInfo(orgName){
  const map = SIM_PARAMS?.hospitals;
  if (!map || !orgName) return null;
  if (map[orgName]) return map[orgName];
  const k = normOrgKey(orgName);
  if (!k) return null;
  for (const [name, hp] of Object.entries(map)){
    if (normOrgKey(name) === k) return hp;
  }
  return null;
}
function apStageSlots(orgName, rec){
  const hp = findSimHospInfo(orgName);
  const st = Array.isArray(hp?.stages) && hp.stages.length ? hp.stages : null;
  const s = (rec && rec.s) || [];
  const ex = (rec && rec.exam) || "";
  const hasVal = i => !!(s[i] && s[i] !== "없음");

  let s1Label = "필기", s1Active = true, defExam = "";
  let s2Label = "1차 면접", s2Active = true;
  let s3Label = "최종 면접";

  if (st){
    const hasWritten = st.includes("필기");
    const hasAi = st.includes("AI·인성");
    const hasApt = st.includes("직무적성");
    if (hasWritten && hasAi){ s1Label = "필기·AI"; defExam = "전공필기"; }
    else if (hasWritten){ s1Label = "필기"; defExam = "전공필기"; }
    else if (hasApt){ s1Label = "직무적성"; defExam = "직무적성"; }
    else if (hasAi){ s1Label = "AI·인성"; defExam = "AI역량검사"; }
    else { s1Label = "필기"; s1Active = false; defExam = "없음"; }

    const twoInt = st.includes("1차 면접") && st.includes("최종 면접");
    if (!twoInt){
      s2Active = false;
      s3Label = "면접";
    }
  } else {
    if (ex === "없음") s1Active = false;
    else if (ex === "AI역량검사" || ex === "인성") s1Label = "AI·인성";
    else if (ex === "직무적성" || ex === "인적성") s1Label = ex;
  }

  if (ex === "없음" && !hasVal(1)) s1Active = false;
  else if (ex && ex !== "없음" && !st){ s1Active = true; if (ex === "AI역량검사") s1Label = "AI·인성"; }
  if (s[1] === "없음") s1Active = false;
  else if (hasVal(1)) s1Active = true;
  if (s[2] === "없음") s2Active = false;
  else if (hasVal(2)){ s2Active = true; s3Label = "최종 면접"; }

  const slots = [
    { idx: 0, label: "서류", active: true },
    { idx: 1, label: s1Label, active: s1Active },
    { idx: 2, label: s2Label, active: s2Active },
    { idx: 3, label: s3Label, active: true },
  ];
  return { slots, defExam, note: hp?.stage_note || "" };
}
function apSyncFormLabels(orgName, rec){
  const { slots } = apStageSlots(orgName, rec);
  slots.forEach(sl => {
    const el = $("apS" + sl.idx + "Lbl");
    if (el) el.textContent = sl.active ? sl.label : `${sl.label} (해당없음)`;
  });
}
function apProgress(r){
  const s = r.s || [];
  if (apBlank(r)) return "지원 예정";
  if (s[0] === "미응시") return "미응시";
  if (s[0] === "불합격") return "서류 탈락";
  if (s[0] !== "합격") return "서류 결과 대기";
  const { slots } = apStageSlots(r.org, r);
  let last = "서류";
  const activeRest = slots.slice(1).filter(sl => sl.active);
  for (const sl of activeRest){
    const v = s[sl.idx] || "", n = sl.label;
    if (!v || v === "없음") continue; // 비워 둔 단계는 건너뛰고 뒤 단계 결과를 본다
    if (v === "불합격") return n + " 탈락";
    if (v === "대기") return n + " 대기";
    if (v === "미응시") return n + " 미응시";
    if (v !== "합격") return last + " 합격";
    last = n;
  }
  const finalLbl = activeRest.length ? activeRest[activeRest.length - 1].label : "최종 면접";
  return last === finalLbl ? "최종 합격" : last + " 합격";
}
function renderApps(){
  if (!$("apList")) return;
  const all = Object.entries(loadApps()).filter(([id, r]) => {
    if (!r || r.del) return false;
    const job = id.startsWith("j:") ? apJob(id.slice(2)) : null;
    if (isExpiredPlan(r, job)) return false;
    return true;
  });
  $("bApps").textContent = all.length;
  const now = apTermOf();
  const terms = [...new Set([now, ...all.map(([, r]) => r.term).filter(Boolean)])].sort().reverse();
  if (AP_PICK && !terms.includes(AP_PICK)) AP_PICK = null;
  AP_TERM = AP_PICK === null ? now : AP_PICK;
  // 자동 보기에서는 다음 반기 마감인 지원 예정도 함께 보여준다 (별표했는데 안 보이는 일이 없게)
  // 지원한 기록은 지원한 시기에만 나온다. 지난 시기는 위에서 시기를 바꿔 본다
  const inView = r => !AP_TERM || r.term === AP_TERM || (AP_PICK === null && ((apBlank(r) && r.term > AP_TERM)));
  $("apTerm").innerHTML = `<option value="">전체 시기</option>` + terms.map(t => `<option${t === AP_TERM ? " selected" : ""}>${esc(t)}</option>`).join("");
  // 최신 지원/추가 병원이 항상 맨 위에 오도록 지원일(없으면 추가일) 내림차순 정렬 (엑셀 내보내기는 정반대 오름차순으로 맨 밑에 추가)
  const rows = all
    .map(([id, r], idx) => [id, r, idx])
    .filter(([, r]) => inView(r))
    .sort((a, b) => apCompareAsc(b[1], a[1], b[2], a[2]))
    .map(([id, r]) => [id, r]);
  const planned = rows.filter(([, r]) => apBlank(r)).length;
  const c = loadSyncConfig();
  const synced = c && c.last_sync ? ` · ${new Date(c.last_sync + 9*3600000).toISOString().slice(5,16).replace("-",".").replace("T"," ")} 동기화` : "";
  $("apCode").textContent = c ? `내 코드 ${c.gist_id.slice(0,6)} 에 저장${synced}` : "이 기기에만 저장돼 다른 기기와 안 맞춰져요 (위 '동기화'에서 내 코드 연결)";
  if (c?.err) $("apCode").textContent = c.err.auth
    ? `⚠ 토큰이 만료돼 받아 오기만 돼요 · 한 기기에서 '동기화' → '토큰 바꾸기' 하면 다른 기기는 알아서 따라와요`
    : `⚠ 마지막 ${c.err.what} 실패 (${apWhen(c.err.at)}) · 위 '동기화' → '지금 동기화'`;
  $("apCode").classList.toggle("fail", !!c?.err);
  if (!$("apIo").hidden) renderSafety();
  const cnt = (i, v) => rows.filter(([, r]) => (r.s || [])[i] === v).length;
  const rate = i => { const p = cnt(i,"합격"), t = p + cnt(i,"불합격"); return t ? `${Math.round(p / t * 100)}%` : "-"; };
  renderApBoard(all, inView);
  $("apStats").innerHTML = `<div><b>${rows.length - planned}</b>지원${planned ? ` · 예정 ${planned}` : ""}</div>` + AP_STAGES.map((n, i) => `<div><b>${cnt(i,"합격")}</b>${n} 합격 · ${rate(i)}</div>`).join("");
  $("apOrgs").innerHTML = Object.keys(APP.intel?.hospitals || {}).map(n => `<option value="${esc(n)}">`).join("");
  const cls = v => v === "합격" ? "ok" : v === "불합격" ? "no" : v === "대기" ? "wait" : v === "미응시" ? "skip" : "";
  const essaysAll = loadEssays();
  const todayMs = Date.parse(apToday());
  $("apList").innerHTML = rows.map(([id, r]) => {
    const days = r.applied ? Math.round((todayMs - Date.parse(r.applied)) / 86400000) : null;
    const dueLeft = r.due ? Math.round((Date.parse(r.due) - todayMs) / 86400000) : null;
    const { slots } = apStageSlots(r.org, r);
    const activeSlots = slots.filter(sl => sl.active);
    const linkedJob = id.startsWith("j:") ? apJob(id.slice(2)) : null;
    const hasIntel = !!findHospitalIntel(r.org);
    const docS = apDocsSummary(r);
    const docWarn = (apBlank(r) && docS.need > 0 && dueLeft !== null && dueLeft >= 0 && dueLeft <= 3)
      ? `<span class="ap-step" style="border-color:var(--amber-line);color:var(--amber);background:var(--amber-soft)">서류 ${docS.need}건 미준비 (D-${dueLeft})</span>` : "";
    const evCnt = apGetEvents(r).filter(e => e.date >= apToday()).length;
    const esCnt = (essaysAll[id]?.items || []).length;
    return `<div class="ap-item" data-ap="${esc(id)}" tabindex="0"><div class="ap-h"><b>${esc(r.org)}</b><span class="ap-qlinks">${(linkedJob?.url || r.url) ? `<a class="ap-qlink" href="${esc(safeUrl(linkedJob?.url || r.url))}" target="_blank" rel="noopener" data-stop="1">공고 ↗</a>` : ""}${hasIntel ? `<button type="button" class="ap-qlink" data-ap-intel="${esc(r.org)}">병원 ›</button>` : ""}</span><span>${esc(apProgress(r))}</span></div>
      <div class="ap-sub">${[AP_TERM && r.term !== AP_TERM ? r.term : "", r.role, r.type, r.size, r.exam && r.exam !== "없음" ? "전형 " + r.exam : "", r.applied ? `지원 ${r.applied.slice(5).replace("-",".")}${days >= 0 ? ` (${days}일 경과)` : ""}` : "", r.due ? "마감 " + r.due.slice(5).replace("-",".") + (apBlank(r) ? (dueLeft > 0 ? ` (D-${dueLeft})` : dueLeft === 0 ? " (오늘)" : " (지남)") : "") : "", evCnt ? `일정 ${evCnt}건` : "", esCnt ? `자소서 ${esCnt}문항` : ""].filter(Boolean).map(esc).join(" · ")}</div>
      <div class="ap-steps">${activeSlots.map(sl => {
        const curV = (r.s||[])[sl.idx] || "";
        return `<button type="button" class="ap-step clickable ${cls(curV)}" data-ap-cycle="${esc(id)}" data-sidx="${sl.idx}" aria-haspopup="listbox" aria-expanded="false" title="클릭해서 전형 상태 선택">${esc(sl.label)} ${esc(curV || "-")}<span class="ap-caret" aria-hidden="true">▾</span></button>`;
      }).join("")}${docWarn}</div>
      ${r.memo ? `<div class="ap-memo">${esc(r.memo)}</div>` : ""}</div>`;
  }).join("") || `<div class="ap-item">아직 기록이 없습니다. "+ 지원 추가"를 누르거나, 공고의 메모에서 단계를 "지원함"으로 저장하면 여기에 생깁니다.</div>`;
  closeApStepMenu();
  $("apList").querySelectorAll("[data-stop]").forEach(el => el.addEventListener("click", e => e.stopPropagation()));
  $("apList").querySelectorAll("[data-ap-intel]").forEach(el => el.addEventListener("click", e => {
    e.stopPropagation(); openIntelSheet(el.dataset.apIntel);
  }));
  $("apList").querySelectorAll("[data-ap-cycle]").forEach(el => el.addEventListener("click", e => {
    e.stopPropagation();
    openApStepMenu(el, el.dataset.apCycle, Number(el.dataset.sidx));
  }));
  $("apList").querySelectorAll("[data-ap]").forEach(el => {
    el.addEventListener("click", () => apOpen(el.dataset.ap));
    el.addEventListener("keydown", e => { if (e.key === "Enter") apOpen(el.dataset.ap); });
  });
}

let AP_STEP_MENU = null, AP_STEP_BTN = null;
function closeApStepMenu(){
  if (AP_STEP_MENU){ AP_STEP_MENU.remove(); AP_STEP_MENU = null; }
  if (AP_STEP_BTN){ AP_STEP_BTN.setAttribute("aria-expanded", "false"); AP_STEP_BTN = null; }
}
function openApStepMenu(btn, id, idx){
  if (AP_STEP_BTN === btn){ closeApStepMenu(); return; }
  closeApStepMenu();
  const r = loadApps()[id]; if (!r) return;
  const cur = (r.s || [])[idx] || "";
  const opts = [
    ["대기", "대기", "wait"],
    ["합격", "합격", "ok"],
    ["불합격", "불합격", "no"],
    ["미응시", "미응시", "skip"],
    ["", "미정 (초기화)", "none"],
  ];
  const menu = document.createElement("div");
  menu.className = "ap-step-menu";
  menu.setAttribute("role", "listbox");
  menu.innerHTML = opts.map(([val, lbl, k]) =>
    `<button type="button" class="ap-step-opt${val === cur ? " on" : ""}" data-val="${esc(val)}"><i class="ap-dot ${k}"></i><span>${esc(lbl)}</span>${val === cur ? '<span class="ap-chk">✓</span>' : ""}</button>`
  ).join("");
  document.body.appendChild(menu);
  const rc = btn.getBoundingClientRect();
  const mw = Math.max(136, menu.offsetWidth || 144);
  const mh = menu.offsetHeight || 176;
  const left = Math.min(Math.max(8, rc.left), window.innerWidth - mw - 8);
  const top = (rc.bottom + 6 + mh > window.innerHeight - 8) ? Math.max(8, rc.top - mh - 6) : rc.bottom + 6;
  menu.style.left = left + "px";
  menu.style.top = top + "px";
  menu.addEventListener("click", e => {
    e.stopPropagation();
    const opt = e.target.closest(".ap-step-opt");
    if (!opt) return;
    const nextVal = opt.dataset.val;
    closeApStepMenu();
    const latest = loadApps()[id]; if (!latest) return;
    const s = [...(latest.s || ["","","",""])];
    while (s.length < 4) s.push("");
    s[idx] = nextVal;
    const wasBlank = apBlank(latest);
    const updated = { ...latest, s };
    if (wasBlank && nextVal && !updated.applied){ updated.applied = apToday(); updated.term = apTermOf(updated.applied); }
    apPut(id, updated); apSyncStage(id, updated);
    const slotLbl = (apStageSlots(latest.org, updated).slots.find(sl => sl.idx === idx) || {}).label || AP_STAGES[idx] || "전형";
    toast(`${latest.org} ${slotLbl}: ${nextVal || "초기화"}`, "ok");
  });
  btn.setAttribute("aria-expanded", "true");
  AP_STEP_MENU = menu;
  AP_STEP_BTN = btn;
}
document.addEventListener("click", closeApStepMenu);
document.addEventListener("keydown", e => { if (e.key === "Escape") closeApStepMenu(); });
window.addEventListener("scroll", closeApStepMenu, { passive: true, capture: true });
// 다가오는 일정: 지원 예정 공고의 마감일과, 지원한 곳에 적어 둔 events[] 전체를 날짜순으로 3주치 모아 보여준다
function renderApBoard(all, inView = () => true){
  const box = $("apBoard"); if (!box) return;
  const today = apToday(), dayMs = 86400000;
  const dd = d => Math.round((Date.parse(d) - Date.parse(today)) / dayMs);
  const wd = d => "일월화수목금토"[new Date(d + "T12:00:00Z").getUTCDay()];
  const ev = [];
  all.forEach(([id, r]) => {
    if (apBlank(r) && r.due && dd(r.due) >= 0 && dd(r.due) <= 21) ev.push({ id, d: r.due, time: "", place: "", what: "지원 마감", org: r.org, sub: r.role || "" });
    apGetEvents(r).forEach(e => {
      if (e.date && e.kind && dd(e.date) >= 0 && dd(e.date) <= 21) ev.push({ id, d: e.date, time: e.time || "", place: e.place || "", what: e.kind, org: r.org, sub: [e.time, e.place, r.role].filter(Boolean).join(" · ") });
    });
  });
  ev.sort((a, b) => a.d.localeCompare(b.d) || (a.time || "").localeCompare(b.time || "") || a.org.localeCompare(b.org));
  // 결과를 기다리는 곳 (고른 시기 기록 중 다가오는 일정이 안 적힌 것만)
  const waiting = all.filter(([, r]) => inView(r) && !apBlank(r) && /대기/.test(apProgress(r)) && !apGetEvents(r).some(e => e.date && dd(e.date) >= 0))
    .map(([id, r]) => ({ id, org: r.org, step: apProgress(r).replace(" 대기", "").replace("결과 ", ""), days: r.applied ? dd(r.applied) * -1 : null }));
  const asks = all.filter(([id, r]) => isAskPlan(r, id.startsWith("j:") ? apJob(id.slice(2)) : null));
  if (!ev.length && !waiting.length && !asks.length){ box.hidden = true; box.innerHTML = ""; return; }
  box.hidden = false;
  box.innerHTML = (asks.length ? `<h4>마감된 지원 예정, 지원했어?</h4>` + asks.map(([id, r]) =>
    `<div class="ab-ask"><span class="ab-what"><b>${esc(r.org)}</b>${r.due ? ` <span>· ${esc(r.due.slice(5).replace("-", "."))} 마감</span>` : ""}</span><span class="ab-acts"><button type="button" class="btn sm primary" data-ask-yes="${esc(id)}">지원함</button><button type="button" class="btn sm" data-ask-no="${esc(id)}">안 했어</button></span></div>`
  ).join("") + `<div class="ab-wait" style="margin-bottom:8px">답이 없으면 마감 ${PLAN_ASK_DAYS}일 뒤 휴지통으로 옮겨요.</div>` : "") + `<h4>다가오는 일정 (3주)</h4>` + (ev.length ? ev.map((e, i) => {
    const n = dd(e.d);
    return `<div class="ab-row" data-ap="${esc(e.id)}"><span class="ab-date">${esc(e.d.slice(5).replace("-", "."))}(${wd(e.d)})</span><span class="ab-d${n <= 2 ? " hot" : ""}">${n === 0 ? "오늘" : "D-" + n}</span><span class="ab-what"><b>${esc(e.org)}</b> ${esc(e.what)}${e.sub ? ` <span>· ${esc(e.sub)}</span>` : ""}</span><button type="button" class="btn sm" style="margin-left:auto;padding:2px 7px;font-size:11px" data-ev-ics="${i}" title="캘린더에 추가">.ics</button></div>`;
  }).join("") : `<div class="ab-wait" style="border:none;margin:0;padding:0">3주 안에 잡힌 일정은 없어요. 기록을 열어 일정을 추가하면 여기에 모여요.</div>`) +
  (waiting.length ? `<div class="ab-wait">결과 기다리는 중: ${waiting.map(w => `${esc(w.org)}(${esc(w.step)}${w.days != null && w.days >= 0 ? ` ${w.days}일째` : ""})`).join(" · ")}</div>` : "");
  box.querySelectorAll("[data-ev-ics]").forEach(el => el.addEventListener("click", e => {
    e.stopPropagation();
    const item = ev[Number(el.dataset.evIcs)];
    if (item) apDownloadEventIcs(item.org, { kind: item.what, date: item.d, time: item.time, place: item.place });
  }));
  box.querySelectorAll("[data-ap]").forEach(el => el.addEventListener("click", () => apOpen(el.dataset.ap)));
  box.querySelectorAll("[data-ask-yes]").forEach(el => el.addEventListener("click", () => {
    const id = el.dataset.askYes, r = loadApps()[id]; if (!r) return;
    const s = [...(r.s || [])]; s[0] = s[0] || "대기";
    const next = { ...r, applied: r.applied || r.due || apToday(), s };
    apPut(id, next); apSyncStage(id, next);
    toast(`${r.org}: 지원함으로 바꿨어요. 지원일이 다르면 기록을 열어 고쳐 주세요.`, "ok");
  }));
  box.querySelectorAll("[data-ask-no]").forEach(el => el.addEventListener("click", () => {
    const id = el.dataset.askNo, r = loadApps()[id]; if (!r) return;
    const next = { ...r, del: true, delAt: Date.now() };
    apPut(id, next); apSyncStage(id, next);
    toast(`${r.org} 기록을 휴지통으로 옮겼어요.`, "ok");
  }));
}
function apRenderEventsForm(){
  const box = $("apEventsList"); if (!box) return;
  if (!AP_FORM_EVENTS.length){
    box.innerHTML = `<div style="font-size:12px;color:var(--faint)">등록된 일정이 없습니다.</div>`;
    return;
  }
  box.innerHTML = AP_FORM_EVENTS.map((ev, i) => `<div class="ap-ev-row" data-ev-idx="${i}">
    <select class="input" data-ev-f="kind">${AP_EV_KINDS.map(k => `<option${k === ev.kind ? " selected" : ""}>${esc(k)}</option>`).join("")}</select>
    <input class="input" type="date" data-ev-f="date" value="${esc(ev.date || "")}">
    <input class="input" type="time" data-ev-f="time" value="${esc(ev.time || "")}" aria-label="시각">
    <input class="input" type="text" data-ev-f="place" value="${esc(ev.place || "")}" placeholder="장소/링크" style="flex:1;min-width:100px">
    <button type="button" class="btn sm" data-ev-dl="${i}" title="캘린더(.ics) 저장">.ics</button>
    <button type="button" class="btn sm" data-ev-rm="${i}" aria-label="일정 삭제">×</button>
  </div>`).join("");
  box.querySelectorAll("[data-ev-f]").forEach(el => el.addEventListener("input", () => {
    const i = Number(el.closest("[data-ev-idx]").dataset.evIdx);
    AP_FORM_EVENTS[i][el.dataset.evF] = el.value;
  }));
  box.querySelectorAll("[data-ev-dl]").forEach(el => el.addEventListener("click", () => {
    const ev = AP_FORM_EVENTS[Number(el.dataset.evDl)];
    apDownloadEventIcs($("apOrg").value.trim() || "병원", ev);
  }));
  box.querySelectorAll("[data-ev-rm]").forEach(el => el.addEventListener("click", () => {
    AP_FORM_EVENTS.splice(Number(el.dataset.evRm), 1);
    apRenderEventsForm();
  }));
}
function apRenderDocsForm(){
  const box = $("apDocsList"); if (!box) return;
  const need = AP_FORM_DOCS.filter(d => d.st === "필요").length;
  const done = AP_FORM_DOCS.filter(d => d.st === "제출").length;
  if ($("apDocsCnt")) $("apDocsCnt").textContent = AP_FORM_DOCS.length ? `제출 ${done}/${AP_FORM_DOCS.length}${need ? ` · 미준비 ${need}` : ""}` : "";
  const stCls = st => st === "제출" ? "done" : st === "준비됨" ? "ready" : "need";
  box.innerHTML = AP_FORM_DOCS.map((d, i) => `<button type="button" class="ap-doc-chip ${stCls(d.st)}" data-doc-i="${i}">${esc(d.name)} · <b>${esc(d.st)}</b></button>`).join("");
  box.querySelectorAll("[data-doc-i]").forEach(el => el.addEventListener("click", () => {
    const d = AP_FORM_DOCS[Number(el.dataset.docI)];
    d.st = AP_DOC_CYCLE[(AP_DOC_CYCLE.indexOf(d.st) + 1) % AP_DOC_CYCLE.length];
    apRenderDocsForm();
  }));
}
function apEssayStatsHtml(ans, maxLen, org){
  const withSp = ans.length;
  const noSp = ans.replace(/\s+/g, "").length;
  const bytes = new TextEncoder().encode(ans).length;
  const over = maxLen > 0 && withSp > maxLen;
  const intel = findHospitalIntel(org)?.data;
  const vals = (intel?.core_values?.values || []).slice(0, 6);
  const cvHtml = vals.length ? `<div class="ap-cv-row">${vals.map(v => {
    const kw = String(v).split(/[:(\-·]/)[0].trim();
    const hit = kw.length >= 2 && ans.includes(kw);
    return `<span class="ap-cv-pill${hit ? " hit" : ""}">${hit ? "✓ " : ""}${esc(kw)}</span>`;
  }).join("")}</div>` : "";
  return `<div class="ap-essay-meta"><span class="${over ? "over" : ""}">공백 포함 <b>${withSp}</b>${maxLen ? "/" + maxLen : ""}자</span><span>공백 제외 <b>${noSp}</b>자</span><span>${bytes} bytes</span>${over ? `<span class="over">(${withSp - maxLen}자 초과)</span>` : ""}</div>${cvHtml}`;
}
function apRenderEssayForm(){
  const box = $("apEssayBox"); if (!box) return;
  const org = $("apOrg")?.value?.trim() || "";
  if ($("apEssayCnt")) $("apEssayCnt").textContent = AP_FORM_ESSAYS.length ? `${AP_FORM_ESSAYS.length}문항` : "";
  const copySel = $("apEssayCopyFrom");
  if (copySel){
    const allEs = loadEssays(), apps = loadApps();
    const opts = Object.entries(allEs).filter(([id, e]) => id !== AP_EDIT && (e?.items || []).length).map(([id, e]) => {
      const nm = apps[id]?.org || e.org || id;
      return `<option value="${esc(id)}">${esc(nm)} (${e.items.length}문항)</option>`;
    });
    copySel.innerHTML = `<option value="">다른 병원 자소서 불러오기…</option>` + opts.join("");
  }
  if (!AP_FORM_ESSAYS.length){
    box.innerHTML = `<div style="font-size:12px;color:var(--faint);margin-top:8px">문항을 추가해 작성하면 글자수(공백 포함·제외·바이트)와 병원 핵심가치 포함 여부를 바로 확인할 수 있어요.</div>`;
    return;
  }
  box.innerHTML = AP_FORM_ESSAYS.map((q, i) => `<div class="ap-essay-card" data-eq-i="${i}">
    <div style="display:flex;gap:6px;align-items:center;margin-bottom:6px">
      <input class="input" type="text" data-eq-f="q" value="${esc(q.q || "")}" placeholder="문항 제목 (예: 지원동기 및 입사 후 포부)" style="flex:1;font-size:12px">
      <input class="input" type="number" data-eq-f="max" value="${esc(q.max || "")}" placeholder="글자제한" style="width:82px;font-size:12px">
      <button type="button" class="btn sm" data-eq-rm="${i}">×</button>
    </div>
    <textarea class="input" rows="4" data-eq-f="a" placeholder="답변 작성..." style="width:100%;font-size:12.5px;line-height:1.55">${esc(q.a || "")}</textarea>
    <div class="ap-essay-stat">${apEssayStatsHtml(q.a || "", Number(q.max || 0), org)}</div>
  </div>`).join("");
  box.querySelectorAll("[data-eq-f]").forEach(el => el.addEventListener("input", () => {
    const card = el.closest("[data-eq-i]"), i = Number(card.dataset.eqI);
    AP_FORM_ESSAYS[i][el.dataset.eqF] = el.dataset.eqF === "max" ? Number(el.value || 0) : el.value;
    const st = card.querySelector(".ap-essay-stat");
    if (st) st.innerHTML = apEssayStatsHtml(AP_FORM_ESSAYS[i].a || "", Number(AP_FORM_ESSAYS[i].max || 0), $("apOrg").value.trim());
  }));
  box.querySelectorAll("[data-eq-rm]").forEach(el => el.addEventListener("click", () => {
    AP_FORM_ESSAYS.splice(Number(el.dataset.eqRm), 1);
    apRenderEssayForm();
  }));
}
function apSetFormMode(applied){
  if ($("apModePlan")) $("apModePlan").setAttribute("aria-pressed", String(!applied));
  if ($("apModeApplied")) $("apModeApplied").setAttribute("aria-pressed", String(!!applied));
}
// 쓰던 내용이 있는데 다른 기록을 열거나 닫으면 한 번 물어본다 (맥 앱 창에서는 confirm()이 안 뜬다)
let AP_OPEN_STATE = "", AP_DROP_AT = 0;
function apFormState(){
  return JSON.stringify([[...AP_FIELDS, "apS0", "apS1", "apS2", "apS3"].map(f => $(f)?.value || ""), AP_FORM_EVENTS, AP_FORM_DOCS, AP_FORM_ESSAYS]);
}
function apKeepDraft(){
  if ($("apForm").hidden || apFormState() === AP_OPEN_STATE) return false;
  if (Date.now() - AP_DROP_AT < 6000){ AP_DROP_AT = 0; return false; }
  AP_DROP_AT = Date.now();
  toast("저장하지 않은 내용이 있어요. 한 번 더 누르면 버려요.", "err");
  return true;
}
function apOpen(id){
  if (apKeepDraft()) return;
  // 이미 열려 있는 같은 기록(또는 신규 폼)을 한 번 더 누르면 바로 닫는다
  if (!$("apForm").hidden && AP_EDIT === (id || null)){
    $("apForm").hidden = true;
    AP_EDIT = null;
    return;
  }
  AP_EDIT = id || null;
  const r = id ? loadApps()[id] : { term: AP_TERM || apTermOf(), applied: "", s: [] };
  AP_FIELDS.forEach((f, i) => {
    const el = $(f), v = r[AP_KEYS[i]] || "";
    if (el.tagName === "SELECT"){
      el.querySelectorAll('option[data-dyn="1"]').forEach(o => o.remove());
      if (v && ![...el.options].some(o => o.value === v)){
        const opt = new Option(v, v); opt.dataset.dyn = "1"; el.add(opt);
      }
    }
    el.value = v;
  });
  [0,1,2,3].forEach(i => { $("apS" + i).value = (r.s || [])[i] || ""; });
  apSyncFormLabels(r.org || "", r);
  apSetFormMode(!apBlank(r));
  AP_FORM_EVENTS = apGetEvents(r);
  AP_FORM_DOCS = Array.isArray(r.docs) && r.docs.length ? r.docs.map(d => ({ ...d })) : AP_DEFAULT_DOCS.map(name => ({ name, st: "필요" }));
  AP_FORM_ESSAYS = (id && loadEssays()[id]?.items ? loadEssays()[id].items.map(x => ({ ...x })) : []);
  apRenderEventsForm();
  apRenderDocsForm();
  apRenderEssayForm();
  if ($("apFormLinks")){
    const linkedJob = id && id.startsWith("j:") ? apJob(id.slice(2)) : null;
    const intelHit = r.org ? findHospitalIntel(r.org) : null;
    $("apFormLinks").innerHTML = ((linkedJob?.url || r.url) ? `<a class="btn sm" title="${esc(linkedJob?.field || r.title || "")}" href="${esc(safeUrl(linkedJob?.url || r.url))}" target="_blank" rel="noopener">원래 공고 ↗</a>` : "") +
      (intelHit ? `<button type="button" class="btn sm" id="apOpenIntelBtn">병원 상세 ›</button>` : "");
    $("apOpenIntelBtn")?.addEventListener("click", () => openIntelSheet(r.org));
  }
  $("apDel").hidden = !id;
  $("apDel").textContent = "삭제"; delete $("apDel").dataset.sure;
  AP_OPEN_STATE = apFormState(); AP_DROP_AT = 0;
  $("apForm").hidden = false;
  $("apForm").scrollIntoView({ block: "nearest" });
}
// 백업 글에 든 자소서를 넣는다. 기록 번호나 병원 이름이 맞는 지원 기록에 붙이고, 이 기기에서 더 나중에 고친 자소서는 덮지 않는다
function esImport(src){
  const all = loadEssays(), apps = loadApps(); let n = 0;
  Object.entries(src || {}).forEach(([key, e]) => {
    const items = (e?.items || []).filter(x => x && ((x.q || "").trim() || (x.a || "").trim())).map(x => ({ q: String(x.q || ""), max: Number(x.max || 0), a: String(x.a || "") }));
    if (!items.length) return;
    const id = apps[key] && !apps[key].del ? key : Object.keys(apps).find(k => !apps[k].del && apps[k].org === e.org);
    if (!id) return;
    const old = all[id];
    if (old?.items?.length && (Number(old.ts || 0) >= Number(e.ts || 0) || JSON.stringify(old.items) === JSON.stringify(items))) return;
    all[id] = { org: apps[id].org, items, ts: Date.now() }; n++;
  });
  if (n) saveEssays(all);
  return n;
}
function apImportText(text){
  const all = loadApps(); let n = 0; const importBase = Date.now();
  const add = (r, id) => {
    if (!r.org || r.del) return;
    r.term = r.term || apTermOf(r.applied);
    id = id || "i:" + [r.term, r.org, r.role || "", r.applied || ""].join("|");
    // 공고에서 만든 기록(j:)이 이미 있으면 같은 지원을 한 줄 더 만들지 않는다
    if (!all[id]) id = Object.keys(all).find(k => { const x = all[k]; return x && !x.del && r.applied && x.org === r.org && x.applied === r.applied && (x.role || "") === (r.role || ""); }) || id;
    const old = all[id] && !all[id].del ? all[id] : null;
    if (old && r.ts && Number(old.ts || 0) >= Number(r.ts)) return;
    // 엑셀에는 일정·서류 칸이 없다. 빈 칸이 이미 적어 둔 내용을 지우지 않게 채워진 칸만 덮는다
    const filled = old && !r.ts ? Object.fromEntries(Object.entries(r).filter(([k, v]) => k === "s" ? (v || []).some(Boolean) : v !== "" && v != null)) : r;
    const next = { ...(old || {}), ...filled };
    if (old && apLive({ [id]: old }) === apLive({ [id]: next })) return;
    const at = Number(r.at || old?.at || 0) || (importBase + n);
    all[id] = { ...next, at, ts: importBase + n }; n++; // 예전 시각을 그대로 두면 동기화 때 지운 기록으로 되돌아간다
  };
  const t = text.trim(); let essays = null;
  if (t.startsWith("{") || t.startsWith("[")){
    let j; try { j = JSON.parse(t); } catch (e) { try { j = JSON.parse(t.replace(/[\u201c\u201d]/g, '"')); } catch (e2) { return -1; } }
    if (!Array.isArray(j) && j._essays){ essays = j._essays; delete j._essays; }
    if (Array.isArray(j)) j.forEach(r => add(r)); else Object.entries(j).forEach(([id, r]) => { if (r && !r.del) add(r, id); });
  } else {
    const date = v => { const m = /(\d{4})\D+(\d{1,2})\D+(\d{1,2})/.exec(v || ""); return m ? `${m[1]}-${m[2].padStart(2,"0")}-${m[3].padStart(2,"0")}` : ""; };
    t.split(/\n/).forEach(line => {
      const c = line.split("\t").map(x => x.trim());
      if (/^\d+$/.test(c[0])) c.shift();
      if (c.length < 2 || c[0] === "기업명") return;
      add({ org:c[0], size:c[1]||"", role:c[2]||"", type:c[3]||"", exam:c[4]||"", s:[c[5]||"",c[6]||"",c[7]||"",c[8]||""], applied:date(c[9]), due:date(c[10]), memo: c.length > 11 ? c[c.length-1] : "" });
    });
  }
  if (n){ storeApps(all); scheduleSyncPush(); }
  const m = essays ? esImport(essays) : 0;
  if (n || m) renderApps();
  return n + m;
}
function apJob(jobId){ return (APP.docs.jobs || []).find(x => x.id === jobId) || (APP.docs.alt_jobs || []).find(x => x.id === jobId); }
function apDue(j){ return j && j.deadline && j.deadline < "2090" ? j.deadline.slice(0,10) : ""; }
function apBlank(r){ return !r.applied && !(r.s || []).some(Boolean); }
// 공고 제목을 그대로 넣지 않고 엑셀 양식의 직무·고용형태 값으로 맞춘다
function apRoleOf(j){
  const t = `${j.field || ""} ${j.dept || ""}`;
  return "방사선사(" + (/핵의학/.test(t) ? "핵의학" : /방사선종양|방종|치료방사선/.test(t) ? "방사선종양" : /초음파/.test(t) ? "초음파" : /검진/.test(t) ? "건강검진" : "통합/영상의학") + ")";
}
function apTypeOf(j){
  const t = `${j.field || ""} ${ELIG[j.id]?.emp || ""} ${j.type || ""}`;
  if (/채용연계/.test(t)) return "채용연계형 인턴";
  if (/채용전환|전환형/.test(t)) return "채용전환형 인턴";
  if (/체험형/.test(t)) return "체험형 인턴";
  if (/인턴/.test(t)) return "인턴";
  if (/정규직·계약직/.test(t)) return "";  // 둘 다 뽑는 공고는 사용자가 고른다
  if (/계약|휴직|대체|기간제|임시/.test(t)) return "계약직";
  return /정규|일반직/.test(t) ? "정규직" : "";
}
function apTeamOf(title){ return (String(title || "").match(/([가-힣]+?)\s*(?:팀|과|센터|실)(?=[\s()\[\],·]|$)/) || [])[1] || ""; }
// 같은 병원이 같은 날 마감하는 다른 공고(영상의학팀·핵의학팀 등)를 지원한 것으로 보지 않게 직무·고용형태·팀까지 맞춘다
function apSameJob(r, j){
  const due = apDue(j);
  if (!r || r.del || !due || r.due !== due || normOrgKey(r.org) !== normOrgKey(j.org)) return false;
  if (r.role && r.role !== apRoleOf(j)) return false;
  const type = apTypeOf(j), a = apTeamOf(r.title), b = apTeamOf(j.field);
  return !(r.type && type && r.type !== type) && !(a && b && a !== b);
}
function apNewRec(j){
  const size = { "상급종합":"상급종합병원", "2차대학":"대학병원", "일반종합":"종합병원", "공공·의료원":"공공의료기관" }[j.tier] || "";
  const { defExam } = apStageSlots(j.org, {});
  return { org: j.org, size, role: apRoleOf(j), type: apTypeOf(j), exam: defExam || "", s: ["","","",""], applied: "", due: apDue(j), term: apTermOf(apDue(j)), memo: "", at: Date.now(), url: j.url || "", title: j.field || "" };
}
// 별표 = 지원 예정. 지원일은 비워 두고, 지원 전 기록은 별표를 빼면 같이 지운다 (지원한 기록은 남긴다)
function apOnStar(jobId, on){
  const key = "j:" + jobId, cur = loadApps()[key], j = apJob(jobId);
  if (on && j && (!cur || cur.del || cur.ts === 1)) apPut(key, apNewRec(j));
  else if (!on && cur && !cur.del && apBlank(cur)) apPut(key, { ...cur, del: true, delAt: Date.now() });
}
// 이미 별표한 공고를 채워 넣고, 공고 마감일이 바뀌면 따라간다.
// 별표만 해둔(지원 예정) 공고가 마감되면 자동으로 정리한다 (실제 지원한 기록은 마감 후에도 유지).
// 자동으로 만든 기록은 ts를 1로 둬서 다른 기기에서 직접 고친 내용이 항상 이긴다
function apFromStars(){
  const all = loadApps(); let changed = false;
  const live = Object.values(all).filter(r => r && !r.del);
  const expiredBmIds = [];
  Object.entries(APP.bookmarks || {}).forEach(([id, b]) => {
    const j = apJob(id), key = "j:" + id, cur = all[key];
    if (!b || !b.starred) return;
    // 공고가 마감됐고 실제 지원 기록이 없다면, 일주일 동안 "지원했어?"를 물은 뒤 별표(지원 예정)를 해제한다
    if (j && dleft(j) < 0){
      if (planDaysPast(cur || {}, j) <= PLAN_ASK_DAYS) return;
      const applied = cur && !cur.del && !apBlank(cur);
      if (!applied && !b.memo && (!b.stage || b.stage === "지원예정")){
        expiredBmIds.push(id);
      }
      if (cur && !cur.del && apBlank(cur)){
        all[key] = { ...cur, del: true, delAt: Date.now(), ts: Date.now() };
        changed = true;
      }
      return;
    }
    if (!j || all[key]) return;
    if (live.some(r => apSameJob(r, j))) return;
    all[key] = { ...apNewRec(j), at: Date.parse(String(b.updated || "").replace(" ", "T")) || Date.now(), ts: 1 }; changed = true;
  });
  Object.entries(all).forEach(([id, r]) => {
    if (r.del) return;
    const j = id.startsWith("j:") ? apJob(id.slice(2)) : null;
    // 별표(지원 예정)만 해두고 공고가 마감된 기록은 자동 정리
    if (isExpiredPlan(r, j)){
      all[id] = { ...r, del: true, delAt: Date.now(), ts: Date.now() };
      if (id.startsWith("j:")){
        const bm = getBookmark(id.slice(2));
        if (bm.starred && !bm.memo && (!bm.stage || bm.stage === "지원예정")) expiredBmIds.push(id.slice(2));
      }
      changed = true;
      return;
    }
    if (!id.startsWith("j:")) return;
    const due = apDue(j);
    if (j?.url && !r.url){ r.url = j.url; r.title = j.field || ""; changed = true; }  // 공고가 목록에서 빠져도 다시 열 수 있게
    if (due && r.due !== due){ r.due = due; changed = true; }
    if (!r.at){ r.at = Date.parse(String(APP.bookmarks?.[id.slice(2)]?.updated || "").replace(" ", "T")) || Date.now(); changed = true; }
    // 예전에 공고 제목이 그대로 들어간 기록은 양식 값으로 고친다
    if (j && r.role === j.field){ r.role = apRoleOf(j); r.type = apTypeOf(j) || r.type; changed = true; }
  });
  if (changed){ storeApps(all); scheduleSyncPush(); renderApps(); if (typeof renderPrepTab === "function") renderPrepTab(); }
  if (expiredBmIds.length){
    [...new Set(expiredBmIds)].forEach(id => saveBookmark(id, { starred: false, stage: "" }));
  }
}
function apFromJob(jobId, stage, justApplied=false){
  if (!["지원완료","서류합격","면접"].includes(stage)) return;
  const j = apJob(jobId); if (!j) return;
  const all = loadApps();
  let key = "j:" + jobId, old = all[key];
  if (!old || old.del){
    const match = Object.entries(all).find(([, r]) => apSameJob(r, j));
    if (match){ key = match[0]; old = match[1]; }
  }
  const r = old && !old.del ? { ...old } : apNewRec(j);
  const wasBlank = apBlank(r);
  if (justApplied || !r.applied){
    r.applied = apToday();
    r.term = apTermOf(r.applied);
  }
  r.s = [...(r.s || ["","","",""])];
  while (r.s.length < 4) r.s.push("");
  if (!r.s[0]) r.s[0] = stage === "지원완료" ? "대기" : "합격";
  if (justApplied || wasBlank) r.at = Date.now();
  apPut(key, r);
}
function apMerge(remote){
  const all = loadApps(); let changed = false, newer = false;
  Object.entries(remote || {}).forEach(([id, r]) => { if (r && Number(r.ts || 0) > Number(all[id]?.ts || 0)){ all[id] = r; changed = true; } });
  Object.entries(all).forEach(([id, r]) => { if (Number(r.ts || 0) > Number(remote?.[id]?.ts || 0)) newer = true; });
  if (changed){ storeApps(all); renderApps(); if (typeof renderPrepTab === "function") renderPrepTab(); if (APP.docs?.jobs?.length) try { renderJobs(); } catch (e) {} }
  return newer;
}
// 공고에서 만든 기록(j:)을 지원 현황에서 고치면 공고 목록의 별표·단계도 맞춘다
function apSyncStage(key, r){
  if (!key || !key.startsWith("j:")) return;
  const id = key.slice(2), bm = getBookmark(id), want = r.del ? "" : apBlank(r) ? "지원예정" : "지원완료";
  if (stageOf(bm) === want) return;
  saveBookmark(id, { starred: !!want, stage: want }).then(() => renderJobs()).catch(() => {});
}
// 원래 쓰던 엑셀 양식(빈 틀: apps_template.xlsx)에 기록을 채워 내려받는다. 틀은 압축하지 않은 zip이라 라이브러리 없이 고친다
const CRC = Array.from({ length: 256 }, (_, n) => { for (let k = 0; k < 8; k++) n = n & 1 ? 0xedb88320 ^ (n >>> 1) : n >>> 1; return n >>> 0; });
function zipCrc(b){ let c = 0xffffffff; for (let i = 0; i < b.length; i++) c = CRC[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xffffffff) >>> 0; }
function zipRead(buf){
  const v = new DataView(buf), u = new Uint8Array(buf); let e = u.length - 22; while (v.getUint32(e, true) !== 0x06054b50) e--;
  let p = v.getUint32(e + 16, true); const files = [];
  for (let i = 0; i < v.getUint16(e + 10, true); i++){
    const size = v.getUint32(p + 20, true), nl = v.getUint16(p + 28, true), off = v.getUint32(p + 42, true);
    const name = new TextDecoder().decode(u.subarray(p + 46, p + 46 + nl));
    const start = off + 30 + v.getUint16(off + 26, true) + v.getUint16(off + 28, true);
    files.push({ name, data: u.slice(start, start + size) });
    p += 46 + nl + v.getUint16(p + 30, true) + v.getUint16(p + 32, true);
  }
  return files;
}
function zipWrite(files){
  const parts = [], central = []; let off = 0;
  const head = (len, fill) => { const a = new Uint8Array(len); fill(new DataView(a.buffer)); return a; };
  files.forEach(f => {
    const name = new TextEncoder().encode(f.name), crc = zipCrc(f.data), n = f.data.length;
    const lh = head(30, v => { v.setUint32(0, 0x04034b50, true); v.setUint16(4, 20, true); v.setUint32(10, 0x21 << 16, true); v.setUint32(14, crc, true); v.setUint32(18, n, true); v.setUint32(22, n, true); v.setUint16(26, name.length, true); });
    const ch = head(46, v => { v.setUint32(0, 0x02014b50, true); v.setUint16(4, 20, true); v.setUint16(6, 20, true); v.setUint32(12, 0x21 << 16, true); v.setUint32(16, crc, true); v.setUint32(20, n, true); v.setUint32(24, n, true); v.setUint16(28, name.length, true); v.setUint32(42, off, true); });
    parts.push(lh, name, f.data); central.push(ch, name); off += 30 + name.length + n;
  });
  const csize = central.reduce((a, x) => a + x.length, 0);
  const end = head(22, v => { v.setUint32(0, 0x06054b50, true); v.setUint16(8, files.length, true); v.setUint16(10, files.length, true); v.setUint32(12, csize, true); v.setUint32(16, off, true); });
  return new Blob([...parts, ...central, end], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}
function xlsxSet(xml, ref, value){
  return xml.replace(new RegExp(`<c r="${ref}"([^>]*?)(?:/>|>[\\s\\S]*?</c>)`), (_, attrs) => {
    const a = attrs.replace(/\s+t="[^"]*"/, "");
    if (value === "" || value == null) return `<c r="${ref}"${a}/>`;
    if (typeof value === "number") return `<c r="${ref}"${a}><v>${value}</v></c>`;
    const t = String(value).replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f]/g, "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    return `<c r="${ref}"${a} t="inlineStr"><is><t xml:space="preserve">${t}</t></is></c>`;
  });
}
async function apXlsxExport(){
  // B6: 화면 목록(inView)과 동일한 기준으로 필터링하고, 지원일 오름차순으로 정렬해 새 기록이 맨 밑에 추가되게 한다
  const inView = r => !AP_TERM || r.term === AP_TERM || (AP_PICK === null && ((apBlank(r) && r.term > AP_TERM)));
  const rows = Object.entries(loadApps())
    .map(([id, r], idx) => [id, r, idx])
    .filter(([id, r]) => r && !r.del && !isExpiredPlan(r, id.startsWith("j:") ? apJob(id.slice(2)) : null) && inView(r))
    .sort((a, b) => apCompareAsc(a[1], b[1], a[2], b[2]))
    .map(([, r]) => r);
  if (!rows.length){ toast("내보낼 지원 기록이 없습니다.", "err"); return; }
  const res = await fetch("./apps_template.xlsx", { cache: "no-store" }); if (!res.ok) throw new Error("template");
  const files = zipRead(await res.arrayBuffer());
  const sheet = files.find(f => f.name === "xl/worksheets/sheet1.xml");
  let xml = new TextDecoder().decode(sheet.data);
  const serial = d => d ? Math.round((Date.parse(d) - Date.UTC(1899, 11, 30)) / 86400000) : "";
  const terms = [...new Set(rows.map(r => r.term))];
  const title = terms.length === 1 && terms[0] ? terms[0].replace(" ", "년 ") : "전체 시기";
  xml = xlsxSet(xml, "A1", title);
  xml = xlsxSet(xml, "I1", apToday());
  rows.slice(0, 70).forEach((r, i) => {
    const s = r.s || [];
    const v = { B: r.org, C: r.size, D: r.role, E: r.type, F: r.exam, G: s[0], H: s[1], I: s[2], J: s[3], K: serial(r.applied), L: serial(r.due), O: r.memo };
    Object.entries(v).forEach(([col, val]) => { xml = xlsxSet(xml, col + (9 + i), val || ""); });
  });
  sheet.data = new TextEncoder().encode(xml);
  const blob = zipWrite(files), name = `취업 지원현황 ${title} ${apToday()}.xlsx`;
  const over = rows.length > 70 ? " (양식이 70줄이라 앞의 70건만)" : "";
  if (LOCAL_MODE){
    // 맥 앱 창은 내려받기가 안 되므로 앱이 다운로드 폴더에 저장한다
    const b64 = await new Promise(ok => { const fr = new FileReader(); fr.onload = () => ok(String(fr.result).split(",")[1]); fr.readAsDataURL(blob); });
    const out = await api("/api/export-xlsx", { name, data: b64 });
    if (!out.ok) throw new Error("save");
    toast(`다운로드 폴더에 저장했습니다: ${out.name}${over}`, "ok");
  } else {
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    toast(`${name} 내려받기${over}`, "ok");
  }
}

function initApps(){
$("tApps").addEventListener("click", () => {
  setTab("apps"); apFromStars(); renderApps();
  if (!SIM_PARAMS){
    fetch("./sim_params.json", { cache: "no-cache" }).then(r => r.ok ? r.json() : null).then(d => {
      if (d){ SIM_PARAMS = d; renderApps(); }
    }).catch(() => {});
  }
  if (loadSyncConfig() && Date.now() - SYNC_LAST_PULL_MS > 10000) syncPullAndMerge(true, true);
});
// 직접 추가할 때 병원을 고르면 열려 있는 공고의 마감일과 병원별 실제 전형 라벨을 맞춘다
$("apOrg").addEventListener("change", () => {
  const org = $("apOrg").value.trim();
  const { defExam } = apStageSlots(org, { exam: $("apExam").value });
  if (!$("apExam").value && defExam) $("apExam").value = defExam;
  apSyncFormLabels(org, { exam: $("apExam").value, s: [0,1,2,3].map(i => $("apS"+i).value) });
  if ($("apDue").value) return;
  const k = normOrgKey(org);
  const due = (APP.docs.jobs || []).filter(j => k && normOrgKey(j.org) === k && dleft(j) >= 0).map(apDue).filter(Boolean).sort()[0];
  if (due) $("apDue").value = due;
});
$("apExam").addEventListener("change", () => {
  apSyncFormLabels($("apOrg").value.trim(), { exam: $("apExam").value, s: [0,1,2,3].map(i => $("apS"+i).value) });
});
$("apTerm").addEventListener("change", () => { const v = $("apTerm").value; AP_PICK = v === apTermOf() ? null : v; renderApps(); });
// 지원일(없으면 마감일)을 고치면 시기도 날짜에 맞춘다
["apApplied","apDue"].forEach(f => $(f).addEventListener("change", () => { const d = $("apApplied").value || $("apDue").value; if (d) $("apTermIn").value = apTermOf(d); }));
$("apAdd").addEventListener("click", () => apOpen(null));
$("apModePlan")?.addEventListener("click", () => {
  apSetFormMode(false);
  $("apApplied").value = "";
  if ($("apS0").value === "대기") $("apS0").value = "";
});
$("apModeApplied")?.addEventListener("click", () => {
  apSetFormMode(true);
  if (!$("apApplied").value) $("apApplied").value = apToday();
  if (!$("apS0").value) $("apS0").value = "대기";
  $("apTermIn").value = apTermOf($("apApplied").value);
});
$("apEventAdd")?.addEventListener("click", () => {
  AP_FORM_EVENTS.push({ kind: "1차 면접", date: "", time: "", place: "" });
  apRenderEventsForm();
});
$("apDocAddBtn")?.addEventListener("click", () => {
  const nm = ($("apDocNew")?.value || "").trim(); if (!nm) return;
  AP_FORM_DOCS.push({ name: nm, st: "필요" });
  $("apDocNew").value = "";
  apRenderDocsForm();
});
$("apEssayAdd")?.addEventListener("click", () => {
  AP_FORM_ESSAYS.push({ q: "", max: 500, a: "" });
  apRenderEssayForm();
});
$("apEssayCopyFrom")?.addEventListener("change", () => {
  const srcId = $("apEssayCopyFrom").value; if (!srcId) return;
  const src = loadEssays()[srcId];
  if (src?.items?.length){
    src.items.forEach(it => AP_FORM_ESSAYS.push({ ...it }));
    apRenderEssayForm();
    toast(`${src.items.length}개 문항을 불러왔어요.`, "ok");
  }
  $("apEssayCopyFrom").value = "";
});
$("apCancel").addEventListener("click", () => { if (apKeepDraft()) return; $("apForm").hidden = true; });
$("apForm").addEventListener("submit", e => {
  e.preventDefault();
  const prev = AP_EDIT ? loadApps()[AP_EDIT] : null;
  const r = { ...(prev || {}) }; AP_FIELDS.forEach((f, i) => { r[AP_KEYS[i]] = $(f).value.trim(); });
  if (!r.org) return;
  r.s = [0,1,2,3].map(i => $("apS" + i).value);
  // 다중 일정 events[] 정리 및 구 next/nextWhat 동기화 (AP_FORM_EVENTS만 단일 소스)
  const evs = AP_FORM_EVENTS.filter(ev => ev.date && ev.kind);
  evs.sort((a, b) => (a.date || "").localeCompare(b.date || "") || (a.time || "").localeCompare(b.time || ""));
  r.events = evs;
  const firstUpcoming = evs.find(ev => ev.date >= apToday()) || evs[0];
  if (firstUpcoming){ r.next = firstUpcoming.date; r.nextWhat = firstUpcoming.kind; }
  else { r.next = ""; r.nextWhat = ""; }
  r.docs = AP_FORM_DOCS.filter(d => d && d.name);
  // 지원 예정에서 전형 상태(예: 서류 대기)만 바꾼 경우 지원일을 오늘로 자동 기록한다
  if (prev && apBlank(prev) && !r.applied && r.s.some(Boolean)) r.applied = apToday();
  r.term = r.term || apTermOf(r.applied || r.due);
  if (prev && apBlank(prev) && !apBlank(r)) r.at = Date.now();
  const saveId = AP_EDIT || "a:" + Date.now().toString(36) + Math.random().toString(36).slice(2,6);
  // 자소서 별도 저장소(rad_tracker_essays.json) 갱신
  const cleanEs = AP_FORM_ESSAYS.filter(x => (x.q || "").trim() || (x.a || "").trim());
  const allEs = loadEssays();
  if (cleanEs.length || allEs[saveId]){
    allEs[saveId] = { org: r.org, items: cleanEs, ts: Date.now() };
    saveEssays(allEs, true);
  }
  $("apForm").hidden = true;
  apPut(saveId, r);
  apSyncStage(AP_EDIT, r);
  toast("지원 기록을 저장했어요.", "ok");
});
// 맥 앱 창에서는 confirm()이 뜨지 않아서, 한 번 더 누르면 삭제한다
$("apDel").addEventListener("click", () => {
  if (!AP_EDIT) return;
  const b = $("apDel");
  if (b.dataset.sure !== AP_EDIT){ b.dataset.sure = AP_EDIT; b.textContent = "한 번 더 누르면 삭제"; return; }
  $("apForm").hidden = true; apPut(AP_EDIT, { ...loadApps()[AP_EDIT], del: true, delAt: Date.now() });
  apSyncStage(AP_EDIT, { del: true }); toast("지원 기록을 지웠어요. 백업·휴지통에서 되살릴 수 있어요.", "ok");
});
$("apXlsx").addEventListener("click", () => apXlsxExport().catch(() => toast("엑셀 내보내기에 실패했습니다. 앱을 다시 켜고 시도해 주세요.", "err")));
$("apIoBtn").addEventListener("click", () => { $("apIo").hidden = !$("apIo").hidden; if (!$("apIo").hidden) renderSafety(); });
$("apImport").addEventListener("click", () => {
  const n = apImportText($("apIoText").value);
  if (n > 0){ $("apIoText").value = ""; $("apIo").hidden = true; }
  toast(n > 0 ? `${n}건을 가져왔습니다.` : "가져올 새 기록이 없습니다. 형식을 확인하세요.", n > 0 ? "ok" : "err");
});
$("apExport").addEventListener("click", async () => {
  const txt = JSON.stringify({ ...loadApps(), _essays: loadEssays() });
  $("apIoText").value = txt;
  try { await navigator.clipboard.writeText(txt); toast("백업 글을 복사했습니다.", "ok"); } catch (e) { $("apIoText").select(); }
});
renderApps();
}
