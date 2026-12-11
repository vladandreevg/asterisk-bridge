# Установка «для чайников»: шаг за шагом

Эта инструкция — для человека, который **не разбирается в Asterisk** и хочет, чтобы
звонки из телефонии попадали в CRM. Всё, что нужно — уметь копировать команды
в терминал и читать, что написано на экране.

> Если вы опытный администратор — вам сюда: [DEPLOYMENT.md](DEPLOYMENT.md).

---

## 0. Что мы вообще собираем (30 секунд теории)

- **АТС** (Asterisk) — программа, которая соединяет звонки: телефон → АТС → телефон.
- **CRM** (SalesMan) — программа, где работают менеджеры; она хочет знать, кто кому звонил.
- **Наш сервис** (`asterisk-bridge`) — «переводчик» между ними: слушает АТС,
  складывает звонки в базу и отправляет их в CRM, а ещё отдаёт CRM историю и записи.

Схема: `Телефон → АТС → наш сервис → CRM`.

---

## 1. Выберите свой случай

**Вариант A. У меня уже есть работающая АТС** (звонки ходят, телефоны зарегистрированы).
Тогда сервис ставится на любой Linux-сервер, а от админа АТС нужны три вещи
(подробно в разделе 4).

**Вариант B. У меня нет АТС.** Тогда мы поднимаем всё вместе — АТС в контейнере
и сервис рядом. Это самый простой путь, и он описан в разделе 3.

> В обоих случаях понадобится Linux-сервер (Ubuntu 22.04/24.04/26.04) с доступом в интернет.

---

## 2. Подготовка сервера (5 минут)

Подключитесь к серверу по SSH (или откройте терминал на самой машине) и выполните:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io docker-compose-v2 git python3-venv
sudo usermod -aG docker $USER
```

**Важно:** после `usermod` выйдите из сессии и зайдите снова (или перезагрузитесь),
иначе Docker будет требовать `sudo`.

Проверка ✅:

```bash
docker --version        # должна быть строка вида Docker version 2x.x
docker compose version  # Docker Compose version v2.x
```

Если `docker compose` пишет «не найдено» — поставьте плагин:

```bash
sudo apt install -y docker-compose-plugin
```

---

## 3. Вариант B: ставим АТС и сервис с нуля

### 3.1. Положите проект на сервер

Скопируйте папку проекта на сервер, например в `/opt/asteriskbridge`:

```bash
sudo mkdir -p /opt/asteriskbridge
sudo chown $USER:$USER /opt/asteriskbridge
# вариант 1: через git
git clone <адрес-репозитория> /opt/asteriskbridge
# вариант 2: скопировать архивом с другой машины
# scp -r ./проект user@сервер:/opt/asteriskbridge
cd /opt/asteriskbridge
```

Проверка ✅: `ls` показывает папки `src`, `deploy`, `docs`, файл `config.example.toml`.

### 3.2. Создайте файл настроек

```bash
cp config.production.example.toml config.toml
nano config.toml
```

В файле обязательно поменяйте:

- `public_base_url` — адрес сервера, по которому CRM будет скачивать записи,
  например `http://192.168.1.50:5095` (или `https://pbx.example.com`, если есть домен);
- `[tenants.main] crm_base_url` — адрес вашей CRM, например `http://crm.example.com`;
- `[tenants.main] crm_key` — ключ из CRM (раздел 5);
- `ami_password`, `ari_password`, `[service.api_auth] password` — придумайте свои;
- `events_path` — для SalesMan оставьте как в примере (`/content/pbx/asteriskapi/events.php`).

Сохранить в nano: `Ctrl+O`, `Enter`, `Ctrl+X`.

Проверка ✅: `ls -l config.toml` — файл есть; `chmod 600 config.toml` — чтобы пароли не читали другие.

### 3.3. Запустите АТС

```bash
mkdir -p deploy/recordings
docker compose -f deploy/docker-compose.vm.yml up -d --build
```

Первая сборка занимает 3–10 минут (скачиваются пакеты). Проверка ✅:

```bash
docker ps
# должны быть две строки: ab-asterisk-lab (healthy) и ab-mock-crm
sudo docker exec ab-asterisk-lab asterisk -rx 'core show uptime'
# должно ответить: System uptime: ...
```

