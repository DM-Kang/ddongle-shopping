"""End-to-end orchestration from Chinese sourcing URL to review-ready CanonicalProduct."""

from __future__ import annotations

from typing import Any

from services.compliance.guardrails import ComplianceEngine
from services.localization.image_pipeline import ImageLocalizationPipeline
from services.localization.text import TextLocalizer
from services.marketplaces.base import CategoryMatcher, ProductNoticeBuilder
from services.pricing.benchmark import MarketBenchmarkService
from services.pricing.calculator import PricingCalculator
from services.sourcing.connectors import ChinaSourcingService
from services.sourcing.demand import DemandAnalyzer
from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    CanonicalProduct,
    ChinaPlatform,
    ComplianceStatus,
    MarketplaceType,
    ReviewStatus,
    SourcingCandidate,
    new_id,
)
from shared.storage import ProductRepository


class SourcingPipelineOrchestrator:
    """Runs sourcing -> compliance -> pricing -> localization -> marketplace mapping."""

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo or ProductRepository(settings=self.settings)
        self.sourcing = ChinaSourcingService(settings=self.settings, repo=self.repo)
        self.demand = DemandAnalyzer(settings=self.settings)
        self.compliance = ComplianceEngine(settings=self.settings)
        self.pricing = PricingCalculator(settings=self.settings)
        self.benchmark = MarketBenchmarkService(settings=self.settings)
        self.text_localizer = TextLocalizer(settings=self.settings)
        self.image_pipeline = ImageLocalizationPipeline(settings=self.settings)

    def process_candidate(
        self,
        candidate: SourcingCandidate,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
        target_margin_rate: float = 0.30,
        target_markets: list[MarketplaceType] | None = None,
        detail_theme: str | None = None,
        deduplicate: bool = True,
    ) -> CanonicalProduct:
        """Transform a SourcingCandidate into a review-gated CanonicalProduct."""
        markets = target_markets or [MarketplaceType.NAVER, MarketplaceType.COUPANG]
        self.repo.save_candidate(candidate)

        existing_product = (
            self.repo.find_product_by_source(candidate.platform.value, candidate.source_item_id)
            if deduplicate
            else None
        )
        product_id = existing_product.product_id if existing_product else new_id("prd")

        compliance_report = self.compliance.evaluate(candidate, business_model=business_model)
        pricing_by_market = {
            market.value: self.pricing.calculate(
                candidate=candidate,
                marketplace=market,
                business_model=business_model,
                target_margin_rate=target_margin_rate,
            )
            for market in markets
        }

        primary_pricing = pricing_by_market.get(MarketplaceType.NAVER.value) or next(
            iter(pricing_by_market.values())
        )
        naver_title, coupang_title, selling_points, normalized_options = self.text_localizer.localize(
            candidate=candidate,
            purified_title=compliance_report.purified_text or candidate.raw_title,
            option_prices_krw=primary_pricing.option_prices_krw,
        )

        studio_cfg = self.repo.get_studio_settings()
        chosen_theme = detail_theme
        if not chosen_theme:
            if studio_cfg.default_detail_theme and studio_cfg.default_detail_theme != "auto":
                chosen_theme = studio_cfg.default_detail_theme
            elif existing_product:
                chosen_theme = existing_product.localization.detail_theme

        localized_content = self.image_pipeline.build_localized_content(
            product_id=product_id,
            candidate=candidate,
            naver_title=naver_title,
            coupang_title=coupang_title,
            selling_points=selling_points,
            options=normalized_options,
            business_model=business_model,
            compliance=compliance_report,
            theme=chosen_theme,
            use_llm=studio_cfg.use_llm_copy,
            clean_ocr=studio_cfg.auto_clean_ocr,
            brand_name=studio_cfg.brand_name,
            brand_en=studio_cfg.brand_en,
        )

        matched_categories = {
            market.value: CategoryMatcher.match(
                market,
                f"{naver_title} {candidate.category_hint}",
            )
            for market in markets
        }

        review_status = (
            ReviewStatus.REJECTED
            if compliance_report.status == ComplianceStatus.BLOCK
            else ReviewStatus.PENDING_REVIEW
        )

        benchmark_report = self.benchmark.evaluate(
            naver_title=naver_title,
            pricing_by_market=pricing_by_market,
            compliance=compliance_report,
            category_hint=candidate.category_hint,
            coupang_partners_access_key=(
                studio_cfg.coupang_partners_access_key or self.settings.coupang_partners_access_key
            ),
            coupang_partners_secret_key=(
                studio_cfg.coupang_partners_secret_key or self.settings.coupang_partners_secret_key
            ),
        )

        product = CanonicalProduct(
            product_id=product_id,
            candidate=candidate,
            business_model=business_model,
            compliance=compliance_report,
            pricing_by_market=pricing_by_market,
            market_benchmark=benchmark_report,
            localization=localized_content,
            matched_categories=matched_categories,
            review_status=review_status,
            reviewer_note=(
                "컴플라이언스 차단으로 자동 반려됨"
                if review_status == ReviewStatus.REJECTED
                else ""
            ),
        )
        product.product_notice = ProductNoticeBuilder.build(product)
        self.repo.save_product(product)
        return product

    def process_url(
        self,
        source_url: str,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
        target_margin_rate: float = 0.30,
        target_markets: list[MarketplaceType] | None = None,
        overrides: dict[str, Any] | None = None,
        detail_theme: str | None = None,
    ) -> CanonicalProduct:
        """Collect product metadata from a Chinese URL and run the full pipeline."""
        candidate = self.sourcing.fetch_by_url(source_url, overrides=overrides)
        return self.process_candidate(
            candidate=candidate,
            business_model=business_model,
            target_margin_rate=target_margin_rate,
            target_markets=target_markets,
            detail_theme=detail_theme,
        )

    def auto_source(
        self,
        keywords: list[str] | None = None,
        platforms: list[ChinaPlatform] | None = None,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
        target_margin_rate: float = 0.30,
        target_markets: list[MarketplaceType] | None = None,
        max_items: int = 3,
        min_seller_score: float = 60.0,
        min_price_krw: int = 0,
        allow_duplicates: bool = False,
    ) -> dict[str, Any]:
        """Automatically discover trending keywords, fetch China suppliers, and queue products."""
        seed_keywords = [k.strip() for k in (keywords or []) if k.strip()]
        if not seed_keywords:
            seed_keywords = self.demand.default_seed_keywords()

        keyword_metrics = self.demand.analyze_keywords(seed_keywords)
        existing_keys = {
            (p.candidate.platform.value, p.candidate.source_item_id)
            for p in self.repo.list_products()
        }

        seen_in_run: set[tuple[str, str]] = set()
        processed: list[CanonicalProduct] = []
        skipped_duplicates = 0
        filtered_low_score = 0
        filtered_low_price = 0

        for metric in keyword_metrics:
            if len(processed) >= max_items:
                break
            candidates = self.sourcing.search_candidates(
                keyword=metric.keyword,
                platforms=platforms,
                limit=max_items,
            )
            for cand in candidates:
                if len(processed) >= max_items:
                    break
                dedup_key = (cand.platform.value, cand.source_item_id)
                if dedup_key in seen_in_run:
                    continue
                seen_in_run.add(dedup_key)

                if not allow_duplicates and dedup_key in existing_keys:
                    skipped_duplicates += 1
                    continue
                if cand.seller.score < min_seller_score:
                    filtered_low_score += 1
                    continue
                if min_price_krw > 0:
                    est_pricing = self.pricing.calculate(
                        candidate=cand,
                        marketplace=MarketplaceType.NAVER,
                        business_model=business_model,
                        target_margin_rate=target_margin_rate,
                    )
                    if est_pricing.recommended_price_krw < min_price_krw:
                        filtered_low_price += 1
                        continue

                product = self.process_candidate(
                    candidate=cand,
                    business_model=business_model,
                    target_margin_rate=target_margin_rate,
                    target_markets=target_markets,
                )
                existing_keys.add(dedup_key)
                processed.append(product)

        blocked_count = sum(
            1 for p in processed if p.compliance.status == ComplianceStatus.BLOCK
        )
        _, _, _, live_1688_ready = self.sourcing._resolve_1688_credentials()
        return {
            "source_mode": "live_1688_api" if live_1688_ready else "sample_catalog",
            "keyword_metrics": [m.model_dump(mode="json") for m in keyword_metrics],
            "processed_products": [p.model_dump(mode="json") for p in processed],
            "processed_count": len(processed),
            "skipped_duplicates": skipped_duplicates,
            "filtered_low_score": filtered_low_score,
            "filtered_low_price": filtered_low_price,
            "blocked_count": blocked_count,
        }
