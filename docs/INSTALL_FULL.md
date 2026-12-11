# Установка с нуля: Asterisk + сервис

Инструкция для случая, когда **АТС ещё нет**: поднимаем Asterisk в Docker и рядом сервис-мост.
Для случая «Астерisk уже есть» — [INSTALL_EXISTING_PBX.md](INSTALL_EXISTING_PBX.md).

> Не разбираетесь в Asterisk? Всё нормально — просто выполняйте шаги по порядку.
> После каждого шага есть проверка ✅.

---

## 1. Подготовьте сервер

Нужен Linux-сервер (Ubuntu 22.04/24.04/26.04), доступ в интернет и доступ по SSH.

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y docker.io docker-compose-v2 git python3-venv
sudo usermod -aG docker $USER
```

Выйдите из сессии и зайдите снова (или перезагрузитесь), чтобы применилась группа `docker`.

Проверка ✅:

```bash
docker --version          # Docker version 2x.x
docker compose version    # Docker Compose version v2.x
```

Если `docker compose` не найден: `sudo apt install -y docker-compose-plugin`.

## 2. Создайте системного пользователя и каталоги

Сервис будет работать не от вашего пользователя, а от служебного `bridge`:

```bash
sudo useradd --system --create-home --home-dir /opt/asterisk-bridge --shell /usr/sbin/nologin bridge
sudo mkdir -p /opt/asterisk-bridge /etc/asterisk-bridge /var/lib/asterisk-bridge /var/log/asterisk-bridge
sudo chown -R bridge:bridge /opt/asterisk-bridge /etc/asterisk-bridge /var/lib/asterisk-bridge /var/log/asterisk-bridge
```

Проверка ✅: `id bridge` показывает пользователя; `ls -ld /opt/asterisk-bridge` — владелец `bridge`.

## 3. Положите проект на сервер

```bash
sudo -u bridge git clone <адрес-репозитория> /opt/asterisk-bridge
cd /opt/asterisk-bridge
```

Если репозитория под рукой нет — скопируйте папку проекта любым способом (`scp`, архив)
и распакуйте в `/opt/asterisk-bridge`, затем `sudo chown -R bridge:bridge /opt/asterisk-bridge`.

Проверка ✅: `ls /opt/asterisk-bridge` показывает `src`, `deploy`, `docs`,
`config.production.example.toml`.

## 4. Создайте настройки

```bash
sudo -u bridge cp /opt/asterisk-bridge/config.production.example.toml /etc/asterisk-bridge/bridge.toml
sudo -u bridge nano /etc/asterisk-bridge/bridge.toml
sudo chmod 600 /etc/asterisk-bridge/bridge.toml
```

Что обязательно поменять:

- `public_base_url` — внешний адрес сервера, по которому CRM скачает запись,
  например `http://192.168.1.50:5095`;
- `[tenants.main] crm_base_url` — адрес вашей CRM;
- `[tenants.main] crm_key` — ключ CRM (раздел 8);
- `ami_password`, `ari_password`, `[service.api_auth].password` — свои пароли;
- `recording_root` — при установке из этой инструкции укажите
  `/opt/asterisk-bridge/deploy/recordings` (туда пишет Asterisk из Docker);
- `events_path` — для SalesMan оставьте значение из примера.

Сохранить в nano: `Ctrl+O`, `Enter`, `Ctrl+X`.

## 5. Запустите Asterisk

```bash
cd /opt/asterisk-bridge
mkdir -p deploy/recordings
sudo docker compose -f deploy/docker-compose.vm.yml up -d --build
```

Первая сборка — 3–10 минут. Проверка ✅:

```bash
sudo docker ps
# ab-asterisk-lab (healthy) и ab-mock-crm
sudo docker exec ab-asterisk-lab asterisk -rx 'core show uptime'
```

## 6. Установите зависимости сервиса

```bash
cd /opt/asterisk-bridge
sudo -u bridge python3 -m venv .venv
sudo -u bridge .venv/bin/pip install -e .
```

Проверка ✅: `sudo -u bridge .venv/bin/python -c "import asterisk_bridge; print('ok')"`.

## 7. Автозапуск сервиса

```bash
sudo cp /opt/asterisk-bridge/deploy/systemd/asterisk-bridge.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now asterisk-bridge
```

Юнит рассчитан на пользователя `bridge` и путь `/opt/asterisk-bridge`. Если у вас другие —
поправьте в файле `/etc/systemd/system/asterisk-bridge.service` четыре строки:
`User`, `WorkingDirectory`, `ExecStart`, `StandardOutput/StandardError`.

Проверка ✅:

```bash
systemctl is-active asterisk-bridge      # active
curl -s http://127.0.0.1:5095/health     # {"status": "ok"}
sudo journalctl -u asterisk-bridge -n 20  # без ошибок
```

## 8. Подключите CRM

1. В CRM: **Настройки → Телефония → Asterisk (API)**.
2. Адрес: `http://<IP сервера>:5095`.
3. Пользователь/пароль — из `[service.api_auth]` в `bridge.toml`.
4. `sip_context`: номер, на который звонят (например `73422486583`).
5. Ключ CRM (`settings.api_key`) впишите в `crm_key` и перезапустите сервис:

```bash
sudo systemctl restart asterisk-bridge
```

## 9. Настройте телефон

| Поле | Значение |
|---|---|
| SIP-сервер / Domain | IP сервера |
| Порт | `5060` |
| Логин | `101` |
| Пароль | `101pass` |

Второй телефон — `102` / `102pass`. Пароли и список абонентов — в
`deploy/asterisk/lab/pjsip.vm.conf`.

Проверка ✅: `sudo docker exec ab-asterisk-lab asterisk -rx 'pjsip show contacts'` —
101 и 102 со статусом `Avail`.

## 10. Первый звонок

Позвоните с 101 на 102. Проверка ✅:

```bash
ls -lh /opt/asterisk-bridge/deploy/recordings
# файл .wav размером десятки-сотни КБ (не 44 байта)
```

## 11. Если что-то не работает

| Симптом | Что проверить |
|---|---|
| `docker compose` не найден | `sudo apt install docker-compose-plugin` |
| телефон не регистрируется | IP сервера, порт 5060, `docker ps` |
| нет звука | порты 20000–20009/udp открыты; файл записи не 44 байта |
| в CRM нет звонков | `/status`, `journalctl -u asterisk-bridge`, `crm_key`, `sip_context` |
| сервис падает каждые 3 с | `journalctl -u asterisk-bridge -n 50` — обычно `bridge.toml` |

Дальше: реальный транк и DID — [PILOT.md](PILOT.md); эксплуатация — [RUNBOOK.md](RUNBOOK.md).