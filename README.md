# Drive → OpenAI → YouTube Shorts Automation

This project finds new videos in a Google Drive folder, downloads each video,
sends sampled frames and an audio transcript to OpenAI, and asks the model to
describe the actual clip and create a title, description, hashtags, and search
tags. It then uploads the original video to YouTube with that generated
metadata and records the upload in `processed.json`.

## Requirements

- Python 3.10+
- A Google account with access to the Drive folder and YouTube channel
- An OpenAI API key with API billing enabled
- FFmpeg and FFprobe installed and available on `PATH`
- Google OAuth credentials for Drive and YouTube

## Setup

1. Install dependencies:

   ```bash
   python -m venv venv
   # Windows: venv\Scripts\activate
   # Mac/Linux: source venv/bin/activate
   pip install -r requirements.txt
   ```

2. Copy `.env.example` to `.env`, then set `OPENAI_API_KEY` and
   `DRIVE_FOLDER_ID`. `OPENAI_MODEL` controls metadata generation and
   `OPENAI_TRANSCRIPTION_MODEL` controls audio transcription. The analyzer
   samples up to `OPENAI_FRAME_COUNT` frames from each video. FFmpeg extracts
   those frames and the audio track; OpenAI analyzes the frames and transcript.

3. In Google Cloud, enable Google Drive API and YouTube Data API v3, configure
   OAuth consent, create a Desktop app OAuth client, and save its JSON as
   `client_secret.json` in this folder.

4. Authenticate once:

   ```bash
   python google_auth.py
   ```

   This creates `token.json` for Drive read access and YouTube upload access.

## Run

- `python main.py --dry-run` downloads and analyzes a video and prints the
  generated title and description without uploading it. The local download is
  kept for inspection.
- `python main.py --now` runs the full download, analysis, and upload pipeline
  once.
- `python main.py` uploads new video(s) immediately, then waits for the
  configured daily upload time and continues running.

The scheduler uses `UPLOAD_HOUR`, `UPLOAD_MINUTE`, and `TIMEZONE` from `.env`.
Logs are written to `automation.log`. `VIDEOS_PER_RUN` controls how many new
videos are handled per run.

## Deploy to Vercel

Vercel runs the pipeline through a protected Python function and one daily
Cron Job. The function uses `/tmp` for downloads, and Upstash Redis stores the
processed-video history because Vercel function filesystems are temporary.

1. Push the project to a Git repository and import it into Vercel. `.gitignore`
   and `.vercelignore` exclude `.env`, OAuth credentials, local downloads, and
   logs. Do not commit those files.
2. In Vercel Storage, create/connect an Upstash Redis database. Vercel injects
   the Redis REST URL and token; the code accepts `KV_REST_API_URL`/
   `KV_REST_API_TOKEN` or `UPSTASH_REDIS_REST_URL`/
   `UPSTASH_REDIS_REST_TOKEN`.
3. Add these environment variables to the Vercel project:

   - `OPENAI_API_KEY`
   - `DRIVE_FOLDER_ID`
   - `GOOGLE_TOKEN_JSON` — the complete contents of your local `token.json`
   - `CRON_SECRET` — a random string of at least 16 characters
   - `YOUTUBE_TEST_MODE=true` — forces test uploads to be private
   - `YOUTUBE_PRIVACY` and `YOUTUBE_CATEGORY_ID` if you want to override defaults

   You can also set `OPENAI_MODEL`, `OPENAI_TRANSCRIPTION_MODEL`, and
   `VIDEOS_PER_RUN`. Vercel's scheduled function uses the cron schedule in
   `vercel.json`, rather than the local APScheduler settings.
4. Deploy to **Production**. Vercel registers the daily cron on production
   deployments. Its `30 10 * * *` schedule is 10:30 UTC (4:00 PM India time).
   Hobby plan cron jobs may run at any point within that hour; other plans run
   within the specified minute.

The first Vercel run seeds Redis from `processed.json`, then stores future
upload history there. Google OAuth refreshes the token from `GOOGLE_TOKEN_JSON`;
if your OAuth consent screen is still in Testing, refresh tokens may expire
after seven days, so publish the OAuth app for uninterrupted automation.

The cron endpoint checks `CRON_SECRET` and uses a short Redis lock to avoid two
overlapping deliveries uploading the same file. Vercel does not retry a failed
cron invocation; check the function logs and the next daily run will retry any
Drive video that wasn't marked processed.

### Temporary five-minute testing

The included `.github/workflows/test-polling.yml` workflow triggers the protected
Vercel endpoint every five minutes and also supports manual runs from GitHub's
Actions tab. Add these repository Actions secrets in GitHub:

- `CRON_SECRET` — the same value configured in Vercel
- `VERCEL_PROTECTION_BYPASS` — create this in Vercel under **Project Settings → Deployment Protection → Protection Bypass for Automation**
- `VERCEL_CRON_URL` — the production deployment base URL, such as
  `https://your-project.vercel.app` (without `/api/cron`)

Keep `YOUTUBE_TEST_MODE=true` in Vercel and redeploy. The uploader will keep all
test videos private regardless of `YOUTUBE_PRIVACY`. GitHub scheduled runs can
be delayed, so this is an approximately five-minute polling interval. Once
testing is complete, disable or delete the GitHub workflow and set
`YOUTUBE_TEST_MODE=false` in Vercel before redeploying to restore
`YOUTUBE_PRIVACY` behavior.

## Metadata behavior

The prompt asks the model to use only details evident from the clip. It creates
a clean title without hashtags, a short description with clip-specific
hashtags, and plain search tags. The application adds `#Shorts` to the
description and passes the title, description, and tags to the existing YouTube
uploader. Metadata is saved with the uploaded video's ID in `processed.json`.

## Project files

| File | Purpose |
|---|---|
| `main.py` | Pipeline and daily scheduler |
| `drive_client.py` | Lists and downloads videos from Drive |
| `analyzer.py` | Extracts frames/audio, calls OpenAI, and normalizes generated metadata |
| `youtube_uploader.py` | Uploads video and metadata to YouTube |
| `google_auth.py` | OAuth login for Drive and YouTube |
| `state.py` | Tracks already-uploaded Drive files |
| `config.py` | Loads settings from `.env` |
