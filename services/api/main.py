"""FastAPI application exposing pipeline, review queue, publishing, OAuth, and sync APIs."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
import httpx
from pydantic import BaseModel, Field

from services.api.pipeline import SourcingPipelineOrchestrator
from services.connections.manager import ConnectionManager
from services.localization.copy_architect import THEME_PRESETS
from services.marketplaces.coupang import CoupangWingAdapter
from services.marketplaces.naver import NaverSmartStoreAdapter
from services.sourcing.connectors import _SAMPLE_ITEM_IDS, build_china_search_url
from services.sourcing.demand import DemandAnalyzer
from services.sync.fulfillment import (
    MarketplaceOrderCollector,
    OrderFulfillmentOrchestrator,
)
from services.sync.monitor import SyncService
from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    ChinaPlatform,
    ComplianceStatus,
    DispatchPolicy,
    MarketplaceType,
    ReviewStatus,
    StudioSettings,
)
from shared.storage import ProductRepository

_DASHBOARD_PATH = Path(__file__).resolve().parents[2] / "dashboard" / "index.html"


class DiscoverRequest(BaseModel):
    """Request body for Korean demand + Chinese sourcing candidate discovery."""

    keywords: list[str] = Field(min_length=1)


class ProcessUrlRequest(BaseModel):
    """Request body for running the automated sourcing-to-localization pipeline."""

    source_url: str
    business_model: BusinessModel = BusinessModel.BUYING_AGENCY
    target_margin_rate: float = Field(default=0.30, ge=0.05, le=0.80)
    target_markets: list[MarketplaceType] = Field(
        default_factory=lambda: [MarketplaceType.NAVER, MarketplaceType.COUPANG]
    )
    raw_title_override: str | None = None
    base_price_cny_override: float | None = Field(default=None, gt=0)


class AutoSourceRequest(BaseModel):
    """Request body for automated keyword-to-product sourcing pipeline."""

    keywords: list[str] = Field(default_factory=list)
    platforms: list[ChinaPlatform] = Field(default_factory=list)
    business_model: BusinessModel = BusinessModel.BUYING_AGENCY
    target_margin_rate: float = Field(default=0.30, ge=0.05, le=0.80)
    target_markets: list[MarketplaceType] = Field(
        default_factory=lambda: [MarketplaceType.NAVER, MarketplaceType.COUPANG]
    )
    max_items: int = Field(default=3, ge=1, le=20)
    min_seller_score: float = Field(default=60.0, ge=0.0, le=100.0)
    min_price_krw: int = Field(default=0, ge=0)
    allow_duplicates: bool = False


class ReviewDecisionRequest(BaseModel):
    """Human-in-the-loop review approval or rejection payload."""

    decision: ReviewStatus
    reviewer_note: str = ""
    naver_title_override: str | None = None
    coupang_title_override: str | None = None
    price_override_krw: int | None = Field(default=None, gt=0)


class PublishRequest(BaseModel):
    """Marketplace publishing request for an approved product."""

    marketplaces: list[MarketplaceType] = Field(
        default_factory=lambda: [MarketplaceType.NAVER, MarketplaceType.COUPANG]
    )
    hidden_test: bool = False


class RegenerateDetailRequest(BaseModel):
    """Regenerate 860px visual detail-page JPG slices for a product."""

    theme: str | None = None
    use_llm: bool = False
    copy_overrides: dict[str, Any] = Field(default_factory=dict)


class UploadedImageItem(BaseModel):
    """Base64-encoded product photo uploaded from the review dashboard."""

    filename: str = "photo.jpg"
    data_base64: str


class ApplyProductImagesRequest(BaseModel):
    """Apply real product photos (uploaded files and/or URLs) and re-render detail slices."""

    uploaded_images: list[UploadedImageItem] = Field(default_factory=list)
    image_urls: list[str] = Field(default_factory=list)
    clean_ocr: bool = False
    theme: str | None = None
    copy_overrides: dict[str, Any] = Field(default_factory=dict)


class BenchmarkRefreshRequest(BaseModel):
    """Re-evaluate Naver SmartStore / Coupang lowest price benchmark and sellability verdict."""

    query_override: str | None = None
    naver_lowest_krw: int | None = Field(default=None, ge=100)
    coupang_lowest_krw: int | None = Field(default=None, ge=100)


class SyncCheckRequest(BaseModel):
    """Source stock/price verification payload."""

    product_id: str
    observed_price_cny: float | None = Field(default=None, gt=0)
    observed_in_stock: bool = True


class PCCCValidateRequest(BaseModel):
    """Personal Customs Clearance Code check payload."""

    pccc: str
    recipient_name: str


class CollectOrderRequest(BaseModel):
    """Collect live paid orders or simulate a buyer checkout for a listed product."""

    marketplace: MarketplaceType = MarketplaceType.NAVER
    marketplace_product_id: str | None = None
    buyer_name: str = "최똥글"
    pccc: str = "P123456789012"
    quantity: int = Field(default=1, ge=1, le=50)
    shipping_address: str = "서울특별시 강남구 테헤란로 152"
    dispatch_policy: DispatchPolicy = DispatchPolicy.AFTER_COURIER_PICKUP
    auto_fulfill: bool = False


class FulfillOrderRequest(BaseModel):
    """Execute China auto-purchase -> forwarder -> customs -> domestic courier dispatch."""

    observed_price_cny: float | None = Field(default=None, gt=0)
    observed_in_stock: bool = True
    force_approve_cap: bool = False
    dispatch_policy: DispatchPolicy | None = None
    simulate_pickup: bool = True


class ForwarderWebhookRequest(BaseModel):
    """Inbound webhook from freight forwarder (배대지) providing Korean courier tracking."""

    order_id: str | None = None
    forwarder_order_id: str | None = None
    courier_code: str = "CJ"
    tracking_number: str
    bl_number: str = ""
    customs_status: str = "CLEARED"
    simulate_pickup: bool = False


class TrackOrderRequest(BaseModel):
    """Trigger domestic courier tracking check and auto-dispatch if picked up."""

    simulate_pickup: bool = True
    simulate_delivered: bool = False


class UpdateOrderPCCCRequest(BaseModel):
    """Update a held order's PCCC and optionally retry fulfillment."""

    pccc: str
    retry_fulfill: bool = True


