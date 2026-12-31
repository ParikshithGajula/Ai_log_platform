"""Shared API/worker configuration; load local dotenv before constructing clients."""
import os

from dotenv import load_dotenv

load_dotenv()

MONGO_URI = os.getenv("MONGO_URI") or os.getenv("MONGODB_URL") or os.getenv("MONGODB_URI") or "mongodb://localhost:27017"
MONGO_DB = os.getenv("MONGO_DB", "log_platform")
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND") or REDIS_URL
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(10 * 1024 * 1024)))
if not 0 < MAX_UPLOAD_BYTES <= 10 * 1024 * 1024:
    raise ValueError("MAX_UPLOAD_BYTES must be between 1 and 10485760")
APP_API_TOKEN = os.getenv("APP_API_TOKEN", "").strip()
if os.getenv("REQUIRE_API_TOKEN", "").lower() == "true" and not APP_API_TOKEN:
    raise ValueError("APP_API_TOKEN must be set for public deployment")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o").strip()
ALLOWED_MODELS = {OPENAI_MODEL, "gpt-4o", "gpt-4-turbo", "gpt-3.5-turbo"}
