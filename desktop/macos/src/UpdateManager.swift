import CryptoKit
import Foundation

final class DesktopUpdateManager: NSObject, URLSessionDataDelegate {
    private let updatesDir: URL
    private let lock = NSLock()
    private var activeTask: URLSessionDataTask?
    private var activeSession: URLSession?
    private var activeDownload = false
    private var cancelled = false

    private var partPath: URL?
    private var stagedPath: URL?
    private var fileHandle: FileHandle?
    private var hasher = SHA256()
    private var downloadedBytes: Int64 = 0
    private var totalBytes: Int64 = -1
    private var lastEmitTime: CFAbsoluteTime = 0
    private var lastSpeedTime: CFAbsoluteTime = 0
    private var lastSpeedBytes: Int64 = 0
    private var speedBps: Int64 = 0
    private var expectedSha256: String = ""
    private var emitProgress: (([String: Any]) -> Void)?
    private var completion: ((Result<[String: Any], Error>) -> Void)?

    init(appDataRoot: URL) {
        self.updatesDir = appDataRoot.appendingPathComponent("Updates", isDirectory: true)
        super.init()
    }

    func downloadAndStagePackage(
        resolvedUrl: String,
        fileName: String,
        expectedSha256: String,
        versionCode: Int,
        emitProgress: @escaping ([String: Any]) -> Void,
        completion: @escaping (Result<[String: Any], Error>) -> Void
    ) {
        guard !resolvedUrl.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              let url = URL(string: resolvedUrl) else {
            completion(.failure(makeError("未获取到桌面端更新包下载地址。")))
            return
        }

        lock.lock()
        if activeDownload {
            lock.unlock()
            completion(.failure(makeError("更新包正在下载中，请稍候。")))
            return
        }
        activeDownload = true
        cancelled = false
        lock.unlock()

        do {
            try FileManager.default.createDirectory(at: updatesDir, withIntermediateDirectories: true)
        } catch {
            finishWithError(error)
            return
        }

        let ext = resolvePackageExtension(fileName: fileName, url: url)
        let safeCode = versionCode > 0 ? versionCode : 0
        let cleanName: String
        if safeCode > 0 {
            cleanName = "DreaminaStudio-update-v\(safeCode)\(ext)"
        } else if !fileName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            cleanName = URL(fileURLWithPath: fileName).lastPathComponent
        } else {
            cleanName = "DreaminaStudio-update\(ext)"
        }

        let targetUrl = updatesDir.appendingPathComponent(cleanName, isDirectory: false)
        let tmpUrl = updatesDir.appendingPathComponent(cleanName + ".part", isDirectory: false)
        try? FileManager.default.removeItem(at: tmpUrl)
        FileManager.default.createFile(atPath: tmpUrl.path, contents: nil)

        guard let handle = try? FileHandle(forWritingTo: tmpUrl) else {
            finishWithError(makeError("无法创建本地更新缓存文件。"))
            return
        }

        lock.lock()
        self.partPath = tmpUrl
        self.stagedPath = targetUrl
        self.fileHandle = handle
        self.hasher = SHA256()
        self.downloadedBytes = 0
        self.totalBytes = -1
        self.lastEmitTime = CFAbsoluteTimeGetCurrent()
        self.lastSpeedTime = self.lastEmitTime
        self.lastSpeedBytes = 0
        self.speedBps = 0
        self.expectedSha256 = expectedSha256.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        self.emitProgress = emitProgress
        self.completion = completion
        lock.unlock()

        emit(emitProgress, status: "downloading", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: "正在连接下载服务器…")

        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 60
        cfg.timeoutIntervalForResource = 900
        let session = URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
        let task = session.dataTask(with: url)

        lock.lock()
        self.activeSession = session
        self.activeTask = task
        lock.unlock()

