"""Tests for domestic demand analysis, China connectors, and pricing margin calculator."""

from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

from services.api.pipeline import SourcingPipelineOrchestrator
from services.pricing.benchmark import MarketBenchmarkService
from services.pricing.calculator import PricingCalculator
from services.sourcing.ali1688_api import Ali1688CrossBorderClient
from services.sourcing.connectors import (
    ChinaSourcingService,
    calculate_seller_reliability,
    detect_platform,
    extract_item_id,
)
from services.sourcing.demand import DemandAnalyzer
from shared.config import Settings
from shared.schemas import (
    BusinessModel,
    ChinaPlatform,
    ComplianceReport,
    ComplianceStatus,
    MarketplaceType,
    SellabilityVerdict,
)
from shared.storage import ProductRepository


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

    def test_1688_aop_signature_detail_keyword_and_pipeline_hydration(self) -> None:
        # 1. Exact Ocean Protocol HMAC-SHA1 uppercase hex test vector
        sig = Ali1688CrossBorderClient.generate_aop_signature(
            app_secret="test123",
            url_path="param2/1/system/currentTime/1000000",
            params={"b": "2", "a": "1"},
        )
        self.assertEqual(sig, "33E54F4F7B989E3E0E912D3FBD2F1A03CA7CCE88")

        # Prepare deterministic synthetic JPEG bytes for mocked CDN image download
        buf = BytesIO()
        Image.new("RGB", (600, 600), color=(32, 140, 96)).save(buf, format="JPEG")
        jpeg_bytes = buf.getvalue()

        detail_payload = {
            "result": {
                "success": True,
                "code": "200",
                "result": {
                    "offerId": 888877776666,
                    "categoryName": "厨房收纳",
                    "subject": "厨房多功能伸缩收纳架",
                    "subjectTrans": "Kitchen Telescopic Organizer Rack",
                    "description": '<p>优质碳钢</p><img src="//img.example.com/detail_extra.jpg"/>',
                    "mainVideo": "//video.example.com/demo.mp4",
                    "productImage": {
                        "whiteImage": "https://img.example.com/white_hero.jpg",
                        "images": [
                            "https://img.example.com/main_1.jpg",
                            "https://img.example.com/main_2.jpg",
                        ],
                    },
                    "productAttribute": [
                        {"attributeNameTrans": "Material", "valueTrans": "Carbon Steel"}
                    ],
                    "productSkuInfos": [
                        {
                            "skuId": 9001,
                            "price": 32.0,
                            "discountPrice": 28.5,
                            "amountOnSale": 120,
                            "skuImageUrl": "https://img.example.com/sku_1.jpg",
                            "specifications": [{"specName": "颜色", "specValue": "黑色"}],
                        }
                    ],
                    "productShippingInfo": {
                        "unitWeight": 1.25,
                        "freight": 5.0,
                        "skuShippingDetails": [{"width": 35, "length": 20, "height": 12}],
                    },
                    "sellerDataInfo": {
                        "sellerName": "Yiwu Top Maker",
                        "tradeScore": 4.9,
                        "repeatPurchasePercent": 36.0,
                        "logisticsTimelinessRate": 97.0,
                        "years": 5,
                    },
                },
            }
        }
        keyword_payload = {
            "result": {
                "success": True,
                "result": {
                    "data": [{"offerId": 888877776666, "title": "Kitchen Rack", "price": 28.5}]
                },
            }
        }

        with tempfile.TemporaryDirectory() as tmpdir:
            settings = Settings(ddongle_home=Path(tmpdir), dry_run=True)
            repo = ProductRepository(settings=settings)
            repo.upsert_platform_connection(
                platform="1688",
                auth_mode="oauth2",
                status="CONNECTED",
                credentials={"app_key": "1000001", "app_secret": "sec_123456"},
                live_enabled=True,
            )
            repo.upsert_seller_token(
                seller_id="default",
                marketplace="1688",
                access_token="live_1688_tok_abc",
                refresh_token="ref_tok",
                expires_at="2099-01-01T00:00:00+00:00",
            )

            posted_forms: list[tuple[str, dict]] = []

            def _fake_post(url: str, data=None, **kwargs):
                posted_forms.append((url, dict(data or {})))
                resp = MagicMock(is_success=True, status_code=200, text="")
                if "product.search.keywordQuery" in url:
                    resp.json.return_value = keyword_payload
                elif "product.search.queryProductDetail" in url:
                    resp.json.return_value = detail_payload
                else:
                    raise AssertionError(f"Unexpected URL: {url}")
                return resp

            def _fake_img_get(url: str, **kwargs):
                resp = MagicMock(is_success=True, status_code=200, content=jpeg_bytes)
                return resp

            with patch("services.sourcing.ali1688_api.httpx.post", side_effect=_fake_post), patch(
                "services.localization.visual_prep.httpx.get", side_effect=_fake_img_get
            ):
                orchestrator = SourcingPipelineOrchestrator(settings=settings, repo=repo)
                # Keyword search uses live 1688 Cross-Border API & hydrates detail photos
                hits = orchestrator.sourcing.search_candidates("주방 수납", platforms=[ChinaPlatform.ALI_1688], limit=2)
                self.assertEqual(len(hits), 1)
                self.assertEqual(hits[0].source_item_id, "888877776666")
                self.assertIn("https://img.example.com/white_hero.jpg", hits[0].image_urls)
                self.assertIn("https://img.example.com/detail_extra.jpg", hits[0].image_urls)
                self.assertEqual(hits[0].video_url, "https://video.example.com/demo.mp4")

                # URL processing fetches real 1688 photos and renders 5 860px detail JPGs
                product = orchestrator.process_url("https://detail.1688.com/offer/888877776666.html")
                self.assertEqual(len(product.localization.detail_section_images), 5)
                studio1 = Path(tmpdir) / "assets" / product.product_id / "studio_visual_1.jpg"
                with Image.open(studio1) as im:
                    r, g, b = im.getpixel((430, 300))
                    self.assertGreater(g, 110)
                    self.assertLess(r, 70)

                # Verify _aop_signature & access_token were sent in POST data
                self.assertTrue(all("_aop_signature" in form for _, form in posted_forms))
                self.assertTrue(any(form.get("access_token") == "live_1688_tok_abc" for _, form in posted_forms))

            # Verify gateway error raises descriptive ValueError
            err_resp = MagicMock(is_success=True, status_code=200, text="")
            err_resp.json.return_value = {"error_code": "401", "error_message": "Invalid Signature"}
            with patch("services.sourcing.ali1688_api.httpx.post", return_value=err_resp):
                with self.assertRaises(ValueError):
                    Ali1688CrossBorderClient().query_product_detail(
                        offer_id="888877776666",
                        app_key="1000001",
                        app_secret="sec_123456",
                        access_token="bad_tok",
                    )

    def test_market_benchmark_verdicts_and_live_naver_shopping_parsing(self) -> None:
        sourcing = ChinaSourcingService()
        candidate = sourcing.fetch_by_url("https://detail.1688.com/offer/741239851201.html")
        calc = PricingCalculator()
        pricing_by_market = {
            MarketplaceType.NAVER.value: calc.calculate(
                candidate,
                marketplace=MarketplaceType.NAVER,
                business_model=BusinessModel.BUYING_AGENCY,
                target_margin_rate=0.30,
            ),
            MarketplaceType.COUPANG.value: calc.calculate(
                candidate,
                marketplace=MarketplaceType.COUPANG,
                business_model=BusinessModel.BUYING_AGENCY,
                target_margin_rate=0.30,
            ),
        }
        pass_compliance = ComplianceReport(status=ComplianceStatus.PASS)
        svc = MarketBenchmarkService()

        # 1. Mocked live Naver Shopping API response with HTML tags, accessory outlier, & Coupang row
        api_payload = {
            "items": [
                {"title": "<b>주방</b> <b>수납선반</b> 나사 단품", "mallName": "부품몰", "lprice": "1900", "link": "https://shop.example.com/part"},
                {"title": "<b>주방</b> 길이조절 <b>수납선반</b> 화이트", "mallName": "리빙하우스", "lprice": "32900", "link": "https://shop.example.com/nv1"},
                {"title": "주방 싱크대 수납선반 대형", "mallName": "쿠팡", "lprice": "34500", "link": "https://www.coupang.com/vp/products/1"},
                {"title": "싱크대 정리 선반 스틸", "mallName": "홈데코", "lprice": "38900", "link": "https://shop.example.com/nv2"},
                {"title": "주방 수납 정리대 2단", "mallName": "쿠팡", "lprice": "39900", "link": "https://www.coupang.com/vp/products/2"},
            ]
        }
        fake_resp = MagicMock()
        fake_resp.json.return_value = api_payload
        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = fake_resp

        with patch("services.pricing.benchmark.httpx.Client", return_value=fake_client):
            report = svc.evaluate(
                naver_title="주방 다용도 길이조절 수납선반 무타공 싱크대 정리선반 고급형",
                pricing_by_market=pricing_by_market,
                compliance=pass_compliance,
                naver_search_client_id="nv_id",
                naver_search_client_secret="nv_sec",
            )

        self.assertEqual(report.data_source, "naver_shopping_api")
        self.assertEqual(report.verdict, SellabilityVerdict.RECOMMENDED)
        self.assertEqual(report.verdict_label, "판매 추천")
        self.assertEqual(report.naver.lowest_price_krw, 32900)  # 1,900 KRW screw outlier filtered out
        self.assertEqual(report.coupang.lowest_price_krw, 34500)
        self.assertEqual(report.naver.sample_listings[0].title, "주방 길이조절 수납선반 화이트")

        # 2. Tight market competition -> CAUTION (positive margin < 15%, recommended <= lowest * 1.25)
        nav_be = pricing_by_market[MarketplaceType.NAVER.value].breakeven_price_krw
        cp_be = pricing_by_market[MarketplaceType.COUPANG.value].breakeven_price_krw
        caution_report = svc.evaluate(
            naver_title="주방 수납선반",
            pricing_by_market=pricing_by_market,
            compliance=pass_compliance,
            naver_lowest_override_krw=int(nav_be * 1.16),
            coupang_lowest_override_krw=int(cp_be * 1.16),
        )
        self.assertEqual(caution_report.verdict, SellabilityVerdict.CAUTION)
        self.assertEqual(caution_report.verdict_label, "가격 주의")

        # 3. Compliance BLOCK always yields NOT_RECOMMENDED even if prices look profitable
        block_report = svc.evaluate(
            naver_title="주방 수납선반",
            pricing_by_market=pricing_by_market,
            compliance=ComplianceReport(status=ComplianceStatus.BLOCK),
            naver_lowest_override_krw=60000,
            coupang_lowest_override_krw=62000,
        )
        self.assertEqual(block_report.verdict, SellabilityVerdict.NOT_RECOMMENDED)
        self.assertEqual(block_report.verdict_label, "판매 비추천")


if __name__ == "__main__":
    unittest.main()
