# RUNBOOK: asterisk-bridge на VM

Хост: VirtualBox VM `192.168.0.101` (Ubuntu 26.04), проект в `/home/vboxuser/asteriskbridge`.

## Что где работает

| Компонент | Где | Проверка |
|---|---|---|
| Asterisk 24 | docker, host networking | `docker exec ab-asterisk-lab asterisk -rx 'core show uptime'` |
| mock-CRM | docker, порт 18082 | `curl -s http://127.0.0.1:18082/health` |
| Сервис-мост | systemd `asterisk-bridge` | `systemctl status asterisk-bridge` |
| API | :5095 | `curl -s http://127.0.0.1:5095/health` |
| Бэкап | systemd timer, 03:00 | `systemctl list-timers asterisk-bridge-backup` |

## Обычные операции

```bash
sudo systemctl restart asterisk-bridge        # перезапуск моста
sudo journalctl -u asterisk-bridge -n 100     # логи systemd (и var/bridge.log)
cd ~/asteriskbridge && docker compose -f deploy/docker-compose.vm.yml ps
curl -s -u asteriskapi:testpass http://127.0.0.1:5095/status | python3 -m json.tool
```

## Обновление кода

```bash
# с хоста Windows:
python tools/vm_remote.py upload
# на VM:
cd ~/asteriskbridge && sudo systemctl restart asterisk-bridge
```

## Инциденты

**AMI отвалился.** Мост сам переподключается каждые 5 с (в логе `ami: connected`). Если нет — проверьте `docker ps`, затем `curl` к 5038 из VM: `docker exec ab-asterisk-lab asterisk -rx 'manager show connected'`.

**CRM недоступна.** События остаются в `outbox` со `status=pending`, повтор с backoff до 300 с, после 8 попыток — `dead`. Смотреть: `/status` (`outbox_pending`, `outbox_dead`). Вернуть в работу:
```sql
UPDATE outbox SET status='pending', attempts=0, next_attempt_at=0 WHERE status='dead';
```

**Зависшие вызовы/каналы.** Sweeper раз в 5 минут закрывает вызовы старше 2 ч, снимает каналы дольше 60 мин, чистит `sent` старше 30 дней. Форсировать: `python -c "from asterisk_bridge.core.sweeper import Sweeper; ..."` или просто перезапустить сервис — следующий цикл сработает.

**Диск.** Записи в `deploy/recordings`, бэкапы в `/home/vboxuser/backups` (14 дней). Проверка: `df -h /home`.

**Телефоны «на линии», а вызов не идёт.** Смотреть `pjsip show contacts` — статус должен быть `Avail`. Если `Unreachable` — перерегистрировать телефон (сервер `192.168.0.101:5060`).

## Восстановление

```bash
sudo systemctl stop asterisk-bridge
cp var/bridge.db var/bridge.db.bak
cp /home/vboxuser/backups/bridge-YYYYMMDD-HHMMSS.db var/bridge.db
sudo systemctl start asterisk-bridge
```

Записи: `tar -xzf /home/vboxuser/backups/recordings-*.tar.gz -C deploy/`.
