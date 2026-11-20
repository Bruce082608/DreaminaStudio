"""Per-video Ark pricing, reference-video validation and media probing."""
import struct
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from backend import billing
from backend.dreamina_capabilities import (
    CapabilityError,
    GenerationRequest,
    FRAMES2VIDEO_MODELS,
    IMAGE2VIDEO_MODELS,
    MULTIMODAL2VIDEO_MODELS,
    TEXT2VIDEO_MODELS,
    generation_allows_parallel,
    provider_for_model,
    task_ratios,
    validate_generation_request_params,
)
from backend.media_probe import probe_image_size, probe_iso_media_duration


class ArkOfficialPriceTest(unittest.TestCase):
    """Official 16:9 / 5 second example prices from the Ark price page."""

    def assertCost(self, model, resolution, expected, input_video_seconds=0.0):
        cost = billing.ark_estimated_cost_yuan(model, resolution, "16:9", 5, input_video_seconds)
        self.assertAlmostEqual(cost, expected, places=2, msg=f"{model} {resolution}")

    def test_examples_without_input_video(self):
        self.assertCost("ark_seedance2.0", "480p", 2.31)
        self.assertCost("ark_seedance2.0", "720p", 4.97)
        self.assertCost("ark_seedance2.0", "1080p", 12.39)
        self.assertCost("ark_seedance2.0", "4k", 25.27)
        self.assertCost("ark_seedance2.0_fast", "480p", 1.86)
        self.assertCost("ark_seedance2.0_fast", "720p", 4.00)
        self.assertCost("ark_seedance2.0_mini", "480p", 1.16)
        self.assertCost("ark_seedance2.0_mini", "720p", 2.48)

    def test_examples_with_input_video_use_minimum_and_lower_unit_price(self):
        # Input 2-4 s bills the minimum; 15 s input is the official maximum.
        self.assertCost("ark_seedance2.0", "720p", 5.44, input_video_seconds=2)
        self.assertCost("ark_seedance2.0", "720p", 5.44, input_video_seconds=4)
        self.assertCost("ark_seedance2.0", "720p", 12.10, input_video_seconds=15)
        self.assertCost("ark_seedance2.0", "4k", 62.21, input_video_seconds=15)
        self.assertCost("ark_seedance2.0_mini", "720p", 2.72, input_video_seconds=3)

    def test_credit_quotes_round_up_and_respect_minimum(self):
        self.assertEqual(billing.calculate_ark_credit_cost("ark_seedance2.0", "720p", "16:9", 5), 105)
        self.assertEqual(billing.calculate_ark_credit_cost("ark_seedance2.0", "4k", "16:9", 5), 531)
        self.assertEqual(billing.calculate_ark_credit_cost("ark_seedance2.0_mini", "480p", "16:9", 5), 25)
        self.assertEqual(
            billing.calculate_ark_credit_cost(
                "ark_seedance2.0_mini", "480p", "16:9", 4, credits_per_yuan=1, minimum_credits=10
            ),
            10,
        )
        self.assertEqual(
            billing.calculate_ark_credit_cost("ark_seedance2.0", "720p", "16:9", 5, credits_per_yuan=10.5),
            53,
        )

    def test_adaptive_ratio_quotes_the_largest_output_size(self):
        adaptive = billing.calculate_ark_credit_cost("ark_seedance2.0", "720p", "adaptive", 5)
        widest = max(
            billing.calculate_ark_credit_cost("ark_seedance2.0", "720p", ratio, 5)
            for ratio in billing.ARK_OUTPUT_PIXELS["720p"]
        )
        self.assertEqual(adaptive, widest)
        self.assertEqual(billing.calculate_ark_credit_cost("ark_seedance2.0", "720p", "", 5), widest)

    def test_unsupported_combinations_are_rejected(self):
        with self.assertRaises(HTTPException):
            billing.calculate_ark_credit_cost("ark_seedance2.0_fast", "1080p", "16:9", 5)
        with self.assertRaises(HTTPException):
            billing.ark_output_pixels("8k", "16:9")


