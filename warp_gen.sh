#!/bin/bash
# ========================================================
# СКРИПТ: warp_gen.sh
# НАЗНАЧЕНИЕ: Генерация конфигов Cloudflare WARP (IPv4)
# ЗАПУСК: ./warp_gen.sh (или COUNT=1 ./warp_gen.sh)
# РЕЗУЛЬТАТ: ~/storage/downloads/WARP_*.conf (или ~/Downloads)
# ========================================================
set -euo pipefail

# ── Настройки ────────────────────────────────────────────────────────────
COUNT="${COUNT:-5}"
MTU="${MTU:-1280}"
AWG_JC="${AWG_JC:-3}"
DNS_SERVERS="1.1.1.1,1.0.0.1"
ENDPOINT="${ENDPOINT:-162.159.193.1:2408}"
RETRY_DELAY="${RETRY_DELAY:-3}"
AWG="${AWG:-1}"

# Валидация
[[ "$COUNT" =~ ^[0-9]+$ ]] && (( COUNT >= 1 && COUNT <= 50 )) || { echo "❌ COUNT должен быть 1..50"; exit 1; }
[[ "$MTU" =~ ^[0-9]+$ ]] || { echo "❌ MTU должен быть числом"; exit 1; }
[[ "$AWG" =~ ^[01]$ ]] || { echo "❌ AWG должен быть 0 или 1"; exit 1; }
[[ "$AWG_JC" =~ ^[0-9]+$ ]] || { echo "❌ AWG_JC должен быть числом"; exit 1; }

# ── ВЕРСИИ API CLOUDFLARE (фолбэк) ───────────────────────────────────────
CF_API_VERSIONS=("v0a4005" "v0a2158" "v0i230823" "v0a1922")
if [[ -n "${CF_API_VER:-}" ]]; then
    CF_API_VERSIONS=("$CF_API_VER" "v0a2158" "v0i230823" "v0a1922")
fi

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

echo "=== Генерация $COUNT конфигов WARP ==="
echo "Папка: $DL_DIR"
echo ""

ok_count=0

for ((i=1; i<=COUNT; i++)); do
    echo -n "  [$i/$COUNT] Создание конфига... "

    # 1. Ключи
    PRIV_KEY=$(wg genkey)
    PUB_KEY=$(printf '%s' "$PRIV_KEY" | wg pubkey)

    # 2. Регистрация в Cloudflare с фолбэком по версиям API
    RESP=""
    ok=""
    used_ver=""
    prev_ver=""
    for ver in "${CF_API_VERSIONS[@]}"; do
        [[ "$ver" == "$prev_ver" ]] && continue
        prev_ver="$ver"

        for attempt in 1 2 3; do
            RESP=$(curl -sS --connect-timeout 10 --max-time 30 \
                -X POST "https://api.cloudflareclient.com/${ver}/reg" \
                -H "Content-Type: application/json" \
                -H "User-Agent: okhttp/3.12.1" \
                -H "CF-Client-Version: a-6.81-4005" \
                --data @- <<JSON
{"key":"$PUB_KEY","install_id":"","fcm_token":"","tos":"$(date -u +%Y-%m-%dT%H:%M:%S.000Z)","type":"Android","model":"Pixel 7","locale":"en_US"}
JSON
            ) || true

            if [[ -n "$RESP" ]] && jq -e '.config.peers[0].public_key' >/dev/null 2>&1 <<<"$RESP"; then
                ok=1
                used_ver="$ver"
                break 2
            fi
            echo -n "(api ${ver}, попытка $attempt не удалась, повтор через ${RETRY_DELAY}с) "
            sleep "$RETRY_DELAY"
        done
        echo -n "(версия ${ver} не сработала, пробую следующую) "
    done

    if [[ -z "$ok" ]]; then
        echo "❌ Ошибка регистрации, пропускаю этот конфиг"
        echo "Ответ: ${RESP:-нет ответа от сервера}"
        sleep "$RETRY_DELAY"
        continue
    fi

    PEER_PUB=$(jq -r '.config.peers[0].public_key' <<<"$RESP")
    CLIENT_IPV4=$(jq -r '.config.interface.addresses.v4' <<<"$RESP" | cut -d/ -f1)
    if [[ -z "$CLIENT_IPV4" || "$CLIENT_IPV4" == "null" ]]; then
    echo "❌ API не вернул IPv4-адрес, пропускаю"
    continue
    fi

    # 3. Обфускация I1/I2 (для AmneziaWG)
    HEX1=$(openssl rand -hex 32)
    HEX2=$(openssl rand -hex 32)

    # 4. Запись конфига (только IPv4, без IPv6)
    OUT_FILE="$DL_DIR/WARP_${i}.conf"
    if [[ "$AWG" == "1" ]]; then
    cat > "$OUT_FILE" <<EOF
[Interface]
PrivateKey = $PRIV_KEY
Address = ${CLIENT_IPV4}/32
DNS = $DNS_SERVERS
MTU = $MTU
Jc = $AWG_JC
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
else
    cat > "$OUT_FILE" <<EOF
[Interface]
PrivateKey = $PRIV_KEY
Address = ${CLIENT_IPV4}/32
DNS = $DNS_SERVERS
MTU = $MTU

[Peer]
PublicKey = $PEER_PUB
AllowedIPs = 0.0.0.0/0
Endpoint = $ENDPOINT
PersistentKeepalive = 25
EOF
fi

    chmod 600 "$OUT_FILE" 2>/dev/null || true
    echo "✅ $(basename "$OUT_FILE") (api: $used_ver)"
    ok_count=$((ok_count + 1))

    (( i < COUNT )) && sleep 1
done

echo ""
if (( ok_count == 0 )); then
    echo "❌ Ни один конфиг не создан. Проверьте интернет и попробуйте позже."
    echo "💡 Если ошибка повторяется — возможно, Cloudflare сменил версию API."
    echo "   Попробуйте задать другую версию: CF_API_VER=v0i230823 ./warp_gen.sh"
    exit 1
fi
echo "=== 🎉 Готово! Создано $ok_count из $COUNT ==="
echo "Файлы: $DL_DIR/WARP_1.conf ... WARP_${COUNT}.conf"
echo "У каждого устройства свой ключ и IP — конфликтов не будет."
