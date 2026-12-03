"""
WARP sing-box Telegram Bot — Telegram-бот для генерации и проверки конфигов
Cloudflare WARP / AmneziaWG с локальной проверкой через sing-box (Termux / Linux).

Версия: 7.2 (полировка: docstrings, улучшенная заглушка настроек).
Настройка: через переменные окружения BOT_TOKEN и ADMIN_IDS (см. README)
либо правкой констант в разделе НАСТРОЙКИ ниже.
"""
import asyncio
import glob
import io
import ipaddress
import json
import logging
import os
import random
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import zipfile
from collections import defaultdict
from contextlib import suppress
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from aiogram import BaseMiddleware, Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramUnauthorizedError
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
# НАСТРОЙКИ (Termux-friendly)
# ==========================================
# Способ 1 (рекомендуется): переменные окружения — токен не попадёт в код и в git.
#   export BOT_TOKEN="123456789:AA..."
#   export ADMIN_IDS="123456789,987654321"
# Способ 2 (проще): впиши значения прямо в строки ниже и сохрани файл.

TOKEN = os.getenv("BOT_TOKEN", "").strip() or "СЮДА_ВПИШИ_ТОКЕН"

_admin_env = os.getenv("ADMIN_IDS", "")
ADMIN_IDS = [int(x) for x in _admin_env.replace(" ", "").split(",") if x.strip().isdigit()]
if not ADMIN_IDS:
    ADMIN_IDS = []  # впиши сюда свои ID: [123456789] или [123456789, 987654321]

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
# если WARP_DB указывает на старый .json — используем его как источник миграции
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
AUTO_PING_CHOICES = [1, 3, 6, 12, 24]  # часы
MAX_CONFIG_CONTENT = 100_000  # символов на один конфиг
ZIP_SEND_LIMIT = 45 * 1024 * 1024  # лимит Telegram на документ

# ==========================================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("warp_bot")

if not TOKEN or TOKEN.startswith("СЮДА"):
    log.error("TOKEN не задан! Либо export BOT_TOKEN='123:ABC', либо впиши токен в переменную TOKEN в начале файла.")
    sys.exit(1)

if not ADMIN_IDS:
    log.error("ADMIN_IDS не задан! Либо export ADMIN_IDS='123456789', либо впиши ID в список ADMIN_IDS в начале файла.")
    sys.exit(1)

class SQLiteFSMStorage(BaseStorage):
    """Персистентный FSM: незавершённые диалоги переживают перезапуск бота."""

    @staticmethod
    def _scope(key) -> str:
        """Ключ диалога в виде строки 'chat:user:dest' для таблицы fsm."""
        dest = getattr(key, "destination", "") or ""
        return f"{key.chat_id}:{key.user_id}:{dest}"

    async def set(self, key, value):
        """Сохраняет текущее состояние диалога (state, без data)."""
        scope, state = self._scope(key), value if value else ""
        def _op():
            """Блокирующая запись state в SQLite (исполняется в отдельном потоке)."""
            with _get_conn():
                _get_conn().execute(
                    "INSERT INTO fsm (scope, state, data) VALUES (?, ?, '') "
                    "ON CONFLICT(scope) DO UPDATE SET state=excluded.state",
                    (scope, state),
                )
        await asyncio.to_thread(_op)

    async def get(self, key):
        """Возвращает {'state', 'data'} диалога либо None, если диалог чист."""
        scope = self._scope(key)
        def _op():
            """Блокирующее чтение диалога из SQLite (в отдельном потоке)."""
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
        """Дополняет data диалога новыми ключами, не трогая state."""
        scope = self._scope(key)
        def _op():
            """Читает data, сливает с новыми ключами и пишет обратно (в отдельном потоке)."""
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
        """Полностью стирает диалог (state и data)."""
        scope = self._scope(key)
        def _op():
            """Блокирующее удаление записи диалога (в отдельном потоке)."""
            with _get_conn():
                _get_conn().execute("DELETE FROM fsm WHERE scope=?", (scope,))
        await asyncio.to_thread(_op)


bot = Bot(token=TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.MARKDOWN))
dp = Dispatcher()

SENT_MEDIA: dict[int, list[int]] = defaultdict(list)
_db_lock = asyncio.Lock()
_gen_lock = asyncio.Lock()
_last_action: dict[int, float] = {}
_cleanup_tasks: set[asyncio.Task] = set()


class AdminMiddleware(BaseMiddleware):
    """Пропускает только админов из ADMIN_IDS: проверка доступа, фильтр чатов и антифлуд в одном месте."""

    async def __call__(self, handler, event, data):
        """Проверяет доступ, ограничивает частоту действий и глушит частые ошибки Telegram (форbidden и падения хендлеров)."""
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
        if len(_last_action) > 100:  # защита от роста словаря
            oldest = sorted(_last_action, key=lambda k: _last_action[k])[:-50]
            for k in oldest:
                _last_action.pop(k, None)

        try:
            return await handler(event, data)
        except TelegramForbiddenError:
            log.warning("Bot blocked by user %s", user.id)
        except Exception:
            log.exception("Handler error (user=%s, event=%s)", user.id, type(event).__name__)


dp.message.middleware(AdminMiddleware())
dp.callback_query.middleware(AdminMiddleware())


class BotStates(StatesGroup):
    """Состояния FSM: ручной ввод endpoint и имени/тега при создании и переименовании конфигов."""
    waiting_custom_endpoint = State()
    waiting_custom_tag = State()
    waiting_rename = State()
    waiting_change_ep_custom = State()
    waiting_mass_ep_custom = State()


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)([a-zA-Z0-9_](?:[a-zA-Z0-9_-]{0,61}[a-zA-Z0-9_])?\.)+[a-zA-Z]{2,}$"
)


def is_safe_host(host: str) -> bool:
    """IP-адрес или корректный домен — то, что можно безопасно передать в ping."""
    if not host or len(host) > 253:
        return False
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return bool(_HOSTNAME_RE.match(host))


def validate_endpoint(ep: str) -> bool:
    """Проверяет строку 'host:port' (IPv4/IPv6/домен, порт 1-65535). True, если endpoint корректен."""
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
    """Убирает из имени файла запрещённые символы и обрезает до max_len."""
    if not name:
        return ""
    cleaned = re.sub(r'[\\/*?:"<>|\n\r\x00]', "", str(name).strip())
    cleaned = cleaned.lstrip(".")
    return cleaned[:max_len]


def is_valid_index(idx: int, length: int) -> bool:
    """Проверяет, что индекс в пределах списка (защита от выхода за границы)."""
    return 0 <= idx < length


async def safe_ui_update(
    message: Message,
    text: str,
    reply_markup=None,
    parse_mode: Optional[str] = "Markdown",
) -> Optional[Message]:
    # edit_text -> повтор с parse_mode=None -> новое сообщение
    """Надёжно обновляет сообщение: edit_text -> повтор без разметки -> новое сообщение. Возвращает Message или None."""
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
                try:  # повторная попытка без разметки, а не сразу новое сообщение
                    await message.edit_text(text, parse_mode=None, reply_markup=reply_markup)
                    return message
                except TelegramBadRequest:
                    pass

    try:
        return await message.answer(text, parse_mode=parse_mode, reply_markup=reply_markup)
    except TelegramBadRequest:
        return await message.answer(text, reply_markup=reply_markup)


async def _delayed_delete(chat_id: int, message_id: int, delay: int):
    """Ждёт delay секунд, удаляет сообщение и убирает его ID из списка SENT_MEDIA."""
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


def schedule_message_cleanup(sent_msg: Message, delay: int = AUTO_DELETE_SECONDS):
    """Регистрирует сообщение на автоудаление через delay секунд."""
    if not sent_msg or delay <= 0:
        return
    chat_id, mid = sent_msg.chat.id, sent_msg.message_id
    lst = SENT_MEDIA[chat_id]
    lst.append(mid)
    if len(lst) > MAX_SENT_PER_CHAT:  # не даём списку расти бесконечно
        del lst[: len(lst) - MAX_SENT_PER_CHAT]
    task = asyncio.create_task(_delayed_delete(chat_id, mid, delay))
    _cleanup_tasks.add(task)
    task.add_done_callback(_cleanup_tasks.discard)


def _sanitize_db_structure(data: dict) -> dict:
    """Чистит импортируемый JSON: отбрасывает битые конфиги, восстанавливает имена и endpoint'ы."""
    clean_configs = []
    for item in data.get("configs", []):
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, str) or "[Interface]" not in content or "[Peer]" not in content:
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
    return {"configs": clean_configs, "stats": {"total_created": total_created}}


_conn_local = threading.local()


def _get_conn() -> sqlite3.Connection:
    """Отдельное соединение на каждый поток: WAL безопасно держит несколько соединений."""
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
    """Закрывает соединение SQLite текущего потока (вызывать перед выходом из процесса)."""
    conn = getattr(_conn_local, "conn", None)
    if conn is not None:
        with suppress(Exception):
            conn.close()
        _conn_local.conn = None


def _load_db_sync() -> dict:
    """Блокирующее чтение всей базы в словарь {'configs', 'stats', 'events'} (в потоке-исполнителе)."""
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
    """Полная перезапись базы (используется при импорте/восстановлении)."""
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
    """Асинхронно читает базу под локом _db_lock и возвращает словарь конфигов и статистики."""
    async with _db_lock:
        return await asyncio.to_thread(_load_db_sync)


