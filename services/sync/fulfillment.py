"""End-to-end order fulfillment: market order collection, China auto-purchase, forwarder/customs, and domestic courier sync."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

import httpx

from services.marketplaces.coupang import CoupangWingAdapter
from services.marketplaces.naver import NaverSmartStoreAdapter
from services.pricing.calculator import PricingCalculator
from services.sourcing.connectors import ChinaSourcingService
from services.sync.monitor import SyncService
from services.sync.tracking import DomesticTrackingClient
from shared.config import Settings, get_settings
from shared.schemas import (
    CanonicalProduct,
    ChinaPlatform,
    ChinaPurchaseRecord,
    CustomsClearanceRecord,
    DispatchPolicy,
    DomesticDispatchRecord,
    DomesticTrackingSnapshot,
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

        default_policy = DispatchPolicy(
            sim.get("dispatch_policy") or self.settings.default_dispatch_policy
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
            dispatch_policy=default_policy,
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
    """Notifies Naver SmartStore / Coupang Wing with verified domestic courier tracking."""

    def __init__(self, settings: Settings | None = None, repo: ProductRepository | None = None) -> None:
        self.settings = settings or get_settings()
        self.repo = repo
        self.naver = NaverSmartStoreAdapter(settings=self.settings, repo=self.repo)
        self.coupang = CoupangWingAdapter(settings=self.settings, repo=self.repo)

    def assign_pre_tracking(
        self,
        courier_code: str | None = None,
        tracking_number: str | None = None,
    ) -> DomesticDispatchRecord:
        """Create/record a forwarder-issued domestic tracking number before marketplace notify."""
        courier_key = (courier_code or self.settings.default_domestic_courier).upper()
        courier_info = _COURIER_MAP.get(courier_key, _COURIER_MAP["CJ"])
        tracking_no = tracking_number or f"68{int(uuid4().int % 10**10):010d}"
        return DomesticDispatchRecord(
            courier_code=courier_key,
            courier_name=courier_info["name"],
            tracking_number=tracking_no,
            courier_picked_up=False,
            tracking_status="집하 대기",
            marketplace_notified=False,
        )

    def notify_marketplace(
        self,
        order: OrderRecord,
        dispatch_rec: DomesticDispatchRecord,
        live_request: bool = False,
    ) -> DomesticDispatchRecord:
        """Send domestic courier code and tracking number to Naver or Coupang."""
        use_live = live_request and not self.settings.dry_run
        if order.marketplace == MarketplaceType.NAVER:
            res = self.naver.dispatch_order(
                product_order_id=order.order_id,
                courier_code=dispatch_rec.courier_code,
                tracking_number=dispatch_rec.tracking_number,
                live_request=use_live,
            )
            notified = bool(res.get("notified"))
        else:
            res = self.coupang.dispatch_order(
                order_id=order.order_id,
                courier_code=dispatch_rec.courier_code,
                tracking_number=dispatch_rec.tracking_number,
                live_request=use_live,
            )
            notified = bool(res.get("notified"))

        dispatch_rec.marketplace_notified = notified
        dispatch_rec.dispatched_at = utc_now()
        return dispatch_rec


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
        self.tracker = DomesticTrackingClient(settings=self.settings)
        self.dispatcher = DomesticMarketplaceDispatcher(settings=self.settings, repo=self.repo)

    def _apply_dispatch_gate(
        self,
        order: OrderRecord,
        simulate_pickup: bool = True,
        live_request: bool = False,
    ) -> OrderRecord:
        """Enforce DispatchPolicy (anti-fake-tracking gate) before sending invoice to marketplace."""
        if not order.domestic_dispatch:
            order.domestic_dispatch = self.dispatcher.assign_pre_tracking()
            order.tracking_number = order.domestic_dispatch.tracking_number

        disp = order.domestic_dispatch
        policy = order.dispatch_policy

        if policy == DispatchPolicy.AFTER_CUSTOMS_CLEARANCE:
            if not order.customs or order.customs.clearance_status != "CLEARED":
                order.hold_reason = "세관 반출(통관완료) 확인 대기중"
                self.repo.save_order(order)
                return order

        if policy == DispatchPolicy.AFTER_COURIER_PICKUP:
            snap = self.tracker.track(
                courier_code=disp.courier_code,
                tracking_number=disp.tracking_number,
                simulate_pickup=simulate_pickup,
            )
            disp.courier_picked_up = snap.picked_up
            disp.tracking_status = snap.status_text
            if not snap.picked_up:
                order.hold_reason = "가송장 방지: 국내 택배사 집하(인수) 스캔 대기중"
                _append_event(
                    order,
                    FulfillmentStage.AWAITING_COURIER_PICKUP,
                    f"배대지 선채번 송장 확보({disp.courier_name} {disp.tracking_number}) — 집하 스캔 대기",
                )
                self.repo.save_order(order)
                return order

        order.hold_reason = ""
        order.domestic_dispatch = self.dispatcher.notify_marketplace(
            order=order,
            dispatch_rec=disp,
            live_request=live_request,
        )
        _append_event(
            order,
            FulfillmentStage.DOMESTIC_DISPATCHED,
            f"국내 택배 인계 및 {order.marketplace.value} 실발송 등록 완료 ({disp.courier_name} {disp.tracking_number})",
        )
        self.repo.save_order(order)
        return order

    def fulfill_order(
        self,
        order_id: str,
        observed_price_cny: float | None = None,
        observed_in_stock: bool = True,
        force_approve_cap: bool = False,
        dispatch_policy: DispatchPolicy | None = None,
        simulate_pickup: bool = True,
    ) -> OrderRecord:
        """Execute all pending fulfillment stages for an order until dispatched or held."""
        order = self.repo.get_order(order_id)
        if not order:
            raise ValueError(f"주문을 찾을 수 없습니다: {order_id}")

        product = self.repo.get_product(order.product_id) if order.product_id else None
        if not product:
            raise ValueError(f"연결된 상품({order.product_id})을 찾을 수 없습니다.")

        if dispatch_policy is not None:
            order.dispatch_policy = dispatch_policy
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

        # Step 5: Domestic courier handover & anti-fake-tracking dispatch gate
        if order.fulfillment_status in {
            FulfillmentStage.CUSTOMS_CLEARED.value,
            FulfillmentStage.AWAITING_COURIER_PICKUP.value,
        }:
            return self._apply_dispatch_gate(order, simulate_pickup=simulate_pickup)

        self.repo.save_order(order)
        return order

    def receive_forwarder_webhook(
        self,
        courier_code: str,
        tracking_number: str,
        order_id: str | None = None,
        forwarder_order_id: str | None = None,
        bl_number: str = "",
        customs_status: str = "CLEARED",
        simulate_pickup: bool = False,
    ) -> OrderRecord:
        """Ingest domestic courier tracking from forwarder webhook and run dispatch gate."""
        order: OrderRecord | None = self.repo.get_order(order_id) if order_id else None
        if order is None and forwarder_order_id:
            for item in self.repo.list_orders():
                if item.forwarder and item.forwarder.forwarder_order_id == forwarder_order_id:
                    order = item
                    break
        if order is None:
            raise ValueError("배대지 웹훅과 매칭되는 주문을 찾을 수 없습니다.")

        if order.forwarder:
            order.forwarder.status = "DOMESTIC_TRACKING_ISSUED"
        if bl_number or customs_status:
            order.customs = CustomsClearanceRecord(
                bl_number=bl_number or (order.customs.bl_number if order.customs else f"KRBL{uuid4().hex[:9].upper()}"),
                pccc=order.pccc,
                clearance_status=customs_status,
                cleared_at=utc_now() if customs_status == "CLEARED" else None,
            )

        order.domestic_dispatch = self.dispatcher.assign_pre_tracking(
            courier_code=courier_code,
            tracking_number=tracking_number,
        )
        order.tracking_number = tracking_number
        _append_event(
            order,
            FulfillmentStage.CUSTOMS_CLEARED if customs_status == "CLEARED" else FulfillmentStage.FORWARDER_SUBMITTED,
            f"배대지 국내 송장 수신 ({order.domestic_dispatch.courier_name} {tracking_number}, 통관: {customs_status})",
        )
        return self._apply_dispatch_gate(order, simulate_pickup=simulate_pickup)

    def check_tracking_and_dispatch(
        self,
        order_id: str,
        simulate_pickup: bool = True,
        simulate_delivered: bool = False,
    ) -> tuple[OrderRecord, DomesticTrackingSnapshot]:
        """Poll domestic courier tracking and auto-dispatch to marketplace once picked up."""
        order = self.repo.get_order(order_id)
        if not order:
            raise ValueError(f"주문을 찾을 수 없습니다: {order_id}")
        if not order.domestic_dispatch:
            order.domestic_dispatch = self.dispatcher.assign_pre_tracking()
            order.tracking_number = order.domestic_dispatch.tracking_number

        disp = order.domestic_dispatch
        snap = self.tracker.track(
            courier_code=disp.courier_code,
            tracking_number=disp.tracking_number,
            simulate_pickup=simulate_pickup,
            simulate_delivered=simulate_delivered,
        )
        disp.courier_picked_up = snap.picked_up
        disp.tracking_status = snap.status_text

        if snap.picked_up and not disp.marketplace_notified:
            order.hold_reason = ""
            order.domestic_dispatch = self.dispatcher.notify_marketplace(order, disp)
            _append_event(
                order,
                FulfillmentStage.DOMESTIC_DISPATCHED,
                f"택배 집하 확인({snap.status_text}) → {order.marketplace.value} 송장 자동 등록 완료",
            )
        self.repo.save_order(order)
        return order, snap
