"""Driver session tokens: `v1.<driver_id>.<expiry_epoch>.<hmac>`. Identity comes ONLY from a verified token, never from a
tool argument or the model. Stand-in for Cognito/JWT on AWS (decided: deploy on AWS later). Secret: AUTH_SECRET env var."""
import hashlib
import hmac
import os
import re

_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")  # used with fullmatch: no trailing newline


def _sig(secret: str, body: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def issue_token(driver_id: str, secret: str, now_epoch: int, ttl_seconds: int = 86400, session_id: str | None = None) -> str:
    """`v1.<driver>.<expiry>[.<session>].<hmac>`. The session id is random and new at each login: it keys the conversation (one per session and trip)."""
    if not _ID.fullmatch(driver_id) or len(secret) < 16 or (session_id is not None and not _ID.fullmatch(session_id)):
        raise ValueError("bad driver id or session id, or AUTH_SECRET shorter than 16 characters")
    body = f"v1.{driver_id}.{now_epoch + ttl_seconds}" + (f".{session_id}" if session_id else "")
    return f"{body}.{_sig(secret, body)}"


def verify_session(token: str, secret: str, now_epoch: int) -> tuple[str, str | None] | None:
    """(driver_id, session_id or None) if the token is genuine and unexpired, else None (never says why)."""
    try:
        parts = token.split(".")
        if len(parts) not in (4, 5) or parts[0] != "v1" or len(secret) < 16:
            return None
        driver_id, exp, sig = parts[1], parts[2], parts[-1]
        sid = parts[3] if len(parts) == 5 else None
        if not _ID.fullmatch(driver_id) or not exp.isdigit() or (sid is not None and not _ID.fullmatch(sid)):
            return None
        body = ".".join(parts[:-1])
        if not hmac.compare_digest(sig.encode(), _sig(secret, body).encode()):
            return None
        return (driver_id, sid) if int(exp) > now_epoch else None
    except (ValueError, AttributeError, TypeError):
        return None


def verify_token(token: str, secret: str, now_epoch: int) -> str | None:
    """driver_id if the token is genuine and unexpired, else None (never says why)."""
    r = verify_session(token, secret, now_epoch)
    return r[0] if r else None


# ---- roles (warehouse, ops) and the demo one-time code ------------------------------------------------------------------------
# Role tokens: `v2.<role>.<subject>.<expiry_epoch>.<hmac>`. A driver token (v1) can never be used as a role token and vice versa.
# DEMO-GRADE: shared secrets and an HMAC-derived one-time code with no delivery channel. On AWS this is replaced by Cognito
# (user pool, phone verification, groups); the endpoints' role checks stay the same.
from dataclasses import dataclass

ROLES = ("warehouse", "ops", "admin")   # admin sits above both (api.require lets it through every role check)
OTP_WINDOW_S = 300


@dataclass(frozen=True)
class Principal:
    role: str       # driver | warehouse | ops | admin
    subject: str    # driver id, or an operator label
    session: str | None = None   # drivers only: the login session id


def issue_role_token(role: str, subject: str, secret: str, now_epoch: int, ttl_seconds: int = 8 * 3600) -> str:
    if role not in ROLES or not _ID.fullmatch(subject) or len(secret) < 16:
        raise ValueError("bad role or subject, or AUTH_SECRET shorter than 16 characters")
    body = f"v2.{role}.{subject}.{now_epoch + ttl_seconds}"
    return f"{body}.{_sig(secret, body)}"


def verify_principal(token: str, secret: str, now_epoch: int) -> Principal | None:
    """The authenticated principal for a genuine, unexpired token of either kind, else None (never says why)."""
    try:
        parts = token.split(".")
        if len(secret) < 16:
            return None
        if parts[0] == "v1" and len(parts) in (4, 5):
            r = verify_session(token, secret, now_epoch)
            return Principal("driver", r[0], r[1]) if r else None
        if parts[0] == "v2" and len(parts) == 5:
            _, role, subject, exp, sig = parts
            if role not in ROLES or not _ID.fullmatch(subject) or not exp.isdigit():
                return None
            if not hmac.compare_digest(sig.encode(), _sig(secret, f"v2.{role}.{subject}.{exp}").encode()):
                return None
            return Principal(role, subject) if int(exp) > now_epoch else None
    except (ValueError, AttributeError, TypeError, IndexError):
        pass
    return None


def otp_code(driver_id: str, secret: str, now_epoch: int) -> str:
    """Six-digit time-limited code (reusable inside its window), valid for the current 5-minute window and the previous one. DEMO: there is no SMS channel;
    `scripts/issue_token.py --otp DRV012` prints it."""
    window = now_epoch // OTP_WINDOW_S
    h = hmac.new(secret.encode(), f"otp:{driver_id}:{window}".encode(), hashlib.sha256).hexdigest()
    return f"{int(h[:10], 16) % 1_000_000:06d}"


def verify_otp(driver_id: str, code: str, secret: str, now_epoch: int) -> bool:
    if len(secret) < 16 or not isinstance(code, str) or not code.isascii() or not code.isdigit() or len(code) != 6:
        return False
    ok = False
    for back in (0, 1):   # always evaluate both windows: constant work
        ok |= hmac.compare_digest(code.encode(), otp_code(driver_id, secret, now_epoch - back * OTP_WINDOW_S).encode())
    return ok


# ---- staff accounts (replaces the shared WAREHOUSE_SECRET / OPS_SECRET passwords) -----------------------------------------------------
# STAFF_ACCOUNTS (server environment only) = comma-separated `username:role:salt_hex:scrypt_hex`. No `$` in the format, so compose and .env never mangle it.
# Make an entry with `python scripts/make_staff_user.py <username> <role>` (asks for the password, never echoes it). Passwords are never stored, only salted scrypt hashes.
_SCRYPT = dict(n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str, salt: bytes | None = None) -> tuple[str, str]:
    salt = salt if salt is not None else os.urandom(16)
    return salt.hex(), hashlib.scrypt(password.encode(), salt=salt, **_SCRYPT).hex()


def parse_accounts(raw: str) -> dict[str, tuple[str, str, str]]:
    """{username: (role, salt_hex, hash_hex)}. A malformed entry is skipped (that account simply cannot log in), never half-trusted."""
    out: dict[str, tuple[str, str, str]] = {}
    for entry in (raw or "").split(","):
        parts = entry.strip().split(":")
        if len(parts) != 4:
            continue
        user, role, salt, digest = parts
        try:
            bytes.fromhex(salt), bytes.fromhex(digest)
        except ValueError:
            continue
        if role in ROLES and _ID.fullmatch(user) and len(digest) == 64 and salt:
            out[user] = (role, salt, digest)
    return out


_DUMMY = hash_password("not-a-real-password", b"\x00" * 16)


def check_staff(accounts: dict, username: str, password: str) -> str | None:
    """The role for a correct username and password, else None. Does the same work for an unknown user (no timing hint about which usernames exist)."""
    role, salt, digest = accounts.get(username, ("", *_DUMMY))
    _, got = hash_password(password, bytes.fromhex(salt))
    ok = hmac.compare_digest(got.encode(), digest.encode())
    return role if ok and role else None


def check_bootstrap_admin(username: str, password: str, env_user: str, env_password: str) -> bool:
    """The default admin from ADMIN_USERNAME / ADMIN_PASSWORD (environment only, like AUTH_SECRET). Both comparisons always run (no hint which part was wrong)."""
    u = hmac.compare_digest(username.encode(), env_user.encode())
    p = hmac.compare_digest(password.encode(), env_password.encode())
    return bool(u and p and len(env_password) >= 12)
