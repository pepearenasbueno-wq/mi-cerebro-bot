import json
import random
import logging
from datetime import datetime, timedelta
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from telegram import Bot
from telegram.error import TelegramError

import config
import database as db

logger = logging.getLogger(__name__)


def format_reminder(item: dict) -> str:
    try:
        content = json.loads(item["processed_content"])
    except Exception:
        return "Tienes algo pendiente de revisar."

    resumen = content.get("resumen", "Item sin descripción")
    para_que = content.get("para_que", "")
    accion = content.get("accion", "")
    transcripcion = content.get("transcripcion", "")

    lines = [f"*Qué era:* {resumen}"]
    if transcripcion:
        lines.append(f"_\"{transcripcion[:200]}\"_")
    if para_que:
        lines.append(f"*Para qué sirve:* {para_que}")
    if accion:
        lines.append(f"*Qué puedes hacer ahora:* {accion}")

    lines.append("\nResponde *hecho*, *luego* o *ignorar*.")
    return "\n".join(lines)


def format_second_reminder(item: dict) -> str:
    try:
        content = json.loads(item["processed_content"])
        resumen = content.get("resumen", "un item pendiente")
    except Exception:
        resumen = "algo pendiente"
    return f"Sigue aquí cuando quieras: {resumen}"


async def send_reminders(bot: Bot):
    """Envía primeros recordatorios a items listos."""
    now = datetime.now()
    if not (config.REMINDER_HOUR_START <= now.hour < config.REMINDER_HOUR_END):
        return

    pending = db.get_pending_items_to_remind()
    for item in pending:
        try:
            msg = format_reminder(item)
            await bot.send_message(
                chat_id=item["user_id"],
                text=msg,
                parse_mode="Markdown"
            )
            db.mark_reminder_sent(item["id"])
            logger.info(f"Recordatorio enviado a user={item['user_id']} item={item['id']}")
        except TelegramError as e:
            logger.error(f"Error enviando recordatorio item={item['id']}: {e}")


async def send_second_reminders(bot: Bot):
    """Envía segundos recordatorios a items sin reacción tras 4h."""
    items = db.get_items_for_second_reminder(config.SECOND_REMINDER_DELAY_HOURS)
    for item in items:
        try:
            msg = format_second_reminder(item)
            await bot.send_message(chat_id=item["user_id"], text=msg)
            db.mark_second_reminder_sent(item["id"])
            # Archivar con reaparición aleatoria entre 3-5 días
            reappear_days = random.randint(
                config.REAPPEAR_DAYS_MIN,
                config.REAPPEAR_DAYS_MAX
            )
            db.mark_ignored(item["id"], reappear_days)
            logger.info(f"Segundo recordatorio + archivado item={item['id']}, reaparece en {reappear_days}d")
        except TelegramError as e:
            logger.error(f"Error enviando segundo recordatorio item={item['id']}: {e}")


async def reactivate_archived(bot: Bot):
    """Reactiva items archivados cuya fecha de reaparición llegó."""
    items = db.get_items_to_reappear()
    for item in items:
        try:
            db.reactivate_item(item["id"])
            logger.info(f"Item {item['id']} reactivado para user={item['user_id']}")
        except Exception as e:
            logger.error(f"Error reactivando item={item['id']}: {e}")


def create_scheduler(bot: Bot) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()

    # Chequeo cada 15 minutos para primeros recordatorios (en horario permitido)
    scheduler.add_job(
        send_reminders,
        trigger=IntervalTrigger(minutes=15),
        args=[bot],
        id="first_reminders",
        replace_existing=True,
    )

    # Chequeo cada 30 minutos para segundos recordatorios
    scheduler.add_job(
        send_second_reminders,
        trigger=IntervalTrigger(minutes=30),
        args=[bot],
        id="second_reminders",
        replace_existing=True,
    )

    # Chequeo cada hora para reactivar archivados
    scheduler.add_job(
        reactivate_archived,
        trigger=IntervalTrigger(hours=1),
        args=[bot],
        id="reactivate_archived",
        replace_existing=True,
    )

    return scheduler
