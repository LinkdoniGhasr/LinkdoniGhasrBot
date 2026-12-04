import os
import re
import sqlite3
import logging
from datetime import datetime, timezone

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler, CallbackQueryHandler,
    ConversationHandler, ContextTypes, filters,
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0") or "0")
CHANNEL_ID = os.getenv("CHANNEL_ID", "").strip()

DB_PATH = os.getenv("DB_PATH", "submissions.db")
WAIT_BANNER, WAIT_GROUP_NAME, WAIT_GROUP_LINK = range(3)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("ghasr-bot")


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS submissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                banner_type TEXT NOT NULL,
                file_id TEXT,
                banner_text TEXT,
                group_name TEXT NOT NULL,
                group_link TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                published_message_id INTEGER
            )
        """)


def valid_link(value: str) -> bool:
    value = value.strip()
    return bool(re.match(r"^(https?://)?(t\.me/|telegram\.me/)[A-Za-z0-9_+/?=-]+$", value))


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("📩 ثبت بنر", callback_data="start_submit")],
        [InlineKeyboardButton("📋 پیگیری بنر", callback_data="my_status")],
        [InlineKeyboardButton("📜 قوانین ثبت بنر", callback_data="rules")],
    ]
    await update.effective_message.reply_text(
        "👑 به لینکدونی گپ قصر خوش آمدید.\n\n"
        "برای معرفی گروه خود، روی «ثبت بنر» بزنید.",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def submit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "لطفاً بنر را به‌صورت عکس همراه کپشن یا پیام متنی ارسال کنید."
    )
    return WAIT_BANNER


async def submit_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.message.reply_text(
        "لطفاً بنر را به‌صورت عکس همراه کپشن یا پیام متنی ارسال کنید."
    )
    return WAIT_BANNER


async def receive_banner(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.effective_message
    if msg.photo:
        context.user_data["banner_type"] = "photo"
        context.user_data["file_id"] = msg.photo[-1].file_id
        context.user_data["banner_text"] = msg.caption or ""
    elif msg.text and not msg.text.startswith("/"):
        context.user_data["banner_type"] = "text"
        context.user_data["file_id"] = None
        context.user_data["banner_text"] = msg.text
    else:
        await msg.reply_text("لطفاً یک عکس بنر یا متن بنر ارسال کنید.")
        return WAIT_BANNER

    await msg.reply_text("نام گروه تلگرام را ارسال کنید:")
    return WAIT_GROUP_NAME


async def receive_group_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = (update.effective_message.text or "").strip()
    if len(name) < 2 or len(name) > 80:
        await update.effective_message.reply_text("نام گروه باید بین ۲ تا ۸۰ نویسه باشد. دوباره بفرستید:")
        return WAIT_GROUP_NAME
    context.user_data["group_name"] = name
    await update.effective_message.reply_text("لینک دعوت گروه را ارسال کنید (مثلاً https://t.me/YourGroup):")
    return WAIT_GROUP_LINK


async def receive_group_link(update: Update, context: ContextTypes.DEFAULT_TYPE):
    link = (update.effective_message.text or "").strip()
    if not valid_link(link):
        await update.effective_message.reply_text("لینک معتبر تلگرام بفرستید؛ مانند https://t.me/YourGroup")
        return WAIT_GROUP_LINK

    data = context.user_data
    with db() as conn:
        cur = conn.execute("""
            INSERT INTO submissions
            (user_id, chat_id, banner_type, file_id, banner_text, group_name, group_link, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """, (
            update.effective_user.id,
            update.effective_chat.id,
            data["banner_type"],
            data.get("file_id"),
            data.get("banner_text", ""),
            data["group_name"],
            link,
            datetime.now(timezone.utc).isoformat(),
        ))
        submission_id = cur.lastrowid

    await update.effective_message.reply_text(
        f"✅ درخواست شما با شماره {submission_id} برای بررسی مدیر ارسال شد."
    )

    if ADMIN_ID:
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ تأیید و انتشار", callback_data=f"approve:{submission_id}"),
            InlineKeyboardButton("❌ رد", callback_data=f"reject:{submission_id}"),
        ]])
        caption = (
            f"درخواست بنر شماره {submission_id}\n"
            f"نام گروه: {data['group_name']}\n"
            f"لینک گروه: {link}\n"
            f"فرستنده: {update.effective_user.id}\n\n"
            f"{data.get('banner_text', '')}"
        )
        try:
            if data["banner_type"] == "photo":
                await context.bot.send_photo(
                    chat_id=ADMIN_ID, photo=data["file_id"],
                    caption=caption, reply_markup=keyboard,
                )
            else:
                await context.bot.send_message(
                    chat_id=ADMIN_ID, text=caption, reply_markup=keyboard,
                )
        except Exception:
            log.exception("Could not send submission to admin")
            await update.effective_message.reply_text(
                "درخواست ذخیره شد، اما ارسال به مدیر انجام نشد. مدیر باید تنظیمات ربات را بررسی کند."
            )

    context.user_data.clear()
    return ConversationHandler.END


async def status_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    with db() as conn:
        rows = conn.execute(
            "SELECT id, group_name, status, created_at FROM submissions WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (update.effective_user.id,),
        ).fetchall()
    if not rows:
        await update.effective_message.reply_text("هنوز درخواستی ثبت نکرده‌اید.")
        return
    labels = {"pending": "در انتظار بررسی", "approved": "تأیید و منتشر شد", "rejected": "رد شد"}
    lines = ["📋 آخرین درخواست‌های شما:"]
    for row in rows:
        lines.append(f"#{row['id']} — {row['group_name']} — {labels.get(row['status'], row['status'])}")
    await update.effective_message.reply_text("\n".join(lines))


async def rules_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "📜 قوانین ثبت بنر:\n"
        "۱. لینک باید لینک دعوت گروه تلگرام باشد.\n"
        "۲. محتوای بنر باید با قوانین تلگرام و قوانین لینکدونی سازگار باشد.\n"
        "۳. انتشار فقط پس از بررسی و تأیید مدیر انجام می‌شود.\n"
        "۴. ارسال درخواست به معنی تضمین انتشار نیست."
    )


async def review_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if update.effective_user.id != ADMIN_ID:
        await query.answer("این بخش فقط برای مدیر است.", show_alert=True)
        return

    action, raw_id = query.data.split(":")
    submission_id = int(raw_id)

    with db() as conn:
        row = conn.execute("SELECT * FROM submissions WHERE id=?", (submission_id,)).fetchone()
        if not row:
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text("درخواست پیدا نشد.")
            return

        if row["status"] != "pending":
            await query.answer("این درخواست قبلاً بررسی شده است.", show_alert=True)
            return

        if action == "approve":
            if not CHANNEL_ID:
                await query.message.reply_text("CHANNEL_ID تنظیم نشده؛ انتشار انجام نشد.")
                return
            post_text = (
                f"👑 {row['group_name']}\n\n"
                f"{row['banner_text']}\n\n"
                f"🔗 ورود به گروه: {row['group_link']}"
            ).strip()
            try:
                if row["banner_type"] == "photo":
                    sent = await context.bot.send_photo(
                        chat_id=CHANNEL_ID,
                        photo=row["file_id"],
                        caption=post_text[:1024],
                    )
                else:
                    sent = await context.bot.send_message(
                        chat_id=CHANNEL_ID, text=post_text[:4096],
                        disable_web_page_preview=False,
                    )
            except Exception:
                log.exception("Publishing failed")
                await query.message.reply_text(
                    "انتشار ناموفق بود. مطمئن شوید ربات مدیر کانال است و اجازه انتشار پیام دارد."
                )
                return
            conn.execute(
                "UPDATE submissions SET status='approved', published_message_id=? WHERE id=?",
                (sent.message_id, submission_id),
            )
            await context.bot.send_message(
                chat_id=row["chat_id"],
                text=f"✅ بنر شما تأیید و در لینکدونی منتشر شد.\nشماره درخواست: {submission_id}",
            )
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(f"درخواست #{submission_id} منتشر شد.")
        elif action == "reject":
            conn.execute("UPDATE submissions SET status='rejected' WHERE id=?", (submission_id,))
            await context.bot.send_message(
                chat_id=row["chat_id"],
                text=f"❌ درخواست بنر شما تأیید نشد.\nشماره درخواست: {submission_id}",
            )
            await query.edit_message_reply_markup(reply_markup=None)
            await query.message.reply_text(f"درخواست #{submission_id} رد شد.")


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text("ثبت بنر لغو شد.")
    return ConversationHandler.END


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "/start — منوی اصلی\n"
        "/submit — ثبت بنر\n"
        "/status — پیگیری درخواست‌ها\n"
        "/rules — قوانین\n"
        "/cancel — لغو ثبت"
    )


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is required")
    if not ADMIN_ID:
        raise RuntimeError("ADMIN_ID environment variable is required")
    init_db()

    app = Application.builder().token(BOT_TOKEN).build()
    conversation = ConversationHandler(
        entry_points=[
            CommandHandler("submit", submit_command),
            CallbackQueryHandler(submit_button, pattern="^start_submit$"),
        ],
        states={
            WAIT_BANNER: [MessageHandler(filters.PHOTO | (filters.TEXT & ~filters.COMMAND), receive_banner)],
            WAIT_GROUP_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_group_name)],
            WAIT_GROUP_LINK: [MessageHandler(filters.TEXT & ~filters.COMMAND, receive_group_link)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )
    app.add_handler(CommandHandler("start", start))
    app.add_handler(conversation)
    app.add_handler(CommandHandler("status", status_command))
    app.add_handler(CommandHandler("rules", rules_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CallbackQueryHandler(review_callback, pattern="^(approve|reject):"))
    log.info("Ghasr banner bot is starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
