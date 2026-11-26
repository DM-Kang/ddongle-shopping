"""Competitor lowest-price lookup (Naver Shopping & Coupang) and sellability verdict engine."""

from __future__ import annotations

from html import unescape
import re
from statistics import median
from urllib.parse import quote_plus

import httpx

from services.sourcing.demand import _BASELINE_KEYWORDS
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

_NAVER_SHOPPING_SEARCH_URL = "https://openapi.naver.com/v1/search/shop.json"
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
}
_VERDICT_PRIORITY = {
    SellabilityVerdict.RECOMMENDED: 2,
    SellabilityVerdict.CAUTION: 1,
    SellabilityVerdict.NOT_RECOMMENDED: 0,
}


class MarketBenchmarkService:
    """Benchmarks recommended selling prices against Naver SmartStore and Coupang lowest prices."""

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
    def _strip_tags(text: str) -> str:
        return unescape(re.sub(r"<[^>]+>", "", text or "")).strip()

    @staticmethod
    def _filter_outlier_listings(listings: list[dict]) -> list[dict]:
        """Remove cheap spare-part/accessory outliers (<25% of median) when enough items exist."""
        valid = [item for item in listings if int(item.get("price_krw") or 0) > 0]
        if len(valid) < 4:
            return sorted(valid, key=lambda item: item["price_krw"])
        med = median(item["price_krw"] for item in valid)
        floor_price = med * 0.25
        filtered = [item for item in valid if item["price_krw"] >= floor_price]
        return sorted(filtered or valid, key=lambda item: item["price_krw"])

    def fetch_naver_shopping_listings(
        self,
        query: str,
        client_id: str,
        client_secret: str,
    ) -> list[dict]:
        """Fetch comparable listings from official Naver Developers Shopping Search API."""
        if not client_id or not client_secret or not query.strip():
            return []
        headers = {
            "X-Naver-Client-Id": client_id.strip(),
            "X-Naver-Client-Secret": client_secret.strip(),
        }
        with httpx.Client(timeout=6.0) as client:
            resp = client.get(
                _NAVER_SHOPPING_SEARCH_URL,
                headers=headers,
                params={"query": query, "display": 25, "sort": "sim"},
            )
            resp.raise_for_status()
            payload = resp.json()

        raw_items = payload.get("items") or []
        parsed: list[dict] = []
        for item in raw_items:
            try:
                price_krw = int(item.get("lprice") or 0)
            except (TypeError, ValueError):
                continue
            if price_krw <= 0:
                continue
            parsed.append(
                {
                    "title": self._strip_tags(str(item.get("title") or "")),
                    "mall_name": str(item.get("mallName") or "").strip(),
                    "price_krw": price_krw,
                    "url": str(item.get("link") or "").strip(),
                }
            )
        return self._filter_outlier_listings(parsed)

    @staticmethod
    def _round_100(price_krw: float) -> int:
        return max(1000, int(round(price_krw / 100.0)) * 100)

    def _estimate_lowest_prices(
        self,
        query: str,
        naver_pricing: PricingBreakdown,
        coupang_pricing: PricingBreakdown,
    ) -> tuple[int, int]:
        """Deterministic category/baseline market price estimate when live search keys are absent."""
        compact_query = query.replace(" ", "")
        landed = (
            naver_pricing.source_cost_krw
            + naver_pricing.cn_shipping_krw
            + naver_pricing.intl_shipping_krw
            + naver_pricing.customs_duty_krw
            + naver_pricing.vat_krw
        )
        for kw, (_, _, avg_price_krw, _) in _BASELINE_KEYWORDS.items():
            # Require full baseline keyword match and avoid mismatched cheap-basket prices on bulky high-cost items.
            if kw in compact_query and avg_price_krw >= landed * 0.7:
                naver_low = self._round_100(avg_price_krw * 0.92)
                coupang_low = self._round_100(avg_price_krw * 0.96)
                return naver_low, coupang_low

        # Calibrate around landed cost using deterministic hash variation across comparable products.
        seed_bucket = sum(ord(ch) for ch in compact_query) % 5
        factor = [1.22, 1.38, 1.52, 1.65, 1.78][seed_bucket]
        naver_low = self._round_100(landed * factor)
        coupang_low = self._round_100(max(naver_low * 1.04, coupang_pricing.breakeven_price_krw * 1.12))
        return naver_low, coupang_low

    @staticmethod
    def _evaluate_market(
        marketplace: str,
        pricing: PricingBreakdown,
        lowest_price_krw: int,
        median_price_krw: int | None,
        listing_count: int,
        search_url: str,
        sample_listings: list[CompetitorListing],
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
            sample_listings=sample_listings,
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
        naver_search_client_id: str | None = None,
        naver_search_client_secret: str | None = None,
    ) -> MarketBenchmarkReport:
        """Compare our recommended price against Naver & Coupang lowest prices and judge sellability."""
        fallback_pricing = next(iter(pricing_by_market.values()))
        naver_pricing = pricing_by_market.get(MarketplaceType.NAVER.value, fallback_pricing)
        coupang_pricing = pricing_by_market.get(MarketplaceType.COUPANG.value, fallback_pricing)

        query = (query_override or "").strip() or self.build_search_query(naver_title, category_hint)
        encoded_q = quote_plus(query)
        naver_search_url = f"https://search.shopping.naver.com/search/all?query={encoded_q}&sort=price_asc"
        coupang_search_url = f"https://www.coupang.com/np/search?q={encoded_q}&sorter=salePriceAsc"

        client_id = (
            naver_search_client_id
            if naver_search_client_id is not None
            else self.settings.naver_search_client_id
        ).strip()
        client_secret = (
            naver_search_client_secret
            if naver_search_client_secret is not None
            else self.settings.naver_search_client_secret
        ).strip()

        naver_samples: list[CompetitorListing] = []
        coupang_samples: list[CompetitorListing] = []
        naver_median: int | None = None
        coupang_median: int | None = None
        naver_count = 0
        coupang_count = 0
        data_source = "estimated_benchmark"

        if naver_lowest_override_krw or coupang_lowest_override_krw:
            data_source = "manual_override"
            est_naver, est_coupang = self._estimate_lowest_prices(
                query, naver_pricing, coupang_pricing
            )
            naver_lowest = naver_lowest_override_krw or est_naver
            coupang_lowest = coupang_lowest_override_krw or est_coupang
        else:
            live_items: list[dict] = []
            if client_id and client_secret:
                try:
                    live_items = self.fetch_naver_shopping_listings(query, client_id, client_secret)
                except (httpx.HTTPError, ValueError):
                    live_items = []

            if live_items:
                data_source = "naver_shopping_api"
                coupang_items = [
                    it for it in live_items if "쿠팡" in str(it.get("mall_name") or "")
                ]
                naver_items = [
                    it for it in live_items if "쿠팡" not in str(it.get("mall_name") or "")
                ] or live_items

                naver_lowest = naver_items[0]["price_krw"]
                naver_median = int(median(it["price_krw"] for it in naver_items))
                naver_count = len(naver_items)
                naver_samples = [
                    CompetitorListing(
                        marketplace="NAVER",
                        title=it["title"],
                        mall_name=it["mall_name"] or "네이버쇼핑",
                        price_krw=it["price_krw"],
                        url=it["url"],
                    )
                    for it in naver_items[:3]
                ]

                if coupang_items:
                    coupang_lowest = coupang_items[0]["price_krw"]
                    coupang_median = int(median(it["price_krw"] for it in coupang_items))
                    coupang_count = len(coupang_items)
                    coupang_samples = [
                        CompetitorListing(
                            marketplace="COUPANG",
                            title=it["title"],
                            mall_name=it["mall_name"],
                            price_krw=it["price_krw"],
                            url=it["url"],
                        )
                        for it in coupang_items[:3]
                    ]
                else:
                    coupang_lowest = self._round_100(naver_lowest * 1.03)
            else:
                naver_lowest, coupang_lowest = self._estimate_lowest_prices(
                    query, naver_pricing, coupang_pricing
                )

        naver_bench = self._evaluate_market(
            marketplace="NAVER",
            pricing=naver_pricing,
            lowest_price_krw=naver_lowest,
            median_price_krw=naver_median,
            listing_count=naver_count,
            search_url=naver_search_url,
            sample_listings=naver_samples,
        )
        coupang_bench = self._evaluate_market(
            marketplace="COUPANG",
            pricing=coupang_pricing,
            lowest_price_krw=coupang_lowest,
            median_price_krw=coupang_median,
            listing_count=coupang_count,
            search_url=coupang_search_url,
            sample_listings=coupang_samples,
        )

        if compliance.status == ComplianceStatus.BLOCK:
            overall_verdict = SellabilityVerdict.NOT_RECOMMENDED
            reason = (
                "컴플라이언스 차단(BLOCK) 상품으로 국내 마켓 등록 및 판매가 불가합니다."
            )
        else:
            if _VERDICT_PRIORITY[naver_bench.verdict] >= _VERDICT_PRIORITY[coupang_bench.verdict]:
                overall_verdict = naver_bench.verdict
                lead_market = "네이버"
                lead_bench = naver_bench
                lead_rec = naver_pricing.recommended_price_krw
            else:
                overall_verdict = coupang_bench.verdict
                lead_market = "쿠팡"
                lead_bench = coupang_bench
                lead_rec = coupang_pricing.recommended_price_krw

            gap_pct_text = f"{lead_bench.price_gap_pct * 100:+.1f}%"
            margin_text = f"{lead_bench.margin_at_lowest_krw:,}원 ({lead_bench.margin_rate_at_lowest * 100:.1f}%)"
            if overall_verdict == SellabilityVerdict.RECOMMENDED:
                reason = (
                    f"{lead_market} 최저가 {lead_bench.lowest_price_krw:,}원 대비 권장가 {lead_rec:,}원({gap_pct_text})으로 가격 경쟁력이 있으며, "
                    f"최저가 맞대응 시에도 순이익 {margin_text} 확보가 가능합니다."
                )
            elif overall_verdict == SellabilityVerdict.CAUTION:
                reason = (
                    f"{lead_market} 최저가 {lead_bench.lowest_price_krw:,}원 대비 권장가 {lead_rec:,}원({gap_pct_text})으로 다소 높습니다. "
                    f"최저가 수준으로 낮출 경우 순이익은 {margin_text}이므로 상세페이지 차별화 또는 옵션 구성 전략이 필요합니다."
                )
            else:
                reason = (
                    f"네이버 최저가 {naver_bench.lowest_price_krw:,}원 / 쿠팡 최저가 {coupang_bench.lowest_price_krw:,}원 대비 원가·수수료 부담이 높아 "
                    f"최저가 대응 시 순이익 {margin_text} 수준으로 가격 경쟁력이 부족합니다."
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
