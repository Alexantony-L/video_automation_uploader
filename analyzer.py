"""Analyze local video frames and audio with OpenAI, then generate Shorts metadata."""
import base64
import json
import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import requests
from pydantic import BaseModel, ConfigDict, Field

import config

log = logging.getLogger(__name__)

PROMPT = """Create accurate YouTube Shorts metadata from the supplied video frames
and audio transcript. Use the frames to identify the visible actions and use
the transcript only for speech or sounds it actually contains. Focus on the
main action and most interesting, funny, or surprising moment. Never guess a
game, person, location, or event that the evidence does not establish.

Return:
- title: engaging and specific to the clip, at most 70 characters, no
  hashtags, and at most 2 emojis.
- description: 2-3 concise lines. Start with a hook about the actual moment,
  add a short call to action, then put clip-specific hashtags at the end.
- hashtags: 5-10 relevant hashtags, with no spaces. Do not include #Shorts;
  the application adds it to the description.
- tags: 5-10 plain search keywords based on the clip (no # symbol).

Return only the requested structured fields. Do not invent context or claim
that something happened unless it is evident in the frames or transcript.
"""


class ShortMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(description="Accurate YouTube Shorts title, max 70 chars")
    description: str
    hashtags: list[str]
    tags: list[str]


def _run_media_command(args: list[str], purpose: str, *, check: bool = True) -> subprocess.CompletedProcess:
    try:
        result = subprocess.run(args, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise RuntimeError(
            "FFmpeg is required for OpenAI video analysis. "
            "Install FFmpeg, set FFMPEG_BINARY, or install the imageio-ffmpeg dependency."
        ) from exc
    if check and result.returncode != 0:
        details = result.stderr.strip()[-1500:]
        raise RuntimeError(f"Could not {purpose} with FFmpeg: {details}")
    return result


def _ffmpeg_binary() -> str:
    configured = config.FFMPEG_BINARY
    if Path(configured).is_file() or shutil.which(configured):
        return configured
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except (ImportError, RuntimeError) as exc:
        raise RuntimeError(
            "FFmpeg is required for OpenAI video analysis. Install FFmpeg or add imageio-ffmpeg."
        ) from exc


def _probe_video(video_path: Path) -> tuple[float, bool]:
    ffmpeg = _ffmpeg_binary()
    result = _run_media_command(
        [
            ffmpeg, "-hide_banner", "-i",
            str(video_path),
        ],
        "inspect video streams",
        check=False,
    )
    details = result.stderr
    match = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", details)
    if not match:
        raise RuntimeError(f"FFmpeg could not read video duration for {video_path.name}: {details[-1000:]}")
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    if duration <= 0:
        raise RuntimeError(f"Video has no readable duration: {video_path.name}")
    return duration, bool(re.search(r"Stream #\d+:\d+.*?Audio:", details))


def _extract_frames(video_path: Path, duration: float, work_dir: Path) -> list[Path]:
    frame_count = max(1, min(config.OPENAI_FRAME_COUNT, 12))
    frames = []
    for index in range(frame_count):
        timestamp = duration * (index + 0.5) / frame_count
        frame_path = work_dir / f"frame_{index:02d}.jpg"
        result = _run_media_command(
            [
                _ffmpeg_binary(),
                "-hide_banner", "-loglevel", "error", "-y",
                "-ss", f"{timestamp:.3f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", "scale=768:-2",
                "-q:v", "5", str(frame_path),
            ],
            f"extract video frame {index + 1}",
            check=False,
        )
        if result.returncode == 0 and frame_path.exists() and frame_path.stat().st_size:
            frames.append(frame_path)

    if not frames:
        raise RuntimeError(f"FFmpeg could not extract any frames from {video_path.name}.")
    return frames


def _extract_transcript(video_path: Path, work_dir: Path, has_audio: bool) -> str:
    if not has_audio:
        log.info("No audio track found; analyzing video frames only.")
        return ""

    audio_path = work_dir / "audio.mp3"
    _run_media_command(
        [
            _ffmpeg_binary(),
            "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(video_path), "-vn", "-ac", "1", "-ar", "16000",
            "-b:a", "48k", str(audio_path),
        ],
        "extract audio",
    )
    if audio_path.stat().st_size > 24_000_000:
        raise RuntimeError("Extracted audio exceeds OpenAI's 25 MB transcription upload limit.")

    log.info("Transcribing audio with %s...", config.OPENAI_TRANSCRIPTION_MODEL)
    with audio_path.open("rb") as audio_file:
        response = requests.post(
            "https://api.openai.com/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {config.OPENAI_API_KEY}"},
            data={"model": config.OPENAI_TRANSCRIPTION_MODEL, "response_format": "json"},
            files={"file": (audio_path.name, audio_file, "audio/mpeg")},
            timeout=(30, 300),
        )
    _raise_openai_error(response, "audio transcription")
    return response.json().get("text", "").strip()