class ProviderCapabilityTest(unittest.TestCase):
    def request(self, **values):
        defaults = dict(task_type="text2video", prompt="海边日落", model="ark_seedance2.0", resolution="720p", duration=5)
        defaults.update(values)
        return GenerationRequest(**defaults)

    def test_provider_mapping_and_task_support(self):
        self.assertEqual(provider_for_model("ark_seedance2.0_fast"), "ark")
        self.assertEqual(provider_for_model("local_wan2.2"), "comfyui")
        self.assertEqual(provider_for_model("seedance2.0"), "jimeng")
        self.assertIn("local_wan2.2", TEXT2VIDEO_MODELS)
        self.assertIn("local_wan2.2", IMAGE2VIDEO_MODELS)
        self.assertNotIn("local_wan2.2", FRAMES2VIDEO_MODELS)
        self.assertNotIn("local_wan2.2", MULTIMODAL2VIDEO_MODELS)
        for model in ("ark_seedance2.0", "ark_seedance2.0_fast", "ark_seedance2.0_mini"):
            self.assertIn(model, FRAMES2VIDEO_MODELS)
            self.assertIn(model, MULTIMODAL2VIDEO_MODELS)
            self.assertTrue(generation_allows_parallel("text2video", model))
        self.assertEqual(task_ratios("text2video", "local_wan2.2"), ("9:16", "16:9", "1:1"))

    def test_local_model_is_fixed_to_480p_five_seconds(self):
        validate_generation_request_params(self.request(model="local_wan2.2", resolution="480p", ratio="9:16"))
        with self.assertRaises(CapabilityError):
            validate_generation_request_params(self.request(model="local_wan2.2", resolution="720p"))
        with self.assertRaises(CapabilityError):
            validate_generation_request_params(self.request(model="local_wan2.2", resolution="480p", duration=8))
        with self.assertRaises(CapabilityError):
            validate_generation_request_params(self.request(model="local_wan2.2", resolution="480p", ratio="21:9"))

    def test_ark_reference_videos_need_probed_durations_within_limits(self):
        base = dict(task_type="multimodal2video", video_count=2, image_count=0)
        validate_generation_request_params(self.request(**base, reference_video_durations=(5.0, 9.5)))
        with self.assertRaisesRegex(CapabilityError, "无法识别参考视频时长"):
            validate_generation_request_params(self.request(**base, reference_video_durations=(5.0,)))
        with self.assertRaisesRegex(CapabilityError, "无法识别参考视频时长"):
            validate_generation_request_params(self.request(**base, reference_video_durations=(5.0, 0.0)))
        with self.assertRaisesRegex(CapabilityError, "2-15 秒"):
            validate_generation_request_params(self.request(**base, reference_video_durations=(1.0, 5.0)))
        with self.assertRaisesRegex(CapabilityError, "总时长不能超过 15 秒"):
            validate_generation_request_params(self.request(**base, reference_video_durations=(8.0, 8.0)))
        # Jimeng models keep their own behaviour without probed durations.
        validate_generation_request_params(self.request(**base, model="seedance2.0_vip"))


def _box(box_type: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", len(payload) + 8) + box_type + payload


class MediaProbeTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def write(self, name: str, content: bytes) -> Path:
        path = self.directory / name
        path.write_bytes(content)
        return path

    def test_mvhd_duration_with_moov_after_mdat(self):
        mvhd = _box(b"mvhd", b"\x00\x00\x00\x00" + struct.pack(">IIII", 0, 0, 1000, 7250) + b"\x00" * 80)
        content = _box(b"ftyp", b"isom\x00\x00\x02\x00") + _box(b"mdat", b"\x00" * 4096) + _box(b"moov", mvhd)
        self.assertEqual(probe_iso_media_duration(self.write("clip.mp4", content)), 7.25)

    def test_version_one_mvhd_and_invalid_files(self):
        mvhd = _box(b"mvhd", b"\x01\x00\x00\x00" + struct.pack(">QQIQ", 0, 0, 600, 1800) + b"\x00" * 80)
        content = _box(b"ftyp", b"qt  \x00\x00\x02\x00") + _box(b"moov", mvhd)
        self.assertEqual(probe_iso_media_duration(self.write("clip.mov", content)), 3.0)
        self.assertIsNone(probe_iso_media_duration(self.write("broken.mp4", b"not a movie")))
        self.assertIsNone(probe_iso_media_duration(self.directory / "missing.mp4"))

    def test_image_sizes(self):
        png = b"\x89PNG\r\n\x1a\n" + _box(b"IHDR", struct.pack(">II", 832, 480) + b"\x08\x02\x00\x00\x00")
        self.assertEqual(probe_image_size(self.write("frame.png", png)), (832, 480))
        jpeg = b"\xff\xd8" + b"\xff\xe0" + struct.pack(">H", 4) + b"\x00\x00" + b"\xff\xc0" + struct.pack(">HBHH", 11, 8, 1280, 720)
        self.assertEqual(probe_image_size(self.write("frame.jpg", jpeg)), (720, 1280))
        self.assertIsNone(probe_image_size(self.write("frame.txt", b"plain text")))


if __name__ == "__main__":
    unittest.main()
