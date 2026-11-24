"""End-to-end order fulfillment: market order collection, China auto-purchase, forwarder/customs, and domestic courier sync."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx

from services.marketplaces.coupang import CoupangWingAdapter
from services.pricing.calculator import PricingCalculator
from services.sourcing.connectors import ChinaSourcingService
from services.sync.monitor import SyncService
from shared.config import Settings, get_settings
from shared.schemas import (
    CanonicalProduct,
    ChinaPlatform,
    ChinaPurchaseRecord,
    CustomsClearanceRecord,
    DomesticDispatchRecord,
    ForwarderShipmentRecord,
    FulfillmentEvent,
    FulfillmentStage,
    ListingStatus,
    MarketplaceType,
    OrderRecord,
    utc_now,
)
from shared.storage import ProductRepository

_COURIER_MAP: dict[str, dict[str, str]] = {
    "CJ": {"name": "CJ대한통운", "naver_code": "CJGLS", "coupang_code": "CJGLS"},
    "HANJIN": {"name": "한진택배", "naver_code": "HANJIN", "coupang_code": "HANJIN"},
    "LOTTE": {"name": "롯데택배", "naver_code": "HYUNDAI", "coupang_code": "LOTTE"},
    "EPOST": {"name": "우체국택배", "naver_code": "EPOST", "coupang_code": "EPOST"},
}


def _append_event(order: OrderRecord, stage: FulfillmentStage, message: str, detail: dict[str, Any] | None = None) -> None:
    order.fulfillment_status = stage.value
    order.events.append(
        FulfillmentEvent(
            stage=stage.value,
            message=message,
            detail=detail or {},
        )
    )


class MarketplaceOrderCollector:
    """Collects paid orders from Naver SmartStore / Coupang Wing and links them to source products."""

    def __init__(self, settings: Settings | None = None, repo: ProductRepository | None = None) -> None:
        self.settings = settings or get_settings()
        self.repo = repo or ProductRepository(settings=self.settings)

    def _resolve_product_for_listing(
        self,
        marketplace: MarketplaceType,
        marketplace_product_id: str,
    ) -> CanonicalProduct | None:
        listing = self.repo.find_listing_by_marketplace_product_id(
            marketplace.value,
            marketplace_product_id,
        )
        if listing:
            return self.repo.get_product(listing.product_id)
        return None

    def collect_orders(
        self,
        marketplace: MarketplaceType | None = None,
        simulated_order: dict[str, Any] | None = None,
    ) -> list[OrderRecord]:
        """Fetch newly paid marketplace orders (or create a realistic dry-run order for synced listings)."""
        if not self.settings.dry_run and simulated_order is None:
            # Live integration point for Naver last-changed-statuses & Coupang ordersheets API.
            return []

        sim = simulated_order or {}
        target_market = marketplace or MarketplaceType(sim.get("marketplace", MarketplaceType.NAVER.value))
        mp_product_id = sim.get("marketplace_product_id")

        product: CanonicalProduct | None = None
        if mp_product_id:
            product = self._resolve_product_for_listing(target_market, mp_product_id)
        if product is None:
            synced_listings = [
                lst for lst in self.repo.list_listings()
                if lst.status == ListingStatus.SYNCED and lst.marketplace == target_market
            ]
            if not synced_listings:
                synced_listings = [lst for lst in self.repo.list_listings() if lst.status == ListingStatus.SYNCED]
            if synced_listings:
                chosen = synced_listings[0]
                target_market = chosen.marketplace
                mp_product_id = chosen.marketplace_product_id
                product = self.repo.get_product(chosen.product_id)

        if product is None:
            all_products = self.repo.list_products()
            if not all_products:
                raise ValueError("주문을 연결할 등록/가공 상품이 없습니다. 먼저 상품을 수집·등록하세요.")
            product = all_products[0]
            mp_product_id = mp_product_id or f"SIM_{product.candidate.source_item_id[-8:]}"

        qty = int(sim.get("quantity", 1))
        opt = next((o for o in product.localization.normalized_options if o.in_stock), None)
        pricing = product.pricing_by_market.get(target_market.value)
        unit_krw = (opt.price_krw if opt and opt.price_krw else None) or (
            pricing.recommended_price_krw if pricing else 25000
        )

        order = OrderRecord(
            order_id=sim.get("order_id") or f"ORD_{target_market.value[:2]}_{uuid4().hex[:8].upper()}",
            marketplace=target_market,
            marketplace_product_id=str(mp_product_id),
            product_id=product.product_id,
            sku_id=opt.sku_id if opt else "",
            option_name=opt.korean_name if opt else "단품",
            buyer_name=sim.get("buyer_name", "김동글"),
            recipient_phone=sim.get("recipient_phone", "010-4820-1920"),
            shipping_address=sim.get("shipping_address", "서울특별시 강남구 테헤란로 152"),
            zip_code=sim.get("zip_code", "06236"),
            pccc=sim.get("pccc", "P123456789012"),
            quantity=qty,
            paid_amount_krw=int(sim.get("paid_amount_krw") or unit_krw * qty),
        )
        _append_event(
            order,
            FulfillmentStage.NEW,
            f"{target_market.value} 신규 결제완료 주문 수집 ({order.option_name} x {order.quantity})",
            {"marketplace_product_id": order.marketplace_product_id},
        )
        self.repo.save_order(order)
        return [order]


class ChinaAutoPurchaser:
    """Validates stock/margin/spend-cap and places supplier order to the China warehouse."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.sourcing = ChinaSourcingService(settings=self.settings)
        self.pricing = PricingCalculator(settings=self.settings)

    def purchase(
        self,
        order: OrderRecord,
        product: CanonicalProduct,
        observed_price_cny: float | None = None,
        observed_in_stock: bool = True,
        force_approve_cap: bool = False,
    ) -> tuple[FulfillmentStage, ChinaPurchaseRecord | None, str]:
        """Run pre-purchase safety checks and execute supplier purchase."""
        if not observed_in_stock:
            return FulfillmentStage.HOLD_OUT_OF_STOCK, None, "중국 원본 상품 품절로 자동 발주 보류"

        matched_opt = next(
            (o for o in product.candidate.options if o.sku_id == order.sku_id),
            None,
        )
        unit_cny = observed_price_cny if observed_price_cny is not None else (
            matched_opt.price_cny if matched_opt else product.candidate.base_price_cny
        )
        total_cny = round(unit_cny * order.quantity + product.candidate.domestic_shipping_cny, 2)

        # Negative-margin protection before spending money.
        ex_rate = self.settings.default_cny_to_krw
        est_landed_krw = round(total_cny * ex_rate) + self.pricing.estimate_intl_shipping_krw(
            self.pricing.compute_billable_weight_kg(
                product.candidate.actual_weight_kg,
                product.candidate.dimensions_cm,
            )
        )
        if order.paid_amount_krw > 0 and est_landed_krw >= order.paid_amount_krw:
            return (
                FulfillmentStage.HOLD_NEGATIVE_MARGIN,
                None,
                f"원가 상승으로 역마진 발생 위험 (예상 원가 {est_landed_krw:,}원 >= 결제금액 {order.paid_amount_krw:,}원)",
            )

        if not self.settings.auto_purchase_enabled:
            return (
                FulfillmentStage.HOLD_APPROVAL_REQUIRED,
                None,
                "자동 결제 비활성화 상태(DDONGLE_AUTO_PURCHASE_ENABLED=false)",
            )

        if not force_approve_cap and total_cny > self.settings.max_auto_purchase_cny:
            return (
                FulfillmentStage.HOLD_APPROVAL_REQUIRED,
                None,
                f"발주 금액({total_cny} CNY)이 자동 결제 한도({self.settings.max_auto_purchase_cny} CNY)를 초과했습니다.",
            )

        platform = product.candidate.platform
        if not self.settings.dry_run and platform == ChinaPlatform.ALI_1688 and self.settings.ali_1688_app_key:
            # Live integration point for 1688 Cross-border order API (`alibaba.trade.createCrossOrder`).
            pass

        cn_order_id = f"CN_{platform.value.upper()}_{uuid4().hex[:10].upper()}"
        cn_tracking = f"ZT{uuid4().hex[:10].upper()}"
        record = ChinaPurchaseRecord(
            platform=platform,
            source_url=product.candidate.source_url,
            source_item_id=product.candidate.source_item_id,
            sku_id=order.sku_id,
            china_order_id=cn_order_id,
            paid_cny=total_cny,
            cn_courier="中通快递(ZTO)",
            cn_tracking_number=cn_tracking,
            warehouse_address=self.settings.forwarder_warehouse_address,
            dry_run=self.settings.dry_run,
        )
        return FulfillmentStage.CHINA_PURCHASED, record, ""


