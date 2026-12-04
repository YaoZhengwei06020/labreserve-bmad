"""Password hashing (stdlib scrypt), signed session tokens, and safe redirects (ADR-005, RULE-06)."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import secrets
from urllib.parse import urlsplit

from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import SESSION_MAX_AGE_SECONDS, get_secret_key

_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SESSION_SALT = "labreserve-session-v1"


@dataclass(frozen=True)
class SessionPayload:
    """Authenticated identity plus the token generation currently valid for that user."""

    user_id: int
    session_version: int


def hash_password(password: str) -> str:
    """Hash a plaintext password using stdlib hashlib.scrypt with a random 16-byte salt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored scrypt hash in constant time."""
    try:
        scheme, salt_hex, expected_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(expected_hex)
    except ValueError:
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(get_secret_key(), salt=_SESSION_SALT)


def sign_session(user_id: int, session_version: int) -> str:
    """Create a signed session token bound to the user's current session generation."""
    if user_id <= 0 or session_version < 0:
        raise ValueError("user_id must be positive and session_version must be non-negative")
    return _serializer().dumps({"uid": int(user_id), "sv": int(session_version)})


def unsign_session(token: str, max_age: int = SESSION_MAX_AGE_SECONDS) -> SessionPayload | None:
    """Verify a session token and return its user ID and session generation."""
    if not token:
        return None
    try:
        payload = _serializer().loads(token, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return None
    uid = payload.get("uid") if isinstance(payload, dict) else None
    session_version = payload.get("sv") if isinstance(payload, dict) else None
    if (
        not isinstance(uid, int)
        or isinstance(uid, bool)
        or not isinstance(session_version, int)
        or isinstance(session_version, bool)
        or uid <= 0
        or session_version < 0
    ):
        return None
    return SessionPayload(user_id=uid, session_version=session_version)


def is_safe_next_url(next_url: str | None) -> bool:
    """Allow only relative single-slash local paths to prevent open redirects (FR-01)."""
    if not next_url:
        return False
    candidate = next_url.strip()
    if not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate:
        return False
    parsed = urlsplit(candidate)
    return not parsed.scheme and not parsed.netloc
