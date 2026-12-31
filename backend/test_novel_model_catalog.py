"""Detecting official models and adding them while the server runs."""
import asyncio
import copy
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import (
    app_config, billing, billing_service, dreamina_capabilities as capabilities, generation_providers, main,
    novel_model_catalog as catalog, novel_provider,
)
from backend.creation_contract import build_creation_contract
from backend.model_availability import load_model_availability, set_model_availability
from backend.test_studio_agent import IsolatedDataMixin

ROOT = Path(__file__).resolve().parent.parent
TABLES = [
    getattr(capabilities, name) for name in (
        "NOVEL_VIDEO_MODEL_KEYS", "NOVEL_IMAGE_MODEL_KEYS", "MODEL_LABELS", "NOVEL_DRAFT_FINAL_MODELS", "MODEL_PROVIDERS",
        "MODEL_TASK_TYPES", "MODEL_IMAGE_RATIOS", "TEXT2IMAGE_RESOLUTIONS", "IMAGE2IMAGE_RESOLUTIONS", "TEXT2VIDEO_MODELS",
        "IMAGE2VIDEO_MODELS", "FRAMES2VIDEO_MODELS", "MULTIMODAL2VIDEO_MODELS", "MODEL_VIDEO_RATIOS", "RATIO_REQUIRED_MODELS",
        "MULTIMODAL_REFERENCE_LIMITS", "IMAGE_MODEL_REFERENCE_LIMITS",
    )
] + [
    billing.NOVEL_VIDEO_CREDIT_PRICES_PER_5_SECONDS, billing.SITE_IMAGE_CREDIT_PRICES_PER_IMAGE, generation_providers.MODEL_NOTES,
]

OFFICIAL = {
    "happywan": {"name": "HappyWan", "kind": "video", "describe": {
        "ratios": ["16:9", "9:16"], "resolutions": ["480p", "720p", "1080p"], "durationRange": {"min": 4, "max": 45},
        "referenceLimits": {"image": 50, "video": 10, "audio": 10}, "usages": ["first_frame", "last_frame", "reference"],
    }},
    "vidu_q4": {"name": "Vidu Q4", "kind": "video", "describe": {
        "ratios": ["auto", "16:9", "9:16", "2:1"], "resolutions": ["720p", "1080p"], "durationRange": {"min": 3, "max": 90},
        "referenceLimits": {"image": 12, "video": 2, "audio": 0}, "usages": ["first_frame", "reference"],
    }},
    "kling_5_draft": {"name": "可灵 5 样片", "kind": "video", "describe": {"ratios": ["16:9"], "durationRange": [5, 15]}},
    "banana_3": {"name": "Banana 3", "kind": "image", "describe": {
        "ratios": ["1:1", "16:9"], "resolutions": ["1K", "2K"], "referenceLimits": {"image": 4},
    }},
    "mystery": {"name": "Mystery", "kind": "video", "describe": {"something": "else"}},
}


async def official_cli(arguments, **_):
    def answer(data):
        return novel_provider.NovelEnvelope(0, {"status": "success", "data": data}, "", "")

    option = dict(zip(arguments, arguments[1:]))
    command = tuple(arguments[:2])
    if arguments == ["--version"]:
        return novel_provider.NovelEnvelope(0, None, "jimeng-novel 1.0.24 (abc)", "")
    if command == ("model", "list"):
        return answer({"scenes": ["x"], "models": [
            {"modelId": key, "name": item["name"], "kind": item["kind"]}
            for key, item in OFFICIAL.items() if item["kind"] == option["--type"]
        ]})
    if command == ("model", "describe"):
        return answer(OFFICIAL[option["--model-id"]]["describe"])
    if command == ("credit", "estimate"):
        if option["--model"] == "kling_5":
            return answer({"items": [{"estimatedCredits": 200}]})
        return answer({"items": [{"estimatedCredits": 3 if "count=1" in arguments else 100}]})
    raise AssertionError(f"Unexpected command: {arguments}")