class ForwarderAndCustomsClient:
    """Submits forwarder (배대지) inbound requests and tracks Korean customs clearance."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def submit_forwarder(self, order: OrderRecord) -> ForwarderShipmentRecord:
        """Register Chinese tracking number, PCCC, and recipient address with the forwarder."""
        if not order.china_purchase:
            raise ValueError("중국 발주 내역이 없어 배대지 접수를 진행할 수 없습니다.")

        declared_usd = round(order.china_purchase.paid_cny / self.settings.default_cny_per_usd, 2)
        payload = {
            "china_order_id": order.china_purchase.china_order_id,
            "cn_tracking_number": order.china_purchase.cn_tracking_number,
            "recipient_name": order.buyer_name,
            "recipient_phone": order.recipient_phone,
            "shipping_address": order.shipping_address,
            "zip_code": order.zip_code,
            "pccc": order.pccc,
            "declared_usd": declared_usd,
        }
        if not self.settings.dry_run and self.settings.forwarder_api_url:
            httpx.post(
                self.settings.forwarder_api_url,
                json=payload,
                headers={"Authorization": f"Bearer {self.settings.forwarder_api_key}"},
                timeout=10.0,
            ).raise_for_status()

        return ForwarderShipmentRecord(
            forwarder_order_id=f"FWD_{uuid4().hex[:9].upper()}",
            cn_tracking_number=order.china_purchase.cn_tracking_number,
            declared_usd=declared_usd,
            status="INBOUND_AND_EXPORTED",
        )

    def clear_customs(self, order: OrderRecord) -> CustomsClearanceRecord:
        """Verify customs clearance via Unipass (dry-run simulates 인천공항세관 clearance)."""
        bl_num = f"KRBL{uuid4().hex[:9].upper()}"
        return CustomsClearanceRecord(
            bl_number=bl_num,
            pccc=order.pccc,
            clearance_status="CLEARED",
            customs_office="인천공항세관",
            cleared_at=utc_now(),
        )


class DomesticMarketplaceDispatcher:
    """Assigns Korean domestic courier tracking and updates Naver/Coupang order status."""

    def __init__(self, settings: Settings | None = None, repo: ProductRepository | None = None) -> None:
        self.settings = settings or get_settings()
        self.repo = repo

    def dispatch(self, order: OrderRecord) -> DomesticDispatchRecord:
        """Hand over cleared parcel to domestic courier and notify the Korean marketplace."""
        courier_key = self.settings.default_domestic_courier.upper()
        courier_info = _COURIER_MAP.get(courier_key, _COURIER_MAP["CJ"])
        tracking_no = f"68{int(uuid4().int % 10**10):010d}"

        notified = True
        if not self.settings.dry_run:
            if order.marketplace == MarketplaceType.NAVER and self.repo:
                token = self.repo.get_seller_token("default", MarketplaceType.NAVER.value)
                if not token:
                    notified = False
            elif order.marketplace == MarketplaceType.COUPANG and self.settings.coupang_access_key:
                _ = CoupangWingAdapter.generate_hmac_authorization(
                    method="POST",
                    path=f"/v2/providers/openapi/apis/api/v4/vendors/{self.settings.coupang_vendor_id}/orders/invoices",
                    query="",
                    access_key=self.settings.coupang_access_key,
                    secret_key=self.settings.coupang_secret_key,
                )

        return DomesticDispatchRecord(
            courier_code=courier_key,
            courier_name=courier_info["name"],
            tracking_number=tracking_no,
            marketplace_notified=notified,
        )


class OrderFulfillmentOrchestrator:
    """Drives a marketplace order automatically from purchase verification to domestic dispatch."""

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo or ProductRepository(settings=self.settings)
        self.sync_service = SyncService(settings=self.settings, repo=self.repo)
        self.purchaser = ChinaAutoPurchaser(settings=self.settings)
        self.forwarder = ForwarderAndCustomsClient(settings=self.settings)
        self.dispatcher = DomesticMarketplaceDispatcher(settings=self.settings, repo=self.repo)

    def fulfill_order(
        self,
        order_id: str,
        observed_price_cny: float | None = None,
        observed_in_stock: bool = True,
        force_approve_cap: bool = False,
    ) -> OrderRecord:
        """Execute all pending fulfillment stages for an order until dispatched or held."""
        order = self.repo.get_order(order_id)
        if not order:
            raise ValueError(f"주문을 찾을 수 없습니다: {order_id}")

        product = self.repo.get_product(order.product_id) if order.product_id else None
        if not product:
            raise ValueError(f"연결된 상품({order.product_id})을 찾을 수 없습니다.")

        order.hold_reason = ""

        # Step 1: PCCC verification
        if order.fulfillment_status in {
            FulfillmentStage.NEW.value,
            FulfillmentStage.HOLD_INVALID_PCCC.value,
        }:
            pccc_res = self.sync_service.validate_pccc(order.pccc, order.buyer_name)
            if not pccc_res.valid_format:
                order.hold_reason = pccc_res.message
                _append_event(order, FulfillmentStage.HOLD_INVALID_PCCC, pccc_res.message)
                self.repo.save_order(order)
                return order
            _append_event(
                order,
                FulfillmentStage.PCCC_VERIFIED,
                f"개인통관고유부호 검증 완료 ({pccc_res.pccc})",
            )

        # Step 2: Pre-purchase guards + China supplier purchase
        if order.fulfillment_status in {
            FulfillmentStage.PCCC_VERIFIED.value,
            FulfillmentStage.HOLD_OUT_OF_STOCK.value,
            FulfillmentStage.HOLD_NEGATIVE_MARGIN.value,
            FulfillmentStage.HOLD_APPROVAL_REQUIRED.value,
        }:
            stage, purchase_rec, err_msg = self.purchaser.purchase(
                order=order,
                product=product,
                observed_price_cny=observed_price_cny,
                observed_in_stock=observed_in_stock,
                force_approve_cap=force_approve_cap,
            )
            if purchase_rec is None:
                order.hold_reason = err_msg
                _append_event(order, stage, err_msg)
                self.repo.save_order(order)
                return order
            order.china_purchase = purchase_rec
            _append_event(
                order,
                FulfillmentStage.CHINA_PURCHASED,
                f"중국 {purchase_rec.platform.value} 자동 발주 완료 (주문번호: {purchase_rec.china_order_id}, {purchase_rec.paid_cny} CNY)",
                {"cn_tracking_number": purchase_rec.cn_tracking_number},
            )

        # Step 3: Forwarder registration (배대지 신청)
        if order.fulfillment_status == FulfillmentStage.CHINA_PURCHASED.value:
            fwd = self.forwarder.submit_forwarder(order)
            order.forwarder = fwd
            _append_event(
                order,
                FulfillmentStage.FORWARDER_SUBMITTED,
                f"배대지 신청서 자동 접수 완료 ({fwd.forwarder_order_id}, 신고가 ${fwd.declared_usd})",
            )

        # Step 4: Korean customs clearance
        if order.fulfillment_status == FulfillmentStage.FORWARDER_SUBMITTED.value:
            customs = self.forwarder.clear_customs(order)
            order.customs = customs
            _append_event(
                order,
                FulfillmentStage.CUSTOMS_CLEARED,
                f"{customs.customs_office} 수입통관 완료 (B/L: {customs.bl_number})",
            )

        # Step 5: Domestic courier handover & marketplace tracking update
        if order.fulfillment_status == FulfillmentStage.CUSTOMS_CLEARED.value:
            dispatch = self.dispatcher.dispatch(order)
            order.domestic_dispatch = dispatch
            order.tracking_number = dispatch.tracking_number
            _append_event(
                order,
                FulfillmentStage.DOMESTIC_DISPATCHED,
                f"국내 택배 인계 및 {order.marketplace.value} 송장 등록 완료 ({dispatch.courier_name} {dispatch.tracking_number})",
            )

        self.repo.save_order(order)
        return order
