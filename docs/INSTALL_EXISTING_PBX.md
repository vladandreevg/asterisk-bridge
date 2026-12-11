# Установка при существующей АТС (Asterisk уже работает)

Этот путь — если у вас **уже есть Asterisk**, телефоны зарегистрированы и звонки ходят.
Мы не переписываем диалплан и не трогаем транки: добавляем сервис-мост и четыре
небольшие правки на стороне АТС (их делает администратор телефонии).

> Если АТС нет — используйте [INSTALL_FULL.md](INSTALL_FULL.md).

---

## 1. Передайте администратору АТС этот список

### 1.1. Доступ к AMI (порт 5038)

`manager.conf`:

```ini
[bridge]
secret = <сложный пароль>
read = all
write = all
permit = <IP сервера с сервисом>/255.255.255.0
```

Порт 5038 **не** публиковать в интернет: только приватная сеть или VPN.

### 1.2. Доступ к ARI (порт 8088)

`http.conf`:

```ini
[general]
enabled = yes
bindaddr = 127.0.0.1
bindport = 8088
```

`ari.conf`:

```ini
[bridge]
type = user
read_only = no
password = <сложный пароль>
```

### 1.3. Три вставки в диалплан

**Вход входящего вызова** (номер DID и запись):

```ini
[from-trunk]
exten => s,1,NoOp(Inbound ${CALLERID(num)})
 same => n,Set(__CRM_DID=ВАШ_DID)
 same => n,Set(__MON_NAME=external-${CALLERID(num)}-${CRM_DID}-${STRFTIME(${EPOCH},,%Y%m%d-%H%M%S)}-${CHANNEL(linkedid)})
 same => n,MixMonitor(${MON_NAME}.wav,b)
 same => n,Stasis(crm_lookup,${CRM_DID})
 same => n,GotoIf($["${CRM_TO_EXT}" != ""]?toext,${CRM_TO_EXT},1)
 same => n,Queue(ВАША_ОЧЕРЕДЬ,t)
 same => n,Hangup()
```

**Переадресация по ответу CRM**:

```ini
[toext]
exten => _X.,1,Dial(PJSIP/${CRM_TO_EXT},30,tT)
 same => n,Hangup()
```

> Важно: формат `?toext,${CRM_TO_EXT},1` — три части через запятую.
> Если написать `?toext,${CRM_TO_EXT}` без приоритета, вызов уйдёт в никуда.

### 1.4. Доступ к записям

Сервис читает файлы из `recording_root` (по умолчанию `/var/spool/asterisk/monitor`).
Если сервис стоит на другом хосте — попросите NFS-монтирование этого каталога
(или настройте rsync-выгрузку).

---

## 2. Подготовьте сервер сервиса

Docker не нужен — только Python и systemd:

```bash
sudo apt update && sudo apt install -y python3-venv git
sudo useradd --system --create-home --home-dir /opt/asterisk-bridge --shell /usr/sbin/nologin bridge
sudo mkdir -p /opt/asterisk-bridge /etc/asterisk-bridge /var/lib/asterisk-bridge /var/log/asterisk-bridge
sudo chown -R bridge:bridge /opt/asterisk-bridge /etc/asterisk-bridge /var/lib/asterisk-bridge /var/log/asterisk-bridge
```

Если записи будут монтироваться по NFS:

```bash
sudo apt install -y nfs-common
sudo mkdir -p /mnt/asterisk-monitor
# строка в /etc/fstab:
# pbx:/var/spool/asterisk/monitor  /mnt/asterisk-monitor  nfs  ro,soft,timeo=50  0 0
sudo mount -a
```

## 3. Установите сервис

```bash
sudo -u bridge git clone <адрес-репозитория> /opt/asterisk-bridge
cd /opt/asterisk-bridge
sudo -u bridge python3 -m venv .venv
sudo -u bridge .venv/bin/pip install -e .
```

## 4. Настройте конфиг

```bash
sudo -u bridge cp /opt/asterisk-bridge/config.production.example.toml /etc/asterisk-bridge/bridge.toml
sudo -u bridge nano /etc/asterisk-bridge/bridge.toml
sudo chmod 600 /etc/asterisk-bridge/bridge.toml
```

Ключевые отличия от локального варианта:

- `ami_host` / `ari_base_url` — адрес существующей АТС (например `10.0.0.10` и
  `http://10.0.0.10:8088`), а не `127.0.0.1`;
- `recording_root` — смонтированный каталог записей (`/mnt/asterisk-monitor`);
- `public_base_url` — адрес сервиса, по которому CRM скачает запись;
- `crm_base_url` и `crm_key` — ваша CRM;
- `destination_timeout_sec` — при задержке сети до АТС больше 50 мс поднимите до `4.0`.

## 5. Автозапуск

```bash
sudo cp /opt/asterisk-bridge/deploy/systemd/asterisk-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now asterisk-bridge
```

Если пользователь или пути другие — поправьте `User`, `WorkingDirectory`, `ExecStart`
в `/etc/systemd/system/asterisk-bridge.service`.

Проверка ✅:

```bash
systemctl is-active asterisk-bridge    # active
curl -s http://127.0.0.1:5095/health   # {"status": "ok"}
sudo journalctl -u asterisk-bridge -n 30 | grep -E 'ami|ari'
# ожидаем: ami: connected и подключение ARI
```

На стороне АТС проверка: `asterisk -rx 'ari show apps'` — должен появиться `crm_lookup`.

## 6. Подключите CRM

1. CRM → **Настройки → Телефония → Asterisk (API)**.
2. Адрес — `http://<IP сервиса>:5095`, логин/пароль — из `[service.api_auth]`.
3. `sip_context` — номер DID (обязательно, иначе события игнорируются).
4. `crm_key` в конфиге сервиса — ключ CRM; перезапустить сервис.

## 7. Проверка на реальном звонке

1. Позвоните на DID с мобильного.
2. Должен зазвонить оператор (очередь/переадресация по ответу CRM).
3. После разговора проверьте:

```bash
ls -lh /mnt/asterisk-monitor | tail -3          # файл записи
curl -s -u логин:пароль http://127.0.0.1:5095/status
# outbox_pending = 0, outbox_dead = 0, recordings > 0
```

4. В CRM должна появиться карточка звонка и запись в истории.

## 8. Если что-то не работает

| Симптом | Что проверить |
|---|---|
| В логе `ami: ... отказ` | логин/пароль AMI, `permit` (IP сервиса), порт 5038 |
| Нет переадресации (CRM не влияет) | `Stasis(crm_lookup)` в диалплане, `ari show apps` |
| Записи не находятся | `recording_root`, права на чтение, монтирование NFS |
| В CRM нет событий | `crm_key`, `events_path`, `sip_context`, доступ сервиса до CRM |
| Звонок обрывается после ответа | смотрите `Dial(...)` в диалплане и ответ транка |

Дальше: пилот с реальным DID — [PILOT.md](PILOT.md); эксплуатация — [RUNBOOK.md](RUNBOOK.md).