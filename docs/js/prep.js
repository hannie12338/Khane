// 취준 가이드(중복지원 충돌·치트시트·로컬 일반 후기). 화면 연결은 index.html 이 initPrep()을 부를 때 한다.
const PREP_CONFLICT_GROUPS = [
  { group: "고려대학교의료원", rule: "안암·구로·안산 동일 기간 신규 공채 중복지원 엄격 금지", members: ["고려대학교 안암병원","고려대학교 구로병원","고려대학교 안산병원"] },
  { group: "한림대학교의료원", rule: "산하 5개 병원 통합 공고 — 1개 병원만 선택 지원 가능", members: ["한림대학교성심병원","한림대학교강남성심병원","한림대학교동탄성심병원","한림대학교한강성심병원","한림대학교춘천성심병원"] },
  { group: "순천향대학교 중앙의료원", rule: "서울·부천·천안·구미 동일 시즌 중복지원 엄격 금지", members: ["순천향대학교 서울병원","순천향대학교 부천병원","순천향대학교 천안병원","순천향대학교 구미병원"] },
  { group: "인제대학교 백중앙의료원", rule: "산하 병원 간 중복지원 금지 (1개 병원만 지원)", members: ["인제대학교 부산백병원","인제대학교 해운대백병원","인제대학교 상계백병원","인제대학교 일산백병원"] },
  { group: "차병원그룹", rule: "동일 시즌 내 복수 병원 중복지원 원칙적 불가", members: ["분당차병원","강남차병원","일산차병원","구미차병원"] },
  { group: "이화의료원", rule: "이대목동·이대서울 통합 공채 중복지원 불가", members: ["이대목동병원","이대서울병원"] },
  { group: "중앙대학교의료원", rule: "서울·광명 동일 기간 타 공고 중복지원 엄격 불가", members: ["중앙대학교병원","중앙대학교광명병원"] },
  { group: "부산대학교병원 계열", rule: "본원·양산부산대병원 간 중복지원 엄격 금지", members: ["부산대학교병원","양산부산대학교병원"] },
  { group: "충남대학교병원 계열", rule: "대전 본원·세종충남대병원 동시 채용 중복지원 불가", members: ["충남대학교병원","세종충남대학교병원"] },
  { group: "경북대학교병원 계열", rule: "본원·칠곡경북대병원 동일 직종 중복지원 금지", members: ["경북대학교병원","칠곡경북대학교병원"] },
  { group: "전남대학교병원 계열", rule: "본원·화순·빛고을 통합 공고 동시 복수지원 제한", members: ["전남대학교병원","화순전남대학교병원","빛고을전남대학교병원"] },
  { group: "연세의료원", rule: "신촌·강남·용인 정규직 합격자·대기자 중복지원 원칙적 제한", members: ["세브란스병원","강남세브란스병원","용인세브란스병원"] },
];

const PREP_HOSPS_KEY = "radPrepHosps";
const PREP_CHKS_KEY = "radPrepChecks";

function loadPrepHosps(){
  try { const a = JSON.parse(localStorage.getItem(PREP_HOSPS_KEY) || "[]"); return Array.isArray(a) ? a : []; } catch(e){ return []; }
}
function savePrepHosps(arr, fromSync=false){
  safeLsSet(PREP_HOSPS_KEY, JSON.stringify(arr));
  if (!fromSync){
    const meta = loadSyncMeta(); meta.prep_ts = Date.now(); saveSyncMeta(meta);
    scheduleSyncPush();
  }
}
function loadPrepChecks(){
  try { const o = JSON.parse(localStorage.getItem(PREP_CHKS_KEY) || "{}"); return (o && typeof o === "object") ? o : {}; } catch(e){ return {}; }
}
function savePrepChecks(obj, fromSync=false){
  safeLsSet(PREP_CHKS_KEY, JSON.stringify(obj));
  if (!fromSync){
    const meta = loadSyncMeta(); meta.prep_ts = Date.now(); saveSyncMeta(meta);
    scheduleSyncPush();
  }
}


