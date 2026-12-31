"""Simulated progress: measured times, the shared curve and run synchronisation."""
import time
import unittest

from backend import generation_timing as timing
from backend.dreamina_capabilities import TEXT2IMAGE_RESOLUTIONS, TEXT2VIDEO_MODELS
from backend.schemas import AgentRun, AgentRunScene

# Same points as src/utils/generationProgress.test.js.
CURVE_SAMPLES = [
    (0, 5.0), (25, 38.8125), (50, 64.25), (75, 81.3125), (100, 90.0),
    (150, 95.689), (200, 97.782), (300, 98.835), (1000, 99.0),
]


def make_run(**overrides):
    now = time.time()
    fields = dict(
        id="run-1", userId="user-1", userEmail="u@example.com", idea="", style="", ratio="16:9", status="generating", stage="jimeng_generating", progress=20,
        taskType="text2video", jimengModel="novel_seedance2.0fast_vip", resolution="480p",
        duration=4, mediaType="video", createdAt=now, updatedAt=now,
        scenes=[AgentRunScene(id="run-1-scene-1", number="01", time="", title="", prompt="", duration=4)],
    )
    fields.update(overrides)
    return AgentRun(**fields)


class CurveTest(unittest.TestCase):
    def test_curve_matches_the_frontend_samples(self):
        for elapsed, expected in CURVE_SAMPLES:
            self.assertAlmostEqual(timing.simulated_progress(elapsed, 100), expected, places=2)

    def test_curve_is_monotonic_and_never_reaches_done(self):
        values = [timing.simulated_progress(second, 120) for second in range(0, 2000)]
        self.assertEqual(values, sorted(values))
        self.assertLessEqual(max(values), timing.MAX_PERCENT)
        self.assertLess(max(values), 100)

    def test_curve_is_smooth_where_the_tail_starts(self):
        before = timing.simulated_progress(99.999, 100)
        after = timing.simulated_progress(100.001, 100)
        self.assertAlmostEqual(before, after, places=2)


class ExpectedSecondsTest(unittest.TestCase):
    def test_every_selectable_model_has_a_measurement_or_fallback(self):
        for model in list(TEXT2VIDEO_MODELS) + list(TEXT2IMAGE_RESOLUTIONS):
            media = "image" if model in TEXT2IMAGE_RESOLUTIONS else "video"
            seconds = timing.expected_generation_seconds("text2video" if media == "video" else "text2image", model, media_type=media)
            self.assertGreaterEqual(seconds, timing.MIN_EXPECTED_SECONDS, model)

    def test_measured_setting_returns_the_measured_time(self):
        for model, seconds in timing.BASE_SECONDS.items():
            if model in TEXT2IMAGE_RESOLUTIONS or model == "image_upscale":
                continue
            task = "multiframe2video" if model == "multiframe2video" else "text2video"
            self.assertEqual(
                timing.expected_generation_seconds(
                    task, model, timing.BASE_RESOLUTION.get(model, "480p"), timing.BASE_DURATION.get(model, 4)
                ),
                seconds,
                model,
            )

    def test_larger_outputs_take_longer(self):
        base = timing.expected_generation_seconds("text2video", "novel_seedance2.5", "480p", 4)
        self.assertGreater(timing.expected_generation_seconds("text2video", "novel_seedance2.5", "1080p", 4), base)
        self.assertGreater(timing.expected_generation_seconds("text2video", "novel_seedance2.5", "480p", 15), base)

    def test_unknown_models_use_media_fallbacks(self):
        self.assertEqual(timing.expected_generation_seconds("text2video", "future-model"), timing.DEFAULT_VIDEO_SECONDS)
        self.assertEqual(
            timing.expected_generation_seconds("text2image", "future-model", "2k", media_type="image"),
            timing.DEFAULT_IMAGE_SECONDS,
        )


class RunProgressTest(unittest.TestCase):
    def test_queued_run_shows_a_small_value(self):
        run = make_run(status="queued", stage="jimeng_queued", generationStartedAt=None)
        self.assertEqual(timing.run_progress(run), timing.QUEUED_PERCENT)

    def test_generating_run_follows_elapsed_time(self):
        started = 1_000_000.0
        run = make_run(generationStartedAt=started, expectedGenerationSeconds=200)
        self.assertEqual(timing.run_progress(run, now=started), 5)
        self.assertEqual(timing.run_progress(run, now=started + 100), 64)
        self.assertEqual(timing.run_progress(run, now=started + 200), 90)
        self.assertEqual(timing.run_progress(run, now=started + 5000), 99)

    def test_local_worker_keeps_its_real_progress(self):
        run = make_run(jimengModel="local_wan2.2", generationStartedAt=1.0, progress=40)
        self.assertIsNone(timing.run_progress(run, now=1000.0))
        self.assertEqual(timing.display_progress(run, now=1000.0), 40)

    def test_finished_runs_are_not_simulated(self):
        for status in ("completed", "failed", "cancelled"):
            run = make_run(status=status, generationStartedAt=1.0, progress=100)
            self.assertIsNone(timing.run_progress(run, now=50.0))
        ready = make_run(stage="result_ready", generationStartedAt=1.0, progress=96)
        self.assertEqual(timing.display_progress(ready, now=5000.0), 96)


class SyncRunTest(unittest.TestCase):
    def test_sync_replaces_the_fixed_value_with_time_based_progress(self):
        from backend import agent_service
        from backend.schemas import Shot

        run = make_run(generationStartedAt=time.time() - 120)
        shot = Shot(id="run-1-scene-1", prompt="", status="generating", progress=5)
        agent_service.sync_run_from_shots(run, persist=False, shot_lookup={shot.id: shot})
        expected = timing.expected_generation_seconds("text2video", "novel_seedance2.0fast_vip", "480p", 4)
        self.assertEqual(run.expectedGenerationSeconds, expected)
        self.assertGreater(run.progress, 24)  # the old formula stayed at 20 + 5 * 0.75
        self.assertLess(run.progress, 99)

    def test_sync_still_finishes_at_result_ready(self):
        from backend import agent_service
        from backend.schemas import Shot

        run = make_run(generationStartedAt=time.time() - 30)
        shot = Shot(id="run-1-scene-1", prompt="", status="completed", progress=100)
        agent_service.sync_run_from_shots(run, persist=False, shot_lookup={shot.id: shot})
        self.assertEqual(run.stage, "result_ready")
        self.assertEqual(run.progress, 96)


if __name__ == "__main__":
    unittest.main()
