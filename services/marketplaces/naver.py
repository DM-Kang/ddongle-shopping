"""Naver SmartStore (Commerce API) OAuth 2.0 and product listing adapter."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import time
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import bcrypt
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
from shared.storage import ProductRepository


class NaverSmartStoreAdapter(BaseMarketplaceAdapter):
    """Handles Naver OAuth tokens (matching smartstore-oauth-sample) and product listing."""

    marketplace = MarketplaceType.NAVER
    COMMERCE_TOKEN_URL = "https://api.commerce.naver.com/external/v1/oauth2/token"
    COMMERCE_CATEGORIES_URL = "https://api.commerce.naver.com/external/v1/categories"
    COMMERCE_PRODUCTS_URL = "https://api.commerce.naver.com/external/v2/products"
    COMMERCE_DISPATCH_URL = (
        "https://api.commerce.naver.com/external/v1/pay-order/seller/product-orders/dispatch"
    )

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo

    @staticmethod
    def generate_client_secret_sign(
        client_id: str,
        client_secret: str,
        timestamp_ms: int | None = None,
    ) -> tuple[str, int]:
        """Generate Naver Commerce API bcrypt client_secret_sign and millisecond timestamp."""
        ts = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
        password = f"{client_id}_{ts}".encode("utf-8")
        try:
            hashed = bcrypt.hashpw(password, client_secret.encode("utf-8"))
        except ValueError as exc:
            raise ValueError(
                "네이버 커머스 API client_secret은 유효한 bcrypt salt 형식($2a$/$2b$...)이어야 합니다."
            ) from exc
        return base64.b64encode(hashed).decode("utf-8"), ts

    def _resolve_credentials(self) -> tuple[str, str]:
        if self.repo:
            conn = self.repo.get_platform_connection(self.marketplace.value, include_secrets=True)
            if conn:
                creds = conn.get("credentials", {})
                cid = creds.get("client_id") or self.settings.naver_client_id
                csec = creds.get("client_secret") or self.settings.naver_client_secret
                return cid, csec
        return self.settings.naver_client_id, self.settings.naver_client_secret

    def issue_commerce_token(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        live_request: bool = False,
    ) -> dict[str, Any]:
        """Issue Naver Commerce API token via client_credentials + bcrypt signature."""
        cid, csec = client_id or "", client_secret or ""
        if not cid or not csec:
            stored_id, stored_sec = self._resolve_credentials()
            cid = cid or stored_id
            csec = csec or stored_sec

        if not cid or not csec:
            raise ValueError("네이버 Client ID와 Client Secret이 설정되지 않았습니다.")

        sign_preview = ""
        if csec.startswith("$2"):
            sign_preview, ts = self.generate_client_secret_sign(cid, csec)
        elif live_request:
            sign_preview, ts = self.generate_client_secret_sign(cid, csec)
        else:
            ts = int(time.time() * 1000)
            sign_preview = "dry_run_bcrypt_signature"

        if live_request:
            resp = httpx.post(
                self.COMMERCE_TOKEN_URL,
                data={
                    "client_id": cid,
                    "timestamp": str(ts),
                    "client_secret_sign": sign_preview,
                    "grant_type": "client_credentials",
                    "type": "SELF",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                timeout=10.0,
            )
            if not resp.is_success:
                raise ValueError(f"네이버 토큰 발급 실패 ({resp.status_code}): {resp.text[:300]}")
            payload = resp.json()
            access_token = payload["access_token"]
            expires_in = int(payload.get("expires_in", 10800))
            dry_run = False
        else:
            access_token = f"dry_commerce_token_{uuid4().hex[:10]}"
            expires_in = 10800
            dry_run = True

        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
        if self.repo:
            self.repo.upsert_seller_token(
                seller_id="default",
                marketplace=self.marketplace.value,
                access_token=access_token,
                refresh_token="",
                expires_at=expires_at,
            )
            self.repo.upsert_platform_connection(
                platform=self.marketplace.value,
                auth_mode="client_credentials_bcrypt",
                status="CONNECTED",
                credentials={"client_id": cid, "client_secret": csec},
                metadata={"token_type": "SELF", "dry_run": dry_run, "live_verified": not dry_run},
                expires_at=expires_at,
            )

        return {
            "platform": self.marketplace.value,
            "status": "CONNECTED",
            "auth_mode": "client_credentials_bcrypt",
            "expires_at": expires_at,
            "dry_run": dry_run,
            "live_verified": not dry_run,
            "signature_generated": bool(sign_preview),
        }

    def test_connection(self, live_request: bool = False) -> dict[str, Any]:
        """Validate Naver Commerce API credentials and query categories/store info."""
        token_info = self.issue_commerce_token(live_request=live_request)
        if not token_info["dry_run"] and self.repo:
            token_rec = self.repo.get_seller_token("default", self.marketplace.value)
            if token_rec:
                resp = httpx.get(
                    self.COMMERCE_CATEGORIES_URL,
                    headers={"Authorization": f"Bearer {token_rec['access_token']}"},
                    timeout=10.0,
                )
                if not resp.is_success:
                    raise ValueError(
                        f"네이버 카테고리 조회 실패 ({resp.status_code}): {resp.text[:300]}"
                    )
                categories = resp.json()
                count = len(categories) if isinstance(categories, list) else 0
                token_info["category_count"] = count
                self.repo.upsert_platform_connection(
                    platform=self.marketplace.value,
                    auth_mode="client_credentials_bcrypt",
                    status="CONNECTED",
                    metadata={"category_count": count, "live_verified": True, "dry_run": False},
                )
        else:
            token_info["category_count"] = 4
            token_info["store_name"] = "뚱글쇼핑 스마트스토어 (Dry-Run)"
        return token_info

    def _is_platform_live_ready(self) -> bool:
        if self.settings.dry_run:
            return False
        if self.repo:
            conn = self.repo.get_platform_connection(self.marketplace.value, include_secrets=False)
            if conn and not conn.get("live_enabled", False):
                return False
        cid, csec = self._resolve_credentials()
        if cid and csec:
            return True
        token_rec = self.repo.get_seller_token("default", self.marketplace.value) if self.repo else None
        return bool(token_rec and not token_rec["access_token"].startswith("dry_"))

    def _ensure_live_access_token(self) -> str:
        if not self.repo:
            raise ValueError("토큰 저장소가 초기화되지 않았습니다.")
        token_rec = self.repo.get_seller_token("default", self.marketplace.value)
        needs_issue = (
            not token_rec
            or not token_rec.get("access_token")
            or token_rec["access_token"].startswith("dry_")
        )
        if not needs_issue and token_rec and token_rec.get("expires_at"):
            try:
                exp = datetime.fromisoformat(token_rec["expires_at"])
                if exp.tzinfo is None:
                    exp = exp.replace(tzinfo=timezone.utc)
                if exp <= datetime.now(timezone.utc) + timedelta(minutes=2):
                    needs_issue = True
            except ValueError:
                needs_issue = True
        if needs_issue:
            self.issue_commerce_token(live_request=True)
            token_rec = self.repo.get_seller_token("default", self.marketplace.value)
        if not token_rec:
            raise ValueError("네이버 판매자 토큰 발급에 실패했습니다.")
        return token_rec["access_token"]

    def build_oauth_start_url(self, seller_id: str | None = None) -> tuple[str, str]:
        """Build the Naver OAuth consent redirect URL with CSRF state."""
        sid = seller_id or uuid4().hex[:8]
        state = f"{sid}:{uuid4().hex}"
        params = {
            "response_type": "code",
            "client_id": self.settings.naver_client_id or "DEMO_CLIENT_ID",
            "redirect_uri": self.settings.naver_oauth_redirect_uri,
            "state": state,
        }
        return f"{self.settings.naver_auth_url}?{urlencode(params)}", state

    def exchange_code_for_token(self, code: str, state: str) -> dict[str, str]:
        """Exchange authorization code for OAuth tokens and persist by sellerId."""
        seller_id = state.split(":", maxsplit=1)[0]
        if self.settings.dry_run or not self.settings.naver_client_id:
            access_token = f"dry_naver_access_{uuid4().hex[:10]}"
            refresh_token = f"dry_naver_refresh_{uuid4().hex[:10]}"
            expires_in = 3600
        else:
            resp = httpx.post(
                self.settings.naver_token_url,
                data={
                    "grant_type": "authorization_code",
                    "client_id": self.settings.naver_client_id,
                    "client_secret": self.settings.naver_client_secret,
                    "code": code,
                    "state": state,
                    "redirect_uri": self.settings.naver_oauth_redirect_uri,
                },
                timeout=10.0,
            )
            resp.raise_for_status()
            payload = resp.json()
            access_token = payload["access_token"]
            refresh_token = payload.get("refresh_token", "")
            expires_in = int(payload.get("expires_in", 3600))

        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
        if self.repo:
            self.repo.upsert_seller_token(
                seller_id=seller_id,
                marketplace=self.marketplace.value,
                access_token=access_token,
                refresh_token=refresh_token,
                expires_at=expires_at,
            )
        return {
            "seller_id": seller_id,
            "access_token": access_token,
            "refresh_token": refresh_token,
            "expires_at": expires_at,
        }

    def build_payload(self, product: CanonicalProduct) -> dict[str, Any]:
        """Build Naver Commerce API v2 originProduct + smartstoreChannelProduct payload."""
        cat = product.matched_categories.get(
            self.marketplace.value,
            CategoryMatcher.match(
                self.marketplace,
                f"{product.localization.naver_title} {product.candidate.category_hint}",
            ),
        )
        pricing = product.pricing_by_market.get(self.marketplace.value)
        sale_price = pricing.recommended_price_krw if pricing else 19900
        notice = product.product_notice or ProductNoticeBuilder.build(product)

        options_payload = [
            {
                "optionName1": opt.korean_name,
                "stockQuantity": opt.stock,
                "price": max(0, (opt.price_krw or sale_price) - sale_price),
                "usable": opt.in_stock,
            }
            for opt in product.localization.normalized_options
        ]

        return {
            "originProduct": {
                "statusType": "SALE",
                "saleType": "NEW",
                "leafCategoryId": cat["category_id"],
                "name": product.localization.naver_title[:50],
                "detailContent": product.localization.detail_page_html,
                "images": {
                    "representativeImage": {"url": product.localization.thumbnail_path},
                },
                "salePrice": sale_price,
                "stockQuantity": sum(max(o.stock, 0) for o in product.localization.normalized_options) or 100,
                "deliveryInfo": {
                    "deliveryType": "DELIVERY",
                    "deliveryAttributeType": (
                        "GLOBAL" if product.business_model == BusinessModel.BUYING_AGENCY else "NORMAL"
                    ),
                    "deliveryFee": {"deliveryFeeType": "FREE"},
                },
                "detailAttribute": {
                    "naverShoppingSearchInfo": {
                        "manufacturerName": product.candidate.seller.seller_name,
                        "brandName": "자체브랜드",
                    },
                    "productInfoProvidedNotice": notice,
                    "optionInfo": {
                        "optionCombinationSortType": "CREATE",
                        "optionCombinationGroupNames": {"optionGroupName1": "옵션"},
                        "optionCombinations": options_payload,
                    }
                    if options_payload
                    else None,
                },
            },
            "smartstoreChannelProduct": {
                "naverShoppingRegistration": True,
                "channelProductDisplayStatusType": "ON",
            },
        }

    def publish(self, product: CanonicalProduct) -> MarketplacePublishResult:
        """Publish an approved product to Naver SmartStore (dry-run when no live keys)."""
        self.validate_publishable(product)
        payload = self.build_payload(product)
        cat_id = payload["originProduct"]["leafCategoryId"]

        if not self._is_platform_live_ready():
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=f"NV_{product.candidate.source_item_id[-8:]}",
                category_id=str(cat_id),
                status=ListingStatus.SYNCED,
                dry_run=True,
                payload=payload,
            )

        access_token = self._ensure_live_access_token()
        resp = httpx.post(
            self.COMMERCE_PRODUCTS_URL,
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15.0,
        )
        if resp.is_success:
            data = resp.json()
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=str(data.get("smartstoreChannelProductNo", "")),
                category_id=str(cat_id),
                status=ListingStatus.SYNCED,
                dry_run=False,
                payload=payload,
            )
        return MarketplacePublishResult(
            product_id=product.product_id,
            marketplace=self.marketplace,
            category_id=str(cat_id),
            status=ListingStatus.FAILED,
            dry_run=False,
            payload=payload,
            error_message=resp.text[:300],
        )

    def dispatch_order(
        self,
        product_order_id: str,
        courier_code: str,
        tracking_number: str,
        live_request: bool = False,
    ) -> dict[str, Any]:
        """Submit domestic courier tracking number to Naver SmartStore dispatch API."""
        naver_courier_map = {
            "CJ": "CJGLS",
            "HANJIN": "HANJIN",
            "LOTTE": "HYUNDAI",
            "EPOST": "EPOST",
        }
        delivery_company = naver_courier_map.get(courier_code.upper(), "CJGLS")
        payload = {
            "dispatchProductOrders": [
                {
                    "productOrderId": product_order_id,
                    "deliveryMethod": "DELIVERY",
                    "deliveryCompanyCode": delivery_company,
                    "trackingNumber": tracking_number,
                    "dispatchDate": datetime.now(timezone.utc).isoformat(),
                }
            ]
        }
        if not live_request or not self._is_platform_live_ready():
            return {
                "marketplace": self.marketplace.value,
                "notified": True,
                "dry_run": True,
                "payload": payload,
            }

        access_token = self._ensure_live_access_token()
        resp = httpx.post(
            self.COMMERCE_DISPATCH_URL,
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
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