// 지원 현황(loadApps) + 마감 전 별표 공고 기준으로 취준 가이드 대상 병원과 실시간 진행 상태를 계산한다
function getPrepAppTargets(){
  const jobs = APP.docs?.jobs || [];
  const byId = new Map(jobs.map(j => [j.id, j]));
  const apps = loadApps();
  // name -> { prog, isPlan, at, cls }
  const statusMap = new Map();
  const pickBetter = (name, entry) => {
    const prev = statusMap.get(name);
    if (!prev) { statusMap.set(name, entry); return; }
    // 실제 지원 진행 중 상태가 '지원 예정'보다 우선, 같으면 최근 기록 우선
    if (prev.isPlan && !entry.isPlan) { statusMap.set(name, entry); return; }
    if (!prev.isPlan && entry.isPlan) return;
    if ((entry.at || 0) >= (prev.at || 0)) statusMap.set(name, entry);
  };

  Object.entries(apps).forEach(([id, r]) => {
    if (!r || r.del || !r.org) return;
    const job = id.startsWith("j:") ? byId.get(id.slice(2)) : null;
    if (isExpiredPlan(r, job)) return;
    const prog = apProgress(r);
    if (/탈락|미응시/.test(prog)) return;
    const m = findHospitalIntel(r.org);
    const name = m ? m.name : r.org;
    const isPlan = apBlank(r);
    const label = isPlan ? "★ 지원 예정" : prog.replace(" 결과 ", " ");
    const cls = isPlan ? "s-plan" : /합격/.test(prog) ? "s-pass" : "s-applied";
    pickBetter(name, { prog, label, isPlan, cls, at: Number(r.at || 0) || (r.applied ? Date.parse(r.applied) || 0 : 0) });
  });

  // 지원 현황에 아직 반영되지 않은 마감 전 별표 공고도 보완 포함
  Object.entries(APP.bookmarks || {}).forEach(([id, bm]) => {
    if (!bm || !bm.starred) return;
    const j = byId.get(id);
    if (!j || dleft(j) < 0) return;
    const key = "j:" + id;
    if (apps[key] && !apps[key].del) return; // 이미 위에서 처리됨(탈락/미응시 포함)
    const m = findHospitalIntel(j.org);
    const name = m ? m.name : j.org;
    pickBetter(name, { prog: "지원 예정", label: "★ 지원 예정", isPlan: true, cls: "s-plan", at: 0 });
  });

  return statusMap;
}

