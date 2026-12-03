using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Windows.Forms;

namespace DreaminaStudio.Desktop
{
    internal static class Program
    {
        public static string AppVersionName { get { return BuildVersion.VersionName; } }
        public static int AppVersionCode { get { return BuildVersion.VersionCode; } }

        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        private static extern bool SetDllDirectory(string lpPathName);

        [DllImport("user32.dll", SetLastError = true)]
        private static extern bool SetProcessDpiAwarenessContext(IntPtr dpiFlag);

        [DllImport("user32.dll")]
        private static extern bool SetProcessDPIAware();

        [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
        private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);

        private static readonly IntPtr DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = new IntPtr(-4);
        private const string ActivateEventName = "Local\\DreaminaStudio_Desktop_Activate_v1";

        [STAThread]
        private static void Main(string[] args)
        {
            // Enable TLS 1.2 / 1.3 for modern HTTPS APIs (dreaminastudio.xyz).
            try
            {
                ServicePointManager.SecurityProtocol =
                    SecurityProtocolType.Tls12 | (SecurityProtocolType)12288 /* Tls13 */;
            }
            catch
            {
                ServicePointManager.SecurityProtocol = SecurityProtocolType.Tls12;
            }

            try
            {
                SetCurrentProcessExplicitAppUserModelID("DreaminaStudio.Desktop");
            }
            catch { }

            string cleanupStagedPath = null;
            if (args != null && args.Length > 0)
            {
                if (string.Equals(args[0], "--apply-update", StringComparison.OrdinalIgnoreCase))
                {
                    int oldPid = 0;
                    if (args.Length >= 2) int.TryParse(args[1], out oldPid);
                    string targetPath = args.Length >= 3 ? args[2] : "";
                    DesktopUpdateManager.RunApplyUpdateMode(oldPid, targetPath);
                    return;
                }
                if (string.Equals(args[0], "--install-shortcut-silent", StringComparison.OrdinalIgnoreCase))
                {
                    try
                    {
                        DesktopShortcutManager.InstallToDesktop(true);
                    }
                    catch (Exception ex)
                    {
                        Console.Error.WriteLine(ex.Message);
                        Environment.ExitCode = 1;
                    }
                    return;
                }
                if (string.Equals(args[0], "--cleanup-update", StringComparison.OrdinalIgnoreCase) && args.Length >= 2)
                {
                    cleanupStagedPath = args[1];
                }
            }

            EnablePerMonitorDpi();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);

            bool createdNew;
            using (var singleInstanceMutex = new Mutex(true, "Local\\DreaminaStudio_Desktop_SingleInstance_v1", out createdNew))
            {
                if (!createdNew)
                {
                    try
                    {
                        using (EventWaitHandle ev = EventWaitHandle.OpenExisting(ActivateEventName))
                        {
                            ev.Set();
                        }
                    }
                    catch
                    {
                        MessageBox.Show(
                            "Dreamina Studio 桌面端已在运行，请查看任务栏或系统托盘。",
                            "Dreamina Studio",
                            MessageBoxButtons.OK,
                            MessageBoxIcon.Information
                        );
                    }
                    return;
                }

                // Register embedded assembly & native WebView2Loader.dll BEFORE JITting WebView2 types.
                InstallEmbeddedAssemblyResolver();
                ExtractAndRegisterWebView2Loader();

                if (!string.IsNullOrEmpty(cleanupStagedPath))
                {
                    DesktopUpdateManager.CleanupStagedFilesAsync(cleanupStagedPath);
                }

                using (var activateEvent = new EventWaitHandle(false, EventResetMode.AutoReset, ActivateEventName))
                {
                    RunDesktopApplication(activateEvent);
                }
            }
        }

