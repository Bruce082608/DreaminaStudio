using System;
using System.Drawing;
using System.IO;
using System.Net;
using System.Reflection;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

namespace DreaminaStudio.Desktop
{
    // No desktop integration in this fixture. MainWindow, its actual WebView2
    // control, bridge dispatch, settings and loopback proxy compile unchanged.
    internal static class BuildVersion { public const string LocalWorkspaceRoot = ""; }
    internal static class DesktopShortcutManager
    {
        public static string CanonicalExePath { get { throw new NotSupportedException(); } }
        public static void RefreshExistingShortcuts(string path) { throw new NotSupportedException(); }
        public static object GetShortcutStatus() { return new { installed = false }; }
        public static object InstallToDesktop(bool includeStartMenu) { throw new NotSupportedException(); }
        public static object RemoveDesktopShortcut() { throw new NotSupportedException(); }
    }

    internal sealed class NotifyIcon : IDisposable
    {
        public string Text, BalloonTipText, BalloonTipTitle;
        public Icon Icon;
        public ToolTipIcon BalloonTipIcon;
        public ContextMenuStrip ContextMenuStrip;
        public bool Visible;
        public event EventHandler DoubleClick { add { } remove { } }
        public void ShowBalloonTip(int ms) { }
        public void Dispose() { ContextMenuStrip.Dispose(); }
    }

    // Apply to .NET HttpClient independently of the WebView request filter.
    internal sealed class FixtureProxy : IWebProxy
    {
        private readonly string[] origins;
        public FixtureProxy(params string[] values) { origins = values; }
        public ICredentials Credentials { get; set; }
        public bool IsBypassed(Uri address)
        {
            return Array.IndexOf(origins, address.GetLeftPart(UriPartial.Authority)) >= 0;
        }
        public Uri GetProxy(Uri address)
        {
            if (IsBypassed(address)) return address;
            throw new InvalidOperationException("Unexpected host request");
        }
    }

    internal static class WebViewHost
    {
        [STAThread]
        public static int Main(string[] args)
        {
            Console.OutputEncoding = new System.Text.UTF8Encoding(false);
            int code = 1;
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool started = false;
            Application.Idle += async delegate
            {
                if (started) return;
                started = true;
                try { await Exercise(args); code = 0; }
                catch (Exception ex) { Console.Error.WriteLine(ex); }
                finally { Application.ExitThread(); }
            };
            Application.Run();
            return code;
        }

        private static async Task Exercise(string[] args)
        {
            string root = Path.GetFullPath(args[0]);
            string first = "http://127.0.0.1:" + int.Parse(args[1]);
            string second = "http://127.0.0.1:" + int.Parse(args[2]);
            string profile = Path.Combine(root, "WebView2");
            if (Directory.Exists(root)) throw new InvalidOperationException("Expected fresh temporary directory");
            Environment.SetEnvironmentVariable("WEBVIEW2_USER_DATA_FOLDER", profile);
            var store = new ServerConfigStore(root);
            store.SetServer(first, "");
            store.SetPreferences(false, false);
            store.SetDownloadDir(Directory.CreateDirectory(Path.Combine(root, "downloads")).FullName);
            var ota = new DesktopOtaManager(store);
            ota.PrepareOnStartup(1);
            using (var proxy = new LocalProxyServer(store, ota))
            {
                string origin = proxy.Start();
                WebRequest.DefaultWebProxy = new FixtureProxy(first, second, origin);
                using (var window = new MainWindow(store, proxy, ota, null, "1.0.0", 1))
                {
                    var view = (WebView2)window.Controls[0];
                    // Create handles without ever showing the form or running OnWindowShown's dialog path.
                    IntPtr hwnd = window.Handle;
                    IntPtr child = view.Handle;
                    bool guarded = false;
                    int refused = 0;
                    view.CoreWebView2InitializationCompleted += (s, e) =>
                    {
                        if (!e.IsSuccess) return;
                        CoreWebView2 core = view.CoreWebView2;
                        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All);
                        core.WebResourceRequested += (sender, ev) =>
                        {
                            Uri uri = new Uri(ev.Request.Uri);
                            if ((uri.Scheme == "http" || uri.Scheme == "https") &&
                                uri.GetLeftPart(UriPartial.Authority) != origin)
                            {
                                refused++;
                                ev.Response = core.Environment.CreateWebResourceResponse(null, 403, "Offline", "");
                            }
                        };
                        guarded = true;
                    };
                    var init = typeof(MainWindow).GetMethod("InitializeWebViewAsync",
                        BindingFlags.Instance | BindingFlags.NonPublic);
                    await (Task)init.Invoke(window, null);
                    CoreWebView2 browser = view.CoreWebView2;
                    if (!guarded || window.Visible || !string.Equals(Path.GetFullPath(browser.Environment.UserDataFolder),
                        profile, StringComparison.OrdinalIgnoreCase)) throw new Exception("Unexpected WebView isolation");
                    Console.WriteLine("WebView2 " + browser.Environment.BrowserVersionString + ", hidden fresh profile");
                    await ExercisePage(browser, store, first, second);
                    await CheckCancelledReload(browser, store, first, second);
                    if (window.Visible || refused > 0) throw new Exception("Unexpected UI or external request: " + refused);
                    if (new ServerConfigStore(root).GetSnapshot().ServerUrl != first)
                        throw new Exception("Server switch was not persisted");
                    Console.WriteLine("HOST_COMPLETE");
                }
            }
        }

