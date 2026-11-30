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

4. Authenticate once with the required Drive and YouTube permissions:

   ```bash
   python google_auth.py
   ```

   This creates `token.json` for Drive listing, downloading, moving uploads to
   Trash, and YouTube upload access.

## Run

- `python main.py --dry-run` downloads and analyzes a video and prints the
  generated title and description without uploading it. The local download is
  kept for inspection.
- `python main.py --now` runs the full download, analysis, and upload pipeline
  once.
- `python main.py` waits for the configured daily times and runs the pipeline
  at each time. Use `--now` to run immediately.

The local scheduler uses `UPLOAD_TIMES` and `TIMEZONE` from `.env`. Logs are
written to `automation.log`. `VIDEOS_PER_RUN` controls local runs; Vercel runs
one video at each scheduled time.

## Deploy to Vercel

Vercel runs the pipeline through a protected Python function and two daily
Cron Jobs. The function uses `/tmp` for downloads, and Upstash Redis stores the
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
   - `YOUTUBE_TEST_MODE=false` (set true to force private test uploads)
   - `YOUTUBE_PRIVACY` and `YOUTUBE_CATEGORY_ID` if you want to override defaults

   You can also set `OPENAI_MODEL` and `OPENAI_TRANSCRIPTION_MODEL`. Each Vercel
   cron invocation handles exactly one video; local `VIDEOS_PER_RUN` does not
   change this.
4. Deploy to **Production**. Vercel registers the two daily cron jobs on
   production deployments: 05:30 UTC (11:00 AM India time) and 10:30 UTC
   (4:00 PM India time). Hobby cron jobs may run at any point within the
   scheduled hour; other plans run within the specified minute.

The first Vercel run seeds Redis from `processed.json`, then stores future
upload history there. Google OAuth refreshes the token from `GOOGLE_TOKEN_JSON`;
if your OAuth consent screen is still in Testing, refresh tokens may expire
after seven days, so publish the OAuth app for uninterrupted automation.

The cron endpoint checks `CRON_SECRET` and uses a Redis lock to avoid overlapping
runs. Each run chooses one unprocessed Drive video at random. After YouTube
accepts the upload, the source is moved to Drive Trash. If cleanup fails, the
upload remains recorded and a later run retries cleanup without uploading the
video again. Trashed videos can be restored from Drive Trash for 30 days.
Vercel does not retry failed cron invocations; the next scheduled run retries
unprocessed videos.

### Drive authorization update

Moving source videos to Trash requires the Google Drive management scope. Run
`python google_auth.py` locally to authorize the updated scope, then replace
`GOOGLE_TOKEN_JSON` in Vercel with the newly generated `token.json` contents and
redeploy. The old token does not grant permission to trash files.

## Metadata behavior

The prompt asks the model to use only details evident from the clip. It creates
a clean title, a short description with clip-specific hashtags, and plain
search tags. The application appends `#Shorts` and the first clip-specific
hashtag to the title, keeping it within YouTube's 100-character limit. It also
adds `#Shorts` to the description and passes the title, description, and tags
to the YouTube uploader. Metadata is saved with the uploaded video's ID in
`processed.json`.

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
