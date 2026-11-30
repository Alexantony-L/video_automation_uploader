"""List and download videos from a Google Drive folder."""
import io
import logging
import random
from pathlib import Path

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

import config
import state
from google_auth import get_credentials

log = logging.getLogger(__name__)


def _service():
    return build("drive", "v3", credentials=get_credentials(), cache_discovery=False)


def list_new_videos(limit: int) -> list[dict]:
    """Randomly choose unprocessed videos from the configured Drive folder."""
    svc = _service()
    query = (
        f"'{config.DRIVE_FOLDER_ID}' in parents "
        "and mimeType contains 'video/' and trashed = false"
    )
    files, page_token = [], None
    while True:
        resp = svc.files().list(
            q=query,
            fields="nextPageToken, files(id, name, mimeType, size, createdTime)",
            orderBy="createdTime",
            pageSize=100,
            pageToken=page_token,
        ).execute()
        files.extend(resp.get("files", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break

    processed_ids = state.load()
    new = [f for f in files if f["id"] not in processed_ids]
    log.info("Found %d video(s) in folder, %d new.", len(files), len(new))
    return random.sample(new, k=min(max(limit, 0), len(new)))


def move_to_trash(file_id: str) -> None:
    """Move a successfully uploaded source video to Drive Trash."""
    svc = _service()
    svc.files().update(
        fileId=file_id,
        body={"trashed": True},
        supportsAllDrives=True,
    ).execute()


def download(file: dict) -> Path:
    svc = _service()
    # Drive filenames are user-controlled; keep path separators out of the
    # destination so a filename cannot write outside the download directory.
    safe_name = file["name"].replace("/", "_").replace("\\", "_")
    dest = config.DOWNLOAD_DIR / f"{file['id']}_{safe_name}"
    request = svc.files().get_media(fileId=file["id"])
    with io.FileIO(dest, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=16 * 1024 * 1024)
        done = False
        while not done:
            status, done = downloader.next_chunk()
            if status:
                log.info("Downloading %s: %d%%", file["name"], int(status.progress() * 100))
    return dest
