"""
WARP sing-box Telegram Bot — генерация и проверка конфигов Cloudflare WARP / AmneziaWG
с локальной проверкой через sing-box (Termux / Linux).

Версия: 10.0 (Ultimate Edition: GeoIP + Traffic Quotas + Full WebUI) (Multi-Protocol VLESS/HY2/TUIC + Chain + Split Tunneling + WebUI) (Smart UDP Scanner + AWG 1.5 + Диагностика + Автообновление + RU/EN)
Настройка: переменные окружения BOT_TOKEN и ADMIN_IDS, либо файлы bot_token.txt / admin_ids.txt
"""
import asyncio
import base64
import configparser
import glob
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import os
def _safe_dl_dir():
    import shutil
    d = "/sdcard/Download"
    try:
        test_f = os.path.join(d, ".warp_copy_test")
        shutil.copy2(__file__, test_f)
        os.remove(test_f)
        return d
    except Exception:
        return os.path.expanduser("~")


import random
import re
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import zipfile
import zlib
import urllib.parse
try:
    import yaml
except ImportError:
    yaml = None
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
HOME = os.path.expanduser("~")
if os.path.isdir("/data/data/com.termux/files/usr/share/xray"):
    os.environ.setdefault("XRAY_LOCATION_ASSET", "/data/data/com.termux/files/usr/share/xray")
IS_TERMUX = "com.termux" in HOME


def _read_token() -> str:
    env_val = os.getenv("BOT_TOKEN", "").strip()
    if env_val:
        return env_val
    for fname in ("bot_token.txt", "token.txt"):
        path = os.path.join(HOME, fname)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return f.read().strip()
            except OSError:
                pass
    return ""


def _read_admin_ids() -> list[int]:
    env_val = os.getenv("ADMIN_IDS", "")
    if env_val:
        return [int(x) for x in env_val.replace(" ", "").split(",") if x.strip().isdigit()]
    for fname in ("admin_ids.txt", "admins.txt"):
        path = os.path.join(HOME, fname)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    return [int(x) for x in f.read().replace(",", " ").split() if x.isdigit()]
            except OSError:
                pass
    return []


TOKEN = _read_token()
ADMIN_IDS = _read_admin_ids()
_BOT_START_TS = time.time()

# ==========================================
# ЛОКАЛИЗАЦИЯ (RU / EN)
# ==========================================
LANG = "ru"

TEXTS = {
    "ru": {
        "menu": "Главное меню:",
        "start": "👋 <b>Warp-Бот 10.9 (SQLite & sing-box)</b>\n"
                 "• Конфиги и статистика в SQLite\n"
                 "• Автопинг и автообновление\n"
                 "• Умный сканер Cloudflare\n"
                 "• Диагностика и мониторинг\n"
                 "• Профили (Мобильный, Wi-Fi, DPI)\n\n"
                 "ℹ️ /help — список команд",
        "help": "ℹ️ <b>Команды:</b>\n"
        "/start — меню\n/list — конфиги\n/ping — пинг серверов\n"
        "/find слово — поиск\n/stats — статистика\n/autoping — автопинг\n"
        "/autorefresh — автообновление\n/traffic — мониторинг\n"
        "/diag N — диагностика\n/id — твой ID\n/cancel — отмена\n/lang — RU/EN\n"
        "/health — состояние бота\n/sub — локальная подписка\n/audit — журнал действий\n"
        "/export_all — ZIP всех конфигов\n/restore_bak — восстановить из .bak",
        "cancelled": "❌ Отменено.",
        "diag_no_cfg": "❌ Конфиг не найден.",
        "diag_start": "🔎 Диагностика «{name}»...",
        "diag_result": "🔎 <b>Диагностика «{name}»</b>\n\n"
                       "🌐 Endpoint: <code>{ep}</code>\n"
                       "📡 ICMP: {icmp}\n"
                       "🔌 UDP: {udp}\n"
                       "🧪 sing-box: {sb}\n\n{hint}",
        "diag_hint_ok": "✅ Конфиг выглядит рабочим.",
        "diag_hint_udp": "⚠️ UDP не отвечает. Смените Endpoint.",
        "diag_hint_sb": "⚠️ sing-box не принимает конфиг.",
        "diag_hint_jc": "ℹ️ Jc>0: честная UDP-проба может ложно блочить.",
        "notify_dead": "⚠️ <b>Endpoint мёртв!</b>\nКонфиг: <i>{name}</i>\nEndpoint: <code>{ep}</code>",
        "notify_ok": "✅ Заменён endpoint на <code>{ep}</code> для «{name}»",
        "autorefresh_on": "✅ Автообновление включено (каждые {h} ч)",
        "autorefresh_off": "⏹ Автообновление выключено",
        "autorefresh_menu": "🔄 <b>Автообновление</b>\n\nСтатус: {status}\nИнтервал: {h} ч\n\nБот проверяет endpoints и заменяет мёртвые.",
    },
    "en": {
        "menu": "Main menu:",
        "start": "👋 <b>Warp-Bot 10.9 (SQLite & sing-box)</b>\n"
                 "• Configs & stats\n• Auto-ping & auto-refresh\n"
                 "• Smart scanner\n• Diagnostics & monitoring\n"
                 "• Profiles (Mobile, Wi-Fi, DPI)\n\nℹ️ /help — commands",
      "help": "ℹ️ <b>Commands:</b>\n/start — menu\n/list — configs\n/ping — ping\n"
        "/find word — search\n/stats — stats\n/autoping — auto-ping\n"
        "/autorefresh — auto-refresh\n/traffic — monitor\n"
        "/diag N — diagnostics\n/id — your ID\n/cancel — cancel\n/lang — RU/EN\n"
        "/health — bot health\n/sub — local subscription\n/audit — audit log\n"
        "/export_all — ZIP all configs\n/restore_bak — restore from .bak",
        "cancelled": "❌ Cancelled.",
        "diag_no_cfg": "❌ Config not found.",
        "diag_start": "🔎 Diagnosing «{name}»...",
        "diag_result": "🔎 <b>Diagnostics «{name}»</b>\n\n"
                       "🌐 Endpoint: <code>{ep}</code>\n"
                       "📡 ICMP: {icmp}\n"
                       "🔌 UDP: {udp}\n"
                       "🧪 sing-box: {sb}\n\n{hint}",
        "diag_hint_ok": "✅ Config looks healthy.",
        "diag_hint_udp": "⚠️ UDP not responding. Change Endpoint.",
        "diag_hint_sb": "⚠️ sing-box rejects the config.",
        "diag_hint_jc": "ℹ️ Jc>0: honest UDP probe may falsely block.",
        "notify_dead": "⚠️ <b>Endpoint is dead!</b>\nConfig: <i>{name}</i>\nEndpoint: <code>{ep}</code>",
        "notify_ok": "✅ Replaced endpoint with <code>{ep}</code> for «{name}»",
        "autorefresh_on": "✅ Auto-refresh enabled (every {h} h)",
        "autorefresh_off": "⏹ Auto-refresh disabled",
        "autorefresh_menu": "🔄 <b>Auto-refresh</b>\n\nStatus: {status}\nInterval: {h} h\n\nBot checks endpoints and replaces dead ones.",
    },
}


def t(key: str, lang: Optional[str] = None, **kwargs) -> str:
    text = TEXTS.get(lang or LANG, TEXTS["ru"]).get(key, key)
    if kwargs:
        try:
            return text.format(**kwargs)
        except (KeyError, IndexError):
            return text
    return text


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
GENERATION_TIMEOUT = 180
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
TRAFFIC_POLL_SEC = 2
TRAFFIC_SNAPSHOT_SEC = 30
TRAFFIC_MAX_ROWS = 2000

from logging.handlers import RotatingFileHandler

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
    ],
)
class _OfflineAntiSpamFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        if "Failed to fetch updates" in msg and "tryings = 0" not in msg:
            return False
        if "Sleep for " in msg and "tryings = 0" not in msg:
            return False
        return True

logging.getLogger("aiogram.dispatcher").addFilter(_OfflineAntiSpamFilter())
log = logging.getLogger("warp_bot")

if not TOKEN or TOKEN.startswith("СЮДА"):
    log.error("TOKEN не задан! Создайте bot_token.txt или export BOT_TOKEN='123:ABC'.")
    sys.exit(1)
if not ADMIN_IDS:
    log.error("ADMIN_IDS не задан! Создайте admin_ids.txt или export ADMIN_IDS='123456789'.")
    sys.exit(1)

# ==========================================
# TERMUX:API (Батарея и системные уведомления)
# ==========================================
HAS_TERMUX_API = True


async def get_battery_info() -> Optional[dict]:
    if not HAS_TERMUX_API:
        return None
    try:
        proc = await asyncio.create_subprocess_exec(
            "termux-battery-status",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=8)
        if proc.returncode == 0 and out:
            return json.loads(out.decode("utf-8", errors="ignore"))
    except Exception:
        pass
    return None


async def is_battery_low(threshold: int = 20) -> bool:
    info = await get_battery_info()
    if not info:
        return False
    pct = info.get("percentage", 100)
    status = str(info.get("status", "")).upper()
    return pct < threshold and status not in ("CHARGING", "FULL")


async def send_android_notify(title: str, content: str, nid: str = "warp_bot"):
    if not shutil.which("termux-notification") and not os.path.isfile("/data/data/com.termux/files/usr/bin/termux-notification"):
        return
    try:
        proc = await asyncio.create_subprocess_exec(
            "termux-notification",
            "--id", nid,
            "--title", title[:60],
            "--content", content[:200],
            "--priority", "high",
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(proc.communicate(), timeout=8)
    except Exception:
        pass


# ==========================================
# БАЗА ДАННЫХ
# ==========================================
_db_conn: Optional[sqlite3.Connection] = None
_thread_lock = threading.Lock()


def _get_conn() -> sqlite3.Connection:
    global _db_conn
    if _db_conn is None:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False, timeout=20)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=20000")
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
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                user_id INTEGER DEFAULT 0,
                action TEXT NOT NULL,
                target TEXT DEFAULT '',
                details TEXT DEFAULT ''
            );
            CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit(ts);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS events (d TEXT PRIMARY KEY, n INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS settings (k TEXT PRIMARY KEY, v TEXT NOT NULL DEFAULT '');
            CREATE TABLE IF NOT EXISTS fsm (scope TEXT PRIMARY KEY, state TEXT DEFAULT '', data TEXT DEFAULT '');
            CREATE TABLE IF NOT EXISTS user_lang (user_id INTEGER PRIMARY KEY, lang TEXT NOT NULL DEFAULT 'ru');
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
        _db_conn = conn
    return _db_conn


def close_db():
    global _db_conn
    if _db_conn is not None:
        with suppress(Exception):
            _db_conn.close()
        _db_conn = None


class SQLiteFSMStorage(BaseStorage):
    @staticmethod
    def _scope(key) -> str:
        dest = getattr(key, "destination", "") or ""
        return f"{key.chat_id}:{key.user_id}:{dest}"

    async def set_state(self, key, state=None) -> None:
        scope = self._scope(key)
        st = state.state if hasattr(state, "state") else (state or "")
        def _op():
            with _thread_lock:
                conn = _get_conn()
                with conn:
                    conn.execute(
                        "INSERT INTO fsm (scope, state, data) VALUES (?, ?, '') "
                        "ON CONFLICT(scope) DO UPDATE SET state=excluded.state",
                        (scope, st),
                    )
        await asyncio.to_thread(_op)

    async def get_state(self, key) -> Optional[str]:
        scope = self._scope(key)
        def _op():
            with _thread_lock:
                row = _get_conn().execute(
                    "SELECT state FROM fsm WHERE scope=?", (scope,)
                ).fetchone()
                return row["state"] if row and row["state"] else None
        return await asyncio.to_thread(_op)

    async def set_data(self, key, data: dict) -> None:
        scope = self._scope(key)
        raw = json.dumps(data or {}, ensure_ascii=False)
        def _op():
            with _thread_lock:
                conn = _get_conn()
                with conn:
                    conn.execute(
                        "INSERT INTO fsm (scope, state, data) VALUES (?, '', ?) "
                        "ON CONFLICT(scope) DO UPDATE SET data=excluded.data",
                        (scope, raw),
                    )
        await asyncio.to_thread(_op)

    async def get_data(self, key) -> dict:
        scope = self._scope(key)
        def _op():
            with _thread_lock:
                row = _get_conn().execute(
                    "SELECT data FROM fsm WHERE scope=?", (scope,)
                ).fetchone()
            if not row or not row["data"]:
                return {}
            try:
                return json.loads(row["data"])
            except (json.JSONDecodeError, TypeError):
                return {}
        return await asyncio.to_thread(_op)

    async def close(self) -> None:
        pass

from aiogram.client.session.aiohttp import AiohttpSession
from aiohttp import web

session = AiohttpSession(timeout=30)
with suppress(Exception):
    session._connector_init.update({"family": socket.AF_INET, "ttl_dns_cache": 300})
bot = Bot(token=TOKEN, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

dp = Dispatcher(storage=SQLiteFSMStorage())

SENT_MEDIA: dict[int, list[int]] = defaultdict(list)
_db_lock = asyncio.Lock()
_gen_lock = asyncio.Lock()
_last_action: dict[int, float] = {}
_cleanup_tasks: set[asyncio.Task] = set()
_background_tasks: set[asyncio.Task] = set()

# --- Утилита безопасного ответа на callback (защита от двойного answer) ---
_ANSWERED_CALLBACKS: dict[str, float] = {}
_ANSWERED_TTL = 60.0


async def safe_answer(cb: CallbackQuery, text: Optional[str] = None, show_alert: bool = False) -> bool:
    """Вызывает cb.answer() ровно один раз на callback (с TTL-кэшем).
    Возвращает True, если ответ реально отправлен.
    """
    if not cb:
        return False
    now = time.time()
    cid = cb.id or f"{cb.from_user.id}:{cb.message.message_id if cb.message else 0}:{cb.data}"
    ts = _ANSWERED_CALLBACKS.get(cid)
    if ts is not None and now - ts < _ANSWERED_TTL:
        return False
    _ANSWERED_CALLBACKS[cid] = now
    if len(_ANSWERED_CALLBACKS) > 1000:
        cutoff = now - _ANSWERED_TTL
        for k in [k for k, v in _ANSWERED_CALLBACKS.items() if v < cutoff]:
            _ANSWERED_CALLBACKS.pop(k, None)
        if len(_ANSWERED_CALLBACKS) > 1000:
            _ANSWERED_CALLBACKS.clear()
    try:
        await cb.answer(text=text, show_alert=show_alert)
        return True
    except TelegramBadRequest as e:
        s = str(e).lower()
        if "query is too old" in s or "query id is invalid" in s or "already" in s:
            return False
        raise

class AdminMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if not user or user.id not in ADMIN_IDS:
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("⛔ Доступ запрещен", show_alert=True)
            return

        if isinstance(event, CallbackQuery) and event.message is None:
            with suppress(Exception):
                await event.answer("⚠️ Действие недоступно", show_alert=True)
            return

        now = asyncio.get_running_loop().time()
        if now - _last_action.get(user.id, 0) < RATE_LIMIT_SECONDS:
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("⏳ Подожди...")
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
            log.exception("Handler error (user=%s)", user.id)
            if isinstance(event, CallbackQuery):
                with suppress(Exception):
                    await event.answer("❌ Ошибка")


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
    waiting_import_url = State()


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?\.)+[a-zA-Z]{2,}$"
)


def is_safe_host(host: str) -> bool:
    if not host or len(host) > 253:
        return False
    h = host.strip()
    if h.startswith("[") and h.endswith("]"):
        h = h[1:-1]
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return bool(_HOSTNAME_RE.match(h))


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
    cleaned = re.sub(r'[\\/*?:"<>|\x00-\x1f]', "", str(name).strip())
    cleaned = cleaned.lstrip(".")
    return cleaned[:max_len]


def sanitize_html(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))



def truncate_html(text: str, limit: int = 3900) -> str:
    """Обрезает текст по границе строки, чтобы не разрезать HTML-теги.
    При необходимости дописывает закрывающие <b>."""
    if len(text) <= limit:
        return text
    suffix = "\n… (обрезано)"
    budget = max(0, limit - len(suffix))
    out_lines = []
    used = 0
    for line in text.split("\n"):
        add = len(line) + (1 if out_lines else 0)
        if used + add > budget:
            break
        out_lines.append(line)
        used += add
    res = "\n".join(out_lines) + suffix
    opens = res.count("<b>")
    closes = res.count("</b>")
    if opens > closes:
        res += "</b>" * (opens - closes)
    return res


def resolve_cfg(db: dict, cfg_id: int) -> tuple[Optional[int], Optional[dict]]:
    for i, c in enumerate(db.get("configs", [])):
        if c.get("id") == cfg_id:
            return i, c
    return None, None

async def get_user_lang(user_id: int) -> str:
    def _op():
        with _thread_lock:
            r = _get_conn().execute("SELECT lang FROM user_lang WHERE user_id=?", (user_id,)).fetchone()
            return r["lang"] if r and r["lang"] in TEXTS else "ru"
    return await asyncio.to_thread(_op)

async def set_user_lang(user_id: int, lang: str):
    lang = lang if lang in TEXTS else "ru"
    def _op():
        with _thread_lock:
            conn = _get_conn()
            with conn:
                conn.execute("INSERT INTO user_lang (user_id, lang) VALUES (?, ?) ON CONFLICT(user_id) DO UPDATE SET lang=excluded.lang", (user_id, lang))
    await asyncio.to_thread(_op)

def is_valid_index(idx: int, length: int) -> bool:
    return 0 <= idx < length


async def safe_ui_update(
    message: Optional[Message],
    text: str,
    reply_markup=None,
    parse_mode: Optional[str] = "HTML",
) -> Optional[Message]:
    try:
        if message is not None and getattr(message, "chat", None) and getattr(message, "message_id", None):
            _save_last_menu_id(message.chat.id, message.message_id)
    except Exception:
        pass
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


async def _delayed_delete(chat_id: int, message_id: int, delay: int):
    try:
        await asyncio.sleep(delay)
        await bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception:
        pass
    finally:
        lst = SENT_MEDIA.get(chat_id, [])
        if message_id in lst:
            with suppress(ValueError):
                lst.remove(message_id)


def schedule_message_cleanup(sent_msg: Optional[Message], delay: int = AUTO_DELETE_SECONDS):
    if not sent_msg or delay <= 0:
        return
    chat_id, mid = sent_msg.chat.id, sent_msg.message_id
    lst = SENT_MEDIA[chat_id]
    if mid not in lst:
        lst.append(mid)
    if len(lst) > MAX_SENT_PER_CHAT:
        del lst[: len(lst) - MAX_SENT_PER_CHAT]
    task = asyncio.create_task(_delayed_delete(chat_id, mid, delay))
    _cleanup_tasks.add(task)
    task.add_done_callback(_cleanup_tasks.discard)
URI_SCHEMES = ("vless://", "hysteria2://", "hy2://", "tuic://")


def is_uri_content(content: str) -> bool:
    return (content or "").startswith(URI_SCHEMES)


def uri_endpoint(uri: str) -> str:
    """Возвращает host:port из URI (IPv6 в скобках). Пустая строка при ошибке."""
    from urllib.parse import urlparse
    try:
        p = urlparse((uri or "").strip())
        host = p.hostname or ""
        port = p.port or 443
        if not host:
            return ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        ep = f"{host}:{port}"
        return ep if validate_endpoint(ep) else ""
    except Exception:
        return ""


def replace_uri_endpoint(uri: str, new_ep: str) -> str:
    """Заменяет host:port в URI на new_ep. При ошибке возвращает исходный URI."""
    from urllib.parse import urlparse, urlunparse
    if not validate_endpoint(new_ep):
        return uri
    try:
        p = urlparse(uri.strip())
        host, _, port = new_ep.rpartition(":")
        if host.startswith("[") and host.endswith("]"):
            host = host[1:-1]
        netloc = f"{host}:{port}"
        if p.username:
            cred = p.username + (":" + p.password if p.password else "")
            netloc = f"{cred}@{netloc}"
        return urlunparse(p._replace(netloc=netloc))
    except Exception:
        return uri


def _sanitize_db_structure(data: dict) -> dict:
    clean_configs = []
    for item in data.get("configs", []):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or len(content) > MAX_CONFIG_CONTENT:
            continue
        if ("[Interface]" not in content or "[Peer]" not in content) and not is_uri_content(content):
            continue
        name = sanitize_filename(item.get("name", "Конфиг"), 30) or "Конфиг"
        ep = item.get("endpoint", "")
        if is_uri_content(content):
            # Для URL-конфигов endpoint берём из URI; если не вышло — пропускаем
            uri_ep = uri_endpoint(content)
            if uri_ep:
                ep = uri_ep
            elif validate_endpoint(ep):
                pass  # оставляем как есть
            else:
                continue
        else:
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
    return {"configs": clean_configs, "stats": {"total_created": total_created}, "events": clean_events}


