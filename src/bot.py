"""
ระบบตรวจซากไก่ด้วย LLM (Gemini) ผ่าน Telegram Bot
Flow: รับภาพจากแชทกลุ่ม -> เช็คโควต้า -> ส่งเข้า Gemini (มี retry) -> ตอบกลับ
Prompt: ใช้จาก prompts.py (เนื้อหาไม่ถูกแก้ไข)

ฟีเจอร์เสถียรภาพ:
- จำกัด 20 ภาพ/วัน ต่อกลุ่มแชท (รีเซ็ตเที่ยงคืนไทย) — ดู ratelimit.py
- retry อัตโนมัติเมื่อ Gemini error ชั่วคราว (429/500/503/timeout) แบบ backoff
- ถ้าวิเคราะห์ล้มเหลว จะคืนโควต้าให้ (ไม่หักฟรี)
"""

import base64
import logging
import os
import re
import time

import requests
from dotenv import load_dotenv
from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from prompts import SYSTEM_PROMPT
from ratelimit import DailyRateLimiter

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

DAILY_IMAGE_LIMIT = int(os.getenv("DAILY_IMAGE_LIMIT", "20"))
QUOTA_STATE_PATH = os.getenv("QUOTA_STATE_PATH", "quota_state.json")

GEMINI_TIMEOUT = int(os.getenv("GEMINI_TIMEOUT", "90"))
GEMINI_MAX_RETRIES = int(os.getenv("GEMINI_MAX_RETRIES", "3"))
GEMINI_MAX_OUTPUT_TOKENS = int(os.getenv("GEMINI_MAX_OUTPUT_TOKENS", "2048"))

GEMINI_URL = (
    "https://generativelanguage.googleapis.com/v1beta/models/"
    f"{GEMINI_MODEL}:generateContent"
)

TELEGRAM_MSG_LIMIT = 4096
RETRYABLE_STATUS = {429, 500, 502, 503, 504}

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("chicken-poc")

limiter = DailyRateLimiter(limit=DAILY_IMAGE_LIMIT, state_path=QUOTA_STATE_PATH)


# ---------------------------------------------------------------------------
# Gemini (มี retry + backoff)
# ---------------------------------------------------------------------------
class GeminiError(Exception):
    """error ที่ retry หมดแล้วยังไม่สำเร็จ หรือ error ถาวร"""


def analyze_image(image_bytes: bytes, mime_type: str = "image/jpeg",
                  extra_instruction: str | None = None) -> str:
    """ส่งภาพเข้า Gemini แล้วคืนผลวิเคราะห์ มี retry อัตโนมัติเมื่อ error ชั่วคราว"""
    prompt = SYSTEM_PROMPT
    if extra_instruction:
        prompt += f"\n\nAdditional context from user: {extra_instruction}"

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt},
                    {
                        "inline_data": {
                            "mime_type": mime_type,
                            "data": base64.b64encode(image_bytes).decode(),
                        }
                    },
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "topP": 0.9,
            "maxOutputTokens": GEMINI_MAX_OUTPUT_TOKENS,
        },
    }

    last_err = None
    for attempt in range(1, GEMINI_MAX_RETRIES + 1):
        try:
            resp = requests.post(
                GEMINI_URL,
                params={"key": GEMINI_API_KEY},
                json=payload,
                timeout=GEMINI_TIMEOUT,
            )
            if resp.status_code in RETRYABLE_STATUS:
                last_err = GeminiError(f"HTTP {resp.status_code}")
                logger.warning("Gemini %s (ครั้งที่ %d/%d) จะลองใหม่",
                               resp.status_code, attempt, GEMINI_MAX_RETRIES)
                _backoff(attempt, resp)
                continue
            resp.raise_for_status()
            return _extract_text(resp.json())
        except (requests.Timeout, requests.ConnectionError) as e:
            last_err = e
            logger.warning("Gemini เชื่อมต่อมีปัญหา (ครั้งที่ %d/%d): %s",
                           attempt, GEMINI_MAX_RETRIES, e)
            _backoff(attempt)
        except requests.HTTPError as e:
            raise GeminiError(f"HTTP {e.response.status_code}") from e

    raise GeminiError(str(last_err) if last_err else "ไม่ทราบสาเหตุ")


def _backoff(attempt, resp=None):
    """หน่วงก่อน retry: เคารพ Retry-After ถ้ามี ไม่งั้น exponential 2,4,8 (สูงสุด 15)"""
    wait = None
    if resp is not None:
        ra = resp.headers.get("Retry-After")
        if ra and ra.isdigit():
            wait = int(ra)
    if wait is None:
        wait = min(2 ** attempt, 15)
    time.sleep(wait)


