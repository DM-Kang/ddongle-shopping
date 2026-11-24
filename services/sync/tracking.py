"""Korean domestic courier tracking client (SweetTracker / Smart Parcel API)."""

from __future__ import annotations

import httpx

from shared.config import Settings, get_settings
from shared.schemas import DomesticTrackingSnapshot

# SweetTracker (스마트택배) carrier codes
_SWEETTRACKER_CODES: dict[str, tuple[str, str]] = {
    "CJ": ("04", "CJ대한통운"),
    "HANJIN": ("05", "한진택배"),
    "LOTTE": ("08", "롯데택배"),
    "EPOST": ("01", "우체국택배"),
}


class DomesticTrackingClient:
    """Queries Korean domestic courier scan status to prevent fake-tracking penalties."""

    SWEETTRACKER_URL = "https://info.sweettracker.co.kr/api/v1/trackingInfo"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def track(
        self,
        courier_code: str,
        tracking_number: str,
        simulate_pickup: bool = True,
        simulate_delivered: bool = False,
    ) -> DomesticTrackingSnapshot:
        """Fetch domestic parcel tracking status (uses SweetTracker API when live key is configured)."""
        code = courier_code.upper()
        t_code, courier_name = _SWEETTRACKER_CODES.get(code, ("04", "CJ대한통운"))

        if not self.settings.dry_run and self.settings.sweettracker_api_key:
            resp = httpx.get(
                self.SWEETTRACKER_URL,
                params={
                    "t_key": self.settings.sweettracker_api_key,
                    "t_code": t_code,
                    "t_invoice": tracking_number,
                },
                timeout=8.0,
            )
            resp.raise_for_status()
            data = resp.json()
            level = int(data.get("level", 1))
            last_detail = (data.get("trackingDetails") or [{}])[-1]
            return DomesticTrackingSnapshot(
                courier_code=code,
                courier_name=courier_name,
                tracking_number=tracking_number,
                picked_up=level >= 2,
                delivered=level >= 6,
                level=level,
                status_text=str(last_detail.get("kind") or ("집하완료" if level >= 2 else "집하대기")),
                location=str(last_detail.get("where") or ""),
            )

        if simulate_delivered:
            return DomesticTrackingSnapshot(
                courier_code=code,
                courier_name=courier_name,
                tracking_number=tracking_number,
                picked_up=True,
                delivered=True,
                level=6,
                status_text="배송완료",
                location="수취인 전달완료",
            )

        if simulate_pickup:
            return DomesticTrackingSnapshot(
                courier_code=code,
                courier_name=courier_name,
                tracking_number=tracking_number,
                picked_up=True,
                delivered=False,
                level=2,
                status_text="집하완료 (터미널 인수 스캔)",
                location="인천터미널",
            )

        return DomesticTrackingSnapshot(
            courier_code=code,
            courier_name=courier_name,
            tracking_number=tracking_number,
            picked_up=False,
            delivered=False,
            level=1,
            status_text="집하대기 (배대지 선채번 · 국내 미스캔)",
            location="중국 배대지 출고",
        )