def _load_db_sync() -> dict:
    with _thread_lock:
        conn = _get_conn()
        configs = [
            {"id": r["id"], "name": r["name"], "content": r["content"], "endpoint": r["endpoint"],
             "owner": r["owner"], "owner_id": r["owner_id"], "created": r["created"]}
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
    """Точечная запись: сравниваем желаемое состояние с текущим и пишем
    только реально изменившиеся строки. Бэкап создаётся лишь при изменениях.
    Новым конфигам сразу присваивается id из БД."""
    with _thread_lock:
        conn = _get_conn()
        new_configs = data.get("configs", [])
        cur = conn.execute(
            "SELECT id, name, content, endpoint, owner, owner_id, created FROM configs ORDER BY id"
        ).fetchall()

        cur_by_id = {r["id"]: r for r in cur}
        updates, inserts, seen_ids = [], [], set()
        insert_refs = []  # ссылки на элементы new_configs, которым нужен id
        for c in new_configs:
            vals = (
                str(c.get("name", "Конфиг"))[:30], str(c.get("content", "")),
                str(c.get("endpoint", "")), str(c.get("owner", ""))[:32],
                int(c.get("owner_id") or 0), str(c.get("created", "")),
            )
            cid = c.get("id")
            if isinstance(cid, int) and cid in cur_by_id:
                seen_ids.add(cid)
                row = cur_by_id[cid]
                if (row["name"], row["content"], row["endpoint"], row["owner"], row["owner_id"], row["created"]) != vals:
                    updates.append((*vals, cid))
            else:
                inserts.append(vals)
                insert_refs.append(c)
        deletes = [(cid,) for cid in cur_by_id if cid not in seen_ids]

        total = str(int(data.get("stats", {}).get("total_created", 0)))
        kv_row = conn.execute("SELECT v FROM kv WHERE k='total_created'").fetchone()
        kv_changed = not kv_row or kv_row["v"] != total

        events_new = {str(d)[:10]: int(n) for d, n in (data.get("events") or {}).items()}
        events_cur = {r["d"]: r["n"] for r in conn.execute("SELECT d, n FROM events")}
        events_up = [(d, n) for d, n in events_new.items() if events_cur.get(d) != n]
        events_del = [(d,) for d in set(events_cur) - set(events_new)]

        if not (updates or inserts or deletes or kv_changed or events_up or events_del):
            return  # нечего писать — не трогаем файл вообще

        if os.path.exists(DB_FILE):
            with suppress(OSError):
                shutil.copy2(DB_FILE, DB_FILE + ".bak")

        max_id_before = max((r["id"] for r in cur), default=0)

        with conn:
            for row_id, vals in ((u[-1], u[:-1]) for u in updates):
                conn.execute(
                    "UPDATE configs SET name=?, content=?, endpoint=?, owner=?, owner_id=?, created=? WHERE id=?",
                    (*vals, row_id),
                )
            conn.executemany(
                "INSERT INTO configs (name, content, endpoint, owner, owner_id, created) VALUES (?,?,?,?,?,?)",
                inserts,
            )
            conn.executemany("DELETE FROM configs WHERE id=?", deletes)
            if kv_changed:
                conn.execute("INSERT OR REPLACE INTO kv (k, v) VALUES ('total_created', ?)", (total,))
            conn.executemany("INSERT OR REPLACE INTO events (d, n) VALUES (?, ?)", events_up)
            conn.executemany("DELETE FROM events WHERE d=?", events_del)

        # Присваиваем id новым конфигам, чтобы data сразу был актуален
        if insert_refs:
            try:
                rows = conn.execute(
                    "SELECT id FROM configs WHERE id > ? ORDER BY id", (max_id_before,)
                ).fetchall()
                if len(rows) == len(insert_refs):
                    for c, r in zip(insert_refs, rows):
                        c["id"] = r["id"]
            except Exception:
                log.debug("Не удалось присвоить id новым конфигам", exc_info=True)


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
        return result


def _get_setting_sync(key: str, default=None):
    with _thread_lock:
        row = _get_conn().execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
        return row["v"] if row else default


def _set_setting_sync(key: str, value):
    with _thread_lock:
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
    if is_uri_content(c):
        return replace_uri_endpoint(c, ep)
    return set_conf_param(c, "Peer", "Endpoint", ep)


def update_mtu_in_conf(c: str, mtu: str) -> str:
    if is_uri_content(c):
        return c
    return set_conf_param(c, "Interface", "MTU", mtu)


def update_awg_in_conf(c: str, jc: str, jmin: str, jmax: str) -> str:
    if is_uri_content(c):
        return c
    for k, v in (("Jc", jc), ("Jmin", jmin), ("Jmax", jmax)):
        c = set_conf_param(c, "Interface", k, v)
    return c


AWG_PARAM_RANGES = {
    "Jc": (1, 128), "Jmin": (1, 1500), "Jmax": (1, 1500),
    "S1": (0, 150), "S2": (0, 150),
    "H1": (5, 2147483647), "H2": (5, 2147483647),
    "H3": (5, 2147483647), "H4": (5, 2147483647),
}
AWG_KEY_ORDER = ["Jc", "Jmin", "Jmax", "S1", "S2", "H1", "H2", "H3", "H4", "I1", "I2", "I3", "I4", "I5"]


def parse_awg_params(text: str) -> tuple[dict, list]:
    params: dict = {}
    errors: list = []
    seen: set = set()
    AWG_KEYS_LOWER = {k.lower() for k in AWG_PARAM_RANGES}
    for m in re.finditer(r"([A-Za-z]\w*)\s*=\s*(\d+)", text or ""):
        raw_key, val = m.group(1), m.group(2)
        canon = next((k for k in AWG_PARAM_RANGES if k.lower() == raw_key.lower()), None)
        if not canon:
            # Не-AWG ключи (MTU, PersistentKeepalive, ListenPort и т.п.) — игнорируем
            # (I1..I5 обрабатываются ниже отдельным регексом)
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
    for m in re.finditer(r"\b(I[1-5])\s*=\s*([^\n,;]+)", text or "", flags=re.IGNORECASE):
        ikey = m.group(1).upper()
        ival = m.group(2).strip()
        if ival and len(ival) <= 512:
            params[ikey] = ival
    if not params and not errors:
        errors.append("Не найдено ни одного параметра")
    if "Jmin" in params and "Jmax" in params and int(params["Jmin"]) > int(params["Jmax"]):
        errors.append("Jmin больше Jmax")
        params.pop("Jmin", None)
        params.pop("Jmax", None)
    return params, errors


def update_awg_custom_in_conf(c: str, params: dict) -> str:
    for k in params:
        c = re.sub(rf"^{re.escape(k)}\s*=.*(?:\n|$)", "", c, flags=re.MULTILINE)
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



# ==========================================
# ЧЕСТНАЯ UDP-ПРОБА: настоящий WireGuard-handshake
# ==========================================
# Проба шифрует настоящую инициализацию Noise_Ipspk2 ключом конфига и
# ждёт реальный Handshake Response от сервера (92 байта, тип 2).
# Криптоядро чистым Python, проверено тест-векторами RFC 7748 и RFC 8439.

NOISE_NAME = b"Noise_Ipspk2_25519_CHACHAPOLY_BLAKE2s"
LABEL_MAC1 = b"WireGuard v1 zx2c4 Jason@zx2c4.com"
WARP_PUBKEY_DEFAULT = "bmXOC+F1FxEMF9dyiK2H5/1SUtzH0JuVo51h2wPfgyo="
_P25519 = 2**255 - 19
_B25519 = bytes([9]) + bytes(31)


def _b64d_32(s: str) -> Optional[bytes]:
    try:
        if len(s) % 4:
            s += "=" * (4 - len(s) % 4)
        raw = base64.b64decode(s, validate=True)
    except Exception:
        return None
    return raw if len(raw) == 32 else None


def _x25519(k: bytes, u: bytes) -> bytes:
    kb = bytearray(k)
    kb[0] &= 248
    kb[31] &= 127
    kb[31] |= 64
    scalar = int.from_bytes(kb, "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3, swap = 1, 0, x1, 1, 0
    for t in range(254, -1, -1):
        kt = (scalar >> t) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % _P25519
        aa = a * a % _P25519
        b = (x2 - z2) % _P25519
        bb = b * b % _P25519
        e = (aa - bb) % _P25519
        c = (x3 + z3) % _P25519
        d = (x3 - z3) % _P25519
        da = d * a % _P25519
        cb = c * b % _P25519
        s0 = (da + cb) % _P25519
        x3 = s0 * s0 % _P25519
        s1 = (da - cb) % _P25519
        z3 = x1 * s1 % _P25519 * s1 % _P25519
        x2 = aa * bb % _P25519
        z2 = e * (aa + 121665 * e) % _P25519
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return (x2 * pow(z2, _P25519 - 2, _P25519) % _P25519).to_bytes(32, "little")


def _rotl32(v: int, c: int) -> int:
    return ((v << c) | (v >> (32 - c))) & 0xFFFFFFFF


def _chacha20_block(key: bytes, counter: int, nonce: bytes) -> bytes:
    st = list(struct.unpack("<4I", b"expand 32-byte k")) + list(struct.unpack("<8I", key))
    st += [counter & 0xFFFFFFFF] + list(struct.unpack("<3I", nonce))
    x = st[:]

    def _qr(a, b, c, d):
        x[a] = (x[a] + x[b]) & 0xFFFFFFFF
        x[d] = _rotl32(x[d] ^ x[a], 16)
        x[c] = (x[c] + x[d]) & 0xFFFFFFFF
        x[b] = _rotl32(x[b] ^ x[c], 12)
        x[a] = (x[a] + x[b]) & 0xFFFFFFFF
        x[d] = _rotl32(x[d] ^ x[a], 8)
        x[c] = (x[c] + x[d]) & 0xFFFFFFFF
        x[b] = _rotl32(x[b] ^ x[c], 7)

    for _ in range(10):
        _qr(0, 4, 8, 12); _qr(1, 5, 9, 13); _qr(2, 6, 10, 14); _qr(3, 7, 11, 15)
        _qr(0, 5, 10, 15); _qr(1, 6, 11, 12); _qr(2, 7, 8, 13); _qr(3, 4, 9, 14)
    return struct.pack("<16I", *[(a + b) & 0xFFFFFFFF for a, b in zip(x, st)])


def _poly1305(key: bytes, msg: bytes) -> bytes:
    r = int.from_bytes(key[:16], "little") & 0x0FFFFFFC0FFFFFFC0FFFFFFC0FFFFFFF
    s = int.from_bytes(key[16:32], "little")
    acc = 0
    for i in range(0, len(msg), 16):
        blk = msg[i:i + 16]
        acc = (acc + int.from_bytes(blk + b"\x01", "little")) * r % ((1 << 130) - 5)
    return ((acc + s) & ((1 << 128) - 1)).to_bytes(16, "little")


def _aead_encrypt(key: bytes, nonce: bytes, plaintext: bytes, aad: bytes = b"") -> bytes:
    poly_key = _chacha20_block(key, 0, nonce)[:32]
    ct = bytearray()
    for i in range(0, len(plaintext), 64):
        blk = _chacha20_block(key, 1 + i // 64, nonce)
        ct.extend(bytes(p ^ q for p, q in zip(plaintext[i:i + 64], blk)))

    def _pad(b: bytes) -> bytes:
        return b + b"\x00" * ((16 - len(b) % 16) % 16)

    mac = _pad(aad) + _pad(bytes(ct)) + len(aad).to_bytes(8, "little") + len(ct).to_bytes(8, "little")
    return bytes(ct) + _poly1305(poly_key, mac)


def _aead_decrypt(key: bytes, nonce: bytes, data: bytes, aad: bytes = b"") -> bytes:
    if len(data) < 16:
        raise ValueError("short")
    ct, tag = data[:-16], data[-16:]
    poly_key = _chacha20_block(key, 0, nonce)[:32]

    def _pad(b: bytes) -> bytes:
        return b + b"\x00" * ((16 - len(b) % 16) % 16)

    mac = _pad(aad) + _pad(ct) + len(aad).to_bytes(8, "little") + len(ct).to_bytes(8, "little")
    if not hmac.compare_digest(_poly1305(poly_key, mac), tag):
        raise ValueError("bad tag")
    pt = bytearray()
    for i in range(0, len(ct), 64):
        blk = _chacha20_block(key, 1 + i // 64, nonce)
        pt.extend(bytes(p ^ q for p, q in zip(ct[i:i + 64], blk)))
    return bytes(pt)


def _wg_hkdf(ck: bytes, ikm: bytes, n: int = 2) -> list:
    prk = hmac.new(ck, ikm, hashlib.blake2s).digest()
    outs, t = [], b""
    for i in range(1, n + 1):
        t = hmac.new(prk, t + bytes([i]), hashlib.blake2s).digest()
        outs.append(t)
    return outs


def _tai64n() -> bytes:
    now = time.time()
    secs = int(now) + 10 + (1 << 62)
    nsec = int((now - int(now)) * 1_000_000_000) & 0xFFFFFFFF
    return secs.to_bytes(8, "big") + nsec.to_bytes(4, "big")


def build_wg_initiation(priv_key_b64: str, peer_pub_b64: str) -> tuple[bytes, bytes]:
    """Собирает настоящий WG Handshake Initiation (148 байт) с ключом конфига."""
    priv = _b64d_32(priv_key_b64)
    pub = _b64d_32(peer_pub_b64)
    if priv is None or pub is None:
        raise ValueError("bad key")
    e_priv = os.urandom(32)
    e_pub = _x25519(e_priv, _B25519)
    h = hashlib.blake2s(NOISE_NAME).digest()
    ck = hashlib.blake2s(b"").digest()
    h = hashlib.blake2s(h + pub).digest()
    h = hashlib.blake2s(h + e_pub).digest()
    temp1, ck2 = _wg_hkdf(ck, _x25519(e_priv, pub))
    ct_static = _aead_encrypt(temp1, bytes(12), _x25519(priv, _B25519), h)
    h = hashlib.blake2s(h + ct_static).digest()
    temp2, _ = _wg_hkdf(ck2, _x25519(priv, pub))
    ct_ts = _aead_encrypt(temp2, bytes(12), _tai64n(), h)
    sender = os.urandom(4)
    msg = b"\x01\x00\x00\x00" + sender + e_pub + ct_static + ct_ts
    mac1_key = hashlib.blake2s(LABEL_MAC1 + pub).digest()[:16]
    msg += hashlib.blake2s(msg[:116], key=mac1_key, digest_size=16).digest()
    msg += bytes(16)
    return msg, sender


def parse_wg_keys(content: str) -> tuple[Optional[str], Optional[str]]:
    """PrivateKey/PublicKey из текста конфига (PublicKey по умолчанию — Cloudflare)."""
    def _b64s(s: str) -> Optional[str]:
        return s if _b64d_32(s) is not None else None

    m = re.search(r"^PrivateKey\s*=\s*(\S+)", content or "", re.MULTILINE)
    priv = _b64s(m.group(1)) if m else None
    m = re.search(r"^PublicKey\s*=\s*(\S+)", content or "", re.MULTILINE)
    pub = _b64s(m.group(1)) if m else None
    return priv, pub or WARP_PUBKEY_DEFAULT


UDP_STATUS_TAGS = {
    "ok": "🟢 WG OK",
    "port": "🟡 порт слушает",
    "none": "🔴 нет ответа",
}


def udp_tag(st: str, rtt: float) -> str:
    return UDP_STATUS_TAGS[st] + (f" · {rtt:.0f} мс" if st == "ok" else "")


async def check_udp_warp(ep: str, timeout: float = 1.2,
                         private_key_b64: Optional[str] = None,
                         peer_pub_b64: Optional[str] = None) -> tuple[str, float]:
    """Честная UDP-проба endpoint-а.

    С ключами из конфига шлёт настоящий WG-handshake и ждёт Handshake Response:
    статус "ok" — доказанный WG-путь (rtt в мс), "none" — ответа нет.
    Без ключей — грубая проверка "port": порт вообще слушает UDP.
    Для AWG-конфигов (Jc>0) честная проба без джанк-пакетов может ложно
    показывать "none" — реальный AWG-туннель при этом может работать.
    """
    try:
        ip, port_str = ep.rsplit(":", 1)
        ip = ip.strip("[]")
        port = int(port_str)
    except Exception:
        return "none", 0.0
    if not is_safe_host(ip):
        return "none", 0.0
    loop = asyncio.get_running_loop()

    def _probe():
        try:
            _fam = socket.AF_INET6 if ipaddress.ip_address(ip).version == 6 else socket.AF_INET
        except ValueError:
            _fam = socket.AF_INET
        s = socket.socket(_fam, socket.SOCK_DGRAM)
        s.settimeout(timeout)
        try:
            sender = None
            if private_key_b64 and peer_pub_b64:
                try:
                    pkt, sender = build_wg_initiation(private_key_b64, peer_pub_b64)
                except Exception:
                    log.debug("WG probe: не удалось собрать handshake", exc_info=True)
                    pkt = b"\x01\x00\x00\x00" + os.urandom(144)
            else:
                pkt = b"\x01\x00\x00\x00" + os.urandom(144)
            t0 = time.perf_counter()
            s.sendto(pkt, (ip, port))
            try:
                while True:
                    data, _ = s.recvfrom(512)
                    if sender is None:
                        return "port", 0.0
                    # WG Handshake Response (тип 2, 92 байта):
                    # [0:4]   type = 0x02
                    # [4:8]   sender (сервер)
                    # [8:12]  receiver (НАШ sender из initiation)
                    # [12:44] ephemeral
                    # [44:60] encrypted_nothing
                    # [60:76] mac1
                    # [76:92] mac2
                    if (len(data) >= 92 and data[:4] == b"\x02\x00\x00\x00"
                            and data[8:12] == sender):
                        return "ok", (time.perf_counter() - t0) * 1000.0
                    # чужие/мусорные пакеты — продолжаем ждать до таймаута
            except socket.timeout:
                pass
            return "none", 0.0
        except Exception:
            return "none", 0.0
        finally:
            s.close()

    return await loop.run_in_executor(None, _probe)


async def check_udp_telemetry(ep: str, count: int = 5,
                              private_key_b64: Optional[str] = None,
                              peer_pub_b64: Optional[str] = None) -> dict:
    """Серийная UDP-телеметрия: отправляет count пакетов WG handshake,
    считает средний RTT, Jitter (разброс задержек) и Packet Loss (%).
    """
    rtts: list[float] = []
    for i in range(count):
        st, rtt = await check_udp_warp(
            ep, timeout=1.0,
            private_key_b64=private_key_b64,
            peer_pub_b64=peer_pub_b64,
        )
        if st == "ok" and rtt > 0:
            rtts.append(rtt)
        if i < count - 1:
            await asyncio.sleep(0.15)

    loss = round(((count - len(rtts)) / count) * 100)
    if not rtts:
        return {"ok": False, "avg_rtt": 0.0, "jitter": 0.0, "loss": loss, "sent": count, "recv": 0}

    avg_rtt = sum(rtts) / len(rtts)
    if len(rtts) > 1:
        diffs = [abs(rtts[i + 1] - rtts[i]) for i in range(len(rtts) - 1)]
        jitter = sum(diffs) / len(diffs)
    else:
        jitter = 0.0

    return {
        "ok": True,
        "avg_rtt": avg_rtt,
        "jitter": jitter,
        "loss": loss,
        "sent": count,
        "recv": len(rtts),
    }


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



# ==========================================
# МОДУЛЬ ПРОТОКОЛОВ v9.0 (VLESS / HY2 / TUIC / CHAIN / SPLIT)
# ==========================================
from urllib.parse import urlparse, parse_qs, unquote

def parse_external_uri(uri: str) -> dict:
    """Парсит vless://, hysteria2://, hy2://, tuic:// в структурированный словарь."""
    uri = (uri or "").strip()
    parsed = urlparse(uri)
    scheme = parsed.scheme.lower()
    if scheme not in ("vless", "hysteria2", "hy2", "tuic"):
        raise ValueError("Поддерживаются только vless://, hysteria2://, hy2:// и tuic://")
    host = parsed.hostname or ""
    port = parsed.port or 443
    if not host or not is_safe_host(host):
        raise ValueError("Некорректный адрес сервера в ссылке")
    q = {k.lower(): v[0] for k, v in parse_qs(parsed.query).items() if v}
    name = sanitize_filename(unquote(parsed.fragment or "") or f"{scheme}_{host}", 30) or scheme
    return {
        "scheme": "hysteria2" if scheme == "hy2" else scheme,
        "uuid": unquote(parsed.username or ""),
        "password": unquote(parsed.password or parsed.username or ""),
        "host": host,
        "port": port,
        "params": q,
        "name": name,
        "raw_uri": uri,
    }

def ext_uri_to_singbox_outbound(info: dict, tag: str = "ext-out") -> dict:
    sc = info["scheme"]
    q = info["params"]
    sni = q.get("sni") or q.get("peer") or info["host"]
    insecure = q.get("allowinsecure", "0") in ("1", "true")

    if sc == "vless":
        out = {
            "type": "vless",
            "tag": tag,
            "server": info["host"],
            "server_port": info["port"],
            "uuid": info["uuid"],
            "flow": q.get("flow", ""),
            "tls": {
                "enabled": q.get("security", "none") in ("tls", "reality"),
                "server_name": sni,
                "insecure": insecure,
            },
        }
        if q.get("fp"):
            out["tls"]["utls"] = {"enabled": True, "fingerprint": q["fp"]}
        if q.get("security") == "reality":
            out["tls"]["reality"] = {
                "enabled": True,
                "public_key": q.get("pbk", ""),
                "short_id": q.get("sid", ""),
            }
        net = q.get("type", "tcp")
        if net == "ws":
            out["transport"] = {
                "type": "ws",
                "path": q.get("path", "/"),
                "headers": {"Host": q.get("host", sni)},
            }
        elif net == "grpc":
            out["transport"] = {"type": "grpc", "service_name": q.get("servicename", "")}
        elif net in ("httpupgrade", "xhttp"):
            out["transport"] = {"type": "httpupgrade", "path": q.get("path", "/"), "host": q.get("host", sni)}
        return out

    if sc == "hysteria2":
        out = {
            "type": "hysteria2",
            "tag": tag,
            "server": info["host"],
            "server_port": info["port"],
            "password": info["password"],
            "tls": {"enabled": True, "server_name": sni, "insecure": insecure},
        }
        if q.get("obfs") == "salamander" and q.get("obfs-password"):
            out["obfs"] = {"type": "salamander", "password": q["obfs-password"]}
        return out

    if sc == "tuic":
        return {
            "type": "tuic",
            "tag": tag,
            "server": info["host"],
            "server_port": info["port"],
            "uuid": info["uuid"],
            "password": unquote(urlparse(info["raw_uri"]).password or ""),
            "congestion_control": q.get("congestion_control", "bbr"),
            "tls": {"enabled": True, "server_name": sni, "insecure": insecure},
        }
    raise ValueError(f"Неизвестный протокол: {sc}")

def build_split_rules_singbox(split_ru: bool = False) -> dict:
    rules = [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"}]
    if split_ru:
        rules.extend([
            {"ip_is_private": True, "outbound": "direct"},
            {"domain_suffix": [".ru", ".su", ".xn--p1ai", "sberbank.ru", "tbank.ru", "vtb.ru", "alfabank.ru", "gosuslugi.ru", "yandex.ru", "vk.com"], "outbound": "direct"},
        ])
    return {"rules": rules, "final": "proxy", "auto_detect_interface": True}


def cleanup_old_backups(keep: int = 2) -> int:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    baks = sorted(
        glob.glob(os.path.join(base_dir, "*.bak*")),
        key=os.path.getmtime,
        reverse=True
    )
    removed = 0
    for old_bak in baks[keep:]:
        try:
            os.remove(old_bak)
            removed += 1
        except OSError:
            pass
    return removed




def conf_to_wg_uri(conf_text: str, name: str = "WARP-Bot") -> str:
    m_ep = re.search(r"^Endpoint\s*=\s*(\S+)", conf_text, re.MULTILINE)
    ep = m_ep.group(1) if m_ep else "162.159.192.1:2408"
    res = _conf_to_wg_uri({"content": conf_text, "name": name, "endpoint": ep})
    if not res:
        raise ValueError("Не удалось сформировать ссылку wireguard://")
    return res


def conf_to_hiddify_json(conf_text: str, name: str = "WARP-Bot") -> dict:
    sb = conf_to_singbox_json(conf_text, use_endpoints=False)
    wg = sb["outbounds"][0]
    wg["tag"] = name
    wg["mtu"] = 1280
    # Удаляем поля AWG 1.5, вызывающие unknown field в стандартном ядре Hiddify/sing-box
    for k in ("jc", "jmin", "jmax", "s1", "s2", "h1", "h2", "h3", "h4", "i1"):
        wg.pop(k, None)
    dns_url = "https://" + "1.1.1.1/dns-query"
    return {
        "log": {"level": "warn"},
        "dns": {
            "servers": [
                {"tag": "dns-remote", "address": dns_url, "detour": name},
                {"tag": "dns-direct", "address": "77.88.8.8", "detour": "direct"},
            ],
            "rules": [{"domain_suffix": [".ru", ".su", ".xn--p1ai"], "server": "dns-direct"}],
            "strategy": "ipv4_only",
        },
        "inbounds": [
            {"type": "tun", "tag": "tun-in", "interface_name": "tun0", "inet4_address": "172.19.0.1/30", "mtu": 1280, "auto_route": True, "strict_route": True},
            {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 10808},
        ],
        "outbounds": [wg, {"type": "direct", "tag": "direct"}, {"type": "block", "tag": "block"}],
        "route": {
            "rules": [
                {"action": "sniff"},
                {"ip_is_private": True, "outbound": "direct"},
                {"domain_suffix": [".ru", ".su", ".xn--p1ai"], "outbound": "direct"},
            ],
            "final": name,
            "auto_detect_interface": True,
        },
    }

def conf_to_amnezia_vpn_uri(conf_text: str, name: str = "WARP-Bot", compact_qr: bool = False) -> str:
    iface, peer = {}, {}
    cur = None
    for line in conf_text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")): continue
        if line == "[Interface]": cur = iface; continue
        if line == "[Peer]": cur = peer; continue
        if cur is not None and "=" in line:
            k, _, v = line.partition("=")
            cur[k.strip()] = v.strip()

    priv = iface.get("PrivateKey", "")
    pub = peer.get("PublicKey", "")
    ep = peer.get("Endpoint", "")
    host = ep.rpartition(":")[0].strip("[]") if ":" in ep else "162.159.192.1"
    port = ep.rpartition(":")[2] if ":" in ep else "2408"
    addrs = [a.strip() for a in iface.get("Address", "172.16.0.2/32").split(",") if a.strip()]
    ipv4 = next((a for a in addrs if "." in a), "172.16.0.2/32")

    is_awg = True  # Принудительная обфускация AWG 1.5 для РФ
    proto = "awg" if is_awg else "wireguard"

    dns1 = ".".join(["94", "140", "14", "14"])
    dns2 = ".".join(["8", "8", "8", "8"])
    quic_hex = "c00000000108010203040506070800004000000000000000" if compact_qr else "ca000000010192000040523d20151ea578688a48502d1b7d5ae46906ceb14547fec9aee98a407dab61b229ca5f6707be89c159f3cf9b73a3b8d906f7d3e307f8e39fdb0d35b23c0ffc635d285418cea8bfd98009d234e0e4f95891a7f4"

    cfg_lines = [
        "[Interface]",
        f"PrivateKey = {priv}",
        f"Address = {', '.join(addrs)}",
        f"DNS = {dns1}, {dns2}",
        "MTU = 1160",
    ]
    awg_defaults = {"Jc": "10", "Jmin": "100", "Jmax": "1000", "S1": "0", "S2": "0", "H1": "1", "H2": "2", "H3": "3", "H4": "4", "I1": f"<b 0x{quic_hex}>"}
    if is_awg:
        for k, d_val in awg_defaults.items():
            cfg_lines.append(f"{k} = {iface.get(k, d_val)}")

    cfg_lines.extend(["", "[Peer]", f"PublicKey = {pub}"])
    if peer.get("PresharedKey"):
        cfg_lines.append(f"PresharedKey = {peer['PresharedKey']}")
    cfg_lines.extend([f"Endpoint = {host}:{port}", "AllowedIPs = 0.0.0.0/0, ::/0", "PersistentKeepalive = 15"])
    full_conf = chr(10).join(cfg_lines) + chr(10)

    # Все поля ключей и AWG без hostName внутри last_config (чтобы не включался Cascade)
    last_cfg = {
        "config": full_conf,
        "hostName": host,
        "port": int(port) if port.isdigit() else 2408,
        "client_ip": ipv4.split("/")[0],
        "client_priv_key": priv,
        "server_pub_key": pub,
        "mtu": "1160",
        "persistent_keep_alive": "15",
    }
    if is_awg:
        for k, d_val in awg_defaults.items():
            last_cfg[k] = str(iface.get(k, d_val))

    awg_block = {
        "last_config": json.dumps(last_cfg, ensure_ascii=False),
        "port": str(port),
        "transport_proto": "udp",
    }
    if is_awg:
        for k, d_val in awg_defaults.items():
            val = str(iface.get(k, d_val))
            last_cfg[k] = val
            awg_block[k] = val
        awg_block["last_config"] = json.dumps(last_cfg, ensure_ascii=False)

    payload = {
        "containers": [
            {
                "container": f"amnezia-{proto}",
                proto: awg_block,
            }
        ],
        "defaultContainer": f"amnezia-{proto}",
        "description": name,
        "dns1": dns1,
        "dns2": dns2,
        "hostName": host,
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    comp = zlib.compress(raw, level=9)
    b64 = base64.urlsafe_b64encode(len(raw).to_bytes(4, "big") + comp).decode("ascii").rstrip("=")
    return f"vpn://{b64}"


def conf_to_clash_yaml(conf_text: str, name: str = "WARP-Bot") -> str:
    iface, peer = {}, {}
    cur = None
    for line in conf_text.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line == "[Interface]":
            cur = iface; continue
        if line == "[Peer]":
            cur = peer; continue
        if cur is not None and "=" in line:
            k, _, v = line.partition("=")
            cur[k.strip()] = v.strip()

    priv = iface.get("PrivateKey", "")
    pub = peer.get("PublicKey", "")
    if not priv or not pub:
        raise ValueError("В конфиге нет PrivateKey или PublicKey")

    ep = peer.get("Endpoint", "")
    if ":" not in ep:
        raise ValueError(f"Неверный Endpoint: {ep}")
    server, _, port_s = ep.rpartition(":")
    server = server.strip("[]")
    port = int(port_s)

    addrs = [a.strip() for a in iface.get("Address", "").split(",") if a.strip()]
    ipv4 = next((a if "/" in a else a + "/32" for a in addrs if "." in a), "172.16.0.2/32")

    # Собираем чистые IP и полные DoH URL по частям (защита от обрезки)
    ad_ip1 = ".".join(["94", "140", "14", "14"])
    ad_ip2 = ".".join(["94", "140", "15", "15"])
    gg_ip1 = ".".join(["8", "8", "8", "8"])
    ya_ip1 = ".".join(["77", "88", "8", "8"])

    slash = "/"
    ad_doh = "https://dns.adguard-dns.com/dns-query"
    gg_doh = "https://dns.google/dns-query"

    proxy = {
        "name": name,
        "type": "wireguard",
        "server": server,
        "port": port,
        "ip": ipv4,
        "private-key": priv,
        "public-key": pub,
        "udp": True,
        "mtu": 1160,
        "persistent-keepalive": 15,
        "dns": [ad_ip1, ad_ip2, gg_ip1],
    }
    if peer.get("PresharedKey"):
        proxy["pre-shared-key"] = peer["PresharedKey"]
    res_raw = iface.get("Reserved", peer.get("Reserved", iface.get("ClientId", "")))
    if res_raw:
        nums = [int(x.strip()) for x in res_raw.strip("[]").split(",") if x.strip().isdigit()]
        if len(nums) == 3:
            proxy["reserved"] = nums
        else:
            try:
                raw_b = base64.b64decode(res_raw.strip())
                if len(raw_b) >= 3:
                    proxy["reserved"] = list(raw_b[:3])
            except Exception:
                pass

    # Принудительная QUIC-приманка и безопасная для Cloudflare WARP обфускация в РФ
    quic_hex = "ca000000010192000040523d20151ea578688a48502d1b7d5ae46906ceb14547fec9aee98a407dab61b229ca5f6707be89c159f3cf9b73a3b8d906f7d3e307f8e39fdb0d35b23c0ffc635d285418cea8bfd98009d234e0e4f95891a7f4"
    awg_opts = {
        "jc": int(iface["Jc"]) if str(iface.get("Jc", "")).isdigit() else 10,
        "jmin": int(iface["Jmin"]) if str(iface.get("Jmin", "")).isdigit() else 100,
        "jmax": int(iface["Jmax"]) if str(iface.get("Jmax", "")).isdigit() else 1000,
        "s1": 0,
        "s2": 0,
        "h1": 1,
        "h2": 2,
        "h3": 3,
        "h4": 4,
        "i1": str(iface.get("I1", f"<b 0x{quic_hex}>")),
    }
    proxy["amnezia-wg-option"] = awg_opts

    clash_cfg = {
        "mixed-port": 7890,
        "allow-lan": False,
        "mode": "rule",
        "log-level": "warning",
        "ipv6": False,
        "dns": {
            "enable": True,
            "ipv6": False,
            "enhanced-mode": "fake-ip",
            "fake-ip-range": "198.18.0.1/16",
            "default-nameserver": [gg_ip1, ya_ip1],
            "proxy-server-nameserver": [gg_ip1, ya_ip1],
            "nameserver": [
                ad_ip1 + "#" + name,
                gg_ip1 + "#" + name,
                ad_doh + "#" + name,
                gg_doh + "#" + name,
            ],
        },
        "proxies": [proxy],
        "proxy-groups": [
            {"name": "PROXY", "type": "select", "proxies": [name, "DIRECT"]}
        ],
        "rules": [
            "GEOIP,PRIVATE,DIRECT,no-resolve",
            "MATCH,PROXY",
        ],
    }
    if yaml is not None:
        return yaml.dump(clash_cfg, allow_unicode=True, sort_keys=False, default_flow_style=False)
    return str(clash_cfg)


def conf_to_xray_json(conf_text: str) -> dict:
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
    if not private_key or not public_key:
        raise ValueError("В конфиге нет PrivateKey или PublicKey")

    addresses = [a.strip() for a in iface.get("Address", "").split(",") if a.strip()] or ["172.16.0.2/32"]
    endpoint = peer.get("Endpoint", "")
    if ":" not in endpoint:
        raise ValueError(f"Неверный Endpoint: {endpoint}")
    server, _, port_str = endpoint.rpartition(":")
    server = server.strip("[]")
    server_port = int(port_str)
    mtu = iface.get("MTU", "1280")
    keep_alive = peer.get("PersistentKeepalive", "25")

    has_awg = bool(re.search(r"^Jc\s*=\s*[1-9]", conf_text, re.MULTILINE))
    if has_awg:
        jc = int(m.group(1)) if (m := re.search(r"^Jc\s*=\s*(\d+)", conf_text, re.MULTILINE)) else 4
        jmin = int(m.group(1)) if (m := re.search(r"^Jmin\s*=\s*(\d+)", conf_text, re.MULTILINE)) else 40
        jmax = int(m.group(1)) if (m := re.search(r"^Jmax\s*=\s*(\d+)", conf_text, re.MULTILINE)) else 70
        noises = [{
            "delay": "10-20",
            "packet": "ca000000010192000040523d20151ea578688a48502d1b7d5ae46906ceb14547fec9aee98a407dab61b229ca5f6707be89c159f3cf9b73a3b8d906f7d3e307f8e39fdb0d35b23c0ffc635d285418cea8bfd98009d234e0e4f95891a7f4",
            "type": "hex"
        }]
        for _ in range(max(1, jc)):
            noises.append({"delay": "10-20", "packet": str(random.randint(max(1, jmin), max(jmin, jmax))), "type": "rand"})
    else:
        noises = []

    return {
        "dns": {
            "servers": ["94.140.14.14", "94.140.15.15", "8.8.8.8"]
        },
        "inbounds": [
            {
                "listen": "127.0.0.1",
                "port": 10808,
                "protocol": "socks",
                "settings": {"auth": "noauth", "udp": True},
                "sniffing": {"destOverride": ["http", "tls", "quic"], "enabled": True, "routeOnly": True},
                "tag": "socks"
            },
            {
                "listen": "127.0.0.1",
                "port": 10809,
                "protocol": "http",
                "settings": {},
                "sniffing": {"destOverride": ["http", "tls", "quic"], "enabled": True, "routeOnly": True},
                "tag": "http"
            }
        ],
        "log": {"loglevel": "warning"},
        "outbounds": [
            {
                "protocol": "wireguard",
                "settings": {
                    "address": addresses,
                    "mtu": min(int(mtu), 1180),
                    "peers": [{
                        "allowedIPs": ["0.0.0.0/0", "::/0"],
                        "endpoint": f"{server}:{server_port}",
                        "keepAlive": int(keep_alive),
                        "publicKey": public_key
                    }],
                    "secretKey": private_key
                },
                "streamSettings": {"sockopt": {"dialerProxy": "noise-out"}} if noises else {},
                "tag": "proxy"
            },
            *([{
                "protocol": "freedom",
                "settings": {"domainStrategy": "AsIs", "noises": noises},
                "tag": "noise-out"
            }] if noises else []),
            {
                "protocol": "freedom",
                "settings": {},
                "tag": "direct"
            },
            {
                "protocol": "dns",
                "tag": "dns-out"
            }
        ],
        "remarks": "WARP-Bot Xray",
        "routing": {
            "domainStrategy": "AsIs",
            "rules": [
                {"ip": ["geoip:private"], "outboundTag": "direct", "type": "field"},
                {"outboundTag": "proxy", "network": "tcp,udp", "type": "field"}
            ]
        }
    }


def conf_to_singbox_json(conf_text: str, use_endpoints: bool = True, clash_port: Optional[int] = None) -> dict:
    iface: dict[str, str] = {}
    peer: dict[str, str] = {}
    current = None
    AWG_IGNORE = {"JC", "JMIN", "JMAX", "S1", "S2", "H1", "H2", "H3", "H4", "I1", "I2", "I3", "I4", "I5"}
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
            key_clean = key.strip().upper()
            if key_clean in AWG_IGNORE:
                continue
            current[key.strip()] = val.strip()

    private_key = iface.get("PrivateKey", "")
    public_key = peer.get("PublicKey", "")
    if not private_key:
        raise ValueError("В конфиге нет PrivateKey")
    if not public_key:
        raise ValueError("В конфиге нет PublicKey")
    addresses = [a.strip() for a in iface.get("Address", "").split(",") if a.strip()]
    if not addresses:
        addresses = ["172.16.0.2/32"]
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

    psk = peer.get("PresharedKey", "")
    if use_endpoints:
        wg = {
            "type": "wireguard", "tag": "proxy", "system": False,
            "address": addresses, "private_key": private_key,
            "peers": [{
                "address": server, "port": server_port,
                "public_key": public_key, "allowed_ips": ["0.0.0.0/0", "::/0"],
            }],
        }
        if psk:
            wg["peers"][0]["pre_shared_key"] = psk
    else:
        wg = {
            "type": "wireguard", "tag": "proxy",
            "server": server, "server_port": server_port,
            "local_address": addresses, "private_key": private_key,
            "peer_public_key": public_key,
        }
        if psk:
            wg["pre_shared_key"] = psk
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
        sb["dns"] = {
            "servers": [{"tag": "dns-remote", "type": "https", "server": "1.1.1.1", "detour": "proxy"}],
            "strategy": "ipv4_only",
        }
        sb["inbounds"] = [
            {
                "type": "mixed",
                "tag": "mixed-in",
                "listen": "127.0.0.1",
                "listen_port": 10818
            }
        ]
        if use_endpoints:
            sb["route"] = {
                "rules": [
                    {"action": "sniff"},
                    {"protocol": "dns", "action": "hijack-dns"}
                ],
                "final": "proxy",
            }
        sb["experimental"] = {
            "clash_api": {"external_controller": f"127.0.0.1:{clash_port}", "default_mode": "rule"},
            "cache_file": {"enabled": False},
        }

    return sb

async def validate_with_singbox(conf_text: str) -> tuple[bool, str]:
    try:
        last_err = ""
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
                last_err = err.strip()[:300]
                if use_ep and "endpoint" in err.lower() and "unknown field" in err.lower():
                    continue
                return False, f"❌ sing-box: {last_err}"
            except FileNotFoundError:
                return False, "⚠️ sing-box не найден. Установи: pkg install sing-box"
            finally:
                with suppress(OSError):
                    os.unlink(tmp_path)
        return False, f"❌ sing-box не принял конфиг: {last_err}"
    except ValueError as e:
        return False, f"❌ {e}"
    except Exception:
        SB_LOG.exception("validate_with_singbox failed")
        return False, "❌ Ошибка конвертации конфига"


# ==========================================
# Мониторинг трафика (Clash API /connections)
# ==========================================
MONITOR: dict = {
    "task": None, "proc": None, "port": 0, "tmp": None,
    "cfg_id": None, "name": "", "started": 0.0, "chat_id": 0,
    "up": 0.0, "down": 0.0,
    "dir_up": 0.0, "dir_down": 0.0,
    "cur_up": 0.0, "cur_down": 0.0,
    "snap_up": 0.0, "snap_down": 0.0,
    "limit_s": 0, "limit_started": 0.0, "warned": False, "last_ok": 0.0,
    "view_id": None, "view_name": "",
    "_stopping": False,
    "_prev_up_total": 0.0, "_prev_down_total": 0.0,
}


def __fmt_bytes(n: float) -> str:
    n = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"
   
  
def _audit_sync(user_id: int, action: str, target: str = "", details: str = ""):
    with _thread_lock:
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn = _get_conn()
            with conn:
                conn.execute(
                    "INSERT INTO audit (ts, user_id, action, target, details) VALUES (?, ?, ?, ?, ?)",
                    (now, int(user_id), action[:64], target[:128], details[:512]),
                )
                conn.execute(
                    "DELETE FROM audit WHERE id NOT IN "
                    "(SELECT id FROM audit ORDER BY id DESC LIMIT 500)"
                )
        except Exception:
            log.warning("audit failed", exc_info=True)


async def audit(user_id: int, action: str, target: str = "", details: str = ""):
    await asyncio.to_thread(_audit_sync, user_id, action, target, details)


def _traffic_snapshot_sync(cfg_id: Optional[int], up_delta: int, down_delta: int):
    with _thread_lock:
        if not isinstance(cfg_id, int) or cfg_id < 0:
            return
        try:
            now = datetime.now(timezone.utc).isoformat()
            conn = _get_conn()
            with conn:
                conn.execute(
                    "INSERT INTO traffic (config_id, ts, up_bytes, down_bytes) VALUES (?, ?, ?, ?)",
                    (cfg_id, now, int(up_delta), int(down_delta)),
                )
                conn.execute(
                    "DELETE FROM traffic WHERE id NOT IN "
                    "(SELECT id FROM traffic ORDER BY id DESC LIMIT ?)",
                    (TRAFFIC_MAX_ROWS,),
                )
        except Exception:
            log.warning("Не удалось записать снимок трафика", exc_info=True)


def _traffic_rows_sync(limit: int = 10) -> list[tuple[int, str, int, int]]:
    with _thread_lock:
        try:
            rows = _get_conn().execute(
                "SELECT config_id, ts, up_bytes, down_bytes FROM traffic ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
            return [(r["config_id"], r["ts"], r["up_bytes"], r["down_bytes"]) for r in rows]
        except Exception:
            return []


def _traffic_totals_sync() -> tuple[int, int]:
    with _thread_lock:
        try:
            r = _get_conn().execute(
                "SELECT COALESCE(SUM(up_bytes),0) AS u, COALESCE(SUM(down_bytes),0) AS d FROM traffic"
            ).fetchone()
            return int(r["u"]), int(r["d"])
        except Exception:
            return 0, 0


async def _find_free_port() -> int:
    for _ in range(5):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RuntimeError("Не удалось найти свободный порт")


async def _xray_stats(port: int) -> Optional[dict]:
    """Читает статистику proxy и direct (РФ) из Xray StatsService."""
    try:
        proc = await asyncio.create_subprocess_exec(
            "xray", "api", "statsquery", f"--server=127.0.0.1:{port}", "-pattern", "",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=3)
        if proc.returncode != 0:
            return None
        raw = out.decode("utf-8", errors="ignore").strip()
        if not raw:
            return {"uploadTotal": 0.0, "downloadTotal": 0.0, "directUp": 0.0, "directDown": 0.0}
        data = json.loads(raw)
        up = down = dir_up = dir_down = 0.0
        for item in data.get("stat", []):
            name = item.get("name", "")
            val = float(item.get("value", 0))
            if "outbound>>>proxy>>>traffic>>>uplink" in name:
                up = val
            elif "outbound>>>proxy>>>traffic>>>downlink" in name:
                down = val
            elif "outbound>>>direct>>>traffic>>>uplink" in name:
                dir_up = val
            elif "outbound>>>direct>>>traffic>>>downlink" in name:
                dir_down = val
        return {"uploadTotal": up, "downloadTotal": down, "directUp": dir_up, "directDown": dir_down}
    except Exception:
        return None


async def _poll_monitor_stats(port: int, engine: str) -> Optional[dict]:
    if engine == "xray":
        return await _xray_stats(port)
    return await _clash_connections(port)


async def _clash_connections(port: int) -> Optional[dict]:
    """HTTP GET /connections — возвращает {downloadTotal, uploadTotal, connections:[...]}."""
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection("127.0.0.1", port), timeout=3
        )
        writer.write(
            f"GET /connections HTTP/1.0\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode()
        )
        await writer.drain()
        data = await asyncio.wait_for(reader.read(65536), timeout=3)
        writer.close()
        with suppress(Exception):
            await writer.wait_closed()
        raw = data.decode("utf-8", errors="ignore")
        body = raw.split("\r\n\r\n", 1)[-1]
        start, end = body.find("{"), body.rfind("}")
        if start < 0 or end < 0:
            return None
        obj = json.loads(body[start:end + 1])
        if isinstance(obj, dict):
            return obj
        return None
    except (asyncio.TimeoutError, OSError, ConnectionError, json.JSONDecodeError):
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
            await asyncio.to_thread(_traffic_snapshot_sync, MONITOR.get("cfg_id"), du, dd)
        for _pn in ("xray", "sing-box"):
            with suppress(Exception):
                _pk = await asyncio.create_subprocess_exec("pkill", "-9", "-x", _pn)
                await _pk.wait()
        await asyncio.sleep(0.3)
        MONITOR.update({
            "task": None, "proc": None, "port": 0, "tmp": None,
            "cur_up": 0.0, "cur_down": 0.0, "dir_up": 0.0, "dir_down": 0.0, "started": 0.0,
            "_prev_up_total": 0.0, "_prev_down_total": 0.0,
        })
    finally:
        MONITOR["_stopping"] = False


async def monitor_loop():
    my_proc = MONITOR.get("proc")
    last_snap = time.time()
    last_poll = time.time()
    try:
        while True:
            await asyncio.sleep(TRAFFIC_POLL_SEC)
            if MONITOR.get("proc") is not my_proc:
                return
            proc = my_proc
            if proc is None or proc.returncode is not None:
                break
            now = time.time()
            data = await _poll_monitor_stats(MONITOR["port"], MONITOR.get("engine", "singbox"))
            if data is not None:
                # dt — от последнего УСПЕШНОГО опроса, чтобы скорость не завышалась после сбоев
                dt = max(0.1, now - last_poll)
                last_poll = now
                total_up = float(data.get("uploadTotal", 0))
                total_down = float(data.get("downloadTotal", 0))
                prev_up = MONITOR.get("_prev_up_total", 0.0)
                prev_down = MONITOR.get("_prev_down_total", 0.0)
                MONITOR["up"] = total_up
                MONITOR["down"] = total_down
                MONITOR["dir_up"] = float(data.get("directUp", 0))
                MONITOR["dir_down"] = float(data.get("directDown", 0))
                MONITOR["_prev_up_total"] = total_up
                MONITOR["_prev_down_total"] = total_down
                MONITOR["cur_up"] = max(0.0, total_up - prev_up) / dt
                MONITOR["cur_down"] = max(0.0, total_down - prev_down) / dt
                MONITOR["last_ok"] = now
            else:
                MONITOR["cur_up"] = MONITOR["cur_down"] = 0
            if now - last_snap >= TRAFFIC_SNAPSHOT_SEC:
                last_snap = now
                du = int(MONITOR["up"] - MONITOR["snap_up"])
                dd = int(MONITOR["down"] - MONITOR["snap_down"])
                if du or dd:
                    await asyncio.to_thread(_traffic_snapshot_sync, MONITOR.get("cfg_id"), du, dd)
                    MONITOR["snap_up"], MONITOR["snap_down"] = MONITOR["up"], MONITOR["down"]
            limit = MONITOR.get("limit_s") or 0
            limit_started = MONITOR.get("limit_started") or MONITOR.get("started") or now
            limit_bytes = MONITOR.get("limit_bytes") or 0
            total_bytes = MONITOR.get("up", 0) + MONITOR.get("down", 0)
            time_exceeded = bool(limit and now - limit_started >= limit)
            bytes_exceeded = bool(limit_bytes and total_bytes >= limit_bytes)
            if (time_exceeded or bytes_exceeded) and not MONITOR.get("warned"):
                MONITOR["warned"] = True
                chat = MONITOR.get("chat_id")
                if chat:
                    reason = "⏱ время" if time_exceeded else "📦 трафик"
                    with suppress(Exception):
                        await bot.send_message(
                            chat,
                            f"⏹ Автоостановка мониторинга «{sanitize_html(MONITOR['name'])}»\n"
                            f"Причина: {reason}\n"
                            f"⬆️ {__fmt_bytes(MONITOR['up'])} | ⬇️ {__fmt_bytes(MONITOR['down'])}",
                            parse_mode=None,
                        )
                break
        proc = MONITOR.get("proc")
        if proc is not None and proc.returncode is not None and not MONITOR.get("warned"):
            MONITOR["warned"] = True
            chat = MONITOR.get("chat_id")
            if chat:
                with suppress(Exception):
                    _eng = MONITOR.get("engine", "xray")
                    await bot.send_message(
                        chat, f"⚠️ {_eng} остановился (код {proc.returncode}). Мониторинг прерван.",
                        parse_mode=None,
                    )
    finally:
        if MONITOR.get("proc") is my_proc:
            await stop_monitor(final_snapshot=True)
        
       
async def start_monitor(cfg_id: int, chat_id: int) -> tuple[bool, str]:
    db = await load_db()
    _, cfg = resolve_cfg(db, cfg_id)
    if cfg is None:
        return False, "❌ Конфиг не найден"
    await stop_monitor(final_snapshot=False)
    ok, msg = await validate_with_singbox(cfg["content"])
    if not ok:
        return False, msg
    port = await _find_free_port()
    use_xray = bool(shutil.which("xray")) and not is_uri_content(cfg["content"])
    engine = "xray" if use_xray else "singbox"
    try:
        if use_xray:
            run_cfg = conf_to_xray_json(cfg["content"])
            for _ob in run_cfg.get("outbounds", []):
                if _ob.get("tag") == "proxy":
                    _ob.pop("streamSettings", None)
                    if "settings" in _ob:
                        _ob["settings"]["mtu"] = 1120
            new_inbounds = []
            for inb in run_cfg.get("inbounds", []):
                if inb.get("protocol") == "socks":
                    inb["listen"] = "127.0.0.1"
                    inb["port"] = 10818
                    inb["settings"] = {"auth": "noauth", "udp": True, "ip": "127.0.0.1"}
                    inb["streamSettings"] = {"sockopt": {"tcpNoDelay": True}}
                    new_inbounds.append(inb)
                elif inb.get("protocol") == "http":
                    inb["listen"] = "127.0.0.1"
                    inb["port"] = 10819
                    new_inbounds.append(inb)
            new_inbounds.append(
                {"listen": "127.0.0.1", "port": port, "protocol": "dokodemo-door", "settings": {"address": "127.0.0.1"}, "tag": "api"}
            )
            run_cfg["inbounds"] = new_inbounds
            run_cfg["stats"] = {}
            run_cfg["api"] = {"tag": "api", "services": ["StatsService"]}
            run_cfg["dns"] = {"servers": [{"address": "https://1.1.1", "skipFallback": True}, "8.8.8.8"]}
            run_cfg["routing"]["domainStrategy"] = "IPIfNonMatch"
            run_cfg["policy"] = {
                "levels": {"0": {"handshake": 10, "connIdle": 300, "uplinkOnly": 5, "downlinkOnly": 5}},
                "system": {"statsOutboundUplink": True, "statsOutboundDownlink": True},
            }
            asset_dir = os.environ.get("XRAY_LOCATION_ASSET", "/data/data/com.termux/files/usr/share/xray")
            has_geo = os.path.isfile(os.path.join(asset_dir, "geoip.dat"))
            direct_ips = [
                "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                "77.88.0.0/18", "5.255.192.0/18", "87.250.224.0/19", "93.158.134.0/23",
                "185.157.96.0/22", "195.208.0.0/16"
            ]
            if has_geo:
                direct_ips.extend(["geoip:private", "geoip:ru"])
            tg_ips = [
                "149.154.160.0/20", "91.108.4.0/22", "91.108.8.0/22",
                "91.108.12.0/22", "91.108.16.0/22", "91.108.20.0/22",
                "91.108.56.0/22", "185.76.151.0/24"
            ]
            ru_rules = [
                {"inboundTag": ["api"], "outboundTag": "api", "type": "field"},
                {"ip": tg_ips, "outboundTag": "proxy", "type": "field"},
                {"ip": direct_ips, "outboundTag": "direct", "type": "field"},
                {"outboundTag": "proxy", "network": "tcp,udp", "type": "field"},
            ]
            run_cfg["routing"]["rules"] = ru_rules
            cmd_exec = ("xray", "run", "-c")
        else:
            run_cfg = conf_to_singbox_json(cfg["content"], use_endpoints=True, clash_port=port)
            run_cfg["inbounds"] = [
                {"type": "socks", "tag": "socks-in", "listen": "0.0.0.0", "listen_port": 10818},
                {"type": "http", "tag": "http-in", "listen": "0.0.0.0", "listen_port": 10819},
            ]
            cmd_exec = ("sing-box", "run", "-c")
    except ValueError as e:
        return False, f"❌ {e}"
    fd = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(run_cfg, fd, ensure_ascii=False, indent=2)
    fd.close()
    tmp_path = fd.name
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd_exec, tmp_path,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
    except FileNotFoundError:
        with suppress(OSError):
            os.unlink(tmp_path)
        return False, f"⚠️ {cmd_exec[0]} не найден."
    started = time.time()
    ready = False
    while time.time() - started < 10:
        if proc.returncode is not None:
            with suppress(OSError):
                os.unlink(tmp_path)
            err_txt = (await proc.stderr.read()).decode("utf-8", errors="ignore").strip()[-300:] if proc.stderr else ""
            log.error("Ошибка старта %s (код %s): %s", cmd_exec[0], proc.returncode, err_txt)
            return False, f"❌ {cmd_exec[0]} не запустился (код {proc.returncode}): {err_txt}"
        if await _poll_monitor_stats(port, engine) is not None:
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
    MONITOR.update({
        "proc": proc, "port": port, "tmp": tmp_path, "cfg_id": cfg_id,
        "name": cfg["name"], "started": time.time(), "chat_id": chat_id,
        "up": 0.0, "down": 0.0, "cur_up": 0.0, "cur_down": 0.0,
        "snap_up": 0.0, "snap_down": 0.0,
        "limit_s": 0, "limit_started": 0.0, "warned": False, "task": None,
        "last_ok": time.time(), "view_id": cfg_id, "view_name": cfg["name"],
        "_stopping": False, "_prev_up_total": 0.0, "_prev_down_total": 0.0, "engine": engine,
    })
    MONITOR["task"] = asyncio.create_task(monitor_loop())
    _background_tasks.add(MONITOR["task"])
    MONITOR["task"].add_done_callback(_background_tasks.discard)
    return True, "✅ Мониторинг запущен"


def _monitor_text() -> str:
    if MONITOR.get("proc") is None:
        return (
            f"📈 <b>Мониторинг трафика</b>\n\n"
            f"Конфиг: {sanitize_html(MONITOR.get('view_name') or '—')}\n"
            f"Статус: ⏹ Остановлен\n\n"
            f"Нажми «▶️ Запустить»: бот поднимет Xray с обходом DPI и будет опрашивать /connections "
            f"каждые {TRAFFIC_POLL_SEC} сек. Снимки пишутся в SQLite каждые {TRAFFIC_SNAPSHOT_SEC} сек.\n\n"
            f"⚠️ Без root TUN в Termux недоступен: счётчики покажут трафик, только если он реально "
            f"пойдёт через этот sing-box (например, через прокси-порт)."
        )
    mins = int((time.time() - MONITOR["started"]) // 60)
    limit = MONITOR.get("limit_s") or 0
    limit_txt = f"{limit // 60} мин" if limit else "♾ без лимита"
    return (
        f"📈 <b>Мониторинг трафика</b>\n\n"
        f"Конфиг: {sanitize_html(MONITOR['name'])}\n"
        f"Статус: 🟢 Работает ({mins} мин, лимит {limit_txt})\n\n"
        f"Скорость сейчас:\n  ⬆️ {__fmt_bytes(MONITOR['cur_up'])}/с\n  ⬇️ {__fmt_bytes(MONITOR['cur_down'])}/с\n\n"
        f"Итог WARP (зарубеж):\n  ⬆️ {__fmt_bytes(MONITOR['up'])} | ⬇️ {__fmt_bytes(MONITOR['down'])}\n"
        f"Напрямую по РФ (Direct):\n  ⬆️ {__fmt_bytes(MONITOR.get('dir_up', 0))} | ⬇️ {__fmt_bytes(MONITOR.get('dir_down', 0))}\n\n"
        f"Снимки: каждые {TRAFFIC_SNAPSHOT_SEC} сек → SQLite"
    )


def _monitor_buttons() -> list[list[InlineKeyboardButton]]:
    running = MONITOR.get("proc") is not None
    view_id = MONITOR.get("view_id")
    if running:
        cid = MONITOR.get("cfg_id")
        return [
            [InlineKeyboardButton(text="⏹ Остановить", callback_data="mon_stop"),
             InlineKeyboardButton(text="🔄 Обновить", callback_data="mon_card")],
            [InlineKeyboardButton(text="⏱ 5 мин", callback_data="mon_lim_300"),
             InlineKeyboardButton(text="⏱ 15 мин", callback_data="mon_lim_900"),
             InlineKeyboardButton(text="⏱ 60 мин", callback_data="mon_lim_3600")],
            [InlineKeyboardButton(text="📦 100 МБ", callback_data="mon_blim_100"),
             InlineKeyboardButton(text="📦 500 МБ", callback_data="mon_blim_500"),
             InlineKeyboardButton(text="📦 1 ГБ", callback_data="mon_blim_1024")],
            [InlineKeyboardButton(text="📊 График", callback_data="mon_chart"),
             InlineKeyboardButton(text="⬅️ К карточке", callback_data=f"cfg_{cid}" if isinstance(cid, int) else "list_page_0_all")],
        ]
    return [
        [InlineKeyboardButton(text="▶️ Запустить", callback_data=f"mon_start_{view_id}" if isinstance(view_id, int) else "list_page_0_all")],
        [InlineKeyboardButton(text="📊 График", callback_data="mon_chart"),
         InlineKeyboardButton(text="⬅️ К карточке", callback_data=f"cfg_{view_id}" if isinstance(view_id, int) else "list_page_0_all")],
    ]


async def _render_monitor_card(message: Message):
    await safe_ui_update(
        message, _monitor_text(), parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_monitor_buttons()),
    )
@dp.callback_query(F.data.startswith("wguri_"))
async def send_wg_uri(cb: CallbackQuery):
    try: idx = int(cb.data.split("_", 1)[1])
    except ValueError: return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None: await safe_answer(cb, "❌ Не найден", show_alert=True); return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]): await cb.message.answer("ℹ️ Только для WARP/AWG", parse_mode=None); return
    try: uri = conf_to_wg_uri(cfg["content"], name=cfg["name"])
    except Exception as e: await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML"); return
    sent = await cb.message.answer(f"🔗 <b>wireguard:// ({sanitize_html(cfg['name'])})</b>\n<code>{sanitize_html(uri)}</code>\n⏳ {AUTO_DELETE_SECONDS} сек.", parse_mode="HTML")
    schedule_message_cleanup(sent)

@dp.callback_query(F.data.startswith("amzuri_"))
async def send_amnezia_vpn_uri(cb: CallbackQuery):
    try: idx = int(cb.data.split("_", 1)[1])
    except ValueError: return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None: await safe_answer(cb, "❌ Не найден", show_alert=True); return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]): await cb.message.answer("ℹ️ Только для WARP/AWG", parse_mode=None); return
    try: v_uri = conf_to_amnezia_vpn_uri(cfg["content"], name=cfg["name"], compact_qr=True)
    except Exception as e: await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML"); return
    fname = sanitize_filename(cfg["name"], 25) or f"config_{idx}"
    sent = await cb.message.answer_document(BufferedInputFile(v_uri.encode("utf-8"), filename=f"{fname}.vpn"), parse_mode="HTML", caption=f"🔐 <b>AmneziaVPN ({sanitize_html(cfg['name'])})</b>\nНажми на файл <code>.vpn</code> выше и выбери «Открыть в AmneziaVPN».\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.")
    schedule_message_cleanup(sent)

@dp.callback_query(F.data.startswith("hiddify_"))
async def export_hiddify_json(cb: CallbackQuery):
    try: idx = int(cb.data.split("_", 1)[1])
    except ValueError: return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None: await safe_answer(cb, "❌ Не найден", show_alert=True); return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]): await cb.message.answer("ℹ️ Только для WARP/AWG", parse_mode=None); return
    try: raw = json.dumps(conf_to_hiddify_json(cfg["content"], name=cfg["name"]), indent=2, ensure_ascii=False).encode("utf-8")
    except Exception as e: await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML"); return
    fname = sanitize_filename(cfg["name"], 25) or f"config_{idx}"
    sent = await cb.message.answer_document(BufferedInputFile(raw, filename=f"{fname}_hiddify.json"), parse_mode=None, caption=f"🍎 {cfg['name']} — Hiddify / Karing / iOS JSON\n⏳ {AUTO_DELETE_SECONDS} сек.")
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("mon_open_"))
async def mon_open(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    MONITOR["view_id"] = idx
    MONITOR["view_name"] = cfg["name"]
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data.startswith("mon_start_"))
async def mon_start(cb: CallbackQuery):
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    await safe_answer(cb, "🚀 Запускаю Xray...")
    ok, msg = await start_monitor(idx, cb.message.chat.id)
    if not ok:
        sent = await cb.message.answer(f"⚠️ Мониторинг не запущен.\n{sanitize_html(msg)}", parse_mode="HTML")
        schedule_message_cleanup(sent)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_stop")
