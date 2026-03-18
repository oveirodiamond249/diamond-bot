# -*- coding: utf-8 -*-
"""
diamond_bot_groups_v2.py — Aiogram 3.25.0 (Pydroid 3)

✅ Что изменено:
1) Красивые тексты: HTML-разметка (<b>, <i>, <code>) + аккуратные эмодзи.
2) В группах команды вместо текста:
   - /QR    — взять номер из очереди QR
   - /Code  — взять номер из очереди CODE
3) Несколько топиков (тем) для работы:
   - /Topik     — добавить текущую тему в список разрешённых
   - /TopikDel  — удалить текущую тему из списка
   - /TopikList — показать список тем
   Если темы заданы, бот реагирует ТОЛЬКО в этих темах.
4) /Work в группе включает работу выдачи номеров (только админ).

⚠️ Вставь свой токен в API_TOKEN и проверь ADMIN_IDS.
"""

import asyncio
import logging
import re
import html
import json
import sqlite3
import time
from datetime import datetime
from pathlib import Path as SysPath
from typing import Optional, Dict, Any, List, Tuple

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.filters import CommandStart, Command
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    Message,
    CallbackQuery,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.types.input_file import FSInputFile

# ============================================================
# 🔐 НАСТРОЙКИ
# ============================================================
API_TOKEN = "PASTE_YOUR_TOKEN_HERE"
ADMIN_IDS = {626387429}

REWARD_USD = 3.5
REWARD_RUB = 250

QR_SCAN_SECONDS = 120
USER_CONFIRM_SECONDS = 60
USER_CONFIRM_TICK = 15

# ⏳ Холд до начисления
HOLD_SECONDS = 5 * 60 + 1   # 05:01
HOLD_TICK = 30             # обновление таймера (сек)

QR_DIR = SysPath("qr_cache")
QR_DIR.mkdir(exist_ok=True)
REPORT_DIR = SysPath("reports")
REPORT_DIR.mkdir(exist_ok=True)

logging.basicConfig(level=logging.INFO)

bot = Bot(token=API_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))

dp = Dispatcher()

# ============================================================
# БАЗА ДАННЫХ + МИГРАЦИИ
# ============================================================
conn = sqlite3.connect("diamond.db")
cursor = conn.cursor()


def db_exec(sql: str, params: Tuple = ()):
    cursor.execute(sql, params)
    conn.commit()


def db_one(sql: str, params: Tuple = ()) -> Optional[Tuple]:
    cursor.execute(sql, params)
    return cursor.fetchone()


def db_all(sql: str, params: Tuple = ()) -> List[Tuple]:
    cursor.execute(sql, params)
    return cursor.fetchall()


def table_columns(table: str) -> Dict[str, str]:
    cursor.execute(f"PRAGMA table_info({table})")
    rows = cursor.fetchall()
    return {r[1]: (r[2] or "") for r in rows}


def ensure_table(create_sql: str):
    cursor.execute(create_sql)
    conn.commit()


def ensure_columns(table: str, needed: Dict[str, str]):
    existing = table_columns(table)
    for col, col_type in needed.items():
        if col not in existing:
            cursor.execute(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}")
    conn.commit()


# users
ensure_table("""
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT,
    balance_usd REAL DEFAULT 0,
    balance_rub REAL DEFAULT 0,
    rented INTEGER DEFAULT 0,
    earned_usd REAL DEFAULT 0,
    earned_rub REAL DEFAULT 0,
    created_at INTEGER
)
""")
ensure_columns("users", {"username": "TEXT", "created_at": "INTEGER"})

# roles (только admin)
ensure_table("""
CREATE TABLE IF NOT EXISTS roles (
    user_id INTEGER PRIMARY KEY,
    role TEXT,
    added_by INTEGER,
    created_at INTEGER
)
""")

# states
ensure_table("""
CREATE TABLE IF NOT EXISTS states (
    user_id INTEGER PRIMARY KEY,
    step TEXT,
    method TEXT,
    number TEXT,
    extra TEXT,
    updated_at INTEGER
)
""")
ensure_columns("states", {"extra": "TEXT", "updated_at": "INTEGER"})

# groups
ensure_table("""
CREATE TABLE IF NOT EXISTS groups (
    chat_id INTEGER PRIMARY KEY,
    title TEXT,
    enabled INTEGER DEFAULT 0,
    added_by INTEGER,
    created_at INTEGER
)
""")
ensure_columns("groups", {"enabled": "INTEGER DEFAULT 0"})

# group_topics (несколько тем)
ensure_table("""
CREATE TABLE IF NOT EXISTS group_topics (
    chat_id INTEGER,
    thread_id INTEGER,
    added_by INTEGER,
    created_at INTEGER,
    PRIMARY KEY(chat_id, thread_id)
)
""")

# requests
ensure_table("""
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    req_user_id INTEGER,
    number TEXT,
    kind TEXT,
    status TEXT,

    assigned_chat_id INTEGER,
    assigned_by_user_id INTEGER,
    assigned_thread_id INTEGER,
    assigned_at INTEGER,

    code TEXT,
    qr_file_id TEXT,
    qr_path TEXT,

    user_qr_msg_id INTEGER,
    user_confirm_msg_id INTEGER,
    group_qr_prompt_msg_id INTEGER,
    user_hold_msg_id INTEGER,
    hold_passed_at INTEGER,
    payout_source TEXT,

    work_started_at INTEGER,
    work_ended_at INTEGER,
    worked_seconds INTEGER,

    finished_at INTEGER,
    payout_usd REAL DEFAULT 0,
    payout_rub REAL DEFAULT 0,
    result TEXT,
    archived_date TEXT,

    created_at INTEGER,
    updated_at INTEGER
)
""")
ensure_columns("requests", {
    "assigned_chat_id": "INTEGER",
    "assigned_by_user_id": "INTEGER",
    "assigned_thread_id": "INTEGER",
    "assigned_at": "INTEGER",
    "code": "TEXT",
    "qr_file_id": "TEXT",
    "qr_path": "TEXT",
    "user_qr_msg_id": "INTEGER",
    "user_confirm_msg_id": "INTEGER",
    "group_qr_prompt_msg_id": "INTEGER",
    "user_hold_msg_id": "INTEGER",
    "hold_passed_at": "INTEGER",
    "payout_source": "TEXT",
    "work_started_at": "INTEGER",
    "work_ended_at": "INTEGER",
    "worked_seconds": "INTEGER",
    "finished_at": "INTEGER",
    "payout_usd": "REAL DEFAULT 0",
    "payout_rub": "REAL DEFAULT 0",
    "result": "TEXT",
    "archived_date": "TEXT",
    "created_at": "INTEGER",
    "updated_at": "INTEGER",
})

# bans
ensure_table("""
CREATE TABLE IF NOT EXISTS bans (
    user_id INTEGER PRIMARY KEY,
    reason TEXT,
    banned_by INTEGER,
    banned_at INTEGER
)
""")

# daily_archives
ensure_table("""
CREATE TABLE IF NOT EXISTS daily_archives (
    day TEXT PRIMARY KEY,
    archived_at INTEGER,
    archived_by INTEGER,
    report_path TEXT,
    total_success INTEGER,
    total_dead INTEGER,
    total_failed INTEGER,
    total_usd REAL,
    total_rub REAL
)
""")

# ============================================================
# УТИЛИТЫ
# ============================================================
PHONE_RE = re.compile(r"^(\+7|7|8)\d{10}$")
CODE_RE = re.compile(r"^\d{6}$")


def now_ts() -> int:
    return int(time.time())


def fmt_time(ts: Optional[int]) -> str:
    if not ts:
        return "??:??"
    return datetime.fromtimestamp(int(ts)).strftime("%H:%M")


def now_day() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def fmt_duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


from datetime import timezone, timedelta
MSK_TZ = timezone(timedelta(hours=3))

def fmt_time_msk(ts: int) -> str:
    if not ts:
        return "??:??:??"
    return datetime.fromtimestamp(int(ts), tz=MSK_TZ).strftime("%H:%M:%S")

def progress_bar(done: int, total: int, width: int = 10) -> str:
    total = max(1, int(total))
    done = max(0, min(int(done), total))
    filled = int((done / total) * width)
    return "▰" * filled + "▱" * (width - filled)


def ensure_user(user_id: int, username: Optional[str]):
    r = db_one("SELECT user_id FROM users WHERE user_id=?", (user_id,))
    if not r:
        db_exec("INSERT INTO users(user_id, username, created_at) VALUES(?,?,?)",
                (user_id, username or "", now_ts()))
    else:
        if username is not None:
            db_exec("UPDATE users SET username=? WHERE user_id=?", (username, user_id))


def get_user(user_id: int) -> Optional[Dict[str, Any]]:
    r = db_one("SELECT user_id, username, balance_usd, balance_rub, rented, earned_usd, earned_rub FROM users WHERE user_id=?",
               (user_id,))
    if not r:
        return None
    return {
        "user_id": int(r[0]),
        "username": r[1],
        "balance_usd": float(r[2] or 0),
        "balance_rub": float(r[3] or 0),
        "rented": int(r[4] or 0),
        "earned_usd": float(r[5] or 0),
        "earned_rub": float(r[6] or 0),
    }


def username_of_safe(user_id: int) -> str:
    u = get_user(user_id)
    if u and u.get("username"):
        return "@" + u["username"]
    return "без_ника"


def is_admin(user_id: int) -> bool:
    if user_id in ADMIN_IDS:
        return True
    r = db_one("SELECT role FROM roles WHERE user_id=?", (user_id,))
    return bool(r and r[0] == "admin")


def add_admin(user_id: int, added_by: int):
    db_exec("INSERT OR REPLACE INTO roles(user_id, role, added_by, created_at) VALUES(?,?,?,?)",
            (user_id, "admin", added_by, now_ts()))


def remove_admin(user_id: int):
    if user_id in ADMIN_IDS:
        return
    db_exec("DELETE FROM roles WHERE user_id=? AND role='admin'", (user_id,))


def admins_list() -> List[int]:
    rows = db_all("SELECT user_id FROM roles WHERE role='admin' ORDER BY created_at DESC")
    ids = [int(r[0]) for r in rows]
    for a in ADMIN_IDS:
        if a not in ids:
            ids.insert(0, a)
    return ids


def is_banned(user_id: int) -> bool:
    r = db_one("SELECT user_id FROM bans WHERE user_id=?", (user_id,))
    return bool(r)


