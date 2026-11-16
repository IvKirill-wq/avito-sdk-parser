import asyncio
import html
import logging
from contextlib import suppress

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from avito_sdk import Item

from config import Settings
from engine.search import run_search_async
from engine.storage import Subscription, SubscriptionStorage
from telegram_bot.formaters import (
    format_new_notification,
    format_price_drop_notification,
)


logger = logging.getLogger(__name__)


class MonitoringService:
    def __init__(
        self, bot: Bot, settings: Settings, storage: SubscriptionStorage
    ) -> None:
        self.bot = bot
        self.settings = settings
        self.storage = storage
        self._task: asyncio.Task[None] | None = None

    def start(self) -> asyncio.Task[None]:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(
                self._run(), name="avito-monitoring"
            )
        return self._task

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        with suppress(asyncio.CancelledError):
            await self._task
        self._task = None

    async def _run(self) -> None:
        logger.info(
            "Мониторинг запущен, интервал: %s сек.",
            self.settings.monitoring.interval_seconds,
        )
        while True:
            for subscription in self.storage.list_all_active():
                await self._check_subscription(subscription)
            await asyncio.sleep(self.settings.monitoring.interval_seconds)

    async def _check_subscription(self, subscription: Subscription) -> None:
        try:
            items = await run_search_async(
                subscription.query,
                subscription.region,
                self.settings,
                monitor=True,
                subscription_id=subscription.id,
            )
            if not subscription.warmed_up:
                self.storage.mark_warmed_up(subscription.id)
                logger.info(
                    "Подписка №%s синхронизирована без уведомлений",
                    subscription.id,
                )
                return

            for item in items:
                if item.is_new and self.settings.monitoring.notify_new:
                    await self._send_card(
                        subscription.user_id,
                        item,
                        format_new_notification(item),
                    )
                if (
                    item.has_price_changed
                    and item.price_drop
                    and self.settings.monitoring.notify_price_drops
                ):
                    await self._send_card(
                        subscription.user_id,
                        item,
                        format_price_drop_notification(item),
                    )
        except Exception as exc:
            logger.exception("Ошибка проверки подписки №%s", subscription.id)
            await self._notify_admin(subscription, exc)

    async def _send_card(self, user_id: int, item: Item, text: str) -> None:
        if self.settings.telegram.send_photos and item.images:
            try:
                await self.bot.send_photo(
                    chat_id=user_id, photo=item.images[0], caption=text
                )
                return
            except TelegramBadRequest:
                logger.warning(
                    "Не удалось отправить фото объявления %s, отправляю текст",
                    item.id,
                )
        await self.bot.send_message(chat_id=user_id, text=text)

    async def _notify_admin(
        self, subscription: Subscription, error: Exception
    ) -> None:
        chat_id = self.settings.telegram.admin_chat_id
        if chat_id is None:
            return
        text = (
            f"<b>Ошибка мониторинга подписки №{subscription.id}</b>\n"
            f"Запрос: {html.escape(subscription.query)}\n"
            f"Ошибка: {html.escape(str(error))}"
        )
        try:
            await self.bot.send_message(chat_id=chat_id, text=text)
        except Exception:
            logger.exception("Не удалось отправить служебное уведомление")


__all__ = ["MonitoringService"]
