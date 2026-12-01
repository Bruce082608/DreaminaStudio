package xyz.dreaminastudio.app;

import android.content.Context;
import android.content.SharedPreferences;
import java.io.IOException;
import java.net.URI;
import java.util.Locale;
import java.util.concurrent.TimeUnit;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Persists the upstream Dreamina Studio backend URL and API prefix mode,
 * and probes candidate servers to auto-detect direct FastAPI vs Nginx /api proxy.
 */
public final class ServerConfigStore {

    private static final String PREFS_NAME = "dreamina_native_server_config";
    private static final String KEY_SERVER_URL = "server_url";
    private static final String KEY_API_PREFIX = "api_prefix";

    public static final String DEFAULT_SERVER_URL = "https://dreaminastudio.xyz";
    public static final String DEFAULT_API_PREFIX = "/api";
    public static final String EMULATOR_SERVER_URL = "http://10.0.2.2:8000";

    private static volatile ServerConfigStore instance;
    private final SharedPreferences prefs;

    public static final class Config {
        public final String serverUrl;
        public final String apiPrefix;

        public Config(String serverUrl, String apiPrefix) {
            this.serverUrl = serverUrl;
            this.apiPrefix = apiPrefix;
        }
    }

    public static final class ProbeResult {
        public final boolean ok;
        public final String serverUrl;
        public final String apiPrefix;
        public final String healthUrl;
        public final int statusCode;
        public final long latencyMs;
        public final String message;

        public ProbeResult(
            boolean ok,
            String serverUrl,
            String apiPrefix,
            String healthUrl,
            int statusCode,
            long latencyMs,
            String message
        ) {
            this.ok = ok;
            this.serverUrl = serverUrl;
            this.apiPrefix = apiPrefix;
            this.healthUrl = healthUrl;
            this.statusCode = statusCode;
            this.latencyMs = latencyMs;
            this.message = message;
        }
    }

    private ServerConfigStore(Context context) {
        this.prefs = context.getApplicationContext().getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    public static ServerConfigStore getInstance(Context context) {
        if (instance == null) {
            synchronized (ServerConfigStore.class) {
                if (instance == null) {
                    instance = new ServerConfigStore(context);
                }
            }
        }
        return instance;
    }

    public synchronized Config getConfig() {
        String url = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL);
        String prefix = prefs.getString(KEY_API_PREFIX, DEFAULT_API_PREFIX);
        if (url == null || url.trim().isEmpty()) {
            url = DEFAULT_SERVER_URL;
            prefix = DEFAULT_API_PREFIX;
        }
        return new Config(normalizeBaseUrl(url), normalizeApiPrefix(prefix));
    }

    public synchronized Config saveConfig(String rawUrl, String rawApiPrefix) {
        NormalizedInput normalized = normalizeInput(rawUrl, rawApiPrefix);
        prefs.edit()
            .putString(KEY_SERVER_URL, normalized.serverUrl)
            .putString(KEY_API_PREFIX, normalized.apiPrefix)
            .apply();
        return new Config(normalized.serverUrl, normalized.apiPrefix);
    }

    public static JSONArray getPresetsJson() {
        JSONArray presets = new JSONArray();
        try {
            JSONObject prod = new JSONObject();
            prod.put("id", "production");
            prod.put("label", "线上服务器");
            prod.put("description", "连接官方线上服务 dreaminastudio.xyz");
            prod.put("serverUrl", DEFAULT_SERVER_URL);
            prod.put("apiPrefix", DEFAULT_API_PREFIX);
            presets.put(prod);

            JSONObject emu = new JSONObject();
            emu.put("id", "emulator");
            emu.put("label", "本地开发后端（模拟器）");
            emu.put("description", "Android 模拟器访问本机 uvicorn (10.0.2.2:8000)");
            emu.put("serverUrl", EMULATOR_SERVER_URL);
            emu.put("apiPrefix", "");
            presets.put(emu);
        } catch (JSONException ignored) {
            // Static JSON structure.
        }
        return presets;
    }

    private static final class NormalizedInput {
        final String serverUrl;
        final String apiPrefix;
        final boolean explicitPrefix;

        NormalizedInput(String serverUrl, String apiPrefix, boolean explicitPrefix) {
            this.serverUrl = serverUrl;
            this.apiPrefix = apiPrefix;
            this.explicitPrefix = explicitPrefix;
        }
    }