        private static string Json(object value) { return new JavaScriptSerializer().Serialize(value); }

        private static async Task WaitFor(CoreWebView2 browser, string check)
        {
            for (int i = 0; i < 100; i++)
            {
                if (await browser.ExecuteScriptAsync("Boolean(" + check + ")") == "true") return;
                await Task.Delay(70);
            }
            throw new Exception("Timed out: " + check + " " + await browser.ExecuteScriptAsync(
                "location.hash + ' ' + document.body.innerText.slice(0, 350)"));
        }

        private static async Task Click(CoreWebView2 browser, string selector)
        {
            string target = "document.querySelector(" + Json(selector) + ")";
            await WaitFor(browser, target + " && !" + target + ".disabled");
            await browser.ExecuteScriptAsync(target + ".click()");
        }

        private static async Task Fill(CoreWebView2 browser, string selector, string text)
        {
            string target = "document.querySelector(" + Json(selector) + ")";
            await WaitFor(browser, target + " && !" + target + ".disabled");
            await browser.ExecuteScriptAsync("((field,value) => {" +
                "Object.getOwnPropertyDescriptor(Object.getPrototypeOf(field),'value').set.call(field,value);" +
                "field.dispatchEvent(new Event('input',{bubbles:true}));})(" + target + "," + Json(text) + ")");
        }

        private const string Auth = "localStorage.getItem('dreamina_studio_session_auth')";
        private const string Composer = ".single-composer textarea";

        private static async Task Login(CoreWebView2 browser, string endpoint, string draft)
        {
            await WaitFor(browser, "window.chrome?.webview && window.__DREAMINA_DESKTOP__ && document.querySelector('.dt-auth-submit')");
            await WaitFor(browser, "!" + Auth);
            await Fill(browser, ".dt-auth input[type=email]", "qa@example.test");
            await Fill(browser, ".dt-auth input[type=password]", "synthetic-login");
            await Click(browser, ".dt-auth-submit");
            await CheckSession(browser, endpoint, draft);
        }

        private static async Task CheckSession(CoreWebView2 browser, string endpoint, string draft)
        {
            await WaitFor(browser, "JSON.parse(" + Auth + ")?.desktopEndpoint === " + Json(Json(new[] { endpoint, "" })));
            await WaitFor(browser, "document.querySelector('" + Composer + "')?.value === " + Json(draft));
            await browser.ExecuteScriptAsync("document.querySelector('.welcome-guide-close')?.click()");
        }

        private static async Task SaveDraft(CoreWebView2 browser, string draft)
        {
            await Fill(browser, Composer, draft);
            await WaitFor(browser, "JSON.stringify(localStorage).includes(" + Json(draft) + ")");
        }

        private static async Task Reload(CoreWebView2 browser)
        {
            var done = new TaskCompletionSource<bool>();
            EventHandler<CoreWebView2NavigationCompletedEventArgs> completed = (s, e) => done.TrySetResult(e.IsSuccess);
            browser.NavigationCompleted += completed;
            try
            {
                browser.Reload();
                if (await Task.WhenAny(done.Task, Task.Delay(8000)) != done.Task || !done.Task.Result)
                    throw new Exception("Reload did not complete");
            }
            finally { browser.NavigationCompleted -= completed; }
        }

        private static async Task Switch(CoreWebView2 browser, ServerConfigStore store, string next)
        {
            string route = store.GetSnapshot().RouteId;
            await Click(browser, ".dt-settings-trigger");
            const string option = "Array.from(document.querySelectorAll('button.dt-menu-item')).find(el => el.textContent.includes('服务器连接'))";
            await WaitFor(browser, option);
            await browser.ExecuteScriptAsync(option + ".click()");
            await Fill(browser, ".server-sheet-field input", next);
            await Click(browser, ".server-sheet-primary");
            await WaitFor(browser, "document.querySelector('.dt-auth-submit')");
            if (store.GetSnapshot().ServerUrl != next || store.GetSnapshot().RouteId == route ||
                new ServerConfigStore(store.GetAppDataRoot()).GetSnapshot().ServerUrl != next)
                throw new Exception("Host did not commit the chosen server");
            await browser.ExecuteScriptAsync("window.qaRetiredRouteStatus=0;fetch('/api/qa-stale',{headers:{'X-Dreamina-Route':" + Json(route) +
                "}}).then(r=>window.qaRetiredRouteStatus=r.status)");
            await WaitFor(browser, "window.qaRetiredRouteStatus === 409");
            // Both a legacy request from this document and a routed request should work;
            // a late acknowledgement from the previous service must not confirm this one.
            await browser.ExecuteScriptAsync("(() => {const receive=window.__dreaminaDesktopReceive;window.qaOta={};" +
                "window.__dreaminaDesktopReceive=msg=>{if(msg.id.startsWith('qa:'))window.qaOta[msg.id]=!!msg.error;else receive(msg)};" +
                "for(const [id,routeId] of [['qa:old'," + Json(route) + "],['qa:current'," + Json(store.GetSnapshot().RouteId) +
                "],['qa:legacy',undefined]])window.chrome.webview.postMessage(JSON.stringify({id,method:'ota:confirm',params:{routeId}}));" +
                "window.qaRestore=()=>{window.__dreaminaDesktopReceive=receive}})()");
            await WaitFor(browser, "Object.keys(window.qaOta).length===3");
            if (await browser.ExecuteScriptAsync("qaOta['qa:old'] && !qaOta['qa:current'] && !qaOta['qa:legacy']") != "true")
                throw new Exception("OTA confirmation was not restricted to the selected route");
            await browser.ExecuteScriptAsync("window.qaRestore()");
        }