def _raise_openai_error(response: requests.Response, operation: str) -> None:
    if response.ok:
        return
    try:
        body = response.json()
        message = body.get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        message = response.text[:1000]
    detail = f": {message}" if message else ""
    raise RuntimeError(f"OpenAI {operation} failed (HTTP {response.status_code}){detail}")


def _clean_hashtags(values: list[str]) -> list[str]:
    cleaned, seen = [], set()
    for value in values:
        tag = "#" + value.strip().lstrip("#").replace(" ", "")
        if len(tag) > 1 and tag.lower() not in seen and tag.lower() != "#shorts":
            seen.add(tag.lower())
            cleaned.append(tag)
    return cleaned[:12]


def generate_metadata(video_path: Path) -> dict:
    if not config.OPENAI_API_KEY:
        raise RuntimeError("OPENAI_API_KEY is missing from .env.")

    duration, has_audio = _probe_video(video_path)
    log.info("Preparing video frames and audio for OpenAI analysis...")
    with tempfile.TemporaryDirectory(prefix="openai_analysis_", dir=config.DOWNLOAD_DIR) as temp_name:
        work_dir = Path(temp_name)
        frames = _extract_frames(video_path, duration, work_dir)
        transcript = _extract_transcript(video_path, work_dir, has_audio)

        analysis_text = PROMPT
        if transcript:
            analysis_text += f"\n\nAudio transcript (use only as evidence of audible speech):\n{transcript}"
        else:
            analysis_text += "\n\nNo speech transcript was detected; rely on the video frames."

        content = [{"type": "input_text", "text": analysis_text}]
        for frame in frames:
            encoded = base64.b64encode(frame.read_bytes()).decode("ascii")
            content.append({
                "type": "input_image",
                "image_url": f"data:image/jpeg;base64,{encoded}",
                "detail": "low",
            })

        payload = {
            "model": config.OPENAI_MODEL,
            "input": [{"role": "user", "content": content}],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "short_metadata",
                    "strict": True,
                    "schema": ShortMetadata.model_json_schema(),
                }
            },
            "max_output_tokens": 700,
        }

        log.info("Analyzing %d sampled frame(s) with %s via OpenAI...", len(frames), config.OPENAI_MODEL)
        response = requests.post(
            "https://api.openai.com/v1/responses",
            headers={
                "Authorization": f"Bearer {config.OPENAI_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=(30, 300),
        )
        _raise_openai_error(response, "metadata generation")
        result = response.json()

    if result.get("status") != "completed":
        raise RuntimeError(f"OpenAI response did not complete: {result.get('status')}")

    output_text = result.get("output_text") or "".join(
        part.get("text", "")
        for item in result.get("output", [])
        for part in item.get("content", [])
        if part.get("type") == "output_text"
    )
    if not output_text:
        raise RuntimeError("OpenAI returned no metadata text.")

    meta = ShortMetadata.model_validate_json(output_text)
    hashtags = _clean_hashtags(meta.hashtags)
    title = meta.title.strip()
    title = re.sub(r"#\w+", "", title).strip()
    title_hashtags = ["#Shorts"]
    if hashtags:
        title_hashtags.append(hashtags[0])
    title_suffix = " " + " ".join(title_hashtags)
    title = title[: max(0, 100 - len(title_suffix))].rstrip()
    title = f"{title}{title_suffix}".strip()

    description = meta.description.strip()
    missing_hashtags = [tag for tag in hashtags if tag.lower() not in description.lower()]
    if missing_hashtags:
        description += "\n\n" + " ".join(missing_hashtags)
    if "#shorts" not in description.lower():
        description += " #Shorts"

    tags, total = [], 0
    for value in meta.tags:
        tag = value.strip().lstrip("#")
        if tag and total + len(tag) + 1 < 450:
            tags.append(tag)
            total += len(tag) + 1

    return {"title": title, "description": description[:4900], "tags": tags}
