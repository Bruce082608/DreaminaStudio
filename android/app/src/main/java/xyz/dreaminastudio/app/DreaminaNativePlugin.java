package xyz.dreaminastudio.app;

import android.app.Activity;
import android.content.ContentResolver;
import android.content.ContentValues;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.graphics.Color;
import android.media.MediaScannerConnection;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.provider.MediaStore;
import android.util.Base64;
import android.view.HapticFeedbackConstants;
import android.view.View;
import android.view.Window;
import android.widget.Toast;
import androidx.browser.customtabs.CustomTabsIntent;
import androidx.core.content.FileProvider;
import androidx.core.view.WindowCompat;
import androidx.core.view.WindowInsetsControllerCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * Native Android capabilities bridge for Dreamina Studio:
 * - Backend server URL switching & health probing
 * - Theme-synchronized status/navigation bar styling
 * - Direct OkHttp streaming save to Android Gallery (MediaStore) / Downloads
 * - Native Android Share Sheet via FileProvider
 * - Chrome Custom Tabs for external links
 * - Native Toast and haptic feedback
 */
@CapacitorPlugin(name = "DreaminaNative")
public final class DreaminaNativePlugin extends Plugin {

    private static final String SUBFOLDER = "Dreamina Studio";
    private final ExecutorService ioExecutor = Executors.newCachedThreadPool();

