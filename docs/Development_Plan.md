# План разработки: сервисный мост CRM ↔ Asterisk PBX

Версия 0.1 · 08.12.2026 · статус: черновик для согласования

---

## 0. TL;DR

Нужно реализовать **PBX-сторону** контракта «Asterisk API» из `docs/General_API_v0_2_6.md`:
принимать события Asterisk, превращать их в 13 типов семантических событий и доставлять в CRM,
а также отдавать CRM четыре HTTP-метода (`place_call`, `list`, `list_extra`, `record`).

Ключевой вывод анализа: **80 % сложности — не HTTP, а достоверная реконструкция звонка** (этапы дозвона,
переводы, очереди, длительности, записи) и **гарантированная доставка** событий в CRM. Поэтому план построен
вокруг «событийного ядра» и сквозного тестового стенда, а не вокруг контроллеров API.

Предлагаемый стек: **Python 3.13 + asyncio**, источник событий — **AMI**, управление — **ARI**,
точка принятия решения о маршрутизации — **Stasis-хук**, хранилище — **SQLite (WAL) + JSONL-журнал**,
стенд — **Asterisk 22/24 LTS в Docker** (fallback — VirtualBox VM), CI — `docker compose` + pytest.
Оценка: **~34 человека-дня**, календарно **7 недель** для одного разработчика.

---

## 1. Что строим и в каких границах

### 1.1 Продукт

Один процесс (плюс Asterisk рядом), который:

1. **Наблюдает** за всеми вызовами Asterisk и знает про каждый: кто звонил, кому, через очередь или напрямую,
   сколько звонило, ответили ли, когда закончилось, где запись.
2. **Отправляет в CRM** события по контракту: `POST {crm}/calls/events?crmkey=...` с JSON-телом.
3. **Принимает от CRM** запросы: поставить вызов (click-to-call), отдать историю, отдать запись.
4. **Умеет вмешаться в маршрутизацию**: на `inbound_start` CRM отвечает `to_ext` — сервис обязан
   направить входящий вызов на этого оператора (VIP-сценарий).

### 1.2 Что уже есть (и чего нет)

| Компонент | Состояние | Где |
|---|---|---|
| Спецификация API 0.2.6 | есть | `docs/General_API_v0_2_6.md` |
| CRM-приёмник событий | **есть, рабочий** | `sm2027.crm/content/pbx/asteriskapi/events.php` |
| CRM-клиент API (place_call, history) | **есть** | `.../mfunc.php` |
| CRM-синхронизация истории | **есть** | `.../cdr.php` (`/calls/list_extra`) |
| Реальные данные для сверки | **есть** | `devlogs/`: 3380 вызовов, 17 037 событий, 1000 строк истории |
| **PBX-сторона (то, что делаем)** | **нет** | — |

То есть CRM писать не нужно: она уже умеет и принимать события, и запрашивать историю.
Отсутствует именно «мост» — сервис между CRM и Asterisk. Это сильно снижает риск: контракт
проверяется на живом коде-потребителе, а не на бумаге.

### 1.3 Границы v1 (scope)

**Входит:** все 13 событий контракта; `place_call`; `list`; `list_extra`; `/record`;
запись разговоров; очереди (`from_queue`); переводы blind/attended; внутренние вызовы;
переадресация по `to_ext`; ретраи доставки; журналирование; базовые метрики.

**Не входит (v1):** собственный IVR-конструктор; замена диалплана; WebRTC/браузерный телефон;
CRM-виджеты; биллинг; многотенантность «из коробки» (см. ADR-0003); хранение записей в S3.

### 1.4 Главное архитектурное решение

**Диалплан остаётся владельцем маршрутизации** (очереди, IVR, транки настраивает телефонист),
сервис **наблюдает и перехватывает** только там, где это требует контракт (ответ CRM `to_ext`,
исходящий click-to-call). Альтернатива — сделать сервис «мозгом» всех вызовов (всё в Stasis) — отвергнута:
это превращается в разработку собственной АТС и ломает уже настроенные очереди заказчика.

Решение подтверждено заказчиком 08.12.2026 — см. `docs/adr/0001-routing-ownership.md`.

### 1.5 Зафиксированные решения

| # | Вопрос | Решение | Где зафиксировано |
|---|---|---|---|
| 1 | Кто владеет маршрутизацией | Диалплан заказчика; сервис только наблюдает и перехватывает по `to_ext` | ADR-0001 |
| 2 | Многотенантность | Один экземпляр на одну CRM; колонка `tenant` в схеме с первого дня | ADR-0003 |
| 3 | Где продакшен | Linux (systemd или Docker), рядом с Asterisk не обязательно | ADR-0002 |
| 4 | SIP для тестов | Локальный полигон (0 ₽) + бюджетный внешний аккаунт на этапе приёмки | §7.6 |

---

## 2. Что мы выяснили из материалов (и почему это важно)

### 2.1 Контракт в обе стороны

**Asterisk API → CRM** (13 событий, общие поля + специфичные):
`inbound_start`, `inbound_dial_start`, `inbound_dial_answer`, `inbound_dial_end`, `inbound_end`,
`outbound_start`, `outbound_dial_start`, `outbound_dial_answer`, `outbound_dial_end`, `outbound_end`,
`internal_*` (то же для внутренних), `transfer`, `record_ready`.
Ответ CRM: `{"resp_status":"ok|error","error":"..."}`, у `inbound_start` дополнительно `to_ext`.