function renderPrepTab(){
  if (APP.intel?.partial){ if ($("pPrep") && !$("pPrep").hidden) ensureIntel().then(() => { if (!APP.intel?.partial) renderPrepTab(); }); return; }
  const hmap = APP.intel?.hospitals || {};
  const appStatusMap = getPrepAppTargets();
  const appHosps = [...appStatusMap.keys()].filter(n => hmap[n]);
  const pinnedHosps = loadPrepHosps().filter(n => hmap[n]);
  const allTargets = [...new Set([...appHosps, ...pinnedHosps])];

  const sel = $("prepAddHospSel");
  if (sel && sel.options.length <= 1){
    const ordered = Object.entries(hmap)
      .filter(([, h]) => h.tier !== "일반종합")
      .sort((a, b) => (tierOrder(a[1].tier) - tierOrder(b[1].tier)) || ((b[1].beds||0) - (a[1].beds||0)) || a[0].localeCompare(b[0], "ko"));
    sel.innerHTML = `<option value="">+ 병원 추가해서 치트시트 보기</option>` +
      ordered.map(([n, h]) => `<option value="${esc(n)}">${esc(n)} (${esc(h.tier)})</option>`).join("");
  }

  // 1. Duplicate Application Conflict Checker
  const cfBox = $("prepConflictBox");
  if (cfBox){
    const targetSet = new Set(allTargets);
    const conflicts = PREP_CONFLICT_GROUPS
      .map(g => ({ ...g, hits: g.members.filter(m => targetSet.has(m)) }))
      .filter(g => g.hits.length >= 2);
    if (conflicts.length){
      cfBox.className = "prep-conflict has-warn";
      cfBox.innerHTML = `<strong>중복지원 충돌 경고 (${conflicts.length}건)</strong> — 지원 예정·진행 중인 병원 중 같은 의료원 중복지원 제한이 겹칩니다.
        <ul>${conflicts.map(c => `<li><b>${esc(c.group)}</b>: ${c.hits.map(esc).join(" + ")} → ${esc(c.rule)}</li>`).join("")}</ul>`;
    } else if (allTargets.length){
      cfBox.className = "prep-conflict";
      cfBox.innerHTML = `<strong>중복지원 충돌 없음</strong> · 현재 지원 예정·진행 중인 병원 <b>${allTargets.length}곳</b>을 의료원별 중복지원 규정 12개 기준으로 점검했습니다.`;
    } else {
      cfBox.className = "prep-conflict";
      cfBox.innerHTML = `<strong>중복지원 충돌 검사기 대기 중</strong> · 채용 공고에 별표(★)를 누르거나 지원 현황에 병원을 추가하면 같은 의료원 중복지원 제한을 자동 점검합니다.`;
    }
  }

  // 2. Auto-generated Interview & Essay Cheat-Sheet Cards
  const grid = $("prepCheatGrid");
  if (grid){
    const displayList = allTargets.length ? allTargets : ["서울아산병원", "삼성서울병원", "세브란스병원"].filter(n => hmap[n]);
    const isSample = allTargets.length === 0;
    const pinnedSet = new Set(pinnedHosps);
    grid.innerHTML = (isSample ? `<div style="grid-column:1/-1;font-size:12px;color:var(--faint)">별표(★)하거나 지원 현황에 등록한 병원이 없어 대표 병원 3곳 예시를 표시합니다. 공고에 ★을 누르거나 지원 현황에 추가해 보세요.</div>` : "") +
      displayList.map(name => {
        const h = hmap[name] || {};
        const tm = tierMeta(h.tier || "상급종합");
        const cvVals = (h.core_values?.values || []).slice(0, 5).join(" · ");
        const blTxt = h.blind ? `${BLIND_LABEL[h.blind.type] || "블라인드"} — ${h.blind.note || ""}` : "일반 채용 (학교·학점 기재)";
        const am = h.apply_meta || {};
        const stInfo = appStatusMap.get(name);
        const canRm = pinnedSet.has(name) && !stInfo;
        return `<div class="prep-card">
          <div class="prep-card-top">
            <div>
              <h3>${esc(name)}</h3>
              <div style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:4px">
                <span class="tier-micro ${tm.cls}">${esc(h.tier || "")}</span>
                ${stInfo ? `<span class="stage-pill ${stInfo.cls}">${esc(stInfo.label)}</span>` : ""}
                ${h.beds ? `<span style="font-size:11px;color:var(--faint)">${h.beds}병상</span>` : ""}
              </div>
            </div>
            <div style="display:flex;gap:4px">
              <button type="button" class="btn sm" data-prep-intel="${esc(name)}">상세</button>
              ${canRm ? `<button type="button" class="btn sm" data-prep-rm="${esc(name)}" title="치트시트에서 제거">×</button>` : ""}
            </div>
          </div>
          <div class="prep-kv-box">
            ${h.core_values?.mission ? `<div class="prep-kv"><b>미션</b>${esc(h.core_values.mission)}</div>` : ""}
            ${cvVals ? `<div class="prep-kv"><b>핵심가치</b>${esc(cvVals)}</div>` : ""}
          </div>
          <div class="prep-kv"><b>블라인드</b>${esc(blTxt)}</div>
          ${am.toeic ? `<div class="prep-kv"><b>어학</b>${esc(am.toeic)}</div>` : ""}
          ${am.test ? `<div class="prep-kv"><b>전형·시험</b>${esc(am.test)}</div>` : ""}
          ${am.essay ? `<div class="prep-kv"><b>자소서</b>${esc(am.essay)}</div>` : ""}
          ${h.group_policy ? `<div class="prep-kv" style="color:var(--muted)"><b>중복규정</b>${esc(h.group_policy)}</div>` : ""}
        </div>`;
      }).join("");
    grid.querySelectorAll("[data-prep-intel]").forEach(b => b.addEventListener("click", () => openIntelSheet(b.dataset.prepIntel)));
    grid.querySelectorAll("[data-prep-rm]").forEach(b => b.addEventListener("click", () => {
      savePrepHosps(loadPrepHosps().filter(x => x !== b.dataset.prepRm));
      renderPrepTab();
    }));
  }

  // 3. Local-only general chat notes (Mac app only) — collapsed by default with quick search & compact 1-line accordion items
  const rawGens = hasChatIntel() ? (APP.intel?.general || []) : [];
  const gens = rawGens.map(g => {
    if (!g || typeof g !== "object") return null;
    const cat = String(g.category || (g.tag ? "면접 · 파트별 모음" : "")).trim();
    const title = String(g.title || (g.tag ? String(g.tag).replace(/^면접\s*·\s*/, "") : "")).trim();
    const pts = Array.isArray(g.points) ? g.points.filter(Boolean) : [];
    const txt = String(g.text || "").trim();
    if (!title && !pts.length && !txt) return null;
    return { category: cat || "일반", title: title || "공통 정리", date: g.date || "", points: pts, text: txt };
  }).filter(Boolean).sort((a, b) => String(b.date || "").localeCompare(String(a.date || "")));
  const locSec = $("prepLocalSec");
  if (locSec) locSec.hidden = gens.length === 0;
  if ($("genTotalCnt")) $("genTotalCnt").textContent = `${gens.length}건`;
  if (gens.length){
    const cats = [...new Set(gens.map(g => g.category))];
    if (GEN_CAT && !cats.includes(GEN_CAT)) GEN_CAT = "";
    const nq = ($("genSearch")?.value || "").trim().toLowerCase();
    $("genCatChips").innerHTML = [["","전체",gens.length], ...cats.map(c => [c, c, gens.filter(g => g.category === c).length])].map(([v,l,n]) =>
      `<button type="button" class="chip" data-gc="${esc(v)}" aria-pressed="${GEN_CAT===v}">${esc(l)}<span class="n">${n}</span></button>`
    ).join("");
    $("genCatChips").querySelectorAll("button").forEach(b => b.addEventListener("click", () => { GEN_CAT = b.dataset.gc; renderPrepTab(); }));
    const shown = gens.filter(g => {
      if (GEN_CAT && g.category !== GEN_CAT) return false;
      if (nq && !`${g.category} ${g.title} ${g.points.join(" ")} ${g.text}`.toLowerCase().includes(nq)) return false;
      return true;
    });
    $("genGrid").innerHTML = shown.map(g => {
      let body = "";
      if (g.points.length){
        body = `<ul>${g.points.map(p => `<li>${esc(p)}</li>`).join("")}</ul>`;
      } else if (g.text){
        const lines = g.text.split(/\n+/).map(s => s.trim()).filter(Boolean);
        body = `<ul>${lines.map(l => `<li>${esc(l.replace(/^[-•·]\s*/, ""))}</li>`).join("")}</ul>`;
      }
      return `<details class="gnote-row">
        <summary><span class="gnote-cat">${esc(g.category)}</span><span class="gnote-ttl">${esc(g.title)}</span><span class="gnote-dt">${esc(g.date||"")}</span></summary>
        <div class="gnote-body">${body}</div>
      </details>`;
    }).join("") || `<div style="padding:14px;text-align:center;font-size:12.5px;color:var(--faint)">검색 결과가 없습니다.</div>`;
  }
}


function initPrep(){
$("tPrep").addEventListener("click", () => { setTab("prep"); renderPrepTab(); });
if ($("genSearch")) $("genSearch").addEventListener("input", debounced(() => renderPrepTab(), 120));
if ($("btnPrepAddHosp")) $("btnPrepAddHosp").addEventListener("click", () => {
  const val = $("prepAddHospSel")?.value;
  if (!val) return;
  const cur = loadPrepHosps();
  if (!cur.includes(val)) savePrepHosps([...cur, val]);
  $("prepAddHospSel").value = "";
  renderPrepTab();
});
}
