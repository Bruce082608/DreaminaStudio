import unittest

from backend import billing


class BillingTest(unittest.TestCase):
    def test_seedance_25_price_is_130_credits_per_five_seconds(self):
        normalize = lambda model: model

        self.assertEqual(billing.calculate_video_credit_cost("seedance2.5", [5], normalize), 130)
        self.assertEqual(billing.calculate_video_credit_cost("seedance2.5", [10], normalize), 260)
        self.assertEqual(billing.calculate_video_credit_cost("seedance2.5", [15], normalize), 390)

    def test_pricing_only_contains_discoverable_seedance_models(self):
        self.assertEqual(
            set(billing.SITE_CREDIT_PRICES_PER_5_SECONDS),
            {
                "seedance2.5",
                "seedance2.0",
                "seedance2.0_vip",
                "seedance2.0fast",
                "seedance2.0fast_vip",
                "seedance2.0mini",
                "seedance1.0fast",
                "seedance1.5pro",
            },
        )

    def test_video_resolution_multipliers(self):
        normalize = lambda model: model

        self.assertEqual(
            billing.calculate_video_credit_cost("seedance2.5", [10], normalize, "1080p"),
            520,
        )
        self.assertEqual(
            billing.calculate_video_credit_cost("seedance2.0_vip", [5], normalize, "4k"),
            280,
        )

    def test_image_pricing_covers_every_official_model_resolution(self):
        from backend.dreamina_capabilities import TEXT2IMAGE_RESOLUTIONS

        for model, resolutions in TEXT2IMAGE_RESOLUTIONS.items():
            for resolution in resolutions:
                cost = billing.calculate_image_credit_cost(model, resolution, 1)
                self.assertGreater(cost, 0, f"{model}/{resolution} 不应免费")

    def test_image_cost_scales_with_generate_num(self):
        single = billing.calculate_image_credit_cost("5.0", "2k", 1)
        self.assertEqual(billing.calculate_image_credit_cost("5.0", "2k", 10), single * 10)

    def test_image_upscale_pricing(self):
        self.assertGreater(billing.calculate_image_upscale_credit_cost("2k"), 0)
        self.assertGreater(
            billing.calculate_image_upscale_credit_cost("8k"),
            billing.calculate_image_upscale_credit_cost("4k"),
        )

    def test_multiframe_cost_uses_total_duration_blocks(self):
        base = billing.MULTIFRAME_CREDIT_PRICE_PER_5_SECONDS
        self.assertEqual(billing.calculate_multiframe_credit_cost(6.0, "720p"), base * 2)
        self.assertEqual(billing.calculate_multiframe_credit_cost(5.0, "720p"), base)
        self.assertEqual(billing.calculate_multiframe_credit_cost(6.0, "1080p"), base * 4)


if __name__ == "__main__":
    unittest.main()
