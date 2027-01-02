"""지원 현황 자동 테스트. 가짜 동기화 저장소를 두고 두 기기를 흉내 낸다. 실제 GitHub·개인 데이터는 쓰지 않는다."""
import functools, http.server, json, pathlib, sys, tempfile, threading
from playwright.sync_api import sync_playwright

DOCS = pathlib.Path(__file__).resolve().parent.parent / "docs"

class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(DOCS)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{srv.server_port}/"
gist = {"content": "", "down": False}

def fake_gist(route):
    if gist["down"]:
        return route.fulfill(status=500, body="down")
    if route.request.method == "PATCH":
        files = json.loads(route.request.post_data)["files"]
        if "rad_tracker_sync.json" in files:
            gist["content"] = files["rad_tracker_sync.json"]["content"]
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps({"files": {"rad_tracker_sync.json": {"content": gist["content"]}}}))

def device(browser):
    ctx = browser.new_context(service_workers="block", accept_downloads=True)
    ctx.route("https://api.github.com/**", fake_gist)
    ctx.add_init_script("localStorage.setItem('radSyncConfig', localStorage.getItem('radSyncConfig') || JSON.stringify({token:'test-token',gist_id:'testgist'}))")
    page = ctx.new_page()
    page.errors = []
    page.on("pageerror", lambda e: page.errors.append(str(e)))
    page.goto(URL)
    page.wait_for_function("typeof apPut === 'function' && SYNC_LAST_PULL_MS > 0 && !SYNC_BUSY", timeout=30000)
    page.click("#tApps")
    return page

def add(page, org):
    page.click("#apAdd"); page.fill("#apOrg", org); page.click("#apForm button[type=submit]")
    page.wait_for_timeout(2200)

def sync(page):
    page.wait_for_function("!SYNC_BUSY")
    page.evaluate("syncPullAndMerge(true, true)")
    page.wait_for_timeout(300)

def names(page):
    return sorted(page.locator("#apList .ap-item b").all_inner_texts())

