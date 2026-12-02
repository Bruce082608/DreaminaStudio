package xyz.dreaminastudio.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.os.Build;
import android.util.Log;
import java.io.BufferedInputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.zip.ZipEntry;
import java.util.zip.ZipInputStream;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * Manages crash-safe Over-The-Air (OTA) Web bundle updates for LocalProxyServer.
 *
 * Lifecycle:
 * 1. Background download & SHA-256 verification into filesDir/ota_bundles/v{N}/ (Zip Slip & zip-bomb guarded).
 * 2. Marked as pending: user can tap "立即刷新" immediately, or it activates automatically on next cold start.
 * 3. Crash watchdog: if a newly activated OTA bundle fails to call confirmActiveOta() across 2 launches,
 *    prepareOnStartup() automatically rolls back to the last confirmed version (or APK built-in assets).
 * 4. Native APK upgrade reset: when the installed APK versionCode changes, stale OTA bundles are purged so
 *    the newer APK's fresh assets/public are immediately used.
 */
public final class OtaBundleManager {

    private static final String TAG = "DreaminaOTA";
    private static final String PREFS_NAME = "dreamina_ota_state";
    private static final String BUNDLES_DIR_NAME = "ota_bundles";
    private static final String TMP_DIR_NAME = "ota_tmp";

    private static final String KEY_NATIVE_VERSION_CODE = "native_version_code";
    private static final String KEY_ACTIVE_VERSION = "active_version";
    private static final String KEY_ACTIVE_LABEL = "active_label";
    private static final String KEY_ACTIVE_SHA = "active_sha";
    private static final String KEY_CONFIRMED_VERSION = "confirmed_version";
    private static final String KEY_CONFIRMED_LABEL = "confirmed_label";
    private static final String KEY_PENDING_VERSION = "pending_version";
    private static final String KEY_PENDING_LABEL = "pending_label";
    private static final String KEY_PENDING_SHA = "pending_sha";
    private static final String KEY_BOOT_ATTEMPTS = "boot_attempts";

    private static final int MAX_ZIP_ENTRIES = 2000;
    private static final long MAX_UNZIPPED_BYTES = 120L * 1024L * 1024L;
    private static final int MAX_UNCONFIRMED_BOOTS = 2;

    private static volatile OtaBundleManager instance;

    public interface ProgressListener {
        void onProgress(String status, long downloadedBytes, long totalBytes, int percent, String message);
    }

    public static final class StageResult {
        public final int bundleVersion;
        public final String label;
        public final String sha256;
        public final long downloadedBytes;

        StageResult(int bundleVersion, String label, String sha256, long downloadedBytes) {
            this.bundleVersion = bundleVersion;
            this.label = label;
            this.sha256 = sha256;
            this.downloadedBytes = downloadedBytes;
        }
    }

    private final Context appContext;
    private final SharedPreferences prefs;
    private final AtomicBoolean downloading = new AtomicBoolean(false);
    private final Object stateLock = new Object();

    private volatile int activeVersion = 0;
    private volatile String activeLabel = "";
    private volatile File activeDir = null;

