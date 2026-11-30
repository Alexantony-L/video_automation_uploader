"""Vercel Cron endpoint: run one Drive → OpenAI → YouTube pipeline pass."""
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler

from main import run_pipeline
import state


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        secret = os.getenv("CRON_SECRET", "")
        supplied = self.headers.get("Authorization", "")
        expected = f"Bearer {secret}"
        if not secret or not hmac.compare_digest(supplied, expected):
            self._respond(401, {"ok": False, "error": "Unauthorized"})
            return

        try:
            lock_token = state.acquire_cron_lock()
            if lock_token is None:
                self._respond(200, {"ok": True, "skipped": "another cron run is active"})
                return
            try:
                succeeded = run_pipeline(videos_per_run=1)
            finally:
                state.release_cron_lock(lock_token)
        except Exception as exc:
            self._respond(500, {"ok": False, "error": str(exc)})
            return

        if succeeded:
            self._respond(200, {"ok": True})
        else:
            self._respond(500, {"ok": False, "error": "Pipeline failed; inspect the Vercel function logs."})

    def _respond(self, status: int, body: dict) -> None:
        payload = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):
        # Vercel captures application logs; keep the default HTTP log concise.
        print("Vercel cron:", fmt % args)