async def save_db(data: dict):
    """Полная перезапись — только для восстановления базы из JSON."""
    async with _db_lock:
        await asyncio.to_thread(_save_db_sync, data)


# Атомарный цикл "прочитал -> изменил -> записал" под одним локом.
# Убирает гонку при двух почти одновременных действиях админа.
async def update_db(mutate: Callable[[dict], object]) -> dict:
    """Атомарно читает базу, применяет mutate и пишет обратно под одним локом (без гонок при одновременных действиях)."""
    async with _db_lock:
        db = await asyncio.to_thread(_load_db_sync)
        result = mutate(db)
        if asyncio.iscoroutine(result):
            result = await result
        await asyncio.to_thread(_save_db_sync, db)
        # None = mutate ничего не вернул (обычная мутация) -> отдаём базу,
        # иначе возвращаем результат mutate (строку/bool) для проверок вызывающего кода
        return db if result is None else result


def _get_setting_sync(key: str, default=None):
    """Блокирующее чтение значения из таблицы settings (в потоке-исполнителе)."""
    row = _get_conn().execute("SELECT v FROM settings WHERE k=?", (key,)).fetchone()
    return row["v"] if row else default


def _set_setting_sync(key: str, value):
    """Блокирующая запись значения в таблицу settings (в потоке-исполнителе)."""
    with _get_conn():
        _get_conn().execute("INSERT OR REPLACE INTO settings (k, v) VALUES (?, ?)", (key, str(value)))


async def get_setting(key: str, default=None):
    """Асинхронно читает настройку из таблицы settings."""
    return await asyncio.to_thread(_get_setting_sync, key, default)


async def set_setting(key: str, value):
    """Асинхронно сохраняет настройку в таблицу settings."""
    await asyncio.to_thread(_set_setting_sync, key, value)


def _bump_event_sync(n: int):
    """Увеличивает счётчик событий за сегодня (UTC) на n."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _get_conn():
        _get_conn().execute(
            "INSERT INTO events (d, n) VALUES (?, ?) "
            "ON CONFLICT(d) DO UPDATE SET n = n + excluded.n",
            (today, max(1, int(n))),
        )


def migrate_from_json() -> int:
    """Переносит warp_configs.json в SQLite при первом запуске. Возвращает число конфигов или -1."""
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
    """Блокирующая генерация PNG QR-кода из текста (в потоке-исполнителе)."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=8, border=2)
    qr.add_data(text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def make_qr_bytes(text: str) -> bytes:
    """Асинхронно генерирует PNG QR-кода из текста."""
    return await asyncio.to_thread(_make_qr_bytes_sync, text)


def set_conf_param(content: str, section: str, key: str, value: str) -> str:
    """Меняет 'key = value' в секции конфига; если ключа нет — добавляет его в начало секции."""
    pattern = rf"^({re.escape(key)}\s*=\s*).*$"
    if re.search(pattern, content, flags=re.MULTILINE):
        # lambda вместо \g<1>: значение не интерпретируется как ссылка на группу
        return re.sub(pattern, lambda m: f"{m.group(1)}{value}", content, count=1, flags=re.MULTILINE)
    sec = rf"(\[{re.escape(section)}\]\s*)"
    if re.search(sec, content):
        return re.sub(sec, lambda m: f"{m.group(1)}{key} = {value}\n", content, count=1)
    return content


def update_endpoint_in_conf(c: str, ep: str) -> str:
    """Подменяет Endpoint в секции [Peer]."""
    return set_conf_param(c, "Peer", "Endpoint", ep)


def update_mtu_in_conf(c: str, mtu: str) -> str:
    """Подменяет MTU в секции [Interface]."""
    return set_conf_param(c, "Interface", "MTU", mtu)


def update_awg_in_conf(c: str, jc: str, jmin: str, jmax: str) -> str:
    """Записывает параметры обфускации AmneziaWG (Jc/Jmin/Jmax) в [Interface]."""
    for k, v in (("Jc", jc), ("Jmin", jmin), ("Jmax", jmax)):
        c = set_conf_param(c, "Interface", k, v)
    return c


def apply_profile_to_conf(c: str, key: str) -> str:
    """Применяет к конфигу профиль из GEN_PROFILES (MTU + AWG-пресет)."""
    p = GEN_PROFILES.get(key, GEN_PROFILES["default"])
    if p["mtu"]:
        c = update_mtu_in_conf(c, p["mtu"])
    if p["awg"]:
        a = AWG_PRESETS[p["awg"]]
        c = update_awg_in_conf(c, a["Jc"], a["Jmin"], a["Jmax"])
    return c


def build_zip_bytes(configs: list[dict]) -> bytes:
    # sanitize_filename + борьба с дублями имён внутри архива
    """Собирает ZIP из списка конфигов, гарантируя уникальность имён файлов внутри архива."""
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
    """Пингует 'host:port' (пингуется только host). Возвращает (жив, задержка_мс, подпись)."""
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
    """Генерирует count случайных endpoint'ов из подсетей и портов Cloudflare."""
    candidates = set()
    tries = 0
    while len(candidates) < count and tries < count * 10:
        candidates.add(f"{random.choice(CF_SUBNETS)}.{random.randint(1, 254)}:{random.choice(CF_PORTS)}")
        tries += 1
    return list(candidates)


async def scan_best_endpoints(pool: list[str], top_n: int = 5) -> list[tuple[str, float, str]]:
    """Параллельно пингует пул endpoint'ов и возвращает top_n живых, отсортированных по задержке."""
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in pool))
    alive = [(ep, ms, lbl) for ep, (ok, ms, lbl) in zip(pool, results) if ok]
    alive.sort(key=lambda x: x[1])
    return alive[:top_n]


async def find_best_endpoint() -> tuple[str, str]:
    """Ищет самый быстрый endpoint (статические + случайные адреса). Фолбэк — ENDPOINTS[0]."""
    pool = list(set(ENDPOINTS + generate_random_cf_endpoints(10)))
    top = await scan_best_endpoints(pool, top_n=1)
    if top:
        return top[0][0], top[0][2]
    return ENDPOINTS[0], "⚠️ Без ответа (резерв)"


# ==========================================
# sing-box: конвертация и проверка конфигов
# ==========================================

SB_LOG = logging.getLogger("warp_bot.singbox")


def conf_to_singbox_json(conf_text: str, use_endpoints: bool = True, clash_port: Optional[int] = None) -> dict:
    """WireGuard .conf -> JSON sing-box. Схема endpoints (1.11+), фолбэк на outbounds."""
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
        "type": "wireguard",
        "tag": "proxy",
        "system": False,
        "address": addresses,
        "private_key": private_key,
        "peers": [
            {
                "address": server,
                "port": server_port,
                "public_key": public_key,
                "allowed_ips": ["0.0.0.0/0", "::/0"],
            }
        ],
    }
    psk = peer.get("PresharedKey", "")
    if psk:
        wg["peers"][0]["pre_shared_key"] = psk
    mtu = iface.get("MTU")
    if mtu:
        wg["mtu"] = int(mtu)

    sb: dict = {"log": {"level": "warn"}}
    if use_endpoints:
        sb["endpoints"] = [wg]
        sb["outbounds"] = [{"type": "direct", "tag": "direct"}]
        sb["route"] = {"final": "proxy"}
    else:  # старые версии sing-box: WireGuard как outbound
        sb["outbounds"] = [wg, {"type": "direct", "tag": "direct"}]
    if clash_port:
        sb["experimental"] = {
            "clash_api": {
                "external_controller": f"127.0.0.1:{clash_port}",
                "default_mode": "rule",
            },
            "cache_file": {"enabled": False},
        }
    return sb


async def validate_with_singbox(conf_text: str) -> tuple[bool, str]:
    """Проверяет .conf через sing-box check, не поднимая туннель. Возвращает (успех, сообщение)."""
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
                    continue  # старая версия sing-box -> пробуем схему outbounds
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
# Мониторинг трафика через sing-box (Clash API)
# ==========================================

TRAFFIC_POLL_SEC = 2       # опрос /traffic
TRAFFIC_SNAPSHOT_SEC = 30  # снимок в SQLite
TRAFFIC_MAX_ROWS = 2000    # сколько снимков держим в базе

MONITOR: dict = {
    "task": None, "proc": None, "port": 0, "tmp": None,
    "cfg_idx": -1, "name": "", "started": 0.0, "chat_id": 0,
    "up": 0.0, "down": 0.0,           # итог за сессию (интеграл скорости)
    "cur_up": 0.0, "cur_down": 0.0,   # текущая скорость, Б/с
    "snap_up": 0.0, "snap_down": 0.0, # что уже записано в базу
    "limit_s": 0, "warned": False, "last_ok": 0.0,
    "view_idx": -1, "view_name": "",
}


def _fmt_bytes(n: float) -> str:
    """Форматирует байты в человекочитаемый вид (Б/КБ/МБ/ГБ/ТБ)."""
    n = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if n < 1024 or unit == "ТБ":
            return f"{n:.0f} {unit}" if unit == "Б" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ТБ"


