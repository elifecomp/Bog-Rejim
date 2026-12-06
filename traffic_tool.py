#!/usr/bin/env python3
import shutil
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

DB_PATH = Path("/etc/x-ui/x-ui.db")
BACKUP_DIR = Path("/etc/x-ui/backups")
GIB = 1024 ** 3


def fmt_bytes(val: int | float) -> str:
    n = float(val or 0)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.2f} {unit}" if unit not in ("Б", "КБ") else f"{int(n)} {unit}"
        n /= 1024


def fetch_clients() -> list[tuple]:
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    rows = cur.execute(
        "SELECT id, inbound_id, enable, email, up, down, total FROM client_traffics ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return rows


def get_client_by_id(row_id: int) -> tuple | None:
    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    row = cur.execute(
        "SELECT id, inbound_id, enable, email, up, down, total FROM client_traffics WHERE id = ?",
        (row_id,),
    ).fetchone()
    conn.close()
    return row


def restart_xui() -> str:
    for svc in ("x-ui", "3x-ui"):
        res = subprocess.run(["systemctl", "is-active", svc], capture_output=True, text=True)
        if res.returncode == 0 and res.stdout.strip() == "active":
            subprocess.run(["systemctl", "restart", svc], check=True)
            return f"Служба {svc} перезапущена"
    return "Активная служба x-ui/3x-ui не найдена (проверь вручную)"


def add_used_gb(row_id: int, gb_val: float) -> tuple[bool, str]:
    if gb_val <= 0:
        return False, "Число ГБ должно быть больше 0."
    if not DB_PATH.is_file():
        return False, f"База {DB_PATH} не найдена."

    add_bytes = int(round(gb_val * GIB))
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    bak_file = BACKUP_DIR / f"x-ui.db.bak_{ts}"
    shutil.copy2(DB_PATH, bak_file)

    conn = sqlite3.connect(str(DB_PATH))
    cur = conn.cursor()
    row = cur.execute(
        "SELECT id, email, up, down, total FROM client_traffics WHERE id = ?",
        (row_id,),
    ).fetchone()
    if not row:
        conn.close()
        return False, f"Клиент с ID={row_id} не найден."

    _, email, up_val, down_val, total_val = row
    old_down = int(down_val or 0)
    new_down = old_down + add_bytes
    cur.execute("UPDATE client_traffics SET down = ? WHERE id = ?", (new_down, row_id))
    conn.commit()
    conn.close()

    svc_msg = restart_xui()
    used_now = int(up_val or 0) + new_down
    lim_str = fmt_bytes(total_val) if int(total_val or 0) > 0 else "Безлимит"
    return True, (
        f"Бэкап: {bak_file}\n"
        f"Клиент: {email} (ID={row_id})\n"
        f"Добавлено: +{gb_val:g} ГБ ({add_bytes} байт) в down\n"
        f"Потрачено теперь: {fmt_bytes(used_now)} / {lim_str}\n"
        f"{svc_msg}"
    )


def client_menu(row_id: int) -> None:
    while True:
        row = get_client_by_id(row_id)
        if not row:
            print("Клиент не найден.")
            return
        cid, ib_id, enabled, email, up_val, down_val, total_val = row
        used_now = int(up_val or 0) + int(down_val or 0)
        lim_str = fmt_bytes(total_val) if int(total_val or 0) > 0 else "Безлимит"
        status_str = "ВКЛ" if enabled else "ВЫКЛ"

        print("\n" + "=" * 48)
        print(f"Клиент: {email}  [ID: {cid} | Inbound: {ib_id} | {status_str}]")
        print(f"Потрачено: {fmt_bytes(used_now)} (↑ {fmt_bytes(up_val)} / ↓ {fmt_bytes(down_val)})")
        print(f"Лимит: {lim_str}")
        print("=" * 48)
        print("1. Прибавить гиги (к потраченному трафику)")
        print("0. Назад к списку клиентов")

        choice = input("Выбор: ").strip()
        if choice == "0":
            return
        if choice == "1":
            raw_gb = input("Сколько ГБ прибавить (например 7 или 2.5): ").strip().replace(",", ".")
            try:
                gb_val = float(raw_gb)
            except ValueError:
                print("Ошибка: введи корректное число.")
                continue
            ok, info = add_used_gb(cid, gb_val)
            print("\n" + info)
            input("Нажми Enter для продолжения...")
        else:
            print("Неизвестный пункт.")


def main() -> None:
    while True:
        clients = fetch_clients()
        print("\n" + "=" * 60)
        print("СПИСОК КЛИЕНТОВ (введи ID или порядковый номер из списка)")
        print("=" * 60)
        if not clients:
            print("Список клиентов пуст.")
            return

        by_num: dict[str, int] = {}
        by_id: dict[str, int] = {}
        for idx, (cid, ib_id, enabled, email, up_val, down_val, total_val) in enumerate(clients, start=1):
            used_now = int(up_val or 0) + int(down_val or 0)
            lim_str = fmt_bytes(total_val) if int(total_val or 0) > 0 else "∞"
            mark = "✓" if enabled else "×"
            print(f"{idx:>2}) [id={cid:<3} {mark}] {email:<22} | {fmt_bytes(used_now):>10} / {lim_str}")
            by_num[str(idx)] = cid
            by_id[str(cid)] = cid

        print("-" * 60)
        print("q — выход | r — обновить список")
        raw = input("Введи цифру клиента: ").strip().lower()
        if raw in ("q", "quit", "exit"):
            print("Выход.")
            return
        if raw in ("r", "refresh", ""):
            continue

        target_id = by_num.get(raw) or by_id.get(raw)
        if target_id is None:
            print("Нет такого номера/ID. Попробуй ещё раз.")
            continue
        client_menu(target_id)


if __name__ == "__main__":
    main()
