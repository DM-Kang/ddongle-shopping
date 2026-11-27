"""Application settings loaded from environment variables and .env."""

from functools import lru_cache
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration for ddongle-shopping services."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "ddongle-shopping"
    ddongle_home: Path = Field(default=Path("./data"), alias="DDONGLE_HOME")
    dry_run: bool = Field(default=True, alias="DDONGLE_DRY_RUN")

    # Database & Queue
    database_url: str = Field(default="", alias="DATABASE_URL")
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # China Sourcing APIs
    ali_1688_app_key: str = Field(default="", alias="ALI_1688_APP_KEY")
    ali_1688_app_secret: str = Field(default="", alias="ALI_1688_APP_SECRET")
    taobao_api_key: str = Field(default="", alias="TAOBAO_API_KEY")
    proxy_server_url: str = Field(default="", alias="PROXY_SERVER_URL")

    # LLM & Translation
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    gemini_api_key: str = Field(default="", alias="GEMINI_API_KEY")
    deepl_api_key: str = Field(default="", alias="DEEPL_API_KEY")
    allow_host_ollama: bool = Field(default=True, alias="DDONGLE_ALLOW_HOST_OLLAMA")
    ollama_base_url: str = Field(
        default="http://host.docker.internal:11434",
        alias="DDONGLE_OLLAMA_BASE_URL",
    )

    # Korean Marketplaces
    naver_client_id: str = Field(default="", alias="NAVER_CLIENT_ID")
    naver_client_secret: str = Field(default="", alias="NAVER_CLIENT_SECRET")
    naver_auth_url: str = Field(
        default="https://nid.naver.com/oauth2.0/authorize",
        alias="NAVER_AUTH_URL",
    )
    naver_token_url: str = Field(
        default="https://nid.naver.com/oauth2.0/token",
        alias="NAVER_TOKEN_URL",
    )
    naver_oauth_redirect_uri: str = Field(
        default="http://127.0.0.1:8000/auth/naver/callback",
        alias="OAUTH_REDIRECT_URI",
    )

    coupang_access_key: str = Field(default="", alias="COUPANG_ACCESS_KEY")
    coupang_secret_key: str = Field(default="", alias="COUPANG_SECRET_KEY")
    coupang_vendor_id: str = Field(default="", alias="COUPANG_VENDOR_ID")
    coupang_partners_access_key: str = Field(default="", alias="COUPANG_PARTNERS_ACCESS_KEY")
    coupang_partners_secret_key: str = Field(default="", alias="COUPANG_PARTNERS_SECRET_KEY")

    # Compliance & Customs
    kipris_api_key: str = Field(default="", alias="KIPRIS_API_KEY")
    customs_unipass_api_key: str = Field(default="", alias="CUSTOMS_UNIPASS_API_KEY")

    # Fulfillment, Auto-Purchase & Freight Forwarder (배대지)
    auto_purchase_enabled: bool = Field(default=True, alias="DDONGLE_AUTO_PURCHASE_ENABLED")
    max_auto_purchase_cny: float = Field(default=500.0, alias="DDONGLE_MAX_AUTO_PURCHASE_CNY")
    forwarder_api_url: str = Field(default="", alias="FORWARDER_API_URL")
    forwarder_status_url: str = Field(default="", alias="FORWARDER_STATUS_URL")
    forwarder_api_key: str = Field(default="", alias="FORWARDER_API_KEY")
    forwarder_webhook_secret: str = Field(default="", alias="FORWARDER_WEBHOOK_SECRET")
    forwarder_warehouse_address: str = Field(
        default="浙江省义乌市福田街道物流中心88号 (Suite: DDONGLE-01)",
        alias="FORWARDER_WAREHOUSE_ADDRESS",
    )
    sweettracker_api_key: str = Field(default="", alias="SWEETTRACKER_API_KEY")
    default_domestic_courier: str = Field(default="CJ", alias="DEFAULT_DOMESTIC_COURIER")
    default_dispatch_policy: str = Field(
        default="AFTER_COURIER_PICKUP",
        alias="DEFAULT_DISPATCH_POLICY",
    )

    # Pricing Defaults
    default_cny_to_krw: float = 195.0
    default_cny_per_usd: float = 7.25
    default_target_margin_rate: float = 0.30

    def ensure_home_dirs(self) -> Path:
        """Ensure runtime data and asset directories exist."""
        home = self.ddongle_home
        try:
            home.mkdir(parents=True, exist_ok=True)
            (home / "assets").mkdir(parents=True, exist_ok=True)
        except OSError:
            fallback = Path("/tmp/ddongle-data")
            fallback.mkdir(parents=True, exist_ok=True)
            (fallback / "assets").mkdir(parents=True, exist_ok=True)
            return fallback
        return home


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
