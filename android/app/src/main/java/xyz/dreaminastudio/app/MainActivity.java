package xyz.dreaminastudio.app;

import android.content.Intent;
import android.content.pm.ApplicationInfo;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import androidx.activity.EdgeToEdge;
import androidx.activity.OnBackPressedCallback;
import androidx.browser.customtabs.CustomTabsIntent;
import com.getcapacitor.BridgeActivity;
import com.getcapacitor.BridgeWebViewClient;
import com.getcapacitor.CapConfig;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

public class MainActivity extends BridgeActivity {

    private static final String TAG = "DreaminaMain";
    private DreaminaWebChromeClient chromeClient;
    private String localProxyBaseUrl;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        // Start loopback proxy and register native bridge before BridgeActivity initializes WebView.
        localProxyBaseUrl = LocalProxyServer.getInstance(getApplicationContext()).ensureStarted();
        this.config = buildProxyCapConfig(localProxyBaseUrl);
        registerPlugin(DreaminaNativePlugin.class);

        super.onCreate(savedInstanceState);
        EdgeToEdge.enable(this);

        configureWebView();

        // Intercept system back press first when an HTML5 video is playing in native fullscreen.
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (chromeClient != null && chromeClient.isFullscreen()) {
                    chromeClient.exitFullscreen();
                    return;
                }
                setEnabled(false);
                getOnBackPressedDispatcher().onBackPressed();
                setEnabled(true);
            }
        });
    }

    private CapConfig buildProxyCapConfig(String proxyUrl) {
        JSONObject pluginsJson = new JSONObject();
        try (InputStream in = getAssets().open("capacitor.config.json")) {
            ByteArrayOutputStream baos = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            int r;
            while ((r = in.read(buf)) != -1) {
                baos.write(buf, 0, r);
            }
            JSONObject root = new JSONObject(baos.toString(StandardCharsets.UTF_8.name()));
            if (root.has("plugins") && root.optJSONObject("plugins") != null) {
                pluginsJson = root.getJSONObject("plugins");
            }
        } catch (Exception ex) {
            Log.w(TAG, "Unable to read capacitor.config.json plugins block, using defaults", ex);
        }

        boolean isDebuggable = (getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0;
        return new CapConfig.Builder(this)
            .setServerUrl(proxyUrl)
            .setAndroidScheme("http")
            .setAllowMixedContent(true)
            .setAllowNavigation(new String[] { "127.0.0.1", "localhost" })
            .setBackgroundColor("#f6f6f4")
            .setResolveServiceWorkerRequests(false)
            .setWebContentsDebuggingEnabled(isDebuggable)
            .setPluginsConfiguration(pluginsJson)
            .create();
    }

    private void configureWebView() {
        if (bridge == null || bridge.getWebView() == null) return;
        WebView webView = bridge.getWebView();
        WebSettings settings = webView.getSettings();
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setDomStorageEnabled(true);
        settings.setDatabaseEnabled(true);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        settings.setTextZoom(100);
        webView.setOverScrollMode(WebView.OVER_SCROLL_NEVER);

        chromeClient = new DreaminaWebChromeClient(bridge);
        webView.setWebChromeClient(chromeClient);

        bridge.setWebViewClient(new BridgeWebViewClient(bridge) {
            @Override
            public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                String path = uri != null ? uri.getPath() : null;
                if (
                    path != null && (
                        path.equals("/api") ||
                        path.startsWith("/api/") ||
                        path.startsWith("/outputs/") ||
                        path.startsWith("/thumbs/") ||
                        path.startsWith("/provider-media/")
                    )
                ) {
                    // Always bypass WebViewLocalServer for API/media/SSE calls so they flow
                    // straight to LocalProxyServer over loopback TCP with full streaming support.
                    return null;
                }
                return super.shouldInterceptRequest(view, request);
            }

            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) return false;
                String scheme = uri.getScheme() != null ? uri.getScheme().toLowerCase() : "";
                String host = uri.getHost() != null ? uri.getHost().toLowerCase() : "";
                if ("127.0.0.1".equals(host) || "localhost".equals(host)) {
                    return false;
                }
                if ("http".equals(scheme) || "https".equals(scheme)) {
                    openExternalUri(uri);
                    return true;
                }
                return super.shouldOverrideUrlLoading(view, request);
            }
        });
    }

    private void openExternalUri(Uri uri) {
        try {
            new CustomTabsIntent.Builder().setShowTitle(true).build().launchUrl(this, uri);
        } catch (Exception ex) {
            try {
                Intent intent = new Intent(Intent.ACTION_VIEW, uri);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                startActivity(intent);
            } catch (Exception ignored) {
                // No browser available.
            }
        }
    }
}
