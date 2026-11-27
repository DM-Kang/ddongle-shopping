"""Competitor lowest-price lookup (Coupang Partners API & manual verification) and sellability verdict engine."""

from __future__ import annotations

import re
from statistics import median
from urllib.parse import quote, quote_plus

import httpx

from services.marketplaces.coupang import CoupangWingAdapter
from shared.config import Settings, get_settings
from shared.schemas import (
    CompetitorListing,
    ComplianceReport,
    ComplianceStatus,
    MarketBenchmarkReport,
    MarketplaceBenchmark,
    MarketplaceType,
    PricingBreakdown,
    SellabilityVerdict,
)

_COUPANG_API_DOMAIN = "https://api-gateway.coupang.com"
_COUPANG_PARTNERS_SEARCH_PATH = (
    "/v2/providers/affiliate_open_api/apis/openapi/v1/products/search"
)

_NOISE_TOKENS = {
    "프리사이즈",
    "free",
    "고급형",
    "국내발송",
    "해외배송",
    "무료배송",
    "당일발송",
    "신상",
    "정품",
    "추천",
    "인기",
    "특가",
    "할인",
    "모음",
    "1+1",
    "220v",
    "usb",
}
_VERDICT_LABELS = {
    SellabilityVerdict.RECOMMENDED: "판매 추천",
    SellabilityVerdict.CAUTION: "가격 주의",
    SellabilityVerdict.NOT_RECOMMENDED: "판매 비추천",
    SellabilityVerdict.UNVERIFIED: "최저가 확인 필요",
}
_VERDICT_PRIORITY = {
    SellabilityVerdict.RECOMMENDED: 3,
    SellabilityVerdict.CAUTION: 2,
    SellabilityVerdict.UNVERIFIED: 1,
    SellabilityVerdict.NOT_RECOMMENDED: 0,
}