def ban_user(user_id: int, reason: str, admin_id: int):
    db_exec("INSERT OR REPLACE INTO bans(user_id, reason, banned_by, banned_at) VALUES(?,?,?,?)",
            (user_id, reason, admin_id, now_ts()))


def unban_user(user_id: int):
    db_exec("DELETE FROM bans WHERE user_id=?", (user_id,))


def bans_list(limit: int = 200):
    return db_all("SELECT user_id, reason, banned_by, banned_at FROM bans ORDER BY banned_at DESC LIMIT ?",
                  (limit,))


def upsert_group(chat_id: int, title: str, added_by: int):
    r = db_one("SELECT chat_id FROM groups WHERE chat_id=?", (chat_id,))
    if r:
        db_exec("UPDATE groups SET title=? WHERE chat_id=?", (title, chat_id))
    else:
        db_exec("INSERT INTO groups(chat_id, title, enabled, added_by, created_at) VALUES(?,?,?,?,?)",
                (chat_id, title, 0, added_by, now_ts()))


def set_group_enabled(chat_id: int, enabled: int):
    db_exec("UPDATE groups SET enabled=? WHERE chat_id=?", (enabled, chat_id))


def get_group(chat_id: int) -> Optional[Dict[str, Any]]:
    r = db_one("SELECT chat_id, title, enabled FROM groups WHERE chat_id=?", (chat_id,))
    if not r:
        return None
    return {"chat_id": int(r[0]), "title": r[1] or "", "enabled": int(r[2] or 0)}


def groups_list() -> List[Dict[str, Any]]:
    rows = db_all("SELECT chat_id, title, enabled FROM groups ORDER BY created_at DESC")
    return [{"chat_id": int(cid), "title": title or "", "enabled": int(enabled or 0)} for (cid, title, enabled) in rows]


def delete_group(chat_id: int):
    db_exec("DELETE FROM groups WHERE chat_id=?", (chat_id,))
    db_exec("DELETE FROM group_topics WHERE chat_id=?", (chat_id,))


def add_topic(chat_id: int, thread_id: int, added_by: int):
    db_exec("INSERT OR IGNORE INTO group_topics(chat_id, thread_id, added_by, created_at) VALUES(?,?,?,?)",
            (chat_id, thread_id, added_by, now_ts()))


def del_topic(chat_id: int, thread_id: int):
    db_exec("DELETE FROM group_topics WHERE chat_id=? AND thread_id=?", (chat_id, thread_id))


def list_topics(chat_id: int) -> List[int]:
    rows = db_all("SELECT thread_id FROM group_topics WHERE chat_id=? ORDER BY created_at ASC", (chat_id,))
    return [int(r[0]) for r in rows]


def allowed_in_topic(chat_id: int, thread_id: Optional[int]) -> bool:
    topics = list_topics(chat_id)
    if not topics:
        return True
    if not thread_id:
        return False
    return int(thread_id) in set(topics)


def set_state(user_id: int, step: str, method: Optional[str] = None, number: Optional[str] = None, extra: Optional[str] = None):
    db_exec("INSERT OR REPLACE INTO states(user_id, step, method, number, extra, updated_at) VALUES(?,?,?,?,?,?)",
            (user_id, step, method, number, extra, now_ts()))


def get_state(user_id: int) -> Optional[Dict[str, Any]]:
    r = db_one("SELECT step, method, number, extra FROM states WHERE user_id=?", (user_id,))
    if not r:
        return None
    return {"step": r[0], "method": r[1], "number": r[2], "extra": r[3]}


def clear_state(user_id: int):
    db_exec("DELETE FROM states WHERE user_id=?", (user_id,))


def request_create(req_user_id: int, number: str, kind: str) -> int:
    ts = now_ts()
    db_exec("INSERT INTO requests(req_user_id, number, kind, status, created_at, updated_at) VALUES(?,?,?,?,?,?)",
            (req_user_id, number, kind, "pending", ts, ts))
    return int(db_one("SELECT last_insert_rowid()")[0])


def request_get(request_id: int) -> Optional[Dict[str, Any]]:
    r = db_one(
        """SELECT id, req_user_id, number, kind, status,
                  assigned_chat_id, assigned_by_user_id, assigned_thread_id, assigned_at,
                  code, qr_file_id, qr_path,
                  user_qr_msg_id, user_confirm_msg_id, group_qr_prompt_msg_id, user_hold_msg_id, hold_passed_at, payout_source,
                  work_started_at, work_ended_at, worked_seconds,
                  finished_at, payout_usd, payout_rub, archived_date,
                  created_at, updated_at
           FROM requests WHERE id=?""",
        (request_id,),
    )
    if not r:
        return None
    keys = [
        "id","req_user_id","number","kind","status",
        "assigned_chat_id","assigned_by_user_id","assigned_thread_id","assigned_at",
        "code","qr_file_id","qr_path",
        "user_qr_msg_id","user_confirm_msg_id","group_qr_prompt_msg_id","user_hold_msg_id","hold_passed_at","payout_source",
        "work_started_at","work_ended_at","worked_seconds",
        "finished_at","payout_usd","payout_rub","archived_date",
        "created_at","updated_at"
    ]
    return {k: r[i] for i, k in enumerate(keys)}


def request_update(request_id: int, **fields):
    if not fields:
        return
    fields["updated_at"] = now_ts()
    cols = ", ".join([f"{k}=?" for k in fields.keys()])
    params = tuple(fields.values()) + (request_id,)
    db_exec(f"UPDATE requests SET {cols} WHERE id=?", params)


def take_next_request(kind: str, chat_id: int, by_user_id: int, thread_id: Optional[int]) -> Optional[int]:
    # атомарная выдача чтобы два оператора не взяли один номер
    r = db_one("""UPDATE requests
    SET status='need_user_confirm'
    WHERE id = (
        SELECT id FROM requests
        WHERE kind=? AND status='pending'
        ORDER BY created_at ASC
        LIMIT 1
    )
    RETURNING id""", (kind,))
    if not r:
        return None
    rid = int(r[0])
    request_update(rid, assigned_chat_id=chat_id, assigned_by_user_id=by_user_id,
                   assigned_thread_id=thread_id, assigned_at=now_ts())
    return rid


async def group_send(chat_id: int, text: str, thread_id: Optional[int] = None, reply_markup=None):
    return await bot.send_message(chat_id, text, message_thread_id=thread_id, reply_markup=reply_markup)


# ============================================================
# КЛАВИАТУРЫ
# ============================================================
def kb_cancel() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]
    ])


def kb_choose_method() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🟦 QR", callback_data="choose_method:QR"),
            InlineKeyboardButton(text="🟩 КОД", callback_data="choose_method:CODE"),
        ],
    ])


def main_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📤 Сдать номер")],
            [KeyboardButton(text="💰 Баланс"), KeyboardButton(text="📊 Моя статистика")],
            [KeyboardButton(text="📜 Мои номера")],
        ],
        resize_keyboard=True,
    )


def admin_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👑 Админы"), KeyboardButton(text="👥 Группы")],
            [KeyboardButton(text="📥 Очереди"), KeyboardButton(text="📊 Статистика")],
            [KeyboardButton(text="📄 Отчёт TXT"), KeyboardButton(text="📦 Архив/Сброс")],
            [KeyboardButton(text="⛔️ Блокировки"), KeyboardButton(text="📣 Рассылка")],
            [KeyboardButton(text="⬅️ Закрыть админку")],
        ],
        resize_keyboard=True,
    )




def archive_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📦 Архивировать сегодня")],
            [KeyboardButton(text="⬅️ Назад")],
        ],
        resize_keyboard=True,
    )
def admin_admins_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить админа"), KeyboardButton(text="➖ Удалить админа")],
            [KeyboardButton(text="📋 Список админов")],
            [KeyboardButton(text="⬅️ Назад (админка)")],
        ],
        resize_keyboard=True,
    )


def admin_groups_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить группу"), KeyboardButton(text="➖ Удалить группу")],
            [KeyboardButton(text="📋 Список групп")],
            [KeyboardButton(text="⬅️ Назад (админка)")],
        ],
        resize_keyboard=True,
    )


def admin_queue_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🟦 Очередь QR"), KeyboardButton(text="🟩 Очередь CODE")],
            [KeyboardButton(text="☠️ Мёртвые"), KeyboardButton(text="📦 Все сегодня")],
            [KeyboardButton(text="🧹 Удалить по номеру")],
            [KeyboardButton(text="⬅️ Назад (админка)")],
        ],
        resize_keyboard=True,
    )


def admin_bans_menu() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="⛔️ Заблокировать"), KeyboardButton(text="✅ Разблокировать")],
            [KeyboardButton(text="📋 Список блокировок")],
            [KeyboardButton(text="⬅️ Назад (админка)")],
        ],
        resize_keyboard=True,
    )


def kb_user_alive(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Я в сети", callback_data=f"user_alive:{request_id}")]
    ])


def kb_group_actions_waiting(kind: str, request_id: int) -> InlineKeyboardMarkup:
    if kind == "QR":
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🧾 Выдать QR", callback_data=f"grp_need_qr:{request_id}")]
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📩 Я отправил код", callback_data=f"grp_code_sent:{request_id}")]
    ])


def kb_group_confirm_code(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Подтвердить (встал)", callback_data=f"grp_confirm:{request_id}"),
            InlineKeyboardButton(text="❌ Не встал", callback_data=f"grp_fail:{request_id}"),
        ]
    ])


def kb_user_qr_done(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="✅ Готово", callback_data=f"user_qr_done:{request_id}"),
            InlineKeyboardButton(text="⏭ Скип", callback_data=f"user_qr_skip:{request_id}"),
        ]
    ])


def kb_group_slip(request_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💥 Слёт", callback_data=f"grp_slip:{request_id}")]
    ])


# ============================================================
# ОТЧЁТЫ / СТАТЫ
# ============================================================
def admin_counts():
    c_code = db_one("SELECT COUNT(*) FROM requests WHERE kind='CODE' AND status IN ('pending','need_user_confirm')")[0]
    c_qr = db_one("SELECT COUNT(*) FROM requests WHERE kind='QR' AND status IN ('pending','need_user_confirm')")[0]
    dead = db_one("SELECT COUNT(*) FROM requests WHERE status='dead' AND archived_date IS NULL")[0]
    success = db_one("SELECT COUNT(*) FROM requests WHERE status='done' AND archived_date IS NULL")[0]
    start = int(datetime.strptime(now_day(), "%Y-%m-%d").timestamp())
    end = start + 24 * 3600
    earned = db_one("SELECT COALESCE(SUM(payout_usd),0), COALESCE(SUM(payout_rub),0) FROM requests WHERE finished_at>=? AND finished_at<? AND archived_date IS NULL",
                    (start, end))
    return int(c_code), int(c_qr), int(dead), int(success), float(earned[0]), float(earned[1])