**CRM → Asterisk API**: `POST /calls/place_call` (JSON), `GET /calls/list`,
`GET /calls/list_extra`, `GET /record?file=...`, авторизация **HTTP Basic** (`sip_user:sip_secret`).

### 2.2 Проверенные инварианты (по корпусу `devlogs/`)

| Инвариант | Значение | Проверка |
|---|---|---|
| `wait_duration` | `dial_answer_time − dial_start_time` | 0 расхождений на 3362 |
| `dial_id` | `{call_id}_{N}`, N — номер этапа в вызове | `_0`, `_1`, `_15`, `_22`, `_26` |
| `dial_status` | `ANSWER / BUSY / CANCEL / CONGESTION / NOANSWER` | 6729 ANSWER, 43 CANCEL, … |
| `call_id` | Asterisk Uniqueid (`epoch.seq`) | 1701777367.200947 |
| Время | float-epoch с микросекундами | 1701851967.73119 |
| Длительность вызова | до 26 этапов дозвона в одном вызове | 1 вызов с 26, 1 с 11 |

**Аномалии, которые сервис обязан пережить** (а не «считать невозможными»):
6 вызовов без `call_start`, 7 этапов с `dial_end` без `dial_start`,
19 этапов с двумя `dial_answer`, `direction` расходится с `call_direction` в 9953 из 17 037 событий.
Вывод: ядро строится как **идемпотентный конечный автомат**, терпимый к потерям и дублям, а не как
линейный «принтер» событий.

### 2.3 Расхождения документа, кода CRM и реальных данных

| # | Что | Документ 0.2.6 | Реальность (код/фикстуры) | Решение |
|---|---|---|---|---|
| 1 | `crmkey` | не упомянут | в query всех событий и в теле | обязательный параметр, per-CRM |
| 2 | `/calls/list_extra` | отсутствует | используется `cdr.php` | реализовать |
| 3 | Колонки `/calls/list` | 9 | 13 (`time_answer`, `direction`, `call_direction`, `dial_status`) | массив `format` + 13 |
| 4 | `max_calls` | по умолчанию/макс 10000 | 1000 | поддержать оба, default 10000, cap 10000 |
| 5 | `direction` | «направление этапа» | непоследовательно | информационно; фиксируем своё правило |
| 6 | `dial_status` в `*_dial_answer` | нет в примере | есть | передавать всегда |
| 7 | `time_answer` без ответа | — | `0000-00-00 00:00:00.00000` | воспроизвести для совместимости |
| 8 | Авторизация API | не описана | Basic `user:secret` | реализовать, 401 на неверные |
| 9 | Записи | `recording_url` | `https://pbx:5095/record?file=%2F2023%2F…` | воспроизвести путь и формат |

Пункты 1–4 обязательны для совместимости с уже работающей CRM. Пункты 5–7 — «косметика», но их
воспроизведение бесплатно, если проектировать проекции сразу правильно.

---

## 3. Архитектура

### 3.1 Компоненты

```
                    ┌──────────────────────── Asterisk 22/24 LTS ────────────────────────┐
   SIP-транк ─────▶ │ from-trunk → Stasis(crm_lookup) → queue/dial → MixMonitor          │
   абоненты   ◀──── │ AMI:5038 (события)      ARI:8088 (управление, WebSocket)           │
                    └───────────┬──────────────────────────────┬─────────────────────────┘
                                │ AMI event stream             │ ARI actions / WS events
                    ┌───────────▼──────────────────────────────▼─────────────────────────┐
                    │                asterisk-bridge (Python, asyncio)                   │
                    │  ami_client ─▶ state_machine ─▶ outbox ─▶ crm_client ───────────────┼──▶ CRM /calls/events
                    │  ari_client ─▶ dialplan_actions      │                              │
                    │  http_api (FastAPI) ◀── CRM /calls/place_call, /calls/list, /record │◀── CRM
                    │  recorder (MixMonitor naming, /record)                             │
                    └───────────┬────────────────────────────────────────────────────────┘
                                │
                    ┌───────────▼────────────┐        ┌──────────────────────────────┐
                    │ SQLite (WAL) + JSONL   │        │ logs/, metrics, health       │
                    └────────────────────────┘        └──────────────────────────────┘
```

### 3.2 Почему AMI — источник событий, а ARI — управление

Это не вкусовое решение, оно следует из данных:

| Признак в фикстурах | Что это означает |
|---|---|
| `dial_status ∈ {ANSWER,BUSY,CANCEL,CONGESTION,NOANSWER}` | дословный словарь AMI `DialEnd: DialStatus` |
| `dial_id = call_id_N` | нумерация этапов `Dial()`/оригинации |
| `from_queue`, `wait_duration` по этапам | `QueueCallerJoin` / `AgentConnect` / `DialBegin` |
| `transfer` с `transfer_type` = attended / blind | AMI `AttendedTransfer` / `BlindTransfer` |
| имена записей `external-719-…-{call_id}`, `transfer-…` | `MixMonitor` |
| события шлются по мере жизни вызова | одна долгоживущая подписка, а не опрос |

AMI даёт «сырой», но полный поток: `Newchannel`, `DialBegin`, `DialEnd`,
`QueueCallerJoin`, `AgentConnect`, `AttendedTransfer`, `BlindTransfer`,
`BridgeEnter`, `Hangup`, `MixMonitor`.
ARI (`POST /channels/{id}/continue` — с 12.0) нужен для возврата канала из Stasis в диалплан,
`originate`, управления бриджами и воспроизведения; плюс ARI-WebSocket как резервный канал событий.

