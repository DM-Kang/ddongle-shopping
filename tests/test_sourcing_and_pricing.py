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
                self.assertFalse(product.candidate.is_sample)
                self.assertIn("s.1688.com/selloffer/offer_search.htm", product.candidate.source_search_url)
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

    def test_market_benchmark_verdicts_and_manual_verification(self) -> None:
        sourcing = ChinaSourcingService()
        candidate = sourcing.fetch_by_url("https://detail.1688.com/offer/741239851201.html")
        self.assertTrue(candidate.is_sample)
        self.assertIn("s.1688.com/selloffer/offer_search.htm", candidate.source_search_url)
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

        # 0. Without verified market prices, never fabricate fake lowest prices
        unverified = svc.evaluate(
            naver_title="세라믹 내부코팅 보온텀블러 선물세트",
            pricing_by_market=pricing_by_market,
            compliance=pass_compliance,
        )
        self.assertEqual(unverified.data_source, "unverified")
        self.assertEqual(unverified.verdict, SellabilityVerdict.UNVERIFIED)
        self.assertEqual(unverified.verdict_label, "최저가 확인 필요")
        self.assertIsNone(unverified.naver.lowest_price_krw)
        self.assertIsNone(unverified.coupang.lowest_price_krw)
        self.assertFalse(unverified.naver.found)
        self.assertFalse(unverified.coupang.found)
        self.assertIn("search.shopping.naver.com", unverified.naver.search_url)
        self.assertIn("coupang.com/np/search", unverified.coupang.search_url)

        # 1. Verified Naver-only input leaves Coupang unverified (never fabricates Coupang price)
        nv_only_report = svc.evaluate(
            naver_title="주방 다용도 길이조절 수납선반 무타공 싱크대 정리선반 고급형",
            pricing_by_market=pricing_by_market,
            compliance=pass_compliance,
            naver_lowest_override_krw=32900,
        )
        self.assertEqual(nv_only_report.data_source, "manual_override")
        self.assertEqual(nv_only_report.verdict, SellabilityVerdict.RECOMMENDED)
        self.assertEqual(nv_only_report.verdict_label, "판매 추천")
        self.assertTrue(nv_only_report.naver.found)
        self.assertEqual(nv_only_report.naver.lowest_price_krw, 32900)
        self.assertFalse(nv_only_report.coupang.found)
        self.assertIsNone(nv_only_report.coupang.lowest_price_krw)
        self.assertEqual(nv_only_report.coupang.verdict, SellabilityVerdict.UNVERIFIED)

        # 1.5 Mocked Coupang Partners official Product Search API (HMAC-SHA256 + outlier filter)
        cp_payload = {
            "rCode": "0",
            "rMessage": "",
            "data": {
                "productData": [
                    {
                        "productId": 111,
                        "productName": "주방 선반 예비 브라켓 단품",
                        "productPrice": 2500,
                        "productUrl": "https://link.coupang.com/a/part",
                        "isRocket": False,
                    },
                    {
                        "productId": 222,
                        "productName": "주방 길이조절 싱크대 정리선반 화이트",
                        "productPrice": 35900,
                        "productUrl": "https://link.coupang.com/a/222",
                        "isRocket": True,
                    },
                    {
                        "productId": 333,
                        "productName": "주방 무타공 스틸 선반 2단",
                        "productPrice": 41900,
                        "productUrl": "https://link.coupang.com/a/333",
                        "isRocket": False,
                    },
                    {
                        "productId": 444,
                        "productName": "주방 프리미엄 수납선반 세트",
                        "productPrice": 45000,
                        "productUrl": "https://link.coupang.com/a/444",
                        "isRocket": True,
                    },
                ]
            },
        }
        cp_resp = MagicMock()
        cp_resp.json.return_value = cp_payload
        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.__exit__.return_value = False
        fake_client.get.return_value = cp_resp

        with patch("services.pricing.benchmark.httpx.Client", return_value=fake_client):
            cp_report = svc.evaluate(
                naver_title="주방 다용도 길이조절 수납선반 무타공 싱크대 정리선반 고급형",
                pricing_by_market=pricing_by_market,
                compliance=pass_compliance,
                coupang_partners_access_key="cp_partner_ak",
                coupang_partners_secret_key="cp_partner_sk",
            )

        called_url = fake_client.get.call_args.args[0]
        called_headers = fake_client.get.call_args.kwargs["headers"]
        self.assertIn("/v2/providers/affiliate_open_api/apis/openapi/v1/products/search", called_url)
        self.assertTrue(called_headers["Authorization"].startswith("CEA algorithm=HmacSHA256, access-key=cp_partner_ak"))
        self.assertEqual(cp_report.data_source, "coupang_partners_api")
        self.assertEqual(cp_report.verdict, SellabilityVerdict.RECOMMENDED)
        self.assertTrue(cp_report.coupang.found)
        self.assertEqual(cp_report.coupang.lowest_price_krw, 35900)  # 2,500 KRW bracket outlier filtered
        self.assertEqual(cp_report.coupang.sample_listings[0].mall_name, "쿠팡 로켓배송")
        self.assertFalse(cp_report.naver.found)
        self.assertIsNone(cp_report.naver.lowest_price_krw)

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
