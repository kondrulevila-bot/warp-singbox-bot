"""
WARP sing-box Telegram Bot — генерация и проверка конфигов Cloudflare WARP / AmneziaWG
с локальной проверкой через sing-box (Termux / Linux).

Версия: 7.5 (исправления 7.3/7.4 + дописаны все хендлеры и main).
Настройка: переменные окружения BOT_TOKEN и ADMIN_IDS
либо правка констант в разделе НАСТРОЙКИ.
"""
import asyncio
import base64
import glob
import io
import ipaddress
import json
import logging
import os
import random
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
from collections import defaultdict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.base import BaseStorage
from aiogram.types import (
    BufferedInputFile, CallbackQuery, InlineKeyboardButton,
    InlineKeyboardMarkup, Message,
)

try:
    import qrcode
    import PIL  # noqa: F401
    HAS_QR = True
except ImportError:
    HAS_QR = False

# ==========================================
# НАСТРОЙКИ
# ==========================================
TOKEN = os.getenv("BOT_TOKEN", "").strip() or "9234842740:AAF3d8jQaQ9zstyMxb30Ua_r6HkXALtjeXo"

_admin_env = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(x) for x in _admin_env.replace(" ", "").split(",") if x.strip().isdigit()]
if not ADMIN_IDS:
    ADMIN_IDS = [5489695872]  # например: [123456789]

HOME = os.path.expanduser("~")
IS_TERMUX = "com.termux" in HOME

_candidates = [
    os.path.join(HOME, "storage", "downloads"),
    os.path.join(HOME, "downloads"),
    os.path.join(HOME, "warp_downloads"),
]
DL_DIR = next((p for p in _candidates if os.path.isdir(p)), _candidates[-1])
with suppress(OSError):
    os.makedirs(DL_DIR, exist_ok=True)

SCRIPT_PATH = os.getenv("WARP_SCRIPT", os.path.join(HOME, "warp_gen.sh"))
DB_FILE = os.getenv("WARP_DB", os.path.join(HOME, "warp_bot.db"))
if DB_FILE.lower().endswith(".json"):
    LEGACY_JSON = DB_FILE
    DB_FILE = os.path.join(HOME, "warp_bot.db")
else:
    LEGACY_JSON = os.path.join(HOME, "warp_configs.json")

MAX_UPLOAD_SIZE = 5 * 1024 * 1024
MAX_CONFIGS = 500
GENERATION_TIMEOUT = 60
RATE_LIMIT_SECONDS = 1.5
AUTO_DELETE_SECONDS = 60
ITEMS_PER_PAGE = 5
MAX_SENT_PER_CHAT = 50

ENDPOINTS = [
    "162.159.192.1:2408", "162.159.193.1:1701", "162.159.195.1:500",
    "188.114.96.1:2408", "188.114.97.1:1701", "188.114.98.1:4500",
    "188.114.99.1:854", "162.159.192.5:859", "162.159.193.10:864",
    "188.114.96.15:890",
]

CF_SUBNETS = [
    "162.159.192", "162.159.193", "162.159.195",
    "188.114.96", "188.114.97", "188.114.98", "188.114.99",
]

CF_PORTS = [
    2408, 1701, 500, 4500, 854, 859, 864, 878, 880, 890, 903, 908,
    928, 934, 942, 946, 987, 1002, 1018, 1074, 1180, 1387, 1843, 2371,
    2506, 3138, 3476, 3854, 4177, 4233, 5279, 5956, 7103, 7156, 7559,
    8319, 8742, 8854,
]

AWG_PRESETS = {
    "soft": {"label": "Мягкий (Jc=4)", "Jc": "4", "Jmin": "40", "Jmax": "70"},
    "medium": {"label": "Средний (Jc=6)", "Jc": "6", "Jmin": "50", "Jmax": "1000"},
    "hard": {"label": "Сильный (Jc=10)", "Jc": "10", "Jmin": "100", "Jmax": "1000"},
}

GEN_PROFILES = {
    "default": {"label": "⚙️ Стандартный", "mtu": None, "awg": None},
    "mobile": {"label": "📱 Мобильный (MTU 1280 + Jc=4)", "mtu": "1280", "awg": "soft"},
    "wifi": {"label": "🏠 Wi-Fi / Роутер (MTU 1420 + Jc=4)", "mtu": "1420", "awg": "soft"},
    "dpi": {"label": "🛡 Макс. обход DPI (MTU 1280 + Jc=10)", "mtu": "1280", "awg": "hard"},
}

ALLOWED_MTU = {"1280", "1420"}
AUTO_PING_CHOICES = [1, 3, 6, 12, 24]
MAX_CONFIG_CONTENT = 100_000
ZIP_SEND_LIMIT = 45 * 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("warp_bot")

if not TOKEN or TOKEN.startswith("СЮДА"):
    log.error("TOKEN не задан! export BOT_TOKEN='123:ABC' или впиши в TOKEN.")
    sys.exit(1)

if not ADMIN_IDS:
    log.error("ADMIN_IDS не задан! export ADMIN_IDS='123456789'.")
    sys.exit(1)