**Важно:** `continueInDialplan` — ключевая возможность, которая позволяет использовать Stasis
как «синхронный хук» (аналог AGI), не забирая весь вызов в приложение.

### 3.3 Точка принятия решения `to_ext`

Входящий вызов приходит на DID. До ответа CRM маршрут неизвестен, поэтому:

```
from-trunk:
  exten => _X.,1,NoOp(Inbound ${CALLERID(num)} → ${EXTEN})
   same => n,Set(__CRM_DID=${EXTEN})
   same => n,Stasis(crm_lookup)          ; сервис: inbound_start → CRM (таймаут 2.5 с)
   same => n,Queue(7911,t)               ; сюда вернёмся, если to_ext пуст
   same => n,Hangup()
```

Сервис в обработчике `StasisStart`:
1) создаёт вызов, шлёт `inbound_start`; 2) ждёт ответ (2.5 с, настраивается);
3) если `to_ext` задан — `POST /channels/{id}/continue` с переменной, которую диалплан
проверит и направит на оператора; 4) если нет — просто `continue`, и вызов идёт по обычному сценарию.

Резервный вариант (если Stasis окажется нестабильным на выбранной версии): AGI-скрипт, который
блокирует вызов на время запроса в CRM. Он проще в отладке, но добавляет процесс на каждый вызов.
Решение фиксируется в M1 по результатам спайка (§10).

### 3.4 Поток `place_call`

1. `POST /calls/place_call` → валидация номеров, создание `call_id` (по каналу оператора).
2. `Originate` на оператора (`call_first_num`), контекст ожидания.
3. По ответу — `Originate` на `connect_with_num` и `Bridge`; `MixMonitor` с именем `external-…`.
4. События `outbound_start / dial_* / outbound_end` уходят в CRM как обычно.
5. Ответ CRM — синхронный `{resp_status}` (не ждём завершения звонка).

Нюансы: занятость оператора → `resp_status=error` с текстом; таймаут ответа оператора (`ORIGINATE_TIMEOUT`);
сброс клиентом до ответа; запрет на звонки на внутренние номера через этот метод (политика).

### 3.5 Модули

| Модуль | Ответственность |
|---|---|
| `ami/` | протокол AMI (login, ping, reconnect, backoff), типизированные события |
| `ari/` | REST-клиент + WebSocket, `continue`, `originate`, `bridge`, `record` |
| `core/state_machine` | `Call`/`Leg`, переходы, дедуп, таймеры |
| `core/mapping` | AMI/ARI → семантическое событие (чистые функции, покрыты юнит-тестами) |
| `core/recorder` | MixMonitor, имена файлов, финализация, `record_ready` |
| `crm/outbox` | durable-очередь, порядок, ретраи, dead-letter |
| `crm/client` | HTTP-клиент к CRM, разбор ответа, `to_ext` |
| `api/` | FastAPI: `place_call`, `list`, `list_extra`, `record`, health, Basic-auth |
| `storage/` | SQLite (WAL), миграции, репозитории, JSONL-журнал |
| `observability/` | структурные логи, метрики, трассировка по `call_id` |

---

## 4. Модель вызова и машина состояний

### 4.1 Сущности

* **Call** — один звонок, ключ `call_id` (Uniqueid первого канала). Хранит `call_direction`,
  `call_cid_num`, `call_callee_num`, `did`, времена, `noanswer`, `has_record`.
* **Leg** — этап дозвона, ключ `dial_id`: `cid_num`, `callee_num`, `direction`,
  `from_queue`, `started/answered/ended`, `dial_status`, `wait/talk`.
* **Recording** — файл, привязанный к вызову и этапу, с URL.
* **OutboxItem** — сериализованное событие + состояние доставки.

### 4.2 Маппинг Asterisk → события

| Событие Asterisk | Наше событие | Примечание |
|---|---|---|
| `StasisStart` на DID | `inbound_start` | `call_start_time` = время канала; ждём `to_ext` |
| `DialBegin` (первый этап) | `{dir}_start` + `{dir}_dial_start` | `dial_id` = seq++; `cid_num`/`callee_num` из канала/`Dest…` |
| `DialEnd (DialStatus=ANSWER)` или `BridgeEnter` | `{dir}_dial_answer` | `wait_duration` |
| `DialEnd (любой)` | `{dir}_dial_end` | `talk_duration = end − answer`, `dial_status` |
| `Hangup` последнего канала | `{dir}_end` | `noanswer`, `has_record` |
| `QueueCallerJoin` / `AgentConnect` / `AgentComplete` | `from_queue` у этапа | имя/номер очереди |
| `AttendedTransfer` / `BlindTransfer` | `transfer` | `transfer_answered`, `xfered_by_num` |
| `Hangup` консультационного вызова | `*_end` + `call_id_merged_to` | после attended-перевода |
| `MixMonitorStop`/`Hangup` | `record_ready` | URL собирается после финализации файла |
| `Newchannel` (исходящий) | `outbound_start` | `call_direction=outbound` |

### 4.3 Правила вычисления полей (фиксируем и документируем)

* `call_direction` — по входу вызова: DID→внутренний = `inbound`; инициирован сотрудником = `outbound`;
  оба конца внутренние = `internal`. Не меняется в течение вызова.
