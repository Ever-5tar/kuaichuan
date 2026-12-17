// 快传 · 原生外壳
// 启动本地 Python 后端，用 WKWebView 承载新界面；窗口层接管系统拖放，
// 把真实文件路径交给前端（浏览器沙箱拿不到绝对路径）。

import Cocoa
import WebKit

// MARK: - 后端进程

final class Backend {
    private var process: Process?
    private(set) var port: Int = 0

    private var home: URL { FileManager.default.homeDirectoryForCurrentUser }

    func start() throws {
        let roots = [Bundle.main.resourceURL?.appendingPathComponent("backend"),
                     home.appendingPathComponent("kuaichuan"), home].compactMap { $0 }
        guard let root = roots.first(where: {
            FileManager.default.fileExists(atPath: $0.appendingPathComponent("kuaichuan-server.py").path)
            && FileManager.default.fileExists(atPath: $0.appendingPathComponent("kuaichuan-mac.py").path)
            && FileManager.default.fileExists(atPath: $0.appendingPathComponent("kuaichuan-web/index.html").path)
        }) else {
            throw NSError(domain: "kc", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "应用资源不完整，请重新构建快传.app。"])
        }
        let script = root.appendingPathComponent("kuaichuan-server.py")
        let web = root.appendingPathComponent("kuaichuan-web")

        let candidates = ["/opt/homebrew/bin/python3", "/usr/local/bin/python3", "/usr/bin/python3"]
        guard let python = candidates.first(where: { FileManager.default.isExecutableFile(atPath: $0) }) else {
            throw NSError(domain: "kc", code: 2,
                          userInfo: [NSLocalizedDescriptionKey: "找不到可用的 python3"])
        }

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: python)
        // 应用包内资源由签名保护，禁止 Python 在其中生成字节码缓存。
        proc.arguments = ["-B", script.path, "--port", "0", "--web", web.path, "--background"]
        let pipe = Pipe()
        proc.standardOutput = pipe
        let log = home.appendingPathComponent("Library/Logs/快传-backend.log")
        try FileManager.default.createDirectory(at: log.deletingLastPathComponent(), withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil)
        }
        let errorHandle = try FileHandle(forWritingTo: log)
        errorHandle.seekToEndOfFile()
        proc.standardError = errorHandle

        try proc.run()
        process = proc

        let handle = pipe.fileHandleForReading
        var buffer = Data()
        let deadline = Date().addingTimeInterval(20)

        while Date() < deadline {
            let chunk = handle.availableData
            if chunk.isEmpty {
                if !proc.isRunning { break }
                Thread.sleep(forTimeInterval: 0.05)
                continue
            }
            buffer.append(chunk)
            guard let text = String(data: buffer, encoding: .utf8) else { continue }
            for line in text.split(separator: "\n") where line.hasPrefix("READY ") {
                let value = Int(line.dropFirst(6).trimmingCharacters(in: .whitespaces)) ?? 0
                if value > 0 {
                    port = value
                    return
                }
            }
        }

        if proc.isRunning { proc.terminate() }
        process = nil
        throw NSError(domain: "kc", code: 3,
                      userInfo: [NSLocalizedDescriptionKey: "后端启动失败，请查看 ~/Library/Logs/快传-backend.log"])
    }

    func stop() {
        guard let proc = process, proc.isRunning else { return }
        proc.interrupt()
        process = nil
    }
}

// MARK: - 接收拖放的 WebView

final class DropWebView: WKWebView {
    var onDrop: (([String]) -> Void)?

    override init(frame: CGRect, configuration: WKWebViewConfiguration) {
        super.init(frame: frame, configuration: configuration)
        registerForDraggedTypes([.fileURL])
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("not used") }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation { .copy }
    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation { .copy }

    override func prepareForDragOperation(_ sender: NSDraggingInfo) -> Bool { true }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let options: [NSPasteboard.ReadingOptionKey: Any] = [.urlReadingFileURLsOnly: true]
        guard let urls = sender.draggingPasteboard.readObjects(
            forClasses: [NSURL.self], options: options
        ) as? [URL], !urls.isEmpty else { return false }
        onDrop?(urls.map { $0.path })
        return true
    }
}

// MARK: - 标题栏拖动区域

final class WindowDragView: NSView {
    private var startMouse: NSPoint?
    private var startOrigin: NSPoint?

    override var mouseDownCanMoveWindow: Bool { false }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override func mouseDown(with event: NSEvent) {
        startMouse = window?.convertPoint(toScreen: event.locationInWindow)
        startOrigin = window?.frame.origin
    }

