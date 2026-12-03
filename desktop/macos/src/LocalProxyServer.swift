import Darwin
import Foundation

final class LocalProxyServer {
    private let preferredPortStart: UInt16 = 41938
    private static let hopByHopRequestHeaders: Set<String> = [
        "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
        "te", "trailers", "transfer-encoding", "upgrade", "origin", "referer", "accept-encoding", "expect"
    ]
    private static let hopByHopResponseHeaders: Set<String> = [
        "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
        "te", "trailers", "transfer-encoding", "upgrade", "content-encoding", "content-length", "alt-svc"
    ]

    private let configStore: ServerConfigStore
    private let otaManager: DesktopOtaManager
    private let webDistRoot: URL?
    private let clientQueue = DispatchQueue(label: "xyz.dreaminastudio.proxy.clients", attributes: .concurrent)
    private var listenFd: Int32 = -1
    private var running = false
    private(set) var boundPort: UInt16 = 0

    var baseUrl: String {
        return "http://127.0.0.1:\(boundPort)"
    }

    init(configStore: ServerConfigStore, otaManager: DesktopOtaManager) {
        self.configStore = configStore
        self.otaManager = otaManager
        if let resUrl = Bundle.main.resourceURL?.appendingPathComponent("web-dist", isDirectory: true),
           FileManager.default.fileExists(atPath: resUrl.appendingPathComponent("index.html").path) {
            self.webDistRoot = resUrl
        } else {
            self.webDistRoot = nil
        }
    }