* `direction` — направление этапа: `outbound`, если PBX инициировал плечо к абоненту;
  `inbound`, если этап создан очередью/входящим плечом. **CRM это поле не использует** (см. `readme.md`),
  поэтому расхождение с legacy не считается дефектом; правило документируется.
* `did` — номер, на который позвонили (из `EXTEN`, с учётом карты DID→внутренний).
* `call_cid_num` / `call_callee_num` — «как пришло», не меняются; `cid_num`/`callee_num` — на этапе.
* `noanswer=1` — ни один этап не ответил; `has_record=1` — существует запись.
* Времена — float-epoch (UTC), в `/calls/list` — локальное время тенанта с 5 знаками дробной части.

### 4.4 Состояния

```
NEW ──inbound_start──▶ RINGING ──dial_start──▶ DIALING ──dial_answer──▶ TALKING
                          │                       │                       │
                          │                       └──dial_end────────────┘
                          ▼                                               ▼
                       ENDED ◀────────────── call_end (все каналы завершены)
STALE (sweeper: нет событий > N часов) → ENDED с флагом stale
```

Автомат **не требует** строгого порядка: любое событие применяется идемпотентно по ключу
`(call_id, event, dial_id)`; потерянные `dial_start` восстанавливаются из `DialEnd` (время начала
берётся из `DialBegin`-кеша или `call_start_time`), дубли `dial_answer` игнорируются.

### 4.5 Крайние случаи и поведение

| Случай | Поведение |
|---|---|
| CRM не ответила на `inbound_start` (таймаут/500) | вызов идёт по обычному сценарию; событие в outbox, ретрай |
| В CRM нет `to_ext` / пустая строка / `null` | `continue` в диалплан без изменений |
| `to_ext` не существует / занят | fallback на обычный сценарий + предупреждение в лог |
| Этап с `dial_end` без `dial_start` | синтезируем этап, `dial_start_time` = ближайшее известное |
| Два `dial_answer` на этап | второй игнорируется |
| 26 этапов (обзвон группы) | все этапы в БД; в историю — все строки, порядок по времени |
| Blind-перевод на несуществующий номер | `transfer` → `inbound_dial_end`(CANCEL) → `inbound_end` |
| Attended-перевод | `transfer` у переводимого вызова; у консультационного `call_end` + `call_id_merged_to` |
| Рестарт Asterisk / обрыв AMI | reconnect, «сироты» закрываются sweeper’ом, дублей нет |
| Часы сервера уехали | все времена от Asterisk; NTP обязателен, мониторинг расхождения |

---

## 5. Хранилище: «текстовая БД»

### 5.1 Выбор

| Вариант | Плюсы | Минусы | Вердикт |
|---|---|---|---|
| **SQLite (WAL) + JSONL** | один файл, ACID, SQL, `sqlite3` CLI, WAL, JSON1, бэкап копированием | одна запись за раз (у нас один писатель) | **рекомендую** |
| JSON/CSV-файлы | предельно «текстово» | нет транзакций, конкурентности, индексов; порча при сбое | нет |
| MongoDB | удобно для событий | сервер, RAM, не «текстово» | нет |
| PostgreSQL | мощно | сервер, администрирование | избыточно для v1 |

Компромисс: **SQLite для состояния** + **JSONL для сырых событий** (gzip-ротация по дням).
Оба — текст, оба читаются `grep`/`sqlite3` без специальных инструментов; JSONL — источник правды
для разбора инцидентов и реплея.

### 5.2 Схема (v1)

```sql
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;

CREATE TABLE calls (
  call_id         TEXT PRIMARY KEY,
  tenant          TEXT NOT NULL,
  call_direction  TEXT NOT NULL,      -- inbound|outbound|internal
  call_cid_num    TEXT,
  call_callee_num TEXT,
  did             TEXT,
  started_at      REAL NOT NULL,      -- epoch
  ended_at        REAL,
  noanswer        INTEGER,
  has_record      INTEGER DEFAULT 0,
  state           TEXT NOT NULL,      -- active|ended|stale
  stale_reason    TEXT
);
CREATE INDEX idx_calls_started ON calls(started_at);

CREATE TABLE legs (
  dial_id       TEXT PRIMARY KEY,
  call_id       TEXT NOT NULL REFERENCES calls(call_id),
  seq           INTEGER NOT NULL,
  cid_num       TEXT,
  callee_num    TEXT,
  direction     TEXT,
  from_queue    TEXT,
  started_at    REAL,
  answered_at   REAL,
  ended_at      REAL,
  dial_status   TEXT,                 -- ANSWER|BUSY|CANCEL|CONGESTION|NOANSWER
  wait_duration REAL DEFAULT 0,
  talk_duration REAL DEFAULT 0,
  UNIQUE(call_id, seq)
);
CREATE INDEX idx_legs_call ON legs(call_id);

CREATE TABLE recordings (
  id         INTEGER PRIMARY KEY,
  call_id    TEXT NOT NULL,
  dial_id    TEXT,
  path       TEXT NOT NULL,           -- абсолютный путь
  url        TEXT NOT NULL,           -- https://<host>/record?file=...
  started_at REAL,
  ended_at   REAL,
  size       INTEGER,
  sent       INTEGER DEFAULT 0
);

CREATE TABLE outbox (
  id              INTEGER PRIMARY KEY,
  call_id         TEXT NOT NULL,
  event           TEXT NOT NULL,
  dial_id         TEXT,
  dedupe_key      TEXT NOT NULL UNIQUE,  -- sha1(call_id|event|dial_id|ключевые поля)
  payload         TEXT NOT NULL,
  created_at      REAL NOT NULL,
  next_attempt_at REAL NOT NULL,
  attempts        INTEGER DEFAULT 0,
  status          TEXT NOT NULL,        -- pending|sent|dead
  last_error      TEXT
);
CREATE INDEX idx_outbox_ready ON outbox(status, next_attempt_at);

CREATE TABLE delivery_attempts (
  id          INTEGER PRIMARY KEY,
  outbox_id   INTEGER NOT NULL,
  at          REAL NOT NULL,
  http_status INTEGER,
  error       TEXT
);
```