    override func mouseDragged(with event: NSEvent) {
        guard let startMouse, let startOrigin, let window else { return }
        let mouse = window.convertPoint(toScreen: event.locationInWindow)
        window.setFrameOrigin(NSPoint(
            x: startOrigin.x + mouse.x - startMouse.x,
            y: startOrigin.y + mouse.y - startMouse.y
        ))
    }

    override func mouseUp(with event: NSEvent) {
        startMouse = nil
        startOrigin = nil
    }

    override func resetCursorRects() {
        addCursorRect(bounds, cursor: .openHand)
    }
}

// MARK: - 应用

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let backend = Backend()
    private var window: NSWindow!
    private var webView: DropWebView!
    private var statusItem: NSStatusItem!
    private var receiveItem: NSMenuItem!
    private var stateItem: NSMenuItem!
    private var statusTimer: Timer?
    private var seenNotices: Set<String>?
    private var unread = 0

    func applicationDidFinishLaunching(_ notification: Notification) {
        buildMenu()
        buildStatusMenu()
        buildWindow()
        showLoading()

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self else { return }
            do {
                try self.backend.start()
                DispatchQueue.main.async { [self] in
                    self.loadUI()
                    self.pollStatus()
                    self.statusTimer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in self?.pollStatus() }
                }
            } catch {
                let message = error.localizedDescription
                DispatchQueue.main.async { self.showFailure(message) }
            }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        sender.orderOut(nil)
        return false
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        showWindow()
        return true
    }

    @objc private func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        unread = 0
        statusItem.button?.title = ""
        webView.evaluateJavaScript("window.__kcResume ? window.__kcResume() : null")
    }

    @objc private func quitApp() { NSApp.terminate(nil) }

    private func buildStatusMenu() {
        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        statusItem.button?.image = NSImage(systemSymbolName: "arrow.up.arrow.down", accessibilityDescription: "快传")
        statusItem.button?.image?.isTemplate = true
        statusItem.button?.setAccessibilityLabel("快传菜单")
        statusItem.button?.toolTip = "快传 · 文件与聊天"
        let menu = NSMenu()
        let show = NSMenuItem(title: "打开快传", action: #selector(showWindow), keyEquivalent: "")
        show.target = self
        menu.addItem(show)
        receiveItem = NSMenuItem(title: "后台接收文件与消息", action: #selector(toggleReceive), keyEquivalent: "")
        receiveItem.target = self
        menu.addItem(receiveItem)
        stateItem = NSMenuItem(title: "正在启动…", action: nil, keyEquivalent: "")
        menu.addItem(stateItem)
        menu.addItem(.separator())
        let quit = NSMenuItem(title: "退出快传", action: #selector(quitApp), keyEquivalent: "q")
        quit.target = self
        menu.addItem(quit)
        statusItem.menu = menu
    }

    @objc private func toggleReceive() {
        guard backend.port > 0 else { return }
        let enabled = receiveItem.state != .on
        receiveItem.isEnabled = false
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(backend.port)/api/background")!)
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: ["enabled": enabled])
        URLSession.shared.dataTask(with: request) { [weak self] data, response, error in
            DispatchQueue.main.async {
                guard let self else { return }
                self.receiveItem.isEnabled = true
                if error != nil || (response as? HTTPURLResponse)?.statusCode != 200 {
                    self.stateItem.title = "接收设置失败，请检查保存目录"
                } else { self.pollStatus() }
            }
        }.resume()
    }

    private func pollStatus() {
        guard backend.port > 0 else { return }
        URLSession.shared.dataTask(with: URL(string: "http://127.0.0.1:\(backend.port)/api/status")!) { [weak self] data, _, _ in
            guard let data, let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
            DispatchQueue.main.async {
                guard let self else { return }
                let recv = object["recv"] as? [String: Any] ?? [:]
                let receiving = recv["on"] as? Bool ?? false
                self.receiveItem.state = receiving ? .on : .off
                self.stateItem.title = receiving ? "接收中 · \(recv["addr"] as? String ?? "")" : "接收已暂停"
                let notices = Set(object["notices"] as? [String] ?? [])
                if let previous = self.seenNotices, !self.window.isVisible {
                    self.unread += notices.subtracting(previous).count
                }
                self.seenNotices = notices
                self.statusItem.button?.title = self.unread > 0 ? " \(self.unread)" : ""
            }
        }.resume()
    }

    func applicationWillTerminate(_ notification: Notification) {
        statusTimer?.invalidate()
        backend.stop()
    }

    // MARK: 窗口

    private func buildWindow() {
        let config = WKWebViewConfiguration()
        config.preferences.setValue(true, forKey: "developerExtrasEnabled")

        let rect = NSRect(x: 0, y: 0, width: 1180, height: 780)
        webView = DropWebView(frame: rect, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false

        webView.onDrop = { [weak self] paths in
            guard let self,
                  let payload = try? JSONSerialization.data(withJSONObject: paths),
                  let json = String(data: payload, encoding: .utf8) else { return }
            self.webView.evaluateJavaScript("window.__kcDrop ? window.__kcDrop(\(json)) : null")
            NSApp.activate(ignoringOtherApps: true)
        }

        window = NSWindow(
            contentRect: rect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.title = "快传"
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        window.isMovable = true
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 900, height: 620)
        window.backgroundColor = NSColor(calibratedRed: 0.043, green: 0.047, blue: 0.051, alpha: 1)
        let content = NSView(frame: rect)
        content.addSubview(webView)
        // 中间留出原生拖动区，左右的品牌、窗口控件和网页按钮仍可正常操作。
        let dragRegion = WindowDragView(frame: NSRect(
            x: 150, y: rect.height - 64, width: rect.width - 300, height: 64
        ))
        dragRegion.autoresizingMask = [.width, .minYMargin]
        content.addSubview(dragRegion)
        window.contentView = content
        window.center()
        window.setFrameAutosaveName("KuaiChuanMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func loadUI() {
        let url = URL(string: "http://127.0.0.1:\(backend.port)/")!
        // 等窗口上屏后再导航，避免首帧在离屏状态下被跳过
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { [weak self] in
            self?.webView.load(URLRequest(url: url))
        }
    }

    private func showLoading() {
        webView.loadHTMLString(Self.shellPage(title: "正在启动", body: "加载传输引擎…"), baseURL: nil)
    }

    private func showFailure(_ message: String) {
        webView.loadHTMLString(Self.shellPage(title: "启动失败", body: message), baseURL: nil)
    }

    private static func shellPage(title: String, body: String) -> String {
        """
        <!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
        <style>
          html,body{height:100%;margin:0;background:#0b0c0d;color:#edeff1;
            font:14px/1.6 "IBM Plex Sans","PingFang SC",sans-serif;
            display:grid;place-items:center}
          .box{text-align:left;padding:32px;border-left:2px solid #ffb627}
          h1{font:900 26px/1.2 "Songti SC",serif;margin:0 0 8px;letter-spacing:-.02em}
          p{margin:0;color:#9aa3ab;max-width:46ch}
        </style></head><body><div class="box">
        <h1>\(title)</h1><p>\(body)</p></div></body></html>
        """
    }

    // MARK: 菜单

    private func buildMenu() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "关于快传",
                        action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)),
                        keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "隐藏快传", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "退出快传", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu
        mainMenu.addItem(appItem)

        let editItem = NSMenuItem()
        let editMenu = NSMenu(title: "编辑")
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu
        mainMenu.addItem(editItem)

        let windowItem = NSMenuItem()
        let windowMenu = NSMenu(title: "窗口")
        let reopen = NSMenuItem(title: "显示快传", action: #selector(showWindow), keyEquivalent: "0")
        reopen.target = self
        windowMenu.addItem(reopen)
        windowMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.zoom(_:)), keyEquivalent: "")
        windowItem.submenu = windowMenu
        mainMenu.addItem(windowItem)

        NSApp.mainMenu = mainMenu
    }
}

// MARK: - 网页地址输入对话框

extension AppDelegate: WKUIDelegate {
    func webView(_ webView: WKWebView,
                 runJavaScriptTextInputPanelWithPrompt prompt: String,
                 defaultText: String?, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = "手动连接"
        alert.informativeText = prompt
        alert.addButton(withTitle: "连接")
        alert.addButton(withTitle: "取消")
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 320, height: 24))
        input.stringValue = defaultText ?? ""
        input.placeholderString = "192.168.1.8:47564"
        alert.accessoryView = input
        alert.window.initialFirstResponder = input
        alert.beginSheetModal(for: window) { result in
            completionHandler(result == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }
}

// MARK: - 导航失败时给出可读原因

extension AppDelegate: WKNavigationDelegate {
    func webView(_ webView: WKWebView,
                 didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) {
        showFailure("无法连接本地后端：\(error.localizedDescription)")
    }

    func webView(_ webView: WKWebView,
                 didFail navigation: WKNavigation!,
                 withError error: Error) {
        showFailure("页面加载失败：\(error.localizedDescription)")
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.setActivationPolicy(.regular)
app.run()