    private static NormalizedInput normalizeInput(String rawUrl, String rawApiPrefix) {
        String candidate = rawUrl == null ? "" : rawUrl.trim();
        if (candidate.isEmpty()) {
            throw new IllegalArgumentException("请输入服务器地址。");
        }
        if (!candidate.matches("^[a-zA-Z][a-zA-Z0-9+.-]*://.*")) {
            boolean looksLocal =
                candidate.startsWith("10.") ||
                candidate.startsWith("127.") ||
                candidate.startsWith("192.168.") ||
                candidate.startsWith("172.") ||
                candidate.startsWith("localhost");
            candidate = (looksLocal ? "http://" : "https://") + candidate;
        }
        URI uri;
        try {
            uri = URI.create(candidate);
        } catch (IllegalArgumentException ex) {
            throw new IllegalArgumentException("服务器地址格式不正确，请输入完整的 http:// 或 https:// 地址。");
        }
        String scheme = uri.getScheme() == null ? "" : uri.getScheme().toLowerCase(Locale.US);
        if (!"http".equals(scheme) && !"https".equals(scheme)) {
            throw new IllegalArgumentException("仅支持 http:// 或 https:// 协议。");
        }
        if (uri.getHost() == null || uri.getHost().trim().isEmpty()) {
            throw new IllegalArgumentException("服务器地址缺少有效域名或 IP。");
        }

        StringBuilder base = new StringBuilder();
        base.append(scheme).append("://").append(uri.getHost());
        if (uri.getPort() != -1) {
            base.append(":").append(uri.getPort());
        }
        String path = uri.getPath() == null ? "" : uri.getPath().replaceAll("/+$", "");

        boolean explicitPrefix = rawApiPrefix != null;
        String apiPrefix;
        if (path.endsWith("/api")) {
            String basePath = path.substring(0, path.length() - 4).replaceAll("/+$", "");
            base.append(basePath);
            apiPrefix = explicitPrefix ? normalizeApiPrefix(rawApiPrefix) : "/api";
            explicitPrefix = true;
        } else {
            base.append(path);
            if (explicitPrefix) {
                apiPrefix = normalizeApiPrefix(rawApiPrefix);
            } else {
                apiPrefix = inferDefaultApiPrefix(uri);
            }
        }
        return new NormalizedInput(base.toString(), apiPrefix, explicitPrefix);
    }

    private static String inferDefaultApiPrefix(URI uri) {
        String host = uri.getHost() == null ? "" : uri.getHost().toLowerCase(Locale.US);
        int port = uri.getPort();
        if (port == 8000 || "10.0.2.2".equals(host) || "127.0.0.1".equals(host) || "localhost".equals(host)) {
            return "";
        }
        return "/api";
    }

    private static String normalizeBaseUrl(String value) {
        return value.trim().replaceAll("/+$", "");
    }

    private static String normalizeApiPrefix(String value) {
        if (value == null) return "";
        String trimmed = value.trim().replaceAll("/+$", "");
        if (trimmed.isEmpty() || "/".equals(trimmed)) return "";
        return trimmed.startsWith("/") ? trimmed : "/" + trimmed;
    }

    public ProbeResult probeServer(String rawUrl) {
        NormalizedInput normalized = normalizeInput(rawUrl, null);
        OkHttpClient client = new OkHttpClient.Builder()
            .connectTimeout(8, TimeUnit.SECONDS)
            .readTimeout(8, TimeUnit.SECONDS)
            .writeTimeout(8, TimeUnit.SECONDS)
            .followRedirects(true)
            .build();

        String[] prefixesToTry = normalized.explicitPrefix
            ? new String[] { normalized.apiPrefix }
            : ("/api".equals(normalized.apiPrefix) ? new String[] { "/api", "" } : new String[] { "", "/api" });

        String lastError = "无法连接到服务器";
        int lastCode = 0;
        String lastUrl = normalized.serverUrl + prefixesToTry[0] + "/health";

        for (String prefix : prefixesToTry) {
            String healthUrl = normalized.serverUrl + prefix + "/health";
            lastUrl = healthUrl;
            long start = System.currentTimeMillis();
            Request request = new Request.Builder()
                .url(healthUrl)
                .get()
                .header("Accept", "application/json")
                .build();
            try (Response response = client.newCall(request).execute()) {
                long latency = Math.max(1, System.currentTimeMillis() - start);
                lastCode = response.code();
                if (response.isSuccessful()) {
                    String body = response.body() != null ? response.body().string() : "";
                    String contentType = response.header("Content-Type", "");
                    if (contentType.contains("application/json") || body.contains("status") || body.contains("ok")) {
                        return new ProbeResult(
                            true,
                            normalized.serverUrl,
                            prefix,
                            healthUrl,
                            response.code(),
                            latency,
                            "连接正常（" + latency + " ms）"
                        );
                    }
                    lastError = "目标地址返回的不是 Dreamina 后端接口";
                } else {
                    lastError = "服务返回 HTTP " + response.code();
                }
            } catch (IOException ex) {
                lastError = ex.getMessage() != null ? ex.getMessage() : ex.getClass().getSimpleName();
            }
        }

        return new ProbeResult(
            false,
            normalized.serverUrl,
            normalized.apiPrefix,
            lastUrl,
            lastCode,
            0,
            "无法连接：" + lastError
        );
    }
}
