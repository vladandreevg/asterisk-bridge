# asterisk-bridge

Сервис-мост между **Asterisk** и **CRM SalesMan**: превращает звонки в события CRM,
хранит историю и записи разговоров, позволяет звонить из карточки клиента и направлять
входящий вызов на нужного оператора по данным CRM.

```
  телефоны 101/102 ──┐
  транк провайдера ──┴──►  ASTERISK  ──AMI(события)──►  asterisk-bridge  ──HTTP──►  CRM
                              ▲                          │   SQLite + outbox
                              └────ARI (to_ext)──────────┘   записи .wav
```

## Возможности

- **События звонков**: входящие, исходящие, внутренние, очереди (`from_queue`),
  blind- и attended-переводы, `ANSWER/BUSY/CANCEL/NOANSWER/CONGESTION`.
- **Записи разговоров**: поиск файла по `call_id`, событие `record_ready` со ссылкой,
  отдача файла через `/record`.
- **API для CRM**: история звонков в двух форматах контракта, инициирование вызова,
  статус сервиса.
- **Перенаправление входящего**: `Stasis(crm_lookup)` → CRM отвечает `to_ext` → вызов уходит
  на выбранного оператора.
- **Надёжная доставка**: outbox с дедупликацией, backoff и dead-letter — события не теряются,
  если CRM недоступна.
- **Обслуживание**: sweeper зависших вызовов/каналов, метрики `/status`, ежедневные бэкапы,
  systemd-юниты.

## Требования

| Компонент | Версия |
|---|---|
| Python | 3.11+ (проверено на 3.13/3.14) |
| Asterisk | 18+ (проверено на 24) |
| CRM | SalesMan с модулем `asteriskapi` |
| ОС | Linux (systemd) |

## Быстрый старт

**Вариант 1 — готовый стенд в Docker** (Asterisk + сервис + тестовая CRM):

```bash
docker compose -f deploy/docker-compose.vm.yml up -d --build
docker exec ab-asterisk-lab asterisk -rx 'core show uptime'
```

**Вариант 2 — установка на сервер**: выберите инструкцию —
[docs/INSTALL_FULL.md](docs/INSTALL_FULL.md) (Asterisk нет, ставим вместе)
или [docs/INSTALL_EXISTING_PBX.md](docs/INSTALL_EXISTING_PBX.md) (Asterisk уже работает).
Обе — пошагово; навигация — [docs/INSTALL_SIMPLE.md](docs/INSTALL_SIMPLE.md).

## Конфигурация

Формат — TOML ([config.example.toml](config.example.toml), боевой пример —
[config.production.example.toml](config.production.example.toml)).

| Параметр | Назначение |
|---|---|
| `service.listen_host` / `listen_port` | адрес API (по умолчанию `5095`) |
| `service.public_base_url` | внешний адрес для ссылок на записи |
| `service.api_auth.user/password` | Basic-auth для CRM |
| `tenants.<имя>.crm_base_url` | адрес CRM |
| `tenants.<имя>.crm_key` | ключ CRM (`settings.api_key`) |
| `tenants.<имя>.events_path` | путь приёмника событий (для SalesMan — `/content/pbx/asteriskapi/events.php`) |
| `asterisk.ami_*` | доступ к AMI (5038) |
| `asterisk.ari_*` | доступ к ARI (8088) |
| `asterisk.recording_root` | каталог записей Asterisk |

Секреты (`config.toml`, `config.vm.toml`) в репозиторий не попадают — см. `.gitignore`.

## API

Все методы требуют Basic-auth (кроме `/health`).

| Метод | Назначение |
|---|---|
| `GET /health` | живость сервиса |
| `GET /status` | счётчики: активные вызовы, outbox, записи |
| `GET /calls/list` | история, 9 колонок |
| `GET /calls/list_extra` | история, 13 колонок (использует CRM) |
| `POST /calls/place_call` | клик-ту-колл: `call_first_num`, `connect_with_num` |
| `GET /record?file=...` | отдача записи разговора |

## Документация

| Документ | О чём |
|---|---|
| [docs/INSTALL_SIMPLE.md](docs/INSTALL_SIMPLE.md) | с чего начать: выбор инструкции |
| [docs/INSTALL_FULL.md](docs/INSTALL_FULL.md) | установка с нуля: Asterisk + сервис |
| [docs/INSTALL_EXISTING_PBX.md](docs/INSTALL_EXISTING_PBX.md) | интеграция с существующей АТС |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | боевое развёртывание при существующей АТС |
| [docs/CRM_INTEGRATION.md](docs/CRM_INTEGRATION.md) | настройка SalesMan, попап, клик-ту-колл, грабли |
| [docs/PILOT.md](docs/PILOT.md) | чек-лист пилота с реальным транком |
| [docs/RUNBOOK.md](docs/RUNBOOK.md) | эксплуатация и типовые инциденты |
| [docs/VM_SETUP.md](docs/VM_SETUP.md) | стенд в VirtualBox |
| [docs/event-mapping.md](docs/event-mapping.md) | соответствие событий Asterisk контракту |
| [docs/Development_Plan.md](docs/Development_Plan.md) | план разработки и архитектура |
| [docs/STATUS.md](docs/STATUS.md) | текущее состояние и ограничения |

## Структура

```
src/asterisk_bridge/   конфиг, AMI/ARI-клиенты, маппинг, хранилище, API
deploy/                Docker-стенд, конфиги Asterisk, systemd-юниты, бэкап
tools/                 утилиты: mock-CRM, запуск сервиса, диагностика
tests/                 автотесты (pytest) и фикстуры реальных событий
docs/                  документация
```

## Тесты

```bash
python -m pytest tests/unit -q      # 136 тестов
python -m ruff check src tests tools
```

## Ограничения

- `call_id_merged_to` не формируется: Asterisk сохраняет Linkedid консультации, поэтому
  в модели это один вызов (CRM поле не использует).
- Один экземпляр сервиса обслуживает одну CRM.
- Записи должны быть доступны сервису локально (или через NFS) — файл читается с диска.

## Статус

Проверено на реальном транке (Plusofon): входящий на DID → очередь → оператор → запись →
история в CRM с ссылкой на запись. Исходящие ограничены тестовым режимом провайдера.
Подробности — [docs/STATUS.md](docs/STATUS.md).

Лицензия не задана: проект приватный.