"""Canonical domain schemas shared across sourcing, compliance, pricing, localization, and marketplaces."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    """Return current UTC timestamp."""
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    """Generate a prefixed short UUID identifier."""
    return f"{prefix}_{uuid4().hex[:12]}"


class ChinaPlatform(str, Enum):
    """Supported Chinese sourcing marketplaces."""

    ALI_1688 = "1688"
    TAOBAO = "taobao"
    TMALL = "tmall"
    ALIEXPRESS = "aliexpress"
    PINDUODUO = "pinduoduo"


class BusinessModel(str, Enum):
    """Import and fulfillment model affecting customs and KC compliance."""

    BUYING_AGENCY = "buying_agency"
    BULK_IMPORT = "bulk_import"


class ComplianceStatus(str, Enum):
    """Outcome of automated legal/platform risk checks."""

    PASS = "PASS"
    REVIEW = "REVIEW"
    BLOCK = "BLOCK"


class ReviewStatus(str, Enum):
    """Human-in-the-loop approval state before marketplace publishing."""

    DRAFT = "DRAFT"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class MarketplaceType(str, Enum):
    """Supported Korean sales channels."""

    NAVER = "NAVER"
    COUPANG = "COUPANG"


class ListingStatus(str, Enum):
    """Marketplace listing synchronization state."""

    PENDING = "PENDING"
    SYNCED = "SYNCED"
    FAILED = "FAILED"
    OUT_OF_STOCK = "OUT_OF_STOCK"


class DomesticKeywordMetric(BaseModel):
    """Korean market keyword demand and competition signal."""

    keyword: str
    monthly_search_volume: int = Field(ge=0)
    competing_products: int = Field(ge=0)
    avg_price_krw: int = Field(default=0, ge=0)
    trend_growth_pct: float = 0.0
    competition_ratio: float = 0.0
    opportunity_score: float = 0.0
    source: str = "heuristic"


class SellerReliability(BaseModel):
    """Supplier trustworthiness breakdown from a Chinese platform."""

    seller_name: str
    years_active: float = 1.0
    repeat_purchase_rate: float = Field(default=0.2, ge=0.0, le=1.0)
    ship_48h_rate: float = Field(default=0.9, ge=0.0, le=1.0)
    rating: float = Field(default=4.7, ge=0.0, le=5.0)
    score: float = Field(default=0.0, ge=0.0, le=100.0)
    grade: str = "B"


class SourceOption(BaseModel):
    """Raw SKU option from a Chinese supplier."""

    sku_id: str
    raw_name: str
    price_cny: float = Field(gt=0)
    stock: int = Field(default=100, ge=0)
    image_url: str = ""


class SourcingCandidate(BaseModel):
    """Normalized product candidate collected from a Chinese marketplace."""

    candidate_id: str = Field(default_factory=lambda: new_id("src"))
    platform: ChinaPlatform
    source_item_id: str
    source_url: str
    raw_title: str
    raw_description: str = ""
    category_hint: str = ""
    base_price_cny: float = Field(gt=0)
    domestic_shipping_cny: float = Field(default=0.0, ge=0)
    actual_weight_kg: float = Field(default=0.5, gt=0)
    dimensions_cm: tuple[float, float, float] = (20.0, 15.0, 10.0)
    image_urls: list[str] = Field(default_factory=list)
    video_url: str = ""
    ocr_texts: list[str] = Field(default_factory=list)
    options: list[SourceOption] = Field(default_factory=list)
    seller: SellerReliability
    is_sample: bool = False
    source_search_url: str = ""
    raw_snapshot: dict[str, Any] = Field(default_factory=dict)
    collected_at: datetime = Field(default_factory=utc_now)


class ComplianceIssue(BaseModel):
    """Single compliance finding (IP, KC, customs, or forbidden word)."""

    category: str  # IP_TRADEMARK | KC_CERT | CUSTOMS | FORBIDDEN_WORD
    severity: ComplianceStatus
    code: str
    matched_term: str
    message: str
    suggestion: str = ""


class ComplianceReport(BaseModel):
    """Aggregated compliance gate result for a product candidate."""

    status: ComplianceStatus
    kc_required: bool = False
    buying_agency_exempt_possible: bool = False
    purified_text: str = ""
    issues: list[ComplianceIssue] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=utc_now)


class PricingBreakdown(BaseModel):
    """Unit economics and recommended KRW selling price breakdown."""

    business_model: BusinessModel
    marketplace: MarketplaceType
    exchange_rate_cny_krw: float
    cny_per_usd: float
    source_cost_krw: int
    cn_shipping_krw: int
    billable_weight_kg: float
    intl_shipping_krw: int
    customs_duty_krw: int
    vat_krw: int
    is_duty_exempt: bool
    marketplace_fee_rate: float
    marketplace_fee_krw: int
    cs_reserve_krw: int
    breakeven_price_krw: int
    recommended_price_krw: int
    estimated_net_profit_krw: int
    estimated_margin_rate: float
    option_prices_krw: dict[str, int] = Field(default_factory=dict)
    option_guardrail_warnings: list[str] = Field(default_factory=list)


class LocalizedOption(BaseModel):
    """Normalized Korean option mapped from a raw Chinese SKU."""

    sku_id: str
    raw_name: str
    korean_name: str
    price_cny: float
    price_krw: int = 0
    stock: int = 0
    in_stock: bool = True


class ImageTranslationPlan(BaseModel):
    """Plan/result for OCR extraction, inpainting, and Korean rendering."""

    source_image_url: str
    output_image_path: str = ""
    detected_texts: list[str] = Field(default_factory=list)
    translated_texts: list[str] = Field(default_factory=list)
    watermark_cleaned: bool = False


class LocalizedContent(BaseModel):
    """Korean SEO titles, normalized options, translated images, and detail page."""

    naver_title: str
    coupang_title: str
    summary_selling_points: list[str] = Field(default_factory=list)
    normalized_options: list[LocalizedOption] = Field(default_factory=list)
    thumbnail_path: str = ""
    image_translations: list[ImageTranslationPlan] = Field(default_factory=list)
    detail_theme: str = "warm_living"
    detail_copy: dict[str, Any] = Field(default_factory=dict)
    detail_section_images: list[str] = Field(default_factory=list)
    detail_preview_html: str = ""
    detail_page_html: str = ""
    detail_page_image_path: str = ""


class SellabilityVerdict(str, Enum):
    """Market competitiveness verdict based on Naver/Coupang lowest prices."""

    RECOMMENDED = "RECOMMENDED"
    CAUTION = "CAUTION"
    NOT_RECOMMENDED = "NOT_RECOMMENDED"
    UNVERIFIED = "UNVERIFIED"


class CompetitorListing(BaseModel):
    """Comparable competitor listing sampled from Korean marketplaces."""

    marketplace: str
    title: str
    mall_name: str = ""
    price_krw: int
    url: str = ""


class MarketplaceBenchmark(BaseModel):
    """Lowest/median market price comparison and margin simulation for a marketplace."""

    marketplace: str
    found: bool = True
    lowest_price_krw: int | None = None
    median_price_krw: int | None = None
    listing_count: int = 0
    price_gap_krw: int = 0
    price_gap_pct: float = 0.0
    margin_at_lowest_krw: int = 0
    margin_rate_at_lowest: float = 0.0
    verdict: SellabilityVerdict = SellabilityVerdict.CAUTION
    search_url: str = ""
    sample_listings: list[CompetitorListing] = Field(default_factory=list)


class MarketBenchmarkReport(BaseModel):
    """Combined Naver SmartStore & Coupang benchmark and sellability verdict."""

    query: str
    verdict: SellabilityVerdict
    verdict_label: str
    reason: str
    data_source: str = "estimated_benchmark"  # naver_shopping_api | manual_override | estimated_benchmark
    naver: MarketplaceBenchmark
    coupang: MarketplaceBenchmark
    checked_at: datetime = Field(default_factory=utc_now)


class CanonicalProduct(BaseModel):
    """Single source-of-truth internal product model ready for review and publishing."""

    product_id: str = Field(default_factory=lambda: new_id("prd"))
    candidate: SourcingCandidate
    business_model: BusinessModel = BusinessModel.BUYING_AGENCY
    compliance: ComplianceReport
    pricing_by_market: dict[str, PricingBreakdown] = Field(default_factory=dict)
    market_benchmark: MarketBenchmarkReport | None = None
    localization: LocalizedContent
    matched_categories: dict[str, dict[str, Any]] = Field(default_factory=dict)
    product_notice: dict[str, str] = Field(default_factory=dict)
    review_status: ReviewStatus = ReviewStatus.PENDING_REVIEW
    reviewer_note: str = ""
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class MarketplacePublishResult(BaseModel):
    """Result of publishing or updating a canonical product on a Korean marketplace."""

    listing_id: str = Field(default_factory=lambda: new_id("lst"))
    product_id: str
    marketplace: MarketplaceType
    marketplace_product_id: str = ""
    origin_product_id: str = ""
    action: str = "CREATE"  # CREATE | UPDATE
    category_id: str = ""
    status: ListingStatus
    dry_run: bool = True
    payload: dict[str, Any] = Field(default_factory=dict)
    error_message: str = ""
    synced_at: datetime = Field(default_factory=utc_now)


class SyncCheckResult(BaseModel):
    """Result of checking source URL price/stock changes."""

    product_id: str
    source_url: str
    previous_price_cny: float
    current_price_cny: float
    price_change_pct: float
    in_stock: bool
    action_taken: str  # NONE | MARK_OUT_OF_STOCK | REPRICE_REQUIRED
    checked_at: datetime = Field(default_factory=utc_now)


class PCCCValidationResult(BaseModel):
    """Korean Personal Customs Clearance Code (개인통관고유부호) verification."""

    pccc: str
    recipient_name: str
    valid_format: bool
    verified_with_unipass: bool
    message: str


class DispatchPolicy(str, Enum):
    """Timing policy for sending domestic tracking numbers to Naver/Coupang."""

    IMMEDIATE = "IMMEDIATE"
    AFTER_CUSTOMS_CLEARANCE = "AFTER_CUSTOMS_CLEARANCE"
    AFTER_COURIER_PICKUP = "AFTER_COURIER_PICKUP"


class StudioSettings(BaseModel):
    """Persisted dashboard preferences for detail-page formats, branding, margin, and fulfillment."""

    default_detail_theme: str = "auto"
    brand_name: str = "뚱글셀렉트"
    brand_en: str = ""
    use_llm_copy: bool = True
    auto_clean_ocr: bool = True
    default_target_margin_rate: float = Field(default=0.30, ge=0.05, le=0.70)
    default_business_model: BusinessModel = BusinessModel.BUYING_AGENCY
    default_dispatch_policy: DispatchPolicy = DispatchPolicy.AFTER_COURIER_PICKUP
    max_auto_purchase_cny: float = Field(default=500.0, gt=0)
    default_as_phone: str = "010-0000-0000"
    default_return_fee_krw: int = Field(default=5000, ge=0)
    default_exchange_fee_krw: int = Field(default=10000, ge=0)
    coupang_partners_access_key: str = ""
    coupang_partners_secret_key: str = ""


class FulfillmentStage(str, Enum):
    """End-to-end order-to-delivery state machine stages."""

    NEW = "NEW"
    PCCC_VERIFIED = "PCCC_VERIFIED"
    CHINA_PURCHASED = "CHINA_PURCHASED"
    FORWARDER_SUBMITTED = "FORWARDER_SUBMITTED"
    CUSTOMS_CLEARED = "CUSTOMS_CLEARED"
    AWAITING_COURIER_PICKUP = "AWAITING_COURIER_PICKUP"
    DOMESTIC_DISPATCHED = "DOMESTIC_DISPATCHED"
    HOLD_INVALID_PCCC = "HOLD_INVALID_PCCC"
    HOLD_OUT_OF_STOCK = "HOLD_OUT_OF_STOCK"
    HOLD_NEGATIVE_MARGIN = "HOLD_NEGATIVE_MARGIN"
    HOLD_APPROVAL_REQUIRED = "HOLD_APPROVAL_REQUIRED"
    FAILED = "FAILED"


class FulfillmentEvent(BaseModel):
    """Timestamped audit event along the fulfillment pipeline."""

    stage: str
    message: str
    detail: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=utc_now)


class ChinaPurchaseRecord(BaseModel):
    """Automated supplier purchase record on 1688/Taobao/AliExpress."""

    platform: ChinaPlatform
    source_url: str
    source_item_id: str
    sku_id: str = ""
    china_order_id: str
    paid_cny: float
    cn_courier: str = ""
    cn_tracking_number: str = ""
    warehouse_address: str = ""
    dry_run: bool = True
    purchased_at: datetime = Field(default_factory=utc_now)


class ForwarderShipmentRecord(BaseModel):
    """Freight forwarder (배대지) inbound/outbound dispatch record."""

    forwarder_name: str = "DDONGLE-CN-WAREHOUSE"
    forwarder_order_id: str
    cn_tracking_number: str
    hs_code: str = "392490"
    declared_usd: float
    status: str = "REGISTERED"
    submitted_at: datetime = Field(default_factory=utc_now)


class CustomsClearanceRecord(BaseModel):
    """Korean Customs (Unipass) clearance status."""

    bl_number: str
    pccc: str
    clearance_status: str = "IN_PROGRESS"  # IN_PROGRESS | CLEARED | INSPECTION_HOLD
    customs_office: str = "인천공항세관"
    cleared_at: datetime | None = None


class DomesticTrackingSnapshot(BaseModel):
    """Latest domestic Korean courier tracking checkpoint."""

    courier_code: str
    courier_name: str
    tracking_number: str
    picked_up: bool = False
    delivered: bool = False
    level: int = 0
    status_text: str = "집하 대기"
    location: str = ""
    checked_at: datetime = Field(default_factory=utc_now)


class DomesticDispatchRecord(BaseModel):
    """Domestic Korean courier handover and marketplace invoice sync."""

    courier_code: str  # CJ | HANJIN | LOTTE | EPOST
    courier_name: str
    tracking_number: str
    courier_picked_up: bool = False
    tracking_status: str = "집하 대기"
    marketplace_notified: bool = False
    dispatched_at: datetime | None = None


class OrderRecord(BaseModel):
    """Normalized order collected from a Korean marketplace and tracked to delivery."""

    order_id: str
    marketplace: MarketplaceType
    marketplace_product_id: str
    product_id: str = ""
    sku_id: str = ""
    option_name: str = ""
    buyer_name: str
    recipient_phone: str = "010-0000-0000"
    shipping_address: str = "서울특별시 강남구 테헤란로 123"
    zip_code: str = "06234"
    pccc: str = ""
    quantity: int = Field(default=1, ge=1)
    paid_amount_krw: int = 0
    dispatch_policy: DispatchPolicy = DispatchPolicy.AFTER_COURIER_PICKUP
    fulfillment_status: str = FulfillmentStage.NEW.value
    hold_reason: str = ""
    tracking_number: str = ""
    china_purchase: ChinaPurchaseRecord | None = None
    forwarder: ForwarderShipmentRecord | None = None
    customs: CustomsClearanceRecord | None = None
    domestic_dispatch: DomesticDispatchRecord | None = None
    events: list[FulfillmentEvent] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