### 5.3 Журнал и ретеншн

* `logs/ami/YYYY-MM-DD.jsonl.gz` — сырые AMI/ARI-события (полные, для разбора).
* `logs/events/YYYY-MM-DD.jsonl.gz` — что и когда отправлено в CRM + ответы.
* `calls`/`legs` — 24 месяца; `outbox` — до `sent` + 30 дней; raw-логи — 90 дней.
* Бэкап: `sqlite3 bridge.db ".backup out.db"` по cron + копирование записей; восстановление проверяется в M6.

---

## 6. Доставка событий в CRM

### 6.1 Outbox

1. Событие **сначала** пишется в `outbox` (в той же транзакции, что и состояние вызова), потом отправляется.
2. Порядок: строго FIFO **внутри `call_id`** (одна «ниточка» на вызов), между вызовами — параллельно.
3. Ретраи: 1, 2, 4, 8, 16, 30, 60, 120, 300 с, джиттер ±20 %, TTL 24 ч (настраивается), затем `dead` + алерт.
4. `dedupe_key` защищает от повторной публикации при рестарте.
5. При недоступности CRM сервис продолжает принимать вызовы: буфер в SQLite, доставка догоняет.

### 6.2 Синхронный вызов `inbound_start`

Отдельный путь, минующий outbox (нужен ответ `to_ext`), но с записью попытки в журнал:
таймаут 2.5 с, 1 быстрый ретрай (0.3 с), при неудаче — fallback-маршрут. Дублирование в outbox
**не делается**, чтобы CRM не получила `inbound_start` дважды (иначе возможна повторная переадресация).

### 6.3 Разбор ответа

* HTTP 200 + `resp_status=ok` → успех.
* HTTP 200 + `code=401`/`resp_status=error` → ошибка конфигурации: **не ретраить**, алерт
  (кроме временных ошибок БД CRM — их отличить по тексту сложно, поэтому: 401/403 — стоп, остальное — ретрай).
* Таймаут/5xx/невалидный JSON → ретрай.
* Для `inbound_start` пустой/отсутствующий `to_ext` — норма, не ошибка.

### 6.4 Идемпотентность на стороне CRM

CRM обновляет `asteriskapi` по ключу `(type, extention, identity)` и историю — по `uid`,
поэтому повтор `dial_answer` безвреден; повтор `inbound_start` — потенциально вреден (повторная
переадресация). Поэтому `inbound_start` — строго «один раз», остальные — at-least-once.

---

## 7. Стенд и окружение

### 7.1 Фактическое состояние машины (проверено)

| Компонент | Состояние | Что делать |
|---|---|---|
| Python 3.13.5 | есть | ок |
| Docker 26.1.1, Compose v2.27 | клиент есть, **демон не запущен** | запустить Docker Desktop |
| WSL | **сломан**: `E_ACCESSDENIED` | `wsl --update`, `wsl --shutdown`, включить `VirtualMachinePlatform`, перезагрузка |
| VirtualBox 7.1.4 | есть | резервный путь |
| Asterisk | нет | развернуть |

Docker Desktop на Windows использует WSL2 — **это первая техническая задача M0**. Если WSL
не чинится (политики/антивирус), переходим на VirtualBox.

### 7.2 Три варианта развёртывания

| Вариант | Когда | Плюсы | Минусы |
|---|---|---|---|
| **A. Docker Desktop + свой образ Asterisk 22/24 LTS** | основной для разработки и CI | воспроизводимость, `compose up`, снапшоты конфигов | демон на Windows, UDP/RTP через NAT, образ надо собрать |
| **B. VirtualBox VM (Ubuntu 24.04) + Asterisk** | стенд с софтфонами, «как в проде», отладка SIP/RTP | bridged-сеть, изоляция, tcpdump | тяжелее, ручной провижининг |
| C. Asterisk нативно на Windows | — | — | не поддерживается, не рассматриваем |

**Продакшен — Linux** (systemd + uvicorn или Docker). По решению заказчика сервис **не обязан**
находиться на одном хосте с Asterisk, но это влечёт три следствия, которые надо заложить заранее:

1. **AMI — незашифрованный протокол** (логин и пароль открытым текстом). При выносе сервиса с хоста
   АТС обязателен туннель (WireGuard/IPsec) или `manager.conf` с `tlsbindaddr`; для ARI — HTTPS/WSS.
   Публиковать 5038/8088 в интернет нельзя.
2. **`/record` читает файлы с диска.** Если сервис не на хосте АТС, записи должны быть ему доступны:
   общая ФС, rsync-выгрузка или проксирование на файловый HTTP-сервер АТС. Это отдельный компонент
   эксплуатации и отдельный риск (R9).