    private OtaBundleManager(Context context) {
        this.appContext = context.getApplicationContext();
        this.prefs = this.appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE);
    }

    public static OtaBundleManager getInstance(Context context) {
        if (instance == null) {
            synchronized (OtaBundleManager.class) {
                if (instance == null) {
                    instance = new OtaBundleManager(context);
                }
            }
        }
        return instance;
    }

    public void prepareOnStartup() {
        synchronized (stateLock) {
            long apkVersionCode = readInstalledVersionCode();
            long storedNativeCode = prefs.getLong(KEY_NATIVE_VERSION_CODE, -1L);

            if (storedNativeCode != apkVersionCode) {
                Log.i(TAG, "APK versionCode changed (" + storedNativeCode + " -> " + apkVersionCode + "), resetting OTA bundles");
                resetLocked(apkVersionCode);
                return;
            }

            int pending = prefs.getInt(KEY_PENDING_VERSION, 0);
            int active = prefs.getInt(KEY_ACTIVE_VERSION, 0);
            int confirmed = prefs.getInt(KEY_CONFIRMED_VERSION, 0);
            int bootAttempts = prefs.getInt(KEY_BOOT_ATTEMPTS, 0);

            if (pending > 0 && hasValidBundle(pending)) {
                String pendingLabel = prefs.getString(KEY_PENDING_LABEL, "");
                String pendingSha = prefs.getString(KEY_PENDING_SHA, "");
                prefs.edit()
                    .putInt(KEY_ACTIVE_VERSION, pending)
                    .putString(KEY_ACTIVE_LABEL, pendingLabel)
                    .putString(KEY_ACTIVE_SHA, pendingSha)
                    .putInt(KEY_PENDING_VERSION, 0)
                    .putString(KEY_PENDING_LABEL, "")
                    .putString(KEY_PENDING_SHA, "")
                    .putInt(KEY_BOOT_ATTEMPTS, 1)
                    .apply();
                active = pending;
                Log.i(TAG, "Promoted pending OTA bundle v" + pending + " on startup");
            } else if (active > 0 && active != confirmed) {
                bootAttempts += 1;
                if (bootAttempts > MAX_UNCONFIRMED_BOOTS) {
                    Log.w(TAG, "OTA bundle v" + active + " failed to confirm after " + MAX_UNCONFIRMED_BOOTS + " launches; rolling back");
                    if (confirmed > 0 && hasValidBundle(confirmed)) {
                        String confirmedLabel = prefs.getString(KEY_CONFIRMED_LABEL, "");
                        prefs.edit()
                            .putInt(KEY_ACTIVE_VERSION, confirmed)
                            .putString(KEY_ACTIVE_LABEL, confirmedLabel)
                            .putInt(KEY_BOOT_ATTEMPTS, 0)
                            .apply();
                        active = confirmed;
                    } else {
                        prefs.edit()
                            .putInt(KEY_ACTIVE_VERSION, 0)
                            .putString(KEY_ACTIVE_LABEL, "")
                            .putString(KEY_ACTIVE_SHA, "")
                            .putInt(KEY_BOOT_ATTEMPTS, 0)
                            .apply();
                        active = 0;
                    }
                } else {
                    prefs.edit().putInt(KEY_BOOT_ATTEMPTS, bootAttempts).apply();
                }
            }

            if (active > 0 && !hasValidBundle(active)) {
                Log.w(TAG, "Active OTA bundle v" + active + " missing on disk; falling back to bundled APK assets");
                prefs.edit()
                    .putInt(KEY_ACTIVE_VERSION, 0)
                    .putString(KEY_ACTIVE_LABEL, "")
                    .putString(KEY_ACTIVE_SHA, "")
                    .putInt(KEY_BOOT_ATTEMPTS, 0)
                    .apply();
                active = 0;
            }

            syncRuntimeFieldsLocked(active);
            pruneUnusedBundlesLocked();
        }
    }

    public int getActiveVersion() {
        return activeVersion;
    }

    public String getActiveLabel() {
        return activeLabel;
    }

    public int getPendingVersion() {
        synchronized (stateLock) {
            int pending = prefs.getInt(KEY_PENDING_VERSION, 0);
            return (pending > 0 && hasValidBundle(pending)) ? pending : 0;
        }
    }

    public String getPendingLabel() {
        synchronized (stateLock) {
            return getPendingVersion() > 0 ? prefs.getString(KEY_PENDING_LABEL, "") : "";
        }
    }

    public File resolveStaticFile(String relPath) {
        File root = activeDir;
        if (root == null || relPath == null || relPath.isEmpty()) {
            return null;
        }
        try {
            File candidate = new File(root, relPath);
            String rootCanonical = root.getCanonicalPath();
            String candidateCanonical = candidate.getCanonicalPath();
            if (!candidateCanonical.startsWith(rootCanonical + File.separator)) {
                return null;
            }
            return candidate.isFile() ? candidate : null;
        } catch (IOException ex) {
            return null;
        }
    }

    public StageResult downloadAndStage(
        String rawUrl,
        int bundleVersion,
        String label,
        String expectedSha256,
        ProgressListener listener
    ) throws IOException {
        if (bundleVersion <= 0) {
            throw new IOException("热更新版本号无效。");
        }
        if (rawUrl == null || rawUrl.trim().isEmpty()) {
            throw new IOException("热更新包下载地址为空。");
        }

        String safeLabel = (label == null || label.trim().isEmpty()) ? ("热更 #" + bundleVersion) : label.trim();
        String normalizedExpected = expectedSha256 == null ? "" : expectedSha256.trim().toLowerCase(Locale.US);

        // Fast path if already active or already staged cleanly.
        synchronized (stateLock) {
            if (activeVersion == bundleVersion && hasValidBundle(bundleVersion)) {
                return new StageResult(bundleVersion, activeLabel, prefs.getString(KEY_ACTIVE_SHA, ""), 0L);
            }
            if (prefs.getInt(KEY_PENDING_VERSION, 0) == bundleVersion && hasValidBundle(bundleVersion)) {
                String sha = prefs.getString(KEY_PENDING_SHA, "");
                if (normalizedExpected.isEmpty() || normalizedExpected.equalsIgnoreCase(sha)) {
                    emit(listener, "ready", 0L, 0L, 100, "热更新已就绪");
                    return new StageResult(bundleVersion, prefs.getString(KEY_PENDING_LABEL, safeLabel), sha, 0L);
                }
            }
        }

        if (!downloading.compareAndSet(false, true)) {
            throw new IOException("热更新正在下载中，请稍候。");
        }

        File partZip = null;
        File stagingDir = null;
        try {
            LocalProxyServer proxy = LocalProxyServer.getInstance(appContext);
            String resolvedUrl = proxy.resolveUpstreamUrl(rawUrl);
            if (resolvedUrl.isEmpty()) {
                throw new IOException("无法解析热更新下载地址。");
            }

            File tmpDir = new File(appContext.getCacheDir(), TMP_DIR_NAME);
            if (!tmpDir.exists() && !tmpDir.mkdirs()) {
                throw new IOException("无法创建热更新临时目录。");
            }
            partZip = new File(tmpDir, "ota-v" + bundleVersion + ".zip.part");
            deleteRecursive(partZip);

            emit(listener, "downloading", 0L, -1L, 0, "正在后台下载热更新…");

            OkHttpClient client = proxy.getDownloadClient();
            Request request = new Request.Builder().url(resolvedUrl).get().build();
            MessageDigest shaDigest = createSha256Digest();
            long downloaded = 0L;
            long total = -1L;

            try (Response response = client.newCall(request).execute()) {
                if (!response.isSuccessful()) {
                    throw new IOException("热更新下载失败（HTTP " + response.code() + "）");
                }
                ResponseBody body = response.body();
                if (body == null) {
                    throw new IOException("热更新响应为空。");
                }
                total = body.contentLength();
                long lastEmit = 0L;
                try (InputStream in = body.byteStream(); FileOutputStream out = new FileOutputStream(partZip)) {
                    byte[] buf = new byte[32 * 1024];
                    int r;
                    while ((r = in.read(buf)) != -1) {
                        out.write(buf, 0, r);
                        shaDigest.update(buf, 0, r);
                        downloaded += r;
                        long now = System.currentTimeMillis();
                        if (now - lastEmit >= 150L) {
                            lastEmit = now;
                            int pct = total > 0 ? (int) Math.min(100L, (downloaded * 100L) / total) : -1;
                            emit(listener, "downloading", downloaded, total, pct, "");
                        }
                    }
                    out.flush();
                }
            }

            if (downloaded <= 0L) {
                throw new IOException("下载的热更新包为空。");
            }

            emit(listener, "verifying", downloaded, total > 0 ? total : downloaded, 100, "正在校验并解压热更新…");

            String actualSha = bytesToHex(shaDigest.digest());
            if (!normalizedExpected.isEmpty() && !normalizedExpected.equalsIgnoreCase(actualSha)) {
                throw new IOException("热更新包 SHA-256 校验失败，已放弃应用。");
            }

            File bundlesRoot = ensureBundlesRoot();
            stagingDir = new File(bundlesRoot, ".staging_v" + bundleVersion + "_" + System.currentTimeMillis());
            deleteRecursive(stagingDir);
            if (!stagingDir.mkdirs()) {
                throw new IOException("无法创建热更新解压目录。");
            }

            extractZipSafely(partZip, stagingDir);

            File indexHtml = new File(stagingDir, "index.html");
            if (!indexHtml.isFile() || indexHtml.length() == 0L) {
                throw new IOException("热更新包缺少有效的 index.html。");
            }

            File targetDir = bundleDir(bundleVersion);
            synchronized (stateLock) {
                if (targetDir.exists()) {
                    deleteRecursive(targetDir);
                }
                if (!stagingDir.renameTo(targetDir)) {
                    throw new IOException("提交热更新目录失败。");
                }
                stagingDir = null;

                prefs.edit()
                    .putInt(KEY_PENDING_VERSION, bundleVersion)
                    .putString(KEY_PENDING_LABEL, safeLabel)
                    .putString(KEY_PENDING_SHA, actualSha)
                    .apply();
                pruneUnusedBundlesLocked();
            }

            emit(listener, "ready", downloaded, total > 0 ? total : downloaded, 100, "新版本已就绪");
            Log.i(TAG, "Staged OTA bundle v" + bundleVersion + " (" + downloaded + " bytes)");
            return new StageResult(bundleVersion, safeLabel, actualSha, downloaded);
        } finally {
            deleteRecursive(partZip);
            deleteRecursive(stagingDir);
            downloading.set(false);
        }
    }

    public boolean applyPendingOta() {
        synchronized (stateLock) {
            int pending = prefs.getInt(KEY_PENDING_VERSION, 0);
            if (pending <= 0 || !hasValidBundle(pending)) {
                return false;
            }
            String pendingLabel = prefs.getString(KEY_PENDING_LABEL, "");
            String pendingSha = prefs.getString(KEY_PENDING_SHA, "");
            prefs.edit()
                .putInt(KEY_ACTIVE_VERSION, pending)
                .putString(KEY_ACTIVE_LABEL, pendingLabel)
                .putString(KEY_ACTIVE_SHA, pendingSha)
                .putInt(KEY_PENDING_VERSION, 0)
                .putString(KEY_PENDING_LABEL, "")
                .putString(KEY_PENDING_SHA, "")
                .putInt(KEY_BOOT_ATTEMPTS, 1)
                .apply();
            syncRuntimeFieldsLocked(pending);
            pruneUnusedBundlesLocked();
            Log.i(TAG, "Activated OTA bundle v" + pending);
            return true;
        }
    }

    public int confirmActiveOta() {
        synchronized (stateLock) {
            int active = prefs.getInt(KEY_ACTIVE_VERSION, 0);
            if (active > 0) {
                String label = prefs.getString(KEY_ACTIVE_LABEL, "");
                prefs.edit()
                    .putInt(KEY_CONFIRMED_VERSION, active)
                    .putString(KEY_CONFIRMED_LABEL, label)
                    .putInt(KEY_BOOT_ATTEMPTS, 0)
                    .apply();
                pruneUnusedBundlesLocked();
                Log.i(TAG, "Confirmed OTA bundle v" + active + " booted cleanly");
            }
            return active;
        }
    }

    public void resetToBundled() {
        synchronized (stateLock) {
            resetLocked(readInstalledVersionCode());
        }
    }

    private void resetLocked(long apkVersionCode) {
        prefs.edit()
            .putLong(KEY_NATIVE_VERSION_CODE, apkVersionCode)
            .putInt(KEY_ACTIVE_VERSION, 0)
            .putString(KEY_ACTIVE_LABEL, "")
            .putString(KEY_ACTIVE_SHA, "")
            .putInt(KEY_CONFIRMED_VERSION, 0)
            .putString(KEY_CONFIRMED_LABEL, "")
            .putInt(KEY_PENDING_VERSION, 0)
            .putString(KEY_PENDING_LABEL, "")
            .putString(KEY_PENDING_SHA, "")
            .putInt(KEY_BOOT_ATTEMPTS, 0)
            .apply();
        syncRuntimeFieldsLocked(0);
        deleteRecursive(new File(appContext.getFilesDir(), BUNDLES_DIR_NAME));
    }

    private void syncRuntimeFieldsLocked(int active) {
        if (active > 0 && hasValidBundle(active)) {
            this.activeVersion = active;
            this.activeLabel = prefs.getString(KEY_ACTIVE_LABEL, "热更 #" + active);
            this.activeDir = bundleDir(active);
        } else {
            this.activeVersion = 0;
            this.activeLabel = "";
            this.activeDir = null;
        }
    }

    private void pruneUnusedBundlesLocked() {
        File root = new File(appContext.getFilesDir(), BUNDLES_DIR_NAME);
        if (!root.isDirectory()) return;
        Set<String> keep = new HashSet<>();
        int active = prefs.getInt(KEY_ACTIVE_VERSION, 0);
        int confirmed = prefs.getInt(KEY_CONFIRMED_VERSION, 0);
        int pending = prefs.getInt(KEY_PENDING_VERSION, 0);
        if (active > 0) keep.add("v" + active);
        if (confirmed > 0) keep.add("v" + confirmed);
        if (pending > 0) keep.add("v" + pending);

        File[] children = root.listFiles();
        if (children == null) return;
        for (File child : children) {
            String name = child.getName();
            if (!keep.contains(name) && !name.startsWith(".staging_")) {
                deleteRecursive(child);
            }
        }
    }

    private File ensureBundlesRoot() throws IOException {
        File root = new File(appContext.getFilesDir(), BUNDLES_DIR_NAME);
        if (!root.exists() && !root.mkdirs()) {
            throw new IOException("无法创建热更新存储目录。");
        }
        return root;
    }

    private File bundleDir(int version) {
        return new File(new File(appContext.getFilesDir(), BUNDLES_DIR_NAME), "v" + version);
    }

    private boolean hasValidBundle(int version) {
        if (version <= 0) return false;
        File dir = bundleDir(version);
        File idx = new File(dir, "index.html");
        return dir.isDirectory() && idx.isFile() && idx.length() > 0L;
    }

    private long readInstalledVersionCode() {
        try {
            PackageInfo info = appContext.getPackageManager().getPackageInfo(appContext.getPackageName(), 0);
            return Build.VERSION.SDK_INT >= Build.VERSION_CODES.P ? info.getLongVersionCode() : info.versionCode;
        } catch (Exception ex) {
            return 1L;
        }
    }

    private static void extractZipSafely(File zipFile, File destDir) throws IOException {
        String destCanonical = destDir.getCanonicalPath();
        int entryCount = 0;
        long totalUnzipped = 0L;
        byte[] buffer = new byte[16 * 1024];

        try (ZipInputStream zis = new ZipInputStream(new BufferedInputStream(new FileInputStream(zipFile)))) {
            ZipEntry entry;
            while ((entry = zis.getNextEntry()) != null) {
                entryCount += 1;
                if (entryCount > MAX_ZIP_ENTRIES) {
                    throw new IOException("热更新包文件数量异常，已拒绝解压。");
                }
                String name = entry.getName().replace('\\', '/');
                if (name.startsWith("/") || name.contains("..")) {
                    throw new IOException("热更新包包含非法路径：" + name);
                }
                File outFile = new File(destDir, name);
                String outCanonical = outFile.getCanonicalPath();
                if (!outCanonical.startsWith(destCanonical + File.separator)) {
                    throw new IOException("热更新包路径越界：" + name);
                }
                if (entry.isDirectory()) {
                    if (!outFile.exists() && !outFile.mkdirs()) {
                        throw new IOException("无法创建目录：" + name);
                    }
                } else {
                    File parent = outFile.getParentFile();
                    if (parent != null && !parent.exists() && !parent.mkdirs()) {
                        throw new IOException("无法创建父目录：" + name);
                    }
                    try (FileOutputStream fos = new FileOutputStream(outFile)) {
                        int read;
                        while ((read = zis.read(buffer)) != -1) {
                            totalUnzipped += read;
                            if (totalUnzipped > MAX_UNZIPPED_BYTES) {
                                throw new IOException("热更新包解压体积超出安全限制。");
                            }
                            fos.write(buffer, 0, read);
                        }
                    }
                }
                zis.closeEntry();
            }
        }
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

    private static void emit(
        ProgressListener listener,
        String status,
        long downloaded,
        long total,
        int percent,
        String message
    ) {
        if (listener != null) {
            listener.onProgress(status, downloaded, total, percent, message);
        }
    }

    private static void deleteRecursive(File target) {
        if (target == null || !target.exists()) return;
        if (target.isDirectory()) {
            File[] children = target.listFiles();
            if (children != null) {
                for (File child : children) {
                    deleteRecursive(child);
                }
            }
        }
        //noinspection ResultOfMethodCallIgnored
        target.delete();
    }
}
