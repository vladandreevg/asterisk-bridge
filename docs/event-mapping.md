# Маппинг AMI → контракт «Asterisk API» (v1, M1)

Снято на живом Asterisk 24.0.0 (стенд `deploy/docker-compose.yml`).
Фикстура: `tests/fixtures/ami/dial_outcomes.json` (30 событий, 3 звонка, сняты `tools/capture_events.py`).

## Правила

| AMI-событие | Условие | Контрактное событие |
|---|---|---|
| `DialBegin` | есть `Channel`/`Uniqueid` и `DestUniqueid` | `{dir}_start` (один раз на вызов) + `{dir}_dial_start` |
| `DialBegin` | только `Dest*` (порождение канала через Originate) | игнорируется |
| `DialEnd` | `DialStatus=ANSWER` | `{dir}_dial_answer` (+ `wait_duration`) |
| `DialEnd` | любой другой статус | запоминается, событие не шлётся |
| `Hangup` | канал этапа | `{dir}_dial_end` (+ `talk_duration`) |
| `Hangup` | корневой канал (`Uniqueid == call_id`) | сначала закрываются этапы, затем `{dir}_end` |

Ключевые поля:

| Поле контракта | Источник |
|---|---|
| `call_id` | `Linkedid` первого этапа (устойчив для всех каналов вызова) |
| `dial_id` | `{call_id}_{N}`, N — порядковый номер этапа в вызове |
| `call_cid_num` / `call_callee_num` | `CallerIDNum` / `DestExten` первого этапа |
| `cid_num` / `callee_num` | то же на конкретном этапе |
| `call_start_time`, `dial_start_time` | время получения AMI-события (epoch, сек) |
| `dial_answer_time` | время `DialEnd(ANSWER)` |
| `dial_end_time` | время `Hangup` канала этапа |
| `wait_duration` | `answer - start` (для неотвеченного — `end - start`) |
| `talk_duration` | `end - answer`, иначе 0 |
| `dial_status` | `DialStatus` как есть (`ANSWER`, `BUSY`, `CANCEL`, `CONGESTION`, `NOANSWER`) |
| `noanswer` | 1, если ни один этап не получил `ANSWER` |
| `has_record` | 0 (записи — M5) |

## Что показал захват

1. **Originate порождает «фантомный» `DialBegin`** без `Channel`/`Uniqueid` — если его не отфильтровать,
   на каждый звонок появится лишний этап.
2. **`DialEnd` наступает в момент ответа**, а не в момент отбоя: `ANSWER` приходит сразу,
   а разговор заканчивается по `Hangup`. Поэтому `dial_end` строится по `Hangup`, а не по `DialEnd`.
3. **`DialStatus` — дословно словарь контракта**: `ANSWER / BUSY / CONGESTION` совпали один в один
   (это же и было гипотезой M1, теперь подтверждено на живых событиях).
4. **`call_id` = `Linkedid`**, а не `Uniqueid` корневого канала: у Local-каналов два плеча с разными
   `Uniqueid`, и `Linkedid` — единственная общая точка.
5. `CallerIDNum` для исходящих этапов приходит как `<unknown>` → нормализуется в пустую строку.

## Входящий вызов: Stasis-хук + ARI

1. Диалплан `from-trunk`: `Stasis(crm_lookup)` на входе.
2. Сервис получает `StasisStart`, регистрирует вызов (`register_inbound`) и отправляет `inbound_start`
   с `did`, `call_cid_num`, `call_callee_num`.
3. CRM отвечает `to_ext`. Сервис ставит переменную канала `CRM_TO_EXT` (ARI `POST /channels/{id}/variable`)
   и возвращает канал в диалплан (`POST /channels/{id}/continue`).
4. Диалплан: `GotoIf($["${CRM_TO_EXT}" != ""]?toext,${CRM_TO_EXT},1)` — важен формат
   `context,extension,priority`: вариант `?toext,1` уводит на exten с именем `toext`, и вызов падает.
5. `DialBegin` из этого же канала приходит с тем же `Linkedid` и привязывается к созданному вызову;
   направление этапа (`direction`) считается отдельно от `call_direction` (переадресация на транк → `outbound`).

Проверено на живом SIP-входе (trunk → lab): `inbound_start → inbound_dial_start → inbound_dial_answer
→ inbound_dial_end → inbound_end`, один `call_id`, `did=101`, `talk_duration ≈ 4 с`.
Фикстуры: `tests/fixtures/ami/inbound_sip.json`, `inbound_calls.json`.

**Грабли:** если генерировать входящий через `channel originate Local/...`, половинки Local-канала получают
разные `Linkedid` — входящий и переадресованный этап распадаются на два вызова. Для проверки входящих
нужен реальный SIP-путь (в стенде — trunk → lab).

## Внутренний вызов

Снято на реальном звонке 102 (MicroSIP) → 101 (тестовый UA):

```
DialBegin  Channel=PJSIP/102-00000001  DestChannel=PJSIP/101-00000002  DialString="101"  Linkedid=1796725421.1
DialEnd    DialStatus=CANCEL
```

Правила определения направления этапа (`classify`):

| Признак | Направление |
|---|---|
| `DialString` содержит `@trunk…` | `outbound` |
| вызов уже известен (inbound/outbound/internal) | этап наследует `call_direction` |
| `Channel` и `DestChannel` — `PJSIP/…` или `Local/…` | `internal` |
| иначе | `inbound` |