async def send_report_txt(message: Message, day: str | None = None):
    """Отправляет TXT-отчёт за указанную дату (по умолчанию за сегодня)."""
    if day is None:
        day = datetime.now().strftime("%Y-%m-%d")
    report = make_report_txt_for_day(day)
    path = REPORT_DIR / f"report_{day}.txt"
    path.write_text(report, encoding="utf-8")
    await message.answer_document(
        FSInputFile(str(path)),
        caption=f"📄 <b>Отчёт за {day}</b>",
        reply_markup=admin_menu(),
    )


def make_report_txt_for_day(day: str) -> str:
    start = int(datetime.strptime(day, "%Y-%m-%d").timestamp())
    end = start + 24 * 3600
    rows = db_all("""SELECT id, number, kind, status, created_at, work_started_at, work_ended_at, worked_seconds,
                            payout_usd, req_user_id
                     FROM requests
                     WHERE created_at>=? AND created_at<?
                     ORDER BY created_at ASC""", (start, end))
    lines = [f"Отчет за {day}"]
    total_success = total_dead = total_failed = 0
    total_usd = 0.0

    for (rid, number, kind, status, created_at, wstart, wend, wsec, payout_usd, req_user_id) in rows:
        t1 = fmt_time(created_at)
        t2 = fmt_time(wend) if wend else "??"
        k = "QR" if kind == "QR" else "Код"
        uname = username_of_safe(int(req_user_id))

        if status == "done":
            total_success += 1
            total_usd += float(payout_usd or 0)
            dur = fmt_duration(wsec or 0)
            tag = f"+{float(payout_usd):.2f}$ ({dur})"
        elif status == "dead":
            total_dead += 1
            tag = "Мертвый 0$"
        elif status in ("failed", "expired", "cancelled"):
            total_failed += 1
            tag = f"{status} 0$"
        elif status == "working":
            tag = "В работе"
        else:
            tag = status

        lines.append(f"{number} {t1}-{t2} {k} {tag} {uname}  #{rid}")

    lines.append("")
    lines.append(f"Тотал: кол-во успешных: {total_success}")
    lines.append(f"Кол-во мертвых: {total_dead}")
    lines.append(f"Кол-во неуспешных/прочих: {total_failed}")
    lines.append(f"Тотал оплат: {total_usd:.2f}$")
    return "\n".join(lines)


def archive_day(day: str, admin_id: int) -> str:
    report = make_report_txt_for_day(day)
    path = REPORT_DIR / f"report_{day}.txt"
    path.write_text(report, encoding="utf-8")

    start = int(datetime.strptime(day, "%Y-%m-%d").timestamp())
    end = start + 24 * 3600
    totals = db_one("""SELECT
                          SUM(CASE WHEN status='done' THEN 1 ELSE 0 END),
                          SUM(CASE WHEN status='dead' THEN 1 ELSE 0 END),
                          SUM(CASE WHEN status IN ('failed','expired','cancelled') THEN 1 ELSE 0 END),
                          COALESCE(SUM(payout_usd),0),
                          COALESCE(SUM(payout_rub),0)
                       FROM requests
                       WHERE created_at>=? AND created_at<?""", (start, end))

    db_exec("UPDATE requests SET archived_date=? WHERE archived_date IS NULL AND created_at>=? AND created_at<?",
            (day, start, end))

    db_exec("""INSERT OR REPLACE INTO daily_archives(day, archived_at, archived_by, report_path,
                 total_success, total_dead, total_failed, total_usd, total_rub)
              VALUES(?,?,?,?,?,?,?,?,?)""",
            (day, now_ts(), admin_id, str(path),
             int(totals[0] or 0), int(totals[1] or 0), int(totals[2] or 0),
             float(totals[3] or 0), float(totals[4] or 0)))
    return str(path)


# ============================================================
# JOBS
# ============================================================


async def ensure_hold_payout(request_id: int) -> bool:
    """
    Идемпотентное начисление: выполнится строго 1 раз, даже после рестарта.
    Возвращает True, если начисление было выполнено в этом вызове.
    """
    req = request_get(request_id)
    if not req:
        return False

    # терминальные статусы — не платим
    if req["status"] in ("failed", "expired", "cancelled", "dead"):
        return False

    # атомарно ставим hold_passed_at, чтобы защититься от двойного начисления
    ts = now_ts()
    cursor.execute(
        "UPDATE requests SET hold_passed_at=?, payout_usd=?, payout_rub=?, payout_source=?, result=? "
        "WHERE id=? AND (hold_passed_at IS NULL OR hold_passed_at=0)",
        (ts, REWARD_USD, REWARD_RUB, "hold", "hold_passed", request_id),
    )
    conn.commit()
    if cursor.rowcount == 0:
        return False  # уже начисляли

    user_id = int(req["req_user_id"])
    db_exec(
        "UPDATE users SET balance_usd=balance_usd+?, balance_rub=balance_rub+?, rented=rented+1, earned_usd=earned_usd+?, earned_rub=earned_rub+? WHERE user_id=?",
        (REWARD_USD, REWARD_RUB, REWARD_USD, REWARD_RUB, user_id),
    )

    # обновим сообщение пользователю (если есть)
    hold_msg_id = req.get("user_hold_msg_id")
    start_ts = int(req.get("work_started_at") or ts)
    number = req.get("number") or "—"
    if hold_msg_id:
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=int(hold_msg_id),
                text=(
                    "✅ <b>Холд пройден</b>\n\n"
                    f"• Номер: <code>{number}</code>\n"
                    f"• Поставлен (МСК): <b>{fmt_time_msk(start_ts)}</b>\n"
                    f"• Холд: <b>{fmt_duration(HOLD_SECONDS)}</b>\n\n"
                    f"💸 Начислено: <b>{REWARD_USD:.2f}$</b>\n"
                    "<i>Ожидаем кнопку “Слёт” в группе, чтобы закрыть работу по номеру.</i>"
                ),
            )
        except Exception:
            pass

    # уведомление в группу
    chat_id = req.get("assigned_chat_id")
    thread_id = req.get("assigned_thread_id")
    if chat_id:
        try:
            await group_send(
                int(chat_id),
                "💸 <b>Холд пройден — начисление выполнено</b>\n"
                f"• Заявка: <code>#{request_id}</code>\n"
                f"• Номер: <code>{number}</code>\n"
                f"• Начислено: <b>{REWARD_USD:.2f}$</b>\n\n"
                "Дальше — по завершению работы нажмите <b>💥 Слёт</b>.",
                thread_id,
            )
        except Exception:
            pass

    return True



async def hold_timer_job(request_id: int):
    """
    Холд: 05:01. Если номер простоял холд — начисляем автоматически,
    даже если кнопку "Слёт" ещё не нажали.
    Каждые HOLD_TICK секунд обновляем сообщение пользователю с прогрессом.
    """
    req = request_get(request_id)
    if not req:
        return
    user_id = int(req["req_user_id"])
    hold_msg_id = req.get("user_hold_msg_id")
    start_ts = int(req.get("work_started_at") or now_ts())
    number = req.get("number") or "—"

    # Если сообщения нет — ничего не редактируем, но всё равно держим таймер начисления
    elapsed = 0
    while elapsed < HOLD_SECONDS:
        req2 = request_get(request_id)
        if not req2:
            return
        # если уже прошёл холд или заявка закрыта — выходим
        if req2.get("hold_passed_at") or req2["status"] in ("failed", "expired", "cancelled", "dead"):
            return
        # если слёт до холда — тоже выходим (done)
        if req2["status"] == "done" and not req2.get("hold_passed_at"):
            return

        nowt = now_ts()
        elapsed = max(0, nowt - start_ts)
        left = max(0, HOLD_SECONDS - elapsed)

        if hold_msg_id:
            bar = progress_bar(elapsed, HOLD_SECONDS, width=10)
            txt = (
                "⏳ <b>Холд активен</b>\n\n"
                f"• Номер: <code>{number}</code>\n"
                f"• Поставлен (МСК): <b>{fmt_time_msk(start_ts)}</b>\n\n"
                f"{bar}\n"
                f"Осталось: <b>{fmt_duration(left)}</b>\n\n"
                "<i>Начисление будет автоматически после окончания холда ✅</i>"
            )
            try:
                await bot.edit_message_text(chat_id=user_id, message_id=int(hold_msg_id), text=txt)
            except Exception:
                pass

        await asyncio.sleep(HOLD_TICK)

    # По окончании холда начисляем (идемпотентно)
    await ensure_hold_payout(request_id)
    return
    if req3.get("hold_passed_at"):
        return  # уже начислено
    # если слёт уже был (done), но холд прошёл — всё равно начисляем (условие "даже если не нажали" => можно и после)
    if req3["status"] in ("failed", "expired", "cancelled", "dead"):
        return

    # Начисление
    request_update(request_id, hold_passed_at=now_ts(), payout_usd=REWARD_USD, payout_rub=REWARD_RUB, result="hold_passed")
    # начисление перенесено в hold_timer_job


    # финальный апдейт сообщения пользователю
    if hold_msg_id:
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=int(hold_msg_id),
                text=(
                    "✅ <b>Холд пройден</b>\n\n"
                    f"• Номер: <code>{number}</code>\n"
                    f"• Поставлен (МСК): <b>{fmt_time_msk(start_ts)}</b>\n"
                    f"• Холд: <b>{fmt_duration(HOLD_SECONDS)}</b>\n\n"
                    f"💸 Начислено: <b>{REWARD_USD:.2f}$</b>\n"
                    "<i>Ожидаем кнопку “Слёт” в группе, чтобы закрыть работу по номеру.</i>"
                ),
            )
        except Exception:
            pass

    # уведомления в группу
    chat_id = req3.get("assigned_chat_id")
    thread_id = req3.get("assigned_thread_id")
    if chat_id:
        try:
            await group_send(
                int(chat_id),
                "💸 <b>Холд пройден — начисление выполнено</b>\n"
                f"• Заявка: <code>#{request_id}</code>\n"
                f"• Номер: <code>{number}</code>\n"
                f"• Начислено: <b>{REWARD_USD:.2f}$</b>\n\n"
                "Дальше — по завершению работы нажмите <b>💥 Слёт</b>.",
                thread_id,
            )
        except Exception:
            pass

