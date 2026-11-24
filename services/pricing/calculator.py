"""Unit economics and recommended selling price calculator for Korean marketplaces."""

from __future__ import annotations

import math

from shared.config import Settings, get_settings
from shared.schemas import (
    BusinessModel,
    MarketplaceType,
    PricingBreakdown,
    SourcingCandidate,
)

_MARKETPLACE_FEE_RATES: dict[MarketplaceType, float] = {
    MarketplaceType.NAVER: 0.0585,
    MarketplaceType.COUPANG: 0.108,
}


def ceil_to_100(amount: float) -> int:
    """Round a KRW price up to the nearest 100 KRW."""
    return int(math.ceil(amount / 100.0) * 100)


class PricingCalculator:
    """Calculates landed cost, duties/VAT, marketplace fees, and target-margin prices."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    @staticmethod
    def compute_billable_weight_kg(
        actual_weight_kg: float,
        dimensions_cm: tuple[float, float, float],
    ) -> float:
        """Return max(actual_weight, volumetric_weight) using standard /6000 divisor."""
        length, width, height = dimensions_cm
        volumetric = (length * width * height) / 6000.0
        return round(max(actual_weight_kg, volumetric), 3)

    @staticmethod
    def estimate_intl_shipping_krw(billable_weight_kg: float) -> int:
        """Compute tiered international shipping fee (China -> Korea) in KRW."""
        if billable_weight_kg <= 0.5:
            return 6500
        extra_steps = math.ceil((billable_weight_kg - 0.5) / 0.5)
        return 6500 + extra_steps * 1800

    def _solve_price_for_cny(
        self,
        item_cny: float,
        domestic_shipping_cny: float,
        billable_weight_kg: float,
        business_model: BusinessModel,
        fee_rate: float,
        target_margin_rate: float,
        cs_reserve_rate: float,
        exchange_rate: float,
        cny_per_usd: float,
        duty_rate: float,
    ) -> tuple[int, int, int, int, int, int, bool]:
        source_cost_krw = round(item_cny * exchange_rate)
        cn_shipping_krw = round(domestic_shipping_cny * exchange_rate)
        intl_shipping_krw = self.estimate_intl_shipping_krw(billable_weight_kg)

        cif_cny = item_cny + domestic_shipping_cny
        cif_usd = cif_cny / cny_per_usd
        cif_krw = source_cost_krw + cn_shipping_krw + intl_shipping_krw

        if business_model == BusinessModel.BUYING_AGENCY and cif_usd <= 150.0:
            is_duty_exempt = True
            customs_duty_krw = 0
            vat_krw = 0
        else:
            is_duty_exempt = False
            customs_duty_krw = round(cif_krw * duty_rate)
            vat_krw = round((cif_krw + customs_duty_krw) * 0.10)

        landed_cost_krw = cif_krw + customs_duty_krw + vat_krw
        breakeven_denom = max(1.0 - fee_rate - cs_reserve_rate, 0.10)
        breakeven_price = ceil_to_100(landed_cost_krw / breakeven_denom)

        target_denom = max(1.0 - fee_rate - cs_reserve_rate - target_margin_rate, 0.08)
        recommended_price = ceil_to_100(landed_cost_krw / target_denom)

        return (
            source_cost_krw,
            cn_shipping_krw,
            intl_shipping_krw,
            customs_duty_krw,
            vat_krw,
            recommended_price,
            is_duty_exempt,
        )

    def calculate(
        self,
        candidate: SourcingCandidate,
        marketplace: MarketplaceType,
        business_model: BusinessModel = BusinessModel.BUYING_AGENCY,
        target_margin_rate: float | None = None,
        cs_reserve_rate: float = 0.04,
        duty_rate: float = 0.08,
        exchange_rate_cny_krw: float | None = None,
    ) -> PricingBreakdown:
        """Compute full unit economics and option price guardrails for one marketplace."""
        ex_rate = exchange_rate_cny_krw or self.settings.default_cny_to_krw
        cny_per_usd = self.settings.default_cny_per_usd
        margin_target = (
            target_margin_rate
            if target_margin_rate is not None
            else self.settings.default_target_margin_rate
        )
        fee_rate = _MARKETPLACE_FEE_RATES[marketplace]
        billable_kg = self.compute_billable_weight_kg(
            candidate.actual_weight_kg,
            candidate.dimensions_cm,
        )

        (
            source_cost_krw,
            cn_shipping_krw,
            intl_shipping_krw,
            customs_duty_krw,
            vat_krw,
            recommended_price,
            is_duty_exempt,
        ) = self._solve_price_for_cny(
            item_cny=candidate.base_price_cny,
            domestic_shipping_cny=candidate.domestic_shipping_cny,
            billable_weight_kg=billable_kg,
            business_model=business_model,
            fee_rate=fee_rate,
            target_margin_rate=margin_target,
            cs_reserve_rate=cs_reserve_rate,
            exchange_rate=ex_rate,
            cny_per_usd=cny_per_usd,
            duty_rate=duty_rate,
        )

        landed_cost_krw = (
            source_cost_krw
            + cn_shipping_krw
            + intl_shipping_krw
            + customs_duty_krw
            + vat_krw
        )
        breakeven_price = ceil_to_100(landed_cost_krw / max(1.0 - fee_rate - cs_reserve_rate, 0.10))
        marketplace_fee_krw = round(recommended_price * fee_rate)
        cs_reserve_krw = round(recommended_price * cs_reserve_rate)
        net_profit = recommended_price - landed_cost_krw - marketplace_fee_krw - cs_reserve_krw
        margin_rate = round(net_profit / max(recommended_price, 1), 4)

        option_prices: dict[str, int] = {}
        warnings: list[str] = []
        for opt in candidate.options:
            *_, opt_price, _ = self._solve_price_for_cny(
                item_cny=opt.price_cny,
                domestic_shipping_cny=candidate.domestic_shipping_cny,
                billable_weight_kg=billable_kg,
                business_model=business_model,
                fee_rate=fee_rate,
                target_margin_rate=margin_target,
                cs_reserve_rate=cs_reserve_rate,
                exchange_rate=ex_rate,
                cny_per_usd=cny_per_usd,
                duty_rate=duty_rate,
            )
            option_prices[opt.sku_id] = opt_price
            if opt_price > recommended_price * 2.0 or opt_price < recommended_price * 0.5:
                warnings.append(
                    f"옵션 '{opt.raw_name}'({opt_price:,}원)이 기준가({recommended_price:,}원) 대비 허용 편차(-50%~+100%)를 초과했습니다."
                )

        return PricingBreakdown(
            business_model=business_model,
            marketplace=marketplace,
            exchange_rate_cny_krw=ex_rate,
            cny_per_usd=cny_per_usd,
            source_cost_krw=source_cost_krw,
            cn_shipping_krw=cn_shipping_krw,
            billable_weight_kg=billable_kg,
            intl_shipping_krw=intl_shipping_krw,
            customs_duty_krw=customs_duty_krw,
            vat_krw=vat_krw,
            is_duty_exempt=is_duty_exempt,
            marketplace_fee_rate=fee_rate,
            marketplace_fee_krw=marketplace_fee_krw,
            cs_reserve_krw=cs_reserve_krw,
            breakeven_price_krw=breakeven_price,
            recommended_price_krw=recommended_price,
            estimated_net_profit_krw=net_profit,
            estimated_margin_rate=margin_rate,
            option_prices_krw=option_prices,
            option_guardrail_warnings=warnings,
        )
