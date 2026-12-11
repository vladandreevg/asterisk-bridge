# Подключение к CRM SalesMan (sm2027.crm)

Проверено на локальной CRM 2027 (OpenServer, Windows) с реальным транком Plusofon.

## Что настроить в CRM

1. **Настройки → Телефония → Asterisk (API)**:
   - Хост: `http://<адрес сервиса>:5095`
   - Пользователь/пароль: из `[service.api_auth]` конфига сервиса
   - `sip_context` — **обязательно**: список DID через запятую (для входящих).
     Пустое значение модуль трактует как фильтр из пустой строки и **игнорирует все события**.
2. **Сотрудники**: в карточке сотрудника заполнить «Внутренний номер» (`phone_in`),
   иначе события не сопоставляются с пользователем (в CRM это отдельное поле, не логин).
3. **Ключ CRM API** — `settings.api_key`; этот же ключ в `[tenants.main] crm_key`.

## Что настроить в сервисе

```toml
[tenants.main]
crm_base_url = "http://sm2027.crm"                       # имя из /etc/hosts
crm_key = "<api_key из CRM>"
events_path = "/content/pbx/asteriskapi/events.php"      # путь модуля CRM
```

Если CRM доступна только по имени (vhost OpenServer), на хосте сервиса добавьте
`<IP Windows> sm2027.crm` в `/etc/hosts` и разрешите OpenServer слушать LAN-адрес.

## Граб­ли, на которые уже наступили

| Симптом | Причина | Решение |
|---|---|---|
| CRM «молчит», события не появляются | `Content-Type: application/json; charset=utf-8` | модуль сравнивает строку целиком — отправлять ровно `application/json` (исправлено в коде) |
| события игнорируются (`ignore:true`) | пустой `sip_context` | вписать DID |
| вставка в буфер падает молча | таблица `asteriskapi` со старой схемой: `status INT`, `comment VARCHAR(255)` | `MODIFY status VARCHAR(50), MODIFY comment TEXT` |
| `Unknown column 'extention'` | в модуле колонка с опечаткой `extention`, в таблице `extension` | переименовать колонку в `extention` |
| в буфере «обрезанный» номер `7342248658` | в события попадал DID вместо внутреннего номера | исправлено в маппере: `dial_answer`/`dial_end` несут номер этапа |
| `file` в истории пустой | API всегда отдавал пустой `recording_url` | URL хранится в БД и отдаётся в `/calls/list_extra` |
| `cdr.php` отвечает «Запрос уже активен» | троттлинг 5 минут + залипший флаг `cash/pbx.log` | запускать с `?force=1`; при залипании обнулить флаг |

## Попап входящего звонка

`peers.php?action=getIncoming` отдаёт строки буфера, где `extention` = внутренний номер
**текущего сотрудника** и статус `INCOMING`/`DIALING`. Если окно пустое:

1. проверить, что в карточке сотрудника заполнен «Внутренний номер» (`phone_in`);
2. посмотреть в браузере (F12 → Network) ответ `peers.php` — при 500 читать тело;
3. частая причина 500 — опция **«Сборщик заявок»** (`customsettings.tip='sip'`,
   `params.autoCreateLead: yes`): `peers.php` вызывает `Leads::autoLeadCreate`, а тот падает
   в `Leads::edit` на `getPath(null)` (не настроены обязательные поля заявки).
   Для теста — `autoCreateLead: no` и сброс кэша `cash/settings.all.json`.

## Клик-ту-колл

Кнопка звонка в CRM → `callto.php` → `callOriginate()` → наш `POST /calls/place_call`
с полями `call_first_num` и `connect_with_num`. Сервис поднимает вызов через AMI
(`Originate` + `Dial`), сначала звонит оператору, после ответа — абоненту.

## Синхронизация истории

`cdr.php` забирает `/calls/list_extra` и складывает в `app_callhistory`
(`uid`, `res`, `sec`, `file` = ссылка на запись). Запускается планировщиком CRM;
для немедленной проверки — `GET .../cdr.php?crmkey=<ключ>&force=1`.

## Проверено end-to-end

- входящий на DID → буфер CRM: `DIALING → CONNECTED → COMPLETED`, `extention=102`;
- история: `res=ANSWERED`, `sec`, `dst=102`, `file` — рабочий URL записи (HTTP 200, ~148 КБ).