    @PluginMethod
    public void getAppInfo(PluginCall call) {
        Context context = getContext();
        ServerConfigStore.Config cfg = ServerConfigStore.getInstance(context).getConfig();
        String versionName = "1.0.0";
        long versionCode = 1;
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            if (info.versionName != null) versionName = info.versionName;
            versionCode = Build.VERSION.SDK_INT >= Build.VERSION_CODES.P ? info.getLongVersionCode() : info.versionCode;
        } catch (Exception ignored) {
            // Keep defaults.
        }
        OtaBundleManager ota = OtaBundleManager.getInstance(context);
        JSObject result = new JSObject();
        result.put("isNative", true);
        result.put("platform", "android");
        result.put("packageName", context.getPackageName());
        result.put("versionName", versionName);
        result.put("versionCode", versionCode);
        result.put("webVersion", ota.getActiveVersion());
        result.put("webVersionLabel", ota.getActiveLabel());
        result.put("pendingWebVersion", ota.getPendingVersion());
        result.put("pendingWebVersionLabel", ota.getPendingLabel());
        result.put("serverUrl", cfg.serverUrl);
        result.put("apiPrefix", cfg.apiPrefix);
        result.put("localProxyUrl", LocalProxyServer.getInstance(context).getBaseUrl());
        result.put("presets", ServerConfigStore.getPresetsJson());
        call.resolve(result);
    }

    @PluginMethod
    public void getServerConfig(PluginCall call) {
        ServerConfigStore.Config cfg = ServerConfigStore.getInstance(getContext()).getConfig();
        JSObject result = new JSObject();
        result.put("serverUrl", cfg.serverUrl);
        result.put("apiPrefix", cfg.apiPrefix);
        result.put("presets", ServerConfigStore.getPresetsJson());
        call.resolve(result);
    }

    @PluginMethod
    public void setServerConfig(PluginCall call) {
        String serverUrl = call.getString("serverUrl", "");
        String apiPrefix = call.getData().has("apiPrefix") ? call.getString("apiPrefix", "") : null;
        try {
            ServerConfigStore.Config saved = ServerConfigStore.getInstance(getContext()).saveConfig(serverUrl, apiPrefix);
            JSObject result = new JSObject();
            result.put("serverUrl", saved.serverUrl);
            result.put("apiPrefix", saved.apiPrefix);
            call.resolve(result);
        } catch (IllegalArgumentException ex) {
            call.reject(ex.getMessage());
        }
    }

    @PluginMethod
    public void probeServer(PluginCall call) {
        String serverUrl = call.getString("serverUrl", "");
        ioExecutor.execute(() -> {
            try {
                ServerConfigStore.ProbeResult probe = ServerConfigStore.getInstance(getContext()).probeServer(serverUrl);
                JSObject result = new JSObject();
                result.put("ok", probe.ok);
                result.put("serverUrl", probe.serverUrl);
                result.put("apiPrefix", probe.apiPrefix);
                result.put("healthUrl", probe.healthUrl);
                result.put("statusCode", probe.statusCode);
                result.put("latencyMs", probe.latencyMs);
                result.put("message", probe.message);
                call.resolve(result);
            } catch (IllegalArgumentException ex) {
                call.reject(ex.getMessage());
            }
        });
    }

    @PluginMethod
    public void syncSystemBars(PluginCall call) {
        boolean dark = Boolean.TRUE.equals(call.getBoolean("dark", false));
        String bgHex = call.getString("backgroundColor", dark ? "#171716" : "#f6f6f4");
        Activity activity = getActivity();
        if (activity == null) {
            call.resolve();
            return;
        }
        activity.runOnUiThread(() -> {
            try {
                Window window = activity.getWindow();
                View decor = window.getDecorView();
                decor.setBackgroundColor(Color.parseColor(bgHex));
                if (getBridge() != null && getBridge().getWebView() != null) {
                    getBridge().getWebView().setBackgroundColor(Color.parseColor(bgHex));
                }
                WindowInsetsControllerCompat controller = WindowCompat.getInsetsController(window, decor);
                controller.setAppearanceLightStatusBars(!dark);
                controller.setAppearanceLightNavigationBars(!dark);
            } catch (Exception ignored) {
                // Keep existing theme bars.
            }
            call.resolve();
        });
    }

    @PluginMethod
    public void saveMediaToGallery(PluginCall call) {
        String filename = sanitizeFilename(call.getString("filename", "dreamina_output.mp4"));
        String mimeType = resolveMimeType(filename, call.getString("mimeType", ""));
        String url = call.getString("url", "");
        String base64Data = call.getString("base64Data", "");
        String authToken = call.getString("authToken", "");

        if ((url == null || url.isEmpty()) && (base64Data == null || base64Data.isEmpty())) {
            call.reject("没有可保存的媒体文件。");
            return;
        }

        ioExecutor.execute(() -> {
            try {
                SaveResult saved = saveViaMediaStore(filename, mimeType, url, base64Data, authToken);
                JSObject result = new JSObject();
                result.put("saved", true);
                result.put("filename", saved.filename);
                result.put("uri", saved.uri);
                result.put("locationLabel", saved.locationLabel);
                call.resolve(result);
            } catch (Exception ex) {
                call.reject("保存失败：" + (ex.getMessage() != null ? ex.getMessage() : ex.getClass().getSimpleName()));
            }
        });
    }

    @PluginMethod
    public void shareMedia(PluginCall call) {
        String filename = sanitizeFilename(call.getString("filename", "dreamina_output.mp4"));
        String mimeType = resolveMimeType(filename, call.getString("mimeType", ""));
        String url = call.getString("url", "");
        String base64Data = call.getString("base64Data", "");
        String authToken = call.getString("authToken", "");
        String title = call.getString("title", "分享作品");

        if ((url == null || url.isEmpty()) && (base64Data == null || base64Data.isEmpty())) {
            call.reject("没有可分享的媒体文件。");
            return;
        }

        ioExecutor.execute(() -> {
            try {
                File shareDir = new File(getContext().getCacheDir(), "shared");
                if (!shareDir.exists()) {
                    //noinspection ResultOfMethodCallIgnored
                    shareDir.mkdirs();
                }
                cleanupOldSharedFiles(shareDir);
                File targetFile = new File(shareDir, System.currentTimeMillis() + "_" + filename);
                try (OutputStream fileOut = new FileOutputStream(targetFile)) {
                    writePayloadToStream(url, base64Data, authToken, fileOut);
                }

                Activity activity = getActivity();
                if (activity == null) {
                    call.reject("页面不可用，请重试。");
                    return;
                }

                Uri contentUri = FileProvider.getUriForFile(
                    getContext(),
                    getContext().getPackageName() + ".fileprovider",
                    targetFile
                );
                Intent shareIntent = new Intent(Intent.ACTION_SEND);
                shareIntent.setType(mimeType);
                shareIntent.putExtra(Intent.EXTRA_STREAM, contentUri);
                shareIntent.putExtra(Intent.EXTRA_SUBJECT, filename);
                shareIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);

                Intent chooser = Intent.createChooser(shareIntent, title);
                chooser.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);

                activity.runOnUiThread(() -> {
                    activity.startActivity(chooser);
                    JSObject result = new JSObject();
                    result.put("shared", true);
                    call.resolve(result);
                });
            } catch (Exception ex) {
                call.reject("分享失败：" + (ex.getMessage() != null ? ex.getMessage() : ex.getClass().getSimpleName()));
            }
        });
    }

    @PluginMethod
    public void openExternalUrl(PluginCall call) {
        String rawUrl = call.getString("url", "");
        if (rawUrl == null || rawUrl.trim().isEmpty()) {
            call.reject("链接为空。");
            return;
        }
        String resolvedUrl = rawUrl.trim();
        if (resolvedUrl.startsWith("/")) {
            resolvedUrl = LocalProxyServer.getInstance(getContext()).resolveUpstreamUrl(resolvedUrl);
        }
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("无法打开外部链接。");
            return;
        }
        Uri uri = Uri.parse(resolvedUrl);
        activity.runOnUiThread(() -> {
            try {
                CustomTabsIntent customTabs = new CustomTabsIntent.Builder()
                    .setShowTitle(true)
                    .build();
                customTabs.launchUrl(activity, uri);
                call.resolve();
            } catch (Exception ex) {
                try {
                    Intent viewIntent = new Intent(Intent.ACTION_VIEW, uri);
                    viewIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    activity.startActivity(viewIntent);
                    call.resolve();
                } catch (Exception fallbackEx) {
                    call.reject("无法打开外部链接：" + fallbackEx.getMessage());
                }
            }
        });
    }

    @PluginMethod
    public void checkInstallPermission(PluginCall call) {
        AppUpdateManager manager = AppUpdateManager.getInstance(getContext());
        JSObject result = new JSObject();
        result.put("canInstall", manager.canRequestPackageInstalls());
        result.put("hasPendingApk", manager.hasPendingApk());
        result.put("pendingVersionCode", manager.getPendingVersionCode());
        call.resolve(result);
    }

    @PluginMethod
    public void openInstallPermissionSettings(PluginCall call) {
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("页面不可用，无法打开系统安装权限设置。");
            return;
        }
        activity.runOnUiThread(() -> {
            try {
                AppUpdateManager.getInstance(getContext()).openInstallPermissionSettings(activity);
                call.resolve();
            } catch (Exception ex) {
                call.reject("无法打开系统安装权限设置：" + ex.getMessage());
            }
        });
    }

    @PluginMethod
    public void downloadAndInstallUpdate(PluginCall call) {
        String url = call.getString("url", "");
        String fileName = call.getString("fileName", "");
        String sha256 = call.getString("sha256", "");
        long versionCode = call.getInt("versionCode", 0);
        if (url == null || url.trim().isEmpty()) {
            call.reject("更新包下载地址为空。");
            return;
        }

        AppUpdateManager manager = AppUpdateManager.getInstance(getContext());
        ioExecutor.execute(() -> {
            try {
                AppUpdateManager.DownloadOutcome outcome = manager.downloadAndVerify(
                    url,
                    fileName,
                    sha256,
                    versionCode,
                    (status, downloadedBytes, totalBytes, percent, message) ->
                        emitUpdateProgress(status, downloadedBytes, totalBytes, percent, message)
                );

                if ("cancelled".equals(outcome.status)) {
                    JSObject res = new JSObject();
                    res.put("status", "cancelled");
                    call.resolve(res);
                    return;
                }

                if (!manager.canRequestPackageInstalls()) {
                    emitUpdateProgress(
                        "permission_required",
                        outcome.totalBytes,
                        outcome.totalBytes,
                        100,
                        "请先在系统设置中开启「允许安装未知应用」权限"
                    );
                    JSObject res = new JSObject();
                    res.put("status", "permission_required");
                    res.put("sha256", outcome.sha256);
                    res.put("downloadedBytes", outcome.totalBytes);
                    call.resolve(res);
                    return;
                }

                Activity activity = getActivity();
                if (activity == null) {
                    call.reject("应用页面不可用，请重试。");
                    return;
                }
                activity.runOnUiThread(() -> {
                    try {
                        manager.launchApkInstaller(activity, outcome.apkFile);
                        emitUpdateProgress(
                            "installing",
                            outcome.totalBytes,
                            outcome.totalBytes,
                            100,
                            "正在打开系统安装程序…"
                        );
                        JSObject res = new JSObject();
                        res.put("status", "installing");
                        res.put("sha256", outcome.sha256);
                        res.put("downloadedBytes", outcome.totalBytes);
                        call.resolve(res);
                    } catch (Exception ex) {
                        String msg = ex.getMessage() != null ? ex.getMessage() : "拉起系统安装程序失败";
                        emitUpdateProgress("error", outcome.totalBytes, outcome.totalBytes, 100, msg);
                        call.reject(msg);
                    }
                });
            } catch (Exception ex) {
                String msg = ex.getMessage() != null ? ex.getMessage() : ex.getClass().getSimpleName();
                emitUpdateProgress("error", 0L, -1L, 0, msg);
                call.reject(msg);
            }
        });
    }

    @PluginMethod
    public void cancelUpdateDownload(PluginCall call) {
        boolean cancelled = AppUpdateManager.getInstance(getContext()).cancelDownload();
        JSObject result = new JSObject();
        result.put("cancelled", cancelled);
        call.resolve(result);
    }

    @PluginMethod
    public void installPendingUpdate(PluginCall call) {
        AppUpdateManager manager = AppUpdateManager.getInstance(getContext());
        File pending = manager.getPendingApkFile();
        if (pending == null) {
            JSObject result = new JSObject();
            result.put("status", "no_pending_apk");
            call.resolve(result);
            return;
        }
        if (!manager.canRequestPackageInstalls()) {
            JSObject result = new JSObject();
            result.put("status", "permission_required");
            call.resolve(result);
            return;
        }
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("应用页面不可用，请重试。");
            return;
        }
        long size = pending.length();
        String sha256 = manager.getPendingSha256();
        activity.runOnUiThread(() -> {
            try {
                manager.launchApkInstaller(activity, pending);
                emitUpdateProgress("installing", size, size, 100, "正在打开系统安装程序…");
                JSObject result = new JSObject();
                result.put("status", "installing");
                result.put("sha256", sha256);
                call.resolve(result);
            } catch (Exception ex) {
                String msg = ex.getMessage() != null ? ex.getMessage() : "拉起系统安装程序失败";
                emitUpdateProgress("error", size, size, 100, msg);
                call.reject(msg);
            }
        });
    }

    private void emitUpdateProgress(String status, long downloadedBytes, long totalBytes, int percent, String message) {
        JSObject payload = new JSObject();
        payload.put("status", status);
        payload.put("downloadedBytes", downloadedBytes);
        payload.put("totalBytes", totalBytes);
        payload.put("percent", percent);
        if (message != null && !message.isEmpty()) {
            payload.put("message", message);
        }
        notifyListeners("appUpdateProgress", payload);
    }

    @PluginMethod
    public void downloadOtaUpdate(PluginCall call) {
        String url = call.getString("url", "");
        int bundleVersion = call.getInt("bundleVersion", 0);
        String label = call.getString("label", "");
        String sha256 = call.getString("sha256", "");
        if (url == null || url.trim().isEmpty() || bundleVersion <= 0) {
            call.reject("热更新参数无效。");
            return;
        }
        OtaBundleManager manager = OtaBundleManager.getInstance(getContext());
        ioExecutor.execute(() -> {
            try {
                OtaBundleManager.StageResult staged = manager.downloadAndStage(
                    url,
                    bundleVersion,
                    label,
                    sha256,
                    (status, downloadedBytes, totalBytes, percent, message) ->
                        emitOtaProgress(status, downloadedBytes, totalBytes, percent, message)
                );
                JSObject result = new JSObject();
                result.put("status", "ready");
                result.put("bundleVersion", staged.bundleVersion);
                result.put("label", staged.label);
                result.put("sha256", staged.sha256);
                result.put("downloadedBytes", staged.downloadedBytes);
                call.resolve(result);
            } catch (Exception ex) {
                String msg = ex.getMessage() != null ? ex.getMessage() : ex.getClass().getSimpleName();
                emitOtaProgress("error", 0L, -1L, 0, msg);
                call.reject(msg);
            }
        });
    }

    @PluginMethod
    public void applyOtaUpdate(PluginCall call) {
        String hash = call.getString("hash", "");
        OtaBundleManager manager = OtaBundleManager.getInstance(getContext());
        boolean applied = manager.applyPendingOta();
        if (!applied) {
            JSObject result = new JSObject();
            result.put("applied", false);
            call.resolve(result);
            return;
        }
        Activity activity = getActivity();
        if (activity == null || getBridge() == null || getBridge().getWebView() == null) {
            JSObject result = new JSObject();
            result.put("applied", true);
            result.put("reloaded", false);
            call.resolve(result);
            return;
        }
        String baseUrl = LocalProxyServer.getInstance(getContext()).getBaseUrl();
        String suffix = (hash != null && hash.startsWith("#")) ? hash : "";
        String targetUrl = baseUrl + "/" + suffix;
        activity.runOnUiThread(() -> {
            try {
                getBridge().getWebView().clearCache(true);
                getBridge().getWebView().loadUrl(targetUrl);
            } catch (Exception ignored) {
                // Next launch will still serve the newly activated OTA bundle.
            }
            JSObject result = new JSObject();
            result.put("applied", true);
            result.put("reloaded", true);
            result.put("webVersion", manager.getActiveVersion());
            call.resolve(result);
        });
    }

    @PluginMethod
    public void confirmOtaBundle(PluginCall call) {
        int confirmedVersion = OtaBundleManager.getInstance(getContext()).confirmActiveOta();
        JSObject result = new JSObject();
        result.put("confirmed", true);
        result.put("webVersion", confirmedVersion);
        call.resolve(result);
    }

    @PluginMethod
    public void resetOtaBundle(PluginCall call) {
        OtaBundleManager.getInstance(getContext()).resetToBundled();
        Activity activity = getActivity();
        if (activity != null && getBridge() != null && getBridge().getWebView() != null) {
            String baseUrl = LocalProxyServer.getInstance(getContext()).getBaseUrl() + "/";
            activity.runOnUiThread(() -> {
                try {
                    getBridge().getWebView().clearCache(true);
                    getBridge().getWebView().loadUrl(baseUrl);
                } catch (Exception ignored) {
                    // Best effort reload.
                }
                JSObject result = new JSObject();
                result.put("reset", true);
                call.resolve(result);
            });
            return;
        }
        JSObject result = new JSObject();
        result.put("reset", true);
        call.resolve(result);
    }

    private void emitOtaProgress(String status, long downloadedBytes, long totalBytes, int percent, String message) {
        JSObject payload = new JSObject();
        payload.put("status", status);
        payload.put("downloadedBytes", downloadedBytes);
        payload.put("totalBytes", totalBytes);
        payload.put("percent", percent);
        if (message != null && !message.isEmpty()) {
            payload.put("message", message);
        }
        notifyListeners("otaUpdateProgress", payload);
    }

    @PluginMethod
    public void showToast(PluginCall call) {
        String message = call.getString("message", "");
        String duration = call.getString("duration", "short");
        Activity activity = getActivity();
        if (activity == null || message == null || message.isEmpty()) {
            call.resolve();
            return;
        }
        int length = "long".equalsIgnoreCase(duration) ? Toast.LENGTH_LONG : Toast.LENGTH_SHORT;
        activity.runOnUiThread(() -> {
            Toast.makeText(activity, message, length).show();
            call.resolve();
        });
    }

    @PluginMethod
    public void hapticImpact(PluginCall call) {
        String style = call.getString("style", "light");
        Activity activity = getActivity();
        if (activity == null) {
            call.resolve();
            return;
        }
        activity.runOnUiThread(() -> {
            View target = getBridge() != null && getBridge().getWebView() != null
                ? getBridge().getWebView()
                : activity.getWindow().getDecorView();
            int constant = switch (style == null ? "light" : style.toLowerCase(Locale.US)) {
                case "medium", "confirm" -> Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                    ? HapticFeedbackConstants.CONFIRM
                    : HapticFeedbackConstants.CONTEXT_CLICK;
                case "error", "reject" -> Build.VERSION.SDK_INT >= Build.VERSION_CODES.R
                    ? HapticFeedbackConstants.REJECT
                    : HapticFeedbackConstants.LONG_PRESS;
                default -> HapticFeedbackConstants.KEYBOARD_TAP;
            };
            target.performHapticFeedback(constant);
            call.resolve();
        });
    }

    private static final class SaveResult {
        final String filename;
        final String uri;
        final String locationLabel;

        SaveResult(String filename, String uri, String locationLabel) {
            this.filename = filename;
            this.uri = uri;
            this.locationLabel = locationLabel;
        }
    }

    private SaveResult saveViaMediaStore(
        String filename,
        String mimeType,
        String url,
        String base64Data,
        String authToken
    ) throws IOException {
        boolean isImage = mimeType.startsWith("image/");
        boolean isVideo = mimeType.startsWith("video/");

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            Uri collection;
            String relativeDir;
            String locationLabel;
            if (isImage) {
                collection = MediaStore.Images.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                relativeDir = Environment.DIRECTORY_PICTURES + File.separator + SUBFOLDER;
                locationLabel = "系统相册 · Pictures/" + SUBFOLDER;
            } else if (isVideo) {
                collection = MediaStore.Video.Media.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                relativeDir = Environment.DIRECTORY_MOVIES + File.separator + SUBFOLDER;
                locationLabel = "系统相册 · Movies/" + SUBFOLDER;
            } else {
                collection = MediaStore.Downloads.getContentUri(MediaStore.VOLUME_EXTERNAL_PRIMARY);
                relativeDir = Environment.DIRECTORY_DOWNLOADS + File.separator + SUBFOLDER;
                locationLabel = "系统下载 · Download/" + SUBFOLDER;
            }

            ContentResolver resolver = getContext().getContentResolver();
            ContentValues values = new ContentValues();
            values.put(MediaStore.MediaColumns.DISPLAY_NAME, filename);
            values.put(MediaStore.MediaColumns.MIME_TYPE, mimeType);
            values.put(MediaStore.MediaColumns.RELATIVE_PATH, relativeDir);
            values.put(MediaStore.MediaColumns.IS_PENDING, 1);

            Uri itemUri = resolver.insert(collection, values);
            if (itemUri == null) {
                throw new IOException("无法在系统媒体库创建文件");
            }
            try (OutputStream out = resolver.openOutputStream(itemUri)) {
                if (out == null) {
                    throw new IOException("无法打开系统媒体库输出流");
                }
                writePayloadToStream(url, base64Data, authToken, out);
            } catch (IOException ex) {
                resolver.delete(itemUri, null, null);
                throw ex;
            }

            ContentValues finish = new ContentValues();
            finish.put(MediaStore.MediaColumns.IS_PENDING, 0);
            resolver.update(itemUri, finish, null, null);
            return new SaveResult(filename, itemUri.toString(), locationLabel);
        }

        // Fallback for Android 8-9 (API 26-28)
        String rootType = isImage
            ? Environment.DIRECTORY_PICTURES
            : (isVideo ? Environment.DIRECTORY_MOVIES : Environment.DIRECTORY_DOWNLOADS);
        @SuppressWarnings("deprecation")
        File baseDir = Environment.getExternalStoragePublicDirectory(rootType);
        File targetDir = new File(baseDir, SUBFOLDER);
        if (!targetDir.exists() && !targetDir.mkdirs()) {
            targetDir = getContext().getExternalFilesDir(rootType);
        }
        File outFile = allocateUniqueFile(targetDir, filename);
        try (OutputStream out = new FileOutputStream(outFile)) {
            writePayloadToStream(url, base64Data, authToken, out);
        }
        MediaScannerConnection.scanFile(getContext(), new String[] { outFile.getAbsolutePath() }, new String[] { mimeType }, null);
        return new SaveResult(outFile.getName(), Uri.fromFile(outFile).toString(), targetDir.getName());
    }

    private void writePayloadToStream(String url, String base64Data, String authToken, OutputStream out) throws IOException {
        if (base64Data != null && !base64Data.isEmpty()) {
            byte[] decoded = Base64.decode(base64Data, Base64.DEFAULT);
            if (decoded.length == 0) {
                throw new IOException("文件内容为空");
            }
            out.write(decoded);
            out.flush();
            return;
        }

        LocalProxyServer proxy = LocalProxyServer.getInstance(getContext());
        String resolvedUrl = proxy.resolveUpstreamUrl(url);
        Request.Builder reqBuilder = new Request.Builder().url(resolvedUrl).get();
        if (authToken != null && !authToken.isEmpty()) {
            reqBuilder.header("Authorization", "Bearer " + authToken);
        }

        OkHttpClient client = proxy.getDownloadClient();
        try (Response response = client.newCall(reqBuilder.build()).execute()) {
            if (!response.isSuccessful()) {
                throw new IOException(
                    response.code() == 403
                        ? "下载链接已过期，请刷新历史记录后重试"
                        : "媒体下载失败（HTTP " + response.code() + "）"
                );
            }
            ResponseBody body = response.body();
            if (body == null) {
                throw new IOException("媒体响应为空");
            }
            try (InputStream in = body.byteStream()) {
                byte[] buf = new byte[32 * 1024];
                long total = 0;
                int r;
                while ((r = in.read(buf)) != -1) {
                    out.write(buf, 0, r);
                    total += r;
                }
                if (total == 0) {
                    throw new IOException("下载的媒体文件为空");
                }
            }
            out.flush();
        }
    }

    private static void cleanupOldSharedFiles(File shareDir) {
        File[] files = shareDir.listFiles();
        if (files == null) return;
        long cutoff = System.currentTimeMillis() - 60L * 60L * 1000L;
        for (File file : files) {
            if (file.lastModified() < cutoff) {
                //noinspection ResultOfMethodCallIgnored
                file.delete();
            }
        }
    }

    private static File allocateUniqueFile(File dir, String filename) {
        File candidate = new File(dir, filename);
        if (!candidate.exists()) return candidate;
        int dot = filename.lastIndexOf('.');
        String stem = dot > 0 ? filename.substring(0, dot) : filename;
        String ext = dot > 0 ? filename.substring(dot) : "";
        for (int i = 1; i < 1000; i++) {
            File next = new File(dir, stem + " (" + i + ")" + ext);
            if (!next.exists()) return next;
        }
        return new File(dir, stem + "_" + System.currentTimeMillis() + ext);
    }

    private static String sanitizeFilename(String name) {
        if (name == null) return "dreamina_output.mp4";
        String cleaned = name.replaceAll("[\\x00-\\x1f\\x7f<>:\"/\\\\|?*]", "_").trim();
        return cleaned.isEmpty() ? "dreamina_output.mp4" : cleaned;
    }

    private static String resolveMimeType(String filename, String explicitMime) {
        if (explicitMime != null && !explicitMime.trim().isEmpty() && !"application/octet-stream".equals(explicitMime)) {
            return explicitMime.trim();
        }
        String lower = filename.toLowerCase(Locale.US);
        if (lower.endsWith(".mp4") || lower.endsWith(".m4v")) return "video/mp4";
        if (lower.endsWith(".mov")) return "video/quicktime";
        if (lower.endsWith(".webm")) return "video/webm";
        if (lower.endsWith(".png")) return "image/png";
        if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
        if (lower.endsWith(".webp")) return "image/webp";
        if (lower.endsWith(".gif")) return "image/gif";
        if (lower.endsWith(".zip")) return "application/zip";
        return "application/octet-stream";
    }
}