def _traffic_snapshot_sync(cfg_idx: int, up_delta: int, down_delta: int):
    """Пишет ДЕЛЬТУ трафика (за интервал), чтобы суммы в /stats были честными."""
    try:
        now = datetime.now(timezone.utc).isoformat()
        with _get_conn() as conn:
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
    """Блокирующее чтение последних limit снимков трафика (в потоке-исполнителе)."""
    try:
        rows = _get_conn().execute(
            "SELECT config_id, ts, up_bytes, down_bytes FROM traffic ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [(r["config_id"], r["ts"], r["up_bytes"], r["down_bytes"]) for r in rows]
    except Exception:
        return []


def _traffic_totals_sync() -> tuple[int, int]:
    """Блокирующий подсчёт суммарного трафика по всем снимкам (в потоке-исполнителе)."""
    try:
        r = _get_conn().execute(
            "SELECT COALESCE(SUM(up_bytes),0) AS u, COALESCE(SUM(down_bytes),0) AS d FROM traffic"
        ).fetchone()
        return int(r["u"]), int(r["d"])
    except Exception:
        return 0, 0


async def _find_free_port() -> int:
    """Находит свободный TCP-порт на 127.0.0.1 для Clash API."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _traffic_api_request(port: int) -> Optional[dict]:
    """GET /traffic у Clash API. Отдаёт ПОТОК СКОРОСТЕЙ: {"up": Б/с, "down": Б/с}."""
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
    """Останавливает мониторинг: убивает sing-box, удаляет временный файл, пишет финальный снимок в базу."""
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
        "cur_up": 0.0, "cur_down": 0.0,
    })


async def monitor_loop():
    """Фоновый цикл: опрашивает Clash API, копит трафик, пишет снимки и следит за лимитом времени."""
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
            if limit and now - MONITOR["started"] >= limit and not MONITOR.get("warned"):
                MONITOR["warned"] = True
                chat = MONITOR.get("chat_id")
                if chat:
                    with suppress(Exception):
                        await bot.send_message(
                            chat,
                            f"⏹ Автоостановка мониторинга «{MONITOR['name']}»\n"
                            f"⏱ {int(limit // 60)} мин | ⬆️ {_fmt_bytes(MONITOR['up'])} | ⬇️ {_fmt_bytes(MONITOR['down'])}",
                            parse_mode=None,
                        )
                break
        # процесс sing-box умер сам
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
    """Запускает sing-box с Clash API для конфига idx. Возвращает (успех, сообщение)."""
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
    MONITOR.clear()
    MONITOR.update({
        "proc": proc, "port": port, "tmp": tmp_path, "cfg_idx": idx,
        "name": cfg["name"], "started": time.time(), "chat_id": chat_id,
        "up": 0.0, "down": 0.0, "cur_up": 0.0, "cur_down": 0.0,
        "snap_up": 0.0, "snap_down": 0.0,
        "limit_s": 0, "warned": False, "task": None, "last_ok": time.time(),
        "view_idx": idx, "view_name": cfg["name"],
    })
    MONITOR["task"] = asyncio.create_task(monitor_loop())
    return True, "✅ Мониторинг запущен"


def _monitor_text() -> str:
    """Собирает текст карточки мониторинга в зависимости от статуса (запущен/остановлен)."""
    if MONITOR.get("proc") is None:
        return (
            f"📈 Мониторинг трафика\n\n"
            f"Конфиг: {MONITOR.get('view_name') or '—'}\n"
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
        f"📈 Мониторинг трафика\n\n"
        f"Конфиг: {MONITOR['name']}\n"
        f"Статус: 🟢 Работает ({mins} мин, лимит {limit_txt})\n\n"
        f"Скорость сейчас:\n"
        f"  ⬆️ {_fmt_bytes(MONITOR['cur_up'])}/с\n"
        f"  ⬇️ {_fmt_bytes(MONITOR['cur_down'])}/с\n\n"
        f"Итог за сессию:\n"
        f"  ⬆️ {_fmt_bytes(MONITOR['up'])}\n"
        f"  ⬇️ {_fmt_bytes(MONITOR['down'])}\n\n"
        f"Снимки: каждые {TRAFFIC_SNAPSHOT_SEC} сек -> SQLite"
    )


def _monitor_buttons() -> list[list[InlineKeyboardButton]]:
    """Собирает клавиатуру карточки мониторинга (запуск/остановка, лимиты, график)."""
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
    """Перерисовывает карточку мониторинга (с фолбэком на отправку без разметки)."""
    await safe_ui_update(
        message, _monitor_text(), parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=_monitor_buttons()),
    )


@dp.callback_query(F.data.startswith("mon_open_"))
async def mon_open(cb: CallbackQuery):
    """cb: открыть карточку мониторинга для конфига (без запуска)."""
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
    """cb: запустить мониторинг выбранного конфига."""
    try:
        idx = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    await cb.answer("🚀 Запускаю sing-box...")
    ok, msg = await start_monitor(idx, cb.message.chat.id)
    if not ok:
        sent = await cb.message.answer(f"⚠️ Мониторинг не запущен.\n{msg}", parse_mode=None)
        schedule_message_cleanup(sent)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_stop")
async def mon_stop(cb: CallbackQuery):
    """cb: остановить мониторинг и показать итог."""
    await cb.answer("⏹ Останавливаю...")
    await stop_monitor(final_snapshot=True)
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_card")
async def mon_card(cb: CallbackQuery):
    """cb: обновить карточку мониторинга (например, после смены статуса)."""
    await cb.answer()
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data.startswith("mon_lim_"))
async def mon_lim(cb: CallbackQuery):
    """cb: установить лимит автоостановки мониторинга (5/15/60 мин)."""
    try:
        limit = int(cb.data.rsplit("_", 1)[1])
    except (ValueError, IndexError):
        return
    if MONITOR.get("proc") is None:
        await cb.answer("Мониторинг не запущен", show_alert=True)
        return
    MONITOR["limit_s"] = limit
    MONITOR["started"] = time.time()  # таймер с момента установки лимита
    MONITOR["warned"] = False
    await cb.answer(f"⏱ Лимит {limit // 60} мин установлен")
    await _render_monitor_card(cb.message)


@dp.callback_query(F.data == "mon_chart")
async def mon_chart(cb: CallbackQuery):
    """cb: построить график трафика по снимкам из базы."""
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
    rows = list(reversed(rows))  # от старых к новым
    xs, ys_up, ys_down = [], [], []
    prev = None
    for _, ts, up, down in rows:
        try:
            t = datetime.fromisoformat(ts)
        except ValueError:
            continue
        if prev is not None:
            dts = (t - prev[0]).total_seconds()
            if dts > 0:
                xs.append(t)
                ys_up.append(max(0.0, (up - prev[1]) / dts))
                ys_down.append(max(0.0, (down - prev[2]) / dts))
        prev = (t, up, down)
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
    sent = await cb.message.answer_photo(photo, caption=f"📊 Скорость: {MONITOR.get('view_name', '')}")
    schedule_message_cleanup(sent)


@dp.message(Command("traffic"))
async def cmd_traffic(message: Message):
    """/traffic — карточка мониторинга трафика (выбор конфига, запуск/остановка)."""
    if MONITOR.get("proc") is not None:
        mins = int((time.time() - MONITOR["started"]) // 60)
        text = (
            f"📈 Мониторинг «{MONITOR['name']}» — 🟢 работает ({mins} мин)\n"
            f"Скорость сейчас: ⬆️ {_fmt_bytes(MONITOR['cur_up'])}/с, ⬇️ {_fmt_bytes(MONITOR['cur_down'])}/с\n"
            f"Итог за сессию: ⬆️ {_fmt_bytes(MONITOR['up'])}, ⬇️ {_fmt_bytes(MONITOR['down'])}"
        )
        await message.answer(text, parse_mode=None)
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
            f"{ts[:16].replace('T', ' ')} — {name}: ⬆️ {_fmt_bytes(up)}, ⬇️ {_fmt_bytes(down)}"
        )
    await message.answer("📈 Последние снимки трафика (за интервал):\n\n" + "\n".join(lines), parse_mode=None)


# --- проверка конфигов через sing-box ---

@dp.callback_query(F.data == "sbcheck_all")
async def cb_singbox_check_all(cb: CallbackQuery):
    """cb: проверить все конфиги через sing-box (батч)."""
    await cb.answer("🧪 Проверяю все конфиги...")
    db = await load_db()
    cfgs = db["configs"][:50]
    if not cfgs:
        await cb.answer("База пуста!", show_alert=True)
        return
    sem = asyncio.Semaphore(3)
    results: list[tuple[bool, str]] = [None] * len(cfgs)  # type: ignore

    async def _one(i: int, c: dict):
        """Проверяет один конфиг через sing-box и возвращает строку результата."""
        async with sem:
            results[i] = await validate_with_singbox(c["content"])

    await asyncio.gather(*(_one(i, c) for i, c in enumerate(cfgs)))
    ok_n = sum(1 for r in results if r and r[0])
    lines = [f"{'✅' if r and r[0] else '❌'} {c['name']}" for c, r in zip(cfgs, results)]
    text = f"🧪 sing-box check: {ok_n}/{len(cfgs)} валидны\n\n" + "\n".join(lines)
    fails = [r[1] for r in results if r and not r[0]]
    if fails:
        text += f"\n\nПервая ошибка:\n{fails[0][:400]}"
    sent = await cb.message.answer(text[:4000], parse_mode=None)
    schedule_message_cleanup(sent, AUTO_DELETE_SECONDS * 2)


@dp.callback_query(F.data.startswith("sbcheck_"))
async def cb_singbox_check(cb: CallbackQuery):
    """cb: проверить один конфиг через sing-box."""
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
        f"🔍 sing-box по «{cfg['name']}»:\n{msg}", parse_mode=None
    )
    schedule_message_cleanup(sent)
    if ok:
        await show_config_card(cb.message, idx, ping_status=msg)


def get_main_menu() -> InlineKeyboardMarkup:
    """Собирает главное меню бота (текст + клавиатура) с актуальным числом конфигов."""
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
    """/start — приветствие и главное меню."""
    await state.clear()
    await message.answer(
        "👋 *Warp-Бот 7.1 (SQLite Edition)*\n"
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
    """/help — справка по командам и возможностям бота."""
    await message.answer(
        "ℹ️ *Команды:*\n"
        "/start — главное меню\n"
        "/list — список конфигов\n"
        "/ping — пинг базовых серверов\n"
        "/find слово — поиск конфигов по имени\n"
        "/stats — статистика базы\n"
        "/autoping — автопинг по расписанию\n"
        "/traffic — мониторинг трафика (sing-box)\n"
        "/id — твой Telegram ID (для ADMIN_IDS)\n"
        "/cancel — отмена ввода\n\n"
        "*Файлы:* отправь .conf для импорта или .json для восстановления базы.\n"
        "Созданные файлы и QR автоматически удаляются из чата.",
    )


@dp.message(Command("id"))
async def cmd_id(message: Message):
    """/id — показать ID пользователя (чтобы вписать его в ADMIN_IDS)."""
    if not message.from_user:
        return
    await message.answer(
        f"🪪 Твой ID: {message.from_user.id}",
        parse_mode=None,
    )


@dp.message(Command("list"))
async def cmd_list(message: Message):
    """/list — список конфигов."""
    await show_configs_list(message, 0, "all", message.from_user.id if message.from_user else 0)


@dp.message(Command("ping"))
async def cmd_ping(message: Message):
    """/ping — быстрая проверка endpoint'ов (пинг живых адресов Cloudflare)."""
    await message.answer("⏳ Пингую базовые серверы...", parse_mode=None)
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in ENDPOINTS))
    text = "🌐 *Пинг базовых серверов:*\n\n"
    for ep, (_, _, st) in zip(ENDPOINTS, results):
        text += f"{ep} — {st}\n"
    await message.answer(text, parse_mode=None)


