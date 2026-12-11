# Состояние проекта (10.12.2026)

## Где что работает

| Что | Где |
|---|---|
| VM | VirtualBox, Ubuntu 26.04, static `192.168.0.105` |
| Проект на VM | `/home/vboxuser/asteriskbridge` |
| Asterisk 24 | контейнер `ab-asterisk-lab`, SIP 5060, RTP 20000–20009 |
| Транк | Plusofon, `trunk/sip:201707.voice.plusofon.ru` — Registered |
| Сервис-мост | systemd `asterisk-bridge`, API `:5095`, AMI + ARI |
| CRM | `sm2027.crm` (OpenServer, Windows), ключ в `config.vm.toml` |
| Телефоны | 101 (PhonerLite), 102 (MicroSIP), сервер `192.168.0.105:5060` |

## Что проверено насквозь

- входящий с мобильного на DID `+7 342 248-65-83` → очередь → 101/102, запись, `record_ready`;
- CRM: буфер `app_asteriskapi` (DIALING → CONNECTED → COMPLETED), попап входящего, история
  `app_callhistory` с полем `file` — ссылкой на запись (HTTP 200, ~150 КБ);
- клик-ту-колл: CRM → `callto.php` → `/calls/place_call` → AMI Originate; внутренние звонки проходят;
- внутренние/исходящие события, очереди, blind- и attended-перевод (feature-код `*2`);
- outbox с ретраями, sweeper, бэкапы, `/status`;
- 136 автотестов, ruff чистый.

## Ограничения тестового периода

- **Исходящие на реальные номера**: провайдер отвечает `200 OK` и сразу сбрасывает —
  у Plusofon тестовый аккаунт физлица требует «Этикетку»/маркировку МАВ, недоступную на тесте.
  Принято условно: маршрут настроен и технически исправен.
- `call_id_merged_to` не формируется (Linkedid консультации = переводимый вызов).
- `autoCreateLead` в CRM отключён: модуль падает в `Leads::edit` на `getPath(null)`.

## Как вернуться

1. VM: `docker ps`, `systemctl is-active asterisk-bridge asterisk-bridge-backup.timer`,
   `curl -s -u asteriskapi:testpass http://127.0.0.1:5095/status`.
2. CRM: `http://sm2027.crm`, вход под `demo` (внутренний 102).
3. Если IP VM изменился — поправить `/etc/hosts` (`192.168.0.100 sm2027.crm`) и телефоны.
4. История в CRM тянется `cdr.php?force=1` (в бою — планировщиком CRM раз в 5 минут).

## Секреты

В репозиторий **не попадают**: `config.toml`, `config.vm.toml`, `var/`, `devlogs/`, записи.
В `deploy/asterisk/lab/pjsip.vm.conf` параметры транка заменены заглушками —
реальные логин/пароль Plusofon хранятся только на VM.

## Следующие шаги

1. Активировать у провайдера исходящие (маркировка/боевой аккаунт).
2. Настроить в CRM обязательные поля заявки и вернуть `autoCreateLead`.
3. Несколько DID: заменить константу `__CRM_DID` в диалплане таблицей соответствия.
4. TLS для API и смена паролей (SIP-аккаунт Plusofon светился в переписке).