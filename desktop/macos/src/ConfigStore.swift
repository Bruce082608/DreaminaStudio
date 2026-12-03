import Foundation

struct DesktopConfig {
    var serverUrl: String
    var apiPrefix: String
    var downloadDir: String
    var darkTheme: Bool
    var windowWidth: Int
    var windowHeight: Int
    var windowLeft: Int
    var windowTop: Int
    var windowMaximized: Bool
    var hasWindowBounds: Bool
    var closeToTray: Bool
    var autoCheckUpdates: Bool

    init() {
        self.serverUrl = "https://dreaminastudio.xyz"
        self.apiPrefix = "/api"
        self.downloadDir = ""
        self.darkTheme = false
        self.windowWidth = 1260
        self.windowHeight = 820
        self.windowLeft = 0
        self.windowTop = 0
        self.windowMaximized = false
        self.hasWindowBounds = false
        self.closeToTray = false
        self.autoCheckUpdates = true
    }
}

struct ServerProbeResult {
    let ok: Bool
    let serverUrl: String
    let apiPrefix: String
    let message: String
}

final class ServerConfigStore {
    private let lock = NSLock()
    private let appDataRoot: URL
    private let configPath: URL
    private var config: DesktopConfig

    init() {
        let appSupport = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support", isDirectory: true)
        self.appDataRoot = appSupport.appendingPathComponent("DreaminaStudio", isDirectory: true)
        try? FileManager.default.createDirectory(at: self.appDataRoot, withIntermediateDirectories: true)
        self.configPath = self.appDataRoot.appendingPathComponent("desktop_config.json", isDirectory: false)
        self.config = DesktopConfig()
        self.config = loadInternal()
    }

    func getAppDataRoot() -> URL {
        return appDataRoot
    }

