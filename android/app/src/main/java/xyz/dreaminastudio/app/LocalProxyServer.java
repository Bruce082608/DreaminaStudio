package xyz.dreaminastudio.app;

import android.content.Context;
import android.content.res.AssetFileDescriptor;
import android.content.res.AssetManager;
import android.util.Log;
import java.io.BufferedInputStream;
import java.io.ByteArrayOutputStream;
import java.io.EOFException;
import java.io.File;
import java.io.FileInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.URLDecoder;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import okhttp3.ConnectionPool;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.ResponseBody;
import okio.BufferedSink;

/**
 * Embedded loopback HTTP/1.1 server bound strictly to 127.0.0.1.
 *
 * Serves the bundled Vite web application directly from APK assets/public for
 * instant cold start, and transparently reverse-proxies /api/* (including SSE
 * event streams, AI Director chunked streaming, 200MB multipart uploads, and
 * HTTP Range video playback) to the configured Dreamina Studio backend.
 *
 * Because the WebView loads from a stable loopback origin (http://127.0.0.1:41937),
 * localStorage/IndexedDB persist across app restarts and zero CORS issues occur.
 */
public final class LocalProxyServer {

    private static final String TAG = "DreaminaProxy";
    private static final int PREFERRED_PORT = 41937;
    private static final int MAX_HEADER_BYTES = 64 * 1024;
    private static final String ASSETS_PREFIX = "public";

    private static final Set<String> HOP_BY_HOP_REQUEST_HEADERS = Set.of(
        "host",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "origin",
        "referer",
        "accept-encoding",
        "expect"
    );

    private static final Set<String> HOP_BY_HOP_RESPONSE_HEADERS = Set.of(
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-encoding",
        "content-length",
        "alt-svc"
    );

    private static volatile LocalProxyServer instance;

    private final Context appContext;
    private final AssetManager assets;
    private final ServerConfigStore configStore;
    private final OtaBundleManager otaManager;
    private final OkHttpClient apiClient;
    private final OkHttpClient streamClient;
    private final OkHttpClient mediaClient;
    private final ExecutorService executor = Executors.newCachedThreadPool();

    private ServerSocket serverSocket;
    private volatile boolean running = false;
    private volatile int boundPort = PREFERRED_PORT;

    private LocalProxyServer(Context context) {
        this.appContext = context.getApplicationContext();
        this.assets = this.appContext.getAssets();
        this.configStore = ServerConfigStore.getInstance(this.appContext);
        this.otaManager = OtaBundleManager.getInstance(this.appContext);
        this.otaManager.prepareOnStartup();

        ConnectionPool pool = new ConnectionPool(12, 5, TimeUnit.MINUTES);
        this.apiClient = new OkHttpClient.Builder()
            .connectionPool(pool)
            .connectTimeout(20, TimeUnit.SECONDS)
            .writeTimeout(180, TimeUnit.SECONDS)
            .readTimeout(180, TimeUnit.SECONDS)
            .followRedirects(true)
            .retryOnConnectionFailure(true)
            .build();

        this.streamClient = this.apiClient.newBuilder()
            .readTimeout(0, TimeUnit.MILLISECONDS)
            .retryOnConnectionFailure(false)
            .build();

        // Media reads are idempotent: a pooled connection the server closed while idle
        // is retried instead of showing a broken image or video.
        this.mediaClient = this.streamClient.newBuilder()
            .retryOnConnectionFailure(true)
            .build();
    }

    public static LocalProxyServer getInstance(Context context) {
        if (instance == null) {
            synchronized (LocalProxyServer.class) {
                if (instance == null) {
                    instance = new LocalProxyServer(context);
                }
            }
        }
        return instance;
    }

    public synchronized String ensureStarted() {
        if (running && serverSocket != null && !serverSocket.isClosed()) {
            return getBaseUrl();
        }
        try {
            serverSocket = bindLoopbackSocket();
            boundPort = serverSocket.getLocalPort();
            running = true;
            Thread acceptThread = new Thread(this::acceptLoop, "DreaminaLocalProxyAccept");
            acceptThread.setDaemon(true);
            acceptThread.start();
            Log.i(TAG, "LocalProxyServer started on " + getBaseUrl());
        } catch (IOException ex) {
            Log.e(TAG, "Failed to start LocalProxyServer", ex);
            throw new IllegalStateException("Unable to start local proxy server", ex);
        }
        return getBaseUrl();
    }

