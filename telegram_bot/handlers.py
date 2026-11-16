import html
import logging
from contextlib import suppress
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, TelegramObject
from avito_sdk import Item

from config import Settings
from engine.search import run_search_async
from engine.storage import Subscription, SubscriptionStorage
from telegram_bot.formaters import (
    format_item_card,
    format_search_summary,
    format_subscription_item,
)
from telegram_bot.keyboards import (
    get_main_menu,
    get_search_results_kb,
    get_subscriptions_kb,
)
from telegram_bot.states import SearchForm


logger = logging.getLogger(__name__)
router = Router()
router.message.filter(F.chat.type == "private")


class UserRegistryMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        storage: SubscriptionStorage = data["storage"]
        if user is not None:
            with suppress(Exception):
                storage.touch_user(user.id, user.username, user.first_name)
        return await handler(event, data)


router.message.middleware(UserRegistryMiddleware())
router.callback_query.middleware(UserRegistryMiddleware())


@dataclass(frozen=True)
class SearchRequest:
    query: str
    region: str


_last_searches: dict[int, SearchRequest] = {}


HELP_TEXT = (
    "Я ищу объявления на Авито через avito-sdk.\n\n"
    "1. Нажмите «Новый поиск» или отправьте /search.\n"
    "2. Введите город (или «Россия» для поиска по всей стране), "
    "затем название или тип товара одним сообщением.\n"
    "После поиска можно подписаться на новые объявления и снижения цен.\n\n"
    "Команды: /start, /search, /subscriptions, /help."
)


async def _send_item_card(
    message: Message, item: Item, send_photos: bool
) -> None:
    text = format_item_card(item)
    if send_photos and item.images:
        try:
            await message.answer_photo(photo=item.images[0], caption=text)
            return
        except TelegramBadRequest:
            logger.warning(
                "Не удалось отправить фото объявления %s, отправляю текст",
                item.id,
            )
    await message.answer(text)


async def _perform_search(
    message: Message,
    user_id: int,
    request: SearchRequest,
    settings: Settings,
) -> None:
    query = html.escape(request.query)
    region = html.escape(request.region)
    await message.answer(
        f"🔍 Ищу «{query}» в городе {region}. Это может занять некоторое время."
    )
    _last_searches[user_id] = request
    try:
        items = await run_search_async(
            request.query,
            request.region,
            settings,
        )
    except Exception:
        logger.exception("Ошибка поиска для пользователя %s", user_id)
        await message.answer(
            "Avito временно ограничивает запросы (защита от ботов). "
            "Попробуйте через пару минут — или подпишитесь: мониторинг "
            "выполнит поиск сам, как только доступ восстановится.",
            reply_markup=get_search_results_kb(),
        )
        return

    await message.answer(
        format_search_summary(request.query, request.region, len(items))
    )
    for item in items:
        await _send_item_card(
            message, item, settings.telegram.send_photos
        )
    await message.answer(
        "Поиск завершён. Можно повторить его или включить мониторинг.",
        reply_markup=get_search_results_kb(),
    )


