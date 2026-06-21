"""One-time helper for creating a Reddit OAuth refresh token."""

from __future__ import annotations

import os
import secrets
from urllib.parse import parse_qs, urlparse

import praw
from dotenv import load_dotenv


def required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise SystemExit(f"Missing {name}. Copy .env.example to .env and fill it in.")
    return value


def main() -> None:
    load_dotenv()

    reddit = praw.Reddit(
        client_id=required_env("REDDIT_CLIENT_ID"),
        client_secret=os.getenv("REDDIT_CLIENT_SECRET", "").strip() or None,
        redirect_uri=os.getenv("REDDIT_REDIRECT_URI", "http://localhost:8080"),
        user_agent=required_env("REDDIT_USER_AGENT"),
    )

    state = secrets.token_urlsafe(24)
    scopes = ["identity", "read", "mysubreddits"]
    auth_url = reddit.auth.url(scopes=scopes, state=state, duration="permanent")

    print("\n1. Open this URL in the browser where you are logged in to Reddit:\n")
    print(auth_url)
    print(
        "\n2. Approve the app. The redirect page may fail to load; that is OK.\n"
        "3. Paste the full redirected URL here."
    )
    redirected_url = input("\nRedirected URL: ").strip()

    query = parse_qs(urlparse(redirected_url).query)
    returned_state = query.get("state", [""])[0]
    code = query.get("code", [""])[0]
    error = query.get("error", [""])[0]

    if error:
        raise SystemExit(f"Reddit returned an authorization error: {error}")
    if returned_state != state:
        raise SystemExit("OAuth state mismatch. Start the authorization process again.")
    if not code:
        raise SystemExit("No OAuth code found in the redirected URL.")

    refresh_token = reddit.auth.authorize(code)
    print("\nAdd this value to your private .env file:")
    print(f"\nREDDIT_REFRESH_TOKEN={refresh_token}\n")
    print("Treat the refresh token like a password. Do not commit or share it.")


if __name__ == "__main__":
    main()