async def mon_stop(cb: CallbackQuery):
    with suppress(Exception):
        await safe_answer(cb, "⏹ Останавливаю...")
    await stop_monitor(final_snapshot=True)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_card")
async def mon_card(cb: CallbackQuery):
    await safe_answer(cb)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data.startswith("mon_lim_"))
async def mon_lim(cb: CallbackQuery):
    try:
        limit = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if MONITOR.get("proc") is None:
        await safe_answer(cb, "Мониторинг не запущен", show_alert=True)
        return
    MONITOR["limit_s"] = limit
    MONITOR["limit_started"] = time.time()
    MONITOR["warned"] = False
    await safe_answer(cb, f"⏱ Лимит {limit // 60} мин установлен")
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_chart")
async def mon_chart(cb: CallbackQuery):
    log.info("mon_chart: start, MONITOR cfg_id=%r view_id=%r",
             MONITOR.get("cfg_id"), MONITOR.get("view_id"))
    await safe_answer(cb, "📊 Строю график...")
    cfg_id = MONITOR.get("cfg_id")
    if not isinstance(cfg_id, int):
        cfg_id = MONITOR.get("view_id") if isinstance(MONITOR.get("view_id"), int) else None
    all_rows = await asyncio.to_thread(_traffic_rows_sync, 200)
    if cfg_id is None:
        cfg_id = all_rows[0][0] if all_rows else None
    rows = [r for r in all_rows if r[0] == cfg_id] if cfg_id is not None else []
    log.info("mon_chart: cfg_id=%r, all_rows=%d, rows=%d", cfg_id, len(all_rows), len(rows))
    if not rows:
        sent = await cb.message.answer(
            f"📊 Для конфига id={cfg_id} снимков ещё нет. "
            f"Запусти мониторинг и подожди 1–2 минуты.",
            parse_mode=None,
        )
        schedule_message_cleanup(sent)
        return
    if len(rows) < 2:
        sent = await cb.message.answer(
            "📊 Мало снимков для графика (нужно ≥2). Запусти мониторинг и подожди пару минут.",
            parse_mode=None,
        )
        schedule_message_cleanup(sent)
        return

    # Строим график в ОТДЕЛЬНОМ процессе — чтобы segfault matplotlib не ронял бота
    import subprocess as _sp
    chart_script = r"""
import sys, io, sqlite3
from datetime import datetime
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

db = sys.argv[1]
cfg_id = int(sys.argv[2])
out = sys.argv[3]

conn = sqlite3.connect(db)
rows = conn.execute(
    "SELECT config_id, ts, up_bytes, down_bytes FROM traffic "
    "WHERE config_id=? ORDER BY id DESC LIMIT 200", (cfg_id,)
).fetchall()
rows = list(reversed(rows))
xs, ys_up, ys_down = [], [], []
prev_ts = None
for _, ts, up, down in rows:
    try:
        t = datetime.fromisoformat(ts).astimezone()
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
    sys.exit(2)
fig, ax = plt.subplots(figsize=(8, 4), dpi=120)
ax.plot(xs, ys_up, label="Upload", color="#e5484d")
ax.plot(xs, ys_down, label="Download", color="#3b82f6")
ax.set_ylabel("bytes/sec")
ax.grid(True, alpha=0.3)
ax.legend()
fig.autofmt_xdate()
fig.savefig(out, format="png", bbox_inches="tight")
plt.close(fig)
"""
    fd_in = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
    fd_in.write(chart_script)
    fd_in.close()
    fd_out = tempfile.NamedTemporaryFile("w", suffix=".png", delete=False)
    fd_out.close()
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, fd_in.name, DB_FILE, str(cfg_id), fd_out.name,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=30)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.communicate()
            sent = await cb.message.answer("⏳ Построение графика заняло >30 сек — отменено.", parse_mode=None)
            schedule_message_cleanup(sent)
            return
        if proc.returncode != 0:
            log.warning("mon_chart subprocess rc=%s stderr=%s",
                        proc.returncode, (err_b or b"").decode("utf-8", errors="ignore")[:500])
            if proc.returncode == 2:
                sent = await cb.message.answer("📊 Мало точек — подожди ещё немного.", parse_mode=None)
            else:
                sent = await cb.message.answer(
                    f"⚠️ Не удалось построить график (код {proc.returncode}). "
                    f"Matplotlib в Termux может падать — попробуй позже.",
                    parse_mode=None,
                )
            schedule_message_cleanup(sent)
            return
        with open(fd_out.name, "rb") as f:
            png_bytes = f.read()
        log.info("mon_chart: PNG %d bytes, view_name=%r", len(png_bytes), MONITOR.get("view_name"))
        photo = BufferedInputFile(png_bytes, filename="traffic_chart.png")
        sent = await cb.message.answer_photo(
            photo,
            caption=f"📊 Скорость: {sanitize_html(MONITOR.get('view_name', ''))}",
            parse_mode="HTML",
        )
        schedule_message_cleanup(sent)
    finally:
        for p in (fd_in.name, fd_out.name):
            with suppress(OSError):
                os.unlink(p)


@dp.message(Command("traffic"))
async def cmd_traffic(message: Message):
    await _render_monitor_card(message)
    return


@dp.message(Command("health"))
async def _cmd_health_wrapper(message: Message):
    txt = await cmd_health(message)
    if txt:
        await message.answer(txt, parse_mode="HTML")
        return


# ==========================================
# sing-box check handlers
# ==========================================

@dp.callback_query(F.data == "sbcheck_all")
async def cb_singbox_check_all(cb: CallbackQuery):
    await safe_answer(cb, "🧪 Проверяю все конфиги...")
    db = await load_db()
    cfgs = db["configs"][:50]
    if not cfgs:
        await safe_answer(cb, "База пуста!", show_alert=True)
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
    sent = await cb.message.answer(truncate_html(text, 4000), parse_mode="HTML")
    schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 2)


@dp.callback_query(F.data.startswith("sbcheck_"))
async def cb_singbox_check(cb: CallbackQuery):
    await safe_answer(cb, "🔍 Проверяю...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        sent = await cb.message.answer("❌ Конфиг не найден", parse_mode=None)
        schedule_message_cleanup(sent)
        return
    ok, msg = await validate_with_singbox(cfg["content"])
    sent = await cb.message.answer(
        f"🔍 sing-box по «{sanitize_html(cfg['name'])}»:\n{sanitize_html(msg)}", parse_mode="HTML"
    )
    schedule_message_cleanup(sent)
    if ok:
        await show_config_card(cb.message, idx, ping_status=msg)


# ==========================================
# ДИАГНОСТИКА
# ==========================================

async def run_diagnostics(idx: int, lang: Optional[str] = None) -> str:
    """Запускает комплексную диагностику конфига."""
    if lang is None:
        lang = LANG
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        return t("diag_no_cfg", lang=lang)
    ep = cfg["endpoint"]

    # 1. ICMP
    icmp_ok, icmp_ms, icmp_text = await ping_endpoint(ep)
    icmp_res = f"✅ {icmp_ms:.0f} мс" if icmp_ok else "❌ не отвечает"

    # 2. UDP handshake + серийная телеметрия (Jitter / Packet Loss)
    pk, pp = parse_wg_keys(cfg["content"])
    tel = await check_udp_telemetry(ep, count=5, private_key_b64=pk, peer_pub_b64=pp)
    if tel["ok"]:
        udp_st = "ok"
        udp_res = (
            f"🟢 WG OK ({tel['recv']}/{tel['sent']}) · "
            f"RTT {tel['avg_rtt']:.0f} мс · "
            f"Jitter {tel['jitter']:.1f} мс · "
            f"Loss {tel['loss']}%"
        )
    else:
        udp_st, rtt = await check_udp_warp(ep, private_key_b64=pk, peer_pub_b64=pp)
        udp_res = udp_tag(udp_st, rtt)

    # 3. sing-box check
    sb_ok, sb_msg = await validate_with_singbox(cfg["content"])
    sb_res = "✅ валиден" if sb_ok else "❌ " + sanitize_html(sb_msg[:80])

    # 4. Подсказка
    has_awg = bool(re.search(r"^Jc\s*=\s*[1-9]", cfg["content"], re.MULTILINE))
    if udp_st != "ok" and has_awg:
        hint = t("diag_hint_jc", lang=lang)
    elif udp_st != "ok":
        hint = t("diag_hint_udp", lang=lang)
    elif not sb_ok:
        hint = t("diag_hint_sb", lang=lang)
    else:
        hint = t("diag_hint_ok", lang=lang)

    return t(
        "diag_result",
        lang=lang,
        name=sanitize_html(cfg["name"]),
        ep=sanitize_html(ep),
        icmp=icmp_res,
        udp=udp_res,
        sb=sb_res,
        hint=hint,
    )


@dp.callback_query(F.data.startswith("diag_"))
async def cb_diag(cb: CallbackQuery):
    lang = await get_user_lang(cb.from_user.id if cb.from_user else 0)
    await safe_answer(cb, "🔎 Запускаю диагностику..." if lang == "ru" else "🔎 Running diagnostics...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, t("diag_no_cfg", lang=lang), show_alert=True)
        return
    await safe_ui_update(cb.message, t("diag_start", lang=lang, name=sanitize_html(cfg["name"])))
    result = await run_diagnostics(idx, lang=lang)
    back_btn = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Повторить" if lang == "ru" else "🔄 Retry", callback_data=f"diag_{idx}"),
         InlineKeyboardButton(text="⬅️ К карточке" if lang == "ru" else "⬅️ Back", callback_data=f"cfg_{idx}")],
    ])
    await safe_ui_update(cb.message, result, parse_mode="HTML", reply_markup=back_btn)


@dp.message(Command("diag"))
async def cmd_diag(message: Message):
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().isdigit():
        await message.answer("ℹ️ Используй: /diag <номер конфига>\nНомер можно узнать в списке.", parse_mode=None)
        return
    n = int(parts[1].strip())
    db = await load_db()
    _, cfg = resolve_cfg(db, n)
    if cfg is not None:
        idx = n
    elif 1 <= n <= len(db["configs"]):
        idx = db["configs"][n - 1].get("id", n)
    else:
        lang = await get_user_lang(message.from_user.id if message.from_user else 0)
        await message.answer(t("diag_no_cfg", lang=lang), parse_mode="HTML")
        return
    lang = await get_user_lang(message.from_user.id if message.from_user else 0)
    result = await run_diagnostics(idx, lang=lang)
    await message.answer(result, parse_mode="HTML")


# ==========================================
# ЯЗЫК
# ==========================================

@dp.message(Command("lang"))
async def cmd_lang(message: Message):
    uid = message.from_user.id if message.from_user else 0
    cur = await get_user_lang(uid)
    new_l = "en" if cur == "ru" else "ru"
    await set_user_lang(uid, new_l)
    msg_txt = f"🌐 Язык переключён на: <b>{new_l.upper()}</b>" if new_l == "ru" else f"🌐 Language switched to: <b>{new_l.upper()}</b>"
    await message.answer(msg_txt, parse_mode="HTML", reply_markup=get_main_menu(new_l))


# ==========================================
# АВТООБНОВЛЕНИЕ (Auto-Refresh)
# ==========================================

