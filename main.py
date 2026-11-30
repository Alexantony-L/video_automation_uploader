"""Entry point.

  python main.py             -> upload new video(s) now, then run daily at 4 PM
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


def run_pipeline(dry_run: bool = False) -> bool:
    log.info("=== Pipeline started ===")
    succeeded = True
    try:
        config.validate()
        videos = drive_client.list_new_videos(config.VIDEOS_PER_RUN)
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
                state.mark_processed(v["id"], {"name": v["name"], "youtube_id": video_id, **meta})
                upload_succeeded = True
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

    log.info("Running startup upload pipeline.")
    run_pipeline()

    scheduler = BlockingScheduler(timezone=config.TIMEZONE)
    scheduler.add_job(
        run_pipeline,
        CronTrigger(hour=config.UPLOAD_HOUR, minute=config.UPLOAD_MINUTE, timezone=config.TIMEZONE),
        misfire_grace_time=3600,
        coalesce=True,
    )
    log.info("Scheduler running. Next run daily at %02d:%02d (%s). Press Ctrl+C to stop.",
             config.UPLOAD_HOUR, config.UPLOAD_MINUTE, config.TIMEZONE)
    try:
        scheduler.start()
    except (KeyboardInterrupt, SystemExit):
        log.info("Stopped.")


if __name__ == "__main__":
    main()