3. **Латентность.** `to_ext` — синхронный запрос с бюджетом 2.5 с; +5–30 мс межхостового RTT не мешают,
   но при плохой сети таймаут надо поднимать, а вызов не должен «висеть».

**Рекомендация:** один Linux-VPS, на нём Asterisk и сервис; CRM — где угодно. Это дешевле и снимает
пункты 1–2. Отдельный хост для сервиса — если АТС уже стоит у заказчика и трогать её нельзя.

### 7.3 Топология compose

| Сервис | Порты | Назначение |
|---|---|---|
| `asterisk-lab` | 5060/udp+tcp, 5038 (AMI), 8088 (ARI), 10000-10100/udp | «наша» АТС |
| `asterisk-trunk` | 5062/udp | «провайдер»: эхо, IVR, занято, сброс — тесты без внешнего транка |
| `bridge` | 5095 | наш сервис |
| `mock-crm` | 8080 | приёмник событий с управляемыми сбоями |
| `sipp` (профиль) | — | генерация звонков в сценариях |

AMI/ARI публикуются только на `127.0.0.1`. RTP: диапазон 10000–10100, при нагрузке — расширить.

### 7.4 Софтфоны и автоматизация

* Ручные проверки: MicroSIP/Zoiper на хосте, регистрация на `asterisk-lab`.
* Автоматика: `sipp`-сценарии (входящий/исходящий/занято/нет ответа/перевод) + `pjsua` для
  «отвечающего оператора». Это основа регрессии: без неё каждый релиз — ручной прогон.
* `tools/mock_crm.py` — FastAPI: пишет события в файл, умеет `to_ext`, задержки, 500, 401.

### 7.5 Реальная CRM

Локальный OpenServer уже содержит `sm2027.crm` с рабочим `events.php`. Финальный E2E:
CRM `sip_host` → `http://127.0.0.1:5095`, `crmkey` — из настроек CRM.
Это проверяет не только контракт, но и реальную обработку (вставки в `asteriskapi`, `callhistory`).

### 7.6 Бюджетный SIP для тестов

Внешний транк нужен не для разработки, а для приёмки (M7). До неё всё покрывается локальным полигоном.

