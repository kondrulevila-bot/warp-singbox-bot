#!/data/data/com.termux/files/usr/bin/bash
set -e

echo "=== Установка Warp-Бота v10.5 для Termux ==="
export DEBIAN_FRONTEND=noninteractive
pkg update -y
pkg upgrade -y -o Dpkg::Options::="--force-confold"
pkg install -y tur-repo || true
pkg update -y || true
pkg install -y python python-pip rust maturin binutils clang make openssl openssl-tool curl unzip git wireguard-tools python-pillow termux-api
pkg install -y sing-box || true
pkg install -y xray || true

# Если xray не нашелся в pkg, скачиваем готовый официальный бинарник для Android arm64
if ! command -v xray >/dev/null 2>&1; then
    echo "=== Загрузка Xray-core для Android ==="
    ARCH=$(uname -m)
    X_ZIP="Xray-android-arm64-v8a.zip"
    [[ "$ARCH" == "armv7l" || "$ARCH" == "armv8l" ]] && X_ZIP="Xray-android-arm32-v7a.zip"
    curl -fsSL "https://github.com/XTLS/Xray-core/releases/latest/download/${X_ZIP}" -o ~/xray.zip && \
    unzip -oq ~/xray.zip xray -d "$PREFIX/bin/" && \
    chmod +x "$PREFIX/bin/xray" && \
    rm -f ~/xray.zip || echo "⚠️ Не удалось скачать xray, работа продолжится через sing-box"
fi

echo "=== Установка Python-библиотек ==="
pip install --no-cache-dir setuptools wheel maturin
CARGO_BUILD_TARGET="$(rustc -vV | sed -n "s|host: ||p")" pip install --no-cache-dir --no-build-isolation aiogram aiohttp aiohttp-socks qrcode pyyaml

echo "=== Клонирование репозитория v10.5 ==="
if [ -d ~/repo/.git ]; then
    git -C ~/repo pull --ff-only || true
else
    rm -rf ~/repo
    git clone https://github.com/kondrulevila-bot/warp-singbox-bot.git ~/repo
fi
ln -sf ~/repo/warp_bot-v10.0.py ~/warp_bot-v10.0.py

if [ ! -f ~/bot_token.txt ]; then
    read -p "Вставьте токен бота от @BotFather: " BOT_T < /dev/tty
    echo "$BOT_T" > ~/bot_token.txt
fi

if [ ! -f ~/admin_ids.txt ]; then
    read -p "Введите ваш цифровой Telegram ID (узнать в @userinfobot): " ADM_ID < /dev/tty
    echo "$ADM_ID" > ~/admin_ids.txt
fi

mkdir -p ~/.shortcuts
cat << 'SC1' > ~/.shortcuts/"🔄 Перезапуск Warp-Бота.sh"
#!/data/data/com.termux/files/usr/bin/bash
echo "🚀 Автозапуск Warp-Бот 10.5 (фон)..."
pkill -9 -f warp_bot 2>/dev/null || true
sleep 1
nohup python3 -u ~/warp_bot-v10.0.py >> ~/warp_bot.log 2>&1 &
termux-toast "Warp-Бот 10.5 перезапущен!" 2>/dev/null || true
SC1

cat << 'SC2' > ~/.shortcuts/"📊 Статус Warp-Бота.sh"
#!/data/data/com.termux/files/usr/bin/bash
if pgrep -f warp_bot >/dev/null; then
    echo "✅ Warp-Бот 10.5: РАБОТАЕТ"
    termux-toast "Warp-Бот 10.5: РАБОТАЕТ" 2>/dev/null || true
else
    echo "❌ Warp-Бот: ОСТАНОВЛЕН"
    termux-toast "Warp-Бот: ОСТАНОВЛЕН" 2>/dev/null || true
fi
SC2

cat << 'SC3' > ~/.shortcuts/"📋 Логи Warp-Бота.sh"
#!/data/data/com.termux/files/usr/bin/bash
tail -n 30 ~/warp_bot.log
read -p "Нажмите Enter..."
SC3
chmod +x ~/.shortcuts/*.sh

if ! grep -q "warp_bot-v10.0.py" ~/.bashrc 2>/dev/null; then
    cat << 'AUTO' >> ~/.bashrc
if ! pgrep -f "warp_bot-v10.0.py" > /dev/null; then
    echo "🚀 Автозапуск Warp-Бот 10.5 (фон)..."
    termux-wake-lock 2>/dev/null || true
    nohup python3 -u ~/warp_bot-v10.0.py >> ~/warp_bot.log 2>&1 &
else
    echo "✅ Warp-Бот 10.5 уже запущен и работает в фоне!"
fi
AUTO
fi
grep -q ".bashrc" ~/.profile 2>/dev/null || echo '[ -f ~/.bashrc ] && . ~/.bashrc' >> ~/.profile

pkill -9 -f warp_bot 2>/dev/null || true
sleep 1
termux-wake-lock 2>/dev/null || true
nohup python3 -u ~/warp_bot-v10.0.py >> ~/warp_bot.log 2>&1 &

echo "=== Готово! Warp-Бот 10.5 запущен в фоне. Откройте Telegram и нажмите /start ==="