        private static void EnablePerMonitorDpi()
        {
            try
            {
                if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2))
                {
                    SetProcessDPIAware();
                }
            }
            catch
            {
                try { SetProcessDPIAware(); } catch { }
            }
        }

        private static void InstallEmbeddedAssemblyResolver()
        {
            AppDomain.CurrentDomain.AssemblyResolve += (sender, args) =>
            {
                string simpleName = new AssemblyName(args.Name).Name + ".dll";
                Assembly executing = Assembly.GetExecutingAssembly();
                foreach (string resName in executing.GetManifestResourceNames())
                {
                    if (resName.EndsWith(simpleName, StringComparison.OrdinalIgnoreCase))
                    {
                        using (Stream s = executing.GetManifestResourceStream(resName))
                        {
                            if (s == null) return null;
                            byte[] bytes = new byte[s.Length];
                            int read = 0;
                            while (read < bytes.Length)
                            {
                                int n = s.Read(bytes, read, bytes.Length - read);
                                if (n <= 0) break;
                                read += n;
                            }
                            return Assembly.Load(bytes);
                        }
                    }
                }
                return null;
            };
        }

        private static void ExtractAndRegisterWebView2Loader()
        {
            Assembly executing = Assembly.GetExecutingAssembly();
            string resName = null;
            foreach (string name in executing.GetManifestResourceNames())
            {
                if (name.EndsWith("WebView2Loader.dll", StringComparison.OrdinalIgnoreCase))
                {
                    resName = name;
                    break;
                }
            }
            if (resName == null) return;

            byte[] dllBytes;
            using (Stream s = executing.GetManifestResourceStream(resName))
            {
                if (s == null) return;
                using (var ms = new MemoryStream())
                {
                    s.CopyTo(ms);
                    dllBytes = ms.ToArray();
                }
            }

            string shortHash;
            using (var sha = SHA256.Create())
            {
                byte[] h = sha.ComputeHash(dllBytes);
                var sb = new StringBuilder(16);
                for (int i = 0; i < 6; i++) sb.Append(h[i].ToString("x2"));
                shortHash = sb.ToString();
            }

            string runtimeDir = Path.Combine(
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "DreaminaStudio",
                "runtime",
                shortHash
            );
            Directory.CreateDirectory(runtimeDir);
            string targetDll = Path.Combine(runtimeDir, "WebView2Loader.dll");
            if (!File.Exists(targetDll))
            {
                File.WriteAllBytes(targetDll, dllBytes);
            }
            SetDllDirectory(runtimeDir);
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static void RunDesktopApplication(EventWaitHandle activateEvent)
        {
            if (!CheckWebView2RuntimeInstalled())
            {
                DialogResult choice = MessageBox.Show(
                    "检测到当前系统尚未安装 Microsoft Edge WebView2 运行时。\n\n" +
                    "Dreamina Studio 桌面端依赖系统 WebView2 提供硬件加速 4K 视频播放与极简桌面界面。\n" +
                    "是否立即打开微软官方下载页面？（安装仅需约 10 秒）",
                    "Dreamina Studio · 需要 WebView2 运行时",
                    MessageBoxButtons.YesNo,
                    MessageBoxIcon.Information
                );
                if (choice == DialogResult.Yes)
                {
                    try
                    {
                        Process.Start(new ProcessStartInfo
                        {
                            FileName = "https://developer.microsoft.com/microsoft-edge/webview2/#download-section",
                            UseShellExecute = true,
                        });
                    }
                    catch { }
                }
                return;
            }

            var configStore = new ServerConfigStore();
            var otaManager = new DesktopOtaManager(configStore.GetAppDataRoot());
            otaManager.PrepareOnStartup(AppVersionCode);

            using (var proxy = new LocalProxyServer(configStore, otaManager))
            {
                proxy.Start();
                using (var window = new MainWindow(configStore, proxy, otaManager, activateEvent, AppVersionName, AppVersionCode))
                {
                    Application.Run(window);
                }
            }
        }

        [MethodImpl(MethodImplOptions.NoInlining)]
        private static bool CheckWebView2RuntimeInstalled()
        {
            try
            {
                string ver = Microsoft.Web.WebView2.Core.CoreWebView2Environment.GetAvailableBrowserVersionString();
                return !string.IsNullOrEmpty(ver);
            }
            catch
            {
                return false;
            }
        }
    }
}