async def user_confirm_job(request_id: int):
    req = request_get(request_id)
    if not req:
        return
    msg_id = req.get("user_confirm_msg_id")
    user_id = req["req_user_id"]
    if not msg_id:
        return

    for left in range(USER_CONFIRM_SECONDS, 0, -USER_CONFIRM_TICK):
        req2 = request_get(request_id)
        if not req2 or req2["status"] != "need_user_confirm":
            return
        try:
            await bot.edit_message_text(
                chat_id=user_id,
                message_id=msg_id,
                text=(
                     "⚡️ <b>Подтверди активность</b>\n\n"
                     f"Осталось: <b>{left}</b> сек\n"
                     "<i>Нажми “Я в сети”, иначе заявка закроется.</i>"
                 ),
                reply_markup=kb_user_alive(request_id),
            )
        except Exception:
            pass
        await asyncio.sleep(USER_CONFIRM_TICK)

    req3 = request_get(request_id)
    if req3 and req3["status"] == "need_user_confirm":
        request_update(request_id, status="dead", finished_at=now_ts(), payout_usd=0, payout_rub=0, result="dead")
        chat_id = req3.get("assigned_chat_id")
        thread_id = req3.get("assigned_thread_id")
        if chat_id:
            try:
                await group_send(chat_id, f"☠️ <b>Заявка #{request_id}</b> стала <b>МЁРТВОЙ</b> (юзер не подтвердил).", thread_id)
            except Exception:
                pass
        try:
            await bot.send_message(user_id, "☠️ Ты не подтвердил активность — заявка закрыта как <b>МЁРТВАЯ</b>.")
        except Exception:
            pass


async def qr_timeout_job(request_id: int):
    await asyncio.sleep(QR_SCAN_SECONDS)
    req = request_get(request_id)
    if not req:
        return
    if req["status"] in ("qr_sent", "waiting_qr"):
        request_update(request_id, status="expired", finished_at=now_ts(), payout_usd=0, payout_rub=0, result="expired")
        chat_id = req.get("assigned_chat_id")
        thread_id = req.get("assigned_thread_id")
        if chat_id:
            try:
                await group_send(chat_id, f"⏳ <b>Заявка #{request_id}</b> истекла по таймауту QR.", thread_id)
            except Exception:
                pass
        try:
            await bot.send_message(req["req_user_id"], "⏳ Время ожидания QR истекло. Заявка закрыта.")
        except Exception:
            pass


# ============================================================
# USER FLOW (ЛИЧКА)
# ============================================================
@dp.message(CommandStart())
async def start_cmd(message: Message):
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)

    if is_banned(uid) and not is_admin(uid):
        await message.answer(
            "⛔️ <b>Доступ ограничен</b>\n\n"
            "Ты заблокирован и не можешь пользоваться ботом.\n"
            "Если это ошибка — напиши администратору.",
        )
        return

    await message.answer(
        "👋 <b>Добро пожаловать!</b>\n\n"
        "Здесь ты сдаёшь номер в очередь, а после холда получаешь оплату 💸\n\n"
        "• <b>Сдать номер</b> — кнопка ниже\n"
        "• <b>Баланс</b> — покажет текущие выплаты\n"
        "• <b>Статистика</b> — сколько сдал и заработал\n\n"
        "<i>Отмена любого действия: нажми кнопку “Отмена” под сообщением.</i>",
        reply_markup=main_menu(),
    )


@dp.message(Command("admin"))
async def admin_cmd(message: Message):
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        await message.answer("⛔️ <b>Нет доступа</b>\n\n<i>Эта команда доступна только администраторам.</i>")
        return
    await message.answer(
        "🛠 <b>Админ-панель</b>\n\n"
        "Выбери раздел ниже 👇\n"
        "<i>Подсказка:</i> статистика и отчёт — в один клик.",
        reply_markup=admin_menu(),
    )


# ============================================================
# BROADCAST (полностью переработано)
# ============================================================
def kb_broadcast_confirm() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Отправить (HTML)", callback_data="bc_send_html")],
        [InlineKeyboardButton(text="📄 Отправить как текст", callback_data="bc_send_plain")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
    ])

def _broadcast_extra_pack(text: str) -> str:
    return json.dumps({"text": text}, ensure_ascii=False)

def _broadcast_extra_unpack(extra: Optional[str]) -> str:
    if not extra:
        return ""
    try:
        obj = json.loads(extra)
        return str(obj.get("text", ""))
    except Exception:
        return str(extra)

async def _broadcast_send_to_user(bot: Bot, user_id: int, text: str, mode: str) -> str:
    """Возвращает: 'ok_html', 'ok_plain', 'fail'. Никогда не кидает TelegramBadRequest наружу."""
    # Режим plain делаем максимально безопасным: экранируем HTML и отправляем как HTML.
    if mode == "plain":
        safe = html.escape(text)
        await bot.send_message(user_id, safe, parse_mode="HTML")
        return "ok_plain"

    # mode == 'html'
    try:
        await bot.send_message(user_id, text, parse_mode="HTML")
        return "ok_html"
    except TelegramBadRequest:
        # Если разметка битая — отправляем как обычный текст (экранируем) и НЕ падаем.
        safe = html.escape(text)
        await bot.send_message(user_id, safe, parse_mode="HTML")
        return "ok_plain"