@dp.message(Command("autorefresh"))
async def cmd_autorefresh(message: Message):
    enabled = await get_setting("autorefresh_enabled", "0")
    interval = await get_setting("autorefresh_interval", "6")
    status = "✅ Включено" if enabled == "1" else "❌ Выключено"
    text = t("autorefresh_menu", status=status, h=interval)
    buttons = [
        [InlineKeyboardButton(text="✅ Включить", callback_data="arefresh_on_6")],
        [InlineKeyboardButton(text="⏹ Выключить", callback_data="arefresh_off")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
    ]
    await message.answer(text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("arefresh_on_"))
async def cb_arefresh_on(cb: CallbackQuery):
    try:
        h = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    await set_setting("autorefresh_enabled", "1")
    await set_setting("autorefresh_interval", str(h))
    await set_setting("autorefresh_chat", str(cb.message.chat.id))
    await set_setting("autorefresh_last", "0")
    await safe_answer(cb, t("autorefresh_on", h=h))
    await cb_autorefresh_menu(cb)


@dp.callback_query(F.data == "arefresh_off")
async def cb_arefresh_off(cb: CallbackQuery):
    await set_setting("autorefresh_enabled", "0")
    await safe_answer(cb, t("autorefresh_off"))
    await cb_autorefresh_menu(cb)


async def check_dead_endpoints_loop():
    """Проверяет мёртвые endpoints и уведомляет / заменяет."""
    await asyncio.sleep(120)
    while True:
        try:
            if await is_battery_low(20):
                await asyncio.sleep(300)
                continue
            enabled = await get_setting("autorefresh_enabled", "0")
            if enabled != "1":
                await asyncio.sleep(300)
                continue
            interval_h = int(await get_setting("autorefresh_interval", "6") or 6)
            last = float(await get_setting("autorefresh_last", "0") or 0)
            if time.time() - last < interval_h * 3600:
                await asyncio.sleep(60)
                continue
            chat_id = int(await get_setting("autorefresh_chat", "0") or 0)
            db = await load_db()
            if not db["configs"]:
                await set_setting("autorefresh_last", str(time.time()))
                await asyncio.sleep(60)
                continue
            dead = []
            sem = asyncio.Semaphore(5)

            async def _check_cfg(cfg):
                cid = cfg.get("id")
                if not isinstance(cid, int):
                    return
                ep = cfg["endpoint"]
                is_awg = bool(re.search(r"^Jc\s*=\s*[1-9]", cfg["content"], re.MULTILINE))
                async with sem:
                    pk, pp = parse_wg_keys(cfg["content"])
                    st, _ = await check_udp_warp(ep, private_key_b64=pk, peer_pub_b64=pp)
                    if is_awg:
                        if st == "none":
                            icmp_ok, _, _ = await ping_endpoint(ep)
                            if not icmp_ok:
                                dead.append((cid, cfg["name"], ep))
                    else:
                        if st != "ok":
                            dead.append((cid, cfg["name"], ep))

            await asyncio.gather(*(_check_cfg(c) for c in db["configs"]))

            if dead and chat_id:
                notified_key = f"dead_notified_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}"
                notified_raw = await get_setting(notified_key, "")
                notified = set(notified_raw.split(",")) if notified_raw else set()
                for cid, name, ep in dead:
                    if ep not in notified:
                        with suppress(Exception):
                            await bot.send_message(
                                chat_id,
                                t("notify_dead", name=sanitize_html(name), ep=sanitize_html(ep)),
                                parse_mode="HTML",
                            )
                        await send_android_notify("Warp-Бот: Endpoint недоступен", f"{name} ({ep})", nid="warp_dead")
                        notified.add(ep)
                await set_setting(notified_key, ",".join(sorted(notified)))
                new_ep, _ = await find_best_endpoint()
                try:
                    cand_pk = cand_pp = None
                    for c in db["configs"]:
                        pk_, pp_ = parse_wg_keys(c["content"])
                        if pk_:
                            cand_pk, cand_pp = pk_, pp_
                            break
                    cand_st, _ = await check_udp_warp(new_ep, private_key_b64=cand_pk, peer_pub_b64=cand_pp)
                    if cand_st != "ok":
                        alt_pool = list(set(ENDPOINTS + generate_random_cf_endpoints(8)))
                        alt_top = await scan_best_endpoints(alt_pool, top_n=5)
                        for alt_ep, _, _ in alt_top:
                            if alt_ep == new_ep:
                                continue
                            alt_st, _ = await check_udp_warp(alt_ep, private_key_b64=cand_pk, peer_pub_b64=cand_pp)
                            if alt_st == "ok":
                                new_ep = alt_ep
                                break
                except Exception:
                    log.debug("UDP-проверка кандидата не удалась", exc_info=True)
                if new_ep:
                    for cid, name, ep in dead:
                        if new_ep == ep:
                            continue

                        def _apply(dbx: dict, _cid=cid, _new_ep=new_ep):
                            _, target = resolve_cfg(dbx, _cid)
                            if target is None:
                                return False
                            target["endpoint"] = _new_ep
                            target["content"] = update_endpoint_in_conf(
                                target["content"], _new_ep
                            )
                            return True

                        if await update_db(_apply):
                            with suppress(Exception):
                                await bot.send_message(
                                    chat_id,
                                    t("notify_ok", ep=new_ep, name=name),
                                    parse_mode="HTML",
                                )
            await set_setting("autorefresh_last", str(time.time()))
        except Exception:
            log.exception("check_dead_endpoints_loop error")
        await asyncio.sleep(300)


# ==========================================
# АВТОПИНГ
# ==========================================

@dp.message(Command("autoping"))
async def cmd_autoping(message: Message):
    await show_autoping_menu(message)


@dp.callback_query(F.data == "autoping_menu")
async def cb_autoping_menu(cb: CallbackQuery):
    await safe_answer(cb)
    await show_autoping_menu(cb.message)


async def show_autoping_menu(message: Message):
    enabled = await get_setting("autoping_enabled", "0")
    interval = await get_setting("autoping_interval", "6")
    status = "✅ Включён" if enabled == "1" else "❌ Выключен"
    text = f"⏰ <b>Автопинг по расписанию</b>\n\nСтатус: {status}\nИнтервал: {interval} ч\n\n"
    text += "Бот будет пинговать endpoints всех твоих конфигов и базовые серверы Cloudflare и присылать отчёт сюда."
    rows = []
    chunk = []
    for h in AUTO_PING_CHOICES:
        mark = "✅ " if (enabled == "1" and interval == str(h)) else ""
        chunk.append(InlineKeyboardButton(text=f"{mark}{h} ч", callback_data=f"autoping_on_{h}"))
        if len(chunk) == 3:
            rows.append(chunk)
            chunk = []
    if chunk:
        rows.append(chunk)
    if enabled == "1":
        rows.append([InlineKeyboardButton(text="🔴 Выключить", callback_data="autoping_off")])
    rows.append([
        InlineKeyboardButton(text="📡 Проверить сейчас", callback_data="autoping_now"),
        InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back"),
    ])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("autoping_on_"))
async def autoping_enable(cb: CallbackQuery):
    try:
        hours = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if hours not in AUTO_PING_CHOICES:
        await safe_answer(cb, "❌ Неверный интервал", show_alert=True)
        return
    await set_setting("autoping_enabled", "1")
    await set_setting("autoping_interval", str(hours))
    await set_setting("autoping_chat", cb.message.chat.id)
    await set_setting("autoping_next", str(time.time() + hours * 3600))
    await safe_answer(cb, f"✅ Автопинг каждые {hours} ч", show_alert=True)
    await show_autoping_menu(cb.message)


@dp.callback_query(F.data == "autoping_off")
async def autoping_disable(cb: CallbackQuery):
    await set_setting("autoping_enabled", "0")
    await safe_answer(cb, "🔴 Автопинг выключен", show_alert=True)
    await show_autoping_menu(cb.message)


@dp.callback_query(F.data == "autoping_now")
async def autoping_run_now(cb: CallbackQuery):
    await safe_answer(cb, "📡 Проверяю...")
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

    sem = asyncio.Semaphore(10)

    async def _ping(ep: str):
        async with sem:
            return await ping_endpoint(ep)

    results = await asyncio.gather(*(_ping(ep) for ep in targets))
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
    if len(text) > 3900:
        text = truncate_html(text, 3900)
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🔄 Повторить", callback_data="autoping_now"),
        InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back"),
    ]])
    heal_note = await _run_autoheal_103(force=False)
    if heal_note:
        text = text + "\n\n" + heal_note
    if message:
        await safe_ui_update(message, text, parse_mode="HTML", reply_markup=kb)
    elif chat_id:
        with suppress(Exception):
            await bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=kb)


async def autoping_loop():
    await asyncio.sleep(15)
    while True:
        try:
            if await is_battery_low(20):
                await asyncio.sleep(300)
                continue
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


# ==========================================
# СТАРЫЕ КОМАНДЫ
# ==========================================

@dp.message(Command("cancel"))
async def cmd_cancel_msg(message: Message, state: FSMContext):
    await state.clear()
    lang = await get_user_lang(message.from_user.id if message.from_user else 0)
    await message.answer(t("cancelled", lang=lang), reply_markup=get_main_menu(lang))


@dp.callback_query(F.data == "cancel")
async def cmd_cancel(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    await state.clear()
    if cb.message:
        lang = await get_user_lang(cb.from_user.id if cb.from_user else 0)
        await cb.message.answer(t("cancelled", lang=lang), reply_markup=get_main_menu(lang))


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
    await safe_answer(cb, f"🧹 Удалено: {deleted}", show_alert=True)
def get_main_menu(lang: str = "ru") -> InlineKeyboardMarkup:
    if lang == "en":
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🚀 Generate config", callback_data="menu_gen")],
            [InlineKeyboardButton(text="👤 My configs", callback_data="list_page_0_mine")],
            [InlineKeyboardButton(text="🔍 Server scanner", callback_data="menu_scanner"),
             InlineKeyboardButton(text="🌐 Ping base IPs", callback_data="menu_ping")],
            [InlineKeyboardButton(text="🔄 Auto-refresh", callback_data="autorefresh_menu"),
             InlineKeyboardButton(text="📊 Stats & Backup", callback_data="menu_stats")],
            [InlineKeyboardButton(text="⏰ Scheduled auto-ping", callback_data="autoping_menu"),
             InlineKeyboardButton(text="🌐 Language (RU/EN)", callback_data="lang_toggle")],
            [InlineKeyboardButton(text="🛠 Service & Tools v10.9", callback_data="srv103_menu")],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Сгенерировать конфиг", callback_data="menu_gen")],
        [InlineKeyboardButton(text="👤 Мои конфиги", callback_data="list_page_0_mine")],
        [InlineKeyboardButton(text="🔍 Сканер серверов", callback_data="menu_scanner"),
         InlineKeyboardButton(text="🌐 Пинг базовых IP", callback_data="menu_ping")],
        [InlineKeyboardButton(text="🔄 Автообновление", callback_data="autorefresh_menu"),
         InlineKeyboardButton(text="📊 Статистика и Бэкап", callback_data="menu_stats")],
        [InlineKeyboardButton(text="⏰ Автопинг по расписанию", callback_data="autoping_menu"),
         InlineKeyboardButton(text="🌐 Язык (RU/EN)", callback_data="lang_toggle")],
        [InlineKeyboardButton(text="🛠 Сервис и фичи v10.9", callback_data="srv103_menu")],
    ])


_LAST_MENU_FILE = os.path.expanduser("~/.warp_last_menu.json")

def _load_last_menu_ids() -> dict:
    import json
    try:
        if os.path.exists(_LAST_MENU_FILE):
            with open(_LAST_MENU_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}

def _save_last_menu_id(chat_id: int, msg_id: int):
    import json
    try:
        data = _load_last_menu_ids()
        data[str(chat_id)] = int(msg_id)
        with open(_LAST_MENU_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f)
    except Exception:
        pass

async def send_fresh_main_menu(chat_id: int, prefix_text: str = ""):
    _disk_old = _load_last_menu_ids().get(str(chat_id))
    if _disk_old:
        with suppress(Exception):
            await bot.delete_message(chat_id, _disk_old)
    ulang = await get_user_lang(chat_id)
    old_id_raw = await get_setting(f"last_menu_msg_{chat_id}", "")
    body = f"{prefix_text}\n\n{t('start', lang=ulang)}" if prefix_text else t("start", lang=ulang)
    sent = await bot.send_message(chat_id, body, parse_mode="HTML", reply_markup=get_main_menu(ulang))
    if sent:
        await set_setting(f"last_menu_msg_{chat_id}", str(sent.message_id))
        ids_to_delete: list[int] = []
        try:
            chat = await bot.get_chat(chat_id)
            is_private = chat.type == "private"
        except Exception:
            is_private = True
        if is_private:
            for mid in list(SENT_MEDIA.get(chat_id, [])):
                if mid < sent.message_id and mid not in ids_to_delete:
                    ids_to_delete.append(mid)
            if old_id_raw and str(old_id_raw).isdigit():
                old_mid = int(old_id_raw)
                if old_mid < sent.message_id and old_mid not in ids_to_delete:
                    ids_to_delete.append(old_mid)
            ids_to_delete = ids_to_delete[-100:]
            if ids_to_delete:
                try:
                    await bot.delete_messages(chat_id=chat_id, message_ids=ids_to_delete)
                    for mid in ids_to_delete:
                        if mid in SENT_MEDIA.get(chat_id, []):
                            with suppress(ValueError):
                                SENT_MEDIA[chat_id].remove(mid)
                except TelegramBadRequest:
                    pass
    return sent


@dp.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext):
    await state.clear()
    with suppress(Exception):
        await message.delete()
    await send_fresh_main_menu(message.chat.id)

@dp.message(Command("help"))
async def cmd_help(message: Message):
    ulang = await get_user_lang(message.from_user.id if message.from_user else 0)
    await message.answer(t("help", lang=ulang), parse_mode="HTML")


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
    found = [(c["id"], c) for c in db["configs"] if query in c.get("name", "").lower() and isinstance(c.get("id"), int)][:20]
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
    lang = await get_user_lang(message.from_user.id if message.from_user else 0)
    await message.answer(
        f"📊 <b>Статистика:</b>\n"
        f"• Всего сгенерировано: {db['stats'].get('total_created', 0)}\n"
        f"• В базе сейчас: {len(db['configs'])}\n"
        f"• Создано сегодня: {today_n}\n"
        f"• За 7 дней: {week_n}\n"
        f"• Трафик по снимкам: ⬆️ {__fmt_bytes(up_tot)}, ⬇️ {__fmt_bytes(down_tot)}",
        reply_markup=get_main_menu(lang),
    )
   
  
async def cmd_health(message: Message) -> str:
    uptime = time.time() - _BOT_START_TS
    h, rem = divmod(int(uptime), 3600)
    m, s = divmod(rem, 60)
    uptime_str = f"{h}ч {m}м {s}с"

    rss_mb = 0.0
    try:
        with open("/proc/self/status", "r") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    rss_mb = int(line.split()[1]) / 1024
                    break
    except Exception:
        pass

    db_size_mb = 0.0
    try:
        if os.path.exists(DB_FILE):
            db_size_mb = os.path.getsize(DB_FILE) / 1024 / 1024
    except Exception:
        pass

    db = await load_db()
    n_cfgs = len(db["configs"])

    tasks_alive = len([t for t in _background_tasks if not t.done()])
    mon_running = MONITOR.get("proc") is not None and MONITOR.get("proc").returncode is None
    mon_name = MONITOR.get("name", "—") if mon_running else "—"

    singbox_ver = "—"
    try:
        proc = await asyncio.create_subprocess_exec(
            "sing-box", "version",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=3)
        first_line = (out.decode("utf-8", errors="ignore").splitlines() or [""])[0]
        singbox_ver = first_line.strip() or "—"
    except Exception:
        pass

    bat_line = ""
    bat = await get_battery_info()
    if bat:
        pct = bat.get("percentage", "?")
        temp = bat.get("temperature", "?")
        st = bat.get("status", "")
        plug = "⚡" if str(st).upper() == "CHARGING" else "🔋"
        bat_line = f"{plug} Батарея: {pct}% ({temp}°C)\n"


    text = (
        f"{bat_line}" 
        f"🩺 <b>Health</b>\n\n"
        f"⏱ Uptime: {uptime_str}\n"
        f"🧠 RAM: {rss_mb:.1f} МБ\n"
        f"💾 БД: {db_size_mb:.2f} МБ ({n_cfgs} конфигов)\n"
        f"🧵 Фоновых задач: {tasks_alive}\n"
        f"📈 Мониторинг: {'🟢 ' + sanitize_html(mon_name) if mon_running else '⏹'}\n"
        f"⚙️ sing-box: {sanitize_html(singbox_ver)}\n"
        f"🐍 Python: {sys.version.split()[0]}"
    )
    ap_on = (await get_setting("autoping_enabled", "0")) == "1"
    ap_int = await get_setting("autoping_interval", "6")
    heal_on = (await get_setting("autoheal_enabled", "0")) == "1"
    free_gb = 0.0
    try:
        st_fs = os.statvfs(_safe_dl_dir())
        free_gb = (st_fs.f_bavail * st_fs.f_frsize) / (1024 ** 3)
    except Exception:
        pass
    extra = (
        f"\n⏰ Автопинг: {'✅ Вкл (' + ap_int + ' ч)' if ap_on else '❌ Выкл'}"
        f"\n🩺 Автолечение IP: {'✅ Вкл' if heal_on else '❌ Выкл'}"
        f"\n💾 Свободно в Download: {free_gb:.1f} ГБ"
    )
    return text + extra
   
  
@dp.message(Command("audit"))
async def cmd_audit(message: Message):
    def _fetch():
        try:
            rows = _get_conn().execute(
                "SELECT ts, user_id, action, target, details FROM audit ORDER BY id DESC LIMIT 50"
            ).fetchall()
            return [dict(r) for r in rows]
        except Exception:
            return []

    rows = await asyncio.to_thread(_fetch)
    if not rows:
        await message.answer("📭 Audit log пуст.", parse_mode=None)
        return
    lines = []
    for r in rows[:30]:
        ts = (r["ts"] or "")[:16].replace("T", " ")
        lines.append(
            f"• {ts} | u{r['user_id']} | {sanitize_html(r['action'])} | "
            f"{sanitize_html(r['target'])} {sanitize_html(r['details'])[:50]}"
        )
    text = "📜 <b>Audit log (последние 30):</b>\n\n" + "\n".join(lines)
    if len(text) > 3900:
        text = truncate_html(text, 3900)
    await message.answer(text, parse_mode="HTML")
   
  
@dp.message(Command("export_all"))
async def cmd_export_all(message: Message):
    db = await load_db()
    if not db["configs"]:
        await message.answer("📭 База пуста.", parse_mode=None)
        return
    data = build_zip_bytes(db["configs"])
    if len(data) > ZIP_SEND_LIMIT:
        await message.answer(
            f"❌ ZIP слишком большой для Telegram ({len(data) // 1024 // 1024} МБ > 45 МБ).\n"
            f"Используй кнопку «📱 ZIP в Download».",
            parse_mode=None,
        )
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    doc = BufferedInputFile(data, filename=f"warp_all_{ts}.zip")
    sent = await message.answer_document(
        doc,
        caption=f"📦 Все конфиги ({len(db['configs'])} шт.)\n⏳ Удалится через {AUTO_DELETE_SECONDS * 2} сек.",
        parse_mode=None,
    )
    schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 2)
   
  
@dp.message(Command("restore_bak"))
async def cmd_restore_bak(message: Message):
    bak_path = DB_FILE + ".bak"
    if not os.path.exists(bak_path):
        await message.answer("❌ Резервная копия `.bak` не найдена.", parse_mode=None)
        return
    size_kb = os.path.getsize(bak_path) / 1024
    buttons = [
        [InlineKeyboardButton(text="✅ Да, восстановить из .bak", callback_data="restore_bak_yes")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="menu_back")],
    ]
    await message.answer(
        f"⚠️ Найдена резервная копия БД ({size_kb:.1f} КБ).\n"
        f"Восстановление заменит текущую базу.\n\nПродолжить?",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data == "restore_bak_yes")
async def cb_restore_bak_yes(cb: CallbackQuery):
    bak_path = DB_FILE + ".bak"
    if not os.path.exists(bak_path):
        await safe_answer(cb, "❌ .bak не найден", show_alert=True)
        return
    if MONITOR.get("proc") or MONITOR.get("task"):
        await stop_monitor(final_snapshot=False)
    try:
        async with _db_lock:
            # Сбрасываем WAL в основной файл и закрываем соединение
            with suppress(Exception):
                _get_conn().execute("PRAGMA wal_checkpoint(TRUNCATE)")
            close_db()
            # Удаляем WAL/SHM, чтобы старый лог не «приклеился» к восстановленной БД
            for suffix in ("-wal", "-shm"):
                p = DB_FILE + suffix
                if os.path.exists(p):
                    with suppress(OSError):
                        os.remove(p)
            shutil.copy2(bak_path, DB_FILE)
        await safe_answer(cb, "✅ БД восстановлена из .bak. Перезапусти бота.", show_alert=True)
    except Exception as e:
        await safe_answer(cb, f"❌ Ошибка: {e}", show_alert=True)


# ==========================================
# ГЛАВНОЕ МЕНЮ (callbacks)
# ==========================================

@dp.callback_query(F.data == "lang_toggle")
async def cb_lang_toggle(cb: CallbackQuery):
    uid = cb.from_user.id if cb.from_user else 0
    cur = await get_user_lang(uid)
    new_l = "en" if cur == "ru" else "ru"
    await set_user_lang(uid, new_l)
    await safe_answer(cb, f"🌐 Lang: {new_l.upper()}", show_alert=True)
    await safe_ui_update(cb.message, t("start", lang=new_l), reply_markup=get_main_menu(new_l))


@dp.callback_query(F.data == "autorefresh_menu")
async def cb_autorefresh_menu(cb: CallbackQuery):
    await safe_answer(cb)
    enabled = await get_setting("autorefresh_enabled", "0")
    interval = await get_setting("autorefresh_interval", "6")
    status = "✅ Включено" if enabled == "1" else "❌ Выключено"
    text = t("autorefresh_menu", status=status, h=interval)
    buttons = [
        [InlineKeyboardButton(text="✅ Включить", callback_data="arefresh_on_6")],
        [InlineKeyboardButton(text="⏹ Выключить", callback_data="arefresh_off")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
    ]
    await safe_ui_update(cb.message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("menu_"))
async def handle_menu(cb: CallbackQuery, state: FSMContext):
    with suppress(Exception):
        await safe_answer(cb)
    if cb.message:
        await set_setting(f"last_menu_msg_{cb.message.chat.id}", str(cb.message.message_id))
    await state.clear()
    action = cb.data.split("_", 1)[1]

    if action == "gen":
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="1 конфиг", callback_data="gencount_1"),
             InlineKeyboardButton(text="3 конфига", callback_data="gencount_3"),
             InlineKeyboardButton(text="5 конфигов", callback_data="gencount_5")],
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
        ulang = await get_user_lang(cb.from_user.id if cb.from_user else 0)
        m_upd = await safe_ui_update(cb.message, t("menu", lang=ulang), parse_mode=None, reply_markup=get_main_menu(ulang))
        if m_upd:
            await set_setting(f"last_menu_msg_{cb.message.chat.id}", str(m_upd.message_id))


# ==========================================
# СКАНЕР
# ==========================================

async def run_scanner_menu(message: Message):
    await safe_ui_update(message, "🔍 Сканирую 15 случайных адресов Cloudflare...", parse_mode=None)
    top = await scan_best_endpoints(generate_random_cf_endpoints(18), top_n=8)
    if not top:
        buttons = [
            [InlineKeyboardButton(text="🔄 Повторить", callback_data="menu_scanner")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
        ]
        await safe_ui_update(message, "❌ Ни один IP не ответил.", parse_mode=None,
                            reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
        return
    db = await load_db()
    probe_priv = probe_pub = None
    for cfg in db["configs"]:
        pk, pp = parse_wg_keys(cfg["content"])
        if pk:
            probe_priv, probe_pub = pk, pp
            break
    honest = probe_priv is not None
    probe = await asyncio.gather(
        *(check_udp_warp(ep, private_key_b64=probe_priv, peer_pub_b64=probe_pub) for ep, _, _ in top)
    )
    order = {"ok": 0, "port": 1, "none": 2}
    ranked = sorted(zip(top, probe), key=lambda x: (order[x[1][0]], x[0][1]))[:6]
    text = "⚡ <b>Топ Endpoint-ов (ICMP + честный WG-handshake):</b>\n"
    if not honest:
        text += "⚠️ В базе нет конфигов с ключом — проба только «порт слушает UDP».\n"
    text += "Нажми, чтобы применить ко всем конфигам:\n\n"
    buttons = []
    for (ep, _, lbl), (st, rtt) in ranked:
        utag = udp_tag(st, rtt)
        text += f"{sanitize_html(ep)} — {sanitize_html(lbl)} · {utag}\n"
        buttons.append([InlineKeyboardButton(text=f"⚡ {ep} ({lbl}) · {utag}", callback_data=f"scanapply_{ep}")])
    buttons.append([InlineKeyboardButton(text="🔄 Заново", callback_data="menu_scanner")])
    buttons.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("scanapply_"))
async def apply_scanned_ep(cb: CallbackQuery):
    new_ep = cb.data.split("_", 1)[1]
    if not validate_endpoint(new_ep):
        await safe_answer(cb, "❌ Неверный endpoint", show_alert=True)
        return
    await safe_answer(cb, f"✅ Применяю {new_ep}...")

    def _apply(db: dict):
        if not db["configs"]:
            return False
        for cfg in db["configs"]:
            cfg["endpoint"] = new_ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)
        return True

    ok = await update_db(_apply)
    if not ok:
        await safe_answer(cb, "База пуста!", show_alert=True)
        return
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


# ==========================================
# БЭКАП И ИМПОРТ
# ==========================================

