using System;
using System.Collections.Generic;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DreaminaStudio.Desktop
{
    internal sealed class DesktopConfig
    {
        public string ServerUrl;
        public string ApiPrefix;
        // Process-local identity of this routing decision. Never persisted.
        public string RouteId;
        public string DownloadDir;
        public bool DarkTheme;
        public int WindowWidth;
        public int WindowHeight;
        public int WindowLeft;
        public int WindowTop;
        public bool WindowMaximized;
        public bool HasWindowBounds;
        public bool CloseToTray;
        public bool AutoCheckUpdates;

        public DesktopConfig()
        {
            ServerUrl = "https://dreamer3.com";
            ApiPrefix = "/api";
            DownloadDir = "";
            DarkTheme = false;
            WindowWidth = 1260;
            WindowHeight = 820;
            WindowLeft = 0;
            WindowTop = 0;
            WindowMaximized = false;
            HasWindowBounds = false;
            CloseToTray = false;
            AutoCheckUpdates = true;
        }
    }

    internal sealed class ServerProbeResult
    {
        public bool Ok;
        public string ServerUrl;
        public string ApiPrefix;
        public string Message;
    }

    internal sealed class ServerConfigStore
    {
        private static readonly object SyncLock = new object();
        private readonly string _configPath;
        private DesktopConfig _config;
        internal event Action<DesktopConfig> ServerChanged;

        public ServerConfigStore() : this(Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "DreaminaStudio"
            )) { }

        internal ServerConfigStore(string appData)
        {
            Directory.CreateDirectory(appData);
            _configPath = Path.Combine(appData, "desktop_config.json");
            _config = LoadInternal();
            _config.RouteId = Guid.NewGuid().ToString("N");
        }

        public string GetAppDataRoot()
        {
            return Path.GetDirectoryName(_configPath);
        }

        public string GetDefaultDownloadDir()
        {
            string saved = GetSnapshot().DownloadDir;
            if (!string.IsNullOrWhiteSpace(saved) && Directory.Exists(saved))
            {
                return saved;
            }
            string userProfile = Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
            string downloads = Path.Combine(userProfile, "Downloads", "Dreamina Studio");
            try
            {
                Directory.CreateDirectory(downloads);
                return downloads;
            }
            catch
            {
                return Path.Combine(userProfile, "Downloads");
            }
        }

        public DesktopConfig GetSnapshot()
        {
            lock (SyncLock)
            {
                return new DesktopConfig
                {
                    ServerUrl = _config.ServerUrl,
                    ApiPrefix = _config.ApiPrefix,
                    RouteId = _config.RouteId,
                    DownloadDir = _config.DownloadDir,
                    DarkTheme = _config.DarkTheme,
                    WindowWidth = _config.WindowWidth,
                    WindowHeight = _config.WindowHeight,
                    WindowLeft = _config.WindowLeft,
                    WindowTop = _config.WindowTop,
                    WindowMaximized = _config.WindowMaximized,
                    HasWindowBounds = _config.HasWindowBounds,
                    CloseToTray = _config.CloseToTray,
                    AutoCheckUpdates = _config.AutoCheckUpdates,
                };
            }
        }

        public DesktopConfig SetServer(string rawUrl, string rawPrefix)
        {
            string normalizedUrl = NormalizeServerUrl(rawUrl);
            string normalizedPrefix = NormalizeApiPrefix(rawPrefix, normalizedUrl);
            lock (SyncLock)
            {
                if (_config.ServerUrl == normalizedUrl && _config.ApiPrefix == normalizedPrefix)
                    return GetSnapshot();
                DesktopConfig replacement = GetSnapshot();
                replacement.RouteId = Guid.NewGuid().ToString("N");
                replacement.ServerUrl = normalizedUrl;
                replacement.ApiPrefix = normalizedPrefix;
                SaveInternal(replacement, true);
                _config = replacement;
                if (ServerChanged != null) ServerChanged(GetSnapshot());
                return GetSnapshot();
            }
        }

        public void SetDownloadDir(string dir)
        {
            lock (SyncLock)
            {
                _config.DownloadDir = (dir ?? "").Trim();
                SaveInternal(_config);
            }
        }

        public void SetTheme(bool dark)
        {
            lock (SyncLock)
            {
                _config.DarkTheme = dark;
                SaveInternal(_config);
            }
        }

        public void SaveWindowBounds(int left, int top, int width, int height, bool maximized)
        {
            lock (SyncLock)
            {
                if (width >= 760 && height >= 520)
                {
                    _config.WindowWidth = width;
                    _config.WindowHeight = height;
                    _config.WindowLeft = left;
                    _config.WindowTop = top;
                    _config.HasWindowBounds = true;
                }
                _config.WindowMaximized = maximized;
                SaveInternal(_config);
            }
        }

        public DesktopConfig SetPreferences(bool? closeToTray, bool? autoCheckUpdates)
        {
            lock (SyncLock)
            {
                if (closeToTray.HasValue) _config.CloseToTray = closeToTray.Value;
                if (autoCheckUpdates.HasValue) _config.AutoCheckUpdates = autoCheckUpdates.Value;
                SaveInternal(_config);
            }
            return GetSnapshot();
        }

        public List<Dictionary<string, object>> GetPresets()
        {
            var list = new List<Dictionary<string, object>>();
            list.Add(new Dictionary<string, object>
            {
                { "id", "production" },
                { "label", "线上服务器" },
                { "description", "连接官方线上服务 dreamer3.com" },
                { "serverUrl", "https://dreamer3.com" },
                { "apiPrefix", "/api" },
            });
            list.Add(new Dictionary<string, object>
            {
                { "id", "local" },
                { "label", "本地开发后端" },
                { "description", "连接本机运行的 FastAPI 后端 (127.0.0.1:8000)" },
                { "serverUrl", "http://127.0.0.1:8000" },
                { "apiPrefix", "" },
            });
            return list;
        }

        public static string NormalizeServerUrl(string raw)
        {
            string s = (raw ?? "").Trim();
            if (string.IsNullOrEmpty(s))
            {
                return "https://dreamer3.com";
            }
            if (!s.StartsWith("http://", StringComparison.OrdinalIgnoreCase) &&
                !s.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                bool isLocal = s.StartsWith("127.0.0.1") || s.StartsWith("localhost", StringComparison.OrdinalIgnoreCase);
                s = (isLocal ? "http://" : "https://") + s;
            }
            Uri uri;
            if (!Uri.TryCreate(s, UriKind.Absolute, out uri) ||
                (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps))
            {
                throw new ArgumentException("服务器地址格式不正确，请填写 http:// 或 https:// 开头的有效地址。");
            }
            string cleaned = uri.GetLeftPart(UriPartial.Authority).TrimEnd('/');
            return cleaned;
        }

        public static string NormalizeApiPrefix(string rawPrefix, string serverUrl)
        {
            if (rawPrefix == null)
            {
                Uri u;
                if (Uri.TryCreate(serverUrl, UriKind.Absolute, out u))
                {
                    if (u.Port == 8000 || u.Host == "127.0.0.1" || u.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase))
                    {
                        return "";
                    }
                }
                return "/api";
            }
            string p = rawPrefix.Trim();
            if (string.IsNullOrEmpty(p) || p == "/") return "";
            if (!p.StartsWith("/")) p = "/" + p;
            return p.TrimEnd('/');
        }

        public async Task<ServerProbeResult> ProbeAsync(string candidateUrl)
        {
            string normalized;
            try
            {
                normalized = NormalizeServerUrl(candidateUrl);
            }
            catch (Exception ex)
            {
                return new ServerProbeResult
                {
                    Ok = false,
                    ServerUrl = candidateUrl ?? "",
                    ApiPrefix = "/api",
                    Message = ex.Message,
                };
            }

            string[] prefixes = new string[] { "/api", "" };
            Uri parsed;
            if (Uri.TryCreate(normalized, UriKind.Absolute, out parsed) &&
                (parsed.Port == 8000 || parsed.Host == "127.0.0.1" || parsed.Host.Equals("localhost", StringComparison.OrdinalIgnoreCase)))
            {
                prefixes = new string[] { "", "/api" };
            }

            using (var client = new HttpClient())
            {
                client.Timeout = TimeSpan.FromSeconds(8);
                foreach (string prefix in prefixes)
                {
                    string target = normalized + prefix + "/health";
                    try
                    {
                        using (var resp = await client.GetAsync(target).ConfigureAwait(false))
                        {
                            if (resp.IsSuccessStatusCode)
                            {
                                return new ServerProbeResult
                                {
                                    Ok = true,
                                    ServerUrl = normalized,
                                    ApiPrefix = prefix,
                                    Message = "连接正常（" + (string.IsNullOrEmpty(prefix) ? "直连后端" : "Nginx /api 代理") + "）",
                                };
                            }
                        }
                    }
                    catch
                    {
                        // Try next candidate prefix.
                    }
                }
            }

            return new ServerProbeResult
            {
                Ok = false,
                ServerUrl = normalized,
                ApiPrefix = prefixes[0],
                Message = "无法连接到服务器健康检查接口，请确认地址与网络状态。",
            };
        }

        private DesktopConfig LoadInternal()
        {
            try
            {
                if (!File.Exists(_configPath))
                {
                    return new DesktopConfig();
                }
                string json = File.ReadAllText(_configPath);
                var ser = new JavaScriptSerializer();
                var map = ser.Deserialize<Dictionary<string, object>>(json);
                var cfg = new DesktopConfig();
                if (map != null)
                {
                    if (map.ContainsKey("serverUrl") && map["serverUrl"] is string)
                        cfg.ServerUrl = NormalizeServerUrl((string)map["serverUrl"]);
                    if (map.ContainsKey("apiPrefix") && map["apiPrefix"] is string)
                        cfg.ApiPrefix = NormalizeApiPrefix((string)map["apiPrefix"], cfg.ServerUrl);
                    if (map.ContainsKey("downloadDir") && map["downloadDir"] is string)
                        cfg.DownloadDir = (string)map["downloadDir"];
                    if (map.ContainsKey("darkTheme") && map["darkTheme"] is bool)
                        cfg.DarkTheme = (bool)map["darkTheme"];
                    if (map.ContainsKey("windowWidth"))
                        cfg.WindowWidth = Convert.ToInt32(map["windowWidth"]);
                    if (map.ContainsKey("windowHeight"))
                        cfg.WindowHeight = Convert.ToInt32(map["windowHeight"]);
                    if (map.ContainsKey("windowLeft"))
                        cfg.WindowLeft = Convert.ToInt32(map["windowLeft"]);
                    if (map.ContainsKey("windowTop"))
                        cfg.WindowTop = Convert.ToInt32(map["windowTop"]);
                    if (map.ContainsKey("windowMaximized") && map["windowMaximized"] is bool)
                        cfg.WindowMaximized = (bool)map["windowMaximized"];
                    if (map.ContainsKey("hasWindowBounds") && map["hasWindowBounds"] is bool)
                        cfg.HasWindowBounds = (bool)map["hasWindowBounds"];
                    else if (map.ContainsKey("windowLeft") && map.ContainsKey("windowTop") && cfg.WindowLeft >= 0 && cfg.WindowTop >= 0)
                        cfg.HasWindowBounds = true;
                    if (map.ContainsKey("closeToTray") && map["closeToTray"] is bool)
                        cfg.CloseToTray = (bool)map["closeToTray"];
                    if (map.ContainsKey("autoCheckUpdates") && map["autoCheckUpdates"] is bool)
                        cfg.AutoCheckUpdates = (bool)map["autoCheckUpdates"];
                }
                return cfg;
            }
            catch
            {
                return new DesktopConfig();
            }
        }

        private void SaveInternal(DesktopConfig cfg, bool required = false)
        {
            string pending = _configPath + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try
            {
                var map = new Dictionary<string, object>
                {
                    { "serverUrl", cfg.ServerUrl },
                    { "apiPrefix", cfg.ApiPrefix },
                    { "downloadDir", cfg.DownloadDir ?? "" },
                    { "darkTheme", cfg.DarkTheme },
                    { "windowWidth", cfg.WindowWidth },
                    { "windowHeight", cfg.WindowHeight },
                    { "windowLeft", cfg.WindowLeft },
                    { "windowTop", cfg.WindowTop },
                    { "windowMaximized", cfg.WindowMaximized },
                    { "hasWindowBounds", cfg.HasWindowBounds },
                    { "closeToTray", cfg.CloseToTray },
                    { "autoCheckUpdates", cfg.AutoCheckUpdates },
                };
                var ser = new JavaScriptSerializer();
                File.WriteAllText(pending, ser.Serialize(map));
                if (File.Exists(_configPath)) File.Replace(pending, _configPath, null);
                else File.Move(pending, _configPath);
            }
            catch (Exception ex)
            {
                try { File.Delete(pending); } catch { }
                // Window preferences remain best effort. A failed server
                // selection must leave the active route and saved URL intact.
                if (required) throw new InvalidOperationException("保存服务器配置失败，仍连接原服务器。", ex);
            }
        }
    }
}