async def _begin_search(message: Message, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(SearchForm.waiting_for_region)
    await message.answer(
        "Введите город объявления, например: Москва или Санкт-Петербург."
    )


def _subscriptions_text(subscriptions: list[Subscription]) -> str:
    items = "\n\n".join(
        format_subscription_item(subscription) for subscription in subscriptions
    )
    return f"<b>📋 Ваши активные подписки</b>\n\n{items}"


async def _show_subscriptions(
    message: Message, user_id: int, storage: SubscriptionStorage
) -> None:
    subscriptions = storage.list_by_user(user_id)
    if not subscriptions:
        await message.answer(
            "У вас пока нет активных подписок. Сначала выполните поиск.",
            reply_markup=get_main_menu(),
        )
        return
    await message.answer(
        _subscriptions_text(subscriptions),
        reply_markup=get_subscriptions_kb(subscriptions),
    )


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer(
        "Привет! Я помогу найти объявления на Авито и следить за ними.",
        reply_markup=get_main_menu(),
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(HELP_TEXT, reply_markup=get_main_menu())


@router.message(Command("search"))
async def cmd_search(message: Message, state: FSMContext) -> None:
    await _begin_search(message, state)


@router.message(Command("subscriptions"))
async def cmd_subscriptions(
    message: Message, storage: SubscriptionStorage
) -> None:
    await _show_subscriptions(message, message.from_user.id, storage)


@router.callback_query(F.data == "search:new")
async def new_search_callback(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await callback.answer()
    await _begin_search(callback.message, state)


@router.callback_query(F.data == "menu:main")
async def main_menu_callback(
    callback: CallbackQuery, state: FSMContext
) -> None:
    await state.clear()
    await callback.answer()
    await callback.message.answer(
        "Главное меню:", reply_markup=get_main_menu()
    )


@router.callback_query(F.data == "menu:help")
async def help_callback(callback: CallbackQuery) -> None:
    await callback.answer()
    await callback.message.answer(HELP_TEXT, reply_markup=get_main_menu())


@router.message(SearchForm.waiting_for_region, F.text)
async def process_region(message: Message, state: FSMContext) -> None:
    region = message.text.strip()
    if not region:
        await message.answer("Город не может быть пустым. Введите название города.")
        return
    await state.update_data(region=region)
    await state.set_state(SearchForm.waiting_for_query)
    await message.answer(
        "Теперь введите поисковый запрос одним сообщением, например: "
        "iPhone 13 или бытовая техника."
    )


@router.message(SearchForm.waiting_for_region)
async def process_region_invalid(message: Message) -> None:
    await message.answer("Название города нужно отправить обычным текстом.")


@router.message(SearchForm.waiting_for_query, F.text)
async def process_query(
    message: Message, state: FSMContext, settings: Settings
) -> None:
    query = message.text.strip()
    if not query:
        await message.answer("Запрос не может быть пустым. Введите название товара.")
        return
    data = await state.get_data()
    region = data.get("region")
    if not region:
        await state.clear()
        await message.answer(
            "Данные поиска устарели. Начните поиск заново.",
            reply_markup=get_main_menu(),
        )
        return
    await state.clear()
    await _perform_search(
        message,
        message.from_user.id,
        SearchRequest(query=query, region=region),
        settings,
    )


@router.message(SearchForm.waiting_for_query)
async def process_query_invalid(message: Message) -> None:
    await message.answer("Поисковый запрос нужно отправить обычным текстом.")


@router.callback_query(F.data == "search:repeat")
async def repeat_search_callback(
    callback: CallbackQuery, state: FSMContext, settings: Settings
) -> None:
    request = _last_searches.get(callback.from_user.id)
    if request is None:
        await callback.answer("Параметры поиска устарели", show_alert=True)
        await callback.message.answer(
            "Выполните новый поиск.", reply_markup=get_main_menu()
        )
        return
    await state.clear()
    await callback.answer("Повторяю поиск")
    await _perform_search(
        callback.message, callback.from_user.id, request, settings
    )


@router.callback_query(F.data == "subscriptions:add")
async def subscribe_callback(
    callback: CallbackQuery,
    state: FSMContext,
    settings: Settings,
    storage: SubscriptionStorage,
) -> None:
    request = _last_searches.get(callback.from_user.id)
    if request is None:
        await callback.answer("Параметры поиска устарели", show_alert=True)
        await callback.message.answer(
            "Сначала выполните новый поиск.", reply_markup=get_main_menu()
        )
        return

    await state.clear()
    subscription_id = storage.add(
        callback.from_user.id,
        request.query,
        request.region,
    )
    await callback.answer("Подписка сохранена")
    await callback.message.answer(
        f"🔔 Подписка №{subscription_id} сохранена. "
        "Выполняю первичную синхронизацию без уведомлений."
    )
    try:
        await run_search_async(
            request.query,
            request.region,
            settings,
            monitor=True,
            subscription_id=subscription_id,
        )
    except Exception:
        logger.exception(
            "Ошибка первичной синхронизации подписки №%s", subscription_id
        )
        await callback.message.answer(
            "Подписка активна, но первичная синхронизация пока не удалась. "
            "Мониторинг повторит её автоматически.",
            reply_markup=get_main_menu(),
        )
        return

    storage.mark_warmed_up(subscription_id)
    await callback.message.answer(
        "Мониторинг включён. Уведомления будут приходить в этот чат.",
        reply_markup=get_main_menu(),
    )


@router.callback_query(F.data == "subscriptions:list")
async def subscriptions_callback(
    callback: CallbackQuery, storage: SubscriptionStorage
) -> None:
    await callback.answer()
    await _show_subscriptions(
        callback.message, callback.from_user.id, storage
    )


@router.callback_query(F.data.startswith("unsub:"))
async def unsubscribe_callback(
    callback: CallbackQuery, storage: SubscriptionStorage
) -> None:
    try:
        subscription_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer("Некорректный идентификатор", show_alert=True)
        return

    deleted = storage.delete(subscription_id, callback.from_user.id)
    if not deleted:
        await callback.answer(
            "Подписка не найдена или принадлежит другому пользователю",
            show_alert=True,
        )
        return

    await callback.answer("Вы отписаны")
    subscriptions = storage.list_by_user(callback.from_user.id)
    if subscriptions:
        await callback.message.edit_text(
            _subscriptions_text(subscriptions),
            reply_markup=get_subscriptions_kb(subscriptions),
        )
    else:
        await callback.message.edit_text(
            "Активных подписок не осталось.", reply_markup=get_main_menu()
        )


@router.callback_query()
async def unknown_callback(callback: CallbackQuery) -> None:
    await callback.answer("Эта кнопка устарела. Начните действие заново.", show_alert=True)


@router.message()
async def unknown_message(message: Message, state: FSMContext) -> None:
    if await state.get_state() is not None:
        await message.answer(
            "Завершите текущий шаг или вернитесь в главное меню через /start."
        )
        return
    await message.answer(
        "Не понимаю это сообщение. Используйте /search для поиска или /help для справки.",
        reply_markup=get_main_menu(),
    )
