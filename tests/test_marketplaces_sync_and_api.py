"""Tests for marketplace adapters, sync/PCCC validation, and FastAPI review workflow."""

from io import BytesIO
from pathlib import Path
import base64
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from services.api.main import create_app
from services.marketplaces.coupang import CoupangWingAdapter
from services.marketplaces.naver import NaverSmartStoreAdapter
from services.sync.monitor import SyncService
from shared.config import Settings
from shared.storage import ProductRepository


class MarketplacesSyncAndApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.settings = Settings(ddongle_home=Path(self.tmpdir.name), dry_run=True)
        self.repo = ProductRepository(settings=self.settings)
        self.app = create_app(settings=self.settings, repo=self.repo)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_coupang_hmac_signature_format(self) -> None:
        header = CoupangWingAdapter.generate_hmac_authorization(
            method="POST",
            path="/v2/providers/seller_api/apis/api/v1/marketplace/seller-products",
            query="",
            access_key="test-access",
            secret_key="test-secret",
            signed_date="261124T080000Z",
        )
        self.assertTrue(header.startswith("CEA algorithm=HmacSHA256, access-key=test-access"))
        self.assertIn("signature=", header)

    def test_pccc_validation_and_end_to_end_review_publish_flow(self) -> None:
        health = self.client.get("/healthz")
        self.assertEqual(health.status_code, 200)
        self.assertTrue(health.json()["db_ok"])

        dash = self.client.get("/")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("ddongle-shopping", dash.text)

        # 1. Process clean 1688 URL -> PENDING_REVIEW
        proc = self.client.post(
            "/api/pipeline/process",
            json={
                "source_url": "https://detail.1688.com/offer/741239851201.html",
                "business_model": "buying_agency",
                "target_margin_rate": 0.30,
            },
        )
        self.assertEqual(proc.status_code, 200)
        product = proc.json()
        pid = product["product_id"]
        self.assertEqual(product["review_status"], "PENDING_REVIEW")

        # 2. Publishing before approval must fail (Human-in-the-Loop gate)
        blocked_pub = self.client.post(
            f"/api/products/{pid}/publish",
            json={"marketplaces": ["NAVER", "COUPANG"]},
        )
        self.assertEqual(blocked_pub.status_code, 400)

        # 3. Approve in review queue
        rev = self.client.post(
            f"/api/products/{pid}/review",
            json={"decision": "APPROVED", "reviewer_note": "정상 확인"},
        )
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(rev.json()["review_status"], "APPROVED")

        # 4. Publish to Naver & Coupang
        pub = self.client.post(
            f"/api/products/{pid}/publish",
            json={"marketplaces": ["NAVER", "COUPANG"]},
        )
        self.assertEqual(pub.status_code, 200)
        listings = pub.json()["listings"]
        self.assertEqual(len(listings), 2)
        self.assertTrue(all(item["status"] == "SYNCED" for item in listings))

        # 5. Sync check on price surge & PCCC check
        sync_res = self.client.post(
            "/api/sync/check",
            json={"product_id": pid, "observed_price_cny": 40.0, "observed_in_stock": True},
        )
        self.assertEqual(sync_res.status_code, 200)
        self.assertEqual(sync_res.json()["action_taken"], "REPRICE_REQUIRED")

        pccc_ok = self.client.post(
            "/api/sync/pccc/validate",
            json={"pccc": "P123456789012", "recipient_name": "홍길동"},
        )
        self.assertTrue(pccc_ok.json()["valid_format"])
        pccc_bad = SyncService(settings=self.settings).validate_pccc("INVALID", "홍길동")
        self.assertFalse(pccc_bad.valid_format)

        # 6. Naver OAuth callback persistence
        cb = self.client.get("/auth/naver/callback?code=demo_code&state=seller1:csrf123")
        self.assertEqual(cb.status_code, 200)
        self.assertEqual(cb.json()["seller_id"], "seller1")

    def test_auto_sourcing_discovers_and_deduplicates_candidates(self) -> None:
        dash = self.client.get("/")
        self.assertIn("panel-manual", dash.text)
        self.assertIn("panel-auto", dash.text)

        first = self.client.post(
            "/api/pipeline/auto-source",
            json={
                "keywords": [],
                "business_model": "buying_agency",
                "target_margin_rate": 0.20,
                "max_items": 10,
                "min_seller_score": 70.0,
                "min_price_krw": 50000,
            },
        )
        self.assertEqual(first.status_code, 200)
        body1 = first.json()
        self.assertGreaterEqual(len(body1["keyword_metrics"]), 1)
        self.assertGreaterEqual(body1["processed_count"], 5)
        self.assertGreaterEqual(body1["filtered_low_price"], 3)

        # Second run without allow_duplicates should skip already queued candidates.
        second = self.client.post(
            "/api/pipeline/auto-source",
            json={"max_items": 10, "min_seller_score": 70.0, "min_price_krw": 50000},
        )
        self.assertEqual(second.status_code, 200)
        body2 = second.json()
        self.assertEqual(body2["processed_count"], 0)
        self.assertGreaterEqual(body2["skipped_duplicates"], 5)

        # Running with allow_duplicates=True re-processes existing candidates with new margin.
        third = self.client.post(
            "/api/pipeline/auto-source",
            json={"max_items": 3, "min_seller_score": 70.0, "min_price_krw": 50000, "allow_duplicates": True},
        )
        self.assertEqual(third.status_code, 200)
        self.assertEqual(third.json()["processed_count"], 3)

    def test_order_to_china_purchase_customs_and_domestic_dispatch(self) -> None:
        # Prepare and publish a product first.
        proc = self.client.post(
            "/api/pipeline/process",
            json={
                "source_url": "https://detail.1688.com/offer/741239851201.html",
                "business_model": "buying_agency",
                "target_margin_rate": 0.30,
            },
        )
        pid = proc.json()["product_id"]
        self.client.post(f"/api/products/{pid}/review", json={"decision": "APPROVED"})
        self.client.post(
            f"/api/products/{pid}/publish",
            json={"marketplaces": ["NAVER", "COUPANG"]},
        )

        # 1. Invalid PCCC order must halt at HOLD_INVALID_PCCC, then recover on PATCH /pccc.
        bad_order_res = self.client.post(
            "/api/orders/collect",
            json={
                "marketplace": "NAVER",
                "buyer_name": "이영희",
                "pccc": "BAD_CODE",
                "quantity": 1,
                "auto_fulfill": True,
            },
        )
        self.assertEqual(bad_order_res.status_code, 200)
        bad_order = bad_order_res.json()["orders"][0]
        self.assertEqual(bad_order["fulfillment_status"], "HOLD_INVALID_PCCC")
        self.assertIsNone(bad_order["china_purchase"])

        fixed_res = self.client.patch(
            f"/api/orders/{bad_order['order_id']}/pccc",
            json={"pccc": "P987654321098", "retry_fulfill": True},
        )
        self.assertEqual(fixed_res.status_code, 200)
        fixed_order = fixed_res.json()
        self.assertEqual(fixed_order["fulfillment_status"], "DOMESTIC_DISPATCHED")
        self.assertIsNotNone(fixed_order["china_purchase"])
        self.assertIsNotNone(fixed_order["forwarder"])
        self.assertEqual(fixed_order["customs"]["clearance_status"], "CLEARED")
        self.assertTrue(fixed_order["domestic_dispatch"]["marketplace_notified"])
        self.assertTrue(fixed_order["tracking_number"])

        # 2. Negative-margin guard must halt China purchase if source price spikes.
        surge_order = self.client.post(
            "/api/orders/collect",
            json={
                "marketplace": "COUPANG",
                "buyer_name": "박철수",
                "pccc": "P123456789012",
                "quantity": 1,
                "auto_fulfill": False,
            },
        ).json()["orders"][0]
        halted = self.client.post(
            f"/api/orders/{surge_order['order_id']}/fulfill",
            json={"observed_price_cny": 500.0},
        ).json()
        self.assertEqual(halted["fulfillment_status"], "HOLD_NEGATIVE_MARGIN")
        self.assertIsNone(halted["china_purchase"])

    def test_forwarder_webhook_and_anti_fake_tracking_pickup_gate(self) -> None:
        proc = self.client.post(
            "/api/pipeline/process",
            json={"source_url": "https://detail.1688.com/offer/741239851201.html"},
        )
        pid = proc.json()["product_id"]
        self.client.post(f"/api/products/{pid}/review", json={"decision": "APPROVED"})
        self.client.post(f"/api/products/{pid}/publish", json={"marketplaces": ["NAVER"]})

        # Create order with AFTER_COURIER_PICKUP policy.
        order = self.client.post(
            "/api/orders/collect",
            json={
                "marketplace": "NAVER",
                "buyer_name": "김구매",
                "pccc": "P123456789012",
                "dispatch_policy": "AFTER_COURIER_PICKUP",
                "auto_fulfill": False,
            },
        ).json()["orders"][0]
        oid = order["order_id"]

        # Fulfill with simulate_pickup=False -> must hold at AWAITING_COURIER_PICKUP (no fake tracking sent).
        held = self.client.post(
            f"/api/orders/{oid}/fulfill",
            json={"simulate_pickup": False},
        ).json()
        self.assertEqual(held["fulfillment_status"], "AWAITING_COURIER_PICKUP")
        self.assertFalse(held["domestic_dispatch"]["marketplace_notified"])

        # Forwarder webhook updates domestic tracking number; still waits if not picked up yet.
        hook = self.client.post(
            "/api/webhooks/forwarder",
            json={
                "order_id": oid,
                "courier_code": "CJ",
                "tracking_number": "680011223344",
                "customs_status": "CLEARED",
                "simulate_pickup": False,
            },
        )
        self.assertEqual(hook.status_code, 200)
        self.assertEqual(hook.json()["tracking_number"], "680011223344")
        self.assertEqual(hook.json()["fulfillment_status"], "AWAITING_COURIER_PICKUP")

        # Once courier pickup scan is detected via /track, marketplace dispatch fires automatically.
        tracked = self.client.post(
            f"/api/orders/{oid}/track",
            json={"simulate_pickup": True},
        )
        self.assertEqual(tracked.status_code, 200)
        self.assertTrue(tracked.json()["tracking"]["picked_up"])
        self.assertEqual(tracked.json()["order"]["fulfillment_status"], "DOMESTIC_DISPATCHED")
        self.assertTrue(tracked.json()["order"]["domestic_dispatch"]["marketplace_notified"])

    def test_min_price_filter_and_marketplace_dispatch_payloads(self) -> None:
        filtered = self.client.post(
            "/api/pipeline/auto-source",
            json={"min_price_krw": 999999, "max_items": 3},
        ).json()
        self.assertEqual(filtered["processed_count"], 0)
        self.assertGreaterEqual(filtered["filtered_low_price"], 1)

        naver_res = NaverSmartStoreAdapter(settings=self.settings).dispatch_order(
            product_order_id="ORD_NV_1",
            courier_code="CJ",
            tracking_number="680011223344",
        )
        self.assertTrue(naver_res["notified"])
        self.assertEqual(
            naver_res["payload"]["dispatchProductOrders"][0]["deliveryCompanyCode"],
            "CJGLS",
        )

        coupang_res = CoupangWingAdapter(settings=self.settings).dispatch_order(
            order_id="ORD_CP_1",
            courier_code="HANJIN",
            tracking_number="410099887766",
        )
        self.assertTrue(coupang_res["notified"])
        self.assertEqual(
            coupang_res["payload"]["orderSheetInvoiceApplyDtos"][0]["deliveryCompanyCode"],
            "HANJIN",
        )

    def test_detail_page_regeneration_asset_endpoint_and_naver_multi_image_upload(self) -> None:
        proc = self.client.post(
            "/api/pipeline/process",
            json={"source_url": "https://detail.1688.com/offer/741239851201.html"},
        )
        self.assertEqual(proc.status_code, 200)
        product = proc.json()
        pid = product["product_id"]
        first_asset = Path(product["localization"]["detail_section_images"][0]).name

        asset_resp = self.client.get(f"/api/products/{pid}/assets/{first_asset}")
        self.assertEqual(asset_resp.status_code, 200)
        self.assertTrue(asset_resp.headers["content-type"].startswith("image/"))

        bad_asset = self.client.get(f"/api/products/{pid}/assets/..%2Fddongle.db")
        self.assertIn(bad_asset.status_code, (400, 404))

        regen = self.client.post(
            f"/api/products/{pid}/detail-page/regenerate",
            json={"theme": "clean_tech", "copy_overrides": {"headline": "맞춤형 주방 정리 선반"}},
        )
        self.assertEqual(regen.status_code, 200)
        regen_body = regen.json()
        self.assertEqual(regen_body["localization"]["detail_theme"], "clean_tech")
        self.assertEqual(regen_body["localization"]["detail_copy"]["headline"], "맞춤형 주방 정리 선반")

        # Approve and verify live Naver publish uploads thumbnail + all 5 section images.
        self.client.post(f"/api/products/{pid}/review", json={"decision": "APPROVED"})
        self.repo.upsert_platform_connection(
            platform="NAVER",
            auth_mode="client_credentials_bcrypt",
            status="CONNECTED",
            credentials={"client_id": "test_cid", "client_secret": "$2a$04$abcdefghijklmnopqrstuu"},
            live_enabled=True,
        )
        self.repo.upsert_seller_token(
            seller_id="default",
            marketplace="NAVER",
            access_token="live_token_mock",
            refresh_token="",
            expires_at="2099-01-01T00:00:00+00:00",
        )
        self.settings.dry_run = False
        adapter = NaverSmartStoreAdapter(settings=self.settings, repo=self.repo)
        canonical = self.repo.get_product(pid)
        self.assertIsNotNone(canonical)

        class _FakeResp:
            def __init__(self, payload: dict) -> None:
                self._payload = payload
                self.is_success = True
                self.status_code = 200
                self.text = ""

            def json(self) -> dict:
                return self._payload

        upload_calls: list[str] = []

        def _fake_post(url: str, **kwargs):
            if "product-images/upload" in url:
                idx = len(upload_calls) + 1
                cdn = f"https://shop-phinf.pstatic.net/20261124_test/img_{idx}.jpg"
                upload_calls.append(cdn)
                return _FakeResp({"images": [{"url": cdn}]})
            if "external/v2/products" in url:
                return _FakeResp({"originProductNo": 111, "smartstoreChannelProductNo": 222})
            raise AssertionError(f"Unexpected POST url: {url}")

        def _fake_get(url: str, **kwargs):
            if "addressbooks-for-page" in url:
                return _FakeResp(
                    {"addressBooks": [{"addressBookNo": 999, "addressType": "RELEASE", "phoneNumber1": "010-1234-5678"}]}
                )
            if "channel-products/222" in url:
                return _FakeResp({"originProductNo": 111, "smartstoreChannelProductNo": 222})
            raise AssertionError(f"Unexpected GET url: {url}")

        put_urls: list[str] = []

        def _fake_put(url: str, **kwargs):
            put_urls.append(url)
            return _FakeResp({"originProductNo": 111, "smartstoreChannelProductNo": 222})

        with patch("services.marketplaces.naver.httpx.post", side_effect=_fake_post), patch(
            "services.marketplaces.naver.httpx.get", side_effect=_fake_get
        ), patch("services.marketplaces.naver.httpx.put", side_effect=_fake_put):
            res = adapter.publish(canonical, hidden_test=True)
            self.assertFalse(res.dry_run)
            self.assertEqual(res.action, "CREATE")
            self.assertEqual(res.origin_product_id, "111")
            self.assertEqual(res.marketplace_product_id, "222")
            self.assertEqual(len(upload_calls), 6)
            self.repo.save_listing(res)

            # Second publish for the same product must PUT-update originProductNo=111 instead of creating duplicate.
            res_update = adapter.publish(canonical, hidden_test=True)
            self.assertEqual(res_update.action, "UPDATE")
            self.assertEqual(res_update.origin_product_id, "111")
            self.assertEqual(res_update.marketplace_product_id, "222")
            self.assertEqual(len(put_urls), 1)
            self.assertTrue(put_urls[0].endswith("/origin-products/111"))

        detail_html = res.payload["originProduct"]["detailContent"]
        for cdn in upload_calls[1:6]:
            self.assertIn(cdn, detail_html)
        update_html = res_update.payload["originProduct"]["detailContent"]
        for cdn in upload_calls[7:12]:
            self.assertIn(cdn, update_html)

        # Manual URL re-submission reuses existing product_id instead of duplicating, and DELETE removes it.
        re_proc = self.client.post(
            "/api/pipeline/process",
            json={"source_url": "https://detail.1688.com/offer/741239851201.html"},
        )
        self.assertEqual(re_proc.status_code, 200)
        self.assertEqual(re_proc.json()["product_id"], pid)
        self.assertEqual(len(self.client.get("/api/products").json()), 1)

        # Upload real custom product image (RGBA PNG) and verify thumbnail + 860px detail sections rebuild from it.
        buf = BytesIO()
        Image.new("RGBA", (400, 300), color=(24, 118, 210, 255)).save(buf, format="PNG")
        b64_png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
        img_apply = self.client.post(
            f"/api/products/{pid}/images",
            json={
                "uploaded_images": [{"filename": "real_product.png", "data_base64": b64_png}],
                "clean_ocr": False,
                "theme": "warm_living",
            },
        )
        self.assertEqual(img_apply.status_code, 200)
        applied_loc = img_apply.json()["localization"]
        self.assertEqual(len(applied_loc["detail_section_images"]), 5)
        studio1 = self.client.get(f"/api/products/{pid}/assets/studio_visual_1.jpg")
        self.assertEqual(studio1.status_code, 200)
        with Image.open(BytesIO(studio1.content)) as im:
            self.assertEqual(im.size[0], 860)
            r, g, b = im.getpixel((430, 300))
            self.assertLess(r, 60)
            self.assertGreater(b, 170)

        bad_img = self.client.post(f"/api/products/{pid}/images", json={})
        self.assertEqual(bad_img.status_code, 400)

        del_resp = self.client.delete(f"/api/products/{pid}")
        self.assertEqual(del_resp.status_code, 200)
        self.assertTrue(del_resp.json()["deleted"])
        self.assertEqual(self.client.get(f"/api/products/{pid}").status_code, 404)

    def test_studio_settings_default_format_and_live_format_previews(self) -> None:
        # 1. Verify format catalog and sample HTML previews for all 7 formats
        fmts = self.client.get("/api/detail-formats")
        self.assertEqual(fmts.status_code, 200)
        fmt_body = fmts.json()
        self.assertEqual(fmt_body["default_theme"], "auto")
        self.assertEqual(len(fmt_body["formats"]), 7)

        for item in fmt_body["formats"]:
            prev = self.client.get(f"/api/detail-formats/{item['key']}/preview")
            self.assertEqual(prev.status_code, 200)
            self.assertIn("860px", prev.text)

        self.assertEqual(self.client.get("/api/detail-formats/nonexistent/preview").status_code, 404)

        # 2. Save custom default format, brand, and fee settings
        save_res = self.client.post(
            "/api/settings/studio",
            json={
                "default_detail_theme": "clinical_lab",
                "brand_name": "테스트셀렉트",
                "brand_en": "TEST LAB",
                "use_llm_copy": False,
                "auto_clean_ocr": False,
                "default_target_margin_rate": 0.35,
                "default_business_model": "buying_agency",
                "default_dispatch_policy": "AFTER_COURIER_PICKUP",
                "max_auto_purchase_cny": 300.0,
                "default_as_phone": "010-7777-8888",
                "default_return_fee_krw": 6000,
                "default_exchange_fee_krw": 12000,
            },
        )
        self.assertEqual(save_res.status_code, 200)
        self.assertEqual(save_res.json()["default_detail_theme"], "clinical_lab")
        self.assertEqual(save_res.json()["brand_name"], "테스트셀렉트")

        # Sample preview reflects updated custom brand
        custom_prev = self.client.get("/api/detail-formats/clinical_lab/preview")
        self.assertEqual(custom_prev.status_code, 200)
        self.assertIn("테스트셀렉트", custom_prev.text)
        self.assertIn("TEST LAB", custom_prev.text)

        # 3. Newly processed product automatically inherits default format & brand settings
        proc = self.client.post(
            "/api/pipeline/process",
            json={"source_url": "https://detail.1688.com/offer/741239851201.html"},
        )
        self.assertEqual(proc.status_code, 200)
        prod = proc.json()
        self.assertEqual(prod["localization"]["detail_theme"], "clinical_lab")
        self.assertEqual(prod["localization"]["detail_copy"]["comparison"]["right_title"], "테스트셀렉트")

        self.client.post(f"/api/products/{prod['product_id']}/review", json={"decision": "APPROVED"})
        pub = self.client.post(
            f"/api/products/{prod['product_id']}/publish",
            json={"marketplaces": ["NAVER"], "hidden_test": True},
        )
        self.assertEqual(pub.status_code, 200)
        nv_payload = pub.json()["listings"][0]["payload"]["originProduct"]
        self.assertEqual(nv_payload["detailAttribute"]["naverShoppingSearchInfo"]["brandName"], "테스트셀렉트")
        self.assertEqual(nv_payload["deliveryInfo"]["claimDeliveryInfo"]["returnDeliveryFee"], 6000)

    def test_market_benchmark_verdict_and_manual_override_endpoints(self) -> None:
        proc = self.client.post(
            "/api/pipeline/process",
            json={
                "source_url": "https://detail.1688.com/offer/741239851201.html",
                "business_model": "buying_agency",
                "target_margin_rate": 0.30,
            },
        )
        self.assertEqual(proc.status_code, 200)
        prod = proc.json()
        pid = prod["product_id"]
        bench = prod.get("market_benchmark")
        self.assertIsNotNone(bench)
        self.assertEqual(bench["data_source"], "unverified")
        self.assertEqual(bench["verdict"], "UNVERIFIED")
        self.assertEqual(bench["verdict_label"], "최저가 확인 필요")
        self.assertIsNone(bench["naver"]["lowest_price_krw"])
        self.assertIsNone(bench["coupang"]["lowest_price_krw"])

        # Manual override far below breakeven (like 22,500 / 24,060 on high-cost tumbler) -> NOT_RECOMMENDED
        low_res = self.client.post(
            f"/api/products/{pid}/benchmark",
            json={"naver_lowest_krw": 5000, "coupang_lowest_krw": 5500},
        )
        self.assertEqual(low_res.status_code, 200)
        low_bench = low_res.json()["market_benchmark"]
        self.assertEqual(low_bench["data_source"], "manual_override")
        self.assertEqual(low_bench["verdict"], "NOT_RECOMMENDED")
        self.assertEqual(low_bench["verdict_label"], "판매 비추천")

        # Manual override well above recommended price -> RECOMMENDED
        high_res = self.client.post(
            f"/api/products/{pid}/benchmark",
            json={"naver_lowest_krw": 45000, "coupang_lowest_krw": 48000},
        )
        self.assertEqual(high_res.status_code, 200)
        high_bench = high_res.json()["market_benchmark"]
        self.assertEqual(high_bench["verdict"], "RECOMMENDED")
        self.assertEqual(high_bench["verdict_label"], "판매 추천")

        # Bulk refresh endpoint updates queued products cleanly
        bulk_res = self.client.post("/api/products/benchmark-all")
        self.assertEqual(bulk_res.status_code, 200)
        self.assertEqual(bulk_res.json()["updated"], 1)


if __name__ == "__main__":
    unittest.main()
