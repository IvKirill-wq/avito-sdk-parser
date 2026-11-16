from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from engine.storage import Subscription


def get_main_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔍 Новый поиск", callback_data="search:new")
    builder.button(text="📋 Мои подписки", callback_data="subscriptions:list")
    builder.button(text="ℹ️ Помощь", callback_data="menu:help")
    builder.adjust(1)
    return builder.as_markup()


def get_search_results_kb() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🔁 Искать снова", callback_data="search:repeat")
    builder.button(
        text="🔔 Подписаться на мониторинг", callback_data="subscriptions:add"
    )
    builder.button(text="🏠 В главное меню", callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


def get_subscriptions_kb(
    subscriptions: list[Subscription],
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for subscription in subscriptions:
        query = subscription.query
        if len(query) > 35:
            query = f"{query[:32]}..."
        builder.button(
            text=f"❌ Отписаться: {query}",
            callback_data=f"unsub:{subscription.id}",
        )
    builder.button(text="🏠 В главное меню", callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()
