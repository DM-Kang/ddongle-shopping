"""Chinese platform connectors (1688, Taobao, Tmall, AliExpress, Pinduoduo) and seller scoring."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from services.sourcing.ali1688_api import Ali1688CrossBorderClient
from shared.config import Settings, get_settings
from shared.schemas import (
    ChinaPlatform,
    SellerReliability,
    SourceOption,
    SourcingCandidate,
)
from shared.storage import ProductRepository

_SAMPLE_CATALOG: list[dict[str, Any]] = [
    {
        "match_keywords": ["주방", "수납", "선반", "organizer", "rack", "1688"],
        "platform": ChinaPlatform.ALI_1688,
        "source_item_id": "741239851201",
        "source_url": "https://detail.1688.com/offer/741239851201.html",
        "raw_title": "厨房多功能伸缩收纳架免打孔台面置物架升级款",
        "raw_description": "材质: 碳钢烤漆, 承重20kg, 适用厨房台面收纳",
        "category_hint": "주방용품 > 주방수납 > 선반",
        "base_price_cny": 26.5,
        "domestic_shipping_cny": 6.0,
        "actual_weight_kg": 1.35,
        "dimensions_cm": (36.0, 22.0, 12.0),
        "options": [
            {"sku_id": "sku_1", "raw_name": "基础款-黑色", "price_cny": 26.5, "stock": 350},
            {"sku_id": "sku_2", "raw_name": "升级款-白色", "price_cny": 32.0, "stock": 210},
            {"sku_id": "sku_3", "raw_name": "双层套餐一-黑色", "price_cny": 44.0, "stock": 0},
        ],
        "seller": {
            "seller_name": "永康市恒达家居用品厂",
            "years_active": 6.0,
            "repeat_purchase_rate": 0.34,
            "ship_48h_rate": 0.96,
            "rating": 4.9,
        },
    },
    {
        "match_keywords": ["데스크", "오거나이저", "책상", "수납", "desk"],
        "platform": ChinaPlatform.TAOBAO,
        "source_item_id": "698812340911",
        "source_url": "https://item.taobao.com/item.htm?id=698812340911",
        "raw_title": "桌面木质收纳盒办公室多功能文件整理架均码",
        "raw_description": "环保密度板桌面整理收纳盒, 免安装即用",
        "category_hint": "생활용품 > 수납정리 > 데스크오거나이저",
        "base_price_cny": 21.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.85,
        "dimensions_cm": (28.0, 18.0, 14.0),
        "options": [
            {"sku_id": "sku_a", "raw_name": "均码-原木色", "price_cny": 21.0, "stock": 180},
            {"sku_id": "sku_b", "raw_name": "大号-胡桃色", "price_cny": 27.5, "stock": 95},
        ],
        "seller": {
            "seller_name": "义乌简居旗舰店",
            "years_active": 4.5,
            "repeat_purchase_rate": 0.28,
            "ship_48h_rate": 0.93,
            "rating": 4.8,
        },
    },
    {
        "match_keywords": ["캠핑", "랜턴", "조명", "충전", "camping", "lamp"],
        "platform": ChinaPlatform.ALIEXPRESS,
        "source_item_id": "1005006821449201",
        "source_url": "https://www.aliexpress.com/item/1005006821449201.html",
        "raw_title": "户外露营复古LED灯USB充电便携帐篷灯220V适配器",
        "raw_description": "内置锂电池, USB充电, 户外防水露营灯",
        "category_hint": "스포츠/레저 > 캠핑 > 캠핑랜턴",
        "base_price_cny": 34.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.45,
        "dimensions_cm": (16.0, 14.0, 14.0),
        "options": [
            {"sku_id": "camp_1", "raw_name": "基础款-黑色", "price_cny": 34.0, "stock": 120},
            {"sku_id": "camp_2", "raw_name": "升级款-卡其色", "price_cny": 41.0, "stock": 88},
        ],
        "seller": {
            "seller_name": "Shenzhen Outdoor Lighting Co.",
            "years_active": 3.5,
            "repeat_purchase_rate": 0.25,
            "ship_48h_rate": 0.91,
            "rating": 4.7,
        },
    },
]


def detect_platform(url: str) -> ChinaPlatform:
    """Detect which Chinese sourcing platform a URL belongs to."""
    host = urlparse(url).netloc.lower()
    if "1688.com" in host:
        return ChinaPlatform.ALI_1688
    if "tmall.com" in host:
        return ChinaPlatform.TMALL
    if "aliexpress." in host:
        return ChinaPlatform.ALIEXPRESS
    if "pinduoduo.com" in host or "yangkeduo.com" in host:
        return ChinaPlatform.PINDUODUO
    return ChinaPlatform.TAOBAO


def extract_item_id(url: str) -> str:
    """Extract numeric item/offer ID from a Chinese marketplace URL."""
    parsed = urlparse(url)
    query_id = parse_qs(parsed.query).get("id")
    if query_id and query_id[0]:
        return query_id[0]
    match = re.search(r"(\d{6,})", parsed.path)
    if match:
        return match.group(1)
    return str(abs(hash(url)) % 10**10)


def calculate_seller_reliability(
    seller_name: str,
    years_active: float,
    repeat_purchase_rate: float,
    ship_48h_rate: float,
    rating: float,
) -> SellerReliability:
    """Score supplier trustworthiness on a 0-100 scale and assign S/A/B/C/D grade."""
    years_pts = min(years_active / 5.0, 1.0) * 20.0
    repeat_pts = min(repeat_purchase_rate / 0.4, 1.0) * 30.0
    ship_pts = min(ship_48h_rate, 1.0) * 25.0
    rating_pts = min(rating / 5.0, 1.0) * 25.0
    score = round(years_pts + repeat_pts + ship_pts + rating_pts, 1)

    if score >= 88:
        grade = "S"
    elif score >= 75:
        grade = "A"
    elif score >= 60:
        grade = "B"
    elif score >= 45:
        grade = "C"
    else:
        grade = "D"

    return SellerReliability(
        seller_name=seller_name,
        years_active=years_active,
        repeat_purchase_rate=repeat_purchase_rate,
        ship_48h_rate=ship_48h_rate,
        rating=rating,
        score=score,
        grade=grade,
    )


class ChinaSourcingService:
    """Collects product candidates from Chinese platforms via API or Playwright fallback."""

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo
        self.ali_1688_client = Ali1688CrossBorderClient()

    def _build_candidate_from_dict(
        self,
        data: dict[str, Any],
        url_override: str | None = None,
    ) -> SourcingCandidate:
        seller_raw = data["seller"]
        seller = calculate_seller_reliability(
            seller_name=seller_raw["seller_name"],
            years_active=float(seller_raw["years_active"]),
            repeat_purchase_rate=float(seller_raw["repeat_purchase_rate"]),
            ship_48h_rate=float(seller_raw["ship_48h_rate"]),
            rating=float(seller_raw["rating"]),
        )
        options = [SourceOption(**opt) for opt in data.get("options", [])]
        source_url = url_override or data["source_url"]
        platform = data.get("platform") or detect_platform(source_url)
        item_id = data.get("source_item_id") or extract_item_id(source_url)
        return SourcingCandidate(
            platform=platform,
            source_item_id=str(item_id),
            source_url=source_url,
            raw_title=data["raw_title"],
            raw_description=data.get("raw_description", ""),
            category_hint=data.get("category_hint", ""),
            base_price_cny=float(data["base_price_cny"]),
            domestic_shipping_cny=float(data.get("domestic_shipping_cny", 0.0)),
            actual_weight_kg=float(data.get("actual_weight_kg", 0.5)),
            dimensions_cm=tuple(data.get("dimensions_cm", (20.0, 15.0, 10.0))),
            image_urls=list(data.get("image_urls", [])),
            video_url=str(data.get("video_url", "")),
            ocr_texts=list(data.get("ocr_texts", [])),
            options=options,
            seller=seller,
            raw_snapshot=dict(data),
        )

    def _resolve_1688_credentials(self) -> tuple[str, str, str, bool]:
        """Resolve (app_key, app_secret, access_token, live_ready) from DB ConnectionManager or Settings."""
        app_key = self.settings.ali_1688_app_key
        app_secret = self.settings.ali_1688_app_secret
        access_token = ""
        live_flag = not self.settings.dry_run

        if self.repo:
            conn = self.repo.get_platform_connection("1688", include_secrets=True)
            if conn:
                creds = conn.get("credentials", {})
                app_key = creds.get("app_key") or app_key
                app_secret = creds.get("app_secret") or app_secret
                access_token = creds.get("access_token") or access_token
                if conn.get("live_enabled"):
                    live_flag = True
            token_rec = self.repo.get_seller_token("default", "1688")
            if token_rec and token_rec.get("access_token"):
                access_token = token_rec["access_token"]

        has_live_creds = bool(
            live_flag
            and app_key
            and app_secret
            and access_token
            and not access_token.startswith("dry_")
        )
        return app_key, app_secret, access_token, has_live_creds

    def _fetch_via_official_api(self, platform: ChinaPlatform, item_id: str) -> dict[str, Any] | None:
        """Fetch product metadata via 1688 Cross-Border Open API when live credentials/token are active."""
        if platform == ChinaPlatform.ALI_1688:
            app_key, app_secret, access_token, live_ready = self._resolve_1688_credentials()
            if live_ready:
                data = self.ali_1688_client.query_product_detail(
                    offer_id=item_id,
                    app_key=app_key,
                    app_secret=app_secret,
                    access_token=access_token,
                )
                data["platform"] = ChinaPlatform.ALI_1688
                return data
        return None

    def fetch_by_url(
        self,
        url: str,
        overrides: dict[str, Any] | None = None,
    ) -> SourcingCandidate:
        """Fetch product metadata from a Chinese URL via Open API (when active) or dry-run templates."""
        platform = detect_platform(url)
        item_id = extract_item_id(url)

        live_data = self._fetch_via_official_api(platform, item_id)

        if live_data is None:
            template = dict(_SAMPLE_CATALOG[0])
            for sample in _SAMPLE_CATALOG:
                if sample["source_item_id"] == item_id or sample["platform"] == platform:
                    template = dict(sample)
                    break
            template["platform"] = platform
            template["source_item_id"] = item_id
            template["source_url"] = url
            live_data = template

        if overrides:
            live_data.update({k: v for k, v in overrides.items() if v is not None})

        return self._build_candidate_from_dict(live_data, url_override=url)

    def search_candidates(
        self,
        keyword: str,
        platforms: list[ChinaPlatform] | None = None,
        limit: int = 5,
    ) -> list[SourcingCandidate]:
        """Search Chinese platforms by keyword (live 1688 Cross-Border API or sample catalog)."""
        kw_lower = keyword.lower().strip()
        allowed = set(platforms) if platforms else None
        matched: list[SourcingCandidate] = []

        if not allowed or ChinaPlatform.ALI_1688 in allowed:
            app_key, app_secret, access_token, live_ready = self._resolve_1688_credentials()
            if live_ready and keyword.strip():
                live_items = self.ali_1688_client.keyword_query(
                    keyword=keyword.strip(),
                    app_key=app_key,
                    app_secret=app_secret,
                    access_token=access_token,
                    limit=limit,
                )
                for item in live_items:
                    item["platform"] = ChinaPlatform.ALI_1688
                    matched.append(self._build_candidate_from_dict(item))
                if matched:
                    return matched[:limit]

        for item in _SAMPLE_CATALOG:
            if allowed and item["platform"] not in allowed:
                continue
            if not kw_lower or any(k in kw_lower or kw_lower in k for k in item["match_keywords"]):
                matched.append(self._build_candidate_from_dict(item))

        if not matched:
            for item in _SAMPLE_CATALOG:
                if allowed and item["platform"] not in allowed:
                    continue
                matched.append(self._build_candidate_from_dict(item))

        return matched[:limit]
