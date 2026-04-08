import json
import logging
import re
from telegram import Update
from telegram.ext import (
    Application,
    MessageHandler,
    CommandHandler,
    ContextTypes,
    filters,
)

import config
import database as db
import processor
import scheduler as sched_module

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

URL_PATTERN = re.compile(r'https?://[^\s]+')


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handler principal: acepta cualquier mensaje y responde 'ok'."""
    msg = update.message
    if not msg:
        return

    user = msg.from_user
    db.upsert_user(user.id, user.username or "", user.first_name or "")

    # Detectar tipo y extraer raw content
    item_type = processor.detect_type(msg)
    raw_content = ""
    file_bytes = None
    file_name = ""

    if item_type == "audio":
        voice = msg.voice or msg.audio
        file = await context.bot.get_file(voice.file_id)
        file_bytes = bytes(await file.download_as_bytearray())
        file_name = getattr(msg.audio, "file_name", "audio.ogg") if msg.audio else "audio.ogg"
        raw_content = f"[audio:{voice.file_id}]"

    elif item_type == "image":
        photo = msg.photo[-1]  # mayor resolución
        raw_content = f"[image:{photo.file_id}] caption:{msg.caption or ''}"

    elif item_type == "document":
        doc = msg.document
        raw_content = f"[doc:{doc.file_id}] name:{doc.file_name or 'sin nombre'} caption:{msg.caption or ''}"
        file_name = doc.file_name or "documento"

    elif item_type == "link":
        text = msg.text or msg.caption or ""
        urls = URL_PATTERN.findall(text)
        raw_content = text
        # Guardamos la primera URL encontrada
        raw_content = urls[0] if urls else text

    else:
        raw_content = msg.text or msg.caption or ""

    # Guardar en DB
    item_id = db.save_item(user.id, msg.message_id, item_type, raw_content)

    # Responder inmediatamente
    await msg.reply_text("ok")

    # Procesar en background (sin bloquear)
    context.application.create_task(
        _process_item(item_id, item_type, raw_content, file_bytes, file_name, msg)
    )


async def _process_item(
    item_id: int,
    item_type: str,
    raw_content: str,
    file_bytes: bytes | None,
    file_name: str,
    msg,
):
    """Procesa el contenido y guarda el resultado en DB."""
    try:
        if item_type == "link":
            result = processor.process_link(raw_content)
        elif item_type == "audio":
            result = processor.process_audio(file_bytes, file_name)
        elif item_type == "image":
            caption = msg.caption or ""
            result = processor.process_image(caption)
        elif item_type == "document":
            caption = msg.caption or ""
            result = processor.process_document(file_name, caption)
        else:
            result = processor.process_text(raw_content)

        db.update_processed(item_id, result)
        logger.info(f"Item {item_id} procesado: {item_type}")

    except Exception as e:
        logger.error(f"Error procesando item {item_id}: {e}")
        # Guardar fallback para que el scheduler igual pueda enviarlo
        db.update_processed(item_id, {
            "resumen": f"Item guardado ({item_type}).",
            "para_que": "Pendiente de revisar.",
            "accion": "Revísalo cuando tengas un momento.",
        })


async def handle_response(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Procesa respuestas del usuario a recordatorios: hecho / luego / ignorar."""
    msg = update.message
    if not msg or not msg.text:
        return

    text = msg.text.strip().lower()
    if text not in ("hecho", "luego", "ignorar"):
        # No es respuesta de control, tratar como nuevo item
        await handle_message(update, context)
        return

    user_id = msg.from_user.id
    item = db.get_last_reminded_item(user_id)

    if not item:
        await msg.reply_text("No hay nada pendiente ahora mismo.")
        return

    if text == "hecho":
        db.mark_done(item["id"])
        await msg.reply_text("Anotado. Bien hecho.")

    elif text == "luego":
        db.mark_later(item["id"], days=2)
        await msg.reply_text("Ok, te lo recuerdo en un par de días.")

    elif text == "ignorar":
        import random
        reappear_days = random.randint(config.REAPPEAR_DAYS_MIN, config.REAPPEAR_DAYS_MAX)
        db.mark_ignored(item["id"], reappear_days)
        await msg.reply_text(f"Archivado. Reaparecerá en {reappear_days} días si lo necesitas.")


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "Manda cualquier cosa — texto, link, nota de voz, imagen, archivo.\n"
        "Respondo 'ok' y te lo devuelvo mañana con contexto.\n\n"
        "Cuando te recuerde algo, responde:\n"
        "· *hecho* — lo marqué como completado\n"
        "· *luego* — te lo recuerdo en 2 días\n"
        "· *ignorar* — se archiva y reaparece en unos días"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def post_init(application: Application):
    """Inicia el scheduler después de que el bot está listo."""
    scheduler = sched_module.create_scheduler(application.bot)
    scheduler.start()
    application.bot_data["scheduler"] = scheduler
    logger.info("Scheduler iniciado.")


def main():
    db.init_db()

    app = (
        Application.builder()
        .token(config.TELEGRAM_BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    # Comandos
    app.add_handler(CommandHandler("start", cmd_start))

    # Respuestas de control (hecho/luego/ignorar) — texto exacto
    app.add_handler(MessageHandler(
        filters.TEXT & filters.Regex(r'^(?i)(hecho|luego|ignorar)$'),
        handle_response
    ))

    # Todos los demás mensajes
    app.add_handler(MessageHandler(
        filters.ALL & ~filters.COMMAND,
        handle_message
    ))

    logger.info("Bot iniciado.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
