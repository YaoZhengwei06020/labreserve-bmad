"""Central configuration constants for LabReserve."""

from __future__ import annotations

import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "labreserve.db"

SESSION_COOKIE_NAME = "labreserve_session"
SESSION_MAX_AGE_SECONDS = 60 * 60 * 24 * 7  # 7 days

# Approved booking window constants (BR-04, D-003)
MIN_BOOKING_MINUTES = 30
MAX_BOOKING_MINUTES = 240
MAX_ADVANCE_DAYS = 7
SLOT_GRANULARITY_MINUTES = 30


def get_db_path() -> Path:
    """Resolve the active SQLite database path from environment or default."""
    raw = os.environ.get("LABRESERVE_DB_PATH")
    return Path(raw) if raw else DEFAULT_DB_PATH


def get_secret_key() -> str:
    """Resolve the session signing secret key (override via env in production)."""
    return os.environ.get("LABRESERVE_SECRET_KEY", "labreserve-local-dev-secret-change-me")
