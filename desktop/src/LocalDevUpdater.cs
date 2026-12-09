using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace DreaminaStudio.Desktop
{
    /// <summary>
    /// Detects local frontend changes in a Dreamina Studio repo checkout, runs
    /// `npm run build` when source files are newer than `dist/index.html` (on
    /// manual checks), and snapshots `dist/` into memory for zero-restart hot
    /// reloading via LocalProxyServer. A staged snapshot also takes effect on the next cold start.
    /// </summary>
    internal sealed class LocalDevUpdater
    {
        private static readonly Regex ExcludedWallpaperMp4Regex = new Regex(
            "^assets/auth-wallpaper-[A-Za-z0-9_-]+\\.mp4$",
            RegexOptions.IgnoreCase | RegexOptions.CultureInvariant
        );

        private readonly object _stateLock = new object();
        private readonly SemaphoreSlim _buildLock = new SemaphoreSlim(1, 1);
        private readonly string _workspaceRoot;
        private readonly string _snapshotPath;

        private string _baseFingerprint;
        private string _activeFingerprint;
        private string _activeShortHash = "";
        private string _activeLabel = "";
        private Dictionary<string, byte[]> _pendingSnapshot;
        private string _pendingFingerprint = "";
        private string _pendingShortHash = "";
        private string _pendingLabel = "";
        private int _revision;

        public LocalDevUpdater(LocalProxyServer proxyServer, DesktopOtaManager otaManager, string appDataRoot)
        {
            _workspaceRoot = ResolveWorkspaceRoot();
            _snapshotPath = Path.Combine(appDataRoot, "local-web.zip");
            _baseFingerprint = ComputeInitialFingerprint(proxyServer, otaManager);
            _activeFingerprint = _baseFingerprint;
            if (IsAvailable)
            {
                RestoreSnapshot(proxyServer);
            }
        }

        public bool IsAvailable
        {
            get { return !string.IsNullOrEmpty(_workspaceRoot); }
        }

        public string ActiveLabel
        {
            get
            {
                lock (_stateLock)
                {
                    return _activeLabel ?? "";
                }
            }
        }

        public string ActiveShortHash
        {
            get
            {
                lock (_stateLock)
                {
                    return _activeShortHash ?? "";
                }
            }
        }

        public async Task<Dictionary<string, object>> CheckAsync(bool allowBuild)
        {
            if (string.IsNullOrEmpty(_workspaceRoot))
            {
                return new Dictionary<string, object>
                {
                    { "available", false },
                    { "hasUpdate", false },
                };
            }

            string distDir = Path.Combine(_workspaceRoot, "dist");
            string distIndex = Path.Combine(distDir, "index.html");
            bool built = false;

            if (allowBuild)
            {
                bool needsBuild = await Task.Run(() =>
                {
                    if (!File.Exists(distIndex)) return true;
                    return HasNewerSourceFiles(_workspaceRoot, distDir);
                }).ConfigureAwait(false);

                if (needsBuild)
                {
                    await RunViteBuildAsync(_workspaceRoot).ConfigureAwait(false);
                    built = true;
                }
            }

            return await Task.Run(() =>
            {
                string currentActiveFingerprint;
                string currentActiveLabel;
                string currentActiveShortHash;
                lock (_stateLock)
                {
                    currentActiveFingerprint = _activeFingerprint ?? "";
                    currentActiveLabel = _activeLabel ?? "";
                    currentActiveShortHash = _activeShortHash ?? "";
                }

                if (!File.Exists(distIndex))
                {
                    return new Dictionary<string, object>
                    {
                        { "available", true },
                        { "hasUpdate", false },
                        { "workspaceRoot", _workspaceRoot },
                        { "activeLabel", currentActiveLabel },
                        { "activeShortHash", currentActiveShortHash },
                        { "built", built },
                    };
                }

                string distFingerprint = ComputeDirectoryFingerprint(distDir);
                if (string.Equals(distFingerprint, currentActiveFingerprint, StringComparison.OrdinalIgnoreCase))
                {
                    return new Dictionary<string, object>
                    {
                        { "available", true },
                        { "hasUpdate", false },
                        { "workspaceRoot", _workspaceRoot },
                        { "activeFingerprint", currentActiveFingerprint },
                        { "activeLabel", currentActiveLabel },
                        { "activeShortHash", currentActiveShortHash },
                        { "distFingerprint", distFingerprint },
                        { "built", built },
                    };
                }

                string snapshotFingerprint;
                Dictionary<string, byte[]> snapshot = LoadDistSnapshot(distDir, out snapshotFingerprint);

                lock (_stateLock)
                {
                    if (string.Equals(snapshotFingerprint, _activeFingerprint, StringComparison.OrdinalIgnoreCase))
                    {
                        return new Dictionary<string, object>
                        {
                            { "available", true },
                            { "hasUpdate", false },
                            { "workspaceRoot", _workspaceRoot },
                            { "activeFingerprint", _activeFingerprint ?? "" },
                            { "activeLabel", _activeLabel ?? "" },
                            { "activeShortHash", _activeShortHash ?? "" },
                            { "distFingerprint", snapshotFingerprint },
                            { "built", built },
                        };
                    }

                    string shortHash = snapshotFingerprint.Substring(0, 8);
                    string label = "本地热更 " + shortHash;

                    if (!string.Equals(_pendingFingerprint, snapshotFingerprint, StringComparison.OrdinalIgnoreCase))
                    {
                        SaveSnapshot(snapshot);
                        _revision += 1;
                    }
                    _pendingSnapshot = snapshot;
                    _pendingFingerprint = snapshotFingerprint;
                    _pendingShortHash = shortHash;
                    _pendingLabel = label;

                    return new Dictionary<string, object>
                    {
                        { "available", true },
                        { "hasUpdate", true },
                        { "workspaceRoot", _workspaceRoot },
                        { "fingerprint", snapshotFingerprint },
                        { "shortHash", shortHash },
                        { "label", label },
                        { "revision", _revision },
                        { "built", built },
                        { "fileCount", snapshot.Count },
                    };
                }
            }).ConfigureAwait(false);
        }

        public Dictionary<string, object> ApplyPending(LocalProxyServer proxyServer)
        {
            lock (_stateLock)
            {
                if (_pendingSnapshot == null)
                {
                    return new Dictionary<string, object>
                    {
                        { "applied", false },
                    };
                }

                proxyServer.SetLocalOverrideSnapshot(_pendingSnapshot);
                _activeFingerprint = _pendingFingerprint;
                _activeShortHash = _pendingShortHash;
                _activeLabel = _pendingLabel;
                int appliedRevision = _revision;
                string appliedFingerprint = _pendingFingerprint;
                string appliedShortHash = _pendingShortHash;
                string appliedLabel = _pendingLabel;

                _pendingSnapshot = null;
                _pendingFingerprint = "";
                _pendingShortHash = "";
                _pendingLabel = "";

                return new Dictionary<string, object>
                {
                    { "applied", true },
                    { "shortHash", appliedShortHash },
                    { "label", appliedLabel },
                    { "revision", appliedRevision },
                    { "fingerprint", appliedFingerprint },
                };
            }
        }

        public void Reset(LocalProxyServer proxyServer, DesktopOtaManager otaManager)
        {
            if (proxyServer != null)
            {
                proxyServer.ClearLocalOverride();
            }
            string baseFingerprint = ComputeInitialFingerprint(proxyServer, otaManager);
            lock (_stateLock)
            {
                _pendingSnapshot = null;
                _pendingFingerprint = "";
                _pendingShortHash = "";
                _pendingLabel = "";
                _activeShortHash = "";
                _activeLabel = "";
                _baseFingerprint = _activeFingerprint = baseFingerprint;
                if (IsAvailable)
                {
                    try { File.Delete(_snapshotPath); } catch (IOException) { } catch (UnauthorizedAccessException) { }
                }
            }
        }

        private void RestoreSnapshot(LocalProxyServer proxyServer)
        {
            try
            {
                if (!File.Exists(_snapshotPath)) return;
                var snapshot = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
                using (ZipArchive archive = ZipFile.OpenRead(_snapshotPath))
                {
                    ZipArchiveEntry source = archive.GetEntry("source");
                    if (source == null) return;
                    using (var reader = new StreamReader(source.Open()))
                    {
                        if (reader.ReadToEnd() != _baseFingerprint + "\n" + _workspaceRoot) return;
                    }
                    foreach (ZipArchiveEntry entry in archive.Entries)
                    {
                        if (!entry.FullName.StartsWith("web/", StringComparison.Ordinal)) continue;
                        using (Stream input = entry.Open())
                        using (var output = new MemoryStream())
                        {
                            input.CopyTo(output);
                            snapshot["/" + entry.FullName.Substring(4)] = output.ToArray();
                        }
                    }
                }
                if (!snapshot.ContainsKey("/index.html")) return;
                _activeFingerprint = ComputeMemoryBundleFingerprint(snapshot);
                _activeShortHash = _activeFingerprint.Substring(0, 8);
                _activeLabel = "本地热更 " + _activeShortHash;
                proxyServer.SetLocalOverrideSnapshot(snapshot);
            }
            catch (IOException) { }
            catch (UnauthorizedAccessException) { }
            catch (InvalidDataException) { }
        }

        private void SaveSnapshot(Dictionary<string, byte[]> snapshot)
        {
            string tempPath = _snapshotPath + ".tmp";
            try
            {
                using (var file = File.Create(tempPath))
                using (var archive = new ZipArchive(file, ZipArchiveMode.Create))
                {
                    using (var writer = new StreamWriter(archive.CreateEntry("source").Open()))
                    {
                        writer.Write(_baseFingerprint + "\n" + _workspaceRoot);
                    }
                    foreach (KeyValuePair<string, byte[]> entry in snapshot)
                    {
                        using (Stream output = archive.CreateEntry("web" + entry.Key).Open())
                        {
                            output.Write(entry.Value, 0, entry.Value.Length);
                        }
                    }
                }
                if (File.Exists(_snapshotPath)) File.Replace(tempPath, _snapshotPath, null);
                else File.Move(tempPath, _snapshotPath);
            }
            finally
            {
                try { File.Delete(tempPath); } catch (IOException) { } catch (UnauthorizedAccessException) { }
            }
        }

        private static string ResolveWorkspaceRoot()
        {
            string envRoot = Environment.GetEnvironmentVariable("DREAMINA_LOCAL_WORKSPACE");
            if (IsValidWorkspaceRoot(envRoot))
            {
                return Path.GetFullPath(envRoot);
            }

            if (IsValidWorkspaceRoot(BuildVersion.LocalWorkspaceRoot))
            {
                return Path.GetFullPath(BuildVersion.LocalWorkspaceRoot);
            }

            try
            {
                string current = Path.GetDirectoryName(Application.ExecutablePath);
                for (int i = 0; i < 4 && !string.IsNullOrEmpty(current); i++)
                {
                    if (IsValidWorkspaceRoot(current))
                    {
                        return Path.GetFullPath(current);
                    }
                    DirectoryInfo parent = Directory.GetParent(current);
                    current = parent != null ? parent.FullName : null;
                }
            }
            catch
            {
                // Ignore path probe failures.
            }

            return "";
        }

        private static bool IsValidWorkspaceRoot(string candidate)
        {
            if (string.IsNullOrWhiteSpace(candidate)) return false;
            try
            {
                string full = Path.GetFullPath(candidate.Trim());
                if (!Directory.Exists(full)) return false;
                return File.Exists(Path.Combine(full, "package.json"))
                    && File.Exists(Path.Combine(full, "vite.config.js"))
                    && File.Exists(Path.Combine(full, "desktop", "src", "MainWindow.cs"));
            }
            catch
            {
                return false;
            }
        }

        private static bool IsExcludedRelativePath(string relPath)
        {
            if (string.IsNullOrEmpty(relPath)) return true;
            string rel = relPath.Replace('\\', '/').TrimStart('/');
            if (string.IsNullOrEmpty(rel)) return true;
            if (rel.StartsWith("downloads/", StringComparison.OrdinalIgnoreCase)) return true;
            if (rel.EndsWith(".map", StringComparison.OrdinalIgnoreCase)) return true;
            if (ExcludedWallpaperMp4Regex.IsMatch(rel)) return true;
            return false;
        }

        private static string ComputeInitialFingerprint(LocalProxyServer proxyServer, DesktopOtaManager otaManager)
        {
            try
            {
                if (otaManager != null && otaManager.ActiveVersion > 0 && !string.IsNullOrEmpty(otaManager.ActiveDir))
                {
                    return ComputeDirectoryFingerprint(otaManager.ActiveDir);
                }
                if (proxyServer != null)
                {
                    return ComputeMemoryBundleFingerprint(proxyServer.GetEmbeddedStaticFilesSnapshot());
                }
            }
            catch
            {
                // Fall back to empty fingerprint if initial calculation fails.
            }
            return "";
        }

        private static string ComputeMemoryBundleFingerprint(Dictionary<string, byte[]> files)
        {
            if (files == null || files.Count == 0) return "";
            var entries = new List<string>();
            foreach (KeyValuePair<string, byte[]> pair in files)
            {
                string norm = "/" + (pair.Key ?? "").Replace('\\', '/').TrimStart('/');
                if (IsExcludedRelativePath(norm.Substring(1))) continue;
                byte[] bytes = pair.Value ?? new byte[0];
                entries.Add(norm + ":" + ComputeSha256Hex(bytes));
            }
            return HashManifestEntries(entries);
        }

        private static string ComputeDirectoryFingerprint(string distDir)
        {
            if (string.IsNullOrEmpty(distDir) || !Directory.Exists(distDir)) return "";
            string rootFull = Path.GetFullPath(distDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var entries = new List<string>();

            foreach (string file in Directory.GetFiles(rootFull, "*", SearchOption.AllDirectories))
            {
                string rel = file.Substring(rootFull.Length).TrimStart('\\', '/').Replace('\\', '/');
                if (IsExcludedRelativePath(rel)) continue;
                string norm = "/" + rel;
                byte[] bytes = File.ReadAllBytes(file);
                entries.Add(norm + ":" + ComputeSha256Hex(bytes));
            }
            return HashManifestEntries(entries);
        }

        private static Dictionary<string, byte[]> LoadDistSnapshot(string distDir, out string fingerprint)
        {
            string rootFull = Path.GetFullPath(distDir).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
            var snapshot = new Dictionary<string, byte[]>(StringComparer.OrdinalIgnoreCase);
            var entries = new List<string>();

            foreach (string file in Directory.GetFiles(rootFull, "*", SearchOption.AllDirectories))
            {
                string rel = file.Substring(rootFull.Length).TrimStart('\\', '/').Replace('\\', '/');
                if (IsExcludedRelativePath(rel)) continue;
                string norm = "/" + rel;
                byte[] bytes = File.ReadAllBytes(file);
                snapshot[norm] = bytes;
                entries.Add(norm + ":" + ComputeSha256Hex(bytes));
            }

            fingerprint = HashManifestEntries(entries);
            return snapshot;
        }

        private static string HashManifestEntries(List<string> entries)
        {
            entries.Sort(StringComparer.OrdinalIgnoreCase);
            var sb = new StringBuilder();
            for (int i = 0; i < entries.Count; i++)
            {
                sb.Append(entries[i]).Append('\n');
            }
            return ComputeSha256Hex(Encoding.UTF8.GetBytes(sb.ToString()));
        }

        private static string ComputeSha256Hex(byte[] bytes)
        {
            using (var sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(bytes ?? new byte[0]);
                var sb = new StringBuilder(hash.Length * 2);
                for (int i = 0; i < hash.Length; i++)
                {
                    sb.Append(hash[i].ToString("x2"));
                }
                return sb.ToString();
            }
        }

        private static bool HasNewerSourceFiles(string workspaceRoot, string distDir)
        {
            string distIndex = Path.Combine(distDir, "index.html");
            if (!File.Exists(distIndex)) return true;

            DateTime distTime = File.GetLastWriteTimeUtc(distIndex);

            string[] rootFiles = new string[] { "index.html", "package.json", "vite.config.js" };
            for (int i = 0; i < rootFiles.Length; i++)
            {
                string path = Path.Combine(workspaceRoot, rootFiles[i]);
                if (File.Exists(path) && File.GetLastWriteTimeUtc(path) > distTime)
                {
                    return true;
                }
            }

            string srcDir = Path.Combine(workspaceRoot, "src");
            if (Directory.Exists(srcDir))
            {
                foreach (string file in Directory.GetFiles(srcDir, "*", SearchOption.AllDirectories))
                {
                    string name = Path.GetFileName(file);
                    if (name.IndexOf(".test.", StringComparison.OrdinalIgnoreCase) >= 0) continue;
                    if (File.GetLastWriteTimeUtc(file) > distTime)
                    {
                        return true;
                    }
                }
            }

            string publicDir = Path.Combine(workspaceRoot, "public");
            if (Directory.Exists(publicDir))
            {
                string publicDownloads = Path.GetFullPath(Path.Combine(publicDir, "downloads"))
                    .TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
                foreach (string file in Directory.GetFiles(publicDir, "*", SearchOption.AllDirectories))
                {
                    string full = Path.GetFullPath(file);
                    if (full.StartsWith(publicDownloads, StringComparison.OrdinalIgnoreCase)) continue;
                    if (File.GetLastWriteTimeUtc(file) > distTime)
                    {
                        return true;
                    }
                }
            }

            return false;
        }

        private async Task RunViteBuildAsync(string workspaceRoot)
        {
            await _buildLock.WaitAsync().ConfigureAwait(false);
            try
            {
                var psi = new ProcessStartInfo
                {
                    FileName = "cmd.exe",
                    Arguments = "/c npm run build",
                    WorkingDirectory = workspaceRoot,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true,
                    StandardOutputEncoding = Encoding.UTF8,
                    StandardErrorEncoding = Encoding.UTF8,
                };

                using (var proc = new Process { StartInfo = psi })
                {
                    if (!proc.Start())
                    {
                        throw new InvalidOperationException("无法启动本地前端构建进程 (npm run build)。");
                    }

                    Task<string> stdoutTask = proc.StandardOutput.ReadToEndAsync();
                    Task<string> stderrTask = proc.StandardError.ReadToEndAsync();

                    bool exited = await Task.Run(() => proc.WaitForExit(90000)).ConfigureAwait(false);
                    if (!exited)
                    {
                        try { proc.Kill(); } catch { }
                        throw new InvalidOperationException("本地前端构建超时（超过 90 秒）。");
                    }

                    string stdout = await stdoutTask.ConfigureAwait(false);
                    string stderr = await stderrTask.ConfigureAwait(false);

                    if (proc.ExitCode != 0)
                    {
                        string detail = TailErrorLines(string.IsNullOrWhiteSpace(stderr) ? stdout : stderr);
                        throw new InvalidOperationException(
                            string.IsNullOrEmpty(detail)
                                ? "本地前端构建失败 (exit " + proc.ExitCode + ")"
                                : "本地前端构建失败：" + detail
                        );
                    }
                }
            }
            finally
            {
                _buildLock.Release();
            }
        }

        private static string TailErrorLines(string output)
        {
            if (string.IsNullOrWhiteSpace(output)) return "";
            string[] lines = output.Replace("\r\n", "\n").Split('\n');
            var nonEmpty = new List<string>();
            for (int i = 0; i < lines.Length; i++)
            {
                string trimmed = lines[i].Trim();
                if (!string.IsNullOrEmpty(trimmed)) nonEmpty.Add(trimmed);
            }
            if (nonEmpty.Count == 0) return "";
            int start = Math.Max(0, nonEmpty.Count - 3);
            return string.Join(" | ", nonEmpty.GetRange(start, nonEmpty.Count - start).ToArray());
        }
    }
}
