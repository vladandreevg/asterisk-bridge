# Стенд в VirtualBox VM (вариант B)

Docker Desktop на Windows ломает NAT для SIP/RTP: пакеты до телефонов на этом же хосте перестают
доходить через минуту-две (умирает NAT-привязка). В Linux-виртуалке с bridged-сетью этой проблемы нет.

## 1. Что скачать

- Ubuntu Server ISO — https://ubuntu.com/download/server (~2,7 ГБ). Подойдёт любая актуальная LTS:
  22.04, 24.04 или 26.04 — наш стек не зависит от версии дистрибутива (Asterisk живёт в своём
  Docker-образе на Debian, сервис — обычный Python 3.11+).
- VirtualBox 7.1 уже установлен на хосте

## 2. Создать VM

VirtualBox → Создать:
- Тип: Linux / Ubuntu (64-bit)
- RAM: 2048 МБ, CPU: 2
- Диск: 20 ГБ (VDI, динамический)
- Сеть: **Адаптер 1 → «Сетевой мост» (Bridged Adapter)**, ваш Ethernet
- После создания: Настройки → Система → отключить «Флоппи», порядок загрузки: оптический диск первым

Установка Ubuntu: обычная, с OpenSSH-сервером (пригодится для копирования файлов).

## 3. Узнать IP виртуалки

```bash
ip -4 addr show | grep inet     # например 192.168.0.77
```

## 4. Поставить Docker

```bash
sudo apt update && sudo apt install -y docker.io docker-compose-v2
sudo usermod -aG docker $USER   # перелогиниться

# если пакета docker-compose-v2 нет (зависит от версии Ubuntu):
sudo apt install -y docker-compose-plugin || \
  (curl -fsSL https://get.docker.com | sudo sh)
```

## 5. Скопировать проект

С Windows (PowerShell), из папки проекта:

```powershell
scp -r -Exclude .venv,var,deploy\recordings .\* user@192.168.0.77:/home/user/asteriskbridge
```

Либо через общую папку VirtualBox, либо git.

## 6. Поднять стенд

```bash
cd ~/asteriskbridge
mkdir -p deploy/recordings
sudo docker compose -f deploy/docker-compose.vm.yml up -d --build
sudo docker exec ab-asterisk-lab asterisk -rx "core show uptime"
sudo docker exec ab-asterisk-lab asterisk -rx "pjsip show endpoints"
```

Порты (host networking, без NAT): 5060/udp+tcp, 5038 (AMI), 8088 (ARI), 20000–20009/udp (RTP), 18082 (mock-CRM).

## 7. Настроить телефоны

В софтфонах заменить сервер на IP виртуалки:

| Параметр | Значение |
|---|---|
| SIP server | `192.168.0.77:5060` |
| Username / Login | `101` (или `102`) |
| Password | `101pass` / `102pass` |
| Domain | `192.168.0.77` |
| Local port | 5070 (MicroSIP), 5071 (PhonerLite) |

## 8. Запустить сервис (мост)

В проекте уже есть готовые `config.vm.toml` и systemd-юнит:

```bash
cd ~/asteriskbridge
python3 -m venv .venv && . .venv/bin/activate && pip install -e .
sudo cp deploy/systemd/asterisk-bridge.dev.service /etc/systemd/system/asterisk-bridge.service
sudo systemctl daemon-reload && sudo systemctl enable --now asterisk-bridge
systemctl is-active asterisk-bridge      # active
curl -s http://127.0.0.1:5095/health     # {"status": "ok"}
```

### Ручной запуск (если без systemd)

```bash
cd ~/asteriskbridge
python3 -m venv .venv && . .venv/bin/activate
pip install -e .
cp config.example.toml config.toml
# в config.toml: ami_host=127.0.0.1, recording_root=~/asteriskbridge/deploy/recordings,
# public_base_url=http://192.168.0.77:5095, crm_base_url=http://127.0.0.1:18082
python tools/run_bridge.py --config config.toml --db var/bridge.db
```

## 9. Проверка

```bash
sudo docker exec ab-asterisk-lab asterisk -rx "pjsip show contacts"   # 101/102 Available
# звонок 101 -> 102, поговорить 10 секунд, положить трубку
ls -la deploy/recordings      # файл должен быть десятки КБ, а не 44 байта
curl -u asteriskapi:testpass 'http://127.0.0.1:5095/calls/list'
```

## Если ufw включён

```bash
sudo ufw allow 5060/udp
sudo ufw allow 20000:20009/udp
sudo ufw allow 5095/tcp
sudo ufw allow 18082/tcp
```
