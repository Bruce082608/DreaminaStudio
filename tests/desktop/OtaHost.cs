using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Collections.Generic;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DreaminaStudio.Desktop
{
    // Exercise only the production settings, static proxy and OTA code, in a temporary profile.
    internal static class OtaHost
    {
        public static void Main(string[] args)
        {
            WebRequest.DefaultWebProxy = null;
            var settings = new ServerConfigStore(args[0]);
            if (args[1].Length > 0) settings.SetServer(args[1], args[2]);
            var ota = new DesktopOtaManager(settings);
            ota.PrepareOnStartup(int.Parse(args[3]));
            var json = new JavaScriptSerializer();
            Task<Dictionary<string, object>> pending = null;
            using (var proxy = new LocalProxyServer(settings, ota))
            using (var http = new HttpClient(new HttpClientHandler { UseProxy = false, AllowAutoRedirect = false }))
            {
                http.Timeout = TimeSpan.FromSeconds(12);
                string line;
                while ((line = Console.ReadLine()) != null)
                {
                    try
                    {
                        string[] action = json.Deserialize<string[]>(line);
                        object reply = null;
                        switch (action[0])
                        {
                            case "set":
                                settings.SetServer(action[1], action[2]);
                                break;
                            case "stage":
                            case "begin":
                                string url = proxy.ResolveUpstreamUrl(action[1]);
                                if (new Uri(url).Host != "127.0.0.1") throw new InvalidOperationException("Expected local URL");
                                pending = ota.DownloadAndStageAsync(url, int.Parse(action[2]), action[3], action[4], http, null);
                                if (action[0] == "stage") reply = pending.GetAwaiter().GetResult();
                                break;
                            case "finish": reply = pending.GetAwaiter().GetResult(); break;
                            case "route": ota.RequireRoute(action[1], action[2]); break;
                            case "switchDuringRead":
                                reply = ota.TryReadStaticFile("/index.html", path =>
                                {
                                    byte[] loaded = File.ReadAllBytes(path);
                                    settings.SetServer(action[1], "/api");
                                    if (action.Length == 3) settings.SetServer(action[2], "/api");
                                    return loaded;
                                });
                                break;
                            case "apply": ota.ApplyPendingNow(); break;
                            case "confirm": reply = ota.ConfirmActive(); break;
                            case "status": break;
                            default: throw new ArgumentException();
                        }
                        Console.WriteLine(json.Serialize(new {
                            url = proxy.Start(), route = settings.GetSnapshot().RouteId,
                            active = ota.ActiveVersion, pending = ota.PendingVersion, reply
                        }));
                    }
                    catch (Exception error)
                    {
                        Console.WriteLine(json.Serialize(new { error = error.GetType().Name }));
                    }
                }
            }
        }
    }
}
