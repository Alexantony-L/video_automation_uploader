"""Upload a video to YouTube using the Data API v3 (resumable upload)."""
import logging
import random
import time
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

import config
from google_auth import get_credentials

log = logging.getLogger(__name__)

RETRIABLE = (500, 502, 503, 504)


def upload(video_path: Path, meta: dict) -> str:
    youtube = build("youtube", "v3", credentials=get_credentials(), cache_discovery=False)

    body = {
        "snippet": {
            "title": meta["title"],
            "description": meta["description"],
            "tags": meta["tags"],
            "categoryId": config.YOUTUBE_CATEGORY_ID,
        },
        "status": {
            "privacyStatus": "private" if config.YOUTUBE_TEST_MODE else config.YOUTUBE_PRIVACY,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response, retries = None, 0
    while response is None:
        try:
            status, response = request.next_chunk()
            if status:
                log.info("Uploading to YouTube: %d%%", int(status.progress() * 100))
        except HttpError as e:
            if e.resp.status in RETRIABLE and retries < 8:
                retries += 1
                time.sleep(random.random() * 2 ** retries)
            else:
                raise

    video_id = response["id"]
    log.info("Uploaded: https://youtube.com/shorts/%s", video_id)
    return video_id
