"""End-to-end orchestration from Chinese sourcing URL to review-ready CanonicalProduct."""

from __future__ import annotations

from typing import Any

from services.compliance.guardrails import ComplianceEngine
from services.localization.image_pipeline import ImageLocalizationPipeline
from services.localization.text import TextLocalizer
from services.marketplaces.base import CategoryMatcher, ProductNoticeBuilder
from services.pricing.calculator import PricingCalculator
from services.sourcing.connectors import ChinaSourcingService
from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    CanonicalProduct,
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
        self.sourcing = ChinaSourcingService(settings=self.settings)
        self.compliance = ComplianceEngine(settings=self.settings)
        self.pricing = PricingCalculator(settings=self.settings)
        self.text_localizer = TextLocalizer(settings=self.settings)
        self.image_pipeline = ImageLocalizationPipeline(settings=self.settings)

    def process_candidate(
        self,
        candidate: SourcingCandidate,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
        target_margin_rate: float = 0.30,
        target_markets: list[MarketplaceType] | None = None,
    ) -> CanonicalProduct:
        """Transform a SourcingCandidate into a review-gated CanonicalProduct."""
        markets = target_markets or [MarketplaceType.NAVER, MarketplaceType.COUPANG]
        self.repo.save_candidate(candidate)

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

        product_id = new_id("prd")
        localized_content = self.image_pipeline.build_localized_content(
            product_id=product_id,
            candidate=candidate,
            naver_title=naver_title,
            coupang_title=coupang_title,
            selling_points=selling_points,
            options=normalized_options,
            business_model=business_model,
            compliance=compliance_report,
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

        product = CanonicalProduct(
            product_id=product_id,
            candidate=candidate,
            business_model=business_model,
            compliance=compliance_report,
            pricing_by_market=pricing_by_market,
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
    ) -> CanonicalProduct:
        """Collect product metadata from a Chinese URL and run the full pipeline."""
        candidate = self.sourcing.fetch_by_url(source_url, overrides=overrides)
        return self.process_candidate(
            candidate=candidate,
            business_model=business_model,
            target_margin_rate=target_margin_rate,
            target_markets=target_markets,
        )
