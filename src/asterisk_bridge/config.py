"""Загрузка и валидация конфигурации сервиса (TOML, stdlib tomllib)."""
from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_LISTEN_HOST = "0.0.0.0"
DEFAULT_LISTEN_PORT = 5095
DEFAULT_TIMEOUT_SEC = 2.5
DEFAULT_AMI_PORT = 5038
DEFAULT_ARI_URL = "http://127.0.0.1:8088"
DEFAULT_RECORDING_ROOT = "/var/spool/asterisk/monitor"
MIN_TIMEOUT_SEC = 0.1
MAX_TIMEOUT_SEC = 30.0
MAX_PORT = 65535


class ConfigError(Exception):
    """Конфигурация невалидна; текст пригоден для показа пользователю."""


@dataclass(frozen=True)
class ApiAuth:
    user: str
    password: str


@dataclass(frozen=True)
class Service:
    listen_host: str
    listen_port: int
    timezone: str
    destination_timeout_sec: float
    api_auth: ApiAuth
    public_base_url: str


@dataclass(frozen=True)
class Tenant:
    name: str
    crm_base_url: str
    crm_key: str
    events_path: str = "/calls/events"


@dataclass(frozen=True)
class Asterisk:
    ami_host: str
    ami_port: int
    ami_user: str
    ami_password: str
    ari_base_url: str
    ari_user: str
    ari_password: str
    recording_root: Path


@dataclass(frozen=True)
class Config:
    service: Service
    tenants: dict[str, Tenant]
    asterisk: Asterisk


def _table(data: dict, key: str, ctx: str) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ConfigError(f"{ctx}.{key}: ожидался раздел (таблица)")
    return value


def _text(table: dict, key: str, ctx: str, default: str | None = None) -> str:
    value = table.get(key, default)
    if value is None:
        raise ConfigError(f"{ctx}.{key}: обязательное значение")
    if not isinstance(value, str):
        raise ConfigError(f"{ctx}.{key}: ожидалась строка")
    value = value.strip()
    if not value:
        raise ConfigError(f"{ctx}.{key}: обязательное непустое значение")
    return value


def _port(table: dict, key: str, ctx: str, default: int) -> int:
    value = table.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{ctx}.{key}: ожидалось целое число")
    if not 1 <= value <= MAX_PORT:
        raise ConfigError(f"{ctx}.{key}: порт вне диапазона 1..{MAX_PORT}")
    return value


def _timeout(table: dict, key: str, ctx: str, default: float) -> float:
    value = table.get(key, default)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise ConfigError(f"{ctx}.{key}: ожидалось число")
    value = float(value)
    if not MIN_TIMEOUT_SEC <= value <= MAX_TIMEOUT_SEC:
        raise ConfigError(
            f"{ctx}.{key}: должно быть в диапазоне {MIN_TIMEOUT_SEC}..{MAX_TIMEOUT_SEC} сек"
        )
    return value


def _http_url(table: dict, key: str, ctx: str, default: str | None = None) -> str:
    value = _text(table, key, ctx, default)
    if not value.startswith(("http://", "https://")):
        raise ConfigError(f"{ctx}.{key}: ожидался URL http(s)://")
    return value


def load_config(path: str | Path) -> Config:
    """Прочитать TOML-конфиг и провалидировать его. Бросает ConfigError."""
    config_path = Path(path)
    if not config_path.is_file():
        raise ConfigError(f"конфиг не найден: {config_path}")

    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"невалидный TOML в {config_path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"не удалось прочитать {config_path}: {exc}") from exc

    service_raw = _table(raw, "service", "config")
    listen_host = _text(service_raw, "listen_host", "service", DEFAULT_LISTEN_HOST)
    listen_port = _port(service_raw, "listen_port", "service", DEFAULT_LISTEN_PORT)
    timeout = _timeout(
        service_raw, "destination_timeout_sec", "service", DEFAULT_TIMEOUT_SEC
    )

    timezone = _text(service_raw, "timezone", "service", "UTC")
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ConfigError(f"service.timezone: неизвестная таймзона {timezone!r}") from exc

    public_base_url = _text(
        service_raw, "public_base_url", "service", f"http://{listen_host}:{listen_port}"
    ).rstrip("/")

    auth_raw = _table(service_raw, "api_auth", "service")
    api_auth = ApiAuth(
        user=_text(auth_raw, "user", "service.api_auth"),
        password=_text(auth_raw, "password", "service.api_auth"),
    )

    tenants_raw = raw.get("tenants")
    if not isinstance(tenants_raw, dict) or not tenants_raw:
        raise ConfigError("tenants: нужен хотя бы один тенант (одна CRM)")

    tenants: dict[str, Tenant] = {}
    for name, table in tenants_raw.items():
        ctx = f"tenants.{name}"
        if not isinstance(table, dict):
            raise ConfigError(f"{ctx}: ожидался раздел (таблица)")
        events_path = _text(table, "events_path", ctx, "/calls/events")
        if not events_path.startswith("/"):
            raise ConfigError(f"{ctx}.events_path: путь должен начинаться с '/'")
        tenants[name] = Tenant(
            name=name,
            crm_base_url=_http_url(table, "crm_base_url", ctx),
            crm_key=_text(table, "crm_key", ctx),
            events_path=events_path,
        )

    ast_raw = _table(raw, "asterisk", "config")
    root_raw = _text(ast_raw, "recording_root", "asterisk", DEFAULT_RECORDING_ROOT)
    recording_root = Path(root_raw)
    # Конфиг пишется под Linux, а тесты гоняются и на Windows:
    # там Path("/var/...") не считается абсолютным, поэтому проверяем и префикс "/".
    if not (root_raw.startswith("/") or recording_root.is_absolute()):
        raise ConfigError("asterisk.recording_root: нужен абсолютный путь")

    asterisk = Asterisk(
        ami_host=_text(ast_raw, "ami_host", "asterisk", "127.0.0.1"),
        ami_port=_port(ast_raw, "ami_port", "asterisk", DEFAULT_AMI_PORT),
        ami_user=_text(ast_raw, "ami_user", "asterisk", "bridge"),
        ami_password=_text(ast_raw, "ami_password", "asterisk", "change-me"),
        ari_base_url=_http_url(ast_raw, "ari_base_url", "asterisk", DEFAULT_ARI_URL),
        ari_user=_text(ast_raw, "ari_user", "asterisk", "bridge"),
        ari_password=_text(ast_raw, "ari_password", "asterisk", "change-me"),
        recording_root=recording_root,
    )

    return Config(
        service=Service(
            listen_host=listen_host,
            listen_port=listen_port,
            timezone=timezone,
            destination_timeout_sec=timeout,
            api_auth=api_auth,
            public_base_url=public_base_url,
        ),
        tenants=tenants,
        asterisk=asterisk,
    )
