"""Central configuration, loaded from the .env file."""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# --- OpenAI metadata generation ---
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
OPENAI_TRANSCRIPTION_MODEL = os.getenv("OPENAI_TRANSCRIPTION_MODEL", "gpt-transcribe")
OPENAI_FRAME_COUNT = int(os.getenv("OPENAI_FRAME_COUNT", "8"))
FFMPEG_BINARY = os.getenv("FFMPEG_BINARY", "ffmpeg")

# --- Google Drive ---
DRIVE_FOLDER_ID = os.getenv("DRIVE_FOLDER_ID", "")

# --- YouTube ---
YOUTUBE_PRIVACY = os.getenv("YOUTUBE_PRIVACY", "public")  # public | unlisted | private
YOUTUBE_TEST_MODE = os.getenv("YOUTUBE_TEST_MODE", "false").lower() == "true"
YOUTUBE_CATEGORY_ID = os.getenv("YOUTUBE_CATEGORY_ID", "23")  # 23 = Comedy

# --- Scheduling ---
UPLOAD_TIMES = [
    value.strip()
    for value in os.getenv("UPLOAD_TIMES", "11:00,16:00").split(",")
    if value.strip()
]
TIMEZONE = os.getenv("TIMEZONE", "Asia/Kolkata")
VIDEOS_PER_RUN = int(os.getenv("VIDEOS_PER_RUN", "1"))

# --- Misc ---
DELETE_LOCAL_AFTER_UPLOAD = os.getenv("DELETE_LOCAL_AFTER_UPLOAD", "true").lower() == "true"

ON_VERCEL = os.getenv("VERCEL", "").lower() == "1"
DOWNLOAD_DIR = (
    Path(os.getenv("TMPDIR", "/tmp")) / "shorts_automation"
    if ON_VERCEL
    else BASE_DIR / "downloads"
)
STATE_FILE = BASE_DIR / "processed.json"
CLIENT_SECRET_FILE = BASE_DIR / "client_secret.json"
TOKEN_FILE = BASE_DIR / "token.json"
LOG_FILE = DOWNLOAD_DIR / "automation.log" if ON_VERCEL else BASE_DIR / "automation.log"

# Redis credentials are supplied automatically by the Upstash Vercel integration.
KV_REST_API_URL = os.getenv("KV_REST_API_URL", "") or os.getenv("UPSTASH_REDIS_REST_URL", "")
KV_REST_API_TOKEN = os.getenv("KV_REST_API_TOKEN", "") or os.getenv("UPSTASH_REDIS_REST_TOKEN", "")
GOOGLE_TOKEN_JSON = os.getenv("GOOGLE_TOKEN_JSON", "")

DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


def validate() -> None:
    missing = []
    if not OPENAI_API_KEY:
        missing.append("OPENAI_API_KEY")
    if not DRIVE_FOLDER_ID:
        missing.append("DRIVE_FOLDER_ID")
    if missing:
        raise RuntimeError(f"Missing required settings in .env: {', '.join(missing)}")
    if ON_VERCEL and not (KV_REST_API_URL and KV_REST_API_TOKEN):
        raise RuntimeError("Connect an Upstash Redis database to Vercel to persist processed video state.")
    if ON_VERCEL and not (TOKEN_FILE.exists() or GOOGLE_TOKEN_JSON):
        raise RuntimeError("Set GOOGLE_TOKEN_JSON in Vercel with the contents of your token.json file.")
    if not ON_VERCEL and not CLIENT_SECRET_FILE.exists() and not TOKEN_FILE.exists():
        raise RuntimeError("client_secret.json not found. See README step 3.")
