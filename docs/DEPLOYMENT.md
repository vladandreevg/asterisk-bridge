# Развёртывание в бою (Asterisk уже существует)

> Не разбираетесь в Asterisk? Начните с [INSTALL_SIMPLE.md](INSTALL_SIMPLE.md) —
> она подскажет, какая инструкция подходит: [INSTALL_FULL.md](INSTALL_FULL.md)
> (АТС нет) или [INSTALL_EXISTING_PBX.md](INSTALL_EXISTING_PBX.md) (АТС уже есть).

Документ описывает установку **только сервиса-моста**. Существующую АТС не переписываем:
в диалплан добавляются три вещи (Stasis-хук, контекст `toext`, `MixMonitor`), всё остальное —
очереди, IVR, транки — остаётся за телефонистом.

## 0. Что разворачиваем

| Компонент | Куда |
|---|---|
| Сервис `asterisk-bridge` (Python) | Linux-хост: рядом с АТС (рекомендуется) или отдельно |
| БД SQLite + outbox | локальный диск сервиса |
| API для CRM (`/calls/list`, `/calls/list_extra`, `/calls/place_call`, `/record`, `/status`) | reverse proxy с TLS |
| Записи | читаются из каталога Asterisk (локально/NFS/rsync) |

## 1. Требования

- Linux, Python **3.11+** (проверено на 3.13), systemd.
- Asterisk **18+** (нужны `DialEnd`, `continueInDialplan`, `BlindTransfer`/`AttendedTransfer`).
- Сетевая доступность: AMI 5038 и ARI 8088 (локально или через приватную сеть/VPN), HTTP до CRM.
- Чтение каталога записей Asterisk (`/var/spool/asterisk/monitor` по умолчанию).
- Свободное место под записи и БД; бэкап-каталог.

## 2. Топология

**A. Сервис на хосте АТС (рекомендуется).** AMI/ARI — по localhost, записи — локальный каталог,
нет проблем с доступом к файлам и латентностью. Минус: сервис делит ресурсы с АТС.

**B. Отдельный хост.** Плюс: изоляция и независимые обновления. Требуется:
- AMI через WireGuard/IPsec (или `manager.conf` + `tlsbindaddr`), ARI — HTTPS/WSS;
- записи: NFS-монтирование `monitor` или rsync-выгрузка на хост сервиса (каталог = `recording_root`);
- таймаут `to_ext` поднять до 4 с при RTT > 50 мс.

## 3. Изменения на стороне Asterisk (силами телефониста)

### 3.1 AMI

`/etc/asterisk/manager.conf`:
```ini
[bridge]
secret = <случайный пароль>
read = all
write = all
permit = 127.0.0.1/255.255.255.0     ; или IP хоста сервиса / VPN-подсеть
```
Порт 5038 наружу не публиковать.

### 3.2 ARI

`http.conf`: `enabled=yes`, `bindaddr=127.0.0.1`, `bindport=8088`.
`ari.conf`:
```ini
[bridge]
type = user
read_only = no
password = <случайный пароль>
```

### 3.3 Диалплан (три вставки)

1. Точка принятия решения по `to_ext` — на входе входящего вызова:
```ini
[from-trunk]
exten => _X.,1,NoOp(Inbound ${CALLERID(num)} -> ${EXTEN})
 same => n,Set(__CRM_DID=${EXTEN})
 same => n,Stasis(crm_lookup)
 same => n,GotoIf($["${CRM_TO_EXT}" != ""]?toext,${CRM_TO_EXT},1)
 same => n,<дальше существующая маршрутизация: Queue/IVR/Dial>
```
2. Контекст переадресации по ответу CRM:
```ini
[toext]
exten => _X.,1,Dial(PJSIP/${CRM_TO_EXT},30,tT)
 same => n,Hangup()
```
3. Запись разговора (имя содержит `call_id`, по нему сервис находит файл):
```ini
 same => n,Set(__MON_NAME=external-${CALLERID(num)}-${EXTEN}-${STRFTIME(${EPOCH},,%Y%m%d-%H%M%S)}-${CHANNEL(linkedid)})
 same => n,MixMonitor(${MON_NAME}.wav,b)
```
Эти строки можно поставить в существующем контексте — остальную логику не трогать.

> Важно: `GotoIf` требует формат `context,extension,priority` (`?toext,${CRM_TO_EXT},1`),
> иначе вызов уйдёт на несуществующий exten. Проверено на живом стенде.

## 4. Установка сервиса

```bash
sudo useradd -r -m -d /opt/asterisk-bridge bridge
sudo mkdir -p /opt/asterisk-bridge /etc/asterisk-bridge /var/lib/asterisk-bridge \
              /var/log/asterisk-bridge /var/backups/asterisk-bridge
sudo chown -R bridge:bridge /opt/asterisk-bridge /etc/asterisk-bridge \
              /var/lib/asterisk-bridge /var/log/asterisk-bridge

# код (git/tar) в /opt/asterisk-bridge
cd /opt/asterisk-bridge
sudo -u bridge python3 -m venv .venv
sudo -u bridge .venv/bin/pip install -e .

sudo -u bridge cp config.production.example.toml /etc/asterisk-bridge/bridge.toml
sudo -u bridge chmod 600 /etc/asterisk-bridge/bridge.toml   # секреты
# заполнить: crm_base_url, crm_key, пароли AMI/ARI, public_base_url, recording_root

sudo -u bridge .venv/bin/python -m asterisk_bridge init-db --db /var/lib/asterisk-bridge/bridge.db
```

