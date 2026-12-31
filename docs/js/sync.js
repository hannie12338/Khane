// 맥·폰 동기화 (비공개 Gist). index.html 의 함수($, esc, toast …)를 호출 시점에 쓴다. 여기서는 선언만 하고 바로 실행하는 코드는 두지 않는다.
// ===== Mac <-> Mobile Secret Gist Sync =====
const SYNC_CFG_KEY = "radSyncConfig";
const SYNC_META_KEY = "radSyncMeta";
const SYNC_GIST_FILE = "rad_tracker_sync.json";
const SYNC_ESSAYS_FILE = "rad_tracker_essays.json";
const FAV_HOSPS_KEY = "radFavHospitals";
function loadFavHospitals(){ try { const a = JSON.parse(localStorage.getItem(FAV_HOSPS_KEY) || "[]"); return Array.isArray(a) ? a : []; } catch (e) { return []; } }
function saveFavHospitals(arr, fromSync=false){
  safeLsSet(FAV_HOSPS_KEY, JSON.stringify([...new Set(arr.filter(Boolean))]));
  if (!fromSync){
    const meta = loadSyncMeta(); meta.fav_ts = Date.now(); saveSyncMeta(meta);
    scheduleSyncPush();
  }
}
async function syncEssays(cfg, gist, canWrite){
  if (typeof loadEssays !== "function") return;
  const raw = await readGistFileContent(gist?.files?.[SYNC_ESSAYS_FILE], canWrite ? cfg.token : "");
  let remote = {};
  try { if (raw) remote = JSON.parse(raw) || {}; } catch (e) {}
  const newer = esMerge(remote);
  if (canWrite && newer){
    const res = await fetch(`https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}`, {
      method: "PATCH",
      headers: { "Authorization": `Bearer ${cfg.token}`, "Accept": "application/vnd.github+json", "Content-Type": "application/json" },
      body: JSON.stringify({ files: { [SYNC_ESSAYS_FILE]: { content: JSON.stringify(loadEssays()) } } }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  }
}
let SYNC_PUSH_TIMER = null;
let SYNC_BUSY = false;
let SYNC_LAST_PULL_MS = 0;

// 맥 앱에만 있는 병원 후기 요약은 공개 파일에 올리지 않고, 비공개 Gist 로만 내 폰에 보낸다
const SYNC_INTEL_FILE = "rad_tracker_intel.json";
const PRIV_INTEL_KEY = "radPrivIntel";
const PRIV_FIELDS = ["summary","total_items","latest_date","salary","interview","spec","conversion","culture","tips","infra"];
let PRIV_INTEL = null;
try { PRIV_INTEL = JSON.parse(localStorage.getItem(PRIV_INTEL_KEY) || "null"); } catch (e) {}
function hasChatIntel(){ return LOCAL_MODE || !!PRIV_INTEL; }
function buildPrivIntel(){
  const hospitals = {};
  Object.entries(APP.intel?.hospitals || {}).forEach(([name, h]) => {
    const keep = {};
    PRIV_FIELDS.forEach(k => { if (h[k] !== undefined) keep[k] = h[k]; });
    if (Object.keys(keep).length) hospitals[name] = keep;
  });
  return { v: 1, hospitals, general: APP.intel?.general || [], interview_meta: APP.intel?.interview_meta || null };
}
function withPrivIntel(intel){
  if (LOCAL_MODE || !PRIV_INTEL || !intel) return intel;
  const hospitals = { ...(intel.hospitals || {}) };
  Object.entries(PRIV_INTEL.hospitals || {}).forEach(([name, extra]) => {
    if (hospitals[name]) hospitals[name] = { ...hospitals[name], ...extra };
  });
  const out = { ...intel, hospitals, general: PRIV_INTEL.general || intel.general };
  if (PRIV_INTEL.interview_meta) out.interview_meta = PRIV_INTEL.interview_meta;
  return out;
}
function setPrivIntel(obj){
  PRIV_INTEL = obj;
  try {
    if (obj) localStorage.setItem(PRIV_INTEL_KEY, JSON.stringify(obj));
    else localStorage.removeItem(PRIV_INTEL_KEY);
  } catch (e) {}
}
// 맥: 바뀐 경우에만 올린다 / 폰: 받아서 화면에 합친다
async function syncIntel(cfg, gist){
  const file = gist?.files?.[SYNC_INTEL_FILE];
  let raw = file?.content || "";
  if (file?.truncated && file.raw_url) raw = await (await fetch(file.raw_url, { cache:"no-store" })).text();
  if (LOCAL_MODE){
    const mine = buildPrivIntel();
    if (!Object.keys(mine.hospitals).length) return;
    const text = JSON.stringify(mine);
    if (text === raw) return;
    const res = await fetch(`https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}`, {
      method: "PATCH",
      headers: { "Authorization": `Bearer ${cfg.token}`, "Accept": "application/vnd.github+json", "Content-Type": "application/json" },
      body: JSON.stringify({ files: { [SYNC_INTEL_FILE]: { content: text } } }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
  } else if (raw && raw !== JSON.stringify(PRIV_INTEL)){
    setPrivIntel(JSON.parse(raw));
    APP.intel = withPrivIntel(APP.intel);
    renderIntelTab();
  }
}

function loadSyncConfig(){
  try {
    const raw = localStorage.getItem(SYNC_CFG_KEY);
    if (!raw) return null;
    const obj = JSON.parse(raw);
    if (obj && obj.token && obj.gist_id) return obj;
  } catch (e) {}
  return null;
}
function saveSyncConfig(cfg){
  try {
    if (cfg) localStorage.setItem(SYNC_CFG_KEY, JSON.stringify(cfg));
    else localStorage.removeItem(SYNC_CFG_KEY);
  } catch (e) {}
  updateSyncIndicator();
}
function loadSyncMeta(){
  try {
    const raw = localStorage.getItem(SYNC_META_KEY);
    if (raw){
      const m = JSON.parse(raw);
      return { bm_ts: (m && m.bm_ts) || {}, sim_ts: Number(m?.sim_ts || 0), tiers_ts: Number(m?.tiers_ts || 0), tier_multi_ts: Number(m?.tier_multi_ts || 0), prep_ts: Number(m?.prep_ts || 0), fav_ts: Number(m?.fav_ts || 0) };
    }
  } catch (e) {}
  return { bm_ts: {}, sim_ts: 0, tiers_ts: 0, tier_multi_ts: 0, prep_ts: 0, fav_ts: 0 };
}
function saveSyncMeta(m){
  try { localStorage.setItem(SYNC_META_KEY, JSON.stringify(m)); } catch (e) {}
}
function markSyncMeta(field){
  const m = loadSyncMeta();
  m[field] = Date.now();
  saveSyncMeta(m);
}
function markSyncBmTs(id, ts){
  const m = loadSyncMeta();
  m.bm_ts[id] = ts || Date.now();
  saveSyncMeta(m);
}
function parseTsAny(val){
  if (typeof val === "number" && isFinite(val)) return val;
  if (!val) return 0;
  const s = String(val).trim().replace(" ", "T");
  const d = Date.parse(s.includes("+") || s.endsWith("Z") ? s : s + "+09:00");
  return isNaN(d) ? 0 : d;
}
function encodeSyncCode(token, gistId){
  return "RADSYNC1:" + btoa(JSON.stringify({ t: token, g: gistId }));
}
function decodeSyncCode(raw){
  let cleaned = String(raw || "").replace(/[\s\u200B-\u200D\uFEFF]+/g, "");
  // QR 연결 링크를 통째로 붙여넣어도 되게 (%3A 같은 글자를 풀어 준다)
  if (/%[0-9A-F]{2}/i.test(cleaned)){ try { cleaned = decodeURIComponent(cleaned); } catch (e) {} }
  const m = cleaned.match(/radsync1:([A-Za-z0-9+/=_-]+)/i);
  if (!m) return null;
  let b64 = m[1].replace(/-/g, "+").replace(/_/g, "/");
  while (b64.length % 4) b64 += "=";
  try {
    const obj = JSON.parse(atob(b64));
    if (obj && typeof obj.t === "string" && obj.t.trim() && typeof obj.g === "string" && obj.g.trim()){
      return { token: obj.t.trim(), gist_id: obj.g.trim() };
    }
  } catch (e) {}
  return null;
}
function updateSyncIndicator(){
  const dot = $("dSync");
  if (!dot) return;
  const cfg = loadSyncConfig();
  dot.className = "dot " + (cfg ? (cfg.err ? "err" : "ok") : "muted");
}
// 동기화가 실패하면 화면에 남기고, 올리기는 1분 뒤 다시 시도한다
function syncFailed(what, e){
  const cfg = loadSyncConfig(); if (!cfg) return;
  errLog("동기화 " + what, e?.message || e);
  // 401·404는 토큰이 만료됐거나 저장소에 접근할 수 없다는 뜻이라 다시 눌러도 안 된다
  cfg.err = { at: Date.now(), what, auth: /HTTP (401|404)\b/.test(String(e?.message || e)) };
  saveSyncConfig(cfg); renderApps();
  if (what === "올리기" && !cfg.err.auth){ clearTimeout(SYNC_PUSH_TIMER); SYNC_PUSH_TIMER = setTimeout(() => { syncPushNow(true); }, 60000); }
}
// 토큰을 바꾸면 새 토큰을 옛 토큰으로 잠가 저장소에 남겨 둔다.
// 옛 토큰을 가진 다른 기기는 다음 동기화 때 이걸 열어 새 토큰으로 스스로 바꾼다 (다시 붙여넣을 필요 없음)
const SYNC_KEY_FILE = "rad-sync-key.json";
const b64e = u8 => btoa(String.fromCharCode(...u8));
const b64d = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
async function tokDigest(prefix, tok){ return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(prefix + tok))); }
async function tokTag(tok){ return Array.from((await tokDigest("radsync-tag:", tok)).slice(0, 12), b => b.toString(16).padStart(2, "0")).join(""); }
async function tokKey(tok){ return crypto.subtle.importKey("raw", await tokDigest("radsync-key:", tok), "AES-GCM", false, ["encrypt", "decrypt"]); }
async function sealToken(oldTok, newTok){
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv }, await tokKey(oldTok), new TextEncoder().encode(newTok)));
  return { from: await tokTag(oldTok), iv: b64e(iv), ct: b64e(ct), at: Date.now() };
}
async function openToken(entry, tok){
  try { return new TextDecoder().decode(await crypto.subtle.decrypt({ name: "AES-GCM", iv: b64d(entry.iv) }, await tokKey(tok), b64d(entry.ct))); }
  catch (e) { return ""; }
}
// 저장소 읽기. 토큰이 거절되면 토큰 없이 읽고(비밀 Gist는 주소만 알면 읽힘) 다른 기기가 남긴 새 토큰을 찾아본다
async function gistFetch(cfg){
  const url = `https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}?t=${Date.now()}`;
  const res = await fetch(url, { cache: "no-store", headers: { "Authorization": `Bearer ${cfg.token}`, "Accept": "application/vnd.github+json" } });
  if (res.ok) return { g: await res.json(), token: cfg.token };
  if (res.status !== 401 && res.status !== 403) throw new Error(`HTTP ${res.status}`);
  const anon = await fetch(url, { cache: "no-store", headers: { "Accept": "application/vnd.github+json" } });
  if (!anon.ok) throw new Error(`HTTP ${res.status}`);
  const g = await anon.json();
  try {
    const list = JSON.parse(g?.files?.[SYNC_KEY_FILE]?.content || "[]");
    let tok = cfg.token;
    for (let i = 0; i < 6; i++){
      const tag = await tokTag(tok), e = Array.isArray(list) && list.find(x => x && x.from === tag);
      const nt = e ? await openToken(e, tok) : "";
      if (!nt || nt === tok) break;
      tok = nt;
    }
    if (tok !== cfg.token){
      const r2 = await fetch(url, { cache: "no-store", headers: { "Authorization": `Bearer ${tok}`, "Accept": "application/vnd.github+json" } });
      if (r2.ok) return { g: await r2.json(), token: tok, handed: true };
    }
  } catch (e) { console.warn("새 토큰 찾기 실패", e); }
  return { g, token: cfg.token, authBad: true };
}
// 다른 기기가 바꾼 토큰을 받아 이 기기에 저장한다
function adoptHandedToken(token){
  const cur = loadSyncConfig(); if (!cur || cur.token === token) return;
  const next = { ...cur, token }; delete next.err; saveSyncConfig(next);
  toast("다른 기기에서 바꾼 토큰으로 자동으로 다시 연결했어요.", "ok");
}
async function readGistFileContent(file, token){
  if (!file) return "";
  if (file.truncated && file.raw_url){
    const r = await fetch(file.raw_url, { cache: "no-store", headers: token ? { "Authorization": `Bearer ${token}` } : {} });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return await r.text();
  }
  return file.content || "";
}
// 마지막으로 서버와 맞춘 목록. 이것과 비교해 두 기기에서 따로 더하고 뺀 것을 모두 살린다
const SYNC_BASE_KEY = "radSyncBase";
function loadSyncBase(){
  try { const b = JSON.parse(localStorage.getItem(SYNC_BASE_KEY) || "null"); if (b && b.gist === loadSyncConfig()?.gist_id) return b; } catch (e) {}
  return null;
}
function saveSyncBase(d){
  safeLsSet(SYNC_BASE_KEY, JSON.stringify({ gist: loadSyncConfig()?.gist_id || "", prep_hosps: d.prep_hosps || [], prep_checks: d.prep_checks || {}, fav_hospitals: d.fav_hospitals || [] }));
}
function mergeList3(base, mine, theirs){
  const b = new Set(base), m = new Set(mine), t = new Set(theirs);
  return [...new Set([...theirs, ...mine])].filter(x => m.has(x) && t.has(x) || (!b.has(x) && (m.has(x) || t.has(x))));
}
function mergeMap3(base, mine, theirs){
  const out = {}, s = v => JSON.stringify(v);
  new Set([...Object.keys(theirs), ...Object.keys(mine)]).forEach(k => {
    const v = s(mine[k]) === s(base[k]) ? theirs[k] : mine[k];
    if (v !== undefined) out[k] = v;
  });
  return out;
}
const sameJson = (a, b) => { const n = v => JSON.stringify(Array.isArray(v) ? [...v].sort() : Object.entries(v || {}).sort((x, y) => x[0] < y[0] ? -1 : 1)); return n(a) === n(b); };
// 통신하는 사이 연결을 끊거나 다른 코드로 바꿨으면 예전 설정을 되살리지 않는다
function saveSyncConfigIfSame(cfg){ const cur = loadSyncConfig(); if (cur && cur.gist_id === cfg.gist_id && cur.token === cfg.token) saveSyncConfig(cfg); }
function buildSyncPayload(){
  const meta = loadSyncMeta();
  const bms = {};
  const curBms = APP.bookmarks || {};
  const allIds = new Set([...Object.keys(curBms), ...Object.keys(meta.bm_ts || {})]);
  const TOMBSTONE_TTL_MS = 90 * 86400000;
  const now = Date.now();
  allIds.forEach(id => {
    const b = curBms[id];
    const ts = Number(meta.bm_ts[id] || 0) || parseTsAny(b?.updated);
    if (b && isBookmarked(b)){
      bms[id] = { starred: !!b.starred, stage: b.stage || "", memo: b.memo || "", ts: ts || now };
    } else if (ts > 0 && (now - ts) < TOMBSTONE_TTL_MS){
      // Tombstone so unstar propagates across devices (pruned after 90 days)
      bms[id] = { starred: false, stage: "", memo: "", ts };
    }
  });
  return {
    version: 1,
    updated_at: now,
    bookmarks: bms,
    sim_profile: loadSimProfile(),
    sim_ts: meta.sim_ts || 0,
    job_tiers: [...JOB_TIERS],
    tiers_ts: meta.tiers_ts || 0,
    job_tier_multi: typeof JOB_TIER_MULTI === "boolean" ? JOB_TIER_MULTI : true,
    tier_multi_ts: meta.tier_multi_ts || 0,
    apps: loadApps(),
    prep_hosps: loadPrepHosps(),
    prep_checks: loadPrepChecks(),
    prep_ts: meta.prep_ts || 0,
    fav_hospitals: loadFavHospitals(),
    fav_ts: meta.fav_ts || 0,
  };
}
async function syncPushNow(silent=true){
  const cfg = loadSyncConfig();
  if (!cfg) return false;
  // 불러오는 중이면 버리지 말고 잠시 뒤 다시 올린다
  if (SYNC_BUSY){ scheduleSyncPush(); return false; }
  SYNC_BUSY = true;
  try {
    // 다른 기기가 먼저 올린 지원 기록을 덮어쓰지 않게, 올리기 직전에 서버 것과 합친다
    let gCur = null;
    {
      const got = await gistFetch(cfg);
      if (got.authBad) throw new Error("HTTP 401");
      if (got.handed){ adoptHandedToken(got.token); cfg.token = got.token; }
      gCur = got.g;
      const raw = await readGistFileContent(gCur?.files?.[SYNC_GIST_FILE], cfg.token);
      if (raw){
        const remote = JSON.parse(raw);
        const r = await mergeRemoteSync(remote);
        apMerge(remote.apps || {});
        if (r.uiChanged){ updateSummaryCards(); drawDeptChips(); renderJobs(); }
      }
    }
    const payload = buildSyncPayload();
    const res = await fetch(`https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}`, {
      method: "PATCH",
      headers: {
        "Authorization": `Bearer ${cfg.token}`,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        files: { [SYNC_GIST_FILE]: { content: JSON.stringify(payload, null, 2) } },
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    saveSyncBase(payload);
    try { await syncEssays(cfg, gCur, true); } catch (e) { console.warn("자소서 동기화 실패", e); }
    cfg.last_sync = Date.now(); delete cfg.err;
    saveSyncConfigIfSame(cfg); renderApps();
    if (!silent) toast("비공개 Gist에 저장했습니다.", "ok");
    return true;
  } catch (e) {
    syncFailed("올리기", e);
    if (!silent) toast("동기화 업로드 실패: 토큰·네트워크를 확인하세요.", "err");
    return false;
  } finally {
    SYNC_BUSY = false;
  }
}
function scheduleSyncPush(){
  if (!loadSyncConfig()) return;
  clearTimeout(SYNC_PUSH_TIMER);
  SYNC_PUSH_TIMER = setTimeout(() => { syncPushNow(true); }, 1200);
}
// 서버 쪽 별표·스펙·고정 필터를 이 기기 것과 합친다 (받을 때와 올리기 직전에 같이 쓴다)
async function mergeRemoteSync(remote){
  let needPush = false, uiChanged = false;
  const meta = loadSyncMeta();
  const curBms = { ...(APP.bookmarks || {}) };
  const remBms = remote.bookmarks || {};
  const allIds = new Set([...Object.keys(curBms), ...Object.keys(remBms), ...Object.keys(meta.bm_ts || {})]);
  const toApplyLocalApi = [];

  allIds.forEach(id => {
    const loc = curBms[id];
    const rem = remBms[id];
    // 맥 앱은 받아 온 별표를 저장할 때 updated 가 '지금'이 된다. 실제로 고친 시각(bm_ts)이 있으면 그것만 믿는다
    const locTs = Number(meta.bm_ts[id] || 0) || parseTsAny(loc?.updated);
    const remTs = Math.max(Number(rem?.ts || 0), parseTsAny(rem?.updated));
    const locActive = isBookmarked(loc);
    const remActive = isBookmarked(rem);

    // 이 기기에서 지웠다면 지운 시각이 서버보다 늦다. 시각이 같은데 여기만 비었으면 저장소가 날아간 것이라 되살린다
    if (rem && (remTs > locTs || (!locActive && remActive && (locTs === 0 || locTs === remTs)))){
      const changed = (!!loc?.starred !== !!rem.starred) || ((loc?.stage||"") !== (rem.stage||"")) || ((loc?.memo||"") !== (rem.memo||""));
      if (remActive){
        curBms[id] = { starred: !!rem.starred, stage: rem.stage || "", memo: rem.memo || "", updated: new Date(remTs || Date.now()).toISOString() };
      } else {
        delete curBms[id];
      }
      meta.bm_ts[id] = remTs || Date.now();
      if (changed){
        uiChanged = true;
        toApplyLocalApi.push({ id, starred: !!rem.starred, stage: rem.stage || "", memo: rem.memo || "" });
      }
    } else if (locActive && (!rem || locTs > remTs || remTs === 0)){
      if (!meta.bm_ts[id]) meta.bm_ts[id] = locTs || Date.now();
      needPush = true;
    }
  });

  if (uiChanged){
    APP.bookmarks = curBms;
    if (LOCAL_MODE){
      for (const item of toApplyLocalApi){
        try { await api("/api/bookmarks", item); } catch (e) { delete meta.bm_ts[item.id]; } // 저장 못 한 것은 다음에 다시 받는다
      }
    } else {
      try { localStorage.setItem("radBookmarks", JSON.stringify(curBms)); } catch (e) {}
    }
  }

  // Merge sim profile
  const remSimTs = Number(remote.sim_ts || 0);
  if (remote.sim_profile && remSimTs > (meta.sim_ts || 0)){
    const mergedProf = { ...SIM_DEFAULTS, ...remote.sim_profile };
    saveSimProfile(mergedProf, true);
    writeSimForm(mergedProf);
    meta.sim_ts = remSimTs;
    if (SIM_PARAMS) runSimAll();
  } else if ((meta.sim_ts || 0) > remSimTs){
    needPush = true;
  }

  // Merge pinned job tiers
  const remTiersTs = Number(remote.tiers_ts || 0);
  if (Array.isArray(remote.job_tiers) && remTiersTs > (meta.tiers_ts || 0)){
    JOB_TIERS = new Set(remote.job_tiers.filter(x => typeof x === "string" && x));
    saveJobTiers(true);
    syncJobTierPills();
    meta.tiers_ts = remTiersTs;
    uiChanged = true;
  } else if ((meta.tiers_ts || 0) > remTiersTs){
    needPush = true;
  }

  // Merge job tier multi-select setting
  const remMultiTs = Number(remote.tier_multi_ts || 0);
  if (typeof remote.job_tier_multi === "boolean" && remMultiTs > (meta.tier_multi_ts || 0)){
    if (typeof applyJobTierMulti === "function") applyJobTierMulti(remote.job_tier_multi, true);
    meta.tier_multi_ts = remMultiTs;
  } else if ((meta.tier_multi_ts || 0) > remMultiTs){
    needPush = true;
  }

  // Merge prep checklist & pinned prep hospitals
  const base = loadSyncBase();
  const remPrepTs = Number(remote.prep_ts || 0);
  if (base && Array.isArray(remote.prep_hosps) && remote.prep_checks && typeof remote.prep_checks === "object"){
    const hosps = mergeList3(base.prep_hosps, loadPrepHosps(), remote.prep_hosps);
    const checks = mergeMap3(base.prep_checks, loadPrepChecks(), remote.prep_checks);
    const changed = !sameJson(hosps, loadPrepHosps()) || !sameJson(checks, loadPrepChecks());
    if (changed){ savePrepHosps(hosps, true); savePrepChecks(checks, true); }
    if (!sameJson(hosps, remote.prep_hosps) || !sameJson(checks, remote.prep_checks)){ meta.prep_ts = Date.now(); needPush = true; }
    else meta.prep_ts = remPrepTs;
    if (changed && typeof renderPrepTab === "function") renderPrepTab();
  } else if (remPrepTs > (meta.prep_ts || 0) && (Array.isArray(remote.prep_hosps) || remote.prep_checks)){
    if (Array.isArray(remote.prep_hosps)) savePrepHosps(remote.prep_hosps, true);
    if (remote.prep_checks && typeof remote.prep_checks === "object") savePrepChecks(remote.prep_checks, true);
    meta.prep_ts = remPrepTs;
    if (typeof renderPrepTab === "function") renderPrepTab();
  } else if ((meta.prep_ts || 0) > remPrepTs){
    needPush = true;
  }

  // Merge favorite hospitals (2-7)
  const remFavTs = Number(remote.fav_ts || 0);
  if (base && Array.isArray(remote.fav_hospitals)){
    const favs = mergeList3(base.fav_hospitals, loadFavHospitals(), remote.fav_hospitals);
    if (!sameJson(favs, loadFavHospitals())){ saveFavHospitals(favs, true); uiChanged = true; }
    if (!sameJson(favs, remote.fav_hospitals)){ meta.fav_ts = Date.now(); needPush = true; }
    else meta.fav_ts = remFavTs;
  } else if (remFavTs > (meta.fav_ts || 0) && Array.isArray(remote.fav_hospitals)){
    saveFavHospitals(remote.fav_hospitals, true);
    meta.fav_ts = remFavTs;
    uiChanged = true;
  } else if ((meta.fav_ts || 0) > remFavTs){
    needPush = true;
  }

  saveSyncMeta(meta);
  saveSyncBase(remote);
  return { needPush, uiChanged };
}
async function syncPullAndMerge(pushBackIfNewer=true, silent=true){
  const cfg = loadSyncConfig();
  if (!cfg || SYNC_BUSY) return false;
  SYNC_BUSY = true;
  SYNC_LAST_PULL_MS = Date.now();
  let needPush = false;
  let uiChanged = false;
  let rawContent = "";
  try {
    const got = await gistFetch(cfg);
    if (got.handed){ adoptHandedToken(got.token); cfg.token = got.token; }
    const authBad = !!got.authBad;
    const g = got.g;
    rawContent = await readGistFileContent(g?.files?.[SYNC_GIST_FILE], authBad ? "" : cfg.token);
    if (!rawContent){
      needPush = true;
    } else {
      const r = await mergeRemoteSync(JSON.parse(rawContent));
      if (r.needPush) needPush = true;
      if (r.uiChanged) uiChanged = true;
    }

    apAdopt();
    let remoteApps = {};
    try { remoteApps = JSON.parse(rawContent || "{}").apps || {}; } catch (e) {}
    if (apMerge(remoteApps)) needPush = true;

    if (!authBad){ try { await syncIntel(cfg, g); } catch (e) { console.warn("병원 후기 동기화 실패", e); } }
    try { await syncEssays(cfg, g, !authBad); } catch (e) { console.warn("자소서 동기화 실패", e); }
    // 토큰이 거절돼도 받아 오기는 됐다. 올리기만 막혀 있다는 표시를 남긴다
    if (authBad){ cfg.err = { at: Date.now(), what: "올리기", auth: true }; needPush = false; }
    else { cfg.last_sync = Date.now(); delete cfg.err; }
    saveSyncConfigIfSame(cfg);
    renderApps();
    if (uiChanged){
      updateSummaryCards();
      drawDeptChips();
      renderJobs();
    }
    SYNC_BUSY = false;
    if (pushBackIfNewer && needPush){
      if (!await syncPushNow(true) && !silent){ toast("받아 오기는 됐지만 올리기에 실패했어요. 잠시 뒤 다시 시도해요.", "err"); return true; }
    }
    if (!silent) toast("동기화를 완료했습니다.", "ok");
    return true;
  } catch (e) {
    SYNC_BUSY = false;
    syncFailed("받기", e);
    if (!silent) toast("동기화 불러오기 실패: 코드·토큰을 확인하세요.", "err");
    return false;
  }
}
async function createSecretGistAndConnect(token){
  const tok = String(token || "").trim();
  if (!tok){ toast("GitHub 토큰을 입력하세요.", "err"); return; }
  const payload = buildSyncPayload();
  try {
    const res = await fetch("https://api.github.com/gists", {
      method: "POST",
      headers: {
        "Authorization": `Bearer ${tok}`,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        description: "RadTracker Private Sync (bookmarks, specs, filters)",
        public: false,
        files: { [SYNC_GIST_FILE]: { content: JSON.stringify(payload, null, 2) } },
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (!data?.id) throw new Error("No gist id");
    saveSyncConfig({ token: tok, gist_id: data.id, last_sync: Date.now() });
    apAdoptAll(); renderApps(); scheduleSyncPush();
    toast("비공개 Gist 생성 및 연결 완료! 페어링 코드를 폰에 입력하세요.", "ok");
    openSyncModal();
  } catch (e) {
    toast("Gist 생성 실패: 토큰에 gist 권한이 있는지 확인하세요.", "err");
  }
}
// 페어링 코드로 이 기기를 연결한다 (붙여넣기·QR 링크 둘 다 여기로)
async function connectSyncCode(parsed){
  // 먼저 Gist 유효성(토큰·ID·네트워크)을 검증한 뒤에만 설정 저장 및 로컬 기록 이관 수행
  try {
    // 예전 코드여도 토큰이 바뀐 기록을 따라가 최신 토큰으로 연결한다
    const got = await gistFetch(parsed);
    if (got.authBad) throw new Error("HTTP 401");
    parsed = { ...parsed, token: got.token };
  } catch (e) {
    toast("페어링 코드 또는 토큰 확인 실패: 기존 로컬 기록은 안전하게 유지됩니다.", "err");
    return false;
  }
  const prevCfg = loadSyncConfig();
  saveSyncConfig({ ...parsed, last_sync: 0 });
  apAdoptAll(true);
  const ok = await syncPullAndMerge(true, false);
  if (!ok){ saveSyncConfig(prevCfg); return false; }
  apCleanupOldKeys();
  keepStorage();
  return true;
}
// 브라우저가 저장 공간을 정리할 때 이 사이트 기록(연결 정보 포함)은 남겨 달라고 요청한다
function keepStorage(){ try { navigator.storage?.persist?.(); } catch (e) {} }
const PAIR_URL = "https://hannie12338.github.io/Khane/";
function loadQrLib(){
  if (window.qrcode) return Promise.resolve(window.qrcode);
  return new Promise((ok, no) => { const sc = document.createElement("script"); sc.src = "./vendor/qrcode.min.js"; sc.onload = () => ok(window.qrcode); sc.onerror = no; document.head.appendChild(sc); });
}
const IS_IOS_DEV = /iPhone|iPad|iPod/i.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
const IS_STANDALONE_PWA = !!(window.matchMedia?.("(display-mode: standalone)")?.matches || window.navigator.standalone === true);

// QR을 찍어 들어온 링크(#pair=코드)면 바로 연결하고, 주소창에서 코드를 지운다
async function handlePairLink(){
  const m = location.hash.match(/^#pair=(.+)$/); if (!m) return;
  history.replaceState(null, "", location.pathname + location.search);
  const parsed = decodeSyncCode(decodeURIComponent(m[1]));
  if (!parsed){ toast("연결 링크가 잘못됐어요. 맥에서 QR을 다시 띄워 주세요.", "err"); return; }
  const cur = loadSyncConfig();
  if (cur && cur.gist_id === parsed.gist_id && cur.token === parsed.token){
    toast("이미 같은 코드로 연결돼 있어요.", "ok");
    if (IS_IOS_DEV && !IS_STANDALONE_PWA) openSyncModal();
    return;
  }
  if (cur && cur.gist_id !== parsed.gist_id && !confirm("이 기기는 다른 코드에 연결돼 있어요. QR의 코드로 바꿀까요? (이 기기 기록은 합쳐서 옮겨요)")) return;
  toast("QR 코드로 연결하는 중…", "ok");
  if (await connectSyncCode(parsed)){
    if (IS_IOS_DEV && !IS_STANDALONE_PWA){
      toast("Safari 연결 완료! 홈 화면 앱으로 옮기려면 코드를 복사해 앱에서 1번만 연결하세요.", "ok");
      openSyncModal();
    } else {
      toast("연결했어요. 별표·지원 기록을 맞췄어요.", "ok");
    }
  }
}
function openSyncModal(){
  SHEET_HOSP = "";
  const cfg = loadSyncConfig();
  $("sheetTitle").textContent = "Mac ↔ 폰 동기화 (비공개 Gist)";
  setSheetLogo("");
  $("sheetSub").innerHTML = cfg
    ? `<span class="tier-micro t2">연결됨</span><span style="font-size:12px;color:var(--faint)">별표(★)·지원 기록·메모·내 스펙·고정 필터 자동 동기화</span>`
    : `<span class="tier-micro t3">미연결</span><span style="font-size:12px;color:var(--faint)">비공개 GitHub Gist에 개인 데이터만 안전하게 동기화</span>`;

  if (cfg){
    const code = encodeSyncCode(cfg.token, cfg.gist_id);
    const lastTxt = cfg.last_sync ? new Date(cfg.last_sync).toLocaleTimeString("ko-KR", { hour:"2-digit", minute:"2-digit" }) : "기록 없음";
    const iosHandoffBox = (IS_IOS_DEV && !IS_STANDALONE_PWA) ? `
      <div class="exam-box" style="margin-bottom:12px;border-color:var(--accent-line);background:var(--accent-soft)">
        <div class="exam-box-name" style="color:var(--accent)">홈 화면 앱(아이콘)으로 쓰시나요? (1회 옮기기)</div>
        <div class="exam-box-det" style="margin-bottom:8px">
          아이폰은 <b>Safari</b>와 <b>홈 화면에 추가한 앱</b>의 저장소가 분리되어 있어, 홈 화면 앱을 열면 처음 1번은 미연결로 뜹니다.<br>
          ① 아래 <b>페어링 코드 복사</b> → ② 홈 화면 트래커 앱 열기 → ③ 상단 <b>동기화</b> → <b>복사한 코드로 바로 연결</b> (이후엔 영구 유지)
        </div>
        <button type="button" class="btn sm primary" id="btnIosCopyHandoff">페어링 코드 복사 (홈 화면 앱용)</button>
      </div>` : "";
    const remSt = APP.docs?.summary?.remote_alert_status || "";
    const remTxt = remSt === "ok" ? "<b style='color:var(--ok)'>정상 연결</b> (Actions가 폰 별표·일정 직접 읽음)"
      : remSt === "fallback" ? "<b style='color:var(--amber)'>토큰 없이 읽기 중</b> (Actions 비밀값 RAD_SYNC_CODE 갱신 권장)"
      : remSt === "error" ? "<b style='color:var(--danger)'>끊김</b> (Actions 비밀값 RAD_SYNC_CODE 확인 필요)"
      : "미설정 (GitHub Actions RAD_SYNC_CODE 없음)";
    $("sheetBody").innerHTML = `
      ${iosHandoffBox}
      ${cfg.err?.auth ? `<div class="exam-box" style="margin-bottom:12px;border-color:var(--warn)"><div class="exam-box-name" style="color:var(--warn)">GitHub 토큰이 만료됐거나 맞지 않아요</div><div class="exam-box-det">다른 기기 기록은 계속 받아 오고 있어요. 아래 '토큰 바꾸기'에 새 토큰을 넣으면 올리기도 다시 되고, 다른 기기는 다음 동기화 때 새 토큰을 알아서 받아요.</div></div>` : ""}
      <div class="exam-box" style="margin-bottom:12px">
        <div class="exam-box-name">연결 상태</div>
        <div class="exam-box-det">
          · 비공개 Gist ID: <code>${esc(cfg.gist_id.slice(0, 10))}…</code><br>
          · 마지막 동기화: <b>${esc(lastTxt)}</b><br>
          · 원격 알림 상태: ${remTxt}<br>
          · 별표(★)·지원 기록·자소서·찜한 병원·스펙 변경 시 자동 동기화됩니다.<br>
          · 병원 후기·면접 질문: ${LOCAL_MODE ? "이 맥에서 비공개 Gist 로 보냅니다" : (PRIV_INTEL ? `맥에서 받음 (${Object.keys(PRIV_INTEL.hospitals || {}).length}곳)` : "아직 못 받음 — 맥 앱을 한 번 켠 뒤 지금 동기화")}
        </div>
      </div>
      <div class="exam-box" style="margin-bottom:12px">
        <div class="exam-box-name">폰에 연결할 페어링 코드 (1회만 입력)</div>
        <div class="exam-box-det" style="margin-bottom:8px">아래 코드를 복사해 카카오톡 나에게 보내기 등으로 폰에 붙여넣으세요. (타인 공유 금지)</div>
        <input type="password" class="input" id="syncCodeOut" value="${esc(code)}" readonly style="width:100%;font-family:monospace;font-size:12px">
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px">
          <button type="button" class="btn sm primary" id="btnCopySyncCode">페어링 코드 복사</button>
          <button type="button" class="btn sm" id="btnToggleSyncCode">코드 보기</button>
          <button type="button" class="btn sm" id="btnSyncNow">지금 동기화</button>
          <button type="button" class="btn sm" id="btnPairQr">폰·아이패드는 QR로 연결</button>
        </div>
        <div id="pairQrBox" hidden style="margin-top:10px;text-align:center">
          <div id="pairQr" style="display:inline-block;background:#fff;padding:10px;border-radius:10px;line-height:0"></div>
          <div class="exam-box-det" style="margin-top:6px">폰 카메라로 찍으면 트래커가 열리면서 바로 연결돼요. 남에게 보여 주지 마세요.</div>
          <button type="button" class="btn sm" id="btnCopyPairLink" style="margin-top:6px">연결 링크 복사</button>
        </div>
      </div>
      <details class="exam-box" style="margin-bottom:12px"${cfg.err?.auth ? " open" : ""}>
        <summary class="exam-box-name" style="cursor:pointer">토큰 바꾸기 (같은 저장소·기록 유지)</summary>
        <div class="exam-box-det" style="margin:8px 0">
          <a href="https://github.com/settings/tokens/new?scopes=gist&description=RadTracker-Sync" target="_blank" rel="noopener" style="color:var(--accent);font-weight:650">새 토큰 발급 &#8599;</a> (<code>gist</code> 권한만 체크, 만료 기간은 <b>90일~1년</b> 권장) 후 붙여넣으세요.
          한 기기에서만 바꾸면 돼요. 다른 기기는 다음 동기화 때 새 토큰을 알아서 받아요.
        </div>
        <input type="password" class="input" id="syncNewTokenIn" placeholder="ghp_... 새 토큰" style="width:100%;font-family:monospace;font-size:12px">
        <div style="margin-top:8px"><button type="button" class="btn sm" id="btnReplaceToken">토큰 바꾸기</button></div>
      </details>
      <div style="display:flex;justify-content:flex-end">
        <button type="button" class="btn sm" id="btnDisconnectSync" style="color:var(--warn)">이 기기 연결 해제 · 다른 코드로 바꾸기</button>
      </div>
    `;
    $("btnReplaceToken").addEventListener("click", async () => {
      const tok = $("syncNewTokenIn").value.trim();
      if (!tok){ toast("새 토큰을 넣어 주세요.", "err"); return; }
      $("btnReplaceToken").disabled = true;
      try {
        const res = await fetch(`https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}?t=${Date.now()}`, { cache: "no-store", headers: { "Authorization": `Bearer ${tok}`, "Accept": "application/vnd.github+json" } });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const g = await res.json();
        const oldTok = loadSyncConfig()?.token || "";
        let handed = false;
        if (oldTok && oldTok !== tok){
          try {
            let list = []; try { list = JSON.parse(g?.files?.[SYNC_KEY_FILE]?.content || "[]"); } catch (e) {}
            if (!Array.isArray(list)) list = [];
            const tag = await tokTag(oldTok);
            list = list.filter(x => x && x.from !== tag).concat([await sealToken(oldTok, tok)]).slice(-6);
            const w = await fetch(`https://api.github.com/gists/${encodeURIComponent(cfg.gist_id)}`, { method: "PATCH", headers: { "Authorization": `Bearer ${tok}`, "Accept": "application/vnd.github+json", "Content-Type": "application/json" }, body: JSON.stringify({ files: { [SYNC_KEY_FILE]: { content: JSON.stringify(list) } } }) });
            handed = w.ok;
          } catch (e) { console.warn("새 토큰 전달 실패", e); }
        }
        const next = { ...loadSyncConfig(), token: tok }; delete next.err;
        saveSyncConfig(next);
        await syncPullAndMerge(true, true);
        toast(handed ? "토큰을 바꿨어요. 다른 기기는 다음 동기화 때 알아서 새 토큰으로 바뀌어요." : "토큰을 바꿨어요. 다른 기기에는 새 페어링 코드를 넣어 주세요.", "ok");
      } catch (e) {
        toast("이 토큰으로는 저장소를 열 수 없어요. gist 권한과 같은 GitHub 계정인지 확인해 주세요.", "err");
      }
      openSyncModal();
    });
    const copySyncCodeAction = async () => {
      let copied = false;
      try {
        if (navigator.clipboard && navigator.clipboard.writeText){
          await navigator.clipboard.writeText(code);
          copied = true;
        }
      } catch (e) {}
      if (!copied){
        try {
          const ta = document.createElement("textarea");
          ta.value = code;
          ta.style.cssText = "position:fixed;opacity:0;left:-9999px";
          document.body.appendChild(ta);
          ta.focus(); ta.select();
          copied = document.execCommand("copy");
          document.body.removeChild(ta);
        } catch (e) {}
      }
      if (copied){
        toast(IS_IOS_DEV && !IS_STANDALONE_PWA ? "복사 완료! 이제 홈 화면 앱을 열고 동기화 → '복사한 코드로 바로 연결'을 누르세요." : "페어링 코드를 복사했습니다. 폰에 붙여넣으세요.", "ok");
      } else {
        const inp = $("syncCodeOut");
        inp.type = "text"; inp.focus(); inp.select();
        toast("전체 선택 후 복사해 주세요.", "ok");
      }
    };
    $("btnCopySyncCode").addEventListener("click", copySyncCodeAction);
    if ($("btnIosCopyHandoff")) $("btnIosCopyHandoff").addEventListener("click", copySyncCodeAction);
    const pairLink = PAIR_URL + "#pair=" + encodeURIComponent(code);
    $("btnPairQr").addEventListener("click", async () => {
      const box = $("pairQrBox"); box.hidden = !box.hidden; if (box.hidden) return;
      try {
        const q = (await loadQrLib())(0, "M"); q.addData(pairLink); q.make();
        $("pairQr").innerHTML = q.createSvgTag({ cellSize: 4, margin: 2, scalable: true });
        const svg = $("pairQr").querySelector("svg"); if (svg){ svg.style.width = "220px"; svg.style.height = "220px"; }
      } catch (e) { $("pairQr").textContent = "QR을 만들지 못했어요. 아래 링크를 복사해 보내 주세요."; }
    });
    $("btnCopyPairLink").addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(pairLink); toast("연결 링크를 복사했어요. 폰에서 열면 바로 연결돼요.", "ok"); }
      catch (e) { toast("복사가 안 됐어요. QR을 찍어 주세요.", "err"); }
    });
    $("btnToggleSyncCode").addEventListener("click", () => {
      const inp = $("syncCodeOut");
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      $("btnToggleSyncCode").textContent = show ? "숨기기" : "코드 보기";
    });
    $("btnSyncNow").addEventListener("click", async () => {
      $("btnSyncNow").disabled = true;
      await syncPullAndMerge(true, false);
      openSyncModal();
    });
    $("btnDisconnectSync").addEventListener("click", () => {
      saveSyncConfig(null);
      renderApps();
      if (!LOCAL_MODE && PRIV_INTEL){ setPrivIntel(null); location.reload(); return; }
      toast("이 기기의 동기화 연결을 해제했습니다.", "ok");
      openSyncModal();
    });
  } else {
    const standaloneNote = IS_STANDALONE_PWA ? `
      <div class="exam-box" style="margin-bottom:12px;border-color:var(--accent-line);background:var(--accent-soft)">
        <div class="exam-box-name" style="color:var(--accent)">홈 화면 앱은 Safari와 저장소가 별개예요 (1회만 연결)</div>
        <div class="exam-box-det">Safari(또는 맥)에서 페어링 코드나 QR 연결 링크를 복사한 뒤 아래 <b>복사한 코드로 바로 연결</b>을 1번만 누르세요. 홈 화면 앱에 연결하면 이후에는 풀리지 않고 영구 유지됩니다.</div>
      </div>` : "";
    $("sheetBody").innerHTML = `
      ${standaloneNote}
      <div class="exam-box" style="margin-bottom:12px">
        <div class="exam-box-name">이미 다른 기기에서 쓰는 중이면 · 그 기기의 코드 연결</div>
        <div class="exam-box-det" style="margin-bottom:8px">Safari·맥 앱의 '동기화' 창에서 복사한 <code>RADSYNC1:...</code> 코드나 QR 연결 링크를 바로 넣으세요.</div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px">
          <button type="button" class="btn sm primary" id="btnPasteConnect">복사한 코드로 바로 연결</button>
        </div>
        <input type="text" class="input" id="syncCodeIn" placeholder="또는 여기에 직접 붙여넣기 (RADSYNC1:...)" autocomplete="off" autocorrect="off" autocapitalize="off" spellcheck="false" style="width:100%;font-family:monospace;font-size:12px">
        <div style="margin-top:8px">
          <button type="button" class="btn sm" id="btnConnectCode">입력한 코드로 연결 &amp; 동기화</button>
        </div>
      </div>
      <div class="exam-box">
        <div class="exam-box-name">처음 한 번만 · 아직 어떤 기기도 연결 안 했을 때 (새 저장소 만들기)</div>
        <div class="exam-box-det" style="margin-bottom:6px;color:var(--warn,#b45309)">이미 코드가 있으면 이걸 누르지 마세요. 새로 만들면 다른 기기와 기록이 따로 놀아요.</div>
        <div class="exam-box-det" style="margin-bottom:8px">
          1) <a href="https://github.com/settings/tokens/new?scopes=gist&description=RadTracker-Sync" target="_blank" rel="noopener" style="color:var(--accent);font-weight:650">GitHub 토큰 발급 페이지 열기 &#8599;</a> (<code>gist</code> 권한만 체크, Expiration은 <b>No expiration</b>으로 → 하단 Generate token)<br>
          2) 발급된 토큰(<code>ghp_...</code>)을 아래에 넣고 생성 버튼을 누르면 페어링 코드가 만들어집니다.
        </div>
        <input type="password" class="input" id="syncTokenIn" placeholder="ghp_... (gist 권한 토큰)" style="width:100%;font-family:monospace;font-size:12px">
        <div style="margin-top:8px">
          <button type="button" class="btn sm" id="btnCreateGist">비공개 Gist 생성 &amp; 연결</button>
        </div>
      </div>
    `;
    if ($("btnPasteConnect")) $("btnPasteConnect").addEventListener("click", async () => {
      let clip = "";
      try {
        if (navigator.clipboard && navigator.clipboard.readText){
          clip = await navigator.clipboard.readText();
        }
      } catch (e) {}
      if (!clip){
        toast("클립보드 읽기가 막혔어요. 아래 입력칸을 길게 눌러 직접 붙여넣기 해 주세요.", "err");
        $("syncCodeIn")?.focus();
        return;
      }
      const parsed = decodeSyncCode(clip);
      if (!parsed){
        toast("클립보드에 올바른 페어링 코드(RADSYNC1:...)가 없어요. Safari/맥에서 먼저 복사해 주세요.", "err");
        return;
      }
      $("syncCodeIn").value = clip.trim();
      $("btnPasteConnect").disabled = true;
      $("btnConnectCode").disabled = true;
      const ok = await connectSyncCode(parsed);
      if (!ok){ $("btnPasteConnect").disabled = false; $("btnConnectCode").disabled = false; }
      openSyncModal();
    });
    $("btnConnectCode").addEventListener("click", async () => {
      const parsed = decodeSyncCode($("syncCodeIn").value);
      if (!parsed){ toast("올바른 RADSYNC1:... 페어링 코드가 아닙니다.", "err"); return; }
      $("btnConnectCode").disabled = true;
      const ok = await connectSyncCode(parsed);
      if (!ok) $("btnConnectCode").disabled = false;
      openSyncModal();
    });
    $("btnCreateGist").addEventListener("click", async () => {
      $("btnCreateGist").disabled = true;
      await createSecretGistAndConnect($("syncTokenIn").value);
      if ($("btnCreateGist")) $("btnCreateGist").disabled = false;
    });
  }
  $("sheetFootNote").textContent = "토큰과 데이터는 공개 저장소에 올라가지 않으며 각 기기 브라우저와 본인 비공개 Gist에만 저장됩니다.";
  $("sheetFootActs").innerHTML = "";
  showSheetModal();
}
