import Cocoa
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKUIDelegate, WKNavigationDelegate, NSWindowDelegate, WKDownloadDelegate {
    private var window: NSWindow?
    private var webView: WKWebView?
    private var serverProcess: Process?
    // 엑셀·달력(.ics) 내려받기: WKWebView는 직접 처리해야 저장된다
    private var downloadDests: [ObjectIdentifier: URL] = [:]
    // 프로젝트 폴더: 설정(defaults write com.radtracker.desktop projectDir <경로>) → ~/Developer → 예전 위치 순으로 찾는다
    private let projectDir: String = {
        let home = NSHomeDirectory()
        let candidates = [UserDefaults.standard.string(forKey: "projectDir"),
                          home + "/Developer/rad-job-tracker",
                          home + "/.gemini/antigravity/scratch/rad-job-tracker"]
            .compactMap { ($0 as NSString?)?.expandingTildeInPath }
        return candidates.first { FileManager.default.fileExists(atPath: $0 + "/src/app_server.py") }
            ?? home + "/Developer/rad-job-tracker"
    }()
    // 프로젝트 폴더가 없는 맥(맥북 등)에서는 공개 웹 트래커를 연다
    private var isLocal: Bool { FileManager.default.fileExists(atPath: projectDir + "/src/app_server.py") }
    private let webURL = URL(string: "https://hannie12338.github.io/Khane/")!
    private let port: UInt16 = 8765
    private var appURL: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)
        buildMenus()
        buildWindow()
        startServerAndLoad()
        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window?.makeKeyAndOrderFront(nil)
        }
        NSApp.activate(ignoringOtherApps: true)
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return false
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let proc = serverProcess, proc.isRunning {
            proc.terminate()
        }
    }

    private func buildMenus() {
        let mainMenu = NSMenu()

        // App menu
        let appMenuItem = NSMenuItem()
        mainMenu.addItem(appMenuItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "방사선사 채용 트래커 가리기", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "방사선사 채용 트래커 종료", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu

        // Edit menu (essential for Cmd+C / Cmd+V / Cmd+A / Cmd+Z / Cmd+F inside WKWebView!)
        let editMenuItem = NSMenuItem()
        mainMenu.addItem(editMenuItem)
        let editMenu = NSMenu(title: "편집")
        editMenu.addItem(withTitle: "실행 취소", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "다시 실행", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "오려두기", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "복사", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "붙여넣기", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "모두 선택", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenu.addItem(NSMenuItem.separator())
        let findItem = NSMenuItem(title: "페이지에서 찾기", action: #selector(NSTextView.performFindPanelAction(_:)), keyEquivalent: "f")
        findItem.tag = Int(NSTextFinder.Action.showFindInterface.rawValue)
        editMenu.addItem(findItem)
        editMenuItem.submenu = editMenu

        // View menu (Cmd+R reload)
        let viewMenuItem = NSMenuItem()
        mainMenu.addItem(viewMenuItem)
        let viewMenu = NSMenu(title: "보기")
        let reloadItem = NSMenuItem(title: "새로고침", action: #selector(reloadPage), keyEquivalent: "r")
        reloadItem.target = self
        viewMenu.addItem(reloadItem)
        viewMenuItem.submenu = viewMenu

        // Window menu
        let winMenuItem = NSMenuItem()
        mainMenu.addItem(winMenuItem)
        let winMenu = NSMenu(title: "창")
        winMenu.addItem(withTitle: "닫기", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        winMenu.addItem(withTitle: "최소화", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        winMenuItem.submenu = winMenu

        NSApp.mainMenu = mainMenu
    }

    private func buildWindow() {
        let frame = NSRect(x: 0, y: 0, width: 1200, height: 840)
        let win = NSWindow(
            contentRect: frame,
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        win.title = "방사선사 채용 트래커"
        win.minSize = NSSize(width: 820, height: 580)
        win.center()
        win.setFrameAutosaveName("RadTrackerMainWindow")
        win.isReleasedWhenClosed = false
        win.delegate = self

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .default()
        let wv = WKWebView(frame: win.contentView?.bounds ?? frame, configuration: config)
        wv.autoresizingMask = [.width, .height]
        wv.uiDelegate = self
        wv.navigationDelegate = self
        wv.loadHTMLString(
            """
            <!doctype html><html lang="ko"><head><meta charset="utf-8"><style>
            body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;
            font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f6f7f9;color:#556070;font-size:14px}
            @media(prefers-color-scheme:dark){body{background:#0c0d10;color:#9aa3b2}}
            </style></head><body>로컬 트래커 서버를 시작하는 중입니다…</body></html>
            """,
            baseURL: nil
        )

        win.contentView = wv
        win.makeKeyAndOrderFront(nil)
        self.window = win
        self.webView = wv
    }

    @objc private func reloadPage() {
        if let cur = webView?.url, (cur.host == "127.0.0.1" || cur.host == webURL.host) {
            webView?.reloadFromOrigin()
        } else {
            webView?.load(URLRequest(url: isLocal ? appURL : webURL, cachePolicy: .reloadIgnoringLocalCacheData))
        }
    }

    private func isServerUp() -> Bool {
        let sem = DispatchSemaphore(value: 0)
        var healthy = false
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/api/health")!)
        req.timeoutInterval = 0.4
        req.cachePolicy = .reloadIgnoringLocalCacheData
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200,
               let d = data, let s = String(data: d, encoding: .utf8), s.contains("rad-job-tracker") {
                healthy = true
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 0.5)
        return healthy
    }

    private func errorHTML(_ msg: String, detail: String = "", btnText: String = "", btnURL: String = "") -> String {
        let safeDetail = detail
            .replacingOccurrences(of: "&", with: "&amp;")
            .replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;")
        let detBlock = safeDetail.isEmpty ? "" : "<pre>\(safeDetail)</pre>"
        let btnBlock = btnText.isEmpty ? "" : "<button onclick=\"location.href='\(btnURL)'\">\(btnText)</button>"
        return """
        <!doctype html><html lang="ko"><head><meta charset="utf-8"><style>
        body{margin:0;height:100vh;padding:24px;box-sizing:border-box;display:flex;flex-direction:column;gap:12px;align-items:center;justify-content:center;
        font-family:-apple-system,BlinkMacSystemFont,sans-serif;background:#f2f4f8;color:#334155;font-size:14px;text-align:center}
        pre{max-width:640px;max-height:180px;overflow:auto;text-align:left;padding:10px 12px;border-radius:8px;background:#e2e8f0;color:#1e293b;font-size:11.5px;margin:0}
        button{padding:7px 14px;border-radius:8px;border:1px solid #cbd5e1;background:#fff;color:#0f172a;cursor:pointer;font-size:13px;font-weight:600}
        @media(prefers-color-scheme:dark){
          body{background:#0b0d12;color:#d5dbe6}
          pre{background:#13161d;color:#a5b0c2;border:1px solid rgba(255,255,255,0.1)}
          button{background:#1b1f29;color:#f4f6fa;border-color:rgba(255,255,255,0.18)}
        }
        </style></head><body><div>\(msg)</div>\(detBlock)\(btnBlock)</body></html>
        """
    }

    private func startServerAndLoad() {
        if !isLocal {
            reloadPage()
            return
        }
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            if !self.isServerUp() {
                let proc = Process()
                let pyCandidates = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
                let pyPath = pyCandidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) ?? "/usr/bin/python3"
                proc.executableURL = URL(fileURLWithPath: pyPath)
                proc.arguments = ["-u", "\(self.projectDir)/src/app_server.py", "--no-browser"]
                proc.currentDirectoryURL = URL(fileURLWithPath: self.projectDir)
                var env = ProcessInfo.processInfo.environment
                env["PYTHONUNBUFFERED"] = "1"
                proc.environment = env

                let logURL = URL(fileURLWithPath: "\(self.projectDir)/data/app_server.log")
                if let attrs = try? FileManager.default.attributesOfItem(atPath: logURL.path),
                   let sz = attrs[.size] as? NSNumber, sz.int64Value > 2_000_000 {
                    // Trim log over 2MB to keep disk usage bounded
                    let tail = ((try? String(contentsOf: logURL, encoding: .utf8)) ?? "").suffix(65536)
                    try? String(tail).write(to: logURL, atomically: true, encoding: .utf8)
                }
                if !FileManager.default.fileExists(atPath: logURL.path) {
                    FileManager.default.createFile(atPath: logURL.path, contents: nil)
                }
                var logHandle: FileHandle?
                if let fh = try? FileHandle(forWritingTo: logURL) {
                    fh.seekToEndOfFile()
                    proc.standardOutput = fh
                    proc.standardError = fh
                    logHandle = fh
                }

                do {
                    try proc.run()
                    try? logHandle?.close()
                    DispatchQueue.main.async { self.serverProcess = proc }
                } catch {
                    try? logHandle?.close()
                    DispatchQueue.main.async {
                        self.webView?.loadHTMLString(
                            self.errorHTML("로컬 서버 시작 실패", detail: error.localizedDescription),
                            baseURL: nil
                        )
                    }
                    return
                }

                for _ in 0..<40 {
                    if self.isServerUp() || !proc.isRunning { break }
                    Thread.sleep(forTimeInterval: 0.1)
                }
                if !proc.isRunning && !self.isServerUp() {
                    let tail = ((try? String(contentsOf: logURL, encoding: .utf8)) ?? "")
                        .split(separator: "\n").suffix(12).joined(separator: "\n")
                    DispatchQueue.main.async {
                        self.webView?.loadHTMLString(
                            self.errorHTML("로컬 서버가 시작 직후 종료되었습니다.", detail: tail, btnText: "다시 시도", btnURL: "http://127.0.0.1:\(self.port)/"),
                            baseURL: nil
                        )
                    }
                    return
                }
            }

            DispatchQueue.main.async {
                self.webView?.load(URLRequest(url: self.appURL, cachePolicy: .reloadIgnoringLocalCacheData))
            }
        }
    }

    // Open target="_blank" external http/https links in default browser
    func webView(
        _ webView: WKWebView,
        createWebViewWith configuration: WKWebViewConfiguration,
        for navigationAction: WKNavigationAction,
        windowFeatures: WKWindowFeatures
    ) -> WKWebView? {
        if let url = navigationAction.request.url,
           let scheme = url.scheme?.lowercased(),
           scheme == "http" || scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        return nil
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let ns = error as NSError
        // 내려받기로 바뀐 요청이나 취소된 요청은 오류 화면을 띄우지 않는다
        if ns.code == NSURLErrorCancelled || (ns.domain == "WebKitErrorDomain" && ns.code == 102) { return }
        if !isLocal {
            webView.loadHTMLString(
                errorHTML("트래커 사이트를 열지 못했습니다. 인터넷 연결을 확인해 주세요.", btnText: "다시 시도", btnURL: webURL.absoluteString),
                baseURL: nil
            )
            return
        }
        webView.loadHTMLString(
            errorHTML("로컬 서버 연결을 확인하지 못했습니다.", btnText: "다시 연결", btnURL: "http://127.0.0.1:\(port)/"),
            baseURL: nil
        )
    }

    // Open non-localhost links in default browser
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        if navigationAction.shouldPerformDownload {
            decisionHandler(.download)
            return
        }
        if let url = navigationAction.request.url,
           let host = url.host,
           host != "127.0.0.1" && host != "localhost" && !(!isLocal && host == webURL.host) {
            NSWorkspace.shared.open(url)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    // 화면에 띄울 수 없는 파일(엑셀 등)은 내려받는다
    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationResponse: WKNavigationResponse,
        decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void
    ) {
        decisionHandler(navigationResponse.canShowMIMEType ? .allow : .download)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func download(
        _ download: WKDownload,
        decideDestinationUsing response: URLResponse,
        suggestedFilename: String,
        completionHandler: @escaping (URL?) -> Void
    ) {
        let fm = FileManager.default
        let dir = fm.urls(for: .downloadsDirectory, in: .userDomainMask).first ?? URL(fileURLWithPath: NSHomeDirectory())
        let name = suggestedFilename.isEmpty ? "download" : suggestedFilename
        let base = (name as NSString).deletingPathExtension
        let ext = (name as NSString).pathExtension
        var dest = dir.appendingPathComponent(name)
        var n = 2
        while fm.fileExists(atPath: dest.path) {
            dest = dir.appendingPathComponent(ext.isEmpty ? "\(base) \(n)" : "\(base) \(n).\(ext)")
            n += 1
        }
        downloadDests[ObjectIdentifier(download)] = dest
        completionHandler(dest)
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let dest = downloadDests.removeValue(forKey: ObjectIdentifier(download)) {
            NSWorkspace.shared.activateFileViewerSelecting([dest])
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        downloadDests.removeValue(forKey: ObjectIdentifier(download))
        let alert = NSAlert()
        alert.messageText = "파일을 저장하지 못했습니다"
        alert.informativeText = error.localizedDescription
        alert.runModal()
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