@dp.message(Command("find"))
async def cmd_find(message: Message):
    """/find — поиск конфига по имени."""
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
        await message.answer(f"❌ Ничего не найдено по «{query}».", parse_mode=None)
        return
    text = f"🔎 Найдено: {len(found)}\n\n"
    buttons = []
    for i, c in found:
        text += f"• {c['name']} — {c['endpoint']}\n"
        buttons.append([InlineKeyboardButton(text=f"⚙ {c['name']}", callback_data=f"cfg_{i}")])
    await message.answer(text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.message(Command("stats"))
async def cmd_stats(message: Message):
    """/stats — статистика: число конфигов, генераций, активность по дням."""
    db = await load_db()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
    today_n = db["events"].get(today, 0)
    week_n = sum(n for d, n in db["events"].items() if d >= week_ago)
    up_tot, down_tot = await asyncio.to_thread(_traffic_totals_sync)
    await message.answer(
        f"📊 *Статистика:*\n"
        f"• Всего сгенерировано: {db['stats'].get('total_created', 0)}\n"
        f"• В базе сейчас: {len(db['configs'])}\n"
        f"• Создано сегодня: {today_n}\n"
        f"• За 7 дней: {week_n}\n"
        f"• Трафик по снимкам: ⬆️ {_fmt_bytes(up_tot)}, ⬇️ {_fmt_bytes(down_tot)}",
        parse_mode=None,
        reply_markup=get_main_menu(),
    )


@dp.message(Command("autoping"))
async def cmd_autoping(message: Message):
    """/autoping — меню авто-пинга (периодическая проверка endpoint'ов)."""
    await show_autoping_menu(message)


@dp.callback_query(F.data == "autoping_menu")
async def cb_autoping_menu(cb: CallbackQuery):
    """cb: открыть меню авто-пинга."""
    await cb.answer()
    await show_autoping_menu(cb.message)


async def show_autoping_menu(message: Message):
    """Показывает меню авто-пинга: текущий статус, интервалы, запуск вручную."""
    enabled = await get_setting("autoping_enabled", "0")
    interval = await get_setting("autoping_interval", "6")
    status = "✅ Включён" if enabled == "1" else "❌ Выключен"
    text = f"⏰ *Автопинг по расписанию*\n\nСтатус: {status}\nИнтервал: {interval} ч\n\n"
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
    await safe_ui_update(message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("autoping_on_"))
async def autoping_enable(cb: CallbackQuery):
    """cb: включить авто-пинг с выбранным интервалом (1/3/6/12/24 ч)."""
    await cb.answer()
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
    """cb: выключить авто-пинг."""
    await cb.answer()
    await set_setting("autoping_enabled", "0")
    await cb.answer("🔴 Автопинг выключен", show_alert=True)
    await show_autoping_menu(cb.message)


@dp.callback_query(F.data == "autoping_now")
async def autoping_run_now(cb: CallbackQuery):
    """cb: запустить проверку endpoint'ов немедленно, не дожидаясь интервала."""
    await cb.answer("📡 Проверяю...")
    await run_autoping_report(0, message=cb.message)


async def run_autoping_report(chat_id: int, message: Optional[Message] = None):
    """Пингует уникальные endpoints всех конфигов + базовые серверы. Шлёт отчёт."""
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
        text = "📭 База пуста — пинговать нечего. Базовые серверы проверяются через «🌐 Пинг базовых IP»."
        if message:
            await safe_ui_update(message, text, parse_mode=None)
        elif chat_id:
            with suppress(Exception):
                await bot.send_message(chat_id, text, parse_mode=None)
        return
    if message:
        await safe_ui_update(message, f"📡 Проверяю {len(targets)} серверов...", parse_mode=None)
    results = await asyncio.gather(*(ping_endpoint(ep) for ep in targets))
    text = "📡 *Автопинг*\n\n"
    dead = 0
    for ep, (ok, _, st) in zip(targets, results):
        if not ok:
            dead += 1
        text += f"{ep} — {st}\n"
    if dead:
        text += f"\n⚠️ Не отвечают: {dead}. Смени их через «🔄 Сменить Endpoint у ВСЕХ» или сканер."
    else:
        text += "\n✅ Все серверы отвечают."
    if message:
        await safe_ui_update(message, text, parse_mode=None)
    elif chat_id:
        with suppress(Exception):
            await bot.send_message(chat_id, text, parse_mode=None)


async def autoping_loop():
    """Планировщик автопинга: проверяет каждые 60 сек, не пора ли присылать отчёт."""
    await asyncio.sleep(15)
    while True:
        try:
            enabled = await get_setting("autoping_enabled", "0")
            if enabled == "1":
                interval = int(await get_setting("autoping_interval", "6") or 6)
                next_ts = float(await get_setting("autoping_next", "0") or 0)
                if time.time() >= next_ts:
                    chat_id = int(await get_setting("autoping_chat", "0") or 0)
                    await run_autoping_report(chat_id)
                    await set_setting("autoping_next", str(time.time() + interval * 3600))
        except Exception:
            log.exception("autoping loop error")
        await asyncio.sleep(60)


@dp.callback_query(F.data == "cancel")
async def cmd_cancel(cb: CallbackQuery, state: FSMContext):
    """/cancel — сбросить текущий диалог FSM и вернуться в главное меню."""
    await cb.answer()
    await state.clear()
    await cb.message.answer("❌ Отменено.", reply_markup=get_main_menu())


@dp.callback_query(F.data == "clean_chat")
async def clean_sent_media(cb: CallbackQuery):
    """cb: немедленно удалить все временные сообщения бота в этом чате."""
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
    """cb: маршрутизатор главного меню — направляет нажатие в нужный раздел."""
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
        await safe_ui_update(cb.message, "1️⃣ *Шаг 1 из 4: Сколько конфигов?*", reply_markup=builder)

    elif action == "scanner":
        await run_scanner_menu(cb.message)

    elif action == "stats":
        db = await load_db()
        qr_st = "✅" if HAS_QR else "❌"
        script_st = "✅" if os.path.exists(SCRIPT_PATH) else "❌"
        text = (
            f"📊 *Статистика и Бэкап:*\n\n"
            f"• Всего сгенерировано: {db['stats'].get('total_created', 0)}\n"
            f"• В базе сейчас: {len(db['configs'])}\n"
            f"• Админов: {len(ADMIN_IDS)}\n"
            f"• QR-модуль: {qr_st}\n"
            f"• Скрипт генерации: {script_st}\n"
            f"• Автоудаление: {AUTO_DELETE_SECONDS} сек\n"
            f"• DL_DIR: `{DL_DIR}`\n\n"
            f"💡 Отправь *warp_configs.json* для восстановления или *.conf* для импорта."
        )
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="💾 Скачать бэкап (JSON)", callback_data="backup_db")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_back")],
        ])
        await safe_ui_update(cb.message, text, reply_markup=builder)

    elif action == "ping":
        await safe_ui_update(cb.message, "⏳ Пингую...", parse_mode=None)
        results = await asyncio.gather(*(ping_endpoint(ep) for ep in ENDPOINTS))
        text = "🌐 *Пинг базовых серверов:*\n\n"
        for ep, (_, _, st) in zip(ENDPOINTS, results):
            text += f"`{ep}` — {st}\n"
        builder = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="menu_ping")],
            [InlineKeyboardButton(text="🔍 Случайный сканер", callback_data="menu_scanner")],
            [InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_back")],
        ])
        await safe_ui_update(cb.message, text, reply_markup=builder)

    elif action == "back":
        await safe_ui_update(cb.message, "Главное меню:", parse_mode=None, reply_markup=get_main_menu())