Важно: `DialString` внутреннего этапа — это **голый номер** (`101`), а не `PJSIP/101`;
ориентироваться на префикс `PJSIP/` в `DialString` нельзя.
Быстрый отбой до ответа даёт `DialStatus=CANCEL` (а не `NOANSWER`).

Проверено и с ответом (101 PhonerLite → 102 MicroSIP): `internal_start → internal_dial_start →
internal_dial_answer (wait 6.3 с) → internal_dial_end (talk 32 с) → internal_end (noanswer=0)`.
Фикстура: `tests/fixtures/ami/internal_answer.json`.

Особенность NAT: PhonerLite регистрируется с контактом вида `172.28.0.1:57020` (адрес docker-шлюза),
поэтому входящие на такой номер могут не доходить, а отбой иногда не долетает — в тесте вызов
пришлось завершать через CLI. Для входящих на софтфон указывайте в нём SIP-сервер по LAN-адресу.

Для проверки без второго телефона есть `tools/fake_ua.py` — регистрируется как абонент
и отвечает на INVITE без звука (`a=inactive`).

## Очередь

Снято на реальном вызове `Local/12@queue-test → Queue(7911)` (ringall, два абонента):

```
QueueCallerJoin  Queue=7911  Channel=Local/…;2  Linkedid=1796733456.7
DialBegin        Channel=Local/…;2  DestChannel=PJSIP/101  DialString=PJSIP/101  DestExten=s
DialBegin        Channel=Local/…;2  DestChannel=PJSIP/102  DialString=PJSIP/102  DestExten=s
```

Правила:

* `QueueCallerJoin` запоминает очередь по `call_id` (`Linkedid`), последующие этапы получают `from_queue`;
* у этапов очереди `DestExten = "s"`, а номер агента приходит в `DestCallerIDNum` — он приоритетнее;
* ringall даёт **несколько параллельных этапов** с одним `Channel`; каждый получает свой `dial_id`.

Фикстура: `tests/fixtures/ami/queue_call.json`.

## Перевод (blind)

Снято на реальном событии AMI (перевод через `BlindTransfer` во время звонка 101↔102):

```
BlindTransfer Result=Success
  TransfererChannel=PJSIP/101-…  TransfererCallerIDNum=101  TransfererLinkedid=1796736119.6
  TransfereeChannel=PJSIP/102-…  TransfereeCallerIDNum=102
  Extension=91001  Context=from-internal
```

Маппинг в контракт:

| Поле контракта | Источник |
|---|---|
| `transfer_type` | `blind` |
| `transfer_answered` | `0` |
| `xfered_by_num` | `TransfererCallerIDNum` |
| `cid_num` | `TransfereeCallerIDNum` (кого переводят) |
| `callee_num` | `Extension` (кому переводят) |
| `xfer_time` | время получения события |
| `call_id` | `TransfererLinkedid` |

Событие отправляется только при `Result=Success` (при `Invalid` — игнорируется).
После перевода уход инициатора не закрывает вызов: он продолжается у адресата.

`Result=Invalid` встречается, если переводить канал, который не в бридже — в отладке это
важно: телефон, который «не переводит», может просто не отправлять REFER.

## Перевод (attended)

Снято на реальном переводе с телефона через feature-код `*2` (101 переводит 102 на 105):

```
AttendedTransfer Result=Success IsExternal=No
  OrigTransfererCallerIDNum=101   OrigTransfererChannel=PJSIP/101-…
  TransfereeCallerIDNum=102       TransfereeChannel=PJSIP/102-…  TransfereeLinkedid=1796813256.0
  TransferTargetCallerIDNum=105   TransferTargetChannel=Local/105@…
```

| Поле контракта | Источник |
|---|---|
| `transfer_type` | `attended` |
| `transfer_answered` | `1` |
| `xfered_by_num` | `OrigTransfererCallerIDNum` |
| `cid_num` | `TransfereeCallerIDNum` |
| `callee_num` | `TransferTargetCallerIDNum` |
| `call_id` | `TransfereeLinkedid` |

**Отклонение от контракта:** `call_id_merged_to` не формируется. Asterisk присваивает
консультационному вызову тот же `Linkedid`, что и переводимому, поэтому в нашей модели
(где `call_id` = `Linkedid`) это один вызов, а не два — «сливать» нечего. CRM это поле
не использует (в `events.php` его нет). Если понадобится буквальное соответствие,
нужно вести отдельный `call_id` по каналу консультации, а не по `Linkedid`.

Фикстура: `tests/fixtures/ami/attended_transfer.json`.

## Ограничения v1 (следующий шаг M1)

* Входящие (`inbound_*`) не покрыты: нужен Stasis-хук и `from-trunk`, сейчас в фикстуре только Dial.
* `from_queue` — по `QueueCallerJoin`/`AgentConnect`, ещё не реализовано.
* Переводы (`transfer`, `call_id_merged_to`), записи (`record_ready`) — M5.
* Направление вызова определяется эвристикой по `DialString`/`Channel`; для входящих будет уточнено.
* Внутренний вызов без зарегистрированных абонентов не воспроизведён — нужен софтфон или sipp.