| Уровень | Что даёт | Стоимость | Когда нужен |
|---|---|---|---|
| Второй Asterisk в compose | DID-эмуляция, любой `dial_status`, очереди, IVR | 0 | M0–M6, CI |
| [sip2sip.info](https://sip2sip.info/) (AG Projects, с 2005) | реальная регистрация, NAT, codec negotiation, echo-тесты | 0 | M1–M2 |
| Провайдер с тестовым/триальным аккаунтом | настоящий SIP-trunk и исходящие в PSTN | от 0 до нескольких сотен ₽ | M7 |
| Российский DID | входящий номер «как у клиента» | идентификация + абонплата | пилот |

Кандидаты для внешнего теста — те, что уже интегрированы в CRM (`zadarma`, `novofon`, `sipnet`,
`telfin`, `uiscom`, `mango`): меньше сюрпризов с форматом CallerID и кодеками. Критерии выбора:
SIP-trunk с регистрацией, без абонплаты, оплата по минутам, произвольный CallerID, запись на стороне
провайдера не нужна.

Юридическая оговорка: выделение российской нумерации — услуга связи с идентификацией абонента
(ИП/юрлицо, паспортные данные). Для теста достаточно тестового номера провайдера или локального
DID-эмулятора; условия и цены проверять на момент закупки — они меняются.

---

## 8. Конфигурация Asterisk (что именно настраиваем)

1. **PJSIP**: транк провайдера (registration, `identify`), внутренние абоненты, `transport` (UDP/TCP).
2. **Диалплан**: `from-trunk` → `Stasis(crm_lookup)` → очередь/`Dial`; `from-internal`; `outbound`.
3. **Очереди** (`queues.conf`): ringall и roundrobin, `from_queue` = имя очереди.
4. **AMI**: отдельный пользователь, `permit=127.0.0.1/255.255.255.0`, `read=all`, `write=all` (минимизировать).
5. **ARI/HTTP**: `http.conf` + `ari.conf`, пользователь только для сервиса.
6. **Записи**: `MixMonitor` в `/var/spool/asterisk/monitor/YYYY/MM/DD/`,
   имя `external-{cid}-{callee}-{YYYYMMDD}-{HHMMSS}-{call_id}` / `transfer-{ts}.{seq}`.
7. **Формат записи**: WAV/GSM (совместимость с проигрывателем CRM), без транскодинга при разговоре.
8. **Безопасность**: TLS на транке (если провайдер), fail2ban, отдельные учётки, запрет `anonymous`.

---

## 9. Тестирование

### 9.1 Уровни

| Уровень | Что проверяет | Инструмент |
|---|---|---|
| Unit | парсеры AMI, маппинг полей, длительности, имена файлов | pytest |
| Contract | точный JSON событий и ответов API | pytest + mock-crm |
| Scenario E2E | реальные звонки через sipp на Asterisk | pytest + compose + sipp |
| Golden replay | проекция истории на фикстурах `devlogs/` | `tools/replay_fixtures.py` |
| Chaos | обрыв AMI, рестарт Asterisk, CRM 500/down, дубли | toxiproxy / скрипты |
| Load | 30–50 одновременных вызовов, RTP без потерь | sipp, `asterisk -rx "core show channels"` |

### 9.2 Матрица сценариев (минимум для приёмки)

| # | Сценарий | Ожидаемые события |
|---|---|---|
| 1 | Входящий, оператор ответил | inbound_start, dial_start, dial_answer, dial_end, inbound_end |
| 2 | Входящий, никто не ответил | …, dial_end(CANCEL/NOANSWER), inbound_end(noanswer=1) |
| 3 | Входящий, занято | dial_end(BUSY) |
| 4 | Входящий после очереди | from_queue заполнен |
| 5 | Переадресация на мобильный | direction=outbound у этапа |
| 6 | VIP: CRM вернула to_ext | звонок ушёл на указанный номер |
| 7 | CRM недоступна на inbound_start | обычный маршрут, ретрай |
| 8 | Исходящий, ответили | outbound_* + запись |
| 9 | Исходящий, не ответили | dial_end(NOANSWER) |
| 10 | Внутренний вызов | internal_* |
| 11 | Blind-перевод | transfer(blind), новые dial_* |
| 12 | Attended-перевод | transfer(attended), call_id_merged_to |
| 13 | Click-to-call | place_call ok, звонок состоялся |
| 14 | Запись готова | record_ready, URL скачивается |
| 15 | Дубли/потери событий | идемпотентность, нет двойных переадресаций |
| 16 | 50 одновременных вызовов | нет потерь событий, задержка < 1 с |

### 9.3 Golden-тест на фикстурах

Методика: `devlogs/callhistory.json` (1000 строк) и `events-06-12-2023.json` (3380 вызовов)
превращаются в **ожидаемые проекции**. Наш сервис, получив эквивалентный поток событий (в синтетическом
виде), должен дать те же строки с допуском: время ±1 с, порядок строк и `format` — точно, `recording_url`
сравнивается по структуре. Это ловит регрессии в проекции истории до того, как их увидит CRM.

Заготовка уже есть: `tools/verify_plan_claims.py` исполняет SQL-схему из §5.2 в SQLite и сверяет
все числовые утверждения плана с фикстурами (24 проверки, код возврата 0/1).

### 9.4 Definition of Done (общий)

* Все 16 сценариев зелёные в CI (compose поднимается с нуля).
* Golden-тест: расхождений 0 (кроме времени в допуске).
* 24 часа soak на стенде без утечек и «сирот» в БД.
* Логи содержат `call_id` во всех записях; инцидент разбирается за минуты.

---

## 10. Этапы

Оценки — человеко-дни для одного опытного разработчика, без учёта согласований.

| # | Этап | Работы | Артефакт | Критерий приёмки | pd |
|---|---|---|---|---|---|
| **M0** | Стенд и скелет | починить WSL/Docker; образ Asterisk; compose; локальный SIP-полигон (второй Asterisk); скелет репозитория; конфиг; логи | `docker compose up` поднимает АТС + mock-CRM | софтфон регистрируется, вызов идёт, AMI/ARI доступны | 3 |
| **M1** | Спайк достоверности | AMI+ARI клиенты; захват сырых событий; сценарии sipp; таблица маппинга; решение AMI/Stasis | `docs/event-mapping.md` + транскрипты | для сценариев 1–5 и 10 воспроизведены все поля контракта | 4 |
| **M2** | Ядро состояний и эмиттер | `Call`/`Leg`, автомат, дедуп, проекции | юнит- и контрактные тесты | события 1–5, 8–10 совпадают с контрактом | 6 |
| **M3** | Доставка в CRM | outbox, ретраи, порядок, `inbound_start` sync, обработка ошибок | mock-CRM + тесты сбоев | CRM-down не теряет события; дублей `inbound_start` нет | 3 |
| **M4** | API для CRM | `place_call`, `list`, `list_extra`, Basic-auth, форматы | OpenAPI + тесты | CRM `cdr.php` синхронизирует историю без ошибок | 4 |
| **M5** | Записи, очереди, переводы | MixMonitor, `record_ready`, `/record`, `from_queue`, transfers, `call_id_merged_to` | сценарии 6, 11–14 | запись скачивается, переводы размечены корректно | 5 |
| **M6** | Упрочнение и деплой | chaos, нагрузка, метрики, systemd/контейнер, бэкап, документация | runbook + CI | 16/16 сценариев, soak 24 ч, restore проверен | 4 |
| **M7** | Пилот | выбор бюджетного провайдера (§7.6), тестовый DID, реальный транк, CRM staging, приёмка, обучение | отчёт пилота | неделя без инцидентов, сверка с legacy | 5 |
| | **Итого** | | | | **34** |

Календарно: **6–7 недель** (критический путь — M1: если маппинг не сходится, дальше идти нельзя).
Параллелить можно M4 (API) и M5 (записи) после M2.

**Правило остановки:** в конце M1 — решение go/no-go по выбранной архитектуре (AMI+Stasis) с
письменным обоснованием в `docs/adr/0004-event-source.md` (ADR-0001–0003 уже приняты).

---

## 11. Риски

| # | Риск | Вер. | Влияние | Митигация |
|---|---|---|---|---|
| R1 | Маппинг AMI→события не покрывает перевод/очереди | средняя | высокое | спайк M1, ручные сценарии, запас на AGI/ARI |
| R2 | WSL/Docker на Windows не чинится | средняя | среднее | VirtualBox-стенд (вариант B) как fallback |
| R3 | RTP/NAT в Docker на Windows | средняя | среднее | узкий диапазон портов, тест с 2 софтфонами, при проблемах — VM |
| R4 | Расхождение с legacy-поведением (`direction`, порядок строк) | высокая | низкое | документировать, golden-тест, CRM эти поля не использует |
| R5 | Дубли событий → повторная переадресация | низкая | высокое | `inbound_start` строго один раз, dedupe_key |
| R6 | Часовые пояса (CRM naive, PBX UTC) | средняя | среднее | epoch в БД, tz тенанта в конфиге, тест на переход |
| R7 | Рост записей на диск | средняя | среднее | ретеншн, сжатие, мониторинг свободного места |
| R8 | Сложность трансферов (attended merge) | высокая | среднее | отдельный сценарий, `call_id_merged_to` как явный тест-кейс |
| R9 | Записи недоступны API, если сервис вынесен с хоста АТС | средняя | высокое | общая ФС / rsync / проксирование; проверка восстановления в M6 |

---

## 12. Открытые вопросы и принятые решения

### 12.1 Решено (08.12.2026)

| Вопрос | Решение |
|---|---|
| Владение маршрутизацией | Только наблюдение; диалплан и очереди остаются у заказчика. Перехват — `to_ext` и `place_call` (ADR-0001) |
| Многотенантность | Один экземпляр на одну CRM. `tenant` в БД и конфиге — чтобы не переделывать схему (ADR-0003) |
| Где продакшен | Linux, рядом с Asterisk не обязательно. По умолчанию — один VPS с АТС (ADR-0002) |
| Чем тестировать SIP | Локальный полигон; внешний аккаунт — только к приёмке (§7.6) |

### 12.2 Осталось выяснить (не блокирует M0–M2)

1. **Провайдер, транк, DID** — нужны к M7, не раньше. Достаточно одного тестового аккаунта.
2. **Записи**: локально + `/record` (по умолчанию) или объектное хранилище? Решение влияет на R9.
3. **Запись всех разговоров** или только внешних? Влияет на объём диска и нагрузку `MixMonitor`.
4. **Эксплуатация**: systemd-юнит или Docker на VPS? На архитектуру не влияет, влияет на runbook.
5. **Нагрузка**: сколько одновременных разговоров ожидается? Для старта закладываем «до 50».
6. **Совместимость**: подтверждаю по умолчанию побитовую совместимость с текущим API (13 колонок,
   `list_extra`) — иначе `cdr.php` сломается; если заказчик готов править CRM, набор полей можно упростить.

---

## 13. Структура репозитория

```
asteriskbridge/
├── pyproject.toml
├── config.example.yaml
├── src/asterisk_bridge/
│   ├── __main__.py
│   ├── config.py
│   ├── ami/           client.py protocol.py events.py
│   ├── ari/           client.py ws.py
│   ├── core/          state_machine.py mapping.py dialplan_actions.py recorder.py
│   ├── crm/           client.py outbox.py schemas.py
│   ├── api/           app.py routes_calls.py routes_records.py auth.py
│   ├── storage/       db.py models.py migrations/
│   └── observability/ logging.py metrics.py
├── deploy/
│   ├── docker-compose.yml
│   ├── asterisk/      pjsip.conf extensions.conf queues.conf manager.conf ari.conf http.conf
│   └── bridge/        Dockerfile
├── tools/             mock_crm.py replay_fixtures.py verify_plan_claims.py sipp/*.xml
├── tests/             unit/ contract/ scenarios/ fixtures/
└── docs/              event-mapping.md api.md runbook.md adr/
```

---

## 14. Первая неделя по дням

| День | Задача | Результат |
|---|---|---|
| 1 | Починить WSL/Docker; `python -m venv`; скелет репозитория; CI-заготовка | `pytest` и `ruff` зелёные |
| 2 | Образ Asterisk, compose, pjsip-абоненты, AMI/ARI-доступ | звонок между двумя софтфонами |
| 3 | AMI-клиент: login, события, reconnect; дамп в JSONL | сырой поток событий в файле |
| 4 | sipp-сценарии: inbound answer/noanswer/busy; mock-CRM | 3 сценария автоматизированы |
| 5 | Первый маппинг: `inbound_start`, `dial_start/answer/end`, `inbound_end`; сверка с фикстурой | `docs/event-mapping.md` v1, решение go/no-go |

---

### Приложение A. Что можно не делать

* Не писать CRM-часть — она есть.
* Не реализовывать `inbound_start`-переадресацию через отдельный «умный» IVR — только `to_ext`.
* Не делать веб-UI и админку в v1: конфиг YAML + логи.
* Не поддерживать Asterisk < 18: `DialEnd`/`continueInDialplan` требуют современных версий.

### Приложение B. Источники

* `docs/General_API_v0_2_6.md` — контракт.
* `asteriskpbx.md` — обзор ARI/AMI и версий Asterisk (24 LTS / 22 LTS).
* `sm2027.crm/content/pbx/asteriskapi/` — действующий потребитель (эталон поведения).
* `devlogs/` — реальные события и история за 05–06.12.2023.
* Asterisk docs: AMI Events (`DialBegin`, `DialEnd`, `BlindTransfer`, `AttendedTransfer`, `QueueCallerJoin`),
  ARI `Channels.continueInDialplan` (since 12.0.0).
