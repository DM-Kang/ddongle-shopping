"""Source price/stock monitor, PCCC customs validation, and order fulfillment sync."""

from __future__ import annotations

import re

import httpx

from shared.config import Settings, get_settings
from shared.schemas import (
    CanonicalProduct,
    OrderRecord,
    PCCCValidationResult,
    SyncCheckResult,
)
from shared.storage import ProductRepository

_PCCC_PATTERN = re.compile(r"^P\d{12}$")


class SyncService:
    """Monitors source availability/price changes and validates buyer customs codes."""

    UNIPASS_URL = "https://unipass.customs.go.kr:38010/ext/rest/persEcmQry/retrievePersEcm"

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo

    def check_source_change(
        self,
        product: CanonicalProduct,
        observed_price_cny: float | None = None,
        observed_in_stock: bool = True,
        surge_threshold_pct: float = 15.0,
    ) -> SyncCheckResult:
        """Compare source price/stock against stored snapshot and decide protective action."""
        prev_price = product.candidate.base_price_cny
        curr_price = observed_price_cny if observed_price_cny is not None else prev_price
        change_pct = round(((curr_price - prev_price) / max(prev_price, 0.01)) * 100.0, 2)

        if not observed_in_stock:
            action = "MARK_OUT_OF_STOCK"
        elif change_pct >= surge_threshold_pct:
            action = "REPRICE_REQUIRED"
        else:
            action = "NONE"

        result = SyncCheckResult(
            product_id=product.product_id,
            source_url=product.candidate.source_url,
            previous_price_cny=prev_price,
            current_price_cny=curr_price,
            price_change_pct=change_pct,
            in_stock=observed_in_stock,
            action_taken=action,
        )
        if self.repo:
            self.repo.save_sync_log(result)
        return result

    def validate_pccc(self, pccc: str, recipient_name: str) -> PCCCValidationResult:
        """Validate Korean Personal Customs Clearance Code (개인통관고유부호)."""
        normalized = pccc.strip().upper()
        valid_format = bool(_PCCC_PATTERN.match(normalized))
        if not valid_format:
            return PCCCValidationResult(
                pccc=normalized,
                recipient_name=recipient_name,
                valid_format=False,
                verified_with_unipass=False,
                message="개인통관고유부호 형식이 올바르지 않습니다. (예: P123456789012)",
            )

        if not self.settings.dry_run and self.settings.customs_unipass_api_key:
            try:
                resp = httpx.get(
                    self.UNIPASS_URL,
                    params={
                        "crkyCn": self.settings.customs_unipass_api_key,
                        "persEcm": normalized,
                        "pltxNm": recipient_name,
                    },
                    timeout=8.0,
                )
                verified = resp.is_success and "<tCnt>1</tCnt>" in resp.text
                return PCCCValidationResult(
                    pccc=normalized,
                    recipient_name=recipient_name,
                    valid_format=True,
                    verified_with_unipass=verified,
                    message="유니패스 실명 검증 통과" if verified else "유니패스 수취인 불일치",
                )
            except httpx.HTTPError as exc:
                return PCCCValidationResult(
                    pccc=normalized,
                    recipient_name=recipient_name,
                    valid_format=True,
                    verified_with_unipass=False,
                    message=f"유니패스 조회 오류: {exc}",
                )

        return PCCCValidationResult(
            pccc=normalized,
            recipient_name=recipient_name,
            valid_format=True,
            verified_with_unipass=False,
            message="형식 검증 통과 (드라이런 모드: 유니패스 키 미설정)",
        )

    def prepare_fulfillment_order(self, order: OrderRecord) -> dict[str, str]:
        """Validate PCCC and format a freight-forwarder (배대지) dispatch payload."""
        pccc_check = self.validate_pccc(order.pccc, order.buyer_name)
        status = "READY_FOR_DISPATCH" if pccc_check.valid_format else "HOLD_INVALID_PCCC"
        order.fulfillment_status = status
        if self.repo:
            self.repo.save_order(order)
        return {
            "order_id": order.order_id,
            "fulfillment_status": status,
            "pccc_message": pccc_check.message,
        }
