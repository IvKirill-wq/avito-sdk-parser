import html

from avito_sdk import Item

from engine.storage import Subscription


def _format_price(
    price: int | float | None, price_string: str | None = None
) -> str:
    if price_string:
        return html.escape(price_string)
    if price is None:
        return "не указана"
    return f"{price:,.0f} ₽".replace(",", " ")


def _item_url(item: Item) -> str:
    url = item.url or ""
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return f"https://www.avito.ru{url}"
    return url


def format_item_card(item: Item) -> str:
    title = html.escape(item.title or "Без названия")
    lines = [
        f"<b>{title}</b>",
        "",
        f"💰 Цена: <b>{_format_price(item.price, item.price_string)}</b>",
    ]

    if item.old_price is not None and item.has_price_changed:
        label = "📉 Старая цена" if item.price_drop else "Старая цена"
        lines.append(f"{label}: <s>{_format_price(item.old_price)}</s>")
    if item.seller_name:
        lines.append(f"👤 Продавец: {html.escape(item.seller_name)}")

    location = item.address or item.location_name
    if location:
        lines.append(f"📍 {html.escape(location)}")

    url = _item_url(item)
    if url:
        lines.extend(
            ["", f"🔗 <a href=\"{html.escape(url, quote=True)}\">Открыть на Авито</a>"]
        )
    return "\n".join(lines)


def format_search_summary(query: str, region: str, count: int) -> str:
    return (
        f"🔍 По запросу «{html.escape(query)}»\n"
        f"📍 Город: {html.escape(region)}\n"
        f"Найдено объявлений: <b>{count}</b>"
    )


def format_subscription_item(subscription: Subscription) -> str:
    return (
        f"<b>№{subscription.id}. {html.escape(subscription.query)}</b>\n"
        f"📍 {html.escape(subscription.region)}"
    )


def format_new_notification(item: Item) -> str:
    return f"<b>🆕 Новое объявление</b>\n\n{format_item_card(item)}"


def format_price_drop_notification(item: Item) -> str:
    old_price = _format_price(item.old_price)
    new_price = _format_price(item.price, item.price_string)
    return (
        f"<b>📉 Снижение цены: {old_price} → {new_price}</b>\n\n"
        f"{format_item_card(item)}"
    )
