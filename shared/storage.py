"""Persistence layer backed by SQLite (default/local) or PostgreSQL."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import sqlite3
from typing import Any

from shared.config import Settings, get_settings
from shared.schemas import (
    CanonicalProduct,
    MarketplacePublishResult,
    OrderRecord,
    SourcingCandidate,
    StudioSettings,
    SyncCheckResult,
    utc_now,
)
from shared.security import CredentialCipher


class ProductRepository:
    """Repository storing candidates, canonical products, listings, tokens, and sync logs."""

    def __init__(self, db_path: Path | None = None, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        if db_path is not None:
            self.db_path = db_path
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        else:
            home = self.settings.ensure_home_dirs()
            self.db_path = home / "ddongle.db"
        self.cipher = CredentialCipher(self.db_path.parent)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS sourcing_candidates (
                    candidate_id TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    source_item_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    collected_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS canonical_products (
                    product_id TEXT PRIMARY KEY,
                    review_status TEXT NOT NULL,
                    compliance_status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS marketplace_listings (
                    listing_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    marketplace TEXT NOT NULL,
                    status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    synced_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS seller_tokens (
                    seller_id TEXT NOT NULL,
                    marketplace TEXT NOT NULL,
                    access_token TEXT NOT NULL,
                    refresh_token TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (seller_id, marketplace)
                );
                CREATE TABLE IF NOT EXISTS sync_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    product_id TEXT NOT NULL,
                    action_taken TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    checked_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT PRIMARY KEY,
                    marketplace TEXT NOT NULL,
                    fulfillment_status TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS platform_connections (
                    platform TEXT PRIMARY KEY,
                    auth_mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    encrypted_credentials TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    live_enabled INTEGER NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS runtime_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )

    def save_candidate(self, candidate: SourcingCandidate) -> None:
        """Insert or update a sourcing candidate."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO sourcing_candidates
                    (candidate_id, platform, source_item_id, payload_json, collected_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    candidate.candidate_id,
                    candidate.platform.value,
                    candidate.source_item_id,
                    candidate.model_dump_json(),
                    candidate.collected_at.isoformat(),
                ),
            )

    def save_product(self, product: CanonicalProduct) -> None:
        """Insert or update a canonical product."""
        product.updated_at = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO canonical_products
                    (product_id, review_status, compliance_status, payload_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    product.product_id,
                    product.review_status.value,
                    product.compliance.status.value,
                    product.model_dump_json(),
                    product.updated_at.isoformat(),
                ),
            )

    def get_product(self, product_id: str) -> CanonicalProduct | None:
        """Load a canonical product by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM canonical_products WHERE product_id = ?",
                (product_id,),
            ).fetchone()
        if not row:
            return None
        return CanonicalProduct.model_validate_json(row["payload_json"])

    def find_product_by_source(
        self,
        platform: str,
        source_item_id: str,
    ) -> CanonicalProduct | None:
        """Find the latest CanonicalProduct matching a China platform and item ID."""
        for product in self.list_products():
            if (
                product.candidate.platform.value == platform
                and product.candidate.source_item_id == source_item_id
            ):
                return product
        return None

    def delete_product(self, product_id: str) -> bool:
        """Delete a CanonicalProduct, its listings/logs, and generated asset files."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM canonical_products WHERE product_id = ?",
                (product_id,),
            )
            deleted = cur.rowcount > 0
            if deleted:
                conn.execute("DELETE FROM marketplace_listings WHERE product_id = ?", (product_id,))
                conn.execute("DELETE FROM sync_logs WHERE product_id = ?", (product_id,))
        if deleted:
            assets_dir = self.settings.ensure_home_dirs() / "assets" / product_id
            shutil.rmtree(assets_dir, ignore_errors=True)
        return deleted

    def list_products(
        self,
        review_status: str | None = None,
        compliance_status: str | None = None,
    ) -> list[CanonicalProduct]:
        """List canonical products with optional status filters."""
        clauses: list[str] = []
        params: list[Any] = []
        if review_status:
            clauses.append("review_status = ?")
            params.append(review_status)
        if compliance_status:
            clauses.append("compliance_status = ?")
            params.append(compliance_status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT payload_json FROM canonical_products {where} ORDER BY updated_at DESC",
                params,
            ).fetchall()
        return [CanonicalProduct.model_validate_json(r["payload_json"]) for r in rows]

    def save_listing(self, listing: MarketplacePublishResult) -> None:
        """Persist a marketplace publish result."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO marketplace_listings
                    (listing_id, product_id, marketplace, status, payload_json, synced_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    listing.listing_id,
                    listing.product_id,
                    listing.marketplace.value,
                    listing.status.value,
                    listing.model_dump_json(),
                    listing.synced_at.isoformat(),
                ),
            )

    def list_listings(self, product_id: str | None = None) -> list[MarketplacePublishResult]:
        """List marketplace listings, optionally filtered by product_id."""
        with self._connect() as conn:
            if product_id:
                rows = conn.execute(
                    "SELECT payload_json FROM marketplace_listings WHERE product_id = ? ORDER BY synced_at DESC",
                    (product_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT payload_json FROM marketplace_listings ORDER BY synced_at DESC"
                ).fetchall()
        return [MarketplacePublishResult.model_validate_json(r["payload_json"]) for r in rows]

    def upsert_seller_token(
        self,
        seller_id: str,
        marketplace: str,
        access_token: str,
        refresh_token: str,
        expires_at: str,
    ) -> None:
        """Store or refresh OAuth tokens for a marketplace seller."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO seller_tokens
                    (seller_id, marketplace, access_token, refresh_token, expires_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    seller_id,
                    marketplace,
                    access_token,
                    refresh_token,
                    expires_at,
                    utc_now().isoformat(),
                ),
            )

    def get_seller_token(self, seller_id: str, marketplace: str) -> dict[str, str] | None:
        """Retrieve stored OAuth token record for a seller."""
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT seller_id, marketplace, access_token, refresh_token, expires_at, updated_at
                FROM seller_tokens
                WHERE seller_id = ? AND marketplace = ?
                """,
                (seller_id, marketplace),
            ).fetchone()
        return dict(row) if row else None

    def save_sync_log(self, result: SyncCheckResult) -> None:
        """Record a source price/stock check log."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_logs (product_id, action_taken, payload_json, checked_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    result.product_id,
                    result.action_taken,
                    result.model_dump_json(),
                    result.checked_at.isoformat(),
                ),
            )

    def save_order(self, order: OrderRecord) -> None:
        """Insert or update a normalized marketplace order."""
        order.updated_at = utc_now()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO orders
                    (order_id, marketplace, fulfillment_status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    order.order_id,
                    order.marketplace.value,
                    order.fulfillment_status,
                    order.model_dump_json(),
                    order.created_at.isoformat(),
                ),
            )

    def get_order(self, order_id: str) -> OrderRecord | None:
        """Retrieve a single order by ID."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload_json FROM orders WHERE order_id = ?",
                (order_id,),
            ).fetchone()
        return OrderRecord.model_validate_json(row["payload_json"]) if row else None

    def find_listing_by_marketplace_product_id(
        self,
        marketplace: str,
        marketplace_product_id: str,
    ) -> MarketplacePublishResult | None:
        """Find a synced listing matching marketplace and external product ID."""
        for item in self.list_listings():
            if (
                item.marketplace.value == marketplace
                and item.marketplace_product_id == marketplace_product_id
            ):
                return item
        return None

    def list_orders(self) -> list[OrderRecord]:
        """List all persisted orders."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM orders ORDER BY created_at DESC"
            ).fetchall()
        return [OrderRecord.model_validate_json(r["payload_json"]) for r in rows]

    def summary_counts(self) -> dict[str, int]:
        """Return aggregate counts for the dashboard KPI cards."""
        with self._connect() as conn:
            pending = conn.execute(
                "SELECT COUNT(*) FROM canonical_products WHERE review_status = 'PENDING_REVIEW'"
            ).fetchone()[0]
            approved = conn.execute(
                "SELECT COUNT(*) FROM canonical_products WHERE review_status = 'APPROVED'"
            ).fetchone()[0]
            blocked = conn.execute(
                "SELECT COUNT(*) FROM canonical_products WHERE compliance_status = 'BLOCK'"
            ).fetchone()[0]
            synced = conn.execute(
                "SELECT COUNT(*) FROM marketplace_listings WHERE status = 'SYNCED'"
            ).fetchone()[0]
        return {
            "pending_review": int(pending),
            "approved": int(approved),
            "compliance_blocked": int(blocked),
            "marketplace_synced": int(synced),
        }

    def ping(self) -> bool:
        """Verify database connectivity."""
        with self._connect() as conn:
            val = conn.execute("SELECT 1").fetchone()
        return bool(val and val[0] == 1)

    def upsert_platform_connection(
        self,
        platform: str,
        auth_mode: str,
        status: str,
        credentials: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
        expires_at: str = "",
        live_enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Store encrypted platform credentials, auth status, and metadata."""
        existing = self.get_platform_connection(platform, include_secrets=True)
        merged_creds = dict(existing.get("credentials", {})) if existing else {}
        if credentials:
            for k, v in credentials.items():
                if v is not None and v != "":
                    merged_creds[k] = v
        merged_meta = dict(existing.get("metadata", {})) if existing else {}
        if metadata:
            merged_meta.update(metadata)
        final_live = (
            live_enabled
            if live_enabled is not None
            else bool(existing.get("live_enabled", False) if existing else False)
        )
        now_iso = utc_now().isoformat()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO platform_connections
                    (platform, auth_mode, status, encrypted_credentials, metadata_json, expires_at, live_enabled, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    platform,
                    auth_mode,
                    status,
                    self.cipher.encrypt_dict(merged_creds),
                    json.dumps(merged_meta, ensure_ascii=False),
                    expires_at,
                    1 if final_live else 0,
                    now_iso,
                ),
            )
        return self.get_platform_connection(platform, include_secrets=False) or {}

    def get_platform_connection(
        self,
        platform: str,
        include_secrets: bool = False,
    ) -> dict[str, Any] | None:
        """Retrieve a platform connection record (secrets omitted unless requested)."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM platform_connections WHERE platform = ?",
                (platform,),
            ).fetchone()
        if not row:
            return None
        creds = self.cipher.decrypt_dict(row["encrypted_credentials"])
        item: dict[str, Any] = {
            "platform": row["platform"],
            "auth_mode": row["auth_mode"],
            "status": row["status"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "expires_at": row["expires_at"],
            "live_enabled": bool(row["live_enabled"]),
            "updated_at": row["updated_at"],
            "configured_keys": sorted(creds.keys()),
        }
        if include_secrets:
            item["credentials"] = creds
        return item

    def list_platform_connections(self) -> list[dict[str, Any]]:
        """List all stored platform connection statuses without raw secrets."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT platform FROM platform_connections ORDER BY platform ASC"
            ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            conn_info = self.get_platform_connection(row["platform"], include_secrets=False)
            if conn_info:
                results.append(conn_info)
        return results

    def set_runtime_setting(self, key: str, value: str) -> None:
        """Persist a runtime configuration flag such as dry_run mode."""
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO runtime_settings (key, value, updated_at)
                VALUES (?, ?, ?)
                """,
                (key, value, utc_now().isoformat()),
            )

    def get_runtime_setting(self, key: str, default: str = "") -> str:
        """Fetch a persisted runtime configuration value."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM runtime_settings WHERE key = ?",
                (key,),
            ).fetchone()
        return row["value"] if row else default

    def get_studio_settings(self) -> StudioSettings:
        """Load persisted StudioSettings, seeding defaults from application Settings."""
        raw = self.get_runtime_setting("studio_settings")
        if raw:
            try:
                return StudioSettings.model_validate_json(raw)
            except ValueError:
                pass
        return StudioSettings(
            default_target_margin_rate=self.settings.default_target_margin_rate,
            max_auto_purchase_cny=self.settings.max_auto_purchase_cny,
            default_dispatch_policy=self.settings.default_dispatch_policy,
        )

    def save_studio_settings(self, studio: StudioSettings) -> StudioSettings:
        """Persist StudioSettings JSON in runtime_settings."""
        self.set_runtime_setting("studio_settings", studio.model_dump_json())
        return studio