async def run_scanner_menu(message: Message):
    """cb: меню сканера endpoint'ов (авто-скан, случайный, ручной ввод)."""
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
    text = "⚡ *Топ Endpoint-ов:*\nНажми, чтобы применить ко всем конфигам:\n\n"
    buttons = []
    for ep, _, lbl in top:
        text += f"`{ep}` — {lbl}\n"
        buttons.append([InlineKeyboardButton(text=f"⚡ {ep} ({lbl})", callback_data=f"scanapply_{ep}")])
    buttons.append([InlineKeyboardButton(text="🔄 Заново", callback_data="menu_scanner")])
    buttons.append([InlineKeyboardButton(text="⬅️ В меню", callback_data="menu_back")])
    await safe_ui_update(message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("scanapply_"))
async def apply_scanned_ep(cb: CallbackQuery):
    """cb: применить выбранный из скана endpoint к конфигу."""
    new_ep = cb.data.split("_", 1)[1]
    if not validate_endpoint(new_ep):
        await cb.answer("❌ Неверный endpoint", show_alert=True)
        return

    def _apply(db: dict):
        """Записывает выбранный endpoint в конфиг и перерисовывает карточку."""
        for cfg in db["configs"]:
            cfg["endpoint"] = new_ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], new_ep)

    db = await update_db(_apply)
    if not db["configs"]:
        await cb.answer("База пуста!", show_alert=True)
        return
    await cb.answer(f"✅ Все на {new_ep}", show_alert=True)
    await show_configs_list(cb.message, page=0, filter_mode="all", user_id=cb.from_user.id)


@dp.callback_query(F.data == "backup_db")
async def send_db_backup(cb: CallbackQuery):
    """cb: отправить резервную копию базы (JSON) в чат."""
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
    """Принимает документ: .conf — добавить конфиг, .json — восстановить базу из бэкапа."""
    if not message.from_user:
        return
    await state.clear()  # сбрасываем висящее FSM-состояние при импорте
    doc = message.document
    fname = doc.file_name or ""
    if doc.file_size and doc.file_size > MAX_UPLOAD_SIZE:
        await message.answer(f"❌ Файл слишком большой (>{MAX_UPLOAD_SIZE // 1024 // 1024} МБ).", parse_mode=None)
        return

    if fname.endswith(".json"):
        try:
            buf = io.BytesIO()
            # современный API вместо deprecated bot.download_file
            await bot.download(doc.file_id, destination=buf)
            raw_data = json.loads(buf.getvalue().decode("utf-8"))
            if not isinstance(raw_data, dict) or not isinstance(raw_data.get("configs"), list):
                await message.answer("❌ Неверный формат файла.", parse_mode=None)
                return
            if len(raw_data.get("configs", [])) > MAX_CONFIGS:
                await message.answer(f"❌ Слишком много конфигов (>{MAX_CONFIGS}).", parse_mode=None)
                return
            # валидация + санитизация имен конфигов (защита от path traversal)
            clean_data = await asyncio.to_thread(_sanitize_db_structure, raw_data)
            await save_db(clean_data)
            await message.answer(
                f"✅ База восстановлена. Конфигов: {len(clean_data['configs'])}",
                parse_mode=None, reply_markup=get_main_menu(),
            )
        except Exception as e:
            log.exception("Import json failed")
            await message.answer(f"❌ Ошибка: {e}", parse_mode=None)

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
                """Добавляет загруженный конфиг в базу и отвечает подтверждением."""
                if len(db["configs"]) >= MAX_CONFIGS:
                    return None
                db["configs"].append(new_cfg)
                return True

            if await update_db(_add) is not True:
                await message.answer(f"❌ Достигнут лимит {MAX_CONFIGS} конфигов.", parse_mode=None)
                return
            await message.answer(
                f"✅ Конфиг «{clean}» добавлен.\nEndpoint: {endpoint}",
                parse_mode=None, reply_markup=get_main_menu(),
            )
        except Exception as e:
            log.exception("Import conf failed")
            await message.answer(f"❌ Ошибка: {e}", parse_mode=None)