# ==========================================
# БАЗА ДАННЫХ (определено ДО storage)
# ==========================================
_conn_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    conn = getattr(_conn_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=20)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.row_factory = sqlite3.Row
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS configs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                content TEXT NOT NULL,
                endpoint TEXT NOT NULL,
                owner TEXT DEFAULT '',
                owner_id INTEGER DEFAULT 0,
                created TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_configs_name ON configs(name);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS events (d TEXT PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS fsm (scope TEXT PRIMARY KEY, state TEXT DEFAULT '', data TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS traffic (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                config_id INTEGER NOT NULL,
                ts TEXT NOT NULL,
                up_bytes INTEGER NOT NULL DEFAULT 0,
                down_bytes INTEGER NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS idx_traffic_config ON traffic(config_id);
        """)
        conn.commit()
        _conn_local.conn = conn
    return conn


def close_db():
    conn = getattr(_conn_local, "conn", None)
    if conn is not None:
        with suppress(Exception):
            conn.close()
        _conn_local.conn = None


class SQLiteFSMStorage(BaseStorage):
    """Персистентный FSM: диалоги переживают перезапуск."""

    @staticmethod
    def _scope(key) -> str:
        dest = getattr(key, "destination", "") or ""
        return f"{key.chat_id}:{key.user_id}:{dest}"

    async def set(self, key, value):
        scope, state = self._scope(key), value if value else ""

        def _op():
            conn = _get_conn()
            with conn:
                conn.execute(
                    "INSERT INTO fsm (scope, state, data) VALUES (?, ?, '') "
                    "ON CONFLICT(scope) DO UPDATE SET state=excluded.state",
                    (scope, state),
                )
        await asyncio.to_thread(_op)

    async def get(self, key):
        scope = self._scope(key)

        def _op():
            row = _get_conn().execute(
                "SELECT state, data FROM fsm WHERE scope=?", (scope,)
            ).fetchone()
            if not row or not row["state"]:
                return None
            try:
                data = json.loads(row["data"]) if row["data"] else {}
            except (json.JSONDecodeError, TypeError):
                data = {}
            return {"state": row["state"], "data": data}
        return await asyncio.to_thread(_op)

    async def update(self, key, data):
        scope = self._scope(key)

        def _op():
            conn = _get_conn()
            row = conn.execute("SELECT data FROM fsm WHERE scope=?", (scope,)).fetchone()
            try:
                current = json.loads(row["data"]) if row and row["data"] else {}
            except (json.JSONDecodeError, TypeError):
                current = {}
            current.update(data)
            with conn:
                conn.execute(
                    "INSERT INTO fsm (scope, state, data) VALUES (?, '', ?) "
                    "ON CONFLICT(scope) DO UPDATE SET data=excluded.data",
                    (scope, json.dumps(current, ensure_ascii=False)),
                )
        await asyncio.to_thread(_op)

    async def clear(self, key):
        scope = self._scope(key)

        def _op():
            conn = _get_conn()
            with conn:
                conn.execute("DELETE FROM fsm WHERE scope=?", (scope,))
        await asyncio.to_thread(_op)


bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
from aiogram.fsm.storage.memory import MemoryStorage
dp = Dispatcher(storage=MemoryStorage())

SENT_MEDIA: dict[int, list[int]] = defaultdict(list)
_db_lock = asyncio.Lock()
_gen_lock = asyncio.Lock()
_last_action: dict[int, float] = {}
_cleanup_tasks: set[asyncio.Task] = set()


class AdminMiddleware(BaseMiddleware):
    """Только админы: доступ, антифлуд, ответ на ошибки."""

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if not user or user.id not in ADMIN_IDS:
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("⛔ Доступ запрещен", show_alert=True)
            return

        if isinstance(event, CallbackQuery) and event.message is None:
            with suppress(Exception):
                await event.answer("⚠️ Действие недоступно в этом чате", show_alert=True)
            return

        now = asyncio.get_running_loop().time()
        if now - _last_action.get(user.id, 0) < RATE_LIMIT_SECONDS:
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("⏳ Подожди немного...")
            return
        _last_action[user.id] = now
        if len(_last_action) > 100:
            oldest = sorted(_last_action, key=lambda k: _last_action[k])[:-50]
            for k in oldest:
                _last_action.pop(k, None)

        try:
            return await handler(event, data)
        except TelegramForbiddenError:
            log.warning("Bot blocked by user %s", user.id)
        except Exception:
            log.exception("Handler error (user=%s, event=%s)", user.id, type(event).__name__)
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("❌ Ошибка обработки")


dp.message.middleware(AdminMiddleware())
dp.callback_query.middleware(AdminMiddleware())


class BotStates(StatesGroup):
    waiting_custom_endpoint = State()
    waiting_custom_tag = State()
    waiting_rename = State()
    waiting_change_ep_custom = State()
    waiting_mass_ep_custom = State()
    waiting_custom_awg = State()
    waiting_restore_confirm = State()


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?\.)+[a-zA-Z]{2,}$"
)


def is_safe_host(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(_HOSTNAME_RE.match(host))


def validate_endpoint(ep: str) -> bool:
    if not ep or ":" not in ep:
        return False
    ip_part, _, port_part = ep.rpartition(":")
    if ip_part.startswith("[") and ip_part.endswith("]"):
        ip_part = ip_part[1:-1]
    try:
        port = int(port_part)
    except (ValueError, TypeError):
        return False
    if not (1 <= port <= 65535):
        return False
    return is_safe_host(ip_part)


def sanitize_filename(name: str, max_len: int = 25) -> str:
    if not name:
        return ""
    cleaned = re.sub(r'[\\/*?:"<>|\n\r\x00]', "", str(name).strip())
    cleaned = cleaned.lstrip(".")
    return cleaned[:max_len]


def sanitize_html(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def is_valid_index(idx: int, length: int) -> bool:
    return 0 <= idx < length


async def safe_ui_update(
    message: Optional[Message],
    text: str,
    reply_markup=None,
    parse_mode: Optional[str] = "HTML",
) -> Optional[Message]:
    if message is None:
        return None
    if message.from_user and message.from_user.id == bot.id:
        try:
            await message.edit_text(text, parse_mode=parse_mode, reply_markup=reply_markup)
            return message
        except TelegramBadRequest as e:
            s = str(e).lower()
            if "message is not modified" in s:
                return message
            if (
                "can't parse entities" in s or "entity" in s
                or "no text in the message" in s
                or "message can't be edited" in s
            ):
                try:
                    await message.edit_text(text, parse_mode=None, reply_markup=reply_markup)
                    return message
                except TelegramBadRequest:
                    pass
    try:
        return await message.answer(text, parse_mode=parse_mode, reply_markup=reply_markup)
    except TelegramBadRequest:
        return await message.answer(text, reply_markup=reply_markup)


@dp.callback_query(F.data.startswith("del_"))
async def delete_config(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    if MONITOR.get("cfg_idx") == idx and (MONITOR.get("proc") or MONITOR.get("task")):
        await stop_monitor(final_snapshot=False)

    def _del(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"].pop(idx)
        return True




def schedule_message_cleanup(sent_msg: Optional[Message], delay: int = AUTO_DELETE_SECONDS):
    if not sent_msg or delay <= 0:
        return


    chat_id, mid = sent_msg.chat.id, sent_msg.message_id
    lst = SENT_MEDIA[chat_id]
    lst.append(mid)
    if len(lst) > MAX_SENT_PER_CHAT:
        del lst[: len(lst) - MAX_SENT_PER_CHAT]
    task = asyncio.create_task(_delayed_delete(chat_id, mid, delay))
    _cleanup_tasks.add(task)
    task.add_done_callback(_cleanup_tasks.discard)


def _sanitize_db_structure(data: dict) -> dict:
    clean_configs = []
    for item in data.get("configs", []):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or len(content) > MAX_CONFIG_CONTENT:
            continue
        if "[Interface]" not in content or "[Peer]" not in content:
            continue
        name = sanitize_filename(item.get("name", "Конфиг"), 30) or "Конфиг"
        ep = item.get("endpoint", "")
        if not validate_endpoint(ep):
            m = re.search(r"^Endpoint\s*=\s*([^\s]+)", content, flags=re.MULTILINE)
            ep = m.group(1) if m and validate_endpoint(m.group(1)) else ENDPOINTS[0]
        clean_configs.append({
            "name": name,
            "content": content,
            "endpoint": ep,
            "owner": str(item.get("owner", ""))[:32],
            "owner_id": int(item["owner_id"]) if str(item.get("owner_id", "")).isdigit() else 0,
            "created": str(item.get("created", "")),
        })
    stats = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    total_created = stats.get("total_created", len(clean_configs))
    if not isinstance(total_created, int) or total_created < 0:
        total_created = len(clean_configs)
    events = data.get("events") if isinstance(data.get("events"), dict) else {}
    clean_events = {str(d)[:10]: int(n) for d, n in events.items() if str(n).isdigit()}
    return {
        "configs": clean_configs,
        "stats": {"total_created": total_created},
        "events": clean_events,
    }


def _load_db_sync() -> dict:
    conn = _get_conn()
    configs = [
        {
            "name": r["name"],
            "content": r["content"],
            "endpoint": r["endpoint"],
            "owner": r["owner"],
            "owner_id": r["owner_id"],
            "created": r["created"],
        }
        for r in conn.execute("SELECT * FROM configs ORDER BY id")
    ]
    total_created = 0
    row = conn.execute("SELECT v FROM kv WHERE k='total_created'").fetchone()
    if row:
        with suppress(ValueError, TypeError):
            total_created = int(row["v"])
    events = {r["d"]: r["n"] for r in conn.execute("SELECT d, n FROM events")}
    return {"configs": configs, "stats": {"total_created": total_created}, "events": events}


def _save_db_sync(data: dict):
    if os.path.exists(DB_FILE):
        with suppress(OSError):
            shutil.copy2(DB_FILE, DB_FILE + ".bak")
    conn = _get_conn()
    with conn:
        conn.execute("DELETE FROM configs")
        for c in data.get("configs", []):
            conn.execute(
                "INSERT INTO configs (name, content, endpoint, owner, owner_id, created) VALUES (?,?,?,?,?,?)",
                (
                    str(c.get("name", "Конфиг"))[:30],
                    str(c.get("content", "")),
                    str(c.get("endpoint", "")),
                    str(c.get("owner", ""))[:32],
                    int(c.get("owner_id") or 0),
                    str(c.get("created", "")),
                ),
            )
        conn.execute("DELETE FROM kv")
        conn.execute(
            "INSERT OR REPLACE INTO kv (k, v) VALUES ('total_created', ?)",
            (str(int(data.get("stats", {}).get("total_created", 0))),),
        )
        conn.execute("DELETE FROM events")
        for d, n in (data.get("events") or {}).items():
            conn.execute("INSERT OR REPLACE INTO events (d, n) VALUES (?, ?)", (str(d)[:10], int(n)))


async def load_db() -> dict:
    async with _db_lock:
        return await asyncio.to_thread(_load_db_sync)


async def save_db(data: dict):
    async with _db_lock:
        await asyncio.to_thread(_save_db_sync, data)


async def update_db(mutate: Callable[[dict], object]):
    async with _db_lock:
        db = await asyncio.to_thread(_load_db_sync)
        result = mutate(db)
        if asyncio.iscoroutine(result):
            result = await result
        await asyncio.to_thread(_save_db_sync, db)
        return db if result is None else result


def _get_setting_sync(key: str, default=None):
    row = _get_conn().execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def _set_setting_sync(key: str, value):
    conn = _get_conn()
    with conn:
        conn.execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (key, str(value)))


async def get_setting(key: str, default=None):
    return await asyncio.to_thread(_get_setting_sync, key, default)


async def set_setting(key: str, value):
    await asyncio.to_thread(_set_setting_sync, key, value)


def migrate_from_json() -> int:
    if not os.path.exists(LEGACY_JSON):
        return -1
    conn = _get_conn()
    already = conn.execute("SELECT v FROM kv WHERE k='migrated_json'").fetchone()
    if already or conn.execute("SELECT COUNT(*) FROM configs").fetchone()[0] > 0:
        return -1
    try:
        with open(LEGACY_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("configs"), list):
            return -1
        clean = _sanitize_db_structure(data)
        _save_db_sync(clean)
        with conn:
            conn.execute("INSERT OR REPLACE INTO kv (k, v) VALUES ('migrated_json', '1')")
        return len(clean["configs"])
    except (json.JSONDecodeError, OSError) as e:
        log.warning("Миграция из JSON не удалась: %s", e)
        return -1


def _make_qr_bytes_sync(text: str) -> bytes:
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=8, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def make_qr_bytes(text: str) -> bytes:
    return await asyncio.to_thread(_make_qr_bytes_sync, text)


def set_conf_param(content: str, section: str, key: str, value: str) -> str:
    pattern = rf"^({re.escape(key)}\s*=\s*).*$"
    if re.search(pattern, content, flags=re.MULTILINE):
        return re.sub(pattern, lambda m: f"{m.group(1)}{value}", content, count=1, flags=re.MULTILINE)
    sec = rf"(\[{re.escape(section)}\]\s*)"
    if re.search(sec, content):
        return re.sub(sec, lambda m: f"{m.group(1)}{key} = {value}\n", content, count=1)
    return content


def update_endpoint_in_conf(c: str, ep: str) -> str:
    return set_conf_param(c, "Peer", "Endpoint", ep)


def update_mtu_in_conf(c: str, mtu: str) -> str:
    return set_conf_param(c, "Interface", "MTU", mtu)


def update_awg_in_conf(c: str, jc: str, jmin: str, jmax: str) -> str:
    for k, v in (("Jc", jc), ("Jmin", jmin), ("Jmax", jmax)):
        c = set_conf_param(c, "Interface", k, v)
    return c


AWG_PARAM_RANGES = {
    "Jc": (1, 128), "Jmin": (1, 1500), "Jmax": (1, 1500),
    "S1": (0, 150), "S2": (0, 150),
    "H1": (5, 2147483647), "H2": (5, 2147483647),
    "H3": (5, 2147483647), "H4": (5, 2147483647),
}
AWG_KEY_ORDER = ["Jc", "Jmin", "Jmax", "S1", "S2", "H1", "H2", "H3", "H4"]


def parse_awg_params(text: str) -> tuple[dict, list]:
    params: dict = {}
    errors: list = []
    seen: set = set()
    for m in re.finditer(r"([A-Za-z]\w*)\s*=\s*(\d+)", text or ""):
        raw_key, val = m.group(1), m.group(2)
        canon = next((k for k in AWG_PARAM_RANGES if k.lower() == raw_key.lower()), None)
        if not canon:
            errors.append(f"Неизвестный параметр: {raw_key}")
            continue
        if canon in seen:
            errors.append(f"Повтор параметра: {canon}")
            continue
        seen.add(canon)
        lo, hi = AWG_PARAM_RANGES[canon]
        v = int(val)
        if not (lo <= v <= hi):
            errors.append(f"{canon}={v} вне диапазона {lo}–{hi}")
            continue
        params[canon] = str(v)
    if not params and not errors:
        errors.append("Не найдено ни одного параметра")
    if "Jmin" in params and "Jmax" in params and int(params["Jmin"]) > int(params["Jmax"]):
        errors.append("Jmin больше Jmax")
        params.pop("Jmin", None)
        params.pop("Jmax", None)
    return params, errors


def update_awg_custom_in_conf(c: str, params: dict) -> str:
    for k in params:
        c = re.sub(rf"^{re.escape(k)}\s*=.*\n?", "", c, flags=re.MULTILINE)
    for k in reversed(AWG_KEY_ORDER):
        if k in params:
            c = set_conf_param(c, "Interface", k, params[k])
    return c


def apply_profile_to_conf(c: str, key: str) -> str:
    p = GEN_PROFILES.get(key, GEN_PROFILES["default"])
    if p["mtu"]:
        c = update_mtu_in_conf(c, p["mtu"])
    if p["awg"]:
        a = AWG_PRESETS[p["awg"]]
        c = update_awg_in_conf(c, a["Jc"], a["Jmin"], a["Jmax"])
    return c


def build_zip_bytes(configs: list[dict]) -> bytes:
    buf = io.BytesIO()
    used_names: set[str] = set()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for cfg in configs:
            base = sanitize_filename(cfg.get("name", "config"), 30) or "config"
            fname = f"{base}.conf"
            counter = 2
            while fname in used_names:
                fname = f"{base}_{counter}.conf"
                counter += 1
            used_names.add(fname)
            z.writestr(fname, cfg["content"])
    return buf.getvalue()


async def ping_endpoint(host_port: str) -> tuple[bool, float, str]:
    ip = host_port.rsplit(":", 1)[0].strip("[]")
    if not is_safe_host(ip):
        return False, 9999.0, "⚠️ Неверный адрес"
    try:
        if os.name == "nt":
            cmd = ["ping", "-n", "2", "-w", "2000", ip]
        else:
            cmd = ["ping", "-c", "2", "-W", "2", ip]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=6)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.communicate()
            return False, 9999.0, "⏳ Таймаут"
        out = (stdout + stderr).decode("utf-8", errors="ignore")
        if proc.returncode == 0:
            m = re.search(r"(?:time|время)[=<]\s*([\d.]+)", out, re.IGNORECASE)
            if m:
                ms = float(m.group(1))
                return True, ms, f"✅ {ms:.0f} мс"
            return True, 999.0, "✅ ОК"
        return False, 9999.0, "❌ Не отвечает"
    except FileNotFoundError:
        return False, 9999.0, "⚠️ Нет ping (pkg install iputils)"
    except Exception:
        return False, 9999.0, "⚠️ Ошибка"


def generate_random_cf_endpoints(count: int = 12) -> list[str]:
    candidates = set()
    tries = 0
    while len(candidates) < count and tries < count * 10:
        candidates.add(f"{random.choice(CF_SUBNETS)}.{random.randint(1, 254)}:{random.choice(CF_PORTS)}")
        tries += 1
    return list(candidates)


async def scan_best_endpoints(pool: list[str], top_n: int = 5) -> list[tuple[str, float, str]]:
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in pool))
    alive = [(ep, ms, lbl) for ep, (ok, ms, lbl) in zip(pool, results) if ok]
    alive.sort(key=lambda x: x[1])
    return alive[:top_n]


async def find_best_endpoint() -> tuple[str, str]:
    pool = list(set(ENDPOINTS + generate_random_cf_endpoints(10)))
    top = await scan_best_endpoints(pool, top_n=1)
    if top:
        return top[0][0], top[0][2]
    return ENDPOINTS[0], "⚠️ Без ответа (резерв)"


# ==========================================
# sing-box
# ==========================================
SB_LOG = logging.getLogger("warp_bot.singbox")


def conf_to_singbox_json(conf_text: str, use_endpoints: bool = True, clash_port: Optional[int] = None) -> dict:
    iface: dict[str, str] = {}
    peer: dict[str, str] = {}
    current = None
    for line in conf_text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith(";"):
            continue
        if line == "[Interface]":
            current = iface
            continue
        if line == "[Peer]":
            current = peer
            continue
        if current is not None and "=" in line:
            key, _, val = line.partition("=")
            current[key.strip()] = val.strip()

    private_key = iface.get("PrivateKey", "")
    public_key = peer.get("PublicKey", "")
    if not private_key:
        raise ValueError("В конфиге нет PrivateKey")
    if not public_key:
        raise ValueError("В конфиге нет PublicKey")
    addresses = [a.strip() for a in iface.get("Address", "172.16.0.2/32").split(",") if a.strip()]
    endpoint = peer.get("Endpoint", "")
    if ":" not in endpoint:
        raise ValueError(f"Неверный Endpoint: {endpoint}")
    server, _, port_str = endpoint.rpartition(":")
    if server.startswith("[") and server.endswith("]"):
        server = server[1:-1]
    try:
        server_port = int(port_str)
    except ValueError:
        raise ValueError(f"Неверный порт в Endpoint: {endpoint}")
    if not (1 <= server_port <= 65535):
        raise ValueError(f"Неверный порт в Endpoint: {endpoint}")

    wg = {
        "type": "wireguard", "tag": "proxy", "system": False,
        "address": addresses, "private_key": private_key,
        "peers": [{
            "address": server, "port": server_port,
            "public_key": public_key, "allowed_ips": ["0.0.0.0/0", "::/0"],
        }],
    }
    psk = peer.get("PresharedKey", "")
    if psk:
        wg["peers"][0]["pre_shared_key"] = psk
    mtu = iface.get("MTU")
    if mtu:
        try:
            wg["mtu"] = int(mtu)
        except (ValueError, TypeError):
            pass

    sb: dict = {"log": {"level": "warn"}}
    if use_endpoints:
        sb["endpoints"] = [wg]
        sb["outbounds"] = [{"type": "direct", "tag": "direct"}]
        sb["route"] = {"final": "proxy"}
    else:
        sb["outbounds"] = [wg, {"type": "direct", "tag": "direct"}]
    if clash_port:
        sb["experimental"] = {
            "clash_api": {"external_controller": f"127.0.0.1:{clash_port}", "default_mode": "rule"},
            "cache_file": {"enabled": False},
        }
    return sb


async def validate_with_singbox(conf_text: str) -> tuple[bool, str]:
    try:
        for use_ep in (True, False):
            sb_config = conf_to_singbox_json(conf_text, use_endpoints=use_ep)
            fd = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
            json.dump(sb_config, fd, ensure_ascii=False, indent=2)
            fd.close()
            tmp_path = fd.name
            try:
                proc = await asyncio.create_subprocess_exec(
                    "sing-box", "check", "-c", tmp_path,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                )
                try:
                    stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=15)
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.communicate()
                    return False, "⏳ Таймаут проверки sing-box (15 сек)"
                err = (stderr or stdout).decode("utf-8", errors="ignore")
                if proc.returncode == 0:
                    return True, "✅ Конфиг валиден (sing-box check)"
                if use_ep and "unknown field" in err.lower() and "endpoints" in err.lower():
                    continue
                return False, f"❌ sing-box: {err.strip()[:300]}"
            except FileNotFoundError:
                return False, "⚠️ sing-box не найден. Установи: pkg install sing-box"
            finally:
                with suppress(OSError):
                    os.unlink(tmp_path)
        return False, "❌ sing-box не принял конфиг"
    except ValueError as e:
        return False, f"❌ {e}"
    except Exception:
        SB_LOG.exception("validate_with_singbox failed")
        return False, "❌ Ошибка конвертации конфига"


# ==========================================
# Мониторинг трафика
# ==========================================
TRAFFIC_POLL_SEC = 2
TRAFFIC_SNAPSHOT_SEC = 30
TRAFFIC_MAX_ROWS = 2000

MONITOR: dict = {
    "task": None, "proc": None, "port": 0, "tmp": None,
    "cfg_idx": -1, "name": "", "started": 0.0, "chat_id": 0,
    "up": 0.0, "down": 0.0,
    "cur_up": 0.0, "cur_down": 0.0,
    "snap_up": 0.0, "snap_down": 0.0,
    "limit_s": 0, "limit_started": 0.0, "warned": False, "last_ok": 0.0,
    "view_idx": -1, "view_name": "",
    "_stopping": False,
}


def _fmt_bytes(n: float) -> str:
    n = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"


def _traffic_snapshot_sync(cfg_idx: int, up_delta: int, down_delta: int):
    if cfg_idx < 0:
        return
    try:
        now = datetime.now(timezone.utc).isoformat()
        conn = _get_conn()
        with conn:
            conn.execute(
                "INSERT INTO traffic (config_id, ts, up_bytes, down_bytes) VALUES (?, ?, ?, ?)",
                (cfg_idx, now, int(up_delta), int(down_delta)),
            )
            conn.execute(
                "DELETE FROM traffic WHERE id NOT IN "
                "(SELECT id FROM traffic ORDER BY id DESC LIMIT ?)",
                (TRAFFIC_MAX_ROWS,),
            )
    except Exception:
        log.warning("Не удалось записать снимок трафика", exc_info=True)


def _traffic_rows_sync(limit: int = 10) -> list[tuple[int, str, int, int]]:
    try:
        rows = _get_conn().execute(
            "SELECT config_id, ts, up_bytes, down_bytes FROM traffic ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [(r["config_id"], r["ts"], r["up_bytes"], r["down_bytes"]) for r in rows]
    except Exception:
        return []


def _traffic_totals_sync() -> tuple[int, int]:
    try:
        r = _get_conn().execute(
            "SELECT COALESCE(SUM(up_bytes),0) AS u, COALESCE(SUM(down_bytes),0) AS d FROM traffic"
        ).fetchone()
        return int(r["u"]), int(r["d"])
    except Exception:
        return 0, 0


async def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _traffic_api_request(port: int) -> Optional[dict]:
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port), timeout=3
        )
        writer.write(
            f"GET /traffic HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode()
        )
        await writer.drain()
        data = await asyncio.wait_for(reader.read(65536), timeout=3)
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
        body = data.decode("utf-8", errors="ignore").split("\r\n\r\n", 1)[-1]
        for line in reversed([ln for ln in body.splitlines() if ln.strip()]):
            try:
                obj = json.loads(line)
            except (json.JSONDecodeError, ValueError):
                continue
            if isinstance(obj, dict) and "up" in obj and "down" in obj:
                return obj
        return None
    except (asyncio.TimeoutError, OSError, ConnectionError):
        return None


async def stop_monitor(final_snapshot: bool = True) -> None:
    if MONITOR.get("_stopping"):
        return
    MONITOR["_stopping"] = True
    try:
        task = MONITOR.get("task")
        cur = asyncio.current_task()
        if task and task is not cur:
            task.cancel()
            with suppress(asyncio.CancelledError, Exception):
                await task
        proc = MONITOR.get("proc")
        if proc is not None and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            with suppress(Exception):
                await proc.communicate()
        tmp = MONITOR.get("tmp")
        if tmp:
            with suppress(OSError):
                os.unlink(tmp)
        du = int(MONITOR.get("up", 0) - MONITOR.get("snap_up", 0))
        dd = int(MONITOR.get("down", 0) - MONITOR.get("snap_down", 0))
        if final_snapshot and (du > 0 or dd > 0):
            await asyncio.to_thread(_traffic_snapshot_sync, MONITOR.get("cfg_idx", -1), du, dd)
        MONITOR.update({
            "task": None, "proc": None, "port": 0, "tmp": None,
            "cur_up": 0.0, "cur_down": 0.0, "started": 0.0,
        })
    finally:
        MONITOR["_stopping"] = False


async def monitor_loop():
    last_poll = time.time()
    last_snap = time.time()
    try:
        while True:
            await asyncio.sleep(TRAFFIC_POLL_SEC)
            proc = MONITOR.get("proc")
            if proc is None or proc.returncode is not None:
                break
            now = time.time()
            dt = max(0.1, now - last_poll)
            last_poll = now
            data = await _traffic_api_request(MONITOR["port"])
            if data:
                MONITOR["up"] += float(data.get("up", 0)) * dt
                MONITOR["down"] += float(data.get("down", 0)) * dt
                MONITOR["cur_up"] = float(data.get("up", 0))
                MONITOR["cur_down"] = float(data.get("down", 0))
                MONITOR["last_ok"] = now
            else:
                MONITOR["cur_up"] = MONITOR["cur_down"] = 0
            if now - last_snap >= TRAFFIC_SNAPSHOT_SEC:
                last_snap = now
                du = int(MONITOR["up"] - MONITOR["snap_up"])
                dd = int(MONITOR["down"] - MONITOR["snap_down"])
                MONITOR["snap_up"], MONITOR["snap_down"] = MONITOR["up"], MONITOR["down"]
                if du or dd:
                    await asyncio.to_thread(_traffic_snapshot_sync, MONITOR["cfg_idx"], du, dd)
            limit = MONITOR.get("limit_s") or 0
            limit_started = MONITOR.get("limit_started") or MONITOR.get("started") or now
            if limit and now - limit_started >= limit and not MONITOR.get("warned"):
                MONITOR["warned"] = True
                chat = MONITOR.get("chat_id")
                if chat:
                    with suppress(Exception):
                        await bot.send_message(
                            chat,
                            f"⏹ Автоостановка мониторинга «{sanitize_html(MONITOR['name'])}»\n"
                            f"⏱ {int(limit // 60)} мин | ⬆️ {_fmt_bytes(MONITOR['up'])} | ⬇️ {_fmt_bytes(MONITOR['down'])}",
                            parse_mode=None,
                        )
                break
        proc = MONITOR.get("proc")
        if proc is not None and proc.returncode is not None and not MONITOR.get("warned"):
            MONITOR["warned"] = True
            stderr_text = ""
            with suppress(Exception):
                _, err = await asyncio.wait_for(proc.communicate(), timeout=3)
                stderr_text = err.decode("utf-8", errors="ignore").strip()[:200]
            chat = MONITOR.get("chat_id")
            if chat:
                with suppress(Exception):
                    await bot.send_message(
                        chat, f"⚠️ sing-box остановился: {stderr_text or 'процесс завершён'}",
                        parse_mode=None,
                    )
    finally:
        await stop_monitor(final_snapshot=True)


async def start_monitor(idx: int, chat_id: int) -> tuple[bool, str]:
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        return False, "❌ Конфиг не найден"
    cfg = db["configs"][idx]
    await stop_monitor(final_snapshot=False)
    ok, msg = await validate_with_singbox(cfg["content"])
    if not ok:
        return False, msg
    port = await _find_free_port()
    try:
        sb_config = conf_to_singbox_json(cfg["content"], use_endpoints=True, clash_port=port)
    except ValueError as e:
        return False, f"❌ {e}"
    fd = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(sb_config, fd, ensure_ascii=False, indent=2)
    fd.close()
    tmp_path = fd.name
    try:
        proc = await asyncio.create_subprocess_exec(
            "sing-box", "run", "-c", tmp_path,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        with suppress(OSError):
            os.unlink(tmp_path)
        return False, "⚠️ sing-box не найден. Установи: pkg install sing-box"
    started = time.time()
    ready = False
    while time.time() - started < 10:
        if proc.returncode is not None:
            out = await proc.communicate()
            err_text = (out[1] or out[0]).decode("utf-8", errors="ignore").strip()[:300]
            with suppress(OSError):
                os.unlink(tmp_path)
            return False, f"❌ sing-box не запустился: {err_text}"
        if await _traffic_api_request(port) is not None:
            ready = True
            break
        await asyncio.sleep(0.5)
    if not ready:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.communicate()
        with suppress(OSError):
            os.unlink(tmp_path)
        return False, "⏳ sing-box не ответил за 10 сек"
    # обновляем поля без clear()
    MONITOR.update({
        "proc": proc, "port": port, "tmp": tmp_path, "cfg_idx": idx,
        "name": cfg["name"], "started": time.time(), "chat_id": chat_id,
        "up": 0.0, "down": 0.0, "cur_up": 0.0, "cur_down": 0.0,
        "snap_up": 0.0, "snap_down": 0.0,
        "limit_s": 0, "limit_started": 0.0, "warned": False, "task": None, "last_ok": time.time(),
        "view_idx": idx, "view_name": cfg["name"], "_stopping": False,
    })
    MONITOR["task"] = asyncio.create_task(monitor_loop())
    return True, "✅ Мониторинг запущен"


def _monitor_text() -> str:
    if MONITOR.get("proc") is None:
        return (
            f"📈 <b>Мониторинг трафика</b>\n\n"
            f"Конфиг: {sanitize_html(MONITOR.get('view_name') or '—')}\n"
            f"Статус: ⏹ Остановлен\n\n"
            f"Нажми «▶️ Запустить»: бот поднимет sing-box с Clash API и будет опрашивать /traffic "
            f"каждые {TRAFFIC_POLL_SEC} сек. Снимки пишутся в SQLite каждые {TRAFFIC_SNAPSHOT_SEC} сек.\n\n"
            f"⚠️ Без root TUN в Termux недоступен: счётчики покажут трафик, только если он реально "
            f"пойдёт через этот sing-box."
        )
    mins = int((time.time() - MONITOR["started"]) // 60)
    limit = MONITOR.get("limit_s") or 0
    limit_txt = f"{limit // 60} мин" if limit else "♾ без лимита"
    return (
        f"📈 <b>Мониторинг трафика</b>\n\n"
        f"Конфиг: {sanitize_html(MONITOR['name'])}\n"
        f"Статус: 🟢 Работает ({mins} мин, лимит {limit_txt})\n\n"
        f"Скорость сейчас:\n  ⬆️ {_fmt_bytes(MONITOR['cur_up'])}/с\n  ⬇️ {_fmt_bytes(MONITOR['cur_down'])}/с\n\n"
        f"Итог за сессию:\n  ⬆️ {_fmt_bytes(MONITOR['up'])}\n  ⬇️ {_fmt_bytes(MONITOR['down'])}\n\n"
        f"Снимки: каждые {TRAFFIC_SNAPSHOT_SEC} сек -> SQLite"
    )


def _monitor_buttons() -> list[list[InlineKeyboardButton]]:
    running = MONITOR.get("proc") is not None
    view_idx = MONITOR.get("view_idx", -1)
    if running:
        return [
            [
                InlineKeyboardButton(text="⏹ Остановить", callback_data="mon_stop"),
                InlineKeyboardButton(text="🔄 Обновить", callback_data="mon_card"),
            ],
            [
                InlineKeyboardButton(text="⏱ 5 мин", callback_data="mon_lim_300"),
                InlineKeyboardButton(text="⏱ 15 мин", callback_data="mon_lim_900"),
                InlineKeyboardButton(text="⏱ 60 мин", callback_data="mon_lim_3600"),
            ],
            [
                InlineKeyboardButton(text="📊 График", callback_data="mon_chart"),
                InlineKeyboardButton(text="⬅️ К карточке", callback_data=f"cfg_{MONITOR['cfg_idx']}"),
            ],
        ]
    return [
        [InlineKeyboardButton(text="▶️ Запустить", callback_data=f"mon_start_{view_idx}")],
        [
            InlineKeyboardButton(text="📊 График", callback_data="mon_chart"),
            InlineKeyboardButton(text="⬅️ К карточке", callback_data=f"cfg_{view_idx}"),
        ],
    ]


async def _render_monitor_card(message: Message):
    await safe_ui_update(
        message, _monitor_text(), parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_monitor_buttons()),
    )


@dp.callback_query(F.data.startswith("mon_open_"))
async def mon_open(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    MONITOR["view_idx"] = idx
    MONITOR["view_name"] = db["configs"][idx]["name"]
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data.startswith("mon_start_"))
async def mon_start(cb: CallbackQuery):
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    await cb.answer("🚀 Запускаю sing-box...")
    ok, msg = await start_monitor(idx, cb.message.chat.id)
    if not ok:
        sent = await cb.message.answer(f"⚠️ Мониторинг не запущен.\n{sanitize_html(msg)}", parse_mode="HTML")
        schedule_message_cleanup(sent)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_stop")
async def mon_stop(cb: CallbackQuery):
    await cb.answer("⏹ Останавливаю...")
    await stop_monitor(final_snapshot=True)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_card")
async def mon_card(cb: CallbackQuery):
    await cb.answer()
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data.startswith("mon_lim_"))
async def mon_lim(cb: CallbackQuery):
    try:
        limit = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if MONITOR.get("proc") is None:
        await cb.answer("Мониторинг не запущен", show_alert=True)
        return
    MONITOR["limit_s"] = limit
    MONITOR["limit_started"] = time.time()
    MONITOR["warned"] = False
    await cb.answer(f"⏱ Лимит {limit // 60} мин установлен")
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_chart")
async def mon_chart(cb: CallbackQuery):
    await cb.answer("📊 Строю график...")
    cfg_id = MONITOR.get("view_idx", MONITOR.get("cfg_idx", -1))
    all_rows = await asyncio.to_thread(_traffic_rows_sync, 200)
    rows = [r for r in all_rows if r[0] == cfg_id]
    if not rows:
        rows = all_rows
    if len(rows) < 2:
        sent = await cb.message.answer(
            "📊 Мало снимков для графика (нужно ≥2). Запусти мониторинг и подожди пару минут.",
            parse_mode=None,
        )
        schedule_message_cleanup(sent)
        return
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        sent = await cb.message.answer(
            "📊 Нет matplotlib. Установи: pip install matplotlib", parse_mode=None
        )
        schedule_message_cleanup(sent)
        return
    rows = list(reversed(rows))
    xs, ys_up, ys_down = [], [], []
    prev_ts = None
    for _, ts, up, down in rows:
        try:
            t = datetime.fromisoformat(ts)
        except ValueError:
            continue
        if prev_ts is not None:
            dts = (t - prev_ts).total_seconds()
            if dts > 0:
                xs.append(t)
                ys_up.append(max(0.0, up / dts))
                ys_down.append(max(0.0, down / dts))
        prev_ts = t
    if len(xs) < 2:
        sent = await cb.message.answer("📊 Мало точек — подожди ещё немного.", parse_mode=None)
        schedule_message_cleanup(sent)
        return
    fig, ax = plt.subplots(figsize=(8, 4), dpi=120)
    ax.plot(xs, ys_up, label="⬆️ Upload", color="#e5484d")
    ax.plot(xs, ys_down, label="⬇️ Download", color="#3b82f6")
    ax.set_title(f"Скорость: {MONITOR.get('view_name') or 'конфиг'}")
    ax.set_ylabel("Байт/с")
    ax.grid(True, alpha=0.3)
    ax.legend()
    fig.autofmt_xdate()
    buf = io.BytesIO()
    fig.savefig(buf, format="png", bbox_inches="tight")
    plt.close(fig)
    photo = BufferedInputFile(buf.getvalue(), filename="traffic_chart.png")
    sent = await cb.message.answer_photo(photo, caption=f"📊 Скорость: {sanitize_html(MONITOR.get('view_name', ''))}", parse_mode="HTML")
    schedule_message_cleanup(sent)


@dp.message(Command("traffic"))
async def cmd_traffic(message: Message):
    if MONITOR.get("proc") is not None:
        mins = int((time.time() - MONITOR["started"]) // 60)
        text = (
            f"📈 Мониторинг «{sanitize_html(MONITOR['name'])}» — 🟢 работает ({mins} мин)\n"
            f"Скорость сейчас: ⬆️ {_fmt_bytes(MONITOR['cur_up'])}/с, ⬇️ {_fmt_bytes(MONITOR['cur_down'])}/с\n"
            f"Итог за сессию: ⬆️ {_fmt_bytes(MONITOR['up'])}, ⬇️ {_fmt_bytes(MONITOR['down'])}"
        )
        await message.answer(text, parse_mode="HTML")
        return
    rows = await asyncio.to_thread(_traffic_rows_sync, 10)
    if not rows:
        await message.answer(
            "📭 Снимков пока нет. Открой конфиг и нажми «📈 Мониторинг».",
            parse_mode=None,
        )
        return
    db = await load_db()
    lines = []
    for cfg_id, ts, up, down in rows:
        name = (
            db["configs"][cfg_id]["name"]
            if is_valid_index(cfg_id, len(db["configs"])) else f"#{cfg_id}"
        )
        lines.append(
            f"{ts[:16].replace('T', ' ')} — {sanitize_html(name)}: ⬆️ {_fmt_bytes(up)}, ⬇️ {_fmt_bytes(down)}"
        )
    await message.answer("📈 <b>Последние снимки трафика (за интервал):</b>\n\n" + "\n".join(lines), parse_mode="HTML")


# --- sing-box check handlers ---

@dp.callback_query(F.data == "sbcheck_all")
async def cb_singbox_check_all(cb: CallbackQuery):
    await cb.answer("🧪 Проверяю все конфиги...")
    db = await load_db()
    cfgs = db["configs"][:50]
    if not cfgs:
        await cb.answer("База пуста!", show_alert=True)
        return
    sem = asyncio.Semaphore(3)
    results: list[Optional[tuple[bool, str]]] = [None] * len(cfgs)

    async def _one(i: int, c: dict):
        async with sem:
            try:
                results[i] = await validate_with_singbox(c["content"])
            except Exception as e:
                results[i] = (False, f"❌ {e}")

    await asyncio.gather(*(_one(i, c) for i, c in enumerate(cfgs)))
    ok_n = sum(1 for r in results if r and r[0])
    lines = [f"{'✅' if r and r[0] else '❌'} {sanitize_html(c['name'])}" for c, r in zip(cfgs, results)]
    text = f"🧪 sing-box check: {ok_n}/{len(cfgs)} валидны\n\n" + "\n".join(lines)
    fails = [r[1] for r in results if r and not r[0]]
    if fails:
        text += f"\n\nПервая ошибка:\n{sanitize_html(fails[0][:400])}"
    sent = await cb.message.answer(text[:4000], parse_mode="HTML")
    schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 2)


@dp.callback_query(F.data.startswith("sbcheck_"))
async def cb_singbox_check(cb: CallbackQuery):
    await cb.answer("🔍 Проверяю...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        sent = await cb.message.answer("❌ Конфиг не найден", parse_mode=None)
        schedule_message_cleanup(sent)
        return
    cfg = db["configs"][idx]
    ok, msg = await validate_with_singbox(cfg["content"])
    sent = await cb.message.answer(
        f"🔍 sing-box по «{sanitize_html(cfg['name'])}»:\n{sanitize_html(msg)}", parse_mode="HTML"
    )
    schedule_message_cleanup(sent)
    if ok:
        await show_config_card(cb.message, idx, ping_status=msg)


def get_main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Сгенерировать конфиг", callback_data="menu_gen")],
        [
            InlineKeyboardButton(text="📂 Все конфиги", callback_data="list_page_0_all"),
            InlineKeyboardButton(text="👤 Мои конфиги", callback_data="list_page_0_mine"),
        ],
        [
            InlineKeyboardButton(text="🔍 Сканер серверов", callback_data="menu_scanner"),
            InlineKeyboardButton(text="🌐 Пинг базовых IP", callback_data="menu_ping"),
        ],
        [
            InlineKeyboardButton(text="📊 Статистика и Бэкап", callback_data="menu_stats"),
            InlineKeyboardButton(text="🧹 Очистить чат", callback_data="clean_chat"),
        ],
        [InlineKeyboardButton(text="⏰ Автопинг по расписанию", callback_data="autoping_menu")],
    ])


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "👋 <b>Warp-Бот 7.6 (SQLite & sing-box Edition)</b>\n"
        "• Конфиги и статистика в SQLite\n"
        "• Автопинг по расписанию\n"
        "• Умный сканер подсетей Cloudflare\n"
        "• Пинг и диагностика каждого конфига\n"
        "• Профили генерации (Мобильный, Wi-Fi, DPI)\n\n"
        "ℹ️ Список команд: /help",
        reply_markup=get_main_menu(),
    )


@dp.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(
        "ℹ️ <b>Команды:</b>\n"
        "/start — главное меню\n"
        "/list — список конфигов\n"
        "/ping — пинг базовых серверов\n"
        "/find слово — поиск конфигов по имени\n"
        "/stats — статистика базы\n"
        "/autoping — автопинг по расписанию\n"
        "/traffic — мониторинг трафика (sing-box)\n"
        "/id — твой Telegram ID (для ADMIN_IDS)\n"
        "/cancel — отмена ввода\n\n"
        "<b>Файлы:</b> отправь .conf для импорта или .json для восстановления базы.\n"
        "Созданные файлы и QR автоматически удаляются из чата."
    )


@dp.message(Command("id"))
async def cmd_id(message: Message):
    if not message.from_user:
        return
    await message.answer(f"🪪 Твой ID: {message.from_user.id}", parse_mode=None)


@dp.message(Command("list"))
async def cmd_list(message: Message):
    await show_configs_list(message, 0, "all", message.from_user.id if message.from_user else 0)


@dp.message(Command("ping"))
async def cmd_ping(message: Message):
    await message.answer("⏳ Пингую базовые серверы...", parse_mode=None)
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in ENDPOINTS))
    text = "🌐 Пинг базовых серверов:\n\n"
    for ep, (_, _, st) in zip(ENDPOINTS, results):
        text += f"{ep} — {st}\n"
    await message.answer(text, parse_mode=None)


@dp.message(Command("find"))
async def cmd_find(message: Message):
    parts = (message.text or "").split(maxsplit=1)
    query = parts[1].strip().lower() if len(parts) > 1 else ""
    if not query:
        await message.answer("ℹ️ Укажи слово: /find Мама", parse_mode=None)
        return
    db = await load_db()
    found = [
        (i, c) for i, c in enumerate(db["configs"])
        if query in c.get("name", "").lower()
    ][:20]
    if not found:
        await message.answer(f"❌ Ничего не найдено по «{sanitize_html(query)}».", parse_mode="HTML")
        return
    text = f"🔎 Найдено: {len(found)}\n\n"
    buttons = []
    for i, c in found:
        text += f"• {sanitize_html(c['name'])} — {sanitize_html(c['endpoint'])}\n"
        buttons.append([InlineKeyboardButton(text=f"⚙ {c['name']}", callback_data=f"cfg_{i}")])
    await message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    db = await load_db()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    today_n = db["events"].get(today, 0)
    week_n = sum(n for d, n in db["events"].items() if d >= week_ago)
    up_tot, down_tot = await asyncio.to_thread(_traffic_totals_sync)
    await message.answer(
        f"📊 <b>Статистика:</b>\n"
        f"• Всего сгенерировано: {db['stats'].get('total_created', 0)}\n"
        f"• В базе сейчас: {len(db['configs'])}\n"
        f"• Создано сегодня: {today_n}\n"
        f"• За 7 дней: {week_n}\n"
        f"• Трафик по снимкам: ⬆️ {_fmt_bytes(up_tot)}, ⬇️ {_fmt_bytes(down_tot)}",
        reply_markup=get_main_menu(),
    )


@dp.message(Command("autoping"))
async def cmd_autoping(message: Message):
    await show_autoping_menu(message)


@dp.callback_query(F.data == "autoping_menu")
async def cb_autoping_menu(cb: CallbackQuery):
    await cb.answer()
    await show_autoping_menu(cb.message)


async def show_autoping_menu(message: Message):
    enabled = await get_setting("autoping_enabled", "0")
    interval = await get_setting("autoping_interval", "6")
    status = "✅ Включён" if enabled == "1" else "❌ Выключен"
    text = f"⏰ <b>Автопинг по расписанию</b>\n\nСтатус: {status}\nИнтервал: {interval} ч\n\n"
    text += "Бот будет пинговать endpoints всех твоих конфигов и базовые серверы Cloudflare и присылать отчёт сюда."
    row = [
        InlineKeyboardButton(
            text=("✅ " if (enabled == "1" and interval == str(h)) else "") + f"{h} ч",
            callback_data=f"autoping_on_{h}",
        )
        for h in AUTO_PING_CHOICES
    ]
    buttons = [row]
    if enabled == "1":
        buttons.append([InlineKeyboardButton(text="🔴 Выключить", callback_data="autoping_off")])
    buttons.append([
        InlineKeyboardButton(text="📡 Проверить сейчас", callback_data="autoping_now"),
        InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back"),
    ])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("autoping_on_"))
async def autoping_enable(cb: CallbackQuery):
    try:
        hours = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if hours not in AUTO_PING_CHOICES:
        await cb.answer("❌ Неверный интервал", show_alert=True)
        return
    await set_setting("autoping_enabled", "1")
    await set_setting("autoping_interval", str(hours))
    await set_setting("autoping_chat", cb.message.chat.id)
    await set_setting("autoping_next", str(time.time() + hours * 3600))
    await cb.answer(f"✅ Автопинг каждые {hours} ч", show_alert=True)
    await show_autoping_menu(cb.message)


@dp.callback_query(F.data == "autoping_off")
async def autoping_disable(cb: CallbackQuery):
    await set_setting("autoping_enabled", "0")
    await cb.answer("🔴 Автопинг выключен", show_alert=True)
    await show_autoping_menu(cb.message)


@dp.callback_query(F.data == "autoping_now")
async def autoping_run_now(cb: CallbackQuery):
    await cb.answer("📡 Проверяю...")
    await run_autoping_report(0, message=cb.message)


async def run_autoping_report(chat_id: int, message: Optional[Message] = None):
    db = await load_db()
    targets: list[str] = []
    seen: set[str] = set()
    for c in db["configs"]:
        ep = c.get("endpoint", "")
        if ep and ep not in seen:
            seen.add(ep)
            targets.append(ep)
    for ep in ENDPOINTS:
        if ep not in seen:
            seen.add(ep)
            targets.append(ep)
    if not targets:
        text = "📭 База пуста — пинговать нечего."
        if message:
            await safe_ui_update(message, text, parse_mode=None)
        elif chat_id:
            with suppress(Exception):
                await bot.send_message(chat_id, text, parse_mode=None)
        return
    if message:
        await safe_ui_update(message, f"📡 Проверяю {len(targets)} серверов...", parse_mode=None)
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in targets))
    text = "📡 <b>Автопинг</b>\n\n"
    dead = 0
    for ep, (ok, _, st) in zip(targets, results):
        if not ok:
            dead += 1
        text += f"{sanitize_html(ep)} — {sanitize_html(st)}\n"
    if dead:
        text += f"\n⚠️ Не отвечают: {dead}. Смени их через «🔄 Сменить Endpoint у ВСЕХ» или сканер."
    else:
        text += "\n✅ Все серверы отвечают."
    if message:
        await safe_ui_update(message, text, parse_mode="HTML")
    elif chat_id:
        with suppress(Exception):
            await bot.send_message(chat_id, text, parse_mode="HTML")


async def autoping_loop():
    await asyncio.sleep(15)
    while True:
        try:
            enabled = await get_setting("autoping_enabled", "0")
            if enabled == "1":
                interval = int(await get_setting("autoping_interval", "6") or 6)
                next_ts = float(await get_setting("autoping_next", "0") or 0)
                if time.time() >= next_ts:
                    chat_id = int(await get_setting("autoping_chat", "0") or 0)
                    if chat_id:
                        await run_autoping_report(chat_id)
                    await set_setting("autoping_next", str(time.time() + interval * 3600))
        except Exception:
            log.exception("autoping loop error")
        await asyncio.sleep(60)


@dp.callback_query(F.data == "cancel")
async def cmd_cancel(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    await cb.message.answer("❌ Отменено.", reply_markup=get_main_menu())


@dp.message(Command("cancel"))
async def cmd_cancel_msg(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("❌ Отменено.", reply_markup=get_main_menu())


@dp.callback_query(F.data == "clean_chat")
async def clean_sent_media(cb: CallbackQuery):
    chat_id = cb.message.chat.id
    ids = list(SENT_MEDIA.get(chat_id, []))
    deleted = 0
    for mid in ids:
        try:
            await bot.delete_message(chat_id=chat_id, message_id=mid)
            deleted += 1
        except Exception:
            pass
    SENT_MEDIA[chat_id] = []
    await cb.answer(f"🧹 Удалено: {deleted}", show_alert=True)


@dp.callback_query(F.data.startswith("menu_"))
async def handle_menu(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.clear()
    action = cb.data.split("_", 1)[1]

    if action == "gen":
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [
                InlineKeyboardButton(text="1 конфиг", callback_data="gencount_1"),
                InlineKeyboardButton(text="3 конфига", callback_data="gencount_3"),
                InlineKeyboardButton(text="5 конфигов", callback_data="gencount_5"),
            ],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_back")],
        ])
        await safe_ui_update(cb.message, "1️⃣ <b>Шаг 1 из 4:</b> Сколько конфигов?", reply_markup=builder)

    elif action == "scanner":
        await run_scanner_menu(cb.message)

    elif action == "stats":
        db = await load_db()
        qr_st = "✅" if HAS_QR else "❌"
        script_st = "✅" if os.path.exists(SCRIPT_PATH) else "❌"
        text = (
            f"📊 <b>Статистика и Бэкап:</b>\n\n"
            f"• Всего сгенерировано: {db['stats'].get('total_created', 0)}\n"
            f"• В базе сейчас: {len(db['configs'])}\n"
            f"• Админов: {len(ADMIN_IDS)}\n"
            f"• QR-модуль: {qr_st}\n"
            f"• Скрипт генерации: {script_st}\n"
            f"• Автоудаление: {AUTO_DELETE_SECONDS} сек\n"
            f"• DL_DIR: {sanitize_html(DL_DIR)}\n\n"
            f"💡 Отправь warp_configs.json для восстановления или *.conf для импорта."
        )
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💾 Скачать бэкап (JSON)", callback_data="backup_db")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_back")],
        ])
        await safe_ui_update(cb.message, text, parse_mode="HTML", reply_markup=builder)

    elif action == "ping":
        await safe_ui_update(cb.message, "⏳ Пингую...", parse_mode=None)
        results = await asyncio.gather(*(ping_endpoint(ep) for ep in ENDPOINTS))
        text = "🌐 Пинг базовых серверов:\n\n"
        for ep, (_, _, st) in zip(ENDPOINTS, results):
            text += f"{ep} — {st}\n"
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="menu_ping")],
            [InlineKeyboardButton(text="🔍 Случайный сканер", callback_data="menu_scanner")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_back")],
        ])
        await safe_ui_update(cb.message, text, parse_mode=None, reply_markup=builder)

    elif action == "back":
        await safe_ui_update(cb.message, "Главное меню:", parse_mode=None, reply_markup=get_main_menu())


async def run_scanner_menu(message: Message):
    await safe_ui_update(message, "🔍 Сканирую 15 случайных адресов Cloudflare...", parse_mode=None)
    top = await scan_best_endpoints(generate_random_cf_endpoints(15), top_n=6)
    if not top:
        buttons = [
            [InlineKeyboardButton(text="🔄 Повторить", callback_data="menu_scanner")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
        ]
        await safe_ui_update(
            message, "❌ Ни один IP не ответил.", parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
        )
        return
    text = "⚡ <b>Топ Endpoint-ов:</b>\nНажми, чтобы применить ко всем конфигам:\n\n"
    buttons = []
    for ep, _, lbl in top:
        text += f"{sanitize_html(ep)} — {sanitize_html(lbl)}\n"
        buttons.append([InlineKeyboardButton(text=f"⚡ {ep} ({lbl})", callback_data=f"scanapply_{ep}")])
    buttons.append([InlineKeyboardButton(text="🔄 Заново", callback_data="menu_scanner")])
    buttons.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("scanapply_"))
async def apply_scanned_ep(cb: CallbackQuery):
    new_ep = cb.data.split("_", 1)[1]
    if not validate_endpoint(new_ep):
        await cb.answer("❌ Неверный endpoint", show_alert=True)
        return
    await cb.answer(f"✅ Применяю {new_ep}...")

    def _apply(db: dict):
        if not db["configs"]:
            return False
        for cfg in db["configs"]:
            cfg["endpoint"] = new_ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)
        return True

    ok = await update_db(_apply)
    if not ok:
        await cb.answer("База пуста!", show_alert=True)
        return
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


@dp.callback_query(F.data == "backup_db")
async def send_db_backup(cb: CallbackQuery):
    await cb.answer()
    db = await load_db()
    raw = json.dumps(db, ensure_ascii=False, indent=4).encode("utf-8")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M")
    doc = BufferedInputFile(raw, filename=f"warp_configs_{stamp}.json")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"💾 Резервная копия ({len(db['configs'])} конфигов).",
    )
    schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 2)


@dp.message(F.document)
async def handle_uploaded_document(message: Message, state: FSMContext):
    if not message.from_user:
        return
    await state.clear()
    doc = message.document
    fname = doc.file_name or ""
    if doc.file_size and doc.file_size > MAX_UPLOAD_SIZE:
        await message.answer(f"❌ Файл слишком большой (>{MAX_UPLOAD_SIZE // 1024 // 1024} МБ).", parse_mode=None)
        return

    if fname.endswith(".json"):
        try:
            buf = io.BytesIO()
            await bot.download(doc.file_id, destination=buf)
            raw_data = json.loads(buf.getvalue().decode("utf-8"))
            if not isinstance(raw_data, dict) or not isinstance(raw_data.get("configs"), list):
                await message.answer("❌ Неверный формат файла.", parse_mode=None)
                return
            if len(raw_data.get("configs", [])) > MAX_CONFIGS:
                await message.answer(f"❌ Слишком много конфигов (>{MAX_CONFIGS}).", parse_mode=None)
                return
            clean_data = await asyncio.to_thread(_sanitize_db_structure, raw_data)
            await state.update_data(pending_restore=clean_data)
            await state.set_state(BotStates.waiting_restore_confirm)
            buttons = [
                [InlineKeyboardButton(text="✅ Да, восстановить", callback_data="restore_yes")],
                [InlineKeyboardButton(text="❌ Отмена", callback_data="restore_no")],
            ]
            await message.answer(
                f"⚠️ Восстановление базы заменит текущие конфиги.\n"
                f"В файле: {len(clean_data['configs'])} конфигов.\n\nПродолжить?",
                parse_mode=None,
                reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
            )
        except Exception as e:
            log.exception("Import json failed")
            await message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML")

    elif fname.endswith(".conf"):
        try:
            buf = io.BytesIO()
            await bot.download(doc.file_id, destination=buf)
            content = buf.getvalue().decode("utf-8", errors="ignore")
            if "[Interface]" not in content or "[Peer]" not in content:
                await message.answer("❌ Не похоже на WireGuard/AmneziaWG конфиг.", parse_mode=None)
                return
            m = re.search(r"^Endpoint\s*=\s*([^\s]+)", content, flags=re.MULTILINE)
            endpoint = m.group(1) if m and validate_endpoint(m.group(1)) else ENDPOINTS[0]
            if len(content) > MAX_CONFIG_CONTENT:
                await message.answer(
                    f"❌ Конфиг слишком большой (>{MAX_CONFIG_CONTENT // 1000} КБ).",
                    parse_mode=None,
                )
                return
            clean = sanitize_filename(fname[:-5]) or "Импорт"
            owner = (message.from_user.first_name or str(message.from_user.id))[:32]
            new_cfg = {
                "name": clean,
                "content": content,
                "endpoint": endpoint,
                "owner": owner,
                "owner_id": message.from_user.id,
                "created": datetime.now(timezone.utc).isoformat(),
            }

            def _add(db: dict):
                if len(db["configs"]) >= MAX_CONFIGS:
                    return False
                db["configs"].append(new_cfg)
                return True

            if await update_db(_add) is not True:
                await message.answer(f"❌ Достигнут лимит {MAX_CONFIGS} конфигов.", parse_mode=None)
                return
            await message.answer(
                f"✅ Конфиг «{sanitize_html(clean)}» добавлен.\nEndpoint: {sanitize_html(endpoint)}",
                parse_mode="HTML", reply_markup=get_main_menu(),
            )
        except Exception as e:
            log.exception("Import conf failed")
            await message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML")


@dp.callback_query(F.data == "restore_yes")
async def restore_confirm(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    clean_data = data.get("pending_restore")
    await state.clear()
    if not clean_data:
        await cb.answer("❌ Данные потеряны, повтори загрузку", show_alert=True)
        return
    if MONITOR.get("proc") or MONITOR.get("task"):
        await stop_monitor(final_snapshot=False)
    await save_db(clean_data)
    await cb.answer("✅ База восстановлена", show_alert=True)
    await safe_ui_update(
        cb.message,
        f"✅ База восстановлена. Конфигов: {len(clean_data['configs'])}",
        parse_mode=None, reply_markup=get_main_menu(),
    )


@dp.callback_query(F.data == "restore_no")
async def restore_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.answer("❌ Отменено")
    await safe_ui_update(cb.message, "Главное меню:", parse_mode=None, reply_markup=get_main_menu())


@dp.callback_query(F.data.startswith("gencount_"))
async def step2_choose_profile(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    count = cb.data.split("_", 1)[1]
    if count not in ("1", "3", "5"):
        await cb.answer("❌ Неверное количество", show_alert=True)
        return
    await state.update_data(count=count)
    buttons = [[InlineKeyboardButton(text=p["label"], callback_data=f"genprof_{k}")] for k, p in GEN_PROFILES.items()]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_gen")])
    await safe_ui_update(
        cb.message, f"2️⃣ <b>Шаг 2:</b> Профиль\nКол-во: {count}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("genprof_"))
async def step3_choose_tag(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    key = cb.data.split("_", 1)[1]
    if key not in GEN_PROFILES:
        await cb.answer("❌ Неверный профиль", show_alert=True)
        return
    await state.update_data(profile=key)
    buttons = [
        [InlineKeyboardButton(text="🔢 Авто", callback_data="gentag_auto"),
         InlineKeyboardButton(text="📱 iPhone", callback_data="gentag_iPhone")],
        [InlineKeyboardButton(text="🤖 Android", callback_data="gentag_Android"),
         InlineKeyboardButton(text="💻 ПК", callback_data="gentag_ПК")],
        [InlineKeyboardButton(text="📡 Роутер", callback_data="gentag_Роутер"),
         InlineKeyboardButton(text="✏️ Своё", callback_data="gentag_custom")],
        [InlineKeyboardButton(text="⬅️ В начало", callback_data="menu_gen")],
    ]
    await safe_ui_update(
        cb.message, "3️⃣ <b>Шаг 3:</b> Имя",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data == "gentag_custom")
async def ask_custom_tag(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(BotStates.waiting_custom_tag)
    await safe_ui_update(cb.message, "✏️ Введи базовое имя (например: Мама):", parse_mode=None)


@dp.message(BotStates.waiting_custom_tag)
async def receive_custom_tag(message: Message, state: FSMContext):
    tag = sanitize_filename(message.text or "", 20)
    if not tag:
        await message.answer("⚠️ Имя пустое, попробуй снова:", parse_mode=None)
        return
    await state.update_data(tag=tag)
    await state.set_state(None)
    await show_step4_endpoint(message, state)


@dp.callback_query(F.data.startswith("gentag_"))
async def step4_from_button(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    tag = cb.data.split("_", 1)[1]
    await state.update_data(tag=tag)
    await show_step4_endpoint(cb.message, state)


async def show_step4_endpoint(message: Message, state: FSMContext):
    data = await state.get_data()
    count = data.get("count", "1")
    prof = GEN_PROFILES.get(data.get("profile", "default"), GEN_PROFILES["default"])["label"]
    buttons = [
        [InlineKeyboardButton(text="⚡ Автовыбор (лучший по пингу)", callback_data="ep_auto")],
        [InlineKeyboardButton(text="🎲 Случайный рабочий", callback_data="ep_random")],
        [InlineKeyboardButton(text="✏️ Свой (IP или домен)", callback_data="ep_custom")],
    ]
    for i, ep in enumerate(ENDPOINTS[:4]):
        buttons.append([InlineKeyboardButton(text=f"📍 {ep}", callback_data=f"eppick_{i}")])
    buttons.append([InlineKeyboardButton(text="⬅️ В начало", callback_data="menu_gen")])
    await safe_ui_update(
        message,
        f"4️⃣ <b>Шаг 4 из 4:</b> Endpoint\nКол-во: {count} | Профиль: {prof}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("eppick_"))
async def handle_eppick(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    try:
        ep_i = int(cb.data.split("_", 1)[1])
    except (ValueError, IndexError):
        return
    if not is_valid_index(ep_i, len(ENDPOINTS)):
        await cb.answer("❌ Ошибка выбора", show_alert=True)
        return
    endpoint = ENDPOINTS[ep_i]
    await safe_ui_update(cb.message, f"⏳ Генерирую с {endpoint}...", parse_mode=None)
    await _generate_flow(cb.message, state, endpoint, cb.from_user)


@dp.callback_query(F.data == "ep_auto")
async def handle_ep_auto(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await safe_ui_update(cb.message, "⚡ Ищу лучший сервер...", parse_mode=None)
    ep, lbl = await find_best_endpoint()
    await safe_ui_update(cb.message, f"⚡ {ep} ({lbl})\n⏳ Генерирую...", parse_mode=None)
    await _generate_flow(cb.message, state, ep, cb.from_user)


@dp.callback_query(F.data == "ep_random")
async def handle_ep_random(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await safe_ui_update(cb.message, "🎲 Ищу случайный рабочий IP...", parse_mode=None)
    top = await scan_best_endpoints(generate_random_cf_endpoints(12), top_n=3)
    if top:
        ep, _, lbl = random.choice(top)
    else:
        ep, lbl = ENDPOINTS[0], "резерв"
    await safe_ui_update(cb.message, f"🎲 {ep} ({lbl})\n⏳ Генерирую...", parse_mode=None)
    await _generate_flow(cb.message, state, ep, cb.from_user)


@dp.callback_query(F.data == "ep_custom")
async def ask_custom_endpoint(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(BotStates.waiting_custom_endpoint)
    await safe_ui_update(
        cb.message,
        "✏️ Введи Endpoint в формате IP:порт\n(например: 162.159.192.1:2408):",
        parse_mode=None,
    )


@dp.message(BotStates.waiting_custom_endpoint)
async def receive_custom_endpoint(message: Message, state: FSMContext):
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. Попробуй ещё раз или /cancel", parse_mode=None)
        return
    await state.set_state(None)
    await _generate_flow(message, state, ep, message.from_user)


async def _generate_flow(message: Message, state: FSMContext, endpoint: str, user):
    data = await state.get_data()
    count = data.get("count", "1")
    profile = data.get("profile", "default")
    tag = data.get("tag", "auto")
    await state.clear()
    owner = ((user.first_name if user else "") or "user")[:32]
    await run_generation(message, count, endpoint, owner, user.id if user else 0, profile, tag)


# ==========================================
# Запасной источник: API Cloudflare
# ==========================================
CF_API_HOSTS = ("api.cloudflareclient.com", "engage.cloudflareclient.com")
CF_API_PATH = "/v0a2158/reg"


def _gen_keypair_sync() -> tuple[bytes, bytes]:
    if not shutil.which("openssl"):
        raise RuntimeError("openssl не найден (pkg install openssl)")
    with tempfile.TemporaryDirectory() as tmp:
        priv_path = os.path.join(tmp, "priv.pem")
        pub_path = os.path.join(tmp, "pub.pem")
        subprocess.run(["openssl", "genpkey", "-algorithm", "X25519", "-out", priv_path],
                       check=True, capture_output=True, timeout=15)
        subprocess.run(["openssl", "pkey", "-in", priv_path, "-pubout", "-out", pub_path],
                       check=True, capture_output=True, timeout=15)
        with open(priv_path, "rb") as f:
            priv_der = base64.b64decode("".join(f.read().decode().splitlines()[1:-1]))
        with open(pub_path, "rb") as f:
            pub_der = base64.b64decode("".join(f.read().decode().splitlines()[1:-1]))
    return priv_der[-32:], pub_der[-32:]


def _register_warp_sync(pub_raw: bytes) -> dict:
    pub_url = base64.urlsafe_b64encode(pub_raw).decode().rstrip("=")
    body = json.dumps({
        "key": pub_url,
        "install_id": str(uuid.uuid4()),
        "fcm_token": f"{uuid.uuid4()}:APA91b",
        "tos": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "model": "PC",
        "locale": "en_US",
        "app_version": "6.39",
        "type": "Android",
    }).encode()
    headers = {
        "Content-Type": "application/json; charset=UTF-8",
        "User-Agent": "okhttp/3.12.1",
        "CF-Client-Version": "a-6.39-2979",
    }
    last_err = None
    for host in CF_API_HOSTS:
        req = urllib.request.Request(
            f"https://{host}{CF_API_PATH}", data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            cfg = data.get("config") or {}
            iface = cfg.get("interface") or {}
            peers = cfg.get("peers") or []
            if not iface.get("addresses") or not peers:
                raise ValueError("API вернул неполный ответ")
            return {"interface": iface, "peer": peers[0], "client_id": cfg.get("client_id", "")}
        except Exception as e:
            last_err = e
    raise RuntimeError(f"API Cloudflare недоступно: {last_err}")


def _build_warp_conf(priv_raw: bytes, reg: dict) -> str:
    iface = reg["interface"]
    peer = reg["peer"]
    addr = iface.get("addresses") or {}
    v4 = addr.get("v4", "172.16.0.2")
    v6 = addr.get("v6", "2606:4700:110:8889:e4:0:0:0")
    peer_pub = peer.get("public_key", "")
    ep = peer.get("endpoint") or {}
    endpoint = ep.get("host") or ep.get("v4") or ep.get("v6") or ""
    if not peer_pub:
        raise ValueError("В ответе API нет публичного ключа")
    lines = [
        "[Interface]",
        f"PrivateKey = {base64.b64encode(priv_raw).decode()}",
        f"Address = {v4}/32, {v6}/128",
        "MTU = 1280",
        "",
        "[Peer]",
        f"PublicKey = {peer_pub}",
        "AllowedIPs = 0.0.0.0/0, ::/0",
    ]
    if endpoint:
        lines.append(f"Endpoint = {endpoint}")
    return "\n".join(lines) + "\n"


def _generate_via_api_sync(count: int) -> list[str]:
    confs: list[str] = []
    for _ in range(max(1, min(5, count))):
        try:
            priv_raw, pub_raw = _gen_keypair_sync()
            reg = _register_warp_sync(pub_raw)
            confs.append(_build_warp_conf(priv_raw, reg))
        except Exception as e:
            log.warning("Запасная генерация не удалась: %s", e)
            break
    return confs


async def run_generation(
    message: Message, count: str, endpoint: str, owner: str,
    owner_id: int, profile: str, tag: str,
):
    try:
        n = int(count)
        count = str(n) if 1 <= n <= 5 else "1"
    except (ValueError, TypeError):
        count = "1"
    if not validate_endpoint(endpoint):
        endpoint = ENDPOINTS[0]

    async with _gen_lock:
        for f in glob.glob(os.path.join(DL_DIR, "WARP_*.conf")):
            with suppress(OSError):
                os.remove(f)

        stderr_text = ""
        script_fail = ""
        conf_files: list = []
        if not os.path.exists(SCRIPT_PATH):
            script_fail = f"Скрипт не найден: {SCRIPT_PATH}"
        else:
            env = os.environ.copy()
            env["COUNT"], env["ENDPOINT"] = count, endpoint
            try:
                proc = await asyncio.create_subprocess_exec(
                    "bash", SCRIPT_PATH,
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
                )
                try:
                    _, err = await asyncio.wait_for(proc.communicate(), timeout=GENERATION_TIMEOUT)
                    stderr_text = err.decode("utf-8", errors="ignore")[:500]
                except asyncio.TimeoutError:
                    with suppress(ProcessLookupError):
                        proc.kill()
                    await proc.communicate()
                    script_fail = "Таймаут генерации (процесс остановлен)"
                if proc.returncode != 0 and not script_fail:
                    script_fail = f"warp_gen.sh завершился с кодом {proc.returncode}"
            except Exception as e:
                script_fail = f"Ошибка запуска скрипта: {e}"
            if script_fail:
                log.warning("warp_gen.sh: %s; stderr: %s", script_fail, stderr_text)
            conf_files = sorted(glob.glob(os.path.join(DL_DIR, "WARP_*.conf")))

        source_line = ""
        if not conf_files:
            log.info("Запасной источник (API Cloudflare): причина — %s", script_fail or "файлы не созданы")
            await safe_ui_update(
                message,
                "🔁 Основной источник недоступен. Пробую запасной (API Cloudflare)...",
                parse_mode=None,
            )
            api_confs = await asyncio.to_thread(_generate_via_api_sync, int(count))
            if not api_confs:
                hint = f"\n\nПричина: {sanitize_html(script_fail)}" if script_fail else ""
                await safe_ui_update(
                    message,
                    f"❌ Не удалось сгенерировать: не работают ни warp_gen.sh, ни API Cloudflare.{hint}",
                    parse_mode="HTML", reply_markup=get_main_menu(),
                )
                return
            source_line = "🔁 Источник: запасной (API Cloudflare)"
            conf_texts = api_confs
        else:
            conf_texts = []
            for fp in conf_files:
                try:
                    with open(fp, "r", encoding="utf-8") as f:
                        content = f.read()
                except OSError:
                    continue
                finally:
                    with suppress(OSError):
                        os.remove(fp)
                if len(content) <= MAX_CONFIG_CONTENT:
                    conf_texts.append(content)

        prefix = sanitize_filename("Устройство" if tag == "auto" else tag, 20) or "Устройство"
        created_count = len(conf_texts)

        def _append(db: dict):
            existing = [
                int(c["name"].rsplit("_", 1)[1])
                for c in db["configs"]
                if c.get("name", "").startswith(f"{prefix}_") and c["name"].rsplit("_", 1)[-1].isdigit()
            ]
            next_num = max(existing, default=0) + 1
            if len(db["configs"]) + created_count > MAX_CONFIGS:
                return None
            for i, content in enumerate(conf_texts):
                content = apply_profile_to_conf(update_endpoint_in_conf(content, endpoint), profile)
                if tag != "auto" and len(conf_texts) == 1 and not any(c["name"] == prefix for c in db["configs"]):
                    name = prefix
                else:
                    name = f"{prefix}_{next_num + i}"
                db["configs"].append({
                    "name": name,
                    "content": content,
                    "endpoint": endpoint,
                    "owner": owner,
                    "owner_id": owner_id,
                    "created": datetime.now(timezone.utc).isoformat(),
                })
            db["stats"]["total_created"] = db["stats"].get("total_created", 0) + created_count
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            db["events"][today] = db["events"].get(today, 0) + created_count
            return True

        if await update_db(_append) is not True:
            await safe_ui_update(
                message, f"❌ Превышен лимит базы ({MAX_CONFIGS}).",
                parse_mode=None, reply_markup=get_main_menu(),
            )
            return

    prof = GEN_PROFILES.get(profile, GEN_PROFILES["default"])["label"]
    final_text = (
        f"✅ <b>Создано: {created_count}</b>\n"
        f"• Профиль: {sanitize_html(prof)}\n"
        f"• Endpoint: {sanitize_html(endpoint)}\n"
        f"• Владелец: {sanitize_html(owner)}"
    )
    if source_line:
        final_text += f"\n{sanitize_html(source_line)}"
    await safe_ui_update(message, final_text, parse_mode="HTML", reply_markup=get_main_menu())


async def show_configs_list(message: Message, page: int = 0, filter_mode: str = "all", user_id: int = 0):
    db = await load_db()
    all_cfgs = db["configs"]
    if not all_cfgs:
        await safe_ui_update(message, "📭 База пуста.", parse_mode=None, reply_markup=get_main_menu())
        return
    indexed = list(enumerate(all_cfgs))
    if filter_mode == "mine":
        indexed = [(i, c) for i, c in indexed if c.get("owner_id") == user_id]
        if not indexed:
            await safe_ui_update(message, "👤 У тебя пока нет своих конфигов.", parse_mode=None, reply_markup=get_main_menu())
            return
    total_pages = max(1, (len(indexed) + ITEMS_PER_PAGE - 1) // ITEMS_PER_PAGE)
    page = min(max(0, page), total_pages - 1)
    chunk = indexed[page * ITEMS_PER_PAGE:(page + 1) * ITEMS_PER_PAGE]

    if filter_mode == "mine":
        text = f"👤 <b>Мои конфиги ({len(indexed)})</b>\n📄 Страница {page + 1}/{total_pages}\n\n"
    else:
        text = f"📂 <b>Все конфиги ({len(all_cfgs)})</b>\n📄 Страница {page + 1}/{total_pages}\n\n"
    for i, c in chunk:
        text += f"• {sanitize_html(c['name'])} — {sanitize_html(c['endpoint'])}\n"

    buttons = []
    for i, c in chunk:
        buttons.append([
            InlineKeyboardButton(text=f"⚙ {c['name']}", callback_data=f"cfg_{i}"),
            InlineKeyboardButton(text="📱 QR", callback_data=f"qr_{i}"),
            InlineKeyboardButton(text="📥 .conf", callback_data=f"dl_{i}"),
        ])
    if total_pages > 1:
        nav = []
        if page > 0:
            nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"list_page_{page - 1}_{filter_mode}"))
        nav.append(InlineKeyboardButton(text=f"📄 {page + 1}/{total_pages}", callback_data="noop"))
        if page < total_pages - 1:
            nav.append(InlineKeyboardButton(text="➡️", callback_data=f"list_page_{page + 1}_{filter_mode}"))
        buttons.append(nav)
    buttons.append([InlineKeyboardButton(text="🔄 Сменить Endpoint у ВСЕХ", callback_data="mass_ep")])
    buttons.append([InlineKeyboardButton(text="📡 Проверить все конфиги", callback_data="check_all")])
    buttons.append([InlineKeyboardButton(text="🧪 sing-box для всех", callback_data="sbcheck_all")])
    buttons.append([
        InlineKeyboardButton(text="📦 ZIP в чат", callback_data="zip_tg"),
        InlineKeyboardButton(text="📱 ZIP в Download", callback_data="zip_phone"),
    ])
    buttons.append([
        InlineKeyboardButton(text="🧹 Очистить чат", callback_data="clean_chat"),
        InlineKeyboardButton(text="🔥 Очистить базу", callback_data="clear_ask"),
    ])
    buttons.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    await cb.answer()


@dp.callback_query(F.data.startswith("list_page_"))
async def handle_list_page(cb: CallbackQuery):
    await cb.answer()
    parts = cb.data.split("_")
    try:
        page = max(0, int(parts[2]))
    except (ValueError, IndexError):
        page = 0
    fm = parts[3] if len(parts) > 3 and parts[3] in ("all", "mine") else "all"
    await show_configs_list(cb.message, page=page, filter_mode=fm, user_id=cb.from_user.id)


@dp.callback_query(F.data.startswith("dl_"))
async def download_single_conf(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    cfg = db["configs"][idx]
    fname = sanitize_filename(cfg["name"], 30) or f"config_{idx}"
    doc = BufferedInputFile(cfg["content"].encode("utf-8"), filename=f"{fname}.conf")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"📥 {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("qr_"))
async def send_qr(cb: CallbackQuery):
    await cb.answer()
    if not HAS_QR:
        await cb.answer("⚠️ qrcode не установлен (pip install qrcode pillow)", show_alert=True)
        return
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    cfg = db["configs"][idx]
    try:
        qr_bytes = await make_qr_bytes(cfg["content"])
    except Exception as e:
        await cb.answer(f"❌ Ошибка QR: {e}", show_alert=True)
        return
    photo = BufferedInputFile(qr_bytes, filename=f"{sanitize_filename(cfg['name'], 20) or 'qr'}.png")
    sent = await cb.message.answer_photo(
        photo, parse_mode=None,
        caption=f"📱 QR: {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data == "zip_tg")
async def export_zip_tg(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await cb.answer("База пуста!", show_alert=True)
        return
    await cb.answer("📦 Собираю архив...")
    zip_data = await asyncio.to_thread(build_zip_bytes, db["configs"])
    if len(zip_data) > ZIP_SEND_LIMIT:
        await cb.answer(
            f"⚠️ Архив {len(zip_data) // 1024 // 1024} МБ — Telegram не примет.\nИспользуй «ZIP в Download».",
            show_alert=True,
        )
        return
    doc = BufferedInputFile(zip_data, filename="warp_all.zip")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"📦 Архив ({len(db['configs'])})\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data == "zip_phone")
async def export_zip_phone(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await cb.answer("База пуста!", show_alert=True)
        return
    try:
        zip_data = await asyncio.to_thread(build_zip_bytes, db["configs"])
        os.makedirs(DL_DIR, exist_ok=True)
        path = os.path.join(DL_DIR, "warp_all.zip")
        with open(path, "wb") as f:
            f.write(zip_data)
        await cb.answer(f"✅ {len(db['configs'])} конфигов в Download", show_alert=True)
    except (OSError, PermissionError):
        log.exception("zip_phone failed")
        await cb.answer(
            f"❌ Нет доступа к {DL_DIR}.\nЗапусти: termux-setup-storage",
            show_alert=True,
        )


@dp.callback_query(F.data == "check_all")
async def check_all_configs(cb: CallbackQuery):
    await cb.answer()
    db = await load_db()
    if not db["configs"]:
        await cb.answer("База пуста!", show_alert=True)
        return
    await safe_ui_update(cb.message, f"📡 Проверяю {len(db['configs'])} конфигов...", parse_mode=None)
    eps: dict[str, int] = {}
    for c in db["configs"]:
        eps[c.get("endpoint", "")] = eps.get(c.get("endpoint", ""), 0) + 1
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in eps))
    text = "📡 <b>Статус endpoints:</b>\n\n"
    for (ep, n), (_, _, st) in zip(eps.items(), results):
        text += f"{sanitize_html(ep)} ×{n} — {sanitize_html(st)}\n"
    await safe_ui_update(cb.message, text, parse_mode="HTML")


@dp.callback_query(F.data.startswith("dlphone_"))
async def export_single_to_phone(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    cfg = db["configs"][idx]
    fname = sanitize_filename(cfg["name"], 30) or f"config_{idx}"
    try:
        os.makedirs(DL_DIR, exist_ok=True)
        path = os.path.join(DL_DIR, f"{fname}.conf")
        with open(path, "w", encoding="utf-8") as f:
            f.write(cfg["content"])
        await cb.answer(f"✅ {fname}.conf в Download", show_alert=True)
    except (OSError, PermissionError):
        log.exception("dlphone failed")
        await cb.answer(
            f"❌ Нет доступа к {DL_DIR}.\nЗапусти: termux-setup-storage",
            show_alert=True,
        )


@dp.callback_query(F.data == "clear_ask")
async def ask_clear_db(cb: CallbackQuery):
    await cb.answer()
    buttons = [
        [InlineKeyboardButton(text="🔥 Да, удалить ВСЁ", callback_data="clear_confirm")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data="list_page_0_all")],
    ]
    await safe_ui_update(
        cb.message, "⚠️ Удалить все конфиги?",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data == "clear_confirm")
async def confirm_clear_db(cb: CallbackQuery):
    if MONITOR.get("task") or MONITOR.get("proc"):
        await stop_monitor(final_snapshot=False)

    def _clear(db: dict):
        db["configs"].clear()
        return True

    await update_db(_clear)
    await cb.answer("🗑 База очищена!", show_alert=True)
    await safe_ui_update(cb.message, "📭 База пуста.", parse_mode=None, reply_markup=get_main_menu())


async def show_config_card(message: Message, idx: int, ping_status: str = ""):
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await show_configs_list(message)
        return
    cfg = db["configs"][idx]
    created = "—"
    try:
        dt = datetime.fromisoformat(cfg["created"])
        created = dt.strftime("%d.%m.%Y %H:%M")
    except (ValueError, TypeError):
        pass
    text = (
        f"⚙️ <b>{sanitize_html(cfg['name'])}</b> (#{idx})\n"
        f"🌐 Endpoint: {sanitize_html(cfg['endpoint'])}\n"
        f"👤 Владелец: {sanitize_html(cfg.get('owner', '—'))}\n"
        f"🕒 Создан: {created}"
    )
    if ping_status:
        text += f"\n📡 Пинг: {sanitize_html(ping_status)}"

    buttons = [
        [InlineKeyboardButton(text="📋 Показать текст", callback_data=f"txt_{idx}"),
         InlineKeyboardButton(text="📡 Пинг", callback_data=f"cping_{idx}")],
        [InlineKeyboardButton(text="✅ sing-box check", callback_data=f"sbcheck_{idx}"),
         InlineKeyboardButton(text="📈 Мониторинг", callback_data=f"mon_open_{idx}")],
        [InlineKeyboardButton(text="🌐 Сменить Endpoint", callback_data=f"chep_{idx}"),
         InlineKeyboardButton(text="🎲 Случайный EP", callback_data=f"setep_rand_{idx}")],
        [InlineKeyboardButton(text="🎛 MTU / AWG", callback_data=f"tune_{idx}"),
         InlineKeyboardButton(text="✏️ Переименовать", callback_data=f"ren_{idx}")],
        [InlineKeyboardButton(text="📑 Дублировать", callback_data=f"dup_{idx}"),
         InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_{idx}")],
        [InlineKeyboardButton(text="💾 .conf в Download", callback_data=f"dlphone_{idx}")],
        [InlineKeyboardButton(text="⬅️ К списку", callback_data="list_page_0_all")],
    ]
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("cping_"))
async def ping_single_config(cb: CallbackQuery):
    await cb.answer("📡 Проверяю...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    _, _, status = await ping_endpoint(db["configs"][idx]["endpoint"])
    await show_config_card(cb.message, idx, ping_status=status)


@dp.callback_query(F.data.startswith("cfg_"))
async def open_config_card(cb: CallbackQuery):
    await cb.answer()
    try:
        await show_config_card(cb.message, int(cb.data.split("_", 1)[1]))
    except ValueError:
        pass


@dp.callback_query(F.data.startswith("txt_"))
async def show_cfg_text(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Не найден", show_alert=True)
        return
    content = db["configs"][idx]["content"]
    for i in range(0, len(content), 3800):
        chunk = sanitize_html(content[i:i + 3800])
        sent = await cb.message.answer(f"<pre>{chunk}</pre>", parse_mode="HTML")
        schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 3)


@dp.callback_query(F.data.startswith("ren_"))
async def ask_rename(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    await state.update_data(rename_idx=idx)
    await state.set_state(BotStates.waiting_rename)
    await safe_ui_update(cb.message, "✏️ Введи новое имя (или /cancel):", parse_mode=None)


@dp.message(BotStates.waiting_rename)
async def do_rename(message: Message, state: FSMContext):
    data = await state.get_data()
    idx = data.get("rename_idx", -1)
    name = sanitize_filename(message.text or "", 25)
    if not name:
        await message.answer("⚠️ Пустое имя, попробуй снова:", parse_mode=None)
        return

    def _ren(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["name"] = name
        return True

    if await update_db(_ren) is True:
        await state.clear()
        await message.answer(f"✅ Переименовано в «{sanitize_html(name)}»", parse_mode="HTML", reply_markup=get_main_menu())
    else:
        await message.answer("❌ Конфиг не найден", parse_mode=None)


@dp.callback_query(F.data.startswith("del_"))
async def delete_config(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return

    def _del(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"].pop(idx)
        return True

    if await update_db(_del) is True:
        await cb.answer("🗑 Удалено", show_alert=True)
        await show_configs_list(cb.message, 0, "all", cb.from_user.id)
    else:
        await cb.answer("❌ Не найден", show_alert=True)


@dp.callback_query(F.data.startswith("dup_"))
async def duplicate_single_config(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    user_id = cb.from_user.id
    owner = (cb.from_user.first_name or str(user_id))[:32]

    def _dup(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        if len(db["configs"]) >= MAX_CONFIGS:
            return None
        orig = db["configs"][idx]
        base = orig["name"]
        existing = {c["name"] for c in db["configs"]}
        new_name = f"{base}_copy"
        n = 2
        while new_name in existing:
            new_name = f"{base}_copy{n}"
            n += 1
        new = dict(orig)
        new["name"] = new_name
        new["created"] = datetime.now(timezone.utc).isoformat()
        new["owner"] = owner
        new["owner_id"] = user_id
        db["configs"].append(new)
        return len(db["configs"]) - 1

    new_idx = await update_db(_dup)
    if not isinstance(new_idx, int):
        await cb.answer("❌ Не удалось (лимит или конфиг не найден)", show_alert=True)
        return
    await show_config_card(cb.message, new_idx)


@dp.callback_query(F.data.startswith("chep_"))
async def ask_change_ep(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    await state.update_data(chep_idx=idx)
    await state.set_state(BotStates.waiting_change_ep_custom)
    await safe_ui_update(cb.message, "🌐 Введи новый Endpoint (IP:порт):", parse_mode=None)


@dp.message(BotStates.waiting_change_ep_custom)
async def do_change_ep(message: Message, state: FSMContext):
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат, попробуй снова:", parse_mode=None)
        return
    data = await state.get_data()
    idx = data.get("chep_idx", -1)

    def _ch(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    await state.clear()
    if await update_db(_ch) is True:
        await message.answer(f"✅ Endpoint → {sanitize_html(ep)}", parse_mode="HTML", reply_markup=get_main_menu())
    else:
        await message.answer("❌ Конфиг не найден", parse_mode=None)


@dp.callback_query(F.data.startswith("setep_rand_"))
async def set_random_ep(cb: CallbackQuery):
    await cb.answer("🎲 Ищу...")
    try:
        idx = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        return
    top = await scan_best_endpoints(generate_random_cf_endpoints(12), top_n=3)
    ep = top[0][0] if top else ENDPOINTS[0]

    def _ch(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    if await update_db(_ch) is True:
        await cb.answer(f"✅ {ep}")
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Не найден", show_alert=True)


@dp.callback_query(F.data.startswith("tune_"))
async def tune_cfg(cb: CallbackQuery):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    buttons = [
        [InlineKeyboardButton(text="MTU 1280", callback_data=f"setmtu_1280_{idx}"),
         InlineKeyboardButton(text="MTU 1420", callback_data=f"setmtu_1420_{idx}")],
        [InlineKeyboardButton(text="AWG soft", callback_data=f"setawg_soft_{idx}"),
         InlineKeyboardButton(text="AWG hard", callback_data=f"setawg_hard_{idx}")],
        [InlineKeyboardButton(text="✏️ Свои AWG-параметры", callback_data=f"awgcustom_{idx}")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cfg_{idx}")],
    ]
    await safe_ui_update(cb.message, f"🎛 Настройки «{idx}»:", parse_mode=None,
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("setmtu_"))
async def set_mtu(cb: CallbackQuery):
    await cb.answer()
    parts = cb.data.split("_")
    if len(parts) < 3:
        return
    mtu = parts[1]
    try:
        idx = int(parts[2])
    except ValueError:
        return
    if mtu not in ALLOWED_MTU:
        await cb.answer("❌ Неверный MTU", show_alert=True)
        return

    def _m(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["content"] = update_mtu_in_conf(db["configs"][idx]["content"], mtu)
        return True

    if await update_db(_m) is True:
        await show_config_card(cb.message, idx, ping_status=f"MTU {mtu}")
    else:
        await cb.answer("❌ Не найден", show_alert=True)


@dp.callback_query(F.data.startswith("setawg_"))
async def set_awg(cb: CallbackQuery):
    await cb.answer()
    parts = cb.data.split("_")
    if len(parts) < 3:
        return
    preset, idx_s = parts[1], parts[2]
    a = AWG_PRESETS.get(preset)
    if not a:
        await cb.answer("❌ Неверный preset", show_alert=True)
        return
    try:
        idx = int(idx_s)
    except ValueError:
        return

    def _a(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["content"] = update_awg_in_conf(
            db["configs"][idx]["content"], a["Jc"], a["Jmin"], a["Jmax"])
        return True

    if await update_db(_a) is True:
        await show_config_card(cb.message, idx, ping_status=f"AWG {preset}")
    else:
        await cb.answer("❌ Не найден", show_alert=True)


@dp.callback_query(F.data.startswith("awgcustom_"))
async def ask_awg_custom(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    await state.update_data(awg_idx=idx)
    await state.set_state(BotStates.waiting_custom_awg)
    await safe_ui_update(
        cb.message,
        "✏️ Введи параметры, например:\n"
        "Jc=8 Jmin=50 Jmax=1000 S1=20 S2=20 H1=123 H2=456 H3=789 H4=1011",
        parse_mode=None,
    )


@dp.message(BotStates.waiting_custom_awg)
async def do_awg_custom(message: Message, state: FSMContext):
    params, errors = parse_awg_params(message.text or "")
    if errors:
        await message.answer("❌ " + sanitize_html("; ".join(errors)) + "\nПопробуй снова:", parse_mode="HTML")
        return
    data = await state.get_data()
    idx = data.get("awg_idx", -1)

    def _a(db):
        if not is_valid_index(idx, len(db["configs"])):
            return None
        db["configs"][idx]["content"] = update_awg_custom_in_conf(db["configs"][idx]["content"], params)
        return True

    await state.clear()
    if await update_db(_a) is True:
        await message.answer("✅ AWG-параметры применены", parse_mode=None, reply_markup=get_main_menu())
    else:
        await message.answer("❌ Конфиг не найден", parse_mode=None)


@dp.callback_query(F.data == "mass_ep")
async def ask_mass_ep(cb: CallbackQuery, state: FSMContext):
    await cb.answer()
    await state.set_state(BotStates.waiting_mass_ep_custom)
    await safe_ui_update(
        cb.message,
        "🌐 Введи Endpoint для ВСЕХ конфигов (IP:порт):",
        parse_mode=None,
    )


@dp.message(BotStates.waiting_mass_ep_custom)
async def do_mass_ep(message: Message, state: FSMContext):
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат, попробуй снова:", parse_mode=None)
        return

    def _m(db):
        if not db["configs"]:
            return None
        for c in db["configs"]:
            c["endpoint"] = ep
            c["content"] = update_endpoint_in_conf(c["content"], ep)
        return True

    await state.clear()
    if await update_db(_m) is True:
        await message.answer(
            f"✅ Endpoint {sanitize_html(ep)} применён ко всем",
            parse_mode="HTML", reply_markup=get_main_menu(),
        )
    else:
        await message.answer("❌ База пуста", parse_mode=None)


# ==========================================
# Запуск
# ==========================================
async def main():
    migrated = migrate_from_json()
    if migrated >= 0:
        log.info("Миграция из JSON: импортировано %s конфигов", migrated)
    log.info("Бот запускается. Админы: %s", ADMIN_IDS)
    autoping_task = asyncio.create_task(autoping_loop())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        autoping_task.cancel()
        with suppress(asyncio.CancelledError):
            await autoping_task
        await stop_monitor(final_snapshot=False)
        close_db()
        with suppress(Exception):
            await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        log.info("Bot stopped")