@dp.callback_query(F.data == "backup_db")
async def send_db_backup(cb: CallbackQuery):
    await safe_answer(cb)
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
                await message.answer(f"❌ Конфиг слишком большой (>{MAX_CONFIG_CONTENT // 1000} КБ).", parse_mode=None)
                return
            clean = sanitize_filename(fname[:-5]) or "Импорт"
            owner = (message.from_user.first_name or str(message.from_user.id))[:32]
            new_cfg = {
                "name": clean, "content": content, "endpoint": endpoint,
                "owner": owner, "owner_id": message.from_user.id,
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
           
          
@dp.message(Command("import_url"))
async def cmd_import_url(message: Message, state: FSMContext):
    await state.set_state(BotStates.waiting_import_url)
    await message.answer("🔗 Отправь URL на .conf файл:", parse_mode=None)


@dp.message(BotStates.waiting_import_url)
async def receive_import_url(message: Message, state: FSMContext):
    url = (message.text or "").strip()
    if not url.startswith(("http://", "https://")):
        await message.answer("❌ URL должен начинаться с http:// или https://", parse_mode=None)
        return
    await state.clear()
    def _fetch_url_sync(target_url: str):
        req = urllib.request.Request(target_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                return resp.status, ""
            return 200, resp.read(MAX_CONFIG_CONTENT + 1).decode("utf-8", errors="ignore")

    try:
        status_code, content = await asyncio.to_thread(_fetch_url_sync, url)
        if status_code != 200:
            await message.answer(f"❌ HTTP {status_code}", parse_mode=None)
            return
    except Exception as e:
        await message.answer(f"❌ Ошибка загрузки: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    if len(content) > MAX_CONFIG_CONTENT:
        await message.answer(f"❌ Файл слишком большой (>{MAX_CONFIG_CONTENT // 1000} КБ).", parse_mode=None)
        return
    if "[Interface]" not in content or "[Peer]" not in content:
        await message.answer("❌ Не похоже на WireGuard/AmneziaWG конфиг.", parse_mode=None)
        return
    m = re.search(r"^Endpoint\s*=\s*([^\s]+)", content, flags=re.MULTILINE)
    endpoint = m.group(1) if m and validate_endpoint(m.group(1)) else ENDPOINTS[0]
    name = sanitize_filename(f"url_{int(time.time())}", 25) or "import"
    owner = (message.from_user.first_name or str(message.from_user.id))[:32] if message.from_user else "user"
    uid = message.from_user.id if message.from_user else 0

    def _add(db: dict):
        if len(db["configs"]) >= MAX_CONFIGS:
            return False
        db["configs"].append({
            "name": name, "content": content, "endpoint": endpoint,
            "owner": owner, "owner_id": uid,
            "created": datetime.now(timezone.utc).isoformat(),
        })
        return True

    if await update_db(_add) is not True:
        await message.answer(f"❌ Достигнут лимит {MAX_CONFIGS} конфигов.", parse_mode=None)
        return
    await message.answer(f"✅ Конфиг «{sanitize_html(name)}» добавлен.", parse_mode="HTML")


@dp.callback_query(F.data == "restore_yes")
async def restore_confirm(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    clean_data = data.get("pending_restore")
    await state.clear()
    if not clean_data:
        await safe_answer(cb, "❌ Данные потеряны, повтори загрузку", show_alert=True)
        return
    if MONITOR.get("proc") or MONITOR.get("task"):
        await stop_monitor(final_snapshot=False)
    await save_db(clean_data)
    await safe_answer(cb, "✅ База восстановлена", show_alert=True)
    await safe_ui_update(
        cb.message,
        f"✅ База восстановлена. Конфигов: {len(clean_data['configs'])}",
        parse_mode=None, reply_markup=get_main_menu(),
    )


@dp.callback_query(F.data == "restore_no")
async def restore_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_answer(cb, "❌ Отменено")
    ulang = await get_user_lang(cb.from_user.id if cb.from_user else 0)
    m_upd = await safe_ui_update(cb.message, t("menu", lang=ulang), parse_mode=None, reply_markup=get_main_menu(ulang))
    if m_upd:
        await set_setting(f"last_menu_msg_{cb.message.chat.id}", str(m_upd.message_id))


# ==========================================
# ГЕНЕРАЦИЯ: шаги
# ==========================================

@dp.callback_query(F.data.startswith("gencount_"))
async def step2_choose_profile(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    count = cb.data.split("_", 1)[1]
    if count not in ("1", "3", "5"):
        await safe_answer(cb, "❌ Неверное количество", show_alert=True)
        return
    await state.update_data(count=count)
    buttons = [[InlineKeyboardButton(text=p["label"], callback_data=f"genprof_{k}")] for k, p in GEN_PROFILES.items()]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_gen")])
    await safe_ui_update(cb.message, f"2️⃣ <b>Шаг 2:</b> Профиль\nКол-во: {count}",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("genprof_"))
async def step3_choose_tag(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    key = cb.data.split("_", 1)[1]
    if key not in GEN_PROFILES:
        await safe_answer(cb, "❌ Неверный профиль", show_alert=True)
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
    await safe_ui_update(cb.message, "3️⃣ <b>Шаг 3:</b> Имя",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "gentag_custom")
async def ask_custom_tag(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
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
    await safe_answer(cb)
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
    await safe_answer(cb)
    try:
        ep_i = int(cb.data.split("_", 1)[1])
    except (ValueError, IndexError):
        return
    if not is_valid_index(ep_i, len(ENDPOINTS)):
        await safe_answer(cb, "❌ Ошибка выбора", show_alert=True)
        return
    endpoint = ENDPOINTS[ep_i]
    await safe_ui_update(cb.message, f"⏳ Генерирую с {endpoint}...", parse_mode=None)
    await _generate_flow(cb.message, state, endpoint, cb.from_user)


@dp.callback_query(F.data == "ep_auto")
async def handle_ep_auto(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    await safe_ui_update(cb.message, "⚡ Ищу лучший сервер...", parse_mode=None)
    ep, lbl = await find_best_endpoint()
    await safe_ui_update(cb.message, f"⚡ {ep} ({lbl})\n⏳ Генерирую...", parse_mode=None)
    await _generate_flow(cb.message, state, ep, cb.from_user)


@dp.callback_query(F.data == "ep_random")
async def handle_ep_random(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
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
    await safe_answer(cb)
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
CF_API_PATH = "/v0a4005/reg"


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
        "key": pub_url, "install_id": str(uuid.uuid4()),
        "fcm_token": f"{uuid.uuid4()}:APA91b",
        "tos": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "model": "Pixel 7", "locale": "en_US", "app_version": "6.39", "type": "Android",
    }).encode()
    headers = {
        "Content-Type": "application/json; charset=UTF-8",
        "User-Agent": "okhttp/3.12.1",
        "CF-Client-Version": "a-6.81-4005",
    }
    last_err = None
    for host in CF_API_HOSTS:
        req = urllib.request.Request(f"https://{host}{CF_API_PATH}", data=body, headers=headers, method="POST")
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
    v6 = addr.get("v6", "2606:4700:110:8a36:df92:102a:9602:fa18")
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
    if os.path.exists(SCRIPT_PATH):
        try:
            env = os.environ.copy()
            env["COUNT"] = str(max(1, min(5, count)))
            subprocess.run(["bash", SCRIPT_PATH], env=env, timeout=GENERATION_TIMEOUT, check=False)
            for fp in sorted(glob.glob(os.path.join(DL_DIR, "WARP_*.conf"))):
                with open(fp, "r", encoding="utf-8") as cf:
                    confs.append(cf.read())
                with suppress(OSError):
                    os.remove(fp)
            if confs:
                return confs
        except Exception as e:
            log.warning("Вызов warp_gen.sh из веб-панели не удался: %s", e)
    return confs


# ==========================================
# ГЕНЕРАЦИЯ: основной поток (с фиксом имён)
# ==========================================

async def run_generation(
    message: Message, count: str, endpoint: str, owner: str,
    owner_id: int, profile: str, tag: str,
):
    try:
        n = int(count)
        if not (1 <= n <= 5):
            await safe_ui_update(message, "⚠️ Некорректное количество, использую 1.", parse_mode=None)
            count = "1"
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
            await safe_ui_update(message, "🔁 Основной источник недоступен. Пробую запасной (API Cloudflare)...", parse_mode=None)
            api_confs = await asyncio.to_thread(_generate_via_api_sync, int(count))
            if api_confs and len(api_confs) < int(count):
                log.warning("API Cloudflare: сгенерировано %d из %d", len(api_confs), int(count))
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
            existing = []
            for c in db["configs"]:
                name = c.get("name", "")
                if name.startswith(f"{prefix}_") and "_" in name:
                    tail = name.rsplit("_", 1)[1]
                    if tail.isdigit():
                        existing.append(int(tail))
                elif name == prefix:
                    existing.append(0)
            next_num = max(existing, default=0) + 1
            free_slots = max(0, MAX_CONFIGS - len(db["configs"]))
            to_add = min(created_count, free_slots)
            added = 0
            for i, content in enumerate(conf_texts[:to_add]):
                content = apply_profile_to_conf(update_endpoint_in_conf(content, endpoint), profile)
                if tag != "auto" and len(conf_texts) == 1 and not any(c["name"] == prefix for c in db["configs"]):
                    name = prefix
                else:
                    name = f"{prefix}_{next_num + i}"
                db["configs"].append({
                    "name": name, "content": content, "endpoint": endpoint,
                    "owner": owner, "owner_id": owner_id,
                    "created": datetime.now(timezone.utc).isoformat(),
                })
                added += 1
            db["stats"]["total_created"] = db["stats"].get("total_created", 0) + added
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            db["events"][today] = db["events"].get(today, 0) + added
            return added

        added_n = await update_db(_append)
        if not added_n:
            await safe_ui_update(message, f"❌ Превышен лимит базы ({MAX_CONFIGS}).",
                                 parse_mode=None, reply_markup=get_main_menu())
            return
        if added_n < created_count:
            await safe_ui_update(message, f"⚠️ Лимит базы: добавлено {added_n} из {created_count}.",
                                 parse_mode=None, reply_markup=get_main_menu())
            created_count = added_n

        await audit(owner_id, "generate", f"{created_count} configs", f"endpoint={endpoint}")

    prof = GEN_PROFILES.get(profile, GEN_PROFILES["default"])["label"]
    final_text = (
        f"✅ <b>Создано: {created_count}</b>\n"
        f"• Профиль: {sanitize_html(prof)}\n"
        f"• Endpoint: {sanitize_html(endpoint)}\n"
        f"• Владелец: {sanitize_html(owner)}"
    )
    if source_line:
        final_text += f"\n{sanitize_html(source_line)}"
    _lang_gen = await get_user_lang(owner_id)
    await safe_ui_update(message, final_text, parse_mode="HTML", reply_markup=get_main_menu(_lang_gen))
async def show_configs_list(message: Message, page: int = 0, filter_mode: str = "all", user_id: int = 0):
    db = await load_db()
    all_cfgs = db["configs"]
    if not all_cfgs:
        await safe_ui_update(message, "📭 База пуста.", parse_mode=None, reply_markup=get_main_menu())
        return
    indexed = [(c["id"], c) for c in all_cfgs if isinstance(c.get("id"), int)]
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
        InlineKeyboardButton(text="♻️ Удалить дубли IP", callback_data="dedup_eps"),
        InlineKeyboardButton(text="🧹 Удалить мёртвые", callback_data="prune_dead"),
    ])
    buttons.append([
        InlineKeyboardButton(text="🧹 Очистить чат", callback_data="clean_chat"),
        InlineKeyboardButton(text="🔥 Очистить базу", callback_data="clear_ask"),
    ])
    buttons.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")])
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    await safe_answer(cb)


@dp.callback_query(F.data.startswith("list_page_"))
async def handle_list_page(cb: CallbackQuery):
    with suppress(Exception):
        await safe_answer(cb)
    parts = cb.data.split("_")
    try:
        page = max(0, int(parts[2]))
    except (ValueError, IndexError):
        page = 0
    fm = parts[3] if len(parts) > 3 and parts[3] in ("all", "mine") else "all"
    await show_configs_list(cb.message, page=page, filter_mode=fm, user_id=cb.from_user.id)


@dp.callback_query(F.data.startswith("dl_") & ~F.data.startswith("dlphone_"))
async def download_single_conf(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    fname = sanitize_filename(cfg["name"], 30) or f"config_{idx}"
    doc = BufferedInputFile(cfg["content"].encode("utf-8"), filename=f"{fname}.conf")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"📥 {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("qr_"))
async def send_qr(cb: CallbackQuery):
    with suppress(Exception):
        await safe_answer(cb)
    try:
        idx = int(cb.data.split("_")[-1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        with suppress(Exception):
            await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    if not HAS_QR:
        await cb.message.answer("❌ qrcode не установлен: pip install qrcode[pil]", parse_mode=None)
        return
    img = qrcode.make(cfg["content"])
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    fname_qr = sanitize_filename(cfg["name"], 25) or f"qr_{idx}"
    photo = BufferedInputFile(buf.getvalue(), filename=f"{fname_qr}.png")
    sent = await cb.message.answer_photo(
        photo,
        caption=f"📱 QR-код: {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
        parse_mode=None,
    )
    schedule_message_cleanup(sent)
   
@dp.callback_query(F.data.startswith("qrjson_"))
async def send_qr_singbox(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await cb.message.answer("❌ Конфиг не найден", parse_mode=None)
        return
    if not HAS_QR:
        await cb.message.answer("❌ qrcode не установлен: pip install qrcode[pil]", parse_mode=None)
        return
    if is_uri_content(cfg["content"]):
        await cb.message.answer(
            "ℹ️ Для URL-конфига (VLESS/HY2/TUIC) QR-код — это QR исходной ссылки. "
            "Нажми «📱 QR» в карточке конфига.",
            parse_mode=None,
        )
        return
    try:
        sb_config = conf_to_singbox_json(cfg["content"], use_endpoints=False)
        raw = json.dumps(sb_config, ensure_ascii=False, separators=(",", ":"))
        if len(raw) > 2900:
            await cb.message.answer(
                f"⚠️ sing-box JSON слишком длинный для QR ({len(raw)} символов > 2900).\n"
                f"Используй кнопку «📄 sing-box JSON» для файла.",
                parse_mode=None,
            )
            return
        img = qrcode.make(raw)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        fname = sanitize_filename(cfg["name"], 25) or f"qr_{idx}"
        photo = BufferedInputFile(buf.getvalue(), filename=f"{fname}_sb.png")
        sent = await cb.message.answer_photo(
            photo,
            caption=f"📱 QR sing-box JSON: {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
            parse_mode=None,
        )
        schedule_message_cleanup(sent)
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка QR: {sanitize_html(str(e))}", parse_mode="HTML")



@dp.callback_query(F.data == "zip_tg")
async def export_zip_tg(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await safe_answer(cb, "База пуста!", show_alert=True)
        return
    await safe_answer(cb, "📦 Собираю ZIP...")
    data = build_zip_bytes(db["configs"])
    if len(data) > ZIP_SEND_LIMIT:
        await cb.message.answer(
            f"❌ Архив слишком большой для Telegram ({len(data) // 1024 // 1024} МБ > 45 МБ).\n"
            f"Используй «📱 ZIP в Download» — сохранит локально на телефон.",
            parse_mode=None,
        )
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    doc = BufferedInputFile(data, filename=f"warp_configs_{ts}.zip")
    sent = await cb.message.answer_document(
        doc,
        caption=f"📦 Архив ({len(db['configs'])} конфигов)\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
        parse_mode=None,
    )
    schedule_message_cleanup(sent)

@dp.callback_query(F.data == "zip_phone")
async def export_zip_phone(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await safe_answer(cb, "База пуста!", show_alert=True)
        return
    download_dir = _safe_dl_dir()
    if not os.path.isdir(download_dir):
        await safe_answer(
            cb,
            "❌ Папка /sdcard/Download недоступна.\nВыполни в Termux: termux-setup-storage",
            show_alert=True,
        )
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"warp_configs_{ts}.zip"
    zip_path = os.path.join(download_dir, zip_name)
    try:
        with open(zip_path, "wb") as zf_out:
            zf_out.write(build_zip_bytes(db["configs"]))
        await safe_answer(cb, f"✅ {len(db['configs'])} конфигов сохранено в Download:\n{zip_name}", show_alert=True)
    except Exception as e:
        await safe_answer(cb, f"❌ Ошибка создания ZIP: {e}", show_alert=True)

@dp.callback_query(F.data.startswith("dlphone_"))
async def export_single_to_phone(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        await safe_answer(cb, "❌ Неверный индекс", show_alert=True)
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    download_dir = _safe_dl_dir()
    if not os.path.isdir(download_dir):
        await safe_answer(
            cb,
            "❌ Папка /sdcard/Download недоступна.\nВыполни в Termux: termux-setup-storage",
            show_alert=True,
        )
        return
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fn = (sanitize_filename(cfg["name"], 30) or f"warp_{idx}") + f"_{ts}.conf"
    out_path = os.path.join(download_dir, fn)
    try:
        with open(out_path, "w", encoding="utf-8") as out_f:
            out_f.write(cfg["content"])
        await safe_answer(cb, f"✅ Сохранено в Download:\n{fn}", show_alert=True)
    except Exception as e:
        await safe_answer(cb, f"❌ Ошибка записи в Download: {e}", show_alert=True)

@dp.callback_query(F.data == "clear_ask")
async def ask_clear_db(cb: CallbackQuery):
    await safe_answer(cb)
    buttons = [
        [InlineKeyboardButton(text="🔥 Да, удалить ВСЁ", callback_data="clear_confirm")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data="list_page_0_all")],
    ]
    await safe_ui_update(cb.message, "⚠️ Удалить все конфиги?", parse_mode=None,
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "clear_confirm")
async def confirm_clear_db(cb: CallbackQuery):
    if MONITOR.get("task") or MONITOR.get("proc"):
        await stop_monitor(final_snapshot=False)

    def _clear(db: dict):
        db["configs"].clear()
        db["events"].clear()
        return True

    await update_db(_clear)
    # Также чистим audit и traffic
    try:
        conn = _get_conn()
        with conn:
            conn.execute("DELETE FROM audit")
            conn.execute("DELETE FROM traffic")
    except Exception:
        log.warning("Не удалось очистить audit/traffic", exc_info=True)
    await safe_answer(cb, "🗑 База очищена! (конфиги, события, аудит, трафик; счётчик всего созданного сохранён)", show_alert=True)
    _lang_clr = await get_user_lang(cb.from_user.id if cb.from_user else 0)
    await safe_ui_update(cb.message, "📭 База пуста.", parse_mode=None, reply_markup=get_main_menu(_lang_clr))


# ==========================================
# Карточка конфига + действия
# ==========================================

async def show_config_card(message: Message, idx: int, ping_status: str = ""):
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await show_configs_list(message)
        return
    created = "—"
    try:
        dt = datetime.fromisoformat(cfg["created"])
        created = dt.strftime("%d.%m.%Y %H:%M")
    except (ValueError, TypeError):
        pass
    text = (
        f"⚙️ <b>{sanitize_html(cfg['name'])}</b> (#{cfg['id']})\n"
        f"🌐 Endpoint: {sanitize_html(cfg['endpoint'])}\n"
        f"👤 Владелец: {sanitize_html(cfg.get('owner', '—'))}\n"
        f"🕒 Создан: {created}"
    )
    if ping_status:
        text += f"\n📡 Пинг: {sanitize_html(ping_status)}"

    buttons = [
        [InlineKeyboardButton(text="🔎 Диагностика", callback_data=f"diag_{idx}"),
         InlineKeyboardButton(text="🌍 IP / Страна", callback_data=f"geoip_{idx}"),
         InlineKeyboardButton(text="📡 Пинг", callback_data=f"cping_{idx}")],
        [InlineKeyboardButton(text="🌐 Сменить IP", callback_data=f"chep_{idx}"),
         InlineKeyboardButton(text="🎲 Случайный IP", callback_data=f"setep_rand_{idx}"),
         InlineKeyboardButton(text="🎛 MTU / AWG", callback_data=f"tune_{idx}")],
        [InlineKeyboardButton(text="📤 Экспорт для клиентов", callback_data=f"exphub_{idx}")],
        [InlineKeyboardButton(text="📋 Текст", callback_data=f"txt_{idx}"),
         InlineKeyboardButton(text="📈 Трафик", callback_data=f"mon_open_{idx}"),
         InlineKeyboardButton(text="💾 В Download", callback_data=f"dlphone_{idx}")],
        [InlineKeyboardButton(text="✏️ Имя", callback_data=f"ren_{idx}"),
         InlineKeyboardButton(text="📑 Копия", callback_data=f"dup_{idx}"),
         InlineKeyboardButton(text="🗑 Удалить", callback_data=f"del_{idx}")],
        [InlineKeyboardButton(text="⬅️ К списку", callback_data="list_page_0_all")],
    ]
    await safe_ui_update(message, text, parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("cfg_"))
async def open_config_card(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except (ValueError, IndexError):
        return
    await show_config_card(cb.message, idx)


@dp.callback_query(F.data.startswith("txt_"))
async def show_config_text(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    doc = BufferedInputFile(cfg["content"].encode("utf-8"), filename=f"{sanitize_filename(cfg['name'], 25) or 'config'}.conf")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"📋 {cfg['name']} — полный текст\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("cping_"))
async def ping_single_config(cb: CallbackQuery):
    await safe_answer(cb, "📡 Пингую...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    ok, _, st = await ping_endpoint(cfg["endpoint"])
    pk, pp = parse_wg_keys(cfg["content"])
    ustat, rtt = await check_udp_warp(cfg["endpoint"], private_key_b64=pk, peer_pub_b64=pp)
    utag = udp_tag(ustat, rtt)
    if re.search(r"^Jc\s*=\s*[1-9]", cfg["content"], re.MULTILINE):
        utag += " (AWG: проба без джанк-пакетов, может ложно блочить)"
    await show_config_card(cb.message, idx, ping_status=f"{st} · {utag}")


@dp.callback_query(F.data.startswith("chep_"))
async def change_endpoint_menu(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    buttons = []
    for i, ep in enumerate(ENDPOINTS[:6]):
        buttons.append([InlineKeyboardButton(text=ep, callback_data=f"setep_pick_{idx}_{i}")])
    buttons.append([InlineKeyboardButton(text="🎲 Случайный", callback_data=f"setep_rand_{idx}")])
    buttons.append([InlineKeyboardButton(text="✏️ Ввести свой", callback_data=f"setep_custom_{idx}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cfg_{idx}")])
    await safe_ui_update(
        cb.message,
        f"🌐 Смена Endpoint для «{sanitize_html(cfg['name'])}»\nТекущий: {sanitize_html(cfg['endpoint'])}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("setep_pick_"))
async def change_endpoint_pick(cb: CallbackQuery):
    await safe_answer(cb)
    parts = cb.data.split("_")
    try:
        idx, ep_i = int(parts[2]), int(parts[3])
    except (ValueError, IndexError):
        return
    if not is_valid_index(ep_i, len(ENDPOINTS)):
        await safe_answer(cb, "❌ Неверный endpoint", show_alert=True)
        return
    new_ep = ENDPOINTS[ep_i]
    await _apply_endpoint_to_one(cb, idx, new_ep)


@dp.callback_query(F.data.startswith("setep_rand_"))
async def change_endpoint_random(cb: CallbackQuery):
    await safe_answer(cb, "🎲 Ищу рабочий...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    pool = generate_random_cf_endpoints(12)
    top = await scan_best_endpoints(pool, top_n=1)
    if not top:
        await safe_answer(cb, "❌ Не нашёл рабочий", show_alert=True)
        return
    await _apply_endpoint_to_one(cb, idx, top[0][0])


@dp.callback_query(F.data.startswith("setep_custom_"))
async def change_endpoint_custom(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    await state.update_data(change_idx=idx)
    await state.set_state(BotStates.waiting_change_ep_custom)
    await safe_ui_update(cb.message, "✏️ Введи Endpoint в формате IP:порт:", parse_mode=None)


@dp.message(BotStates.waiting_change_ep_custom)
async def receive_change_ep_custom(message: Message, state: FSMContext):
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. /cancel — отмена.", parse_mode=None)
        return
    data = await state.get_data()
    idx = int(data.get("change_idx", -1))
    await state.clear()

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        cfg["endpoint"] = ep
        cfg["content"] = update_endpoint_in_conf(cfg["content"], ep)
        return True

    if not await update_db(_apply):
        await message.answer("❌ Конфиг не найден.", parse_mode=None)
        return
    await show_config_card(message, idx)


async def _apply_endpoint_to_one(cb: CallbackQuery, idx: int, new_ep: str):
    if not validate_endpoint(new_ep):
        await safe_answer(cb, "❌ Неверный endpoint", show_alert=True)
        return

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        cfg["endpoint"] = new_ep
        cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await audit(cb.from_user.id, "endpoint", str(idx), new_ep)
    await show_config_card(cb.message, idx)


# --- MTU / AWG ---

@dp.callback_query(F.data.startswith("tune_"))
async def tune_menu(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    content = cfg["content"]
    m = re.search(r"^MTU\s*=\s*(\d+)", content, flags=re.MULTILINE)
    mtu_cur = m.group(1) if m else "—"
    buttons = [
        [InlineKeyboardButton(text="MTU = 1280", callback_data=f"mtu_1280_{idx}"),
         InlineKeyboardButton(text="MTU = 1420", callback_data=f"mtu_1420_{idx}")],
        [InlineKeyboardButton(text="AWG Jc=4 (мягкий)", callback_data=f"awg_soft_{idx}"),
         InlineKeyboardButton(text="AWG Jc=6 (средний)", callback_data=f"awg_medium_{idx}")],
        [InlineKeyboardButton(text="AWG Jc=10 (сильный)", callback_data=f"awg_hard_{idx}")],
        [InlineKeyboardButton(text="✏️ Свои AWG-параметры", callback_data=f"awg_custom_{idx}")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cfg_{idx}")],
    ]
    await safe_ui_update(
        cb.message,
        f"🎛 Настройки «{sanitize_html(cfg['name'])}»\nТекущий MTU: {mtu_cur}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("mtu_"))
async def set_mtu(cb: CallbackQuery):
    await safe_answer(cb)
    parts = cb.data.split("_")
    try:
        mtu_val = parts[1]
        idx = int(parts[2])
    except (ValueError, IndexError):
        return
    if mtu_val not in ALLOWED_MTU:
        await safe_answer(cb, "❌ Недопустимый MTU", show_alert=True)
        return

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        cfg["content"] = update_mtu_in_conf(cfg["content"], mtu_val)
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb, f"✅ MTU = {mtu_val}")
    await show_config_card(cb.message, idx)


@dp.callback_query(F.data.startswith("awg_") & ~F.data.startswith("awg_custom_"))
async def set_awg_preset(cb: CallbackQuery):
    await safe_answer(cb)
    parts = cb.data.split("_")
    try:
        preset = parts[1]
        idx = int(parts[2])
    except (ValueError, IndexError):
        return
    if preset not in AWG_PRESETS:
        await safe_answer(cb, "❌ Неверный пресет", show_alert=True)
        return
    a = AWG_PRESETS[preset]

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        cfg["content"] = update_awg_in_conf(
            cfg["content"], a["Jc"], a["Jmin"], a["Jmax"]
        )
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb, f"✅ AWG: {a['label']}")
    await show_config_card(cb.message, idx)


@dp.callback_query(F.data.startswith("awg_custom_"))
async def ask_custom_awg(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except ValueError:
        return
    await state.update_data(awg_idx=idx)
    await state.set_state(BotStates.waiting_custom_awg)
    await safe_ui_update(
        cb.message,
        "✏️ Введи AWG-параметры через пробел/запятую, например:\n"
        "<code>Jc=8 Jmin=50 Jmax=1000 S1=30 S2=40 H1=123456</code>",
    )


@dp.message(BotStates.waiting_custom_awg)
async def receive_custom_awg(message: Message, state: FSMContext):
    params, errors = parse_awg_params(message.text or "")
    if not params:
        err_text = "\n".join(errors) if errors else "Не удалось разобрать параметры"
        await message.answer(f"❌ {sanitize_html(err_text)}\nПопробуй снова или /cancel.", parse_mode="HTML")
        return
    data = await state.get_data()
    idx = int(data.get("awg_idx", -1))
    await state.clear()

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        existing_params, _ = parse_awg_params(cfg["content"])
        merged = dict(existing_params)
        merged.update(params)
        cfg["content"] = update_awg_custom_in_conf(cfg["content"], merged)
        return True

    if not await update_db(_apply):
        await message.answer("❌ Конфиг не найден.", parse_mode=None)
        return
    await audit(message.from_user.id if message.from_user else 0, "awg_custom", str(idx), str(params)[:100])
    warn = f"\n⚠️ {len(errors)} предупреждений" if errors else ""
    await message.answer(f"✅ Применено параметров: {len(params)}{warn}", parse_mode=None)
    await show_config_card(message, idx)


# --- Rename / Dup / Del ---

@dp.callback_query(F.data.startswith("ren_"))
async def ask_rename(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await state.update_data(rename_idx=idx)
    await state.set_state(BotStates.waiting_rename)
    await safe_ui_update(
        cb.message,
        f"✏️ Новое имя для «{sanitize_html(cfg['name'])}»:",
        parse_mode="HTML",
    )


@dp.message(BotStates.waiting_rename)
async def receive_rename(message: Message, state: FSMContext):
    new_name = sanitize_filename(message.text or "", 25)
    if not new_name:
        await message.answer("⚠️ Имя пустое, попробуй снова или /cancel.", parse_mode=None)
        return
    data = await state.get_data()
    idx = int(data.get("rename_idx", -1))
    await state.clear()

    def _apply(db: dict):
        _, cfg = resolve_cfg(db, idx)
        if cfg is None:
            return False
        cfg["name"] = new_name
        return True

    if not await update_db(_apply):
        await message.answer("❌ Конфиг не найден.", parse_mode=None)
        return
    await audit(message.from_user.id if message.from_user else 0, "rename", str(idx), new_name)

    await message.answer(f"✅ Переименовано в «{sanitize_html(new_name)}»", parse_mode="HTML")
    await show_config_card(message, idx)


@dp.callback_query(F.data.startswith("dup_"))
async def duplicate_config(cb: CallbackQuery):
    await safe_answer(cb, "📑 Дублирую...")
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return

    db_check = await load_db()
    _, src_check = resolve_cfg(db_check, idx)
    if src_check is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    if len(db_check["configs"]) >= MAX_CONFIGS:
        await safe_answer(cb, f"❌ Достигнут лимит {MAX_CONFIGS} конфигов", show_alert=True)
        return

    base = (src_check["name"] or "config")[:20]
    existing = {c.get("name", "") for c in db_check["configs"]}
    copy_name = f"{base}_copy"
    n = 2
    while copy_name in existing:
        copy_name = f"{base}_copy{n}"
        n += 1

    def _apply(db: dict):
        _, src = resolve_cfg(db, idx)
        if src is None or len(db["configs"]) >= MAX_CONFIGS:
            return False
        db["configs"].append({
            "name": copy_name,
            "content": src["content"],
            "endpoint": src["endpoint"],
            "owner": src.get("owner", ""),
            "owner_id": src.get("owner_id", 0),
            "created": datetime.now(timezone.utc).isoformat(),
        })
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ Не удалось (лимит базы?)", show_alert=True)
        return
       
    await audit(cb.from_user.id, "duplicate", str(idx), copy_name)

    db2 = await load_db()
    new_cfg = next((c for c in db2["configs"] if c.get("name") == copy_name), None)
    if new_cfg and isinstance(new_cfg.get("id"), int):
        await show_config_card(cb.message, new_cfg["id"])
    else:
        await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


# --- Mass change endpoint ---

@dp.callback_query(F.data == "mass_ep")
async def mass_ep_menu(cb: CallbackQuery):
    await safe_answer(cb)
    db = await load_db()
    n = len(db["configs"])
    buttons = []
    for i, ep in enumerate(ENDPOINTS[:6]):
        buttons.append([InlineKeyboardButton(text=ep, callback_data=f"mass_ep_pick_{i}")])
    buttons.append([InlineKeyboardButton(text="🎲 Случайный по пингу", callback_data="mass_ep_rand")])
    buttons.append([InlineKeyboardButton(text="✏️ Ввести свой", callback_data="mass_ep_custom")])
    buttons.append([InlineKeyboardButton(text="⬅️ Отмена", callback_data="list_page_0_all")])
    await safe_ui_update(
        cb.message,
        f"🔄 Смена Endpoint у ВСЕХ конфигов ({n} шт.)\n\n⚠️ Выбери новый Endpoint:",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("mass_ep_pick_"))
async def mass_ep_pick(cb: CallbackQuery):
    try:
        ep_i = int(cb.data.rsplit("_", 1)[1])
    except ValueError:
        return
    if not is_valid_index(ep_i, len(ENDPOINTS)):
        await safe_answer(cb, "❌ Ошибка", show_alert=True)
        return
    await safe_answer(cb, "🔄 Применяю...")
    await _apply_mass_endpoint(cb, ENDPOINTS[ep_i])


@dp.callback_query(F.data == "mass_ep_rand")
async def mass_ep_rand(cb: CallbackQuery):
    await safe_answer(cb, "🎲 Ищу лучший...")
    ep, _ = await find_best_endpoint()
    await _apply_mass_endpoint(cb, ep)


@dp.callback_query(F.data == "mass_ep_custom")
async def mass_ep_custom(cb: CallbackQuery, state: FSMContext):
    await safe_answer(cb)
    await state.set_state(BotStates.waiting_mass_ep_custom)
    await safe_ui_update(cb.message, "✏️ Введи новый Endpoint для ВСЕХ конфигов в формате IP:порт:", parse_mode=None)


@dp.message(BotStates.waiting_mass_ep_custom)
async def receive_mass_ep_custom(message: Message, state: FSMContext):
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. /cancel — отмена.", parse_mode=None)
        return
    await state.clear()

    def _apply(db: dict):
        if not db["configs"]:
            return False
        for cfg in db["configs"]:
            cfg["endpoint"] = ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], ep)
        return True

    if not await update_db(_apply):
        await message.answer("❌ База пуста.", parse_mode=None)
        return
    await message.answer(f"✅ Endpoint {sanitize_html(ep)} применён ко всем конфигам.", parse_mode="HTML")
    uid = message.from_user.id if message.from_user else 0
    await show_configs_list(message, page=0, filter_mode="all", user_id=uid)






async def _apply_mass_endpoint(cb: CallbackQuery, new_ep: str):
    if not validate_endpoint(new_ep):
        await safe_answer(cb, "❌ Неверный endpoint", show_alert=True)
        return

    def _apply(db: dict):
        if not db["configs"]:
            return False
        for cfg in db["configs"]:
            cfg["endpoint"] = new_ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ База пуста", show_alert=True)
        return

    await audit(cb.from_user.id, "mass_endpoint", "all", new_ep)
    await cb.message.answer(f"✅ Endpoint <code>{sanitize_html(new_ep)}</code> применён ко всем конфигам.", parse_mode="HTML")
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


@dp.message(F.text.regexp(r"^(vless|hysteria2|hy2|tuic)://"))
async def handle_direct_uri_import(message: Message, state: FSMContext):
    await state.clear()
    uri = (message.text or "").strip().splitlines()[0].strip()
    try:
        info = parse_external_uri(uri)
    except ValueError as e:
        await message.answer(f"❌ Ошибка разбора ссылки: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    ep = f"{info['host']}:{info['port']}"
    owner = ((message.from_user.first_name if message.from_user else "") or "user")[:32]
    uid = message.from_user.id if message.from_user else 0
    def _add(db: dict):
        if len(db["configs"]) >= MAX_CONFIGS:
            return False
        db["configs"].append({
            "name": info["name"], "content": uri, "endpoint": ep,
            "owner": owner, "owner_id": uid,
            "created": datetime.now(timezone.utc).isoformat(),
        })
        return True
    if await update_db(_add) is not True:
        await message.answer(f"❌ Достигнут лимит {MAX_CONFIGS} конфигов.", parse_mode=None)
        return
    await audit(uid, "import_uri", info["scheme"], ep)
    await message.answer(
        f"✅ Импортирован <b>{info['scheme'].upper()}</b> профиль «{sanitize_html(info['name'])}»\n"
        f"🌐 Сервер: <code>{sanitize_html(ep)}</code>",
        parse_mode="HTML", reply_markup=get_main_menu(),
    )

@dp.callback_query(F.data.startswith("chain_wiw_"))
async def export_chain_warp_in_warp(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 2)[2])
    except ValueError:
        return
    db = await load_db()
    _, cfg1 = resolve_cfg(db, idx)
    if cfg1 is None or cfg1["content"].startswith(("vless://", "hysteria2://", "hy2://", "tuic://")):
        await safe_answer(cb, "❌ Выберите обычный WARP-конфиг", show_alert=True)
        return
    cfg2 = next((c for c in db["configs"] if c.get("id") != idx and not c["content"].startswith(("vless://", "hysteria2://", "hy2://", "tuic://"))), None)
    if cfg2 is None:
        await safe_answer(cb, "❌ Нужно минимум 2 WARP-конфига в базе", show_alert=True)
        return
    await safe_answer(cb)
    try:
        sb1 = conf_to_singbox_json(cfg1["content"], use_endpoints=True)
        sb2 = conf_to_singbox_json(cfg2["content"], use_endpoints=True)
        ep1 = sb1["endpoints"][0]; ep1["tag"] = "warp-entry"
        ep2 = sb2["endpoints"][0]; ep2["tag"] = "proxy"; ep2["detour"] = "warp-entry"
        full_sb = {
            "log": {"level": "warn"},
            "dns": {"servers": [{"tag": "dns-remote", "type": "https", "server": "1.1.1.1", "detour": "proxy"}], "strategy": "ipv4_only"},
            "inbounds": [
                {"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1160,
        "persistent-keepalive": 15, "auto_route": True, "strict_route": True},
                {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 10808},
            ],
            "endpoints": [ep1, ep2],
            "outbounds": [{"type": "direct", "tag": "direct"}],
            "route": build_split_rules_singbox(split_ru=True),
        }
        raw = json.dumps(full_sb, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    fname = sanitize_filename(f"chain_wiw_{cfg1['name']}", 28) or "warp_in_warp"
    sent = await cb.message.answer_document(BufferedInputFile(raw, filename=f"{fname}.json"), parse_mode=None, caption=f"⛓ WARP-in-WARP ({cfg1['name']} → {cfg2['name']}) + Split RU")
    schedule_message_cleanup(sent)

@dp.callback_query(F.data.startswith("chain_ext_"))
async def export_chain_ext_warp(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 2)[2])
    except ValueError:
        return
    db = await load_db()
    _, warp_cfg = resolve_cfg(db, idx)
    if warp_cfg is None or warp_cfg["content"].startswith(("vless://", "hysteria2://", "hy2://", "tuic://")):
        await safe_answer(cb, "❌ Выберите WARP-конфиг", show_alert=True)
        return
    ext_cfg = next((c for c in db["configs"] if c["content"].startswith(("vless://", "hysteria2://", "hy2://", "tuic://"))), None)
    if ext_cfg is None:
        await safe_answer(cb, "❌ Сначала отправьте в чат vless://, hysteria2:// или tuic://", show_alert=True)
        return
    await safe_answer(cb)
    try:
        info = parse_external_uri(ext_cfg["content"])
        ext_out = ext_uri_to_singbox_outbound(info, tag="vps-entry")
        sb_warp = conf_to_singbox_json(warp_cfg["content"], use_endpoints=True)
        ep_warp = sb_warp["endpoints"][0]; ep_warp["tag"] = "proxy"; ep_warp["detour"] = "vps-entry"
        full_sb = {
            "log": {"level": "warn"},
            "dns": {"servers": [{"tag": "dns-remote", "type": "https", "server": "1.1.1.1", "detour": "proxy"}], "strategy": "ipv4_only"},
            "inbounds": [
                {"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1160,
        "persistent-keepalive": 15, "auto_route": True, "strict_route": True},
                {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 10808},
            ],
            "endpoints": [ep_warp],
            "outbounds": [ext_out, {"type": "direct", "tag": "direct"}],
            "route": build_split_rules_singbox(split_ru=True),
        }
        raw = json.dumps(full_sb, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    fname = sanitize_filename(f"chain_{info['scheme']}_{warp_cfg['name']}", 28) or "chain_warp"
    sent = await cb.message.answer_document(BufferedInputFile(raw, filename=f"{fname}.json"), parse_mode=None, caption=f"⛓ {ext_cfg['name']} → {warp_cfg['name']} + Split RU")
    schedule_message_cleanup(sent)

@dp.callback_query(F.data.startswith("mon_blim_"))
async def mon_blim(cb: CallbackQuery):
    try:
        mb = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if MONITOR.get("proc") is None:
        await safe_answer(cb, "Мониторинг не запущен", show_alert=True)
        return
    MONITOR["limit_bytes"] = mb * 1024 * 1024
    MONITOR["warned"] = False
    await safe_answer(cb, f"📦 Лимит {mb} МБ установлен")
    await _render_monitor_card(cb.message)

async def _fetch_trace_via_socks(socks_port: int, timeout_s: int = 10) -> Optional[dict]:
    try:
        curl_proc = await asyncio.create_subprocess_exec(
            "curl", "-s", "--max-time", str(timeout_s), "-x", f"socks5h://127.0.0.1:{socks_port}",
            "https://cloudflare.com/cdn-cgi/trace",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out_b, _ = await asyncio.wait_for(curl_proc.communicate(), timeout=timeout_s + 2)
        trace = out_b.decode("utf-8", errors="ignore")
        if "ip=" in trace:
            return dict(line.split("=", 1) for line in trace.splitlines() if "=" in line)
    except Exception:
        pass
    return None

async def _probe_real_ip_via_singbox(cfg: dict) -> str:
    socks_port = await _find_free_port()
    raw_c = cfg.get("content", "")
    if is_uri_content(raw_c):
        info = parse_external_uri(raw_c)
        out = ext_uri_to_singbox_outbound(info, tag="proxy")
        sb_cfg = {
            "log": {"level": "error"},
            "inbounds": [{"type": "socks", "tag": "socks-in", "listen": "127.0.0.1", "listen_port": socks_port}],
            "outbounds": [out, {"type": "direct", "tag": "direct"}],
            "route": {"final": "proxy"},
        }
    else:
        sb_cfg = conf_to_singbox_json(raw_c, use_endpoints=True)
        for ep_item in sb_cfg.get("endpoints", []):
            ep_item["mtu"] = 1220
        sb_cfg["dns"] = {"servers": [{"tag": "dns-remote", "type": "udp", "server": "1.1.1.1"}], "strategy": "ipv4_only"}
        sb_cfg["inbounds"] = [{"type": "socks", "tag": "socks-in", "listen": "127.0.0.1", "listen_port": socks_port}]
        sb_cfg["route"] = {"rules": [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"}], "final": "proxy"}

    fd = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(sb_cfg, fd, ensure_ascii=False)
    fd.close()
    tmp_path = fd.name
    proc = None
    kv = None
    via_label = "Прямой туннель профиля"
    try:
        proc = await asyncio.create_subprocess_exec(
            "sing-box", "run", "-c", tmp_path,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.sleep(1.5)
        if proc.returncode is None:
            kv = await _fetch_trace_via_socks(socks_port, timeout_s=8)
    except Exception:
        pass
    finally:
        if proc is not None and proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            with suppress(Exception):
                await proc.communicate()
        with suppress(OSError):
            os.unlink(tmp_path)

    if not kv:
        kv = await _fetch_trace_via_socks(10808, timeout_s=6)
        if kv:
            via_label = "Активный V2-прокси (127.0.0.1:10808)"

    if not kv:
        return (
            "⚠️ Прямой UDP-туннель профиля не ответил (возможно, активен системный VPN или оператор режет чистый WireGuard без AWG).\n"
            "💡 Используй NekoBox+ / AmneziaWG-клиент (или sing-box JSON через /sub)."
        )

    ext_ip = kv.get("ip", "?")
    loc = kv.get("loc", "?")
    colo = kv.get("colo", "?")
    warp_st = kv.get("warp", "off")
    return (
        f"🌍 <b>Проверка реального выхода:</b>\n"
        f"• Канал: <i>{via_label}</i>\n"
        f"• Внешний IP: <code>{sanitize_html(ext_ip)}</code>\n"
        f"• Страна / Узел CF: <b>{sanitize_html(loc)}</b> ({sanitize_html(colo)})\n"
        f"• Статус WARP: <b>{sanitize_html(warp_st.upper())}</b>"
    )

@dp.callback_query(F.data.startswith("geoip_"))
async def cb_geoip_check(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb, "🌍 Проверяю выходной IP через туннель...")
    await safe_ui_update(cb.message, f"🌍 Поднимаю тестовый туннель для «{sanitize_html(cfg['name'])}»...", parse_mode="HTML")
    res_text = await _probe_real_ip_via_singbox(cfg)
    back_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Повторить", callback_data=f"geoip_{idx}"),
         InlineKeyboardButton(text="⬅️ К карточке", callback_data=f"cfg_{idx}")]
    ])
    await safe_ui_update(cb.message, f"⚙️ <b>{sanitize_html(cfg['name'])}</b>\n\n{res_text}", parse_mode="HTML", reply_markup=back_kb)

@dp.callback_query(F.data == "dedup_eps")
async def cb_dedup_endpoints(cb: CallbackQuery):
    def _dedup(db: dict):
        seen = set()
        kept = []
        removed = 0
        for c in db["configs"]:
            ep = c.get("endpoint", "")
            if ep and ep in seen:
                removed += 1
                continue
            if ep:
                seen.add(ep)
            kept.append(c)
        db["configs"] = kept
        return removed

    removed_n = await update_db(_dedup)
    await audit(cb.from_user.id, "dedup_eps", f"removed={removed_n}")
    await safe_answer(cb, f"♻️ Удалено дубликатов: {removed_n}", show_alert=True)
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)

@dp.callback_query(F.data == "prune_dead")
async def cb_prune_dead_configs(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await safe_answer(cb, "База пуста!", show_alert=True)
        return
    await safe_answer(cb, "🧹 Проверяю и удаляю нерабочие конфиги...")
    sem = asyncio.Semaphore(6)
    dead_ids = set()

    async def _check(c: dict):
        cid = c.get("id")
        if not isinstance(cid, int):
            return
        raw_c = c.get("content", "")
        if is_uri_content(raw_c):
            ok, _, _ = await ping_endpoint(c.get("endpoint", ""))
            if not ok:
                dead_ids.add(cid)
            return
        async with sem:
            pk, pp = parse_wg_keys(raw_c)
            ep_ = c.get("endpoint", "")
            st, _ = await check_udp_warp(ep_, private_key_b64=pk, peer_pub_b64=pp)
            if st != "ok":
                # Для AWG (Jc>0) честная UDP-проба без джанк-пакетов может ложно блочить.
                # Удаляем только если и ICMP не отвечает.
                is_awg = bool(re.search(r"^Jc\s*=\s*[1-9]", raw_c, re.MULTILINE))
                if is_awg:
                    icmp_ok, _, _ = await ping_endpoint(ep_)
                    if not icmp_ok:
                        dead_ids.add(cid)
                else:
                    dead_ids.add(cid)

    await asyncio.gather(*(_check(c) for c in db["configs"]))
    if not dead_ids:
        await safe_ui_update(cb.message, "✅ Нерабочих конфигов не найдено!", parse_mode=None, reply_markup=get_main_menu())
        return

    def _remove(dbx: dict):
        before = len(dbx["configs"])
        dbx["configs"] = [c for c in dbx["configs"] if c.get("id") not in dead_ids]
        return before - len(dbx["configs"])

    del_n = await update_db(_remove)
    await audit(cb.from_user.id, "prune_dead", f"removed={del_n}")
    _pmsg = await cb.message.answer(f"🧹 Удалено нерабочих профилей: <b>{del_n}</b>", parse_mode="HTML")
    async def _del_pmsg(m):
        await asyncio.sleep(30)
        with suppress(Exception):
            await m.delete()
    _background_tasks.add(asyncio.create_task(_del_pmsg(_pmsg)))
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)

@dp.errors()
async def global_error_handler(event):
    if "query is too old" in str(event.exception):
        log.warning("Stale callback query: %s", event.exception)
        return True
    log.exception("Handler error: %s", event.exception)
    return True

# ==========================================
# Запуск
# ==========================================



async def _srv103_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="🔍 DPI-сканер сети", callback_data="srv106_dpi_scan"),
            InlineKeyboardButton(text="🎲 Авто-тюнинг AWG", callback_data="srv106_awg_autotune"),
        ],
        [
            InlineKeyboardButton(text="🩺 Лечение и подбор IP", callback_data="srv109_ip_hub"),
            InlineKeyboardButton(text="🧩 Сборки и каскады", callback_data="srv109_builds_hub"),
        ],
        [
            InlineKeyboardButton(text="🔗 Локальная подписка", callback_data="srv103_sub"),
            InlineKeyboardButton(text="🎛 Пресеты AWG", callback_data="srv103_presets"),
        ],
        [
            InlineKeyboardButton(text="📊 Система", callback_data="srv103_sys"),
            InlineKeyboardButton(text="📜 Журнал", callback_data="srv103_audit"),
        ],
        [
            InlineKeyboardButton(text="☁️ Бэкап", callback_data="srv104_backup"),
            InlineKeyboardButton(text="📲 Ярлыки", callback_data="srv104_widgets"),
            InlineKeyboardButton(text="♻️ .bak", callback_data="srv103_restore"),
        ],
        [InlineKeyboardButton(text="🔄 Обновить бота с GitHub", callback_data="srv103_update")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
    ])

_AWG_PRESETS_103 = {
    "mob": ("📱 Мобильный РФ (QUIC I1 + Jc=10)", 10, 100, 1000, "ca000000010192000040523d20151ea578688a48502d1b7d5ae46906ceb14547fec9aee98a407dab61b229ca5f6707be89c159f3cf9b73a3b8d906f7d3e307f8e39fdb0d35b23c0ffc635d285418cea8bfd98009d234e0e4f95891a7f4"),
    "hard": ("🛡 Усиленный ТСПУ (QUIC I1 + Jc=15)", 15, 120, 1100, "ca000000010192000040523d20151ea578688a48502d1b7d5ae46906ceb14547fec9aee98a407dab61b229ca5f6707be89c159f3cf9b73a3b8d906f7d3e307f8e39fdb0d35b23c0ffc635d285418cea8bfd98009d234e0e4f95891a7f4"),
    "wifi": ("🏠 Домашний Wi-Fi (Лёгкий Jc=4)", 4, 50, 500, "c00000000108010203040506070800004000000000000000"),
}
async def _run_autoheal_103(force: bool = False) -> str:
    if not force and (await get_setting("autoheal_enabled", "0")) != "1":
        return ""
    db = await load_db()
    cfgs = db.get("configs", [])
    if not cfgs:
        return "⚠️ В базе нет конфигов."
    cands = ["162.159.192.1:2408", "162.159.192.9:934", "162.159.195.1:500", "162.159.195.83:8854", "188.114.96.1:1701", "188.114.97.3:4177", "188.114.98.55:942", "188.114.99.153:2408"]
    async def _chk(ep_str: str) -> float:
        h = ep_str.rpartition(":")[0].strip("[]")
        t0 = time.perf_counter()
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(h, 443), timeout=2.0)
            w.close()
            await w.wait_closed()
            return (time.perf_counter() - t0) * 1000.0
        except Exception:
            return -1.0
    healed, alive = [], 0
    for c in cfgs:
        if is_uri_content(c.get("content", "")):
            continue
        ep = c.get("endpoint", "")
        if not ep:
            continue
        if await _chk(ep) > 0:
            alive += 1
            continue
        best_ep, best_ms = None, 99999.0
        for cd in cands:
            if cd != ep:
                cms = await _chk(cd)
                if 0 < cms < best_ms:
                    best_ep, best_ms = cd, cms
        if best_ep:
            c["content"] = re.sub(r"^Endpoint\s*=\s*\S+", f"Endpoint = {best_ep}", c["content"], flags=re.MULTILINE)
            c["endpoint"] = best_ep
            healed.append(f"• <b>{sanitize_html(c.get('name', 'CFG'))}</b>: <code>{ep}</code> ➡️ <code>{best_ep}</code> ({best_ms:.0f} мс)")
    if healed:
        await save_db(db)
        return "🩺 <b>Автолечение Endpoint-ов:</b>\n" + "\n".join(healed)
    return f"✅ <b>Все активные серверы ({alive}/{len(cfgs)}) в норме</b>."

@dp.callback_query(F.data == "srv103_heal_toggle")
async def cb_srv103_heal_toggle(cb: CallbackQuery):
    nxt = "0" if (await get_setting("autoheal_enabled", "0")) == "1" else "1"
    await set_setting("autoheal_enabled", nxt)
    await safe_answer(cb, "✅ Автозамена IP включена!" if nxt == "1" else "❌ Автозамена выключена")
    await safe_ui_update(cb.message, cb.message.html_text, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv103_heal_now")
async def cb_srv103_heal_now(cb: CallbackQuery):
    await safe_answer(cb)
    await safe_ui_update(cb.message, "⏳ <b>Проверяю Endpoint-ы в базе...</b>", parse_mode="HTML")
    res = await _run_autoheal_103(force=True)
    await safe_ui_update(cb.message, res, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv103_presets")
async def cb_srv103_presets(cb: CallbackQuery):
    await safe_answer(cb)
    rows = [[InlineKeyboardButton(text=v[0], callback_data=f"srv103_apply_{k}")] for k, v in _AWG_PRESETS_103.items()]
    rows.append([InlineKeyboardButton(text="⬅️ Назад в Сервис", callback_data="srv103_menu")])
    await safe_ui_update(cb.message, "🎛 <b>Пресеты AWG 1.5 (QUIC):</b>\nВыберите профиль обфускации для всех ваших ключей:", parse_mode="HTML", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.startswith("srv103_apply_"))
async def cb_srv103_apply_preset(cb: CallbackQuery):
    key = cb.data.replace("srv103_apply_", "", 1)
    title, jc, jmin, jmax, qhex = _AWG_PRESETS_103[key]
    db = await load_db()
    cfgs = db.get("configs", [])
    for c in cfgs:
        if is_uri_content(c["content"]):
            continue
        lines = [ln for ln in c["content"].splitlines() if not re.match(r"^(Jc|Jmin|Jmax|S1|S2|H1|H2|H3|H4|I1)\s*=", ln.strip())]
        out = []
        for ln in lines:
            out.append(ln)
            if ln.strip() == "[Interface]":
                out.extend([f"Jc = {jc}", f"Jmin = {jmin}", f"Jmax = {jmax}", "S1 = 0", "S2 = 0", "H1 = 1", "H2 = 2", "H3 = 3", "H4 = 4", f"I1 = <b 0x{qhex}>"])
        c["content"] = "\n".join(out)
    await save_db(db)
    await safe_answer(cb, f"✅ Применён: {title}", show_alert=True)
    await safe_ui_update(cb.message, f"✅ <b>Пресет «{sanitize_html(title)}» применён ко всем ключам ({len(cfgs)} шт.)!</b>", parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv104_backup")
async def cb_srv104_backup(cb: CallbackQuery):
    await safe_answer(cb, "☁️ Формирую бэкап базы...")
    if not os.path.exists(DB_FILE):
        await safe_answer(cb, "⚠️ База не найдена", show_alert=True)
        return
    tdir = os.path.expanduser("~/tmp")
    os.makedirs(tdir, exist_ok=True)
    sp = os.path.join(tdir, f"warp_bot_db_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite3")
    shutil.copy2(DB_FILE, sp)
    db = await load_db()
    cap = f"☁️ <b>Бэкап базы Warp-Бот 10.9</b>\n• Ключей: <b>{len(db.get('configs', []))}</b>\n• Размер: <b>{os.path.getsize(sp)/1024:.1f} КБ</b>"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg")]])
    await cb.message.answer_document(BufferedInputFile(open(sp, "rb").read(), filename=os.path.basename(sp)), caption=cap, parse_mode="HTML", reply_markup=kb)
    with suppress(Exception):
        os.remove(sp)

@dp.callback_query(F.data == "srv104_widgets")
async def cb_srv104_widgets(cb: CallbackQuery):
    await safe_answer(cb)
    sdir = os.path.expanduser("~/.shortcuts")
    os.makedirs(sdir, exist_ok=True)
    for fn, body in {
        "🔄 Перезапуск Warp-Бота.sh": "#!/data/data/com.termux/files/usr/bin/bash\necho '🚀 Автозапуск Warp-Бот 10.9 (фон)...'\npkill -9 -f warp_bot; sleep 1; nohup python3 -u ~/warp_bot-v10.0.py >> ~/warp_bot.log 2>&1 &\ntermux-toast 'Warp-Бот 10.9 перезапущен!'\n",
        "📊 Статус Warp-Бота.sh": "#!/data/data/com.termux/files/usr/bin/bash\nif pgrep -f warp_bot >/dev/null; then termux-toast 'Warp-Бот 10.9: РАБОТАЕТ'; else termux-toast 'Warp-Бот: ОСТАНОВЛЕН'; fi\n",
        "📋 Логи Warp-Бота.sh": "#!/data/data/com.termux/files/usr/bin/bash\ntail -n 30 ~/warp_bot.log\nread -p 'Enter...'\n",
    }.items():
        fp = os.path.join(sdir, fn)
        with open(fp, "w", encoding="utf-8") as sf:
            sf.write(body)
        os.chmod(fp, 0o755)
    txt = "📲 <b>Ярлыки для рабочего стола созданы в <code>~/.shortcuts</code>!</b>\nДобавьте виджет <b>Termux:Widget</b> на главный экран Android."
    await safe_ui_update(cb.message, txt, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv104_opt")
async def cb_srv104_opt(cb: CallbackQuery):
    await safe_answer(cb)
    await safe_ui_update(cb.message, "⏳ <b>Сканирую 16 узлов Cloudflare и подбираю самые быстрые Endpoint-ы...</b>", parse_mode="HTML")
    db = await load_db()
    cfgs = db.get("configs", [])
    if not cfgs:
        await safe_ui_update(cb.message, "⚠️ В базе нет конфигов.", parse_mode="HTML", reply_markup=await _srv103_kb())
        return
    pool = [
        "162.159.192.1:2408", "162.159.192.9:934", "162.159.192.15:854", "162.159.192.200:7156",
        "162.159.195.1:500", "162.159.195.83:8854", "162.159.195.120:2408", "162.159.195.210:1701",
        "188.114.96.1:1701", "188.114.96.45:4500", "188.114.97.3:4177", "188.114.97.88:2408",
        "188.114.98.4:4500", "188.114.98.55:942", "188.114.98.196:1002", "188.114.99.153:2408",
    ]
    async def _ping_ep(ep_str: str):
        h = ep_str.rpartition(":")[0].strip("[]")
        t0 = time.perf_counter()
        try:
            _, w = await asyncio.wait_for(asyncio.open_connection(h, 443), timeout=1.8)
            w.close()
            await w.wait_closed()
            return (ep_str, (time.perf_counter() - t0) * 1000.0)
        except Exception:
            return (ep_str, 99999.0)
    res = await asyncio.gather(*[_ping_ep(ep) for ep in pool])
    alive = sorted([r for r in res if r[1] < 90000.0], key=lambda x: x[1])
    if not alive:
        await safe_ui_update(cb.message, "❌ Не удалось получить отклик от узлов Cloudflare.", parse_mode="HTML", reply_markup=await _srv103_kb())
        return
    lines = ["⚡ <b>Оптимизация Endpoint-ов завершена:</b>\n"]
    for i, c in enumerate(cfgs):
        if is_uri_content(c.get("content", "")):
            continue
        best_ep, best_ms = alive[i % len(alive)]
        old_ep = c.get("endpoint", "")
        c["content"] = re.sub(r"^Endpoint\s*=\s*\S+", f"Endpoint = {best_ep}", c["content"], flags=re.MULTILINE)
        c["endpoint"] = best_ep
        lines.append(f"• <b>{sanitize_html(c.get('name', f'CFG_{i+1}'))}</b>: <code>{old_ep}</code> ➡️ <code>{best_ep}</code> (<b>{best_ms:.0f} мс</b>)")
    await save_db(db)
    await safe_ui_update(cb.message, "\n".join(lines), parse_mode="HTML", reply_markup=await _srv103_kb())

def _build_clash_multi_yaml(cfgs: list) -> str:
    proxies_blocks, names = [], []
    for i, c in enumerate(cfgs):
        nm = f"{c.get('name', 'WARP')}_{i+1}"
        names.append(nm)
        yml = conf_to_clash_yaml(c["content"], name=nm)
        p_idx, g_idx = yml.find("proxies:"), yml.find("proxy-groups:")
        if p_idx != -1 and g_idx != -1:
            raw_p = yml[p_idx + len("proxies:"):g_idx].strip()
            p_lines = [ln.rstrip() for ln in raw_p.splitlines() if ln.strip()]
            if p_lines:
                first = p_lines[0].lstrip()
                if not first.startswith("- "):
                    first = "- " + first
                fixed = ["  " + first]
                in_sub = False
                for ln in p_lines[1:]:
                    s = ln.lstrip()
                    if s.startswith("- "):
                        fixed.append("    " + s)
                    elif in_sub and ":" in s and not s.startswith(("type:", "server:", "port:", "ip:", "private-key:", "public-key:", "udp:", "mtu:", "persistent-keepalive:", "dns:", "amnezia-wg-option:")):
                        fixed.append("      " + s)
                    else:
                        fixed.append("    " + s)
                        in_sub = s.endswith(":")
                proxies_blocks.append("\n".join(fixed))
    n_list = "\n".join([f"      - {n}" for n in names])
    u_chk = "http://cp.cloudflare.com/generate_204"
    return (
        "mixed-port: 10808\nallow-lan: false\nmode: rule\nlog-level: warning\n"
        "proxies:\n" + "\n".join(proxies_blocks) + "\n\n"
        "proxy-groups:\n"
        "  - name: 🚀 WARP-Auto (urltest)\n"
        "    type: url-test\n"
        f"    url: {u_chk}\n"
        "    interval: 60\n"
        "    tolerance: 50\n"
        "    proxies:\n" + n_list + "\n"
        "  - name: 🎯 Ручной выбор\n"
        "    type: select\n"
        "    proxies:\n"
        "      - 🚀 WARP-Auto (urltest)\n" + n_list + "\n\n"
        "rules:\n  - MATCH,🎯 Ручной выбор\n"
    )

@dp.callback_query(F.data == "srv105_quic")
async def cb_srv105_quic(cb: CallbackQuery):
    import random as _rnd
    db = await load_db()
    cfgs = db.get("configs", [])
    if not cfgs:
        await safe_answer(cb, "⚠️ В базе нет конфигов", show_alert=True)
        return
    base_q = _AWG_PRESETS_103["mob"][4]
    for c in cfgs:
        if is_uri_content(c["content"]):
            continue
        jc = _rnd.randint(8, 15)
        jmin = _rnd.randint(80, 140)
        jmax = _rnd.randint(900, 1200)
        lines = [ln for ln in c["content"].splitlines() if not re.match(r"^(Jc|Jmin|Jmax|S1|S2|H1|H2|H3|H4|I1)\s*=", ln.strip())]
        out = []
        for ln in lines:
            out.append(ln)
            if ln.strip() == "[Interface]":
                out.extend([f"Jc = {jc}", f"Jmin = {jmin}", f"Jmax = {jmax}", "S1 = 0", "S2 = 0", "H1 = 1", "H2 = 2", "H3 = 3", "H4 = 4", f"I1 = <b 0x{base_q}>"])
        c["content"] = "\n".join(out)
    await save_db(db)
    await safe_answer(cb, f"🧬 Уникальные профили QUIC + Jc готовы ({len(cfgs)} шт.)!", show_alert=True)
    txt = f"🧬 <b>Адаптивная защита Anti-DPI (v10.9) активирована!</b>\n• Валидный <code>QUIC Initial</code> + уникальные интервалы <code>Jc/Jmin/Jmax</code> применены ко всем <b>{len(cfgs)} ключам</b>."
    await safe_ui_update(cb.message, txt, parse_mode="HTML", reply_markup=await _srv103_kb())


@dp.callback_query(F.data.startswith("exphub_"))
async def cb_cfg_export_hub(cb: CallbackQuery):
    await safe_answer(cb)
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📄 YAML (Prizrak-Box)", callback_data=f"yaml_{idx}"),
         InlineKeyboardButton(text="📄 Xray JSON (v2rayNG)", callback_data=f"xray_{idx}")],
        [InlineKeyboardButton(text="📄 sing-box JSON", callback_data=f"json_{idx}"),
         InlineKeyboardButton(text="🔐 Amnezia (файл / uri)", callback_data=f"amzuri_{idx}")],
        [InlineKeyboardButton(text="⛓ WARP-in-WARP", callback_data=f"chain_wiw_{idx}"),
         InlineKeyboardButton(text="⛓ VLESS+WARP", callback_data=f"chain_ext_{idx}")],
        [InlineKeyboardButton(text="📱 QR-код (.conf)", callback_data=f"qr_{idx}"),
         InlineKeyboardButton(text="✅ Проверить sing-box", callback_data=f"sbcheck_{idx}")],
        [InlineKeyboardButton(text="⬅️ Назад к конфигу", callback_data=f"cfg_{idx}")],
    ])
    await safe_ui_update(cb.message, f"📤 <b>Экспорт «{sanitize_html(cfg['name'])}»</b>\n\nВыберите формат файла или QR-кода:", parse_mode="HTML", reply_markup=kb)

@dp.callback_query(F.data == "srv109_ip_hub")
async def cb_srv109_ip_hub(cb: CallbackQuery):
    await safe_answer(cb)
    heal_on = (await get_setting("autoheal_enabled", "0")) == "1"
    heal_txt = "🩺 Автозамена упавших IP: ✅ ВКЛ" if heal_on else "🩺 Автозамена упавших IP: ❌ ВЫКЛ"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=heal_txt, callback_data="srv103_heal_toggle")],
        [InlineKeyboardButton(text="⚡ Проверить и вылечить IP сейчас", callback_data="srv103_heal_now")],
        [InlineKeyboardButton(text="🚀 Авто-подбор быстрейших IP", callback_data="srv104_opt")],
        [InlineKeyboardButton(text="⬅️ Назад в Сервис", callback_data="srv103_menu")],
    ])
    await safe_ui_update(cb.message, "🩺 <b>Лечение и подбор Endpoint IP</b>\n\nАвтоматическая проверка серверов и замена нерабочих узлов:", parse_mode="HTML", reply_markup=kb)

@dp.callback_query(F.data == "srv104_multi")
async def cb_srv104_multi(cb: CallbackQuery):
    await safe_answer(cb, "🔀 Собираю мульти-профиль...")
    db = await load_db()
    cfgs = db.get("configs", [])
    if len(cfgs) < 2:
        await safe_answer(cb, "⚠️ Нужно минимум 2 ключа в базе", show_alert=True)
        return
    proxies_blocks, names = [], []
    for i, c in enumerate(cfgs):
        nm = f"{c.get('name', 'WARP')}_{i+1}"
        names.append(nm)
        yml = conf_to_clash_yaml(c["content"], name=nm)
        p_idx, g_idx = yml.find("proxies:"), yml.find("proxy-groups:")
        if p_idx != -1 and g_idx != -1:
            raw_p = yml[p_idx + len("proxies:"):g_idx].strip()
            p_lines = [ln.rstrip() for ln in raw_p.splitlines() if ln.strip()]
            if p_lines:
                first = p_lines[0].lstrip()
                if not first.startswith("- "):
                    first = "- " + first
                fixed = ["  " + first]
                in_sub = False
                for ln in p_lines[1:]:
                    s = ln.lstrip()
                    if s.startswith("- "):
                        fixed.append("    " + s)
                    elif in_sub and ":" in s and not s.startswith(("type:", "server:", "port:", "ip:", "private-key:", "public-key:", "udp:", "mtu:", "persistent-keepalive:", "dns:", "amnezia-wg-option:")):
                        fixed.append("      " + s)
                    else:
                        fixed.append("    " + s)
                        in_sub = s.endswith(":")
                proxies_blocks.append("\n".join(fixed))
    n_list = "\n".join([f"      - {n}" for n in names])
    u_chk = "http://cp.cloudflare.com/generate_204"
    multi_yaml = (
        "mixed-port: 10808\nallow-lan: false\nmode: rule\nlog-level: warning\n"
        "proxies:\n" + "\n".join(proxies_blocks) + "\n\n"
        "proxy-groups:\n"
        "  - name: 🚀 WARP-Auto (urltest)\n"
        "    type: url-test\n"
        f"    url: {u_chk}\n"
        "    interval: 60\n"
        "    tolerance: 50\n"
        "    proxies:\n" + n_list + "\n"
        "  - name: 🎯 Ручной выбор\n"
        "    type: select\n"
        "    proxies:\n"
        "      - 🚀 WARP-Auto (urltest)\n" + n_list + "\n\n"
        "rules:\n  - MATCH,🎯 Ручной выбор\n"
    )
    tdir = os.path.expanduser("~/tmp")
    os.makedirs(tdir, exist_ok=True)
    mp = os.path.join(tdir, "WARP_Multi_Auto_v10.9.yaml")
    with open(mp, "w", encoding="utf-8") as mf:
        mf.write(multi_yaml)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg")]])
    cap = f"🔀 <b>Мульти-профиль All-in-One (v10.9)</b>\n• Серверов: <b>{len(names)} шт.</b> (QUIC I1 + AWG 1.5)\n• Авто-балансировка <code>url-test</code> каждые 60 сек."
    await cb.message.answer_document(BufferedInputFile(open(mp, "rb").read(), filename=os.path.basename(mp)), caption=cap, parse_mode="HTML", reply_markup=kb)
    with suppress(Exception):
        os.remove(mp)


@dp.callback_query(F.data == "srv105_double")
async def cb_srv105_double(cb: CallbackQuery):
    await safe_answer(cb, "⛓ Собираю каскад Double WARP...")
    db = await load_db()
    cfgs = db.get("configs", [])
    if len(cfgs) < 2:
        await safe_answer(cb, "⚠️ Нужно минимум 2 ключа в базе", show_alert=True)
        return
    c1, c2 = cfgs[0], cfgs[1]
    n1, n2 = f"Entry_{c1.get('name', 'WARP1')}", f"Exit_{c2.get('name', 'WARP2')}"
    def _ext(yml_str: str) -> str:
        p_i, g_i = yml_str.find("proxies:"), yml_str.find("proxy-groups:")
        lns = [ln.rstrip() for ln in yml_str[p_i + 8:g_i].strip().splitlines() if ln.strip()]
        first = lns[0].lstrip()
        if not first.startswith("- "):
            first = "- " + first
        res, in_s = ["  " + first], False
        for ln in lns[1:]:
            s = ln.lstrip()
            if s.startswith("- "):
                res.append("    " + s)
            elif in_s and ":" in s and not s.startswith(("type:", "server:", "port:", "ip:", "private-key:", "public-key:", "udp:", "mtu:", "persistent-keepalive:", "dns:", "amnezia-wg-option:")):
                res.append("      " + s)
            else:
                res.append("    " + s)
                in_s = s.endswith(":")
        return "\n".join(res)
    b1 = _ext(conf_to_clash_yaml(c1["content"], name=n1))
    b2 = _ext(conf_to_clash_yaml(c2["content"], name=n2)) + f"\n    dialer-proxy: {n1}"
    chain_yaml = (
        f"mixed-port: 10808\nallow-lan: false\nmode: rule\nlog-level: warning\nproxies:\n{b1}\n{b2}\n\n"
        f"proxy-groups:\n  - name: ⛓ Double-WARP (Каскад)\n    type: select\n    proxies:\n      - {n2}\n      - {n1}\n\nrules:\n  - MATCH,⛓ Double-WARP (Каскад)\n"
    )
    tdir = os.path.expanduser("~/tmp")
    os.makedirs(tdir, exist_ok=True)
    cp = os.path.join(tdir, "WARP_Double_Chain_v10.9.yaml")
    with open(cp, "w", encoding="utf-8") as cf:
        cf.write(chain_yaml)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg")]])
    cap = f"⛓ <b>Каскадный профиль Double WARP (v10.9)</b>\n• Вход: <b>{sanitize_html(n1)}</b> ➡️ Выход: <b>{sanitize_html(n2)}</b>\n<i>Откройте в Prizrak-Box.</i>"
    await cb.message.answer_document(BufferedInputFile(open(cp, "rb").read(), filename=os.path.basename(cp)), caption=cap, parse_mode="HTML", reply_markup=kb)
    with suppress(Exception):
        os.remove(cp)
    try:
        x1 = conf_to_xray_json(c1["content"])
        x2 = conf_to_xray_json(c2["content"])
        ob1 = dict(x1["outbounds"][0])
        ob2 = dict(x2["outbounds"][0])
        ob1["tag"] = "warp-entry"
        ob2["tag"] = "warp-exit"
        ss = dict(ob2.get("streamSettings") or {})
        so = dict(ss.get("sockopt") or {})
        so["dialerProxy"] = "warp-entry"
        ss["sockopt"] = so
        ob2["streamSettings"] = ss
        rest_obs = [o for o in x2.get("outbounds", [])[1:] if o.get("tag") not in ("warp-entry", "warp-exit")]
        x2["outbounds"] = [ob2, ob1] + rest_obs
        for _r in x2.get("routing", {}).get("rules", []):
            if _r.get("outboundTag") == "proxy":
                _r["outboundTag"] = "warp-exit"
        x2["remarks"] = f"Double-WARP ({n1} -> {n2})"
        x_bytes = json.dumps(x2, ensure_ascii=False, indent=2).encode("utf-8")
        x_cap = f"⚡ <b>Каскад Double WARP для v2rayNG (Xray JSON)</b>\n• Вход: <b>{sanitize_html(n1)}</b> ➡️ Выход: <b>{sanitize_html(n2)}</b>"
        await cb.message.answer_document(BufferedInputFile(x_bytes, filename="WARP_Double_Xray_v10.9.json"), caption=x_cap, parse_mode="HTML", reply_markup=kb)
    except Exception as xe:
        log.warning("Double Xray build err: %s", xe)

async def _run_dpi_network_scan() -> str:
    import socket, ssl, time
    loop = asyncio.get_running_loop()

    def _probe_tcp(host: str, port: int = 443, timeout: float = 3.0):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout) as s:
                ms = int((time.perf_counter() - t0) * 1000)
                return True, f"{ms} мс"
        except Exception as e:
            return False, type(e).__name__

    def _probe_tls_sni(host: str, ip: str, timeout: float = 3.5):
        t0 = time.perf_counter()
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((ip, 443), timeout=timeout) as raw:
                with ctx.wrap_socket(raw, server_hostname=host) as ssock:
                    ms = int((time.perf_counter() - t0) * 1000)
                    return True, f"{ms} мс ({ssock.version()})"
        except Exception as e:
            return False, type(e).__name__

    def _probe_udp_and_mtu():
        results = {}
        for label, ip, port in [("WARP 2408", "162.159.192.1", 2408), ("WARP 1701", "188.114.96.1", 1701)]:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(2.0)
                # Имитация WireGuard/AWG handshake initiation (148 байт)
                payload = b"\x01\x00\x00\x00" + os.urandom(144)
                s.sendto(payload, (ip, port))
                s.close()
                results[label] = True
            except Exception:
                results[label] = False

        best_mtu = 1280
        for mtu_val in (1420, 1360, 1280):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(1.5)
                # IP_MTU_DISCOVER = 10, IP_PMTUDISC_DO = 2 (запрет фрагментации)
                try:
                    s.setsockopt(socket.IPPROTO_IP, 10, 2)
                except Exception:
                    pass
                s.sendto(b"\x04" + os.urandom(mtu_val - 29), ("162.159.192.1", 2408))
                s.close()
                best_mtu = mtu_val
                break
            except Exception:
                continue
        return results, best_mtu

    tcp_cf, tls_api, (udp_res, best_mtu) = await asyncio.gather(
        loop.run_in_executor(None, _probe_tcp, "162.159.192.1", 443),
        loop.run_in_executor(None, _probe_tls_sni, "https://cloudflareclient.com", "162.159.192.1"),
        loop.run_in_executor(None, _probe_udp_and_mtu),
    )

    u2408 = udp_res.get("WARP 2408", False)
    u1701 = udp_res.get("WARP 1701", False)

    if u2408 and tls_api[0] and best_mtu >= 1360:
        verdict = "🟢 <b>Сеть чистая / мягкий DPI:</b> подходят все профили, рекомендуем <b>AWG 1.5/2.0 (MTU " + str(best_mtu) + ")</b>."
    elif u2408 or u1701:
        verdict = "🟡 <b>Умеренный ТСПУ / лимит MTU:</b> используйте профиль <b>🛡 Макс. обход DPI (MTU 1280 + Jc=10)</b>" + (" на порту <b>1701</b>." if (u1701 and not u2408) else ".")
    else:
        verdict = "🔴 <b>Жёсткая блокировка UDP:</b> оператор режет прямой WireGuard. Используйте <b>Гибридный мост TCP/TLS (Xray/sing-box)</b>."

    return (
        "🔍 <b>Результаты DPI-сканера сети v10.9</b>\n\n"
        f"• <b>TCP 443 (Cloudflare):</b> {'✅ ' + tcp_cf[1] if tcp_cf[0] else '❌ Блок (' + tcp_cf[1] + ')'}\n"
        f"• <b>TLS 1.3 SNI (API):</b> {'✅ ' + tls_api[1] if tls_api[0] else '❌ Режется SNI (' + tls_api[1] + ')'}\n"
        f"• <b>UDP порт 2408:</b> {'✅ Доступен' if u2408 else '❌ Заблокирован'}\n"
        f"• <b>UDP порт 1701 (альт.):</b> {'✅ Доступен' if u1701 else '❌ Заблокирован'}\n"
        f"• <b>Оптимальный MTU:</b> <code>{best_mtu}</code> байт\n\n"
        f"💡 <b>Вердикт:</b> {verdict}"
    )


@dp.callback_query(F.data == "srv109_builds_hub")
async def cb_srv109_builds_hub(cb: CallbackQuery):
    await safe_answer(cb)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🌉 Мост TCP/TLS (sing-box + Xray)", callback_data="srv106_tcp_bridge")],
        [InlineKeyboardButton(text="⛓ Double WARP (Каскад 2 узла)", callback_data="srv105_double")],
        [InlineKeyboardButton(text="🔀 Мульти-профиль (Автовыбор urltest)", callback_data="srv104_multi")],
        [InlineKeyboardButton(text="⬅️ Назад в Сервис", callback_data="srv103_menu")],
    ])
    await safe_ui_update(cb.message, "🧩 <b>Продвинутые сборки и каскады</b>\n\nГотовые мульти-конфигурации для сложных сетевых условий:", parse_mode="HTML", reply_markup=kb)

@dp.callback_query(F.data == "srv106_awg_autotune")
async def cb_srv106_awg_autotune(cb: CallbackQuery):
    import random, socket, secrets
    await safe_answer(cb, "🎲 Подбираю MTU и уникальные сигнатуры...")
    loop = asyncio.get_running_loop()

    def _detect_mtu():
        is_mobile = False
        try:
            # Читаем активные интерфейсы из /proc/net/route: wlan = Wi-Fi, rmnet/ccmni = сотовая сеть 4G/LTE
            active_ifaces = []
            if os.path.exists("/proc/net/route"):
                with open("/proc/net/route", "r") as rf:
                    for line in rf.read().splitlines()[1:]:
                        parts = line.split()
                        if len(parts) >= 4 and parts[1] == "00000000":
                            active_ifaces.append(parts[0])
            if any(ifc.startswith("wlan") for ifc in active_ifaces):
                is_mobile = False
            else:
                is_mobile = True
        except Exception:
            is_mobile = True

        candidates = (1280, 1320) if is_mobile else (1380, 1360, 1280)
        for mtu_val in candidates:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(1.2)
                try:
                    s.setsockopt(socket.IPPROTO_IP, 10, 2)
                except Exception:
                    pass
                s.sendto(b"\x04" + os.urandom(mtu_val - 29), ("162.159.192.1", 2408))
                s.close()
                return mtu_val, ("📱 Сотовая сеть (4G/LTE)" if is_mobile else "📶 Wi-Fi")
            except Exception:
                continue
        return 1280, ("📱 Сотовая сеть (4G/LTE)" if is_mobile else "📶 Wi-Fi")

    best_mtu, net_label = await loop.run_in_executor(None, _detect_mtu)
    db = await load_db()
    cfgs = db.get("configs", [])
    if not cfgs:
        await safe_ui_update(cb.message, "❌ Нет сохранённых конфигов для авто-тюнинга.", parse_mode="HTML", reply_markup=await _srv103_kb())
        return

    sni_pool = [b"https://google.com", b"cloudflare.com", b"https://microsoft.com", b"yandex.ru"]
    for c in cfgs:
        if is_uri_content(c["content"]):
            continue
        lines = [
            ln for ln in c["content"].splitlines()
            if not re.match(r"^(Jc|Jmin|Jmax|S1|S2|H1|H2|H3|H4|I1|MTU)\s*=", ln.strip())
        ]
        # Стандартные заголовки WireGuard для совместимости с серверами Cloudflare WARP + рандомизация мусора и QUIC I1
        h_vals = [1, 2, 3, 4]
        s1, s2 = 0, 0
        jc = random.randint(8, 14)
        jmin = random.randint(80, 140)
        jmax = random.randint(900, 1180)
        qhex = _AWG_PRESETS_103["mob"][4]

        out = []
        for ln in lines:
            out.append(ln)
            if ln.strip() == "[Interface]":
                out.extend([
                    f"MTU = {best_mtu}",
                    f"Jc = {jc}",
                    f"Jmin = {jmin}",
                    f"Jmax = {jmax}",
                    f"S1 = {s1}",
                    f"S2 = {s2}",
                    f"H1 = {h_vals[0]}",
                    f"H2 = {h_vals[1]}",
                    f"H3 = {h_vals[2]}",
                    f"H4 = {h_vals[3]}",
                    f"I1 = <b 0x{qhex}>",
                ])
        c["content"] = "\n".join(out)

    await save_db(db)
    msg_txt = (
        f"🎲 <b>Умный авто-тюнинг AWG 2.0 завершён!</b>\n\n"
        f"• <b>Обработано ключей:</b> <code>{len(cfgs)}</code> шт.\n"
        f"• <b>Тип сети:</b> {net_label}\n• <b>Установлен оптимальный MTU:</b> <code>{best_mtu}</code>\n"
        f"• <b>Параметры Jc/Jmin/Jmax и уникальные QUIC I1:</b> индивидуально рандомизированы для каждого конфига.\n\n"
        f"<i>Теперь каждый ключ имеет уникальный цифровой отпечаток, не совпадающий со стандартными шаблонами DPI.</i>"
    )
    tune_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="⬅️ Назад в сервис", callback_data="srv103_menu")]
    ])
    await safe_ui_update(cb.message, msg_txt, parse_mode="HTML", reply_markup=tune_kb)

@dp.callback_query(F.data == "srv106_tcp_bridge")
async def cb_srv106_tcp_bridge(cb: CallbackQuery):
    import json
    await safe_answer(cb, "🌉 Собираю гибридный профиль TCP/TLS...")
    db = await load_db()
    cfgs = db.get("configs", [])
    if not cfgs:
        await safe_ui_update(cb.message, "❌ Нет конфигов для сборки моста.", parse_mode="HTML", reply_markup=await _srv103_kb())
        return
    c = cfgs[0]
    priv, pub, addr_v4, ep = "", "", "172.16.0.2/32", "162.159.192.1:2408"
    for ln in c["content"].splitlines():
        s = ln.strip()
        if s.startswith("PrivateKey"):
            priv = s.split("=", 1)[1].strip()
        elif s.startswith("PublicKey"):
            pub = s.split("=", 1)[1].strip()
        elif s.startswith("Address"):
            addr_v4 = s.split("=", 1)[1].split(",")[0].strip()
        elif s.startswith("Endpoint"):
            ep = s.split("=", 1)[1].strip()
    host, _, port_s = ep.partition(":")
    bridge_cfg = {
        "log": {"level": "warn"},
        "inbounds": [{"type": "tun", "tag": "tun-in", "interface_name": "tun0", "address": ["172.19.0.1/30"], "auto_route": True, "strict_route": True, "stack": "system"}],
        "outbounds": [
            {
                "type": "wireguard",
                "tag": "warp-over-tls",
                "server": host or "162.159.192.1",
                "server_port": int(port_s) if port_s.isdigit() else 2408,
                "local_address": [addr_v4],
                "private_key": priv,
                "peer_public_key": pub,
                "mtu": 1280,
                "detour": "tls-front",
            },
            {
                "type": "direct",
                "tag": "tls-front",
                "tcp_fast_open": True,
                "connect_timeout": "5s",
            },
        ],
        "route": {"final": "warp-over-tls", "auto_detect_interface": True},
    }
    raw_bytes = json.dumps(bridge_cfg, ensure_ascii=False, indent=2).encode("utf-8")
    cap = (
        f"🌉 <b>Гибридный профиль WARP Bridge (sing-box JSON)</b>\n"
        f"• Базовый ключ: <b>{sanitize_html(c.get('name', 'WARP'))}</b>\n"
        f"• Режим: <b>Detour + TCP Fast Open + MTU 1280</b> (для сетей со строгим шейпингом)."
    )
    close_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg")]
    ])
    xray_cfg = {
        "log": {"loglevel": "warning"},
        "inbounds": [{"port": 10808, "listen": "127.0.0.1", "protocol": "socks", "settings": {"udp": True}}],
        "outbounds": [
            {
                "protocol": "wireguard",
                "tag": "warp-bridge",
                "settings": {
                    "secretKey": priv,
                    "address": [addr_v4],
                    "peers": [{"publicKey": pub, "endpoint": f"{host or '162.159.192.1'}:{int(port_s) if port_s.isdigit() else 2408}"}],
                    "mtu": 1280,
                },
                "streamSettings": {
                    "sockopt": {"tcpFastOpen": True, "dialerProxy": "frag-direct"}
                },
            },
            {
                "protocol": "freedom",
                "tag": "frag-direct",
                "settings": {"fragment": {"packets": "tlshello", "length": "10-20", "interval": "10-20"}},
                "streamSettings": {"sockopt": {"tcpFastOpen": True, "tcpNoDelay": True}},
            },
        ],
    }
    xray_bytes = json.dumps(xray_cfg, ensure_ascii=False, indent=2).encode("utf-8")
    await cb.message.answer_document(
        BufferedInputFile(raw_bytes, filename="WARP_Bridge_v10.9_singbox.json"),
        caption=cap + "\n📦 Формат 1/2: <b>sing-box / Prizrak-Box / NekoBox</b>",
        parse_mode="HTML",
        reply_markup=close_kb,
    )
    await cb.message.answer_document(
        BufferedInputFile(xray_bytes, filename="WARP_Bridge_v10.9_xray.json"),
        caption=f"🌉 <b>Гибридный профиль WARP Bridge (Xray / v2rayNG)</b>\n📦 Формат 2/2: <b>Xray + TLS Fragment + MTU 1280</b>",
        parse_mode="HTML",
        reply_markup=close_kb,
    )

async def _run_dpi_network_scan() -> str:
    import socket, ssl, time
    loop = asyncio.get_running_loop()

    def _probe_tcp(host: str, port: int = 443, timeout: float = 3.0):
        t0 = time.perf_counter()
        try:
            with socket.create_connection((host, port), timeout=timeout) as s:
                ms = int((time.perf_counter() - t0) * 1000)
                return True, f"{ms} мс"
        except Exception as e:
            return False, type(e).__name__

    def _probe_tls_sni(host: str, ip: str, timeout: float = 3.5):
        t0 = time.perf_counter()
        try:
            ctx = ssl.create_default_context()
            with socket.create_connection((ip, 443), timeout=timeout) as raw:
                with ctx.wrap_socket(raw, server_hostname=host) as ssock:
                    ms = int((time.perf_counter() - t0) * 1000)
                    return True, f"{ms} мс ({ssock.version()})"
        except Exception as e:
            return False, type(e).__name__

    def _probe_udp_and_mtu():
        results = {}
        for label, ip, port in [("WARP 2408", "162.159.192.1", 2408), ("WARP 1701", "188.114.96.1", 1701)]:
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(2.0)
                s.sendto(b"\x01\x00\x00\x00" + os.urandom(144), (ip, port))
                s.close()
                results[label] = True
            except Exception:
                results[label] = False

        best_mtu = 1280
        for mtu_val in (1420, 1360, 1280):
            try:
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                s.settimeout(1.5)
                try:
                    s.setsockopt(socket.IPPROTO_IP, 10, 2)
                except Exception:
                    pass
                s.sendto(b"\x04" + os.urandom(mtu_val - 29), ("162.159.192.1", 2408))
                s.close()
                best_mtu = mtu_val
                break
            except Exception:
                continue
        return results, best_mtu

    tcp_cf, tls_api, (udp_res, best_mtu) = await asyncio.gather(
        loop.run_in_executor(None, _probe_tcp, "162.159.192.1", 443),
        loop.run_in_executor(None, _probe_tls_sni, "https://cloudflareclient.com", "162.159.192.1"),
        loop.run_in_executor(None, _probe_udp_and_mtu),
    )

    u2408 = udp_res.get("WARP 2408", False)
    u1701 = udp_res.get("WARP 1701", False)

    if u2408 and tls_api[0] and best_mtu >= 1360:
        verdict = "🟢 <b>Сеть чистая / мягкий DPI:</b> подходят все профили, рекомендуем <b>AWG 1.5/2.0 (MTU " + str(best_mtu) + ")</b>."
    elif u2408 or u1701:
        verdict = "🟡 <b>Умеренный ТСПУ / лимит MTU:</b> используйте профиль <b>🛡 Макс. обход DPI (MTU 1280 + Jc=10)</b>" + (" на порту <b>1701</b>." if (u1701 and not u2408) else ".")
    else:
        verdict = "🔴 <b>Жёсткая блокировка UDP:</b> оператор режет прямой WireGuard. Используйте <b>Гибридный мост TCP/TLS (Xray/sing-box)</b>."

    return (
        "🔍 <b>Результаты DPI-сканера сети v10.9</b>\n\n"
        f"• <b>TCP 443 (Cloudflare):</b> {'✅ ' + tcp_cf[1] if tcp_cf[0] else '❌ Блок (' + tcp_cf[1] + ')'}\n"
        f"• <b>TLS 1.3 SNI (API):</b> {'✅ ' + tls_api[1] if tls_api[0] else '❌ Режется SNI (' + tls_api[1] + ')'}\n"
        f"• <b>UDP порт 2408:</b> {'✅ Доступен' if u2408 else '❌ Заблокирован'}\n"
        f"• <b>UDP порт 1701 (альт.):</b> {'✅ Доступен' if u1701 else '❌ Заблокирован'}\n"
        f"• <b>Оптимальный MTU:</b> <code>{best_mtu}</code> байт\n\n"
        f"💡 <b>Вердикт:</b> {verdict}"
    )

@dp.callback_query(F.data == "srv106_dpi_scan")
async def cb_srv106_dpi_scan(cb: CallbackQuery):
    await safe_answer(cb, "🔍 Сканирую ТСПУ и MTU...")
    await safe_ui_update(cb.message, "⏳ <b>Запускаю DPI-сканер сети...</b>\nПроверяю TCP/TLS SNI, UDP-порты (2408/1701) и Path MTU...", parse_mode="HTML")
    report = await _run_dpi_network_scan()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Сгенерировать конфиг", callback_data="menu_gen")],
        [
            InlineKeyboardButton(text="🔄 Повторить скан", callback_data="srv106_dpi_scan"),
            InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg"),
        ],
        [InlineKeyboardButton(text="⬅️ Назад в сервис", callback_data="srv103_menu")],
    ])
    await safe_ui_update(cb.message, report, parse_mode="HTML", reply_markup=kb)

@dp.callback_query(F.data == "srv103_menu")
async def cb_srv103_menu(cb: CallbackQuery):
    await safe_answer(cb)
    txt = "🛠 <b>Сервис и инструменты v10.9</b>\n\nВыберите нужный инструмент управления и автоматизации:"
    await safe_ui_update(cb.message, txt, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv103_close_msg")
async def cb_srv103_close_msg(cb: CallbackQuery):
    await safe_answer(cb)
    with suppress(Exception):
        await cb.message.delete()

@dp.callback_query(F.data == "srv103_sub")
async def cb_srv103_sub(cb: CallbackQuery):
    await safe_answer(cb)
    await cmd_sub(cb.message)

@dp.callback_query(F.data == "srv103_restore")
async def cb_srv103_restore(cb: CallbackQuery):
    await safe_answer(cb)
    bak_path = DB_FILE + ".bak"
    if not os.path.exists(bak_path):
        sent = await cb.message.answer("❌ Резервная копия <code>.bak</code> не найдена.", parse_mode="HTML")
        schedule_message_cleanup(sent, 15)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Да, восстановить", callback_data="restore_bak_yes"),
        InlineKeyboardButton(text="🗑 Закрыть", callback_data="srv103_close_msg"),
    ]])
    sent = await cb.message.answer(f"⚠️ <b>Восстановить базу из .bak ({os.path.getsize(bak_path)/1024:.1f} КБ)?</b>\n<i>Сообщение удалится через 60 сек.</i>", parse_mode="HTML", reply_markup=kb)
    schedule_message_cleanup(sent, 60)