class SaveConnectionCredentialsRequest(BaseModel):
    """Encrypted credential/session save payload for a marketplace or China platform."""

    auth_mode: str = "api_key"
    credentials: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class TestConnectionRequest(BaseModel):
    """Test connectivity and optionally trigger live token/center sync."""

    live_request: bool = False


class ToggleLiveRequest(BaseModel):
    """Per-platform live execution safety flag."""

    live_enabled: bool


class GlobalModeRequest(BaseModel):
    """Global Dry-Run vs Live safety switch payload."""

    dry_run: bool


def create_app(
    settings: Settings | None = None,
    repo: ProductRepository | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    repository = repo or ProductRepository(settings=cfg)
    connection_manager = ConnectionManager(settings=cfg, repo=repository)
    cfg.dry_run = connection_manager.get_effective_dry_run()
    studio_boot = repository.get_studio_settings()
    cfg.max_auto_purchase_cny = studio_boot.max_auto_purchase_cny
    cfg.default_dispatch_policy = studio_boot.default_dispatch_policy.value
    cfg.default_target_margin_rate = studio_boot.default_target_margin_rate

    orchestrator = SourcingPipelineOrchestrator(settings=cfg, repo=repository)
    demand = DemandAnalyzer(settings=cfg)
    naver_adapter = connection_manager.naver
    coupang_adapter = connection_manager.coupang
    sync_service = SyncService(settings=cfg, repo=repository)
    order_collector = MarketplaceOrderCollector(settings=cfg, repo=repository)
    fulfillment_orchestrator = OrderFulfillmentOrchestrator(settings=cfg, repo=repository)

    application = FastAPI(title="ddongle-shopping API", version="0.1.0")

    @application.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {
            "status": "ok",
            "app": cfg.app_name,
            "db_ok": repository.ping(),
            "dry_run": connection_manager.get_effective_dry_run(),
        }

    @application.get("/", response_class=HTMLResponse)
    def dashboard_home() -> HTMLResponse:
        if _DASHBOARD_PATH.exists():
            return HTMLResponse(content=_DASHBOARD_PATH.read_text(encoding="utf-8"))
        return HTMLResponse("<h1>ddongle-shopping API</h1>")

    @application.get("/api/dashboard/summary")
    def dashboard_summary() -> dict[str, int]:
        return repository.summary_counts()

    @application.post("/api/sourcing/discover")
    def discover_sourcing(req: DiscoverRequest) -> dict[str, Any]:
        metrics = demand.analyze_keywords(req.keywords)
        top_keyword = metrics[0].keyword if metrics else req.keywords[0]
        candidates = orchestrator.sourcing.search_candidates(top_keyword, limit=5)
        return {
            "keyword_metrics": [m.model_dump(mode="json") for m in metrics],
            "candidates": [c.model_dump(mode="json") for c in candidates],
        }

    @application.post("/api/pipeline/process")
    def process_url(req: ProcessUrlRequest) -> dict[str, Any]:
        overrides = {
            "raw_title": req.raw_title_override,
            "base_price_cny": req.base_price_cny_override,
        }
        product = orchestrator.process_url(
            source_url=req.source_url,
            business_model=req.business_model,
            target_margin_rate=req.target_margin_rate,
            target_markets=req.target_markets,
            overrides=overrides,
        )
        return product.model_dump(mode="json")

    @application.post("/api/pipeline/auto-source")
    def auto_source_pipeline(req: AutoSourceRequest) -> dict[str, Any]:
        return orchestrator.auto_source(
            keywords=req.keywords or None,
            platforms=req.platforms or None,
            business_model=req.business_model,
            target_margin_rate=req.target_margin_rate,
            target_markets=req.target_markets,
            max_items=req.max_items,
            min_seller_score=req.min_seller_score,
            min_price_krw=req.min_price_krw,
            allow_duplicates=req.allow_duplicates,
        )

    @application.get("/api/products")
    def list_products(
        review_status: str | None = Query(default=None),
        compliance_status: str | None = Query(default=None),
    ) -> list[dict[str, Any]]:
        items = repository.list_products(
            review_status=review_status,
            compliance_status=compliance_status,
        )
        return [item.model_dump(mode="json") for item in items]

    @application.get("/api/products/{product_id}")
    def get_product(product_id: str) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        return product.model_dump(mode="json")

    @application.delete("/api/products/{product_id}")
    def delete_product(product_id: str) -> dict[str, Any]:
        if not repository.delete_product(product_id):
            raise HTTPException(status_code=404, detail="삭제할 상품을 찾을 수 없습니다.")
        return {"deleted": True, "product_id": product_id}

    @application.post("/api/products/{product_id}/review")
    def review_product(product_id: str, req: ReviewDecisionRequest) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        if (
            req.decision == ReviewStatus.APPROVED
            and product.compliance.status == ComplianceStatus.BLOCK
        ):
            raise HTTPException(
                status_code=400,
                detail="컴플라이언스 차단(BLOCK) 상품은 승인할 수 없습니다.",
            )

        if req.naver_title_override:
            product.localization.naver_title = req.naver_title_override[:50]
        if req.coupang_title_override:
            product.localization.coupang_title = req.coupang_title_override[:80]
        if req.price_override_krw:
            for pricing in product.pricing_by_market.values():
                pricing.recommended_price_krw = req.price_override_krw

        product.review_status = req.decision
        product.reviewer_note = req.reviewer_note
        repository.save_product(product)
        return product.model_dump(mode="json")

    @application.post("/api/products/{product_id}/publish")
    def publish_product(product_id: str, req: PublishRequest) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")

        adapters = {
            MarketplaceType.NAVER: naver_adapter,
            MarketplaceType.COUPANG: coupang_adapter,
        }
        results = []
        for market in req.marketplaces:
            adapter = adapters[market]
            try:
                result = adapter.publish(product, hidden_test=req.hidden_test)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            repository.save_listing(result)
            results.append(result.model_dump(mode="json"))

        return {"product_id": product_id, "listings": results}

    @application.post("/api/products/{product_id}/detail-page/regenerate")
    def regenerate_detail_page(product_id: str, req: RegenerateDetailRequest) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        studio_cfg = repository.get_studio_settings()
        updated = orchestrator.image_pipeline.regenerate_product_detail_page(
            product=product,
            theme=req.theme,
            use_llm=req.use_llm,
            copy_overrides=req.copy_overrides or None,
            brand_name=studio_cfg.brand_name,
            brand_en=studio_cfg.brand_en,
        )
        repository.save_product(updated)
        return updated.model_dump(mode="json")

    @application.post("/api/products/{product_id}/images")
    def apply_product_images(product_id: str, req: ApplyProductImagesRequest) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        studio_cfg = repository.get_studio_settings()
        try:
            updated = orchestrator.image_pipeline.apply_custom_product_images(
                product=product,
                uploaded_images=[item.model_dump() for item in req.uploaded_images],
                image_urls=req.image_urls,
                clean_ocr=req.clean_ocr,
                theme=req.theme,
                copy_overrides=req.copy_overrides or None,
                brand_name=studio_cfg.brand_name,
                brand_en=studio_cfg.brand_en,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        repository.save_product(updated)
        return updated.model_dump(mode="json")

    def _run_product_benchmark(
        product_obj: Any,
        req: BenchmarkRefreshRequest | None = None,
    ) -> Any:
        studio_cfg = repository.get_studio_settings()
        cand = product_obj.candidate
        if cand.source_item_id in _SAMPLE_ITEM_IDS:
            cand.is_sample = True
        if not cand.source_search_url:
            cand.source_search_url = build_china_search_url(cand.platform, cand.raw_title)
        product_obj.market_benchmark = orchestrator.benchmark.evaluate(
            naver_title=product_obj.localization.naver_title,
            pricing_by_market=product_obj.pricing_by_market,
            compliance=product_obj.compliance,
            category_hint=product_obj.candidate.category_hint,
            query_override=req.query_override if req else None,
            naver_lowest_override_krw=req.naver_lowest_krw if req else None,
            coupang_lowest_override_krw=req.coupang_lowest_krw if req else None,
            coupang_partners_access_key=(
                studio_cfg.coupang_partners_access_key or cfg.coupang_partners_access_key
            ),
            coupang_partners_secret_key=(
                studio_cfg.coupang_partners_secret_key or cfg.coupang_partners_secret_key
            ),
        )
        repository.save_product(product_obj)
        return product_obj

    @application.post("/api/products/benchmark-all")
    def benchmark_all_products() -> dict[str, Any]:
        products = repository.list_products()
        updated_items = [_run_product_benchmark(item) for item in products]
        return {
            "updated": len(updated_items),
            "products": [item.model_dump(mode="json") for item in updated_items],
        }

    @application.post("/api/products/{product_id}/benchmark")
    def benchmark_product(
        product_id: str,
        req: BenchmarkRefreshRequest | None = None,
    ) -> dict[str, Any]:
        product = repository.get_product(product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        updated = _run_product_benchmark(product, req=req)
        return updated.model_dump(mode="json")

    @application.get("/api/products/{product_id}/assets/{filename}")
    def get_product_asset(product_id: str, filename: str) -> FileResponse:
        if (
            "/" in product_id
            or "\\" in product_id
            or ".." in product_id
            or "/" in filename
            or "\\" in filename
            or ".." in filename
        ):
            raise HTTPException(status_code=400, detail="잘못된 에셋 경로입니다.")
        assets_root = (cfg.ensure_home_dirs() / "assets" / product_id).resolve()
        target = (assets_root / filename).resolve()
        if not str(target).startswith(str(assets_root)) or not target.is_file():
            raise HTTPException(status_code=404, detail="상세 이미지 파일을 찾을 수 없습니다.")
        return FileResponse(target)

    @application.get("/api/listings")
    def list_listings(product_id: str | None = Query(default=None)) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in repository.list_listings(product_id)]

    @application.post("/api/sync/check")
    def run_sync_check(req: SyncCheckRequest) -> dict[str, Any]:
        product = repository.get_product(req.product_id)
        if not product:
            raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다.")
        res = sync_service.check_source_change(
            product=product,
            observed_price_cny=req.observed_price_cny,
            observed_in_stock=req.observed_in_stock,
        )
        return res.model_dump(mode="json")

    @application.post("/api/sync/pccc/validate")
    def validate_pccc(req: PCCCValidateRequest) -> dict[str, Any]:
        res = sync_service.validate_pccc(req.pccc, req.recipient_name)
        return res.model_dump(mode="json")

    @application.get("/api/orders")
    def list_orders() -> list[dict[str, Any]]:
        return [o.model_dump(mode="json") for o in repository.list_orders()]

    @application.post("/api/orders/collect")
    def collect_orders(req: CollectOrderRequest) -> dict[str, Any]:
        try:
            orders = order_collector.collect_orders(
                marketplace=req.marketplace,
                simulated_order={
                    "marketplace": req.marketplace.value,
                    "marketplace_product_id": req.marketplace_product_id,
                    "buyer_name": req.buyer_name,
                    "pccc": req.pccc,
                    "quantity": req.quantity,
                    "shipping_address": req.shipping_address,
                    "dispatch_policy": req.dispatch_policy.value,
                },
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if req.auto_fulfill:
            orders = [
                fulfillment_orchestrator.fulfill_order(o.order_id)
                for o in orders
            ]
        return {"orders": [o.model_dump(mode="json") for o in orders]}

    @application.post("/api/orders/{order_id}/fulfill")
    def fulfill_order(order_id: str, req: FulfillOrderRequest) -> dict[str, Any]:
        try:
            order = fulfillment_orchestrator.fulfill_order(
                order_id=order_id,
                observed_price_cny=req.observed_price_cny,
                observed_in_stock=req.observed_in_stock,
                force_approve_cap=req.force_approve_cap,
                dispatch_policy=req.dispatch_policy,
                simulate_pickup=req.simulate_pickup,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return order.model_dump(mode="json")

    @application.post("/api/orders/{order_id}/track")
    def track_order_and_dispatch(order_id: str, req: TrackOrderRequest) -> dict[str, Any]:
        try:
            order, snap = fulfillment_orchestrator.check_tracking_and_dispatch(
                order_id=order_id,
                simulate_pickup=req.simulate_pickup,
                simulate_delivered=req.simulate_delivered,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {
            "order": order.model_dump(mode="json"),
            "tracking": snap.model_dump(mode="json"),
        }

    @application.post("/api/webhooks/forwarder")
    def forwarder_webhook(
        req: ForwarderWebhookRequest,
        x_forwarder_secret: str = Header(default=""),
    ) -> dict[str, Any]:
        expected = cfg.forwarder_webhook_secret
        if expected and x_forwarder_secret != expected:
            raise HTTPException(status_code=401, detail="배대지 웹훅 시크릿이 일치하지 않습니다.")
        try:
            order = fulfillment_orchestrator.receive_forwarder_webhook(
                order_id=req.order_id,
                forwarder_order_id=req.forwarder_order_id,
                courier_code=req.courier_code,
                tracking_number=req.tracking_number,
                bl_number=req.bl_number,
                customs_status=req.customs_status,
                simulate_pickup=req.simulate_pickup,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return order.model_dump(mode="json")

    @application.patch("/api/orders/{order_id}/pccc")
    def update_order_pccc(order_id: str, req: UpdateOrderPCCCRequest) -> dict[str, Any]:
        order = repository.get_order(order_id)
        if not order:
            raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다.")
        order.pccc = req.pccc.strip().upper()
        repository.save_order(order)
        if req.retry_fulfill:
            order = fulfillment_orchestrator.fulfill_order(order_id=order_id)
        return order.model_dump(mode="json")

    @application.get("/auth/naver/start")
    def naver_oauth_start(seller_id: str = Query(default="default")) -> RedirectResponse:
        redirect_url, _ = naver_adapter.build_oauth_start_url(seller_id=seller_id)
        return RedirectResponse(url=redirect_url, status_code=307)

    @application.get("/auth/naver/callback")
    def naver_oauth_callback(code: str, state: str) -> dict[str, str]:
        token_info = naver_adapter.exchange_code_for_token(code=code, state=state)
        repository.upsert_platform_connection(
            platform="NAVER",
            auth_mode="oauth2",
            status="CONNECTED",
            metadata={"seller_id": token_info["seller_id"]},
            expires_at=token_info["expires_at"],
        )
        return {"status": "connected", "seller_id": token_info["seller_id"]}

    @application.get("/api/connections")
    def list_connections() -> dict[str, Any]:
        return connection_manager.list_connections()

    @application.get("/api/connections/egress-ip")
    def get_egress_ip() -> dict[str, str]:
        return connection_manager.get_public_egress_ip()

    @application.post("/api/connections/{platform}/credentials")
    def save_connection_credentials(
        platform: str,
        req: SaveConnectionCredentialsRequest,
    ) -> dict[str, Any]:
        try:
            return connection_manager.save_credentials(
                platform=platform,
                auth_mode=req.auth_mode,
                credentials=req.credentials,
                metadata=req.metadata,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/connections/{platform}/test")
    def test_connection(platform: str, req: TestConnectionRequest) -> dict[str, Any]:
        try:
            return connection_manager.test_connection(
                platform=platform,
                live_request=req.live_request,
            )
        except (ValueError, httpx.HTTPError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/connections/{platform}/toggle-live")
    def toggle_platform_live(platform: str, req: ToggleLiveRequest) -> dict[str, Any]:
        try:
            return connection_manager.toggle_platform_live(
                platform=platform,
                live_enabled=req.live_enabled,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/settings/mode")
    def set_global_mode(req: GlobalModeRequest) -> dict[str, Any]:
        try:
            return connection_manager.set_global_dry_run(req.dry_run)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/settings/studio")
    def get_studio_settings() -> dict[str, Any]:
        return repository.get_studio_settings().model_dump(mode="json")

    @application.post("/api/settings/studio")
    def save_studio_settings(req: StudioSettings) -> dict[str, Any]:
        if req.default_detail_theme != "auto" and req.default_detail_theme not in THEME_PRESETS:
            raise HTTPException(status_code=400, detail=f"지원하지 않는 상세페이지 포맷입니다: {req.default_detail_theme}")
        saved = repository.save_studio_settings(req)
        cfg.max_auto_purchase_cny = saved.max_auto_purchase_cny
        cfg.default_dispatch_policy = saved.default_dispatch_policy.value
        cfg.default_target_margin_rate = saved.default_target_margin_rate
        return saved.model_dump(mode="json")

    @application.get("/api/detail-formats")
    def list_detail_formats() -> dict[str, Any]:
        studio = repository.get_studio_settings()
        formats = []
        for key, meta in THEME_PRESETS.items():
            formats.append(
                {
                    "key": key,
                    "label": meta["label"],
                    "recommended_for": meta.get("recommended_for", "범용"),
                    "summary": meta.get("summary", ""),
                    "brand_en": meta["brand_en"],
                    "palette": [
                        meta["bg_primary"],
                        meta["bg_warm"],
                        meta["bg_dark"],
                        meta["accent"],
                        meta["promo"],
                    ],
                }
            )
        return {
            "default_theme": studio.default_detail_theme,
            "formats": formats,
        }

    @application.get("/api/detail-formats/{theme}/preview", response_class=HTMLResponse)
    def preview_detail_format(theme: str) -> HTMLResponse:
        if theme not in THEME_PRESETS:
            raise HTTPException(status_code=404, detail=f"포맷을 찾을 수 없습니다: {theme}")
        studio = repository.get_studio_settings()
        html = orchestrator.image_pipeline.detail_renderer.render_sample_preview_html(
            theme_key=theme,
            brand_name=studio.brand_name,
            brand_en=studio.brand_en,
        )
        return HTMLResponse(content=html)

    @application.get("/auth/china/{platform}/start")
    def china_oauth_start(platform: str, request: Request) -> RedirectResponse:
        redirect_uri = str(request.url_for("china_oauth_callback", platform=platform.lower()))
        try:
            auth_url, _ = connection_manager.build_china_oauth_start_url(platform, redirect_uri)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return RedirectResponse(url=auth_url, status_code=307)

    @application.get("/auth/china/{platform}/callback", name="china_oauth_callback")
    def china_oauth_callback(platform: str, code: str, state: str) -> dict[str, Any]:
        try:
            conn = connection_manager.exchange_china_oauth_code(platform=platform, code=code, state=state)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"status": "connected", "platform": conn["platform"], "expires_at": conn["expires_at"]}

    return application


app = create_app()
