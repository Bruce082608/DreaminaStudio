import asyncio
import json
import subprocess
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import app_config, inspiration_source, main, settings_service, studio_inspiration as inspiration
from backend.schemas import StudioAgentSettings
from backend.test_studio_agent import IsolatedDataMixin


REPORT = {
    "title": "空座位", "summary": "两人争着给对方留座。",
    "timeline": [{"start": 0, "end": 2, "beat": "镜头切到椅子。", "dialogue": "这里有人吗？"}],
    "insights": [{"at": 1, "observation": "准备了靠枕。", "hypothesis": "反差制造笑点。", "audienceEvidence": "两人都在留座"}],
    "ideas": [{"title": "伞借错了", "premise": "两人为一把伞争执。", "opening": "伸出两只手。",
               "interaction": "互相找借口。", "ending": "两人一起走。", "borrow": "嘴硬反差。"}],
}


class InspirationTest(IsolatedDataMixin, unittest.TestCase):
    def setUp(self):
        self.start_isolated_data()
        self.addCleanup(self.stop_isolated_data)
        self.client = TestClient(main.app)
        self.addCleanup(self.client.close)
        self.alice = self.auth("alice")
        self.bob = self.auth("bob")
        key = patch.object(inspiration, "QWEN_KEY", "test-key")
        key.start()
        self.addCleanup(key.stop)
        downloader = patch.object(inspiration, "bilibili_download_available", return_value=False)
        self.downloader = downloader.start()
        self.addCleanup(downloader.stop)

    def auth(self, name):
        user = self.add_user(name, f"{name}@example.com")
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def configure_deepseek(self, url="https://api.deepseek.com/v1"):
        settings_service.save_studio_agent_settings(StudioAgentSettings(
            deepseekApiKey="director-api-key-test", deepseekBaseUrl=url, deepseekModel="deepseek-v4-pro",
        ))

    def test_general_theme_uses_the_keyword_and_keeps_quota_per_account(self):
        self.configure_deepseek()
        calls = []

        def upstream(request):
            body = json.loads(request.content)
            calls.append(body)
            if request.url.path.endswith('/search'):
                return httpx.Response(200, json={"results": []})
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        with patch.object(inspiration, "DAILY_LIMIT", 1):
            client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
            with patch.object(inspiration.httpx, "AsyncClient", return_value=client):
                lookup = self.client.get("/inspiration/search", headers=self.alice,
                                         params={"q": "水乡航拍", "theme": "general"})
            self.assertEqual(lookup.status_code, 200)
            self.assertEqual([call["query"] for call in calls],
                             ["site:www.bilibili.com 水乡航拍", "site:www.bilibili.com 水乡航拍 短片"])
            payload = {"transcript": "00:00 小船驶过水乡", "allowAnalysis": True, "theme": "general"}
            submitted = self.client.post("/inspiration/reports", headers=self.alice, json=payload)
            self.assertEqual(submitted.status_code, 202, submitted.text)
            self.assertEqual(submitted.json()["theme"], "general")
            duplicate = self.client.post("/inspiration/reports", headers=self.alice, json=payload)
            self.assertEqual(duplicate.json()["id"], submitted.json()["id"])
            exhausted = self.client.get("/inspiration/config", headers=self.alice).json()["quota"]
            self.assertEqual(exhausted["remaining"], 0)
            self.assertGreater(exhausted["nextAvailableAt"], submitted.json()["createdAt"])
            self.assertEqual(self.client.get("/inspiration/config", headers=self.bob).json()["quota"]["remaining"], 1)
            denied = self.client.post("/inspiration/reports", headers=self.alice, json={**payload, "theme": "zzz"})
            self.assertEqual(denied.status_code, 429)
            self.assertGreater(int(denied.headers["Retry-After"]), 0)
            row, lease = inspiration._claim()
            client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
            with patch.object(inspiration.httpx, "AsyncClient", return_value=client):
                asyncio.run(inspiration.analyze(row, lease))
            instructions = calls[-1]["messages"][0]["content"]
            self.assertNotIn("绝区零", instructions)
            self.assertNotIn("约60秒", instructions)
            self.assertIn("按用户提供的题材", instructions)

    def test_existing_director_key_enables_official_search(self):
        self.configure_deepseek()
        calls = []
        today = datetime.now(timezone.utc).isoformat()

        def search(request):
            calls.append(request)
            self.assertEqual(request.url.host, "api.deepseek.com")
            self.assertEqual(request.url.path, "/v1/tools/search")
            self.assertEqual(request.headers["Authorization"], "Bearer director-api-key-test")
            return httpx.Response(200, json={"results": [
                {"title": "旧作品", "url": "https://www.bilibili.com/video/BVold/", "date": "2025-01-01T00:00:00Z"},
                {"title": "新作品", "url": "https://www.bilibili.com/video/BVnew/?tracking=1", "date": today},
                {"title": "同一视频", "url": "https://www.bilibili.com/video/BVnew/?p=2"},
                {"title": "无关结果", "url": "https://evil.example/video/BVnew/"},
            ]})

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(search))
        with patch.object(inspiration.httpx, "AsyncClient", return_value=upstream), patch.object(inspiration, "QWEN_KEY", ""):
            config = self.client.get("/inspiration/config", headers=self.alice).json()
            response = self.client.get("/inspiration/search", params={"q": "菲欧妮 × 小照"}, headers=self.alice)
        self.assertEqual(config["searchProvider"], "deepseek")
        self.assertEqual(config["analysisProvider"], "deepseek")
        self.assertNotIn("director-api-key-test", json.dumps(config))
        self.assertEqual([entry["title"] for entry in response.json()], ["新作品", "旧作品"])
        self.assertEqual([json.loads(req.content)["query"] for req in calls], [
            "site:www.bilibili.com 绝区零 菲欧妮 小照 小剧场", "site:www.bilibili.com 绝区零 菲欧妮 二创",
        ])

    def test_nonofficial_director_key_is_not_used_for_deepseek_tools(self):
        self.configure_deepseek("https://api.deepseek.com.example/v1")
        with patch.object(inspiration, "BRAVE_KEY", ""), patch.object(inspiration, "QWEN_KEY", ""):
            config = self.client.get("/inspiration/config", headers=self.alice).json()
            self.assertFalse(config["analysisAvailable"])
            self.assertFalse(config["searchAvailable"])
            self.assertFalse(config["linkAvailable"])

    def test_link_only_report_uses_public_transcript_when_available(self):
        self.configure_deepseek()
        link = "https://v.douyin.com/ShareAb12/"
        response = self.client.post("/inspiration/reports", headers=self.alice, json={
            "sourceUrl": f"3.21 复制打开抖音，看看这条作品\n【{link}?share=example】\n复制此链接打开抖音", "allowAnalysis": True,
        })
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["referenceId"], "")
        self.assertEqual(response.json()["sourceUrl"], link)
        row, lease = inspiration._claim()
        calls = []

        def upstream(request):
            calls.append(request.url.path)
            body = json.loads(request.content)
            if request.url.path == "/v1/tools/fetch":
                self.assertEqual(body, {"url": link})
                self.assertEqual(inspiration.user_reports("alice", row["id"])["stage"], "resolving")
                return httpx.Response(200, json={"title": "空座位", "content": "## 字幕\n00:00 这里有人吗？\n## 推荐视频\n其它作品"})
            context = json.loads(body["messages"][-1]["content"])
            self.assertEqual(context["input"], "link_transcript")
            self.assertEqual(context["providedTranscript"], "00:00 这里有人吗？")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        client = httpx.AsyncClient
        with patch.object(inspiration_source, "SNAPANY_KEY", ""), patch.object(inspiration.httpx, "AsyncClient", side_effect=lambda **_: client(transport=httpx.MockTransport(upstream))):
            result = asyncio.run(inspiration.analyze(row, lease))
        self.assertEqual(calls, ["/v1/tools/fetch", "/chat/completions"])
        self.assertEqual(result["coverage"], "link_transcript")
        self.assertEqual(len(result["timeline"]), 1)

    def test_share_source_keeps_the_first_supported_video_and_bilibili_part(self):
        cases = (
            ("分享给你：https://www.douyin.com/video/7450000000000000000复制打开抖音",
             "https://www.douyin.com/video/7450000000000000000"),
            ("标题很长" * 150 + "\nhttps://example.test/other 备用网址：（https://v.douyin.com/Ab123xy/）。",
             "https://v.douyin.com/Ab123xy/"),
            ("【哔哩哔哩】https://www.bilibili.com/video/BVshare/?p=2&share_source=copy。https://v.douyin.com/Ab123xy/",
             "https://www.bilibili.com/video/BVshare/?p=2"),
            ("https://www.bilibili.com/video/BVshare/?title=【原片】&p=2",
             "https://www.bilibili.com/video/BVshare/?p=2"),
            ("复制打开抖音，没有视频链接", ""),
            ("仿冒链接 https://v.douyin.com.example.test/Ab123xy/", ""),
            ("查看账号 https://www.douyin.com/user/123", ""),
        )
        for share_text, expected in cases:
            with self.subTest(share_text=share_text):
                self.assertEqual(inspiration.source_url_from_share(share_text), expected)

    def test_link_only_falls_back_to_exact_index_entry_without_inventing_timecodes(self):
        self.configure_deepseek()
        self.downloader.return_value = True
        link = "https://www.bilibili.com/video/BVindexed/"
        response = self.client.post("/inspiration/reports", headers=self.alice, json={"sourceUrl": link, "allowAnalysis": True})
        self.assertEqual(response.status_code, 202, response.text)
        row, lease = inspiration._claim()

        def upstream(request):
            if request.url.path == "/v1/tools/fetch":
                return httpx.Response(200, json={"title": "浏览器版本过低", "content": "请升级浏览器"})
            if request.url.path == "/v1/tools/search":
                return httpx.Response(200, json={"results": [
                    {"url": "https://www.bilibili.com/video/BVunrelated/", "snippet": "其他视频"},
                    {"url": link, "title": "空座位", "snippet": "两位角色的小剧场。"},
                ]})
            context = json.loads(json.loads(request.content)["messages"][-1]["content"])
            self.assertEqual(context["input"], "link_page")
            self.assertEqual(context["sourcePageText"], "两位角色的小剧场。")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        client = httpx.AsyncClient
        failure = "B 站暂时限制了视频读取，可以稍后重试"
        with patch.object(inspiration_source, "bilibili_downloader_available", return_value=True), \
                patch.object(inspiration_source, "bbdown_path", return_value=None), \
                patch.object(inspiration_source, "extract_bilibili_video", side_effect=inspiration_source.SourceMediaError(failure)), \
                patch.object(inspiration_source, "SNAPANY_KEY", ""), \
                patch.object(inspiration.httpx, "AsyncClient", side_effect=lambda **_: client(transport=httpx.MockTransport(upstream))):
            result = asyncio.run(inspiration.analyze(row, lease))
        self.assertEqual(result["coverage"], "link_page")
        self.assertFalse(result["sourceDownloaded"])
        self.assertEqual(result["timeline"], [])
        self.assertIsNone(result["insights"][0]["at"])
        self.assertEqual(result["warnings"], [f"{failure}。"])

    def test_yt_dlp_only_extracts_single_video_and_prefers_chinese_subtitles(self):
        link = "https://www.bilibili.com/video/BVexample/?p=2"
        subtitles = "1\n00:00:00,000 --> 00:00:02,000\n这里有人吗？"
        host = inspiration_source.BILIBILI_AKAMAI_HOST
        data = {"title": "空座位", "duration": 48,
                "requested_formats": [{"ext": "mp4", "url": f"https://{host}/video", "http_headers": {
                    "User-Agent": "Example Browser", "Cookie": "ignored", "Referer": "https://example.com/",
                }}, {"ext": "m4a", "url": "https://a.bilivideo.com/audio"}],
                "requested_subtitles": {"en": {"ext": "srt", "data": subtitles.replace("这里有人吗？", "Anyone here?")},
                                        "zh-Hans": {"ext": "srt", "data": subtitles}}}
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(data), stderr="")
        with patch.object(inspiration_source.subprocess, "run", return_value=completed) as run:
            source = inspiration_source.extract_bilibili_video(link, 120)
            args = run.call_args.args[0]
            self.assertEqual(args[-2:], ["--", link])
            self.assertEqual(args[args.index("--use-extractors") + 1], "BiliBili")
            self.assertIn("--simulate", args)
            self.assertIn("--no-playlist", args)
            self.assertEqual(source.headers, {"User-Agent": "Example Browser", "Referer": link})
            self.assertEqual(source.subtitles, subtitles)
            self.assertEqual(source.video_url, f"https://{host}/video")
            self.assertEqual(source.audio_url, "https://a.bilivideo.com/audio")
            completed.stdout = json.dumps({**data, "duration": 121})
            with self.assertRaisesRegex(inspiration_source.SourceMediaError, "超过 120 秒"):
                inspiration_source.extract_bilibili_video(link, 120)
            data["requested_formats"][0]["url"] = "https://upos-hz-mirrorakam.akamaized.net.example.com/video"
            completed.stdout = json.dumps(data)
            with self.assertRaisesRegex(inspiration_source.SourceMediaError, "无法验证"):
                inspiration_source.extract_bilibili_video(link, 120)

    def test_bbdown_selects_streams_from_requested_part_and_ignores_untrusted_hosts(self):
        link = "https://www.bilibili.com/video/BVbackup/?p=2"
        stdout = """[00:00:00] - 视频标题：空座位
[00:00:00] - P1: [101] [另一集] [05m00s]
[00:00:00] - P2: [102] [空座位] [00m29s]
[00:00:00] - 开始解析 P2：123...（1 / 1）
[00:00:00] - 共计 2 条视频流。
[00:00:00] - https://invalid.example/video.m4s
[00:00:00] - https://media.bilivideo.com/video.m4s?token=opaque
[00:00:00] - 共计 1 条音频流。
[00:00:00] - https://media.bilivideo.com/audio.m4s
"""
        with patch.object(inspiration_source.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=stdout)) as run:
            result = inspiration_source.extract_bilibili_with_bbdown("bbdown-next", link, 120)
            args = run.call_args.args[0]
            self.assertEqual(args[args.index("--pages") + 1], "2")
            self.assertEqual(args[args.index("--api") + 1], "app")
            self.assertIn("--info-only", args)
            self.assertEqual(result.title, "空座位")
            self.assertEqual(result.video_url, "https://media.bilivideo.com/video.m4s?token=opaque")
            self.assertEqual(result.audio_url, "https://media.bilivideo.com/audio.m4s")
            self.assertEqual(result.headers, {"User-Agent": "Mozilla/5.0"})
            with self.assertRaisesRegex(inspiration_source.SourceMediaError, "超过 20 秒"):
                inspiration_source.extract_bilibili_with_bbdown("bbdown-next", link, 20)
            with self.assertRaisesRegex(inspiration_source.SourceMediaError, "指定的分 P"):
                inspiration_source.extract_bilibili_with_bbdown("bbdown-next", link.replace("p=2", "p=3"), 120)

    @unittest.skipUnless(inspiration.media_tools_available(), "FFmpeg is required for media integration")
    def test_bilibili_short_link_downloads_and_merges_audio_and_video(self):
        self.configure_deepseek()
        self.downloader.return_value = True
        link = "https://b23.tv/demo/"
        canonical = "https://www.bilibili.com/video/BVexample/?p=2"
        video_url = "https://media.bilivideo.com/video.m4s"
        audio_url = "https://media.bilivideo.com/audio.m4s"
        video = self.data_dir / "linked.mp4"
        audio = self.data_dir / "linked.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x180:d=2",
                        "-c:v", "libx264", str(video)], check=True, timeout=10)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=2",
                        "-c:a", "aac", str(audio)], check=True, timeout=10)
        subtitles = "1\n00:00:00,000 --> 00:00:02,000\n这里有人吗？"
        response = self.client.post("/inspiration/reports", headers=self.alice, json={
            "sourceUrl": link, "creativeDirection": "甜蜜互动", "allowAnalysis": True,
        })
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["referenceId"], "")
        row, lease = inspiration._claim()
        source = inspiration_source.BilibiliVideo("空座位", "", subtitles, video_url, audio_url, {"Referer": canonical})
        calls = []

        def upstream(request):
            calls.append(request.url.path)
            if str(request.url) == link:
                return httpx.Response(302, headers={"Location": f"{canonical}&share=1"})
            if str(request.url) in {video_url, audio_url}:
                self.assertEqual(inspiration.user_reports("alice", row["id"])["stage"], "downloading")
                self.assertEqual(request.headers["Referer"], canonical)
                self.assertNotIn("Authorization", request.headers)
                return httpx.Response(200, content=(video if str(request.url) == video_url else audio).read_bytes())
            self.assertEqual(request.url.path, "/chat/completions")
            content = json.loads(request.content)["messages"][-1]["content"]
            self.assertTrue(any(block["type"] == "image_url" for block in content))
            context = json.loads(content[-1]["text"])
            self.assertEqual(context["providedTranscript"], subtitles)
            self.assertEqual(context["creativeDirection"], "甜蜜互动")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        client = httpx.AsyncClient
        with patch.object(inspiration_source, "bilibili_downloader_available", return_value=True), \
                patch.object(inspiration_source, "bbdown_path", return_value=None), \
                patch.object(inspiration_source, "extract_bilibili_video", return_value=source) as extract, \
                patch.object(inspiration_source, "SNAPANY_KEY", ""), \
                patch.object(inspiration.httpx, "AsyncClient", side_effect=lambda **_: client(transport=httpx.MockTransport(upstream))):
            result = asyncio.run(inspiration.analyze(row, lease))
        extract.assert_called_once_with(canonical, inspiration.MAX_SECONDS)
        self.assertEqual(calls, ["/demo/", "/video.m4s", "/audio.m4s", "/chat/completions"])
        self.assertEqual(result["coverage"], "sampled_video")
        self.assertTrue(result["sourceDownloaded"])
        self.assertTrue(result["hasAudio"])
        self.assertEqual(result["speechSource"], "link")

    def test_bilibili_uses_backup_downloader_when_primary_is_blocked(self):
        self.downloader.return_value = True
        link = "https://www.bilibili.com/video/BVbackup/"
        source = inspiration_source.BilibiliVideo("空座位", "", "", "https://media.bilivideo.com/clip.m4s", "", {})
        media = inspiration.MediaEvidence(28.54, "", [], True, [], [], False)

        async def progress(_):
            pass

        with patch.object(inspiration_source, "bilibili_downloader_available", return_value=True), \
                patch.object(inspiration_source, "bbdown_path", return_value="/usr/local/bin/bbdown-next"), \
                patch.object(inspiration_source, "extract_bilibili_video", side_effect=inspiration_source.SourceMediaError("HTTP 412")), \
                patch.object(inspiration_source, "extract_bilibili_with_bbdown", return_value=source) as backup, \
                patch.object(inspiration, "_import_link_media", return_value=media) as prepare:
            evidence = asyncio.run(inspiration.read_link_evidence(link, "deepseek", "", progress))
        backup.assert_called_once_with("/usr/local/bin/bbdown-next", link, inspiration.MAX_SECONDS)
        prepare.assert_awaited_once()
        self.assertEqual(evidence.title, source.title)
        self.assertIs(evidence.media, media)
        self.assertEqual(evidence.media_error, "")

    @unittest.skipUnless(inspiration.media_tools_available(), "FFmpeg is required for media integration")
    def test_link_provider_downloads_video_without_a_user_upload(self):
        self.configure_deepseek()
        link = "https://www.bilibili.com/video/BVmedia/"
        media = "https://media.example.bilivideo.com/sample.mp4"
        clip = self.data_dir / "linked.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=320x180:d=2",
                        "-c:v", "libx264", str(clip)], check=True, timeout=10)
        payload = clip.read_bytes()
        response = self.client.post("/inspiration/reports", headers=self.alice, json={"sourceUrl": link, "allowAnalysis": True})
        self.assertEqual(response.status_code, 202, response.text)
        row, lease = inspiration._claim()
        calls = []

        def upstream(request):
            calls.append(request.url.path)
            if str(request.url) == inspiration_source.SNAPANY_ENDPOINT:
                self.assertEqual(request.headers["Authorization"], "Bearer source-test-key")
                self.assertEqual(json.loads(request.content), {"url": link})
                return httpx.Response(200, json={"title": "空座位", "medias": [{"media_type": "video", "resource_url": media}]})
            if str(request.url) == media:
                self.assertNotIn("Authorization", request.headers)
                return httpx.Response(200, content=payload)
            content = json.loads(request.content)["messages"][-1]["content"]
            self.assertTrue(any(block["type"] == "image_url" for block in content))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        client = httpx.AsyncClient
        with patch.object(inspiration_source, "SNAPANY_KEY", "source-test-key"), patch.object(inspiration.httpx, "AsyncClient", side_effect=lambda **_: client(transport=httpx.MockTransport(upstream))):
            result = asyncio.run(inspiration.analyze(row, lease))
        self.assertEqual(calls, ["/openapi/v1/extract/post", "/sample.mp4", "/chat/completions"])
        self.assertEqual(result["coverage"], "sampled_video")
        self.assertFalse(result["hasAudio"])

    def test_deepseek_transcript_only_uses_text_and_preserves_existing_provider_choice(self):
        self.configure_deepseek()
        payload = {"transcript": "00:00 这里有人吗？\n00:02 两个人都留了座。",
                   "creativeDirection": " 甜蜜互动，带一点俏皮调情 ", "allowAnalysis": True}
        self.assertEqual(self.client.post("/inspiration/reports", headers=self.alice,
                                         json={**payload, "analysisProvider": "qwen"}).status_code, 409)
        response = self.client.post("/inspiration/reports", headers=self.alice, json={**payload, "analysisProvider": "deepseek"})
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["creativeDirection"], payload["creativeDirection"].strip())
        row, lease = inspiration._claim()

        def complete(request):
            self.assertEqual(request.url.path, "/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer director-api-key-test")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "deepseek-flash")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            context = json.loads(body["messages"][-1]["content"])
            self.assertEqual(context["providedTranscript"], payload["transcript"])
            self.assertEqual(context["creativeDirection"], payload["creativeDirection"].strip())
            self.assertEqual(inspiration.user_reports("alice", row["id"])["stage"], "writing")
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(complete))
        with patch.object(inspiration.httpx, "AsyncClient", return_value=upstream):
            result = asyncio.run(inspiration.analyze(row, lease))
        self.assertEqual(result["coverage"], "transcript")
        self.assertEqual(result["speechSource"], "provided")
        self.assertEqual(len(result["timeline"]), 1)
        inspiration._finish(row["id"], lease, result=result)
        self.assertEqual(inspiration.user_reports("alice", row["id"])["creativeDirection"], payload["creativeDirection"].strip())

    @unittest.skipUnless(inspiration.media_tools_available(), "FFmpeg is required for media integration")
    def test_deepseek_slices_audio_and_preserves_partial_results(self):
        self.configure_deepseek()
        clip = self.data_dir / "deepseek.mp4"
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=white:s=320x180:r=25:d=12.2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=12.2", "-c:v", "libx264", "-c:a", "aac", str(clip),
        ], check=True, timeout=10)
        upload = self.client.post("/agent/uploads", headers=self.alice, files={"image": ("deepseek.mp4", clip.read_bytes(), "video/mp4")})
        self.assertEqual(upload.status_code, 200, upload.text)
        response = self.client.post("/inspiration/reports", headers=self.alice, json={
            "referenceId": upload.json()["id"], "allowAnalysis": True, "analysisProvider": "deepseek",
        })
        self.assertEqual(response.status_code, 202, response.text)
        row, lease = inspiration._claim()
        audio_requests = []

        def upstream(request):
            self.assertEqual(request.url.host, "api.deepseek.com")
            self.assertEqual(request.headers["Authorization"], "Bearer director-api-key-test")
            stage = inspiration.user_reports("alice", row["id"])["stage"]
            if request.url.path == "/v1/tools/asr":
                self.assertEqual(stage, "transcribing")
                self.assertIn("multipart/form-data", request.headers["Content-Type"])
                self.assertIn(b"RIFF", request.content)
                self.assertIn(b"WAVE", request.content)
                audio_requests.append(request)
                if len(audio_requests) == 2:
                    return httpx.Response(503)
                return httpx.Response(200, json={"text": "这里有人吗？", "duration_ms": 10000})
            self.assertEqual(stage, "writing")
            blocks = json.loads(request.content)["messages"][1]["content"]
            images = [block for block in blocks if block["type"] == "image_url"]
            self.assertGreaterEqual(len(images), 5)
            self.assertTrue(all(block["image_url"]["url"].startswith("data:image/jpeg;base64,") for block in images))
            self.assertFalse(any(block["type"] == "video_url" for block in blocks))
            context = json.loads(blocks[-1]["text"])
            self.assertEqual(context["input"], "sampled_video")
            self.assertEqual(len(context["audioSegments"]), 1)
            segment = context["audioSegments"][0]
            self.assertEqual(segment["start"], 0.0)
            self.assertAlmostEqual(segment["end"], 10, delta=0.15)
            self.assertEqual(segment["text"], "这里有人吗？")
            self.assertEqual(len(context["untranscribedAudioRanges"]), 1)
            self.assertAlmostEqual(context["untranscribedAudioRanges"][0][0], 10, delta=0.15)
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(REPORT)}}]})

        client = httpx.AsyncClient
        with patch.object(inspiration.httpx, "AsyncClient", side_effect=lambda **_: client(transport=httpx.MockTransport(upstream))):
            result = asyncio.run(inspiration.analyze(row, lease))
        self.assertEqual(len(audio_requests), 2)
        self.assertEqual(result["coverage"], "sampled_video")
        self.assertEqual(result["speechSource"], "asr")
        self.assertIn("1 个音频片段未能转写", result["warnings"][0])
        inspiration._finish(row["id"], lease, result=result)
        report = self.client.get(f"/inspiration/reports/{row['id']}", headers=self.alice).json()
        self.assertEqual(report["stage"], "")
        self.assertEqual(report["status"], "completed")

    def test_search_validates_and_deduplicates_result_links(self):
        calls = []

        def search(request):
            calls.append(request)
            return httpx.Response(200, json={"web": {"results": [
                {"title": "菲欧妮小剧场", "url": "https://www.bilibili.com/video/BVabc/?tracking=1"},
                {"title": "fake", "url": "https://evil.example/video/BVabc/"},
                {"title": "fake", "url": "https://www.bilibili.com@evil.example/video/BVabc/"},
            ]}})

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(search))
        with patch.object(inspiration.httpx, "AsyncClient", return_value=upstream), patch.object(inspiration, "BRAVE_KEY", "test-key"):
            response = self.client.get("/inspiration/search", params={"q": "菲欧妮"}, headers=self.alice)
        self.assertEqual(response.json(), [{"title": "菲欧妮小剧场", "url": "https://www.bilibili.com/video/BVabc/"}])
        self.assertEqual([req.url.params["freshness"] for req in calls], ["pw", "pm"])

    def test_subtitle_only_reports_hide_guessed_timestamps_and_feedback(self):
        result = inspiration.parse_report(json.dumps(REPORT), None, "", False)
        self.assertEqual(result["timeline"], [])
        self.assertIsNone(result["insights"][0]["at"])
        self.assertEqual(result["insights"][0]["audienceEvidence"], "")
        self.assertEqual(result["audienceBasis"], "content_only")
        mismatched = inspiration.parse_report(json.dumps(REPORT), None, "有人觉得节奏快。", False)
        self.assertEqual(mismatched["insights"][0]["audienceEvidence"], "")

    @unittest.skipUnless(inspiration.media_tools_available(), "FFmpeg is required for media integration")
    def test_uploaded_video_is_analyzed_as_a_private_persistent_report(self):
        clip = self.data_dir / "sample.mp4"
        captions = self.data_dir / "captions.srt"
        captions.write_text("1\n00:00:00,100 --> 00:00:00,800\n这里有人吗？\n", encoding="utf-8")
        subprocess.run([
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=320x180:r=25:d=1",
            "-f", "lavfi", "-i", "color=white:s=320x180:r=25:d=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-i", str(captions),
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]", "-map", "2:a", "-map", "3:s",
            "-c:v", "libx264", "-c:a", "aac", "-c:s", "mov_text", str(clip),
        ], check=True, timeout=10)
        upload = self.client.post("/agent/uploads", headers=self.alice, files={"image": ("sample.mp4", clip.read_bytes(), "video/mp4")})
        self.assertEqual(upload.status_code, 200, upload.text)
        reference_id = upload.json()["id"]
        payload = {"referenceId": reference_id, "allowAnalysis": True, "audienceNotes": "有观众说两人都在留座。"}
        self.assertEqual(self.client.post("/inspiration/reports", headers=self.bob, json=payload).status_code, 404)
        self.assertEqual(self.client.post("/inspiration/reports", headers=self.alice, json={**payload, "allowAnalysis": False}).status_code, 400)
        response = self.client.post("/inspiration/reports", headers=self.alice, json=payload)
        self.assertEqual(response.status_code, 202, response.text)
        identifier = response.json()["id"]
        duplicate = self.client.post("/inspiration/reports", headers=self.alice, json=payload)
        self.assertEqual(duplicate.json()["id"], identifier)
        self.assertIn(reference_id, app_config.get_state_store().list_referenced_upload_ids())
        self.assertFalse(app_config.get_state_store().delete_uploaded_reference(reference_id))
        row, lease = inspiration._claim()
        self.assertIsNone(inspiration._claim())
        self.configure_deepseek()

        def analyze(request):
            body = json.loads(request.content)
            self.assertTrue(body["stream"])
            video, context = body["messages"][1]["content"]
            self.assertTrue(video["video_url"]["url"].startswith("data:video/mp4;base64,"))
            data = json.loads(context["text"])
            self.assertIn("这里有人吗？", data["fileSubtitles"])
            self.assertTrue(data["hasAudio"])
            self.assertEqual(data["possibleCuts"], [1.0])
            chunk = json.dumps({"choices": [{"delta": {"content": json.dumps(REPORT)}}]})
            return httpx.Response(200, text=f"data: {chunk}\n\ndata: [DONE]\n\n")

        upstream = httpx.AsyncClient(transport=httpx.MockTransport(analyze))
        with patch.object(inspiration.httpx, "AsyncClient", return_value=upstream):
            result = asyncio.run(inspiration.analyze(row))
        inspiration._finish(identifier, lease, result=result)
        route = f"/inspiration/reports/{identifier}"
        report = self.client.get(route, headers=self.alice).json()
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["report"]["coverage"], "video")
        self.assertEqual(report["creativeDirection"], "")
        self.assertEqual(report["report"]["audienceBasis"], "user_notes")
        self.assertEqual(report["report"]["insights"][0]["audienceEvidence"], "两人都在留座")
        self.assertEqual(self.client.get(route, headers=self.bob).status_code, 404)
        self.assertEqual(self.client.get("/inspiration/reports", headers=self.bob).json(), [])