### 3.4. Запустите сервис

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
deactivate
```

Теперь подключите сервис к автозапуску:

```bash
sudo cp deploy/systemd/asterisk-bridge.service /etc/systemd/system/
sudo nano /etc/systemd/system/asterisk-bridge.service
# проверьте строку ExecStart и WorkingDirectory — пути должны указывать
# на вашу папку (например /opt/asteriskbridge)
sudo systemctl daemon-reload
sudo systemctl enable --now asterisk-bridge
```

Проверка ✅:

```bash
systemctl is-active asterisk-bridge     # active
curl -s http://127.0.0.1:5095/health    # {"status": "ok"}
```

### 3.5. Настройте телефон

В настройках софтфона (MicroSIP, PhonerLite, Zoiper — любой):

| Поле | Значение |
|---|---|
| SIP-сервер / Domain | IP вашего сервера, например `192.168.1.50` |
| Порт | `5060` |
| Логин | `101` |
| Пароль | `101pass` |

Второй телефон — логин `102`, пароль `102pass`.

> Пароли и список абонентов лежат в `deploy/asterisk/lab/pjsip.vm.conf` —
> их можно поменять, но тогда поменяйте и в телефонах.

Проверка ✅:

```bash
sudo docker exec ab-asterisk-lab asterisk -rx 'pjsip show contacts'
# в списке 101 и 102 со статусом Avail
```

### 3.6. Первый звонок

Позвоните с 101 на 102. Должно быть: гудки, разговор, звук.

Проверка ✅:

```bash
ls -lh deploy/recordings
# появился файл .wav размером десятки-сотни КБ (не 44 байта)
```

Если файл 44 байта — звук не прошёл, смотрите раздел 7.

---

## 4. Вариант A: АТС уже есть

Попросите администратора АТС сделать три вещи (это его работа, вы просто передайте список):

1. **Доступ к AMI** (порт 5038): логин, пароль, разрешить подключение с IP вашего сервера.
2. **Доступ к ARI** (порт 8088): логин, пароль — нужен для «куда направить звонок».
3. **Три строки в диалплан** (готовый текст — в [DEPLOYMENT.md](DEPLOYMENT.md), раздел 3.3):
   запись разговора, обращение к нашему сервису, переход на номер оператора.

Плюс попросите открыть сервису **папку записей** (`/var/spool/asterisk/monitor`) —
локально или через NFS.

Дальше установка сервиса — как в 3.2–3.4, только `docker compose` не нужен
(АТС уже работает), а в `config.toml` укажите `ami_host`/`ari_base_url` — адрес АТС.

---

## 5. Подключение к CRM SalesMan

1. В CRM: **Настройки → Телефония → Asterisk (API)**.
2. Заполните:
   - Адрес: `http://<IP вашего сервера>:5095`
   - Пользователь/пароль: из `config.toml`, раздел `[service.api_auth]`
   - `sip_context`: номер вашего телефона/города, куда звонят (например `73422486583`)
3. Возьмите **ключ CRM**: Настройки → API (или попросите администратора CRM).
   Впишите его в `config.toml` → `crm_key` и перезапустите сервис:

```bash
sudo systemctl restart asterisk-bridge
```

Проверка ✅: позвоните на свой городской номер — в CRM должна появиться карточка звонка.

---

## 6. Ежедневная эксплуатация (3 команды)

```bash
systemctl status asterisk-bridge          # работает ли сервис
curl -s -u логин:пароль http://127.0.0.1:5095/status   # счётчики
journalctl -u asterisk-bridge -n 50       # последние строки лога
```

Обновление: положить новый код в папку проекта → `pip install -e .` →
`sudo systemctl restart asterisk-bridge`.

---

## 7. Если что-то не работает

| Симптом | Что проверить |
|---|---|
| `docker compose` не найден | `sudo apt install docker-compose-plugin` |
| телефон «не зарегистрирован» | IP сервера и порт 5060; `docker ps`; `pjsip show contacts` |
| звонок идёт, но нет звука | порты RTP 20000–20009 (UDP) открыты; файл записи не 44 байта |
| в CRM нет звонков | `curl .../status`; `journalctl -u asterisk-bridge`; ключ `crm_key` и `sip_context` |
| `curl /health` не отвечает | `systemctl status asterisk-bridge`; порт 5095 занят другим процессом |
| после перезагрузки ничего не работает | `systemctl is-enabled asterisk-bridge`; `docker ps -a` |
| сервис падает каждые 3 секунды | `journalctl -u asterisk-bridge -n 50` — обычно неверный `config.toml` |

---

## 8. Словарик

| Слово | Что это простыми словами |
|---|---|
| SIP | «язык», на котором телефоны разговаривают с АТС |
| DID | городской номер, на который звонят клиенты |
| AMI | «служебный вход» в АТС, через него сервис слушает звонки |
| ARI | второй служебный вход, через него сервис подсказывает АТС, куда направить вызов |
| Транк | линия к оператору связи (чтобы звонить на мобильные и городские) |
| MixMonitor | запись разговора в файл |
| Контейнер/Docker | «коробка» с программой, чтобы не ставить её в систему |
| systemd | служба Linux, которая запускает программы при старте |

---

## 9. Что дальше

- Подключить реального оператора (транк) — [PILOT.md](PILOT.md).
- Тонкая настройка и безопасность — [DEPLOYMENT.md](DEPLOYMENT.md).
- Если что-то сломалось — [RUNBOOK.md](RUNBOOK.md).