using System;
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
                    int port = int.Parse(target[0]);
                    var config = store.SetServer("http://127.0.0.1:" + port, target[1]);
                    Console.WriteLine(json.Serialize(new { url = proxy.Start(), config = config }));
                }
            }
        }
    }
}
