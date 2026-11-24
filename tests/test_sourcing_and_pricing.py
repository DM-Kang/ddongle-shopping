"""Tests for domestic demand analysis, China connectors, and pricing margin calculator."""

import unittest

from services.pricing.calculator import PricingCalculator
from services.sourcing.connectors import (
    ChinaSourcingService,
    calculate_seller_reliability,
    detect_platform,
    extract_item_id,
)
from services.sourcing.demand import DemandAnalyzer
from shared.schemas import BusinessModel, ChinaPlatform, MarketplaceType


class SourcingAndPricingTests(unittest.TestCase):
    def test_demand_scoring_ranks_low_competition_higher(self) -> None:
        analyzer = DemandAnalyzer()
        results = analyzer.analyze_keywords(["데스크오거나이저", "무선충전기"])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].keyword, "데스크오거나이저")
        self.assertLess(results[0].competition_ratio, results[1].competition_ratio)

    def test_platform_and_item_id_parsing(self) -> None:
        self.assertEqual(
            detect_platform("https://detail.1688.com/offer/741239851201.html"),
            ChinaPlatform.ALI_1688,
        )
        self.assertEqual(
            extract_item_id("https://item.taobao.com/item.htm?id=698812340911"),
            "698812340911",
        )
        self.assertEqual(
            detect_platform("https://www.aliexpress.com/item/1005006821449201.html"),
            ChinaPlatform.ALIEXPRESS,
        )

    def test_seller_reliability_scoring(self) -> None:
        seller = calculate_seller_reliability(
            seller_name="Test Factory",
            years_active=6.0,
            repeat_purchase_rate=0.35,
            ship_48h_rate=0.96,
            rating=4.9,
        )
        self.assertGreaterEqual(seller.score, 88.0)
        self.assertEqual(seller.grade, "S")

    def test_pricing_volumetric_weight_and_customs_modes(self) -> None:
        sourcing = ChinaSourcingService()
        candidate = sourcing.fetch_by_url(
            "https://detail.1688.com/offer/741239851201.html",
            overrides={
                "actual_weight_kg": 0.4,
                "dimensions_cm": (40.0, 30.0, 20.0),  # volumetric = 4.0 kg
            },
        )
        calc = PricingCalculator()
        agency = calc.calculate(
            candidate,
            marketplace=MarketplaceType.NAVER,
            business_model=BusinessModel.BUYING_AGENCY,
            target_margin_rate=0.30,
        )
        bulk = calc.calculate(
            candidate,
            marketplace=MarketplaceType.NAVER,
            business_model=BusinessModel.BULK_IMPORT,
            target_margin_rate=0.30,
        )
        self.assertEqual(agency.billable_weight_kg, 4.0)
        self.assertTrue(agency.is_duty_exempt)
        self.assertEqual(agency.customs_duty_krw, 0)
        self.assertGreaterEqual(agency.estimated_margin_rate, 0.28)
        self.assertFalse(bulk.is_duty_exempt)
        self.assertGreater(bulk.customs_duty_krw + bulk.vat_krw, 0)
        self.assertGreater(bulk.recommended_price_krw, agency.recommended_price_krw)


if __name__ == "__main__":
    unittest.main()