class ParserTest(unittest.TestCase):
    def test_the_same_facts_in_different_shapes(self):
        expected = {"resolutions": ["720p", "1080p"], "ratios": ["16:9", "9:16"], "duration": [4, 30]}
        shapes = [
            {"resolutions": ["1080p", "720p"], "ratios": ["9:16", "16:9"], "duration": {"min": 4, "max": 30}},
            {"parameters": [
                {"name": "resolution", "options": [{"value": "720P"}, {"value": "1080P"}], "default": "720P"},
                {"name": "ratio", "enum": ["16:9", "9:16"]},
                {"name": "duration", "minimum": 4, "maximum": 30, "step": 1},
            ]},
            {"model": {"params": {"resolution": {"values": ["720p", "1080p"]}, "ratio": {"values": ["16:9", "9:16"]},
                                  "duration": {"values": [4, 5, 10, 30]}}}},
            {"比例": "16:9 / 9:16", "分辨率": "720p、1080p", "durationRange": "4-30 秒"},
        ]
        for shape in shapes:
            with self.subTest(shape=shape):
                parsed = catalog.parse_description("video", shape)
                self.assertEqual({name: parsed[name] for name in expected}, expected)

    def test_references_and_frames(self):
        listed = catalog.parse_description("video", {"referenceLimits": [
            {"type": "image", "max": 9}, {"type": "video", "maxCount": 3}, {"type": "audio", "max": 0},
        ], "firstFrame": True, "lastFrame": {"supported": False}})
        self.assertEqual(listed["references"], {"image": 9, "video": 3, "audio": 0, "total": 12})
        self.assertIs(listed["firstFrame"], True)
        self.assertIs(listed["lastFrame"], False)

    def test_unknown_answers_are_reported_not_guessed(self):
        parsed = catalog.parse_description("video", {"something": "else", "nested": [1, None, {"x": True}]})
        self.assertEqual(parsed["missing"], ["分辨率", "画幅", "参考素材上限", "时长", "首帧", "尾帧"])
        self.assertTrue(all(parsed[name] is None for name in ("resolutions", "ratios", "duration", "references", "firstFrame")))

    def test_site_limits_cap_the_official_ones(self):
        parsed = catalog.parse_description("video", OFFICIAL["vidu_q4"]["describe"])
        self.assertEqual(parsed["duration"], [3, 60])
        self.assertEqual(parsed["unsupported"], ["2:1"])
        self.assertIn("90 秒", parsed["notes"][0])


