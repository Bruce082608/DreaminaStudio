"""Offline Zexi capability, listing and creation contract checks."""
from collections import Counter
import unittest

from backend import dreamina_capabilities as c, model_availability as availability
from backend.creation_contract import build_creation_contract
from backend.zexi_catalog import ZEXI_MODELS


class ZexiCatalogTest(unittest.TestCase):
    def validate(self, upstream, task="multimodal2video", **kwargs):
        values = dict(model="zexi_" + upstream, task_type=task, prompt="test", ratio="16:9",
                      resolution="720p", duration=5)
        values.update(kwargs)
        return c.validate_generation_request_params(c.GenerationRequest(**values))

    def test_catalogue_and_contract(self):
        contract = build_creation_contract()
        self.assertEqual(contract["zexiModels"], ZEXI_MODELS)
        self.assertEqual(set(contract["zexiPricing"]), set(ZEXI_MODELS))
        self.assertEqual(len({m["label"] for m in ZEXI_MODELS.values()}), 24)
        self.assertEqual(Counter(m["group"] for m in ZEXI_MODELS.values()),
                         dict(select=5, ark=3, default=11, magi=1, wan=2, happywan=2))
        self.assertEqual(Counter(m["status"] for m in ZEXI_MODELS.values()),
                         dict(available=5, untested=7, unavailable=3, unknown=9))
        self.assertEqual(ZEXI_MODELS["zexi_sd2.5-速抛"]["id"], "sd2.5-速抛")
        limits = contract["multimodalReferenceLimits"]
        self.assertEqual(limits["zexi_seedance-select-flash"]["withVideo"]["total"], 20)
        self.assertEqual(limits["zexi_seedance-select-mini"]["minOutputWithVideo"], 5)
        self.assertTrue(limits["zexi_sd2.5-速抛"]["requiresImage"])
        self.assertEqual(limits["zexi_magi-2"]["maxTotalVideoSeconds"], 30)
        for model, entry in ZEXI_MODELS.items():
            with self.subTest(model=model):
                self.assertEqual(model, "zexi_" + entry["id"])
                self.assertEqual(contract["modelProviders"][model], "zexi")
                self.assertTrue(c.is_per_video_priced_model(model))
                self.assertIn(model, contract["ratioRequiredModels"])
                self.assertIn(model, limits)
                self.assertIn(model, contract["videoTaskModels"]["text2video"])
                self.assertIn(model, contract["videoTaskModels"]["multimodal2video"])
                for task in ("image2video", "frames2video"):
                    supports_frames = entry["group"] != "wan" and not entry["id"].startswith("minimax-")
                    self.assertEqual(model in c.task_models(task), supports_frames)

    def test_default_unlisted_including_existing_stores(self):
        for stored in (None, {"enabled": {"seedance2.5": True}}):
            settings = availability._parse_availability(stored)
            for model in ZEXI_MODELS:
                self.assertFalse(settings.enabled[model])
                self.assertFalse(availability.generation_is_available("text2video", model, settings))
        settings = availability._parse_availability({"enabled": {"zexi_happywan": True}})
        self.assertTrue(settings.enabled["zexi_happywan"])
        self.assertFalse(settings.enabled["zexi_happywan-prime"])

    def test_all_output_boundaries_and_frame_ratios(self):
        for model, entry in ZEXI_MODELS.items():
            for task, count in (("text2video", 0), ("image2video", 1), ("frames2video", 2), ("multimodal2video", 1)):
                if model not in c.task_models(task):
                    continue
                low, high = c.task_duration_range(task, model)
                for resolution in c.task_resolutions(task, model):
                    with self.subTest(model=model, task=task, resolution=resolution):
                        kwargs = dict(image_count=count, resolution=resolution)
                        for duration in (low, high):
                            request = self.validate(entry["id"], task, duration=duration, **kwargs)
                            self.assertEqual(request.ratio, "16:9")
                        for duration in (low - 1, high + 1):
                            with self.assertRaises(c.CapabilityError):
                                self.validate(entry["id"], task, duration=duration, **kwargs)
                        with self.assertRaisesRegex(c.CapabilityError, "画幅"):
                            self.validate(entry["id"], task, ratio="", **kwargs)
        with self.assertRaisesRegex(c.CapabilityError, "画幅"):
            self.validate("doubao-seedance-2-0-fast-260128", "frames2video", image_count=2, ratio="1:1")
        with self.assertRaises(c.CapabilityError):
            self.validate("seedance-select-mini", "multiframe2video", image_count=2)

    def test_select_conditional_limits(self):
        self.assertEqual(c.image_input_range("multimodal2video", "zexi_sd2.5-速抛"), (1, 30))
        self.assertEqual(c.image_input_range("multimodal2video", "zexi_seedance-select-flash", 1), (0, 10))
        self.assertEqual(c.task_duration_range("multimodal2video", "zexi_seedance-select-mini", 1), (5, 15))
        self.validate("seedance-select-flash", image_count=30, audio_count=10)
        self.validate("seedance-select-2.5", audio_count=10)
        self.validate("seedance-select-flash", image_count=10, audio_count=5, video_count=5,
                      reference_video_durations=(6,) * 5)
        for counts in (dict(image_count=11), dict(audio_count=6)):
            with self.assertRaises(c.CapabilityError):
                self.validate("seedance-select-flash", video_count=1, reference_video_durations=(2,), **counts)
        self.validate("seedance-select-mini", image_count=1, duration=4)
        with self.assertRaisesRegex(c.CapabilityError, "5-15"):
            self.validate("seedance-select-mini", video_count=1, reference_video_durations=(2,), duration=4)

    def test_model_specific_media(self):
        for model in ("doubao-seedance-2-0-mini-260615", "minimax-h3"):
            self.validate(model, image_count=9, audio_count=3)
            with self.assertRaises(c.CapabilityError):
                self.validate(model, video_count=1, reference_video_durations=(3,))
        self.validate("minimax-h3-high-economy-1440p", "text2video", duration=3, resolution="2k")
        self.validate("wan3.0-video", duration=2, video_count=1, reference_video_durations=(6,))
        self.validate("happywan-prime", image_count=50, audio_count=10, video_count=10,
                      duration=45, reference_video_durations=(45,) * 10)
        with self.assertRaises(c.CapabilityError):
            self.validate("happywan", audio_count=1)
        with self.assertRaises(c.CapabilityError):
            self.validate("sd2.5-速抛", video_count=1, reference_video_durations=(2,))
        self.validate("sd2.5-速抛", image_count=1, video_count=1, reference_video_durations=(2,))

    def test_probed_durations_and_aggregate_caps(self):
        for durations in ((), (None,), (0,), (float("nan"),), (float("inf"),), (1.99,), (45.01,), (3, 4)):
            with self.subTest(durations=durations), self.assertRaises(c.CapabilityError):
                self.validate("happywan", video_count=1, reference_video_durations=durations)
        for model, resolution, cap in (("seedance-select-2.0", "720p", 15), ("magi-2", "1080p", 30)):
            self.validate(model, resolution=resolution, video_count=2, reference_video_durations=(2, cap - 2))
            with self.assertRaisesRegex(c.CapabilityError, "总时长"):
                self.validate(model, resolution=resolution, video_count=2, reference_video_durations=(2, cap - 1.99))
