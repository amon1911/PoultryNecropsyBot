# คู่มือติดตั้ง chicken-bot บน Jetson Orin Nano / NX

บอทนี้ทำหน้าที่เป็น **server**: รับรูปจาก Telegram → ส่งเข้า Gemini (cloud) → ตอบกลับ
Jetson ไม่ได้รันโมเดลเอง ดังนั้นไม่ต้องยุ่งกับ CUDA / JetPack / GPU ใช้แค่ Python + เน็ต

---

## สิ่งที่ต้องเตรียม

- Jetson Orin Nano/NX ที่ต่อเน็ตได้ (สาย LAN แนะนำกว่า WiFi สำหรับ server)
- Telegram Bot Token จาก @BotFather
- Gemini API Key จาก Google AI Studio
- Python 3 (มากับ JetPack/Ubuntu อยู่แล้ว)

---

## ติดตั้ง (ครั้งเดียวจบ)

```bash
# 1. ก๊อปโฟลเดอร์นี้ไปไว้ในเครื่อง Jetson เช่น ~/chicken-bot
cd ~/chicken-bot

# 2. สร้างไฟล์ .env แล้วใส่ค่าจริง
cp .env.example .env
nano .env        # แก้ TELEGRAM_BOT_TOKEN และ GEMINI_API_KEY

# 3. รันตัวติดตั้ง (สร้าง venv + ติดตั้ง lib + ตั้ง service)
sudo ./install.sh
```

เสร็จแล้วบอทจะรันทันที และจะ **เริ่มเองทุกครั้งที่เปิดเครื่อง**

---

## คำสั่งที่ใช้บ่อย

```bash
# ดูสถานะว่ารันอยู่ไหม
systemctl status chicken-bot

# ดู log แบบเรียลไทม์ (กด Ctrl+C เพื่อออก)
journalctl -u chicken-bot -f

# ดู log ย้อนหลัง 100 บรรทัด
journalctl -u chicken-bot -n 100

# restart เอง (เช่นหลังแก้ .env หรือแก้โค้ด)
sudo systemctl restart chicken-bot

# หยุด / เปิด
sudo systemctl stop chicken-bot
sudo systemctl start chicken-bot

# ปิดไม่ให้รันตอนบูต
sudo systemctl disable chicken-bot
```

---

## การ auto-restart ทำงานยังไง

ไฟล์ service ตั้งค่าไว้ว่า:

- `Restart=always` + `RestartSec=5` → ถ้าบอท crash หรือเน็ตหลุดจน process ตาย จะเริ่มใหม่ใน 5 วินาที
- `StartLimitBurst=5` ใน 60 วิ → ถ้า crash รัวๆ เกิน 5 ครั้ง จะหยุดเอง (กัน restart loop กินเครื่อง) — กรณีนี้มักแปลว่า token/key ผิด ให้ไปดู log
- `After/Wants=network-online.target` → ตอนบูตเครื่อง จะรอเน็ตพร้อมก่อนค่อยเริ่ม

ถ้าโดน start limit ค้าง ให้ปลดล็อกด้วย:
```bash
sudo systemctl reset-failed chicken-bot
sudo systemctl start chicken-bot
```

---

## แก้ปัญหาเบื้องต้น

**บอทไม่ตอบในแชท**
- เช็ก `systemctl status chicken-bot` ว่า active (running) ไหม
- ดู log: `journalctl -u chicken-bot -n 50` — ถ้าเห็น error 400/403 จาก Gemini = key ผิด/หมดโควต้า

**ขึ้น "ขาดค่าใน .env"**
- ยังไม่ได้ใส่ token/key ใน `.env` หรือใส่ผิด แก้แล้ว `sudo systemctl restart chicken-bot`

**แก้โค้ด bot.py / prompts.py แล้วไม่เปลี่ยน**
- ต้อง restart: `sudo systemctl restart chicken-bot`

**อัปเดต library**
```bash
./venv/bin/pip install -r requirements.txt --upgrade
sudo systemctl restart chicken-bot
```

---

## หมายเหตุเรื่องการต่อยอด (ถ้าจะทำ production จริง)

ระดับที่ทำให้นี้คือ "รันอัตโนมัติ + auto-restart" ตามที่เลือก ถ้าในอนาคตอยากแกร่งขึ้น
แนะนำเพิ่มทีหลังได้: retry เวลา Gemini timeout, healthcheck endpoint,
จำกัดขนาด/จำนวนรูปต่อคน, และ rotate log — แต่ตอนนี้ยังไม่จำเป็น
