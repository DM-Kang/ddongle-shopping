"""Manages marketplace & China sourcing platform connections, OAuth flows, and Live safety gates."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
from uuid import uuid4

import httpx

from services.marketplaces.coupang import CoupangWingAdapter
from services.marketplaces.naver import NaverSmartStoreAdapter
from services.sourcing.ali1688_api import Ali1688CrossBorderClient
from shared.config import Settings, get_settings
from shared.security import mask_secret
from shared.storage import ProductRepository

_SUPPORTED_PLATFORMS: dict[str, dict[str, str]] = {
    "NAVER": {"label": "네이버 스마트스토어", "kind": "marketplace", "default_auth": "client_credentials_bcrypt"},
    "COUPANG": {"label": "쿠팡 윙", "kind": "marketplace", "default_auth": "hmac_sha256"},
    "1688": {"label": "1688 (알리바바 도매)", "kind": "sourcing", "default_auth": "oauth2"},
    "TAOBAO": {"label": "타오바오", "kind": "sourcing", "default_auth": "oauth2"},
    "ALIEXPRESS": {"label": "알리익스프레스", "kind": "sourcing", "default_auth": "oauth2"},
}

_CHINA_OAUTH_ENDPOINTS: dict[str, dict[str, str]] = {
    "1688": {
        "auth_url": "https://auth.1688.com/oauth/authorize",
        "token_url": "https://gw.open.1688.com/openapi/http/1/system.oauth2/getToken",
    },
    "TAOBAO": {
        "auth_url": "https://oauth.taobao.com/authorize",
        "token_url": "https://oauth.taobao.com/token",
    },
    "ALIEXPRESS": {
        "auth_url": "https://api-sg.aliexpress.com/oauth/authorize",
        "token_url": "https://api-sg.aliexpress.com/rest/auth/token/create",
    },
}


class ConnectionManager:
    """Coordinates credentials, OAuth flows, connection tests, and Live mode guardrails."""

    def __init__(
        self,
        settings: Settings | None = None,
        repo: ProductRepository | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.repo = repo or ProductRepository(settings=self.settings)
        self.naver = NaverSmartStoreAdapter(settings=self.settings, repo=self.repo)
        self.coupang = CoupangWingAdapter(settings=self.settings, repo=self.repo)

    def get_effective_dry_run(self) -> bool:
        """Return persisted dry-run switch (defaults to Settings.dry_run)."""
        saved = self.repo.get_runtime_setting("dry_run")
        if saved in {"true", "false"}:
            return saved == "true"
        return self.settings.dry_run

    def _compute_status(self, record: dict[str, Any] | None) -> str:
        if not record:
            return "DISCONNECTED"
        status = record["status"]
        expires_at = record.get("expires_at") or ""
        if status == "CONNECTED" and expires_at:
            try:
                exp_dt = datetime.fromisoformat(expires_at)
                if exp_dt.tzinfo is None:
                    exp_dt = exp_dt.replace(tzinfo=timezone.utc)
                if exp_dt <= datetime.now(timezone.utc):
                    return "EXPIRED"
            except ValueError:
                pass
        return status

    def _env_has_keys(self, platform: str) -> list[str]:
        if platform == "NAVER":
            keys = []
            if self.settings.naver_client_id:
                keys.append("client_id")
            if self.settings.naver_client_secret:
                keys.append("client_secret")
            return keys
        if platform == "COUPANG":
            keys = []
            if self.settings.coupang_vendor_id:
                keys.append("vendor_id")
            if self.settings.coupang_access_key:
                keys.append("access_key")
            if self.settings.coupang_secret_key:
                keys.append("secret_key")
            return keys
        if platform == "1688" and self.settings.ali_1688_app_key:
            return ["app_key"]
        if platform == "TAOBAO" and self.settings.taobao_api_key:
            return ["app_key"]
        return []

    def list_connections(self) -> dict[str, Any]:
        """Return status summary for all supported marketplaces and Chinese sourcing platforms."""
        stored_map = {item["platform"]: item for item in self.repo.list_platform_connections()}
        items: list[dict[str, Any]] = []
        for code, meta in _SUPPORTED_PLATFORMS.items():
            rec = stored_map.get(code)
            raw_with_secrets = (
                self.repo.get_platform_connection(code, include_secrets=True) if rec else None
            )
            masked_preview = {}
            if raw_with_secrets:
                for k, v in raw_with_secrets.get("credentials", {}).items():
                    masked_preview[k] = mask_secret(str(v))

            items.append(
                {
                    "platform": code,
                    "label": meta["label"],
                    "kind": meta["kind"],
                    "auth_mode": rec["auth_mode"] if rec else meta["default_auth"],
                    "status": self._compute_status(rec),
                    "live_enabled": rec["live_enabled"] if rec else False,
                    "expires_at": rec["expires_at"] if rec else "",
                    "metadata": rec["metadata"] if rec else {},
                    "configured_keys": rec["configured_keys"] if rec else self._env_has_keys(code),
                    "masked_credentials": masked_preview,
                    "updated_at": rec["updated_at"] if rec else "",
                }
            )
        return {
            "global_dry_run": self.get_effective_dry_run(),
            "connections": items,
        }

    def save_credentials(
        self,
        platform: str,
        auth_mode: str,
        credentials: dict[str, str],
        metadata: dict[str, Any] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """Encrypt and save credentials for a marketplace or China platform."""
        code = platform.upper()
        if code not in _SUPPORTED_PLATFORMS:
            raise ValueError(f"지원하지 않는 플랫폼입니다: {platform}")
        cleaned = {k: v.strip() for k, v in credentials.items() if v and v.strip()}
        if not cleaned:
            raise ValueError("저장할 인증 키 또는 세션 값이 비어 있습니다.")

        next_status = status or ("CONNECTED" if auth_mode == "relay_or_cookie" else "CONFIGURED")
        return self.repo.upsert_platform_connection(
            platform=code,
            auth_mode=auth_mode,
            status=next_status,
            credentials=cleaned,
            metadata=metadata or {},
        )

    def test_connection(self, platform: str, live_request: bool = False) -> dict[str, Any]:
        """Run platform-specific auth and API verification."""
        code = platform.upper()
        if code == "NAVER":
            return self.naver.test_connection(live_request=live_request)
        if code == "COUPANG":
            return self.coupang.test_connection_and_sync_centers(live_request=live_request)
        if code in {"1688", "TAOBAO", "ALIEXPRESS"}:
            rec = self.repo.get_platform_connection(code, include_secrets=True)
            creds = rec.get("credentials", {}) if rec else {}
            if not creds and not self._env_has_keys(code):
                raise ValueError(f"{code} OAuth 토큰, 중계 API 키 또는 세션 쿠키를 먼저 등록하세요.")

            meta: dict[str, Any] = {
                "verified_at": datetime.now(timezone.utc).isoformat(),
                "dry_run": not live_request,
                "live_verified": False,
            }
            if live_request and code == "1688":
                app_key = creds.get("app_key") or self.settings.ali_1688_app_key
                app_secret = creds.get("app_secret") or self.settings.ali_1688_app_secret
                token_rec = self.repo.get_seller_token("default", "1688")
                access_token = (
                    creds.get("access_token")
                    or (token_rec.get("access_token") if token_rec else "")
                )
                if not app_key or not app_secret:
                    raise ValueError("1688 실서버 인증 테스트에는 App Key와 App Secret이 필요합니다.")
                verify_info = Ali1688CrossBorderClient().verify_credentials(
                    app_key=app_key,
                    app_secret=app_secret,
                    access_token=access_token,
                )
                meta["live_verified"] = True
                meta["dry_run"] = False
                meta["server_time"] = verify_info.get("server_time", "")
                meta["crossborder_ready"] = verify_info.get("crossborder_ready", False)

            updated = self.repo.upsert_platform_connection(
                platform=code,
                auth_mode=(rec["auth_mode"] if rec else "oauth2"),
                status="CONNECTED",
                metadata=meta,
            )
            return {"platform": code, "status": "CONNECTED", "connection": updated}
        raise ValueError(f"지원하지 않는 플랫폼입니다: {platform}")

    def build_china_oauth_start_url(
        self,
        platform: str,
        redirect_uri: str,
    ) -> tuple[str, str]:
        """Build OAuth 2.0 authorization URL for 1688, Taobao, or AliExpress."""
        code = platform.upper()
        if code not in _CHINA_OAUTH_ENDPOINTS:
            raise ValueError(f"OAuth를 지원하지 않는 중국 플랫폼입니다: {platform}")
        rec = self.repo.get_platform_connection(code, include_secrets=True)
        creds = rec.get("credentials", {}) if rec else {}
        app_key = creds.get("app_key") or (
            self.settings.ali_1688_app_key if code == "1688" else self.settings.taobao_api_key
        ) or f"DEMO_{code}_APP_KEY"
        state = f"{code}:{uuid4().hex}"
        params = {
            "client_id": app_key,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "state": state,
        }
        return f"{_CHINA_OAUTH_ENDPOINTS[code]['auth_url']}?{urlencode(params)}", state

    def exchange_china_oauth_code(
        self,
        platform: str,
        code: str,
        state: str,
    ) -> dict[str, Any]:
        """Exchange OAuth code for a China sourcing platform access token and persist encrypted."""
        plat = platform.upper()
        if plat not in _CHINA_OAUTH_ENDPOINTS:
            raise ValueError(f"OAuth를 지원하지 않는 중국 플랫폼입니다: {platform}")

        rec = self.repo.get_platform_connection(plat, include_secrets=True)
        creds = rec.get("credentials", {}) if rec else {}
        app_key = creds.get("app_key", "")
        app_secret = creds.get("app_secret", "")

        if self.get_effective_dry_run() or not (app_key and app_secret):
            access_token = f"dry_{plat.lower()}_access_{uuid4().hex[:10]}"
            refresh_token = f"dry_{plat.lower()}_refresh_{uuid4().hex[:10]}"
            expires_in = 86400
            dry_run = True
        else:
            resp = httpx.post(
                _CHINA_OAUTH_ENDPOINTS[plat]["token_url"],
                data={
                    "grant_type": "authorization_code",
                    "client_id": app_key,
                    "client_secret": app_secret,
                    "code": code,
                    "state": state,
                },
                timeout=10.0,
            )
            resp.raise_for_status()
            payload = resp.json()
            access_token = payload["access_token"]
            refresh_token = payload.get("refresh_token", "")
            expires_in = int(payload.get("expires_in", 86400))
            dry_run = False

        expires_at = (datetime.now(timezone.utc) + timedelta(seconds=expires_in)).isoformat()
        self.repo.upsert_seller_token(
            seller_id="default",
            marketplace=plat,
            access_token=access_token,
            refresh_token=refresh_token,
            expires_at=expires_at,
        )
        return self.repo.upsert_platform_connection(
            platform=plat,
            auth_mode="oauth2",
            status="CONNECTED",
            credentials={"access_token": access_token, "refresh_token": refresh_token},
            metadata={"dry_run": dry_run},
            expires_at=expires_at,
        )

    def toggle_platform_live(self, platform: str, live_enabled: bool) -> dict[str, Any]:
        """Enable or disable live API calls for a single verified platform."""
        code = platform.upper()
        if code not in _SUPPORTED_PLATFORMS:
            raise ValueError(f"지원하지 않는 플랫폼입니다: {platform}")
        rec = self.repo.get_platform_connection(code, include_secrets=False)
        status = self._compute_status(rec)
        if live_enabled and status != "CONNECTED":
            raise ValueError(f"{code} 연결 테스트를 먼저 통과해 CONNECTED 상태가 되어야 Live를 켤 수 있습니다.")
        if not rec:
            raise ValueError(f"{code} 연동 정보가 없습니다.")
        return self.repo.upsert_platform_connection(
            platform=code,
            auth_mode=rec["auth_mode"],
            status=status,
            live_enabled=live_enabled,
        )

    def set_global_dry_run(self, dry_run: bool) -> dict[str, Any]:
        """Toggle global Dry-Run safety mode; switching to Live requires >=1 connected live marketplace."""
        if not dry_run:
            conns = self.list_connections()["connections"]
            ready = [
                c for c in conns
                if c["kind"] == "marketplace" and c["status"] == "CONNECTED" and c["live_enabled"]
            ]
            if not ready:
                raise ValueError(
                    "실전(Live) 모드로 전환하려면 최소 1개 국내 마켓(네이버 또는 쿠팡)을 연결하고 Live를 활성화해야 합니다."
                )
        self.repo.set_runtime_setting("dry_run", "true" if dry_run else "false")
        self.settings.dry_run = dry_run
        return {"global_dry_run": dry_run}

    @staticmethod
    def get_public_egress_ip() -> dict[str, str]:
        """Detect current server public IPv4 for Naver/Coupang IP whitelist setup."""
        try:
            resp = httpx.get("https://api.ipify.org?format=json", timeout=4.0)
            resp.raise_for_status()
            ip = resp.json().get("ip", "")
            return {"ip": ip, "source": "api.ipify.org"}
        except httpx.HTTPError as exc:
            return {"ip": "", "source": f"lookup_failed: {exc}"}
