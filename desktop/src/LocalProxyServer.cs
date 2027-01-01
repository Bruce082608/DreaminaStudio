using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Reflection;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace DreaminaStudio.Desktop
{
    /// <summary>
    /// Embedded loopback HTTP/1.1 server bound strictly to 127.0.0.1.
    /// Serves bundled Vite assets directly from the embedded web-dist.zip resource
    /// (zero disk extraction!) and transparently reverse-proxies /api/*, /outputs/*,
    /// /thumbs/*, and /provider-media/* with full SSE streaming, HTTP Range seeking,
    /// and large multipart upload support.
    /// </summary>
    internal sealed class LocalProxyServer : IDisposable
    {
        private const int PreferredPort = 41938;
        private static readonly HashSet<string> HopByHopRequestHeaders = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "host", "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
            "te", "trailers", "transfer-encoding", "upgrade", "origin", "referer", "accept-encoding", "expect",
            "x-dreamina-route"
        };

        private static readonly HashSet<string> HopByHopResponseHeaders = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
            "te", "trailers", "transfer-encoding", "upgrade", "content-encoding", "content-length", "alt-svc"
        };

        private readonly ServerConfigStore _configStore;
        private readonly DesktopOtaManager _otaManager;
        private readonly Dictionary<string, byte[]> _staticFiles = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
        private volatile Dictionary<string, byte[]> _localOverrideFiles;
        private readonly HttpClient _proxyClient;
        private TcpListener _listener;
        private CancellationTokenSource _cts;
        private int _boundPort;

        public string BaseUrl
        {
            get { return "http://127.0.0.1:" + _boundPort; }
        }

        public void SetLocalOverrideSnapshot(Dictionary<string, byte[]> files)
        {
            _localOverrideFiles = files;
        }

        public void ClearLocalOverride()
        {
            _localOverrideFiles = null;
        }

        public Dictionary<string, byte[]> GetEmbeddedStaticFilesSnapshot()
        {
            return new Dictionary<string, byte[]>(_staticFiles, StringComparer.OrdinalIgnoreCase);
        }

        public LocalProxyServer(ServerConfigStore configStore, DesktopOtaManager otaManager)
        {
            _configStore = configStore;
            _otaManager = otaManager;
            LoadEmbeddedWebBundle();

            var handler = new HttpClientHandler
            {
                AllowAutoRedirect = true,
                AutomaticDecompression = DecompressionMethods.GZip | DecompressionMethods.Deflate,
                UseCookies = false,
                MaxConnectionsPerServer = 24,
            };
            _proxyClient = new HttpClient(handler);
            _proxyClient.Timeout = Timeout.InfiniteTimeSpan;
        }

        private void LoadEmbeddedWebBundle()
        {
            Assembly asm = Assembly.GetExecutingAssembly();
            string resName = null;
            foreach (string name in asm.GetManifestResourceNames())
            {
                if (name.EndsWith("web-dist.zip", StringComparison.OrdinalIgnoreCase))
                {
                    resName = name;
                    break;
                }
            }
            if (resName == null) return;

            using (Stream stream = asm.GetManifestResourceStream(resName))
            {
                if (stream == null) return;
                using (var archive = new ZipArchive(stream, ZipArchiveMode.Read))
                {
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        if (string.IsNullOrEmpty(entry.Name)) continue;
                        string key = "/" + entry.FullName.Replace('\\', '/').TrimStart('/');
                        using (var es = entry.Open())
                        using (var ms = new MemoryStream())
                        {
                            es.CopyTo(ms);
                            _staticFiles[key] = ms.ToArray();
                        }
                    }
                }
            }
        }

        public string Start()
        {
            if (_listener != null) return BaseUrl;

            Exception lastError = null;
            for (int port = PreferredPort; port < PreferredPort + 20; port++)
            {
                try
                {
                    var candidate = new TcpListener(IPAddress.Loopback, port);
                    candidate.Start();
                    _listener = candidate;
                    _boundPort = port;
                    break;
                }
                catch (Exception ex)
                {
                    lastError = ex;
                }
            }

            if (_listener == null)
            {
                var ephemeral = new TcpListener(IPAddress.Loopback, 0);
                ephemeral.Start();
                _listener = ephemeral;
                _boundPort = ((IPEndPoint)ephemeral.LocalEndpoint).Port;
            }
            if (_listener == null && lastError != null) throw lastError;

            _cts = new CancellationTokenSource();
            Task.Run(() => AcceptLoopAsync(_cts.Token));
            return BaseUrl;
        }

        private async Task AcceptLoopAsync(CancellationToken token)
        {
            while (!token.IsCancellationRequested)
            {
                TcpClient client = null;
                try
                {
                    client = await _listener.AcceptTcpClientAsync().ConfigureAwait(false);
                }
                catch
                {
                    if (token.IsCancellationRequested) break;
                    continue;
                }

                TcpClient captured = client;
                Task ignored = Task.Run(() => HandleClientAsync(captured, token));
                if (ignored == null) continue;
            }
        }

        private async Task HandleClientAsync(TcpClient client, CancellationToken token)
        {
            using (client)
            {
                client.NoDelay = true;
                try
                {
                    using (NetworkStream netStream = client.GetStream())
                    {
                        var req = await ReadHttpRequestHeadAsync(netStream).ConfigureAwait(false);
                        if (req == null) return;

                        if (IsProxyPath(req.Path))
                        {
                            await ProxyRequestAsync(req, netStream, token).ConfigureAwait(false);
                        }
                        else
                        {
                            await ServeStaticAsync(req, netStream).ConfigureAwait(false);
                        }
                    }
                }
                catch
                {
                    // Client disconnected or upstream closed cleanly.
                }
            }
        }

        private static bool IsProxyPath(string path)
        {
            if (string.IsNullOrEmpty(path)) return false;
            return path.Equals("/api", StringComparison.OrdinalIgnoreCase)
                || path.StartsWith("/api/", StringComparison.OrdinalIgnoreCase)
                || path.StartsWith("/downloads/", StringComparison.OrdinalIgnoreCase)
                || path.StartsWith("/outputs/", StringComparison.OrdinalIgnoreCase)
                || path.StartsWith("/thumbs/", StringComparison.OrdinalIgnoreCase)
                || path.StartsWith("/provider-media/", StringComparison.OrdinalIgnoreCase);
        }

        internal bool IsLocalMediaUrl(Uri url)
        {
            return url != null && url.IsAbsoluteUri && url.Scheme == Uri.UriSchemeHttp
                && url.Host == "127.0.0.1" && url.Port == _boundPort
                && IsProxyPath(url.AbsolutePath) && !url.AbsolutePath.StartsWith("/downloads/", StringComparison.OrdinalIgnoreCase);
        }

        public string ResolveUpstreamUrl(string rawUrl)
        {
            if (string.IsNullOrWhiteSpace(rawUrl)) return "";
            string trimmed = rawUrl.Trim();
            if (trimmed.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                trimmed.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                return trimmed;
            }

            DesktopConfig cfg = _configStore.GetSnapshot();
            string baseServer = (cfg.ServerUrl ?? "https://dreamer3.com").TrimEnd('/');
            string apiPrefix = cfg.ApiPrefix ?? "/api";

            string path = trimmed.StartsWith("/", StringComparison.Ordinal) ? trimmed : "/" + trimmed;
            if (path.StartsWith("/downloads/", StringComparison.OrdinalIgnoreCase))
            {
                return baseServer + path;
            }
            if (path.Equals("/api", StringComparison.OrdinalIgnoreCase))
            {
                path = string.IsNullOrEmpty(apiPrefix) ? "/" : apiPrefix;
            }
            else if (path.StartsWith("/api/", StringComparison.OrdinalIgnoreCase))
            {
                path = apiPrefix + path.Substring(4);
            }
            else if (!string.IsNullOrEmpty(apiPrefix) && !path.StartsWith(apiPrefix + "/", StringComparison.OrdinalIgnoreCase))
            {
                path = apiPrefix + path;
            }
            return baseServer + path;
        }

        private sealed class ParsedRequest
        {
            public string Method;
            public string RawTarget;
            public string Path;
            public string Query;
            public Dictionary<string, string> Headers;
            public byte[] PrefetchedBody;
            public long ContentLength;
            public bool IsChunked;
        }

        private static async Task<ParsedRequest> ReadHttpRequestHeadAsync(NetworkStream stream)
        {
            var headerBuf = new MemoryStream();
            var chunk = new byte[4096];
            int headerEnd = -1;

            while (headerBuf.Length < 65536)
            {
                int read = await stream.ReadAsync(chunk, 0, chunk.Length).ConfigureAwait(false);
                if (read <= 0) return null;
                headerBuf.Write(chunk, 0, read);

                byte[] arr = headerBuf.GetBuffer();
                int len = (int)headerBuf.Length;
                for (int i = Math.Max(0, len - read - 3); i <= len - 4; i++)
                {
                    if (arr[i] == 13 && arr[i + 1] == 10 && arr[i + 2] == 13 && arr[i + 3] == 10)
                    {
                        headerEnd = i;
                        break;
                    }
                }
                if (headerEnd >= 0) break;
            }
            if (headerEnd < 0) return null;

            byte[] all = headerBuf.ToArray();
            string headerText = Encoding.ASCII.GetString(all, 0, headerEnd);
            string[] lines = headerText.Split(new string[] { "\r\n" }, StringSplitOptions.None);
            if (lines.Length == 0) return null;

            string[] reqLine = lines[0].Split(' ');
            if (reqLine.Length < 2) return null;

            string method = reqLine[0].Trim().ToUpperInvariant();
            string rawTarget = reqLine[1].Trim();
            string path = rawTarget;
            string query = "";
            int qIdx = rawTarget.IndexOf('?');
            if (qIdx >= 0)
            {
                path = rawTarget.Substring(0, qIdx);
                query = rawTarget.Substring(qIdx);
            }

            var headers = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
            for (int i = 1; i < lines.Length; i++)
            {
                int colon = lines[i].IndexOf(':');
                if (colon <= 0) continue;
                string key = lines[i].Substring(0, colon).Trim();
                string val = lines[i].Substring(colon + 1).Trim();
                headers[key] = val;
            }

            long contentLength = 0;
            string clStr;
            if (headers.TryGetValue("Content-Length", out clStr))
            {
                long.TryParse(clStr, NumberStyles.Integer, CultureInfo.InvariantCulture, out contentLength);
            }
            string teStr;
            bool isChunked = headers.TryGetValue("Transfer-Encoding", out teStr)
                && teStr.IndexOf("chunked", StringComparison.OrdinalIgnoreCase) >= 0;

            int bodyOffset = headerEnd + 4;
            int prefetchedLen = Math.Max(0, all.Length - bodyOffset);
            byte[] prefetched = new byte[prefetchedLen];
            if (prefetchedLen > 0)
            {
                Buffer.BlockCopy(all, bodyOffset, prefetched, 0, prefetchedLen);
            }

            return new ParsedRequest
            {
                Method = method,
                RawTarget = rawTarget,
                Path = Uri.UnescapeDataString(path),
                Query = query,
                Headers = headers,
                PrefetchedBody = prefetched,
                ContentLength = contentLength,
                IsChunked = isChunked,
            };
        }

        private async Task ServeStaticAsync(ParsedRequest req, NetworkStream netStream)
        {
            string lookup = string.IsNullOrEmpty(req.Path) || req.Path == "/" ? "/index.html" : req.Path;
            Dictionary<string, byte[]> localFiles = _localOverrideFiles;
            bool isLocalOverride = localFiles != null;
            byte[] data = null;

            if (isLocalOverride)
            {
                if (!localFiles.TryGetValue(lookup, out data))
                {
                    if (!lookup.Contains("."))
                    {
                        if (localFiles.TryGetValue("/index.html", out data))
                        {
                            lookup = "/index.html";
                        }
                    }
                    if (data == null)
                    {
                        await WriteSimpleResponseAsync(netStream, 404, "Not Found", "text/plain; charset=utf-8", Encoding.UTF8.GetBytes("Not Found")).ConfigureAwait(false);
                        return;
                    }
                }
            }
            else
            {
                data = _otaManager != null ? _otaManager.TryReadStaticFile(lookup) : null;
                if (data == null && !_staticFiles.TryGetValue(lookup, out data))
                {
                    // SPA route fallback to index.html for extensionless routes.
                    if (!lookup.Contains("."))
                    {
                        byte[] otaIndex = _otaManager != null ? _otaManager.TryReadStaticFile("/index.html") : null;
                        if (otaIndex != null)
                        {
                            data = otaIndex;
                            lookup = "/index.html";
                        }
                        else if (_staticFiles.TryGetValue("/index.html", out data))
                        {
                            lookup = "/index.html";
                        }
                    }
                    if (data == null)
                    {
                        await WriteSimpleResponseAsync(netStream, 404, "Not Found", "text/plain; charset=utf-8", Encoding.UTF8.GetBytes("Not Found")).ConfigureAwait(false);
                        return;
                    }
                }
            }

            string mime = GetMimeType(lookup);
            long total = data.Length;
            long start = 0;
            long end = total - 1;
            bool isRange = false;

            string rangeHeader;
            if (req.Headers.TryGetValue("Range", out rangeHeader) &&
                rangeHeader.StartsWith("bytes=", StringComparison.OrdinalIgnoreCase) &&
                total > 0)
            {
                string spec = rangeHeader.Substring(6).Split(',')[0].Trim();
                string[] parts = spec.Split('-');
                if (parts.Length == 2)
                {
                    long sVal;
                    long eVal;
                    bool hasStart = long.TryParse(parts[0], out sVal);
                    bool hasEnd = long.TryParse(parts[1], out eVal);
                    if (hasStart)
                    {
                        start = Math.Max(0, Math.Min(sVal, total - 1));
                        end = hasEnd ? Math.Min(eVal, total - 1) : total - 1;
                        isRange = true;
                    }
                    else if (hasEnd && eVal > 0)
                    {
                        start = Math.Max(0, total - eVal);
                        end = total - 1;
                        isRange = true;
                    }
                }
            }

            long length = Math.Max(0, end - start + 1);
            var sb = new StringBuilder();
            if (isRange)
            {
                sb.Append("HTTP/1.1 206 Partial Content\r\n");
                sb.Append("Content-Range: bytes ").Append(start).Append('-').Append(end).Append('/').Append(total).Append("\r\n");
            }
            else
            {
                sb.Append("HTTP/1.1 200 OK\r\n");
            }
            sb.Append("Content-Type: ").Append(mime).Append("\r\n");
            sb.Append("Content-Length: ").Append(length).Append("\r\n");
            sb.Append("Accept-Ranges: bytes\r\n");
            // Vite fingerprints assets under /assets/. The entry document and public files
            // keep their URLs when a different bundle is activated.
            bool cacheable = !isLocalOverride && lookup.StartsWith("/assets/", StringComparison.Ordinal);
            sb.Append("Cache-Control: ").Append(cacheable ? "public, max-age=86400" : "no-store").Append("\r\n");
            sb.Append("Connection: close\r\n\r\n");

            byte[] headBytes = Encoding.ASCII.GetBytes(sb.ToString());
            await netStream.WriteAsync(headBytes, 0, headBytes.Length).ConfigureAwait(false);
            if (req.Method != "HEAD" && length > 0)
            {
                await netStream.WriteAsync(data, (int)start, (int)length).ConfigureAwait(false);
            }
            await netStream.FlushAsync().ConfigureAwait(false);
        }

        private async Task ProxyRequestAsync(ParsedRequest req, NetworkStream clientStream, CancellationToken token)
        {
            DesktopConfig cfg = _configStore.GetSnapshot();
            // A queued request still belongs to the old backend even if the
            // user has since selected another server on the same loopback port.
            string requestedRoute;
            if (req.Headers.TryGetValue("X-Dreamina-Route", out requestedRoute) && requestedRoute != cfg.RouteId)
            {
                await WriteSimpleResponseAsync(clientStream, 409, "Conflict", "application/json; charset=utf-8",
                    Encoding.UTF8.GetBytes("{\"detail\":\"服务器已切换，请重新确认操作\"}")).ConfigureAwait(false);
                // Closing a Windows socket with unread POST bytes can reset it
                // before Chromium sees the 409. Never forward this body.
                long remaining = req.ContentLength - req.PrefetchedBody.Length;
                if (remaining > 0 && remaining <= 1024 * 1024)
                {
                    await Task.WhenAny(DiscardBodyAsync(clientStream, remaining), Task.Delay(500)).ConfigureAwait(false);
                }
                return;
            }
            string baseServer = (cfg.ServerUrl ?? "https://dreamer3.com").TrimEnd('/');
            string apiPrefix = cfg.ApiPrefix ?? "/api";

            string upstreamPath = req.Path;
            if (upstreamPath.StartsWith("/downloads/", StringComparison.OrdinalIgnoreCase))
            {
                // Static downloads live at the site root, never under /api.
            }
            else if (upstreamPath.Equals("/api", StringComparison.OrdinalIgnoreCase))
            {
                upstreamPath = string.IsNullOrEmpty(apiPrefix) ? "/" : apiPrefix;
            }
            else if (upstreamPath.StartsWith("/api/", StringComparison.OrdinalIgnoreCase))
            {
                upstreamPath = apiPrefix + upstreamPath.Substring(4);
            }
            else if (!string.IsNullOrEmpty(apiPrefix) && !upstreamPath.StartsWith(apiPrefix + "/", StringComparison.OrdinalIgnoreCase))
            {
                upstreamPath = apiPrefix + upstreamPath;
            }

            string targetUrl = baseServer + upstreamPath + req.Query;

            using (var upstreamReq = new HttpRequestMessage(new HttpMethod(req.Method), targetUrl))
            {
                if (req.ContentLength > 0 || req.IsChunked)
                {
                    Stream bodyStream = req.IsChunked
                        ? (Stream)new ChunkedRequestStream(req.PrefetchedBody, clientStream)
                        : (Stream)new FixedLengthRequestStream(req.PrefetchedBody, clientStream, req.ContentLength);
                    var content = new StreamContent(bodyStream, 65536);
                    string ct;
                    if (req.Headers.TryGetValue("Content-Type", out ct))
                    {
                        content.Headers.TryAddWithoutValidation("Content-Type", ct);
                    }
                    if (!req.IsChunked && req.ContentLength > 0)
                    {
                        content.Headers.ContentLength = req.ContentLength;
                    }
                    upstreamReq.Content = content;
                }

                foreach (var kv in req.Headers)
                {
                    if (HopByHopRequestHeaders.Contains(kv.Key)) continue;
                    if (kv.Key.Equals("Content-Type", StringComparison.OrdinalIgnoreCase) ||
                        kv.Key.Equals("Content-Length", StringComparison.OrdinalIgnoreCase))
                    {
                        continue;
                    }
                    upstreamReq.Headers.TryAddWithoutValidation(kv.Key, kv.Value);
                }

                HttpResponseMessage upstreamResp = null;
                string connectError = null;
                try
                {
                    upstreamResp = await _proxyClient.SendAsync(upstreamReq, HttpCompletionOption.ResponseHeadersRead, token).ConfigureAwait(false);
                }
                catch (Exception ex)
                {
                    connectError = ex.Message;
                }
                if (connectError != null || upstreamResp == null)
                {
                    string errJson = "{\"detail\":\"无法连接至后端服务：" + EscapeJson(connectError ?? "未知错误") + "\"}";
                    await WriteSimpleResponseAsync(clientStream, 502, "Bad Gateway", "application/json; charset=utf-8", Encoding.UTF8.GetBytes(errJson)).ConfigureAwait(false);
                    return;
                }

                using (upstreamResp)
                {
                    int statusCode = (int)upstreamResp.StatusCode;
                    string reason = string.IsNullOrEmpty(upstreamResp.ReasonPhrase) ? "OK" : upstreamResp.ReasonPhrase;

                    bool isSse = false;
                    if (upstreamResp.Content != null && upstreamResp.Content.Headers.ContentType != null)
                    {
                        string mt = upstreamResp.Content.Headers.ContentType.MediaType ?? "";
                        isSse = mt.IndexOf("text/event-stream", StringComparison.OrdinalIgnoreCase) >= 0;
                    }

                    long? respLength = upstreamResp.Content != null ? upstreamResp.Content.Headers.ContentLength : null;
                    bool useChunked = isSse || !respLength.HasValue;

                    var sb = new StringBuilder();
                    sb.Append("HTTP/1.1 ").Append(statusCode).Append(' ').Append(reason).Append("\r\n");

                    foreach (var header in upstreamResp.Headers)
                    {
                        if (HopByHopResponseHeaders.Contains(header.Key)) continue;
                        foreach (string v in header.Value)
                        {
                            sb.Append(header.Key).Append(": ").Append(v).Append("\r\n");
                        }
                    }
                    if (upstreamResp.Content != null)
                    {
                        foreach (var header in upstreamResp.Content.Headers)
                        {
                            if (HopByHopResponseHeaders.Contains(header.Key)) continue;
                            foreach (string v in header.Value)
                            {
                                sb.Append(header.Key).Append(": ").Append(v).Append("\r\n");
                            }
                        }
                    }

                    if (useChunked)
                    {
                        sb.Append("Transfer-Encoding: chunked\r\n");
                    }
                    else
                    {
                        sb.Append("Content-Length: ").Append(respLength.Value).Append("\r\n");
                    }
                    sb.Append("Connection: close\r\n\r\n");

                    byte[] headBytes = Encoding.ASCII.GetBytes(sb.ToString());
                    await clientStream.WriteAsync(headBytes, 0, headBytes.Length, token).ConfigureAwait(false);
                    await clientStream.FlushAsync(token).ConfigureAwait(false);

                    if (req.Method == "HEAD" || statusCode == 204 || statusCode == 304 || upstreamResp.Content == null)
                    {
                        return;
                    }

                    using (Stream respStream = await upstreamResp.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    {
                        byte[] buffer = new byte[isSse ? 4096 : 65536];
                        while (true)
                        {
                            int n = await respStream.ReadAsync(buffer, 0, buffer.Length, token).ConfigureAwait(false);
                            if (n <= 0) break;
                            if (useChunked)
                            {
                                byte[] sizeLine = Encoding.ASCII.GetBytes(n.ToString("X", CultureInfo.InvariantCulture) + "\r\n");
                                await clientStream.WriteAsync(sizeLine, 0, sizeLine.Length, token).ConfigureAwait(false);
                                await clientStream.WriteAsync(buffer, 0, n, token).ConfigureAwait(false);
                                byte[] crlf = new byte[] { 13, 10 };
                                await clientStream.WriteAsync(crlf, 0, 2, token).ConfigureAwait(false);
                                await clientStream.FlushAsync(token).ConfigureAwait(false);
                            }
                            else
                            {
                                await clientStream.WriteAsync(buffer, 0, n, token).ConfigureAwait(false);
                            }
                        }
                        if (useChunked)
                        {
                            byte[] endChunk = Encoding.ASCII.GetBytes("0\r\n\r\n");
                            await clientStream.WriteAsync(endChunk, 0, endChunk.Length, token).ConfigureAwait(false);
                        }
                        await clientStream.FlushAsync(token).ConfigureAwait(false);
                    }
                }
            }
        }

        private static async Task WriteSimpleResponseAsync(NetworkStream stream, int code, string reason, string contentType, byte[] body)
        {
            string head = "HTTP/1.1 " + code + " " + reason + "\r\n"
                + "Content-Type: " + contentType + "\r\n"
                + "Content-Length: " + body.Length + "\r\n"
                + "Connection: close\r\n\r\n";
            byte[] headBytes = Encoding.ASCII.GetBytes(head);
            await stream.WriteAsync(headBytes, 0, headBytes.Length).ConfigureAwait(false);
            if (body.Length > 0)
            {
                await stream.WriteAsync(body, 0, body.Length).ConfigureAwait(false);
            }
            await stream.FlushAsync().ConfigureAwait(false);
        }

        private static string EscapeJson(string s)
        {
            if (string.IsNullOrEmpty(s)) return "";
            return s.Replace("\\", "\\\\").Replace("\"", "\\\"").Replace("\r", "").Replace("\n", " ");
        }

        private static string GetMimeType(string path)
        {
            string ext = Path.GetExtension(path).ToLowerInvariant();
            switch (ext)
            {
                case ".html": return "text/html; charset=utf-8";
                case ".js":
                case ".mjs": return "application/javascript; charset=utf-8";
                case ".css": return "text/css; charset=utf-8";
                case ".json":
                case ".webmanifest": return "application/json; charset=utf-8";
                case ".svg": return "image/svg+xml";
                case ".png": return "image/png";
                case ".jpg":
                case ".jpeg": return "image/jpeg";
                case ".webp": return "image/webp";
                case ".gif": return "image/gif";
                case ".ico": return "image/x-icon";
                case ".woff2": return "font/woff2";
                case ".woff": return "font/woff";
                case ".mp4": return "video/mp4";
                case ".webm": return "video/webm";
                case ".mp3": return "audio/mpeg";
                case ".wav": return "audio/wav";
                default: return "application/octet-stream";
            }
        }

        private static async Task DiscardBodyAsync(NetworkStream input, long remaining)
        {
            byte[] buffer = new byte[8192];
            try
            {
                while (remaining > 0)
                {
                    int read = await input.ReadAsync(buffer, 0, (int)Math.Min(buffer.Length, remaining)).ConfigureAwait(false);
                    if (read <= 0) return;
                    remaining -= read;
                }
            }
            catch (IOException) { }
            catch (ObjectDisposedException) { }
        }

        public void Dispose()
        {
            try
            {
                if (_cts != null) _cts.Cancel();
            }
            catch { }
            try
            {
                if (_listener != null) _listener.Stop();
            }
            catch { }
            try
            {
                _proxyClient.Dispose();
            }
            catch { }
        }

        private sealed class FixedLengthRequestStream : Stream
        {
            private readonly byte[] _prefix;
            private int _prefixOffset;
            private readonly Stream _inner;
            private long _remaining;

            public FixedLengthRequestStream(byte[] prefix, Stream inner, long totalLength)
            {
                _prefix = prefix ?? new byte[0];
                _inner = inner;
                _remaining = totalLength;
            }

            public override bool CanRead { get { return true; } }
            public override bool CanSeek { get { return false; } }
            public override bool CanWrite { get { return false; } }
            public override long Length { get { return _remaining; } }
            public override long Position { get { return 0; } set { throw new NotSupportedException(); } }

            public override int Read(byte[] buffer, int offset, int count)
            {
                if (_remaining <= 0) return 0;
                int toRead = (int)Math.Min(count, _remaining);
                if (_prefixOffset < _prefix.Length)
                {
                    int avail = Math.Min(toRead, _prefix.Length - _prefixOffset);
                    Buffer.BlockCopy(_prefix, _prefixOffset, buffer, offset, avail);
                    _prefixOffset += avail;
                    _remaining -= avail;
                    return avail;
                }
                int n = _inner.Read(buffer, offset, toRead);
                if (n > 0) _remaining -= n;
                return n;
            }

            public override async Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken)
            {
                if (_remaining <= 0) return 0;
                int toRead = (int)Math.Min(count, _remaining);
                if (_prefixOffset < _prefix.Length)
                {
                    int avail = Math.Min(toRead, _prefix.Length - _prefixOffset);
                    Buffer.BlockCopy(_prefix, _prefixOffset, buffer, offset, avail);
                    _prefixOffset += avail;
                    _remaining -= avail;
                    return avail;
                }
                int n = await _inner.ReadAsync(buffer, offset, toRead, cancellationToken).ConfigureAwait(false);
                if (n > 0) _remaining -= n;
                return n;
            }

            public override void Flush() { }
            public override long Seek(long offset, SeekOrigin origin) { throw new NotSupportedException(); }
            public override void SetLength(long value) { throw new NotSupportedException(); }
            public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        }

        private sealed class ChunkedRequestStream : Stream
        {
            private readonly byte[] _prefix;
            private int _prefixOffset;
            private readonly Stream _inner;
            private int _chunkRemaining;
            private bool _eof;

            public ChunkedRequestStream(byte[] prefix, Stream inner)
            {
                _prefix = prefix ?? new byte[0];
                _inner = inner;
            }

            public override bool CanRead { get { return true; } }
            public override bool CanSeek { get { return false; } }
            public override bool CanWrite { get { return false; } }
            public override long Length { get { throw new NotSupportedException(); } }
            public override long Position { get { return 0; } set { throw new NotSupportedException(); } }

            private int ReadByteInternal()
            {
                if (_prefixOffset < _prefix.Length) return _prefix[_prefixOffset++];
                return _inner.ReadByte();
            }

            private string ReadLineInternal()
            {
                var sb = new StringBuilder();
                while (true)
                {
                    int b = ReadByteInternal();
                    if (b < 0) return null;
                    if (b == '\r')
                    {
                        ReadByteInternal(); // consume \n
                        return sb.ToString();
                    }
                    if (b == '\n') return sb.ToString();
                    sb.Append((char)b);
                }
            }

            public override int Read(byte[] buffer, int offset, int count)
            {
                if (_eof) return 0;
                if (_chunkRemaining == 0)
                {
                    string line = ReadLineInternal();
                    if (line == null) { _eof = true; return 0; }
                    int semi = line.IndexOf(';');
                    if (semi >= 0) line = line.Substring(0, semi);
                    int size;
                    if (!int.TryParse(line.Trim(), NumberStyles.HexNumber, CultureInfo.InvariantCulture, out size) || size <= 0)
                    {
                        _eof = true;
                        return 0;
                    }
                    _chunkRemaining = size;
                }

                int toRead = Math.Min(count, _chunkRemaining);
                int n;
                if (_prefixOffset < _prefix.Length)
                {
                    n = Math.Min(toRead, _prefix.Length - _prefixOffset);
                    Buffer.BlockCopy(_prefix, _prefixOffset, buffer, offset, n);
                    _prefixOffset += n;
                }
                else
                {
                    n = _inner.Read(buffer, offset, toRead);
                }
                if (n <= 0) { _eof = true; return 0; }
                _chunkRemaining -= n;
                if (_chunkRemaining == 0)
                {
                    ReadLineInternal(); // trailing CRLF after chunk
                }
                return n;
            }

            public override void Flush() { }
            public override long Seek(long offset, SeekOrigin origin) { throw new NotSupportedException(); }
            public override void SetLength(long value) { throw new NotSupportedException(); }
            public override void Write(byte[] buffer, int offset, int count) { throw new NotSupportedException(); }
        }
    }
}
