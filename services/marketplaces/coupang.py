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

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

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
        vendor_id = self.settings.coupang_vendor_id or "A00000000"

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

        return {
            "displayCategoryCode": int(cat["category_id"]),
            "sellerProductName": product.localization.coupang_title,
            "vendorId": vendor_id,
            "brand": "뚱글셀렉트",  # Standalone brand framing to reduce item-winner hijacking.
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

    def publish(self, product: CanonicalProduct) -> MarketplacePublishResult:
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

        if self.settings.dry_run or not (
            self.settings.coupang_access_key and self.settings.coupang_secret_key
        ):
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
            access_key=self.settings.coupang_access_key,
            secret_key=self.settings.coupang_secret_key,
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
