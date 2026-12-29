using System;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Threading.Tasks;

namespace DreaminaStudio.Desktop
{
    internal static class MediaDownload
    {
        public static async Task<string> SaveAsync(HttpClient client, LocalProxyServer proxy,
            string directory, string filename, string url, string base64Data, string authToken, string routeId)
        {
            if (String.IsNullOrWhiteSpace(filename) || Path.GetFileName(filename) != filename)
                throw new ArgumentException("下载文件名无效");
            Directory.CreateDirectory(directory);
            // Reserve only our private temporary file. The final filename must
            // be claimed atomically *after* the whole download is available.
            string temporary = Path.Combine(directory, ".dreamina-" + Guid.NewGuid().ToString("N") + ".part");
            var stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            try
            {
                using (stream)
                {
                    if (!String.IsNullOrEmpty(base64Data))
                    {
                        byte[] bytes = Convert.FromBase64String(base64Data);
                        await stream.WriteAsync(bytes, 0, bytes.Length).ConfigureAwait(false);
                    }
                    else if (!String.IsNullOrEmpty(url))
                    {
                        string resolved = url.StartsWith("/", StringComparison.Ordinal) ? proxy.BaseUrl + url : url;
                        using (var request = new HttpRequestMessage(HttpMethod.Get, resolved))
                        {
                            if (proxy.IsLocalMediaUrl(request.RequestUri))
                            {
                                if (!String.IsNullOrEmpty(routeId)) request.Headers.Add("X-Dreamina-Route", routeId);
                                if (!String.IsNullOrEmpty(authToken))
                                    request.Headers.TryAddWithoutValidation("Authorization", "Bearer " + authToken);
                            }
                            using (var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead).ConfigureAwait(false))
                            {
                                response.EnsureSuccessStatusCode();
                                var headers = response.Content.Headers;
                                string mime = headers.ContentType == null ? "" : headers.ContentType.MediaType;
                                if (mime.StartsWith("text/", StringComparison.OrdinalIgnoreCase)
                                    || mime.Equals("application/json", StringComparison.OrdinalIgnoreCase)
                                    || mime.EndsWith("+json", StringComparison.OrdinalIgnoreCase))
                                    throw new InvalidDataException("下载地址未返回媒体文件，请刷新历史记录后重试。");
                                await response.Content.CopyToAsync(stream).ConfigureAwait(false);
                                // We never request a slice. Some servers do send 206
                                // for a full file, so verify both the range and bytes.
                                if (response.StatusCode == HttpStatusCode.PartialContent)
                                {
                                    var range = headers.ContentRange;
                                    if (range == null || !range.Unit.Equals("bytes", StringComparison.OrdinalIgnoreCase)
                                        || range.From != 0 || range.To != stream.Length - 1 || range.Length != stream.Length)
                                        throw new InvalidDataException("媒体文件不完整，请刷新历史记录后重试。");
                                }
                            }
                        }
                    }
                    else throw new InvalidOperationException("没有可保存的媒体文件。");
                    if (stream.Length == 0) throw new InvalidDataException("媒体文件为空，请稍后重试。");
                }
                string stem = Path.GetFileNameWithoutExtension(filename);
                string extension = Path.GetExtension(filename);
                for (int i = 0; i < 10000; i++)
                {
                    string path = Path.Combine(directory, i == 0 ? filename : stem + "_" + i + extension);
                    try
                    {
                        File.Move(temporary, path);
                        return path;
                    }
                    catch (IOException)
                    {
                        if (!File.Exists(path) && !Directory.Exists(path)) throw;
                    }
                }
                throw new IOException("已有过多同名文件，请更换下载目录再试。");
            }
            catch
            {
                try { File.Delete(temporary); } catch { }
                throw;
            }
        }
    }
}
