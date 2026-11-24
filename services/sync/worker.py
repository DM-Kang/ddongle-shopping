"""Celery worker entry point for asynchronous monitoring and sync tasks."""

from __future__ import annotations

from celery import Celery

from services.sync.monitor import SyncService
from shared.config import get_settings
from shared.storage import ProductRepository

_settings = get_settings()
celery_app = Celery("ddongle_worker", broker=_settings.redis_url, backend=_settings.redis_url)


@celery_app.task(name="ddongle.run_price_stock_sync")
def run_price_stock_sync(
    product_id: str,
    observed_price_cny: float | None = None,
    observed_in_stock: bool = True,
) -> dict[str, object]:
    """Check source price/stock changes for a canonical product."""
    repo = ProductRepository(settings=_settings)
    product = repo.get_product(product_id)
    if not product:
        return {"error": f"product not found: {product_id}"}
    service = SyncService(settings=_settings, repo=repo)
    result = service.check_source_change(
        product=product,
        observed_price_cny=observed_price_cny,
        observed_in_stock=observed_in_stock,
    )
    return result.model_dump(mode="json")
