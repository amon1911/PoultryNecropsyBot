#!/usr/bin/env bash
# ============================================================
# ติดตั้ง NecroVision chicken-bot เป็น systemd service บน Jetson
# ใช้ uv ถ้ามี ไม่งั้น fallback เป็น python venv + pip
# วิธีใช้:  sudo ./deploy/install.sh   (รันจากรากโปรเจกต์)
# ============================================================
set -euo pipefail

if [[ $EUID -ne 0 ]]; then
  echo "❌ ต้องรันด้วย sudo:  sudo ./deploy/install.sh"
  exit 1
fi

DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APPDIR="$(cd "$DEPLOY_DIR/.." && pwd)"
RUN_USER="${SUDO_USER:-$(logname)}"
SERVICE_NAME="chicken-bot"

echo "📁 Project dir: $APPDIR"
echo "👤 Run user   : $RUN_USER"

# ---- ตรวจไฟล์ที่จำเป็น ----
for f in src/bot.py src/prompts.py src/ratelimit.py requirements.txt deploy/chicken-bot.service; do
  if [[ ! -f "$APPDIR/$f" ]]; then
    echo "❌ ไม่พบไฟล์ $f ใน $APPDIR"
    exit 1
  fi
done

# ---- ตรวจ .env ----
if [[ ! -f "$APPDIR/.env" ]]; then
  echo "⚠️  ยังไม่มีไฟล์ .env"
  echo "   ทำ:  cp .env.example .env  แล้วแก้ใส่ token/key ก่อน แล้วรัน install ใหม่"
  exit 1
fi

# ---- สร้าง venv + ลง dependencies ----
# หา uv ของ user (uv มักติดตั้งที่ ~/.local/bin ซึ่ง root อาจไม่เห็นใน PATH)
UV_BIN="$(sudo -u "$RUN_USER" bash -lc 'command -v uv' || true)"

if [[ -n "$UV_BIN" ]]; then
  echo "⚡ พบ uv ที่ $UV_BIN — ใช้ uv สร้าง venv + ลง lib"
  sudo -u "$RUN_USER" "$UV_BIN" venv --python 3.12 "$APPDIR/.venv"
  sudo -u "$RUN_USER" "$UV_BIN" pip install --python "$APPDIR/.venv/bin/python" \
       -r "$APPDIR/requirements.txt"
else
  echo "🐍 ไม่พบ uv — ใช้ python venv + pip แทน"
  if ! dpkg -s python3-venv >/dev/null 2>&1; then
    apt-get update && apt-get install -y python3-venv python3-pip
  fi
  sudo -u "$RUN_USER" python3 -m venv "$APPDIR/.venv"
  sudo -u "$RUN_USER" "$APPDIR/.venv/bin/pip" install --upgrade pip
  sudo -u "$RUN_USER" "$APPDIR/.venv/bin/pip" install -r "$APPDIR/requirements.txt"
fi

# ---- สร้าง service file จาก template ----
echo "⚙️  ติดตั้ง systemd service ..."
sed -e "s|__USER__|$RUN_USER|g" \
    -e "s|__APPDIR__|$APPDIR|g" \
    "$APPDIR/deploy/chicken-bot.service" > "/etc/systemd/system/${SERVICE_NAME}.service"

# ---- เปิดใช้งาน ----
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
systemctl restart "$SERVICE_NAME"

echo ""
echo "✅ ติดตั้งเสร็จ!"
echo "   ดูสถานะ :  systemctl status $SERVICE_NAME"
echo "   ดู log  :  journalctl -u $SERVICE_NAME -f"