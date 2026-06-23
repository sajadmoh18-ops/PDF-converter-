"""
bot.py — Ultimate File Converter Bot
واجهة احترافية مع قوائم inline، إحصائيات، وحماية من الأخطاء.
يعمل على Google Cloud Run + GitHub Actions.
"""

import logging
import os
import asyncio
import time
import json
import re
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    BotCommand, ReplyKeyboardMarkup, ReplyKeyboardRemove
)
from telegram.constants import ParseMode, ChatAction
from telegram.ext import (
    Application, CommandHandler, MessageHandler, filters,
    ContextTypes, CallbackQueryHandler
)
from aiohttp import web
from file_converter import (
    convert_file, images_to_pdf, compress_pdf, url_to_pdf, shorten_url,
    get_stats, is_supported, get_targets, get_file_size,
    CONVERSION_MAP, CATEGORY_MAP
)

# ============================================================
# Logging
# ============================================================
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

# ============================================================
# Configuration
# ============================================================
TOKEN = os.environ.get("BOT_TOKEN")
if not TOKEN:
    raise RuntimeError("❌ BOT_TOKEN environment variable is required!")

PORT = int(os.environ.get("PORT", "8080"))
STATS_FILE = os.environ.get("STATS_FILE", "/tmp/bot_stats.json")
WORK_DIR = os.environ.get("WORK_DIR", "/tmp/bot_files")

# إنشاء مجلد العمل
os.makedirs(WORK_DIR, exist_ok=True)

# مشرف واحد (اختياري) — يقدر يطلع إحصائيات خاصة
ADMIN_IDS = set(int(x) for x in os.environ.get("ADMIN_IDS", "").split(",") if x.strip().isdigit())

# قائمة انتظار الملفات لكل مستخدم
USER_QUEUE = {}

# ============================================================
# Helpers — الإحصائيات
# ============================================================
def load_stats():
    try:
        if os.path.exists(STATS_FILE):
            with open(STATS_FILE, 'r') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"Failed to load stats: {e}")
    return {"total_users": [], "total_files": 0, "total_conversions": 0, "start_date": int(time.time())}


def save_stats(stats):
    try:
        os.makedirs(os.path.dirname(STATS_FILE), exist_ok=True)
        with open(STATS_FILE, 'w') as f:
            json.dump(stats, f)
    except Exception as e:
        logger.warning(f"Failed to save stats: {e}")


def update_user_stats(user_id):
    stats = load_stats()
    if user_id not in stats["total_users"]:
        stats["total_users"].append(user_id)
    stats["total_conversions"] = stats.get("total_conversions", 0) + 1
    save_stats(stats)


def is_admin(user_id):
    return user_id in ADMIN_IDS if ADMIN_IDS else False


