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

    assert not a.errors and not c.errors, (a.errors, c.errors)
    b.close()
print("전부 통과")
sys.exit(0)
