package xyz.dreaminastudio.app;

import android.app.Activity;
import android.content.Context;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.provider.Settings;
import androidx.core.content.FileProvider;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicReference;
import java.util.zip.ZipFile;
import okhttp3.Call;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * Handles in-app Android APK downloading, streaming SHA-256 verification,
 * unknown-sources install permission checks, and FileProvider installer launch.
 */
public final class AppUpdateManager {

    private static final String UPDATES_SUBDIR = "updates";
    private static final long PROGRESS_THROTTLE_MS = 120L;

    private static volatile AppUpdateManager instance;

    public interface ProgressListener {
        void onProgress(String status, long downloadedBytes, long totalBytes, int percent, String message);
    }

    public static final class DownloadOutcome {
        public final String status; // "ready" | "cancelled"
        public final File apkFile;
        public final String sha256;
        public final long totalBytes;

        DownloadOutcome(String status, File apkFile, String sha256, long totalBytes) {
            this.status = status;
            this.apkFile = apkFile;
            this.sha256 = sha256;
            this.totalBytes = totalBytes;
        }
    }

    private final Context appContext;
    private final AtomicBoolean downloading = new AtomicBoolean(false);
    private final AtomicBoolean cancelled = new AtomicBoolean(false);
    private final AtomicReference<Call> activeCall = new AtomicReference<>(null);

    private volatile File pendingApkFile = null;
    private volatile String pendingSha256 = "";
    private volatile long pendingVersionCode = 0L;

    private AppUpdateManager(Context context) {
        this.appContext = context.getApplicationContext();
    }

    public static AppUpdateManager getInstance(Context context) {
        if (instance == null) {
            synchronized (AppUpdateManager.class) {
                if (instance == null) {
                    instance = new AppUpdateManager(context);
                }
            }
        }
        return instance;
    }