@dp.callback_query(F.data.startswith("gencount_"))
async def step2_choose_profile(cb: CallbackQuery, state: FSMContext):
    """cb: шаг 2 — выбор профиля генерации (MTU + AWG-пресет)."""
    await cb.answer()
    count = cb.data.split("_", 1)[1]
    if count not in ("1", "3", "5"):
        await cb.answer("❌ Неверное количество", show_alert=True)
        return
    await state.update_data(count=count)
    buttons = [[InlineKeyboardButton(text=p["label"], callback_data=f"genprof_{k}")] for k, p in GEN_PROFILES.items()]
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="menu_gen")])
    await safe_ui_update(
        cb.message, f"2️⃣ *Шаг 2: Профиль*\nКол-во: {count}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("genprof_"))
async def step3_choose_tag(cb: CallbackQuery, state: FSMContext):
    """cb: шаг 3 — выбор имени/тега конфига."""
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
    await safe_ui_update(cb.message, "3️⃣ *Шаг 3: Имя*", reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "gentag_custom")
async def ask_custom_tag(cb: CallbackQuery, state: FSMContext):
    """FSM: запросить у пользователя своё имя конфига."""
    await cb.answer()
    await state.set_state(BotStates.waiting_custom_tag)
    await safe_ui_update(cb.message, "✏️ Введи базовое имя (например: Мама):")


@dp.message(BotStates.waiting_custom_tag)
async def receive_custom_tag(message: Message, state: FSMContext):
    """FSM: принять имя конфига от пользователя и вернуться на шаг 3."""
    tag = sanitize_filename(message.text or "", 20)
    if not tag:
        await message.answer("⚠️ Имя пустое, попробуй снова:", parse_mode=None)
        return
    await state.update_data(tag=tag)
    await state.set_state(None)
    await show_step4_endpoint(message, state)


@dp.callback_query(F.data.startswith("gentag_"))
async def step4_from_button(cb: CallbackQuery, state: FSMContext):
    """cb: показать шаг 4 (выбор endpoint'а) по выбранному пресету."""
    await cb.answer()
    tag = cb.data.split("_", 1)[1]
    await state.update_data(tag=tag)
    await show_step4_endpoint(cb.message, state)


async def show_step4_endpoint(message: Message, state: FSMContext):
    """Рисует шаг 4: список endpoint'ов (авто/случайный/ручной ввод)."""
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
        f"4️⃣ *Шаг 4 из 4: Endpoint*\nКол-во: {count} | Профиль: {prof}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("eppick_"))
async def handle_eppick(cb: CallbackQuery, state: FSMContext):
    """cb: выбор endpoint'а из списка на шаге 4."""
    await cb.answer()
    try:
        ep_i = int(cb.data.split("_", 1)[1])
    except (ValueError, IndexError):
        await cb.answer("❌ Ошибка выбора", show_alert=True)
        return
    if not is_valid_index(ep_i, len(ENDPOINTS)):
        await cb.answer("❌ Ошибка выбора", show_alert=True)
        return
    endpoint = ENDPOINTS[ep_i]
    await safe_ui_update(cb.message, f"⏳ Генерирую с {endpoint}...", parse_mode=None)
    await _generate_flow(cb.message, state, endpoint, cb.from_user)


@dp.callback_query(F.data == "ep_auto")
async def handle_ep_auto(cb: CallbackQuery, state: FSMContext):
    """cb: авто-выбор самого быстрого endpoint'а (скан + пинг)."""
    await cb.answer()
    await safe_ui_update(cb.message, "⚡ Ищу лучший сервер...", parse_mode=None)
    ep, lbl = await find_best_endpoint()
    await safe_ui_update(cb.message, f"⚡ {ep} ({lbl})\n⏳ Генерирую...", parse_mode=None)
    await _generate_flow(cb.message, state, ep, cb.from_user)


@dp.callback_query(F.data == "ep_random")
async def handle_ep_random(cb: CallbackQuery, state: FSMContext):
    """cb: случайный endpoint из пула Cloudflare."""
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
    """FSM: запросить endpoint вручную."""
    await cb.answer()
    await state.set_state(BotStates.waiting_custom_endpoint)
    await safe_ui_update(cb.message, "✏️ Введи Endpoint в формате IP:порт\n(например: 162.159.192.1:2408):", parse_mode=None)


@dp.message(BotStates.waiting_custom_endpoint)
async def receive_custom_endpoint(message: Message, state: FSMContext):
    """FSM: принять введённый endpoint, провалидировать и продолжить."""
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. Попробуй ещё раз или /cancel", parse_mode=None)
        return
    await state.set_state(None)
    await _generate_flow(message, state, ep, message.from_user)


async def _generate_flow(message: Message, state: FSMContext, endpoint: str, user):
    """Общий финал генерации: запуск warp_gen.sh, сохранение конфига, ответ пользователю."""
    data = await state.get_data()
    count = data.get("count", "1")
    profile = data.get("profile", "default")
    tag = data.get("tag", "auto")
    await state.clear()
    owner = (user.first_name or str(user.id))[:32]
    await run_generation(message, count, endpoint, owner, user.id, profile, tag)


async def run_generation(
    message: Message, count: str, endpoint: str, owner: str,
    owner_id: int, profile: str, tag: str,
):
    """cb: запустить генерацию конфига по выбранным профилю, тегу и endpoint'у."""
    try:
        n = int(count)
        count = str(n) if 1 <= n <= 5 else "1"
    except (ValueError, TypeError):
        count = "1"
    if not validate_endpoint(endpoint):
        endpoint = ENDPOINTS[0]
    if not os.path.exists(SCRIPT_PATH):
        await safe_ui_update(
            message, f"❌ Скрипт не найден:\n{SCRIPT_PATH}", parse_mode=None,
            reply_markup=get_main_menu(),
        )
        return

    # сериализуем генерацию: параллельные запуски затирали бы WARP_*.conf друг друга
    async with _gen_lock:
        for f in glob.glob(os.path.join(DL_DIR, "WARP_*.conf")):
            with suppress(OSError):
                os.remove(f)

        env = os.environ.copy()
        env["COUNT"], env["ENDPOINT"] = count, endpoint
        stderr_text = ""
        try:
            proc = await asyncio.create_subprocess_exec(
                "bash", SCRIPT_PATH,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
            )
            try:
                _, err = await asyncio.wait_for(proc.communicate(), timeout=GENERATION_TIMEOUT)
            except asyncio.TimeoutError:
                with suppress(ProcessLookupError):
                    proc.kill()
                await proc.communicate()
                await safe_ui_update(message, "❌ Таймаут генерации (процесс остановлен).", parse_mode=None, reply_markup=get_main_menu())
                return
            stderr_text = err.decode("utf-8", errors="ignore")[:500]
            if proc.returncode != 0:
                log.warning("warp_gen.sh returncode=%s stderr: %s", proc.returncode, stderr_text)
        except Exception as e:
            log.exception("Gen failed")
            await safe_ui_update(message, f"❌ Ошибка: {e}", parse_mode=None, reply_markup=get_main_menu())
            return

        conf_files = sorted(glob.glob(os.path.join(DL_DIR, "WARP_*.conf")))
        if not conf_files:
            hint = f"\n\nstderr: {stderr_text}" if stderr_text else ""
            await safe_ui_update(
                message, f"❌ Файлы не созданы. Проверь warp_gen.sh и DL_DIR.{hint}",
                parse_mode=None, reply_markup=get_main_menu(),
            )
            return

        first_db = await load_db()
        prefix = sanitize_filename("Устройство" if tag == "auto" else tag, 20) or "Устройство"
        existing = [
            int(c["name"].rsplit("_", 1)[1])
            for c in first_db["configs"]
            if c.get("name", "").startswith(f"{prefix}_") and c["name"].rsplit("_", 1)[-1].isdigit()
        ]
        next_num = max(existing, default=0) + 1
        new_cfgs = []
        for i, fp in enumerate(conf_files):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    content = f.read()
            except OSError:
                continue
            finally:
                with suppress(OSError):
                    os.remove(fp)
            if len(content) > MAX_CONFIG_CONTENT:
                continue
            content = apply_profile_to_conf(update_endpoint_in_conf(content, endpoint), profile)
            if tag != "auto" and len(conf_files) == 1 and not any(c["name"] == prefix for c in first_db["configs"]):
                name = prefix
            else:
                name = f"{prefix}_{next_num + i}"
            new_cfgs.append({
                "name": name,
                "content": content,
                "endpoint": endpoint,
                "owner": owner,
                "owner_id": owner_id,
                "created": datetime.now(timezone.utc).isoformat(),
            })
        created_count = len(new_cfgs)

        def _append(db: dict):
            """Добавляет готовый конфиг в базу и возвращает его индекс."""
            if len(db["configs"]) + created_count > MAX_CONFIGS:
                return None
            db["configs"].extend(new_cfgs)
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
    await safe_ui_update(
        message,
        f"✅ Создано: {created_count}\n• Профиль: {prof}\n• Endpoint: {endpoint}\n• Владелец: {owner}",
        parse_mode=None, reply_markup=get_main_menu(),
    )


async def show_configs_list(message: Message, page: int = 0, filter_mode: str = "all", user_id: int = 0):
    """cb: показать страницу списка конфигов с пагинацией."""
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
        text = f"👤 *Мои конфиги* ({len(indexed)})\n📄 Страница {page + 1}/{total_pages}\n\n"
    else:
        text = f"📂 *Все конфиги* ({len(all_cfgs)})\n📄 Страница {page + 1}/{total_pages}\n\n"
    for i, c in chunk:
        text += f"• {c['name']} — {c['endpoint']}\n"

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
    await safe_ui_update(message, text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data == "noop")
async def noop(cb: CallbackQuery):
    """cb: заглушка для 'пустых' нажатий (гасит кружок загрузки, ничего не меняет)."""
    await cb.answer()


@dp.callback_query(F.data.startswith("list_page_"))
async def handle_list_page(cb: CallbackQuery):
    """cb: перелистывание списка конфигов."""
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
    """cb: отправить один конфиг .conf-файлом."""
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        await cb.answer("❌ Ошибка", show_alert=True)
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


@dp.callback_query(F.data == "zip_tg")
async def export_zip_tg(cb: CallbackQuery):
    """cb: отправить ZIP со всеми конфигами в чат."""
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
    """cb: сохранить ZIP со всеми конфигами в Downloads телефона."""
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
    """cb: пинговать endpoint'ы всех конфигов и пометить нерабочие."""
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
    text = "📡 *Статус endpoints:*\n\n"
    for (ep, n), (_, _, st) in zip(eps.items(), results):
        text += f"{ep} ×{n} — {st}\n"
    await safe_ui_update(cb.message, text, parse_mode=None)


@dp.callback_query(F.data.startswith("dlphone_"))
async def export_single_to_phone(cb: CallbackQuery):
    """cb: сохранить один конфиг в Downloads телефона."""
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
    """cb: запрос подтверждения полной очистки базы."""
    await cb.answer()
    buttons = [
        [InlineKeyboardButton(text="🔥 Да, удалить ВСЁ", callback_data="clear_confirm")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data="list_page_0_all")],
    ]
    await safe_ui_update(
        cb.message, "⚠️ Удалить все конфиги?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data == "clear_confirm")
async def confirm_clear_db(cb: CallbackQuery):
    """cb: подтвердить или отменить очистку базы."""
    await update_db(lambda db: db["configs"].clear())
    await cb.answer("🗑 База очищена!", show_alert=True)
    await safe_ui_update(cb.message, "📭 База пуста.", parse_mode=None, reply_markup=get_main_menu())


async def show_config_card(message: Message, idx: int, ping_status: str = ""):
    """cb: карточка конфига (endpoint, MTU, AWG, доступные действия)."""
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
        f"⚙️ *{cfg['name']}* (#{idx})\n"
        f"🌐 Endpoint: `{cfg['endpoint']}`\n"
        f"👤 Владелец: {cfg.get('owner', '—')}\n"
        f"🕒 Создан: {created}"
    )
    if ping_status:
        text += f"\n📡 Пинг: {ping_status}"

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
    await safe_ui_update(message, text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@dp.callback_query(F.data.startswith("cping_"))
async def ping_single_config(cb: CallbackQuery):
    """cb: пинг endpoint'а выбранного конфига."""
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
    """cb: открыть карточку конфига по индексу."""
    await cb.answer()
    try:
        await show_config_card(cb.message, int(cb.data.split("_", 1)[1]))
    except ValueError:
        pass


@dp.callback_query(F.data.startswith("dup_"))
async def duplicate_single_config(cb: CallbackQuery):
    """cb: создать копию конфига с суффиксом '-копия'."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return

    def _dup(db: dict):
        """Копирует конфиг в базу под новым именем."""
        if not is_valid_index(idx, len(db["configs"])):
            return None
        if len(db["configs"]) >= MAX_CONFIGS:
            return None
        orig = db["configs"][idx]
        db["configs"].append({
            "name": sanitize_filename(orig["name"] + "_копия", 30),
            "content": orig["content"],
            "endpoint": orig["endpoint"],
            "owner": (cb.from_user.first_name or orig.get("owner", ""))[:32],
            "owner_id": cb.from_user.id,
            "created": datetime.now(timezone.utc).isoformat(),
        })
        return orig["name"]

    result = await update_db(_dup)
    if not isinstance(result, str):
        await cb.answer("❌ Лимит или конфиг не найден", show_alert=True)
        await show_configs_list(cb.message, user_id=cb.from_user.id)
        return
    await cb.answer("📑 Копия создана")
    await show_config_card(cb.message, len((await load_db())["configs"]) - 1)


@dp.callback_query(F.data.startswith("delyes_"))
async def confirm_delete_single(cb: CallbackQuery):
    # регистрируется ДО del_: у префиксов общий корень, порядок важен
    """cb: показать подтверждение удаления конфига."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return

    def _del(db: dict):
        """Удаляет конфиг из базы по индексу."""
        if not is_valid_index(idx, len(db["configs"])):
            return None
        return db["configs"].pop(idx)["name"]

    name = await update_db(_del)
    if not isinstance(name, str):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    await cb.answer(f"🗑 {name}", show_alert=True)
    await show_configs_list(cb.message, user_id=cb.from_user.id)


@dp.callback_query(F.data.startswith("del_"))
async def delete_single_config(cb: CallbackQuery):
    """cb: удалить конфиг после подтверждения."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    name = db["configs"][idx]["name"]
    buttons = [
        [InlineKeyboardButton(text=f"🗑 Да, удалить «{name}»", callback_data=f"delyes_{idx}")],
        [InlineKeyboardButton(text="⬅️ Отмена", callback_data=f"cfg_{idx}")],
    ]
    await safe_ui_update(
        cb.message, f"⚠️ Удалить конфиг «{name}»?",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("txt_"))
async def send_config_text(cb: CallbackQuery):
    """cb: отправить содержимое конфига текстом (удобно для копирования)."""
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
    # без разметки: содержимое конфига с _, * или [ ломало Markdown-парсер
    sent = await cb.message.answer(
        f"📋 {cfg['name']} (удалится через {AUTO_DELETE_SECONDS} сек.):\n\n"
        f"{cfg['content'].strip()}",
        parse_mode=None,
    )
    schedule_message_cleanup(sent)


@dp.callback_query(F.data.startswith("tune_"))
async def open_tuning_menu(cb: CallbackQuery):
    """cb: меню тонкой настройки конфига (MTU, AWG, endpoint)."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    buttons = [
        [InlineKeyboardButton(text="📱 MTU 1280 (Моб.)", callback_data=f"setmtu_{idx}_1280"),
         InlineKeyboardButton(text="🏠 MTU 1420 (Wi-Fi)", callback_data=f"setmtu_{idx}_1420")],
        [InlineKeyboardButton(text="🛡 Jc=4 (мягк.)", callback_data=f"setawg_{idx}_soft")],
        [InlineKeyboardButton(text="🛡 Jc=6 (средн.)", callback_data=f"setawg_{idx}_medium")],
        [InlineKeyboardButton(text="🛡 Jc=10 (сильн.)", callback_data=f"setawg_{idx}_hard")],
        [InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cfg_{idx}")],
    ]
    await safe_ui_update(
        cb.message, "🎛 Выбери параметры:", parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("setmtu_"))
async def apply_mtu(cb: CallbackQuery):
    """cb: применить выбранный MTU (1280/1420) к конфигу."""
    await cb.answer()
    parts = cb.data.split("_")
    try:
        idx, mtu = int(parts[1]), parts[2]
    except (ValueError, IndexError):
        return
    if mtu not in ALLOWED_MTU:  # жёсткий whitelist вместо произвольной строки
        await cb.answer("❌ Недопустимый MTU", show_alert=True)
        return
    def _mtu(db: dict):
        """Записывает MTU в конфиг и перерисовывает меню настройки."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["content"] = update_mtu_in_conf(db["configs"][idx]["content"], mtu)
        return True

    if await update_db(_mtu):
        await cb.answer(f"✅ MTU = {mtu}", show_alert=True)
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Конфиг не найден", show_alert=True)


@dp.callback_query(F.data.startswith("setawg_"))
async def apply_awg_preset(cb: CallbackQuery):
    """cb: применить AWG-пресет обфускации (soft/medium/hard)."""
    await cb.answer()
    parts = cb.data.split("_")
    try:
        idx, key = int(parts[1]), parts[2]
    except (ValueError, IndexError):
        return
    preset = AWG_PRESETS.get(key)
    if not preset:
        await cb.answer("❌ Неизвестный пресет", show_alert=True)
        return
    def _awg(db: dict):
        """Записывает Jc/Jmin/Jmax в конфиг и перерисовывает меню."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["content"] = update_awg_in_conf(
            db["configs"][idx]["content"], preset["Jc"], preset["Jmin"], preset["Jmax"]
        )
        return True

    if await update_db(_awg):
        await cb.answer(f"✅ {preset['label']}", show_alert=True)
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Конфиг не найден", show_alert=True)