    private ServerSocket bindLoopbackSocket() throws IOException {
        // Must be IPv4: getLoopbackAddress() can be ::1 on Android, but the WebView loads 127.0.0.1.
        InetAddress loopback = InetAddress.getByAddress("127.0.0.1", new byte[] { 127, 0, 0, 1 });
        try {
            ServerSocket preferred = new ServerSocket();
            preferred.setReuseAddress(true);
            preferred.bind(new InetSocketAddress(loopback, PREFERRED_PORT), 64);
            return preferred;
        } catch (IOException ex) {
            Log.w(TAG, "Preferred port " + PREFERRED_PORT + " unavailable, falling back to ephemeral port", ex);
            ServerSocket fallback = new ServerSocket();
            fallback.setReuseAddress(true);
            fallback.bind(new InetSocketAddress(loopback, 0), 64);
            return fallback;
        }
    }

    public String getBaseUrl() {
        return "http://127.0.0.1:" + boundPort;
    }

    public OkHttpClient getDownloadClient() {
        return streamClient;
    }

    public String resolveUpstreamUrl(String pathOrUrl) {
        if (pathOrUrl == null || pathOrUrl.trim().isEmpty()) {
            return "";
        }
        String trimmed = pathOrUrl.trim();
        if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
            String localBase = getBaseUrl();
            if (trimmed.startsWith(localBase)) {
                trimmed = trimmed.substring(localBase.length());
            } else {
                return trimmed;
            }
        }
        String rawPath = trimmed;
        String rawQuery = null;
        int qIdx = trimmed.indexOf('?');
        if (qIdx >= 0) {
            rawPath = trimmed.substring(0, qIdx);
            rawQuery = trimmed.substring(qIdx + 1);
        }
        ServerConfigStore.Config cfg = configStore.getConfig();
        String upstreamPath;
        if (rawPath.equals("/api")) {
            upstreamPath = cfg.apiPrefix.isEmpty() ? "/" : cfg.apiPrefix;
        } else if (rawPath.startsWith("/api/")) {
            upstreamPath = cfg.apiPrefix + rawPath.substring(4);
        } else {
            upstreamPath = cfg.apiPrefix + (rawPath.startsWith("/") ? rawPath : "/" + rawPath);
        }
        return cfg.serverUrl + upstreamPath + (rawQuery != null ? "?" + rawQuery : "");
    }

    private void acceptLoop() {
        while (running) {
            try {
                Socket client = serverSocket.accept();
                executor.execute(() -> handleClient(client));
            } catch (IOException ex) {
                if (running) {
                    Log.w(TAG, "Accept error", ex);
                }
            }
        }
    }

    private void handleClient(Socket socket) {
        try (socket) {
            socket.setTcpNoDelay(true);
            socket.setSoTimeout(30_000);
            BufferedInputStream in = new BufferedInputStream(socket.getInputStream(), 16 * 1024);
            OutputStream out = socket.getOutputStream();

            String requestLine = readLine(in);
            if (requestLine == null || requestLine.isEmpty()) {
                return;
            }

            String[] parts = requestLine.split(" ");
            if (parts.length < 2) {
                writeSimpleResponse(out, 400, "Bad Request", "text/plain; charset=utf-8", "Malformed HTTP request");
                return;
            }

            String method = parts[0].toUpperCase(Locale.US);
            String target = parts[1];

            Map<String, List<String>> headers = readHeaders(in);

            String expect = getFirstHeader(headers, "expect");
            if (expect != null && expect.toLowerCase(Locale.US).contains("100-continue")) {
                out.write("HTTP/1.1 100 Continue\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                out.flush();
            }

            String rawPath = target;
            String rawQuery = null;
            int queryIdx = target.indexOf('?');
            if (queryIdx >= 0) {
                rawPath = target.substring(0, queryIdx);
                rawQuery = target.substring(queryIdx + 1);
            }

            if (isProxyPath(rawPath)) {
                // Streams (SSE / uploads) can legitimately stay idle longer than 30s.
                socket.setSoTimeout(0);
                handleProxyRequest(method, rawPath, rawQuery, headers, in, out);
            } else {
                handleStaticRequest(method, rawPath, headers, out);
            }
        } catch (IOException ignored) {
            // Client closed connection (normal on WebView navigation or SSE abort).
        } catch (Throwable ex) {
            Log.e(TAG, "Unexpected error handling local HTTP request", ex);
        }
    }

    private static boolean isProxyPath(String rawPath) {
        return rawPath.equals("/api") ||
            rawPath.startsWith("/api/") ||
            rawPath.startsWith("/outputs/") ||
            rawPath.startsWith("/thumbs/") ||
            rawPath.startsWith("/provider-media/");
    }

    private void handleProxyRequest(
        String method,
        String rawPath,
        String rawQuery,
        Map<String, List<String>> requestHeaders,
        BufferedInputStream clientIn,
        OutputStream clientOut
    ) throws IOException {
        if ("OPTIONS".equals(method)) {
            StringBuilder resp = new StringBuilder();
            resp.append("HTTP/1.1 204 No Content\r\n");
            resp.append("Access-Control-Allow-Origin: *\r\n");
            resp.append("Access-Control-Allow-Methods: GET, HEAD, POST, PUT, PATCH, DELETE, OPTIONS\r\n");
            resp.append("Access-Control-Allow-Headers: Authorization, Content-Type, Idempotency-Key\r\n");
            resp.append("Connection: close\r\n\r\n");
            clientOut.write(resp.toString().getBytes(StandardCharsets.US_ASCII));
            clientOut.flush();
            return;
        }

        ServerConfigStore.Config cfg = configStore.getConfig();
        String upstreamUrl = resolveUpstreamUrl(rawPath + (rawQuery != null ? "?" + rawQuery : ""));

        boolean isStreamRoute =
            rawPath.endsWith("/events") ||
            rawPath.endsWith("/stream") ||
            rawPath.contains("/studio-agent/chat") ||
            rawPath.contains("/outputs/") ||
            rawPath.contains("/thumbs/");

        String acceptHeader = getFirstHeader(requestHeaders, "accept");
        if (acceptHeader != null && acceptHeader.toLowerCase(Locale.US).contains("text/event-stream")) {
            isStreamRoute = true;
        }

        Request.Builder reqBuilder = new Request.Builder().url(upstreamUrl);
        for (Map.Entry<String, List<String>> entry : requestHeaders.entrySet()) {
            String keyLower = entry.getKey().toLowerCase(Locale.US);
            if (HOP_BY_HOP_REQUEST_HEADERS.contains(keyLower)) {
                continue;
            }
            for (String value : entry.getValue()) {
                reqBuilder.addHeader(entry.getKey(), value);
            }
        }
        reqBuilder.header("Origin", cfg.serverUrl);
        reqBuilder.header("Referer", cfg.serverUrl + "/");
        if (isStreamRoute) {
            reqBuilder.header("Accept-Encoding", "identity");
        }

        RequestBody body = buildStreamingRequestBody(method, requestHeaders, clientIn);
        reqBuilder.method(method, body);

        boolean isRead = "GET".equals(method) || "HEAD".equals(method);
        OkHttpClient client = !isStreamRoute ? apiClient : isRead ? mediaClient : streamClient;
        boolean headWritten = false;
        try (Response upstream = client.newCall(reqBuilder.build()).execute()) {
            int statusCode = upstream.code();
            String statusMessage = upstream.message().isEmpty() ? defaultReasonPhrase(statusCode) : upstream.message();
            ResponseBody responseBody = upstream.body();

            String contentType = upstream.header("Content-Type", "");
            boolean isEventStream =
                contentType.toLowerCase(Locale.US).contains("text/event-stream") ||
                rawPath.endsWith("/events") ||
                rawPath.endsWith("/stream") ||
                rawPath.contains("/studio-agent/chat");

            boolean noBody = "HEAD".equals(method) || statusCode == 204 || statusCode == 304 || (statusCode >= 100 && statusCode < 200);
            long contentLength = responseBody != null ? responseBody.contentLength() : 0;
            boolean useChunked = !noBody && (isEventStream || contentLength < 0);

            StringBuilder head = new StringBuilder();
            head.append("HTTP/1.1 ").append(statusCode).append(' ').append(statusMessage).append("\r\n");

            for (int i = 0; i < upstream.headers().size(); i++) {
                String name = upstream.headers().name(i);
                String lower = name.toLowerCase(Locale.US);
                if (HOP_BY_HOP_RESPONSE_HEADERS.contains(lower)) {
                    continue;
                }
                head.append(name).append(": ").append(upstream.headers().value(i)).append("\r\n");
            }

            if (useChunked) {
                head.append("Transfer-Encoding: chunked\r\n");
                if (isEventStream) {
                    head.append("Cache-Control: no-cache, no-transform\r\n");
                }
            } else if (!noBody && contentLength >= 0) {
                head.append("Content-Length: ").append(contentLength).append("\r\n");
            }
            head.append("Connection: close\r\n\r\n");

            headWritten = true;
            clientOut.write(head.toString().getBytes(StandardCharsets.ISO_8859_1));
            clientOut.flush();

            if (noBody || responseBody == null) {
                return;
            }

            InputStream upstreamIn = responseBody.byteStream();
            byte[] buffer = new byte[isEventStream ? 4096 : 16 * 1024];
            int read;
            if (useChunked) {
                while ((read = upstreamIn.read(buffer)) != -1) {
                    if (read == 0) continue;
                    String chunkHeader = Integer.toHexString(read) + "\r\n";
                    clientOut.write(chunkHeader.getBytes(StandardCharsets.US_ASCII));
                    clientOut.write(buffer, 0, read);
                    clientOut.write("\r\n".getBytes(StandardCharsets.US_ASCII));
                    clientOut.flush();
                }
                clientOut.write("0\r\n\r\n".getBytes(StandardCharsets.US_ASCII));
                clientOut.flush();
            } else {
                while ((read = upstreamIn.read(buffer)) != -1) {
                    clientOut.write(buffer, 0, read);
                }
                clientOut.flush();
            }
        } catch (IOException ex) {
            if (headWritten) {
                // The WebView cancelled the request (scrolling, leaving the page) or the stream
                // broke midway; an error body here would land inside the media.
                throw ex;
            }
            Log.w(TAG, "Upstream request failed for " + rawPath + ": " + ex.getMessage());
            String safeMsg = escapeJson("无法连接到服务器（" + cfg.serverUrl + "），请检查网络或切换后端地址。");
            writeSimpleResponse(
                clientOut,
                502,
                "Bad Gateway",
                "application/json; charset=utf-8",
                "{\"detail\":\"" + safeMsg + "\"}"
            );
        }
    }

    private RequestBody buildStreamingRequestBody(
        String method,
        Map<String, List<String>> headers,
        BufferedInputStream in
    ) {
        boolean allowsBody = "POST".equals(method) || "PUT".equals(method) || "PATCH".equals(method) || "DELETE".equals(method);
        if (!allowsBody) {
            return null;
        }
        String contentTypeStr = getFirstHeader(headers, "content-type");
        MediaType mediaType = contentTypeStr != null ? MediaType.parse(contentTypeStr) : null;

        String te = getFirstHeader(headers, "transfer-encoding");
        boolean isChunked = te != null && te.toLowerCase(Locale.US).contains("chunked");

        String clHeader = getFirstHeader(headers, "content-length");
        long contentLength = -1;
        if (clHeader != null) {
            try {
                contentLength = Long.parseLong(clHeader.trim());
            } catch (NumberFormatException ignored) {
                contentLength = -1;
            }
        }

        if (isChunked) {
            return new RequestBody() {
                @Override
                public MediaType contentType() {
                    return mediaType;
                }

                @Override
                public void writeTo(BufferedSink sink) throws IOException {
                    byte[] buf = new byte[16 * 1024];
                    while (true) {
                        String sizeLine = readLine(in);
                        if (sizeLine == null) {
                            throw new EOFException("Unexpected EOF in chunked request");
                        }
                        int semi = sizeLine.indexOf(';');
                        String hex = (semi >= 0 ? sizeLine.substring(0, semi) : sizeLine).trim();
                        if (hex.isEmpty()) continue;
                        int chunkSize = Integer.parseInt(hex, 16);
                        if (chunkSize == 0) {
                            // Consume trailer lines until blank line
                            while (true) {
                                String trailer = readLine(in);
                                if (trailer == null || trailer.isEmpty()) break;
                            }
                            break;
                        }
                        int remaining = chunkSize;
                        while (remaining > 0) {
                            int r = in.read(buf, 0, Math.min(buf.length, remaining));
                            if (r == -1) throw new EOFException("Unexpected EOF inside chunk");
                            sink.write(buf, 0, r);
                            remaining -= r;
                        }
                        // Consume trailing CRLF after chunk payload
                        readLine(in);
                    }
                    sink.flush();
                }
            };
        }

        if (contentLength > 0) {
            final long totalBytes = contentLength;
            return new RequestBody() {
                @Override
                public MediaType contentType() {
                    return mediaType;
                }

                @Override
                public long contentLength() {
                    return totalBytes;
                }

                @Override
                public void writeTo(BufferedSink sink) throws IOException {
                    byte[] buf = new byte[16 * 1024];
                    long remaining = totalBytes;
                    while (remaining > 0) {
                        int toRead = (int) Math.min(buf.length, remaining);
                        int r = in.read(buf, 0, toRead);
                        if (r == -1) throw new EOFException("Unexpected EOF reading request body");
                        sink.write(buf, 0, r);
                        remaining -= r;
                    }
                    sink.flush();
                }
            };
        }

        if ("DELETE".equals(method)) {
            return null;
        }
        return RequestBody.create(new byte[0], mediaType);
    }

    private void handleStaticRequest(
        String method,
        String rawPath,
        Map<String, List<String>> headers,
        OutputStream out
    ) throws IOException {
        if (!"GET".equals(method) && !"HEAD".equals(method)) {
            writeSimpleResponse(out, 405, "Method Not Allowed", "text/plain; charset=utf-8", "Method Not Allowed");
            return;
        }

        String decoded;
        try {
            decoded = URLDecoder.decode(rawPath, StandardCharsets.UTF_8.name());
        } catch (IllegalArgumentException ex) {
            decoded = rawPath;
        }

        String relPath = sanitizeRelativePath(decoded);
        if (relPath == null) {
            writeSimpleResponse(out, 403, "Forbidden", "text/plain; charset=utf-8", "Forbidden");
            return;
        }
        if (relPath.isEmpty()) {
            relPath = "index.html";
        }

        File otaFile = otaManager.resolveStaticFile(relPath);
        if (otaFile != null) {
            serveDiskFile(method, relPath, otaFile, headers, out);
            return;
        }

        String assetPath = ASSETS_PREFIX + "/" + relPath;
        if (!assetFileExists(assetPath)) {
            // SPA fallback for routes without a file extension
            String lastSegment = relPath.contains("/") ? relPath.substring(relPath.lastIndexOf('/') + 1) : relPath;
            if (!lastSegment.contains(".")) {
                File otaIndex = otaManager.resolveStaticFile("index.html");
                if (otaIndex != null) {
                    serveDiskFile(method, "index.html", otaIndex, headers, out);
                    return;
                }
                assetPath = ASSETS_PREFIX + "/index.html";
                relPath = "index.html";
            } else {
                writeSimpleResponse(out, 404, "Not Found", "text/plain; charset=utf-8", "Not Found");
                return;
            }
        }

        String mimeType = guessMimeType(relPath);
        long totalLength = getAssetLength(assetPath);
        String rangeHeader = getFirstHeader(headers, "range");

        if (rangeHeader != null && rangeHeader.startsWith("bytes=") && totalLength > 0) {
            long[] range = parseRangeHeader(rangeHeader, totalLength);
            if (range == null) {
                StringBuilder head = new StringBuilder();
                head.append("HTTP/1.1 416 Range Not Satisfiable\r\n");
                head.append("Content-Range: bytes */").append(totalLength).append("\r\n");
                head.append("Connection: close\r\n\r\n");
                out.write(head.toString().getBytes(StandardCharsets.US_ASCII));
                out.flush();
                return;
            }
            long start = range[0];
            long end = range[1];
            long partLen = end - start + 1;

            StringBuilder head = new StringBuilder();
            head.append("HTTP/1.1 206 Partial Content\r\n");
            head.append("Content-Type: ").append(mimeType).append("\r\n");
            head.append("Accept-Ranges: bytes\r\n");
            head.append("Content-Range: bytes ").append(start).append('-').append(end).append('/').append(totalLength).append("\r\n");
            head.append("Content-Length: ").append(partLen).append("\r\n");
            head.append("Cache-Control: no-cache\r\n");
            head.append("Connection: close\r\n\r\n");
            out.write(head.toString().getBytes(StandardCharsets.US_ASCII));
            if (!"HEAD".equals(method)) {
                try (InputStream assetIn = assets.open(assetPath, AssetManager.ACCESS_RANDOM)) {
                    skipFully(assetIn, start);
                    copyExact(assetIn, out, partLen);
                }
            }
            out.flush();
            return;
        }

        byte[] fallbackBytes = null;
        if (totalLength < 0) {
            try (InputStream assetIn = assets.open(assetPath)) {
                fallbackBytes = readAllBytes(assetIn);
                totalLength = fallbackBytes.length;
            }
        }

        StringBuilder head = new StringBuilder();
        head.append("HTTP/1.1 200 OK\r\n");
        head.append("Content-Type: ").append(mimeType).append("\r\n");
        head.append("Accept-Ranges: bytes\r\n");
        head.append("Content-Length: ").append(totalLength).append("\r\n");
        if (relPath.startsWith("assets/")) {
            head.append("Cache-Control: public, max-age=31536000, immutable\r\n");
        } else {
            head.append("Cache-Control: no-cache\r\n");
        }
        head.append("Connection: close\r\n\r\n");
        out.write(head.toString().getBytes(StandardCharsets.US_ASCII));

        if (!"HEAD".equals(method)) {
            if (fallbackBytes != null) {
                out.write(fallbackBytes);
            } else {
                try (InputStream assetIn = assets.open(assetPath)) {
                    byte[] buf = new byte[16 * 1024];
                    int r;
                    while ((r = assetIn.read(buf)) != -1) {
                        out.write(buf, 0, r);
                    }
                }
            }
        }
        out.flush();
    }

    private void serveDiskFile(
        String method,
        String relPath,
        File diskFile,
        Map<String, List<String>> headers,
        OutputStream out
    ) throws IOException {
        String mimeType = guessMimeType(relPath);
        long totalLength = diskFile.length();
        String rangeHeader = getFirstHeader(headers, "range");

        if (rangeHeader != null && rangeHeader.startsWith("bytes=") && totalLength > 0) {
            long[] range = parseRangeHeader(rangeHeader, totalLength);
            if (range == null) {
                StringBuilder head = new StringBuilder();
                head.append("HTTP/1.1 416 Range Not Satisfiable\r\n");
                head.append("Content-Range: bytes */").append(totalLength).append("\r\n");
                head.append("Connection: close\r\n\r\n");
                out.write(head.toString().getBytes(StandardCharsets.US_ASCII));
                out.flush();
                return;
            }
            long start = range[0];
            long end = range[1];
            long partLen = end - start + 1;

            StringBuilder head = new StringBuilder();
            head.append("HTTP/1.1 206 Partial Content\r\n");
            head.append("Content-Type: ").append(mimeType).append("\r\n");
            head.append("Accept-Ranges: bytes\r\n");
            head.append("Content-Range: bytes ").append(start).append('-').append(end).append('/').append(totalLength).append("\r\n");
            head.append("Content-Length: ").append(partLen).append("\r\n");
            head.append("Cache-Control: no-cache\r\n");
            head.append("Connection: close\r\n\r\n");
            out.write(head.toString().getBytes(StandardCharsets.US_ASCII));
            if (!"HEAD".equals(method)) {
                try (InputStream fileIn = new FileInputStream(diskFile)) {
                    skipFully(fileIn, start);
                    copyExact(fileIn, out, partLen);
                }
            }
            out.flush();
            return;
        }

        StringBuilder head = new StringBuilder();
        head.append("HTTP/1.1 200 OK\r\n");
        head.append("Content-Type: ").append(mimeType).append("\r\n");
        head.append("Accept-Ranges: bytes\r\n");
        head.append("Content-Length: ").append(totalLength).append("\r\n");
        if (relPath.startsWith("assets/")) {
            head.append("Cache-Control: public, max-age=31536000, immutable\r\n");
        } else {
            head.append("Cache-Control: no-cache\r\n");
        }
        head.append("Connection: close\r\n\r\n");
        out.write(head.toString().getBytes(StandardCharsets.US_ASCII));

        if (!"HEAD".equals(method)) {
            try (InputStream fileIn = new FileInputStream(diskFile)) {
                byte[] buf = new byte[16 * 1024];
                int r;
                while ((r = fileIn.read(buf)) != -1) {
                    out.write(buf, 0, r);
                }
            }
        }
        out.flush();
    }

    private boolean assetFileExists(String assetPath) {
        try (InputStream is = assets.open(assetPath)) {
            return true;
        } catch (IOException ex) {
            return false;
        }
    }

    private long getAssetLength(String assetPath) {
        try (AssetFileDescriptor fd = assets.openFd(assetPath)) {
            return fd.getLength();
        } catch (IOException ex) {
            return -1;
        }
    }

    private static String sanitizeRelativePath(String decodedPath) {
        String normalized = decodedPath.replace('\\', '/');
        while (normalized.startsWith("/")) {
            normalized = normalized.substring(1);
        }
        String[] segments = normalized.split("/");
        List<String> clean = new ArrayList<>();
        for (String segment : segments) {
            if (segment.isEmpty() || ".".equals(segment)) continue;
            if ("..".equals(segment)) return null;
            clean.add(segment);
        }
        return String.join("/", clean);
    }

    private static long[] parseRangeHeader(String header, long totalLength) {
        String spec = header.substring("bytes=".length()).trim();
        int comma = spec.indexOf(',');
        if (comma >= 0) spec = spec.substring(0, comma).trim();
        int dash = spec.indexOf('-');
        if (dash < 0) return null;
        String startStr = spec.substring(0, dash).trim();
        String endStr = spec.substring(dash + 1).trim();
        try {
            long start;
            long end;
            if (startStr.isEmpty()) {
                long suffixLen = Long.parseLong(endStr);
                if (suffixLen <= 0) return null;
                start = Math.max(0, totalLength - suffixLen);
                end = totalLength - 1;
            } else {
                start = Long.parseLong(startStr);
                end = endStr.isEmpty() ? totalLength - 1 : Math.min(totalLength - 1, Long.parseLong(endStr));
            }
            if (start < 0 || start >= totalLength || start > end) return null;
            return new long[] { start, end };
        } catch (NumberFormatException ex) {
            return null;
        }
    }

    private static void skipFully(InputStream in, long bytes) throws IOException {
        long remaining = bytes;
        byte[] skipBuf = new byte[8192];
        while (remaining > 0) {
            long skipped = in.skip(remaining);
            if (skipped > 0) {
                remaining -= skipped;
            } else {
                int r = in.read(skipBuf, 0, (int) Math.min(skipBuf.length, remaining));
                if (r == -1) break;
                remaining -= r;
            }
        }
    }

    private static void copyExact(InputStream in, OutputStream out, long length) throws IOException {
        byte[] buf = new byte[16 * 1024];
        long remaining = length;
        while (remaining > 0) {
            int r = in.read(buf, 0, (int) Math.min(buf.length, remaining));
            if (r == -1) break;
            out.write(buf, 0, r);
            remaining -= r;
        }
    }

    private static byte[] readAllBytes(InputStream in) throws IOException {
        ByteArrayOutputStream baos = new ByteArrayOutputStream();
        byte[] buf = new byte[16 * 1024];
        int r;
        while ((r = in.read(buf)) != -1) {
            baos.write(buf, 0, r);
        }
        return baos.toByteArray();
    }

    private static String readLine(InputStream in) throws IOException {
        ByteArrayOutputStream line = new ByteArrayOutputStream(128);
        int b;
        int count = 0;
        while ((b = in.read()) != -1) {
            if (++count > MAX_HEADER_BYTES) {
                throw new IOException("Header line exceeds maximum length");
            }
            if (b == '\n') {
                break;
            }
            if (b != '\r') {
                line.write(b);
            }
        }
        if (b == -1 && line.size() == 0) {
            return null;
        }
        return line.toString(StandardCharsets.ISO_8859_1.name());
    }

    private static Map<String, List<String>> readHeaders(InputStream in) throws IOException {
        Map<String, List<String>> headers = new LinkedHashMap<>();
        int totalBytes = 0;
        while (true) {
            String line = readLine(in);
            if (line == null || line.isEmpty()) {
                break;
            }
            totalBytes += line.length() + 2;
            if (totalBytes > MAX_HEADER_BYTES) {
                throw new IOException("Headers exceed maximum size");
            }
            int colon = line.indexOf(':');
            if (colon <= 0) continue;
            String name = line.substring(0, colon).trim();
            String value = line.substring(colon + 1).trim();
            headers.computeIfAbsent(name, k -> new ArrayList<>()).add(value);
        }
        return headers;
    }

    private static String getFirstHeader(Map<String, List<String>> headers, String targetLower) {
        for (Map.Entry<String, List<String>> entry : headers.entrySet()) {
            if (entry.getKey().equalsIgnoreCase(targetLower) && !entry.getValue().isEmpty()) {
                return entry.getValue().get(0);
            }
        }
        return null;
    }

    private static void writeSimpleResponse(
        OutputStream out,
        int code,
        String reason,
        String contentType,
        String bodyText
    ) throws IOException {
        byte[] bytes = bodyText.getBytes(StandardCharsets.UTF_8);
        String head =
            "HTTP/1.1 " + code + " " + reason + "\r\n" +
            "Content-Type: " + contentType + "\r\n" +
            "Content-Length: " + bytes.length + "\r\n" +
            "Connection: close\r\n\r\n";
        out.write(head.getBytes(StandardCharsets.US_ASCII));
        out.write(bytes);
        out.flush();
    }

    private static String guessMimeType(String path) {
        String lower = path.toLowerCase(Locale.US);
        if (lower.endsWith(".html") || lower.endsWith(".htm")) return "text/html; charset=utf-8";
        if (lower.endsWith(".js") || lower.endsWith(".mjs")) return "application/javascript; charset=utf-8";
        if (lower.endsWith(".css")) return "text/css; charset=utf-8";
        if (lower.endsWith(".json")) return "application/json; charset=utf-8";
        if (lower.endsWith(".webmanifest")) return "application/manifest+json; charset=utf-8";
        if (lower.endsWith(".svg")) return "image/svg+xml";
        if (lower.endsWith(".png")) return "image/png";
        if (lower.endsWith(".webp")) return "image/webp";
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
        if (lower.endsWith(".gif")) return "image/gif";
        if (lower.endsWith(".ico")) return "image/x-icon";
        if (lower.endsWith(".mp4") || lower.endsWith(".m4v")) return "video/mp4";
        if (lower.endsWith(".webm")) return "video/webm";
        if (lower.endsWith(".mp3")) return "audio/mpeg";
        if (lower.endsWith(".wav")) return "audio/wav";
        if (lower.endsWith(".woff2")) return "font/woff2";
        if (lower.endsWith(".woff")) return "font/woff";
        if (lower.endsWith(".ttf")) return "font/ttf";
        return "application/octet-stream";
    }

    private static String defaultReasonPhrase(int code) {
        return switch (code) {
            case 200 -> "OK";
            case 201 -> "Created";
            case 202 -> "Accepted";
            case 204 -> "No Content";
            case 206 -> "Partial Content";
            case 304 -> "Not Modified";
            case 400 -> "Bad Request";
            case 401 -> "Unauthorized";
            case 403 -> "Forbidden";
            case 404 -> "Not Found";
            case 409 -> "Conflict";
            case 413 -> "Payload Too Large";
            case 422 -> "Unprocessable Entity";
            case 429 -> "Too Many Requests";
            case 500 -> "Internal Server Error";
            case 502 -> "Bad Gateway";
            case 503 -> "Service Unavailable";
            default -> "OK";
        };
    }

    private static String escapeJson(String input) {
        if (input == null) return "";
        return input.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "");
    }
}
