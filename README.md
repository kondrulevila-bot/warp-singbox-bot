# 🚀 Warp-Бот 9.0 (WARP / AmneziaWG + Multi-Protocol + sing-box + Local Subscriptions)

[![Version](https://img.shields.io/badge/version-9.0-blue.svg)](https://github.com/kondrulevila-bot/warp-singbox-bot/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)

Автономный Telegram-бот на базе `aiogram 3` для генерации, проверки и управления конфигурациями **Cloudflare WARP**, **AmneziaWG (AWG)** и **VLESS / Hysteria2 / TUIC** прямо со смартфона Android в **Termux** (или на Linux-сервере).

---

### ✨ Ключевые возможности версии 9.0

- 🧩 **Мульти-протокол:** VLESS, Hysteria2 (HY2), TUIC — импорт по ссылке, конвертация в sing-box outbound, поддержка в списке/карточке/подписке.
- ⛓ **Chain-цепочки:** WARP-in-WARP и VLESS+WARP — экспорт sing-box JSON с двумя endpoints/outbounds.
- 🧭 **Split Tunneling:** RU-домены и приватные IP напрямую, остальное через proxy.
- 🌐 **WebUI:** локальная панель `/panel/{token}` — список профилей, быстрая генерация WARP, ссылки на подписки.
- 🔗 **Локальный HTTP-сервер подписок (`/sub`):** Xray JSON, sing-box JSON, WireGuard URI / Base64.
- 📡 **Серийная UDP-телеметрия (`/diag`):** криптографическая проверка реального рукопожатия WireGuard (Noise_Ipspk2: X25519 + ChaCha20-Poly1305 + BLAKE2s) с RTT / Jitter / Packet Loss.
- ⚡ **Двойной генератор:** `warp_gen.sh` или встроенный fallback через OpenSSL + API Cloudflare.
- 🔋 **Termux:API:** пауза фоновых проверок при батарее < 20%, Android-уведомления, батарея в `/health`.
- 🗄 **SQLite WAL + `SQLiteFSMStorage`:** точечная запись, состояния меню переживают перезапуск.
- 🌐 **Мультиязычность RU / EN** (персонально в `user_lang`).
- 🛠 **24 патча стабильности:** корректная обрезка HTML, `safe_answer` против двойных `cb.answer`, безопасное восстановление из `.bak` (WAL + lock), `id` после вставки в БД, IPv6 в UDP-пробе и URI, URL-конфиги в массе операций, `monitor_loop` dt после сбоев Clash API, `parse_awg_params` без ложных ошибок, QR/JSON для URL, частичная генерация при лимите, язык пользователя в диагностике/меню/статистике, ZIP через `build_zip_bytes`, `monitor_loop` в `/health`, `autobackup_loop` timestamp при успехе, WebUI баннер ошибки API, UDP-проверка кандидатов при автообновлении, TTL-кэш `_ANSWERED_CALLBACKS`, `/diag N` по номеру из списка.
- 🛠 **`mon_chart` в subprocess:** график строится в отдельном процессе (`subprocess` + `matplotlib`), чтобы segfault matplotlib в Termux не ронял бота.

---

### 🛠 Установка и запуск в Termux

1. **Установите системные пакеты и зависимости Python:**

```bash
pkg update && pkg upgrade -y
pkg install python openssl sing-box curl -y
pip install aiogram aiohttp qrcode pillow matplotlib
```

_(Опционально: установите приложение **Termux:API** и пакет `pkg install termux-api` для мониторинга батареи и системных уведомлений)._

2. **Скачайте файлы бота:**

```bash
U="https://raw.githubusercontent"
curl -O "${U}.com/kondrulevila-bot/warp-singbox-bot/main/warp_bot-v9.0.py"
curl -O "${U}.com/kondrulevila-bot/warp-singbox-bot/main/warp_gen.sh"
chmod +x warp_gen.sh
```

3. **Укажите токен бота и ваш Telegram ID:**

```bash
export BOT_TOKEN="ваш_токен_от_BotFather"
export ADMIN_IDS="ваш_telegram_id"
python3 warp_bot-v9.0.py
```

---

### 🔄 Автозапуск при открытии Termux (опционально)

Добавьте в `~/.bashrc`:

```bash
if ! pgrep -f "warp_bot-v9.0.py" > /dev/null; then
    echo "🚀 Автозапуск Warp-Бот 9.0..."
    python3 ~/warp_bot-v9.0.py &
fi
```

---

### 📋 Основные команды

| Команда | Описание |
|---|---|
| `/start`, `/menu` | Главное меню управления |
| `/sub` | Локальные ссылки подписки (Xray, sing-box, URI) |
| `/list` | Список сохранённых конфигов (до 500 шт.) с массовыми действиями |
| `/diag N` | UDP-телеметрия (RTT / Jitter / Loss) + ICMP + sing-box check. `N` — номер из списка или `id` из карточки |
| `/health` | Состояние системы, версия sing-box, размер БД, батарея |
| `/export_all` | Выгрузить все конфиги архивом |
| `/audit` | Журнал действий администраторов |
| `/restore_bak` | Восстановить базу данных из резервной копии `.bak` |
| `/lang` | Переключить язык интерфейса (RU / EN) |
| `/autoping` | Автопинг по расписанию |
| `/autorefresh` | Автообновление мёртвых endpoint-ов |
| `/traffic` | Мониторинг трафика |
| `/cancel` | Отмена текущего действия |

---

### 📄 Лицензия

Проект распространяется под лицензией MIT. См. [LICENSE](LICENSE).

---

### ⚠️ Отказ от ответственности (Disclaimer)

Данное программное обеспечение предоставляется исключительно в ознакомительных и образовательных целях для тестирования сетевых соединений, диагностики протоколов WireGuard/AmneziaWG и автоматизации личного администрирования. Автор не несёт ответственности за любые последствия использования данного кода, а также за соблюдение пользователями законодательства их страны и правил предоставления услуг сторонних сервисов. Программа распространяется по принципу «как есть» (AS IS) без каких-либо гарантий.