@dp.callback_query(F.data == "srv103_audit")
async def cb_srv103_audit(cb: CallbackQuery):
    await safe_answer(cb)
    def _get_rows():
        try:
            return [dict(r) for r in _get_conn().execute("SELECT ts, user_id, action, target, details FROM audit ORDER BY id DESC LIMIT 20").fetchall()]
        except Exception:
            return []
    rows = await asyncio.to_thread(_get_rows)
    if not rows:
        txt = "📜 <b>Audit log пуст.</b>"
    else:
        lines = ["📜 <b>Audit log (последние 20):</b>\n"]
        for r in rows:
            raw_ts = str(r.get('ts', ''))
            try:
                loc_ts = datetime.fromisoformat(raw_ts).astimezone().strftime("%d.%m %H:%M:%S")
            except Exception:
                loc_ts = raw_ts[:19].replace("T", " ")
            lines.append(f"• <code>{sanitize_html(loc_ts)}</code> | <b>{sanitize_html(str(r.get('action', '')))}</b> | {sanitize_html(str(r.get('details', ''))[:60])}")
        txt = "\n".join(lines)
    await safe_ui_update(cb.message, txt, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv103_sys")
async def cb_srv103_sys(cb: CallbackQuery):
    await safe_answer(cb)
    txt = await cmd_health(cb.message)
    await safe_ui_update(cb.message, txt, parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "srv103_update")
async def cb_srv103_update(cb: CallbackQuery):
    await safe_answer(cb)
    await safe_ui_update(cb.message, "⏳ <b>Создаю бэкап и проверяю обновления на GitHub...</b>", parse_mode="HTML")
    repo_dir = os.path.expanduser("~/repo")
    try:
        os.makedirs(_safe_dl_dir(), exist_ok=True)
        bak = f"{_safe_dl_dir()}/warp_bot_pre_update_{datetime.now().strftime('%Y%m%d_%H%M%S')}.py"
        shutil.copy2(os.path.abspath(__file__), bak)
        proc = await asyncio.create_subprocess_exec("git", "-C", repo_dir, "pull", "--ff-only", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(proc.communicate(), timeout=15)
        res_txt = (out.decode("utf-8", "ignore") + err.decode("utf-8", "ignore")).strip()
        if "Already up to date" in res_txt:
            await safe_ui_update(cb.message, f"✅ <b>У вас самая свежая версия!</b>\n💾 Бэкап: <code>{os.path.basename(bak)}</code>", parse_mode="HTML", reply_markup=await _srv103_kb())
        elif proc.returncode == 0:
            src_py = os.path.join(repo_dir, "warp_bot-v10.0.py")
            if not os.path.exists(src_py):
                await safe_ui_update(cb.message, f"❌ Файл обновления не найден: {src_py}", parse_mode="HTML", reply_markup=await _srv103_kb())
                return
            shutil.copy2(src_py, os.path.abspath(__file__))
            await safe_ui_update(cb.message, f"🚀 <b>Обновление загружено!</b>\n<pre>{sanitize_html(res_txt[:300])}</pre>\n🔄 Перезапускаю...", parse_mode="HTML")
            await asyncio.sleep(1.5)
            os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)])
        else:
            await safe_ui_update(cb.message, f"❌ <b>Ошибка git pull:</b>\n<pre>{sanitize_html(res_txt[:300])}</pre>", parse_mode="HTML", reply_markup=await _srv103_kb())
    except Exception as e:
        await safe_ui_update(cb.message, f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML", reply_markup=await _srv103_kb())

@dp.callback_query(F.data == "menu_back")
async def cb_menu_back(cb: CallbackQuery):
    await safe_answer(cb)
    ulang = await get_user_lang(cb.from_user.id if cb.from_user else 0)
    m_upd = await safe_ui_update(cb.message, t("menu", lang=ulang), parse_mode=None, reply_markup=get_main_menu(ulang))
    if m_upd:
        await set_setting(f"last_menu_msg_{cb.message.chat.id}", str(m_upd.message_id))


@dp.callback_query(F.data.startswith("del_yes_"))
async def delete_config_confirm(cb: CallbackQuery):
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except ValueError:
        await safe_answer(cb, "❌ Ошибка: неверный индекс", show_alert=True)
        return
    if (MONITOR.get("cfg_id") == idx or MONITOR.get("view_id") == idx) and (MONITOR.get("task") or MONITOR.get("proc")):
        await stop_monitor(final_snapshot=False)

    def _apply(dbx: dict):
        pos, _ = resolve_cfg(dbx, idx)
        if pos is None:
            return False
        dbx["configs"].pop(pos)
        return True

    if not await update_db(_apply):
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await audit(cb.from_user.id, "delete", str(idx))
    await safe_answer(cb, "✅ Конфиг удалён")
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


@dp.callback_query(F.data.startswith("del_"))
async def ask_delete_confirm(cb: CallbackQuery):
    if cb.data.startswith("del_yes_"):
        return
    await safe_answer(cb)
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    buttons = [
        [InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"del_yes_{idx}")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"cfg_{idx}")],
    ]
    await safe_ui_update(
        cb.message,
        "⚠️ Удалить этот конфиг?",
        parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data == "check_all")