class CatalogTest(IsolatedDataMixin, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.start_isolated_data()
        self.tables = [copy.deepcopy(table) for table in TABLES]
        self.admin = self.add_user("catalog-admin", "catalog-admin@example.com", role="admin")
        self.user = self.add_user("catalog-user", "catalog@example.com", balance=5000)
        self.client = TestClient(main.app)
        home = self.data_dir / "n1"
        home.mkdir()
        store = main.get_state_store()
        store.create_jimeng_account({"id": "n1", "displayName": "n1", "homeDir": str(home), "tokenPoolFile": str(home / "pool.json"), "enabled": True})
        store.update_jimeng_account("n1", {"novelLoginState": "logged_in"})
        self.cli_patches = [
            patch.object(novel_provider, "run_novel", official_cli),
            patch.object(novel_provider, "novel_cli_available", return_value=True),
            patch.object(catalog, "latest_cli_version", AsyncMock(return_value="1.0.25")),
        ]
        for active in self.cli_patches:
            active.start()

    async def asyncTearDown(self):
        for active in reversed(self.cli_patches):
            active.stop()
        self.client.close()
        for table, saved in zip(TABLES, self.tables):
            table.clear()
            table.update(saved)
        novel_provider.reset_ready_cache()
        self.stop_isolated_data()

    def auth(self, user):
        return {"Authorization": f"Bearer {main.create_auth_token(user.email)}"}

    def vidu(self, **updates):
        return {
            "key": "vidu_q4", "label": "Vidu Q4", "resolutions": ["1080p", "720p"], "ratios": ["9:16", "16:9"],
            "durationMin": 3, "durationMax": 60, "firstFrame": True,
            "references": {"image": 12, "video": 2, "audio": 0}, "prices": {"720p": 130, "1080p": 300}, **updates,
        }

    def add(self, payload, status=200):
        response = self.client.post("/admin/models/official", json=payload, headers=self.auth(self.admin))
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    async def test_scan_separates_new_known_and_changed_models(self):
        await catalog.run_scan()
        status = catalog.catalog_status()
        models = {entry["key"]: entry for entry in status["models"]}
        self.assertEqual(set(models), set(OFFICIAL))
        self.assertEqual((status["cliVersion"], status["latestCliVersion"]), ("1.0.24", "1.0.25"))
        self.assertEqual(models["happywan"]["siteModel"], "novel_happywan")
        self.assertEqual(models["happywan"]["differences"], ["画幅：官方 16:9 / 9:16，站内 1:1 / 3:4 / 16:9 / 4:3 / 9:16 / 21:9"])
        self.assertIsNone(models["vidu_q4"]["siteModel"])
        self.assertEqual(models["vidu_q4"]["quotes"], {"720p": 100, "1080p": 100})
        self.assertEqual(models["vidu_q4"]["suggested"], {"720p": 130, "1080p": 130})
        self.assertEqual((models["kling_5_draft"]["draft"], models["kling_5_draft"]["suggestedFinal"]), (True, 260))
        self.assertEqual(models["banana_3"]["suggested"], {"1k": 4, "2k": 4})
        self.assertEqual(models["mystery"]["quotes"], {})
        self.assertIn("novel_wan3.0", status["withdrawn"])

    async def test_an_added_video_model_works_everywhere_and_starts_unlisted(self):
        await catalog.run_scan()
        before = self.client.get("/models/availability").json()["catalogUpdatedAt"]
        self.assertEqual(self.add(self.vidu()), {"model": "novel_vidu_q4", "created": True})
        self.assertIsNone(before)
        self.assertTrue(self.client.get("/models/availability").json()["catalogUpdatedAt"])
        self.assertFalse(load_model_availability().enabled["novel_vidu_q4"])
        set_model_availability("novel_vidu_q4", True)
        self.assertTrue(self.client.get("/models/availability").json()["enabled"]["novel_vidu_q4"])

        request = capabilities.validate_generation_request_params(capabilities.GenerationRequest(
            task_type="multimodal2video", model="novel_vidu_q4", prompt="海边", ratio="9:16", resolution="1080p", duration=60, image_count=12,
        ))
        self.assertEqual(billing_service.calculate_generation_credit_cost(request), 3600)
        for task_type, count in (("frames2video", 2), ("text2video", 1)):
            with self.assertRaises(capabilities.CapabilityError):
                capabilities.validate_generation_request_params(capabilities.GenerationRequest(
                    task_type=task_type, model="novel_vidu_q4", prompt="海边", resolution="1080p", duration=5, image_count=count,
                ))
        arguments = novel_provider.build_node_arguments(
            task_type="text2video", model="novel_vidu_q4", prompt="海边", ratio="16:9", resolution="720p", duration=5,
        )
        self.assertEqual(arguments[arguments.index("--model") + 1], "vidu_q4")
        contract = self.client.get("/creation-contract").json()
        self.assertEqual(contract["modelLabels"], {"novel_vidu_q4": "Vidu Q4"})
        self.assertIn("novel_vidu_q4", contract["videoTaskModels"]["image2video"])
        self.assertNotIn("novel_vidu_q4", contract["videoTaskModels"]["frames2video"])

    async def test_added_models_survive_a_restart_and_keep_saved_prices(self):
        await catalog.run_scan()
        prices = billing_service.load_generation_pricing()
        prices.videoModels["seedance2.5"] = 77
        billing_service.save_generation_pricing(prices)
        self.add(self.vidu())
        saved = billing_service.load_generation_pricing()
        self.assertEqual((saved.videoModels["seedance2.5"], saved.novelVideoModels["novel_vidu_q4"]["1080p"]), (77, 300))
        saved.novelVideoModels["novel_vidu_q4"]["1080p"] = 333
        billing_service.save_generation_pricing(saved)
        for table, original in zip(TABLES, self.tables):
            table.clear()
            table.update(copy.deepcopy(original))
        self.assertNotIn("novel_vidu_q4", capabilities.TEXT2VIDEO_MODELS)
        self.assertEqual(catalog.load_registered_models(), 1)
        self.assertEqual(capabilities.TEXT2VIDEO_MODELS["novel_vidu_q4"]["duration"], (3, 60))
        self.assertEqual(billing_service.load_generation_pricing().novelVideoModels["novel_vidu_q4"]["1080p"], 333)

    async def test_a_known_model_takes_the_official_parameters_and_stays_listed(self):
        await catalog.run_scan()
        set_model_availability("novel_happywan", True)
        result = self.add({
            "key": "happywan", "label": "HappyWan", "resolutions": ["720p", "1080p"], "ratios": ["16:9", "9:16"],
            "durationMin": 4, "durationMax": 45, "firstFrame": True, "lastFrame": True,
            "references": {"image": 50, "video": 10, "audio": 10}, "prices": {"720p": 70, "1080p": 215},
        })
        self.assertEqual(result, {"model": "novel_happywan", "created": False})
        self.assertTrue(load_model_availability().enabled["novel_happywan"])
        self.assertEqual(billing_service.load_generation_pricing().novelVideoModels["novel_happywan"], {"720p": 70, "1080p": 215})
        entry = next(item for item in catalog.catalog_status()["models"] if item["key"] == "happywan")
        self.assertEqual(entry["differences"], ["分辨率：官方 480p / 720p / 1080p，站内 720p / 1080p"])

    async def test_sample_and_image_models(self):
        await catalog.run_scan()
        sample = {
            "key": "kling_5_draft", "label": "可灵 5 样片", "resolutions": ["480p"], "ratios": ["16:9"],
            "durationMin": 5, "durationMax": 15, "draft": True, "prices": {"480p": 130},
        }
        self.assertIn("转正片", self.add(sample, 400)["detail"])
        self.add({**sample, "finalPrice": 260})
        self.assertEqual(capabilities.NOVEL_DRAFT_FINAL_MODELS["novel_kling_5_draft"], "novel_kling_5_draft_final")
        self.assertFalse(load_model_availability().enabled["novel_kling_5_draft_final"])
        self.assertEqual(
            billing_service.load_generation_pricing().novelVideoModels["novel_kling_5_draft_final"], {"1080p": 260},
        )
        self.add({
            "key": "banana_3", "label": "Banana 3", "resolutions": ["1k", "2k"], "ratios": ["1:1", "16:9"],
            "references": {"image": 4}, "prices": {"1k": 4, "2k": 5},
        })
        option = next(item for item in self.client.get("/creation-contract").json()["imageModelOptions"] if item["value"] == "novel_banana_3")
        self.assertEqual(option, {"value": "novel_banana_3", "label": "Banana 3", "resolutions": ["1k", "2k"]})
        with self.assertRaises(capabilities.CapabilityError):
            capabilities.validate_generation_request_params(capabilities.GenerationRequest(
                task_type="image2image", model="novel_banana_3", prompt="猫", resolution="2k", image_count=5,
            ))

    async def test_bad_input_changes_nothing(self):
        self.assertIn("请先检测", self.add(self.vidu(), 409)["detail"])
        await catalog.run_scan()
        for updates in (
            {"resolutions": ["8k"], "prices": {"8k": 1}}, {"ratios": ["2:1"]}, {"prices": {"720p": 130}}, {"label": "   "},
            {"durationMin": 10, "durationMax": 5}, {"firstFrame": False, "lastFrame": True}, {"prices": {"720p": 0, "1080p": 5}},
        ):
            with self.subTest(updates=updates):
                self.add(self.vidu(**updates), 400)
        self.add(self.vidu(key="--help"), 422)
        self.assertNotIn("novel_vidu_q4", capabilities.TEXT2VIDEO_MODELS)
        self.assertEqual(catalog.load_registered_models(), 0)

    async def test_routes_are_for_administrators(self):
        for method, path, body in (
            ("get", "/admin/models/official", None), ("post", "/admin/models/official/scan", None), ("post", "/admin/models/official", self.vidu()),
        ):
            for headers, status in ({}, 401), (self.auth(self.user), 403):
                response = getattr(self.client, method)(path, headers=headers, **({"json": body} if body else {}))
                self.assertEqual(response.status_code, status)

    async def test_background_scan_reports_its_failure(self):
        main.get_state_store().update_jimeng_account("n1", {"novelLoginState": "not_logged_in"})
        started = catalog.start_scan()
        self.assertTrue(started["scan"]["running"])
        await asyncio.wait_for(catalog._scan_task, 5)
        self.assertFalse(catalog.catalog_status()["scan"]["running"])
        self.assertIn("短剧 CLI 授权", catalog.catalog_status()["scan"]["error"])

    async def test_the_browser_applies_the_contract_of_an_added_model(self):
        await catalog.run_scan()
        self.add(self.vidu())
        pricing = billing_service.load_generation_pricing().model_dump()
        source = (
            "import * as c from './src/config/creation.js'; let input=''; for await (const x of process.stdin) input+=x;"
            "const data=JSON.parse(input); const draft={taskType:'multimodal2video',model:'novel_vidu_q4',resolution:'1080p',prompt:'t',"
            "duration:60,ratio:'9:16',generateNum:1,imageCount:12};"
            "const before=c.validateGenerationDraft(draft); c.applyCreationContract(data.contract);"
            "console.log(JSON.stringify({before,after:c.validateGenerationDraft(draft),label:c.modelDisplayName('text2video','novel_vidu_q4'),"
            "provider:c.modelProvider('novel_vidu_q4'),price:c.calculateTaskCreditCost(draft,data.pricing),"
            "tooLong:c.validateGenerationDraft({...draft,imageCount:13})}));"
        )
        result = subprocess.run(
            ["node", "--input-type=module", "-e", source], input=json.dumps({"contract": build_creation_contract(), "pricing": pricing}),
            text=True, encoding="utf-8", capture_output=True, cwd=ROOT, check=True,
        )
        answer = json.loads(result.stdout)
        self.assertIn("不支持模型", answer["before"])
        self.assertEqual((answer["after"], answer["label"], answer["provider"], answer["price"]), ("", "Vidu Q4", "novel", 3600))
        self.assertIn("12 张", answer["tooLong"])


if __name__ == "__main__":
    unittest.main()
