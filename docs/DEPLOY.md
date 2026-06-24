# วิธีดีพลอย NecroVision ลง Jetson — ทำตามทีละขั้น

โครงสร้างโปรเจกต์:
```
NecroVision/
├── src/        โค้ด (bot.py, prompts.py, ratelimit.py)
├── deploy/     install.sh + chicken-bot.service
├── docs/       คู่มือ (README.md, DEPLOY.md)
├── .env.example
└── requirements.txt
```

ทำตามลำดับ 1 → 2 → 3 → 4 บนเครื่อง Jetson Orin Nano/NX

---

## ขั้น 1 — เข้าโฟลเดอร์โปรเจกต์

เอาไฟล์ทั้งหมดขึ้น Jetson แล้ว cd เข้าไปที่ราก NecroVision:

```bash
cd ~/NecroVision
```

---

## ขั้น 2 — ใส่ Token และ API Key

```bash
cp .env.example .env
nano .env
```

แก้ค่าจริงอย่างน้อย 2 บรรทัด:
```
TELEGRAM_BOT_TOKEN=ค่าจาก_BotFather
GEMINI_API_KEY=ค่าจาก_Google_AI_Studio
```
(ค่าอื่น เช่น DAILY_IMAGE_LIMIT มี default 20 อยู่แล้ว ไม่ต้องแก้ก็ได้)

บันทึก: `Ctrl+O` → `Enter`  ออก: `Ctrl+X`

---

## ขั้น 3 — รันตัวติดตั้ง

```bash
sudo ./deploy/install.sh
```

ตัวติดตั้งทำให้อัตโนมัติ: สร้าง virtualenv, ลง library,
ตั้ง systemd service ให้รันเองตอนเปิดเครื่อง + auto-restart แล้วเริ่มบอททันที

---

## ขั้น 4 — ตรวจว่าทำงาน

```bash
systemctl status chicken-bot
```
เห็น `active (running)` สีเขียว = สำเร็จ ✅

ดู log สด:
```bash
journalctl -u chicken-bot -f
```
ควรเห็น `Bot started (model=..., limit=20/day per chat). Polling...`
แล้วลองส่งรูปเข้าแชท Telegram ดูว่าตอบกลับ (กด `Ctrl+C` ออกจากหน้า log)

---

## เสร็จแล้ว — บอททำอะไรได้บ้าง

- ส่งรูป → วิเคราะห์ภาพซากไก่ ตอบสรุป 6 หัวข้อ
- `/quota` → เช็คโควต้าที่เหลือของกลุ่มวันนี้
- จำกัด 20 ภาพ/วัน ต่อกลุ่มแชท รีเซ็ตเที่ยงคืนเวลาไทย
- ถ้า AI ขัดข้องชั่วคราว บอท retry ให้เอง และไม่หักโควต้าถ้าล้มเหลว

---

## แก้ปัญหา

ถ้าขั้น 4 ไม่ขึ้น running ดู error:
```bash
journalctl -u chicken-bot -n 50
```
- "ขาดค่าใน .env" → กลับไปขั้น 2 แล้ว `sudo systemctl restart chicken-bot`
- error 400/403 จาก Gemini → API key ผิด/หมดโควต้า (อันนี้ไม่ retry เพราะเป็น error ถาวร)
- crash รัวจนหยุด → `sudo systemctl reset-failed chicken-bot && sudo systemctl start chicken-bot`

คำสั่งใช้บ่อย:
```bash
sudo systemctl restart chicken-bot   # รีสตาร์ท (หลังแก้ .env หรือโค้ด)
journalctl -u chicken-bot -f         # ดู log สด
```

ปรับโควต้า/พฤติกรรม: แก้ค่าใน `.env` แล้ว `sudo systemctl restart chicken-bot`