# asterisk-bridge

Сервисный мост между CRM (SalesMan / контракт «Asterisk API 0.2.6») и Asterisk PBX.
Реализация PBX-стороны: события Asterisk → CRM, API для CRM (`place_call`, `list`, `list_extra`, `record`).

Полный план — [docs/Development_Plan.md](docs/Development_Plan.md), решения — [docs/adr/](docs/adr/).

## Состояние

Этап **M0 (каркас)**. Готово и проверено локально:

* конфигурация TOML с валидацией (`config.example.toml`);
* схема SQLite (WAL) из плана §5.2 — `init-db`;
* CLI: `version`, `check-config`, `init-db`;
* стенд: `deploy/docker-compose.yml` (Asterisk lab + эмулятор провайдера + mock-CRM + сервис);
* mock-CRM на stdlib (принимает события, отдаёт `to_ext`, умеет 500 и задержки).

**Стенд в VM** (проверен, рекомендуемый): [docs/VM_SETUP.md](docs/VM_SETUP.md),
`deploy/docker-compose.vm.yml` — Asterisk с host networking в Ubuntu (Docker Desktop на Windows
ломает SIP/RTP NAT для локальных софтфонов).

**Единый процесс**: `python tools/run_bridge.py --config config.toml --db var/bridge.db` —
AMI → mapper → SQLite → outbox → CRM, API поднимается рядом на том же порту из конфига.

**Установка «для чайников»**: [docs/INSTALL_SIMPLE.md](docs/INSTALL_SIMPLE.md).
**Развёртывание в бою**: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (Asterisk уже существует),
`config.production.example.toml`.
**M7 (пилот)**: чек-лист и шаблон транка — [docs/PILOT.md](docs/PILOT.md),
`deploy/asterisk/lab/pjsip.trunk.example.conf`.
**M6**: sweeper (зависшие вызовы/каналы, чистка outbox), `/status` с метриками, ежедневный бэкап
(systemd timer), [docs/RUNBOOK.md](docs/RUNBOOK.md).
**M5 (переводы)**: blind по `BlindTransfer` и attended по `AttendedTransfer`
(`call_id_merged_to` не формируется — см. docs/event-mapping.md).
**M5 (очереди)**: `from_queue` по `QueueCallerJoin`, параллельные этапы ringall.
**M5 (записи)**: MixMonitor в диалплане, поиск файла по `call_id`, `record_ready` со ссылкой,
`has_record=1`, отдача через `/record`. Проверено на реальном звонке 101 → 102 (файл 131 КБ).
**M4**: API для CRM — `/calls/list`, `/calls/list_extra`, `/calls/place_call`, `/record` (WSGI, Basic-auth).
Запуск только API: `python tools/serve_api.py --config config.toml --db var/bridge.db`.
**M2**: сохранение вызовов и этапов в SQLite + durable outbox с ретраями (dedupe, backoff, dead-letter).
**M1**: AMI-клиент, захват событий в JSONL, маппинг дозвона, входящих и внутренних в контракт, Stasis-хук
`crm_lookup` (CRM → `to_ext` → ARI `continue`). Правила — [docs/event-mapping.md](docs/event-mapping.md).

Стенд проверен: образы собираются, `docker compose up -d` поднимает Asterisk **24.0.0**
(Debian sid — в bookworm/trixie пакета нет), AMI и ARI доступны, тестовый вызов
lab → trunk (эмулятор провайдера) доходит и отвечает эхом. Не проверено вручную: регистрация
софтфона абонента 101 (см. «Стенд»).

## Быстрый старт (без Docker)

```bash
python -m venv --without-pip .venv
python -m pip --python ./.venv/Scripts/python.exe install -e . pytest ruff

./.venv/Scripts/python.exe -m pytest tests/unit -q      # 30 тестов
./.venv/Scripts/python.exe -m ruff check src tests tools

cp config.example.toml config.toml
./.venv/Scripts/python.exe -m asterisk_bridge check-config --config config.toml
./.venv/Scripts/python.exe -m asterisk_bridge init-db --db var/bridge.db

# mock-CRM (проверка контракта без Asterisk)
./.venv/Scripts/python.exe tools/mock_crm.py --port 8099 --log var/events.jsonl --to-ext 101
curl -s http://127.0.0.1:8099/health
```

## Стенд

```bash
docker compose -f deploy/docker-compose.yml config -q   # проверка YAML (работает без движка)
docker compose -f deploy/docker-compose.yml build
docker compose -f deploy/docker-compose.yml up -d
docker exec ab-asterisk-lab asterisk -rx "core show uptime"
docker exec ab-asterisk-lab asterisk -rx "pjsip show endpoints"
```

Порты lab-АТС: 5060/udp+tcp (SIP), 20000–20100/udp (RTP — 10000–10100 на хосте занят), 5038 (AMI,
только 127.0.0.1), 8088 (ARI, только 127.0.0.1). Абоненты: `101/101pass`, `102/102pass`
(MicroSIP/Zoiper: сервер `127.0.0.1:5060`).
Провайдер-эмулятор — 5062/udp: `_X.` отвечает эхом, `1002` отдаёт BUSY, `1003` — CONGESTION.

### Если Docker Desktop не стартует

Симптомы: `docker version` → `Internal Server Error ... /_ping`, а Docker Desktop пишет
`provisioning docker WSL distros: ... context deadline exceeded`. Причина — нездоровый WSL2-бэкенд
(на этой машине `wsl -l -v` отдаёт `E_ACCESSDENIED`).

1. `wsl --shutdown`, затем перезагрузка Windows.
2. Проверить компоненты `VirtualMachinePlatform` и `Microsoft-Windows-Subsystem-Linux`, выполнить `wsl --update`.
3. Если не помогло — Docker Desktop → Troubleshoot → Restart (или Reset to factory defaults).
4. Обходной путь без Docker — Asterisk в VirtualBox VM (план §7.2, вариант B), сервис запускается на хосте.

## Структура

```
src/asterisk_bridge/   config, CLI, storage (schema.sql)
tests/unit/            конфиг, хранилище, CLI, deploy-файлы
deploy/                compose, конфиги Asterisk (lab/trunk), Dockerfile сервиса
tools/                 mock_crm.py, verify_plan_claims.py
docs/                  план, ADR, спецификация API
```
