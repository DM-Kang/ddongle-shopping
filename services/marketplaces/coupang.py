"""Coupang Wing Open API HMAC-SHA256 signer and product listing adapter."""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timezone
from typing import Any

import httpx

from services.marketplaces.base import BaseMarketplaceAdapter, CategoryMatcher, ProductNoticeBuilder
from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    CanonicalProduct,
    ListingStatus,
    MarketplacePublishResult,
    MarketplaceType,
)


class CoupangWingAdapter(BaseMarketplaceAdapter):
    """Coupang Wing Open API adapter with HMAC authentication and option validation."""

    marketplace = MarketplaceType.COUPANG
    WING_BASE_URL = "https://api-gateway.coupang.com"
    CREATE_PRODUCT_PATH = "/v2/providers/seller_api/apis/api/v1/marketplace/seller-products"
    OUTBOUND_CENTERS_PATH = "/v2/providers/openapi/apis/api/v4/vendors/{vendor_id}/outboundShippingCenters"
    RETURN_CENTERS_PATH = "/v2/providers/openapi/apis/api/v4/vendors/{vendor_id}/returnShippingCenters"
    DISPATCH_INVOICES_PATH = "/v2/providers/openapi/apis/api/v4/vendors/{vendor_id}/orders/invoices"

    def __init__(self, settings: Settings | None = None, repo: Any | None = None) -> None:
        self.settings = settings or get_settings()
        self.repo = repo

    def _resolve_credentials(self) -> tuple[str, str, str]:
        if self.repo:
            conn = self.repo.get_platform_connection(self.marketplace.value, include_secrets=True)
            if conn:
                creds = conn.get("credentials", {})
                vid = creds.get("vendor_id") or self.settings.coupang_vendor_id
                ak = creds.get("access_key") or self.settings.coupang_access_key
                sk = creds.get("secret_key") or self.settings.coupang_secret_key
                return vid, ak, sk
        return (
            self.settings.coupang_vendor_id,
            self.settings.coupang_access_key,
            self.settings.coupang_secret_key,
        )

    def test_connection_and_sync_centers(
        self,
        vendor_id: str | None = None,
        access_key: str | None = None,
        secret_key: str | None = None,
        live_request: bool = False,
    ) -> dict[str, Any]:
        """Verify Coupang Wing HMAC auth and sync outbound/return shipping center IDs."""
        r_vid, r_ak, r_sk = self._resolve_credentials()
        vid = vendor_id or r_vid
        ak = access_key or r_ak
        sk = secret_key or r_sk
        if not (vid and ak and sk):
            raise ValueError("쿠팡 Vendor ID, Access Key, Secret Key가 모두 필요합니다.")

        out_path = self.OUTBOUND_CENTERS_PATH.format(vendor_id=vid)
        ret_path = self.RETURN_CENTERS_PATH.format(vendor_id=vid)
        out_auth = self.generate_hmac_authorization("GET", out_path, "", ak, sk)
        ret_auth = self.generate_hmac_authorization("GET", ret_path, "", ak, sk)

        if live_request:
            out_resp = httpx.get(
                f"{self.WING_BASE_URL}{out_path}",
                headers={"Authorization": out_auth},
                timeout=10.0,
            )
            if not out_resp.is_success:
                raise ValueError(
                    f"쿠팡 출고지 조회 실패 ({out_resp.status_code}): {out_resp.text[:300]}"
                )
            ret_resp = httpx.get(
                f"{self.WING_BASE_URL}{ret_path}",
                headers={"Authorization": ret_auth},
                timeout=10.0,
            )
            if not ret_resp.is_success:
                raise ValueError(
                    f"쿠팡 반품지 조회 실패 ({ret_resp.status_code}): {ret_resp.text[:300]}"
                )
            outbound_centers = out_resp.json().get("data", {}).get("content", [])
            return_centers = ret_resp.json().get("data", {}).get("content", [])
            dry_run = False
        else:
            outbound_centers = [
                {"outboundShippingPlaceCode": 10001234, "shippingPlaceName": "기본 해외/국내 출고지 (Dry-Run)"}
            ]
            return_centers = [
                {"returnCenterCode": 20005678, "shippingPlaceName": "기본 반품지 (Dry-Run)"}
            ]
            dry_run = True

        metadata = {
            "vendor_id": vid,
            "outbound_centers": outbound_centers,
            "return_centers": return_centers,
            "dry_run": dry_run,
            "live_verified": not dry_run,
        }
        if self.repo:
            self.repo.upsert_platform_connection(
                platform=self.marketplace.value,
                auth_mode="hmac_sha256",
                status="CONNECTED",
                credentials={"vendor_id": vid, "access_key": ak, "secret_key": sk},
                metadata=metadata,
            )

        return {
            "platform": self.marketplace.value,
            "status": "CONNECTED",
            "auth_mode": "hmac_sha256",
            "dry_run": dry_run,
            "live_verified": not dry_run,
            "outbound_centers": outbound_centers,
            "return_centers": return_centers,
        }

    def _is_platform_live_ready(self) -> tuple[bool, str, str, str]:
        vid, ak, sk = self._resolve_credentials()
        if self.settings.dry_run or not (vid and ak and sk):
            return False, vid, ak, sk
        if self.repo:
            conn = self.repo.get_platform_connection(self.marketplace.value, include_secrets=False)
            if conn and not conn.get("live_enabled", False):
                return False, vid, ak, sk
        return True, vid, ak, sk

    @staticmethod
    def generate_hmac_authorization(
        method: str,
        path: str,
        query: str,
        access_key: str,
        secret_key: str,
        signed_date: str | None = None,
    ) -> str:
        """Generate Coupang Wing CEA HmacSHA256 Authorization header."""
        dt = signed_date or datetime.now(timezone.utc).strftime("%y%m%dT%H%M%SZ")
        message = f"{dt}{method.upper()}{path}{query}"
        signature = hmac.new(
            secret_key.encode("utf-8"),
            message.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return (
            f"CEA algorithm=HmacSHA256, access-key={access_key}, "
            f"signed-date={dt}, signature={signature}"
        )

    def build_payload(self, product: CanonicalProduct) -> dict[str, Any]:
        """Build Coupang Wing seller-products payload with item-winner differentiation."""
        cat = product.matched_categories.get(
            self.marketplace.value,
            CategoryMatcher.match(
                self.marketplace,
                f"{product.localization.coupang_title} {product.candidate.category_hint}",
            ),
        )
        pricing = product.pricing_by_market.get(self.marketplace.value)
        base_price = pricing.recommended_price_krw if pricing else 21900
        notice = product.product_notice or ProductNoticeBuilder.build(product)
        resolved_vid, _, _ = self._resolve_credentials()
        vendor_id = resolved_vid or "A00000000"

        items = []
        for opt in product.localization.normalized_options or []:
            if not opt.in_stock:
                continue
            item_price = opt.price_krw or base_price
            items.append(
                {
                    "itemName": opt.korean_name,
                    "originalPrice": int(round(item_price * 1.15, -2)),
                    "salePrice": item_price,
                    "maximumBuyCount": min(max(opt.stock, 1), 999),
                    "outboundShippingTimeDay": (
                        7 if product.business_model == BusinessModel.BUYING_AGENCY else 2
                    ),
                    "externalVendorSku": f"{product.product_id}-{opt.sku_id}",
                    "notices": [
                        {"noticeCategoryName": "기타 재화", "noticeCategoryDetailName": k, "content": v}
                        for k, v in notice.items()
                    ],
                }
            )

        if not items:
            items.append(
                {
                    "itemName": "단품",
                    "originalPrice": int(round(base_price * 1.15, -2)),
                    "salePrice": base_price,
                    "maximumBuyCount": 100,
                    "outboundShippingTimeDay": 7,
                    "externalVendorSku": product.product_id,
                }
            )

        studio_cfg = self.repo.get_studio_settings() if self.repo else None
        brand_name = (studio_cfg.brand_name if studio_cfg and studio_cfg.brand_name else "뚱글셀렉트")[:50]
        return {
            "displayCategoryCode": int(cat["category_id"]),
            "sellerProductName": product.localization.coupang_title,
            "vendorId": vendor_id,
            "brand": brand_name,  # Standalone brand framing to reduce item-winner hijacking.
            "deliveryMethod": (
                "AGENT_BUY" if product.business_model == BusinessModel.BUYING_AGENCY else "SEQUENTIAL"
            ),
            "deliveryChargeType": "FREE",
            "items": items,
            "contents": [
                {
                    "contentsType": "HTML",
                    "contentDetails": [{"content": product.localization.detail_page_html, "detailType": "TEXT"}],
                }
            ],
        }

    def publish(self, product: CanonicalProduct, hidden_test: bool = False) -> MarketplacePublishResult:
        """Publish an approved product to Coupang Wing (dry-run when no live keys)."""
        self.validate_publishable(product)
        pricing = product.pricing_by_market.get(self.marketplace.value)
        if pricing and pricing.option_guardrail_warnings:
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                status=ListingStatus.FAILED,
                dry_run=True,
                error_message=" ; ".join(pricing.option_guardrail_warnings),
            )

        payload = self.build_payload(product)
        cat_id = str(payload["displayCategoryCode"])

        live_ready, _, ak, sk = self._is_platform_live_ready()
        if not live_ready:
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=f"CP_{product.candidate.source_item_id[-8:]}",
                category_id=cat_id,
                status=ListingStatus.SYNCED,
                dry_run=True,
                payload=payload,
            )

        auth = self.generate_hmac_authorization(
            method="POST",
            path=self.CREATE_PRODUCT_PATH,
            query="",
            access_key=ak,
            secret_key=sk,
        )
        resp = httpx.post(
            f"{self.WING_BASE_URL}{self.CREATE_PRODUCT_PATH}",
            json=payload,
            headers={"Authorization": auth, "Content-Type": "application/json"},
            timeout=15.0,
        )
        if resp.is_success:
            data = resp.json()
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=str(data.get("data", "")),
                category_id=cat_id,
                status=ListingStatus.SYNCED,
                dry_run=False,
                payload=payload,
            )
        return MarketplacePublishResult(
            product_id=product.product_id,
            marketplace=self.marketplace,
            category_id=cat_id,
            status=ListingStatus.FAILED,
            dry_run=False,
            payload=payload,
            error_message=resp.text[:300],
        )

    def dispatch_order(
        self,
        order_id: str,
        courier_code: str,
        tracking_number: str,
        shipment_box_id: int | None = None,
        live_request: bool = False,
    ) -> dict[str, Any]:
        """Submit domestic courier invoice number to Coupang Wing orders/invoices API."""
        vid, ak, sk = self._resolve_credentials()
        vendor_id = vid or "A00000000"
        coupang_courier_map = {
            "CJ": "CJGLS",
            "HANJIN": "HANJIN",
            "LOTTE": "LOTTE",
            "EPOST": "EPOST",
        }
        delivery_company = coupang_courier_map.get(courier_code.upper(), "CJGLS")
        path = self.DISPATCH_INVOICES_PATH.format(vendor_id=vendor_id)
        payload = {
            "vendorId": vendor_id,
            "orderSheetInvoiceApplyDtos": [
                {
                    "shipmentBoxId": shipment_box_id or abs(hash(order_id)) % 10**9,
                    "orderId": order_id,
                    "vendorItemId": 0,
                    "deliveryCompanyCode": delivery_company,
                    "invoiceNumber": tracking_number,
                    "splitShipping": False,
                    "preSplitShipped": False,
                }
            ],
        }
        live_ready, resolved_vid, resolved_ak, resolved_sk = self._is_platform_live_ready()
        if not live_request or not live_ready:
            return {
                "marketplace": self.marketplace.value,
                "notified": True,
                "dry_run": True,
                "payload": payload,
            }

        auth = self.generate_hmac_authorization("POST", path, "", resolved_ak, resolved_sk)
        resp = httpx.post(
            f"{self.WING_BASE_URL}{path}",
            json=payload,
            headers={"Authorization": auth, "Content-Type": "application/json"},
            timeout=15.0,
        )
        resp.raise_for_status()
        return {
            "marketplace": self.marketplace.value,
            "notified": True,
            "dry_run": False,
            "payload": payload,
            "response": resp.json(),
        }
