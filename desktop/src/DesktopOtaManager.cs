using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DreaminaStudio.Desktop
{
    /// <summary>
    /// Manages crash-safe Over-The-Air (OTA) Web bundle updates for LocalProxyServer.
    /// Mirrors Android's OtaBundleManager lifecycle:
    /// 1. Background download & SHA-256 verification + Zip Slip / zip-bomb guarded extraction.
    /// 2. Marked pending until user clicks "立即刷新" or activates automatically on next cold launch.
    /// 3. Crash watchdog: if a newly activated OTA bundle fails to confirm across 2 launches,
    ///    PrepareOnStartup rolls back automatically to the last confirmed version or embedded assets.
    /// 4. Native EXE upgrade reset: when BuildVersion.VersionCode changes, old OTA bundles are purged.
    /// </summary>
    internal sealed class DesktopOtaManager
    {
        private const int MaxZipEntries = 2000;
        private const long MaxUnzippedBytes = 120L * 1024L * 1024L;
        private const int MaxUnconfirmedBoots = 2;

        private readonly ServerConfigStore _settings;
        private int _nativeVersion;
        private string _routeId;
        private bool _storageUnavailable;
        private string _appDataRoot;
        private string _bundlesDir;
        private string _tmpDir;
        private string _statePath;
        private readonly object _stateLock = new object();
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer();
        private volatile object _download;

        private volatile int _activeVersion;
        private volatile string _activeLabel = "";
        private volatile string _activeDir;
        private volatile string _activeDirFull;

        private sealed class OtaState
        {
            public int NativeVersionCode;
            public int ActiveVersion;
            public string ActiveLabel;
            public string ActiveSha;
            public int ConfirmedVersion;
            public string ConfirmedLabel;
            public string ConfirmedSha;
            public int PendingVersion;
            public string PendingLabel;
            public string PendingSha;
            public int BootAttempts;
        }

        public DesktopOtaManager(ServerConfigStore settings)
        {
            _settings = settings;
            _settings.ServerChanged += SelectServer;
        }

        public void RequireRoute(string documentRoute, string requestRoute)
        {
            lock (_stateLock)
            {
                if (documentRoute != _routeId || (!string.IsNullOrEmpty(requestRoute) && requestRoute != _routeId))
                    throw new InvalidOperationException("服务器已切换，请重新检查热更新。");
            }
        }

        public int ActiveVersion
        {
            get { lock (_stateLock) return HasActiveBundleLocked() ? _activeVersion : 0; }
        }

        public string ActiveLabel
        {
            get { return _activeLabel ?? ""; }
        }

        public string ActiveDir
        {
            get { return _activeDir; }
        }

        public int PendingVersion
        {
            get
            {
                lock (_stateLock)
                {
                    if (_storageUnavailable) return 0;
                    OtaState st = LoadStateLocked();
                    return st.PendingVersion > 0 && HasValidBundle(st.PendingVersion) ? st.PendingVersion : 0;
                }
            }
        }

        public string PendingLabel
        {
            get
            {
                lock (_stateLock)
                {
                    if (_storageUnavailable) return "";
                    OtaState st = LoadStateLocked();
                    if (st.PendingVersion > 0 && HasValidBundle(st.PendingVersion))
                    {
                        return st.PendingLabel ?? "";
                    }
                    return "";
                }
            }
        }

        public void PrepareOnStartup(int currentNativeVersionCode)
        {
            _nativeVersion = currentNativeVersionCode;
            SelectServer(_settings.GetSnapshot());
        }

        private void SelectServer(DesktopConfig config)
        {
            lock (_stateLock)
            {
                // Backend version numbers are local to that server and API prefix.
                // Legacy root-level bundles lack an owner; leave them untouched and boot embedded assets.
                string key = config.ServerUrl + "\n" + config.ApiPrefix;
                using (var sha = SHA256.Create())
                    _appDataRoot = Path.Combine(_settings.GetAppDataRoot(), "ota", BytesToHex(sha.ComputeHash(Encoding.UTF8.GetBytes(key))));
                _bundlesDir = Path.Combine(_appDataRoot, "ota_bundles");
                _tmpDir = Path.Combine(_appDataRoot, "ota_tmp");
                _statePath = Path.Combine(_appDataRoot, "ota_state.json");
                _routeId = config.RouteId;
                _download = null;
                _activeVersion = 0;
                _activeLabel = "";
                _activeDir = _activeDirFull = null;
                // Configuration is already committed. Cache I/O failures must leave this
                // server on the embedded UI, never fail the switch or load the old UI.
                _storageUnavailable = false;
                try { RestoreSelectedBundleLocked(); }
                catch (IOException) { _storageUnavailable = true; }
                catch (UnauthorizedAccessException) { _storageUnavailable = true; }
            }
        }

        private void RestoreSelectedBundleLocked()
        {
            OtaState st = LoadStateLocked();
            if (st.NativeVersionCode != _nativeVersion)
            {
                ResetLocked(st, _nativeVersion);
                return;
            }

            if (st.PendingVersion > 0 && HasValidBundle(st.PendingVersion))
            {
                st.ActiveVersion = st.PendingVersion;
                st.ActiveLabel = st.PendingLabel ?? "";
                st.ActiveSha = st.PendingSha ?? "";
                st.PendingVersion = 0;
                st.PendingLabel = "";
                st.PendingSha = "";
                st.BootAttempts = 1;
                SaveStateLocked(st);
            }
            else if (st.ActiveVersion > 0 && st.ActiveVersion != st.ConfirmedVersion)
            {
                st.BootAttempts += 1;
                if (st.BootAttempts > MaxUnconfirmedBoots)
                {
                    if (st.ConfirmedVersion > 0 && HasValidBundle(st.ConfirmedVersion))
                    {
                        st.ActiveVersion = st.ConfirmedVersion;
                        st.ActiveLabel = st.ConfirmedLabel ?? "";
                        st.ActiveSha = st.ConfirmedSha ?? "";
                        st.BootAttempts = 0;
                    }
                    else
                    {
                        st.ActiveVersion = 0;
                        st.ActiveLabel = "";
                        st.ActiveSha = "";
                        st.BootAttempts = 0;
                    }
                }
                SaveStateLocked(st);
            }

            if (st.ActiveVersion > 0 && !HasValidBundle(st.ActiveVersion))
            {
                st.ActiveVersion = 0;
                st.ActiveLabel = "";
                st.ActiveSha = "";
                st.BootAttempts = 0;
                SaveStateLocked(st);
            }

            SyncRuntimeFieldsLocked(st);
            PruneUnusedBundlesLocked(st);
        }

        public byte[] TryReadStaticFile(string lookupPath)
        {
            return TryReadStaticFile(lookupPath, File.ReadAllBytes);
        }

        internal byte[] TryReadStaticFile(string lookupPath, Func<string, byte[]> readBytes)
        {
            string dir, dirFull, route;
            lock (_stateLock) { dir = _activeDir; dirFull = _activeDirFull; route = _routeId; }
            if (string.IsNullOrEmpty(dir) || string.IsNullOrEmpty(dirFull) || string.IsNullOrEmpty(lookupPath))
            {
                return null;
            }

            try
            {
                string rel = lookupPath.TrimStart('/').Replace('/', Path.DirectorySeparatorChar);
                if (string.IsNullOrEmpty(rel))
                {
                    rel = "index.html";
                }
                string candidate = Path.GetFullPath(Path.Combine(dir, rel));
                string expectedPrefix = dirFull.EndsWith(Path.DirectorySeparatorChar.ToString(), StringComparison.Ordinal)
                    ? dirFull
                    : dirFull + Path.DirectorySeparatorChar;
                if (!candidate.StartsWith(expectedPrefix, StringComparison.OrdinalIgnoreCase))
                {
                    return null;
                }
                if (!File.Exists(candidate))
                {
                    return null;
                }
                byte[] data = readBytes(candidate);
                lock (_stateLock)
                {
                    // File I/O is deliberately outside the lock. Discard stale results
                    // even after switching back to the same service and directory.
                    if (_routeId != route || !ReferenceEquals(_activeDir, dir) || !HasActiveBundleLocked())
                        return null;
                    return data;
                }
            }
            catch
            {
                return null;
            }
        }

        public async Task<Dictionary<string, object>> DownloadAndStageAsync(
            string resolvedUrl,
            int bundleVersion,
            string label,
            string expectedSha256,
            HttpClient httpClient,
            Action<Dictionary<string, object>> emitProgress)
        {
            if (bundleVersion <= 0)
            {
                throw new InvalidOperationException("热更新版本号无效。");
            }
            if (string.IsNullOrEmpty(resolvedUrl))
            {
                throw new InvalidOperationException("热更新包下载地址为空。");
            }

            string safeLabel = string.IsNullOrWhiteSpace(label) ? ("热更 #" + bundleVersion) : label.Trim();
            string normalizedExpected = string.IsNullOrWhiteSpace(expectedSha256)
                ? ""
                : expectedSha256.Trim().ToLowerInvariant();

            object attempt = new object();
            string tmpDir;
            lock (_stateLock)
            {
                OtaState st = LoadStateLocked();
                if (ActiveVersion == bundleVersion)
                {
                    if (normalizedExpected.Length > 0 && !string.Equals(normalizedExpected, st.ActiveSha, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidOperationException("热更新版本号与已启用的内容冲突，请重新检查更新。");
                    return new Dictionary<string, object>
                    {
                        { "status", "ready" },
                        { "bundleVersion", bundleVersion },
                        { "label", _activeLabel ?? safeLabel },
                        { "sha256", st.ActiveSha ?? "" },
                    };
                }
                if (st.PendingVersion == bundleVersion && HasValidBundle(bundleVersion))
                {
                    string existingSha = st.PendingSha ?? "";
                    if (string.IsNullOrEmpty(normalizedExpected) ||
                        string.Equals(normalizedExpected, existingSha, StringComparison.OrdinalIgnoreCase))
                    {
                        Emit(emitProgress, "ready", 0L, 0L, 100, "热更新已就绪");
                        return new Dictionary<string, object>
                        {
                            { "status", "ready" },
                            { "bundleVersion", bundleVersion },
                            { "label", string.IsNullOrEmpty(st.PendingLabel) ? safeLabel : st.PendingLabel },
                            { "sha256", existingSha },
                        };
                    }
                }
                if (_download != null)
                    throw new InvalidOperationException("热更新正在下载中，请稍候。");
                _download = attempt;
                tmpDir = _tmpDir;
            }

            var progress = emitProgress;
            emitProgress = value => { if (progress != null && _download == attempt) progress(value); };
            string transfer = Guid.NewGuid().ToString("N");
            string partZip = null;
            string stagingDir = null;
            try
            {
                Directory.CreateDirectory(tmpDir);
                partZip = Path.Combine(tmpDir, transfer + ".zip.part");

                Emit(emitProgress, "downloading", 0L, -1L, 0, "正在后台下载热更新…");

                string computedSha;
                long downloaded = 0L;
                long total = -1L;

                using (var resp = await httpClient.GetAsync(resolvedUrl, HttpCompletionOption.ResponseHeadersRead).ConfigureAwait(false))
                {
                    if (!resp.IsSuccessStatusCode)
                    {
                        throw new InvalidOperationException("热更新下载失败（HTTP " + (int)resp.StatusCode + "）");
                    }
                    if (resp.Content == null)
                    {
                        throw new InvalidOperationException("热更新响应为空。");
                    }
                    if (resp.Content.Headers.ContentLength.HasValue)
                    {
                        total = resp.Content.Headers.ContentLength.Value;
                    }

                    using (var sha = SHA256.Create())
                    using (Stream src = await resp.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    using (FileStream dst = File.Create(partZip))
                    {
                        byte[] buf = new byte[32 * 1024];
                        long lastEmitMs = 0L;
                        var sw = Stopwatch.StartNew();
                        while (true)
                        {
                            int n = await src.ReadAsync(buf, 0, buf.Length).ConfigureAwait(false);
                            if (n <= 0) break;
                            await dst.WriteAsync(buf, 0, n).ConfigureAwait(false);
                            sha.TransformBlock(buf, 0, n, null, 0);
                            downloaded += n;

                            long nowMs = sw.ElapsedMilliseconds;
                            if (nowMs - lastEmitMs >= 150L)
                            {
                                lastEmitMs = nowMs;
                                int pct = total > 0 ? (int)Math.Min(100L, (downloaded * 100L) / total) : -1;
                                Emit(emitProgress, "downloading", downloaded, total, pct, "");
                            }
                        }
                        await dst.FlushAsync().ConfigureAwait(false);
                        sha.TransformFinalBlock(new byte[0], 0, 0);
                        computedSha = BytesToHex(sha.Hash);
                    }
                }

                Emit(emitProgress, "verifying", downloaded, downloaded, 100, "正在校验热更新完整性…");
                if (!string.IsNullOrEmpty(normalizedExpected) &&
                    !string.Equals(computedSha, normalizedExpected, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidOperationException("热更新包 SHA-256 校验失败，已自动丢弃。");
                }

                Emit(emitProgress, "extracting", downloaded, downloaded, 100, "正在准备热更新资源…");
                stagingDir = Path.Combine(tmpDir, transfer);
                SafeDeleteDirectory(stagingDir);
                Directory.CreateDirectory(stagingDir);

                ExtractZipSafe(partZip, stagingDir);

                lock (_stateLock)
                {
                    if (_download != attempt)
                        throw new InvalidOperationException("服务器已切换或热更新已重置，请重新检查更新。");
                    // Never replace a usable package, including a watchdog fallback.
                    // A damaged registered directory can only be repaired with its original bytes.
                    // ApplyPendingNow may have changed these roles while the download ran.
                    OtaState st = LoadStateLocked();
                    if (st.NativeVersionCode != _nativeVersion || HasValidBundle(bundleVersion) ||
                        (st.ActiveVersion == bundleVersion && st.ActiveSha != computedSha) ||
                        (st.PendingVersion == bundleVersion && st.PendingSha != computedSha) ||
                        (st.ConfirmedVersion == bundleVersion && st.ConfirmedSha != computedSha))
                        throw new InvalidOperationException("热更新版本与已有内容冲突，请重新检查更新。");
                    Directory.CreateDirectory(_bundlesDir);
                    string finalDir = GetBundleDir(bundleVersion);
                    string previous = Directory.Exists(finalDir) ? stagingDir + ".previous" : null;
                    if (previous != null) Directory.Move(finalDir, previous);
                    try
                    {
                        Directory.Move(stagingDir, finalDir);
                        stagingDir = null;
                        st.PendingVersion = bundleVersion;
                        st.PendingLabel = safeLabel;
                        st.PendingSha = computedSha;
                        SaveStateLocked(st);
                    }
                    catch
                    {
                        if (stagingDir == null) SafeDeleteDirectory(finalDir);
                        if (previous != null) Directory.Move(previous, finalDir);
                        throw;
                    }
                    if (previous != null) SafeDeleteDirectory(previous);
                    PruneUnusedBundlesLocked(st);
                }

                Emit(emitProgress, "ready", downloaded, downloaded, 100, "新版本已就绪，可随时刷新应用");
                return new Dictionary<string, object>
                {
                    { "status", "ready" },
                    { "bundleVersion", bundleVersion },
                    { "label", safeLabel },
                    { "sha256", computedSha },
                };
            }
            finally
            {
                SafeDeleteFile(partZip);
                if (!string.IsNullOrEmpty(stagingDir))
                {
                    SafeDeleteDirectory(stagingDir);
                }
                lock (_stateLock) { if (_download == attempt) _download = null; }
            }
        }

        public int ApplyPendingNow()
        {
            lock (_stateLock)
            {
                OtaState st = LoadStateLocked();
                if (st.PendingVersion > 0 && HasValidBundle(st.PendingVersion))
                {
                    st.ActiveVersion = st.PendingVersion;
                    st.ActiveLabel = st.PendingLabel ?? "";
                    st.ActiveSha = st.PendingSha ?? "";
                    st.PendingVersion = 0;
                    st.PendingLabel = "";
                    st.PendingSha = "";
                    st.BootAttempts = 1;
                    SaveStateLocked(st);
                    SyncRuntimeFieldsLocked(st);
                    PruneUnusedBundlesLocked(st);
                    return st.ActiveVersion;
                }
                return ActiveVersion;
            }
        }

        public Dictionary<string, object> ConfirmActive()
        {
            lock (_stateLock)
            {
                OtaState st = LoadStateLocked();
                int active = st.ActiveVersion;
                if (active <= 0 || active != ActiveVersion)
                {
                    return new Dictionary<string, object>
                    {
                        { "confirmed", active <= 0 },
                        { "webVersion", 0 },
                    };
                }
                if (st.ConfirmedVersion != active || st.BootAttempts != 0)
                {
                    st.ConfirmedVersion = active;
                    st.ConfirmedLabel = st.ActiveLabel ?? "";
                    st.ConfirmedSha = st.ActiveSha ?? "";
                    st.BootAttempts = 0;
                    SaveStateLocked(st);
                    PruneUnusedBundlesLocked(st);
                }
                return new Dictionary<string, object>
                {
                    { "confirmed", true },
                    { "webVersion", active },
                };
            }
        }

        public void ResetToBundled(int currentNativeVersionCode)
        {
            lock (_stateLock)
            {
                OtaState st = LoadStateLocked();
                ResetLocked(st, currentNativeVersionCode);
            }
        }

        private void ResetLocked(OtaState st, int nativeVersionCode)
        {
            _download = null;
            st.NativeVersionCode = nativeVersionCode;
            st.ActiveVersion = 0;
            st.ActiveLabel = "";
            st.ActiveSha = "";
            st.ConfirmedVersion = 0;
            st.ConfirmedLabel = "";
            st.ConfirmedSha = "";
            st.PendingVersion = 0;
            st.PendingLabel = "";
            st.PendingSha = "";
            st.BootAttempts = 0;
            SaveStateLocked(st);

            _activeVersion = 0;
            _activeLabel = "";
            _activeDir = null;
            _activeDirFull = null;

            SafeDeleteDirectory(_bundlesDir);
            SafeDeleteDirectory(_tmpDir);
        }

        private void SyncRuntimeFieldsLocked(OtaState st)
        {
            int active = st.ActiveVersion;
            if (active > 0 && HasValidBundle(active))
            {
                string dir = GetBundleDir(active);
                _activeVersion = active;
                _activeLabel = st.ActiveLabel ?? "";
                _activeDir = dir;
                _activeDirFull = Path.GetFullPath(dir);
            }
            else
            {
                _activeVersion = 0;
                _activeLabel = "";
                _activeDir = null;
                _activeDirFull = null;
            }
        }

        private void PruneUnusedBundlesLocked(OtaState st)
        {
            try
            {
                if (!Directory.Exists(_bundlesDir)) return;
                var keep = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                if (st.ActiveVersion > 0) keep.Add("v" + st.ActiveVersion);
                if (st.ConfirmedVersion > 0) keep.Add("v" + st.ConfirmedVersion);
                if (st.PendingVersion > 0) keep.Add("v" + st.PendingVersion);
                foreach (string sub in Directory.GetDirectories(_bundlesDir))
                {
                    string name = Path.GetFileName(sub);
                    if (!keep.Contains(name))
                    {
                        SafeDeleteDirectory(sub);
                    }
                }
            }
            catch { }
        }

        private bool HasActiveBundleLocked()
        {
            if (_activeVersion <= 0) return false;
            if (HasValidBundle(_activeVersion)) return true;
            _activeVersion = 0;
            _activeLabel = "";
            _activeDir = _activeDirFull = null;
            return false;
        }

        private bool HasValidBundle(int version)
        {
            return version > 0 && HasIndex(GetBundleDir(version));
        }

        private static bool HasIndex(string directory)
        {
            var index = new FileInfo(Path.Combine(directory, "index.html"));
            return index.Exists && index.Length > 0;
        }

        private string GetBundleDir(int version)
        {
            return Path.Combine(_bundlesDir, "v" + version);
        }

        private static void ExtractZipSafe(string zipPath, string stageDir)
        {
            string stageFull = Path.GetFullPath(stageDir);
            string expectedPrefix = stageFull.EndsWith(Path.DirectorySeparatorChar.ToString(), StringComparison.Ordinal)
                ? stageFull
                : stageFull + Path.DirectorySeparatorChar;

            int entryCount = 0;
            long totalBytes = 0L;

            using (var archive = ZipFile.OpenRead(zipPath))
            {
                foreach (ZipArchiveEntry entry in archive.Entries)
                {
                    entryCount += 1;
                    if (entryCount > MaxZipEntries)
                    {
                        throw new InvalidOperationException("热更新包文件数量异常，已中止解压。");
                    }

                    string rel = (entry.FullName ?? "").Replace('/', Path.DirectorySeparatorChar);
                    if (string.IsNullOrEmpty(rel)) continue;

                    string targetPath = Path.GetFullPath(Path.Combine(stageFull, rel));
                    if (!targetPath.StartsWith(expectedPrefix, StringComparison.OrdinalIgnoreCase) &&
                        !string.Equals(targetPath, stageFull, StringComparison.OrdinalIgnoreCase))
                    {
                        throw new InvalidOperationException("检测到非法热更新压缩路径：" + entry.FullName);
                    }

                    if (string.IsNullOrEmpty(entry.Name))
                    {
                        Directory.CreateDirectory(targetPath);
                        continue;
                    }

                    string parent = Path.GetDirectoryName(targetPath);
                    if (!string.IsNullOrEmpty(parent))
                    {
                        Directory.CreateDirectory(parent);
                    }

                    using (Stream entryStream = entry.Open())
                    using (FileStream outStream = File.Create(targetPath))
                    {
                        byte[] buf = new byte[16 * 1024];
                        while (true)
                        {
                            int n = entryStream.Read(buf, 0, buf.Length);
                            if (n <= 0) break;
                            totalBytes += n;
                            if (totalBytes > MaxUnzippedBytes)
                            {
                                throw new InvalidOperationException("热更新包解压体积超出安全上限，已中止。");
                            }
                            outStream.Write(buf, 0, n);
                        }
                    }
                }
            }

            if (!HasIndex(stageFull))
            {
                throw new InvalidOperationException("热更新包缺少 index.html，已中止应用。");
            }
        }

        private OtaState LoadStateLocked()
        {
            if (_storageUnavailable)
                throw new InvalidOperationException("热更新缓存暂时不可用，请检查存储权限和剩余空间后重启客户端。");
            try
            {
                if (!File.Exists(_statePath))
                {
                    return new OtaState();
                }
                string raw = File.ReadAllText(_statePath, Encoding.UTF8);
                var map = _json.Deserialize<Dictionary<string, object>>(raw);
                var st = new OtaState();
                if (map != null)
                {
                    if (map.ContainsKey("nativeVersionCode")) st.NativeVersionCode = Convert.ToInt32(map["nativeVersionCode"]);
                    if (map.ContainsKey("activeVersion")) st.ActiveVersion = Convert.ToInt32(map["activeVersion"]);
                    if (map.ContainsKey("activeLabel") && map["activeLabel"] is string) st.ActiveLabel = (string)map["activeLabel"];
                    if (map.ContainsKey("activeSha") && map["activeSha"] is string) st.ActiveSha = (string)map["activeSha"];
                    if (map.ContainsKey("confirmedVersion")) st.ConfirmedVersion = Convert.ToInt32(map["confirmedVersion"]);
                    if (map.ContainsKey("confirmedLabel") && map["confirmedLabel"] is string) st.ConfirmedLabel = (string)map["confirmedLabel"];
                    if (map.ContainsKey("confirmedSha") && map["confirmedSha"] is string) st.ConfirmedSha = (string)map["confirmedSha"];
                    if (map.ContainsKey("pendingVersion")) st.PendingVersion = Convert.ToInt32(map["pendingVersion"]);
                    if (map.ContainsKey("pendingLabel") && map["pendingLabel"] is string) st.PendingLabel = (string)map["pendingLabel"];
                    if (map.ContainsKey("pendingSha") && map["pendingSha"] is string) st.PendingSha = (string)map["pendingSha"];
                    if (map.ContainsKey("bootAttempts")) st.BootAttempts = Convert.ToInt32(map["bootAttempts"]);
                }
                return st;
            }
            catch
            {
                return new OtaState();
            }
        }

        private void SaveStateLocked(OtaState st)
        {
            Directory.CreateDirectory(_appDataRoot);
            var map = new Dictionary<string, object>
            {
                { "nativeVersionCode", st.NativeVersionCode },
                { "activeVersion", st.ActiveVersion },
                { "activeLabel", st.ActiveLabel ?? "" },
                { "activeSha", st.ActiveSha ?? "" },
                { "confirmedVersion", st.ConfirmedVersion },
                { "confirmedLabel", st.ConfirmedLabel ?? "" },
                { "confirmedSha", st.ConfirmedSha ?? "" },
                { "pendingVersion", st.PendingVersion },
                { "pendingLabel", st.PendingLabel ?? "" },
                { "pendingSha", st.PendingSha ?? "" },
                { "bootAttempts", st.BootAttempts },
            };
            string tempPath = _statePath + ".tmp";
            try
            {
                File.WriteAllText(tempPath, _json.Serialize(map), Encoding.UTF8);
                if (File.Exists(_statePath)) File.Replace(tempPath, _statePath, null);
                else File.Move(tempPath, _statePath);
            }
            finally
            {
                SafeDeleteFile(tempPath);
            }
        }

        private static void Emit(Action<Dictionary<string, object>> emit, string status, long downloaded, long total, int percent, string message)
        {
            if (emit == null) return;
            emit(new Dictionary<string, object>
            {
                { "status", status },
                { "downloadedBytes", downloaded },
                { "totalBytes", total },
                { "percent", percent },
                { "message", message ?? "" },
            });
        }

        private static string BytesToHex(byte[] bytes)
        {
            if (bytes == null) return "";
            var sb = new StringBuilder(bytes.Length * 2);
            foreach (byte b in bytes)
            {
                sb.Append(b.ToString("x2"));
            }
            return sb.ToString();
        }

        private static void SafeDeleteFile(string path)
        {
            if (string.IsNullOrEmpty(path)) return;
            try
            {
                if (File.Exists(path)) File.Delete(path);
            }
            catch { }
        }

        private static void SafeDeleteDirectory(string path)
        {
            if (string.IsNullOrEmpty(path)) return;
            try
            {
                if (Directory.Exists(path)) Directory.Delete(path, true);
            }
            catch { }
        }
    }
}
