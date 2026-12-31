import AppKit
import Foundation
import UserNotifications
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, WKScriptMessageHandler, WKNavigationDelegate, WKUIDelegate {
    private let configStore = ServerConfigStore()
    private lazy var otaManager = DesktopOtaManager(appDataRoot: configStore.getAppDataRoot())
    private lazy var updateManager = DesktopUpdateManager(appDataRoot: configStore.getAppDataRoot())
    private lazy var proxyServer = LocalProxyServer(configStore: configStore, otaManager: otaManager)

    private var window: NSWindow!
    private var webView: WKWebView!
    private var isDark = false

    private var cpuArch: String {
        #if arch(arm64)
        return "arm64"
        #else
        return "x64"
        #endif
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        otaManager.prepareOnStartup(currentNativeVersionCode: BuildVersion.versionCode)
        do {
            _ = try proxyServer.start()
        } catch {
            let alert = NSAlert()
            alert.alertStyle = .critical
            alert.messageText = "Dreamina Studio"
            alert.informativeText = "启动桌面端本地服务失败：\(error.localizedDescription)"
            alert.runModal()
            NSApp.terminate(nil)
            return
        }

        setupMainMenu()
        setupWindowAndWebView()

        if Bundle.main.bundleIdentifier != nil {
            UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) { _, _ in }
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window?.makeKeyAndOrderFront(nil)
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        saveCurrentWindowBounds()
        _ = updateManager.cancelDownload()
        proxyServer.stop()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    func windowDidResize(_ notification: Notification) {
        emitJsEvent("windowState", payload: ["maximized": window.isZoomed])
    }

    func windowDidEnterFullScreen(_ notification: Notification) {
        emitJsEvent("windowState", payload: ["maximized": true])
    }

    func windowDidExitFullScreen(_ notification: Notification) {
        emitJsEvent("windowState", payload: ["maximized": window.isZoomed])
    }

    func windowDidBecomeKey(_ notification: Notification) {
        emitJsEvent("appResume", payload: ["active": true])
    }

    func windowWillClose(_ notification: Notification) {
        saveCurrentWindowBounds()
    }

    private func saveCurrentWindowBounds() {
        guard let win = window else { return }
        let frame = win.frame
        configStore.saveWindowBounds(
            left: Int(frame.origin.x),
            top: Int(frame.origin.y),
            width: Int(frame.size.width),
            height: Int(frame.size.height),
            maximized: win.isZoomed
        )
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // App menu
        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appItem.submenu = appMenu
        appMenu.addItem(withTitle: "关于 Dreamina Studio", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "隐藏 Dreamina Studio", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = appMenu.addItem(withTitle: "隐藏其他", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(withTitle: "全部显示", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        appMenu.addItem(NSMenuItem.separator())
        appMenu.addItem(withTitle: "退出 Dreamina Studio", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")

        // Edit menu (enables Cmd+C/V/X/A/Z in WKWebView)
        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "编辑")
        editItem.submenu = editMenu
        editMenu.addItem(withTitle: "撤销", action: Selector(("undo:")), keyEquivalent: "z")
        editMenu.addItem(withTitle: "重做", action: Selector(("redo:")), keyEquivalent: "Z")
        editMenu.addItem(NSMenuItem.separator())
        editMenu.addItem(withTitle: "剪切", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "拷贝", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "粘贴", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "全选", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")

        // Window menu
        let winItem = NSMenuItem()
        mainMenu.addItem(winItem)
        let winMenu = NSMenu(title: "窗口")
        winItem.submenu = winMenu
        winMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.miniaturize(_:)), keyEquivalent: "m")
        winMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.zoom(_:)), keyEquivalent: "")
        winMenu.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        NSApp.windowsMenu = winMenu

        NSApp.mainMenu = mainMenu
    }

    private func setupWindowAndWebView() {
        let cfg = configStore.getSnapshot()
        isDark = cfg.darkTheme

        let initialRect = NSRect(
            x: cfg.windowLeft,
            y: cfg.windowTop,
            width: max(920, cfg.windowWidth),
            height: max(620, cfg.windowHeight)
        )

        window = NSWindow(
            contentRect: initialRect,
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        window.title = "Dreamina Studio"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = false
        window.minSize = NSSize(width: 920, height: 620)
        window.delegate = self

        if cfg.hasWindowBounds {
            window.setFrameOrigin(clampOrigin(initialRect.origin, size: initialRect.size))
        } else {
            window.center()
        }

        let webCfg = WKWebViewConfiguration()
        let contentController = WKUserContentController()
        contentController.add(self, name: "dreamina")

        let infoObj: [String: Any] = [
            "platform": "macos",
            "arch": cpuArch,
            "versionName": BuildVersion.versionName,
            "versionCode": BuildVersion.versionCode,
            "webVersion": otaManager.activeVersion,
            "webVersionLabel": otaManager.activeLabel,
            "pendingWebVersion": otaManager.pendingVersion,
            "pendingWebVersionLabel": otaManager.pendingLabel,
            "localDevAvailable": false,
            "localWebLabel": "",
            "localWebHash": "",
            "serverUrl": cfg.serverUrl,
            "apiPrefix": cfg.apiPrefix,
            "closeToTray": cfg.closeToTray,
            "autoCheckUpdates": cfg.autoCheckUpdates
        ]

        let infoJson: String
        if let jsonData = try? JSONSerialization.data(withJSONObject: infoObj, options: []),
           let str = String(data: jsonData, encoding: .utf8) {
            infoJson = str
        } else {
            infoJson = "{\"platform\":\"macos\"}"
        }

        let initScriptSource = """
        window.__DREAMINA_DESKTOP__ = true;
        window.__DREAMINA_DESKTOP_INFO__ = \(infoJson);
        window.chrome = window.chrome || {};
        window.chrome.webview = window.chrome.webview || {
          postMessage: function(msg) {
            if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.dreamina) {
              window.webkit.messageHandlers.dreamina.postMessage(msg);
            }
          }
        };
        """
        let userScript = WKUserScript(source: initScriptSource, injectionTime: .atDocumentStart, forMainFrameOnly: true)
        contentController.addUserScript(userScript)
        webCfg.userContentController = contentController

        webView = WKWebView(frame: window.contentView?.bounds ?? initialRect, configuration: webCfg)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        window.contentView?.addSubview(webView)

        applyThemeAppearance(isDark)

        if let rootUrl = URL(string: proxyServer.baseUrl + "/") {
            webView.load(URLRequest(url: rootUrl))
        }

        window.makeKeyAndOrderFront(nil)
        if cfg.windowMaximized {
            window.zoom(nil)
        }
        NSApp.activate(ignoringOtherApps: true)
    }

    private func clampOrigin(_ origin: NSPoint, size: NSSize) -> NSPoint {
        for screen in NSScreen.screens {
            let vf = screen.visibleFrame
            let rect = NSRect(origin: origin, size: size)
            if vf.intersects(rect) {
                let x = max(vf.minX, min(origin.x, vf.maxX - min(size.width, vf.width)))
                let y = max(vf.minY, min(origin.y, vf.maxY - min(size.height, vf.height)))
                return NSPoint(x: x, y: y)
            }
        }
        if let primary = NSScreen.main?.visibleFrame {
            return NSPoint(
                x: primary.midX - size.width / 2,
                y: primary.midY - size.height / 2
            )
        }
        return origin
    }

    private func applyThemeAppearance(_ dark: Bool) {
        isDark = dark
        let appearance = NSAppearance(named: dark ? .darkAqua : .aqua)
        window.appearance = appearance
        window.backgroundColor = dark
            ? NSColor(srgbRed: 25.0 / 255.0, green: 25.0 / 255.0, blue: 25.0 / 255.0, alpha: 1.0)
            : NSColor.white
        if #available(macOS 12.0, *) {
            webView.underPageBackgroundColor = window.backgroundColor
        }
    }

    // MARK: - WKNavigationDelegate & WKUIDelegate

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let uriStr = navigationAction.request.url?.absoluteString ?? ""
        let lower = uriStr.lowercased()
        if lower.hasPrefix(proxyServer.baseUrl.lowercased())
            || lower.hasPrefix("about:")
            || lower.hasPrefix("blob:")
            || lower.hasPrefix("data:") {
            decisionHandler(.allow)
            return
        }
        if lower.hasPrefix("http://") || lower.hasPrefix("https://") {
            openExternalUrlSafe(uriStr)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let uriStr = navigationAction.request.url?.absoluteString, !uriStr.isEmpty {
            openExternalUrlSafe(uriStr)
        }
        return nil
    }

    // MARK: - WKScriptMessageHandler (RPC)

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        let rawStr: String
        if let s = message.body as? String {
            rawStr = s
        } else if let obj = message.body as? [String: Any],
                  let data = try? JSONSerialization.data(withJSONObject: obj),
                  let s = String(data: data, encoding: .utf8) {
            rawStr = s
        } else {
            return
        }

        guard let data = rawStr.data(using: .utf8),
              let req = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return
        }

        let id = (req["id"] as? String) ?? ""
        let method = (req["method"] as? String) ?? ""
        let params = (req["params"] as? [String: Any]) ?? [:]

        dispatchRpc(method: method, params: params) { [weak self] result in
            guard let self = self, !id.isEmpty else { return }
            switch result {
            case .success(let payload):
                self.sendRpcReply(id: id, result: payload, error: nil)
            case .failure(let err):
                self.sendRpcReply(id: id, result: nil, error: err.localizedDescription)
            }
        }
    }

    private func dispatchRpc(method: String, params: [String: Any], completion: @escaping (Result<Any, Error>) -> Void) {
        switch method {
        case "window:startDrag":
            if let event = NSApp.currentEvent {
                window.performDrag(with: event)
            }
            completion(.success(["ok": true]))

        case "window:startResize":
            completion(.success(["ok": true]))

        case "window:minimize":
            window.miniaturize(nil)
            completion(.success(["ok": true]))

        case "window:toggleMaximize":
            window.zoom(nil)
            completion(.success(["maximized": window.isZoomed]))

        case "window:close":
            window.performClose(nil)
            completion(.success(["ok": true]))

        case "window:getState":
            completion(.success(["maximized": window.isZoomed]))

        case "window:syncTheme":
            let dark = (params["dark"] as? Bool) ?? false
            configStore.setTheme(dark)
            applyThemeAppearance(dark)
            completion(.success(["ok": true]))

        case "app:getInfo":
            let snap = configStore.getSnapshot()
            completion(.success([
                "isNative": true,
                "platform": "macos",
                "arch": cpuArch,
                "versionName": BuildVersion.versionName,
                "versionCode": BuildVersion.versionCode,
                "webVersion": otaManager.activeVersion,
                "webVersionLabel": otaManager.activeLabel,
                "pendingWebVersion": otaManager.pendingVersion,
                "pendingWebVersionLabel": otaManager.pendingLabel,
                "localDevAvailable": false,
                "localWebLabel": "",
                "localWebHash": "",
                "serverUrl": snap.serverUrl,
                "apiPrefix": snap.apiPrefix,
                "closeToTray": snap.closeToTray,
                "autoCheckUpdates": snap.autoCheckUpdates,
                "presets": configStore.getPresets()
            ]))

        case "server:getConfig":
            let sc = configStore.getSnapshot()
            completion(.success([
                "serverUrl": sc.serverUrl,
                "apiPrefix": sc.apiPrefix,
                "presets": configStore.getPresets()
            ]))

        case "server:setConfig":
            do {
                let nextUrl = (params["serverUrl"] as? String) ?? ""
                let nextPrefix = params["apiPrefix"] as? String
                let saved = try configStore.setServer(rawUrl: nextUrl, rawPrefix: nextPrefix)
                completion(.success([
                    "serverUrl": saved.serverUrl,
                    "apiPrefix": saved.apiPrefix,
                    "presets": configStore.getPresets()
                ]))
            } catch {
                completion(.failure(error))
            }

        case "server:probe":
            let candidate = (params["serverUrl"] as? String) ?? ""
            configStore.probe(candidateUrl: candidate) { probe in
                DispatchQueue.main.async {
                    completion(.success([
                        "ok": probe.ok,
                        "serverUrl": probe.serverUrl,
                        "apiPrefix": probe.apiPrefix,
                        "message": probe.message
                    ]))
                }
            }

        case "file:getDownloadDir":
            completion(.success(["path": configStore.getDefaultDownloadDir()]))

        case "file:resetDownloadDir":
            configStore.setDownloadDir("")
            completion(.success(["path": configStore.getDefaultDownloadDir()]))

        case "file:chooseDownloadDir":
            let panel = NSOpenPanel()
            panel.message = "选择 Dreamina Studio 默认作品保存文件夹"
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.canCreateDirectories = true
            panel.allowsMultipleSelection = false
            panel.directoryURL = URL(fileURLWithPath: configStore.getDefaultDownloadDir(), isDirectory: true)
            panel.beginSheetModal(for: window) { response in
                if response == .OK, let selected = panel.url {
                    self.configStore.setDownloadDir(selected.path)
                    completion(.success(["path": selected.path, "cancelled": false]))
                } else {
                    completion(.success(["path": self.configStore.getDefaultDownloadDir(), "cancelled": true]))
                }
            }

        case "file:saveMedia":
            saveMedia(params: params, completion: completion)

        case "file:revealInExplorer":
            let rawPath = (params["path"] as? String) ?? ""
            if !rawPath.isEmpty && FileManager.default.fileExists(atPath: rawPath) {
                NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: rawPath)])
                completion(.success(["ok": true]))
            } else {
                completion(.success(["ok": false]))
            }

        case "shell:openExternal":
            openExternalUrlSafe((params["url"] as? String) ?? "")
            completion(.success(["ok": true]))

        case "notify:show":
            showNotification(title: (params["title"] as? String) ?? "Dreamina Studio", body: (params["body"] as? String) ?? "")
            completion(.success(["ok": true]))

        case "update:downloadAndInstall", "update:downloadAndRun":
            let rawUrl = (params["url"] as? String) ?? ""
            let resolved = proxyServer.resolveUpstreamUrl(rawUrl)
            let fileName = (params["fileName"] as? String) ?? ""
            let sha256 = (params["sha256"] as? String) ?? ""
            let verCode = (params["versionCode"] as? Int) ?? 0
            updateManager.downloadAndStagePackage(
                resolvedUrl: resolved,
                fileName: fileName,
                expectedSha256: sha256,
                versionCode: verCode,
                emitProgress: { [weak self] evt in
                    self?.emitJsEvent("appUpdateProgress", payload: evt)
                },
                completion: { result in
                    DispatchQueue.main.async {
                        if case .success(let payload) = result,
                           (payload["status"] as? String) == "installing",
                           let path = payload["path"] as? String {
                            NSWorkspace.shared.open(URL(fileURLWithPath: path))
                        }
                        completion(result.map { $0 as Any })
                    }
                }
            )

        case "update:cancelDownload":
            completion(.success(["cancelled": updateManager.cancelDownload()]))

        case "ota:download":
            let rawUrl = (params["url"] as? String) ?? ""
            let resolved = proxyServer.resolveUpstreamUrl(rawUrl)
            let bundleVersion = (params["bundleVersion"] as? Int) ?? 0
            let label = (params["label"] as? String) ?? ""
            let sha256 = (params["sha256"] as? String) ?? ""
            otaManager.downloadAndStage(
                resolvedUrl: resolved,
                bundleVersion: bundleVersion,
                label: label,
                expectedSha256: sha256,
                emitProgress: { [weak self] evt in
                    self?.emitJsEvent("otaUpdateProgress", payload: evt)
                },
                completion: { result in
                    DispatchQueue.main.async {
                        completion(result.map { $0 as Any })
                    }
                }
            )

        case "ota:apply":
            let newWebVer = otaManager.applyPendingNow()
            let rawHash = ((params["hash"] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            let normalizedHash = rawHash.isEmpty ? "" : (rawHash.hasPrefix("#") ? rawHash : "#" + rawHash)
            if let url = URL(string: "\(proxyServer.baseUrl)/?ota=\(newWebVer)\(normalizedHash)") {
                webView.load(URLRequest(url: url))
            }
            completion(.success(["applied": true, "webVersion": newWebVer]))

        case "ota:confirm":
            completion(.success(otaManager.confirmActive()))

        case "ota:reset":
            otaManager.resetToBundled(currentNativeVersionCode: BuildVersion.versionCode)
            if let url = URL(string: proxyServer.baseUrl + "/") {
                webView.load(URLRequest(url: url))
            }
            completion(.success(["reset": true]))

        case "localUpdate:check":
            completion(.success(["available": false, "hasUpdate": false]))

        case "localUpdate:apply":
            completion(.success(["applied": false]))

        case "desktop:getShortcutStatus":
            completion(.success([
                "desktopExists": false,
                "startMenuExists": false,
                "isSupported": false
            ]))

        case "desktop:getPreferences":
            let snap = configStore.getSnapshot()
            completion(.success([
                "closeToTray": snap.closeToTray,
                "autoCheckUpdates": snap.autoCheckUpdates
            ]))

        case "desktop:setPreferences":
            let closeToTray = params["closeToTray"] as? Bool
            let autoCheck = params["autoCheckUpdates"] as? Bool
            let next = configStore.setPreferences(closeToTray: closeToTray, autoCheckUpdates: autoCheck)
            completion(.success([
                "closeToTray": next.closeToTray,
                "autoCheckUpdates": next.autoCheckUpdates
            ]))

        default:
            completion(.failure(NSError(domain: "DreaminaStudio", code: 404, userInfo: [NSLocalizedDescriptionKey: "未知的桌面端调用：\(method)"])))
        }
    }

    private func saveMedia(params: [String: Any], completion: @escaping (Result<Any, Error>) -> Void) {
        let rawUrl = (params["url"] as? String) ?? ""
        let base64Data = (params["base64Data"] as? String) ?? ""
        let rawName = (params["filename"] as? String) ?? "dreamina_output"
        let mimeType = (params["mimeType"] as? String) ?? ""
        let authToken = (params["authToken"] as? String) ?? ""

        let downloadDir = configStore.getDefaultDownloadDir()
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                try FileManager.default.createDirectory(atPath: downloadDir, withIntermediateDirectories: true)
                let cleanName = self.sanitizeFileName(rawName, mimeType: mimeType)
                let destUrl = self.uniqueFileUrl(dirPath: downloadDir, fileName: cleanName)

                if !base64Data.isEmpty {
                    guard let bytes = Data(base64Encoded: base64Data) else {
                        throw NSError(domain: "DreaminaStudio", code: 400, userInfo: [NSLocalizedDescriptionKey: "无效的媒体数据。"])
                    }
                    try bytes.write(to: destUrl, options: .atomic)
                } else if !rawUrl.isEmpty {
                    let resolved = self.proxyServer.resolveUpstreamUrl(rawUrl)
                    guard let url = URL(string: resolved) else {
                        throw NSError(domain: "DreaminaStudio", code: 400, userInfo: [NSLocalizedDescriptionKey: "下载链接无效。"])
                    }
                    var req = URLRequest(url: url)
                    if !authToken.isEmpty {
                        req.setValue("Bearer \(authToken)", forHTTPHeaderField: "Authorization")
                    }
                    let cfg = URLSessionConfiguration.ephemeral
                    cfg.timeoutIntervalForRequest = 60
                    cfg.timeoutIntervalForResource = 300
                    let session = URLSession(configuration: cfg)
                    defer { session.invalidateAndCancel() }

                    let sem = DispatchSemaphore(value: 0)
                    var downloadErr: Error?
                    var respStatus = 0
                    let task = session.downloadTask(with: req) { tmpUrl, resp, err in
                        downloadErr = err
                        if let http = resp as? HTTPURLResponse {
                            respStatus = http.statusCode
                        }
                        if err == nil, let tmpUrl = tmpUrl, (200...299).contains(respStatus) {
                            do {
                                try? FileManager.default.removeItem(at: destUrl)
                                try FileManager.default.moveItem(at: tmpUrl, to: destUrl)
                            } catch {
                                downloadErr = error
                            }
                        }
                        sem.signal()
                    }
                    task.resume()
                    _ = sem.wait(timeout: .now() + 305)
                    if let downloadErr = downloadErr {
                        throw downloadErr
                    }
                    if !(200...299).contains(respStatus) {
                        throw NSError(domain: "DreaminaStudio", code: respStatus, userInfo: [NSLocalizedDescriptionKey: "保存媒体失败（HTTP \(respStatus)）"])
                    }
                } else {
                    throw NSError(domain: "DreaminaStudio", code: 400, userInfo: [NSLocalizedDescriptionKey: "没有可保存的媒体内容。"])
                }

                DispatchQueue.main.async {
                    completion(.success([
                        "saved": true,
                        "path": destUrl.path,
                        "fileName": destUrl.lastPathComponent
                    ]))
                }
            } catch {
                DispatchQueue.main.async {
                    completion(.failure(error))
                }
            }
        }
    }

    private func sanitizeFileName(_ raw: String, mimeType: String) -> String {
        let invalid = CharacterSet(charactersIn: "/\\:?%*|\"<>")
        var cleaned = raw.components(separatedBy: invalid).joined(separator: "_").trimmingCharacters(in: .whitespacesAndNewlines)
        if cleaned.isEmpty { cleaned = "dreamina_output" }
        let ext = URL(fileURLWithPath: cleaned).pathExtension
        if ext.isEmpty {
            let lowerMime = mimeType.lowercased()
            if lowerMime.contains("mp4") { cleaned += ".mp4" }
            else if lowerMime.contains("webm") { cleaned += ".webm" }
            else if lowerMime.contains("png") { cleaned += ".png" }
            else if lowerMime.contains("webp") { cleaned += ".webp" }
            else if lowerMime.contains("jpeg") || lowerMime.contains("jpg") { cleaned += ".jpg" }
            else if lowerMime.contains("zip") { cleaned += ".zip" }
        }
        return cleaned
    }

    private func uniqueFileUrl(dirPath: String, fileName: String) -> URL {
        let dir = URL(fileURLWithPath: dirPath, isDirectory: true)
        var candidate = dir.appendingPathComponent(fileName, isDirectory: false)
        if !FileManager.default.fileExists(atPath: candidate.path) {
            return candidate
        }
        let stem = candidate.deletingPathExtension().lastPathComponent
        let ext = candidate.pathExtension
        for index in 1..<1000 {
            let nextName = ext.isEmpty ? "\(stem) (\(index))" : "\(stem) (\(index)).\(ext)"
            candidate = dir.appendingPathComponent(nextName, isDirectory: false)
            if !FileManager.default.fileExists(atPath: candidate.path) {
                return candidate
            }
        }
        return candidate
    }

    private func openExternalUrlSafe(_ rawUrl: String) {
        let trimmed = rawUrl.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let url = URL(string: trimmed),
              let scheme = url.scheme?.lowercased(),
              scheme == "http" || scheme == "https" else {
            return
        }
        NSWorkspace.shared.open(url)
    }

    private func showNotification(title: String, body: String) {
        guard !body.isEmpty, Bundle.main.bundleIdentifier != nil else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        let request = UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request, withCompletionHandler: nil)
    }

    private func sendRpcReply(id: String, result: Any?, error: String?) {
        var payload: [String: Any] = ["id": id]
        if let error = error {
            payload["error"] = error
        } else if let result = result {
            payload["result"] = result
        }
        guard let data = try? JSONSerialization.data(withJSONObject: payload, options: []),
              let jsonStr = String(data: data, encoding: .utf8) else {
            return
        }
        let script = "window.__dreaminaDesktopReceive && window.__dreaminaDesktopReceive(\(jsonStr));"
        DispatchQueue.main.async { [weak self] in
            self?.webView?.evaluateJavaScript(script, completionHandler: nil)
        }
    }

    private func emitJsEvent(_ eventName: String, payload: [String: Any]) {
        let obj: [String: Any] = ["event": eventName, "payload": payload]
        guard let data = try? JSONSerialization.data(withJSONObject: obj, options: []),
              let jsonStr = String(data: data, encoding: .utf8) else {
            return
        }
        let script = "window.__dreaminaDesktopEvent && window.__dreaminaDesktopEvent(\(jsonStr));"
        DispatchQueue.main.async { [weak self] in
            self?.webView?.evaluateJavaScript(script, completionHandler: nil)
        }
    }
}
