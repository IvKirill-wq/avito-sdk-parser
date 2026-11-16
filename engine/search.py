import asyncio
import shutil
from pathlib import Path

from avito_sdk import AvitoClient, Item

from config import Settings


def _tracker_db(settings: Settings, subscription_id: int | None) -> Path:
    base_db = settings.avito.tracker_db
    if subscription_id is None:
        return base_db

    scoped_db = base_db.with_name(
        f"{base_db.stem}.subscription_{subscription_id}{base_db.suffix}"
    )
    if not scoped_db.exists() and base_db.exists():
        shutil.copy2(base_db, scoped_db)
    return scoped_db


def create_client(
    settings: Settings,
    monitor: bool = False,
    subscription_id: int | None = None,
) -> AvitoClient:
    proxy = settings.avito.proxy
    if not proxy or "user:pass@mobile-proxy-host" in proxy:
        raise RuntimeError(
            "Обращение к Авито запрещено без прокси: укажите рабочий "
            "[avito] proxy в config.ini"
        )

    tracker_db = _tracker_db(settings, subscription_id)
    tracker_db.parent.mkdir(parents=True, exist_ok=True)
    return AvitoClient(
        proxy=proxy,
        proxy_change_url=settings.avito.proxy_change_url,
        timeout=settings.avito.timeout,
        max_retries=settings.avito.max_retries,
        tracker_db=str(tracker_db),
        enable_tracking=monitor,
    )


def run_search(
    query: str,
    region: str,
    settings: Settings,
    monitor: bool = False,
    subscription_id: int | None = None,
) -> list[Item]:
    client = create_client(settings, monitor, subscription_id)
    try:
        items = list(
            client.search(
                query,
                region=region,
                limit=None if monitor else settings.search.limit,
                sort="date" if monitor else settings.search.sort,
                max_pages=1 if monitor else settings.search.max_pages,
                enrich_details=False if monitor else settings.search.enrich_details,
                only_new_or_changed=monitor,
            )
        )
        if monitor:
            items.sort(
                key=lambda item: (
                    item.published_at.timestamp()
                    if item.published_at is not None
                    else float("-inf")
                ),
                reverse=True,
            )
        return items
    finally:
        client.close()


async def run_search_async(
    query: str,
    region: str,
    settings: Settings,
    monitor: bool = False,
    subscription_id: int | None = None,
) -> list[Item]:
    return await asyncio.to_thread(
        run_search,
        query,
        region,
        settings,
        monitor,
        subscription_id,
    )
