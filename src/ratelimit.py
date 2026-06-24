"""
ตัวจำกัดโควต้าภาพต่อวัน (rate limiter)

- นับ "ต่อกลุ่มแชท" (ใช้ chat_id เป็น key)
- ลิมิตค่าเริ่มต้น 20 ภาพ/วัน
- รีเซ็ตเที่ยงคืนตามเวลาไทย (Asia/Bangkok)
- เก็บสถานะลงไฟล์ JSON เพื่อกันค่าหายตอน service restart
- ปลอดภัยต่อการเรียกพร้อมกัน (async) ด้วย asyncio.Lock
"""

import asyncio
import json
import logging
import os
from datetime import datetime, timezone, timedelta

logger = logging.getLogger("chicken-poc.ratelimit")

# โซนเวลาไทย (UTC+7) — ไม่มี DST จึง fix offset ได้ ไม่ต้องพึ่ง tzdata
BANGKOK_TZ = timezone(timedelta(hours=7))


def _today_key() -> str:
    """คืนค่าวันที่ปัจจุบันตามเวลาไทย เป็นสตริง YYYY-MM-DD (ใช้เป็นขอบเขตรีเซ็ต)"""
    return datetime.now(BANGKOK_TZ).strftime("%Y-%m-%d")


class DailyRateLimiter:
    def __init__(self, limit: int, state_path: str):
        self.limit = limit
        self.state_path = state_path
        self._lock = asyncio.Lock()
        self._date = _today_key()
        self._counts: dict[str, int] = {}
        self._load()

    # ---- persistence ----
    def _load(self) -> None:
        if not os.path.exists(self.state_path):
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # โหลดเฉพาะถ้าเป็นวันเดียวกัน ไม่งั้นถือว่าเริ่มนับใหม่
            if data.get("date") == self._date:
                self._date = data["date"]
                self._counts = {str(k): int(v) for k, v in data.get("counts", {}).items()}
            else:
                logger.info("State เป็นของวันก่อน เริ่มนับโควต้าใหม่")
        except (OSError, ValueError, KeyError) as e:
            logger.warning("อ่าน state ไม่สำเร็จ (%s) เริ่มนับใหม่", e)

    def _save(self) -> None:
        tmp = f"{self.state_path}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"date": self._date, "counts": self._counts}, f)
            os.replace(tmp, self.state_path)  # atomic เขียนทับ กันไฟล์พังกลางคัน
        except OSError as e:
            logger.warning("บันทึก state ไม่สำเร็จ: %s", e)

    def _rollover_if_needed(self) -> None:
        today = _today_key()
        if today != self._date:
            logger.info("ข้ามวันใหม่ (%s -> %s) รีเซ็ตโควต้า", self._date, today)
            self._date = today
            self._counts = {}

    # ---- public API ----
    async def check_and_consume(self, chat_id: int) -> tuple[bool, int]:
        """
        ตรวจโควต้าของกลุ่มแชทนี้ ถ้ายังเหลือให้ +1 แล้วคืน (True, จำนวนที่เหลือหลังหัก)
        ถ้าเต็มแล้วคืน (False, 0) โดยไม่นับเพิ่ม
        """
        async with self._lock:
            self._rollover_if_needed()
            key = str(chat_id)
            used = self._counts.get(key, 0)
            if used >= self.limit:
                return False, 0
            self._counts[key] = used + 1
            self._save()
            return True, self.limit - self._counts[key]

    async def refund(self, chat_id: int) -> None:
        """คืนโควต้า 1 หน่วย (ใช้เมื่อวิเคราะห์ล้มเหลว จะได้ไม่หักฟรี)"""
        async with self._lock:
            self._rollover_if_needed()
            key = str(chat_id)
            if self._counts.get(key, 0) > 0:
                self._counts[key] -= 1
                self._save()

    async def remaining(self, chat_id: int) -> int:
        async with self._lock:
            self._rollover_if_needed()
            return max(0, self.limit - self._counts.get(str(chat_id), 0))