    public boolean canRequestPackageInstalls() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            return appContext.getPackageManager().canRequestPackageInstalls();
        }
        return true;
    }

    public void openInstallPermissionSettings(Activity activity) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            try {
                Uri pkgUri = Uri.parse("package:" + activity.getPackageName());
                Intent intent = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, pkgUri);
                intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                activity.startActivity(intent);
                return;
            } catch (Exception ignored) {
                // Fall back to general security settings on OEM ROMs that hide the direct screen.
            }
        }
        Intent fallback = new Intent(Settings.ACTION_SECURITY_SETTINGS);
        fallback.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity.startActivity(fallback);
    }

    public boolean hasPendingApk() {
        File file = pendingApkFile;
        return file != null && file.isFile() && file.length() > 0;
    }

    public long getPendingVersionCode() {
        return hasPendingApk() ? pendingVersionCode : 0L;
    }

    public File getPendingApkFile() {
        return hasPendingApk() ? pendingApkFile : null;
    }

    public String getPendingSha256() {
        return hasPendingApk() ? pendingSha256 : "";
    }

    public boolean cancelDownload() {
        cancelled.set(true);
        Call call = activeCall.getAndSet(null);
        if (call != null) {
            call.cancel();
            return true;
        }
        return downloading.get();
    }

    public DownloadOutcome downloadAndVerify(
        String rawUrl,
        String rawFileName,
        String expectedSha256,
        long versionCode,
        ProgressListener listener
    ) throws IOException {
        if (!downloading.compareAndSet(false, true)) {
            throw new IOException("已有更新任务正在下载中，请稍候。");
        }
        cancelled.set(false);
        File partFile = null;
        try {
            if (rawUrl == null || rawUrl.trim().isEmpty()) {
                throw new IOException("更新包下载地址为空。");
            }

            String normalizedExpected = expectedSha256 == null
                ? ""
                : expectedSha256.trim().toLowerCase(Locale.US);
            String safeFileName = sanitizeApkFileName(rawFileName, versionCode);
            File updatesDir = ensureUpdatesDir();
            File targetFile = new File(updatesDir, safeFileName);

            // Reuse already downloaded & verified APK when SHA-256 matches.
            if (!normalizedExpected.isEmpty() && targetFile.isFile() && targetFile.length() > 0) {
                emit(listener, "verifying", targetFile.length(), targetFile.length(), 100, "正在校验已缓存的安装包…");
                String cachedSha = computeFileSha256(targetFile);
                if (normalizedExpected.equalsIgnoreCase(cachedSha) && isValidApkArchive(targetFile)) {
                    pendingApkFile = targetFile;
                    pendingSha256 = cachedSha;
                    pendingVersionCode = versionCode;
                    emit(listener, "ready", targetFile.length(), targetFile.length(), 100, "安装包校验通过");
                    return new DownloadOutcome("ready", targetFile, cachedSha, targetFile.length());
                }
                //noinspection ResultOfMethodCallIgnored
                targetFile.delete();
            }

            LocalProxyServer proxy = LocalProxyServer.getInstance(appContext);
            String resolvedUrl = proxy.resolveUpstreamUrl(rawUrl);
            if (resolvedUrl.isEmpty()) {
                throw new IOException("无法解析更新包下载地址。");
            }

            emit(listener, "downloading", 0L, -1L, 0, "正在连接下载服务器…");

            Request request = new Request.Builder()
                .url(resolvedUrl)
                .get()
                .build();

            OkHttpClient client = proxy.getDownloadClient();
            Call call = client.newCall(request);
            activeCall.set(call);

            partFile = new File(updatesDir, safeFileName + ".part");
            if (partFile.exists()) {
                //noinspection ResultOfMethodCallIgnored
                partFile.delete();
            }

            MessageDigest shaDigest = createSha256Digest();
            long downloadedBytes = 0L;
            long totalBytes = -1L;

            try (Response response = call.execute()) {
                if (cancelled.get()) {
                    deleteQuietly(partFile);
                    emit(listener, "cancelled", 0L, -1L, 0, "已取消下载");
                    return new DownloadOutcome("cancelled", null, "", 0L);
                }
                if (!response.isSuccessful()) {
                    throw new IOException("安装包下载失败（HTTP " + response.code() + "）");
                }
                ResponseBody body = response.body();
                if (body == null) {
                    throw new IOException("下载响应为空，请重试。");
                }
                totalBytes = body.contentLength();
                long lastEmitAt = 0L;
                int lastPercent = -2;

                try (InputStream in = body.byteStream(); FileOutputStream out = new FileOutputStream(partFile)) {
                    byte[] buffer = new byte[32 * 1024];
                    int read;
                    while ((read = in.read(buffer)) != -1) {
                        if (cancelled.get()) {
                            deleteQuietly(partFile);
                            emit(listener, "cancelled", downloadedBytes, totalBytes, computePercent(downloadedBytes, totalBytes), "已取消下载");
                            return new DownloadOutcome("cancelled", null, "", downloadedBytes);
                        }
                        out.write(buffer, 0, read);
                        shaDigest.update(buffer, 0, read);
                        downloadedBytes += read;

                        long now = System.currentTimeMillis();
                        int pct = computePercent(downloadedBytes, totalBytes);
                        if (now - lastEmitAt >= PROGRESS_THROTTLE_MS || (pct >= 0 && pct != lastPercent && pct == 100)) {
                            lastEmitAt = now;
                            lastPercent = pct;
                            emit(listener, "downloading", downloadedBytes, totalBytes, pct, "");
                        }
                    }
                    out.flush();
                }
            } catch (IOException ex) {
                deleteQuietly(partFile);
                if (cancelled.get() || call.isCanceled()) {
                    emit(listener, "cancelled", downloadedBytes, totalBytes, computePercent(downloadedBytes, totalBytes), "已取消下载");
                    return new DownloadOutcome("cancelled", null, "", downloadedBytes);
                }
                throw ex;
            }

            if (downloadedBytes <= 0L) {
                deleteQuietly(partFile);
                throw new IOException("下载的安装包为空，请稍后重试。");
            }

            long finalSize = totalBytes > 0 ? totalBytes : downloadedBytes;
            emit(listener, "verifying", downloadedBytes, finalSize, 100, "正在校验安装包完整性…");

            String actualSha = bytesToHex(shaDigest.digest());
            if (!normalizedExpected.isEmpty() && !normalizedExpected.equalsIgnoreCase(actualSha)) {
                deleteQuietly(partFile);
                throw new IOException("安装包校验失败（SHA-256 不匹配），文件可能已损坏，请重试。");
            }

            if (!isValidApkArchive(partFile)) {
                deleteQuietly(partFile);
                throw new IOException("下载的文件不是有效的 Android APK 安装包，请检查更新链接。");
            }

            if (targetFile.exists() && !targetFile.delete()) {
                deleteQuietly(partFile);
                throw new IOException("无法替换旧的缓存安装包。");
            }
            if (!partFile.renameTo(targetFile)) {
                deleteQuietly(partFile);
                throw new IOException("保存下载的安装包失败。");
            }
            partFile = null;

            cleanupOtherUpdates(updatesDir, targetFile.getName());
            pendingApkFile = targetFile;
            pendingSha256 = actualSha;
            pendingVersionCode = versionCode;

            emit(listener, "ready", downloadedBytes, finalSize, 100, "安装包校验通过");
            return new DownloadOutcome("ready", targetFile, actualSha, downloadedBytes);
        } finally {
            if (partFile != null && partFile.exists()) {
                deleteQuietly(partFile);
            }
            activeCall.set(null);
            downloading.set(false);
        }
    }

    public void launchApkInstaller(Activity activity, File apkFile) throws IOException {
        if (activity == null) {
            throw new IOException("应用页面不可用，无法拉起安装器。");
        }
        if (apkFile == null || !apkFile.isFile() || apkFile.length() == 0) {
            throw new IOException("安装包文件不存在，请重新下载。");
        }
        Uri contentUri = FileProvider.getUriForFile(
            appContext,
            appContext.getPackageName() + ".fileprovider",
            apkFile
        );
        Intent installIntent = new Intent(Intent.ACTION_VIEW);
        installIntent.setDataAndType(contentUri, "application/vnd.android.package-archive");
        installIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        installIntent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION);
        activity.startActivity(installIntent);
    }

    private File ensureUpdatesDir() throws IOException {
        File dir = new File(appContext.getCacheDir(), UPDATES_SUBDIR);
        if (!dir.exists() && !dir.mkdirs()) {
            throw new IOException("无法创建更新缓存目录。");
        }
        return dir;
    }

    private static void cleanupOtherUpdates(File updatesDir, String keepName) {
        File[] files = updatesDir.listFiles();
        if (files == null) return;
        for (File child : files) {
            if (child.isFile() && !child.getName().equals(keepName)) {
                deleteQuietly(child);
            }
        }
    }

    private static boolean isValidApkArchive(File file) {
        try (ZipFile zip = new ZipFile(file)) {
            return zip.getEntry("AndroidManifest.xml") != null;
        } catch (Exception ex) {
            return false;
        }
    }

    private static String computeFileSha256(File file) throws IOException {
        MessageDigest digest = createSha256Digest();
        try (InputStream in = new FileInputStream(file)) {
            byte[] buf = new byte[32 * 1024];
            int r;
            while ((r = in.read(buf)) != -1) {
                digest.update(buf, 0, r);
            }
        }
        return bytesToHex(digest.digest());
    }

    private static MessageDigest createSha256Digest() throws IOException {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException ex) {
            throw new IOException("设备不支持 SHA-256 校验。", ex);
        }
    }

    private static String bytesToHex(byte[] bytes) {
        StringBuilder sb = new StringBuilder(bytes.length * 2);
        for (byte b : bytes) {
            sb.append(String.format(Locale.US, "%02x", b & 0xff));
        }
        return sb.toString();
    }

    private static int computePercent(long downloaded, long total) {
        if (total <= 0L) return -1;
        long pct = (downloaded * 100L) / total;
        return (int) Math.max(0L, Math.min(100L, pct));
    }

    private static String sanitizeApkFileName(String rawName, long versionCode) {
        String fallback = "dreamina-studio-update-b" + Math.max(0L, versionCode) + ".apk";
        if (rawName == null || rawName.trim().isEmpty()) {
            return fallback;
        }
        String cleaned = rawName.trim().replaceAll("[^A-Za-z0-9._-]+", "_");
        while (cleaned.startsWith(".")) {
            cleaned = cleaned.substring(1);
        }
        if (cleaned.isEmpty()) {
            return fallback;
        }
        if (!cleaned.toLowerCase(Locale.US).endsWith(".apk")) {
            cleaned = cleaned + ".apk";
        }
        if (cleaned.length() > 120) {
            cleaned = cleaned.substring(cleaned.length() - 120);
        }
        return cleaned;
    }

    private static void emit(
        ProgressListener listener,
        String status,
        long downloadedBytes,
        long totalBytes,
        int percent,
        String message
    ) {
        if (listener != null) {
            listener.onProgress(status, downloadedBytes, totalBytes, percent, message);
        }
    }

    private static void deleteQuietly(File file) {
        if (file != null && file.exists()) {
            //noinspection ResultOfMethodCallIgnored
            file.delete();
        }
    }
}
