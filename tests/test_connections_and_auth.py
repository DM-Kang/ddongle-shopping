"""Tests for platform connections, Naver bcrypt, Coupang center sync, China OAuth, and Live switch."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import bcrypt
from fastapi.testclient import TestClient

from services.api.main import create_app
from services.marketplaces.naver import NaverSmartStoreAdapter
from shared.config import Settings
from shared.storage import ProductRepository


class ConnectionsAndAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.settings = Settings(ddongle_home=Path(self.tmpdir.name), dry_run=True)
        self.repo = ProductRepository(settings=self.settings)
        self.app = create_app(settings=self.settings, repo=self.repo)
        self.client = TestClient(self.app)

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_naver_bcrypt_signature_and_connection_test(self) -> None:
        salt = bcrypt.gensalt(rounds=4).decode("utf-8")
        sign, ts = NaverSmartStoreAdapter.generate_client_secret_sign("naver_cid_1", salt, 1700000000000)
        self.assertTrue(len(sign) > 10)
        self.assertEqual(ts, 1700000000000)

        save_res = self.client.post(
            "/api/connections/NAVER/credentials",
            json={
                "auth_mode": "client_credentials_bcrypt",
                "credentials": {"client_id": "naver_cid_1", "client_secret": salt},
            },
        )
        self.assertEqual(save_res.status_code, 200)

        test_res = self.client.post("/api/connections/NAVER/test", json={"live_request": False})
        self.assertEqual(test_res.status_code, 200)
        body = test_res.json()
        self.assertEqual(body["status"], "CONNECTED")
        self.assertTrue(body["signature_generated"])

        # Secrets must remain masked in GET /api/connections.
        conns = self.client.get("/api/connections").json()["connections"]
        naver_conn = next(c for c in conns if c["platform"] == "NAVER")
        self.assertEqual(naver_conn["status"], "CONNECTED")
        self.assertNotIn(salt, str(naver_conn))

    def test_coupang_center_sync_and_china_oauth_and_safety_switch(self) -> None:
        # 1. Global Live mode cannot be turned on before a verified marketplace enables Live.
        fail_live = self.client.post("/api/settings/mode", json={"dry_run": False})
        self.assertEqual(fail_live.status_code, 400)

        fail_toggle = self.client.post(
            "/api/connections/COUPANG/toggle-live",
            json={"live_enabled": True},
        )
        self.assertEqual(fail_toggle.status_code, 400)

        # 2. Save Coupang keys and sync outbound/return centers.
        self.client.post(
            "/api/connections/COUPANG/credentials",
            json={
                "auth_mode": "hmac_sha256",
                "credentials": {
                    "vendor_id": "A00999999",
                    "access_key": "cp_access_1234",
                    "secret_key": "cp_secret_5678",
                },
            },
        )
        cp_test = self.client.post("/api/connections/COUPANG/test", json={"live_request": False})
        self.assertEqual(cp_test.status_code, 200)
        self.assertEqual(cp_test.json()["status"], "CONNECTED")
        self.assertGreaterEqual(len(cp_test.json()["outbound_centers"]), 1)
        self.assertGreaterEqual(len(cp_test.json()["return_centers"]), 1)

        # 3. Enable Live for Coupang, then switch global mode to Live.
        toggled = self.client.post(
            "/api/connections/COUPANG/toggle-live",
            json={"live_enabled": True},
        )
        self.assertEqual(toggled.status_code, 200)
        self.assertTrue(toggled.json()["live_enabled"])

        live_on = self.client.post("/api/settings/mode", json={"dry_run": False})
        self.assertEqual(live_on.status_code, 200)
        self.assertFalse(live_on.json()["global_dry_run"])

        # Switch back to dry-run for safety.
        self.client.post("/api/settings/mode", json={"dry_run": True})

        # 4. China OAuth 2.0 callback (1688) & encrypted relay/session cookie (TAOBAO).
        cb = self.client.get("/auth/china/1688/callback?code=ali_code_1&state=1688:xyz")
        self.assertEqual(cb.status_code, 200)
        self.assertEqual(cb.json()["status"], "connected")

        tb_save = self.client.post(
            "/api/connections/TAOBAO/credentials",
            json={
                "auth_mode": "relay_or_cookie",
                "credentials": {"session_cookie": "cookie2=secret_val_999; _tb_token_=abc"},
            },
        )
        self.assertEqual(tb_save.status_code, 200)
        self.assertEqual(tb_save.json()["status"], "CONNECTED")

        dash = self.client.get("/")
        self.assertIn("view-connections", dash.text)
        self.assertIn("스토어/플랫폼 연동 관리", dash.text)

    def test_ui_saved_credentials_drive_live_verification_and_publish(self) -> None:
        salt = bcrypt.gensalt(rounds=4).decode("utf-8")
        # Save Naver creds via UI endpoint (Settings.naver_client_id remains empty).
        self.client.post(
            "/api/connections/NAVER/credentials",
            json={
                "auth_mode": "client_credentials_bcrypt",
                "credentials": {"client_id": "ui_naver_id", "client_secret": salt},
            },
        )

        mock_token_resp = MagicMock(is_success=True)
        mock_token_resp.json.return_value = {"access_token": "live_nv_tok_123", "expires_in": 10800}
        mock_cats_resp = MagicMock(is_success=True)
        mock_cats_resp.json.return_value = [{"id": "1"}, {"id": "2"}, {"id": "3"}]

        # Even while global dry_run=True, live_request=True verifies against real Naver endpoints.
        with patch("services.marketplaces.naver.httpx.post", return_value=mock_token_resp) as post_mock, \
             patch("services.marketplaces.naver.httpx.get", return_value=mock_cats_resp):
            live_test = self.client.post("/api/connections/NAVER/test", json={"live_request": True})
            self.assertEqual(live_test.status_code, 200)
            self.assertTrue(live_test.json()["live_verified"])
            self.assertEqual(live_test.json()["category_count"], 3)
            self.assertTrue(post_mock.called)

        # Enable Naver Live + global Live, then publish using UI-saved credentials without .env keys.
        self.client.post("/api/connections/NAVER/toggle-live", json={"live_enabled": True})
        self.client.post("/api/settings/mode", json={"dry_run": False})

        proc = self.client.post(
            "/api/pipeline/process",
            json={"source_url": "https://detail.1688.com/offer/741239851201.html"},
        )
        pid = proc.json()["product_id"]
        self.client.post(f"/api/products/{pid}/review", json={"decision": "APPROVED"})

        mock_addr_resp = MagicMock(is_success=True)
        mock_addr_resp.json.return_value = {
            "addressBooks": [
                {"addressBookNo": 1001, "addressType": "RELEASE", "phoneNumber1": "010-1111-2222"},
                {"addressBookNo": 1002, "addressType": "REFUND_OR_EXCHANGE"},
            ]
        }
        mock_upload_resp = MagicMock(is_success=True)
        mock_upload_resp.json.return_value = {
            "images": [{"url": "https://shop-phinf.pstatic.net/demo/test.jpg"}]
        }
        mock_pub_resp = MagicMock(is_success=True)
        mock_pub_resp.json.return_value = {"smartstoreChannelProductNo": 99887766}

        def post_router(url: str, **kwargs):
            if "product-images/upload" in url:
                return mock_upload_resp
            return mock_pub_resp

        with patch("services.marketplaces.naver.httpx.get", return_value=mock_addr_resp), \
             patch("services.marketplaces.naver.httpx.post", side_effect=post_router):
            pub = self.client.post(
                f"/api/products/{pid}/publish",
                json={"marketplaces": ["NAVER"], "hidden_test": True},
            )
        self.assertEqual(pub.status_code, 200)
        listing = pub.json()["listings"][0]
        self.assertFalse(listing["dry_run"])
        self.assertEqual(listing["marketplace_product_id"], "99887766")
        self.assertEqual(
            listing["payload"]["smartstoreChannelProduct"]["channelProductDisplayStatusType"],
            "SUSPENSION",
        )
        self.assertFalse(
            listing["payload"]["smartstoreChannelProduct"]["naverShoppingRegistration"]
        )
        self.assertEqual(
            listing["payload"]["originProduct"]["detailAttribute"]["originAreaInfo"]["originAreaCode"],
            "0200037",
        )
        self.assertEqual(
            listing["payload"]["originProduct"]["deliveryInfo"]["claimDeliveryInfo"]["shippingAddressId"],
            1001,
        )

    def test_1688_live_signature_verification_and_crossborder_readiness(self) -> None:
        self.client.post(
            "/api/connections/1688/credentials",
            json={
                "auth_mode": "oauth2",
                "credentials": {"app_key": "1000001", "app_secret": "ali_sec_test"},
            },
        )
        self.repo.upsert_seller_token(
            seller_id="default",
            marketplace="1688",
            access_token="live_1688_tok_999",
            refresh_token="ref_999",
            expires_at="2099-01-01T00:00:00+00:00",
        )

        def _fake_1688_post(url: str, data=None, **kwargs):
            resp = MagicMock(is_success=True, status_code=200, text="")
            if "system/currentTime" in url:
                resp.json.return_value = {"result": 1764000000000}
            else:
                resp.json.return_value = {"result": {"success": True, "result": {"data": []}}}
            return resp

        with patch("services.sourcing.ali1688_api.httpx.post", side_effect=_fake_1688_post):
            res = self.client.post("/api/connections/1688/test", json={"live_request": True})
        self.assertEqual(res.status_code, 200)
        meta = res.json()["connection"]["metadata"]
        self.assertTrue(meta["live_verified"])
        self.assertTrue(meta["crossborder_ready"])
        self.assertEqual(meta["server_time"], 1764000000000)


if __name__ == "__main__":
    unittest.main()
