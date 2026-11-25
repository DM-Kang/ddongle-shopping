"""Naver SmartStore (Commerce API) OAuth 2.0 and product listing adapter."""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from pathlib import Path
import time
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import bcrypt
import httpx

from services.localization.image_pipeline import ImageLocalizationPipeline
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
    COMMERCE_IMAGES_UPLOAD_URL = "https://api.commerce.naver.com/external/v1/product-images/upload"
    COMMERCE_ADDRESSBOOKS_URL = "https://api.commerce.naver.com/external/v1/seller/addressbooks-for-page"
    COMMERCE_PRODUCTS_URL = "https://api.commerce.naver.com/external/v2/products"
    COMMERCE_ORIGIN_PRODUCT_URL = "https://api.commerce.naver.com/external/v2/products/origin-products"
    COMMERCE_CHANNEL_PRODUCT_URL = "https://api.commerce.naver.com/external/v2/products/channel-products"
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

    def upload_image(self, image_path: str | Path, access_token: str) -> str:
        """Upload a local image/GIF file to Naver Commerce CDN and return its HTTPS URL."""
        path = Path(image_path)
        if not path.exists():
            raise ValueError(f"업로드할 이미지 파일이 없습니다: {image_path}")
        ext = path.suffix.lower()
        mime_map = {
            ".png": "image/png",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }
        mime = mime_map.get(ext, "image/jpeg")
        resp = httpx.post(
            self.COMMERCE_IMAGES_UPLOAD_URL,
            files={"imageFiles": (path.name, path.read_bytes(), mime)},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=25.0,
        )
        if not resp.is_success:
            raise ValueError(f"네이버 이미지 업로드 실패 ({resp.status_code}): {resp.text[:300]}")
        images = resp.json().get("images") or []
        if not images or not images[0].get("url"):
            raise ValueError(f"네이버 이미지 업로드 응답에 URL이 없습니다: {resp.text[:300]}")
        return str(images[0]["url"])

    def upload_detail_section_images(
        self,
        product: CanonicalProduct,
        access_token: str,
    ) -> str | None:
        """Upload generated 860px detail-page JPG/GIF slices to Naver CDN and assemble detailContent."""
        section_paths = product.localization.detail_section_images or []
        if not section_paths:
            return None

        cdn_urls: list[str] = []
        for raw_path in section_paths:
            if raw_path.startswith("http://") or raw_path.startswith("https://"):
                cdn_urls.append(raw_path)
            else:
                local = Path(raw_path)
                if local.exists():
                    cdn_urls.append(self.upload_image(local, access_token))

        if not cdn_urls:
            return None

        return ImageLocalizationPipeline.build_stacked_image_html(
            image_sources=cdn_urls,
            title=product.localization.naver_title or "상품 상세페이지",
            business_model=product.business_model,
            compliance=product.compliance,
        )

    def fetch_address_book(self, access_token: str) -> dict[str, Any]:
        """Fetch seller release and refund/exchange address IDs from Naver SmartStore."""
        resp = httpx.get(
            self.COMMERCE_ADDRESSBOOKS_URL,
            params={"page": 1, "size": 20},
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=10.0,
        )
        if not resp.is_success:
            raise ValueError(f"네이버 주소록 조회 실패 ({resp.status_code}): {resp.text[:300]}")
        books = resp.json().get("addressBooks") or []
        if not books:
            raise ValueError("스마트스토어 센터에 등록된 출고지/반품지 주소록이 없습니다.")

        release = next((b for b in books if b.get("addressType") == "RELEASE"), books[0])
        refund = next((b for b in books if b.get("addressType") == "REFUND_OR_EXCHANGE"), release)
        return {
            "shipping_address_id": int(release["addressBookNo"]),
            "return_address_id": int(refund["addressBookNo"]),
            "phone_number": str(release.get("phoneNumber1") or "010-0000-0000"),
        }

    def build_payload(
        self,
        product: CanonicalProduct,
        rep_image_url: str | None = None,
        shipping_address_id: int | None = None,
        return_address_id: int | None = None,
        as_phone: str | None = None,
        hidden_test: bool = False,
        detail_content_override: str | None = None,
    ) -> dict[str, Any]:
        """Build Naver Commerce API v2 originProduct + smartstoreChannelProduct payload."""
        legacy_dummy_ids = {"50004623", "50004411", "50003782", "50004111"}
        cat = product.matched_categories.get(self.marketplace.value)
        if not cat or str(cat.get("category_id")) in legacy_dummy_ids:
            cat = CategoryMatcher.match(
                self.marketplace,
                f"{product.localization.naver_title} {product.candidate.category_hint}",
            )

        studio_cfg = self.repo.get_studio_settings() if self.repo else None
        brand_name = (studio_cfg.brand_name if studio_cfg and studio_cfg.brand_name else "뚱글셀렉트")[:50]
        return_fee = studio_cfg.default_return_fee_krw if studio_cfg else 5000
        exchange_fee = studio_cfg.default_exchange_fee_krw if studio_cfg else 10000

        pricing = product.pricing_by_market.get(self.marketplace.value)
        raw_price = pricing.recommended_price_krw if pricing else 19900
        sale_price = max(100, int(round(raw_price / 10.0) * 10))
        product_name = (product.localization.naver_title or "생활 수납 용품")[:50]
        seller_name = (product.candidate.seller.seller_name or "해외제조사")[:50]
        phone = as_phone or (studio_cfg.default_as_phone if studio_cfg and studio_cfg.default_as_phone else "010-0000-0000")

        options_payload = [
            {
                "optionName1": opt.korean_name[:25],
                "stockQuantity": max(opt.stock, 1) if opt.in_stock else 0,
                "price": max(0, (opt.price_krw or sale_price) - sale_price),
                "usable": opt.in_stock,
            }
            for opt in product.localization.normalized_options
        ]
        total_stock = sum(o["stockQuantity"] for o in options_payload) if options_payload else 100
        if total_stock <= 0:
            total_stock = 100

        detail_attr: dict[str, Any] = {
            "naverShoppingSearchInfo": {
                "manufacturerName": seller_name,
                "brandName": brand_name,
            },
            "afterServiceInfo": {
                "afterServiceTelephoneNumber": phone,
                "afterServiceGuideContent": "상세페이지 참조",
            },
            "originAreaInfo": {
                "originAreaCode": "0200037",  # 수입산:아시아>중국
                "importer": "자체수입(구매대행)",
                "plural": False,
            },
            "minorPurchasable": True,
            "productInfoProvidedNotice": {
                "productInfoProvidedNoticeType": "ETC",
                "etc": {
                    "returnCostReason": "상세페이지 참조",
                    "noRefundReason": "상세페이지 참조",
                    "qualityAssuranceStandard": "상세페이지 참조",
                    "compensationProcedure": "상세페이지 참조",
                    "troubleShootingContents": "상세페이지 참조",
                    "itemName": product_name,
                    "modelName": "상세페이지 참조",
                    "manufacturer": seller_name,
                    "customerServicePhoneNumber": phone,
                },
            },
        }
        if options_payload:
            detail_attr["optionInfo"] = {
                "optionCombinationSortType": "CREATE",
                "optionCombinationGroupNames": {"optionGroupName1": "옵션"},
                "optionCombinations": options_payload,
            }

        claim_info: dict[str, Any] = {
            "returnDeliveryFee": return_fee,
            "exchangeDeliveryFee": exchange_fee,
        }
        if shipping_address_id:
            claim_info["shippingAddressId"] = shipping_address_id
        if return_address_id:
            claim_info["returnAddressId"] = return_address_id

        return {
            "originProduct": {
                "statusType": "SALE",
                "saleType": "NEW",
                "leafCategoryId": str(cat["category_id"]),
                "name": product_name,
                "detailContent": detail_content_override or product.localization.detail_page_html or "<p>상세페이지 참조</p>",
                "images": {
                    "representativeImage": {
                        "url": rep_image_url or product.localization.thumbnail_path,
                    },
                },
                "salePrice": sale_price,
                "stockQuantity": total_stock,
                "deliveryInfo": {
                    "deliveryType": "DELIVERY",
                    "deliveryAttributeType": "NORMAL",
                    "deliveryCompany": "CJGLS",
                    "deliveryBundleGroupUsable": False,
                    "deliveryFee": {"deliveryFeeType": "FREE"},
                    "claimDeliveryInfo": claim_info,
                },
                "detailAttribute": detail_attr,
            },
            "smartstoreChannelProduct": {
                "channelProductName": product_name,
                "naverShoppingRegistration": not hidden_test,
                "channelProductDisplayStatusType": "SUSPENSION" if hidden_test else "ON",
            },
        }

    def _find_existing_synced_listing(
        self,
        product_id: str,
        dry_run: bool,
    ) -> MarketplacePublishResult | None:
        if not self.repo:
            return None
        for item in self.repo.list_listings(product_id):
            if (
                item.marketplace == self.marketplace
                and item.status == ListingStatus.SYNCED
                and item.dry_run == dry_run
                and (item.origin_product_id or item.marketplace_product_id)
            ):
                return item
        return None

    def _resolve_origin_product_no(
        self,
        listing: MarketplacePublishResult,
        access_token: str,
    ) -> str | None:
        if listing.origin_product_id and listing.origin_product_id.isdigit():
            return listing.origin_product_id
        channel_no = (listing.marketplace_product_id or "").strip()
        if not channel_no.isdigit():
            return None
        try:
            resp = httpx.get(
                f"{self.COMMERCE_CHANNEL_PRODUCT_URL}/{channel_no}",
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=10.0,
            )
            if not resp.is_success:
                return None
            data = resp.json()
            origin_no = data.get("originProductNo") or (data.get("originProduct") or {}).get("originProductNo")
            return str(origin_no) if origin_no else None
        except Exception:
            return None

    def publish(
        self,
        product: CanonicalProduct,
        hidden_test: bool = False,
    ) -> MarketplacePublishResult:
        """Publish a new Naver SmartStore product or update the existing listing via PUT."""
        self.validate_publishable(product)

        if not self._is_platform_live_ready():
            payload = self.build_payload(product, hidden_test=hidden_test)
            cat_id = payload["originProduct"]["leafCategoryId"]
            existing_dry = self._find_existing_synced_listing(product.product_id, dry_run=True)
            if existing_dry:
                return MarketplacePublishResult(
                    product_id=product.product_id,
                    marketplace=self.marketplace,
                    marketplace_product_id=existing_dry.marketplace_product_id,
                    origin_product_id=existing_dry.origin_product_id or f"NV_ORIG_{product.candidate.source_item_id[-8:]}",
                    action="UPDATE",
                    category_id=str(cat_id),
                    status=ListingStatus.SYNCED,
                    dry_run=True,
                    payload=payload,
                )
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=f"NV_{product.candidate.source_item_id[-8:]}",
                origin_product_id=f"NV_ORIG_{product.candidate.source_item_id[-8:]}",
                action="CREATE",
                category_id=str(cat_id),
                status=ListingStatus.SYNCED,
                dry_run=True,
                payload=payload,
            )

        access_token = self._ensure_live_access_token()
        addr = self.fetch_address_book(access_token)

        thumb = product.localization.thumbnail_path
        if thumb.startswith("http://") or thumb.startswith("https://"):
            rep_image_url = thumb
        else:
            if not thumb or not Path(thumb).exists():
                thumb = ImageLocalizationPipeline(settings=self.settings).render_localized_thumbnail(
                    product_id=product.product_id,
                    title=product.localization.naver_title,
                    selling_point=(
                        product.localization.summary_selling_points[0]
                        if product.localization.summary_selling_points
                        else "뚱글쇼핑 테스트"
                    ),
                )
            rep_image_url = self.upload_image(thumb, access_token)

        if not product.localization.detail_section_images or not all(
            p.startswith("http") or Path(p).exists()
            for p in product.localization.detail_section_images
        ):
            ImageLocalizationPipeline(settings=self.settings).regenerate_product_detail_page(
                product=product,
                use_llm=False,
            )

        detail_content_cdn = self.upload_detail_section_images(product, access_token)

        payload = self.build_payload(
            product=product,
            rep_image_url=rep_image_url,
            shipping_address_id=addr["shipping_address_id"],
            return_address_id=addr["return_address_id"],
            as_phone=addr["phone_number"],
            hidden_test=hidden_test,
            detail_content_override=detail_content_cdn,
        )
        cat_id = payload["originProduct"]["leafCategoryId"]

        existing_live = self._find_existing_synced_listing(product.product_id, dry_run=False)
        existing_origin_no = (
            self._resolve_origin_product_no(existing_live, access_token)
            if existing_live
            else None
        )

        if existing_live and existing_origin_no:
            put_resp = httpx.put(
                f"{self.COMMERCE_ORIGIN_PRODUCT_URL}/{existing_origin_no}",
                json=payload,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=15.0,
            )
            if put_resp.is_success:
                data = put_resp.json() if put_resp.text else {}
                ch_no = str(
                    data.get("smartstoreChannelProductNo")
                    or existing_live.marketplace_product_id
                    or existing_origin_no
                )
                return MarketplacePublishResult(
                    product_id=product.product_id,
                    marketplace=self.marketplace,
                    marketplace_product_id=ch_no,
                    origin_product_id=existing_origin_no,
                    action="UPDATE",
                    category_id=str(cat_id),
                    status=ListingStatus.SYNCED,
                    dry_run=False,
                    payload=payload,
                )
            if put_resp.status_code != 404:
                return MarketplacePublishResult(
                    product_id=product.product_id,
                    marketplace=self.marketplace,
                    origin_product_id=existing_origin_no,
                    action="UPDATE",
                    category_id=str(cat_id),
                    status=ListingStatus.FAILED,
                    dry_run=False,
                    payload=payload,
                    error_message=put_resp.text[:500],
                )

        resp = httpx.post(
            self.COMMERCE_PRODUCTS_URL,
            json=payload,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15.0,
        )
        if resp.is_success:
            data = resp.json()
            origin_no = str(data.get("originProductNo") or "")
            mp_no = str(data.get("smartstoreChannelProductNo") or origin_no or "")
            return MarketplacePublishResult(
                product_id=product.product_id,
                marketplace=self.marketplace,
                marketplace_product_id=mp_no,
                origin_product_id=origin_no,
                action="CREATE",
                category_id=str(cat_id),
                status=ListingStatus.SYNCED,
                dry_run=False,
                payload=payload,
            )
        return MarketplacePublishResult(
            product_id=product.product_id,
            marketplace=self.marketplace,
            action="CREATE",
            category_id=str(cat_id),
            status=ListingStatus.FAILED,
            dry_run=False,
            payload=payload,
            error_message=resp.text[:500],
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
