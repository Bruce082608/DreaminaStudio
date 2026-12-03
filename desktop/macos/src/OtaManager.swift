import CryptoKit
import Foundation

final class DesktopOtaManager {
    private let maxZipEntries = 2000
    private let maxUnconfirmedBoots = 2

    private let appDataRoot: URL
    private let bundlesDir: URL
    private let tmpDir: URL
    private let statePath: URL
    private let stateLock = NSLock()
    private let downloadLock = NSLock()
    private var isDownloading = false

    private var _activeVersion: Int = 0
    private var _activeLabel: String = ""
    private var _activeDir: URL?

    private struct OtaState {
        var nativeVersionCode: Int = 0
        var activeVersion: Int = 0
        var activeLabel: String = ""
        var activeSha: String = ""
        var confirmedVersion: Int = 0
        var confirmedLabel: String = ""
        var pendingVersion: Int = 0
        var pendingLabel: String = ""
        var pendingSha: String = ""
        var bootAttempts: Int = 0
    }

    init(appDataRoot: URL) {
        self.appDataRoot = appDataRoot
        self.bundlesDir = appDataRoot.appendingPathComponent("ota_bundles", isDirectory: true)
        self.tmpDir = appDataRoot.appendingPathComponent("ota_tmp", isDirectory: true)
        self.statePath = appDataRoot.appendingPathComponent("ota_state.json", isDirectory: false)
    }

    var activeVersion: Int {
        stateLock.lock()
        defer { stateLock.unlock() }
        return _activeVersion
    }

    var activeLabel: String {
        stateLock.lock()
        defer { stateLock.unlock() }
        return _activeLabel
    }

    var pendingVersion: Int {
        stateLock.lock()
        defer { stateLock.unlock() }
        let st = loadStateLocked()
        return (st.pendingVersion > 0 && hasValidBundle(st.pendingVersion)) ? st.pendingVersion : 0
    }

    var pendingLabel: String {
        stateLock.lock()
        defer { stateLock.unlock() }
        let st = loadStateLocked()
        if st.pendingVersion > 0 && hasValidBundle(st.pendingVersion) {
            return st.pendingLabel
        }
        return ""
    }

    func prepareOnStartup(currentNativeVersionCode: Int) {
        stateLock.lock()
        defer { stateLock.unlock() }
        var st = loadStateLocked()
        if st.nativeVersionCode != currentNativeVersionCode {
            resetLocked(&st, nativeVersionCode: currentNativeVersionCode)
            return
        }

        if st.pendingVersion > 0 && hasValidBundle(st.pendingVersion) {
            st.activeVersion = st.pendingVersion
            st.activeLabel = st.pendingLabel
            st.activeSha = st.pendingSha
            st.pendingVersion = 0
            st.pendingLabel = ""
            st.pendingSha = ""
            st.bootAttempts = 1
            saveStateLocked(st)
        } else if st.activeVersion > 0 && st.activeVersion != st.confirmedVersion {
            st.bootAttempts += 1
            if st.bootAttempts > maxUnconfirmedBoots {
                if st.confirmedVersion > 0 && hasValidBundle(st.confirmedVersion) {
                    st.activeVersion = st.confirmedVersion
                    st.activeLabel = st.confirmedLabel
                    st.bootAttempts = 0
                } else {
                    st.activeVersion = 0
                    st.activeLabel = ""
                    st.activeSha = ""
                    st.bootAttempts = 0
                }
            }
            saveStateLocked(st)
        }

        if st.activeVersion > 0 && !hasValidBundle(st.activeVersion) {
            st.activeVersion = 0
            st.activeLabel = ""
            st.activeSha = ""
            st.bootAttempts = 0
            saveStateLocked(st)
        }

        syncRuntimeFieldsLocked(st)
        pruneUnusedBundlesLocked(st)
    }

