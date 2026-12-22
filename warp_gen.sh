#!/bin/bash
# ========================================================
# СКРИПТ: warp_gen.sh
# НАЗНАЧЕНИЕ: Генерация конфигов Cloudflare WARP (IPv4)
# ДАТА: 02.12.2026
# ЗАПУСК: ~/warp_gen.sh
# РЕЗУЛЬТАТ: ~/storage/downloads/WARP_*.conf
# ========================================================
set -euo pipefail

# ── Настройки ────────────────────────────────────────────────────────────
COUNT="${COUNT:-5}"
MTU="${MTU:-1280}"
DNS_SERVERS="1.1.1.1,1.0.0.1"
ENDPOINT="${ENDPOINT:-162.159.193.1:2408}"
CF_API_VER="${CF_API_VER:-v0a2158}"
RETRY_DELAY="${RETRY_DELAY:-3}"

# ── Определение папки Downloads ──────────────────────────────────────────
if [[ -d "/data/data/com.termux/files/home" ]]; then
    DL_DIR="/data/data/com.termux/files/home/storage/downloads"
else
    DL_DIR="$HOME/Downloads"
    if [[ -n "${SUDO_USER:-}" ]]; then
        USER_HOME=$(getent passwd "$SUDO_USER" | cut -d: -f6)
        DL_DIR="${USER_HOME:-$HOME}/Downloads"
    fi
fi

# ── Проверка зависимостей ────────────────────────────────────────────────
for cmd in wg jq curl openssl; do
    command -v "$cmd" >/dev/null 2>&1 || { echo "❌ Не найдено: $cmd"; exit 1; }
done

mkdir -p "$DL_DIR"

echo "=== Генерация $COUNT конфигов для семьи ==="
echo "Папка: $DL_DIR"
echo ""

ok_count=0

for ((i=1; i<=COUNT; i++)); do
    echo -n "  [$i/$COUNT] Создание конфига... "

    # 1. Ключи
    PRIV_KEY=$(wg genkey)
    PUB_KEY=$(printf '%s' "$PRIV_KEY" | wg pubkey)

    # 2. Регистрация в Cloudflare (с ретраем: API бывает занят — 429/5xx)
    RESP=""
    ok=""
    for attempt in 1 2 3; do
        RESP=$(curl -sS --connect-timeout 10 --max-time 30 \
            -X POST "https://api.cloudflareclient.com/${CF_API_VER}/reg" \
            -H "Content-Type: application/json" \
            -H "User-Agent: okhttp/3.12.1" \
            --data @- <<JSON
{"key":"$PUB_KEY","install_id":"","fcm_token":"","tos":"$(date -u +%Y-%m-%dT%H:%M:%S.000Z)","type":"Android","model":"PC","locale":"en_US"}
JSON
        ) && ok=1
        if [[ -n "$ok" ]] && jq -e '.config.peers[0].public_key' >/dev/null 2>&1 <<<"$RESP"; then
            break
        fi
        ok=""
        echo -n "(попытка $attempt не удалась, повтор через ${RETRY_DELAY}с) "
        sleep "$RETRY_DELAY"
    done

    if [[ -z "$ok" ]]; then
        echo "❌ Ошибка регистрации, пропускаю этот конфиг"
        echo "Ответ: ${RESP:-нет ответа от сервера}"
        sleep "$RETRY_DELAY"
        continue
    fi

    PEER_PUB=$(jq -r '.config.peers[0].public_key' <<<"$RESP")
    # Убираем возможную маску /xx на всякий случай
    CLIENT_IPV4=$(jq -r '.config.interface.addresses.v4' <<<"$RESP" | cut -d/ -f1)

    # 3. Обфускация I1/I2 (для AmneziaWG) — 64 байта достаточно
    HEX1=$(openssl rand -hex 64)
    HEX2=$(openssl rand -hex 64)

    # 4. Запись конфига (только IPv4, без IPv6)
    OUT_FILE="$DL_DIR/WARP_${i}.conf"
    cat > "$OUT_FILE" <<EOF
[Interface]
PrivateKey = $PRIV_KEY
Address = ${CLIENT_IPV4}/32
DNS = $DNS_SERVERS
MTU = $MTU
Jc = 3
Jmin = 40
Jmax = 70
I1 = <b 0x${HEX1}>
I2 = <b 0x${HEX2}>

[Peer]
PublicKey = $PEER_PUB
AllowedIPs = 0.0.0.0/0
Endpoint = $ENDPOINT
PersistentKeepalive = 25
EOF

    # На Android-хранилище chmod может вернуть ошибку — не критично
    chmod 600 "$OUT_FILE" 2>/dev/null || true
    echo "✅ $(basename "$OUT_FILE")"
    ok_count=$((ok_count + 1))

    sleep 1
done

echo ""
if (( ok_count == 0 )); then
    echo "❌ Ни один конфиг не создан. Проверьте интернет и попробуйте позже."
    exit 1
fi
echo "=== 🎉 Готово! Создано $ok_count из $COUNT ==="
echo "Файлы: $DL_DIR/WARP_1.conf ... WARP_${COUNT}.conf"
echo "У каждого устройства свой ключ и IP — конфликтов не будет."
