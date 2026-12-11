"""Проверка утверждений плана: исполняет SQL-схему и сверяет цифры с фикстурами.

Запуск: python tools/verify_plan_claims.py
Код возврата: 0 — всё сошлось, 1 — есть расхождения.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLAN = ROOT / "docs" / "Development_Plan.md"
EVENTS = ROOT / "devlogs" / "events-06-12-2023.json"
HISTORY = ROOT / "devlogs" / "callhistory.json"

BT = chr(96)          # обратная кавычка
FENCE = BT * 3

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f" — {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def main() -> int:
    doc = PLAN.read_text(encoding="utf-8")

    # 1. SQL-схема из плана должна исполняться.
    blocks = re.findall(re.escape(FENCE) + r"sql\n(.*?)" + re.escape(FENCE), doc, flags=re.DOTALL)
    check("в плане ровно один SQL-блок", len(blocks) == 1, f"найдено {len(blocks)}")
    if blocks:
        conn = sqlite3.connect(":memory:")
        try:
            conn.executescript(blocks[0])
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            expected = {"calls", "legs", "recordings", "outbox", "delivery_attempts"}
            check("SQL-схема исполняется", True, f"{len(tables)} таблиц")
            check("все таблицы созданы", expected <= tables, f"нет: {expected - tables}")
            conn.execute("INSERT INTO calls(call_id, tenant, call_direction, started_at, state) "
                         "VALUES ('1.1','t','inbound',1.0,'active')")
            conn.execute("SELECT call_id FROM calls WHERE started_at >= 0 ORDER BY started_at")
            conn.execute("SELECT id FROM outbox WHERE status='pending' "
                         "AND next_attempt_at <= 0 ORDER BY id")
            check("запросы-проекции выполняются", True)
        except sqlite3.Error as exc:
            check("SQL-схема исполняется", False, str(exc))
        finally:
            conn.close()

    # 2. Цифры из §1.2 и §2.2.
    calls = json.loads(EVENTS.read_text(encoding="utf-8"))
    events = [e for evs in calls.values() for e in evs]
    legs: Counter = Counter()
    no_start = dup_answer = end_without_start = 0
    for evs in calls.values():
        if not any(e.get("event_type") == "call_start" for e in evs):
            no_start += 1
        dial_ids = {e["dial_id"] for e in evs if "dial_id" in e}
        legs[len(dial_ids)] += 1
        for dial_id in dial_ids:
            names = [e["event"] for e in evs if e.get("dial_id") == dial_id]
            if not any(n.endswith("_dial_start") for n in names):
                end_without_start += 1
            if sum(n.endswith("_dial_answer") for n in names) > 1:
                dup_answer += 1

    check("3380 вызовов", len(calls) == 3380, str(len(calls)))
    check("17 037 событий", len(events) == 17037, str(len(events)))
    check("6 вызовов без call_start", no_start == 6, str(no_start))
    check("7 этапов dial_end без dial_start", end_without_start == 7, str(end_without_start))
    check("19 этапов с двумя dial_answer", dup_answer == 19, str(dup_answer))
    check("макс. 26 этапов в вызове", max(legs) == 26, str(max(legs)))
    check("второй по величине — 11 этапов", sorted(legs)[-2] == 11, str(sorted(legs)[-2:]))

    answers = [e for e in events if e.get("event_type") == "dial_answer"]
    bad_wait = sum(
        1 for e in answers
        if abs((e["dial_answer_time"] - e["dial_start_time"]) - e["wait_duration"]) > 0.01)
    check("0 расхождений wait_duration на 3362",
          len(answers) == 3362 and bad_wait == 0, f"{len(answers)} ответов, {bad_wait} расхождений")

    statuses = Counter(e["dial_status"] for e in events if e.get("dial_status"))
    check("6729 ANSWER", statuses["ANSWER"] == 6729, str(statuses["ANSWER"]))
    check("43 CANCEL", statuses["CANCEL"] == 43, str(statuses["CANCEL"]))

    mismatch = sum(1 for e in events if e.get("direction") and e["direction"] != e["call_direction"])
    check("9953 из 17 037 direction ≠ call_direction", mismatch == 9953, str(mismatch))

    # 3. /calls/list: 13 колонок, max_calls=1000.
    history = json.loads(HISTORY.read_text(encoding="utf-8"))
    widths = {len(row) for row in history["calls"]}
    check("1000 строк истории", len(history["calls"]) == 1000, str(len(history["calls"])))
    check("13 колонок в строке", widths == {13}, str(widths))
    check("max_calls = 1000", history["max_calls"] == 1000, str(history["max_calls"]))
    check("format из 13 полей", len(history["format"]) == 13, str(len(history["format"])))

    # 4. Ссылки плана на существующие артефакты.
    for rel in ("docs/General_API_v0_2_6.md", "asteriskpbx.md", "devlogs"):
        check(f"существует {rel}", (ROOT / rel).exists())

    # 5. ADR-файлы, на которые ссылается план.
    for adr in ("0001-routing-ownership", "0002-deployment-topology", "0003-tenancy"):
        path = ROOT / "docs" / "adr" / (adr + ".md")
        ok = path.exists() and "## Решение" in path.read_text(encoding="utf-8")
        check(f"ADR {adr}", ok)

    # 6. Разметка: парность блоков кода и отсутствие артефактов экранирования.
    check("парность блоков кода", doc.count(FENCE) % 2 == 0, str(doc.count(FENCE)))
    check("нет экранированных обратных кавычек", (chr(92) + BT) not in doc)

    print()
    if failures:
        print(f"ИТОГ: {len(failures)} расхождений: {', '.join(failures)}")
        return 1
    print("ИТОГ: все проверки пройдены")
    return 0


if __name__ == "__main__":
    sys.exit(main())