@dp.callback_query(F.data.startswith("chep_"))
async def choose_new_endpoint_single(cb: CallbackQuery):
    """cb: меню смены endpoint'а одного конфига."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    buttons = [
        [InlineKeyboardButton(text="⚡ Автовыбор (лучший по пингу)", callback_data=f"chepauto_{idx}")],
        [InlineKeyboardButton(text="✏️ Свой (IP или домен)", callback_data=f"setepc_{idx}")],
    ]
    for i, ep in enumerate(ENDPOINTS[:6]):
        buttons.append([InlineKeyboardButton(text=f"📍 {ep}", callback_data=f"setep_{idx}_{i}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data=f"cfg_{idx}")])
    await safe_ui_update(
        cb.message, f"🌐 Новый Endpoint для {db['configs'][idx]['name']}:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.callback_query(F.data.startswith("chepauto_"))
async def apply_auto_ep_single(cb: CallbackQuery):
    """cb: подобрать самый быстрый endpoint и записать в конфиг."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    await safe_ui_update(cb.message, "⚡ Ищу лучший сервер...", parse_mode=None)
    ep, _ = await find_best_endpoint()

    def _set_ep(db: dict):
        """Записывает endpoint и перерисовывает карточку."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    if await update_db(_set_ep):
        await cb.answer(f"✅ {ep}", show_alert=True)
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Конфиг не найден", show_alert=True)


@dp.callback_query(F.data.startswith("setep_rand_"))
async def apply_random_ep_single(cb: CallbackQuery):
    # регистрируется ДО setep_: у префиксов общий корень, порядок важен
    """cb: записать случайный endpoint из пула Cloudflare."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 2)[2])
    except (ValueError, IndexError):
        return
    ep = random.choice(ENDPOINTS)

    def _set_ep(db: dict):
        """Записывает endpoint и перерисовывает карточку."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    if await update_db(_set_ep):
        await cb.answer(f"🎲 {ep}", show_alert=True)
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Конфиг не найден", show_alert=True)


@dp.callback_query(F.data.startswith("setep_"))
async def apply_new_endpoint_single(cb: CallbackQuery):
    """cb: записать endpoint, выбранный из меню смены."""
    await cb.answer()
    parts = cb.data.split("_")
    try:
        idx, ep_i = int(parts[1]), int(parts[2])
        if not is_valid_index(ep_i, len(ENDPOINTS)):
            return
        ep = ENDPOINTS[ep_i]
    except (ValueError, IndexError):
        return
    def _set_ep(db: dict):
        """Записывает endpoint и перерисовывает карточку."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    if await update_db(_set_ep):
        await cb.answer(f"✅ {ep}", show_alert=True)
        await show_config_card(cb.message, idx)
    else:
        await cb.answer("❌ Конфиг не найден", show_alert=True)


@dp.callback_query(F.data.startswith("setepc_"))
async def ask_custom_ep_single(cb: CallbackQuery, state: FSMContext):
    """FSM: запросить новый endpoint для одного конфига."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    await state.update_data(edit_idx=idx)
    await state.set_state(BotStates.waiting_change_ep_custom)
    await safe_ui_update(cb.message, "✏️ Введи новый Endpoint (IP:порт):", parse_mode=None)


@dp.message(BotStates.waiting_change_ep_custom)
async def receive_change_ep_custom(message: Message, state: FSMContext):
    """FSM: принять endpoint, провалидировать и записать в конфиг."""
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. Попробуй ещё раз или /cancel", parse_mode=None)
        return
    data = await state.get_data()
    if "edit_idx" not in data:
        await state.clear()
        await message.answer("⚠️ Сессия потерялась. Открой конфиг и выбери смену Endpoint заново.")
        return
    idx = data["edit_idx"]
    await state.clear()

    def _set_ep(db: dict):
        """Записывает endpoint и перерисовывает карточку."""
        if not is_valid_index(idx, len(db["configs"])):
            return False
        db["configs"][idx]["endpoint"] = ep
        db["configs"][idx]["content"] = update_endpoint_in_conf(db["configs"][idx]["content"], ep)
        return True

    if await update_db(_set_ep):
        await message.answer(f"✅ Endpoint изменён: {ep}", parse_mode=None)
        await show_config_card(message, idx)
    else:
        await message.answer("❌ Конфиг не найден.", parse_mode=None)


@dp.callback_query(F.data == "mass_ep")
async def open_mass_ep_menu(cb: CallbackQuery):
    """cb: меню массовой смены endpoint'ов (сразу для всех конфигов)."""
    await cb.answer()
    buttons = [[InlineKeyboardButton(text="⚡ Автовыбор (лучший по пингу)", callback_data="massep_auto")]]
    for i, ep in enumerate(ENDPOINTS[:6]):
        buttons.append([InlineKeyboardButton(text=f"📍 {ep}", callback_data=f"massep_{i}")])
    buttons.append([InlineKeyboardButton(text="✏️ Свой", callback_data="massep_custom")])
    buttons.append([InlineKeyboardButton(text="⬅️ Назад", callback_data="list_page_0_all")])
    await safe_ui_update(
        cb.message, "🔄 Новый Endpoint для ВСЕХ:", parse_mode=None,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


# massep_auto и massep_custom регистрируются ДО massep_: точные совпадения должны срабатывать первыми
@dp.callback_query(F.data == "massep_auto")
async def apply_mass_ep_auto(cb: CallbackQuery):
    """cb: подобрать быстрый endpoint и применить ко всем конфигам."""
    await cb.answer()
    await safe_ui_update(cb.message, "⚡ Ищу...", parse_mode=None)
    ep, _ = await find_best_endpoint()

    def _apply(db: dict):
        """Записывает endpoint во все конфиги и показывает результат."""
        for cfg in db["configs"]:
            cfg["endpoint"] = ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], ep)

    await update_db(_apply)
    await cb.answer(f"✅ Все → {ep}", show_alert=True)
    await show_configs_list(cb.message)


