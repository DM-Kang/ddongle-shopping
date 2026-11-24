"""Official 1688 Cross-Border Open Platform (gw.open.1688.com) signed API client."""

from __future__ import annotations

from hashlib import sha1
import hmac
from html import unescape
import json
import re
from typing import Any

import httpx


def _normalize_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    if not url:
        return ""
    if url.startswith("//"):
        return f"https:{url}"
    return url


def _extract_images_from_html(html_text: str) -> list[str]:
    if not html_text:
        return []
    matches = re.findall(r"""src\s*=\s*["']([^"']+)["']""", html_text, flags=re.IGNORECASE)
    urls: list[str] = []
    for m in matches:
        norm = _normalize_url(m)
        if norm.startswith("http://") or norm.startswith("https://"):
            if norm not in urls:
                urls.append(norm)
    return urls


def _strip_html(html_text: str) -> str:
    if not html_text:
        return ""
    text = re.sub(r"<[^>]+>", " ", html_text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return default


class Ali1688CrossBorderClient:
    """Implements 1688 Ocean Protocol HMAC-SHA1 signing and Cross-Border API calls."""

    GATEWAY_BASE_URL = "https://gw.open.1688.com/openapi"
    CROSSBORDER_NS = "com.alibaba.fenxiao.crossborder"

    @staticmethod
    def generate_aop_signature(
        app_secret: str,
        url_path: str,
        params: dict[str, Any],
    ) -> str:
        """Generate uppercase hex HMAC-SHA1 _aop_signature per 1688 Ocean specification."""
        sorted_items = sorted((str(k), "" if v is None else str(v)) for k, v in params.items())
        joined = "".join(f"{k}{v}" for k, v in sorted_items)
        message = f"{url_path}{joined}".encode("utf-8")
        digest = hmac.new(app_secret.encode("utf-8"), message, sha1).hexdigest()
        return digest.upper()

    def call_api(
        self,
        namespace: str,
        api_name: str,
        app_key: str,
        app_secret: str,
        params: dict[str, Any] | None = None,
        access_token: str = "",
        version: int = 1,
        timeout: float = 12.0,
    ) -> dict[str, Any]:
        """Execute a signed POST call against gw.open.1688.com/openapi/param2."""
        if not app_key or not app_secret:
            raise ValueError("1688 App Key와 App Secret이 설정되지 않았습니다.")

        url_path = (
            f"param2/{version}/{namespace}/{api_name}/{app_key}"
            if namespace
            else f"param2/{version}/{api_name}/{app_key}"
        )
        req_params: dict[str, str] = {}
        for k, v in (params or {}).items():
            if v is None:
                continue
            req_params[str(k)] = (
                json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                if isinstance(v, (dict, list))
                else str(v)
            )
        if access_token:
            req_params["access_token"] = access_token

        req_params["_aop_signature"] = self.generate_aop_signature(
            app_secret=app_secret,
            url_path=url_path,
            params=req_params,
        )
        endpoint = f"{self.GATEWAY_BASE_URL}/{url_path}"
        resp = httpx.post(
            endpoint,
            data=req_params,
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            timeout=timeout,
        )
        if not resp.is_success:
            raise ValueError(f"1688 Open API HTTP 오류 ({resp.status_code}): {resp.text[:300]}")

        body = resp.json()
        if isinstance(body, dict) and (body.get("error_code") or body.get("errorCode")):
            code = body.get("error_code") or body.get("errorCode")
            msg = body.get("error_message") or body.get("errorMessage") or body.get("error_description") or ""
            raise ValueError(f"1688 Open API 게이트웨이 오류 ({code}): {msg}")

        outer_res = body.get("result") if isinstance(body, dict) else None
        if isinstance(outer_res, dict) and outer_res.get("success") is False:
            raise ValueError(
                f"1688 Open API 응답 실패 ({outer_res.get('code', '')}): {outer_res.get('message', '')}"
            )
        return body if isinstance(body, dict) else {"result": body}

    def verify_credentials(
        self,
        app_key: str,
        app_secret: str,
        access_token: str = "",
    ) -> dict[str, Any]:
        """Verify 1688 App Key/Secret signature via system/currentTime and optional token check."""
        time_body = self.call_api(
            namespace="",
            api_name="system/currentTime",
            app_key=app_key,
            app_secret=app_secret,
            params={},
            access_token="",
        )
        crossborder_ready = False
        if access_token and not access_token.startswith("dry_"):
            self.call_api(
                namespace=self.CROSSBORDER_NS,
                api_name="product.search.keywordQuery",
                app_key=app_key,
                app_secret=app_secret,
                params={
                    "offerQueryParam": {
                        "keyword": "收纳",
                        "country": "en",
                        "beginPage": 1,
                        "pageSize": 1,
                    }
                },
                access_token=access_token,
            )
            crossborder_ready = True

        return {
            "verified": True,
            "server_time": time_body.get("result") or time_body.get("currentTime") or "",
            "crossborder_ready": crossborder_ready,
        }

    def map_product_detail_to_candidate_dict(
        self,
        raw_payload: dict[str, Any],
        offer_id_fallback: str = "",
    ) -> dict[str, Any]:
        """Normalize 1688 queryProductDetail JSON payload into SourcingCandidate dict fields."""
        outer = raw_payload.get("result", raw_payload)
        detail = outer.get("result", outer) if isinstance(outer, dict) else {}
        if not isinstance(detail, dict) or not (
            detail.get("offerId") or detail.get("subject") or detail.get("productImage")
        ):
            raise ValueError("1688 상품 상세 응답에 유효한 상품 데이터가 없습니다.")

        offer_id = str(detail.get("offerId") or offer_id_fallback)
        raw_title = str(detail.get("subject") or detail.get("subjectTrans") or f"1688 상품 {offer_id}")
        subject_trans = str(detail.get("subjectTrans") or "")
        category_hint = str(detail.get("categoryName") or "생활용품 > 수납정리")

        # Images: whiteImage -> main productImage.images -> detail HTML <img> tags
        img_block = detail.get("productImage") or {}
        raw_images: list[str] = []
        if isinstance(img_block, dict):
            white_img = _normalize_url(img_block.get("whiteImage") or "")
            if white_img:
                raw_images.append(white_img)
            for url in img_block.get("images") or []:
                norm = _normalize_url(url)
                if norm and norm not in raw_images:
                    raw_images.append(norm)
        for desc_img in _extract_images_from_html(str(detail.get("description") or "")):
            if desc_img not in raw_images:
                raw_images.append(desc_img)

        # Videos -> optional MP4-to-GIF extraction in VisualPrepService
        video_url = _normalize_url(detail.get("mainVideo") or detail.get("detailVideo") or "")

        # Description & translated attributes summary
        attrs = detail.get("productAttribute") or []
        attr_pairs = []
        for attr in attrs[:8]:
            if not isinstance(attr, dict):
                continue
            k = str(attr.get("attributeNameTrans") or attr.get("attributeName") or "").strip()
            v = str(attr.get("valueTrans") or attr.get("value") or "").strip()
            if k and v:
                attr_pairs.append(f"{k}: {v}")
        desc_text = _strip_html(str(detail.get("description") or ""))[:400]
        raw_description = " / ".join(part for part in [subject_trans, ", ".join(attr_pairs), desc_text] if part)

        # SKUs
        sku_list = detail.get("productSkuInfos") or []
        options: list[dict[str, Any]] = []
        sku_prices: list[float] = []
        for idx, sku in enumerate(sku_list):
            if not isinstance(sku, dict):
                continue
            specs = sku.get("specifications") or []
            spec_parts = [
                str(sp.get("specValue") or sp.get("specValueTrans") or "").strip()
                for sp in specs
                if isinstance(sp, dict) and (sp.get("specValue") or sp.get("specValueTrans"))
            ]
            raw_opt_name = "-".join(spec_parts) or f"옵션{idx + 1}"
            sku_price = (
                _safe_float(sku.get("discountPrice"))
                or _safe_float(sku.get("price"))
                or _safe_float(sku.get("consignPrice"))
            )
            if sku_price > 0:
                sku_prices.append(sku_price)
            options.append(
                {
                    "sku_id": str(sku.get("skuId") or f"sku_{idx + 1}"),
                    "raw_name": raw_opt_name,
                    "price_cny": sku_price if sku_price > 0 else 10.0,
                    "stock": max(0, _safe_int(sku.get("amountOnSale"), 100)),
                    "image_url": _normalize_url(sku.get("skuImageUrl") or ""),
                }
            )

        sale_info = detail.get("productSaleInfo") or {}
        price_ranges = sale_info.get("priceRangeInfos") or detail.get("priceRangeInfos") or []
        range_price = (
            _safe_float(price_ranges[0].get("price"))
            if price_ranges and isinstance(price_ranges[0], dict)
            else 0.0
        )
        base_price = (
            min(sku_prices)
            if sku_prices
            else (
                range_price
                or _safe_float(sale_info.get("consignPrice"))
                or _safe_float(detail.get("referencePrice"))
                or 15.0
            )
        )
        for opt in options:
            if opt["price_cny"] <= 0:
                opt["price_cny"] = base_price

        # Shipping weight / dimensions
        ship_info = detail.get("productShippingInfo") or {}
        sku_ship = (ship_info.get("skuShippingDetails") or [{}])
        first_ship = sku_ship[0] if isinstance(sku_ship, list) and sku_ship and isinstance(sku_ship[0], dict) else {}
        weight_g_or_kg = (
            _safe_float(ship_info.get("unitWeight"))
            or _safe_float(first_ship.get("weight"))
            or 0.5
        )
        # 1688 unitWeight is typically kg when <= 100, grams if large integer > 100
        actual_weight_kg = round(weight_g_or_kg / 1000.0, 3) if weight_g_or_kg > 100 else round(weight_g_or_kg, 3)
        actual_weight_kg = max(0.05, actual_weight_kg)

        w_cm = _safe_float(first_ship.get("width")) or 20.0
        d_cm = _safe_float(first_ship.get("length")) or 15.0
        h_cm = _safe_float(first_ship.get("height")) or 10.0

        # Seller reliability
        seller_data = detail.get("sellerDataInfo") or detail.get("sellerMixSetting") or {}
        seller_name = str(
            detail.get("sellerLoginId")
            or detail.get("companyName")
            or seller_data.get("sellerName")
            or f"1688_supplier_{offer_id[-4:]}"
        )
        repeat_raw = _safe_float(seller_data.get("repeatPurchasePercent"), 0.25)
        repeat_rate = repeat_raw / 100.0 if repeat_raw > 1.0 else repeat_raw
        ship_48h_raw = _safe_float(seller_data.get("logisticsTimelinessRate"), 0.92)
        ship_48h = ship_48h_raw / 100.0 if ship_48h_raw > 1.0 else ship_48h_raw
        rating = min(5.0, max(1.0, _safe_float(seller_data.get("tradeScore"), 4.7)))
        years_active = max(1.0, _safe_float(seller_data.get("years"), 3.0))

        return {
            "source_item_id": offer_id,
            "source_url": f"https://detail.1688.com/offer/{offer_id}.html",
            "raw_title": raw_title,
            "raw_description": raw_description,
            "category_hint": category_hint,
            "base_price_cny": round(base_price, 2),
            "domestic_shipping_cny": _safe_float(ship_info.get("freight"), 6.0),
            "actual_weight_kg": actual_weight_kg,
            "dimensions_cm": (w_cm, d_cm, h_cm),
            "image_urls": raw_images[:12],
            "video_url": video_url,
            "options": options,
            "seller": {
                "seller_name": seller_name,
                "years_active": years_active,
                "repeat_purchase_rate": min(1.0, max(0.0, repeat_rate)),
                "ship_48h_rate": min(1.0, max(0.0, ship_48h)),
                "rating": rating,
            },
            "ali1688_raw": detail,
        }

    def query_product_detail(
        self,
        offer_id: str,
        app_key: str,
        app_secret: str,
        access_token: str,
        country: str = "en",
    ) -> dict[str, Any]:
        """Fetch and normalize a single 1688 offer via Cross-Border queryProductDetail."""
        numeric_id: int | str = int(offer_id) if str(offer_id).isdigit() else str(offer_id)
        payload = self.call_api(
            namespace=self.CROSSBORDER_NS,
            api_name="product.search.queryProductDetail",
            app_key=app_key,
            app_secret=app_secret,
            params={"offerDetailParam": {"offerId": numeric_id, "country": country}},
            access_token=access_token,
        )
        return self.map_product_detail_to_candidate_dict(payload, offer_id_fallback=str(offer_id))

    def keyword_query(
        self,
        keyword: str,
        app_key: str,
        app_secret: str,
        access_token: str,
        limit: int = 5,
        country: str = "en",
    ) -> list[dict[str, Any]]:
        """Search 1688 Cross-Border catalog by keyword and enrich top results with full details."""
        payload = self.call_api(
            namespace=self.CROSSBORDER_NS,
            api_name="product.search.keywordQuery",
            app_key=app_key,
            app_secret=app_secret,
            params={
                "offerQueryParam": {
                    "keyword": keyword,
                    "country": country,
                    "beginPage": 1,
                    "pageSize": min(max(limit, 1), 20),
                }
            },
            access_token=access_token,
        )

        outer = payload.get("result", payload)
        inner = outer.get("result", outer) if isinstance(outer, dict) else {}
        items: list[dict[str, Any]] = []
        if isinstance(inner, dict):
            for key in ("data", "products", "offers", "items"):
                candidate_list = inner.get(key)
                if isinstance(candidate_list, list):
                    items = [x for x in candidate_list if isinstance(x, dict)]
                    break
        elif isinstance(inner, list):
            items = [x for x in inner if isinstance(x, dict)]

        results: list[dict[str, Any]] = []
        for item in items[:limit]:
            offer_id = str(item.get("offerId") or item.get("id") or "").strip()
            if not offer_id:
                continue
            try:
                results.append(
                    self.query_product_detail(
                        offer_id=offer_id,
                        app_key=app_key,
                        app_secret=app_secret,
                        access_token=access_token,
                        country=country,
                    )
                )
            except Exception:
                price_val = _safe_float(item.get("consignPrice")) or _safe_float(item.get("price")) or 15.0
                img = _normalize_url(item.get("imageUrl") or "")
                results.append(
                    {
                        "source_item_id": offer_id,
                        "source_url": f"https://detail.1688.com/offer/{offer_id}.html",
                        "raw_title": str(item.get("subject") or item.get("title") or f"1688 {offer_id}"),
                        "raw_description": str(item.get("subjectTrans") or item.get("title") or ""),
                        "category_hint": "생활용품 > 수납정리",
                        "base_price_cny": price_val,
                        "domestic_shipping_cny": 6.0,
                        "actual_weight_kg": 0.5,
                        "dimensions_cm": (20.0, 15.0, 10.0),
                        "image_urls": [img] if img else [],
                        "video_url": "",
                        "options": [],
                        "seller": {
                            "seller_name": str(item.get("companyName") or f"1688_supplier_{offer_id[-4:]}"),
                            "years_active": 3.0,
                            "repeat_purchase_rate": 0.25,
                            "ship_48h_rate": 0.92,
                            "rating": 4.7,
                        },
                    }
                )
        return results
