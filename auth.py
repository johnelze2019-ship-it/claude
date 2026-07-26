"""Robinhood authentication for the MCP server.

Credentials are read from environment variables only, never hardcoded or
logged. See README.md for how to obtain a TOTP secret for MFA.
"""
import os

import pyotp
from dotenv import load_dotenv
import robin_stocks.robinhood as r

load_dotenv()

_logged_in = False


def _mfa_code() -> str | None:
    totp_secret = os.getenv("ROBINHOOD_TOTP_SECRET")
    if totp_secret:
        return pyotp.TOTP(totp_secret).now()
    return os.getenv("ROBINHOOD_MFA_CODE")


def ensure_login() -> None:
    """Log in to Robinhood if this process hasn't authenticated yet."""
    global _logged_in
    if _logged_in:
        return

    username = os.getenv("ROBINHOOD_USERNAME")
    password = os.getenv("ROBINHOOD_PASSWORD")
    if not username or not password:
        raise RuntimeError(
            "ROBINHOOD_USERNAME and ROBINHOOD_PASSWORD environment variables "
            "must be set. See README.md for setup instructions."
        )

    r.login(
        username=username,
        password=password,
        mfa_code=_mfa_code(),
        store_session=True,
    )
    _logged_in = True
