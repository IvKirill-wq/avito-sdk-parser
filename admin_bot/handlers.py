import html
import logging
import sqlite3
from pathlib import Path

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command, CommandObject
from aiogram.types import Message

from config import Settings
from engine.storage import SubscriptionStorage


logger = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")

PRICES_ROW_LIMIT = 15
TELEGRAM_MESSAGE_LIMIT = 4000

HELP_TEXT = (
    "Админ-панель сервиса Avito.\n\n"
    "/subs — активные подписки\n"
    "/users — известные пользователи основного бота\n"
    "/prices &lt;id&gt; — трекер цен подписки (последние позиции)\n"
    "/help — эта справка"
)


class AdminFilter(BaseFilter):
    async def __call__(self, message: Message, settings: Settings) -> bool:
        return (
            message.from_user is not None
            and message.from_user.id in settings.admin.allowed_ids
        )


router.message.filter(AdminFilter())


def _tracker_db_path(settings: Settings, subscription_id: int) -> Path:
    base_db = settings.avito.tracker_db
    return base_db.with_name(
        f"{base_db.stem}.subscription_{subscription_id}{base_db.suffix}"
    )


async def _answer_chunked(message: Message, header: str, lines: list[str]) -> None:
    text = header
    omitted = 0
    for line in lines:
        candidate = f"{text}\n{line}"
        if len(candidate) > TELEGRAM_MESSAGE_LIMIT:
            omitted += 1
            continue
        text = candidate
    if omitted:
        text += f"\n…и ещё {omitted} строк(и)"
    await message.answer(text)


@router.message(Command("start"))
@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("subs"))
async def cmd_subs(message: Message, storage: SubscriptionStorage) -> None:
    subscriptions = storage.list_all_active()
    if not subscriptions:
        await message.answer("Активных подписок нет.")
        return
    lines = [
        (
            f"№{sub.id} | user {sub.user_id} | "
            f"«{html.escape(sub.query)}» @ {html.escape(sub.region)} | "
            f"warmed_up={int(sub.warmed_up)} | {sub.created_at[:19]}"
        )
        for sub in subscriptions
    ]
    await _answer_chunked(
        message,
        f"<b>Активные подписки: {len(subscriptions)}</b>",
        lines,
    )


@router.message(Command("users"))
async def cmd_users(message: Message, storage: SubscriptionStorage) -> None:
    users = storage.list_users()
    if not users:
        await message.answer("Пользователей пока нет.")
        return
    sub_counts: dict[int, int] = {}
    for sub in storage.list_all_active():
        sub_counts[sub.user_id] = sub_counts.get(sub.user_id, 0) + 1
    lines = []
    for user in users:
        username = f"@{user.username}" if user.username else "—"
        name = user.first_name or "—"
        lines.append(
            f"{user.user_id} | {html.escape(username)} | {html.escape(name)} | "
            f"подписок: {sub_counts.get(user.user_id, 0)} | "
            f"первый визит: {user.first_seen[:19]} | "
            f"последний: {user.last_seen[:19]}"
        )
    await _answer_chunked(
        message,
        f"<b>Пользователи: {len(users)}</b>",
        lines,
    )


@router.message(Command("prices"))
async def cmd_prices(
    message: Message,
    command: CommandObject,
    settings: Settings,
    storage: SubscriptionStorage,
) -> None:
    args = (command.args or "").strip()
    if not args.isdigit():
        await message.answer("Использование: /prices &lt;id подписки&gt;")
        return
    subscription_id = int(args)

    subscription = next(
        (sub for sub in storage.list_all_active() if sub.id == subscription_id),
        None,
    )
    if subscription is None:
        await message.answer(f"Активная подписка №{subscription_id} не найдена.")
        return

    tracker_path = _tracker_db_path(settings, subscription_id)
    if not tracker_path.exists():
        await message.answer(f"Трекер подписки №{subscription_id} ещё не создан.")
        return

    try:
        with sqlite3.connect(
            f"file:{tracker_path}?mode=ro", uri=True
        ) as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM current_prices"
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT item_id, price, title, last_updated
                FROM current_prices
                ORDER BY last_updated DESC
                LIMIT ?
                """,
                (PRICES_ROW_LIMIT,),
            ).fetchall()
            history_count = connection.execute(
                "SELECT COUNT(*) FROM price_history"
            ).fetchone()[0]
    except sqlite3.Error as exc:
        logger.exception("Ошибка чтения трекера подписки №%s", subscription_id)
        await message.answer(f"Не удалось прочитать трекер: {exc}")
        return

    header = (
        f"<b>Трекер подписки №{subscription_id} "
        f"(«{html.escape(subscription.query)}»)</b>\n"
        f"Отслеживается позиций: {total}, событий в истории: {history_count}. "
        f"Последние {len(rows)}:"
    )
    lines = [
        f"{item_id} | {price} ₽ | {html.escape(title or '—')} | {updated}"
        for item_id, price, title, updated in rows
    ]
    if not lines:
        await message.answer(
            f"Трекер подписки №{subscription_id} пуст — позиций пока нет."
        )
        return
    await _answer_chunked(message, header, lines)


@router.message()
async def unknown_message(message: Message) -> None:
    await message.answer("Неизвестная команда. Доступные команды: /help")


__all__ = ["router"]