    func start() throws -> String {
        if running && listenFd >= 0 {
            return baseUrl
        }

        for offset in 0..<20 {
            let candidatePort = preferredPortStart + UInt16(offset)
            if let fd = tryBindLoopback(port: candidatePort) {
                listenFd = fd
                boundPort = candidatePort
                break
            }
        }

        if listenFd < 0 {
            guard let fd = tryBindLoopback(port: 0) else {
                throw NSError(domain: "DreaminaStudio", code: 10, userInfo: [NSLocalizedDescriptionKey: "无法启动桌面端本地代理服务。"])
            }
            listenFd = fd
            boundPort = readBoundPort(fd: fd)
        }

        running = true
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.acceptLoop()
        }
        return baseUrl
    }

    func stop() {
        running = false
        if listenFd >= 0 {
            Darwin.close(listenFd)
            listenFd = -1
        }
    }

    func resolveUpstreamUrl(_ rawUrl: String) -> String {
        let trimmed = rawUrl.trimmingCharacters(in: .whitespacesAndNewlines)
        if trimmed.isEmpty { return "" }
        let lower = trimmed.lowercased()
        if lower.hasPrefix("http://") || lower.hasPrefix("https://") {
            return trimmed
        }
        let cfg = configStore.getSnapshot()
        let baseServer = cfg.serverUrl.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        let apiPrefix = cfg.apiPrefix
        var path = trimmed.hasPrefix("/") ? trimmed : "/" + trimmed
        if path.lowercased().hasPrefix("/downloads/") {
            return baseServer + path
        }
        if path.lowercased() == "/api" {
            path = apiPrefix.isEmpty ? "/" : apiPrefix
        } else if path.lowercased().hasPrefix("/api/") {
            path = apiPrefix + String(path.dropFirst(4))
        } else if !apiPrefix.isEmpty && !path.lowercased().hasPrefix(apiPrefix.lowercased() + "/") {
            path = apiPrefix + path
        }
        return baseServer + path
    }

    private func tryBindLoopback(port: UInt16) -> Int32? {
        let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
        if fd < 0 { return nil }

        var yes: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &yes, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

        let bindRes = withUnsafePointer(to: &addr) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { saPtr in
                Darwin.bind(fd, saPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        if bindRes != 0 {
            Darwin.close(fd)
            return nil
        }
        if Darwin.listen(fd, 128) != 0 {
            Darwin.close(fd)
            return nil
        }
        return fd
    }

    private func readBoundPort(fd: Int32) -> UInt16 {
        var addr = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let res = withUnsafeMutablePointer(to: &addr) { ptr -> Int32 in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { saPtr in
                Darwin.getsockname(fd, saPtr, &len)
            }
        }
        if res == 0 {
            return UInt16(bigEndian: addr.sin_port)
        }
        return 0
    }

    private func acceptLoop() {
        while running && listenFd >= 0 {
            var clientAddr = sockaddr_in()
            var clientLen = socklen_t(MemoryLayout<sockaddr_in>.size)
            let clientFd = withUnsafeMutablePointer(to: &clientAddr) { ptr -> Int32 in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { saPtr in
                    Darwin.accept(listenFd, saPtr, &clientLen)
                }
            }
            if clientFd < 0 {
                if !running { break }
                continue
            }
            var noSigPipe: Int32 = 1
            setsockopt(clientFd, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))
            var noDelay: Int32 = 1
            setsockopt(clientFd, IPPROTO_TCP, TCP_NODELAY, &noDelay, socklen_t(MemoryLayout<Int32>.size))

            clientQueue.async { [weak self] in
                self?.handleClient(fd: clientFd)
            }
        }
    }

    private struct ParsedHttpRequest {
        let method: String
        let path: String
        let query: String
        let headers: [String: String]
        let body: Data
    }

    private func handleClient(fd: Int32) {
        defer { Darwin.close(fd) }
        guard let req = readRequest(fd: fd) else { return }
        if isProxyPath(req.path) {
            proxyRequest(req, clientFd: fd)
        } else {
            serveStatic(req, clientFd: fd)
        }
    }

    private func readRequest(fd: Int32) -> ParsedHttpRequest? {
        var buffer = Data()
        var temp = [UInt8](repeating: 0, count: 8192)
        var headerEndOffset: Int?

        let delimiter = Data([13, 10, 13, 10])
        while buffer.count < 65536 {
            let n = Darwin.recv(fd, &temp, temp.count, 0)
            if n <= 0 { return nil }
            buffer.append(temp, count: n)
            if let range = buffer.range(of: delimiter) {
                headerEndOffset = range.lowerBound
                break
            }
        }
        guard let headerEnd = headerEndOffset else { return nil }
        guard let headerText = String(data: buffer.subdata(in: 0..<headerEnd), encoding: .utf8)
                ?? String(data: buffer.subdata(in: 0..<headerEnd), encoding: .ascii) else {
            return nil
        }

        let lines = headerText.components(separatedBy: "\r\n")
        guard let requestLine = lines.first else { return nil }
        let parts = requestLine.split(separator: " ", maxSplits: 2)
        guard parts.count >= 2 else { return nil }

        let method = String(parts[0]).uppercased()
        let rawTarget = String(parts[1])
        var rawPath = rawTarget
        var query = ""
        if let qIdx = rawTarget.firstIndex(of: "?") {
            rawPath = String(rawTarget[..<qIdx])
            query = String(rawTarget[qIdx...])
        }
        let decodedPath = rawPath.removingPercentEncoding ?? rawPath

        var headers: [String: String] = [:]
        var headerOriginalKeys: [String: String] = [:]
        for line in lines.dropFirst() {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let key = line[..<colon].trimmingCharacters(in: .whitespaces)
            let val = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
            let lowerKey = key.lowercased()
            headers[lowerKey] = val
            headerOriginalKeys[lowerKey] = key
        }

        let bodyOffset = headerEnd + 4
        let prefetched = bodyOffset < buffer.count ? buffer.subdata(in: bodyOffset..<buffer.count) : Data()

        let isChunked = (headers["transfer-encoding"] ?? "").lowercased().contains("chunked")
        let contentLength = Int(headers["content-length"] ?? "0") ?? 0

        var body = Data()
        if isChunked {
            body = readChunkedBody(fd: fd, initial: prefetched)
        } else if contentLength > 0 {
            body.append(prefetched.prefix(contentLength))
            while body.count < contentLength {
                let remaining = min(65536, contentLength - body.count)
                var chunk = [UInt8](repeating: 0, count: remaining)
                let n = Darwin.recv(fd, &chunk, remaining, 0)
                if n <= 0 { break }
                body.append(chunk, count: n)
            }
        }

        var normalizedHeaders: [String: String] = [:]
        for (lowerKey, val) in headers {
            normalizedHeaders[headerOriginalKeys[lowerKey] ?? lowerKey] = val
        }

        return ParsedHttpRequest(method: method, path: decodedPath, query: query, headers: normalizedHeaders, body: body)
    }

    private func readChunkedBody(fd: Int32, initial: Data) -> Data {
        var streamBuf = initial
        var result = Data()
        var cursor = 0

        func ensureBytes(_ count: Int) -> Bool {
            var tmp = [UInt8](repeating: 0, count: 8192)
            while streamBuf.count - cursor < count {
                let n = Darwin.recv(fd, &tmp, tmp.count, 0)
                if n <= 0 { return false }
                streamBuf.append(tmp, count: n)
            }
            return true
        }

        func readLine() -> String? {
            var lineBytes = [UInt8]()
            while true {
                if !ensureBytes(1) { return nil }
                let b = streamBuf[cursor]
                cursor += 1
                if b == 10 { break }
                if b != 13 { lineBytes.append(b) }
            }
            return String(bytes: lineBytes, encoding: .ascii)
        }

        while let sizeLine = readLine() {
            let hexPart = sizeLine.split(separator: ";").first.map(String.init)?.trimmingCharacters(in: .whitespaces) ?? ""
            guard let chunkSize = Int(hexPart, radix: 16) else { break }
            if chunkSize == 0 {
                _ = readLine()
                break
            }
            if !ensureBytes(chunkSize + 2) { break }
            result.append(streamBuf.subdata(in: cursor..<(cursor + chunkSize)))
            cursor += chunkSize + 2
        }
        return result
    }

    private func isProxyPath(_ path: String) -> Bool {
        let lower = path.lowercased()
        return lower == "/api"
            || lower.hasPrefix("/api/")
            || lower.hasPrefix("/downloads/")
            || lower.hasPrefix("/outputs/")
            || lower.hasPrefix("/thumbs/")
            || lower.hasPrefix("/provider-media/")
    }

    private func serveStatic(_ req: ParsedHttpRequest, clientFd: Int32) {
        var lookup = (req.path.isEmpty || req.path == "/") ? "/index.html" : req.path
        var data = readStaticBytes(lookupPath: lookup)

        if data == nil && !lookup.contains(".") {
            if let fallback = readStaticBytes(lookupPath: "/index.html") {
                data = fallback
                lookup = "/index.html"
            }
        }

        guard let payload = data else {
            writeSimpleResponse(fd: clientFd, status: 404, reason: "Not Found", contentType: "text/plain; charset=utf-8", body: Data("Not Found".utf8))
            return
        }

        let total = payload.count
        var start = 0
        var end = max(0, total - 1)
        var isRange = false

        if let rangeVal = req.headers.first(where: { $0.key.caseInsensitiveCompare("Range") == .orderedSame })?.value,
           rangeVal.lowercased().hasPrefix("bytes="), total > 0 {
            let spec = String(rangeVal.dropFirst(6)).split(separator: ",").first.map(String.init)?.trimmingCharacters(in: .whitespaces) ?? ""
            let bounds = spec.split(separator: "-", omittingEmptySubsequences: false).map(String.init)
            if bounds.count == 2 {
                if let sVal = Int(bounds[0]) {
                    start = max(0, min(sVal, total - 1))
                    if let eVal = Int(bounds[1]) {
                        end = min(eVal, total - 1)
                    } else {
                        end = total - 1
                    }
                    isRange = true
                } else if let suffixLen = Int(bounds[1]), suffixLen > 0 {
                    start = max(0, total - suffixLen)
                    end = total - 1
                    isRange = true
                }
            }
        }

        let length = total == 0 ? 0 : max(0, end - start + 1)
        let mime = getMimeType(lookup)
        var head = isRange
            ? "HTTP/1.1 206 Partial Content\r\nContent-Range: bytes \(start)-\(end)/\(total)\r\n"
            : "HTTP/1.1 200 OK\r\n"
        head += "Content-Type: \(mime)\r\n"
        head += "Content-Length: \(length)\r\n"
        head += "Accept-Ranges: bytes\r\n"
        head += "Cache-Control: \(lookup == "/index.html" ? "no-cache" : "public, max-age=86400")\r\n"
        head += "Connection: close\r\n\r\n"

        guard writeAll(fd: clientFd, data: Data(head.utf8)) else { return }
        if req.method != "HEAD" && length > 0 {
            _ = writeAll(fd: clientFd, data: payload.subdata(in: start..<(start + length)))
        }
    }

    private func readStaticBytes(lookupPath: String) -> Data? {
        if let otaData = otaManager.tryReadStaticFile(lookupPath) {
            return otaData
        }
        guard let root = webDistRoot else { return nil }
        var rel = lookupPath.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        if rel.isEmpty { rel = "index.html" }
        let rootPath = root.standardizedFileURL.path
        let candidate = root.appendingPathComponent(rel, isDirectory: false).standardizedFileURL
        let prefix = rootPath.hasSuffix("/") ? rootPath : rootPath + "/"
        guard candidate.path.hasPrefix(prefix) else { return nil }
        var isDir: ObjCBool = false
        guard FileManager.default.fileExists(atPath: candidate.path, isDirectory: &isDir), !isDir.boolValue else {
            return nil
        }
        return try? Data(contentsOf: candidate)
    }

    private func proxyRequest(_ req: ParsedHttpRequest, clientFd: Int32) {
        let targetStr = resolveUpstreamUrl(req.path) + req.query
        guard let targetUrl = URL(string: targetStr) else {
            writeSimpleResponse(fd: clientFd, status: 400, reason: "Bad Request", contentType: "application/json; charset=utf-8", body: Data("{\"detail\":\"请求地址无效\"}".utf8))
            return
        }

        var upstreamReq = URLRequest(url: targetUrl)
        upstreamReq.httpMethod = req.method
        for (k, v) in req.headers {
            let lk = k.lowercased()
            if LocalProxyServer.hopByHopRequestHeaders.contains(lk) || lk == "content-length" {
                continue
            }
            upstreamReq.setValue(v, forHTTPHeaderField: k)
        }
        if !req.body.isEmpty {
            upstreamReq.httpBody = req.body
        }

        let handler = StreamingProxyDelegate(clientFd: clientFd, method: req.method, writeAll: writeAll, writeSimple: writeSimpleResponse)
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 600
        cfg.timeoutIntervalForResource = 1800
        let session = URLSession(configuration: cfg, delegate: handler, delegateQueue: nil)
        let task = session.dataTask(with: upstreamReq)
        task.resume()
        handler.wait()
        session.invalidateAndCancel()
    }

    private func writeSimpleResponse(fd: Int32, status: Int, reason: String, contentType: String, body: Data) {
        let head = "HTTP/1.1 \(status) \(reason)\r\nContent-Type: \(contentType)\r\nContent-Length: \(body.count)\r\nConnection: close\r\n\r\n"
        if writeAll(fd: fd, data: Data(head.utf8)) && !body.isEmpty {
            _ = writeAll(fd: fd, data: body)
        }
    }

    private func writeAll(fd: Int32, data: Data) -> Bool {
        if data.isEmpty { return true }
        return data.withUnsafeBytes { rawBuf -> Bool in
            guard let base = rawBuf.bindMemory(to: UInt8.self).baseAddress else { return true }
            var sent = 0
            while sent < data.count {
                let n = Darwin.send(fd, base.advanced(by: sent), data.count - sent, 0)
                if n <= 0 { return false }
                sent += n
            }
            return true
        }
    }

    private func getMimeType(_ path: String) -> String {
        let ext = URL(fileURLWithPath: path).pathExtension.lowercased()
        switch ext {
        case "html": return "text/html; charset=utf-8"
        case "js", "mjs": return "application/javascript; charset=utf-8"
        case "css": return "text/css; charset=utf-8"
        case "json", "webmanifest": return "application/json; charset=utf-8"
        case "svg": return "image/svg+xml"
        case "png": return "image/png"
        case "jpg", "jpeg": return "image/jpeg"
        case "webp": return "image/webp"
        case "gif": return "image/gif"
        case "ico": return "image/x-icon"
        case "woff2": return "font/woff2"
        case "woff": return "font/woff"
        case "mp4": return "video/mp4"
        case "webm": return "video/webm"
        case "mp3": return "audio/mpeg"
        case "wav": return "audio/wav"
        default: return "application/octet-stream"
        }
    }

    private final class StreamingProxyDelegate: NSObject, URLSessionDataDelegate {
        private let clientFd: Int32
        private let method: String
        private let writeAll: (Int32, Data) -> Bool
        private let writeSimple: (Int32, Int, String, String, Data) -> Void
        private let doneSem = DispatchSemaphore(value: 0)
        private var sentHeaders = false
        private var useChunked = false
        private var clientDisconnected = false

        init(
            clientFd: Int32,
            method: String,
            writeAll: @escaping (Int32, Data) -> Bool,
            writeSimple: @escaping (Int32, Int, String, String, Data) -> Void
        ) {
            self.clientFd = clientFd
            self.method = method
            self.writeAll = writeAll
            self.writeSimple = writeSimple
        }

        func wait() {
            _ = doneSem.wait(timeout: .now() + 1805)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse, completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
            guard let http = response as? HTTPURLResponse else {
                completionHandler(.cancel)
                doneSem.signal()
                return
            }

            let statusCode = http.statusCode
            let reason = HTTPURLResponse.localizedString(forStatusCode: statusCode)
            let contentType = (http.allHeaderFields.first { String(describing: $0.key).caseInsensitiveCompare("Content-Type") == .orderedSame }?.value as? String) ?? ""
            let isSse = contentType.lowercased().contains("text/event-stream")
            let respLength = response.expectedContentLength
            useChunked = isSse || respLength < 0

            var head = "HTTP/1.1 \(statusCode) \(reason)\r\n"
            for (rawKey, rawVal) in http.allHeaderFields {
                let key = String(describing: rawKey)
                if LocalProxyServer.hopByHopResponseHeaders.contains(key.lowercased()) {
                    continue
                }
                head += "\(key): \(rawVal)\r\n"
            }
            if useChunked {
                head += "Transfer-Encoding: chunked\r\n"
            } else {
                head += "Content-Length: \(respLength)\r\n"
            }
            head += "Connection: close\r\n\r\n"

            sentHeaders = true
            if !writeAll(clientFd, Data(head.utf8)) {
                clientDisconnected = true
                completionHandler(.cancel)
                doneSem.signal()
                return
            }
            completionHandler(.allow)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
            guard !clientDisconnected, !data.isEmpty, method != "HEAD" else { return }
            if useChunked {
                let prefix = Data((String(data.count, radix: 16, uppercase: true) + "\r\n").utf8)
                let suffix = Data("\r\n".utf8)
                if !writeAll(clientFd, prefix) || !writeAll(clientFd, data) || !writeAll(clientFd, suffix) {
                    clientDisconnected = true
                    dataTask.cancel()
                }
            } else {
                if !writeAll(clientFd, data) {
                    clientDisconnected = true
                    dataTask.cancel()
                }
            }
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            if !sentHeaders, let error = error {
                let escaped = error.localizedDescription
                    .replacingOccurrences(of: "\\", with: "\\\\")
                    .replacingOccurrences(of: "\"", with: "\\\"")
                    .replacingOccurrences(of: "\n", with: " ")
                let body = Data("{\"detail\":\"无法连接至后端服务：\(escaped)\"}".utf8)
                writeSimple(clientFd, 502, "Bad Gateway", "application/json; charset=utf-8", body)
            } else if sentHeaders && useChunked && !clientDisconnected {
                _ = writeAll(clientFd, Data("0\r\n\r\n".utf8))
            }
            doneSem.signal()
        }
    }
}
