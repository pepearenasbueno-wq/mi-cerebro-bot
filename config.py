import os
from dotenv import load_dotenv

load_dotenv()

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GROQ_API_KEY = os.getenv("GROQ_API_KEY")

# Horario de recordatorios
REMINDER_HOUR_START = 9
REMINDER_HOUR_END = 21

# Segundos de espera antes del segundo recordatorio (4 horas)
SECOND_REMINDER_DELAY_HOURS = 4

# Días antes de que un item archivado reaparezca
REAPPEAR_DAYS_MIN = 3
REAPPEAR_DAYS_MAX = 5

# Validaciones
if not TELEGRAM_BOT_TOKEN:
    raise ValueError("TELEGRAM_BOT_TOKEN no está configurado")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY no está configurado")
