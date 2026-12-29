using System;
using System.IO;
using System.Net.Http;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

namespace DreaminaStudio.Desktop
{
    // Headless test host. No WebView profile, updater or real application data.
    internal static class ProxyHost
    {
        public static void Main(string[] args)
        {
            var store = new ServerConfigStore(args[0]);
            var json = new JavaScriptSerializer();
            using (var proxy = new LocalProxyServer(store, null))
            {
                string line;
                while ((line = Console.ReadLine()) != null)
                {
                    string[] target = line.Split('\t');
                    if (target[0] == "media")
                    {
                        using (var client = new HttpClient(new HttpClientHandler { UseProxy = false }))
                        {
                            try
                            {
                                string saved = MediaDownload.SaveAsync(client, proxy, args[0], "movie.mp4",
                                    "/api/outputs/" + target[1], "", "mock-token", store.GetSnapshot().RouteId)
                                    .GetAwaiter().GetResult();
                                Console.WriteLine(json.Serialize(new { saved }));
                            }
                            catch (InvalidDataException) { Console.WriteLine(json.Serialize(new { rejected = true })); }
                        }
                        continue;
                    }
                    if (target[0] == "save")
                    {
                        using (var client = new HttpClient(new HttpClientHandler { UseProxy = false }))
                        {
                            string route = store.GetSnapshot().RouteId;
                            string direct = "http://127.0.0.1:" + int.Parse(target[1]) + "/hosted";
                            var first = MediaDownload.SaveAsync(client, proxy, args[0], "same.mp4",
                                "/api/outputs/one.mp4", "", "mock-token", route);
                            var second = MediaDownload.SaveAsync(client, proxy, args[0], "same.mp4",
                                direct, "", "mock-token", route);
                            var third = MediaDownload.SaveAsync(client, proxy, args[0], "same.mp4",
                                "", Convert.ToBase64String(new byte[] { 65, 66 }), "", route);
                            string[] paths = Task.WhenAll(first, second, third).GetAwaiter().GetResult();
                            bool rejected = false;
                            try
                            {
                                MediaDownload.SaveAsync(client, proxy, args[0], "stale.mp4", "/api/outputs/old.mp4",
                                    "", "mock-token", "retired-route").GetAwaiter().GetResult();
                            }
                            catch (HttpRequestException) { rejected = true; }
                            Console.WriteLine(json.Serialize(new { paths, rejected }));
                        }
                        continue;
                    }
                    if (target[0] == "locked")
                    {
                        bool failed = false;
                        using (File.Open(Path.Combine(args[0], "desktop_config.json"), FileMode.Open,
                                         FileAccess.Read, FileShare.None))
                        {
                            try { store.SetServer("http://127.0.0.1:" + int.Parse(target[1]), "/api"); }
                            catch (Exception) { failed = true; }
                        }
                        var live = store.GetSnapshot();
                        var disk = new ServerConfigStore(args[0]).GetSnapshot();
                        Console.WriteLine(json.Serialize(new { failed, live, disk }));
                        continue;
                    }
                    int port = int.Parse(target[0]);
                    var config = store.SetServer("http://127.0.0.1:" + port, target[1]);
                    Console.WriteLine(json.Serialize(new { url = proxy.Start(), config = config }));
                }
            }
        }
    }
}
