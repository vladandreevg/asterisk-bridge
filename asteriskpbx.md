<img src="https://frontend-cdn.perplexity.ai/_agi_assets/marketing/hub/brand/logos/2026-10-21/perplexity-horizontal-lockup-offblack.png" style="height:48px;margin-right:32px"/>

# Какая сейчас актуальная версия asterisk pbx?

Актуальная основная версия — **Asterisk 24.0.0**, выпущенная 5 ноября 2026 года. Это новая **LTS**-ветка с полной поддержкой до октября 2030 года.[^1_1][^1_2]

## Что выбрать

| Ветка | Последняя версия | Статус | Кому подходит |
| :-- | --: | :-- | :-- |
| **24.x** | 24.0.0 | LTS, полная поддержка до 2030 | Новые развёртывания, если нужна самая свежая LTS |
| **23.x** | 23.6.0 | Standard, полная поддержка до 2027 | Новые системы, которым не критична долгая LTS |
| **22.x** | 22.12.0 | LTS, полная поддержка до 2029 | Продакшн, где важнее зрелость и стабильность |
| **20.x** | 20.21.0 | LTS, полная поддержка до 2027 | Существующие инсталляции на 20-й ветке |
| **21.x** | 21.12.3 | Только security fixes | Не рекомендуется для новых проектов |

Официальная таблица релизов указывает Asterisk 24 LTS как полностью поддерживаемую, а 23 и 22 — как активные поддерживаемые ветки.[^1_2][^1_3]

## Практическая рекомендация

- Для **новой АТС** я бы выбрал **Asterisk 24 LTS**.
- Для **боевого сервера**, где важнее проверенная экосистема модулей и интеграций, разумный вариант — **Asterisk 22 LTS**.
- Для корпоративных развёртываний также можно рассмотреть **Certified Asterisk 22.8-cert6** — это сертифицированная сборка, выпущенная 20 ноября 2026 года.[^1_4][^1_1]

Не стоит начинать новый проект на Asterisk 18 или 19: они уже достигли конца жизненного цикла.[^1_2]

<span style="display:none">[^1_10][^1_5][^1_6][^1_7][^1_8][^1_9]</span>

<div align="center">⁂</div>

[^1_1]: https://www.asterisk.org/downloads/news/

[^1_2]: https://docs.asterisk.org/About-the-Project/Asterisk-Versions/

[^1_3]: https://www.asterisk.org/downloads/asterisk/all-asterisk-versions/

[^1_4]: https://github.com/asterisk/asterisk/releases

[^1_5]: https://tracker.debian.org/pkg/asterisk

[^1_6]: https://ru.wikipedia.org/wiki/Asterisk

[^1_7]: http://www.asterisk.ru/knowledgebase/Asterisk

[^1_8]: https://habr.com/ru/articles/1104792/

[^1_9]: https://www.asterisk.org/

[^1_10]: https://community.asterisk.org/c/asterisk/asterisk-news/29


---

# Есть необходимость сделать интеграцию crm с asterisk. Есть ли какой-нибудь api, чтобы ловить события и преобразовывать их в понятный по смыслу массив данных?

Да. Для интеграции CRM с Asterisk лучше всего использовать **ARI (Asterisk REST Interface)**: он отдаёт события в **JSON по WebSocket**, а REST API позволяет управлять каналами, мостами, playback и записями. Это наиболее удобный вариант, если вы хотите получить «понятный по смыслу» поток событий для CRM.[^2_1][^2_2][^2_3]

## Два основных API

| API | Формат событий | Как получать | Когда выбирать |
| :-- | :-- | :-- | :-- |
| **ARI + Stasis** | JSON | WebSocket `/ari/events` + REST | Рекомендуемый вариант для CRM-интеграций, IVR, call-центров, ботов |
| **AMI** | Текстовые пары `Key: value` | TCP-подключение к Manager Interface | Быстрая интеграция с существующим dialplan; больше «сырых» событий |

AMI по-прежнему подходит, но его события нужно дополнительно парсить и нормализовать. Внутри Asterisk и AMI, и ARI опираются на общий событийный механизм Stasis; ARI уже предоставляет события в JSON.[^2_4][^2_5]

## Рекомендуемая схема: ARI

1. В `extensions.conf` направляйте нужные вызовы в приложение `Stasis()`:

```ini
[from-trunk]
exten => _X.,1,NoOp(Incoming call)
 same => n,Stasis(crm_bridge,${CALLERID(num)},${EXTEN})
 same => n,Hangup()
```

Когда канал попадает в `Stasis(crm_bridge)`, Asterisk передаёт управление вашему ARI-приложению и отправляет `StasisStart`.[^2_3][^2_6]
2. Ваш сервис подключается к WebSocket:

```text
ws://asterisk:8088/ari/events?app=crm_bridge&api_key=user:password
```

