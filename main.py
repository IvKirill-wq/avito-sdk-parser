import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from admin_bot.handlers import router as admin_router
from config import load_settings
from engine.storage import SubscriptionStorage
from scheduler.monitoring import MonitoringService
from telegram_bot.handlers import router


logger = logging.getLogger(__name__)


async def run() -> None:
    settings = load_settings()
    storage = SubscriptionStorage(settings.monitoring.subscriptions_db)
    bot = Bot(
        token=settings.telegram.token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher.include_router(router)
    dispatcher["settings"] = settings
    dispatcher["storage"] = storage
    monitoring = MonitoringService(bot, settings, storage)
    polling_task: asyncio.Task[None] | None = None
    admin_bot: Bot | None = None
    admin_polling_task: asyncio.Task[None] | None = None

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Главное меню"),
                BotCommand(command="search", description="Новый поиск"),
                BotCommand(
                    command="subscriptions", description="Мои подписки"
                ),
                BotCommand(command="help", description="Помощь"),
            ]
        )
        polling_task = asyncio.create_task(
            dispatcher.start_polling(bot, close_bot_session=False),
            name="telegram-polling",
        )
        monitoring_task = monitoring.start()
        tasks = {polling_task, monitoring_task}

        if settings.admin.token:
            if not settings.admin.allowed_ids:
                logger.warning(
                    "Админ-бот запущен без allowed_ids — доступ запрещён всем"
                )
            admin_bot = Bot(
                token=settings.admin.token,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
            admin_dispatcher = Dispatcher(storage=MemoryStorage())
            admin_dispatcher.include_router(admin_router)
            admin_dispatcher["settings"] = settings
            admin_dispatcher["storage"] = storage
            await admin_bot.set_my_commands(
                [
                    BotCommand(command="subs", description="Активные подписки"),
                    BotCommand(command="users", description="Пользователи"),
                    BotCommand(
                        command="prices", description="Трекер цен подписки"
                    ),
                    BotCommand(command="help", description="Справка"),
                ]
            )
            admin_polling_task = asyncio.create_task(
                admin_dispatcher.start_polling(
                    admin_bot, close_bot_session=False
                ),
                name="admin-polling",
            )
            tasks.add(admin_polling_task)
            logger.info("Админ-бот запущен")

        done, _ = await asyncio.wait(
            tasks,
            return_when=asyncio.FIRST_COMPLETED,
        )
        for task in done:
            task.result()
    finally:
        if polling_task is not None:
            polling_task.cancel()
        if admin_polling_task is not None:
            admin_polling_task.cancel()
        await monitoring.stop()
        pending = [
            task
            for task in (polling_task, admin_polling_task)
            if task is not None
        ]
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        storage.close()
        await bot.session.close()
        if admin_bot is not None:
            await admin_bot.session.close()


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Приложение остановлено")


if __name__ == "__main__":
    main()