@dp.callback_query(F.data == "massep_custom")
async def ask_mass_ep_custom(cb: CallbackQuery, state: FSMContext):
    """FSM: запросить endpoint для массовой замены."""
    await cb.answer()
    await state.set_state(BotStates.waiting_mass_ep_custom)
    await safe_ui_update(cb.message, "✏️ Введи Endpoint для всех конфигов (IP:порт):", parse_mode=None)


@dp.message(BotStates.waiting_mass_ep_custom)
async def receive_mass_ep_custom(message: Message, state: FSMContext):
    """FSM: принять endpoint и применить ко всем конфигам."""
    ep = (message.text or "").strip()
    if not validate_endpoint(ep):
        await message.answer("❌ Неверный формат. Попробуй ещё раз или /cancel", parse_mode=None)
        return
    await state.clear()

    def _apply(db: dict):
        """Записывает endpoint во все конфиги и показывает результат."""
        for cfg in db["configs"]:
            cfg["endpoint"] = ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], ep)

    db = await update_db(_apply)
    await message.answer(f"✅ Все {len(db['configs'])} → {ep}", parse_mode=None)
    await show_configs_list(message)


@dp.callback_query(F.data.startswith("massep_"))
async def apply_mass_ep_index(cb: CallbackQuery):
    """cb: применить выбранный из скана endpoint ко всем конфигам."""
    await cb.answer()
    try:
        ep_i = int(cb.data.split("_", 1)[1])
        if not is_valid_index(ep_i, len(ENDPOINTS)):
            return
        ep = ENDPOINTS[ep_i]
    except ValueError:
        return

    def _apply(db: dict):
        """Записывает endpoint во все конфиги и показывает результат."""
        for cfg in db["configs"]:
            cfg["endpoint"] = ep
            cfg["content"] = update_endpoint_in_conf(cfg["content"], ep)

    await update_db(_apply)
    await cb.answer(f"✅ Все → {ep}", show_alert=True)
    await show_configs_list(cb.message)


@dp.callback_query(F.data.startswith("qr_"))
async def send_qr_single(cb: CallbackQuery):
    """cb: отправить QR-код конфига (если установлен пакет qrcode)."""
    await cb.answer()
    if not HAS_QR:
        await cb.message.answer(
            "⚠️ Модуль qrcode или pillow не установлен.\npip install qrcode pillow",
            parse_mode="Markdown",
        )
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
        photo = BufferedInputFile(qr_bytes, filename=f"{sanitize_filename(cfg['name'], 20)}_qr.png")
        sent = await cb.message.answer_photo(
            photo, parse_mode=None,
            caption=f"📱 {cfg['name']}\nEndpoint: {cfg['endpoint']}\n⏳ {AUTO_DELETE_SECONDS} сек.",
        )
        schedule_message_cleanup(sent)
    except Exception as e:
        log.exception("QR error")
        await cb.message.answer(f"❌ Ошибка QR: {e}", parse_mode=None)


@dp.callback_query(F.data.startswith("ren_"))
async def ask_rename(cb: CallbackQuery, state: FSMContext):
    """FSM: запросить новое имя конфига."""
    await cb.answer()
    try:
        idx = int(cb.data.split("_", 1)[1])
    except ValueError:
        return
    db = await load_db()
    if not is_valid_index(idx, len(db["configs"])):
        await cb.answer("❌ Конфиг не найден", show_alert=True)
        return
    await state.update_data(rename_idx=idx)
    await state.set_state(BotStates.waiting_rename)
    await safe_ui_update(cb.message, f"✏️ Новое имя для {db['configs'][idx]['name']}:", parse_mode=None)


@dp.message(BotStates.waiting_rename)
async def finish_rename(message: Message, state: FSMContext):
    """FSM: принять новое имя, провалидировать и переименовать конфиг."""
    name = sanitize_filename(message.text or "", 30)
    if not name:
        await message.answer("⚠️ Пустое имя.", parse_mode=None)
        return
    data = await state.get_data()
    if "rename_idx" not in data:
        await state.clear()
        await message.answer("⚠️ Сессия потерялась. Открой конфиг и нажми «Переименовать» заново.")
        return
    idx = data["rename_idx"]
    await state.clear()

    def _ren(db: dict):
        """Переименовывает конфиг в базе."""
        if not is_valid_index(idx, len(db["configs"])):
            return None
        # не даём создать второй конфиг с тем же именем
        taken = {c["name"] for c in db["configs"] if c is not db["configs"][idx]}
        final, k = name, 2
        while final in taken:
            final = f"{name}_{k}"
            k += 1
        db["configs"][idx]["name"] = final
        return final

    final = await update_db(_ren)
    if isinstance(final, str):
        await message.answer(f"✅ Переименован: {final}", parse_mode=None)
        await show_config_card(message, idx)
    else:
        await message.answer("❌ Конфиг не найден.", parse_mode=None)


def cleanup_stale_files():
    """Удаляет временные файлы старше суток из папки загрузок."""
    for pattern in (f"{DB_FILE}.tmp", os.path.join(DL_DIR, "WARP_*.conf")):
        for fp in glob.glob(pattern):
            with suppress(OSError):
                os.remove(fp)


async def main():
    """Точка входа: миграция JSON -> SQLite, фоновые задачи (авто-пинг), запуск поллинга."""
    cleanup_stale_files()
    log.info("Termux: %s | DL_DIR: %s", IS_TERMUX, DL_DIR)
    log.info("DB_FILE: %s", DB_FILE)
    if not os.path.exists(SCRIPT_PATH):
        log.warning("⚠️ Скрипт не найден: %s", SCRIPT_PATH)
    if not shutil.which("ping"):
        log.warning("⚠️ ping не найден. Установи: pkg install iputils")
    if not HAS_QR:
        log.warning("⚠️ QR недоступен. Установи: pip install qrcode pillow")
    if not shutil.which("sing-box"):
        log.warning("⚠️ sing-box не найден. Установи: pkg install sing-box")
    if IS_TERMUX and not os.path.isdir(os.path.join(HOME, "storage")):
        log.warning("⚠️ Нет доступа к storage. Запусти: termux-setup-storage")
    if DB_FILE.endswith(".db"):
        log.info("База: %s (SQLite, WAL)", DB_FILE)
        if os.path.exists(LEGACY_JSON):
            log.info("Старый JSON оставлен как резерв: %s", LEGACY_JSON)
    migrated = migrate_from_json()
    if migrated >= 0:
        log.info("Перенос из %s завершён: %d конфигов", LEGACY_JSON, migrated)
    log.info("🚀 Warp-Бот 7.2 (SQLite Edition) запущен. Админов: %d", len(ADMIN_IDS))
    autoping_task = asyncio.create_task(autoping_loop())
    try:
        while True:
            try:
                await dp.start_polling(
                    bot,
                    drop_pending_updates=True,
                    polling_timeout=30,
                    handle_signals=False,
                )
                break  # поллинг завершился сам (например, стоп-команда)
            except TelegramUnauthorizedError:
                log.error("❌ Неверный TOKEN — бот не принял его. Проверь BOT_TOKEN и перезапусти.")
                raise
            except (TelegramNetworkError, OSError, asyncio.TimeoutError) as e:
                log.warning("⚠️ Потеряна связь с Telegram (сбой сети/VPN): %s", e)
                log.warning("🔄 Повторная попытка через 5 секунд...")
                await asyncio.sleep(5)
            except Exception:
                log.exception("❌ Непредвиденная ошибка. Перезапуск через 5 секунд...")
                await asyncio.sleep(5)
    except asyncio.CancelledError:
        pass
    finally:
        for task in list(_cleanup_tasks):
            task.cancel()
        autoping_task.cancel()
        await stop_monitor(final_snapshot=True)
        await bot.session.close()
        log.info("Бот остановлен.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\n👋 Остановлено пользователем.")