        task.resume()
    }

    func cancelDownload() -> Bool {
        lock.lock()
        guard activeDownload, let task = activeTask else {
            lock.unlock()
            return false
        }
        cancelled = true
        lock.unlock()
        task.cancel()
        return true
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse, completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
        if let http = response as? HTTPURLResponse, !(200...299).contains(http.statusCode) {
            completionHandler(.cancel)
            finishWithError(makeError("下载更新包失败（HTTP \(http.statusCode)）"))
            return
        }
        lock.lock()
        if response.expectedContentLength > 0 {
            totalBytes = response.expectedContentLength
        }
        lock.unlock()
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        lock.lock()
        guard activeDownload, !cancelled, let handle = fileHandle else {
            lock.unlock()
            return
        }
        handle.write(data)
        hasher.update(data: data)
        downloadedBytes += Int64(data.count)

        let now = CFAbsoluteTimeGetCurrent()
        if now - lastSpeedTime >= 0.5 {
            let deltaBytes = downloadedBytes - lastSpeedBytes
            let deltaSec = max(0.05, now - lastSpeedTime)
            speedBps = Int64(Double(deltaBytes) / deltaSec)
            lastSpeedBytes = downloadedBytes
            lastSpeedTime = now
        }

        let shouldEmit = (now - lastEmitTime >= 0.12)
        if shouldEmit {
            lastEmitTime = now
        }
        let dl = downloadedBytes
        let tot = totalBytes
        let spd = speedBps
        let emitFn = emitProgress
        lock.unlock()

        if shouldEmit, let emitFn = emitFn {
            let pct = tot > 0 ? min(100, Int((dl * 100) / tot)) : -1
            emit(emitFn, status: "downloading", downloaded: dl, total: tot, percent: pct, speedBps: spd, message: "正在下载 macOS 更新包…")
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let wasCancelled = cancelled
        let handle = fileHandle
        fileHandle = nil
        let tmpUrl = partPath
        let targetUrl = stagedPath
        let expected = expectedSha256
        let dl = downloadedBytes
        let emitFn = emitProgress
        let done = completion
        let digest = hasher.finalize().map { String(format: "%02x", $0) }.joined()
        cleanupLocked(closeSession: true)
        lock.unlock()

        try? handle?.close()

        if wasCancelled {
            if let tmpUrl = tmpUrl { try? FileManager.default.removeItem(at: tmpUrl) }
            if let emitFn = emitFn {
                emit(emitFn, status: "cancelled", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: "已取消下载")
            }
            done?(.success(["status": "cancelled"]))
            return
        }

        if let error = error {
            if let tmpUrl = tmpUrl { try? FileManager.default.removeItem(at: tmpUrl) }
            if let emitFn = emitFn {
                emit(emitFn, status: "error", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: error.localizedDescription)
            }
            done?(.failure(error))
            return
        }

        guard let tmpUrl = tmpUrl, let targetUrl = targetUrl, FileManager.default.fileExists(atPath: tmpUrl.path) else {
            let err = makeError("更新包下载失败。")
            if let emitFn = emitFn {
                emit(emitFn, status: "error", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: err.localizedDescription)
            }
            done?(.failure(err))
            return
        }

        if let emitFn = emitFn {
            emit(emitFn, status: "verifying", downloaded: dl, total: dl, percent: 100, speedBps: 0, message: "正在校验安装包 SHA-256 完整性…")
        }

        if !expected.isEmpty && digest.lowercased() != expected {
            try? FileManager.default.removeItem(at: tmpUrl)
            let err = makeError("更新包 SHA-256 完整性校验失败，请重试。")
            if let emitFn = emitFn {
                emit(emitFn, status: "error", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: err.localizedDescription)
            }
            done?(.failure(err))
            return
        }

        do {
            try? FileManager.default.removeItem(at: targetUrl)
            try FileManager.default.moveItem(at: tmpUrl, to: targetUrl)
        } catch {
            try? FileManager.default.removeItem(at: tmpUrl)
            if let emitFn = emitFn {
                emit(emitFn, status: "error", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: error.localizedDescription)
            }
            done?(.failure(error))
            return
        }

        if let emitFn = emitFn {
            emit(emitFn, status: "installing", downloaded: dl, total: dl, percent: 100, speedBps: 0, message: "校验通过，正在打开安装包…")
        }
        done?(.success([
            "status": "installing",
            "path": targetUrl.path
        ]))
    }

    private func finishWithError(_ error: Error) {
        lock.lock()
        let handle = fileHandle
        fileHandle = nil
        let tmpUrl = partPath
        let emitFn = emitProgress
        let done = completion
        cleanupLocked(closeSession: true)
        lock.unlock()

        try? handle?.close()
        if let tmpUrl = tmpUrl { try? FileManager.default.removeItem(at: tmpUrl) }
        if let emitFn = emitFn {
            emit(emitFn, status: "error", downloaded: 0, total: -1, percent: 0, speedBps: 0, message: error.localizedDescription)
        }
        done?(.failure(error))
    }

    private func cleanupLocked(closeSession: Bool) {
        activeDownload = false
        activeTask = nil
        partPath = nil
        stagedPath = nil
        emitProgress = nil
        completion = nil
        if closeSession {
            activeSession?.finishTasksAndInvalidate()
            activeSession = nil
        }
    }

    private func resolvePackageExtension(fileName: String, url: URL) -> String {
        let lowerName = fileName.lowercased()
        if lowerName.hasSuffix(".zip") { return ".zip" }
        if lowerName.hasSuffix(".dmg") { return ".dmg" }
        let pathLower = url.path.lowercased()
        if pathLower.hasSuffix(".zip") { return ".zip" }
        return ".dmg"
    }

    private func emit(
        _ fn: ([String: Any]) -> Void,
        status: String,
        downloaded: Int64,
        total: Int64,
        percent: Int,
        speedBps: Int64,
        message: String
    ) {
        fn([
            "status": status,
            "downloadedBytes": downloaded,
            "totalBytes": total,
            "percent": percent,
            "speedBps": speedBps,
            "message": message
        ])
    }

    private func makeError(_ msg: String) -> NSError {
        return NSError(domain: "DreaminaStudio", code: 3, userInfo: [NSLocalizedDescriptionKey: msg])
    }
}
