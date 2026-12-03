using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Net.Http;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace DreaminaStudio.Desktop
{
    /// <summary>
    /// Handles streaming EXE update downloads with real-time progress, cancellation,
    /// PE ('MZ') + SHA-256 verification, and pure-C# in-place self-replacement without
    /// spawning any cmd/powershell window.
    /// </summary>
    internal sealed class DesktopUpdateManager : IDisposable
    {
        private readonly string _updatesDir;
        private readonly HttpClient _httpClient;
        private readonly object _ctsLock = new object();
        private CancellationTokenSource _activeCts;
        private int _downloading;

        public DesktopUpdateManager(string appDataRoot)
        {
            _updatesDir = Path.Combine(appDataRoot, "Updates");
            _httpClient = new HttpClient { Timeout = TimeSpan.FromMinutes(15) };
        }

        public async Task<Dictionary<string, object>> DownloadAndStageExeAsync(
            string resolvedUrl,
            string fileName,
            string expectedSha256,
            int versionCode,
            Action<Dictionary<string, object>> emitProgress)
        {
            if (string.IsNullOrWhiteSpace(resolvedUrl))
            {
                throw new InvalidOperationException("未获取到桌面端更新包下载地址。");
            }
            if (Interlocked.CompareExchange(ref _downloading, 1, 0) != 0)
            {
                throw new InvalidOperationException("更新包正在下载中，请稍候。");
            }

            var cts = new CancellationTokenSource();
            lock (_ctsLock)
            {
                _activeCts = cts;
            }

            string partPath = null;
            try
            {
                Directory.CreateDirectory(_updatesDir);
                int safeCode = versionCode > 0 ? versionCode : 0;
                string stagedName = safeCode > 0
                    ? ("pending-update-v" + safeCode + ".exe")
                    : (!string.IsNullOrWhiteSpace(fileName) ? fileName : "pending-update.exe");
                if (!stagedName.EndsWith(".exe", StringComparison.OrdinalIgnoreCase))
                {
                    stagedName += ".exe";
                }

                string stagedPath = Path.Combine(_updatesDir, stagedName);
                partPath = stagedPath + ".part";
                SafeDeleteFile(partPath);

                Emit(emitProgress, "downloading", 0L, -1L, 0, 0L, "正在连接下载服务器…");

                long downloaded = 0L;
                long total = -1L;
                string actualSha;

                using (var resp = await _httpClient.GetAsync(resolvedUrl, HttpCompletionOption.ResponseHeadersRead, cts.Token).ConfigureAwait(false))
                {
                    if (!resp.IsSuccessStatusCode)
                    {
                        throw new InvalidOperationException("下载更新包失败（HTTP " + (int)resp.StatusCode + "）");
                    }
                    if (resp.Content == null)
                    {
                        throw new InvalidOperationException("更新包下载响应为空。");
                    }
                    if (resp.Content.Headers.ContentLength.HasValue)
                    {
                        total = resp.Content.Headers.ContentLength.Value;
                    }

                    using (var sha = SHA256.Create())
                    using (Stream src = await resp.Content.ReadAsStreamAsync().ConfigureAwait(false))
                    using (FileStream dst = File.Create(partPath))
                    {
                        byte[] buf = new byte[64 * 1024];
                        var sw = Stopwatch.StartNew();
                        long lastEmitMs = 0L;
                        long lastBytes = 0L;
                        long lastSpeedMs = 0L;
                        long speedBps = 0L;

                        while (true)
                        {
                            cts.Token.ThrowIfCancellationRequested();
                            int n = await src.ReadAsync(buf, 0, buf.Length, cts.Token).ConfigureAwait(false);
                            if (n <= 0) break;
                            await dst.WriteAsync(buf, 0, n, cts.Token).ConfigureAwait(false);
                            sha.TransformBlock(buf, 0, n, null, 0);
                            downloaded += n;

                            long nowMs = sw.ElapsedMilliseconds;
                            if (nowMs - lastSpeedMs >= 500L)
                            {
                                long deltaBytes = downloaded - lastBytes;
                                long deltaMs = Math.Max(1L, nowMs - lastSpeedMs);
                                speedBps = (deltaBytes * 1000L) / deltaMs;
                                lastBytes = downloaded;
                                lastSpeedMs = nowMs;
                            }

                            if (nowMs - lastEmitMs >= 120L)
                            {
                                lastEmitMs = nowMs;
                                int pct = total > 0 ? (int)Math.Min(100L, (downloaded * 100L) / total) : -1;
                                Emit(emitProgress, "downloading", downloaded, total, pct, speedBps, "正在下载桌面端更新包…");
                            }
                        }
                        await dst.FlushAsync(cts.Token).ConfigureAwait(false);
                        sha.TransformFinalBlock(new byte[0], 0, 0);
                        actualSha = BytesToHex(sha.Hash);
                    }
                }

                Emit(emitProgress, "verifying", downloaded, downloaded, 100, 0L, "正在校验安装包 SHA-256 完整性…");

                if (!HasValidMzHeader(partPath))
                {
                    throw new InvalidOperationException("下载的文件不是有效的 Windows 可执行程序（缺少 MZ 头）。");
                }

                string cleanExpected = string.IsNullOrWhiteSpace(expectedSha256)
                    ? ""
                    : expectedSha256.Trim().ToLowerInvariant();
                if (!string.IsNullOrEmpty(cleanExpected) &&
                    !string.Equals(actualSha, cleanExpected, StringComparison.OrdinalIgnoreCase))
                {
                    throw new InvalidOperationException("更新包 SHA-256 完整性校验失败，请重试。");
                }

                SafeDeleteFile(stagedPath);
                File.Move(partPath, stagedPath);
                partPath = null;

                Emit(emitProgress, "installing", downloaded, downloaded, 100, 0L, "校验通过，正在自动替换并重启…");

                return new Dictionary<string, object>
                {
                    { "status", "installing" },
                    { "path", stagedPath },
                };
            }
            catch (OperationCanceledException)
            {
                SafeDeleteFile(partPath);
                Emit(emitProgress, "cancelled", 0L, -1L, 0, 0L, "已取消下载");
                return new Dictionary<string, object>
                {
                    { "status", "cancelled" },
                };
            }
            catch (Exception ex)
            {
                SafeDeleteFile(partPath);
                Emit(emitProgress, "error", 0L, -1L, 0, 0L, ex.Message);
                throw;
            }
            finally
            {
                lock (_ctsLock)
                {
                    if (ReferenceEquals(_activeCts, cts))
                    {
                        _activeCts = null;
                    }
                }
                cts.Dispose();
                Interlocked.Exchange(ref _downloading, 0);
            }
        }

        public bool CancelDownload()
        {
            lock (_ctsLock)
            {
                if (_activeCts == null) return false;
                try
                {
                    _activeCts.Cancel();
                    return true;
                }
                catch
                {
                    return false;
                }
            }
        }

        public void LaunchSelfReplaceAndExit(string stagedExePath, Action exitApp)
        {
            if (string.IsNullOrEmpty(stagedExePath) || !File.Exists(stagedExePath))
            {
                throw new InvalidOperationException("已下载的更新文件不存在，请重试。");
            }
            int oldPid = Process.GetCurrentProcess().Id;
            string targetExePath = Process.GetCurrentProcess().MainModule.FileName;

            var psi = new ProcessStartInfo
            {
                FileName = stagedExePath,
                Arguments = "--apply-update " + oldPid + " \"" + targetExePath + "\"",
                UseShellExecute = false,
            };
            Process.Start(psi);
            if (exitApp != null)
            {
                exitApp();
            }
        }

        public static void RunApplyUpdateMode(int oldPid, string targetExePath)
        {
            WaitForProcessExit(oldPid, 15000);
            Thread.Sleep(250);

            string stagedSelf = Process.GetCurrentProcess().MainModule.FileName;
            string target = string.IsNullOrWhiteSpace(targetExePath)
                ? DesktopShortcutManager.CanonicalExePath
                : targetExePath.Trim('"');
            string launchExe = null;

            Exception lastEx = null;
            for (int attempt = 0; attempt < 10; attempt++)
            {
                try
                {
                    string targetDir = Path.GetDirectoryName(target);
                    if (!string.IsNullOrEmpty(targetDir))
                    {
                        Directory.CreateDirectory(targetDir);
                    }
                    string newPath = target + ".new";
                    string oldPath = target + ".old";

                    File.Copy(stagedSelf, newPath, true);
                    SafeDeleteFile(oldPath);
                    if (File.Exists(target))
                    {
                        File.Move(target, oldPath);
                    }
                    File.Move(newPath, target);
                    SafeDeleteFile(oldPath);
                    launchExe = target;
                    break;
                }
                catch (UnauthorizedAccessException ex)
                {
                    lastEx = ex;
                    break;
                }
                catch (IOException ex)
                {
                    lastEx = ex;
                    Thread.Sleep(300);
                }
                catch (Exception ex)
                {
                    lastEx = ex;
                    Thread.Sleep(300);
                }
            }

            if (string.IsNullOrEmpty(launchExe))
            {
                // Fallback when the original executable sits in a read-only folder.
                try
                {
                    string canonical = DesktopShortcutManager.CanonicalExePath;
                    string canonicalDir = Path.GetDirectoryName(canonical);
                    if (!string.IsNullOrEmpty(canonicalDir))
                    {
                        Directory.CreateDirectory(canonicalDir);
                    }
                    string canonicalNew = canonical + ".new";
                    string canonicalOld = canonical + ".old";
                    File.Copy(stagedSelf, canonicalNew, true);
                    SafeDeleteFile(canonicalOld);
                    if (File.Exists(canonical))
                    {
                        File.Move(canonical, canonicalOld);
                    }
                    File.Move(canonicalNew, canonical);
                    SafeDeleteFile(canonicalOld);
                    DesktopShortcutManager.RefreshExistingShortcuts(canonical);
                    launchExe = canonical;
                }
                catch
                {
                    if (lastEx != null)
                    {
                        launchExe = stagedSelf;
                    }
                    else
                    {
                        launchExe = stagedSelf;
                    }
                }
            }

            try
            {
                Process.Start(new ProcessStartInfo
                {
                    FileName = launchExe,
                    Arguments = "--cleanup-update \"" + stagedSelf + "\"",
                    UseShellExecute = false,
                });
            }
            catch { }
        }

        public static void CleanupStagedFilesAsync(string stagedPath)
        {
            Task.Run(() =>
            {
                string currentExe = "";
                try { currentExe = Process.GetCurrentProcess().MainModule.FileName; } catch { }

                for (int i = 0; i < 6; i++)
                {
                    if (!string.IsNullOrWhiteSpace(stagedPath) &&
                        !string.Equals(Path.GetFullPath(stagedPath), string.IsNullOrEmpty(currentExe) ? "" : Path.GetFullPath(currentExe), StringComparison.OrdinalIgnoreCase))
                    {
                        SafeDeleteFile(stagedPath);
                    }

                    if (!string.IsNullOrEmpty(currentExe))
                    {
                        SafeDeleteFile(currentExe + ".old");
                        SafeDeleteFile(currentExe + ".new");
                    }

                    try
                    {
                        string updatesDir = Path.Combine(
                            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                            "DreaminaStudio",
                            "Updates"
                        );
                        if (Directory.Exists(updatesDir))
                        {
                            foreach (string part in Directory.GetFiles(updatesDir, "*.part"))
                            {
                                SafeDeleteFile(part);
                            }
                        }
                    }
                    catch { }

                    if (string.IsNullOrWhiteSpace(stagedPath) || !File.Exists(stagedPath))
                    {
                        break;
                    }
                    Thread.Sleep(400);
                }
            });
        }

        private static void WaitForProcessExit(int pid, int maxWaitMs)
        {
            if (pid <= 0) return;
            var sw = Stopwatch.StartNew();
            while (sw.ElapsedMilliseconds < maxWaitMs)
            {
                try
                {
                    using (Process proc = Process.GetProcessById(pid))
                    {
                        if (proc.HasExited) return;
                    }
                }
                catch (ArgumentException)
                {
                    return;
                }
                catch (InvalidOperationException)
                {
                    return;
                }
                catch
                {
                    return;
                }
                Thread.Sleep(120);
            }
        }

        private static bool HasValidMzHeader(string filePath)
        {
            try
            {
                using (FileStream fs = File.OpenRead(filePath))
                {
                    if (fs.Length < 2) return false;
                    int b0 = fs.ReadByte();
                    int b1 = fs.ReadByte();
                    return b0 == 'M' && b1 == 'Z';
                }
            }
            catch
            {
                return false;
            }
        }

        private static void Emit(
            Action<Dictionary<string, object>> emit,
            string status,
            long downloaded,
            long total,
            int percent,
            long speedBps,
            string message)
        {
            if (emit == null) return;
            emit(new Dictionary<string, object>
            {
                { "status", status },
                { "downloadedBytes", downloaded },
                { "totalBytes", total },
                { "percent", percent },
                { "speedBps", speedBps },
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

        public void Dispose()
        {
            CancelDownload();
            try { _httpClient.Dispose(); } catch { }
        }
    }
}
