"""Settings shared by the backend modules, all read from environment variables."""
import os

from dotenv import load_dotenv

load_dotenv(override=True)

GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

# Clerk Frontend API URL, e.g. https://your-app.clerk.accounts.dev (Clerk dashboard > API keys).
CLERK_ISSUER = os.getenv("CLERK_ISSUER", "").rstrip("/")
# Comma-separated site origins allowed to call the API, e.g. https://my-app.vercel.app
ALLOWED_ORIGINS = [o.strip().rstrip("/") for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()]

# Caps on turns per UTC day. The total cap is what bounds the daily model and speech cost.
DAILY_USER_LIMIT = int(os.getenv("DAILY_USER_LIMIT", "40"))
DAILY_TOTAL_LIMIT = int(os.getenv("DAILY_TOTAL_LIMIT", "300"))

MAX_MESSAGE_CHARS = 2000
MAX_AUDIO_BYTES = 10 * 1024 * 1024
MAX_AUDIO_SECONDS = 120

CHAT_RETENTION_DAYS = int(os.getenv("CHAT_RETENTION_DAYS", "30"))
SAFETY_EVENT_RETENTION_DAYS = 90