def _extract_text(data):
    try:
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except (KeyError, IndexError):
        logger.error("Unexpected Gemini response: %s", data)
        raise GeminiError("response ผิดรูปแบบ")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def strip_markdown(text: str) -> str:
    """ลบสัญลักษณ์ Markdown ออก ให้เหลือข้อความสะอาดอ่านง่ายใน Telegram"""
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", text)
    text = re.sub(r"(?<!_)_(?!_)(.+?)(?<!_)_(?!_)", r"\1", text)
    text = re.sub(r"^\s{0,3}#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = re.sub(r"```[a-zA-Z]*\n?", "", text)
    text = re.sub(r"`(.+?)`", r"\1", text)
    text = re.sub(r"^(\s*)[\*\+\-]\s+", r"\1• ", text, flags=re.MULTILINE)
    return text


def decorate_headings(text: str) -> str:
    """เติมอีโมจิหน้าหัวข้อ 6 อัน + เว้นบรรทัดระหว่างหัวข้อ (ทำในโค้ด ไม่ยุ่ง prompt)"""
    emoji = {
        "เป็นอะไร": "🔍",
        "ความเสี่ยง": "⚠️",
        "น่าสงสัย": "🦠",
        "การวินิจฉัย": "🧪",
        "แนวทางแก้ไข": "✅",
        "หมายเหตุ": "📌",
    }
    out = []
    for line in text.split("\n"):
        stripped = line.strip()
        for head, em in emoji.items():
            # จับเฉพาะบรรทัดที่ขึ้นต้นด้วยชื่อหัวข้อตามด้ว ":" และยังไม่มีอีโมจิ
            if stripped.startswith(f"{head}:") or stripped.startswith(f"{head} :"):
                if out and out[-1].strip():   # เว้นบรรทัดก่อนหัวข้อใหม่
                    out.append("")
                line = f"{em} {stripped}"
                break
        out.append(line)
    return "\n".join(out)


def split_message(text: str, limit: int = TELEGRAM_MSG_LIMIT) -> list[str]:
    """ตัดข้อความยาวเป็นหลายก้อนไม่ให้เกินลิมิตของ Telegram โดยพยายามตัดที่บรรทัด"""
    if len(text) <= limit:
        return [text]
    chunks, current = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)
    return chunks


async def send_long(message, text: str) -> None:
    """ส่งข้อความยาวโดยตัดเป็นหลายก้อน ก้อนแรกแก้ไขข้อความสถานะเดิม"""
    chunks = split_message(text)
    await message.edit_text(chunks[0])
    for chunk in chunks[1:]:
        await message.reply_text(chunk)


# ---------------------------------------------------------------------------
# Telegram handlers
# ---------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "🐔 บอทตรวจซากไก่ (Chicken Necropsy Inspection)\n\n"
        "ส่งรูปซากไก่ / อวัยวะ / รอยโรคเข้ามาในแชท ระบบจะวิเคราะห์ภาพแล้วตอบกลับ\n\n"
        "แนบ caption พร้อมรูปเพื่อให้ข้อมูลฝูง เช่น ชนิด/อายุไก่ จำนวนป่วย-ตาย "
        "ไทม์ไลน์ อาการก่อนตาย ได้\n\n"
        f"📷 โควต้า {DAILY_IMAGE_LIMIT} ภาพ/วัน ต่อกลุ่ม (รีเซ็ตเที่ยงคืน) "
        "พิมพ์ /quota เพื่อเช็คยอดคงเหลือ"
    )


async def cmd_quota(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    left = await limiter.remaining(update.effective_chat.id)
    await update.message.reply_text(
        f"📷 โควต้าวันนี้ของกลุ่มนี้เหลือ {left}/{DAILY_IMAGE_LIMIT} ภาพ "
        "(รีเซ็ตเที่ยงคืนเวลาไทย)"
    )


async def _process(update: Update, context: ContextTypes.DEFAULT_TYPE,
                   file_id: str, mime_type: str) -> None:
    msg = update.message
    chat_id = update.effective_chat.id

    allowed, left = await limiter.check_and_consume(chat_id)
    if not allowed:
        await msg.reply_text(
            f"📷 กลุ่มนี้ใช้ครบโควต้า {DAILY_IMAGE_LIMIT} ภาพของวันนี้แล้ว\n"
            "ระบบจะรีเซ็ตให้ใหม่เที่ยงคืนเวลาไทย แล้วส่งรูปได้ตามปกติครับ",
            reply_to_message_id=msg.message_id,
        )
        return

    status = await msg.reply_text(
        "🔍 กำลังตรวจสอบภาพซากไก่...", reply_to_message_id=msg.message_id
    )
    try:
        tg_file = await context.bot.get_file(file_id)
        image_bytes = bytes(await tg_file.download_as_bytearray())
        result = analyze_image(image_bytes, mime_type=mime_type,
                               extra_instruction=msg.caption)
        result = strip_markdown(result)
        result = decorate_headings(result)
        header = "🐔 รายงานการตรวจซากไก่ (Visual Inspection)\n" + "─" * 24 + "\n"
        footer = f"\n\n— เหลือโควต้าวันนี้ {left}/{DAILY_IMAGE_LIMIT} ภาพ —"
        await send_long(status, header + result + footer)
    except GeminiError as e:
        await limiter.refund(chat_id)
        logger.error("Gemini ล้มเหลว: %s", e)
        await status.edit_text(
            "⚠️ ระบบ AI ขัดข้องชั่วคราว ไม่ได้หักโควต้า ลองส่งรูปใหม่อีกครั้งครับ"
        )
    except Exception:
        await limiter.refund(chat_id)
        logger.exception("Unexpected error")
        await status.edit_text(
            "⚠️ เกิดข้อผิดพลาด ไม่ได้หักโควต้า ลองส่งรูปใหม่อีกครั้งครับ"
        )


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.message
    if not msg or not msg.photo:
        return
    await _process(update, context, msg.photo[-1].file_id, "image/jpeg")


async def handle_document_image(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """รองรับกรณีส่งรูปแบบไฟล์ (uncompressed)"""
    msg = update.message
    doc = msg.document
    if not doc or not (doc.mime_type or "").startswith("image/"):
        return
    await _process(update, context, doc.file_id, doc.mime_type)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main() -> None:
    missing = [k for k, v in {
        "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
        "GEMINI_API_KEY": GEMINI_API_KEY,
    }.items() if not v]
    if missing:
        raise SystemExit(f"❌ ขาดค่าใน .env: {', '.join(missing)}")

    app = Application.builder().token(TELEGRAM_BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("quota", cmd_quota))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    app.add_handler(MessageHandler(filters.Document.IMAGE, handle_document_image))

    logger.info("Bot started (model=%s, limit=%d/day per chat). Polling...",
                GEMINI_MODEL, DAILY_IMAGE_LIMIT)
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()