@dp.message(F.chat.type == "private", F.text)
async def private_text_router(message: Message):
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)

    if is_banned(uid) and not is_admin(uid):
        await message.answer("⛔️ <b>Доступ ограничен</b>\nТы заблокирован в боте.")
        return

    text = (message.text or "").strip()

    if text.lower() == "/cancel":
        clear_state(uid)
        await message.answer("✅ Отменено.", reply_markup=main_menu())
        return

    st = get_state(uid)

    # ====== ADMIN MENU ======
    if is_admin(uid):
        if text == "⬅️ Закрыть админку":
            clear_state(uid)
            await message.answer("✅ Админка закрыта.", reply_markup=main_menu())
            return

        if text == "👑 Админы":
            clear_state(uid)
            await message.answer(
                "👑 <b>Админы</b>\n\n"
                "Управление доступом к админке:\n"
                "• ➕ добавить\n"
                "• ➖ удалить\n"
                "• 📋 список",
                reply_markup=admin_admins_menu(),
            )
            return

        if text == "👥 Группы":
            clear_state(uid)
            await message.answer(
                "👥 <b>Группы</b>\n\n"
                "Подключение рабочих чатов:\n"
                "• ➕ добавить группу\n"
                "• ➖ удалить группу\n"
                "• 📋 список групп\n\n"
                "<i>После добавления включи в группе:</i> <code>/work</code>",
                reply_markup=admin_groups_menu(),
            )
            return

        if text == "⬅️ Назад (админка)":
            clear_state(uid)
            await message.answer(
        "🛠 <b>Админ-панель</b>\n\n"
        "Выбери раздел ниже 👇\n"
        "<i>Подсказка:</i> статистика и отчёт — в один клик.",
        reply_markup=admin_menu(),
    )
            return

        if text == "➕ Добавить админа":
            set_state(uid, step="admin_add_admin")
            await message.answer("Пришли <b>ID</b> пользователя (числом).")
            return

        if text == "➖ Удалить админа":
            set_state(uid, step="admin_remove_admin")
            await message.answer("Пришли <b>ID</b> админа для удаления.")
            return

        if text == "📋 Список админов":
            ids = admins_list()
            lines = [f"• <code>{a}</code> — {username_of_safe(a)}" for a in ids]
            await message.answer("👑 <b>Список админов</b>\n" + "\n".join(lines))
            return

        if text == "➕ Добавить группу":
            set_state(uid, step="admin_add_group")
            await message.answer("Пришли <b>ID группы</b> (<code>chat_id</code>, отрицательное число), пример:\n<code>-1001234567890</code>")
            return

        if text == "➖ Удалить группу":
            set_state(uid, step="admin_remove_group")
            await message.answer("Пришли <b>ID группы</b> для удаления.")
            return

        if text == "📋 Список групп":
            gs = groups_list()
            if not gs:
                await message.answer("👥 Групп пока нет.")
                return
            lines = []
            for g in gs:
                topics = list_topics(g["chat_id"])
                t = ", ".join(str(x) for x in topics) if topics else "любой"
                lines.append(f"• <code>{g['chat_id']}</code> | {g['title'] or '—'} | enabled=<b>{g['enabled']}</b> | topics: <code>{t}</code>")
            await message.answer("👥 <b>Список групп</b>\n" + "\n".join(lines))
            return

        if st and st["step"] == "admin_add_admin":
            if not text.isdigit():
                await message.answer("⚠️ Нужен <b>ID</b> числом.")
                return
            add_admin(int(text), uid)
            clear_state(uid)
            await message.answer("✅ Админ добавлен.", reply_markup=admin_admins_menu())
            return

        if st and st["step"] == "admin_remove_admin":
            if not text.isdigit():
                await message.answer("⚠️ Нужен <b>ID</b> числом.")
                return
            remove_admin(int(text))
            clear_state(uid)
            await message.answer("✅ Готово.", reply_markup=admin_admins_menu())
            return

        if st and st["step"] == "admin_add_group":
            if not text.lstrip("-").isdigit():
                await message.answer("⚠️ Нужен <code>chat_id</code> (отрицательное число).")
                return
            chat_id = int(text)
            upsert_group(chat_id, title="", added_by=uid)
            clear_state(uid)
            await message.answer(
                "✅ Группа добавлена.\n"
                "В группе админ должен выполнить:\n"
                "• <code>/Work</code> — включить выдачу\n"
                "• <code>/Topik</code> — (в теме) добавить тему\n"
                "• <code>/QR</code> / <code>/Code</code> — выдача номера",
                reply_markup=admin_groups_menu()
            )
            return

        if st and st["step"] == "admin_remove_group":
            if not text.lstrip("-").isdigit():
                await message.answer("⚠️ Нужен <code>chat_id</code>.")
                return
            delete_group(int(text))
            clear_state(uid)
            await message.answer("✅ Группа удалена.", reply_markup=admin_groups_menu())
            return

        if text == "📥 Очереди":
            await message.answer(
                "📥 <b>Очереди</b>\n\n"
                "Просмотр и чистка очередей:\n"
                "• 🟦 QR / 🟩 CODE\n"
                "• ☠️ мёртвые\n"
                "• 📦 все заявки за сегодня\n"
                "• 🧹 удалить номер по телефону",
                reply_markup=admin_queue_menu(),
            )
            return

        if text == "📊 Статистика":
            c_code, c_qr, dead, success, usd, rub = admin_counts()
            await message.answer(
                "📊 <b>Статистика за сегодня</b>\n\n"
                "📥 <b>Очереди</b>\n"
                f"• 🟩 CODE: <b>{c_code}</b>\n"
                f"• 🟦 QR: <b>{c_qr}</b>\n\n"
                "📌 <b>Результаты</b>\n"
                f"• ☠️ Мёртвых: <b>{dead}</b>\n"
                f"• ✅ Успешных: <b>{success}</b>\n\n"
                "💸 <b>Начислено</b>\n"
                f"• USD: <b>{usd:.2f}$</b>\n"
                f"• RUB: <b>{rub:.0f}₽</b>\n\n"
                "<i>Для полного отчёта нажми:</i> <b>📄 Отчёт TXT</b>"
            )
            return


        if text == "📄 Отчёт TXT":
            clear_state(uid)
            await message.answer(
                "📄 <b>Отчёт TXT</b>\n\n"
                "Сформирую полный отчёт за сегодня в формате TXT:\n"
                "• все поставленные номера\n"
                "• время работы (HH:MM:SS)\n"
                "• статус и выплата\n\n"
                "<i>Сейчас сформирую и отправлю файл…</i>"
            )
            await send_report_txt(message)
            return

        if text == "📦 Архив/Сброс":
            clear_state(uid)
            await message.answer(
                "📦 <b>Архив / Сброс</b>\n\n"
                "• Архивирует статистику за текущую дату\n"
                "• Обнуляет дневные показатели\n\n"
                "⚠️ <b>Действие необратимо</b>\n"
                "<i>Чтобы продолжить — выбери действие ниже.</i>",
                reply_markup=archive_menu()
            )
            return


        if text == "📦 Архивировать сегодня":
            if not is_admin(uid):
                await message.answer("⛔️ Только <b>админ</b> может архивировать.")
                return
            day = now_day()
            try:
                report_path = archive_day(day, uid)
            except Exception as e:
                await message.answer(f"⚠️ Не удалось сделать архив: <code>{e}</code>", reply_markup=admin_menu())
                return

            await message.answer(
                f"✅ <b>Архив готов</b> за <code>{day}</code>\n"
                f"• Отчёт сохранён и прикреплён файлом ниже.",
                reply_markup=admin_menu(),
            )
            try:
                await message.answer_document(FSInputFile(report_path))
            except Exception as e:
                await message.answer(f"⚠️ Не удалось отправить файл отчёта: <code>{e}</code>")
            return

        if text == "⬅️ Назад" and is_admin(uid):
            clear_state(uid)
            await message.answer("👑 <b>Админка</b>", reply_markup=admin_menu())
            return


        if st and st["step"] == "admin_report_day":
            raw = text.lower()
            day = now_day() if raw in ("", "сегодня", "today") else text
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except Exception:
                await message.answer("⚠️ Неверная дата. Пример: <code>2026-03-03</code>")
                return
            report = make_report_txt_for_day(day)
            path = REPORT_DIR / f"report_{day}.txt"
            path.write_text(report, encoding="utf-8")
            clear_state(uid)
            await message.answer_document(FSInputFile(str(path)), caption=f"📄 Отчет за <b>{day}</b>", reply_markup=admin_menu())
            return

        if st and st["step"] == "admin_archive_day":
            raw = text.lower()
            day = now_day() if raw in ("", "сегодня", "today") else text
            try:
                datetime.strptime(day, "%Y-%m-%d")
            except Exception:
                await message.answer("⚠️ Неверная дата. Пример: <code>2026-03-03</code>")
                return
            p = archive_day(day, uid)
            clear_state(uid)
            await message.answer_document(FSInputFile(p), caption=f"✅ Архив за <b>{day}</b> создан", reply_markup=admin_menu())
            return

        if text == "⛔️ Блокировки":
            clear_state(uid)
            await message.answer(
                "⛔️ <b>Блокировки</b>\n\n"
                "Управление доступом пользователей:\n"
                "• ⛔️ заблокировать\n"
                "• ✅ разблокировать\n"
                "• 📋 список",
                reply_markup=admin_bans_menu(),
            )
            return

        if text == "⛔️ Заблокировать":
            set_state(uid, step="admin_ban_user")
            await message.answer("Пришли: <code>ID причина</code>\nПример: <code>123456789 спам</code>")
            return

        if text == "✅ Разблокировать":
            set_state(uid, step="admin_unban_user")
            await message.answer("Пришли <b>ID</b> пользователя.")
            return

        if text == "📋 Список блокировок":
            rows = bans_list()
            if not rows:
                await message.answer("📋 Список блокировок пуст.")
                return
            lines = []
            for (bid, reason, by, at) in rows:
                lines.append(f"• <code>{int(bid)}</code> — {username_of_safe(int(bid))} | {reason or '—'}")
            await message.answer("📋 <b>Блокировки</b>\n" + "\n".join(lines))
            return

        if st and st["step"] == "admin_ban_user":
            parts = text.split(maxsplit=1)
            if not parts or not parts[0].isdigit():
                await message.answer("⚠️ Формат: <code>ID причина</code>")
                return
            target = int(parts[0])
            reason = parts[1] if len(parts) > 1 else ""
            ban_user(target, reason, uid)
            clear_state(uid)
            await message.answer("✅ Пользователь заблокирован.", reply_markup=admin_bans_menu())
            return

        if st and st["step"] == "admin_unban_user":
            if not text.isdigit():
                await message.answer("⚠️ Нужен <b>ID</b>.")
                return
            unban_user(int(text))
            clear_state(uid)
            await message.answer("✅ Пользователь разблокирован.", reply_markup=admin_bans_menu())
            return

        
        if text == "📣 Рассылка":
            set_state(uid, step="admin_broadcast_wait_text")
            # ВАЖНО: не пишем сырой <code> и т.п. — иначе при parse_mode=HTML можно словить ошибку.
            await message.answer(
                "📣 <b>Рассылка</b>\n\n"
                "Пришли текст рассылки <b>одним</b> сообщением.\n\n"
                "Поддерживается HTML-разметка: &lt;b&gt; &lt;i&gt; &lt;code&gt;\n"
                "Если разметка будет сломана — бот сам отправит сообщение как обычный текст.\n\n"
                "<i>Отмена:</i> /cancel",
            )
            return

        # Шаг 1: получили текст
        if st and st["step"] == "admin_broadcast_wait_text":
            broadcast_text = message.text or ""
            if not broadcast_text.strip():
                await message.answer("❗️Пришли текст одним сообщением (не пустой).")
                return

            set_state(uid, step="admin_broadcast_confirm", extra=_broadcast_extra_pack(broadcast_text))

            await message.answer(
                "🧪 <b>Предпросмотр</b>\n"
                "Ниже бот попробует показать, как сообщение будет выглядеть в HTML.\n"
                "Если разметка битая — покажу безопасный вариант.",
            )

            # Попробуем показать реальный рендер
            try:
                await message.answer(broadcast_text, parse_mode="HTML")
            except TelegramBadRequest:
                await message.answer("⚠️ HTML-разметка в сообщении битая — отправлю как текст (без форматирования).")
                await message.answer(html.escape(broadcast_text), parse_mode="HTML")

            await message.answer(
                "Отправлять? Выбери режим:",
                reply_markup=kb_broadcast_confirm(),
            )
            return

        # Сюда текст больше не принимаем — ждём кнопку
        if st and st["step"] == "admin_broadcast_confirm":
            await message.answer("⏳ Я жду кнопки подтверждения (или /cancel).")
            return
        if text == "⬅️ Закрыть админку":
            clear_state(uid)
            await message.answer("✅ Админка закрыта.", reply_markup=main_menu())
            return

    # ====== USER MENU ======
    if text == "📤 Сдать номер":
        set_state(uid, step="waiting_method")
        await message.answer(
            "🧩 <b>Выбор метода</b>\n\n"
            "Выбери способ работы для номера:\n\n"
            "• 🟦 <b>QR</b> — будет запрошен QR\n"
            "• 🟩 <b>КОД</b> — будет запрошен код\n\n"
            "<i>Если передумал — нажми “Отмена”.</i>",
            reply_markup=kb_choose_method(),
        )
        return

    if text == "💰 Баланс":
        u = get_user(uid)
        await message.answer(f"💰 <b>Баланс</b>\nUSD: <b>{u['balance_usd']:.2f}$</b>\nRUB: <b>{u['balance_rub']:.0f}₽</b>")
        return

    if text == "📊 Моя статистика":
        u = get_user(uid)
        await message.answer("📊 <b>Моя статистика</b>\n"
                             f"Сдано номеров: <b>{u['rented']}</b>\n"
                             f"Заработано: <b>{u['earned_usd']:.2f}$</b> / <b>{u['earned_rub']:.0f}₽</b>")
        return

    if text == "📜 Мои номера":
        await message.answer(build_user_history_text(uid), reply_markup=main_menu())
        return

    if st and st["step"] == "waiting_method":
        m = text.lower()
        if m in ("qr", "кьюар", "куар"):
            set_state(uid, step="waiting_number", method="QR")
            await message.answer(
                "📥 <b>Отправь номер</b>\n\n"
                "Формат: <code>+7/7/8XXXXXXXXXX</code>\n"
                "Пример: <code>+79991234567</code>\n\n"
                "<i>Без пробелов и лишних символов.</i>",
                reply_markup=kb_cancel(),
            )
            return
        if m in ("код", "code"):
            set_state(uid, step="waiting_number", method="CODE")
            await message.answer(
                "📥 <b>Отправь номер</b>\n\n"
                "Формат: <code>+7/7/8XXXXXXXXXX</code>\n"
                "Пример: <code>+79991234567</code>\n\n"
                "<i>Без пробелов и лишних символов.</i>",
                reply_markup=kb_cancel(),
            )
            return
        await message.answer("⚠️ Выбери метод кнопками ниже.", reply_markup=kb_choose_method())
        return

    if st and st["step"] == "waiting_number":
        number = text.replace(" ", "")
        if not PHONE_RE.match(number):
            await message.answer("⚠️ Неверный формат. Пример: <code>+79991234567</code>")
            return
        kind = st.get("method") or "QR"
        # 🔒 Ограничение: один и тот же номер можно поставить только 1 раз в день
        day_start = int(datetime.strptime(now_day(), "%Y-%m-%d").timestamp())
        day_end = day_start + 24 * 3600
        dup = db_one("SELECT COUNT(*) FROM requests WHERE number=? AND created_at>=? AND created_at<?", (number, day_start, day_end))[0]
        if int(dup) > 0:
            await message.answer(
                "⛔️ <b>Этот номер уже был поставлен сегодня</b>\n\n"
                f"• Номер: <code>{number}</code>\n"
                "• Правило: <b>1 номер = 1 раз в день</b> ✅\n\n"
                "<i>Поставь другой номер или попробуй завтра.</i>",
                reply_markup=main_menu(),
            )
            clear_state(uid)
            return
        rid = request_create(uid, number, kind)
        clear_state(uid)
        await message.answer(
            "✅ <b>Номер принят</b>\n\n"
            f"• Номер: <code>{number}</code>\n"
            f"• Метод: <b>{'QR' if kind=='QR' else 'КОД'}</b>\n"
            f"• Заявка: <code>#{rid}</code>\n\n"
            "<i>Когда номер возьмут в работу — я пришлю уведомление.</i>",
            reply_markup=main_menu(),
        )
        return

    if st and st["step"] == "waiting_code":
        if not CODE_RE.match(text):
            await message.answer("⚠️ Нужен <b>6-значный</b> код.")
            return
        request_id = int(st.get("extra") or 0)
        req = request_get(request_id)
        if not req or req["req_user_id"] != uid:
            clear_state(uid)
            await message.answer("ℹ️ Заявка не найдена/устарела.", reply_markup=main_menu())
            return
        request_update(request_id, code=text, status="code_received")
        clear_state(uid)
        await message.answer("✅ <b>Код принят</b>. Ожидай подтверждение в группе.")
        chat_id = req.get("assigned_chat_id")
        thread_id = req.get("assigned_thread_id")
        if chat_id:
            try:
                await group_send(chat_id, f"🔑 <b>Код получен</b> по заявке <code>#{request_id}</code>\n"
                                         f"Номер: <code>{req['number']}</code>\n"
                                         f"Код: <code>{text}</code>",
                                 thread_id,
                                 reply_markup=kb_group_confirm_code(request_id))
            except Exception:
                pass
        return

    await message.answer("ℹ️ Используй меню 👇", reply_markup=main_menu())