        private static async Task CheckCancelledReload(CoreWebView2 browser, ServerConfigStore store, string first, string second)
        {
            // After a failed reload the previous document is still live. Its legacy calls
            // must not be treated as acknowledgements for the newly selected server.
            var cancelled = new TaskCompletionSource<bool>();
            EventHandler<CoreWebView2NavigationStartingEventArgs> cancel = (s, e) =>
            {
                e.Cancel = true;
                cancelled.TrySetResult(true);
            };
            store.SetServer(second, "");
            browser.NavigationStarting += cancel;
            try
            {
                browser.Reload();
                if (await Task.WhenAny(cancelled.Task, Task.Delay(8000)) != cancelled.Task)
                    throw new Exception("Expected a cancelled reload");
                await browser.ExecuteScriptAsync("window.qaRejected=null;window.__dreaminaDesktopReceive=msg=>{" +
                    "if(msg.id==='qa:cancel')window.qaRejected=!!msg.error};" +
                    "window.chrome.webview.postMessage(JSON.stringify({id:'qa:cancel',method:'ota:confirm',params:{}}))");
                await WaitFor(browser, "typeof window.qaRejected==='boolean'");
                if (await browser.ExecuteScriptAsync("window.qaRejected") != "true")
                    throw new Exception("Cancelled navigation transferred OTA authority to the old document");
            }
            finally
            {
                browser.NavigationStarting -= cancel;
                store.SetServer(first, "");
            }
        }

        private static async Task Download(CoreWebView2 browser)
        {
            await Click(browser, ".history-folder-cover");
            await Click(browser, ".single-history-card[data-flip-key=media] .history-download-button");
            await WaitFor(browser, "document.querySelector('.history-download-feedback')?.innerText.includes('downloads')");
        }

        private static async Task Submit(CoreWebView2 browser, bool retired = false)
        {
            await Click(browser, ".single-submit-button");
            await WaitFor(browser, "document.querySelector('.single-api-message')?.innerText.includes(" +
                Json(retired ? "重新扣费" : "请确认任务状态") + ")");
        }

        private static async Task DirectorRetry(CoreWebView2 browser)
        {
            const string open = ".dt-mode-switch-btn[title^='导演模式']";
            const string field = ".agent-composer textarea";
            const string text = "local director request";
            await Click(browser, open);
            await Fill(browser, field, text);
            await Click(browser, ".agent-send:not(.stop)");
            await WaitFor(browser, "document.querySelector('.agent-error')?.innerText.includes('中断')");
            await Reload(browser);
            await Click(browser, open);
            await WaitFor(browser, "document.querySelector('.agent-composer textarea')?.value === " + Json(text));
            await Click(browser, ".agent-send:not(.stop)");
            await WaitFor(browser, "document.querySelector('.agent-composer textarea')?.value === ''");
            await Fill(browser, field, text);
            await Click(browser, ".agent-send:not(.stop)");
            await WaitFor(browser, "document.querySelector('.agent-composer textarea')?.value === ''");
            Console.WriteLine("Director draft recovered across a truncated reply and reload");
        }

        private static async Task ExercisePage(CoreWebView2 browser, ServerConfigStore store, string first, string second)
        {
            await Login(browser, first, "");
            Console.WriteLine("First local login");
            await Download(browser);
            await SaveDraft(browser, "shared prompt");
            await Submit(browser);
            await Switch(browser, store, second);
            await Login(browser, second, "");
            Console.WriteLine("Second server selected, matching user has separate draft");
            await Download(browser);
            await SaveDraft(browser, "shared prompt");
            await Submit(browser);
            await Reload(browser);
            await CheckSession(browser, second, "shared prompt");
            await WaitFor(browser, "document.querySelector('.history-folder-cover')");
            Console.WriteLine("Second server login, history and draft survived WebView reload");
            await Submit(browser, retired: true);
            await Submit(browser);
            await SaveDraft(browser, "local draft B");
            await Switch(browser, store, first);
            await Login(browser, first, "shared prompt");
            await WaitFor(browser, "document.querySelector('.history-folder-cover')");
            await Submit(browser);
            Console.WriteLine("Original draft restored after switching back");
            await DirectorRetry(browser);
        }
    }
}