class MarketBenchmarkService:
    """Evaluates sellability by comparing recommended selling prices against verified market lowest prices."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def build_search_query(naver_title: str, category_hint: str = "") -> str:
        """Normalize SEO title into a clean 3-4 word Korean market search query."""
        raw = re.sub(r"[\[\]()【】/,+\-·•|]+", " ", naver_title or "")
        tokens: list[str] = []
        for tok in raw.split():
            cleaned = tok.strip()
            if not cleaned:
                continue
            if cleaned.lower() in _NOISE_TOKENS:
                continue
            if len(cleaned) == 1 and not re.match(r"[가-힣a-zA-Z0-9]", cleaned):
                continue
            if cleaned not in tokens:
                tokens.append(cleaned)
            if len(tokens) >= 4:
                break
        if not tokens and category_hint:
            return category_hint.strip()[:40]
        return " ".join(tokens) or (naver_title or "").strip()[:40]

    @staticmethod
    def _filter_outlier_listings(listings: list[dict]) -> list[dict]:
        """Remove cheap accessory outliers (<25% of median) when >= 4 listings exist."""
        valid = [item for item in listings if int(item.get("price_krw") or 0) > 0]
        if len(valid) < 4:
            return sorted(valid, key=lambda item: item["price_krw"])
        med = median(item["price_krw"] for item in valid)
        floor_price = med * 0.25
        filtered = [item for item in valid if item["price_krw"] >= floor_price]
        return sorted(filtered or valid, key=lambda item: item["price_krw"])

    def fetch_coupang_partners_listings(
        self,
        query: str,
        access_key: str,
        secret_key: str,
        limit: int = 10,
    ) -> list[dict]:
        """Search Coupang products via official Coupang Partners HMAC-authenticated API."""
        ak = (access_key or "").strip()
        sk = (secret_key or "").strip()
        if not (ak and sk and query.strip()):
            return []

        capped_limit = min(max(int(limit), 1), 10)
        query_str = f"keyword={quote(query.strip())}&limit={capped_limit}"
        authorization = CoupangWingAdapter.generate_hmac_authorization(
            method="GET",
            path=_COUPANG_PARTNERS_SEARCH_PATH,
            query=query_str,
            access_key=ak,
            secret_key=sk,
        )
        url = f"{_COUPANG_API_DOMAIN}{_COUPANG_PARTNERS_SEARCH_PATH}?{query_str}"
        headers = {
            "Authorization": authorization,
            "Content-Type": "application/json",
        }

        with httpx.Client(timeout=6.0) as client:
            resp = client.get(url, headers=headers)
            resp.raise_for_status()
            payload = resp.json()

        data_node = payload.get("data") or {}
        if isinstance(data_node, list):
            raw_items = data_node
        else:
            raw_items = data_node.get("productData") or data_node.get("productDataList") or []

        parsed: list[dict] = []
        for item in raw_items:
            try:
                price_krw = int(float(item.get("productPrice") or 0))
            except (TypeError, ValueError):
                continue
            if price_krw <= 0:
                continue
            parsed.append(
                {
                    "title": str(item.get("productName") or "").strip(),
                    "mall_name": "쿠팡 로켓배송" if item.get("isRocket") else "쿠팡",
                    "price_krw": price_krw,
                    "url": str(item.get("productUrl") or "").strip(),
                }
            )
        return self._filter_outlier_listings(parsed)

    @staticmethod
    def _empty_market(marketplace: str, search_url: str) -> MarketplaceBenchmark:
        return MarketplaceBenchmark(
            marketplace=marketplace,
            found=False,
            lowest_price_krw=None,
            median_price_krw=None,
            listing_count=0,
            price_gap_krw=0,
            price_gap_pct=0.0,
            margin_at_lowest_krw=0,
            margin_rate_at_lowest=0.0,
            verdict=SellabilityVerdict.UNVERIFIED,
            search_url=search_url,
            sample_listings=[],
        )

    @staticmethod
    def _evaluate_market(
        marketplace: str,
        pricing: PricingBreakdown,
        lowest_price_krw: int,
        search_url: str,
        median_price_krw: int | None = None,
        listing_count: int = 1,
        sample_listings: list[CompetitorListing] | None = None,
    ) -> MarketplaceBenchmark:
        landed_cost = (
            pricing.source_cost_krw
            + pricing.cn_shipping_krw
            + pricing.intl_shipping_krw
            + pricing.customs_duty_krw
            + pricing.vat_krw
        )
        cs_reserve_rate = (
            pricing.cs_reserve_krw / max(pricing.recommended_price_krw, 1)
            if pricing.cs_reserve_krw > 0
            else 0.04
        )
        effective_rate = max(0.05, 1.0 - pricing.marketplace_fee_rate - cs_reserve_rate)
        margin_at_lowest_krw = int(round(lowest_price_krw * effective_rate - landed_cost))
        margin_rate_at_lowest = round(margin_at_lowest_krw / max(lowest_price_krw, 1), 4)
        price_gap_krw = pricing.recommended_price_krw - lowest_price_krw
        price_gap_pct = round(price_gap_krw / max(lowest_price_krw, 1), 4)

        if (
            pricing.recommended_price_krw <= int(lowest_price_krw * 1.05)
            or margin_rate_at_lowest >= 0.15
        ):
            verdict = SellabilityVerdict.RECOMMENDED
        elif margin_rate_at_lowest >= 0.05 or (
            margin_at_lowest_krw > 0
            and pricing.recommended_price_krw <= int(lowest_price_krw * 1.25)
        ):
            verdict = SellabilityVerdict.CAUTION
        else:
            verdict = SellabilityVerdict.NOT_RECOMMENDED

        return MarketplaceBenchmark(
            marketplace=marketplace,
            found=True,
            lowest_price_krw=lowest_price_krw,
            median_price_krw=median_price_krw or lowest_price_krw,
            listing_count=listing_count,
            price_gap_krw=price_gap_krw,
            price_gap_pct=price_gap_pct,
            margin_at_lowest_krw=margin_at_lowest_krw,
            margin_rate_at_lowest=margin_rate_at_lowest,
            verdict=verdict,
            search_url=search_url,
            sample_listings=sample_listings or [],
        )

    def evaluate(
        self,
        naver_title: str,
        pricing_by_market: dict[str, PricingBreakdown],
        compliance: ComplianceReport,
        category_hint: str = "",
        query_override: str | None = None,
        naver_lowest_override_krw: int | None = None,
        coupang_lowest_override_krw: int | None = None,
        coupang_partners_access_key: str | None = None,
        coupang_partners_secret_key: str | None = None,
    ) -> MarketBenchmarkReport:
        """Compare our recommended price against Coupang Partners API and/or manually verified prices."""
        fallback_pricing = next(iter(pricing_by_market.values()))
        naver_pricing = pricing_by_market.get(MarketplaceType.NAVER.value, fallback_pricing)
        coupang_pricing = pricing_by_market.get(MarketplaceType.COUPANG.value, fallback_pricing)

        query = (query_override or "").strip() or self.build_search_query(naver_title, category_hint)
        encoded_q = quote_plus(query)
        naver_search_url = f"https://search.shopping.naver.com/search/all?query={encoded_q}&sort=price_asc"
        coupang_search_url = f"https://www.coupang.com/np/search?q={encoded_q}&sorter=salePriceAsc"

        cp_ak = (
            coupang_partners_access_key
            if coupang_partners_access_key is not None
            else self.settings.coupang_partners_access_key
        ).strip()
        cp_sk = (
            coupang_partners_secret_key
            if coupang_partners_secret_key is not None
            else self.settings.coupang_partners_secret_key
        ).strip()

        naver_bench = self._empty_market("NAVER", naver_search_url)
        coupang_bench = self._empty_market("COUPANG", coupang_search_url)

        manual_naver = bool(naver_lowest_override_krw)
        manual_coupang = bool(coupang_lowest_override_krw)
        coupang_from_api = False

        if naver_lowest_override_krw:
            naver_bench = self._evaluate_market(
                marketplace="NAVER",
                pricing=naver_pricing,
                lowest_price_krw=naver_lowest_override_krw,
                search_url=naver_search_url,
            )

        if coupang_lowest_override_krw:
            coupang_bench = self._evaluate_market(
                marketplace="COUPANG",
                pricing=coupang_pricing,
                lowest_price_krw=coupang_lowest_override_krw,
                search_url=coupang_search_url,
            )
        elif cp_ak and cp_sk:
            cp_items: list[dict] = []
            try:
                cp_items = self.fetch_coupang_partners_listings(query, cp_ak, cp_sk)
            except (httpx.HTTPError, ValueError):
                cp_items = []
            if cp_items:
                coupang_from_api = True
                cp_samples = [
                    CompetitorListing(
                        marketplace="COUPANG",
                        title=it["title"],
                        mall_name=it["mall_name"],
                        price_krw=it["price_krw"],
                        url=it["url"],
                    )
                    for it in cp_items[:4]
                ]
                coupang_bench = self._evaluate_market(
                    marketplace="COUPANG",
                    pricing=coupang_pricing,
                    lowest_price_krw=cp_items[0]["price_krw"],
                    median_price_krw=int(median(it["price_krw"] for it in cp_items)),
                    listing_count=len(cp_items),
                    search_url=coupang_search_url,
                    sample_listings=cp_samples,
                )

        if manual_naver and coupang_from_api:
            data_source = "manual_and_coupang_api"
        elif coupang_from_api:
            data_source = "coupang_partners_api"
        elif manual_naver or manual_coupang:
            data_source = "manual_override"
        else:
            data_source = "unverified"

        if compliance.status == ComplianceStatus.BLOCK:
            overall_verdict = SellabilityVerdict.NOT_RECOMMENDED
            reason = (
                "컴플라이언스 차단(BLOCK) 상품으로 국내 마켓 등록 및 판매가 불가합니다."
            )
        elif not naver_bench.found and not coupang_bench.found:
            overall_verdict = SellabilityVerdict.UNVERIFIED
            reason = (
                "실제 최저가가 아직 확인되지 않았습니다. '상세페이지 · 운영 설정' 탭에 쿠팡 파트너스 API 키를 등록하면 쿠팡 최저가가 자동 조회되며, 아래 검색 링크로 확인 후 직접 입력할 수도 있습니다."
            )
        else:
            verified = [
                (label, bench, rec)
                for label, bench, rec in (
                    ("네이버", naver_bench, naver_pricing.recommended_price_krw),
                    ("쿠팡", coupang_bench, coupang_pricing.recommended_price_krw),
                )
                if bench.found and bench.lowest_price_krw is not None
            ]
            verified.sort(key=lambda entry: _VERDICT_PRIORITY[entry[1].verdict], reverse=True)
            lead_market, lead_bench, lead_rec = verified[0]
            overall_verdict = lead_bench.verdict

            gap_pct_text = f"{lead_bench.price_gap_pct * 100:+.1f}%"
            margin_text = f"{lead_bench.margin_at_lowest_krw:,}원 ({lead_bench.margin_rate_at_lowest * 100:.1f}%)"
            if overall_verdict == SellabilityVerdict.RECOMMENDED:
                reason = (
                    f"실제 확인된 {lead_market} 최저가 {lead_bench.lowest_price_krw:,}원 대비 권장가 {lead_rec:,}원({gap_pct_text})으로 가격 경쟁력이 있으며, "
                    f"최저가 맞대응 시에도 순이익 {margin_text} 확보가 가능합니다."
                )
            elif overall_verdict == SellabilityVerdict.CAUTION:
                reason = (
                    f"실제 확인된 {lead_market} 최저가 {lead_bench.lowest_price_krw:,}원 대비 권장가 {lead_rec:,}원({gap_pct_text})으로 다소 높습니다. "
                    f"최저가 대응 시 순이익은 {margin_text}이므로 상세페이지 차별화 또는 옵션 구성 전략이 필요합니다."
                )
            else:
                reason = (
                    f"실제 확인된 {lead_market} 최저가({lead_bench.lowest_price_krw:,}원) 대비 우리 권장가({lead_rec:,}원) 및 원가·수수료 부담이 높아 "
                    f"최저가 맞대응 시 순이익 {margin_text}으로 판매 경쟁력이 없습니다."
                )

        return MarketBenchmarkReport(
            query=query,
            verdict=overall_verdict,
            verdict_label=_VERDICT_LABELS[overall_verdict],
            reason=reason,
            data_source=data_source,
            naver=naver_bench,
            coupang=coupang_bench,
        )
