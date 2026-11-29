"""Anonymous visitor sessions.

The demo has no sign-in, so each browser makes up a random token, keeps it in localStorage and sends
it in the `X-Headnote-Session` header. Conversations and uploaded documents are stored under a hash
of that token, so a visitor only ever sees their own. A header rather than a cookie works the same
behind the same-origin `/api` proxy and when the web app calls the API on another origin, and the
browser never attaches it on its own, so there is nothing to forge cross-site.
"""

import hashlib
import re

from fastapi import Header, HTTPException

SESSION_HEADER = "X-Headnote-Session"

# 32+ URL-safe characters: the web app sends 64 hex characters (256 random bits).
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def owner_from_token(token: str) -> str:
    """The value stored on rows: a SHA-256 of the token, so the database never holds the token."""
    return hashlib.sha256(token.encode()).hexdigest()


def get_owner(
    x_headnote_session: str | None = Header(default=None, alias=SESSION_HEADER),
) -> str:
    if x_headnote_session is None or not _TOKEN.fullmatch(x_headnote_session):
        raise HTTPException(
            status_code=401,
            detail=f"send a random {SESSION_HEADER} header of 32 to 128 URL-safe characters",
        )
    return owner_from_token(x_headnote_session)
