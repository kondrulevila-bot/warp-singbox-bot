#!/bin/bash
# ========================================================
# СКРИПТ: warp_gen.sh
# НАЗНАЧЕНИЕ: Генерация конфигов Cloudflare WARP (IPv4)
# ДАТА: 21.11.2026
# ЗАПУСК: ~/warp_gen.sh
# РЕЗУЛЬТАТ: ~/storage/downloads/WARP_*.conf
# ========================================================
# ... (дальше идет твой код)
set -euo pipefail

# ── Настройки ────────────────────────────────────────────────────────────
COUNT="${COUNT:-5}"
MTU="${MTU:-1280}"
DNS_SERVERS="1.1.1.1, 1.0.0.1"
ENDPOINT="${ENDPOINT:-162.159.193.1:2408}"
CF_API_VER="${CF_API_VER:-v0a2158}"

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

# ── Cleanup при ошибке ───────────────────────────────────────────────────
TMP_FILE=""
cleanup() {
    [[ -n "$TMP_FILE" && -f "$TMP_FILE" ]] && rm -f "$TMP_FILE"
}
trap cleanup EXIT

# ── Проверка зависимостей ────────────────────────────────────────────────
for cmd in wg jq curl openssl; do
    command -v "$cmd" >/dev/null 2>&1 || { echo "❌ Не найдено: $cmd"; exit 1; }
done

mkdir -p "$DL_DIR"

echo "=== Генерация $COUNT конфигов для семьи ==="
echo "Папка: $DL_DIR"
echo ""

for ((i=1; i<=COUNT; i++)); do
    echo -n "  [$i/$COUNT] Создание конфига... "

    # 1. Ключи
    PRIV_KEY=$(wg genkey)
    PUB_KEY=$(printf '%s' "$PRIV_KEY" | wg pubkey)

    # 2. Регистрация в Cloudflare
    RESP=$(curl -sS -X POST "https://api.cloudflareclient.com/${CF_API_VER}/reg" \
        -H "Content-Type: application/json" \
        -H "User-Agent: okhttp/3.12.1" \
        --data @- <<JSON
{"key":"$PUB_KEY","install_id":"","fcm_token":"","tos":"$(date -u +%Y-%m-%dT%H:%M:%S.000Z)","model":"PC","locale":"en_US"}
JSON
    ) || { echo "❌ Ошибка сети"; exit 1; }

    if ! jq -e '.config.peers[0].public_key' >/dev/null 2>&1 <<<"$RESP"; then
        echo "❌ Ошибка регистрации в Cloudflare"
        echo "Ответ: $RESP"
        exit 1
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
EOF

    chmod 600 "$OUT_FILE"
    echo "✅ $(basename "$OUT_FILE")"

    sleep 1
done

echo ""
echo "=== 🎉 Готово! ==="
echo "Файлы: $DL_DIR/WARP_1.conf ... WARP_${COUNT}.conf"
echo "У каждого устройства свой ключ и IP — конфликтов не будет."