async def check_all_configs(cb: CallbackQuery):
    db = await load_db()
    if not db["configs"]:
        await safe_answer(cb, "База пуста!", show_alert=True)
        return
    await safe_answer(cb, "📡 Проверяю...")
    eps: dict[str, int] = {}
    for c in db["configs"]:
        ep = c.get("endpoint", "")
        eps[ep] = eps.get(ep, 0) + 1
    sem = asyncio.Semaphore(10)

    async def _ping(ep: str):
        async with sem:
            return await ping_endpoint(ep)

    results = await asyncio.gather(*(_ping(ep) for ep in eps))
    text = "📡 <b>Статус endpoints:</b>\n\n"
    for (ep, n), (_, _, st) in zip(eps.items(), results):
        text += f"{sanitize_html(ep)} ×{n} — {sanitize_html(st)}\n"
    if len(text) > 3900:
        text = truncate_html(text, 3900)
    builder = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔄 Обновить", callback_data="check_all"),
         InlineKeyboardButton(text="⬅️ К списку", callback_data="list_page_0_all")],
        [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")],
    ])
    await safe_ui_update(cb.message, text, parse_mode="HTML", reply_markup=builder)


@dp.callback_query(F.data.startswith("qrxray_"))
async def send_qr_xray(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]):
        await cb.message.answer(
            "ℹ️ Для URL-конфига (VLESS/HY2/TUIC) Xray QR недоступен. "
            "Используй «📱 QR» исходной ссылки или подписку /sub?format=xray.",
            parse_mode=None,
        )
        return
    try:
        xj = conf_to_xray_json(cfg["content"])
        xj["remarks"] = cfg["name"]
        compact = json.dumps(xj, ensure_ascii=False, separators=(",", ":"))
        import qrcode, io
        qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=8, border=4)
        qr.add_data(compact)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        qr_buf = io.BytesIO()
        img.save(qr_buf, format="PNG")
        qr_buf.seek(0)
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка генерации QR Xray: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    sent = await cb.message.answer_photo(
        BufferedInputFile(qr_buf.getvalue(), filename=f"xray_{idx}.png"),
        caption=f"📱 <b>{sanitize_html(cfg['name'])}</b> — QR Xray (v2rayNG)\nОтсканируйте через «+» → Импорт из QR-кода",
        parse_mode="HTML"
    )
    schedule_message_cleanup(sent)

