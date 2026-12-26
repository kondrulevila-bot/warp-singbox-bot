#!/data/data/com.termux/files/usr/bin/bash
set -e

echo "=== Установка Warp-Бота для Termux ==="
pkg update -y && pkg upgrade -y
pkg install -y python openssl xray sing-box curl git

echo "=== Установка Python-библиотек ==="
pip install --upgrade pip
pip install aiogram aiohttp aiohttp-socks qrcode pillow matplotlib pyyaml

echo "=== Скачивание актуальной версии бота ==="
curl -fsSL "https://raw.githubusercontent.com/kondrulevila-bot/warp-singbox-bot/main/warp_bot-v10.0.py" -o ~/warp_bot.py

if [ ! -f ~/bot_token.txt ]; then
    read -p "Вставьте токен бота от @BotFather: " BOT_T
    echo "$BOT_T" > ~/bot_token.txt
fi

if [ ! -f ~/admin_ids.txt ]; then
    read -p "Введите ваш цифровой Telegram ID (узнать в @userinfobot): " ADM_ID
    echo "$ADM_ID" > ~/admin_ids.txt
fi

if ! grep -q "warp_bot.py" ~/.bashrc 2>/dev/null; then
    cat << 'AUTO' >> ~/.bashrc

if ! pgrep -f "warp_bot.py" > /dev/null; then
    nohup python3 ~/warp_bot.py > ~/warp_bot.log 2>&1 &
fi
AUTO
fi

pkill -f "warp_bot" 2>/dev/null || true
nohup python3 ~/warp_bot.py > ~/warp_bot.log 2>&1 &

echo "=== Готово! Бот запущен. Откройте его в Telegram и нажмите /start ==="