    func getDefaultDownloadDir() -> String {
        let saved = getSnapshot().downloadDir.trimmingCharacters(in: .whitespacesAndNewlines)
        var isDir: ObjCBool = false
        if !saved.isEmpty && FileManager.default.fileExists(atPath: saved, isDirectory: &isDir) && isDir.boolValue {
            return saved
        }
        let downloads = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
            ?? FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Downloads", isDirectory: true)
        let target = downloads.appendingPathComponent("Dreamina Studio", isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: target, withIntermediateDirectories: true)
            return target.path
        } catch {
            return downloads.path
        }
    }

    func getSnapshot() -> DesktopConfig {
        lock.lock()
        defer { lock.unlock() }
        return config
    }

    func setServer(rawUrl: String, rawPrefix: String?) throws -> DesktopConfig {
        let normalizedUrl = try ServerConfigStore.normalizeServerUrl(rawUrl)
        let normalizedPrefix = ServerConfigStore.normalizeApiPrefix(rawPrefix, serverUrl: normalizedUrl)
        lock.lock()
        config.serverUrl = normalizedUrl
        config.apiPrefix = normalizedPrefix
        saveInternalLocked(config)
        let snap = config
        lock.unlock()
        return snap
    }

    func setDownloadDir(_ dir: String) {
        lock.lock()
        config.downloadDir = dir.trimmingCharacters(in: .whitespacesAndNewlines)
        saveInternalLocked(config)
        lock.unlock()
    }

    func setTheme(_ dark: Bool) {
        lock.lock()
        config.darkTheme = dark
        saveInternalLocked(config)
        lock.unlock()
    }

    func saveWindowBounds(left: Int, top: Int, width: Int, height: Int, maximized: Bool) {
        lock.lock()
        if width >= 760 && height >= 520 {
            config.windowWidth = width
            config.windowHeight = height
            config.windowLeft = left
            config.windowTop = top
            config.hasWindowBounds = true
        }
        config.windowMaximized = maximized
        saveInternalLocked(config)
        lock.unlock()
    }

    func setPreferences(closeToTray: Bool?, autoCheckUpdates: Bool?) -> DesktopConfig {
        lock.lock()
        if let c = closeToTray { config.closeToTray = c }
        if let a = autoCheckUpdates { config.autoCheckUpdates = a }
        saveInternalLocked(config)
        let snap = config
        lock.unlock()
        return snap
    }

    func getPresets() -> [[String: String]] {
        return [
            [
                "id": "production",
                "label": "线上服务器",
                "description": "连接官方线上服务 dreaminastudio.xyz",
                "serverUrl": "https://dreaminastudio.xyz",
                "apiPrefix": "/api"
            ],
            [
                "id": "local",
                "label": "本地开发后端",
                "description": "连接本机运行的 FastAPI 后端 (127.0.0.1:8000)",
                "serverUrl": "http://127.0.0.1:8000",
                "apiPrefix": ""
            ]
        ]
    }

    static func normalizeServerUrl(_ raw: String) throws -> String {
        var s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.isEmpty {
            return "https://dreaminastudio.xyz"
        }
        let lower = s.lowercased()
        if !lower.hasPrefix("http://") && !lower.hasPrefix("https://") {
            let isLocal = lower.hasPrefix("127.0.0.1") || lower.hasPrefix("localhost")
            s = (isLocal ? "http://" : "https://") + s
        }
        guard let url = URL(string: s),
              let scheme = url.scheme?.lowercased(),
              (scheme == "http" || scheme == "https"),
              let host = url.host, !host.isEmpty else {
            throw NSError(
                domain: "DreaminaStudio",
                code: 1,
                userInfo: [NSLocalizedDescriptionKey: "服务器地址格式不正确，请填写 http:// 或 https:// 开头的有效地址。"]
            )
        }
        var comps = URLComponents()
        comps.scheme = scheme
        comps.host = host
        comps.port = url.port
        return (comps.string ?? s).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
    }

    static func normalizeApiPrefix(_ rawPrefix: String?, serverUrl: String) -> String {
        guard let rawPrefix = rawPrefix else {
            if let u = URL(string: serverUrl) {
                let host = (u.host ?? "").lowercased()
                if u.port == 8000 || host == "127.0.0.1" || host == "localhost" {
                    return ""
                }
            }
            return "/api"
        }
        var p = rawPrefix.trimmingCharacters(in: .whitespacesAndNewlines)
        if p.isEmpty || p == "/" {
            return ""
        }
        if !p.hasPrefix("/") {
            p = "/" + p
        }
        while p.hasSuffix("/") && p.count > 1 {
            p.removeLast()
        }
        return p
    }

    func probe(candidateUrl: String, completion: @escaping (ServerProbeResult) -> Void) {
        let normalized: String
        do {
            normalized = try ServerConfigStore.normalizeServerUrl(candidateUrl)
        } catch {
            completion(ServerProbeResult(
                ok: false,
                serverUrl: candidateUrl,
                apiPrefix: "/api",
                message: error.localizedDescription
            ))
            return
        }

        var prefixes = ["/api", ""]
        if let parsed = URL(string: normalized) {
            let host = (parsed.host ?? "").lowercased()
            if parsed.port == 8000 || host == "127.0.0.1" || host == "localhost" {
                prefixes = ["", "/api"]
            }
        }

        DispatchQueue.global(qos: .userInitiated).async {
            let cfg = URLSessionConfiguration.ephemeral
            cfg.timeoutIntervalForRequest = 8
            cfg.timeoutIntervalForResource = 8
            let session = URLSession(configuration: cfg)
            defer { session.invalidateAndCancel() }

            for prefix in prefixes {
                let target = normalized + prefix + "/health"
                guard let url = URL(string: target) else { continue }
                let sem = DispatchSemaphore(value: 0)
                var ok = false
                let task = session.dataTask(with: url) { _, resp, err in
                    if err == nil, let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) {
                        ok = true
                    }
                    sem.signal()
                }
                task.resume()
                _ = sem.wait(timeout: .now() + 9)
                if ok {
                    let msg = prefix.isEmpty ? "连接正常（直连后端）" : "连接正常（Nginx /api 代理）"
                    completion(ServerProbeResult(ok: true, serverUrl: normalized, apiPrefix: prefix, message: msg))
                    return
                }
            }

            completion(ServerProbeResult(
                ok: false,
                serverUrl: normalized,
                apiPrefix: prefixes[0],
                message: "无法连接到服务器健康检查接口，请确认地址与网络状态。"
            ))
        }
    }

    private func loadInternal() -> DesktopConfig {
        var cfg = DesktopConfig()
        guard let data = try? Data(contentsOf: configPath),
              let map = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return cfg
        }
        if let rawUrl = map["serverUrl"] as? String,
           let norm = try? ServerConfigStore.normalizeServerUrl(rawUrl) {
            cfg.serverUrl = norm
        }
        if let rawPrefix = map["apiPrefix"] as? String {
            cfg.apiPrefix = ServerConfigStore.normalizeApiPrefix(rawPrefix, serverUrl: cfg.serverUrl)
        }
        if let dl = map["downloadDir"] as? String { cfg.downloadDir = dl }
        if let dark = map["darkTheme"] as? Bool { cfg.darkTheme = dark }
        if let w = map["windowWidth"] as? Int { cfg.windowWidth = w }
        if let h = map["windowHeight"] as? Int { cfg.windowHeight = h }
        if let l = map["windowLeft"] as? Int { cfg.windowLeft = l }
        if let t = map["windowTop"] as? Int { cfg.windowTop = t }
        if let max = map["windowMaximized"] as? Bool { cfg.windowMaximized = max }
        if let hb = map["hasWindowBounds"] as? Bool {
            cfg.hasWindowBounds = hb
        } else if map["windowLeft"] != nil && map["windowTop"] != nil {
            cfg.hasWindowBounds = true
        }
        if let ct = map["closeToTray"] as? Bool { cfg.closeToTray = ct }
        if let ac = map["autoCheckUpdates"] as? Bool { cfg.autoCheckUpdates = ac }
        return cfg
    }

    private func saveInternalLocked(_ cfg: DesktopConfig) {
        let map: [String: Any] = [
            "serverUrl": cfg.serverUrl,
            "apiPrefix": cfg.apiPrefix,
            "downloadDir": cfg.downloadDir,
            "darkTheme": cfg.darkTheme,
            "windowWidth": cfg.windowWidth,
            "windowHeight": cfg.windowHeight,
            "windowLeft": cfg.windowLeft,
            "windowTop": cfg.windowTop,
            "windowMaximized": cfg.windowMaximized,
            "hasWindowBounds": cfg.hasWindowBounds,
            "closeToTray": cfg.closeToTray,
            "autoCheckUpdates": cfg.autoCheckUpdates
        ]
        if let data = try? JSONSerialization.data(withJSONObject: map, options: [.prettyPrinted]) {
            try? data.write(to: configPath, options: .atomic)
        }
    }
}
