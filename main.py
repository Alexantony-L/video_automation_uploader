"""Entry point.

  python main.py             -> run daily at 11 AM and 4 PM
  python main.py --now       -> run the pipeline once, right now
  python main.py --dry-run   -> download + generate title/description, do NOT upload
"""
import argparse
import logging
import sys

import analyzer
import config
import drive_client
import state
import youtube_uploader

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(config.LOG_FILE, encoding="utf-8"), logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("main")


def run_pipeline(dry_run: bool = False, videos_per_run: int | None = None) -> bool:
    log.info("=== Pipeline started ===")
    succeeded = True
    try:
        config.validate()
        # Retry source cleanup for uploads that succeeded but could not be
        # moved to Drive Trash on an earlier run.
        for file_id, info in state.load().items():
            if isinstance(info, dict) and info.get("drive_delete_pending"):
                try:
                    drive_client.move_to_trash(file_id)
                    state.mark_drive_delete_complete(file_id)
                    log.info("Moved previously uploaded Drive video %s to Trash.", file_id)
                except Exception:
                    log.exception("Could not move previously uploaded Drive video %s to Trash; will retry.", file_id)

        limit = config.VIDEOS_PER_RUN if videos_per_run is None else videos_per_run
        videos = drive_client.list_new_videos(limit)
        if not videos:
            log.info("No new videos in the Drive folder. Nothing to do.")
            return True

        for v in videos:
            path = None
            upload_succeeded = False
            try:
                path = drive_client.download(v)
                meta = analyzer.generate_metadata(path)
                log.info("TITLE: %s", meta["title"])
                log.info("DESCRIPTION:\n%s", meta["description"])

                if dry_run:
                    log.info("Dry run: skipping upload.")
                    continue

                video_id = youtube_uploader.upload(path, meta)
                record = {
                    "name": v["name"],
                    "youtube_id": video_id,
                    "drive_delete_pending": True,
                    **meta,
                }
                try:
                    state.mark_processed(v["id"], record)
                except Exception:
                    # Avoid uploading the same source again if persisting state
                    # fails immediately after YouTube accepted the upload.
                    try:
                        drive_client.move_to_trash(v["id"])
                    except Exception:
                        log.exception("Upload succeeded but source cleanup also failed for %s.", v["name"])
                    raise
                upload_succeeded = True
                try:
                    drive_client.move_to_trash(v["id"])
                    state.mark_drive_delete_complete(v["id"])
                    log.info("Moved uploaded source video %s to Drive Trash.", v["name"])
                except Exception:
                    log.exception("Uploaded %s but could not move its Drive source to Trash; will retry.", v["name"])
            except Exception:
                succeeded = False
                log.exception("Failed on %s (it will be retried next run)", v["name"])
            finally:
                if upload_succeeded and path and path.exists() and config.DELETE_LOCAL_AFTER_UPLOAD:
                    path.unlink(missing_ok=True)
    except Exception:
        succeeded = False
        log.exception("Pipeline failed")
    log.info("=== Pipeline finished ===")
    return succeeded


def main() -> None:
    # The Vercel function imports run_pipeline from this module; keep the local
    # long-running scheduler dependency out of serverless imports.
    from apscheduler.schedulers.blocking import BlockingScheduler
    from apscheduler.triggers.cron import CronTrigger

    parser = argparse.ArgumentParser()
    parser.add_argument("--now", action="store_true", help="run once immediately")
    parser.add_argument("--dry-run", action="store_true", help="generate metadata only, no upload")
    args = parser.parse_args()

    if args.now or args.dry_run:
        run_pipeline(dry_run=args.dry_run)
        return

    scheduler = BlockingScheduler(timezone=config.TIMEZONE)
    for run_time in config.UPLOAD_TIMES:
        hour_text, minute_text = run_time.split(":", maxsplit=1)
        hour, minute = int(hour_text), int(minute_text)
        scheduler.add_job(
            run_pipeline,
            CronTrigger(hour=hour, minute=minute, timezone=config.TIMEZONE),
            misfire_grace_time=3600,
            coalesce=True,
        )
    log.info("Scheduler running daily at %s (%s). Press Ctrl+C to stop.",
             ", ".join(config.UPLOAD_TIMES), config.TIMEZONE)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Stopped.")


if __name__ == "__main__":
    main()
