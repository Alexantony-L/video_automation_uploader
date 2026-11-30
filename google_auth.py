"""One OAuth login that covers both Google Drive (read) and YouTube (upload)."""
import json

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

import config

SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/youtube.upload",
]


def get_credentials() -> Credentials:
    creds = None
    if config.TOKEN_FILE.exists():
        creds = Credentials.from_authorized_user_file(str(config.TOKEN_FILE))
    elif config.GOOGLE_TOKEN_JSON:
        try:
            creds = Credentials.from_authorized_user_info(json.loads(config.GOOGLE_TOKEN_JSON))
        except (json.JSONDecodeError, ValueError) as exc:
            raise RuntimeError("GOOGLE_TOKEN_JSON must contain the complete token.json contents.") from exc

    if creds and not set(SCOPES).issubset(set(creds.scopes or [])):
        if config.ON_VERCEL:
            raise RuntimeError(
                "GOOGLE_TOKEN_JSON lacks the Drive permission needed to trash uploaded videos. "
                "Re-authenticate locally with the updated scopes and replace GOOGLE_TOKEN_JSON in Vercel."
            )
        creds = None  # Run the local OAuth flow again to grant the added Drive permission.

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        elif not config.ON_VERCEL:
            flow = InstalledAppFlow.from_client_secrets_file(
                str(config.CLIENT_SECRET_FILE), SCOPES
            )
            creds = flow.run_local_server(port=0)  # opens a browser once
        else:
            raise RuntimeError(
                "Google OAuth token cannot refresh. Re-authenticate locally and update GOOGLE_TOKEN_JSON in Vercel."
            )

    # Vercel's function filesystem is read-only; its refreshed access token can
    # be refreshed again from the stored refresh token on the next invocation.
    if not config.ON_VERCEL:
        config.TOKEN_FILE.write_text(creds.to_json())

    return creds


if __name__ == "__main__":
    get_credentials()
    print("Login OK. token.json saved.")
