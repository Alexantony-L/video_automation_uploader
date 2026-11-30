"""Remembers which Drive files were already uploaded so nothing is posted twice."""
import json
import secrets

import requests

import config

REDIS_STATE_KEY = "shorts_automation:processed"
REDIS_LOCK_KEY = "shorts_automation:cron_lock"


def _redis_command(command: str, *, value: str | None = None):
    return _redis_command_for_key(command, REDIS_STATE_KEY, value=value)


def _redis_command_for_key(command: str, key: str, *, value: str | None = None):
    url = f"{config.KV_REST_API_URL.rstrip('/')}/{command}/{key}"
    request = requests.get if command == "get" else requests.post
    response = request(
        url,
        headers={"Authorization": f"Bearer {config.KV_REST_API_TOKEN}"},
        data=value if value is not None else None,
        timeout=(10, 30),
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(f"Redis state request failed: {payload['error']}")
    return payload.get("result")


def acquire_cron_lock() -> bool:
    """Avoid duplicate simultaneous Vercel cron deliveries creating duplicate uploads."""
    if not (config.KV_REST_API_URL and config.KV_REST_API_TOKEN):
        raise RuntimeError("Upstash Redis credentials are required for the Vercel cron job.")
    url = f"{config.KV_REST_API_URL.rstrip('/')}/set/{REDIS_LOCK_KEY}/{secrets.token_hex(16)}/NX/EX/360"
    response = requests.post(
        url,
        headers={"Authorization": f"Bearer {config.KV_REST_API_TOKEN}"},
        timeout=(10, 30),
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("error"):
        raise RuntimeError(f"Could not acquire Vercel cron lock: {payload['error']}")
    return payload.get("result") == "OK"


def _load_file() -> dict:
    if not config.STATE_FILE.exists():
        return {}
    contents = config.STATE_FILE.read_text(encoding="utf-8").strip()
    if not contents:
        return {}
    try:
        data = json.loads(contents)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"{config.STATE_FILE.name} is not valid JSON. "
            "Restore a valid backup or replace it with {} to start with no upload history."
        ) from exc
    if not isinstance(data, dict):
        raise ValueError(f"{config.STATE_FILE.name} must contain a JSON object.")
    return data


def load() -> dict:
    if config.KV_REST_API_URL and config.KV_REST_API_TOKEN:
        stored = _redis_command("get")
        if stored is not None:
            data = json.loads(stored)
            if not isinstance(data, dict):
                raise ValueError("Redis processed-video state must contain a JSON object.")
            return data

        # Seed persistent storage from the bundled state file on first use.
        data = _load_file()
        _redis_command("set", value=json.dumps(data))
        return data

    return _load_file()


def is_processed(file_id: str) -> bool:
    return file_id in load()


def mark_processed(file_id: str, info: dict) -> None:
    data = load()
    data[file_id] = info
    serialized = json.dumps(data, indent=2)
    if config.KV_REST_API_URL and config.KV_REST_API_TOKEN:
        _redis_command("set", value=serialized)
    else:
        config.STATE_FILE.write_text(serialized, encoding="utf-8")