systemd-юнит рассчитан на `User=bridge`, `/opt/asterisk-bridge` и
`/etc/asterisk-bridge/bridge.toml`. Если у вас другая раскладка — поправьте `User`,
`WorkingDirectory` и `ExecStart` в юните перед запуском:
```bash
sudo cp deploy/systemd/asterisk-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now asterisk-bridge
systemctl is-active asterisk-bridge
```

Если сервис **не** на хосте АТС — смонтировать записи и указать каталог в `recording_root`:
```
# NFS:
pbx:/var/spool/asterisk/monitor  /mnt/asterisk-monitor  nfs  ro,soft,timeo=50  0 0
# или rsync-выгрузка каждые 30 с (cron/systemd timer) в /mnt/asterisk-monitor
```

## 5. Публикация API

Слушаем `127.0.0.1:5095`, наружу — reverse proxy с TLS. Пример Caddy:
```
pbx-bridge.example.com {
    reverse_proxy 127.0.0.1:5095
    # доступ к API только из CRM
    @crm remote_ip 203.0.113.10/32
    handle @crm { reverse_proxy 127.0.0.1:5095 }
    respond 403
}
```
`public_base_url` в конфиге должен совпадать с внешним адресом — от него строятся ссылки на записи.

## 6. Сторона CRM

1. Настройки SIP: `host = https://pbx-bridge.example.com`, `user`/`secret` = `service.api_auth`.
2. `crmkey` в CRM должен совпадать с `tenants.main.crm_key`.
3. События идут в `POST {crm}/calls/events?crmkey=...`; история забирается CRM-скриптом (`cdr.php`)
   через `GET /calls/list_extra`.
4. Если CRM доступна только по имени (vhost), добавьте запись в `/etc/hosts` хоста сервиса.

## 7. Безопасность (чек-лист)

- [ ] 5038 и 8088 не видны из интернета (проверить `ss -lntup`, firewall);
- [ ] AMI/ARI-пароли случайные, в конфиге `600`, не в git;
- [ ] API только за TLS, Basic-auth, ограничение по IP CRM;
- [ ] отдельный системный пользователь `bridge` без sudo;
- [ ] fail2ban на SIP (на стороне АТС);
- [ ] бэкапы БД и записей (таймер), проверка восстановления раз в квартал;
- [ ] логи содержат `call_id`, но не секреты.

## 8. Обновление

```bash
cd /opt/asterisk-bridge && sudo -u bridge git pull   # или распаковать архив
sudo -u bridge .venv/bin/pip install -e .
sudo systemctl restart asterisk-bridge
curl -s -u asteriskapi:<пароль> http://127.0.0.1:5095/status
```

Откат: `git checkout <tag>`, `pip install -e .`, рестарт. Схема БД миграций пока не имеет —
перед обновлением сделать бэкап `bridge.db`.

## 9. Эксплуатация

| Что | Команда/место |
|---|---|
| Статус счётчиков | `curl -u ... /status` (`outbox_dead` должен быть 0) |
| Логи | `journalctl -u asterisk-bridge -f` |
| Зависшие вызовы/каналы | sweeper раз в 5 минут (лог `sweeper: ...`) |
| Бэкапы | `/var/backups/asterisk-bridge`, таймер `asterisk-bridge-backup.timer` |
| Диск записей | `df -h`, ретеншн настраивается на стороне АТС/скриптом |

## 10. Приёмочный чек-лист (прод)

1. `pjsip show endpoints` — абоненты и транк зарегистрированы.
2. Входящий на DID: событие в CRM, карточка создаётся; `to_ext` работает.
3. Исходящий: дозвон, `dial_status=ANSWER`, запись > 100 КБ, `/record` отдаёт файл.
4. Пропущенный: `noanswer=1`.
5. `cdr.php` в CRM синхронизирует историю (200 на `/calls/list_extra`).
6. Остановить CRM на 2 минуты — события копятся, после подъёма доставляются.
7. Рестарт Asterisk — мост переподключается (`ami: connected`), вызовы не теряются.
8. `/status`: `outbox_dead = 0`, `outbox_pending` близко к 0.

## 11. Мощности (ориентиры)

- G.711 без транскодинга: 1 vCPU / 1 ГБ RAM держит десятки одновременных вызовов;
  узкое место — диск записей (~1 МБ/мин на вызов в WAV),
- сервис на Python: один процесс, поток AMI + поток outbox + поток API;
  для 50+ одновременных вызовов и активного скачивания записей — вынести `/record` на
  reverse proxy (отдача файлов) и/или добавить WSGI-воркеры.

## 12. Известные отклонения

- `call_id_merged_to` не формируется (Linkedid консультации = переводимый вызов).
- `direction` этапов — эвристика; CRM его не использует.
- Один экземпляр = одна CRM (ADR-0003).