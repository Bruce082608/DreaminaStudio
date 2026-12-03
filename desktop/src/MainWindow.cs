using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net.Http;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace DreaminaStudio.Desktop
{
    internal sealed class MainWindow : Form
    {
        private const int WM_NCCALCSIZE = 0x0083;
        private const int WM_NCHITTEST = 0x0084;
        private const int WM_NCLBUTTONDOWN = 0x00A1;
        private const int WM_GETMINMAXINFO = 0x0024;
        private const int HTCAPTION = 2;
        private const int HTLEFT = 10;
        private const int HTRIGHT = 11;
        private const int HTTOP = 12;
        private const int HTTOPLEFT = 13;
        private const int HTTOPRIGHT = 14;
        private const int HTBOTTOM = 15;
        private const int HTBOTTOMLEFT = 16;
        private const int HTBOTTOMRIGHT = 17;
        private const int WS_THICKFRAME = 0x00040000;
        private const int WS_CAPTION = 0x00C00000;
        private const int WS_MINIMIZEBOX = 0x00020000;
        private const int WS_MAXIMIZEBOX = 0x00010000;
        private const int WS_SYSMENU = 0x00080000;
        private const int DWMWA_USE_IMMERSIVE_DARK_MODE = 20;
        private const int DWMWA_WINDOW_CORNER_PREFERENCE = 33;
        private const int DWMWCP_ROUND = 2;
        private const int ResizeBorderPx = 6;

        [StructLayout(LayoutKind.Sequential)]
        private struct MARGINS
        {
            public int Left;
            public int Right;
            public int Top;
            public int Bottom;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct RECT
        {
            public int Left;
            public int Top;
            public int Right;
            public int Bottom;
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct NCCALCSIZE_PARAMS
        {
            public RECT rgrc0;
            public RECT rgrc1;
            public RECT rgrc2;
            public IntPtr lppos;
        }

        [DllImport("user32.dll")]
        private static extern bool ReleaseCapture();

        [DllImport("user32.dll")]
        private static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);

        [DllImport("user32.dll")]
        private static extern int GetSystemMetrics(int nIndex);

        [DllImport("user32.dll")]
        private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

        [DllImport("user32.dll")]
        private static extern bool SetForegroundWindow(IntPtr hWnd);

        private const int SW_RESTORE = 9;

        [DllImport("dwmapi.dll")]
        private static extern int DwmExtendFrameIntoClientArea(IntPtr hWnd, ref MARGINS pMarInset);

        [DllImport("dwmapi.dll")]
        private static extern int DwmSetWindowAttribute(IntPtr hwnd, int attr, ref int attrValue, int attrSize);

        private readonly ServerConfigStore _configStore;
        private readonly LocalProxyServer _proxyServer;
        private readonly DesktopOtaManager _otaManager;
        private readonly LocalDevUpdater _localDevUpdater;
        private readonly DesktopUpdateManager _updateManager;
        private readonly EventWaitHandle _activateEvent;
        private readonly ManualResetEventSlim _shutdownEvent = new ManualResetEventSlim(false);
        private readonly string _versionName;
        private readonly int _versionCode;
        private readonly WebView2 _webView;
        private readonly NotifyIcon _trayIcon;
        private readonly JavaScriptSerializer _json = new JavaScriptSerializer { MaxJsonLength = 64 * 1024 * 1024 };
        private readonly HttpClient _downloadClient = new HttpClient { Timeout = TimeSpan.FromMinutes(10) };
        private bool _isDark;
        private bool _webViewReady;
        private bool _forceExit;
        private bool _shownTrayHideTip;

        public MainWindow(
            ServerConfigStore configStore,
            LocalProxyServer proxyServer,
            DesktopOtaManager otaManager,
            EventWaitHandle activateEvent,
            string versionName,
            int versionCode)
        {
            _configStore = configStore;
            _proxyServer = proxyServer;
            _otaManager = otaManager;
            _localDevUpdater = new LocalDevUpdater(_proxyServer, _otaManager);
            _activateEvent = activateEvent;
            _updateManager = new DesktopUpdateManager(_configStore.GetAppDataRoot());
            _versionName = versionName;
            _versionCode = versionCode;

            DesktopConfig cfg = _configStore.GetSnapshot();
            _isDark = cfg.DarkTheme;

            Text = "Dreamina Studio";
            FormBorderStyle = FormBorderStyle.None;
            MinimumSize = new Size(920, 620);
            StartPosition = cfg.HasWindowBounds
                ? FormStartPosition.Manual
                : FormStartPosition.CenterScreen;
            Size = new Size(Math.Max(920, cfg.WindowWidth), Math.Max(620, cfg.WindowHeight));
            if (cfg.HasWindowBounds)
            {
                Location = ClampToVisibleScreen(new Point(cfg.WindowLeft, cfg.WindowTop), Size);
            }
            if (cfg.WindowMaximized)
            {
                WindowState = FormWindowState.Maximized;
            }

            ApplyWindowThemeColors(_isDark);
            Padding = WindowState == FormWindowState.Maximized ? new Padding(0) : new Padding(1);

            Icon appIcon = LoadEmbeddedIcon();
            if (appIcon != null)
            {
                Icon = appIcon;
            }

            _webView = new WebView2
            {
                Dock = DockStyle.Fill,
                DefaultBackgroundColor = _isDark ? Color.FromArgb(16, 18, 25) : Color.White,
            };
            Controls.Add(_webView);

            _trayIcon = CreateTrayIcon(appIcon);

            Shown += OnWindowShown;
            SizeChanged += OnWindowSizeChanged;
            Activated += OnWindowActivated;
            FormClosing += OnWindowClosing;

            if (_activateEvent != null)
            {
                StartActivateListener();
            }
        }

        protected override CreateParams CreateParams
        {
            get
            {
                CreateParams cp = base.CreateParams;
                cp.Style |= WS_THICKFRAME | WS_CAPTION | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU;
                return cp;
            }
        }

        protected override void OnHandleCreated(EventArgs e)
        {
            base.OnHandleCreated(e);
            ApplyDwmChrome(_isDark);
        }

        private void ApplyDwmChrome(bool dark)
        {
            try
            {
                MARGINS margins = new MARGINS { Left = 1, Right = 1, Top = 1, Bottom = 1 };
                DwmExtendFrameIntoClientArea(Handle, ref margins);
            }
            catch { }

            try
            {
                int cornerPref = DWMWCP_ROUND;
                DwmSetWindowAttribute(Handle, DWMWA_WINDOW_CORNER_PREFERENCE, ref cornerPref, sizeof(int));
            }
            catch { }

            try
            {
                int darkVal = dark ? 1 : 0;
                DwmSetWindowAttribute(Handle, DWMWA_USE_IMMERSIVE_DARK_MODE, ref darkVal, sizeof(int));
            }
            catch { }
        }

        private void ApplyWindowThemeColors(bool dark)
        {
            _isDark = dark;
            BackColor = dark ? Color.FromArgb(37, 40, 54) : Color.FromArgb(228, 231, 238);
            if (_webView != null)
            {
                _webView.DefaultBackgroundColor = dark ? Color.FromArgb(16, 18, 25) : Color.White;
            }
            if (IsHandleCreated)
            {
                ApplyDwmChrome(dark);
            }
        }

        protected override void WndProc(ref Message m)
        {
            if (m.Msg == WM_NCCALCSIZE && m.WParam != IntPtr.Zero)
            {
                if (WindowState == FormWindowState.Maximized)
                {
                    NCCALCSIZE_PARAMS nc = (NCCALCSIZE_PARAMS)Marshal.PtrToStructure(m.LParam, typeof(NCCALCSIZE_PARAMS));
                    int frameX = GetSystemMetrics(32 /* SM_CXFRAME */) + GetSystemMetrics(92 /* SM_CXPADDEDBORDER */);
                    int frameY = GetSystemMetrics(33 /* SM_CYFRAME */) + GetSystemMetrics(92 /* SM_CXPADDEDBORDER */);
                    nc.rgrc0.Left += frameX;
                    nc.rgrc0.Top += frameY;
                    nc.rgrc0.Right -= frameX;
                    nc.rgrc0.Bottom -= frameY;
                    Marshal.StructureToPtr(nc, m.LParam, false);
                }
                m.Result = IntPtr.Zero;
                return;
            }

            if (m.Msg == WM_NCHITTEST && WindowState == FormWindowState.Normal)
            {
                int x = unchecked((short)(long)m.LParam);
                int y = unchecked((short)((long)m.LParam >> 16));
                Point pt = PointToClient(new Point(x, y));

                bool left = pt.X <= ResizeBorderPx;
                bool right = pt.X >= ClientSize.Width - ResizeBorderPx;
                bool top = pt.Y <= ResizeBorderPx;
                bool bottom = pt.Y >= ClientSize.Height - ResizeBorderPx;

                if (top && left) { m.Result = (IntPtr)HTTOPLEFT; return; }
                if (top && right) { m.Result = (IntPtr)HTTOPRIGHT; return; }
                if (bottom && left) { m.Result = (IntPtr)HTBOTTOMLEFT; return; }
                if (bottom && right) { m.Result = (IntPtr)HTBOTTOMRIGHT; return; }
                if (left) { m.Result = (IntPtr)HTLEFT; return; }
                if (right) { m.Result = (IntPtr)HTRIGHT; return; }
                if (top) { m.Result = (IntPtr)HTTOP; return; }
                if (bottom) { m.Result = (IntPtr)HTBOTTOM; return; }
            }

            base.WndProc(ref m);
        }

        private async void OnWindowShown(object sender, EventArgs e)
        {
            try
            {
                await InitializeWebViewAsync();
            }
            catch (Exception ex)
            {
                MessageBox.Show(
                    "初始化桌面渲染引擎失败：" + ex.Message + "\n\n请确认系统已安装 Microsoft Edge WebView2 运行时。",
                    "Dreamina Studio",
                    MessageBoxButtons.OK,
                    MessageBoxIcon.Error
                );
            }
        }

        private async Task InitializeWebViewAsync()
        {
            string userDataDir = Path.Combine(_configStore.GetAppDataRoot(), "WebView2");
            Directory.CreateDirectory(userDataDir);

            CoreWebView2Environment env = await CoreWebView2Environment.CreateAsync(null, userDataDir);
            await _webView.EnsureCoreWebView2Async(env);

            CoreWebView2 core = _webView.CoreWebView2;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultScriptDialogsEnabled = true;
            // A desktop app has no Find bar, Print, Reload or zoom keys. Editing keys
            // (copy, paste, undo, select all) stay enabled.
            try { core.Settings.AreBrowserAcceleratorKeysEnabled = false; } catch { }
            try { core.Settings.IsSwipeNavigationEnabled = false; } catch { }
            try { core.Settings.IsPinchZoomEnabled = false; } catch { }
            core.ContextMenuRequested += OnContextMenuRequested;

            DesktopConfig cfg = _configStore.GetSnapshot();
            var infoObj = new Dictionary<string, object>
            {
                { "platform", "windows" },
                { "arch", "x64" },
                { "versionName", _versionName },
                { "versionCode", _versionCode },
                { "webVersion", _otaManager.ActiveVersion },
                { "webVersionLabel", _otaManager.ActiveLabel },
                { "pendingWebVersion", _otaManager.PendingVersion },
                { "pendingWebVersionLabel", _otaManager.PendingLabel },
                { "localDevAvailable", _localDevUpdater.IsAvailable },
                { "localWebLabel", _localDevUpdater.ActiveLabel },
                { "localWebHash", _localDevUpdater.ActiveShortHash },
                { "serverUrl", cfg.ServerUrl },
                { "apiPrefix", cfg.ApiPrefix },
                { "closeToTray", cfg.CloseToTray },
                { "autoCheckUpdates", cfg.AutoCheckUpdates },
                { "shortcut", DesktopShortcutManager.GetShortcutStatus() },
            };
            string initScript =
                "window.__DREAMINA_DESKTOP__ = true;" +
                "window.__DREAMINA_DESKTOP_INFO__ = " + _json.Serialize(infoObj) + ";";
            await core.AddScriptToExecuteOnDocumentCreatedAsync(initScript);

            core.WebMessageReceived += OnWebMessageReceived;
            core.NewWindowRequested += OnNewWindowRequested;
            core.NavigationStarting += OnNavigationStarting;
            core.ProcessFailed += OnWebViewProcessFailed;

            _webViewReady = true;
            core.Navigate(_proxyServer.BaseUrl + "/");
        }

        private void OnWebViewProcessFailed(object sender, CoreWebView2ProcessFailedEventArgs e)
        {
            try
            {
                if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited)
                {
                    return;
                }
                if (_webView != null && _webView.CoreWebView2 != null)
                {
                    _webView.Reload();
                }
            }
            catch { }
        }

        private void OnWindowActivated(object sender, EventArgs e)
        {
            EmitJsEvent("appResume", new Dictionary<string, object> { { "active", true } });
        }

        private void StartActivateListener()
        {
            var thread = new Thread(() =>
            {
                WaitHandle[] handles = new WaitHandle[] { _activateEvent, _shutdownEvent.WaitHandle };
                while (!_shutdownEvent.IsSet)
                {
                    try
                    {
                        int signaled = WaitHandle.WaitAny(handles);
                        if (signaled == 0 && !IsDisposed)
                        {
                            BeginInvoke((Action)(() => BringToFrontWindow()));
                        }
                        else
                        {
                            break;
                        }
                    }
                    catch
                    {
                        break;
                    }
                }
            });
            thread.IsBackground = true;
            thread.Start();
        }

        private void OnNavigationStarting(object sender, CoreWebView2NavigationStartingEventArgs e)
        {
            string uriStr = e.Uri ?? "";
            if (uriStr.StartsWith(_proxyServer.BaseUrl, StringComparison.OrdinalIgnoreCase) ||
                uriStr.StartsWith("about:", StringComparison.OrdinalIgnoreCase) ||
                uriStr.StartsWith("blob:", StringComparison.OrdinalIgnoreCase) ||
                uriStr.StartsWith("data:", StringComparison.OrdinalIgnoreCase))
            {
                return;
            }

            if (uriStr.StartsWith("http://", StringComparison.OrdinalIgnoreCase) ||
                uriStr.StartsWith("https://", StringComparison.OrdinalIgnoreCase))
            {
                e.Cancel = true;
                OpenExternalUrlSafe(uriStr);
            }
        }

        // The browser menu (Back, Reload, Save as, Print, Inspect) does not belong in a
        // desktop app. Text fields and selected text keep their editing commands;
        // everywhere else the page shows no menu.
        private static readonly HashSet<string> AllowedContextMenuItems = new HashSet<string>(StringComparer.OrdinalIgnoreCase)
        {
            "undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "selectAll", "emoji", "spellCheck",
        };

        private void OnContextMenuRequested(object sender, CoreWebView2ContextMenuRequestedEventArgs e)
        {
            try
            {
                CoreWebView2ContextMenuTarget target = e.ContextMenuTarget;
                if (target == null || (!target.IsEditable && !target.HasSelection))
                {
                    e.Handled = true;
                    return;
                }

                IList<CoreWebView2ContextMenuItem> items = e.MenuItems;
                for (int i = items.Count - 1; i >= 0; i--)
                {
                    CoreWebView2ContextMenuItem item = items[i];
                    bool keep = item.Kind == CoreWebView2ContextMenuItemKind.Separator
                        || AllowedContextMenuItems.Contains(item.Name ?? "")
                        || (target.IsEditable && item.Kind == CoreWebView2ContextMenuItemKind.Submenu && string.Equals(item.Name, "spellCheck", StringComparison.OrdinalIgnoreCase));
                    if (!keep) items.RemoveAt(i);
                }

                // Drop leading, trailing and doubled separators left by the filter.
                for (int i = items.Count - 1; i >= 0; i--)
                {
                    bool separator = items[i].Kind == CoreWebView2ContextMenuItemKind.Separator;
                    bool edge = i == 0 || i == items.Count - 1;
                    bool doubled = i > 0 && items[i - 1].Kind == CoreWebView2ContextMenuItemKind.Separator;
                    if (separator && (edge || doubled)) items.RemoveAt(i);
                }

                if (items.Count == 0) e.Handled = true;
            }
            catch
            {
                e.Handled = true;
            }
        }

        private void StartWindowResize(string edge)
        {
            if (WindowState != FormWindowState.Normal) return;
            int hit;
            switch ((edge ?? "").ToLowerInvariant())
            {
                case "left": hit = HTLEFT; break;
                case "right": hit = HTRIGHT; break;
                case "top": hit = HTTOP; break;
                case "bottom": hit = HTBOTTOM; break;
                case "top-left": hit = HTTOPLEFT; break;
                case "top-right": hit = HTTOPRIGHT; break;
                case "bottom-left": hit = HTBOTTOMLEFT; break;
                case "bottom-right": hit = HTBOTTOMRIGHT; break;
                default: return;
            }
            ReleaseCapture();
            SendMessage(Handle, WM_NCLBUTTONDOWN, (IntPtr)hit, IntPtr.Zero);
        }

        private void OnNewWindowRequested(object sender, CoreWebView2NewWindowRequestedEventArgs e)
        {
            e.Handled = true;
            if (!string.IsNullOrEmpty(e.Uri))
            {
                OpenExternalUrlSafe(e.Uri);
            }
        }

        private void OnWindowSizeChanged(object sender, EventArgs e)
        {
            bool maximized = WindowState == FormWindowState.Maximized;
            Padding = maximized ? new Padding(0) : new Padding(1);
            EmitJsEvent("windowState", new Dictionary<string, object> { { "maximized", maximized } });
        }

        private void OnWindowClosing(object sender, FormClosingEventArgs e)
        {
            if (e.CloseReason == CloseReason.UserClosing && !_forceExit && _configStore.GetSnapshot().CloseToTray)
            {
                e.Cancel = true;
                Hide();
                if (!_shownTrayHideTip)
                {
                    _shownTrayHideTip = true;
                    ShowTrayBalloon("Dreamina Studio", "程序已最小化到系统托盘，双击托盘图标可重新打开。");
                }
                return;
            }

            try
            {
                _shutdownEvent.Set();
            }
            catch { }

            try
            {
                _updateManager.Dispose();
            }
            catch { }

            try
            {
                Rectangle bounds = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
                _configStore.SaveWindowBounds(bounds.Left, bounds.Top, bounds.Width, bounds.Height, WindowState == FormWindowState.Maximized);
            }
            catch { }

            try
            {
                if (_trayIcon != null)
                {
                    _trayIcon.Visible = false;
                    _trayIcon.Dispose();
                }
            }
            catch { }
        }

        private void ForceExitApplication()
        {
            _forceExit = true;
            Close();
        }

        private async void OnWebMessageReceived(object sender, CoreWebView2WebMessageReceivedEventArgs e)
        {
            string raw;
            try
            {
                raw = e.TryGetWebMessageAsString();
            }
            catch
            {
                return;
            }
            if (string.IsNullOrEmpty(raw)) return;

            Dictionary<string, object> req;
            try
            {
                req = _json.Deserialize<Dictionary<string, object>>(raw);
            }
            catch
            {
                return;
            }
            if (req == null) return;

            string id = req.ContainsKey("id") && req["id"] != null ? Convert.ToString(req["id"]) : "";
            string method = req.ContainsKey("method") && req["method"] != null ? Convert.ToString(req["method"]) : "";
            Dictionary<string, object> p = req.ContainsKey("params")
                ? req["params"] as Dictionary<string, object>
                : new Dictionary<string, object>();
            if (p == null) p = new Dictionary<string, object>();

            try
            {
                object result = await DispatchRpcAsync(method, p);
                if (!string.IsNullOrEmpty(id))
                {
                    SendRpcReply(id, result, null);
                }
            }
            catch (Exception ex)
            {
                if (!string.IsNullOrEmpty(id))
                {
                    SendRpcReply(id, null, ex.Message);
                }
            }
        }

        private async Task<object> DispatchRpcAsync(string method, Dictionary<string, object> p)
        {
            switch (method)
            {
                case "window:startDrag":
                    ReleaseCapture();
                    SendMessage(Handle, WM_NCLBUTTONDOWN, (IntPtr)HTCAPTION, IntPtr.Zero);
                    return new Dictionary<string, object> { { "ok", true } };

                case "window:startResize":
                    StartWindowResize(GetStr(p, "edge"));
                    return new Dictionary<string, object> { { "ok", true } };

                case "window:minimize":
                    WindowState = FormWindowState.Minimized;
                    return new Dictionary<string, object> { { "ok", true } };

                case "window:toggleMaximize":
                    WindowState = WindowState == FormWindowState.Maximized
                        ? FormWindowState.Normal
                        : FormWindowState.Maximized;
                    return new Dictionary<string, object> { { "maximized", WindowState == FormWindowState.Maximized } };

                case "window:close":
                    Close();
                    return new Dictionary<string, object> { { "ok", true } };

                case "window:getState":
                    return new Dictionary<string, object> { { "maximized", WindowState == FormWindowState.Maximized } };

                case "window:syncTheme":
                    bool dark = p.ContainsKey("dark") && Convert.ToBoolean(p["dark"]);
                    _configStore.SetTheme(dark);
                    ApplyWindowThemeColors(dark);
                    return new Dictionary<string, object> { { "ok", true } };

                case "app:getInfo":
                    DesktopConfig infoCfg = _configStore.GetSnapshot();
                    return new Dictionary<string, object>
                    {
                        { "isNative", true },
                        { "platform", "windows" },
                        { "arch", "x64" },
                        { "versionName", _versionName },
                        { "versionCode", _versionCode },
                        { "webVersion", _otaManager.ActiveVersion },
                        { "webVersionLabel", _otaManager.ActiveLabel },
                        { "pendingWebVersion", _otaManager.PendingVersion },
                        { "pendingWebVersionLabel", _otaManager.PendingLabel },
                        { "localDevAvailable", _localDevUpdater.IsAvailable },
                        { "localWebLabel", _localDevUpdater.ActiveLabel },
                        { "localWebHash", _localDevUpdater.ActiveShortHash },
                        { "serverUrl", infoCfg.ServerUrl },
                        { "apiPrefix", infoCfg.ApiPrefix },
                        { "closeToTray", infoCfg.CloseToTray },
                        { "autoCheckUpdates", infoCfg.AutoCheckUpdates },
                        { "shortcut", DesktopShortcutManager.GetShortcutStatus() },
                        { "presets", _configStore.GetPresets() },
                    };

                case "server:getConfig":
                    DesktopConfig sc = _configStore.GetSnapshot();
                    return new Dictionary<string, object>
                    {
                        { "serverUrl", sc.ServerUrl },
                        { "apiPrefix", sc.ApiPrefix },
                        { "presets", _configStore.GetPresets() },
                    };

                case "server:setConfig":
                    string nextUrl = GetStr(p, "serverUrl");
                    string nextPrefix = p.ContainsKey("apiPrefix") && p["apiPrefix"] != null ? Convert.ToString(p["apiPrefix"]) : null;
                    DesktopConfig saved = _configStore.SetServer(nextUrl, nextPrefix);
                    return new Dictionary<string, object>
                    {
                        { "serverUrl", saved.ServerUrl },
                        { "apiPrefix", saved.ApiPrefix },
                        { "presets", _configStore.GetPresets() },
                    };

                case "server:probe":
                    ServerProbeResult probe = await _configStore.ProbeAsync(GetStr(p, "serverUrl"));
                    return new Dictionary<string, object>
                    {
                        { "ok", probe.Ok },
                        { "serverUrl", probe.ServerUrl },
                        { "apiPrefix", probe.ApiPrefix },
                        { "message", probe.Message },
                    };

                case "file:getDownloadDir":
                    return new Dictionary<string, object> { { "path", _configStore.GetDefaultDownloadDir() } };

                case "file:resetDownloadDir":
                    _configStore.SetDownloadDir("");
                    return new Dictionary<string, object> { { "path", _configStore.GetDefaultDownloadDir() } };

                case "file:chooseDownloadDir":
                    using (var dialog = new FolderBrowserDialog())
                    {
                        dialog.Description = "选择 Dreamina Studio 默认作品保存文件夹";
                        dialog.SelectedPath = _configStore.GetDefaultDownloadDir();
                        if (dialog.ShowDialog(this) == DialogResult.OK && !string.IsNullOrEmpty(dialog.SelectedPath))
                        {
                            _configStore.SetDownloadDir(dialog.SelectedPath);
                            return new Dictionary<string, object> { { "path", dialog.SelectedPath }, { "cancelled", false } };
                        }
                        return new Dictionary<string, object> { { "path", _configStore.GetDefaultDownloadDir() }, { "cancelled", true } };
                    }

                case "file:saveMedia":
                    return await SaveMediaAsync(p);

                case "file:revealInExplorer":
                    string revealPath = GetStr(p, "path");
                    if (!string.IsNullOrEmpty(revealPath) && File.Exists(revealPath))
                    {
                        Process.Start("explorer.exe", "/select,\"" + revealPath.Replace("\"", "") + "\"");
                        return new Dictionary<string, object> { { "ok", true } };
                    }
                    if (!string.IsNullOrEmpty(revealPath) && Directory.Exists(revealPath))
                    {
                        Process.Start("explorer.exe", "\"" + revealPath.Replace("\"", "") + "\"");
                        return new Dictionary<string, object> { { "ok", true } };
                    }
                    return new Dictionary<string, object> { { "ok", false } };

                case "shell:openExternal":
                    OpenExternalUrlSafe(GetStr(p, "url"));
                    return new Dictionary<string, object> { { "ok", true } };

                case "notify:show":
                    ShowTrayBalloon(GetStr(p, "title"), GetStr(p, "body"));
                    return new Dictionary<string, object> { { "ok", true } };

                case "update:downloadAndInstall":
                case "update:downloadAndRun":
                    return await DownloadAndInstallUpdateAsync(p);

                case "update:cancelDownload":
                    return new Dictionary<string, object> { { "cancelled", _updateManager.CancelDownload() } };

                case "ota:download":
                    return await DownloadOtaAsync(p);

                case "ota:apply":
                    int newWebVer = _otaManager.ApplyPendingNow();
                    string rawHash = GetStr(p, "hash");
                    string normalizedHash = "";
                    if (!string.IsNullOrWhiteSpace(rawHash))
                    {
                        normalizedHash = rawHash.StartsWith("#", StringComparison.Ordinal) ? rawHash : "#" + rawHash;
                    }
                    if (_webView != null && _webView.CoreWebView2 != null)
                    {
                        _webView.CoreWebView2.Navigate(_proxyServer.BaseUrl + "/?ota=" + newWebVer + normalizedHash);
                    }
                    return new Dictionary<string, object> { { "applied", true }, { "webVersion", newWebVer } };

                case "ota:confirm":
                    return _otaManager.ConfirmActive();

                case "ota:reset":
                    _otaManager.ResetToBundled(_versionCode);
                    _localDevUpdater.Reset(_proxyServer, _otaManager);
                    if (_webView != null && _webView.CoreWebView2 != null)
                    {
                        _webView.CoreWebView2.Navigate(_proxyServer.BaseUrl + "/");
                    }
                    return new Dictionary<string, object> { { "reset", true } };

                case "localUpdate:check":
                    bool allowBuild = p.ContainsKey("allowBuild") && Convert.ToBoolean(p["allowBuild"]);
                    return await _localDevUpdater.CheckAsync(allowBuild);

                case "localUpdate:apply":
                    Dictionary<string, object> applied = _localDevUpdater.ApplyPending(_proxyServer);
                    if (applied.ContainsKey("applied") && Convert.ToBoolean(applied["applied"]))
                    {
                        string localHash = GetStr(p, "hash");
                        string normalizedLocalHash = "";
                        if (!string.IsNullOrWhiteSpace(localHash))
                        {
                            normalizedLocalHash = localHash.StartsWith("#", StringComparison.Ordinal) ? localHash : "#" + localHash;
                        }
                        string shortHash = applied.ContainsKey("shortHash") && applied["shortHash"] != null
                            ? Convert.ToString(applied["shortHash"])
                            : "local";
                        if (_webView != null && _webView.CoreWebView2 != null)
                        {
                            _webView.CoreWebView2.Navigate(_proxyServer.BaseUrl + "/?localUpdate=" + Uri.EscapeDataString(shortHash) + normalizedLocalHash);
                        }
                    }
                    return applied;

                case "desktop:getShortcutStatus":
                    return DesktopShortcutManager.GetShortcutStatus();

                case "desktop:createShortcut":
                    bool includeStartMenu = !p.ContainsKey("includeStartMenu") || Convert.ToBoolean(p["includeStartMenu"]);
                    return DesktopShortcutManager.InstallToDesktop(includeStartMenu);

                case "desktop:removeShortcut":
                    return DesktopShortcutManager.RemoveDesktopShortcut();

                case "desktop:getPreferences":
                    DesktopConfig prefSnap = _configStore.GetSnapshot();
                    return new Dictionary<string, object>
                    {
                        { "closeToTray", prefSnap.CloseToTray },
                        { "autoCheckUpdates", prefSnap.AutoCheckUpdates },
                    };

                case "desktop:setPreferences":
                    bool? nextCloseToTray = p.ContainsKey("closeToTray") && p["closeToTray"] != null
                        ? (bool?)Convert.ToBoolean(p["closeToTray"])
                        : null;
                    bool? nextAutoCheck = p.ContainsKey("autoCheckUpdates") && p["autoCheckUpdates"] != null
                        ? (bool?)Convert.ToBoolean(p["autoCheckUpdates"])
                        : null;
                    DesktopConfig updatedPref = _configStore.SetPreferences(nextCloseToTray, nextAutoCheck);
                    return new Dictionary<string, object>
                    {
                        { "closeToTray", updatedPref.CloseToTray },
                        { "autoCheckUpdates", updatedPref.AutoCheckUpdates },
                    };

                default:
                    throw new InvalidOperationException("未知桌面桥接方法：" + method);
            }
        }

        private async Task<object> SaveMediaAsync(Dictionary<string, object> p)
        {
            string filename = SanitizeFileName(GetStr(p, "filename"));
            if (string.IsNullOrEmpty(filename)) filename = "dreamina_output";
            string url = GetStr(p, "url");
            string base64Data = GetStr(p, "base64Data");
            string authToken = GetStr(p, "authToken");

            string targetDir = _configStore.GetDefaultDownloadDir();
            Directory.CreateDirectory(targetDir);
            string targetPath = EnsureUniquePath(Path.Combine(targetDir, filename));

            if (!string.IsNullOrEmpty(base64Data))
            {
                byte[] bytes = Convert.FromBase64String(base64Data);
                File.WriteAllBytes(targetPath, bytes);
            }
            else if (!string.IsNullOrEmpty(url))
            {
                string resolvedUrl = url;
                if (resolvedUrl.StartsWith("/"))
                {
                    resolvedUrl = _proxyServer.BaseUrl + resolvedUrl;
                }
                using (var req = new HttpRequestMessage(HttpMethod.Get, resolvedUrl))
                {
                    if (!string.IsNullOrEmpty(authToken))
                    {
                        req.Headers.TryAddWithoutValidation("Authorization", "Bearer " + authToken);
                    }
                    using (var resp = await _downloadClient.SendAsync(req, HttpCompletionOption.ResponseHeadersRead))
                    {
                        resp.EnsureSuccessStatusCode();
                        string tmp = targetPath + ".part";
                        try
                        {
                            using (Stream src = await resp.Content.ReadAsStreamAsync())
                            using (FileStream dst = File.Create(tmp))
                            {
                                await src.CopyToAsync(dst);
                            }
                            if (File.Exists(targetPath)) File.Delete(targetPath);
                            File.Move(tmp, targetPath);
                        }
                        catch
                        {
                            try { if (File.Exists(tmp)) File.Delete(tmp); } catch { }
                            throw;
                        }
                    }
                }
            }
            else
            {
                throw new InvalidOperationException("没有可保存的媒体文件。");
            }

            string dirName = Path.GetFileName(targetDir.TrimEnd('\\', '/'));
            if (string.IsNullOrEmpty(dirName)) dirName = targetDir;
            return new Dictionary<string, object>
            {
                { "cancelled", false },
                { "filePath", targetPath },
                { "filename", Path.GetFileName(targetPath) },
                { "locationLabel", dirName },
            };
        }

        private async Task<object> DownloadAndInstallUpdateAsync(Dictionary<string, object> p)
        {
            string rawUrl = GetStr(p, "url");
            string expectedSha = GetStr(p, "sha256").ToLowerInvariant();
            string fileName = SanitizeFileName(GetStr(p, "fileName"));
            int versionCode = 0;
            if (p.ContainsKey("versionCode") && p["versionCode"] != null)
            {
                try { versionCode = Convert.ToInt32(p["versionCode"]); } catch { versionCode = 0; }
            }

            string resolvedUrl = _proxyServer.ResolveUpstreamUrl(rawUrl);
            if (string.IsNullOrEmpty(resolvedUrl))
            {
                throw new InvalidOperationException("未获取到桌面端更新包下载地址。");
            }

            Dictionary<string, object> staged = await _updateManager.DownloadAndStageExeAsync(
                resolvedUrl,
                fileName,
                expectedSha,
                versionCode,
                evt => EmitJsEvent("appUpdateProgress", evt)
            );

            object statusObj;
            if (staged != null && staged.TryGetValue("status", out statusObj) && string.Equals(Convert.ToString(statusObj), "cancelled", StringComparison.OrdinalIgnoreCase))
            {
                return staged;
            }

            string stagedPath = staged != null && staged.ContainsKey("path") ? Convert.ToString(staged["path"]) : "";
            _updateManager.LaunchSelfReplaceAndExit(stagedPath, () => BeginInvoke((Action)(() => ForceExitApplication())));
            return staged;
        }

        private async Task<object> DownloadOtaAsync(Dictionary<string, object> p)
        {
            string rawUrl = GetStr(p, "url");
            string label = GetStr(p, "label");
            string expectedSha = GetStr(p, "sha256");
            int bundleVersion = 0;
            if (p.ContainsKey("bundleVersion") && p["bundleVersion"] != null)
            {
                try { bundleVersion = Convert.ToInt32(p["bundleVersion"]); } catch { bundleVersion = 0; }
            }

            string resolvedUrl = _proxyServer.ResolveUpstreamUrl(rawUrl);
            return await _otaManager.DownloadAndStageAsync(
                resolvedUrl,
                bundleVersion,
                label,
                expectedSha,
                _downloadClient,
                evt => EmitJsEvent("otaUpdateProgress", evt)
            );
        }

        private void SendRpcReply(string id, object result, string error)
        {
            if (!_webViewReady || _webView.CoreWebView2 == null) return;
            var payload = new Dictionary<string, object> { { "id", id } };
            if (error != null) payload["error"] = error;
            else payload["result"] = result;
            string serialized = _json.Serialize(payload);
            string script = "window.__dreaminaDesktopReceive && window.__dreaminaDesktopReceive(" + serialized + ");";
            ExecuteScriptSafe(script);
        }

        private void EmitJsEvent(string eventName, object payload)
        {
            if (!_webViewReady || _webView.CoreWebView2 == null) return;
            var evt = new Dictionary<string, object>
            {
                { "event", eventName },
                { "payload", payload },
            };
            string script = "window.__dreaminaDesktopEvent && window.__dreaminaDesktopEvent(" + _json.Serialize(evt) + ");";
            ExecuteScriptSafe(script);
        }

        private void ExecuteScriptSafe(string script)
        {
            try
            {
                if (IsDisposed || !_webViewReady) return;
                if (InvokeRequired)
                {
                    BeginInvoke((Action)(() => ExecuteScriptSafe(script)));
                    return;
                }
                if (_webView != null && _webView.CoreWebView2 != null)
                {
                    _webView.CoreWebView2.ExecuteScriptAsync(script);
                }
            }
            catch { }
        }

        private NotifyIcon CreateTrayIcon(Icon appIcon)
        {
            var menu = new ContextMenuStrip();
            var openItem = new ToolStripMenuItem("打开 Dreamina Studio");
            openItem.Font = new Font(openItem.Font, FontStyle.Bold);
            openItem.Click += (s, e) => BringToFrontWindow();

            var checkUpdateItem = new ToolStripMenuItem("检查更新…");
            checkUpdateItem.Click += (s, e) =>
            {
                BringToFrontWindow();
                EmitJsEvent("trayCheckUpdate", new Dictionary<string, object> { { "source", "tray" } });
            };

            var placeDesktopItem = new ToolStripMenuItem("放到桌面（创建快捷方式）");
            placeDesktopItem.Click += (s, e) =>
            {
                try
                {
                    DesktopShortcutManager.InstallToDesktop(true);
                    ShowTrayBalloon("Dreamina Studio", "已在桌面和开始菜单创建 Dreamina Studio 快捷方式。");
                    EmitJsEvent("shortcutChanged", DesktopShortcutManager.GetShortcutStatus());
                }
                catch (Exception ex)
                {
                    ShowTrayBalloon("Dreamina Studio", "创建桌面快捷方式失败：" + ex.Message);
                }
            };

            var openDirItem = new ToolStripMenuItem("打开作品保存文件夹");
            openDirItem.Click += (s, e) =>
            {
                try
                {
                    string dir = _configStore.GetDefaultDownloadDir();
                    Directory.CreateDirectory(dir);
                    Process.Start("explorer.exe", "\"" + dir.Replace("\"", "") + "\"");
                }
                catch { }
            };

            var exitItem = new ToolStripMenuItem("退出 Dreamina Studio");
            exitItem.Click += (s, e) => ForceExitApplication();

            menu.Items.Add(openItem);
            menu.Items.Add(checkUpdateItem);
            menu.Items.Add(placeDesktopItem);
            menu.Items.Add(openDirItem);
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add(exitItem);

            var tray = new NotifyIcon
            {
                Text = "Dreamina Studio",
                Icon = appIcon ?? SystemIcons.Application,
                ContextMenuStrip = menu,
                Visible = true,
            };
            tray.DoubleClick += (s, e) => BringToFrontWindow();
            return tray;
        }

        public void BringToFrontWindow()
        {
            if (IsDisposed) return;
            if (!Visible) Show();
            if (WindowState == FormWindowState.Minimized)
            {
                WindowState = FormWindowState.Normal;
                try { ShowWindow(Handle, SW_RESTORE); } catch { }
            }
            Show();
            Activate();
            try { SetForegroundWindow(Handle); } catch { }
        }

        private void ShowTrayBalloon(string title, string body)
        {
            if (_trayIcon == null || string.IsNullOrEmpty(body)) return;
            try
            {
                _trayIcon.BalloonTipTitle = string.IsNullOrEmpty(title) ? "Dreamina Studio" : title;
                _trayIcon.BalloonTipText = body;
                _trayIcon.BalloonTipIcon = ToolTipIcon.Info;
                _trayIcon.ShowBalloonTip(4000);
            }
            catch { }
        }

        private static Icon LoadEmbeddedIcon()
        {
            try
            {
                var asm = System.Reflection.Assembly.GetExecutingAssembly();
                foreach (string name in asm.GetManifestResourceNames())
                {
                    if (name.EndsWith("dreamina.ico", StringComparison.OrdinalIgnoreCase))
                    {
                        using (Stream s = asm.GetManifestResourceStream(name))
                        {
                            if (s != null) return new Icon(s);
                        }
                    }
                }
            }
            catch { }
            return null;
        }

        private static void OpenExternalUrlSafe(string url)
        {
            Uri uri;
            if (!Uri.TryCreate(url, UriKind.Absolute, out uri)) return;
            if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps) return;
            try
            {
                Process.Start(new ProcessStartInfo { FileName = uri.AbsoluteUri, UseShellExecute = true });
            }
            catch { }
        }

        private static string GetStr(Dictionary<string, object> map, string key)
        {
            object val;
            if (map != null && map.TryGetValue(key, out val) && val != null)
            {
                return Convert.ToString(val);
            }
            return "";
        }

        private static string SanitizeFileName(string name)
        {
            if (string.IsNullOrWhiteSpace(name)) return "";
            string s = Path.GetFileName(name.Trim());
            foreach (char bad in Path.GetInvalidFileNameChars())
            {
                s = s.Replace(bad, '_');
            }
            return s.Trim('.', ' ');
        }

        private static string EnsureUniquePath(string fullPath)
        {
            if (!File.Exists(fullPath)) return fullPath;
            string dir = Path.GetDirectoryName(fullPath);
            string stem = Path.GetFileNameWithoutExtension(fullPath);
            string ext = Path.GetExtension(fullPath);
            for (int i = 1; i < 9999; i++)
            {
                string candidate = Path.Combine(dir, stem + "_" + i + ext);
                if (!File.Exists(candidate)) return candidate;
            }
            return fullPath;
        }

        private static Point ClampToVisibleScreen(Point pt, Size size)
        {
            Rectangle area = Screen.FromRectangle(new Rectangle(pt, size)).WorkingArea;
            int x = Math.Max(area.Left, Math.Min(pt.X, area.Right - Math.Min(size.Width, area.Width)));
            int y = Math.Max(area.Top, Math.Min(pt.Y, area.Bottom - Math.Min(size.Height, area.Height)));
            return new Point(x, y);
        }
    }
}
