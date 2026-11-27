"""Chinese platform connectors (1688, Taobao, Tmall, AliExpress, Pinduoduo) and seller scoring."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse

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
    {
        "match_keywords": ["빨래", "바구니", "접이식", "수납", "주방", "laundry"],
        "platform": ChinaPlatform.ALI_1688,
        "source_item_id": "748901234501",
        "source_url": "https://detail.1688.com/offer/748901234501.html",
        "raw_title": "折叠大容量脏衣篮三层带轮家用收纳架升级款",
        "raw_description": "加厚碳钢支架, 可折叠大容量三层脏衣收纳篮",
        "category_hint": "생활용품 > 수납정리 > 접이식빨래바구니",
        "base_price_cny": 148.0,
        "domestic_shipping_cny": 8.0,
        "actual_weight_kg": 1.6,
        "dimensions_cm": (40.0, 30.0, 16.0),
        "options": [
            {"sku_id": "lnd_1", "raw_name": "基础款-白色", "price_cny": 148.0, "stock": 140},
            {"sku_id": "lnd_2", "raw_name": "升级款-灰色", "price_cny": 168.0, "stock": 95},
        ],
        "seller": {
            "seller_name": "义乌优家收纳制造厂",
            "years_active": 5.5,
            "repeat_purchase_rate": 0.36,
            "ship_48h_rate": 0.95,
            "rating": 4.9,
        },
    },
    {
        "match_keywords": ["테이블", "식탁", "원목", "주방", "수납", "선반", "table"],
        "platform": ChinaPlatform.ALI_1688,
        "source_item_id": "749112233402",
        "source_url": "https://detail.1688.com/offer/749112233402.html",
        "raw_title": "实木陶瓷伸缩边几多功能客厅整理桌胡桃色",
        "raw_description": "天然胡桃色实木框架配耐高温陶瓷台面",
        "category_hint": "가구/인테리어 > 거실가구 > 사이드테이블",
        "base_price_cny": 225.0,
        "domestic_shipping_cny": 12.0,
        "actual_weight_kg": 2.4,
        "dimensions_cm": (48.0, 34.0, 18.0),
        "options": [
            {"sku_id": "tbl_1", "raw_name": "标准款-胡桃色", "price_cny": 225.0, "stock": 80},
            {"sku_id": "tbl_2", "raw_name": "升级款-原木色", "price_cny": 248.0, "stock": 62},
        ],
        "seller": {
            "seller_name": "佛山木语家居工厂店",
            "years_active": 7.0,
            "repeat_purchase_rate": 0.38,
            "ship_48h_rate": 0.94,
            "rating": 4.9,
        },
    },
    {
        "match_keywords": ["마우스", "게이밍", "무선", "충전", "데스크", "전자", "mouse"],
        "platform": ChinaPlatform.ALI_1688,
        "source_item_id": "751223344503",
        "source_url": "https://detail.1688.com/offer/751223344503.html",
        "raw_title": "无线轻量化游戏鼠标高速响应桌面办公升级款",
        "raw_description": "49g轻量化结构, 高精度光学传感器, 无线双模",
        "category_hint": "디지털/가전 > PC주변기기 > 게이밍마우스",
        "base_price_cny": 188.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.35,
        "dimensions_cm": (18.0, 12.0, 8.0),
        "options": [
            {"sku_id": "mse_1", "raw_name": "基础款-黑色", "price_cny": 188.0, "stock": 240},
            {"sku_id": "mse_2", "raw_name": "升级款-白色", "price_cny": 205.0, "stock": 180},
        ],
        "seller": {
            "seller_name": "深圳极速外设科技有限公司",
            "years_active": 5.0,
            "repeat_purchase_rate": 0.32,
            "ship_48h_rate": 0.97,
            "rating": 4.8,
        },
    },
    {
        "match_keywords": ["크림", "화장품", "뷰티", "보습", "세라마이드", "cream"],
        "platform": ChinaPlatform.ALI_1688,
        "source_item_id": "752334455604",
        "source_url": "https://detail.1688.com/offer/752334455604.html",
        "raw_title": "神经酰胺保湿面霜双支礼盒日常舒缓护肤套组",
        "raw_description": "温和神经酰胺保湿配方, 双支80ml家庭装",
        "category_hint": "화장품/미용 > 스킨케어 > 보습크림",
        "base_price_cny": 168.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.55,
        "dimensions_cm": (20.0, 16.0, 9.0),
        "options": [
            {"sku_id": "crm_1", "raw_name": "套餐一-白色", "price_cny": 168.0, "stock": 190},
            {"sku_id": "crm_2", "raw_name": "套餐二-白色", "price_cny": 198.0, "stock": 130},
        ],
        "seller": {
            "seller_name": "广州净肤生物研创厂",
            "years_active": 6.0,
            "repeat_purchase_rate": 0.39,
            "ship_48h_rate": 0.96,
            "rating": 4.9,
        },
    },
    {
        "match_keywords": ["재킷", "자켓", "패션", "의류", "후드", "방풍", "jacket"],
        "platform": ChinaPlatform.TAOBAO,
        "source_item_id": "699445566705",
        "source_url": "https://item.taobao.com/item.htm?id=699445566705",
        "raw_title": "轻量化防风连帽夹克户外休闲通勤外套升级款",
        "raw_description": "防风透气轻质面料, 双向拉链连帽设计",
        "category_hint": "패션의류 > 아우터 > 후드재킷",
        "base_price_cny": 178.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.65,
        "dimensions_cm": (34.0, 26.0, 8.0),
        "options": [
            {"sku_id": "jkt_1", "raw_name": "中号-黑色", "price_cny": 178.0, "stock": 110},
            {"sku_id": "jkt_2", "raw_name": "大号-灰色", "price_cny": 178.0, "stock": 85},
        ],
        "seller": {
            "seller_name": "杭州简衣服饰工作室",
            "years_active": 4.5,
            "repeat_purchase_rate": 0.31,
            "ship_48h_rate": 0.94,
            "rating": 4.8,
        },
    },
    {
        "match_keywords": ["캠핑", "테이블", "아웃도어", "접이식", "랜턴", "camping"],
        "platform": ChinaPlatform.ALIEXPRESS,
        "source_item_id": "1005007912345606",
        "source_url": "https://www.aliexpress.com/item/1005007912345606.html",
        "raw_title": "户外露营折叠铝合金蛋卷桌便携野餐收纳桌大号",
        "raw_description": "航空级铝合金框架, 3秒折叠便携收纳袋",
        "category_hint": "스포츠/레저 > 캠핑 > 캠핑테이블",
        "base_price_cny": 215.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 1.9,
        "dimensions_cm": (54.0, 22.0, 14.0),
        "options": [
            {"sku_id": "ctb_1", "raw_name": "大号-黑色", "price_cny": 215.0, "stock": 95},
            {"sku_id": "ctb_2", "raw_name": "大号-卡其色", "price_cny": 228.0, "stock": 75},
        ],
        "seller": {
            "seller_name": "Ningbo Field Gear Official",
            "years_active": 5.0,
            "repeat_purchase_rate": 0.33,
            "ship_48h_rate": 0.95,
            "rating": 4.8,
        },
    },
    {
        "match_keywords": ["선물", "텀블러", "식품", "티", "보온", "실리콘", "조리", "gift"],
        "platform": ChinaPlatform.TAOBAO,
        "source_item_id": "699556677807",
        "source_url": "https://item.taobao.com/item.htm?id=699556677807",
        "raw_title": "陶瓷内胆保温杯礼盒套装家用办公茶具升级款",
        "raw_description": "食品级陶瓷内胆保温杯配精致礼盒包装",
        "category_hint": "식품/선물 > 기프트세트 > 보온텀블러",
        "base_price_cny": 165.0,
        "domestic_shipping_cny": 0.0,
        "actual_weight_kg": 0.75,
        "dimensions_cm": (26.0, 20.0, 10.0),
        "options": [
            {"sku_id": "gft_1", "raw_name": "套餐一-白色", "price_cny": 165.0, "stock": 150},
            {"sku_id": "gft_2", "raw_name": "套餐二-粉色", "price_cny": 182.0, "stock": 120},
        ],
        "seller": {
            "seller_name": "景德镇拾光器物馆",
            "years_active": 5.5,
            "repeat_purchase_rate": 0.35,
            "ship_48h_rate": 0.95,
            "rating": 4.9,
        },
    },
]


_SAMPLE_ITEM_IDS: set[str] = {str(item["source_item_id"]) for item in _SAMPLE_CATALOG}


def build_china_search_url(platform: ChinaPlatform | str, keyword_or_title: str) -> str:
    """Build a real working search URL on 1688, Taobao, Tmall, or AliExpress."""
    plat = platform.value if isinstance(platform, ChinaPlatform) else str(platform).lower()
    q = quote_plus((keyword_or_title or "").strip()[:60])
    if plat == ChinaPlatform.ALI_1688.value:
        return f"https://s.1688.com/selloffer/offer_search.htm?keywords={q}"
    if plat == ChinaPlatform.ALIEXPRESS.value:
        return f"https://www.aliexpress.com/wholesale?SearchText={q}"
    if plat == ChinaPlatform.TMALL.value:
        return f"https://list.tmall.com/search_product.htm?q={q}"
    return f"https://s.taobao.com/search?q={q}"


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
        is_sample: bool = False,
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
        search_url = str(data.get("source_search_url") or "") or build_china_search_url(
            platform,
            data["raw_title"],
        )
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
            is_sample=is_sample,
            source_search_url=search_url,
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

        is_sample = False
        if live_data is None:
            is_sample = item_id in _SAMPLE_ITEM_IDS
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

        return self._build_candidate_from_dict(live_data, url_override=url, is_sample=is_sample)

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
                matched.append(self._build_candidate_from_dict(item, is_sample=True))

        if not matched:
            for item in _SAMPLE_CATALOG:
                if allowed and item["platform"] not in allowed:
                    continue
                matched.append(self._build_candidate_from_dict(item, is_sample=True))

        return matched[:limit]
