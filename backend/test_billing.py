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
            },
        )


if __name__ == "__main__":
    unittest.main()
