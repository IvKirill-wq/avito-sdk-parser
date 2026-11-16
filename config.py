from configparser import ConfigParser
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent


@dataclass(frozen=True)
class TelegramSettings:
    token: str
    admin_chat_id: int | None
    send_photos: bool


@dataclass(frozen=True)
class AvitoSettings:
    proxy: str | None
    proxy_change_url: str | None
    timeout: int
    max_retries: int
    tracker_db: Path


@dataclass(frozen=True)
class SearchSettings:
    limit: int
    sort: str
    max_pages: int
    enrich_details: bool


@dataclass(frozen=True)
class MonitoringSettings:
    interval_seconds: int
    subscriptions_db: Path
    notify_new: bool
    notify_price_drops: bool


@dataclass(frozen=True)
class AdminSettings:
    token: str | None
    allowed_ids: frozenset[int]


@dataclass(frozen=True)
class Settings:
    telegram: TelegramSettings
    avito: AvitoSettings
    search: SearchSettings
    monitoring: MonitoringSettings
    admin: AdminSettings


def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1].strip()
    return value


def _get(parser: ConfigParser, section: str, option: str, fallback: str = "") -> str:
    return _strip_quotes(parser.get(section, option, fallback=fallback))


def _get_int(parser: ConfigParser, section: str, option: str, fallback: int) -> int:
    return int(_get(parser, section, option, str(fallback)))


def _get_bool(parser: ConfigParser, section: str, option: str, fallback: bool) -> bool:
    value = _get(parser, section, option, str(fallback)).lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Некорректное логическое значение [{section}] {option}: {value!r}")


def _resolve_path(base_dir: Path, value: str) -> Path:
    path = Path(value).expanduser()
    return path if path.is_absolute() else base_dir / path


def load_settings(path: str | Path | None = None) -> Settings:
    config_path = Path(path) if path is not None else BASE_DIR / "config.ini"
    parser = ConfigParser()
    if not parser.read(config_path, encoding="utf-8"):
        raise FileNotFoundError(f"Файл конфигурации не найден: {config_path}")

    token = _get(parser, "telegram", "token")
    if not token:
        raise ValueError("Укажите токен в [telegram] token")

    admin_chat_id_value = _get(parser, "telegram", "admin_chat_id")
    try:
        admin_chat_id = int(admin_chat_id_value) if admin_chat_id_value else None
    except ValueError as exc:
        raise ValueError("[telegram] admin_chat_id должен быть числом или пустым") from exc

    allowed_ids_value = _get(parser, "admin", "allowed_ids")
    try:
        allowed_ids = {
            int(part) for part in allowed_ids_value.split(",") if part.strip()
        }
    except ValueError as exc:
        raise ValueError("[admin] allowed_ids должен быть списком чисел через запятую") from exc
    if not allowed_ids and admin_chat_id is not None:
        allowed_ids = {admin_chat_id}

    settings = Settings(
        telegram=TelegramSettings(
            token=token,
            admin_chat_id=admin_chat_id,
            send_photos=_get_bool(parser, "telegram", "send_photos", False),
        ),
        avito=AvitoSettings(
            proxy=_get(parser, "avito", "proxy") or None,
            proxy_change_url=_get(parser, "avito", "proxy_change_url") or None,
            timeout=_get_int(parser, "avito", "timeout", 25),
            max_retries=_get_int(parser, "avito", "max_retries", 3),
            tracker_db=_resolve_path(
                config_path.parent,
                _get(parser, "avito", "tracker_db", "storage/avito_prices.db"),
            ),
        ),
        search=SearchSettings(
            limit=_get_int(parser, "search", "limit", 10),
            sort=_get(parser, "search", "sort", "default"),
            max_pages=_get_int(parser, "search", "max_pages", 3),
            enrich_details=_get_bool(parser, "search", "enrich_details", True),
        ),
        monitoring=MonitoringSettings(
            interval_seconds=_get_int(parser, "monitoring", "interval_seconds", 300),
            subscriptions_db=_resolve_path(
                config_path.parent,
                _get(
                    parser,
                    "monitoring",
                    "subscriptions_db",
                    "storage/subscriptions.db",
                ),
            ),
            notify_new=_get_bool(parser, "monitoring", "notify_new", True),
            notify_price_drops=_get_bool(
                parser, "monitoring", "notify_price_drops", True
            ),
        ),
        admin=AdminSettings(
            token=_get(parser, "admin", "token") or None,
            allowed_ids=frozenset(allowed_ids),
        ),
    )

    if settings.avito.timeout <= 0 or settings.avito.max_retries < 0:
        raise ValueError("timeout должен быть положительным, max_retries — неотрицательным")
    if settings.search.limit <= 0 or settings.search.max_pages <= 0:
        raise ValueError("limit и max_pages должны быть положительными")
    if settings.monitoring.interval_seconds <= 0:
        raise ValueError("interval_seconds должен быть положительным")

    return settings