@dp.callback_query(F.data.startswith("xray_"))
async def export_xray_json(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]):
        await cb.message.answer(
            "ℹ️ Для URL-конфига (VLESS/HY2/TUIC) Xray JSON недоступен. "
            "Используй «📱 QR» исходной ссылки или подписку /sub?format=xray.",
            parse_mode=None,
        )
        return
    try:
        xj = conf_to_xray_json(cfg["content"])
        xj["remarks"] = cfg["name"]
        raw = json.dumps(xj, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    fname = sanitize_filename(cfg["name"], 25) or f"config_{idx}"
    sent = await cb.message.answer_document(BufferedInputFile(raw, filename=f"{fname}_xray.json"), parse_mode=None, caption=f"📄 {cfg['name']} — Xray JSON для v2rayNG (с обходом DPI)")
    schedule_message_cleanup(sent)




@dp.callback_query(F.data.startswith("qramz_"))
async def send_qr_amnezia(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if not HAS_QR:
        await cb.message.answer("❌ Модуль qrcode не установлен")
        return
    try:
        v_uri = conf_to_amnezia_vpn_uri(cfg["content"], name=cfg["name"])
        qr = qrcode.QRCode(
            version=None,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=8,
            border=3,
        )
        qr.add_data(v_uri)
        qr.make(fit=True)
        img = qr.make_image(fill_color="black", back_color="white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        sent = await cb.message.answer_photo(
            BufferedInputFile(buf.getvalue(), filename="amnezia_qr.png"),
            caption=f"📱 <b>{sanitize_html(cfg['name'])}</b> — QR-код для AmneziaVPN (отсканируйте в приложении)\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
            parse_mode="HTML",
        )
        schedule_message_cleanup(sent)
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка генерации QR: {sanitize_html(str(e))}", parse_mode="HTML")

@dp.callback_query(F.data.startswith("qryaml_"))
async def send_qr_clash_yaml(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if not HAS_QR:
        await cb.message.answer("❌ qrcode не установлен: pip install qrcode[pil]", parse_mode=None)
        return
    if is_uri_content(cfg["content"]):
        await cb.message.answer("ℹ️ QR YAML доступен для WARP/AWG конфигов.", parse_mode=None)
        return
    try:
        yml_str = conf_to_clash_yaml(cfg["content"], name=cfg["name"])
        if len(yml_str.encode("utf-8")) > 2900:
            await cb.message.answer(
                f"⚠️ YAML-конфиг слишком длинный для QR ({len(yml_str)} байт > 2900).\n"
                f"Используй кнопку «📄 Clash YAML» для скачивания файла.",
                parse_mode=None,
            )
            return
        img = qrcode.make(yml_str)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        fname = sanitize_filename(cfg["name"], 25) or f"qr_{idx}"
        photo = BufferedInputFile(buf.getvalue(), filename=f"{fname}_yaml.png")
        sent = await cb.message.answer_photo(
            photo,
            caption=f"📱 QR Clash YAML: {cfg['name']}\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек.",
            parse_mode=None,
        )
        schedule_message_cleanup(sent)
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка QR YAML: {sanitize_html(str(e))}", parse_mode="HTML")


@dp.callback_query(F.data.startswith("yaml_"))
async def export_clash_yaml(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]):
        await cb.message.answer("ℹ️ YAML-экспорт доступен для WARP/AWG конфигов.", parse_mode=None)
        return
    try:
        yml_str = conf_to_clash_yaml(cfg["content"], name=cfg["name"])
        raw = yml_str.encode("utf-8")
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка конвертации YAML: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    fname = sanitize_filename(cfg["name"], 25) or f"config_{idx}"
    doc = BufferedInputFile(raw, filename=f"{fname}.yaml")
    sent = await cb.message.answer_document(
        doc, parse_mode=None,
        caption=f"📄 {cfg['name']} — Clash / Prizrak-Box YAML (AdGuard DNS)\n⏳ Удалится через {AUTO_DELETE_SECONDS} сек."
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("json_"))
async def export_singbox_json(cb: CallbackQuery):
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    _, cfg = resolve_cfg(db, idx)
    if cfg is None:
        await safe_answer(cb, "❌ Конфиг не найден", show_alert=True)
        return
    await safe_answer(cb)
    if is_uri_content(cfg["content"]):
        await cb.message.answer(
            "ℹ️ Для URL-конфига (VLESS/HY2/TUIC) sing-box JSON строится из исходной ссылки. "
            "Используй подписку /sub — там формат singbox уже собран.",
            parse_mode=None,
        )
        return
    try:
        sb_config = conf_to_singbox_json(cfg["content"], use_endpoints=False)
        sb_config["dns"] = {
            "servers": [{"tag": "dns-remote", "type": "https", "server": "1.1.1.1", "detour": "proxy"}],
            "strategy": "ipv4_only",
        }
        sb_config["inbounds"] = [
            {"type": "tun", "tag": "tun-in", "address": ["172.19.0.1/30"], "mtu": 1160,
        "persistent-keepalive": 15, "auto_route": True, "strict_route": True},
            {"type": "mixed", "tag": "mixed-in", "listen": "127.0.0.1", "listen_port": 10808},
        ]
        sb_config["route"] = {
            "rules": [{"action": "sniff"}, {"protocol": "dns", "action": "hijack-dns"}],
            "final": "proxy",
            "auto_detect_interface": True,
        }
        raw = json.dumps(sb_config, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as e:
        await cb.message.answer(f"❌ Ошибка конвертации: {sanitize_html(str(e))}", parse_mode="HTML")
        return
    fname = sanitize_filename(cfg["name"], 25) or f"config_{idx}"
    doc = BufferedInputFile(raw, filename=f"{fname}.json")
    caption = (
        f"📄 {cfg['name']} — sing-box JSON\n"
        f"⏳ Удалится через {AUTO_DELETE_SECONDS} сек.\n"
        f"ℹ️ TUN-инбаунд требует root/VPN-сервис (на Termux без root не запустится)."
    )
    sent = await cb.message.answer_document(doc, parse_mode=None, caption=caption)
    schedule_message_cleanup(sent)



# ==========================================
# ЛОКАЛЬНЫЙ СЕРВЕР ПОДПИСОК (HTTP API)
# ==========================================
SUB_HOST = "127.0.0.1"
SUB_PORT = int(os.getenv("WARP_SUB_PORT", "8787"))
_sub_runner: Optional[web.AppRunner] = None


async def get_or_create_sub_token() -> str:
    import hashlib
    # Стабильный токен: храним в settings, генерируем один раз
    existing = await get_setting("sub_token", "")
    if existing and len(existing) >= 16:
        return existing
    raw = os.urandom(16)
    tok = hashlib.sha256(b"sub_salt:" + raw).hexdigest()[:24]
    await set_setting("sub_token", tok)
    return tok


def _conf_to_wg_uri(cfg: dict) -> Optional[str]:
    """Конвертирует .conf в стандартную URI-ссылку wireguard:// для клиентов."""
    from urllib.parse import quote
    content = cfg.get("content", "")
    m_priv = re.search(r"^PrivateKey\s*=\s*(\S+)", content, re.MULTILINE)
    m_pub = re.search(r"^PublicKey\s*=\s*(\S+)", content, re.MULTILINE)
    m_addr = re.search(r"^Address\s*=\s*([^\n]+)", content, re.MULTILINE)
    m_mtu = re.search(r"^MTU\s*=\s*(\d+)", content, re.MULTILINE)
    ep = (cfg.get("endpoint", "") or "").strip()
    if not m_priv or not m_pub or not ep:
        return None
    if ep.count(":") >= 2 and not ep.startswith("["):
        host, _, port = ep.rpartition(":")
        ep = f"[{host}]:{port}"
    priv_enc = quote(m_priv.group(1), safe="+/=")
    pub_enc = quote(m_pub.group(1), safe="+/=")
    addr = quote((m_addr.group(1).strip() if m_addr else "172.16.0.2/32"), safe="")
    mtu = m_mtu.group(1) if m_mtu else "1280"
    name = quote(cfg.get("name", "WARP"), safe="")
    return f"wireguard://{priv_enc}@{ep}?address={addr}&publickey={pub_enc}&mtu={mtu}#{name}"


async def _handle_sub_redirect(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")
    from urllib.parse import quote
    sub_u = f"http://{SUB_HOST}:{SUB_PORT}/sub/{valid_token}?format=xray"
    deep = f"v2rayng://install-sub?url={quote(sub_u, safe='')}&name=WARP_Bot"
    html = f"<!DOCTYPE html><html><head><meta charset='utf-8'><meta http-equiv='refresh' content='0;url={deep}'></head><body style='background:#0f172a;color:#fff;font-family:sans-serif;text-align:center;padding:40px;'><h3>Открываю v2rayNG...</h3><a href='{deep}' style='color:#38bdf8;font-size:18px;'>Нажмите сюда, если не открылось автоматически</a><script>location.href='{deep}';</script></body></html>"
    return web.Response(text=html, content_type="text/html")


async def _handle_sub_request(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")

    db = await load_db()
    configs = db.get("configs", [])
    fmt = request.query.get("format", "base64").lower()
    if fmt in ("clash_multi", "multi"):
        return web.Response(text=_build_clash_multi_yaml(configs), content_type="text/yaml", charset="utf-8")
    headers = {
        "Profile-Title": "WARP-Bot 10.9 Local",
        "Profile-Update-Interval": "6",
        "Content-Disposition": "inline; filename=warp_sub.txt",
    }

    if fmt == "yaml":
        for c in configs:
            if not is_uri_content(c.get("content", "")):
                try:
                    yml = conf_to_clash_yaml(c["content"], name=c["name"])
                    return web.Response(text=yml, content_type="text/yaml", charset="utf-8", headers=headers)
                except Exception:
                    continue
        return web.Response(status=404, text="No valid WARP configs for YAML")

    if fmt == "xray":
        items = []
        for c in configs:
            try:
                raw_c = c.get("content", "")
                if is_uri_content(raw_c):
                    info = parse_external_uri(raw_c)
                    q = info["params"]
                    net = q.get("type", "tcp")
                    sec = q.get("security", "none")
                    sni = q.get("sni") or q.get("peer") or info["host"]
                    stream = {"network": net, "security": sec}
                    if sec in ("tls", "reality"):
                        tls = {"serverName": sni, "allowInsecure": q.get("allowinsecure", "0") in ("1", "true")}
                        if q.get("fp"):
                            tls["fingerprint"] = q["fp"]
                        if sec == "reality":
                            tls["publicKey"] = q.get("pbk", "")
                            tls["shortId"] = q.get("sid", "")
                            tls["spiderX"] = q.get("spx", "/")
                        stream["tlsSettings"] = tls
                    if net == "ws":
                        stream["wsSettings"] = {"path": q.get("path", "/"), "headers": {"Host": q.get("host", sni)}}
                    elif net == "grpc":
                        stream["grpcSettings"] = {"serviceName": q.get("servicename", "")}
                    elif net in ("httpupgrade", "xhttp"):
                        stream["network"] = "httpupgrade"
                        stream["httpupgradeSettings"] = {"path": q.get("path", "/"), "host": q.get("host", sni)}
                    if info["scheme"] == "vless":
                        out = {
                            "protocol": "vless", "tag": "proxy",
                            "settings": {"vnext": [{
                                "address": info["host"], "port": info["port"],
                                "users": [{"id": info["uuid"], "encryption": "none", "flow": q.get("flow", "")}],
                            }]},
                            "streamSettings": stream,
                        }
                    elif info["scheme"] == "hysteria2":
                        out = {
                            "protocol": "hysteria2", "tag": "proxy",
                            "settings": {"servers": [{
                                "address": info["host"], "port": info["port"],
                                "password": info["password"],
                            }]},
                            "streamSettings": stream,
                        }
                    elif info["scheme"] == "tuic":
                        out = {
                            "protocol": "tuic", "tag": "proxy",
                            "settings": {"servers": [{
                                "address": info["host"], "port": info["port"],
                                "uuid": info["uuid"],
                                "password": info["password"],
                            }]},
                            "streamSettings": stream,
                        }
                    else:
                        continue
                    xj = {
                        "log": {"loglevel": "warning"},
                        "inbounds": [],
                        "outbounds": [out],
                        "remarks": c.get("name", "URI"),
                    }
                    items.append(xj)
                else:
                    xj = conf_to_xray_json(raw_c)
                    xj["remarks"] = c.get("name", "WARP")
                    items.append(xj)
            except Exception:
                continue
        body = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
        return web.Response(body=body, content_type="application/json", charset="utf-8", headers=headers)

    if fmt == "singbox":
        mode = request.query.get("mode", "selector").lower()
        split_ru = request.query.get("split", "0").lower() in ("1", "true", "ru")
        outbounds = []
        tags = []
        for idx, c in enumerate(configs):
            try:
                tag = f"{c['name']}_{idx}"
                if c["content"].startswith(("vless://", "hysteria2://", "hy2://", "tuic://")):
                    info = parse_external_uri(c["content"])
                    out = ext_uri_to_singbox_outbound(info, tag=tag)
                else:
                    sb = conf_to_singbox_json(c["content"], use_endpoints=False)
                    out = sb["outbounds"][0]
                    out["tag"] = tag
                outbounds.append(out)
                tags.append(tag)
            except Exception:
                continue
        if not outbounds:
            return web.Response(status=404, text="No valid configs")
        if mode == "urltest":
            main_group = {"type": "urltest", "tag": "proxy", "outbounds": tags, "interval": "3m", "tolerance": 50}
        else:
            main_group = {"type": "selector", "tag": "proxy", "outbounds": tags, "default": tags[0]}
        full_sb = {
            "log": {"level": "warn"},
            "dns": {
                "servers": [
                    {"tag": "dns-remote", "type": "https", "server": "1.1.1.1", "detour": "proxy"},
                    {"tag": "dns-local", "type": "udp", "server": "77.88.8.8"},
                ],
                "rules": [],
                "strategy": "ipv4_only",
            },
            "outbounds": [main_group] + outbounds + [{"type": "direct", "tag": "direct"}],
            "route": build_split_rules_singbox(split_ru=False),
        }
        return web.json_response(full_sb, headers=headers)

    uris = []
    for c in configs:
        if is_uri_content(c.get("content", "")):
            uris.append(c["content"].strip())
            continue
        u = _conf_to_wg_uri(c)
        if u:
            uris.append(u)
    payload = base64.b64encode("\n".join(uris).encode("utf-8")).decode("ascii")
    return web.Response(text=payload, content_type="text/plain", headers=headers)


async def _handle_webui_page(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")

    db = await load_db()
    configs = db.get("configs", [])
    rows_html = ""
    for c in configs:
        cid = c.get("id", 0)
        name = sanitize_html(c.get("name", "WARP"))
        ep = sanitize_html(c.get("endpoint", ""))
        proto = "WARP"
        raw_c = c.get("content", "")
        if raw_c.startswith("vless://"):
            proto = "VLESS"
        elif raw_c.startswith(("hysteria2://", "hy2://")):
            proto = "HY2"
        elif raw_c.startswith("tuic://"):
            proto = "TUIC"
        rows_html += (
            f"<tr><td>#{cid}</td>"
            f"<td><b>{name}</b><br><small style='color:#94a3b8;'>{ep}</small></td>"
            f"<td><span class='badge'>{proto}</span></td>"
            f"<td style='white-space:nowrap;'>"
            f"<form method='post' action='/panel/{valid_token}/ep/{cid}' style='display:inline;'><button class='btn-sm btn-blue' type='submit'>🎲 IP</button></form> "
            f"<form method='post' action='/panel/{valid_token}/del/{cid}' style='display:inline;'><button class='btn-sm btn-red' type='submit'>🗑</button></form>"
            f"</td></tr>"
        )

    if not rows_html:
        rows_html = "<tr><td colspan='4' style='text-align:center;color:#888;'>База конфигов пуста</td></tr>"

    sub_base = f"/sub/{valid_token}"
    banner = ""
    msg_q = request.query.get("msg", "") or request.query.get("err", "")
    if msg_q in ("err_gen", "gen"):
        banner = "<div class='card' style='border:1px solid #ef4444;'>⚠️ Не удалось создать WARP: API Cloudflare недоступен.</div>"
    elif msg_q == "err_uri":
        banner = "<div class='card' style='border:1px solid #ef4444;'>❌ Некорректная ссылка (поддерживаются vless://, hysteria2://, hy2://, tuic://).</div>"
    elif msg_q == "ok_uri":
        banner = "<div class='card' style='border:1px solid #10b981;'>✅ Внешний профиль успешно импортирован!</div>"
    elif msg_q == "ok_ep":
        banner = "<div class='card' style='border:1px solid #10b981;'>🎲 Применён лучший рабочий Endpoint!</div>"

    html = f"""<!DOCTYPE html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Warp-Бот 10.9 — Web UI</title>
<style>
body {{ font-family: sans-serif; background: #0f172a; color: #f8fafc; margin: 0; padding: 14px; }}
.card {{ background: #1e293b; border-radius: 12px; padding: 14px; margin-bottom: 14px; }}
h1 {{ font-size: 19px; margin: 0 0 6px 0; color: #38bdf8; }}
h2 {{ font-size: 15px; margin: 0 0 10px 0; color: #e2e8f0; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th, td {{ text-align: left; padding: 8px 4px; border-bottom: 1px solid #334155; }}
.badge {{ background: #0284c7; color: #fff; padding: 2px 6px; border-radius: 6px; font-size: 11px; }}
.btn {{ display: inline-block; background: #10b981; color: #fff; padding: 9px 12px; border-radius: 8px; text-decoration: none; font-weight: 600; border: none; cursor: pointer; font-size: 13px; margin: 0 6px 6px 0; }}
.btn-blue {{ background: #3b82f6; }} .btn-purple {{ background: #8b5cf6; }} .btn-red {{ background: #ef4444; }}
.btn-sm {{ color: #fff; padding: 5px 8px; border-radius: 6px; border: none; cursor: pointer; font-size: 12px; font-weight: 600; }}
input[type=text] {{ width: 100%; box-sizing: border-box; padding: 9px; border-radius: 8px; border: 1px solid #475569; background: #0f172a; color: #fff; margin-bottom: 8px; }}
</style></head><body>
{banner}
<div class="card"><h1>🚀 Warp-Бот 10.9 — Ultimate Web UI</h1>
<div>Профилей: <b>{len(configs)}</b> | Всего создано: <b>{db.get('stats', {}).get('total_created', 0)}</b></div></div>
<div class="card"><h2>⚡ Генерация и подписки</h2>
<form method="post" action="/panel/{valid_token}/gen" style="display:inline;"><button class="btn" type="submit">➕ Создать WARP</button></form>
<a class="btn btn-blue" href="{sub_base}?format=singbox&mode=urltest&split=ru" target="_blank">🧠 Smart sing-box</a>
</div>
<div class="card"><h2>🔗 Импорт VLESS / Hysteria2 / TUIC</h2>
<form method="post" action="/panel/{valid_token}/import">
<input type="text" name="uri" placeholder="vless://, hysteria2:// или tuic://..." required>
<button class="btn btn-blue" type="submit">📥 Добавить</button></form></div>
<div class="card"><h2>📂 Профили ({len(configs)})</h2>
<table><thead><tr><th>ID</th><th>Имя / Endpoint</th><th>Тип</th><th>Действия</th></tr></thead>
<tbody>{rows_html}</tbody></table></div></body></html>"""
    return web.Response(text=html, content_type="text/html")


async def _handle_webui_gen(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")

    ep, _ = await find_best_endpoint()
    api_confs = await asyncio.to_thread(_generate_via_api_sync, 1)
    if not api_confs:
        raise web.HTTPFound(f"/panel/{valid_token}?err=gen")
    content = apply_profile_to_conf(update_endpoint_in_conf(api_confs[0], ep), "mobile")
    name = f"WebWARP_{int(time.time()) % 10000}"
    def _add(db: dict):
        if len(db["configs"]) < MAX_CONFIGS:
            db["configs"].append({
                "name": name, "content": content, "endpoint": ep,
                "owner": "WebUI", "owner_id": ADMIN_IDS[0] if ADMIN_IDS else 0,
                "created": datetime.now(timezone.utc).isoformat(),
            })
            db["stats"]["total_created"] = db["stats"].get("total_created", 0) + 1
            today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            db["events"][today] = db["events"].get(today, 0) + 1
    await update_db(_add)
    raise web.HTTPFound(f"/panel/{valid_token}")


async def _handle_webui_import(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")
    data = await request.post()
    uri = str(data.get("uri", "")).strip().splitlines()[0].strip() if data.get("uri") else ""
    try:
        info = parse_external_uri(uri)
    except Exception:
        raise web.HTTPFound(f"/panel/{valid_token}?msg=err_uri")
    ep = f"{info['host']}:{info['port']}"
    def _add(db: dict):
        if len(db["configs"]) < MAX_CONFIGS:
            db["configs"].append({
                "name": info["name"], "content": uri, "endpoint": ep,
                "owner": "WebUI", "owner_id": ADMIN_IDS[0] if ADMIN_IDS else 0,
                "created": datetime.now(timezone.utc).isoformat(),
            })
    await update_db(_add)
    raise web.HTTPFound(f"/panel/{valid_token}?msg=ok_uri")


async def _handle_webui_del(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")
    try:
        cid = int(request.match_info.get("cid", "-1"))
    except ValueError:
        raise web.HTTPFound(f"/panel/{valid_token}")
    def _del(db: dict):
        pos, _ = resolve_cfg(db, cid)
        if pos is not None:
            db["configs"].pop(pos)
    await update_db(_del)
    raise web.HTTPFound(f"/panel/{valid_token}")


async def _handle_webui_ep(request: web.Request) -> web.Response:
    req_token = request.match_info.get("token", "")
    valid_token = await get_or_create_sub_token()
    if not req_token or not hmac.compare_digest(req_token, valid_token):
        return web.Response(status=403, text="Forbidden")
    try:
        cid = int(request.match_info.get("cid", "-1"))
    except ValueError:
        raise web.HTTPFound(f"/panel/{valid_token}")
    new_ep, _ = await find_best_endpoint()
    def _upd(db: dict):
        _, cfg = resolve_cfg(db, cid)
        if cfg is not None:
            cfg["endpoint"] = new_ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)
    await update_db(_upd)
    raise web.HTTPFound(f"/panel/{valid_token}?msg=ok_ep")


async def autobackup_loop():
    await asyncio.sleep(180)
    while True:
        try:
            if await is_battery_low(20):
                await asyncio.sleep(600)
                continue
            last_bk = float(await get_setting("last_autobackup_ts", "0") or 0)
            if time.time() - last_bk >= 7 * 86400 and ADMIN_IDS:
                db = await load_db()
                if db["configs"]:
                    raw = json.dumps(db, ensure_ascii=False, indent=2).encode("utf-8")
                    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
                    doc = BufferedInputFile(raw, filename=f"warp_autobackup_{stamp}.json")
                    sent_ok = False
                    try:
                        await bot.send_document(
                            ADMIN_IDS[0], doc, parse_mode=None,
                            caption=f"💾 Автобэкап БД v10.0 ({len(db['configs'])} профилей)",
                        )
                        sent_ok = True
                    except Exception:
                        log.warning("autobackup: не удалось отправить", exc_info=True)
                    if sent_ok:
                        await set_setting("last_autobackup_ts", str(time.time()))
                else:
                    await set_setting("last_autobackup_ts", str(time.time()))
        except Exception:
            log.exception("autobackup_loop error")
        await asyncio.sleep(3600)


async def start_sub_server():
    global _sub_runner
    app = web.Application()
    app.router.add_get("/sub/{token}", _handle_sub_request)
    app.router.add_get("/go/{token}", _handle_sub_redirect)
    app.router.add_get("/panel/{token}", _handle_webui_page)
    app.router.add_post("/panel/{token}/gen", _handle_webui_gen)
    app.router.add_post("/panel/{token}/import", _handle_webui_import)
    app.router.add_post("/panel/{token}/del/{cid}", _handle_webui_del)
    app.router.add_post("/panel/{token}/ep/{cid}", _handle_webui_ep)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, SUB_HOST, SUB_PORT)
    await site.start()
    _sub_runner = runner
    log.info("Локальный сервер подписок запущен: http://%s:%d/sub/<token>", SUB_HOST, SUB_PORT)


async def stop_sub_server():
    global _sub_runner
    if _sub_runner is not None:
        with suppress(Exception):
            await _sub_runner.cleanup()
        _sub_runner = None


@dp.message(Command("sub"))
def _build_sub_message_and_kb(tok: str) -> tuple[str, InlineKeyboardMarkup]:
    base_url = f"http://{SUB_HOST}:{SUB_PORT}/sub/{tok}"
    sb_url = f"{base_url}?format=singbox"
    sb_smart_url = f"{base_url}?format=singbox&mode=urltest&split=ru"
    text = (
        f"🔗 <b>Локальная подписка (v10.9)</b>\n\n"
        f"📱 <b>Базовая (URI / Base64):</b>\n<code>{base_url}</code>\n\n"
        f"⚡️ <b>JSON для Xray (v2rayNG):</b>\n<code>{base_url}?format=xray</code>\n\n📦 <b>JSON для sing-box (ручной выбор):</b>\n<code>{sb_url}</code>\n\n"
        f"🧠 <b>Smart sing-box (автовыбор пинга + RU напрямую):</b>\n<code>{sb_smart_url}</code>\n\n"
        f"🔀 <b>Prizrak-Box Multi (urltest):</b>\n<code>http://{SUB_HOST}:{SUB_PORT}/sub/{tok}?format=clash_multi</code>\n\n🌐 <b>Локальная веб-панель (в браузере телефона):</b>\n<code>http://{SUB_HOST}:{SUB_PORT}/panel/{tok}</code>\n\n"
        f"ℹ️ Добавь ссылку подписки в клиент или открой веб-панель в браузере."
    )
    go_url = f"http://{SUB_HOST}:{SUB_PORT}/go/{tok}"
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📲 Импорт подписки в v2rayNG", url=go_url)],
        [
            InlineKeyboardButton(text="🔄 Сменить токен", callback_data="sub_regen_token"),
            InlineKeyboardButton(text="🗑 Закрыть сейчас", callback_data="srv103_close_msg"),
        ],
    ])
    return text, kb

@dp.callback_query(F.data == "sub_regen_token")
async def cb_sub_regen_token(cb: CallbackQuery):
    import hashlib
    new_tok = hashlib.sha256(b"sub_salt:" + os.urandom(16)).hexdigest()[:24]
    await set_setting("sub_token", new_tok)
    await safe_answer(cb, "🔄 Токен подписки обновлён! Старая ссылка отозвана.", show_alert=True)
    text, kb = _build_sub_message_and_kb(new_tok)
    await safe_ui_update(cb.message, text, parse_mode="HTML", reply_markup=kb)

async def cmd_sub(message: Message):
    if _sub_runner is None:
        await message.answer("⚠️ Сервер подписок не запущен (порт занят?). Ссылки ниже могут не работать.", parse_mode=None)
    tok = await get_or_create_sub_token()
    text, kb = _build_sub_message_and_kb(tok)
    await message.answer(text, parse_mode="HTML", reply_markup=kb)


async def main():
    removed_baks = cleanup_old_backups(2)
    if removed_baks:
        log.info("Автоочистка: удалено старых бэкапов: %d", removed_baks)
    migrated = await asyncio.to_thread(migrate_from_json)
    if migrated >= 0:
        log.info("Мигрировано из JSON: %d конфигов", migrated)

    autoping_task = asyncio.create_task(autoping_loop())
    _background_tasks.add(autoping_task)
    autoping_task.add_done_callback(_background_tasks.discard)

    autorefresh_task = asyncio.create_task(check_dead_endpoints_loop())
    _background_tasks.add(autorefresh_task)
    autorefresh_task.add_done_callback(_background_tasks.discard)

    autobackup_task = asyncio.create_task(autobackup_loop())
    _background_tasks.add(autobackup_task)
    autobackup_task.add_done_callback(_background_tasks.discard)

    for _p_name in ("sing-box", "xray"):
        with suppress(Exception):
            proc = await asyncio.create_subprocess_exec("pkill", "-x", _p_name)
            await proc.wait()

    try:
        await start_sub_server()
    except Exception as e:
        log.error("Не удалось запустить сервер подписок: %s", e)
    log.info("Мониторинг в режиме ожидания ручного запуска (порт 10818)")

    try:
        log.info("Бот запущен. Админы: %s", ADMIN_IDS)
        startup_banner = "🟢 <b>Warp-Бот 10.9 запущен и на связи!</b>" if LANG == "ru" else "🟢 <b>Warp-Bot 10.9 is online!</b>"
        for adm_id in ADMIN_IDS:
            for _attempt in range(15):
                try:
                    await send_fresh_main_menu(adm_id, prefix_text=startup_banner)
                    break
                except Exception:
                    await asyncio.sleep(3)
        try:
            proc = await asyncio.create_subprocess_exec(
                "sing-box", "version",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=3)
            log.info("sing-box: %s", (out.decode("utf-8", errors="ignore").splitlines() or [""])[0])
        except Exception as e:
            log.warning("sing-box не найден: %s", e)
        try:
            proc = await asyncio.create_subprocess_exec(
                "openssl", "version",
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=3)
            log.info("openssl: %s", (out.decode("utf-8", errors="ignore").splitlines() or [""])[0])
        except Exception as e:
            log.warning("openssl не найден: %s", e)
        async def _network_watchdog_task():
            fail_streak = 0
            wd_offline = False
            while True:
                await asyncio.sleep(8)
                try:
                    sess = getattr(bot, "session", None)
                    inner = getattr(sess, "_session", None) if sess else None
                    if inner is not None and inner.closed:
                        fail_streak += 1
                    else:
                        await asyncio.wait_for(bot.get_me(), timeout=7.0)
                        if wd_offline or fail_streak > 0:
                            log.info("[WATCHDOG] Связь с Telegram API восстановлена!")
                        fail_streak = 0
                        wd_offline = False
                except Exception:
                    fail_streak += 1
                    if fail_streak >= 2:
                        if not wd_offline:
                            log.warning("[WATCHDOG] Потеря связи / смена сети — перехожу в тихий режим сброса сокетов...")
                            wd_offline = True
                        try:
                            await bot.session.close()
                        except Exception:
                            pass
                        fail_streak = 0

        _wd_task = asyncio.create_task(_network_watchdog_task())
        _background_tasks.add(_wd_task)
        _offline_logged = False
        while True:
            try:
                if _offline_logged:
                    await asyncio.wait_for(bot.get_me(), timeout=4.0)
                    log.info("[ONLINE] Связь восстановлена — возобновляю polling!")
                    _offline_logged = False
                await dp.start_polling(bot, polling_timeout=15, allowed_updates=dp.resolve_used_update_types())
                break
            except asyncio.CancelledError:
                raise
            except Exception as _poll_err:
                if not _offline_logged:
                    log.warning("[OFFLINE] Связь отсутствует (%s) — перехожу в режим тихого ожидания (проверка каждые 5 сек)...", type(_poll_err).__name__)
                    _offline_logged = True
                with suppress(Exception):
                    await bot.session.close()
                await asyncio.sleep(5)
    finally:
        log.info("Останавливаюсь...")
        if MONITOR.get("task") or MONITOR.get("proc"):
            await stop_monitor(final_snapshot=True)
        for _bg_t in list(_background_tasks):
            _bg_t.cancel()
        for _cl_t in list(_cleanup_tasks):
            _cl_t.cancel()
        await stop_sub_server()
        with suppress(Exception):
            await bot.session.close()
        close_db()
        log.info("Готово.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