    func tryReadStaticFile(_ lookupPath: String) -> Data? {
        stateLock.lock()
        let dir = _activeDir
        stateLock.unlock()

        guard let activeDir = dir else { return nil }
        var rel = lookupPath.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        if rel.isEmpty { rel = "index.html" }

        let standardizedRoot = activeDir.standardizedFileURL.path
        let candidate = activeDir.appendingPathComponent(rel, isDirectory: false).standardizedFileURL
        let prefix = standardizedRoot.hasSuffix("/") ? standardizedRoot : standardizedRoot + "/"
        guard candidate.path.hasPrefix(prefix) else { return nil }
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: candidate.path, isDirectory: &isDir), !isDir.boolValue else {
            return nil
        }
        return try? Data(contentsOf: candidate)
    }

    func downloadAndStage(
        resolvedUrl: String,
        bundleVersion: Int,
        label: String,
        expectedSha256: String,
        emitProgress: @escaping ([String: Any]) -> Void,
        completion: @escaping (Result<[String: Any], Error>) -> Void
    ) {
        guard bundleVersion > 0 else {
            completion(.failure(makeError("热更新版本号无效。")))
            return
        }
        guard !resolvedUrl.isEmpty, let url = URL(string: resolvedUrl) else {
            completion(.failure(makeError("热更新包下载地址为空。")))
            return
        }

        let safeLabel = label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            ? "热更 #\(bundleVersion)"
            : label.trimmingCharacters(in: .whitespacesAndNewlines)
        let normalizedExpected = expectedSha256.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()

        stateLock.lock()
        let st = loadStateLocked()
        if _activeVersion == bundleVersion && hasValidBundle(bundleVersion) {
            let activeLbl = _activeLabel.isEmpty ? safeLabel : _activeLabel
            let activeSha = st.activeSha
            stateLock.unlock()
            completion(.success([
                "status": "ready",
                "bundleVersion": bundleVersion,
                "label": activeLbl,
                "sha256": activeSha
            ]))
            return
        }
        if st.pendingVersion == bundleVersion && hasValidBundle(bundleVersion) {
            let existingSha = st.pendingSha
            if normalizedExpected.isEmpty || normalizedExpected == existingSha.lowercased() {
                let pendingLbl = st.pendingLabel.isEmpty ? safeLabel : st.pendingLabel
                stateLock.unlock()
                emit(emitProgress, "ready", 0, 0, 100, "热更新已就绪")
                completion(.success([
                    "status": "ready",
                    "bundleVersion": bundleVersion,
                    "label": pendingLbl,
                    "sha256": existingSha
                ]))
                return
            }
        }
        stateLock.unlock()

        downloadLock.lock()
        if isDownloading {
            downloadLock.unlock()
            completion(.failure(makeError("热更新正在下载中，请稍候。")))
            return
        }
        isDownloading = true
        downloadLock.unlock()

        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            guard let self = self else { return }
            defer {
                self.downloadLock.lock()
                self.isDownloading = false
                self.downloadLock.unlock()
            }

            let partZip = self.tmpDir.appendingPathComponent("ota-v\(bundleVersion).zip.part")
            let stagingDir = self.tmpDir.appendingPathComponent("stage-v\(bundleVersion)-\(Int(Date().timeIntervalSince1970 * 1000))", isDirectory: true)
            defer {
                try? FileManager.default.removeItem(at: partZip)
                try? FileManager.default.removeItem(at: stagingDir)
            }

            do {
                try FileManager.default.createDirectory(at: self.tmpDir, withIntermediateDirectories: true)
                try FileManager.default.createDirectory(at: self.bundlesDir, withIntermediateDirectories: true)
                try? FileManager.default.removeItem(at: partZip)

                self.emit(emitProgress, "downloading", 0, -1, 0, "正在后台下载热更新…")

                let cfg = URLSessionConfiguration.ephemeral
                cfg.timeoutIntervalForRequest = 60
                cfg.timeoutIntervalForResource = 300
                let session = URLSession(configuration: cfg)
                defer { session.invalidateAndCancel() }

                let sem = DispatchSemaphore(value: 0)
                var downloadedTempUrl: URL?
                var respStatus = 0
                var dlErr: Error?
                let task = session.downloadTask(with: url) { tmpUrl, resp, err in
                    dlErr = err
                    if let http = resp as? HTTPURLResponse {
                        respStatus = http.statusCode
                    }
                    if let tmpUrl = tmpUrl, err == nil {
                        do {
                            try FileManager.default.moveItem(at: tmpUrl, to: partZip)
                            downloadedTempUrl = partZip
                        } catch {
                            dlErr = error
                        }
                    }
                    sem.signal()
                }
                task.resume()
                _ = sem.wait(timeout: .now() + 305)

                if let dlErr = dlErr {
                    throw dlErr
                }
                if !(200...299).contains(respStatus) {
                    throw self.makeError("热更新下载失败（HTTP \(respStatus)）")
                }
                guard let zipFile = downloadedTempUrl else {
                    throw self.makeError("热更新下载文件无效。")
                }

                let attrs = (try? FileManager.default.attributesOfItem(atPath: zipFile.path)) ?? [:]
                let totalBytes = (attrs[.size] as? NSNumber)?.int64Value ?? 0

                self.emit(emitProgress, "verifying", totalBytes, totalBytes, 100, "正在校验热更新完整性…")
                let computedSha = try self.computeSha256(fileUrl: zipFile)
                if !normalizedExpected.isEmpty && computedSha.lowercased() != normalizedExpected {
                    throw self.makeError("热更新包 SHA-256 校验失败，已自动丢弃。")
                }

                self.emit(emitProgress, "extracting", totalBytes, totalBytes, 100, "正在准备热更新资源…")
                try FileManager.default.createDirectory(at: stagingDir, withIntermediateDirectories: true)
                try self.extractZipSafe(zipUrl: zipFile, stageDir: stagingDir)

                let finalDir = self.getBundleDir(bundleVersion)
                self.stateLock.lock()
                if self._activeVersion != bundleVersion {
                    try? FileManager.default.removeItem(at: finalDir)
                    try FileManager.default.moveItem(at: stagingDir, to: finalDir)
                }
                var updated = self.loadStateLocked()
                updated.pendingVersion = bundleVersion
                updated.pendingLabel = safeLabel
                updated.pendingSha = computedSha
                self.saveStateLocked(updated)
                self.pruneUnusedBundlesLocked(updated)
                self.stateLock.unlock()

                self.emit(emitProgress, "ready", totalBytes, totalBytes, 100, "新版本已就绪，可随时刷新应用")
                completion(.success([
                    "status": "ready",
                    "bundleVersion": bundleVersion,
                    "label": safeLabel,
                    "sha256": computedSha
                ]))
            } catch {
                completion(.failure(error))
            }
        }
    }

    func applyPendingNow() -> Int {
        stateLock.lock()
        defer { stateLock.unlock() }
        var st = loadStateLocked()
        if st.pendingVersion > 0 && hasValidBundle(st.pendingVersion) {
            st.activeVersion = st.pendingVersion
            st.activeLabel = st.pendingLabel
            st.activeSha = st.pendingSha
            st.pendingVersion = 0
            st.pendingLabel = ""
            st.pendingSha = ""
            st.bootAttempts = 1
            saveStateLocked(st)
            syncRuntimeFieldsLocked(st)
            pruneUnusedBundlesLocked(st)
            return st.activeVersion
        }
        return _activeVersion
    }

    func confirmActive() -> [String: Any] {
        stateLock.lock()
        defer { stateLock.unlock() }
        var st = loadStateLocked()
        let active = st.activeVersion
        if active <= 0 {
            return ["confirmed": true, "webVersion": 0]
        }
        if st.confirmedVersion != active || st.bootAttempts != 0 {
            st.confirmedVersion = active
            st.confirmedLabel = st.activeLabel
            st.bootAttempts = 0
            saveStateLocked(st)
            pruneUnusedBundlesLocked(st)
        }
        return ["confirmed": true, "webVersion": active]
    }

    func resetToBundled(currentNativeVersionCode: Int) {
        stateLock.lock()
        defer { stateLock.unlock() }
        var st = loadStateLocked()
        resetLocked(&st, nativeVersionCode: currentNativeVersionCode)
    }

    private func resetLocked(_ st: inout OtaState, nativeVersionCode: Int) {
        st.nativeVersionCode = nativeVersionCode
        st.activeVersion = 0
        st.activeLabel = ""
        st.activeSha = ""
        st.confirmedVersion = 0
        st.confirmedLabel = ""
        st.pendingVersion = 0
        st.pendingLabel = ""
        st.pendingSha = ""
        st.bootAttempts = 0
        saveStateLocked(st)

        _activeVersion = 0
        _activeLabel = ""
        _activeDir = nil

        try? FileManager.default.removeItem(at: bundlesDir)
        try? FileManager.default.removeItem(at: tmpDir)
    }

    private func syncRuntimeFieldsLocked(_ st: OtaState) {
        if st.activeVersion > 0 && hasValidBundle(st.activeVersion) {
            _activeVersion = st.activeVersion
            _activeLabel = st.activeLabel
            _activeDir = getBundleDir(st.activeVersion)
        } else {
            _activeVersion = 0
            _activeLabel = ""
            _activeDir = nil
        }
    }

    private func pruneUnusedBundlesLocked(_ st: OtaState) {
        guard let children = try? FileManager.default.contentsOfDirectory(at: bundlesDir, includingPropertiesForKeys: nil) else {
            return
        }
        var keep = Set<String>()
        if st.activeVersion > 0 { keep.insert("v\(st.activeVersion)") }
        if st.confirmedVersion > 0 { keep.insert("v\(st.confirmedVersion)") }
        if st.pendingVersion > 0 { keep.insert("v\(st.pendingVersion)") }
        for child in children where !keep.contains(child.lastPathComponent) {
            try? FileManager.default.removeItem(at: child)
        }
    }

    private func hasValidBundle(_ version: Int) -> Bool {
        guard version > 0 else { return false }
        let idx = getBundleDir(version).appendingPathComponent("index.html", isDirectory: false)
        return FileManager.default.fileExists(atPath: idx.path)
    }

    private func getBundleDir(_ version: Int) -> URL {
        return bundlesDir.appendingPathComponent("v\(version)", isDirectory: true)
    }

    private func extractZipSafe(zipUrl: URL, stageDir: URL) throws {
        // Validate zip entries for Zip Slip and entry count before invoking unzip.
        let listProc = Process()
        listProc.executableURL = URL(fileURLWithPath: "/usr/bin/zipinfo")
        listProc.arguments = ["-1", zipUrl.path]
        let outPipe = Pipe()
        listProc.standardOutput = outPipe
        listProc.standardError = Pipe()
        try listProc.run()
        let listData = outPipe.fileHandleForReading.readDataToEndOfFile()
        listProc.waitUntilExit()
        guard listProc.terminationStatus == 0 else {
            throw makeError("无法解析热更新压缩包。")
        }

        let entries = (String(data: listData, encoding: .utf8) ?? "")
            .split(separator: "\n")
            .map { String($0) }
        if entries.count > maxZipEntries {
            throw makeError("热更新包文件数量异常，已中止解压。")
        }
        for entry in entries {
            let clean = entry.replacingOccurrences(of: "\\", with: "/")
            if clean.hasPrefix("/") || clean.split(separator: "/").contains("..") {
                throw makeError("检测到非法热更新压缩路径：\(entry)")
            }
        }

        let unzipProc = Process()
        unzipProc.executableURL = URL(fileURLWithPath: "/usr/bin/unzip")
        unzipProc.arguments = ["-qq", "-o", zipUrl.path, "-d", stageDir.path]
        unzipProc.standardOutput = Pipe()
        unzipProc.standardError = Pipe()
        try unzipProc.run()
        unzipProc.waitUntilExit()
        guard unzipProc.terminationStatus == 0 else {
            throw makeError("解压热更新包失败。")
        }

        let indexFile = stageDir.appendingPathComponent("index.html", isDirectory: false)
        guard FileManager.default.fileExists(atPath: indexFile.path) else {
            throw makeError("热更新包缺少 index.html，已中止应用。")
        }
    }

    private func computeSha256(fileUrl: URL) throws -> String {
        let handle = try FileHandle(forReadingFrom: fileUrl)
        defer { try? handle.close() }
        var hasher = SHA256()
        while true {
            let chunk = handle.readData(ofLength: 256 * 1024)
            if chunk.isEmpty { break }
            hasher.update(data: chunk)
        }
        return hasher.finalize().map { String(format: "%02x", $0) }.joined()
    }

    private func loadStateLocked() -> OtaState {
        var st = OtaState()
        guard let data = try? Data(contentsOf: statePath),
              let map = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            return st
        }
        if let v = map["nativeVersionCode"] as? Int { st.nativeVersionCode = v }
        if let v = map["activeVersion"] as? Int { st.activeVersion = v }
        if let v = map["activeLabel"] as? String { st.activeLabel = v }
        if let v = map["activeSha"] as? String { st.activeSha = v }
        if let v = map["confirmedVersion"] as? Int { st.confirmedVersion = v }
        if let v = map["confirmedLabel"] as? String { st.confirmedLabel = v }
        if let v = map["pendingVersion"] as? Int { st.pendingVersion = v }
        if let v = map["pendingLabel"] as? String { st.pendingLabel = v }
        if let v = map["pendingSha"] as? String { st.pendingSha = v }
        if let v = map["bootAttempts"] as? Int { st.bootAttempts = v }
        return st
    }

    private func saveStateLocked(_ st: OtaState) {
        try? FileManager.default.createDirectory(at: appDataRoot, withIntermediateDirectories: true)
        let map: [String: Any] = [
            "nativeVersionCode": st.nativeVersionCode,
            "activeVersion": st.activeVersion,
            "activeLabel": st.activeLabel,
            "activeSha": st.activeSha,
            "confirmedVersion": st.confirmedVersion,
            "confirmedLabel": st.confirmedLabel,
            "pendingVersion": st.pendingVersion,
            "pendingLabel": st.pendingLabel,
            "pendingSha": st.pendingSha,
            "bootAttempts": st.bootAttempts
        ]
        if let data = try? JSONSerialization.data(withJSONObject: map, options: []) {
            try? data.write(to: statePath, options: .atomic)
        }
    }

    private func emit(_ fn: @escaping ([String: Any]) -> Void, _ status: String, _ dl: Int64, _ total: Int64, _ pct: Int, _ msg: String) {
        fn([
            "status": status,
            "downloadedBytes": dl,
            "totalBytes": total,
            "percent": pct,
            "message": msg
        ])
    }

    private func makeError(_ msg: String) -> NSError {
        return NSError(domain: "DreaminaStudio", code: 2, userInfo: [NSLocalizedDescriptionKey: msg])
    }
}