# ============================================================
# Helpers — الواجهة
# ============================================================
def build_main_menu():
    """بناء القائمة الرئيسية (Inline keyboard)."""
    keyboard = [
        [
            InlineKeyboardButton("ℹ️ عن البوت", callback_data="menu_about"),
            InlineKeyboardButton("📋 الصيغ المدعومة", callback_data="menu_formats"),
        ],
        [
            InlineKeyboardButton("🔗 تحويل رابط → PDF", callback_data="menu_url"),
            InlineKeyboardButton("✂️ اختصار رابط", callback_data="menu_short"),
        ],
        [
            InlineKeyboardButton("📊 إحصائياتي", callback_data="menu_stats"),
            InlineKeyboardButton("🆘 المساعدة", callback_data="menu_help"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def build_conversion_keyboard(input_path, targets, prefix="conv"):
    """بناء أزرار اختيار صيغة التحويل (3 أعمدة)."""
    keyboard = []
    row = []
    for t in targets:
        emoji = "📄"
        if t in ('jpg', 'jpeg', 'png', 'webp', 'bmp', 'gif', 'tiff', 'ico'):
            emoji = "🖼"
        elif t in ('mp3', 'wav', 'ogg', 'flac', 'aac', 'm4a', 'opus'):
            emoji = "🎵"
        elif t in ('mp4', 'avi', 'mkv', 'mov', 'webm', 'gif'):
            emoji = "🎬"
        elif t == 'pdf':
            emoji = "📕"
        elif t in ('docx', 'txt', 'odt', 'rtf'):
            emoji = "📝"
        row.append(InlineKeyboardButton(f"{emoji} {t.upper()}", callback_data=f"{prefix}|{input_path}|{t}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
    keyboard.append([InlineKeyboardButton("❌ إلغاء", callback_data="cancel")])
    return InlineKeyboardMarkup(keyboard)


def build_pdf_keyboard(input_path):
    """أزرار خاصة بـ PDF (تحويل + ضغط)."""
    targets = get_targets('pdf')
    keyboard = []
    row = []
    for t in targets:
        emoji = "📝" if t in ('docx', 'txt') else "🖼"
        row.append(InlineKeyboardButton(f"{emoji} {t.upper()}", callback_data=f"conv|{input_path}|{t}"))
        if len(row) == 3:
            keyboard.append(row)
            row = []
    if row:
        keyboard.append(row)
    keyboard.append([InlineKeyboardButton("📉 ضغط PDF", callback_data=f"compress|{input_path}")])
    keyboard.append([InlineKeyboardButton("❌ إلغاء", callback_data="cancel")])
    return InlineKeyboardMarkup(keyboard)


def escape_markdown(text):
    """تهريب الرموز الخاصة في Markdown."""
    special = ['_', '*', '[', ']', '(', ')', '~', '`', '>', '#', '+', '-', '=', '|', '{', '}', '.', '!']
    for s in special:
        text = text.replace(s, f"\\{s}")
    return text


# ============================================================
# Handlers — الأوامر
# ============================================================
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /start — رسالة ترحيب احترافية."""
    user = update.effective_user
    total_formats, total_conversions = get_stats()
    stats = load_stats()

    welcome = (
        f"👋 **أهلاً {user.first_name}!**\n\n"
        f"🤖 **Ultimate File Converter Bot** — محوّل الملفات الشامل\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📂 يدعم **{total_formats} صيغة** مع **{total_conversions}+ عملية تحويل**\n\n"
        f"🎯 **طريقة الاستخدام:**\n"
        f"▸ أرسل ملفاً أو صورة لتحويله\n"
        f"▸ اختر الصيغة المطلوبة من الأزرار\n"
        f"▸ احصل على النتيجة فوراً!\n\n"
        f"✨ **ميزات إضافية:**\n"
        f"▸ 📸 دمج عدة صور → PDF\n"
        f"▸ 📉 ضغط PDF\n"
        f"▸ 🌐 تحويل رابط → PDF\n"
        f"▸ 🔗 اختصار روابط\n\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👥 المستخدمون: **{len(stats.get('total_users', []))}**\n"
        f"🔄 إجمالي التحويلات: **{stats.get('total_conversions', 0)}**"
    )

    await update.message.reply_text(
        welcome,
        parse_mode=ParseMode.MARKDOWN,
        reply_markup=build_main_menu()
    )


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /help."""
    text = (
        "🆘 **المساعدة**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "📂 **تحويل ملف:**\n"
        "  1️⃣ أرسل الملف (صورة، مستند، صوت، فيديو)\n"
        "  2️⃣ اختر الصيغة من الأزرار\n"
        "  3️⃣ انتظر التحول واستلم النتيجة\n\n"
        "📸 **دمج صور → PDF:**\n"
        "  أرسل عدة صور دفعة واحدة (2+) — تُدمج تلقائياً\n\n"
        "🌐 **تحويل رابط → PDF:**\n"
        "  أرسل الرابط مباشرة أو استخدم /url\n\n"
        "🔗 **اختصار رابط:**\n"
        "  استخدم: `/short https://example.com`\n\n"
        "📊 **إحصائياتي:**\n"
        "  استخدم: /stats\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 **نصيحة:** أرسل /start لعرض القائمة الرئيسية"
    )
    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /stats — إحصائيات المستخدم."""
    user_id = update.effective_user.id
    stats = load_stats()

    is_new = user_id not in stats.get("total_users", [])

    text = (
        "📊 **إحصائياتي**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 **حالتك:** {'🆕 مستخدم جديد' if is_new else '✅ مستخدم فعّال'}\n"
        f"👥 **إجمالي مستخدمي البوت:** {len(stats.get('total_users', []))}\n"
        f"🔄 **إجمالي التحويلات عالمياً:** {stats.get('total_conversions', 0)}\n\n"
    )

    if is_admin(user_id):
        text += (
            "👑 **(وضع المشرف)**\n"
            f"📅 تاريخ بدء البوت: {time.strftime('%Y-%m-%d', time.localtime(stats.get('start_date', time.time())))}\n"
            f"📁 إجمالي الملفات: {stats.get('total_files', 0)}\n"
        )

    await update.message.reply_text(text, parse_mode=ParseMode.MARKDOWN)


async def cmd_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /url — تحويل رابط إلى PDF."""
    if not context.args:
        await update.message.reply_text(
            "🌐 **تحويل رابط إلى PDF**\n\n"
            "الاستخدام:\n"
            "`/url https://example.com`\n\n"
            "أو أرسل الرابط مباشرة بدون أمر.",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    url = context.args[0]
    await _convert_url_to_pdf(update, context, url)


async def cmd_short(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /short — اختصار رابط."""
    if not context.args:
        await update.message.reply_text(
            "🔗 **اختصار رابط**\n\n"
            "الاستخدام:\n"
            "`/short https://example.com`",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    url = context.args[0]
    await _shorten_url(update, context, url)


async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """أمر /cancel — إلغاء أي عملية جارية."""
    user_id = update.effective_user.id
    if user_id in USER_QUEUE:
        # حذف الملفات المؤقتة
        for f in USER_QUEUE[user_id].get("files", []):
            try:
                if os.path.exists(f):
                    os.remove(f)
            except Exception:
                pass
        del USER_QUEUE[user_id]

    await update.message.reply_text(
        "✅ تم الإلغاء.",
        reply_markup=ReplyKeyboardRemove()
    )


# ============================================================
# Helpers — العمليات
# ============================================================
async def _convert_url_to_pdf(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    """تنفيذ تحويل رابط إلى PDF."""
    if not re.match(r'https?://[^\s]+', url):
        await update.message.reply_text("⚠️ الرابط غير صحيح. مثال: `https://example.com`",
                                         parse_mode=ParseMode.MARKDOWN)
        return

    status = await update.message.reply_text("🌐 جاري تحويل الرابط إلى PDF...")
    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)

    chat_id = update.effective_chat.id
    output_path = os.path.join(WORK_DIR, f"url_{chat_id}_{int(time.time())}.pdf")

    try:
        loop = asyncio.get_event_loop()
        path = await loop.run_in_executor(None, url_to_pdf, url, output_path)

        if path and os.path.exists(path):
            size = get_file_size(path)
            await context.bot.send_document(
                chat_id=chat_id,
                document=open(path, 'rb'),
                caption=f"✅ **تم تحويل الرابط إلى PDF**\n📊 الحجم: {size}\n🔗 الرابط: {url[:50]}",
                parse_mode=ParseMode.MARKDOWN
            )
            update_user_stats(update.effective_user.id)
            await status.delete()
        else:
            await status.edit_text("⚠️ فشل تحويل الرابط. تأكد من صحته وأنه متاح للعموم.")
    except Exception as e:
        logger.error(f"URL to PDF error: {e}")
        await status.edit_text("⚠️ حدث خطأ أثناء التحويل. حاول مرة أخرى.")
    finally:
        if os.path.exists(output_path):
            try:
                os.remove(output_path)
            except Exception:
                pass


async def _shorten_url(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    """تنفيذ اختصار رابط."""
    if not re.match(r'https?://[^\s]+', url):
        await update.message.reply_text("⚠️ الرابط غير صحيح.",
                                         parse_mode=ParseMode.MARKDOWN)
        return

    status = await update.message.reply_text("🔗 جاري اختصار الرابط...")

    try:
        loop = asyncio.get_event_loop()
        short = await loop.run_in_executor(None, shorten_url, url)

        if short:
            await status.edit_text(
                f"✅ **تم اختصار الرابط**\n\n"
                f"📌 **الأصلي:**\n{url}\n\n"
                f"🔗 **المختصر:**\n{short}",
                parse_mode=ParseMode.MARKDOWN
            )
        else:
            await status.edit_text("⚠️ فشل اختصار الرابط. حاول مرة أخرى لاحقاً.")
    except Exception as e:
        logger.error(f"Shorten URL error: {e}")
        await status.edit_text("⚠️ حدث خطأ. حاول مرة أخرى.")


# ============================================================
# Handlers — الصور (للدمج التلقائي)
# ============================================================
async def process_images_batch(chat_id: int, user_id: int, context: ContextTypes.DEFAULT_TYPE):
    """معالجة دفعة صور — دمج أو تحويل فردي."""
    await asyncio.sleep(3.5)  # انتظار صور إضافية

    user_data = context.application.user_data.get(chat_id, {})
    photo_paths = user_data.get("photo_paths", [])
    user_data["photo_paths"] = []

    if not photo_paths:
        return

    # صورة واحدة — عرض خيارات التحويل
    if len(photo_paths) == 1:
        ext = os.path.splitext(photo_paths[0])[1].lower().strip('.') or 'jpg'
        targets = get_targets(ext) or ['pdf', 'png', 'jpg']
        await context.bot.send_message(
            chat_id,
            f"🖼 **صورة واحدة** ({ext.upper()})\nاختر الصيغة المطلوبة:",
            reply_markup=build_conversion_keyboard(photo_paths[0], targets),
            parse_mode=ParseMode.MARKDOWN
        )
        return

    # عدة صور — دمج في PDF
    status_msg = await context.bot.send_message(
        chat_id, "⚙️ جاري دمج الصور في PDF...",
        parse_mode=ParseMode.MARKDOWN
    )
    await context.bot.send_chat_action(chat_id, ChatAction.UPLOAD_DOCUMENT)

    try:
        start_time = time.time()
        merged_path = os.path.join(WORK_DIR, f"merged_{chat_id}_{int(time.time())}.pdf")

        loop = asyncio.get_event_loop()
        path = await loop.run_in_executor(None, images_to_pdf, photo_paths, merged_path)

        if path and os.path.exists(path):
            # ضغط اختياري
            compressed_path = os.path.join(WORK_DIR, f"merged_compressed_{chat_id}_{int(time.time())}.pdf")
            final_path = await loop.run_in_executor(None, compress_pdf, path, compressed_path)

            duration = round(time.time() - start_time, 2)
            size = get_file_size(final_path)

            await context.bot.send_document(
                chat_id=chat_id,
                document=open(final_path, 'rb'),
                caption=(
                    f"✅ **تم دمج {len(photo_paths)} صورة → PDF**\n"
                    f"📊 الحجم: {size}\n"
                    f"⏱ الزمن: {duration}s"
                ),
                parse_mode=ParseMode.MARKDOWN
            )
            update_user_stats(user_id)
            await status_msg.delete()

            # تنظيف
            for f in [path, compressed_path]:
                if f and os.path.exists(f):
                    try:
                        os.remove(f)
                    except Exception:
                        pass
        else:
            await status_msg.edit_text("⚠️ حدث خطأ أثناء الدمج. حاول مرة أخرى.")
    except Exception as e:
        logger.error(f"Image merge error: {e}")
        await status_msg.edit_text("⚠️ حدث خطأ أثناء الدمج.")
    finally:
        for p in photo_paths:
            if os.path.exists(p):
                try:
                    os.remove(p)
                except Exception:
                    pass


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استقبال صورة (مرسلة كصورة وليس كمستند)."""
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id

    if "photo_paths" not in context.user_data:
        context.user_data["photo_paths"] = []

    # تنزيل أعلى جودة
    photo = update.message.photo[-1]
    file = await photo.get_file()
    path = os.path.join(WORK_DIR, f"photo_{chat_id}_{int(time.time()*1000)}.jpg")
    await file.download_to_drive(path)
    context.user_data["photo_paths"].append(path)

    # إعادة جدولة المعالجة (انتظار صور إضافية)
    if "image_task" in context.user_data and not context.user_data["image_task"].done():
        context.user_data["image_task"].cancel()
    context.user_data["image_task"] = asyncio.create_task(
        process_images_batch(chat_id, user_id, context)
    )


# ============================================================
# Handlers — المستندات
# ============================================================
async def handle_document(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استقبال مستند (أي نوع ملف)."""
    chat_id = update.effective_chat.id
    user_id = update.effective_user.id
    doc = update.message.document

    name = doc.file_name if doc.file_name else "file"
    ext = os.path.splitext(name)[1].lower().strip('.')

    # التحقق من حجم الملف (50 MB كحد أقصى لـ Telegram)
    if doc.file_size and doc.file_size > 50 * 1024 * 1024:
        await update.message.reply_text(
            f"⚠️ الملف كبير جداً ({get_file_size_size(doc.file_size)}).\n"
            f"الحد الأقصى: 50 MB (حد تيليجرام).",
            parse_mode=ParseMode.MARKDOWN
        )
        return

    # تنزيل الملف
    status = await update.message.reply_text(
        f"⬇️ جاري تنزيل الملف...\n📄 {name}",
        parse_mode=ParseMode.MARKDOWN
    )

    file = await context.bot.get_file(doc.file_id)
    input_path = os.path.join(WORK_DIR, f"{chat_id}_{int(time.time())}_{name}")
    await file.download_to_drive(input_path)
    size = get_file_size(input_path)

    await status.delete()

    # إذا الصورة مرسلة كمستند — أضفها لقائمة الدمج
    if ext in ('jpg', 'jpeg', 'png', 'webp', 'bmp', 'tiff', 'tif'):
        if "photo_paths" not in context.user_data:
            context.user_data["photo_paths"] = []
        context.user_data["photo_paths"].append(input_path)

        if "image_task" in context.user_data and not context.user_data["image_task"].done():
            context.user_data["image_task"].cancel()
        context.user_data["image_task"] = asyncio.create_task(
            process_images_batch(chat_id, user_id, context)
        )
        return

    # التحقق من الصيغة
    if not is_supported(ext):
        await update.message.reply_text(
            f"❌ صيغة `.{ext}` غير مدعومة حالياً.\n\n"
            f"📋 استخدم /formats لعرض الصيغ المدعومة.",
            parse_mode=ParseMode.MARKDOWN
        )
        if os.path.exists(input_path):
            os.remove(input_path)
        return

    # عرض أزرار التحويل
    await update.message.reply_text(
        f"📄 **{name}**\n"
        f"📊 الحجم: {size}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"اختر الصيغة المطلوبة:",
        reply_markup=build_pdf_keyboard(input_path) if ext == 'pdf' else build_conversion_keyboard(input_path, get_targets(ext)),
        parse_mode=ParseMode.MARKDOWN
    )


def get_file_size_size(size):
    """تحويل bytes إلى نص مقروء."""
    if size < 1024:
        return f"{size} B"
    elif size < 1024 * 1024:
        return f"{round(size / 1024, 1)} KB"
    else:
        return f"{round(size / (1024 * 1024), 2)} MB"


# ============================================================
# Handlers — النصوص (روابط أو رسائل عادية)
# ============================================================
async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استقبال نص — إذا رابط، حوّله إلى PDF."""
    text = update.message.text.strip()
    url_pattern = re.compile(r'https?://[^\s]+')

    if url_pattern.match(text):
        await _convert_url_to_pdf(update, context, text)
        return

    # رسالة عادية
    await update.message.reply_text(
        "📁 أرسل لي ملفاً أو صورة لتحويله.\n\n"
        "🌐 أو أرسل رابطاً لتحويله إلى PDF.\n"
        "🔗 لاختصار رابط: `/short <url>`\n\n"
        "📋 استخدم /start لعرض القائمة الرئيسية.",
        parse_mode=ParseMode.MARKDOWN
    )


# ============================================================
# Handlers — أزرار الـ Inline
# ============================================================
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """استقبال ضغطات الأزرار."""
    query = update.callback_query
    await query.answer()
    chat_id = query.message.chat_id
    user_id = query.from_user.id
    data = query.data

    # زر الإلغاء
    if data == "cancel":
        await query.edit_message_text("✅ تم الإلغاء.")
        return

    # زر إغلاق القائمة
    if data == "close":
        try:
            await query.message.delete()
        except Exception:
            pass
        return

    # قوائم المساعدة
    if data == "menu_about":
        await _show_about(query)
        return
    if data == "menu_formats":
        await _show_formats(query)
        return
    if data == "menu_url":
        await _show_url_help(query)
        return
    if data == "menu_short":
        await _show_short_help(query)
        return
    if data == "menu_stats":
        await _show_stats_inline(query, user_id)
        return
    if data == "menu_help":
        await _show_help_inline(query)
        return
    if data == "menu_back":
        await _show_main_menu(query)
        return

    # عمليات التحويل
    parts = data.split("|")
    if len(parts) < 2:
        return

    action = parts[0]

    if action == "conv":
        input_path = parts[1]
        target_format = parts[2] if len(parts) > 2 else ""
        await _do_conversion(query, context, chat_id, user_id, input_path, target_format)
    elif action == "compress":
        input_path = parts[1]
        await _do_compress(query, context, chat_id, user_id, input_path)


async def _show_about(query):
    """عرض معلومات عن البوت."""
    total_formats, total_conversions = get_stats()
    text = (
        "ℹ️ **عن البوت**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "🤖 **Ultimate File Converter Bot**\n\n"
        f"📊 **{total_formats} صيغة** مدعومة\n"
        f"🔄 **{total_conversions}+ عملية تحويل** ممكنة\n\n"
        "✨ **الميزات:**\n"
        "▸ تحويل بين جميع الصيغ الشائعة\n"
        "▸ دمج عدة صور في PDF واحد\n"
        "▸ ضغط PDF لتقليل الحجم\n"
        "▸ تحويل صفحات الويب إلى PDF\n"
        "▸ اختصار الروابط الطويلة\n\n"
        "🛠 **التقنيات المستخدمة:**\n"
        "▸ FFmpeg للصوت والفيديو\n"
        "▸ LibreOffice للمستندات\n"
        "▸ Pillow للصور\n"
        "▸ Ghostscript لضغط PDF\n"
        "▸ Calibre للكتب الإلكترونية\n\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "💡 يعمل على Google Cloud Run 24/7"
    )
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_formats(query):
    """عرض الصيغ المدعومة."""
    text = "📋 **الصيغ المدعومة**\n━━━━━━━━━━━━━━━━━━━━\n\n"
    for category, formats in CATEGORY_MAP.items():
        text += f"{category} ({len(formats)})\n"
        text += "  " + ", ".join(f.upper() for f in formats) + "\n\n"

    total_formats, total_conversions = get_stats()
    text += f"━━━━━━━━━━━━━━━━━━━━\n📊 المجموع: {total_formats} صيغة، {total_conversions}+ تحويل"

    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_url_help(query):
    """عرض شرح تحويل رابط."""
    text = (
        "🌐 **تحويل رابط إلى PDF**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "طريقتان:\n\n"
        "1️⃣ **الطريقة المباشرة:**\n"
        "   أرسل الرابط مباشرة كرسالة\n\n"
        "2️⃣ **باستخدام الأمر:**\n"
        "   `/url https://example.com`\n\n"
        "💡 يتم تحويل الصفحة كاملةً (نص + صور) إلى PDF."
    )
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_short_help(query):
    """عرض شرح اختصار رابط."""
    text = (
        "🔗 **اختصار رابط**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "الاستخدام:\n"
        "`/short https://example.com/very/long/url`\n\n"
        "💡 يتم استخدام TinyURL أو is.gd تلقائياً."
    )
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_stats_inline(query, user_id):
    """عرض إحصائيات inline."""
    stats = load_stats()
    text = (
        "📊 **الإحصائيات**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        f"👥 المستخدمون: {len(stats.get('total_users', []))}\n"
        f"🔄 إجمالي التحويلات: {stats.get('total_conversions', 0)}\n"
    )
    if is_admin(user_id):
        text += f"📁 إجمالي الملفات: {stats.get('total_files', 0)}\n"
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_help_inline(query):
    """عرض المساعدة inline."""
    text = (
        "🆘 **المساعدة**\n"
        "━━━━━━━━━━━━━━━━━━━━\n\n"
        "📂 **تحويل ملف:**\n"
        "  أرسل الملف واختر الصيغة\n\n"
        "📸 **دمج صور → PDF:**\n"
        "  أرسل عدة صور دفعة واحدة\n\n"
        "🌐 **رابط → PDF:**\n"
        "  أرسل الرابط أو /url <link>\n\n"
        "🔗 **اختصار رابط:**\n"
        "  /short <link>\n\n"
        "📊 **إحصائياتي:**\n"
        "  /stats"
    )
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="menu_back")]]
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=InlineKeyboardMarkup(keyboard))


async def _show_main_menu(query):
    """عرض القائمة الرئيسية."""
    total_formats, total_conversions = get_stats()
    text = (
        f"🤖 **Ultimate File Converter Bot**\n"
        f"━━━━━━━━━━━━━━━━━━━━\n\n"
        f"📂 {total_formats} صيغة | 🔄 {total_conversions}+ تحويل\n\n"
        f"اختر من القائمة:"
    )
    await query.edit_message_text(text, parse_mode=ParseMode.MARKDOWN,
                                  reply_markup=build_main_menu())


async def _do_conversion(query, context, chat_id, user_id, input_path, target_format):
    """تنفيذ التحويل الفعلي."""
    if not os.path.exists(input_path):
        await query.edit_message_text("⚠️ الملف لم يعد متاحاً. أرسله مرة أخرى.")
        return

    if not target_format:
        await query.edit_message_text("⚠️ صيغة غير محددة.")
        if os.path.exists(input_path):
            os.remove(input_path)
        return

    await query.edit_message_text(f"⚙️ جاري التحويل إلى {target_format.upper()}...")
    await context.bot.send_chat_action(chat_id, ChatAction.TYPING)

    start_time = time.time()

    try:
        loop = asyncio.get_event_loop()
        output_path = await loop.run_in_executor(None, convert_file, input_path, target_format)
        duration = round(time.time() - start_time, 2)

        if output_path and os.path.exists(output_path):
            size = get_file_size(output_path)
            await context.bot.send_document(
                chat_id=chat_id,
                document=open(output_path, 'rb'),
                caption=(
                    f"✅ **تم التحويل بنجاح**\n"
                    f"━━━━━━━━━━━━━━━━━━━━\n"
                    f"📊 الحجم: {size}\n"
                    f"⏱ الزمن: {duration}s\n"
                    f"🎯 الصيغة: {target_format.upper()}"
                ),
                parse_mode=ParseMode.MARKDOWN
            )
            update_user_stats(user_id)

            # حذف رسالة "جاري التحويل"
            try:
                await query.message.delete()
            except Exception:
                pass

            # تنظيف
            if os.path.exists(output_path):
                os.remove(output_path)
        else:
            await query.edit_message_text(
                "⚠️ فشل التحويل. تأكد من أن الملف سليم وحاول مرة أخرى."
            )
    except Exception as e:
        logger.error(f"Conversion error: {e}")
        await query.edit_message_text("⚠️ حدث خطأ أثناء التحويل.")
    finally:
        if os.path.exists(input_path):
            try:
                os.remove(input_path)
            except Exception:
                pass


async def _do_compress(query, context, chat_id, user_id, input_path):
    """تنفيذ ضغط PDF."""
    if not os.path.exists(input_path):
        await query.edit_message_text("⚠️ الملف لم يعد متاحاً.")
        return

    await query.edit_message_text("📉 جاري ضغط PDF...")
    await context.bot.send_chat_action(chat_id, ChatAction.TYPING)

    orig_size = get_file_size(input_path)
    output_path = os.path.join(WORK_DIR, f"compressed_{chat_id}_{int(time.time())}.pdf")

    try:
        loop = asyncio.get_event_loop()
        result_path = await loop.run_in_executor(None, compress_pdf, input_path, output_path)
        new_size = get_file_size(result_path)

        # حساب نسبة التوفير
        try:
            orig_bytes = os.path.getsize(input_path)
            new_bytes = os.path.getsize(result_path)
            if orig_bytes > 0:
                saving = round((1 - new_bytes / orig_bytes) * 100, 1)
                saving_text = f"📉 التوفير: {saving}%"
            else:
                saving_text = ""
        except Exception:
            saving_text = ""

        await context.bot.send_document(
            chat_id=chat_id,
            document=open(result_path, 'rb'),
            caption=(
                f"✅ **تم ضغط PDF**\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📏 قبل: {orig_size}\n"
                f"📏 بعد: {new_size}\n"
                f"{saving_text}"
            ),
            parse_mode=ParseMode.MARKDOWN
        )
        update_user_stats(user_id)

        try:
            await query.message.delete()
        except Exception:
            pass

        # تنظيف
        if result_path != input_path and os.path.exists(result_path):
            os.remove(result_path)
    except Exception as e:
        logger.error(f"Compress error: {e}")
        await query.edit_message_text("⚠️ حدث خطأ أثناء الضغط.")
    finally:
        if os.path.exists(input_path):
            try:
                os.remove(input_path)
            except Exception:
                pass


# ============================================================
# Error Handler
# ============================================================
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """معالجة الأخطاء العامة."""
    logger.error(f"Exception: {context.error}", exc_info=context.error)
    if update and hasattr(update, 'effective_chat'):
        try:
            await context.bot.send_message(
                update.effective_chat.id,
                "⚠️ حدث خطأ غير متوقع. حاول مرة أخرى."
            )
        except Exception:
            pass


# ============================================================
# Health Check Server (لـ Cloud Run)
# ============================================================
async def health_handler(request):
    return web.Response(text="OK", status=200)


async def liveness_handler(request):
    return web.Response(text="ALIVE", status=200)


def build_health_app():
    app = web.Application()
    app.router.add_get("/", health_handler)
    app.router.add_get("/health", health_handler)
    app.router.add_get("/live", liveness_handler)
    return app


# ============================================================
# Main
# ============================================================
async def post_init(app: Application):
    """ضبط أوامر البوت بعد التهيئة."""
    commands = [
        BotCommand("start", "بدء استخدام البوت"),
        BotCommand("help", "المساعدة والشرح"),
        BotCommand("stats", "إحصائياتي"),
        BotCommand("url", "تحويل رابط إلى PDF"),
        BotCommand("short", "اختصار رابط"),
        BotCommand("cancel", "إلغاء العملية الحالية"),
    ]
    await app.bot.set_my_commands(commands)
    logger.info("Bot commands set.")


async def main():
    """نقطة الدخول الرئيسية."""
    # بناء تطبيق التيليجرام
    tg_app = (
        Application.builder()
        .token(TOKEN)
        .concurrent_updates(True)
        .post_init(post_init)
        .build()
    )

    # تسجيل الـ handlers
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("help", cmd_help))
    tg_app.add_handler(CommandHandler("stats", cmd_stats))
    tg_app.add_handler(CommandHandler("url", cmd_url))
    tg_app.add_handler(CommandHandler("short", cmd_short))
    tg_app.add_handler(CommandHandler("cancel", cmd_cancel))
    tg_app.add_handler(CallbackQueryHandler(handle_callback))
    tg_app.add_handler(MessageHandler(filters.PHOTO, handle_photo))
    tg_app.add_handler(MessageHandler(filters.Document.ALL, handle_document))
    tg_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))
    tg_app.add_error_handler(error_handler)

    # تشغيل health check server
    web_app = build_health_app()
    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    logger.info(f"Health check server listening on 0.0.0.0:{PORT}")

    # تشغيل البوت (polling)
    await tg_app.initialize()
    await tg_app.start()
    await tg_app.updater.start_polling(drop_pending_updates=True)
    logger.info("Bot started — polling Telegram...")

    # إبقاء العملية حية
    try:
        await asyncio.Event().wait()
    finally:
        logger.info("Shutting down...")
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