# ============================================================
# GROUP FLOW (команды)
# ============================================================

@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/work(\s|$)", flags=re.I))
async def work_cmd(message: Message):
    """
    /work — включает работу в группе (и пишет текущий статус)
    Работает независимо от регистра: /Work /work /WORK
    """
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)

    if not is_admin(uid):
        await message.reply("⛔️ Только <b>админ</b> может включать работу в группе.")
        return

    ensure_group(message.chat.id, message.chat.title or "")
    set_group_enabled(message.chat.id, 1)

    topics = list_topics(message.chat.id)
    if topics:
        topics_text = "✅ <b>Разрешённые топики:</b> " + ", ".join(f"<code>{t}</code>" for t in topics)
    else:
        topics_text = "✅ <b>Топики не ограничены</b> (бот работает во всех темах)."

    await message.reply(
        "🟢🟢🟢\n"
        "✨ <b>Группа включена</b>\n\n"
        "🧾 <b>Выдача номеров</b>\n"
        "• <code>/qr</code> — взять номер <b>QR</b>\n"
        "• <code>/code</code> — взять номер <b>CODE</b>\n\n"
        "🧵 <b>Топики (темы)</b>\n"
        "• <code>/topik</code> — добавить текущий топик\n"
        "• <code>/topiklist</code> — список топиков\n"
        "• <code>/topikdel</code> — удалить текущий топик\n\n"
        f"{topics_text}\n\n"
        "<i>Подсказка:</i> статус — <code>/status</code>"
    )


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/workoff(\s|$)", flags=re.I))
async def workoff_cmd(message: Message):
    """
    /workoff — выключает работу в группе
    """
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        await message.reply("⛔️ Только <b>админ</b> может выключать работу.")
        return

    g = get_group(message.chat.id)
    if not g:
        await message.reply("⚠️ Эта группа не подключена в админке.")
        return

    set_group_enabled(message.chat.id, 0)
    await message.reply(
        "🔴🔴🔴\n"
        "⛔️ <b>Группа выключена</b>\n\n"
        "Выдача номеров остановлена.\n\n"
        "Чтобы включить обратно — <code>/work</code>."
    )


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/status(\s|$)", flags=re.I))
async def status_cmd(message: Message):
    """
    /status — показывает статус группы/топиков
    """
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        return

    g = get_group(message.chat.id)
    if not g:
        await message.reply("⚠️ Группа не подключена.\nДобавь её в /admin → <b>Группы</b>.")
        return

    topics = list_topics(message.chat.id)
    t = "везде" if not topics else ", ".join(str(x) for x in topics)
    st = "✅ включена" if g["enabled"] == 1 else "⛔️ выключена"
    await message.reply(
        "🧩 <b>Статус группы</b>\n\n"
        f"• Работа: <b>{st}</b>\n"
        f"• Топики: <code>{t}</code>\n\n"
        "<i>Если выдача не работает — включи:</i> <code>/work</code>"
    )


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/topik(\s|$)", flags=re.I))
async def topik_add_cmd(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        return
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        await message.reply("⛔️ Только <b>админ</b> может настраивать темы.")
        return
    thread_id = message.message_thread_id
    if not thread_id:
        await message.reply("⚠️ Команду <code>/Topik</code> нужно писать <b>внутри темы</b> (topic).")
        return
    upsert_group(message.chat.id, message.chat.title or "", uid)
    add_topic(message.chat.id, int(thread_id), uid)
    await message.reply(f"✅ Тема добавлена: <code>{thread_id}</code>")


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/topikdel(\s|$)", flags=re.I))
async def topik_del_cmd(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        return
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        await message.reply("⛔️ Только <b>админ</b> может настраивать темы.")
        return
    thread_id = message.message_thread_id
    if not thread_id:
        await message.reply("⚠️ Команду <code>/TopikDel</code> нужно писать <b>внутри темы</b> (topic).")
        return
    del_topic(message.chat.id, int(thread_id))
    await message.reply(f"✅ Тема удалена: <code>{thread_id}</code>")


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/topiklist(\s|$)", flags=re.I))
async def topik_list_cmd(message: Message):
    if message.chat.type not in ("group", "supergroup"):
        return
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if not is_admin(uid):
        await message.reply("⛔️ Только <b>админ</b> может смотреть темы.")
        return
    topics = list_topics(message.chat.id)
    if not topics:
        await message.reply("ℹ️ Темы не заданы — бот отвечает <b>везде</b>.")
        return
    t = "\n".join([f"• <code>{x}</code>" for x in topics])
    await message.reply("🧵 <b>Разрешённые темы</b>\n" + t)


async def handle_take_number(message: Message, kind: str):
    g = get_group(message.chat.id)
    if not g:
        await message.reply("⚠️ Эта группа не подключена в админке. Добавь её в /admin → <b>Группы</b>.")
        return
    if g["enabled"] != 1:
        await message.reply("⛔️ Работа в группе выключена. Админ должен выполнить <code>/Work</code>.")
        return

    thread_id = message.message_thread_id
    if not allowed_in_topic(message.chat.id, thread_id):
        await message.reply("🧵 Команда разрешена только в рабочих темах. Открой нужный топик или добавь его через <code>/Topik</code>.")
        return

    rid = take_next_request(kind, message.chat.id, message.from_user.id, thread_id)
    if not rid:
        await message.reply("📭 <b>Очередь пуста</b>\n\n<i>Попроси поставить номера в очередь.</i>")
        return

    req = request_get(rid)

    try:
        m = await bot.send_message(req["req_user_id"],
                                   "⚡️ <b>Твой номер взяли в работу</b>\n\n"
                                   "Чтобы продолжить — нажми кнопку ниже 👇\n"
                                   "<i>Если не подтвердить, заявка станет “мёртвой”.</i>",
                                   reply_markup=kb_user_alive(rid))
        request_update(rid, user_confirm_msg_id=m.message_id)
        asyncio.create_task(user_confirm_job(rid))
    except Exception:
        request_update(rid, status="failed", finished_at=now_ts(), result="failed")
        await message.reply("❌ Не смог написать пользователю. Заявка закрыта как <b>FAILED</b>.")
        return

    await group_send(
        message.chat.id,
        "📌 <b>Номер выдан</b>\n\n"
        f"• Номер: <code>{req['number']}</code>\n"
        f"• Метод: <b>{'QR' if kind=='QR' else 'CODE'}</b>\n"
        f"• Заявка: <code>#{rid}</code>\n\n"
        "⚡️ Ждём подтверждение пользователя…\n"
        "<i>Если не подтвердит — заявка станет мёртвой.</i>",
        thread_id,
    )

@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/qr(\s|$)", flags=re.I))
async def group_qr_cmd(message: Message):
    await handle_take_number(message, "QR")


@dp.message(F.chat.type.in_({"group", "supergroup"}), F.text.regexp(r"^/code(\s|$)", flags=re.I))
async def group_code_cmd(message: Message):
    await handle_take_number(message, "CODE")






# ============================================================
# QR PHOTO (В ГРУППЕ — ТОЛЬКО ОТВЕТОМ НА ПРОМПТ)
# ============================================================
@dp.message(F.chat.type.in_({"group", "supergroup"}), F.photo)
async def group_photo_qr_router(message: Message):
    """
    Принимаем QR-фото прямо в группе, НО только если фото отправлено ответом
    на сообщение-промпт от бота (иначе игнорируем).
    """
    # Нужно, чтобы это было reply
    if not message.reply_to_message:
        return

    # И чтобы reply был на сообщение бота
    if not message.reply_to_message.from_user or message.reply_to_message.from_user.id != (await bot.me()).id:
        return

    chat_id = message.chat.id
    thread_id = message.message_thread_id
    reply_mid = message.reply_to_message.message_id

    # Ищем активную заявку, где prompt_msg_id == reply_mid
    row = db_one(
        """SELECT id FROM requests
           WHERE assigned_chat_id=?
             AND (assigned_thread_id IS ? OR assigned_thread_id=?)
             AND status IN ('assigned_confirmed','waiting_qr')
             AND group_qr_prompt_msg_id=? 
           ORDER BY created_at DESC LIMIT 1""",
        (chat_id, thread_id, thread_id, reply_mid),
    )
    if not row:
        return

    request_id = int(row[0])
    req = request_get(request_id)
    if not req:
        return

    # Берём file_id и отправляем пользователю (без скачивания)
    photo = message.photo[-1]
    request_update(request_id, qr_file_id=photo.file_id, status="qr_sent")

    try:
        umsg = await bot.send_photo(
            req["req_user_id"],
            photo=photo.file_id,
            caption="📷 <b>Твой QR готов</b>\nНажми <b>Готово</b> после скана или <b>Скип</b>.",
            reply_markup=kb_user_qr_done(request_id),
        )
        request_update(request_id, user_qr_msg_id=umsg.message_id)
        asyncio.create_task(qr_timeout_job(request_id))
    except Exception:
        request_update(request_id, status="failed", finished_at=now_ts(), result="failed")
        await message.reply("❌ Не смог отправить QR пользователю. Заявка закрыта.")
        return

    await message.reply("✅ <b>QR принят</b> и отправлен пользователю. Ждём <b>Готово/Скип</b>.")

# ============================================================
# QR PHOTO (в ЛС)
# ============================================================
@dp.message(F.chat.type == "private", F.photo)
async def private_photo_router(message: Message):
    uid = message.from_user.id
    ensure_user(uid, message.from_user.username)
    if is_banned(uid) and not is_admin(uid):
        await message.answer("⛔️ Ты заблокирован.")
        return

    st = get_state(uid)
    if not st or st["step"] != "group_wait_qr_photo":
        await message.answer("📷 <b>Фото принято</b>, но сейчас оно <b>не требуется</b>.\n\nℹ️ Если это QR для работы — отправь его <b>ответом</b> на сообщение бота в группе.")
        return

    request_id = int(st.get("extra") or 0)
    req = request_get(request_id)
    if not req:
        clear_state(uid)
        await message.answer("ℹ️ Заявка не найдена.")
        return

    photo = message.photo[-1]
    file = await bot.get_file(photo.file_id)
    out_path = QR_DIR / f"qr_{request_id}_{now_ts()}.jpg"
    await bot.download_file(file.file_path, destination=str(out_path))

    request_update(request_id, qr_file_id=photo.file_id, qr_path=str(out_path), status="qr_sent")

    try:
        umsg = await bot.send_photo(req["req_user_id"],
                                    photo=FSInputFile(str(out_path)),
                                    caption="📷 <b>Твой QR готов</b>\nНажми <b>Готово</b> после скана или <b>Скип</b>.",
                                    reply_markup=kb_user_qr_done(request_id))
        request_update(request_id, user_qr_msg_id=umsg.message_id)
        asyncio.create_task(qr_timeout_job(request_id))
    except Exception:
        request_update(request_id, status="failed", finished_at=now_ts(), result="failed")
        await message.answer("❌ Не смог отправить QR пользователю. Заявка закрыта.")
        clear_state(uid)
        return

    clear_state(uid)
    await message.answer("✅ <b>QR отправлен</b> пользователю. Ждём <b>Готово/Скип</b>.")


# ============================================================
# CALLBACKS
# ============================================================
@dp.callback_query()
async def callbacks(cb: CallbackQuery):
    data = cb.data or ""
    uid = cb.from_user.id
    ensure_user(uid, cb.from_user.username)

    # --- universal cancel ---
    if data == "cancel":
        clear_state(uid)
        await cb.answer("Отменено")
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        if cb.message.chat.type == "private":
            await cb.message.answer("✅ <b>Действие отменено</b>.", reply_markup=main_menu())
        return


    # --- broadcast confirm (private, admin) ---
    if data in ("bc_send_html", "bc_send_plain"):
        if not is_admin(uid):
            await cb.answer("Нет доступа", show_alert=True)
            return

        st = get_state(uid)
        if not st or st.get("step") != "admin_broadcast_confirm":
            await cb.answer("Неактуально")
            return

        text = _broadcast_extra_unpack(st.get("extra"))
        mode = "html" if data == "bc_send_html" else "plain"
        clear_state(uid)

        await cb.answer("Стартую рассылку")
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

        users = db_all("SELECT user_id FROM users")
        ok_html = ok_plain = fail = 0

        await cb.message.answer(f"📣 Рассылка запущена. Получателей: <b>{len(users)}</b>.", parse_mode="HTML")

        for (u_id,) in users:
            try:
                res = await _broadcast_send_to_user(bot, int(u_id), text, mode=mode)
                if res == "ok_html":
                    ok_html += 1
                elif res == "ok_plain":
                    ok_plain += 1
                else:
                    fail += 1
            except Exception:
                fail += 1
            await asyncio.sleep(0.05)

        total_ok = ok_html + ok_plain
        await cb.message.answer(
            "✅ <b>Готово</b>\n\n"
            f"Успешно: <b>{total_ok}</b>\n"
            f"• HTML: <b>{ok_html}</b>\n"
            f"• Текст: <b>{ok_plain}</b>\n"
            f"Ошибки: <b>{fail}</b>",
            parse_mode="HTML",
        )
        return

    # --- choose method (private) ---
    if data.startswith("choose_method:"):
        method = data.split(":", 1)[1]
        st = get_state(uid)
        if not st or st.get("step") != "waiting_method":
            await cb.answer("Неактуально")
            return
        if method not in ("QR", "CODE"):
            await cb.answer("Ошибка")
            return
        set_state(uid, step="waiting_number", method=method)
        await cb.answer("✅")
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        await cb.message.answer(
            "📥 <b>Отправь номер</b>\n\n"
            "Формат: <code>+7/7/8XXXXXXXXXX</code>\n"
            "Пример: <code>+79991234567</code>\n\n"
            "<i>Без пробелов и лишних символов.</i>",
            reply_markup=kb_cancel(),
        )
        return

    if data.startswith("user_alive:"):
        request_id = int(data.split(":")[1])
        req = request_get(request_id)
        if not req or req["req_user_id"] != uid:
            await cb.answer("Не твоя заявка.", show_alert=True)
            return
        if req["status"] != "need_user_confirm":
            await cb.answer("Уже не актуально.")
            return

        request_update(request_id, status="assigned_confirmed")
        await cb.answer("✅")

        try:
            await bot.edit_message_reply_markup(chat_id=uid, message_id=req["user_confirm_msg_id"], reply_markup=None)
        except Exception:
            pass

        chat_id = req.get("assigned_chat_id")
        thread_id = req.get("assigned_thread_id")
        if chat_id:
            try:
                await group_send(chat_id,
                                 "✅ <b>Пользователь в сети</b>\n\n"
                                 f"• Заявка: <code>#{request_id}</code>\n"
                                 f"• Номер: <code>{req['number']}</code>\n\n"
                                 "Выбери следующий шаг 👇",
                                 thread_id,
                                 reply_markup=kb_group_actions_waiting(req["kind"], request_id))
            except Exception:
                pass
        return

    if data.startswith("grp_need_qr:"):
        request_id = int(data.split(":")[1])
        req = request_get(request_id)
        if not req:
            await cb.answer("Заявка не найдена.", show_alert=True)
            return
        if req["status"] not in ("assigned_confirmed", "waiting_qr"):
            await cb.answer("Не тот статус.", show_alert=True)
            return
        request_update(request_id, status="waiting_qr")
        clear_state(uid)  # фото ждём в группе ответом на сообщение, стейт не нужен
        await cb.answer("Ок.")
        # Просим фото прямо в группе, но ТОЛЬКО ответом на это сообщение (чтобы не ловить весь мусор)
        prompt = await cb.message.reply(
            "📷 <b>Нужен QR</b>\n\n"
            "Пришли <b>QR-фото</b> прямо сюда, но <b>ОТВЕТОМ</b> на это сообщение.\n"
            "Так бот примет только нужное фото ✅"
        )
        request_update(request_id, group_qr_prompt_msg_id=prompt.message_id)

        return

    if data.startswith("grp_code_sent:"):
        request_id = int(data.split(":")[1])
        req = request_get(request_id)
        if not req:
            await cb.answer("Заявка не найдена.", show_alert=True)
            return
        if req["status"] not in ("assigned_confirmed", "code_wait"):
            await cb.answer("Не тот статус.", show_alert=True)
            return
        request_update(request_id, status="code_wait")
        try:
            set_state(req["req_user_id"], step="waiting_code", extra=str(request_id))
            await bot.send_message(
                req["req_user_id"],
                "🔑 <b>Нужен код</b>\n\n"
                "Пришли <b>6-значный</b> код одним сообщением.\n\n"
                "<i>Если передумал — нажми “Отмена”.</i>",
                reply_markup=kb_cancel(),
            )
        except Exception:
            pass
        await cb.answer("Ок.")
        return

    if data.startswith("user_qr_done:") or data.startswith("user_qr_skip:"):
        request_id = int(data.split(":")[1])
        action = "done" if data.startswith("user_qr_done:") else "skip"
        req = request_get(request_id)
        if not req or req["req_user_id"] != uid:
            await cb.answer("Не твоя заявка.", show_alert=True)
            return
        if req["status"] != "qr_sent":
            await cb.answer("Уже не актуально.")
            return

        request_update(request_id, status="scanned" if action == "done" else "skipped")
        await cb.answer("✅")

        try:
            await bot.edit_message_reply_markup(chat_id=uid, message_id=req["user_qr_msg_id"], reply_markup=None)
        except Exception:
            pass

        chat_id = req.get("assigned_chat_id")
        thread_id = req.get("assigned_thread_id")
        if chat_id:
            try:
                await group_send(chat_id,
                                 "📷 <b>Реакция по QR</b>\n"
                                 f"Заявка: <code>#{request_id}</code>\n"
                                 f"Номер: <code>{req['number']}</code>\n"
                                 f"Статус: <b>{'ГОТОВО' if action=='done' else 'СКИП'}</b>",
                                 thread_id,
                                 reply_markup=kb_group_confirm_code(request_id))
            except Exception:
                pass
        return

    if data.startswith("grp_confirm:") or data.startswith("grp_fail:"):
        request_id = int(data.split(":")[1])
        req = request_get(request_id)
        if not req:
            await cb.answer("Заявка не найдена.", show_alert=True)
            return
        if req["status"] not in ("code_received", "scanned", "skipped"):
            await cb.answer("Не тот статус.", show_alert=True)
            return

        if data.startswith("grp_fail:"):
            request_update(request_id, status="failed", finished_at=now_ts(), payout_usd=0, payout_rub=0, result="failed")
            await cb.answer("Ок.")
            try:
                await bot.send_message(req["req_user_id"], f"❌ Заявка <code>#{request_id}</code> — <b>не встала</b>. Начисление: <b>0$</b>.")
            except Exception:
                pass
            try:
                await group_send(req["assigned_chat_id"], f"❌ <b>FAILED</b> — заявка <code>#{request_id}</code>", req["assigned_thread_id"])
            except Exception:
                pass
            try:
                await cb.message.edit_reply_markup(reply_markup=None)
            except Exception:
                pass
            return

        start_ts = now_ts()
        request_update(request_id, status="holding", work_started_at=start_ts, payout_usd=0, payout_rub=0, result="holding")
        await cb.answer("✅")

        # Сообщение о старте холда (таймер с прогрессом)
        try:
            # старт холда
            start_ts = int(start_ts)
            hold_text = (
                "✅ <b>Номер встал</b> — запускаю <b>холд</b>\n\n"
                f"• Номер: <code>{req['number']}</code>\n"
                f"• Поставлен (МСК): <b>{fmt_time_msk(start_ts)}</b>\n\n"
                f"{progress_bar(0, HOLD_SECONDS)}\n"
                f"Осталось: <b>{fmt_duration(HOLD_SECONDS)}</b>\n\n"
                "<i>Начисление будет автоматически после окончания холда ✅</i>"
            )
            hm = await bot.send_message(req["req_user_id"], hold_text)
            request_update(request_id, user_hold_msg_id=hm.message_id)
            asyncio.create_task(hold_timer_job(request_id))
        except Exception:
            pass

        try:
            await group_send(req["assigned_chat_id"],
                             "✅ <b>ВСТАЛО</b>\n"
                             f"Заявка: <code>#{request_id}</code>\n"
                             f"Номер: <code>{req['number']}</code>\n\n"
                             "⏳ Запущен <b>ХОЛД 05:01</b>. Начисление будет после холда автоматически.\n\nКогда работа закончится — нажми <b>💥 Слёт</b> ниже:",
                             req["assigned_thread_id"],
                             reply_markup=kb_group_slip(request_id))
        except Exception:
            pass

        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    if data.startswith("grp_slip:"):
        request_id = int(data.split(":")[1])
        req = request_get(request_id)
        if not req:
            await cb.answer("Заявка не найдена.", show_alert=True)
            return
        if req["status"] not in ("working", "holding"):
            await cb.answer("Нельзя: не в работе.", show_alert=True)
            return

        end_ts = now_ts()
        start_ts = int(req.get("work_started_at") or end_ts)
        worked = max(0, end_ts - start_ts)

        # Если слёт произошёл ДО окончания холда — начисления нет
        if not req.get("hold_passed_at") and req["status"] == "holding":
            request_update(request_id, status="done", work_ended_at=end_ts, worked_seconds=worked,
                           finished_at=end_ts, payout_usd=0, payout_rub=0, result="slip_before_hold")
        else:
            request_update(request_id, status="done", work_ended_at=end_ts, worked_seconds=worked,
                           finished_at=end_ts, result="done")
        await cb.answer("✅")

        dur = fmt_duration(worked)
        paid = "✅ начислено" if req.get("hold_passed_at") else "⛔️ без начисления (холд не пройден)"
        msg = ("💥 <b>СЛЁТ</b>\n"
               f"Заявка: <code>#{request_id}</code>\n"
               f"Номер: <code>{req['number']}</code>\n"
               f"Проработал: <b>{dur}</b>\n"
               f"Статус: <b>{paid}</b>")
        try:
            await group_send(req["assigned_chat_id"], msg, req["assigned_thread_id"])
        except Exception:
            pass
        try:
            await bot.send_message(
                req["req_user_id"],
                "💥 <b>Номер слетел</b>\n\n"
                f"• Номер: <code>{req['number']}</code>\n"
                f"• Тип: <b>{'QR' if (req.get('kind') or req.get('type') or 'QR')=='QR' else 'КОД'}</b>\n"
                f"• Проработал: <b>{dur}</b>\n\n"
                "<i>Спасибо! Можешь сдавать следующий номер.</i>"
            )
        except Exception:
            pass
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return

    await cb.answer("Ок.")


# ============================================================
# MAIN
# ============================================================

async def resume_holds_on_start():
    """
    После рестарта: восстанавливаем холды.
    - Если холд уже должен был пройти — начисляем сразу.
    - Иначе запускаем hold_timer_job на оставшееся время (с обновлениями).
    """
    rows = db_all(
        "SELECT id, work_started_at FROM requests "
        "WHERE status='holding' AND (hold_passed_at IS NULL OR hold_passed_at=0) AND work_started_at IS NOT NULL"
    )
    for rid, wstart in rows:
        rid = int(rid)
        wstart = int(wstart or 0)
        if not wstart:
            continue
        elapsed = max(0, now_ts() - wstart)
        if elapsed >= HOLD_SECONDS:
            try:
                await ensure_hold_payout(rid)
            except Exception:
                pass
        else:
            asyncio.create_task(hold_timer_job(rid))


async def main():
    for aid in ADMIN_IDS:
        add_admin(aid, aid)
    await resume_holds_on_start()
    await dp.start_polling(bot)


def get_user_requests(uid: int, limit: int = 30) -> List[Tuple[str, str, str, str]]:
    """Возвращает (created_at, kind, number, status)"""
    return db_all(
        """SELECT created_at, kind, number, status
           FROM requests
           WHERE req_user_id=?
           ORDER BY created_at DESC
           LIMIT ?""",
        (uid, int(limit)),
    )


def build_user_history_text(uid: int, limit: int = 30) -> str:
    rows = get_user_requests(uid, limit=limit)
    if not rows:
        return "📜 <b>Мои номера</b>\n\nПока нет истории. Нажми <b>📤 Сдать номер</b> 😉"

    out = ["📜 <b>Мои номера</b>\n"]
    last_day = None
    for created_at, kind, number, status in rows:
        # created_at может быть ISO-строкой, datetime или unix timestamp (int)
        if isinstance(created_at, (int, float)):
            day = datetime.fromtimestamp(created_at).strftime("%Y-%m-%d")
        elif hasattr(created_at, "strftime"):
            day = created_at.strftime("%Y-%m-%d")
        else:
            day = str(created_at or "")[:10]
        if day != last_day:
            out.append(f"\n<b>{day}</b>")
            last_day = day
        out.append(f"• <code>{number}</code>  <b>{kind}</b> — {status_label(status)}")
    out.append("\n\n<i>Показаны последние записи.</i>")
    return "\n".join(out)




# отмена номера
async def cancel_number(cb: CallbackQuery):
    rid=int(cb.data.split(":")[1])
    request_update(rid,status="cancelled")
    await cb.message.edit_text("❌ Номер отменён")
    await cb.answer()

dp.callback_query.register(cancel_number, F.data.startswith("cancel:"))


async def group_stats(message: Message):
    taken = db_one("SELECT COUNT(*) FROM requests WHERE assigned_chat_id=?", (message.chat.id,))[0]
    success = db_one("SELECT COUNT(*) FROM requests WHERE assigned_chat_id=? AND status='holding'", (message.chat.id,))[0]
    fail = db_one("SELECT COUNT(*) FROM requests WHERE assigned_chat_id=? AND status='done'", (message.chat.id,))[0]

    await message.reply(
        f"📊 <b>Статистика группы</b>\n\n"
        f"Взято: {taken}\n"
        f"Встало: {success}\n"
        f"Слёт: {fail}"
    )

dp.message.register(group_stats, Command("gstat"))


def archive_old_requests():
    db_run("""UPDATE requests
    SET archived_date=date('now')
    WHERE archived_date IS NULL
    AND created_at < datetime('now','-7 day')""")




# ============================================================
# ДОПОЛНИТЕЛЬНЫЕ УЛУЧШЕНИЯ v26
# ============================================================

LOG_FILE = "bot_logs.txt"

def log_event(text:str):
    try:
        with open(LOG_FILE,"a",encoding="utf-8") as f:
            f.write(f"[{datetime.now()}] {text}\n")
    except:
        pass


async def queue_command(message: Message):
    q_qr = db_one("SELECT COUNT(*) FROM requests WHERE kind='QR' AND status='pending'")[0]
    q_code = db_one("SELECT COUNT(*) FROM requests WHERE kind='CODE' AND status='pending'")[0]

    await message.reply(
        f"📊 <b>Очередь</b>\n\n"
        f"QR: <b>{q_qr}</b>\n"
        f"CODE: <b>{q_code}</b>"
    )

dp.message.register(queue_command, Command("queue"))


def user_active_requests(uid:int)->int:
    r = db_one("""SELECT COUNT(*) FROM requests
    WHERE req_user_id=? AND status IN
    ('pending','need_user_confirm','assigned_confirmed','holding')""",(uid,))
    return int(r[0])


def user_queue_position(rid:int)->int:
    r=db_one("""SELECT COUNT(*) FROM requests
    WHERE status='pending' AND id<=?""",(rid,))
    return int(r[0])



def status_label(status: str) -> str:
    """Короткая метка статуса для истории."""
    s = (status or "").lower()
    mapping = {
        "pending": "⏳ В очереди",
        "need_user_confirm": "⏳ Ждёт подтверждения",
        "assigned_confirmed": "✅ В работе",
        "waiting_qr": "🟦 Ждём QR",
        "qr_sent": "🟦 QR отправлен",
        "scanned": "✅ Встал",
        "skipped": "❌ Не встал",
        "code_wait": "🟩 Ждём код",
        "code_received": "🟩 Код получен",
        "holding": "🕒 Холд",
        "done": "💥 Слёт/Закрыто",
        "dead": "💀 Мёртвый",
        "expired": "⌛️ Истекло",
        "failed": "❌ Неудача",
        "cancelled": "🚫 Отменено",
    }
    return mapping.get(s, f"❔ {status}")


if __name__ == "__main__":
    asyncio.run(main())