Эндпоинт `GET /ari/events` специально предназначен для подписки на события через WebSocket.[^2_7][^2_1]
3. Сервис получает JSON-события: `StasisStart`, `ChannelStateChange`, `ChannelDialplan`, `BridgeCreated`, `ChannelEnteredBridge`, `ChannelLeftBridge`, `StasisEnd`, `ChannelDestroyed` и т. п.[^2_3]
4. Сервис нормализует их в модель для CRM, например:
```json
{
  "event": "call.started",
  "call_id": "1733580000.123",
  "direction": "inbound",
  "from": "+73422000000",
  "to": "100",
  "channel": "PJSIP/trunk-00000001",
  "started_at": "2026-12-07T20:05:12+05:00",
  "crm": {
    "contact_phone": "+73422000000",
    "responsible_user_id": 42,
    "deal_id": 1873
  }
}
```

Затем на завершении вызова формируется единая карточка:

```json
{
  "event": "call.finished",
  "call_id": "1733580000.123",
  "status": "answered",
  "duration_sec": 87,
  "wait_sec": 4,
  "recording_url": "https://crm.example/recordings/1733580000.123.mp3",
  "agent": "101",
  "finished_at": "2026-12-07T20:06:43+05:00"
}
```


## Что можно «поймать»

Через ARI обычно собирают такие бизнес-события:

- **Входящий/исходящий вызов начался** — `StasisStart`, данные caller ID, набранного номера, канала.
- **Вызов answered / no-answer / busy / failed** — по состоянию канала и причине завершения.
- **Агент принял вызов** — создание bridge и вход второго канала.
- **Перевод, удержание, конференция** — события каналов и мостов.
- **Завершение вызова** — `StasisEnd` / `ChannelDestroyed`, длительность и причина.
- **Запись разговора** — можно запускать recording через ARI REST и затем передавать CRM ссылку на файл.
- **Dialplan-контекст** — например, передавать в CRM тег «новый лид», «поддержка», «повторный клиент» через аргументы `Stasis()`.

ARI работает с примитивами Asterisk — каналами, мостами, endpoint’ами и медиа — и передаёт их состояние в JSON-событиях.[^2_2][^2_5]

## Важный нюанс

Не стоит пытаться «ловить всё» напрямую из CRM: лучше сделать небольшой **integration service** между Asterisk и CRM:

```text
Asterisk ARI WebSocket → Integration service → CRM webhook/API
```

Сервис должен:

- держать постоянное WebSocket-подключение и автоматически переподключаться;
- сопоставлять `channel.id` / `bridge.id` с внутренним `call_id`;
- собирать события одного звонка в единую сессию;
- отправлять в CRM только осмысленные события: `call.started`, `call.answered`, `call.finished`;
- хранить записи и статусы до подтверждения доставки в CRM;
- логировать необработанные события для отладки.


## Когда выбрать AMI

AMI уместен, если у вас уже есть готовый dialplan и нужно лишь наблюдать за звонками без глубокого управления логикой вызова. Он отправляет события об изменениях в Asterisk, но формат — текстовый протокол Manager Interface, а не готовый JSON.[^2_8][^2_9]

Для новой интеграции я бы выбрал **ARI + Stasis + отдельный сервис-коннектор**: он даст чистые JSON-события, надёжную модель звонка и возможность не только читать события, но и программно отвечать, переводить, записывать и управлять вызовом.[^2_1][^2_3]

<span style="display:none">[^2_10][^2_11][^2_12][^2_13][^2_14][^2_15]</span>

<div align="center">⁂</div>

[^2_1]: https://docs.asterisk.org/Latest_API/API_Documentation/Asterisk_REST_Interface/Events_REST_API/

[^2_2]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-REST-Interface-ARI/

[^2_3]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-REST-Interface-ARI/Getting-Started-with-ARI/

[^2_4]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/AMI-v2-Specification/

[^2_5]: https://docs.asterisk.org/Configuration/Interfaces/

[^2_6]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-REST-Interface-ARI/Asterisk-Configuration-for-ARI/

[^2_7]: https://docs.asterisk.org/Asterisk_20_Documentation/API_Documentation/Asterisk_REST_Interface/Events_REST_API/

[^2_8]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-Manager-Interface-AMI/The-Asterisk-Manager-TCP-IP-API/

[^2_9]: http://asteriskdocs.org/en/3rd_Edition/asterisk-book-html-chunk/AMI_id248378.html

[^2_10]: https://docs.asterisk.org/Configuration/Interfaces/Asterisk-REST-Interface-ARI/ARI-REST-over-WebSocket/

[^2_11]: https://docs.asterisk.org/Asterisk_21_Documentation/API_Documentation/Asterisk_REST_Interface/Events_REST_API/

[^2_12]: https://docs.asterisk.org/Latest_API/API_Documentation/AMI_Actions/Events/

[^2_13]: https://docs.asterisk.org/Certified-Asterisk_22.8_Documentation/API_Documentation/Asterisk_REST_Interface/Events_REST_API/

[^2_14]: https://www.asterisk.org/ari-rest-over-websocket/

[^2_15]: https://docs.asterisk.org/Development/Roadmap/Asterisk-11-Projects/AMI-Event-Documentation/