with sync_playwright() as p:
    b = p.chromium.launch()
    a, c = device(b), device(b)

    add(a, "A병원"); add(c, "B병원"); sync(a); sync(c)
    assert names(a) == names(c) == ["A병원", "B병원"], (names(a), names(c))
    print("ok 두 기기에서 번갈아 저장해도 기록이 남는다")

    gist["down"] = True
    add(a, "C병원")
    assert "올리기 실패" in a.inner_text("#apCode"), a.inner_text("#apCode")
    gist["down"] = False
    sync(a); sync(c)
    assert "실패" not in a.inner_text("#apCode") and "C병원" in names(c)
    print("ok 올리기 실패를 보여주고, 다시 맞추면 올라간다")

    a.locator("#apList .ap-item", has_text="B병원").click()
    a.click("#apDel"); a.click("#apDel"); a.wait_for_timeout(2200); sync(c)
    assert "B병원" not in names(c)
    a.click("#apIoBtn"); a.locator("[data-undel]").first.click(); a.wait_for_timeout(2200); sync(c)
    assert "B병원" in names(c), names(c)
    print("ok 지운 기록을 휴지통에서 되살린다")

    a.locator("#apList .ap-item", has_text="A병원").click()
    a.fill("#apOrg", "잘못고침"); a.click("#apForm button[type=submit]"); a.wait_for_timeout(2200)
    a.locator("[data-bak]").first.click(); a.wait_for_timeout(2200); sync(c)
    assert "A병원" in names(c) and "잘못고침" not in names(c), names(c)
    print("ok 잘못 고친 기록을 자동 백업으로 되돌린다")

    with a.expect_download() as d:
        a.click("#apXlsx")
    import openpyxl
    out = pathlib.Path(tempfile.mkdtemp()) / "out.xlsx"; d.value.save_as(out)
    ws = openpyxl.load_workbook(out).active
    got = sorted(ws.cell(r, 2).value for r in range(9, 79) if ws.cell(r, 2).value)
    assert got == ["A병원", "B병원", "C병원"], got
    print("ok 엑셀 내보내기")

    a.evaluate("errLog('t', 'ghp_abcDEF123 RADSYNC1:zzz')")
    assert "abcDEF123" not in a.evaluate("localStorage.getItem('radErrors')")
    print("ok 오류 기록에 토큰이 남지 않는다")

    bad = a.evaluate("""async () => {
      const P = await (await fetch('./sim_params.json')).json();
      const base = {toeic:900,gpa:4.0,exp_tier:'무경력',exp_months:0,degree:'4년제',track:'정규직',kuksi:'',has_ri:false,dept:'영상의학과',certs:{}};
      const out = [];
      for (const [n, hp] of Object.entries(P.hospitals)) for (const track of ['정규직','계약직']) {
        const run = o => predictHospital(n, P.model, hp, {...base, track, ...o});
        const [lo, mid, hi] = [run({toeic:700,gpa:3.2}), run({}), run({toeic:990,gpa:4.5})];
        const inRange = x => x.prob >= 0 && x.prob <= 100 && x.range_low <= x.prob + 0.05 && x.prob <= x.range_high + 0.05;
        if (![lo, mid, hi].every(inRange) || lo.prob > mid.prob || mid.prob > hi.prob) out.push([n, track, lo.prob, mid.prob, hi.prob]);
      }
      return out.slice(0, 10);
    }""")
    assert not bad, bad
    print("ok 서류 통과 추정: 모든 병원에서 0~100 범위이고 스펙이 오르면 낮아지지 않는다")

    golden = json.loads((pathlib.Path(__file__).resolve().parent / "sim_golden.json").read_text(encoding="utf-8"))
    drift = a.evaluate("""async (golden) => {
      const P = await (await fetch('./sim_params.json')).json();
      const diffs = [];
      for (const [cid, spec] of Object.entries(golden)) {
        for (const [hosp, exp] of Object.entries(spec.expected)) {
          const hp = P.hospitals[hosp];
          if (!hp) { diffs.push([cid, hosp, 'missing hospital']); continue; }
          const r = predictHospital(hosp, P.model, hp, spec.profile);
          const prob = Number(r.prob.toFixed(2));
          if (Math.abs(prob - exp.prob) > 0.1 || !!r.cut_failed !== exp.cut_failed || !!r.pf_pass !== exp.pf_pass || !!r.exp_failed !== exp.exp_failed) {
            diffs.push([cid, hosp, { got: { prob, cut_failed: !!r.cut_failed, pf_pass: !!r.pf_pass, exp_failed: !!r.exp_failed }, exp }]);
          }
        }
      }
      return diffs;
    }""", golden)
    assert not drift, f"서류 통과 추정 고정값 변경 감지: {drift}"
    print("ok 서류 통과 추정: 예시 스펙 5종 고정값 일치")

    ctx = b.new_context(service_workers="block", viewport={"width": 390, "height": 800})
    v = ctx.new_page(); v.errors = []
    v.on("pageerror", lambda e: v.errors.append(str(e)))
    v.goto(URL)
    v.wait_for_selector("#jobsBody [data-star-id], [data-star-id]")
    assert v.is_visible("#firstGuide")
    v.click("#fgClose"); v.reload(); v.wait_for_selector("[data-star-id]")
    assert not v.is_visible("#firstGuide")
    print("ok 처음 켠 기기에만 시작 안내가 뜬다")

    star = v.locator("[data-star-id]:visible").first
    jid = star.get_attribute("data-star-id")
    org = v.evaluate("id => APP.docs.jobs.find(j => j.id === id).org", jid)
    planned = lambda: v.evaluate("Object.values(loadApps()).filter(r => !r.del).map(r => r.org)")
    star.click(); v.wait_for_timeout(500)
    assert org in planned(), (org, planned())
    v.click("#tApps")
    assert org in v.inner_text("#apList")
    v.click("#tJobs"); v.locator(f'[data-star-id="{jid}"]').first.click(); v.wait_for_timeout(500)
    assert org not in planned(), (org, planned())
    print("ok 별표를 누르면 지원 현황에 담기고, 풀면 빠진다")

    v.click('#fTierPills [data-jtier=""]')
    v.click('#fTierPills [data-jtier="상급종합"]')
    assert v.evaluate("[...JOB_TIERS]") == ["상급종합"]
    orgs = v.locator("[data-star-id]:visible").evaluate_all("els => els.map(e => APP.docs.jobs.find(j => j.id === e.dataset.starId).tier)")
    assert orgs and set(orgs) == {"상급종합"}, set(orgs)
    print("ok 등급 버튼을 누르면 그 등급 공고만 남는다")

    v.evaluate("""() => {
      const d = n => new Date(Date.now() + 9*3600e3 + n*864e5).toISOString().slice(0, 10);
      renderApBoard([["x", {org:"가까운병원", s:[], due:d(3)}], ["y", {org:"먼병원", s:[], due:d(40)}],
                     ["z", {org:"면접병원", s:["합격"], next:d(1), nextWhat:"1차 면접"}]]);
    }""")
    txt = v.evaluate("$('apBoard').textContent")
    assert "가까운병원" in txt and "먼병원" not in txt and txt.index("면접병원") < txt.index("가까운병원"), txt
    print("ok 다가오는 일정은 3주 안의 것을 날짜순으로 보여준다")
    v.evaluate("""() => renderApBoard([["n", {org:"이번병원", s:["대기"], applied:"2027-01-01", term:"이번"}],
                                        ["o", {org:"지난병원", s:["대기"], applied:"2026-12-01", term:"지난"}]], r => r.term === "이번")""")
    txt = v.evaluate("$('apBoard').textContent")
    assert "이번병원" in txt and "지난병원" not in txt, txt
    print("ok 결과 기다리는 중은 고른 시기의 기록만 보여준다")

    v.evaluate("openIntelSheet('세브란스병원')"); v.wait_for_selector(".sheet-sec.is-fold")
    v.locator(".sheet-sec.is-fold .sheet-sec-title").first.click()
    assert v.locator(".sheet-sec .sheet-sec-title[aria-expanded=true]").count() == 1
    print("ok 폰에서는 병원 창 항목이 접혀 있고 누르면 펴진다")
    v.click("#btnCloseSheet")

    # 메모/단계에서 '지원함' 저장 → 공고 '서류 결과 대기' · 지원 현황(오늘/대기) · 취준 가이드 '서류 대기' 연동
    v.click("#tJobs"); v.click('#fTierPills [data-jtier=""]')
    v.wait_for_selector("[data-bm-open]:visible")
    memo_btn = v.locator("[data-bm-open]:visible").first
    mjid = memo_btn.get_attribute("data-bm-open")
    memo_btn.click()
    v.select_option(f"#bmStage_{mjid}", "지원완료")
    v.fill(f"#bmMemo_{mjid}", "자소서 제출 완료")
    v.click(f'[data-bm-save="{mjid}"]')
    v.wait_for_timeout(400)
    app_rec = v.evaluate("id => loadApps()['j:' + id]", mjid)
    today_kst = v.evaluate("apToday()")
    assert app_rec and app_rec.get("applied") == today_kst and (app_rec.get("s") or [""])[0] == "대기", app_rec
    pill_txt = v.locator(f'tr.job-row .stage-pill[data-bm-open="{mjid}"]').first.inner_text()
    assert "서류" in pill_txt and "대기" in pill_txt, pill_txt
    v.click("#tPrep"); v.wait_for_timeout(300)
    assert "서류 대기" in v.inner_text("#prepCheatGrid") or "서류" in v.inner_text("#prepCheatGrid")
    v.click("#tAlt"); v.wait_for_selector("#altTrackGrid .acard", timeout=10000)
    assert v.locator("#altTrackGrid .acard").count() >= 10
    print("ok 공고 메모 '지원함' 저장 시 지원 현황·취준 가이드·타직종 탭이 정상 연동된다")

    assert not a.errors and not c.errors and not v.errors, (a.errors, c.errors, v.errors)
    b.close()
print("전부 통과")
sys.exit(0)
